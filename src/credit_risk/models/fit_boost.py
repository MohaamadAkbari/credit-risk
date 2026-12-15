"""Fit the XGBoost and CatBoost candidates of Phase 6 (ADR 0009 D99, ADR 0010 D100).

Each candidate of configs/phase6.yaml uses its library's settings tuned by `make tune-boost` (configs/<lib>_params.json)
and gets its own number of rounds from the lockstep 5-fold CV inside the training fold; a reduced-proxy variant reuses
the settings of the full variant (D99). It is then refitted on the whole training fold once per seed (D79), chunk by
chunk. Every step is saved, so a run with --time-budget stops between steps and continues later with the same result.

The validation fold is PREDICTED for each seed and the predictions saved, as Phase 5 did, but nothing here scores them:
the eight candidates are scored together by the evaluation step, after the calibration check (D91, D93). The test fold
is not read (D92).

Output: data/models/phase6/<id>.pkl, in the format of the Phase 5 candidates (credit_risk.models.experiments), plus the
out-of-fold training predictions (`oof`) for the calibration check.
Usage: python -m credit_risk.models.fit_boost [--candidates xgb_C,...] [--time-budget S]   (or: make fit-boost)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import yaml
from sklearn.metrics import roc_auc_score

from credit_risk.evaluate.profit import Economics
from credit_risk.models import boost, gbm
from credit_risk.models.experiments import _key
from credit_risk.models.training import TrainingData, load_training_data
from credit_risk.models.tune import oof_lift
from credit_risk.models.tune_boost import CONFIG, MODELS6, P5_CONFIG, load_pickle, params_path, save_pickle


def tuned_settings(lib_name: str) -> dict:
    return json.loads(params_path(lib_name).read_text())["params"]


def fit_all(cfg: dict, p5: dict, data: TrainingData, ids: list[str], econ: Economics, models: Path = MODELS6,
            time_budget: float | None = None, tuned: dict | None = None, log=print,
            max_steps: int | None = None, keep_fold_models: bool = False) -> dict:
    """Advance every candidate in `ids` as far as the time budget (or `max_steps` steps) allows. Returns the finished
    candidates. `keep_fold_models` keeps the five CV fold models in `cv_state.models` (ADR 0015 D292's diagnostic);
    by default they are dropped once the out-of-fold predictions exist, as Phase 6 did."""
    bc, seeds = cfg["boosting"], p5["seeds"]
    folds = gbm.fold_indices(data.cv_fold)
    tr, va = data.train, data.valid
    start, longest, out, steps = time.time(), 0.0, {}, [0]
    deadline = None if time_budget is None else start + time_budget
    fp = (data.fingerprints or {}).get("features_C_sha256", "")[:12]

    def room() -> bool:
        return (max_steps is None or steps[0] < max_steps) and \
            (time_budget is None or time.time() - start + 1.2 * longest <= time_budget)

    for cid in ids:
        cand = cfg["candidates"][cid]
        name = cand["family"]
        L = boost.lib(name)
        settings = (tuned or {}).get(name) or tuned_settings(name)
        feats = gbm.candidate_features(cand["stage"], cand["variant"], data.manifest, p5["reduced_proxy_drop"])
        params = L.params(bc, settings)
        key = _key(cand, params, {k: v for k, v in bc.items() if k != "tuning"}, seeds, p5["reduced_proxy_drop"],
                   p5["cv"], data.fingerprints)
        path = Path(models) / f"{cid}.pkl"
        res = load_pickle(path)
        if res is None or res.get("key") != key:
            res = {"id": cid, "family": name, "stage": cand["stage"], "variant": cand["variant"], "monotone": False,
                   "features": feats, "n_constrained": 0, "params": dict(settings), "key": key,
                   "cv_state": boost.CVState.new(name, params, seeds[0], len(folds), bc, tag=f"{cid}/{fp}"),
                   "fits": {}, "valid_pred": {}}
            save_pickle(path, res)
        st = res["cv_state"]
        X = tr.X[feats]
        while not st.done and room():                          # 1. number of rounds by lockstep CV
            t = time.time()
            boost.cv_step(st, X, tr.y, folds, deadline)
            save_pickle(path, res)
            longest, steps[0] = max(longest, time.time() - t), steps[0] + 1
        if not st.done:
            log(f"{cid:>14}: CV at {st.progress()} rounds; run again to continue")
            break
        if "rounds" not in res:
            cv = boost.cv_result(st, X, tr.y, folds)
            res.update(rounds=cv.rounds, cv_logloss=cv.logloss, cv_fold_logloss=cv.fold_logloss,
                       cv_auc=float(roc_auc_score(tr.y, cv.oof)), cv_lift=float(oof_lift(cv.oof, tr.y, tr.amount, econ)),
                       cv_seconds=cv.seconds, oof=cv.oof)
            if not keep_fold_models:
                st.models = [None] * len(st.models)            # fold models are no longer needed
            save_pickle(path, res)
            log(f"{cid:>14}: {cv.rounds} rounds, CV log-loss {cv.logloss:.5f}, CV AUC {res['cv_auc']:.4f}, "
                f"{cv.seconds:.0f}s", flush=True)
        for s in seeds:                                        # 2. one refit per seed (D79)
            if s in res["valid_pred"]:
                continue
            m = res["fits"].get(s) or boost.BoostModel(name, feats, params, res["rounds"], s, bc["chunk"],
                                                        tag=f"{cid}/{fp}")
            res["fits"][s] = m
            d = None
            while not m.fitted and room():
                t = time.time()
                d = d if d is not None else L.dataset(tr.X[feats], tr.y)
                m.fit_step(tr.X, tr.y, d, deadline)
                save_pickle(path, res)
                longest, steps[0] = max(longest, time.time() - t), steps[0] + 1
            if not m.fitted:
                log(f"{cid:>14}: seed {s} at {m.done_rounds}/{m.rounds} rounds; run again to continue")
                return out
            res["valid_pred"][s] = m.predict_proba(va.X)       # saved for the evaluation step, not scored here
            if s == seeds[0]:
                res["model"] = m
                res["importance"] = m.importance()
                res["train_auc"] = float(roc_auc_score(tr.y, m.predict_proba(tr.X)))
            save_pickle(path, res)                             # every seed's model is kept: D94 compares their reasons
            log(f"{cid:>14}: seed {s} fitted", flush=True)
        out[cid] = res
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Fit the XGBoost and CatBoost candidates (D99).")
    ap.add_argument("--candidates", default=None, help="comma-separated IDs (default: all in configs/phase6.yaml)")
    ap.add_argument("--time-budget", type=float, default=None, help="seconds; stop before a step would overrun")
    ap.add_argument("--person-keys", type=Path, default=None, help="parquet of SK_ID_CURR + person key (no interim)")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(CONFIG.read_text())
    p5 = yaml.safe_load(P5_CONFIG.read_text())
    ids = a.candidates.split(",") if a.candidates else list(cfg["candidates"])
    data = load_training_data(p5["cv"], keys_path=a.person_keys)
    done = fit_all(cfg, p5, data, ids, Economics.load(), time_budget=a.time_budget)
    print(f"{len(done)} of {len(ids)} candidates finished" + ("" if len(done) == len(ids) else "; run again to continue"))


if __name__ == "__main__":
    main()
