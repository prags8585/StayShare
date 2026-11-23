"""HTTP endpoints for messaging-service (main.md 8.4). Validate -> call service -> respond."""

from fastapi import APIRouter, Depends, Header

from app import service
from app.schemas import (
    ByUser,
    ListMessages,
    MarkRead,
    Message,
    MessageList,
    OpenThread,
    SendMessage,
    Thread,
    ThreadList,
    ThreadRef,
    Updated,
)
from stayshare_common.auth import Actor, require_role

router = APIRouter(tags=["messaging-service"])
Anyone = require_role("guest", "host")


@router.post("/threads/open", response_model=Thread)
async def open_thread(body: OpenThread, actor: Actor = Depends(Anyone)):
    return await service.open_thread(actor, body.property_id, body.other_user_id, body.reservation_id)


@router.post("/threads/get", response_model=Thread)
async def get_thread(body: ThreadRef, actor: Actor = Depends(Anyone)):
    return await service.get_thread(actor, body.thread_id)


@router.post("/threads/byUser", response_model=ThreadList)
async def threads_by_user(body: ByUser, actor: Actor = Depends(Anyone)):
    return {"items": await service.threads_by_user(actor, body.user_id, body.limit)}


@router.post("/messages/list", response_model=MessageList)
async def list_messages(body: ListMessages, actor: Actor = Depends(Anyone)):
    return await service.list_messages(actor, body.thread_id, body.before, body.limit)


@router.post("/messages/send", response_model=Message, status_code=201)
async def send(
    body: SendMessage, actor: Actor = Depends(Anyone), key: str | None = Header(default=None, alias="Idempotency-Key")
):
    return await service.send(actor, body.thread_id, body.message_text, key)


@router.post("/messages/markRead", response_model=Updated)
async def mark_read(body: MarkRead, actor: Actor = Depends(Anyone)):
    return {"updated": await service.mark_read(actor, body.thread_id, body.up_to_message_id)}
