"""The chair's written decision rule (PDF 7.2, main.md debate rules)."""

from app.agents.chair import build_challenges
from app.scoring import core
from app.scoring.decision import decide
from app.scoring.versions import default_config
from tests.conftest import pid

M, R, F = default_config("matcher-v1"), default_config("risk-rules-v1"), default_config("fairness-v1")


def opinions(pool, req):
    return {"matcher": {"ranking": core.rank_matcher(pool, req, M)},
            "risk": {"ranking": core.rank_risk(pool, req, R, M)},
            "fairness": {"ranking": core.rank_fairness(pool, req, F)}}


def vote(choice, pid_=None, reason="because evidence"):
    return {"vote": {"choice": choice, "property_id": pid_, "reason": reason}}


def test_majority_is_consensus(pool, req):
    ops = opinions(pool, req)
    risk_top = ops["risk"]["ranking"][0]["property_id"]
    v = decide(ops, {"matcher": vote("SWITCH", risk_top), "risk": vote("KEEP"), "fairness": vote("SWITCH", risk_top)},
               [])
    assert v["outcome"] == "CONSENSUS" and v["recommended_property_id"] == risk_top
    assert v["vote_tally"][risk_top] == 3 and v["dissent"] == [] or all(
        d["preferred_property_id"] != risk_top for d in v["dissent"])


def first(ranking, want):
    return sorted(ranking, key=lambda i: i["property_id"] != want)


def split(pool, req):
    """A three-way split: matcher keeps the cheap dirty trap, risk the safe home, fairness the hidden gem."""
    ops = opinions(pool, req)
    ops["matcher"]["ranking"] = first(ops["matcher"]["ranking"], pid(1))
    ops["risk"]["ranking"] = first(ops["risk"]["ranking"], pid(2))
    ops["fairness"]["ranking"] = first(ops["fairness"]["ranking"], pid(3))
    return ops


def test_no_majority_uses_rule_and_drops_high_risk(pool, req):
    ops = split(pool, req)
    v = decide(ops, {"matcher": vote("KEEP"), "risk": vote("KEEP"), "fairness": vote("KEEP")}, [])
    assert v["outcome"] == "RESOLVED_BY_RULE"
    assert pid(1) in v["dropped_high_risk"]
    assert v["recommended_property_id"] != pid(1)
    assert any(d["agent"] == "matcher" and d["preferred_property_id"] == pid(1) for d in v["dissent"])
    assert v["rejected_alternative"]["property_id"] is not None and v["rejected_alternative"]["why_lower"]


def test_abstain_and_missing_votes_do_not_count(pool, req):
    ops = opinions(pool, req)
    top = ops["risk"]["ranking"][0]["property_id"]
    v = decide(ops, {"risk": vote("KEEP"), "fairness": vote("ABSTAIN")}, ["matcher"])
    assert v["outcome"] == "CONSENSUS" and v["recommended_property_id"] == top  # 1 of 1 non-abstaining vote
    assert v["abstained"] == ["fairness"] and v["missing_agents"] == ["matcher"]


def test_partial_when_fewer_than_two_agents(pool, req):
    ops = opinions(pool, req)
    v = decide({"matcher": ops["matcher"]}, {"matcher": vote("KEEP")}, ["risk", "fairness"])
    assert v["outcome"] == "PARTIAL"
    assert "risk agent gave no opinion" in v["risks"][0]


def test_tie_goes_to_lower_price():
    a, b = "00000000-0000-4000-8000-0000000000aa", "00000000-0000-4000-8000-0000000000bb"
    item = {"score": 0.8, "reasons": ["x"], "evidence": [{"source": "properties", "ref": "x"}]}
    ops = {"matcher": {"ranking": [{**item, "property_id": a, "nightly_price": 200}]},
           "fairness": {"ranking": [{**item, "property_id": b, "nightly_price": 120}]}}
    v = decide(ops, {"matcher": vote("KEEP"), "fairness": vote("KEEP")}, [])
    assert v["outcome"] == "RESOLVED_BY_RULE" and v["recommended_property_id"] == b


def test_decide_is_pure(pool, req):
    ops = opinions(pool, req)
    votes = {"matcher": vote("KEEP"), "risk": vote("KEEP"), "fairness": vote("KEEP")}
    assert decide(ops, votes, []) == decide(ops, votes, [])


def test_excluded_property_never_wins(pool, req):
    ops = opinions(pool, req)
    votes = {"matcher": vote("KEEP"), "risk": vote("KEEP"), "fairness": vote("KEEP")}
    winner = decide(ops, votes, [])["recommended_property_id"]
    # every agent agreed on `winner`, then it was booked during the debate: the chair must fall back, not fail
    again = decide(ops, votes, [], exclude={winner})
    assert again["recommended_property_id"] != winner and winner not in again["top10"]


def test_fairness_auditor_always_challenged(pool, req):
    ops = opinions(pool, req)
    rankings = {a: o["ranking"] for a, o in ops.items()}
    same = {a: rankings["risk"] for a in rankings}  # everyone agrees
    ch = build_challenges(same, core.disagreement(same), 0.4, {})
    assert [c["to_agent"] for c in ch] == ["fairness"] and ch[0]["kind"] == "FAIRNESS"
    rankings = {a: o["ranking"] for a, o in split(pool, req).items()}
    ch = build_challenges(rankings, core.disagreement(rankings), 0.4, {})
    assert {"matcher", "risk", "fairness"} <= {c["to_agent"] for c in ch}
    assert len({c["challenge_id"] for c in ch}) == len(ch)
