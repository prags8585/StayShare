"""The chair's written decision rule (PDF 7.2 "Final Decision and Disagreement", main.md debate rules).

    1. Votes: KEEP = the agent's own round-0 top 1, SWITCH = the named property, ABSTAIN = no vote.
    2. A candidate with MORE than 50% of the non-abstaining votes wins -> CONSENSUS.
    3. Otherwise RESOLVED_BY_RULE: drop candidates whose risk severity is HIGH (availability and safety beat a small
       price difference), then pick the highest 0.5 x match + 0.5 x (1 - risk); a tie goes to the lower price.
    4. Every losing position goes into dissent[]. Fewer than 2 analysis agents -> outcome PARTIAL.

`decide()` is a pure function of the stored round-0 opinions and round-2 votes, so `rebuild_verdict()` can recompute
the stored verdict from `debate_messages` alone (PDF 7.2: "understand why Property B was recommended").
"""

from __future__ import annotations

from typing import Any

ANALYSIS_AGENTS = ("matcher", "risk", "fairness")


def _top1(opinion: dict[str, Any]) -> str | None:
    r = opinion.get("ranking") or []
    return r[0]["property_id"] if r else None


def _item(opinions: dict[str, dict], agent: str, pid: str) -> dict[str, Any] | None:
    for i in (opinions.get(agent) or {}).get("ranking", []):
        if i["property_id"] == pid:
            return i
    return None


def _price(opinions: dict[str, dict], pid: str) -> float:
    for agent in opinions:
        i = _item(opinions, agent, pid)
        if i and i.get("nightly_price") is not None:
            return float(i["nightly_price"])
    return float("inf")


def candidate_facts(opinions: dict[str, dict], pid: str) -> dict[str, Any]:
    """Match and risk for one property, taken only from what the agents published in round 0."""
    m = _item(opinions, "matcher", pid)
    r = _item(opinions, "risk", pid)
    f = _item(opinions, "fairness", pid)
    if m is not None:
        match, match_src = float(m["score"]), "matcher"
    elif r is not None and r.get("match") is not None:
        match, match_src = float(r["match"]), "risk"
    elif f is not None:
        match, match_src = float(f["score"]), "fairness"
    else:
        match, match_src = 0.0, "none"
    if r is not None:
        risk, severity = float(r.get("risk", 0.0)), r.get("severity", "LOW")
        flags = [x for x in r.get("reasons", [])[1:] if x != "no risk signals found"]
    else:
        risk, severity, flags = 0.5, "UNKNOWN", []
    price = _price(opinions, pid)
    return {"match": match, "match_source": match_src, "risk": risk, "severity": severity, "flags": flags,
            "price": price if price != float("inf") else None}


def _price_key(fact: dict[str, Any]) -> float:
    return fact["price"] if fact["price"] is not None else float("inf")


def _borda(opinions: dict[str, dict], exclude: set[str]) -> list[str]:
    points: dict[str, float] = {}
    for op in opinions.values():
        for rank, item in enumerate(op.get("ranking", [])[:10]):
            if item["property_id"] not in exclude:
                points[item["property_id"]] = points.get(item["property_id"], 0) + (10 - rank)
    return sorted(points, key=lambda p: (-points[p], _price(opinions, p), p))


def decide(opinions: dict[str, dict], votes: dict[str, dict], missing_agents: list[str],
           cfg: dict[str, Any] | None = None, exclude: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    cfg = cfg or {"rule_weights": {"match": 0.5, "safety": 0.5}, "drop_severity": "HIGH"}
    exclude = set(exclude)
    w = cfg["rule_weights"]

    # 1. votes -> one property per agent
    position: dict[str, str] = {}
    vote_reason: dict[str, str] = {}
    abstained: list[str] = []
    for agent in sorted(opinions):
        v = (votes.get(agent) or {}).get("vote")
        if v is None:
            continue  # no round-2 answer: counted in missing_agents, not in the tally
        choice = v.get("choice")
        pid = _top1(opinions[agent]) if choice == "KEEP" else v.get("property_id") if choice == "SWITCH" else None
        if pid is None or pid in exclude:
            abstained.append(agent)
            continue
        position[agent] = pid
        vote_reason[agent] = v.get("reason", "")
    tally: dict[str, int] = {}
    for pid in position.values():
        tally[pid] = tally.get(pid, 0) + 1
    n_votes = sum(tally.values())

    # candidates: every voted property + every agent's own top 1 (never an excluded one)
    cands = sorted({*tally, *(t for t in (_top1(o) for o in opinions.values()) if t)} - exclude)
    if not cands:
        # every agent's pick was excluded (e.g. booked during the debate): fall back to the next-best properties
        # of the combined round-0 rankings instead of failing
        cands = _borda(opinions, exclude)[:5]
    facts = {pid: candidate_facts(opinions, pid) for pid in cands}

    def rule_score(pid: str) -> float:
        f = facts[pid]
        return (w["match"] * f["match"] + w["safety"] * (1 - f["risk"])) / (w["match"] + w["safety"])

    winner = next((pid for pid, n in tally.items() if n_votes and n / n_votes > 0.5), None)
    dropped: list[str] = []
    if winner is not None:
        outcome = "CONSENSUS"
        rule = f"majority: {tally[winner]} of {n_votes} non-abstaining votes (> 50%)"
    else:
        outcome = "RESOLVED_BY_RULE"
        dropped = [p for p in cands if facts[p]["severity"] == cfg["drop_severity"]]
        pool = [p for p in cands if p not in dropped] or cands
        if not pool:
            raise ValueError("no candidate property: every agent's ranking was empty or excluded")
        winner = sorted(pool, key=lambda p: (-round(rule_score(p), 6), _price_key(facts[p]), p))[0]
        counts = "-".join(str(n) for n in sorted(tally.values(), reverse=True))
        split = f"votes split {counts}" if tally else "no votes"
        rule = (f"no majority ({split}): dropped {len(dropped)} HIGH-risk candidate(s), then highest "
                f"{w['match']} x match + {w['safety']} x (1 - risk); tie -> lower price")
    if len([a for a in ANALYSIS_AGENTS if a in opinions]) < 2:
        outcome = "PARTIAL"
        rule += "; PARTIAL: fewer than 2 analysis agents gave an opinion"

    # dissent: every losing position, with the agent's own reason
    dissent = []
    for agent in sorted(opinions):
        pid = position.get(agent, _top1(opinions[agent]))
        if pid and pid != winner:
            dissent.append({"agent": agent, "preferred_property_id": pid,
                            "vote": (votes.get(agent) or {}).get("vote", {}).get("choice", "NO_VOTE"),
                            "reason": vote_reason.get(agent) or "kept its round-0 ranking"})

    # the strongest losing alternative and why it ranked lower
    others = [p for p in cands if p != winner]
    alt = None
    if others:
        alt = sorted(others, key=lambda p: (-tally.get(p, 0), -rule_score(p), _price_key(facts[p]), p))[0]
        fa = facts[alt]
        if alt in dropped:
            why = f"risk {fa['severity']} ({fa['risk']:.2f}): " + ("; ".join(fa["flags"][:2]) or "risk signals")
        elif outcome == "CONSENSUS":
            why = f"fewer votes ({tally.get(alt, 0)} vs {tally[winner]})"
        else:
            why = f"lower combined score {rule_score(alt):.2f} vs {rule_score(winner):.2f}"
        rejected = {"property_id": alt, "why_lower": why}
    else:
        rejected = {"property_id": None, "why_lower": "every agent agreed on the same property"}

    top10 = [winner] + [p for p in _borda(opinions, exclude) if p != winner][:9]
    support = tally.get(winner, 0)
    responded = len(opinions)
    confidence = round((support / n_votes if n_votes else rule_score(winner)) * min(1.0, responded / 3), 3)
    fw = facts[winner]
    reasons = []
    for agent in ("matcher", "fairness"):
        i = _item(opinions, agent, winner)
        if i:
            reasons += [f"{agent}: {r}" for r in i.get("reasons", [])[:3]]
    risks = fw["flags"] or (["no risk signals found by the risk agent"] if fw["severity"] != "UNKNOWN"
                            else ["risk agent gave no opinion: risk not reviewed"])
    return {"outcome": outcome, "recommended_property_id": winner, "top10": top10, "vote_tally": tally,
            "decision_rule": rule, "dissent": dissent, "missing_agents": sorted(missing_agents),
            "rejected_alternative": rejected, "confidence": confidence, "reasons": reasons, "risks": risks,
            "facts": {p: {k: v for k, v in facts[p].items() if k != "flags"} for p in cands},
            "dropped_high_risk": dropped, "abstained": abstained}
