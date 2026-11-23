"""MANDATORY FEATURE #4: Redis cache invalidation (PDF 13.14). Phase 2 DoD:

  * MISS -> HIT
  * host updates the price -> the next read is a MISS and shows the NEW price (never stale)
  * with Redis stopped, search still works and answers X-Cache: BYPASS
"""

import pytest
from redis.asyncio import Redis

from app import cache
from stayshare_common import db as common_db
from tests.conftest import make_body


async def mk(client, host, **over):
    res = await client.post("/properties/create", json=make_body(**over), headers=host["h"])
    assert res.status_code == 201
    return res.json()


def q(host, **over):
    return {"host_id": host["id"], "text": "ZTEST", "strategy": "mysql", **over}


async def search(client, h, body):
    res = await client.post("/properties/search", json=body, headers=h)
    assert res.status_code == 200, res.text
    return res


async def test_search_miss_then_hit(client, actors):
    host = await actors.host()
    await mk(client, host)
    first = await search(client, host["h"], q(host))
    second = await search(client, host["h"], q(host))
    assert first.headers["X-Cache"] == "MISS" and second.headers["X-Cache"] == "HIT"
    assert first.json() == second.json()
    other = await search(client, host["h"], q(host, sort="price_desc"))  # a different query is its own entry
    assert other.headers["X-Cache"] == "MISS"


async def test_equal_queries_share_one_entry(client, actors):
    host = await actors.host()
    await mk(client, host)
    a = await search(client, host["h"], q(host, amenities=["wifi", "kitchen"], property_types=["HOUSE", "APARTMENT"]))
    b = await search(client, host["h"], q(host, amenities=["kitchen", "wifi"], property_types=["APARTMENT", "HOUSE"]))
    assert a.headers["X-Cache"] == "MISS" and b.headers["X-Cache"] == "HIT"  # order of lists does not matter


async def test_price_update_is_never_served_stale(client, actors, redis_client):
    host = await actors.host()
    p = await mk(client, host, nightly_price=150.0)
    pid = p["property_id"]

    s1, s2 = await search(client, host["h"], q(host)), await search(client, host["h"], q(host))
    d1 = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    d2 = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert (s1.headers["X-Cache"], s2.headers["X-Cache"]) == ("MISS", "HIT")
    assert (d1.headers["X-Cache"], d2.headers["X-Cache"]) == ("MISS", "HIT")
    assert s2.json()["items"][0]["nightly_price"] == 150.0 and d2.json()["nightly_price"] == 150.0
    assert await redis_client.exists(f"property:{pid}") == 1
    ver_before = int(await redis_client.get("search:ver"))

    up = await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 199.0},
                           headers=host["h"])
    assert up.status_code == 200

    assert await redis_client.exists(f"property:{pid}") == 0  # DEL property:{id}
    assert int(await redis_client.get("search:ver")) == ver_before + 1  # INCR search:ver
    s3 = await search(client, host["h"], q(host))
    d3 = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert s3.headers["X-Cache"] == "MISS" and d3.headers["X-Cache"] == "MISS"
    assert s3.json()["items"][0]["nightly_price"] == 199.0  # the NEW price, never the stale 150
    assert d3.json()["nightly_price"] == 199.0 and d3.json()["version"] == 2
    s4 = await search(client, host["h"], q(host))
    assert s4.headers["X-Cache"] == "HIT" and s4.json()["items"][0]["nightly_price"] == 199.0


async def test_every_write_invalidates(client, actors, redis_client):
    """create, update, delete and availability changes all bump search:ver and drop property:{id}."""
    host = await actors.host()

    async def ver() -> int:
        return int(await redis_client.get("search:ver") or 0)

    v = await ver()
    p = await mk(client, host)
    pid = p["property_id"]
    assert await ver() == v + 1  # create

    await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert await redis_client.exists(f"property:{pid}") == 1
    res = await client.post("/properties/availability", json={
        "property_id": pid, "action": "block", "start_date": "2034-01-01", "end_date": "2034-01-03"},
        headers=host["h"])
    assert res.status_code == 200
    assert await ver() == v + 2 and await redis_client.exists(f"property:{pid}") == 0  # availability

    await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    await client.post("/properties/delete", json={"property_id": pid}, headers=host["h"])
    assert await ver() == v + 3 and await redis_client.exists(f"property:{pid}") == 0  # delete
    res = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert res.status_code == 404  # and the cache did not keep a deleted property alive


async def test_rejected_update_does_not_invalidate(client, actors, redis_client):
    host = await actors.host()
    p = await mk(client, host)
    await client.post("/properties/get", json={"property_id": p["property_id"]}, headers=host["h"])
    v = int(await redis_client.get("search:ver") or 0)
    res = await client.post("/properties/update", json={"property_id": p["property_id"], "version": 9,
                                                         "nightly_price": 1}, headers=host["h"])
    assert res.status_code == 409
    assert int(await redis_client.get("search:ver") or 0) == v and await redis_client.exists(
        f"property:{p['property_id']}") == 1


@pytest.fixture
def redis_down():
    """Point the shared client at a port nobody listens on: exactly what `docker stop redis` looks like."""
    common_db._redis = Redis.from_url("redis://127.0.0.1:1/0", decode_responses=True, socket_connect_timeout=1,
                                      socket_timeout=1)


async def test_redis_down_search_and_get_still_work_with_bypass(client, actors, redis_down):
    host = await actors.host()
    # create/update must also survive a dead cache
    res = await client.post("/properties/create", json=make_body(), headers=host["h"])
    assert res.status_code == 201
    pid = res.json()["property_id"]

    for strategy in ("mysql", "mongo"):
        res = await search(client, host["h"], q(host, strategy=strategy))
        assert res.headers["X-Cache"] == "BYPASS"
        if strategy == "mysql":
            assert res.json()["total"] == 1

    res = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert res.status_code == 200 and res.headers["X-Cache"] == "BYPASS"
    res = await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 160},
                            headers=host["h"])
    assert res.status_code == 200  # the committed write is not failed by an invalidation error


async def test_cache_primitives(redis_client):
    """The stale-write race: a page stored under an OLD version is unreachable after INCR search:ver."""
    slot = await cache.search_lookup({"zz": "race-test"})
    assert slot.state == "MISS"
    await cache.invalidate(None)  # a writer commits and bumps the version while the reader is still reading
    await cache.search_store(slot, {"items": ["stale"], "total": 1, "page": 1, "page_size": 20})
    again = await cache.search_lookup({"zz": "race-test"})
    assert again.state == "MISS"  # the stale page went to a dead key and is never returned


async def test_strict_invalidate_raises_when_redis_down(redis_down):
    assert await cache.invalidate("x") is False  # HTTP path: log and carry on
    with pytest.raises(Exception):  # noqa: B017 - consumer path: raise so Kafka retries / dead-letters
        await cache.invalidate("x", strict=True)


# ----------------------------------------------------------------------------- resilience of the cache itself
async def test_circuit_breaker_skips_redis_after_first_failure(client, actors, redis_down, monkeypatch):
    """A dead Redis must cost ONE failed attempt, not one per request (measured: ~1 s each without the breaker)."""
    host = await actors.host()
    calls = []
    real = cache.get_redis

    def counting():
        calls.append(1)
        return real()

    monkeypatch.setattr(cache, "get_redis", counting)
    for _ in range(5):
        res = await search(client, host["h"], q(host))
        assert res.headers["X-Cache"] == "BYPASS"
    assert len(calls) == 1  # only the first request touched Redis; the next 4 skipped it


async def test_entries_that_survive_an_outage_are_never_served_stale(client, actors, redis_client):
    """Redis restarts WITH its data. A write made while it was down could not invalidate: the old entry would come
    back. The first successful contact afterwards must flush it (the `_dirty` mechanism)."""
    host = await actors.host()
    p = await mk(client, host, nightly_price=150.0)
    pid = p["property_id"]
    await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])  # fills property:{pid}
    assert await redis_client.exists(f"property:{pid}") == 1

    good = common_db._redis
    common_db._redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=1, socket_timeout=1)  # outage
    res = await client.post("/properties/update", json={"property_id": pid, "version": 1, "nightly_price": 175.0},
                            headers=host["h"])
    assert res.status_code == 200  # the committed write is not failed by the dead cache
    assert await redis_client.exists(f"property:{pid}") == 1  # ...and the stale entry is still in Redis

    common_db._redis = good  # Redis is back (we also let the 5 s breaker window pass)
    cache._down_until = 0.0
    got = await client.post("/properties/get", json={"property_id": pid}, headers=host["h"])
    assert got.json()["nightly_price"] == 175.0 and got.headers["X-Cache"] == "MISS"  # NOT the stale 150


async def test_cache_can_be_switched_off(client, actors, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(cache, "get_settings", lambda: SimpleNamespace(search_cache_ttl_s=0, property_cache_ttl_s=0))
    host = await actors.host()
    p = await mk(client, host)
    for _ in range(2):
        assert (await search(client, host["h"], q(host))).headers["X-Cache"] == "BYPASS"
        res = await client.post("/properties/get", json={"property_id": p["property_id"]}, headers=host["h"])
        assert res.headers["X-Cache"] == "BYPASS"


async def test_half_open_breaker_lets_only_one_request_probe(client, actors, redis_down, monkeypatch):
    """When the 5 s window ends, 8 simultaneous requests must send ONE probe to a still-dead Redis, not eight
    (eight probes of a stopped container blocked the thread pool in DNS for ~25 s in the benchmark)."""
    import asyncio

    host = await actors.host()
    await search(client, host["h"], q(host))  # first failure trips the breaker
    cache._down_until = 0.0  # ...and the window passes
    calls = []
    real = cache.get_redis
    monkeypatch.setattr(cache, "get_redis", lambda: (calls.append(1), real())[1])
    results = await asyncio.gather(*[search(client, host["h"], q(host)) for _ in range(8)])
    assert all(r.headers["X-Cache"] == "BYPASS" for r in results)
    assert len(calls) == 1
