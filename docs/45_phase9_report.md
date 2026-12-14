# P01 Credit Default Risk — Phase 9 report: monitoring

*14 December 2026. What Phase 9 set out to do, how it was done, what it found, and what it leaves for Phase 10. Plan:
ADR 0014 (D176–D195) and its amendments (D196–D272). Reviews: `docs/33`, `docs/34`, `docs/36`–`docs/41`, `docs/43`,
`docs/44`. How to run it: [`docs/runbook.md`](runbook.md). The S3 postmortem: [`docs/incident_001.md`](incident_001.md).*

*Every week in this report is simulated: the Home Credit data has no dates, so a "week" is 2,000 applications drawn as a
scenario says, and repayment outcomes arrive on an assumed schedule (D177, D178; condition C1 of `docs/33`). Nothing
that decides changed in Phase 9 (D132), and the test fold stayed closed (D176). Each number names the committed report
it comes from; all of them are rebuilt by `make check-reports`.*

## The limitation first

**Live use has no outcome feed, so the monitor that matters most for the model cannot run in production** (D253).
M7, observed against expected defaults by segment, is the monitor that caught the only real model failure in the
scenarios: S4's silent decay in one segment (`reports/monitoring_S4.md`). It needs repayment outcomes, and the service
receives none. The reviewer monitor M8 and the profit monitor M9 need them too. Until an outcome feed exists, production
monitoring covers:

- inputs: missing rates and drift;
- scores: PD drift;
- decisions: the decision mix and the decline cap;
- fairness, as estimates.

It does not cover model performance. Everything below about M7–M9 was measured with simulated outcomes on the D178
schedule.

## In one paragraph

Phase 9 built monitoring for the served system from its own decision log: nine monitors (M1–M9) with alert levels
fitted on validation half A for at most one false alert a quarter. It tested them on five 26-week scenarios drawn from
half B and Kaggle's unlabelled applications, judged against expectations written before any scenario ran.

- **The record, under the thresholds frozen before the runs, is 2 of 11 expectations met** (D271). The nine failures
  have four kinds of cause (D245), and some rows have two:
  - In two rows, defects in the monitoring itself, fixed in step 6c.
  - In four, predictions about the system that turned out wrong; the monitors reported correctly.
  - In three, rules tighter than their own noise.
  - In two, true readings of business limits, which the rules counted as failures.

  Re-read after the fix, post hoc, the record is 3 of 11 (D234).
- **The monitors caught the faults that mattered, early** (wording amended in the closing review, `docs/46`):
  - M2 caught the lost bureau feed in its first week, on exactly the bureau inputs.
  - M7 caught the segment's decay four simulated weeks after it began, on the right segment.
  - M3 caught Kaggle's shifted population in week 1. On the same applications, the 13-week age-ratio estimate
    crossed the age floor in weeks 18–21.
- **They missed the review-capacity alert**, which never fired, because the lost feed lowered reviews instead of raising
  them.
- **The served image, run on the Mac, gave exactly the in-process answers in all five scenarios:** 260,000 PDs
  bit-identical, p99 latency 106–111 ms against the 2 s target.

## How the phase ran

| Step | What happened | Record |
| --- | --- | --- |
| 0 | Owner decisions O1–O4: D16 raised to 2 s, AWS closed, weekly volume 2,000 | `8a04a96`, D173–D175 |
| Plan | ADR 0014: the test fold stays closed; half A for reference and thresholds, half B for the scenarios; expected results D187 written before any monitoring code | D176–D195, `docs/34` |
| 2 | Halves A and B by person; one log reader for both log forms; half A through the API as the reference | `757182c`, `monitoring_reference`, D196–D204 |
| 3 | M1–M9 as statistics; the D182 fairness and D183 reviewer estimators | `a377d6b`, D205–D206 |
| 4 | Two-level nulls on half A; thresholds v1 frozen (`7053dd9a…`); D187 #7's sample-size figure | `a006bcc`, `monitoring_thresholds`, D207–D214 |
| 5 | The replay harness and a 2-week smoke run, in-process and over HTTP | `4a553c0`, D215–D225 |
| 6a | Scenario hooks and D187's judging rules committed before any run (pre-registered commit `4a8b44d`) | `4a8b44d`, D226–D228 |
| 6b | S0–S4 run and judged: the record, 1 of 11 (row 8 open) | `0ef801b`, `monitoring_S0`…`S4`, D229–D237 |
| 6c | Torn reviews refused; M8 on matured cohorts; thresholds v2 on a three-level null (`559a1ada…`); the second reading | `0d26920`, `monitoring_thresholds_v2`, `monitoring_S*_v2`, D238–D248 |
| 7 | Runbook against v2; incident 001 from stored data; model card section | `2431390`, `incident_001`, D249–D257 |
| 8a, 8b | The container comparison, then S0–S4 through the served image on the Mac; row 8's checks; the officer screenshot | `79c5ce3`, `8518ec9`, `monitoring_container`, D258–D272 |
| 9 | This report, the model card, README; read-only reading of stored logs (item 50); the run script's test (D269) | this commit |

## What is monitored

From the decision log alone (`docs/runbook.md`; ADR 0014's monitor table; levels in `configs/monitoring_v2.yaml`):

| Monitor | Watches | Alerts |
| --- | --- | --- |
| M1 | Service health: p99 latency of one-applicant requests, reasonless decisions, out-of-contract inputs, rejected requests | Fixed limits: p99 above 2 s (container only, D194), any reasonless decision, out-of-contract share above 1% |
| M2 | Missing rate of each of 158 inputs, change from half A | Budget levels |
| M3 | PSI of the 20 most important inputs (the other 138 reported) | Budget levels |
| M4 | PSI of PD and the mean PD | Budget levels |
| M5 | Decision shares, top-reason PSI, 4-week review share | Budget levels; fixed decline cap 10.5% over 4 weeks |
| M6 | 13-week estimated approval ratios among repayers, by age band and gender (D182) | Budget levels; fixed floors 0.75 (age) and 0.8 (gender) |
| M7 | Observed over expected defaults, overall and by segment, per monthly evaluation | Lower 95% bound of O/E, a level per segment and evaluation |
| M8 | The reviewers' catch rate *ê* and false-decline rate *f̂* on matured cohorts (D183, D233) | *ê*'s upper bound below 0.075; *f̂*'s lower bound above 0.10 |
| M9 | Realised against expected profit | Reported only |

## Thresholds v1 and v2

Both were fitted on validation half A only and validated on fresh simulated series never used to set a level. The
budget is one false alert per 13 weeks across all monitors (D175).

| | v1 (the record) | v2 (step 6c) |
| --- | --- | --- |
| Config, fingerprint | `configs/monitoring.yaml`, `7053dd9a…` | `configs/monitoring_v2.yaml`, `559a1ada…` |
| Null | Two-level: weeks drawn from half A | Three-level: A* drawn from half A, then a half-B-sized pool from A*, then the weeks (D232) |
| Weeks with any alert, weeks 13–26 | 5.94% on its own null | 5.59% (v1's levels on the same series: 11.13%) |
| False alerts per 13 weeks, all monitors | 0.89 on its own null | 0.86 (v1's levels on the same series: 1.74) |
| M7 evaluations with any alert (mean) | 6.93% | 6.96% (v1's levels: 21.78%) |
| M8 | Every cohort | Matured cohorts only (D233) |

Sources: `reports/monitoring_thresholds.md`, validation table; `reports/monitoring_thresholds_v2.md`, validation table.

**Why v2 exists:**
- v1's null treated half A as the population. It drew weeks from half A against half A's own reference, so it left out
  the sampling difference between half A and any other sample of the same population.
- On a null that includes that difference, v1's levels raise 1.74 false alerts a quarter, not 0.89. S0, the stable
  scenario on half B, showed exactly this: 9 M7 alerts in the record (`reports/monitoring_S0.md`).
- v2 was fitted after seeing S0, so S0 cannot test it (D234). The runbook and `make monitor --config v2` use it; `make
  monitor` keeps v1 as its default until Phase 9 closes, so the record rebuilds unchanged (D248).

## The record: 2 of 11

D187's expectations were written before any monitoring code, and judged by rules committed before any scenario ran
(`4a8b44d`). Rows 1–5 test one scenario each, row 6 four scenarios, row 7 the S0 reviewer variants, and row 8 the
service (`reports/monitoring_S0.md` … `S4.md`; row 8: `reports/monitoring_container.md`).

| Row | Expected | Record (v1) | What happened | Cause (D245) |
| --- | --- | --- | --- | --- |
| 1 (S0) | At most 4 false episodes; no fixed-rule, M7 or M8 alert | **FAIL** | 2 episodes; the decline cap crossed in weeks 16–18; 9 M7 alerts | M7 part: a monitoring defect (v1's null), fixed in v2 (2 M7 alerts). As written, a pass probability of 0.72 even on its own null: a rule tighter than its noise (`docs/40`). The decline cap: a true reading (D235) |
| 2 (S1) | M3 alerts in week 1 (≥ 5 inputs, the term among them); M4 alerts; the decline share falls and alerts; no fairness floor crossed | **FAIL** | M3 alerted on 15 inputs, the term among them; no M4 alert in week 1; the decline share ran 0.91 points below the reference on average, without a change alert; the age floor crossed in weeks 18–21 | Wrong prediction (M4, the decline alert); true reading (the age floor) |
| 3 (S2) | M5 alerts within 2 weeks of week 5, declines and reviews up; the age ratio alert within 13 weeks | **FAIL** | M5 alerted in week 5 or 6 on declines (+1.04 points in weeks 5–6 against weeks 1–4); reviews fell 0.91 points; the estimated age ratio moved 0.003 and never alerted | Wrong prediction: the campaign did not move the within-band ratio |
| 4 (S3) | M2 alerts in week 9 on bureau inputs; reviews rise; the capacity alert fires within 4 weeks | **FAIL** | M2 alerted in week 9 on 9 bureau inputs and nothing else; reviews fell 0.21 points; no capacity alert | Wrong prediction (reviews): the bureau-led review route emptied (`docs/incident_001.md`) |
| 5 (S4) | M1–M6 as S0; M7 on the Working segment 6–16 weeks after week 9; overall M7 later | **FAIL** | Segment caught at evaluation 13, 4 weeks after the change (earlier than predicted); overall at 17; 5 weekly episodes against S0's 2 | Wrong prediction (timing); weekly part: a rule tighter than its noise (S4's episodes are a 2.2% tail under v2, `docs/40`) |
| 6 (S0, S2, S3, S4) | The estimated age ratio within 0.01 of the true one | **pass in S3 only** | Estimated minus true: +0.0163, +0.0146, +0.0058, +0.0100 | Rule tighter than its noise: the tolerance is about 1.1 SD of the estimator's own sampling noise (`reports/monitoring_S0_v2.md`, row 6 context); bias not established (D244) |
| 7 (S0) | *ê* covers *e* at 0, 0.3, 0.6; no M8 alert | **FAIL** | Coverage held in all four variants; one M8 alert at an immature evaluation | Monitoring defect, fixed in v2 (M8 on matured cohorts, D233) |
| 8 (all) | Serving parity unchanged; image digest `9516e7a99a36`; `make test` green | **pass** | All three, on the Mac (`reports/monitoring_container.md`) | — |

**The record: 2 of 11 pass, 9 fail, none open** (D271). In D245's causes:

| Cause | Rows |
| --- | --- |
| Monitoring defects, fixed in 6c | 1 (M7 part), 7 |
| Wrong predictions | 2 (M4 and the decline-change alert), 3, 4 (reviews), 5 (timing) |
| Rules tighter than their own noise | 1 (as written), 5 (weekly part), 6 (three scenarios) |
| True readings, counted as failures by the rule | 1 (the decline cap), 2 (the age floor) |

Some rows have more than one cause. **Lesson (D245):** every later pre-registered expectation about a stable or partly
stable system states its pass probability under the null before it is committed. A row below 90% is rewritten or
labelled a coin-flip.

## The second reading: 3 of 11, post hoc

The same stored logs, the monitors rerun under v2 and judged by the same committed rules (`reports/monitoring_S0_v2.md`
… `S4_v2.md`). Row 7 passes: the immature M8 alert is gone. Row 1 still fails on the decline cap. Rows 2–6 change only
in their counts. With row 8: **3 of 11, post hoc** (D234, D271). It is not a test: S0 motivated v2.

## What the monitors caught and missed

| Scenario | Fault | Caught | Source |
| --- | --- | --- | --- |
| S1 | Kaggle's unlabelled applications, a real population shift | M3 in week 1 on 15 of 20 inputs; the age floor crossed in weeks 18–21 | `monitoring_S1.md` |
| S2 | A young thin-file campaign | M5 on declines in week 5 or 6; fairness unmoved, so nothing to catch | `monitoring_S2.md` |
| S3 | Bureau records lost for 30% from week 9 | M2 in week 9 on 9 bureau inputs and no other; the decline cap in weeks 9–12 and 21–24 | `monitoring_S3.md`, `incident_001.md` |
| S4 | The Working segment's default rate up by half from week 9, inputs unchanged | M7 on the segment at evaluation 13 (33 under the slow outcome schedule); overall at 17 (21 under v2) | `monitoring_S4.md`, `monitoring_S4_v2.md` |

**Missed:**
- The review-capacity alert never fired: in S3, reviews fell instead of rising.
- S1's score shift was small: PSI of PD about 0.01 in weeks 1–3. M4 alerted only in weeks 7 and 10, not in week 1 as
  D187 #2 predicted (`monitoring_S1.md`, timeline).
- No scenario stressed fairness on labelled data enough to test the fairness alert there (D236).

## Incident 001: the lost bureau feed (S3)

From `reports/incident_001.md`, rebuilt from the stored logs without rescoring:

- **Scale:** from week 9, 10,800 applications (30%, 600 a week) reached the service without bureau records; 9,291 of
  them had records to lose.
- **Detection:** M2 alerted in week 9 on 9 bureau inputs.
- **Decisions:** 595 of the 9,291 got a different decision (6.40%). Declines rose from 8.91% to 10.31% of them; mean PD
  rose from 0.0755 to 0.0803.
- **Outcomes:** 222 applicants were newly declined, 168 of them repayers; 172 were newly approved, 34 of them
  defaults.
- **Cost:** at the model's own full-record PD, −0.564 per 1,000 of principal on the affected applications. On their
  actual outcomes, +0.141 per 1,000 (95% interval −1.071 to +1.307): not distinguishable from zero. Over the whole
  book from week 9: +0.037 per 1,000.
- **Root cause:** the service cannot tell a lost feed from an applicant with no credit history.
- **What changed because of it (D255):** a partial feed loss never pauses scoring; the owner is told the same day,
  with the decision ids, and decides on re-deciding them when the feed is back. A total loss, at least 95% of a day's
  decisions with no bureau record, still pauses (D258, set after the scenarios).

The postmortem: [`docs/incident_001.md`](incident_001.md).

## The container run (step 8b)

The owner ran S0–S4 through the served image `credit-risk-service:aa8cfa983572` on the Mac (Darwin arm64, 2 workers),
from commit `79c5ce3`, with step 6's request plans (`reports/monitoring_container.md`):

| Check | Result |
| --- | --- |
| Decisions | 52,000 per scenario, none missing or extra |
| PD | 260,000 of 260,000 bit-identical to the in-process runs |
| Inputs, contributions, decisions, routes, reasons, reviews | Identical in every scenario (D264's tolerances not needed) |
| Both log forms | Identical; no torn request or review |
| Monitors under v2 | Identical, apart from float summation order (at most 4.5e-13) |
| p99, one-applicant requests | 106–111 ms per scenario; worst week 228 ms; limit 2,000 ms. One sequential client; the 10-client figure stays Phase 8's |
| D187 #8 | Image digest `9516e7a99a36` (the ECR digest Phase 8 recorded); `make test` 356 passed, 1 skipped; serving parity reproduces |
| The record | The ten step 6 log files hash identically before and after (D267, `docs/43`) |

The officer page scored applicant 102590 through a separate container as **review**, PD 11.7%, with four reasons, and
recorded a reviewer's outcome (`docs/img/officer_phase9.png`). The S0 log has the same decision, PD and reasons for
that applicant.

## What Phase 9 changed

**Code and outputs:**
- **New code:** `src/credit_risk/monitor/` (log reader, reference, monitors, nulls, thresholds v1 and v2, replay
  harness, scenarios, judging rules, reports, incident, container comparison).
- **Docs:** `docs/runbook.md`, `docs/incident_001.md`, the model card's monitoring section.
- **Reports:** 15 new reports in `make check-reports`: the reference, thresholds v1 and v2, the record (S0–S4), the
  second reading (S0–S4 v2), the incident and the container run.
- **Changed in the service and the decision policy:** nothing (D132).

**In step 9:**
- Stored logs are read with SQLite's `immutable=1` wherever they are only read (`monitor.log.read(…, immutable=True)`;
  item 50). The reader writes nothing, not even the `-shm` file, and refuses a log whose WAL still holds rows.
- The run script's completion check has a test (D269).
- Two output fixes: the run script prints the alert counts instead of a stray monitor table row, and the review line
  reads "n/a" where the reviews go into the scored log itself.

## What Phase 10 inherits

**Must have before monitoring is trusted in production:**

1. **An outcome feed**, so M7–M9 can run live (D253). Until it exists, the model's performance is not monitored.
2. **Re-deciding after a feed loss** (D255): a way to rescore the affected decision ids with full records once the
   feed is back, and to decide whether those applicants are contacted. Today it would be by hand from the log.
3. **An upstream record count for feed-loss confirmation** (incident action item 2). Without it the runbook cannot
   confirm a feed loss, only escalate one. Also from D253: a `bureau_status` request field, so a lost feed and a thin
   file differ in the request; BUR_NO_RECORD's share as a feed-health alert; and a pause switch that answers 503.
4. **The under-prediction near the cutoff** (D202): on validation the served model predicts 15.9% where 18.4% default,
   in PD (0.14, 0.18]. It explains the reviewers' *c* above 1, and goes with the challenger's recalibration.
5. **Latency under load** (open item 34): the 2 s target is met on AWS under 10 clients only by 0.42 s, and the
   four-fold gap between AWS and the Mac is unexplained.

**Also carried:**
- A random review holdout to measure *c* in production (D214, owner's decision).
- A minimum number of matured files before M8 can alert (D246).
- A fairness scenario on labelled data that actually moves the within-band ratio (D236).
- Logging rejected requests.
- The pre-registration lesson of D245.
- The Evidently drift page for S1 that D195 included was never built. It was an illustration outside every record
  (D188); Phase 10 builds it or drops it.

## Reproducing Phase 9

```bash
# a scenario through the service, into a scratch folder (never into data/models/phase9/S0..S4, the record)
make monitor-replay SCENARIO=S0 ARGS="--out data/models/phase9/_checks/S0"
# the monitors on a stored log, outputs to a scratch name (the stored log is only read, immutable=1)
make monitor ARGS="--log data/models/phase9/S0/decisions.sqlite --name _checks/S0_v2 --outcomes scenario --config v2"
make monitor-report SCENARIO=S0 ARGS="--version v2"   # a scenario's report from its stored log and outputs
make check-reports ARGS="monitoring_reference monitoring_thresholds monitoring_thresholds_v2 monitoring_S0 monitoring_S0_v2 incident_001 monitoring_container"
```

The scenario logs (about 430 MB each) and the null series stay outside git under `data/models/phase9/` (D224). The
reports rebuild from them.
