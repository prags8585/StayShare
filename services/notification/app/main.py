"""notification-service (owner D, Phase 4 in main.md). Gateway paths: /ws. Storage: none (Kafka -> WebSocket).

Also runs the Kafka consumer in the same process (lifespan below): it feeds the in-memory WebSocket registry.
"""

import asyncio
from contextlib import asynccontextmanager

from app import events
from app.api.routes import router
from stayshare_common.app import create_service_app


@asynccontextmanager
async def lifespan(app):
    stop = asyncio.Event()
    tasks = []
    if events.consumers_enabled():
        events.remember_signals()
        tasks.append(asyncio.create_task(events.supervise("notification", events.run_notifications, stop)))
    try:
        yield
    finally:
        stop.set()
        for t in tasks:
            try:
                await asyncio.wait_for(t, timeout=10)
            except (TimeoutError, asyncio.CancelledError):
                t.cancel()


app = create_service_app("notification-service", [router], lifespan=lifespan)
