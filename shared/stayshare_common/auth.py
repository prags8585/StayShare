"""JWT auth shared by every service (main.md Section 8.3).

Use in routes:
    actor: Actor = Depends(get_current_actor)
    host: Actor = Depends(require_role("host"))
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

import bcrypt
import jwt
from fastapi import Header
from pydantic import BaseModel

from .config import get_settings
from .errors import ApiError
from .timeutil import utcnow

Role = Literal["guest", "host", "service"]


class Actor(BaseModel):
    actor_id: str  # "guest:<uuid>" | "host:<uuid>" | "service:<name>"
    role: Role

    @property
    def id(self) -> str:
        """The bare uuid / name after the prefix."""
        return self.actor_id.split(":", 1)[1]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_token(actor_id: str, role: Role, ttl_hours: int | None = None) -> str:
    s = get_settings()
    now = utcnow()
    claims = {"sub": actor_id, "role": role, "iat": int(now.timestamp()),
              "exp": int((now + timedelta(hours=ttl_hours or s.jwt_ttl_hours)).timestamp())}
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> Actor:
    try:
        claims = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        actor = Actor(actor_id=claims["sub"], role=claims["role"])
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise ApiError(401, "UNAUTHENTICATED", "Invalid or expired token") from e
    if not actor.actor_id.startswith(f"{actor.role}:"):
        raise ApiError(401, "UNAUTHENTICATED", "Token subject does not match role")
    return actor


async def get_current_actor(authorization: str | None = Header(default=None)) -> Actor:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "UNAUTHENTICATED", "Missing bearer token")
    return decode_token(authorization.split(" ", 1)[1].strip())


def require_role(*roles: Role):
    async def _dep(authorization: str | None = Header(default=None)) -> Actor:
        actor = await get_current_actor(authorization)
        if actor.role not in roles:
            raise ApiError(403, "FORBIDDEN", f"Requires role {' or '.join(roles)}")
        return actor

    return _dep
