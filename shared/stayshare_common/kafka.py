"""Kafka producer/consumer wrappers (main.md Section 6.2). Do not write your own.

Consumer guarantees (at-least-once):
  1. invalid envelope / wrong topic / missing payload fields  -> dlq.events (INVALID_ENVELOPE), offset committed
  2. idempotency_key already processed by this group          -> handler skipped (DUPLICATE_SKIPPED)
  3. handler raises NonRetryableError                          -> dlq.events (NON_RETRYABLE)
  4. handler raises anything else                              -> retried max_retries times with backoff,
                                                                  then dlq.events (MAX_RETRIES)
  5. offset committed only after 1-4 finished; if the DLQ publish itself fails the process crashes and
     the message is redelivered after restart.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import signal
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaConnectionError

from .config import get_settings
from .envelope import Envelope, EnvelopeError, make_event
from .idempotency import ConsumerIdempotency
from .ids import new_id
from .timeutil import utcnow
from .topics import Topics, default_key
from .tracing import normalize_trace_id, reset_trace_id, set_trace_id, trace_step

log = logging.getLogger("stayshare.kafka")

Handler = Callable[[Envelope], Awaitable[str | None]]
DlqPublisher = Callable[[Envelope], Awaitable[Any]]
DlqStore = Callable[[dict[str, Any]], Awaitable[None]]

_record_var: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("kafka_record", default=None)


def current_record() -> dict[str, Any] | None:
    """Inside a handler: {"topic", "partition", "offset"} of the message being handled."""
    return _record_var.get()


class TransientError(Exception):
    """Temporary failure (DB/network). The consumer retries with backoff."""


class NonRetryableError(Exception):
    """Permanent failure for this message (bad business data). Goes straight to the DLQ."""


@dataclass
class Outcome:
    status: str  # HANDLED | DUPLICATE_SKIPPED | DLQ
    reason: str | None = None
    attempts: int = 0


class EventProducer:
    def __init__(self, bootstrap: str | None = None, client_id: str | None = None):
        s = get_settings()
        self._bootstrap = bootstrap or s.kafka_bootstrap
        self._client_id = client_id or s.service_name
        self._p: AIOKafkaProducer | None = None

    async def start(self, retries: int = 20, delay_s: float = 3.0) -> None:
        for attempt in range(1, retries + 1):
            self._p = AIOKafkaProducer(bootstrap_servers=self._bootstrap, client_id=self._client_id,
                                       acks="all", enable_idempotence=True, linger_ms=5)
            try:
                await self._p.start()
                return
            except KafkaConnectionError:
                await self._p.stop()
                if attempt == retries:
                    raise
                log.warning("kafka not reachable (attempt %s/%s), retrying", attempt, retries)
                await asyncio.sleep(delay_s)

    async def stop(self) -> None:
        if self._p is not None:
            await self._p.stop()
            self._p = None

    async def __aenter__(self) -> EventProducer:
        await self.start()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.stop()

    async def publish(self, env: Envelope, key: str | None = None):
        """Validate and publish to the topic named by env.event_type. Returns RecordMetadata."""
        env = Envelope.model_validate(env.model_dump())  # re-validate in case the object was mutated
        if self._p is None:
            raise RuntimeError("EventProducer.start() was not called")
        key = key or default_key(env.event_type, env.payload, env.trace_id)
        t0 = time.perf_counter()
        md = await self._p.send_and_wait(env.event_type, env.to_bytes(), key=key.encode())
        await trace_step(f"publish {env.event_type}", "PUBLISHED", trace_id=env.trace_id,
                         latency_ms=(time.perf_counter() - t0) * 1000,
                         details={"partition": md.partition, "offset": md.offset, "event_id": env.event_id})
        return md

    async def publish_raw(self, topic: str, value: bytes, key: str | None = None):
        """Unvalidated publish. Only for tests and the `make bad-event` demo."""
        if self._p is None:
            raise RuntimeError("EventProducer.start() was not called")
        return await self._p.send_and_wait(topic, value, key=key.encode() if key else None)


def _sniff_trace_id(raw: bytes | None) -> str | None:
    try:
        return normalize_trace_id(json.loads(raw).get("trace_id"))
    except Exception:  # noqa: BLE001
        return None


def build_dlq_envelope(original_topic: str, partition: int, offset: int, consumer_group: str, reason: str,
                       error: str, raw: bytes | None, original_trace_id: str | None, service: str) -> Envelope:
    raw_text = raw.decode("utf-8", errors="replace") if raw else ""
    return make_event(
        Topics.DLQ_EVENTS, "dlq", f"{original_topic}:{partition}:{offset}",
        {"original_topic": original_topic, "consumer_group": consumer_group, "reason": reason,
         "error": error[:2000], "raw": raw_text[:10000], "original_trace_id": original_trace_id,
         "partition": partition, "offset": offset},
        actor_id=f"service:{service}", trace_id=original_trace_id or new_id(),
        idempotency_key=f"dlq:{consumer_group}:{original_topic}:{partition}:{offset}",
    )


class ConsumerCore:
    """Per-message logic, separated from Kafka I/O so it is unit-testable."""

    def __init__(self, group_id: str, handler: Handler, dlq_publisher: DlqPublisher,
                 idempotency: ConsumerIdempotency | None = None, max_retries: int = 3,
                 backoff: Sequence[float] = (0.5, 1.0, 2.0), dlq_store: DlqStore | None = None,
                 service: str | None = None, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep):
        self.group_id = group_id
        self.handler = handler
        self.dlq_publisher = dlq_publisher
        self.idempotency = idempotency
        self.max_retries = max_retries
        self.backoff = tuple(backoff) or (0.0,)
        self.dlq_store = dlq_store
        self.service = service or get_settings().service_name
        self.sleep = sleep

    async def _to_dlq(self, topic: str, partition: int, offset: int, reason: str, error: str, raw: bytes | None,
                      trace_id: str | None) -> Outcome:
        dlq = build_dlq_envelope(topic, partition, offset, self.group_id, reason, error, raw, trace_id, self.service)
        await self.dlq_publisher(dlq)
        if self.dlq_store is not None:
            try:
                await self.dlq_store({"original_topic": topic, "partition": partition, "offset": offset,
                                      "consumer_group": self.group_id, "reason": reason, "error": error[:2000],
                                      "raw": dlq.payload["raw"], "trace_id": trace_id, "timestamp": utcnow()})
            except Exception as e:  # noqa: BLE001 - the Kafka DLQ is the source of truth
                log.warning("could not store DLQ copy in Mongo: %s", e)
        await trace_step(f"dlq {topic}", "DLQ", trace_id=dlq.trace_id, error=f"{reason}: {error}"[:500],
                         details={"consumer_group": self.group_id, "partition": partition, "offset": offset})
        log.warning("sent %s:%s:%s to dlq.events (%s): %s", topic, partition, offset, reason, error[:200])
        return Outcome("DLQ", reason)

    async def process(self, topic: str, partition: int, offset: int, key: bytes | None, value: bytes | None) -> Outcome:
        try:
            env = Envelope.from_bytes(value or b"", expected_topic=topic)
        except EnvelopeError as e:
            return await self._to_dlq(topic, partition, offset, "INVALID_ENVELOPE", str(e), value,
                                      _sniff_trace_id(value))

        token = set_trace_id(env.trace_id)
        rec_token = _record_var.set({"topic": topic, "partition": partition, "offset": offset})
        try:
            if self.idempotency and await self.idempotency.seen(self.group_id, env.idempotency_key):
                await trace_step(f"consume {topic}", "DUPLICATE_SKIPPED",
                                 details={"consumer_group": self.group_id, "event_id": env.event_id})
                return Outcome("DUPLICATE_SKIPPED")

            attempt = 0
            while True:
                attempt += 1
                t0 = time.perf_counter()
                try:
                    result = await self.handler(env)
                except NonRetryableError as e:
                    out = await self._to_dlq(topic, partition, offset, "NON_RETRYABLE", str(e), value, env.trace_id)
                    out.attempts = attempt
                    return out
                except Exception as e:  # noqa: BLE001 - everything else is treated as transient
                    if attempt > self.max_retries:
                        out = await self._to_dlq(topic, partition, offset, "MAX_RETRIES",
                                                 f"{type(e).__name__}: {e}", value, env.trace_id)
                        out.attempts = attempt
                        return out
                    delay = self.backoff[min(attempt - 1, len(self.backoff) - 1)]
                    await trace_step(f"consume {topic}", "RETRY", error=f"{type(e).__name__}: {e}"[:500],
                                     details={"attempt": attempt, "next_delay_s": delay,
                                              "consumer_group": self.group_id})
                    await self.sleep(delay)
                    continue

                if self.idempotency:
                    await self.idempotency.mark(self.group_id, env.idempotency_key, env.event_id, result or "OK")
                await trace_step(f"consume {topic}", "OK", latency_ms=(time.perf_counter() - t0) * 1000,
                                 details={"consumer_group": self.group_id, "event_id": env.event_id,
                                          "result": result, "attempts": attempt})
                return Outcome("HANDLED", attempts=attempt)
        finally:
            _record_var.reset(rec_token)
            reset_trace_id(token)


async def _mongo_dlq_store(doc: dict[str, Any]) -> None:
    from .db import get_mongo_db

    await get_mongo_db().dlq_messages.insert_one(doc)


async def run_consumer(topics: Iterable[str], group_id: str, handler: Handler, *,
                       idempotency: ConsumerIdempotency | None = None, max_retries: int = 3,
                       backoff: Sequence[float] = (0.5, 1.0, 2.0), bootstrap: str | None = None,
                       stop_event: asyncio.Event | None = None, store_dlq_in_mongo: bool = True,
                       on_started: Callable[[], Awaitable[Any]] | None = None) -> None:
    """Run a consumer loop until stop_event is set (or SIGTERM/SIGINT)."""
    s = get_settings()
    topics = list(topics)
    stop_event = stop_event or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            pass

    producer = EventProducer(bootstrap)
    await producer.start()
    consumer: AIOKafkaConsumer | None = None
    for attempt in range(1, 21):
        consumer = AIOKafkaConsumer(*topics, bootstrap_servers=bootstrap or s.kafka_bootstrap, group_id=group_id,
                                    client_id=s.service_name, enable_auto_commit=False,
                                    auto_offset_reset="earliest")
        try:
            await consumer.start()
            break
        except KafkaConnectionError:
            await consumer.stop()
            if attempt == 20:
                raise
            await asyncio.sleep(3)
    assert consumer is not None

    core = ConsumerCore(group_id, handler, producer.publish, idempotency=idempotency, max_retries=max_retries,
                        backoff=backoff, dlq_store=_mongo_dlq_store if store_dlq_in_mongo else None,
                        service=s.service_name)
    log.info("consumer %s started on %d topics", group_id, len(topics))
    if on_started:
        await on_started()
    try:
        while not stop_event.is_set():
            batches = await consumer.getmany(timeout_ms=1000, max_records=50)
            for tp, messages in batches.items():
                for m in messages:
                    await core.process(m.topic, m.partition, m.offset, m.key, m.value)
                    await consumer.commit({tp: m.offset + 1})
    finally:
        await consumer.stop()
        await producer.stop()
        log.info("consumer %s stopped", group_id)
