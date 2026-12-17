# Model card — P01 credit default risk: CatBoost (stage C) and its decision policy

*Version: Phase 10 step 8d, 16 December 2026 (decision system unchanged since Phase 7, 6 December; monitoring added in Phase 9, [`docs/45_phase9_report.md`](45_phase9_report.md); retraining, a challenger and the close-out in Phase 10, [`docs/59_phase10_report.md`](59_phase10_report.md)). This card covers the finished decision system: the model, the cost-based cutoff,
the manual-review band, the rule for declines that rest on missing bureau history, and the reason codes. It was scored
once on the untouched test fold (D92). Sources: `reports/test_result.md`, `reports/decision_policy.md`,
`reports/evaluation.md`, `docs/22_phase7_report.md`, ADR 0009–0012. Serving: `docs/deployment.md`, `docs/31_phase8_report.md`, ADR 0013.*

## Recommendation (Phase 10): keep the champion, close the challenger (D290, D380)

- **This model stays in production.** XGBoost C, the challenger, passed every gate on validation and was not worse:
  +0.53% profit [+0.03%, +1.06%] and +0.019 in the age ratio among repayers (`reports/challenger_5b.md`).
- **The recommendation rests on validation only.** That fold was already read in Phase 7, so the comparison shows the
  challenger is not worse, not that it is better (D342).
- **No test could settle it in time.** At 2,000 applications a week, the smallest primary test needs 3.8 years of
  enrolment against the owner's 2 years (`reports/test_design.md`, D377). It would also need both models scored live
  at decision time, which the service does not do (D381).
- The challenger is closed and kept on record. It reopens only at about 3,800 applications a week, or when a retrain
  produces a new challenger (D380; [`docs/iteration_plan.md`](iteration_plan.md)).

## At a glance (test fold, 46,127 applicants, scored once)

| | |
| --- | --- |
| Profit gain over approving everyone | **+14.8% [+13.2%, +16.5%]** (target ≥ +10%, D12) |
| Profit gain over the industry-standard scorecard | **+3.4% [+2.6%, +4.3%]** |
| Declined / sent to manual review | 9.9% (cap 10%, D14) / 5.1% |
| Default rate among auto-approved loans | 4.95% (limit 6.5%, D13; portfolio 8.08%) |
| Gender: approval among repayers, lowest / highest | 0.962 (gate 0.8) |
| **Age: approval among repayers, lowest / highest band** | **0.794: judged against the 0.75 fallback gate (D98)**; see Fairness |
| Every decline explained | 100% of possible declines cite at least one named reason; none cites a hidden group |

## Model details

| | |
| --- | --- |
| What it predicts | The probability that a consumer loan application defaults (Home Credit's `TARGET`: payment difficulties) |
| Algorithm | CatBoost 1.2.10 gradient-boosted oblivious trees: 4,146 trees of depth 4, learning rate 0.05, L2 leaf penalty 26.3, random strength 5.19, bagging temperature 2.05, 11% of features per split; categorical features with CatBoost's own encoding |
| Inputs | 158 features from the application form, the credit bureau and Home Credit's own history (stage C). Age (`DAYS_BIRTH`) and gender (`CODE_GENDER`) are **not** inputs (D23), and no policy rule uses them either (D112) |
| Output | A probability of default; no recalibration needed (D93) |
| How it was chosen | Eight candidates (LightGBM, XGBoost, CatBoost; full and reduced-proxy) tuned by 5-fold cross-validation on the training fold. The pre-registered D73 rule took the profit-level set and chose the highest age ratio among repayers (ADR 0009, D91). The choice is frozen (D105) |
| Reference environment | macOS arm64, Python 3.10.12, `requirements-lock.txt` (D104). Training reproduces only there. Scoring the saved model reproduces on Linux to 1e-16 |
| Owner / contact | Project owner (Mohammad Akbari); decisions in `docs/decision_log.md` |

## The decision policy (frozen, D128; `configs/phase7.yaml`, fingerprint `a524b440a9fdd01f`)

| Part | Rule | Why |
| --- | --- | --- |
| Cutoff | Approve when the predicted default is below **18.02%** | The level at which the whole system declines 10% (the owner's binding cap, D14). The profit-optimal cutoff is the break-even 16.7%; the cap costs about 0.3 points of lift and raises the age ratio by about 0.05 |
| Manual review | Files whose expected money gain from a review is at least 10,936 per file: about **5% of applications** (the owner's capacity) | Reviewers are assumed to catch 30% of defaulters at the cutoff and proportionally fewer in safer files (D123), and never to decline a good applicant (planning value, D128). Review cost 0.3% of principal |
| Bureau-led declines (D53) | A decline whose main cause is missing bureau history goes to review first | That cause may never be given as a reason; review costs about 0.5 per 1,000 of principal |
| Reasons | Up to four named reason groups per decline, from exact SHAP values; household, contact details, documents, identity-document date, education and bureau history are never cited (D95, D117) | Every reason must be readable, and none may be sensitive or arbitrary |

The policy was tuned on out-of-fold training predictions, confirmed unchanged on validation, and then scored once on
the test fold (D111). Nothing was adjusted after validation or test.

## Intended use

- **Use:** score applications for unsecured consumer loans (cash and revolving) and decide approve, review or decline
  with the policy above, giving up to four reasons for every decline.
- **Not for:** setting prices or limits; secured lending; populations unlike Home Credit's applicants (one lender, one
  market); any automatic decision without the reason codes and the D53 review rule; any change of cutoff or band
  without re-running the Phase 7 protocol.

## Data

Home Credit Default Risk (Kaggle): 307,511 applications with known outcome, split by person into training (215,251),
validation (46,133) and test (46,127) folds. The default rate is 8.07%. The currency and the date range are unknown.
The economics are placeholders (ADR 0002): 12% margin, 60% loss given default, 0.3% review cost, 30% reviewer catch
rate.

## Performance

| Measure | Out of fold (tuning) | Validation (confirmation) | **Test (once)** |
| --- | --- | --- | --- |
| Profit gain over approving everyone | +14.1% [+13.4%, +14.9%] | +14.0% [+12.3%, +15.7%] | **+14.8% [+13.2%, +16.5%]** |
| Gain per application (unit-weighted) | +16.8% | +16.5% | +18.1% |
| Declined | 10.0% | 9.93% | 9.91% |
| Sent to review | 5.0% | 5.1% | 5.1% |
| Default among auto-approved | 5.0% | 5.1% | 4.95% |
| Against the stage C scorecard (same band rule) | — | — | **+3.4% [+2.6%, +4.3%]** |
| Against LightGBM C (same settings) | — | — | −0.3% [−0.8%, +0.1%]: level |

No test measure differs significantly from validation (D130). Model-only measures on validation (Phase 6): ROC-AUC
0.785 (scorecard 0.752); mean predicted 7.94% against 8.07% observed; decile calibration error 0.32 points. The model
beats both benchmarks in every cell of the margin × loss grid.

## Fairness

| Check | Validation | **Test** | Gate |
| --- | --- | --- | --- |
| Gender: approval among repayers, lowest / highest | 0.967 | **0.962** [0.956, 0.968] | ≥ 0.8: passes |
| Age band: approval among repayers, lowest (under 25) / highest (65+) | 0.8003 | **0.794** [0.774, 0.814] | **0.75 fallback (D98): passes** |
| Thin-file approval ratio; thin-file profit | 0.940; above approve-all | 0.932; above approve-all | ≥ 0.92; ≥ approve-all: passes |

**Which age gate applied, and why.**
- **The target was 0.8** (D73). On the test fold the finished system reaches 0.794. Repayers under 25 are approved at
  79.0%, those aged 65+ at 99.4%.
- **The owner set a fallback of 0.75 on 4 December (D98), before any Phase 7 result.** It applies when the finished
  system misses 0.8. No signed exception is needed between 0.75 and 0.8.
- **The fallback was set after Phase 5's results were known:** candidates then sat at 0.74–0.79.
- **The system was judged against it without any setting changing after the test.** On validation the same system
  read 0.8003; the 0.006 difference is within noise ([−0.035, +0.022]).
- **The levers were score-based only:** the 10% decline cap (+0.05), the review band and the D53 rule. No rule
  targets age (D112).
- **The gap that remains is mainly the external credit scores** (mean SHAP +0.50 log-odds under 25 against −0.18 at
  65+). Dropping the age-proxy features does not close it.

**Calibration by gender** (D106, reported, not gated): men's risk is understated by about 1.1 points and women's
overstated by about 0.4 (validation). It cannot be corrected without using gender. It is monitored in Phase 9.

**Disclosed, not acted on (D118, D129):** at an equal decline rate on validation, XGBoost C had a higher age ratio than
CatBoost C (+0.014 [+0.003, +0.026]) and slightly more profit; LightGBM C was level. The model was not switched,
because it was chosen by a rule fixed in advance (D105). XGBoost C became Phase 10's challenger and was closed by D290's
rule (see the recommendation above).

## Explanations

- Every reason group has an applicant-facing name (D117). Each possible decline cites up to four groups, largest
  contribution first.
- On test, external credit scores lead 70% of declines, card use 9%, payment history 8% and repayment burden 3%.
- On validation, the top reason is the same under all five seeds for 91% of declines.
- About 5% of the applicants above the cutoff (5.1% on test, 5.6% on validation) have missing bureau history as the
  main cause; they go to manual review (D53, D116).

## Serving (Phase 8)

The system above is served unchanged as `cat_C-s42/policy-a524b440/bundle-aa8cfa983572` (MLflow model
`credit-risk-system`, version 1, alias `production`). How it is built and run: [`docs/deployment.md`](deployment.md).

| | |
| --- | --- |
| Input | An applicant's raw records in the Kaggle schema (8 tables), as JSON; strict validation (types, IDs, sizes); values outside training's range scored and flagged |
| Features | Rebuilt by the training code: equal to the training features for all 261,384 training and validation applicants (0 of 41.3 million values differ) |
| Output | PD, decision (approve, review, decline), the route, notice reasons on a decline, risk factors for the reviewer on a review; a reviewer's decline returns the reasons logged at scoring |
| Same answers everywhere | 2,000 validation applicants through the API: in-process, arm64 and amd64 containers, AWS — all equal to Phase 7 |
| Age and gender | Accepted only in an `audit` block, logged for monitoring, never used; the answer does not change when they do |
| Decision log | Inputs to the model, reason contributions, PD, decision, timing, audit fields and reviewers' outcomes; no raw records |
| Latency (D16: p99 under 2 s since 9 Dec, D173; 1 s before) | Met in the Mac container (10 clients: 727 ms). On AWS `t4g.xlarge` (10 clients: 1,581 ms) **met only under the amended 2 s**; the original 1 s was missed; one request about 4× slower than on the Mac (D170) |
| Unlabelled Kaggle applications (48,744) | Decline 8.4%, review 3.8% (validation 9.7%, 5.1%); 0.01% with a value outside training's range |

## Monitoring (Phases 9 and 10)

The served system is monitored from its own decision log (ADR 0014); nothing that decides changed. Runbook:
[`docs/runbook.md`](runbook.md); thresholds v2: `configs/monitoring_v2.yaml`
([`reports/monitoring_thresholds_v2.md`](../reports/monitoring_thresholds_v2.md)); the Phase 9 report:
[`docs/45_phase9_report.md`](45_phase9_report.md).

**Model performance is not monitored in production yet.** The observed-against-expected monitor (M7), which caught the
segment decay below, needs repayment outcomes. Phase 10 built the outcome feed (D282, R2.1), but no real feed owner
sends one, so live monitoring covers inputs, scores, decisions and fairness estimates only. An incomplete feed would
bias M7 low; the runbook says when M7 is not trusted (D310).

| | |
| --- | --- |
| What is watched | Service health (latency, reasonless decisions, out-of-contract inputs), missing inputs and input drift (158 inputs; 20 alerted), score drift, the decision mix and the 10% decline cap, the 13-week fairness ratios against D73's and D98's floors, and, once outcomes arrive, observed against expected defaults by segment, the reviewers' catch and false-decline rates, and realised profit |
| Thresholds | Fitted on validation half A only, for at most one false alert per quarter across all monitors (D175): 0.86 per 13 weeks on fresh stable series (v2). Fixed business limits sit outside that budget |
| Tested on | Five simulated 26-week scenarios on half B and Kaggle's unlabelled applications: stable, a real population shift, a young thin-file campaign, a lost bureau feed, and silent decay in one segment |
| The record | Judged against expectations written before any run: **2 of 11 met** (v1 thresholds; row 8, the service checks, settled in step 8b, D271). The failures have four kinds of cause (D245): monitoring defects since fixed (thresholds that ignored the reference sample's own noise; the reviewer monitor reading immature cohorts); wrong predictions (the real shift's score and decline change, the campaign, the lost feed, the decay's timing); rules tighter than their own noise (the stable run's, the fairness tolerance); and true readings of business limits (the decline cap, the age floor). Re-read under v2, post hoc: 3 of 11 |
| What it caught | The lost bureau feed in its first week, on exactly the bureau inputs (`docs/incident_001.md`); decay in one segment 4 simulated weeks after it began; Kaggle's applications cross the age floor (estimated ratio 0.745–0.750) after 18 weeks |
| What it missed | The review-capacity alert never fired. The predicted rise in reviews in the lost-feed scenario did not happen: reviews fell. No Phase 9 scenario stressed fairness enough to test the fairness alert on labelled data |
| The fairness alert on outcomes (Phase 10) | S5 shifted young applicants' risk in a way the model can see: the true age ratio among repayers fell from 0.785 to 0.670, and M6 alerted in week 13, the first week it could (R7.1–R7.3, `reports/s5.md`). In S2, re-read, the true ratio fell from 0.802 to 0.778 while the estimate rose from 0.791 to 0.794: the estimator can miss risk outside the model's inputs (D370) |
| Feed loss (Phase 10) | A `bureau_status` field (503 for `unavailable`), a pause switch, an upstream count check (F2) and `make redecide`, which re-decides affected decisions with full records: in S3 it gave the full-record decision for all 10,794 covered (R3.1–R3.6, `reports/feed_loss.md`) |
| Through the served image | S0–S4 run through the image on the Mac gave the in-process answers exactly: 260,000 PDs bit-identical, the same decisions, reasons, reviews and monitor outputs; p99 of one-applicant requests 106–111 ms against the 2 s target, one client, no load ([`reports/monitoring_container.md`](../reports/monitoring_container.md)) |

## Limitations and risks

The full list, each limit with its decision number, is in [`docs/limitations.md`](limitations.md). The ones that
matter most:

- **Outcomes exist only for granted loans** (reject inference). The model never sees how declined applicants would
  have repaid, so the cutoff can be checked only below it. A holdout that would measure it is designed, not run:
  859 matured files, about 39 million of loss, 2.6–9.2 years (`docs/iteration_plan.md`).
- **Model performance is not monitored live:** no outcome feed (above).
- **Monitoring rests on simulation:** the data has no dates, so its weeks are simulated, and the outcome schedule is
  assumed (D177, D178).
- **Fairness in production is estimated, not observed,** and the estimator can miss risk outside the inputs (D370).
- **The reviewer monitor (M8) is provisional until week 69** at 2,000 applications a week (D366, D371).
- **The economics are assumptions** (D06–D09). Across plausible values the break-even runs from 8% to 26% (E2).
- **The model under-predicts by about 6–7% in PD (0.14, 0.22] on validation,** mostly selection, not a fault of the
  final fit (D334).
- **Serving speed depends on the machine:** on AWS under 10 clients the p99 was 1.58 s, inside the 2 s target set
  after the measurement (D173); the gap to the Mac is unexplained (D170).
- **Retraining has never seen new data:** it reproduces and refuses, and has not been shown to improve (D387).
- **External scores dominate** and disadvantage young applicants; they are a vendor's input.

Governance: the records filed under OSFI Guideline E-23's headings, claiming no compliance, are in
[`docs/governance.md`](governance.md).

## Reproducibility

```bash
bash scripts/setup_lock_env.sh && source .venv-lock/bin/activate      # the reference environment (D104)
make tune-boost ARGS="--lib catboost"; make fit-boost; make evaluate     # model and evaluation (Phase 6)
make policy                                                             # decision policy and validation confirmation (Phase 7)
make check-reports ARGS="baselines experiments evaluation decision_policy"
# make policy-test was run once (D92): it refuses to run again while reports/test_result.json exists
```

Serving (Phase 8): `make bundle`, `make serve-parity` (the release gate, in `make check-reports`), `make register`,
`make image`, `make serve-check`; AWS: `deploy/aws/` and `docs/28_aws_runbook.md`.

Phase 10: `make retrain ARGS="--config configs/retrain/champion.yaml"` (the champion back bit for bit, R4.1),
`make test-design` (D290's verdict), and `make check-reports` for every report ([`docs/59_phase10_report.md`](59_phase10_report.md)).

MLflow: experiment `p01-credit-risk-phase6`, run `cat_C (chosen, D105)`. Test result: `reports/test_result.json`
(commit `b28d907`, policy fingerprint, environment, one attempt).
