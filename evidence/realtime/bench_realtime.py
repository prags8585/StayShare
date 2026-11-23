"""Phase 4 evidence: real-time booking state (PDF 13.4), live messages, reviews, duplicate handling, reconnect.

    .venv/Scripts/python evidence/realtime/bench_realtime.py --bookings 20 --messages 40

Needs the stack up and seeded (docker compose up -d). Everything goes through the gateway on :8080 with real
WebSockets, real Kafka and the real booking-worker. Creates a throw-away property, guests and reservation and
removes them afterwards. Writes results.json, results.md and ws_frames.jsonl (the frames one browser received)
next to this file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pymongo
import pymysql
import websockets

HERE = Path(__file__).parent
GW = "http://localhost:8080"
WS = "ws://localhost:8080/ws"
PW = "password123"


def pct(v: list[float], p: float) -> float | None:
    if not v:
        return None
    v = sorted(v)
    return round(v[min(len(v) - 1, int(len(v) * p))], 1)


def summary(v: list[float]) -> dict:
    return {
        "n": len(v),
        "p50_ms": pct(v, 0.5),
        "p95_ms": pct(v, 0.95),
        "max_ms": round(max(v), 1) if v else None,
        "mean_ms": round(statistics.mean(v), 1) if v else None,
    }


class Browser:
    """One browser tab: a WebSocket plus a log of every frame with its arrival time (host clock)."""

    def __init__(self, name: str, token: str):
        self.name, self.token = name, token
        self.frames: list[tuple[float, dict]] = []
        self.ws = None
        self._reader = None

    async def open(self) -> None:
        self.ws = await websockets.connect(f"{WS}?token={self.token}")
        self._reader = asyncio.create_task(self._read())
        await self.wait(lambda f: f.get("type") == "connected")

    async def _read(self) -> None:
        try:
            async for raw in self.ws:
                self.frames.append((time.perf_counter(), json.loads(raw)))
        except Exception:  # noqa: BLE001 - closed
            pass

    async def send(self, **msg) -> None:
        await self.ws.send(json.dumps(msg))

    async def subscribe(self, channel: str) -> None:
        n = len(self.frames)
        await self.send(action="subscribe", channel=channel)
        await self.wait(lambda f: f.get("subscription") == channel and f.get("type") == "subscribed", start=n)

    async def wait(self, pred, timeout: float = 8.0, start: int = 0):
        """The first frame (from index `start`) matching `pred`, with its arrival time."""
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            for t, f in self.frames[start:]:
                if pred(f):
                    return t, f
            await asyncio.sleep(0.005)
        raise TimeoutError(f"{self.name}: no matching frame in {timeout}s")

    def pushes(self, channel: str | None = None, event_type: str | None = None, **payload) -> list[dict]:
        out = []
        for _, f in self.frames:
            if (
                "channel" not in f
                or (channel and f["channel"] != channel)
                or (event_type and f["event_type"] != event_type)
            ):
                continue
            if all(f["payload"].get(k) == v for k, v in payload.items()):
                out.append(f)
        return out

    async def close(self) -> None:
        if self.ws:
            await self.ws.close()
        if self._reader:
            await self._reader


def mysql():
    return pymysql.connect(
        host="localhost", port=13306, user="stayshare", password="stayshare", database="stayshare", autocommit=True
    )


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bookings", type=int, default=20)
    ap.add_argument("--messages", type=int, default=40)
    a = ap.parse_args()
    tag = uuid.uuid4().hex[:6]
    results: dict = {"checks": {}}
    ok = results["checks"]
    http = httpx.AsyncClient(base_url=GW, timeout=30)
    pid = None
    browsers: list[Browser] = []
    mdb = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]

    async def login(role: str, email: str) -> tuple[dict[str, str], str]:
        r = await http.post("/auth/login", json={"email": email, "password": PW, "role": role})
        r.raise_for_status()
        tok = r.json()["access_token"]
        return {"Authorization": f"Bearer {tok}"}, tok

    async def new_guest(i: int):
        email = f"ztest-rt-{tag}-{i}@test.dev"
        r = await http.post(
            "/guests/create", json={"first_name": f"RT{i}", "last_name": "Tester", "email": email, "password": PW}
        )
        r.raise_for_status()
        h, tok = await login("guest", email)
        return h, tok, r.json()["guest_id"]

    try:
        host_h, host_tok = await login("host", "host4@stayshare.dev")
        host_id = json.loads(__import__("base64").urlsafe_b64decode(host_tok.split(".")[1] + "==="))["sub"].split(":")[
            1
        ]
        pid = (
            await http.post(
                "/properties/create",
                headers=host_h,
                json={
                    "title": f"ZRT {tag} loft",
                    "property_type": "APARTMENT",
                    "city": "Santa Cruz",
                    "capacity": 3,
                    "nightly_price": 120,
                    "cleaning_fee": 30,
                },
            )
        ).json()["property_id"]
        (g1_h, g1_tok, g1), (g2_h, g2_tok, g2), (g3_h, g3_tok, g3) = [await new_guest(i) for i in (1, 2, 3)]

        watcher = Browser("guest1-watching", g1_tok)  # browser 1: just looking at the property
        booker = Browser("guest2-booking", g2_tok)  # browser 2: books
        host_b = Browser("host", host_tok)
        browsers += [watcher, booker, host_b]
        for b in browsers:
            await b.open()
        await watcher.subscribe(f"property:{pid}")

        # ------------------------------------------------------------------ 1. PDF 13.4: two browsers, one property
        print("1/5 real-time booking state...", flush=True)
        start_day = date.today() + timedelta(days=900)
        seen_by_watcher, produce_to_watch = [], []
        first_window = None
        for i in range(a.bookings):
            ci = start_day + timedelta(days=4 * i)
            co = ci + timedelta(days=3)
            n_before = len(watcher.frames)
            t0 = time.perf_counter()
            r = await http.post(
                "/bookings/request",
                headers={**g2_h, "Idempotency-Key": f"rt-{tag}-b{i}"},
                json={"property_id": pid, "check_in": ci.isoformat(), "check_out": co.isoformat(), "guest_count": 2},
            )
            assert r.status_code == 202, r.text
            t_ack = time.perf_counter()
            t, f = await watcher.wait(
                lambda f, ci=ci: f.get("event_type") == "booking.pending"
                and f["payload"].get("check_in") == ci.isoformat(),
                start=n_before,
            )
            seen_by_watcher.append((t - t0) * 1000)
            ev = datetime.fromisoformat(f["event_timestamp"].replace("Z", "+00:00"))
            sent = datetime.fromisoformat(f["sent_at"].replace("Z", "+00:00"))
            produce_to_watch.append((sent - ev).total_seconds() * 1000)
            if i == 0:
                first_window = (ci, co, f, (t_ack - t0) * 1000)
        ci, co, frame, ack_ms = first_window
        ok["watcher_saw_dates_without_refresh"] = True
        ok["property_channel_hides_who_and_price"] = (
            "guest_id" not in frame["payload"] and "total_price" not in frame["payload"]
        )
        # the calendar the date picker draws from: the dates are taken
        av = (
            await http.post("/properties/availability", headers=g1_h, json={"property_id": pid, "action": "get"})
        ).json()
        ok["availability_lists_booked_dates"] = any(t["check_in"] == ci.isoformat() for t in av["taken_ranges"])
        # guest 1 submits for the dates that were just taken
        stale = await http.post(
            "/bookings/request",
            headers={**g1_h, "Idempotency-Key": f"rt-{tag}-stale"},
            json={"property_id": pid, "check_in": ci.isoformat(), "check_out": co.isoformat(), "guest_count": 2},
        )
        ok["stale_submit_rejected_409_with_message"] = (
            stale.status_code == 409 and stale.json()["error"]["code"] == "DATE_CONFLICT"
        )
        results["stale_submit"] = {"status": stale.status_code, "message": stale.json()["error"]["message"]}
        results["booking_to_watcher_ms"] = summary(seen_by_watcher)
        results["server_event_to_push_ms"] = summary(produce_to_watch)

        # ------------------------------------------------------------------ 2. messages
        print("2/5 live messages...", flush=True)
        th = (
            await http.post("/threads/open", headers=g2_h, json={"property_id": pid, "other_user_id": host_id})
        ).json()
        tid = th["thread_id"]
        await host_b.subscribe(f"thread:{tid}")
        lat_http, lat_event = [], []
        for i in range(a.messages):
            n0 = len(host_b.frames)
            t0 = time.perf_counter()
            r = await http.post(
                "/messages/send",
                headers={**g2_h, "Idempotency-Key": f"rt-{tag}-m{i}"},
                json={"thread_id": tid, "message_text": f"message {i}"},
            )
            assert r.status_code == 201, r.text
            mid = r.json()["message_id"]
            t, f = await host_b.wait(
                lambda f, mid=mid: f.get("channel") == f"thread:{tid}" and f["payload"].get("message_id") == mid,
                start=n0,
            )
            lat_http.append((t - t0) * 1000)
            lat_event.append(
                (
                    datetime.fromisoformat(f["sent_at"].replace("Z", "+00:00"))
                    - datetime.fromisoformat(f["event_timestamp"].replace("Z", "+00:00"))
                ).total_seconds()
                * 1000
            )
        results["message_send_to_receiver_ms"] = summary(lat_http)
        results["message_event_to_push_ms"] = summary(lat_event)

        # duplicates: the same Idempotency-Key three times, the receiver must be notified once
        dup_key = f"rt-{tag}-dup"
        ids = set()
        for _ in range(3):
            r = await http.post(
                "/messages/send",
                headers={**g2_h, "Idempotency-Key": dup_key},
                json={"thread_id": tid, "message_text": "only once please"},
            )
            ids.add(r.json()["message_id"])
        await asyncio.sleep(1.5)
        dup_id = next(iter(ids))
        thread_frames = host_b.pushes(f"thread:{tid}", "message.sent", message_id=dup_id)
        user_frames = host_b.pushes(f"user:{host_id}", "message.sent", message_id=dup_id)
        stored = (await http.post("/messages/list", headers=host_h, json={"thread_id": tid, "limit": 50})).json()[
            "items"
        ]
        ok["duplicate_send_one_message_stored"] = len(ids) == 1 and sum(m["message_id"] == dup_id for m in stored) == 1
        ok["duplicate_send_one_notification"] = len(thread_frames) == 1 and len(user_frames) == 1
        results["duplicate_message"] = {
            "sends": 3,
            "stored": len(ids),
            "thread_frames": len(thread_frames),
            "user_frames": len(user_frames),
        }
        # privacy: guest 3 cannot read the thread or listen to it
        ok["outsider_cannot_read_thread"] = (
            await http.post("/messages/list", headers=g3_h, json={"thread_id": tid})
        ).status_code == 403
        outsider = Browser("outsider", g3_tok)
        browsers.append(outsider)
        await outsider.open()
        n = len(outsider.frames)
        await outsider.send(action="subscribe", channel=f"thread:{tid}")
        _, deny = await outsider.wait(lambda f: f.get("type") == "error", start=n)
        ok["outsider_cannot_listen_to_thread"] = deny["code"] == "FORBIDDEN"

        # ------------------------------------------------------------------ 3. reviews
        print("3/5 reviews...", flush=True)
        past_in = date.today() - timedelta(days=20)
        rid = str(uuid.uuid4())
        conn = mysql()
        conn.cursor().execute(
            "INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, "
            "guest_count, "
            "nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, trace_id) VALUES "
            "(%s,%s,%s,%s,%s,%s,2,120,30,420,'{}','COMPLETED',%s,%s)",
            (rid, pid, g2, host_id, past_in, past_in + timedelta(days=3), f"rt-{tag}-res", str(uuid.uuid4())),
        )
        conn.close()
        n_before = len(host_b.frames)
        key = f"rt-{tag}-review"
        bodies = []
        for _ in range(3):  # a client that retries the same request 3 times
            r = await http.post(
                "/reviews/create",
                headers={**g2_h, "Idempotency-Key": key},
                json={"reservation_id": rid, "rating": 5, "review_text": "Perfect little loft."},
            )
            bodies.append((r.status_code, r.json().get("review_id")))
        await asyncio.sleep(2)
        rev_frames = [f for _, f in host_b.frames[n_before:] if f.get("event_type") == "review.created"]
        ok["duplicate_review_create_one_document"] = (
            len({b[1] for b in bodies}) == 1 and mdb.reviews.count_documents({"reservation_id": rid}) == 1
        )
        ok["duplicate_review_create_one_notification"] = len(rev_frames) == 1
        second = await http.post(
            "/reviews/create",
            headers={**g2_h, "Idempotency-Key": f"rt-{tag}-review2"},
            json={"reservation_id": rid, "rating": 1, "review_text": "again"},
        )
        ok["second_review_409"] = second.status_code == 409
        non_guest = await http.post(
            "/reviews/create",
            headers={**g3_h, "Idempotency-Key": f"rt-{tag}-review3"},
            json={"reservation_id": rid, "rating": 4, "review_text": "not mine"},
        )
        ok["non_guest_403"] = non_guest.status_code == 403
        bad = await http.post(
            "/reviews/create",
            headers={**g2_h, "Idempotency-Key": f"rt-{tag}-review4"},
            json={"reservation_id": rid, "rating": 6, "review_text": "x"},
        )
        ok["rating_6_is_400"] = bad.status_code == 400
        rated = None
        for _ in range(40):  # property-rating-updater is asynchronous
            p = (await http.post("/properties/get", headers=g1_h, json={"property_id": pid})).json()
            if p.get("review_count") == 1:
                rated = p
                break
            await asyncio.sleep(0.25)
        ok["rating_updater_applied_review_once"] = bool(rated) and float(rated["rating"]) == 5.0
        resp = await http.post(
            "/reviews/respond",
            headers=host_h,
            json={"review_id": bodies[0][1], "response_text": "Thank you, come back soon!"},
        )
        ok["host_can_respond"] = resp.status_code == 200 and resp.json()["response_text"].startswith("Thank")
        results["review"] = {"create_status_codes": [b[0] for b in bodies], "review_notifications": len(rev_frames)}

        # ------------------------------------------------------------------ 4. disconnect / reconnect
        print("4/5 reconnect...", flush=True)
        await watcher.close()
        gap_in = start_day + timedelta(days=4 * a.bookings + 10)
        r = await http.post(
            "/bookings/request",
            headers={**g2_h, "Idempotency-Key": f"rt-{tag}-gap"},
            json={
                "property_id": pid,
                "check_in": gap_in.isoformat(),
                "check_out": (gap_in + timedelta(days=2)).isoformat(),
                "guest_count": 2,
            },
        )
        await asyncio.sleep(1.5)  # the booking happens while the watcher is offline
        t0 = time.perf_counter()
        watcher2 = Browser("guest1-reconnected", g1_tok)
        browsers.append(watcher2)
        await watcher2.open()
        await watcher2.subscribe(f"property:{pid}")
        reconnect_ms = (time.perf_counter() - t0) * 1000
        n = len(watcher2.frames)
        await asyncio.sleep(0.5)
        ok["no_replay_of_old_events_on_reconnect"] = not watcher2.pushes()
        av = (
            await http.post("/properties/availability", headers=g1_h, json={"property_id": pid, "action": "get"})
        ).json()
        ok["state_refetch_shows_missed_booking"] = any(t["check_in"] == gap_in.isoformat() for t in av["taken_ranges"])
        gap2 = gap_in + timedelta(days=10)
        await http.post(
            "/bookings/request",
            headers={**g2_h, "Idempotency-Key": f"rt-{tag}-gap2"},
            json={
                "property_id": pid,
                "check_in": gap2.isoformat(),
                "check_out": (gap2 + timedelta(days=2)).isoformat(),
                "guest_count": 2,
            },
        )
        await watcher2.wait(
            lambda f: f.get("event_type") == "booking.pending" and f["payload"].get("check_in") == gap2.isoformat(),
            start=n,
        )
        ok["pushes_resume_after_reconnect"] = True
        results["reconnect_ms"] = round(reconnect_ms, 1)

        # ------------------------------------------------------------------ 5. server-side view + a sample of frames
        print("5/5 stats...", flush=True)
        results["notification_service_stats"] = (await http.get("/ws/stats")).json()
        sample = [f for _, f in watcher.frames if "channel" in f][:3] + [f for _, f in host_b.frames][:6]
        (HERE / "ws_frames.jsonl").write_text("\n".join(json.dumps(f) for f in sample) + "\n")
    finally:
        for b in browsers:
            try:
                await b.close()
            except Exception:  # noqa: BLE001
                pass
        if pid:
            conn = mysql()
            cur = conn.cursor()
            sub = f"(SELECT reservation_id FROM reservations WHERE property_id='{pid}')"
            cur.execute(f"DELETE FROM reservation_status_history WHERE reservation_id IN {sub}")
            cur.execute(f"DELETE FROM reservations WHERE property_id='{pid}'")
            cur.execute(f"DELETE FROM property_amenities WHERE property_id='{pid}'")
            cur.execute(f"DELETE FROM availability_blocks WHERE property_id='{pid}'")
            cur.execute(f"DELETE FROM properties WHERE property_id='{pid}'")
            cur.execute(f"DELETE FROM guests WHERE email LIKE 'ztest-rt-{tag}-%'")
            cur.execute(f"DELETE FROM processed_events WHERE idempotency_key LIKE 'rt-{tag}-%'")
            cur.execute(f"DELETE FROM http_idempotency WHERE idempotency_key LIKE 'rt-{tag}-%'")
            conn.close()
            mdb.property_search.delete_one({"property_id": pid})
            mdb.reviews.delete_many({"property_id": pid})
            for t in mdb.message_threads.find({"property_id": pid}):
                mdb.messages.delete_many({"thread_id": t["thread_id"]})
            mdb.message_threads.delete_many({"property_id": pid})
            mdb.http_idempotency.delete_many({"idempotency_key": {"$regex": f"^rt-{tag}-"}})
        await http.aclose()

    results["all_checks_passed"] = all(ok.values())
    (HERE / "results.json").write_text(json.dumps(results, indent=2))
    lat = [
        ("request -> second browser sees the dates (booking through Kafka and the worker)", "booking_to_watcher_ms"),
        ("event produced -> frame written to the socket (server side, same VM clock)", "server_event_to_push_ms"),
        ("message send (HTTP) -> receiver's thread frame", "message_send_to_receiver_ms"),
        ("message event produced -> frame written (server side)", "message_event_to_push_ms"),
    ]
    lines = ["| what | n | p50 ms | p95 ms | max ms |", "|---|---|---|---|---|"]
    for label, k in lat:
        s = results[k]
        lines.append(f"| {label} | {s['n']} | {s['p50_ms']} | {s['p95_ms']} | {s['max_ms']} |")
    lines += [
        "",
        f"Reconnect (open + resubscribe): {results['reconnect_ms']} ms",
        "",
        "| check | result |",
        "|---|---|",
    ]
    lines += [f"| {k.replace('_', ' ')} | {'PASS' if v else 'FAIL'} |" for k, v in ok.items()]
    (HERE / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(json.dumps(results.get("stale_submit"), indent=2))
    if not results["all_checks_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
