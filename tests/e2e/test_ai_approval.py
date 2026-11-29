"""PDF 7.4 + 7.5.4 end to end: live stream, notification push, human approval rules, versions promote/rollback.

  * WS /ai/tasks/{id}/stream delivers the whole debate in order (status, plan, 3 opinions, challenges, votes,
    verdict, explanation, result) and the delivery latency is measured;
  * notification-service pushes ai.results to the guest's own channel;
  * only the guest who asked can decide; approving needs AWAITING_APPROVAL; EDITED must pick a top-10 home; deciding
    twice is refused; every decision is stored in ai_feedback and published to ai.approvals (plan step 8 closes);
  * a CANDIDATE version is never used until a person promotes it, and rollback brings v1 back.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime

import httpx
import pytest
import websockets
from ai_support import mongo, result, start, task, token, wait_done
from e2e_support import GATEWAY, future, require_stack

pytestmark = pytest.mark.integration
TEXT = "Two nights in Oakland for two people under $200 per night with wifi and a kitchen"
WS = GATEWAY.replace("http", "ws")


def post(tok: str, path: str, body: dict) -> httpx.Response:
    return httpx.post(f"{GATEWAY}{path}", json=body, headers={"Authorization": f"Bearer {tok}"}, timeout=10)


async def collect(task_id: str, tok: str, until: str = "result", timeout_s: float = 120) -> list[dict]:
    frames = []
    async with websockets.connect(f"{WS}/ai/tasks/{task_id}/stream?token={tok}") as ws:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            try:
                f = json.loads(await asyncio.wait_for(ws.recv(), end - time.monotonic()))
            except TimeoutError:
                break
            frames.append(f)
            if f["type"] == until:
                break
    return frames


async def notification(tok: str, timeout_s: float = 120) -> dict | None:
    async with websockets.connect(f"{WS}/ws?token={tok}") as ws:
        await ws.recv()  # connected
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            try:
                m = json.loads(await asyncio.wait_for(ws.recv(), end - time.monotonic()))
            except TimeoutError:
                return None
            if m.get("event_type") == "ai.results":
                return m
    return None


def test_stream_notification_and_approval_rules():
    require_stack()
    tok, other = token("guest7@stayshare.dev"), token("guest8@stayshare.dev")

    async def run():
        push = asyncio.create_task(notification(tok))
        await asyncio.sleep(0.5)
        s = start(tok, TEXT, future(140))
        frames = await collect(s["task_id"], tok)
        return s, frames, await push

    s, frames, push = asyncio.run(run())
    types = [f["type"] for f in frames]
    print(f"\nstream frames: {len(frames)} -> {sorted(set(types))}")
    for needed in ("status", "plan", "opinion", "challenge", "vote", "verdict", "explanation", "result"):
        assert needed in types, f"no {needed} frame: {types}"
    assert len({f["agent"] for f in frames if f["type"] == "opinion"}) == 3
    assert types.index("opinion") < types.index("challenge") < types.index("verdict") < types.index("result")
    lat = [(datetime.fromisoformat(f["ts"].replace("Z", "+00:00")) -
            datetime.fromisoformat(f["event_ts"].replace("Z", "+00:00"))).total_seconds() * 1000
           for f in frames if f.get("event_ts") and f["type"] in ("opinion", "challenge", "vote", "verdict")]
    print(f"stream delivery latency ms: median {sorted(lat)[len(lat) // 2]:.0f}, max {max(lat):.0f}")
    assert push and push["channel"].startswith("user:") and push["payload"]["task_id"] == s["task_id"]
    print(f"notification-service pushed ai.results to {push['channel']}")

    r = result(tok, s["task_id"])
    top10, rec = r["top10"], r["recommended_property_id"]
    alt = next(p for p in top10 if p != rec)
    assert post(other, f"/ai/tasks/{s['task_id']}/approve", {}).status_code == 403
    assert post(tok, f"/ai/tasks/{s['task_id']}/reject", {"reason": ""}).status_code == 400
    bad = post(tok, f"/ai/tasks/{s['task_id']}/approve", {"edited_property_id": "00000000-0000-4000-8000-000000000000"})
    assert bad.status_code == 400
    ok = post(tok, f"/ai/tasks/{s['task_id']}/approve", {"edited_property_id": alt, "reason": "closer to my friends"})
    assert ok.status_code == 200 and ok.json()["decision"] == "EDITED"
    again = post(tok, f"/ai/tasks/{s['task_id']}/approve", {})
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_TRANSITION"
    fb = mongo().ai_feedback.find_one({"task_id": s["task_id"]})
    assert fb["decision"] == "EDITED" and fb["edited_property_id"] == alt and fb["reason"] == "closer to my friends"
    for _ in range(30):  # the chair consumes ai.approvals and closes plan step 8
        t = task(tok, s["task_id"])
        if t["plan"]["steps"][7]["status"] == "DONE":
            break
        time.sleep(0.5)
    assert t["status"] == "EDITED" and t["plan"]["steps"][7]["status"] == "DONE", t["plan"]["steps"][7]

    s2 = start(tok, TEXT, future(141))
    pre = post(tok, f"/ai/tasks/{s2['task_id']}/approve", {})
    assert pre.status_code == 409  # cannot approve before the debate finished
    wait_done(tok, s2["task_id"])
    assert post(tok, f"/ai/tasks/{s2['task_id']}/reject", {"reason": "too expensive"}).json()["decision"] == "REJECTED"
    assert task(tok, s2["task_id"])["status"] == "REJECTED"


def test_candidate_version_needs_a_person_and_can_roll_back():
    require_stack()
    tok = token("guest9@stayshare.dev")
    db = mongo()
    v1 = db.agent_versions.find_one({"version": "matcher-v1"})
    db.agent_versions.delete_many({"version": "matcher-vtest"})
    db.agent_versions.insert_one({"version": "matcher-vtest", "agent": "matcher", "status": "CANDIDATE",
                                  "config": {**v1["config"], "weights": {"amenities": 0.2, "price": 0.6,
                                                                          "rating": 0.1, "location": 0.1}},
                                  "metrics": {}, "created_at": datetime.now(UTC)})
    try:
        s = start(tok, TEXT, future(142))
        assert task(tok, s["task_id"])["agent_versions"]["matcher"] == "matcher-v1"  # a candidate is never used
        assert post(tok, "/ai/versions/matcher-vtest/promote", {"approved_by": ""}).status_code == 400
        p = post(tok, "/ai/versions/matcher-vtest/promote", {"approved_by": "Karthik (e2e test)"})
        assert p.status_code == 200 and p.json()["status"] == "ACTIVE"
        assert db.agent_versions.find_one({"version": "matcher-v1"})["status"] == "RETIRED"
        s2 = start(tok, TEXT, future(143))
        assert task(tok, s2["task_id"])["agent_versions"]["matcher"] == "matcher-vtest"
        rb = post(tok, "/ai/versions/matcher-vtest/rollback", {"approved_by": "Karthik (e2e test)"})
        assert rb.status_code == 200 and rb.json()["active"] == "matcher-v1"  # the version it replaced
        # rollback must never activate another CANDIDATE (bug found 2026-11-28 when matcher-v2 existed)
        active = [v["version"] for v in db.agent_versions.find({"agent": "matcher", "status": "ACTIVE"})]
        assert active == ["matcher-v1"], active
        s3 = start(tok, TEXT, future(144))
        assert task(tok, s3["task_id"])["agent_versions"]["matcher"] == "matcher-v1"
        for x in (s, s2, s3):
            wait_done(tok, x["task_id"])
        print("\ncandidate unused -> promoted by a person -> used -> rolled back -> v1 used again")
    finally:  # restore: remove the test version, v1 active, every real candidate stays a candidate
        db.agent_versions.delete_many({"version": "matcher-vtest"})
        db.agent_versions.update_one({"version": "matcher-v1"}, {"$set": {"status": "ACTIVE"}})
