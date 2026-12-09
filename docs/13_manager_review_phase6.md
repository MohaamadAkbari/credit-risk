# P01 Credit Default Risk — Manager review of the Phase 6 results

*5 December 2026. Review of `reports/evaluation.md` / `.json` (generated on the owner's Mac by `make evaluate`), the two
Mac tuning studies (`reports/tuning_trials_xgboost.csv`, `_catboost.csv`, `configs/xgboost_params.json`,
`configs/catboost_params.json`) and `reports/platform_check.md`. Extra probes below use the saved validation
predictions that the evaluation had already scored (paired bootstraps, seeds, gender calibration); nothing was fitted
on the validation fold and the test fold was not read.*

## Verdict

**The evaluation is sound and the protocol held.** The D73 rule ran once, as fixed in ADR 0009, over eight candidates
that are all level on profit, and chose **CatBoost, stage C** (age ratio among repayers 0.773). It beats both benchmarks
in every cell of the economics grid. It passes every gate except age, as every candidate does.

**Two results change how to read it.** The age-ratio edge that decided the choice is within noise, and part of it
comes from CatBoost declining fewer applicants (finding 1). And every model understates men's risk by about one point
and overstates women's, which no gate measures (finding 2). Phase 6 is **not closed yet**: the error analysis falls
short of D97, and the reproducibility and documentation steps are open (findings 6 and 8).

## The results in brief (validation fold)

| Candidate | ROC-AUC | Declined | Default among approved | Profit per 1,000 | Lift vs approve everyone [95% CI] | Age ratio among repayers |
| --- | --- | --- | --- | --- | --- | --- |
| LightGBM C (most profitable) | 0.7862 | 12.7% | 5.22% | 73.7 | +12.9% [+11.0%, +14.8%] | 0.763 |
| XGBoost C | **0.7870** | 12.6% | 5.24% | 73.7 | +12.8% [+10.9%, +14.7%] | 0.770 |
| **CatBoost C (chosen)** | 0.7849 | **12.1%** | 5.33% | 73.5 | +12.5% [+10.7%, +14.4%] | **0.773** [0.753, 0.794] |
| Logistic regression, all features | 0.7682 | 12.0% | 5.51% | 72.4 | +10.8% [+9.0%, +12.6%] | 0.764 |
| Scorecard C | 0.7520 | 12.4% | 5.82% | 70.7 | +8.3% [+6.8%, +9.8%] | 0.696 |

- **All eight candidates are level on profit** (every paired interval against LightGBM C includes zero; the widest
  gap is −0.6%). H11–H14 are all supported: XGBoost and CatBoost are level with LightGBM, and dropping the age proxies
  costs neither library a significant amount (at most 0.8–0.9%).
- **Calibration (D93):** only the monotone LightGBM variant needed a correction (Platt; 0.57 → 0.29 points out of
  fold). The chosen model's predictions run slightly low: 7.94% against 8.07% on validation (−0.13 points), 7.98% against 8.07%
  out of fold. Both are inside D93's 0.3-point limit.
- **Gates:** CatBoost C passes D12 (+12.5%), D13 (5.33%), both thin-file guardrails and the gender gate (0.959). It
  fails the age gate, 0.773 [0.753, 0.794]. The interval is entirely below 0.8 and entirely above D98's 0.75 fallback,
  which applies only to the finished system after Phase 7. It declines 12.1% of applicants against D14's 10% cap (E4).
- **Reason codes (D94):** every decline has four showable reasons; the top reason is the same under the other four
  seeds for 96% of declines; 7.4% are flagged for Phase 7's D53 rule; education would have been cited for 0.1%.

## Findings

| # | Severity | Finding | Action | Status |
| --- | --- | --- | --- | --- |
| 1 | Medium | **The choice rests on an age-ratio difference within noise, and part of it is a lower decline rate.** Paired bootstrap (1,000 resamples): CatBoost C − LightGBM C +0.0095 [−0.0026, +0.0228]; vs XGBoost C +0.0026 [−0.0105, +0.0149]. CatBoost has the highest ratio in 45% of resamples, XGBoost C in 23%. Across the five seeds CatBoost ranges 0.767–0.775, LightGBM 0.763–0.769. CatBoost declines 12.1% against 12.7%, because its predictions run 0.1 points lower; approving more raises every band's approval and the ratio with it | **Keep the choice.** The rule was fixed before the results so that nothing else could decide; overriding it now would be choosing on the results. Record that the three libraries are interchangeable on profit and age. Phase 7 compares systems at equal decline rates, and its cutoff and review band are the levers that can move the age ratio | Proposed (delegated) |
| 2 | Medium | **Every model understates men's risk and overstates women's.** Mean predicted minus observed default on validation: men −0.96 to −1.14 points, women +0.35 to +0.39; out of fold (73,612 men) men −0.72 to −0.94, women +0.30 to +0.34. CatBoost has the largest gap. Gender is not an input (D23), so this comes from the inputs. The gender gate passes (0.959 among repayers) because women repay more, but per unit of actual risk women face the stricter bar | Report calibration within gender and age band for every policy, in the evaluation and the model card. Whether it becomes a gate is the owner's decision: there is no way to correct it without using gender | Owner decision |
| 3 | Medium | **CatBoost is the costliest model to own.** 4,146 trees (LightGBM 1,776, XGBoost 1,367). Its training reproduces only on the build it was trained on (Phase 5 finding 1, D104), so a retrain on Linux (AWS, D34; Phase 9 monitoring) gives a different model. Serving the saved model elsewhere should give the same predictions, but nobody has checked | Phase 8: score the saved model on the serving platform and compare with the Mac predictions (tolerance 1e-9); retrains pinned to the reference environment. Model card states both | Phase 8 |
| 4 | Low | **The CatBoost study had not settled.** Its best trial is the last one (39, CV 0.23721; best after 30 trials 0.23738), and the chosen feature share per split (`rsm` 0.112) sits at the edge of the range (0.1). It remains the weakest of the three on CV log-loss (XGBoost 0.23652, LightGBM 0.23696). The XGBoost study settled (best 0.23652 at trial 31; within 0.0001 from trial 12) | No more trials (D99 fixed 40). Widen `rsm` down to 0.05 if CatBoost is ever re-tuned. A better-tuned CatBoost could only strengthen a choice it already won | Noted |
| 5 | Low | **The under-25 overstatement is not confirmed on validation.** Out of fold, CatBoost overstates under-25 risk by +2.07 points (about 8,600 applicants); on validation by +0.18 (13.98% vs 13.80%, 1,869 applicants, ±1.6 points). The progress note stated it as a finding | Reword it as training-fold evidence that validation neither confirms nor rules out | To fix |
| 6 | Medium | **The error analysis does not meet D97.** 82 of the 100 cases share one label: "external scores" dominated their prediction (40 approved defaulters, 42 declined repayers). The label does not separate them, and the report has no note on which errors are fixable | Second-level categories (number of external scores, thin file, product, prior Home Credit history, loan size, income type), then a written read of the 100 cases with "fixable / not fixable" | To fix before closing |
| 7 | Medium | **External scores dominate the reasons, and some reasons are unnamed.** The external-score group leads 81% of declines; internal names lead others (`CC_UTIL_LATEST_MEAN` 3.6%, `POS_REMAINING_INSTALMENTS_SUM` 1.7%, `PREV_TERM_MEAN` 1.4%). The external scores also carry most of the age signal: mean SHAP +0.50 log-odds for under-25s against −0.18 for 65+ | Phase 7 names every group before a reason reaches an applicant. The model card states that most declines will cite the external scores, a vendor input the lender cannot explain further | Phase 7 |
| 8 | Medium | **Reproducibility and outputs are not closed.** `requirements-lock.txt` still describes the Linux environment (`make lock` not run on the Mac). `check-reports baselines experiments` is not confirmed on the Mac. `evaluation` is not in `check-reports`. `evaluation.json` does not record the environment. `docs/model_card.md` and the MLflow run of D97 are missing. Phase 6 is uncommitted | Run `make lock` and `make check-reports ARGS="baselines experiments"` on the Mac; add `evaluation` to `check-reports` and the environment to the JSON; write the model card; log the MLflow run; commit on a Phase 6 branch | To fix before closing |

## Smaller observations

- **Slices:** ROC-AUC is weakest for under-25s (0.738), 65+ (0.749), revolving loans (0.752) and lower secondary
  education (0.702, only 572 applicants). Under-25s approved still default at 7.99%. Lowering their bar costs real
  money, which Phase 7's age search has to price.
- **Other calibration gaps:** state servants are understated by about 1 point (5.48% vs 6.43%, 3,235 applicants); the
  35–44 band by 0.57; region rating 3 by 0.5. All are small next to the gender gap, but they belong in the same table.
- **Economics (D71):** CatBoost C beats the scorecard and the logistic regression in all twelve cells of the grid, from
  +2% (margin 18%, LGD 50%) to +483% (margin 8%, LGD 90%, where approving everyone barely breaks even).
- **XGBoost on the Mac** reached 0.23652, close to its Linux study (0.23659): the platform changed the model, not its
  quality.

## What went right

- The protocol held: candidates, rule and hypotheses were fixed before the fits, the validation fold was scored once
  for all eight, the test fold is unread, and the rule ran mechanically.
- The D104 platform check caught a real difference before it could mix two XGBoost models into one comparison.
- Every LightGBM result reproduced across machines to 1e-16.
- Three libraries, eight variants, and every one lands within 0.6% of the best on profit. The answer is robust to the
  model family: the gain over the scorecard comes from the data and from non-linearity, not from the library.

## Decisions

Proposed under the owner's Phase 6 delegation (ADR 0009); the owner may overturn either.

| ID | Decision |
| --- | --- |
| D105 | **CatBoost C stays the chosen model,** as the D73 rule decided. The model card records that the three libraries are interchangeable on profit and on the age ratio within noise (finding 1). Phase 7 compares candidate systems at an equal decline rate before freezing |
| D106 | **Calibration within gender and age band is reported** for every policy, in `reports/evaluation.md` and the model card, from Phase 6 on. Report only, not a gate; making it a gate is the owner's call (finding 2) |

## Before Phase 7

| Must | Should | Can wait |
| --- | --- | --- |
| Error analysis to D97 standard (6) | Owner: gate or report-only for gender calibration (2) | Wider CatBoost `rsm` range if re-tuned (4) |
| `make lock`, `check-reports` on the Mac; `evaluation` in `check-reports`; environment in the JSON (8) | Reword the under-25 finding (5) | Serving-platform prediction check (3, Phase 8) |
| Model card, MLflow run, commit (8) | Calibration-by-group table in the report (D106) | Reason-group names (7, Phase 7) |
