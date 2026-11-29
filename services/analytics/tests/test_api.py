"""analytics-service endpoints against the real seeded databases (PDF Section 8, main.md 8.4)."""

from datetime import timedelta

from app.service import pct, summary
from stayshare_common.db import get_mongo_db
from stayshare_common.timeutil import utcnow
from tests.conftest import auth

PID = "88ffbd40-3b72-486d-92fa-675fa6fd0cb1"


def test_percentiles():
    assert pct([], 0.5) is None
    s = summary([float(x) for x in range(1, 101)])
    assert s["n"] == 100 and s["p50"] == 51 and s["p95"] == 96 and s["p99"] == 100


async def test_ingest_view_takes_guest_from_token(live, client):
    h = auth("guest", live["guest"])
    r = await client.post("/events/ingest", headers=h, json={
        "event_type": "property.viewed", "entity": {"entity_type": "property", "entity_id": PID},
        "payload": {"property_id": PID, "source": "detail", "guest_id": "someone-else"}})
    assert r.status_code == 202
    env = live["recorder"].sent[-1]
    assert env.event_type == "property.viewed" and env.payload["guest_id"] == live["guest"]
    assert env.actor_id == f"guest:{live['guest']}"


async def test_ingest_validation(live, client):
    h = auth("guest", live["guest"])
    bad = [{"event_type": "booking.requested", "payload": {}},
           {"event_type": "property.viewed", "payload": {"property_id": PID, "source": "tv"}},
           {"event_type": "ui.metrics", "payload": {"metric": "x", "value": "fast"}}]
    for body in bad:
        assert (await client.post("/events/ingest", headers=h, json=body)).status_code == 400
    assert (await client.post("/events/ingest", json=bad[0])).status_code == 401
    ok = await client.post("/events/ingest", headers=h, json={"event_type": "ui.metrics",
                                                               "payload": {"metric": "page_load_ms", "value": 12.5}})
    assert ok.status_code == 202 and live["recorder"].sent[-1].payload["context"] == {}


async def test_top_funnel_geo_on_seed(live, client):
    h = auth("guest", live["guest"])
    top = (await client.get("/analytics/properties/top?metric=bookings&days=3650&limit=5", headers=h)).json()
    assert len(top) == 5 and top[0]["count"] >= top[-1]["count"] and top[0]["title"]
    f = (await client.get("/analytics/funnel?days=3650", headers=h)).json()
    assert f["requests"] >= f["confirmed"] > 0
    geo = (await client.get("/analytics/geo?days=3650", headers=h)).json()
    assert {g["city"] for g in geo} == {"San Jose", "San Francisco", "Oakland", "Santa Cruz", "Los Angeles",
                                        "San Diego"}
    assert all(g["listings"] > 0 and g["avg_nightly_price"] > 0 for g in geo)


async def test_host_dashboard_and_permissions(live, client):
    hid = live["host"]
    r = await client.get(f"/analytics/host/dashboard?host_id={hid}&days=3650", headers=auth("host", hid))
    assert r.status_code == 200
    d = r.json()
    assert d["listings"] >= 1 and 0 <= d["occupancy"]["last_30_days"]["rate"] <= 1
    months = [x["month"] for x in d["revenue_trend"]]
    assert months == sorted(months) and d["funnel"]["requests"] >= d["funnel"]["confirmed"]
    assert {"rate", "profile_minutes", "measured_minutes"} <= set(d["response"])
    other = "00000000-0000-4000-8000-000000000001"
    assert (await client.get(f"/analytics/host/dashboard?host_id={hid}", headers=auth("host", other))).status_code \
        == 403
    assert (await client.get(f"/analytics/host/dashboard?host_id={other}", headers=auth("host", other))).status_code \
        == 404
    assert (await client.get(f"/analytics/host/dashboard?host_id={hid}",
                             headers=auth("guest", live["guest"]))).status_code == 403


async def test_guest_dashboard(live, client):
    gid = live["guest"]
    d = (await client.get(f"/analytics/guest/dashboard?guest_id={gid}", headers=auth("guest", gid))).json()
    assert len(d["bookings_30_days"]) == 30 and sum(d["status_summary"].values()) >= 0
    assert {"count", "saves_last_30_days", "recent"} <= set(d["saved"])
    assert {"recommendations", "avg_match_score", "approvals"} <= set(d["ai"])
    r = await client.get(f"/analytics/guest/dashboard?guest_id={live['host']}", headers=auth("guest", gid))
    assert r.status_code == 403


async def test_platform_reports_lag_and_dlq(live, client):
    d = (await client.get("/analytics/platform", headers=auth("guest", live["guest"]))).json()
    assert d["consumer_lag_error"] is None, d["consumer_lag_error"]
    groups = {g["group"]: g for g in d["consumer_lag"]}
    assert "booking-worker" in groups and "analytics-worker" in groups
    assert all({"state", "active", "lag", "partitions"} <= set(g) for g in groups.values())
    assert d["rejected_envelopes"] == d["dlq"]["by_reason"].get("INVALID_ENVELOPE", 0)
    assert d["events_by_topic"] and "booking_requested_to_pending" in d["workflow_latency_s"]


async def test_ai_dashboard(live, client):
    d = (await client.get("/analytics/ai", headers=auth("guest", live["guest"]))).json()
    assert {"outcomes", "agent_timeline_s", "disagreement", "votes", "dissent_rate", "approvals",
            "benchmarks"} <= set(d)


async def test_trace_timeline_separates_replay(live, client):
    """A restarted notification-service replays old events: those steps must not count as the request's time."""
    now = utcnow()
    tid = "ztest-ana-trace-1"
    await get_mongo_db().traces.insert_many([
        {"trace_id": tid, "service": "booking-service", "step": "HTTP POST /bookings/cancel", "status": "OK",
         "latency_ms": 20.0, "timestamp": now},
        {"trace_id": tid, "service": "notification-service", "step": "consume booking.cancelled", "status": "OK",
         "timestamp": now + timedelta(milliseconds=30)},
        {"trace_id": tid, "service": "notification-service", "step": "consume booking.cancelled", "status": "OK",
         "timestamp": now + timedelta(days=2)}])
    d = (await client.get(f"/analytics/traces/{tid}", headers=auth("guest", live["guest"]))).json()
    assert d["duration_ms"] == 30.0 and d["replayed_steps"] == 1 and d["span_ms"] > 1e8
    assert [e["replay"] for e in d["entries"]] == [False, False, True]
    assert (await client.get("/analytics/traces/ztest-ana-none", headers=auth("guest", live["guest"]))).status_code \
        == 404
