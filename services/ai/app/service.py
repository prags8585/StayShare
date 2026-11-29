"""Business logic for ai-service: create tasks, human approval, versions (main.md 8.4, PDF 7.4, 7.5.4)."""

from __future__ import annotations

from typing import Any

from app import dal
from app.agents import base
from app.schemas import AiRequest, Approve
from app.scoring.versions import DEFAULT_VERSIONS
from stayshare_common.auth import Actor
from stayshare_common.config import get_settings
from stayshare_common.errors import ApiError
from stayshare_common.ids import new_id
from stayshare_common.timeutil import utcnow
from stayshare_common.topics import Topics
from stayshare_common.tracing import current_trace_id

ROUND_OF = {"QUEUED": None, "PLANNING": None, "PARSING": "parse", "ROUND_0": "0", "ROUND_1": "1", "ROUND_2": "2",
            "DECIDING": "verdict", "EXPLAINING": "explanation"}


async def create_task(body: AiRequest, actor: Actor, batch: str | None = None) -> dict[str, Any]:
    s = get_settings()
    debug = body.debug.model_dump(exclude_none=True) if body.debug else {}
    debug = {k: v for k, v in debug.items() if v not in (False, None)}
    if debug and not s.debug_faults:
        raise ApiError(400, "VALIDATION_ERROR", "debug faults are disabled (DEBUG_FAULTS=false)")
    trace_id = current_trace_id() or new_id()
    if await dal.get_task_by_trace(trace_id):
        trace_id = new_id()  # a client reused its X-Trace-Id: every debate needs its own trace
    task_id = new_id()
    versions = await dal.active_versions()
    now = utcnow()
    await dal.insert_task({
        "task_id": task_id, "trace_id": trace_id, "plan_id": new_id(), "guest_id": actor.id,
        "request_text": body.request_text, "check_in": str(body.check_in) if body.check_in else None,
        "check_out": str(body.check_out) if body.check_out else None, "parsed_request": {}, "status": "QUEUED",
        "agent_versions": versions, "debug": debug, "deadlines": {}, "missing_agents": [], "result": {},
        "approval": {}, "status_history": [{"from": None, "to": "QUEUED", "at": now}], "created_at": now,
        "updated_at": now, "deadline_at": None, **({"batch": batch} if batch else {}),
        **({"perf": body.perf.model_dump()} if body.perf else {})})
    payload = {"task_id": task_id, "guest_id": actor.id, "request_text": body.request_text,
               "check_in": str(body.check_in) if body.check_in else None,
               "check_out": str(body.check_out) if body.check_out else None,
               "property_pool": dal.POOL_ID, "agent_versions": versions}
    if debug:
        payload["debug"] = debug
    if body.perf:
        payload["perf"] = body.perf.model_dump()
    try:
        env = await _publish(Topics.AI_REQUESTS, task_id, trace_id, payload, f"ai.requests:{task_id}")
    except ApiError:
        # never leave a task QUEUED forever when its request never reached Kafka (seen once in testing)
        await dal.update_task(task_id, {"status": "FAILED", "failure": "Kafka was unavailable when the request "
                                                                    "was submitted; please retry"})
        raise
    return {"task_id": task_id, "trace_id": env.trace_id, "status": "QUEUED"}


async def _publish(topic: str, task_id: str, trace_id: str, payload: dict[str, Any], key: str):
    from stayshare_common.envelope import make_event

    env = make_event(topic, "ai_task", task_id, payload, actor_id="service:ai-service", trace_id=trace_id,
                     idempotency_key=key)
    try:
        await (await base.producer()).publish(env)
    except Exception as e:  # noqa: BLE001
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Kafka is not reachable; retry the request") from e
    return env


def _owned(task: dict[str, Any] | None, actor: Actor) -> dict[str, Any]:
    if task is None:
        raise ApiError(404, "NOT_FOUND", "AI task not found")
    if actor.role == "guest" and task["guest_id"] != actor.id:
        raise ApiError(403, "FORBIDDEN", "This AI task belongs to another guest")
    return task


async def task_view(task_id: str, actor: Actor) -> dict[str, Any]:
    t = _owned(await dal.get_task(task_id), actor)
    plan = await dal.get_plan(t["plan_id"])
    published = sorted({*t.get("round0", {}), *t.get("rejected", {})})
    return {**{k: v for k, v in t.items() if k not in ("verdict",)}, "plan": plan, "agents_published": published,
            "round": ROUND_OF.get(t["status"]), "missing_agents": t.get("missing_agents", [])}


async def task_by_trace(trace_id: str, actor: Actor) -> dict[str, Any]:
    t = _owned(await dal.get_task_by_trace(trace_id), actor)
    return await task_view(t["task_id"], actor)


async def my_tasks(actor: Actor, status: str | None, limit: int) -> list[dict[str, Any]]:
    """The guest's own tasks, newest first, with the result when there is one (used by the review page)."""
    q: dict[str, Any] = {"guest_id": actor.id}
    if status:
        q["status"] = {"$in": status.split(",")}
    fields = {"_id": 0, "task_id": 1, "trace_id": 1, "status": 1, "request_text": 1, "created_at": 1, "result": 1,
              "approval": 1, "missing_agents": 1, "parsed_request": 1, "batch": 1}
    cur = dal.db().ai_tasks.find(q, fields).sort("created_at", -1).limit(limit)
    return [t async for t in cur]


async def result_view(task_id: str, actor: Actor) -> dict[str, Any]:
    t = _owned(await dal.get_task(task_id), actor)
    if not t.get("result"):
        raise ApiError(409, "UNPROCESSABLE", f"No result yet: the task is {t['status']}",
                       {"status": t["status"]})
    return {**t["result"], "status": t["status"], "approval": t.get("approval") or None, "trace_id": t["trace_id"]}


async def decide(task_id: str, actor: Actor, decision: str, body: Approve | None, reason: str | None
                 ) -> dict[str, Any]:
    """Human in the loop (PDF 7.4): only a person turns a recommendation into an approved action."""
    t = _owned(await dal.get_task(task_id), actor)
    if t["status"] != "AWAITING_APPROVAL":
        raise ApiError(409, "INVALID_TRANSITION", f"Task is {t['status']}, not AWAITING_APPROVAL",
                       {"current_status": t["status"]})
    edited = body.edited_property_id if body else None
    if decision == "APPROVED" and edited and edited != t["result"]["recommended_property_id"]:
        if edited not in t["result"]["top10"]:
            raise ApiError(400, "VALIDATION_ERROR", "edited_property_id must be one of the debate's top 10")
        decision = "EDITED"
    now = utcnow()
    approval = {"decision": decision, "by": actor.actor_id, "reason": reason, "edited_property_id": edited
                if decision == "EDITED" else None, "at": now}
    from app.harness import state

    done = await state.transition(dal.db().ai_tasks, task_id, "AWAITING_APPROVAL", decision, {"approval": approval})
    if done is None:
        raise ApiError(409, "INVALID_TRANSITION", "The task was decided by another request")
    await dal.insert_feedback({"trace_id": t["trace_id"], "task_id": task_id,
                               "recommended_property_id": t["result"]["recommended_property_id"],
                               "decision": decision, "reason": reason, "edited_property_id": approval[
                                   "edited_property_id"], "agent_versions": t.get("agent_versions", {}),
                               "request_text": t["request_text"], "parsed_request": t.get("parsed_request"),
                               "outcome": t["result"].get("outcome"), "created_at": now})
    payload = {"task_id": task_id, "decision": decision, "by_actor": actor.actor_id}
    if reason:
        payload["reason"] = reason
    if approval["edited_property_id"]:
        payload["edited_property_id"] = approval["edited_property_id"]
    await _publish(Topics.AI_APPROVALS, task_id, t["trace_id"], payload, f"ai.approvals:{task_id}")
    return {"decision": decision}


async def promote(version: str, approved_by: str, reason: str | None) -> dict[str, Any]:
    v = await dal.get_version(version)
    if v is None:
        raise ApiError(404, "NOT_FOUND", f"version {version} not found")
    previous = (await dal.active_versions()).get(v["agent"])
    await dal.retire_other_active(v["agent"], keep=version)
    await dal.set_version_status(version, "ACTIVE", approved_by)
    await dal.db().agent_versions.update_one({"version": version}, {
        "$set": {"previous_active": previous if previous != version else v.get("previous_active")},
        "$push": {"history": {"at": utcnow(), "action": "PROMOTE", "by": approved_by, "reason": reason,
                              "replaced": previous}}})
    return {"version": version, "status": "ACTIVE", "approved_by": approved_by, "replaced": previous}


async def rollback(version: str, approved_by: str, reason: str | None) -> dict[str, Any]:
    """Retire `version` and re-activate the version it replaced when it was promoted (never a CANDIDATE)."""
    v = await dal.get_version(version)
    if v is None:
        raise ApiError(404, "NOT_FOUND", f"version {version} not found")
    if v["status"] != "ACTIVE":
        raise ApiError(409, "UNPROCESSABLE", f"{version} is {v['status']}, only the ACTIVE version can be rolled back")
    target = v.get("previous_active")
    t = await dal.get_version(target) if target else None
    if t is None or t["status"] == "CANDIDATE":  # older data without previous_active: fall back to the v1 default
        target = next((k for k, spec in DEFAULT_VERSIONS.items()
                       if spec["agent"] == v["agent"] and spec.get("status", "ACTIVE") == "ACTIVE"), None)
    if not target or target == version:
        raise ApiError(409, "UNPROCESSABLE", "no earlier version to roll back to")
    await dal.set_version_status(version, "RETIRED")
    await dal.set_version_status(target, "ACTIVE", approved_by)
    await dal.db().agent_versions.update_one({"version": version}, {"$push": {"history": {
        "at": utcnow(), "action": "ROLLBACK", "by": approved_by, "reason": reason, "to": target}}})
    return {"version": version, "status": "RETIRED", "active": target}


async def recommend_sync(body: AiRequest, mode: str) -> dict[str, Any]:
    """Baseline for the presentation comparison: the whole recommendation inside one HTTP call, no Kafka.

    Same code as the agents (LLM parse, the three analysis agents, challenges, votes, the decision rule, LLM
    explanation), run in-process; only the transport differs. mode: B (frontier model, no cache), S (+ semantic
    cache), SR (+ cache + model routing).
    """
    import time

    from app.agents.explainer import explain
    from app.agents.parser import parse
    from app.scoring.benchmark import run_config

    perf = {"semantic_cache": mode in ("S", "SR"), "routing": mode == "SR",
            "tag": body.perf.tag if body.perf and body.perf.tag else f"sync-{mode}"}
    t0 = time.perf_counter()
    pmeta: dict[str, Any] = {}
    req, method, _ = await parse(body.request_text, str(body.check_in) if body.check_in else None,
                                 str(body.check_out) if body.check_out else None, perf=perf, meta=pmeta)
    t_parse = time.perf_counter()
    pool = await dal.load_pool(req.get("check_in"), req.get("check_out"))
    cfgs = {a: (v, await dal.version_config(v)) for a, v in
            (("matcher", "matcher-v1"), ("risk", "risk-rules-v1"), ("fairness", "fairness-v1"))}
    out = run_config("debate_full", pool, req, cfgs)
    t_debate = time.perf_counter()
    if not out["top10"]:
        raise ApiError(422, "UNPROCESSABLE", "No home matches the hard filters")
    verdict = out["detail"]["verdict"]
    emeta: dict[str, Any] = {}
    text, _, emethod = await explain(verdict, perf=perf, meta=emeta)
    t_end = time.perf_counter()
    return {"mode": mode, "recommended_property_id": verdict["recommended_property_id"], "top10": out["top10"],
            "outcome": verdict["outcome"], "explanation_text": text, "parser_method": method,
            "explanation_method": emethod, "parse": pmeta, "explain": emeta,
            "timings_ms": {"parse": round((t_parse - t0) * 1000, 1), "debate": round((t_debate - t_parse) * 1000, 1),
                           "explain": round((t_end - t_debate) * 1000, 1), "total": round((t_end - t0) * 1000, 1)}}
