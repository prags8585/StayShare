import json
from pathlib import Path

import pytest

from stayshare_common.envelope import Envelope, make_event
from stayshare_common.idempotency import MemoryIdempotency
from stayshare_common.kafka import ConsumerCore, NonRetryableError, TransientError

SAMPLES = Path(__file__).resolve().parents[2] / "scripts" / "samples"
TOPIC = "booking.requested"


def raw_event(idem="k-1"):
    s = json.loads((SAMPLES / f"{TOPIC}.json").read_text())
    env = make_event(TOPIC, s["entity_type"], s["entity_id"], s["payload"], s["actor_id"], idempotency_key=idem)
    return env, env.to_bytes()


class Harness:
    def __init__(self, handler, idem=True, max_retries=3):
        self.dlq: list[Envelope] = []
        self.stored: list[dict] = []
        self.sleeps: list[float] = []

        async def publish(env):
            self.dlq.append(env)

        async def store(doc):
            self.stored.append(doc)

        async def sleep(s):
            self.sleeps.append(s)

        self.idem = MemoryIdempotency() if idem else None
        self.core = ConsumerCore("test-group", handler, publish, idempotency=self.idem, max_retries=max_retries,
                                 dlq_store=store, service="test", sleep=sleep)

    async def run(self, raw, topic=TOPIC, offset=0):
        return await self.core.process(topic, 0, offset, b"k", raw)


async def test_valid_event_is_handled_once(trace_sink):
    calls = []

    async def handler(env):
        calls.append(env.event_id)
        return "PENDING"

    h = Harness(handler)
    env, raw = raw_event()
    out = await h.run(raw)
    assert out.status == "HANDLED" and calls == [env.event_id]
    assert h.idem.rows[("test-group", "k-1")] == "PENDING"
    assert any(s["status"] == "OK" and s["trace_id"] == env.trace_id for s in trace_sink)


async def test_duplicate_idempotency_key_skips_handler():
    calls = []

    async def handler(env):
        calls.append(1)

    h = Harness(handler)
    _, raw1 = raw_event("same-key")
    _, raw2 = raw_event("same-key")  # different event_id, same idempotency_key (a retry/redelivery)
    assert (await h.run(raw1)).status == "HANDLED"
    assert (await h.run(raw2, offset=1)).status == "DUPLICATE_SKIPPED"
    assert calls == [1]


@pytest.mark.parametrize("raw", [b"{not json", b"{}", json.dumps({"event_type": TOPIC}).encode()])
async def test_malformed_goes_to_dlq(raw):
    async def handler(env):
        raise AssertionError("handler must not run")

    h = Harness(handler)
    out = await h.run(raw)
    assert out.status == "DLQ" and out.reason == "INVALID_ENVELOPE"
    assert len(h.dlq) == 1 and h.dlq[0].event_type == "dlq.events"
    assert h.dlq[0].payload["original_topic"] == TOPIC
    assert h.stored[0]["reason"] == "INVALID_ENVELOPE"


async def test_event_on_wrong_topic_goes_to_dlq_with_original_trace():
    async def handler(env):
        raise AssertionError

    h = Harness(handler)
    env, raw = raw_event()
    out = await h.run(raw, topic="booking.pending")
    assert out.status == "DLQ"
    assert h.dlq[0].trace_id == env.trace_id
    assert h.dlq[0].payload["original_trace_id"] == env.trace_id


async def test_transient_error_retries_then_succeeds():
    attempts = []

    async def handler(env):
        attempts.append(1)
        if len(attempts) < 3:
            raise TransientError("db busy")
        return "OK"

    h = Harness(handler)
    out = await h.run(raw_event()[1])
    assert out.status == "HANDLED" and out.attempts == 3
    assert h.sleeps == [0.5, 1.0]
    assert h.dlq == []


async def test_transient_error_exhausts_retries_then_dlq():
    attempts = []

    async def handler(env):
        attempts.append(1)
        raise TransientError("db down")

    h = Harness(handler, max_retries=3)
    out = await h.run(raw_event()[1])
    assert out.status == "DLQ" and out.reason == "MAX_RETRIES"
    assert len(attempts) == 4  # first try + 3 retries
    assert h.sleeps == [0.5, 1.0, 2.0]
    assert not h.idem.rows  # not marked as processed


async def test_non_retryable_goes_straight_to_dlq():
    attempts = []

    async def handler(env):
        attempts.append(1)
        raise NonRetryableError("property does not exist")

    h = Harness(handler)
    out = await h.run(raw_event()[1])
    assert out.status == "DLQ" and out.reason == "NON_RETRYABLE"
    assert attempts == [1]


async def test_dlq_event_itself_is_valid():
    async def handler(env):
        raise NonRetryableError("x")

    h = Harness(handler)
    await h.run(raw_event()[1])
    dlq = h.dlq[0]
    assert Envelope.from_bytes(dlq.to_bytes(), expected_topic="dlq.events") == dlq
