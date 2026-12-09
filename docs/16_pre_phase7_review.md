# P01 Credit Default Risk — Final review before Phase 7

*5 December 2026. Manager's review of the merged `main` (commit `b503d2e`, pull request #4) before Phase 7 starts. Re-run
on `main`: lint, the unit tests and the feature fingerprints, with the current lock file installed on Linux (as CI does).
Reviewed: the Phase 6 outputs, the decision log's open items and the plan's Phase 7 scope (formulation report E1–E5;
E6 and E7 from ADR 0003 and D53). Nothing was fitted; the test fold was not read.*

## Verdict

**The project is ready for Phase 7, after four housekeeping items** (section 5).
- `main` is clean and complete, and its checks pass.
- The model is chosen and frozen, and its numbers reproduce on the reference environment.
- Every decision Phase 7 depends on is recorded.

What Phase 7 must settle is now narrow and well defined: the decision policy around a fixed model, then the single
look at the test fold.

## 1. Where the project stands

| Phase | Result |
| --- | --- |
| 0–3 Problem, formulation, data, pipeline | Profit-based problem with placeholder economics (12% margin, 60% LGD, break-even 16.7%); 307,511 applications, person-grouped locked split, 158 features in three stages |
| 4 Baselines | Stage C scorecard +8.3% [+6.8%, +9.8%] over approving everyone |
| 5 Models | LightGBM C +12.9% [+11.0%, +14.8%]; half of the gain from the extra features, half from non-linearity |
| 6 Evaluation | Eight candidates level on profit; **CatBoost C chosen** by the pre-registered rule and frozen: +12.5% [+10.7%, +14.4%] over approving everyone, +3.9% over the scorecard; passes every gate but age (0.773 [0.753, 0.794] against 0.8); declines 12.1% |

What the numbers say, beyond the table:
- **The gain is robust:** about +12.5% across three libraries and eight variants, and ahead of both benchmarks in every
  cell of the economics grid.
- **The weak point is constant:** the age gap among repayers (0.70 for the scorecard, 0.75–0.79 for every model). The
  external credit scores carry most of it, and dropping the age-proxy features does not close it.
- **The open trade-off has moved to the decision layer:** the decline rate (12.1% against a 10% cap), the age gate and
  the review band are all Phase 7 levers.

## 2. Checks on `main`

| Check | Result |
| --- | --- |
| Working tree; local `main` against `origin/main` | Clean; both at `b503d2e` |
| Phase 6 files present (code, tests, configs, reports, ADR 0010–0011, model card, reports 14–15) | All present; no data, model or environment files tracked |
| Lock file installed on Linux (what CI does) | Every pin installs; the two Linux-only packages it no longer pins install unpinned |
| Lint (`ruff`) | Clean |
| Unit tests (`REQUIRE_MODEL_LIBS=1`) | **163 pass**. The Phase 6 closing review said 164; 163 is the right count |
| Feature tables against their fingerprints | All 4 match |
| Frozen choice | `configs/phase6.yaml` `frozen_choice: cat_C` = the report's choice; the D105 guard is in `make evaluate` |
| Reports reproduce on the Mac (owner, 5 Dec) | `baselines`, `experiments`, `evaluation`: all reproduce |
| CI on the merge | **Not visible from this session**: the owner confirms on GitHub |

## 3. What Phase 7 inherits

| Input | Where | Note |
| --- | --- | --- |
| The model: CatBoost C, five seeds; validation predictions; out-of-fold training predictions | `data/models/phase6/cat_C.pkl` (Mac only) | Calibrated as it is (D93); predictions run 0.13 points low, inside the limit |
| Benchmarks for every comparison | LightGBM C, XGBoost C (D105 check); stage C scorecard (D22 fallback); approve everyone | Same pickles; the scorecard comes with `baselines` |
| Economics and their ranges | `configs/economics.yaml` | Review cost 0.3% (D08) and reviewer catch rate 30% (D09) are placeholders with low or very low confidence |
| Gates | `configs/baselines.yaml` | D12 +10%, D13 6.5%, D72 thin file, D15/D73 0.8 among repayers. D98's 0.75 fallback still has to be added where the finished system is judged |
| Reason codes | `configs/reason_codes.yaml`, `credit_risk.evaluate.reasons` | Bureau group and education hidden; most single features still unnamed |
| Experiments | Formulation report, ADR 0003, D53 | E1 review capacity; E2 economics grid; E3 reviewer accuracy; E4 cutoffs and conformal "unsure" zone; E5 money comparison on the test fold; E6 term-scaled margin; E7 wider review band for thin files |

## 4. Open items register

Everything open, from the decision log and the Phase 6 reviews, with who closes it and when.

| # | Item | Source | Closed by | When |
| --- | --- | --- | --- | --- |
| 1 | Decline cap (D14): the model declines 12.1% at break-even; E6's term-scaled margin would raise that to about 16% | D14, open item 1 | Owner, after E4 and E6 | Phase 7 |
| 2 | Age gate on the whole system: 0.8, falling back to 0.75 (D98); below 0.75 an owner-signed exception | D73, D98 | Phase 7 measures; owner signs if needed | End of Phase 7 |
| 3 | Rule for declines that rest on missing bureau history (7.4% of declines) | D53, E7 | Phase 7 | Phase 7 |
| 4 | Applicant-facing names for every reason group (about 10% of declines lead with an unnamed feature) | D110 | Phase 7 | Before the test fold |
| 5 | The equal-decline-rate check against LightGBM C and XGBoost C | D105 | Phase 7 | After the cutoff is fixed |
| 6 | Sign-off on D13 (bad rate ≤ 6.5%) and D16 (latency, reason codes) | Open item 2 | Owner | Phase 7 (D13); Phase 8 (latency) |
| 7 | Gender calibration gap (men −1.1 points, women +0.4): reported, not gated | D106 | Owner may make it a gate | Any time |
| 8 | Real values for margin, LGD, review cost, reviewer catch rate | D06–D09 | Owner, if available | Any time; E2/E3 bound the answer without them |
| 9 | Owner may still overturn D49–D57 | Open item 3 | Owner | — |
| 10 | Serving-platform prediction check; retraining pinned to the Mac environment | D110 | Phase 8 | Phase 8 |
| 11 | Calibration-by-group and drift monitoring | D97, D110 | Phase 9 | Phase 9 |

## 5. Housekeeping before Phase 7 starts

| # | Item | Why | Who |
| --- | --- | --- | --- |
| H1 | **Back up `data/models/`** (2.0 GB: the chosen model, every candidate's predictions, the MLflow store), e.g. to an external drive or cloud storage | It exists only on the Mac; rebuilding it is about 14 hours of compute, and CatBoost cannot be rebuilt identically anywhere else | Owner |
| H2 | **Confirm CI passed** on the merge (Actions tab) | The one check not visible here | Owner |
| H3 | **README:** the phase table still says Phase 6 "planned"; the quick start lacks the Phase 6 commands (`setup_lock_env.sh`, `check_platform.py`, `tune-boost`, `fit-boost`, `oof`, `evaluate`); the folder tree lacks the new configs and modules | Public front page of the portfolio | Engineer, first commit of Phase 7 |
| H4 | **CI comment:** the `test` job still says it is "the environment the committed reports were produced in"; since D104 that is the Mac. CI checks that the code works on Linux, not that the reports reproduce | Accuracy | Engineer, same commit |
| — | Optional: tag the merge (`git tag phase-6 b503d2e && git push --tags`) | A fixed point for the portfolio and for Phase 7 comparisons | Owner |

## 6. Recommendations for the Phase 7 plan (ADR 0012)

To be decided in ADR 0012 before any policy is fitted. Proposed:

1. **Tune the policy on out-of-fold training predictions, confirm it on validation, then read the test fold once.**
   - Tuning means the cutoff, the review band and the conformal "unsure" zone.
   - The validation fold already chose the model; tuning the policy on it too would leave nothing honest before the test.
   - CatBoost's out-of-fold predictions cover 215,251 applicants, about five times the validation fold.
2. **No policy rule may use age or gender**, directly or by targeting a group (D23 extends to the decision layer). The
   age gate is met, or not, through score-based levers only: the cutoff, a review band defined on predicted risk, and
   the D53 rule.
3. **Put the review band's honesty rule in writing.** If E3 shows the band pays only for reviewers who catch far more
   than 30% of defaults, the band is reported as a bet, not a result (formulation report).
4. **Pre-register the gate checks for the finished system:**
   - D12, D13, D72, D15 and D73/D98, measured on validation before the test fold and on the test fold once;
   - the result table and its "what each outcome means" written before the test is read.
5. **Owner decisions to schedule:** the decline cap after E4 and E6; D13 sign-off; an exception only if the system
   ends below 0.75.
6. **Updates at the end of Phase 7:** the model card (decision policy, test-fold result, which age gate applied and
   why); `reports/decision_policy.md`, generated and checked by `make check-reports`.

## 7. Risks for Phase 7

| Risk | Effect | Mitigation |
| --- | --- | --- |
| The decline cap and the age gate pull the cutoff the same way, at a cost in profit | Lowering declines to 10% raises approvals, which helps the age ratio, but it also approves riskier loans | E4 reports the profit curve with the decline rate and the age ratio along it; the owner chooses on one chart |
| The review band rests on two placeholder numbers (D08, D09) | The band's value can be invented by the assumptions | E3's break-even catch rate; the honesty rule above |
| Policy tuned on out-of-fold predictions, not on the final model's | Small shift in the score distribution | Confirm every chosen threshold on validation before the test fold |
| Artifacts on one machine | Loss means 14 hours to rebuild, and CatBoost not identically | H1 |
| The single test look shows a gap from validation | No second chance (D92) | Pre-registered table of outcomes; a gap is reported, not tuned away |
