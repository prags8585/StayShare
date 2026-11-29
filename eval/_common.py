"""Shared setup for the eval scripts: import the ai-service code and talk to the stack from the host."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "services" / "ai"))
# host-side ports (main.md 9.1); inside Docker the services use the default ones
os.environ.setdefault("MYSQL_URL", "mysql+aiomysql://stayshare:stayshare@localhost:13306/stayshare")
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27027")
os.environ.setdefault("TRACING_ENABLED", "false")

LABELS = HERE / "labels"


def load_requests() -> list[dict]:
    return json.loads((HERE / "requests.json").read_text())


def load_labels(name: str) -> dict[str, list[str]]:
    """{request_id: [property_id, ...]} in the labeler's order (index 0 = the human top pick)."""
    p = LABELS / name if name.endswith(".json") else LABELS / f"{name}.json"
    return json.loads(p.read_text())


async def requirements_for(r: dict) -> dict:
    """Deterministic parse (regex) so every benchmark run sees the same requirements."""
    from app.agents.parser import regex_parse, resolve_dates

    return resolve_dates(regex_parse(r["request_text"]), r["check_in"], None)
