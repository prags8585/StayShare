"""Data access layer for ai-service and the agents: ALL database reads/writes go through here (PDF 3.1).

Reads (read-only, other owners' data): MySQL properties, property_amenities, hosts, reservations,
availability_blocks; Mongo reviews.  Writes (owner E only): Mongo ai_tasks, ai_plans, debate_messages, ai_feedback,
agent_versions, benchmark_runs.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any

from pymongo.errors import DuplicateKeyError
from sqlalchemy import bindparam, text

from app.scoring.core import Prop, Review
from app.scoring.versions import DEFAULT_VERSIONS, default_config
from stayshare_common.db import get_mongo_db, get_mysql_sessionmaker
from stayshare_common.timeutil import utcnow

POOL_ID = "seed-v1"
_STATIC_TTL_S = 30.0
_static: tuple[float, list[Prop]] | None = None


def db():
    return get_mongo_db()


# --------------------------------------------------------------------------------------------- property pool


async def _load_static() -> list[Prop]:
    async with get_mysql_sessionmaker()() as s:
        rows = (await s.execute(text(
            "SELECT p.property_id, p.host_id, p.title, p.city, p.neighborhood, p.property_type, p.capacity, "
            "p.nightly_price, p.cleaning_fee, p.rating, p.review_count, p.latitude, p.longitude, p.status, "
            "h.response_rate FROM properties p JOIN hosts h ON h.host_id = p.host_id WHERE p.status = 'ACTIVE'"
        ))).all()
        amen = (await s.execute(text("SELECT property_id, amenity FROM property_amenities"))).all()
        cancels = (await s.execute(text(
            "SELECT p.host_id, SUM(r.status = 'CANCELLED' AND r.cancellation_reason LIKE 'Host cancelled%'), "
            "COUNT(*) FROM reservations r JOIN properties p ON p.property_id = r.property_id GROUP BY p.host_id"
        ))).all()
    amenities: dict[str, set[str]] = {}
    for pid, a in amen:
        amenities.setdefault(pid, set()).add(a)
    host_cancel = {h: (int(c or 0), int(n or 0)) for h, c, n in cancels}
    reviews: dict[str, list[Review]] = {}
    async for d in db().reviews.find({}, {"property_id": 1, "rating": 1, "review_text": 1, "created_datetime": 1}):
        reviews.setdefault(d["property_id"], []).append(
            Review(int(d.get("rating") or 0), d.get("review_text") or "", d.get("created_datetime")))
    pool = []
    for r in rows:
        c, n = host_cancel.get(r.host_id, (0, 0))
        pool.append(Prop(
            property_id=r.property_id, host_id=r.host_id, title=r.title, city=r.city, neighborhood=r.neighborhood,
            property_type=r.property_type, capacity=int(r.capacity), nightly_price=float(r.nightly_price),
            cleaning_fee=float(r.cleaning_fee), rating=float(r.rating) if r.rating is not None else None,
            review_count=int(r.review_count), amenities=amenities.get(r.property_id, set()),
            lat=float(r.latitude) if r.latitude is not None else None,
            lon=float(r.longitude) if r.longitude is not None else None, status=r.status,
            host_response_rate=float(r.response_rate) if r.response_rate is not None else None,
            host_cancellations=c, host_reservations=n, reviews=reviews.get(r.property_id, [])))
    return pool


async def taken_property_ids(check_in: str | date | None, check_out: str | date | None) -> set[str]:
    """Properties with a PENDING/CONFIRMED reservation or a BLOCKED block overlapping [check_in, check_out)."""
    if not check_in or not check_out:
        return set()
    async with get_mysql_sessionmaker()() as s:
        rows = (await s.execute(text(
            "SELECT property_id FROM reservations WHERE status IN ('PENDING','CONFIRMED') "
            "AND check_in < :co AND :ci < check_out "
            "UNION SELECT property_id FROM availability_blocks WHERE status = 'BLOCKED' "
            "AND start_date < :co AND :ci < end_date"), {"ci": str(check_in), "co": str(check_out)})).all()
    return {r[0] for r in rows}


async def load_pool(check_in: str | None, check_out: str | None, fresh: bool = False) -> list[Prop]:
    """The seed-v1 pool with `available` set for the requested dates. Static parts are cached for 30 s."""
    global _static
    if fresh or _static is None or time.monotonic() - _static[0] > _STATIC_TTL_S:
        _static = (time.monotonic(), await _load_static())
    taken = await taken_property_ids(check_in, check_out)
    out = []
    for p in _static[1]:
        q = Prop(**{**p.__dict__})
        q.available = p.property_id not in taken
        out.append(q)
    return out


async def property_summaries(ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    async with get_mysql_sessionmaker()() as s:
        rows = (await s.execute(text(
            "SELECT property_id, title, city, neighborhood, property_type, nightly_price, rating, review_count, "
            "capacity FROM properties WHERE property_id IN :ids").bindparams(bindparam("ids", expanding=True)),
            {"ids": ids})).all()
    return {r.property_id: {"property_id": r.property_id, "title": r.title, "city": r.city,
                            "neighborhood": r.neighborhood, "property_type": r.property_type,
                            "nightly_price": float(r.nightly_price),
                            "rating": float(r.rating) if r.rating is not None else None,
                            "review_count": int(r.review_count), "capacity": int(r.capacity)} for r in rows}


# --------------------------------------------------------------------------------------------- tasks + plans


async def insert_task(doc: dict[str, Any]) -> None:
    await db().ai_tasks.insert_one(doc)


async def get_task(task_id: str) -> dict[str, Any] | None:
    return await db().ai_tasks.find_one({"task_id": task_id}, {"_id": 0})


async def get_task_by_trace(trace_id: str) -> dict[str, Any] | None:
    return await db().ai_tasks.find_one({"trace_id": trace_id}, {"_id": 0})


async def update_task(task_id: str, sets: dict[str, Any], push: dict[str, Any] | None = None) -> dict | None:
    update: dict[str, Any] = {"$set": {**sets, "updated_at": utcnow()}}
    if push:
        update["$push"] = push
    return await db().ai_tasks.find_one_and_update({"task_id": task_id}, update, projection={"_id": 0},
                                                   return_document=True)


async def tasks_past_deadline(statuses: list[str], now: datetime) -> list[dict[str, Any]]:
    return [t async for t in db().ai_tasks.find({"status": {"$in": statuses}, "deadline_at": {"$lte": now}},
                                                {"_id": 0})]


async def get_plan(plan_id: str) -> dict[str, Any] | None:
    return await db().ai_plans.find_one({"plan_id": plan_id}, {"_id": 0})


async def insert_plan_if_missing(plan: dict[str, Any]) -> bool:
    try:
        await db().ai_plans.insert_one(dict(plan))
        return True
    except DuplicateKeyError:
        return False


# --------------------------------------------------------------------------------------------- debate messages


async def save_debate_message(*, trace_id: str, task_id: str, round_: str, agent: str, kind: str,
                              payload: dict[str, Any], event_id: str) -> bool:
    """Append one debate message. False if this event_id was already stored (redelivery)."""
    try:
        await db().debate_messages.insert_one({"trace_id": trace_id, "task_id": task_id, "round": round_,
                                               "agent": agent, "kind": kind, "payload": payload,
                                               "event_id": event_id, "created_at": utcnow()})
        return True
    except DuplicateKeyError:
        return False


async def debate_messages(trace_id: str, after: datetime | None = None) -> list[dict[str, Any]]:
    q: dict[str, Any] = {"trace_id": trace_id}
    if after is not None:
        q["created_at"] = {"$gte": after}  # ties are de-duplicated by event_id
    return [d async for d in db().debate_messages.find(q, {"_id": 0}).sort([("created_at", 1), ("event_id", 1)])]


async def messages_by_event_ids(ids: list[str]) -> list[dict[str, Any]]:
    return [d async for d in db().debate_messages.find({"event_id": {"$in": ids}}, {"_id": 0})]


# --------------------------------------------------------------------------------------------- versions + feedback


async def ensure_default_versions() -> None:
    for version, spec in DEFAULT_VERSIONS.items():
        await db().agent_versions.update_one(
            {"version": version},
            {"$setOnInsert": {"version": version, "agent": spec["agent"], "config": spec["config"],
                              "status": spec.get("status", "ACTIVE"),
                              "metrics": {}, "approved_by": None if spec.get("status") else "seed (v1 defaults)",
                              "derived_from": spec.get("derived_from"), "reason": spec.get("reason"),
                              "created_at": utcnow()}}, upsert=True)


async def active_versions() -> dict[str, str]:
    out = {spec["agent"]: v for v, spec in DEFAULT_VERSIONS.items() if spec.get("status", "ACTIVE") == "ACTIVE"}
    async for d in db().agent_versions.find({"status": "ACTIVE"}, {"_id": 0, "agent": 1, "version": 1}):
        out[d["agent"]] = d["version"]
    return out


async def version_config(version: str) -> dict[str, Any]:
    d = await db().agent_versions.find_one({"version": version}, {"_id": 0, "config": 1})
    return d["config"] if d else default_config(version)


async def list_versions() -> list[dict[str, Any]]:
    return [d async for d in db().agent_versions.find({}, {"_id": 0}).sort([("agent", 1), ("version", 1)])]


async def get_version(version: str) -> dict[str, Any] | None:
    return await db().agent_versions.find_one({"version": version}, {"_id": 0})


async def set_version_status(version: str, status: str, approved_by: str | None = None) -> None:
    sets: dict[str, Any] = {"status": status, "updated_at": utcnow()}
    if approved_by:
        sets["approved_by"] = approved_by
    await db().agent_versions.update_one({"version": version}, {"$set": sets})


async def retire_other_active(agent: str, keep: str) -> None:
    await db().agent_versions.update_many({"agent": agent, "status": "ACTIVE", "version": {"$ne": keep}},
                                          {"$set": {"status": "RETIRED", "updated_at": utcnow()}})


async def insert_feedback(doc: dict[str, Any]) -> None:
    await db().ai_feedback.insert_one(doc)
