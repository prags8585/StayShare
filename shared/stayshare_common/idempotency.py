"""Idempotency for Kafka consumers and HTTP writes (main.md Sections 6.2 and 8.1).

Consumers: `seen()` before handling, `mark()` inside the same DB transaction as the handler's write
(pass `session=`), so "write happened" and "event recorded" commit together.

HTTP: `HttpIdempotency.replay_or_none()` returns the stored response for a repeated
Idempotency-Key, raises 409 DUPLICATE_REQUEST if the same key arrives with a different body.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .errors import ApiError
from .timeutil import utcnow


class ConsumerIdempotency(Protocol):
    async def seen(self, group: str, key: str) -> bool: ...

    async def mark(self, group: str, key: str, event_id: str, result: str = "OK", session: Any = None) -> None: ...


class MySQLIdempotency:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]):
        self._sm = sessionmaker

    async def seen(self, group: str, key: str) -> bool:
        async with self._sm() as s:
            row = await s.execute(text("SELECT 1 FROM processed_events WHERE consumer_group=:g AND idempotency_key=:k"),
                                  {"g": group, "k": key})
            return row.first() is not None

    async def result_of(self, group: str, key: str, session: AsyncSession | None = None) -> str | None:
        q = text("SELECT result FROM processed_events WHERE consumer_group=:g AND idempotency_key=:k")
        if session is not None:
            row = (await session.execute(q, {"g": group, "k": key})).first()
        else:
            async with self._sm() as s:
                row = (await s.execute(q, {"g": group, "k": key})).first()
        return row[0] if row else None

    async def mark(self, group: str, key: str, event_id: str, result: str = "OK",
                   session: AsyncSession | None = None) -> None:
        q = text("INSERT IGNORE INTO processed_events (consumer_group, idempotency_key, event_id, result) "
                 "VALUES (:g, :k, :e, :r)")
        params = {"g": group, "k": key, "e": event_id, "r": result[:32]}
        if session is not None:  # caller commits together with its own write
            await session.execute(q, params)
            return
        async with self._sm() as s:
            await s.execute(q, params)
            await s.commit()


class MongoIdempotency:
    def __init__(self, db):
        self._col = db.processed_events

    async def seen(self, group: str, key: str) -> bool:
        return await self._col.find_one({"consumer_group": group, "idempotency_key": key}, {"_id": 1}) is not None

    async def mark(self, group: str, key: str, event_id: str, result: str = "OK", session: Any = None) -> None:
        await self._col.update_one(
            {"consumer_group": group, "idempotency_key": key},
            {"$setOnInsert": {"event_id": event_id, "result": result, "processed_at": utcnow()}},
            upsert=True, session=session)


class MemoryIdempotency:
    """For unit tests."""

    def __init__(self):
        self.rows: dict[tuple[str, str], str] = {}

    async def seen(self, group: str, key: str) -> bool:
        return (group, key) in self.rows

    async def mark(self, group: str, key: str, event_id: str, result: str = "OK", session: Any = None) -> None:
        self.rows.setdefault((group, key), result)


def request_hash(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


class HttpIdempotency:
    """MySQL-backed (`http_idempotency` table). Mongo services: use MongoHttpIdempotency."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]):
        self._sm = sessionmaker

    async def replay_or_none(self, endpoint: str, key: str, body: Any) -> tuple[int, Any] | None:
        async with self._sm() as s:
            row = (await s.execute(text(
                "SELECT request_hash, response_status, response_body FROM http_idempotency "
                "WHERE endpoint=:e AND idempotency_key=:k"), {"e": endpoint, "k": key})).first()
        if row is None:
            return None
        if row[0] != request_hash(body):
            raise ApiError(409, "DUPLICATE_REQUEST", "Idempotency-Key was already used with a different request")
        stored = row[2]
        return row[1], json.loads(stored) if isinstance(stored, str) else stored

    async def save(self, endpoint: str, key: str, actor_id: str, body: Any, status: int, response: Any,
                   session: AsyncSession | None = None) -> None:
        q = text("INSERT IGNORE INTO http_idempotency (endpoint, idempotency_key, actor_id, request_hash, "
                 "response_status, response_body) VALUES (:e, :k, :a, :h, :s, :b)")
        params = {"e": endpoint, "k": key, "a": actor_id, "h": request_hash(body), "s": status,
                  "b": json.dumps(response, default=str)}
        if session is not None:
            await session.execute(q, params)
            return
        async with self._sm() as s:
            await s.execute(q, params)
            await s.commit()


class MongoHttpIdempotency:
    def __init__(self, db):
        self._col = db.http_idempotency

    async def replay_or_none(self, endpoint: str, key: str, body: Any) -> tuple[int, Any] | None:
        doc = await self._col.find_one({"endpoint": endpoint, "idempotency_key": key})
        if doc is None:
            return None
        if doc["request_hash"] != request_hash(body):
            raise ApiError(409, "DUPLICATE_REQUEST", "Idempotency-Key was already used with a different request")
        return doc["response_status"], doc["response_body"]

    async def save(self, endpoint: str, key: str, actor_id: str, body: Any, status: int, response: Any,
                   session: Any = None) -> None:
        await self._col.update_one(
            {"endpoint": endpoint, "idempotency_key": key},
            {"$setOnInsert": {"actor_id": actor_id, "request_hash": request_hash(body), "response_status": status,
                              "response_body": json.loads(json.dumps(response, default=str)),
                              "created_datetime": utcnow()}},
            upsert=True, session=session)
