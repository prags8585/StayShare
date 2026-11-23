"""notification-service core: routing table (main.md 8.5), registry, de-duplication, stale events. No network."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from app import events
from app.service import BoundedSeen, Hub, Stats, routes_for
from stayshare_common.envelope import make_event
from stayshare_common.ids import new_id
from stayshare_common.kafka import ConsumerCore
from tests.conftest import booking_event, message_event

G, H, P, T, R = new_id(), new_id(), new_id(), new_id(), new_id()


def channels(event):
    return sorted(c for c, _ in routes_for(event.event_type, event.payload))


# ----------------------------------------------------------------------------- routing
@pytest.mark.parametrize("kind", ["pending", "approved", "declined", "cancelled", "expired"])
def test_booking_events_go_to_guest_host_and_property(kind):
    assert channels(booking_event(kind, G, H, P)) == sorted([f"user:{G}", f"user:{H}", f"property:{P}"])


def test_booking_rejected_has_no_host():
    payload = {
        "reservation_id": new_id(),
        "property_id": P,
        "guest_id": G,
        "check_in": "2027-03-01",
        "check_out": "2027-03-04",
        "reason_code": "DATE_CONFLICT",
        "message": "taken",
    }
    ev = make_event("booking.rejected", "reservation", payload["reservation_id"], payload, "service:booking-worker")
    assert channels(ev) == sorted([f"user:{G}", f"property:{P}"])


def test_property_channel_never_carries_who_or_how_much():
    ev = booking_event("pending", G, H, P)
    pushed = dict(routes_for(ev.event_type, ev.payload))
    public = pushed[f"property:{P}"]
    assert set(public) <= {"reservation_id", "property_id", "check_in", "check_out", "from_status", "to_status"}
    assert public["check_in"] == "2027-03-01" and "guest_id" not in public and "total_price" not in public
    assert pushed[f"user:{G}"]["total_price"] == 500.0  # the two parties get the full payload


def test_other_routes():
    avail = make_event(
        "availability.updated",
        "availability",
        new_id(),
        {
            "property_id": P,
            "availability_id": 7,
            "start_date": "2027-04-01",
            "end_date": "2027-04-05",
            "status": "BLOCKED",
            "version": 1,
        },
        "host:" + H,
    )
    assert channels(avail) == [f"property:{P}"]
    assert channels(message_event(T, G, H)) == sorted([f"thread:{T}", f"user:{H}"])
    review = make_event(
        "review.created",
        "review",
        new_id(),
        {"review_id": new_id(), "reservation_id": R, "property_id": P, "guest_id": G, "host_id": H, "rating": 5},
        "guest:" + G,
    )
    assert channels(review) == [f"user:{H}"]


def test_events_nobody_asked_for_route_nowhere():
    assert routes_for("user.created", {"user_id": G}) == []
    assert routes_for("ai.results", {"task_id": "x"}) == []  # no guest_id yet
    assert routes_for("ai.results", {"task_id": "x", "guest_id": G}) == [(f"user:{G}", {"task_id": "x", "guest_id": G})]


# ----------------------------------------------------------------------------- registry
class FakeSocket:
    def __init__(self, fail: bool = False):
        self.sent: list[dict] = []
        self.fail = fail

    async def send_text(self, data: str) -> None:
        if self.fail:
            raise ConnectionError("gone")
        self.sent.append(json.loads(data))


async def test_register_subscribes_to_own_user_channel_and_push_reaches_it():
    hub = Hub()
    a, b = FakeSocket(), FakeSocket()
    ca, cb = hub.register(a, G), hub.register(b, H)
    assert ca.channels == {f"user:{G}"}
    n = await hub.dispatch(booking_event("pending", G, H, P))
    assert n == 2 and len(a.sent) == 1 and len(b.sent) == 1
    frame = a.sent[0]
    assert frame["channel"] == f"user:{G}" and frame["event_type"] == "booking.pending"
    assert set(frame) == {"channel", "event_type", "trace_id", "event_timestamp", "sent_at", "payload"}
    hub.subscribe(cb, f"property:{P}")
    await hub.dispatch(booking_event("approved", G, H, P))
    assert {f["channel"] for f in b.sent[1:]} == {f"user:{H}", f"property:{P}"}


async def test_unsubscribe_and_the_personal_channel_cannot_be_dropped():
    hub = Hub()
    s = FakeSocket()
    c = hub.register(s, G)
    hub.subscribe(c, f"property:{P}")
    hub.unsubscribe(c, f"property:{P}")
    hub.unsubscribe(c, f"user:{G}")
    assert c.channels == {f"user:{G}"} and hub.subscribers(f"property:{P}") == 0
    await hub.dispatch(booking_event("pending", G, H, P))
    assert [f["channel"] for f in s.sent] == [f"user:{G}"]


async def test_broken_connection_is_dropped_and_others_still_get_the_push():
    hub = Hub()
    bad, good = FakeSocket(fail=True), FakeSocket()
    hub.register(bad, G)
    cg = hub.register(good, G + "x")
    hub.subscribe(cg, f"user:{G}")
    hub.subscribe(next(iter(hub._connections)), f"property:{P}")
    assert await hub.dispatch(booking_event("pending", G, H, P)) >= 1
    assert hub.connection_count() == 1 and hub.stats.push_errors == 1
    assert len(good.sent) >= 1


async def test_remove_forgets_every_subscription_and_is_safe_twice():
    hub = Hub()
    c = hub.register(FakeSocket(), G)
    for i in range(5):
        hub.subscribe(c, f"property:{i}")
    hub.remove(c)
    hub.remove(c)
    assert hub.connection_count() == 0 and hub.channel_count() == 0


def test_subscription_cap():
    hub = Hub()
    c = hub.register(FakeSocket(), G)
    ok = [hub.subscribe(c, f"property:{i}") for i in range(150)]
    assert sum(ok) == 99 and len(c.channels) == 100 and hub.subscribe(c, "property:0")  # re-subscribing is fine


async def test_latency_is_measured_from_the_event_timestamp():
    hub = Hub()
    hub.register(FakeSocket(), G)
    await hub.dispatch(booking_event("pending", G, H, P))
    snap = hub.stats.snapshot(hub)
    assert snap["pushes"] == 1 and snap["latency_ms"]["samples"] == 1 and snap["latency_ms"]["p50"] < 1000


# ----------------------------------------------------------------------------- duplicates and stale events
async def test_duplicate_delivery_pushes_once():
    """DoD: a duplicate message.sent / review.created delivery must not produce a second notification."""
    hub = Hub()
    s = FakeSocket()
    c = hub.register(s, H)
    hub.subscribe(c, f"thread:{T}")

    async def handler(env):
        return await events.handle_event(env, hub)

    async def no_dlq(env):
        raise AssertionError("nothing should go to the DLQ")

    core = ConsumerCore("notification-service-test", handler, no_dlq, idempotency=BoundedSeen(), service="t")
    ev = message_event(T, G, H, "hi there", key="message.sent:fixed-id")
    raw = ev.to_bytes()
    for offset in range(3):  # Kafka redelivers the same message three times
        out = await core.process("message.sent", 0, offset, T.encode(), raw)
        assert out.status in ("HANDLED", "DUPLICATE_SKIPPED")
    # the producer retried and published a DIFFERENT event_id carrying the same idempotency key
    again = message_event(T, G, H, "hi there", key="message.sent:fixed-id")
    out = await core.process("message.sent", 0, 9, T.encode(), again.to_bytes())
    assert out.status == "DUPLICATE_SKIPPED"
    assert len([f for f in s.sent if f["event_type"] == "message.sent"]) == 2  # thread:<id> and user:<me>, ONCE


async def test_review_created_duplicate_pushes_once():
    hub = Hub()
    s = FakeSocket()
    hub.register(s, H)

    async def handler(env):
        return await events.handle_event(env, hub)

    async def no_dlq(env):
        raise AssertionError

    core = ConsumerCore("notification-service-test", handler, no_dlq, idempotency=BoundedSeen(), service="t")
    rid = new_id()
    ev = make_event(
        "review.created",
        "review",
        rid,
        {"review_id": rid, "reservation_id": R, "property_id": P, "guest_id": G, "host_id": H, "rating": 4},
        "guest:" + G,
        idempotency_key=f"review.created:{rid}",
    )
    for off in range(4):
        await core.process("review.created", 0, off, P.encode(), ev.to_bytes())
    assert len(s.sent) == 1 and s.sent[0]["payload"]["rating"] == 4


async def test_old_events_are_skipped_not_pushed():
    """A brand new consumer group re-reads the topics from the start; that history must not reach browsers."""
    hub = Hub()
    s = FakeSocket()
    hub.register(s, G)
    old = booking_event("pending", G, H, P)
    old.timestamp = datetime.now(UTC) - timedelta(minutes=10)
    assert await events.handle_event(old, hub) == "STALE"
    assert s.sent == [] and hub.stats.events_stale == 1
    assert (await events.handle_event(booking_event("pending", G, H, P), hub)).startswith("PUSHED")
    assert len(s.sent) == 1


async def test_bounded_seen_forgets_the_oldest():
    seen = BoundedSeen(capacity=3)
    for k in "abcd":
        await seen.mark("g", k, "e")
    assert not await seen.seen("g", "a") and await seen.seen("g", "d")
    assert not await seen.seen("other-group", "d")


def test_stats_snapshot_shape():
    assert set(Stats().snapshot(Hub())) >= {"connections", "pushes", "latency_ms", "events_received"}
