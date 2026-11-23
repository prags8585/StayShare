"""Test setup for notification-service.

The WebSocket tests start the real app with uvicorn on a free port, inside the test's own event loop, so a test can
call `hub.dispatch(event)` (what the Kafka consumer does) and watch a real `websockets` client receive the frame.
No Kafka is involved. Thread subscriptions read Mongo; those tests are skipped when it is down.
"""

import asyncio
import os
import socket

# Must happen before the app builds its settings.
os.environ.update(
    MYSQL_URL="mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare",
    MONGO_URL="mongodb://localhost:27027",
    REDIS_URL="redis://localhost:16379/0",
    STAYSHARE_CONSUMERS="off",
    JWT_SECRET="dev-secret-change-me",
)

import pytest  # noqa: E402
import uvicorn  # noqa: E402

from app.main import app  # noqa: E402
from app.service import Hub, Stats, hub  # noqa: E402
from stayshare_common.auth import create_token  # noqa: E402
from stayshare_common.db import close_all, get_mongo_db  # noqa: E402
from stayshare_common.envelope import make_event  # noqa: E402
from stayshare_common.ids import new_id  # noqa: E402
from stayshare_common.tracing import set_trace_sink  # noqa: E402


@pytest.fixture(autouse=True)
async def _isolate():
    async def sink(doc):
        pass

    set_trace_sink(sink)
    yield
    set_trace_sink(None)
    await close_all()


@pytest.fixture(autouse=True)
def _clean_hub():
    hub._by_channel.clear()
    hub._connections.clear()
    hub.stats.__dict__.update(Stats().__dict__)
    yield


def token(role: str, uid: str) -> str:
    return create_token(f"{role}:{uid}", role)  # type: ignore[arg-type]


def booking_event(kind: str, guest: str, host: str, prop: str, **extra):
    payload = {
        "reservation_id": new_id(),
        "property_id": prop,
        "guest_id": guest,
        "host_id": host,
        "check_in": "2027-03-01",
        "check_out": "2027-03-04",
        "guest_count": 2,
        "total_price": 500.0,
        "hold_expires_at": "2027-02-01T10:00:00.000Z",
        "from_status": "PENDING",
        "to_status": "CONFIRMED",
        **extra,
    }
    return make_event(f"booking.{kind}", "reservation", payload["reservation_id"], payload, "service:booking-worker")


def message_event(thread: str, sender: str, receiver: str, text: str = "hello", key: str | None = None):
    mid = new_id()
    payload = {
        "message_id": mid,
        "thread_id": thread,
        "sender_id": sender,
        "receiver_id": receiver,
        "preview": text,
        "sent_at": "2027-01-01T00:00:00.000Z",
    }
    return make_event("message.sent", "message", mid, payload, f"guest:{sender}", idempotency_key=key)


@pytest.fixture
async def server():
    """Run the real app on a free port. Yields the ws:// base URL."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on"))
    task = asyncio.create_task(srv.serve())
    for _ in range(100):
        if srv.started:
            break
        await asyncio.sleep(0.05)
    yield f"ws://127.0.0.1:{port}"
    srv.should_exit = True
    await asyncio.wait_for(task, 10)


@pytest.fixture
async def mongo():
    try:
        await asyncio.wait_for(get_mongo_db().command("ping"), 3)
    except Exception:  # noqa: BLE001
        pytest.skip("Mongo not reachable on localhost:27027")
    created: list[str] = []
    yield created
    await get_mongo_db().message_threads.delete_many({"thread_id": {"$in": created}})


__all__ = ["Hub"]
