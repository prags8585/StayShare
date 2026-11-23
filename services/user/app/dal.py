"""Data access layer for user-service: ALL database reads/writes go through here (PDF 3.1).

Only user-service writes `guests` and `hosts` (main.md 3.2). Reading other tables (saved_properties) is allowed.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from stayshare_common.db import get_mysql_sessionmaker


class EmailTaken(Exception):
    pass


GUEST_EDITABLE = ("first_name", "last_name", "phone", "location", "profile_photo_url", "preferences")
HOST_EDITABLE = ("name", "phone", "profile_photo_url")

_GUEST_SELECT = (
    "SELECT g.guest_id, g.first_name, g.last_name, g.email, g.phone, g.location, g.profile_photo_url, "
    "g.preferences, "
    "(SELECT COUNT(*) FROM saved_properties sp WHERE sp.guest_id = g.guest_id) AS saved_properties_count, "
    "g.booking_count, g.profile_created_datetime, g.updated_datetime FROM guests g ")


def _guest(row) -> dict[str, Any]:
    d = dict(row._mapping)
    if isinstance(d.get("preferences"), str):
        d["preferences"] = json.loads(d["preferences"])
    return d


async def get_credentials(role: str, email: str) -> tuple[str, str] | None:
    """(id, password_hash) for an active guest/host, or None."""
    if role == "guest":
        q = text("SELECT guest_id, password_hash FROM guests WHERE email=:e AND deleted_at IS NULL")
    else:
        q = text("SELECT host_id, password_hash FROM hosts WHERE email=:e")
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(q, {"e": email.strip().lower()})).first()
    return (row[0], row[1]) if row else None


# ----------------------------------------------------------------------------- guests
async def insert_guest(row: dict[str, Any]) -> None:
    params = dict(row, preferences=json.dumps(row["preferences"]) if row.get("preferences") is not None else None)
    try:
        async with get_mysql_sessionmaker()() as s:
            await s.execute(text(
                "INSERT INTO guests (guest_id, first_name, last_name, email, password_hash, phone, location, "
                "profile_photo_url, preferences) VALUES (:guest_id, :first_name, :last_name, :email, "
                ":password_hash, :phone, :location, :profile_photo_url, :preferences)"), params)
            await s.commit()
    except IntegrityError as e:
        raise EmailTaken from e


async def get_guest(guest_id: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(text(_GUEST_SELECT + "WHERE g.guest_id=:id AND g.deleted_at IS NULL"),
                               {"id": guest_id})).first()
    return _guest(row) if row else None


async def update_guest(guest_id: str, fields: dict[str, Any]) -> None:
    cols = [c for c in fields if c in GUEST_EDITABLE]
    if not cols:
        return
    params = {c: (json.dumps(fields[c]) if c == "preferences" else fields[c]) for c in cols}
    sets = ", ".join(f"{c}=:{c}" for c in cols)
    async with get_mysql_sessionmaker()() as s:
        await s.execute(text(f"UPDATE guests SET {sets} WHERE guest_id=:id AND deleted_at IS NULL"),
                        {**params, "id": guest_id})
        await s.commit()


async def soft_delete_guest(guest_id: str) -> bool:
    async with get_mysql_sessionmaker()() as s:
        res = await s.execute(text("UPDATE guests SET deleted_at=UTC_TIMESTAMP(3) "
                                   "WHERE guest_id=:id AND deleted_at IS NULL"), {"id": guest_id})
        await s.commit()
    return res.rowcount > 0


async def search_guests(query: str | None, location: str | None, page: int, page_size: int):
    where, params = ["g.deleted_at IS NULL"], {}
    if query:
        where.append("(g.first_name LIKE :q OR g.last_name LIKE :q OR g.email LIKE :q)")
        params["q"] = f"%{query}%"
    if location:
        where.append("g.location LIKE :loc")
        params["loc"] = f"%{location}%"
    w = " AND ".join(where)
    async with get_mysql_sessionmaker()() as s:
        total = (await s.execute(text(f"SELECT COUNT(*) FROM guests g WHERE {w}"), params)).scalar_one()
        rows = (await s.execute(text(_GUEST_SELECT + f"WHERE {w} ORDER BY g.last_name, g.first_name, g.guest_id "
                                     "LIMIT :lim OFFSET :off"),
                                {**params, "lim": page_size, "off": (page - 1) * page_size})).all()
    return [_guest(r) for r in rows], total


# ----------------------------------------------------------------------------- hosts
_HOST_SELECT = ("SELECT host_id, name, email, phone, profile_photo_url, verification_status, "
                "CAST(response_rate AS DOUBLE) AS response_rate, response_time_minutes, host_since, "
                "access_level, updated_datetime FROM hosts ")


async def insert_host(row: dict[str, Any]) -> None:
    try:
        async with get_mysql_sessionmaker()() as s:
            await s.execute(text(
                "INSERT INTO hosts (host_id, name, email, password_hash, phone, profile_photo_url, host_since) "
                "VALUES (:host_id, :name, :email, :password_hash, :phone, :profile_photo_url, UTC_DATE())"), row)
            await s.commit()
    except IntegrityError as e:
        raise EmailTaken from e


async def get_host(host_id: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(text(_HOST_SELECT + "WHERE host_id=:id"), {"id": host_id})).first()
    return dict(row._mapping) if row else None


async def update_host(host_id: str, fields: dict[str, Any]) -> None:
    cols = [c for c in fields if c in HOST_EDITABLE]
    if not cols:
        return
    sets = ", ".join(f"{c}=:{c}" for c in cols)
    async with get_mysql_sessionmaker()() as s:
        await s.execute(text(f"UPDATE hosts SET {sets} WHERE host_id=:id"),
                        {**{c: fields[c] for c in cols}, "id": host_id})
        await s.commit()


# ----------------------------------------------------------------------------- user-counters
async def apply_booking_counter(group: str, idempotency_key: str, event_id: str, guest_id: str, delta: int) -> bool:
    """guests.booking_count += delta, recorded in processed_events in the SAME transaction.

    Returns False when this idempotency_key was already applied (a redelivery): the counter is untouched.
    """
    async with get_mysql_sessionmaker()() as s:
        async with s.begin():
            done = await s.execute(text(
                "INSERT IGNORE INTO processed_events (consumer_group, idempotency_key, event_id, result) "
                "VALUES (:g, :k, :e, :r)"), {"g": group, "k": idempotency_key, "e": event_id, "r": f"{delta:+d}"})
            if done.rowcount == 0:
                return False
            await s.execute(text("UPDATE guests SET booking_count = GREATEST(CAST(booking_count AS SIGNED) + :d, 0) "
                                 "WHERE guest_id=:g"), {"d": delta, "g": guest_id})
    return True
