"""Kafka producers and consumer handlers for user-service. Uses stayshare_common.kafka only.

Producer: `publish_user_event` (user.created / user.updated), started lazily on first use so the API still
boots when Kafka is slow. A publish failure after the DB commit is logged, never turned into a 500: the write
already happened (analytics only loses one event).

Consumer: group `user-counters` keeps guests.booking_count in step with bookings. It runs inside the API process
(see main.py lifespan) because compose has no separate worker for user-service.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from typing import Any

from app import dal
from stayshare_common.envelope import Envelope, make_event
from stayshare_common.kafka import EventProducer, NonRetryableError, run_consumer
from stayshare_common.topics import Topics
from stayshare_common.tracing import trace_step

log = logging.getLogger("user-service.events")

COUNTER_GROUP = "user-counters"
# booking.pending adds a booking; a booking that is declined, cancelled or whose hold expired gives it back.
COUNTER_DELTAS = {Topics.BOOKING_PENDING: +1, Topics.BOOKING_DECLINED: -1, Topics.BOOKING_CANCELLED: -1,
                  Topics.BOOKING_EXPIRED: -1}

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
    """Publish after commit. Never raises (see module docstring)."""
    try:
        await (await _get_producer()).publish(env, key=key)
    except Exception as e:  # noqa: BLE001
        log.error("could not publish %s: %s", env.event_type, e)
        await trace_step(f"publish {env.event_type}", "ERROR", error=str(e))


async def publish_user_event(topic: str, role: str, user_id: str, changed_fields: list[str], actor_id: str) -> None:
    env = make_event(topic, role, user_id,
                     {"user_id": user_id, "role": role, "changed_fields": changed_fields}, actor_id)
    await publish(env, key=user_id)


async def close_producer() -> None:
    global _producer
    if _producer is not None:
        await _producer.stop()
        _producer = None


# ----------------------------------------------------------------------------- consumer: user-counters
async def handle_booking_event(env: Envelope) -> str:
    delta = COUNTER_DELTAS.get(env.event_type)
    if delta is None:
        return "IGNORED"  # booking.approved etc.: the booking was already counted at booking.pending
    guest_id = env.payload.get("guest_id")
    if not guest_id:
        raise NonRetryableError("event has no guest_id")
    applied = await dal.apply_booking_counter(COUNTER_GROUP, env.idempotency_key, env.event_id, str(guest_id), delta)
    return "APPLIED" if applied else "DUPLICATE"


async def run_user_counters(stop: asyncio.Event) -> None:
    from stayshare_common.db import get_mysql_sessionmaker
    from stayshare_common.idempotency import MySQLIdempotency

    await run_consumer(
        [Topics.BOOKING_PENDING, Topics.BOOKING_DECLINED, Topics.BOOKING_CANCELLED, Topics.BOOKING_EXPIRED],
        COUNTER_GROUP, handle_booking_event, idempotency=MySQLIdempotency(get_mysql_sessionmaker()),
        stop_event=stop, on_started=restore_signals)


_orig_signals: dict[int, Any] = {}


def remember_signals() -> None:
    """Call BEFORE starting a consumer: run_consumer installs loop signal handlers that would hide uvicorn's."""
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
