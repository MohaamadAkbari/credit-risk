"""Data for Phase 5 (ADR 0007): the training fold with its cross-validation folds, and the validation fold.

The stage C table holds every feature of stages A and B with identical values, so it is loaded once and each candidate
selects its columns. Cross-validation folds come from `cv_folds` (person-grouped, stratified, seed 42); the person key
is read from the interim application table, or from a small parquet of SK_ID_CURR + PERSON_KEY when the interim data
is not at hand. The folds are cached next to the models, keyed by the locked training fold's fingerprint.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.data.io import load
from credit_risk.data.split import PERSON_KEY, cv_folds, load_split
from credit_risk.features.build import load_stage
from credit_risk.models.baselines import Fold
from credit_risk.paths import FEATURE_MANIFEST, INTERIM, PROCESSED, SPLIT_MANIFEST

MODELS = Path("data/models/phase5")


@dataclass
class TrainingData:
    train: Fold                 # training fold, rows in SK_ID_CURR order
    valid: Fold                 # validation fold, with the audit columns
    cv_fold: np.ndarray         # CV fold number per training row
    manifest: dict              # feature manifest
    fingerprints: dict          # feature table and split fingerprints, for tracking


def person_keys(interim: Path = INTERIM, path: Path | None = None) -> pd.DataFrame:
    """SK_ID_CURR and the person-key columns (read for grouping only; they never reach a feature table)."""
    if path is not None:
        return pd.read_parquet(path)[["SK_ID_CURR", *PERSON_KEY]]
    return load(interim, "application_train", ["SK_ID_CURR", *PERSON_KEY])


def training_cv_folds(split: pd.DataFrame, n_splits: int, seed: int, keys: pd.DataFrame,
                      cache_dir: Path | None = MODELS) -> pd.Series:
    """CV fold per training-fold SK_ID_CURR, cached by the training fold's fingerprint, n_splits and seed."""
    sha = json.loads(Path(SPLIT_MANIFEST).read_text())["folds"]["train"]["sha256_ids"][:12]
    cache = Path(cache_dir) / f"cv_folds_{sha}_{n_splits}_{seed}.parquet" if cache_dir is not None else None
    if cache is not None and cache.exists():
        return pd.read_parquet(cache)["cv_fold"]
    tr = split[split.fold == "train"]
    lab = pd.DataFrame({"SK_ID_CURR": tr.index.to_numpy(), "TARGET": tr.TARGET.to_numpy()}).merge(
        keys, on="SK_ID_CURR", how="left")
    folds = cv_folds(lab, n_splits=n_splits, seed=seed)
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        folds.to_frame().to_parquet(cache)
    return folds


def load_training_data(cv_cfg: dict, processed: Path = PROCESSED, keys_path: Path | None = None,
                       cache_dir: Path | None = MODELS) -> TrainingData:
    split = load_split(processed)
    X = load_stage("C", processed)
    audit = load_stage("audit", processed)
    manifest = json.loads(Path(FEATURE_MANIFEST).read_text())
    folds = training_cv_folds(split, cv_cfg["n_splits"], cv_cfg["seed"], person_keys(path=keys_path), cache_dir)
    tr = folds.index                                            # SK_ID_CURR order
    va = split.index[split.fold == "valid"]
    y = split.TARGET.astype(int)
    train = Fold(X.loc[tr], y.loc[tr].to_numpy(), X.loc[tr, "AMT_CREDIT"].to_numpy(dtype="float64"))
    valid = Fold(X.loc[va], y.loc[va].to_numpy(), X.loc[va, "AMT_CREDIT"].to_numpy(dtype="float64"), audit.loc[va])
    sm = json.loads(Path(SPLIT_MANIFEST).read_text())["folds"]
    fp = {"features_C_sha256": manifest["files"]["features_C"]["sha256"],
          "split_train_sha256": sm["train"]["sha256_ids"], "split_valid_sha256": sm["valid"]["sha256_ids"]}
    return TrainingData(train, valid, folds.to_numpy(), manifest, fp)
