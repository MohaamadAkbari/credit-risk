#!/usr/bin/env bash
# Phase 9 step 8b (ADR 0014, D257): D187 row 8's owner checks, on the Mac, written to
# data/models/phase9/container/owner_checks.json for `make monitor-container-check`.
#
#   scripts/phase9_owner_checks.sh            (in the reference environment, .venv-lock, from the repository root)
#
#   - make test                      -> make_test_passed, make_test_summary
#   - check-reports serving_parity   -> serving_parity_reproduces (the release gate, D135; it needs the bundle)
#   - the image's id and digests     -> image_id, image_repo_digests (compared with 9516e7a99a36 by the report)
#   - docs/img/officer_phase9.png    -> officer_screenshot (present or not)
set -uo pipefail
IMAGE=${IMAGE:-credit-risk-service:aa8cfa983572}
OUTF=data/models/phase9/container/owner_checks.json
LOGS=data/models/phase9/container/owner_logs
mkdir -p "$LOGS"

echo "make test ..."
make test > "$LOGS/make_test.log" 2>&1; TEST_RC=$?
echo "make check-reports ARGS=serving_parity ..."
make check-reports ARGS="serving_parity" > "$LOGS/serving_parity.log" 2>&1; PAR_RC=$?

python - "$OUTF" "$IMAGE" "$TEST_RC" "$PAR_RC" "$LOGS" <<'EOF'
import json, subprocess, sys, datetime
from pathlib import Path
outf, image, test_rc, par_rc, logs = sys.argv[1:6]
q = lambda f: subprocess.run(["docker", "image", "inspect", "--format", f, image], capture_output=True, text=True).stdout.strip()
test_log = Path(logs, "make_test.log").read_text().splitlines()
summary = next((x for x in reversed(test_log) if " passed" in x or " failed" in x), "no summary line")
par = Path(logs, "serving_parity.log").read_text()
shot = Path("docs/img/officer_phase9.png")
res = {"written_utc": datetime.datetime.utcnow().isoformat() + "Z", "image": image, "image_id": q("{{.Id}}"),
       "image_repo_digests": json.loads(q("{{json .RepoDigests}}") or "[]"),
       "make_test_passed": int(test_rc) == 0, "make_test_summary": summary,
       "serving_parity_reproduces": int(par_rc) == 0 and "serving_parity: reproduces" in par,
       "officer_screenshot": str(shot) if shot.exists() else None}
Path(outf).write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps(res, indent=1))
EOF
