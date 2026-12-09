"""LightGBM candidates for Phase 5 (ADR 0007, D76-D78).

Everything here is fitted on the TRAINING fold. Cross-validation runs inside it, on the person-grouped folds of
`credit_risk.data.split.cv_folds` (D70 as amended): the number of trees is chosen by early stopping on the mean curve
of the five folds, and the out-of-fold predictions give training-fold-only estimates of ranking and profit. The final
model is refitted on the whole training fold with that number of trees. No class weights or resampling (D78): the
predicted probabilities are compared with a break-even probability (D10), so they must stay probabilities.

    candidate_features  -> the columns a candidate may use (stage blocks, minus the age proxies for "reduced", D74)
    monotone_vector     -> +1 / -1 / 0 per feature from the training-fold shapes (D57); categorical features get 0
    params              -> fixed settings + tuned settings + seed (+ monotone constraints)
    cross_validate      -> number of trees, mean CV log-loss and out-of-fold predictions
    GBM                 -> a fitted candidate: predict_proba(X) on a feature table, gain importance
    suggest             -> one Optuna draw from the search space of configs/phase5.yaml
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

VARIANTS = ("full", "reduced")


def _lgb():
    import lightgbm as lgb  # imported lazily: the rest of the package does not need it

    return lgb


# -------------------------------------------------------------------------------------------------------- features
def stage_features(stage: str, manifest: dict) -> list[str]:
    """Every feature of a stage, in manifest order (stage C holds all of A and B)."""
    return [f for b in manifest["stages"][stage]["blocks"] for f in manifest["blocks"][b]["features"]]


def candidate_features(stage: str, variant: str, manifest: dict, drop: list[str]) -> list[str]:
    """The features of a stage; the reduced-proxy variant drops the D74 age proxies."""
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}, not {variant!r}")
    feats = stage_features(stage, manifest)
    if variant == "reduced":
        missing = set(drop) - set(stage_features("C", manifest))
        if missing:
            raise ValueError(f"proxies to drop are not features: {sorted(missing)}")
        feats = [f for f in feats if f not in set(drop)]
    return feats


def monotone_vector(features: list[str], X: pd.DataFrame, shapes: dict[str, int]) -> list[int]:
    """LightGBM monotone constraints: +1 when the default rate rises steadily with the feature, -1 when it falls, 0
    otherwise (D57); categorical features cannot be constrained. Predictions are probabilities of default, so the
    shape's sign is the constraint's sign."""
    out = []
    for f in features:
        s = int(shapes.get(f, 0) or 0)
        out.append(s if pd.api.types.is_numeric_dtype(X[f]) and s in (-1, 1) else 0)
    return out


def fold_indices(cv_fold: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """(train rows, held-out rows) per CV fold, as positions."""
    cv_fold = np.asarray(cv_fold)
    return [(np.flatnonzero(cv_fold != k), np.flatnonzero(cv_fold == k)) for k in sorted(np.unique(cv_fold))]


# ---------------------------------------------------------------------------------------------------------- params
def params(lgb_cfg: dict, tuned: dict, seed: int, monotone: list[int] | None = None) -> dict:
    """LightGBM settings of one fit. The seed drives row and feature sampling (D79 seed-variance check)."""
    p = {**lgb_cfg["fixed"], **tuned, "seed": int(seed)}
    if monotone is not None and any(monotone):
        p["monotone_constraints"] = list(monotone)
        p["monotone_constraints_method"] = lgb_cfg.get("monotone_constraints_method", "basic")
    return p


def suggest(trial, space: dict) -> dict:
    """One draw from the search space: {name: [low, high]} or {name: [low, high, "log"]}; integer bounds give an
    integer setting."""
    out = {}
    for name, spec in space.items():
        lo, hi, *rest = spec
        log = bool(rest) and rest[0] == "log"
        if isinstance(lo, int) and isinstance(hi, int) and not isinstance(lo, bool):
            out[name] = trial.suggest_int(name, lo, hi, log=log)
        else:
            out[name] = trial.suggest_float(name, float(lo), float(hi), log=log)
    return out


# ------------------------------------------------------------------------------------------------------------- CV
@dataclass
class CVResult:
    rounds: int              # trees chosen by early stopping on the mean CV log-loss
    logloss: float           # mean CV log-loss at that number of trees
    oof: np.ndarray          # out-of-fold predicted probability of default, one per training row
    fold_logloss: list[float] = field(default_factory=list)
    seconds: float = 0.0


def cross_validate(p: dict, X: pd.DataFrame, y: np.ndarray, folds: list, max_rounds: int,
                   early_stopping: int | None) -> CVResult:
    """lgb.cv on the given folds. Every out-of-fold prediction comes from the fold model that did not see that row.
    With early stopping, the number of trees is the best of the mean curve; without it, max_rounds."""
    lgb = _lgb()
    t = time.time()
    ds = lgb.Dataset(X, np.asarray(y), free_raw_data=False)
    r = lgb.cv(p, ds, num_boost_round=max_rounds, folds=folds,
               callbacks=[lgb.early_stopping(early_stopping, verbose=False)] if early_stopping else [],
               return_cvbooster=True)
    key = next(k for k in r if k.endswith("binary_logloss-mean"))
    rounds = len(r[key])
    oof = np.full(len(X), np.nan)
    fold_ll = []
    yy = np.asarray(y, dtype=float)
    for booster, (_, held) in zip(r["cvbooster"].boosters, folds, strict=True):
        p_hat = booster.predict(X.iloc[held], num_iteration=rounds)
        oof[held] = p_hat
        q = np.clip(p_hat, 1e-15, 1 - 1e-15)
        fold_ll.append(float(-np.mean(yy[held] * np.log(q) + (1 - yy[held]) * np.log(1 - q))))
    return CVResult(rounds, float(r[key][-1]), oof, fold_ll, time.time() - t)


# ---------------------------------------------------------------------------------------------------------- model
@dataclass
class GBM:
    """A LightGBM candidate refitted on the whole training fold. Pickles with its booster."""
    features: list[str]
    params: dict
    rounds: int
    booster: object = None

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> "GBM":
        lgb = _lgb()
        self.booster = lgb.train(self.params, lgb.Dataset(X[self.features], np.asarray(y)),
                                 num_boost_round=self.rounds)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """Predicted probability of default for each row."""
        return self.booster.predict(X[self.features], num_iteration=self.rounds)

    def importance(self) -> pd.Series:
        """Share of the total split gain per feature, largest first."""
        g = pd.Series(self.booster.feature_importance("gain"), index=self.booster.feature_name(), dtype=float)
        return (g / g.sum()).sort_values(ascending=False)
