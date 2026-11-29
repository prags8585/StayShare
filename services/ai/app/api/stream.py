"""WS /ai/tasks/{task_id}/stream: the live debate for the UI (PDF 7.4, main.md 8.4).

Two sources, merged per connection and de-duplicated by event_id:
  * Kafka, consumer group `ai-service-stream-<hostname>` (every replica sees every message): pushes each agent
    message the moment it is published (opinions, challenges, votes, verdict, explanation, result);
  * Mongo, polled every 0.5 s for this task only: task status and plan changes, plus harness records that are not
    Kafka messages (TIMEOUT, REJECTED_OUTPUT, REFLECTION). The same query replays the whole debate on (re)connect, so
    a refreshed page shows everything that already happened.
Frame: {type, agent?, round?, data, ts, event_id, event_ts}. `event_ts - ts` is the delivery latency.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import socket
from datetime import datetime
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app import dal
from stayshare_common.auth import decode_token
from stayshare_common.envelope import Envelope
from stayshare_common.errors import ApiError
from stayshare_common.kafka import run_consumer
from stayshare_common.timeutil import iso_z, utcnow
from stayshare_common.topics import Topics

log = logging.getLogger("ai.stream")
STREAM_TOPICS = [Topics.AI_PARSED, Topics.DEBATE_ROUND_0, Topics.DEBATE_ROUND_1, Topics.DEBATE_ROUND_2,
                 Topics.DEBATE_VERDICT, Topics.DEBATE_EXPLANATION, Topics.AI_RESULTS]
TOPIC_TYPE = {Topics.AI_PARSED: "status", Topics.DEBATE_ROUND_0: "opinion", Topics.DEBATE_ROUND_1: "challenge",
              Topics.DEBATE_ROUND_2: "vote", Topics.DEBATE_VERDICT: "verdict",
              Topics.DEBATE_EXPLANATION: "explanation", Topics.AI_RESULTS: "result"}
TOPIC_ROUND = {Topics.DEBATE_ROUND_0: "0", Topics.DEBATE_ROUND_1: "1", Topics.DEBATE_ROUND_2: "2",
               Topics.DEBATE_VERDICT: "verdict", Topics.DEBATE_EXPLANATION: "explanation"}
KIND_TYPE = {"OPINION": "opinion", "CHALLENGE": "challenge", "VOTE": "vote", "VERDICT": "verdict",
             "EXPLANATION": "explanation", "TIMEOUT": "timeout", "REJECTED_OUTPUT": "rejected_output",
             "REFLECTION": "status", "RESPONSE": "response"}

_subscribers: dict[str, set[asyncio.Queue]] = {}
stats = {"frames_pushed": 0, "kafka_events": 0}


def _json_default(o: Any) -> Any:
    if isinstance(o, datetime):
        return iso_z(o)
    return str(o)


def _frame(type_: str, data: dict[str, Any], event_id: str, agent: str | None = None, round_: str | None = None,
           event_ts: Any = None) -> dict[str, Any]:
    return {"type": type_, "agent": agent, "round": round_, "data": data, "ts": iso_z(utcnow()),
            "event_id": event_id, "event_ts": iso_z(event_ts) if event_ts and not isinstance(event_ts, str)
            else event_ts}


def frames_from_message(m: dict[str, Any]) -> list[dict[str, Any]]:
    """Stored debate message -> stream frames (a VOTE also yields its challenge answers as a 'response' frame)."""
    type_ = KIND_TYPE.get(m["kind"], "status")
    data = dict(m["payload"])
    if m["kind"] == "REFLECTION":
        data = {"kind": "REFLECTION", **data}
    out = [_frame(type_, data, m["event_id"], m["agent"], m["round"], m.get("created_at"))]
    if m["kind"] == "VOTE" and data.get("responses"):
        out.insert(0, _frame("response", {"responses": data["responses"]}, m["event_id"] + ":r", m["agent"], "2",
                             m.get("created_at")))
    return out


def frames_from_event(env: Envelope) -> list[dict[str, Any]]:
    p = env.payload
    agent = env.actor_id.removeprefix("service:ai-")
    type_ = TOPIC_TYPE[env.event_type]
    if env.event_type == Topics.AI_PARSED:
        data = {"kind": "PARSED", "requirements": p["requirements"], "parser_method": p["parser_method"],
                "confidence": p["confidence"]}
    else:
        data = dict(p)
    out = [_frame(type_, data, env.event_id, agent, TOPIC_ROUND.get(env.event_type), env.timestamp)]
    if env.event_type == Topics.DEBATE_ROUND_2 and p.get("responses"):
        out.insert(0, _frame("response", {"responses": p["responses"]}, env.event_id + ":r", agent, "2",
                             env.timestamp))
    return out


async def _on_event(env: Envelope) -> str:
    stats["kafka_events"] += 1
    task_id = env.payload.get("task_id")
    queues = _subscribers.get(task_id or "")
    if not queues:
        return "NO_SUBSCRIBER"
    for f in frames_from_event(env):
        for q in list(queues):
            q.put_nowait(f)
    return "PUSHED"


async def run_stream_consumer(stop: asyncio.Event) -> None:
    group = f"ai-service-stream-{socket.gethostname()}"
    while not stop.is_set():
        try:
            await run_consumer(STREAM_TOPICS, group, _on_event, stop_event=stop, max_retries=0,
                               store_dlq_in_mongo=False)
        except Exception as e:  # noqa: BLE001 - keep the API up even if Kafka is down; retry
            log.warning("stream consumer stopped (%s); restarting in 3 s", e)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), 3)


def _plan_sig(plan: dict[str, Any] | None) -> str:
    if not plan:
        return ""
    raw = json.dumps([(s["step_no"], s["status"], s.get("note")) for s in plan["steps"]] + [len(plan["revisions"])])
    return hashlib.sha1(raw.encode()).hexdigest()


def _status_data(t: dict[str, Any]) -> dict[str, Any]:
    return {"status": t["status"], "missing_agents": t.get("missing_agents", []),
            "deadline_at": iso_z(t["deadline_at"]) if t.get("deadline_at") else None,
            "failure": t.get("failure"), "parsed_request": t.get("parsed_request") or None,
            "disagreement": t.get("disagreement"), "candidates": t.get("candidates")}


async def stream(ws: WebSocket, task_id: str, token: str | None) -> None:
    await ws.accept()
    try:
        if not token:
            raise ApiError(401, "UNAUTHENTICATED", "Missing token")
        actor = decode_token(token)
        task = await dal.get_task(task_id)
        if task is None or (actor.role == "guest" and task["guest_id"] != actor.id):
            await ws.close(code=4404 if task is None else 4403)
            return
    except ApiError:
        await ws.close(code=4401)
        return

    q: asyncio.Queue = asyncio.Queue()
    _subscribers.setdefault(task_id, set()).add(q)
    sent: set[str] = set()
    last_status = last_plan = None
    last_seen = None

    async def send(f: dict[str, Any]) -> None:
        key = f"{f['event_id']}:{f['type']}"
        if key in sent:
            return
        sent.add(key)
        stats["frames_pushed"] += 1
        await ws.send_text(json.dumps(f, default=_json_default, separators=(",", ":")))

    async def poll() -> None:
        nonlocal last_status, last_plan, last_seen
        t = await dal.get_task(task_id)
        if t is None:
            return
        sig = (t["status"], tuple(t.get("missing_agents", [])), bool(t.get("parsed_request")))
        if sig != last_status:
            last_status = sig
            await send(_frame("status", _status_data(t), f"status:{t['status']}:{len(sent)}"))
        plan = await dal.get_plan(t["plan_id"])
        ps = _plan_sig(plan)
        if ps and ps != last_plan:
            last_plan = ps
            await send(_frame("plan", plan, f"plan:{ps}"))
        for m in await dal.debate_messages(t["trace_id"], after=last_seen):
            last_seen = m["created_at"]
            for f in frames_from_message(m):
                await send(f)
        if t.get("result"):
            await send(_frame("result", {**t["result"], "approval": t.get("approval") or None}, f"result:{task_id}"))

    try:
        await poll()
        last_poll = asyncio.get_running_loop().time()
        while True:
            try:
                f = await asyncio.wait_for(q.get(), timeout=0.5)
                await send(f)
            except TimeoutError:
                pass
            now = asyncio.get_running_loop().time()
            if now - last_poll >= 0.5:  # status/plan keep up even during a burst of Kafka frames
                await poll()
                last_poll = now
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        _subscribers.get(task_id, set()).discard(q)
        if not _subscribers.get(task_id):
            _subscribers.pop(task_id, None)
