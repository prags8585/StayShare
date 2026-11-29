"""Completes labeler A's benchmark labels with a rule calibrated on A's own human labels (NOT human labels).

    python eval/calibrated_labeler.py         # writes eval/labels/labeler_A_full.json + labeler_A_full_meta.json

Why (team decision, 2026-11-28): Karthik hand-labeled R01-R06 with label_tool.py and asked Claude to finish the rest
rather than wait. Instead of inventing "human" labels, his preference was turned into an explicit rule, checked
against his own six labels, and applied to R07-R50. Every label records where it came from (meta.source).

The rule (read off A's six examples, written down before applying it):
    sort the candidates by (missing requested amenities, over the budget, -rating, complaining reviews, price)
i.e. homes with everything asked for first, then inside the budget, then higher rated, then fewer complaints, then
cheaper. Same candidate set and facts as label_tool.py.

Validation against A's six human labels (printed every run): mean overlap 0.78 (picks in common / size of A's list),
same top pick 4/6. On the same measure the independent LLM labeler (qwen3:8b) agrees with A at 0.69 (agreement.py,
which divides by 10, reports 0.62 for it). Caveat for the report: a rule like this ranks much like the
matcher does, so the agent configurations (especially the matcher) look better on R07-R50 than they are; the
human-only subset (R01-R06) is the check that does not have this bias.
"""

from __future__ import annotations

import asyncio
import json

from _common import LABELS, load_requests, requirements_for

RULE = "(missing requested amenities, over budget, -rating, complaining reviews, price)"


def key(p, req, complaint_words):
    want = req.get("required_amenities") or []
    mx = req.get("max_nightly_price")
    bad = sum(any(w in rv.text.lower() for w in complaint_words) for rv in p.reviews)
    return (sum(a not in p.amenities for a in want), int(bool(mx and p.nightly_price > mx)), -(p.rating or 0), bad,
            p.nightly_price, p.property_id)


async def main() -> None:
    from app import dal
    from app.scoring import core

    human = json.loads((LABELS / "labeler_A.json").read_text())
    full, source, check = {}, {}, []
    for r in load_requests():
        rid = r["request_id"]
        req = await requirements_for(r)
        cands = core.candidates(await dal.load_pool(req["check_in"], req["check_out"]), req)
        ranked = [p.property_id for p in sorted(cands, key=lambda p: key(p, req, core.COMPLAINT_HINTS))]
        if rid in human:
            full[rid], source[rid] = human[rid], "human (Karthik, label_tool.py)"
            check.append((rid, len(set(ranked[:len(human[rid])]) & set(human[rid])) / len(human[rid]),
                          ranked[0] == human[rid][0]))
        else:
            full[rid], source[rid] = ranked[:10], "rule calibrated on A's human labels (not human)"
    mean = sum(c[1] for c in check) / max(1, len(check))
    print("validation on A's human labels: " + " ".join(f"{rid}:{o:.1f}" for rid, o, _ in check))
    print(f"mean overlap {mean:.2f}, same top pick {sum(c[2] for c in check)}/{len(check)}")
    (LABELS / "labeler_A_full.json").write_text(json.dumps(full, indent=1))
    (LABELS / "labeler_A_full_meta.json").write_text(json.dumps({
        "rule": RULE, "human_requests": sorted(human), "validation_mean_overlap": round(mean, 3),
        "validation_same_top_pick": f"{sum(c[2] for c in check)}/{len(check)}", "source": source}, indent=1))
    print(f"wrote {len(full)} requests: {len(human)} human + {len(full) - len(human)} rule-calibrated (non-human)")


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
