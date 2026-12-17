# Reports index

Every report the project produces, grouped by phase. Most are generated from code and data: each `.md` is the
readable report and the `.json` beside it holds the same numbers for machines. Do not edit a generated report by
hand; rerun its make target (a few are written summaries; their notes say so). Reports marked ✓ are reproduction-checked: `make check-reports ARGS="<name>"`
regenerates them in a temporary folder and compares (see `scripts/check_reports.py`).

The file names stay flat because code, tests and documents refer to them by path. The documents that discuss these
numbers are listed in [docs/README.md](../docs/README.md).

Also here: [figures/](figures/) (EDA, screening and policy figures) and [dashboard/](dashboard/) (`make dashboard`:
aggregated data and the static page of the stakeholder dashboard).

## Phase 2: data understanding

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [eda_summary.md](eda_summary.md) | Exploratory data analysis: summary (Phase 2) |  |  | written summary; every number from the executed `notebooks/01_eda.ipynb` (`make eda`) |
| [leakage_table.md](leakage_table.md) | Feature-by-feature leakage table (Phase 2) | `make leakage` |  |  |
| [data_dictionary.md](data_dictionary.md) | Data dictionary (Phase 2) | `make dictionary` |  |  |
| [preliminary_check.md](preliminary_check.md) | Preliminary check (not the official baseline) |  |  | written from `scripts/preliminary_check.py` (`make preliminary`) |

## Phase 3: data pipeline and features

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [features.md](features.md) | Data pipeline and features (Phase 3) |  |  | written summary; the data behind it is rebuilt by `make phase3` |
| [feature_dictionary.md](feature_dictionary.md) | Feature dictionary | `make feature-dictionary` |  |  |
| [feature_shapes.md](feature_shapes.md) | Feature shapes (training fold only) | `make shapes` |  |  |
| [feature_selection.md](feature_selection.md) | Feature selection for the scorecard (training fold only) | `make select` |  |  |

## Phase 4: baselines

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [baselines.md](baselines.md) [.json](baselines.json) | Phase 4 baselines (validation fold) | `make baselines` | ✓ | scorecard points per stage: [A](scorecard_points_A.csv), [B](scorecard_points_B.csv), [C](scorecard_points_C.csv) |

## Phase 5: model development

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [experiments.md](experiments.md) [.json](experiments.json) | Phase 5 experiments (validation fold) | `make experiments` | ✓ | LightGBM tuning trials: [tuning_trials.csv](tuning_trials.csv) |
| [screening.md](screening.md) [.json](screening.json) | Model screening on a sample (ADR 0008) | `make screen` | ✓ | figures in [figures/screening/](figures/screening/) |

## Phase 6: evaluation and the choice of model

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [evaluation.md](evaluation.md) [.json](evaluation.json) | Phase 6 evaluation (validation fold) | `make evaluate` | ✓ | boosting tuning trials: [XGBoost](tuning_trials_xgboost.csv), [CatBoost](tuning_trials_catboost.csv) |
| [platform_check.md](platform_check.md) [.json](platform_check.json) | Platform check (ADR 0010, D104) | `scripts/check_platform.py` |  |  |

## Phase 7: the decision policy

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [decision_policy.md](decision_policy.md) [.json](decision_policy.json) | Decision policy (Phase 7) | `make policy` | ✓ | figure: [decision_policy_cutoff.png](figures/decision_policy_cutoff.png) |
| [test_result.md](test_result.md) [.json](test_result.json) | Test fold: the frozen decision policy (E5) | `make policy-test` |  | the one look at the test fold; attempt record: [test_attempt.json](test_attempt.json) |

## Phase 8: packaging and deployment

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [serving_parity.md](serving_parity.md) [.json](serving_parity.json) | Serving parity: the release gate (ADR 0013, D135, D150) | `make serve-parity` | ✓ |  |
| [serving_latency.md](serving_latency.md) [.json](serving_latency.json) | Serving latency, in-process (ADR 0013, D139, D149) | `make serve-latency` |  |  |
| [api_check_aws-graviton.md](api_check_aws-graviton.md) [.json](api_check_aws-graviton.json) | API check, `aws-graviton` (ADR 0013, D135, D110) | `make serve-check` |  |  |
| [api_check_docker-amd64.md](api_check_docker-amd64.md) [.json](api_check_docker-amd64.json) | API check, `docker-amd64` (ADR 0013, D135, D110) | `make serve-check` |  |  |
| [api_check_docker-arm64.md](api_check_docker-arm64.md) [.json](api_check_docker-arm64.json) | API check, `docker-arm64` (ADR 0013, D135, D110) | `make serve-check` |  |  |
| [api_check_local.md](api_check_local.md) [.json](api_check_local.json) | API check, `local` (ADR 0013, D135, D110) | `make serve-check` |  |  |
| [load_aws-graviton.md](load_aws-graviton.md) [.json](load_aws-graviton.json) | Latency under load, `aws-graviton` (ADR 0013, D149) | `make serve-load` |  |  |
| [load_docker-arm64-w1.md](load_docker-arm64-w1.md) [.json](load_docker-arm64-w1.json) | Latency under load, `docker-arm64-w1` (ADR 0013, D149) | `make serve-load` |  |  |
| [load_docker-arm64-w2.md](load_docker-arm64-w2.md) [.json](load_docker-arm64-w2.json) | Latency under load, `docker-arm64-w2` (ADR 0013, D149) | `make serve-load` |  |  |
| [load_docker-arm64-w4.md](load_docker-arm64-w4.md) [.json](load_docker-arm64-w4.json) | Latency under load, `docker-arm64-w4` (ADR 0013, D149) | `make serve-load` |  |  |
| [batch_application_test.md](batch_application_test.md) [.json](batch_application_test.json) | Batch scoring, `application_test` (ADR 0013, D140) | `make score-batch` |  |  |
| [registry.md](registry.md) [.json](registry.json) | Model registry (ADR 0013, D141, D152) | `make register` |  |  |
| [aws_session.md](aws_session.md) | Phase 8 step 6: AWS sessions (D166) |  |  | written record of the AWS demonstration sessions |

## Phase 9: monitoring

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [monitoring_reference.md](monitoring_reference.md) [.json](monitoring_reference.json) | Phase 9 reference profile (ADR 0014, step 2: D176, D179, D180) | `make monitor-reference` | ✓ |  |
| [monitoring_thresholds.md](monitoring_thresholds.md) [.json](monitoring_thresholds.json) | Phase 9 alert thresholds (ADR 0014, step 4: D184, D191, D192, D193, D201, D203, D207-D209; step 5: docs/37) | `make monitor-thresholds` | ✓ |  |
| [monitoring_thresholds_v2.md](monitoring_thresholds_v2.md) [.json](monitoring_thresholds_v2.json) | Phase 9 alert thresholds v2 (ADR 0014, step 6c: D232, D233) | `make monitor-thresholds-v2` | ✓ |  |
| [monitoring_S0.md](monitoring_S0.md) [.json](monitoring_S0.json) | Phase 9 scenario S0: stable: half B as it is (D186) | `make monitor-report SCENARIO=S0` | ✓ | first reading, thresholds v1 (the record) |
| [monitoring_S1.md](monitoring_S1.md) [.json](monitoring_S1.json) | Phase 9 scenario S1: real shift: Kaggle's application_test, no outcomes (D186, D41) | `make monitor-report SCENARIO=S1` | ✓ | first reading, thresholds v1 (the record) |
| [monitoring_S2.md](monitoring_S2.md) [.json](monitoring_S2.json) | Phase 9 scenario S2: young thin-file campaign from week 5 (D186, D222) | `make monitor-report SCENARIO=S2` | ✓ | first reading, thresholds v1 (the record) |
| [monitoring_S3.md](monitoring_S3.md) [.json](monitoring_S3.json) | Phase 9 scenario S3: bureau feed lost for 30% of applications from week 9 (D186, D222) | `make monitor-report SCENARIO=S3` | ✓ | first reading, thresholds v1 (the record) |
| [monitoring_S4.md](monitoring_S4.md) [.json](monitoring_S4.json) | Phase 9 scenario S4: silent decay: Working repayers turn defaulters from week 9 cohorts (D186, D222) | `make monitor-report SCENARIO=S4` | ✓ | first reading, thresholds v1 (the record) |
| [monitoring_S0_v2.md](monitoring_S0_v2.md) [.json](monitoring_S0_v2.json) | Phase 9 scenario S0, second reading (thresholds v2, post hoc, not a test): stable: half B as it is (D186) | `make monitor-report SCENARIO=S0 ARGS="--version v2"` | ✓ | second reading, thresholds v2 |
| [monitoring_S1_v2.md](monitoring_S1_v2.md) [.json](monitoring_S1_v2.json) | Phase 9 scenario S1, second reading (thresholds v2, post hoc, not a test): real shift: Kaggle's application_test, no outcomes (D186, D41) | `make monitor-report SCENARIO=S1 ARGS="--version v2"` | ✓ | second reading, thresholds v2 |
| [monitoring_S2_v2.md](monitoring_S2_v2.md) [.json](monitoring_S2_v2.json) | Phase 9 scenario S2, second reading (thresholds v2, post hoc, not a test): young thin-file campaign from week 5 (D186, D222) | `make monitor-report SCENARIO=S2 ARGS="--version v2"` | ✓ | second reading, thresholds v2 |
| [monitoring_S3_v2.md](monitoring_S3_v2.md) [.json](monitoring_S3_v2.json) | Phase 9 scenario S3, second reading (thresholds v2, post hoc, not a test): bureau feed lost for 30% of applications from week 9 (D186, D222) | `make monitor-report SCENARIO=S3 ARGS="--version v2"` | ✓ | second reading, thresholds v2 |
| [monitoring_S4_v2.md](monitoring_S4_v2.md) [.json](monitoring_S4_v2.json) | Phase 9 scenario S4, second reading (thresholds v2, post hoc, not a test): silent decay: Working repayers turn defaulters from week 9 cohorts (D186, D222) | `make monitor-report SCENARIO=S4 ARGS="--version v2"` | ✓ | second reading, thresholds v2 |
| [incident_001.md](incident_001.md) [.json](incident_001.json) | Incident 001 (S3, a lost bureau feed): the numbers | `python -m credit_risk.monitor.incident` | ✓ | the write-up is [docs/incident_001.md](../docs/incident_001.md) |
| [monitoring_container.md](monitoring_container.md) [.json](monitoring_container.json) | Phase 9 step 8b: the scenarios through the container | `make monitor-container-check` | ✓ |  |

## Phase 10: improve and iterate

| Report | What it shows | Made by | ✓ | Notes |
| --- | --- | --- | :-: | --- |
| [outcome_feed.md](outcome_feed.md) [.json](outcome_feed.json) | The outcome feed against the scenario path (R2.1) | `make outcome-feed-report` | ✓ | step 2 |
| [feed_loss.md](feed_loss.md) [.json](feed_loss.json) | The feed-loss tools on the stored S0 and S3 runs (R3.2–R3.4) | `make feed-loss-report` | ✓ | step 3 |
| [retraining.md](retraining.md) [.json](retraining.json) | Retraining with gates and rollback (Phase 10 step 4) | `make retraining-report` | ✓ |  |
| [challenger_5a.md](challenger_5a.md) [.json](challenger_5a.json) | Phase 10 step 5a: fixed before the challenger is read (ADR 0015 D285, D292, D297) | `make challenger-5a-report` | ✓ |  |
| [challenger_5b.md](challenger_5b.md) [.json](challenger_5b.json) | Phase 10 step 5b: the challenger on validation (ADR 0015 D285, D289, D290) | `make challenger-5b-report` | ✓ |  |
| [shadow.md](shadow.md) [.json](shadow.json) | Phase 10 step 6: the challenger in shadow, from the decision log (ADR 0015 D286, D345, D346) | `make shadow-report` | ✓ |  |
| [s5_strength.md](s5_strength.md) [.json](s5_strength.json) | Phase 10 step 7a: S5's strength, chosen on half A (ADR 0015 D287, D296; D354, D355) | `make s5-report` | ✓ |  |
| [s5.md](s5.md) [.json](s5.json) | Phase 10 step 7b: S5 and its null twin on half B (ADR 0015 D287, D363) | `make s5-run-report` | ✓ |  |
| [test_design.md](test_design.md) [.json](test_design.json) | Phase 10 step 8a: the test that could settle the challenger, and O2's holdouts (ADR 0015 D288, D290) | `make test-design` | ✓ |  |
