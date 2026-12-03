# P01 Credit Default Risk — Phase 5 report: model development

*3 December 2026. What was done in Phase 5, what it shows, and what is left. Protocol fixed before any result: ADR 0007
(D76–D80), amended after the Phase 5 review and before the added models were fitted (D81–D83). Every choice was made on
the training fold (5-fold person-grouped cross-validation inside it); each finished candidate was scored once on the
validation fold; the test fold was not read. Generated numbers: `reports/experiments.md` and `.json`; review:
`docs/10_manager_review_phase5.md`.*

## In one paragraph

Twelve candidates from three model families were compared with the Phase 4 baselines. **LightGBM on all 158 stage C
features is the most profitable: +12.9% [+11.0%, +14.8%] over approving everyone, +4.2% [+3.1%, +5.4%] over the
scorecard.** A logistic regression on the same 158 features reaches +10.8%, so roughly half of the gain over the
scorecard comes from using more data (+2.3%) and half from the trees' non-linearity (+1.9%). A small neural network does
no better than the logistic regression and is significantly worse than LightGBM. Every model-based candidate meets the
profit target, the default-rate limit, both thin-file guardrails and the gender gate. **Every candidate fails the age
gate** (0.74–0.79 among repayers, 0.8 needed), so Phase 6 runs the less-discriminatory-alternative search of D73 and
Phase 7 tests the cutoff. All eleven pre-registered hypotheses held.

## Work done, in order

| # | Step | Output |
| --- | --- | --- |
| 1 | Review of the Phase 4 hand-off: tests, lint, fingerprints; the refitted baselines matched Phase 4 to the last digit | — |
| 2 | **Protocol before any model**: candidates, tuning, evaluation, hypotheses H1–H7 | ADR 0007, D76–D80, `configs/phase5.yaml` |
| 3 | Code: LightGBM candidates, CV tuning, a resumable runner, MLflow tracking | `credit_risk.models.gbm`, `.training`, `.tune`, `.experiments`; `make tune`, `make experiments` |
| 4 | **Tuning**: 40 Optuna trials on stage C, mean 5-fold CV log-loss | `configs/gbm_params.json`, `reports/tuning_trials.csv` |
| 5 | **Step 1**: eight LightGBM candidates × five seeds, scored once on validation | `reports/experiments.md` |
| 6 | **Manager review**: 10 findings, no defect in a reported number | `docs/10_manager_review_phase5.md` |
| 7 | **Amendment before new fits**: logistic regression and MLP on all features, H8–H10, wording of "no cost" | ADR 0007 amendment, D81–D83 |
| 8 | **Step 2**: four more candidates; per-product results; the whole report regenerated on the owner's machine with MLflow | `credit_risk.models.sk`; 12 MLflow runs |
| 9 | **Workflows**: CI runs the model tests instead of skipping them; a lock file generated from the environment; a report-reproduction check; tests for the tuning loop | `make check-reports`, `make lock`; 118 tests |

## Results (validation fold, 46,133 applicants)

| Policy | ROC-AUC | Default among approved | Profit per 1,000 | Lift vs approve everyone | Lift vs scorecard C | Age ratio among repayers |
| --- | --- | --- | --- | --- | --- | --- |
| Scorecard, stage C (Phase 4 bar) | 0.752 | 5.82% | 70.7 | +8.3% [+6.8%, +9.8%] | — | 0.70 |
| LightGBM, stage A | 0.742 | 6.08% | 70.5 | +7.9% [+6.6%, +9.4%] | −0.4% [−1.4%, +0.6%] | 0.74 |
| LightGBM, stage B | 0.772 | 5.54% | 72.3 | +10.7% [+9.0%, +12.4%] | +2.2% [+1.3%, +3.3%] | 0.74 |
| **LightGBM, stage C** | **0.786** | **5.22%** | **73.7** | **+12.9% [+11.0%, +14.8%]** | **+4.2% [+3.1%, +5.4%]** | 0.76 |
| LightGBM, stage C, reduced-proxy | 0.785 | 5.23% | 73.7 | +12.8% [+10.9%, +14.8%] | +4.1% [+3.0%, +5.3%] | 0.77 |
| LightGBM, monotone, stage C | 0.785 | 5.22% | 73.4 | +12.4% [+10.5%, +14.4%] | +3.8% [+2.7%, +4.9%] | 0.74 |
| LightGBM, monotone, stage C, reduced-proxy | 0.784 | 5.25% | 73.4 | +12.5% [+10.6%, +14.4%] | +3.8% [+2.8%, +4.9%] | 0.76 |
| Logistic regression, all 158 features | 0.768 | 5.51% | 72.4 | +10.8% [+9.0%, +12.6%] | +2.3% [+1.3%, +3.3%] | 0.76 |
| Logistic regression, all features, reduced-proxy | 0.768 | 5.54% | 72.3 | +10.8% [+9.0%, +12.6%] | +2.3% | 0.78 |
| MLP (64 units), all features | 0.766 | 5.72% | 72.3 | +10.8% [+9.2%, +12.5%] | +2.3% [+1.3%, +3.3%] | 0.79 |
| MLP, reduced-proxy | 0.766 | 5.32% | 72.0 | +10.3% [+8.5%, +12.2%] | +1.8% | 0.78 |

Stage A and B reduced-proxy variants, the gates for every policy, calibration, seed spread, per-product results, the
grid searches, the economics grid and feature importance are in `reports/experiments.md`.

## Pre-registered hypotheses

| ID | Hypothesis | Result [95% CI] | Verdict |
| --- | --- | --- | --- |
| H1 | Gradient boosting beats the scorecard in money | +4.2% [+3.1%, +5.4%] | Supported |
| H2 | `gbm_C` reaches +10% | +12.9% [+11.0%, +14.8%] | Supported |
| H3 | Home Credit's own history adds profit | stage C over B: +2.0% [+1.2%, +3.0%] | Supported |
| H4 | The credit bureau adds profit | stage B over A: +2.5% [+1.6%, +3.6%] | Supported |
| H5 | Dropping the age proxies costs no significant profit | −0.1% [−0.6%, +0.5%] | Supported: no significant cost; the cost may be up to 0.6% |
| H6 | Monotone constraints cost no significant profit | −0.4% [−1.0%, +0.1%] | Supported: no significant cost; the cost may be up to 1.0% |
| H7 | Seed noise is small | sd 0.11 points across five seeds | Supported |
| H8 | More features alone add profit | logistic regression (158) over scorecard (20): +2.3% [+1.3%, +3.3%] | Supported |
| H9 | Non-linearity adds profit | LightGBM over logistic regression: +1.9% [+1.0%, +3.0%] | Supported |
| H10 | The MLP does not beat gradient boosting | MLP over LightGBM: −1.9% [−2.8%, −1.0%] | Supported: significantly lower |

H5 and H6 now give the bound their interval still allows (D82): "no significant cost" is not "no cost".

## What the results mean

1. **The +10% target is met by the model alone.** At the central economics, stage C LightGBM earns 73.7 per 1,000 of
   principal, against 70.7 for the scorecard and 65.3 for approving everyone. The lower end of its interval (+11.0%) is
   above the target, and it beats the scorecard in every cell of the margin × LGD grid (D71).
2. **The gain has two halves.** Giving a linear model all 158 features instead of the scorecard's 20 adds +2.3%; letting
   trees bend and combine them adds +1.9% more. Both halves are significant. For Phase 6 this means the extra
   complexity of gradient boosting is paid for, but a linear model would still meet the profit target (+10.8%).
3. **Data matters more than tuning.** The bureau adds +2.5% and Home Credit's history +2.0% (stage A → C: 5.0 points in
   all); 40 tuning trials added about 0.15 points over the first random setting. The tuning surface is flat.
4. **The MLP adds nothing.** With the same preprocessing as the logistic regression, a 64-unit network reaches the same
   profit, is noisier across seeds (sd 0.27 points; 0.77 for its reduced variant) and is the least well calibrated
   (decile error 0.72 points; thin-file 9.67% predicted against 9.98% observed). Gradient boosting stays the main family;
   the MLP needs no further work for this project.
5. **The probabilities stay calibrated where the decision is made.** LightGBM predicts 8.00% against 8.07% observed,
   thin-file 9.99% against 9.98%, and within about one point in each band between 10% and 25%. No class weights (D78).
6. **Monotone constraints and dropping the age proxies are nearly free**, within the bounds above. They are the levers
   Phase 6 weighs against explainability and the age gate.
7. **The age gate fails for every candidate.** The ratio among repayers runs from 0.74 to 0.79; the MLP and the
   reduced logistic regression come closest, but neither is within the profit interval of the best model, which D73
   requires of an alternative. The best-served band is 65+ (1,096 repayers); Phase 6 reports the ratio against each band.
8. **By product**, the models change cash loans more than revolving loans: LightGBM raises cash-loan profit from 64.2 to
   73.0 per 1,000 and revolving from 86.0 to 87.1, approving 94% of revolving applications (D24, D83).

## Gates for the leading candidates

| Gate | LightGBM C | LightGBM C, reduced | Logistic regression (158) | Scorecard C |
| --- | --- | --- | --- | --- |
| D12: lift ≥ +10% | yes (+12.9%) | yes (+12.8%) | yes (+10.8%) | no (+8.3%) |
| D13: default among approved ≤ 6.5% | yes (5.22%) | yes (5.23%) | yes (5.51%) | yes (5.82%) |
| D72: thin-file profit ≥ 51.0 | yes (63.1) | yes (63.1) | yes (60.7) | yes (58.1) |
| D72: thin / record approval ≥ 0.92 | yes (0.936) | yes (0.933) | yes (0.930) | yes (0.922) |
| D15: gender ratio among repayers ≥ 0.8 | yes (0.95) | yes (0.95) | yes (0.96) | yes (0.94) |
| D73: age ratio among repayers ≥ 0.8 | **no (0.76)** | **no (0.77)** | **no (0.76)** | **no (0.70)** |

Under D73 a failing candidate is not shipped as it is. The levers, in the order the project planned them:
- **Phase 6 search** among candidates not significantly less profitable than the best: the reduced-proxy and monotone
  LightGBM variants qualify; the logistic regression and the MLP do not (LightGBM earns about 1.9% more than either, with intervals above zero).
- **Phase 7 cutoff**: in Phase 4 a cutoff of 18.7% instead of the break-even raised the scorecard's ratio from 0.70 to
  0.77 and its profit. LightGBM starts at 0.76.
- **Review band** (Phase 7) for under-25 applicants near the cutoff.

## How it was run, and how to rerun it

- `make tune` (about 1 hour on 2 cores, resumable), then `make experiments` (fits every candidate and five seeds,
  resumable with `ARGS="--time-budget 900"`; reuses fitted models whose settings have not changed), then
  `make check-reports`, which regenerates the report in a temporary folder and compares it with the committed one.
- Tuning and some candidates were fitted in a cloud workspace, the rest on the owner's machine; the same library versions
  and LightGBM's deterministic mode give bit-identical predictions on both (checked in the review). The final report and
  the MLflow store (12 runs) were produced on the owner's machine, and `make check-reports` confirms it reproduces.
- `requirements-lock.txt` now pins the 75 packages behind these numbers, generated by `make lock`.

## Open items

1. **Phase 6**: the D73 choice among LightGBM C, its reduced-proxy and monotone variants; recalibration check; SHAP reason
   codes that add up the hidden bureau group as a whole (review finding 2); the fairness audit, with the age ratio
   against each band; then the test fold, once.
2. **Phase 7**: the cutoff and the review band, now with a model that meets the profit target.
3. Unchanged: D14 (decline cap; LightGBM C declines 12.7%), real values for D06–D09, the drift test on Kaggle's test
   file (D64).
4. If anything is re-tuned: widen the lower bounds of leaves and feature fraction (review finding 5); a monotone model's
   own study only if Phase 6 leans to it (finding 6).
