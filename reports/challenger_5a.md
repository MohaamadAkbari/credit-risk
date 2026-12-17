# Phase 10 step 5a: fixed before the challenger is read (ADR 0015 D285, D292, D297)

Regenerate: `make challenger-5a-report` (reads the committed policy, the champion's validation reading and the stored models; the challenger's validation predictions are not read).

## The challenger's policy (committed)

XGBoost C, seed 42, as stored (`data/models/phase6/xgb_C.pkl`, sha256 `dd10c1d38e11`); D128's rule on its out-of-fold predictions; made on Darwin arm64.

| | Challenger | Champion (frozen) |
|---|---|---|
| Fingerprint | `1f5cf5e7` | `a524b440` |
| Cutoff | 0.18997 | 0.18017 |
| Band gain threshold | 11,440 | 10,936 |
| Out of fold: declined / reviewed | 10.00% / 5.00% | 10.00% / 5.00% |
| Out of fold: lift / age ratio | +14.30% / 0.8065 | +14.11% / 0.7942 |
| Out of fold: D53 flags (PD >= 0.10) | 2,697 of 215,251 | 3,031 of 215,251 |

The champion's column is computed by the same function; its shares equal Phase 7's stored `oof_results.json` yes.

## R5.2's thin-file SD (D297)

The champion's thin-file approval ratio on validation, 0.9396, over Phase 7's bootstrap (1,000 resamples, seed 42): SD **0.0050**, 95% [0.9300, 0.9495]. The same resamples: Phase 7's lift, age and gender intervals reproduced (lift yes, age yes, gender yes); gates as Phase 7 yes.

| R5.2 row | SD 0.006 (assumed) | Measured SD |
|---|---|---|
| lift >= 10% (D12) | 1.0000 | 1.0000 |
| declined <= 10.5% (D14, D124) | 1.0000 | 1.0000 |
| default among auto-approved <= 6.5% (D13) | 1.0000 | 1.0000 |
| thin-file ratio >= 0.92 (D72) | 0.9996 | 1.0000 |
| gender ratio >= 0.8 (D73) | 1.0000 | 1.0000 |
| age ratio >= 0.75 (D98) | 1.0000 | 1.0000 |
| all gates (product) | 0.9995 | 0.9999 |
| age ratio >= 0.80 (reported, not a gate) | 0.9168 | 0.9168 |

## D202 diagnostic of the champion on validation (D292)

Observed over expected defaults with 95% intervals (O/E +- 1.96 sqrt(sum p(1-p)) / E, as `docs/48`).

| PD band | Files (final) | O/E final model [95%] | Files (fold mean) | O/E mean of 5 fold models [95%] |
|---|---|---|---|---|
| (0.10, 0.14] | 4,008 | 1.023 [0.938, 1.107] | 4,049 | 1.038 [0.954, 1.122] |
| (0.14, 0.18] | 2,369 | 1.161 [1.068, 1.254] | 2,340 | 1.102 [1.008, 1.195] |
| (0.18, 0.22] | 1,476 | 0.936 [0.834, 1.039] | 1,475 | 1.029 [0.926, 1.131] |
| (0.22, 0.30] | 1,724 | 1.026 [0.946, 1.107] | 1,740 | 1.008 [0.928, 1.088] |

**Paired difference, final model minus fold mean (D334)**, over 1,000 paired resamples of the validation applicants (seed 42); each model's own band membership:

| PD band | O/E final | O/E fold mean | Difference [95%] |
|---|---|---|---|
| (0.14, 0.18] | 1.161 | 1.102 | +0.059 [-0.013, +0.136] |
| (0.14, 0.22] | 1.063 | 1.070 | -0.007 [-0.048, +0.032] |
| (0.10, 0.30] | 1.041 | 1.043 | -0.002 [-0.018, +0.014] |

Fold models: refit keeping the fold models; out-of-fold PDs bit-identical to the stored champion yes, validation PDs yes, rounds 4146 (stored 4146).

**Reading (0.14, 0.18]:** the final model and the fold mean do not differ in this band (paired difference +0.059 [-0.013, +0.136]): not the refit; the band's excess is offset in (0.18, 0.22], as an interval chosen after looking would be (D334).

Checks: the final model's (0.14, 0.18] has 2,369 files, 18.4% observed and 15.9% predicted, as D202 recorded yes. Its O/E is 1.161: the 1.157 carried since D202 is 18.4 / 15.9, a ratio of rounded percentages. `docs/48`'s out-of-fold rows (within its 3 decimals): cat_C 10,983 files 0.999 [0.956, 1.042] yes, xgb_C 10,876 files 1.012 [0.969, 1.056] yes.
