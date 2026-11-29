"""ai-service (owner E, Phase 5 in main.md). Gateway paths: /ai. Storage: Mongo ai_* collections, debate_messages.

On start-up it seeds the v1 agent versions, opens the Kafka producer and starts the stream consumer
(group ai-service-stream-<hostname>) that feeds WS /ai/tasks/{task_id}/stream.
"""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from app import dal
from app.agents import base
from app.api import stream
from app.api.routes import router
from stayshare_common.app import create_service_app

log = logging.getLogger("ai-service")


@asynccontextmanager
async def lifespan(_app):
    stop = asyncio.Event()
    try:
        await dal.ensure_default_versions()
    except Exception as e:  # noqa: BLE001 - Mongo may still be starting; agents fall back to v1 defaults
        log.warning("could not seed agent versions: %s", e)
    try:
        await base.producer()  # start Kafka before the first request, not during it
    except Exception as e:  # noqa: BLE001 - requests will retry the start and answer 503 meanwhile
        log.warning("kafka producer not started yet: %s", e)
    consumer = asyncio.create_task(stream.run_stream_consumer(stop))
    try:
        yield
    finally:
        stop.set()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(consumer, 10)
        await base.close()


app = create_service_app("ai-service", [router], lifespan=lifespan)
