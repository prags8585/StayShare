"""Booking Assistant Chair + agent harness (PDF 7.1, 7.2, 7.5; main.md Phase 5).

The chair coordinates; it never calls another agent. It only consumes Kafka topics and publishes its own:

  ai.requests        -> create the plan (ai_plans), QUEUED -> PLANNING -> PARSING
  ai.parsed          -> retrieve candidates (plan step 2), PARSING -> ROUND_0, start the round-0 deadline
  debate.round.0     -> validate each opinion (reject invalid ones), when all 3 are in (or the deadline passes):
                        measure disagreement, publish challenges to debate.round.1, ROUND_1 -> ROUND_2
  debate.round.2     -> validate answers + votes; when all are in (or the deadline passes): decide with the written
                        rule, re-verify availability of the winner, publish debate.verdict, -> EXPLAINING
  debate.explanation -> publish ai.results, -> AWAITING_APPROVAL (a human approves, edits or rejects in ai-service)
  ai.approvals       -> close plan step 8

State lives in Mongo ai_tasks (not in memory), so a chair restart or a second replica continues where it stopped.
Every state change is a compare-and-set on the task status, so the Kafka handler and the deadline loop never both
advance the same debate. A missing agent is recorded in missing_agents[] and the debate continues: it never hangs.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from app import dal
from app.agents import base, coach
from app.harness import plan as planlib
from app.harness import state
from app.harness.validate import check_round0, check_round2
from app.scoring import core
from app.scoring.decision import ANALYSIS_AGENTS, decide
from stayshare_common.config import get_settings
from stayshare_common.envelope import Envelope
from stayshare_common.ids import new_id
from stayshare_common.timeutil import utcnow
from stayshare_common.topics import Topics
from stayshare_common.tracing import trace_step

log = logging.getLogger("ai.chair")
STUCK_AFTER_S = 90


def _tasks():
    return dal.db().ai_tasks


def _plans():
    return dal.db().ai_plans


async def _step(task: dict[str, Any], step_no: int, status: str, note: str | None = None,
                revision: str | None = None) -> None:
    try:
        await planlib.set_step(_plans(), task["plan_id"], step_no, status, utcnow(), note, revision)
    except planlib.PlanViolation as e:  # never continue silently: record it on the task and the trace
        log.error("plan violation on %s: %s", task["task_id"], e)
        await dal.update_task(task["task_id"], {}, push={"errors": {"at": utcnow(), "error": str(e)}})
        await trace_step("plan violation", "ERROR", trace_id=task["trace_id"], error=str(e))


async def _note(task: dict[str, Any], round_: str, agent: str, kind: str, payload: dict[str, Any]) -> None:
    await dal.save_debate_message(trace_id=task["trace_id"], task_id=task["task_id"], round_=round_, agent=agent,
                                  kind=kind, payload={"task_id": task["task_id"], **payload}, event_id=new_id())


# --------------------------------------------------------------------------------------------- start + parse


async def ensure_started(task: dict[str, Any]) -> dict[str, Any]:
    if task["status"] != "QUEUED":
        return task
    await dal.insert_plan_if_missing(planlib.new_plan(task["plan_id"], task["trace_id"], task["task_id"], utcnow()))
    t = await state.transition(_tasks(), task["task_id"], "QUEUED", "PLANNING")
    if t is None:
        return await dal.get_task(task["task_id"])
    deadline = utcnow() + timedelta(seconds=get_settings().llm_timeout_s * 2 + 15)
    t = await state.transition(_tasks(), task["task_id"], "PLANNING", "PARSING", {"deadline_at": deadline})
    await _step(task, 1, "RUNNING")
    return t or await dal.get_task(task["task_id"])


async def on_parsed(task: dict[str, Any], env: Envelope) -> str:
    task = await ensure_started(task)
    if task["status"] != "PARSING":
        return f"IGNORED:{task['status']}"
    p = env.payload
    req = p["requirements"]
    await _step(task, 1, "DONE", note=f"parsed by {p['parser_method']} (confidence {p['confidence']})")
    await _step(task, 2, "RUNNING")
    pool = await dal.load_pool(req.get("check_in"), req.get("check_out"), fresh=True)
    cands = core.candidates(pool, req)
    note = f"{len(cands)} of {len(pool)} active properties pass the hard filters (city, capacity, dates free)"
    await _step(task, 2, "DONE", note=note)
    tips: list[dict[str, Any]] = []
    if not cands or not coach.full_matches(pool, req):
        tips = await coach.suggest(req, dal.load_pool)  # Travel Coach: nothing matches every requirement
    if not cands:
        await _step(task, 3, "SKIPPED", note="no candidates", revision="stopped safely: nothing to rank")
        await state.transition(_tasks(), task["task_id"], "PARSING", "FAILED",
                               {"failure": "No home is free for these dates in this city for this many guests.",
                                "parsed_request": req, "coach": tips})
        return "NO_CANDIDATES"
    deadline = utcnow() + timedelta(seconds=get_settings().ai_round0_timeout_s)
    t = await state.transition(_tasks(), task["task_id"], "PARSING", "ROUND_0", {
        "parsed_request": req, "parser_method": p["parser_method"], "parser_confidence": p["confidence"],
        "candidates": len(cands), "coach": tips, "deadline_at": deadline, "deadlines.round0": deadline,
        "expected_round0": list(ANALYSIS_AGENTS)})
    if t is None:
        return "RACE"
    await _step(task, 3, "RUNNING")
    return "ROUND_0"


# --------------------------------------------------------------------------------------------- round 0 -> round 1


async def on_round0(task: dict[str, Any], env: Envelope) -> str:
    p = env.payload
    agent = p.get("agent", "?")
    if task["status"] != "ROUND_0":
        await _note(task, "0", agent, "TIMEOUT", {"reason": f"late opinion ignored (debate already in "
                                                            f"{task['status']})", "late_event_id": env.event_id})
        return "LATE"
    req = task.get("parsed_request") or {}
    pool_ids = {x.property_id for x in await dal.load_pool(req.get("check_in"), req.get("check_out"))}
    problem = check_round0(p, task["task_id"], pool_ids)
    if problem:
        await _note(task, "0", agent, "REJECTED_OUTPUT", {"reason": problem, "rejected_event_id": env.event_id})
        await trace_step(f"harness rejected {agent} output", "ERROR", trace_id=task["trace_id"], error=problem)
        field = f"rejected.{agent}"
    else:
        field = f"round0.{agent}"
    t = await _tasks().find_one_and_update({"task_id": task["task_id"], "status": "ROUND_0"},
                                           {"$set": {field: problem or env.event_id, "updated_at": utcnow()}},
                                           return_document=True, projection={"_id": 0})
    if t is None:
        return "LATE"
    done = set(t.get("round0", {})) | set(t.get("rejected", {}))
    if done >= set(t["expected_round0"]):
        await advance_round1(t["task_id"], timed_out=False)
    return "REJECTED_OUTPUT" if problem else "OPINION_ACCEPTED"


def build_challenges(rankings: dict[str, list[dict]], dis: dict[str, Any], threshold: float,
                     titles: dict[str, str]) -> list[dict[str, Any]]:
    """Who must explain what (PDF 7.2 round 1). The fairness auditor always gets at least one challenge."""
    top1 = {a: r[0]["property_id"] for a, r in rankings.items() if r}
    out: list[dict[str, Any]] = []

    def add(to: str, kind: str, q: str, about: list[str]) -> None:
        out.append({"challenge_id": f"c{len(out) + 1}", "to_agent": to, "kind": kind, "question": q,
                    "about_property_ids": [x for x in dict.fromkeys(about) if x]})

    def name(pid: str) -> str:
        return titles.get(pid, pid[:8])

    required = dis["top1_differs"] or dis["value"] >= threshold
    if required:
        if "matcher" in top1 and "risk" in top1 and top1["matcher"] != top1["risk"]:
            a, b = top1["matcher"], top1["risk"]
            add("matcher", "DEFEND", f"Matching Agent, the Risk Agent ranks {name(b)} first. Explain why the risk "
                                     f"signals for your pick {name(a)} should not lower it.", [a, b])
            add("risk", "EXPLAIN", f"Risk Agent, the Matching Agent prefers {name(a)}. Show which evidence makes "
                                   f"{name(b)} the safer choice.", [b, a])
        if "matcher" in top1 and "fairness" in top1 and top1["matcher"] != top1["fairness"]:
            add("matcher", "EXPLAIN", f"Matching Agent, the Fairness Auditor proposes {name(top1['fairness'])}. "
                                      f"Why is {name(top1['matcher'])} the better fit for this guest?",
                [top1["matcher"], top1["fairness"]])
        if "risk" in top1 and "matcher" not in top1 and "fairness" in top1 and top1["risk"] != top1["fairness"]:
            add("risk", "EXPLAIN", f"Risk Agent, the Fairness Auditor proposes {name(top1['fairness'])}. What risk "
                                   f"does it carry compared with {name(top1['risk'])}?",
                [top1["risk"], top1["fairness"]])
    if "fairness" in top1:
        others = [pid for a, pid in top1.items() if a != "fairness"]
        add("fairness", "FAIRNESS", "Fairness Auditor, was a good property unfairly ignored, or did popularity, "
                                    "price or review count push the other agents' picks "
                                    f"({', '.join(name(x) for x in others) or 'none'})?", others + [top1["fairness"]])
    elif not out and top1:  # the auditor is missing: still challenge someone so the debate is not a formality
        a = sorted(top1)[0]
        add(a, "DEFEND", f"{a}, the Fairness Auditor gave no opinion. Defend {name(top1[a])} against a possible "
                         "popularity or price bias.", [top1[a]])
    return out


async def advance_round1(task_id: str, timed_out: bool) -> str:
    t = await state.transition(_tasks(), task_id, "ROUND_0", "ROUND_1")
    if t is None:
        return "RACE"
    s = get_settings()
    accepted = dict(t.get("round0", {}))
    rejected = dict(t.get("rejected", {}))
    missing = sorted(set(t["expected_round0"]) - set(accepted))
    for agent in sorted(set(t["expected_round0"]) - set(accepted) - set(rejected)):
        await _note(t, "0", agent, "TIMEOUT", {"reason": f"no opinion within {s.ai_round0_timeout_s} s",
                                               "deadline_s": s.ai_round0_timeout_s})
        await trace_step(f"{agent} timed out in round 0", "TIMEOUT", trace_id=t["trace_id"])
    await _step(t, 3, "DONE", note=("all agents answered" if not missing else
                                    f"continued without {missing} ({'timeout' if timed_out else 'rejected'})"),
                revision=f"missing agents {missing}" if missing else None)
    if not accepted:
        await _step(t, 4, "FAILED", note="no valid opinion to compare", revision="stopped safely")
        await state.transition(_tasks(), task_id, "ROUND_1", "TIMED_OUT" if timed_out else "FAILED",
                               {"missing_agents": missing, "failure": "No analysis agent produced a valid opinion"})
        return "FAILED"

    await _step(t, 4, "RUNNING")
    msgs = {m["agent"]: m["payload"] for m in await dal.messages_by_event_ids(list(accepted.values()))}
    rankings = {a: msgs[a]["ranking"] for a in sorted(msgs)}
    dis = core.disagreement(rankings)
    cfg = await dal.version_config((t.get("agent_versions") or {}).get("chair", "chair-v1"))
    pids = sorted({i["property_id"] for r in rankings.values() for i in r[:3]})
    titles = {k: v["title"] for k, v in (await dal.property_summaries(pids)).items()}
    challenges = build_challenges(rankings, dis, cfg["challenge_disagreement"], titles)
    await _step(t, 4, "DONE", note=f"disagreement {dis['value']:.2f}; top-1 differs: {dis['top1_differs']}")
    await _step(t, 5, "RUNNING")
    await base.publish("chair", Topics.DEBATE_ROUND_1, task_id, t["trace_id"], {
        "task_id": task_id, "disagreement": dis, "challenges": challenges, "participants": sorted(accepted),
        "missing_agents": missing})
    deadline = utcnow() + timedelta(seconds=s.ai_round2_timeout_s)
    await state.transition(_tasks(), task_id, "ROUND_1", "ROUND_2", {
        "disagreement": dis, "challenge_count": len(challenges), "missing_agents": missing,
        "expected_round2": sorted(accepted), "deadline_at": deadline, "deadlines.round2": deadline})
    return "ROUND_2"


# --------------------------------------------------------------------------------------------- round 2 -> verdict


async def on_round2(task: dict[str, Any], env: Envelope) -> str:
    p = env.payload
    agent = p.get("agent", "?")
    if task["status"] != "ROUND_2" or agent not in task.get("expected_round2", []):
        await _note(task, "2", agent, "TIMEOUT", {"reason": f"late or unexpected vote ignored ({task['status']})",
                                                  "late_event_id": env.event_id})
        return "LATE"
    req = task.get("parsed_request") or {}
    pool_ids = {x.property_id for x in await dal.load_pool(req.get("check_in"), req.get("check_out"))}
    problem = check_round2(p, task["task_id"], pool_ids)
    if problem:
        await _note(task, "2", agent, "REJECTED_OUTPUT", {"reason": problem, "rejected_event_id": env.event_id})
    field = f"rejected2.{agent}" if problem else f"round2.{agent}"
    t = await _tasks().find_one_and_update({"task_id": task["task_id"], "status": "ROUND_2"},
                                           {"$set": {field: problem or env.event_id, "updated_at": utcnow()}},
                                           return_document=True, projection={"_id": 0})
    if t is None:
        return "LATE"
    if set(t.get("round2", {})) | set(t.get("rejected2", {})) >= set(t["expected_round2"]):
        await decide_task(t["task_id"], timed_out=False)
    return "REJECTED_OUTPUT" if problem else "VOTE_ACCEPTED"


async def compute_verdict(t: dict[str, Any], exclude: set[str]) -> dict[str, Any]:
    opinions = {m["agent"]: m["payload"] for m in await dal.messages_by_event_ids(list(t.get("round0", {}).values()))}
    votes = {m["agent"]: m["payload"] for m in await dal.messages_by_event_ids(list(t.get("round2", {}).values()))}
    cfg = await dal.version_config((t.get("agent_versions") or {}).get("chair", "chair-v1"))
    return decide(opinions, votes, t.get("missing_agents", []), cfg, exclude)


async def decide_task(task_id: str, timed_out: bool) -> str:
    t = await state.transition(_tasks(), task_id, "ROUND_2", "DECIDING")
    if t is None:
        return "RACE"
    s = get_settings()
    no_vote = sorted(set(t["expected_round2"]) - set(t.get("round2", {})))
    for agent in sorted(set(no_vote) - set(t.get("rejected2", {}))):
        await _note(t, "2", agent, "TIMEOUT", {"reason": f"no vote within {s.ai_round2_timeout_s} s",
                                               "deadline_s": s.ai_round2_timeout_s})
    missing = sorted(set(t.get("missing_agents", [])) | set(no_vote))
    t["missing_agents"] = missing
    await _step(t, 5, "DONE", note=f"{len(t.get('round2', {}))} vote(s); no vote from {no_vote}" if no_vote
                else f"{len(t.get('round2', {}))} vote(s)")

    # plan step 6: re-verify the winner's availability; a taken winner is excluded and the rule re-applied
    await _step(t, 6, "RUNNING")
    req = t.get("parsed_request") or {}
    exclude: set[str] = set()
    for _ in range(4):
        verdict = await compute_verdict(t, exclude)
        taken = await dal.taken_property_ids(req.get("check_in"), req.get("check_out"))
        if verdict["recommended_property_id"] not in taken:
            break
        exclude.add(verdict["recommended_property_id"])
        await _step(t, 6, "RUNNING", revision=f"{verdict['recommended_property_id']} was booked during the debate; "
                                              "excluded and the decision rule re-applied")
    await _step(t, 6, "DONE", note="winner still available" + (f" (excluded {sorted(exclude)})" if exclude else ""))
    payload = {"task_id": task_id, **verdict, "inputs": {
        "opinion_event_ids": t.get("round0", {}), "vote_event_ids": t.get("round2", {}),
        "excluded": sorted(exclude), "chair_version": (t.get("agent_versions") or {}).get("chair", "chair-v1")}}
    await base.publish("chair", Topics.DEBATE_VERDICT, task_id, t["trace_id"], payload)
    deadline = utcnow() + timedelta(seconds=s.ai_explain_timeout_s)
    await state.transition(_tasks(), task_id, "DECIDING", "EXPLAINING", {
        "verdict": payload, "missing_agents": missing, "deadline_at": deadline, "deadlines.explain": deadline})
    await _step(t, 7, "RUNNING")
    return f"VERDICT:{verdict['outcome']}"


# --------------------------------------------------------------------------------------------- explanation -> result


async def finalize(task_id: str, explanation: dict[str, Any] | None) -> str:
    t = await dal.get_task(task_id)
    if t is None or t["status"] != "EXPLAINING":
        return "IGNORED"
    v = dict(t["verdict"])
    missing = list(t.get("missing_agents", []))
    if explanation is None:
        from app.agents.explainer import explain

        text, ev, _ = await explain(v, use_llm=False)
        explanation = {"explanation_text": text + " (The explainer timed out; the chair wrote this from the "
                                                  "measured facts.)", "measured_evidence": ev}
        missing = sorted(set(missing) | {"explainer"})
        await _note(t, "explanation", "explainer", "TIMEOUT", {"reason": "no explanation in time; template used"})
    summaries = await dal.property_summaries([x for x in v["top10"] if x])
    result = {k: v[k] for k in ("task_id", "outcome", "recommended_property_id", "top10", "vote_tally",
                                "decision_rule", "dissent", "rejected_alternative", "confidence", "reasons", "risks")}
    result.update({"missing_agents": missing, "explanation_text": explanation["explanation_text"],
                   "measured_evidence": explanation.get("measured_evidence", []), "status": "AWAITING_APPROVAL",
                   "guest_id": t["guest_id"], "properties": summaries, "coach": t.get("coach") or [],
                   "check_in": (t.get("parsed_request") or {}).get("check_in"),
                   "check_out": (t.get("parsed_request") or {}).get("check_out"),
                   "guests": (t.get("parsed_request") or {}).get("guests")})
    done = await state.transition(_tasks(), task_id, "EXPLAINING", "AWAITING_APPROVAL",
                                  {"result": result, "missing_agents": missing, "deadline_at": None})
    if done is None:
        return "RACE"
    await _step(t, 7, "DONE", note="explainer" if "explainer" not in missing else "template (explainer timed out)")
    await _step(t, 8, "RUNNING", note="waiting for the guest to approve, edit or reject")
    await base.publish("chair", Topics.AI_RESULTS, task_id, t["trace_id"], result)
    return "RESULT"


async def on_approval(task: dict[str, Any], env: Envelope) -> str:
    p = env.payload
    await _step(task, 8, "DONE", note=f"{p['decision']} by {p['by_actor']}" + (f": {p['reason']}"
                                                                                if p.get("reason") else ""))
    return f"APPROVAL:{p['decision']}"


# --------------------------------------------------------------------------------------------- dispatch + deadlines


async def handle(env: Envelope) -> str:
    task_id = env.payload.get("task_id")
    task = await dal.get_task(task_id) if task_id else None
    if task is None:
        return "UNKNOWN_TASK"
    if task["trace_id"] != env.trace_id:  # trace isolation: never act on a message from another debate
        await trace_step("chair rejected cross-trace message", "ERROR", trace_id=env.trace_id,
                         error=f"task {task_id} belongs to trace {task['trace_id']}")
        return "TRACE_MISMATCH"
    if env.event_type == Topics.AI_REQUESTS:
        await ensure_started(task)
        return "STARTED"
    if env.event_type == Topics.AI_PARSED:
        return await on_parsed(task, env)
    if env.event_type == Topics.DEBATE_ROUND_0:
        return await on_round0(task, env)
    if env.event_type == Topics.DEBATE_ROUND_2:
        return await on_round2(task, env)
    if env.event_type == Topics.DEBATE_EXPLANATION:
        return await finalize(task_id, env.payload)
    if env.event_type == Topics.AI_APPROVALS:
        return await on_approval(task, env)
    return "IGNORED"


async def check_deadlines() -> int:
    now = utcnow()
    n = 0
    for t in await dal.tasks_past_deadline(["PARSING", "ROUND_0", "ROUND_2", "EXPLAINING"], now):
        n += 1
        if t["status"] == "PARSING":
            await _step(t, 1, "FAILED", note="parser did not answer", revision="stopped safely: no requirements")
            await state.transition(_tasks(), t["task_id"], "PARSING", "TIMED_OUT",
                                   {"missing_agents": ["parser"], "failure": "The request parser did not answer"})
        elif t["status"] == "ROUND_0":
            await advance_round1(t["task_id"], timed_out=True)
        elif t["status"] == "ROUND_2":
            await decide_task(t["task_id"], timed_out=True)
        elif t["status"] == "EXPLAINING":
            await finalize(t["task_id"], None)
    stuck_before = now - timedelta(seconds=STUCK_AFTER_S)
    async for t in _tasks().find({"status": {"$in": ["ROUND_1", "DECIDING"]}, "updated_at": {"$lt": stuck_before}}):
        await state.transition(_tasks(), t["task_id"], t["status"], "FAILED",
                               {"failure": f"stuck in {t['status']} (publish failed); stopped safely"})
    return n


async def deadline_loop(stop: asyncio.Event, every_s: float = 1.0) -> None:
    while not stop.is_set():
        try:
            await check_deadlines()
        except Exception as e:  # noqa: BLE001 - the loop must survive a Mongo/Kafka hiccup
            log.warning("deadline check failed: %s", e)
        try:
            await asyncio.wait_for(stop.wait(), timeout=every_s)
        except TimeoutError:
            pass
