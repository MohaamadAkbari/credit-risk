"""D104: does this machine reproduce the LightGBM and XGBoost fits that Phase 6 keeps from the Linux environment?

Four checks, each a refit from scratch compared with what is saved (training fold only, plus validation PREDICTIONS
compared with saved predictions; no label of the validation fold is read, so nothing is scored, D103):

    lgbm_cv    gbm_C's 5-fold CV (Phase 5): number of trees, CV log-loss, out-of-fold predictions      (~2 min)
    lgbm_refit gbm_C refitted with seed 42: validation predictions                                    (~30 s)
    xgb_cv     xgb_C's lockstep CV (Phase 6): number of rounds, CV log-loss, out-of-fold predictions  (~5 min)
    xgb_refit  xgb_C refitted with seed 42: validation predictions                                    (~1 min)

A check passes when the number of rounds is the same and no prediction moves by more than 1e-6 (D104's rule; the
report also says whether the predictions are bit-identical). If all pass, the Linux fits stand; if not, D104 says what
is refitted on this machine before `make evaluate`.

Output: reports/platform_check.md and .json
Usage: python scripts/check_platform.py [--checks lgbm_cv,lgbm_refit,xgb_cv,xgb_refit]
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.models import boost, gbm
from credit_risk.models.experiments import _features
from credit_risk.models.oof import oof_path
from credit_risk.models.training import MODELS, load_training_data
from credit_risk.models.tune_boost import MODELS6, load_pickle

TOL = 1e-6
CHECKS = ("lgbm_cv", "lgbm_refit", "xgb_cv", "xgb_refit")


def environment() -> dict:
    libs = ["numpy", "pandas", "scikit-learn", "lightgbm", "xgboost", "catboost", "optuna"]
    return {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
            **{p: metadata.version(p) for p in libs}}


def compare(new, old) -> dict:
    new, old = np.asarray(new, dtype="float64"), np.asarray(old, dtype="float64")
    return {"max_abs_diff": float(np.max(np.abs(new - old))), "bit_identical": bool(np.array_equal(new, old))}


def verdict(r: dict) -> dict:
    ok = r["max_abs_diff"] <= TOL and r.get("rounds_new", 0) == r.get("rounds_saved", 0)
    return {**r, "reproduces": bool(ok)}


def run(checks: list[str]) -> dict:
    p5 = yaml.safe_load(Path("configs/phase5.yaml").read_text())
    bc = yaml.safe_load(Path("configs/phase6.yaml").read_text())["boosting"]
    tuned = json.loads(Path("configs/gbm_params.json").read_text())["params"]
    shapes = pd.read_csv("configs/feature_shapes.csv").set_index("feature").monotone.to_dict()
    data = load_training_data(p5["cv"])
    tr, folds, s0 = data.train, gbm.fold_indices(data.cv_fold), p5["seeds"][0]
    lc = p5["lightgbm"]
    out = {}
    if {"lgbm_cv", "lgbm_refit"} & set(checks):
        stored = load_pickle(MODELS / "gbm_C.pkl")
        feats, mono = _features(p5["candidates"]["gbm_C"], p5, data, shapes)
        prm = gbm.params(lc, tuned, s0, mono)
    if "lgbm_cv" in checks:
        t = time.time()
        cv = gbm.cross_validate(prm, tr.X[feats], tr.y, folds, lc["max_rounds"], lc["early_stopping_rounds"])
        out["lgbm_cv"] = verdict({"what": "LightGBM gbm_C, 5-fold CV (Phase 5)", "rounds_new": cv.rounds,
                                  "rounds_saved": stored["rounds"], "cv_logloss_new": cv.logloss,
                                  "cv_logloss_saved": stored["cv_logloss"],
                                  **compare(cv.oof, np.load(oof_path("gbm_C"))), "seconds": time.time() - t})
        print(f"lgbm_cv: {out['lgbm_cv']['reproduces']}", flush=True)
    if "lgbm_refit" in checks:
        t = time.time()
        m = gbm.GBM(feats, prm, stored["rounds"]).fit(tr.X, tr.y)
        out["lgbm_refit"] = verdict({"what": "LightGBM gbm_C refitted, seed 42: validation predictions",
                                     **compare(m.predict_proba(data.valid.X), stored["valid_pred"][s0]),
                                     "seconds": time.time() - t})
        print(f"lgbm_refit: {out['lgbm_refit']['reproduces']}", flush=True)
    if {"xgb_cv", "xgb_refit"} & set(checks):
        res = load_pickle(MODELS6 / "xgb_C.pkl")
        params = res["cv_state"].params
    if "xgb_cv" in checks:
        t = time.time()
        st = boost.CVState.new("xgboost", params, s0, len(folds), bc, tag="platform-check")
        X = tr.X[res["features"]]
        while not st.done:
            boost.cv_step(st, X, tr.y, folds)
        cv = boost.cv_result(st, X, tr.y, folds)
        out["xgb_cv"] = verdict({"what": "XGBoost xgb_C, lockstep 5-fold CV (Phase 6)", "rounds_new": cv.rounds,
                                 "rounds_saved": res["rounds"], "cv_logloss_new": cv.logloss,
                                 "cv_logloss_saved": res["cv_logloss"], **compare(cv.oof, res["oof"]),
                                 "seconds": time.time() - t})
        print(f"xgb_cv: {out['xgb_cv']['reproduces']}", flush=True)
    if "xgb_refit" in checks:
        t = time.time()
        m = boost.BoostModel("xgboost", res["features"], params, res["rounds"], s0, bc["chunk"]).fit(tr.X, tr.y)
        out["xgb_refit"] = verdict({"what": "XGBoost xgb_C refitted, seed 42: validation predictions",
                                    **compare(m.predict_proba(data.valid.X), res["valid_pred"][s0]),
                                    "seconds": time.time() - t})
        print(f"xgb_refit: {out['xgb_refit']['reproduces']}", flush=True)
    return {"environment": environment(), "tolerance": TOL, "checks": out,
            "all_reproduce": all(c["reproduces"] for c in out.values())}


def write(r: dict, path: Path) -> None:
    env = r["environment"]
    L = ["# Platform check (ADR 0010, D104)", "",
         "*Generated by `python scripts/check_platform.py`. Refits from scratch on this machine, compared with the fits "
         "saved from the Linux environment (Python 3.10.12). Training fold, plus validation predictions compared with "
         "saved predictions (no validation label read).*", "",
         f"Machine: {env['platform']} ({env['machine']}), Python {env['python']}; " +
         ", ".join(f"{k} {v}" for k, v in env.items() if k not in ("platform", "machine", "python")) + ".", "",
         "| Check | Rounds (new / saved) | CV log-loss (new / saved) | Largest prediction difference | Bit-identical | Reproduces (≤ 1e-6) |",
         "| --- | --- | --- | --- | --- | --- |"]
    for c in r["checks"].values():
        rounds = f"{c['rounds_new']} / {c['rounds_saved']}" if "rounds_new" in c else "—"
        ll = f"{c['cv_logloss_new']:.8f} / {c['cv_logloss_saved']:.8f}" if "cv_logloss_new" in c else "—"
        L.append(f"| {c['what']} | {rounds} | {ll} | {c['max_abs_diff']:.2e} | {'yes' if c['bit_identical'] else 'no'} | "
                 f"{'**yes**' if c['reproduces'] else '**no**'} |")
    L += ["", "**All reproduce: " + ("yes** — the Linux fits stand (D104)." if r["all_reproduce"] else
                                     "no** — refit on this machine what does not reproduce, as D104 sets out.")]
    path.write_text("\n".join(L) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--checks", default=",".join(CHECKS))
    ap.add_argument("--reports", type=Path, default=Path("reports"))
    a = ap.parse_args(argv)
    checks = [c for c in a.checks.split(",") if c]
    bad = set(checks) - set(CHECKS)
    if bad:
        raise SystemExit(f"unknown checks: {sorted(bad)}")
    r = run(checks)
    a.reports.mkdir(parents=True, exist_ok=True)
    (a.reports / "platform_check.json").write_text(json.dumps(r, indent=1) + "\n")
    write(r, a.reports / "platform_check.md")
    print(f"all reproduce: {r['all_reproduce']} -> {a.reports}/platform_check.md")


if __name__ == "__main__":
    main()
