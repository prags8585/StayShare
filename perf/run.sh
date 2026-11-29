#!/usr/bin/env bash
# Reproduce one performance experiment (main.md Phase 6): perf/run.sh search|index|booking|kafka|recovery|all
# Needs the stack up and seeded and JMeter on the PATH. Results: perf/results/*.csv|json, graphs: perf/graphs/*.svg
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
exec "$PY" perf/run_experiments.py "${@:-all}"
