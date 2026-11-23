"""property-service (owner B, Phase 2 in main.md).

Gateway paths: /properties. Storage: MySQL properties*, Mongo property_search, Redis.
Also runs the three Kafka consumers (property-search-sync, property-cache-invalidator, property-rating-updater)
inside this process (lifespan below).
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
        for group in events.CONSUMERS:
            tasks.append(asyncio.create_task(events.supervise(group, events.make_runner(group), stop)))
    try:
        yield
    finally:
        stop.set()
        for t in tasks:
            try:
                await asyncio.wait_for(t, timeout=10)
            except (TimeoutError, asyncio.CancelledError):
                t.cancel()
        await events.close_producer()


app = create_service_app("property-service", [router], lifespan=lifespan)
