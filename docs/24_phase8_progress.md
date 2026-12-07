# P01 Credit Default Risk — Phase 8 progress: the plan, and step 1 (the scoring core passes its release gate)

*6 December 2026. Engineer's note at the first stop of Phase 8. Work on `feature/phase8-deploy`, uncommitted. Plan:
ADR 0013 (D132–D146), for the manager's review. Numbers: `reports/serving_parity.md`. Everything below uses training
and validation applicants only; the test fold was not read (D92, D132).*

## The manager's notes, and where each goes

The Phase 7 closing review (`docs/23_phase7_closing_review.md`) left three items for Phase 8 and two remarks.

| Closing review | Phase 8 answer | State |
| --- | --- | --- |
| Item 1: latency under 1 s at p99, reason codes at serving time (D16) | D136 (reasons on every decline and review), D139 (p99 measured in-process, in the container, on AWS) | In-process done: p99 69 ms |
| Item 2: serving-platform prediction check (D110) | D135: parity is the release gate, rerun on every platform through the API | Done in-process on Linux aarch64: PD within 1.1e-16 of the Mac |
| Item 3: log reviewer outcomes (D08, D09, D113) — "the single most useful thing Phase 8 can add" | D138: decision log plus `POST /review/{id}`; D144: the loan-officer page records them | Step 2 |
| Remark: the age result is marginal (0.794); Phase 9 must monitor it | D137: age band and gender accepted in an `audit` block and logged, never used to decide | Step 2; test of the column list done |
| Remark: the band's value is modelled, not measured | D138 | Step 2 |
| Item 7: back up `data/models/` (H1) | Still open; now also holds `phase8/` | **Owner, now** |

## Where Phase 8 stands

| Step (ADR 0013) | State |
| --- | --- |
| Plan: ADR 0013, D132–D146, expected results (D145) | Written; **for the manager's review** |
| 1 Scoring core: `credit_risk.serve` (records, bundle, scorer, parity); `make bundle`, `make serve-parity` | **Done; every gate passes** |
| 2 API, decision log, review endpoint | Next, after the review |
| 3 Batch CLI; score `application_test` | — |
| 4 MLflow registration | — |
| 5 Container (arm64, amd64), CI | — |
| 6 AWS (owner runs it) | Needs D146 decisions |
| 7 Loan-officer page | — |
| 8 Write-up | — |

## Step 1 results

**The served system is the tested system.** Release bundle `aa8cfa983572`, model version
`cat_C-s42/policy-a524b440/bundle-aa8cfa983572`.

| Check (D135) | Result |
| --- | --- |
| Features rebuilt from raw records, 261,384 applicants × 158 | **0 of 41,298,672 values differ** from `features_C` |
| PD on validation against the Mac's recorded predictions | Largest difference **1.1e-16** (46,133 applicants) |
| PD on training against the Phase 6 model on stored features | Identical (215,251) |
| Validation decisions against Phase 7's `apply_frozen` | **46,133 of 46,133 identical**; D53 flags 11,279 of 11,279 |
| Shares | Approve 85.1841%, review 5.1373%: exactly `reports/decision_policy.json` |
| Reasons for every decline and review (D126) | 6,835 of 6,835 identical to Phase 7's; none hidden; all have one |
| One applicant at a time against the batch | 300 of 300 identical |

**Latency, in-process, one applicant at a time** (295 after warm-up, Linux aarch64, 4 cores): median **55 ms**,
p99 **69 ms**, max 73 ms. Building the 158 features from raw records is three quarters of it (40 ms); PD and exact
SHAP together 14 ms. The D16 gate is judged on AWS from a client (step 6); this leaves 930 ms for the network and the
web layer.

**Against the expected results (D145):** 1 (features exact), 2 (PD ≤ 1e-15 on arm64) and 3 (decisions and reasons
exact) held. Latency came in under the expectation (69 ms against about 100 ms at p99). 4–6 belong to later steps.

## What step 1 found

1. **The model file Phase 7 tested is the one served.** The bundle records the source pickle's hash, `db409737d8a1…`;
   Phase 7's SHAP cache is keyed by the same hash (D125). Exporting twice gives the same bundle id.
2. **Inference is platform-independent here too.** Phase 7 saw Linux reproduce the Mac to 1e-16; the native-format
   model on Linux aarch64 does the same for all 46,133 validation applicants, and its SHAP values give the same
   reasons as the Mac's for every one of 6,835 files. The container and AWS checks (steps 5, 6) repeat it through the
   API.
3. **A hidden assumption in the feature code, now checked on every request.** A unit test on generated tables showed
   that two features of the card and POS blocks depend on other applicants' rows when a loan ID is shared between
   applicants, and on row order when a loan has two rows for one month (`monthly._latest`). Neither happens anywhere
   in the Kaggle tables (checked: 0 shared IDs in five tables, 0 duplicate loan-months), which is why the full
   parity holds. A live request could break it, so `records.check_keys` refuses such a request instead of scoring it
   (added to D134). The feature code itself is unchanged: changing it would change the tested features.
4. **The serving code is light.** It imports neither scikit-learn nor any training module (a test enforces it). That
   needed one move: `reason_maps` from `models/baselines.py` to `evaluate/reason_groups.py`, re-exported from the old
   place, behaviour unchanged.

## Code added

| File | What |
| --- | --- |
| `src/credit_risk/serve/records.py` | Raw records → features with the training functions; input schema from the data contract; type normalisation; out-of-contract counts; key checks |
| `src/credit_risk/serve/bundle.py` | Export the bundle from the frozen artefacts; load it with every hash, the bundle id and the pinned policy checked |
| `src/credit_risk/serve/scorer.py` | Features → PD + SHAP → frozen policy → routes and applicant-facing reasons |
| `src/credit_risk/serve/parity.py` | `make serve-parity`, resumable, cache keyed by bundle and code → `reports/serving_parity.md` / `.json` |
| `src/credit_risk/evaluate/reason_groups.py` | `reason_maps`, moved out of `models/baselines.py` |
| `tests/test_serve.py` | 10 tests: records equal the full build on generated tables; key checks; types; out-of-contract counts; no protected columns; light imports; `cat_frame`; policy fingerprint; bundle export, reproducible id, tamper refusal; decisions equal `apply_frozen` with routes and reasons |
| `Makefile` | `bundle`, `serve-parity` |

Lint clean; **215 tests pass** (205 before) with `REQUIRE_MODEL_LIBS=1`.

`reports/serving_parity.md` is not in `make check-reports`: its latency is measured, not computed, so it cannot
reproduce byte for byte. The gate rows can, and step 5 reruns them in the image.

## Needed now

**From the manager:** a review of ADR 0013 and of step 1, before step 2. Questions I would like answered:
1. D136: compute SHAP on every call (one code path, worst-case latency always measured), or only when not approved?
2. D138: is a hash of the request enough for audit, or should the decision log keep the 158 features (not the raw
   records) so a decision can be explained later without the client's data?
3. D143: is ECS Fargate on arm64 the right default, given that the parity is shown on arm64?

**From the owner:**
1. **Back up `data/models/`** (2.1 GB, now with `phase8/`): it exists only on the Mac.
2. The D146 decisions, at the latest before step 6.
3. Commit, on the Mac:

```bash
source .venv-lock/bin/activate
python -m pytest -q && python -m ruff check src scripts tests          # 215 tests
make check-reports ARGS="baselines experiments evaluation decision_policy"   # reason_maps moved: all four must still reproduce
make bundle                    # should print bundle aa8cfa983572 (same artefacts, same id) — tell me if it does not
git add -A
git commit -m "Phase 8 start: plan (ADR 0013, D132-D146), scoring core, release bundle, serving parity (step 1)"
git push -u origin feature/phase8-deploy
```

`_to_delete/phase8_parity_cache/` holds two parity caches from before the cache key included the code; the folder
is not tracked and can be deleted.
