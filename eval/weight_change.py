"""Explainable comparison, part "change one scoring weight and rerun" (PDF 13.6).

    python eval/weight_change.py                                  # price weight 0.30 -> 0.55 (others rescaled)
    python eval/weight_change.py --weight rating --to 0.50

Runs the PDF example request through the full debate (offline, same code as live) with matcher-v1, then again with
one matcher weight changed, and prints how each agent's top 5 and the final recommendation move, with the score
components of every property whose rank changed. Nothing is stored as a version: this is an experiment.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from copy import deepcopy

from _common import HERE

TEXT = "I need a two-night stay in San Jose for two people, under $250 per night, with parking and a kitchen"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weight", default="price", choices=["amenities", "price", "rating", "location"])
    ap.add_argument("--to", type=float, default=0.55)
    ap.add_argument("--check-in", default="2026-12-11")
    args = ap.parse_args()
    from app import dal
    from app.agents.parser import regex_parse, resolve_dates
    from app.scoring import core
    from app.scoring.benchmark import run_config

    req = resolve_dates(regex_parse(TEXT), args.check_in, None)
    pool = await dal.load_pool(req["check_in"], req["check_out"])
    titles = {p.property_id: f"{p.title} (${p.nightly_price:.0f}, ★{p.rating})" for p in pool}
    base = {"matcher": ("matcher-v1", await dal.version_config("matcher-v1")),
            "risk": ("risk-rules-v1", await dal.version_config("risk-rules-v1")),
            "fairness": ("fairness-v1", await dal.version_config("fairness-v1"))}
    changed = deepcopy(base)
    w = changed["matcher"][1]["weights"]
    old = w[args.weight]
    rest = sum(v for k, v in w.items() if k != args.weight)
    for k in w:
        w[k] = round(args.to if k == args.weight else w[k] * (1 - args.to) / rest, 4)
    print(f"request: {TEXT} ({req['check_in']})\nchange: matcher weight '{args.weight}' {old} -> {args.to}; "
          f"weights now {w}\n")

    out = {}
    for label, cfgs in (("before", base), ("after", changed)):
        m = core.rank_matcher(pool, req, cfgs["matcher"][1])
        d = run_config("debate_full", pool, req, cfgs)
        out[label] = {"matcher_top5": [i["property_id"] for i in m[:5]], "debate_top10": d["top10"],
                      "outcome": d["outcome"], "components": {i["property_id"]: i["components"] for i in m[:10]},
                      "scores": {i["property_id"]: i["score"] for i in m[:10]}}
    for label in ("before", "after"):
        o = out[label]
        print(f"{label.upper()}: debate recommends {titles[o['debate_top10'][0]]} ({o['outcome']})")
        for n, pid in enumerate(o["matcher_top5"], 1):
            print(f"   matcher #{n} {titles[pid]:<55} score {o['scores'][pid]:.3f}  {o['components'][pid]}")
    b, a = out["before"]["matcher_top5"], out["after"]["matcher_top5"]
    moved = [(pid, b.index(pid) + 1 if pid in b else None, a.index(pid) + 1 if pid in a else None)
             for pid in dict.fromkeys(b + a) if (b.index(pid) if pid in b else 9) != (a.index(pid) if pid in a else 9)]
    print("\nwhat moved in the matcher's top 5 and why:")
    for pid, rb, ra in moved:
        comp = out["after"]["components"].get(pid) or out["before"]["components"].get(pid)
        print(f"   {titles[pid]:<55} #{rb or '-'} -> #{ra or '-'}   components {comp}")
    same = out["before"]["debate_top10"][0] == out["after"]["debate_top10"][0]
    print(f"\nfinal recommendation {'unchanged' if same else 'CHANGED'}: the chair's rule weighs match and safety "
          f"half and half, so a matcher weight moves the final pick only when the match gap is large enough")
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"weight-change-{args.weight}-{args.to}.json").write_text(json.dumps(out, indent=1))


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
