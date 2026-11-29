#!/usr/bin/env bash
# Mandatory feature #2 live demo: Kafka consumer failure and recovery (PDF 13.14).
#   ./scripts/demo_consumer_crash.sh          (stack up and seeded: `make up && make seed`)
#
# Case A  worker stopped -> request -> the event waits in Kafka (lag 1) -> start the worker -> one reservation.
# Case B  worker CRASHES after the DB commit and before the offset commit (CRASH_AFTER_COMMIT=1)
#         -> reservation exists, nobody notified, lag stays 1 -> restart -> redelivery is recognised through
#         processed_events: still ONE reservation, and the lost booking.pending is re-published.
# Open Kafka UI at http://localhost:8090 (topic booking.requested, consumer group booking-worker) while it runs.
set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash on Windows would rewrite /opt/kafka/... paths
cd "$(dirname "$0")/.."

GW="${GATEWAY:-http://localhost:8080}"
CRASH=demo-crash-worker
dc() { docker compose "$@"; }
sql() { dc exec -T mysql mysql -ustayshare -pstayshare stayshare -t -e "$1" 2>/dev/null; }
step() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
token() { curl -s -X POST "$GW/auth/login" -H 'content-type: application/json' \
  -d "{\"email\":\"$1\",\"password\":\"password123\",\"role\":\"$2\"}" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p'; }
field() { sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p"; }
lag() { dc exec -T kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group booking-worker 2>/dev/null | grep -E 'GROUP|booking-worker' || true; }
wait_for() { # wait_for <seconds> <description> <command...>
  local t=$1 d=$2; shift 2; local end=$((SECONDS + t))
  until "$@" >/dev/null 2>&1; do [ $SECONDS -ge $end ] && { echo "timed out waiting for $d"; return 1; }; sleep 1; done
}
rows() { sql "SELECT reservation_id, status, version FROM reservations WHERE reservation_id='$1'" | tail -n +1; }
count() { sql "SELECT COUNT(*) FROM reservations WHERE reservation_id='$1'" | grep -Eo '[0-9]+' | tail -1; }
has_row() { [ "$(count "$1")" = "1" ]; }
no_lag() { ! lag | grep -E 'booking-worker +booking.requested' | awk '{print $6}' | grep -qvx 0; }
pending_events() { # how many booking.pending events exist for a reservation id
  dc exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic booking.pending \
    --from-beginning --timeout-ms 6000 2>/dev/null | grep -c "$1" || true; }

cleanup() {
  dc stop "$CRASH" >/dev/null 2>&1 || true; docker rm -f "$CRASH" >/dev/null 2>&1 || true
  dc up -d --no-deps booking-worker >/dev/null 2>&1 || true
  if [ -n "${PID:-}" ]; then
    sql "DELETE FROM reservation_status_history WHERE reservation_id IN (SELECT reservation_id FROM reservations WHERE property_id='$PID');
         DELETE FROM reservations WHERE property_id='$PID'; DELETE FROM property_amenities WHERE property_id='$PID';
         DELETE FROM properties WHERE property_id='$PID'; DELETE FROM processed_events WHERE idempotency_key LIKE 'demo-%';
         DELETE FROM http_idempotency WHERE idempotency_key LIKE 'demo-%'; DELETE FROM guests WHERE email LIKE 'demo-guest-%';" >/dev/null || true
    dc exec -T mongo mongosh --quiet stayshare --eval "db.property_search.deleteOne({property_id: '$PID'})" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

step "Setup: a host with a property, and a fresh guest"
HOST=$(token host1@stayshare.dev host)
EMAIL="demo-guest-$RANDOM@test.dev"
curl -s -X POST "$GW/guests/create" -H 'content-type: application/json' \
  -d "{\"first_name\":\"Demo\",\"last_name\":\"Guest\",\"email\":\"$EMAIL\",\"password\":\"password123\"}" >/dev/null
GUEST=$(token "$EMAIL" guest)
PID=$(curl -s -X POST "$GW/properties/create" -H "authorization: Bearer $HOST" -H 'content-type: application/json' \
  -d '{"title":"DEMO crash test home","property_type":"HOUSE","city":"San Jose","capacity":4,"nightly_price":100}' | field property_id)
echo "property $PID"
days_ahead() { # YYYY-MM-DD n days from today; GNU date (Linux, Git Bash) or BSD date (macOS)
  date -d "+$1 days" +%F 2>/dev/null || date -v "+$1d" +%F; }
book() { # book <idempotency-key> <days-ahead>
  curl -s -X POST "$GW/bookings/request" -H "authorization: Bearer $GUEST" -H 'content-type: application/json' \
    -H "Idempotency-Key: $1" -d "{\"property_id\":\"$PID\",\"check_in\":\"$(days_ahead "$2")\",\"check_out\":\"$(days_ahead $(( $2 + 2 )))\",\"guest_count\":2}"; }
wait_for 60 "an idle consumer group" no_lag

# ----------------------------------------------------------------------------------------------- Case A
step "CASE A: stop the worker, send a booking request"
dc stop booking-worker >/dev/null
RESP=$(book "demo-A-$RANDOM" 500); echo "$RESP"
RID=$(echo "$RESP" | field reservation_id); TRACE=$(echo "$RESP" | field trace_id)
sleep 4
echo "-- consumer group (LAG should be 1, nobody is consuming):"; lag
echo "-- reservation rows for $RID (expected 0):"; echo "count = $(count "$RID")"
echo "-- /bookings/get answers PROCESSING from Redis:"
curl -s -X POST "$GW/bookings/get" -H "authorization: Bearer $GUEST" -H 'content-type: application/json' -d "{\"reservation_id\":\"$RID\"}"; echo

step "CASE A: start the worker again"
dc up -d --no-deps booking-worker >/dev/null
wait_for 120 "the reservation" has_row "$RID"
wait_for 60 "lag 0" no_lag
echo "-- consumer group (LAG 0):"; lag
echo "-- reservation (exactly one):"; rows "$RID"
echo "-- trace $TRACE end to end: request -> queue -> worker -> database"

# ----------------------------------------------------------------------------------------------- Case B
step "CASE B: run a worker that dies AFTER the DB commit and BEFORE the offset commit (CRASH_AFTER_COMMIT=1)"
dc stop booking-worker >/dev/null
docker rm -f "$CRASH" >/dev/null 2>&1 || true
dc run -d --no-deps --name "$CRASH" -e CRASH_AFTER_COMMIT=1 booking-worker >/dev/null
sleep 12
RESP=$(book "demo-B-$RANDOM" 520); echo "$RESP"
RID=$(echo "$RESP" | field reservation_id)
wait_for 60 "the crashing worker to commit" has_row "$RID"
sleep 3
echo "-- crash worker state:"; docker inspect -f '{{.State.Status}} exit code {{.State.ExitCode}}' "$CRASH"
echo "-- reservation row (committed before the crash):"; rows "$RID"
echo "-- processed_events (written in the SAME transaction):"
sql "SELECT consumer_group, idempotency_key, result FROM processed_events WHERE idempotency_key LIKE 'demo-B-%'"
echo "-- booking.pending events for this reservation (expected 0: nobody was notified): $(pending_events "$RID")"
echo "-- consumer group (LAG stays 1: the offset was never committed):"; lag

step "CASE B: restart the worker (without the crash flag): Kafka redelivers the message"
docker rm -f "$CRASH" >/dev/null
dc up -d --no-deps booking-worker >/dev/null
wait_for 120 "lag 0" no_lag
echo "-- consumer group (LAG 0):"; lag
echo "-- reservations with this id (expected exactly 1, no duplicate):"; echo "count = $(count "$RID")"; rows "$RID"
echo "-- booking.pending events for it (expected 1: re-published from the stored outcome): $(pending_events "$RID")"
echo "-- worker log:"; dc logs --tail 6 booking-worker 2>/dev/null | grep -E "reservation|redelivery" || true
step "DONE: no lost reservation, no duplicate reservation, no lost notification"
