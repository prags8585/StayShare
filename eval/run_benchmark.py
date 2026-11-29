"""50-request benchmark (PDF 7.3.1 steps 3-5): precision@10, recall@10, mean rank of the human top pick.

    python eval/run_benchmark.py --labels adjudicated                 # all configurations, offline (seconds)
    python eval/run_benchmark.py --labels adjudicated --config debate_full --live   # through the real stack
    python eval/run_benchmark.py --labels adjudicated --matcher matcher-v2           # evaluate a candidate version

Configurations: baseline (count of matched filters + amenities, no model), single_agent (matcher only),
debate_no_auditor (matcher + risk), debate_full (matcher + risk + fairness). Offline mode runs the same agent code
in one process; --live posts each request to /ai/requests and reads the result (slower, includes the LLM parser).
Results go to Mongo benchmark_runs and eval/results/<run>.json; the table is printed in the PDF 7.3.1 format, and
every request where the full debate does worse than the baseline is listed for the failure analysis (step 5).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime

from _common import HERE, LABELS, load_labels, load_requests, requirements_for

GATEWAY = "http://localhost:8080"


async def live_top10(r: dict, token: str) -> list[str]:
    import httpx

    async with httpx.AsyncClient(timeout=20) as http:
        h = {"Authorization": f"Bearer {token}"}
        res = await http.post(f"{GATEWAY}/ai/requests", headers=h,
                              json={"request_text": r["request_text"], "check_in": r["check_in"]})
        task_id = res.json()["task_id"]
        for _ in range(240):
            t = (await http.get(f"{GATEWAY}/ai/tasks/{task_id}", headers=h)).json()
            if t["status"] in ("AWAITING_APPROVAL", "FAILED", "TIMED_OUT"):
                break
            await asyncio.sleep(1)
        if t["status"] != "AWAITING_APPROVAL":
            return []
        return (await http.get(f"{GATEWAY}/ai/results/{task_id}", headers=h)).json()["top10"]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="adjudicated")
    ap.add_argument("--config", default="all")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--matcher", default="matcher-v1")
    ap.add_argument("--risk", default="risk-rules-v1")
    ap.add_argument("--reflection", default="on", choices=["on", "off"])
    args = ap.parse_args()

    from app import dal
    from app.scoring.benchmark import CONFIGURATIONS, run_config, score_request, summarize

    labels = load_labels(args.labels)
    requests = [r for r in load_requests() if r["request_id"] in labels]
    configs = list(CONFIGURATIONS) if args.config == "all" else [args.config]
    cfgs = {"matcher": (args.matcher, await dal.version_config(args.matcher)),
            "risk": (args.risk, await dal.version_config(args.risk)),
            "fairness": ("fairness-v1", await dal.version_config("fairness-v1"))}
    token = None
    if args.live:
        import httpx

        token = httpx.post(f"{GATEWAY}/auth/login", json={"email": "guest150@stayshare.dev",
                                                          "password": "password123", "role": "guest"}).json()[
            "access_token"]

    table, all_rows = {}, {}
    for config in configs:
        rows, t0 = [], time.perf_counter()
        for r in requests:
            req = await requirements_for(r)
            if args.live and config == "debate_full":
                top10, outcome = await live_top10(r, token), "LIVE"
            else:
                pool = await dal.load_pool(req["check_in"], req["check_out"])
                out = run_config(config, pool, req, cfgs, reflection_on=args.reflection == "on")
                top10, outcome = out["top10"], out["outcome"]
            rows.append({"request_id": r["request_id"], "purpose": r["purpose"], "top10": top10, "outcome": outcome,
                         **score_request(top10, labels[r["request_id"]])})
        table[config] = {**summarize(rows), "seconds": round(time.perf_counter() - t0, 1)}
        all_rows[config] = rows
        doc = {"run_id": f"{config}-{datetime.now(UTC):%Y%m%dT%H%M%S}", "configuration": config,
               "agent_versions": {k: v[0] for k, v in cfgs.items()}, "labels": args.labels, "live": args.live,
               "reflection": args.reflection, "metrics": table[config], "per_request": rows,
               "created_at": datetime.now(UTC)}
        await dal.db().benchmark_runs.insert_one(dict(doc))

    agreement = LABELS / "agreement.json"
    print(f"\n{len(requests)} labeled requests, labels={args.labels}, matcher={args.matcher}, risk={args.risk}, "
          f"reflection={args.reflection}{', LIVE' if args.live else ''}\n")
    print("| Configuration | Precision@10 | Recall@10 | Mean rank of top pick | Notes |\n|---|---|---|---|---|")
    names = {"baseline": "Filter-count baseline", "single_agent": "Single-agent matching only",
             "debate_no_auditor": "Full debate without Bias Auditor", "debate_full": "Full debate with Bias Auditor"}
    for c, m in table.items():
        print(f"| {names[c]} | {m['precision_at_10']:.3f} | {m['recall_at_10']:.3f} | {m['mean_rank']:.2f} | "
              f"{m['seconds']} s |")
    if agreement.exists():
        a = json.loads(agreement.read_text())
        print(f"| Human label agreement ceiling | {a['ceiling_precision_at_10']:.3f} | | | top-pick agreement "
              f"{a['top_pick_agreement']:.0%} |")
    if "baseline" in all_rows and "debate_full" in all_rows:
        base = {r["request_id"]: r for r in all_rows["baseline"]}
        worse = [r for r in all_rows["debate_full"] if r["precision_at_10"] < base[r["request_id"]]["precision_at_10"]]
        print(f"\nFailure analysis: the full debate is worse than the baseline on {len(worse)} request(s):")
        for r in worse:
            print(f"  {r['request_id']} ({r['purpose']}): debate {r['precision_at_10']:.1f} vs baseline "
                  f"{base[r['request_id']]['precision_at_10']:.1f}, outcome {r['outcome']}")
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    (out_dir / f"run-{stamp}.json").write_text(json.dumps({"table": table, "rows": all_rows}, indent=1))


async def _run(*a) -> None:
    from stayshare_common.db import close_all

    try:
        await main(*a)
    finally:
        await close_all()


if __name__ == "__main__":
    asyncio.run(_run())
