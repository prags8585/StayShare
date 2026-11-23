"""MANDATORY FEATURE #1: concurrent double-booking prevention (PDF 13.14), end to end.

    make itest            (or: .venv/Scripts/python -m pytest -m integration tests/e2e -s)

Test 1  20 guests POST /bookings/request for the same property and dates at the same instant, through the gateway,
        Kafka and the real booking-worker container: exactly 1 PENDING, 19 REJECTED, one taken range in MySQL.
Test 2  the same with THREE worker replicas. Requests for one property share a Kafka partition (message key =
        property_id), so one worker would see them in order. To prove the DATABASE lock is what protects us (and not
        Kafka ordering) the events are published with 20 different message keys, which spreads them over all
        partitions and therefore over all three worker processes, which then really do race for the same property.
"""

import asyncio
import time
import uuid

import httpx
import pytest
from e2e_support import GATEWAY, Scenario, compose, future, kafka_lag, query, request_booking, require_stack

from stayshare_common.envelope import make_event
from stayshare_common.kafka import EventProducer

pytestmark = pytest.mark.integration


def summarize(rows):
    statuses = [r[2] for r in rows]
    return {s: statuses.count(s) for s in sorted(set(statuses))}


def test_20_concurrent_requests_same_property_same_dates_exactly_one_pending():
    require_stack()
    sc = asyncio.run(Scenario(20).setup())
    try:
        ci, co = future(300), future(303)

        async def fire():
            async with httpx.AsyncClient(base_url=GATEWAY, timeout=60, limits=httpx.Limits(max_connections=40)) as c:
                return await asyncio.gather(*[
                    request_booking(c, g, sc.property_id, ci, co, f"ze2e-{uuid.uuid4()}") for g in sc.guests])

        responses = asyncio.run(fire())
        # the API answers fast with 202 (or a fast 409 when its read-only pre-check already sees the winner)
        assert {r.status_code for r in responses} <= {202, 409}
        accepted = [r.json() for r in responses if r.status_code == 202]
        assert len(accepted) >= 1
        fast_409 = len(responses) - len(accepted)

        rows = sc.wait_for(len(accepted))
        summary = summarize(rows)
        print(f"\n20 concurrent requests -> API: {len(accepted)} x 202, {fast_409} x fast 409 DATE_CONFLICT")
        print(f"worker decisions: {summary}")
        for rid, gid, status, cin, cout, trace in rows:
            print(f"  trace={trace} reservation={rid} guest={gid[:8]} {cin}..{cout} {status}")

        assert summary.get("PENDING") == 1  # exactly one winner
        assert summary.get("REJECTED", 0) == len(accepted) - 1  # everyone else that got through is REJECTED
        taken = query("SELECT COUNT(*), MIN(check_in), MAX(check_out) FROM reservations WHERE property_id=%s "
                      "AND status IN ('PENDING','CONFIRMED')", sc.property_id)
        assert taken[0][0] == 1 and str(taken[0][1]) == ci and str(taken[0][2]) == co  # one taken range
        winner_trace = next(r[5] for r in rows if r[2] == "PENDING")
        assert winner_trace in {a["trace_id"] for a in accepted}  # one trace id from request to decision
    finally:
        sc.cleanup()


def test_same_result_with_three_worker_replicas_racing_on_different_partitions():
    require_stack()
    compose("up", "-d", "--no-deps", "--scale", "booking-worker=3", "booking-worker")
    sc = None
    try:
        time.sleep(20)  # let the 3 replicas join the group and receive one partition each
        sc = asyncio.run(Scenario(20).setup())
        ci, co = future(320), future(323)

        async def publish_spread():
            """booking.requested events with 20 DIFFERENT message keys -> spread over all partitions and workers."""
            producer = EventProducer(bootstrap="localhost:9094", client_id="e2e-concurrency")
            await producer.start()
            try:
                batch = []
                for g in sc.guests:
                    rid = str(uuid.uuid4())
                    env = make_event("booking.requested", "reservation", rid, {
                        "reservation_id": rid, "property_id": sc.property_id, "guest_id": g["id"], "check_in": ci,
                        "check_out": co, "guest_count": 2}, f"guest:{g['id']}", idempotency_key=f"ze2e-{uuid.uuid4()}")
                    batch.append(producer.publish(env, key=g["id"]))  # key = guest, deliberately NOT property_id
                await asyncio.gather(*batch)
            finally:
                await producer.stop()

        asyncio.run(publish_spread())
        rows = sc.wait_for(20)
        summary = summarize(rows)
        print(f"\n3 worker replicas, 20 events spread over partitions -> {summary}")
        assert len(rows) == 20 and summary == {"PENDING": 1, "REJECTED": 19}
        assert query("SELECT COUNT(*) FROM reservations WHERE property_id=%s AND status IN ('PENDING','CONFIRMED')",
                     sc.property_id)[0][0] == 1

        # which replicas took part? each one logs "reservation <id> -> <outcome>" for what it decided
        logs = compose("logs", "booking-worker", "--since", "5m", check=False).stdout
        workers = {ln.split("|")[0].strip() for ln in logs.splitlines() if "reservation " in ln and " -> " in ln}
        print(f"replicas that decided at least one reservation: {sorted(workers)}")
        assert len(workers) >= 2, "expected at least two replicas to share the work"
        assert kafka_lag() == 0
    finally:
        if sc:
            sc.cleanup()
        compose("up", "-d", "--no-deps", "--scale", "booking-worker=1", "booking-worker", check=False)
