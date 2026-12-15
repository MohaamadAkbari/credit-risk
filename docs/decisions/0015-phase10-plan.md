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
2. **The image has 16 MB of headroom** under D145's 1 GB (D174: 984 MB). XGBoost cannot be added to it.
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
  `repaid_12m`), `event_utc`, `source`. A decision id that is not in the log, an event before its decision, a second
  event for one decision and a default after a confirmed repayment are refused and counted.
- **Ingest:** `make outcomes-ingest ARGS="--log … --feed …"` writes an `outcomes` table beside the log (the log of
  record is opened read-only, D273). M7–M9 read the log plus this table: `make monitor ARGS="--outcomes feed"`.
  `--outcomes scenario` stays for the stored Phase 9 runs.
- **In simulation** the feed is written from the scenario's own outcome draw on the D178 schedule, so the feed path and
  the Phase 9 path must give identical numbers (R2.1).

### D283 — Feed-loss tooling (inheritance 2–3, D253, D255)

- **`bureau_status`**, optional request field: `ok` (default), `no_record`, `unavailable`. `ok` and `no_record` score as
  today. **`unavailable` is answered 503 with `Retry-After` for that applicant and logged as a rejected request:** the
  applicant is not decided on missing data. This is a per-applicant deferral, not a pause, so D255 holds. *This is a
  policy change: it needs the owner's sign-off in the review of this ADR (O5). Without it, `unavailable` is logged and
  scored as today.*
- **Upstream record count:** `make feed-check ARGS="--log … --upstream …"` compares, per day, the feed owner's count of
  applications sent with bureau records against the log's count of decisions with `BUR_NO_RECORD = 0`. A shortfall
  confirms a loss (the runbook's check 3 of D250 becomes a command). In simulation the upstream count is the
  scenario's plan before its records hook.
- **BUR_NO_RECORD share** as a fixed limit (D235's sense: a reading, not a drift test), outside D175's budget as D184
  allows: alert when a week's share exceeds half A's share plus 5 points.
- **Pause switch:** a flag file read on each request (`CREDIT_RISK_PAUSE`); when present every scoring call answers
  503, `/health` reports `paused`, nothing is logged as a decision. The runbook's "stop the service" (D250) becomes
  "set the flag".
- **Re-decide:** `make redecide ARGS="--log … --ids … --records …"` rescores the given decision ids with full records
  through the bundle's scorer and writes old and new decisions side by side. It contacts nobody and changes no logged
  decision; whether applicants are contacted stays the owner's choice (D255).
- **Rejected requests** (400, 413, 422, 503) get a log row with the status, the reason and the request hash, no inputs.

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

### D285 — The challenger: XGBoost C, recalibrated, with its own policy (amends `docs/47` step 5)

- **Model:** XGBoost C, seed 42, the Phase 6 parameters (D118, D129).
- **Recalibration near the cutoff (D202):** an isotonic map fitted on the challenger's **out-of-fold training
  predictions** (the five person-grouped folds of D77, as D93 and D111 used), not on half A as `docs/47` said.
  Reasons: D93 already made out of fold the place where this project fits a recalibration; half A already set the
  thresholds and *c* (D184, D201); out of fold has about 11,000 files in PD (0.14, 0.18] against half A's 1,200, so the
  map is not noise; and it leaves **all of validation** (about 2,400 files in the interval) to judge it, which doubles
  the judging sample against half B. It is also how D128 chose the policy. Risk, stated: D93's out-of-fold to
  validation shift (0.13 points) is carried into the map; R5.1 includes it.
- **Policy:** D128's rule re-applied to the recalibrated out-of-fold predictions: the cutoff that declines 10.0% of
  the system's applications, the band threshold that fills 5%, risk-scaled catch rate, bureau-led route to review.
  Nothing is chosen on validation.
- **Order:** step 5a commits the out-of-fold fits, the map and the policy with its fingerprint; step 5b reads
  validation once with them. 5b changes nothing it reads.
- **Evidence, stated in every summary:** R5.1 is new evidence (fitted out of fold, judged on validation). R5.2 and R5.3
  re-read the fold D118 already read; they show the challenger is not worse, not that it is better.

### D286 — Shadow scoring from the log (amends `docs/47` step 6)

`docs/47` asked the service to score the challenger beside the champion. This plan does it **from the decision log
instead:** `make shadow ARGS="--log … --bundle challenger"` reads each decision's 158 logged inputs (D147), scores the
challenger and its policy, and writes a `shadow` table keyed by decision id. Reasons: XGBoost does not fit in the
image's 16 MB of headroom (D174); scoring in the request path adds latency against a target met by 0.42 s (D173); the
log already holds every input, so the shadow PDs are the ones in-request scoring would give. The champion's code path
is untouched. Cost: shadow results lag by the batch interval (daily), which is immaterial when outcomes take 12 months.

### D287 — Monitoring carry-overs (D236, D246)

- **S5, a fairness scenario on labelled data:** half B, 26 weeks. From week 5, under-25 applicants are drawn only
  from the under-25s whose champion PD is above the under-25 median (a channel bringing riskier young applicants).
  This moves the ratio among repayers through composition where approval rates really differ, which S2 did not (D236).
  **Its strength** (the share of young draws so restricted) **is chosen in step 7a on half A by simulation**, as the
  smallest that gives M6 at least a 0.95 probability of alerting within 13 weeks of week 5. Step 7a commits the
  strength, the detection probability, the null twin's no-alert probability and the estimator's error tolerance
  before S5 runs on half B.
- **M8's minimum:** no M8 alert on fewer than 1,200 matured band files (D246's line); readings below it are reported
  as provisional. S0–S4 are re-read under it, post hoc, and reported beside the record, never as a test (D234's form).

### D288 — Close-out documents

- `docs/iteration_plan.md`: retraining triggers (D284); champion, challenger and shadow; **an A/B test design** with its
  power calculation; the D214 review holdout and a reject-inference holdout (O2).
  - The A/B is needed because shadow cannot see the outcomes of the files only the challenger would approve: the
    champion declines them, so their outcomes never arrive. That is reject inference again.
  - The power calculation states its inputs: the effect is D118's paired profit difference (+0.73% of approve-all
    profit, 95% CI [+0.09%, +1.37%]); the per-application profit SD is measured on validation in step 8;
    α = 0.05 two-sided, power 0.8, the unit is the application, outcomes at 12 months. Cost is counted in profit
    forgone by the worse arm.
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
| R2.1 | 2 | M7–M9 read through the feed equal the stored v2 outputs exactly: S0, S2, S3, S4 on the central schedule, S0 and S4 on the slow one (the stored runs; S1 has no outcomes) | Deterministic |
| R2.2 | 2 | The feed refuses an unknown id, an event before its decision, a second event and a default after a confirmed repayment, and counts each | Deterministic (tests) |
| R3.1 | 3 | Without the new field, the rebuilt image gives Phase 8's answers: `make serve-parity` 0 differences; S0 through the image, PDs bit-identical to the stored log; image under 1 GB | Deterministic |
| R3.2 | 3 | `feed-check` on incident 001: the weekly shortfall equals the hook's records removed from applications that had them (9,291 over weeks 9–26); 0 in weeks 1–8 and in every S0 week | Deterministic |
| R3.3 | 3 | `redecide` on S3's affected ids equals D249's full-record decisions exactly | Deterministic |
| R3.4 | 3 | BUR_NO_RECORD limit: no alert in S0's 26 weeks; alert in S3's week 9 | 1.000 and 1.000 (weekly SD 0.78 points against a 5-point margin; S3 adds about 26 points) |
| R3.5 | 3 | Rejected requests in S0's replay log equal the harness's count, by status | Deterministic |
| R3.6 | 3 | Pause on: every scoring call 503, `/health` paused, no decision logged; off: R3.1 holds | Deterministic (tests) |
| R4.1 | 4 | `make retrain` of the champion's config on the Mac gives its validation PDs bit-identically | Engineering expectation, about 0.95 (D89: deterministic per machine). If not bit-identical but within 1e-12 with every decision and reason equal, it is recorded as a platform difference and the row passes on decisions, as decided here |
| R4.2 | 4 | Two deliberately failing candidates are refused: shuffled labels (lift gate), the champion at a 12% decline cutoff (cap gate) | Deterministic |
| R4.3 | 4 | Scratch registry: `production` moved to a test version and back; `register --check` byte-identical to v1 after; the real registry's `production` is v1 before and after | Deterministic |
| R5.1 | 5 | The recalibrated challenger's observed over expected defaults in PD (0.14, 0.18], all of validation, within [0.90, 1.10] | 0.934 with D93's shift (0.946 without). Power: if the map did nothing and the gap were D202's (O/E 1.157), it would still pass with probability 0.14 |
| R5.2 | 5 | The challenger passes every D284 gate on validation | 0.9995 jointly (age ≥ 0.75: 1.000; thin-file ratio, the tightest: 0.9996 with an assumed SD of 0.006) |
| R5.3 | 5 | Paired on validation, challenger minus champion: profit ≥ 0 and age ratio among repayers ≥ 0 (point estimates, D124) | 0.988 and 0.991, from D118's intervals. A re-reading of the fold D118 read: no new evidence |
| R6.1 | 6 | Shadow PDs for every logged decision of S0–S4; a second run identical; the logs' hashes unchanged | Deterministic |
| R7.1 | 7 | S5: M6 alerts within 13 weeks of week 5 | At least 0.95 by construction: the strength is chosen in 7a for it, on half A, and committed before S5 runs |
| R7.2 | 7 | S5's null twin (same seed, no restriction): no M6 alert in 26 weeks | Computed in 7a from half A's null; the row is committed only if it is at least 0.9 |
| R7.3 | 7 | S5: the fairness estimator's error against the true ratio within a tolerance set in 7a | Tolerance set in 7a so that the probability is at least 0.9 |

**Reported, not judged:** the age ratio ≥ 0.80 for the challenger (null probability 0.917, so not a gate); the
champion recalibrated the same way, in the same interval (that interval was picked on validation by D202, so the
reading is biased by selection); the shadow's disagreement shares by scenario and the files only the challenger
approves; S0–S4 under M8's minimum.

### D290 — What the phase concludes about the challenger

The Phase 10 report recommends one of two things, by this rule, fixed now:

- **"Run the A/B test of `docs/iteration_plan.md`"** if R5.1 passes, R5.2 passes and both R5.3 point estimates are
  at least 0.
- **"Keep the champion; close the challenger"** otherwise, with the failing rows named.

Neither moves `production`. The model card records the recommendation and that it rests on validation only.

## The steps

| Step | Work | Done when |
| --- | --- | --- |
| 0 | Owner housekeeping (`docs/47`): branch (done), delete merged remote branches, D279 (the `9908dc2` message, the Mac checks) | D279 written |
| 1 | This ADR | Accepted by the manager; O5 signed or declined by the owner |
| 2 | D282 | R2.1, R2.2 |
| 3 | D283; runbook and incident 001 updated; new image built on the Mac | R3.1–R3.6 |
| 4 | D284 | R4.1–R4.3 |
| 5 | D285: 5a commits fits, map and policy; 5b reads validation once | R5.1–R5.3 recorded, pass or fail |
| 6 | D286 | R6.1; disagreement reported |
| 7 | D287: 7a commits S5's strength and the R7 probabilities; 7b runs S5 | R7.1–R7.3 recorded, pass or fail |
| 8 | D288, D290; Phase 10 report; closing review | P01 closed |

Each step ends with `make lint`, `make test` and `make check-reports` for its new reports, and a manager review before
the next step starts.

## What Phase 10 does not do

Promote the challenger; read the test fold; run an A/B test or a holdout; fit a reject-inference model; tune latency;
add features; build the Evidently page; change the loan-officer page.

## What was run before this record

`scripts/adr0015_null_probabilities.py`: normal approximations from committed numbers (D202, D93,
`data/models/phase7/valid_results.json`, `reports/incident_001.md`, `docs/runbook.md`). No fold, log or model was read.

## Alternatives considered

| Alternative | Why not |
| --- | --- |
| Fit the recalibration on half A, judge on half B (`docs/47`) | Half A is already the reference and the source of *c*; about 1,200 files per half give an O/E SD of about 0.09, so a tolerance with a null pass probability of 0.9 (±0.16) would also pass D202's whole gap about half the time |
| Shadow-score inside the service | XGBoost does not fit in the image (D174); adds latency to the request path |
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
