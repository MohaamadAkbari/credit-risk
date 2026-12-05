# P01 Credit Default Risk — Phase 6 progress note (1)

*4 December 2026. Engineer's note on the first Phase 6 session, under ADR 0009 (D90–D99, with the owner's D98 and D99)
and ADR 0010 (D100–D103, the fitting protocol, written before any new model was fitted). Everything below comes from
the training fold. The validation fold has not been scored: predictions on it exist for the six fitted candidates and
stay unread until all eight exist (D103). The test fold was not read (D92).*

## Where Phase 6 stands

| Step (ADR 0009 / 0010) | Status |
| --- | --- |
| D99.1–2 XGBoost: 40-trial study on stage C | **Rerun on the Mac (D104).** The Linux study (best CV log-loss 0.23659 against LightGBM C's 0.23696, 2,214 rounds, depth 3) did not reproduce on the Mac: the same settings give 1,972 rounds and 0.23674, with predictions up to 0.15 apart (`reports/platform_check.md`). Archived in `data/models/phase6/archive_linux_xgboost/` |
| D99.3 XGBoost candidates, five seeds | Rerun on the Mac after the study |
| D104 platform check | **Done**: LightGBM reproduces on the Mac (within 1e-16), so the four LightGBM candidates and their out-of-fold predictions stand; XGBoost does not |
| D99.2 CatBoost: 40-trial study | **Restarts on the owner's Mac (D104).** Two trials ran on Linux first (trial 0, the screening's best, depth 4: 0.23752, 3,775 rounds; trial 1, depth 3: 0.23756, 3,981 rounds; 15–19 minutes each) and are archived, since CatBoost results differ by platform |
| D99.3 CatBoost candidates, five seeds | Waits for the study |
| D93 out-of-fold predictions of the four LightGBM candidates | **Done.** Each CV reproduces Phase 5 exactly (same trees, same CV log-loss to the last digit) |
| D93 calibration check (training fold) | **Done for the four LightGBM candidates** (table below; the Linux XGBoost rows are kept for reference only) |
| D94/D95 reason codes; D96/D97 audit; report | **Code done and rehearsed** end to end on a training-fold sample (`make evaluate ARGS=--rehearse`); runs on validation once the eight candidates exist |
| D95 education hidden | **Done**: `configs/reason_codes.yaml` has an `education` group with `show: false`; the Phase 4 report regenerated (below) |

## Calibration on out-of-fold training predictions (D93)

| Candidate | Mean predicted vs observed | Decile error | Corrected? |
| --- | --- | --- | --- |
| LightGBM C | 8.04% vs 8.07% | 0.25 pts | no |
| LightGBM C, reduced-proxy | 8.04% vs 8.07% | 0.24 pts | no |
| LightGBM C, monotone | 8.05% vs 8.07% | **0.57 pts** | **yes**: over the 0.5-point limit. Platt scaling has the lower cross-fitted log-loss and brings the decile error to 0.29 points |
| LightGBM C, monotone, reduced-proxy | 8.05% vs 8.07% | 0.47 pts | no |
| XGBoost C | 8.04% vs 8.07% | 0.25 pts | no |
| XGBoost C, reduced-proxy | 8.04% vs 8.07% | 0.28 pts | no |

D91 foresaw this: the monotone variant enters the D73 rule with calibrated predictions, and the change is logged.

## Findings for the owner

1. **Out of fold, every model overstates the risk of applicants under 25**, by 1.8–2.7 points (the monotone variant
   the most), and understates it slightly for 65+ (−0.3 to −0.4). *Reworded after the validation run (D108):* this is
   training-fold evidence that validation neither confirms nor rules out. On validation the chosen model overstates
   under-25 risk by only +0.18 points, on 1,869 applicants (±1.6 points). Correcting by age would make age an input of
   the decision; it is not proposed.
2. **The external scores carry most of the age signal** (training-fold rehearsal, reduced-proxy LightGBM): their mean
   SHAP contribution is +0.56 log-odds for under-25s and −0.15 for 65+, against +0.02 to −0.12 for the employment
   group. Dropping the five D74 proxies cannot close the gap; the external scores are a vendor's input.
3. **XGBoost was slightly ahead on cross-validation on Linux** (0.0004 log-loss, +0.3 points of out-of-fold lift). The
   same settings on the Mac land at 0.23674, between the two: XGBoost's lead is of the order of its own sampling noise.
   H11 decides on validation with the Mac study.
4. **Education never reaches the four reasons**: it raises predicted risk for 85% of declines but ranks about 13th of
   104 groups (rehearsal). D95 hides it anyway.
5. **Unnamed reason groups.** Features outside every group in `configs/reason_codes.yaml` are their own group (104
   groups in all), so declines can cite internal names such as `CC_UTIL_LATEST_MEAN`. Phase 7 must name them before
   any reason reaches an applicant (the config already says so).

## What changed, and why

- **D100, resumable training.** The owner's machine ends every shell session after three minutes and kills background
  work, and one CatBoost CV takes 15–20 minutes. XGBoost grows in 100-round chunks from its saved model (no cost against
  one uninterrupted fit: 0.23679 vs 0.23710 on fold 0); CatBoost resumes from its own snapshots, which reproduce
  uninterrupted training bit for bit. Continuing CatBoost from a saved model was rejected: 0.0006 log-loss worse at
  every length tested.
- **Optuna store** in SQLite with a truncated journal: the project folder does not allow deleting files.
- **D95** applied: the Phase 4 report regenerated. Only the hidden share of lost scorecard points moves (stage C 9.3% →
  7.6%, B 12.5% → 10.7%, A −0.3% → −1.9%; a signed sum against the median applicant, and declined applicants with higher
  education gain points on it). `make check-reports baselines` and `experiments` both reproduce afterwards.
- `credit_risk.models.experiments`: labels for XGBoost and CatBoost, and the "level" test of H11–H12; the Phase 5
  report is unchanged.

New code: `credit_risk.models.boost`, `.tune_boost`, `.fit_boost`, `.oof`; `credit_risk.evaluate.calibration`,
`.reasons`, `.audit`, `.phase6`, `.phase6_report`; `configs/phase6.yaml`; Make targets `tune-boost`, `fit-boost`,
`oof`, `evaluate`. Tests: 162 pass (`REQUIRE_MODEL_LIBS=1`), 22 of them new; lint clean.

## To finish Phase 6 — on the Mac (owner decision D104)

The rest runs on the owner's Mac in a dedicated Python 3.10 environment with the locked versions. The two Linux
CatBoost trials are archived and the CatBoost study starts again from trial 0 there.

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
bash scripts/setup_lock_env.sh            # once: makes .venv-lock (needs uv: brew install uv; or Python 3.10)
source .venv-lock/bin/activate
REQUIRE_MODEL_LIBS=1 make test && make verify
python scripts/check_platform.py          # D104: done — LightGBM reproduces, XGBoost does not
caffeinate -i make tune-boost ARGS="--lib xgboost"    # 40 trials, ~1-2 hours; keeps the Mac awake; resumable
caffeinate -i make tune-boost ARGS="--lib catboost"   # 40 trials, ~10 hours
caffeinate -i make fit-boost              # all four new candidates: CV + five seeds
make evaluate                             # calibration, D73 choice, reasons, audit -> reports/evaluation.md
make lock && make check-reports ARGS="baselines experiments"
```

If the platform check fails, D104 says what is refitted before `make evaluate`. Then: `docs/model_card.md`, an MLflow
run for the chosen model, `evaluation` in `make check-reports`, the manager review.

## Checks

| Check | Result |
| --- | --- |
| Unit tests (`REQUIRE_MODEL_LIBS=1`) | 162 pass (22 new: split runs equal whole runs for both libraries, CatBoost cut by deadlines with a lost snapshot, resumed Optuna trials, early stopping, SHAP sums, calibration, reason groups, audit) |
| Lint, feature fingerprints | Clean; all 4 tables match |
| Phase 5 LightGBM CVs rerun | All four bit-identical to Phase 5 |
| `xgb_C` CV in `fit-boost` against tuning trial 38 | Same rounds and log-loss |
| `make check-reports baselines experiments` | Both reproduce |
| Lock file | Two transitive packages missing (`pyasn1`, `zipp`); no reported number depends on them; to refresh with `make lock` at the commit |
| Test fold; validation scores | Not read; not computed |
