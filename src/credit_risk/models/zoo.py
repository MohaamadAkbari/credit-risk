"""Model families for the screening study (ADR 0008, D86), each with a training curve.

Every family has the same entry point:

    fit_family(name, params, Xf, yf, Xe, ye, seed, cfg, Xh=None, yh=None) -> Fitted

It fits on the fitting rows (Xf, yf), chooses the epoch / number of rounds / number of trees on the early-stopping
fold (Xe, ye) only, and returns a model frozen at that point, with its curve on the fitting rows, the early-stopping
fold and, when given, the hold-out (Xh, yh). The hold-out is only ever scored: no choice reads it. For the boosting
libraries the curve comes from a second, identical run to the chosen round plus the patience window, because their
own early stopping would otherwise look at every evaluation set.

Preprocessing is fitted on the fitting rows (D21): the boosting libraries take the features as they are; the others use
the D47 preprocessor (scaled for the linear models, SVMs and the MLP, unscaled for the random forest).
"""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from credit_risk.features.preprocess import make_preprocessor

FAMILIES = ("logreg_sgd", "linear_svm", "rbf_svm", "random_forest", "mlp", "lightgbm", "xgboost", "catboost")
UNIT = {"logreg_sgd": "epoch", "linear_svm": "epoch", "rbf_svm": "epoch", "mlp": "epoch", "random_forest": "trees",
        "lightgbm": "boosting round", "xgboost": "boosting round", "catboost": "boosting round"}
METRIC = {"linear_svm": "hinge loss", "rbf_svm": "hinge loss"}          # every other family: log-loss
EPS = 1e-6


def logloss(y, p) -> float:
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def hinge(y, f) -> float:
    s = 2 * np.asarray(y, dtype=float) - 1
    return float(np.mean(np.maximum(0, 1 - s * np.asarray(f, dtype=float))))


@dataclass
class Curve:
    unit: str
    metric: str
    x: list[int]                       # epoch / round / number of trees of each point
    fit: list[float]
    es: list[float]
    hold: list[float] = field(default_factory=list)
    best: int = 0                      # x of the chosen point


@dataclass
class Fitted:
    family: str
    params: dict
    curve: Curve
    predict: object                    # callable: DataFrame -> probability of default
    es_logloss: float                  # log-loss of the final model on the early-stopping fold
    seconds: float


# ---------------------------------------------------------------------------------------------------------- helpers
def _categoricals(X: pd.DataFrame) -> list[str]:
    return [c for c in X.columns if not pd.api.types.is_numeric_dtype(X[c])]


def _cat_frame(X: pd.DataFrame, cats: list[str]) -> pd.DataFrame:
    """CatBoost wants categories as strings without missing values."""
    X = X.copy()
    for c in cats:
        X[c] = X[c].astype(object).where(X[c].notna(), "MISSING").astype(str)
    return X


def _early_stop_loop(step, n_max: int, patience: int, score_es) -> tuple[int, list]:
    """Run step(i) for i = 1..n_max; stop when score_es() has not improved for `patience` steps. Returns the best step
    and the snapshots taken at each improvement (the caller keeps the best)."""
    best_i, best_v, snap = 0, np.inf, None
    for i in range(1, n_max + 1):
        step(i)
        v = score_es()
        if v < best_v - 1e-12:
            best_i, best_v, snap = i, v, step.snapshot()
        elif i - best_i >= patience:
            break
    return best_i, snap


# ------------------------------------------------------------------------------------------------- boosting libraries
def _lightgbm(params, Xf, yf, Xe, ye, seed, cfg, Xh, yh):
    import lightgbm as lgb
    b = cfg["boosting"]
    p = {"objective": "binary", "learning_rate": b["learning_rate"], "verbose": -1, "num_threads": cfg["threads"],
         "seed": seed, "deterministic": True, "force_row_wise": True, **params}
    dtr = lgb.Dataset(Xf, yf, free_raw_data=False)
    des = lgb.Dataset(Xe, ye, reference=dtr)
    m = lgb.train(p, dtr, b["max_rounds"], valid_sets=[des], callbacks=[lgb.early_stopping(b["patience"], verbose=False)])
    best = m.best_iteration or m.current_iteration()
    curve = Curve("boosting round", "log-loss", [], [], [], [], best)
    if Xh is not None:
        rec: dict = {}
        sets = [dtr, des, lgb.Dataset(Xh, yh, reference=dtr)]
        m = lgb.train(p, dtr, best + b["patience"], valid_sets=sets, valid_names=["fit", "es", "hold"],
                      callbacks=[lgb.record_evaluation(rec)])
        curve = Curve("boosting round", "log-loss", list(range(1, len(rec["es"]["binary_logloss"]) + 1)),
                      rec["fit"]["binary_logloss"], rec["es"]["binary_logloss"], rec["hold"]["binary_logloss"], best)
    return (lambda X: m.predict(X, num_iteration=best)), curve


def _xgboost(params, Xf, yf, Xe, ye, seed, cfg, Xh, yh):
    import xgboost as xgb
    b = cfg["boosting"]
    p = {"objective": "binary:logistic", "eval_metric": "logloss", "eta": b["learning_rate"], "tree_method": "hist",
         "nthread": cfg["threads"], "seed": seed, **params}
    dtr = xgb.DMatrix(Xf, yf, enable_categorical=True)
    des = xgb.DMatrix(Xe, ye, enable_categorical=True)
    m = xgb.train(p, dtr, b["max_rounds"], evals=[(des, "es")], early_stopping_rounds=b["patience"], verbose_eval=False)
    best = m.best_iteration + 1
    curve = Curve("boosting round", "log-loss", [], [], [], [], best)
    if Xh is not None:
        rec: dict = {}
        dh = xgb.DMatrix(Xh, yh, enable_categorical=True)
        m = xgb.train(p, dtr, best + b["patience"], evals=[(dtr, "fit"), (des, "es"), (dh, "hold")], evals_result=rec,
                      verbose_eval=False)
        curve = Curve("boosting round", "log-loss", list(range(1, len(rec["es"]["logloss"]) + 1)),
                      rec["fit"]["logloss"], rec["es"]["logloss"], rec["hold"]["logloss"], best)
    return (lambda X: m.predict(xgb.DMatrix(X, enable_categorical=True), iteration_range=(0, best))), curve


def _catboost(params, Xf, yf, Xe, ye, seed, cfg, Xh, yh):
    from catboost import CatBoostClassifier, Pool
    b = cfg["boosting"]
    cats = _categoricals(Xf)
    pool = lambda X, y=None: Pool(_cat_frame(X, cats), y, cat_features=cats)  # noqa: E731
    base = {"learning_rate": b["learning_rate"], "loss_function": "Logloss", "random_seed": seed,
            "thread_count": cfg["threads"], "verbose": False, "allow_writing_files": False, "use_best_model": False,
            **params}
    ptr, pes = pool(Xf, yf), pool(Xe, ye)
    m = CatBoostClassifier(iterations=b["max_rounds"], early_stopping_rounds=b["patience"], **base)
    m.fit(ptr, eval_set=pes)
    best = m.get_best_iteration() + 1
    curve = Curve("boosting round", "log-loss", [], [], [], [], best)
    if Xh is not None:
        m = CatBoostClassifier(iterations=best + b["patience"], **base)
        m.fit(ptr, eval_set=[pes, pool(Xh, yh)])
        r = m.get_evals_result()
        curve = Curve("boosting round", "log-loss", list(range(1, len(r["validation_0"]["Logloss"]) + 1)),
                      r["learn"]["Logloss"], r["validation_0"]["Logloss"], r["validation_1"]["Logloss"], best)
    return (lambda X: m.predict_proba(pool(X), ntree_end=best)[:, 1]), curve


# ---------------------------------------------------------------------------------------- scikit-learn, by the epoch
class _Step:
    """One epoch (or growth step) of an incremental model, with a snapshot of the model for the best epoch."""

    def __init__(self, fn, model_ref):
        self.fn, self.model_ref = fn, model_ref

    def __call__(self, i):
        self.fn(i)

    def snapshot(self):
        return copy.deepcopy(self.model_ref())


def _epochs(name, params, Xf, yf, Xe, ye, seed, cfg, Xh, yh):
    from sklearn.kernel_approximation import Nystroem
    from sklearn.linear_model import LogisticRegression, SGDClassifier
    from sklearn.neural_network import MLPClassifier

    pre = make_preprocessor(Xf, scale=True).fit(Xf)
    A, E = pre.transform(Xf), pre.transform(Xe)
    H = pre.transform(Xh) if Xh is not None else None
    if name == "rbf_svm":
        ny = Nystroem(kernel="rbf", gamma=params.get("gamma_scale", 1.0) / A.shape[1],
                      n_components=int(params.get("n_components", 1000)), random_state=seed).fit(A)
        A, E = ny.transform(A), ny.transform(E)
        H = ny.transform(H) if H is not None else None
    else:
        ny = None
    yf, ye = np.asarray(yf), np.asarray(ye)
    svm = name in ("linear_svm", "rbf_svm")
    if name == "mlp":
        ec = cfg["epochs"]["mlp"]
        model = MLPClassifier(hidden_layer_sizes=tuple(params.get("hidden_layer_sizes", [64])),
                              alpha=params.get("alpha", 0.01), learning_rate_init=params.get("learning_rate_init", 1e-3),
                              batch_size=int(params.get("batch_size", 512)), random_state=seed)
    else:
        ec = cfg["epochs"]["sgd"]
        model = SGDClassifier(loss="hinge" if svm else "log_loss", alpha=params.get("alpha", 1e-4),
                              learning_rate="optimal", random_state=seed)
    rng = np.random.default_rng(seed)
    score = (lambda M, y: hinge(y, model.decision_function(M))) if svm else \
        (lambda M, y: logloss(y, model.predict_proba(M)[:, 1]))
    curve = Curve("epoch", "hinge loss" if svm else "log-loss", [], [], [], [], 0)

    def one(i):
        if name == "mlp":
            model.partial_fit(A, yf, classes=[0, 1])                       # one epoch, shuffled inside
        else:
            order = rng.permutation(len(yf))
            model.partial_fit(A[order], yf[order], classes=[0, 1])
        curve.x.append(i)
        curve.fit.append(score(A, yf))
        curve.es.append(score(E, ye))
        if H is not None:
            curve.hold.append(score(H, yh))

    step = _Step(one, lambda: model)
    best, snap = _early_stop_loop(step, ec["max_epochs"], ec["patience"], lambda: curve.es[-1])
    curve.best = best
    if svm:   # Platt scaling on the fitting rows' decision values; the early-stopping fold stays an honest check
        platt = LogisticRegression().fit(snap.decision_function(A).reshape(-1, 1), yf)

        def prob(M):
            return platt.predict_proba(snap.decision_function(M).reshape(-1, 1))[:, 1]
    else:
        def prob(M):
            return snap.predict_proba(M)[:, 1]

    def predict(X):
        M = pre.transform(X)
        return prob(ny.transform(M) if ny is not None else M)
    return predict, curve


def _forest(params, Xf, yf, Xe, ye, seed, cfg, Xh, yh):
    from sklearn.ensemble import RandomForestClassifier
    fc = cfg["forest"]
    pre = make_preprocessor(Xf, scale=False).fit(Xf)
    A, E = pre.transform(Xf), pre.transform(Xe)
    H = pre.transform(Xh) if Xh is not None else None
    mf = params.get("max_features", "sqrt")
    model = RandomForestClassifier(n_estimators=0, warm_start=True, min_samples_leaf=int(params.get("min_samples_leaf", 20)),
                                   max_features=mf, n_jobs=cfg["threads"], random_state=seed)
    curve = Curve("trees", "log-loss", [], [], [], [], 0)
    best_v = np.inf
    for n in range(fc["step"], fc["max_trees"] + 1, fc["step"]):
        model.set_params(n_estimators=n)
        model.fit(A, np.asarray(yf))
        curve.x.append(n)
        curve.fit.append(logloss(yf, model.predict_proba(A)[:, 1]))
        curve.es.append(logloss(ye, model.predict_proba(E)[:, 1]))
        if H is not None:
            curve.hold.append(logloss(yh, model.predict_proba(H)[:, 1]))
        if curve.es[-1] < best_v - 1e-12:
            best_v, curve.best = curve.es[-1], n
    final = copy.deepcopy(model)
    final.estimators_ = final.estimators_[:curve.best]
    final.n_estimators = curve.best
    return (lambda X: final.predict_proba(pre.transform(X))[:, 1]), curve


# ------------------------------------------------------------------------------------------------------------- entry
def fit_family(name: str, params: dict, Xf, yf, Xe, ye, seed: int, cfg: dict, Xh=None, yh=None) -> Fitted:
    """Fit one family with `params` (its defaults merged by the caller) and return the frozen model and its curve."""
    if name not in FAMILIES:
        raise ValueError(f"family must be one of {FAMILIES}, not {name!r}")
    t = time.time()
    fn = {"lightgbm": _lightgbm, "xgboost": _xgboost, "catboost": _catboost, "random_forest": _forest}.get(name)
    if fn is not None:
        predict, curve = fn(params, Xf, yf, Xe, ye, seed, cfg, Xh, yh)
    else:
        predict, curve = _epochs(name, params, Xf, yf, Xe, ye, seed, cfg, Xh, yh)
    return Fitted(name, dict(params), curve, predict, logloss(ye, predict(Xe)), time.time() - t)
