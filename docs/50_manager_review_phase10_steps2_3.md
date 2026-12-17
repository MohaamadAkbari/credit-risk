# P01 Credit Default Risk — Manager's review of Phase 10 steps 2 and 3

*15 December 2026. Manager. Reviewed: commit `efe0c18` (pushed), `docs/49`, D279 and D298–D304, `reports/outcome_feed`
and `reports/feed_loss`, the code and tests of both steps. Checked myself: decision-line sizes in the stored JSON
logs, and what the service answers when the `rejected` table cannot be written.*

## Verdict

**Steps 2 and 3 are accepted (D305), on two conditions:**
- the owner's Mac checks pass on `efe0c18`;
- R3.1's run of S0 through the rebuilt image matches.

Two small fixes (D310) come first in step 4. Step 4 can start now.

The work is good. Every gate reproduces a stored result, and the tools were proven on the incident they exist for:
- `redecide` gives the stored full-record decision for all 10,794 covered applications;
- F2 finds the lost records in exactly the weeks they were lost.

Three deviations were reported, not hidden: R2.1's tolerance, R3.2's wrong number and the Phase 9 row 8 break. That
is how the record should work.

## Findings

1. **R2.1's restatement (D301) is right, with one correction to how it is described.** An exact comparison across
   platforms tests floating point, not the feed; D260 already allows 1e-9 for that.

   But "exact on the same machine: M7–M9, alerts, episodes" adds nothing to "the outcome tables are identical": the
   same table goes through the same code. R2.1 rests on two things:
   - the feed's outcome table equals the simulation's, exactly, which holds on the Mac too;
   - the stored outputs match within 1e-9, with identical alerts and episodes.

   Accepted (D306), once the Mac's `check-reports outcome_feed` reproduces.

2. **Answering a whole request 503 for one `unavailable` applicant (D302) is accepted (D307).** O5 said "that
   applicant". For a one-applicant request, the online case, the two are the same; a partial 200 would give every
   client two kinds of answer. The owner can overrule.

3. **R3.2's pre-registered 9,291 was wrong; 9,295 is right (D303).** Accepted as recorded (D308). R3.5 passes only
   weakly on the record (S0 had no refusals); the planted-rejection test carries it.

4. **Pinning Phase 9's row 8 to `4637b8b` (D304) is accepted (D309).** It keeps the row's meaning: the serving code
   did not change during Phase 9. Phase 10's serving changes are judged by R3.1, not by a Phase 9 row.

5. **Defect: a refusal can become a 500.** If writing to the `rejected` table fails (a locked or full disk), the
   client that should get a 422 or 503 gets a 500 (checked). Logging a refusal must never change the answer. Fix in
   D310.

6. **Gap: an incomplete outcome feed hides a decaying model.** If the feed loses default events, observed defaults
   fall while expected defaults do not, so M7's O/E reads low and looks good. That is the direction that would mask
   S4's decay. `granted_matured_no_outcome` catches missing events only once a cohort is 12 months old. Nothing
   catches them earlier.

   The runbook must say so, and the feed owner's reconciliation must cover it: granted loans per cohort in the feed
   against the log. No new threshold in Phase 10. Fix in D310: runbook entry and `docs/limitations.md`.

7. **Checked, no action.**
   - The longest decision line in the stored JSON logs is 2,381 bytes. `bureau_status` adds 22, far under D165's
     4,096.
   - The monitor's readers ignore the new column and the new JSON line type.
   - The six merged branches are deleted; step 0 is closed.

## Decisions

| ID | Decision | Status |
| --- | --- | --- |
| D305 | **Steps 2 and 3 accepted**, conditional on the owner's Mac checks on `efe0c18` and R3.1's S0 image run (`data/models/phase10/container/S0/check.json` all identical; image under 1 GB) | Accepted (manager, 15 Dec) |
| D306 | **D301 accepted:** R2.1 is the feed's outcome table equal to the simulation's (exact) and the stored v2 outputs within 1e-9 with identical alerts and episodes (D260). Conditional on the Mac's `outcome_feed` reproducing | Accepted (manager, 15 Dec) |
| D307 | **D302 accepted,** including the per-request 503; the owner may overrule O5's reading | Accepted (manager, 15 Dec) |
| D308 | **D303 accepted:** R3.2's number is 9,295; R3.5 recorded as weak on the record | Accepted (manager, 15 Dec) |
| D309 | **D304 accepted:** row 8 reads Phase 9's merge commit | Accepted (manager, 15 Dec) |
| D310 | **Two fixes, step 4's first commit.** (a) `log_rejection` never changes the answer: a failure to write the row is logged as a warning and the original 4xx/503 is returned; a test with a failing `record_rejected`. (b) Feed completeness: a runbook entry under section 2 ("M7 trusts the feed"), and a line in `docs/limitations.md` when it is written (step 8): missing default events bias M7 low; `granted_matured_no_outcome` above 0 means M7 and M9 are not trusted for that cohort; the feed owner reconciles granted loans per cohort monthly | Accepted (manager, 15 Dec) |

## Step 4 brief (D284; R4.1–R4.3)

Three conditions, so that R4.1 can pass at all:

1. **`make retrain` wraps the code that made the champion; it does not reimplement it.** CatBoost C seed 42 came from
   `make fit-boost` (resumable, D100) and the bundle from `make bundle`. A new trainer would not reproduce the
   champion's PDs, and R4.1 would fail for the wrong reason.
2. **The gates are Phase 7's gate code on validation** (`policy.run`, the D119 table, D124's conventions), not new
   code. A candidate's policy comes from D128's rule on its own out-of-fold predictions. The test fold is never read.
3. **The real registry is untouched.** R4.3 runs on a copy of `data/models/mlflow.db` and its artefacts. Hash the real
   store and the `production` alias before and after, and record both hashes.

R4.1 runs on the Mac, the reference environment (D104). Budget the fit with D100's resumable chunks: the Mac's shell
stops long jobs.

**Done when:** R4.1–R4.3 are recorded, `make lint` and `make test` are green, and any new report reproduces.

## Instructions

**Owner, now.** Commit first: the image run refuses an uncommitted tree.

1. **Commit this review:**

   ```bash
   cd ~/Documents/Claude/Projects/ML_projects/credit-risk && source .venv-lock/bin/activate
   git add docs/50_manager_review_phase10_steps2_3.md docs/decision_log.md docs/decisions/0015-phase10-plan.md
   git commit -m "Phase 10 steps 2-3 review: accepted on the Mac checks and R3.1 (D305-D309); fixes before step 4 (D310)"
   git push
   ```

2. **Mac checks:**

   ```bash
   make lint
   make test        # expect 385 passed, 1 skipped
   make check-reports ARGS="feed_loss outcome_feed serving_parity monitoring_reference monitoring_S0 monitoring_S0_v2 monitoring_S3 incident_001"
   ```

3. **R3.1: S0 through the rebuilt image.** Use its own tag, not `make image`, which would move the `aa8cfa983572` tag
   off the Phase 9 record image:

   ```bash
   make image-bundle
   docker build -t credit-risk-service:p10-step3 .
   docker image ls credit-risk-service:p10-step3            # under 1 GB (D145)
   export CREDIT_RISK_API_KEY=<your key>
   COMMIT=$(git rev-parse HEAD) IMAGE=credit-risk-service:p10-step3 CONTAINER_ROOT=data/models/phase10/container \
     scripts/phase9_container_run.sh S0
   ```

4. **Send the manager:**
   - the `make test` summary line;
   - the `check-reports` lines;
   - the image size;
   - `data/models/phase10/container/S0/check.json`.

   If anything fails, send its output before changing anything.

**Engineer, next:**
- D310's two fixes, as one commit with a test.
- Then step 4 under the brief above.
- Send the commit, `make lint && make test`, R4.1–R4.3 and the new decision-log rows.

## Addendum — R3.1 on the Mac, 15 December 2026

The owner ran steps 2–4 of the instructions on commit `79fa583`. Results:

- `check-reports`: all eight reports reproduce, including `outcome_feed` (D306's condition) and `serving_parity`.
- The image `credit-risk-service:p10-step3` is 984 MB, under D145's 1 GB.
- S0 through the image (`data/models/phase10/container/S0`):
  - answers identical: decisions, routes, reasons and reviews, with PD within 1e-12;
  - both log forms identical;
  - p99 108.8 ms, against Phase 9's 106–111 ms.
- The image ran step 3's code: its log has the `rejected` table (0 rows, the harness's count too) and the
  `bureau_status` column.

**The run printed "monitors False". That was a defect in the run script, not a difference (D311).** The script names
the monitor output by stripping `data/models/phase9/` from the output folder. Under
`CONTAINER_ROOT=data/models/phase10/container` there was nothing to strip, so `make monitor` wrote to
`data/models/phase9/data/models/phase10/container/S0/v2`, and the comparison found no files.

I moved the outputs to `data/models/phase10/container/S0/v2` and ran the check's own `compare_monitors` against Phase
9's S0:

| Table | Rows | Only one side | Values differ | Largest difference | Pass |
| --- | ---: | ---: | ---: | ---: | --- |
| statistics | 13,103 | 0 | 5 | 1.7e-18 | yes |
| alerts | 52 | 0 | 0 | 0 | yes |
| performance | 4,564 | 0 | 138 | 2.3e-13 | yes |

The script now builds the name with `os.path.relpath`, so a folder outside Phase 9 lands where it should; Phase 9's
own path is unchanged, and `tests/test_phase9_run_script.py` passes.

**R3.1 passes.** `check.json` still reads FAIL because it was written before the fix. The owner reruns the script; it
skips scoring and reviews and rewrites the monitors and `check.json`. D305's conditions are then met, once the
`make test` line confirms 385 passed (it was not in the output sent).
