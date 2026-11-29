"""HTTP endpoints for analytics-service (main.md 8.4). Validate -> call service -> respond."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from app import service
from app.schemas import Ingest
from stayshare_common.auth import Actor, get_current_actor, require_role

router = APIRouter(tags=["analytics-service"])


@router.post("/events/ingest", status_code=202)
async def ingest(body: Ingest, actor: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.ingest(body.model_dump(), actor)


@router.get("/analytics/properties/top")
async def top(metric: Literal["views", "bookings", "saves"] = "views", days: int = Query(30, ge=1, le=3650),
              limit: int = Query(10, ge=1, le=100), _: Actor = Depends(get_current_actor)) -> list[dict[str, Any]]:
    return await service.top_properties(metric, days, limit)


@router.get("/analytics/funnel")
async def funnel(host_id: str | None = None, days: int = Query(30, ge=1, le=3650),
                 actor: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    if host_id:
        if actor.role == "host" and actor.id != host_id:
            from stayshare_common.errors import ApiError

            raise ApiError(403, "FORBIDDEN", "Hosts can only see their own funnel")
        from app import dal

        return {"host_id": host_id, "days": days, **await service.funnel(await dal.host_property_ids(host_id), days)}
    return {"host_id": None, "days": days, **await service.funnel(None, days)}


@router.get("/analytics/geo")
async def geo(days: int = Query(30, ge=1, le=3650), _: Actor = Depends(get_current_actor)) -> list[dict[str, Any]]:
    return await service.geo(days)


@router.get("/analytics/host/dashboard")
async def host_dashboard(host_id: str, days: int = Query(30, ge=1, le=3650),
                         actor: Actor = Depends(require_role("host"))) -> dict[str, Any]:
    return await service.host_dashboard(host_id, actor, days)


@router.get("/analytics/guest/dashboard")
async def guest_dashboard(guest_id: str, actor: Actor = Depends(require_role("guest"))) -> dict[str, Any]:
    return await service.guest_dashboard(guest_id, actor)


@router.get("/analytics/platform")
async def platform(_: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.platform()


@router.get("/analytics/ai")
async def ai(limit: int = Query(200, ge=1, le=2000), _: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.ai_dashboard(limit)


@router.get("/analytics/traces")
async def traces(limit: int = Query(30, ge=1, le=200), kind: str | None = Query(None, pattern=r"^[a-z.]+$"),
                 _: Actor = Depends(get_current_actor)) -> list[dict[str, Any]]:
    """Extra: recent traces for the trace explorer's search page (kind = event-type prefix, e.g. booking)."""
    return await service.recent_traces(limit, kind)


@router.get("/analytics/traces/{trace_id}")
async def trace(trace_id: str, _: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.trace(trace_id)
