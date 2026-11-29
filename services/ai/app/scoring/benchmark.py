"""Offline benchmark runner + metrics (PDF 7.3.1). Used by eval/run_benchmark.py and unit-tested here.

The debate configurations run the SAME agent code as the live system (scoring, reflection, challenges, votes, the
decision rule), just in one process without Kafka, so 50 requests x 4 configurations take seconds and are exactly
repeatable. `eval/run_benchmark.py --live` instead sends every request through the real stack.
"""

from __future__ import annotations

import statistics
from typing import Any

from app.agents.analysts import confidence, rank, vote_and_answers
from app.agents.chair import build_challenges
from app.harness.reflection import reflect
from app.scoring import core
from app.scoring.decision import decide

CONFIGURATIONS = {
    "baseline": [],
    "single_agent": ["matcher"],
    "debate_no_auditor": ["matcher", "risk"],
    "debate_full": ["matcher", "risk", "fairness"],
}


def precision_at_10(predicted: list[str], relevant: list[str]) -> float:
    return len(set(predicted[:10]) & set(relevant)) / 10


def recall_at_10(predicted: list[str], relevant: list[str]) -> float:
    return len(set(predicted[:10]) & set(relevant)) / len(relevant) if relevant else 0.0


def rank_of(predicted: list[str], item: str, missing: int = 11) -> int:
    """1-based position of the human top pick; `missing` (11) when it is not in the system's top 10."""
    return predicted[:10].index(item) + 1 if item in predicted[:10] else missing


def run_config(config: str, pool: list[core.Prop], req: dict[str, Any], cfgs: dict[str, tuple[str, dict]],
               reflection_on: bool = True) -> dict[str, Any]:
    """One request through one configuration -> {"top10": [...], "outcome": ...}."""
    if config == "baseline":
        return {"top10": [i["property_id"] for i in core.rank_baseline(pool, req)], "outcome": "BASELINE"}
    agents = CONFIGURATIONS[config]
    opinions = {}
    for a in agents:
        r, _ = reflect(rank(a, pool, req, cfgs), pool, req, a, enabled=reflection_on)
        opinions[a] = {"agent": a, "ranking": r, "confidence": confidence(a, r, len(r))}
    if len(agents) == 1:
        return {"top10": [i["property_id"] for i in opinions[agents[0]]["ranking"]], "outcome": "SINGLE"}
    rankings = {a: o["ranking"] for a, o in opinions.items()}
    challenges = build_challenges(rankings, core.disagreement(rankings), 0.4, {})
    top1 = {a: (r[0]["property_id"] if r else None) for a, r in rankings.items()}
    votes, answers = {}, {}
    for a in agents:
        ans, v = vote_and_answers(a, opinions[a], [c for c in challenges if c["to_agent"] == a], top1, pool, req,
                                  cfgs["risk"][1], cfgs["fairness"][1])
        votes[a], answers[a] = {"vote": v}, ans
    verdict = decide(opinions, votes, [])
    return {"top10": verdict["top10"], "outcome": verdict["outcome"], "dissent": len(verdict["dissent"]),
            "challenges": len(challenges),
            "detail": {"top1": top1, "challenges": challenges, "answers": answers,
                       "votes": {a: v["vote"] for a, v in votes.items()}, "verdict": verdict}}


def summarize(per_request: list[dict[str, Any]]) -> dict[str, float]:
    return {"precision_at_10": round(statistics.fmean(r["precision_at_10"] for r in per_request), 4),
            "recall_at_10": round(statistics.fmean(r["recall_at_10"] for r in per_request), 4),
            "mean_rank": round(statistics.fmean(r["rank_of_top_pick"] for r in per_request), 3),
            "n": len(per_request)}


def score_request(predicted: list[str], labels: list[str]) -> dict[str, Any]:
    return {"precision_at_10": precision_at_10(predicted, labels), "recall_at_10": recall_at_10(predicted, labels),
            "rank_of_top_pick": rank_of(predicted, labels[0]) if labels else 11}
