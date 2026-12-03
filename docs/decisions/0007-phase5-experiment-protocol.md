# ADR 0007 — Phase 5 experiment protocol: candidates, tuning, evaluation, hypotheses

**Date:** 2026-12-03 · **Status:** Accepted for Phase 5 (engineer decisions under the owner's delegation; the owner may
overturn any of them) · **Related:** D10, D12, D19, D20, D25, D57, D63, D70–D74, ADR 0005, ADR 0006

*Written before any Phase 5 model was fitted or scored on the validation fold. The only measurement before it was a
timing check: one 5-fold cross-validation of LightGBM with default-like settings on the training fold (about 45 s on 4
cores). Results that arrive later do not change this record; changes are logged as new decisions.*

## Context

Phase 4 set the bar: the stage C scorecard gains **+8.3% [+6.8%, +9.8%]** over approving everyone, and the final system
must reach **+10%** at the central economics (D12, D71) while passing D13, the thin-file guardrails (D72) and the age
gate among repayers (D73). Phase 5 builds the models that try to clear that bar. Its results are only worth something if
the comparison with the scorecard is fair, so the protocol is fixed first.

## Decisions

### D76 — Candidates

| ID | Family | Stage | Variant | Why |
| --- | --- | --- | --- | --- |
| `gbm_A`, `gbm_B`, `gbm_C` | LightGBM | A, B, C | full | Main model; the stages repeat the D25 ablation (what each source adds) for a model that can use many features |
| `gbm_A_reduced`, `gbm_B_reduced`, `gbm_C_reduced` | LightGBM | A, B, C | reduced-proxy (D74) | Cost of dropping the age proxies, at every stage |
| `gbm_mono_C`, `gbm_mono_C_reduced` | LightGBM, monotone constraints | C | full, reduced | Regulators favour monotone risk; constraints come from the training-fold shapes (D57: +1 / −1 only for steady shapes) |

A small neural network (MLP) is the second step of Phase 5, under the same protocol, after these results. CatBoost is
optional and only if LightGBM leaves a gap that a different learner could plausibly close.

All candidates use **all features of their stage** (158 at stage C), not the 20 scorecard features: the point of gradient
boosting is to use what a scorecard cannot. Gender and age never enter (D23).

### D77 — Tuning by cross-validation inside the training fold

- **Optuna TPE**, seed 42, **40 trials**, the first 10 random. Search space and fixed settings in `configs/phase5.yaml`.
- **Objective: mean binary log-loss over 5 cross-validation folds inside the training fold**, person-grouped and
  stratified (`cv_folds`, D70 as amended). Learning rate fixed at 0.05; the number of trees is chosen by early stopping
  (100 rounds) on the mean curve of the five folds.
- **Tuned once, on `gbm_C` (stage C, full).** Every other candidate reuses those settings and gets its own number of trees
  from the same cross-validation. This keeps the budget at about 30 minutes, and it makes the ablations compare data,
  not tuning luck. If a reused candidate ends close to a decision line, it gets its own study (logged as a new decision).
- The final model of each candidate is refitted on the whole training fold with its cross-validated number of trees.
- **Why log-loss, not profit:** log-loss is a proper scoring rule, smooth enough to tune on, and it rewards the
  calibration that a break-even cutoff relies on (D10, D19). Profit at a fixed cutoff in five small folds is noisy and
  would quietly tune the cutoff, which is the decision layer's job (Phase 7). Cross-validated profit and ROC-AUC are
  recorded for every trial as a check that the objective and the business metric agree.

### D78 — No class weights, no resampling

Defaults are 8% of loans. Re-weighting or resampling would make the predicted probabilities wrong, and the decision rule
compares them with a break-even probability (D10). The models are trained on the plain outcome; calibration is measured
on validation (mean predicted against observed, decile error, thin-file). Recalibration, if needed, is Phase 6.

### D79 — Evaluation of finished candidates

- Each finished candidate is **scored once on the validation fold** at the break-even cutoff (16.7%), with the same code
  as Phase 4: amount-weighted profit per 1,000 of principal, paired bootstrap 95% intervals (1,000 resamples), the gates
  of ADR 0006, the economics grid (D71), calibration, thin-file and fairness slices. The test fold is not read.
- Every lift is given **against approving everyone and against the stage C scorecard**; ablations are paired
  differences between candidates.
- **Seed variance:** each candidate is refitted with five seeds (row and feature sampling); the report gives the spread
  of the lift. The reported model is **seed 42, chosen in advance**, never the best seed.
- **Phase 5 does not pick the final model.** It reports every candidate against the gates; Phase 6 applies the D73 rule
  (among candidates not significantly less profitable than the best, the highest age ratio) on validation, then scores the
  chosen one on the test fold once.

### D80 — Tracking

Each finished candidate is an MLflow run (local SQLite store under `data/models/`, not committed): settings, number of
trees, cross-validated and validation metrics, gates, git commit, feature-table and split fingerprints. The committed
record is generated: `reports/experiments.md`, `reports/experiments.json`, `reports/tuning_trials.csv` and
`configs/gbm_params.json` (the tuned settings, read by the candidates). Fitted models go to `data/models/phase5/` (not
committed).

## Pre-registered hypotheses

Each is judged on the validation fold by a paired bootstrap 95% interval. "Supported" means the interval lies on the
stated side of zero; "inconclusive" means it straddles zero.

| ID | Hypothesis | Measured as | If supported | If not |
| --- | --- | --- | --- | --- |
| H1 | Gradient boosting beats the scorecard in money | `gbm_C` over scorecard C | Gradient boosting is the main candidate | The scorecard stays a serious candidate; Phase 6 compares both |
| H2 | `gbm_C` reaches the +10% target | `gbm_C` over approving everyone, point ≥ +10% | D12 can be met by the model alone | The gap goes to Phase 7 (cutoff and review band), not to more tuning on validation |
| H3 | Home Credit's own history adds profit for gradient boosting | `gbm_C` over `gbm_B` | Keep stage C | Stage B is simpler to run and explain; Phase 6 weighs it |
| H4 | The credit bureau adds profit | `gbm_B` over `gbm_A` | As expected from Phase 4 | Look for a data problem in the bureau features |
| H5 | Dropping the age proxies costs no significant profit | `gbm_C_reduced` over `gbm_C`, interval includes zero or is above it | The reduced variant is a free fairness gain (if its age ratio rises) | Phase 6 weighs profit against the age gate (D73) |
| H6 | Monotone constraints cost no significant profit | `gbm_mono_C` over `gbm_C`, interval includes zero or is above it | Prefer monotone for explainability | Report the price of monotonicity |
| H7 | Seed noise is small | Spread (standard deviation) of `gbm_C`'s lift over five seeds below 0.3 points | Single-seed results can be trusted | Report seed-averaged results instead |

## What is not done in Phase 5

- No cutoff other than the break-even, no review band (Phase 7).
- No recalibration and no SHAP reason codes (Phase 6).
- No look at the test fold.

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Tuning | Tune on the validation fold | Flatters the tuned model against the scorecard (Phase 4 review finding 5) |
| Tuning | A separate study per candidate | Six times the compute; ablations would mix data and tuning effects |
| Objective | Profit at the break-even cutoff | Noisy in folds of 43,000; tunes the cutoff implicitly |
| Imbalance | Class weights or SMOTE | Distort probabilities that the break-even cutoff uses |
| Features | Only the 20 scorecard features | Hides what gradient boosting can add; the scorecard comparison already covers that case |
| Reporting | Best of several seeds | Optimistic by construction |
| Inputs | PCA or another projection of the features | Blends features, which breaks named reason codes (D16, D53, D66), monotone constraints (D57), missingness as information (D39) and the proxy audit (D40, D74); trees gain little from rotated inputs, and per-tree feature sampling (`feature_fraction`) already gives the useful part (added after the Phase 5 review, finding 10) |

## Amendment, 3 December 2026 (after the Phase 5 review)

*Written after step 1's results were known and before any of the models below was fitted. The review
(`docs/10_manager_review_phase5.md`) found that "gradient boosting beats the scorecard" mixes two effects (more
features, and a non-linear model) and that the plan's MLP was missing. Step 1's numbers do not change.*

### D81 — Two more families at stage C, each full and reduced-proxy (D74)

| ID | Family | Settings chosen by 5-fold CV log-loss inside the training fold, from a fixed grid |
| --- | --- | --- |
| `logreg_C`, `logreg_C_reduced` | L2 logistic regression on all stage C features, through the D47 preprocessor with scaling (caps, median imputation with missing flags, one-hot with rare levels grouped) | `C` ∈ {0.01, 0.1, 1.0} |
| `mlp_C`, `mlp_C_reduced` | Neural network (scikit-learn `MLPClassifier`, Adam, early stopping on 10% of the fitting rows), same preprocessing | hidden layers ∈ {(64,), (128, 64)} × L2 penalty `alpha` ∈ {0.0001, 0.01} |

- As in D77, the grid is searched on the full variant; the reduced variant reuses the chosen setting.
- Every fold refits the preprocessor on its own fitting rows (D21). No class weights (D78).
- The logistic regression is deterministic, so its five "seeds" give one model; the MLP's seed sets its starting
  weights and the early-stopping split.
- The grids are small on purpose: these models answer a question (where the gain comes from), they are not expected
  to win. The budget is about an hour on two cores.

### D82 — Hypotheses H8–H10, and how "no cost" is worded

| ID | Hypothesis | Measured as | If supported | If not |
| --- | --- | --- | --- | --- |
| H8 | More features alone add profit | `logreg_C` over the stage C scorecard, interval above zero | Part of the gain is data a linear model can use; a transparent all-feature model enters Phase 6 | The scorecard's 20 features already hold what a linear model can use |
| H9 | Non-linearity adds profit | `gbm_C` over `logreg_C`, interval above zero | The trees earn their complexity | Phase 6 should prefer the linear model (simpler to explain, same money) |
| H10 | The MLP does not beat gradient boosting | `mlp_C` over `gbm_C`, interval not above zero | Gradient boosting stays the main candidate | The MLP enters Phase 6 as a candidate |

**Wording of the "costs nothing" hypotheses (H5, H6, H10).** An interval that includes zero shows no significant
difference, not equality. Their verdict now reads "no significant cost" (or "no significant gain") and gives the bound
the interval still allows, for example "at most 1.0%". The decision rule, and D73's use of it, are unchanged.

### D83 — Reported beside every candidate from now on

Results per product (cash and revolving loans, D24) are added to the slices.
