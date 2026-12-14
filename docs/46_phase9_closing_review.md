# P01 Credit Default Risk — Phase 9 closing review (14 December 2026)

*Reviewer: Claude as manager, on the owner's instruction. Reviewed: the engineer's step 9 (commit `295aaa0`:
`docs/45_phase9_report.md`; the model card, README, runbook and `docs/35`; `monitor.log`'s immutable reads and the
callers; `tests/test_phase9_run_script.py`; decision log section AG, D273–D274), against my brief in `docs/44` (D272),
and Phase 9 as a whole against ADR 0014.*

## Verdict

**Step 9 is accepted (D275), and Phase 9 is closed (D277), subject to the pull request's checks.** Every "done when"
of `docs/44` is met:

- The report, model card, README and `docs/35` are written. The report leads with the missing outcome feed, as
  D245 and D253 require.
- Lint is clean, and 309 tests pass on the VM.
- All 15 Phase 9 reports reproduce.
- The record checksums are unchanged.
- The decision log is updated.

D273 (immutable reads of stored logs, refusing a non-empty WAL) is accepted as written. D274 (the Evidently page) is
accepted: it goes to Phase 10, where the owner decides whether to build it or drop it.

The step's best work was a catch nobody asked for. The runbook's own replay example, `--name S3/v2`, would have
rewritten S3's stored outputs, and the first draft of the report and README repeated it. The engineer found it and
fixed all three. That command would have broken D257 the first time anyone followed the runbook.

## What I checked myself

1. **The commit is what was tested.** `295aaa0` is pushed, and the working tree equals it apart from my edit to
   `docs/45` below.
2. **The pull request will merge cleanly.** The merge base with `origin/main` is `693bd25`, and `origin/main` has the
   same content as `693bd25`. Its 11 extra commits are the Phase 3 and 5 merges (#7, #8) and a CI edit, with no net
   change (D174). The merge result is the branch's tree.
3. **CI has not run on this branch.** `.github/workflows/ci.yml` runs on pull requests and on pushes to `main` only,
   and the GitHub API shows no runs for `feature/phase9-monitoring`. ADR 0014's step 9 condition, `test` and `image`
   green, is therefore judged on the pull request (D277).
4. **The report's numbers.** I rechecked the thresholds table, the record rows, the incident figures and the container
   table against their reports, and they agree. One headline claimed more than the evidence shows (finding 1).
5. **S1's score monitor.** M4 alerted in S1 only in weeks 7 and 10. PSI of PD was about 0.01 in weeks 1–3
   (`data/models/phase9/S1/alerts.parquet`, `statistics.parquet`; the timeline in `reports/monitoring_S1.md`). The
   shift reached the inputs (M3: 15 of 20 in week 1) but barely moved the score: a wrong prediction, as recorded, not a
   hidden failure.

## Findings

1. **"The monitors caught every real fault they were built for" was too strong.**
   - The fairness alert was never tested on labelled data (D236).
   - The capacity alert never fired.
   - M4 did not alert in week 1 of S1, as predicted.

   I amended the headline to "caught the faults that mattered, early", with the three catches (M2, M7, M3) as bullets,
   and added S1's M4 to the "Missed" list. The edit is marked as the closing review's in the report. It is a wording
   change; no number changed.
2. **The runbook's latency entry was stale.** M1's p99 entry still said "Step 8 runs the container". I replaced it
   with 8b's result: 106–111 ms per scenario, worst week 228 ms, one client. Beside it are Phase 8's 10-client figures
   (727 ms on the Mac, 1,581 ms on AWS). `tests/test_runbook.py` still passes.
3. **The project's copies of the model card and runbook were behind the repository.** I updated them with this review.
   The decision log and `docs/35` are over the project tool's size limit; the repository copies are the master.
4. **What Phase 9 established, in one place for the pull request:**
   - The served system can be watched from its own log.
   - The thresholds hold their false-alert budget once the reference sample's own noise is counted.
   - The container gives exactly the in-process answers.
   - A lost feed and a decaying segment are caught early.

   **What it did not establish:**
   - Anything about live performance: there is no outcome feed.
   - Anything about real calendar drift: the weeks are simulated.
   - Whether the fairness alert works on labelled data.

## How Phase 9 ran

**What went well:**
- Expected results were written and judging rules committed before any scenario ran.
- The record was never rewritten: 1 of 11, then 2 of 11 when row 8 was settled, with the post hoc second reading kept
  beside it.
- Every number is rebuilt by `make check-reports`.

**What went badly was mostly mine as reviewer:**
- I accepted rules whose pass probability on a working system nobody had computed. Row 1 was a 72% bet (D245).
- I missed the run script's S1 gap in 8a (D269).

D245's lesson goes into Phase 10's plan as a condition (D278).

## Decisions

| ID | Decision | Status |
| --- | --- | --- |
| D275 | **Step 9 accepted.** D273 accepted as written; D274 accepted (Evidently to Phase 10, the owner decides) | Accepted (manager, 14 Dec) |
| D276 | **The report's headline amended by the manager:** "caught the faults that mattered, early"; S1's M4 added to "Missed". Wording only | Accepted (manager, 14 Dec) |
| D277 | **Phase 9 closed** once the pull request's `test` and `image` jobs are green and the owner's Mac checks pass. The record stands at 2 of 11 with D245's causes, the second reading at 3 of 11 post hoc. Merge with a merge commit (as #6); then delete the branch | Accepted (manager, 14 Dec) |
| D278 | **Phase 10 starts plan first** (ADR 0015, reviewed before any code), from `docs/45`'s inheritance list. Condition: every pre-registered expected result about a stable or partly stable system states its pass probability under the null before it is committed, and a row below 90% is rewritten or labelled a coin-flip (D245) | Accepted (manager, 14 Dec) |

## Instructions for the owner

**1. Checks on the Mac, from `295aaa0` plus this review:**

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
make lint
make test                     # expect 365 passed, 1 skipped (the VM's 309 plus what it cannot run)
make check-reports ARGS="monitoring_reference monitoring_thresholds monitoring_thresholds_v2 \
  monitoring_S0 monitoring_S1 monitoring_S2 monitoring_S3 monitoring_S4 \
  monitoring_S0_v2 monitoring_S1_v2 monitoring_S2_v2 monitoring_S3_v2 monitoring_S4_v2 \
  incident_001 monitoring_container serving_parity"
```

Every report should print "reproduces". If one does not, stop and send the output.

**2. Commit this review and push:**

```bash
git add docs/46_phase9_closing_review.md docs/45_phase9_report.md docs/runbook.md docs/decisions/0014-phase9-plan.md docs/decision_log.md
git commit -m "Phase 9 closing review: step 9 accepted (D275); report headline amended (D276); Phase 9 closed on green CI (D277); Phase 10 plan-first (D278)"
git push
```

**3. Open the pull request** from `feature/phase9-monitoring` into `main`, titled "Phase 9: monitoring", with the
description below. Wait for `test` and `image` to go green. If either fails, send me the log before changing
anything.

**4. Merge with a merge commit**, as #6. Then:
- delete the remote branch;
- update your local `main` (`git checkout main && git pull`);
- tell me when it's done.

Phase 10 then starts with its plan.

### Pull request description

```markdown
Phase 9: monitoring for the served credit decision system (ADR 0014, D172–D278).

**What it adds**
- `src/credit_risk/monitor/`: nine monitors (M1–M9) computed from the service's own decision log, alert thresholds
  fitted on validation half A (v1, the record; v2, the runbook's), a replay harness and five simulated scenarios.
- `docs/runbook.md` (every alert: first checks, who decides, allowed actions), `docs/incident_001.md` (a lost bureau
  feed, as a postmortem), and the model card's monitoring section.
- 15 reports in `make check-reports`, all rebuilt from stored logs.

**What it found** ([Phase 9 report](docs/45_phase9_report.md))
- The record, judged by rules committed before any run: **2 of 11** expectations met. Each failure has a stated
  cause: monitoring defects (fixed), wrong predictions, rules tighter than their own noise, and true business-limit
  readings. Re-read under the corrected thresholds, post hoc: 3 of 11.
- Caught: a lost bureau feed in its first week, decay in one segment 4 simulated weeks after it began, and a real
  population shift in week 1.
- The served image gave the in-process answers exactly in all five scenarios: 260,000 PDs bit-identical, p99
  106–111 ms against the 2 s target.

**Limits**
- Live use has no outcome feed, so model performance (M7–M9) is not monitored in production.
- The weeks are simulated: the data has no dates.

**Unchanged:** the model, the decision policy, the serving code and the image (D132). The test fold stayed closed (D176).
```
