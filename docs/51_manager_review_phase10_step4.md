# P01 Credit Default Risk — manager review of Phase 10 step 4 (as built, before the Mac run)

*15 December 2026. Reviewed: the uncommitted tree after `6581c3b` (D313–D317, `docs/49`), against the step 4 brief
in `docs/50` and ADR 0015's D284. Decisions D318–D323.*

## Verdict

**Step 4's design is accepted (D318).** It meets the brief's three conditions:

- `make retrain` calls `fit_boost.fit_all` and `bundle.export`; it does not reimplement them.
- The gates are Phase 7's `confirm.measure` on validation.
- R4.3 touches only a copy of the registry, with its database **and** artefacts copied and the URIs repointed.

D317 is the strongest piece of work here. On the stored champion, the wrapping already reproduces Phase 7 exactly (`a524b440`, all gates, 37 numbers), so R4.1 depends only on the refit.

There is one defect to fix before R4.1 is judged, one to fix before the step 4 commit, and one process failure.

## Findings

| # | Finding | Severity | Decision |
| --- | --- | --- | --- |
| 1 | **`model.cbm` cannot be byte-identical, and the report would mark a perfect refit "open".** CatBoost writes `snapshot_file` and `train_dir` into the saved model. Checked on the VM: two fits with different snapshot folders give identical predictions but different `.cbm` bytes, and the path is inside the file. D314 gives every retrain its own snapshot folder, which is right for resuming, so the retrained `model.cbm` will differ from the served one in metadata only. `retrain_report.r41` requires byte identity for "pass" | Must fix before R4.1 is judged | D319 |
| 2 | **Stale caches.** `retrain.run` reuses `policy.json` and `gates.json` whenever they exist, whatever the config or fit now is: change `cap12.yaml` and rerun, and you get the old policy. `config.json` is rewritten but never compared. The fit itself is safe (`fit_all`'s key). The coming Mac run starts from empty folders, so it is not affected | Must fix before the step 4 commit | D320 |
| 3 | **Code that had never run was handed over as tested.** `docs/49` said the MLflow part was "covered by a test"; that test had only ever been skipped, and it failed on the first real run (a missing `reports` folder). The fix was right and quick, but the claim was wrong | Process | D321 |
| 4 | R4.1's fallback (within 1e-12, every decision and reason equal) has no code: the report says "open" and stops | Only needed if the refit is not bit-identical | D322 |
| 5 | `cap12`'s `rate_cutoff` is new code, but only for a policy that is wrong on purpose; the gate that judges it is Phase 7's. The 10.58% first attempt is recorded, not hidden. Shuffled's no-flags case is handled in `retrain`, not by changing Phase 7 code | Accepted | D318 |
| 6 | The rollback is not rehearsed to the image. Accepted: `make image-bundle` is `register.download` of `production`, the same call R4.3 makes on the copy | Accepted | D318 |
| 7 | Nothing is to be registered in the **real** registry in step 4. The retrained champion is the served model; a second version of it adds noise and no evidence | Scope | D323 |

## Decisions

| ID | Decision |
| --- | --- |
| D318 | **Step 4 accepted as built (D313–D317),** conditional on R4.1–R4.3 on the Mac and findings 1–3 fixed before the step 4 commit |
| D319 | **R4.1's model check compares content, not bytes.** The exported model and the served one are compared through CatBoost's JSON export, every key except `model_info` (trees, leaf values, borders, features, scale and bias), and must be equal. The byte comparison stays in `result.json` as information. R4.1's pre-registered row is unchanged: it is about the validation PDs |
| D320 | **Every cached stage is keyed.** `policy.json`, `gates.json` and the SHAP caches record the SHA-256 of the record file and of the config. If either differs, the stage is recomputed (SHAP caches discarded), never reused. Test: change `decline_rate`, rerun, and the policy changes |
| D321 | **Hand-over rule.** No test that the hand-over relies on may be skipped in the engineer's run. The VM now has `mlflow-skinny` 3.18.0 (the locked version), so every hand-over includes `pytest -rs` and lists what was skipped and why. `docs/49`'s "MLflow tests are skipped there" is corrected |
| D322 | **If R4.1 is not bit-identical:** with every validation PD within 1e-12, the engineer adds a check that every decision, route and reason is equal (the candidate's stored validation SHAP values against Phase 7's), and R4.1 passes as a platform difference, as the ADR allows. If any PD differs by more than 1e-12, R4.1 fails and is recorded; no rerun on another machine, no change of tolerance |
| D323 | **Step 4 registers nothing in the real registry.** The first `challenger` registration, if any, belongs to step 5 |

## Instructions

**Owner (now; the engineer's fixes do not block you):**

1. On the Mac:
   ```bash
   cd ~/Documents/Claude/Projects/ML_projects/credit-risk
   source .venv-lock/bin/activate
   make lint
   make test                  # expect 395 passed, 1 skipped
   ```
2. Make the D310 commit (four files only), then put step 4's decision rows back:
   ```bash
   git add src/credit_risk/serve/api.py tests/test_feed_loss_service.py docs/runbook.md docs/decision_log.md
   git commit -m "Phase 10 step 4: a failed refusal log never changes the answer; M7 trusts the feed (D310, D313)"
   git push
   cp build/decision_log.step4.md docs/decision_log.md
   ```
3. Run the retraining. It takes about an hour; if it stops, run it again and it resumes:
   ```bash
   make retrain-all
   make retrain-registry-test
   make retraining-report
   ```
   **Expect R4.1 to read "open"** until the D319 fix: the model file's bytes differ by design (finding 1). What
   matters now is the line "Validation PDs bit-identical".
4. Send me `reports/retraining.md` and the last lines of `make retrain-registry-test`. Do not commit step 4.

**Engineer (in parallel with the owner's run):**

1. D319 and D320, with tests. Run the full suite on the VM with `-rs` (D321) and correct `docs/49`.
2. When the owner's results arrive: the owner reruns `make retrain-all` (the fit and SHAP values are reused, so it
   takes minutes) and `make retraining-report`; then apply D322 if needed.
3. Record R4.1–R4.3 in the decision log, then give the owner the step 4 commit (code, configs, `reports/retraining.*`,
   `docs/49`, `docs/51`, the ADR note) and `make check-reports ARGS="retraining"`.

**Step 4 is done when** R4.1–R4.3 are recorded, findings 1–3 are fixed, `make lint` and `make test` are green on
the Mac, and `retraining` reproduces in `check-reports`.

## Addendum — the Mac results, 15 December 2026

**R4.1–R4.3 pass (D324, D325).** Read from `reports/retraining.md` and `data/models/phase10/retrain/` (Darwin arm64).

| Row | Result |
| --- | --- |
| R4.1 | **Pass.** Validation and out-of-fold PDs bit-identical (max difference 0), 4,146 rounds, policy `a524b440`, every gate passed, 37 of 37 numbers equal to Phase 7's validation reading. The report's "open" is the report's defect (finding 1), not the model's: in CatBoost's JSON export the retrained and served models have identical `oblivious_trees`, `features_info`, `ctr_data` and `scale_and_bias`; only `model_info` differs (`train_finish_time`, `model_guid`, `output_options`, and the snapshot folder in `params`, with the same snapshot file name `792121db…`). A refit's bytes can never match: the GUID and the finish time differ even with one snapshot folder. D319 stands, with this as its evidence |
| R4.2 | **Pass.** `shuffled` refused by lift (+0.34%) and default; `cap12` refused by the cap alone (11.91% declined). Neither has a bundle. The VM gave the same figures to the reported precision |
| R4.3 | **Pass.** 4 URIs repointed in the copy; the candidate (bundle `f2844aefa823`) registered there as v2 `challenger`, promoted and checked, rolled back to v1 and downloaded byte-identical to the served bundle; the real registry `f72d4dab…` with `production` = v1 before and after (the same hash the engineer read earlier on the VM) |

**The commit (D326).** `47cbf6d` holds the D310 fixes and all of step 4's code together, under an unfinished message,
before this review's fixes, and is pushed. D310 asked for its own commit. It is not rewritten: force-pushing a
shared branch costs more than a clean history gains. Recorded here and in the decision log; the pull request's
description names D310's fixes.

**Step 4 closes when:**
1. The engineer has done D319 (content comparison; R4.1's status from the PDs and the model's content, so the
   report reads "pass"), D320 (keyed caches) and D321 (every skip listed). No new fit is needed.
2. The owner reruns on the Mac (fit reused; the policy, gates and SHAP values are recomputed once under D320's
   keys, about 15 minutes):
   ```bash
   make lint && make test
   make retrain-all
   make retrain-registry-test
   make retraining-report
   make check-reports ARGS="retraining"
   git add docs/ reports/retraining.* src/ tests/
   git commit -m "Phase 10 step 4: R4.1-R4.3 pass; model compared by content, cached stages keyed (D319-D321, D324-D326)"
   git push
   ```
3. Until then, do not commit `reports/retraining.*`: it says "open" for R4.1.

Then step 5 (the challenger, D285–D290).
