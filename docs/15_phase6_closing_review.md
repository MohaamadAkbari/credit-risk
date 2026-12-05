# P01 Credit Default Risk — Phase 6 closing review

*5 December 2026. Manager's check of the close-out conditions of ADR 0011 (D108) against the work done since the
results review (`docs/13_manager_review_phase6.md`). The owner ran the Mac steps; the outputs were checked in the
project folder.*

## Verdict

**Phase 6 is complete once it is committed and merged.**
- Every item the plan sets for the phase is met.
- Its question has an answer: CatBoost on all 158 stage C features, chosen by the pre-registered rule and frozen.
- Its numbers regenerate from the committed code and the lock file on the reference environment.
- The two limitations it found are disclosed in the model card: the gender calibration gap and the dominance of the
  external scores.

Nothing is left for the engineer; the commit and the pull request are the owner's.

## D108 — the close-out conditions

| # | Condition | Done | Evidence |
| --- | --- | --- | --- |
| 1 | `make evaluate` on the Mac with D106 (calibration by group), D107 (error context), the environment recorded, an MLflow run | Yes | `reports/evaluation.md` names macOS arm64 / Python 3.10.12; run `cat_C (chosen, D105)` in experiment `p01-credit-risk-phase6`; the rule still chose `cat_C` under the D105 guard |
| 2 | `evaluation` in `make check-reports`; baselines, experiments and evaluation reproduce on the Mac | Yes | All three "reproduces" (owner, 5 Dec). The first try caught a tie order in one table that depended on Python's hash seed; fixed and verified with four seeds |
| 3 | `make lock` on the Mac; tests and lint | Yes | Lock file names Darwin, 80 packages (drops two Linux-only packages, adds the two that were missing); 164 tests pass, lint clean |
| 4 | Model card, Phase 6 report, under-25 finding reworded | Yes | `docs/model_card.md`, `docs/14_phase6_report.md`, `docs/12_phase6_progress.md` |
| 5 | Committed on `feature/phase6-evaluation`, merged by pull request | **Owner** | Below |

## Did Phase 6 do what the plan asks?

| Plan item (ADR 0009 as amended) | Done | Where |
| --- | --- | --- |
| XGBoost and CatBoost carried and tuned on the full training fold (D99) | Yes, 40 trials each, on the Mac | `configs/xgboost_params.json`, `configs/catboost_params.json`, ADR 0010 |
| Calibration checked out of fold, corrected only where needed (D93) | Yes: one variant corrected (monotone LightGBM, Platt) | `reports/evaluation.md` §1 |
| D73 rule once over eight candidates (D91) | Yes: CatBoost C, frozen (D105) | §2 |
| Reason codes from exact SHAP, bureau group summed, education hidden (D94, D95) | Yes | §7 |
| Fairness audit with intervals, under-25 against each band, proxies by band (D96) | Yes | §5 |
| Slices, error analysis of 100 cases with a written read, economics grid, decline rate (D97, D107) | Yes | §6, §8, §9; read in the Phase 6 report |
| Test fold untouched (D92) | Yes | No code path reads it |
| Outputs: evaluation report, model card, MLflow run, decision records | Yes | ADR 0009–0011, D90–D110 |

## Commit (owner)

Everything is on `feature/phase6-evaluation`, uncommitted. On the Mac:

```bash
git status                                   # expect: modified configs, docs, reports, src, tests; new Phase 6 files
git add -A
git commit -m "Phase 6: XGBoost and CatBoost, calibration, D73 choice (CatBoost C), reason codes, audit, model card"
git push -u origin feature/phase6-evaluation
```

Then open a pull request to `main` and merge it once CI passes. `data/` and `.venv-lock/` are ignored, so no model or
data file is committed. Worth a look in the pull request: `reports/baselines.md` changes by one line, the D95
hidden-reason share (ADR 0009 foresaw it).

## Into Phase 7

The model and its predictions are fixed. Phase 7 chooses the decision policy around them and then reads the test fold
once (D92):
- the cutoff and the review band (E1–E7), the decline cap (D14);
- the age gate of the whole system (D73, with D98's 0.75 fallback);
- the D53 rule for bureau-led declines;
- names for every reason group;
- the D105 check at an equal decline rate.
