"""Self-improvement, controlled (PDF 7.5.4): propose a new matcher version from human feedback, never promote it.

    python eval/propose_version.py                 # look at ai_feedback, propose matcher-v2 if the evidence is enough
    python eval/run_benchmark.py --labels adjudicated --matcher matcher-v2   # compare v2 with v1 and the baseline
    POST /ai/versions/matcher-v2/promote {"approved_by": "..."}            # a person decides (or the host page)

Rule (written down before looking at the feedback, so it can be defended): look at EDITED decisions, where the
person picked another home from the top 10, and compare the chosen home with the recommended one:
  * cheaper           -> "price" signal:  price weight +0.10 and value_slope 0.3 (cheaper homes inside the budget fit
                         better; v1 scores every in-budget home 1.0, see eval/weight_change.py)
  * higher rated      -> "rating" signal: rating weight +0.10
The strongest signal is proposed only if it appears in at least MIN_EDITS edits AND at least 60% of all edits.
Otherwise the feedback is recorded as insufficient or inconsistent and nothing is proposed. The new version is a
CANDIDATE: never used until a person promotes it. The old version is never changed and stays available for rollback.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime

from _common import HERE  # noqa: F401  (sets up the import path)

MIN_EDITS = 4


async def main(base_version: str = "matcher-v1", new_version: str = "matcher-v2", batch: str = "hitl-1") -> None:
    from app import dal

    db = dal.db()
    # only the study's own feedback (end-to-end tests also write feedback)
    ids = [t["task_id"] async for t in db.ai_tasks.find({"batch": batch}, {"task_id": 1})]
    q = {"task_id": {"$in": ids}}
    edits = [f async for f in db.ai_feedback.find({**q, "decision": "EDITED"})]
    total = await db.ai_feedback.count_documents(q)
    signals = {"price": 0, "rating": 0}
    for f in edits:
        props = await dal.property_summaries([f["recommended_property_id"], f["edited_property_id"]])
        rec, chosen = props.get(f["recommended_property_id"]), props.get(f["edited_property_id"])
        if not rec or not chosen:
            continue
        if chosen["nightly_price"] < rec["nightly_price"]:
            signals["price"] += 1
        if (chosen["rating"] or 0) > (rec["rating"] or 0):
            signals["rating"] += 1
    print(f"feedback: {total} decisions, {len(edits)} edits; edits toward a cheaper home {signals['price']}, "
          f"toward a higher-rated home {signals['rating']}")
    best = max(signals, key=signals.get)
    n = signals[best]
    if n < MIN_EDITS or n / max(1, len(edits)) < 0.6:
        reason = (f"insufficient feedback (strongest signal '{best}' in {n} edits < {MIN_EDITS})" if n < MIN_EDITS
                  else f"inconsistent feedback (strongest signal '{best}' in only {n}/{len(edits)} edits)")
        await db.agent_versions.update_one({"version": base_version}, {"$push": {"history": {
            "at": datetime.now(UTC), "action": "PROPOSAL_REJECTED", "reason": reason, "signals": signals,
            "edits": len(edits)}}})
        print(f"no new version proposed: {reason}")
        return
    cfg = await dal.version_config(base_version)
    w = dict(cfg["weights"])
    others = [k for k in w if k != best]
    w[best] = round(w[best] + 0.10, 3)
    for k in others:
        w[k] = round(w[k] - 0.10 / len(others), 3)
    new_cfg = {**cfg, "weights": w, **({"value_slope": 0.3} if best == "price" else {})}
    await db.agent_versions.update_one({"version": new_version}, {"$set": {
        "version": new_version, "agent": "matcher", "config": new_cfg, "status": "CANDIDATE", "metrics": {},
        "derived_from": base_version, "evidence": {"edits": len(edits), "signals": signals, "signal": best},
        "reason": f"{n} of {len(edits)} edits chose a {'cheaper' if best == 'price' else 'higher-rated'} home",
        "created_at": datetime.now(UTC)}}, upsert=True)
    print(f"proposed {new_version} (CANDIDATE, not active): weights {cfg['weights']} -> {w}")
    print("next: run_benchmark.py --matcher matcher-v2, then a person promotes it if precision/fairness hold up")


async def _run(*a) -> None:
    from stayshare_common.db import close_all

    try:
        await main(*a)
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run(*sys.argv[1:4]))
