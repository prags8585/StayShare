"""Load db/seed/data/*.json into MySQL + MongoDB (main.md Section 7.5).

Run with `make seed` (inside a service container, so no local Python deps are needed).
It REPLACES all seed-owned data: MySQL tables, Mongo reviews + property_search, and bumps the
Redis search version. Event logs, traces and AI collections are left alone.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import bcrypt
import pymysql
import redis
from pymongo import MongoClient

DATA = Path(__file__).parent / "data"
DEV_PASSWORD = "password123"


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


def mysql_conn():
    u = urlparse(os.environ.get("MYSQL_URL", "mysql+aiomysql://stayshare:stayshare@mysql:3306/stayshare"))
    return pymysql.connect(host=u.hostname, port=u.port or 3306, user=u.username, password=u.password,
                           database=u.path.lstrip("/"), autocommit=False, charset="utf8mb4")


def bulk(cur, table, rows, cols):
    if not rows:
        return
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
    values = []
    for r in rows:
        row = []
        for c in cols:
            v = r.get(c)
            row.append(json.dumps(v) if isinstance(v, dict | list) else v)
        values.append(row)
    cur.executemany(sql, values)


def main():
    hosts, guests, props = load("hosts"), load("guests"), load("properties")
    reservations, reviews = load("reservations"), load("reviews")
    blocks, saved = load("availability_blocks"), load("saved_properties")
    pw_hash = bcrypt.hashpw(DEV_PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()

    conn = mysql_conn()
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ("reservation_status_history", "reservations", "saved_properties", "availability_blocks",
                  "property_amenities", "properties", "guests", "hosts", "processed_events",
                  "http_idempotency"):
            cur.execute(f"TRUNCATE TABLE {t}")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")

        for h in hosts:
            h["password_hash"] = pw_hash
        bulk(cur, "hosts", hosts, ["host_id", "name", "email", "password_hash", "phone", "profile_photo_url",
                                   "verification_status", "response_rate", "response_time_minutes",
                                   "host_since", "access_level"])
        for g in guests:
            g["password_hash"] = pw_hash
        bulk(cur, "guests", guests, ["guest_id", "first_name", "last_name", "email", "password_hash", "phone",
                                     "location", "profile_photo_url", "preferences", "saved_properties_count",
                                     "booking_count", "profile_created_datetime"])
        bulk(cur, "properties", props, ["property_id", "host_id", "title", "description", "property_type",
                                        "address_line", "neighborhood", "city", "state", "country", "latitude",
                                        "longitude", "capacity", "bedrooms", "bathrooms", "nightly_price",
                                        "cleaning_fee", "status", "rating", "review_count", "created_datetime"])
        amen_rows = [dict(property_id=p["property_id"], amenity=a) for p in props for a in p["amenities"]]
        bulk(cur, "property_amenities", amen_rows, ["property_id", "amenity"])
        bulk(cur, "availability_blocks", blocks, ["availability_id", "property_id", "start_date", "end_date",
                                                  "status", "source", "note"])
        bulk(cur, "saved_properties", saved, ["guest_id", "property_id"])
        bulk(cur, "reservations", reservations, [
            "reservation_id", "property_id", "guest_id", "host_id", "check_in", "check_out", "guest_count",
            "nightly_price", "cleaning_fee", "total_price", "price_breakdown", "booking_datetime", "status",
            "hold_expires_at", "cancellation_reason", "guest_message", "idempotency_key", "trace_id"])

        history = []
        for r in reservations:
            path = ["PENDING", "CONFIRMED"] + (["COMPLETED"] if r["status"] == "COMPLETED" else
                                               ["CANCELLED"] if r["status"] == "CANCELLED" else [])
            prev = None
            for s in path:
                actor = "system"
                if s == "PENDING":
                    actor = f"guest:{r['guest_id']}"
                elif s == "CONFIRMED":
                    actor = f"host:{r['host_id']}"
                elif s == "CANCELLED":
                    actor = (f"host:{r['host_id']}" if (r["cancellation_reason"] or "").startswith("Host")
                             else f"guest:{r['guest_id']}")
                history.append(dict(reservation_id=r["reservation_id"], from_status=prev, to_status=s,
                                    actor_id=actor, reason=r["cancellation_reason"] if s == "CANCELLED" else None,
                                    trace_id=r["trace_id"]))
                prev = s
        bulk(cur, "reservation_status_history", history,
             ["reservation_id", "from_status", "to_status", "actor_id", "reason", "trace_id"])
    conn.commit()
    conn.close()

    mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://mongo:27017"))
    db = mongo[os.environ.get("MONGO_DB", "stayshare")]
    db.reviews.delete_many({})
    if reviews:
        docs = []
        for rv in reviews:
            d = dict(rv)
            d["created_datetime"] = datetime.fromisoformat(d["created_datetime"].replace("Z", "+00:00"))
            docs.append(d)
        db.reviews.insert_many(docs)
    db.property_search.delete_many({})
    db.property_search.insert_many([
        dict(property_id=p["property_id"], host_id=p["host_id"], title=p["title"], city=p["city"],
             neighborhood=p["neighborhood"], latitude=p["latitude"], longitude=p["longitude"],
             property_type=p["property_type"], capacity=p["capacity"],
             bedrooms=p["bedrooms"], nightly_price=p["nightly_price"], cleaning_fee=p["cleaning_fee"],
             amenities=p["amenities"], rating=p["rating"], review_count=p["review_count"], status=p["status"],
             location={"type": "Point", "coordinates": [p["longitude"], p["latitude"]]}, version=1,
             synced_at=datetime.now(UTC))
        for p in props
    ])
    mongo.close()

    try:
        r = redis.from_url(os.environ.get("REDIS_URL", "redis://redis:6379/0"))
        r.incr("search:ver")
        for key in r.scan_iter("property:*"):
            r.delete(key)
    except redis.RedisError as e:  # cache is optional
        print(f"warning: redis not reachable ({e})", file=sys.stderr)

    print(f"seed loaded: {len(hosts)} hosts, {len(guests)} guests, {len(props)} properties, "
          f"{len(reservations)} reservations, {len(reviews)} reviews, {len(blocks)} blocks, "
          f"{len(saved)} saved. Dev password for every account: {DEV_PASSWORD}")


if __name__ == "__main__":
    main()
