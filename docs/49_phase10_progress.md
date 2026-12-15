# P01 Credit Default Risk — Phase 10 progress (engineer)

*ADR 0015 (D279–D304), the manager's reviews `docs/47`, `docs/48`. Every week is simulated; the data has no dates (D177).*

## Step 1 close-out (15 December)

- D292–D297 folded into ADR 0015's D283 and D285–D290, the steps table and the alternatives; the amendment section is
  kept as the record of what changed.
- `scripts/adr0015_null_probabilities.py`: R5.1's probability removed (D292). R5.2's thin-file SD stays assumed until
  5a measures it (D297).
- The owner's O5 (a 503 for `bureau_status = unavailable`) and O6 (2 years of enrolment plus the 12-month wait) are
  recorded as D298.

## Step 2: the outcome feed (D282, D299)

**What was built:**

| Piece | What it does |
| --- | --- |
| `monitor/feed.py` | The contract and its eight refusal reasons (`validate`); accepted events turned into the monitors' outcome table (`to_outcomes`); `simulate` (the events a stored scenario implies) and `ingest` (check against a log, write `outcomes.parquet`, `refused.parquet`, `feed.json`) |
| `monitor/run.py` | `--outcomes feed --feed DIR`; a feed ingested against another log is refused; `perf_table`, the one M7–M9 call shared with the R2.1 check (the `scenario` path is unchanged: S4 rerun equals its stored v2 outputs) |
| `monitor/performance.py` | A granted file with no outcome yet is left out of M7's AUC and M9 and counted (`granted_matured_no_outcome`); a simulated table never has one |
| `monitor/feed_report.py` | R2.1 → `reports/outcome_feed.md/.json`, in `make check-reports` |
| `Makefile` | `outcomes-simulate`, `outcomes-ingest`, `outcome-feed-report` |
| `tests/test_feed.py` | R2.2: every refusal by hand; earliest event wins; the feed and simulated paths give identical tables and M7–M9; unknown outcomes counted and left out; live times on the log's week scale; ingest's files; another log refused |

**R2.1 (`reports/outcome_feed.md`).** Each stored run's outcome draw, written as a feed, is accepted whole:

| Run | Events | Refused | Exact on one machine: outcome table; M7–M9, alerts, episodes | Stored v2 outputs: same within 1e-9 |
| --- | ---: | ---: | --- | --- |
| S0 central | 46,627 | 0 | yes; yes | yes (VM: difference 0) |
| S2 central | 46,035 | 0 | yes; yes | yes (VM: 0) |
| S3 central | 46,582 | 0 | yes; yes | yes (VM: 0) |
| S4 central | 46,660 | 0 | yes; yes | yes (VM: 0) |
| S0 slow | 46,627 | 0 | yes; yes | yes (VM: 0) |
| S4 slow | 46,660 | 0 | yes; yes | yes (VM: 0) |

**What the Mac showed (D301).** The first version compared with the stored files exactly. It passed on the VM, which
wrote them, and **failed on the Mac**: the outcome tables and every episode table matched, but M7–M9 values differed in
all six runs, and the alert tables in S2, S4 and S4 slow. The cause is the platform's floating point, not the feed. The
report now checks two things:
- the feed path against the scenario path, exactly, on the machine that runs it;
- the stored outputs under D260's Phase 9 rule: rows, keys, alerts and episodes identical, floats within 1e-9.

Restating a pre-registered row after a result is the manager's call (D301, proposed). The original reading stays on
record: exact against the stored files, pass on the VM and fail on the Mac.

The full command path on S4 (`outcomes-simulate`, `outcomes-ingest`, `make monitor --outcomes feed --config v2`) equals
the stored outputs on the VM, all four tables. A feed ingested for S4 and read against S0's log is refused.

**Checks on the VM** (a minimal environment in `~/venv10`: no CatBoost, LightGBM or XGBoost, for disk space):
- `ruff check src scripts tests app` clean.
- 326 tests collected: 0 failures, 58 skipped for the missing model libraries; the lock test deselected (it needs
  every library, as in Phase 9). `tests/test_feed.py` has 8 tests (the eighth: the stored comparison catches a real
  difference).
- `check-reports` reproduces `outcome_feed`, `monitoring_S0`–`S4`, `monitoring_S0_v2`–`S4_v2`, `incident_001` and
  `monitoring_container`. `monitoring_reference` needs CatBoost (it rescores), so it is checked on the Mac.

## Step 3: feed-loss tooling (D283, D302)

**What was built:**

| Piece | What it does |
| --- | --- |
| `serve/schema.py`, `serve/api.py` | `bureau_status` per applicant (`ok`, `no_record`, `unavailable`). A request with an `unavailable` applicant is answered 503 (`Retry-After: 300`), with those applicants named, and nobody in it is decided (O5). `no_record` with bureau rows is a 422. Without the field, nothing changes |
| `serve/api.py` | The pause flag: the file `PAUSED` beside the log (`/data/PAUSED` in the image). While it exists `/score` answers 503 (`Retry-After: 60`), `/health` says `paused` with the file's text, and reviews go on |
| `serve/decision_log.py` | `decisions.bureau_status` (an old log is migrated in place) and a `rejected` table: every refused `/score` request with its status and reason, the request id and the body's hash, never the body |
| `monitor/log.py`, `monitor/run.py` | Live M1 reads the log's own 400, 413 and 422 rows (D179's gap 1 closed) |
| `monitor/feedcheck.py` | F1: the weekly share of decisions without bureau records, against `configs/feed_health.yaml` (half A's 0.1464 + 0.05 = 0.1964). F2: the shortfall against the feed owner's count of applications sent with records, where a shortfall above 0 confirms a loss. `make feed-check`, `make feed-upstream` (simulated count), `make feed-health-config` |
| `serve/redecide.py` | `make redecide`: rescores given decision ids with full records through the served bundle and writes old and new decisions side by side; contacts nobody, changes no logged decision |
| `monitor/feedloss_report.py` | R3.2–R3.4 → `reports/feed_loss.md`, in `make check-reports` (12 s) |
| `docs/runbook.md`, `docs/incident_001.md` | Section 3 rewritten around the flag, F1, F2, `redecide` and `bureau_status`. Incident action items 1, 3, 5 and 6 done; item 2's check exists, but the agreement with a real feed owner remains |
| Tests | `tests/test_feed_loss_service.py` (7), `tests/test_feed_loss_tools.py` (5), the planted-rejection replay test extended |

**Results (`reports/feed_loss.md`; D303):**

| Row | Result |
| --- | --- |
| R3.1 | **Open: your Mac.** The service tests show that answers and inputs are unchanged without the new field; parity and the S0 run through the rebuilt image are below |
| R3.2 | Pass. S3's shortfall equals the records the hook removed, every week: 9,295 over weeks 9–26, 0 in weeks 1–8 and in all of S0. The ADR said 9,291, which was incident 001's count over the 10,794 applications its baseline covers; the hook gives 9,295 |
| R3.3 | Pass. `redecide` on S3's 10,800 affected decisions (8,606 applicants) gives the stored full-record decision and route for all 10,794 covered, with a PD difference of 0. It changes 595 decisions, as incident 001 found |
| R3.4 | Pass. F1 alerts in S3 weeks 9–26 and never in S0 (weekly share 0.1265–0.1580) |
| R3.5 | Pass, weakly on the record: S0 had no rejected request (0 = 0). The planted-rejection replay test shows that the log's `rejected` table matches the harness's count |
| R3.6 | Pass (tests): the flag gives 503 and `/health` paused, decides nobody, lets reviews through, and resumes when deleted |

**A Phase 9 report broke, and was fixed (D304).** Phase 9's row 8 compared the serving code at the scenario's commit
with the working tree. Phase 10's intended changes turned S0's report from "open" to "FAIL". Row 8 now reads Phase 9's
code (its merge commit `4637b8b`). Between `4a8b44d` and `4637b8b` the serving code did not change, so every Phase 9
report reproduces as committed.

**Checks on the VM:**
- Lint clean.
- 338 tests: 0 failures, 9 skipped (CatBoost is now installed there); the lock test deselected.
- `check-reports` reproduces `feed_loss`, `outcome_feed`, `incident_001`, every `monitoring_S*` and `S*_v2`,
  `monitoring_container` and `monitoring_reference`.

## For the owner: steps 2 and 3 on the Mac

**1. Checks:**

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 385 passed, 1 skipped (Phase 9's 365, plus 8 for step 2 and 12 for step 3)
make check-reports ARGS="feed_loss outcome_feed serving_parity monitoring_reference monitoring_S0 monitoring_S0_v2 monitoring_S3 incident_001"
```

Every report should print "reproduces". `serving_parity` is R3.1's first half: the scorer's answers on training and
validation are unchanged.

**2. Commit steps 2 and 3, and push:**

```bash
git add Makefile configs/feed_health.yaml docs/ reports/outcome_feed.* reports/feed_loss.* scripts/ src/ tests/
git status --short            # nothing should be left but files you did not mean to add
git commit -m "Phase 10 steps 2-3: outcome feed (D282, D299-D301); feed-loss tooling (D283, D302-D304); step 0 (D279); O5, O6 (D298)"
git push
```

**3. R3.1's second half: S0 through the rebuilt image.** Give the image its own tag. `make image` would tag it
`aa8cfa983572` and take that tag from the Phase 9 record image:

```bash
make image-bundle
docker build -t credit-risk-service:p10-step3 .
docker image ls credit-risk-service:p10-step3            # SIZE must be under 1 GB (D145)
export CREDIT_RISK_API_KEY=<your key>
COMMIT=$(git rev-parse HEAD) IMAGE=credit-risk-service:p10-step3 CONTAINER_ROOT=data/models/phase10/container \
  scripts/phase9_container_run.sh S0
```

It ends with the comparison against Phase 9's S0 and exits 1 if anything differs. A different image digest is
expected (D265). Send me `data/models/phase10/container/S0/check.json` and the image size.

## Step 4: retraining with gates and rollback (D284, D313–D317)

**First, D310's two fixes (D313), as their own commit.** A failed write of a refused request is logged as a warning
and the client still gets its 422 or 503 (`serve/api.py`; test in `tests/test_feed_loss_service.py`). The runbook's
section 2 now says that M7 trusts the feed: `granted_matured_no_outcome` above 0 for a cohort means M7 and M9 are not
trusted for it, and the feed owner reconciles granted loans monthly.

**Then step 4 (D314–D316).**

| Command | What it does |
| --- | --- |
| `make retrain ARGS="--config configs/retrain/<name>.yaml"` | fit (`fit_boost.fit_all`), policy (D128 on the candidate's own out-of-fold PDs), gates (Phase 7's `confirm.measure` on validation), export if it passes (`serve.bundle.export`). Resumable with `--time-budget`. Never registers |
| `make retrain-all` | `champion`, `shuffled`, `cap12` in turn |
| `make retrain-registry-test` | R4.3: promotion and rollback on a copy of the registry, the real one hashed before and after (MLflow: Mac) |
| `make retraining-report` | `reports/retraining.md` and `.json` from the stored results; in `make check-reports` |

Configs: `champion` (CatBoost C, seed 42, Phase 6's settings, compared with the stored champion), `shuffled` (permuted
training labels: must fail lift), `cap12` (the stored fit at 12% declines: must fail the cap).

**On the VM:**

- R4.2 passes: `shuffled` refused by lift (+0.34%) and default; `cap12` refused by the cap alone (11.91% declined).
  Both needed a fix first (D315): the shuffled model has no PD at D53's 0.10, and `_cap_cutoff` stops at break-even,
  which left `cap12` at 10.58%, failing the 10.5% gate by only 0.08 points. The VM results are kept in
  `data/models/phase10/retrain_vm_check/`; the Mac reruns both.
- The stored champion through `retrain`'s policy, gate and export code gives `a524b440`, Phase 7's gates and all 37
  numbers, and the served `model.cbm` byte for byte (D317). R4.1 now depends on the refit alone.
- The registry test's read-only hashing and URI rewriting were checked on the VM against copies; the real store
  hashed the same before and after. Its MLflow part runs on the Mac (also covered by a test with a temporary
  registry).
- `ruff` clean; the full suite passes on the VM except the lock-file test (the VM's venv is minimal) and the
  MLflow tests, which are skipped there.

## For the owner: step 4 on the Mac

**1. Checks, then D310's commit (four files only):**

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 395 passed, 1 skipped (385, plus 1 for D310 and 9 for step 4)
git add src/credit_risk/serve/api.py tests/test_feed_loss_service.py docs/runbook.md docs/decision_log.md
git commit -m "Phase 10 step 4: a failed refusal log never changes the answer; M7 trusts the feed (D310, D313)"
cp build/decision_log.step4.md docs/decision_log.md     # now add step 4's rows (D314-D317) back
```

`docs/decision_log.md` holds only D312 and D313 for that commit; the copy in `build/` adds step 4's rows.

**2. The retraining run (R4.1, R4.2):**

```bash
make retrain-all
```

`champion` is a real refit: a 5-fold CV and one fit of about 4,100 rounds, plus its SHAP values (D100 measured
15–20 minutes for a CatBoost CV on the Mac, so expect roughly an hour in all). If it stops, run the same command
again; it resumes. `shuffled` takes about a minute, `cap12` seconds. Each prints its verdict: `champion` must pass
every gate, the other two must be refused.

**3. R4.3 and the report:**

```bash
make retrain-registry-test    # ends with "pass": true; the real registry is only read
make retraining-report
make check-reports ARGS="retraining"
```

Send me `reports/retraining.md`. Do not commit step 4 yet: R4.1's result goes into the decision log first.

## Step 0 (D279)

Recorded:
- `9908dc2`'s wrong message;
- pull request #9 (merge commit `4637b8b`);
- `feature/phase9-monitoring` deleted.

`feature/phase3`–`phase8` are each an ancestor of `origin/main`, so they are safe to delete. This session's GitHub access
is read-only, so the owner deletes them:

```bash
git push origin --delete feature/phase3-pipeline feature/phase4-baselines feature/phase5-models \
  feature/phase6-evaluation feature/phase7-policy feature/phase8-deploy
git fetch --prune
```
