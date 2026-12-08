# P01 Credit Default Risk — Manager's review of the Phase 8 plan and step 1, and the plan to finish Phase 8

*6 December 2026. Review of the work on `feature/phase8-deploy` (uncommitted): ADR 0013 (D132–D146),
`credit_risk.serve`, `tests/test_serve.py`, `reports/serving_parity.md` and `docs/24_phase8_progress.md`. Rechecked on
the owner's Linux VM with the lock file's versions: the bundle, the parity reference, concurrency, and input typing.
Training and validation applicants only; the test fold was not read.*

## Verdict

**Good work. The plan is accepted with amendments (D147–D153), and step 1 is accepted.** The central idea is right:
serving builds the features from raw records with the training code and shows that the result is the tested system,
value for value, decision for decision. The release bundle is hashed and pinned to the frozen policy, the serving
package is light, and the hidden key assumption in `monthly._latest` was found and handled without touching tested code.

Three findings change the plan before the API is built (findings 1–3). None of them changes the model, the policy or
a result of step 1.

## What I rechecked

| Check | Result |
| --- | --- |
| Bundle loads with every hash, the bundle id and the pinned policy checked | Pass: `cat_C-s42/policy-a524b440/bundle-aa8cfa983572` |
| Parity reference rebuilt **independently**: economics from `configs/economics.yaml` and the frozen policy, through Phase 7's own `apply_frozen` | 46,133 of 46,133 decisions identical; largest difference in expected gain 3e-11 |
| Test fold | Not read: `chunks` asserts it and the code reads only `train` and `valid` |
| Lint and tests | Clean; 215 pass |
| **Concurrency**, in-process, 400 validation applicants | 1 at a time: median 56 ms, p99 82 ms, 17.7 per second. **4 at a time: median 248 ms, p99 345 ms, 16.0 per second** |
| **JSON typing** | A bureau status sent as `1.0` becomes the category `"1.0"`; `FLAG_OWN_CAR: true` becomes `"True"` |

## Findings

| # | Finding | Severity | Action |
| --- | --- | --- | --- |
| 1 | **The service does not scale with concurrent requests.** Four requests at once take four times as long and throughput stays flat at about 17 per second. Feature building is pandas under the Python lock, and CatBoost uses every core for each call. D139's container budget (p99 ≤ 250 ms with 4 concurrent clients) cannot be met by one process. D139 also sets no load target, so "p99 < 1 s" has no load to be judged under | **High** for steps 2, 5, 6 | D149: a stated design load, a worker model (processes, CatBoost on one thread each), and latency judged under that load |
| 2 | **A hash-only decision log leaves Phase 9 blind.** Phase 9's plan is PSI on the top features and on the score, plus fairness and calibration by group. With only a hash of the request, production feature distributions cannot be measured, and a disputed decline cannot be explained later without the client's data | **High** for Phase 9 | D147 (the engineer's question 2): log the 158 model inputs and the group contributions, never the raw records |
| 3 | **Wrongly typed inputs are scored, not refused.** `normalise` turns any value of a text column into text, so a number or a boolean becomes an unseen category. The model scores it as an unknown level, and the out-of-contract count is the only trace. A client bug would silently change decisions | **Medium** | D148: wrong type → refused (HTTP 422); right type with an unseen value → accepted and flagged, as D134 says |
| 4 | **The parity reference was not independent.** `phase7_reference` used the scorer's own economics. A mistake in how the scorer builds them would have been invisible on both sides. My independent rebuild passes (above), so step 1 stands | **Medium** | D150: the reference takes economics and policy from the configs through Phase 7's code |
| 5 | **Reasons on a review are not an adverse-action notice.** D136 returns "applicant-facing texts" for reviews. A reviewed applicant has not been refused, and the final reasons depend on what the reviewer decides | **Medium** | D151: risk factors for the underwriter on a review; notice reasons only on a final decline |
| 6 | **The p99 of in-process latency rests on 3 calls** (295 calls) | Low | D149: at least 1,000 calls for any p99, count reported |
| 7 | **The bundle was exported from an uncommitted tree** (`git_dirty: true` in its manifest) | Low | D152: re-export from the commit that is registered; the id must stay `aa8cfa983572` |
| 8 | **`reports/serving_parity.md` cannot be checked by `make check-reports`** because measured latency is in it | Low | Put latency in its own report; add the gate report to `check-reports` (step 1b) |

## The engineer's three questions

1. **SHAP on every call?** Yes, D136 stands. PD and SHAP together take 14 ms; one code path is worth more.
2. **Is a hash enough for the log?** No. See finding 2 and D147.
3. **ECS Fargate on arm64?** Yes, as the default (D143), because parity is shown on arm64. But amd64 parity is required
   too (D153): CI runs on amd64, and so would most alternative hosts.

## Amendments (manager; amend ADR 0013, written before any of them is built)

### D147 — The decision log keeps the model's inputs, not the raw records (amends D138)

- Each scoring record adds the **158 feature values** and the **reason-group contributions**, beside the request
  hash. These are what Phase 9 needs (PSI on the top features and the score, calibration and fairness by group) and
  what a disputed decision needs to be explained again.
- The raw records are still not stored. Retention is the owner's decision (D146); default: the life of the demo.
- Age band and gender stay in their own columns (D137) and are never joined into the feature vector.

### D148 — Strict input types; limits on request size

- **Wrong type → refused (HTTP 422) with the field named:** a number or boolean for a text column, text for a number,
  a non-integer ID. **Right type with an unseen level or out-of-range value → accepted and flagged** (D134).
- **Size limits:** the most rows per table that one applicant has in the training fold, times two (the engineer
  computes and records them); larger requests are refused. A request scores at most 100 applicants.

### D149 — A design load, a worker model, and latency judged under load (amends D139)

- **Design load (default; the owner may change it in D146):** 10 concurrent clients sending requests back to back.
- **Worker model:** several worker processes, each with CatBoost on one thread, as many as the vCPUs. The engineer
  measures 1, 2 and 4 workers in the container.
- **Budgets:** in the container, p99 ≤ 250 ms with 1 client, and ≤ 1 s under the design load. On AWS, the D16 gate
  is p99 < 1 s at the client under the design load.
- **Every p99 rests on at least 1,000 calls**, and the count is reported. Server time and client time are reported
  separately.
- Faster feature code is **not** in scope. It would be allowed only with the full parity gate rerun.

### D150 — The parity reference is independent of the serving code

`phase7_reference` builds the economics from `configs/economics.yaml` and the policy from `configs/phase7.yaml`, as
`credit_risk.policy.confirm` does, and never from the bundle or the scorer. A test checks that the scorer's and the
reference's economics agree.

### D151 — Reasons: notice reasons on declines, risk factors on reviews (amends D136)

- A **decline** returns `notice_reasons`: up to four applicant-facing texts (D16).
- A **review** returns `risk_factors`: the same groups, for the underwriter. They are logged at scoring time.
- When a reviewer declines (`POST /review/{id}`), the response returns the logged groups as `notice_reasons`. They
  are never recomputed. A bureau-led review (D116) that is declined cites only shown groups, as D53 requires.

### D152 — Release discipline

- Register and build from a **clean commit**: re-export the bundle there (`git_dirty: false`), with the same bundle
  id. If the id changes, rerun `make serve-parity` before anything else.
- **The image is pushed only to a private registry** (ECR), never to a public one. The model is derived from Kaggle
  data, which the competition rules govern.

### D153 — AWS: Fargate on arm64, amd64 parity as well, teardown first

- Default confirmed: ECR plus ECS Fargate on arm64 (D143).
- **The amd64 image must also pass the 2,000-applicant parity check** (step 5) before any deployment.
- **The teardown script is written and tested before the first deployment.** A budget alarm is set at the owner's
  cap.

## The plan to finish Phase 8

One branch, `feature/phase8-deploy`; a commit after every step; one pull request at the end; tag `phase-8`.
✓ marks a manager review before the next step starts.

| Step | What | Who, where | Done when |
| --- | --- | --- | --- |
| 1b | Fixes: D150 reference; latency moved out of the gate report, gate report added to `check-reports` (finding 8); D148 size limits computed; amendments into ADR 0013 and the decision log | Engineer, VM | Gates still pass; tests pass |
| 2 | API: `/score`, `/review/{id}`, `/health`, `/version`; strict schema (D148); decision log with features (D147); audit block (D137); notice reasons and risk factors (D151); API key | Engineer, VM | Tests with the test client: D137 (audit changes nothing), D148 (422 on wrong types), the review flow, the API matching `Scorer` on 2,000 validation applicants |
| 3 | Batch CLI; score Kaggle's `application_test` (D140) | Engineer, VM | Decision mix and flags reported; batch equals API on a sample |
| ✓ | **Manager code review of the API and the log** (security, schema, log contents) | Manager | Amendments recorded |
| 4 | MLflow registration (D141) from a clean commit (D152) | Owner, Mac (engineer writes `make register`) | Version 1 with its tags; downloaded bundle byte-identical |
| 5 | Container: `requirements-serve.txt`, Dockerfile, arm64 and amd64; parity on 2,000 applicants and latency under load in both (D149, D153); CI job building the image on a synthetic bundle | Engineer writes; owner builds on the Mac (Docker Desktop) | Both architectures pass parity; budgets met; image under 1 GB |
| ✓ | **Manager go / no-go for AWS** | Manager | Written go / no-go, as before the test fold in Phase 7 |
| 6 | AWS: teardown script first, then deploy; parity and D16 latency from the Mac; teardown on the set date (D143, D153) | Engineer writes scripts and runbook; **owner runs them** | D16 passes under the design load; teardown verified (nothing left billing) |
| 7 | Loan-officer page: score, show, record a review outcome (D144) | Engineer, VM; owner tries it | One full review cycle recorded in the log |
| 8 | Write-up: `docs/deployment.md`, runbook stub for Phase 9, serving section of the model card, Phase 8 report | Engineer | — |
| ✓ | **Manager closing review**; owner merges and tags | Manager, owner | Merged, tagged `phase-8` |

### Risks

| Risk | Mitigation |
| --- | --- |
| amd64 predictions differ from arm64 | D153: parity on amd64 before any deployment; a difference is investigated, never accepted silently |
| The AWS bill keeps running after the demo | Teardown tested first, budget alarm, teardown date in D146 |
| The Mac is the only copy of the artefacts | Back up `data/models/` now (open since Phase 6) |
| The decision log holds personal data | No raw records, owner-set retention, demo data only (D147) |
| Load results depend on the machine | Report vCPUs, workers and client location with every latency figure |

## How we work together

**Three roles.**
- **You (owner):** you make the business and cost decisions, run anything that needs the Mac, Docker or AWS
  credentials, and commit, push and merge.
- **Engineer (a Claude session):** builds on the Linux VM through your connected folder, writes the progress note,
  and stops at each step's "done when". The engineer never commits and never handles credentials.
- **Manager (a Claude session):** reviews at the ✓ points, records amendments before work goes on, and writes the
  go / no-go and the closing review.

**The loop, for each step.**
1. Start an engineer session with:
   *"As the MLE, do Phase 8 step N of ADR 0013 with the amendments of docs/25_manager_review_phase8.md. Stop when
   its 'done when' is met, and update docs/24_phase8_progress.md with the results and the commands for me."*
2. The engineer finishes with a commands block. Run it on the Mac: tests, `check-reports`, then commit.
3. At a ✓, start a manager session with: *"Be the manager. Review Phase 8 up to step N."*
4. Amendments go into ADR 0013 and the decision log before the next step starts.

**Ground rules (unchanged from Phase 7).**
- The test fold stays closed.
- No model, policy or reason-group change.
- Every number comes from a generated report.
- An expected result is written before it is measured.
- No credentials in chat.
- The VM cannot delete files: anything to remove goes to `_to_delete/` for you to delete.

**What you need, and when.**

| When | What |
| --- | --- |
| Now | Back up `data/models/`. Commit step 1 and this review (commands below) |
| Before step 2 is merged | D146: how long to keep the decision log (default: the life of the demo); confirm the design load (default: 10 concurrent clients) |
| Step 4 | Nothing new (MLflow is installed) |
| Step 5 | Docker Desktop on the Mac, with buildx (for amd64) |
| Step 6 | AWS CLI signed in to your account; region; monthly cap; teardown date; whether to reuse your Project A templates |
| Step 7 | Nothing new |

**Commands for now (on the Mac):**

```bash
source .venv-lock/bin/activate
python -m pytest -q && python -m ruff check src scripts tests          # 215 tests
make check-reports ARGS="baselines experiments evaluation decision_policy"   # four times "reproduces" (reason_maps moved)
make bundle                    # must print bundle aa8cfa983572
git add -A
git commit -m "Phase 8: plan (ADR 0013, D132-D146), step 1 scoring core and parity; manager review (D147-D153)"
git push -u origin feature/phase8-deploy
```

Then start the engineer on **step 1b and step 2** with the prompt above.

## Addendum — 6 December, evening: the test errors on the Mac after step 2

**What happened.** On the Mac, 23 tests of `tests/test_api.py` stopped with "The starlette.testclient module requires
the httpx2 package". `requirements-lock.txt` had been rewritten by `make lock` *before* the new `serve` extra
(D154) was installed, so the three pins the engineer had added (`httpx2`, `httpcore2`, `truststore`) were dropped,
and installing from the lock no longer brought them in.

**Finding 9 (Medium): `make lock` silently drops a requirement that is not installed.** `scripts/write_lock.py`
skipped any package it could not find, a rule meant for dependencies of other platforms. It applied to the project's
own requirements too. A second slip: its header line still told readers to install `.[dev,models]`.

**Fixed (manager, 6 Dec):**
- `write_lock.py` now refuses to write when one of the project's own requirements is missing, and names it. A test
  covers it (`tests/test_scripts.py`).
- The header line says `.[dev,models,serve]`.
- The three pins are restored in `requirements-lock.txt`.
- Lint is clean and 240 tests pass on the VM.

**Owner, on the Mac:** install from the lock *before* running `make lock` or the tests (`docs/24_phase8_progress.md`,
"Needed now"), then `write_lock.py --check` must print nothing.
