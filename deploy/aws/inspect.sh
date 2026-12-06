#!/usr/bin/env bash
# Infrastructure health + seed counts + consumer groups; emits no credentials.
set -euo pipefail
cd "$(dirname "$0")/../.."
dc() { bash deploy/aws/dc.sh "$@"; }
dc ps -a
ids=$(dc ps -q)
[[ -n "$ids" ]] || { echo 'No running production containers'; exit 1; }
docker inspect $ids --format '{{.Name}} state={{.State.Status}} restarts={{.RestartCount}} {{if .State.Health}}health={{.State.Health.Status}}{{end}}'
for svc in user-service property-service booking-service messaging-service review-service notification-service analytics-service ai-service; do
  dc exec -T "$svc" python -c \
    'import os,urllib.request; print(os.environ["SERVICE_NAME"], urllib.request.urlopen("http://127.0.0.1:"+os.environ["PORT"]+"/health", timeout=5).read().decode())'
done
dc exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -ustayshare stayshare -e "SELECT COUNT(*) AS properties FROM properties; SELECT COUNT(*) AS hosts FROM hosts; SELECT COUNT(*) AS guests FROM guests; SELECT COUNT(*) AS reservations FROM reservations;"'
dc exec -T mongo mongosh --quiet --eval \
  'const d=db.getSiblingDB("stayshare"); d.auth("stayshare",process.env.MONGO_APP_PASSWORD); printjson({reviews:d.reviews.countDocuments({}),events:d.event_log.countDocuments({}),tasks:d.ai_tasks.countDocuments({})});'
dc exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --describe
dc exec -T kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --all-groups --describe
docker stats --no-stream $ids
