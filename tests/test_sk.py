"""Phase 5 scikit-learn families (credit_risk.models.sk, D81) on small synthetic data."""
import pickle

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

from credit_risk.models import sk
from credit_risk.models.gbm import fold_indices

MLP = {"solver": "adam", "batch_size": 256, "learning_rate_init": 0.01, "max_iter": 60, "early_stopping": True,
       "validation_fraction": 0.1, "n_iter_no_change": 10}


def _data(n=3000, seed=0, noise_only=False):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame({"x1": rng.normal(size=n), "x2": rng.normal(size=n),
                      "cat": pd.Categorical(rng.choice(["a", "b", "c"], n))})
    X.loc[rng.random(n) < 0.1, "x2"] = np.nan                      # missing values are handled by the preprocessor
    logit = -2.0 + (0 if noise_only else 1.5 * X.x1 + 0.8 * (X.cat == "a"))
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    return X, y


def test_grid_is_every_combination_in_order():
    g = sk.grid({"a": [1, 2], "b": ["x", "y"]})
    assert g == [{"a": 1, "b": "x"}, {"a": 1, "b": "y"}, {"a": 2, "b": "x"}, {"a": 2, "b": "y"}]


def test_unknown_family_is_refused():
    X, _ = _data(50)
    with pytest.raises(ValueError):
        sk.make_pipeline("svm", X, {}, {}, 1)


def test_logreg_learns_signal_with_categories_and_missing_values():
    X, y = _data(4000, seed=1)
    m = sk.SKModel("logreg", ["x1", "x2", "cat"], {"max_iter": 500}, {"C": 1.0}, 1).fit(X, y)
    assert roc_auc_score(y, m.predict_proba(X)) > 0.75 and m.deterministic
    m2 = pickle.loads(pickle.dumps(m))
    assert np.allclose(m.predict_proba(X), m2.predict_proba(X))


def test_cross_validation_picks_lowest_logloss_and_is_honest():
    X, y = _data(3000, seed=2, noise_only=True)
    folds = fold_indices(np.arange(len(y)) % 5)
    cv = sk.cross_validate("logreg", {"max_iter": 500}, sk.grid({"C": [0.001, 1.0]}), X, y, folds, 1)
    assert len(cv.table) == 2 and cv.logloss == min(r["logloss"] for r in cv.table)
    assert cv.params == min(cv.table, key=lambda r: r["logloss"])["params"]
    assert np.isfinite(cv.oof).all() and abs(roc_auc_score(y, cv.oof) - 0.5) < 0.06   # no signal leaks into OOF


def test_mlp_seed_changes_the_model():
    X, y = _data(3000, seed=3)
    p = {"hidden_layer_sizes": [8], "alpha": 0.001}
    a = sk.SKModel("mlp", ["x1", "x2", "cat"], MLP, p, 1).fit(X, y).predict_proba(X)
    b = sk.SKModel("mlp", ["x1", "x2", "cat"], MLP, p, 2).fit(X, y).predict_proba(X)
    c = sk.SKModel("mlp", ["x1", "x2", "cat"], MLP, p, 1).fit(X, y).predict_proba(X)
    assert not np.allclose(a, b) and np.allclose(a, c)
    assert roc_auc_score(y, a) > 0.7
