# ADR 0005 — Phase 4 baselines: how they are built and how they are judged

**Date:** 2026-12-02 · **Status:** Accepted for the third baseline (owner); the construction and evaluation details are Provisional (engineer); amended 3 Dec by ADR 0006 (reasons against the median applicant, D75; cross-validated tuning and gates, D70) · **Related:** D03, D10, D12, D13, D16, D20, D22, D53, D54, D57, D62, D63, D66, D67, D68, D69, D70

## Context

Phase 4 sets the bar every later model must clear, in money (D03, D17). Three baselines:

1. **Approve everyone**, today's practice: every row in the data is a granted loan.
2. **A one-rule policy**: approve when the external score is at or above a threshold (added by the owner, 2 December). It
   shows how much of the gain a single number already gives.
3. **A WoE logistic scorecard**, the industry standard and the fallback when the main model is down (D22), on the
   features chosen by the D62 rule.

## Decision

### Evaluation (D70)

- Models are **fitted on the training fold and scored once on the validation fold**; the test fold is not read (D20,
  D63).
- Every policy **approves when the predicted probability of default is below the break-even 16.7%** (margin 12%, loss
  given default 60%; D10). No cutoff is tuned.
- **Profit per 1,000 of principal applied for** is the primary measure (D54); unit-weighted profit and a term-scaled
  margin (E6) are reported next to it. One module, `credit_risk.evaluate.profit`, computes it for every phase.
- **Every lift has a paired bootstrap 95% interval**: 1,000 resamples of the validation applications, each scoring both
  policies on the same rows.
- Thin-file results are reported separately (D30). Gender and age-band approval ratios are **measured, not judged**;
  the fairness audit is Phase 6.

### The one-rule policy (D68)

- **Score:** the strongest score each stage may use: the mean of external scores 1 and 2 in stage A, and the mean of
  all three in stages B and C.
- **Threshold:** the training-fold quantile, from 0.5% to 40% in steps of 0.5%, that gives the most amount-weighted
  profit on the training fold.
- **Missing score:** applicants with no score at all (0.1%) are approved, as today.

### The scorecard (D69)

| Step | Rule | Setting (`configs/baselines.yaml`) |
| --- | --- | --- |
| Bins, numeric | start from quantile bins; merge the smallest bin with its closer neighbour until every bin holds enough of the fold; for features whose risk rises or falls steadily (D57), also merge until the default rate moves one way | 20 starting bins; at least 5% per bin |
| Bins, categories | order levels by default rate; merge adjacent levels until each group holds enough of the fold; unseen levels score 0 | at least 5% per group |
| Missing values | their own bin (D39), unless too small to estimate, then WoE 0 | below 0.5% of the fold |
| No bureau record | neutral bin, WoE 0, in the bureau features; carried by `BUR_NO_RECORD` (D67) | — |
| Model | logistic regression, no penalty, on the WoE values | — |
| Pruning | a feature whose coefficient has the wrong sign (a higher WoE must mean lower risk) or whose variance inflation factor is too high is removed, lowest IV first, and the model refitted; `BUR_NO_RECORD` is never removed; removed features are not replaced | VIF above 5 |
| Points | the intercept is spread evenly over the features, so the score is the sum of the bins' points | 600 points at 50:1 good:bad odds; 20 points double the odds |
| Reasons (D16) | the points each feature loses against its best bin, summed per reason group; hidden groups never shown (D53); missing and no-record bins of the score features count as missing history (D66); the four groups losing most | 4 per decline |

## Why

- **The break-even cutoff, not a tuned one.** D10 makes the cutoff a consequence of the economics. Tuning it on
  validation would make the baselines look better than the rule they represent, and the cutoff choice belongs to the
  decision layer (Phase 7).
- **A threshold chosen on training data for the rule.** The rule has one parameter, and choosing it on training outcomes
  is allowed by D63. The validation fold judges it like any other model.
- **Coarse bins of at least 5%.** A standard scorecard convention: each bin's WoE rests on at least 10,000 training
  applicants, and each bin carries enough points to explain.
- **Pruning on sign and VIF.** A scorecard with a wrong-sign coefficient gives points for higher risk, which cannot be
  explained to an applicant or a regulator. VIF catches features that duplicate a combination of others.
- **A paired bootstrap.** The policies are compared on the same applicants, so the interval reflects only how the
  decisions differ, not the luck of the sample.

## Results (2 December 2026; `reports/baselines.md`)

| Policy | ROC-AUC | Declined | Default among approved | Profit per 1,000 | Lift vs approve everyone [95% CI] |
| --- | --- | --- | --- | --- | --- |
| Approve everyone | — | 0% | 8.07% | 65.3 | — |
| Rule, stage A (score 1–2 mean ≥ 0.192) | — | 6.7% | 7.08% | 67.5 | +3.4% [+2.4%, +4.5%] |
| Rule, stages B, C (three-score mean ≥ 0.333) | — | 13.1% | 6.03% | 69.3 | +6.1% [+4.5%, +7.8%] |
| Scorecard, stage A | 0.717 | 9.8% | 6.42% | 69.2 | +6.0% [+4.7%, +7.3%] |
| Scorecard, stage B | 0.744 | 12.4% | 5.86% | 70.5 | +8.0% [+6.5%, +9.5%] |
| Scorecard, stage C | 0.752 | 12.4% | 5.82% | 70.7 | **+8.3% [+6.8%, +9.8%]** |

The stage A scorecard drops income type and the stage B scorecard drops income type and the last bureau credit date,
both for a wrong sign; the stage C scorecard keeps all 20 features.

## Consequences

1. **The bar for Phase 5 is the stage C scorecard**: +8.3% over approving everyone. The final system must reach +10%
   (D12), so gradient boosting has to add about 1.7 points of lift on top of the best simple model.
2. **Credit-bureau information pays; Home Credit's own history barely does in a scorecard.** Stage B adds +1.9%
   [+0.9%, +2.9%] over stage A; stage C adds +0.3% [−0.4%, +1.0%] over stage B. Phase 5 tests whether gradient boosting
   gets more out of the history tables.
3. **A single external score already gives about three quarters of the scorecard's gain** (+6.1% against +8.3%); the
   scorecard adds +2.1% [+1.0%, +3.1%] over the rule.
4. **The default rate among approved loans meets D13** (5.82% against 6.5%).
5. **Age is a fairness risk.** For every scorecard and for the three-score rule, applicants under 25 are approved at
   0.62–0.70 of the best-served band's rate, and at 0.65–0.72 among people who repay, below the 0.8 line of D15. Gender
   passes (0.93 and 0.94). This is measured, not judged; Phase 6 tests the age proxies (D40).
6. **No decline rests mainly on missing bureau history** in the stage C scorecard: the bureau group is the largest loss
   for none of the 5,722 declines and accounts for 7.3% of the points they lose. The Phase 7 rule of D53 still applies
   to later models.

## Alternatives considered

- **Tune the cutoff on validation.** Rejected above; the decision layer does it in Phase 7 with the review band.
- **A penalised (L2) logistic regression.** Hides wrong signs instead of removing the feature; a scorecard must be
  explainable feature by feature.
- **Fixed equal-width or business-chosen bins.** Not reproducible from the data, and harder to defend than a stated
  size and monotonicity rule.
- **Approve everyone with an external score above a fixed, round threshold.** Arbitrary; choosing the threshold on
  training data is the honest version of the same rule.

## Caveats

- One validation fold. The intervals cover sampling noise, not a different population.
- Placeholder economics (ADR 0002): the size of each lift depends on the margin and the LGD. The order of the three
  scorecards holds under the unit-weighted and term-scaled measures too; under the term-scaled margin the stage A
  scorecard (+6.2%) moves ahead of the three-score rule (+5.1%).
- The stage A scorecard, without the no-record flag, under-predicts thin-file default (9.27% against 9.98%), as expected
  from D67; stages B and C are within 0.15 points.
