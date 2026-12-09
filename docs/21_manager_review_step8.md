# P01 Credit Default Risk — Manager's review of step 8: the test-fold code (E5)

*6 December 2026. Review of `credit_risk.policy.final` (`make policy-test`) and its rehearsal on
`feature/phase7-policy` (uncommitted), against the seven conditions of `docs/20_phase7_go_no_go.md`. I read the code,
the rehearsal output and the tests. I also ran the three code paths that only the real test run uses, on validation
rows, where stored predictions exist to compare with. No test data was read.*

## Verdict

**Ready for the single look once two must-fix items are done (F1, F2).** The code meets the seven conditions, and the
rehearsal runs end to end. The parts the rehearsal cannot reach were checked on validation and reproduce exactly. The
pre-registered gap rule is replaced, before the test is read, by one that allows for both folds' noise (D130).

## The conditions

| # | Condition | Met | Evidence |
| --- | --- | --- | --- |
| 1 | Only `final` reads the test fold, after the guard; refuses uncommitted changes | Yes | `test_fold()` is the only reader. `guard()` runs before any data is loaded and checks the fingerprint, the economics, an existing result and a dirty tree (tested). A live run here was refused permission, as it should be |
| 2 | The same code as validation | Yes | `confirm.measure()` serves both; the validation report reproduces after the refactor |
| 3 | CatBoost on the test fold: seed 42 predictions, SHAP-based D53 flags and reasons, false-decline sensitivity | Yes | On validation rows, `predict_proba` matches the stored predictions to 1.1e-16 |
| 4 | E5 benchmarks as D127 | Yes | The scorecard refitted in `final` matches Phase 4's validation predictions exactly (max difference 0); LightGBM C's `predict_proba` matches its stored predictions exactly (0) |
| 5 | The record | Yes, with F1 | Date, fingerprint, commit, environment, every number and the reading. A crash after the fold is read leaves no trace (F1) |
| 6 | Rehearsal reads no test data | Yes | `rehearsal_fold()` only counts the test rows (46,127); its predictions are out-of-fold training predictions |
| 7 | This review | — | This document |

## Findings

| # | Finding | Severity | Action |
| --- | --- | --- | --- |
| F1 | **A crash after the test fold is read leaves no record.** Nothing is written between `test_fold()` and the final `write_text`. A crash there, in the benchmarks or the report, would allow a silent rerun: a second look that nobody can see | **Must fix** | Write `reports/test_attempt.json` (date, commit, fingerprint) before `test_fold()`. The guard then refuses while an attempt exists without a result, unless the owner passes `--after-crash "<reason>"`, which is recorded in the result. A second look can still happen, but never unseen |
| F2 | **D119's gap rule is too strict**, as the rehearsal showed. It compares a test value with validation's interval alone, so with six measures about two runs in three show a false "gap". The rehearsal had one: default among auto-approved, −0.24 points [−0.55, +0.06] once both folds' noise is counted | **Must fix** (D130) | `reading()` takes its gaps from the two-sample differences. The D119-as-written column stays in the report for transparency |
| F3 | The rehearsal does not call the two `predict_proba` lines the real run uses | Should | Checked by hand here (exact). Have `--rehearse` call both on its sample, so future rehearsals cover them |
| F4 | Nothing stops the single look being taken outside the reference environment (D104). Inference reproduces on Linux, but the record should come from the Mac | Should | The guard refuses a platform other than macOS unless `--allow-platform` is given; the environment is recorded either way |
| F5 | With the frozen settings, LightGBM C declines a different share (10.9% in the rehearsal), so E5's comparison with it is at an unequal decline rate | Note | As D127 fixed it; the E5 table shows the decline rate beside every profit. D118 already gave the equal-rate comparison on validation |

## Decision D130: a gap is a significant two-sample difference

Written before the test fold is read; motivated by the rehearsal on training data, not by any test result.

- **A test-fold measure shows a gap from validation when the 95% interval of the difference excludes zero.** That
  interval combines both folds' noise: bootstrap half-widths for lift and the ratios, binomial for shares, each share
  over its own denominator.
- D119's rule as written (a test value outside validation's interval) is still reported, in its own column.
- What a gap means does not change: it is reported with a search for a cause, and **no setting changes**.
- **Why:** D119 treated validation's interval as fixed truth, but the test fold is a sample of the same size with the
  same noise. Under D119 most well-behaved runs would report a "gap"; under D130 about 5% per measure would.
- The validation reading of step 6 (out of fold against validation) found no gap under the strict rule, so it stands.

## Step 9, after F1 and F2 (and preferably F3 and F4)

On the Mac, in `.venv-lock`:

```bash
make policy                                      # regenerate reports/decision_policy.* on the Mac (the gap interval changed)
make check-reports ARGS="decision_policy"
python -m pytest -q && python -m ruff check src scripts tests
git add -A && git commit -m "Phase 7 step 8: test-fold code (E5), review fixes" && git push
make policy-test ARGS=--rehearse                 # one more dry run, on the Mac
make policy-test                                 # THE SINGLE LOOK
git add reports/test_result.* reports/test_attempt.json && git commit -m "Phase 7: test-fold result (E5)" && git push
```

Commit the result as soon as it is written, without editing it. If the run stops with an error, do not rerun: send me
the message.

## Fixes done (step 8c, 6 December, engineer)

| # | Fix | Test |
| --- | --- | --- |
| F1 | `reports/test_attempt.json` is appended before the test fold is read: time, commit, fingerprint, platform. While an attempt exists without a result, the guard refuses. A rerun needs the attempt record committed (the clean-tree check) and `--after-crash "<reason>"`; the reason and every attempt go into the result and its report. `--after-crash` is refused when there was no earlier attempt, and an existing result ends it whatever the reason | `test_an_unfinished_attempt_blocks_a_silent_second_look` |
| F2 | `reading()` takes gaps from the two-sample differences (D130). The report shows D119's original rule in its own column. In the rehearsal, default among auto-approved is now correctly no gap (−0.24 points [−0.55, +0.06]) | `test_the_reading_follows_d119`, `test_two_sample_differences_allow_for_both_folds_noise` |
| F3 | `--rehearse` also calls both `predict_proba` lines of the real run on its 46,127 rows, and records that they ran and gave finite values | Rehearsal report |
| F4 | The guard refuses a platform other than macOS unless `--allow-platform "<reason>"` is given; the reason is recorded. A rehearsal runs anywhere | `test_the_single_look_runs_on_macos_unless_allowed` |

Also: when the age gate passes only by D98's fallback, the reading now says so. 42 policy tests, 205 in all; lint clean;
`check-reports decision_policy` reproduces; the rehearsal writes nothing to `reports/`.

**Step 9 can go ahead** with the commands above. The commit message can read "Phase 7 step 8: test-fold code (E5),
review fixes F1–F4". If the single look stops with an error, do not rerun it: send me the message. The rerun path is
`--after-crash`, after the attempt record is committed.
