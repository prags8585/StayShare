"""Test setup for user-service.

Tests marked with the `db` fixture talk to the real MySQL from `docker compose up` (host port 13306) and are
skipped when it is not reachable, so `make test` still works without Docker.
"""

import asyncio
import os

# Must happen before the app builds its settings.
os.environ.update(MYSQL_URL="mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare",
                  MONGO_URL="mongodb://localhost:27027", REDIS_URL="redis://localhost:16379/0",
                  STAYSHARE_CONSUMERS="off", JWT_SECRET="dev-secret-change-me")

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import events  # noqa: E402
from app.main import app  # noqa: E402
from stayshare_common.db import close_all, get_mysql_sessionmaker  # noqa: E402
from stayshare_common.tracing import set_trace_sink  # noqa: E402


@pytest.fixture(autouse=True)
async def _isolate():
    async def sink(doc):
        pass

    set_trace_sink(sink)
    yield
    set_trace_sink(None)
    await close_all()  # engines are bound to this test's event loop


@pytest.fixture
async def db():
    """Real MySQL, or skip. Deletes the throw-away `t-*@test.dev` accounts afterwards."""
    try:
        async with get_mysql_sessionmaker()() as s:
            await asyncio.wait_for(s.execute(text("SELECT 1")), 3)
    except Exception:  # noqa: BLE001
        pytest.skip("MySQL not reachable on localhost:13306 (run `docker compose up -d` and seed)")
    yield get_mysql_sessionmaker()
    async with get_mysql_sessionmaker()() as s:
        await s.execute(text("DELETE FROM processed_events WHERE consumer_group='user-counters' "
                             "AND idempotency_key LIKE :p"), {"p": "%:t-%"})
        await s.execute(text("DELETE FROM guests WHERE email LIKE 't-%@test.dev'"))
        await s.execute(text("DELETE FROM hosts WHERE email LIKE 't-%@test.dev'"))
        await s.commit()


@pytest.fixture(autouse=True)
def published(monkeypatch):
    """Record events instead of sending them to Kafka (autouse: a test must never open a real producer)."""
    sent = []

    async def fake_publish(env, key):
        sent.append((env, key))

    monkeypatch.setattr(events, "publish", fake_publish)
    return sent


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
