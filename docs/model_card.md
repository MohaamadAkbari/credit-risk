# Model card — P01 credit default risk model (CatBoost, stage C)

*Version: Phase 6, 5 December 2026. Not yet final: the test fold is scored once, on the finished system (model, cutoff,
review band, reason codes), at the end of Phase 7 (D92). Phase 7 will update this card with the decision policy and the
test-fold result. Sources: `reports/evaluation.md`, `docs/14_phase6_report.md`, ADR 0009–0011.*

## Model details

| | |
| --- | --- |
| What it predicts | The probability that a consumer loan application defaults (Home Credit's `TARGET`: payment difficulties) |
| Algorithm | CatBoost 1.2.10 gradient-boosted oblivious trees: 4,146 trees of depth 4, learning rate 0.05, L2 leaf penalty 26.3, random strength 5.19, bagging temperature 2.05, 11% of features per split; categorical features with CatBoost's own encoding |
| Inputs | 158 features from the application form, the credit bureau and Home Credit's own history (stage C). Age (`DAYS_BIRTH`) and gender (`CODE_GENDER`) are **not** inputs (D23). Education is an input but never a decline reason (D95) |
| Output | A probability of default; no recalibration needed (D93) |
| How it was chosen | Eight candidates (LightGBM, XGBoost, CatBoost; full and reduced-proxy variants) tuned by 5-fold cross-validation on the training fold. The pre-registered D73 rule took the profit-level set and chose the highest age ratio among repayers (ADR 0009, D91). All eight were level on profit; the choice is frozen (D105) |
| Reference environment | macOS arm64, Python 3.10.12, `requirements-lock.txt` (D104). Training reproduces only there; the saved model is what is served |
| Owner / contact | Project owner (Mohammad Akbari); decisions in `docs/decision_log.md` |

## Intended use

- **Use:** to score applications for unsecured consumer loans (cash and revolving), and to approve those whose predicted
  default is below the cost-based cutoff, with a manual-review band (Phase 7), as one part of a decision system that
  also gives up to four reasons for every decline.
- **Not for:** setting prices or limits (the model was not built for that); secured lending; populations unlike Home
  Credit's applicants (the data come from one lender in one market); any automatic decision without the reason codes
  and the review rule for declines that rest on missing bureau history (D53).

## Data

Home Credit Default Risk (Kaggle): 307,511 applications with known outcome, split by person into training (215,251),
validation (46,133) and test (46,127) folds. The test fold is untouched. The default rate is 8.07%. The currency and the
date range are unknown, and the economics (12% margin, 60% loss given default) are placeholders (ADR 0002).

## Performance (validation fold, break-even cutoff 16.7%)

| Measure | Value |
| --- | --- |
| ROC-AUC | 0.785 (benchmarks: scorecard 0.752, logistic regression on all features 0.768) |
| Profit gain over approving everyone | +12.5% [+10.7%, +14.4%] (target ≥ 10%, D12) |
| Profit gain over the Phase 4 scorecard | +3.9% [+2.7%, +5.0%] |
| Applications declined | 12.1% (D14 cap 10%, decided in Phase 7) |
| Default rate among approved | 5.33% (limit 6.5%, D13) |
| Calibration | mean predicted 7.94% against 8.07% observed; decile error 0.32 points |
| Robustness | better than both benchmarks in all 12 cells of the margin × loss grid; profit level with seven other candidates; top decline reason stable across 5 seeds for 96% of declines |

## Fairness

| Check | Result |
| --- | --- |
| Gender: approval among people who repaid, lowest / highest group (D15 ≥ 0.8) | 0.959 [0.952, 0.965]: **passes** |
| Age band: same ratio (D73 ≥ 0.8; 0.75 fallback for the finished system, D98) | 0.773 [0.753, 0.794]: **fails 0.8**; judged on the whole system after Phase 7 |
| Thin-file applicants (D72) | approval ratio 0.94 (≥ 0.92) and profit above approving them all: **passes** |
| Calibration by gender (D106, reported only) | **men's risk understated by 1.14 points, women's overstated by 0.38** (the benchmarks show the same gap) |
| Calibration by age band | within the 95% interval of the observed rate for every band but 35–44 (−0.57 points) |

Approval among repayers rises with age, from 76.5% under 25 to 99.0% at 65+. The external credit scores carry most of
the age signal (mean SHAP +0.50 log-odds under 25 against −0.18 at 65+). Dropping the age-proxy features does not
change that.

## Explanations

Each decline gets up to four reasons from the model's exact SHAP values, summed by reason group
(`configs/reason_codes.yaml`):
- Groups that are never cited: no or limited bureau history (D53), education (D95) and a few arbitrary features. They
  still count in the score.
- External credit scores lead 81% of declines.
- 7.4% of declines rest mainly on missing bureau history and go to the Phase 7 rule for them.
- About 10% lead with features that have no applicant-facing name yet; Phase 7 names them.

## Limitations and risks

- **External scores dominate.** They are a vendor's input; the lender can cite them but not explain them further, and
  they disadvantage young applicants.
- **Gender calibration gap** (above). It cannot be corrected without using gender, which D23 forbids. Disclosed and
  monitored (Phase 9), not gated (D106).
- **Errors the model cannot fix:** its confident misses are stable-profile applicants (top-third external scores,
  pensioners, state servants, ages 55–64) who default later. Its confident false declines are mostly young wage earners
  with low external scores (docs/14_phase6_report.md).
- **Interchangeable alternatives:** LightGBM C and XGBoost C perform the same within noise. If reproducibility across
  platforms matters more than the D73 choice, LightGBM reproduces on Linux and macOS; CatBoost does not.
- **Placeholder economics:** profit figures move with margin and loss given default; the ranking of models does not.

## Reproducibility

```bash
bash scripts/setup_lock_env.sh && source .venv-lock/bin/activate      # the reference environment (D104)
make tune-boost ARGS="--lib catboost"; make fit-boost; make evaluate     # model and evaluation
make check-reports ARGS="baselines experiments evaluation"              # all reproduce
```

MLflow: experiment `p01-credit-risk-phase6`, run `cat_C (chosen, D105)` in `data/models/mlflow.db`, tagged with the git
commit, the environment and the data fingerprints.
