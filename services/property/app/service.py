"""Business logic for property-service: ownership rules, caching, events, search strategy choice."""

from __future__ import annotations

from typing import Any

from app import cache, dal, events
from app.schemas import AvailabilityRequest, PropertyCreate, PropertyUpdate, SearchRequest
from stayshare_common.auth import Actor
from stayshare_common.errors import ApiError
from stayshare_common.topics import Topics


def _not_found(pid: str) -> ApiError:
    return ApiError(404, "NOT_FOUND", "Property not found", {"property_id": pid})


def _not_owner() -> ApiError:
    return ApiError(403, "FORBIDDEN", "You can only change your own properties")


# ============================================================================ CRUD
async def create_property(actor: Actor, body: PropertyCreate) -> dict[str, Any]:
    try:
        pid = await dal.insert_property(actor.id, body.model_dump())
    except dal.HostMissing as e:
        raise ApiError(422, "UNPROCESSABLE", "Host account does not exist") from e
    prop = await dal.get_property(pid)
    await cache.invalidate(pid)  # a new listing changes every search page
    await events.publish_property_event(Topics.PROPERTY_CREATED, prop, actor.actor_id,
                                        sorted(body.model_dump().keys()))
    return prop


async def get_property(pid: str) -> tuple[dict[str, Any], str]:
    """(property, X-Cache). Detail pages are cached for 10 minutes and invalidated by every write."""
    state, hit = await cache.property_lookup(pid)
    if hit is not None:
        return hit, "HIT"
    prop = await dal.get_property(pid)
    if prop is None:
        raise _not_found(pid)
    if state == "MISS":
        await cache.property_store(pid, prop)
    return prop, state


async def update_property(actor: Actor, body: PropertyUpdate) -> dict[str, Any]:
    fields = body.model_dump(exclude={"property_id", "version"}, exclude_unset=True)
    nullable = ("description", "address_line", "neighborhood", "state", "latitude", "longitude")
    fields = {k: v for k, v in fields.items() if v is not None or k in nullable}
    if not fields:
        raise ApiError(400, "VALIDATION_ERROR", "No field to update was supplied")
    try:
        changed = await dal.update_property(body.property_id, actor.id, body.version, dict(fields))
    except dal.NotFound as e:
        raise _not_found(body.property_id) from e
    except dal.Forbidden as e:
        raise _not_owner() from e
    except dal.VersionConflict as e:
        raise ApiError(409, "VERSION_CONFLICT", "The property was changed by someone else; reload and retry",
                       {"property_id": body.property_id, "sent_version": body.version,
                        "current_version": e.current}) from e
    prop = await dal.get_property(body.property_id)
    # commit first, THEN invalidate: a reader that misses afterwards can only read the new row
    await cache.invalidate(body.property_id)
    await events.publish_property_event(Topics.PROPERTY_UPDATED, prop, actor.actor_id, changed)
    return prop


async def delete_property(actor: Actor, pid: str) -> None:
    try:
        version = await dal.soft_delete_property(pid, actor.id)
    except dal.NotFound as e:
        raise _not_found(pid) from e
    except dal.Forbidden as e:
        raise _not_owner() from e
    await cache.invalidate(pid)
    await events.publish_property_event(
        Topics.PROPERTY_DELETED, {"property_id": pid, "host_id": actor.id, "version": version}, actor.actor_id, [])


# ============================================================================ search
def normalize(req: SearchRequest, include_inactive: bool) -> dict[str, Any]:
    """The canonical query: the cache key is a hash of this, so equal queries share a cache entry."""
    q = req.model_dump(mode="json")
    q["property_types"] = sorted(q["property_types"]) if q["property_types"] else None
    q["amenities"] = sorted(q["amenities"]) if q["amenities"] else None
    q["city"] = q["city"].strip().lower() if q["city"] else None
    q["text"] = q["text"].strip().lower() if q["text"] else None
    q["include_inactive"] = include_inactive
    return q


async def search(actor: Actor, req: SearchRequest) -> tuple[dict[str, Any], str]:
    own = actor.role == "host" and req.host_id == actor.id  # a host sees their own INACTIVE listings too
    norm = normalize(req, own)
    slot = await cache.search_lookup(norm)
    if slot.state == "HIT":
        return slot.payload, "HIT"

    q = req.model_dump()
    statuses = ["ACTIVE", "INACTIVE"] if own else ["ACTIVE"]
    engine = dal.search_mongo if req.strategy == "mongo" else dal.search_mysql
    items, total = await engine(q, statuses)
    payload = {"items": items, "total": total, "page": req.page, "page_size": req.page_size}
    return payload, await cache.search_store(slot, payload)


async def set_saved(actor: Actor, pid: str, saved: bool) -> bool:
    try:
        changed = await dal.set_saved(actor.id, pid, saved)
    except dal.NotFound as e:
        raise _not_found(pid) from e
    if changed:
        await events.publish_saved(pid, actor.id, saved)
    return saved


# ============================================================================ availability
async def availability(actor: Actor, body: AvailabilityRequest) -> dict[str, Any]:
    pid = body.property_id
    if body.action == "get":
        try:
            owner = await _is_owner(actor, pid)
            return await dal.availability_view(pid, include_notes=owner)
        except dal.NotFound as e:
            raise _not_found(pid) from e

    if actor.role != "host":
        raise ApiError(403, "FORBIDDEN", "Only the host can change availability")
    if body.action == "block" and not (body.start_date and body.end_date):
        raise ApiError(400, "VALIDATION_ERROR", "start_date and end_date are required to block dates")
    if body.action in ("unblock", "update") and not (body.availability_id and body.version):
        raise ApiError(400, "VALIDATION_ERROR", "availability_id and version are required")
    if body.start_date and body.end_date and body.end_date <= body.start_date:
        raise ApiError(400, "VALIDATION_ERROR", "end_date must be after start_date")
    try:
        block = await dal.availability_write(
            pid, actor.id, body.action, start=body.start_date, end=body.end_date,
            availability_id=body.availability_id, version=body.version, note=body.note)
    except dal.NotFound as e:
        raise _not_found(pid) from e
    except dal.Forbidden as e:
        raise _not_owner() from e
    except dal.VersionConflict as e:
        raise ApiError(409, "VERSION_CONFLICT", "The block was changed by someone else; reload and retry",
                       {"availability_id": body.availability_id, "sent_version": body.version,
                        "current_version": e.current}) from e
    except dal.DateConflict as e:
        raise ApiError(409, "DATE_CONFLICT", e.message, {"property_id": pid}) from e

    await cache.invalidate(pid)
    await events.publish_availability(block, actor.actor_id)
    view = await dal.availability_view(pid, include_notes=True)
    return {**view, "block": block}


async def _is_owner(actor: Actor, pid: str) -> bool:
    if actor.role != "host":
        return False
    prop = await dal.get_property(pid)
    if prop is None:
        raise dal.NotFound
    return prop["host_id"] == actor.id
