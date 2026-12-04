"""Phase 5 tuning loop (credit_risk.models.tune) on small synthetic data: draws do not depend on how the study is
split into sessions, an interrupted trial is not waited on, and the best record and trial table are complete."""
import numpy as np
import pytest
from _require import require
from test_baselines import _fold

require("lightgbm")
optuna = require("optuna")

from credit_risk.evaluate.profit import Economics  # noqa: E402
from credit_risk.models import tune  # noqa: E402
from credit_risk.models.training import TrainingData  # noqa: E402

MANIFEST = {"stages": {"C": {"blocks": ["app"]}},
            "blocks": {"app": {"features": ["EXT_SOURCE_MEAN", "CREDIT_TERM", "BUR_DEBT", "EDUCATION"]}}}
CFG = {"lightgbm": {"fixed": {"objective": "binary", "learning_rate": 0.2, "verbose": -1, "num_threads": 1,
                              "deterministic": True, "force_row_wise": True, "bagging_freq": 1},
                    "max_rounds": 40, "early_stopping_rounds": 5,
                    "search": {"num_leaves": [4, 16, "log"], "feature_fraction": [0.5, 1.0]},
                    "tuning": {"trials": 4, "startup_trials": 2, "seed": 7, "tune_on": "gbm_C"}},
       "candidates": {"gbm_C": {"stage": "C", "variant": "full"}}, "reduced_proxy_drop": []}


@pytest.fixture(scope="module")
def data():
    train = _fold(3_000, 5)
    return TrainingData(train, train, np.arange(len(train.y)) % 3, MANIFEST, {})


def _params(study):
    return [t.params for t in tune.complete(study)]


def test_split_sessions_draw_the_same_trials(data, tmp_path):
    econ = Economics(0.12, 0.60)
    whole = tune.run_study(CFG, data, f"sqlite:///{tmp_path}/a.db", econ=econ)
    tune.run_study(CFG, data, f"sqlite:///{tmp_path}/b.db", n_trials=2, econ=econ)
    split = tune.run_study(CFG, data, f"sqlite:///{tmp_path}/b.db", econ=econ)
    assert len(tune.complete(whole)) == 4 and _params(whole) == _params(split)
    assert [t.value for t in tune.complete(whole)] == [t.value for t in tune.complete(split)]


def test_interrupted_trial_is_marked_failed(data, tmp_path):
    storage = f"sqlite:///{tmp_path}/c.db"
    study = optuna.create_study(study_name="phase5_gbm_C", storage=storage, direction="minimize")
    study.ask()                                     # a trial left RUNNING, as when a session is cut off
    done = tune.run_study(CFG, data, storage, n_trials=1, econ=Economics(0.12, 0.60))
    states = [t.state for t in done.trials]
    assert optuna.trial.TrialState.RUNNING not in states and len(tune.complete(done)) == 1


def test_best_record_and_trial_table(data, tmp_path):
    study = tune.run_study(CFG, data, f"sqlite:///{tmp_path}/d.db", econ=Economics(0.12, 0.60))
    rec = tune.best_record(study, CFG)
    assert rec["trials"] == 4 and rec["seed"] == 7 and rec["params"] == study.best_params
    assert set(rec["params"]) == {"num_leaves", "feature_fraction"} and 0 < rec["rounds"] <= 40
    tab = tune.trials_table(study)
    assert len(tab) == 4 and {"cv_logloss", "cv_auc", "cv_lift", "rounds"} <= set(tab.columns)
    assert tab.cv_logloss.min() == pytest.approx(rec["cv_logloss"])
