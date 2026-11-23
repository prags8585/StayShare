"""HTTP endpoints for review-service (main.md 8.4). Validate -> call service -> respond."""

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse

from app import service
from app.schemas import (
    ByHost,
    ByProperty,
    ByReservation,
    CreateReview,
    Respond,
    Review,
    ReviewList,
    ReviewRef,
)
from stayshare_common.auth import Actor, get_current_actor, require_role

router = APIRouter(tags=["review-service"])


@router.post("/reviews/create", response_model=Review, status_code=201)
async def create(
    body: CreateReview,
    actor: Actor = Depends(require_role("guest")),
    key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    status, out = await service.create(actor, body, key)
    return JSONResponse(out, status_code=status)


@router.post("/reviews/get", response_model=Review)
async def get(body: ReviewRef, actor: Actor = Depends(get_current_actor)):
    return await service.get(body.review_id)


@router.post("/reviews/byReservation", response_model=Review)
async def by_reservation(body: ByReservation, actor: Actor = Depends(require_role("guest", "host"))):
    return await service.by_reservation(actor, body.reservation_id)


@router.post("/reviews/byProperty", response_model=ReviewList)
async def by_property(body: ByProperty, actor: Actor = Depends(get_current_actor)):
    return await service.by_property(body.property_id, body.page, body.page_size)


@router.post("/reviews/byHost", response_model=ReviewList)
async def by_host(body: ByHost, actor: Actor = Depends(require_role("host"))):
    return await service.by_host(actor, body.host_id, body.unanswered_only, body.page, body.page_size)


@router.post("/reviews/respond", response_model=Review)
async def respond(body: Respond, actor: Actor = Depends(require_role("host"))):
    return await service.respond(actor, body.review_id, body.response_text)
