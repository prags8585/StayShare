"""Simulated reviewer for the rest of an HITL batch, calibrated on the human's decisions (NOT a human).

    python eval/scripted_reviewer.py --batch hitl-1 --check     # compare the rules with the human decisions only
    python eval/scripted_reviewer.py --batch hitl-1 --apply     # decide the still-open tasks (via the real API)

Team decision (2026-11-28): Karthik reviews part of the batch by hand; the rest is decided by these written rules,
checked first against his decisions. Every simulated decision's reason starts with "[simulated reviewer]" so the
report (eval/hitl_report.py) can separate human from simulated decisions. Rules, in order:
  REJECT  the recommended home breaks a stated requirement (over the budget, missing a requested amenity), or has
          two or more complaining reviews
  APPROVE otherwise
Calibration (2026-11-28): a first draft also EDITED when another top-10 home was >= 20% cheaper at the same rating.
Karthik approved all 15 of his recommendations as-is, including the 3 where that edit rule fired (22%, 53%, 69%
cheaper), so the edit rule was removed (12/15 -> 15/15 agreement). The REJECT rule never fired on his 15, so it is
not validated against him. Pass --edit-rule to use the draft rule anyway.
"""

from __future__ import annotations

import argparse
import asyncio

import httpx
from _common import load_requests  # noqa: F401  (sets up the import path)

GATEWAY = "http://localhost:8080"
TAG = "[simulated reviewer]"
EDIT_RULE = False


async def decide(t: dict, by_id: dict, core) -> tuple[str, str | None, str]:
    r = t["result"]
    req = t.get("parsed_request") or {}
    want = req.get("required_amenities") or []
    mx = req.get("max_nightly_price")

    def problems(pid: str) -> list[str]:
        p = by_id.get(pid)
        if p is None:
            return ["not in the pool"]
        out = []
        if mx and p.nightly_price > mx:
            out.append(f"${p.nightly_price:.0f} is over the ${mx:.0f} budget")
        miss = [a for a in want if a not in p.amenities]
        if miss:
            out.append("no " + ", ".join(miss))
        bad = sum(any(w in rv.text.lower() for w in core.COMPLAINT_HINTS) for rv in p.reviews)
        if bad >= 2:
            out.append(f"{bad} complaining reviews")
        return out

    rec = r["recommended_property_id"]
    issues = problems(rec)
    if issues:
        return "REJECTED", None, "; ".join(issues)
    p = by_id[rec]
    if not EDIT_RULE:
        return "APPROVED", None, "meets everything asked for"
    for alt in r["top10"][1:]:
        a = by_id.get(alt)
        if a is None or problems(alt):
            continue
        if a.nightly_price <= 0.8 * p.nightly_price and (a.rating or 0) >= (p.rating or 0):
            saving = 100 - 100 * a.nightly_price / p.nightly_price
            return "EDITED", alt, f"{a.title} is {saving:.0f}% cheaper, same or better rating"
        if (a.rating or 0) >= (p.rating or 0) + 0.3 and a.nightly_price <= p.nightly_price:
            return "EDITED", alt, f"{a.title} is rated {a.rating} vs {p.rating} for no more money"
    return "APPROVED", None, "meets everything asked for"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default="hitl-1")
    ap.add_argument("--guest", default="guest1@stayshare.dev")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    ap.add_argument("--edit-rule", action="store_true", help="also use the draft EDIT rule (not calibrated)")
    args = ap.parse_args()
    global EDIT_RULE
    EDIT_RULE = args.edit_rule
    from app import dal
    from app.scoring import core

    tasks = [t async for t in dal.db().ai_tasks.find({"batch": args.batch, "result.top10": {"$exists": True}})]
    human = [t for t in tasks if (t.get("approval") or {}).get("decision")
             and not (t["approval"].get("reason") or "").startswith(TAG)]
    open_ = [t for t in tasks if not (t.get("approval") or {}).get("decision")]
    agree, rows = 0, []
    for t in (human if args.check else open_):
        req = t.get("parsed_request") or {}
        by_id = {p.property_id: p for p in await dal.load_pool(req.get("check_in"), req.get("check_out"))}
        d, edited, reason = await decide(t, by_id, core)
        rows.append((t, d, edited, reason))
        if args.check:
            h = t["approval"]["decision"]
            agree += d == h
            print(f"human {h:<8} rule {d:<8} {'ok ' if d == h else 'DIFF'} {t['request_text'][:60]} | human: "
                  f"{t['approval'].get('reason') or '-'} | rule: {reason}")
    if args.check:
        print(f"\nrules agree with the human on {agree}/{len(human)} decisions")
        return
    async with httpx.AsyncClient(timeout=20) as http:
        tok = (await http.post(f"{GATEWAY}/auth/login", json={"email": args.guest, "password": "password123",
                                                               "role": "guest"})).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        for t, d, edited, reason in rows:
            why = f"{TAG} {reason}"
            if d == "REJECTED":
                res = await http.post(f"{GATEWAY}/ai/tasks/{t['task_id']}/reject", headers=h, json={"reason": why})
            else:
                body = {"reason": why, **({"edited_property_id": edited} if edited else {})}
                res = await http.post(f"{GATEWAY}/ai/tasks/{t['task_id']}/approve", headers=h, json=body)
            print(f"{res.status_code} {d:<8} {t['request_text'][:60]} | {reason}")
    print(f"\n{len(rows)} simulated decisions applied (reasons start with '{TAG}')")


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
