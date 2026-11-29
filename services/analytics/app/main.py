"""analytics-service (owner A, Phase 6 in main.md).

Gateway paths: /events, /analytics. Reads everything (MySQL + Mongo event_log, traces, AI collections) and only
writes Kafka (property.viewed, ui.metrics via /events/ingest). analytics-worker stores every event in event_log.
"""

import contextlib
import logging
from contextlib import asynccontextmanager

from app import service
from app.api.routes import router
from stayshare_common.app import create_service_app

log = logging.getLogger("analytics-service")


@asynccontextmanager
async def lifespan(_app):
    try:
        await service.producer()
    except Exception as e:  # noqa: BLE001 - /events/ingest retries the start and answers 503 meanwhile
        log.warning("kafka producer not started yet: %s", e)
    try:
        yield
    finally:
        if service._producer is not None:
            with contextlib.suppress(Exception):
                await service._producer.stop()


app = create_service_app("analytics-service", [router], lifespan=lifespan)
