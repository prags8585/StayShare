"""FastAPI app factory used by every service (main.md Section 4.3)."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from .config import get_settings
from .db import close_all
from .errors import install_error_handlers
from .log import setup_logging
from .tracing import TraceMiddleware


def create_service_app(service_name: str | None = None, routers: Sequence[APIRouter] = (),
                       lifespan=None, version: str = "0.1.0") -> FastAPI:
    """Creates a FastAPI app with /health, trace middleware and the standard error handlers.

    `lifespan` (optional) is an async context manager factory taking the app, for startup work
    such as starting an EventProducer.
    """
    name = service_name or get_settings().service_name
    setup_logging(name)

    @asynccontextmanager
    async def _lifespan(app: FastAPI):
        if lifespan is not None:
            async with lifespan(app):
                yield
        else:
            yield
        await close_all()

    app = FastAPI(title=name, version=version, lifespan=_lifespan)
    install_error_handlers(app)
    app.add_middleware(TraceMiddleware)

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": name}

    for r in routers:
        app.include_router(r)
    return app
