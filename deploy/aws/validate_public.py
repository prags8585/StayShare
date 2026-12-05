"""Exercise the complete public demo API, preserving status evidence without recording passwords or JWTs.

Creates isolated demo accounts/listings and cancels its bookings. It retains these records for trace inspection.
Run only against your own AWS demo deployment. Requires the existing httpx and websockets dependencies.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
import websockets
from jmeter_aws import target


async def validate(url: str, output: Path) -> None:
    target(url)
    records = []
    output.parent.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex[:10]
    pw = secrets.token_hex(16)
    async with httpx.AsyncClient(base_url=url, timeout=60) as c:
        async def call(path, body=None, token=None, expected=200, key=False):
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            if key:
                headers["Idempotency-Key"] = f"aws-{uuid.uuid4()}"
            r = await (c.get(path, headers=headers) if body is None else c.post(path, json=body, headers=headers))
            records.append({"path": path, "status": r.status_code, "expected": expected,
                            "ok": r.status_code == expected, "trace_id": r.headers.get("x-trace-id")})
            output.write_text(json.dumps({"url": url, "checks": records}, indent=2))
            assert r.status_code == expected, f"{path}: HTTP {r.status_code}, expected {expected}"
            return r.json()

        async def account(role):
            email = f"aws-{role}-{name}@test.dev"
            fields = {"name": "AWS demo host"} if role == "host" else {"first_name": "AWS", "last_name": "Demo"}
            person = await call(f"/{'hosts' if role == 'host' else 'guests'}/create",
                                {**fields, "email": email, "password": pw}, expected=201)
            auth = await call("/auth/login", {"email": email, "password": pw, "role": role})
            return person, auth["access_token"]

        await call("/health")
        page = await c.get("/", headers={"Accept": "text/html"})
        assert page.status_code == 200 and '<div id="root"' in page.text, "Frontend did not load"
        await call("/properties/search", {}, expected=401)
        host, ht = await account("host")
        guest, gt = await account("guest")
        prop = await call("/properties/create", {"title": f"AWS validation {name}", "property_type": "HOUSE",
            "city": "San Jose", "capacity": 4, "nightly_price": 100, "amenities": ["wifi", "parking"]}, ht, 201)
        pid = prop["property_id"]
        await call("/properties/get", {"property_id": pid}, gt)
        for strategy in ("mysql", "mongo"):
            # Wait for the asynchronous Mongo search projection before declaring parity.
            for _ in range(30):
                found = await call("/properties/search", {"host_id": host["host_id"], "strategy": strategy}, gt)
                if any(p["property_id"] == pid for p in found["items"]):
                    break
                await asyncio.sleep(1)
            else:
                raise AssertionError(f"{strategy} search did not include the created property")
        proto, hostname, port = target(url)
        wsroot = f"{'wss' if proto == 'https' else 'ws'}://{hostname}:{port}"
        ci = date.today() + timedelta(days=250)

        async def booking(offset):
            body = {"property_id": pid, "guest_count": 2,
                    "check_in": str(ci + timedelta(days=offset)), "check_out": str(ci + timedelta(days=offset + 2))}
            accepted = await call("/bookings/request", body, gt, 202, True)
            rid = accepted["reservation_id"]
            for _ in range(60):
                r = await call("/bookings/get", {"reservation_id": rid}, gt)
                if r["status"] != "PROCESSING":
                    assert r["status"] == "PENDING", "Booking worker did not create a PENDING reservation"
                    return rid
                await asyncio.sleep(1)
            raise AssertionError("Booking worker timeout")

        async with websockets.connect(f"{wsroot}/ws?token={quote(gt)}", open_timeout=15) as ws:
            await ws.send(json.dumps({"action": "subscribe", "channel": f"property:{pid}"}))
            rid = await booking(0)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                frame = json.loads(await asyncio.wait_for(ws.recv(), 10))
                if (frame.get("event_type") == "booking.pending"
                        and frame.get("payload", {}).get("reservation_id") == rid):
                    records.append({"check": "Kafka booking.pending -> WebSocket", "ok": True})
                    break
            else:
                raise AssertionError("Booking notification did not arrive")
        confirmed = await call("/bookings/approve", {"reservation_id": rid}, ht, key=True)
        assert confirmed["status"] == "CONFIRMED"
        await call("/bookings/request", {"property_id": pid, "guest_count": 2,
            "check_in": str(ci), "check_out": str(ci + timedelta(days=2))}, gt, 409, True)
        cancelled = await call("/bookings/cancel", {"reservation_id": rid, "reason": "AWS verification complete"},
                               gt, key=True)
        assert cancelled["status"] == "CANCELLED"
        declined = await call("/bookings/decline", {"reservation_id": await booking(10)}, ht, key=True)
        assert declined["status"] == "DECLINED"
        # Exercise competing requests through the public API. Count fast 409s and asynchronous rejections.
        race_body = {"property_id": pid, "guest_count": 2, "check_in": str(ci + timedelta(days=20)),
                     "check_out": str(ci + timedelta(days=22))}
        async def race():
            return await c.post("/bookings/request", json=race_body,
                headers={"Authorization": f"Bearer {gt}", "Idempotency-Key": f"aws-race-{uuid.uuid4()}"})
        races = await asyncio.gather(*(race() for _ in range(5)))
        assert all(r.status_code in (202, 409) for r in races)
        winners = []
        for r in races:
            if r.status_code == 409:
                continue
            race_id = r.json()["reservation_id"]
            for _ in range(60):
                item = await call("/bookings/get", {"reservation_id": race_id}, gt)
                if item["status"] in ("PENDING", "REJECTED"):
                    break
                await asyncio.sleep(1)
            assert item["status"] in ("PENDING", "REJECTED")
            if item["status"] == "PENDING":
                winners.append(race_id)
        assert len(winners) == 1, "Double-booking invariant failed"
        records.append({"check": "5 concurrent booking requests, one winner", "ok": True})
        await call("/bookings/cancel", {"reservation_id": winners[0], "reason": "Race verification complete"},
                   gt, key=True)
        thread = await call("/threads/open", {"property_id": pid, "other_user_id": host["host_id"]}, gt)
        sent = await call("/messages/send", {"thread_id": thread["thread_id"], "message_text": "AWS demo message"},
                          gt, 201, True)
        messages = await call("/messages/list", {"thread_id": thread["thread_id"]}, ht)
        assert any(m["message_id"] == sent["message_id"] for m in messages["items"])
        await call("/reviews/byProperty", {"property_id": pid}, gt)
        await call("/analytics/platform", token=ht)
        await call("/analytics/host/dashboard?host_id=" + host["host_id"], token=ht)
        await call("/analytics/guest/dashboard?guest_id=" + guest["guest_id"], token=gt)
        task = await call("/ai/requests", {"request_text": "San Jose, 2 guests, 2 nights under $250 with wifi",
            "check_in": str(ci + timedelta(days=40)), "check_out": str(ci + timedelta(days=42))}, gt, 202)
        for _ in range(120):
            status = await call("/ai/tasks/" + task["task_id"], token=gt)
            if status["status"] in ("AWAITING_APPROVAL", "FAILED", "TIMED_OUT"):
                break
            await asyncio.sleep(1)
        assert status["status"] == "AWAITING_APPROVAL", f"AI failed: {status['status']}"
        await call("/ai/results/" + task["task_id"], token=gt)
        await call(f"/ai/tasks/{task['task_id']}/approve", {"reason": "AWS validation"}, gt)
        records.append({"check": "AI parser source", "method": status.get("parser_method"), "ok": True})
        # A fresh listing for a later JMeter booking run, deliberately isolated from the verification dates.
        load_prop = await call("/properties/create", {"title": f"AWS JMeter {name}", "property_type": "HOUSE",
            "city": "San Jose", "capacity": 4, "nightly_price": 100}, ht, 201)
    output.write_text(json.dumps({"url": url, "verified_at": datetime.now(UTC).isoformat(), "checks": records,
        "jmeter_property_id": load_prop["property_id"],
        "limits": ["Review listing checked; review creation requires a completed seeded stay",
                   "Browser rendering and user interactions require separate browser inspection",
                   "Container health, seeds and Kafka lag require host-side checks"]}, indent=2))
    print(f"Public API verification passed. Evidence: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, default=Path("deploy/aws/results/public-validation.json"))
    args = parser.parse_args()
    asyncio.run(validate(args.url.rstrip("/"), args.output))
