"""Search benchmark for Phase 2 evidence (main.md Phase 2: 'cache off/on and index on/off').

    .venv/Scripts/python evidence/properties/bench_search.py --scale 20000 --requests 600 --concurrency 16

What it does
  1. Loads --scale throw-away properties (title prefix 'ZBENCH ') into MySQL and Mongo property_search, because the
     240-row seed is too small for an index to matter. Everything is removed again in `finally`.
  2. Fires the same 24 realistic queries (city, guests, price, amenities, sort, some with dates) through the
     gateway (http://localhost:8080), N requests at a given concurrency.
  3. Scenarios: mysql / mongo  x  cache ON / OFF (disabled by config, or Redis stopped -> X-Cache: BYPASS)
     x  idx_prop_search visible /
     INVISIBLE (MySQL 8 invisible index: the optimiser ignores it, nothing is dropped).
  4. Writes results.json + results.md next to this file.

Needs `docker compose up -d`, `make seed`, pymysql + pymongo + httpx (all in the dev venv).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import subprocess
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
import pymongo
import pymysql

HERE = Path(__file__).parent
GATEWAY = "http://localhost:8080"
CITIES = ["San Jose", "San Francisco", "Oakland", "Santa Cruz", "Los Angeles", "San Diego"]
TYPES = ["APARTMENT", "HOUSE", "CONDO", "CABIN", "VILLA", "PRIVATE_ROOM"]
AMEN = ["wifi", "kitchen", "parking", "washer", "dryer", "air_conditioning", "heating", "pool", "hot_tub", "gym",
        "pet_friendly", "workspace", "tv", "ev_charger", "self_check_in"]
PREFIX = "ZBENCH "


def mysql():
    return pymysql.connect(host="localhost", port=13306, user="stayshare", password="stayshare",
                           database="stayshare", autocommit=True)


def mongo():
    return pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]


def load_scale(n: int) -> str:
    rnd = random.Random(7)
    host = str(uuid.uuid4())
    db = mysql()
    cur = db.cursor()
    cur.execute("INSERT INTO hosts (host_id, name, email, password_hash, host_since) VALUES (%s,%s,%s,'x',CURDATE())",
                (host, PREFIX + "host", f"zbench-{host[:8]}@test.dev"))
    props, ams, docs = [], [], []
    for i in range(n):
        pid = str(uuid.uuid4())
        city, typ = rnd.choice(CITIES), rnd.choice(TYPES)
        price, cap = round(rnd.uniform(60, 900), 2), rnd.randint(1, 12)
        rating = round(rnd.uniform(2.5, 5), 2) if rnd.random() < 0.85 else None
        rc = rnd.randint(1, 80) if rating else 0
        am = sorted(rnd.sample(AMEN, rnd.randint(2, 8)))
        title = f"{PREFIX}{rnd.choice(['Sunny', 'Cozy', 'Modern', 'Quiet'])} {typ.title()} {i}"
        props.append((pid, host, title, typ, city, cap, rnd.randint(1, 5), price, rating, rc))
        ams += [(pid, a) for a in am]
        docs.append(dict(property_id=pid, host_id=host, title=title, city=city, neighborhood=None, property_type=typ,
                         capacity=cap, bedrooms=1, nightly_price=price, amenities=am, rating=rating,
                         review_count=rc, status="ACTIVE", version=1,
                         location={"type": "Point", "coordinates": [-121.9, 37.3]}))
    cur.executemany("INSERT INTO properties (property_id, host_id, title, property_type, city, capacity, bedrooms, "
                    "nightly_price, rating, review_count) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", props)
    cur.executemany("INSERT INTO property_amenities (property_id, amenity) VALUES (%s,%s)", ams)
    mongo().property_search.insert_many(docs)
    cur.execute("ANALYZE TABLE properties, property_amenities")
    cur.fetchall()
    db.close()
    return host


def cleanup(host: str | None) -> None:
    db = mysql()
    cur = db.cursor()
    cur.execute("ALTER TABLE properties ALTER INDEX idx_prop_search VISIBLE")
    cur.execute("DELETE FROM property_amenities WHERE property_id IN (SELECT property_id FROM properties "
                "WHERE title LIKE 'ZBENCH %')")
    cur.execute("DELETE FROM properties WHERE title LIKE 'ZBENCH %'")
    cur.execute("DELETE FROM hosts WHERE name = 'ZBENCH host'")
    db.close()
    mongo().property_search.delete_many({"title": {"$regex": "^ZBENCH "}})


def queries() -> list[dict]:
    rnd = random.Random(11)
    out = []
    for i in range(24):
        q = {"city": rnd.choice(CITIES), "guests": rnd.randint(1, 6), "min_price": rnd.choice([60, 100, 150]),
             "max_price": rnd.choice([300, 450, 700]), "amenities": sorted(rnd.sample(AMEN, rnd.randint(1, 3))),
             "sort": rnd.choice(["price_asc", "price_desc", "rating", "relevance"]), "page_size": 20}
        if i % 3 == 0:  # a third of the queries also filter on dates (NOT EXISTS over reservations + blocks)
            start = date.today() + timedelta(days=rnd.randint(30, 200))
            q.update(check_in=start.isoformat(), check_out=(start + timedelta(days=rnd.randint(2, 6))).isoformat())
        out.append(q)
    return out


async def run(token: str, qs: list[dict], strategy: str, total: int, conc: int) -> dict:
    lat, cache, errors = [], {}, 0
    sem = asyncio.Semaphore(conc)
    limits = httpx.Limits(max_connections=conc * 2)
    async with httpx.AsyncClient(base_url=GATEWAY, timeout=60, limits=limits,
                                 headers={"Authorization": f"Bearer {token}"}) as c:
        async def one(i: int):
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                try:
                    r = await c.post("/properties/search", json={**qs[i % len(qs)], "strategy": strategy})
                    ok = r.status_code == 200
                except httpx.HTTPError:
                    ok, r = False, None
                dt = (time.perf_counter() - t0) * 1000
                if ok:
                    lat.append(dt)
                    k = r.headers.get("x-cache", "?")
                    cache[k] = cache.get(k, 0) + 1
                else:
                    errors += 1

        await asyncio.gather(*[one(i) for i in range(len(qs))])  # warm-up pass (also fills the cache when on)
        lat.clear(), cache.clear()
        t0 = time.perf_counter()
        await asyncio.gather(*[one(i) for i in range(total)])
        wall = time.perf_counter() - t0
    lat.sort()
    pct = lambda p: round(lat[min(len(lat) - 1, int(len(lat) * p))], 1)  # noqa: E731
    return {"requests": total, "errors": errors, "p50_ms": pct(0.50), "p95_ms": pct(0.95), "p99_ms": pct(0.99),
            "mean_ms": round(statistics.mean(lat), 1), "throughput_rps": round(len(lat) / wall, 1), "x_cache": cache}


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], check=True, cwd=HERE.parents[1], capture_output=True)


def set_cache_ttl(ttl: int | None) -> None:
    """Rewrite SEARCH_CACHE_TTL_S / PROPERTY_CACHE_TTL_S in .env (0 = cache disabled) and recreate property-service."""
    env = HERE.parents[1] / ".env"
    drop = ("SEARCH_CACHE_TTL_S", "PROPERTY_CACHE_TTL_S")
    lines = [ln for ln in env.read_text().splitlines() if not ln.startswith(drop)]
    lines += [f"SEARCH_CACHE_TTL_S={120 if ttl is None else ttl}",
              f"PROPERTY_CACHE_TTL_S={600 if ttl is None else ttl}"]
    env.write_text("\n".join(lines) + "\n")
    compose("up", "-d", "--no-deps", "--force-recreate", "--wait", "property-service")
    time.sleep(3)


def set_index(visible: bool) -> None:
    db = mysql()
    db.cursor().execute(f"ALTER TABLE properties ALTER INDEX idx_prop_search {'VISIBLE' if visible else 'INVISIBLE'}")
    db.close()


def explain(visible: bool) -> str:
    db = mysql()
    cur = db.cursor()
    cur.execute("EXPLAIN SELECT property_id FROM properties p WHERE p.status='ACTIVE' AND p.city='San Jose' "
                "AND p.nightly_price BETWEEN 100 AND 450 ORDER BY p.nightly_price LIMIT 20")
    row = cur.fetchone()
    db.close()
    return f"type={row[4]} key={row[6]} rows~{row[9]}"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=int, default=20000)
    ap.add_argument("--requests", type=int, default=600)
    ap.add_argument("--concurrency", type=int, default=16)
    a = ap.parse_args()

    host = None
    results: dict = {"scale_extra_rows": a.scale, "requests": a.requests, "concurrency": a.concurrency, "runs": {}}
    try:
        cleanup(None)  # leftovers from an interrupted run
        host = load_scale(a.scale)
        tok = httpx.post(f"{GATEWAY}/auth/login", json={"email": "guest1@stayshare.dev", "password": "password123",
                                                         "role": "guest"}).json()["access_token"]
        qs = queries()
        # (strategy, cache mode, idx_prop_search visible). Modes: on = Redis up, caching on;
        # off = caching disabled by config (SEARCH_CACHE_TTL_S=0) with Redis healthy; down = Redis stopped.
        plan = [("mysql", "on", True), ("mongo", "on", True), ("mysql", "down", True), ("mysql", "off", True),
                ("mysql", "off", False), ("mongo", "off", True)]
        current = "on"
        for strategy, mode, idx in plan:
            name = f"{strategy} | cache {mode.upper()} | idx_prop_search {'on' if idx else 'OFF'}"
            if mode == "off" and current != "off":
                compose("start", "redis")
                set_cache_ttl(0)
            elif mode != "off" and current == "off":
                set_cache_ttl(None)
            current = "off" if mode == "off" else "on"
            if mode == "down":
                compose("stop", "redis")
            else:
                compose("start", "redis")
                time.sleep(2)
            set_index(idx)
            if strategy == "mysql":
                results.setdefault("explain", {})["index on" if idx else "index OFF"] = explain(idx)
            print("running", name, flush=True)
            results["runs"][name] = await run(tok, qs, strategy, a.requests, a.concurrency)
            print("  ", results["runs"][name], flush=True)
    finally:
        compose("start", "redis")
        set_cache_ttl(None)  # leave the stack as we found it
        cleanup(host)

    (HERE / "results.json").write_text(json.dumps(results, indent=2))
    lines = [f"Search benchmark: seed (240) + {a.scale} synthetic properties, {a.requests} requests per row, "
             f"concurrency {a.concurrency}, through the gateway.", "",
             "| scenario | p50 ms | p95 ms | p99 ms | mean ms | req/s | X-Cache |", "|---|---|---|---|---|---|---|"]
    for k, v in results["runs"].items():
        lines.append(f"| {k} | {v['p50_ms']} | {v['p95_ms']} | {v['p99_ms']} | {v['mean_ms']} | "
                     f"{v['throughput_rps']} | {v['x_cache']} |")
    lines += ["", "EXPLAIN (city + price range + ORDER BY price):"]
    lines += [f"- {k}: {v}" for k, v in results["explain"].items()]
    (HERE / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
