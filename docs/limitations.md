# P01 Credit Default Risk — limitations

*Phase 10, step 8b (ADR 0015 D281, D288; `docs/56`–`docs/58`). 16 December 2026. Every limit the project carries,
each with the decision or report that records it. Nothing here is fixed in P01. Phase 10 had no Phase 11 to hand
work to, so what it did not do is listed here (O4, D281).*

## The limitation first: outcomes exist only for granted loans (reject inference)

The model has learned only from loans that were granted, and it will only ever see outcomes for loans it grants
(D04, D288).

- **In the data.** Every labelled applicant in training, validation and test is a loan Home Credit granted. The
  lender's own past rejections are not in the data, so the model has never seen how they would have repaid.
- **In production.** The champion declines about 10% of applicants, 202 a week at 2,000 applications a week
  (`reports/test_design.md`). They never get a loan, so they never get an outcome. Whether the cutoff is in the right
  place can be checked only below it.
- **What it would take.** A reject-inference holdout: approve a random share of declines and wait for their outcomes.
  It needs 859 matured files to measure observed over expected defaults above the cutoff to ±0.10. That costs about
  39.0 million of loss, 45,358 a file, and takes 2.6–9.2 years for 5%–1% approved (D376, D378). It is designed, not
  run. Running it is the owner's decision (D132).
- **Why it matters beyond the cutoff.** It is also the only way to judge the challenger's extra approvals. On
  validation the challenger alone approves 937 applicants (D343), exactly the files the champion's log can never
  label. And it is the only way to close the fairness gap below.
- **The label itself** is early payment difficulty (Home Credit's `TARGET`), not write-off.

## The data's scope (D387)

- The data comes from one lender, via Kaggle. Its currency and date range are unknown (`docs/model_card.md`).
- Training, validation and test come from the same period and are split by person, so every reported number
  measures the model on the population it was built on.
- The one population shift with real inputs is S1, Kaggle's unlabelled applications (`reports/monitoring_S1.md`).
  They have no outcomes. How the model performs on a later population is unknown.

## Evidence about the challenger

- **Validation is re-read, not new evidence (D342).** 5b's +0.53% profit difference [+0.03%, +1.06%] and +0.019 age
  ratio come from the same applicants D118 read in Phase 7. They show that the challenger is not worse. They do not
  show that it is better.
- **D118's +0.73% was measured at equal decline (D342, D375).** It compares the two models at the same decline rate,
  and the effect is the challenger's profit over the champion's. With each system under its own policy, the
  difference is +0.53%.
- **The band reading is not a calibration advantage (D341).** The challenger's 0.982 against the champion's 1.161 in
  PD (0.14, 0.18] is a selected comparison: the band was chosen on the champion's own validation.
- **No test fits the horizon (D377, D380).** The whole-traffic A/B test needs 37.6 years of enrolment. The
  disagreement-only test needs 3.8 years, with power 0.53 within 2 years; it would fit at about 3,800 applications a
  week. So the challenger is closed and its edge stays unverified.
- **That test also needs live dual scoring (D381).** "Routes differ" is known at decision time only if the
  challenger is scored in the request. The shadow is built offline from the log (D347), so the service cannot run the
  test as built. In-request scoring would add XGBoost to an image that is already 984 MB of D145's 1 GB limit, taking it
  to about 1,000 MB, and would add a second score and its SHAP values to every request's latency (D311, D347).
- **The outright-swaps design is untested (D377).** Randomising only the 1.45% of applications that one system
  approves and the other declines would reach 80% power in 1.4 years. It tests only the 36% of the profit difference
  those applications carry and none of the review routes, so it is a smaller question than "is the challenger
  better".
- **The sizes assume where the effect sits.** The disagreement-only rows assume the effect lies in the randomised
  applications in the proportion measured on validation (routes differ: 96.6% of the profit difference). A review
  route's final decision depends on the reviewer, so routes differing is an upper bound on decisions differing (D343).

## Calibration near the cutoff (D202, D334)

- On validation the served model predicts 15.9% where 18.4% default, in PD (0.14, 0.18] (2,369 files).
- The paired diagnostic reads this as selection plus a mild shared under-prediction, not the refit (D334). Final
  minus fold mean is +0.059 [−0.013, +0.136] in that band, and the excess is offset in (0.18, 0.22].
- Both models under-predict by about 6–7% in (0.14, 0.22] on validation, against about 1.00 out of fold. Overall O/E
  is 1.017 and 1.019.
- No model is recalibrated (D292). The reviewers' *c* above 1 in the band follows from it.

## Monitoring rests on simulation

- **The weeks are simulated (D177).** The data has no dates. A week is 2,000 applications drawn with replacement, 26
  scoring weeks per scenario.
- **The outcome schedule is invented (D178).** How fast defaults show (30, 55, 70, 90 and 100% at 1, 2, 3, 6 and 12
  months) is an assumption. Under the slower sensitivity schedule, S4's segment decay was caught at evaluation 33
  instead of 13.
- **Scenario results are as good as the scenarios.** Phase 9's wrong predictions are recorded as lessons, not
  rewritten (D236).

## No live outcome feed (D253, D310)

- The outcome feed is built and tested (D282, D299), but only on simulated outcomes. No real feed owner exists.
- **Without a feed, the model's performance is not monitored.** M7 (observed against expected defaults by segment),
  M8 (reviewers) and M9 (profit) all need outcomes. M7 is the monitor that caught the one real model failure in the
  scenarios (S4).
- **An incomplete feed biases M7 low (D310).** Missing default events hide decay in exactly the direction S4 needs
  caught. When `granted_matured_no_outcome` is above 0, M7 and M9 are not trusted for that cohort
  (`docs/runbook.md`). No completeness threshold is calibrated.
- The retraining trigger on an M7 alert is advisory until the feed is trusted (`docs/iteration_plan.md`).

## Monitors that are silent at first

- **M8 needs 69 weeks (D366, D371).** It reads only cohorts past the 52-week outcome horizon and needs 1,200 matured
  band files. At about 87 band files a week, its first reliable reading is week 69. Earlier readings are provisional
  and never page.
- **M8's *c* comes from history (D213, D214).** The band's *c* is taken from half A (1.19; 1.06 on half B), so M8's
  break-even rule is unreachable while it does. The random review holdout would replace it. It needs 959 matured files
  for ±0.15 at a cost of 16.5 million in review gain forgone (D376, D378). It is designed, not run.
- **M6 cannot alert before week 13 (D362).** It reads a rolling 13-week window (D182), so the first possible alert of
  a fresh run is week 13. S5's alert at weeks 13–17 is a property of the window, not the live service's reaction
  time.

## Fairness is estimated, not observed

- The D73 gate is the approval ratio among repayers, and declined applicants never repay or default. In production
  the ratio is estimated by weighting each applicant by 1 − PD (D182). Its error over a 26-week scenario has an SD of
  about 0.009 (`docs/model_card.md`).
- **The estimator has two cases, and both are in the record (D361, D370).**
  - Risk the model can see: S5 swaps young applicants for riskier ones selected on the champion's PD. The estimate
    read 0.683 against a true 0.670 (error 0.014), in the right direction. This test is favourable by construction
    (D361).
  - Risk outside the inputs: in S2 over weeks 5–17, the true ratio fell from 0.802 to 0.778 while the estimate rose
    from 0.791 to 0.794 (error 0.016, the wrong direction; D367).
- Only outcomes for declined applicants, from the reject-inference holdout, can show which case production is in.
- R7.1's pass probability, 0.954, has a 95% interval [0.945, 0.963] that straddles 0.95. The strength was kept by the
  rule written beforehand (D357, D360).

## Operations

- **Latency under load (open item 34; D170, D173).** On one AWS `t4g.xlarge` under 10 clients, p99 was 1,581 ms at
  the client. That meets the 2 s target, but the target was raised from 1 s after the measurement. The four-times gap
  in server time between AWS and the Mac container is unexplained. It is not diagnosed in P01 (O3, D281). Building
  features from raw records is three quarters of each request.
- **A lost bureau feed can be confirmed only with the upstream owner (incident 001, action item 2).** `make
  feed-check` (F2) compares the log with the upstream count of applications sent with records (D302). No agreement
  with a real upstream feed owner exists.
- **`bureau_status` depends on the caller.** The service answers 503 for `unavailable` (O5, D298) only if the
  upstream system sends the field. Without it, a lost feed still looks like thin-file applicants.
- **Promotion is manual (D195).** Retraining refuses failing candidates and exports passing ones, but it never
  registers anything (D314). Moving `production` is the owner's decision.
- **Retraining has never seen new data (D387).** It retrained the champion on its own training fold and got it back
  bit for bit (R4.1, D324), and it refused two candidates built to fail (R4.2, D325). No retrain has produced a
  different model that passed, and no trigger has fired on real drift. With no fresh labelled data (D280), the
  pipeline is shown to reproduce and to refuse, not to improve.

## Assumptions carried from earlier phases

- **The economics are assumptions (D06–D09).** A 12% margin, 60% loss given default, 0.3% review cost and a 30%
  reviewer catch rate come from thin public sources or none. Across plausible values the break-even runs from 8% to
  26% and the age ratio from 0.46 to 0.91 (E2, `docs/model_card.md`). Real economics would require re-running Phase
  7's protocol.
- **The review band's value depends on the reviewers (E3).** It pays if they catch 7.5% of defaulters at the cutoff.
  It does not pay if they wrongly decline 20% of the good applicants they see.
- **External scores dominate the model.** They are a vendor's input. They cannot be explained further, and they
  disadvantage young applicants (`docs/model_card.md`).

## Results depend on the machine

- **CatBoost** builds differ by platform. Refitted on the Mac it stopped at round 424 instead of 447 (D89). Committed
  reports come from the Mac's locked environment.
- **XGBoost's** predictions differ between Linux and the Mac by up to 6e-8 on validation. Its review flags come from
  SHAP values computed on the machine, so the challenger's policy was committed from the Mac (D328).
- **Monitor floats** (M7–M9) differ in the last digits between Linux and the Mac. Stored outputs are compared within
  1e-9, with alerts and episodes exact (D301).
- **CatBoost model files** carry the fit's time and folders, so models are compared by content, not bytes (D319).
- **Feature parity needs pandas below 3** (D168).

## What Phase 10 did not do (O4)

- The Evidently drift page for S1 was dropped (O1, D281).
- Neither holdout was run, and no A/B test (O2, D378, D380).
- The challenger was not scored inside the service (D347).
- Neither model was recalibrated (D292).
- Latency was not diagnosed (O3).
- No real outcome feed or upstream count was connected, and no feed-completeness threshold was set (D310).
- No AWS session was run in Phase 10 (D280).

## Corrections to the record

The project corrects its record in the open. In Phase 10:

- **R2.1's exact equality was restated (D301).** It passed on the Linux VM and failed on the Mac on float digits.
  The check became exact on one machine and within 1e-9 against stored files.
- **R3.2's pre-registered 9,291 was wrong (D303).** That was incident 001's count over its baseline; the hook gives
  9,295.
- **The fold models were never kept (D327).** D292's diagnostic needed a verified refit of the champion.
- **The step 8 brief named +0.73% as "of approve-all profit" (D375)** and asked for a paired SD (D379). The first is
  relative to the champion's profit. The second would have sized a test that cannot be run, because an A/B test gives
  each applicant one system. Both were the brief's errors, not the result's. The test design uses the effect as
  measured and the SD of each arm.
