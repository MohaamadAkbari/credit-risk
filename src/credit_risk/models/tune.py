"""Tune LightGBM by cross-validation inside the training fold (ADR 0007, D77).

One Optuna study on the candidate named in `lightgbm.tuning.tune_on` (gbm_C: stage C, all features). Each trial draws
settings from `lightgbm.search`, runs 5-fold person-grouped CV on the training fold with early stopping, and reports
the mean CV log-loss, the objective. Out-of-fold ROC-AUC and the out-of-fold profit lift over approving everyone at
the break-even cutoff are recorded beside it, to check that the objective and the business metric agree. The
validation and test folds are not read.

The study lives in a SQLite file, so it can stop and resume. Each trial's sampler is seeded with the study seed plus
the number of finished trials, so the draws do not depend on how the run was split into sessions.

Outputs: configs/gbm_params.json (the best settings, read by `make experiments`), reports/tuning_trials.csv
Usage: python -m credit_risk.models.tune [--trials N] [--storage sqlite:///...]   (or: make tune)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import roc_auc_score

from credit_risk.evaluate.profit import Economics, profit_per_1000
from credit_risk.models import gbm
from credit_risk.models.training import MODELS, load_training_data

CONFIG = Path("configs/phase5.yaml")
PARAMS_OUT = Path("configs/gbm_params.json")
TRIALS_OUT = Path("reports/tuning_trials.csv")


def oof_lift(oof: np.ndarray, y: np.ndarray, amount: np.ndarray, econ: Economics) -> float:
    """Amount-weighted profit lift over approving everyone, approving below the break-even (training fold, OOF)."""
    base = profit_per_1000(np.ones(len(y), bool), y, amount, econ.margin, econ.lgd)
    return profit_per_1000(oof < econ.break_even, y, amount, econ.margin, econ.lgd) / base - 1


def complete(study) -> list:
    import optuna

    return [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]


def run_study(cfg: dict, data, storage: str, n_trials: int | None = None, time_budget: float | None = None,
              econ: Economics | None = None):
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    lc, tc = cfg["lightgbm"], cfg["lightgbm"]["tuning"]
    cand = cfg["candidates"][tc["tune_on"]]
    econ = econ or Economics.load()
    feats = gbm.candidate_features(cand["stage"], cand["variant"], data.manifest, cfg["reduced_proxy_drop"])
    X, y, amount = data.train.X[feats], data.train.y, data.train.amount
    folds = gbm.fold_indices(data.cv_fold)
    study = optuna.create_study(study_name=f"phase5_{tc['tune_on']}", storage=storage, load_if_exists=True,
                                direction="minimize")
    # A trial cut off mid-run (a killed session) stays RUNNING; mark it failed so it is not waited on.
    for t in study.trials:
        if t.state == optuna.trial.TrialState.RUNNING:
            study._storage.set_trial_state_values(t._trial_id, optuna.trial.TrialState.FAIL)
    target = n_trials or tc["trials"]
    start, longest = time.time(), 0.0
    while len(complete(study)) < target:
        if time_budget is not None and time.time() - start + 1.2 * longest > time_budget:
            break
        done = len(complete(study))
        study.sampler = optuna.samplers.TPESampler(seed=tc["seed"] + done, n_startup_trials=tc["startup_trials"])
        trial = study.ask()
        tuned = gbm.suggest(trial, lc["search"])
        res = gbm.cross_validate(gbm.params(lc, tuned, tc["seed"]), X, y, folds, lc["max_rounds"],
                                 lc["early_stopping_rounds"])
        for k, v in {"rounds": res.rounds, "cv_auc": float(roc_auc_score(y, res.oof)),
                     "cv_lift": float(oof_lift(res.oof, y, amount, econ)), "seconds": res.seconds,
                     "fold_logloss": res.fold_logloss}.items():
            trial.set_user_attr(k, v)
        study.tell(trial, res.logloss)
        longest = max(longest, res.seconds)
        print(f"trial {done:>3}: logloss {res.logloss:.5f}  rounds {res.rounds:>4}  "
              f"auc {trial.user_attrs['cv_auc']:.4f}  lift {trial.user_attrs['cv_lift']:+.2%}  {res.seconds:.0f}s",
              flush=True)
    return study


def trials_table(study) -> pd.DataFrame:
    rows = []
    for t in complete(study):
        rows.append({"trial": t.number, "cv_logloss": t.value, **t.params,
                     **{k: v for k, v in t.user_attrs.items() if k != "fold_logloss"}})
    return pd.DataFrame(rows).sort_values("trial").reset_index(drop=True)


def best_record(study, cfg: dict) -> dict:
    tc = cfg["lightgbm"]["tuning"]
    b = study.best_trial
    tab = trials_table(study)
    return {"tuned_on": tc["tune_on"], "objective": "mean 5-fold CV binary log-loss, training fold only (D77)",
            "trials": int(len(tab)), "seed": int(tc["seed"]), "best_trial": int(b.number), "cv_logloss": float(b.value),
            "cv_auc": float(b.user_attrs["cv_auc"]), "cv_lift": float(b.user_attrs["cv_lift"]),
            "rounds": int(b.user_attrs["rounds"]), "fold_logloss": b.user_attrs["fold_logloss"],
            "params": b.params,
            "logloss_vs_lift_spearman": float(tab.cv_logloss.corr(tab.cv_lift, method="spearman")),
            "logloss_vs_auc_spearman": float(tab.cv_logloss.corr(tab.cv_auc, method="spearman"))}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Tune LightGBM by CV inside the training fold.")
    ap.add_argument("--trials", type=int, default=None, help="stop at this many finished trials (default: config)")
    ap.add_argument("--time-budget", type=float, default=None, help="seconds; stop before a trial would overrun")
    ap.add_argument("--storage", default=f"sqlite:///{MODELS}/optuna.db")
    ap.add_argument("--person-keys", type=Path, default=None, help="parquet of SK_ID_CURR + person key (no interim)")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(CONFIG.read_text())
    MODELS.mkdir(parents=True, exist_ok=True)
    data = load_training_data(cfg["cv"], keys_path=a.person_keys)
    study = run_study(cfg, data, a.storage, a.trials, a.time_budget)
    n = len(complete(study))
    trials_table(study).to_csv(TRIALS_OUT, index=False, float_format="%.6g")
    if n >= (a.trials or cfg["lightgbm"]["tuning"]["trials"]):
        rec = best_record(study, cfg)
        PARAMS_OUT.write_text(json.dumps(rec, indent=1) + "\n")
        print(f"best trial {rec['best_trial']}: CV log-loss {rec['cv_logloss']:.5f}, {rec['rounds']} trees -> {PARAMS_OUT}")
    else:
        print(f"{n} trials finished; run again to continue")


if __name__ == "__main__":
    main()
