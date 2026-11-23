"""HTTP endpoints for user-service (main.md 8.3 and 8.4). Validate -> call service/dal -> respond."""

from fastapi import APIRouter, Depends

from app import dal, service
from app.schemas import (
    Deleted,
    Guest,
    GuestCreate,
    GuestGet,
    GuestList,
    GuestSearch,
    GuestUpdate,
    Host,
    HostCreate,
    HostGet,
    HostUpdate,
    LoginRequest,
    LoginResponse,
)
from stayshare_common.auth import Actor, create_token, get_current_actor, require_role, verify_password
from stayshare_common.config import get_settings
from stayshare_common.errors import ApiError

router = APIRouter(tags=["user-service"])


@router.post("/auth/login", response_model=LoginResponse)
async def login(body: LoginRequest) -> LoginResponse:
    creds = await dal.get_credentials(body.role, body.email)
    if creds is None or not verify_password(body.password, creds[1]):
        raise ApiError(401, "UNAUTHENTICATED", "Wrong email, password or role")
    actor_id = f"{body.role}:{creds[0]}"
    return LoginResponse(access_token=create_token(actor_id, body.role), actor_id=actor_id, role=body.role,
                         expires_in=get_settings().jwt_ttl_hours * 3600)


# ----------------------------------------------------------------------------- guests
@router.post("/guests/create", response_model=Guest, status_code=201)
async def guests_create(body: GuestCreate):
    return await service.create_guest(body)


@router.post("/guests/get", response_model=Guest)
async def guests_get(body: GuestGet, actor: Actor = Depends(get_current_actor)):
    return await service.get_guest(body.guest_id, actor)


@router.post("/guests/update", response_model=Guest)
async def guests_update(body: GuestUpdate, actor: Actor = Depends(get_current_actor)):
    return await service.update_guest(actor, body)


@router.post("/guests/delete", response_model=Deleted)
async def guests_delete(body: GuestGet, actor: Actor = Depends(get_current_actor)):
    await service.delete_guest(actor, body.guest_id)
    return Deleted()


@router.post("/guests/search", response_model=GuestList)
async def guests_search(body: GuestSearch, _: Actor = Depends(require_role("host"))):
    items, total = await dal.search_guests(body.query, body.location, body.page, body.page_size)
    return GuestList(items=items, total=total, page=body.page, page_size=body.page_size)


# ----------------------------------------------------------------------------- hosts
@router.post("/hosts/create", response_model=Host, status_code=201)
async def hosts_create(body: HostCreate):
    return await service.create_host(body)


@router.post("/hosts/get", response_model=Host)
async def hosts_get(body: HostGet, _: Actor = Depends(get_current_actor)):
    return await service.get_host(body.host_id)


@router.post("/hosts/update", response_model=Host)
async def hosts_update(body: HostUpdate, actor: Actor = Depends(get_current_actor)):
    return await service.update_host(actor, body)
