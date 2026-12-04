# ADR 0009 — Phase 6 plan: the candidate set, the choice rule, and one look at the test fold

**Date:** 2026-12-04 · **Status:** Accepted (decided by Claude as manager on the owner's delegation, 4 December: "be a
manager… review the results and make decisions for Phase 6"; the owner may overturn any of them). **Amended by the owner
the same day: D98 (age-gate fallback of 0.75) and D99 (XGBoost and CatBoost carried into Phase 6); see the end.** · **Related:** D10,
D16, D20, D22, D53, D63, D73, D75, D79, D86–D89, ADR 0006, ADR 0007, ADR 0008, `docs/11_phase5_closing_review.md`

## Context

Phase 5 is closed (`docs/11_phase5_closing_review.md`). It leaves:

- **One model family ahead.** On the full training fold, LightGBM stage C gains +12.9% [+11.0%, +14.8%] over approving
  everyone, +1.9% [+1.0%, +3.0%] over a logistic regression on the same features and +1.9% over an MLP. On a sample,
  tuned LightGBM, XGBoost and CatBoost finish level, ahead of the random forest, the MLP, the SVMs and the linear models.
- **Four LightGBM variants that cannot be told apart on profit** (validation, paired bootstrap against LightGBM C):

| Variant | Profit vs LightGBM C [95% CI] | Age ratio among repayers [95% CI] |
| --- | --- | --- |
| LightGBM C | — | 0.763 [0.744, 0.786] |
| LightGBM C, reduced-proxy | −0.07% [−0.63%, +0.46%] | 0.765 [0.746, 0.787] |
| LightGBM C, monotone | −0.44% [−1.03%, +0.11%] | 0.744 [0.724, 0.764] |
| LightGBM C, monotone, reduced-proxy | −0.37% [−0.99%, +0.21%] | 0.759 [0.738, 0.780] |
| *Logistic regression, all features* | −1.84% [−2.89%, −0.98%] | 0.764 |
| *MLP* | −1.88% [−2.81%, −0.99%] | 0.789 |
| *Scorecard C* | −4.04% [−5.11%, −3.01%] | 0.696 |

- **One gate failing for every candidate**: the age ratio among repayers (0.8 needed, D73). For LightGBM C, applicants
  under 25 who repay are approved at 0.90 of the 25–34 band's rate, 0.80 of the 55–64 band's and 0.76 of the 65+ band's.
- **A plan whose last step would read the test fold twice**: the project plan scores the test fold in Phase 6, and
  Phase 7 then changes the cutoff and adds a review band, which would need a second look.

## Decisions

### D90 — LightGBM is the model family; the other families are not carried

*Amended by D99: XGBoost and CatBoost are carried as well.*

Phase 6 evaluates LightGBM only. CatBoost, XGBoost, the random forest, the MLP, the SVMs and the linear models stop at
Phase 5.

- **Why:** none beats LightGBM. After tuning, XGBoost and CatBoost are within about 0.001 hold-out log-loss of it on the sample,
  and the full-data runs put the logistic regression and the MLP significantly below it. LightGBM is the only family with
  a full-data study, five-seed results, monotone and reduced-proxy variants, and bit-identical results across machines
  (CatBoost is not; review finding 1). It has exact SHAP values built in, which the reason codes need (D94).
- **Revisit only if** no LightGBM variant can give reason codes or calibrated probabilities that meet D16 and D19.
- **Kept as benchmarks, not candidates:** the stage C scorecard (also the fallback of D22) and the all-feature logistic
  regression (the most transparent model that meets the profit target), reported beside the chosen model.

### D91 — The candidate set and the choice rule, fixed now

*Amended by D99: the candidate set grows to eight; the rule is unchanged.*

The candidates are the four stage C LightGBM variants above, exactly as fitted in Phase 5 (seed 42, D79). Phase 6
applies the D73 rule on the validation fold once, after the calibration check (D93):

1. Take the most profitable candidate.
2. Keep the candidates whose paired 95% interval of the profit difference with it includes zero.
3. Among them choose the highest age ratio among repayers.

**On Phase 5's numbers the rule selects LightGBM C, reduced-proxy** (0.765, all four variants qualify). The rule is
fixed so that Phase 6 cannot choose on anything else; if calibration changes a candidate, the rule is rerun on the
changed numbers and the change is logged. Differences in age ratio within the set are small (0.744–0.765), so the
choice is mainly about dropping the five age proxies at no measurable cost.

### D92 — The test fold is scored once, at the end of Phase 7, on the frozen system

Phase 6 works on the validation fold only. The test fold is scored once, after Phase 7 has fixed the cutoff and the
review band, on the whole system: model, calibration (if any), cutoff, review band and reason codes. **This amends the
project plan's Phase 6 and D79's "Phase 6 scores the test fold once".**

- **Why:** Phase 7 changes the decision policy. A test score in Phase 6 would be stale after Phase 7, and a second one
  would make the test fold a tuning set. One look at the finished system is what D20 intends.

### D93 — Calibration: checked on training data, corrected only if needed, never fitted on validation

- Measure calibration on the training fold's out-of-fold predictions (the Phase 5 5-fold CV) and on the validation fold:
  decile error, mean predicted against observed, thin-file, by age band and by product.
- Recalibrate (Platt or isotonic, whichever has the lower out-of-fold log-loss) only if the out-of-fold decile error
  exceeds 0.5 points or the mean prediction is off by more than 0.3 points. The calibrator is fitted on out-of-fold
  training predictions, never on validation.
- Phase 5 measured 0.32 points and 8.00% against 8.07% on validation for LightGBM C, so no correction is expected.

### D94 — Reason codes from exact SHAP values, summed by reason group

- Per-applicant contributions from LightGBM's exact TreeSHAP (`pred_contrib`; no new library), summed within the groups
  of `configs/reason_codes.yaml` (D52).
- **The hidden bureau group is summed as one unit** (Phase 5 review finding 2): the model reads "no bureau record" from
  many missing bureau values, so only the group total says whether a decline rests on missing history.
- A decline cites up to four shown groups with the largest risk-increasing contributions (D16). A decline whose largest
  group contribution is the hidden bureau group is flagged for Phase 7's D53 rule (for example manual review).
- Phase 6 measures: share of declines with at least one showable reason, the average number, the share flagged, and
  the stability of the top reason across the five seeds.

### D95 — Education stays an input and is not shown as a decline reason

Education will be set to `show: false` in `configs/reason_codes.yaml` when Phase 6 builds the reason codes (changing
it now would move the Phase 4 report's hidden-group statistics). It is predictive and lawful, so it stays in the model
(D75), but as the reason a person is refused credit it is sensitive and close to social background (Phase 4 review
finding 6). D75 left this to the owner for the case where a model makes it citable; SHAP will, so it is decided now,
under delegation. Phase 6 reports how often education would have been among the four reasons.

### D96 — What the fairness audit covers

On the validation fold, with bootstrap intervals:
- gender and age-band approval ratios, plain and among repayers (the D73 gate stays lowest band over highest band), and
  the under-25 ratio against **each** band, so the owner sees what drives the gap;
- thin-file guardrails (D72) and results per product (D24);
- which features carry age: mean SHAP by age band for the external scores, employment and document dates, and
  `ORGANIZATION_TYPE = "XNA"` (pensioners, D74);
- the chosen model passes or fails the age gate **as a system** at the end of Phase 7 (cutoff and review band are the
  remaining levers of D73's search). Only then, if it still fails, is an owner-signed exception written.

### D97 — Evaluation content and outputs

- Slices: income type, age band, gender, product, thin file, education, region rating, external-score availability.
- Error analysis: the 50 approved applicants who defaulted with the lowest predicted risk and the 50 declined
  applicants who repaid with the highest predicted risk, grouped into categories with a note on which are fixable.
- The economics grid (D71) and the decline rate against D14's 10% (LightGBM C declines 12.7% at the break-even; E4 in
  Phase 7 decides D14).
- Kaggle's test file stays unused (D41, D64); the drift test moves to Phase 9 (monitoring), where it belongs.
- Outputs: `reports/evaluation.md` (generated, `make evaluate`, checked by `make check-reports`), `docs/model_card.md`,
  an MLflow run for the chosen model, decision records for the choice.

## What Phase 6 does not do

Choose the cutoff, size the review band or run experiments E1–E7 (Phase 7); read the test fold (D92); fit any model
family other than the three boosting libraries (D90, as amended by D99).

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Family | Carry CatBoost or XGBoost into Phase 6 | Level with LightGBM after tuning; no full-data evidence; CatBoost not reproducible across machines; doubles the audit. **Overturned by the owner (D99)** |
| Family | Carry the logistic regression as a candidate | 1.8% less profit, interval below zero; D73 admits only candidates level on profit. Kept as a benchmark |
| Choice | Choose the monotone variant for explainability | D73 fixes the rule (profit-level set, then age ratio); the monotone variant has the lowest age ratio of the four. Explainability comes from the reason codes (D94) |
| Choice | Choose now, in Phase 5 | Calibration may change the numbers; the rule is fixed now and applied in Phase 6 |
| Test fold | Score it in Phase 6 as planned | Phase 7 changes the policy; one look at the frozen system is cleaner |
| Education | Let the owner decide later | The owner delegated Phase 6 decisions; a reason code needs the answer before it is built |

## Amendment — owner decisions, 4 December 2026

The owner read this plan and changed two things. Both are owner decisions, not delegated ones.

### D98 — If the age gate still fails after Phase 7, the gate becomes 0.75

- **The target stays 0.8.** Phase 6 and Phase 7 still use every lever D73 lists to reach 0.8: the choice among
  candidates (D91), the cutoff and the review band.
- **Fallback:** if the frozen system at the end of Phase 7 still has an age ratio among repayers below 0.8, the gate
  is 0.75 instead, measured the same way (lowest age band over highest, D73). Between 0.75 and 0.8 no signed exception is
  needed; below 0.75 D73's route still applies (ship only with an owner-signed exception). The gender gate stays 0.8.
- **Where it lives:** `configs/baselines.yaml` keeps `min_repayer_ratio: 0.8`, which the committed Phase 4 and 5 reports
  use; Phase 7 adds the 0.75 fallback where the finished system is judged.
- **Context, recorded for the model card:** the fallback was set after Phase 5's results were known. On validation the
  candidates sit at 0.744–0.765 (LightGBM C 0.763 [0.744, 0.786]), so their intervals straddle 0.75 and passing is not
  assured. The model card states which gate the system was judged against, and why.

### D99 — XGBoost and CatBoost are carried into Phase 6

The owner wants all three boosting libraries compared on the full data, since the sample could not tell them apart.
Phase 6 therefore starts with the work Phase 5 did for LightGBM, under the same protocol (ADR 0007), before any of the
new models is scored on validation:

1. **Variants:** XGBoost and CatBoost at stage C, full and reduced-proxy (D74): four new candidates. No monotone variants:
   LightGBM's had the lowest age ratio of its four and cost up to 1% of profit.
2. **Tuning, as D77:** one Optuna TPE study per library on stage C full, 40 trials, objective mean 5-fold person-grouped
   CV log-loss inside the training fold, learning rate 0.05, rounds by early stopping (patience 100). Search spaces from
   `configs/screening.yaml`; the screening's best settings are enqueued as the first trial. The reduced-proxy variant
   reuses the settings with its own CV round count. Resumable with `--time-budget`.
3. **Evaluation, as D79:** five seeds each, seed 42 reported; scored once on validation with the Phase 4 code, the same
   lifts, intervals and gates.
4. **Reproducibility (D89):** CatBoost is tuned and fitted on the owner's machine; XGBoost stays at 3.2.0.
5. **Reason codes (D94) apply unchanged:** both libraries give exact TreeSHAP values (XGBoost `pred_contribs`, CatBoost
   `ShapValues`), summed by reason group the same way.
6. **Candidate set and rule:** eight candidates (four LightGBM, two XGBoost, two CatBoost). The calibration check (D93)
   runs on each; the D73 rule then runs once over all eight. Benchmarks are unchanged.

**Written before the fits:** we expect both libraries to land within LightGBM C's profit interval, as on the sample. If
one of them is the most profitable, the D73 rule decides from its interval, as for any candidate.

**Cost:** about a day of compute on the owner's machine, most of it CatBoost's study. The audit, slices and error
analysis (D96, D97) cover only the chosen model and the benchmarks, so they do not grow.
