# P01 Credit Default Risk — Phase 9 progress (engineer)

*Plan: ADR 0014 as amended (D176–D195, D207–D272). Reviews: `docs/33`, `docs/34`, `docs/36`–`docs/41`, `docs/43`, `docs/44`. Branch `feature/phase9-monitoring`. **Phase 9 is complete, pending the manager's closing review (`docs/46`); the Phase 9 report is [`docs/45_phase9_report.md`](45_phase9_report.md).***

## Step 2 — halves, log reader, reference (9 December 2026)

**Done when (ADR 0014):** both log forms give identical results (test); halves fingerprinted. **Met**, plus the
reference report's own gates. Report: [`reports/monitoring_reference.md`](../reports/monitoring_reference.md).

### What was built

| Piece | Where | What it does |
|---|---|---|
| Halves | `credit_risk.monitor.halves`, `make monitor-halves` | Validation split over whole persons (D49's key), stratified on each person's worst outcome, seed 42; locked by `configs/monitor_halves.json` (counts, default rates, SHA-256 of each half's IDs); `load_halves` refuses a file that differs |
| Log reader | `credit_risk.monitor.log` | One `Log` from the SQLite log or the JSON lines: features as float32 or text, contributions to 6 decimals, reason groups as tuples; refuses a mixed model version and reviews of unknown decisions; simulated weeks from `p9/<scenario>/<week>/<seq>` request ids, ISO weeks from `created_utc` in live use; `same()` lists any difference between two readings |
| Profile blocks | `credit_risk.monitor.profile` | PSI bins (training-fold deciles as observed values, levels ≥ 1% + other + missing), proportions, the D182 fairness measures, the D183 calibration factor per review route |
| Reference | `credit_risk.monitor.reference`, `make monitor-reference` | Half A through the API (in-process, 100 per request, `CREDIT_RISK_JSON_LOG=1` with the service's standard output sent to a file), resumable; then the profile from the log, the logged inputs re-scored, and the report |
| Tests | `tests/test_monitor.py` (10) | Halves keep persons whole and ignore row order; the two forms of a real service log read identically; mixed versions and orphan reviews refused; weeks; bins; fairness and calibration on hand-made numbers; monitoring never imported by the service nor in the image's build context |
| Wiring | `Makefile`, `scripts/check_reports.py`, `.dockerignore` | Two make targets; `monitoring_reference` in `make check-reports` (it reproduces); `src/credit_risk/monitor` excluded from the image |

### Results (half A, 23,064 applicants)

| Gate | Result |
|---|---|
| SQLite and JSON lines read identically | 23,064 and 23,064 decisions, 0 differences |
| Every half-A applicant logged once, nothing else | 23,064 of 23,064 |
| Logged inputs re-scored: PD / decision / reason groups | difference 0.0 / 23,064 identical / 23,064 identical |
| Reasonless declines or reviews (D159) | 0 |

The log alone is enough to explain every decision again: D147's claim, now checked on 23,064 applicants.

| Reference | Half A | All of validation (scoping) |
|---|---|---|
| Approve / review / decline | 85.38% / 5.20% / 9.42% | 85.18% / 5.14% / 9.68% |
| Mean PD / default rate | 7.86% / 8.08% | 7.94% / 8.07% |
| Age ratio: plain / estimated / true | 0.765 / 0.811 / 0.812 | 0.758 / 0.805 / 0.800 |
| Gender ratio: plain / estimated / true | 0.951 / 0.962 / 0.966 | 0.951 / 0.962 / 0.967 |
| Review band *c* (observed / Σ PD) | **1.19** (192 / 161.6) | 1.06, both routes together |
| Bureau-led route *c* | 0.84 (34 / 40.4) | — |

The 20 alerted features (mean |SHAP| on half A) are led by the external scores, the annuity, the earlier-loan terms
and the POS history; the full table is in the report.

### Findings

1. **The calibration factor depends on the route, and it is noisy.** In the review band the model under-predicts
   defaults by about a fifth on half A (*c* = 1.19); on the bureau-led route it over-predicts (*c* = 0.84). With 192
   defaults the band's *c* has a standard error of about 0.09, which would move ê by several points. D183 must carry
   that uncertainty into ê's interval, or it will look more precise than it is. **Proposed: D199.**
2. **The half-to-half difference D191 anticipated is already visible:** half A declines 9.42% where all of validation
   declines 9.68%. The two-level null is needed.
3. **The image would have changed.** The Dockerfile copies all of `src/credit_risk`, so a new package lands in the
   next build. The monitoring package is now outside the build context, and a test holds it there (D197).
4. **The reader's feature order comes from the feature manifest, not the model** (D196). The service logs every stage
   C feature it builds; for the served bundle that is the model's 158, but the synthetic test bundle's model reads only
   2 of them, which is how the first version of the reader was caught.
5. **Throughput:** in-process, 118–129 applicants a second at 100 per request, so one 26-week scenario (52,000) takes
   about 7 minutes and the five about 35. D194's budget holds with room.

### Environment

The VM had no project environment (the `.venv` folders are the Mac's). `~/venv9` on the VM: the serving pins of
`requirements-serve.txt` plus scikit-learn, pytest and ruff at the lock's versions, over the system Python 3.10.12
(pandas 2.3.3, numpy 2.2.6, pyarrow 25.0.1, as locked). The profile is written with machine-independent numbers
(D198), so it should reproduce on the Mac. The half-A log and the halves file were written into the project folder
(`data/models/phase9/`), so they are already on the Mac. **Owner to confirm:** `make check-reports
ARGS=monitoring_reference` in `.venv-lock` should print "reproduces".

### Fix after the owner's Mac check (9 December)

`make check-reports ARGS=monitoring_reference` on the Mac: the JSON reproduced, the markdown did not. The report
printed the re-scoring PD difference exactly: `0.0e+00` on the VM, which wrote the log, about 1e-16 on the Mac
(macOS and Linux differ at that level, D110). Phase 8 met the same issue and prints such differences as "below
1e-15", keeping the number in the JSON (`serve.parity`); the reference report now does the same
(`profile.diff_text`, tested). The profile and its SHA-256 are unchanged. `scripts/check_reports.py` now also prints
the first differing lines of a markdown report, so the next mismatch shows itself.

### Recovery note (manager's finding 6, `docs/36`)

Now in `credit_risk.monitor.reference`'s docstring: an interrupted reference run can leave the two log forms
different; delete both files in `data/models/phase9/reference/` and run again (about 3 minutes).

## Step 3 — the monitors as statistics (9 December 2026)

**Done when (`docs/36`):** `make test` and `make lint` green; the sanity table here; no threshold exists. **Met.**

### What was built

| Module | What it does |
|---|---|
| `monitor/stats.py` | PSI (empty bins floored at 1e-4), the exact Poisson interval, AUC by ranks |
| `monitor/schedule.py` | The D178 schedules as data; `share_visible` (linear in months between the points) and its inverse `arrival_weeks` |
| `monitor/outcomes.py` | Simulated outcomes: granted = approved, or reviewed and approved by the reviewer; a default appears after a delay drawn from the schedule, a repayment at 12 months; draws seeded by (seed, scenario, schedule) in a fixed decision order, so both log forms get the same outcomes. Never sent to the service |
| `monitor/monitors.py` | M1–M6 from per-week sufficient statistics: decision, route and reason counts, bin counts for all 158 inputs and the PD, weighted group sums; rolling windows (4 weeks for M5's limits, 13 for M6) pool the sums. Latency from one-applicant requests only, kept as values (a percentile cannot be pooled) |
| `monitor/performance.py` | M7 (observed over expected defaults to date, exact bounds, pooled, per cohort and by segment; AUC at the horizon) on auto-approved files; M8 (ê and f̂ per route with `PolicyEconomics.catch` scaling and a given *c*; `catch_interval` takes draws of *c*, D201); M9 (realised profit with `evaluate.profit.contributions`, expected with `policy.metrics.contributions`) |
| `monitor/run.py`, `make monitor` | The statistics of any log, in replay, live or pseudo-week mode, with simulated outcomes from the split (validation only; a test-fold applicant stops the run) |
| `tests/test_monitor_stats.py` (11) | PSI, Poisson and AUC against hand values; schedule points and inverse; outcome simulation (deterministic, follows the schedule within 1.5 points on 10,000 draws, reviewer declines get no outcome); a 4-week window pools (0.18, not the 0.20 average of weekly shares); a 13-week fairness window pools weighted sums; latency from one-applicant requests only; the scaling is the policy's; ê and f̂ recover *e* and *f* (0, 0.3, 0.6; 0, 0.1) within 0.015; *c*'s noise widens the interval; O/E by hand; profit by hand; **both log forms give identical M1–M9 tables** |

### Choices made (D205, D206)

- **M7 reads auto-approved files only.** A reviewed file's outcome depends on the reviewer, so it belongs to M8; mixing
  it into M7 would let a change in reviewers look like model decay.
- **Evaluation every 4 simulated weeks**, from the first cohort until every cohort has passed the 12-month horizon.
- **The economics of M8 and M9 are the served policy's** (`bundle/policy.json`), built exactly as the scorer builds
  them; *c* per route comes from the reference profile.

### Sanity run (half-A log in 11 pseudo-weeks, in-sample: a smoke test, not a null)

`make monitor ARGS="--log data/models/phase9/reference/decisions.sqlite --name smoke --pseudo-weeks 11 --outcomes split"`,
about 2 seconds.

| Week | Max PSI, alerted 20 | Max PSI, other 138 | Max \|missing change\| | PSI of PD | Approve | Review | Decline |
|---|---|---|---|---|---|---|---|
| 1 | 0.008 | 0.011 | 0.011 | 0.003 | 85.4% | 5.3% | 9.4% |
| 2 | 0.010 | 0.012 | 0.019 | 0.006 | 84.6% | 4.8% | 10.6% |
| 3 | 0.009 | 0.008 | 0.015 | 0.005 | 85.4% | 4.8% | 9.8% |
| 4 | 0.009 | 0.009 | 0.011 | 0.005 | 85.0% | 5.6% | 9.4% |
| 5 | 0.007 | 0.010 | 0.022 | 0.004 | 85.9% | 5.2% | 8.9% |
| 6 | 0.010 | 0.013 | 0.015 | 0.002 | 85.5% | 5.3% | 9.2% |
| 7 | 0.012 | 0.011 | 0.024 | 0.006 | 85.9% | 5.8% | 8.3% |
| 8 | 0.008 | 0.012 | 0.015 | 0.004 | 85.1% | 5.1% | 9.8% |
| 9 | 0.010 | 0.013 | 0.023 | 0.006 | 85.2% | 5.5% | 9.3% |
| 10 | 0.017 | 0.018 | 0.030 | 0.004 | 85.4% | 5.0% | 9.6% |
| 11 | 0.008 | 0.009 | 0.010 | 0.002 | 85.7% | 4.8% | 9.5% |

What it shows, and only as a smoke test:

- **Drift statistics stay small and flat** on stable data at about 2,100 a week: PSI below 0.02 everywhere. The
  decline share moves between 8.3% and 10.6% week to week, which is why D184 tests limits on 4-week windows.
- **M6 pools exactly:** cut into 13 pseudo-weeks, the 13-week window covers all of half A and gives 0.9621 (gender)
  and 0.8106 (age), equal to the reference profile's estimated ratios to every digit.
- **M7 behaves:** observed over expected among auto-approved files starts high (1.15 at week 5, few early
  arrivals) and settles at 1.01–1.02 once every cohort has matured (981 defaults against 967 expected). By segment
  at maturity it shows what Phase 6 recorded: men 1.10 against women 0.97 (D106: men's risk under-stated), under-25s
  0.88 (their risk over-stated). M7 reproduces known calibration gaps from the log alone.
- **AUC on granted, matured files: 0.728.** It is lower than validation's 0.785 because declined files are excluded,
  which narrows the range. M7's AUC is a trend, not a comparison with Phase 6.
- **M8 has nothing to read here:** the reference log has no reviews. M9's gap (74.1 realised against 76.6 expected
  per 1,000 of principal) is mostly that: unreviewed files count as not granted and still cost a review. The
  scenarios post reviewer outcomes (step 5).

### Next

Manager's review of step 3, then step 4: two-level null distributions on half A (D191, with *c* re-estimated per
replicate, D201), thresholds to the budget (D184), nulls for all 158 features (D203), the D193 sample-size figure for
D187 #7, and `configs/monitoring.yaml` frozen.

## Step 4 — null distributions and alert thresholds (9 December 2026)

ADR 0014 step 4 (D184, D191, D192, D193, D201, D203). Half A only: the thresholds code refuses an applicant from half B
or outside the halves (the test fold). No scenario ran; nothing that decides changed (serve-parity untouched, the
monitor package stays out of the image, D197). Manager decisions D205 and D206 recorded as accepted.

### What was built

| Module | What it does |
| --- | --- |
| `monitor/monitors.py` | Rewritten around `aggregate` (per-week sums) and `stat_matrix` (weeks × statistics); `weekly()` is now a melt of it. Identical to step 3 on the sanity log (5,424 rows, largest difference 0) |
| `monitor/performance.py` | M7 as arrays (`m7_arrays`, `oe_stats`); M8's interval with *c* drawn per replicate (D201). Matches step 3 within 6e-12 |
| `monitor/nulls.py` | Half A coded once; a null series is a bincount over row indices, with no log written. Equal to the log path (test). 0.07 s per series |
| `monitor/thresholds.py` | `make monitor-thresholds`: resumable null generation in chunks of 500 (`data/models/phase9/nulls`, git-ignored), levels, validation, the D193 table, `configs/monitoring.yaml`, the report |
| `monitor/alerts.py` | Loads the frozen config and refuses it if its fingerprint or the reference it names changed; alert, warning and fixed-rule rows; episodes (D192) |
| `monitor/run.py` | `make monitor` now loads the config (refusing a mismatch) and writes `alerts.parquet` and `episodes.parquet` |
| `scripts/check_reports.py` | New entry `monitoring_thresholds`: the report is rebuilt from the stored nulls in seconds and compared |

### The null (D191)

A null series draws a pool of 23,069 from half A with replacement (half B's size), then 26 weeks of 2,000 from the pool.
10,000 series set the levels, 5,000 with other seeds only check them, 2,000 one-level series show what D191 changed. The
two-level spread is wider, most for the slow statistics: 13-week estimated age ratio SD 0.0171 against 0.0116 (×1.48),
4-week decline share ×1.17, PSI of PD ×1.09. Without D191 the fairness and decline levels would have been too tight.

### The family and its levels (D184, D203, D207–D210)

The weekly family has 187 statistics: missing-rate change of all 158 inputs (both directions), PSI of the 20 alerted
inputs, PSI of PD, mean-PD change, the three weekly decision-share changes, top-reason PSI, the 4-week review share and
the 13-week estimated fairness ratios (lower). Max-rank common level: **0.998821 to alert (6% of null weeks), 0.994214 to
warn (25%)**. The other 138 PSI are reported at the warning level outside the budget (D203). Monthly: 336 M7 levels over
20 evaluations at 7% per evaluation (D209). Fixed rules as the brief listed, with the out-of-contract share moved to them
(D207). Config fingerprint `7053dd9a9d6131dbd5263e7487b88e17a92495d4b4ad57a9f1917ec8ded3b10f`. The 13-week fairness levels: alert
below 0.7573 for age (reference 0.811) and below 0.9473 for gender (0.962); the age level sits just above D98's fixed
0.75 floor, so on age the drift alert and the floor nearly coincide.

### Validation on 5,000 fresh null series

| Check | Result | Target |
| --- | --- | --- |
| Weeks with any alert, weeks 13–26 / 4–12 / 1–3 | 5.94% / 5.66% / 5.55% | about 6% |
| Weeks with any warning | 24.0% | about 25% |
| False-alert episodes per 13 weeks, weekly monitors | 0.66 | — |
| False alerts per 13 weeks, all monitors (weekly + M7) | 0.89 | at most 1 (D175) |
| M7 evaluations with an alert, mean / worst | 6.93% / **7.58%** | about 7% |
| Fixed rules on the null | decline 4-week 0.25%, age ratio 0.01%, others 0 | near 0 |

Both targets are met. One miss is reported, not re-tuned: at the worst of the 20 M7 evaluations 7.58% of null series
alert against a 7% budget. The level is common across evaluations, so evaluations where few defaults are visible rank
differently; the system-wide figure (0.89) still meets D175.

### D193 figure (written into D187 #7 before any scenario)

95% half-width of ê at *e* = 0.3 with D123's scaling and *c* re-drawn per replicate: 0.30 at 200 band files, 0.19 at
600, **0.150 at 1,200**, 0.13 at 2,000, then flat (the uncertainty of *c* from half A's band is the floor). About 13
simulated weeks of reviews at 93 band files a week, then the outcome horizon. The withdrawn flat-rate figure was 550.

### Findings

1. **Ties bug, found and fixed in this step.** Ranks first counted ties as below, so a statistic that never moves in the
   null (an input never missing in half A) ranked 1 in every week and pinned the level at 1.0: validation showed 0.04%
   of weeks with an alert. Ranks now count values strictly below (D210); a test covers it.
2. **Lower-direction levels were switched off, found and fixed in this step.** Levels are stored on one scale where
   larger is more extreme, so the fairness ratios' levels are negative; a floor of 0 meant for missing rates was applied
   to every statistic and clipped them to 0, so M6 could never alert (validation read 5.72% of weeks instead of 5.94%).
   The floor now applies to missing-rate changes only; a test fits a lower statistic and checks it alerts. Found while
   reading the report's levels table, which now prints lower levels in the ratio's own units ("below 0.7573").
3. **The family is correlated, as D184 expects.** In the smoke run of `make monitor` on the half-A log (in-sample, 11
   pseudo-weeks), week 10 raised 16 alerts in one go: the missing rates of the PREV_, INST_ and POS_ inputs and three
   PSI, all one cause (applicants with no earlier history). It counts as one episode; one in 11 weeks is in line with a
   6% weekly budget.
4. **Missing-rate floor (D208).** It binds for 92 of the 158 inputs.

### Runtime and environment

Null generation 21 minutes in chunks under the 180 s shell limit (`--time-budget`); the report rebuilds from the stored
nulls in about 15 seconds, so it is in `make check-reports`. VM: `~/venv9`, `PYTHONPATH=src`.

### Checks

`make lint` green; `make test`: 255 pass, 9 skipped, the lock-file test deselected (needs `uv` on the VM, as before); 10 new tests in
`tests/test_monitor_thresholds.py` (lower levels not floored, max-rank identical against independent, directions, episodes, fast count equals
the log path, fast M7, config refusal, half-A guard, the frozen config's fingerprint);
`make check-reports ARGS="monitoring_reference monitoring_thresholds"`: both reproduce.

### Next

The manager's review of step 4 (D207–D210 proposed; the M7 worst-evaluation miss; the age drift level next to the 0.75 floor). Step 5 is not started.

## Step 5 — the replay harness and the smoke scenario (10 December 2026)

ADR 0014 step 5 (D177, D185, D194), brief in `docs/37`. Only the plumbing scenario `smoke` ran (2 weeks of 2,000 from
half B, its own seed); S0–S4 did not run, and smoke's alerts are not judged against D187. Nothing that decides
changed: `git diff --stat` on `src/credit_risk/serve`, `configs/phase7.yaml`, the bundle, the Dockerfile,
`requirements-serve.txt`, `configs/monitoring.yaml` (`7053dd9a…`) and `configs/monitoring_reference.json` (`57c4fa36…`)
is empty. D207–D214 recorded as accepted (decision log, sections X and Y).

### What was built

| Piece | What it does |
| --- | --- |
| `monitor/scenarios.py` | A scenario is data (name, source, seed, weeks, per week, latency slice) and three hooks: `select`, `transform_records` (on the applicant objects as sent), `transform_outcomes` (after scoring). All draws seeded by (seed, name, week, purpose). S0, `smoke` and `smoke-http` defined; S1–S4 are step 6 (D215) |
| `monitor/replay.py`, `make monitor-replay SCENARIO=…` | **Score phase:** per week, the planned requests (latency slice at seeded positions, the rest in requests of up to 100, no applicant twice in one, no batch of one; D217), raw records from data/interim with the audit block, request ids `p9/<scenario>/<week>/<seq>`; rejected requests in `rejected.jsonl`; resumable by request; a log whose two forms differ is refused (D218); then `targets.parquet` (TARGET through the outcome hook). **Review phase:** a simulated reviewer per variant `e<e>-f<f>` (catch e × s_i from the policy's scaling, false decline f; seeded by seed, scenario, variant) posted to `/review`; any variant but e0.3-f0 runs on a copy of the scored log without reviews (D218). In-process by default, `--url` for a running service |
| `monitor/client.py` | The in-process client that writes both log forms, now shared by `make monitor-reference` (its report still reproduces) and the harness; an HTTP client |
| `monitor/run.py` | Refuses a log of another model version (D184) unless `--statistics-only`; `--outcomes scenario` (the harness's targets); M1's rejected share from the sidecar; outcome draws seeded by the log's scenario (D216); the policy read only when outcomes are simulated (D219) |
| `monitor/selfcheck.py` | The harness end to end on the synthetic bundle (`scripts/synthetic_bundle.py`) with synthetic applicants; the new CI step in the `test` job |
| `monitor/thresholds.py` | Per-family alert shares on the validation nulls in the report and its JSON (`docs/37` finding 1); config and fingerprint unchanged; still reproduces |
| `tests/test_monitor_replay.py` (13) | Seeded selection with replacement; request ids round-trip; packing (no repeat, latency slice alone, no batch of one, also with 2,000 draws from 60 applicants); half A and test-fold ids refused (real halves); the simulated reviewer recovers e × s_i and f (40,000 files); resume without duplicates and a torn log refused; a variant leaves the original byte-identical; toy hooks for S1–S4-like changes; every budget family alerts on the null; a switched-off family is reported; outcome seeding (D216); the self-check. `tests/test_monitor.py`: the officer page never imports monitoring either, and the new modules sit in the excluded package |

### Smoke checks (in-process on the VM, half B, weeks 1–2)

| Check | Result |
| --- | --- |
| a. Logged as planned | 4,000 decisions, 2,000 a week, 239 requests, all as planned; 100 one-applicant requests a week; 0 rejected; 205 reviews |
| b. Both log forms | identical; every M1–M9 table built from either form identical (976 statistics, 1,550 performance rows) |
| c. Same answers as the served system | PD within 1.1e-16 of Phase 6's predictions; 4,000 of 4,000 decisions and reason groups equal to Phase 7's; 3,643 applicants, 329 drawn more than once, all answered identically; 0 reasonless |
| d. Determinism | week 1 rerun into a fresh folder: SQLite and JSON lines identical apart from decision ids, times and server times |
| e. Resume | stopped after 150 requests (in week 2) and resumed: identical to the uninterrupted run, no duplicates, same targets |
| f. Reviews | e0.3-f0 in the scored log: 205 posted, 7 declined (7 of 38 reviewed defaulters); e0-f0 on a copy: 205 posted, 0 declined; the original's SHA-256 unchanged; 205 reviews in each form of the copy |
| g. HTTP | `smoke-http` (200 applicants) against `python -m credit_risk.serve.api --no-auth` on 127.0.0.1: SQLite and JSON lines identical to in-process apart from ids and times (the service's standard output also holds 14 uvicorn lines, which the reader skips) |
| h. Throughput | 2,000 applicants a week in about 25 s (78 a second, the latency slice included: 100 one-applicant requests take about 10 s); reviews about 50 a second |

`make monitor` on the smoke log with the frozen config: statistics, alerts, episodes and M8 rows (252 each) for both
variants; one budget warning (M7), one reported warning (M3), no alert, no episode. M7 is identical in both variants
(179 observed defaults against 170.9 expected at the last evaluation); M8 on the band, 183 files: ê = 0.16 [−0.20,
0.46] at e = 0.3 and −0.04 [−0.43, 0.30] at e = 0. These are plumbing numbers, not results.

### Findings

1. **Two problems caught by the smoke run, both fixed before the checks:**
   - Week 2 showed 101 one-applicant requests. A repeated applicant held back to the end of the week became a batch
     of one, which M1 would read as latency (D217).
   - The two variants first had different M7 numbers. Outcome arrivals were seeded by the monitor's output name, so
     a variant's reviewer effect was mixed with outcome noise (D216).
2. **Logs are larger than D185 assumed.** About 8.5 KB per decision in both forms (6.3 KB SQLite, 2.2 KB JSON lines),
   against about 5. Projected: S0 about 445 MB, its three copies for reviewer variants about 1.3 GB more, S0–S4 about
   3.6 GB in all. The Mac folder has 70 GB free (93% used). Copies can be deleted once monitored.
3. **Runtime for step 6:** one 26-week scenario scores in about 11 minutes in-process (5 calls of 150 s); the five
   passes about 55 minutes; each reviewer variant under a minute; `make monitor` seconds.
4. **For step 8 (the Mac container):** with `--url`, resume, targets and reviews read the service's log from `<out>`,
   so the container's `/data` volume must be mounted there.
5. The old `data/models/phase9/smoke/` (step 3's pseudo-week sanity outputs) was replaced by the smoke scenario's
   folder; those outputs are regenerated by the step 3 command whenever needed. Scratch runs are in
   `data/models/phase9/_checks/` (git-ignored, deletable).

### Environment

VM: `~/venv9`, `PYTHONPATH=src`. SQLite needs delete permission in the project folder (its journal files); it was
granted again for this session.

### Checks

`make lint` green; `make test`: 268 pass, 9 skipped, 1 fails (the lock-file test, which needs `uv`, as before);
`python -m credit_risk.monitor.selfcheck`: 10 of 10; `make check-reports ARGS="monitoring_reference
monitoring_thresholds"`: both reproduce.

### Next

The manager's review of step 5 (D215–D219 proposed). Step 6 is not started.

## Step 6a — the scenarios and the judging rules, before any run (10 December 2026)

ADR 0014 step 6, part a (`docs/38`, D221). Nothing ran: there is no S0–S4 folder under `data/models/phase9/`. The
frozen configs are byte-identical (`7053dd9a…`, `57c4fa36…`), and `git diff --stat` on `src/credit_risk/serve`,
`configs`, the Dockerfile and `requirements-serve.txt` is empty. D215–D225 are recorded (decision log, sections Z and AA).
**The owner's commit of this step is the pre-registration of every rule below.**

### What was built

| Piece | What it does |
| --- | --- |
| `monitor/scenarios.py` | S1–S4 with D222's numbers, as hooks (D226). S2 `young_thin_campaign`: three groups weighted to their shares from week 5. S3 `bureau_feed_lost`: 600 applications a week without bureau records from week 9. S4 `silent_decay`: Working repayers turn defaulters with p = 0.5·r/(1 − r) from week 9 cohorts, r = 9.54% computed from half B (p = 5.27%). S1 from `application_test`. Each scenario's parameters go into `replay.json` |
| `monitor/replay.py` | The `application_test` source (raw records with `read_interim(..., application_table="application_test")`, the audit block as `make batch` builds it, no outcomes). S1 has no review phase. `--require-commit` refuses another HEAD or changes under `src/credit_risk/monitor`, `configs` or `tests`, and the commit is stored in `replay.json` (D228) |
| `monitor/expected.py` | D187's rows 1–8 as functions on the monitor outputs (D227); `judge(scenario)` picks a scenario's rows |
| `monitor/report.py`, `make monitor-report SCENARIO=…` | `reports/monitoring_<scenario>.md/.json`: the C1 sentence first, then settings, commit and threshold fingerprint, volume, D187 rows with how each was measured, the weekly alert timeline, the episodes, M7 and M8 at each evaluation, and fairness against the truth. It rebuilds from the stored outputs in 0.65 s on the smoke log, so each scenario report joins `make check-reports` in 6b (D225) |
| Tests | `tests/test_monitor_expected.py` (8): each row passes and fails on constructed outputs. `tests/test_monitor_replay.py` (+8): S2 hits 12.0% and twice the pool's thin share and keeps equal weight within groups (400,000 draws); S3 changes nothing before week 9 and drops 600 a week after; S4 raises the segment's rate by half (200,000 decisions), only turns repayers into defaulters, and changes nothing else; S1 refuses training-file ids, including real train and validation ids; the commit guard; a 422 kept out of the log, counted in `rejected.jsonl`, not resent on resume, and shown in M1's rejected share (`docs/38` finding 1); the report builds from stored outputs |

On real data, without scoring: half B's Working default rate is 9.54% (p = 5.27%), as D222 says. One week-5 draw of S2
has 12.9% under-25s, 52.3% of them without a bureau record (one draw of 2,000). The S1 pool has 48,744 applicants, and a
training id is refused.

### The judging rules (pre-registered; `monitor/expected.py`)

Common to all rows:

- An alert is a row of `alerts.parquet` with level "alert"; warnings never count. "Budget" alerts are the frozen
  thresholds; "fixed" alerts are the absolute limits.
- Episodes are D192's, of the weekly monitors M1–M6, budget alerts only, over weeks 1–26 (the "any" row).
- M1's p99 latency rule is left out in-process; it is judged on the container in step 8 (D194).
- For M7, the first alert is the first evaluation week after the change week with an alert (evaluations fall in
  weeks 5, 9, 13, …). Earlier alerts are reported as false alerts.

| Row | Scenario | Rule |
| --- | --- | --- |
| 1 | S0 | At most 4 episodes; no fixed-rule alert; no M7 or M8 alert at any evaluation |
| 2 | S1 | Week-1 M3 budget alerts on at least 5 of the 20 alerted inputs, CREDIT_TERM among them. The enquiry inputs (AMT_REQ_CREDIT_BUREAU_HOUR…YEAR) and NAME_CONTRACT_TYPE are not alerted (D203), so they are judged on reported PSI over the warn level in week 1: at least 3 of the 6 enquiry inputs, and NAME_CONTRACT_TYPE. Any M4 budget alert in week 1. The decline share's mean weekly change over weeks 1–26 below 0, and a budget alert on that change in any week. No M6 floor alert |
| 3 | S2 | An M5 alert (budget or fixed) in week 5 or 6. The weekly decline and review shares of weeks 5–6 above their mean over weeks 1–4. An M6 budget alert on the 13-week estimated age ratio in weeks 5–17 (13-week windows exist from week 13). The plain and estimated age ratios pooled from the log over weeks 1–4 and over weeks 5–17 (no 13-week window ends in week 4), the plain one changing more in absolute value |
| 4 | S3 | An M2 budget alert in week 9 on at least one of the 24 bureau-block inputs (BUR_*, BB_*); the others are listed too. The review share's mean over weeks 9–12 above its mean over weeks 1–8. A budget alert on M5's 4-week review share in weeks 9–12 |
| 5 | S4 | M1–M6 episodes at most S0's + 2. The first M7 alert on `income_type=Working` after week 9 falls in weeks 15–25 (the evaluations of weeks 17, 21 and 25). Under the slow schedule it comes later or not at all. The first alert on `all` after week 9 comes later than the segment's, or never |
| 6 | S0, S2, S3, S4 | The age-band estimated ratio over all 26 weeks within 0.01 of the true ratio among repayers (true by the scenario's outcomes, so S4's changed ones) |
| 7 | S0 | M8 on the band at the last evaluation: [e_lower, e_upper] covers e for e0-f0, e0.3-f0 and e0.6-f0. No M8 alert in any of the four variants. At e = 0, ê within 0.12 ± 0.15 (D213's "about"). The coverage of f is reported, not judged (D187 names e only) |
| 8 | all | Every scenario log written by the served bundle, and no change to the serving code, its requirements, the Dockerfile or the policy since the pre-registered commit. The image digest and `make test` on the Mac come in step 8, so the row stays open until then |

**Noted before any run (D227):** row 2's "alerts as a change" is unlikely to hold. The frozen weekly alert level for
the decline share's change is 2.2 points, larger than the 1.3-point fall D187 predicts (against half A's reference
the fall is nearer 1 point). If it fails, that is the finding.

### Part 6b, as it will run (`--require-commit <6a commit>` on every replay call)

1. `make monitor-replay SCENARIO=S0 ARGS="--require-commit <hash> --time-budget 150"`, repeated until scored and
   reviewed. Then `ARGS="--phase review --variant e0-f0 --variant e0.6-f0 --variant e0.3-f0.1 --require-commit <hash>"`.
2. S1 (score only), then S2, S3 and S4, the same way.
3. `make monitor ARGS="--log data/models/phase9/<S>/decisions.sqlite --name <S> --outcomes scenario"` for each, S1
   without outcomes. The variants use `--log data/models/phase9/S0/<variant>/decisions.sqlite --name S0/<variant>`. S0
   and S4 are also run with `--name <S>/slow --schedule slow`.
4. `make monitor-report SCENARIO=<S>` for S0–S4, then `check-reports` entries for them.

Estimated time: about 55 minutes of scoring in 150 s calls, plus a few minutes of reviews, monitoring and reports.
Disk: about 3.6 GB (D224).

### Checks

`make lint` green. `make test`: 284 pass, 9 skipped, 1 fails (the lock-file test, which needs `uv` on the VM).
Self-check 10 of 10. `make check-reports ARGS="monitoring_reference monitoring_thresholds"`: both reproduce.

### Next

The owner commits 6a and gives the hash; then 6b. Step 7 is not started.

## Step 6b — the scenarios run and judged (10 December 2026)

Run from the owner's 6a commit `4a8b44d1afb75156da46c3754ca0ac87096eac97`. Every replay call used `--require-commit`;
the commit is stored in each `replay.json` and printed in each report. Nothing under `src/credit_risk/monitor`,
`configs` or `tests` changed during the runs, and no rule, threshold or scenario was changed after seeing a result
(D221). Reports: `reports/monitoring_S0.md` … `monitoring_S4.md`. All five are now in `make check-reports` and
reproduce (S0 rebuilds in 12 s, the rest in 2–5 s).

### What ran

| Scenario | Decisions | Reviews (e0.3-f0) | Monitor runs |
| --- | --- | --- | --- |
| S0 | 52,000 (20,739 applicants) | 2,580; variants e0-f0, e0.6-f0, e0.3-f0.1 on copies, originals unchanged | central, slow, 3 variants |
| S1 | 52,000 from `application_test` | none (no outcomes) | statistics and alerts |
| S2 | 52,000 | 2,673 | central |
| S3 | 52,000 | 2,627 | central |
| S4 | 52,000 | 2,564 | central, slow |

Plumbing (task 9): both log forms are identical for S0–S4 and the three variants (reviews included). All 52,000 S0
answers equal the served system's: PD within 1.1e-16 of Phase 6's predictions, and every decision and reason group equal
to Phase 7's.

### D187, judged by the committed rules: 1 of 11 judgments pass, 9 fail, 1 open

Row 6 is judged once per scenario (S0, S2, S3, S4), so there are 11 judgments over 8 rows.

| Row | Scenario | Result | What happened |
| --- | --- | --- | --- |
| 1 | S0 | **FAIL** | 2 episodes (≤ 4: held) and no M8 alert (held). But the 4-week decline share crossed the 10.5% cap in weeks 16–18 (10.51–10.79%), and M7 alerted at 9 segment evaluations: thin-file in weeks 5, 9, 21 and 25; men in weeks 9 and 13; under-25s in weeks 21 and 25; Working in week 33. All are false: S0 is stable |
| 2 | S1 | **FAIL** | M3 alerted in week 1 on 15 of 20 alerted inputs, CREDIT_TERM among them; 5 of 6 enquiry inputs and NAME_CONTRACT_TYPE warned; the decline share fell 0.91 points. Failed: no M4 alert in week 1 (PSI of PD 0.0121 against an alert level of 0.0150; M4 alerted in weeks 7 and 10); no alert on the decline change (noted before the run, D227); and M6's age floor was crossed in weeks 18–21 (estimated ratio 0.745–0.750) |
| 3 | S2 | **FAIL** | M5 alerted in week 5 (decline change), and declines rose 1.04 points. But reviews fell 0.91 points. The 13-week estimated age ratio hardly moved (0.791 to 0.794), so M6 never alerted. "The plain ratio moves further" held only trivially (0.0031 against 0.0029) |
| 4 | S3 | **FAIL** | M2 alerted in week 9 on 9 bureau inputs, and on no other input. But the review share fell 0.21 points instead of rising, and the capacity alert never fired |
| 5 | S4 | **FAIL** | M7 caught the Working segment at the week-13 evaluation, 4 weeks after the change: earlier than the predicted 15–25. It came later under the slow schedule (week 33), and the whole portfolio alerted later (week 17), both as predicted. M1–M6 had 5 episodes against S0's 2 (the limit was S0 + 2), although S4's inputs are as stable as S0's |
| 6 | S0, S2, S3, S4 | **FAIL** 3 of 4 | Estimated minus true age ratio: S0 +0.0163, S2 +0.0146, S3 +0.0058 (pass), S4 +0.0100 (just over 0.01) |
| 7 | S0 | **FAIL** | ê's interval covered e at 0, 0.3 and 0.6: ê = 0.10, 0.36 and 0.63, half-widths about 0.16. At e = 0, ê read 0.10, as D213 expected. But M8 alerted once: e0-f0 at the week-5 evaluation, with an upper bound of −0.056 that excludes the true 0 |
| 8 | all | open | Every log comes from `bundle-aa8cfa983572`, and the serving code is unchanged since the commit. The image digest and `make test` come in step 8 |

### Findings for the manager

1. **The thresholds treat half A as the truth, so half B's own sampling differences become alerts.** The two-level
   null (D191) draws a half-B-sized pool from half A and compares it with half A. That adds the noise of one sample of
   B's size, but a real half B differs from A by two samples' noise: A's and B's. The missing part is large where
   counts are small. Among approved files, observed over expected defaults:

   | Segment | Half A | Half B |
   | --- | --- | --- |
   | Under-25s | 0.88 | 1.25 |
   | Thin-file | 0.93 | 1.09 |
   | Men | 1.10 | 1.18 |

   Half B's decline share is 9.93% against A's 9.42%, close to the 10.5% cap. This explains S0's 9 false M7 alerts
   and its decline-cap alerts. It probably also explains S4's 5 weekly episodes (S4's inputs are another stable draw of
   half B). The M7 levels are also per evaluation, while a segment's miscalibration persists across evaluations: one
   cause gives an alert at every evaluation.
2. **M8 is judged on immature cohorts.** D181 says M8 reads matured reviewed cohorts, but `alerts.evaluate_monthly`
   applies its fixed rules at every evaluation. At week 5 the interval is too short of data to be right: it excluded
   the true e = 0.
3. **S4 was detected faster than predicted.** A 50% rise in a half-of-the-book segment shows up at the first
   evaluation after the change under the central schedule. The 15–25 week window in D187 #5 was too conservative.
4. **Two scenario premises were wrong.**
   - S2: young applicants without a bureau record are approved at about the same rate as young applicants with one,
     so tripling and thinning the young group changes the age ratio by almost nothing. The scenario does not test
     fairness monitoring.
   - S3: a lost bureau feed lowers reviews slightly instead of raising them. The D53 route does not behave as
     D187 #4 assumed. Only M2 sees the loss, in week 9 and cleanly. That is the S3 incident's real lesson: the
     decision mix cannot tell a lost feed from nothing.
5. **S1 crosses the age floor.** On Kaggle's `application_test`, the estimated age ratio falls to 0.745–0.750 in
   weeks 18–21. That is a real reading on a real shifted population, not a scenario artefact. The PD distribution
   barely shifts (week-1 PSI 0.012, mean PD 7.5% against 7.9%), so M4 is late.
6. **The fairness estimator is off by up to 0.016 on half B,** against −0.001 on half A. The true age ratio on half
   B's draws is 0.778 against half A's 0.812, and the model-based estimate (about 0.79) does not follow it. With about
   1,000 under-25 repayers per scenario, part of this is noise in the truth itself.
7. **A gap in the harness, found in this step.** A review torn between the service's two writes is not detected:
   `check_forms` checks decisions only. It happened twice in S2. The first time, the process was killed for lack of
   memory (four runs on the 4 GB VM reached their review phase together). The second time it was my error: scoring and
   reviews ran in one call, the review phase restarted its time budget, and the call's hard limit killed it. Both times
   the folder was set aside (`_checks/S2_torn*`) and S2 rerun from scratch (D218). The rerun matched the first S2's
   alerts and performance exactly; only per-request server times differ. The fix (compare review lines too) changes
   guarded code, so it waits for the review (proposed D229).

### Runtime and disk

Scoring took about 1 h 40 min of wall time in 150 s calls (four scenarios in parallel, then S1 and the S2 reruns).
Monitoring takes 7 s and 1.8 GB per run; reports take seconds. Disk: 3.4 GB for S0–S4 and the variants, plus 0.9 GB of
scratch in `_checks/` (deletable). `data/models/phase9/` is 5.2 GB in all.

### Checks

`make check-reports` reproduces `monitoring_S0`–`S4`, `monitoring_reference` and `monitoring_thresholds`. The frozen
configs are unchanged.

### Next

The manager's review of step 6. Step 7 (runbook and incident) is not started.

## Step 6c — corrections and the second reading (10 December 2026)

**Done when (`docs/39`):** torn reviews are refused and every stored log passes; M8 never alerts on an immature cohort
(test) and the v1 reading still rebuilds unchanged; `configs/monitoring_v2.yaml` frozen with its validation report,
fitted on half A only; every scenario has its second reading next to the unchanged record; `make test`, `make lint`
and `make check-reports` green. **Met.** Reports: [`reports/monitoring_thresholds_v2.md`](../reports/monitoring_thresholds_v2.md)
and `reports/monitoring_S0_v2.md` … `monitoring_S4_v2.md`.

**The record is unchanged.** `configs/monitoring.yaml` (fingerprint `7053dd9a…`), the v1 monitor outputs and the six
step 6 reports are byte-identical (`git diff` empty; `check-reports` reproduces them). Rerunning `make monitor` on S0
under v1 with the new code gives identical statistics, performance, alerts and episodes. No scenario was rescored.

### What changed

| Piece | Change |
| --- | --- |
| `monitor/replay.py` (D229) | `check_reviews` compares every review (decision id and outcome) between SQLite and the JSON lines and refuses a difference, with the recovery instruction (move the folder aside and rerun the scenario). `check_forms` now calls it, and the review phase checks the log before and after posting |
| `monitor/performance.py`, `run.py` (D233) | `performance(..., m8_matured_only=True)` counts only reviewed files of cohorts at least 52 weeks old; an earlier evaluation writes `matured_files` 0 and nothing else, so M8 cannot alert on it. Switched on by `m8.matured_only` in the v2 config; v1 does not have it, so the record's path is unchanged. `make monitor` gains `--config v1\|v2\|<path>` (default v1) |
| `monitor/nulls.py` (D232) | `three_level_rows`: A* (half A's 23,064 rows, drawn with replacement), then the half-B-sized pool from A*, then the weeks. `series_rows(levels=3)` uses it; the two- and one-level draws are unchanged (test). `c_of`: the calibration factor per review route of a set of rows, used on each series' A*. `catch_halfwidth(three_level=True)` draws the files from the band of an A* per replicate |
| `monitor/thresholds_v2.py` (new; `make monitor-thresholds-v2`) | Step 4's procedure from `monitor/thresholds.py` (the same `fit_weekly`, `fit_monthly`, `validate`, `family_shares`, budget, floors, calibration weeks) on three-level nulls in `data/models/phase9/nulls_v2/` (598 MB): fit 10,000, validation 5,000, one-level 2,000, new seeds 1100 / 2100 / 3100. Chunks are written whole by rename, so four workers shared the work (21 minutes of compute, about 8 minutes of wall time). Writes `configs/monitoring_v2.yaml` (fingerprint `559a1ada…`) and `reports/monitoring_thresholds_v2.md/.json` |
| `monitor/report.py` (D234) | `--version v2` reads `<scenario>/v2`, `<scenario>/v2/slow` and `S0/<variant>/v2`. The committed rules (`monitor/expected.py`, unchanged since `4a8b44d`) are applied by mapping their folders (`second_reading`), not by changing them. It writes `reports/monitoring_<S>_v2.md/.json`, labelled post hoc, with the record's result and what changed beside each row. The v1 files are untouched, so the second reading has its own files |
| `scripts/check_reports.py`, `Makefile` | `monitoring_thresholds_v2` and `monitoring_S0_v2` … `S4_v2` in `make check-reports`; `make monitor-thresholds-v2` |
| Tests | Torn review refused by the check, by `check_forms` and by the review phase; M8 alerts on an immature cohort under v1 but not under D233, and can alert once matured, with M7 and M9 unchanged; the three-level draw (A* first, v1's draws unchanged, wider by the expected factor on a mean); `c_of` by hand; the v2 config's fingerprint, settings shared with v1, and validation; the second reading's folder mapping and comparison lines; the v2 report builds beside the v1 one without touching it |

### D229 on the stored logs

Every stored log passes: S0 (2,580 reviews), its variants e0-f0, e0.6-f0 and e0.3-f0.1 (2,580 each), S1 (none), S2
(2,673), S3 (2,627), S4 (2,564), smoke and smoke/e0-f0 (205 each), requests included. The two torn S2 runs kept in
`_checks/S2_torn` and `_checks/S2_torn2` are refused, each on its one missing review line.

### Thresholds v2: what the third level does

Spreads over null weeks 13–26:

| Statistic | One-level SD | Two-level SD (v1) | Three-level SD (v2) | v2 / v1 |
| --- | --- | --- | --- | --- |
| 13-week estimated age ratio | 0.0117 | 0.0171 | 0.0211 | 1.23 |
| 4-week decline share | 0.0033 | 0.0038 | 0.0043 | 1.13 |
| PSI of PD | 0.0021 | 0.0023 | 0.0025 | 1.07 |

M7's observed over expected, auto-approved files, null series only:

| Segment | Evaluation | SD v1 | SD v2 | v2 / v1 | Alert level (lower bound) v1 → v2 |
| --- | --- | --- | --- | --- | --- |
| Thin-file | 9 / 25 / 53 | 0.179 / 0.098 / 0.088 | 0.194 / 0.124 / 0.115 | 1.08 / 1.26 / 1.31 | 1.040 → 1.078 / 1.036 → 1.112 / 1.046 → 1.123 |
| Men | 9 / 25 / 53 | 0.134 / 0.074 / 0.066 | 0.144 / 0.090 / 0.084 | 1.07 / 1.21 / 1.27 | 1.182 → 1.209 / 1.194 → 1.230 / 1.196 → 1.237 |
| Under-25s | 9 / 25 / 53 | 0.316 / 0.171 / 0.153 | 0.342 / 0.216 / 0.203 | 1.08 / 1.26 / 1.33 | 1.064 → 1.108 / 1.079 → 1.198 / 1.086 → 1.227 |

The widening is largest where `docs/39` said it would be: slow, small-count statistics late in the run. It is about
1.2–1.3, not the √2 of the manager's back-of-envelope check, because the weeks' own noise is common to both nulls. The
common rank levels barely move (alert 0.998843 against 0.998821); each statistic's null quantile widens. One level now
sits below a fixed limit: the 13-week age ratio's budget alert is at 0.7437, under the 0.75 floor (v1: 0.7573), so
the floor (D98) fires first.

**Validation on fresh three-level series** (never used to set a level), with v1's levels applied to the same series:

| Check | v2 | v1's levels |
| --- | --- | --- |
| Weeks with any alert, weeks 13–26 | 5.59% | 11.13% |
| Weeks with any warning, weeks 13–26 | 24.10% | 36.30% |
| False-alert episodes per 13 weeks, weekly monitors | 0.64 | 1.04 |
| False alerts per 13 weeks, all monitors (D175: at most 1) | **0.86** | **1.74** |
| M7: evaluations with any alert, mean / worst | 6.96% / 7.74% | 21.78% / 25.36% |

So under the null that includes half A's noise, v1 would have spent its quarterly budget almost twice over, M7 three
times over. Every budget family alerts above the 0.05% floor (M2 2.76% of null weeks, M3 2.18%, the rest 0.09–0.28%).

**D193 under v2.** The band's *c* draws (each the *c* of one fit series' A*) have the same 95% range as v1's (1.035 to
1.337, against 1.035 to 1.333). The half-width of ê with files drawn from an A* per replicate does not reach 0.15 at any
size in the grid: 0.181 at 1,200 files, 0.164 at 3,000 (v1: 0.150 and 0.124). The two figures answer different
questions. v2 copies a scenario on half B, whose roughly 1,000 band files are reused many times, so their own make-up
adds spread that more files cannot remove. v1 copies fresh applicants, as in production. D187 #7's 1,200 files stays
the production figure (D241); it is not edited.

### The second reading, row by row

Post hoc, not a test (D234): S0 motivated v2, so S0 cannot test it. Under v2 the monitors were run on every stored log
and the slow schedules, without rescoring (about 7 s and 1.8 GB each, one at a time).

| Row | Scenario | Record (v1) | Second reading (v2) | What changed |
| --- | --- | --- | --- | --- |
| 1 | S0 | **FAIL** | **FAIL** | Weekly episodes 2 → 1. M7 alerts 9 → 2 (thin-file at evaluation 5, men at 13). The decline cap (fixed) still fires in weeks 16–18: a true reading (D235), which the committed rule counts as a failure |
| 2 | S1 | **FAIL** | **FAIL** | M3 week-1 alerts 15 → 14 of 20 (BUR_ACTIVE_DEBT_RATIO drops out). Still no M4 alert in week 1 and no decline-change alert; the age floor (fixed) is crossed in 4 weeks, as before |
| 3 | S2 | **FAIL** | **FAIL** | Nothing: the premise was wrong, and thresholds cannot change that |
| 4 | S3 | **FAIL** | **FAIL** | Nothing: M2 still alerts in week 9 on the bureau inputs; reviews still fall |
| 5 | S4 | **FAIL** | **FAIL** | Overall M7 first alert 17 → 21. The segment is still caught at evaluation 13 (the rule allows the evaluations of weeks 17–25). Weekly episodes S4 5 → 4 against S0 2 → 1 (the rule allows S0 + 2): S4's are all M2 missing-rate changes, each just over its level |
| 6 | S0, S2, S3, S4 | **FAIL** 3 of 4 | **FAIL** 3 of 4 | Nothing: no threshold is involved |
| 7 | S0 | **FAIL** | **pass** | The one M8 alert (e0-f0, evaluation 5) is gone: that evaluation is now "not matured". Coverage and the D213 reading hold; intervals barely move (e0-f0: ê 0.099, [−0.078, 0.242]) |
| 8 | all | open | open | Step 8 |

**Second reading: 2 of 11 pass, 8 fail, 1 open** (record: 1 of 11). v2 removes most of what `docs/39` called defects
(false M7 alerts, the M8 artefact). It changes none of the wrong predictions, as it should not.

### Row 6 in context (finding 9; report only)

A bootstrap over each scenario log's applicants (about 20,700 in S0, each with all its rows; 2,000 replicates):

| Scenario | Estimated minus true | SD of the difference | 95% range |
| --- | --- | --- | --- |
| S0 | +0.0162 | 0.0087 | −0.0005 to +0.0339 |
| S2 | +0.0146 | 0.0093 | −0.0031 to +0.0328 |
| S3 | +0.0058 | 0.0087 | −0.0116 to +0.0223 |
| S4 | +0.0100 | 0.0087 | −0.0066 to +0.0266 |

In S0 the true ratio itself has an SD of 0.018 and the estimate 0.016. D187 #6's tolerance of 0.01 is about 1.1 SD of
the difference, so even an unbiased estimator would fail it about a quarter of the time. All four differences are
positive, though, and S0's is 1.9 SD: on half B the estimator also reads high (half B's under-25s default more than
their PD says, O/E 1.25). The four scenarios share half B, so they are not four independent checks (D242).

### Checks

- `make lint`: all checks passed. Tests: 292 passed, 9 skipped; the lock-file test fails on the VM as before (needs
  uv and every extra), so it was deselected there.
- `check-reports`: `monitoring_reference`, `monitoring_thresholds`, `monitoring_S0`–`S4` reproduce unchanged;
  `monitoring_thresholds_v2` and `monitoring_S0_v2`–`S4_v2` reproduce (about 2 minutes for the thirteen).
- `configs/monitoring.yaml` and `configs/monitoring_reference.json` unchanged; nothing under `src/credit_risk/serve`,
  `configs/phase7.yaml`, the bundle or the Dockerfile changed.

### Next

The manager's review of step 6c. Step 7 (runbook and incident, written against v2, D237) is not started.

## Step 7 — the runbook and incident 001 (10 December 2026)

**Done when (`docs/40`):** the runbook covers every alert source of thresholds v2 (test), with first checks, who
decides and D195's actions, and D246–D247's false-alert patterns and reading rules; the S3 incident is told from
detection to action items, with impact numbers from `reports/incident_001.json`, reproduced by `check-reports`; the
model card has a monitoring section; tests, lint and `check-reports` green; v1, v2 and `expected.py` unchanged.
**Met.** D243–D248 recorded as accepted (decision log, section AD).

### What was built

| Piece | What it is |
| --- | --- |
| [`docs/runbook.md`](runbook.md) | Roles (on-call engineer, owner, upstream feed owner); how to run monitoring with `--config v2`, live and replay; alerts, warnings and episodes; the three correctness failures and how a feed loss is confirmed; one entry per alert source (19, each tagged), with what it measures, its v2 level, what the scenarios showed, first checks in order, who decides and the allowed actions; the three false-alert patterns; the reading rules; a weekly routine |
| `tests/test_runbook.py` | Every budget family, fixed limit, the M7 monthly family, the reported M3 inputs and M9 in `configs/monitoring_v2.yaml` has an entry, and no entry is orphaned; every entry has measures, scenarios, first checks, who decides and actions. It failed once while writing: the two fairness floors had no "measures" line |
| `monitor/incident.py` → [`reports/incident_001.md`](../reports/incident_001.md) | S3's numbers from stored data, no rescoring (D249): the affected applications from the S3 hook replayed with its seeded draw on the stored plans (all logged with BUR_NO_RECORD = 1, checked); their full-record decisions from 197,200 stored decisions of the same bundle (determinism checked: one decision and one PD per applicant); decision transitions, PD shift, routes, outcomes and money; and the S3 log rebuilt with full records and run through `monitors.weekly` and thresholds v2, which attributes each alert to the lost feed or to the weeks' own draws (the as-sent statistics recomputed this way equal the stored ones). 15 s, 2 GB; in `make check-reports` |
| [`docs/incident_001.md`](incident_001.md) | The postmortem: summary, timeline, detection, impact, root cause, what the runbook would have done under D195 week by week, what went right and wrong, six action items with owners |
| `docs/model_card.md` | A monitoring section (what is watched, thresholds, scenarios, the record and its causes as D245, what it caught and missed) and four monitoring limitations |
| Tests | Plus 2: the incident finds exactly the applications sent without bureau records (synthetic bundle, the real hook, checked against the log); impact counts and prices transitions by hand |

### Findings

1. **S3's decision-mix alerts in week 9 were not detection (D252).** Rebuilt with full records, week 9 still declines
   12.40% (12.60% as sent) and its mean PD is 0.0863 (0.0876): that week's own draw raised the M4 and M5 alerts. What
   the loss itself caused, weeks 9–26: 162 M2 alerts (9 bureau inputs every week), 18 M3 alerts (BUR_ACTIVE_DEBT_RATIO
   every week), the decline cap in weeks 9–12 and 21–24 (with full records it stays under 10.5%), and one M5 change.
   So "nothing in the decision mix" (`docs/40`) needs one correction: the cap crossings were the loss's. It pushed a
   book already near the cap over it.
2. **Why reviews fell.** The bureau-history review route (D116) went from 59 files to 1 among the affected. A decline
   led by the hidden bureau group goes to review; without bureau records nothing is led by it. D187 #4's premise
   assumed the opposite.
3. **The loss was cheap here.** 595 of 9,291 affected decisions changed (6.4%), in both directions. At the model's own
   full-record PD the loss cost 0.56 per 1,000 of principal on those applications; on actual outcomes the change is
   +0.14 (95% interval −1.07 to +1.31). A pause, which D195 allows on a confirmed feed loss, stops all lending.
   Proposed for the owner: revisit the pause for a partial loss (D251).
4. **The clearest signal only warns.** BUR_NO_RECORD's PSI went from 0.0002 to 0.34 in week 9, but it is not among
   the 20 alerted inputs (D203). In the log, the share with no bureau record went from about 14–15% to about 40%.
5. **The service has no pause switch**, so the runbook's "pause scoring (503)" means stopping the service. **Live use
   has no outcome feed**, so M7–M9 run only on replays. Both are carried to Phase 10 (D253).

### Checks

- `make lint` green.
- Tests: 297 passed and 9 skipped on the VM; the lock-file test was deselected (it needs uv).
- `check-reports`: `incident_001`, `monitoring_reference`, `monitoring_thresholds`, `monitoring_thresholds_v2`,
  `monitoring_S0`–`S4` and `monitoring_S0_v2`–`S4_v2` all reproduce.
- `configs/monitoring.yaml`, `configs/monitoring_v2.yaml`, `configs/monitoring_reference.json`, `expected.py` and
  everything that decides are unchanged.

### Next

The manager's review of step 7. Step 8 (the owner runs S0–S4 against the container on the Mac) is not started.

## Step 8a — the owner's container run, prepared (11 December 2026)

**Done when (`docs/41`):** the runbook and incident carry D255 and D256 (test); the comparison module, the run script
and the owner's checklist exist; the dry run passes and catches a planted difference; tests, lint and `check-reports`
green; nothing that decides and no step 6 log changed. **Met.** D254–D257 recorded as accepted (decision log,
section AE).

### What was built

| Piece | What it is |
| --- | --- |
| `docs/runbook.md`, `docs/incident_001.md` (D255, D256) | Section 3 rewritten: a partial feed loss never pauses; the same-day message to the owner with the window and the decision ids (a query given); re-decision of affected declines and reviews when the feed is back; a total loss (at least 95% of a whole day's decisions with no bureau record, D258) still pauses. The block rule and the false-alert patterns are labelled "set after the scenarios". The incident's runbook table and action item 4 follow. A new test holds section 3 to D255 |
| `monitor/container.py` (`make monitor-container-check`) | `check <S>`: plans, requests (missing or extra), model version, decisions, routes, reasons, PD (within 1e-12, Phase 8's `api_check` tolerance), inputs and contributions, reviews, both log forms (`log.same`), torn requests and reviews (`check_forms`), latency of one-applicant requests (per week and over the run, against 2,000 ms), and the v2 monitor outputs against step 6's (identical except M1 latency); writes `container/<S>/check.json`. `report`: the check files, `run.json` and `owner_checks.json` → `reports/monitoring_container.md/.json` in seconds; D187 #1's container part and #8 stay open until all five scenarios and the owner's checks exist. `officer`: an applicant reviewed in S0 that the officer page offers (102590) |
| `scripts/phase9_container_run.sh` | One scenario, start to end, resumable: the image as `crs-p9-<S>` with `container/<S>` as `/data` (the image's own command, its standard output appended to `/data/decisions.jsonl`, D259); `/health`; `/version` must be the served bundle (`run.json` records the image id, its repository digests, Docker and the host); score and reviews through `--url`, locked to the 8a commit; the container stopped; the monitors under v2; the comparison. `SERVER=local` runs a local `python -m credit_risk.serve.api` instead (the VM dry run). Written for macOS's bash 3.2 |
| `scripts/phase9_owner_checks.sh` | D187 #8: `make test`, `check-reports serving_parity`, the image's id and repository digests, the screenshot; writes `container/owner_checks.json` |
| [`docs/42_phase9_step8_owner.md`](42_phase9_step8_owner.md) | The owner's checklist for 8b: what it proves, prerequisites, the five runs, what to do when a run stops, is torn or fails, the officer screenshot on a separate container, the owner checks, what to send back, the commit |
| Tests | Plus 3: two runs of one plan pass the check, while a changed decision, a missing request, a PD 1e-9 off and a torn review each fail (a PD 1e-15 off passes); the report stays open until every scenario and the owner's checks exist, and judges the digest; section 3 states D255 |

### The image and its digest (task 2)

`9516e7a99a36` is the ECR manifest digest of `credit-risk-service:aa8cfa983572` as pushed by `deploy/aws/up.sh` in
Phase 8 (`reports/aws_session.md`: `credit-risk-service@sha256:9516e7a99a36f260706d…`). The ECR repository was deleted
at teardown, but a pushed local image keeps that value in its `RepoDigests`. The checks therefore read
`docker image inspect … RepoDigests` on the existing image and never rebuild. If the image is gone, `make image` builds
a new one; its digest is then reported, not passed (D262).

### Dry run on the VM (task 4)

There is no Docker on the VM. The script ran with `SERVER=local` (a local service on port 8765, two workers, its
standard output appended to the log folder as in the container) on `smoke-http` (one week, 200 applicants,
10 one-applicant requests), against an in-process `smoke-http` run with its own v2 monitors:

| Check | Result |
| --- | --- |
| Version | `cat_C-s42/policy-a524b440/bundle-aa8cfa983572`, bundle `aa8cfa983572` |
| Requests, decisions, routes, reasons | 200 of 200; 0 missing, 0 extra, 0 differ |
| PD | identical in 200 of 200 (largest difference 0) |
| Inputs, contributions | identical |
| Reviews (e0.3-f0) | 6 of 6 identical |
| Both log forms, torn | identical; none |
| Monitors (v2) | statistics, alerts and performance identical (M1 latency aside) |
| Latency, one-applicant | p99 132 ms, median 76 ms (10 requests; a local service, not the container) |
| Rerun of the finished scenario | skipped the server, reran the monitors and the comparison: pass |
| Planted difference (one approve set to decline in a copy) | **FAIL** on answers and on the two forms; exit 1 |

### Findings

1. **The JSON-lines form of the container's log needs a redirect.** In the image the JSON lines go to standard
   output, which `docker logs` keeps but the harness cannot read as a file. The script appends it to
   `/data/decisions.jsonl` with the image's own command (D259). The image itself is unchanged.
2. **The host reads the container's SQLite only when the service is idle.** The harness sends one request at a time,
   and the service opens and closes a connection per operation (D149), so between requests nothing holds the database
   open. The full comparison runs after the container is stopped.
3. **The step 6 logs are unchanged.** Their database files date from 10 December, their WAL files are empty, and the
   decisions and reviews count as before (52,000 each; 2,580, 0, 2,673, 2,627, 2,564 reviews). Read connections update
   the `-shm` file's time. `log.read` opens read-write on purpose (WAL readers need the `-shm` file), which can
   checkpoint a WAL left by a writer; that changes no content, and every step 6 report still reproduces. 8a read the
   step 6 logs read-only only.
4. **The latency 8b measures is latency without load:** one client, requests one after another. D16's load figure (10
   clients) is Phase 8's measurement (727 ms in the Mac container); 8b judges D187 #1's per-week p99 rule.
5. **The serving-parity time on the Mac is not recorded anywhere**, so the checklist says only that it takes a while.

### Checks

- `make lint` green.
- Tests: 300 passed and 9 skipped on the VM; the lock-file test was deselected (it needs uv).
- `check-reports`: all 14 existing reports reproduce (`incident_001`, `monitoring_reference`, `monitoring_thresholds`,
  `monitoring_thresholds_v2`, `monitoring_S0`–`S4`, `monitoring_S0_v2`–`S4_v2`). `monitoring_container` joins after 8b
  (one line in `scripts/check_reports.py`, in the manager's review of 8b).
- `git diff` is empty for `configs`, `src/credit_risk/serve`, `expected.py`, the Dockerfile and `reports`.

### Next

The manager's review of step 8a. Then 8b on the Mac (`docs/42`), from the owner's 8a commit.


## Step 8b — S0–S4 through the served image (owner, 14 December 2026)

**Done when (ADR 0014, `docs/43`):** same answers as step 6; latency judged on the container; reports reproduce; D187
row 8's checks. **Met; accepted by the manager (D270, `docs/44`).** The owner ran it on the Mac from commit `79c5ce3`,
following `docs/42` and `docs/43`.

| Check | Result (`reports/monitoring_container.md`) |
| --- | --- |
| Decisions | 52,000 per scenario, 0 missing, 0 extra |
| PD | 260,000 of 260,000 bit-identical to step 6 |
| Inputs, contributions (D264) | 0 rows differ in every scenario; largest difference 0.0 |
| Decisions, routes, reasons, reviews | identical (reviews 2,580 / 0 / 2,673 / 2,627 / 2,564) |
| Both log forms, torn | identical; none |
| Monitors under v2 | identical apart from summation order (at most 4.5e-13) |
| p99, one-applicant requests | 111 / 110 / 107 / 106 / 108 ms; worst week 228 ms; limit 2,000 ms |
| D187 #8 | digest `9516e7a99a36` (with the ECR entry); `make test` 356 passed, 1 skipped; serving parity reproduces |
| The record (D267) | the ten step 6 log files hash identically before and after |
| Time | about 14 minutes a scenario (scoring about 650 s at 4.8 requests a second, reviews about 2.5 minutes) |

**Findings:**

- **The 8a script stopped on S1** (D269): it took `targets.parquet` as the sign that scoring was finished, and S1 has no
  outcomes. The manager fixed the check in the working tree, during 8b. Three restarts of S1 sent nothing.
- **The first officer screenshot showed a refused key.** The page and the container had different keys. It was retaken
  with the container's own key: applicant 102590, review, PD 11.7%, four reasons, a reviewer's outcome recorded
  (`docs/img/officer_phase9.png`). This is the same decision, PD and reasons as in S0's log.

## Step 9 — Phase 9 closed in writing (14 December 2026)

**Done when (`docs/44`, D272):**

- the Phase 9 report, model card, README and this file are written;
- lint is clean, the tests are green on the VM, and every report reproduces;
- the record checksums are unchanged;
- the decision log is updated.

**Met.** D270–D272 are recorded as accepted (decision log, section AG).

### What was written

| Document | What changed |
| --- | --- |
| [`docs/45_phase9_report.md`](45_phase9_report.md) | The Phase 9 report. It leads with the missing outcome feed (D253), then covers: the record (2 of 11, each failed row with its cause); the second reading (3 of 11, post hoc); thresholds v1 and v2; what was caught and missed; incident 001; the container run; and what Phase 10 inherits. Every number names its report |
| `docs/model_card.md` | Monitoring section: the outcome-feed limitation first, the record at 2 of 11 (D271), and the container result; plus a limitation line. Version line: Phase 9 step 9 |
| `README.md` | Phase 9 status, the monitoring commands, the layout (`monitor/`, the runbook, the incident, the configs), the roadmap (Phase 8 complete, Phase 9 complete pending review), and a limitation |

### What was fixed

| Fix | Where | Test |
| --- | --- | --- |
| Stored logs are read with SQLite `immutable=1` wherever they are only read (item 50) | `monitor.log.read(…, immutable=True)`, used by `run`, `incident`, `thresholds`, `reference` and `container`. A log whose WAL still holds rows is refused, because `immutable` ignores the WAL. The replay harness's reads of a live log are unchanged | `test_a_closed_log_is_read_immutably_and_a_log_with_rows_in_its_wal_is_refused`: the same frame as a normal read, no `-wal` or `-shm` created, the file's bytes unchanged, and a writer's unmerged row refused |
| The run script's completion check (D269) | `scripts/phase9_container_run.sh`, `scored()` | `tests/test_phase9_run_script.py` (8 tests). Complete with and without outcomes, and with a rejected request. Not complete for an empty folder, a missing request, missing targets when outcomes exist, a plan short of the scenario's weeks, or another scenario's log |
| The review line printed "original unchanged: None" | `monitor.replay`. It now reads "n/a (the reviews go into this log)". The stored value stays `null` | — |
| A stray monitor table row after "monitors under thresholds v2" | The run script now prints the alert counts and the output line | — |

### Findings

1. **"None" was not about URL mode.** The before-and-after hash compares the scenario's own log, and the default reviewer
   variant posts into that log, so the check cannot apply in-process either. The printed line now says so; the stored
   `reviews.json` values are unchanged.
2. **The Evidently drift page for S1 (D188, D195) was never built.** D195 put it in as an illustration outside every
   record, in its own environment. No step brief scheduled it, and nothing depends on it. The report lists it for
   Phase 10, to build or drop (D274, proposed).
3. **`immutable=1` is safe only for a closed log**, so it is an explicit option, not automatic. Every stored log
   qualifies: their WAL files are empty, and `replay.checkpoint` truncates the WAL after an in-process run. The
   rerun of S1's monitors from its stored log under v2 gave identical statistics, alerts and episodes, and left the
   log's `-shm` time unchanged.
4. **The runbook's replay example wrote into the record.** Its `make monitor … --name S3/v2` would have rewritten
   S3's stored v2 outputs, which the second reading and the incident read. The outputs would come out identical, but
   the stored runs are never written (D257). The example now uses a scratch name (`_checks/S3_v2`) and says why; so
   do the new commands in the README and the report. `tests/test_runbook.py` still passes.
5. **The report reads at most what the committed reports say.** Each row's cause is D245's table in `docs/40`, and each
   number cites its report. One reading needed care: S1's age floor was crossed in weeks 18–21 (`S1/alerts.parquet`);
   the model card's "after 18 weeks" is the same fact.

### Checks

- `make lint` clean (`ruff check src scripts tests app`).
- Tests on the VM: 309 passed and 9 skipped (packages the VM lacks: lightgbm, streamlit, mlflow), with the lock-file
  test deselected as in 8a (it needs the full model environment; the owner's). 8a's 300 plus the 9 new tests.
- `check-reports`: all 15 Phase 9 reports reproduce:
  - `monitoring_container`, `incident_001`, `monitoring_reference`;
  - `monitoring_S0`–`S4` and `monitoring_S0_v2`–`S4_v2`;
  - `monitoring_thresholds_v2`, `monitoring_thresholds`.

  The Phase 4–8 reports import no monitoring code; the owner runs them on the Mac.
- The record: the ten step 6 log files hash as in `docs/43`.
- `git diff` is empty for `configs`, `src/credit_risk/serve`, `expected.py`, the Dockerfile and `reports`.

### Next

The manager's closing review (`docs/46`). Then the owner opens the pull request from `feature/phase9-monitoring`.
