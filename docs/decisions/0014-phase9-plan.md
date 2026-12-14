# ADR 0014 — Phase 9 plan: monitor the served system from its own log

**Date:** 2026-12-09 · **Status:** Proposed (Claude as engineer, on the owner's instruction of 9 December to write the
Phase 9 plan, after the manager's brief `docs/33_manager_review_phase9_kickoff.md` and the owner's decisions D173–D175).
Written before any monitoring code exists and before any threshold is set; the scoping runs made while writing it are
listed in "What was run before this record", on validation applicants only. **Reviewed by the manager on 9 December
and accepted with amendments D190–D195** (end of this record; `docs/34_manager_review_phase9_plan.md`); D189 is closed
by D195. The amendments are written into the decisions below and listed at the end. ·
**Related:** D16, D23, D41, D53, D73, D92, D97, D98, D106, D110, D113, D123, D128, D132, D137, D138, D145, D147,
D148, D159, D165, D168, D172–D175, ADR 0013, `docs/32`, `docs/33`

## Context

Phase 8 left a served system that logs every decision with the model's 158 inputs, the reason-group contributions, the
audit block (age band, gender) and the server time (D147), in SQLite and as JSON lines (D165), plus a review endpoint
(D138). Phase 9 turns that log into monitoring: detect when the system stops working before the business would notice,
show an alert firing on a simulated shift, write a runbook and one incident (project plan, Phase 9).

The manager's brief sets eight conditions (C1–C8 of `docs/33`). The owner fixed the operating numbers (D175): a
simulated week is 2,000 applications; at most one false alert per quarter across all monitors; inputs kept until the
outcome is known plus 3 months; no AWS session. D173 set the latency target to 2 s.

The risk in this phase is not a broken model; it is **monitoring that looks convincing and is not**: alerts tuned on
the data they are then shown to catch, a fairness number that cannot be measured in production presented as if it
could, weekly statistics too noisy to mean anything, and a "simulated year" that hides that the data has no dates.
Three facts from scoping shape everything below:

1. **Weekly fairness is noise.** Under-25s are 4.0% of applicants, about 81 a week. The estimated age ratio among
   repayers has a weekly standard deviation of 0.041 around 0.806; its 1st percentile is 0.706. A weekly alert at the
   0.75 floor would fire on stable data about one week in ten.
2. **The policy's own limits sit inside the noise.** On validation the system declines 9.68% and reviews 5.14% (the
   5% capacity was a tuning target). Weekly standard deviations are 0.66 and 0.50 points, so "review share above 5%"
   would fire half the weeks.
3. **A reviewer's decline hides its own outcome.** A file the reviewer declines is never granted, so whether it would
   have defaulted is never seen. The catch rate cannot be counted directly; it has to be estimated (D183).

## Decisions

### D176 — What stays fixed; the test fold stays closed

- Nothing that decides changes: model, policy, reason groups, bundle, image, scorer (D132). `make serve-parity` stays
  green and the image digest stays `9516e7a99a36`. Monitoring code lives in `src/credit_risk/monitor/`, is never
  imported by `credit_risk.serve`, and adds nothing to `requirements-serve.txt` (C5, C8; D145 #5 held by only 16 MB).
- **The test fold stays closed.** `docs/33` C1 proposed replaying it. ADR 0013 D132, accepted, says the test fold "is
  not read again, not even for an engineering check", and D92 made it a single look. Replaying it would send its
  applicants' outcomes through new code that we are free to change afterwards, which is the leak D92 exists to prevent.
  The labelled streams therefore come from the **validation fold only**, split in two:

  | Half | Rows (about) | Use |
  |---|---|---|
  | A | 23,000 | Reference profile (D180), null distributions and thresholds (D184), the reviewer calibration factor (D183) |
  | B | 23,000 | Every labelled scenario (D186), including the stable one, so false-alarm rates are measured out of sample |

  The halves are drawn over whole persons with `split.PERSON_KEY` (D49), stratified on default, seed 42, and
  fingerprinted like `configs/split_manifest.json`. Kaggle's `application_test` (48,744, no outcomes) is the real
  shifted stream (D41). The training fold is read only for PSI bin edges (D180).
- C1 of `docs/33` is amended accordingly (D190).

### D177 — Simulated time

- A **week** is 2,000 applications (D175). Scenarios run 26 scoring weeks (52,000 applications); weeks are drawn with
  replacement from their source, seeded per scenario and week, so each applicant appears about twice in a half-B
  scenario.
- The service stamps real time; it cannot be told a simulated date. The harness carries the week in the request id:
  `p9/<scenario>/<week>/<seq>` (the schema accepts 1–128 characters). The monitor reads windows from the request id in
  replay mode and from `created_utc` ISO weeks in live mode; one switch, tested both ways.
- Outcomes and reviewer outcomes then arrive on the D178 schedule for 52 further weeks with no new scoring, so every
  cohort matures inside the run.
- Every report says in its first paragraph that the weeks are simulated and the dataset has no dates (C1).

### D178 — When outcomes arrive: a stated assumption (accepted under D195)

Home Credit's `TARGET` marks payment difficulties in the first instalments of the loan; the data has no dates and no
earlier signal for the loan being scored (C2). Phase 9 assumes:

| Months after the loan | 1 | 2 | 3 | 6 | 12 |
|---|---|---|---|---|---|
| Share of eventual defaults visible (central) | 30% | 55% | 70% | 90% | 100% |
| Share visible (slow, sensitivity) | 10% | 25% | 40% | 70% | 100% |

A repayment is confirmed only at 12 months. A month is 4.33 simulated weeks. A default's arrival week is drawn from the
schedule, seeded per applicant. **These numbers are invented to make the monitors run; nothing in the data supports
them.** M7–M9 report detection delays under both schedules; the central schedule gives the headline, the slow one the
sensitivity (D195).

### D179 — One reader for the log of record

- `monitor.log.read(path)` returns the same table from the SQLite file and from a JSON-lines file (D165), with
  features unpacked in the order of `configs/feature_manifest.json`. A test runs every monitor on both forms of one log
  and requires identical results (C5).
- The reader checks the model version against the bundle and refuses a mixed log. A field the monitors need and the
  log lacks is reported to the manager, not added to the scorer (C5).
- **Two gaps found while writing this record, reported, not fixed here:**
  1. *Rejected requests never reach the decision log.* A 413 or 422 (D148) is raised before `_score`, so the log
     cannot give an error rate. In replay the harness counts rejections itself; in live use the error rate would come
     from the access log or the load balancer. M1 says which source it used.
  2. *`server_ms` is per request, copied to every applicant in it* (up to 100, D148). Latency is therefore read only
     from one-applicant requests (D185).

### D180 — The reference profile

- Half A is sent through the API (in-process test client) into its own log; the reference is computed from that log
  with the D179 reader, the same path as production (the `docs/32` lesson; C5). `make monitor-reference`.
- **PSI bins:** numeric features, the training fold's deciles plus a missing bin; categorical features, the training
  levels holding at least 1% plus "other" and missing. Reference proportions come from half A's log.
- **Alerted features (M3):** the 20 with the largest mean |SHAP| of the served model on half A, computed once with the
  bundle's scorer; the other 138 are reported, not alerted.
- Everything goes in `configs/monitoring.yaml` with a fingerprint (SHA-256 of the settings, as `configs/phase7.yaml`).
  `make monitor` refuses a mismatch.

### D181 — The monitors

| # | Monitor | Statistic | Window | Alert when |
|---|---|---|---|---|
| M1 | Service health | p99 `server_ms` of one-applicant requests; reasonless declines and reviews (D159); out-of-contract share; rejected requests | Week | p99 > 2 s (D173), judged on the container run only (D194); any reasonless decision; the other two above their null threshold |
| M2 | Data quality | Missing rate of each of the 158 features, change from reference | Week | Above its null threshold |
| M3 | Input drift | PSI of the 20 alerted features (D180) | Week | Above its null threshold |
| M4 | Score drift | PSI of PD on reference deciles; mean PD | Week | Above its null threshold |
| M5 | Decision mix | Shares approved, reviewed, declined; PSI of the top reason among declines | Week, and rolling 4 weeks | A weekly change beyond its null range; rolling decline share above 10.5% (D14, D124); rolling review share above the null range of the frozen policy (capacity, D184) |
| M6 | Fairness | D182 | Rolling 13 weeks | D182 |
| M7 | Performance | Observed over expected defaults to date among granted loans, per cohort, overall and by segment (income type, age band, gender, thin file, contract type); AUC on matured cohorts | Monthly, by scoring cohort | The lower 95% bound of O/E above its null threshold |
| M8 | Reviewers | Estimated catch rate at the cutoff *ê* and false-decline rate *f̂* (D183), band and bureau-led routes separately | Matured reviewed cohorts | Band route: upper bound of *ê* below 7.5% (E3's break-even catch rate at the cutoff); lower bound of *f̂* above 10%. Bureau-led route: reported (D193) |
| M9 | Business KPI | Realised against expected profit per 1,000 applications, economics of `configs/economics.yaml` | Matured cohorts | Reported only; it follows from M7 under fixed economics, so alerting on it would count one fault twice |

Expected defaults to date for a cohort = Σ PD × the D178 share visible at the cohort's age. So M7 depends on the
schedule; if the schedule is wrong, M7 is biased, and the slow-schedule run shows by how much.

### D182 — Fairness in production (C3)

Three measures, all by gender and by age band, approval meaning "not declined at scoring" (approve or review), as
Phase 7 measured the gate:

1. **Plain approval ratio:** observable at once; reported, never compared with 0.8. On validation it is 0.758 for
   age, against a ratio among repayers of 0.800; the gap is risk, not treatment.
2. **Estimated ratio among repayers:** each applicant weighted by 1 − PD; the approval rate per group is
   Σ(1 − PD)·approved / Σ(1 − PD). Model-dependent, and labelled so. On all of validation it reads 0.805 against the
   true 0.800 for age, 0.962 against 0.967 for gender.
3. **Calibration by group** on granted loans as outcomes mature: M7's O/E by age band and gender (D106, D110).

Alerts run on 2, over a rolling 13-week window (about 26,000 applicants, about 1,050 under 25), when it falls below
the reference by more than its null threshold, or below the floor: 0.75 for age (D98) and 0.8 for gender (D73). Measure
1 is reported beside it; 3 confirms. On every labelled scenario the true ratio is known, and the report gives the
estimator's error against it.

### D183 — Reviewer outcomes (C4): what can be estimated, and when

- A reviewer's decline removes the outcome it would test. What can be seen: how many reviewed files were declined, and
  the defaults among the reviewed files that were granted.
- The policy's catch rate is risk-scaled (D123): a reviewed defaulter in file *i* is caught with probability *e*·*s*ᵢ,
  where *s*ᵢ is the frozen policy's scaling of that file (*s* = 1 at the cutoff). *e*, the catch rate at the cutoff, is
  the quantity E3's 7.5% break-even refers to, so it is what the estimator targets (D193).
- With PD calibrated in the review band, expected granted defaults are Σ *c*·PDᵢ·(1 − *e*·*s*ᵢ) whatever the
  false-decline rate, so **ê = (c·Σ PDᵢ − observed granted defaults) / (c·Σ PDᵢ·*s*ᵢ)**, and f̂ = (reviewer declines −
  ê·Σ *c*·PDᵢ·*s*ᵢ) / (N − *c*·Σ PDᵢ). Here *c* is the band's calibration factor from half A (on all of validation: 424
  observed against 399 expected, *c* = 1.06); without *c* the estimate is biased low.
- The estimator runs separately for the band route and the bureau-led route (D53; 273 of 2,370 reviewed files on
  validation), whose economics differ. M8 alerts on the band route only.
- Simulated reviewers catch each reviewed defaulter with probability *e*·*s*ᵢ and decline each reviewed repayer with
  probability *f*, through the real `/review` endpoint. Runs at *e* = 0, 0.3, 0.6 and *f* = 0, 0.1 show whether the
  estimator recovers what was set.
- The answer is a **timeline**: reviewed files needed for a 95% interval on *ê* narrow enough to tell 0.3 from 0 and
  from 0.6 (derived in step 4 on half A under this shape), then the wait for outcomes.

### D184 — Thresholds and the false-alert budget (C6)

- **Null distributions copy how scenarios are built (D191):** a two-level bootstrap from half A's log rows, which are
  fixed since the system is deterministic per applicant. First a pool the size of half B is drawn from half A with
  replacement; then the scenario's weeks are drawn from that pool exactly as D177 draws them from B; then they are
  compared with half A's reference. 10,000 such series. Rolling windows and cohorts are built from the same series;
  for M7 the D178 arrival is simulated on the pool's outcomes. A one-level null (weeks from A against A) leaves out
  the difference between two finite pools and is about half as wide for the 13-week age ratio (SD 0.0117 against
  0.0216); `reports/monitoring_thresholds.md` shows both for the 13-week age ratio, the 4-week decline share and PSI
  of PD.
- **Budget (D175):** at most one false alert per quarter. Weekly monitors (M1–M6) get a family-wise rate of 6% a
  week; monthly monitors (M7, M8) get 7% a month: 13 × 0.06 + 3 × 0.07 = 0.99 false alerts a quarter.
- **One threshold for many statistics:** each statistic is turned into its rank in its own null distribution, and the
  common rank level is set so that the *maximum* over all weekly statistics crosses it in 6% of null weeks (the same
  for monthly ones). This respects their correlation, which Bonferroni would not. Fixed absolute rules (p99 > 2 s, any
  reasonless decision, the 10.5% and 0.75 / 0.8 floors) are added on top and are not part of the budget: they are
  limits, not drift tests.
- Two levels: **alert** (the budget above; runbook action) and **warn** (a looser level, 25% a week; reported only).
- **Episodes (D192):** calibration is on the weekly exceedance probability; reports count episodes. An episode opens
  in the first week a statistic crosses its alert level and closes when it has been below it for two consecutive
  weeks. D175's budget is read in episodes; reports list both episodes and alert-weeks.
- Thresholds go into `configs/monitoring.yaml` with the reference, fingerprinted, **before** any scenario runs. A
  scenario never changes them. A change needs a new decision.

### D185 — The replay harness

- `make monitor-replay SCENARIO=<name>` builds raw records for each week (`credit_risk.serve.schema.from_tables`, as
  `make serve-check`). It sends them to the service with the D177 request ids and the audit block, then posts
  simulated reviewer outcomes to `/review` and writes the simulated outcomes to a separate file. Outcomes are never
  sent to the service; it has no place for them.
- Throughput: applicants go 100 per request (D148), except a **latency slice** of 100 per week sent one per request,
  which M1 reads.
- Targets: the in-process test client for development and CI (a 2-week smoke scenario); the Mac container for the
  record (step 8, the `docs/32` lesson). Answers are compared with the in-process ones, and must be identical, except
  latency: in-process runs report M1 latency as not applicable; it is judged only on the container (D194).
- **One scoring pass per scenario (D194).** Reviewer variants are posted through the real `/review` endpoint to a
  service started on a copy of S0's log, one copy per variant (the *e* = 0.3, *f* = 0 run is the original); the slow
  schedule is applied to the outcome file alone. About 260,000 scorings in all.
- Resumable by week. Logs go in `data/models/phase9/<scenario>/` (about 1 KB of features per row; about 250 MB per
  scenario).

### D186 — The scenarios

| # | Scenario | Built from | What changes |
|---|---|---|---|
| S0 | Stable | Half B | Nothing |
| S1 | Real shift | `application_test` | The population (D41) from week 1; no outcomes, so M7–M9 do not run |
| S2 | Young thin-file campaign | Half B, reweighted from week 5 | Under-25 share 4% → 12%, and within them the share with no bureau record doubled; the rest of the mix as before |
| S3 | Bureau feed lost | Half B | From week 9, the bureau and bureau-balance records of 30% of applicants are not sent |
| S4 | Silent decay | Half B | From week 9, in one segment (income type "Working": 51.7% of validation applicants, 9.45% default), enough repayers become defaulters in the simulated outcomes to raise the segment's default rate by half (about 5.2% of its repayers, to about 14.2%); inputs unchanged |

Reviewers in every labelled scenario: *e* = 0.3 at the cutoff with D123's scaling, *f* = 0, the planning values. S0's
log also takes reviewer variants *e* = 0 and 0.6 and *f* = 0.1, and S0 and S4 also run under the slow schedule, all
without rescoring (D194).

S2 replaces the brief's plain income-mix shift. A change in who arrives moves the age ratio only if it changes the
applicants *within* a band, so a pure income mix would test the wrong thing. S3 is the incident to write up.

### D187 — Expected results, written before any monitoring code (C7)

| # | Expected |
|---|---|
| 1 | **S0:** at most 4 false alert episodes in 26 weeks (budget: about 2 expected; D192); no fixed-rule alert; no M7 or M8 alert |
| 2 | **S1:** M3 alerts in week 1 on at least 5 of the 20 alerted features, among them the term and enquiry features D41 named; M4 alerts; M5's decline share falls about 1.3 points (batch scoring: 8.4% against 9.7%) and alerts as a change; M6 does not cross a floor |
| 3 | **S2:** M5 alerts within 2 weeks of week 5 (declines and reviews up); M6's estimated age ratio crosses its threshold within 13 weeks; the plain ratio moves further than the estimated one |
| 4 | **S3:** M2 alerts in week 9 on the bureau features; M5's review share rises (bureau-led declines go to review, D53) and the rolling capacity alert fires within 4 weeks; the size of the rise is not predicted (missing bureau history moves PD either way) |
| 5 | **S4:** M1–M6 behave as S0; M7 alerts on the segment 6–16 simulated weeks after week 9 under the central schedule, later under the slow one; overall M7 alerts later than the segment |
| 6 | **D182:** the estimated age ratio over each whole labelled scenario is within 0.01 of the true ratio |
| 7 | **D183:** ê recovers *e* (at the cutoff) within its interval at 0, 0.3 and 0.6 on the band route; **1,200 reviewed band files give a 95% half-width of 0.15 or less** (derived in step 4 under D123's scaling, *e* = 0.3, *c* re-drawn per replicate, D201; `reports/monitoring_thresholds.md`; written 9 December 2026, before any scenario ran; D193: the flat-rate figure of about 550 is withdrawn); at about 93 band files a simulated week that is about 13 weeks of reviews. Beyond about 2,000 files the half-width stops shrinking: the uncertainty of *c* sets the floor; the first evidence on D09 comes that many weeks after launch plus the outcome wait. **Added by the manager, 9 December 2026, before any scenario (D213):** on half B, ê reads about 0.1 above the *e* that was set, because *c* is 1.19 on half A and 1.06 on half B (D201); at S0's roughly 2,400 band files the interval is about ±0.15; the *e* = 0 variant reads about 0.12 (interval about −0.05 to 0.26) and M8 does not alert: with *c* from half A, its upper bound cannot fall below 0.075 |
| 8 | `serve-parity` unchanged; image digest `9516e7a99a36` unchanged; `make test` green |

### D188 — Outputs

- Code and tests: `src/credit_risk/monitor/` (`log`, `reference`, `stats`, `monitors`, `thresholds`, `fairness`,
  `reviewers`, `replay`, `report`); unit tests on known values, among them PSI with empty bins, missing values and
  unseen levels, the max-rank threshold on a constructed case, and the D182 and D183 estimators on hand-made logs.
- Make targets: `monitor-reference`, `monitor-thresholds`, `monitor-replay`, `monitor` (reports from a log).
- Reports: `reports/monitoring_thresholds.md` (null distributions, the false-alert check) and
  `reports/monitoring_<scenario>.md/.json` (each alert, the week it fired, the expected-results table against what
  happened). They are regenerated from the stored logs in `make check-reports`; the replays themselves are measured,
  not regenerated, like `serve-check`.
- `docs/runbook.md` (every alert: meaning, first checks, who decides, allowed actions); `docs/incident_001.md` (S3);
  a monitoring section in the model card; the Phase 9 report.
- **Evidently (D195):** one data-drift HTML for S1, pinned in its own `requirements-monitor.txt` and `.venv-monitor`,
  never in the image, the serving requirements or `make check-reports`, and marked "illustration — the numbers of
  record are in `reports/monitoring_S1.md`". Every number in the reports comes from our own code.

### D189 — Decisions for the owner and the manager (decided, D190 and D195)

| Decision | Who | Decided |
|---|---|---|
| Amend C1: the test fold stays closed (D176) | Manager | Amended (D190) |
| The D178 outcome schedule | Owner, delegated to the manager | As written; central for the headline, slow for sensitivity (D195) |
| Evidently HTML for S1 | Owner, delegated | In, under the D188 conditions (D195) |
| Runbook actions without the owner | Owner, delegated | Only pause scoring (HTTP 503) on a correctness failure: a reasonless decision, a model version that differs from the registry's `production`, a confirmed upstream feed loss. Rollback, routing a segment to review and any policy or threshold change need the owner; "send all to review" is rejected (about 20× review capacity) (D195) |

## The steps

| # | Step | Done when |
|---|---|---|
| 1 | This plan | Done: reviewed and amended (D190–D195) |
| 2 | Halves A/B; the log reader; the reference from half A through the API; feature importances; `make monitor-reference` | Both log forms give identical results (test); halves fingerprinted |
| 3 | Monitors M1–M9, D182 and D183 estimators, with unit tests | `make test` green |
| 4 | Two-level null distributions and thresholds on half A (D191); the D193 sample-size figure written into D187 #7; `configs/monitoring.yaml` frozen | Done: accepted (D211, `docs/37`) |
| 5 | Replay harness; the 2-week smoke scenario in-process and in CI | Done: accepted (D220, `docs/38`) |
| 6 | S0–S4 in-process on the VM, in two parts (D221): 6a hooks and the D187 judging rules committed first; 6b runs | Done: the record, 1 of 11 pass (D231, `docs/39`) |
| 6c | Corrections (torn reviews, M8 on matured cohorts, the three-level null) and the second reading under thresholds v2 (D229, D232–D234) | Done: v2 frozen (`559a1ada…`); second reading 2 of 11, post hoc (D243, `docs/40`) |
| 7 | Runbook against v2 (actions as D195; false-alert patterns and reading rules, D246–D247); incident write-up for S3 with impact numbers from stored data, including that the service cannot tell a lost bureau feed from no credit history; model card monitoring section | Done: runbook, incident 001, model card section (D254, `docs/41`) |
| 8a | Engineer: the container-comparison tool, the owner's run script and checklist, a dry run; D255 and D256 into the runbook (D257) | Done: accepted (D263, `docs/43`); 8b's reading fixed before the run (D264–D268) |
| 8b | Owner runs S0–S4 against the container on the Mac; the officer-page screenshot; row 8's checks | Done: identical to step 6 in all five scenarios (260,000 PDs bit-identical), p99 106–111 ms, row 8 pass (D270, `docs/44`); the officer screenshot closes it |
| 9 | Phase 9 report, model card section, README, closing review, pull request | Done: report `docs/45`, closing review `docs/46` (D275–D278); Phase 9 closes on the pull request's green `test` and `image` and the owner's Mac checks (D277) |

## What Phase 9 does not do

Change anything that decides (D132); read the test fold (D176); tune latency (D173; open item 34); retrain, run a
challenger, shadow-deploy or plan an A/B test (Phase 10); reject inference beyond the D182 and D183 estimators
(Phase 10); deploy to AWS (D175); add Prometheus or Grafana (C8: optional, not part of done).

## What was run before this record

On the owner's VM with the system Python, from the Phase 8 parity cache (`data/models/phase8/parity/`: the served
system's validation decisions) and `data/processed/split.parquet`; validation applicants only. Nothing was fitted,
no threshold set.

| Run | Result |
|---|---|
| Validation decision mix | Approve 85.18%, review 5.14%, decline 9.68% (2,370 reviewed: 2,097 band, 273 bureau-led) |
| Calibration | Mean PD 7.94% against 8.07% observed; review band Σ PD 399 against 424 defaults (*c* = 1.06) |
| D182 estimator, all of validation | Age: estimated 0.805, true 0.800, plain 0.758. Gender: 0.962, 0.967, 0.951 |
| 1,000 bootstrap weeks of 2,000 (full validation, so optimistic) | PSI of PD: mean 0.005, 99th percentile 0.011. Estimated age ratio: SD 0.041, 1st percentile 0.706. Decline share: SD 0.66 points, 99th percentile 11.1%. Review share: SD 0.50 points, 99th percentile 6.3% |
| D183 estimator, 500 draws, flat *e*, *c* from all of validation (in-sample, so optimistic) | SD of ê at *e* = 0.3: 0.186 (1 week of reviews), 0.089 (4), 0.050 (13), 0.036 (26); unbiased at *e* = 0, 0.3, 0.6 |
| Code reading | Rejected requests are not logged; `server_ms` is per request (D179) |

These runs are why D182 uses 13 weeks, D184 builds the capacity alert on the policy's own null range, and D183
corrects with *c*. Steps 2–4 redo all of them on half A alone; D187 is about half B and the scenarios, which have not
been run.

## Alternatives considered

| Question | Alternative | Why not |
|---|---|---|
| Labelled replay stream | The test fold (`docs/33` C1) | D132, D92: the single look stays single (D176) |
| Labelled replay stream | The training fold | The served model was fitted on it; its PDs are in-sample |
| Thresholds | PSI 0.1 / 0.25 per feature | Ignores sample size and 158 tests; at 2,000 a week the PD's null PSI is about 0.005, so 0.1 would miss real shifts while noisy features fire |
| Thresholds | Bonferroni | Statistics are correlated (one shift moves many); too conservative |
| Fairness alert | The plain approval ratio against 0.8 | It reads 0.758 on validation and would always fire; it measures risk as much as treatment |
| Fairness window | Weekly | SD 0.041; fires on noise about one week in ten |
| Catch rate | Count caught defaulters | A reviewer's decline hides the outcome (D183) |
| Catch rate | A flat rate over the band | E3's break-even is a rate at the cutoff and D123 scales it; a band average is a different quantity (D193) |
| Null distributions | Weeks from half A against half A | Leaves out the difference between two finite pools; half as wide as what S0 sees (D191) |
| Simulated time | Stamp the log with a simulated clock | Changes the scorer (D132); the request id carries it instead |
| Scoring path | Resample the reference log offline for scenarios | S1–S3 change inputs, which must pass through the service (`docs/32` lesson); resampling is used only for null distributions, where inputs are unchanged |
| Tooling | Evidently for all statistics | A new dependency deciding the numbers; our own code is tested on known values (C8) |

## Amendment — manager's review, 9 December 2026

`docs/34_manager_review_phase9_plan.md`. Accepted with amendments; the owner delegated D189 to the manager.

| ID | Amends | Change |
|---|---|---|
| D190 | D176, `docs/33` C1 | C1 amended: labelled streams from validation halves A and B; the test fold stays closed |
| D191 | D184 | Every null is a two-level bootstrap (a half-B-sized pool drawn from A, then weeks from the pool) so it copies how scenarios are built; the one-level null was too narrow (13-week age ratio SD 0.0117 against 0.0216 for B against A). The side-by-side goes in `reports/monitoring_thresholds.md` |
| D192 | D184, D187 #1 | Alerts counted as episodes (open on crossing, close after two weeks below); calibration stays on weekly exceedance; S0: at most 4 false alert episodes in 26 weeks |
| D193 | D181 M8, D183, D187 #7 | Simulated reviewers follow D123's risk scaling *s*ᵢ; ê = (c·ΣPDᵢ − observed granted defaults) / (c·ΣPDᵢ·*s*ᵢ) targets the catch rate at the cutoff; band and bureau-led routes separate; M8 alerts on the band against 7.5%; the 550-file figure withdrawn, re-derived in step 4 |
| D194 | D185, D186 | Five scoring passes (S0–S4); reviewer variants via a service on copies of S0's log; slow schedule offline; M1 latency judged only on the container run |
| D195 | D189 | Owner decisions taken by the manager: D178 schedule as written (central headline, slow sensitivity); Evidently HTML for S1 in, pinned in its own environment, never in the image or `check-reports`, labelled illustration; without the owner, only pause scoring (503) on a correctness failure (reasonless decision, version mismatch, confirmed feed loss); rollback, routing and policy changes need the owner |

Carried to Phase 10: a `bureau_status` request field (a lost bureau feed cannot be told from no credit history), and
logging rejected requests (D179 gap 1).

## Amendment — manager's review of step 4, 9 December 2026

`docs/37_manager_review_phase9_step4.md`. Step 4 accepted with D207–D210 (D211); thresholds frozen in
`configs/monitoring.yaml` (fingerprint `7053dd9a…`).

| ID | Amends | Change |
|---|---|---|
| D212 | D184 | M7's per-evaluation spread accepted as reported (mean 6.93%, worst 7.58% against 7%); not re-tuned per evaluation |
| D213 | D181 M8, D187 #7 | M8's break-even rule kept but unreachable while *c* comes from half A (upper bound of ê stays near 0.15 even when reviewers catch nobody); ê reads about 0.1 high on half B; both written into D187 #7 before S0 |
| D214 | — | Carried to Phase 10: a random review holdout to measure the band's *c* in production (a policy change; the owner's decision) |

## Amendment — manager's review of step 5, 10 December 2026

`docs/38_manager_review_phase9_step5.md`. Step 5 accepted with D215–D219 (D220).

| ID | Amends | Change |
|---|---|---|
| D221 | Step 6, D187 | Step 6 in two parts: 6a writes S1–S4 and the D187 judging rules as code and the owner commits them (the pre-registration); 6b runs and judges with the committed rules, unchanged |
| D222 | D186 | Scenario parameters fixed from half B: S2 under-25s 12% of each week from week 5, 53.2% of them thin-file; S3 bureau records of 30% of each week's applicants removed from week 9; S4 "Working" repayers become defaulters with p = 0.5·r/(1 − r) from week 9 cohorts (r = 9.54% on half B, p ≈ 5.27%); S1 from `application_test` without outcomes |
| D223 | D194 | Every scenario monitored with the harness's outcomes; S0 variants e0-f0, e0.6-f0, e0.3-f0.1; S0 and S4 under the slow schedule too; S1 score only |
| D224 | D185 | All step 6 logs kept until Phase 9 closes (about 3.6 GB, outside git) |
| D225 | D188 | Scenario reports rebuilt from the stored logs; in `make check-reports` if each rebuilds in under about 2 minutes |

## Amendment — manager's review of step 6, 10 December 2026

`docs/39_manager_review_phase9_step6.md`. Step 6 accepted as the record: 1 of 11 judgments pass, 9 fail, 1 open (D231).

| ID | Amends | Change |
|---|---|---|
| D232 | D191, D184 | Three-level null: A* drawn from half A at its own size, then the half-B-sized pool from A*, then the weeks. It adds the reference's own sampling noise, which D191 left out (S0's M7 readings fall from 2.0–3.0 to 1.1–2.1 standard deviations). Thresholds v2 fitted on half A by step 4's procedure, frozen in `configs/monitoring_v2.yaml`; v1 stays as the record |
| D233 | D181 M8 | M8 reads cohorts past the 52-week horizon only, as D181 says; earlier evaluations never alert |
| D234 | D188, D221 | Second reading under v2 and D233 on the stored logs, judged by the committed rules, beside the unchanged record and labelled post hoc |
| D235 | D184 | Fixed limits are business limits: their alerts are true readings, never false alerts |
| D236 | D186, D187 | Wrong predictions recorded as lessons (S2, S3, S4, S1's M4); fairness detection shown only by S1, without truth: a stated limitation |
| D237 | Steps | Step 6c before step 7; the runbook is written against v2 |

## Amendment — manager's review of step 6c, 10 December 2026

`docs/40_manager_review_phase9_step6c.md`. Step 6c accepted (D243): thresholds v2 frozen, second reading 2 of 11
pass (post hoc) beside the record's 1 of 11.

| ID | Amends | Change |
| --- | --- | --- |
| D244 | D242 | The four row-6 differences are one draw of half B; estimator bias is not established |
| D245 | D187, D221 | Each failed row is assigned one cause (monitoring defect fixed in 6c, wrong prediction, rule tighter than its noise, true reading). Row 1 had a pass probability of 0.72 on its own null. Later pre-registrations state each row's null pass probability before the commit |
| D246 | D181 M8, D193 | M8 readings below 1,200 matured band files are provisional in the runbook; the frozen rule is unchanged; a minimum-files rule goes to Phase 10 |
| D247 | Step 7 | Runbook against v2 with the known false-alert patterns; S3 incident numbers from stored data, no rescoring, in `make check-reports` |
| D248 | D188 | `make monitor` keeps v1 as default until Phase 9 closes; the runbook passes `--config v2` |

## Amendment — manager's review of step 7, 11 December 2026

`docs/41_manager_review_phase9_step7.md`. Step 7 accepted (D254).

| ID | Amends | Change |
| --- | --- | --- |
| D255 | D195 | A partial feed loss is never a reason to pause: the owner is told the same day, with the window and the decision ids; re-decision of the affected declines and reviews when the feed is back is the owner's choice. A pause on a feed loss stays only for a total loss (the no-bureau-record share near 100% for a day). Reasonless decisions and a version mismatch still pause. Decided by the manager on the owner's delegation, as D195 was |
| D256 | Runbook | The block rule and the false-alert patterns are labelled as set after the scenarios: guidance, not thresholds |
| D257 | Step 8 | Two parts: 8a (engineer: comparison tool, run script, owner checklist, dry run) and 8b (owner, on the Mac). Container logs in `data/models/phase9/container/<S>/`; step 6 logs never touched |

## Amendment — manager's review of step 8a, 11 December 2026

`docs/43_manager_review_phase9_step8a.md`. Step 8a accepted (D263); D258–D262 accepted, D260 and D262 amended.

| ID | Amends | Change |
| --- | --- | --- |
| D264 | D260 | 8b accepted per scenario only with inputs within 1e-12 and contributions within 1e-9; otherwise a finding to explain, never a rerun |
| D265 | D262 | A missing Phase 8 image is rebuilt and 8b runs on it; row 8 fails on the digest line with the new digest recorded |
| D266 | D258 | The 95% total-loss rule labelled as set after the scenarios (D256) |
| D267 | D257 | The step 6 logs hashed before and after 8b; any change stops 8b |
| D268 | Step 8b | S0 first and alone, then S1–S4 |

## Amendment — manager's review of step 8b, 14 December 2026

`docs/44_manager_review_phase9_step8b.md`. The container runs and D187 row 8 accepted (D270).

| ID | Amends | Change |
| --- | --- | --- |
| D269 | Step 8b | The run script decides "scored" from the plan and the log, not from `targets.parquet` (S1 has none) |
| D270 | Step 8b | Accepted; `monitoring_container` joins `make check-reports`; 8b closes with the officer screenshot |
| D271 | D187 | Row 8 pass: the record reads 2 of 11 pass, 9 fail, none open; the second reading 3 of 11, post hoc |
| D272 | Step 9 | The engineer's brief in `docs/44`; then the manager's closing review; then the owner's pull request |

## Amendment — Phase 9 closing review, 14 December 2026

`docs/46_phase9_closing_review.md`. Step 9 accepted (D275); D273 and D274 accepted.

| ID | Amends | Change |
| --- | --- | --- |
| D276 | `docs/45` | Headline worded "caught the faults that mattered, early"; S1's M4 listed as missed. Wording only |
| D277 | Step 9 | Phase 9 closes on the pull request's green `test` and `image` (CI runs on pull requests only) and the owner's Mac checks; merge commit; branch deleted |
| D278 | Phase 10 | Plan first (ADR 0015); every pre-registered expectation states its null pass probability before it is committed (D245) |
