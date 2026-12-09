#!/usr/bin/env bash
# The only way in (D166): a Systems Manager port-forwarding tunnel from this Mac's port $LOCAL_PORT (default 8080) to
# the service on the instance (127.0.0.1:8000 there). Keep it open while measuring; Ctrl-C closes it.
set -euo pipefail
cd "$(dirname "$0")/../.."
source deploy/aws/config.sh
ID=$(aws ec2 describe-instances --filters "Name=tag:Project,Values=$TAG_VAL" "Name=instance-state-name,Values=running" \
  --query 'Reservations[].Instances[].InstanceId' --output text)
[ -n "$ID" ] && [ "$ID" != "None" ] || { echo "no running demo instance" >&2; exit 1; }
echo "tunnel: http://127.0.0.1:$LOCAL_PORT -> $ID:8000 (Ctrl-C to close)"
# 8 Dec: the first session's tunnel closed after a few minutes and the checks then found nothing on port 8080.
# Reopen it whenever it ends, so a dropped session costs seconds, not the run; Ctrl-C stops for good.
trap 'echo; echo "tunnel closed"; exit 0' INT TERM
n=0
while true; do
  aws ssm start-session --target "$ID" --document-name AWS-StartPortForwardingSession \
    --parameters "{\"portNumber\":[\"8000\"],\"localPortNumber\":[\"$LOCAL_PORT\"]}"
  rc=$?; n=$((n + 1))
  echo "$(date +%H:%M:%S) the tunnel ended (exit $rc, reopen $n); reopening in 2 s"
  sleep 2
done
