"""HTTP endpoints for user-service. Validate -> call service/dal -> respond.

Phase 1 ships a working /auth/login so every teammate can sign in with the seed accounts.
TODO(owner B): implement the rest of main.md Section 8.4 for /guests and /hosts.
"""

from fastapi import APIRouter

from app import dal
from app.schemas import LoginRequest, LoginResponse
from stayshare_common.auth import create_token, verify_password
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
