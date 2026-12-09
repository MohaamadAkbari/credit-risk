"""Tune XGBoost or CatBoost by cross-validation inside the training fold (ADR 0009 D99, ADR 0010 D100-D101).

One Optuna study per library on stage C with all features, as D77 did for LightGBM: 40 TPE trials (10 random first),
objective the mean 5-fold person-grouped CV log-loss at the round chosen by early stopping (learning rate 0.05, patience
100). The search space is the screening's (configs/screening.yaml); trial 0 is the screening's best setting (D101). Out-
of-fold ROC-AUC and profit lift are recorded beside the objective. The validation and test folds are not read.

A trial can take longer than one session: its lockstep CV (credit_risk.models.boost) is saved after every step and the
trial stays RUNNING in the study until the CV finishes; the next session picks it up where it stopped. Each new trial's
sampler is seeded with the study seed plus the number of finished trials, so the draws do not depend on how the run was
split into sessions. The study lives in SQLite with a truncated (never deleted) journal, because the project folder may
forbid deleting files.

Outputs: configs/<lib>_params.json (best settings, read by `make fit-boost`), reports/tuning_trials_<lib>.csv
Usage: python -m credit_risk.models.tune_boost --lib xgboost|catboost [--trials N] [--time-budget S]
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import roc_auc_score

from credit_risk.evaluate.profit import Economics
from credit_risk.models import boost, gbm
from credit_risk.models.training import load_training_data
from credit_risk.models.tune import oof_lift

CONFIG = Path("configs/phase6.yaml")
P5_CONFIG = Path("configs/phase5.yaml")
MODELS6 = Path("data/models/phase6")


def params_path(lib_name: str) -> Path:
    return Path(f"configs/{lib_name}_params.json")


def trials_path(lib_name: str) -> Path:
    return Path(f"reports/tuning_trials_{lib_name}.csv")


def storage(path: Path):
    """Optuna RDB storage on SQLite with journal_mode=TRUNCATE: the journal file is emptied, never deleted."""
    import optuna
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def creator():
        c = sqlite3.connect(str(path))
        c.execute("PRAGMA journal_mode=TRUNCATE")
        return c
    return optuna.storages.RDBStorage(f"sqlite:///{path}", engine_kwargs={"creator": creator})


def save_pickle(path: Path, obj) -> None:
    """Write then rename, so a session cut off mid-write leaves the previous state intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as fh:
        pickle.dump(obj, fh)
    os.replace(tmp, path)


def load_pickle(path: Path):
    try:
        with open(path, "rb") as fh:
            return pickle.load(fh)
    except (OSError, EOFError, pickle.UnpicklingError):
        return None


def search_space(cfg: dict, lib_name: str) -> dict:
    src = yaml.safe_load(Path(cfg["boosting"][lib_name]["search_from"]).read_text())
    return src["tuning"]["search"][lib_name]


def first_trial(cfg: dict, lib_name: str) -> dict | None:
    """The screening's best setting for this library (D101), or None when the screening record is absent."""
    p = Path(cfg["boosting"]["tuning"]["first_trial_from"])
    if not p.exists():
        return None
    return json.loads(p.read_text())["tuning"][lib_name]["params"]


def complete(study) -> list:
    import optuna
    return [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]


def _trial_file(models: Path, lib_name: str, number: int) -> Path:
    return Path(models) / f"tune_{lib_name}" / f"trial_{number:03d}.pkl"


def run_study(cfg: dict, lib_name: str, X: pd.DataFrame, y: np.ndarray, amount: np.ndarray, cv_fold: np.ndarray,
              store, n_trials: int | None = None, time_budget: float | None = None, econ: Economics | None = None,
              models: Path = MODELS6, log=print, max_steps: int | None = None, tag: str = ""):
    """Advance the study until it has `n_trials` finished trials, or the time budget would be overrun (judged by the
    longest CV step so far), or `max_steps` CV steps have run. Returns the study."""
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    bc, tc = cfg["boosting"], cfg["boosting"]["tuning"]
    econ = econ or Economics.load()
    space = search_space(cfg, lib_name)
    folds = gbm.fold_indices(cv_fold)
    L = boost.lib(lib_name)
    study = optuna.create_study(study_name=f"phase6_{lib_name}_C", storage=store, load_if_exists=True,
                                direction="minimize")
    if not study.trials:
        ft = first_trial(cfg, lib_name)
        if ft is not None:
            study.enqueue_trial({k: v for k, v in ft.items() if k in space})
    target = n_trials or tc["trials"]
    start, longest, steps = time.time(), 0.0, 0
    deadline = None if time_budget is None else start + time_budget

    def room() -> bool:
        return (max_steps is None or steps < max_steps) and \
            (time_budget is None or time.time() - start + 1.2 * longest <= time_budget)

    while len(complete(study)) < target:
        running = [t for t in study.trials if t.state == optuna.trial.TrialState.RUNNING]
        trial, state = None, None
        for t in running:                                  # pick up a trial an earlier session left unfinished
            s = load_pickle(_trial_file(models, lib_name, t.number))
            if trial is None and s is not None and s["params"] == t.params:
                trial, state = optuna.Trial(study, t._trial_id), s["cv"]
            elif trial is None or t.number != trial.number:
                study._storage.set_trial_state_values(t._trial_id, optuna.trial.TrialState.FAIL)
        if trial is None:
            if not room():
                break
            done = len(complete(study))
            study.sampler = optuna.samplers.TPESampler(seed=tc["seed"] + done, n_startup_trials=tc["startup_trials"])
            trial = study.ask()
            tuned = gbm.suggest(trial, space)
            state = boost.CVState.new(lib_name, L.params(bc, tuned), tc["seed"], len(folds), bc,
                                      tag=f"tune/{trial.number}/{tag}")
            save_pickle(_trial_file(models, lib_name, trial.number), {"params": trial.params, "cv": state})
        while not state.done and room():
            t0 = time.time()
            boost.cv_step(state, X, y, folds, deadline)
            save_pickle(_trial_file(models, lib_name, trial.number), {"params": trial.params, "cv": state})
            longest, steps = max(longest, time.time() - t0), steps + 1
        if not state.done:
            log(f"trial {trial.number}: {state.progress()} rounds so far; run again to continue")
            break
        res = boost.cv_result(state, X, y, folds)
        attrs = {"rounds": res.rounds, "cv_auc": float(roc_auc_score(y, res.oof)),
                 "cv_lift": float(oof_lift(res.oof, y, amount, econ)), "seconds": res.seconds,
                 "fold_logloss": res.fold_logloss}
        for k, v in attrs.items():
            trial.set_user_attr(k, v)
        study.tell(trial, res.logloss)
        log(f"trial {trial.number:>3}: logloss {res.logloss:.5f}  rounds {res.rounds:>4}  auc {attrs['cv_auc']:.4f}  "
            f"lift {attrs['cv_lift']:+.2%}  {res.seconds:.0f}s", flush=True)
    return study


def trials_table(study) -> pd.DataFrame:
    rows = [{"trial": t.number, "cv_logloss": t.value, **t.params,
             **{k: v for k, v in t.user_attrs.items() if k != "fold_logloss"}} for t in complete(study)]
    return pd.DataFrame(rows).sort_values("trial").reset_index(drop=True)


def best_record(study, cfg: dict, lib_name: str) -> dict:
    tc = cfg["boosting"]["tuning"]
    b = study.best_trial
    tab = trials_table(study)
    return {"library": lib_name, "tuned_on": f"{'xgb' if lib_name == 'xgboost' else 'cat'}_C",
            "objective": "mean 5-fold CV binary log-loss, training fold only (D77, D99)",
            "trials": int(len(tab)), "seed": int(tc["seed"]), "best_trial": int(b.number), "cv_logloss": float(b.value),
            "cv_auc": float(b.user_attrs["cv_auc"]), "cv_lift": float(b.user_attrs["cv_lift"]),
            "rounds": int(b.user_attrs["rounds"]), "fold_logloss": b.user_attrs["fold_logloss"], "params": b.params,
            "logloss_vs_lift_spearman": float(tab.cv_logloss.corr(tab.cv_lift, method="spearman")),
            "logloss_vs_auc_spearman": float(tab.cv_logloss.corr(tab.cv_auc, method="spearman"))}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Tune XGBoost or CatBoost by CV inside the training fold (D99).")
    ap.add_argument("--lib", required=True, choices=boost.LIBS)
    ap.add_argument("--trials", type=int, default=None, help="stop at this many finished trials (default: config)")
    ap.add_argument("--time-budget", type=float, default=None, help="seconds; stop before a step would overrun")
    ap.add_argument("--person-keys", type=Path, default=None, help="parquet of SK_ID_CURR + person key (no interim)")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(CONFIG.read_text())
    p5 = yaml.safe_load(P5_CONFIG.read_text())
    data = load_training_data(p5["cv"], keys_path=a.person_keys)
    feats = gbm.candidate_features("C", "full", data.manifest, p5["reduced_proxy_drop"])
    study = run_study(cfg, a.lib, data.train.X[feats], data.train.y, data.train.amount, data.cv_fold,
                      storage(MODELS6 / "optuna.db"), a.trials, a.time_budget,
                      tag=data.fingerprints["features_C_sha256"][:12])
    n = len(complete(study))
    if n:
        trials_table(study).to_csv(trials_path(a.lib), index=False, float_format="%.6g")
    if n >= (a.trials or cfg["boosting"]["tuning"]["trials"]):
        rec = best_record(study, cfg, a.lib)
        params_path(a.lib).write_text(json.dumps(rec, indent=1) + "\n")
        print(f"best trial {rec['best_trial']}: CV log-loss {rec['cv_logloss']:.5f}, {rec['rounds']} rounds "
              f"-> {params_path(a.lib)}")
    else:
        print(f"{n} trials finished; run again to continue")


if __name__ == "__main__":
    main()
