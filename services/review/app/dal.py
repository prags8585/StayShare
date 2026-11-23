"""Data access for review-service: ALL database access goes through here.

Writes: Mongo `reviews` only. MySQL (`reservations`, `properties`, `guests`) is READ only.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo.errors import DuplicateKeyError
from sqlalchemy import text

from stayshare_common.db import get_mongo_db, get_mysql_sessionmaker


def _now() -> datetime:
    n = datetime.now(UTC)
    return n.replace(microsecond=n.microsecond // 1000 * 1000)  # Mongo keeps milliseconds


def _clean(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    doc = dict(doc)
    doc.pop("_id", None)
    return doc


# ----------------------------------------------------------------------------- MySQL (read only)
async def get_reservation(reservation_id: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (
            (
                await s.execute(
                    text(
                        "SELECT reservation_id, property_id, guest_id, host_id, status, check_in, check_out "
                        "FROM reservations WHERE reservation_id=:r"
                    ),
                    {"r": reservation_id},
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


async def guest_names(ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    marks = ", ".join(f":g{i}" for i in range(len(ids)))
    async with get_mysql_sessionmaker()() as s:
        rows = (
            await s.execute(
                text(
                    f"SELECT guest_id, CONCAT(first_name, ' ', last_name) FROM guests " f"WHERE guest_id IN ({marks})"
                ),
                {f"g{i}": g for i, g in enumerate(ids)},
            )
        ).all()
    return {r[0]: r[1] for r in rows}


async def property_titles(ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    marks = ", ".join(f":p{i}" for i in range(len(ids)))
    async with get_mysql_sessionmaker()() as s:
        rows = (
            await s.execute(
                text(f"SELECT property_id, title FROM properties WHERE property_id IN ({marks})"),
                {f"p{i}": p for i, p in enumerate(ids)},
            )
        ).all()
    return {r[0]: r[1] for r in rows}


# ----------------------------------------------------------------------------- reviews (Mongo)
async def insert_review(doc: dict[str, Any]) -> dict[str, Any] | None:
    """Insert; None when the reservation already has a review (unique `reservation_id`)."""
    doc = {**doc, "created_datetime": _now(), "response_text": None, "response_datetime": None}
    try:
        await get_mongo_db().reviews.insert_one(dict(doc))
    except DuplicateKeyError:
        return None
    return doc


async def get_by_id(review_id: str) -> dict[str, Any] | None:
    return _clean(await get_mongo_db().reviews.find_one({"review_id": review_id}))


async def get_by_reservation(reservation_id: str) -> dict[str, Any] | None:
    return _clean(await get_mongo_db().reviews.find_one({"reservation_id": reservation_id}))


async def _page(query: dict[str, Any], page: int, page_size: int) -> tuple[list[dict[str, Any]], int]:
    col = get_mongo_db().reviews
    total = await col.count_documents(query)
    cur = (
        col.find(query).sort([("created_datetime", -1), ("review_id", 1)]).skip((page - 1) * page_size).limit(page_size)
    )
    return [_clean(d) async for d in cur], total  # type: ignore[misc]


async def by_property(property_id: str, page: int, page_size: int) -> tuple[list[dict[str, Any]], int, float | None]:
    items, total = await _page({"property_id": property_id}, page, page_size)
    agg = [
        d
        async for d in get_mongo_db().reviews.aggregate(
            [{"$match": {"property_id": property_id}}, {"$group": {"_id": None, "avg": {"$avg": "$rating"}}}]
        )
    ]
    avg = round(agg[0]["avg"], 2) if agg else None
    return items, total, avg


async def by_host(host_id: str, unanswered_only: bool, page: int, page_size: int) -> tuple[list[dict[str, Any]], int]:
    q: dict[str, Any] = {"host_id": host_id}
    if unanswered_only:
        q["response_text"] = None  # matches null and missing
    return await _page(q, page, page_size)


async def set_response(review_id: str, host_id: str, response_text: str) -> dict[str, Any] | None:
    """Store the host's answer once. None when it already has one."""
    res = await get_mongo_db().reviews.find_one_and_update(
        {"review_id": review_id, "host_id": host_id, "response_text": None},
        {"$set": {"response_text": response_text, "response_datetime": _now()}},
        return_document=True,
    )
    return _clean(res)
