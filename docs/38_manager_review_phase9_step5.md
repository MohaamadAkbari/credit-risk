# P01 Credit Default Risk — Manager's review of Phase 9 step 5, and the brief for step 6

*10 December 2026. Manager. Reviewed: the uncommitted step 5 work on `feature/phase9-monitoring` (HEAD `a006bcc`):
`src/credit_risk/monitor/{scenarios,replay,client,selfcheck,run,thresholds,reference}.py`,
`tests/test_monitor_replay.py`, the CI step, `docs/35` (step 5), `reports/monitoring_thresholds.md`, D215–D219. Checked
again on the smoke log (`data/models/phase9/smoke/`) and on half B's composition. No scenario was run.*

## Verdict

**Step 5 is accepted, and D215–D219 are accepted (D220). Step 6 starts once the owner has committed steps 4 and 5
(see Owner). It runs in two parts with a commit between them (D221).** The harness does what ADR 0014 asked, and the
checks are the right ones: the log matches the plan, both log forms agree, every answer equals the served system's, a
rerun and a resume are identical, a review variant leaves the original alone, and the HTTP path gives the same log as
in-process. The two bugs the smoke run caught matter. A leftover batch of one would have polluted M1's latency (D217).
Outcome draws seeded by the output name would have mixed the reviewer effect with arrival noise in exactly the
comparison D187 #7 depends on (D216). Both were found by checking, not by luck.

## What I checked

1. **The reviewers do what they claim.** I rebuilt the simulated reviewer outcomes for the planning variant: they
   equal the 205 outcomes in the log, one for one. Among the 38 reviewed defaulters, 7 were declined against 10.4
   expected (0.3 × Σ s_i, mean s 0.92), a z of about −1.2: noise. Reviews by route: 183 band, 22 bureau-led.
2. **Repeats are separate applications.** An applicant can be drawn up to 4 times in two weeks. Each draw is its own
   decision with its own outcome arrival and its own reviewer draw. They share the person's eventual outcome (TARGET),
   because one person's risk does not change between applications. This is the right reading of D177, and the nulls
   (D191) were built the same way.
3. **CI runs without data.** The self-check needs only committed files (`configs/serving.yaml`, `serving_limits.json`,
   `feature_manifest.json`, `monitoring_reference.json`, `scripts/synthetic_bundle.py`), all tracked. The pytest run
   repeats the self-check. That is cheap, so both stay.
4. **What step 6 needs from half B and `application_test`.** Measured, before any scenario:

   | Quantity | Value | Used by |
   |---|---|---|
   | Under-25 share of half B | 4.09% | S2 (to 12%) |
   | Thin-file share among under-25s in half B | 26.6% | S2 (doubled to 53.2%) |
   | "Working" share of half B; its default rate | 52.0%; 9.54% | S4 (raised by half: 14.31%) |
   | `application_test` rows; overlap with training ids | 48,744; 0 | S1 |

## Findings

1. **The rejected-request path has never run.** Both the smoke run and the self-check had 0 rejections. The sidecar,
   its resume rule and M1's rejected share are untested on a real 422. Step 6a adds a test with a toy records hook that
   makes one request invalid.
2. **D187's rows are predictions, not yet measurements.** "M5 alerts within 2 weeks of week 5", "the plain ratio moves
   further than the estimated one", "M7 alerts on the segment 6–16 weeks after week 9": each leaves a choice open.
   Which statistic, which window, measured from which week, and what counts as a pass. If those choices are made after
   the scenarios run, the judge can be bent to the result. They must be written as code and committed before any
   scenario runs (D221). This is the same discipline as the frozen thresholds, applied to the expected results.
3. **The step 6 scenario parameters are fixed here, from half B,** so the engineer does not choose them after seeing
   anything (D222).
4. **Disk.** All step 6 logs and the variant copies come to about 3.6 GB. Keep them until Phase 9 closes: the
   scenario reports are rebuilt from them (D224). They are not in git.
5. **Housekeeping.** Steps 4 and 5 are still uncommitted, and the Mac `check-reports` run that `docs/37` asked for
   before step 6 has not been reported. Both are now preconditions. The project's copy of `docs/decision_log.md` is
   still the step 3 version (a tool limit); the repository is the master copy.

## Decisions

| ID | Decision | Status |
|---|---|---|
| D220 | **Phase 9 step 5 accepted; D215–D219 accepted** | Accepted (manager, 10 Dec) |
| D221 | **Step 6 in two parts.** 6a builds S1–S4 as hooks, writes the D187 judging rules as code (`monitor/expected.py`) and the scenario report, and tests them on synthetic logs and the smoke log; no scenario runs. The owner commits 6a, and that commit is the pre-registration. 6b runs S0–S4 and the variants and judges them with the committed rules, unchanged. A rule found wrong in 6b is reported, not edited; a fix needs a new decision, and the report shows both readings | Accepted (manager, 10 Dec) |
| D222 | **Scenario parameters (half B):** S2 from week 5 reweights the draw so under-25s are 12% of the week and 53.2% of them thin-file (twice 26.6%), every other applicant keeping its relative weight. S3 from week 9 removes the `bureau` and `bureau_balance` records of 30% of each week's applicants, chosen by the records draw. S4 from week 9 cohorts turns each "Working" repayer's decision into a default with probability p = 0.5·r/(1 − r), where r is half B's Working default rate measured by the code (9.54% gives p ≈ 5.27%, rate ≈ 14.31%); each decision draws separately, and reviewers see the changed outcomes. S1 draws with replacement from `application_test`, with the audit block built as `serve.batch.monitoring_columns` builds it; no outcomes, no reviews | Accepted (manager, 10 Dec) |
| D223 | **Runs and outcomes in 6b.** Every scenario is monitored with `--outcomes scenario`. S0 also gets reviewer variants e0-f0, e0.6-f0 and e0.3-f0.1 (D194). S0 and S4 are also monitored under `--schedule slow`, with no rescoring. S1 runs the score phase only | Accepted (manager, 10 Dec) |
| D224 | **Retention:** keep every step 6 log and variant copy until Phase 9 closes, outside git (about 3.6 GB); the owner's backup of `data/models/` covers `phase9/` | Accepted (manager, 10 Dec) |
| D225 | **Scenario reports** `reports/monitoring_<scenario>.md/.json` (D188) are rebuilt from the stored logs and monitor outputs. They go into `make check-reports` if each rebuilds in under about 2 minutes; otherwise they are measured, and that is stated in the report | Accepted (manager, 10 Dec) |

## Step 6 — the scenarios (engineer)

The prompt for the engineer follows.

```text
Be the MLE. Do step 6 of ADR 0014 in two parts (docs/38, D221). Part 6a now; then stop for the owner's commit.
Part 6b only after the owner gives you the commit hash of 6a. Do not start step 7.

MANAGER DECISIONS ALREADY TAKEN
- docs/38: step 5 accepted; D215-D219 accepted (D220); D221-D225. Record them in docs/decision_log.md (section AA)
  as "Accepted (manager, 10 Dec)" and mark D215-D219 accepted.

HARD RULES (both parts)
- The test fold stays closed (D176). Scenarios read half B or application_test only; half A only through the frozen
  reference and thresholds.
- Nothing that decides changes (D132): no edit under src/credit_risk/serve, configs/phase7.yaml, the bundle, the
  Dockerfile. configs/monitoring.yaml (7053dd9a...) and configs/monitoring_reference.json (57c4fa36...) stay
  byte-identical. No threshold changes, ever, in this step.
- The scenario parameters are D222's. Do not tune them.
- Never stash, reset, check out or clean in the owner's working tree (D204).
- VM: ~/venv9, PYTHONPATH=src, 180 s per shell call; make runs resumable and do them in chunks (--time-budget 150).
- Do not commit or push. Give the owner the commands.

PART 6a — build and pre-register (no scenario runs)
1. Scenario hooks (monitor/scenarios.py), with the numbers of D222:
   - S1: source application_test (a source class in replay.py: raw records with read_interim(...,
     application_table="application_test"), and the audit block as serve.batch.monitoring_columns builds it). No
     outcomes, no review phase.
   - S2: a select hook reweighting from week 5.
   - S3: a records hook from week 9.
   - S4: an outcomes hook from week 9 cohorts; p computed in code from half B's Working default rate.
   Each with unit tests on synthetic data: S2 hits 12% and 53.2% within sampling error over many draws and leaves the
   other weights proportional; S3 removes bureau records for about 30% of a week's applicants and nothing before
   week 9; S4 raises the segment's rate by half in expectation and changes nothing else; S1 refuses train/validation
   ids. Record the scenario settings in replay.json as now (describe()).
2. The D187 judging rules (monitor/expected.py). One function per D187 row, from the monitor outputs (statistics,
   alerts, episodes, performance) and the logs, returning {row, expected, observed, pass, how}. Write down every
   choice the row leaves open. In particular:
   - #1: every alert in S0 is false; count episodes from alerts.parquet (kind "budget"); also no fixed-rule alert,
     and no M7 or M8 alert;
   - #2: M3 alerts in week 1 on at least 5 of the 20 alerted features, CREDIT_TERM among them; the enquiry features
     and NAME_CONTRACT_TYPE judged on reported PSI at the warn level (D203); M4 alerts in week 1; the change in the
     M5 decline share, its sign and its alert; M6 crosses neither floor;
   - #3: M5 alerts in weeks 5-6; M6's estimated age ratio crosses its alert level by week 17 (5 + 12); "the plain ratio
     moves further than the estimated one" as the change of each 13-week ratio from the window ending in week 4 to
     the window ending in week 17;
   - #4: M2 alerts in week 9 on the bureau inputs (say which); M5's 4-week review share alert by week 12;
   - #5: M1-M6 episodes in S4 no more than S0's + 2; M7 on the Working segment alerts at an evaluation 6-16 weeks
     after week 9 (say which evaluation counts), under the central schedule, later under the slow one; the overall
     M7 later than the segment;
   - #6: the estimated age ratio over the whole scenario within 0.01 of the true ratio among repayers (S0, S2, S3,
     S4);
   - #7: ê's interval covers e at e = 0, 0.3 and 0.6 on the band, and the D213 expectations (e = 0 reads about 0.12,
     no M8 alert);
   - #8: serve-parity unchanged, image digest unchanged, make test green (the last two from the owner's Mac in
     step 8).
   Test each function on constructed monitor outputs where the answer is known, pass and fail.
3. Scenario report (monitor/report.py, `make monitor-report SCENARIO=...`): reports/monitoring_<scenario>.md/.json
   with the scenario settings and fingerprint of the frozen config, the alert timeline (week x monitor), the episodes,
   M7/M8 at each evaluation, the fairness estimator against the truth, and its D187 rows from expected.py. The first
   paragraph says the weeks are simulated and the data has no dates (C1). Time its rebuild on the smoke log, and add
   it to check-reports under D225's rule.
4. Rejected path (docs/38 finding 1): a test where a toy records hook makes one request invalid. The service answers
   422, the request is in rejected.jsonl, a resume does not resend it, and M1's rejected_share is non-zero that week.
5. Docs: docs/35 (step 6a section with every choice of task 2 listed); decision log section AA and new decisions from
   D226; open item 45. Lint and tests green; check-reports reproduces. Save the docs to the project.
   STOP. Give the owner the commit commands for 6a. Do not run any scenario.

PART 6b — run and judge (after the owner's 6a commit)
6. Check that HEAD is the owner's 6a commit and that the working tree has no change under src/credit_risk/monitor,
   configs or tests. Refuse to run otherwise. Record the hash in every scenario report.
7. Run, in this order, each resumable in chunks:
   - S0, then its variants e0-f0, e0.6-f0, e0.3-f0.1;
   - S1 (score only);
   - S2, S3, S4.
   Monitor each with --outcomes scenario (S1 without outcomes), and S0 and S4 also with --schedule slow (D223).
8. Reports for S0-S4 (make monitor-report), and a summary table of all D187 rows in docs/35. A row that fails is
   reported as failed, with what happened. Do not change a rule, a threshold or a scenario to make it pass (D221).
9. Smoke plumbing check on the full runs: both log forms identical for every scenario; every S0 answer equal to the
   served system's (as check c of step 5).
10. Docs: docs/35 step 6b section (results, failures, surprises, runtime, disk); decision log; open item 46; README's
    make targets if listed. Save the docs to the project.

DONE WHEN
- 6a: hooks, expected.py, report.py and their tests in the owner's commit, with no scenario run before it.
- 6b: S0-S4 and the variants run from that commit; the reports exist and (under D225) reproduce; every D187 row
  judged by the committed rules; make test and make lint green; the frozen configs byte-identical; nothing under
  src/credit_risk/serve changed.
Then stop for the manager's review.
```

## Owner

Before step 6a starts:

1. Run on the Mac, in `.venv-lock`:
   `make test && make lint && make check-reports ARGS="monitoring_reference monitoring_thresholds" && python -m credit_risk.monitor.selfcheck`.
   Report the result; `check-reports` was asked for in `docs/37`.
2. Commit steps 4 and 5 (the commands at the end of the step 5 hand-over, plus this review:
   `docs/38_manager_review_phase9_step5.md`) and push.
3. After 6a, commit it and give the engineer the commit hash. That commit is the pre-registration of every D187
   measurement.
