"""Helpers for the AI end-to-end tests: they drive the REAL stack (gateway, Kafka, 6 agent containers, Mongo).

Run with `make itest` (or `pytest -m integration tests/e2e -s`) after `make up && make seed`.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pymongo
from e2e_support import GATEWAY, PASSWORD

TERMINAL = {"AWAITING_APPROVAL", "APPROVED", "EDITED", "REJECTED", "FAILED", "TIMED_OUT"}


def mongo():
    return pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]


def token(email: str, role: str = "guest") -> str:
    r = httpx.post(f"{GATEWAY}/auth/login", json={"email": email, "password": PASSWORD, "role": role}, timeout=10)
    r.raise_for_status()
    return r.json()["access_token"]


def start(tok: str, text: str, check_in: str | None = None, debug: dict | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"request_text": text}
    if check_in:
        body["check_in"] = check_in
    if debug:
        body["debug"] = debug
    r = httpx.post(f"{GATEWAY}/ai/requests", json=body, headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert r.status_code == 202, r.text
    return r.json()


def task(tok: str, task_id: str) -> dict[str, Any]:
    return httpx.get(f"{GATEWAY}/ai/tasks/{task_id}", headers={"Authorization": f"Bearer {tok}"}, timeout=10).json()


def result(tok: str, task_id: str) -> dict[str, Any]:
    return httpx.get(f"{GATEWAY}/ai/results/{task_id}", headers={"Authorization": f"Bearer {tok}"},
                     timeout=10).json()


def wait_done(tok: str, task_id: str, timeout_s: float = 240) -> dict[str, Any]:
    end = time.monotonic() + timeout_s
    t: dict[str, Any] = {}
    while time.monotonic() < end:
        t = task(tok, task_id)
        if t.get("status") in TERMINAL:
            return t
        time.sleep(1)
    raise AssertionError(f"task {task_id} still {t.get('status')} after {timeout_s} s")


def rebuild(tok: str, task_id: str) -> dict[str, Any]:
    return httpx.get(f"{GATEWAY}/ai/tasks/{task_id}/rebuild", headers={"Authorization": f"Bearer {tok}"},
                     timeout=10).json()
