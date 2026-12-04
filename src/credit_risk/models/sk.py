"""scikit-learn candidates for Phase 5 (D81): logistic regression and a small neural network (MLP).

Both run on all features of their stage through the D47 preprocessor with scaling (caps at the training 0.1% / 99.9%
quantiles, median imputation with missing flags, one-hot with rare levels grouped), inside one Pipeline so that every
cross-validation fold refits the preprocessor on its own fitting rows (D21). Settings come from a small fixed grid,
chosen by mean 5-fold CV log-loss inside the training fold; no class weights (D78).

    grid           -> every combination of a {name: [values]} grid, in a fixed order
    make_pipeline  -> preprocessor + model for one setting and seed
    cross_validate -> CV log-loss of every setting, and the out-of-fold predictions of the best
    SKModel        -> a fitted candidate with predict_proba(X) on a feature table
"""
from __future__ import annotations

import itertools
import time
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline

from credit_risk.features.preprocess import make_preprocessor

FAMILIES = ("logreg", "mlp")


def grid(space: dict) -> list[dict]:
    """[{name: value}, ...] over every combination, names in the order given."""
    names = list(space)
    return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*(space[n] for n in names))]


def _model(family: str, fixed: dict, params: dict, seed: int):
    if family == "logreg":
        return LogisticRegression(**fixed, **params)                         # deterministic: no seed needed
    if family == "mlp":
        p = {**params, "hidden_layer_sizes": tuple(params["hidden_layer_sizes"])}
        return MLPClassifier(**fixed, **p, random_state=int(seed))
    raise ValueError(f"family must be one of {FAMILIES}, not {family!r}")


def make_pipeline(family: str, X: pd.DataFrame, fixed: dict, params: dict, seed: int) -> Pipeline:
    return Pipeline([("pre", make_preprocessor(X, scale=True)), ("model", _model(family, fixed, params, seed))])


def _fit(pipe: Pipeline, X: pd.DataFrame, y: np.ndarray) -> Pipeline:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)   # reported through the CV log-loss, not stderr
        return pipe.fit(X, np.asarray(y))


def _logloss(y: np.ndarray, p: np.ndarray) -> float:
    q = np.clip(p, 1e-15, 1 - 1e-15)
    return float(-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)))


@dataclass
class SKCVResult:
    params: dict                  # the chosen setting
    logloss: float                # its mean CV log-loss
    oof: np.ndarray               # its out-of-fold predictions
    fold_logloss: list[float]
    table: list[dict] = field(default_factory=list)   # every setting: params, mean and per-fold log-loss
    seconds: float = 0.0


def cross_validate(family: str, fixed: dict, settings: list[dict], X: pd.DataFrame, y: np.ndarray, folds: list,
                   seed: int) -> SKCVResult:
    """Mean CV log-loss of each setting; the lowest wins (ties: the first in grid order)."""
    t = time.time()
    y = np.asarray(y, dtype=float)
    best = None
    table = []
    for params in settings:
        oof = np.full(len(X), np.nan)
        fl = []
        for fit_rows, held in folds:
            pipe = _fit(make_pipeline(family, X, fixed, params, seed), X.iloc[fit_rows], y[fit_rows])
            oof[held] = pipe.predict_proba(X.iloc[held])[:, 1]
            fl.append(_logloss(y[held], oof[held]))
        row = {"params": params, "logloss": float(np.mean(fl)), "fold_logloss": fl}
        table.append(row)
        if best is None or row["logloss"] < best[0]["logloss"]:
            best = (row, oof)
    row, oof = best
    return SKCVResult(row["params"], row["logloss"], oof, row["fold_logloss"], table, time.time() - t)


@dataclass
class SKModel:
    """A scikit-learn candidate refitted on the whole training fold. Pickles with its pipeline."""
    family: str
    features: list[str]
    fixed: dict
    params: dict
    seed: int
    pipe: Pipeline | None = None

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> "SKModel":
        self.pipe = _fit(make_pipeline(self.family, X[self.features], self.fixed, self.params, self.seed),
                         X[self.features], y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """Predicted probability of default for each row."""
        return self.pipe.predict_proba(X[self.features])[:, 1]

    @property
    def deterministic(self) -> bool:
        return self.family == "logreg"
