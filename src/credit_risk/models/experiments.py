"""Phase 5 candidates: fit on the training fold, score once on the validation fold, compare (ADR 0007, D76-D80).

Every LightGBM candidate of configs/phase5.yaml uses the settings tuned by `make tune` (configs/gbm_params.json, D77)
and gets its own number of trees from 5-fold person-grouped CV inside the training fold. The scikit-learn families
(logistic regression and MLP, D81) choose their setting from a small grid by the same CV; a reduced-proxy variant
reuses the setting chosen for its full variant. It is refitted on the whole training
fold once per seed (D79): the first seed is the reported model, the others measure seed noise. Each candidate is then
judged on the validation fold exactly as the Phase 4 baselines were: amount-weighted profit at the break-even cutoff,
paired bootstrap intervals against approving everyone and the stage C scorecard, the gates of ADR 0006, the economics
grid (D71), calibration, thin-file and fairness slices. The pre-registered hypotheses H1-H7 are scored automatically.
The test fold is not read.

    fit_candidate  -> CV, refits per seed, validation predictions (cached in data/models/phase5/<id>.pkl)
    baselines      -> the Phase 4 policies, refitted on the training fold (deterministic; cached)
    evaluate       -> metrics, gates, lifts, seed spread, hypotheses, sensitivity, calibration, importance
    write_markdown -> reports/experiments.md

Outputs: reports/experiments.md, reports/experiments.json; an MLflow run per candidate (data/models/mlflow.db)
Usage: python -m credit_risk.models.experiments [--only fit|evaluate] [--candidates gbm_C,...]   (or: make experiments)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import roc_auc_score

from credit_risk.evaluate.profit import Economics, contributions, paired_bootstrap_lift, profit_per_1000, term_margin
from credit_risk.models import gbm, sk
from credit_risk.models.baselines import (
    APPROVE_ALL,
    decide,
    fit_baselines,
    gates,
    labels,
    neutral_rule,
    policy_metrics,
    slice_metrics,
)
from credit_risk.models.training import MODELS, TrainingData, load_training_data
from credit_risk.models.tune import oof_lift

CONFIG = Path("configs/phase5.yaml")
BASE_CONFIG = Path("configs/baselines.yaml")
PARAMS = Path("configs/gbm_params.json")
REF = "scorecard_C"


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------------------- fit
def _features(cand: dict, cfg: dict, data: TrainingData, shapes: dict) -> tuple[list[str], list[int] | None]:
    feats = gbm.candidate_features(cand["stage"], cand["variant"], data.manifest, cfg["reduced_proxy_drop"])
    return feats, (gbm.monotone_vector(feats, data.train.X, shapes) if cand.get("monotone") else None)


def family(cand: dict) -> str:
    return cand.get("family", "lightgbm")


def cv_step(cid: str, cand: dict, cfg: dict, tuned: dict, data: TrainingData, shapes: dict, econ: Economics,
            sk_params: dict | None = None) -> dict:
    """Cross-validation inside the training fold: the number of trees (LightGBM) or the grid setting (scikit-learn,
    D81), and training-fold-only metrics. `sk_params` fixes the setting of a reduced variant to its full variant's."""
    tr, fam = data.train, family(cand)
    feats, mono = _features(cand, cfg, data, shapes)
    folds = gbm.fold_indices(data.cv_fold)
    res = {"id": cid, "family": fam, "stage": cand["stage"], "variant": cand["variant"],
           "monotone": bool(cand.get("monotone")), "features": feats,
           "n_constrained": int(sum(1 for m in (mono or []) if m)), "valid_pred": {}}
    if fam == "lightgbm":
        lc = cfg["lightgbm"]
        cv = gbm.cross_validate(gbm.params(lc, tuned, cfg["seeds"][0], mono), tr.X[feats], tr.y, folds,
                                lc["max_rounds"], lc["early_stopping_rounds"])
        res.update(rounds=cv.rounds, params=dict(tuned))
    else:
        fc = cfg["sklearn"][fam]
        settings = [sk_params] if sk_params is not None else sk.grid(fc["grid"])
        cv = sk.cross_validate(fam, fc.get("fixed", {}), settings, tr.X[feats], tr.y, folds, cfg["seeds"][0])
        res.update(rounds=None, params=cv.params, grid_results=cv.table)
    res.update(cv_logloss=cv.logloss, cv_fold_logloss=cv.fold_logloss, cv_auc=float(roc_auc_score(tr.y, cv.oof)),
               cv_lift=float(oof_lift(cv.oof, tr.y, tr.amount, econ)), cv_seconds=cv.seconds)
    return res


def seed_step(res: dict, seed: int, cand: dict, cfg: dict, tuned: dict, data: TrainingData, shapes: dict) -> None:
    """Refit on the whole training fold with one seed; score the validation fold. A deterministic model (logistic
    regression) is fitted once and its predictions reused for the other seeds."""
    t = time.time()
    feats, mono = _features(cand, cfg, data, shapes)
    fam, seed0 = family(cand), cfg["seeds"][0]
    if fam == "lightgbm":
        m = gbm.GBM(feats, gbm.params(cfg["lightgbm"], tuned, seed, mono), res["rounds"])
    elif fam == "logreg" and seed != seed0:
        res["valid_pred"][seed] = res["valid_pred"][seed0]
        return
    else:
        m = sk.SKModel(fam, feats, cfg["sklearn"][fam].get("fixed", {}), res["params"], seed)
    m.fit(data.train.X, data.train.y)
    res["valid_pred"][seed] = m.predict_proba(data.valid.X).astype("float64")
    if seed == seed0:
        res["model"] = m
        res["importance"] = m.importance() if fam == "lightgbm" else None
        res["train_auc"] = float(roc_auc_score(data.train.y, m.predict_proba(data.train.X)))
        res["fit_seconds"] = time.time() - t


def fit_candidate(cid: str, cand: dict, cfg: dict, tuned: dict, data: TrainingData, shapes: dict,
                  econ: Economics, sk_params: dict | None = None) -> dict:
    """CV for the number of trees (or the grid setting), then one refit per seed on the whole training fold."""
    res = cv_step(cid, cand, cfg, tuned, data, shapes, econ, sk_params)
    for s in cfg["seeds"]:
        seed_step(res, s, cand, cfg, tuned, data, shapes)
    return res


def _load(path: Path) -> dict | None:
    try:
        with open(path, "rb") as fh:
            return pickle.load(fh)
    except (OSError, EOFError, pickle.UnpicklingError):
        return None                                   # missing, or cut off mid-write: start that candidate again


def _save(path: Path, res: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        pickle.dump(res, fh)


def fit_all(cfg: dict, data: TrainingData, ids: list[str], econ: Economics, models_dir: Path = MODELS,
            time_budget: float | None = None) -> dict:
    """Fit every candidate in `ids`, resuming from data/models/phase5/<id>.pkl. Progress is saved after the CV and
    after each seed, so a run with --time-budget can stop between steps and continue later. Returns the finished
    candidates only."""
    tuned = json.loads(PARAMS.read_text())["params"]
    shapes = pd.read_csv("configs/feature_shapes.csv").set_index("feature").monotone.to_dict()
    start, longest, out = time.time(), {"cv": 0.0, "seed": 0.0}, {}

    def room(step: str) -> bool:
        return time_budget is None or time.time() - start + 1.2 * longest[step] <= time_budget

    for cid in ids:
        cand = cfg["candidates"][cid]
        fam, sk_params = family(cand), None
        if fam == "lightgbm":
            key = _key(cand, tuned, cfg["lightgbm"], cfg["seeds"], cfg["reduced_proxy_drop"], cfg["cv"],
                       data.fingerprints)
        else:
            tune_on = cfg["sklearn"][fam]["tune_on"]
            if cid != tune_on:                      # a reduced variant reuses its full variant's setting (D81)
                if tune_on not in out:
                    print(f"{cid} waits for {tune_on}; run again to continue")
                    break
                sk_params = out[tune_on]["params"]
            key = _key(cand, cfg["sklearn"][fam], sk_params, cfg["seeds"], cfg["reduced_proxy_drop"], cfg["cv"],
                       data.fingerprints)
        path = Path(models_dir) / f"{cid}.pkl"
        res = _load(path)
        if res is not None and fam == "lightgbm":     # pickles from before D81 lack these; they do not change the fit
            res.setdefault("family", fam)
            res.setdefault("params", dict(tuned))
        if res is None or res.get("key") != key:
            if not room("cv"):
                break
            t = time.time()
            res = cv_step(cid, cand, cfg, tuned, data, shapes, econ, sk_params)
            res["key"] = key
            _save(path, res)
            longest["cv"] = max(longest["cv"], time.time() - t)
            what = f"{res['rounds']} trees" if res["rounds"] else f"setting {res['params']}"
            print(f"{cid:>20}: {what}, CV log-loss {res['cv_logloss']:.5f}, CV AUC {res['cv_auc']:.4f}, "
                  f"{time.time() - t:.0f}s", flush=True)
        for s in cfg["seeds"]:
            if s in res["valid_pred"]:
                continue
            if not room("seed"):
                break
            t = time.time()
            seed_step(res, s, cand, cfg, tuned, data, shapes)
            _save(path, res)
            longest["seed"] = max(longest["seed"], time.time() - t)
            print(f"{cid:>20}: seed {s} fitted, {time.time() - t:.0f}s", flush=True)
        if set(res["valid_pred"]) == set(cfg["seeds"]):
            out[cid] = res
        else:
            print(f"time budget reached in {cid}; run again to continue")
            break
    return out


def baselines(data: TrainingData, econ: Economics, models_dir: Path = MODELS) -> tuple[dict, dict]:
    """The Phase 4 policies refitted on the training fold: ({id: (approve, p or None)} at the break-even, labels)."""
    bcfg = yaml.safe_load(BASE_CONFIG.read_text())
    key = _key(bcfg, data.fingerprints, Path("configs/selected_features.json").read_text(), econ.margin, econ.lgd)
    path = Path(models_dir) / "baselines_valid.pkl"
    if path.exists():
        with open(path, "rb") as fh:
            cached = pickle.load(fh)
        if cached["key"] == key:
            return cached["policies"], cached["labels"]
    selected = json.loads(Path("configs/selected_features.json").read_text())["selected"]
    sel_cfg = yaml.safe_load(Path("configs/feature_selection.yaml").read_text())["no_record"]
    shapes = pd.read_csv(bcfg["scorecard"]["monotone_from"]).set_index("feature").monotone.to_dict()
    models = fit_baselines(data.train, bcfg, econ, selected, shapes, neutral_rule(sel_cfg, data.manifest))
    pol, lab = decide(models, data.valid.X, econ.break_even), labels(models, bcfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        pickle.dump({"key": key, "policies": pol, "labels": lab}, fh)
    return pol, lab


# -------------------------------------------------------------------------------------------------------- evaluate
def candidate_label(c: dict) -> str:
    fam = c.get("family", "lightgbm")
    kind = {"logreg": "Logistic regression, all features", "mlp": "MLP", "xgboost": "XGBoost",
            "catboost": "CatBoost"}.get(
        fam, "LightGBM, monotone" if c["monotone"] else "LightGBM")
    var = ", reduced-proxy" if c["variant"] == "reduced" else ""
    return f"{kind}, stage {c['stage']}{var}"


def verdict(h: dict, lifts: dict, seed_sd: dict, targets: dict) -> tuple[str, str]:
    """(verdict, evidence) for one pre-registered hypothesis (ADR 0007)."""
    if h["test"] == "seed_sd":
        sd = seed_sd[h["policy"]]["sd"]
        return ("supported" if sd < h["max_sd"] else "not supported"), f"sd {100 * sd:.2f} points"
    lift, lo, hi = lifts[(h["policy"], h["reference"])]
    ev = f"{lift:+.1%} [{lo:+.1%}, {hi:+.1%}]"
    if h["test"] == "above_zero":
        return ("supported" if lo > 0 else "contradicted" if hi < 0 else "inconclusive"), ev
    if h["test"] == "not_below_zero":            # D82: no significant cost, with the bound the interval allows
        if hi < 0:
            return "not supported (significant cost)", ev
        if lo > 0:
            return "supported (significantly higher)", ev
        return "supported (no significant cost)", ev + (f"; the cost may be up to {-lo:.1%}" if lo < 0 else "")
    if h["test"] == "not_above_zero":
        if lo > 0:
            return "not supported (significant gain)", ev
        if hi < 0:
            return "supported (significantly lower)", ev
        return "supported (no significant gain)", ev + (f"; the gain may be up to {hi:.1%}" if hi > 0 else "")
    if h["test"] == "includes_zero":             # D102: level with the reference
        if lo > 0:
            return "not supported (significantly higher)", ev
        if hi < 0:
            return "not supported (significantly lower)", ev
        return "supported (level)", ev
    if h["test"] == "point_at_target":
        return ("supported" if lift >= targets["min_lift"] else "not supported"), ev
    raise ValueError(f"unknown test {h['test']!r}")


def sensitivity(pol: dict, valid, grid: dict) -> list[dict]:
    """D71 grid: probability models move their cutoff to each break-even; rules keep their approvals."""
    rows = []
    for margin in grid["margin"]:
        for lgd in grid["lgd"]:
            be = margin / (margin + lgd)
            prof = {i: profit_per_1000((a if p is None else (p < be)).astype(bool), valid.y, valid.amount, margin, lgd)
                    for i, (a, p) in pol.items()}
            base = prof[APPROVE_ALL]
            rows.append({"margin": margin, "lgd": lgd, "break_even": be, "approve_all_profit": base,
                         "gain": {i: v - base for i, v in prof.items() if i != APPROVE_ALL},
                         "lift": {i: (v / base - 1 if base > 0 else None) for i, v in prof.items() if i != APPROVE_ALL}})
    return rows


def calibration(p: np.ndarray, y: np.ndarray, thin: np.ndarray) -> dict:
    d = pd.qcut(p, 10, labels=False, duplicates="drop")
    cal = pd.DataFrame({"pred": p, "obs": y, "d": d}).groupby("d").agg(pred=("pred", "mean"), obs=("obs", "mean"))
    return {"mean_pred": float(p.mean()), "mean_obs": float(y.mean()), "ece": float((cal.pred - cal.obs).abs().mean()),
            "deciles": cal.round(4).to_dict(orient="list"),
            "thin_pred": float(p[thin].mean()), "thin_obs": float(y[thin].mean())}


def evaluate(cands: dict, base_pol: dict, base_lab: dict, data: TrainingData, cfg: dict, econ: Economics) -> dict:
    bcfg = yaml.safe_load(BASE_CONFIG.read_text())
    v, seed0, be = data.valid, cfg["seeds"][0], econ.break_even
    pol = dict(base_pol)
    lab = dict(base_lab)
    for cid, c in cands.items():
        p = c["valid_pred"][seed0]
        pol[cid] = ((p < be).astype(float), p)
        lab[cid] = candidate_label(c)
    m_term = term_margin(v.X.CREDIT_TERM.to_numpy(), econ.margin)
    results = {i: policy_metrics(a, v.y, v.amount, m_term, econ, p) for i, (a, p) in pol.items()}
    slices = {i: slice_metrics(a, v.y, v.amount, v.audit, econ) for i, (a, _) in pol.items()}
    contrib = {i: contributions(a, v.y, v.amount, econ.margin, econ.lgd) for i, (a, _) in pol.items()}

    pairs = [(i, APPROVE_ALL) for i in pol if i != APPROVE_ALL]
    pairs += [(c, REF) for c in cands]
    pairs += [tuple(x) for x in cfg["comparisons"]]
    pairs += [(h["policy"], h["reference"]) for h in cfg["hypotheses"].values() if "reference" in h]
    pairs = list(dict.fromkeys((a, b) for a, b in pairs if a in pol and b in pol and a != b))
    ev = bcfg["evaluation"]
    lifts = paired_bootstrap_lift(contrib, pairs, ev["bootstrap_reps"], ev["seed"])

    base = profit_per_1000(np.ones(len(v.y), bool), v.y, v.amount, econ.margin, econ.lgd)
    seed_sd = {}
    for cid, c in cands.items():
        lf = [profit_per_1000(c["valid_pred"][s] < be, v.y, v.amount, econ.margin, econ.lgd) / base - 1
              for s in cfg["seeds"]]
        auc = [roc_auc_score(v.y, c["valid_pred"][s]) for s in cfg["seeds"]]
        seed_sd[cid] = {"lifts": lf, "sd": float(np.std(lf, ddof=1)), "min": float(min(lf)), "max": float(max(lf)),
                        "mean": float(np.mean(lf)), "auc_sd": float(np.std(auc, ddof=1))}

    thin = v.audit.THIN_FILE.to_numpy(dtype=bool)
    calib = {i: calibration(p, v.y, thin) for i, (_, p) in pol.items() if p is not None}
    products = {}                                                     # D83: results per product (D24)
    ct = v.audit.CONTRACT_TYPE.astype(str).to_numpy()
    for i, (a, _) in pol.items():
        ab = np.asarray(a, dtype=bool)
        products[i] = {k: {"applicants": int((ct == k).sum()), "approved": float(ab[ct == k].mean()),
                           "default_approved": float(v.y[(ct == k) & ab].mean()) if ((ct == k) & ab).any() else None,
                           "profit_amount": profit_per_1000(ab[ct == k], v.y[ct == k], v.amount[ct == k],
                                                            econ.margin, econ.lgd)}
                       for k in sorted(set(ct))}
    block_of = {f: b for b, x in data.manifest["blocks"].items() for f in x["features"]}
    details = {}
    for cid, c in cands.items():
        imp = c.get("importance")
        details[cid] = {"family": c.get("family", "lightgbm"), "n_features": len(c["features"]),
                        "n_constrained": c["n_constrained"], "rounds": c["rounds"], "params": c.get("params"),
                        "grid_results": c.get("grid_results"),
                        "cv_logloss": c["cv_logloss"], "cv_auc": c["cv_auc"], "cv_lift": c["cv_lift"],
                        "train_auc": c["train_auc"]}
        if imp is not None:
            details[cid].update(
                top_features=imp.head(15).round(4).to_dict(),
                gain_by_block=imp.groupby(imp.index.map(block_of)).sum().sort_values(ascending=False).round(4).to_dict(),
                zero_gain_features=int((imp == 0).sum()))
    hyp = {}
    for hid, h in cfg["hypotheses"].items():
        vd, evid = verdict(h, lifts, seed_sd, bcfg["targets"])
        hyp[hid] = {**h, "verdict": vd, "evidence": evid}
    return {"labels": lab, "candidates": list(cands), "results": results, "slices": slices,
            "gates": gates(results, slices, lifts, bcfg["targets"]), "targets": bcfg["targets"],
            "lifts": [{"policy": a, "reference": b, "lift": x[0], "low": x[1], "high": x[2]} for (a, b), x in lifts.items()],
            "seed_spread": seed_sd, "hypotheses": hyp, "calibration": calib, "details": details, "products": products,
            "sensitivity": sensitivity(pol, v, bcfg["sensitivity"])}


# --------------------------------------------------------------------------------------------------------- tracking
def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def log_mlflow(r: dict, cands: dict, data: TrainingData, cfg: dict) -> None:
    """One MLflow run per candidate (D80). Skipped, with a note, when MLflow is not installed."""
    try:
        import mlflow
    except ImportError:
        print("MLflow not installed: runs not tracked (the committed record is reports/experiments.json)")
        return
    tc = cfg["tracking"]
    mlflow.set_tracking_uri(tc["mlflow_uri"])
    mlflow.set_experiment(tc["experiment"])
    lifts = {(x["policy"], x["reference"]): x for x in r["lifts"]}
    commit = git_commit()
    for cid, c in cands.items():
        res, sl, g = r["results"][cid], r["slices"][cid], r["gates"][cid]
        with mlflow.start_run(run_name=cid):
            mlflow.log_params({**{k: str(v) for k, v in (c.get("params") or {}).items()},
                               "family": c.get("family", "lightgbm"), "stage": c["stage"], "variant": c["variant"],
                               "monotone": c["monotone"], "rounds": c["rounds"], "n_features": len(c["features"]),
                               "seed": cfg["seeds"][0]})
            mlflow.log_metrics({"cv_logloss": c["cv_logloss"], "cv_auc": c["cv_auc"], "cv_lift": c["cv_lift"],
                                "train_auc": c["train_auc"], "valid_auc": res["roc_auc"], "valid_brier": res["brier"],
                                "valid_profit_per_1000": res["profit_amount"],
                                "lift_vs_approve_all": lifts[(cid, APPROVE_ALL)]["lift"],
                                "lift_vs_scorecard_C": lifts[(cid, REF)]["lift"],
                                "lift_seed_sd": r["seed_spread"][cid]["sd"],
                                "default_among_approved": res["default_approved"],
                                "thin_approval_ratio": sl["thin_approval_ratio"],
                                "age_repayer_ratio": sl["age_band"]["repayer_ratio"],
                                "gender_repayer_ratio": sl["gender"]["repayer_ratio"],
                                "gates_passed": float(sum(v for k, v in g.items() if k != "all"))})
            mlflow.set_tags({"git_commit": commit, "phase": "5", "adr": "0007", "all_gates": str(g["all"]),
                             **data.fingerprints})


# ------------------------------------------------------------------------------------------------------------ report
def _pct(x, d=1):
    return f"{100 * x:.{d}f}%"


def _ok(b: bool) -> str:
    return "yes" if b else "**no**"


def _flag(v: float) -> str:
    return f"**{v:.2f}**" if v < 0.8 else f"{v:.2f}"


def write_markdown(r: dict, path: Path, tuning: dict, cfg: dict) -> None:
    res, sl, lab, tg, det = r["results"], r["slices"], r["labels"], r["targets"], r["details"]
    lift = {(x["policy"], x["reference"]): x for x in r["lifts"]}
    cands = r["candidates"]
    shown = [APPROVE_ALL, "rule_BC", "scorecard_A", "scorecard_B", REF, *cands]
    shown = [i for i in shown if i in res]
    e = r["economics"]

    def li(a, b):
        x = lift[(a, b)]
        return f"{x['lift']:+.1%} [{x['low']:+.1%}, {x['high']:+.1%}]"

    L = ["# Phase 5 experiments (validation fold)", "",
         "*Generated by `make experiments` (`credit_risk.models.experiments`); do not edit by hand. Protocol: ADR 0007; "
         "settings: `configs/phase5.yaml`, tuned settings `configs/gbm_params.json` (`make tune`); numbers: "
         f"`reports/experiments.json`. Fitted and tuned on the {r['rows']['train']:,} training-fold applicants "
         f"(5-fold person-grouped CV inside it), scored once on the {r['rows']['valid']:,} validation-fold applicants. "
         "The test fold is not read (D20, D63).*", "",
         "**What it answers:** whether gradient boosting beats the Phase 4 scorecard in money, what each data source and "
         "the age proxies are worth to it, and how each candidate stands against the gates of ADR 0006. Every policy "
         f"approves below the break-even {_pct(e['break_even'])} (margin {e['margin']:.0%}, LGD {e['lgd']:.0%}; D10); profit "
         "is per 1,000 of principal (D54); intervals are paired bootstrap 95% (D70). Each candidate is the seed-"
         f"{cfg['seeds'][0]} model, fixed in advance (D79).", "",
         "## Results", "",
         "| Policy | Features | Trees / setting | CV log-loss | ROC-AUC (valid) | Brier | Declined | Default among approved | Profit per 1,000 | Lift vs approve everyone [95% CI] | Lift vs scorecard C [95% CI] | Seed spread of lift (sd) |",
         "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for i in shown:
        m = res[i]
        auc = f"{m['roc_auc']:.4f}" if "roc_auc" in m else "—"
        brier = f"{m['brier']:.4f}" if "brier" in m else "—"
        if i in det:
            d, s = det[i], r["seed_spread"][i]
            trees = str(d["rounds"]) if d["rounds"] else ", ".join(f"{k}={v}" for k, v in d["params"].items())
            feats, cvl, sd = str(d["n_features"]), f"{d['cv_logloss']:.5f}", f"{100 * s['sd']:.2f} pts"
        else:
            feats, trees, cvl, sd = ("20" if i.startswith("scorecard") else "1" if i.startswith("rule") else "—"), "—", "—", "—"
        a1 = "—" if i == APPROVE_ALL else f"**{li(i, APPROVE_ALL)}**"
        a2 = li(i, REF) if (i, REF) in lift else "—"
        L.append(f"| {lab[i]} | {feats} | {trees} | {cvl} | {auc} | {brier} | {_pct(m['declined'])} | "
                 f"{_pct(m['default_approved'], 2)} | {m['profit_amount']:.1f} | {a1} | {a2} | {sd} |")
    L += ["", "## Pre-registered hypotheses (ADR 0007)", "",
          "| ID | Hypothesis | Comparison | Result [95% CI] | Verdict |", "| --- | --- | --- | --- | --- |"]
    for hid, h in r["hypotheses"].items():
        comp = f"{h['policy']} vs {h['reference']}" if "reference" in h else f"{h['policy']}, {len(cfg['seeds'])} seeds"
        L.append(f"| {hid} | {h['text']} | {comp} | {h['evidence']} | **{h['verdict']}** |")
    L += ["", "*Supported*: the interval lies on the stated side of zero (H2: the point reaches the target). "
          "*Inconclusive*: the interval includes zero. For the \"no cost\" and \"no gain\" hypotheses an interval "
          "that includes zero shows no significant difference, not equality, so the bound it still allows is given "
          "(D82).", "",
          "## Gates (D12, D13, D72, D73)", "",
          f"| Policy | Lift ≥ {tg['min_lift']:.0%} (D12) | Default among approved ≤ {_pct(tg['max_default_approved'])} (D13) | "
          "Thin-file profit ≥ approve everyone's (D72) | Thin / record approval ratio ≥ "
          f"{tg['min_thin_approval_ratio']:.2f} (D72) | Gender ratio among repayers ≥ {tg['min_repayer_ratio']} (D15) | "
          f"Age ratio among repayers ≥ {tg['min_repayer_ratio']} (D73) | All |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    base_thin = sl[APPROVE_ALL]["thin_file"]["profit_amount"]
    for i in shown:
        if i == APPROVE_ALL:
            continue
        g, s = r["gates"][i], sl[i]
        L.append(f"| {lab[i]} | {_ok(g['lift_d12'])} ({lift[(i, APPROVE_ALL)]['lift']:+.1%}) | "
                 f"{_ok(g['default_d13'])} ({_pct(res[i]['default_approved'], 2)}) | "
                 f"{_ok(g['thin_profit_d72'])} ({s['thin_file']['profit_amount']:.1f} vs {base_thin:.1f}) | "
                 f"{_ok(g['thin_ratio_d72'])} ({s['thin_approval_ratio']:.3f}) | {_ok(g['gender_d15'])} "
                 f"({s['gender']['repayer_ratio']:.2f}) | {_ok(g['age_d73'])} ({s['age_band']['repayer_ratio']:.2f}) | "
                 f"{'**yes**' if g['all'] else 'no'} |")
    L += ["", "## Ablations", "", "| Comparison | Profit lift [95% CI] |", "| --- | --- |"]
    for a, b in [tuple(x) for x in cfg["comparisons"]]:
        if (a, b) in lift:
            L.append(f"| {lab[a]} over {lab[b]} | {li(a, b)} |")
    L += ["", "## Seed spread (D79)", "",
          f"Each candidate refitted with seeds {', '.join(map(str, cfg['seeds']))}; the number of trees is fixed by the "
          "seed-42 cross-validation. The reported model is always the first seed.", "",
          "| Candidate | Lift per seed | Mean | Min – max | sd | ROC-AUC sd |", "| --- | --- | --- | --- | --- | --- |"]
    for c in cands:
        s = r["seed_spread"][c]
        L.append(f"| {lab[c]} | {', '.join(f'{x:+.2%}' for x in s['lifts'])} | {s['mean']:+.2%} | "
                 f"{s['min']:+.2%} – {s['max']:+.2%} | {100 * s['sd']:.2f} pts | {s['auc_sd']:.4f} |")
    L += ["", "## Calibration", "",
          "| Policy | Mean predicted vs observed | Calibration error (decile mean) | Thin-file predicted vs observed |",
          "| --- | --- | --- | --- |"]
    for i in shown:
        if i in r["calibration"]:
            c = r["calibration"][i]
            L.append(f"| {lab[i]} | {_pct(c['mean_pred'], 2)} vs {_pct(c['mean_obs'], 2)} | {100 * c['ece']:.2f} points | "
                     f"{_pct(c['thin_pred'], 2)} vs {_pct(c['thin_obs'], 2)} |")
    L += ["", "## Thin-file applicants and fairness", "",
          "| Policy | Thin file approved | Thin-file profit per 1,000 | Approval ratio thin / record | Gender ratio (plain / among repayers) | Age ratio (plain / among repayers) | Lowest-approval age band |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    for i in shown:
        s = sl[i]
        if i == APPROVE_ALL:
            continue
        a = s["age_band"]
        low = min(a["approval"], key=a["approval"].get)
        L.append(f"| {lab[i]} | {_pct(s['thin_file']['approved'])} | {s['thin_file']['profit_amount']:.1f} | "
                 f"{s['thin_approval_ratio']:.3f} | {_flag(s['gender']['approval_ratio'])} / {_flag(s['gender']['repayer_ratio'])} | "
                 f"{_flag(a['approval_ratio'])} / {_flag(a['repayer_ratio'])} | {low} ({_pct(a['approval'][low])}) |")
    prods = sorted({k for x in r["products"].values() for k in x})
    L += ["", "## Results per product (D24, D83)", "",
          "| Policy | " + " | ".join(f"{k}: approved / default among approved / profit per 1,000" for k in prods) + " |",
          "| --- | " + " | ".join("---" for _ in prods) + " |"]
    for i in shown:
        cells = []
        for k in prods:
            x = r["products"][i][k]
            dr = "—" if x["default_approved"] is None else _pct(x["default_approved"], 2)
            cells.append(f"{_pct(x['approved'])} / {dr} / {x['profit_amount']:.1f}")
        L.append(f"| {lab[i]} | " + " | ".join(cells) + " |")
    L += ["", "Applicants: " + ", ".join(f"{k} {r['products'][APPROVE_ALL][k]['applicants']:,}" for k in prods) + "."]
    gs = [c for c in cands if det[c].get("grid_results")]
    if gs:
        L += ["", "## Grid search, scikit-learn families (D81)", "",
              "Mean 5-fold CV log-loss inside the training fold for each setting; the lowest is chosen. A reduced-proxy "
              "variant reuses its full variant's setting.", "",
              "| Candidate | Setting | CV log-loss | Chosen |", "| --- | --- | --- | --- |"]
        for c in gs:
            for row in det[c]["grid_results"]:
                st = ", ".join(f"{k}={v}" for k, v in row["params"].items())
                L.append(f"| {lab[c]} | {st} | {row['logloss']:.5f} | {'yes' if row['params'] == det[c]['params'] else ''} |")
    sens, pols = r["sensitivity"], [i for i in shown if i != APPROVE_ALL]
    L += ["", "## Economics sensitivity (D71)", "",
          "Extra profit per 1,000 of principal over approving everyone (relative lift in brackets). Probability models "
          "move their cutoff to each break-even; the rule keeps its threshold.", "",
          "| Margin | LGD | Break-even | Approve everyone | " + " | ".join(lab[i] for i in pols) + " |",
          "| --- | --- | --- | --- | " + " | ".join("---" for _ in pols) + " |"]
    for row in sens:
        cells = [f"{row['gain'][i]:+.1f}" + (f" ({row['lift'][i]:+.0%})" if row["lift"][i] is not None else "")
                 for i in pols]
        star = " ◀ central" if abs(row["margin"] - e["margin"]) < 1e-9 and abs(row["lgd"] - e["lgd"]) < 1e-9 else ""
        L.append(f"| {row['margin']:.0%} | {row['lgd']:.0%} | {_pct(row['break_even'])} | "
                 f"{row['approve_all_profit']:.1f}{star} | " + " | ".join(cells) + " |")
    L += ["", "## What the models use", "",
          "Share of the total split gain, seed-42 model. Blocks: `application` (form), `application_bureau` (external "
          "scores and bureau-request counts on the form), `bureau`, and Home Credit's own history (`previous`, "
          "`installments`, `pos`, `credit_card`).", "",
          "| Candidate | Train ROC-AUC | CV ROC-AUC | Valid ROC-AUC | Features with zero gain | Gain by block |",
          "| --- | --- | --- | --- | --- | --- |"]
    for c in cands:
        d = det[c]
        if "gain_by_block" not in d:
            continue
        blocks = ", ".join(f"{b} {_pct(v)}" for b, v in d["gain_by_block"].items())
        L.append(f"| {lab[c]} | {d['train_auc']:.4f} | {d['cv_auc']:.4f} | {res[c]['roc_auc']:.4f} | "
                 f"{d['zero_gain_features']} | {blocks} |")
    top = det.get("gbm_C", {}).get("top_features", {})
    if top:
        L += ["", "Top 15 features of the stage C model (share of gain):", "", "| Feature | Gain share |", "| --- | --- |",
              *[f"| `{f}` | {_pct(v)} |" for f, v in top.items()]]
    L += ["", "## Tuning (D77)", "",
          f"One Optuna study ({tuning['trials']} trials, TPE, seed {tuning['seed']}) on "
          f"`{tuning['tuned_on']}`, objective: {tuning['objective']}. Best trial {tuning['best_trial']}: CV log-loss "
          f"{tuning['cv_logloss']:.5f}, CV ROC-AUC {tuning['cv_auc']:.4f}, out-of-fold profit lift "
          f"{tuning['cv_lift']:+.2%}, {tuning['rounds']} trees. Across trials, the rank correlation between CV log-loss "
          f"and out-of-fold lift is {tuning['logloss_vs_lift_spearman']:+.2f} (negative means lower log-loss, more "
          "profit) and with CV ROC-AUC "
          f"{tuning['logloss_vs_auc_spearman']:+.2f}. Every trial: `reports/tuning_trials.csv`.", "",
          "| Setting | Value |", "| --- | --- |",
          *[f"| `{k}` | {v:.4g} |" if isinstance(v, float) else f"| `{k}` | {v} |" for k, v in tuning["params"].items()],
          *[f"| `{k}` (fixed) | {v} |" for k, v in cfg["lightgbm"]["fixed"].items() if k not in ("verbose",)],
          "", "## Limits", "",
          "- One validation fold; the test fold is scored once, after Phase 6 chooses the candidate (D73 rule, D79).",
          "- LightGBM settings tuned once, on stage C with all features, and reused by every LightGBM candidate (D77); "
          "each chooses its own number of trees. The logistic regression and the MLP choose from small fixed grids (D81).",
          "- The cutoff is the break-even; the profit-optimal cutoff and the review band are Phase 7.",
          "- Calibration is measured, not corrected (D78); recalibration and SHAP reason codes are Phase 6.",
          "- The economics are placeholders (ADR 0002); see the sensitivity table (D71)."]
    Path(path).write_text("\n".join(L) + "\n")


# ---------------------------------------------------------------------------------------------------------------- run
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Fit and compare the Phase 5 candidates.")
    ap.add_argument("--only", choices=["fit", "evaluate"], default=None)
    ap.add_argument("--candidates", default=None, help="comma-separated IDs (default: all in the config)")
    ap.add_argument("--time-budget", type=float, default=None, help="seconds; fit step stops before overrunning")
    ap.add_argument("--person-keys", type=Path, default=None, help="parquet of SK_ID_CURR + person key (no interim)")
    ap.add_argument("--no-mlflow", action="store_true")
    ap.add_argument("--reports", type=Path, default=Path("reports"))
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(CONFIG.read_text())
    econ = Economics.load()
    ids = a.candidates.split(",") if a.candidates else list(cfg["candidates"])
    data = load_training_data(cfg["cv"], keys_path=a.person_keys)
    cands = fit_all(cfg, data, ids, econ, time_budget=a.time_budget)
    if a.only == "fit" or len(cands) < len(ids):
        return
    base_pol, base_lab = baselines(data, econ)
    r = evaluate(cands, base_pol, base_lab, data, cfg, econ)
    tuning = json.loads(PARAMS.read_text())
    r = {"economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": econ.break_even},
         "rows": {"train": int(len(data.train.y)), "valid": int(len(data.valid.y))},
         "fingerprints": data.fingerprints, "tuning": tuning, **r}
    (a.reports / "experiments.json").write_text(json.dumps(r, indent=1, default=float) + "\n")
    write_markdown(r, a.reports / "experiments.md", tuning, cfg)
    if not a.no_mlflow:
        log_mlflow(r, cands, data, cfg)
    for i in [REF, *cands]:
        x = next(z for z in r["lifts"] if z["policy"] == i and z["reference"] == APPROVE_ALL)
        print(f"{r['labels'][i]:>40}: AUC {r['results'][i]['roc_auc']:.4f}  lift {x['lift']:+.2%} "
              f"[{x['low']:+.2%}, {x['high']:+.2%}]  gates {r['gates'][i]['all']}")
    for hid, h in r["hypotheses"].items():
        print(f"  {hid}: {h['verdict']} ({h['evidence']})")


if __name__ == "__main__":
    main()
