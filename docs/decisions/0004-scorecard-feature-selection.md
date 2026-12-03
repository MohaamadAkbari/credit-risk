# ADR 0004 — Choose the scorecard's features by a fixed rule on the training fold

**Date:** 2026-12-02, revised the same day after the senior review · **Status:** Proposed (engineer, at the owner's request) · **Related:** D03, D20, D40, D52, D53, D57, D62, D63, D66, D67; Phase 3 review finding 3; senior review findings 1, 4, 5

## Context

Phase 4 compares two baselines (D03): approving everyone, and a logistic-regression **scorecard** on weight-of-evidence
(WoE) bins, the industry standard. Stage C has 158 features. On the training fold, 85 of them have an information
value (IV) below 0.02, many come in near-duplicate pairs, and a scorecard needs a short, stable list: every feature
gets points, a coefficient and possibly a decline reason. The Phase 3 review (finding 3) asked for the selection rule
to be written down **before** the scorecard is built, so that the list is not picked by hand after seeing validation
results.

Gradient boosting (Phase 5) handles weak and correlated inputs itself, so this rule applies to the scorecard only.

## Decision

For each stage (A, B and C, so the scorecard can follow the same A → B → C ablation as the main model), on the
**training fold only** (D63), with thresholds in `configs/feature_selection.yaml`:

| Step | What happens | Threshold |
| --- | --- | --- |
| 1. Bin | numeric features get ten quantile bins plus a missing bin; categories keep their levels, rare ones grouped (the same bins as feature shapes, D57) | levels under 1% → OTHER |
| 2. No bureau record | applicants with no bureau record get a neutral bin (WoE 0) in the bureau features, and in the bureau-derived application columns when missing; their IV is measured on applicants with a record. `BUR_NO_RECORD` carries the fact once and is always included in stages B and C (D67) | — |
| 3. Near-constant | dropped: one value covers almost the whole fold | ≥ 99% |
| 4. Weak | dropped: IV on the fold is below the usual "no signal" line | IV < 0.02 |
| 5. Unstable | dropped: IV falls below the line in either random half of the fold, or the bin pattern differs between the halves | IV < 0.02 in a half; rank correlation of bin WoE < 0.5 |
| 6. Flag | IV so high that a leak is worth ruling out (kept: the leakage table allows the feature) | IV ≥ 0.5 |
| 7. Redundant | dropped: taken in order of IV, it correlates with a feature already kept, by **either** the rank correlation of the values where both are present **or** the correlation of their WoE values | \|r\| ≥ 0.7 |
| 8. Cap | dropped: the stage already has enough features (always-included ones counted) | 20 |

`make select` writes the lists (`configs/selected_features.json`, which records the fingerprints of the features and
the split it read; it refuses either if it differs from its manifest), every feature's status and reason
(`configs/feature_selection.csv`) and a report (`reports/feature_selection.md`).

**Phase 4 then fits the scorecard** on the selected features: coarse WoE bins of at least 5% of the fold each,
monotone for features whose shape is up or down (D57), the neutral no-record bin kept at WoE 0; logistic regression
on the WoE values; any feature with a coefficient of the wrong sign or a variance inflation factor above 5 is removed
and the model refitted. Removed features are not replaced, so the final list can be shorter than 20.

## Why two measures of redundancy

WoE correlation alone missed the clearest duplicate. Loan amount and goods price have a rank correlation of 0.98,
but their WoE values correlate only 0.68: the missing bin and their zig-zag risk patterns (round amounts) dilute it.
The same happened to external score 1 and the mean of scores 1 and 2 (0.82 against 0.45). Rank correlation on the
rows where both are present catches these; WoE correlation still covers categories, which have no rank.

## Why "no bureau record" is carried once (D67)

Without step 2, an applicant with no bureau record has a missing value in score 3, both bureau dates and the bureau debt
ratio, and each feature turns it into its own missing bin. A quick WoE logistic scorecard on the 20 stage C features
(fitted on the training fold, scored on the validation fold):

| Encoding | Validation ROC-AUC | Thin-file applicants, predicted default | Observed |
| --- | --- | --- | --- |
| Missing bins in each feature | 0.7536 | 9.50% | 9.98% |
| `BUR_NO_RECORD` plus neutral bins | 0.7536 | 9.97% | 9.98% |

The gap is about 1.3 standard errors on 6,711 applicants, so this is supporting evidence, not proof. The design reasons
carry the decision: the effect is estimated once instead of as the sum of four shrunken coefficients; it sits in the
group the business wants to grow (D01); and Phase 7 can see, in one feature, when a decline rests on missing history,
which D53 requires. It also follows the owner's decision that no or limited bureau history can be a feature.

## Evidence for the cap of 20

The same quick scorecard, adding candidates in order of IV (no-record flag first), scored on the validation fold:

| Features | 5 | 10 | 15 | **20** | 25 | 30 | 40 | 51 (all candidates) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ROC-AUC | 0.7330 | 0.7397 | 0.7450 | **0.7536** | 0.7553 | 0.7553 | 0.7567 | 0.7584 |
| Coefficients with the wrong sign | 0 | 0 | 0 | 0 | 0 | 1 | 5 | 10 |

Gains flatten after 20 (+0.002 to 25), and from 30 features some coefficients take the wrong direction, which a
scorecard cannot use. This check uses the validation fold to compare candidate models, as D63 allows; it does not
choose features.

## Result (2 December 2026, after the rebuild; 215,251 training-fold applicants)

| Stage | Pool | Selected | Over the cap | Redundant | Unstable | Weak | Near-constant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 83 | 20 | 0 | 18 | 1 | 33 | 11 |
| B | 117 | 20 | 9 | 21 | 2 | 53 | 12 |
| C | 158 | 20 | 31 | 16 | 3 | 75 | 13 |

Stage C keeps the no-record flag; the mean of the three external scores and score 3; loan term, employment length,
goods price and the credit-to-goods ratio; card utilisation; three bureau features (debt ratio and the two credit
dates); two earlier-refusal features; two late-instalment features; four application categories (occupation, income
type, organisation, education); and the region rating. The lists are in `reports/feature_selection.md`.

## Consequences

1. **Decline reasons (resolved by the owner, D66).** The external-score values, score 3 and the three-score mean
   included, give "External credit scores"; only their missing values stay in the hidden bureau group. In stage C, 4
   of the 20 features never give a reason: the no-record flag, the two bureau dates and the bureau debt ratio. Phase 7
   needs a rule for declines that rest mainly on them (D53).
2. **Age proxies are selected** (D40): employment length and income type (pension status) in every stage, and two
   document dates in stage A. Phase 6 measures the fairness gap with and without them.
3. **One flag:** the three-score mean has IV 0.60, above the leakage-check line. Its inputs are the external scores,
   already marked `review` in the leakage table (D38); nothing new.

## Alternatives considered

- **One feature per reason-code group.** The groups exist for decline reasons, not for redundancy: the employment
  group would keep employment length and lose occupation and organisation, which carry different information.
- **Stepwise selection on validation ROC-AUC.** Uses the validation fold many times for selection, so its later
  comparison between models is biased, and the result is harder to explain.
- **L1-regularised logistic regression.** A reasonable Phase 5 comparison; not a scorecard procedure a model-risk
  reviewer expects.
- **No cap.** The scorecard would carry 51 stage C features, many with IV near 0.02 and ten with the wrong sign.
- **Leave "no record" in each feature's missing bin.** Simpler, but it prices thin-file applicants through four
  coefficients fitted mostly on other applicants, and hides the effect from Phase 7.

## Caveats

- Fine-bin IV is biased upward for features with many bins and few rows per bin. The half-sample test limits how
  much this matters, and Phase 4's coarse bins remove most of it.
- The halves are random applications from one fold: they measure sampling noise, not drift. A drift test needs
  Kaggle's test file, deferred by D64.
- Score 3 is present for 1,344 applicants without a bureau record; under step 2 their score 3 still counts (only
  missing values go to the neutral bin).
- The thresholds (0.02, 0.7, 20) are the usual credit-scoring values. The cap is checked above; the others are not
  tuned. Changing any of them is a decision, recorded here.
