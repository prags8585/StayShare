"""Test setup for booking-service and booking-worker.

Most tests use the REAL MySQL (and Redis) from `docker compose up` (host ports 13306 / 16379): the whole point of
Phase 3 is row locks and transactions. They are skipped when the stack is not up. Kafka is replaced by a recorder.
Every row the tests create is tagged (titles 'ZTEST ...', idempotency keys 'ztest-...') and removed afterwards.
"""

import asyncio
import os
from datetime import date, timedelta

# Must happen before the app builds its settings.
os.environ.update(MYSQL_URL="mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare",
                  MONGO_URL="mongodb://localhost:27027", REDIS_URL="redis://localhost:16379/0",
                  JWT_SECRET="dev-secret-change-me")
os.environ.pop("CRASH_AFTER_COMMIT", None)
os.environ.pop("CRASH_BEFORE_COMMIT", None)

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import events  # noqa: E402
from app.main import app  # noqa: E402
from stayshare_common.auth import create_token  # noqa: E402
from stayshare_common.db import close_all, get_mysql_sessionmaker, get_redis  # noqa: E402
from stayshare_common.envelope import make_event  # noqa: E402
from stayshare_common.ids import new_id  # noqa: E402
from stayshare_common.tracing import set_trace_sink  # noqa: E402


def future(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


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
    try:
        async with get_mysql_sessionmaker()() as s:
            await asyncio.wait_for(s.execute(text("SELECT 1")), 3)
        await asyncio.wait_for(get_redis().ping(), 3)
    except Exception:  # noqa: BLE001
        pytest.skip("docker compose stack not reachable (MySQL 13306 / Redis 16379)")
    yield get_mysql_sessionmaker()
    async with get_mysql_sessionmaker()() as s:
        ids = "(SELECT property_id FROM properties WHERE title LIKE 'ZTEST %')"
        rids = f"(SELECT reservation_id FROM reservations WHERE property_id IN {ids})"
        await s.execute(text(f"DELETE FROM reservation_status_history WHERE reservation_id IN {rids}"))
        await s.execute(text(f"DELETE FROM reservations WHERE property_id IN {ids}"))
        await s.execute(text(f"DELETE FROM availability_blocks WHERE property_id IN {ids}"))
        await s.execute(text(f"DELETE FROM property_amenities WHERE property_id IN {ids}"))
        await s.execute(text("DELETE FROM properties WHERE title LIKE 'ZTEST %'"))
        await s.execute(text("DELETE FROM guests WHERE email LIKE 'ztest-%@test.dev'"))
        await s.execute(text("DELETE FROM hosts WHERE email LIKE 'ztest-%@test.dev'"))
        await s.execute(text("DELETE FROM processed_events WHERE idempotency_key LIKE 'ztest-%'"))
        await s.execute(text("DELETE FROM http_idempotency WHERE idempotency_key LIKE 'ztest-%'"))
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


def key() -> str:
    return f"ztest-{new_id()}"


class World:
    """Throw-away host, property and guests, created straight in MySQL."""

    def __init__(self, sm):
        self.sm = sm

    async def host(self) -> dict:
        hid = new_id()
        async with self.sm() as s:
            await s.execute(text("INSERT INTO hosts (host_id, name, email, password_hash, host_since) "
                                 "VALUES (:i, 'ZTEST host', :e, 'x', CURDATE())"),
                            {"i": hid, "e": f"ztest-{hid[:8]}@test.dev"})
            await s.commit()
        return {"id": hid, "h": {"Authorization": "Bearer " + create_token(f"host:{hid}", "host")}}

    async def guest(self) -> dict:
        gid = new_id()
        async with self.sm() as s:
            await s.execute(text("INSERT INTO guests (guest_id, first_name, last_name, email, password_hash) "
                                 "VALUES (:i, 'Zed', 'Guest', :e, 'x')"),
                            {"i": gid, "e": f"ztest-{gid[:8]}@test.dev"})
            await s.commit()
        return {"id": gid, "h": {"Authorization": "Bearer " + create_token(f"guest:{gid}", "guest")}}

    async def guests(self, n: int) -> list[dict]:
        return [await self.guest() for _ in range(n)]

    async def property(self, host: dict, capacity: int = 4, price: float = 100.0, cleaning: float = 20.0,
                       status: str = "ACTIVE") -> str:
        pid = new_id()
        async with self.sm() as s:
            await s.execute(text(
                "INSERT INTO properties (property_id, host_id, title, property_type, city, capacity, nightly_price, "
                "cleaning_fee, status) VALUES (:p, :h, 'ZTEST booking home', 'HOUSE', 'San Jose', :c, :n, :f, :s)"),
                {"p": pid, "h": host["id"], "c": capacity, "n": price, "f": cleaning, "s": status})
            await s.commit()
        return pid

    async def block(self, pid: str, start: str, end: str) -> None:
        async with self.sm() as s:
            await s.execute(text(
                "INSERT INTO availability_blocks (availability_id, property_id, start_date, end_date, status) "
                "VALUES (:a, :p, :s, :e, 'BLOCKED')"), {"a": new_id(), "p": pid, "s": start, "e": end})
            await s.commit()

    async def rows(self, pid: str) -> list[dict]:
        async with self.sm() as s:
            r = await s.execute(text("SELECT reservation_id, guest_id, status, check_in, check_out, version "
                                     "FROM reservations WHERE property_id=:p ORDER BY booking_datetime"), {"p": pid})
            return [dict(x._mapping) for x in r]

    async def sql(self, query: str, **params):
        async with self.sm() as s:
            r = await s.execute(text(query), params)
            await s.commit()
            return r.all() if r.returns_rows else None


@pytest.fixture
async def world(db):
    return World(db)


def requested_env(pid: str, guest: dict, ci: str, co: str, guests: int = 2, idem: str | None = None,
                  trace_id: str | None = None):
    """A booking.requested envelope exactly as the API publishes it (deterministic reservation id)."""
    from app import service
    k = idem or key()
    rid = service.reservation_id_for(k)
    return make_event("booking.requested", "reservation", rid,
                      {"reservation_id": rid, "property_id": pid, "guest_id": guest["id"], "check_in": ci,
                       "check_out": co, "guest_count": guests}, f"guest:{guest['id']}", trace_id=trace_id,
                      idempotency_key=k)
