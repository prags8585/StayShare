"""Human-in-the-loop study, part 2 (PDF 7.3.2): approval rate for one review batch.

    python eval/hitl_report.py --batch hitl-1

Counts APPROVED (as-is) / EDITED / REJECTED among the batch's decided recommendations, lists every edit and
rejection with its reason, and breaks the rate down by debate outcome (CONSENSUS vs RESOLVED_BY_RULE vs PARTIAL).
Writes eval/results/hitl-<batch>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter

from _common import HERE


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default="hitl-1")
    args = ap.parse_args()
    from app import dal

    tasks = [t async for t in dal.db().ai_tasks.find({"batch": args.batch}, {"_id": 0})]
    decided = [t for t in tasks if (t.get("approval") or {}).get("decision")]
    sim = [t for t in decided if (t["approval"].get("reason") or "").startswith("[simulated reviewer]")]
    hum = [t for t in decided if t not in sim]
    by = Counter(t["approval"]["decision"] for t in decided)
    print(f"batch {args.batch}: {len(tasks)} recommendations, {len(decided)} decided "
          f"({len(hum)} by a person, {len(sim)} by the simulated reviewer)")
    for label, group in (("human", hum), ("simulated", sim), ("all", decided)):
        c = Counter(t["approval"]["decision"] for t in group)
        print(f"  {label:<10} " + "  ".join(f"{k} {c[k]} ({c[k] / max(1, len(group)):.0%})"
                                            for k in ("APPROVED", "EDITED", "REJECTED")))
    rows = []
    for t in decided:
        a, r = t["approval"], t.get("result") or {}
        props = r.get("properties", {})
        rows.append({"task_id": t["task_id"], "request": t["request_text"], "outcome": r.get("outcome"),
                     "by": "simulated" if t in sim else "human",
                     "decision": a["decision"], "reason": a.get("reason"),
                     "recommended": props.get(r.get("recommended_property_id"), {}).get("title"),
                     "edited_to": props.get(a.get("edited_property_id") or "", {}).get("title")})
    print("\nby debate outcome (human decisions only):")
    for outcome in sorted({x["outcome"] for x in rows}):
        sub = [x for x in rows if x["outcome"] == outcome and x["by"] == "human"]
        ok = sum(x["decision"] == "APPROVED" for x in sub)
        print(f"  {outcome:<17} {ok}/{len(sub)} approved as-is")
    print("\nedits and rejections with reasons:")
    for x in rows:
        if x["decision"] != "APPROVED":
            print(f"  {x['decision']:<8} {x['recommended']} -> {x['edited_to'] or '-'}: {x['reason']}")
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"hitl-{args.batch}.json").write_text(json.dumps({"counts": dict(by), "total": len(tasks),
                                                             "reviewed": len(decided), "human": len(hum),
                                                             "simulated": len(sim), "rows": rows}, indent=1))


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
