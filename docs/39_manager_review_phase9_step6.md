# P01 Credit Default Risk — Manager's review of Phase 9 step 6, and the brief for step 6c

*10 December 2026. Manager. Reviewed: commit `0ef801b` (step 6b) and `4a8b44d` (step 6a, the pre-registration),
`reports/monitoring_S0.md` … `S4.md`, `docs/35` (steps 6a and 6b), D226–D230, and the stored null series of step 4.
Checked again: the M7 null against S0's readings, M8's early evaluations, the review-tear account.*

## Verdict

**Step 6 is accepted as the record (D231): 1 of 11 judgments pass, 9 fail, 1 is open.** The run was done the way a
pre-registered test should be. The rules were committed before anything ran, every replay was locked to that commit,
nothing was tuned after a result was seen, and every failure is reported with what actually happened. A monitoring
phase that passed everything on the first try would have taught us less. These failures are the most useful result
of Phase 9 so far, and they stay failures.

They do not all mean the same thing, and the runbook cannot be written until they are sorted. Two are defects in the
monitoring itself and must be fixed before step 7. The rest are wrong predictions to record as lessons. The fixes go
into a corrective step 6c. Its results are a second reading, labelled as such, next to the record, never in place of it.

## What I checked

1. **The engineer's main diagnosis holds.** The two-level null (D191) draws a half-B-sized pool from half A, so its
   centre is half A's own sample value. A real half B is centred on the population value, which differs from A's by
   A's sampling noise. The null leaves that noise out. Against the stored null series, S0's M7 readings:

   | Segment | Evaluation | Null median O/E | Null SD | S0 O/E | z, as fitted | z, with A's noise (×√2) |
   |---|---|---|---|---|---|---|
   | Thin-file | 9 | 0.933 | 0.174 | 1.452 | 3.0 | 2.1 |
   | Thin-file | 25 | 0.926 | 0.098 | 1.188 | 2.7 | 1.9 |
   | Men | 25 | 1.104 | 0.072 | 1.283 | 2.5 | 1.7 |
   | Under-25s | 25 | 0.878 | 0.170 | 1.360 | 2.8 | 2.0 |
   | Under-25s | 53 | 0.880 | 0.151 | 1.248 | 2.4 | 1.7 |

   With A's noise counted, the readings sit within about 2 standard deviations. Across 36 segments and 20 evaluations,
   that is ordinary. The thresholds were too tight by a factor of about √2 on exactly the slow, small-count statistics
   where it matters (M7, the 13-week ratios, the 4-week shares).
2. **M8 alerted on data it should not have read.** In S0 (e = 0.3), the week-5 evaluation gives ê = −0.56 [−1.48, 0.12]
   from 461 files, almost none matured. D181 says M8 reads matured reviewed cohorts; `alerts.evaluate_monthly` applies
   its rules at every evaluation. The one M8 alert (e0-f0, week 5) is an artefact of that.
3. **The decline-cap alerts are true readings.** Half B declines 9.93% against half A's 9.42%, under a 10% cap judged
   at 10.5% (D124). A 4-week window above 10.5% on half B is the policy running near its limit, not noise. D187 #1's
   "no fixed-rule alert" was a wrong prediction about a limit, not a false alarm.
4. **The review tears were handled correctly.** Both torn S2 folders were set aside, not repaired. The rerun
   reproduced the first S2's alerts and performance exactly, so the scoring is deterministic at full scale. The tears
   were possible because the harness checks decision lines and not review lines (D229).

## Findings, sorted

| # | Finding | Kind | Action |
|---|---|---|---|
| 1 | The null omits the reference's own sampling noise | **Defect** (D191, a manager decision) | Fix in 6c (D232) |
| 2 | M8 judged on immature cohorts | **Defect** (code against D181) | Fix in 6c (D233) |
| 3 | Torn reviews go undetected | **Defect** (harness) | Fix in 6c (D229) |
| 4 | Decline cap crossed on stable half B | True reading of a limit | Runbook (D235) |
| 5 | S4 detected 4 weeks after the change, faster than predicted | Wrong prediction (conservative) | Record (D236) |
| 6 | S2 barely moves the age ratio | Wrong premise: the frozen policy treats young thin-file applicants about as it treats young applicants with a bureau record | Record; limitation (D236) |
| 7 | S3: the review share falls, it does not rise | Wrong premise about D53's route | Record; incident lesson (D236) |
| 8 | S1 crosses the age floor (0.745–0.750, weeks 18–21); M4 late | True readings on the real shifted population | Runbook (D235) |
| 9 | Fairness estimator +0.010 to +0.016 on half B | Prediction too tight, part of it noise in the truth | Quantify in 6c, record |

Finding 1 is mine. I accepted D191 as the fix for the one-level null, and it fixed half the problem. The correction
below is derived from sampling theory alone and fitted on half A alone. It is motivated by S0, so **S0 cannot test it**:
the second reading will say so.

## Decisions

| ID | Decision | Status |
|---|---|---|
| D231 | **Step 6 accepted as the record:** 1 of 11 pass, 9 fail, 1 open (row 8, step 8). The v1 reports stay committed and in `check-reports` unchanged. D226–D228 accepted; D229 and D230 accepted | Accepted (manager, 10 Dec) |
| D232 | **D191 amended: a three-level null.** Each null series first draws A* (23,064 rows with replacement from half A: the population as half A might have been), then the half-B-sized pool from A*, then the weeks from the pool. Everything is compared with half A's fixed reference, as in production. Thresholds v2 are fitted by step 4's procedure, unchanged (same budget, families, floors, calibration weeks), on half A only, validated on fresh three-level series, and frozen in a **new file** `configs/monitoring_v2.yaml`. `configs/monitoring.yaml` (v1) stays as the record. No setting may be chosen by looking at S0–S4 | Accepted (manager, 10 Dec) |
| D233 | **M8 reads matured cohorts only (D181 as written):** its interval and its alert rules use reviewed band files from cohorts at least 52 weeks (the D178 horizon) old at the evaluation. Earlier evaluations show "not yet matured", never an alert. Applies to the v2 reading | Accepted (manager, 10 Dec) |
| D234 | **The second reading:** `make monitor` with v2 and D233 on the stored logs (no rescoring), judged by the committed `expected.py` unchanged. Each scenario report shows the v1 reading (the record, pre-registered) and the v2 reading (post hoc, not a test) side by side, and the summary says so in words | Accepted (manager, 10 Dec) |
| D235 | **Fixed limits are limits, not drift tests.** Alerts on the decline cap, the fairness floors, latency and reasonless decisions are true readings, never "false alerts". The runbook treats them as business events. S0's cap crossings show the policy runs near its cap on half B; S1's floor crossing is a real reading on a shifted population, and the owner decides the response (D195) | Accepted (manager, 10 Dec) |
| D236 | **Wrong predictions are recorded as lessons, not re-tested in Phase 9:** S4 is detected faster than predicted; S2 does not stress fairness (with a frozen policy, the ratio among repayers moves with composition only where approval rates differ, and they barely do); S3's lost feed shows only in M2; S1's PD shift is too small for M4 in week 1. Fairness detection is shown only by S1, which has no truth. The Phase 9 report and model card state this limitation. A fairness scenario that changes treatment needs a policy change: Phase 10 | Accepted (manager, 10 Dec) |
| D237 | **Step 6c before step 7:** D229, D233, D232 and D234, then step 7's runbook is written against v2, the thresholds the system will run with, with v1's failures as the reason they changed | Accepted (manager, 10 Dec) |

## Step 6c — the corrections and the second reading (engineer)

The prompt for the engineer follows.

```text
Be the MLE. Do step 6c of ADR 0014 (docs/39, D229, D232-D234). Then stop for the manager's review.
Do not start step 7.

MANAGER DECISIONS ALREADY TAKEN
- docs/39: step 6 accepted as the record (D231); D226-D230 accepted; D232-D237. Record them in
  docs/decision_log.md (section AC) as "Accepted (manager, 10 Dec)" and mark D226-D230 accepted.

HARD RULES
- The record stays: configs/monitoring.yaml (v1, 7053dd9a...), the v1 monitor outputs, and the six committed reports
  are not changed. `make check-reports` must still reproduce every existing report, the v1 reading included.
- No rescoring. The stored scenario logs are read only; no replay runs in this step.
- v2 is fitted on half A only, by step 4's procedure with only the D232 change. Do not look at S0-S4 to choose
  anything. If a v2 setting seems to need a choice, stop and ask.
- Nothing that decides changes (D132): src/credit_risk/serve, configs/phase7.yaml, the bundle, the Dockerfile.
- Never stash, reset, check out or clean in the owner's working tree (D204).
- VM: ~/venv9, PYTHONPATH=src, 180 s per call; resumable chunks. One log-wide job at a time (D230).
- Do not commit or push. Give the owner the commands.

TASKS
1. D229: the harness detects torn reviews. check_forms and the review phase compare review lines between SQLite and
   JSON lines and refuse a difference, with the recovery instruction (rerun the scenario). Test: a review line removed
   from the JSON lines is refused. Run the check on every stored log (S0-S4 and the variants); all must pass.
2. D233: M8 on matured cohorts only. In performance/alerts, M8's interval and rules use reviewed band files from
   cohorts at least 52 weeks old at the evaluation; earlier evaluations report "not matured" and never alert. Tests:
   an immature cohort cannot alert; a matured one can. Keep the v1 code path available, so the v1 reading still
   rebuilds unchanged (check-reports proves it).
3. D232: the three-level null. In nulls.series_rows, draw A* (len(half A) rows with replacement), then the pool from
   A*, then the weeks; c draws for M8 follow the same A* (D201). Generate fresh fit, validation and one-level series
   into data/models/phase9/nulls_v2/ (resumable, about 25 minutes). Fit v2 with step 4's code and settings, unchanged
   except the null. Write configs/monitoring_v2.yaml (its own fingerprint) and reports/monitoring_thresholds_v2.md/.json:
   - the v1/v2 spread table for the same statistics as step 4 (13-week age ratio, 4-week decline share, PSI of PD),
     plus the M7 O/E spread for the three segments in docs/39;
   - validation on fresh v2 series (the same checks as step 4);
   - the per-family table;
   - the D193 figure recomputed under v2 (do not edit D187 #7; report it).
   Add monitoring_thresholds_v2 to check-reports.
4. D234: the second reading. `make monitor` gains --config (default v1, so existing commands are unchanged) and writes
   v2 outputs to <scenario>/v2/ (and <scenario>/v2/slow, S0/<variant>/v2). Run it for every stored log and the slow
   schedules. Then extend report.py so each scenario report keeps its v1 section byte-identical and adds a "second
   reading (v2, post hoc, not a test)" section with the D187 rows judged by the same committed expected.py on the v2
   outputs, and a one-line comparison per row. Because the v1 part must not change, write the v2 section to
   reports/monitoring_<scenario>_v2.md/.json if keeping the v1 file byte-identical is not possible otherwise; add
   them to check-reports.
5. Row 6 context (finding 9): report the sampling SD of the true age ratio among repayers for a 26-week half-B
   scenario (bootstrap over applicants in the S0 log), so the 0.01 tolerance can be read against it. Report only.
6. Tests for 1-4; lint; make test; check-reports for every report (v1 unchanged, v2 new).
7. Docs: docs/35 step 6c section (what changed, the v1/v2 spreads, v2 validation, the second reading row by row with
   the v1 result beside it, the row-6 SD); decision log (section AC, new decisions from D238, open item 47). Save the
   docs to the project.

DONE WHEN
- torn reviews are refused, and every stored log passes;
- M8 never alerts on an immature cohort (test), and the v1 reading still rebuilds unchanged;
- configs/monitoring_v2.yaml is frozen with its validation report, fitted on half A only;
- every scenario has its second reading next to the unchanged record;
- make test and make lint are green; check-reports reproduces everything.
Then stop for the manager's review.
```

## Owner

- Nothing needed from you before step 6c, except committing this review with the next batch.
- For your awareness: the record says 1 of 11. That is the honest number, and the Phase 9 report will lead with it,
  followed by why, what was fixed, and the second reading.
