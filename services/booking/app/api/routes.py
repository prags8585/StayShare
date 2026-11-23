"""HTTP endpoints for booking-service (main.md 8.4). Validate -> call flows/dal -> respond."""

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse

from app import dal, flows
from app.schemas import (
    Accepted,
    BookingRequest,
    ByGuest,
    ByProperty,
    CancelRequest,
    DeclineRequest,
    Processing,
    Reservation,
    ReservationList,
    ReservationRef,
)
from stayshare_common.auth import Actor, get_current_actor, require_role
from stayshare_common.db import get_redis
from stayshare_common.errors import ApiError

router = APIRouter(tags=["booking-service"])
IdemHeader = Header(default=None, alias="Idempotency-Key")


@router.post("/bookings/request", response_model=Accepted, status_code=202)
async def request(body: BookingRequest, actor: Actor = Depends(require_role("guest")), key: str | None = IdemHeader):
    status, payload = await flows.request_booking(actor, body, key)
    return JSONResponse(payload, status_code=status)


@router.post("/bookings/get", response_model=Reservation | Processing)
async def get(body: ReservationRef, actor: Actor = Depends(get_current_actor)):
    res = await dal.get_reservation(body.reservation_id)
    if res is None:
        # the worker has not written the row yet: the API marked the request as PROCESSING in Redis
        try:
            processing = await get_redis().get(f"booking:req:{body.reservation_id}") == "PROCESSING"
        except Exception:  # noqa: BLE001 - Redis down: we simply cannot say PROCESSING
            processing = False
        if processing:
            return Processing(reservation_id=body.reservation_id)
        raise ApiError(404, "NOT_FOUND", "Reservation not found", {"reservation_id": body.reservation_id})
    if actor.id not in (res["guest_id"], res["host_id"]):
        raise ApiError(403, "FORBIDDEN", "This reservation belongs to someone else")
    return res


@router.post("/bookings/byProperty", response_model=ReservationList)
async def by_property(body: ByProperty, actor: Actor = Depends(require_role("host"))):
    prop = await dal.property_basic(body.property_id)
    if prop is None:
        raise ApiError(404, "NOT_FOUND", "Property not found", {"property_id": body.property_id})
    if prop["host_id"] != actor.id:
        raise ApiError(403, "FORBIDDEN", "Only the host of the property can list its reservations")
    items, total = await dal.by_property(body.property_id, body.status, body.page, body.page_size)
    return {"items": items, "total": total, "page": body.page, "page_size": body.page_size}


@router.post("/bookings/byGuest", response_model=ReservationList)
async def by_guest(body: ByGuest, actor: Actor = Depends(require_role("guest"))):
    if body.guest_id != actor.id:
        raise ApiError(403, "FORBIDDEN", "You can only list your own reservations")
    items, total = await dal.by_guest(body.guest_id, body.status, body.when, body.page, body.page_size)
    return {"items": items, "total": total, "page": body.page, "page_size": body.page_size}


@router.post("/bookings/approve", response_model=Reservation)
async def approve(body: ReservationRef, actor: Actor = Depends(require_role("host")), key: str | None = IdemHeader):
    return await flows.transition(actor, "approve", body.reservation_id, None, key, body.model_dump())


@router.post("/bookings/decline", response_model=Reservation)
async def decline(body: DeclineRequest, actor: Actor = Depends(require_role("host")), key: str | None = IdemHeader):
    return await flows.transition(actor, "decline", body.reservation_id, body.reason, key, body.model_dump())


@router.post("/bookings/cancel", response_model=Reservation)
async def cancel(body: CancelRequest, actor: Actor = Depends(require_role("guest", "host")),
                 key: str | None = IdemHeader):
    return await flows.transition(actor, "cancel", body.reservation_id, body.reason, key, body.model_dump())
