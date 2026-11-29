"""Test setup for property-service.

Most tests use the REAL MySQL, Mongo and Redis from `docker compose up` (host ports 13306, 27027, 16379) because
the Phase 2 DoD is about real locks, real indexes and a real cache. They are skipped when the stack is not up, so
`make test` still passes without Docker. Every row the tests create is tagged and removed afterwards.
"""

import asyncio
import os

# Must happen before the app builds its settings.
os.environ.update(MYSQL_URL="mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare",
                  MONGO_URL="mongodb://localhost:27027", REDIS_URL="redis://localhost:16379/0",
                  STAYSHARE_CONSUMERS="off", JWT_SECRET="dev-secret-change-me")

import httpx  # noqa: E402
import pytest  # noqa: E402
from redis.asyncio import Redis  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import cache, events  # noqa: E402
from app.main import app  # noqa: E402
from stayshare_common import db as common_db  # noqa: E402
from stayshare_common.auth import create_token  # noqa: E402
from stayshare_common.db import close_all, get_mongo_db, get_mysql_sessionmaker  # noqa: E402
from stayshare_common.ids import new_id  # noqa: E402
from stayshare_common.tracing import set_trace_sink  # noqa: E402

PREFIX = "ZTEST "  # every throw-away title/name starts with this


@pytest.fixture(autouse=True)
async def _isolate():
    async def sink(doc):
        pass

    set_trace_sink(sink)
    cache.reset_state()  # circuit-breaker state is per process: never leak it between tests
    yield
    cache.reset_state()
    set_trace_sink(None)
    await close_all()  # engines are bound to this test's event loop


@pytest.fixture
async def db():
    """Real MySQL + Mongo + Redis, or skip. Cleans up the ZTEST rows afterwards."""
    try:
        async with get_mysql_sessionmaker()() as s:
            await asyncio.wait_for(s.execute(text("SELECT 1")), 3)
        await asyncio.wait_for(get_mongo_db().command("ping"), 3)
        await asyncio.wait_for(common_db.get_redis().ping(), 3)
    except Exception:  # noqa: BLE001
        pytest.skip("docker compose stack not reachable (MySQL 13306 / Mongo 27027 / Redis 16379)")
    yield get_mysql_sessionmaker()
    async with get_mysql_sessionmaker()() as s:
        ids = "(SELECT property_id FROM properties WHERE title LIKE 'ZTEST %')"
        await s.execute(text(f"DELETE FROM reservations WHERE property_id IN {ids}"))
        await s.execute(text(f"DELETE FROM availability_blocks WHERE property_id IN {ids}"))
        await s.execute(text(f"DELETE FROM saved_properties WHERE property_id IN {ids}"))
        await s.execute(text(f"DELETE FROM property_amenities WHERE property_id IN {ids}"))
        await s.execute(text("DELETE FROM properties WHERE title LIKE 'ZTEST %'"))
        await s.execute(text("DELETE FROM guests WHERE email LIKE 'ztest-%@test.dev'"))
        await s.execute(text("DELETE FROM hosts WHERE email LIKE 'ztest-%@test.dev'"))
        await s.commit()
    await get_mongo_db().property_search.delete_many({"title": {"$regex": "^ZTEST "}})
    await get_mongo_db().reviews.delete_many({"review_text": "ZTEST"})
    await get_mongo_db().processed_events.delete_many({"idempotency_key": {"$regex": "^ztest"}})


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


# ----------------------------------------------------------------------------- data helpers
class Actors:
    def __init__(self, sm):
        self.sm = sm

    async def host(self) -> dict:
        hid = new_id()
        async with self.sm() as s:
            await s.execute(text(
                "INSERT INTO hosts (host_id, name, email, password_hash, host_since) "
                "VALUES (:i, 'ZTEST host', :e, 'x', CURDATE())"), {"i": hid, "e": f"ztest-{hid[:8]}@test.dev"})
            await s.commit()
        return {"id": hid, "h": {"Authorization": "Bearer " + create_token(f"host:{hid}", "host")}}

    async def guest(self) -> dict:
        gid = new_id()
        async with self.sm() as s:
            await s.execute(text(
                "INSERT INTO guests (guest_id, first_name, last_name, email, password_hash) "
                "VALUES (:i, 'Z', 'Test', :e, 'x')"), {"i": gid, "e": f"ztest-{gid[:8]}@test.dev"})
            await s.commit()
        return {"id": gid, "h": {"Authorization": "Bearer " + create_token(f"guest:{gid}", "guest")}}

    async def reservation(self, pid: str, host_id: str, guest_id: str, ci: str, co: str, status: str) -> str:
        rid = new_id()
        async with self.sm() as s:
            await s.execute(text(
                "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, "
                "guest_count, nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, "
                "trace_id) VALUES (:r, :p, :g, :h, :ci, :co, 2, 100, 0, 200, '{}', :st, :k, :t)"),
                {"r": rid, "p": pid, "g": guest_id, "h": host_id, "ci": ci, "co": co, "st": status,
                 "k": f"ztest-{rid}", "t": new_id()})
            await s.commit()
        return rid


@pytest.fixture
async def actors(db):
    return Actors(db)


def make_body(**over) -> dict:
    body = {"title": PREFIX + "Cozy loft", "description": "Nice place", "property_type": "APARTMENT",
            "city": "San Jose", "neighborhood": "Downtown", "capacity": 4, "bedrooms": 2, "bathrooms": 1.5,
            "nightly_price": 150.0, "cleaning_fee": 30.0, "amenities": ["wifi", "kitchen"],
            "latitude": 37.33, "longitude": -121.89}
    return {**body, **over}


@pytest.fixture
async def redis_client():
    """Real Redis, or skip (like `db`): `make test` and CI run without the docker compose stack."""
    r = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    try:
        await asyncio.wait_for(r.ping(), 3)
    except Exception:  # noqa: BLE001
        await r.aclose()
        pytest.skip("Redis not reachable (16379): start the docker compose stack")
    yield r
    await r.aclose()
