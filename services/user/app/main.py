"""user-service (owner B, Phase 2 in main.md). Gateway paths: /auth, /guests, /hosts. Storage: MySQL guests, hosts.

Also runs the `user-counters` Kafka consumer in the same process (lifespan below).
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
        tasks.append(asyncio.create_task(events.supervise("user-counters", events.run_user_counters, stop)))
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


app = create_service_app("user-service", [router], lifespan=lifespan)
