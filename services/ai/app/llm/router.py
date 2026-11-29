"""Model routing (presentation slide 6): send simple requests to the small model, hard ones to the frontier model.

Small = AI_SMALL_MODEL (default qwen3:4b), frontier = AI_FRONTIER_MODEL (default qwen3:8b). The cost model given in the
brief: one frontier call costs 10 units, one small call 1 unit.

Routing rule (deterministic, written down so it can be defended):
  parse        SIMPLE if the deterministic regex already finds the city, a budget and either guests or nights, the
               text is under 160 characters and has no hedging words ("or", "maybe", "flexible", "near", "between",
               "except", "not") -> small; otherwise frontier
  explanation  SIMPLE if the debate reached CONSENSUS with no dissent -> small; a deadlock resolved by the rule, a
               PARTIAL result or any dissent needs more careful wording -> frontier
"""

from __future__ import annotations

import os
import re
from typing import Any

COST = {"small": 1, "frontier": 10}
HEDGES = re.compile(r"\b(or|maybe|flexible|near|between|except|not|unless|either|prefer)\b")


def models() -> dict[str, str]:
    return {"small": os.environ.get("AI_SMALL_MODEL", "qwen3:4b"),
            "frontier": os.environ.get("AI_FRONTIER_MODEL", "qwen3:8b")}


def route_parse(text: str, regex_req: dict[str, Any]) -> tuple[str, str]:
    """(tier, reason) for parsing this request."""
    found = regex_req.get("city") and regex_req.get("max_nightly_price") and (
        regex_req.get("guests") or regex_req.get("nights"))
    if found and len(text) < 160 and not HEDGES.search(text.lower()):
        return "small", "city, budget and party size are explicit; no hedging"
    missing = [k for k in ("city", "max_nightly_price") if not regex_req.get(k)]
    return "frontier", ("missing " + ", ".join(missing)) if missing else "long or hedged request"


def route_explanation(verdict: dict[str, Any]) -> tuple[str, str]:
    if verdict.get("outcome") == "CONSENSUS" and not verdict.get("dissent"):
        return "small", "consensus without dissent"
    return "frontier", f"{verdict.get('outcome', '?').lower()} with {len(verdict.get('dissent') or [])} dissent(s)"
