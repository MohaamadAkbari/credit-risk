# P01 Credit Default Risk — Manager's review of Phase 9 step 2, and the brief for step 3

*9 December 2026. Manager. Reviewed: commit `757182c` (halves, log reader, reference profile), `docs/35`,
`reports/monitoring_reference.md`, `configs/monitoring_reference.json`, `src/credit_risk/monitor/`,
`tests/test_monitor.py`, the wiring (`Makefile`, `scripts/check_reports.py`, `.dockerignore`) and D196–D199. Checked
against the Phase 8 parity cache, the halves, and the policy code (`credit_risk.policy.rules`).*

## Verdict

**Step 2 is accepted. D196–D198 are accepted, and D199 is accepted with its method specified (D201). Step 3 can
start.** The step met its "done when": one reader, two log forms, 0 differences on 23,064 decisions, and halves locked
by fingerprint. It also proved more than was asked: every logged decision was re-scored from its logged inputs to the
same PD, decision and reasons. The decision log is now shown to be enough to explain any decision again, which D147
had only asserted. Two catches stand out: the image would have changed (D197), and the reader would have broken on a
bundle whose model reads fewer features than the service logs (D196).

Below are one statistical issue that needed a decision, one pre-registration point to settle before any scenario
runs, and one process lapse.

## Findings

1. **D199 is necessary, not optional.** I recomputed the review band's calibration factor *c* (observed defaults over
   Σ PD) by half:

   | Review band | Files | Observed | Σ PD | *c* | z (Poisson) |
   |---|---|---|---|---|---|
   | Half A | 1,069 | 192 | 161.6 | 1.188 | +2.4 |
   | Half B | 1,028 | 163 | 154.3 | 1.056 | +0.7 |
   | All of validation | 2,097 | 355 | 316.0 | 1.124 | +2.2 |

   Half A's bootstrap 95% interval is [1.03, 1.34] (standard error 0.078). The difference between the halves is
   noise-sized, but it is large enough to matter. Using A's 1.19 on B, a reviewer who catches nobody (*e* = 0) would
   read as catching about 11%. A fixed *c* would make D187 #7 fail for the wrong reason. **D201.**

   *Disclosure:* to check this I looked at half B's review-band outcomes. ADR 0014's own scoping had already used all
   of validation. Nothing in this review uses B's numbers to set a threshold or change a prediction (D187 stands),
   and B stays the scenario pool.
2. **The model under-predicts just below the cutoff.** On validation, files with PD in (0.14, 0.18] default at 18.4%
   against 15.9% predicted (2,369 files); every other PD bin is within about one point. Overall calibration is fine
   (observed / expected 1.02–1.03), so Phase 6's decile check could not show this. It is why *c* > 1 in the band. It is
   a model finding, not a monitoring one. The system is frozen (D132), so it is carried to Phase 10 with the
   challenger: recalibration near the cutoff. **D202.**
3. **D187 #2 names features that are not alerted.** The prediction for S1 says M3 alerts on "the term and enquiry
   features D41 named". D180's importance rule picked the 20 alerted features. `CREDIT_TERM` is among them; the
   bureau-enquiry features (`AMT_REQ_CREDIT_BUREAU_*`) and `NAME_CONTRACT_TYPE` are not. The prediction was written
   before the alerted set existed and S1 has not run. So the clause is clarified now, in the open, rather than judged
   later against a rule it could not meet. **D203.** The selection rule stands: drift in a feature the model barely
   uses matters less, M2 still watches every feature's missing rate, and M4 catches any drift that moves the score.
4. **The policy defines the risk scaling, so use its code.** `PolicyEconomics.catch` in `credit_risk.policy.rules`
   gives *e*·min(1, PD / break-even), with a break-even of 0.167 under the frozen economics, below the cutoff of 0.180.
   So *s* = 1 at the cutoff, as D193 says, but the scaling is relative to the break-even, not the cutoff. Step 3 must
   call that function rather than re-derive it, and a test must hold the two together.
5. **Process: the engineer ran `git stash` and `git stash pop` in the owner's working tree** to compare a test before
   and after the change. It worked and nothing was lost, but the owner's uncommitted work is not the engineer's to
   move. **D204.**
6. **A small recovery gap.** If reference scoring is interrupted between the SQLite write and the JSON line, the two
   forms differ, and resuming will not repair them. The forms gate then fails, which is the right signal. The fix is
   to delete both files and rerun (about 3 minutes). Say so in the module docstring and in `docs/35`.
7. **Checked and fine:**
   - **Halves:** they keep persons whole (test), the default rates are equal (8.08% and 8.07%), and they are locked.
   - **The Mac fix is in the commit:** "below 1e-15", the profile's SHA-256 unchanged, and the JSON already
     reproduced on the Mac.
   - **The full suite:** 234 passed. The one failure is the lock test, which needs the training libraries the VM
     lacks; CI has them.
   - **The 20 alerted features** are led by external-score variants (5 of 20 are correlated versions of one signal).
     D184's max-rank threshold handles the correlation for false alerts.

## Decisions

| ID | Decision |
|---|---|
| D200 | Step 2 accepted; D196 (reader order from the feature manifest), D197 (monitoring outside the image), D198 (machine-independent profile) accepted |
| D201 | **D199 accepted, specified:** in every bootstrap replicate of D191's two-level null, *c* is re-estimated per route from the replicate's half-A pool. ê and f̂ are computed with that replicate's *c*, and M8's interval is the percentile interval of the whole estimator over replicates. The interval therefore carries *c*'s noise and the half-to-half difference. D187 #7 is unchanged |
| D202 | Carried to Phase 10: the served model under-predicts in PD (0.14, 0.18] on validation (18.4% against 15.9%); recalibration near the cutoff goes with the XGBoost C challenger. Not acted on in Phase 9 (D132) |
| D203 | **D187 #2 clarified before any S1 run:** `CREDIT_TERM` (alerted) must alert under M3. The enquiry features and `NAME_CONTRACT_TYPE` are judged on M3's *reported* PSI against their own null at the warn level, so step 4 computes nulls for all 158 features (reported, outside the alert budget). Everything else in #2 is unchanged |
| D204 | The engineer never stashes, resets, checks out or cleans in the owner's working tree without asking. Before-and-after comparisons use a separate worktree (`git worktree add ../credit-risk-base HEAD`) or a copy |

## Step 3 — the monitors (engineer)

**Goal:** every statistic of M1–M9 computed from a `Log` (and, for M7–M9, a simulated outcome table), per window,
with unit tests on known values. **No thresholds and no scenarios**: those are steps 4 and 6 (C6, C7). Statistics
only, so step 4 can build nulls from them.

| Module | Contents |
|---|---|
| `monitor/stats.py` | `psi(p, q)` with a stated floor for empty bins (1e-4); missing-rate change; shares; the Poisson exact interval for O/E |
| `monitor/schedule.py` | The D178 schedules (central, slow) as data. `share_visible(age_weeks)` interpolates linearly in months between the table's points, from 0 at age 0. A month is 4.33 weeks |
| `monitor/outcomes.py` | Simulated outcome arrival: each granted defaulter's arrival week drawn from the schedule's inverse CDF, seeded per scenario and applicant; repayers confirmed at 52 weeks. Granted = approved, or reviewed and approved by the reviewer. Reviewer-declined files never get an outcome. The service never sees this table |
| `monitor/monitors.py` | `weekly(log, profile, mode)` returns a long table (window, monitor, statistic, value), built from **sufficient statistics** (counts and weighted sums per week), so a rolling window is computed by pooling, never by averaging ratios. Contents: M1 (p99 `server_ms` of one-applicant requests, found by counting decisions per request id; reasonless count; out-of-contract share; rejected requests from a harness count passed in); M2–M5 as D181; M6 over 13 weeks (D182, from the pooled weighted sums) |
| `monitor/performance.py` | M7 (O/E to date per cohort, overall and by the D181 segments, with the exact lower bound; AUC on cohorts at 52 weeks), M8 (ê, f̂ per route with `PolicyEconomics.catch`'s scaling and a given *c*, plus an interval function that takes *c* draws, D201), M9 (realised against expected profit with the existing profit code in `credit_risk.evaluate.profit` or `policy.rules`, not new formulas) |
| `monitor/run.py`, `make monitor` | Statistics for a log, written to `data/models/phase9/<name>/statistics.parquet`; no alerts yet |

**Tests (no Kaggle data):**
- **Stats and schedule:** PSI against a hand computation; the schedule at 0, 1, 6 and 12 months.
- **Outcomes:** the simulation is deterministic, and its arrival shares match the schedule within tolerance on
  10,000 draws.
- **Windows:** a rolling window equals the pooled computation, not the mean of weekly ratios. One-applicant requests
  are found correctly.
- **Estimators:** O/E and its bound on a constructed cohort. ê and f̂ recover *e* and *f* within tolerance on a large
  synthetic sample with known PDs and the policy's scaling. A test holds `PolicyEconomics.catch` and the estimator's
  scaling together.
- **Both log forms** give an identical statistics table (C5), with the tiny-bundle log of `test_monitor.py`.

**Sanity run on real data:** cut the half-A reference log into 11 pseudo-weeks of about 2,000 (by request order),
run `make monitor`, and add the table to `docs/35`. In-sample against its own reference, every PSI should be small
and the decision mix flat. This is a smoke test, not a null. Nothing is concluded from it.

**Done when:** `make test` and `make lint` are green; the sanity table is in `docs/35`; no threshold exists. Also fix
finding 6 (the recovery note). Then the manager reviews before step 4.

## Owner

1. If not done yet, rerun `make check-reports ARGS=monitoring_reference` on the Mac and confirm "reproduces".
2. Commit this review:
   ```
   git add docs
   git commit -m "Phase 9 step 2 reviewed (D200-D204); step 3 brief"
   git push
   ```
