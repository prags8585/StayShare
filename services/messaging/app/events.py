"""Kafka producer for messaging-service (publishes `message.sent`). Uses stayshare_common.kafka only.

Publishing happens AFTER the message is stored. A failure RAISES (the API answers 503): the message is safe in
Mongo, and the client's retry with the same Idempotency-Key re-publishes the stored message (see service.send).
"""

from __future__ import annotations

import asyncio
from typing import Any

from stayshare_common.envelope import Envelope, make_event
from stayshare_common.kafka import EventProducer
from stayshare_common.timeutil import iso_z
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


def message_sent_event(msg: dict[str, Any], actor_id: str) -> Envelope:
    """Built only from the stored message, so a re-publish carries the same idempotency key and payload."""
    payload = {
        "message_id": msg["message_id"],
        "thread_id": msg["thread_id"],
        "sender_id": msg["sender_id"],
        "receiver_id": msg["receiver_id"],
        "preview": msg["message_text"][:100],
        "sent_at": iso_z(msg["timestamp"]),
    }
    return make_event(
        Topics.MESSAGE_SENT,
        "message",
        msg["message_id"],
        payload,
        actor_id,
        trace_id=msg["trace_id"],
        idempotency_key=f"message.sent:{msg['message_id']}",
    )
