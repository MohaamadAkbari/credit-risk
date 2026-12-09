# P01 Credit Default Risk — Manager's status review after Phase 8, and the Phase 9 brief

*9 December 2026. Manager. Reviewed: `main` at `693bd25` (pull request #6, merged 8 Dec 15:11), the closing review
[`docs/32`](32_phase8_closing_review.md), the decision log (D01–D171, open items 1–35), the repository and the remote
branches. Branch opened for this phase: `feature/phase9-monitoring`, from `693bd25`. Next record: ADR 0014.*

## Verdict

**The project is in good shape and Phase 9 can start, after a short housekeeping step.** Phases 0–8 are done and
merged; the frozen system (CatBoost C, policy fingerprinted in `configs/phase7.yaml`) is served with exact parity,
registered as `credit-risk-system` v1, and logs every decision with its 158 inputs (D147). That log is exactly what
monitoring needs. Two things are not right: Phase 8 was merged six minutes after the closing review, before owner
actions A and B were done, and some Phase 8 owner decisions are still marked open. Neither blocks the plan; both are
step 0 below.

## Where the project stands

| Phase | Status | Headline | Record |
|---|---|---|---|
| 0–1 Problem, formulation | Done | Expected profit at the policy; three-way decision | `docs/01`, `02`, ADR 0001–0003 |
| 2–3 Data, pipeline | Done | Person-grouped split, 158 features, leakage table | `docs/04`, `05`, ADR 0004 |
| 4 Baselines | Done | Scorecard +8.3% over approve-all | `docs/07`, `08`, ADR 0005–0006 |
| 5 Models | Done | LightGBM C +12.9%; boosting libraries level | `docs/09`–`11`, ADR 0007–0008 |
| 6 Evaluation | Done | CatBoost C frozen (D105), fails only age 0.773 | `docs/14`, `15`, ADR 0009–0011 |
| 7 Decision layer | Done | Test fold, once: +14.8% [+13.2%, +16.5%], 9.91% declined, age ratio 0.794 (D131) | `docs/22`, `23`, ADR 0012 |
| 8 Package, deploy | Done, merged | Parity 0 of 41.3 M values; same answers on arm64, amd64, AWS; D16 missed on AWS (D170) | `docs/31`, `32`, ADR 0013 |
| **9 Monitor** | **Starting** | — | this document; ADR 0014 next |
| 10 Improve | Not started | Retraining, XGBoost C challenger (D118), reject inference | — |

## Status findings

1. **Phase 8 was merged before owner actions A and B.** The pull request's three checks passed, which is good. But
   `docs/img/` is empty (no loan-officer screenshot, so step 7's "done when" is still not evidenced), and
   `docs/31_phase8_report.md` row 5 of the D145 table still reads "not yet recorded / pending a record". The pull
   request also has no description (the instruction was `--body-file docs/31_phase8_report.md`). Fix A and B on this
   branch (step 0); the description cannot be fixed after the merge and does not need to be.
2. **Owner action C (AWS close-out) has no record.** Nothing in the repository says the bill was checked, the
   `p01-operator` access key deleted or the standing budget created. Confirm it and add one line to
   `reports/aws_session.md`. An undeleted key is the only live risk in this list.
3. **Four merged feature branches are still on GitHub** (`phase4-baselines`, `phase6-evaluation`, `phase7-policy`,
   `phase8-deploy`). `phase3-pipeline` and `phase5-models` are **not** reported as merged into `main` by git; check
   them before deleting anything (they may have been squash-merged).
4. **D146 is still "Open (owner)"**, although most of it was settled in Phase 8 (AWS, region, page in). **Log retention
   is the part Phase 9 depends on**: performance and fairness on matured outcomes need the decision log, with its
   inputs, kept at least until the outcome horizon has passed. Decide it in step 0 (proposal in O1 below).
5. **D16 (latency on AWS) stays open as item 34 and stays out of Phase 9.** Phase 9 will *report* latency from the
   log, as any service-health monitor must, but it does not tune it. Mixing the two would reopen the image and the
   parity gate for a monitoring phase.
6. **The lesson from `docs/32` applies directly:** "a step is not done until it has run once where it will really
   run." For Phase 9 that means every monitor reads the log the service actually writes (SQLite and the JSON lines of
   D165), never a dataframe built in a notebook.

## What Phase 9 must deliver

From the project plan (Phase 9 and the P1 plan) and the items carried into this phase:

- PSI on the top features and on the score; approval-rate drift; a fairness-gap alert; a performance monitor on
  delayed labels; service health from the log.
- A simulated population shift that makes an alert fire, a runbook, and one incident written up.
- Carried forward: the drift test on Kaggle's `application_test` (open item 8; D41, D64, D97); calibration by group
  (D106, D110); the D73 fairness gate in production; reviewer outcomes against the assumed catch rate (D09).

## Constraints the plan must face

These are the manager's conditions for ADR 0014. Each one is a place where a monitoring phase on a static Kaggle
dataset can quietly overclaim.

**C1. There is no production traffic and no time axis.** *(Amended by D190, `docs/34`: the labelled streams are validation halves A and B; the test fold stays closed under D132. The test-fold row below is withdrawn.)* Home Credit applications carry no dates. Every "week" in
Phase 9 is simulated, and the report must say so in its first paragraph. Streams come from four sources:

| Stream | Labels | Use |
|---|---|---|
| Validation fold (46,133) | Yes | The reference, and the stable stream for false-alarm tests and thresholds |
| ~~Test fold (46,127)~~ | — | **Withdrawn (D190):** the test fold stays closed (D132); validation is split into halves A (reference, thresholds) and B (scenarios) |
| Kaggle `application_test` (48,744) | No | A real shifted population (a classifier tells it from training with ROC-AUC 0.887, D41) |
| Synthetic scenarios | From the source fold | Controlled shifts and incidents (below) |

**C2. There is no early-delinquency label in the data.** `TARGET` is one outcome without a date, and the instalment
tables describe *previous* loans, not the one being scored. Performance monitoring therefore uses a **stated
label-arrival schedule** over `TARGET` (for example the share of eventual defaults visible at 3, 6 and 12 months),
with a sensitivity range. It must not be called a proxy measured from data.

**C3. D73 cannot be computed in production as written.** It needs the approval ratio among people who repay, and a
declined applicant's repayment is never observed (the reject-inference problem). Phase 9 monitors three things in its
place:

1. the plain approval ratio by gender and age band — observable at once;
2. an *estimated* ratio among repayers that uses the frozen PD as the expected repayment of declined applicants —
   model-dependent, and labelled so;
3. calibration by group on approved loans as their labels mature (D106, D110).

Alerts run on 1 and 2 and are confirmed by 3. On the labelled replay streams the true ratio is known, so the report
must give the estimator's error against it. That number is what tells a reader whether alert 2 can be trusted.

**C4. Reviewer outcomes are a timeline, not a result.** `/review` records approve or decline; the catch rate also
needs the reviewed applicant's repayment. Use simulated reviewers with known catch rates (0%, 30%, 60%, D09's range)
through the real endpoint, show the monitor recovers each rate with an interval, and report **how many reviewed files,
at 5% review capacity, it takes to tell 30% from 0% and from 60%**. That is the honest deliverable: when the first real
evidence on D09 could exist.

**C5. Monitoring reads the log of record and changes nothing that decides.** One reader for the SQLite tables and the
JSON lines, with a test that both give identical monitor results. The bundle, the image and the scorer do not change;
`serve-parity` stays green and the image digest stays the same. A field the monitors need and the log lacks is a
finding for the manager, not a quiet change to the scorer.

**C6. Thresholds are fixed on stable data before any shift runs.** Draw stable batches from the validation fold at the
chosen batch size, measure each statistic's noise (PSI on 2,000 rows is not PSI on 46,000), and set thresholds for a
combined false-alert budget across all monitors — with 158 features, per-feature 0.1 / 0.25 PSI rules alone will fire
on noise. Freeze them in `configs/monitoring.yaml` with a fingerprint, as `configs/phase7.yaml` was.

**C7. Expected results are written first**, as D145 was: for each scenario, which alerts fire and which stay quiet,
before the run.

**C8. Tools.** PSI, KS, decision mix and the fairness estimator are written in `src/credit_risk/monitor/` with unit
tests on known values; no new dependency enters the serving requirements, and `pandas<3` holds (D168). Evidently, if
used, renders the HTML report only, in its own environment (`.venv-monitor`, like the officer page), never in the
image. A scheduled batch job over the log is the right pattern at this volume; Prometheus and Grafana are optional and
not part of "done".

## Monitors

ADR 0014 fixes the exact rules; this is the scope.

| # | Monitor | Signal | When available |
|---|---|---|---|
| M1 | Service health | Requests, error rate, p50 / p99 `server_ms`, reasonless declines and reviews (D159, must stay 0) | Immediately |
| M2 | Data quality | Missing rate per feature against the reference; out-of-contract share; schema violations | Immediately |
| M3 | Input drift | PSI on the top features by importance (alerted); all 158 reported; bins frozen from the training fold | Immediately |
| M4 | Score drift | PSI and mean of PD | Immediately |
| M5 | Decision mix | Decline rate against the 10% cap; review rate against 5% capacity (D128); reason-group mix among declines | Immediately |
| M6 | Fairness | Plain approval ratio by gender and age band; estimated ratio among repayers (C3), against 0.8 and the 0.75 floor (D73, D98) | Immediately |
| M7 | Performance | Calibration-in-the-large, AUC, realised against expected loss on approved loans; by group (D106) | As labels arrive (C2) |
| M8 | Reviewers | Review volume, approve share; catch rate against D09 when outcomes mature | As labels arrive |
| M9 | Business KPI | Realised profit per 1,000 applications against the expected value under D06–D08 | As labels arrive |

## Scenarios

| # | Scenario | Built from | What it tests |
|---|---|---|---|
| S0 | Stable | Validation replay | No alert: the false-alarm rate |
| S1 | Real shift | Kaggle `application_test` | Input drift on the loan-term and revolving features of D41; decision mix inside its limits (batch scoring gave 8.4% declined). Closes open item 8 |
| S2 | Population shift | Validation, reweighted toward a different income mix and younger applicants (the plan's example) | Approval-rate and fairness alerts |
| S3 | Upstream incident | Validation half B (D190) with bureau records missing for a share of requests | M2 missing-rate spike; bureau-led declines routed to review (D53) push the review rate past 5% capacity. **The incident to write up** |
| S4 | Silent decay | Validation half B (D190) with the default rate raised in one segment, inputs unchanged | M3–M6 stay quiet; only M7 fires. Report the detection delay under the C2 schedule |

S4 is the scenario that justifies the whole phase: drift monitors cannot see a change in how inputs relate to
outcomes, and the report should show how long it goes unnoticed.

## Steps

| Step | Who | What | Done when |
|---|---|---|---|
| 0 | Owner, engineer | Housekeeping: A and B of `docs/32`; record C; delete the merged remote branches; decide D146 retention and O1–O4 below | Screenshot in `docs/img/`, D145 row 5 filled, D146 closed in the log |
| 1 | Engineer | **ADR 0014** (D176 onward): monitors, reference, threshold method, label-arrival schedule, scenarios, expected-results table, owner decisions. Nothing fitted or thresholded before it | Manager review of the plan accepted |
| 2 | Engineer | `src/credit_risk/monitor/`: the log reader (SQLite and JSON lines), the reference profile from the validation fold sent through the batch path into a real log; `make monitor-reference` | Both log forms give identical profiles (test) |
| 3 | Engineer | M1–M9 and their unit tests (PSI on known values, empty and edge bins, missing values; the C3 estimator) | `make test` green |
| 4 | Engineer | Stable bootstraps at the chosen batch size; thresholds to the false-alert budget; `configs/monitoring.yaml` frozen with a fingerprint | False-alert report; manager review |
| 5 | Engineer | Replay harness: `make monitor-replay SCENARIO=…` drives the running service with a simulated clock, simulated reviewers through `/review`, and the label-arrival schedule | S0 runs end to end on the container |
| 6 | Engineer | Write the expected results, then run S0–S4; `reports/monitoring_*.md` (generated, in `make check-reports`) and the HTML report in `monitoring/` | Every scenario as predicted, or each miss explained |
| 7 | Engineer | `docs/runbook.md`: for each alert, what it means, first checks, who decides, allowed actions (hold, send to review, roll back the registry alias, open retraining for Phase 10). Never move the cutoff in place | Manager review |
| 8 | Engineer | `docs/incident_001.md` for S3: timeline, detection, impact in decisions and money, actions, what would have caught it sooner | — |
| 9 | Owner | Run steps 5–6 on the Mac against the container (the `docs/32` lesson) | Reports reproduce on the Mac |
| 10 | Engineer, manager | Phase 9 report, model card monitoring section, README, closing review, pull request | `test` and `image` green, owner actions done **before** the merge |

## Done when

- Every monitor runs on the log the service writes, and its report reproduces in `make check-reports`.
- S0 raises no alert; S1–S4 raise what the expected-results table said, or the miss is explained.
- `serve-parity` unchanged and green; the image digest unchanged.
- The C3 estimator's error and the C4 sample-size answer are reported.
- The runbook covers every alert; one incident is written up.

## Not in Phase 9

Fixing D16 (item 34). Retraining, the XGBoost C challenger, shadow deployment and an A/B plan (Phase 10). Reject
inference beyond the C3 estimator (Phase 10). A new AWS session (not needed; O4).

## Owner decisions (to close in step 0)

| # | Decision | Default proposed |
|---|---|---|
| O1 | Decision-log retention (closes D146's last part) | Keep decisions with inputs for the outcome horizon plus 3 months, then drop the 158 inputs and keep the audit row |
| O2 | Batch window: the volume of one simulated "week" | 2,000 applications (the order of the AWS demo, and enough for PSI on deciles) |
| O3 | False-alert budget across all monitors | At most one false alert per quarter (13 weekly batches) |
| O4 | One AWS session to show monitoring on the cloud log | No; the Mac container is enough |

## Instructions

**Owner, now:**

```
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
git status                     # on feature/phase9-monitoring: this review, the log, and the D173/D174 updates
git add README.md docs
git commit -m "Phase 9: manager status review and brief (D172); D16 at 2 s (D173); Phase 8 owner actions recorded (D174)"
git push -u origin feature/phase9-monitoring
```

**Owner, step 0:**

1. A and B from `docs/32` (screenshot as `docs/img/phase8_officer_page.png`; `docker image ls credit-risk-service`
   into D145 row 5).
2. C: confirm the bill, the deleted `p01-operator` key and the budget; one line in `reports/aws_session.md`.
3. Branches: `git push origin --delete feature/phase4-baselines feature/phase6-evaluation feature/phase7-policy
   feature/phase8-deploy`; check `phase3-pipeline` and `phase5-models` on GitHub before deleting them.
4. Answer O1–O4; the engineer records them in the log.

**Engineer:** ADR 0014 first, against C1–C8. No monitoring code is merged before the plan is reviewed.

## Addendum — the owner's answers, 9 December (D173, D174)

| Item | Owner's answer | Manager |
|---|---|---|
| A. Loan-officer page | Works on the Mac; no screenshot | Accepted on the owner's report. Take the screenshot at step 9, when the container runs again: the README needs it more than the review does |
| B. Image size | 984 MB on disk (arm64), 971 MB (amd64); 228 MB compressed | D145 #5 **held, by 16 MB**. Recorded in `docs/31`. Any dependency Phase 9 adds to the image would break it, which is one more reason C8 keeps monitoring out of the image |
| C. AWS | No instance running; bill US$0.11 | Recorded. **Still to confirm: the `p01-operator` access key is deleted and the monthly budget exists.** Those two, not the instance, were the open risk |
| Branches | Phase 3 and Phase 5 have merge conflicts; being resolved with Copilot | Checked on GitHub: `phase5-models` holds one commit whose change is already on `main`, so there is nothing to resolve. `phase3-pipeline` was squash-merged as #1; the merge of `main` into it (`b1d4350`) kept `main`'s side in all 27 conflicted files and now differs from `main` in no file. **Merging it would add only old history.** Delete both branches rather than open pull requests; if a pull request is opened anyway, it must show 0 files changed |
| D16 | Target 2 s instead of 1 s | **Accepted as the owner's call (D173), with conditions.** The target is the owner's: D16 was a business requirement, never signed. But it was raised after the measurement, so every summary, the README and a CV line say so: "p99 1.58 s under 10 concurrent clients on AWS, inside a 2 s target (raised from 1 s after measurement)". D145 #4 stays "missed". The headroom (0.42 s) comes from one session on one instance with the cause of the four-times gap unknown, so Phase 9's M1 alerts on p99 against 2 s, and open item 34 becomes optional diagnosis, not required work |

Finding 5 above is settled by D173. Still open for step 0: the key and budget confirmation, deleting the remote
branches, D146 retention and O1–O4.

**Later the same morning:** the owner deleted the `p01-operator` key. The phase 3 and phase 5 branches were merged into
`main` as pull requests #7 and #8 after all. Checked: `main`'s file tree is identical before and after (tree
`7c0f5c1` at `693bd25`, `579b277` and `77a1b47`), so the merges changed history only, and `feature/phase9-monitoring`
needs no update. Left for step 0: the monthly budget, deleting the six merged branches, D146 retention and O1–O4.

**Step 0 closed (9 Dec):** the monthly AWS budget is created; the owner keeps the merged feature branches on GitHub
for reference (they are all merged, so this is safe); O1–O4 take the defaults (D175), which closes D146. The
screenshot moves to step 9. Next: ADR 0014, from D176.
