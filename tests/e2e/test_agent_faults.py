"""Mandatory feature #5 (PDF 13.10, 13.14) and PDF 7.5.5: agent timeout, partial result, invalid output.

  * delay_agent=risk, delay_ms=120000: the chair hits AI_ROUND0_TIMEOUT_S, records missing_agents=["risk"], stores a
    TIMEOUT message, continues with the agents that answered and finishes with a limitation/dissent note. The test
    prints the latency and quality effect against an identical request with no fault.
  * invalid_agent=matcher: the matcher's malformed opinion is stored as REJECTED_OUTPUT, the debate continues safely.
Needs DEBUG_FAULTS=true (the default in .env.example).
"""

from __future__ import annotations

import time

import pytest
from ai_support import mongo, rebuild, result, start, token, wait_done
from e2e_support import future, require_stack

pytestmark = pytest.mark.integration
TEXT = "Two nights in San Jose for two people under $250 per night with parking and a kitchen, rating 4.5+"


def _kinds(trace_id: str) -> list[tuple[str, str]]:
    return [(m["agent"], m["kind"]) for m in mongo().debate_messages.find({"trace_id": trace_id})]


def test_invalid_agent_output_is_rejected_and_debate_continues():
    require_stack()
    tok = token("guest5@stayshare.dev")
    s = start(tok, TEXT, future(120), {"invalid_agent": "matcher"})
    t = wait_done(tok, s["task_id"])
    assert t["status"] == "AWAITING_APPROVAL", t
    assert ("matcher", "REJECTED_OUTPUT") in _kinds(s["trace_id"])
    rej = mongo().debate_messages.find_one({"trace_id": s["trace_id"], "kind": "REJECTED_OUTPUT"})
    print(f"\nharness rejected matcher: {rej['payload']['reason']}")
    r = result(tok, s["task_id"])
    assert "matcher" in r["missing_agents"]
    assert "matcher" not in r["vote_tally"] and r["recommended_property_id"]
    assert rebuild(tok, s["task_id"])["equal"]


def test_delayed_agent_times_out_and_debate_finishes_partially():
    require_stack()
    tok = token("guest6@stayshare.dev")
    # baseline: the same request with no fault
    t0 = time.monotonic()
    base = start(tok, TEXT, future(130))
    wait_done(tok, base["task_id"])
    base_s = time.monotonic() - t0
    base_r = result(tok, base["task_id"])

    t0 = time.monotonic()
    s = start(tok, TEXT, future(130), {"delay_agent": "risk", "delay_ms": 120000})
    t = wait_done(tok, s["task_id"], timeout_s=300)
    slow_s = time.monotonic() - t0
    assert t["status"] == "AWAITING_APPROVAL", t
    assert "risk" in t["missing_agents"]
    assert ("risk", "TIMEOUT") in _kinds(s["trace_id"])
    r = result(tok, s["task_id"])
    assert "risk" in r["missing_agents"]
    assert any("risk agent gave no opinion" in x for x in r["risks"]), r["risks"]
    assert "did not answer" in r["explanation_text"] or "risk" in r["explanation_text"].lower()
    assert rebuild(tok, s["task_id"])["equal"]
    plan = t["plan"]
    step3 = plan["steps"][2]
    assert step3["status"] == "DONE" and "risk" in (step3["note"] or "")

    same = r["recommended_property_id"] == base_r["recommended_property_id"]
    print(f"\nno fault : {base_s:5.1f} s  outcome={base_r['outcome']}  confidence={base_r['confidence']}  "
          f"risks={base_r['risks'][:1]}")
    print(f"risk late: {slow_s:5.1f} s  outcome={r['outcome']}  confidence={r['confidence']}  "
          f"missing={r['missing_agents']}  same recommendation={same}")
    print(f"latency effect: +{slow_s - base_s:.0f} s (round-0 deadline); quality effect: no risk review of the "
          f"winner, confidence {base_r['confidence']} -> {r['confidence']}")
