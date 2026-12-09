# P01 Credit Default Risk — Senior Manager Review: Phase 3 close-out and Phase 4 preparation

*2 December 2026. Reviewed: the Phase 3 review and its resolution (`docs/05_manager_review_phase3.md`), the feature
dictionary (D65), the scorecard feature-selection rule and its results (D62, ADR 0004), the decision-log changes of
2 December, and the owner's decisions of the same day. Numbers come from re-runs on the **training fold**; the two
model comparisons below use the **validation fold**, which D63 allows for comparing models. The test fold was not read.*

## Verdict

The direction is right and the work is careful: the leakage rules are enforced by code, the split and the features
are fingerprinted, and the selection rule was written before any model. But three things had to change **before** a
scorecard is fitted, because changing them afterwards would invalidate its results. All three are now done:

1. **"No bureau record" was counted in four places and priced wrong.** It sat in the missing bins of four selected
   stage C features, and a quick scorecard under-predicted thin-file risk. It is now one feature, `BUR_NO_RECORD`
   (D67), which also matches the owner's decision that no or limited bureau history can be a feature.
2. **Two features known to be wrong were about to enter Phase 4** (Phase 3 review findings 2 and 8). They are fixed
   and the feature tables rebuilt.
3. **The selection read the split without checking it, and two reports gave different IVs for the same feature.**
   Both are fixed.

The owner's two decisions are applied: bureau history stays a model input but is never a decline reason (D53), and the
external-score values give the "External credit scores" reason (D66).

## Findings

| # | Severity | Finding | Action | Status |
| --- | --- | --- | --- | --- |
| 1 | High | "No bureau record" spread over the missing bins of four selected features; thin-file risk under-predicted | One flag, `BUR_NO_RECORD`, carries it; other bureau features get a neutral bin for no-record applicants (D67) | Done |
| 2 | Medium | Running loans miss revolving lines; one bureau amount ignores the currency rule (Phase 3 findings 2, 8) | Fixed, tested, features rebuilt; stage A unchanged | Done |
| 3 | Medium | Feature selection and feature shapes read the split without checking it; shapes read features without checking them | Both now refuse a split or feature table that differs from its manifest | Done |
| 4 | Low | Two different IVs for the same categorical feature (feature shapes 0.081, selection 0.077 for occupation) | One binning function shared; shapes, data dictionary and dashboard data regenerated | Done |
| 5 | Low | The cap of 20 features was asserted, not shown | Validation check: gains flatten after 20, wrong-sign coefficients appear from 30. Cap kept | Done |
| 6 | Low | The feature dictionary repeated Kaggle's errors and one long shared description for 21 building columns | Corrected meanings; plain meaning per building column | Done |
| 7 | Low | Redundant pair not grouped for reason codes; bureau coverage not noted (Phase 3 findings 7, 6) | Grouped as "Number of earlier loans with us"; noted in the features report | Done |
| 8 | Low | Selection output did not record the split it used; one unreachable line of code | Split fingerprints recorded; line removed | Done |
| 9 | Process | About 30 files change between commits | Commit by topic (see the end) | Owner |
| 10 | Open | Stability is tested on two halves of one fold, which measures sampling noise, not drift | Accepted for now; the drift test on Kaggle's test file is deferred by D64 | Open |
| 11 | Open | No lock file (Phase 3 finding 9) | Still open | Open |

## Details

### 1. "No bureau record" counted four times (High)

Before today, an applicant with no bureau record had a missing value in score 3, both bureau dates and the bureau debt
ratio. Each of those features turned the missing value into its own WoE bin. A logistic scorecard fits one coefficient
per feature, tuned mostly on applicants who do have a record. So the thin-file effect came out as the sum of four
shrunken missing-bin effects, not as one estimated effect.

A quick WoE logistic scorecard on the 20 selected stage C features (training fold; validation fold scored):

| Encoding | Validation ROC-AUC | Thin-file applicants, predicted default | Observed |
| --- | --- | --- | --- |
| Missing bins in each feature (before) | 0.7536 | 9.50% | 9.98% |
| `BUR_NO_RECORD` plus neutral bins (now, D67) | 0.7536 | **9.97%** | 9.98% |

The gap is 0.48 points on 6,711 thin-file applicants, about 1.3 standard errors, so on its own it would not prove much.
But the mechanism is clear, the group is the one the business wants to grow (D01), the fix costs nothing in ranking
power, and it gives Phase 7 one place to see when a decline rests on missing history (D53). The selection now measures
bureau features on applicants who have a record, and always includes the flag in stages B and C.

### 2. Two known-wrong features fixed before the scorecard (Medium)

- **Running loans** now count every approved loan that has not ended (last due date 365243), so open credit lines
  and cards are included. The values change for 59,356 applicants. A unit test covers an open revolving line and an
  ended loan.
- **Largest amount ever overdue** now uses the main currency only, as D48 requires: 114 applicants change.

After the rebuild, stage A's fingerprint is unchanged, and stages B and C differ only in these three columns and the
new flag (158 features in stage C). `BUR_NO_RECORD` matches the audit table's thin-file flag for every applicant but
one: that applicant's only bureau credit was updated after the application and is dropped.

### 3. Steps that read labels now check what they read (Medium)

`credit_risk.data.split.load_split` refuses a `split.parquet` whose folds differ from `configs/split_manifest.json`.
Feature selection and feature shapes use it, and shapes now reads features through `load_stage`, which checks their
fingerprint. Before this, a stale or rebuilt split would have changed which rows count as training without any error.

### 4. One IV per feature (Low)

Feature shapes kept every level of a category, while selection grouped levels rarer than 1%, so occupation showed IV
0.081 in one report and 0.077 in the other. Both now use one binning function (`credit_risk.features.shapes.fine_bins`).
Numeric features did not change. The categorical IVs in feature shapes, the data dictionary and the dashboard data are
regenerated.

### 5. Evidence for the cap of 20 (Low)

The same quick scorecard, adding candidates in order of IV, scored on the validation fold:

| Features | 5 | 10 | 15 | **20** | 25 | 30 | 40 | 51 (all candidates) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ROC-AUC | 0.7330 | 0.7397 | 0.7450 | **0.7536** | 0.7553 | 0.7553 | 0.7567 | 0.7584 |
| Coefficients with the wrong sign | 0 | 0 | 0 | 0 | 0 | 1 | 5 | 10 |

Going from 20 to 25 features gains 0.002, and from 30 the model starts giving features the wrong direction, which a
scorecard cannot use. The cap stays at 20. These are diagnostic fits, not the Phase 4 scorecard.

### 6–8. Smaller fixes (Low)

- The dictionary corrects Kaggle's description of `FLAG_WORK_PHONE` (it says home phone) and of the yearly
  bureau-enquiry count, and gives each building column a plain meaning ("Building where the client lives: highest
  floor (average; normalised by Home Credit)").
- `PREV_APPROVED_COUNT` and `POS_LOAN_COUNT` (r 0.95) now share one reason; the features report notes that 65% of
  applicants with a bureau record have no monthly bureau history.
- `configs/selected_features.json` records the split fingerprints next to the feature fingerprint.

## Owner decisions applied (2 December)

| Decision | What changed | Where |
| --- | --- | --- |
| No or limited bureau history **can be a feature** (never a decline reason) | `BUR_NO_RECORD` added to the bureau block and always included in the stage B and C scorecards | D53, D67, `credit_risk.features.bureau`, `configs/feature_selection.yaml` |
| External-score **values** give "External credit scores"; only their missing values stay hidden | Score 3 and the three-score mean and minimum moved to the external-scores group; their missing values route to the hidden bureau group | D66, `configs/reason_codes.yaml` |

Effect on stage C: the two strongest features now give a decline reason. Four of the 20 selected features never do:
the flag, the two bureau dates and the bureau debt ratio. Phase 7 needs a rule for declines that rest mainly on them.

## What changed in the selection

| Stage | Pool | Selected | Over the cap | Redundant | Unstable | Weak | Near-constant |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | 83 | 20 | 0 | 18 | 1 | 33 | 11 |
| B | 117 | 20 | 9 | 21 | 2 | 53 | 12 |
| C | 158 | 20 | 31 | 16 | 3 | 75 | 13 |

Stage A is unchanged. Stage C gains `BUR_NO_RECORD` and loses its twentieth feature, the phone-change date. Measured on
applicants with a record, score 3 rises from IV 0.33 to 0.38 and the bureau debt ratio from 0.058 to 0.088. Stage B
also picks up two more bureau features: active credits and the planned end of the last active credit.

## Checks

74 unit tests pass (3 new); lint is clean; `make verify` matches the new manifest; the split check passes.

## Before the scorecard is fitted

1. **Owner sign-off** on D62 (selection rule) and D67 (no record carried once); both are Proposed.
2. **Commit by topic** on `feature/phase4-baselines`. Suggested commits:
   - the feature fixes and the rebuild: code, tests, `configs/feature_manifest.json`;
   - the owner's reason-code decisions: `configs/reason_codes.yaml`, D53, D66;
   - the selection rule changes and the regenerated reports;
   - the reviews and the decision log.
