"""Placeholder for worker/agent processes that an owner has not implemented yet (Phase 1 only)."""

import asyncio
import logging

from .log import setup_logging


def run_idle(name: str, owner: str) -> None:
    setup_logging(name)
    logging.getLogger(name).info("%s is a Phase 1 stub (owner %s): idle until implemented", name, owner)

    async def _idle():
        while True:
            await asyncio.sleep(3600)

    try:
        asyncio.run(_idle())
    except KeyboardInterrupt:
        pass
