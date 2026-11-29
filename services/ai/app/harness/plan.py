"""The Booking Assistant's plan (PDF 7.5.2 "Planning Pattern", main.md Phase 5 "Plan").

A short, human-readable plan with a plan_id linked to the trace_id. Every step has input, expected output,
responsible agent, depends_on and status. The harness refuses to start a step whose dependencies are not DONE, and a
failed step is retried, skipped with a note, or stops the task: it never continues silently. Every change after
creation is appended to `revisions[]` so the final trace shows the original plan and what changed.
"""

from __future__ import annotations

from typing import Any

STEPS: list[dict[str, Any]] = [
    {"step_no": 1, "name": "Parse the guest request", "agent": "parser", "depends_on": [],
     "input": "request_text, dates", "expected_output": "requirements{} (ai.parsed)"},
    {"step_no": 2, "name": "Retrieve available properties", "agent": "chair", "depends_on": [1],
     "input": "requirements, pool seed-v1", "expected_output": "candidates passing the hard filters"},
    {"step_no": 3, "name": "Independent rankings (round 0)", "agent": "matcher, risk, fairness", "depends_on": [2],
     "input": "ai.parsed", "expected_output": "3 x top-10 with reasons, evidence, confidence"},
    {"step_no": 4, "name": "Find disagreements", "agent": "chair", "depends_on": [3],
     "input": "round-0 opinions", "expected_output": "disagreement score, top-1 per agent"},
    {"step_no": 5, "name": "Challenges, answers and votes (rounds 1-2)", "agent": "chair + analysis agents",
     "depends_on": [4], "input": "disagreements", "expected_output": "answers with evidence + one vote per agent"},
    {"step_no": 6, "name": "Re-verify availability of the finalist", "agent": "chair", "depends_on": [5],
     "input": "winning property + dates", "expected_output": "still free, or next candidate"},
    {"step_no": 7, "name": "Explain the recommendation", "agent": "explainer", "depends_on": [6],
     "input": "verdict", "expected_output": "plain-language explanation (debate.explanation)"},
    {"step_no": 8, "name": "Human approval", "agent": "guest", "depends_on": [7],
     "input": "recommendation", "expected_output": "APPROVED | EDITED | REJECTED"},
]
FINAL_STEP_STATES = {"DONE", "SKIPPED"}


class PlanViolation(Exception):
    """A step was started before the steps it depends on finished."""


def new_plan(plan_id: str, trace_id: str, task_id: str, now) -> dict[str, Any]:
    steps = [{**s, "status": "PENDING", "started_at": None, "finished_at": None, "note": None} for s in STEPS]
    return {"plan_id": plan_id, "trace_id": trace_id, "task_id": task_id, "steps": steps, "revisions": [],
            "created_at": now}


def can_start(plan: dict[str, Any], step_no: int) -> bool:
    by_no = {s["step_no"]: s for s in plan["steps"]}
    return all(by_no[d]["status"] in FINAL_STEP_STATES for d in by_no[step_no]["depends_on"])


def ensure_can_start(plan: dict[str, Any], step_no: int) -> None:
    if not can_start(plan, step_no):
        by_no = {s["step_no"]: s for s in plan["steps"]}
        blocked = [d for d in by_no[step_no]["depends_on"] if by_no[d]["status"] not in FINAL_STEP_STATES]
        raise PlanViolation(f"step {step_no} depends on unfinished step(s) {blocked}")


async def set_step(plans_coll, plan_id: str, step_no: int, status: str, now, note: str | None = None,
                   revision: str | None = None) -> dict[str, Any] | None:
    """Mark a step RUNNING / DONE / FAILED / SKIPPED. RUNNING and DONE check the dependencies first."""
    plan = await plans_coll.find_one({"plan_id": plan_id})
    if plan is None:
        return None
    if status in ("RUNNING", "DONE"):
        ensure_can_start(plan, step_no)
    idx = step_no - 1
    sets: dict[str, Any] = {f"steps.{idx}.status": status}
    if status == "RUNNING":
        sets[f"steps.{idx}.started_at"] = now
    else:
        sets[f"steps.{idx}.finished_at"] = now
        if plan["steps"][idx]["started_at"] is None:
            sets[f"steps.{idx}.started_at"] = now
    if note:
        sets[f"steps.{idx}.note"] = note
    update: dict[str, Any] = {"$set": sets}
    if revision:
        update["$push"] = {"revisions": {"at": now, "change": f"step {step_no} -> {status}", "reason": revision}}
    return await plans_coll.find_one_and_update({"plan_id": plan_id}, update, return_document=True)
