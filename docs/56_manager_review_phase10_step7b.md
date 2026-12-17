# P01 Credit Default Risk — manager review of Phase 10 step 7b, and the step 8 brief

*16 December 2026. Reviewed: `c1d28ab` (the run, on Darwin arm64), `fac5925` (its report, pushed), `reports/s5.md`,
D364–D367. Decisions D368–D374.*

## Verdict

**Step 7 is closed: R7.1–R7.3 pass (D368).** S5 and its twin ran once from a clean committed tree, under
`configs/s5.yaml` `dcd6809f`, and were judged by rules committed and tested before the run. D364–D367 are accepted.

| Row | Pre-registered | Result |
| --- | --- | --- |
| R7.1 | An M6 age-band alert in weeks 13–17 (0.954) | **Pass:** week 13, the first possible window, on both lines (budget and fixed). The ratio was 0.712 |
| R7.2 | The twin: no M6 alert in weeks 13–26 (0.989) | **Pass:** none. The twin's ratio ran 0.808–0.848 |
| R7.3 | Estimated within 0.027 of true, pooled weeks 5–17 (0.905) | **Pass:** 0.683 against 0.670, error 0.014 |

The pairing worked: weeks 1–4 are identical in S5 and S5-null (every ratio equal). So the two runs differ only through
the restriction.

## Findings

**1. The pass is real, and it is narrow by design (D369).**
- S5 at strength 0.5 is a large shift. The true age ratio among repayers fell from 0.785 to 0.670, and M6 caught it at
  the first window it had.
- R7.3's error of 0.014 is half the tolerance. It sits above the simulation's typical error, but within the 90% band
  set in 7a.
- The estimator read 0.683 against a true 0.670. It under-reacted a little, but it moved the right way, as D361
  predicted for a shift the model can see.

**2. S2 is the counter-case, and it belongs beside S5 in every summary (D370).**
- In S2 over the same weeks, the true ratio fell from 0.802 to 0.778, while the estimated ratio rose a little, from
  0.791 to 0.794.
- So in S2 the estimator moved against the truth, with an error of about the same size (0.016) and the wrong sign.
- S5 shows the estimator works when the risk is in the model's inputs. S2 shows it can miss risk that is not. Neither
  alone describes M6.
- D367 is accepted, and the two cases are the core of the fairness limitation.

**3. M8's minimum means M8 is silent for 69 weeks (D371).** In every run, S5 included, the first M8 evaluation with
1,200 matured band files is week 69. Before that, the reviewer-catch monitor gives only provisional readings. This
becomes a runbook entry and a limitation. It is not a change to the frozen config.

## Decisions

| ID | Decision |
| --- | --- |
| D368 | **Step 7 closed;** R7.1–R7.3 pass; D364–D367 accepted |
| D369 | **R7.1–R7.3 are reported as pre-registered,** with S5's size (true ratio 0.785 → 0.670) and R7.1 at the first possible window (D362) |
| D370 | **S2 and S5 are reported together** as the fairness estimator's two cases: it tracks risk the model sees (S5, error 0.014, the right direction) and can miss risk it does not (S2, error 0.016, the wrong direction). This goes in `docs/limitations.md`, the Phase 10 report and the model card |
| D371 | **M8's minimum goes into the runbook:** readings before 1,200 matured band files (week 69 at 2,000 a week) are provisional and never page anyone. The v2 config is unchanged |
| D372 | **Step 8 brief below** (D288, D290) |
| D373 | **The test-design inputs are fixed now, before any calculation.** The effect is D118's +0.73% of approve-all profit (as D288 pre-registered), with 5b's +0.53% (D342) as a sensitivity row. The design share is S0's route share, 5.42%, with 3.84% and 1.45% as sensitivity rows (D352). α = 0.05 two-sided, power 0.8, 2,000 applications a week, outcomes at 12 months, the horizon 2 years of enrolment plus the 12-month wait (O6). The per-application profit SD is measured on validation |
| D374 | **D290 is applied mechanically:** conditions 1 and 2 hold (D340); condition 3 is the primary row of the power calculation. "Run the test" only if a design reaches 80% power within the horizon on the primary inputs; otherwise "keep the champion". Sensitivity rows are reported and never change the verdict |

## Step 8 brief (D288, D290)

The last step: the documents that close Phase 10 and P01. Four parts, in order. The engineer may hand them over
together.

**8a. `docs/iteration_plan.md` and the test design (decides D290's condition 3).**
- **Code:** `make test-design` writes `reports/test_design.md`, in `check-reports`.
  - It measures the per-application profit SD on validation: the paired difference per application, challenger minus
    champion, from 5b's stored reading.
  - It computes both designs (whole-traffic and disagreement-only) on D373's inputs: sample size per arm, weeks of
    enrolment, and total duration with the 12-month wait. It also counts the profit forgone by the worse arm.
- **Output:** the primary row decides D290's verdict (D374). Then the iteration plan:
  - retraining triggers (D284);
  - champion, challenger and shadow, as built;
  - the chosen or rejected design;
  - the D214 review holdout and a reject-inference holdout (O2). This includes D352's point: the 937 approvals only the
    challenger makes are outcomes the champion never sees.

**8b. `docs/limitations.md`.**
Every limit carried, each with its decision number:
- reject inference;
- simulated weeks and simulated outcomes;
- no live outcome feed, and M7's dependence on it (D310);
- item 34;
- the fairness estimator's two cases (D361, D370);
- M6's week-13 floor (D362);
- M8's 69 weeks (D371);
- D202 as selection plus a shared mild under-prediction (D334);
- R5.1 not a calibration advantage (D341);
- validation re-read, not new evidence (D342);
- the CatBoost and XGBoost platform differences (D89, D328);
- anything of steps 2–7 left undone (O4).

**8c. The governance pack.**
- Under OSFI Guideline E-23's headings: model inventory entry, risk rating, lifecycle, validation, monitoring, change
  control.
- It points to existing records and claims no compliance. The engineer checks the headings against the guideline's
  current text, and cites it.

**8d. The Phase 10 report, README, model card and a blog-style write-up.**
- The report leads with what Phase 10 changed and what it found. Its headline is D290's recommendation, with its
  reason.
- The model card records the recommendation and that it rests on validation only.
- Then the manager's closing review checks P01 against the portfolio plan's definition of done.

**Done when:**
- `reports/test_design.md` reproduces and D290's verdict is recorded;
- the four documents exist and every number in them traces to a report or decision;
- `make lint`, `make test` and `make check-reports` are green on the Mac;
- the branch is ready for its pull request.

## Instructions

**Owner:** nothing to run now. Commit this review (`docs/56` and the decision-log rows D368–D374) with the
engineer's next hand-over. Then ask the engineer for step 8, starting with 8a.

**Engineer:** step 8a first: `make test-design` and the iteration plan, on D373's fixed inputs. The verdict comes
from D374's rule, not from judgement.
