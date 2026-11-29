"""Pydantic request/response models for analytics-service."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class IngestEntity(BaseModel):
    entity_type: str = Field(min_length=1, max_length=32)
    entity_id: str = Field(min_length=1, max_length=128)


class Ingest(BaseModel):
    """POST /events/ingest: `property.viewed` or `ui.metrics` from the browser (main.md 8.4)."""

    event_type: str
    entity: IngestEntity | None = None
    payload: dict[str, Any]
