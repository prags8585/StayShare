"""Agent harness: output validation, safety, reflection, plan dependencies, state machine (PDF 7.5)."""

from datetime import UTC, datetime

import pytest

from app.agents.analysts import _corrupt, vote_and_answers
from app.harness import plan as planlib
from app.harness import state
from app.harness.reflection import reflect
from app.harness.safety import SafetyViolation, check_http, publish_allowed
from app.harness.validate import check_round0, check_round2
from app.scoring import core
from app.scoring.versions import default_config
from tests.conftest import pid

M, R, F = default_config("matcher-v1"), default_config("risk-rules-v1"), default_config("fairness-v1")
TASK = "11111111-1111-4111-8111-111111111111"


def good_opinion(pool, req, agent="matcher"):
    return {"task_id": TASK, "agent": agent, "agent_version": "matcher-v1",
            "ranking": core.rank_matcher(pool, req, M), "confidence": 0.8,
            "reflection": {"checks": {}, "outcome": "KEPT"}}


def test_valid_opinion_passes(pool, req):
    assert check_round0(good_opinion(pool, req), TASK, {p.property_id for p in pool}) is None


def test_invalid_agent_output_is_rejected(pool, req):
    bad = _corrupt(TASK, "matcher", "matcher-v1")
    reason = check_round0(bad, TASK, {p.property_id for p in pool})
    assert reason and ("score" in reason or "confidence" in reason)


@pytest.mark.parametrize("mutate,expect", [
    (lambda o: o.update(task_id="22222222-2222-4222-8222-222222222222"), "not " + TASK),
    (lambda o: o["ranking"][0].update(evidence=[]), "evidence"),
    (lambda o: o["ranking"].append(dict(o["ranking"][0])), "repeats"),
])
def test_round0_checks(pool, req, mutate, expect):
    op = good_opinion(pool, req)
    op["ranking"] = op["ranking"][:5]
    mutate(op)
    assert expect in (check_round0(op, TASK, {p.property_id for p in pool}) or "")


def test_unknown_property_rejected(pool, req):
    op = good_opinion(pool, req)
    reason = check_round0(op, TASK, {pid(2)})
    assert reason and "not in the candidate pool" in reason


def test_round2_switch_needs_property():
    bad = {"task_id": TASK, "agent": "risk", "responses": [], "vote": {"choice": "SWITCH", "reason": "safer"}}
    assert "property_id" in check_round2(bad, TASK, None)


def test_agents_cannot_book_message_or_change_availability():
    for path in ("/bookings/request", "/messages/send", "/properties/availability", "/bookings/approve"):
        with pytest.raises(SafetyViolation):
            check_http("matcher", "POST", path)
    with pytest.raises(SafetyViolation):
        publish_allowed("matcher", "booking.requested")
    with pytest.raises(SafetyViolation):
        publish_allowed("matcher", "ai.results")  # only the chair publishes the final result
    publish_allowed("matcher", "debate.round.0")
    publish_allowed("chair", "ai.results")


def test_reflection_revises_once_when_constraints_fail(pool, req):
    ranking = core.rank_matcher(pool, req, M)
    booked = core._item(next(p for p in pool if p.property_id == pid(8)), 0.99, ["x"],
                        [{"source": "properties", "ref": pid(8)}])
    revised, rec = reflect([booked] + ranking, pool, req, "matcher")
    assert rec["outcome"] == "REVISED" and rec["cycles"] == 2
    assert pid(8) not in [i["property_id"] for i in revised]
    _, off = reflect(ranking, pool, req, "matcher", enabled=False)
    assert off["cycles"] == 0 and off["checks"] == {"enabled": False}


def test_reflection_action_check_is_explicit(pool, req):
    _, rec = reflect(core.rank_fairness(pool, req, F), pool, req, "fairness")
    assert rec["checks"]["action"].startswith("pass")


def test_plan_refuses_step_before_dependencies():
    p = planlib.new_plan("p", "t", "k", datetime.now(UTC))
    assert planlib.can_start(p, 1)
    with pytest.raises(planlib.PlanViolation):
        planlib.ensure_can_start(p, 3)
    p["steps"][0]["status"] = "DONE"
    p["steps"][1]["status"] = "SKIPPED"
    planlib.ensure_can_start(p, 3)
    assert [s["step_no"] for s in p["steps"]] == list(range(1, 9))


def test_state_machine():
    state.check("ROUND_0", "ROUND_1")
    state.check("ROUND_0", "TIMED_OUT")
    state.check("AWAITING_APPROVAL", "EDITED")
    for bad in (("ROUND_0", "ROUND_2"), ("APPROVED", "REJECTED"), ("QUEUED", "AWAITING_APPROVAL")):
        with pytest.raises(state.InvalidTransition):
            state.check(*bad)


def test_matcher_switches_away_from_high_risk_pick_when_challenged(pool, req):
    op = {"ranking": sorted(core.rank_matcher(pool, req, M), key=lambda i: i["property_id"] != pid(1))}
    ch = [{"challenge_id": "c1", "to_agent": "matcher", "kind": "DEFEND", "question": "?",
           "about_property_ids": [pid(1), pid(2)]}]
    answers, v = vote_and_answers("matcher", op, ch, {"matcher": pid(1), "risk": pid(2)}, pool, req, R, F)
    assert v["choice"] == "SWITCH" and v["property_id"] == pid(2)
    assert answers[0]["challenge_id"] == "c1" and "HIGH" in answers[0]["answer"]
    assert any(e["source"] == "reviews" for e in answers[0]["evidence"])


def test_fairness_answers_with_bias_evidence(pool, req):
    op = {"ranking": core.rank_fairness(pool, req, F)}
    ch = [{"challenge_id": "c3", "to_agent": "fairness", "kind": "FAIRNESS", "question": "?",
           "about_property_ids": [pid(4)]}]
    answers, v = vote_and_answers("fairness", op, ch, {"matcher": pid(4), "fairness": pid(3)}, pool, req, R, F)
    assert "40 reviews" in answers[0]["answer"]
    assert v["choice"] == "KEEP" and v["property_id"] == pid(3)
