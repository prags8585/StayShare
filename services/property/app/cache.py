"""Redis cache for property-service (main.md 7.4). Mandatory feature #4.

Keys
  search:ver                      integer. INCR = every cached search page becomes unreachable at once.
  search:v{ver}:{sha1(query)}     JSON search page, TTL 120 s.
  property:{property_id}          JSON property detail, TTL 600 s.

Rules
  * Circuit breaker: after one failed Redis call the cache is skipped for BREAKER_S seconds, so a dead Redis costs
    ONE connect timeout, not one per request (measured: without it every request paid ~1 s). It is half-open: when
    the window ends only ONE request probes Redis, the others keep bypassing until it answers. (Measured: 16
    concurrent probes of a stopped container blocked the thread pool in DNS lookups for ~25 s and stalled
    every request, MySQL and Mongo included.)
  * Missed invalidations: a write that could not reach Redis sets `_dirty`. The first time Redis answers again we
    INCR search:ver and delete every property:* key BEFORE serving from it, so entries that survived the outage
    (Redis restarts with its snapshot) can never be served stale.
  * SEARCH_CACHE_TTL_S=0 switches caching off entirely (used by the benchmark: "cache off" with Redis healthy).
  * A reader reads `search:ver` BEFORE it reads the database and stores its page under that old version. If a
    write lands in between, the page goes to an already-dead key, so a stale page can never be served.
  * Redis down (or slow) -> the caller reads the database and answers `X-Cache: BYPASS`. The site never fails
    because the cache is down.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

from redis.exceptions import RedisError

from stayshare_common.config import get_settings
from stayshare_common.db import get_redis

log = logging.getLogger("property-service.cache")

SEARCH_VER_KEY = "search:ver"
CACHE_ERRORS = (RedisError, OSError, TimeoutError)  # redis.asyncio raises these when the server is unreachable


BREAKER_S = 5.0
_down_until = 0.0  # monotonic time until which Redis is treated as down
_suspect = False  # Redis failed before and has not answered since: the next caller is the single probe
_dirty = False  # an invalidation was missed while Redis was unreachable


def reset_state() -> None:
    """Forget breaker/dirty state (tests)."""
    global _down_until, _dirty, _suspect
    _down_until, _dirty, _suspect = 0.0, False, False


def _enabled() -> bool:
    return get_settings().search_cache_ttl_s > 0 and get_settings().property_cache_ttl_s > 0


def _tripped() -> bool:
    return time.monotonic() < _down_until


def _trip() -> None:
    global _down_until, _suspect
    _down_until = time.monotonic() + BREAKER_S
    _suspect = True


def _skip_redis() -> bool:
    """True -> do not touch Redis (cache disabled, breaker open, or somebody else is already probing)."""
    global _down_until
    if not _enabled() or _tripped():
        return True
    if _suspect:  # half-open: pre-trip so concurrent requests bypass while this one probes
        _down_until = time.monotonic() + BREAKER_S
    return False


def _redis_answered() -> None:
    global _down_until, _suspect
    if _suspect:
        _down_until, _suspect = 0.0, False


async def _recover(r) -> None:
    """Redis is reachable again after we missed invalidations: drop everything that could be stale."""
    global _dirty
    if not _dirty:
        return
    async with r.pipeline(transaction=False) as pipe:
        pipe.incr(SEARCH_VER_KEY)
        await pipe.execute()
    async for key in r.scan_iter(match="property:*", count=500):
        await r.delete(key)
    _dirty = False
    log.warning("redis is back: flushed property:* and bumped search:ver after missed invalidations")


def property_key(property_id: str) -> str:
    return f"property:{property_id}"


def query_hash(normalized: dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps(normalized, sort_keys=True, default=str).encode()).hexdigest()


class SearchSlot:
    """Result of looking a search up in the cache: hit payload, or the key to fill after a miss."""

    def __init__(self, state: str, key: str | None = None, payload: dict[str, Any] | None = None):
        self.state, self.key, self.payload = state, key, payload  # state: HIT | MISS | BYPASS


async def search_lookup(normalized: dict[str, Any]) -> SearchSlot:
    if _skip_redis():
        return SearchSlot("BYPASS")
    try:
        r = get_redis()
        await _recover(r)
        ver = int(await r.get(SEARCH_VER_KEY) or 0)
        key = f"search:v{ver}:{query_hash(normalized)}"
        hit = await r.get(key)
        _redis_answered()
    except CACHE_ERRORS as e:
        log.warning("redis unavailable, search bypasses the cache for %ss: %s", BREAKER_S, e)
        _trip()
        return SearchSlot("BYPASS")
    if hit is not None:
        return SearchSlot("HIT", key, json.loads(hit))
    return SearchSlot("MISS", key)


async def search_store(slot: SearchSlot, payload: dict[str, Any]) -> str:
    if slot.state != "MISS" or slot.key is None:
        return slot.state
    try:
        await get_redis().set(slot.key, json.dumps(payload, default=str), ex=get_settings().search_cache_ttl_s)
    except CACHE_ERRORS as e:
        log.warning("could not store search page in redis: %s", e)
        _trip()
        return "BYPASS"
    return "MISS"


async def property_lookup(property_id: str) -> tuple[str, dict[str, Any] | None]:
    """(state, payload). state is HIT, MISS or BYPASS."""
    if _skip_redis():
        return "BYPASS", None
    try:
        r = get_redis()
        await _recover(r)
        hit = await r.get(property_key(property_id))
        _redis_answered()
    except CACHE_ERRORS as e:
        log.warning("redis unavailable, property read bypasses the cache for %ss: %s", BREAKER_S, e)
        _trip()
        return "BYPASS", None
    return ("HIT", json.loads(hit)) if hit is not None else ("MISS", None)


async def property_store(property_id: str, payload: dict[str, Any]) -> None:
    try:
        await get_redis().set(property_key(property_id), json.dumps(payload, default=str),
                              ex=get_settings().property_cache_ttl_s)
    except CACHE_ERRORS as e:
        log.warning("could not store property in redis: %s", e)
        _trip()


async def invalidate(property_id: str | None, *, strict: bool = False) -> bool:
    """DEL property:{id} and INCR search:ver. Call AFTER the database transaction has committed.

    strict=False (HTTP write path): a Redis outage is logged, the committed write still succeeds, and `_dirty`
    makes the next successful Redis contact flush everything (see module docstring).
    strict=True (Kafka consumers): always try, and re-raise so the consumer retries and, if Redis stays down,
    dead-letters the event.
    """
    global _dirty
    if _tripped() and not strict:
        _dirty = True
        return False
    try:
        r = get_redis()
        async with r.pipeline(transaction=True) as pipe:
            if property_id:
                pipe.delete(property_key(property_id))
            pipe.incr(SEARCH_VER_KEY)
            await pipe.execute()
        return True
    except CACHE_ERRORS as e:
        log.warning("cache invalidation failed for %s: %s", property_id, e)
        _trip()
        _dirty = True
        if strict:
            raise
        return False
