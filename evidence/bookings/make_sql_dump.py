"""Races 3 guests for the same property and dates through the gateway, then dumps the resulting rows to
sql_dump.txt (Phase 3 evidence). Needs the stack up and seeded; removes everything it created.

    .venv/Scripts/python evidence/bookings/make_sql_dump.py
"""

from __future__ import annotations

import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import httpx
import pymongo

GW = "http://localhost:8080"
OUT = Path(__file__).parent / "sql_dump.txt"
REPO = Path(__file__).resolve().parents[2]


def mysql(sql: str, table: bool = False) -> str:
    cmd = ["docker", "compose", "exec", "-T", "mysql", "mysql", "-ustayshare", "-pstayshare", "stayshare"]
    if table:
        cmd.append("-t")
    return subprocess.run([*cmd, "-e", sql], cwd=REPO, capture_output=True, text=True).stdout


def login(c: httpx.Client, role: str, email: str) -> dict[str, str]:
    r = c.post("/auth/login", json={"email": email, "password": "password123", "role": role})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def section(title: str, sql: str) -> str:
    return f"\n-- {title}\n" + mysql(sql, table=True)


def cleanup(pid: str) -> None:
    mysql(f"""
        DELETE FROM reservation_status_history WHERE reservation_id IN
            (SELECT reservation_id FROM reservations WHERE property_id='{pid}');
        DELETE FROM reservations WHERE property_id='{pid}';
        DELETE FROM property_amenities WHERE property_id='{pid}';
        DELETE FROM properties WHERE property_id='{pid}';
        DELETE FROM guests WHERE email LIKE 'ztest-dump-%';
        DELETE FROM processed_events WHERE idempotency_key LIKE 'dump-%';
        DELETE FROM http_idempotency WHERE idempotency_key LIKE 'dump-%';""")
    pymongo.MongoClient("mongodb://localhost:27027")["stayshare"].property_search.delete_one({"property_id": pid})


def main() -> None:
    c = httpx.Client(base_url=GW, timeout=30)
    host = login(c, "host", "host4@stayshare.dev")
    pid = c.post("/properties/create", headers=host, json={
        "title": "ZDUMP seaside loft", "property_type": "APARTMENT", "city": "Santa Cruz", "capacity": 3,
        "nightly_price": 150, "cleaning_fee": 40}).json()["property_id"]
    try:
        guests = []
        for i in range(3):
            email = f"ztest-dump-{uuid.uuid4().hex[:6]}@test.dev"
            c.post("/guests/create", json={"first_name": f"Guest{i + 1}", "last_name": "Dump", "email": email,
                                           "password": "password123"})
            guests.append(login(c, "guest", email))
        check_in, check_out = (date.today() + timedelta(days=d) for d in (800, 803))

        def book(arg):
            i, headers = arg
            return httpx.post(f"{GW}/bookings/request", timeout=30, json={
                "property_id": pid, "check_in": check_in.isoformat(), "check_out": check_out.isoformat(),
                "guest_count": 2}, headers={**headers, "Idempotency-Key": f"dump-{i}-{uuid.uuid4().hex[:6]}"})

        with ThreadPoolExecutor(3) as pool:
            list(pool.map(book, enumerate(guests)))
        time.sleep(3)
        winner = mysql(
            f"SELECT reservation_id FROM reservations WHERE property_id='{pid}' AND status='PENDING'").split()
        c.post("/bookings/approve", headers={**host, "Idempotency-Key": "dump-approve-" + uuid.uuid4().hex[:6]},
               json={"reservation_id": winner[-1]})
        time.sleep(0.5)

        text = ("-- 3 guests request the same property and dates at the same time. The API pre-check may turn one away "
                "with a fast 409 (never queued); of the queued ones the worker accepts one and rejects the rest; the "
                "host then approves the winner\n")
        text += section("reservations (a loser that got past the pre-check is kept as REJECTED, with the reason)", f"""
            SELECT LEFT(reservation_id, 8) AS id, status, check_in, check_out, total_price, version,
                   hold_expires_at IS NOT NULL AS has_hold, cancellation_reason AS reason, LEFT(trace_id, 8) AS trace
            FROM reservations WHERE property_id='{pid}' ORDER BY booking_datetime""")
        text += section("reservation_status_history", f"""
            SELECT LEFT(reservation_id, 8) AS id, from_status, to_status, LEFT(actor_id, 14) AS actor, reason,
                   LEFT(trace_id, 8) AS trace
            FROM reservation_status_history WHERE reservation_id IN
                (SELECT reservation_id FROM reservations WHERE property_id='{pid}') ORDER BY id""")
        text += section("processed_events: the dedupe row, written in the SAME transaction as the reservation",
                        "SELECT consumer_group, idempotency_key, result FROM processed_events "
                        "WHERE idempotency_key LIKE 'dump-%' ORDER BY processed_datetime")
        text += section("http_idempotency: stored replies for repeated Idempotency-Keys",
                        "SELECT endpoint, idempotency_key, response_status FROM http_idempotency "
                        "WHERE idempotency_key LIKE 'dump-%' ORDER BY created_datetime")
        OUT.write_text(text)
        print(f"wrote {OUT}")
    finally:
        cleanup(pid)


if __name__ == "__main__":
    main()
