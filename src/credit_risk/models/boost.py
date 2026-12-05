"""XGBoost and CatBoost candidates for Phase 6 (ADR 0009 D99; fitting protocol ADR 0010, D100).

Everything here is fitted on the TRAINING fold, under the Phase 5 protocol (D77, D79): the number of rounds is chosen by
early stopping on the mean curve of the five person-grouped CV folds, out-of-fold predictions give training-fold-only
estimates, and the final model is refitted on the whole training fold with that number of rounds.

A shell session here lasts at most three minutes, and one CatBoost CV takes far longer, so training must stop and
resume. The two libraries do it differently (D100):

- **XGBoost grows in chunks of `chunk` rounds.** Each chunk continues from the previous chunk's saved model with a seed
  derived from (seed, chunk number); the model is always reloaded from its bytes first. The chunks are part of the
  procedure: a run split over any number of sessions gives exactly the result of one run.
- **CatBoost resumes from its own snapshots**, which reproduce uninterrupted training bit for bit (checked on the
  training fold). Continuing CatBoost from a saved model instead costs about 0.0006 log-loss, so it is not used.
  Snapshots live in a temporary folder; if one is lost, the fold is retrained from the start to the same result.

The CV folds grow in lockstep, `step` rounds of one fold at a time, and the state is saved after every step. Early
stopping scans the mean curve round by round, as LightGBM's does, so the chosen number of rounds does not depend on the
step size.

    Lib / lib()        -> per-library adapter: dataset, grow a model to a number of rounds, predict, TreeSHAP
    chunk_seed         -> XGBoost: the seed of one chunk
    stop_round         -> (stopping round, best round) of a mean curve, or None while patience lasts
    CVState / cv_step  -> one resumable lockstep CV, and one step of it
    cv_result          -> number of rounds, CV log-loss and out-of-fold predictions of a finished CV
    BoostModel         -> a candidate refitted on the whole training fold (resumable)
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

LIBS = ("xgboost", "catboost")
SNAPSHOTS = Path(os.environ.get("CREDIT_RISK_SNAPSHOTS", Path(tempfile.gettempdir()) / "credit_risk_snapshots"))


def chunk_seed(seed: int, chunk: int) -> int:
    """Seed of chunk number `chunk` (0, 1, ...) of an XGBoost fit with `seed`: independent streams."""
    return int(np.random.SeedSequence([int(seed), int(chunk)]).generate_state(1, dtype=np.uint32)[0] & 0x7FFFFFFF)


def categoricals(X: pd.DataFrame) -> list[str]:
    return [c for c in X.columns if not pd.api.types.is_numeric_dtype(X[c])]


def cat_frame(X: pd.DataFrame, cats: list[str]) -> pd.DataFrame:
    """CatBoost wants categories as strings without missing values (as the screening, credit_risk.models.zoo)."""
    X = X.copy()
    for c in cats:
        X[c] = X[c].astype(object).where(X[c].notna(), "MISSING").astype(str)
    return X


def snapshot_path(*parts) -> str:
    """A snapshot file named after what it trains, so a different setting never resumes it."""
    h = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:20]
    return str(SNAPSHOTS / f"{h}.cbsnap")


def remove_snapshot(path: str | None) -> None:
    if path:
        for p in (Path(path), Path(path + ".info")):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists():
                p.unlink(missing_ok=True)


# ---------------------------------------------------------------------------------------------------------- adapters
class Lib:
    """What resumable training needs from a boosting library. Models travel as bytes."""
    name = ""

    def params(self, bcfg: dict, tuned: dict) -> dict:
        raise NotImplementedError

    def dataset(self, X: pd.DataFrame, y=None):
        raise NotImplementedError

    def grow(self, blob, curve: list, params: dict, dtrain, target: int, seed: int, chunk: int, deval=None,
             snapshot: str | None = None, deadline: float | None = None) -> tuple[bytes, list, int]:
        """Grow a model to `target` rounds (or until `deadline`, CatBoost only). Returns (model bytes, held-out log-loss
        of every round so far, rounds trained)."""
        raise NotImplementedError

    def predict(self, blob: bytes, X: pd.DataFrame, rounds: int) -> np.ndarray:
        raise NotImplementedError

    def contributions(self, blob: bytes, X: pd.DataFrame, rounds: int) -> np.ndarray:
        """Exact TreeSHAP values on the log-odds scale: one column per feature, then the expected value."""
        raise NotImplementedError

    def importance(self, blob: bytes, features: list[str]) -> pd.Series:
        raise NotImplementedError


class XGB(Lib):
    name = "xgboost"

    def params(self, bcfg, tuned):
        return {**bcfg["xgboost"]["fixed"], "eta": bcfg["learning_rate"], "nthread": bcfg["threads"], **tuned}

    def dataset(self, X, y=None):
        import xgboost as xgb
        return xgb.DMatrix(X, None if y is None else np.asarray(y), enable_categorical=True)

    def _booster(self, blob):
        import xgboost as xgb
        return None if blob is None else xgb.Booster(model_file=bytearray(blob))

    def grow(self, blob, curve, params, dtrain, target, seed, chunk, deval=None, snapshot=None, deadline=None):
        import xgboost as xgb
        done = 0 if blob is None else self._booster(blob).num_boosted_rounds()
        curve = list(curve)
        while done < target:                                    # chunk boundaries at multiples of `chunk`
            n = min(chunk - done % chunk, target - done)
            rec: dict = {}
            b = xgb.train({**params, "seed": chunk_seed(seed, done // chunk)}, dtrain, n,
                          evals=[(deval, "e")] if deval is not None else [], evals_result=rec,
                          xgb_model=self._booster(blob), verbose_eval=False)
            blob, done = bytes(b.save_raw("ubj")), done + n
            if deval is not None:
                curve += list(rec["e"]["logloss"])
        return blob, curve, done

    def predict(self, blob, X, rounds):
        return self._booster(blob).predict(self.dataset(X), iteration_range=(0, rounds)).astype("float64")

    def contributions(self, blob, X, rounds):
        return self._booster(blob).predict(self.dataset(X), pred_contribs=True, iteration_range=(0, rounds))

    def importance(self, blob, features):
        g = pd.Series(self._booster(blob).get_score(importance_type="total_gain"), dtype=float)
        g = g.reindex(features, fill_value=0.0)
        return (g / g.sum()).sort_values(ascending=False)


class _Deadline:
    def __init__(self, deadline):
        self.deadline = deadline

    def after_iteration(self, info) -> bool:
        return time.time() < self.deadline


class Cat(Lib):
    name = "catboost"

    def params(self, bcfg, tuned):
        return {**bcfg["catboost"]["fixed"], "learning_rate": bcfg["learning_rate"], "thread_count": bcfg["threads"],
                "verbose": False, "allow_writing_files": False, "use_best_model": False, **tuned}

    def dataset(self, X, y=None):
        from catboost import Pool
        cats = categoricals(X)
        return Pool(cat_frame(X, cats), None if y is None else np.asarray(y), cat_features=cats)

    def grow(self, blob, curve, params, dtrain, target, seed, chunk, deval=None, snapshot=None, deadline=None):
        from catboost import CatBoostClassifier
        if blob is not None and pickle.loads(blob).tree_count_ >= target:
            return blob, list(curve)[:target], target
        p = dict(params)
        if snapshot is not None:                    # resume where the last session stopped; exact (D100)
            Path(snapshot).parent.mkdir(parents=True, exist_ok=True)
            p.update(allow_writing_files=True, save_snapshot=True, snapshot_file=snapshot, snapshot_interval=20,
                     train_dir=snapshot + ".info")
        m = CatBoostClassifier(iterations=target, random_seed=seed, **p)
        m.fit(dtrain, eval_set=deval, callbacks=[_Deadline(deadline)] if deadline is not None else None)
        new = list(m.get_evals_result()["validation"]["Logloss"]) if deval is not None else []
        return pickle.dumps(m), new, int(m.tree_count_)

    def predict(self, blob, X, rounds):
        return pickle.loads(blob).predict_proba(self.dataset(X), ntree_end=rounds)[:, 1].astype("float64")

    def contributions(self, blob, X, rounds):
        m = pickle.loads(blob)
        if m.tree_count_ != rounds:
            m.shrink(rounds)
        return m.get_feature_importance(self.dataset(X), type="ShapValues")

    def importance(self, blob, features):
        m = pickle.loads(blob)
        g = pd.Series(m.get_feature_importance(), index=m.feature_names_, dtype=float).reindex(features, fill_value=0)
        return (g / g.sum()).sort_values(ascending=False)


def lib(name: str) -> Lib:
    if name not in LIBS:
        raise ValueError(f"library must be one of {LIBS}, not {name!r}")
    return XGB() if name == "xgboost" else Cat()


# ---------------------------------------------------------------------------------------------------- early stopping
def stop_round(mean_curve, patience: int, max_rounds: int) -> tuple[int, int] | None:
    """Scan the mean CV curve round by round, as LightGBM's early stopping does: stop at the first round that is
    `patience` rounds past the best so far (or at max_rounds). Returns (stopping round, best round), 1-based, or None
    if the curve is not long enough to decide yet."""
    best_i, best_v = 0, np.inf
    for i, v in enumerate(mean_curve, start=1):
        if v < best_v:
            best_i, best_v = i, v
        if i - best_i >= patience or i >= max_rounds:
            return i, best_i
    return None


# -------------------------------------------------------------------------------------------------------------- CV
@dataclass
class CVState:
    """A lockstep CV in progress. `models[k]` and `curves[k]` belong to fold k; all of it pickles."""
    lib: str
    params: dict
    seed: int
    chunk: int                                          # XGBoost chunk (part of the procedure)
    step: int                                           # rounds per lockstep step (scheduling only)
    patience: int
    max_rounds: int
    models: list = field(default_factory=list)          # bytes or None per fold
    curves: list = field(default_factory=list)          # held-out log-loss per round, per fold
    snapshots: list = field(default_factory=list)       # CatBoost snapshot file per fold
    seconds: float = 0.0
    rounds: int | None = None                           # best round once finished

    @classmethod
    def new(cls, lib_name: str, params: dict, seed: int, n_folds: int, bcfg: dict, tag: str = "") -> "CVState":
        snaps = [snapshot_path("cv", tag, lib_name, params, seed, k, n_folds) if lib_name == "catboost" else None
                 for k in range(n_folds)]
        return cls(lib_name, dict(params), int(seed), int(bcfg["chunk"]),
                   int(bcfg[lib_name].get("step", bcfg["chunk"])), int(bcfg["early_stopping_rounds"]),
                   int(bcfg["max_rounds"]), [None] * n_folds, [[] for _ in range(n_folds)], snaps)

    @property
    def done(self) -> bool:
        return self.rounds is not None

    def mean_curve(self) -> np.ndarray:
        n = min(len(c) for c in self.curves)
        return np.mean([c[:n] for c in self.curves], axis=0) if n else np.array([])

    def logloss(self) -> float:
        return float(self.mean_curve()[self.rounds - 1])

    def progress(self) -> int:
        return min(len(c) for c in self.curves)


def cv_step(state: CVState, X: pd.DataFrame, y: np.ndarray, folds: list, deadline: float | None = None) -> CVState:
    """Grow the fold with the shortest curve by one step (lowest fold number first) or until the deadline; when all
    folds are level, check early stopping. Rounds past the stopping round are never used."""
    if state.done:
        return state
    t = time.time()
    L = lib(state.lib)
    k = int(np.argmin([len(c) for c in state.curves]))
    n = len(state.curves[k])
    target = min(state.max_rounds, (n // state.step + 1) * state.step)
    fit_rows, held = folds[k]
    state.models[k], state.curves[k], _ = L.grow(
        state.models[k], state.curves[k], state.params, L.dataset(X.iloc[fit_rows], y[fit_rows]), target, state.seed,
        state.chunk, L.dataset(X.iloc[held], y[held]), state.snapshots[k], deadline)
    if len({len(c) for c in state.curves}) == 1:
        s = stop_round(state.mean_curve(), state.patience, state.max_rounds)
        if s is not None:
            state.rounds = s[1]
            for p in state.snapshots:
                remove_snapshot(p)
    state.seconds += time.time() - t
    return state


@dataclass
class CVOut:
    rounds: int
    logloss: float
    oof: np.ndarray
    fold_logloss: list[float]
    seconds: float


def cv_result(state: CVState, X: pd.DataFrame, y: np.ndarray, folds: list) -> CVOut:
    """Out-of-fold predictions at the chosen number of rounds; each row from the fold model that did not see it."""
    if not state.done:
        raise ValueError("the CV has not finished")
    L = lib(state.lib)
    oof = np.full(len(X), np.nan)
    yy = np.asarray(y, dtype=float)
    fl = []
    for blob, (_, held) in zip(state.models, folds, strict=True):
        p = L.predict(blob, X.iloc[held], state.rounds)
        oof[held] = p
        q = np.clip(p, 1e-15, 1 - 1e-15)
        fl.append(float(-np.mean(yy[held] * np.log(q) + (1 - yy[held]) * np.log(1 - q))))
    return CVOut(state.rounds, state.logloss(), oof, fl, state.seconds)


# ----------------------------------------------------------------------------------------------------------- model
@dataclass
class BoostModel:
    """A candidate refitted on the whole training fold with `rounds` rounds (D100). `fit_step` advances it one chunk
    (XGBoost) or until the deadline (CatBoost) and can be called across sessions; `fit` runs to the end."""
    lib: str
    features: list[str]
    params: dict
    rounds: int
    seed: int
    chunk: int
    blob: bytes | None = None
    done_rounds: int = 0
    tag: str = ""

    @property
    def fitted(self) -> bool:
        return self.done_rounds >= self.rounds

    @property
    def snapshot(self) -> str | None:
        return snapshot_path("fit", self.tag, self.lib, self.params, self.seed, self.features) \
            if self.lib == "catboost" else None

    def fit_step(self, X: pd.DataFrame, y: np.ndarray, dtrain=None, deadline: float | None = None) -> "BoostModel":
        if self.fitted:
            return self
        L = lib(self.lib)
        dtrain = dtrain if dtrain is not None else L.dataset(X[self.features], y)
        target = self.rounds if self.lib == "catboost" else min(self.rounds, (self.done_rounds // self.chunk + 1) * self.chunk)
        self.blob, _, self.done_rounds = L.grow(self.blob, [], self.params, dtrain, target, self.seed, self.chunk,
                                                snapshot=self.snapshot, deadline=deadline)
        if self.fitted:
            remove_snapshot(self.snapshot)
        return self

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> "BoostModel":
        d = lib(self.lib).dataset(X[self.features], y)
        while not self.fitted:
            self.fit_step(X, y, d)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """Predicted probability of default for each row."""
        return lib(self.lib).predict(self.blob, X[self.features], self.rounds)

    def contributions(self, X: pd.DataFrame) -> pd.DataFrame:
        """Exact TreeSHAP values (log-odds) per feature, plus `expected_value`; rows sum to the raw score."""
        c = lib(self.lib).contributions(self.blob, X[self.features], self.rounds)
        return pd.DataFrame(c, index=X.index, columns=[*self.features, "expected_value"])

    def importance(self) -> pd.Series:
        """Share of the total importance per feature (XGBoost: total gain; CatBoost: prediction-value change)."""
        return lib(self.lib).importance(self.blob, self.features)
