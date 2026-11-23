"""review-service API: the DoD rules (non-guest 403, second review 409, rating outside 1-5 400), idempotency,
read endpoints, host response."""

import asyncio
import uuid

from stayshare_common.db import get_mongo_db


async def create(client, headers, rid, rating=5, text="Lovely stay", key=None):
    return await client.post(
        "/reviews/create",
        headers={**headers, "Idempotency-Key": key or "ztest-rev-" + uuid.uuid4().hex},
        json={"reservation_id": rid, "rating": rating, "review_text": text},
    )


# ----------------------------------------------------------------------------- the DoD rules
async def test_guest_of_a_completed_stay_can_review(client, world, published):
    rid = await world.reservation("COMPLETED")
    r = await create(client, world.guest, rid, 4, "  Great host, a bit noisy  ")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["rating"] == 4 and body["review_text"] == "Great host, a bit noisy"
    assert body["guest_id"] == world.guest_id and body["host_id"] == world.host_id
    assert body["property_id"] == world.property_id and body["response_text"] is None
    env, key = published[-1]
    assert env.event_type == "review.created" and key == world.property_id
    assert env.payload == {
        "review_id": body["review_id"],
        "reservation_id": rid,
        "property_id": world.property_id,
        "guest_id": world.guest_id,
        "host_id": world.host_id,
        "rating": 4,
    }
    assert env.trace_id == body["trace_id"]


async def test_confirmed_stay_that_has_ended_can_be_reviewed(client, world):
    rid = await world.reservation("CONFIRMED")
    assert (await create(client, world.guest, rid)).status_code == 201


async def test_non_guest_gets_403(client, world, published):
    rid = await world.reservation()
    assert (await create(client, world.host, rid)).status_code == 403  # a host
    assert (await create(client, world.other_guest, rid)).status_code == 403  # a guest who was not on this stay
    assert (await create(client, {}, rid)).status_code == 401  # nobody
    assert published == []


async def test_second_review_gets_409(client, world, published):
    rid = await world.reservation()
    assert (await create(client, world.guest, rid, 5, "first")).status_code == 201
    r = await create(client, world.guest, rid, 1, "second, different key")
    assert r.status_code == 409 and r.json()["error"]["code"] == "DUPLICATE_REQUEST"
    # even the very same text under a new key is a second review
    assert (await create(client, world.guest, rid, 5, "first")).status_code == 409
    assert len(published) == 1
    assert await get_mongo_db().reviews.count_documents({"reservation_id": rid}) == 1


async def test_rating_outside_1_to_5_gets_400(client, world, published):
    rid = await world.reservation()
    for bad in (0, 6, -1, 4.5, "five", None):
        r = await client.post(
            "/reviews/create",
            headers={**world.guest, "Idempotency-Key": "ztest-rev-" + uuid.uuid4().hex},
            json={"reservation_id": rid, "rating": bad, "review_text": "x"},
        )
        assert r.status_code == 400, bad
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await create(client, world.guest, rid, 1)).status_code == 201  # 1 and 5 are both fine
    assert published and await get_mongo_db().reviews.count_documents({"reservation_id": rid}) == 1
    rid2 = await world.reservation()
    assert (await create(client, world.guest, rid2, 5)).status_code == 201


async def test_text_and_key_are_required(client, world):
    rid = await world.reservation()
    r = await client.post(
        "/reviews/create", headers=world.guest, json={"reservation_id": rid, "rating": 5, "review_text": "x"}
    )
    assert r.status_code == 400  # no Idempotency-Key
    assert (await create(client, world.guest, rid, 5, "")).status_code == 400
    assert (await create(client, world.guest, rid, 5, "x" * 2001)).status_code == 400


# ----------------------------------------------------------------------------- the stay must have happened
async def test_stay_rules(client, world):
    assert (await create(client, world.guest, str(uuid.uuid4()))).status_code == 404
    for status in ("PENDING", "DECLINED", "CANCELLED", "REJECTED", "EXPIRED"):
        r = await create(client, world.guest, await world.reservation(status))
        assert r.status_code == 422, status
    upcoming = await world.reservation("CONFIRMED", ended_days_ago=-5)  # check-out is in the future
    r = await create(client, world.guest, upcoming)
    assert r.status_code == 422 and "after check-out" in r.json()["error"]["message"]


# ----------------------------------------------------------------------------- idempotency and failure
async def test_same_key_replays_and_does_not_duplicate(client, world, published):
    rid = await world.reservation()
    a = await create(client, world.guest, rid, 5, "same", key="ztest-rev-k1")
    b = await create(client, world.guest, rid, 5, "same", key="ztest-rev-k1")
    assert a.status_code == b.status_code == 201 and a.json() == b.json()
    assert await get_mongo_db().reviews.count_documents({"reservation_id": rid}) == 1
    # the replay re-publishes the same event: consumers drop it by idempotency_key
    assert len(published) == 2 and published[0][0].idempotency_key == published[1][0].idempotency_key
    c = await create(client, world.guest, rid, 2, "different body", key="ztest-rev-k1")
    assert c.status_code == 409 and c.json()["error"]["code"] == "DUPLICATE_REQUEST"


async def test_concurrent_creates_make_one_review(client, world, published):
    rid = await world.reservation()
    rs = await asyncio.gather(*[create(client, world.guest, rid, 5, "race") for _ in range(10)])
    assert sorted(r.status_code for r in rs) == [201] + [409] * 9
    assert await get_mongo_db().reviews.count_documents({"reservation_id": rid}) == 1
    assert len(published) == 1


async def test_kafka_down_is_503_and_retry_with_same_key_repairs(client, world, published):
    rid = await world.reservation()
    published.fail["on"] = True
    r = await create(client, world.guest, rid, 3, "kafka is down", key="ztest-rev-k2")
    assert r.status_code == 503
    review_id = r.json()["error"]["details"]["review_id"]
    published.fail["on"] = False
    r2 = await create(client, world.guest, rid, 3, "kafka is down", key="ztest-rev-k2")
    assert r2.status_code == 201 and r2.json()["review_id"] == review_id
    assert len(published) == 1 and published[0][0].payload["review_id"] == review_id
    assert await get_mongo_db().reviews.count_documents({"reservation_id": rid}) == 1


# ----------------------------------------------------------------------------- reading
async def test_get_by_property_and_average(client, world):
    # a fresh property view: reviews written by two test guests
    r1 = await world.reservation()
    r2 = await world.reservation(guest_id=world.other_guest_id)
    await create(client, world.guest, r1, 5, "five")
    await create(client, world.other_guest, r2, 2, "two")
    rows = (
        await client.post(
            "/reviews/byProperty",
            headers=world.guest,
            json={"property_id": world.property_id, "page": 1, "page_size": 50},
        )
    ).json()
    mine = [x for x in rows["items"] if x["guest_id"] in (world.guest_id, world.other_guest_id)]
    assert {x["review_text"] for x in mine} == {"five", "two"}
    assert all(x["guest_name"].startswith("Rev ") for x in mine)
    expected = (
        await get_mongo_db()
        .reviews.aggregate(
            [{"$match": {"property_id": world.property_id}}, {"$group": {"_id": None, "a": {"$avg": "$rating"}}}]
        )
        .to_list(1)
    )[0]["a"]
    assert rows["avg_rating"] == round(expected, 2) and rows["total"] >= 2
    # newest first
    stamps = [x["created_datetime"] for x in rows["items"]]
    assert stamps == sorted(stamps, reverse=True)
    # paging
    p1 = (
        await client.post(
            "/reviews/byProperty",
            headers=world.guest,
            json={"property_id": world.property_id, "page": 1, "page_size": 1},
        )
    ).json()
    assert len(p1["items"]) == 1 and p1["total"] == rows["total"]
    # a property without reviews
    none = (
        await client.post("/reviews/byProperty", headers=world.guest, json={"property_id": str(uuid.uuid4())})
    ).json()
    assert none == {"items": [], "total": 0, "page": 1, "page_size": 10, "avg_rating": None}


async def test_get_and_by_reservation(client, world):
    rid = await world.reservation()
    review = (await create(client, world.guest, rid, 4, "ok")).json()
    got = (await client.post("/reviews/get", headers=world.other_guest, json={"review_id": review["review_id"]})).json()
    assert got["review_text"] == "ok" and got["property_title"]
    assert (
        await client.post("/reviews/get", headers=world.guest, json={"review_id": str(uuid.uuid4())})
    ).status_code == 404
    ok = await client.post("/reviews/byReservation", headers=world.host, json={"reservation_id": rid})
    assert ok.status_code == 200 and ok.json()["review_id"] == review["review_id"]
    assert (
        await client.post("/reviews/byReservation", headers=world.other_guest, json={"reservation_id": rid})
    ).status_code == 403
    assert (
        await client.post("/reviews/byReservation", headers=world.guest, json={"reservation_id": str(uuid.uuid4())})
    ).status_code == 404


# ----------------------------------------------------------------------------- host response
async def test_host_responds_once(client, world, published):
    review = (await create(client, world.guest, await world.reservation(), 3, "meh")).json()
    ref = {"review_id": review["review_id"]}
    assert (
        await client.post("/reviews/respond", headers=world.guest, json={**ref, "response_text": "hi"})
    ).status_code == 403
    assert (
        await client.post("/reviews/respond", headers=world.other_host, json={**ref, "response_text": "hi"})
    ).status_code == 403
    assert (
        await client.post("/reviews/respond", headers=world.host, json={**ref, "response_text": ""})
    ).status_code == 400
    r = await client.post(
        "/reviews/respond", headers=world.host, json={**ref, "response_text": "Thanks, we fixed the noise"}
    )
    assert r.status_code == 200 and r.json()["response_text"] == "Thanks, we fixed the noise"
    assert r.json()["response_datetime"]
    env, key = published[-1]
    assert env.event_type == "review.responded" and key == world.property_id
    assert env.payload == {"review_id": review["review_id"], "property_id": world.property_id, "host_id": world.host_id}
    # a retry with the same text repairs/re-announces, a new text is a conflict
    assert (
        await client.post(
            "/reviews/respond", headers=world.host, json={**ref, "response_text": "Thanks, we fixed the noise"}
        )
    ).status_code == 200
    assert published[-1][0].idempotency_key == env.idempotency_key
    r = await client.post("/reviews/respond", headers=world.host, json={**ref, "response_text": "Changed my mind"})
    assert r.status_code == 409
    assert (
        await client.post(
            "/reviews/respond", headers=world.host, json={"review_id": str(uuid.uuid4()), "response_text": "x"}
        )
    ).status_code == 404


async def test_by_host_lists_own_reviews_and_filters_unanswered(client, world):
    a = (await create(client, world.guest, await world.reservation(), 5, "a")).json()
    await create(client, world.other_guest, await world.reservation(guest_id=world.other_guest_id), 4, "b")
    await client.post(
        "/reviews/respond", headers=world.host, json={"review_id": a["review_id"], "response_text": "thx"}
    )
    q = {"host_id": world.host_id, "page_size": 50}
    allrows = (await client.post("/reviews/byHost", headers=world.host, json=q)).json()
    assert {"a", "b"} <= {x["review_text"] for x in allrows["items"]}
    open_ = (await client.post("/reviews/byHost", headers=world.host, json={**q, "unanswered_only": True})).json()
    texts = {x["review_text"] for x in open_["items"]}
    assert "b" in texts and "a" not in texts
    assert all(x["response_text"] is None for x in open_["items"])
    assert (
        await client.post("/reviews/byHost", headers=world.host, json={**q, "host_id": str(uuid.uuid4())})
    ).status_code == 403
    assert (await client.post("/reviews/byHost", headers=world.guest, json=q)).status_code == 403
