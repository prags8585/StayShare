import json
import uuid
from pathlib import Path

import pytest

from stayshare_common.envelope import Envelope, EnvelopeError, make_event
from stayshare_common.topics import Topics

SAMPLES = Path(__file__).resolve().parents[2] / "scripts" / "samples"


def sample_event(topic="booking.requested", **overrides):
    s = json.loads((SAMPLES / f"{topic}.json").read_text())
    return make_event(topic, s["entity_type"], s["entity_id"], s["payload"], s["actor_id"], **overrides)


def test_make_event_roundtrip():
    env = sample_event()
    back = Envelope.from_bytes(env.to_bytes(), expected_topic="booking.requested")
    assert back == env
    assert back.timestamp.tzinfo is not None
    raw = json.loads(env.to_bytes())
    assert raw["timestamp"].endswith("Z") and len(raw["timestamp"]) == 24
    assert set(raw) == {"event_id", "event_type", "schema_version", "trace_id", "timestamp", "actor_id",
                        "entity", "payload", "idempotency_key"}


@pytest.mark.parametrize("topic", sorted(Topics.ALL))
def test_every_topic_has_a_valid_sample(topic):
    env = sample_event(topic)
    assert env.event_type == topic


def test_trace_id_is_kept_and_normalized():
    hex32 = uuid.uuid4().hex
    env = sample_event(trace_id=hex32)
    assert env.trace_id == str(uuid.UUID(hex32))


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d.update(trace_id="not-a-uuid"), "trace_id"),
    (lambda d: d.update(event_type="booking.unknown"), "event_type"),
    (lambda d: d.update(actor_id="admin"), "actor_id"),
    (lambda d: d.update(timestamp="2026-10-21T18:00:00"), "timezone"),
    (lambda d: d.pop("idempotency_key"), "idempotency_key"),
    (lambda d: d.update(extra_field=1), "extra"),
    (lambda d: d["payload"].pop("check_in"), "check_in"),
    (lambda d: d["entity"].update(entity_type="planet"), "entity"),
])
def test_invalid_envelopes_are_rejected(mutate, needle):
    data = json.loads(sample_event().to_bytes())
    mutate(data)
    with pytest.raises(EnvelopeError) as exc:
        Envelope.from_bytes(json.dumps(data))
    assert needle in str(exc.value)


def test_wrong_topic_is_rejected():
    with pytest.raises(EnvelopeError, match="does not match topic"):
        Envelope.from_bytes(sample_event().to_bytes(), expected_topic="booking.pending")


@pytest.mark.parametrize("raw", [b"", b"not json", b"[1,2]", b"\xff\xfe"])
def test_garbage_is_rejected(raw):
    with pytest.raises(EnvelopeError):
        Envelope.from_bytes(raw)


def test_make_event_refuses_missing_payload_fields():
    with pytest.raises(EnvelopeError, match="missing"):
        make_event("booking.requested", "reservation", "r1", {"property_id": "p"}, "system")
