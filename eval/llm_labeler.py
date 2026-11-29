"""Proxy second labeler (NOT a human) for the 50-request benchmark.

    python eval/llm_labeler.py --model qwen3:8b          # writes eval/labels/labeler_LLM.json (+ _meta)

Why it exists: the PDF asks for two independent human labelers. The team decided (2026-11-27) to proceed with one
human labeler (Karthik, labeler_A) and this LLM as the second, clearly disclosed as non-human in the report, and to
replace it with a second person's labels when available (rerun agreement.py + run_benchmark.py; nothing else changes).

Independence: it sees exactly what the human sees in label_tool.py (same candidates, same neutral order, same facts:
price, rating, review count, requested amenities, complaint count, worst review). It never sees an agent's score,
ranking or the baseline, and it uses a different model from the debate's parser/explainer. Temperature 0, seed 42.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time

from _common import LABELS, load_requests, requirements_for

SYSTEM = ("You are helping evaluate a rental search. Read the guest's request and the candidate homes, then pick the "
          "10 homes you would honestly recommend to THIS guest, best first. Weigh what the guest asked for (budget, "
          "amenities, rating, group size, purpose) and what the reviews say (complaints matter). Answer as JSON: "
          "`reasoning` (at most 3 sentences), then `top10` (the candidate numbers, best first, no repeats).")
SCHEMA = {"type": "object", "properties": {"reasoning": {"type": "string"},
                                           "top10": {"type": "array", "items": {"type": "integer"}}},
          "required": ["reasoning", "top10"]}


def describe(req: dict, cands: list, complaint_words) -> str:
    want = sorted(req.get("required_amenities") or [])
    lines = []
    for i, p in enumerate(cands, 1):
        bad = sum(1 for rv in p.reviews if any(w in rv.text.lower() for w in complaint_words))
        worst = min(p.reviews, key=lambda rv: rv.rating).text[:80] if p.reviews else "no reviews"
        has = " ".join(("has " if a in p.amenities else "NO ") + a for a in want) or "-"
        lines.append(f"{i}. {p.title} | ${p.nightly_price:.0f}/night | rating {p.rating or 'none'} from "
                     f"{p.review_count} reviews | sleeps {p.capacity} | {has} | complaints {bad}/{len(p.reviews)} | "
                     f"worst review: {worst}")
    return "\n".join(lines)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--name", default="LLM")
    ap.add_argument("--redo-short", action="store_true", help="redo requests with fewer than 10 picks")
    args = ap.parse_args()

    import os

    os.environ["OLLAMA_MODEL"] = args.model
    os.environ.setdefault("OLLAMA_URL", "http://localhost:11434")
    from app import dal
    from app.llm.ollama import generate_json
    from app.scoring import core

    LABELS.mkdir(exist_ok=True)
    path = LABELS / f"labeler_{args.name}.json"
    labels = json.loads(path.read_text()) if path.exists() else {}
    log = {}
    for r in load_requests():
        if r["request_id"] in labels and not (args.redo_short and len(labels[r["request_id"]]) < 10):
            continue
        req = await requirements_for(r)
        pool = await dal.load_pool(req["check_in"], req["check_out"])
        cands = sorted(core.candidates(pool, req), key=lambda p: p.property_id)  # same neutral order as the human
        user = (f"Guest request: {r['request_text']}\nDates {req['check_in']} to {req['check_out']}, "
                f"{req['guests']} guest(s).\n\nCandidates:\n{describe(req, cands, core.COMPLAINT_HINTS)}")
        t0 = time.perf_counter()
        out = None
        want = min(10, len(cands))
        prompt = user
        for _ in range(3):
            out = await generate_json(SYSTEM, prompt, SCHEMA, timeout_s=240, max_tokens=900)
            picks = [n for n in dict.fromkeys((out or {}).get("top10") or []) if isinstance(n, int)
                     and 1 <= n <= len(cands)]
            if len(picks) >= want:
                break
            # short answer: say exactly what is missing (keeps the same facts, adds no hint about which homes)
            prompt = (user + f"\n\nYour previous answer listed {len(picks)} valid candidate number(s). Return "
                      f"exactly {want} different candidate numbers between 1 and {len(cands)}, best first.")
        picks = picks[:10]
        labels[r["request_id"]] = [cands[n - 1].property_id for n in picks]
        log[r["request_id"]] = {"reasoning": (out or {}).get("reasoning"), "seconds": round(time.perf_counter() - t0)}
        path.write_text(json.dumps(labels, indent=1))
        print(f"{r['request_id']} {len(picks)} picks in {log[r['request_id']]['seconds']} s: "
              f"{(out or {}).get('reasoning', '')[:110]}", flush=True)
    meta = LABELS / f"labeler_{args.name}_meta.json"
    old = json.loads(meta.read_text()) if meta.exists() else {"reasoning": {}}
    old.update({"labeler": args.name, "human": False, "model": args.model, "temperature": 0, "seed": 42,
                "sees": "same candidates, order and facts as label_tool.py; no agent scores"})
    old["reasoning"].update(log)
    meta.write_text(json.dumps(old, indent=1))
    print(f"done: {len(labels)} requests labeled by {args.model} (non-human proxy)")


async def _run() -> None:
    from stayshare_common.db import close_all

    try:
        await main()
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
