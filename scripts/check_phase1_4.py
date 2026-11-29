"""Live acceptance check for Phases 1-4 (docs/testing-checklist-phase1-4.md), through the real gateway on :8080.

    .venv/bin/python scripts/check_phase1_4.py

Needs the stack up and seeded. Drives every manual checklist item over HTTP + WebSocket against the running system
(real Kafka, workers, MySQL, Mongo, Redis). Everything it creates is tagged `zcheck-<tag>` and deleted at the end.
Exit code 1 if any check fails.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from datetime import date, timedelta

import httpx
import pymongo
import pymysql
import websockets

GW = "http://localhost:8080"
WS = "ws://localhost:8080/ws"
PW = "password123"
TAG = uuid.uuid4().hex[:8]
RESULTS: list[tuple[str, str, bool, str]] = []


def check(area: str, name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((area, name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  [{area}] {name}{'  -- ' + detail if detail else ''}", flush=True)


def day(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def sql(q: str, *args):
    c = pymysql.connect(host="localhost", port=13306, user="stayshare", password="stayshare", database="stayshare",
                        autocommit=True)
    try:
        cur = c.cursor()
        cur.execute(q, args)
        return cur.fetchall() if cur.description else cur.rowcount
    finally:
        c.close()


mongo = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]


class Api:
    def __init__(self, http: httpx.AsyncClient, token: str | None = None):
        self.http, self.token = http, token

    async def post(self, path: str, body: dict, idem: str | None = None, token: str | None = "self") -> httpx.Response:
        h = {}
        tok = self.token if token == "self" else token
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        if idem:
            h["Idempotency-Key"] = idem
        return await self.http.post(GW + path, json=body, headers=h)


async def login(http, email: str, role: str, pw: str = PW) -> httpx.Response:
    return await http.post(f"{GW}/auth/login", json={"email": email, "password": pw, "role": role})


async def ws_connect(token: str):
    ws = await websockets.connect(f"{WS}?token={token}")
    hello = json.loads(await asyncio.wait_for(ws.recv(), 5))
    return ws, hello


async def ws_wait(ws, pred, timeout: float = 8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            msg = json.loads(await asyncio.wait_for(ws.recv(), end - time.monotonic()))
        except TimeoutError:
            return None
        if "channel" in msg and pred(msg):
            return msg
    return None


async def wait_status(api: Api, rid: str, want: set[str], timeout: float = 15.0) -> str | None:
    end = time.monotonic() + timeout
    st = None
    while time.monotonic() < end:
        r = await api.post("/bookings/get", {"reservation_id": rid})
        if r.status_code == 200:
            st = r.json().get("status")
            if st in want:
                return st
        await asyncio.sleep(0.3)
    return st


async def main() -> int:
    created = {"guest_ids": [], "host_ids": [], "property_ids": [], "reservation_ids": []}
    async with httpx.AsyncClient(timeout=20) as http:
        anon = Api(http)
        try:
            # ------------------------------------------------------------------ A. accounts
            print("\nA. Accounts and profiles (user-service)")
            g_email = f"zcheck-{TAG}-guest@test.dev"
            r = await anon.post("/guests/create", {"first_name": "Zed", "last_name": "Check", "email": g_email,
                                                   "password": PW, "location": "San Jose"}, token=None)
            check("A", "guest sign-up -> 201", r.status_code == 201, str(r.status_code))
            guest = r.json()
            created["guest_ids"].append(guest.get("guest_id"))
            r = await anon.post("/guests/create", {"first_name": "Zed", "last_name": "Again", "email": g_email,
                                                   "password": PW}, token=None)
            check("A", "duplicate email -> 422 (docs/api/users.md)", r.status_code == 422, str(r.status_code))
            r = await login(http, g_email, "guest", "wrong-password")
            err = r.json().get("error", {})
            check("A", "wrong password -> 401 with error body", r.status_code == 401 and "code" in err,
                  f"{r.status_code} {err.get('code')}")
            check("A", "error body has trace_id", bool(err.get("trace_id")))
            r = await login(http, g_email, "guest")
            g = Api(http, r.json()["access_token"])
            check("A", "new guest can log in", r.status_code == 200)
            check("A", "X-Trace-Id header on responses", bool(r.headers.get("x-trace-id")))
            r = await g.post("/guests/update", {"guest_id": guest["guest_id"], "phone": "+14085550100",
                                                "preferences": {"pets": True}})
            r2 = await g.post("/guests/get", {"guest_id": guest["guest_id"]})
            check("A", "profile update persists", r.status_code == 200 and r2.json().get("phone") == "+14085550100",
                  str(r2.json().get("phone")))
            r = await g.post("/guests/update", {"guest_id": guest["guest_id"], "first_name": ""})
            check("A", "invalid update -> 400 VALIDATION_ERROR",
                  r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR", str(r.status_code))
            r = await anon.post("/guests/get", {"guest_id": guest["guest_id"]}, token=None)
            check("A", "no token -> 401", r.status_code == 401, str(r.status_code))

            h_email = f"zcheck-{TAG}-host@test.dev"
            r = await anon.post("/hosts/create", {"name": "Zed Host", "email": h_email, "password": PW}, token=None)
            check("A", "host sign-up -> 201", r.status_code == 201, str(r.status_code))
            host = r.json()
            created["host_ids"].append(host.get("host_id"))
            h = Api(http, (await login(http, h_email, "host")).json()["access_token"])
            h2 = Api(http, (await login(http, "host2@stayshare.dev", "host")).json()["access_token"])
            r = await g.post("/guests/search", {"query": "Check"})
            check("A", "guest cannot search guests (hosts only) -> 403", r.status_code == 403, str(r.status_code))

            # second guest (the "other browser")
            g2_email = f"zcheck-{TAG}-guest2@test.dev"
            r = await anon.post("/guests/create", {"first_name": "Other", "last_name": "Guest", "email": g2_email,
                                                   "password": PW}, token=None)
            guest2 = r.json()
            created["guest_ids"].append(guest2["guest_id"])
            g2 = Api(http, (await login(http, g2_email, "guest")).json()["access_token"])

            # ------------------------------------------------------------------ B. listings + search + cache
            print("\nB. Listings, search, availability, cache (property-service)")
            body = {"title": f"ZCHECK {TAG} Loft", "property_type": "APARTMENT", "city": "Zcheckville",
                    "neighborhood": "Test Hill", "capacity": 3, "bedrooms": 1, "bathrooms": 1, "nightly_price": 150,
                    "cleaning_fee": 40, "amenities": ["wifi", "kitchen", "parking"], "description": "test listing"}
            r = await h.post("/properties/create", body)
            check("B", "host creates listing -> 201 version 1", r.status_code == 201 and r.json().get("version") == 1,
                  str(r.status_code))
            prop = r.json()
            pid = prop["property_id"]
            created["property_ids"].append(pid)
            r = await g.post("/properties/create", body)
            check("B", "guest cannot create listing -> 403", r.status_code == 403, str(r.status_code))

            q = {"city": "Zcheckville", "guests": 2, "max_price": 200, "amenities": ["wifi", "kitchen"]}
            await asyncio.sleep(1.0)  # property-search-sync (Mongo) catches up
            r1 = await g.post("/properties/search", q)
            r2 = await g.post("/properties/search", q)
            ids = [i["property_id"] for i in r1.json().get("items", [])]
            check("B", "new listing appears in search", pid in ids, f"total={r1.json().get('total')}")
            check("B", "cache MISS then HIT", (r1.headers.get("x-cache"), r2.headers.get("x-cache")) == ("MISS", "HIT"),
                  f"{r1.headers.get('x-cache')} -> {r2.headers.get('x-cache')}")
            rm = await g.post("/properties/search", {**q, "strategy": "mongo"})
            check("B", "mysql and mongo strategies return the same ids",
                  [i["property_id"] for i in rm.json().get("items", [])] == ids)
            r = await g.post("/properties/search", {**q, "amenities": ["wifi", "pool"]})
            check("B", "amenities are 'must have all'", pid not in [i["property_id"] for i in r.json()["items"]])
            r = await g.post("/properties/search", {**q, "guests": 5})
            check("B", "capacity filter", pid not in [i["property_id"] for i in r.json()["items"]])

            r = await h.post("/properties/update", {"property_id": pid, "version": 1, "nightly_price": 120})
            check("B", "owner updates price -> version 2", r.status_code == 200 and r.json().get("version") == 2,
                  str(r.status_code))
            r = await h.post("/properties/update", {"property_id": pid, "version": 1, "nightly_price": 130})
            check("B", "stale version -> 409 VERSION_CONFLICT",
                  r.status_code == 409 and r.json()["error"]["code"] == "VERSION_CONFLICT", str(r.status_code))
            r = await h2.post("/properties/update", {"property_id": pid, "version": 2, "nightly_price": 1})
            check("B", "other host edits listing -> 403", r.status_code == 403, str(r.status_code))
            await asyncio.sleep(0.5)
            r = await g.post("/properties/search", q)
            item = next((i for i in r.json()["items"] if i["property_id"] == pid), {})
            check("B", "after price change: cache MISS and NEW price (never stale)",
                  r.headers.get("x-cache") == "MISS" and float(item.get("nightly_price", 0)) == 120.0,
                  f"{r.headers.get('x-cache')} price={item.get('nightly_price')}")

            r = await g.post("/properties/save", {"property_id": pid, "saved": True})
            r2 = await g.post("/properties/saved", {"guest_id": guest["guest_id"]})
            saved_ids = [i["property_id"] for i in r2.json()["items"]]
            check("B", "save to wishlist", r.status_code == 200 and pid in saved_ids)
            await g.post("/properties/save", {"property_id": pid, "saved": False})
            r2 = await g.post("/properties/saved", {"guest_id": guest["guest_id"]})
            check("B", "unsave removes it", pid not in [i["property_id"] for i in r2.json()["items"]])

            r = await h.post("/properties/availability", {"property_id": pid, "action": "block",
                                                         "start_date": day(200), "end_date": day(205),
                                                         "note": "repairs"})
            blk = r.json().get("block") or {}
            check("B", "host blocks dates", r.status_code == 200 and blk.get("status") == "BLOCKED", str(r.status_code))
            r = await g.post("/properties/search", {**q, "check_in": day(201), "check_out": day(203)})
            check("B", "blocked dates hide the listing from date search",
                  pid not in [i["property_id"] for i in r.json()["items"]])
            r = await g.post("/properties/availability", {"property_id": pid, "action": "get"})
            check("B", "guest sees taken range but no host note",
                  r.status_code == 200 and r.json()["taken_ranges"] and "repairs" not in r.text)
            aid = blk.get("availability_id")
            res = await asyncio.gather(*[h.post("/properties/availability", {
                "property_id": pid, "action": "update", "availability_id": aid, "version": 1,
                "end_date": day(206 + k)}) for k in range(2)])
            codes = sorted(x.status_code for x in res)
            check("B", "two concurrent block updates: one 200, one 409 VERSION_CONFLICT (PDF 13.3)",
                  codes == [200, 409], str(codes))

            # ------------------------------------------------------------------ C. bookings + D. realtime
            print("\nC/D. Booking lifecycle + real-time pushes (booking-service, worker, notification-service)")
            ws_g, hello = await ws_connect(g.token)
            check("D", "WebSocket connects, auto-subscribed to user channel", hello.get("type") == "connected",
                  hello.get("subscription", ""))
            ws_w, _ = await ws_connect(g2.token)  # the "second browser" watching the property
            await ws_w.send(json.dumps({"action": "subscribe", "channel": f"property:{pid}"}))
            sub = json.loads(await asyncio.wait_for(ws_w.recv(), 5))
            check("D", "second browser subscribes to property channel", sub.get("type") == "subscribed")
            ws_h, _ = await ws_connect(h.token)
            bad = await websockets.connect(f"{WS}?token=forged")
            try:
                await asyncio.wait_for(bad.recv(), 5)
            except websockets.ConnectionClosed as e:
                check("D", "forged token -> socket closed 4401", e.code == 4401, str(e.code))
            else:
                check("D", "forged token -> socket closed 4401", False)

            book = {"property_id": pid, "check_in": day(30), "check_out": day(33), "guest_count": 2,
                    "guest_message": "Hi, test stay"}
            r = await g.post("/bookings/request", book)
            check("C", "no Idempotency-Key -> 400", r.status_code == 400, str(r.status_code))
            r = await g.post("/bookings/request", {**book, "guest_count": 9}, idem=f"zcheck-{TAG}-cap")
            check("C", "too many guests -> 400", r.status_code == 400, str(r.status_code))
            r = await g.post("/bookings/request", {**book, "check_in": day(-3), "check_out": day(-1)},
                             idem=f"zcheck-{TAG}-past")
            check("C", "past dates -> 400", r.status_code == 400, str(r.status_code))
            r = await h.post("/bookings/request", book, idem=f"zcheck-{TAG}-host")
            check("C", "host cannot request a booking -> 403", r.status_code == 403, str(r.status_code))

            t0 = time.perf_counter()
            key = f"zcheck-{TAG}-b1"
            r = await g.post("/bookings/request", book, idem=key)
            rdup = await g.post("/bookings/request", book, idem=key)
            check("C", "request -> 202 PROCESSING", r.status_code == 202 and r.json()["status"] == "PROCESSING",
                  str(r.status_code))
            rid = r.json()["reservation_id"]
            created["reservation_ids"].append(rid)
            check("C", "same Idempotency-Key -> same reservation (double click safe)",
                  rdup.status_code == 202 and rdup.json()["reservation_id"] == rid)
            st = await wait_status(g, rid, {"PENDING", "REJECTED"})
            check("C", "worker decides PENDING", st == "PENDING", str(st))
            push = await ws_wait(ws_w, lambda m: m["event_type"] == "booking.pending")
            lat = (time.perf_counter() - t0) * 1000
            check("D", "second browser gets booking.pending live (PDF 13.4)", push is not None, f"{lat:.0f} ms")
            if push:
                p = push["payload"]
                check("D", "public property push hides guest id and price",
                      "guest_id" not in p and "total_price" not in p, ",".join(sorted(p)))
            gp = await ws_wait(ws_g, lambda m: m["event_type"] == "booking.pending")
            check("D", "guest gets booking.pending on own channel", gp is not None)
            hp = await ws_wait(ws_h, lambda m: m["event_type"] == "booking.pending")
            check("D", "host gets the new request live", hp is not None)
            r = await g2.post("/bookings/request", {**book, "check_in": day(31), "check_out": day(32)},
                              idem=f"zcheck-{TAG}-stale")
            check("D", "stale submit on taken dates -> 409 DATE_CONFLICT with message",
                  r.status_code == 409 and r.json()["error"]["code"] == "DATE_CONFLICT",
                  r.json().get("error", {}).get("message", ""))
            r = await h.post("/properties/availability", {"property_id": pid, "action": "block",
                                                         "start_date": day(31), "end_date": day(32)})
            check("B", "host cannot block dates of a pending/confirmed booking -> 409 DATE_CONFLICT",
                  r.status_code == 409, str(r.status_code))

            r = await h2.post("/bookings/approve", {"reservation_id": rid}, idem=f"zcheck-{TAG}-a0")
            check("C", "another host cannot approve -> 403", r.status_code == 403, str(r.status_code))
            r = await h.post("/bookings/approve", {"reservation_id": rid}, idem=f"zcheck-{TAG}-a1")
            check("C", "host approves -> CONFIRMED", r.status_code == 200 and r.json()["status"] == "CONFIRMED",
                  str(r.status_code))
            ap = await ws_wait(ws_g, lambda m: m["event_type"] == "booking.approved")
            check("D", "guest sees CONFIRMED live (booking.approved push)", ap is not None)
            r = await h.post("/bookings/decline", {"reservation_id": rid}, idem=f"zcheck-{TAG}-d1")
            check("C", "decline a CONFIRMED booking -> 409 INVALID_TRANSITION",
                  r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION", str(r.status_code))
            r = await g.post("/bookings/byGuest", {"guest_id": guest["guest_id"], "when": "upcoming"})
            check("C", "trip shows under upcoming", rid in [x["reservation_id"] for x in r.json().get("items", [])])
            r = await h.post("/bookings/byProperty", {"property_id": pid})
            check("C", "host sees reservation on the property", rid in [x["reservation_id"] for x in r.json()["items"]])
            r = await g.post("/bookings/cancel", {"reservation_id": rid}, idem=f"zcheck-{TAG}-c0")
            check("C", "cancel without reason -> 400", r.status_code == 400, str(r.status_code))
            r = await g.post("/bookings/cancel", {"reservation_id": rid, "reason": "plans changed"},
                             idem=f"zcheck-{TAG}-c1")
            check("C", "guest cancels -> CANCELLED", r.status_code == 200 and r.json()["status"] == "CANCELLED")
            hist = sql("SELECT from_status, to_status FROM reservation_status_history WHERE reservation_id=%s "
                       "ORDER BY changed_datetime", rid)
            check("C", "status history recorded (restart-safe)",
                  [x[1] for x in hist][-3:] == ["PENDING", "CONFIRMED", "CANCELLED"], str(hist))
            r = await g.post("/properties/search", {**q, "check_in": day(30), "check_out": day(33)})
            check("C", "cancelled dates are bookable again", pid in [i["property_id"] for i in r.json()["items"]])

            r = await g.post("/bookings/request", {**book, "check_in": day(40), "check_out": day(42)},
                             idem=f"zcheck-{TAG}-b2")
            rid2 = r.json()["reservation_id"]
            created["reservation_ids"].append(rid2)
            await wait_status(g, rid2, {"PENDING"})
            r = await h.post("/bookings/decline", {"reservation_id": rid2, "reason": "owner visiting"},
                             idem=f"zcheck-{TAG}-d2")
            check("C", "host declines -> DECLINED", r.status_code == 200 and r.json()["status"] == "DECLINED")

            # ------------------------------------------------------------------ D. messaging
            print("\nD. Messaging (messaging-service)")
            r = await g.post("/threads/open", {"property_id": pid, "other_user_id": host["host_id"]})
            check("D", "guest opens thread with host", r.status_code == 200, str(r.status_code))
            tid = r.json()["thread_id"]
            r2 = await g.post("/threads/open", {"property_id": pid, "other_user_id": host["host_id"]})
            check("D", "re-open returns the same thread", r2.json().get("thread_id") == tid)
            await ws_h.send(json.dumps({"action": "subscribe", "channel": f"thread:{tid}"}))
            t0 = time.perf_counter()
            r = await g.post("/messages/send", {"thread_id": tid, "message_text": "Is parking free?"},
                             idem=f"zcheck-{TAG}-m1")
            check("D", "send message -> 201", r.status_code == 201, str(r.status_code))
            mp = await ws_wait(ws_h, lambda m: m["event_type"] == "message.sent")
            check("D", "host receives message live", mp is not None, f"{(time.perf_counter() - t0) * 1000:.0f} ms")
            r = await g.post("/messages/send", {"thread_id": tid, "message_text": "Is parking free?"},
                             idem=f"zcheck-{TAG}-m1")
            n = mongo.messages.count_documents({"thread_id": tid})
            check("D", "retry with same key -> one message stored", r.status_code == 201 and n == 1, f"stored={n}")
            await h.post("/messages/send", {"thread_id": tid, "message_text": "Yes, free."}, idem=f"zcheck-{TAG}-m2")
            r = await g.post("/messages/list", {"thread_id": tid})
            check("D", "thread lists both messages", len(r.json().get("items", [])) == 2)
            r = await g2.post("/messages/list", {"thread_id": tid})
            check("D", "outsider cannot read thread -> 403", r.status_code == 403, str(r.status_code))
            r = await g.post("/messages/send", {"thread_id": tid, "message_text": "   "}, idem=f"zcheck-{TAG}-m3")
            check("D", "blank message -> 400", r.status_code == 400, str(r.status_code))

            # ------------------------------------------------------------------ D. reviews
            print("\nD. Reviews (review-service) + rating updater (property-service)")
            past = str(uuid.uuid4())
            sql("INSERT INTO reservations (reservation_id, property_id, guest_id, host_id, check_in, check_out, "
                "guest_count, nightly_price, cleaning_fee, total_price, price_breakdown, status, idempotency_key, "
                "trace_id) VALUES (%s,%s,%s,%s,%s,%s,2,120,40,400,'{}','COMPLETED',%s,%s)",
                past, pid, guest["guest_id"], host["host_id"], day(-10), day(-7), f"zcheck-{TAG}-past-res",
                str(uuid.uuid4()))
            created["reservation_ids"].append(past)
            rv = {"reservation_id": past, "rating": 5, "review_text": "Lovely loft, very clean."}
            r = await g.post("/reviews/create", {**rv, "rating": 6}, idem=f"zcheck-{TAG}-r0")
            check("D", "rating 6 -> 400", r.status_code == 400, str(r.status_code))
            r = await g2.post("/reviews/create", rv, idem=f"zcheck-{TAG}-r1")
            check("D", "guest who did not stay -> 403", r.status_code == 403, str(r.status_code))
            r = await g.post("/reviews/create", {**rv, "reservation_id": rid}, idem=f"zcheck-{TAG}-r2")
            check("D", "review of a cancelled/future stay -> 422", r.status_code == 422, str(r.status_code))
            r = await g.post("/reviews/create", rv, idem=f"zcheck-{TAG}-r3")
            check("D", "guest reviews a completed stay -> 201", r.status_code == 201, str(r.status_code))
            rev = r.json()
            hr = await ws_wait(ws_h, lambda m: m["event_type"] == "review.created")
            check("D", "host notified of new review live", hr is not None)
            r = await g.post("/reviews/create", {**rv, "review_text": "again"}, idem=f"zcheck-{TAG}-r4")
            check("D", "second review -> 409", r.status_code == 409, str(r.status_code))
            r = await h.post("/reviews/respond", {"review_id": rev["review_id"],
                                                 "response_text": "Thanks for staying!"})
            check("D", "host responds to review", r.status_code == 200 and r.json().get("response_text"),
                  str(r.status_code))
            ok = False
            for _ in range(30):
                pr = (await g.post("/properties/get", {"property_id": pid})).json()
                if pr.get("review_count") == 1 and float(pr.get("rating") or 0) == 5.0:
                    ok = True
                    break
                await asyncio.sleep(0.3)
            check("D", "listing rating + review count updated via Kafka", ok,
                  f"rating={pr.get('rating')} count={pr.get('review_count')}")
            r = await g.post("/reviews/byProperty", {"property_id": pid})
            check("D", "review + host response visible on listing",
                  r.status_code == 200 and "Thanks for staying" in r.text)

            for w in (ws_g, ws_w, ws_h):
                await w.close()

            # ------------------------------------------------------------------ E. platform plumbing
            print("\nE. Platform (Kafka, DLQ, counters)")
            topics = sql("SELECT 1")  # noqa: F841  (MySQL alive)
            n_ev = mongo.event_log.count_documents({"trace_id": {"$exists": True}})
            check("E", "analytics-worker stores events in event_log", n_ev > 0, f"{n_ev} events")
            seen = set(mongo.event_log.distinct("event_type"))
            want = {"booking.requested", "booking.pending", "booking.approved", "booking.cancelled",
                    "booking.declined", "property.created", "property.updated", "message.sent", "review.created",
                    "review.responded", "availability.updated", "user.created"}
            check("E", "all event types from this run reached Kafka", want <= seen, ",".join(sorted(want - seen)))
            bc = sql("SELECT booking_count FROM guests WHERE guest_id=%s", guest["guest_id"])
            check("E", "user-counters consumer updated booking_count", bc and bc[0][0] is not None, str(bc))
            r = await g.post("/guests/delete", {"guest_id": guest2["guest_id"]}, token=g2.token)
            r2 = await login(http, g2_email, "guest")
            check("A", "deleted guest can no longer log in", r.status_code == 200 and r2.status_code == 401,
                  f"{r.status_code}/{r2.status_code}")
        finally:
            cleanup(created)

    passed = sum(1 for x in RESULTS if x[2])
    print(f"\n{passed}/{len(RESULTS)} checks passed")
    return 0 if passed == len(RESULTS) else 1


def cleanup(c: dict) -> None:
    pids = c["property_ids"]
    try:
        for pid in pids:
            sql("DELETE FROM reservation_status_history WHERE reservation_id IN "
                "(SELECT reservation_id FROM reservations WHERE property_id=%s)", pid)
            sql("DELETE FROM reservations WHERE property_id=%s", pid)
            for t in ("property_amenities", "availability_blocks", "saved_properties"):
                sql(f"DELETE FROM {t} WHERE property_id=%s", pid)
            sql("DELETE FROM properties WHERE property_id=%s", pid)
            mongo.property_search.delete_many({"property_id": pid})
            mongo.reviews.delete_many({"property_id": pid})
            for t in mongo.message_threads.find({"property_id": pid}):
                mongo.messages.delete_many({"thread_id": t["thread_id"]})
            mongo.message_threads.delete_many({"property_id": pid})
        sql("DELETE FROM reservation_status_history WHERE reservation_id IN "
            "(SELECT reservation_id FROM reservations WHERE guest_id IN "
            "(SELECT guest_id FROM guests WHERE email LIKE %s))",
            f"zcheck-{TAG}-%")
        sql("DELETE FROM reservations WHERE guest_id IN (SELECT guest_id FROM guests WHERE email LIKE %s)",
            f"zcheck-{TAG}-%")
        sql("DELETE FROM saved_properties WHERE guest_id IN (SELECT guest_id FROM guests WHERE email LIKE %s)",
            f"zcheck-{TAG}-%")
        sql("DELETE FROM guests WHERE email LIKE %s", f"zcheck-{TAG}-%")
        sql("DELETE FROM hosts WHERE email LIKE %s", f"zcheck-{TAG}-%")
        sql("DELETE FROM processed_events WHERE idempotency_key LIKE %s", f"%zcheck-{TAG}-%")
        sql("DELETE FROM http_idempotency WHERE idempotency_key LIKE %s", f"zcheck-{TAG}-%")
        mongo.http_idempotency.delete_many({"idempotency_key": {"$regex": f"^zcheck-{TAG}-"}})
        print("\ncleanup: test data removed")
    except Exception as e:  # noqa: BLE001
        print(f"\ncleanup warning: {e}")


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
