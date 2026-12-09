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

### Next

Step 3: monitors M1–M9, the D182 and D183 estimators (with D199 if accepted), unit tests on known values.
