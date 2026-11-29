"""Reproducible performance experiments (PDF Section 9, main.md Phase 6).

    .venv/bin/python perf/run_experiments.py all            # or: search index booking kafka recovery
    .venv/bin/python perf/run_experiments.py search --threads 10,50,100 --requests 2000

Every run writes perf/results/<experiment>.csv + .json (with the machine spec and settings) and SVG graphs in
perf/graphs/. Load comes from Apache JMeter (perf/jmeter/*.jmx, CLI mode) except where JMeter cannot express the
scenario (Kafka partition spreading, killing a consumer): those use the team's Python harnesses, same gateway.

Data: the seed (240 properties) plus 20,000 synthetic properties loaded for the search experiments and removed
afterwards (evidence/properties/bench_search.py), so every search runs against 20,240 listings.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pymongo
import pymysql

HERE = Path(__file__).parent
REPO = HERE.parent
RESULTS, GRAPHS = HERE / "results", HERE / "graphs"
GW = "http://localhost:8080"
sys.path.insert(0, str(HERE))
import svg  # noqa: E402


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bench_search = load_module(REPO / "evidence/properties/bench_search.py", "bench_search")


def machine() -> dict:
    def sh(cmd: str) -> str:
        try:
            return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:  # noqa: BLE001
            return "?"

    return {"os": platform.platform(), "cpu": sh("sysctl -n machdep.cpu.brand_string") or platform.processor(),
            "cores": sh("sysctl -n hw.ncpu"), "memory_gb": round(int(sh("sysctl -n hw.memsize") or 0) / 2**30, 1),
            "docker": sh("docker info --format '{{.NCPU}} CPUs, {{.MemTotal}} bytes'"),
            "jmeter": sh("jmeter --version 2>/dev/null | grep -o '5\\.[0-9.]*' | head -1"),
            "date": datetime.now(UTC).isoformat(timespec="seconds")}


def stats(samples: list[dict]) -> dict:
    """Summary of JMeter samples (one label): throughput over the wall time, latency percentiles, error rate."""
    if not samples:
        return {}
    lat = sorted(s["elapsed"] for s in samples)
    start = min(s["ts"] for s in samples)
    end = max(s["ts"] + s["elapsed"] for s in samples)

    def p(q: float) -> float:
        return float(lat[min(len(lat) - 1, int(len(lat) * q))])

    return {"requests": len(samples), "throughput_rps": round(len(samples) / max(0.001, (end - start) / 1000), 1),
            "avg_ms": round(statistics.fmean(lat), 1), "p50_ms": p(0.5), "p95_ms": p(0.95), "p99_ms": p(0.99),
            "error_rate": round(sum(not s["ok"] for s in samples) / len(samples), 4)}


def jmeter(plan: str, tag: str, props: dict) -> list[dict]:
    """Run a JMeter plan in CLI mode and return the load samples (setUp login excluded)."""
    RESULTS.mkdir(exist_ok=True)
    jtl = RESULTS / f"{tag}.jtl"
    jtl.unlink(missing_ok=True)
    cmd = ["jmeter", "-n", "-t", str(HERE / "jmeter" / plan), "-l", str(jtl),
           "-Jjmeter.save.saveservice.output_format=csv", *[f"-J{k}={v}" for k, v in props.items()]]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO)  # plans use repo-relative paths
    if r.returncode != 0:
        raise RuntimeError(f"jmeter failed: {r.stdout[-500:]} {r.stderr[-500:]}")
    out = []
    with open(jtl) as f:
        for row in csv.DictReader(f):
            if "login" in row["label"].lower():
                continue
            out.append({"ts": int(row["timeStamp"]), "elapsed": int(row["elapsed"]), "ok": row["success"] == "true",
                        "label": row["label"], "code": row["responseCode"]})
    return out


def save(name: str, rows: list[dict], meta: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    GRAPHS.mkdir(exist_ok=True)
    if rows:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(RESULTS / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
    (RESULTS / f"{name}.json").write_text(json.dumps({"machine": machine(), **meta, "rows": rows}, indent=1,
                                                     default=str))
    print(f"saved perf/results/{name}.csv")


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], check=True, cwd=REPO, capture_output=True)


def login(email: str = "guest1@stayshare.dev", role: str = "guest") -> str:
    return httpx.post(f"{GW}/auth/login", json={"email": email, "password": "password123", "role": role}).json()[
        "access_token"]


# --------------------------------------------------------------------------------------------- experiments


def exp_search(threads: list[int], total: int) -> list[dict]:
    """PDF 9 'Property search': throughput, avg, p50/p95/p99 and error rate under increasing concurrency."""
    rows = []
    for cache in ("on", "off"):
        bench_search.set_cache_ttl(None if cache == "on" else 0)
        time.sleep(3)
        for t in threads:
            loops = max(3, total // t)
            jmeter("search_cache.jmx", f"search-warm-{cache}", {"threads": min(t, 10), "loops": 3, "ramp": 1})
            s = stats(jmeter("search_cache.jmx", f"search-{cache}-{t}", {"threads": t, "loops": loops,
                                                                         "ramp": max(1, t // 20)}))
            rows.append({"cache": cache, "threads": t, **s})
            print(f"search cache={cache} threads={t}: {s}")
    bench_search.set_cache_ttl(None)
    save("search_concurrency", rows, {"experiment": "property search vs concurrency", "dataset": "20,240 properties",
                                      "plan": "perf/jmeter/search_cache.jmx", "queries": 24})
    ts = [str(t) for t in threads]
    for metric, label in (("throughput_rps", "requests per second"), ("p95_ms", "p95 latency (ms)")):
        svg.lines(str(GRAPHS / f"search_{metric}.svg"), f"Property search: {label} vs concurrent users",
                  f"{label}; 20,240 properties; JMeter", ts,
                  {f"cache {c}": [r[metric] for r in rows if r["cache"] == c] for c in ("on", "off")})
    return rows


def exp_index(threads: int, total: int) -> list[dict]:
    """PDF 9 'Database indexing': search latency with and without idx_prop_search (cache off so MySQL works)."""
    bench_search.set_cache_ttl(0)
    time.sleep(3)
    rows = []
    for visible in (True, False):
        bench_search.set_index(visible)
        s = stats(jmeter("search_cache.jmx", f"index-{visible}", {"threads": threads, "loops": total // threads,
                                                                  "ramp": 2}))
        rows.append({"index": "on" if visible else "off", "explain": bench_search.explain(visible), **s})
        print(f"index visible={visible}: {s}")
    bench_search.set_index(True)
    bench_search.set_cache_ttl(None)
    save("db_indexing", rows, {"experiment": "search latency with/without idx_prop_search", "threads": threads,
                               "cache": "off"})
    svg.bars(str(GRAPHS / "db_indexing.svg"), "Search latency with and without the index (cache off)",
             f"milliseconds; {threads} concurrent users; 20,240 properties", ["avg", "p50", "p95", "p99"],
             {f"index {r['index']}": [r["avg_ms"], r["p50_ms"], r["p95_ms"], r["p99_ms"]] for r in rows})
    return rows


def _decision_latency(property_id: str, after: datetime) -> list[float]:
    """Seconds from booking.requested (API publish) to booking.pending|rejected (worker publish), per trace."""
    db = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]
    ev = list(db.event_log.find({"payload.property_id": property_id, "received_at": {"$gte": after},
                                 "event_type": {"$in": ["booking.requested", "booking.pending",
                                                        "booking.rejected"]}}, {"trace_id": 1, "event_type": 1,
                                                                                "timestamp": 1}))
    req, dec = {}, {}
    for e in ev:
        ts = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00"))
        (req if e["event_type"] == "booking.requested" else dec)[e["trace_id"]] = ts
    return [(dec[t] - req[t]).total_seconds() for t in req if t in dec]


def exp_booking(threads: int, loops: int) -> list[dict]:
    """PDF 9 'Booking request': end-to-end time from the API request through Kafka, the worker and MySQL."""
    db = pymysql.connect(host="localhost", port=13306, user="stayshare", password="stayshare", database="stayshare",
                         autocommit=True)
    cur = db.cursor()
    pid = str(uuid.uuid4())
    host = cur.execute("SELECT host_id FROM hosts LIMIT 1") and cur.fetchone()[0]
    cur.execute("INSERT INTO properties (property_id, host_id, title, property_type, city, capacity, nightly_price) "
                "VALUES (%s,%s,'ZPERF booking target','HOUSE','San Jose',6,100)", (pid, host))
    t0 = datetime.now(UTC)
    try:
        s = stats(jmeter("booking_request.jmx", "booking", {"threads": threads, "loops": loops, "property": pid,
                                                            "ramp": 2}))
        time.sleep(5)
        lat = sorted(_decision_latency(pid, t0))
        stored = cur.execute("SELECT COUNT(*) FROM reservations WHERE property_id=%s", (pid,)) and cur.fetchone()[0]
    finally:
        cur.execute("DELETE FROM reservation_status_history WHERE reservation_id IN (SELECT reservation_id FROM "
                    "reservations WHERE property_id=%s)", (pid,))
        cur.execute("DELETE FROM reservations WHERE property_id=%s", (pid,))
        cur.execute("DELETE FROM processed_events WHERE idempotency_key LIKE %s", (f"%{pid}%",))
        cur.execute("DELETE FROM properties WHERE property_id=%s", (pid,))
        db.close()

    def p(q: float) -> float | None:
        return round(lat[min(len(lat) - 1, int(len(lat) * q))] * 1000, 1) if lat else None

    row = {**{f"ack_{k}": v for k, v in s.items()}, "decided": len(lat), "stored": stored,
           "decision_p50_ms": p(0.5), "decision_p95_ms": p(0.95), "decision_p99_ms": p(0.99)}
    print(f"booking: {row}")
    save("booking_e2e", [row], {"experiment": "booking request end to end", "threads": threads, "loops": loops,
                                "plan": "perf/jmeter/booking_request.jmx",
                                "decision": "booking.requested timestamp (API) -> booking.pending/rejected (worker)"})
    svg.bars(str(GRAPHS / "booking_e2e.svg"), "Booking: HTTP acknowledgement vs request-to-decision",
             f"milliseconds; {threads} users x {loops} requests; one property", ["p50", "p95", "p99"],
             {"HTTP 202 (API)": [row["ack_p50_ms"], row["ack_p95_ms"], row["ack_p99_ms"]],
              "API -> Kafka -> worker -> MySQL decision": [row["decision_p50_ms"], row["decision_p95_ms"],
                                                         row["decision_p99_ms"]]})
    return [row]


def exp_kafka(requests: int) -> list[dict]:
    """PDF 9 'Kafka scaling': one vs three booking-worker consumers in the same group (bench_booking.py)."""
    out = subprocess.run([sys.executable, str(REPO / "evidence/bookings/bench_booking.py"), "--requests",
                          str(requests)], capture_output=True, text=True, cwd=REPO)
    res = json.loads((REPO / "evidence/bookings/results.json").read_text())
    print(out.stdout[-600:])
    rows = [{"workers": int(k.split()[0]), "accepted": r["accepted"], "rows": r["rows_created"],
             "drain_s": r["drain_seconds"], "rows_per_s": r["throughput_per_s"], "ack_p50_ms": r["ack_p50_ms"],
             "api_to_db_p50_ms": r["e2e_p50_ms"], "api_to_db_p95_ms": r["e2e_p95_ms"]} for k, r in res.items()]
    save("kafka_scaling", rows, {"experiment": "1 vs 3 booking-worker consumers", "requests": requests,
                                 "harness": "evidence/bookings/bench_booking.py (30 properties, 3 partitions)"})
    svg.bars(str(GRAPHS / "kafka_scaling.svg"), "Kafka scaling: booking-worker consumers in one group",
             "reservations processed per second", [f"{r['workers']} worker(s)" for r in rows],
             {"rows/s": [r["rows_per_s"] for r in rows]}, fmt="{:.1f}")
    return rows


def exp_recovery(n: int) -> list[dict]:
    """PDF 9 'Failure recovery': worker stopped under load -> restart -> recovery time, duplicates, DLQ, consistency."""
    db = pymysql.connect(host="localhost", port=13306, user="stayshare", password="stayshare", database="stayshare",
                         autocommit=True)
    cur = db.cursor()
    mongo = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]
    host = cur.execute("SELECT host_id FROM hosts LIMIT 1") and cur.fetchone()[0]
    pid = str(uuid.uuid4())
    cur.execute("INSERT INTO properties (property_id, host_id, title, property_type, city, capacity, nightly_price) "
                "VALUES (%s,%s,'ZPERF recovery target','HOUSE','San Jose',6,100)", (pid, host))
    tok = login()
    dlq_before = mongo.dlq_messages.count_documents({})
    try:
        compose("stop", "booking-worker")
        ids = []
        with httpx.Client(timeout=10) as h:
            for i in range(n):
                ci = date.today() + timedelta(days=700 + 3 * i)
                r = h.post(f"{GW}/bookings/request", headers={"Authorization": f"Bearer {tok}",
                                                              "Idempotency-Key": f"zperf-rec-{uuid.uuid4()}"},
                           json={"property_id": pid, "check_in": str(ci), "check_out": str(ci + timedelta(days=2)),
                                 "guest_count": 2})
                ids.append(r.json().get("reservation_id"))
            # a duplicate retry of the first request must not create a second reservation
        stored_while_down = cur.execute("SELECT COUNT(*) FROM reservations WHERE property_id=%s", (pid,)) and \
            cur.fetchone()[0]
        for _ in range(3):  # three malformed events: must go to the DLQ, never crash the worker
            subprocess.run(["docker", "compose", "run", "--rm", "--no-deps", "-v", f"{REPO}/scripts:/repo/scripts",
                            "analytics-service", "python", "/repo/scripts/publish_event.py", "--topic",
                            "booking.requested", "--bad"], cwd=REPO, capture_output=True)
        t0 = time.monotonic()
        compose("start", "booking-worker")
        stored = 0
        while time.monotonic() - t0 < 120:
            stored = cur.execute("SELECT COUNT(*) FROM reservations WHERE property_id=%s", (pid,)) and cur.fetchone()[0]
            if stored >= n:
                break
            time.sleep(0.2)
        recovery_s = round(time.monotonic() - t0, 2)
        time.sleep(3)
        stored = cur.execute("SELECT COUNT(*) FROM reservations WHERE property_id=%s", (pid,)) and cur.fetchone()[0]
        distinct = cur.execute("SELECT COUNT(DISTINCT reservation_id) FROM reservations WHERE property_id=%s",
                               (pid,)) and cur.fetchone()[0]
        overlaps = cur.execute(
            "SELECT COUNT(*) FROM reservations a JOIN reservations b ON a.property_id=b.property_id AND "
            "a.reservation_id<b.reservation_id AND a.check_in<b.check_out AND b.check_in<a.check_out "
            "AND a.status IN ('PENDING','CONFIRMED') AND b.status IN ('PENDING','CONFIRMED') WHERE a.property_id=%s",
            (pid,)) and cur.fetchone()[0]
        row = {"requests_while_down": n, "stored_while_down": stored_while_down,
               "recovery_s_from_restart": recovery_s, "stored_after": stored, "duplicates": stored - distinct,
               "lost": n - stored, "double_bookings": overlaps,
               "dlq_added": mongo.dlq_messages.count_documents({}) - dlq_before}
    finally:
        compose("start", "booking-worker")
        cur.execute("DELETE FROM reservation_status_history WHERE reservation_id IN (SELECT reservation_id FROM "
                    "reservations WHERE property_id=%s)", (pid,))
        cur.execute("DELETE FROM reservations WHERE property_id=%s", (pid,))
        cur.execute("DELETE FROM properties WHERE property_id=%s", (pid,))
        db.close()
    print(f"recovery: {row}")
    save("failure_recovery", [row], {"experiment": "booking-worker stopped under load, then restarted",
                                     "note": "recovery time includes container start and Kafka group rejoin"})
    return [row]


AI_MODES = [("B", "B: baseline (sync)"), ("S", "B+S: + semantic cache"), ("K", "B+S+K: + Kafka agents"),
            ("KR", "B+S+K+R: + model routing")]


def _ai_wait_idle(tag: str, timeout_s: int = 240) -> None:
    db = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        busy = db.ai_tasks.count_documents({"perf.tag": tag, "status": {"$nin": [
            "AWAITING_APPROVAL", "APPROVED", "EDITED", "REJECTED", "FAILED", "TIMED_OUT"]}})
        if not busy:
            return
        time.sleep(2)


def _ai_wait_quiet(quiet_s: int = 15, timeout_s: int = 300) -> float:
    """Wait until no LLM call has finished for `quiet_s` seconds, so one setup's leftover work (Kafka backlog,
    in-flight model calls) cannot slow down the next setup. Returns the seconds waited."""
    db = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        last = db.ai_llm_calls.find_one({}, sort=[("at", -1)])
        if last is None or (datetime.now(UTC) - last["at"].replace(tzinfo=UTC)).total_seconds() > quiet_s:
            break
        time.sleep(3)
    return round(time.monotonic() - t0, 1)


def ai_graphs(rows: list[dict], threads: int) -> None:
    """Slide-5 graphs. Throughput shows two bars: every completed answer, and the ones whose explanation the LLM
    actually wrote (or the cache served); without the second bar a setup that silently falls back looks fastest."""
    cats = [r["mode"] for r in rows]

    def llm_rate(r: dict) -> float:
        return (r.get("explain_llm_rate") or 0) + (r.get("explain_cache_hit_rate") or 0)

    svg.bars(str(GRAPHS / "ai_throughput.svg"), f"Throughput: completed recommendations per minute ({threads} users)",
             "recommendations per minute", cats,
             {"completed/min": [r["throughput_per_min"] for r in rows],
              "with LLM explanation/min": [round(r["throughput_per_min"] * llm_rate(r), 2) for r in rows]},
             fmt="{:.1f}")
    svg.bars(str(GRAPHS / "ai_latency.svg"), f"Latency of completed recommendations ({threads} users)",
             "seconds", cats, {"p50": [r["p50_ms"] / 1000 if r["p50_ms"] else None for r in rows],
                               "p95": [r["p95_ms"] / 1000 if r["p95_ms"] else None for r in rows]}, fmt="{:.1f}")
    svg.bars(str(GRAPHS / "ai_errors.svg"), "Failed or timed-out requests", "percent of requests", cats,
             {"error %": [100 * r["error_rate"] if r["error_rate"] is not None else None for r in rows]},
             fmt="{:.0f}%")
    svg.bars(str(GRAPHS / "ai_llm_cost.svg"), "LLM cost per completed recommendation",
             "cost units (frontier call = 10, small call = 1)", cats,
             {"cost/completed": [r["cost_units_per_completed"] for r in rows]}, fmt="{:.1f}")
    svg.bars(str(GRAPHS / "ai_fallback.svg"), "Answers the LLM could not give (fallback used)",
             "percent of parses / explanations", cats,
             {"parse fallback %": [100 * (r.get("parse_fallback_rate") or 0) for r in rows],
              "explanation fallback %": [100 * (r.get("explain_fallback_rate") or 0) for r in rows]}, fmt="{:.0f}%")


def exp_ai(threads: int, duration: int, timeout: int, replicas: int) -> list[dict]:
    """Slide 5: B / B+S / B+S+K / B+S+K+R at `threads` simultaneous users (closed loop) for `duration` seconds.
    Slide 6 numbers come from the same runs: cache-hit rate, model calls per request, routing split, cost units."""
    db = pymongo.MongoClient("mongodb://localhost:27027")["stayshare"]
    run = datetime.now(UTC).strftime("%m%d%H%M")
    rows = []
    for mode, label in AI_MODES:
        tag = f"cfg-{mode}-{run}"
        waited = _ai_wait_quiet()
        db.ai_semantic_cache.delete_many({})  # every configuration starts with a cold cache
        if mode.startswith("K"):  # Kafka lets the agents scale out across the 3 partitions
            compose("up", "-d", "--no-recreate", "--scale", f"ai-parser={replicas}", "--scale",
                    f"ai-explainer={replicas}", "ai-parser", "ai-explainer")
            time.sleep(8)
        t0 = datetime.now(UTC)
        samples = jmeter("ai_configs.jmx", f"ai-{mode}", {"MODE": mode, "threads": threads, "duration": duration,
                                                          "ramp": 10, "timeout": timeout, "tag": tag})
        if mode.startswith("K"):
            _ai_wait_idle(tag)
        ok = [x for x in samples if x["ok"]]
        calls = list(db.ai_llm_calls.find({"tag": tag}))
        n = len(samples)
        parse_calls = [c for c in calls if c["purpose"] == "parse"]
        events = list(db.ai_perf_events.find({"tag": tag}))

        def share(stage: str, source: str, events: list = events) -> float | None:
            ev = [e for e in events if e["stage"] == stage]
            return round(sum(e["source"] == source for e in ev) / len(ev), 3) if ev else None

        explain_calls = [c for c in calls if c["purpose"] == "explain"]
        small = os.environ.get("AI_SMALL_MODEL", "qwen3:4b")
        cost = sum(1 if c["model"] == small else 10 for c in calls)
        lat = sorted(x["elapsed"] for x in ok)

        def p(q: float, v: list = lat) -> float | None:
            return float(v[min(len(v) - 1, int(len(v) * q))]) if v else None

        codes: dict[str, int] = {}
        for x in samples:
            if not x["ok"]:
                codes[x["code"]] = codes.get(x["code"], 0) + 1
        row = {"mode": mode, "label": label, "users": threads, "duration_s": duration, "requests": n,
               "completed": len(ok), "throughput_per_min": round(60 * len(ok) / duration, 2),
               "avg_ms": round(statistics.fmean(lat), 0) if lat else None, "p50_ms": p(0.5), "p95_ms": p(0.95),
               "error_rate": round(1 - len(ok) / n, 3) if n else None, "errors": codes,
               "llm_calls": len(calls), "llm_calls_per_request": round(len(calls) / n, 3) if n else None,
               "llm_failed_or_timed_out": sum(not c["ok"] for c in calls),
               "parses_done": sum(e["stage"] == "parse" for e in events),
               "parse_cache_hit_rate": share("parse", "cache"), "parse_llm_rate": share("parse", "llm"),
               "parse_fallback_rate": share("parse", "fallback"),
               "explain_cache_hit_rate": share("explain", "cache"), "explain_llm_rate": share("explain", "llm"),
               "explain_fallback_rate": share("explain", "fallback"),
               "parse_llm_calls": len(parse_calls),
               "explain_calls": len(explain_calls),
               "small_model_calls": sum(c["model"] == small for c in calls),
               "frontier_model_calls": sum(c["model"] != small for c in calls),
               "cost_units": cost, "cost_units_per_completed": round(cost / len(ok), 2) if ok else None,
               "llm_ms_total": round(sum(c["ms"] for c in calls)), "started": t0.isoformat(timespec="seconds"),
               "waited_for_quiet_llm_s": waited}
        rows.append(row)
        keys = ("requests", "completed", "throughput_per_min", "p50_ms", "p95_ms", "error_rate",
                "llm_calls_per_request", "parse_cache_hit_rate", "parse_fallback_rate", "explain_fallback_rate",
                "cost_units_per_completed")
        print(f"{label}: {json.dumps({k: row[k] for k in keys})}")
    compose("up", "-d", "--no-recreate", "--scale", "ai-parser=1", "--scale", "ai-explainer=1", "ai-parser",
            "ai-explainer")
    save("ai_configs", rows, {"experiment": "presentation slide 5: B / B+S / B+S+K / B+S+K+R",
                              "users": threads, "duration_s": duration, "client_timeout_s": timeout,
                              "agent_replicas_in_K_modes": replicas, "workload": "perf/jmeter/ai_requests.tsv",
                              "models": {"frontier": os.environ.get("AI_FRONTIER_MODEL", "qwen3:8b"),
                                         "small": os.environ.get("AI_SMALL_MODEL", "qwen3:4b")},
                              "cost_model": "frontier call = 10 units, small call = 1 unit"})
    ai_graphs(rows, threads)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="+", choices=["all", "search", "index", "booking", "kafka", "recovery", "ai"])
    ap.add_argument("--users", type=int, default=100)
    ap.add_argument("--duration", type=int, default=180)
    ap.add_argument("--threads", default="10,50,100,200")
    ap.add_argument("--requests", type=int, default=2000)
    args = ap.parse_args()
    which = {"search", "index", "booking", "kafka", "recovery"} if "all" in args.which else set(args.which)
    host = None
    try:
        if which & {"search", "index"}:
            bench_search.cleanup(None)
            print("loading 20,000 extra properties ...")
            host = bench_search.load_scale(20000)
        if "search" in which:
            exp_search([int(t) for t in args.threads.split(",")], args.requests)
        if "index" in which:
            exp_index(50, args.requests)
    finally:
        if host is not None:
            bench_search.cleanup(host)
            bench_search.set_cache_ttl(None)
    if "booking" in which:
        exp_booking(16, 25)
    if "kafka" in which:
        exp_kafka(300)
    if "recovery" in which:
        exp_recovery(50)
    if "ai" in args.which:  # not part of "all": it needs the LLM and takes ~15 minutes
        exp_ai(args.users, args.duration, 120, 3)


if __name__ == "__main__":
    main()
