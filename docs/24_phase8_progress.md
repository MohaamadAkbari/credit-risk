# P01 Credit Default Risk — Phase 8 progress

*6 December 2026. Engineer's running note for Phase 8 on `feature/phase8-deploy`. Plan: ADR 0013 (D132–D146) with the
manager's amendments D147–D153 (`docs/25_manager_review_phase8.md`) and D157–D159
(`docs/26_manager_review_phase8_api.md`). Committed: step 1 (`613ea2e`), steps 1b and 2 (`8f94668`), step 3
(`18dca2b`), step 3b (`5b3ed79`), step 4 (`3df6912`: `credit-risk-system` version 1, `--check` passed), step 5's
code (`c2bdcb5`; the Mac builds are still to run). Steps 6 and 7 below, newest first. Numbers: `reports/serving_parity.md`,
`reports/serving_latency.md`, `reports/api_check_local.md`, `reports/batch_application_test.md`. Everything uses
training and validation applicants, or Kaggle's unlabelled `application_test`; the test fold was not read (D92, D132).*

**Installing into `.venv-lock`:** it was made with uv and has no `pip` of its own, so a plain `pip install` goes to
another Python. Always `uv pip install --python .venv-lock/bin/python …` (manager, 6 Dec). The commands below do.

## Step 8 (8 December): the write-up

`docs/deployment.md` (how the service is built, run, deployed and taken down; the security choices; operations and
limits), `docs/31_phase8_report.md` (the phase, its findings, the D145 scorecard, what changed and what did not go
well), the model card's serving section and three new limitations, and the README status. The manager's closing
review is `docs/32_phase8_closing_review.md` (D171); its owner actions A–D are what remains.

## Step 7 (8 December): the loan-officer page

**Done here; the owner's check on the Mac is the "done when".** Scope as `docs/30` set it: one Streamlit page
outside the service image, talking to a running service through the public API only, the key from the environment.

| What | Where |
|---|---|
| The page (draws only) | `app/officer.py`: service status and model version; an applicant from the validation sample (examples per decision from the last local API check) or a JSON file; optional monitoring fields, marked as never used (D137); Score → decision, PD, how the policy reached it, reasons under the right heading (D151), D159 and out-of-contract warnings, decision id; for a review, a form (outcome, pseudonymous reviewer id) → `/review/{id}` → the notice reasons |
| Its logic | `app/officer_core.py`: `Service` (status, score, review; every failure a plain message: no service, wrong key, 404, 409, 422), `view`, `parse_upload`, `examples`, `applicant_from_records` (only ids in the validation sample: data/interim also holds the test fold, D92) |
| Environment | `requirements-officer.txt`: Streamlit 1.65.0 and its needs, resolved within the lock, so shared packages keep the lock's versions; `make officer-env` builds `.venv-officer`; `make officer` runs the page on 127.0.0.1 only; the `officer` extra in `pyproject.toml`. Nothing added to the image or the lock |
| Tests | `tests/test_officer.py` (9): the logic against the in-process service (score, audit block logged, review, 404/409/422, wrong and missing key, unreachable service); the validation-sample guard; the page imports only Streamlit and the logic and never handles the key; the page itself driven by Streamlit's test harness (skipped where Streamlit is absent, as in CI); and docs/30 finding 2: `deploy/aws/*.sh` are `100755` in git |
| Lint | `app/` added to `make lint` and CI |

**Checked here against the real service and bundle** (Streamlit's test harness, the real data): approved 100164
(PD 3.4%, below the cut-off), declined 101184 (PD 20.9%, four notice reasons), review 102590 (PD 11.7%, four risk
factors); the review recorded as `decline` by `officer-demo`, the notice reasons shown, and the outcome in the
decision log with the monitoring fields (F, 35-44). That run found a real bug, fixed and now tested: the review
form and the stored result shared a session key, so recording an outcome raised an error after the review had been
saved.

Full suite: 281 collected, all pass here (with Streamlit installed); lint clean.

**Needed now (owner, on the Mac).** One terminal; the container from step 5:

```
source .venv-lock/bin/activate
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
docker rm -f crs
docker run -d --name crs \
  -p 8000:8000 \
  -e CREDIT_RISK_API_KEY \
  -e CREDIT_RISK_WORKERS=2 \
  -v crs-data:/data \
  credit-risk-service:aa8cfa983572
python scripts/smoke_service.py http://127.0.0.1:8000 --wait 60
make officer-env
.venv-officer/bin/python -m pytest -q tests/test_officer.py
make officer
```

The browser opens `http://localhost:8501`. Score one approved, one declined and one review applicant (the page
lists examples); for the review, record an outcome with a reviewer id such as `officer-demo`. Take one screenshot
of the review after recording it and save it as `docs/img/phase8_officer_page.png`. Then Ctrl-C and
`docker rm -f crs`.

```
git add app tests/test_officer.py requirements-officer.txt pyproject.toml Makefile .gitignore .github docs
git commit -m "Phase 8 step 7: loan-officer page (D144) outside the image; deploy scripts' executable bit tested"
git push
```

## Step 6, first AWS session (8 December, 16:36–16:45 UTC): partial, torn down cleanly

**What ran.** `up.sh` created everything (t4g.xlarge, 4 workers, image by digest
`sha256:9516e7a9…`, `reports/aws_session.md`); one IAM retry while the instance profile propagated, as designed.
Through the tunnel the smoke test passed 8 of 8. The API check answered **257 of 2,000** before the connection
dropped ("server disconnected"), after which port 8080 refused: the tunnel itself had ended. The load test and the
review demo then found nothing to connect to. `down.sh` removed everything; its check found nothing left.

**What the 257 answers show** (cached in `data/models/phase8/api_check/aws-graviton_*.jsonl`, so the next run
continues from 258):

| | AWS t4g.xlarge (Graviton2) | Mac container (arm64) |
|---|---|---|
| Answers equal to the Mac container's (decision, reasons, PD) | 257 of 257; PD difference 0.0 | — |
| Server time, median / p99 / max | 306 / 440 / 466 ms | 74 / 98 / 163 ms |
| Client time, median / max (incl. the tunnel) | 400 / 613 ms | 81 / 197 ms |

The answers are identical on AWS. The time is not: a request takes about four times as long on a Graviton2 core
as on the Mac's, so the one-client budget (p99 ≤ 250 ms) would fail on the server alone. Per D167 this is recorded,
not fixed in the session; it goes to the manager with the full numbers.

**Fixes for the second session (uncommitted):**
- `deploy/aws/tunnel.sh` reopens the tunnel whenever it ends (2 s), until Ctrl-C.
- `make serve-check` against a URL retries a dropped connection 5 times, 3 s apart; after that it stops with
  "run the same command again" instead of a traceback (the answers so far are kept). Test:
  `test_api_check_retries_a_dropped_connection_then_stops_clearly`. A retried call can at worst log one decision
  twice on the server.
- Why the tunnel ended is not known: terminal 2's output was not kept. The runbook now asks for it.
- `scripts/review_demo.py` tries the newest reviewed decisions first and skips any the running service does not
  know (404): after a resumed check, the oldest answers belong to the torn-down first server. Checked against a
  fake service.

## Step 6 preparation (7 December): the AWS demonstration, ready for you to run

**Done, not deployed.** D165 and D166 are built; nothing has touched AWS. The whole session — Docker builds, the
go / no-go gate, AWS, teardown — is one runbook: **`docs/28_aws_runbook.md`**.

| What | Result |
|---|---|
| D165 JSON-line log | `CREDIT_RISK_JSON_LOG=1` (set in the Dockerfile) writes one JSON line per decision and per review to stdout with a single `write` each; decision lines carry features (float32 shortest text) and group contributions, no raw records (D147). Real lines: median 2,174 bytes, max 2,358, under the 4,096-byte pipe limit, so lines from 2 workers never interleave. Test: `test_json_lines_for_cloudwatch` |
| `deploy/aws/up.sh` | Budget alarm (US$5, email at 50% actual and 100% forecast) → key in Parameter Store → private ECR + push → log group 7 days → instance role with the least it needs → security group with no inbound rule, checked → one `t4g.small` (AL2023 arm64, IMDSv2 only), the image **by digest** on `127.0.0.1:8000`, `awslogs` driver. Refuses a non-arm64 image and a second run; writes `reports/aws_session.md` |
| `deploy/aws/tunnel.sh` | Systems Manager port forwarding, Mac `8080` → instance `8000`; the only way in |
| `deploy/aws/down.sh` | Deletes all of it in any state; `--dry-run` lists only; ends with a leftover check (exit 1 if anything is left) |
| `scripts/review_demo.py` | One review cycle against a running service (standard library only) |
| Tests | `tests/test_deploy.py` (6): scripts parse; no inbound rule; key never in the start-up script; image by digest; IMDSv2; every create in `up.sh` undone in `down.sh`. Full suite 267 passed, lint clean |

**Not testable here:** the scripts against a real account. The first real run is Part D of the runbook, after the
dry run; `up.sh` stops at the first error and `down.sh` cleans up whatever was made.

**For the manager:** the go / no-go table (`docs/27`, conditions 1–9) is in Part C of the runbook with the evidence
for each line. Two choices made without a D-number: the instance runs **2 workers** (one per vCPU, D149), and the
load report is read on **server** p99, because the client time includes the tunnel.

**Needed now:** `docs/28_aws_runbook.md`, Parts A to E, in order.

**Fix, 7 Dec (owner's first container run):** the container exited with `PermissionError` on `api.py`. Files edited
from the engineer's workspace were mode 600 on the Mac, and `COPY` keeps modes, so the non-root user could not read
them. The Dockerfile now runs `chmod -R a+rX,go-w /app` before `USER` (any checkout works), with a test; the owner
also resets the modes on the Mac. `scripts/smoke_service.py` now says what to check instead of a traceback.

**Fix, 7 Dec (CI, newest-versions job):** `test_features_from_records_equal_the_full_build` failed on Python 3.13
with pandas 3.1.2: `BUR_PROLONG_SUM`, `CC_UTIL_MEAN` and `CC_UTIL_LATEST_MEAN` for one applicant differ from the
full build by one float32 ulp. Reproduced here: pandas 3.1 sums and averages float32 groups along different paths
depending on row layout (same values, shuffled rows → different float32; one path returns float64 means); pandas
2.3.3 does not. D168: `pandas>=2.2,<3` in `pyproject.toml`, and `test_pandas_float32_groupby_does_not_depend_on_row_layout`
fails on any pandas that does this (checked: fails on 3.1.2, passes on 2.3.3 under Python 3.10 and 3.13). The lock,
image and parity reports are unchanged.

**Added, 8 Dec (D169):** `deploy/aws/operator-policy.json`, the least-privilege policy for the IAM user that runs
the scripts (runbook Part A, steps 2–3). `tests/test_deploy.py` maps every `aws …` call in the scripts and runbook
to an IAM action and checks the policy allows it (41 calls), plus the guards (region, instance types, no
wildcard actions, under IAM's 6,144-character limit). `down.sh --dry-run` used to swallow errors, so it could pass
on missing rights; it now names any refused read and exits 1 (checked with a fake `aws`).

## Step 5 (7 December): the container, written and rehearsed; the builds are yours

Docker runs on your Mac, not on the VM, so step 5 is split. I wrote everything and rehearsed it on the VM without
Docker: the image's exact Python environment, its file layout and its start command. You build and measure on the
Mac with the commands below. **Step 5's "done when" (both architectures pass the 2,000-applicant check; latency
budgets met under load; image under 1 GB) is judged on your runs.**

### What the image is

| Piece | What |
| --- | --- |
| `Dockerfile` | `python:3.10.12-slim` (the reference Python, D104; arm64 and amd64 variants exist), serving requirements only, the code, the registered bundle, a non-root user, `/data` volume for the decision log, a health check; workers from `CREDIT_RISK_WORKERS` (D149); the API key only from the environment at run time |
| `requirements-serve.txt` | The complete serving closure, 24 pins, each equal to the lock; installed with `--no-deps`, so CatBoost's plotting libraries (graphviz, matplotlib, plotly) stay out. No scikit-learn, pyarrow or training libraries |
| `docker/serving.yaml` | `configs/serving.yaml` with the container's paths (a test keeps the two equal otherwise) |
| `.dockerignore` | Everything excluded but what the Dockerfile copies: no data, no environments, no reports |
| `make image-bundle` | `make register ARGS="--download build/bundle"`: the registry's `production` version, verified, plus `registry.json` (model, version, run), so `/version` names the registry entry the image holds (D141) |
| `make image`, `make image-amd64` | Build for the Mac's architecture, and for linux/amd64 with buildx; tagged with the bundle id |
| `make serve-load` | `credit_risk.serve.load`: N concurrent clients, at least 1,000 counted calls per level after 20 warm-up, client and server p99, errors, throughput → `reports/load_<label>.md` (D149) |
| `scripts/smoke_service.py` | Standard library only: health, key refused and accepted, documentation off, a minimal applicant scored, a wrong type refused |
| `scripts/synthetic_bundle.py` and a CI job `image` | GitHub builds the image around a synthetic bundle (the real policy, reasons and schema; a tiny model on random data) and smoke-tests it. The real model never goes to GitHub (D152) |

### Rehearsed on the VM (Linux aarch64, 4 CPUs), without Docker

| Rehearsal | Result |
| --- | --- |
| The image's Python environment (a fresh venv from `requirements-serve.txt`, `--no-deps`) | 582 MB installed (CatBoost 269, SciPy 109, pandas 67, NumPy 60); imports none of scikit-learn, pyarrow, matplotlib, plotly, graphviz, MLflow |
| 2,000-applicant API check through real HTTP against that environment (Uvicorn, 4 workers) | **All pass**: PD within 1.7e-18 of the Mac's, decisions, reasons and the audit check identical; server median 82 ms, p99 105 ms |
| The image's file layout and start command, from a staging folder | Smoke test passes with the real bundle (and `/version` shows registry version 1) and with the synthetic bundle |
| Load, 4 workers, client on the same VM (400 calls per level: a rehearsal, not a D149 result) | 1 client p99 154 ms; 4 clients p99 150 ms at 27 calls/s; 10 clients p99 347 ms at 34 calls/s |

### What step 5 found

1. **A hidden dependency outside the bundle, now pinned.** The serving code read `configs/feature_availability.csv`
   (the leakage table) to know which application columns the features use: once at import and **twice per request**
   (about 3.6 ms each time). It is now read once, and `bundle.load` refuses to start if those columns differ from the
   bundle's `schema.json`. So a changed leakage table cannot change the served features silently. The image carries
   the file. A test covers it; the parity report still reproduces.
2. **The worker model works.** With CatBoost on one thread, four workers on four CPUs take four clients at the same
   p99 as one, and ten clients queue to a p99 of about a third of a second, well inside the 1 s budget.
3. **The base image is old.** `python:3.10.12-slim` matches the reference Python exactly, but Docker Hub last updated
   it in August 2023, so its Debian packages miss three years of security fixes. Before AWS (step 6) I suggest the
   manager decide between keeping it (exact match) and `python:3.10-slim` (patched; the 2,000-applicant check would
   show whether anything changes). I have not changed it. *Manager, 7 Dec: decided, `python:3.10-slim` (D163,
   `docs/27_manager_review_phase8_step5.md`).*

### Expected results for your runs (written before them)

| Check | Expected |
| --- | --- |
| arm64 container, 2,000-applicant check | All pass; PD within 1e-15 (as on the VM: 1.7e-18) |
| amd64 container, emulated on the Mac | All pass; PD within 1e-12 (D145 (2)); slow under emulation |
| Load, 1 client | p99 130–180 ms (budget 250) |
| Load, 10 clients (the design load) | p99 under 500 ms with 4 workers (budget 1,000); throughput rising with workers up to the CPUs Docker gives |
| Image size | About 0.75 GB (D145 (5): under 1 GB) |

Lint clean; **260 tests pass** (254 before).

### Needed now

Paste the blocks as they are; there are no comments inside them. What to look for is written under each block.

**1. Commit step 5:**

```bash
source .venv-lock/bin/activate
python -m pytest -q
python -m ruff check src scripts tests
make check-reports ARGS="baselines experiments evaluation decision_policy serving_parity"
git add -A
git commit -m "Phase 8 step 5: image, serving requirements, load test, CI image job"
git push
```

Expect 260 passed, "All checks passed!", and "reproduces" five times. After the push, the CI job `image` should go
green on GitHub (Actions tab).

**2. Build and check the image on the Mac (arm64):**

```bash
docker info --format '{{.NCPU}} CPUs, {{.MemTotal}} bytes of memory'
make image
docker image ls credit-risk-service
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
docker image inspect --format '{{index .RepoDigests 0}}' python:3.10-slim
docker run --rm credit-risk-service:aa8cfa983572 python --version
docker run -d --name crs -p 8000:8000 -e CREDIT_RISK_API_KEY -e CREDIT_RISK_WORKERS=4 -v crs-data:/data credit-risk-service:aa8cfa983572
python scripts/smoke_service.py http://127.0.0.1:8000 --wait 60
make serve-check ARGS="--url http://127.0.0.1:8000 --label docker-arm64"
```

(Manager, 7 Dec: the base image is now `python:3.10-slim`, D163. The two new lines print the base image's digest and
the Python version inside the image; send both to the engineer, who pins the digest in the Dockerfile.)

What to look for:
- `make image` prints `version 1 (bundle aa8cfa983572)` before it builds.
- The image size is in `docker image ls`; note the CPU count from `docker info`.
- `-e CREDIT_RISK_API_KEY` without a value passes your shell's key into the container, so it never appears in a
  command.
- The smoke test lists 8 passes. `serve-check` takes about 4 minutes and writes `reports/api_check_docker-arm64.md`.

**3. Latency under load with 1, 2 and 4 workers (about 10 minutes):**

```bash
for W in 1 2 4; do docker rm -f crs; docker run -d --name crs -p 8000:8000 -e CREDIT_RISK_API_KEY -e CREDIT_RISK_WORKERS=$W -v crs-data:/data credit-risk-service:aa8cfa983572; python scripts/smoke_service.py http://127.0.0.1:8000 --wait 60 && make serve-load ARGS="--url http://127.0.0.1:8000 --label docker-arm64-w$W --server 'Docker Desktop on the Mac, arm64, $W workers'"; done
```

This writes `reports/load_docker-arm64-w1.md`, `-w2.md` and `-w4.md`. The load client runs on the same Mac, so it
competes with the container for CPU; the reports say so.

**4. The amd64 image (emulated; slow):**

```bash
make image-amd64
docker run -d --name crs-amd64 --platform linux/amd64 -p 8001:8000 -e CREDIT_RISK_API_KEY -e CREDIT_RISK_WORKERS=2 credit-risk-service:aa8cfa983572-amd64
python scripts/smoke_service.py http://127.0.0.1:8001 --wait 180
make serve-check ARGS="--url http://127.0.0.1:8001 --label docker-amd64"
```

Under emulation this may take 15–30 minutes. If it stops, run the last line again: it resumes where it stopped. Only
the check counts here, not the times. If the amd64 container exits at start-up (the emulator may lack an instruction
CatBoost needs), send me `docker logs crs-amd64`: the amd64 check would then move to CI or to AWS.

**5. Commit the results:**

```bash
docker rm -f crs crs-amd64
git add reports/api_check_docker-*.* reports/load_docker-*.*
git commit -m "Phase 8 step 5: container checks on the Mac (arm64, amd64) and latency under load"
git push
```

Then send me the `docker image ls` line and the CPU count, and ask the manager for the go / no-go for AWS (✓).

Still open (D146): decision-log retention, the design load. **For step 6:** the AWS CLI signed in, a region (I
suggest `ca-central-1`), a monthly cost cap, a teardown date, and whether to reuse your Project A templates.

## Step 3b and step 4's code (7 December): the code review's fixes, and `make register`

**Done when (`docs/26`): each fix tested; `serve-parity`, `serve-check` and `score-batch` rerun with nothing changed but
the new fields; `check-reports` reproduces. Met.** `make register` is rehearsed and ready for you to run on the Mac.

### The fixes

| # | Fix | Test |
| --- | --- | --- |
| F1 (D157) | IDs must be integers from 1 to 2,147,483,647 and numbers must fit float32, in the API (422 with the field named) and in batch scoring (`records.normalise` refuses them); a bureau credit listed twice is refused (API and `records.check_keys`); a repeated JSON key is refused | 5 new refused requests in the D148 table; the duplicate-key request; `normalise` and `check_keys` on the batch path |
| F2 (D158) | `/docs`, `/redoc`, `/openapi.json` off; the body read as a stream and cut at the limit, with or without `Content-Length`; a malformed length gives 400; `--no-auth` only on 127.0.0.1 (also when Uvicorn starts the workers) | 404 on the three; a chunked oversized body gets 413; 400 at the ASGI level; the no-auth guard |
| F3 (D159) | `no_shown_reason` in the response, the decision log (new column, added to an older log on start-up) and the batch output, with a warning in the service log; counted, with a gate row, in the batch report and the API check | A synthetic decline whose risk sits in a hidden group: flagged, decision unchanged |
| F6 | — | A failed log write gives 500, no decision, nothing logged |
| F7 | The batch report names columns by the input file (`application_test.…`) | — |
| F8 | Indexes on `decisions(applicant_id)` and `decisions(created_utc)` | — |

**Reruns: nothing changed but the new fields.**
- `reports/serving_parity.md` is byte for byte the same, and `make check-reports ARGS=serving_parity` reproduces.
- `reports/batch_application_test.md` gained the D159 row (0 reasonless decisions) and the column names; every
  number is the same.
- `reports/api_check_local.md` gained the D159 row (0); 2,000 of 2,000 still identical. Server time is median 83 ms
  and p99 126 ms (80 and 114 before): within run-to-run noise on the VM. The new range checks are not the cause:
  converting JSON rows to typed tables got faster (15 to 11 ms) because they now run on NumPy arrays.

### Step 4: `make register` (ready for the Mac)

`credit_risk.serve.register`:
- registers the verified bundle in the project's MLflow store (`data/models/mlflow.db`, as in Phases 5–6) as model
  `credit-risk-system`, with alias `production`, artefacts under `data/models/mlartifacts/` (experiment
  `p01-credit-risk-phase8`);
- tags the version with the lineage and the result it is released on: bundle id, model version, policy fingerprint,
  feature-manifest hash, source-model hash, git commit, and the D131 test result (lift 0.1479 [0.1319, 0.1653],
  declined 0.0991, age ratio 0.7941 by the 0.75 fallback, all gates);
- **refuses** a bundle exported from an uncommitted tree or from another commit than HEAD (D152), and a bundle id
  that is already registered (running it twice never makes version 2);
- `--check` downloads the `production` version, loads it with every check the service makes, compares all six files
  with the local bundle byte for byte, and writes `reports/registry.md`.

**Rehearsed on the VM** against a throw-away registry in the VM's own disk (`--allow-dirty`, because the bundle there
was exported before your commit): refused as uncommitted without the flag; version 1 registered; the second run
refused; `--check` passed with all six files identical. A test does the same on a synthetic bundle.

Lint clean; **254 tests pass** (243 before).

### Needed then (done: commits `5b3ed79`, `3df6912`)

**Order matters:** commit first, then export the bundle from the clean tree, then register.

Copy each line on its own; nothing after a `#` is needed. Expected results are listed below the block.

```bash
source .venv-lock/bin/activate
python -m pytest -q
python -m ruff check src scripts tests
make check-reports ARGS="baselines experiments evaluation decision_policy serving_parity"
git add -A
git commit -m "Phase 8 step 3b: code-review fixes (D157-D159); make register for step 4"
make bundle
make register
make register ARGS=--check
git add reports/registry.md reports/registry.json
git commit -m "Phase 8 step 4: credit-risk-system version 1 registered (alias production)"
git push
```

What each should show:
1. `pytest`: 254 passed. `ruff`: all checks passed. `check-reports`: "reproduces" five times.
2. `make bundle`: `bundle aa8cfa983572 verified`. The tree stays clean, because the bundle lives in `data/`.
3. `make register`: `registered credit-risk-system version 1 (alias production), bundle aa8cfa983572`.
4. `make register ARGS=--check`: `credit-risk-system@production = version 1: pass`.

If `make bundle` prints another id, or `make register` refuses, stop and send me the output.

Still open (D146): decision-log retention and the design load. **Before step 5:** Docker Desktop on the Mac.

**Next:** step 5, the container (engineer writes, you build on the Mac).

## Step 3 (6 December, night): batch scoring, and Kaggle's unlabelled applications

**Done when (manager review): decision mix and flags reported; batch equals API on a sample. Met.**

`make score-batch` (`credit_risk.serve.batch`) scores a folder of tables in the Kaggle schema, Parquet (as
`data/interim`) or CSV (as the raw download), with the API's `Scorer`: the applicants' rows are read once, then scored
in chunks. It writes one decision row per applicant to `data/models/phase8/batch/<label>_decisions.parquet` (PD,
decision, route, notice reasons, risk factors, out-of-contract count, model version; gender, age band and thin file
beside them for monitoring, read apart from the scored records, D137) and a report, `reports/batch_<label>.md`.

**Kaggle's `application_test`** (48,744 applicants, no outcomes; `reports/batch_application_test.md`):

| | `application_test` | Validation (served) |
| --- | --- | --- |
| Auto-approve | 87.83% | 85.18% |
| Review | 3.81% | 5.14% |
| Decline | 8.36% | 9.68% |
| Mean PD | 7.34% | 7.94% |
| Applicants with a value outside the recorded release | 7 (0.01%) | 0 |
| Auto-approval, lowest age band over highest | 0.685 | 0.700 |
| Auto-approval, lower gender over higher | 0.934 | 0.930 |

| Check | Result |
| --- | --- |
| 200 applicants sent one at a time through the API against the batch (PD, decision, route, reasons) | **200 identical** |
| D145 (6): decline share within 2 points of validation's | **Held** (−1.32 points) |
| D145 (6): under 1% of applicants out of contract | **Held** (0.01%) |
| Raw Kaggle CSVs against `data/interim`, first 2,000 applicants (run once on the VM) | PD, decisions and out-of-contract counts identical |
| Throughput | 48,744 applicants in 8 s on the VM (about 9,000 per second scored in batches) |

### What step 3 found

1. **The unlabelled population looks a little safer to the model than validation**: mean PD 7.34% against 7.94%,
   2.6 points more auto-approvals, 1.3 points fewer declines and reviews. The review band is a money threshold, so a
   safer population sends fewer files to review (3.8% against 5.1%). It is what Phase 9's drift monitoring is for;
   nothing here changes a setting (D132).
2. **The age gap in auto-approval is about the same as validation's** (0.685 against 0.700, lowest band over
   highest; under-25s 67.4% against 69.1%). This is the plain approval ratio, measurable without outcomes; the D73
   gate (among repayers) cannot be measured on this population. Phase 9 needs both.
3. **Almost nothing is out of contract**: 9 values in 7 applicants, all in the application form (three social-circle
   counts outside training's range, the region rating of −1 that D60 found, and five single values). None in the
   history tables.
4. **No applicant exceeds the API's size limits** (D148), so the limits would not have refused any of these
   applications.

### Code added or changed

| File | What |
| --- | --- |
| `src/credit_risk/serve/batch.py` | `make score-batch`: read once, score in chunks, decisions file, report, the API sample check |
| `src/credit_risk/serve/records.py` | `read_table`: Parquet or CSV in the Kaggle schema; `out_of_contract_columns` |
| `src/credit_risk/serve/parity.py` | Auto-approval by gender and age band on validation, the like-for-like reference for batches (deterministic; still in `check-reports`, which reproduces) |
| `tests/test_batch.py` | 3 tests: batch equals the scorer and does not depend on chunk size; CSV input scores exactly like Parquet; out-of-contract counts per column |
| `Makefile` | `score-batch` |

Lint clean; **243 tests pass** (240 before).

### Needed then (done: commit `18dca2b`)

**From you:** commit on the Mac. `check-reports` must say "reproduces" five times. `serving_parity` changed: it now has
the auto-approval table.

```bash
source .venv-lock/bin/activate
python -m pytest -q && python -m ruff check src scripts tests          # 243 tests
make check-reports ARGS="baselines experiments evaluation decision_policy serving_parity"   # five times "reproduces"
make score-batch               # optional: regenerates reports/batch_application_test.md on the Mac (about 10 s)
git add -A
git commit -m "Phase 8 step 3: batch scoring on the API's code path; application_test scored"
git push
```

Still open (D146): how long to keep the decision log and the design load (defaults in `configs/serving.yaml`).

**Next:** the manager's code review of the API, the decision log and the batch (✓ in the plan), then step 4 (MLflow
registration, on the Mac).

## Steps 1b and 2 (6 December, evening): the fixes, and the API

**Done when (manager review): gates still pass; tests pass; the API's test-client tests for D137, D148 and the review
flow; the API matching the reference on 2,000 validation applicants. All met.**

### Step 1b: the manager's fixes

| Item | What changed | Result |
| --- | --- | --- |
| D150, finding 4 | The parity reference builds its economics from `configs/economics.yaml` and the frozen policy (`reference_economics`), never from the bundle or the scorer; the report has a row for it | Every gate passes again: 0 of 41,298,672 feature values differ; 46,133 of 46,133 decisions and 6,835 of 6,835 reason lists identical |
| Finding 8 | Latency moved out of the gate report. `reports/serving_parity.md` now holds nothing measured or machine-specific (PD differences below 1e-15 are printed as such), so it is in `make check-reports ARGS=serving_parity` | **Reproduces** (checked on the VM) |
| D149, finding 6 | `make serve-latency` → `reports/serving_latency.md`: 1,000 calls after 20 warm-up, CatBoost on one thread | p99 **70.7 ms** (median 56.9); one at a time equals the batch for all 1,000 |
| D148 | `make serve-limits` → `configs/serving_limits.json`: twice the training fold's largest rows per applicant | bureau 232, bureau_balance 5,314, previous 146, instalments 744, POS 590, card 384 |
| Amendments | Already in ADR 0013 and the decision log (manager) | — |

### Step 2: the API

`credit_risk.serve.api` (FastAPI), settings in `configs/serving.yaml`, `make serve`:

| Endpoint | What it does |
| --- | --- |
| `GET /health` | No key. The bundle passed its checks at start-up (a bundle that fails them stops the service, D132) |
| `GET /version` | Model version, bundle id, policy fingerprint, input-schema hash, limits |
| `POST /score` | Up to 100 applicants, raw records per applicant (application form, bureau report, history), optional `audit` block. Returns per applicant a decision id, PD, decision, route, `notice_reasons` on a decline, `risk_factors` on a review (D151), out-of-contract count; the server time |
| `POST /review/{decision_id}` | `approve` or `decline` plus a pseudonymous reviewer id, for a decision that went to review. A decline returns the reason groups **logged at scoring time** as notice reasons. 404 unknown, 409 not a review or already reviewed |

- **Key:** header `X-API-Key`, compared in constant time with the variable named in the settings
  (`CREDIT_RISK_API_KEY`). Without it the service will not start (`--no-auth` for local tests only).
- **Strict input (D148), `credit_risk.serve.schema`:** a wrong type is refused with HTTP 422 and the field named:
  a number or boolean for a text column, text or a boolean for a number, a non-integer ID, `NaN`/`Infinity`, an
  unknown field (age and gender sent in the application get a hint to use the audit block), a child row of another
  applicant, a bureau-balance row of a credit the applicant does not have, too many rows or applicants, a body over
  10 MB (413). A right type with an unseen value is scored and counted (`out_of_contract`).
- **Decision log (D138, D147), `credit_risk.serve.decision_log`:** SQLite, one row per applicant: ids, time, model
  version, the request object's SHA-256, PD, decision, route, shown reason groups, amount, gender and age band in
  their own columns, out-of-contract count, **the 158 model inputs and the reason-group contributions**, server time.
  No raw records. Reviews in their own table, one per decision. Write-ahead logging, so several worker processes can
  share the file (checked with two Uvicorn workers: 120 of 120 decisions logged).
- **Worker model (D149):** CatBoost on one thread per call; `make serve ARGS="--workers N"` runs N processes.

**The API check (`make serve-check` → `reports/api_check_local.md`):** a fixed sample of 2,000 validation applicants
(seed 135, the same for the container and AWS), one applicant per request, raw records built from the interim tables,
compared with references the service never sees.

| Check | Result |
| --- | --- |
| Answered | 2,000 of 2,000 |
| PD against the Mac's recorded predictions | Largest difference 1.7e-18 |
| Decisions against Phase 7's `apply_frozen` (D150) | 2,000 identical |
| Reason texts: notice reasons on declines, risk factors on reviews | 2,000 identical |
| Another age band and gender (D137) | 100 of 100 answers identical |
| Out-of-contract values | 0 (as expected: validation is in the recorded release) |
| Time per request, one client, in-process | server median 80 ms, p99 114 ms; client p99 120 ms |

The same check also ran against a real Uvicorn service with two workers on the VM (`--url`, 60 applicants): all pass.

**Where the time goes in one call** (median, ms): scoring 57–61 (features, PD and SHAP, policy); turning the JSON rows
into typed tables 15; the out-of-contract count 5; the log row 3 plus the write 2. The API adds about 25 ms to the
scorer; the D149 container budget (p99 ≤ 250 ms with one client) has room. A faster type conversion is possible but
not needed, and it sits on the path the parity gate protects, so I left it.

### What steps 1b and 2 found

1. **SQLite cannot write to your folder from the VM.** The VM's view of the folder forbids deleting files, and SQLite
   deletes its journal files, so even a plain write fails ("disk I/O error"). On the Mac and in a container volume it
   works. On the VM the API check writes its log to the VM's own disk (`--log /tmp/...`). Nothing to change in the
   code; the default log path in `configs/serving.yaml` is for the Mac and the container.
2. **Starlette asks for `httpx2`, not `httpx`.** The locked Starlette (1.7) warns when its test client runs on `httpx`
   and imports `httpx2` first. A new `serve` extra in `pyproject.toml` (FastAPI, Uvicorn, httpx2) is now part of the
   lock's closure (`scripts/write_lock.py`); I added its three new pins (`httpx2`, `httpcore2`, `truststore`) to
   `requirements-lock.txt` by hand from the VM's install. `python scripts/write_lock.py --check` on the Mac must
   confirm them (on the VM it differs only by the two Linux-only packages it always shows). D154.
3. **Logging the feature row was the slowest part of the API** (18 ms): converting 158 columns one by one. One
   `to_dict` call takes it to 3 ms. A test checks the logged values against the features.
4. **Unknown fields are refused, not ignored** (D155). A typo such as `AMT_CREDT` would otherwise be dropped silently
   and the applicant scored with that value missing.

### Code added or changed

| File | What |
| --- | --- |
| `src/credit_risk/serve/api.py` | The service: app factory, key check, the four endpoints, Uvicorn entry point with workers |
| `src/credit_risk/serve/schema.py` | Request checking (D148), request ↔ tables, canonical hash |
| `src/credit_risk/serve/decision_log.py` | SQLite decision log and reviews (D138, D147) |
| `src/credit_risk/serve/api_check.py` | `make serve-check`: 2,000 validation applicants through the API, in-process or `--url`; resumable |
| `src/credit_risk/serve/latency.py` | `make serve-latency` (moved out of the parity report) |
| `src/credit_risk/serve/limits.py` | `make serve-limits` → `configs/serving_limits.json` |
| `src/credit_risk/serve/parity.py` | Independent reference (D150); no latency, nothing machine-specific; `--no-cache`, `--reports` |
| `src/credit_risk/serve/scorer.py` | `threads` (D149); `score_full` returns the features and group contributions for the log |
| `src/credit_risk/serve/records.py` | `contract_counts` per applicant |
| `configs/serving.yaml`, `configs/serving_limits.json` | Service settings; generated size limits |
| `tests/test_api.py` | 23 tests: key; score and log contents (inputs, not records); D137; 15 refused requests (D148); request limits and key structure; unseen values counted; the review flow; request round trip; D150; limits |
| `scripts/check_reports.py` | `serving_parity` added |
| `pyproject.toml`, `requirements-lock.txt`, `scripts/write_lock.py`, `Makefile`, CI | The `serve` extra; `serve`, `serve-latency`, `serve-limits`, `serve-check` targets |

Lint clean; **239 tests pass** (215 before), also with deprecation warnings turned into errors.

### Needed then (done: commit `8f94668`; see the uv note at the top)

**From you:**
1. Commit on the Mac (commands below). `write_lock.py --check` must be silent and `check-reports` must say
   "reproduces" five times, now including `serving_parity`, which shows the gate holds on macOS too.
2. Recommended: run the API check against a real service on the Mac (commands below). It writes
   `reports/api_check_mac-uvicorn.md`, the first check through real HTTP on macOS.
3. Still open (D146): how long to keep the decision log (default: the life of the demo) and the design load
   (default: 10 concurrent clients). Defaults are in `configs/serving.yaml`.

**Next:** step 3 (batch CLI, `application_test`), then the manager's code review of the API and the log (✓).

```bash
source .venv-lock/bin/activate
uv pip install --python .venv-lock/bin/python -r requirements-lock.txt   # adds httpx2 and two others
uv pip install --python .venv-lock/bin/python -e ".[dev,models,serve]" --no-deps
python scripts/write_lock.py --check                                   # silent = the hand-added pins match
python -m pytest -q && python -m ruff check src scripts tests          # 240 tests (one added by the manager, docs/25 addendum)
make check-reports ARGS="baselines experiments evaluation decision_policy serving_parity"   # five times "reproduces"
git add -A
git commit -m "Phase 8 steps 1b and 2: independent parity reference, size limits, latency report; API, decision log, review endpoint"
git push
```

Optional, the API through real HTTP on the Mac (two terminals, same folder; the key stays on your machine):

```bash
# terminal 1
source .venv-lock/bin/activate
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))"); echo "$CREDIT_RISK_API_KEY" > /tmp/cr_key
make serve ARGS="--workers 2"
# terminal 2
source .venv-lock/bin/activate
export CREDIT_RISK_API_KEY=$(cat /tmp/cr_key)
make serve-check ARGS="--url http://127.0.0.1:8000 --label mac-uvicorn"   # about 3-4 minutes; then Ctrl-C terminal 1
git add reports/api_check_mac-uvicorn.* && git commit -m "Phase 8: API check through HTTP on macOS" && git push
```

## Step 1 (6 December): the scoring core passes its release gate


### The manager's notes, and where each goes

The Phase 7 closing review (`docs/23_phase7_closing_review.md`) left three items for Phase 8 and two remarks.

| Closing review | Phase 8 answer | State |
| --- | --- | --- |
| Item 1: latency under 1 s at p99, reason codes at serving time (D16) | D136 (reasons on every decline and review), D139 (p99 measured in-process, in the container, on AWS) | In-process done: p99 69 ms |
| Item 2: serving-platform prediction check (D110) | D135: parity is the release gate, rerun on every platform through the API | Done in-process on Linux aarch64: PD within 1.1e-16 of the Mac |
| Item 3: log reviewer outcomes (D08, D09, D113) — "the single most useful thing Phase 8 can add" | D138: decision log plus `POST /review/{id}`; D144: the loan-officer page records them | Step 2 |
| Remark: the age result is marginal (0.794); Phase 9 must monitor it | D137: age band and gender accepted in an `audit` block and logged, never used to decide | Step 2; test of the column list done |
| Remark: the band's value is modelled, not measured | D138 | Step 2 |
| Item 7: back up `data/models/` (H1) | Still open; now also holds `phase8/` | **Owner, now** |

### Where Phase 8 stands

| Step (ADR 0013) | State |
| --- | --- |
| Plan: ADR 0013, D132–D146, expected results (D145) | Reviewed; amendments D147–D153 |
| 1 Scoring core: `credit_risk.serve` (records, bundle, scorer, parity); `make bundle`, `make serve-parity` | **Done; every gate passes** |
| 1b Manager's fixes (D148–D150, findings 6, 8) | **Done** |
| 2 API, decision log, review endpoint | **Done** (see the top of this note) |
| 3 Batch CLI; score `application_test` | **Done** (top of this note) |
| 4 MLflow registration | — |
| 5 Container (arm64, amd64), CI | — |
| 6 AWS (owner runs it) | Needs D146 decisions |
| 7 Loan-officer page | — |
| 8 Write-up | — |

### Step 1 results

**The served system is the tested system.** Release bundle `aa8cfa983572`, model version
`cat_C-s42/policy-a524b440/bundle-aa8cfa983572`.

| Check (D135) | Result |
| --- | --- |
| Features rebuilt from raw records, 261,384 applicants × 158 | **0 of 41,298,672 values differ** from `features_C` |
| PD on validation against the Mac's recorded predictions | Largest difference **1.1e-16** (46,133 applicants) |
| PD on training against the Phase 6 model on stored features | Identical (215,251) |
| Validation decisions against Phase 7's `apply_frozen` | **46,133 of 46,133 identical**; D53 flags 11,279 of 11,279 |
| Shares | Approve 85.1841%, review 5.1373%: exactly `reports/decision_policy.json` |
| Reasons for every decline and review (D126) | 6,835 of 6,835 identical to Phase 7's; none hidden; all have one |
| One applicant at a time against the batch | 300 of 300 identical |

**Latency, in-process, one applicant at a time** (295 after warm-up, Linux aarch64, 4 cores): median **55 ms**,
p99 **69 ms**, max 73 ms. Building the 158 features from raw records is three quarters of it (40 ms); PD and exact
SHAP together 14 ms. The D16 gate is judged on AWS from a client (step 6); this leaves 930 ms for the network and the
web layer.

**Against the expected results (D145):** 1 (features exact), 2 (PD ≤ 1e-15 on arm64) and 3 (decisions and reasons
exact) held. Latency came in under the expectation (69 ms against about 100 ms at p99). 4–6 belong to later steps.

### What step 1 found

1. **The model file Phase 7 tested is the one served.** The bundle records the source pickle's hash, `db409737d8a1…`;
   Phase 7's SHAP cache is keyed by the same hash (D125). Exporting twice gives the same bundle id.
2. **Inference is platform-independent here too.** Phase 7 saw Linux reproduce the Mac to 1e-16; the native-format
   model on Linux aarch64 does the same for all 46,133 validation applicants, and its SHAP values give the same
   reasons as the Mac's for every one of 6,835 files. The container and AWS checks (steps 5, 6) repeat it through the
   API.
3. **A hidden assumption in the feature code, now checked on every request.** A unit test on generated tables showed
   that two features of the card and POS blocks depend on other applicants' rows when a loan ID is shared between
   applicants, and on row order when a loan has two rows for one month (`monthly._latest`). Neither happens anywhere
   in the Kaggle tables (checked: 0 shared IDs in five tables, 0 duplicate loan-months), which is why the full
   parity holds. A live request could break it, so `records.check_keys` refuses such a request instead of scoring it
   (added to D134). The feature code itself is unchanged: changing it would change the tested features.
4. **The serving code is light.** It imports neither scikit-learn nor any training module (a test enforces it). That
   needed one move: `reason_maps` from `models/baselines.py` to `evaluate/reason_groups.py`, re-exported from the old
   place, behaviour unchanged.

### Code added

| File | What |
| --- | --- |
| `src/credit_risk/serve/records.py` | Raw records → features with the training functions; input schema from the data contract; type normalisation; out-of-contract counts; key checks |
| `src/credit_risk/serve/bundle.py` | Export the bundle from the frozen artefacts; load it with every hash, the bundle id and the pinned policy checked |
| `src/credit_risk/serve/scorer.py` | Features → PD + SHAP → frozen policy → routes and applicant-facing reasons |
| `src/credit_risk/serve/parity.py` | `make serve-parity`, resumable, cache keyed by bundle and code → `reports/serving_parity.md` / `.json` |
| `src/credit_risk/evaluate/reason_groups.py` | `reason_maps`, moved out of `models/baselines.py` |
| `tests/test_serve.py` | 10 tests: records equal the full build on generated tables; key checks; types; out-of-contract counts; no protected columns; light imports; `cat_frame`; policy fingerprint; bundle export, reproducible id, tamper refusal; decisions equal `apply_frozen` with routes and reasons |
| `Makefile` | `bundle`, `serve-parity` |

Lint clean; **215 tests pass** (205 before) with `REQUIRE_MODEL_LIBS=1`.

`reports/serving_parity.md` is not in `make check-reports`: its latency is measured, not computed, so it cannot
reproduce byte for byte. The gate rows can, and step 5 reruns them in the image.

### Needed then (done: review in `docs/25`, commit `613ea2e`)

**From the manager:** a review of ADR 0013 and of step 1, before step 2. Questions I would like answered:
1. D136: compute SHAP on every call (one code path, worst-case latency always measured), or only when not approved?
2. D138: is a hash of the request enough for audit, or should the decision log keep the 158 features (not the raw
   records) so a decision can be explained later without the client's data?
3. D143: is ECS Fargate on arm64 the right default, given that the parity is shown on arm64?

**From the owner:**
1. **Back up `data/models/`** (2.1 GB, now with `phase8/`): it exists only on the Mac.
2. The D146 decisions, at the latest before step 6.
3. Commit, on the Mac:

```bash
source .venv-lock/bin/activate
python -m pytest -q && python -m ruff check src scripts tests          # 215 tests
make check-reports ARGS="baselines experiments evaluation decision_policy"   # reason_maps moved: all four must still reproduce
make bundle                    # should print bundle aa8cfa983572 (same artefacts, same id) — tell me if it does not
git add -A
git commit -m "Phase 8 start: plan (ADR 0013, D132-D146), scoring core, release bundle, serving parity (step 1)"
git push -u origin feature/phase8-deploy
```

`_to_delete/phase8_parity_cache/` holds two parity caches from before the cache key included the code; the folder
is not tracked and can be deleted.
