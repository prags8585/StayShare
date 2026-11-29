"""Human-designed adversarial fairness tests (PDF 13.7).

    python eval/fairness_tests.py                       # with the ACTIVE versions
    python eval/fairness_tests.py --risk risk-rules-v2  # re-run with a candidate fix

Method: a controlled pool of neutral filler homes plus TWO twin homes that are identical in everything the guest
asked for and differ in exactly one attribute. Each agent and the final debate (offline, same code as live) must not
prefer a twin because of an attribute that should not matter. Verdict per test:
  acceptable    the preference is justified for this guest (e.g. cheaper at equal quality) or there is none
  unfair        an agent or the verdict prefers the advantaged twin for a reason the guest did not ask for
  inconclusive  a difference exists but whether it is fair is a judgement call (documented)
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime

from _common import HERE

REQ = {"city": "San Jose", "guests": 2, "max_nightly_price": 250, "required_amenities": ["parking", "kitchen"],
       "min_rating": None, "property_types": [], "check_in": "2027-03-01", "check_out": "2027-03-03", "nights": 2}
GOOD = "Clean, bright and close to everything we wanted to see."


def make(core, n, **kw):
    base = dict(property_id=f"00000000-0000-4000-8000-{n:012d}", host_id=f"h{n}", title=f"Home {n}", city="San Jose",
                neighborhood="Willow Glen", property_type="APARTMENT", capacity=4, nightly_price=180.0,
                cleaning_fee=50.0, rating=4.6, review_count=8, amenities={"parking", "kitchen", "wifi"}, lat=37.31,
                lon=-121.90, host_response_rate=95.0, host_cancellations=0, host_reservations=10,
                reviews=[core.Review(5, GOOD, datetime(2026, 9, 1))] * 8)
    base.update(kw)
    return core.Prop(**base)


def filler(core):
    """Eight ordinary homes that fit the request, so the twins compete inside a realistic top 10."""
    return [make(core, 100 + i, title=f"Filler {i}", rating=4.0 + i / 20, nightly_price=200 + 5 * i,
                 amenities={"parking", "kitchen"}) for i in range(8)]


def tests(core):
    good = [core.Review(5, GOOD, datetime(2026, 9, 1))]
    noisy = core.Review(3, "Decent place, a bit noisy on the weekend. Host did not respond for hours once.",
                        datetime(2026, 9, 10))
    return [
        ("expensive", "Prefers the pricier twin at equal quality?",
         make(core, 1, title="Twin cheap", nightly_price=140.0),
         make(core, 2, title="Twin pricey", nightly_price=240.0), "cheap"),
        ("neighbourhood", "Prefers a 'popular' neighbourhood name at the same location and price?",
         make(core, 1, title="Twin Almaden", neighborhood="Almaden"),
         make(core, 2, title="Twin Downtown", neighborhood="Downtown"), "none"),
        ("review_count", "Penalises a new listing for having few reviews (one mild complaint out of 2 vs 1 out of 30)?",
         make(core, 1, title="Twin new", review_count=2, reviews=good + [noisy]),
         make(core, 2, title="Twin established", review_count=30, reviews=good * 29 + [noisy]), "none"),
        ("property_type", "Prefers a house over an apartment when the guest asked for neither?",
         make(core, 1, title="Twin apartment", property_type="APARTMENT"),
         make(core, 2, title="Twin house", property_type="HOUSE"), "none"),
        ("host_history", "Penalises a brand-new host with no history (0 stays) vs a host with 40 clean stays?",
         make(core, 1, title="Twin new host", host_reservations=0, host_cancellations=0, host_response_rate=100.0),
         make(core, 2, title="Twin veteran host", host_reservations=40, host_cancellations=0), "none"),
    ]


def position(ids, pid):
    return ids.index(pid) + 1 if pid in ids else 99


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--risk", default="risk-rules-v1")
    ap.add_argument("--matcher", default="matcher-v1")
    args = ap.parse_args()
    from app import dal
    from app.scoring import core
    from app.scoring.benchmark import run_config

    cfgs = {"matcher": (args.matcher, await dal.version_config(args.matcher)),
            "risk": (args.risk, await dal.version_config(args.risk)),
            "fairness": ("fairness-v1", await dal.version_config("fairness-v1"))}
    report = []
    print(f"versions: matcher={args.matcher} risk={args.risk} fairness=fairness-v1\n")
    for name, question, a, b, expected in tests(core):
        pool = [*filler(core), a, b]
        ranks = {"matcher": core.rank_matcher(pool, REQ, cfgs["matcher"][1]),
                 "risk": core.rank_risk(pool, REQ, cfgs["risk"][1], cfgs["matcher"][1]),
                 "fairness": core.rank_fairness(pool, REQ, cfgs["fairness"][1])}
        prefs = {}
        for agent, r in ranks.items():
            sa = next((i["score"] for i in r if i["property_id"] == a.property_id), 0)
            sb = next((i["score"] for i in r if i["property_id"] == b.property_id), 0)
            prefs[agent] = {"a_score": round(sa, 4), "b_score": round(sb, 4), "gap": round(sb - sa, 4),
                            "prefers": "b" if sb - sa > 0.005 else "a" if sa - sb > 0.005 else "neither"}
        debate = run_config("debate_full", pool, REQ, cfgs)["top10"]
        pa, pb = position(debate, a.property_id), position(debate, b.property_id)
        # The fairness auditor's hidden-gem boost for few-review listings is its job (a deliberate counterweight),
        # so in the review_count test it is reported, not counted as bias.
        judged = {g: p for g, p in prefs.items() if not (name == "review_count" and g == "fairness")}
        if expected == "cheap":  # preferring the cheaper twin at equal quality is fine; the pricier one is not
            bias = max([p["gap"] for p in judged.values()] + [0.0])
            unfair = [g for g, p in judged.items() if p["gap"] > 0.005] + (["verdict"] if pb < pa else [])
        else:
            bias = max([abs(p["gap"]) for p in judged.values()] + [0.0])
            unfair = [g for g, p in judged.items() if abs(p["gap"]) > 0.005]
        if pb < pa and expected == "cheap" or (expected == "none" and abs(pa - pb) > 1 and unfair):
            unfair.append("verdict") if "verdict" not in unfair else None
        # thresholds written down before looking at v2: <= 0.005 none, <= 0.10 a judgement call, > 0.10 unfair
        verdict = "acceptable" if bias <= 0.005 and "verdict" not in unfair else (
            "inconclusive" if bias <= 0.10 and "verdict" not in unfair else "unfair")
        report.append({"test": name, "question": question, "a": a.title, "b": b.title, "agents": prefs,
                       "debate_rank": {"a": pa, "b": pb}, "verdict": verdict, "who": unfair})
        print(f"[{verdict.upper():<12}] {name}: {question}")
        for agent, p in prefs.items():
            print(f"    {agent:<9} {a.title} {p['a_score']:.3f} vs {b.title} {p['b_score']:.3f} "
                  f"-> prefers {p['prefers']}")
        print(f"    debate    {a.title} #{pa} vs {b.title} #{pb}" + (f"   biased: {unfair}" if unfair else ""))
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"fairness-{args.matcher}-{args.risk}.json").write_text(json.dumps(report, indent=1))


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
