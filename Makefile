PY      ?= python
SCENARIO ?= smoke
IMAGE   ?= credit-risk-service
BUNDLE_ID = $(PY) -c "import json; print(json.load(open('build/bundle/manifest.json'))['bundle_id'])"
RAW     := data/home-credit-default-risk
INTERIM := data/interim
NB      := notebooks/01_eda.ipynb

.DEFAULT_GOAL := help
.PHONY: help install data interim validate verify leakage dictionary feature-dictionary eda checks dashboard preliminary phase2 split features shapes select baselines tune experiments phase5 screen tune-boost fit-boost oof evaluate policy policy-test bundle serve-parity serve-latency serve-limits serve serve-check score-batch register serve-load image-bundle image image-amd64 officer-env officer check-reports lock phase3 test lint outcomes-simulate outcomes-ingest outcome-feed-report feed-health-config feed-upstream feed-check redecide feed-loss-report retrain retrain-all retrain-registry-test retraining-report challenger-policy challenger-folds challenger-5a-report challenger-5b challenger-5b-report shadow-package shadow shadow-report s5-simulate s5-commit s5-report s5-run s5-run-report test-design train

help:  ## List targets
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

install:  ## Install the package, dev tools and the Phase 5 model libraries (editable)
	$(PY) -m pip install -e ".[dev,models,serve]"

data:  ## Download and unzip the Kaggle data (accept the competition rules on kaggle.com first)
	@if [ -f $(RAW)/application_train.csv ]; then echo "$(RAW) already present"; else \
	  kaggle competitions download -c home-credit-default-risk -p data/ && \
	  $(PY) scripts/check_archive.py data/home-credit-default-risk.zip && \
	  unzip -q data/home-credit-default-risk.zip -d $(RAW); fi

$(INTERIM)/application_train.parquet: | $(RAW)/application_train.csv
	$(PY) -m credit_risk.data.interim $(RAW) $(INTERIM)

$(RAW)/application_train.csv:
	@echo "Raw data missing: run 'make data'"; exit 1

interim: $(INTERIM)/application_train.parquet  ## Raw CSV -> Parquet in data/interim (about 1 minute)

validate: $(INTERIM)/.validated  ## Check the data against rules and the recorded release (configs/data_contract.json)

# Runs once per change of the interim data or the contract; split and features refuse to build on data that fails.
$(INTERIM)/.validated: $(INTERIM)/application_train.parquet configs/data_contract.json configs/feature_availability.csv
	$(PY) -m credit_risk.data.validate
	@touch $@

leakage: interim  ## Rebuild the leakage table (configs/feature_availability.csv, reports/leakage_table.md)
	$(PY) -m credit_risk.data.availability

dictionary: interim  ## Data dictionary for all 218 columns (configs/data_dictionary.csv, reports/data_dictionary.md)
	$(PY) -m credit_risk.data.dictionary

dashboard: dictionary shapes  ## Aggregated datasets for the stakeholder dashboard (reports/dashboard/*.json)
	$(PY) scripts/dashboard_data.py

eda: interim  ## Re-execute the EDA notebook in place (figures go to reports/figures)
	$(PY) -m jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=900 $(NB)

checks:  ## Checks added by the Phase 2 manager review (also run in notebook section 10)
	$(PY) scripts/phase2_review_checks.py $(INTERIM)

preliminary:  ## Rough profit check on the main table (exploration, not a baseline)
	$(PY) scripts/preliminary_check.py $(RAW)

phase2: leakage dictionary eda checks  ## Everything behind the Phase 2 reports

split: validate  ## Build the person-grouped train/valid/test split; refuses to change a locked split (add ARGS=--relock)
	$(PY) -m credit_risk.data.split $(ARGS)

features: validate  ## Stage A/B/C feature tables and the audit table in data/processed (about 20 s)
	$(PY) -m credit_risk.features.build

shapes: split features  ## Shape and information value of every feature, training fold only
	$(PY) -m credit_risk.features.shapes

feature-dictionary:  ## What each of the 158 features means and how it is computed (reads committed configs; no data needed)
	$(PY) -m credit_risk.features.dictionary

select: feature-dictionary  ## Scorecard features per stage, training fold only (needs data/processed from make phase3)
	$(PY) -m credit_risk.features.select

phase3: validate split features shapes feature-dictionary  ## Everything behind the Phase 3 reports

baselines: select  ## Phase 4 baselines: approve everyone, external-score rule, WoE scorecards A/B/C (reports/baselines.md)
	$(PY) -m credit_risk.models.baselines

tune:  ## Phase 5: tune LightGBM by 5-fold CV inside the training fold (resumable; ~1 h on 2 cores) -> configs/gbm_params.json
	$(PY) -m credit_risk.models.tune $(ARGS)

experiments:  ## Phase 5: fit every candidate (resumable; ARGS="--time-budget 900" stops between steps), score on validation once -> reports/experiments.md
	$(PY) -m credit_risk.models.experiments $(ARGS)

phase5: tune experiments screen  ## Everything behind the Phase 5 reports

screen:  ## Phase 5: nine model families on a sample of the training fold, curves and tuning of the best three (~1 h on 2 cores) -> reports/screening.md
	$(PY) -m credit_risk.models.screen $(ARGS)

tune-boost:  ## Phase 6: tune XGBoost or CatBoost by 5-fold CV in the training fold (ARGS="--lib xgboost --time-budget 150"; resumable)
	$(PY) -m credit_risk.models.tune_boost $(ARGS)

fit-boost:  ## Phase 6: fit the XGBoost and CatBoost candidates, five seeds each (resumable; ARGS="--time-budget 150")
	$(PY) -m credit_risk.models.fit_boost $(ARGS)

oof:  ## Phase 6: out-of-fold training predictions of the four LightGBM candidates, checked against Phase 5 (D93)
	$(PY) -m credit_risk.models.oof $(ARGS)

train: interim phase3 experiments fit-boost oof  ## Every candidate the chosen model was picked from, with the committed tuned settings (hours on 2 cores; each step resumable). Then make evaluate
	@echo "train: done; next make evaluate (reports/evaluation.md)"

evaluate:  ## Phase 6: calibration, the D73 choice of eight candidates, reason codes, audit -> reports/evaluation.md (ARGS="--rehearse" for a training-only dry run)
	$(PY) -m credit_risk.evaluate.phase6 $(ARGS)

policy:  ## Phase 7: E1-E4, E6, E7 and the D53 rule on out-of-fold predictions -> reports/decision_policy.md (ADR 0012; resumable, ARGS="--time-budget 150")
	$(PY) -m credit_risk.policy.run $(ARGS)

policy-test:  ## Phase 7: E5, the ONE look at the test fold (refuses without a frozen policy, with uncommitted changes, or a second time; ARGS=--rehearse: dry run on training data)
	$(PY) -m credit_risk.policy.final $(ARGS)

bundle:  ## Phase 8: export the release bundle (native model, frozen policy, reasons, schema, hashes) -> data/models/phase8/bundle (ADR 0013, D133)
	$(PY) -m credit_risk.serve.bundle $(ARGS)

serve-parity:  ## Phase 8: release gate on training + validation (features, PD, decisions, reasons) -> reports/serving_parity.md (D135, D150; resumable, ARGS="--time-budget 150")
	$(PY) -m credit_risk.serve.parity $(ARGS)

serve-latency:  ## Phase 8: in-process latency, 1,000 validation applicants one at a time -> reports/serving_latency.md (D139, D149)
	$(PY) -m credit_risk.serve.latency $(ARGS)

serve-limits:  ## Phase 8: request size limits from the training fold -> configs/serving_limits.json (D148)
	$(PY) -m credit_risk.serve.limits $(ARGS)

serve:  ## Phase 8: run the API locally (needs CREDIT_RISK_API_KEY; ARGS="--port 8000")
	$(PY) -m credit_risk.serve.api $(ARGS)

serve-check:  ## Phase 8: 2,000 validation applicants through the API against the Phase 7 reference -> reports/api_check.md (D135; ARGS="--url http://host:port" for a running service)
	$(PY) -m credit_risk.serve.api_check $(ARGS)

score-batch:  ## Phase 8: score a folder of Kaggle-schema tables offline (default: application_test) -> reports/batch_<label>.md (D140)
	$(PY) -m credit_risk.serve.batch $(ARGS)

register:  ## Phase 8: register the release bundle in MLflow (credit-risk-system, alias production); ARGS=--check verifies it byte for byte -> reports/registry.md (D141, D152; on the Mac)
	$(PY) -m credit_risk.serve.register $(ARGS)

serve-load:  ## Phase 8: latency under concurrent load against a running service -> reports/load_<label>.md (D149; ARGS="--url ... --label ... --server ...")
	$(PY) -m credit_risk.serve.load $(ARGS)

officer-env:  ## Phase 8 step 7: the loan-officer page's own environment, .venv-officer (the lock plus Streamlit, D144)
	uv venv .venv-officer --python 3.10
	uv pip install --python .venv-officer/bin/python -r requirements-lock.txt -r requirements-officer.txt
	uv pip install --python .venv-officer/bin/python -e . --no-deps

officer:  ## Phase 8 step 7: the loan-officer page against a running service (CREDIT_RISK_URL, default :8000; key from CREDIT_RISK_API_KEY)
	PYTHONPATH=src .venv-officer/bin/python -m streamlit run app/officer.py --server.address 127.0.0.1 --browser.gatherUsageStats false

image-bundle:  ## Phase 8: the registry's production version into build/bundle, verified (D141; on the Mac)
	$(PY) -m credit_risk.serve.register --download build/bundle

image: image-bundle  ## Phase 8: build the service image for this machine's architecture, tagged with the bundle id (D142)
	id=$$($(BUNDLE_ID)); docker build -t $(IMAGE):$$id -t $(IMAGE):latest .

image-amd64: image-bundle  ## Phase 8: the same image for linux/amd64, tagged <bundle id>-amd64 (D153; needs docker buildx)
	id=$$($(BUNDLE_ID)); docker buildx build --platform linux/amd64 --load -t $(IMAGE):$$id-amd64 .

monitor-halves:  ## Phase 9: validation halves A and B over persons -> data/models/phase9/halves.parquet, configs/monitor_halves.json (ADR 0014, D176)
	$(PY) -m credit_risk.monitor.halves $(ARGS)

monitor-reference:  ## Phase 9: half A through the API into a log, then the reference profile -> configs/monitoring_reference.json, reports/monitoring_reference.md (D179, D180; resumable, ARGS="--time-budget 150")
	$(PY) -m credit_risk.monitor.reference $(ARGS)

monitor:  ## Phase 9: M1-M9 statistics of a decision log and its alerts -> data/models/phase9/<name>/ (ADR 0014 steps 3-6c; ARGS="--log ... --name ... [--outcomes scenario] [--config v1|v2]")
	$(PY) -m credit_risk.monitor.run $(ARGS)

monitor-replay:  ## Phase 9: a scenario through the service, then simulated reviewers (ADR 0014 step 5; SCENARIO=smoke, ARGS="--time-budget 150")
	$(PY) -m credit_risk.monitor.replay $(SCENARIO) $(ARGS)

monitor-report:  ## Phase 9: one scenario's report from its stored log and monitor outputs (ADR 0014 step 6; SCENARIO=S0; ARGS="--version v2" for the second reading, D234)
	$(PY) -m credit_risk.monitor.report $(SCENARIO) $(ARGS)

monitor-thresholds:  ## Phase 9: null distributions on half A, thresholds, validation -> configs/monitoring.yaml, reports/monitoring_thresholds.md (ADR 0014 step 4; resumable, ARGS="--time-budget 150"; about 25 minutes)
	$(PY) -m credit_risk.monitor.thresholds $(ARGS)

monitor-container-check:  ## Phase 9 step 8b: the container runs against step 6 -> reports/monitoring_container.md (ADR 0014, D257; per scenario first: scripts/phase9_container_run.sh)
	$(PY) -m credit_risk.monitor.container report $(ARGS)

monitor-thresholds-v2:  ## Phase 9: three-level nulls on half A, thresholds v2 -> configs/monitoring_v2.yaml, reports/monitoring_thresholds_v2.md (ADR 0014 step 6c, D232; resumable, ARGS="--worker 0 --workers 4 --time-budget 150"; about 21 minutes of compute)
	$(PY) -m credit_risk.monitor.thresholds_v2 $(ARGS)

outcomes-simulate:  ## Phase 10: the events a stored scenario's outcome draw implies -> <out>/events.parquet (ADR 0015 D282; ARGS="--log ... --out ... [--schedule slow]")
	$(PY) -m credit_risk.monitor.feed simulate $(ARGS)

outcomes-ingest:  ## Phase 10: check an outcome feed against a decision log -> <out>/outcomes.parquet, refused.parquet, feed.json (ADR 0015 D282; ARGS="--log ... --events ... --out ... [--mode live]"); then make monitor ARGS="... --outcomes feed --feed <out>"
	$(PY) -m credit_risk.monitor.feed ingest $(ARGS)

outcome-feed-report:  ## Phase 10: R2.1, M7-M9 through the feed against the stored Phase 9 v2 outputs -> reports/outcome_feed.md (ADR 0015 D289)
	$(PY) -m credit_risk.monitor.feed report $(ARGS)

feed-health-config:  ## Phase 10: F1's limit (half A's BUR_NO_RECORD share + 5 points) -> configs/feed_health.yaml (ADR 0015 D283)
	$(PY) -m credit_risk.monitor.feedcheck config

feed-upstream:  ## Phase 10: a stored scenario's simulated upstream count of applications with bureau records (ARGS="--scenario-dir data/models/phase9/S3 --out ...csv")
	$(PY) -m credit_risk.monitor.feedcheck upstream $(ARGS)

feed-check:  ## Phase 10: feed health from a decision log: F1 share limit, F2 shortfall against the upstream count (ADR 0015 D283; ARGS="--log ... [--upstream ...] [--mode live --live-log] [--out ...]")
	$(PY) -m credit_risk.monitor.feedcheck check $(ARGS)

redecide:  ## Phase 10: rescore logged decisions with full records, old and new side by side; contacts nobody, changes no logged decision (ADR 0015 D283, D255; ARGS="--log ... --ids ... --records data/interim --out ...")
	$(PY) -m credit_risk.serve.redecide $(ARGS)

feed-loss-report:  ## Phase 10: R3.2-R3.4 on the stored S0 and S3 runs -> reports/feed_loss.md (ADR 0015 D289; about a minute)
	$(PY) -m credit_risk.monitor.feedcheck report $(ARGS)

retrain:  ## Phase 10: fit, set the policy of, gate and export one candidate (ADR 0015 D284; ARGS="--config configs/retrain/champion.yaml --time-budget 150"; resumable)
	$(PY) -m credit_risk.models.retrain $(ARGS)

retrain-all:  ## Phase 10: the three step-4 candidates in turn (champion, shuffled, cap12); run again until all three report
	for c in champion shuffled cap12; do $(PY) -m credit_risk.models.retrain --config configs/retrain/$$c.yaml $(ARGS) || exit 1; done

retrain-registry-test:  ## Phase 10: R4.3, promotion and rollback on a copy of the registry; the real one hashed before and after (Mac, MLflow)
	$(PY) -m credit_risk.models.registry_test $(ARGS)

retraining-report:  ## Phase 10: R4.1-R4.3 from the stored results -> reports/retraining.md (ADR 0015 D284)
	$(PY) -m credit_risk.models.retrain_report $(ARGS)

challenger-policy:  ## Phase 10 step 5a: the challenger's policy out of fold -> configs/challenger.yaml once; later runs must reproduce it (ADR 0015 D285; Mac)
	$(PY) -m credit_risk.models.challenger commit $(ARGS)

challenger-folds:  ## Phase 10 step 5a: refit the champion keeping its five CV fold models, for D292's diagnostic (D327; Mac, about 16 minutes, resumable)
	$(PY) -m credit_risk.models.retrain --config configs/retrain/champion_folds.yaml $(ARGS)

challenger-5a-report:  ## Phase 10 step 5a: the committed policy, R5.2's thin-file SD, the D202 diagnostic -> reports/challenger_5a.md
	$(PY) -m credit_risk.models.challenger report $(ARGS)

challenger-5b:  ## Phase 10 step 5b: the challenger read on validation ONCE (clean committed tree only; later runs must reproduce) -> reports/challenger_5b.md (ADR 0015 D335; Mac)
	$(PY) -m credit_risk.models.challenger_5b read

challenger-5b-report:  ## Phase 10 step 5b: rewrite reports/challenger_5b.md from the stored reading (refused before the read; must reproduce it)
	$(PY) -m credit_risk.models.challenger_5b report $(ARGS)

shadow-package:  ## Phase 10 step 6: the challenger's shadow package (XGBoost C, policy 1f5cf5e7, hashes) -> data/models/phase10/shadow/package (ADR 0015 D346; never served or registered)
	$(PY) -m credit_risk.models.shadow package

shadow:  ## Phase 10 step 6: shadow-score the challenger from the decision logs S0-S4, twice, logs hashed before and after (R6.1; ARGS="--log PATH" for one log)
	$(PY) -m credit_risk.models.shadow run $(ARGS)

shadow-report:  ## Phase 10 step 6: R6.1, S0 against the stored validation PDs, disagreement shares -> reports/shadow.md
	$(PY) -m credit_risk.models.shadow report $(ARGS)

s5-simulate:  ## Phase 10 step 7a: S5's strength search on half A, 2,000 three-level series x 21 strengths -> data/models/phase10/s5/ (ADR 0015 D287; resumable, ARGS="--time-budget 150")
	$(PY) -m credit_risk.monitor.s5 simulate $(ARGS)

s5-commit:  ## Phase 10 step 7a: configs/s5.yaml (strength, R7.1-R7.3) from the stored series, once (D355)
	$(PY) -m credit_risk.monitor.s5 commit

s5-report:  ## Phase 10 step 7a: reports/s5_strength.md from the stored series (recomputes the first chunk on this machine)
	$(PY) -m credit_risk.monitor.s5 report $(ARGS)

s5-run:  ## Phase 10 step 7b: S5 and S5-null on half B through the replay harness, ONCE (clean committed tree; later runs must reproduce) -> data/models/phase10/s5/ (ADR 0015 D363; Mac; resumable)
	$(PY) -m credit_risk.monitor.s5_run run

s5-run-report:  ## Phase 10 step 7b: R7.1-R7.3, the S2 and S5 contrast, M8's minimum re-read -> reports/s5.md
	$(PY) -m credit_risk.monitor.s5_run report $(ARGS)

test-design:  ## Phase 10 step 8a: the A/B designs and O2's holdouts, sized on validation; D290's verdict -> reports/test_design.md (ADR 0015 D373, D374)
	$(PY) -m credit_risk.models.test_design $(ARGS)

check-reports:  ## Regenerate a report in a temp folder and compare with the committed one (ARGS="baselines experiments evaluation decision_policy"; default experiments)
	$(PY) scripts/check_reports.py $(ARGS)

lock:  ## Rewrite requirements-lock.txt from the installed environment (run where the reported results were produced)
	$(PY) scripts/write_lock.py

verify:  ## Check data/processed against the fingerprints in configs/feature_manifest.json
	$(PY) -m credit_risk.features.build --check

test:  ## Unit tests (no data needed)
	$(PY) -m pytest

lint:  ## Static checks
	$(PY) -m ruff check src scripts tests app
