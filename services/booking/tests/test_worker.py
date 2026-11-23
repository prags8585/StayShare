"""booking-worker: Mandatory #1 (double booking), Mandatory #2 (crash recovery), DLQ, expiry job.

The handler runs against the REAL MySQL, so the row locks and the isolation level are really exercised.
"""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import text

from app import events, worker
from stayshare_common.kafka import ConsumerCore, NonRetryableError
from tests.conftest import future, key, requested_env


def outcome_events(published, kind):
    return [e for e, _ in published if e.event_type == f"booking.{kind}"]


# ============================================================================ MANDATORY #1: double booking
@pytest.mark.parametrize("round_", [1, 2, 3])
async def test_20_concurrent_requests_for_the_same_dates_exactly_one_wins(world, published, round_):
    """20 guests, same property, same dates, all at once -> exactly 1 PENDING and 19 REJECTED (DATE_CONFLICT)."""
    host = await world.host()
    pid = await world.property(host, capacity=6)
    guests = await world.guests(20)
    ci, co = future(100), future(103)
    envs = [requested_env(pid, g, ci, co) for g in guests]

    results = await asyncio.gather(*[worker.handle_requested(e) for e in envs])

    assert sorted(results).count("PENDING") == 1
    assert results.count("REJECTED:DATE_CONFLICT") == 19
    rows = await world.rows(pid)
    assert len(rows) == 20  # every request is recorded (19 as REJECTED, the audit trail)
    assert sorted(r["status"] for r in rows).count("PENDING") == 1
    assert [r["status"] for r in rows].count("REJECTED") == 19
    taken = await world.sql("SELECT COUNT(*) FROM reservations WHERE property_id=:p AND status IN "
                            "('PENDING','CONFIRMED')", p=pid)
    assert taken[0][0] == 1  # the DB shows a single taken range
    assert len(outcome_events(published, "pending")) == 1 and len(outcome_events(published, "rejected")) == 19
    reasons = {e.payload["reason_code"] for e in outcome_events(published, "rejected")}
    assert reasons == {"DATE_CONFLICT"}


async def test_overlapping_but_not_identical_ranges_also_conflict(world, published):
    host = await world.host()
    pid = await world.property(host, capacity=6)
    guests = await world.guests(8)
    ranges = [(110, 114), (112, 116), (113, 115), (109, 111), (114, 118), (111, 113), (115, 119), (108, 112)]
    envs = [requested_env(pid, g, future(a), future(b)) for g, (a, b) in zip(guests, ranges, strict=True)]
    await asyncio.gather(*[worker.handle_requested(e) for e in envs])
    held = await world.sql("SELECT check_in, check_out FROM reservations WHERE property_id=:p AND status='PENDING' "
                           "ORDER BY check_in", p=pid)
    for i, a in enumerate(held):  # whatever won, no two winners overlap
        for b in held[i + 1:]:
            assert not (a[0] < b[1] and b[0] < a[1]), (a, b)
    assert len(held) >= 2  # and some non-overlapping ones did win


async def test_different_properties_do_not_block_each_other(world, published):
    host = await world.host()
    props = [await world.property(host) for _ in range(5)]
    guests = await world.guests(5)
    envs = [requested_env(p, g, future(120), future(123)) for p, g in zip(props, guests, strict=True)]
    results = await asyncio.gather(*[worker.handle_requested(e) for e in envs])
    assert results == ["PENDING"] * 5  # same dates, different properties: all succeed


async def test_back_to_back_stays_are_both_accepted(world, published):
    host = await world.host()
    pid = await world.property(host)
    g1, g2 = await world.guests(2)
    r = await asyncio.gather(worker.handle_requested(requested_env(pid, g1, future(130), future(133))),
                             worker.handle_requested(requested_env(pid, g2, future(133), future(136))))
    assert r == ["PENDING", "PENDING"]  # check_out is exclusive


async def test_host_block_and_confirmed_reservation_reject(world, published):
    host = await world.host()
    pid = await world.property(host)
    g1, g2, g3 = await world.guests(3)
    await world.block(pid, future(140), future(143))
    assert await worker.handle_requested(requested_env(pid, g1, future(141), future(142))) == "REJECTED:DATE_CONFLICT"
    assert await worker.handle_requested(requested_env(pid, g2, future(150), future(152))) == "PENDING"
    await world.sql("UPDATE reservations SET status='CONFIRMED' WHERE property_id=:p AND status='PENDING'", p=pid)
    assert await worker.handle_requested(requested_env(pid, g3, future(151), future(153))) == "REJECTED:DATE_CONFLICT"


async def test_rejection_reasons(world, published):
    host = await world.host()
    pid = await world.property(host, capacity=2)
    inactive = await world.property(host, status="INACTIVE")
    g = await world.guest()
    assert await worker.handle_requested(requested_env(pid, g, future(160), future(162), guests=3)) \
        == "REJECTED:CAPACITY_EXCEEDED"
    assert await worker.handle_requested(requested_env(inactive, g, future(160), future(162))) \
        == "REJECTED:PROPERTY_UNAVAILABLE"
    assert await worker.handle_requested(requested_env(pid, g, future(-5), future(-3))) == "REJECTED:VALIDATION_ERROR"
    missing = requested_env(str(uuid.uuid4()), g, future(160), future(162))
    assert await worker.handle_requested(missing) == "REJECTED:PROPERTY_UNAVAILABLE"  # no row possible: no FK target
    rej = outcome_events(published, "rejected")
    assert {e.payload["reason_code"] for e in rej} == {"CAPACITY_EXCEEDED", "PROPERTY_UNAVAILABLE",
                                                       "VALIDATION_ERROR"}
    assert all(e.payload["message"] for e in rej)


async def test_trace_id_is_preserved_from_request_to_outcome(world, published):
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    trace = str(uuid.uuid4())
    # ConsumerCore sets the trace context from the envelope, as in production
    env = requested_env(pid, g, future(170), future(172), trace_id=trace)

    async def dlq(_):
        pass

    core = ConsumerCore(worker.GROUP, worker.handle_requested, dlq, idempotency=None)
    out = await core.process("booking.requested", 0, 0, b"k", env.to_bytes())
    assert out.status == "HANDLED"
    assert outcome_events(published, "pending")[0].trace_id == trace
    hist = await world.sql("SELECT trace_id FROM reservation_status_history WHERE reservation_id=:r",
                           r=env.payload["reservation_id"])
    assert hist[0][0] == trace and (await world.rows(pid))[0]["status"] == "PENDING"


async def test_worker_waits_for_the_property_row_lock(world, published):
    """The lock is the one property-service's availability writes also take (PDF 13.3)."""
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    async with world.sm() as blocker:
        await blocker.begin()
        await blocker.execute(text("SELECT property_id FROM properties WHERE property_id=:p FOR UPDATE"), {"p": pid})
        task = asyncio.create_task(worker.handle_requested(requested_env(pid, g, future(180), future(182))))
        await asyncio.sleep(1.0)
        assert not task.done(), "the worker did not wait for the property row lock"
        # the host blocks the dates while holding the lock...
        await blocker.execute(text(
            "INSERT INTO availability_blocks (availability_id, property_id, start_date, end_date, status) "
            "VALUES (UUID(), :p, :s, :e, 'BLOCKED')"), {"p": pid, "s": future(180), "e": future(182)})
        await blocker.commit()
    # ...and the worker, once it gets the lock, MUST see that block (READ COMMITTED: a fresh view)
    assert await asyncio.wait_for(task, 10) == "REJECTED:DATE_CONFLICT"


# ============================================================================ MANDATORY #2: crash recovery
async def test_crash_after_commit_before_publish_is_recovered_without_duplicates(world, published, monkeypatch):
    """Worker dies after the DB commit but before the outcome is published / the offset is committed. Kafka
    redelivers the message: the handler finds the processed_events row and RE-PUBLISHES the stored outcome."""
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    env = requested_env(pid, g, future(190), future(193))

    async def die(e, key):
        raise ConnectionError("process killed before publish")

    real = events.publish
    monkeypatch.setattr(events, "publish", die)
    with pytest.raises(ConnectionError):
        await worker.handle_requested(env)  # committed, then the publish blew up
    rows = await world.rows(pid)
    assert len(rows) == 1 and rows[0]["status"] == "PENDING"  # the reservation exists...
    assert outcome_events(published, "pending") == []  # ...but nobody was told

    monkeypatch.setattr(events, "publish", real)
    assert await worker.handle_requested(env) == "PENDING"  # redelivery after restart
    assert len(await world.rows(pid)) == 1  # still ONE reservation
    pending = outcome_events(published, "pending")
    assert len(pending) == 1 and pending[0].payload["reservation_id"] == rows[0]["reservation_id"]
    assert pending[0].idempotency_key == f"booking.pending:{rows[0]['reservation_id']}"


async def test_redelivery_of_a_rejection_republishes_the_same_rejection(world, published):
    host = await world.host()
    pid = await world.property(host)
    g1, g2 = await world.guests(2)
    await worker.handle_requested(requested_env(pid, g1, future(200), future(203)))
    env = requested_env(pid, g2, future(201), future(204))
    assert await worker.handle_requested(env) == "REJECTED:DATE_CONFLICT"
    assert await worker.handle_requested(env) == "REJECTED:DATE_CONFLICT"  # redelivered
    assert len(await world.rows(pid)) == 2
    rej = outcome_events(published, "rejected")
    assert len(rej) == 2 and rej[0].payload == rej[1].payload and rej[0].idempotency_key == rej[1].idempotency_key


async def test_redelivery_does_not_change_a_reservation_that_moved_on(world, published):
    """The duplicate must not re-decide: even if the first booking was cancelled meanwhile, the answer stays."""
    host = await world.host()
    pid = await world.property(host)
    g1, g2 = await world.guests(2)
    env1 = requested_env(pid, g1, future(210), future(213))
    await worker.handle_requested(env1)
    await world.sql("UPDATE reservations SET status='CANCELLED' WHERE property_id=:p", p=pid)
    assert await worker.handle_requested(env1) == "PENDING"  # redelivery: stored outcome, no new decision
    assert [r["status"] for r in await world.rows(pid)] == ["CANCELLED"]
    assert await worker.handle_requested(requested_env(pid, g2, future(210), future(213))) == "PENDING"


async def test_duplicate_messages_delivered_concurrently_create_one_reservation(world, published):
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    env = requested_env(pid, g, future(220), future(223))
    results = await asyncio.gather(*[worker.handle_requested(env) for _ in range(6)])
    assert results == ["PENDING"] * 6
    assert len(await world.rows(pid)) == 1
    done = await world.sql("SELECT COUNT(*) FROM processed_events WHERE consumer_group='booking-worker' "
                           "AND idempotency_key=:k", k=env.idempotency_key)
    assert done[0][0] == 1


async def test_database_outage_is_retried_then_succeeds(world, published, monkeypatch):
    """A transient failure is retried by the shared consumer with backoff; nothing is lost or duplicated."""
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    env = requested_env(pid, g, future(230), future(232))
    from app import dal
    real = dal.process_requested
    calls = []

    async def flaky(**kw):
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("mysql gone away")
        return await real(**kw)

    monkeypatch.setattr(dal, "process_requested", flaky)
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    async def dlq(_):
        pass

    core = ConsumerCore(worker.GROUP, worker.handle_requested, dlq, idempotency=None, sleep=fake_sleep)
    out = await core.process("booking.requested", 0, 7, b"k", env.to_bytes())
    assert out.status == "HANDLED" and out.attempts == 3 and sleeps == [0.5, 1.0]
    assert len(await world.rows(pid)) == 1


# ============================================================================ DLQ: bad messages
async def test_malformed_event_goes_to_the_dlq_and_the_worker_keeps_running(world, published):
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    dead = []

    async def dlq(env):
        dead.append(env)

    core = ConsumerCore(worker.GROUP, worker.handle_requested, dlq, idempotency=None)
    for raw in (b"not json at all", b'{"event_type": "booking.requested"}', b"", b'{"a": 1}'):
        out = await core.process("booking.requested", 0, 1, b"k", raw)
        assert out.status == "DLQ" and out.reason == "INVALID_ENVELOPE"
    # a well-formed envelope whose payload lacks required fields (a buggy producer): built as raw JSON because
    # make_event itself refuses to create it
    good = requested_env(pid, g, future(245), future(246))
    broken = json.loads(good.to_bytes())
    broken["payload"] = {"reservation_id": broken["payload"]["reservation_id"]}
    out = await core.process("booking.requested", 0, 2, b"k", json.dumps(broken).encode())
    assert out.status == "DLQ" and out.reason == "INVALID_ENVELOPE"
    assert len(dead) == 5 and all(d.event_type == "dlq.events" for d in dead)

    # ...and the very next good message is processed normally
    good_next = requested_env(pid, g, future(240), future(242))
    out = await core.process("booking.requested", 0, 3, b"k", good_next.to_bytes())
    assert out.status == "HANDLED" and (await world.rows(pid))[0]["status"] == "PENDING"


async def test_event_for_an_unknown_guest_is_dead_lettered_not_retried(world, published):
    host = await world.host()
    pid = await world.property(host)
    ghost = {"id": str(uuid.uuid4())}
    env = requested_env(pid, ghost, future(250), future(252))
    dead = []

    async def dlq(e):
        dead.append(e)

    core = ConsumerCore(worker.GROUP, worker.handle_requested, dlq, idempotency=None, sleep=lambda s: asyncio.sleep(0))
    out = await core.process("booking.requested", 0, 1, b"k", env.to_bytes())
    assert out.status == "DLQ" and out.reason == "NON_RETRYABLE" and out.attempts == 1
    assert await world.rows(pid) == []  # the failed transaction left nothing behind
    with pytest.raises(NonRetryableError):
        await worker.handle_requested(env)


# ============================================================================ expiry job
async def test_expiry_job_expires_pending_holds_and_publishes(world, published):
    host = await world.host()
    pid = await world.property(host)
    g1, g2 = await world.guests(2)
    env1, env2 = requested_env(pid, g1, future(260), future(262)), requested_env(pid, g2, future(270), future(272))
    await worker.handle_requested(env1)
    await worker.handle_requested(env2)
    r1 = env1.payload["reservation_id"]
    await world.sql("UPDATE reservations SET hold_expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 MINUTE "
                    "WHERE reservation_id=:r", r=r1)

    assert await worker.expire_once() >= 1
    statuses = {r["reservation_id"]: r["status"] for r in await world.rows(pid)}
    assert statuses[r1] == "EXPIRED" and statuses[env2.payload["reservation_id"]] == "PENDING"
    ev = outcome_events(published, "expired")
    assert len(ev) == 1 and ev[0].payload["from_status"] == "PENDING" and ev[0].payload["to_status"] == "EXPIRED"
    assert ev[0].trace_id == (await world.sql("SELECT trace_id FROM reservations WHERE reservation_id=:r", r=r1))[0][0]
    hist = await world.sql("SELECT to_status, actor_id FROM reservation_status_history WHERE reservation_id=:r "
                           "ORDER BY id", r=r1)
    assert [tuple(h) for h in hist] == [("PENDING", f"guest:{g1['id']}"), ("EXPIRED", "system")]
    # the dates are free again, and running the job twice changes nothing
    assert await worker.expire_once() == 0
    assert await worker.handle_requested(requested_env(pid, g2, future(260), future(262))) == "PENDING"


async def test_two_expiry_jobs_racing_expire_once(world, published):
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    env = requested_env(pid, g, future(280), future(282))
    await worker.handle_requested(env)
    await world.sql("UPDATE reservations SET hold_expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 MINUTE "
                    "WHERE property_id=:p", p=pid)
    await asyncio.gather(worker.expire_once(), worker.expire_once(), worker.expire_once())
    assert len(outcome_events(published, "expired")) == 1  # row lock + re-check: only one replica wins


async def test_confirmed_stays_become_completed_after_check_out(world, published):
    host, g = await world.host(), await world.guest()
    pid = await world.property(host)
    rid = str(uuid.uuid4())
    await world.sql(
        "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, guest_count, "
        "nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, trace_id) VALUES "
        "(:r, :p, :g, :h, CURDATE() - INTERVAL 5 DAY, CURDATE() - INTERVAL 2 DAY, 2, 100, 0, 300, '{}', "
        "'CONFIRMED', :k, :t)", r=rid, p=pid, g=g["id"], h=host["id"], k=key(), t=str(uuid.uuid4()))
    await worker.expire_once()
    assert [r["status"] for r in await world.rows(pid)] == ["COMPLETED"]
    assert not outcome_events(published, "completed")  # no topic for it in main.md 6.3
