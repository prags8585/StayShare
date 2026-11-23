"""Booking pipeline benchmark (Phase 3 evidence): API ack latency, API -> worker -> DB latency, 1 vs 3 workers.

    .venv/Scripts/python evidence/bookings/bench_booking.py --requests 300 --concurrency 32

What it does: creates 30 throw-away properties (so requests do not all queue behind one property row lock) and 10
guests, then fires N requests (distinct Idempotency-Keys, non-overlapping dates so every one becomes a PENDING row,
i.e. the full write path). For each request it records
  * ack latency        : time until the API answered 202
  * end-to-end latency : time until the reservation row is visible in MySQL (polled every 50 ms)
  * throughput         : N / (time of the last row - time of the first submit)
It runs once with 1 booking-worker and once with 3 (`docker compose up -d --scale booking-worker=3`; 3 partitions).
Cleans up everything it created. Writes results.json + results.md next to this file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import subprocess
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
import pymongo
import pymysql

HERE = Path(__file__).parent
REPO = HERE.parents[1]
GW = "http://localhost:8080"


def db():
    return pymysql.connect(host="localhost", port=13306, user="stayshare", password="stayshare", database="stayshare",
                           autocommit=True)


def compose(*a: str) -> None:
    subprocess.run(["docker", "compose", *a], cwd=REPO, capture_output=True, check=True)


def pct(v: list[float], p: float) -> float:
    v = sorted(v)
    return round(v[min(len(v) - 1, int(len(v) * p))], 1)


async def setup(n_props: int, n_guests: int):
    async with httpx.AsyncClient(base_url=GW, timeout=60) as c:
        ht = (await c.post("/auth/login", json={"email": "host1@stayshare.dev", "password": "password123",
                                                "role": "host"})).json()["access_token"]
        props = []
        for i in range(n_props):
            r = await c.post("/properties/create", headers={"Authorization": f"Bearer {ht}"}, json={
                "title": f"ZBENCHB home {i}", "property_type": "HOUSE", "city": "San Jose", "capacity": 4,
                "nightly_price": 100, "cleaning_fee": 20})
            props.append(r.json()["property_id"])

        async def guest(i):
            em = f"ztest-benchb-{uuid.uuid4().hex[:8]}@test.dev"
            await c.post("/guests/create", json={"first_name": "B", "last_name": str(i), "email": em,
                                                 "password": "password123"})
            t = (await c.post("/auth/login", json={"email": em, "password": "password123", "role": "guest"})).json()
            return t["access_token"]

        tokens = await asyncio.gather(*[guest(i) for i in range(n_guests)])
    return props, tokens


def cleanup() -> None:
    conn = db()
    cur = conn.cursor()
    sub = "(SELECT property_id FROM properties WHERE title LIKE 'ZBENCHB %')"
    cur.execute(f"DELETE FROM reservation_status_history WHERE reservation_id IN "
                f"(SELECT reservation_id FROM reservations WHERE property_id IN {sub})")
    cur.execute(f"DELETE FROM reservations WHERE property_id IN {sub}")
    cur.execute(f"DELETE FROM property_amenities WHERE property_id IN {sub}")
    cur.execute("DELETE FROM properties WHERE title LIKE 'ZBENCHB %'")
    cur.execute("DELETE FROM guests WHERE email LIKE 'ztest-benchb-%@test.dev'")
    cur.execute("DELETE FROM processed_events WHERE idempotency_key LIKE 'benchb-%'")
    cur.execute("DELETE FROM http_idempotency WHERE idempotency_key LIKE 'benchb-%'")
    conn.close()
    pymongo.MongoClient("mongodb://localhost:27027")["stayshare"].property_search.delete_many(
        {"title": {"$regex": "^ZBENCHB "}})


async def run(props: list[str], tokens: list[str], n: int, conc: int, round_offset: int) -> dict:
    sent: dict[str, float] = {}  # reservation_id -> submit time
    ack: list[float] = []
    sem = asyncio.Semaphore(conc)
    errors = 0
    start_day = date.today() + timedelta(days=700 + round_offset)

    async with httpx.AsyncClient(base_url=GW, timeout=60, limits=httpx.Limits(max_connections=conc * 2)) as c:
        async def one(i: int):
            nonlocal errors
            pid, tok = props[i % len(props)], tokens[i % len(tokens)]
            ci = start_day + timedelta(days=3 * (i // len(props)))  # next 3-night slot on that property: no conflicts
            async with sem:
                t0 = time.perf_counter()
                r = await c.post("/bookings/request", headers={"Authorization": f"Bearer {tok}",
                                                               "Idempotency-Key": f"benchb-{uuid.uuid4()}"},
                                 json={"property_id": pid, "check_in": ci.isoformat(),
                                       "check_out": (ci + timedelta(days=3)).isoformat(), "guest_count": 2})
                t1 = time.perf_counter()
            if r.status_code == 202:
                ack.append((t1 - t0) * 1000)
                sent[r.json()["reservation_id"]] = t0
            else:
                errors += 1

        wall0 = time.perf_counter()
        await asyncio.gather(*[one(i) for i in range(n)])

        seen: dict[str, float] = {}
        conn = db()
        cur = conn.cursor()
        deadline = time.time() + 120
        while len(seen) < len(sent) and time.time() < deadline:
            cur.execute("SELECT reservation_id FROM reservations WHERE property_id IN (SELECT property_id FROM "
                        "properties WHERE title LIKE 'ZBENCHB %')")
            now = time.perf_counter()
            for (rid,) in cur.fetchall():
                if rid in sent and rid not in seen:
                    seen[rid] = now
            await asyncio.sleep(0.05)
        conn.close()
    e2e = [(seen[r] - sent[r]) * 1000 for r in seen]
    total_s = max(seen.values()) - wall0 if seen else 0
    return {"requests": n, "accepted": len(sent), "errors": errors, "rows_created": len(seen),
            "ack_p50_ms": pct(ack, 0.5), "ack_p95_ms": pct(ack, 0.95), "ack_p99_ms": pct(ack, 0.99),
            "e2e_p50_ms": pct(e2e, 0.5), "e2e_p95_ms": pct(e2e, 0.95), "e2e_p99_ms": pct(e2e, 0.99),
            "e2e_mean_ms": round(statistics.mean(e2e), 1), "drain_seconds": round(total_s, 2),
            "throughput_per_s": round(len(seen) / total_s, 1) if total_s else 0}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", type=int, default=300)
    ap.add_argument("--concurrency", type=int, default=32)
    a = ap.parse_args()
    results: dict = {}
    try:
        cleanup()
        props, tokens = await setup(30, 10)
        for i, workers in enumerate((1, 3)):
            compose("up", "-d", "--no-deps", "--scale", f"booking-worker={workers}", "booking-worker")
            time.sleep(22 if workers > 1 else 6)  # let the group rebalance
            print(f"running with {workers} worker(s)...", flush=True)
            results[f"{workers} worker(s)"] = await run(props, tokens, a.requests, a.concurrency, i * 400)
            print("  ", results[f"{workers} worker(s)"], flush=True)
    finally:
        compose("up", "-d", "--no-deps", "--scale", "booking-worker=1", "booking-worker")
        cleanup()
    (HERE / "results.json").write_text(json.dumps(results, indent=2))
    lines = [f"Booking pipeline: {a.requests} requests, concurrency {a.concurrency}, 30 properties, "
             "through the gateway.",
             "", "| workers | accepted | rows | ack p50/p95/p99 (ms) | API->DB p50/p95/p99 (ms) | drain (s) | rows/s |",
             "|---|---|---|---|---|---|---|"]
    for k, v in results.items():
        lines.append(f"| {k} | {v['accepted']} | {v['rows_created']} | {v['ack_p50_ms']} / {v['ack_p95_ms']} / "
                     f"{v['ack_p99_ms']} | {v['e2e_p50_ms']} / {v['e2e_p95_ms']} / {v['e2e_p99_ms']} | "
                     f"{v['drain_seconds']} | {v['throughput_per_s']} |")
    (HERE / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
