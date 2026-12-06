#!/usr/bin/env bash
# Always selects the isolated AWS stack; never prints expanded settings/secrets.
set -euo pipefail
cd "$(dirname "$0")/../.."
test -f deploy/aws/runtime/.env || { echo 'Run python3 deploy/aws/env.py first.' >&2; exit 1; }
exec docker compose --env-file deploy/aws/runtime/.env -f deploy/aws/compose.yaml "$@"
