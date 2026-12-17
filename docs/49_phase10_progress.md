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
  hashed the same before and after.
- **Corrected (D321):** this list first said the MLflow part was "covered by a test with a temporary registry". That
  test had only been skipped on the VM, and it failed on the Mac's first run (`register.check` writes its report into
  a folder the registry test had not created). Fixed by creating the folder; the VM now has `mlflow-skinny` 3.18.0
  (the locked version), and the test passes there.

**Results on the Mac (`docs/51` addendum; D324–D326):** R4.1–R4.3 pass. The refit's validation and out-of-fold
PDs are bit-identical (4,146 rounds, `a524b440`, every gate, 37 of 37 numbers); its model differs from the served one
only in CatBoost's `model_info` (finish time, GUID, snapshot folder). The refit took about 16 minutes. R4.2: `shuffled`
and `cap12` refused, as on the VM. R4.3: promoted and rolled back on the copy; the real registry `f72d4dab…`, v1
before and after. `47cbf6d` carries D310's fixes with step 4's code (D326).

## Step 4: the review's fixes (D319–D321)

| Fix | What changed |
| --- | --- |
| D319 | `retrain.model_content`: a CatBoost model file's JSON export without `model_info`. R4.1 compares the retrained model with the served one by content (`model_content_identical`); the byte comparison stays in `result.json` as information. The report's R4.1 status now comes from the PDs and the content: "pass" when both are identical, "open" with D322's fallback named when the PDs are within 1e-12 but not equal, "open" when the content was not compared |
| D320 | SHAP caches named after the record file's SHA-256 (`d53_shap_oof_<sha12>.parquet`, `shap_valid_<sha12>.parquet`); `policy.json` and `gates.json` reused only when `stages.json` holds the same key (the record's SHA-256, the whole config, and for the gates the policy's fingerprint). A refused candidate removes a bundle that an earlier passing config left |
| D321 | Every hand-over runs the suite with `-rs` and lists the skips |

Tests (4 new, 13 in `tests/test_retrain.py`): the content check ignores a different snapshot folder and catches a
different model; R4.1's status needs content, not bytes; stage keys follow the record and the config; on the stored
fit, one folder run at 10% (frozen policy, bundle) then at 12% recomputes the policy and leaves no bundle.

**Checks on the VM:** `ruff` clean. Whole suite with `-rs`: 344 passed, 8 skipped, 1 failed. The failure is the
lock-file test, which needs every model library. The skips: 6 LightGBM tests, 1 XGBoost test and 1 Streamlit test,
whose libraries are not installed on the VM. None of them bears on step 4; every step 4 test runs, MLflow's included.
The retrained champion's model file from the Mac, compared by content with the served one on the VM: equal.

## For the owner: close step 4 on the Mac

The fit is reused. The policy, gates and SHAP values are recomputed once under the new keys, which takes about a
minute:

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 399 passed, 1 skipped
make retrain-all
make retrain-registry-test
make retraining-report        # R4.1 must now read "pass"
make check-reports ARGS="retraining"
git add docs/ reports/retraining.* src/ tests/
git status --short            # only the files you meant to add
git commit -m "Phase 10 step 4: R4.1-R4.3 pass; model compared by content, cached stages keyed (D319-D321, D324-D326)"
git push
```

The old unkeyed files in `data/models/phase10/retrain/*/` (`d53_shap_oof.parquet`, `shap_valid.parquet`) are no
longer read. You can delete them, along with `data/models/phase10/retrain_vm_check/` and
`_to_delete/retrain_cap12_breakeven_floor`.

## Step 5a: fixed before the challenger is read (D285, D292, D297; D327–D331)

| Command | What it does |
| --- | --- |
| `make challenger-policy` | `retrain --stop-after policy` on `configs/retrain/challenger.yaml` (XGBoost C, the stored fit): D128's rule on its out-of-fold PDs, validation not read. Writes `configs/challenger.yaml` once; afterwards it must reproduce it (exit 1 if not) |
| `make challenger-folds` | the champion refit keeping its five CV fold models (`configs/retrain/champion_folds.yaml`, D327 proposed); about 16 minutes on the Mac, resumable |
| `make challenger-5a-report` | `reports/challenger_5a.md/.json`: the committed policy, R5.2's thin-file SD and recomputed probability, the D202 diagnostic; in `make check-reports` |

**On the VM:**

- **The challenger's policy:** cutoff 0.18997 (champion 0.18017), band threshold 11,440 (champion 10,936),
  fingerprint `1f5cf5e7`. Out of fold: 10.00% declined, 5.00% reviewed, lift +14.3%, age ratio 0.806, and 2,697
  bureau-led review flags of 215,251. The Mac commits it (D328): XGBoost's predictions differ between Linux and the
  Mac by up to 6e-8, and the flags depend on SHAP values computed on the machine.
- **R5.2's thin-file SD (D329):** 0.0050, measured on Phase 7's own 1,000 resamples (its lift, age and gender
  intervals reproduce exactly). R5.2's null pass probability goes from 0.9995 to 0.9999.
- **The D202 diagnostic (D330):** the final model's O/E in (0.14, 0.18] is 1.161 [1.068, 1.254] on 2,369 files. The
  1.157 carried since D202 was 18.4% / 15.9%, a ratio of rounded percentages. The other three bands include 1.
- **Finding (D327): the fold models were never kept.** Phase 6 dropped them once the out-of-fold predictions existed,
  so D292's fold-model half cannot run on stored files. `make challenger-folds` refits the champion, keeping them. They
  count only if the refit reproduces the stored champion bit for bit, as R4.1 did. Until then the report says "open".
- Tests: `tests/test_challenger.py` (6) and a `fit_all` test that the kept fold models reproduce the out-of-fold
  predictions (`tests/test_boost.py`). Whole suite with `-rs`: 362 passed, 7 skipped (6 LightGBM tests and 1 Streamlit
  test, libraries not on the VM), 1 failed (the lock-file test, which needs every library). `test_boost.py` now runs on
  the VM (D331).

## For the owner: step 5a on the Mac

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 406 passed, 1 skipped
make challenger-policy        # writes configs/challenger.yaml; note the fingerprint (the VM's was 1f5cf5e7)
make challenger-policy        # again: must print "reproduces"
make challenger-folds         # about 16 minutes; if it stops, run it again
make challenger-5a-report
make check-reports ARGS="challenger_5a retraining"
git add Makefile configs/ docs/ reports/challenger_5a.* scripts/ src/ tests/
git status --short
git commit -m "Phase 10 step 5a: challenger policy committed; thin-file SD; D202 diagnostic (D327-D331)"
git push
```

Send me `reports/challenger_5a.md`. **Do not run step 5b**: the manager reviews D327–D331 first, and 5b reads the
challenger on validation once.

## Step 5b: the challenger on validation (D335–D339)

| Command | What it does |
| --- | --- |
| `make challenger-5b` | **The one read.** Refuses unless the tree is clean, `configs/challenger.yaml` is in HEAD's history and the policy reproduces `1f5cf5e7`. Measures both systems with Phase 7's `confirm.measure`; stores the first reading with its commit; later runs must reproduce it exactly |
| `make check-reports ARGS=challenger_5b` | regenerates `reports/challenger_5b.md`; refuses before the read, then requires the stored reading back exactly |

Reported: R5.1 (the challenger's O/E by band, (0.14, 0.18] beside 1.161), R5.2 (every gate), R5.3 (paired profit and
age ratio, challenger minus champion, with Phase 7's resamples), D290's conditions 1–2, the two systems side by side
and how many applicants they route differently.

**From the 5a review:** the 5a report now carries the paired difference (D334: final minus fold mean, +0.059
[−0.013, +0.136] in (0.14, 0.18], −0.007 in (0.14, 0.22], −0.002 in (0.10, 0.30]) and reads "not the refit". The
champion's out-of-fold column is filled in (D336): 10.00% declined, 5.00% reviewed, lift +14.11%, age ratio 0.7942,
3,031 flags, equal to Phase 7's stored shares. The ADR's R5.1 row names 1.161 (D333).

**On the VM** (the challenger's validation predictions not read): the champion as its own challenger gives every
difference 0, Phase 7's gates, no routing difference and R5.1's band at 1.161; the guard refuses a dirty tree, a
missing commitment and a policy that does not reproduce; a second read reproduces or exits 1 without replacing the
first. Whole suite with `-rs`: 368 passed, 7 skipped (6 LightGBM tests and 1 Streamlit test), 1 failed (the lock-file
test).

## For the owner: step 5b on the Mac

The guard refuses a dirty tree, so the code goes in first (D339):

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 412 passed, 1 skipped
make challenger-5a-report     # the 5a report gains the paired difference and the champion's column
make check-reports ARGS="challenger_5a retraining"
git add Makefile docs/ reports/challenger_5a.* scripts/ src/ tests/
git status --short            # must be empty after the commit below
git commit -m "Phase 10 step 5b code; 5a review (D332-D337): paired D202 difference, champion OOF column; read guard (D338-D339)"
git push

make challenger-5b            # THE ONE READ of the challenger on validation
make check-reports ARGS="challenger_5b"
git add reports/challenger_5b.*
git commit -m "Phase 10 step 5b: the challenger on validation (R5.1-R5.3)"
git push
```

Send me `reports/challenger_5b.md`. If `make challenger-5b` refuses, send its message and change nothing.

## Step 6: the challenger in shadow, from the log (D286, D345–D349)

**Offline, as D286 has it (D347).** You chose this over scoring the challenger inside the service. The service and its
image are unchanged.

| Command | What it does |
| --- | --- |
| `make shadow-package` | the challenger's shadow package (XGBoost C, policy `1f5cf5e7`, the release bundle's reasons and schema, training categories, hashes); never served, never registered |
| `make shadow` | scores every logged decision of S0–S4 twice through the served decision code; logs hashed before and after; tables stored once, then required back exactly (`ARGS="--log PATH"` for one log) |
| `make shadow-report` | R6.1, S0 against the stored validation PDs, disagreement shares → `reports/shadow.md`; in `make check-reports` |
| `make challenger-5b-report` | rewrites `reports/challenger_5b.md` from the stored reading, gates as pass, fallback or fail (D344) |

**On the VM** (Linux, so the Mac's run is the reference):

| Run | Decisions | R6.1 | Decided differently | Only the challenger approves |
| --- | ---: | --- | ---: | ---: |
| S0 | 52,000 | pass | 5.42% | 1,078 |
| S1 | 52,000 | pass | 4.86% | 993 |
| S2 | 52,000 | pass | 5.71% | 1,134 |
| S3 | 52,000 | pass | 5.59% | 998 |
| S4 | 52,000 | pass | 5.49% | 1,061 |

In S0, only the champion approves 919. The report gives every run's full route table. S0's shadow PDs match the challenger's stored validation PDs to within 3.0e-8, and 51,742 of 52,000 are identical; the
tolerance is 1e-7. No logged category fell outside the training categories. Tests: `tests/test_shadow.py` (6). The
champion fed through the same shadow path gives back its own logged decisions on the smoke log. Whole suite with
`-rs`: 374 passed, 7 skipped (6 LightGBM tests and 1 Streamlit test), 1 failed (the lock-file test).

## For the owner: step 6 on the Mac

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 418 passed, 1 skipped
make challenger-5b-report     # gate table as pass / fallback / fail (D344); the reading itself is unchanged
make shadow-package
make shadow                   # S0-S4, each scored twice; a few minutes
make shadow-report
make check-reports ARGS="shadow challenger_5b"
git add Makefile docs/ reports/shadow.* reports/challenger_5b.* scripts/ src/ tests/
git status --short
git commit -m "Phase 10 step 6: the challenger in shadow from the log, R6.1 (D347-D349); gate tables (D344); step 5b review (D340-D346)"
git push
```

Send me `reports/shadow.md`.

## Step 7a: S5's strength, chosen on half A (D287, D354–D358)

| Command | What it does |
| --- | --- |
| `make s5-simulate` | 2,000 series built as v2's three-level null from half A, at 21 strengths (0 = the null twin), with common random numbers → `data/models/phase10/s5/` (done on the VM; resumable) |
| `make s5-commit` | `configs/s5.yaml`: the strength and R7.1–R7.3, with a fingerprint; written once (D355) |
| `make s5-report` | `reports/s5_strength.md`; recomputes the first 100 series on the machine that runs it and requires them identical; in `make check-reports` |

**S5** (D287): from week 5, an under-25 draw is, with probability *s*, replaced by one of the pool's riskier
under-25s (champion PD above their median). The young share does not change, only their mix. The 7b hook and the
simulation use the same function.

**Result (D357):**

| Row | Definition | Result |
| --- | --- | --- |
| R7.1 | an M6 age-band alert (budget < 0.7437 or fixed < 0.75) in weeks 13–17 | strength **0.5**: probability 0.954 (SE 0.0047) |
| R7.2 | the twin (strength 0): no M6 alert (four lines) in weeks 13–26 | 0.989: committed |
| R7.3 | the absolute estimated-minus-true age-band ratio, pooled weeks 5–17 | tolerance 0.027 (coverage 0.905) |

**One flag for the manager:** R7.1's 0.954 has a 95% interval of [0.945, 0.963], which straddles 0.95. The rule
written beforehand picks the smallest grid strength whose estimate reaches 0.95, and that is 0.5. The next step, 0.55,
gives 0.981. I kept the rule.

At strength 0.5 the age-band ratio averages 0.697 estimated and 0.699 true over weeks 5–17 (the twin: 0.810 and 0.812).

**Checks on the VM:** M6 from the simulation equals `stat_matrix` on half A; the base draws equal
`nulls.three_level_rows`; the first chunk recomputes identically. `tests/test_s5.py` (6 tests). Whole suite with `-rs`:
380 passed, 7 skipped (6 LightGBM tests and 1 Streamlit test), 1 failed (the lock-file test).

## For the owner: step 7a on the Mac

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 424 passed, 1 skipped
make s5-commit                # writes configs/s5.yaml: strength 0.5
make s5-report                # must say the first chunk recomputes identically on the Mac
make check-reports ARGS="s5_strength"
git add Makefile configs/s5.yaml docs/ reports/s5_strength.* scripts/ src/ tests/
git status --short
git commit -m "Phase 10 step 7a: S5 strength 0.5 committed on half A (D356-D358)"
git push
```

Send me `reports/s5_strength.md`. **Do not run S5 on half B:** the manager reviews 7a first.

## Step 7b: S5 and its twin on half B (D287, D363–D367)

| Command | What it does |
| --- | --- |
| `make s5-run` | **The one run.** Refuses unless the tree is clean, `configs/s5.yaml` is in HEAD's history, its fingerprint holds and the stored series still choose 0.5. Runs S5, then S5-null, through Phase 9's replay harness (scoring and the planning reviewer) and `make monitor` (v2, the scenario's outcomes); judges R7.1–R7.3; stores the reading. Resumable while running; once stored, later runs only recompute and compare |
| `make s5-run-report` | `reports/s5.md`: the rows against 7a's numbers, M6's weekly path, S2 against S5, M8's minimum; in `make check-reports` |

**Built (D364):** S5 and S5-null come from the committed config, with the strength read, never typed. The twin uses
S5's random streams, so the two differ only where the restriction swaps a young applicant. R7.1–R7.3 are rules in
`monitor/expected.py`, each tested passing and failing, before any run. `make monitor` gained `--root`, so S5's outputs
go to `data/models/phase10/s5/`, never into Phase 9's folders.

**Tried on the VM (D365):** a stand-in (6 weeks of 40 applicants, into a scratch folder, never judged) went through
the whole path: replay with reviews, monitors, judging, storing, and a second run that reproduced. It caught one bug,
now fixed. Phase 9's reports still reproduce (`monitoring_S0`, `S2`, `S2_v2`, `S4_v2` checked).

**Found along the way:**
- **M8's minimum (D366):** in every Phase 9 run, the first M8 evaluation with 1,200 matured band files is week 69;
  everything before is provisional. The record's one M8 alert would not count.
- **S2's estimator (D367):** in S2's stored log, the true age ratio among repayers fell from 0.802 to 0.778 over weeks
  5–17 while the estimated one rose slightly (0.791 → 0.794). It is a real case of D361's limit.

**Checks on the VM:** `tests/test_s5_run.py` (9). Whole suite with `-rs`: 389 passed, 7 skipped (6 LightGBM tests
and 1 Streamlit test), 1 failed (the lock-file test).

## For the owner: step 7b on the Mac

The guard refuses a dirty tree, so the code is committed first:

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 433 passed, 1 skipped
make check-reports ARGS="monitoring_S0 monitoring_S2 monitoring_S2_v2 s5_strength"
git add Makefile docs/ scripts/ src/ tests/
git status --short            # must be empty after the commit below
git commit -m "Phase 10 step 7b code: S5 scenarios, rules R7.1-R7.3, run guard, M8 re-reading (D364-D367)"
git push

make s5-run                   # THE ONE RUN: S5, then S5-null; about as long as two Phase 9 scenarios; if it stops, run it again
make s5-run-report
make check-reports ARGS="s5"
git add reports/s5.*
git commit -m "Phase 10 step 7b: S5 and S5-null on half B (R7.1-R7.3)"
git push
```

Send me `reports/s5.md`. If `make s5-run` refuses, send its message and change nothing.

## Step 8a: the test design and the iteration plan (D372–D377)

| Command | What it does |
| --- | --- |
| `make test-design` | Both A/B designs on D373's fixed inputs and O2's two holdouts, from 5b's reading recomputed (its profit point checked) → `reports/test_design.md`; D290's verdict by D374's rule; in `make check-reports` |

**Verdict (D377): keep the champion.** No primary design fits 2 years of enrolment:

| Design (D118's effect) | Per arm | Enrolment | Power within 2 years |
| --- | ---: | ---: | ---: |
| Whole traffic | 1,957,210 | 37.6 years | 0.09 |
| Disagreement-only, routes differ (5.42%) | 10,749 | 3.8 years | 0.53 |

The primary disagreement-only design would fit at about 3,800 applications a week. **Flagged:** randomising only
outright swaps would reach 80% power in 1.4 years. But it tests only the 36% of the profit difference those
applications carry, and as a sensitivity row it does not change the verdict.

**Two findings for the manager:**
- **D375:** D118's +0.73% is the challenger's profit over the *champion's*, not over approve-all profit as D288 and
  D373 word it. I used it as what it is.
- **D376:** the holdouts needed precision targets the brief did not fix: ±0.15 for the review holdout's *c* and ±0.10
  for O/E above the cutoff.

**Holdouts (design only):**
- Review holdout: 959 matured files, 16.5 million of review gain forgone.
- Reject-inference holdout: 859 files, a loss of 39.0 million.

`docs/iteration_plan.md` sets out the systems, retraining, the test and the holdouts, and what would change the plan.

**Checks on the VM:** `tests/test_test_design.py` (5, including the record: verdict and 5b's point). Whole suite with
`-rs`: 394 passed, 7 skipped (6 LightGBM tests and 1 Streamlit test), 1 failed (the lock-file test).

## For the owner: step 8a on the Mac

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 438 passed, 1 skipped
make test-design              # D290: keep the champion
make check-reports ARGS="test_design"
git add Makefile docs/ reports/test_design.* scripts/ src/ tests/
git status --short
git commit -m "Phase 10 step 8a: test design and iteration plan; D290 verdict keep the champion (D375-D377)"
git push
```

Send me `reports/test_design.md`.

## Step 8b: the 8a fixes and the limitations (D383–D385)

**The 8a fixes (`docs/57`):**
- **D382 → D383:** `make test-design` stops with exit 1, and writes nothing, unless 5b's profit point is recomputed
  exactly. A new test plants a stored point one digit off. The verdict now reads in D290's words: "keep the champion,
  close the challenger".
- **D380, D381 → D384:** `docs/iteration_plan.md` gives the full verdict and marks the challenger and the shadow
  closed, with the two ways the challenger reopens. Live dual scoring is named as the test's precondition.

**`docs/limitations.md` (D385)** covers every limit in `docs/56`'s list, each with its decision number. Reject
inference comes first. Then:
- the challenger's evidence, including D379's correction, D381 and the untested swaps design;
- calibration near the cutoff;
- simulation and the missing outcome feed;
- the monitors that are silent at first (M8 69 weeks, M6 week 13);
- fairness's two cases;
- operations, including item 34's latency;
- the economics carried from the model card;
- platform differences;
- what Phase 10 did not do (O4), and the corrections to the record.

Every number in it was checked against a committed report or decision.

**Checks on the VM:** `ruff` clean. `tests/test_test_design.py` has 6 tests. Whole suite with `-rs`: 395 passed, 7
skipped (6 LightGBM tests and 1 Streamlit test), 1 failed (the lock-file test). The report itself is regenerated on
the Mac: the VM's JSON differs from the Mac's in the last digits of the power column.

## For the owner: step 8b on the Mac

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 439 passed, 1 skipped
make test-design              # D290: keep the champion, close the challenger
make check-reports ARGS="test_design"
git add docs/ reports/test_design.* src/ tests/
git status --short
git commit -m "Phase 10 step 8b: docs/limitations.md; test-design guard and D290's full wording; iteration plan closes the challenger (D383-D385)"
git push
```

Before committing, `git diff reports/test_design.md` should show only the verdict line. Send me `make test`'s last
line and anything else that changed.

## Steps 8c and 8d: the close-out documents (D391–D394)

| Document | What it is |
| --- | --- |
| `docs/limitations.md` | D387's two limits added: the data's scope, and retraining that has never seen new data (D391) |
| `docs/governance.md` | The records under the final OSFI Guideline E-23 (2027), read on 16 December 2026: Appendix 1's inventory for the champion and the closed challenger, then B.1–B.3, C.1–C.3, D.1 and D.2 by lifecycle component. No compliance claimed; the gaps are named (D392) |
| `docs/59_phase10_report.md` | The Phase 10 report, headed by D380's verdict and its reason; the 18 pre-registered rows (17 judged, all passed); what Phase 10 found, changed and did not do (D393) |
| `docs/model_card.md` | The recommendation first, resting on validation only; Phase 10's monitoring rows; the limitations section as a summary pointing to `docs/limitations.md` (D390, D393) |
| `README.md` | Result, status, recommendation and links at the top; the guardrail at 2 s; the retraining loop in the diagram; layout, commands and roadmap for Phase 10; limitations and what's next (D393) |
| `docs/writeup.md` | A blog-style account of P01 in your voice, about 1,350 words. It says how the project was built: you directed it, and an AI assistant played the engineer and reviewer roles. Edit it as you like (D393) |
| `docs/runbook.md` | **A gap closed (D394):** D371's entry, M8's first reliable reading at week 69, had never been written into the runbook |

Every number in these documents was checked against committed reports and decisions, and every relative link
resolves.

**Checks on the VM:** `ruff` clean. Whole suite with `-rs`: 395 passed, 7 skipped (6 LightGBM tests and 1 Streamlit
test), 1 failed (the lock-file test). Only documents changed in this hand-over.

## For the owner: close Phase 10 on the Mac

The done-when of `docs/56` needs the whole `check-reports`, with no arguments:

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 439 passed, 1 skipped
make check-reports            # every committed report; each must print "reproduces"
git add README.md docs/
git status --short            # only README.md and docs/ files
git commit -m "Phase 10 steps 8c-8d: governance pack, Phase 10 report, model card, README, write-up; limitations completed; M8 week 69 in the runbook (D391-D394)"
git push
```

Send me the last lines of `make test` and `make check-reports`. Then the manager's closing review, then the pull
request.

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
