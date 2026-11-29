"""AI debate timings (PDF 9 "AI debate" experiment): time to first agent update, to challenge, to verdict, to result.

    python eval/debate_timings.py --batch hitl-1

Measured from stored timestamps of real debates (task created_at -> first round-0 opinion, round-1 challenge,
verdict, AWAITING_APPROVAL). WebSocket delivery latency is measured separately by tests/e2e/test_ai_approval.py.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics

from _common import HERE


def pct(v: list[float], p: float) -> float:
    v = sorted(v)
    return round(v[min(len(v) - 1, int(len(v) * p))], 2)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default="hitl-1")
    args = ap.parse_args()
    from app import dal

    marks = {"first opinion": [], "challenge": [], "verdict": [], "result": []}
    n = 0
    async for t in dal.db().ai_tasks.find({"batch": args.batch, "result.status": "AWAITING_APPROVAL"}):
        n += 1
        t0 = t["created_at"]
        msgs = await dal.debate_messages(t["trace_id"])
        first = {k: next((m["created_at"] for m in msgs if m["kind"] == k), None)
                 for k in ("OPINION", "CHALLENGE", "VERDICT")}
        done = next((h["at"] for h in t.get("status_history", []) if h["to"] == "AWAITING_APPROVAL"), None)
        for label, ts in (("first opinion", first["OPINION"]), ("challenge", first["CHALLENGE"]),
                          ("verdict", first["VERDICT"]), ("result", done)):
            if ts:
                marks[label].append((ts - t0).total_seconds())
    print(f"{n} debates in batch {args.batch} (seconds from the request)\n")
    print("| milestone | p50 | p95 | max | mean |\n|---|---|---|---|---|")
    out = {}
    for label, v in marks.items():
        if v:
            out[label] = {"p50": pct(v, .5), "p95": pct(v, .95), "max": round(max(v), 2),
                          "mean": round(statistics.fmean(v), 2), "n": len(v)}
            o = out[label]
            print(f"| {label} | {o['p50']} | {o['p95']} | {o['max']} | {o['mean']} |")
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"timings-{args.batch}.json").write_text(json.dumps(out, indent=1))


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
