"""Kafka producers and consumer handlers for property-service. Uses stayshare_common.kafka only.

Producer (after the DB commit, never raises): property.created/updated/deleted/saved, availability.updated.

Consumers (all run inside the API process, see main.py, because compose has no worker for this service):
  property-search-sync       property.created|updated|deleted  -> Mongo property_search mirrors MySQL
  property-cache-invalidator booking.pending|approved|declined|cancelled|expired, review.created
                                                               -> DEL property:{id}, INCR search:ver
  property-rating-updater    review.created                    -> recompute rating/review_count, resync, invalidate
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from typing import Any

from app import cache, dal
from stayshare_common.db import get_mongo_db
from stayshare_common.envelope import Envelope, make_event
from stayshare_common.idempotency import MongoIdempotency
from stayshare_common.kafka import EventProducer, NonRetryableError, run_consumer
from stayshare_common.topics import Topics
from stayshare_common.tracing import trace_step

log = logging.getLogger("property-service.events")

SYNC_GROUP = "property-search-sync"
INVALIDATOR_GROUP = "property-cache-invalidator"
RATING_GROUP = "property-rating-updater"

_producer: EventProducer | None = None
_lock = asyncio.Lock()


async def _get_producer() -> EventProducer:
    global _producer
    async with _lock:
        if _producer is None:
            p = EventProducer()
            await p.start(retries=3, delay_s=1.0)
            _producer = p
        return _producer


async def publish(env: Envelope, key: str) -> None:
    """Publish after the commit. A Kafka outage is logged and traced, not turned into a 500."""
    try:
        await (await _get_producer()).publish(env, key=key)
    except Exception as e:  # noqa: BLE001
        log.error("could not publish %s: %s", env.event_type, e)
        await trace_step(f"publish {env.event_type}", "ERROR", error=str(e))


async def publish_property_event(topic: str, p: dict[str, Any], actor_id: str, changed: list[str]) -> None:
    payload = {"property_id": p["property_id"], "host_id": p["host_id"]}
    if topic != Topics.PROPERTY_DELETED:
        payload.update(changed_fields=changed, nightly_price=p["nightly_price"], status=p["status"],
                       version=p["version"])
    await publish(make_event(topic, "property", p["property_id"], payload, actor_id,
                             idempotency_key=f"{topic}:{p['property_id']}:v{p['version']}"),
                  key=p["property_id"])


async def publish_saved(property_id: str, guest_id: str, saved: bool) -> None:
    await publish(make_event(Topics.PROPERTY_SAVED, "property", property_id,
                             {"property_id": property_id, "guest_id": guest_id, "saved": saved},
                             f"guest:{guest_id}"), key=property_id)


async def publish_availability(block: dict[str, Any], actor_id: str) -> None:
    payload = {"property_id": block["property_id"], "availability_id": block["availability_id"],
               "start_date": block["start_date"].isoformat(), "end_date": block["end_date"].isoformat(),
               "status": block["status"], "version": block["version"]}
    await publish(make_event(Topics.AVAILABILITY_UPDATED, "availability", block["availability_id"], payload,
                             actor_id, idempotency_key=f"availability.updated:{block['availability_id']}"
                                                       f":v{block['version']}"), key=block["property_id"])


async def close_producer() -> None:
    global _producer
    if _producer is not None:
        await _producer.stop()
        _producer = None


# ----------------------------------------------------------------------------- consumer handlers
def _pid(env: Envelope) -> str:
    pid = env.payload.get("property_id")
    if not pid:
        raise NonRetryableError("event has no property_id")
    return str(pid)


async def handle_search_sync(env: Envelope) -> str:
    result = await dal.sync_search_doc(_pid(env))  # exceptions (Mongo down) propagate -> retried with backoff
    await MongoIdempotency(get_mongo_db()).mark(SYNC_GROUP, env.idempotency_key, env.event_id, result)
    return result


async def handle_cache_invalidation(env: Envelope) -> str:
    await cache.invalidate(_pid(env), strict=True)
    await MongoIdempotency(get_mongo_db()).mark(INVALIDATOR_GROUP, env.idempotency_key, env.event_id, "OK")
    return "INVALIDATED"


async def handle_rating(env: Envelope) -> str:
    pid = _pid(env)
    if await dal.recompute_rating(pid) is None:
        raise NonRetryableError(f"review for unknown property {pid}")
    await dal.sync_search_doc(pid)
    await cache.invalidate(pid, strict=True)
    await MongoIdempotency(get_mongo_db()).mark(RATING_GROUP, env.idempotency_key, env.event_id, "OK")
    return "RECOMPUTED"


CONSUMERS: dict[str, tuple[list[str], Any]] = {
    SYNC_GROUP: ([Topics.PROPERTY_CREATED, Topics.PROPERTY_UPDATED, Topics.PROPERTY_DELETED], handle_search_sync),
    INVALIDATOR_GROUP: ([Topics.BOOKING_PENDING, Topics.BOOKING_APPROVED, Topics.BOOKING_DECLINED,
                         Topics.BOOKING_CANCELLED, Topics.BOOKING_EXPIRED, Topics.REVIEW_CREATED],
                        handle_cache_invalidation),
    RATING_GROUP: ([Topics.REVIEW_CREATED], handle_rating),
}


def make_runner(group: str):
    topics, handler = CONSUMERS[group]

    async def _run(stop: asyncio.Event) -> None:
        await run_consumer(topics, group, handler, idempotency=MongoIdempotency(get_mongo_db()),
                           stop_event=stop, on_started=restore_signals)

    return _run


# ----------------------------------------------------------------------------- process plumbing
_orig_signals: dict[int, Any] = {}


def remember_signals() -> None:
    """Call BEFORE starting consumers: run_consumer installs loop signal handlers that would hide uvicorn's."""
    for sig in (signal.SIGTERM, signal.SIGINT):
        _orig_signals.setdefault(sig, signal.getsignal(sig))


async def restore_signals() -> None:
    loop = asyncio.get_running_loop()
    for sig, handler in _orig_signals.items():
        try:
            loop.remove_signal_handler(sig)
            signal.signal(sig, handler)
        except (NotImplementedError, RuntimeError, ValueError):
            pass


async def supervise(name: str, factory: Any, stop: asyncio.Event) -> None:
    """Restart a consumer if it dies (for example Kafka unreachable for a minute)."""
    while not stop.is_set():
        try:
            await factory(stop)
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.error("consumer %s crashed: %s; restarting in 5s", name, e)
            await asyncio.sleep(5)


def consumers_enabled() -> bool:
    return os.environ.get("STAYSHARE_CONSUMERS", "on").lower() not in ("off", "false", "0")
