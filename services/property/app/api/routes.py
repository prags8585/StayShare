"""HTTP endpoints for property-service (main.md 8.4). Validate -> call service -> respond."""

from fastapi import APIRouter, Depends, Response

from app import dal, service
from app.schemas import (
    AvailabilityRequest,
    AvailabilityResponse,
    Property,
    PropertyCreate,
    PropertyId,
    PropertyUpdate,
    SavedRequest,
    SaveRequest,
    SearchRequest,
    SearchResponse,
)
from stayshare_common.auth import Actor, get_current_actor, require_role
from stayshare_common.errors import ApiError

router = APIRouter(tags=["property-service"])


@router.post("/properties/create", response_model=Property, status_code=201)
async def create(body: PropertyCreate, actor: Actor = Depends(require_role("host"))):
    return await service.create_property(actor, body)


@router.post("/properties/get", response_model=Property)
async def get(body: PropertyId, response: Response, _: Actor = Depends(get_current_actor)):
    prop, state = await service.get_property(body.property_id)
    response.headers["X-Cache"] = state
    return prop


@router.post("/properties/update", response_model=Property)
async def update(body: PropertyUpdate, actor: Actor = Depends(require_role("host"))):
    return await service.update_property(actor, body)


@router.post("/properties/delete")
async def delete(body: PropertyId, actor: Actor = Depends(require_role("host"))):
    await service.delete_property(actor, body.property_id)
    return {"deleted": True}


@router.post("/properties/search", response_model=SearchResponse)
async def search(body: SearchRequest, response: Response, actor: Actor = Depends(get_current_actor)):
    payload, state = await service.search(actor, body)
    response.headers["X-Cache"] = state
    return payload


@router.post("/properties/save")
async def save(body: SaveRequest, actor: Actor = Depends(require_role("guest"))):
    return {"saved": await service.set_saved(actor, body.property_id, body.saved)}


@router.post("/properties/saved", response_model=SearchResponse)
async def saved(body: SavedRequest, actor: Actor = Depends(require_role("guest"))):
    if body.guest_id != actor.id:
        raise ApiError(403, "FORBIDDEN", "You can only list your own saved properties")
    items, total = await dal.list_saved(actor.id, body.page, body.page_size)
    return {"items": items, "total": total, "page": body.page, "page_size": body.page_size}


@router.post("/properties/availability", response_model=AvailabilityResponse)
async def availability(body: AvailabilityRequest, actor: Actor = Depends(get_current_actor)):
    return await service.availability(actor, body)
