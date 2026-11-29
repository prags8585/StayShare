"""Output checks for every agent message (PDF 7.5.1 "Input and output checks").

The envelope layer (stayshare_common) already rejects malformed JSON and missing top-level fields. This layer checks
what only the harness knows: the property ids exist in the task's pool, scores are in range, every item carries
evidence, the message belongs to this task and agent. An invalid output is stored as REJECTED_OUTPUT, shown in the
UI, and treated like a missing agent; the debate continues with the others.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class Evidence(BaseModel):
    model_config = ConfigDict(extra="allow")
    source: str = Field(min_length=1)
    ref: str = Field(min_length=1)


class RankedItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    property_id: str = Field(min_length=36, max_length=36)
    score: float = Field(ge=0.0, le=1.0)
    reasons: list[str] = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)


class Reflection(BaseModel):
    model_config = ConfigDict(extra="allow")
    checks: dict[str, Any]
    outcome: Literal["KEPT", "REVISED"]


class Round0(BaseModel):
    model_config = ConfigDict(extra="allow")
    task_id: str
    agent: Literal["matcher", "risk", "fairness"]
    agent_version: str = Field(min_length=1)
    ranking: list[RankedItem] = Field(max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    reflection: Reflection

    @field_validator("ranking")
    @classmethod
    def _unique(cls, v: list[RankedItem]) -> list[RankedItem]:
        ids = [i.property_id for i in v]
        if len(ids) != len(set(ids)):
            raise ValueError("ranking repeats a property")
        return v


class Vote(BaseModel):
    choice: Literal["KEEP", "SWITCH", "ABSTAIN"]
    property_id: str | None = None
    reason: str = Field(min_length=3)


class Response(BaseModel):
    model_config = ConfigDict(extra="allow")
    challenge_id: str
    answer: str = Field(min_length=3)
    evidence: list[Evidence] = []


class Round2(BaseModel):
    model_config = ConfigDict(extra="allow")
    task_id: str
    agent: Literal["matcher", "risk", "fairness"]
    responses: list[Response]
    vote: Vote


def _errors(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:4])


def check_round0(payload: dict[str, Any], task_id: str, pool_ids: set[str] | None) -> str | None:
    """None if the opinion is acceptable, else a human-readable reason it was rejected."""
    try:
        op = Round0.model_validate(payload)
    except ValidationError as e:
        return _errors(e)
    if op.task_id != task_id:
        return f"opinion is for task {op.task_id}, not {task_id}"
    if pool_ids is not None:
        unknown = [i.property_id for i in op.ranking if i.property_id not in pool_ids]
        if unknown:
            return f"ranking names {len(unknown)} property id(s) not in the candidate pool: {unknown[:2]}"
    return None


def check_round2(payload: dict[str, Any], task_id: str, pool_ids: set[str] | None) -> str | None:
    try:
        r = Round2.model_validate(payload)
    except ValidationError as e:
        return _errors(e)
    if r.task_id != task_id:
        return f"vote is for task {r.task_id}, not {task_id}"
    if r.vote.choice == "SWITCH":
        if not r.vote.property_id:
            return "SWITCH vote without a property_id"
        if pool_ids is not None and r.vote.property_id not in pool_ids:
            return f"vote names unknown property {r.vote.property_id}"
    return None
