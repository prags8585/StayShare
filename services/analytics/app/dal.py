"""Data access layer for analytics-service: ALL database reads go through here (PDF 3.1).

analytics-service only READS other owners' data (MySQL reservations/properties/saved_properties/hosts/guests; Mongo
event_log, traces, dlq_messages, reviews, messages, ai_*, debate_messages, benchmark_runs). Its only write is Kafka
(/events/ingest -> property.viewed, ui.metrics); analytics-worker writes Mongo event_log.

Time windows on event_log use `received_at` (a datetime); the envelope `timestamp` is stored as an ISO string.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text

from stayshare_common.db import get_mongo_db, get_mysql_sessionmaker
from stayshare_common.timeutil import utcnow

BOOKED = ("PENDING", "CONFIRMED", "COMPLETED")
STAYED = ("CONFIRMED", "COMPLETED")


def db():
    return get_mongo_db()


async def sql(query: str, params: dict[str, Any] | None = None, expanding: tuple[str, ...] = ()) -> list[Any]:
    stmt = text(query)
    if expanding:
        stmt = stmt.bindparams(*(bindparam(k, expanding=True) for k in expanding))
    async with get_mysql_sessionmaker()() as s:
        return list((await s.execute(stmt, params or {})).all())


def since(days: int) -> datetime:
    return utcnow() - timedelta(days=days)


# --------------------------------------------------------------------------------------------- properties / hosts


async def host_property_ids(host_id: str) -> list[str]:
    return [r[0] for r in await sql("SELECT property_id FROM properties WHERE host_id = :h AND status <> 'DELETED'",
                                    {"h": host_id})]


async def host_exists(host_id: str) -> dict[str, Any] | None:
    rows = await sql("SELECT host_id, name, response_rate, response_time_minutes, host_since FROM hosts "
                     "WHERE host_id = :h", {"h": host_id})
    return rows[0]._asdict() if rows else None


async def guest_exists(guest_id: str) -> bool:
    return bool(await sql("SELECT 1 FROM guests WHERE guest_id = :g", {"g": guest_id}))


async def property_titles(ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    rows = await sql("SELECT property_id, title, city, nightly_price FROM properties WHERE property_id IN :ids",
                     {"ids": ids}, expanding=("ids",))
    return {r.property_id: {"title": r.title, "city": r.city, "nightly_price": float(r.nightly_price)} for r in rows}


# --------------------------------------------------------------------------------------------- event_log counts


async def count_events_by_entity(event_type: str, days: int, entity_ids: list[str] | None = None,
                                 extra: dict[str, Any] | None = None) -> dict[str, int]:
    match: dict[str, Any] = {"event_type": event_type, "received_at": {"$gte": since(days)}, **(extra or {})}
    if entity_ids is not None:
        match["payload.property_id"] = {"$in": entity_ids}
    cur = db().event_log.aggregate([{"$match": match},
                                    {"$group": {"_id": "$payload.property_id", "n": {"$sum": 1}}}])
    return {d["_id"]: d["n"] async for d in cur if d["_id"]}


async def events_by_topic(days: int | None = None) -> list[dict[str, Any]]:
    match = {"received_at": {"$gte": since(days)}} if days else {}
    cur = db().event_log.aggregate([{"$match": match}, {"$group": {"_id": "$topic", "n": {"$sum": 1}}},
                                    {"$sort": {"n": -1}}])
    return [{"topic": d["_id"], "count": d["n"]} async for d in cur]


async def events_per_minute(minutes: int) -> list[dict[str, Any]]:
    cur = db().event_log.aggregate([
        {"$match": {"received_at": {"$gte": utcnow() - timedelta(minutes=minutes)}}},
        {"$group": {"_id": {"$dateTrunc": {"date": "$received_at", "unit": "minute"}}, "n": {"$sum": 1}}},
        {"$sort": {"_id": 1}}])
    return [{"minute": d["_id"], "events": d["n"]} async for d in cur]


async def trace_status_counts(days: int) -> list[dict[str, Any]]:
    cur = db().traces.aggregate([
        {"$match": {"timestamp": {"$gte": since(days)}, "status": {"$in": ["RETRY", "ERROR", "DLQ", "TIMEOUT",
                                                                          "DUPLICATE_SKIPPED"]}}},
        {"$group": {"_id": {"service": "$service", "status": "$status"}, "n": {"$sum": 1}}}, {"$sort": {"n": -1}}])
    return [{"service": d["_id"]["service"], "status": d["_id"]["status"], "count": d["n"]} async for d in cur]


async def dlq_summary(limit: int = 10) -> dict[str, Any]:
    by_reason = {d["_id"]: d["n"] async for d in db().dlq_messages.aggregate(
        [{"$group": {"_id": "$reason", "n": {"$sum": 1}}}])}
    recent = [d async for d in db().dlq_messages.find({}, {"_id": 0, "raw": 0}).sort("timestamp", -1).limit(limit)]
    return {"total": sum(by_reason.values()), "by_reason": by_reason, "recent": recent}


async def workflow_latency(start_type: str, end_type: str, days: int, limit: int = 500) -> list[float]:
    """Seconds from the first `start_type` to the first `end_type` of the same trace (event_log)."""
    cur = db().event_log.aggregate([
        {"$match": {"event_type": {"$in": [start_type, end_type]}, "received_at": {"$gte": since(days)}}},
        {"$group": {"_id": "$trace_id",
                    "start": {"$min": {"$cond": [{"$eq": ["$event_type", start_type]}, "$received_at", None]}},
                    "end": {"$min": {"$cond": [{"$eq": ["$event_type", end_type]}, "$received_at", None]}}}},
        {"$match": {"start": {"$ne": None}, "end": {"$ne": None}}},
        {"$project": {"s": {"$divide": [{"$subtract": ["$end", "$start"]}, 1000]}}},
        {"$match": {"s": {"$gte": 0}}}, {"$limit": limit}])
    return [d["s"] async for d in cur]


async def ui_metric_values(metric: str, days: int) -> list[float]:
    cur = db().event_log.find({"event_type": "ui.metrics", "payload.metric": metric,
                               "received_at": {"$gte": since(days)}}, {"payload.value": 1}).limit(5000)
    return [float(d["payload"]["value"]) async for d in cur if isinstance(d["payload"].get("value"), int | float)]


# --------------------------------------------------------------------------------------------- traces


async def trace_entries(trace_id: str) -> dict[str, list[dict[str, Any]]]:
    events = [d async for d in db().event_log.find({"trace_id": trace_id}, {"_id": 0}).sort("received_at", 1)]
    steps = [d async for d in db().traces.find({"trace_id": trace_id}, {"_id": 0}).sort("timestamp", 1)]
    dlq = [d async for d in db().dlq_messages.find({"trace_id": trace_id}, {"_id": 0})]
    return {"events": events, "steps": steps, "dlq": dlq}


async def recent_traces(limit: int, event_type: str | None = None) -> list[dict[str, Any]]:
    match: dict[str, Any] = {"trace_id": {"$exists": True}}
    if event_type:
        match["event_type"] = {"$regex": f"^{event_type}"}
    cur = db().event_log.aggregate([
        {"$match": match}, {"$sort": {"received_at": -1}}, {"$limit": 5000},
        {"$group": {"_id": "$trace_id", "last": {"$max": "$received_at"}, "first": {"$min": "$received_at"},
                    "events": {"$sum": 1}, "types": {"$addToSet": "$event_type"}}},
        {"$sort": {"last": -1}}, {"$limit": limit}])
    return [{"trace_id": d["_id"], "first": d["first"], "last": d["last"], "events": d["events"],
             "types": sorted(d["types"])} async for d in cur]


# --------------------------------------------------------------------------------------------- AI collections


async def ai_tasks(query: dict[str, Any], fields: dict[str, Any], limit: int = 500) -> list[dict[str, Any]]:
    return [t async for t in db().ai_tasks.find(query, {"_id": 0, **fields}).sort("created_at", -1).limit(limit)]


async def debate_counts(trace_ids: list[str]) -> dict[str, Any]:
    votes = {d["_id"] or "?": d["n"] async for d in db().debate_messages.aggregate([
        {"$match": {"trace_id": {"$in": trace_ids}, "kind": "VOTE"}},
        {"$group": {"_id": "$payload.vote.choice", "n": {"$sum": 1}}}])}
    kinds = {d["_id"]: d["n"] async for d in db().debate_messages.aggregate([
        {"$match": {"trace_id": {"$in": trace_ids}}}, {"$group": {"_id": "$kind", "n": {"$sum": 1}}}])}
    return {"votes": votes, "kinds": kinds}


async def opinion_times(trace_ids: list[str]) -> list[dict[str, Any]]:
    cur = db().debate_messages.find({"trace_id": {"$in": trace_ids}, "kind": {"$in": ["OPINION", "CHALLENGE",
                                                                                     "VOTE", "VERDICT",
                                                                                     "EXPLANATION", "TIMEOUT"]}},
                                    {"_id": 0, "trace_id": 1, "agent": 1, "kind": 1, "created_at": 1})
    return [d async for d in cur]


async def latest_benchmarks() -> list[dict[str, Any]]:
    cur = db().benchmark_runs.aggregate([
        {"$sort": {"created_at": -1}},
        {"$group": {"_id": {"configuration": "$configuration", "labels": "$labels",
                            "matcher": "$agent_versions.matcher", "risk": "$agent_versions.risk"},
                    "metrics": {"$first": "$metrics"}, "created_at": {"$first": "$created_at"}}},
        {"$sort": {"_id.labels": 1, "_id.configuration": 1}}])
    return [{**d["_id"], "metrics": d["metrics"], "created_at": d["created_at"]} async for d in cur]


async def review_ratings_by_month(property_ids: list[str]) -> list[dict[str, Any]]:
    cur = db().reviews.aggregate([
        {"$match": {"property_id": {"$in": property_ids}}},
        {"$group": {"_id": {"$dateToString": {"format": "%Y-%m", "date": "$created_datetime"}},
                    "avg": {"$avg": "$rating"}, "n": {"$sum": 1}}}, {"$sort": {"_id": 1}}])
    return [{"month": d["_id"], "avg_rating": round(d["avg"], 2), "reviews": d["n"]} async for d in cur]


async def host_reply_minutes(host_id: str, limit: int = 300) -> list[float]:
    """Measured: minutes from a guest's message to the host's next message in the same thread."""
    threads = [t["thread_id"] async for t in db().message_threads.find({"participant_ids": host_id},
                                                                         {"thread_id": 1}).limit(200)]
    out: list[float] = []
    for tid in threads:
        msgs = [m async for m in db().messages.find({"thread_id": tid}, {"sender_id": 1, "timestamp": 1})
                .sort("timestamp", 1)]
        waiting = None
        for m in msgs:
            if m["sender_id"] != host_id and waiting is None:
                waiting = m["timestamp"]
            elif m["sender_id"] == host_id and waiting is not None:
                out.append((m["timestamp"] - waiting).total_seconds() / 60)
                waiting = None
        if len(out) >= limit:
            break
    return out
