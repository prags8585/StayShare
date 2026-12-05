#!/usr/bin/env bash
# Brief maintenance window. The stack resumes on success or failure. Archives include secrets: mode 600.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
target="${1:?Usage: bash deploy/aws/backup.sh /absolute/backup-directory}"
mkdir -p "$target"
target=$(cd "$target" && pwd)
dc() { bash deploy/aws/dc.sh "$@"; }
volumes=$(docker volume ls --filter label=com.docker.compose.project=stayshare-aws --format '{{.Name}}')
[[ -n "$volumes" ]] || { echo 'No production volumes found'; exit 1; }
# Pull before stopping the stack.
docker pull alpine:3.21 >/dev/null
trap 'dc up -d --wait --wait-timeout 360' EXIT
dc stop
for volume in $volumes; do
  docker run --rm -v "$volume:/data:ro" -v "$target:/backup" alpine:3.21 \
    tar czf "/backup/$volume.tgz" -C /data .
done
cp deploy/aws/runtime/.env "$target/production.env"
chmod 600 "$target"/*
git rev-parse HEAD > "$target/source-commit.txt"
echo "Cold backup saved to $target. Copy off the instance before termination."
