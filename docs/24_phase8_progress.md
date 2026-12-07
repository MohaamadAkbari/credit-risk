# P01 Credit Default Risk — Phase 8 progress

*6 December 2026. Engineer's running note for Phase 8 on `feature/phase8-deploy`. Plan: ADR 0013 (D132–D146) with the
manager's amendments D147–D153 (`docs/25_manager_review_phase8.md`). Step 1 is committed (`613ea2e`); steps 1b and 2
(below, newest first) are uncommitted. Numbers: `reports/serving_parity.md`, `reports/serving_latency.md`,
`reports/api_check_local.md`. Everything uses training and validation applicants only; the test fold was not read
(D92, D132).*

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

### Needed now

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
pip install -r requirements-lock.txt && pip install -e ".[dev,models,serve]" --no-deps   # adds httpx2 and two others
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
| 3 Batch CLI; score `application_test` | Next |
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
