"""user-counters consumer: booking events move guests.booking_count, idempotently."""

import uuid

from sqlalchemy import text

from app import events
from stayshare_common.envelope import make_event
from stayshare_common.idempotency import MySQLIdempotency
from stayshare_common.kafka import ConsumerCore
from tests.test_api import make_guest


def booking_event(topic: str, guest_id: str, key: str | None = None):
    payload = {"reservation_id": str(uuid.uuid4()), "property_id": str(uuid.uuid4()), "guest_id": guest_id,
               "host_id": str(uuid.uuid4()), "check_in": "2026-12-01", "check_out": "2026-12-03"}
    if topic == "booking.pending":
        payload.update(guest_count=2, total_price=300.0, hold_expires_at="2026-12-02T00:00:00.000Z")
    else:
        payload.update(from_status="PENDING", to_status="X")
    return make_event(topic, "reservation", payload["reservation_id"], payload, "system",
                      idempotency_key=key or f"{topic}:t-{uuid.uuid4()}")


async def count(db, guest_id) -> int:
    async with db() as s:
        q = text("SELECT booking_count FROM guests WHERE guest_id=:g")
        return (await s.execute(q, {"g": guest_id})).scalar_one()


async def test_pending_then_cancelled(client, db, published):
    g = await make_guest(client)
    gid = g["guest_id"]
    await events.handle_booking_event(booking_event("booking.pending", gid))
    await events.handle_booking_event(booking_event("booking.pending", gid))
    assert await count(db, gid) == 2
    await events.handle_booking_event(booking_event("booking.cancelled", gid))
    await events.handle_booking_event(booking_event("booking.declined", gid))
    assert await count(db, gid) == 0
    await events.handle_booking_event(booking_event("booking.expired", gid))
    assert await count(db, gid) == 0  # never negative
    await events.handle_booking_event(booking_event("booking.approved", gid))
    assert await count(db, gid) == 0  # approved is ignored


async def test_redelivery_counts_once(client, db, published):
    """Same idempotency_key delivered twice (Kafka at-least-once) changes the counter once."""
    g = await make_guest(client)
    gid = g["guest_id"]
    ev = booking_event("booking.pending", gid, key=f"booking.pending:t-{uuid.uuid4()}")
    idem = MySQLIdempotency(db)

    async def noop_dlq(_):
        pass

    core = ConsumerCore(events.COUNTER_GROUP, events.handle_booking_event, noop_dlq, idempotency=idem)
    for _ in range(3):
        await core.process("booking.pending", 0, 1, b"k", ev.to_bytes())
    assert await count(db, gid) == 1

    # even if seen() is bypassed (race between two consumers) the transactional marker prevents a double count
    assert await events.handle_booking_event(ev) == "DUPLICATE"
    assert await count(db, gid) == 1
