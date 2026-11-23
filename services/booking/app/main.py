"""booking-service (owner C, Phase 3 in main.md).

Gateway paths: /bookings. Storage: MySQL reservations, reservation_status_history, http_idempotency.
The Kafka consumer (decides PENDING or REJECTED) is a separate process: `python -m app.worker`.
"""

from contextlib import asynccontextmanager

from app import events
from app.api.routes import router
from stayshare_common.app import create_service_app


@asynccontextmanager
async def lifespan(app):
    yield
    await events.close_producer()


app = create_service_app("booking-service", [router], lifespan=lifespan)
