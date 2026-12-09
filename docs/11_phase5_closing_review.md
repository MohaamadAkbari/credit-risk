# P01 Credit Default Risk — Phase 5 closing review and decisions for Phase 6

*4 December 2026. Manager review of everything Phase 5 produced since the first review
(`docs/10_manager_review_phase5.md`): the logistic regression and MLP (ADR 0007 amendment), the workflow changes, and
the model screening on a sample (ADR 0008). Re-run on the owner's machine: tests, lint, fingerprints, the lock file, all
three generated reports, and every screening model refitted from scratch. New numbers below come from the validation
fold with the saved models, as D63 allows for comparing models; nothing was fitted on it. The test fold was not read.*

## Verdict

**Phase 5 is complete.** It met every item the project plan sets for the phase, its numbers reproduce from the committed
code and lock file, and its question has a clear answer: **LightGBM on all 158 stage C features** is the model family,
and four LightGBM variants go to Phase 6. The review found one defect, now fixed: CatBoost's screening numbers could not
be reproduced on the owner's machine. The decisions for Phase 6 are in ADR 0009 (D90–D97).

## Did Phase 5 do what the plan asks?

| Plan item (Phase 5) | Done | Where |
| --- | --- | --- |
| Track every run (MLflow): parameters, metrics, data version, git commit | Yes: 12 candidate runs with data fingerprints and commit | `data/models/mlflow.db`, D80 |
| Hyperparameter search (Optuna) on the validation split only | Better: on cross-validation inside the training fold, so validation stays a clean comparison | D77, `reports/tuning_trials.csv` |
| Ablations: remove one component at a time | Yes: data stages A → B → C, age proxies, monotone constraints, features vs non-linearity | `reports/experiments.md` |
| Fixed seeds, variance across seeds | Yes: five seeds per candidate, the reported seed fixed in advance | D79 |
| Experiment log: hypothesis → change → result → decision | Yes: ten hypotheses written before the results, each with what it would mean | ADR 0007, H1–H10 |
| Models named in P1's plan: LightGBM / CatBoost with Optuna, a monotone variant, a small MLP, table ablation | Yes, plus XGBoost, random forest, SVMs, logistic regression | ADR 0007, ADR 0008 |
| Decision records for the choices that mattered | Yes | ADR 0007, ADR 0008, D76–D89 |

## What Phase 5 established

1. **Gradient boosting meets the profit target on its own.** LightGBM C: +12.9% [+11.0%, +14.8%] over approving
   everyone, +4.2% [+3.1%, +5.4%] over the Phase 4 scorecard. Half of that gain is using all 158 features (a logistic
   regression on them gains +2.3% over the scorecard), half is non-linearity (LightGBM gains +1.9% over that regression).
2. **Data mattered far more than tuning.** The bureau and Home Credit's own history add 5.0 points between them; 40
   tuning trials added about 0.15. A second study on a sample landed on the same settings: small trees (7–9 leaves),
   heavy L2 penalty, about a quarter of the features per tree.
3. **No other family beats LightGBM.** Tuned XGBoost and CatBoost finish level with it on the sample (hold-out log-loss
   0.2442–0.2454); the random forest and the MLP trail; the SVMs and the SGD logistic regression trail further. On the
   full data the logistic regression and the MLP are 1.8–1.9% less profitable, with intervals below zero.
4. **The probabilities are calibrated where the decision is made** (within about a point between 10% and 25% predicted
   default), with no class weights.
5. **Every candidate fails the age gate**, and the gap is mostly young against oldest. For LightGBM C, under-25
   applicants who repay are approved at 0.90 of the 25–34 rate and 0.76 of the 65+ rate (gate: 0.8, lowest band over
   highest). The age ratio's interval is 0.744–0.786.
6. **Everything reproduces.** The baselines refit from scratch to the last digit; the experiments and screening reports
   regenerate byte for byte; LightGBM, XGBoost and the scikit-learn models refit bit-identically (or to 1e-13) on the
   owner's machine.

## Findings on the work since the first review

| # | Severity | Finding | Action | Status |
| --- | --- | --- | --- | --- |
| 1 | Medium | CatBoost's screening numbers came from the cloud workspace (Python 3.13) and could not be reproduced on the owner's machine (Python 3.10): refitted there, default CatBoost stopped at round 424 instead of 447 and individual predictions moved by up to 0.30. CatBoost is deterministic on each machine and independent of the thread count; its builds differ by platform | CatBoost's defaults, its 20-trial study and the tuned fit were rerun on the owner's machine (new: hold-out log-loss 0.2460 default, 0.2454 tuned; was 0.2465 and 0.2452). Conclusions unchanged. **D89**: committed reports are produced in the environment the lock file describes | Fixed |
| 2 | Low | The screening's runner could not tune within a session limit | `--time-budget` for `make screen`: tuning stops between trials and resumes with the same draws (tested) | Fixed |
| 3 | Low | The SGD logistic regression's default step size makes it worse than predicting the average (0.2903 against 0.2806); the screening understates linear models | The full-data logistic regression (Phase 5, exact solver) is the reference for linear models; stated in the report | Noted |
| 4 | Low | SVM probabilities come from Platt scaling; the RBF SVM's are so compressed that it declines 0.3% of applicants, so its profit reflects calibration, not ranking (ROC-AUC 0.708) | Stated in the report; the SVMs are not carried | Noted |
| 5 | Low | The early-stopping fold stops the fits, ranks the families for tuning and is one of the four tuning folds, so its log-loss flatters the tuned models (0.2384–0.2405 against 0.2442–0.2454 on the hold-out) | Only hold-out numbers are quoted for comparisons | Noted |
| 6 | Low | Screening runs are not in MLflow | The committed JSON is the record; the screening chooses nothing (ADR 0008) | Accepted |
| 7 | Info | Among the tuned boosting models, profit and log-loss rank differently | Noise on 15,000 applicants; nothing is chosen from it | — |

## Decisions for Phase 6 (ADR 0009)

| ID | Decision |
| --- | --- |
| D90 | **LightGBM is the model family.** CatBoost, XGBoost, the random forest, the MLP, the SVMs and the linear models stop at Phase 5. The scorecard (D22 fallback) and the all-feature logistic regression are reported as benchmarks |
| D91 | **Candidates: the four stage C LightGBM variants** (full, reduced-proxy, monotone, monotone reduced-proxy). The D73 rule is applied once on validation after the calibration check. On Phase 5's numbers it selects **LightGBM C, reduced-proxy** |
| D92 | **The test fold is scored once, at the end of Phase 7**, on the frozen system (model, cutoff, review band, reason codes); Phase 6 works on validation only. Amends the plan and D79 |
| D93 | **Calibration** checked on out-of-fold training predictions and on validation; corrected only above 0.5 points of decile error or 0.3 points of mean error, never fitted on validation |
| D94 | **Reason codes from exact SHAP values** summed by reason group; the hidden bureau group summed as one unit; declines led by it flagged for Phase 7's D53 rule |
| D95 | **Education stays an input and is never shown as a decline reason** |
| D96 | **Fairness audit**: ratios with intervals, the under-25 ratio against each band, proxies by band; the age gate is judged on the whole system after Phase 7 |
| D97 | **Evaluation content**: slices, error analysis of 100 cases, economics grid, decline rate against D14; Kaggle's test file and the drift test move to Phase 9; outputs `reports/evaluation.md`, `docs/model_card.md` |

**Owner amendments, 4 December** (ADR 0009, end):

| ID | Decision |
| --- | --- |
| D98 | If the finished system still fails the 0.8 age gate after Phase 7, the gate becomes 0.75; below 0.75 an owner-signed exception is still needed |
| D99 | XGBoost and CatBoost are carried into Phase 6: tuned and fitted on the full training fold under the Phase 5 protocol, then eight candidates go through the D73 rule |

## Checks

| Check | Result |
| --- | --- |
| Unit tests (`REQUIRE_MODEL_LIBS=1`) | 140 pass (1 new: the tuning time budget) |
| Lint, feature fingerprints, lock file (`make lock --check`) | Clean; all 4 tables match; 80 packages match the environment |
| `make check-reports ARGS="baselines experiments screening"` | All three reproduce (baselines refitted from scratch) |
| Screening models refitted from scratch on the owner's machine | LightGBM and XGBoost bit-identical; scikit-learn models within 1e-13; CatBoost rerun there (finding 1) |
| Validation, D73 preview | Four LightGBM variants within the profit interval of the best; age ratios 0.744–0.765 |

## Before Phase 6

| Must | Should | Can wait |
| --- | --- | --- |
| Commit Phase 5 and merge it to `main` (owner) | Read ADR 0009 and overturn anything that should not stand (owner) | Real values for the economics (D06–D09) |
| | | D14 decline cap (Phase 7, E4) |

*The owner read ADR 0009 on 4 December and amended it (D98, D99); D90 and D91 are amended accordingly.*
