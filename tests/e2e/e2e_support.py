"""Helpers for the booking end-to-end tests: they talk to the REAL stack (gateway :8080, Kafka :9094, MySQL :13306,
the booking-worker containers). Run with `make itest` after `make up && make seed`. Skipped when the stack is down.

Everything the tests create is tagged and removed again: guests `ztest-e2e-*@test.dev`, property title 'ZE2E ...',
idempotency keys 'ze2e-*'.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pymongo
import pymysql
import pytest

GATEWAY = "http://localhost:8080"
REPO = Path(__file__).resolve().parents[2]
PASSWORD = "password123"


def future(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def mysql():
    return pymysql.connect(host="localhost", port=13306, user="stayshare", password="stayshare",
                           database="stayshare", autocommit=True)


def query(sql: str, *args) -> list[tuple]:
    db = mysql()
    try:
        cur = db.cursor()
        cur.execute(sql, args)
        return list(cur.fetchall()) if cur.description else []
    finally:
        db.close()


def require_stack() -> None:
    try:
        assert httpx.get(f"{GATEWAY}/health", timeout=3).status_code in (200, 404)
        assert httpx.get("http://localhost:8003/health", timeout=3).status_code == 200
        query("SELECT 1")
    except Exception:  # noqa: BLE001
        pytest.skip("stack is not up (run `docker compose up -d --build --wait` and seed)")


def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "compose", *args], cwd=REPO, capture_output=True, text=True, check=check)


def docker(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], cwd=REPO, capture_output=True, text=True, check=check)


class Scenario:
    """A host with one fresh property and N fresh guests, all created through the public API."""

    def __init__(self, n_guests: int, capacity: int = 6):
        self.n, self.capacity = n_guests, capacity
        self.guests: list[dict[str, Any]] = []
        self.host_token = ""
        self.property_id = ""

    async def setup(self) -> Scenario:
        async with httpx.AsyncClient(base_url=GATEWAY, timeout=60) as c:
            login = await c.post("/auth/login", json={"email": "host1@stayshare.dev", "password": PASSWORD,
                                                      "role": "host"})
            self.host_token = login.json()["access_token"]
            p = await c.post("/properties/create", headers={"Authorization": f"Bearer {self.host_token}"}, json={
                "title": f"ZE2E booking test {uuid.uuid4().hex[:6]}", "property_type": "HOUSE", "city": "San Jose",
                "capacity": self.capacity, "nightly_price": 100, "cleaning_fee": 20})
            assert p.status_code == 201, p.text
            self.property_id = p.json()["property_id"]

            async def make(i: int) -> dict[str, Any]:
                email = f"ztest-e2e-{uuid.uuid4().hex[:10]}@test.dev"
                g = await c.post("/guests/create", json={"first_name": f"E2E{i}", "last_name": "Guest",
                                                         "email": email, "password": PASSWORD})
                assert g.status_code == 201, g.text
                t = await c.post("/auth/login", json={"email": email, "password": PASSWORD, "role": "guest"})
                return {"id": g.json()["guest_id"], "token": t.json()["access_token"]}

            self.guests = list(await asyncio.gather(*[make(i) for i in range(self.n)]))
        return self

    def cleanup(self) -> None:
        db = mysql()
        cur = db.cursor()
        pid = self.property_id
        if pid:
            cur.execute("DELETE FROM reservation_status_history WHERE reservation_id IN "
                        "(SELECT reservation_id FROM reservations WHERE property_id=%s)", (pid,))
            cur.execute("DELETE FROM reservations WHERE property_id=%s", (pid,))
            cur.execute("DELETE FROM availability_blocks WHERE property_id=%s", (pid,))
            cur.execute("DELETE FROM property_amenities WHERE property_id=%s", (pid,))
            cur.execute("DELETE FROM properties WHERE property_id=%s", (pid,))
        cur.execute("DELETE FROM processed_events WHERE idempotency_key LIKE 'ze2e-%'")
        cur.execute("DELETE FROM http_idempotency WHERE idempotency_key LIKE 'ze2e-%'")
        cur.execute("DELETE FROM guests WHERE email LIKE 'ztest-e2e-%@test.dev'")
        db.close()
        if pid:  # the Mongo search copy made by property-search-sync must go too, or search parity tests see an orphan
            pymongo.MongoClient("mongodb://localhost:27027")["stayshare"].property_search.delete_one(
                {"property_id": pid})

    def reservations(self) -> list[tuple]:
        return query("SELECT reservation_id, guest_id, status, check_in, check_out, trace_id FROM reservations "
                     "WHERE property_id=%s ORDER BY booking_datetime", self.property_id)

    def wait_for(self, count: int, timeout: float = 45.0) -> list[tuple]:
        end = time.time() + timeout
        while time.time() < end:
            rows = self.reservations()
            if len(rows) >= count:
                return rows
            time.sleep(0.5)
        return self.reservations()


async def request_booking(c: httpx.AsyncClient, guest: dict, pid: str, ci: str, co: str, key: str):
    return await c.post("/bookings/request", headers={"Authorization": f"Bearer {guest['token']}",
                                                      "Idempotency-Key": key},
                        json={"property_id": pid, "check_in": ci, "check_out": co, "guest_count": 2})


def kafka_lag(group: str = "booking-worker") -> int:
    """Total lag of a consumer group, read with Kafka's own CLI inside the broker container."""
    r = compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server",
                "localhost:9092", "--describe", "--group", group, check=False)
    lag = 0
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[0] == group and parts[5].isdigit():
            lag += int(parts[5])
    return lag


async def events_on(topic: str, predicate, timeout_s: float = 20.0) -> list[dict]:
    """Read `topic` from the beginning (own throw-away consumer group) and return envelopes matching predicate."""
    from aiokafka import AIOKafkaConsumer
    consumer = AIOKafkaConsumer(topic, bootstrap_servers="localhost:9094", group_id=None, auto_offset_reset="earliest",
                                enable_auto_commit=False)
    await consumer.start()
    found: list[dict] = []
    try:
        end = time.time() + timeout_s
        while time.time() < end:
            batch = await consumer.getmany(timeout_ms=1000)
            for msgs in batch.values():
                for m in msgs:
                    env = json.loads(m.value)
                    if predicate(env):
                        found.append(env)
            if found and time.time() > end - timeout_s + 3:
                break
    finally:
        await consumer.stop()
    return found
