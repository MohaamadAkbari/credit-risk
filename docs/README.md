# Documentation index

The `docs/` folder holds two kinds of document. The **current documents** describe the system as it stands. The
**phase records** (`01`–`60`) are the project's history in the order it happened: phase reports, progress notes,
manager reviews and closing reviews. They stay in one flat, numbered sequence because code, reports and other
documents cite them by path (`docs/19_phase7_preregistered_results.md`) or by number (`docs/37` means `37_*.md`);
this page groups them by phase instead. The numbers behind them are in [reports/](../reports/README.md).

Decisions are cited by ID: `D01`–`D398` are in [decision_log.md](decision_log.md); the larger ones also have an
architecture decision record (ADR) in [decisions/](decisions/).

## Start here

| Document | What it is |
| --- | --- |
| [writeup.md](writeup.md) | The project in one read, for the portfolio |
| [portfolio/](portfolio/abstract.md) | Portfolio card (abstract and results image) and the full report as one web page (`report.html`) |
| [model_card.md](model_card.md) | The chosen model: data, performance, fairness, the Phase 10 recommendation |
| [limitations.md](limitations.md) | Every limit carried, each with its decision |

## Current documents

| Document | What it is |
| --- | --- |
| [deployment.md](deployment.md) | Phase 8: how the service is built, run, deployed to AWS and taken down |
| [runbook.md](runbook.md) | Phase 9: every alert, its first checks, who decides, the allowed actions (Phase 10 feed-loss tools added) |
| [incident_001.md](incident_001.md) | Phase 9: blameless postmortem of the simulated lost bureau feed (S3); its numbers are in [reports/incident_001.md](../reports/incident_001.md) |
| [iteration_plan.md](iteration_plan.md) | Phase 10: retraining, champion and challenger, the test design, two holdouts |
| [governance.md](governance.md) | Phase 10: the records under OSFI E-23's headings (no compliance claimed) |
| [decision_log.md](decision_log.md) | Every decision, D01–D398: what was decided, why, and what else was considered |

## Architecture decision records

| ADR | Decision |
| --- | --- |
| [0001](decisions/0001-primary-metric.md) | Choose models and policies by expected profit, not by AUC |
| [0002](decisions/0002-economic-assumptions.md) | Use labelled placeholder economics, and test their effect |
| [0003](decisions/0003-unit-of-profit.md) | Weight profit by loan amount; test a term-scaled margin |
| [0004](decisions/0004-scorecard-feature-selection.md) | Choose the scorecard's features by a fixed rule on the training fold |
| [0005](decisions/0005-baselines-and-scorecard.md) | Phase 4 baselines: how they are built and how they are judged |
| [0006](decisions/0006-targets-and-fairness-gates.md) | Targets and gates for Phase 5 onward: profit, thin file, age fairness, decline reasons |
| [0007](decisions/0007-phase5-experiment-protocol.md) | Phase 5 experiment protocol: candidates, tuning, evaluation, hypotheses |
| [0008](decisions/0008-model-screening-on-a-sample.md) | Model screening on a sample: nine families, learning curves, tuning the best three |
| [0009](decisions/0009-phase6-plan.md) | Phase 6 plan: the candidate set, the choice rule, and one look at the test fold |
| [0010](decisions/0010-phase6-fitting-protocol.md) | Phase 6 fitting protocol for XGBoost and CatBoost: resumable training, the first trial, four hypotheses |
| [0011](decisions/0011-phase6-results-and-close-out.md) | Phase 6 results: the chosen model, gender calibration, and what closes the phase |
| [0012](decisions/0012-phase7-plan.md) | Phase 7 plan: the decision policy around a frozen model, and one look at the test fold |
| [0013](decisions/0013-phase8-plan.md) | Phase 8 plan: serve the frozen system exactly as it was tested |
| [0014](decisions/0014-phase9-plan.md) | Phase 9 plan: monitor the served system from its own log |
| [0015](decisions/0015-phase10-plan.md) | Phase 10 plan: close the loop, challenge the champion, finish the project |

## Phase records, by phase

There is no `03`: the review of the Phase 0–1 documents is in the untracked working notes. Phase reports and the project's closing review are in bold.

### Phases 0–1: problem and formulation

ADR: [0001](decisions/0001-primary-metric.md), [0002](decisions/0002-economic-assumptions.md), [0003](decisions/0003-unit-of-profit.md)

| # | Document |
| --- | --- |
| 01 | [Problem brief (Phase 0)](01_problem_brief.md) |
| 02 | [ML formulation (Phase 1)](02_ml_formulation.md) |

### Phase 2: data understanding

| # | Document |
| --- | --- |
| 04 | [Manager Review of Phase 2 (data understanding)](04_manager_review_phase2.md) |

### Phase 3: data pipeline and features

ADR: [0004](decisions/0004-scorecard-feature-selection.md)

| # | Document |
| --- | --- |
| 05 | [Manager Review of Phase 3 (data pipeline and features)](05_manager_review_phase3.md) |
| 06 | [Senior Manager Review: Phase 3 close-out and Phase 4 preparation](06_senior_review_phase4_prep.md) |

### Phase 4: baselines

ADR: [0005](decisions/0005-baselines-and-scorecard.md), [0006](decisions/0006-targets-and-fairness-gates.md)

| # | Document |
| --- | --- |
| 07 | [**Phase 4 report: baselines**](07_phase4_report.md) |
| 08 | [Manager Review of Phase 4 (baselines)](08_manager_review_phase4.md) |

### Phase 5: model development

ADR: [0007](decisions/0007-phase5-experiment-protocol.md), [0008](decisions/0008-model-screening-on-a-sample.md)

| # | Document |
| --- | --- |
| 09 | [**Phase 5 report: model development**](09_phase5_report.md) |
| 10 | [Manager Review of Phase 5, step 1 (gradient boosting)](10_manager_review_phase5.md) |
| 11 | [Phase 5 closing review and decisions for Phase 6](11_phase5_closing_review.md) |

### Phase 6: evaluation and the choice of model

ADR: [0009](decisions/0009-phase6-plan.md), [0010](decisions/0010-phase6-fitting-protocol.md), [0011](decisions/0011-phase6-results-and-close-out.md)

| # | Document |
| --- | --- |
| 12 | [Phase 6 progress note (1)](12_phase6_progress.md) |
| 13 | [Manager review of the Phase 6 results](13_manager_review_phase6.md) |
| 14 | [**Phase 6 report: evaluation and the choice of model**](14_phase6_report.md) |
| 15 | [Phase 6 closing review](15_phase6_closing_review.md) |

### Phase 7: the decision policy

ADR: [0012](decisions/0012-phase7-plan.md)

| # | Document |
| --- | --- |
| 16 | [Final review before Phase 7](16_pre_phase7_review.md) |
| 17 | [Phase 7 progress: the plan, the first results, and the owner's decisions](17_phase7_progress.md) |
| 18 | [Manager's review of Phase 7 so far, and the plan to finish it](18_manager_review_phase7.md) |
| 19 | [Phase 7 result table, written before validation and test are read](19_phase7_preregistered_results.md) |
| 20 | [Phase 7 step 7: go / no-go for the test fold](20_phase7_go_no_go.md) |
| 21 | [Manager's review of step 8: the test-fold code (E5)](21_manager_review_step8.md) |
| 22 | [**Phase 7 report: the decision policy**](22_phase7_report.md) |
| 23 | [Phase 7 closing review](23_phase7_closing_review.md) |

### Phase 8: packaging and deployment

ADR: [0013](decisions/0013-phase8-plan.md)

| # | Document |
| --- | --- |
| 24 | [Phase 8 progress](24_phase8_progress.md) |
| 25 | [Manager's review of the Phase 8 plan and step 1, and the plan to finish Phase 8](25_manager_review_phase8.md) |
| 26 | [Manager's code review of Phase 8 up to step 3: the API, the decision log, batch scoring](26_manager_review_phase8_api.md) |
| 27 | [Manager's review of Phase 8 step 5 (before the builds), and the road to AWS](27_manager_review_phase8_step5.md) |
| 28 | [Phase 8 step 6: AWS runbook](28_aws_runbook.md) |
| 29 | [Manager review: step 5 results and the AWS go / no-go](29_manager_review_step5_results.md) |
| 30 | [Manager review: Phase 8 step 6 (AWS)](30_manager_review_step6.md) |
| 31 | [**Phase 8 report: packaging and deployment**](31_phase8_report.md) |
| 32 | [Manager's closing review of Phase 8](32_phase8_closing_review.md) |

### Phase 9: monitoring

ADR: [0014](decisions/0014-phase9-plan.md)

| # | Document |
| --- | --- |
| 33 | [Manager's status review after Phase 8, and the Phase 9 brief](33_manager_review_phase9_kickoff.md) |
| 34 | [Manager's review of the Phase 9 plan (ADR 0014)](34_manager_review_phase9_plan.md) |
| 35 | [Phase 9 progress (engineer)](35_phase9_progress.md) |
| 36 | [Manager's review of Phase 9 step 2, and the brief for step 3](36_manager_review_phase9_step2.md) |
| 37 | [Manager's review of Phase 9 step 4, and the brief for step 5](37_manager_review_phase9_step4.md) |
| 38 | [Manager's review of Phase 9 step 5, and the brief for step 6](38_manager_review_phase9_step5.md) |
| 39 | [Manager's review of Phase 9 step 6, and the brief for step 6c](39_manager_review_phase9_step6.md) |
| 40 | [Manager review of Phase 9 step 6c (10 December 2026)](40_manager_review_phase9_step6c.md) |
| 41 | [Manager review of Phase 9 step 7 (11 December 2026)](41_manager_review_phase9_step7.md) |
| 42 | [Phase 9 step 8b: the owner's checklist (the container run on the Mac)](42_phase9_step8_owner.md) |
| 43 | [Manager review of Phase 9 step 8a, and the go-ahead for 8b (11 December 2026)](43_manager_review_phase9_step8a.md) |
| 44 | [Manager review of Phase 9 step 8b, and the step 9 brief (14 December 2026)](44_manager_review_phase9_step8b.md) |
| 45 | [**Phase 9 report: monitoring**](45_phase9_report.md) |
| 46 | [Phase 9 closing review (14 December 2026)](46_phase9_closing_review.md) |

### Phase 10: improve and iterate, and the project's close

ADR: [0015](decisions/0015-phase10-plan.md)

| # | Document |
| --- | --- |
| 47 | [Phase 10 brief (Improve and iterate)](47_manager_review_phase10_kickoff.md) |
| 48 | [Manager's review of the Phase 10 plan (ADR 0015)](48_manager_review_phase10_plan.md) |
| 49 | [Phase 10 progress (engineer)](49_phase10_progress.md) |
| 50 | [Manager's review of Phase 10 steps 2 and 3](50_manager_review_phase10_steps2_3.md) |
| 51 | [Manager review of Phase 10 step 4 (as built, before the Mac run)](51_manager_review_phase10_step4.md) |
| 52 | [Manager review of Phase 10 step 5a, and the step 5b brief](52_manager_review_phase10_step5a.md) |
| 53 | [Manager review of Phase 10 step 5b, and the step 6 brief](53_manager_review_phase10_step5b.md) |
| 54 | [Manager review of Phase 10 step 6, and the step 7 brief](54_manager_review_phase10_step6.md) |
| 55 | [Manager review of Phase 10 step 7a, and the step 7b brief](55_manager_review_phase10_step7a.md) |
| 56 | [Manager review of Phase 10 step 7b, and the step 8 brief](56_manager_review_phase10_step7b.md) |
| 57 | [Manager review of Phase 10 step 8a](57_manager_review_phase10_step8a.md) |
| 58 | [Manager review of Phase 10 step 8b, and the 8c brief](58_manager_review_phase10_step8b.md) |
| 59 | [**Phase 10 report: improve and iterate**](59_phase10_report.md) |
| 60 | [**Closing review: Phase 10 and the project**](60_p01_closing_review.md) |
