"""booking-worker (owner C): consumes booking.requested and decides PENDING or REJECTED (main.md Phase 3).

Run: python -m app.worker        (compose: service booking-worker, group `booking-worker`)

At-least-once, effectively-once
  * The Kafka offset is committed only after handle_requested returns (shared run_consumer).
  * We do NOT give run_consumer an idempotency store: its `seen()` check would skip a redelivered message BEFORE our
    handler runs, and if the worker died after the DB commit but before publishing `booking.pending`, that event
    would be lost forever. Instead the dedupe row (`processed_events`) is written in the same transaction as the
    reservation and the handler itself, on a redelivery, finds it and RE-PUBLISHES the stored outcome.

Failure injection for the demo (Mandatory feature #2):
  CRASH_AFTER_COMMIT=1  the first time a message is processed, kill the process right after the DB commit and
                        before publishing/committing the offset (`os._exit`, no cleanup, like a power cut).
  CRASH_BEFORE_COMMIT=1 kill the process after the INSERTs but before the COMMIT: MySQL rolls the transaction back,
                        so nothing is stored and the redelivered message is processed from scratch (it keeps
                        crashing for as long as the variable is set, so unset it and restart).
CRASH_AFTER_COMMIT only acts on the fresh-processing path, never on a redelivery, so the restarted worker recovers.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from app import dal, events
from stayshare_common.config import get_settings
from stayshare_common.envelope import Envelope
from stayshare_common.kafka import NonRetryableError, TransientError, run_consumer
from stayshare_common.log import setup_logging
from stayshare_common.topics import Topics
from stayshare_common.tracing import trace_step

log = logging.getLogger("booking-worker")

GROUP = "booking-worker"
EXPIRY_INTERVAL_S = 60


def _flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes")


async def handle_requested(env: Envelope) -> str:
    p = env.payload
    t0 = time.perf_counter()
    try:
        decision = await dal.process_requested(
            group=GROUP, key=env.idempotency_key, event_id=env.event_id, payload=p, actor_id=env.actor_id,
            trace_id=env.trace_id, hold_minutes=get_settings().booking_hold_minutes)
    except Exception as e:  # noqa: BLE001
        from sqlalchemy.exc import IntegrityError
        if isinstance(e, IntegrityError):  # for example a guest that does not exist: retrying cannot help
            raise NonRetryableError(f"cannot store reservation: {e.orig}") from e
        raise TransientError(str(e)) from e  # database hiccup: the shared consumer retries with backoff

    if not decision.duplicate and _flag("CRASH_AFTER_COMMIT"):
        log.error("CRASH_AFTER_COMMIT: reservation %s committed, dying before publish and offset commit",
                  p["reservation_id"])
        os._exit(137)

    out = events.outcome_event(decision.kind, p, decision, env.trace_id)
    await events.publish(out, key=p["property_id"])  # an exception here is retried: the next attempt re-publishes

    outcome = decision.kind if not decision.reason_code else f"{decision.kind}:{decision.reason_code}"
    await trace_step("booking decision", "DUPLICATE_SKIPPED" if decision.duplicate else "OK",
                     trace_id=env.trace_id, latency_ms=(time.perf_counter() - t0) * 1000,
                     details={"outcome": outcome, "reservation_id": p["reservation_id"],
                              "property_lock_wait_ms": round(decision.lock_wait_ms, 2),
                              "redelivered": decision.duplicate})
    log.info("reservation %s -> %s%s", p["reservation_id"], outcome, " (redelivery: outcome re-published)"
             if decision.duplicate else "")
    return outcome


# ----------------------------------------------------------------------------- expiry job
async def expire_once() -> int:
    """PENDING past hold_expires_at -> EXPIRED (+ booking.expired); CONFIRMED past check_out -> COMPLETED."""
    n = 0
    for rid in await dal.due_for_expiry():
        done = await dal.system_transition(rid, "expire")
        if done is None:
            continue  # another replica got there first
        after, frm, to = done
        await events.publish(events.transition_event(after, frm, to, "system", after["trace_id"], "hold expired"),
                             key=after["property_id"])
        await trace_step("reservation expired", "OK", trace_id=after["trace_id"],
                         details={"reservation_id": rid})
        n += 1
    for rid in await dal.due_for_completion():
        if await dal.system_transition(rid, "complete") is not None:
            n += 1  # no topic for COMPLETED in main.md 6.3: only the history table records it
    return n


async def expiry_loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            n = await expire_once()
            if n:
                log.info("expiry job changed %d reservation(s)", n)
        except Exception as e:  # noqa: BLE001 - the job must survive a database or Kafka hiccup
            log.warning("expiry job failed, will retry: %s", e)
        try:
            await asyncio.wait_for(stop.wait(), timeout=EXPIRY_INTERVAL_S)
        except TimeoutError:
            pass


async def main() -> None:
    setup_logging("booking-worker")
    stop = asyncio.Event()
    job = asyncio.create_task(expiry_loop(stop))
    try:
        await run_consumer([Topics.BOOKING_REQUESTED], GROUP, handle_requested, idempotency=None, stop_event=stop)
    finally:
        stop.set()
        await job
        await events.close_producer()


if __name__ == "__main__":
    asyncio.run(main())
