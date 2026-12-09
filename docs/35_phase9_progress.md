# P01 Credit Default Risk — Phase 9 progress (engineer)

*Plan: ADR 0014 as amended (D176–D195). Reviews: `docs/33`, `docs/34`. Branch `feature/phase9-monitoring`.*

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
