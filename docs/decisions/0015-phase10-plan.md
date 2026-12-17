# ADR 0015 — Phase 10 plan: close the loop, challenge the champion, finish the project

**Date:** 2026-12-14 · **Status:** Accepted with amendments D291–D297 (manager, 15 December; `docs/48`). Proposed by Claude as engineer, on the owner's instruction of 14 December to write the
Phase 10 plan after the manager's brief `docs/47_manager_review_phase10_kickoff.md`, with the manager's recommendations
taken for O1–O4). Written before any Phase 10 code exists. No fold and no model was read for it: the null pass
probabilities below come from numbers already in the record (`scripts/adr0015_null_probabilities.py`). ·
**Related:** D12–D16, D72, D73, D89, D92, D93, D98, D105, D113, D118, D124, D128, D129, D132, D145, D159, D174–D178,
D182–D184, D195, D202, D213, D214, D235, D236, D245, D246, D249, D250, D253, D255, D274, D278, ADR 0006, 0013, 0014,
`docs/45`, `docs/46`, `docs/47`

## Context

Phase 9 left a served system that is watched from its own log, with five gaps that stop the monitoring from being
trusted in production (`docs/45`, "What Phase 10 inherits"): no outcome feed, so M7–M9 cannot run live; no way to
re-decide applicants after a feed loss; no upstream count to confirm one; the model under-predicts just below the cutoff
(D202); and latency under load on AWS (item 34). The project plan's Phase 10 adds a retraining policy with a challenger,
a reject-inference discussion and a model-risk pack.

Three facts shape this plan:

1. **There is no fresh labelled data.** The test fold was read once (D92, D131) and stays closed (D132, D176).
   Validation was read in Phases 6–9, and D118 already compared XGBoost C with the champion on it. Any challenger
   comparison on validation is a re-reading, not new evidence. The only honest end of a challenger phase here is a
   recommendation and the experiment that would settle it.
2. **The image has 16 MB of headroom** under D145's 1 GB (D174: 984 MB). XGBoost's size in the Linux image is
   unmeasured (9.1 MB on the Mac, D295), so the plan does not rest on it either way.
3. **Phase 9's record was 2 of 11 partly because rules were tighter than their own noise** (D245). Every row below
   states its pass probability under the null before it is committed (D278). Rows that are deterministic say so: a
   failure there is a defect, not bad luck.

## Decisions

### D280 — What stays fixed

- **The champion decides, unchanged:** CatBoost C seed 42, the frozen policy (fingerprint `a524b440`), its economics
  and reason groups, the registered bundle `credit-risk-system` v1 behind the alias `production`. Phase 10 never moves
  `production`.
- **The test fold stays closed.** Nothing in Phase 10 reads it, not even for an engineering check (D132).
- **D132 is relaxed for the serving code only** (D283): new optional request fields, a pause switch, logging of
  rejected requests. For any request without the new fields, every PD, decision and reason stays bit-identical to
  Phase 8, and the image is rebuilt from the same bundle.
- No AWS session. Everything runs on the Mac and the VM. No new dependency in `requirements-serve.txt`.

### D281 — The owner's decisions O1–O4 (the manager's recommendations of `docs/47`)

| # | Decision | Why |
| --- | --- | --- |
| O1 | **The Evidently page is dropped** (closes D274) | M1–M9 and `reports/monitoring_S1.md` already show S1's drift; the page would be an illustration outside every record (D188) and a second set of PSI numbers |
| O2 | **The random review holdout (D214) and a reject-inference holdout are designed, not run:** size, cost and power in `docs/iteration_plan.md` | There is no live traffic to hold out |
| O3 | **Latency (item 34) stays a stated limitation** | D173's 2 s target is met (1,581 ms on AWS under 10 clients); Phase 10 adds no work to the request path (D286) |
| O4 | **Phase 10 is steps 1–8 of `docs/47`;** anything not done goes to `docs/limitations.md`, not to a Phase 11 | P01 ends here |

### D282 — The outcome feed (inheritance 1)

- **Contract:** one row per event, keyed by the decision id of the log: `decision_id`, `event` (`default` or
  `repaid_12m`), the time it became known (`event_week` in replay, the simulated week; `event_utc` in live use, read
  on the log's live week scale), `source`. Refused and counted, with the reason: an unknown event, a missing time, a
  decision id that is not in the log, a file that was never granted, an event before its decision, a repayment
  confirmed before 12 months, a second event for one decision and a default after a confirmed repayment. Per
  decision the earliest valid event wins (D299).
- **Ingest:** `make outcomes-ingest ARGS="--log … --events … --out …"` writes the accepted events, the refused ones
  and `feed.json` (the log's fingerprint, the counts) to its own folder; the log of record is only read (D273). M7–M9
  read the log plus the feed: `make monitor ARGS="--outcomes feed --feed <folder>"`, refused if the folder was
  ingested against another log. A granted file with no outcome yet is left out of the matured readings and counted
  (D299). `--outcomes scenario` stays for the stored Phase 9 runs.
- **In simulation** the feed is written from the scenario's own outcome draw on the D178 schedule, so the feed path and
  the Phase 9 path must give identical numbers (R2.1).

### D283 — Feed-loss tooling (inheritance 2–3, D253, D255)

- **`bureau_status`**, optional per-applicant field: `ok` (default), `no_record`, `unavailable`. `ok` and `no_record`
  score as today; `no_record` may not carry bureau rows (422). The field is logged with each decision, never scored.
  **A request holding an `unavailable` applicant is answered 503 with `Retry-After: 300`, names those applicants, and
  decides nobody in it; the refusal is logged** (D302: per request, so no partial answer). Nobody is decided on missing
  data. This is a deferral, not a pause, so D255 holds. It is a policy change, **signed by the owner on 15 December
  (O5, D298).**
- **Upstream record count:** `make feed-check ARGS="--log … --upstream …"` compares, per day, the feed owner's count of
  applications sent with bureau records against the log's count of decisions with `BUR_NO_RECORD = 0`. A shortfall
  confirms a loss (the runbook's check 3 of D250 becomes a command). In simulation the upstream count is the
  scenario's plan before its records hook.
- **BUR_NO_RECORD share** as a fixed limit (D235's sense: a reading, not a drift test), outside D175's budget as D184
  allows: alert when a week's share exceeds half A's share plus 5 points (F1; `configs/feed_health.yaml`: 0.1464 +
  0.05 = 0.1964). The shortfall against the upstream count is F2. Both from `make feed-check` (D302).
- **Pause switch:** a flag file read on each request (`PAUSED` beside the decision log, or `CREDIT_RISK_PAUSE_FILE`);
  while it exists every scoring call answers 503 with `Retry-After: 60`, `/health` reports `paused` with the file's
  text as the reason, nothing is logged as a decision, and reviews go on. The runbook's "stop the service" (D250) becomes
  "set the flag".
- **Re-decide:** `make redecide ARGS="--log … --ids … --records …"` rescores the given decision ids with full records
  through the bundle's scorer and writes old and new decisions side by side. It contacts nobody and changes no logged
  decision; whether applicants are contacted stays the owner's choice (D255).
- **Rejected requests** (400, 413, 422, 503) get a row in the log's `rejected` table: time, status, a short reason,
  the request id and applicant count when readable, the SHA-256 and size of the bytes received, the server time; no
  inputs. In live mode M1's rejected share reads the 400, 413 and 422 rows (D302).

### D284 — Retraining with gates and rollback

- **`make retrain ARGS="--config … --out …"`** fits a candidate from a config (data version, features, library,
  parameters, seed), on the training fold only, resumable as D100.
- **Gates** are the D119 table, judged on validation as Phase 7 did (D124 conventions): lift ≥ +10% (D12), declined
  ≤ 10.5% (D14), default among auto-approved ≤ 6.5% (D13), thin-file profit and ratio ≥ 0.92 (D72), gender ratio ≥ 0.8
  (D73), age ratio ≥ 0.75 (D98), reasons 100% with none hidden (D126). A candidate that fails any gate is refused and
  never registered.
- **Registry:** a passing candidate is registered as a new version with the alias `challenger`, never `production`.
- **Rollback** is moving `production` back to an earlier version and rebuilding the image from it with
  `make image-bundle` (the service never reads the registry, D141). Tested on a scratch copy of the registry.
- **Retraining triggers** (written in `docs/iteration_plan.md`, not automated): on a schedule (each 6 months of
  matured cohorts), on an M7 alert, and on sustained M3/M4 drift (4 weeks at alert). A trigger starts `make retrain`;
  it never moves `production`.

### D285 — The challenger: XGBoost C as stored, with its own policy (amended by D292, D293)

- **Model:** XGBoost C, seed 42, as stored in `data/models/phase6/xgb_C.pkl` with its Phase 6 parameters (D118, D129).
  **Not refit (D293):** the pickle already holds its 215,251 out-of-fold predictions and its five fold models; a refit
  could drift from the model D118 compared.
- **No recalibration (D292).** Out of fold, neither model under-predicts in PD (0.14, 0.18]: CatBoost C O/E 0.999
  [0.956, 1.042] on 10,983 files, XGBoost C 1.012 [0.968, 1.056] on 10,876 (`docs/48`). A map fitted there would be
  close to the identity, so it cannot address D202.
- **Policy:** D128's rule applied to the stored out-of-fold predictions: the cutoff that declines 10.0% of the system's
  applications, the band threshold that fills 5%, risk-scaled catch rate, bureau-led route to review. Nothing is chosen
  on validation.
- **D202 becomes a diagnostic of the champion on validation, which is already read (D292):** observed over expected
  defaults, with 95% intervals, of the served (final) model and of the mean of its five fold models, in PD (0.10, 0.14],
  (0.14, 0.18], (0.18, 0.22] and (0.22, 0.30]. If the fold models are calibrated where the final model is not, the
  cause is the refit on the whole training fold; it goes to `docs/limitations.md` and to D284's retraining notes and is
  not acted on in Phase 10. If both show the gap, the interval's selection on validation (D202) is the likelier cause,
  and that is recorded.
- **Order:** step 5a commits the challenger's policy with its fingerprint and the thin-file SD of R5.2 (D297), measured
  from the champion's validation bootstrap. Step 5b reads the challenger on validation once. 5b changes nothing it
  reads.
- **Evidence, stated in every summary:** R5.2 and R5.3 re-read the fold D118 already read; they show the challenger is
  not worse, not that it is better. R5.1 is a reported reading, not a test.

### D286 — Shadow scoring from the log (amends `docs/47` step 6)

`docs/47` asked the service to score the challenger beside the champion. This plan does it **from the decision log
instead:** `make shadow ARGS="--log … --bundle challenger"` reads each decision's 158 logged inputs (D147), scores the
challenger and its policy, and writes a `shadow` table keyed by decision id. Reasons (D295): scoring in the request
path adds latency against a target met by 0.42 s (D173); the champion's code path stays separate from the
challenger's; and the log already holds every input, so the shadow PDs are the ones in-request scoring would give.
XGBoost's size in the Linux image was not measured and is not a reason. Cost: shadow results lag by the batch interval (daily), which is immaterial when outcomes take 12 months.

### D287 — Monitoring carry-overs (D236, D246)

- **S5, a fairness scenario on labelled data:** half B, 26 weeks. From week 5, under-25 applicants are drawn only
  from the under-25s whose champion PD is above the under-25 median (a channel bringing riskier young applicants).
  This moves the ratio among repayers through composition where approval rates really differ, which S2 did not (D236).
  **Its strength** (the share of young draws so restricted) **is chosen in step 7a on half A by simulation**, as the
  smallest that gives M6 at least a 0.95 probability of alerting within 13 weeks of week 5. Step 7a commits the
  strength, the detection probability, the null twin's no-alert probability and the estimator's error tolerance
  before S5 runs on half B. **If no strength reaches 0.95 on half A (D296),** S5 runs at full strength and R7.1
  carries its computed probability: the row is rewritten if that is below 0.9, and labelled a coin-flip if it is near
  0.5 (D278).
- **M8's minimum:** no M8 alert on fewer than 1,200 matured band files (D246's line); readings below it are reported
  as provisional. S0–S4 are re-read under it, post hoc, and reported beside the record, never as a test (D234's form).

### D288 — Close-out documents

- `docs/iteration_plan.md`: retraining triggers (D284); champion, challenger and shadow; **an A/B test design** with its
  power calculation; the D214 review holdout and a reject-inference holdout (O2).
  - The A/B is needed because shadow cannot see the outcomes of the files only the challenger would approve: the
    champion declines them, so their outcomes never arrive. That is reject inference again.
  - **Two designs are computed (D294):** a whole-traffic A/B, and a test that randomises only the applications where
    the two policies disagree, using step 6's measured disagreement share. The manager's rough estimate (`docs/48`):
    about 1.9 million applications per arm for the whole-traffic A/B (36 years at 2,000 a week), and 2–5 years of
    enrolment at a 2–5% disagreement share.
  - The power calculation states its inputs: the effect is D118's paired profit difference (+0.73% of approve-all
    profit, 95% CI [+0.09%, +1.37%]); the per-application profit SD is measured on validation in step 8;
    α = 0.05 two-sided, power 0.8, the unit is the application, 2,000 applications a week (D175), outcomes at 12
    months. Each design's duration is set against **the owner's horizon: 2 years of enrolment plus the 12-month
    outcome wait (O6, D298).** Cost is counted in profit forgone by the worse arm.
  - If no design fits the horizon, the plan says so plainly.
- `docs/limitations.md`: every limit carried, including reject inference (labels only for granted loans), simulated
  weeks, no live outcome feed, item 34, and whatever of steps 2–7 is not done (O4).
- **A governance pack** under OSFI Guideline E-23's headings (model inventory entry, risk rating, lifecycle,
  validation, monitoring, change control), pointing to the existing records. It claims no compliance.
- The Phase 10 report, README, model card and a blog-style write-up; the closing review checks P01 against the
  portfolio plan's definition of done.

### D289 — Expected results, with null pass probabilities (D278)

Written before any Phase 10 code. "Null" means the system works as designed and as the record says. **Deterministic**
rows can fail only through a defect. No row below has a null pass probability under 0.9. The probabilistic numbers
rebuild with `python scripts/adr0015_null_probabilities.py`.

| Row | Step | Expected result | Null pass probability |
| --- | --- | --- | --- |
| R2.1 | 2 | M7–M9 read through the feed equal the stored v2 outputs exactly: S0, S2, S3, S4 on the central schedule, S0 and S4 on the slow one (the stored runs; S1 has no outcomes). *Restated by D301 after the Mac run (proposed): exact against the scenario path on the same machine; against the stored outputs, identical rows, keys and alerts with floats within 1e-9 (D260)* | Deterministic |
| R2.2 | 2 | The feed refuses each of D282's eight reasons (an unknown event, a missing time, an unknown id, a file never granted, an event before its decision, a repayment before 12 months, a second event, a default after a confirmed repayment) and counts each | Deterministic (tests) |
| R3.1 | 3 | Without the new field, the rebuilt image gives Phase 8's answers: `make serve-parity` 0 differences; S0 through the image, PDs bit-identical to the stored log; image under 1 GB | Deterministic |
| R3.2 | 3 | `feed-check` on incident 001: the weekly shortfall equals the hook's records removed from applications that had them (9,291 over weeks 9–26); 0 in weeks 1–8 and in every S0 week. *The number is 9,295: 9,291 was incident 001's count over the 10,794 applications its baseline covers (D303)* | Deterministic |
| R3.3 | 3 | `redecide` on S3's affected ids equals D249's full-record decisions exactly | Deterministic |
| R3.4 | 3 | BUR_NO_RECORD limit: no alert in S0's 26 weeks; alert in S3's week 9 | 1.000 and 1.000 (weekly SD 0.78 points against a 5-point margin; S3 adds about 26 points) |
| R3.5 | 3 | Rejected requests in S0's replay log equal the harness's count, by status. *S0 had none, so 0 = 0 on the record; the planted-rejection replay test holds the comparison (D303)* | Deterministic |
| R3.6 | 3 | Pause on: every scoring call 503, `/health` paused, no decision logged; off: R3.1 holds | Deterministic (tests) |
| R4.1 | 4 | `make retrain` of the champion's config on the Mac gives its validation PDs bit-identically | Engineering expectation, about 0.95 (D89: deterministic per machine). If not bit-identical but within 1e-12 with every decision and reason equal, it is recorded as a platform difference and the row passes on decisions, as decided here |
| R4.2 | 4 | Two deliberately failing candidates are refused: shuffled labels (lift gate), the champion at a 12% decline cutoff (cap gate) | Deterministic |
| R4.3 | 4 | Scratch registry: `production` moved to a test version and back; `register --check` byte-identical to v1 after; the real registry's `production` is v1 before and after | Deterministic |
| R5.1 | 5 | The challenger's observed over expected defaults in PD (0.14, 0.18] on all of validation, with its 95% interval, beside the champion's 1.157 (D202). *The comparator is 1.161 [1.068, 1.254]: 1.157 was 18.4% / 15.9%, a ratio of rounded percentages (D330, D333)* | **Reported, not judged (D292).** Out of fold the challenger reads 1.012; whether it shows the champion's validation gap is the question, not a pass or fail |
| R5.2 | 5 | The challenger passes every D284 gate on validation | 0.9995 jointly with the thin-file SD assumed at 0.006 (age ≥ 0.75: 1.000; thin-file ratio, the tightest: 0.9996). **5a replaces the assumed SD with the champion's measured one and recomputes this row before 5b (D297)** |
| R5.3 | 5 | Paired on validation, challenger minus champion: profit ≥ 0 and age ratio among repayers ≥ 0 (point estimates, D124) | 0.988 and 0.991, from D118's intervals. A re-reading of the fold D118 read: no new evidence |
| R6.1 | 6 | Shadow PDs for every logged decision of S0–S4; a second run identical; the logs' hashes unchanged | Deterministic |
| R7.1 | 7 | S5: M6 alerts within 13 weeks of week 5 | At least 0.95 by construction: the strength is chosen in 7a for it, on half A, and committed before S5 runs |
| R7.2 | 7 | S5's null twin (same seed, no restriction): no M6 alert in 26 weeks | Computed in 7a from half A's null; the row is committed only if it is at least 0.9 |
| R7.3 | 7 | S5: the fairness estimator's error against the true ratio within a tolerance set in 7a | Tolerance set in 7a so that the probability is at least 0.9 |

**Reported, not judged:** R5.1; the D202 diagnostic of the champion (final model against fold models, four bands);
the age ratio ≥ 0.80 for the challenger (null probability 0.917, so not a gate); the shadow's disagreement shares by
scenario and the files only the challenger approves; S0–S4 under M8's minimum.

### D290 — What the phase concludes about the challenger (amended by D294)

The Phase 10 report recommends one of two things, by this rule, fixed now:

- **"Run the test of `docs/iteration_plan.md`"** only if all three hold:
  1. R5.2 passes;
  2. both R5.3 point estimates are at least 0;
  3. a design in `docs/iteration_plan.md` reaches 80% power at α = 0.05 within the owner's horizon: **2 years of
     enrolment at 2,000 applications a week, plus the 12-month outcome wait** (O6, D298).
- **"Keep the champion"** otherwise. The report names the condition that failed and states the challenger's validation
  edge as unverified.

Neither moves `production`. The model card records the recommendation and that it rests on validation only.

### D298 — The owner's decisions O5 and O6 (15 December)

| # | Decision | Why |
| --- | --- | --- |
| O5 | **`bureau_status = unavailable` is answered 503 with `Retry-After` for that applicant** (D283), as the manager recommended (D297) | The applicant is not decided on data the caller knows is missing; one deferred applicant is not the service-wide pause D255 rejected |
| O6 | **The longest test the owner would run to settle the challenger: 2 years of enrolment plus the 12-month outcome wait** (D294) | The challenger's edge is +0.73% of approve-all profit and +0.014 in the age ratio, on validation only; a longer test is not worth it |

## The steps

| Step | Work | Done when |
| --- | --- | --- |
| 0 | Owner housekeeping (`docs/47`): branch (done), delete merged remote branches, D279 (the `9908dc2` message, the Mac checks) | D279 written |
| 1 | This ADR | Accepted by the manager (D291); O5 and O6 decided (D298) |
| 2 | D282 | R2.1, R2.2 |
| 3 | D283; runbook and incident 001 updated; new image built on the Mac | R3.1–R3.6 |
| 4 | D284 | R4.1–R4.3 |
| 5 | D285: 5a commits the challenger's policy and R5.2's measured SD; 5b reads validation once; the D202 diagnostic | R5.2 and R5.3 recorded, pass or fail; R5.1 and the diagnostic reported |
| 6 | D286 | R6.1; disagreement reported |
| 7 | D287: 7a commits S5's strength and the R7 probabilities; 7b runs S5 | R7.1–R7.3 recorded, pass or fail |
| 8 | D288, D290; Phase 10 report; closing review | P01 closed |

Each step ends with `make lint`, `make test` and `make check-reports` for its new reports, and a manager review before
the next step starts.

## What Phase 10 does not do

Promote the challenger; read the test fold; run an A/B test or a holdout; fit a reject-inference model; tune latency;
add features; build the Evidently page; change the loan-officer page.

## What was run before this record

`scripts/adr0015_null_probabilities.py`: normal approximations from committed numbers
(`data/models/phase7/valid_results.json`, `reports/incident_001.md`, `docs/runbook.md`). No fold, log or model was read.
R5.1's probability was removed with D292. The manager's out-of-fold check behind D292 is in `docs/48`.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Recalibrate the challenger (on half A, or out of fold) | Out of fold neither model under-predicts in the band (D292), so an out-of-fold map does nothing; on half A, about 1,200 files give an O/E SD of about 0.09, so a tolerance with a null pass probability of 0.9 (±0.16) would also pass D202's whole gap about half the time |
| Shadow-score inside the service | Adds latency to the request path and mixes the challenger's code with the champion's (D295) |
| Promote the challenger on validation evidence | Validation is not new evidence for it (D118 read it); the test fold is closed |
| Re-read the test fold once more for the challenger | Breaks D92 and D132 |
| Retrain automatically on a trigger | A model change is the owner's decision (D195) |
| A fairness scenario of a fixed strength | Its detection probability would be a guess, which is what D245 forbids |

## Amendment — manager's review, 15 December 2026

**Accepted with D291–D297** (`docs/48_manager_review_phase10_plan.md`). Out of fold, neither model under-predicts in
PD (0.14, 0.18]: CatBoost C O/E 0.999 [0.956, 1.042], XGBoost C 1.012 [0.968, 1.056]. So the recalibration of D285
cannot address D202.

- **D292:** no recalibration. The challenger is XGBoost C as stored. D202 becomes a diagnostic of the champion's final
  model against its fold models on validation. R5.1 becomes a reported reading of the challenger's validation O/E in
  the band.
- **D293:** 5a uses the stored out-of-fold predictions and fold models; no refit.
- **D294:** D290 recommends a test only if a design reaches 80% power within the owner's horizon (O6). A whole-traffic
  A/B needs about 36 years at 2,000 applications a week (rough, `docs/48`).
- **D295:** D286's image-size reason is unmeasured; the decision rests on latency, separation and the log.
- **D296:** S5's fallback when no strength reaches 0.95.
- **D297:** R5.2's thin-file SD measured in 5a; O5 recommended yes, the owner signs.

Steps 2–4 proceed as written. The engineer folds D292–D297 into D285–D290 before step 5.

*Folded in on 15 December by the engineer: D283 (O5), D285, D286, D287, D288, D289 (R5.1, R5.2, the reported list),
D290, the steps table and the alternatives; the owner's O5 and O6 recorded as D298.*

## Amendment — manager's review of steps 2 and 3, 15 December 2026

Steps 2 and 3 accepted on the owner's Mac checks and R3.1's image run (D305; `docs/50`). R2.1 restated (D301, accepted
as D306); the per-request 503 (D302, D307); R3.2's number 9,295 (D303, D308); Phase 9's row 8 pinned to `4637b8b`
(D304, D309). Two fixes open step 4 (D310): a failed `rejected` write never changes the answer; the runbook and
limitations say that an incomplete outcome feed biases M7 low. Step 4 wraps the champion's own fitting and Phase 7's
gate code, and touches only a copy of the registry.

## Note — step 4 as built, 15 December 2026

D284 as written, with three choices recorded as D314–D316: `make retrain` calls `fit_boost.fit_all` and
`serve.bundle.export`, and judges a candidate with Phase 7's `confirm.measure` on validation; the 12% candidate of
R4.2 takes its cutoff without D128's break-even floor (`retrain.rate_cutoff`), so that it fails the cap gate by a
clear margin; R4.3 copies the database and the artefact folder and rewrites the copy's URIs, so MLflow never opens a
real file. On the stored fit the wrapping reproduces Phase 7 exactly (D317); R4.1 and R4.3 run on the Mac.

## Note — step 5a as built, 15 December 2026

D285's step 5a, with four findings for the manager (D327–D330). The challenger's policy is set by `make retrain` with
`--stop-after policy` (validation not read) and committed from the Mac to `configs/challenger.yaml` (D328). R5.2's
thin-file SD is 0.0050 on Phase 7's own resamples, so R5.2's null pass probability is 0.9999 (D329). The champion's
D202 band reads 1.161, not 1.157, which was a ratio of rounded percentages (D330). **D292 and D293 assumed stored fold
models; there are none** (D327): the champion's are recovered by a refit that must reproduce the stored champion bit for
bit, and the challenger needs none.

## Note — step 6 as built, 15 December 2026

D286 as written: shadow scoring from the decision log, the service and image unchanged. Asked whether to score the
challenger in the service instead (`docs/47`'s first wording), the owner kept the offline job (D347). The challenger
is packaged for shadow only (D346) and scored through the served `Scorer` with XGBoost's model calls, so its decisions
come from the champion's decision code (D348). On the VM, R6.1 passes for S0–S4 and S0's shadow PDs equal the
challenger's stored validation PDs within 3.0e-8; the two systems decide 4.9–5.7% of logged decisions differently
(D349).

## Note — step 7a as built, 15 December 2026

D287's step 7a on half A (D356–D358). S5's restriction and the 7b hook share one function; the strength search runs
v2's three-level null with common random numbers across a grid of strengths, and M6 comes from the monitors' own
formula against the frozen v2 thresholds. The rule picks **strength 0.5**: R7.1 0.954 (its Monte Carlo interval
straddles 0.95, flagged), R7.2 0.989, R7.3 tolerance 0.027. Half B is not read before `configs/s5.yaml` is committed.

## Note — step 7b as built, 16 December 2026

S5 and its null twin are built from `configs/s5.yaml` and run through Phase 9's replay harness and monitors, with
R7.1–R7.3 written as tested rules first (D364). The whole path was tried on the VM with a stand-in, never judged (D365).
Re-read under M8's 1,200-file minimum, every Phase 9 run gets its first counted M8 evaluation at week 69 (D366). S2's
stored log shows the estimated age ratio moving against the true one, evidence for D361's limit (D367).

## Note — step 8a as built, 16 December 2026

`make test-design` sizes D294's two designs on D373's inputs and O2's two holdouts on validation. D290's verdict is
**keep the champion**: the primary disagreement-only design needs 3.8 years of enrolment (power 0.53 within 2 years),
the whole-traffic one 37.6 years (D377). D118's +0.73% is read as what it is, relative to the champion's profit (D375).
`docs/iteration_plan.md` holds the plan.

## Note — closed, 16 December 2026

Phase 10 is closed by the manager's closing review (`docs/60_p01_closing_review.md`, D395–D398), subject to the
pull request's checks. Of the 18 rows of D289, 17 were judged and all passed; R5.1 was reported. R2.1 was restated
(D301, D306) and R3.2's number corrected (D303, D308). D290's verdict, by D374's rule: keep the champion, close the
challenger (D377, D380). `production` never moved, and the test fold stayed closed (D280). The report is
`docs/59_phase10_report.md`.
