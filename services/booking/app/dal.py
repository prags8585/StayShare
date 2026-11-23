"""Data access layer for booking-service: ALL database reads/writes go through here (PDF 3.1).

booking-service and booking-worker are the only writers of `reservations` and `reservation_status_history`.
`properties`, `guests`, `availability_blocks` belong to property/user-service: READ only (plus the shared
`SELECT ... FROM properties ... FOR UPDATE` row lock, which is not a write).
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import service
from stayshare_common.db import get_mysql_sessionmaker

RES_SELECT = (
    "SELECT r.reservation_id, r.property_id, r.guest_id, r.host_id, r.check_in, r.check_out, r.guest_count, "
    "CAST(r.nightly_price AS DOUBLE) AS nightly_price, CAST(r.cleaning_fee AS DOUBLE) AS cleaning_fee, "
    "CAST(r.total_price AS DOUBLE) AS total_price, r.price_breakdown, r.booking_datetime, r.status, "
    "r.hold_expires_at, r.cancellation_reason, r.guest_message, r.trace_id, r.version, "
    "p.title AS property_title, p.city AS property_city, CONCAT(g.first_name, ' ', g.last_name) AS guest_name "
    "FROM reservations r JOIN properties p ON p.property_id = r.property_id "
    "JOIN guests g ON g.guest_id = r.guest_id ")


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


def _res(row) -> dict[str, Any]:
    d = dict(row._mapping)
    if isinstance(d.get("price_breakdown"), str):
        d["price_breakdown"] = json.loads(d["price_breakdown"])
    return d


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ============================================================================ reads
async def get_reservation(rid: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(text(RES_SELECT + "WHERE r.reservation_id=:r"), {"r": rid})).first()
    return _res(row) if row else None


async def list_reservations(where: str, params: dict[str, Any], page: int, page_size: int):
    async with get_mysql_sessionmaker()() as s:
        total = (await s.execute(text(f"SELECT COUNT(*) FROM reservations r WHERE {where}"), params)).scalar_one()
        rows = (await s.execute(text(RES_SELECT + f"WHERE {where} ORDER BY r.check_in DESC, r.reservation_id "
                                     "LIMIT :lim OFFSET :off"),
                                {**params, "lim": page_size, "off": (page - 1) * page_size})).all()
    return [_res(r) for r in rows], total


async def by_property(pid: str, status: str | None, page: int, page_size: int):
    where, params = "r.property_id = :p", {"p": pid}
    if status:
        where += " AND r.status = :st"
        params["st"] = status
    return await list_reservations(where, params, page, page_size)


async def by_guest(gid: str, status: str | None, when: str, page: int, page_size: int):
    where, params = "r.guest_id = :g", {"g": gid}
    if status:
        where += " AND r.status = :st"
        params["st"] = status
    if when == "upcoming":
        where += " AND r.check_out >= UTC_DATE()"
    elif when == "past":
        where += " AND r.check_out < UTC_DATE()"
    return await list_reservations(where, params, page, page_size)


async def property_basic(pid: str) -> dict[str, Any] | None:
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(text(
            "SELECT property_id, host_id, status, capacity, nightly_price, cleaning_fee FROM properties "
            "WHERE property_id=:p"), {"p": pid})).first()
    return dict(row._mapping) if row else None


_OVERLAP_RES = ("SELECT check_in, check_out FROM reservations WHERE property_id=:p "
                "AND status IN ('PENDING','CONFIRMED') AND check_in < :co AND :ci < check_out LIMIT 1")
_OVERLAP_BLK = ("SELECT start_date, end_date FROM availability_blocks WHERE property_id=:p AND status='BLOCKED' "
                "AND start_date < :co AND :ci < end_date LIMIT 1")


async def first_conflict(pid: str, ci: date, co: date) -> dict[str, str] | None:
    """Read-only pre-check used by the API for a fast 409. NOT the authority: the worker decides under the lock."""
    async with get_mysql_sessionmaker()() as s:
        p = {"p": pid, "ci": ci, "co": co}
        r = (await s.execute(text(_OVERLAP_RES), p)).first()
        if r:
            return {"source": "reservation", "check_in": r[0].isoformat(), "check_out": r[1].isoformat()}
        b = (await s.execute(text(_OVERLAP_BLK), p)).first()
        if b:
            return {"source": "block", "check_in": b[0].isoformat(), "check_out": b[1].isoformat()}
    return None


# ============================================================================ worker: booking.requested
@dataclass
class Decision:
    kind: str  # PENDING | REJECTED
    duplicate: bool = False
    reason_code: str | None = None
    message: str | None = None
    reservation: dict[str, Any] | None = None  # present for PENDING (and REJECTED when a row was stored)
    lock_wait_ms: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


def _result_string(kind: str, code: str | None) -> str:
    return "PENDING" if kind == "PENDING" else f"REJECTED:{code}"[:32]


def _from_result(result: str) -> tuple[str, str | None]:
    if result == "PENDING":
        return "PENDING", None
    return "REJECTED", result.split(":", 1)[1] if ":" in result else None


async def process_requested(*, group: str, key: str, event_id: str, payload: dict[str, Any], actor_id: str,
                            trace_id: str, hold_minutes: int) -> Decision:
    """The 5 worker steps of main.md Phase 3, in ONE MySQL transaction (READ COMMITTED).

    Why READ COMMITTED: under the default REPEATABLE READ the first plain SELECT (step 1) fixes the snapshot, so
    after waiting for the property lock the overlap check would still read the OLD snapshot and miss a booking that
    another worker committed while we waited. READ COMMITTED gives every statement a fresh view.
    """
    for attempt in (1, 2):
        try:
            return await _process_once(group, key, event_id, payload, actor_id, trace_id, hold_minutes)
        except IntegrityError:
            if attempt == 2:
                raise  # not a duplicate race (for example the guest does not exist): the caller dead-letters it
    raise AssertionError("unreachable")


async def _process_once(group, key, event_id, p, actor_id, trace_id, hold_minutes) -> Decision:
    rid, pid = p["reservation_id"], p["property_id"]
    ci, co = date.fromisoformat(p["check_in"]), date.fromisoformat(p["check_out"])
    async with get_mysql_sessionmaker()() as s:
        await s.connection(execution_options={"isolation_level": "READ COMMITTED"})

        # 1. already processed? (a redelivery) -> return the stored outcome so the caller re-publishes it
        done = (await s.execute(text("SELECT result FROM processed_events WHERE consumer_group=:g "
                                     "AND idempotency_key=:k"), {"g": group, "k": key})).first()
        if done is not None:
            kind, code = _from_result(done[0])
            res = (await s.execute(text(RES_SELECT + "WHERE r.reservation_id=:r"), {"r": rid})).first()
            return Decision(kind, duplicate=True, reason_code=code, reservation=_res(res) if res else None,
                            message=f"Dates {ci}..{co} are no longer available" if code == "DATE_CONFLICT" else None)

        # 2. THE PROPERTY ROW LOCK: serialises every booking and every host availability change for this property
        t0 = time.perf_counter()
        prop = (await s.execute(text(
            "SELECT property_id, host_id, status, capacity, nightly_price, cleaning_fee FROM properties "
            "WHERE property_id=:p FOR UPDATE"), {"p": pid})).first()
        lock_wait_ms = (time.perf_counter() - t0) * 1000

        # 3. overlap check against PENDING/CONFIRMED reservations and BLOCKED blocks (fresh view: READ COMMITTED)
        overlaps = False
        if prop is not None:
            args = {"p": pid, "ci": ci, "co": co}
            overlaps = ((await s.execute(text(_OVERLAP_RES), args)).first() is not None
                        or (await s.execute(text(_OVERLAP_BLK), args)).first() is not None)
        today = _utcnow().date()
        rejected = service.reject_reason(
            today=today, check_in=ci, check_out=co, guest_count=int(p["guest_count"]),
            capacity=int(prop.capacity) if prop is not None else None,
            property_status=prop.status if prop is not None else None, overlaps=overlaps)

        # 4. insert the reservation (PENDING or REJECTED) + history + processed_events
        kind = "REJECTED" if rejected else "PENDING"
        code, message = rejected if rejected else (None, None)
        if prop is not None and co > ci:
            pb = service.price_breakdown(ci, co, prop.nightly_price, prop.cleaning_fee)
            hold = _utcnow() + timedelta(minutes=hold_minutes) if kind == "PENDING" else None
            await s.execute(text(
                "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, "
                "guest_count, nightly_price, cleaning_fee, total_price, price_breakdown, status, hold_expires_at, "
                "guest_message, idempotency_key, trace_id, cancellation_reason) VALUES (:r, :p, :g, :h, :ci, :co, :gc, "
                ":np, :cf, :tp, :pb, :st, :hold, :gm, :k, :t, :why)"),
                {"r": rid, "p": pid, "g": p["guest_id"], "h": prop.host_id, "ci": ci, "co": co,
                 "gc": p["guest_count"], "np": pb["nightly_price"], "cf": pb["cleaning_fee"], "tp": pb["total"],
                 "pb": json.dumps(pb), "st": kind, "hold": hold, "gm": p.get("guest_message"), "k": key,
                 "t": trace_id, "why": message[:255] if message else None})  # REJECTED rows keep the reason
            await s.execute(text(
                "INSERT INTO reservation_status_history (reservation_id, from_status, to_status, actor_id, reason, "
                "trace_id) VALUES (:r, NULL, :st, :a, :why, :t)"),
                {"r": rid, "st": kind, "a": actor_id, "why": code, "t": trace_id})
        await s.execute(text("INSERT INTO processed_events (consumer_group, idempotency_key, event_id, result) "
                             "VALUES (:g, :k, :e, :r)"),
                        {"g": group, "k": key, "e": event_id, "r": _result_string(kind, code)})
        if os.environ.get("CRASH_BEFORE_COMMIT", "").lower() in ("1", "true", "yes"):
            os._exit(137)  # demo only: MySQL rolls this transaction back (see worker.py)
        await s.commit()  # 5. COMMIT (the caller publishes the outcome, then the consumer commits the Kafka offset)

        res = (await s.execute(text(RES_SELECT + "WHERE r.reservation_id=:r"), {"r": rid})).first()
    return Decision(kind, reason_code=code, message=message, reservation=_res(res) if res else None,
                    lock_wait_ms=lock_wait_ms)


# ============================================================================ approve / decline / cancel / expire
Finalize = Callable[[AsyncSession, dict[str, Any]], Awaitable[None]]


async def apply_transition(rid: str, action: str, *, actor_id: str, role: str, actor_uuid: str | None,
                           reason: str | None, trace_id: str, finalize: Finalize | None = None
                           ) -> tuple[dict[str, Any], str, str]:
    """One transaction: lock the reservation, check who may do it, check the state machine, update, write history.

    Returns (reservation_after, from_status, to_status). Raises NotFound, Forbidden, service.InvalidTransition.
    `finalize(session, reservation_after)` runs INSIDE the transaction (used to store the HTTP idempotency response
    atomically with the change).
    """
    async with get_mysql_sessionmaker()() as s:
        async with s.begin():
            cur = (await s.execute(text(
                "SELECT reservation_id, guest_id, host_id, status, hold_expires_at, check_out FROM reservations "
                "WHERE reservation_id=:r FOR UPDATE"), {"r": rid})).first()
            if cur is None:
                raise NotFound
            allowed = service.ACTORS[action]
            if role != "system":
                is_host, is_guest = cur.host_id == actor_uuid, cur.guest_id == actor_uuid
                if not ((role == "host" and "host" in allowed and is_host)
                        or (role == "guest" and "guest" in allowed and is_guest)):
                    raise Forbidden
            to = service.next_status(action, cur.status)
            if action == "approve" and cur.hold_expires_at is not None and cur.hold_expires_at < _utcnow():
                raise service.InvalidTransition(action, cur.status, "The hold on this request has expired")
            keep_reason = reason if action in ("decline", "cancel") else None
            await s.execute(text(
                "UPDATE reservations SET status=:to, version = version + 1, "
                "cancellation_reason = COALESCE(:why, cancellation_reason) WHERE reservation_id=:r"),
                {"to": to, "why": keep_reason, "r": rid})
            await s.execute(text(
                "INSERT INTO reservation_status_history (reservation_id, from_status, to_status, actor_id, reason, "
                "trace_id) VALUES (:r, :f, :t, :a, :why, :tr)"),
                {"r": rid, "f": cur.status, "t": to, "a": actor_id, "why": reason, "tr": trace_id})
            row = (await s.execute(text(RES_SELECT + "WHERE r.reservation_id=:r"), {"r": rid})).first()
            after = _res(row)
            if finalize is not None:
                await finalize(s, after)
    return after, cur.status, to


async def last_transition(rid: str) -> dict[str, Any] | None:
    """The most recent history row (used to re-publish an event when an idempotent request is replayed)."""
    async with get_mysql_sessionmaker()() as s:
        h = (await s.execute(text(
            "SELECT from_status, to_status, actor_id, reason, trace_id FROM reservation_status_history "
            "WHERE reservation_id=:r ORDER BY id DESC LIMIT 1"), {"r": rid})).first()
    return dict(h._mapping) if h else None


async def due_for_expiry(limit: int = 200) -> list[str]:
    async with get_mysql_sessionmaker()() as s:
        rows = (await s.execute(text(
            "SELECT reservation_id FROM reservations WHERE status='PENDING' AND hold_expires_at < UTC_TIMESTAMP(3) "
            "ORDER BY hold_expires_at LIMIT :n"), {"n": limit})).all()
    return [r[0] for r in rows]


async def due_for_completion(limit: int = 200) -> list[str]:
    async with get_mysql_sessionmaker()() as s:
        rows = (await s.execute(text(
            "SELECT reservation_id FROM reservations WHERE status='CONFIRMED' AND check_out <= UTC_DATE() "
            "ORDER BY check_out LIMIT :n"), {"n": limit})).all()
    return [r[0] for r in rows]


async def system_transition(rid: str, action: str) -> tuple[dict[str, Any], str, str] | None:
    """expire / complete from the worker's job. None when it is no longer due (another replica did it first)."""
    try:
        async with get_mysql_sessionmaker()() as s:
            async with s.begin():  # re-check under the row lock: the state may have changed since the scan
                cur = (await s.execute(text(
                    "SELECT status, hold_expires_at, check_out, trace_id FROM reservations WHERE reservation_id=:r "
                    "FOR UPDATE"),
                    {"r": rid})).first()
                due = cur is not None and (
                    (action == "expire" and cur.status == "PENDING" and cur.hold_expires_at is not None
                     and cur.hold_expires_at < _utcnow())
                    or (action == "complete" and cur.status == "CONFIRMED" and cur.check_out <= _utcnow().date()))
                if not due:
                    return None
                trace_id = cur.trace_id  # keep the reservation's original trace: one trace per workflow
        return await apply_transition(rid, action, actor_id="system", role="system", actor_uuid=None,
                                      reason="hold expired" if action == "expire" else "stay completed",
                                      trace_id=trace_id)
    except service.InvalidTransition:
        return None
