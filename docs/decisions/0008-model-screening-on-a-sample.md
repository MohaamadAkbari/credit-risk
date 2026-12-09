# ADR 0008 — Model screening on a sample: nine families, learning curves, tuning the best three

**Date:** 2026-12-03 · **Status:** Accepted for Phase 5 (owner's request, 3 December: "develop different models, like
XGBoost, CatBoost, MLP, SVM, etc. on a smaller sample… see the training results over epochs in graphs"; engineer
decisions under the owner's delegation) · **Related:** D21, D47, D63, D76–D84, ADR 0007

*Written before any of the models below was fitted. Nothing in this study touches the validation or the test fold.*

## Context

Phase 5 compared LightGBM, a logistic regression and an MLP on the full training fold (ADR 0007). The owner asked for a
wider look: more model families, hyperparameter tuning of the best of them, and the training curves over epochs. Fitting
nine families with tuning on 215,000 applicants would take many hours, and the purpose is to see how the families
behave and compare, so this study runs on a sample. **It is a screening, not a selection**: what it implies for the
final model is for Phase 6 to weigh.

## Decisions

### D85 — Data: a sample of the training fold, three disjoint parts

| Part | Rows | Drawn from | Used for |
| --- | --- | --- | --- |
| Fitting rows | 22,500 | CV folds 0–2 of the training fold (7,500 each) | Fitting every model |
| Early-stopping fold | 7,500 | CV fold 3 | Choosing the epoch / number of trees; ranking the families for tuning |
| Hold-out | 15,000 | CV fold 4 | Reporting only: curves and final metrics. **Never used for a choice** |

- Rows are drawn at random within each CV fold, stratified on the outcome (seed 42). The CV folds are person-grouped
  (D49), so no person is in two parts.
- For tuning, the 30,000 fitting and early-stopping rows form a 4-fold CV (the four CV folds).
- Preprocessing is refitted on the fitting rows of each fit (D21): the three boosting libraries use the features as
  they are (missing values and categories handled natively); the others use the D47 preprocessor (scaled for the linear
  models, the SVMs and the MLP; unscaled for the random forest).

### D86 — Nine families with fixed default settings, each with a training curve

| Family | Default settings | Curve over | Curve metric | Stopping |
| --- | --- | --- | --- | --- |
| Logistic regression (SGD) | L2 `alpha` 1e-4, optimal learning rate | epochs | log-loss | best early-stopping epoch, patience 5, at most 60 |
| Linear SVM (SGD, hinge loss) | `alpha` 1e-4 | epochs | hinge loss | same; probabilities by Platt scaling on the fitting rows |
| RBF SVM (Nyström, 1,000 components) | `gamma` 1 / features, `alpha` 1e-4 | epochs | hinge loss | same |
| Random forest | 500 trees max, `min_samples_leaf` 20, `max_features` sqrt | trees (steps of 25) | log-loss | number of trees with the lowest early-stopping loss |
| MLP | one hidden layer of 64, `alpha` 0.01, Adam 1e-3, batch 512 | epochs | log-loss | patience 10, at most 100 |
| LightGBM | library defaults, learning rate 0.05 | boosting rounds | log-loss | early stopping, patience 100, at most 3,000 |
| XGBoost | `hist`, depth 6, learning rate 0.05, native categories | boosting rounds | log-loss | same |
| CatBoost | depth 6, learning rate 0.05, native categories | boosting rounds | log-loss | same |
| Approve everyone | — | — | — | reference for profit |

- **Every curve has three lines**: fitting rows, early-stopping fold and hold-out. Stopping looks only at the
  early-stopping fold; the hold-out line is recorded alongside and never read by the fit (a test checks that changing
  the hold-out labels changes nothing in the model).
- For the boosting libraries the curve is recorded in a second, identical run to the chosen round plus the patience
  window, so the stopping rule cannot see the hold-out.
- A k-nearest-neighbours model and an exact kernel SVM were left out: neither has a training curve, and the exact SVM
  scales with the square of the rows. The Nyström RBF SVM approximates the kernel SVM and trains by epochs.

### D87 — Tuning the three best families

- The **three families with the lowest early-stopping log-loss at their default settings** are tuned.
- One Optuna TPE study per family: 20 trials (6 random), seed 42 plus the trial number (as D77), objective the mean
  4-fold CV log-loss inside the 30,000 sample rows, with the same stopping rule. Search spaces in `configs/screening.yaml`;
  the LightGBM space widens the two lower bounds the Phase 5 review flagged (finding 5).
- Each tuned family is refitted like its default (fitting rows, early-stopping fold, curves with the hold-out) and
  compared with its default on the hold-out.

### D88 — What is reported

On the hold-out, for every default and tuned model: log-loss, ROC-AUC, PR-AUC, Brier score, profit per 1,000 of
principal at the break-even cutoff, and the profit lift over approving everyone with a paired bootstrap 95% interval
(as D70). Figures: the training curves of the nine families, the tuning progress, the tuned curves, and the hold-out
comparison. Report: `reports/screening.md` (generated, `make screen`), numbers in `reports/screening.json`, figures in
`reports/figures/screening/`.

## What this study does not do

- It does not choose the model, change a Phase 5 result, or read the validation or test fold. A family that looks
  promising here would have to be refitted on the full training fold under ADR 0007's protocol; that judgement is
  Phase 6's.
- Profit lifts on 15,000 applicants have wide intervals; differences between families of about a point are noise.

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Data | The full training fold | Hours per family with tuning; the screening question does not need it |
| Data | Score the sample models on the validation fold | Spends the validation fold on models that are not candidates (D63) |
| Tuning | Tune every family | Triples the compute for families already far behind at their defaults |
| Ranking for tuning | Hold-out loss | Would make the hold-out a choice and its numbers optimistic |
| Curves | Training loss only | Cannot show over-fitting; the early-stopping and hold-out lines can |
