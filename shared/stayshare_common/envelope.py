"""The shared Kafka event envelope (main.md Section 6.1).

Every Kafka message is an Envelope. Validate before publish and after consume; anything that
fails goes to dlq.events, never to a handler.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_serializer, field_validator, model_validator

from .ids import new_id
from .topics import Topics, missing_payload_fields

EntityType = Literal["guest", "host", "property", "availability", "reservation", "thread", "message", "review",
                     "ai_task", "dlq", "metric"]


class EnvelopeError(ValueError):
    """Raised when bytes or data do not form a valid envelope."""


def _canonical_uuid(value: str, field: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as e:
        raise ValueError(f"{field} must be a UUID") from e


class Entity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: EntityType
    entity_id: str = Field(min_length=1, max_length=128)


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    event_type: str
    schema_version: int = Field(default=1, ge=1)
    trace_id: str
    timestamp: datetime
    actor_id: str = Field(pattern=r"^((guest|host|service):[A-Za-z0-9_.\-]+|system)$", max_length=64)
    entity: Entity
    payload: dict[str, Any]
    idempotency_key: str = Field(min_length=1, max_length=128)

    @field_validator("event_id", "trace_id")
    @classmethod
    def _uuid(cls, v: str, info) -> str:
        return _canonical_uuid(v, info.field_name)

    @field_validator("event_type")
    @classmethod
    def _known_topic(cls, v: str) -> str:
        if v not in Topics.ALL:
            raise ValueError(f"unknown event_type {v!r}")
        return v

    @field_validator("timestamp")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamp must include a timezone (UTC)")
        v = v.astimezone(UTC)
        return v.replace(microsecond=v.microsecond // 1000 * 1000)  # wire format keeps milliseconds

    @model_validator(mode="after")
    def _payload_contract(self) -> Envelope:
        missing = missing_payload_fields(self.event_type, self.payload)
        if missing:
            raise ValueError(f"payload for {self.event_type} is missing {missing}")
        return self

    @field_serializer("timestamp")
    def _ser_ts(self, v: datetime) -> str:
        return v.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"

    def to_bytes(self) -> bytes:
        return json.dumps(self.model_dump(mode="json"), separators=(",", ":"), default=str).encode()

    @classmethod
    def from_bytes(cls, raw: bytes | str, expected_topic: str | None = None) -> Envelope:
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as e:
            raise EnvelopeError(f"not valid JSON: {e}") from e
        if not isinstance(data, dict):
            raise EnvelopeError("envelope must be a JSON object")
        try:
            env = cls.model_validate(data)
        except ValidationError as e:
            raise EnvelopeError(_short_errors(e)) from e
        if expected_topic is not None and env.event_type != expected_topic:
            raise EnvelopeError(f"event_type {env.event_type!r} does not match topic {expected_topic!r}")
        return env


def _short_errors(e: ValidationError) -> str:
    parts = []
    for err in e.errors()[:5]:
        loc = ".".join(str(x) for x in err["loc"]) or "envelope"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def make_event(event_type: str, entity_type: str, entity_id: str, payload: dict[str, Any], actor_id: str,
               trace_id: str | None = None, idempotency_key: str | None = None,
               schema_version: int = 1) -> Envelope:
    """Build and validate an envelope. trace_id defaults to the current request's trace."""
    if trace_id is None:
        from .tracing import current_trace_id  # local import avoids a cycle
        trace_id = current_trace_id() or new_id()
    if idempotency_key is None:
        idempotency_key = f"{event_type}:{entity_id}:{new_id()[:8]}"
    try:
        return Envelope(
            event_id=new_id(), event_type=event_type, schema_version=schema_version, trace_id=trace_id,
            timestamp=datetime.now(UTC), actor_id=actor_id,
            entity=Entity(entity_type=entity_type, entity_id=str(entity_id)),
            payload=payload, idempotency_key=idempotency_key,
        )
    except ValidationError as e:
        raise EnvelopeError(_short_errors(e)) from e
