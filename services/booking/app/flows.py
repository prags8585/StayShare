"""API use cases for booking-service: request, approve, decline, cancel (validate -> db -> publish)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import dal, events, service
from app.schemas import BookingRequest
from stayshare_common.auth import Actor
from stayshare_common.db import get_mysql_sessionmaker, get_redis
from stayshare_common.errors import ApiError
from stayshare_common.idempotency import HttpIdempotency
from stayshare_common.tracing import current_trace_id, trace_step

log = logging.getLogger("booking.flows")

PROCESSING_TTL_S = 300


def require_key(key: str | None) -> str:
    if not key or not key.strip() or len(key) > 128:
        raise ApiError(400, "VALIDATION_ERROR", "The Idempotency-Key header is required (1 to 128 characters)")
    return key.strip()


def _idem() -> HttpIdempotency:
    return HttpIdempotency(get_mysql_sessionmaker())


# ============================================================================ POST /bookings/request
async def request_booking(actor: Actor, body: BookingRequest, key: str | None) -> tuple[int, dict[str, Any]]:
    key = require_key(key)
    payload = body.model_dump(mode="json")
    # the actor is part of the hash: another user re-using somebody's key gets 409 DUPLICATE_REQUEST, never their reply
    fingerprint = {"actor": actor.actor_id, **payload}
    replay = await _idem().replay_or_none("/bookings/request", key, fingerprint)
    if replay is not None:
        return replay

    prop = await dal.property_basic(body.property_id)
    if prop is None:
        raise ApiError(404, "NOT_FOUND", "Property not found", {"property_id": body.property_id})
    if prop["status"] != "ACTIVE":
        raise ApiError(422, "UNPROCESSABLE", "This property is not available for booking",
                       {"property_id": body.property_id, "status": prop["status"]})
    if body.guest_count > prop["capacity"]:
        raise ApiError(400, "VALIDATION_ERROR", f"The property sleeps {prop['capacity']} guests",
                       {"field": "guest_count", "capacity": prop["capacity"]})
    if body.check_in < datetime.now(UTC).date():
        raise ApiError(400, "VALIDATION_ERROR", "check_in must be today or later", {"field": "check_in"})

    # fast read-only pre-check: a cheap 409 for the obvious case. The worker still decides under the row lock.
    conflict = await dal.first_conflict(body.property_id, body.check_in, body.check_out)
    if conflict:
        raise ApiError(409, "DATE_CONFLICT",
                       f"Dates {body.check_in}..{body.check_out} are no longer available",
                       {"property_id": body.property_id, "conflicts_with": conflict})

    rid = service.reservation_id_for(key)
    try:
        await get_redis().set(f"booking:req:{rid}", "PROCESSING", ex=PROCESSING_TTL_S)
    except Exception as e:  # noqa: BLE001 - the cache is optional: /bookings/get then waits for the database row
        log.warning("could not set booking:req:%s: %s", rid, e)

    trace_id = current_trace_id()
    env = events.requested_event(rid, actor.actor_id, actor.id, payload, key, trace_id)
    try:
        await events.publish(env, key=body.property_id)  # key = property_id: one property's requests stay ordered
    except Exception as e:  # noqa: BLE001
        log.error("could not publish booking.requested: %s", e)
        await trace_step("publish booking.requested", "ERROR", error=str(e))
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Booking queue unavailable, please retry with the same "
                                                   "Idempotency-Key") from e  # nothing stored: the retry is safe

    response = {"reservation_id": rid, "status": "PROCESSING", "trace_id": trace_id}
    await _idem().save("/bookings/request", key, actor.actor_id, fingerprint, 202, response)
    return 202, response


# ============================================================================ approve / decline / cancel
async def transition(actor: Actor, action: str, rid: str, reason: str | None, key: str | None,
                     body: dict[str, Any]) -> dict[str, Any]:
    key = require_key(key)
    endpoint = f"/bookings/{action}"
    fingerprint = {"actor": actor.actor_id, **body}
    replay = await _idem().replay_or_none(endpoint, key, fingerprint)
    if replay is not None:
        await _republish_last(rid)  # the first attempt may have committed and then failed to publish
        return replay[1]

    trace_id = current_trace_id() or ""

    async def finalize(session: AsyncSession, after: dict[str, Any]) -> None:
        from app.schemas import Reservation  # local import: schemas -> no cycle, keeps dal free of API models
        stored = Reservation(**after).model_dump(mode="json")
        await _idem().save(endpoint, key, actor.actor_id, fingerprint, 200, stored, session=session)

    try:
        after, frm, to = await dal.apply_transition(
            rid, action, actor_id=actor.actor_id, role=actor.role, actor_uuid=actor.id, reason=reason,
            trace_id=trace_id, finalize=finalize)
    except dal.NotFound as e:
        raise ApiError(404, "NOT_FOUND", "Reservation not found", {"reservation_id": rid}) from e
    except dal.Forbidden as e:
        raise ApiError(403, "FORBIDDEN", f"You are not allowed to {action} this reservation") from e
    except service.InvalidTransition as e:
        raise ApiError(409, "INVALID_TRANSITION", str(e),
                       {"reservation_id": rid, "action": action, "current_status": e.current}) from e

    env = events.transition_event(after, frm, to, actor.actor_id, trace_id, reason)
    try:
        await events.publish(env, key=after["property_id"])
    except Exception as e:  # noqa: BLE001
        log.error("could not publish %s: %s", env.event_type, e)
        await trace_step(f"publish {env.event_type}", "ERROR", error=str(e))
        raise ApiError(503, "SERVICE_UNAVAILABLE", "The change was saved but the event could not be published; "
                                                   "retry with the same Idempotency-Key") from e
    from app.schemas import Reservation
    return Reservation(**after).model_dump(mode="json")


async def _republish_last(rid: str) -> None:
    """Replay of an idempotent request: publish the transition event again (consumers dedupe on idempotency_key)."""
    h = await dal.last_transition(rid)
    res = await dal.get_reservation(rid)
    if h is None or res is None or h["to_status"] not in service.TOPIC_FOR_STATUS:
        return
    try:
        await events.publish(events.transition_event(res, h["from_status"], h["to_status"], h["actor_id"],
                                                     h["trace_id"], h["reason"]), key=res["property_id"])
    except Exception as e:  # noqa: BLE001
        log.warning("replay could not re-publish for %s: %s", rid, e)
