#!/usr/bin/env bash
# Phase 9 step 8b (ADR 0014, D185, D194, D257): one scenario through the served image, then its comparison with step 6.
#
#   COMMIT=<the step 8a commit> scripts/phase9_container_run.sh S0        (on the Mac, the record)
#
# What it does, in order (rerun it after any stop: every stage resumes or is skipped when done):
#   1. starts the served image as container crs-p9-<S> (or restarts it), with data/models/phase9/container/<S> mounted
#      as /data: the service writes its SQLite log there, and its standard output (the JSON-lines form of the log,
#      D165) is appended to /data/decisions.jsonl. The command is the image's own CMD with that redirect added; the
#      image is not changed (D132)
#   2. waits for /health; checks /version is the served bundle (model version and bundle id)
#   3. the score phase through the container (make monitor-replay with --url), resumable by request
#   4. the review phase (e0.3-f0; S1 has no outcomes and no reviews)
#   5. stops the container (so the log is closed before the host reads it in full)
#   6. the monitors under thresholds v2 on the container's log -> data/models/phase9/container/<S>/v2
#   7. the comparison with step 6 -> data/models/phase9/container/<S>/check.json (exit 1 if anything differs)
#
# Environment: CREDIT_RISK_API_KEY (required for the image), COMMIT (the step 8a commit, or "dry-run" to skip the
# commit guard in a dry run only), IMAGE (default credit-risk-service:aa8cfa983572), PORT (default 8000), WORKERS
# (default 2, the image's), PY (default python), SERVER=docker|local (local: `python -m credit_risk.serve.api` on this
# machine, for the VM dry run), CONTAINER_ROOT (default data/models/phase9/container), REFERENCE_ROOT (default
# data/models/phase9: the step 6 runs, only read).
set -euo pipefail

S=${1:?usage: COMMIT=<8a commit> $0 <scenario>}
COMMIT=${COMMIT:?set COMMIT to the step 8a commit (git rev-parse HEAD after committing step 8a)}
IMAGE=${IMAGE:-credit-risk-service:aa8cfa983572}
PORT=${PORT:-8000}
WORKERS=${WORKERS:-2}
PY=${PY:-python}
SERVER=${SERVER:-docker}
CONTAINER_ROOT=${CONTAINER_ROOT:-data/models/phase9/container}
REFERENCE_ROOT=${REFERENCE_ROOT:-data/models/phase9}
OUT="$CONTAINER_ROOT/$S"
URL="http://127.0.0.1:$PORT"
NAME="crs-p9-$S"
export PYTHONPATH=src

case "$CONTAINER_ROOT" in
  data/models/phase9|data/models/phase9/) echo "CONTAINER_ROOT must not be the step 6 folder (D257)"; exit 2;;
esac
[ -f "$REFERENCE_ROOT/$S/plan.json" ] || { echo "no step 6 run of $S in $REFERENCE_ROOT"; exit 2; }
mkdir -p "$OUT"
GUARD=(--require-commit "$COMMIT"); [ "$COMMIT" = "dry-run" ] && GUARD=()
log() { echo "[$(date -u +%H:%M:%S)] $S: $*"; }

# Scoring is complete when every planned request of all the scenario's weeks is logged or rejected. S1 has no outcomes,
# so no targets.parquet: the plan and the log decide, not that file (D269; the 8a script waited for it and S1 looped).
scored() {
  "$PY" - "$S" "$OUT" <<'PYEOF'
import json, sys
from pathlib import Path
from credit_risk.monitor import replay as rp, scenarios as scn
s, out = sys.argv[1], Path(sys.argv[2])
sc = scn.get(s)
p = out / rp.PLAN
if not p.exists():
    sys.exit(1)
plans = json.loads(p.read_text())
want = {r["request_id"] for w in plans.values() for r in w}
got = set(rp.logged_requests(out / rp.SQLITE, s)) | set(rp.rejected_requests(out / rp.REJECTED))
ok = len(plans) == sc.weeks and want <= got and (not sc.has_outcomes or (out / rp.TARGETS).exists())
sys.exit(0 if ok else 1)
PYEOF
}

# ------------------------------------------------------------------------------------------------ 1. the server
SERVER_PID=""
start_server() {
  if [ "$SERVER" = docker ]; then
    : "${CREDIT_RISK_API_KEY:?set CREDIT_RISK_API_KEY (the image refuses to start without a key)}"
    docker image inspect "$IMAGE" >/dev/null 2>&1 || {
      echo "image $IMAGE not found: run 'make image' (D141); its digest will then be compared with 9516e7a99a36, not assumed"
      exit 2; }
    if docker container inspect "$NAME" >/dev/null 2>&1; then
      log "restarting container $NAME"; docker start "$NAME" >/dev/null
    else
      log "starting container $NAME from $IMAGE"
      docker run -d --name "$NAME" -p "127.0.0.1:$PORT:8000" -e CREDIT_RISK_API_KEY -e "CREDIT_RISK_WORKERS=$WORKERS" \
        -v "$PWD/$OUT:/data" "$IMAGE" sh -c 'exec python -m credit_risk.serve.api --host 0.0.0.0 --port 8000 --workers "$CREDIT_RISK_WORKERS" --settings "$CREDIT_RISK_SETTINGS" >> /data/decisions.jsonl' >/dev/null
    fi
  else
    "$PY" - "$OUT" <<'EOF'
import sys, yaml
from pathlib import Path
out = Path(sys.argv[1])
cfg = yaml.safe_load(Path("configs/serving.yaml").read_text())
cfg["decision_log"] = str(out / "decisions.sqlite")
(out / "serving_local.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
EOF
    AUTH=(); [ -z "${CREDIT_RISK_API_KEY:-}" ] && AUTH=(--no-auth)
    log "starting a local service on $URL"
    CREDIT_RISK_JSON_LOG=1 "$PY" -m credit_risk.serve.api --host 127.0.0.1 --port "$PORT" --workers "$WORKERS" \
      --settings "$OUT/serving_local.yaml" ${AUTH[@]+"${AUTH[@]}"} >> "$OUT/decisions.jsonl" 2>> "$OUT/server.err" &
    SERVER_PID=$!
  fi
}
stop_server() {
  if [ "$SERVER" = docker ]; then docker stop "$NAME" >/dev/null 2>&1 || true
  elif [ -n "$SERVER_PID" ]; then kill "$SERVER_PID" 2>/dev/null || true; wait "$SERVER_PID" 2>/dev/null || true; SERVER_PID=""
  fi
}
trap stop_server EXIT

need_server=1
scored && { [ "$S" = S1 ] || [ -f "$OUT/reviews.json" ]; } && need_server=0
if [ "$need_server" = 1 ]; then
  start_server
  # ---------------------------------------------------------------------------------------- 2. health and version
  for _ in $(seq 1 120); do curl -fs "$URL/health" >/dev/null 2>&1 && break; sleep 1; done
  curl -fs "$URL/health" >/dev/null || { echo "the service did not become healthy"; exit 1; }
  KEYH=(); [ -n "${CREDIT_RISK_API_KEY:-}" ] && KEYH=(-H "X-API-Key: $CREDIT_RISK_API_KEY")
  VERSION=$(curl -fs ${KEYH[@]+"${KEYH[@]}"} "$URL/version")
  "$PY" - "$OUT" "$VERSION" "$SERVER" "$IMAGE" "$WORKERS" "$COMMIT" <<'EOF'
import json, platform, subprocess, sys, datetime
from pathlib import Path
from credit_risk.monitor.expected import SERVED
out, version, server, image, workers, commit = sys.argv[1:7]
v = json.loads(version)
if v["model_version"] != SERVED or v["bundle_id"] != SERVED.split("bundle-")[1]:
    raise SystemExit(f"the service is {v['model_version']} / {v['bundle_id']}, not the served {SERVED}")
run = {"server": server, "workers": int(workers), "commit": commit, "version": v,
       "host": f"{platform.system()} {platform.machine()}", "started_utc": datetime.datetime.utcnow().isoformat() + "Z"}
if server == "docker":
    q = lambda f: subprocess.run(["docker", "image", "inspect", "--format", f, image], capture_output=True, text=True).stdout.strip()
    run |= {"image": image, "image_id": q("{{.Id}}"), "image_repo_digests": json.loads(q("{{json .RepoDigests}}") or "[]"),
            "docker": subprocess.run(["docker", "version", "--format", "{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}"],
                                     capture_output=True, text=True).stdout.strip()}
p = Path(out) / "run.json"
old = json.loads(p.read_text()) if p.exists() else {}
p.write_text(json.dumps(old | run | {"first_started_utc": old.get("first_started_utc", run["started_utc"])}, indent=1) + "\n")
print(f"version ok: {v['model_version']}")
EOF
  # ------------------------------------------------------------------------------------------------ 3. score
  log "scoring through $URL (resumable)"
  "$PY" -m credit_risk.monitor.replay "$S" --url "$URL" --out "$OUT" --phase score ${GUARD[@]+"${GUARD[@]}"}
  scored || { log "scoring not complete: run this script again to resume"; exit 1; }
  # ------------------------------------------------------------------------------------------------ 4. reviews
  if [ "$S" != S1 ]; then
    log "reviews (e0.3-f0)"
    "$PY" -m credit_risk.monitor.replay "$S" --url "$URL" --out "$OUT" --phase review ${GUARD[@]+"${GUARD[@]}"}
  fi
  # ------------------------------------------------------------------------------------------------ 5. stop
  stop_server
  [ "$SERVER" = docker ] && docker rm "$NAME" >/dev/null
fi

# ---------------------------------------------------------------------------------------------- 6. monitors (v2)
# `make monitor` writes under data/models/phase9/<name>: the name is OUT relative to that folder, so a CONTAINER_ROOT
# outside it (Phase 10, D311) lands in OUT and not in data/models/phase9/data/models/...
REL=$("$PY" -c 'import os, sys; print(os.path.relpath(sys.argv[1], "data/models/phase9"))' "$OUT")
OUTC=(--outcomes scenario); [ "$S" = S1 ] && OUTC=()
log "monitors under thresholds v2"
"$PY" -m credit_risk.monitor.run --log "$OUT/decisions.sqlite" --name "$REL/v2" ${OUTC[@]+"${OUTC[@]}"} --config v2 2>&1 | grep -E '^alerts:|\.parquet \(' 
# ---------------------------------------------------------------------------------------------- 7. comparison
log "comparison with step 6"
"$PY" -m credit_risk.monitor.container check "$S" --container-root "$CONTAINER_ROOT" --reference-root "$REFERENCE_ROOT"
"$PY" - "$OUT" <<'EOF'
import json, sys, datetime
from pathlib import Path
p = Path(sys.argv[1]) / "run.json"
r = json.loads(p.read_text()) if p.exists() else {}
p.write_text(json.dumps(r | {"finished_utc": datetime.datetime.utcnow().isoformat() + "Z"}, indent=1) + "\n")
EOF
log "done"
