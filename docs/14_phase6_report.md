# P01 Credit Default Risk — Phase 6 report: evaluation and the choice of model

*5 December 2026. Plan: ADR 0009 (D90–D99); fitting protocol: ADR 0010 (D100–D104); results and close-out: ADR 0011
(D105–D110). Generated numbers: `reports/evaluation.md` / `.json` (`make evaluate`, reproduced by
`make check-reports`). Everything was fitted on the 215,251 training-fold applicants and scored once on the 46,133
validation-fold applicants, on the owner's Mac (D104: macOS arm64, Python 3.10.12, the locked versions). The test fold
has not been read: it is scored once, on the finished system, at the end of Phase 7 (D92).*

## Summary

- **The model is CatBoost on all 158 stage C features** (4,146 trees of depth 4), chosen by the pre-registered D73
  rule and frozen (D105). It gains **+12.5% [+10.7%, +14.4%]** profit over approving everyone and **+3.9%
  [+2.7%, +5.0%]** over the Phase 4 scorecard (73.5 against 65.3 and 70.7 per 1,000 of principal). It does better than
  both benchmarks in all twelve cells of the economics grid.
- **All eight candidates are level on profit**, within 0.6% of the best, LightGBM C. The three boosting libraries are
  interchangeable on profit, and on the age ratio within noise. The gain over the scorecard comes from the data
  (158 features against 20) and from non-linearity, not from the library.
- **It passes every gate but age:** age ratio among repayers 0.773 [0.753, 0.794] against 0.8 (D73). D98's 0.75
  fallback is judged on the finished system after Phase 7. It declines 12.1% of applicants against D14's 10% cap,
  which Phase 7 settles (E4).
- **Two limitations to disclose:**
  - Every model, the benchmarks included, understates men's risk by about 1 point and overstates women's by about 0.4.
  - The external credit scores lead 81% of declines and carry most of the age signal.

## What Phase 6 did

| Step | Outcome |
| --- | --- |
| XGBoost and CatBoost tuned (D99), 40 Optuna trials each, 5-fold CV inside the training fold | XGBoost: best CV log-loss 0.23652 (trial 31, depth 4, 1,367 rounds); CatBoost: 0.23721 (trial 39, depth 4, 4,146 rounds); LightGBM (Phase 5) 0.23696 |
| Training that survives three-minute sessions (D100) | XGBoost in seeded 100-round chunks; CatBoost from its own snapshots, bit-identical to uninterrupted training |
| Platform check (D104) | LightGBM reproduced on the Mac to 1e-16; XGBoost did not (different random sampling), so XGBoost and CatBoost were tuned and fitted on the Mac |
| Calibration check (D93), out of fold | Only the monotone LightGBM variant was over the limit (0.57 points) and got a Platt correction |
| D73 rule over eight candidates (D91) | Most profitable: LightGBM C; all eight in the profit-level set; highest age ratio: CatBoost C |
| Hypotheses H11–H14 (D102) | All supported: XGBoost and CatBoost level with LightGBM; dropping the age proxies costs neither a significant amount (at most 0.8–0.9%) |
| Reason codes (D94, D95), fairness audit (D96), slices and error analysis (D97, D107), calibration by group (D106) | Below |

## The chosen model on validation

| Measure | CatBoost C | LightGBM C | Logistic regression (all features) | Scorecard C |
| --- | --- | --- | --- | --- |
| ROC-AUC | 0.7849 | 0.7862 | 0.7682 | 0.7520 |
| Brier score | 0.0661 | 0.0660 | 0.0671 | 0.0686 |
| Declined | 12.1% | 12.7% | 12.0% | 12.4% |
| Default rate among approved (D13 ≤ 6.5%) | 5.33% | 5.22% | 5.51% | 5.82% |
| Profit per 1,000 of principal | 73.5 | 73.7 | 72.4 | 70.7 |
| Age ratio among repayers (D73 ≥ 0.8) | 0.773 | 0.763 | 0.764 | 0.696 |
| Gender ratio among repayers (D15 ≥ 0.8) | 0.959 | — | 0.960 | 0.945 |

CatBoost C against LightGBM C: −0.3% [−1.0%, +0.4%] profit; +0.0095 [−0.0026, +0.0228] age ratio. Neither difference
is significant. The model declines fewer applicants because its predictions run 0.13 points low on average (7.94%
against 8.07%); that is inside D93's limit, and it explains part of the age-ratio edge.

## Calibration (D93, D106)

The model is well calibrated overall: decile error 0.25 points out of fold and 0.32 on validation. Within groups (validation,
predicted minus observed, in points; **bold** = outside the 95% interval of the observed rate):

| Group | CatBoost C | Logistic regression | Scorecard C |
| --- | --- | --- | --- |
| Women (30,360) | **+0.38** | **+0.50** | **+0.44** |
| Men (15,773) | **−1.14** | **−1.05** | **−1.08** |
| State servants (3,235) | **−0.95** | **−1.02** | −0.34 |
| Age 35–44 (12,792) | **−0.57** | **−0.56** | −0.37 |
| Under 25 (1,869) | +0.18 | +0.46 | +0.59 |

**The gender gap is in the data, not in CatBoost:** the scorecard and the logistic regression show it too. Gender is not an
input (D23), and correcting the gap would need it, so it is reported, not gated (D106). The out-of-fold overstatement
for under-25s (+2.07 points) is not confirmed on validation (+0.18 ± 1.6).

## Fairness (D96)

- **Age:** approval among repayers rises with age, from 76.5% under 25 to 99.0% at 65+. The under-25 ratio is 0.906
  [0.880, 0.932] against 25–34 and 0.773 [0.753, 0.794] against 65+. So the gate fails mainly because the oldest band is
  approved almost without exception.
- **Inputs that carry age:** the external scores dominate, with mean SHAP +0.50 log-odds under 25 against −0.18 at 65+.
  The employment group follows (+0.12 against −0.18); document and registration dates barely matter (|SHAP| ≤ 0.03).
  Dropping the five D74 proxies cannot close the gap, and the reduced-proxy variants confirm it (0.765–0.770).
- **Gender:** 0.959 [0.952, 0.965] among repayers; passes. See the calibration note above.
- **Thin file (D72):** approval 83.1% against 88.7% with a bureau record (ratio 0.94 ≥ 0.92); thin-file profit 63.8
  per 1,000, above approving all of them. Passes.

## Reason codes (D94, D95)

Every decline has four reasons that may be shown; the top reason is the same under the other four seeds for 96% of
declines. The external-score group leads 81% of declines. 7.4% are flagged for Phase 7's D53 rule, because their
largest contribution is the never-shown bureau group. Education would have been cited for 0.1% (D95 hides it).
About 10% of declines lead with a feature that has no applicant-facing name yet (for example `CC_UTIL_LATEST_MEAN`);
Phase 7 names them (D110).

## Error analysis (D97, D107)

The 50 approved applicants who defaulted with the lowest predicted risk, and the 50 declined applicants who repaid
with the highest. For each, the reason group that moved the prediction most, and the context against its share among
all such errors.

**Approved but defaulted: applicants who looked safe.**
- The external scores made 40 of the 50 look safe. 74% of the 50 are in the top third of external scores, against 20%
  of all approved defaulters; 56% have all three scores, against 34%.
- Over-represented: pensioners (36% of the 50 against 16% of all approved defaulters), state servants (22% against 7%)
  and ages 55–64 (38% against 18%). No one is under 25.
- These are stable-profile applicants whose default no application-time feature predicts: most likely a later life
  event (illness, job loss).
- **Mostly not fixable** by the model. One part is: the model understates state servants' risk by about 1 point. A
  correction by income type, an input, fitted on out-of-fold predictions only, could be tried in a later iteration.
  Pensioner status is an age proxy (D74), so any such correction must be checked against the age gate.

**Declined but repaid: applicants the external scores held back.**
- All 50 are in the bottom third of external scores, against 87% of all declined repayers; 42 were declined mainly
  because of them.
- Over-represented: under-25s (24% of the 50 against 9% of all declined repayers), wage earners (76% against 69%), and
  applicants with two of the three scores (72% against 53%).
- 49 of 50 have earlier Home Credit loans, but so do 96% of all declined repayers, so that history does not single
  them out.
- 7 were declined mainly on the hidden bureau group: thin or missing bureau history.
- **Partly fixable, by policy rather than by the model:**
  - The 7 bureau-led declines are exactly what D53's rule exists for: Phase 7 sends such declines to manual review.
  - For young applicants with low external scores, the review band of Phase 7 (E1, E7) is the lever. Phase 7 prices
    its age effect against the 7.99% default rate of the under-25s the model already approves.
  - A better model will not fix it: the external scores are a vendor's input that already carries the age signal.

**Not over-represented** in either group: thin files (12% and 16% of the cases against 16% and 20%), product, loan size
and earlier Home Credit history. Nothing points to a data error or a leak.

## Slices (D97)

ROC-AUC is weakest for under-25s (0.738), 65+ (0.749), revolving loans (0.752) and lower secondary education (0.702 on
572 applicants). Profit per 1,000 runs from 49.1 (under 25) to 91.9 (65+), and from 56.5 (region rating 3) to 89.6
(rating 1). The model ranks applicants about as well in every large group (0.77–0.79).

## Reproducibility

- `make check-reports ARGS="baselines experiments evaluation"` reproduces on the Mac.
- The lock file was regenerated there (Darwin, 80 packages).
- The evaluation records its environment, and an MLflow run of the chosen model is in experiment `p01-credit-risk-phase6`.
- LightGBM reproduces across Linux and the Mac. XGBoost and CatBoost training reproduce only on the build they ran on,
  so retraining is pinned to the reference environment and Phase 8 checks serving predictions (D110).

## Limits

- One validation fold. The test fold is read once, at the end of Phase 7.
- The cutoff is the break-even 16.7%; the profit-optimal cutoff, the review band and the age gate of the whole system
  are Phase 7.
- The economics are placeholders (ADR 0002); the result holds across the D71 grid.
- The CatBoost study was still improving at its last trial (D109): the model may be slightly under-tuned, which can only
  understate it.

## Handed to Phase 7

Cutoff and review band for CatBoost C, judged on profit, the decline cap (D14, E4) and the age gate as a system (D73,
D98). Also from Phase 6:
- the D53 rule for bureau-led declines (7.4%);
- names for every reason group;
- the D105 check at an equal decline rate;
- the error patterns above.
