"""Phase 5 LightGBM building blocks (credit_risk.models.gbm) on small synthetic data."""
import pickle

import numpy as np
import pandas as pd
import pytest
from _require import require  # noqa: E402

lgb = require("lightgbm")

from credit_risk.models import gbm  # noqa: E402

MANIFEST = {"stages": {"A": {"blocks": ["app"]}, "C": {"blocks": ["app", "bur"]}},
            "blocks": {"app": {"features": ["x1", "x2", "DAYS_EMPLOYED", "cat"]}, "bur": {"features": ["b1"]}}}
LGB = {"fixed": {"objective": "binary", "learning_rate": 0.1, "verbose": -1, "num_threads": 1, "deterministic": True,
                 "force_row_wise": True, "bagging_freq": 1, "bagging_fraction": 0.8, "feature_fraction": 0.8},
       "monotone_constraints_method": "intermediate"}


def _data(n=4000, seed=0, noise_only=False):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame({"x1": rng.normal(size=n), "x2": rng.normal(size=n), "DAYS_EMPLOYED": rng.normal(size=n),
                      "cat": pd.Categorical(rng.choice(["a", "b", "c"], n)), "b1": rng.normal(size=n)})
    logit = -2.5 + (0 if noise_only else 1.2 * X.x1 - 0.8 * X.x2)
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    return X, y


def test_candidate_features_by_stage_and_variant():
    assert gbm.candidate_features("A", "full", MANIFEST, []) == ["x1", "x2", "DAYS_EMPLOYED", "cat"]
    assert gbm.candidate_features("C", "reduced", MANIFEST, ["DAYS_EMPLOYED"]) == ["x1", "x2", "cat", "b1"]
    with pytest.raises(ValueError):
        gbm.candidate_features("A", "small", MANIFEST, [])
    with pytest.raises(ValueError):                       # a misspelt proxy must not pass silently
        gbm.candidate_features("A", "reduced", MANIFEST, ["DAYS_EMPLOYD"])


def test_monotone_vector_skips_categorical_and_irregular():
    X, _ = _data(100)
    v = gbm.monotone_vector(["x1", "x2", "cat", "b1"], X, {"x1": 1, "x2": -1, "cat": 1, "b1": 0})
    assert v == [1, -1, 0, 0]


def test_params_add_constraints_only_when_any():
    p = gbm.params(LGB, {"num_leaves": 7}, 5, [0, 0])
    assert p["seed"] == 5 and p["num_leaves"] == 7 and "monotone_constraints" not in p
    p = gbm.params(LGB, {}, 5, [1, 0])
    assert p["monotone_constraints"] == [1, 0] and p["monotone_constraints_method"] == "intermediate"


def test_fold_indices_partition_rows():
    f = np.array([0, 1, 2, 0, 1, 2, 2])
    parts = gbm.fold_indices(f)
    assert len(parts) == 3
    held = np.sort(np.concatenate([h for _, h in parts]))
    assert (held == np.arange(len(f))).all()
    for tr, h in parts:
        assert not set(tr) & set(h)


def test_suggest_reads_the_search_space():
    optuna = require("optuna")
    space = {"num_leaves": [8, 128, "log"], "feature_fraction": [0.2, 1.0]}
    out = gbm.suggest(optuna.trial.FixedTrial({"num_leaves": 16, "feature_fraction": 0.5}), space)
    assert out == {"num_leaves": 16, "feature_fraction": 0.5}


def test_cross_validation_out_of_fold_is_honest():
    """On pure noise the out-of-fold predictions must carry no signal, while in-sample predictions overfit."""
    from sklearn.metrics import roc_auc_score
    X, y = _data(3000, seed=1, noise_only=True)
    folds = gbm.fold_indices(np.arange(len(y)) % 5)
    p = gbm.params(LGB, {"num_leaves": 63, "min_child_samples": 5}, 1)
    cv = gbm.cross_validate(p, X, y, folds, max_rounds=60, early_stopping=None)
    assert cv.rounds == 60 and np.isfinite(cv.oof).all() and len(cv.fold_logloss) == 5
    assert abs(roc_auc_score(y, cv.oof) - 0.5) < 0.06
    fitted = gbm.GBM(list(X.columns), p, 60).fit(X, y)
    assert roc_auc_score(y, fitted.predict_proba(X)) > 0.8


def test_cross_validation_finds_signal_and_stops_early():
    X, y = _data(4000, seed=2)
    cv = gbm.cross_validate(gbm.params(LGB, {"num_leaves": 7}, 2), X, y, gbm.fold_indices(np.arange(len(y)) % 5),
                            max_rounds=2000, early_stopping=20)
    assert cv.rounds < 2000
    assert cv.logloss == pytest.approx(np.mean(cv.fold_logloss), abs=2e-3)


def test_gbm_pickles_and_respects_monotone_constraints():
    X, y = _data(4000, seed=3)
    feats = ["x1", "x2", "cat"]
    m = gbm.GBM(feats, gbm.params(LGB, {"num_leaves": 15}, 3, [1, -1, 0]), 80).fit(X, y)
    m2 = pickle.loads(pickle.dumps(m))
    assert np.allclose(m.predict_proba(X), m2.predict_proba(X))
    grid = pd.DataFrame({"x1": np.linspace(-3, 3, 50), "x2": 0.0, "cat": pd.Categorical(["a"] * 50, ["a", "b", "c"])})
    assert (np.diff(m.predict_proba(grid)) >= -1e-12).all()          # risk never falls as x1 rises
    imp = m.importance()
    assert imp.sum() == pytest.approx(1.0) and imp.index[0] == "x1"
