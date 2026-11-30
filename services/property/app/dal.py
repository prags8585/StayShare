"""Data access layer for property-service: ALL database reads/writes go through here (PDF 3.1).

property-service is the only writer of MySQL properties, property_amenities, saved_properties,
availability_blocks and of Mongo property_search (main.md 3.2). It only READS reservations (for availability).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from stayshare_common.db import get_mongo_db, get_mysql_sessionmaker
from stayshare_common.ids import new_id

EDITABLE = ("title", "description", "property_type", "address_line", "neighborhood", "city", "state", "country",
            "latitude", "longitude", "capacity", "bedrooms", "bathrooms", "nightly_price", "cleaning_fee", "status")


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


class VersionConflict(Exception):
    def __init__(self, current: int | None = None):
        self.current = current


class DateConflict(Exception):
    def __init__(self, message: str):
        self.message = message


class HostMissing(Exception):
    pass


_PROP_COLS = ("p.property_id, p.host_id, p.title, p.description, p.property_type, p.address_line, p.neighborhood, "
              "p.city, p.state, p.country, CAST(p.latitude AS DOUBLE) AS latitude, "
              "CAST(p.longitude AS DOUBLE) AS longitude, p.capacity, p.bedrooms, "
              "CAST(p.bathrooms AS DOUBLE) AS bathrooms, CAST(p.nightly_price AS DOUBLE) AS nightly_price, "
              "CAST(p.cleaning_fee AS DOUBLE) AS cleaning_fee, p.status, CAST(p.rating AS DOUBLE) AS rating, "
              "p.review_count, p.version, p.created_datetime, p.updated_datetime")
_SUMMARY_COLS = (
    "p.property_id, p.host_id, p.title, p.city, p.neighborhood, "
    "CAST(p.latitude AS DOUBLE) AS latitude, "
    "CAST(p.longitude AS DOUBLE) AS longitude, "
    "p.property_type, p.capacity, p.bedrooms, "
    "CAST(p.nightly_price AS DOUBLE) AS nightly_price, "
    "CAST(p.rating AS DOUBLE) AS rating, "
    "p.review_count, p.status"
)

# Overlap rule (main.md 7.1): existing.start < new.end AND new.start < existing.end   (end dates are exclusive)
_TAKEN_RESERVATION = ("SELECT 1 FROM reservations r WHERE r.property_id = p.property_id "
                      "AND r.status IN ('PENDING','CONFIRMED') AND r.check_in < :co AND :ci < r.check_out")
_TAKEN_BLOCK = ("SELECT 1 FROM availability_blocks b WHERE b.property_id = p.property_id "
                "AND b.status = 'BLOCKED' AND b.start_date < :co AND :ci < b.end_date")


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime | date) else v


async def _amenities_for(s, ids: list[str]) -> dict[str, list[str]]:
    if not ids:
        return {}
    params = {f"i{n}": v for n, v in enumerate(ids)}
    rows = (await s.execute(text("SELECT property_id, amenity FROM property_amenities WHERE property_id IN ("
                                 + ", ".join(f":{k}" for k in params) + ") ORDER BY amenity"), params)).all()
    out: dict[str, list[str]] = {i: [] for i in ids}
    for pid, a in rows:
        out[pid].append(a)
    return out


# ============================================================================ CRUD
async def insert_property(host_id: str, fields: dict[str, Any]) -> str:
    pid = new_id()
    amenities = fields.pop("amenities", [])
    cols = [c for c in EDITABLE if c in fields and c != "status"]
    try:
        async with get_mysql_sessionmaker()() as s:
            async with s.begin():
                await s.execute(text(f"INSERT INTO properties (property_id, host_id, {', '.join(cols)}) "
                                     f"VALUES (:pid, :host_id, {', '.join(':' + c for c in cols)})"),
                                {**{c: fields[c] for c in cols}, "pid": pid, "host_id": host_id})
                for a in amenities:
                    await s.execute(text("INSERT INTO property_amenities (property_id, amenity) VALUES (:p, :a)"),
                                    {"p": pid, "a": a})
    except IntegrityError as e:
        raise HostMissing from e
    return pid


async def get_property(pid: str) -> dict[str, Any] | None:
    """Property row + amenities + host summary. DELETED properties are returned as None."""
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(text(f"SELECT {_PROP_COLS} FROM properties p WHERE p.property_id=:p "
                                    "AND p.status <> 'DELETED'"), {"p": pid})).first()
        if row is None:
            return None
        d = dict(row._mapping)
        d["amenities"] = (await _amenities_for(s, [pid]))[pid]
        host = (await s.execute(text(
            "SELECT host_id, name, verification_status, CAST(response_rate AS DOUBLE) AS response_rate, "
            "response_time_minutes, host_since FROM hosts WHERE host_id=:h"), {"h": d["host_id"]})).first()
    d["host"] = {k: _iso(v) for k, v in host._mapping.items()} if host else None
    d["created_datetime"], d["updated_datetime"] = _iso(d["created_datetime"]), _iso(d["updated_datetime"])
    return d


async def update_property(pid: str, host_id: str, version: int, fields: dict[str, Any]) -> list[str]:
    """Optimistic locking: UPDATE ... WHERE version=:v. 0 rows -> VersionConflict. Returns changed field names."""
    amenities = fields.pop("amenities", None)
    cols = [c for c in EDITABLE if c in fields]
    async with get_mysql_sessionmaker()() as s:
        async with s.begin():
            cur = (await s.execute(text("SELECT host_id, status, version FROM properties WHERE property_id=:p"),
                                   {"p": pid})).first()
            if cur is None or cur[1] == "DELETED":
                raise NotFound
            if cur[0] != host_id:
                raise Forbidden
            sets = ", ".join([f"{c}=:{c}" for c in cols] + ["version = version + 1"])
            res = await s.execute(text(f"UPDATE properties SET {sets} WHERE property_id=:p AND version=:v"),
                                  {**{c: fields[c] for c in cols}, "p": pid, "v": version})
            if res.rowcount == 0:
                raise VersionConflict(cur[2])
            if amenities is not None:
                await s.execute(text("DELETE FROM property_amenities WHERE property_id=:p"), {"p": pid})
                for a in amenities:
                    await s.execute(text("INSERT INTO property_amenities (property_id, amenity) VALUES (:p, :a)"),
                                    {"p": pid, "a": a})
    return cols + (["amenities"] if amenities is not None else [])


async def soft_delete_property(pid: str, host_id: str) -> int:
    async with get_mysql_sessionmaker()() as s:
        async with s.begin():
            cur = (await s.execute(text("SELECT host_id, status FROM properties WHERE property_id=:p FOR UPDATE"),
                                   {"p": pid})).first()
            if cur is None or cur[1] == "DELETED":
                raise NotFound
            if cur[0] != host_id:
                raise Forbidden
            await s.execute(text("UPDATE properties SET status='DELETED', version = version + 1 "
                                 "WHERE property_id=:p"), {"p": pid})
            return (await s.execute(text("SELECT version FROM properties WHERE property_id=:p"),
                                    {"p": pid})).scalar_one()


# ============================================================================ search
def _like(v: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", v) + "%"


async def search_mysql(q: dict[str, Any], statuses: list[str]) -> tuple[list[dict[str, Any]], int]:
    """Strategy `mysql`: indexed SQL on `properties` (+ NOT EXISTS for taken dates)."""
    where, params = [], {}
    where.append("p.status IN (" + ", ".join(f":st{n}" for n in range(len(statuses))) + ")")
    params.update({f"st{n}": v for n, v in enumerate(statuses)})
    if q.get("city"):
        where.append("p.city = :city")
        params["city"] = q["city"]
    if q.get("guests"):
        where.append("p.capacity >= :guests")
        params["guests"] = q["guests"]
    if q.get("min_price") is not None:
        where.append("p.nightly_price >= :minp")
        params["minp"] = q["min_price"]
    if q.get("max_price") is not None:
        where.append("p.nightly_price <= :maxp")
        params["maxp"] = q["max_price"]
    if q.get("property_types"):
        keys = {f"pt{n}": v for n, v in enumerate(q["property_types"])}
        where.append("p.property_type IN (" + ", ".join(f":{k}" for k in keys) + ")")
        params.update(keys)
    if q.get("min_rating") is not None:
        where.append("p.rating >= :minr")
        params["minr"] = q["min_rating"]
    if q.get("host_id"):
        where.append("p.host_id = :hid")
        params["hid"] = q["host_id"]
    if q.get("text"):
        where.append("(p.title LIKE :txt OR p.neighborhood LIKE :txt)")
        params["txt"] = _like(q["text"])
    if q.get("amenities"):  # must have ALL: relational division
        keys = {f"am{n}": v for n, v in enumerate(q["amenities"])}
        where.append("p.property_id IN (SELECT property_id FROM property_amenities WHERE amenity IN ("
                     + ", ".join(f":{k}" for k in keys) + ") GROUP BY property_id "
                     "HAVING COUNT(DISTINCT amenity) = :amn)")
        params.update(keys)
        params["amn"] = len(keys)
    if q.get("check_in"):
        where.append(f"NOT EXISTS ({_TAKEN_RESERVATION}) AND NOT EXISTS ({_TAKEN_BLOCK})")
        params.update(ci=q["check_in"], co=q["check_out"])
    order = {"relevance": "(p.rating IS NULL), p.rating DESC, p.review_count DESC, p.property_id",
             "rating": "(p.rating IS NULL), p.rating DESC, p.nightly_price ASC, p.property_id",
             "price_asc": "p.nightly_price ASC, p.property_id",
             "price_desc": "p.nightly_price DESC, p.property_id"}[q["sort"]]
    w = " AND ".join(where)
    async with get_mysql_sessionmaker()() as s:
        total = (await s.execute(text(f"SELECT COUNT(*) FROM properties p WHERE {w}"), params)).scalar_one()
        rows = (await s.execute(text(f"SELECT {_SUMMARY_COLS} FROM properties p WHERE {w} ORDER BY {order} "
                                     "LIMIT :lim OFFSET :off"),
                                {**params, "lim": q["page_size"], "off": (q["page"] - 1) * q["page_size"]})).all()
        items = [dict(r._mapping) for r in rows]
        am = await _amenities_for(s, [i["property_id"] for i in items])
    for i in items:
        i["amenities"] = am[i["property_id"]]
    return items, total


async def taken_property_ids(check_in: date, check_out: date) -> list[str]:
    async with get_mysql_sessionmaker()() as s:
        rows = (await s.execute(text(
            "SELECT DISTINCT property_id FROM reservations WHERE status IN ('PENDING','CONFIRMED') "
            "AND check_in < :co AND :ci < check_out UNION "
            "SELECT DISTINCT property_id FROM availability_blocks WHERE status='BLOCKED' "
            "AND start_date < :co AND :ci < end_date"), {"ci": check_in, "co": check_out})).all()
    return [r[0] for r in rows]


async def search_mongo(q: dict[str, Any], statuses: list[str]) -> tuple[list[dict[str, Any]], int]:
    """Strategy `mongo`: filter/sort/paginate on the denormalised `property_search` collection.

    Availability is transactional data that lives in MySQL, so the taken property ids come from MySQL and
    are excluded with $nin. Collation strength 1 = case/accent-insensitive, the same as MySQL's default.
    """
    f: dict[str, Any] = {"status": {"$in": statuses}}
    if q.get("city"):
        f["city"] = q["city"]
    if q.get("guests"):
        f["capacity"] = {"$gte": q["guests"]}
    price = {}
    if q.get("min_price") is not None:
        price["$gte"] = q["min_price"]
    if q.get("max_price") is not None:
        price["$lte"] = q["max_price"]
    if price:
        f["nightly_price"] = price
    if q.get("property_types"):
        f["property_type"] = {"$in": q["property_types"]}
    if q.get("min_rating") is not None:
        f["rating"] = {"$gte": q["min_rating"]}
    if q.get("host_id"):
        f["host_id"] = q["host_id"]
    if q.get("amenities"):
        f["amenities"] = {"$all": q["amenities"]}
    if q.get("text"):
        rx = {"$regex": re.escape(q["text"]), "$options": "i"}
        f["$or"] = [{"title": rx}, {"neighborhood": rx}]
    if q.get("check_in"):
        taken = await taken_property_ids(q["check_in"], q["check_out"])
        if taken:
            f["property_id"] = {"$nin": taken}
    sort = {"relevance": [("rating", -1), ("review_count", -1), ("property_id", 1)],
            "rating": [("rating", -1), ("nightly_price", 1), ("property_id", 1)],
            "price_asc": [("nightly_price", 1), ("property_id", 1)],
            "price_desc": [("nightly_price", -1), ("property_id", 1)]}[q["sort"]]
    col = get_mongo_db().property_search
    coll = {"locale": "en", "strength": 1}
    total = await col.count_documents(f, collation=coll)
    cur = (col.find(f, {"_id": 0}, collation=coll).sort(sort).skip((q["page"] - 1) * q["page_size"])
           .limit(q["page_size"]))
    items = []
    async for d in cur:
        items.append({
            k: d.get(k)
            for k in (
                "property_id", "host_id", "title", "city", "neighborhood",
                "latitude", "longitude", "property_type", "capacity", "bedrooms",
                "nightly_price", "rating", "review_count", "amenities", "status"
            )
        })
    return items, total


# ============================================================================ Mongo property_search sync
async def build_search_doc(pid: str) -> dict[str, Any] | None:
    p = await get_property(pid)
    if p is None or p["status"] == "DELETED":
        return None
    doc = {
        k: p[k]
        for k in (
            "property_id", "host_id", "title", "city", "neighborhood",
            "latitude", "longitude", "property_type", "capacity", "bedrooms",
            "nightly_price", "cleaning_fee", "amenities", "rating",
            "review_count", "status", "version"
        )
    }
    if p["latitude"] is not None and p["longitude"] is not None:
        doc["location"] = {"type": "Point", "coordinates": [p["longitude"], p["latitude"]]}
    doc["synced_at"] = datetime.now(UTC)
    return doc


async def sync_search_doc(pid: str) -> str:
    """Make Mongo match MySQL for one property. Idempotent: it always copies the CURRENT row, so an old,
    duplicated or reordered event can never move the copy backwards. Returns UPSERTED or DELETED."""
    doc = await build_search_doc(pid)
    col = get_mongo_db().property_search
    if doc is None:
        await col.delete_one({"property_id": pid})
        return "DELETED"
    await col.replace_one({"property_id": pid}, doc, upsert=True)
    return "UPSERTED"


# ============================================================================ saved properties
async def set_saved(guest_id: str, pid: str, saved: bool) -> bool:
    """Returns True when the saved state actually changed."""
    async with get_mysql_sessionmaker()() as s:
        async with s.begin():
            st = (await s.execute(text("SELECT status FROM properties WHERE property_id=:p"), {"p": pid})).scalar()
            if st is None or st == "DELETED":
                raise NotFound
            if saved:
                res = await s.execute(text("INSERT IGNORE INTO saved_properties (guest_id, property_id) "
                                           "VALUES (:g, :p)"), {"g": guest_id, "p": pid})
            else:
                res = await s.execute(text("DELETE FROM saved_properties WHERE guest_id=:g AND property_id=:p"),
                                      {"g": guest_id, "p": pid})
            return res.rowcount > 0


async def list_saved(guest_id: str, page: int, page_size: int) -> tuple[list[dict[str, Any]], int]:
    async with get_mysql_sessionmaker()() as s:
        total = (await s.execute(text(
            "SELECT COUNT(*) FROM saved_properties sp JOIN properties p USING (property_id) "
            "WHERE sp.guest_id=:g AND p.status <> 'DELETED'"), {"g": guest_id})).scalar_one()
        rows = (await s.execute(text(
            f"SELECT {_SUMMARY_COLS} FROM saved_properties sp JOIN properties p USING (property_id) "
            "WHERE sp.guest_id=:g AND p.status <> 'DELETED' ORDER BY sp.saved_datetime DESC, p.property_id "
            "LIMIT :lim OFFSET :off"), {"g": guest_id, "lim": page_size, "off": (page - 1) * page_size})).all()
        items = [dict(r._mapping) for r in rows]
        am = await _amenities_for(s, [i["property_id"] for i in items])
    for i in items:
        i["amenities"] = am[i["property_id"]]
    return items, total


# ============================================================================ availability
_BLOCK_COLS = "availability_id, property_id, start_date, end_date, status, source, note, version"


async def availability_view(pid: str, include_notes: bool) -> dict[str, Any]:
    async with get_mysql_sessionmaker()() as s:
        if (await s.execute(text("SELECT 1 FROM properties WHERE property_id=:p AND status <> 'DELETED'"),
                            {"p": pid})).first() is None:
            raise NotFound
        rows = (await s.execute(text(
            f"SELECT {_BLOCK_COLS} FROM availability_blocks WHERE property_id=:p AND end_date >= UTC_DATE() "
            "ORDER BY start_date, availability_id"), {"p": pid})).all()
        taken = (await s.execute(text(
            "SELECT check_in, check_out, 'reservation' AS source FROM reservations WHERE property_id=:p "
            "AND status IN ('PENDING','CONFIRMED') AND check_out >= UTC_DATE() "
            "UNION ALL SELECT start_date, end_date, 'block' FROM availability_blocks WHERE property_id=:p "
            "AND status='BLOCKED' AND end_date >= UTC_DATE() ORDER BY 1"), {"p": pid})).all()
    blocks = [dict(r._mapping) for r in rows]
    if not include_notes:  # a guest sees WHEN it is blocked, never the host's private note
        blocks = [dict(b, note=None) for b in blocks if b["status"] == "BLOCKED"]
    return {"blocks": blocks,
            "taken_ranges": [{"check_in": r[0], "check_out": r[1], "source": r[2]} for r in taken]}


async def _assert_free(s, pid: str, start: date, end: date, ignore_block: str | None = None) -> None:
    """Called while holding the property row lock. Raises DateConflict when the range is taken."""
    res = (await s.execute(text(
        "SELECT check_in, check_out, status FROM reservations WHERE property_id=:p "
        "AND status IN ('PENDING','CONFIRMED') AND check_in < :e AND :s < check_out LIMIT 1"),
        {"p": pid, "s": start, "e": end})).first()
    if res is not None:
        raise DateConflict(f"Dates {start}..{end} overlap a {res[2]} reservation ({res[0]}..{res[1]})")
    blk = (await s.execute(text(
        "SELECT start_date, end_date FROM availability_blocks WHERE property_id=:p AND status='BLOCKED' "
        "AND start_date < :e AND :s < end_date AND availability_id <> :ig LIMIT 1"),
        {"p": pid, "s": start, "e": end, "ig": ignore_block or ""})).first()
    if blk is not None:
        raise DateConflict(f"Dates {start}..{end} overlap an existing block ({blk[0]}..{blk[1]})")


async def availability_write(pid: str, host_id: str, action: str, *, start: date | None, end: date | None,
                             availability_id: str | None, version: int | None, note: str | None) -> dict[str, Any]:
    """block | unblock | update, in ONE transaction (PDF 13.3).

    1. SELECT ... FROM properties WHERE property_id=? FOR UPDATE: the SAME row lock the booking worker takes, so
       a block and a booking for one property are serialised.
    2. check overlap with PENDING/CONFIRMED reservations and other blocks -> DateConflict.
    3. UPDATE availability_blocks ... WHERE availability_id=? AND version=? (0 rows -> VersionConflict).
    """
    async with get_mysql_sessionmaker()() as s:
        async with s.begin():
            prop = (await s.execute(text("SELECT host_id, status FROM properties WHERE property_id=:p FOR UPDATE"),
                                    {"p": pid})).first()
            if prop is None or prop[1] == "DELETED":
                raise NotFound
            if prop[0] != host_id:
                raise Forbidden

            if action == "block":
                await _assert_free(s, pid, start, end)
                availability_id = new_id()
                await s.execute(text(
                    "INSERT INTO availability_blocks (availability_id, property_id, start_date, end_date, status, "
                    "source, note) VALUES (:a, :p, :s, :e, 'BLOCKED', 'HOST', :n)"),
                    {"a": availability_id, "p": pid, "s": start, "e": end, "n": note})
            else:
                cur = (await s.execute(text(f"SELECT {_BLOCK_COLS} FROM availability_blocks "
                                            "WHERE availability_id=:a AND property_id=:p"),
                                       {"a": availability_id, "p": pid})).first()
                if cur is None:
                    raise NotFound
                cur = dict(cur._mapping)
                if cur["version"] != version:
                    raise VersionConflict(cur["version"])
                if action == "unblock":
                    res = await s.execute(text(
                        "UPDATE availability_blocks SET status='AVAILABLE', version = version + 1 "
                        "WHERE availability_id=:a AND version=:v"), {"a": availability_id, "v": version})
                else:  # update
                    ns, ne = start or cur["start_date"], end or cur["end_date"]
                    if ne <= ns:
                        raise DateConflict("end_date must be after start_date")
                    if cur["status"] == "BLOCKED":
                        await _assert_free(s, pid, ns, ne, ignore_block=availability_id)
                    res = await s.execute(text(
                        "UPDATE availability_blocks SET start_date=:s, end_date=:e, note=:n, version = version + 1 "
                        "WHERE availability_id=:a AND version=:v"),
                        {"s": ns, "e": ne, "n": note if note is not None else cur["note"], "a": availability_id,
                         "v": version})
                if res.rowcount == 0:
                    raise VersionConflict(cur["version"])
            row = (await s.execute(text(f"SELECT {_BLOCK_COLS} FROM availability_blocks WHERE availability_id=:a"),
                                   {"a": availability_id})).first()
    return dict(row._mapping)


# ============================================================================ ratings (property-rating-updater)
async def recompute_rating(pid: str) -> tuple[float | None, int] | None:
    """Recompute rating/review_count from Mongo `reviews` and store them. Idempotent. None if no such property.

    `version` is NOT bumped: a new review must not make a host's open edit form fail with VERSION_CONFLICT."""
    agg = await get_mongo_db().reviews.aggregate(
        [{"$match": {"property_id": pid}}, {"$group": {"_id": None, "avg": {"$avg": "$rating"}, "n": {"$sum": 1}}}]
    ).to_list(1)
    avg, n = (round(agg[0]["avg"], 2), agg[0]["n"]) if agg else (None, 0)
    async with get_mysql_sessionmaker()() as s:
        res = await s.execute(text("UPDATE properties SET rating=:r, review_count=:n WHERE property_id=:p"),
                              {"r": avg, "n": n, "p": pid})
        await s.commit()
        exists = res.rowcount > 0 or (await s.execute(text("SELECT 1 FROM properties WHERE property_id=:p"),
                                                      {"p": pid})).first() is not None
    return (avg, n) if exists else None
