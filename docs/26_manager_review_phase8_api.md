# P01 Credit Default Risk — Manager's code review of Phase 8 up to step 3: the API, the decision log, batch scoring

*7 December 2026. Review of `feature/phase8-deploy` at `18dca2b` (steps 1b, 2 and 3; clean tree):
`credit_risk.serve.{api,schema,decision_log,batch,api_check,latency,limits,parity}`, `configs/serving*.{yaml,json}`,
`tests/test_api.py`, `tests/test_batch.py`, the reports and D154–D156. Probed on the owner's Linux VM with the locked
versions, in-process (FastAPI test client) against the real bundle. Training, validation and Kaggle's unlabelled
`application_test` only; the test fold was not read.*

## Verdict

**Steps 1b, 2 and 3 are accepted, with one serious fix and six smaller ones, all made in step 3b before step 4.** The engineer did what the first review asked: an independent parity reference, a gate report that
reproduces on any machine, strict types, a log that keeps the model's inputs, notice reasons kept apart from risk
factors, and batch scoring on one code path. Every check in the reports passes, and D145 (6) held.

The probes found one way to get a wrong answer or a crash from a well-formed request (finding 1). The rest is
hardening that a service on the internet needs (findings 2–6) and one guard the policy relies on (finding 7).

## What I rechecked

| Check | Result |
| --- | --- |
| Lint, tests at `18dca2b` | Clean; 243 pass |
| The log is written before the answer is returned | Yes: a failed write gives HTTP 500 and no decision, so no decision leaves the service unlogged (no test yet: F6) |
| Raw records in the log; audit fields in the features | Neither (tests and code) |
| Key comparison; one review per decision; review only of a reviewed decision | Constant-time; enforced by the database; 409 otherwise |
| Declines or reviews with no shown reason | 0 of 46,133 on validation and 0 of 48,744 on `application_test` |
| Bureau credit IDs in the data | Unique per row; the largest is 6,843,457 (int32 holds up to 2,147,483,647) |

## Findings

| # | Finding | Severity | Action |
| --- | --- | --- | --- |
| 1 | **IDs beyond 32 bits wrap silently.** `normalise` casts every ID to int32, as training did, without a range check. An applicant ID of 2³² + 100,002 becomes 100,002: the request passes the checks and then crashes with HTTP 500 (the answer is looked up under the ID sent). Two bureau credits of one applicant, 5 and 2³² + 5, would both become 5, and each would receive the other's monthly rows: **wrong features, scored without an error.** A bureau credit listed twice is also accepted, though every credit appears once in the data | **High** (a silent wrong decision is possible) | D157 |
| 2 | **The API's documentation is public.** `/docs`, `/redoc` and `/openapi.json` answer without a key and describe every endpoint and field | Medium | D158 |
| 3 | **The size limit is checked after the body is read.** A request sent without a `Content-Length` header (chunked) is read whole into memory before the 10 MB limit applies. A malformed `Content-Length` gives HTTP 500 | Medium | D158 |
| 4 | **`--no-auth` works on any address.** Nothing stops an open service from listening beyond the machine itself | Medium | D158 |
| 5 | **Two weaker input holes.** A repeated JSON key is accepted (the last value wins). A number too large for float32 (for example `1e300` income) becomes infinity and is scored; it is only counted as out of contract | Low | D157 |
| 6 | **No test shows that the service fails closed** when the log cannot be written. The code does; a test should keep it so | Low | F6 |
| 7 | **Nothing guards a reasonless decline.** D16 and D126 require at least one shown reason for every decline. The reasons gate was measured on validation and test, where it held, but the service would return a decline with no reason in silence if one ever occurred | Medium | D159 |
| 8 | **Small fixes.** The batch report names `application_test`'s columns `application_train.…`. The decision log has no index for Phase 9's queries by applicant and time | Low | F7, F8 |

D154 (the `serve` extra), D155 (the API contract) and D156 (batch scoring trusts typed files) are **accepted** as
recorded.

## Amendments (manager; amend ADR 0013, written before any of them is built)

### D157 — Inputs must fit the types the model was trained on

- **IDs** (`SK_ID_CURR`, `SK_ID_BUREAU`, `SK_ID_PREV`) must be integers from 1 to 2,147,483,647; others are refused
  (HTTP 422), in the API and in batch scoring alike.
- **Numbers** must fit float32 (|x| ≤ 3.4 × 10³⁸); others are refused, so infinity never reaches the model.
- **A bureau credit may appear once** in an applicant's bureau rows (it does everywhere in the data); a repeat is
  refused with the other key-structure errors (`records.check_keys`).
- **A repeated JSON key** anywhere in the body is refused.

### D158 — Hardening before the service leaves the machine

- `/docs`, `/redoc` and `/openapi.json` are **off**. The schema is published in the repository instead
  (`docs/deployment.md`, step 8).
- The body is **read as a stream and cut off** at `max_body_bytes`, with or without `Content-Length`; a malformed
  `Content-Length` gives 400.
- `--no-auth` is refused unless the service listens on `127.0.0.1`.

### D159 — No silent reasonless decision

- A decline or a review with no shown reason is returned and logged with `no_shown_reason: true`, and the service
  writes a warning to its log. Batch reports and `make serve-check` count them; Phase 9 alerts on any.
- **The decision itself is not changed** (D132). A fallback, such as sending such a file to review, would be a new
  policy and needs an owner decision record. On 94,877 applicants so far it has never happened.

## Fix list (engineer, step 3b; before step 4)

| # | Fix | Done when |
| --- | --- | --- |
| F1 | D157 in `schema.check_request` and `records` (IDs, float32, repeated bureau credit; duplicate JSON keys in the API) | Tests: each case refused with the field named; batch refuses out-of-range IDs |
| F2 | D158: docs off; streamed body with cut-off; 400 on a malformed length; `--no-auth` only on 127.0.0.1 | Tests for each |
| F3 | D159: `no_shown_reason` in the response, the log and the batch output; counted in the batch report and the API check | Test with a synthetic decline whose risk comes only from hidden groups |
| F6 | A test: when the log write fails, `/score` returns 500 and logs nothing | Test passes |
| F7 | Batch report names columns by the input file | — |
| F8 | Indexes on `decisions(applicant_id)` and `decisions(created_utc)` | — |
| — | Rerun `make serve-parity`, `make serve-check` and `make score-batch`: nothing may change but the new fields | Reports regenerated; `check-reports` still reproduces |

## Step 4 (MLflow registration): what I expect

Step 4 **must run on the Mac**. The VM cannot write SQLite files in your folder (`docs/24`, steps 1b and 2), and
`data/models/mlflow.db` is one.

1. **From a clean commit** (D152): `make bundle` there gives bundle `aa8cfa983572` with `git_dirty: false`.
2. `make register` logs the bundle's six files as one MLflow run's artefacts, then registers model
   `credit-risk-system` version 1 with these tags: bundle id, policy fingerprint, feature-manifest hash, git commit,
   and the D131 test result (lift, interval, age ratio and the gate that applied). It sets the alias `production`.
   - Artefacts go under `data/models/` (not `./mlruns`), so the backup covers them.
3. **It refuses to register a bundle id that is already registered.** Running it twice must not make version 2.
4. `make register ARGS=--check` downloads version `production` and compares every file with the bundle manifest,
   byte for byte. That is step 4's "done when".
5. A short `reports/registry.md` records the version, alias, tags and the check.

## The plan from here

| Step | Who, where | Done when |
| --- | --- | --- |
| 3b Fixes F1–F3, F6–F8 | Engineer, VM | Tests; reports regenerated; `check-reports` reproduces |
| 4 MLflow registration | Engineer writes `make register`; **owner runs it on the Mac** | `--check` passes; `reports/registry.md` |
| 5 Container (arm64, amd64), CI | Engineer writes; owner builds on the Mac (Docker Desktop) | Both architectures pass the 2,000-applicant check; latency under the design load (D149) |
| ✓ Go / no-go for AWS | Manager | Written |
| 6–8 | As in `docs/25` | — |

## Instructions

Start the engineer with:

> As the MLE, do Phase 8 step 3b (the fix list of docs/26_manager_review_phase8_api.md) and write `make register`
> for step 4. Stop when step 3b's "done when" is met and `make register` is ready for me to run on the Mac. Update
> docs/24_phase8_progress.md with the results and the commands for me.

**Still yours** (D146): how long to keep the decision log, and the design load (10 concurrent clients). Defaults stay
in force until you say otherwise. Install Docker Desktop before step 5.
