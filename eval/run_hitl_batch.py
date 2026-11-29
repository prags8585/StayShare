"""Human-in-the-loop study, part 1 (PDF 7.3.2): generate recommendations for a person to review.

    python eval/run_hitl_batch.py --guest guest1@stayshare.dev --n 35 --batch hitl-1

Runs N debates through the real stack (3 at a time) for the benchmark requests, moved 10 weeks later so they do not
reuse the benchmark dates. Every task is tagged with the batch id. A person then reviews them at
http://localhost:5173/assistant/review (approve / edit / reject + reason), and eval/hitl_report.py summarizes.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date, timedelta

import httpx
from _common import load_requests

GATEWAY = "http://localhost:8080"


async def one(http: httpx.AsyncClient, h: dict, r: dict, batch: str, sem: asyncio.Semaphore) -> str:
    async with sem:
        ci = (date.fromisoformat(r["check_in"]) + timedelta(weeks=10)).isoformat()
        res = await http.post(f"{GATEWAY}/ai/requests", params={"batch": batch}, headers=h,
                              json={"request_text": r["request_text"], "check_in": ci})
        res.raise_for_status()
        tid = res.json()["task_id"]
        for _ in range(180):
            t = (await http.get(f"{GATEWAY}/ai/tasks/{tid}", headers=h)).json()
            if t["status"] in ("AWAITING_APPROVAL", "FAILED", "TIMED_OUT"):
                break
            await asyncio.sleep(1)
        print(f"{r['request_id']} {t['status']:<18} {r['request_text'][:70]}")
        return t["status"]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--guest", default="guest1@stayshare.dev")
    ap.add_argument("--n", type=int, default=35)
    ap.add_argument("--batch", default="hitl-1")
    args = ap.parse_args()
    async with httpx.AsyncClient(timeout=20) as http:
        tok = (await http.post(f"{GATEWAY}/auth/login", json={"email": args.guest, "password": "password123",
                                                               "role": "guest"})).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        sem = asyncio.Semaphore(3)
        statuses = await asyncio.gather(*[one(http, h, r, args.batch, sem) for r in load_requests()[:args.n]])
    ok = statuses.count("AWAITING_APPROVAL")
    print(f"\n{ok}/{len(statuses)} ready for review at http://localhost:5173/assistant/review (log in as {args.guest})")


if __name__ == "__main__":
    asyncio.run(main())
