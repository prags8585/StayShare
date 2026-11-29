"""Business logic for analytics-service: event ingest and every dashboard (PDF Section 8, main.md 8.4 + Phase 6).

All numbers come from live data: MySQL records, Kafka events stored in Mongo event_log, service trace steps, DLQ
records and the AI collections. Nothing here is a static sample.
"""

from __future__ import annotations

import statistics
from datetime import timedelta
from typing import Any

from app import dal
from app.lag import consumer_lag
from stayshare_common.auth import Actor
from stayshare_common.envelope import EnvelopeError, make_event
from stayshare_common.errors import ApiError
from stayshare_common.kafka import EventProducer
from stayshare_common.timeutil import iso_z, utcnow
from stayshare_common.topics import Topics

INGESTABLE = {Topics.PROPERTY_VIEWED: "property", Topics.UI_METRICS: "metric"}
_producer: EventProducer | None = None


async def producer() -> EventProducer:
    global _producer
    if _producer is None:
        p = EventProducer()
        await p.start()
        _producer = p
    return _producer


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return round(v[min(len(v) - 1, int(len(v) * p))], 3)


def summary(values: list[float]) -> dict[str, Any]:
    return {"n": len(values), "p50": pct(values, 0.5), "p95": pct(values, 0.95), "p99": pct(values, 0.99),
            "mean": round(statistics.fmean(values), 3) if values else None}


# --------------------------------------------------------------------------------------------- ingest


async def ingest(body: dict[str, Any], actor: Actor) -> dict[str, Any]:
    """Browser events -> Kafka (property.viewed, ui.metrics). The guest id comes from the token, not the client."""
    event_type = body.get("event_type")
    if event_type not in INGESTABLE:
        raise ApiError(400, "VALIDATION_ERROR", f"event_type must be one of {sorted(INGESTABLE)}")
    payload = dict(body.get("payload") or {})
    if event_type == Topics.PROPERTY_VIEWED:
        payload["guest_id"] = actor.id if actor.role == "guest" else None
        if payload.get("source") not in ("search", "detail", "ai"):
            raise ApiError(400, "VALIDATION_ERROR", "source must be search, detail or ai")
        entity_id = str(payload.get("property_id") or "")
    else:
        if not isinstance(payload.get("value"), int | float):
            raise ApiError(400, "VALIDATION_ERROR", "value must be a number")
        payload.setdefault("context", {})
        entity_id = str(payload.get("metric") or "metric")
    try:
        env = make_event(event_type, INGESTABLE[event_type], entity_id, payload, actor_id=actor.actor_id)
    except EnvelopeError as e:
        raise ApiError(400, "VALIDATION_ERROR", str(e)) from e
    try:
        await (await producer()).publish(env)
    except Exception as e:  # noqa: BLE001
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Kafka is not reachable") from e
    return {"event_id": env.event_id, "trace_id": env.trace_id}


# --------------------------------------------------------------------------------------------- properties, funnel, geo


async def top_properties(metric: str, days: int, limit: int) -> list[dict[str, Any]]:
    if metric == "views":
        counts = await dal.count_events_by_entity(Topics.PROPERTY_VIEWED, days)
    elif metric == "bookings":
        rows = await dal.sql("SELECT property_id, COUNT(*) n FROM reservations WHERE booking_datetime >= :s "
                             "AND status IN :st GROUP BY property_id", {"s": dal.since(days), "st": list(dal.BOOKED)},
                             expanding=("st",))
        counts = {r.property_id: r.n for r in rows}
    else:
        rows = await dal.sql("SELECT property_id, COUNT(*) n FROM saved_properties WHERE saved_datetime >= :s "
                             "GROUP BY property_id", {"s": dal.since(days)})
        counts = {r.property_id: r.n for r in rows}
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    titles = await dal.property_titles([p for p, _ in top])
    return [{"property_id": p, "count": n, **titles.get(p, {})} for p, n in top]


async def funnel(property_ids: list[str] | None, days: int) -> dict[str, int]:
    views = await dal.count_events_by_entity(Topics.PROPERTY_VIEWED, days, property_ids)
    cond, params, exp = "", {"s": dal.since(days)}, ()
    if property_ids is not None:
        if not property_ids:
            return {"views": 0, "saves": 0, "requests": 0, "confirmed": 0}
        cond, params["ids"], exp = " AND property_id IN :ids", property_ids, ("ids",)
    saves = (await dal.sql(f"SELECT COUNT(*) FROM saved_properties WHERE saved_datetime >= :s{cond}",
                           params, exp))[0][0]
    req = await dal.sql(f"SELECT status, COUNT(*) n FROM reservations WHERE booking_datetime >= :s{cond} "
                        "GROUP BY status", params, exp)
    by = {r.status: r.n for r in req}
    return {"views": sum(views.values()), "saves": int(saves), "requests": int(sum(by.values())),
            "confirmed": int(by.get("CONFIRMED", 0) + by.get("COMPLETED", 0))}


async def geo(days: int) -> list[dict[str, Any]]:
    rows = await dal.sql("SELECT city, COUNT(*) listings, AVG(nightly_price) avg_price, AVG(rating) avg_rating "
                         "FROM properties WHERE status = 'ACTIVE' GROUP BY city ORDER BY city")
    booked = {r.city: r.n for r in await dal.sql(
        "SELECT p.city, COUNT(*) n FROM reservations r JOIN properties p ON p.property_id = r.property_id "
        "WHERE r.booking_datetime >= :s AND r.status IN :st GROUP BY p.city",
        {"s": dal.since(days), "st": list(dal.BOOKED)}, expanding=("st",))}
    views = await dal.count_events_by_entity(Topics.PROPERTY_VIEWED, days)
    city_of = {r.property_id: r.city for r in await dal.sql("SELECT property_id, city FROM properties")}
    vcity: dict[str, int] = {}
    for pid, n in views.items():
        vcity[city_of.get(pid, "?")] = vcity.get(city_of.get(pid, "?"), 0) + n
    return [{"city": r.city, "listings": r.listings, "avg_nightly_price": round(float(r.avg_price), 2),
             "avg_rating": round(float(r.avg_rating or 0), 2), "bookings": booked.get(r.city, 0),
             "views": vcity.get(r.city, 0)} for r in rows]


# --------------------------------------------------------------------------------------------- host dashboard


async def host_dashboard(host_id: str, actor: Actor, days: int = 30) -> dict[str, Any]:
    if actor.role == "host" and actor.id != host_id:
        raise ApiError(403, "FORBIDDEN", "Hosts can only see their own dashboard")
    host = await dal.host_exists(host_id)
    if host is None:
        raise ApiError(404, "NOT_FOUND", "Host not found")
    ids = await dal.host_property_ids(host_id)
    today = utcnow().date()
    occ = {}
    for label, start, end in (("last_30_days", today - timedelta(days=30), today),
                              ("next_30_days", today, today + timedelta(days=30))):
        nights = 0
        if ids:
            rows = await dal.sql(
                "SELECT GREATEST(check_in, :a) ci, LEAST(check_out, :b) co FROM reservations WHERE property_id IN :ids "
                "AND status IN :st AND check_in < :b AND :a < check_out",
                {"a": start, "b": end, "ids": ids, "st": list(dal.BOOKED)}, expanding=("ids", "st"))
            nights = sum((r.co - r.ci).days for r in rows)
        occ[label] = {"booked_nights": nights, "available_nights": len(ids) * 30,
                      "rate": round(nights / (len(ids) * 30), 3) if ids else 0.0}
    props = await dal.sql("SELECT property_id, title, nightly_price, rating, review_count, status FROM properties "
                          "WHERE host_id = :h AND status <> 'DELETED' ORDER BY title", {"h": host_id})
    revenue = await dal.sql(
        "SELECT DATE_FORMAT(check_in, '%Y-%m') m, SUM(total_price) revenue, COUNT(*) stays FROM reservations "
        "WHERE host_id = :h AND status IN ('CONFIRMED','COMPLETED') GROUP BY m ORDER BY m", {"h": host_id})
    cancels = await dal.sql(
        "SELECT DATE_FORMAT(booking_datetime, '%Y-%m') m, SUM(cancellation_reason LIKE 'Host%') host_cancelled, "
        "SUM(cancellation_reason IS NULL OR cancellation_reason NOT LIKE 'Host%') guest_cancelled FROM reservations "
        "WHERE host_id = :h AND status = 'CANCELLED' GROUP BY m ORDER BY m", {"h": host_id})
    per_prop = await dal.sql(
        "SELECT property_id, COUNT(*) bookings, SUM(CASE WHEN status IN ('CONFIRMED','COMPLETED') THEN total_price "
        "ELSE 0 END) revenue FROM reservations WHERE host_id = :h GROUP BY property_id", {"h": host_id})
    pp = {r.property_id: r for r in per_prop}
    views = await dal.count_events_by_entity(Topics.PROPERTY_VIEWED, 365, ids)
    measured = await dal.host_reply_minutes(host_id)
    active = [float(p.nightly_price) for p in props if p.status == "ACTIVE"]
    return {
        "host": {"host_id": host_id, "name": host["name"]},
        "listings": len(props),
        "occupancy": occ,
        "avg_nightly_price": round(statistics.fmean(active), 2) if active else None,
        "revenue_trend": [{"month": r.m, "revenue": float(r.revenue), "stays": r.stays} for r in revenue],
        "cancellations": [{"month": r.m, "host": int(r.host_cancelled or 0), "guest": int(r.guest_cancelled or 0)}
                          for r in cancels],
        "rating_trend": await dal.review_ratings_by_month(ids),
        "response": {"rate": float(host["response_rate"]), "profile_minutes": host["response_time_minutes"],
                     "measured_minutes": summary(measured)},
        "funnel": await funnel(ids, days),
        "funnel_days": days,
        "properties": [{"property_id": p.property_id, "title": p.title, "nightly_price": float(p.nightly_price),
                        "rating": float(p.rating) if p.rating is not None else None, "reviews": p.review_count,
                        "status": p.status, "views_365d": views.get(p.property_id, 0),
                        "bookings": int(pp[p.property_id].bookings) if p.property_id in pp else 0,
                        "revenue": float(pp[p.property_id].revenue or 0) if p.property_id in pp else 0.0}
                       for p in props],
    }


# --------------------------------------------------------------------------------------------- guest dashboard


async def guest_dashboard(guest_id: str, actor: Actor) -> dict[str, Any]:
    if actor.role == "guest" and actor.id != guest_id:
        raise ApiError(403, "FORBIDDEN", "Guests can only see their own dashboard")
    if not await dal.guest_exists(guest_id):
        raise ApiError(404, "NOT_FOUND", "Guest not found")
    since = dal.since(30)
    daily = {r.d: r.n for r in await dal.sql(
        "SELECT DATE(booking_datetime) d, COUNT(*) n FROM reservations WHERE guest_id = :g AND booking_datetime >= :s "
        "GROUP BY d", {"g": guest_id, "s": since})}
    today = utcnow().date()
    days = [today - timedelta(days=i) for i in range(29, -1, -1)]
    status = await dal.sql("SELECT status, COUNT(*) n FROM reservations WHERE guest_id = :g GROUP BY status",
                           {"g": guest_id})
    saved = await dal.sql("SELECT s.property_id, s.saved_datetime, p.title, p.city, p.nightly_price FROM "
                          "saved_properties s JOIN properties p ON p.property_id = s.property_id "
                          "WHERE s.guest_id = :g ORDER BY s.saved_datetime DESC", {"g": guest_id})
    save_events = await dal.db().event_log.count_documents(
        {"event_type": Topics.PROPERTY_SAVED, "payload.guest_id": guest_id, "received_at": {"$gte": since}})
    tasks = await dal.ai_tasks({"guest_id": guest_id}, {"result.measured_evidence": 1, "approval": 1, "status": 1})
    match = [e["match_score"] for t in tasks for e in (t.get("result") or {}).get("measured_evidence", [])
             if e.get("role") == "recommended" and isinstance(e.get("match_score"), int | float)]
    decisions: dict[str, int] = {}
    for t in tasks:
        d = (t.get("approval") or {}).get("decision") or ("AWAITING" if t["status"] == "AWAITING_APPROVAL" else None)
        if d:
            decisions[d] = decisions.get(d, 0) + 1
    return {
        "bookings_30_days": [{"date": d.isoformat(), "bookings": daily.get(d, 0)} for d in days],
        "bookings_30_days_total": sum(daily.values()),
        "status_summary": {r.status: r.n for r in status},
        "saved": {"count": len(saved), "saves_last_30_days": save_events,
                  "recent": [{"property_id": r.property_id, "title": r.title, "city": r.city,
                              "nightly_price": float(r.nightly_price), "saved_at": r.saved_datetime}
                             for r in saved[:10]]},
        "ai": {"recommendations": len(tasks), "avg_match_score": round(statistics.fmean(match), 3) if match else None,
               "approvals": decisions},
    }


# --------------------------------------------------------------------------------------------- platform


async def platform() -> dict[str, Any]:
    try:
        lag = await consumer_lag()
        lag_error = None
    except Exception as e:  # noqa: BLE001 - show the rest of the dashboard even if Kafka admin fails
        lag, lag_error = [], str(e)
    dlq = await dal.dlq_summary()
    booking = await dal.workflow_latency(Topics.BOOKING_REQUESTED, Topics.BOOKING_PENDING, 30)
    ai = await dal.workflow_latency(Topics.AI_REQUESTS, Topics.AI_RESULTS, 30)
    notif = await dal.ui_metric_values("notification_latency_ms", 30)
    per_min = await dal.events_per_minute(60)
    return {
        "events_by_topic": await dal.events_by_topic(),
        "events_by_topic_24h": await dal.events_by_topic(1),
        "consumer_lag": lag, "consumer_lag_error": lag_error,
        "active_lag_total": sum(g["lag"] for g in lag if g["active"]),
        "throughput_per_minute": [{"minute": iso_z(x["minute"]), "events": x["events"]} for x in per_min],
        "errors_and_retries": await dal.trace_status_counts(7),
        "dlq": dlq,
        "rejected_envelopes": dlq["by_reason"].get("INVALID_ENVELOPE", 0),
        "workflow_latency_s": {"booking_requested_to_pending": summary(booking),
                               "ai_request_to_result": summary(ai)},
        "notification_latency_ms": summary(notif),
        "generated_at": iso_z(utcnow()),
    }


# --------------------------------------------------------------------------------------------- AI


async def ai_dashboard(limit: int = 200) -> dict[str, Any]:
    tasks = await dal.ai_tasks({}, {"task_id": 1, "trace_id": 1, "status": 1, "created_at": 1, "disagreement": 1,
                                    "challenge_count": 1, "missing_agents": 1, "result.outcome": 1,
                                    "result.dissent": 1, "approval.decision": 1, "parser_method": 1}, limit)
    traces = [t["trace_id"] for t in tasks]
    counts = await dal.debate_counts(traces)
    created = {t["trace_id"]: t["created_at"] for t in tasks}
    timeline: dict[str, list[float]] = {}
    for m in await dal.opinion_times(traces):
        key = m["kind"].lower() if m["kind"] != "OPINION" else f"opinion:{m['agent']}"
        if m["trace_id"] in created:
            timeline.setdefault(key, []).append((m["created_at"] - created[m["trace_id"]]).total_seconds())
    finished = [t for t in tasks if (t.get("result") or {}).get("outcome")]
    outcomes: dict[str, int] = {}
    for t in finished:
        outcomes[t["result"]["outcome"]] = outcomes.get(t["result"]["outcome"], 0) + 1
    approvals: dict[str, int] = {}
    for t in tasks:
        d = (t.get("approval") or {}).get("decision")
        if d:
            approvals[d] = approvals.get(d, 0) + 1
    statuses: dict[str, int] = {}
    for t in tasks:
        statuses[t["status"]] = statuses.get(t["status"], 0) + 1
    missing: dict[str, int] = {}
    for t in tasks:
        for a in t.get("missing_agents") or []:
            missing[a] = missing.get(a, 0) + 1
    dis = [t["disagreement"]["value"] for t in tasks if t.get("disagreement")]
    return {
        "tasks": len(tasks), "status_counts": statuses, "outcomes": outcomes,
        "agent_timeline_s": {k: summary(v) for k, v in sorted(timeline.items())},
        "disagreement": {"values": dis, **summary(dis)},
        "challenges": summary([float(t["challenge_count"]) for t in tasks if t.get("challenge_count") is not None]),
        "votes": counts["votes"], "messages_by_kind": counts["kinds"],
        "dissent_rate": round(sum(bool(t["result"].get("dissent")) for t in finished) / len(finished), 3)
        if finished else None,
        "missing_agents": missing, "approvals": approvals,
        "parser_methods": {m: sum(t.get("parser_method") == m for t in tasks) for m in ("llm", "regex")},
        "benchmarks": await dal.latest_benchmarks(),
        "recent": [{"task_id": t["task_id"], "trace_id": t["trace_id"], "status": t["status"],
                    "outcome": (t.get("result") or {}).get("outcome"), "created_at": t["created_at"]}
                   for t in tasks[:15]],
    }


# --------------------------------------------------------------------------------------------- traces


def _label(e: dict[str, Any]) -> str:
    p = e.get("payload") or {}
    hint = p.get("status") or p.get("to_status") or p.get("decision") or p.get("outcome") or p.get("agent") or ""
    return f"{e['event_type']}" + (f" ({hint})" if hint else "")


async def trace(trace_id: str) -> dict[str, Any]:
    raw = await dal.trace_entries(trace_id)
    if not raw["events"] and not raw["steps"]:
        raise ApiError(404, "NOT_FOUND", "No events or steps recorded for this trace")
    timeline: list[dict[str, Any]] = []
    for e in raw["events"]:
        timeline.append({"at": e["received_at"], "source": "kafka", "service": e["actor_id"],
                         "label": _label(e), "status": "EVENT", "topic": e.get("topic"),
                         "partition": e.get("partition"), "offset": e.get("offset"), "event_id": e["event_id"],
                         "entity": e.get("entity"), "payload": e.get("payload")})
    for s in raw["steps"]:
        timeline.append({"at": s["timestamp"], "source": "service", "service": s["service"], "label": s["step"],
                         "status": s["status"], "latency_ms": s.get("latency_ms"), "error": s.get("error"),
                         "details": s.get("details")})
    for d in raw["dlq"]:
        timeline.append({"at": d["timestamp"], "source": "dlq", "service": d.get("consumer_group"),
                         "label": f"dead-letter: {d.get('original_topic')}", "status": "DLQ",
                         "error": f"{d.get('reason')}: {d.get('error')}"})
    timeline.sort(key=lambda x: x["at"])
    t0 = timeline[0]["at"]
    # A consumer group that starts from the beginning (a new notification-service-<hostname> after a restart)
    # re-consumes old events: those steps belong to the trace but not to the request, so a gap > 60 s marks them.
    request_end, prev, in_replay = t0, t0, False
    for x in timeline:
        gap = (x["at"] - prev).total_seconds()
        if gap > 60:
            in_replay = True
            x["gap_s"] = round(gap, 1)
        x["replay"] = in_replay
        if not in_replay:
            request_end = x["at"]
        prev = x["at"]
        x["t_ms"] = round((x["at"] - t0).total_seconds() * 1000, 1)
        x["at"] = iso_z(x["at"])
    active_ms = round((request_end - t0).total_seconds() * 1000, 1)
    services = sorted({x["service"] for x in timeline if x["service"]})
    task = await dal.db().ai_tasks.find_one({"trace_id": trace_id}, {"_id": 0, "task_id": 1, "status": 1})
    return {"trace_id": trace_id, "entries": timeline, "services": services,
            "duration_ms": active_ms, "span_ms": timeline[-1]["t_ms"],
            "replayed_steps": sum(x["replay"] for x in timeline),
            "events": len(raw["events"]), "steps": len(raw["steps"]),
            "errors": sum(x["status"] in ("ERROR", "DLQ", "TIMEOUT", "RETRY") for x in timeline),
            "ai_task": task}


async def recent_traces(limit: int, kind: str | None) -> list[dict[str, Any]]:
    out = await dal.recent_traces(limit, kind)
    for t in out:
        t["first"], t["last"] = iso_z(t["first"]), iso_z(t["last"])
    return out

