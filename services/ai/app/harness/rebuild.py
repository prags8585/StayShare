"""Rebuild a verdict from the stored debate alone (main.md: `rebuild_verdict(trace_id) == stored verdict`).

The chair's VERDICT message records which opinion and vote event_ids it used and which properties it excluded after
re-verifying availability. Re-running the same pure decision rule on those stored messages must give the same answer:
that is what lets a guest or a grader read the saved messages and understand why a property won.
"""

from __future__ import annotations

from typing import Any

from app import dal
from app.scoring.decision import decide

COMPARED = ("outcome", "recommended_property_id", "top10", "vote_tally", "dissent", "rejected_alternative")


async def rebuild_verdict(trace_id: str) -> dict[str, Any]:
    msgs = await dal.debate_messages(trace_id)
    stored = next((m["payload"] for m in reversed(msgs) if m["kind"] == "VERDICT"), None)
    if stored is None:
        raise LookupError(f"no verdict stored for trace {trace_id}")
    inputs = stored["inputs"]
    by_id = {m["event_id"]: m for m in msgs}
    opinions = {by_id[e]["agent"]: by_id[e]["payload"] for e in inputs["opinion_event_ids"].values() if e in by_id}
    votes = {by_id[e]["agent"]: by_id[e]["payload"] for e in inputs["vote_event_ids"].values() if e in by_id}
    cfg = await dal.version_config(inputs.get("chair_version", "chair-v1"))
    rebuilt = decide(opinions, votes, stored["missing_agents"], cfg, set(inputs.get("excluded", [])))
    return {"stored": {k: stored[k] for k in COMPARED}, "rebuilt": {k: rebuilt[k] for k in COMPARED},
            "equal": all(stored[k] == rebuilt[k] for k in COMPARED)}
