"""WebSocket endpoint and stats for notification-service (main.md 8.5).

    ws://localhost:8080/ws?token=<jwt>
    client -> server  {"action": "subscribe" | "unsubscribe", "channel": "property:<id>" | "thread:<id>"}
                      {"action": "ping"}
    server -> client  {"channel", "event_type", "trace_id", "event_timestamp", "sent_at", "payload"}   (a push)
                      {"type": "subscribed" | "unsubscribed" | "pong" | "error", ...}                  (control)
Control frames carry no "channel" key, so the browser helper never mistakes them for a push.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app import dal
from app.service import Hub, hub, own_user_channel, parse_channel
from stayshare_common.auth import decode_token
from stayshare_common.errors import ApiError

router = APIRouter(tags=["notification-service"])
log = logging.getLogger("notification-service.ws")

CLOSE_UNAUTHENTICATED = 4401


async def control(ws: WebSocket, type_: str, **fields) -> None:
    await ws.send_text(json.dumps({"type": type_, **fields}))


async def can_subscribe(kind: str, ident: str, actor_id: str) -> str | None:
    """None if allowed, else the reason."""
    if kind == "user":
        return None if own_user_channel(ident, actor_id) else "You can only subscribe to your own user channel"
    if kind == "thread":
        members = await dal.thread_participants(ident)
        if members is None:
            return "Thread not found"
        return None if actor_id in members else "You are not part of this conversation"
    return None  # property:<id> is public (it only carries dates, see service.PUBLIC_BOOKING_FIELDS)


async def handle_frame(ws: WebSocket, conn, raw: str, target: Hub) -> None:
    try:
        msg = json.loads(raw)
        action = msg["action"]
    except (ValueError, KeyError, TypeError):
        await control(
            ws,
            "error",
            code="VALIDATION_ERROR",
            message='Send JSON like {"action": "subscribe", "channel": "property:<id>"}',
        )
        return
    if action == "ping":
        await control(ws, "pong")
        return
    if action not in ("subscribe", "unsubscribe"):
        await control(ws, "error", code="VALIDATION_ERROR", message=f"Unknown action {action!r}")
        return
    channel = str(msg.get("channel", ""))
    parsed = parse_channel(channel)
    if parsed is None:
        await control(
            ws,
            "error",
            code="VALIDATION_ERROR",
            channel_requested=channel,
            message="channel must be property:<id>, thread:<id> or user:<your id>",
        )
        return
    if action == "unsubscribe":
        target.unsubscribe(conn, channel)
        await control(ws, "unsubscribed", subscription=channel)
        return
    reason = await can_subscribe(parsed[0], parsed[1], conn.actor_id)
    if reason:
        await control(ws, "error", code="FORBIDDEN", channel_requested=channel, message=reason)
    elif not target.subscribe(conn, channel):
        await control(ws, "error", code="RATE_LIMITED", channel_requested=channel, message="Too many subscriptions")
    else:
        await control(ws, "subscribed", subscription=channel)


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str | None = None):
    await ws.accept()
    try:
        actor = decode_token(token or "")
    except ApiError:
        await ws.close(code=CLOSE_UNAUTHENTICATED, reason="Invalid or missing token")
        return
    conn = hub.register(ws, actor.id)
    try:
        await control(ws, "connected", subscription=f"user:{actor.id}", actor_id=actor.actor_id)
        while True:
            await handle_frame(ws, conn, await ws.receive_text(), hub)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001 - a broken socket must never take the service down
        log.info("websocket for %s ended: %s", actor.actor_id, e)
    finally:
        hub.remove(conn)  # disconnect: forget every subscription; the browser resubscribes when it reconnects


@router.get("/ws/stats")
async def stats():
    """Connections, pushes and push latency (event timestamp to socket write). Used as evidence in evidence/realtime."""
    return hub.stats.snapshot(hub)
