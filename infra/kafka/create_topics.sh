#!/usr/bin/env bash
# Creates every StayShare topic (main.md Section 6.3). Idempotent: safe to run many times.
# Keep this list in sync with shared/stayshare_common/topics.py (a unit test checks it).
set -euo pipefail

BOOTSTRAP="${KAFKA_BOOTSTRAP:-kafka:9092}"
PARTITIONS="${TOPIC_PARTITIONS:-3}"
KT=/opt/kafka/bin/kafka-topics.sh

TOPICS=(
  user.created user.updated
  property.created property.updated property.deleted property.saved property.viewed
  availability.updated
  booking.requested booking.pending booking.rejected
  booking.approved booking.declined booking.cancelled booking.expired
  message.sent
  review.created review.responded
  ai.requests ai.parsed
  debate.round.0 debate.round.1 debate.round.2 debate.verdict debate.explanation
  ai.results ai.approvals
  ui.metrics
  dlq.events
)

for t in "${TOPICS[@]}"; do
  "$KT" --bootstrap-server "$BOOTSTRAP" --create --if-not-exists \
        --topic "$t" --partitions "$PARTITIONS" --replication-factor 1 > /dev/null
  echo "topic ready: $t"
done
echo "all ${#TOPICS[@]} topics ready"
