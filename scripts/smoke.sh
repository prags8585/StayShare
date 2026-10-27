#!/usr/bin/env bash
# Phase 1 smoke test (main.md 5.2): every /health is 200, login works through the gateway,
# a valid event reaches Mongo event_log, a malformed event lands in dlq.events + dlq_messages.
# Needs: make up && make seed
set -euo pipefail
cd "$(dirname "$0")/.."

ok()   { printf '  \033[32mok\033[0m   %s\n' "$*"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; exit 1; }
mongo() { docker compose exec -T mongo mongosh --quiet stayshare --eval "$1"; }
publish() { docker compose run --rm --no-deps -v "$PWD/scripts:/repo/scripts" analytics-service \
              python /repo/scripts/publish_event.py "$@" 2>/dev/null | tail -1; }

echo "health checks"
curl -fsS localhost:8080/health >/dev/null && ok "gateway :8080" || fail "gateway"
for p in 8001 8002 8003 8004 8005 8006 8007 8008; do
  curl -fsS "localhost:$p/health" >/dev/null && ok "service :$p" || fail "service :$p"
done

echo "login through the gateway"
code=$(curl -s -o /tmp/stayshare_login.json -w '%{http_code}' -X POST localhost:8080/auth/login \
       -H 'Content-Type: application/json' \
       -d '{"email":"guest1@stayshare.dev","password":"password123","role":"guest"}')
[ "$code" = 200 ] && grep -q access_token /tmp/stayshare_login.json && ok "guest1 login" || fail "login ($code)"

echo "valid event -> analytics-worker -> Mongo event_log"
out=$(publish --topic property.viewed)
event_id=$(echo "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin)["event_id"])')
for i in $(seq 1 30); do
  n=$(mongo "db.event_log.countDocuments({event_id: '$event_id'})" | tr -d '\r')
  [ "$n" = 1 ] && break; sleep 1
done
[ "$n" = 1 ] && ok "event $event_id stored" || fail "event $event_id not in event_log"

echo "malformed event -> dlq.events + Mongo dlq_messages"
before=$(mongo "db.dlq_messages.countDocuments({reason: 'INVALID_ENVELOPE'})" | tr -d '\r')
publish --topic property.viewed --bad >/dev/null
for i in $(seq 1 30); do
  after=$(mongo "db.dlq_messages.countDocuments({reason: 'INVALID_ENVELOPE'})" | tr -d '\r')
  [ "$after" -gt "$before" ] && break; sleep 1
done
[ "$after" -gt "$before" ] && ok "malformed event rejected to DLQ ($before -> $after)" || fail "no DLQ entry"

echo "smoke test passed"
