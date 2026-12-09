# ADR 0013 — Phase 8 plan: serve the frozen system exactly as it was tested

**Date:** 2026-12-06 · **Status:** Proposed (Claude as engineer, on the owner's instruction of 6 December to "review the
manager's notes and start Phase 8", after the Phase 7 closing review `docs/23_phase7_closing_review.md`). Written
before the serving code was judged on any full population; the scoping runs made while writing it are listed in
"What was run before this record" so nothing is passed off as a prediction. **Reviewed by the manager on 6 December
and accepted with amendments D147–D153** (end of this record; `docs/25_manager_review_phase8.md`). Five items
are owner decisions (D146) and stay open until the owner makes them. ·
**Related:** D16, D23, D53, D92, D104, D105, D110, D112, D113, D116, D117, D126, D128, D131, ADR 0012,
`docs/22_phase7_report.md`, `docs/23_phase7_closing_review.md`

## Context

Phase 7 ended with a frozen decision system and a single clean look at the test fold: +14.8% [+13.2%, +16.5%] in
profit over approving everyone, 9.91% declined, every gate passed, the age gate at the 0.75 fallback (D131). The system
is: CatBoost C, the seed 42 model (D105); the frozen policy in `configs/phase7.yaml` (cutoff PD 18.017%, review band at
an expected gain of 10,936 per file, risk-scaled catch rate, bureau-led declines to review; fingerprint `a524b440`);
the reason groups of `configs/reason_codes.yaml` (D117).

The project plan's Phase 8 is "package and deploy": a FastAPI `/score` endpoint returning PD, decision, reason codes
and model version, a batch scoring CLI, an MLflow registry, Docker, and one AWS deployment. The closing review carries
three items into it:

| # | Item (closing review) | Source |
| --- | --- | --- |
| 1 | Scoring under 1 s at p99, with reason codes at serving time | D16 |
| 2 | Serving-platform prediction check (Linux already reproduced the Mac to 1e-16) | D110 |
| 3 | Log reviewer outcomes, so the catch rate and false-decline rate can be estimated — "the single most useful thing Phase 8 can add" | D08, D09, D113 |

The risk that matters in this phase is not model quality, which is settled; it is **serving something other than what
was tested**: features computed differently online than offline (training/serving skew), a different model file, a
policy setting typed twice, or reasons that differ from the ones the reasons gate (D126) measured. Every decision
below is aimed at making that impossible or at least detectable.

## Decisions

### D132 — Serve the frozen system unchanged; the test fold stays closed

- The served model, policy, economics and reason groups are those of D128–D131, byte for byte. Nothing is refitted,
  recalibrated or retuned, and no threshold is re-expressed (the cutoff stays a PD and the band a money threshold, as
  D111 froze them).
- The service refuses to start if the policy's fingerprint does not match `a524b440…`, or if any file of the release
  bundle (D133) does not match its recorded hash.
- Serving checks use **training and validation applicants only**. The test fold was read once (D92, D131) and is not
  read again, not even for an engineering check.
- Retraining stays pinned to the Mac (D104, D110); serving needs no training library behaviour, only inference, which
  scoping already showed to be platform-independent (below).

### D133 — A release bundle, with no pickles, is the unit that is registered, built and served

| File | Content |
| --- | --- |
| `model.cbm` | The seed 42 CatBoost model in CatBoost's native format (1.7 MB). The other four seeds and the training predictions stay in `data/models/` |
| `policy.json` | The `frozen_policy` block of `configs/phase7.yaml`, fingerprint checked on export |
| `reason_codes.yaml` | The reason groups and applicant-facing texts (D117) |
| `features.json` | The 158 feature names in model order, the categorical ones, the manifest blocks the reason groups refer to, and the feature manifest's hash |
| `schema.json` | The input schema: per source table, the columns read, their type, and the levels or range of the recorded data release (D134) |
| `manifest.json` | SHA-256 of every file above, the git commit, the source model file's hash, and the **bundle id** (first 12 hex digits of the hash of the manifest body) |

- **Model version** in every response and log line: `cat_C-s42/policy-a524b440/bundle-<id>`.
- **Why native format:** a pickle ties the artefact to this package's class layout and can execute code when loaded;
  `model.cbm` is read by CatBoost alone. Scoping showed it predicts identically (D145).

### D134 — Requests carry raw records; the service computes the features with the training code

- A request carries what the lender would hold at the moment of decision: the application form; the credit-bureau
  report (each credit with its monthly status); and the applicant's history with the lender (earlier applications,
  instalments, POS/cash and card months).
- The service builds the 158 features with **the same per-table functions** `make features` uses
  (`credit_risk.features.*`), applied to that applicant's rows only. Every feature is a per-applicant aggregate (no
  statistic of other applicants), so this is valid; the parity check proves it (D135).
- The request schema comes from the data contract (`configs/data_contract.json`): types and category levels. A value
  outside what training saw is **accepted and flagged** in the decision log (Phase 9 counts flags); only the loan
  amount must be positive, because the review band is valued in money. Nothing is imputed by the service: missing
  values reach the model as they did in training.
- **A request that breaks the key structure the feature functions take for granted is refused:** a loan or bureau
  credit attached to two applicants, or two monthly rows for one loan and month. Both hold everywhere in the data
  (checked); broken, a feature would depend on another applicant's rows or on row order.

| Alternative | Why not |
| --- | --- |
| The client sends the 158 features | Training/serving skew becomes invisible; every client must re-implement 158 features |
| The service looks up history by applicant ID in a feature store | There is no live data source to keep a store current; the store becomes a second feature implementation to keep in step |

### D135 — Parity is the release gate

| Check | Population | Pass |
| --- | --- | --- |
| Features | Every training and validation applicant (261,384), rebuilt from raw records in chunks | Every value identical to `data/processed/features_C.parquet` (equal, including missing) |
| PD | The same applicants, scored from the bundle | Validation: within 1e-12 of the Mac's recorded predictions (D104); training: within 1e-12 of the seed 42 model scored on the stored features |
| Decision | Validation | Identical, applicant by applicant, to `apply_frozen` with Phase 7's flags; the approve / review / decline shares equal `reports/decision_policy.json` (85.18% / 5.14% / rest) |
| Reasons | Every validation file that can end in a decline (auto-declines and reviews, D126) | Identical reason lists to Phase 7's computation; none cites a hidden group |

- Every later platform (the container on linux/arm64 and linux/amd64, and the AWS deployment) reruns the PD and
  decision checks on a fixed sample of 2,000 validation applicants through the API, not just in-process. This is the
  serving-platform check of D110.
- A failed check blocks the release. It is never fixed by changing a setting; the cause is found and recorded.

### D136 — What a scoring call returns and computes

- **Returns:** request id, PD, decision (`approve` | `review` | `decline`), the route (`below_cutoff`, `above_cutoff`,
  `band`, or `missing_bureau_history` for D116's forced reviews), up to four reasons as applicant-facing texts for every
  decline and every review (D16, D126), the model version (D133) and the server-side processing time.
- **Never returns** a hidden group (bureau history, household, contact details, documents, identity document date,
  education) as a reason; the bureau-led route is named only as a route, for the underwriter, as Phase 7 intended.
- **SHAP values are computed on every call**, also for approvals. The D53 flag needs them for every base decline anyway;
  computing them always keeps one code path and makes the measured latency the worst case.

### D137 — Age and gender may be sent for monitoring only, and never reach the decision

- A request may carry gender and an age band in a separate `audit` block. They are written to the decision log so
  that Phase 9 can monitor the age and gender ratios in production (the age ratio sits between its gates, closing
  review), and are never passed to the features or the policy (D23, D112).
- A test changes the audit block and checks that PD, decision and reasons do not change.
- **Alternative:** not accepting them. Then production fairness could not be monitored at all.

### D138 — A decision log, and a way to record what the reviewer decided

- **Every scoring call** appends a record: request id, time, model version, a SHA-256 of the canonical request, PD,
  decision, route, reasons, loan amount, the audit block (age band, gender), out-of-contract flags and latency.
- **Every reviewed file** can get its outcome through `POST /review/{request_id}`: approved or declined, a pseudonymous
  reviewer id, time. Joined later with repayment outcomes, these give the catch rate *e* and the false-decline rate *f*
  (D08, D09, D113), the two numbers the band's value rests on.
- **Data minimisation:** the raw request is not stored, only its hash; the decision is reproducible from the request
  and the model version.
- Storage: SQLite behind a small interface (one file in a mounted volume locally). The AWS store is part of D143.

### D139 — Latency (D16): p99 under 1 s, measured where the applicant would feel it

| Where | Measured as | Budget |
| --- | --- | --- |
| In-process | One applicant at a time, features + PD + SHAP + policy + reasons | p99 ≤ 150 ms |
| Container, over HTTP | Local client, sequential and 4 concurrent clients | p99 ≤ 250 ms |
| AWS | Client outside AWS (the owner's Mac), plus the server-side time from the response | p99 < 1 s (the D16 gate) |

### D140 — A batch scoring CLI on the same code path

- `make score-batch` reads tables in the Kaggle schema (Parquet or CSV) and writes one row of decision per applicant,
  using the same `Scorer` as the API; the features are built in chunks with the same functions.
- **Kaggle's `application_test` (48,744 applicants, no outcomes)** is scored as a stand-in for production traffic: the
  decision mix and the out-of-contract flags. With no outcomes there is nothing to evaluate, so D92 is not touched; it
  becomes Phase 9's shifted-population reference (D64, D97).

### D141 — MLflow registry: one registered version per bundle

- `make register` logs the bundle to the existing MLflow store (`data/models/mlflow.db`) as model
  `credit-risk-system`, version 1, with tags: bundle id, policy fingerprint, feature-manifest hash, git commit, and the
  test result (D131). The alias `production` points to it.
- The container is built from a registered version; **the service does not call the registry at run time** (an
  immutable image, no extra dependency or latency).

### D142 — The container

- `python:3.10-slim`, the serving dependencies only, pinned to the lock's versions (`requirements-serve.txt`: numpy,
  pandas, pyarrow, PyYAML, CatBoost, FastAPI, Uvicorn, pydantic); runs as a non-root user; the bundle copied in; a
  health check; built for linux/arm64 and linux/amd64.
- The model and the data are not in the repository (Kaggle rules), so **CI** builds the image and runs a smoke test on
  a synthetic bundle; the **D135 sample check** runs inside the real image where the bundle and data are (the owner's
  Mac or Linux VM). The serving package must not import scikit-learn or the training modules (to keep the image
  small): the reason-group reader moves out of `models/baselines.py` (done in step 1; a test enforces it).

### D143 — One AWS deployment, private and temporary

- The owner's account. **Default:** the image in ECR, run on ECS Fargate on Graviton (arm64, the architecture scoping
  already checked), behind a load balancer; an API key on every call; the owner's Project A templates reused where
  they fit.
- No real applicant data. Only Kaggle applicants, which the competition rules govern: the endpoint stays private and
  is torn down after the demonstration. A cost cap and a teardown date are set before it starts.
- The engineer writes the scripts and the runbook; **the owner runs them** (credentials stay with the owner).

### D144 — A loan-officer page

- A Streamlit page that calls the API: PD, decision, route and reasons; and for a reviewed file, a form that records
  the reviewer's outcome (D138). It is the project plan's deliverable and the way reviewer outcomes would be captured
  in practice.
- Last in the order of work; the owner may drop it (D146).

### D145 — Expected results, written before the full runs

1. Feature parity: no differing value among 261,384 applicants × 158 features.
2. PD parity: the largest difference from the Mac's validation predictions is at most 1e-15 on linux/arm64 and at most
   1e-12 on linux/amd64; no decision changes.
3. Decision and reason parity: exact; the shares reproduce `reports/decision_policy.json`'s validation block.
4. Latency: in-process p99 about 0.1 s; in the container about 0.15 s; on AWS below 0.5 s from a client in Canada.
5. The serving image is under 1 GB.
6. On `application_test` the decline share is within 2 points of validation's (the population is similar but not
   the same: D60 found one region rating outside training's levels), and under 1% of applicants carry an
   out-of-contract flag.

### D146 — Owner decisions, scheduled

| Decision | When | Default if the owner does not decide |
| --- | --- | --- |
| AWS service, region, monthly cost cap, teardown date | Before step 6 | No deployment until set; recommended: ECS Fargate arm64, `ca-central-1`, cap and date by the owner |
| Who may call the endpoint | Before step 6 | API key held by the owner only |
| Decision-log retention and contents | Before step 2 is merged | As D138: no raw requests; kept for the life of the demo |
| The loan-officer page in or out | After step 5 | In |
| Back up `data/models/` (closing review item 7, H1; still open) | Now | — (it exists only on the Mac) |

## The steps

| # | Step | Done when |
| --- | --- | --- |
| 1 | Scoring core: `credit_risk.serve` (records → features → PD → frozen policy → reasons), the bundle (`make bundle`), `make serve-parity` → `reports/serving_parity.md` | D135 passes in-process on all 261,384 applicants; in-process latency measured |
| — | **Manager review of this plan and step 1** | Amendments recorded |
| 2 | API: `/score`, `/review/{id}`, `/health`, `/version`; schema from the data contract; the decision log | Tests with the test client; D137 test |
| 3 | Batch CLI; score `application_test` | Summary in `reports/serving_parity.md` |
| 4 | MLflow registration | Version 1 with its tags; the bundle downloads from the registry byte for byte |
| 5 | Container, two architectures, CI job | D135 sample check and the latency of D139 inside the image |
| 6 | AWS (owner runs it) | D135 sample and D16 latency from the owner's Mac; torn down on the set date |
| 7 | Loan-officer page | Scores an applicant and records a review outcome |
| 8 | Write-up: `docs/deployment.md`, a serving section in the model card, the Phase 8 report | Manager's closing review |

## What Phase 8 does not do

Refit, recalibrate or re-choose the model (D105); change a policy setting or a reason group (D128, D117); read the
test fold (D92); make real lending decisions; monitor (Phase 9 reads the logs this phase writes).

## What was run before this record

To check that the plan is feasible, on the owner's Linux VM (aarch64, 4 cores, Python 3.10.12, the lock file's
versions), on validation applicants only:

| Run | Result |
| --- | --- |
| 300 validation applicants: features rebuilt from their raw rows | 0 differing values of 158 |
| The same 300, PD from the rebuilt features | Identical to the Mac's recorded predictions (difference 0) |
| `model.cbm` exported, reloaded, all 46,133 validation applicants | Largest difference from the Mac's predictions 1.1e-16; SHAP identical to the pickled model's |
| 60 applicants scored one at a time, in-process | Median 62 ms, p99 105 ms (features 39 ms, PD 7 ms, SHAP 16 ms at the median) |

These are why D133–D135 and D139 look the way they do. D145 is about the full populations and the other platforms,
which had not been run.

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| What to serve | The five-seed average | Phase 7 tested seed 42 (D105); serving anything else would serve an untested system |
| Model file | The pickle in `data/models/phase6/` | Code-version coupling and unsafe loading (D133) |
| Features | Precomputed or looked up | D134 |
| Reasons | Only on declines | D126 measured reviewed files too; reviewers can decline |
| SHAP | Only when the decision is not approve | Two code paths for 16 ms; the D53 flag needs SHAP for base declines anyway |
| Registry | At run time | A dependency and a latency in the request path for no gain |
| Logging | Full requests | Personal data with no need; the hash plus the version is enough to tie a decision to its input |

## Amendment — manager review, 6 December 2026

Accepted with seven amendments, written before any of them is built (`docs/25_manager_review_phase8.md`). Step 1 is
accepted; an independent rebuild of the parity reference gave 46,133 of 46,133 identical decisions.

- **D147 — The decision log keeps the model's inputs** (amends D138): the 158 feature values and the reason-group
  contributions are logged beside the request hash, for Phase 9's drift, calibration and fairness monitoring and for
  re-explaining a disputed decision. Raw records are never stored; age band and gender stay in their own columns.
- **D148 — Strict input types; request size limits:** a wrong type is refused (HTTP 422) with the field named; a right
  type with an unseen level or an out-of-range value is accepted and flagged. Per table, at most twice the training
  fold's largest number of rows per applicant; at most 100 applicants per request.
- **D149 — Design load, worker model, latency under load** (amends D139): default design load 10 concurrent clients;
  worker processes with CatBoost on one thread each; container p99 ≤ 250 ms with 1 client and ≤ 1 s under the design
  load; on AWS the D16 gate is judged under the design load; every p99 rests on at least 1,000 calls. Reason: in
  process, 4 concurrent requests took median 248 ms, p99 345 ms, with throughput flat at about 17 per second.
- **D150 — The parity reference is independent of the serving code:** economics and policy from the configs through
  Phase 7's code, never from the bundle or the scorer.
- **D151 — Notice reasons on declines, risk factors on reviews** (amends D136): a reviewer's decline returns the reasons
  logged at scoring time as notice reasons, never recomputed.
- **D152 — Release discipline:** register and build from a clean commit with the same bundle id; the image goes only to
  a private registry.
- **D153 — AWS:** Fargate on arm64 confirmed; the amd64 image must also pass the 2,000-applicant parity check before
  any deployment; the teardown script is written and tested before the first deployment, with a budget alarm.

## Amendment — manager's code review, 7 December 2026

Steps 1b–3 accepted; D154–D156 accepted (`docs/26_manager_review_phase8_api.md`). Three amendments before the
container:

- **D157 — Inputs must fit the trained types:** IDs 1–2,147,483,647, numbers within float32, a bureau credit once per
  applicant, no repeated JSON key; otherwise refused.
- **D158 — Hardening:** API documentation endpoints off; the body streamed and cut at the limit; `--no-auth` only on
  127.0.0.1.
- **D159 — No silent reasonless decision:** flagged (`no_shown_reason`), logged, counted and alerted on in Phase 9;
  the decision itself unchanged (D132).

## Amendment — manager's review of step 5, 7 December 2026

`docs/27_manager_review_phase8_step5.md`; step 4 and the step 5 code accepted (D160–D162).

- **D163 — Base image `python:3.10-slim`**, pinned by digest after the first build; the container's 2,000-applicant check
  guards the change.
- **D164 — Exactly one Fargate task** (the review endpoint reads the task's own SQLite).
- **D165 — On AWS, CloudWatch Logs is the log of record** (one JSON line per decision and review, retention per D146),
  **and the load balancer is HTTPS only.**
- Go / no-go conditions for AWS, written before the builds (nine rows).
- **D166 (owner and manager, 7 Dec) — AWS as cheaply as possible:** one EC2 `t4g.small` running the same image, no
  inbound port, a Systems Manager tunnel from the Mac, logs to CloudWatch (7 days), one two-hour session then teardown,
  a US$5 budget alarm. Amends D143, D164 and D165's HTTPS clause.
- **D167 (manager, 7 Dec) — the AWS instance has 4 vCPUs:** `t4g.xlarge` with 4 workers, the setting that passed the
  load budget on the Mac; 2 workers passed 10 clients by 30 ms there (p99 970 ms) and Graviton cores are slower.
  About US$0.15 an hour; the session stays well under US$1. Amends D166's instance size only.
- **D168 (engineer, 7 Dec) — pandas below 3:** CI's newest-versions job (Python 3.13, pandas 3.1.2) failed the
  one-applicant feature test: three float32 features differ by one ulp from the full build, because pandas 3 sums and
  averages float32 groups along different paths depending on the row layout (and returns float64 means on one).
  Serving parity (D135) needs layout-independent results, so `pyproject.toml` allows `pandas>=2.2,<3`; a direct
  test fails on any pandas that breaks this. The lock, image and parity gate (pandas 2.3.3) are unaffected. Moving to
  pandas 3 later means making these aggregations layout-independent and rerunning the parity gate.
- **D169 (owner and engineer, 8 Dec) — a least-privilege operator for AWS:** the scripts run as IAM user
  `p01-operator` with one customer-managed policy, `deploy/aws/operator-policy.json`: only the demo's named
  resources, only `ca-central-1`, only `t4g.small`/`t4g.xlarge`, deletes only of resources tagged
  `Project=p01-credit-risk`, the role passable only to EC2 with only its two managed policies. Root keeps MFA and is
  not used from the CLI; the access key is deleted when Phase 8 closes. A test checks that every AWS call in the
  scripts and runbook is allowed; `down.sh --dry-run` now fails on any refused read.

## Amendment — manager's review of step 6, 8 December 2026

Recorded in `docs/30_manager_review_step6.md`.

- **D170 — D16 is not met on AWS; recorded, not tuned in Phase 8.** One `t4g.xlarge` with 4 workers: under the
  design load p99 1,581 ms (client) and 1,409 ms (server) against 1 s; correctness gates all pass. The four-times
  server-time gap to the Mac is not isolated. D16 stays open; the levers go to a later phase.
- Step 7 (D144) stays in: a Streamlit page outside the service image, run against the local container, the key from
  the environment only.

## Amendment — manager's closing review, 8 December 2026

Recorded in `docs/32_phase8_closing_review.md`.

- **D171 — Phase 8 is closed; D16 stays open.** Steps 1–8 done; the write-up is `docs/31_phase8_report.md` and
  `docs/deployment.md`. The merge to `main` waits for the owner's step 7 check, the image size on record, the AWS
  close-out and green `test` and `image` checks.
