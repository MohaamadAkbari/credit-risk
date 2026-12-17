# Credit risk decision system

[![ci](https://github.com/MohaamadAkbari/credit-risk/actions/workflows/ci.yml/badge.svg)](https://github.com/MohaamadAkbari/credit-risk/actions/workflows/ci.yml)

Decide, for every consumer-loan application, whether to **approve, send to an underwriter or decline**, so that
expected profit is as high as possible, every decline comes with reasons, and approval rates stay fair across
gender and age. Built on the [Home Credit Default Risk](https://www.kaggle.com/c/home-credit-default-risk) data:
307,511 applications with credit-bureau records and earlier loans, 58 million rows in eight tables.

> **Result (test fold, scored once):** the decision system earns **+14.8% [+13.2%, +16.5%]** more profit than
> approving everyone and **+3.4% [+2.6%, +4.3%]** more than an industry-standard scorecard. It declines 9.9%, sends 5.1%
> to an underwriter, gives named reasons for every decline, and approves repayers at 0.962 by gender and 0.794 by age
> band (the owner's 0.75 fallback) ([test result](reports/test_result.md), [model card](docs/model_card.md)).
>
> **Status: P01 is complete** (Phases 0–10; [closing review](docs/60_p01_closing_review.md)).
> - **Served** (Phase 8): a FastAPI service rebuilds features from raw records; it gave Phase 7's answers on all
>   261,384 training and validation applicants and in one AWS session ([Phase 8 report](docs/31_phase8_report.md)).
> - **Monitored** (Phase 9): nine monitors read the service's own decision log; tested on simulated weeks against
>   expectations written before any run ([Phase 9 report](docs/45_phase9_report.md), [runbook](docs/runbook.md)).
> - **Iterated** (Phase 10): an outcome feed, feed-loss tools, retraining with gates and a rehearsed rollback, a
>   challenger in shadow, and a fairness scenario on outcomes. All 17 judged pre-registered rows passed
>   ([Phase 10 report](docs/59_phase10_report.md)).
>
> **Recommendation: keep the champion, close the challenger** (D290, D380). XGBoost C is not worse on validation
> (+0.53% profit [+0.03%, +1.06%]), but the smallest test that could show it is better needs 3.8 years of enrolment
> at 2,000 applications a week, against the owner's 2 ([test design](reports/test_design.md),
> [iteration plan](docs/iteration_plan.md)).
>
> **Read next:** [limitations](docs/limitations.md) (reject inference first) · [governance pack](docs/governance.md)
> (under OSFI E-23's headings, claiming no compliance) · [write-up](docs/writeup.md) · [decision log](docs/decision_log.md)
> (D01–D398).

## The problem

A lender wants to approve more applicants with little or no credit history without raising losses. Declining a good
applicant loses the margin; approving a bad one loses part of the principal. One default costs about as much as the
margin on five good loans (12% margin and 60% loss given default, stated assumptions), so the cutoff has to come
from the economics, not from a 0.5 threshold.

| | |
| --- | --- |
| **Decision** | Approve, manual review or decline, per application |
| **Primary metric** | Expected profit per 1,000 of principal applied for, so each loan counts by its amount ([ADR 0001](docs/decisions/0001-primary-metric.md), [ADR 0003](docs/decisions/0003-unit-of-profit.md)) |
| **Target** | At least +10% profit over approving everyone (amount-weighted; re-confirmed 19 Nov); scorecard comparison reported with a confidence interval |
| **Guardrails** | Default rate among approved loans ≤ 6.5%; approval-rate ratio ≥ 0.8 by gender and age band (age: the owner's 0.75 fallback, D98); p99 latency < 2 s (raised from 1 s after the AWS measurement, D173); four reason codes per decline |
| **Out of scope** | Pricing, credit limits, collections, a full solution to reject inference |

Details: [problem brief](docs/01_problem_brief.md) · [ML formulation](docs/02_ml_formulation.md) ·
[decision log](docs/decision_log.md).

## Approach

```mermaid
flowchart LR
    A[Application + bureau + earlier loans] --> B[Leakage-checked features]
    B --> C[Gradient boosting PD model]
    C --> D[Calibration]
    D --> E{Profit-based policy}
    E -->|PD below cutoff| F[Approve]
    E -->|Uncertain band, sized to capacity| G[Underwriter review]
    E -->|PD above cutoff| H[Decline + 4 reason codes]
    F & G & H --> J[(Decision log)]
    J -.-> I[Monitoring M1-M9 + runbook]
    I -.->|trigger| K[Retrain with gates]
    K -.->|candidate| L[Challenger: shadow, then a test]
```

1. **Predict** the probability of payment difficulty with only what is known on the application date.
2. **Calibrate** it, because the cutoff is a probability (break-even about 16.7% with the stated economics).
3. **Decide** with a three-way policy: the review band sits around the break-even risk and is sized by experiment to reviewer capacity.
4. **Explain** each decline with SHAP reason codes; **audit** approval rates by gender and age band, which are excluded from the inputs.
5. **Serve, monitor and iterate:** every decision is logged; monitors read the log; a trigger starts a gated retrain,
   and a passing candidate becomes a challenger that must win a test before the owner promotes it.

## Findings

From [the EDA](reports/eda_summary.md) and a [preliminary profit check](reports/preliminary_check.md):

- **Test fold (Phase 7, read once):** the frozen system (cutoff 18.0%, a 5% review band, D53 review, named reasons)
  gains +14.8% [+13.2%, +16.5%] over approving everyone and +3.4% [+2.6%, +4.3%] over the scorecard. It declines 9.9%,
  and 4.95% of auto-approved loans default. Gender ratio 0.962; age ratio 0.794, judged against the owner's 0.75
  fallback (D98). It is level with LightGBM C, and no measure differs from validation ([test result](reports/test_result.md)).
- **Decision policy (Phase 7, out-of-fold training predictions):** the profit-optimal cutoff is 17.0%, next to the 16.7% break-even, where the model declines 12.1%. Capping declines at 10% (cutoff 18.7%) costs 0.3 points of lift and lifts the age ratio among repayers from 0.755 to 0.801. A 5% review band adds about 2 points of lift under the placeholder reviewer assumptions, even when reviewers are assumed to catch fewer defaults in safer files (D123). It still pays if reviewers catch only 7.5% of defaults at the cutoff, but not if they also turn away a fifth of good applicants. A conformal "unsure" zone loses badly to a band chosen by expected value (+5.5% against +15.0%) ([decision policy](reports/decision_policy.md)).
- **Models (Phase 5, validation fold):** twelve candidates from three families, every choice made by cross-validation
  inside the training fold. LightGBM on all 158 stage C features earns 73.7 per 1,000 of principal, **+12.9%** over
  approving everyone and **+4.2% [+3.1%, +5.4%]** over the scorecard. A logistic regression on the same features reaches
  +10.8%, so about half of that gain is more data and half is non-linearity; a small neural network adds nothing. The
  credit bureau adds +2.5% and Home Credit's own history +2.0%; 40 tuning trials add about 0.15 points. Dropping five
  age proxies or adding monotone constraints costs no significant profit (at most 0.6% and 1.0%). Every candidate passes
  the profit, default, thin-file and gender gates, and fails the age gate (0.74–0.79 among repayers)
  ([experiments](reports/experiments.md), [Phase 5 report](docs/09_phase5_report.md)).
- **Model screening (Phase 5, a sample of the training fold):** nine families (SGD logistic regression, linear and RBF
  SVMs, random forest, MLP, LightGBM, XGBoost, CatBoost) with training curves over epochs and rounds, the best three
  tuned. Tuned LightGBM, XGBoost and CatBoost finish level (hold-out log-loss 0.244–0.245), ahead of the random forest
  and the MLP; the SVMs and SGD logistic regression trail at their defaults ([screening](reports/screening.md),
  [ADR 0008](docs/decisions/0008-model-screening-on-a-sample.md)).

- **Baselines (Phase 4, validation fold):** approving everyone makes 65.3 per 1,000 of principal. A one-rule policy on
  the external scores gains +6.1%, and a 20-feature WoE scorecard +8.3% [+6.8%, +9.8%], with 5.8% default among approved
  loans (limit 6.5%). Bureau data adds +1.9%; Home Credit's own history adds +0.3% in a scorecard, not significant.
  Applicants under 25 who would repay are approved at 0.70 of the best-served age band's rate, under the 0.8 gate
  of D73; from Phase 5 every model is checked against the profit, default, thin-file and fairness gates of
  [ADR 0006](docs/decisions/0006-targets-and-fairness-gates.md), with an economics sensitivity grid beside every
  lift ([baselines](reports/baselines.md)).

- **8.07%** of applicants have payment difficulty (**7.52%** weighted by loan amount: large loans are safer). Thin-file applicants (no bureau record, 14.3%) are riskier, **10.1% vs 7.7%**, and 96.9% of them lack the third external score.
- **Every column is documented** in a [data dictionary](reports/data_dictionary.md) (group, kind, unit, range, levels, missing share, IV, how to chart it), and a stakeholder dashboard, "Credit risk: what the data says", draws the findings from aggregated data (`make dashboard`).
- **No leakage found:** every event date is on or before the application; the only later dates are contracted end dates and 17 bureau rows, which are dropped ([leakage table](reports/leakage_table.md)).
- **Gender and age can be reconstructed from other columns** (ROC-AUC 0.89 and R² 0.72), so excluding them is not enough; fairness is judged on outcomes.
- The pipeline builds **83 / 117 / 158 features** for stages A / B / C in about 17 seconds, with a split that keeps each person in one fold; 18 of the 30 strongest single features carry bureau or history information ([features report](reports/features.md), [feature shapes](reports/feature_shapes.md)).
- A quick untuned model on 17 main-table inputs beats approving everyone by **+9.2%** in amount-weighted profit (+11.2% counting loans), but a better model beats a scorecard-like baseline by only **+1.8%**. That is why the target is set against approving everyone.

## Repository layout

```text
├── configs/
│   ├── economics.yaml             margin, LGD, review cost, profit weighting, fairness bands, guardrails
│   ├── reason_codes.yaml          one named decline reason per group of features; hidden groups never cited (D53, D95, D117)
│   ├── feature_definitions.yaml   meaning and computation of the 79 engineered features
│   ├── feature_selection.yaml     thresholds of the scorecard feature-selection rule (ADR 0004)
│   ├── baselines.yaml             scorecard, rule and evaluation settings of the Phase 4 baselines (ADR 0005)
│   ├── phase5.yaml                Phase 5 candidates, tuning space, grids, seeds, hypotheses (ADR 0007)
│   ├── phase6.yaml                Phase 6 candidates, boosting settings, calibration limits, frozen choice (ADR 0009–0011)
│   ├── phase7.yaml                Phase 7 experiment grids, D53 rule, age fallback, frozen policy (ADR 0012)
│   ├── serving.yaml               Phase 8 service settings: bundle, decision log, key variable, limits, workers (ADR 0013)
│   ├── serving_limits.json        request size limits per table, from the training fold (generated, D148)
│   ├── monitoring.yaml, monitoring_v2.yaml   Phase 9 frozen alert thresholds: v1 (the record) and v2 (the runbook's)
│   ├── challenger.yaml, s5.yaml, feed_health.yaml, retrain/   Phase 10: the challenger's committed policy, S5's committed strength, the feed-health limit, retrain configs
│   ├── monitoring_reference.json, monitor_halves.json   Phase 9 reference profile (half A) and the validation halves
│   ├── gbm_params.json            LightGBM settings chosen by `make tune` (generated)
│   ├── xgboost_params.json        XGBoost settings chosen by `make tune-boost` (generated)
│   ├── catboost_params.json       CatBoost settings chosen by `make tune-boost` (generated)
│   ├── screening.yaml             model screening on a sample: families, defaults, search spaces (ADR 0008)
│   ├── selected_features.json     scorecard features per stage (generated)
│   ├── feature_availability.csv   leakage verdict for all 218 columns (generated)
│   ├── data_contract.json         the data release this project was built on, checked by make validate
│   ├── split_manifest.json        locked train / valid / test fingerprints
│   ├── feature_manifest.json      features per block and stage, with content fingerprints (generated)
│   ├── data_dictionary.csv        meaning, kind, unit and range of all 218 columns (generated)
│   ├── feature_dictionary.csv, feature_selection.csv   what each feature means; the scorecard's keep or drop verdict per feature and stage (generated)
│   └── feature_shapes.csv         risk shape and information value per feature, training fold (generated)
├── data/README.md                 data card; the data itself is not committed
├── docs/
│   ├── README.md                  index: start here, current documents, ADRs, and the phase records grouped by phase
│   ├── 01_problem_brief.md, 02_ml_formulation.md
│   ├── 04–60_*.md                 phase reports, manager reviews, progress notes, the Phase 7–10 records, in order
│   ├── deployment.md              Phase 8: how the service is built, run, deployed to AWS and taken down
│   ├── runbook.md                 Phase 9: every alert, its first checks, who decides, the allowed actions
│   ├── incident_001.md            Phase 9: postmortem of the simulated lost bureau feed (S3)
│   ├── iteration_plan.md          Phase 10: retraining, champion and challenger, the test design, two holdouts
│   ├── limitations.md             Phase 10: every limit carried, each with its decision
│   ├── governance.md              Phase 10: the records under OSFI E-23's headings (no compliance claimed)
│   ├── writeup.md                 the project in one read, for the portfolio
│   ├── model_card.md              the chosen model: data, performance, fairness, the Phase 10 recommendation
│   ├── decision_log.md            D01–D398
│   └── decisions/                 architecture decision records 0001–0015
├── Dockerfile, docker/           Phase 8: the service image and its settings (requirements-serve.txt: its packages)
├── deploy/aws/                    Phase 8: the one-session AWS demo (up, tunnel, down) and the operator's IAM policy
├── app/                           Phase 8: the loan-officer page (Streamlit; requirements-officer.txt, not in the image)
├── notebooks/01_eda.ipynb         exploratory analysis (executed)
├── reports/                       every report by phase, indexed in reports/README.md (what each shows, its make target, whether check-reports covers it); figures/, dashboard/
├── scripts/                       report-reproduction check, lock writer and lock environment, platform check; preliminary and Phase 2 checks
├── src/credit_risk/               the package
│   ├── data/                      interim conversion, data checks, cleaning rules, split, leakage table
│   ├── features/                  per-table aggregations, stage builder, audit table, preprocessor, shapes, dictionary, selection
│   ├── evaluate/                  profit with paired bootstrap intervals; Phase 6: calibration, reason codes, fairness audit, evaluation
│   ├── models/                    baselines (rule, WoE scorecard); Phase 5: gbm, sk, tune, experiments; zoo, screen; Phase 6: boost, tune_boost, fit_boost, oof; Phase 10: retrain, registry_test, challenger, challenger_5b, shadow, test_design
│   ├── policy/                    Phase 7: three-way rules, review economics, conformal zone, metrics, E1–E7, test-fold guard
│   ├── serve/                     Phase 8: raw records -> features, release bundle, scorer, parity gate, API, decision log, batch, registry; Phase 10: bureau_status, pause, redecide
│   └── monitor/                   Phase 9: log reader, reference, M1-M9, nulls and thresholds, replay harness, scenarios, reports, incident, container check; Phase 10: outcome feed, feed checks, S5
└── tests/                         about 440 unit tests (run without the data)
```

## Getting started

Requires Python 3.10+ and a Kaggle account that has accepted the
[competition rules](https://www.kaggle.com/c/home-credit-default-risk/rules).

**Quick start: the model and its evaluation in three commands** (after `make install`):

```bash
make data          # download the Kaggle data (needs Kaggle API credentials)
make train         # every candidate the model was chosen from, with the committed tuned settings (hours on 2 cores; resumable)
make evaluate      # calibration, the pre-registered choice, reason codes, fairness audit -> reports/evaluation.md
```

Then `make policy` for the decision layer, and `make check-reports` to rebuild every committed report and compare.
The test fold was read once (`make policy-test` refuses a second run, D92). The full list of targets:

```bash
make install       # pip install -e ".[dev,models,serve]"
# exact versions behind the reported numbers: pip install -r requirements-lock.txt && pip install -e ".[dev,models,serve]" --no-deps
make data          # download and unzip into data/home-credit-default-risk/ (needs Kaggle API credentials)
make interim       # raw CSV -> Parquet in data/interim/ (about 1 minute)
make validate      # check the data against rules and the recorded release (split and features run it first)
make phase2        # rebuild the leakage table, re-execute the EDA notebook, run the review checks
make phase3        # locked person-grouped split, feature tables for stages A, B, C, feature shapes
make verify        # check the feature tables against their fingerprints
make feature-dictionary   # what each of the 158 features means (reports/feature_dictionary.md)
make select        # scorecard features per stage, training fold only (reports/feature_selection.md)
make baselines     # approve everyone, external-score rule, WoE scorecards; scored on the validation fold (reports/baselines.md)
make tune          # Phase 5: 40 Optuna trials, 5-fold CV inside the training fold (about 1 h on 2 cores; resumable)
make experiments   # Phase 5: 12 candidates x 5 seeds, scored once on validation (reports/experiments.md; MLflow in data/models/)
make screen        # Phase 5: nine families on a sample, curves and tuning of the best three (reports/screening.md)
bash scripts/setup_lock_env.sh     # Phase 6 on: .venv-lock, the reference environment (Python 3.10.12, locked versions; D104)
python scripts/check_platform.py   # Phase 6: does this machine reproduce the LightGBM / XGBoost fits? (reports/platform_check.md)
make tune-boost    # Phase 6: tune XGBoost or CatBoost, 40 trials of 5-fold CV (ARGS="--lib catboost"; resumable)
make fit-boost     # Phase 6: the four XGBoost / CatBoost candidates, five seeds each (resumable)
make oof           # Phase 6: out-of-fold training predictions of the LightGBM candidates (calibration check, D93)
make evaluate      # Phase 6: calibration, the D73 choice of eight candidates, reason codes, audit (reports/evaluation.md)
make policy        # Phase 7: cutoff, review band, E1-E4, E6, E7, D53 rule on out-of-fold predictions (reports/decision_policy.md)
make policy-test   # Phase 7: the ONE look at the test fold; refuses while reports/test_result.json exists (D92; done 6 Dec)
make bundle        # Phase 8: the release bundle (native model, frozen policy, reasons, input schema, hashes) in data/models/phase8/bundle
make serve-parity  # Phase 8: release gate on training + validation (reports/serving_parity.md; also in check-reports)
make serve-latency # Phase 8: in-process latency, 1,000 applicants one at a time (reports/serving_latency.md)
make serve         # Phase 8: the API (needs CREDIT_RISK_API_KEY; ARGS="--workers 2")
make serve-check   # Phase 8: 2,000 validation applicants through the API against the reference (ARGS="--url ..." for a running service)
make score-batch   # Phase 8: score a folder offline on the API's code path (default: Kaggle's application_test)
make register      # Phase 8: register the release bundle in MLflow; ARGS=--check compares it byte for byte (reports/registry.md)
make image         # Phase 8: the service image from the registry's production version (needs Docker); make image-amd64 for linux/amd64
make serve-load    # Phase 8: latency under concurrent load against a running service (ARGS="--url ... --label ... --server ...")
make monitor-halves     # Phase 9: validation halves A (reference, thresholds) and B (scenarios), split by person
make monitor-reference  # Phase 9: half A through the API, then the reference profile (reports/monitoring_reference.md)
make monitor-thresholds # Phase 9: null series on half A and the frozen v1 thresholds (make monitor-thresholds-v2: v2)
make monitor-replay SCENARIO=S0 ARGS="--out data/models/phase9/_checks/S0"   # Phase 9: a simulated scenario through the service (--url for a running one)
make monitor ARGS="--log data/models/phase9/S0/decisions.sqlite --name _checks/S0_v2 --outcomes scenario --config v2"   # Phase 9: M1-M9 and alerts on a stored log (outputs to a scratch name, never S0..S4)
make monitor-report SCENARIO=S0 ARGS="--version v2"   # Phase 9: a scenario's report; the runbook says what each alert means
make monitor-container-check   # Phase 9: the container runs against the in-process ones (after scripts/phase9_container_run.sh)
make outcome-feed-report      # Phase 10: R2.1, M7-M9 through the outcome feed
make feed-check ARGS="--log data/models/phase9/S3/decisions.sqlite"   # Phase 10: feed health from a decision log (F1; --upstream for F2)
make retrain ARGS="--config configs/retrain/champion.yaml"   # Phase 10: fit, policy, gates, export; never registers (Mac, about 16 minutes)
make retraining-report        # Phase 10: R4.1-R4.3
make shadow-report            # Phase 10: the challenger in shadow on S0-S4
make s5-run-report            # Phase 10: S5 and its twin, R7.1-R7.3
make test-design              # Phase 10: the A/B designs, two holdouts and D290's verdict (reports/test_design.md)
make check-reports            # regenerate every committed report and compare (ARGS="name ..." for some)
make test lint     # unit tests and static checks (no data needed)
make lock          # rewrite requirements-lock.txt from the installed environment
```

`make help` lists every target. The pipeline was tested on a 4-core machine with 4 GB of memory.

## Roadmap

| Phase | Status | Output |
| --- | --- | --- |
| 0 Problem | ✅ | [Problem brief](docs/01_problem_brief.md) |
| 1 Formulation | ✅ | [ML formulation](docs/02_ml_formulation.md), [ADR 0001](docs/decisions/0001-primary-metric.md), [ADR 0002](docs/decisions/0002-economic-assumptions.md) |
| 2 Data | ✅ | [Data card](data/README.md), [EDA](notebooks/01_eda.ipynb), [leakage table](reports/leakage_table.md), [manager review](docs/04_manager_review_phase2.md) |
| 3 Pipeline | ✅ | [Features report](reports/features.md): cleaning, person-grouped locked split, 158 features, shapes, preprocessor |
| 4 Baselines | ✅ reviewed | [Baselines](reports/baselines.md): stage C scorecard +8.3% [+6.8%, +9.8%] over approving everyone ([ADR 0005](docs/decisions/0005-baselines-and-scorecard.md)); [feature selection](reports/feature_selection.md); [Phase 4 report](docs/07_phase4_report.md); gates for later phases: [ADR 0006](docs/decisions/0006-targets-and-fairness-gates.md) |
| 5 Models | ✅ complete | [Experiments](reports/experiments.md): LightGBM stage C +12.9% [+11.0%, +14.8%]; logistic regression and MLP on all features +10.8%; table ablation, reduced-proxy and monotone variants ([ADR 0007](docs/decisions/0007-phase5-experiment-protocol.md), [Phase 5 report](docs/09_phase5_report.md), [review](docs/10_manager_review_phase5.md)) |
| 6 Evaluation | ✅ complete | [Evaluation](reports/evaluation.md): eight stage C candidates level on profit; **CatBoost C** chosen by the fairness rule and frozen, +12.5% [+10.7%, +14.4%]; calibration, SHAP reason codes, fairness audit, slices, error analysis ([ADR 0009](docs/decisions/0009-phase6-plan.md)–[0011](docs/decisions/0011-phase6-results-and-close-out.md), [Phase 6 report](docs/14_phase6_report.md), [model card](docs/model_card.md)) |
| 7 Decision policy | ✅ complete | [Test result](reports/test_result.md): **+14.8% [+13.2%, +16.5%]** on the test fold, read once; every gate passes, age by the 0.75 fallback. [Decision policy](reports/decision_policy.md) (E1–E4, E6, E7, E3b, validation), [Phase 7 report](docs/22_phase7_report.md), [ADR 0012](docs/decisions/0012-phase7-plan.md) |
| 8 Deployment | ✅ complete | [Serving parity](reports/serving_parity.md) on 261,384 applicants; FastAPI service with decision log and review endpoint; batch scoring; MLflow registry; Docker image; one AWS session ([Phase 8 report](docs/31_phase8_report.md), [ADR 0013](docs/decisions/0013-phase8-plan.md)) |
| 9 Monitoring | ✅ complete | M1–M9 from the decision log; thresholds fitted on half A; five simulated scenarios, the record 2 of 11 with causes; runbook; incident 001; container run identical to in-process ([Phase 9 report](docs/45_phase9_report.md), [closing review](docs/46_phase9_closing_review.md), [ADR 0014](docs/decisions/0014-phase9-plan.md)) |
| 10 Iteration | ✅ complete | Outcome feed, feed-loss tools, retraining with gates and rollback, challenger in shadow, S5; **keep the champion, close the challenger**; [iteration plan](docs/iteration_plan.md), [limitations](docs/limitations.md), [governance](docs/governance.md) ([Phase 10 report](docs/59_phase10_report.md), [ADR 0015](docs/decisions/0015-phase10-plan.md)) |

## Limitations and what's next

The full list, each with its decision, is in [docs/limitations.md](docs/limitations.md). The main ones:

- **Only granted loans have outcomes** (reject inference): declined applicants never show whether they would have
  repaid. A holdout that would measure it is designed, not run.
- The label means payment difficulty on early instalments, not write-off, so profit is an estimate. The economic
  values are placeholders, tested by sensitivity grids ([ADR 0002](docs/decisions/0002-economic-assumptions.md)).
- There are no calendar dates: the split is random, and monitoring was tested on simulated weeks with an assumed
  outcome schedule.
- Live use has no outcome feed, so model performance is not monitored in production. The feed is built and tested
  on simulated outcomes only.
- Fairness in production is estimated; the estimator can miss risk outside the model's inputs (D370).

**What would change the plan** ([iteration plan](docs/iteration_plan.md)): about 3,800 applications a week would make
the challenger testable; a live outcome feed would make the performance monitors and the retraining trigger real; and
a review holdout and a reject-inference holdout would measure what the system cannot see today.

## Data and licence

The data belongs to Home Credit and is used under the Kaggle competition rules. It is not redistributed here;
see the [data card](data/README.md) for provenance and a checksum.
