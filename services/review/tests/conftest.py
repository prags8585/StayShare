"""Test setup for review-service.

Uses the REAL MySQL (reservations, read by the service; the tests insert throw-away ones) and Mongo (reviews) from
`docker compose up` (host ports 13306 / 27027); skipped when they are down. Kafka is replaced by a recorder.
Everything the tests create is tagged 'ztest-rev' and removed afterwards.
"""

import asyncio
import os
import uuid
from datetime import date, timedelta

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


def auth(role: str, uid: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + create_token(f"{role}:{uid}", role)}  # type: ignore[arg-type]


class World:
    def __init__(self, host_id: str, property_id: str, guest_id: str, other_guest_id: str):
        self.host_id, self.property_id, self.guest_id, self.other_guest_id = (
            host_id,
            property_id,
            guest_id,
            other_guest_id,
        )
        self.guest, self.other_guest, self.host = (
            auth("guest", guest_id),
            auth("guest", other_guest_id),
            auth("host", host_id),
        )
        self.other_host = auth("host", str(uuid.uuid4()))

    async def reservation(
        self, status: str = "COMPLETED", ended_days_ago: int = 10, guest_id: str | None = None
    ) -> str:
        rid = str(uuid.uuid4())
        ci = date.today() - timedelta(days=ended_days_ago + 3)
        co = ci + timedelta(days=3)
        async with get_mysql_sessionmaker()() as s:
            await s.execute(
                text(
                    "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, "
                    "guest_count, nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, "
                    "trace_id) VALUES (:r, :p, :g, :h, :ci, :co, 1, 100, 10, 340, '{}', :st, :k, :t)"
                ),
                {
                    "r": rid,
                    "p": self.property_id,
                    "g": guest_id or self.guest_id,
                    "h": self.host_id,
                    "ci": ci,
                    "co": co,
                    "st": status,
                    "k": "ztest-rev-" + rid,
                    "t": str(uuid.uuid4()),
                },
            )
            await s.commit()
        return rid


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
    guests = [str(uuid.uuid4()) for _ in range(2)]
    async with get_mysql_sessionmaker()() as s:
        for i, g in enumerate(guests):
            await s.execute(
                text(
                    "INSERT INTO guests (guest_id, first_name, last_name, email, password_hash) "
                    "VALUES (:g, 'Rev', :n, :e, 'x')"
                ),
                {"g": g, "n": f"Tester{i}", "e": f"ztest-rev-{g[:8]}@test.dev"},
            )
        await s.commit()
    yield World(row[1], row[0], guests[0], guests[1])
    await get_mongo_db().reviews.delete_many({"guest_id": {"$in": guests}})
    await get_mongo_db().http_idempotency.delete_many({"idempotency_key": {"$regex": "^ztest-rev"}})
    async with get_mysql_sessionmaker()() as s:
        await s.execute(text("DELETE FROM reservations WHERE idempotency_key LIKE 'ztest-rev-%'"))
        await s.execute(text("DELETE FROM guests WHERE email LIKE 'ztest-rev-%@test.dev'"))
        await s.commit()


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
