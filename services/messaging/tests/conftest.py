"""Test setup for messaging-service.

Uses the REAL MySQL (read-only lookups) and Mongo (threads, messages) from `docker compose up` (host ports
13306 / 27027); skipped when they are down. Kafka is replaced by a recorder. Each test gets two throw-away guests
('ztest-msg-...') and everything created for them is deleted afterwards.
"""

import asyncio
import os
import uuid

# Must happen before the app builds its settings.
os.environ.update(
    MYSQL_URL="mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare",
    MONGO_URL="mongodb://localhost:27027",
    REDIS_URL="redis://localhost:16379/0",
    JWT_SECRET="dev-secret-change-me",
)

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import events  # noqa: E402
from app.main import app  # noqa: E402
from stayshare_common.auth import create_token  # noqa: E402
from stayshare_common.db import close_all, get_mongo_db, get_mysql_sessionmaker  # noqa: E402
from stayshare_common.tracing import set_trace_sink  # noqa: E402


@pytest.fixture(autouse=True)
async def _isolate():
    async def sink(doc):
        pass

    set_trace_sink(sink)
    yield
    set_trace_sink(None)
    await close_all()  # engines are bound to this test's event loop


@pytest.fixture(autouse=True)
def published(monkeypatch):
    """Record events instead of sending them to Kafka (a test must never open a real producer)."""

    class Sent(list):
        fail = {"on": False}

    sent = Sent()
    fail = sent.fail

    async def fake_publish(env, key):
        if fail["on"]:
            raise RuntimeError("kafka down")
        sent.append((env, key))

    monkeypatch.setattr(events, "publish", fake_publish)
    return sent


class World:
    def __init__(self, host_id: str, property_id: str, guests: list[str]):
        self.host_id, self.property_id, self.guests = host_id, property_id, guests

    @staticmethod
    def auth(role: str, uid: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + create_token(f"{role}:{uid}", role)}  # type: ignore[arg-type]

    @property
    def host(self):
        return self.auth("host", self.host_id)

    def guest(self, i: int = 0):
        return self.auth("guest", self.guests[i])


@pytest.fixture
async def world():
    try:
        async with get_mysql_sessionmaker()() as s:
            row = (
                await asyncio.wait_for(
                    s.execute(text("SELECT property_id, host_id FROM properties WHERE status='ACTIVE' LIMIT 1")), 3
                )
            ).first()
            await asyncio.wait_for(get_mongo_db().command("ping"), 3)
    except Exception:  # noqa: BLE001
        pytest.skip("MySQL/Mongo not reachable on localhost (run `docker compose up -d` and seed)")
    if row is None:
        pytest.skip("database is not seeded")
    guests = [str(uuid.uuid4()) for _ in range(3)]
    async with get_mysql_sessionmaker()() as s:
        for i, g in enumerate(guests):
            await s.execute(
                text(
                    "INSERT INTO guests (guest_id, first_name, last_name, email, password_hash) "
                    "VALUES (:g, 'Msg', :n, :e, 'x')"
                ),
                {"g": g, "n": f"Tester{i}", "e": f"ztest-msg-{g[:8]}@test.dev"},
            )
        await s.commit()
    yield World(row[1], row[0], guests)
    db = get_mongo_db()
    ids = [d["thread_id"] async for d in db.message_threads.find({"participant_ids": {"$in": guests}})]
    await db.messages.delete_many({"thread_id": {"$in": ids}})
    await db.message_threads.delete_many({"thread_id": {"$in": ids}})
    async with get_mysql_sessionmaker()() as s:
        await s.execute(text("DELETE FROM guests WHERE email LIKE 'ztest-msg-%@test.dev'"))
        await s.commit()


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
