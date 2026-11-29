"""Kafka consumer handlers: property-search-sync, property-cache-invalidator, property-rating-updater.

Handlers are called directly with real envelopes against the real databases; ConsumerCore (the shared library's
per-message logic) is used where retry/idempotency behaviour matters.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app import events
from stayshare_common.db import get_mongo_db
from stayshare_common.envelope import make_event
from stayshare_common.idempotency import MongoIdempotency
from stayshare_common.ids import new_id
from stayshare_common.kafka import ConsumerCore, NonRetryableError
from tests.conftest import make_body


async def mk(client, host, **over):
    res = await client.post("/properties/create", json=make_body(**over), headers=host["h"])
    assert res.status_code == 201
    return res.json()


def prop_event(topic, p):
    payload = {"property_id": p["property_id"], "host_id": p["host_id"]}
    if topic != "property.deleted":
        payload.update(changed_fields=["x"], nightly_price=p["nightly_price"], status=p["status"],
                       version=p["version"])
    return make_event(topic, "property", p["property_id"], payload, "system",
                      idempotency_key=f"ztest-{topic}-{new_id()}")


def review_event(pid, host_id, rating=5):
    return make_event("review.created", "review", new_id(), {
        "review_id": new_id(), "reservation_id": new_id(), "property_id": pid, "guest_id": new_id(),
        "host_id": host_id, "rating": rating}, "system", idempotency_key=f"ztest-review-{new_id()}")


async def mongo_doc(pid):
    return await get_mongo_db().property_search.find_one({"property_id": pid}, {"_id": 0})


# ----------------------------------------------------------------------------- property-search-sync
async def test_search_sync_create_update_delete(client, actors):
    host = await actors.host()
    p = await mk(client, host, nightly_price=120.0)
    pid = p["property_id"]
    assert await mongo_doc(pid) is None  # eventual consistency: nothing until the consumer runs

    await events.handle_search_sync(prop_event("property.created", p))
    d = await mongo_doc(pid)
    assert d["nightly_price"] == 120.0 and d["amenities"] == ["kitchen", "wifi"] and d["status"] == "ACTIVE"
    assert d["location"]["coordinates"] == [-121.89, 37.33] and d["version"] == 1

    up = await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 99.0,
                                                        "amenities": ["pool"]}, headers=host["h"])
    await events.handle_search_sync(prop_event("property.updated", up.json()))
    d = await mongo_doc(pid)
    assert d["nightly_price"] == 99.0 and d["amenities"] == ["pool"] and d["version"] == 2

    await client.post("/properties/delete", json={"property_id": pid}, headers=host["h"])
    await events.handle_search_sync(prop_event("property.deleted", {**p, "version": 3}))
    assert await mongo_doc(pid) is None


async def test_search_sync_is_idempotent_and_order_proof(client, actors):
    """A duplicated or re-ordered event can never move the Mongo copy backwards: it always copies the CURRENT row."""
    host = await actors.host()
    p = await mk(client, host, nightly_price=100.0)
    pid = p["property_id"]
    old_event = prop_event("property.created", p)
    await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 250.0},
                      headers=host["h"])
    await events.handle_search_sync(old_event)  # the OLD event arrives after the update happened
    await events.handle_search_sync(old_event)  # ... twice
    assert (await mongo_doc(pid))["nightly_price"] == 250.0
    assert await get_mongo_db().property_search.count_documents({"property_id": pid}) == 1


async def test_search_sync_through_consumer_core_skips_duplicates(client, actors):
    host = await actors.host()
    p = await mk(client, host)
    ev = prop_event("property.created", p)
    calls = []

    async def handler(env):
        calls.append(env.event_id)
        return await events.handle_search_sync(env)

    async def dlq(_):
        pass

    core = ConsumerCore(events.SYNC_GROUP, handler, dlq, idempotency=MongoIdempotency(get_mongo_db()))
    for _ in range(3):
        out = await core.process("property.created", 0, 0, b"k", ev.to_bytes())
    assert len(calls) == 1 and out.status == "DUPLICATE_SKIPPED"


async def test_search_sync_rejects_event_without_property_id():
    ev = make_event("property.deleted", "property", new_id(), {"property_id": "", "host_id": new_id()}, "system")
    with pytest.raises(NonRetryableError):
        await events.handle_search_sync(ev)


# ----------------------------------------------------------------------------- property-cache-invalidator
@pytest.mark.parametrize("topic", ["booking.pending", "booking.approved", "booking.declined", "booking.cancelled",
                                   "booking.expired", "review.created"])
async def test_cache_invalidator_clears_detail_and_bumps_version(redis_client, topic):
    pid = new_id()
    await redis_client.set(f"property:{pid}", "{}", ex=60)
    v = int(await redis_client.get("search:ver") or 0)
    if topic == "review.created":
        ev = review_event(pid, new_id())
    else:
        base = {"reservation_id": new_id(), "property_id": pid, "guest_id": new_id(), "host_id": new_id(),
                "check_in": "2035-01-01", "check_out": "2035-01-03"}
        extra = ({"guest_count": 2, "total_price": 1.0, "hold_expires_at": "2035-01-02T00:00:00.000Z"}
                 if topic == "booking.pending" else {"from_status": "PENDING", "to_status": "X"})
        ev = make_event(topic, "reservation", base["reservation_id"], {**base, **extra}, "system",
                        idempotency_key=f"ztest-{topic}-{new_id()}")
    await events.handle_cache_invalidation(ev)
    assert await redis_client.exists(f"property:{pid}") == 0
    assert int(await redis_client.get("search:ver")) == v + 1


async def test_cache_invalidator_raises_when_redis_is_down():
    from redis.asyncio import Redis

    from stayshare_common import db as common_db
    common_db._redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=1, socket_timeout=1)
    with pytest.raises(Exception):  # noqa: B017 - so the shared consumer retries, then dead-letters
        await events.handle_cache_invalidation(review_event(new_id(), new_id()))


# ----------------------------------------------------------------------------- property-rating-updater
async def add_reviews(pid, host_id, ratings):
    await get_mongo_db().reviews.insert_many([
        {"review_id": new_id(), "reservation_id": new_id(), "property_id": pid, "guest_id": new_id(),
         "host_id": host_id, "rating": r, "review_text": "ZTEST",
         "created_datetime": datetime.now(UTC)} for r in ratings])


async def test_rating_updater_recomputes_and_invalidates(client, actors, redis_client):
    host = await actors.host()
    p = await mk(client, host)
    pid = p["property_id"]
    await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])  # warm the cache
    assert await redis_client.exists(f"property:{pid}") == 1

    await add_reviews(pid, host["id"], [5, 4, 4])
    ev = review_event(pid, host["id"], 4)
    await events.handle_rating(ev)
    got = (await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])).json()
    assert got["rating"] == 4.33 and got["review_count"] == 3
    assert got["version"] == 1  # a review must not invalidate a host's open edit form
    assert (await mongo_doc(pid))["rating"] == 4.33  # Mongo copy follows without waiting for another event

    await events.handle_rating(ev)  # redelivery: same result
    await events.handle_rating(review_event(pid, host["id"]))  # a duplicate-looking recompute is harmless
    again = (await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])).json()
    assert again["rating"] == 4.33 and again["review_count"] == 3

    await add_reviews(pid, host["id"], [1])
    await events.handle_rating(review_event(pid, host["id"], 1))
    last = (await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])).json()
    assert last["rating"] == 3.5 and last["review_count"] == 4


async def test_rating_updater_unknown_property_is_non_retryable(db):  # needs the real stores (or skips)
    with pytest.raises(NonRetryableError):
        await events.handle_rating(review_event(new_id(), new_id()))


async def test_rating_updater_exposed_in_search_filters(client, actors):
    host = await actors.host()
    p = await mk(client, host)
    await add_reviews(p["property_id"], host["id"], [5, 5])
    await events.handle_rating(review_event(p["property_id"], host["id"], 5))
    res = await client.post("/properties/search", json={"host_id": host["id"], "min_rating": 4.9}, headers=host["h"])
    assert [i["property_id"] for i in res.json()["items"]] == [p["property_id"]]
    async with actors.sm() as s:
        n = (await s.execute(text("SELECT review_count FROM properties WHERE property_id=:p"),
                             {"p": p["property_id"]})).scalar_one()
    assert n == 2
