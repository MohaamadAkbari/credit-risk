# ADR 0004 — Choose the scorecard's features by a fixed rule on the training fold

**Date:** 2026-12-02 · **Status:** Proposed (engineer, at the owner's request) · **Related:** D03, D20, D40, D52, D53, D57, D62, D63; Phase 3 review findings 3 and 4

## Context

Phase 4 compares two baselines (D03): approving everyone, and a logistic-regression **scorecard** on weight-of-evidence
(WoE) bins, the industry standard. Stage C has 157 features. On the training fold, 84 of them have an information
value (IV) below 0.02, many come in near-duplicate pairs, and a scorecard needs a short, stable list: every feature
gets points, a coefficient and possibly a decline reason. The Phase 3 review (finding 3) asked for the selection rule
to be written down **before** the scorecard is built, so that the list is not picked by hand after seeing validation
results.

Gradient boosting (Phase 5) handles weak and correlated inputs itself, so this rule applies to the scorecard only.

## Decision

For each stage (A, B and C, so the scorecard can follow the same A → B → C ablation as the main model), on the
**training fold only** (D63), with thresholds in `configs/feature_selection.yaml`:

| Step | A feature is dropped when | Threshold |
| --- | --- | --- |
| 1. Bin | — numeric features get ten quantile bins plus a missing bin, as in feature shapes (D57); categories keep their levels, rare ones grouped | levels under 1% → OTHER |
| 2. Near-constant | one value covers almost the whole fold | ≥ 99% |
| 3. Weak | IV on the fold is below the usual "no signal" line | IV < 0.02 |
| 4. Unstable | IV falls below the line in either random half of the fold, or the bin pattern differs between the halves | IV < 0.02 in a half; rank correlation of bin WoE < 0.5 |
| 5. Flag | IV is so high that a leak is worth ruling out (the feature is kept: the leakage table allows it) | IV ≥ 0.5 |
| 6. Redundant | taken in order of IV, it correlates with a feature already kept, by **either** the rank correlation of the values where both are present **or** the correlation of their WoE values | \|r\| ≥ 0.7 |
| 7. Cap | the stage already has enough features | 20 |

`make select` writes the lists (`configs/selected_features.json`, which records the fingerprint of the features
it read), every feature's status and reason (`configs/feature_selection.csv`) and a report
(`reports/feature_selection.md`).

**Phase 4 then fits the scorecard** on the selected features: coarse WoE bins of at least 5% of the fold each,
monotone for features whose shape is up or down (D57); logistic regression on the WoE values; any feature with a
coefficient of the wrong sign or a variance inflation factor above 5 is removed and the model refitted. Removed
features are not replaced, so the final list can be shorter than 20.

## Why two measures of redundancy

WoE correlation alone missed the clearest duplicate. Loan amount and goods price have a rank correlation of 0.98,
but their WoE values correlate only 0.68: the missing bin and their zig-zag risk patterns (round amounts) dilute it.
The same happened to external score 1 and the mean of scores 1 and 2 (0.82 against 0.45). Rank correlation on the
rows where both are present catches these; WoE correlation still covers categories, which have no rank. Both are
measured on the training fold.

## Result (2 December 2026, 215,251 training-fold applicants)

| Stage | Pool | Selected | Over the cap | Redundant | Unstable | Weak | Near-constant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 83 | 20 | 0 | 18 | 1 | 33 | 11 |
| B | 116 | 20 | 6 | 20 | 3 | 55 | 12 |
| C | 157 | 20 | 27 | 16 | 4 | 77 | 13 |

The lists are in `reports/feature_selection.md`. Stage C keeps the mean of the three external scores and score 3,
loan term, employment length, goods price, the credit-to-goods ratio, card utilisation, three bureau features, two
earlier-refusal features, two late-instalment features, four application categories (occupation, income type,
organisation, education), the region rating and the phone-change date. The cap binds in stages B and C: 27 stage C
features passed every test but rank below the twentieth.

## Consequences the owner should see

1. **The strongest features never give a decline reason.** Under D50 the three-score mean and score 3 sit in the
   bureau block, and under D53 (owner, 2 December) that block is never shown. In stage C, 5 of the 20 selected
   features are in it (the score mean, score 3, two bureau dates and the bureau debt ratio), including the two
   strongest. A decline driven mainly by a low score would then cite weaker reasons. The intent of D53 is to avoid
   "no credit history"; a *low* score is not the same thing. **Owner question:** should the score features count
   in the "External credit scores" reason, with only their missing values hidden?
2. **Age proxies are selected** (D40): employment length and income type (pension status) in every stage, and two
   document dates in stage A. Phase 6 measures the fairness gap with and without them.
3. **One flag:** the three-score mean has IV 0.60, above the leakage-check line. Its inputs are the external scores,
   already marked `review` in the leakage table (D38); nothing new.

## Alternatives considered

- **One feature per reason-code group.** Simple, but the groups exist for decline reasons, not for redundancy: the
  employment group would keep employment length and lose occupation and organisation, which carry different
  information (their correlation is below 0.7).
- **Stepwise selection on validation ROC-AUC.** Uses the validation fold many times for selection, so its later
  comparison between models is biased, and the result is harder to explain.
- **L1-regularised logistic regression.** A reasonable Phase 5 comparison; not a scorecard procedure a model-risk
  reviewer expects.
- **No cap.** The scorecard would carry 47 stage C features, many with IV near 0.02, each needing bins, points and a
  reason.

## Caveats

- Fine-bin IV is biased upward for features with many bins and few rows per bin. The half-sample test limits how
  much this matters, and Phase 4's coarse bins remove most of it.
- The halves are random applications, not persons; the 588 people with two applications are 0.4% of rows.
- The thresholds (0.02, 0.7, 20) are the usual credit-scoring values, not tuned. Changing them is a decision, recorded
  here, not a tuning step.
