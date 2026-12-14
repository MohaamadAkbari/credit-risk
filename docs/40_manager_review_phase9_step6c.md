# P01 Credit Default Risk — Manager review of Phase 9 step 6c (10 December 2026)

*Reviewer: Claude as manager, on the owner's instruction. Reviewed: the engineer's step 6c (`docs/35`, step 6c;
decision log section AC, D238–D242; `reports/monitoring_thresholds_v2.md`, `reports/monitoring_S0_v2.md` …
`S4_v2.md`), against my brief in `docs/39`. Uncommitted at review time, on top of `48f2cd5`.*

## Verdict

**Step 6c is accepted (D243).** Every "done when" of `docs/39` is met. The record (v1: config `7053dd9a…`, its
outputs, the six step 6 reports) is byte-identical, and `expected.py` has no change since the pre-registered commit
`4a8b44d`. Thresholds v2 (`559a1ada…`) were fitted on half A only, through step 4's half-A guard, with step 4's code
and settings; the null is the only change. The second reading reads **2 of 11 pass, 8 fail, 1 open**, post hoc. The
record stays **1 of 11** and leads the Phase 9 report.

D238–D240 accepted as written. D241 accepted. D242 accepted with one correction (below).

## What I checked myself

1. **The rules were not touched.** `git diff 4a8b44d -- src/credit_risk/monitor/expected.py` is empty; the second
   reading maps folders, not rules (`report.second_reading`, tested). Frozen configs and serving code unchanged.
2. **v2 reads half A only.** `thresholds_v2` gets its data from `thresholds.inputs()`, which refuses any applicant
   outside half A. Seeds are new; nothing reads half B or a scenario.
3. **What row 1 could have been expected to do.** I ran D187 #1's rule (at most 4 episodes, no M7 alert, no decline-cap
   or age-floor crossing) on the stored validation nulls, 5,000 stable 26-week runs each:

   | Levels, on which null | Episodes per 26 weeks | P(no M7 alert in a run) | M7 alerts per run | P(decline cap crossed) | **P(row 1 passes)** |
   | --- | --- | --- | --- | --- | --- |
   | v1, on v1's own two-level null | 1.33 | 0.75 | 1.8 | 0.036 | **0.72** |
   | v1, on the three-level null | 2.07 | 0.55 | 7.0 | 0.054 | 0.50 |
   | v2, on the three-level null | 1.27 | 0.76 | 1.9 | 0.054 | 0.71 |

   **Row 1 was a 72% bet, not a near-certainty, even on the null it was fitted to.** The M7 part alone fails one stable
   run in four: 7% per evaluation over 20 evaluations, with alerts clustering in runs whose segments happen to be
   miscalibrated. I accepted that rule on 10 December without checking it against the null; the engineer flagged the
   same kind of problem for row 2 before the runs (D227). S0's record (9 M7 alerts) matches what v1 does on the
   three-level null (7.0 a run); S0's second reading (1 episode, 2 M7 alerts) is a typical stable run under v2.
4. **S4's weekly episodes.** Under v2, 4 episodes in 26 weeks has a probability of 2.2% on a stable run (11.7% for v1's
   5 on the three-level null). All four are single M2 inputs just over their levels (POS_DPD_MAX, NAME_TYPE_SUITE,
   BUR_ACTIVE_END_MAX, CC_UTIL_MEAN, by 1–8% of the level). Unusual, not explained, and not a reason to change
   anything: one tail event across five scenarios is plausible. It shapes the runbook (D247).
5. **D241 is right.** v1's D193 table draws files from half A's band (about 1,000 rows) as if it were the population,
   with *c* drawn separately: the production case, fresh applicants. v2 draws a new A* per replicate, which adds the
   make-up of one finite band sample: the scenario case, where S0's 2,268 band files are about 1,000 of half B's rows
   reused. 1,200 files stays the production figure; 0.181 is the figure to read beside S0.
6. **M8 on matured cohorts behaves, but small matured samples under-cover.** In the second readings, the first matured
   evaluation (week 53) has 72–99 band files and wide intervals. In S3 (reviewers set at e = 0.3) it reads
   0.794 [0.491, 1.045], which excludes the truth; by week 81 (2,362 files) it reads 0.433 [0.302, 0.550]. The
   percentile interval is not reliable at a few dozen defaults. No alert came from it, and the rule stays frozen, but the
   runbook must say so (D246).

## Finding on D242

The engineer reads the four positive row-6 differences (+0.006 to +0.016) as pointing to a bias on half B. They are
one sample, not four: the scenarios all draw from half B, and the bootstrap SD (about 0.009) is per scenario. On half
A the same estimator read −0.001. One sample at +0.012 ± 0.009 against another at −0.001 is not evidence of bias in
the estimator; it is the size of the half-to-half noise. **Recorded as "not established"** (D244). Row 6's tolerance
was 1.1 SD of its own noise, so an unbiased estimator fails it about a quarter of the time: like row 1, a rule tighter
than its noise.

## The record, read correctly

The Phase 9 report must not say "9 of 11 expectations failed" without saying why. Each failure has exactly one of
three causes (D245):

| Cause | Rows | What it means |
| --- | --- | --- |
| **Monitoring defect, fixed in 6c** | 1 (M7 part), 7 | The two-level null left out half A's noise (D232); M8 read immature cohorts (D233). Shown by the second reading |
| **Wrong prediction** | 2 (M4, decline change), 3, 4, 5 (timing) | The system behaved differently from what we predicted; the monitors reported it correctly. Lessons (D236) |
| **Rule tighter than its own noise** | 1 (as written: pass probability 0.72), 5 (weekly part, S4 in a 2% tail), 6 (tolerance 1.1 SD) | The rule could fail on a working system with a probability we never computed |
| True readings counted as failures | 1 (decline cap), 2 (S1 age floor) | Business limits crossed for real (D235) |

**Lesson for every later pre-registration (D245):** each expected result about a stable or partly stable system states
its pass probability under the null, computed before the commit; a row below 90% is rewritten or labelled a coin-flip
before anyone runs anything. This is a process failure of the reviewer (me), not of the engineer.

## Decisions

| ID | Decision | Status |
| --- | --- | --- |
| D243 | **Step 6c accepted.** Second reading 2 of 11 (post hoc) beside the unchanged record (1 of 11). D238, D239, D240, D241 accepted | Accepted (manager, 10 Dec) |
| D244 | **D242 corrected:** the four row-6 differences are one draw of half B; with half A at −0.001, estimator bias is **not established**. The row-6 noise figures are kept as reported | Accepted (manager, 10 Dec) |
| D245 | **How the record is read:** every failed row is assigned one cause (monitoring defect fixed in 6c, wrong prediction, rule tighter than its noise, true reading), with the null pass probabilities of this review; the Phase 9 report leads with 1 of 11 and this table. Later pre-registrations state each row's null pass probability before the commit | Accepted (manager, 10 Dec) |
| D246 | **M8 readings with fewer than 1,200 matured band files are provisional** in the runbook (D193's production figure): shown, never acted on alone. The alert rule itself stays as frozen; a minimum-files rule is carried to Phase 10 | Accepted (manager, 10 Dec) |
| D247 | **Step 7 is written against v2 and the evidence of step 6:** the runbook's first checks name the known false-alert patterns (a single M2 input just over its level; an M7 segment alert from a sample's own miscalibration; the decline cap on a population near it); the incident write-up for S3 takes its numbers from stored logs and stored decisions, no rescoring, reproducible in `make check-reports` | Accepted (manager, 10 Dec) |
| D248 | **`make monitor` keeps v1 as its default until Phase 9 closes**, so the record rebuilds unchanged; the runbook's commands pass `--config v2` explicitly | Accepted (manager, 10 Dec) |

Open items carried to Phase 10 (with those of `docs/34` and `docs/37`): a `bureau_status` request field; logging
rejected requests; a random review holdout for the band's *c* (D214); M8's minimum matured files (D246); a fairness
scenario that actually stresses the ratio (D236).

## Instructions to the owner

1. Commit step 6c (the engineer's command), then this review:

```bash
git add Makefile scripts/check_reports.py configs/monitoring_v2.yaml \
  src/credit_risk/monitor/{__init__,nulls,performance,replay,report,run,thresholds_v2}.py \
  tests/test_monitor.py tests/test_monitor_expected.py tests/test_monitor_replay.py tests/test_monitor_thresholds.py \
  reports/monitoring_thresholds_v2.{md,json} reports/monitoring_S{0,1,2,3,4}_v2.{md,json} \
  docs/35_phase9_progress.md docs/decision_log.md
git commit -m "Phase 9 step 6c: torn reviews refused, M8 on matured cohorts, thresholds v2 (three-level null), second reading beside the record (D229, D232-D234, D238-D242)"
git add docs/40_manager_review_phase9_step6c.md docs/decisions/0014-phase9-plan.md
git commit -m "Phase 9 step 6c review: accepted (D243); how the record is read (D244-D248); step 7 brief"
git push
```

2. On the Mac: `make test`, then `make check-reports ARGS="monitoring_thresholds_v2 monitoring_S0_v2 monitoring_S1_v2
   monitoring_S2_v2 monitoring_S3_v2 monitoring_S4_v2"`. Report the result with the step 7 handover.
3. Give the engineer the step 7 prompt below.

## Step 7 prompt (for the engineer)

```text
Be the MLE. Do step 7 of ADR 0014: the runbook and the S3 incident write-up (docs/40, D195, D235, D245-D248).
Then stop for the manager's review. Do not start step 8.

MANAGER DECISIONS ALREADY TAKEN
- docs/40: step 6c accepted (D243); D238-D241 accepted; D242 corrected by D244; D245-D248. Record them in
  docs/decision_log.md (section AD) as "Accepted (manager, 10 Dec)".

HARD RULES
- Nothing that decides changes (D132): src/credit_risk/serve, configs/phase7.yaml, the bundle, the Dockerfile.
- No threshold, rule or scenario changes. configs/monitoring.yaml (v1) and configs/monitoring_v2.yaml (v2) stay
  byte-identical; expected.py stays as committed; every existing report still reproduces.
- No rescoring and no new replay. Numbers come from the stored logs, monitor outputs and stored decisions.
- Never stash, reset, check out or clean in the owner's working tree (D204).
- VM: ~/venv9, PYTHONPATH=src, 180 s per call; one log-wide job at a time (D230).
- Every number in the runbook and the incident comes from code or a committed report; say which.
- Do not commit or push. Give the owner the commands.

TASKS
1. docs/runbook.md, written against thresholds v2 (D237, D248):
   a. How to run monitoring: the commands with --config v2 (make monitor, make monitor-report), live mode (ISO weeks
      of created_utc) and replay mode; where outputs go; what an alert row, a warning and an episode are (D192); that
      warnings are reported only.
   b. One entry per alert source in configs/monitoring_v2.yaml: every budget family (M2 missing-rate change, M3 PSI,
      M4 PSI of PD and mean-PD change, M5 share changes, top-reason PSI and the 4-week review share, M6 13-week
      estimated ratios), every fixed limit (M1 p99 latency on the container only, reasonless decisions,
      out-of-contract share, the decline cap, the age and gender floors, M8's two rules), M7, and M9 (reported only).
      For each: what it measures and in which units; its v2 level (or how to read the level table); what it looked
      like in the scenarios (the second reading, with the record where it differs); the first checks, in order, with
      the file or command for each; who decides; the allowed actions.
   c. Actions as D195: without the owner, only pause scoring (HTTP 503) on a correctness failure (a reasonless
      decision, a model version that differs from the registry's production, a confirmed upstream feed loss); write
      down how a feed loss is "confirmed" (which evidence, which upstream count, who signs). Rollback, routing a
      segment to review, and any policy or threshold change need the owner. "Send all to review" is rejected.
   d. Known false-alert patterns (D247), with the evidence: a single M2 input just over its level (S4: four, by 1-8%
      of the level); an M7 segment alert from a sample's own miscalibration (S0 record: 9; v2: 2); the decline cap on
      a population near it (S0 weeks 16-18; D235: a true reading, a business event). For each: what makes it more
      or less likely to be real (persistence, several inputs of one block, the size of the crossing).
   e. Reading rules: M8 provisional below 1,200 matured band files (D246), with S3's week-53 reading as the example;
      M7 per segment against its own calibration history (half A's O/E by segment as the baseline); the age floor
      fires before the v2 age budget level (0.75 against 0.7437); fairness estimated, not observed (D182), and the
      estimator's noise (row 6 context; bias not established, D244).
   f. A test (tests/test_runbook.py) that every budget family and every fixed rule in configs/monitoring_v2.yaml has
      an entry in docs/runbook.md (match on a stated heading or id), so the runbook cannot drift from the config.
2. The S3 incident write-up, docs/incident_001.md, as a postmortem (blameless, simulated weeks stated first, C1):
   summary; timeline by simulated week from the S3 v2 outputs (what each monitor showed in weeks 8-13, from
   alerts.parquet and statistics.parquet); detection (M2 in week 9 on 9 bureau inputs; nothing in the decision mix;
   the review share fell 0.21 points instead of rising); impact; root cause (the service cannot tell a lost bureau
   feed from an applicant with no credit history: both arrive as missing bureau records); what the runbook would have
   done, week by week, under D195; what went right and wrong; action items with owners (bureau_status field and
   upstream record counts: Phase 10).
   Impact numbers from stored data, no rescoring: identify the affected applications from the S3 hook's seeded draw
   (and check them against the logged inputs); compare each with the served system's decision for the same applicant
   with full records, from stored decisions (the S0 log, or the stored Phase 7/8 validation decisions; say which and
   report coverage); count decisions that changed by direction (approve, review, decline), the PD shift, and, with
   targets.parquet, the defaults among applications approved that would not have been, and the repayers declined
   that would have been approved; expected profit per 1,000 applications with configs/economics.yaml. Write this as a
   small module (credit_risk.monitor.incident) that writes reports/incident_001.md/.json, and add it to
   make check-reports.
3. Model card: a short monitoring section (what is monitored, thresholds v2, the record and its reading as D245, the
   limitations: simulated weeks, assumed outcome schedule, fairness estimated not observed, M8's long wait).
   Keep it to what the reports show.
4. Tests for 2 and 1f; lint; make test; check-reports for every report.
5. Docs: docs/35 step 7 section; decision log section AD (from D249) and open item 48. Save the runbook, the incident,
   docs/35 and the incident report to the project.

DONE WHEN
- docs/runbook.md covers every alert source in configs/monitoring_v2.yaml (test), with first checks, who decides and
  D195's actions, and the false-alert patterns and reading rules of D246-D247;
- docs/incident_001.md tells S3 from detection to action items, with impact numbers from reports/incident_001.json,
  reproduced by check-reports;
- the model card has its monitoring section;
- make test and make lint are green; check-reports reproduces everything; v1, v2 and expected.py unchanged.
Then stop for the manager's review.
```
