# P01 Credit Default Risk — Manager Review of Phase 5, step 1 (gradient boosting)

*3 December 2026. Reviewed on the branch `feature/phase5-models` (not yet committed): ADR 0007, D76–D80,
`docs/09_phase5_report.md`, `reports/experiments.md`, `reports/tuning_trials.csv`, `configs/phase5.yaml`,
`configs/gbm_params.json` and the code in `credit_risk.models.gbm`, `.training`, `.tune` and `.experiments`.
Re-run: tests, lint, feature fingerprints, the full evaluation on the owner's machine, and one candidate refitted from
scratch on a second machine. New probes scored the **validation fold** with the saved models, as D63 allows; nothing
was fitted on it. The test fold was not read.*

## The four questions first

| Question | Answer |
| --- | --- |
| **Different models?** | **Partly.** One model family, LightGBM, in eight variants: three data stages (A, B, C), full and reduced-proxy (D74), and monotone-constrained at stage C. They were compared with the Phase 4 baselines (approve everyone, the external-score rule, three WoE scorecards). The plan's small neural network (MLP) is step 2 and not done; CatBoost and XGBoost were not tried, and neither was a linear model on all the features (finding 1). |
| **Hyperparameter tuning?** | **Yes.** 40 Optuna (TPE) trials over eight settings (leaves, minimum leaf size, feature and row sampling, L1 and L2 penalties, minimum split gain, categorical smoothing). The objective was mean 5-fold person-grouped CV log-loss inside the training fold, with the number of trees set by early stopping. The validation fold was never used for tuning. The study ran on stage C; the other seven candidates reused its settings and chose their own number of trees by the same CV. The best settings are small, heavily regularised trees (9 leaves, at least 864 rows per leaf, 26% of the features per tree, L2 penalty 60, 1,776 trees). |
| **Different features?** | **Yes, as an ablation, not as new engineering.** The candidates use 83 (form only), 117 (+ credit bureau) or 158 (+ Home Credit history) features, and the reduced-proxy variants drop five age proxies. Gradient boosting uses all features of its stage, against the scorecard's 20. No features were added in Phase 5, and none were selected for the boosted models: 20 of the 158 get no use at all (finding 7). |
| **PCA?** | **No, deliberately.** PCA turns the features into blends, which would break four things the project depends on: reason codes (D16, D53, D66 cite named features, and some groups must stay hidden), monotone constraints (D57), missingness as information (D39; PCA needs every gap filled first), and the proxy audit (D40, D74), which must trace which input carries age. Tree models also gain little from rotating the inputs. The model already sees a random 26% of the features per tree, which does the useful part of reducing dimensions. The choice was not written down as a rejected alternative (finding 10). |

## Verdict

**The work is sound and the headline holds.** LightGBM stage C gains **+12.9% [+11.0%, +14.8%]** over approving
everyone and **+4.2% [+3.1%, +5.4%]** over the stage C scorecard. It meets the +10% target, the default-rate limit, both
thin-file guardrails and the gender gate; it fails only the age gate (0.76 [0.74, 0.79] among repayers). The protocol
was fixed before any result. Tuning never touched the validation fold. Every number reproduces: on the owner's machine
the report regenerates byte for byte, and `gbm_C` refitted from scratch on the second machine gives bit-identical
predictions.

**Phase 5 is not finished, though.** It has one model family, so "gradient boosting beats the scorecard" mixes two
effects: more features and a non-linear model. Four engineering gaps also stand between this branch and a commit.
No defect changes a reported number.

## Findings

| # | Severity | Finding | Action | Owner |
| --- | --- | --- | --- | --- |
| 1 | Medium | One model family; the +4.2% over the scorecard mixes "158 features instead of 20" with "trees instead of a line" | Before Phase 6 add a regularised logistic regression on all stage C features (the D47 preprocessor exists) and the MLP of D76; CatBoost stays optional | Engineer |
| 2 | Medium | "No bureau record" reaches the model through missing bureau values: `BUR_NO_RECORD` has zero gain | Phase 6 reason codes must add up attributions over the whole hidden bureau group (D53), not look at the flag | Engineer (Phase 6) |
| 3 | Medium | Reproducibility gaps: lock file without LightGBM, Optuna and MLflow; README still says Phase 5 waits; no MLflow store on the owner's machine (D80); nothing committed | Pin the versions, update the README, run `make experiments` once with tracking, commit | Engineer |
| 4 | Medium | H5 and H6 are marked "supported" when the interval merely includes zero; the intervals allow costs of up to 0.6% (proxies) and 1.0% (monotone) | Word them "no significant cost; the interval allows up to …". The D73 choice rule uses the same test, so no decision changes | Engineer |
| 5 | Low | The best settings sit near the lower edge of two ranges (9 leaves vs 8; feature fraction 0.26 vs 0.2), but the surface is flat | Widen those two ranges if anything is re-tuned; do not spend compute on it now | Engineer |
| 6 | Low | Monotone and reduced variants reuse settings tuned without constraints; the monotone cost (−0.4%) may be overstated | Give the monotone model its own study only if Phase 6 leans towards it (ADR 0007 allows it) | Engineer |
| 7 | Low | 20 features carry no gain; 8 versions of the external scores carry 35% of it and split the credit between them | Keep for now; group them for reasons (D66 already does); prune at Phase 8 for serving | Engineer |
| 8 | Low | The tuning loop (resume, per-trial reseeding, best record) and MLflow logging have no tests; `gbm_params.json` was regenerated once afterwards to add a field | Add a small test of `run_study` on synthetic data; the regeneration is documented and changed no setting | Engineer |
| 9 | Low | Results per product (D24) are not reported | Add cash vs revolving to the Phase 6 slices (validation: `gbm_C` approves 94.0% of revolving and 86.6% of cash loans) | Engineer (Phase 6) |
| 10 | Low | PCA and other dimension reduction are not among the alternatives recorded in ADR 0007 | Add a line to the ADR's alternatives table | Engineer |

## Details

### 1. One model family, two effects mixed (Medium)

The scorecard is capped at 20 features (D62), and the boosted model uses 158. The +4.2% therefore has two possible
sources: the extra features, and the trees' ability to bend and combine them. The stage A comparison hints that the
features matter most: on the application form alone, where both models see much the same information, LightGBM is no
better than the scorecard (−0.4% [−1.4%, +0.6%]). But that is not a measurement. A penalised logistic regression on
all 158 stage C features, tuned by the same CV, would split the gain into "more data" and "non-linear model". It is
cheap (minutes, not an hour) and matters for Phase 6: if most of the gain is data, a transparent linear model is a
serious candidate under D73. The MLP of D76 is the other planned comparison. CatBoost would add a second tree
learner, but nothing suggests LightGBM left a gap (finding 5), so it stays optional.

### 2. "No bureau record" is spread over missing values (Medium)

In the scorecard, D67 carries "no bureau record" once, through `BUR_NO_RECORD`. LightGBM ignores that flag (zero
gain) and learns the same fact from the missing values of the bureau features, which it handles natively. That is
fine for prediction: thin-file calibration is 9.99% predicted against 9.98% observed. But in Phase 6, SHAP will spread
"no history" across many bureau features. D53 says this group is never a decline reason and that Phase 7 needs a rule
for declines resting mainly on it. Both must therefore be computed on the sum over the group, or a thin-file decline
could look as if it rested on several small bureau reasons.

### 3. Reproducibility gaps before the commit (Medium)

- `requirements-lock.txt` pins the Phase 4 environment only. LightGBM 4.7.0, Optuna 5.1.0 and MLflow 3.18.0 (and
  their dependencies) produced Phase 5; without them a re-run could drift.
- `README.md` still reads "Phase 5 waits for the owner".
- D80 promises an MLflow run per candidate. Those runs exist only in the cloud workspace, because the owner's machine
  ran with `--no-mlflow` for speed; `data/models/` there holds no `mlflow.db`.
- The branch holds 16 uncommitted paths.

### 4. "No significant cost" is not "no cost" (Medium)

H5 (age proxies) and H6 (monotone) were judged "supported" when the 95% interval of the difference included zero.
That shows no detectable cost, not that the cost is zero. The intervals still allow giving up 0.6% and 1.0% of profit,
about 0.4 and 0.7 per 1,000 of principal. The pre-registered rule is applied as written, and D73 uses the same test to
choose between candidates, so no decision changes. The reports should give the bound, so the owner reads "costs at
most about 1%" rather than "costs nothing".

### 5–6. Tuning (Low)

| Rank | Trial | CV log-loss | Leaves | Min rows per leaf | Feature fraction | L2 | Trees | Out-of-fold lift |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 22 | 0.23696 | 9 | 864 | 0.26 | 60 | 1,776 | +12.77% |
| 2 | 37 | 0.23700 | 12 | 576 | 0.20 | 78 | 1,276 | +12.86% |
| 3 | 21 | 0.23708 | 13 | 254 | 0.23 | 20 | 1,115 | +12.76% |
| 4 | 38 | 0.23709 | 15 | 934 | 0.29 | 66 | 879 | +12.89% |

The eight best trials lie within 0.0001 of each other in log-loss and between +12.8% and +13.0% in out-of-fold
profit; all 40 span only 0.0025. Tuning bought about 0.15 points of profit over the first random trial. The optimum
leans towards the lower edges of the leaves and feature-fraction ranges, so a wider range might find slightly smaller
trees, but the flat surface says the gain would be tiny. The lesson for the portfolio write-up: **data moved profit by
5.0 points (stage A → C); tuning by about 0.15.**

Reusing the stage C settings for every candidate was pre-registered and keeps the ablations about data. Its one cost
is the monotone comparison: constrained trees may prefer different settings, so −0.4% is an upper estimate of the
price of monotonicity.

### 7. Unused and redundant features (Low)

Twenty features never split: nine `FLAG_DOCUMENT_*` flags, `BUR_NO_RECORD` (finding 2), `FLAG_EMAIL`,
`FLAG_CONT_MOBILE`, `CC_CARD_COUNT` and others. Eight versions of the external scores (mean, minimum, the three raw
scores, the 1–2 combinations) hold 35% of the gain between them. Neither hurts the model. For reasons they are already
one group (D66). For serving (Phase 8) a smaller feature list means less to compute and monitor.

## What step 1 got right

- **Everything was fixed before it was measured**: candidates, tuning budget, seeds, and seven hypotheses with what
  each outcome would mean. The validation fold was used once per candidate.
- **The cross-validation was honest**: out-of-fold ROC-AUC in tuning 0.788, validation 0.786; out-of-fold profit
  +12.8%, validation +12.9%.
- **It reproduces exactly**, across two machines and two Python versions (3.10, 3.13): bit-identical `gbm_C`
  predictions, a byte-identical report, JSON equal to 13 significant digits.
- **Calibration holds where the decision is made.** Around the 16.7% cutoff, `gbm_C` predicts 14.7% against 14.7%
  observed just below it and 18.2% against 19.2% just above. No class weights were used (D78).
- **Seed noise is small** (0.11 points), and the reported model is the pre-chosen seed, not the best one.
- **The ablation is clean**: the bureau adds +2.5% and Home Credit's history +2.0%, each with an interval above zero.
- **The age gap is reported honestly.** It is not hidden behind the profit gain, and the report adds that the 65+
  reference band drives the ratio.

## Checks

| Check | Result |
| --- | --- |
| Unit tests | 106 pass (15 new in Phase 5) |
| Lint | Clean |
| Feature fingerprints (`make verify`) | All 4 tables match the manifest |
| Full evaluation regenerated on the owner's machine | `experiments.md` byte-identical; `experiments.json` equal to a relative 1e-13 (summation order) |
| `gbm_C` refitted from scratch on the second machine | Same 1,776 trees, same CV log-loss, bit-identical validation predictions |
| Gender and age not among inputs (D23) | Confirmed: no `CODE_GENDER` or `DAYS_BIRTH` in any feature table |
| Test fold untouched | The runner loads only the training fold (with its CV folds) and the validation fold |
| Calibration near the cutoff | Within about 1 point in each band from 10% to 25% |
| Age ratio interval (`gbm_C`) | 0.76 [0.74, 0.79], 1,000 bootstrap resamples: below 0.8, not noise |

## Before Phase 6

| Must | Should | Can wait |
| --- | --- | --- |
| Pin the Phase 5 libraries, update the README, record the MLflow runs on the owner's machine, commit (3) | Logistic regression on all stage C features, and the MLP (1) | Wider tuning ranges if anything is re-tuned (5) |
| | Word H5 and H6 with their bounds (4) | Monotone model's own study, if Phase 6 leans to it (6) |
| | Test of the tuning loop (8); PCA in the ADR alternatives (10) | Feature pruning for serving (7) |
| Carry into Phase 6: group-level attributions for the hidden bureau group (2); per-product slices (9) | | |

## Resolution (3 December 2026)

The owner asked to fix the issues and improve the workflows. The additions were pre-registered in an amendment to
ADR 0007 (D81–D83) before any of the new models was fitted; workflow changes are D84.

| # | Status | What was done |
| --- | --- | --- |
| 1 | Done | **D81**: logistic regression and a small MLP on all 158 stage C features, full and reduced-proxy, through the D47 preprocessor, settings from small fixed grids by the same CV. Result: the logistic regression gains +2.3% [+1.3%, +3.3%] over the scorecard (H8), LightGBM +1.9% [+1.0%, +3.0%] over the logistic regression (H9); the MLP is 1.9% [1.0%, 2.8%] below LightGBM (H10). The +4.2% is about half data, half non-linearity |
| 2 | Carried to Phase 6 | Recorded in the Phase 5 report's open items: reason codes and the D53 rule add attributions over the whole hidden bureau group |
| 3 | Done | `requirements-lock.txt` regenerated by a new `make lock` (75 packages: the project's requirements, the `models` extra, pytest, ruff; every Phase 4 pin unchanged); README updated; the report regenerated on the owner's machine with MLflow (12 runs in `data/models/mlflow.db`); committed on `feature/phase5-models` |
| 4 | Done | **D82**: the "no cost" and "no gain" verdicts now give the bound ("the cost may be up to 1.0%") and say when a difference is significant in the favourable direction ("significantly lower") |
| 5 | Noted | Open item for any later study; no compute spent now |
| 6 | Noted | Open item, conditional on Phase 6 |
| 7 | Noted | Phase 8 |
| 8 | Done | `tests/test_tune.py`: a study split across sessions draws the same trials as one run, an interrupted trial is marked failed, the best record and trial table are complete; MLflow logging and the sklearn families have tests too |
| 9 | Done | **D83**: results per product in `reports/experiments.md` (cash and revolving loans) |
| 10 | Done | PCA added to ADR 0007's alternatives, with the reasons |

**Workflow improvements (D84):**
- **CI no longer skips the Phase 5 tests.** It installs the `models` extra and sets `REQUIRE_MODEL_LIBS=1`, so a missing
  library fails the build; before, every LightGBM test was skipped in CI without notice.
- **`make check-reports`** regenerates a report in a temporary folder and compares it with the committed one (markdown
  byte for byte, numbers to a relative 1e-9). It turns the review's manual reproduction into one command; it passes for
  `experiments`.
- **`make lock`** writes the lock file from the installed environment, and `--check` tells whether it is out of date.
- **The runner handles every family**, resumes per step, and a reduced variant waits for its full variant's setting.
- **`make help`** now lists targets with a hyphen in their name (`feature-dictionary`, `check-reports` were hidden).

**Checks after the fixes:** 118 tests pass with `REQUIRE_MODEL_LIBS=1` (12 new); lint is clean; `make verify` matches;
`make check-reports` reproduces; the eight LightGBM results are unchanged to the last digit.
