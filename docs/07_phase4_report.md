# P01 Credit Default Risk — Phase 4 report: baselines

*2 December 2026. What was done in Phase 4, what was decided and by whom, what the baselines show, and what is open.
Phase 4 started from the merged Phase 3 pipeline (`b05c96b`) and was built on the branch `feature/phase4-baselines`.
Every number comes from the training fold (choices) or the validation fold (results); the test fold was not read.*

## In one paragraph

Before any model, the Phase 3 work was reviewed twice and fixed, every feature was documented, and a fixed rule chose
the scorecard's features. Then three baselines were built and judged in money on the validation fold. Approving
everyone, today's practice, makes **65.3 per 1,000 of principal**. A one-rule policy on the external scores makes
**+6.1%** more. A 20-feature WoE scorecard makes **+8.3% [95% CI +6.8%, +9.8%]** more, with 5.8% default among approved
loans. This scorecard is the bar for Phase 5. The final system must reach +10% (D12), so gradient boosting has to add
about 1.7 points. One risk surfaced: applicants under 25 are approved at about two thirds of the best-served age
band's rate, below the 0.8 fairness line of D15.

## Work done, in order

| # | Step | Output |
| --- | --- | --- |
| 1 | **Manager review of Phase 3**: re-ran tests, data checks, split and fingerprints; checked every feature module; 10 findings, no leak | `docs/05_manager_review_phase3.md` |
| 2 | **Feature dictionary**: meaning, computation, rows, unit, missing rule, reason group and IV of all 158 features, generated from one definitions file | `make feature-dictionary`, `reports/feature_dictionary.md`, `configs/feature_definitions.yaml` |
| 3 | **Feature-selection rule** for the scorecard, written before any model and run on the training fold | `make select`, `reports/feature_selection.md`, ADR 0004 |
| 4 | **Senior review** of steps 1–3, with evidence from quick validation-fold fits; 11 findings | `docs/06_senior_review_phase4_prep.md` |
| 5 | **Fixes and rebuild**: no-bureau-record flag; running loans include open credit lines (59,356 applicants change); currency rule on one bureau amount (114 change); split and feature checks in every step that reads labels; one binning function for all IVs | Features: A 83, B 117, C 158; new manifest |
| 6 | **Profit calculator**, shared by every later phase: amount-weighted, unit-weighted and term-scaled profit; paired bootstrap intervals | `credit_risk.evaluate.profit` |
| 7 | **Three baselines** fitted on the training fold: approve everyone, a one-rule external-score policy, and a WoE scorecard for each stage A, B, C | `credit_risk.models`, `data/models/baselines.pkl` (not committed) |
| 8 | **Evaluation** on the validation fold: profit with intervals, ranking, calibration, thin-file slice, fairness ratios, decline reasons, points tables | `make baselines`, `reports/baselines.md`, `reports/scorecard_points_{A,B,C}.csv`, ADR 0005 |

Tests went from 62 to 83; lint is clean; the selection and the baselines give identical output when run twice.

## Decisions

| ID | Decision | Decided by | Status |
| --- | --- | --- | --- |
| D03 | A third baseline: approve when the external score is at or above a threshold | Owner | Provisional (as all of D01–D05) |
| D53 | "No or limited credit-bureau history" is never a decline reason, but may be a model input | Owner | Accepted |
| D62 | Scorecard features chosen by a fixed rule on the training fold: neutral no-record bin; drop near-constant, weak (IV < 0.02), unstable and redundant (\|r\| ≥ 0.7, rank or WoE) features; at most 20 per stage | Engineer; signed off by the owner | Accepted |
| D63 | Anything that looks at outcomes uses the training fold; validation only compares models; the Phase 2 analysis on the whole file is recorded as a limit | Engineer | Provisional |
| D64 | Work stays on the training file; features for Kaggle's test file and single applications deferred | Owner | Accepted |
| D65 | Generated feature dictionary, with a test requiring one definition per engineered feature | Engineer | Provisional |
| D66 | External-score values give the "External credit scores" reason; only their missing values stay hidden | Owner | Accepted |
| D67 | "No bureau record" carried once, by `BUR_NO_RECORD`, with neutral bins elsewhere | Engineer; signed off by the owner | Accepted |
| D68 | The rule's score per stage and a threshold chosen on training-fold profit | Owner (include it); engineer (details) | Accepted / Provisional |
| D69 | Scorecard construction: 5% bins, monotone where steady, sign and VIF pruning, 600 points at 50:1, 20 points to double, four reasons from points lost | Engineer | Provisional |
| D70 | Evaluation protocol: train-fit, validation-scored once, break-even cutoff, paired bootstrap intervals | Engineer | Provisional |

Records: `docs/decision_log.md` (sections L, M, N), ADR 0004 and ADR 0005.

## Results (validation fold, 46,133 applicants)

| Policy | ROC-AUC | Declined | Default among approved | Profit per 1,000 of principal | Lift vs approve everyone [95% CI] |
| --- | --- | --- | --- | --- | --- |
| Approve everyone | — | 0% | 8.07% | 65.3 | — |
| Rule: score 1–2 mean ≥ 0.192 (stage A) | — | 6.7% | 7.08% | 67.5 | +3.4% [+2.4%, +4.5%] |
| Rule: three-score mean ≥ 0.333 (stages B, C) | — | 13.1% | 6.03% | 69.3 | +6.1% [+4.5%, +7.8%] |
| Scorecard, stage A (application form) | 0.717 | 9.8% | 6.42% | 69.2 | +6.0% [+4.7%, +7.3%] |
| Scorecard, stage B (+ credit bureau) | 0.744 | 12.4% | 5.86% | 70.5 | +8.0% [+6.5%, +9.5%] |
| Scorecard, stage C (+ Home Credit history) | 0.752 | 12.4% | 5.82% | 70.7 | **+8.3% [+6.8%, +9.8%]** |

## What the results mean

1. **The bar for Phase 5 is +8.3%.** The target for the final system is +10% over approving everyone (D12). Counting
   every loan as one, the stage C scorecard already passes it (+10.6%); counting money, the primary measure, it does not.
   Gradient boosting has to add about 1.7 points, the same size as the gap the preliminary check found between a basic
   model and gradient boosting (+1.8%).
2. **Bureau data pays its way; Home Credit's own history barely does, in a scorecard.** Stage B adds +1.9%
   [+0.9%, +2.9%] over stage A. Stage C adds +0.3% [−0.4%, +1.0%] over stage B, within noise. A linear model with 20
   features may not use the history tables well, so Phase 5 tests whether gradient boosting does.
3. **One number does most of the work.** The three-score rule gets about three quarters of the scorecard's gain. The
   scorecard adds +2.1% [+1.0%, +3.1%] over it, while declining fewer thin-file applicants (81.7% approved against 77.9%).
4. **Risk stays under the limit.** The scorecards approve loans that default at 5.8–6.4%, under the 6.5% of D13.
5. **The scorecard is calibrated, thin-file applicants included.** Stage C predicts 8.00% default against 8.07%
   observed, and 9.93% against 9.98% for thin-file applicants. The stage A scorecard, which has no bureau information and
   no no-record flag, under-predicts them (9.27%), as D67 expected.
6. **Age is a fairness risk.** Every scorecard and the three-score rule approve applicants under 25 at 0.62–0.70 of the
   best-served band's rate (0.65–0.72 among people who repay), below the 0.8 line of D15. Gender passes (0.93 and 0.94).
   This is measured, not judged: Phase 6 tests how much of it comes from the age proxies (D40). The owner may want to
   look at D15 before then, because it could change which features Phase 5 may use.
7. **Decline reasons work as decided.** Every stage C decline has four reasons that may be shown, led by the external
   scores (99.9% of declines) and employment (91.5%). The hidden bureau group is never the largest loss and carries 7.3%
   of the points declined applicants lose, so for this scorecard no decline rests mainly on missing history (D53).

## What changed in the repository

| Kind | Files |
| --- | --- |
| New code | `credit_risk.evaluate.profit`; `credit_risk.models.scorecard`, `.rules`, `.baselines`; `credit_risk.features.dictionary`, `.select`; `credit_risk.data.split.load_split` |
| Changed code | `features.bureau` (no-record flag, currency rule), `features.previous` (running loans), `features.build`, `features.shapes` (shared bins, input checks) |
| New settings | `configs/feature_definitions.yaml`, `configs/feature_selection.yaml`, `configs/baselines.yaml`; generated `selected_features.json`, `feature_selection.csv`, `feature_dictionary.csv` |
| Changed settings | `configs/reason_codes.yaml` (D53, D66, earlier-loans group), `configs/economics.yaml` (D53), `configs/feature_manifest.json` (rebuild) |
| Reports | `reports/baselines.md`, `reports/feature_dictionary.md`, `reports/feature_selection.md`, scorecard points tables; regenerated feature shapes, data dictionary, dashboard data |
| Documents | `docs/05_manager_review_phase3.md`, `docs/06_senior_review_phase4_prep.md`, this report, ADR 0004, ADR 0005, ADR 0006, decision log D62–D75 |
| Make targets | `feature-dictionary`, `select`, `baselines` |

## After the review (3 December)

The owner asked Claude to decide the review's open questions and fix the engineering findings, and to wait before
Phase 5. Decisions D71–D75 and ADR 0006 record them; the owner may overturn any of them.

| Review finding | Resolution |
| --- | --- |
| 2. Age gap (High) | D73 amends D15: the gate is approval among people who repay (≥ 0.8), the plain ratio is reported; a failing model triggers a less-discriminatory-alternative search, then an owner-signed exception. D74: Phase 5 also trains a reduced-proxy variant |
| 3. Target vs economics (Medium) | D71: +10% stays, at the central economics; a margin × LGD grid is reported beside every lift. The lift depends on the economics only through the break-even |
| 4. Thin-file goal (Medium) | D72: thin-file profit ≥ approve-everyone's (51.0), thin / record approval ratio ≥ 0.92 |
| 5. Tuning bias (Medium) | D70 amended: tune by 5-fold person-grouped CV inside the training fold (`cv_folds`); validation scores finished candidates once |
| 6. Reasons cite typical values (Medium) | D75: points lost against the median applicant; education stays an input and is now cited for 0% of declines (was 35%) |
| 8. No end-to-end test, label lookups | Policies keyed by ID (`approve_all`, `rule_A`, `rule_BC`, `scorecard_A/B/C`); the runner split into `fit_baselines`, `decide`, `evaluate`; `tests/test_baselines.py` runs it end to end on synthetic data |
| Phase 3 finding 9: no lock file | `requirements-lock.txt` |

Engineering changes: `configs/baselines.yaml` gains `targets` (the gate thresholds), `sensitivity` (the grid) and
`reason_reference`; `reports/baselines.md` gains the **Gates** and **Economics sensitivity** tables and a thin-file
approval-ratio column. A scorecard now drops a feature whose WoE has a single value ("one bin") instead of failing.
Profits, lifts and intervals are unchanged to the last digit; only the reason statistics moved. 89 tests pass; lint is
clean.

## Open items

1. **Phase 5 waits for the owner.** The review is resolved (`docs/08_manager_review_phase4.md`, "Resolution").
2. Still open from earlier reviews: a drift test on Kaggle's test file (deferred by D64).
3. Provisional decisions (D63, D65, D68 details, D69, D70) and the delegated D71–D75 stand until the owner overturns them.

## Next: Phase 5

Gradient boosting (LightGBM, tuned by cross-validation inside the training fold, Phase 4 review finding 5), a variant with monotone constraints from the feature
shapes (D57), and a small neural network for comparison, each for stages A, B and C. Experiments tracked in MLflow.
The bar is the stage C scorecard: +8.3% over approving everyone. Every candidate is checked against the gates of ADR 0006
(+10% lift, D13, the thin-file guardrails, the age gate among repayers), in a full and a reduced-proxy variant (D74).
