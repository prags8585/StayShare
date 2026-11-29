"""Entry point for every AI agent container (owner E, main.md Phase 5).

    python -m app.agents.run --agent parser|matcher|risk|fairness|explainer|chair

One process = one agent = one Kafka consumer group (ai-<agent>). Agents never call each other: each consumes only the
topics main.md 6.3 lists for it and publishes only to its own topics (harness/safety.py).
"""

from __future__ import annotations

import argparse
import asyncio

from app.agents import analysts, base, chair, explainer, parser
from stayshare_common.db import get_mongo_db
from stayshare_common.idempotency import MongoIdempotency
from stayshare_common.kafka import run_consumer
from stayshare_common.log import setup_logging
from stayshare_common.topics import Topics

AGENTS = ("parser", "matcher", "risk", "fairness", "explainer", "chair")

SUBSCRIPTIONS = {
    "parser": [Topics.AI_REQUESTS],
    "matcher": [Topics.AI_PARSED, Topics.DEBATE_ROUND_1],
    "risk": [Topics.AI_PARSED, Topics.DEBATE_ROUND_1],
    "fairness": [Topics.AI_PARSED, Topics.DEBATE_ROUND_1],
    "explainer": [Topics.DEBATE_VERDICT],
    "chair": [Topics.AI_REQUESTS, Topics.AI_PARSED, Topics.DEBATE_ROUND_0, Topics.DEBATE_ROUND_2,
              Topics.DEBATE_EXPLANATION, Topics.AI_APPROVALS],
}


def handler_for(agent: str):
    if agent == "parser":
        return parser.handle
    if agent == "explainer":
        return explainer.handle
    if agent == "chair":
        return chair.handle
    return analysts.handler(agent)


async def main(agent: str) -> None:
    setup_logging(f"ai-{agent}")
    stop = asyncio.Event()
    jobs = []
    if agent == "chair":
        jobs.append(asyncio.create_task(chair.deadline_loop(stop)))
    try:
        await run_consumer(SUBSCRIPTIONS[agent], f"ai-{agent}", handler_for(agent),
                           idempotency=MongoIdempotency(get_mongo_db()), stop_event=stop)
    finally:
        stop.set()
        for j in jobs:
            await j
        await base.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", required=True, choices=AGENTS)
    asyncio.run(main(ap.parse_args().agent))
