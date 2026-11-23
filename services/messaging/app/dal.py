"""Data access for messaging-service: ALL database access goes through here.

Writes: Mongo `message_threads` and `messages` only. MySQL (`properties`, `guests`, `hosts`, `reservations`) is
READ only, used to check who may talk to whom and to put names on the UI.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from sqlalchemy import text

from stayshare_common.db import get_mongo_db, get_mysql_sessionmaker
from stayshare_common.ids import new_id


def _now() -> datetime:
    n = datetime.now(UTC)
    return n.replace(microsecond=n.microsecond // 1000 * 1000)  # Mongo keeps milliseconds


def _clean(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    doc = dict(doc)
    doc.pop("_id", None)
    return doc


def pair_key(a: str, b: str, property_id: str) -> str:
    x, y = sorted((a, b))
    return f"{x}:{y}:{property_id}"


# ----------------------------------------------------------------------------- MySQL (read only)
async def property_basic(property_id: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (
            (
                await s.execute(
                    text("SELECT property_id, host_id, title, status FROM properties " "WHERE property_id=:p"),
                    {"p": property_id},
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


async def user_role(user_id: str) -> str | None:
    """'guest' or 'host' if the id belongs to a live account, else None."""
    async with get_mysql_sessionmaker()() as s:
        if (
            await s.execute(text("SELECT 1 FROM guests WHERE guest_id=:u AND deleted_at IS NULL"), {"u": user_id})
        ).first():
            return "guest"
        if (await s.execute(text("SELECT 1 FROM hosts WHERE host_id=:u"), {"u": user_id})).first():
            return "host"
    return None


async def reservation_parties(reservation_id: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (
            (
                await s.execute(
                    text(
                        "SELECT reservation_id, property_id, guest_id, host_id FROM reservations "
                        "WHERE reservation_id=:r"
                    ),
                    {"r": reservation_id},
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


async def names(user_ids: list[str]) -> dict[str, dict[str, str]]:
    """{user_id: {role, name}} for guests and hosts."""
    if not user_ids:
        return {}
    out: dict[str, dict[str, str]] = {}
    params = {f"u{i}": u for i, u in enumerate(user_ids)}
    marks = ", ".join(f":u{i}" for i in range(len(user_ids)))
    async with get_mysql_sessionmaker()() as s:
        for r in (
            await s.execute(
                text(
                    f"SELECT guest_id AS id, CONCAT(first_name, ' ', last_name) AS name "
                    f"FROM guests WHERE guest_id IN ({marks})"
                ),
                params,
            )
        ).mappings():
            out[r["id"]] = {"role": "guest", "name": r["name"]}
        for r in (
            await s.execute(text(f"SELECT host_id AS id, name FROM hosts WHERE host_id IN ({marks})"), params)
        ).mappings():
            out[r["id"]] = {"role": "host", "name": r["name"]}
    return out


async def property_titles(property_ids: list[str]) -> dict[str, str]:
    if not property_ids:
        return {}
    params = {f"p{i}": p for i, p in enumerate(property_ids)}
    marks = ", ".join(f":p{i}" for i in range(len(property_ids)))
    async with get_mysql_sessionmaker()() as s:
        rows = (
            await s.execute(text(f"SELECT property_id, title FROM properties WHERE property_id IN ({marks})"), params)
        ).all()
    return {r[0]: r[1] for r in rows}


# ----------------------------------------------------------------------------- threads
async def open_thread(property_id: str, a: str, b: str, reservation_id: str | None) -> dict[str, Any]:
    """Create the thread for this pair+property, or return the existing one (unique `pair_key`: race safe)."""
    col = get_mongo_db().message_threads
    key = pair_key(a, b, property_id)
    new = {
        "thread_id": new_id(),
        "property_id": property_id,
        "reservation_id": reservation_id,
        "participant_ids": sorted((a, b)),
        "pair_key": key,
        "created_datetime": _now(),
        "last_message_at": None,
        "last_message_preview": None,
    }
    try:
        doc = await col.find_one_and_update(
            {"pair_key": key}, {"$setOnInsert": new}, upsert=True, return_document=ReturnDocument.AFTER
        )
    except DuplicateKeyError:  # two opens raced; the other one won the insert
        doc = await col.find_one({"pair_key": key})
    # a thread opened without a reservation can be linked to one later, never the other way round
    if reservation_id and not doc.get("reservation_id"):
        await col.update_one(
            {"thread_id": doc["thread_id"], "reservation_id": None}, {"$set": {"reservation_id": reservation_id}}
        )
        doc["reservation_id"] = reservation_id
    return _clean(doc)  # type: ignore[return-value]


async def get_thread(thread_id: str) -> dict[str, Any] | None:
    return _clean(await get_mongo_db().message_threads.find_one({"thread_id": thread_id}))


async def threads_by_user(user_id: str, limit: int) -> list[dict[str, Any]]:
    cur = (
        get_mongo_db()
        .message_threads.find({"participant_ids": user_id})
        .sort([("last_message_at", -1), ("created_datetime", -1)])
        .limit(limit)
    )
    return [_clean(d) async for d in cur]  # type: ignore[misc]


async def unread_counts(user_id: str, thread_ids: list[str]) -> dict[str, int]:
    if not thread_ids:
        return {}
    pipeline = [
        {"$match": {"thread_id": {"$in": thread_ids}, "receiver_id": user_id, "delivery_status": {"$ne": "READ"}}},
        {"$group": {"_id": "$thread_id", "n": {"$sum": 1}}},
    ]
    return {d["_id"]: d["n"] async for d in get_mongo_db().messages.aggregate(pipeline)}


# ----------------------------------------------------------------------------- messages
async def list_messages(thread_id: str, before: datetime | None, limit: int) -> tuple[list[dict[str, Any]], bool]:
    q: dict[str, Any] = {"thread_id": thread_id}
    if before is not None:
        q["timestamp"] = {"$lt": before}
    cur = get_mongo_db().messages.find(q).sort([("timestamp", -1), ("_id", -1)]).limit(limit + 1)
    rows = [_clean(d) async for d in cur]
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return rows, has_more  # type: ignore[return-value]


async def insert_message(
    thread: dict[str, Any], sender_id: str, receiver_id: str, text_: str, idem_key: str, trace_id: str
) -> tuple[dict[str, Any], bool]:
    """Insert once per idempotency key. Returns (message, created); created=False means a replay."""
    db = get_mongo_db()
    msg = {
        "message_id": new_id(),
        "thread_id": thread["thread_id"],
        "sender_id": sender_id,
        "receiver_id": receiver_id,
        "timestamp": _now(),
        "message_text": text_,
        "delivery_status": "SENT",
        "idempotency_key": idem_key,
        "trace_id": trace_id,
    }
    try:
        await db.messages.insert_one(dict(msg))
    except DuplicateKeyError:
        return _clean(await db.messages.find_one({"idempotency_key": idem_key})), False  # type: ignore[return-value]
    preview = text_[:100]
    # only move the thread forward (two sends may finish out of order)
    await db.message_threads.update_one(
        {
            "thread_id": thread["thread_id"],
            "$or": [{"last_message_at": None}, {"last_message_at": {"$lte": msg["timestamp"]}}],
        },
        {"$set": {"last_message_at": msg["timestamp"], "last_message_preview": preview}},
    )
    return msg, True


async def mark_read(thread_id: str, user_id: str, up_to_message_id: str) -> int | None:
    db = get_mongo_db()
    anchor = await db.messages.find_one({"message_id": up_to_message_id, "thread_id": thread_id})
    if anchor is None:
        return None
    res = await db.messages.update_many(
        {
            "thread_id": thread_id,
            "receiver_id": user_id,
            "delivery_status": {"$ne": "READ"},
            "timestamp": {"$lte": anchor["timestamp"]},
        },
        {"$set": {"delivery_status": "READ"}},
    )
    return res.modified_count
