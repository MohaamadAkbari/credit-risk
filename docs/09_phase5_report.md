# P01 Credit Default Risk — Phase 5 report, step 1: gradient boosting

*3 December 2026. What was done in the first step of Phase 5, what it shows, and what is left. Protocol fixed before any
result: ADR 0007 (D76–D80). Every choice was made on the training fold (5-fold person-grouped cross-validation inside
it); each finished candidate was scored once on the validation fold; the test fold was not read. Generated numbers:
`reports/experiments.md` and `.json`.*

## In one paragraph

LightGBM on all 158 stage C features gains **+12.9% [+11.0%, +14.8%]** over approving everyone, against +8.3% for the
Phase 4 scorecard: **+4.2% [+3.1%, +5.4%] more profit than the scorecard**, with fewer defaults among approved loans
(5.22% against 5.82%). That clears the +10% target of D12 at the central economics, and the model beats the scorecard in
every cell of the margin × LGD grid. It passes D13 and both thin-file guardrails. It **fails the age gate**: applicants
under 25 who would repay are approved at 0.76 [0.74, 0.79] times the rate of the best-served band (0.8 needed; the
scorecard is at 0.70). Dropping the age proxies (D74) costs nothing but barely moves the ratio (0.77). All seven
pre-registered hypotheses held.

## Work done, in order

| # | Step | Output |
| --- | --- | --- |
| 1 | Review of the Phase 4 hand-off: re-ran tests (91), lint, feature fingerprints; refitted the baselines and matched Phase 4's profits to the last digit | — |
| 2 | **Protocol written before any model**: candidates, tuning, evaluation, seven hypotheses with their decision rules | ADR 0007, D76–D80, `configs/phase5.yaml` |
| 3 | **Code**: LightGBM candidates, CV tuning, a resumable runner that saves after the CV and after each seed, MLflow tracking; 15 new tests (106 in all) | `credit_risk.models.gbm`, `.training`, `.tune`, `.experiments`; `tests/test_gbm.py`, `tests/test_experiments.py`; `make tune`, `make experiments` |
| 4 | **Tuning**: 40 Optuna trials on stage C, mean 5-fold CV log-loss | `configs/gbm_params.json`, `reports/tuning_trials.csv` |
| 5 | **Eight candidates** × five seeds; scored once on validation against the baselines and the gates | `reports/experiments.md`, `reports/experiments.json` |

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

Stage A and B reduced-proxy variants, the gates for every policy, calibration, seed spread, the economics grid and
feature importance are in `reports/experiments.md`.

## Pre-registered hypotheses

| ID | Hypothesis | Result [95% CI] | Verdict |
| --- | --- | --- | --- |
| H1 | Gradient boosting beats the scorecard in money | +4.2% [+3.1%, +5.4%] | Supported |
| H2 | `gbm_C` reaches +10% | +12.9% [+11.0%, +14.8%] | Supported |
| H3 | Home Credit's own history adds profit | stage C over B: +2.0% [+1.2%, +3.0%] | Supported |
| H4 | The credit bureau adds profit | stage B over A: +2.5% [+1.6%, +3.6%] | Supported |
| H5 | Dropping the age proxies costs nothing significant | −0.1% [−0.6%, +0.5%] | Supported |
| H6 | Monotone constraints cost nothing significant | −0.4% [−1.0%, +0.1%] | Supported (borderline) |
| H7 | Seed noise is small | sd 0.11 points across five seeds | Supported |

## What the results mean

1. **The +10% target is met by the model alone.** At the central economics, stage C gradient boosting earns 73.7 per
   1,000 of principal against 70.7 for the scorecard and 65.3 for approving everyone. The lower end of its interval
   (+11.0%) is above the target. Across the whole sensitivity grid it earns 1.8 to 4.5 more per 1,000 than the
   scorecard, so the ranking does not depend on the placeholder economics (D71).
2. **The gain is in the data the scorecard could not use.** On the application form alone (stage A) LightGBM is no
   better than the scorecard (−0.4%, within noise). The bureau adds +2.5% and Home Credit's own history +2.0%. In the
   Phase 4 scorecard the history added only +0.3%; with 41 history features and no 20-feature cap it pays its way. The
   history blocks carry 23% of the stage C model's split gain.
3. **The probabilities stay calibrated.** Mean predicted default 8.00% against 8.07% observed; thin-file 9.99% against
   9.98%; decile error 0.32 points (the scorecard: 0.18). No class weights were used (D78). Recalibration is not
   needed to decide at the break-even, but Phase 6 checks it on the curve.
4. **The results are stable and the protocol held.** Out-of-fold ROC-AUC in tuning (0.788) matches validation
   (0.786), so the cross-validation was honest; five seeds move the lift by 0.11 points. Lower CV log-loss went with
   higher out-of-fold profit across the 40 trials (rank correlation −0.53), so tuning on log-loss did not work against
   the business metric.
5. **Monotone constraints are nearly free.** The monotone model gives up 0.4% of profit (interval includes zero) and
   0.02 of age ratio. For a regulator it is the easier model to defend; Phase 6 weighs the two.
6. **The age gate is the one gate still failing**, for every candidate. Gradient boosting narrows the gap (0.70 → 0.76
   among repayers) without trying to. The reduced-proxy variant does not help much here (0.77): in boosting, the
   external scores and organisation type carry what employment length carried in the scorecard. The interval
   (0.74–0.79) is below 0.8, so it is not noise.
7. **The age ratio depends on the reference band.** The best-served band is 65+ (1,096 repayers in validation,
   approved at 99%). Against the next-best band, the under-25 ratio would be 0.80. D73 fixes the gate as lowest over
   highest, so this changes nothing now, but Phase 6 should report the ratio against each band so the owner sees what
   drives it.

## Gates for the leading candidate

| Gate | LightGBM, stage C | Scorecard, stage C |
| --- | --- | --- |
| D12: lift ≥ +10% | yes (+12.9%) | no (+8.3%) |
| D13: default among approved ≤ 6.5% | yes (5.22%) | yes (5.82%) |
| D72: thin-file profit ≥ 51.0 | yes (63.1) | yes (58.1) |
| D72: thin / record approval ≥ 0.92 | yes (0.936) | yes (0.922) |
| D15: gender ratio among repayers ≥ 0.8 | yes (0.95) | yes (0.94) |
| D73: age ratio among repayers ≥ 0.8 | **no (0.76)** | **no (0.70)** |

Under D73 a failing candidate is not shipped as it is: the less-discriminatory-alternative search comes first. The
levers, in the order the project planned them:

- **Phase 7 cutoff.** In Phase 4 a cutoff of 18.7% instead of the break-even raised the scorecard's ratio from 0.70 to
  0.77 and its profit. Gradient boosting starts at 0.76, so the same lever may reach 0.8.
- **Phase 6 search** among candidates not significantly less profitable than the best (D73 rule): the reduced-proxy
  and monotone variants are all within the interval of `gbm_C`.
- **Review band** (Phase 7) for under-25 applicants near the cutoff.

## Notes on how it was run

- Tuning ran in a cloud workspace (2 cores); the stage C candidates were fitted on the owner's machine (4 cores), the
  stage A and B candidates in the workspace. Both used the same library versions and LightGBM's deterministic mode with
  the same thread count; the stage C cross-validation reproduced the tuning study's log-loss to five decimals on both
  machines. `make experiments` refits everything in one place.
- The tuning record (`configs/gbm_params.json`) was regenerated from the saved study once, to add the study seed field
  that the report reads; the settings are unchanged.
- The MLflow store (`data/models/mlflow.db`) is local and not committed (D80). Running `make experiments` creates it.

## Open items

1. **Phase 5, step 2: the MLP** (D76), under the same protocol, as a comparison family.
2. **Phase 6**: choose among the candidates by the D73 rule, recalibration check, SHAP reason codes, the fairness audit
   (age proxies including `ORGANIZATION_TYPE = "XNA"`, the reference-band point above), then score the test fold once.
3. **Phase 7**: the cutoff and review band, now with a model that meets the profit target and narrows the age gap.
4. Unchanged: D14 (decline cap; `gbm_C` declines 12.7%, above the 10% that D14 would weigh), real values for D06–D09,
   the drift test on Kaggle's test file (D64).
