"""messaging-service (owner D, Phase 4 in main.md).

Gateway paths: /threads, /messages. Storage: Mongo message_threads, messages (MySQL is read only).
"""

from contextlib import asynccontextmanager

from app import events
from app.api.routes import router
from stayshare_common.app import create_service_app


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        await events.close_producer()


app = create_service_app("messaging-service", [router], lifespan=lifespan)
