# P01 Credit Default Risk — Manager review of Phase 9 step 8b, and the step 9 brief (14 December 2026)

*Reviewer: Claude as manager, on the owner's instruction. Reviewed: the owner's 8b run on the Mac (14 December, from
commit `79c5ce3`), the five `data/models/phase9/container/<S>/check.json`, `owner_checks.json`,
`reports/monitoring_container.md/.json` and the run output, against `docs/42` and `docs/43` (D263–D268).*

## Verdict

**The container runs and D187 row 8 are accepted (D270).** The served image gives exactly the step 6 answers in all
five scenarios. **One 8b item is still open:** the officer-page screenshot (`owner_checks.json`: `officer_screenshot:
null`). It is the owner's first action below. Step 8b closes when it is committed.

## The result

| Scenario | Decisions (missing / extra) | PD identical | Inputs, contributions differ | Reviews differ | Forms, torn | Monitors (largest difference) | p99 one-applicant (worst week, max) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| S0 | 52,000 (0 / 0) | 52,000 | 0, 0 | 0 of 2,580 | identical, none | 2.3e-13 | 111 ms (228, 264) |
| S1 | 52,000 (0 / 0) | 52,000 | 0, 0 | 0 of 0 | identical, none | 6.9e-18 | 110 ms (173, 305) |
| S2 | 52,000 (0 / 0) | 52,000 | 0, 0 | 0 of 2,673 | identical, none | 4.5e-13 | 107 ms (118, 167) |
| S3 | 52,000 (0 / 0) | 52,000 | 0, 0 | 0 of 2,627 | identical, none | 1.1e-13 | 106 ms (114, 177) |
| S4 | 52,000 (0 / 0) | 52,000 | 0, 0 | 0 of 2,564 | identical, none | 2.3e-13 | 108 ms (171, 189) |

- **Same answers (D260, D264):** every one of 260,000 PDs is bit-identical to step 6, and so is every logged input and
  contribution. D264's tolerances (1e-12, 1e-9) were not needed. The monitor differences are float summation order,
  far inside 1e-9.
- **Latency, D187 #1's container part (D194):** p99 of one-applicant requests is 106–111 ms per scenario and at most
  228 ms in any week, against D16's 2,000 ms (D173). One sequential client, no load; the 10-client figure stays Phase
  8's 727 ms.
- **D187 #8:**
  - Image digest unchanged: **pass**. The local image is `sha256:9516e7a99a36…`, and its repository digests include
    the ECR entry Phase 8 recorded, so it was not rebuilt (D265 not needed).
  - `make test`: **pass** (356 passed, 1 skipped).
  - Serving parity reproduces: **pass**.
- **The record (D267):** the ten step 6 log files hash identically before and after 8b, on the owner's Mac and in my
  own check.
- **Reproducibility:** `monitoring_container` is now in `make check-reports` (D270), and it reproduces on the VM.
- **Time:** S0 took 13 min 48 s; S2–S4 about 13 min each (scoring about 650 s at 4.8 requests a second, reviews
  about 2.5 min).

## What I checked myself

1. Each `check.json` against D264: inputs differ in 0 rows and contributions by 0.0 in all five scenarios.
2. The record checksums: all ten equal the `docs/43` table, today, after the runs.
3. `scripts/check_reports.py monitoring_container`: reproduces.
4. The run output: every scenario ends `pass` then `done`, and the review counts equal step 6's.

## Findings

1. **The 8a script stopped on S1 (D269, fixed on 14 December).** The script took `targets.parquet` as the sign that
   scoring had finished, and S1, which has no outcomes, never writes one. The fix decides from the plan and the log.
   - S1's three stops sent nothing: its check shows 0 extra requests and identical forms.
   - S0 ran on the original script. The fix changes only when scoring counts as finished, so S0 stands.
   - The fix was made in the working tree, because `scripts/` is outside the commit lock. It is committed with these
     results; its test is step 9's.
   - This was my miss as the 8a engineer, and my review missed it too. The dry run used a scenario with outcomes, and
     no test covered one without. Lesson for step 9: a run script gets a test for each kind of scenario it runs.
2. **The harness prints "original unchanged: None" in URL mode.** The before-and-after hash of the scored log is taken
   only in-process. The container check replaces it (reviews identical, forms identical, no torn rows), so this is
   cosmetic. The line should say "not checked in URL mode" (step 9, minor).
3. **A stray monitor table row is printed** after "monitors under thresholds v2" (`tail -2`). Cosmetic, step 9.

## How the record reads now (D271)

8b settles D187 row 8 as a **pass**. No other row is reread (`docs/43`): the container part of row 1 passes, but row 1
fails on its other parts, as recorded.

- **The record (v1):** 2 of 11 pass, 9 fail, none open.
- **The second reading (v2, post hoc, D234):** 3 of 11 pass, 8 fail.

The committed scenario reports are not edited: row 8 lives in `reports/monitoring_container.md`. The Phase 9 report
states both lines and cites both reports.

## Decisions

| ID | Decision | Status |
| --- | --- | --- |
| D269 | (Logged 14 Dec, section AF.) The run script decides "scored" from the plan and the log; committed with 8b; test in step 9 | Accepted (manager, 14 Dec) |
| D270 | **8b's container runs and D187 row 8 accepted.** `monitoring_container` joins `make check-reports`. Step 8b closes when the officer screenshot is committed | Accepted (manager, 14 Dec) |
| D271 | **The record after 8b:** row 8 pass; record 2 of 11 pass, 9 fail, none open; second reading 3 of 11, post hoc. No other row reread; committed scenario reports unchanged | Accepted (manager, 14 Dec) |
| D272 | **Step 9 scope:** the brief below. The closing review is the manager's, after the engineer's step 9; then the owner opens the pull request | Accepted (manager, 14 Dec) |

## Instructions for the owner

**1. The officer screenshot** (`docs/42`, "The officer-page screenshot"), on a separate container:

```bash
source .venv-lock/bin/activate
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
docker run -d --name crs-p9-officer -p 127.0.0.1:8001:8000 -e CREDIT_RISK_API_KEY -v crs-p9-officer:/data credit-risk-service:aa8cfa983572
CREDIT_RISK_URL=http://127.0.0.1:8001 make officer        # needs .venv-officer (make officer-env)
```

In the page:

1. Pick applicant **102590** from "Validation sample" and press **Score**. The decision should be **review**.
2. Record a reviewer outcome.
3. Take a screenshot showing the decision, its reasons and the review result.
4. Save it as `docs/img/officer_phase9.png`.

Then clean up:

```bash
docker rm -f crs-p9-officer && docker volume rm crs-p9-officer
```

**2. Record it and check the report:**

```bash
scripts/phase9_owner_checks.sh                 # reruns make test and serving parity; now records the screenshot
make monitor-container-check
make check-reports ARGS="monitoring_container"
```

**3. Commit and push:**

```bash
git add reports/monitoring_container.md reports/monitoring_container.json docs/img/officer_phase9.png \
  scripts/phase9_container_run.sh scripts/check_reports.py docs/decision_log.md \
  docs/44_manager_review_phase9_step8b.md docs/decisions/0014-phase9-plan.md
git commit -m "Phase 9 step 8b: S0-S4 through the container, identical to step 6; D187 row 8 pass; officer screenshot; run-script fix (D269-D272)"
git push
```

**4.** Give the engineer the step 9 prompt below.

## Step 9 prompt (for the engineer)

```text
Be the MLE. Do step 9 of ADR 0014 (docs/44, D272): close Phase 9 in writing. Then stop for the manager's closing
review. Do not open the pull request; that is the owner's, after the closing review.

MANAGER DECISIONS ALREADY TAKEN
- docs/43 (D263-D268) and docs/44 (D269-D272). Record D270-D272 in docs/decision_log.md (section AG) as "Accepted
  (manager, 14 Dec)"; D269 is in section AF. ADR 0014's step table and amendment are already updated.

WHAT TO WRITE
1. docs/45_phase9_report.md, the Phase 9 report. Lead with the limitation (D245, D253): live use has no outcome feed,
   so M7, the monitor that caught S4's decay, cannot run in production; production monitoring covers inputs, scores,
   decisions and fairness estimates, not model performance. Then:
   - the record: 2 of 11 pass, 9 fail, none open (D271), each failed row with its cause (D245);
   - the second reading: 3 of 11, post hoc (D234);
   - thresholds v1 and v2;
   - the incident;
   - the container result;
   - what Phase 10 inherits.
   Every number comes from a committed report; say which.
2. docs/model_card.md: add the 8b result and the record line to the monitoring section.
3. README.md: Phase 9 in the project summary; how to run the monitors, the runbook and the reports.
4. docs/35: the step 8b and step 9 sections. Its header says Phase 9 is complete pending the closing review.
5. A Phase 10 list in the report, from the open items: the outcome feed; re-deciding after a feed loss (D255); the
   upstream count for feed-loss confirmation; the D202 under-prediction near the cutoff; latency under load (item 34).

WHAT TO FIX (small, with tests)
- D269's test: the run script's completion check gives "complete" for a finished scenario with and without outcomes,
  and "not complete" for an empty folder, a missing request and a missing targets.parquet when outcomes exist.
- Item 50: open the step 6 logs read-only (SQLite `immutable=1`) wherever they are only read (monitor/log.py,
  monitor/reference.py). Every report in make check-reports must still reproduce, and the record checksums in docs/43
  must not change.
- The URL-mode review line says "original unchanged: not checked (URL mode)" instead of None. Drop the stray monitor
  table row from the run script's output.

HARD RULES
- Nothing that decides changes (D132): src/credit_risk/serve, configs/phase7.yaml, the bundle, the Dockerfile.
- No threshold, rule or scenario changes; v1, v2, expected.py and every existing report unchanged, except a report
  whose generator you touch, which must reproduce byte for byte.
- data/models/phase9/S0..S4 and data/models/phase9/container/ are never written. Check the docs/43 checksums at the
  end.
- The test fold stays closed (D176).
- Never stash, reset, check out or clean in the owner's working tree (D204).
- VM: ~/venv9, PYTHONPATH=src, 180 s per call; one log-wide job at a time (D230).
- Do not commit or push. Give the owner the commands.

DONE WHEN
- The report, model card, README and docs/35 are written.
- make lint clean; make test green on the VM, with the lock-file test left to the owner; make check-reports reproduces
  every report.
- The record checksums are unchanged.
- The decision log is updated.
Then stop for the manager's closing review (docs/46).
```
