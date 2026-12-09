# ADR 0011 — Phase 6 results: the chosen model, gender calibration, and what closes the phase

**Date:** 2026-12-05 · **Status:** Accepted (Claude as manager, under the owner's Phase 6 delegation, ADR 0009; the owner
may overturn any of them) · **Related:** D23, D73, D91, D92, D97, D98, D104, ADR 0009, ADR 0010,
`docs/13_manager_review_phase6.md`

## Context

`make evaluate` scored the eight candidates once on validation (`reports/evaluation.md`). All eight are level on profit;
the D73 rule chose CatBoost C (age ratio among repayers 0.773 [0.753, 0.794]). The review
(`docs/13_manager_review_phase6.md`) found the choice procedurally sound but resting on an age-ratio difference within
noise, a gender calibration gap that no gate measures, an error analysis below D97's standard, and open reproducibility
and documentation steps.

## Decisions

### D105 — CatBoost C is the model; the choice is frozen

- CatBoost C stays the chosen model, as the rule decided. The rule was fixed before the results so that nothing else
  could decide; overriding it on the review's numbers would be choosing on the results.
- `configs/phase6.yaml` records `frozen_choice: cat_C`. Any later `make evaluate` that would choose differently stops
  with an error instead of quietly changing the model.
- The model card says plainly that LightGBM, XGBoost and CatBoost are interchangeable on profit, and on the age ratio
  within noise (CatBoost − LightGBM C: +0.0095 [−0.0026, +0.0228]).
- **Phase 7 check:** after fixing the cutoff and the review band for CatBoost C, Phase 7 reports LightGBM C and XGBoost C
  at the same decline rate. This checks that the age ratio does not merely follow the decline rate. A significantly
  better alternative is reported to the owner; it does not switch the model by itself.

### D106 — Calibration within groups is reported, not gated

- From Phase 6 on, every evaluation reports mean predicted against observed default, with an approximate 95% interval
  on the observed rate. This covers the chosen model and the benchmarks, by gender, age band, income type, region
  rating, bureau record and product.
- **Not a gate.** Every model understates men's risk by about 1 point and overstates women's by about 0.4. Correcting
  that needs gender as an input, which D23 rules out, so a gate could not be met. It is a known limitation, stated in
  the model card, and Phase 9 monitors it.
- The owner may make it a gate, or set a tolerance, at any time.

### D107 — The error analysis is redone to D97's standard

- The 100 cases keep their dominant reason group. Each also gets context: how many external scores the applicant has,
  their external-score level, bureau record, product, earlier Home Credit loans, loan size, income type and age band.
  Each context is compared with its share among all approved defaulters, or all declined repayers, so
  over-representation shows.
- A written read of the cases goes in the Phase 6 report: which error patterns a feature, a rule or manual review could
  fix, and which no model can.

### D108 — What closes Phase 6

1. `make evaluate` regenerated on the Mac (D104) with D106, D107, the environment recorded in `evaluation.json`, and
   an MLflow run for the chosen model (experiment `p01-credit-risk-phase6`).
2. `evaluation` added to `make check-reports`; `check-reports baselines experiments evaluation` reproduce on the Mac.
3. `make lock` on the Mac (the lock file then names macOS), tests and lint pass.
4. `docs/model_card.md` and the Phase 6 report (`docs/14_phase6_report.md`) written; the progress note's under-25
   finding reworded (training-fold evidence that validation neither confirms nor rules out).
5. Committed on `feature/phase6-evaluation` and merged to `main` by pull request (owner).

### D109 — No more CatBoost tuning

D99 fixed 40 trials. The CatBoost study's best trial was its last, and the feature share per split (`rsm` 0.112) sits
near the edge of its range. More tuning could only strengthen a model that already won. If CatBoost is ever re-tuned,
`rsm` starts at 0.05.

### D110 — Carried forward

| To | Item |
| --- | --- |
| Phase 7 | Name every reason group before any reason reaches an applicant (unnamed features lead about 10% of declines) |
| Phase 7 | The D105 equal-decline-rate check; D98's age gate judged on the finished system |
| Phase 8 | Score the saved CatBoost model on the serving platform and compare with the Mac's predictions (tolerance 1e-9); retrains run in the reference environment only |
| Phase 9 | Monitor calibration by gender and age band (D106) |

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Model | Switch to LightGBM C (most profitable, most reproducible) or XGBoost C (best ROC-AUC) | Not what the pre-registered rule chose; the differences are noise either way. Reproducibility is handled in Phase 8 (D110) |
| Model | Add a tie-breaker that accounts for noise | Would be written after seeing the results |
| Gender calibration | Make it a gate now | Cannot be met without using gender (D23); left to the owner |
| Gender calibration | Ignore it | It is a real, consistent effect, and the people affected deserve to have it disclosed |
| CatBoost | Run 20 more trials | Exceeds D99; cannot change the choice |
