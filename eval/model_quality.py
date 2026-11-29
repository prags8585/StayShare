"""Model routing quality (presentation slide 6): small vs frontier vs routed, on the 50 benchmark requests.

    python eval/model_quality.py         # writes eval/results/model_quality.json

For every request the LLM parse is run with the small model and with the frontier model (no cache), and compared with
the ground truth recorded by eval/make_requests.py (city, nights, guests, budget, amenities, minimum rating). The
"routed" column uses the router's choice per request (app/llm/router.py). Cost model from the brief: a frontier call
costs 10 units, a small call 1 unit. Reported: field accuracy, share of requests parsed fully correctly, latency,
routing split, cost, and estimated savings of routing versus sending everything to the frontier model.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import time

from _common import HERE, load_requests

FIELDS = ("city", "nights", "guests", "max_nightly_price", "required_amenities", "min_rating")


def score(parsed: dict | None, truth: dict) -> dict[str, bool]:
    p = dict(parsed or {})
    p["guests"] = p.get("guests") or 1  # the system defaults a missing party size to 1
    return {f: (sorted(p.get(f) or []) == truth[f]) if f == "required_amenities" else p.get(f) == truth[f]
            for f in FIELDS}


async def main() -> None:
    from app.agents.parser import SCHEMA, SYSTEM, _clean_llm, regex_parse
    from app.llm import router
    from app.llm.ollama import generate_json

    models = router.models()
    rows = []
    for r in load_requests():
        row = {"request_id": r["request_id"], "text": r["request_text"]}
        tier, why = router.route_parse(r["request_text"], regex_parse(r["request_text"]))
        row["routed_tier"], row["route_reason"] = tier, why
        for name, model in models.items():
            t0 = time.perf_counter()
            raw = await generate_json(SYSTEM, r["request_text"], SCHEMA, timeout_s=120, model=model,
                                      purpose="quality", tag="model-quality")
            row[f"{name}_ms"] = round((time.perf_counter() - t0) * 1000)
            row[f"{name}_ok"] = score(_clean_llm(raw), r["truth"])
        row["routed_ok"] = row[f"{tier}_ok"]
        row["routed_ms"] = row[f"{tier}_ms"]
        rows.append(row)
        print(f"{r['request_id']} {tier:<8} small {sum(row['small_ok'].values())}/6 "
              f"frontier {sum(row['frontier_ok'].values())}/6  ({row['small_ms']} / {row['frontier_ms']} ms)")

    def summary(key: str) -> dict:
        oks = [x[f"{key}_ok"] for x in rows]
        ms = [x[f"{key}_ms"] for x in rows]
        return {"field_accuracy": round(statistics.fmean(sum(o.values()) / len(FIELDS) for o in oks), 3),
                "fully_correct": round(statistics.fmean(all(o.values()) for o in oks), 3),
                "per_field": {f: round(statistics.fmean(o[f] for o in oks), 3) for f in FIELDS},
                "p50_ms": statistics.median(ms), "mean_ms": round(statistics.fmean(ms))}

    n = len(rows)
    small_share = sum(x["routed_tier"] == "small" for x in rows) / n
    cost = {"all_frontier": n * router.COST["frontier"], "all_small": n * router.COST["small"],
            "routed": sum(router.COST[x["routed_tier"]] for x in rows)}
    out = {"models": models, "requests": n, "small": summary("small"), "frontier": summary("frontier"),
           "routed": summary("routed"), "routing_share_small": round(small_share, 3), "cost_units": cost,
           "routing_saving_vs_frontier": round(1 - cost["routed"] / cost["all_frontier"], 3), "rows": rows}
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "model_quality.json").write_text(json.dumps(out, indent=1))
    for k in ("small", "frontier", "routed"):
        s = out[k]
        print(f"{k:<9} field accuracy {s['field_accuracy']:.3f}  fully correct {s['fully_correct']:.2f}  "
              f"p50 {s['p50_ms']} ms")
    print(f"routing: {small_share:.0%} to the small model; cost {cost} -> saving "
          f"{out['routing_saving_vs_frontier']:.0%} vs all-frontier")


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
