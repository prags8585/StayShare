"""HTTP + WebSocket endpoints for ai-service (main.md 8.4). Validate -> call service/dal -> respond."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, WebSocket

from app import dal, service
from app.api import stream
from app.harness.rebuild import rebuild_verdict
from app.schemas import Accepted, AiRequest, Approve, Decision, Promote, Reject
from stayshare_common.auth import Actor, get_current_actor, require_role

router = APIRouter(tags=["ai-service"])


@router.post("/ai/requests", response_model=Accepted, status_code=202)
async def create(body: AiRequest, actor: Actor = Depends(require_role("guest")),
                 batch: str | None = Query(default=None, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")):
    """`?batch=hitl-1` tags the task, so the human-in-the-loop study can find exactly its own tasks."""
    return await service.create_task(body, actor, batch)


@router.post("/ai/recommend")
async def recommend(body: AiRequest, mode: Literal["B", "S", "SR"] = "B",
                    _: Actor = Depends(require_role("guest"))) -> dict[str, Any]:
    """Synchronous recommendation (no Kafka): the baseline of the presentation comparison (slides 5-6)."""
    return await service.recommend_sync(body, mode)


@router.get("/ai/mine")
async def mine(status: str | None = None, limit: int = Query(default=50, ge=1, le=200),
               actor: Actor = Depends(require_role("guest"))) -> list[dict[str, Any]]:
    return await service.my_tasks(actor, status, limit)


@router.get("/ai/tasks/{task_id}")
async def get_task(task_id: str, actor: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.task_view(task_id, actor)


@router.get("/ai/tasks")
async def by_trace(trace_id: str = Query(min_length=8), actor: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.task_by_trace(trace_id, actor)


@router.get("/ai/results/{task_id}")
async def get_result(task_id: str, actor: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.result_view(task_id, actor)


@router.post("/ai/tasks/{task_id}/approve", response_model=Decision)
async def approve(task_id: str, body: Approve, actor: Actor = Depends(require_role("guest"))):
    return await service.decide(task_id, actor, "APPROVED", body, body.reason)


@router.post("/ai/tasks/{task_id}/reject", response_model=Decision)
async def reject(task_id: str, body: Reject, actor: Actor = Depends(require_role("guest"))):
    return await service.decide(task_id, actor, "REJECTED", None, body.reason)


@router.get("/ai/tasks/{task_id}/rebuild")
async def rebuild(task_id: str, actor: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    """Extra: recompute the verdict from the stored debate messages alone and compare (PDF 7.2)."""
    t = await service.task_view(task_id, actor)
    return await rebuild_verdict(t["trace_id"])


@router.get("/ai/versions")
async def versions(_: Actor = Depends(get_current_actor)) -> list[dict[str, Any]]:
    return await dal.list_versions()


@router.post("/ai/versions/{version}/promote")
async def promote(version: str, body: Promote, _: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.promote(version, body.approved_by, body.reason)


@router.post("/ai/versions/{version}/rollback")
async def rollback(version: str, body: Promote, _: Actor = Depends(get_current_actor)) -> dict[str, Any]:
    return await service.rollback(version, body.approved_by, body.reason)


@router.get("/ai/stream/stats")
async def stream_stats() -> dict[str, Any]:
    return {**stream.stats, "open_tasks": len(stream._subscribers)}


@router.websocket("/ai/tasks/{task_id}/stream")
async def task_stream(ws: WebSocket, task_id: str, token: str | None = None):
    await stream.stream(ws, task_id, token)
