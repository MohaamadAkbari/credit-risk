"""Screening families (credit_risk.models.zoo, ADR 0008) on small synthetic data: every family learns, records a
curve, stops on the early-stopping fold, and never reads the hold-out labels."""
import numpy as np
import pandas as pd
import pytest
from _require import require

for lib in ("lightgbm", "xgboost", "catboost"):
    require(lib)

from credit_risk.models import zoo  # noqa: E402

CFG = {"threads": 1, "boosting": {"learning_rate": 0.2, "max_rounds": 60, "patience": 5},
       "epochs": {"sgd": {"max_epochs": 8, "patience": 3}, "mlp": {"max_epochs": 8, "patience": 3}},
       "forest": {"max_trees": 50, "step": 25}}
PARAMS = {"logreg_sgd": {}, "linear_svm": {}, "rbf_svm": {"n_components": 40}, "random_forest": {"min_samples_leaf": 10},
          "mlp": {"hidden_layer_sizes": [8], "learning_rate_init": 0.01, "batch_size": 128},
          "lightgbm": {"num_leaves": 7}, "xgboost": {"max_depth": 3}, "catboost": {"depth": 3}}


def _data(n, seed):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame({"x1": rng.normal(size=n), "x2": rng.normal(size=n),
                      "cat": pd.Categorical(rng.choice(["a", "b", "c"], n), categories=["a", "b", "c"])})
    X.loc[rng.random(n) < 0.1, "x2"] = np.nan
    y = (rng.random(n) < 1 / (1 + np.exp(-(-1.5 + 1.5 * X.x1 + 0.8 * (X.cat == "a"))))).astype(int).to_numpy()
    return X, y


@pytest.fixture(scope="module")
def parts():
    return _data(2000, 1), _data(800, 2), _data(800, 3)


@pytest.mark.parametrize("name", zoo.FAMILIES)
def test_family_learns_and_records_a_curve(name, parts):
    from sklearn.metrics import roc_auc_score
    (Xf, yf), (Xe, ye), (Xh, yh) = parts
    f = zoo.fit_family(name, PARAMS[name], Xf, yf, Xe, ye, 0, CFG, Xh, yh)
    c = f.curve
    assert len(c.x) == len(c.fit) == len(c.es) == len(c.hold) > 0 and c.best in c.x
    assert c.unit == zoo.UNIT[name] and c.metric == zoo.METRIC.get(name, "log-loss")
    assert c.es[c.x.index(c.best)] == pytest.approx(min(c.es), abs=1e-9)      # the chosen point is the best on es
    p = f.predict(Xh)
    assert p.shape == (len(yh),) and np.all((p >= 0) & (p <= 1))
    assert roc_auc_score(yh, p) > 0.7
    assert f.es_logloss == pytest.approx(zoo.logloss(ye, f.predict(Xe)))


@pytest.mark.parametrize("name", zoo.FAMILIES)
def test_holdout_labels_never_change_the_model(name, parts):
    (Xf, yf), (Xe, ye), (Xh, yh) = parts
    a = zoo.fit_family(name, PARAMS[name], Xf, yf, Xe, ye, 0, CFG, Xh, yh)
    b = zoo.fit_family(name, PARAMS[name], Xf, yf, Xe, ye, 0, CFG, Xh, 1 - yh)
    assert a.curve.best == b.curve.best and a.curve.es == pytest.approx(b.curve.es)
    assert np.allclose(a.predict(Xh), b.predict(Xh))
    assert a.curve.hold != pytest.approx(b.curve.hold)                         # the hold-out is scored, only scored


def test_boosting_curve_matches_the_stopped_model(parts):
    (Xf, yf), (Xe, ye), (Xh, yh) = parts
    f = zoo.fit_family("lightgbm", PARAMS["lightgbm"], Xf, yf, Xe, ye, 0, CFG, Xh, yh)
    i = f.curve.x.index(f.curve.best)
    assert f.curve.hold[i] == pytest.approx(zoo.logloss(yh, f.predict(Xh)), abs=1e-6)
    assert len(f.curve.x) == f.curve.best + CFG["boosting"]["patience"]        # chosen round + the patience window


def test_unknown_family_and_losses():
    with pytest.raises(ValueError):
        zoo.fit_family("knn", {}, None, None, None, None, 0, CFG)
    assert zoo.hinge([1, 0], [2.0, -2.0]) == 0.0 and zoo.hinge([1], [0.0]) == 1.0
    assert zoo.logloss([1, 0], [1.0, 0.0]) < 1e-5
