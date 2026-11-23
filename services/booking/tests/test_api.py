"""POST /bookings/* : validation, idempotency, ownership, state changes, queries (real MySQL, fake Kafka)."""

import uuid

from app import worker
from stayshare_common.db import get_redis
from tests.conftest import future, key


def req(pid, ci=None, co=None, guests=2, **extra):
    return {"property_id": pid, "check_in": ci or future(30), "check_out": co or future(33), "guest_count": guests,
            **extra}


async def post(client, path, guest, body, k=None):
    headers = {**guest["h"]}
    if k is not False:
        headers["Idempotency-Key"] = key() if k is None else k
    return await client.post(path, json=body, headers=headers)


async def book_and_process(client, published, guest, pid, ci=None, co=None, guests=2):
    """Request through the API, then let the worker decide (what Kafka does in the real system)."""
    res = await post(client, "/bookings/request", guest, req(pid, ci, co, guests))
    assert res.status_code == 202, res.text
    env = [e for e, _ in published if e.event_type == "booking.requested"][-1]
    await worker.handle_requested(env)
    return res.json()["reservation_id"]


# ----------------------------------------------------------------------------- POST /bookings/request
async def test_request_returns_202_processing_and_publishes(client, world, published):
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    k = key()
    res = await post(client, "/bookings/request", guest, req(pid, guest_message="late arrival"), k)
    assert res.status_code == 202
    body = res.json()
    assert body["status"] == "PROCESSING" and body["trace_id"] == res.headers["X-Trace-Id"]

    env, kafka_key = published[0]
    assert env.event_type == "booking.requested" and kafka_key == pid  # message key = property_id
    assert env.idempotency_key == k  # = the Idempotency-Key header
    assert env.trace_id == body["trace_id"] and env.actor_id == f"guest:{guest['id']}"
    assert env.payload["reservation_id"] == body["reservation_id"] and env.payload["guest_message"] == "late arrival"
    assert await get_redis().get(f"booking:req:{body['reservation_id']}") == "PROCESSING"
    assert await world.rows(pid) == []  # the API never writes the reservation: only the worker does


async def test_get_is_processing_before_the_worker_then_the_reservation(client, world, published):
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    rid = (await post(client, "/bookings/request", guest, req(pid))).json()["reservation_id"]
    res = await client.post("/bookings/get", json={"reservation_id": rid}, headers=guest["h"])
    assert res.status_code == 200 and res.json() == {"reservation_id": rid, "status": "PROCESSING"}

    await worker.handle_requested([e for e, _ in published if e.event_type == "booking.requested"][-1])
    res = await client.post("/bookings/get", json={"reservation_id": rid}, headers=guest["h"])
    r = res.json()
    assert r["status"] == "PENDING" and r["version"] == 1 and r["guest_id"] == guest["id"]
    assert r["price_breakdown"] == {"nights": 3, "nightly_price": 100.0, "subtotal": 300.0, "cleaning_fee": 20.0,
                                    "service_fee": 30.0, "total": 350.0} and r["total_price"] == 350.0
    assert r["hold_expires_at"] is not None and r["property_title"] == "ZTEST booking home"

    other = await world.guest()
    assert (await client.post("/bookings/get", json={"reservation_id": rid}, headers=other["h"])).status_code == 403
    assert (await client.post("/bookings/get", json={"reservation_id": str(uuid.uuid4())},
                              headers=guest["h"])).status_code == 404


async def test_request_validation(client, world, published):
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host, capacity=2)
    inactive = await world.property(host, status="INACTIVE")
    cases = [
        (req(pid, guests=3), 400, "VALIDATION_ERROR"),  # over capacity
        (req(pid, future(30), future(30)), 400, "VALIDATION_ERROR"),  # zero nights
        (req(pid, future(35), future(30)), 400, "VALIDATION_ERROR"),  # check_out before check_in
        (req(pid, future(-3), future(2)), 400, "VALIDATION_ERROR"),  # in the past
        (req(pid, guests=0), 400, "VALIDATION_ERROR"),
        ({"property_id": pid}, 400, "VALIDATION_ERROR"),  # missing fields
        (req(inactive), 422, "UNPROCESSABLE"),  # property not ACTIVE
        (req(str(uuid.uuid4())), 404, "NOT_FOUND"),
    ]
    for body, status, code in cases:
        res = await post(client, "/bookings/request", guest, body)
        assert res.status_code == status and res.json()["error"]["code"] == code, (body, res.text)
    assert published == []  # a rejected request never reaches Kafka


async def test_idempotency_key_header_is_required(client, world, published):
    guest = await world.guest()
    pid = await world.property(await world.host())
    for k in (False, "", "   ", "x" * 129):
        res = await post(client, "/bookings/request", guest, req(pid), k)
        assert res.status_code == 400, k
    assert published == []


async def test_only_guests_can_request(client, world):
    host = await world.host()
    pid = await world.property(host)
    assert (await post(client, "/bookings/request", host, req(pid))).status_code == 403
    res = await client.post("/bookings/request", json=req(pid), headers={"Idempotency-Key": key()})
    assert res.status_code == 401


async def test_duplicate_http_request_same_key_returns_same_response_one_reservation(client, world, published):
    """DoD: duplicate HTTP request with the same Idempotency-Key -> same response, one reservation."""
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    k = key()
    first = await post(client, "/bookings/request", guest, req(pid), k)
    second = await post(client, "/bookings/request", guest, req(pid), k)
    assert first.status_code == second.status_code == 202 and first.json() == second.json()
    assert len([e for e, _ in published if e.event_type == "booking.requested"]) == 1  # not published twice

    # even if both copies reach the worker (a crash between publish and store), there is still ONE reservation
    env = published[0][0]
    await worker.handle_requested(env)
    await worker.handle_requested(env)
    assert len(await world.rows(pid)) == 1


async def test_same_key_different_body_or_user_is_409(client, world, published):
    host, g1, g2 = await world.host(), await world.guest(), await world.guest()
    pid = await world.property(host)
    k = key()
    assert (await post(client, "/bookings/request", g1, req(pid), k)).status_code == 202
    res = await post(client, "/bookings/request", g1, req(pid, guests=3), k)
    assert res.status_code == 409 and res.json()["error"]["code"] == "DUPLICATE_REQUEST"
    res = await post(client, "/bookings/request", g2, req(pid), k)  # somebody else's key is never answered with theirs
    assert res.status_code == 409 and res.json()["error"]["code"] == "DUPLICATE_REQUEST"


async def test_fast_precheck_409_for_obvious_conflicts(client, world, published):
    host, g1, g2 = await world.host(), await world.guest(), await world.guest()
    pid = await world.property(host)
    await book_and_process(client, published, g1, pid, future(40), future(44))
    n = len(published)

    res = await post(client, "/bookings/request", g2, req(pid, future(42), future(46)))
    assert res.status_code == 409 and res.json()["error"]["code"] == "DATE_CONFLICT"
    assert res.json()["error"]["details"]["conflicts_with"]["source"] == "reservation"
    assert len(published) == n  # fast path: nothing was queued

    await world.block(pid, future(50), future(52))
    res = await post(client, "/bookings/request", g2, req(pid, future(51), future(53)))
    assert res.status_code == 409 and res.json()["error"]["details"]["conflicts_with"]["source"] == "block"
    # check_out is exclusive: arriving on the day the previous guest leaves is fine
    assert (await post(client, "/bookings/request", g2, req(pid, future(44), future(46)))).status_code == 202


async def test_broker_down_is_503_and_a_retry_with_the_same_key_works(client, world, published, monkeypatch):
    from app import events
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)

    async def boom(env, key):
        raise ConnectionError("kafka down")

    real = events.publish
    monkeypatch.setattr(events, "publish", boom)
    k = key()
    res = await post(client, "/bookings/request", guest, req(pid), k)
    assert res.status_code == 503 and res.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    monkeypatch.setattr(events, "publish", real)
    res = await post(client, "/bookings/request", guest, req(pid), k)  # nothing was stored, so the retry is a fresh try
    assert res.status_code == 202


# ----------------------------------------------------------------------------- approve / decline / cancel
async def test_approve_flow_events_history_and_version(client, world, published):
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    rid = await book_and_process(client, published, guest, pid)

    res = await post(client, "/bookings/approve", host, {"reservation_id": rid})
    assert res.status_code == 200 and res.json()["status"] == "CONFIRMED" and res.json()["version"] == 2
    ev, kafka_key = [x for x in published if x[0].event_type == "booking.approved"][0]
    assert kafka_key == pid and ev.payload["from_status"] == "PENDING" and ev.payload["to_status"] == "CONFIRMED"
    assert ev.payload["host_id"] == host["id"] and ev.actor_id == f"host:{host['id']}"

    hist = await world.sql("SELECT from_status, to_status, actor_id FROM reservation_status_history "
                           "WHERE reservation_id=:r ORDER BY id", r=rid)
    assert [(h[0], h[1]) for h in hist] == [(None, "PENDING"), ("PENDING", "CONFIRMED")]
    assert hist[1][2] == f"host:{host['id']}"


async def test_approve_twice_and_wrong_people(client, world, published):
    host, other_host, guest = await world.host(), await world.host(), await world.guest()
    pid = await world.property(host)
    rid = await book_and_process(client, published, guest, pid)

    assert (await post(client, "/bookings/approve", other_host, {"reservation_id": rid})).status_code == 403
    assert (await post(client, "/bookings/approve", guest, {"reservation_id": rid})).status_code == 403  # role
    assert (await post(client, "/bookings/decline", other_host, {"reservation_id": rid})).status_code == 403
    assert (await post(client, "/bookings/approve", host, {"reservation_id": str(uuid.uuid4())})).status_code == 404

    assert (await post(client, "/bookings/approve", host, {"reservation_id": rid})).status_code == 200
    res = await post(client, "/bookings/approve", host, {"reservation_id": rid})  # new key: a real second attempt
    assert res.status_code == 409 and res.json()["error"]["code"] == "INVALID_TRANSITION"
    assert res.json()["error"]["details"]["current_status"] == "CONFIRMED"
    res = await post(client, "/bookings/decline", host, {"reservation_id": rid})
    assert res.status_code == 409 and res.json()["error"]["code"] == "INVALID_TRANSITION"


async def test_decline_frees_the_dates(client, world, published):
    host, g1, g2 = await world.host(), await world.guest(), await world.guest()
    pid = await world.property(host)
    rid = await book_and_process(client, published, g1, pid, future(60), future(63))
    res = await post(client, "/bookings/decline", host, {"reservation_id": rid, "reason": "maintenance"})
    assert res.json()["status"] == "DECLINED" and res.json()["cancellation_reason"] == "maintenance"
    ev = [e for e, _ in published if e.event_type == "booking.declined"][0]
    assert ev.payload["reason"] == "maintenance"
    # the same dates can be booked again
    rid2 = await book_and_process(client, published, g2, pid, future(60), future(63))
    got = await client.post("/bookings/get", json={"reservation_id": rid2}, headers=g2["h"])
    assert got.json()["status"] == "PENDING"


async def test_cancel_by_guest_or_host_requires_reason_and_frees_dates(client, world, published):
    host, guest, stranger = await world.host(), await world.guest(), await world.guest()
    pid = await world.property(host)
    rid = await book_and_process(client, published, guest, pid)
    await post(client, "/bookings/approve", host, {"reservation_id": rid})

    assert (await post(client, "/bookings/cancel", guest, {"reservation_id": rid})).status_code == 400  # no reason
    assert (await post(client, "/bookings/cancel", stranger, {"reservation_id": rid, "reason": "x"})).status_code == 403
    res = await post(client, "/bookings/cancel", guest, {"reservation_id": rid, "reason": "change of plans"})
    assert res.status_code == 200 and res.json()["status"] == "CANCELLED"
    assert res.json()["cancellation_reason"] == "change of plans"
    ev = [e for e, _ in published if e.event_type == "booking.cancelled"][0]
    assert ev.payload["from_status"] == "CONFIRMED" and ev.payload["reason"] == "change of plans"
    res = await post(client, "/bookings/cancel", host, {"reservation_id": rid, "reason": "again"})
    assert res.status_code == 409  # already cancelled

    # a HOST may cancel too (a pending one here)
    rid2 = await book_and_process(client, published, guest, pid, future(70), future(72))
    res = await post(client, "/bookings/cancel", host, {"reservation_id": rid2, "reason": "pipe burst"})
    assert res.status_code == 200 and res.json()["status"] == "CANCELLED"


async def test_transition_idempotency_replay(client, world, published):
    """Same Idempotency-Key -> the stored response, no second transition, but the event is re-published."""
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    rid = await book_and_process(client, published, guest, pid)
    k = key()
    first = await post(client, "/bookings/approve", host, {"reservation_id": rid}, k)
    second = await post(client, "/bookings/approve", host, {"reservation_id": rid}, k)
    assert first.status_code == second.status_code == 200 and first.json() == second.json()
    assert (await world.rows(pid))[0]["version"] == 2  # moved once
    hist = await world.sql("SELECT COUNT(*) FROM reservation_status_history WHERE reservation_id=:r", r=rid)
    assert hist[0][0] == 2
    approved = [e for e, _ in published if e.event_type == "booking.approved"]
    assert len(approved) == 2 and approved[0].idempotency_key == approved[1].idempotency_key  # consumers dedupe

    res = await post(client, "/bookings/approve", host, {"reservation_id": str(uuid.uuid4())}, k)
    assert res.status_code == 409 and res.json()["error"]["code"] == "DUPLICATE_REQUEST"  # same key, other body
    assert (await post(client, "/bookings/approve", host, {"reservation_id": rid}, False)).status_code == 400


async def test_approve_after_the_hold_expired_is_invalid(client, world, published):
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    rid = await book_and_process(client, published, guest, pid)
    await world.sql("UPDATE reservations SET hold_expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 MINUTE "
                    "WHERE reservation_id=:r", r=rid)
    res = await post(client, "/bookings/approve", host, {"reservation_id": rid})
    assert res.status_code == 409 and "expired" in res.json()["error"]["message"]


# ----------------------------------------------------------------------------- queries
async def test_by_property_and_by_guest(client, world, published):
    host, other_host, g1, g2 = await world.host(), await world.host(), await world.guest(), await world.guest()
    pid = await world.property(host)
    r1 = await book_and_process(client, published, g1, pid, future(30), future(32))
    r2 = await book_and_process(client, published, g2, pid, future(40), future(42))
    await post(client, "/bookings/approve", host, {"reservation_id": r2})

    res = await client.post("/bookings/byProperty", json={"property_id": pid}, headers=host["h"])
    assert res.status_code == 200 and res.json()["total"] == 2
    assert [i["reservation_id"] for i in res.json()["items"]] == [r2, r1]  # latest check-in first
    assert res.json()["items"][0]["guest_name"] == "Zed Guest"
    res = await client.post("/bookings/byProperty", json={"property_id": pid, "status": "CONFIRMED"},
                            headers=host["h"])
    assert [i["reservation_id"] for i in res.json()["items"]] == [r2]
    assert (await client.post("/bookings/byProperty", json={"property_id": pid},
                              headers=other_host["h"])).status_code == 403
    assert (await client.post("/bookings/byProperty", json={"property_id": pid}, headers=g1["h"])).status_code == 403
    assert (await client.post("/bookings/byProperty", json={"property_id": str(uuid.uuid4())},
                              headers=host["h"])).status_code == 404

    res = await client.post("/bookings/byGuest", json={"guest_id": g1["id"], "when": "upcoming"}, headers=g1["h"])
    assert [i["reservation_id"] for i in res.json()["items"]] == [r1]
    res = await client.post("/bookings/byGuest", json={"guest_id": g1["id"], "when": "past"}, headers=g1["h"])
    assert res.json()["total"] == 0
    assert (await client.post("/bookings/byGuest", json={"guest_id": g1["id"]}, headers=g2["h"])).status_code == 403
    assert (await client.post("/bookings/byGuest", json={"guest_id": g1["id"], "page_size": 51},
                              headers=g1["h"])).status_code == 400


async def test_by_guest_past_and_status_filter(client, world, published):
    host, guest = await world.host(), await world.guest()
    pid = await world.property(host)
    await world.sql(
        "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, guest_count, "
        "nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, trace_id) VALUES "
        "(:r, :p, :g, :h, CURDATE() - INTERVAL 10 DAY, CURDATE() - INTERVAL 8 DAY, 2, 100, 0, 200, '{}', "
        "'COMPLETED', :k, :t)", r=str(uuid.uuid4()), p=pid, g=guest["id"], h=host["id"], k=key(), t=str(uuid.uuid4()))
    res = await client.post("/bookings/byGuest", json={"guest_id": guest["id"], "when": "past"}, headers=guest["h"])
    assert res.json()["total"] == 1 and res.json()["items"][0]["status"] == "COMPLETED"
    res = await client.post("/bookings/byGuest", json={"guest_id": guest["id"], "status": "CANCELLED"},
                            headers=guest["h"])
    assert res.json()["total"] == 0

