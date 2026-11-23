"""Kafka producer for review-service (`review.created`, `review.responded`). Uses stayshare_common.kafka only.

Publishing happens AFTER the review is stored. A failure RAISES (the API answers 503): the review is safe in Mongo,
and the client's retry with the same Idempotency-Key re-publishes it (service.create / service.respond).
`property-rating-updater` depends on review.created, so a lost event would leave the rating stale for good.
"""

from __future__ import annotations

import asyncio
from typing import Any

from stayshare_common.envelope import Envelope, make_event
from stayshare_common.kafka import EventProducer
from stayshare_common.topics import Topics

_producer: EventProducer | None = None
_lock = asyncio.Lock()


async def get_producer() -> EventProducer:
    global _producer
    async with _lock:
        if _producer is None:
            p = EventProducer()
            await p.start(retries=5, delay_s=1.0)
            _producer = p
        return _producer


async def publish(env: Envelope, key: str) -> None:
    await (await get_producer()).publish(env, key=key)


async def close_producer() -> None:
    global _producer
    if _producer is not None:
        await _producer.stop()
        _producer = None


def review_created_event(r: dict[str, Any], actor_id: str) -> Envelope:
    """Built from the stored review only: a re-publish has the same idempotency key and payload."""
    payload = {
        "review_id": r["review_id"],
        "reservation_id": r["reservation_id"],
        "property_id": r["property_id"],
        "guest_id": r["guest_id"],
        "host_id": r["host_id"],
        "rating": r["rating"],
    }
    return make_event(
        Topics.REVIEW_CREATED,
        "review",
        r["review_id"],
        payload,
        actor_id,
        trace_id=r["trace_id"],
        idempotency_key=f"review.created:{r['review_id']}",
    )


def review_responded_event(r: dict[str, Any], actor_id: str) -> Envelope:
    payload = {"review_id": r["review_id"], "property_id": r["property_id"], "host_id": r["host_id"]}
    return make_event(
        Topics.REVIEW_RESPONDED,
        "review",
        r["review_id"],
        payload,
        actor_id,
        trace_id=r["trace_id"],
        idempotency_key=f"review.responded:{r['review_id']}",
    )
