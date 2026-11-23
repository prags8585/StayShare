"""MANDATORY FEATURE #2: Kafka consumer failure and recovery (PDF 13.14), end to end with real containers.

Case A  the worker is DOWN when a request arrives: the event waits in Kafka (consumer-group lag 1) and the
        reservation is created exactly once after the worker starts again.
Case B  the worker CRASHES AFTER the database commit and BEFORE the Kafka offset commit (CRASH_AFTER_COMMIT=1,
        the process dies with os._exit(137), no cleanup). The reservation exists, nobody was told, lag stays 1.
        After a restart Kafka redelivers the message; the worker finds the processed_events row, does NOT create a
        second reservation, and re-publishes the stored booking.pending.

Run:  .venv/Scripts/python -m pytest -m integration tests/e2e/test_booking_crash_recovery.py -s
Manual version for the live demo: scripts/demo_consumer_crash.sh ; write-up: docs/report/failure-recovery.md
"""

import asyncio
import time
import uuid

import httpx
import pytest
from e2e_support import (
    GATEWAY,
    Scenario,
    compose,
    docker,
    events_on,
    future,
    kafka_lag,
    query,
    request_booking,
    require_stack,
)

pytestmark = pytest.mark.integration

CRASH_CONTAINER = "ze2e-crash-worker"


def wait_until(fn, timeout: float, what: str, every: float = 1.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def send(sc: Scenario, key: str, ci: str, co: str) -> dict:
    async def go():
        async with httpx.AsyncClient(base_url=GATEWAY, timeout=30) as c:
            return await request_booking(c, sc.guests[0], sc.property_id, ci, co, key)

    res = asyncio.run(go())
    assert res.status_code == 202, res.text
    return res.json()


def count_rows(rid: str) -> int:
    return query("SELECT COUNT(*) FROM reservations WHERE reservation_id=%s", rid)[0][0]


def processed(key: str) -> int:
    return query("SELECT COUNT(*) FROM processed_events WHERE consumer_group='booking-worker' AND idempotency_key=%s",
                 key)[0][0]


def test_case_a_worker_down_event_waits_in_kafka_then_one_reservation():
    require_stack()
    sc = asyncio.run(Scenario(1).setup())
    try:
        wait_until(lambda: kafka_lag() == 0, 60, "the consumer group to be idle")
        compose("stop", "booking-worker")
        key = f"ze2e-{uuid.uuid4()}"
        body = send(sc, key, future(330), future(332))
        rid = body["reservation_id"]
        time.sleep(4)

        print(f"\nworker DOWN: reservation rows={count_rows(rid)}, consumer-group lag={kafka_lag()}")
        assert count_rows(rid) == 0  # nothing decided: no consumer is running
        assert kafka_lag() == 1  # ...but the event is safely in Kafka
        queued = asyncio.run(events_on("booking.requested", lambda e: e["payload"].get("reservation_id") == rid))
        assert len(queued) == 1 and queued[0]["idempotency_key"] == key and queued[0]["trace_id"] == body["trace_id"]
        # the API still answers PROCESSING for it (Redis marker), so the UI shows a spinner, not an error
        async def get():
            async with httpx.AsyncClient(base_url=GATEWAY, timeout=30) as c:
                return (await c.post("/bookings/get", json={"reservation_id": rid},
                                     headers={"Authorization": f"Bearer {sc.guests[0]['token']}"})).json()
        assert asyncio.run(get())["status"] == "PROCESSING"

        compose("start", "booking-worker")
        wait_until(lambda: count_rows(rid) == 1, 90, "the restarted worker to create the reservation")
        wait_until(lambda: kafka_lag() == 0, 60, "the lag to drain")
        print(f"worker UP again: reservation rows={count_rows(rid)}, lag={kafka_lag()}, "
              f"processed_events={processed(key)}")
        assert count_rows(rid) == 1 and processed(key) == 1
        assert [r[2] for r in sc.reservations()] == ["PENDING"]
    finally:
        compose("start", "booking-worker", check=False)
        sc.cleanup()


def test_case_b_crash_after_db_commit_before_offset_commit_no_duplicate_no_loss():
    require_stack()
    sc = asyncio.run(Scenario(1).setup())
    try:
        wait_until(lambda: kafka_lag() == 0, 60, "the consumer group to be idle")
        compose("stop", "booking-worker")
        docker("rm", "-f", CRASH_CONTAINER)
        compose("run", "-d", "--no-deps", "--name", CRASH_CONTAINER, "-e", "CRASH_AFTER_COMMIT=1", "booking-worker")
        time.sleep(12)  # let it join the group

        key = f"ze2e-{uuid.uuid4()}"
        body = send(sc, key, future(340), future(342))
        rid = body["reservation_id"]

        wait_until(lambda: count_rows(rid) == 1, 60, "the crashing worker to commit the reservation")

        def exit_code():
            out = docker("inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}", CRASH_CONTAINER).stdout.split()
            return out if out and out[0] == "exited" else None

        state = wait_until(exit_code, 30, "the worker to die")
        print(f"\ncrash worker: {state[0]} with exit code {state[1]}")
        assert state[1] == "137"

        pending = asyncio.run(events_on("booking.pending", lambda e: e["payload"].get("reservation_id") == rid, 8))
        print(f"after crash: reservation rows={count_rows(rid)}, booking.pending events={len(pending)}, "
              f"lag={kafka_lag()}, processed_events={processed(key)}")
        assert count_rows(rid) == 1 and processed(key) == 1  # committed together
        assert pending == []  # nobody was notified
        assert kafka_lag() == 1  # the offset was never committed

        docker("rm", "-f", CRASH_CONTAINER)
        compose("up", "-d", "--no-deps", "booking-worker")  # restart WITHOUT the crash flag
        wait_until(lambda: kafka_lag() == 0, 120, "the restarted worker to take over and commit the offset")
        pending = asyncio.run(events_on("booking.pending", lambda e: e["payload"].get("reservation_id") == rid, 8))
        print(f"after restart: reservation rows={count_rows(rid)}, booking.pending events={len(pending)}, "
              f"lag={kafka_lag()}, processed_events={processed(key)}")
        assert count_rows(rid) == 1  # still ONE reservation: the duplicate was recognised
        assert processed(key) == 1
        assert len(pending) == 1  # and the lost notification was re-published (not twice)
        assert pending[0]["trace_id"] == body["trace_id"]  # same trace from request to outcome
        assert [r[2] for r in sc.reservations()] == ["PENDING"]
    finally:
        docker("rm", "-f", CRASH_CONTAINER)
        compose("up", "-d", "--no-deps", "booking-worker", check=False)
        sc.cleanup()
