"""Reflection: one structured quality check and at most one revision (PDF 7.5.3, main.md Phase 5 "Reflection").

Not an open-ended chain of private reasoning. After an analysis agent builds its ranking it checks:
  constraints  every ranked property satisfies dates, capacity, location (hard) and budget/amenities (soft)
  evidence     every item cites at least one stored source (properties / reviews / reservations / hosts)
  risk         the top pick has no review complaints the agent did not mention
  action       the output proposes no external action (agents only publish an opinion)
If a check fails the agent revises once (drop or demote the offending items) and records KEPT or REVISED.
AI_REFLECTION=off skips it, so the benchmark can measure whether reflection helps.
"""

from __future__ import annotations

from typing import Any

from app.scoring.core import Prop, hard_filter_failures, soft_constraint_misses

COMPLAINT_WORDS = ("dirty", "not cleaned", "stains", "broken", "did not respond", "cancelled", "trash", "missing")


def _checks(ranking: list[dict[str, Any]], by_id: dict[str, Prop], req: dict[str, Any],
            agent: str) -> dict[str, Any]:
    hard = {i["property_id"]: hard_filter_failures(by_id[i["property_id"]], req)
            for i in ranking if i["property_id"] in by_id}
    soft = {i["property_id"]: soft_constraint_misses(by_id[i["property_id"]], req)
            for i in ranking[:3] if i["property_id"] in by_id}
    no_evidence = [i["property_id"] for i in ranking if not i.get("evidence")]
    risk_note = None
    if ranking and ranking[0]["property_id"] in by_id:
        top = by_id[ranking[0]["property_id"]]
        hits = [r.text for r in top.reviews if any(w in r.text.lower() for w in COMPLAINT_WORDS)]
        mentioned = any("complaint" in x or "risk" in x for x in ranking[0].get("reasons", []))
        if hits and not mentioned:
            risk_note = f"top pick has {len(hits)} complaining review(s) not mentioned in its reasons"
    return {
        "constraints": "fail" if any(hard.values()) else ("warn" if any(soft.values()) else "pass"),
        "constraint_details": {k: v for k, v in {**soft, **hard}.items() if v},
        "evidence": "fail" if no_evidence else "pass",
        "risk": "warn" if risk_note else "pass",
        "risk_details": risk_note,
        "conflict": "n/a in round 0 (agents do not see each other's answers)",
        "action": f"pass: {agent} only publishes an opinion; booking/messaging need human approval",
    }


def reflect(ranking: list[dict[str, Any]], pool: list[Prop], req: dict[str, Any], agent: str,
            enabled: bool = True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Returns (possibly revised ranking, reflection record for the round-0 payload)."""
    if not enabled:
        return ranking, {"checks": {"enabled": False}, "outcome": "KEPT", "cycles": 0}
    by_id = {p.property_id: p for p in pool}
    first = _checks(ranking, by_id, req, agent)
    revise = first["constraints"] == "fail" or first["evidence"] == "fail" or (
        agent == "matcher" and first["constraints"] == "warn" and len(ranking) > 3)
    if not revise:
        return ranking, {"checks": first, "outcome": "KEPT", "cycles": 1,
                         "note": "result kept: " + ("warnings recorded" if "warn" in str(first) else "all pass")}

    # the one allowed revision: drop hard-constraint violations and items without evidence; for the matcher, push
    # top-3 items that miss the guest's budget/amenities below the ones that meet them
    kept = [i for i in ranking if i.get("evidence") and not hard_filter_failures(by_id[i["property_id"]], req)]
    if agent == "matcher":
        ok = [i for i in kept if not soft_constraint_misses(by_id[i["property_id"]], req)]
        kept = ok + [i for i in kept if i not in ok]
    second = _checks(kept, by_id, req, agent)
    changed = [i["property_id"] for i in kept[:3]] != [i["property_id"] for i in ranking[:3]] or len(kept) != len(
        ranking)
    return kept, {"checks": first, "after_revision": second, "outcome": "REVISED" if changed else "KEPT",
                  "cycles": 2, "note": "revised once: constraint/evidence check failed" if changed
                  else "check failed but the revision did not change the ranking"}
