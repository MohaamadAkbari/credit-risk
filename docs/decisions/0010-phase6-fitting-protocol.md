# ADR 0010 — Phase 6 fitting protocol for XGBoost and CatBoost: resumable training, the first trial, four hypotheses

**Date:** 2026-12-04 · **Status:** Accepted (engineer, under the owner's delegation for Phase 6; written before any of
the four new candidates was fitted or scored) · **Related:** D77, D79, D89, D99, ADR 0007, ADR 0009

## Context

D99 carries XGBoost and CatBoost into Phase 6 under the Phase 5 protocol: one 40-trial Optuna study per library on
stage C, mean 5-fold person-grouped CV log-loss inside the training fold, learning rate 0.05, rounds by early stopping
(patience 100), five seeds per candidate, and CatBoost tuned and fitted on the owner's machine (D89).

Two facts about the owner's machine shape how this can be run:

- **A shell session lasts at most three minutes, and nothing survives it**: a background process is killed when the
  session ends (checked: a `nohup` loop stopped with its session). Phase 5's LightGBM fitted inside that limit (one CV
  took 105 s); the new libraries do not. Measured on CV fold 0 of the training fold with the screening's best settings:
  XGBoost needs about 15 ms per round per fold (a 5-fold CV of ~1,200 rounds: about 2 minutes), CatBoost about 40–50
  ms (a CV of ~2,000 rounds: 7–9 minutes, more for deep trees).
- **The project folder may not delete files.** SQLite's default journal is deleted after each write, so Optuna's store
  fails with a disk I/O error there.

## Decisions

### D100 — Training stops and resumes; each library the way that leaves its models unchanged

Every fit is saved after each step and continues in the next session, so a CV or a refit can span any number of
sessions. The CV folds grow in lockstep (one step of one fold at a time); when all folds are level, early stopping scans
the mean curve round by round, exactly as LightGBM's `lgb.cv` does, so the number of rounds does not depend on where a
session ended.

| | XGBoost | CatBoost |
| --- | --- | --- |
| How a fit resumes | Grows in chunks of 100 rounds; each chunk continues from the saved model (`xgb_model`), with a seed derived from (seed, chunk number) | CatBoost's own snapshots (`save_snapshot`), extended to a higher round count as the CV needs |
| Same result however the run is split? | Yes, by construction: the chunks are part of the procedure, used the same way in the CV and in every refit | Yes: a fit stopped twice and resumed matches an uninterrupted fit to the last digit; extending a finished 600-round fit to 1,000 rounds matches an uninterrupted 1,000-round fit (max curve difference 0.0) |
| Cost against one uninterrupted fit (fold 0) | None: 0.23679 log-loss after 1,500 rounds in chunks, 0.23710 in one run (sampling noise) | None (identical) |
| Rejected alternative | — | Continuing from a saved model (`init_model`), as for XGBoost: **0.0006 worse** in log-loss at 300, 500 and 1,000 rounds (0.23999 against 0.23942 at 1,000), a steady gap as large as the differences D99 wants to measure |

- CatBoost snapshots live in a temporary folder outside the project (`$CREDIT_RISK_SNAPSHOTS`, default
  `/tmp/credit_risk_snapshots`), named after the candidate or trial, setting, seed, fold and data fingerprint, and are
  removed when their fit finishes. If a new session has lost one, that fold is retrained from the start to the same
  result; only time is lost.
- A CatBoost step also stops at the session's deadline (a training callback), so no step can overrun the limit.
- An Optuna trial whose CV spans sessions stays RUNNING in the study and is picked up by the next session; a RUNNING
  trial without a saved CV is marked failed, as in Phase 5. A new trial's sampler is seeded with the study seed plus the
  number of finished trials (as Phase 5), so the draws do not depend on how the study was split into sessions.
- The Optuna store is SQLite with `journal_mode=TRUNCATE` (the journal is emptied, never deleted).
- **Tests** (`tests/test_boost.py`): a CV and a refit split over sessions equal one run, for both libraries; a CatBoost
  fit cut by deadlines, with its snapshot deleted half-way, equals an uninterrupted fit; a study split into three-step
  sessions draws and scores the same trials as one run, with no failed trials; early stopping follows LightGBM's rule;
  TreeSHAP values add up to the model's log-odds.

### D101 — Search spaces and the first trial come from the screening

- Search spaces are `configs/screening.yaml` `tuning.search.xgboost` and `.catboost`, as D99 says (XGBoost: depth 2–10,
  minimum child weight, row and column sampling, L1 and L2 penalties, minimum split loss; CatBoost: depth 3–10, L2 leaf
  penalty, random strength, bagging temperature, feature share per split). They are read from that file, not copied.
- Trial 0 is the screening's best setting (`reports/screening.json`); trials 1–9 are random, 10–39 TPE, as D77.
- Fixed settings: learning rate 0.05, 4 threads, at most 5,000 rounds; XGBoost `hist` trees with native categorical
  handling; CatBoost with its default categorical encoding (categories as strings, missing as `"MISSING"`, as the
  screening). Library versions from the lock file (XGBoost 3.2.0, CatBoost 1.2.10).
- The reduced-proxy variant reuses its library's tuned settings and gets its own number of rounds by CV (D99).

### D102 — Four hypotheses, fixed before the fits

Judged on validation with the paired bootstrap 95% interval, in the evaluation step, together with the D73 rule:

| ID | Hypothesis | Comparison | Supported when |
| --- | --- | --- | --- |
| H11 | XGBoost is level with LightGBM on profit | xgb_C vs gbm_C | the interval includes zero |
| H12 | CatBoost is level with LightGBM on profit | cat_C vs gbm_C | the interval includes zero |
| H13 | Dropping the age proxies costs XGBoost no significant profit | xgb_C_reduced vs xgb_C | the interval is not below zero (bound reported, D82) |
| H14 | Same for CatBoost | cat_C_reduced vs cat_C | as H13 |

Expectation, as D99 wrote: both libraries land within LightGBM C's interval. **What each outcome would mean:** level
(H11/H12 supported) leaves the choice to the D73 rule's age ratio, as for the LightGBM variants; a library significantly
ahead becomes the most profitable candidate and narrows the set the rule chooses from; a library significantly behind
simply drops out of the set. No outcome changes the rule.

### D103 — Validation predictions are saved, not scored, until all eight candidates exist

The fit step predicts the validation fold for each seed and saves the predictions (as Phase 5 did), but nothing reads
them until the evaluation step, which scores the eight candidates together after the calibration check (D91, D93).
The calibration check itself starts on out-of-fold training predictions, which the fit step also saves.

## Consequences

- About 40 XGBoost trials × 1–8 minutes (measured: 1.5 hours in all) and 40 CatBoost trials × 15–19 minutes
  (measured on the first two: about 3,800 rounds each at learning rate 0.05, more than the screening's sample needed),
  plus refits: roughly 14 hours of compute on the owner's machine, run as a series of three-minute sessions.
  Interrupting it anywhere loses at most one step.
- The XGBoost models are defined by the chunked procedure. A model trained in one uninterrupted run with the same
  settings differs in its random draws (not in quality); every reported XGBoost number comes from the chunked procedure.
- New code: `credit_risk.models.boost` (adapters, lockstep CV, refit), `.tune_boost` (`make tune-boost`), `.fit_boost`
  (`make fit-boost`); settings in `configs/phase6.yaml`; tuned settings in `configs/xgboost_params.json` and
  `configs/catboost_params.json`; trials in `reports/tuning_trials_xgboost.csv` and `_catboost.csv`.

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Session limit | Run in the background | Killed with the session |
| Session limit | Fewer trials or a sample | D99 fixes 40 trials on the full training fold |
| Session limit | Run on the cloud workspace | D89: committed CatBoost results come from the owner's machine (CatBoost builds differ by platform) |
| CatBoost resume | `init_model` continuation | 0.0006 log-loss worse, steadily (D100 table) |
| CatBoost resume | `catboost.cv` | Native mean-curve stopping, but no snapshots: a CV cannot span sessions |
| CatBoost resume | Per-fold early stopping | Differs from the mean-curve rule of D77; snapshots make the exact rule affordable |
| XGBoost resume | One uninterrupted run per fold | A fold may not fit in one session for deep trees, and the mean-curve rule needs folds extended in step |
| Optuna store | Journal file storage | Its file locks are created and deleted; SQLite with a truncated journal needs no deletion |

## Amendment — owner decision, 4 December 2026

### D104 — The owner's Mac becomes the reference environment; the CatBoost study restarts there

The owner chose to run the rest of Phase 6 on the Mac itself, where a run is not cut off after three minutes, rather than
in the three-minute Linux sessions (where XGBoost, the LightGBM out-of-fold step and two CatBoost trials ran). **Amends
D89** ("committed reports come from the environment the lock file describes"): from here on, that environment is
the Mac's.

- **Environment:** `.venv-lock`, made by `scripts/setup_lock_env.sh`: Python 3.10.12 and the exact versions of
  `requirements-lock.txt`, less `nvidia-nccl-cu12` (a Linux-only GPU library XGBoost needs on Linux). The everyday
  `.venv` (Python 3.14, pandas 3, scikit-learn 1.9) is not used for reported results.
- **CatBoost restarts from trial 0 on the Mac.** CatBoost builds differ by platform (Phase 5 review, finding 1), so one
  study does not mix trials from two machines. The two Linux trials (0.23752 and 0.23756 CV log-loss, about 3,800
  rounds each) are archived in `data/models/phase6/archive_linux_catboost/` and deleted from the study database.
- **Resumable training stays (D100)** for interruptions such as sleep; on the Mac `--time-budget` is not needed.
- **Rule for the Linux fits, fixed before the check runs** (`scripts/check_platform.py`, the first thing run on the Mac;
  a check passes when the number of rounds is the same and no prediction moves by more than 1e-6):

  | Outcome | What happens before `make evaluate` |
  | --- | --- |
  | All four checks pass | The LightGBM candidates, the XGBoost study and both XGBoost candidates stand |
  | A LightGBM check fails | The four LightGBM candidates are refitted on the Mac: CV and out-of-fold predictions, five seeds each |
  | An XGBoost check fails | The XGBoost study (40 trials) and both XGBoost candidates are rerun on the Mac: a different CV curve can steer TPE elsewhere |

- **At the end:** `make lock` on the Mac rewrites `requirements-lock.txt` (its header will name macOS), and
  `make check-reports ARGS="baselines experiments"` must reproduce there. If the Phase 4 or Phase 5 report does not,
  it is regenerated and every difference is listed in the Phase 6 report.
- **One machine at a time:** the study database and the trial files take one writer.

Checked on Linux before the switch: the check script's refits are bit-identical there (LightGBM and XGBoost, seed 42).

**Outcome (4 December; the owner's Mac: macOS arm64, Python 3.10.12, the locked versions; `reports/platform_check.md`):**

| Check | Mac vs Linux | Verdict |
| --- | --- | --- |
| LightGBM gbm_C, 5-fold CV | Same 1,776 trees; CV log-loss equal to 2e-17; out-of-fold predictions within 1e-16 | reproduces |
| LightGBM gbm_C refit, seed 42 | Validation predictions within 6e-17 | reproduces |
| XGBoost xgb_C, lockstep CV | 1,972 rounds against 2,214; CV log-loss 0.23674 against 0.23659; predictions move by up to 0.14 | **does not reproduce** |
| XGBoost xgb_C refit, seed 42 | Predictions move by up to 0.15 | **does not reproduce** |

The XGBoost models are of the same quality but not the same models: the two builds draw the random row and column
samples differently. As the rule says, the four LightGBM candidates stand, and the XGBoost study and both XGBoost
candidates are rerun on the Mac. The Linux study, its tuned settings (best CV log-loss 0.23659, 2,214 rounds), its two
candidates and its trial table are archived in `data/models/phase6/archive_linux_xgboost/` and the study is deleted
from the database. The Linux results are reported as a footnote only; every reported XGBoost number comes from the Mac.
