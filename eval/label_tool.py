"""Hand-labeling tool for the 50-request benchmark (PDF 7.3.1 step 2).

    python eval/label_tool.py --labeler B          # labeler B (Vedant), then C (Sreeram), independently
    python eval/label_tool.py --labeler B --from R12

For each request it lists every property that passes the hard filters (city, capacity, dates free) with the facts a
person needs: price, rating, review count, amenities and a short review sample. It shows NO agent score and NO
baseline rank, so the labels are not biased by the system being evaluated. Type the numbers of your top 10 in order
(best first). Saved after every request to eval/labels/labeler_<X>.json, so you can stop and continue.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from _common import LABELS, load_requests, requirements_for


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labeler", required=True, help="letter or name, e.g. B")
    ap.add_argument("--from", dest="start", default=None, help="request_id to start from")
    args = ap.parse_args()

    from app import dal
    from app.scoring import core

    LABELS.mkdir(exist_ok=True)
    path = LABELS / f"labeler_{args.labeler}.json"
    labels = json.loads(path.read_text()) if path.exists() else {}
    started = args.start is None
    for r in load_requests():
        started = started or r["request_id"] == args.start
        if not started or r["request_id"] in labels:
            continue
        req = await requirements_for(r)
        pool = await dal.load_pool(req["check_in"], req["check_out"])
        cands = sorted(core.candidates(pool, req), key=lambda p: p.property_id)  # neutral order, not a ranking
        want = sorted(req.get("required_amenities") or [])
        print("\n" + "=" * 110)
        print(f"{r['request_id']} ({r['purpose']}): {r['request_text']}")
        print(f"dates {req['check_in']} -> {req['check_out']} | guests {req['guests']} | budget "
              f"{'$' + str(int(req['max_nightly_price'])) if req.get('max_nightly_price') else 'none'} | min rating "
              f"{req.get('min_rating') or 'none'} | asked for: {', '.join(want) or 'nothing specific'}")
        print(f"{len(cands)} homes are free for these dates and big enough (listed in a neutral order, no AI scores)")
        print("-" * 110)
        for i, p in enumerate(cands, 1):
            has = " ".join(("✓" if a in p.amenities else "✗") + a for a in want) or "-"
            bad = [rv for rv in p.reviews if any(w in rv.text.lower() for w in core.COMPLAINT_HINTS)]
            sample = min(p.reviews, key=lambda rv: rv.rating).text if p.reviews else "no reviews yet"
            print(f"{i:>3}. {p.title:<38} ${p.nightly_price:>4.0f}  ★{p.rating or '-':<4} ({p.review_count} rev)  "
                  f"sleeps {p.capacity:<2} {has}")
            print(f"     complaints {len(bad)}/{len(p.reviews)} | worst review: \"{sample[:80]}\" | also: "
                  f"{', '.join(sorted(p.amenities - set(want)))}")
        while True:
            raw = input("\nYour top 10, best first (e.g. 4 12 1 ...), or 'q' to stop: ").strip()
            if raw == "q":
                return
            try:
                picks = [cands[int(x) - 1].property_id for x in raw.replace(",", " ").split()]
            except (ValueError, IndexError):
                print("numbers from the list only")
                continue
            if len(picks) != len(set(picks)) or not 1 <= len(picks) <= 10:
                print("give 1 to 10 different numbers")
                continue
            break
        labels[r["request_id"]] = picks
        path.write_text(json.dumps(labels, indent=1))
        print(f"saved {len(labels)}/50 to {path}")


async def _run(*a) -> None:
    from stayshare_common.db import close_all

    try:
        await main(*a)
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
