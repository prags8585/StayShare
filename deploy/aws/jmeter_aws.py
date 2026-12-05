"""Run bounded, existing JMeter plans against an explicit remote URL; keep credentials out of argv."""
from __future__ import annotations

import argparse
import csv
import ipaddress
import json
import math
import os
import shlex
import shutil
import statistics
import subprocess
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from env import ROOT, read_env


def target(url: str) -> tuple[str, str, int]:
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        raise ValueError("Supply http(s)://PUBLIC_AWS_HOST with no embedded credentials")
    host = u.hostname
    if host.lower() == "localhost" or host.endswith(".localhost"):
        raise ValueError("Localhost is forbidden for AWS evidence")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None
    if addr is not None and not addr.is_global:
        raise ValueError("AWS evidence requires a public target")
    if u.path not in ("", "/") or u.query or u.fragment:
        raise ValueError("Use the public application origin without a path")
    return u.scheme, host, u.port or (443 if u.scheme == "https" else 80)


def summarize(jtl: Path) -> list[dict]:
    groups = defaultdict(list)
    with jtl.open() as stream:
        for row in csv.DictReader(stream):
            groups[row["label"]].append(row)
    result = []
    for label, rows in groups.items():
        lat = sorted(float(r["elapsed"]) for r in rows)
        duration = max(float(r["timeStamp"]) + float(r["elapsed"]) for r in rows)
        duration -= min(float(r["timeStamp"]) for r in rows)
        result.append({"label": label, "requests": len(rows), "avg_ms": round(statistics.mean(lat), 2),
                       "p95_ms": lat[max(0, math.ceil(len(lat) * 0.95) - 1)],
                       "throughput_rps": round(len(rows) / max(duration / 1000, 0.001), 3),
                       "error_rate": sum(r["success"].lower() != "true" for r in rows) / len(rows)})
    return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", required=True)
    p.add_argument("--scenario", choices=("search-mysql", "search-mongo", "booking", "ai"), required=True)
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--loops", type=int, default=5)
    p.add_argument("--duration", type=int, default=30)
    p.add_argument("--property", default="")
    p.add_argument("--password-file", type=Path, help="Private file containing only the demo password")
    a = p.parse_args()
    protocol, host, port = target(a.url)
    if not (1 <= a.threads <= 10 and 1 <= a.loops <= 20 and 1 <= a.duration <= 60):
        p.error("Demo limits: 1-10 threads, 1-20 loops, 1-60 seconds")
    if a.scenario == "ai" and a.threads > 2:
        p.error("AI demo is limited to two concurrent requests")
    if a.scenario == "booking" and not a.property:
        p.error("Provide a fresh disposable property via --property; do not load-test a real listing")
    binary = shutil.which("jmeter")
    if not binary:
        p.error("JMeter 5.6.3 and Java 17+ must be installed on the load-generator machine")
    password = a.password_file.read_text().strip() if a.password_file else read_env()["DEMO_PASSWORD"]
    if not password or any(c in password for c in ("\n", "\r", "\\", '"')):
        p.error("Use the generated hexadecimal demo password")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = ROOT / "deploy/aws/results" / f"{stamp}-{a.scenario}"
    out.mkdir(parents=True, mode=0o700)
    props = {"host": host, "port": port, "protocol": protocol, "password": password,
             "threads": a.threads, "loops": a.loops, "duration": a.duration, "ramp": 2,
             "strategy": a.scenario.removeprefix("search-"), "property": a.property,
             "MODE": "KR", "tag": f"aws-{stamp}", "timeout": 60,
             "jmeter.save.saveservice.output_format": "csv", "jmeter.save.saveservice.print_field_names": "true"}
    plan = "search_cache.jmx" if a.scenario.startswith("search") else (
        "booking_request.jmx" if a.scenario == "booking" else "ai_configs.jmx")
    private = out / "credentials.properties"
    fd = os.open(private, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write("\n".join(f"{k}={v}" for k, v in props.items()) + "\n")
    cmd = [binary, "-n", "-t", f"perf/jmeter/{plan}", "-q", str(private),
           "-l", str(out / "samples.jtl"), "-j", str(out / "jmeter.log"), "-e", "-o", str(out / "report")]
    public_props = {k: v for k, v in props.items() if k != "password"}
    (out / "run.json").write_text(json.dumps({"url": a.url, "properties": public_props,
        "command": shlex.join(cmd), "note": "private properties file removed after execution"}, indent=2))
    try:
        result = subprocess.run(cmd, cwd=ROOT, timeout=240, check=False)
    finally:
        private.unlink(missing_ok=True)
    if (out / "samples.jtl").exists():
        summary = summarize(out / "samples.jtl")
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        print(json.dumps(summary, indent=2))
        if any(r["error_rate"] for r in summary):
            raise SystemExit(f"Samples include failures; inspect {out}")
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
