"""Kafka producers for booking-service and booking-worker. Uses stayshare_common.kafka only.

Publishing happens AFTER the database commit. Failures RAISE here (unlike property/user-service) because a lost
booking event is a lost booking: the API answers 503 and the worker retries the message, and both paths are safe to
repeat because the outcome is re-published from the stored result (see worker.handle_requested).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app import service
from stayshare_common.envelope import Envelope, make_event
from stayshare_common.kafka import EventProducer
from stayshare_common.topics import Topics

log = logging.getLogger("booking.events")

_producer: EventProducer | None = None
_lock = asyncio.Lock()


async def get_producer() -> EventProducer:
    global _producer
    async with _lock:
        if _producer is None:
            p = EventProducer()
            await p.start(retries=5, delay_s=1.0)
            _producer = p
        return _producer


async def publish(env: Envelope, key: str) -> None:
    await (await get_producer()).publish(env, key=key)


async def close_producer() -> None:
    global _producer
    if _producer is not None:
        await _producer.stop()
        _producer = None


def requested_event(rid: str, actor_id: str, guest_id: str, body: dict[str, Any], idempotency_key: str,
                    trace_id: str | None) -> Envelope:
    payload = {"reservation_id": rid, "property_id": body["property_id"], "guest_id": guest_id,
               "check_in": body["check_in"], "check_out": body["check_out"], "guest_count": body["guest_count"]}
    if body.get("guest_message"):
        payload["guest_message"] = body["guest_message"]
    # idempotency_key = the client's Idempotency-Key header (main.md Phase 3): the worker dedupes on it
    return make_event(Topics.BOOKING_REQUESTED, "reservation", rid, payload, actor_id, trace_id=trace_id,
                      idempotency_key=idempotency_key)


def outcome_event(kind: str, req: dict[str, Any], decision, trace_id: str) -> Envelope:
    """booking.pending / booking.rejected built from the stored decision (identical on every re-publish)."""
    rid = req["reservation_id"]
    if kind == "PENDING":
        r = decision.reservation
        payload = {"reservation_id": rid, "property_id": r["property_id"], "guest_id": r["guest_id"],
                   "host_id": r["host_id"], "check_in": r["check_in"].isoformat(),
                   "check_out": r["check_out"].isoformat(),
                   "guest_count": r["guest_count"], "total_price": r["total_price"],
                   "hold_expires_at": r["hold_expires_at"].strftime("%Y-%m-%dT%H:%M:%S.") +
                   f"{r['hold_expires_at'].microsecond // 1000:03d}Z"}
        return make_event(Topics.BOOKING_PENDING, "reservation", rid, payload, "service:booking-worker",
                          trace_id=trace_id, idempotency_key=f"booking.pending:{rid}")
    code = decision.reason_code or "VALIDATION_ERROR"
    payload = {"reservation_id": rid, "property_id": req["property_id"], "guest_id": req["guest_id"],
               "check_in": req["check_in"], "check_out": req["check_out"], "reason_code": code,
               "message": decision.message or code.replace("_", " ").capitalize()}
    return make_event(Topics.BOOKING_REJECTED, "reservation", rid, payload, "service:booking-worker",
                      trace_id=trace_id, idempotency_key=f"booking.rejected:{rid}")


def transition_event(res: dict[str, Any], from_status: str, to_status: str, actor_id: str, trace_id: str,
                     reason: str | None) -> Envelope:
    topic = service.TOPIC_FOR_STATUS[to_status]
    payload = {"reservation_id": res["reservation_id"], "property_id": res["property_id"], "guest_id": res["guest_id"],
               "host_id": res["host_id"], "check_in": res["check_in"].isoformat(),
               "check_out": res["check_out"].isoformat(), "from_status": from_status, "to_status": to_status}
    if reason:
        payload["reason"] = reason
    return make_event(topic, "reservation", res["reservation_id"], payload, actor_id, trace_id=trace_id,
                      idempotency_key=f"{topic}:{res['reservation_id']}:v{res['version']}")
