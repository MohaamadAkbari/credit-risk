"""Out-of-fold training predictions of the Phase 5 LightGBM candidates, for the calibration check (ADR 0009, D93).

Phase 5 kept each LightGBM candidate's number of trees and CV log-loss but not its out-of-fold predictions. This reruns
the same 5-fold person-grouped CV (same folds, settings, seed, monotone constraints) and checks that it reproduces the
stored CV log-loss and number of trees exactly before saving the predictions. Training fold only.

Output: data/models/phase6/oof_<id>.npy (one prediction per training-fold applicant, SK_ID_CURR order)
Usage: python -m credit_risk.models.oof [--candidates gbm_C,...] [--time-budget S]
"""
from __future__ import annotations

import argparse
import json
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.models import gbm
from credit_risk.models.experiments import _features
from credit_risk.models.training import MODELS, load_training_data

MODELS6 = Path("data/models/phase6")


def oof_path(cid: str, models: Path = MODELS6) -> Path:
    return Path(models) / f"oof_{cid}.npy"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidates", default=None)
    ap.add_argument("--time-budget", type=float, default=None)
    a = ap.parse_args(argv)
    p5 = yaml.safe_load(Path("configs/phase5.yaml").read_text())
    p6 = yaml.safe_load(Path("configs/phase6.yaml").read_text())
    ids = a.candidates.split(",") if a.candidates else p6["lightgbm_candidates"]
    data = load_training_data(p5["cv"])
    tuned = json.loads(Path("configs/gbm_params.json").read_text())["params"]
    shapes = pd.read_csv("configs/feature_shapes.csv").set_index("feature").monotone.to_dict()
    folds = gbm.fold_indices(data.cv_fold)
    start, longest = time.time(), 0.0
    for cid in ids:
        if oof_path(cid).exists():
            continue
        if a.time_budget is not None and time.time() - start + 1.2 * max(longest, 110) > a.time_budget:
            print("time budget reached; run again to continue")
            return
        with open(MODELS / f"{cid}.pkl", "rb") as fh:
            stored = pickle.load(fh)
        feats, mono = _features(p5["candidates"][cid], p5, data, shapes)
        t = time.time()
        lc = p5["lightgbm"]
        cv = gbm.cross_validate(gbm.params(lc, tuned, p5["seeds"][0], mono), data.train.X[feats], data.train.y, folds,
                                lc["max_rounds"], lc["early_stopping_rounds"])
        longest = max(longest, time.time() - t)
        if cv.rounds != stored["rounds"] or cv.logloss != stored["cv_logloss"]:
            raise RuntimeError(f"{cid}: CV does not reproduce Phase 5 ({cv.rounds} trees, {cv.logloss!r} against "
                               f"{stored['rounds']}, {stored['cv_logloss']!r})")
        oof_path(cid).parent.mkdir(parents=True, exist_ok=True)
        np.save(oof_path(cid), cv.oof)
        print(f"{cid}: reproduced Phase 5 exactly ({cv.rounds} trees, CV log-loss {cv.logloss:.6f}); "
              f"out-of-fold predictions saved, {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
