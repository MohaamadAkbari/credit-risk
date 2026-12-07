"""Predictions and outcomes of one fold for the policy (ADR 0012, D111).

    oof    the training fold, in the CV order of Phase 5 / 6, with the model's OUT-OF-FOLD predictions (tuning)
    valid  the validation fold with the seed 42 model's predictions (confirmation of a frozen policy only)
    test   refused here; only `credit_risk.policy.final` may read it, once (D92, D111)

Each fold carries the principal (AMT_CREDIT), the loan term in months (credit / annuity, for E6), the audit columns
used to JUDGE a policy (thin file, age band, gender, product; never used to DECIDE, D112), and, when computed, the D53
flag: whether the applicant's largest SHAP group contribution is the hidden bureau group (D94, D116).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.data.split import load_split
from credit_risk.evaluate import reasons as rc
from credit_risk.features.build import load_stage
from credit_risk.models.training import MODELS, person_keys, training_cv_folds
from credit_risk.models.tune_boost import MODELS6, load_pickle

MODELS7 = Path("data/models/phase7")
P5 = Path("configs/phase5.yaml")
FOLDS = ("oof", "valid")


@dataclass
class PolicyData:
    fold: str
    ids: np.ndarray
    p: np.ndarray
    y: np.ndarray
    amount: np.ndarray
    term: np.ndarray
    thin: np.ndarray
    age_band: np.ndarray
    gender: np.ndarray
    product: np.ndarray
    flagged: np.ndarray | None = None
    extra: dict = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.y)


def model_file(cid: str) -> Path:
    for d in (MODELS6, MODELS):
        if (d / f"{cid}.pkl").exists():
            return d / f"{cid}.pkl"
    raise FileNotFoundError(f"no fitted {cid} in {MODELS6} or {MODELS}")


def model_record(cid: str) -> dict:
    r = load_pickle(model_file(cid))
    if r is None:
        raise FileNotFoundError(f"no fitted {cid} in {MODELS6} or {MODELS}")
    return r


def fold_ids(fold: str) -> pd.Index:
    """SK_ID_CURR of a fold in the order its predictions are stored."""
    if fold not in FOLDS:
        raise PermissionError(f"fold {fold!r} is not readable here: the test fold is read once, by `make policy-test` "
                              "(D92, D111)")
    split = load_split()
    if fold == "valid":
        return split.index[split.fold == "valid"]
    cv = yaml.safe_load(P5.read_text())["cv"]
    keys = person_keys(path=MODELS / "person_keys.parquet") if (MODELS / "person_keys.parquet").exists() else \
        person_keys()
    return training_cv_folds(split, cv["n_splits"], cv["seed"], keys).index


def load_fold(fold: str, cid: str = "cat_C", seed: int = 42, record: dict | None = None) -> PolicyData:
    ids = fold_ids(fold)
    r = record or model_record(cid)
    p = r["oof"] if fold == "oof" else r["valid_pred"][seed]
    if p is None or len(p) != len(ids):
        raise ValueError(f"{cid}: no {fold} predictions of the right length")
    split = load_split()
    X = load_stage("C")
    au = load_stage("audit").loc[ids]
    amt = X.loc[ids, "AMT_CREDIT"].to_numpy(dtype="float64")
    ann = X.loc[ids, "AMT_ANNUITY"].to_numpy(dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        term = amt / ann
    return PolicyData(fold, ids.to_numpy(), np.asarray(p, dtype="float64"),
                      split.loc[ids, "TARGET"].to_numpy(dtype=int), amt, term,
                      au.THIN_FILE.to_numpy(dtype=bool), au.AGE_BAND.to_numpy(dtype=object),
                      au.GENDER.to_numpy(dtype=object), au.CONTRACT_TYPE.to_numpy(dtype=object))


def d53_flags(d: PolicyData, record: dict, min_pd: float, reason_cfg: Path = Path("configs/reason_codes.yaml"),
              manifest: Path = Path("configs/feature_manifest.json"), cache: Path | None = None,
              budget=lambda: True) -> np.ndarray | None:
    """D116: True where the largest group contribution of the seed 42 model's exact SHAP values is the hidden bureau
    group (D94), for applicants with p >= min_pd (False below: they are never declined). Per-feature SHAP values are
    computed in chunks and cached as parquet keyed by SK_ID_CURR (grouped at read time, so a change of the reason
    groups needs no recomputation); the caller names the cache after the model file (D125). Returns None if the time
    budget ran out (run again to continue)."""
    import json
    cache = cache or MODELS7 / f"d53_shap_{d.fold}.parquet"
    gm = rc.GroupMap.from_config(yaml.safe_load(Path(reason_cfg).read_text()), json.loads(Path(manifest).read_text()))
    want = d.ids[d.p >= min_pd]
    parts = [pd.read_parquet(cache)] if cache.exists() else []
    have = set(parts[0].index) if parts else set()
    todo = np.array([i for i in want if i not in have])
    X = load_stage("C")
    if len(todo):
        model = record["model"]
        for start in range(0, len(todo), 5000):
            if not budget():
                return None
            rows = X.loc[todo[start:start + 5000]]
            parts.append(rc.contributions(model, rows).astype("float32"))
            cache.parent.mkdir(parents=True, exist_ok=True)
            parts = [pd.concat(parts)]
            parts[0].to_parquet(cache)
    C = parts[0]
    C = C[~C.index.duplicated()].reindex(want)
    G = rc.group_matrix(C, X.loc[want], gm)
    _, flagged = rc.decline_reasons(G, gm, k=4)
    return pd.Series(flagged, index=want).reindex(d.ids, fill_value=False).to_numpy(dtype=bool)
