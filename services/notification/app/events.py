"""Kafka consumer for notification-service (main.md 6.3 / 8.5). Uses stayshare_common.kafka only.

Every replica must see EVERY event (each one holds a different set of browsers), so the consumer group id is
`notification-service-<hostname>`: a new container is a new group. A new group starts from the beginning of the
topics, so events older than NOTIFY_MAX_EVENT_AGE_S are skipped instead of being pushed as if they were new.
The consumer runs inside the API process (see main.py), next to the WebSocket registry it feeds.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
from datetime import UTC, datetime
from typing import Any

from app.service import CONSUMED_TOPICS, BoundedSeen, Hub, hub
from stayshare_common.envelope import Envelope
from stayshare_common.kafka import run_consumer
from stayshare_common.tracing import trace_step

log = logging.getLogger("notification-service.events")


def group_id() -> str:
    return f"notification-service-{socket.gethostname()}"


def max_event_age_s() -> float:
    return float(os.environ.get("NOTIFY_MAX_EVENT_AGE_S", "120"))


async def handle_event(env: Envelope, target: Hub | None = None) -> str:
    """Push one event to the browsers that should see it. Never talks to a database."""
    target = target or hub
    target.stats.events_received += 1
    age = (datetime.now(UTC) - env.timestamp).total_seconds()
    if age > max_event_age_s():
        target.stats.events_stale += 1
        return "STALE"
    delivered = await target.dispatch(env)
    return f"PUSHED:{delivered}"


async def run_notifications(stop: asyncio.Event) -> None:
    await run_consumer(
        CONSUMED_TOPICS,
        group_id(),
        handle_event,
        idempotency=BoundedSeen(),
        stop_event=stop,
        on_started=restore_signals,
    )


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
    """Restart the consumer if it dies (for example Kafka unreachable for a minute). WebSockets stay up meanwhile."""
    while not stop.is_set():
        try:
            await factory(stop)
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.error("consumer %s crashed: %s; restarting in 5s", name, e)
            await trace_step(f"consumer {name}", "ERROR", error=str(e)[:300])
            await asyncio.sleep(5)


def consumers_enabled() -> bool:
    return os.environ.get("STAYSHARE_CONSUMERS", "on").lower() not in ("off", "false", "0")
