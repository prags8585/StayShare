"""Test setup for analytics-service.

Uses the REAL MySQL (seeded) and Mongo from `docker compose up` (host ports 13306 / 27027) and Kafka on 9094 for
consumer lag; skipped when they are down. Kafka publishing is replaced by a recorder. Anything the tests insert is
tagged 'ztest-ana' and removed afterwards.
"""

import asyncio
import os

os.environ.update(
    MYSQL_URL="mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare",
    MONGO_URL="mongodb://localhost:27027", KAFKA_BOOTSTRAP="localhost:9094", JWT_SECRET="dev-secret-change-me",
    TRACING_ENABLED="false",
)

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import service  # noqa: E402
from app.main import app  # noqa: E402
from stayshare_common.auth import create_token  # noqa: E402
from stayshare_common.db import close_all, get_mongo_db, get_mysql_sessionmaker  # noqa: E402


class Recorder:
    def __init__(self):
        self.sent = []

    async def publish(self, env, key=None):
        self.sent.append(env)


@pytest.fixture(autouse=True)
async def _isolate():
    yield
    await close_all()


@pytest.fixture
async def live(monkeypatch):
    try:
        async with get_mysql_sessionmaker()() as s:
            await asyncio.wait_for(s.execute(text("SELECT 1")), 3)
        await asyncio.wait_for(get_mongo_db().command("ping"), 3)
    except Exception:  # noqa: BLE001
        pytest.skip("docker compose stack not reachable (MySQL 13306 / Mongo 27027)")
    rec = Recorder()

    async def fake_producer():
        return rec

    monkeypatch.setattr(service, "producer", fake_producer)
    async with get_mysql_sessionmaker()() as s:
        guest = (await s.execute(text("SELECT guest_id FROM guests ORDER BY email LIMIT 1"))).scalar()
        host = (await s.execute(text(
            "SELECT h.host_id FROM hosts h JOIN properties p ON p.host_id = h.host_id GROUP BY h.host_id "
            "ORDER BY COUNT(*) DESC LIMIT 1"))).scalar()
    yield {"recorder": rec, "guest": guest, "host": host}
    await get_mongo_db().traces.delete_many({"trace_id": {"$regex": "^ztest-ana"}})
    await get_mongo_db().event_log.delete_many({"trace_id": {"$regex": "^ztest-ana"}})


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


def auth(role: str, ident: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(f'{role}:{ident}', role)}"}
