#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
dc() { bash deploy/aws/dc.sh "$@"; }
case "${1:-help}" in
  init) python3 deploy/aws/env.py ;;
  start) dc up -d --build --wait --wait-timeout 360 ;;
  stop) dc stop ;;
  down) dc down ;; # preserves named volumes
  restart) dc up -d --wait --wait-timeout 360 ;;
  status) dc ps -a ;;
  logs) dc logs --tail 100 -f "${2:-gateway}" ;;
  seed)
    dc run --rm --no-deps seed ;;
  topics) dc exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list ;;
  lag) dc exec -T kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --all-groups --describe ;;
  *) echo 'Usage: bash deploy/aws/manage.sh init|start|stop|down|restart|status|logs [service]|seed|topics|lag' ;;
esac
