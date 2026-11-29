"""Pydantic request/response models for ai-service (main.md 8.4)."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AGENT_NAMES = Literal["parser", "matcher", "risk", "fairness", "explainer", "chair"]


class Debug(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delay_agent: AGENT_NAMES | None = None
    delay_ms: int | None = Field(default=None, ge=0, le=600_000)
    invalid_agent: Literal["matcher", "risk", "fairness"] | None = None
    reflection_off: bool = False
    no_llm: bool = False


class Perf(BaseModel):
    """Operating mode for the presentation comparison (slides 5-6). Absent = normal service behaviour."""
    model_config = ConfigDict(extra="forbid")
    semantic_cache: bool = False
    routing: bool = False
    tag: str | None = Field(default=None, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")


class AiRequest(BaseModel):
    request_text: str = Field(min_length=3, max_length=2000)
    check_in: date | None = None
    check_out: date | None = None
    debug: Debug | None = None
    perf: Perf | None = None

    @model_validator(mode="after")
    def _dates(self) -> AiRequest:
        if self.check_in and self.check_out and self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        if self.check_out and not self.check_in:
            raise ValueError("check_out needs check_in")
        return self


class Accepted(BaseModel):
    task_id: str
    trace_id: str
    status: str


class Approve(BaseModel):
    edited_property_id: str | None = None
    reason: str | None = Field(default=None, max_length=500)


class Reject(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class Decision(BaseModel):
    decision: Literal["APPROVED", "EDITED", "REJECTED"]


class Promote(BaseModel):
    approved_by: str = Field(min_length=2, max_length=100)
    reason: str | None = Field(default=None, max_length=500)


class TaskView(BaseModel):
    model_config = ConfigDict(extra="allow")
    task_id: str
    trace_id: str
    status: str
    request_text: str
    plan: dict[str, Any] | None = None
    agents_published: list[str] = []
    round: str | None = None
    missing_agents: list[str] = []
