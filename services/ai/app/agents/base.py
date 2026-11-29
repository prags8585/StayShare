"""Shared plumbing for every agent process: one producer, safe publish, debate-message storage."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app import dal
from app.harness.safety import publish_allowed
from stayshare_common.envelope import Envelope, make_event
from stayshare_common.kafka import EventProducer

log = logging.getLogger("ai.agent")

_producer: EventProducer | None = None
_lock = asyncio.Lock()

# topic -> (round label, kind) used when the publishing agent stores its own message in debate_messages
STORED_AS = {
    "debate.round.0": ("0", "OPINION"),
    "debate.round.1": ("1", "CHALLENGE"),
    "debate.round.2": ("2", "VOTE"),
    "debate.verdict": ("verdict", "VERDICT"),
    "debate.explanation": ("explanation", "EXPLANATION"),
}


async def producer() -> EventProducer:
    """One started producer per process. The lock matters: without it, concurrent requests saw a producer that was
    created but not started yet (found by the 3-concurrent-debates test)."""
    global _producer
    if _producer is not None:
        return _producer
    async with _lock:
        if _producer is None:
            p = EventProducer()
            await p.start()
            _producer = p  # publish only once started
    return _producer


async def close() -> None:
    global _producer
    if _producer is not None:
        await _producer.stop()
        _producer = None


async def publish(agent: str, topic: str, task_id: str, trace_id: str, payload: dict[str, Any],
                  idempotency_key: str | None = None) -> Envelope:
    """Publish one agent message (safety-checked) and, for debate topics, store it with the same event_id."""
    publish_allowed(agent, topic)
    env = make_event(topic, "ai_task", task_id, payload, actor_id=f"service:ai-{agent}", trace_id=trace_id,
                     idempotency_key=idempotency_key or f"{topic}:{task_id}:{agent}")
    if topic in STORED_AS:
        round_, kind = STORED_AS[topic]
        await dal.save_debate_message(trace_id=trace_id, task_id=task_id, round_=round_, agent=agent, kind=kind,
                                      payload=payload, event_id=env.event_id)
    await (await producer()).publish(env)  # key = trace_id (main.md 6.3): one debate stays on one partition
    log.info("%s published %s for task %s", agent, topic, task_id)
    return env


FINISHED = {"AWAITING_APPROVAL", "APPROVED", "EDITED", "REJECTED", "FAILED", "TIMED_OUT"}


async def stale(task_id: str, alive_in: set[str] | None = None) -> str | None:
    """Load shedding: the reason to skip work for a task that is already over (or not in a state that needs it).

    Found by the 100-user test: after a burst, Kafka still held requests whose tasks had already timed out, and the
    parser kept spending ~10 s LLM calls on them, starving every new request. Checking first costs one Mongo read.
    """
    t = await dal.db().ai_tasks.find_one({"task_id": task_id}, {"_id": 0, "status": 1})
    if t is None:
        return None  # unknown here (tests, replays): do the work
    if t["status"] in FINISHED:
        return f"task already {t['status']}"
    if alive_in is not None and t["status"] not in alive_in:
        return f"task is {t['status']}"
    return None
