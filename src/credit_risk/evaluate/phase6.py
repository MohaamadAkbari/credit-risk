"""Phase 6 evaluation: calibration, the choice among the eight candidates, and the audit of the chosen model on the
validation fold (ADR 0009, D90-D99; ADR 0010, D100-D103). The test fold is not read (D92).

    1. calibrate  D93: calibration of every candidate on its out-of-fold training predictions (and reported on
                  validation); a calibrator, fitted on out-of-fold predictions only, where the limits are exceeded
    2. choose     D91 / D73: the most profitable candidate; those whose paired 95% interval against it includes zero;
                  among them the highest age ratio among repayers
    3. explain    D94 / D95: TreeSHAP reason codes of the chosen model, five seeds
    4. audit      D96 / D97: fairness ratios with intervals, proxies by age band, slices, error analysis, economics

Every candidate is scored with the Phase 4 / 5 code (credit_risk.models.experiments.evaluate): the same profit, lifts,
intervals and gates. Benchmarks beside the chosen model: the stage C scorecard and the all-feature logistic regression
(D90). Slow parts (refits of the other seeds, SHAP values) are cached in data/models/phase6/eval/ and the run resumes
with --time-budget.

--rehearse runs everything on a random sample of the TRAINING fold the size of the validation fold, with out-of-fold
predictions standing in for validation predictions. It reads no validation data, so the pipeline can be tested before
all eight candidates exist (D103). Its outputs go to data/models/phase6/rehearsal/, never to reports/.

Outputs: reports/evaluation.md, reports/evaluation.json
Usage: python -m credit_risk.evaluate.phase6 [--rehearse] [--candidates ...] [--time-budget S]   (or: make evaluate)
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

from credit_risk.evaluate import audit
from credit_risk.evaluate import calibration as cal
from credit_risk.evaluate import reasons as rc
from credit_risk.evaluate.profit import Economics, contributions, paired_bootstrap_lift
from credit_risk.features.build import load_stage
from credit_risk.models import boost, gbm
from credit_risk.models.baselines import Fold
from credit_risk.models.experiments import _features, baselines, evaluate, git_commit
from credit_risk.models.oof import oof_path
from credit_risk.models.training import MODELS, TrainingData, load_training_data
from credit_risk.models.tune_boost import MODELS6, load_pickle, save_pickle

P5, P6 = Path("configs/phase5.yaml"), Path("configs/phase6.yaml")
BENCHMARKS = ("logreg_C",)                       # D90; the stage C scorecard comes with the baselines
REF = "scorecard_C"
SLICES = ("income_type", "age_band", "gender", "product", "thin_file", "education", "region_rating", "ext_scores")


# ------------------------------------------------------------------------------------------------------------ load
def candidate_ids(p6: dict) -> list[str]:
    return [*p6["lightgbm_candidates"], *p6["candidates"]]


def load_candidates(p5: dict, p6: dict, ids: list[str]) -> dict:
    """Every candidate (and benchmark) in the Phase 5 result format, with its out-of-fold training predictions."""
    tuned = json.loads(Path("configs/gbm_params.json").read_text())["params"]
    out = {}
    for cid in ids:
        if cid in p6["candidates"]:
            r = load_pickle(MODELS6 / f"{cid}.pkl")
            if r is None or set(r.get("valid_pred", {})) != set(p5["seeds"]):
                raise RuntimeError(f"{cid} is not fitted yet: run `make fit-boost`")
        else:
            r = load_pickle(MODELS / f"{cid}.pkl")
            r.setdefault("family", "lightgbm")
            if r["family"] == "lightgbm":
                r.setdefault("params", dict(tuned))
            r["oof"] = np.load(oof_path(cid)) if oof_path(cid).exists() else None
        out[cid] = r
    return out


def rehearsal_data(data: TrainingData, cands: dict, seeds: list, n: int, seed: int = 42) -> TrainingData:
    """A training-fold sample of size n posing as the validation fold, with out-of-fold predictions as its predictions."""
    rng = np.random.default_rng(seed)
    rows = np.sort(rng.choice(len(data.train.y), size=n, replace=False))
    tr = data.train
    au = load_stage("audit").loc[tr.X.index[rows]]
    valid = Fold(tr.X.iloc[rows], tr.y[rows], tr.amount[rows], au)
    for c in cands.values():
        c["valid_pred"] = {s: c["oof"][rows] for s in seeds}
    return TrainingData(tr, valid, data.cv_fold, data.manifest, data.fingerprints)


# ------------------------------------------------------------------------------------------------------- calibrate
def calibrate(cands: dict, ids: list[str], data: TrainingData, limits: dict, seeds: list) -> dict:
    """D93 for every candidate. A candidate over the limits gets the calibrator chosen on out-of-fold predictions;
    its validation predictions (every seed) are replaced by calibrated ones. Returns the record."""
    tr_audit = load_stage("audit").loc[data.train.X.index]
    groups_tr = _groups(tr_audit)
    groups_va = _groups(data.valid.audit)
    rec = {}
    for cid in ids:
        c = cands[cid]
        oof = c["oof"]
        s = cal.summary(oof, data.train.y)
        need, why = cal.needs_correction(s, limits["max_decile_error"], limits["max_mean_error"])
        r = {"oof": _short(s), "oof_groups": {k: cal.by_group(oof, data.train.y, g) for k, g in groups_tr.items()},
             "corrected": need, "why": why}
        if need:
            calib, info = cal.choose_calibrator(oof, data.train.y, data.cv_fold)
            r.update(info)
            honest = _cross_fitted(info["chosen"], oof, data.train.y, data.cv_fold)
            r["oof_after"] = _short(cal.summary(honest, data.train.y))
            c["raw_valid_pred"] = c["valid_pred"]
            c["valid_pred"] = {s_: calib(p) for s_, p in c["valid_pred"].items()}
            c["calibrator"] = calib
        pv = c["valid_pred"][seeds[0]]
        r["valid"] = _short(cal.summary(pv, data.valid.y))
        r["valid_groups"] = {k: cal.by_group(pv, data.valid.y, g) for k, g in groups_va.items()}
        rec[cid] = r
    return rec


def _short(s: dict) -> dict:
    return {k: v for k, v in s.items() if k != "deciles"} | {"deciles": s["deciles"]}


def _cross_fitted(method, oof, y, cv_fold):
    out = np.empty_like(oof)
    for k in np.unique(cv_fold):
        m = cv_fold == k
        out[m] = cal.Calibrator(method).fit(oof[~m], y[~m])(oof[m])
    return out


def _groups(au: pd.DataFrame) -> dict:
    return {"thin_file": au.THIN_FILE.map({True: "thin file", False: "bureau record"}).to_numpy(dtype=object),
            "age_band": au.AGE_BAND.to_numpy(dtype=object), "product": au.CONTRACT_TYPE.to_numpy(dtype=object)}


# ---------------------------------------------------------------------------------------------------------- choose
def choose(r: dict, ids: list[str], data: TrainingData, econ: Economics, reps: int, seed: int) -> dict:
    """D73 rule, as D91 fixes it: (1) the most profitable candidate; (2) the candidates whose paired 95% interval of the
    profit lift against it includes zero; (3) among them, the highest age ratio among repayers."""
    v = data.valid
    prof = {i: r["results"][i]["profit_amount"] for i in ids}
    best = max(ids, key=lambda i: (prof[i], i))
    approve = {i: r["approve"][i] for i in ids}
    contrib = {i: contributions(approve[i], v.y, v.amount, econ.margin, econ.lgd) for i in ids}
    lifts = paired_bootstrap_lift(contrib, [(i, best) for i in ids if i != best], reps, seed)
    rows = []
    for i in ids:
        lo, hi = (0.0, 0.0) if i == best else lifts[(i, best)][1:]
        level = i == best or lo <= 0 <= hi
        rows.append({"id": i, "profit_amount": prof[i], "lift_vs_best": 0.0 if i == best else lifts[(i, best)][0],
                     "low": lo, "high": hi, "level": bool(level),
                     "age_repayer_ratio": r["slices"][i]["age_band"]["repayer_ratio"]})
    level = [x for x in rows if x["level"]]
    chosen = max(level, key=lambda x: (x["age_repayer_ratio"], -ids.index(x["id"])))["id"]
    return {"best": best, "chosen": chosen, "table": rows}


# --------------------------------------------------------------------------------------------------------- explain
def seed_models(cid: str, c: dict, data: TrainingData, p5: dict, budget) -> dict | None:
    """The chosen candidate's model for every seed (refitted when Phase 5 or fit-boost kept only the first seed).
    Cached; returns None if the time budget ran out."""
    path = MODELS6 / "eval" / f"seed_models_{cid}.pkl"
    cache = load_pickle(path) or {}
    seeds = p5["seeds"]
    cache[seeds[0]] = c["model"]
    for s in seeds[1:]:
        if s in cache and getattr(cache[s], "fitted", True):
            continue
        kept = (c.get("fits") or {}).get(s)
        if kept is not None:
            cache[s] = kept
            continue
        if not budget():
            save_pickle(path, cache)
            return None
        if c["family"] == "lightgbm":
            shapes = pd.read_csv("configs/feature_shapes.csv").set_index("feature").monotone.to_dict()
            feats, mono = _features(p5["candidates"][cid], p5, data, shapes)
            m = gbm.GBM(feats, gbm.params(p5["lightgbm"], c["params"], s, mono), c["rounds"]).fit(data.train.X,
                                                                                                    data.train.y)
        else:
            m = cache.get(s) or boost.BoostModel(c["family"], c["features"], c["model"].params, c["rounds"], s,
                                                 c["model"].chunk, tag=c["model"].tag)
            d = boost.lib(m.lib).dataset(data.train.X[m.features], data.train.y)
            while not m.fitted and budget():
                m.fit_step(data.train.X, data.train.y, d)
            if not m.fitted:
                cache[s] = m
                save_pickle(path, cache)
                return None
        cache[s] = m
        save_pickle(path, cache)
    return {s: cache[s] for s in seeds}


def shap_values(cid: str, models: dict, X: pd.DataFrame, declined: np.ndarray, tag: str, budget) -> dict | None:
    """Seed 42: SHAP values of every applicant; other seeds: of the declined applicants only. Cached per seed."""
    out = {}
    for k, (s, m) in enumerate(models.items()):
        path = MODELS6 / "eval" / f"shap_{tag}_{cid}_{s}.parquet"
        if path.exists():
            out[s] = pd.read_parquet(path)
            continue
        if not budget():
            return None
        rows = X if k == 0 else X[declined]
        c = rc.contributions(m, rows).astype("float32")
        path.parent.mkdir(parents=True, exist_ok=True)
        c.to_parquet(path)
        out[s] = c
    return out


# ----------------------------------------------------------------------------------------------------------- slices
def slice_values(X: pd.DataFrame, au: pd.DataFrame) -> dict:
    ext = X[["EXT_SOURCE_1", "EXT_SOURCE_2", "EXT_SOURCE_3"]].notna().sum(axis=1)
    return {"income_type": X.NAME_INCOME_TYPE.astype(object).to_numpy(),
            "age_band": au.AGE_BAND.to_numpy(dtype=object), "gender": au.GENDER.to_numpy(dtype=object),
            "product": au.CONTRACT_TYPE.to_numpy(dtype=object),
            "thin_file": au.THIN_FILE.map({True: "thin file", False: "bureau record"}).to_numpy(dtype=object),
            "education": X.NAME_EDUCATION_TYPE.astype(object).to_numpy(),
            "region_rating": X.REGION_RATING_CLIENT.astype("Int64").astype(str).to_numpy(dtype=object),
            "ext_scores": (ext.astype(str) + " of 3 external scores").to_numpy(dtype=object)}


def error_context(X: pd.DataFrame, au: pd.DataFrame, train_X: pd.DataFrame) -> pd.DataFrame:
    """D107: the attributes each error case is described by. Cut points come from the TRAINING fold."""
    ext_n = X[["EXT_SOURCE_1", "EXT_SOURCE_2", "EXT_SOURCE_3"]].notna().sum(axis=1)
    q = train_X.EXT_SOURCE_MEAN.quantile([1 / 3, 2 / 3]).to_numpy()
    em = X.EXT_SOURCE_MEAN.to_numpy()
    level = np.select([np.isnan(em), em < q[0], em < q[1]], ["none", "low (bottom third)", "middle third"],
                      "high (top third)")
    lq = train_X.AMT_CREDIT.quantile([0.25, 0.5, 0.75]).to_numpy()
    amt = X.AMT_CREDIT.to_numpy()
    loan = np.select([amt < lq[0], amt < lq[1], amt < lq[2]], ["smallest quarter", "second quarter", "third quarter"],
                     "largest quarter")
    prior = np.where(X.PREV_APPROVED_COUNT.fillna(0).to_numpy() > 0, "earlier Home Credit loans",
                     "no earlier Home Credit loan")
    return pd.DataFrame({"external_scores_available": (ext_n.astype(str) + " of 3").to_numpy(),
                         "external_score_level": level,
                         "bureau_record": au.THIN_FILE.map({True: "thin file", False: "bureau record"}).to_numpy(),
                         "product": au.CONTRACT_TYPE.to_numpy(dtype=object), "earlier_home_credit": prior,
                         "loan_size": loan, "income_type": X.NAME_INCOME_TYPE.astype(object).to_numpy(),
                         "age_band": au.AGE_BAND.to_numpy(dtype=object)}, index=X.index)


def environment() -> dict:
    """Where the report was produced (D104, D108)."""
    libs = ["numpy", "pandas", "scikit-learn", "lightgbm", "xgboost", "catboost", "optuna"]
    return {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
            **{p: metadata.version(p) for p in libs}}


def log_mlflow(out: dict, cands: dict, cid: str, data: TrainingData, p5: dict) -> None:
    """D108: one MLflow run for the chosen model (experiment p01-credit-risk-phase6)."""
    try:
        import mlflow
    except ImportError:
        print("MLflow not installed: run not tracked (the committed record is reports/evaluation.json)")
        return
    mlflow.set_tracking_uri(p5["tracking"]["mlflow_uri"])
    mlflow.set_experiment("p01-credit-risk-phase6")
    c, res = cands[cid], out["results"][cid]
    lift = {(x["policy"], x["reference"]): x for x in out["lifts"]}
    with mlflow.start_run(run_name=f"{cid} (chosen, D105)"):
        mlflow.log_params({**{k: str(v) for k, v in (c.get("params") or {}).items()}, "family": c["family"],
                           "rounds": c["rounds"], "n_features": len(c["features"]), "seed": p5["seeds"][0],
                           "calibrated": out["calibration"][cid]["corrected"]})
        mlflow.log_metrics({"cv_logloss": c["cv_logloss"], "valid_auc": res["roc_auc"], "valid_brier": res["brier"],
                            "valid_profit_per_1000": res["profit_amount"],
                            "lift_vs_approve_all": lift[(cid, "approve_all")]["lift"],
                            "lift_vs_scorecard_C": lift[(cid, REF)]["lift"], "declined": res["declined"],
                            "default_among_approved": res["default_approved"],
                            "age_repayer_ratio": out["fairness"][cid]["age_band"]["repayer_ratio"],
                            "gender_repayer_ratio": out["fairness"][cid]["gender"]["repayer_ratio"],
                            "share_flagged_d53": out["reasons"]["share_flagged"]})
        mlflow.set_tags({"git_commit": git_commit(), "phase": "6", "adrs": "0009, 0010, 0011", "chosen": "true",
                         **{f"env_{k}": str(v) for k, v in out["environment"].items()}, **data.fingerprints})
    print("MLflow run logged (experiment p01-credit-risk-phase6)")


# -------------------------------------------------------------------------------------------------------------- run
def run(rehearse: bool, ids: list[str] | None, time_budget: float | None, out_dir: Path,
        track: bool = False) -> dict | None:
    start = time.time()

    def budget(need: float = 60.0) -> bool:
        return time_budget is None or time.time() - start + need <= time_budget

    p5, p6 = yaml.safe_load(P5.read_text()), yaml.safe_load(P6.read_text())
    bcfg = yaml.safe_load(Path("configs/baselines.yaml").read_text())
    econ, seeds = Economics.load(), p5["seeds"]
    ids = ids or candidate_ids(p6)
    data = load_training_data(p5["cv"])
    cands = load_candidates(p5, p6, ids + ([] if rehearse else list(BENCHMARKS)))
    if rehearse:
        data = rehearsal_data(data, {i: cands[i] for i in ids}, seeds, n=46_133)
        base_pol, base_lab = baselines(data, econ, models_dir=MODELS6 / "rehearsal")
    else:
        base_pol, base_lab = baselines(data, econ)
    v = data.valid

    calib = calibrate(cands, ids, data, p6["calibration"], seeds)              # 1. D93
    cfg = {**p5, "comparisons": p6["comparisons"], "hypotheses": {} if rehearse else p6["hypotheses"]}
    r = evaluate(cands, base_pol, base_lab, data, cfg, econ)                   # the Phase 4/5 scoring
    be = econ.break_even
    r["approve"] = {i: (cands[i]["valid_pred"][seeds[0]] < be) for i in cands}
    pick = choose(r, ids, data, econ, bcfg["evaluation"]["bootstrap_reps"], bcfg["evaluation"]["seed"])   # 2. D91
    frozen = p6.get("frozen_choice")
    if not rehearse and frozen and pick["chosen"] != frozen:                    # D105
        raise RuntimeError(f"the D73 rule now chooses {pick['chosen']}, but {frozen} is frozen (D105): something "
                           "changed in the candidates or the data; investigate before going on")
    cid = pick["chosen"]
    c = cands[cid]
    p = c["valid_pred"][seeds[0]]
    declined = p >= be

    models = seed_models(cid, c, data, p5, lambda: budget(90))                 # 3. D94
    if models is None:
        print("time budget reached while refitting seeds; run again to continue")
        return None
    tag = "rehearsal" if rehearse else "valid"
    sh = shap_values(cid, models, v.X, declined, tag, lambda: budget(120))
    if sh is None:
        print("time budget reached while computing SHAP values; run again to continue")
        return None
    gm = rc.GroupMap.from_config(yaml.safe_load(Path("configs/reason_codes.yaml").read_text()), data.manifest)
    G = rc.group_matrix(sh[seeds[0]], v.X, gm)
    reasons, flagged = rc.decline_reasons(G, gm, k=bcfg["scorecard"]["reasons_per_decline"])
    with_edu, _ = rc.decline_reasons(G, gm, k=bcfg["scorecard"]["reasons_per_decline"], also_show=("education",))
    tops = [rc.top_reason(reasons)[declined]]
    for s in seeds[1:]:
        Gs = rc.group_matrix(sh[s], v.X[declined], gm)
        tops.append(rc.top_reason(rc.decline_reasons(Gs, gm, k=4)[0]))
    reason_rec = {**rc.reason_stats(reasons, flagged, declined, with_edu, watch=("education",)),
                  "seed_agreement": rc.top_reason_agreement([np.asarray(t) for t in tops],
                                                            np.ones(int(declined.sum()), bool))}

    au = v.audit                                                               # 4. D96 / D97
    shown = [cid, REF, *[b for b in BENCHMARKS if b in cands]]
    fair = {}
    for i in shown:
        a = np.asarray(r["approve"][i] if i in r["approve"] else base_pol[i][0], dtype=bool)
        fair[i] = {"gender": audit.group_ratios(a, v.y, au.GENDER), "age_band": audit.group_ratios(a, v.y, au.AGE_BAND),
                   "under_25_vs": audit.pairwise_ratios(a, v.y, au.AGE_BAND, "<25")}
    proxy_src = G.copy()                      # D96 by reason group; the two date features straight from SHAP, since
    for f in ("DAYS_ID_PUBLISH", "DAYS_REGISTRATION"):   # Phase 7 put each in a one-feature named group (D117)
        if f not in proxy_src and f in sh[seeds[0]]:
            proxy_src[f] = sh[seeds[0]][f].to_numpy(dtype="float64")
    proxy_cols = [g for g in ("external_scores", "employment", "DAYS_ID_PUBLISH", "DAYS_REGISTRATION") if g in proxy_src]
    proxies = audit.proxy_by_group(proxy_src, au.AGE_BAND, proxy_cols)
    org = sh[seeds[0]].get("ORGANIZATION_TYPE")
    xna = v.X.ORGANIZATION_TYPE.astype(str).eq("XNA").to_numpy()
    proxy_rec = {"mean_by_band": proxies.round(4).to_dict(orient="index"),
                 "xna_share_by_band": pd.Series(xna).groupby(au.AGE_BAND.to_numpy()).mean().round(4).to_dict(),
                 "organization_type_xna_mean": None if org is None else float(org[xna].mean()),
                 "organization_type_other_mean": None if org is None else float(org[~xna].mean())}
    sv = slice_values(v.X, au)
    slices = {}
    for i in shown:
        pi = cands[i]["valid_pred"][seeds[0]] if i in cands else base_pol[i][1]
        a = np.asarray(r["approve"][i] if i in r["approve"] else base_pol[i][0], dtype=bool)
        slices[i] = {k: audit.slice_table(a, v.y, v.amount, pi, sv[k], econ.margin, econ.lgd).to_dict(orient="records")
                     for k in SLICES}
    errors = audit.error_cases(p, v.y, ~declined, G, context=error_context(v.X, au, data.train.X))      # D107
    cal_groups = {}                                                                                    # D106
    for i in shown:
        pi = cands[i]["valid_pred"][seeds[0]] if i in cands else base_pol[i][1]
        cal_groups[i] = {k: audit.calibration_by_group(pi, v.y, sv[k])
                         for k in ("gender", "age_band", "income_type", "region_rating", "thin_file", "product")}
    out = {"mode": "rehearsal" if rehearse else "validation", "environment": environment(),
           "economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": be},
           "rows": {"train": int(len(data.train.y)), "valid": int(len(v.y))}, "fingerprints": data.fingerprints,
           "candidates": ids, "calibration": calib, "choice": pick,
           **{k: r[k] for k in ("labels", "results", "gates", "lifts", "hypotheses", "seed_spread", "products",
                                "sensitivity", "targets", "details")},
           "fairness": fair, "calibration_by_group": cal_groups, "proxies": proxy_rec, "slices": slices,
           "reasons": reason_rec,
           "errors": {k: (x.to_dict(orient="records") if isinstance(x, pd.DataFrame) else x) for k, x in errors.items()},
           "decline_rate_cap": econ_cap()}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "evaluation.json").write_text(json.dumps(out, indent=1, default=_default) + "\n")
    from credit_risk.evaluate.phase6_report import write_markdown
    write_markdown(out, out_dir / "evaluation.md")
    print(f"chosen: {cid} ({r['labels'][cid]}); most profitable: {pick['best']}; report -> {out_dir}/evaluation.md")
    if track and not rehearse:
        log_mlflow(out, cands, cid, data, p5)
    return out


def econ_cap() -> float:
    return float(yaml.safe_load(Path("configs/economics.yaml").read_text())["guardrails"]["max_decline_rate"])


def _default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return str(o)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Phase 6 evaluation (ADR 0009).")
    ap.add_argument("--rehearse", action="store_true", help="training-fold sample with out-of-fold predictions")
    ap.add_argument("--candidates", default=None, help="comma-separated IDs (default: the eight of configs/phase6.yaml)")
    ap.add_argument("--time-budget", type=float, default=None)
    ap.add_argument("--reports", type=Path, default=None, help="output folder (default: reports/; rehearsal: its own)")
    ap.add_argument("--no-mlflow", action="store_true", help="do not log the MLflow run of the chosen model (D108)")
    a = ap.parse_args(argv)
    if not a.rehearse and a.candidates:
        raise SystemExit("--candidates is for --rehearse only: the validation run scores all eight together (D91)")
    out_dir = a.reports or (MODELS6 / "rehearsal" if a.rehearse else Path("reports"))
    run(a.rehearse, a.candidates.split(",") if a.candidates else None, a.time_budget, out_dir, track=not a.no_mlflow)


if __name__ == "__main__":
    main()
