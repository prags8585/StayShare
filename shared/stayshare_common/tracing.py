"""Trace propagation and step recording (main.md Sections 6.2 and 8).

- TraceMiddleware: reads or creates X-Trace-Id for every HTTP/WebSocket request, keeps it in a
  contextvar, echoes it in the response, and records one trace step per HTTP request.
- trace_step(): appends a document to Mongo `traces`. Best effort: tracing never breaks a request.
"""

from __future__ import annotations

import contextvars
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .config import get_settings
from .timeutil import utcnow

log = logging.getLogger("stayshare.tracing")

_trace_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)

TraceSink = Callable[[dict[str, Any]], Awaitable[None]]
_sink: TraceSink | None = None


def current_trace_id() -> str | None:
    return _trace_var.get()


def set_trace_id(trace_id: str | None) -> contextvars.Token:
    return _trace_var.set(trace_id)


def reset_trace_id(token: contextvars.Token) -> None:
    _trace_var.reset(token)


def normalize_trace_id(raw: str | None) -> str | None:
    """Accept a UUID in any common form (incl. nginx's 32-hex $request_id); return canonical UUID."""
    if not raw:
        return None
    try:
        return str(uuid.UUID(raw.strip()))
    except ValueError:
        return None


def set_trace_sink(sink: TraceSink | None) -> None:
    """Override where trace steps go (tests use an in-memory list)."""
    global _sink
    _sink = sink


async def _mongo_sink(doc: dict[str, Any]) -> None:
    from .db import get_mongo_db

    await get_mongo_db().traces.insert_one(doc)


async def trace_step(step: str, status: str = "OK", *, trace_id: str | None = None, latency_ms: float | None = None,
                     error: str | None = None, details: dict[str, Any] | None = None,
                     service: str | None = None) -> None:
    trace_id = trace_id or current_trace_id()
    if not trace_id:
        return
    s = get_settings()
    if not s.tracing_enabled and _sink is None:
        return
    doc = {
        "trace_id": trace_id,
        "service": service or s.service_name,
        "step": step,
        "status": status,
        "latency_ms": round(latency_ms, 2) if latency_ms is not None else None,
        "timestamp": utcnow(),
        "error": error,
        "details": details or {},
    }
    try:
        await (_sink or _mongo_sink)(doc)
    except Exception as e:  # noqa: BLE001 - tracing must never break the caller
        log.warning("trace_step failed: %s", e)


class TraceMiddleware:
    """Pure ASGI middleware so it works for both HTTP and WebSocket scopes."""

    def __init__(self, app, record_requests: bool = True):
        self.app = app
        self.record_requests = record_requests

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        trace_id = normalize_trace_id(headers.get("x-trace-id")) or str(uuid.uuid4())
        token = _trace_var.set(trace_id)
        start = time.perf_counter()
        status_code = {"value": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_code["value"] = message["status"]
                message = dict(message)
                message["headers"] = list(message.get("headers", [])) + [(b"x-trace-id", trace_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = scope.get("path", "")
            if self.record_requests and scope["type"] == "http" and path != "/health":
                code = status_code["value"]
                await trace_step(f"HTTP {scope.get('method', '')} {path}",
                                 "OK" if code < 500 else "ERROR", trace_id=trace_id,
                                 latency_ms=(time.perf_counter() - start) * 1000,
                                 details={"status_code": code})
            _trace_var.reset(token)
