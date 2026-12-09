"""A synthetic release bundle for CI (ADR 0013, D142): the image can be built and smoke-tested without the real model,
which stays off GitHub (Kaggle rules, D152).

The real frozen policy, reason groups, feature manifest and input schema; a tiny CatBoost model trained on random
data over three real feature names. It passes every check the service makes at start-up (hashes, the pinned
policy, the feature columns), and its decisions mean nothing.

Usage: PYTHONPATH=src python scripts/synthetic_bundle.py build/bundle
"""
from __future__ import annotations

import pickle
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier

from credit_risk.models.boost import BoostModel
from credit_risk.serve import bundle as bd


def main(out: str) -> None:
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"AMT_CREDIT": rng.uniform(5e4, 1.5e6, 500), "EXT_SOURCE_2": rng.uniform(0, 1, 500),
                      "NAME_CONTRACT_TYPE": rng.choice(["Cash loans", "Revolving loans"], 500)})
    y = (rng.random(500) < 0.1 + 0.2 * (X.EXT_SOURCE_2 < 0.3)).astype(int)
    m = CatBoostClassifier(iterations=30, depth=3, random_seed=42, verbose=False, allow_writing_files=False)
    m.fit(X, y, cat_features=["NAME_CONTRACT_TYPE"])
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "cat_C.pkl"
        f.write_bytes(pickle.dumps({"id": "cat_C", "model": BoostModel("catboost", list(X.columns), {}, 30, 42, 30,
                                                                         pickle.dumps(m), 30, tag="synthetic")}))
        rec = bd.export(Path(out), model_file=f)
    print(f"synthetic bundle {rec['bundle_id']} in {out} (policy {rec['policy_fingerprint'][:8]}; not a real model)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/bundle")
