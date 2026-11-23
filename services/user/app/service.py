"""Business logic for user-service: sign-up, profile updates, soft delete, authorisation rules."""

from __future__ import annotations

import asyncio
from typing import Any

from app import dal, events
from app.schemas import GuestCreate, GuestUpdate, HostCreate, HostUpdate
from stayshare_common.auth import Actor, hash_password
from stayshare_common.errors import ApiError
from stayshare_common.ids import new_id
from stayshare_common.topics import Topics


def _require_self(actor: Actor, role: str, user_id: str) -> None:
    if actor.role != role or actor.id != user_id:
        raise ApiError(403, "FORBIDDEN", f"You can only change your own {role} profile")


async def _hash(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)  # bcrypt is CPU bound: keep the event loop free


# ----------------------------------------------------------------------------- guests
async def create_guest(body: GuestCreate) -> dict[str, Any]:
    guest_id = new_id()
    row = body.model_dump(exclude={"password"})
    row.update(guest_id=guest_id, password_hash=await _hash(body.password))
    try:
        await dal.insert_guest(row)
    except dal.EmailTaken as e:
        raise ApiError(422, "UNPROCESSABLE", "An account with this email already exists",
                       {"field": "email"}) from e
    fields = [k for k in ("first_name", "last_name", "email", "phone", "location", "profile_photo_url",
                          "preferences") if row.get(k) is not None]
    await events.publish_user_event(Topics.USER_CREATED, "guest", guest_id, fields, f"guest:{guest_id}")
    return await get_guest(guest_id)


async def get_guest(guest_id: str, actor: Actor | None = None) -> dict[str, Any]:
    if actor is not None and not (actor.role == "host" or (actor.role == "guest" and actor.id == guest_id)):
        raise ApiError(403, "FORBIDDEN", "You can only view your own guest profile")
    guest = await dal.get_guest(guest_id)
    if guest is None:
        raise ApiError(404, "NOT_FOUND", "Guest not found", {"guest_id": guest_id})
    return guest


async def update_guest(actor: Actor, body: GuestUpdate) -> dict[str, Any]:
    _require_self(actor, "guest", body.guest_id)
    fields = body.model_dump(exclude={"guest_id"}, exclude_unset=True)
    if not fields:
        raise ApiError(400, "VALIDATION_ERROR", "No editable field supplied")
    await get_guest(body.guest_id)
    await dal.update_guest(body.guest_id, fields)
    await events.publish_user_event(Topics.USER_UPDATED, "guest", body.guest_id, sorted(fields), actor.actor_id)
    return await get_guest(body.guest_id)


async def delete_guest(actor: Actor, guest_id: str) -> None:
    _require_self(actor, "guest", guest_id)
    if not await dal.soft_delete_guest(guest_id):
        raise ApiError(404, "NOT_FOUND", "Guest not found", {"guest_id": guest_id})
    await events.publish_user_event(Topics.USER_UPDATED, "guest", guest_id, ["deleted_at"], actor.actor_id)


# ----------------------------------------------------------------------------- hosts
async def create_host(body: HostCreate) -> dict[str, Any]:
    host_id = new_id()
    row = body.model_dump(exclude={"password"})
    row.update(host_id=host_id, password_hash=await _hash(body.password))
    try:
        await dal.insert_host(row)
    except dal.EmailTaken as e:
        raise ApiError(422, "UNPROCESSABLE", "An account with this email already exists",
                       {"field": "email"}) from e
    fields = [k for k in ("name", "email", "phone", "profile_photo_url") if row.get(k) is not None]
    await events.publish_user_event(Topics.USER_CREATED, "host", host_id, fields, f"host:{host_id}")
    return await get_host(host_id)


async def get_host(host_id: str) -> dict[str, Any]:
    host = await dal.get_host(host_id)
    if host is None:
        raise ApiError(404, "NOT_FOUND", "Host not found", {"host_id": host_id})
    return host


async def update_host(actor: Actor, body: HostUpdate) -> dict[str, Any]:
    _require_self(actor, "host", body.host_id)
    fields = body.model_dump(exclude={"host_id"}, exclude_unset=True)
    if not fields:
        raise ApiError(400, "VALIDATION_ERROR", "No editable field supplied")
    await get_host(body.host_id)
    await dal.update_host(body.host_id, fields)
    await events.publish_user_event(Topics.USER_UPDATED, "host", body.host_id, sorted(fields), actor.actor_id)
    return await get_host(body.host_id)
