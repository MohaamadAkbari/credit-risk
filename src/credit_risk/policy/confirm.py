"""Step 6: the frozen policy on the validation fold (ADR 0012, D111, D118, D119, D124, D126; table written beforehand in
docs/19_phase7_preregistered_results.md). Nothing here changes a setting: the cutoff and the band's gain threshold
are applied as numbers, and the shares they produce are measured.

    apply_frozen   approve / review / decline from the frozen settings (D111: probabilities and money thresholds)
    shap_values    exact SHAP values of one seed's model on validation (Phase 6's Mac-computed cache when present)
    reasons_gate   D126: every possible decline (auto-declines and every reviewed file) has a shown, named reason
    gaps           out of fold beside validation: a gap is a difference larger than the validation half-width
    equal_decline  D118: LightGBM C and XGBoost C at the same decline rate as CatBoost, age ratio compared (paired)
    confirm        all of the above -> the `valid` block of reports/decision_policy.json
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.evaluate import reasons as rc
from credit_risk.features.build import load_stage
from credit_risk.models.tune_boost import MODELS6
from credit_risk.policy import experiments as ex
from credit_risk.policy import metrics as mt
from credit_risk.policy.data import MODELS7, PolicyData, load_fold, model_record
from credit_risk.policy.rules import (
    APPROVE,
    DECLINE,
    REVIEW,
    PolicyEconomics,
    apply_band,
    base_approve,
    codes,
    review_gain,
)

SEEDS = (42, 7, 123, 2024, 31337)


def apply_frozen(d: PolicyData, e: PolicyEconomics, pol: dict) -> dict:
    """The frozen policy on new data: approve below the cutoff; review files whose expected money gain reaches the
    threshold, and every bureau-led decline (D116); decline the rest."""
    a = base_approve(d.p, pol["cutoff"])
    gain = review_gain(d.p, a, e.margin, e) * d.amount
    forced = None if d.flagged is None or pol["d53_rule"] != "review" else (d.flagged & ~a)
    band = apply_band(gain, pol["band_gain_threshold"], forced)
    return {"code": codes(a, band), "approve": a, "band": band, "gain": gain,
            "forced": np.zeros(len(a), bool) if forced is None else forced}


def shap_values(ids: np.ndarray, record: dict, seed: int, X: pd.DataFrame) -> pd.DataFrame:
    """Per-feature SHAP values of one seed's model for `ids`: Phase 6's validation cache first (computed on the Mac,
    D104), then the missing rows computed with that seed's model and cached in data/models/phase7/."""
    parts = []
    p6 = MODELS6 / "eval" / f"shap_valid_cat_C_{seed}.parquet"
    if p6.exists():
        parts.append(pd.read_parquet(p6))
    p7 = MODELS7 / f"shap_valid_cat_C_{seed}.parquet"
    if p7.exists():
        parts.append(pd.read_parquet(p7))
    have = pd.concat(parts) if parts else None
    missing = ids if have is None else np.setdiff1d(ids, have.index.to_numpy())
    if len(missing):
        model = record["model"] if seed == SEEDS[0] else record["fits"][seed]
        new = rc.contributions(model, X.loc[missing]).astype("float32")
        old = pd.read_parquet(p7) if p7.exists() else None
        p7.parent.mkdir(parents=True, exist_ok=True)
        (new if old is None else pd.concat([old, new])).to_parquet(p7)
        have = new if have is None else pd.concat([have, new])
    have = have[~have.index.duplicated()]
    return have.loc[ids]


def reasons_gate(C: pd.DataFrame, X: pd.DataFrame, gm: rc.GroupMap, k: int = 4) -> tuple[dict, np.ndarray]:
    """D126 over every file that can end in a decline; also returns each file's top reason."""
    G = rc.group_matrix(C, X.loc[C.index], gm)
    reasons, flagged = rc.decline_reasons(G, gm, k=k)
    n = np.array([len(x) for x in reasons])
    hidden = [g for g in G.columns if not gm.is_shown(g)]
    cites_hidden = np.array([any(g in hidden for g in x) for x in reasons])
    top = rc.top_reason(reasons)
    return {"files": int(len(reasons)), "share_with_reason": float((n > 0).mean()), "mean_reasons": float(n.mean()),
            "citing_hidden": int(cites_hidden.sum()), "share_flagged": float(np.mean(flagged)),
            "top_reason_share": pd.Series(top[top != ""]).value_counts(normalize=True).round(4).head(8).to_dict(),
            "pass": bool((n > 0).all() and not cites_hidden.any())}, top


def _half_width(p: float, n: int) -> float:
    return 1.96 * float(np.sqrt(max(p * (1 - p), 1e-12) / n))


def gaps(oof: dict, val: dict, ci: dict, n_valid: int) -> list[dict]:
    """Out of fold beside validation. A gap: the out-of-fold value lies outside validation's 95% interval (bootstrap
    where available, otherwise a binomial half-width around the validation share)."""
    rows = []
    def add(name, o, v, lo=None, hi=None, share=True):
        if lo is None:
            h = _half_width(v, n_valid) if share else 0.0
            lo, hi = v - h, v + h
        rows.append({"measure": name, "oof": o, "valid": v, "low": lo, "high": hi, "gap": bool(not lo <= o <= hi)})
    add("lift", oof["lift"], val["lift"], *ci["lift"])
    add("age_ratio", oof["age_band"]["repayer_ratio"], val["age_band"]["repayer_ratio"], *ci["age"])
    add("gender_ratio", oof["gender"]["repayer_ratio"], val["gender"]["repayer_ratio"], *ci["gender"])
    for k in ("declined", "reviewed", "default_auto_approved"):
        add(k, oof[k], val[k])
    return rows


def cutoff_for_decline(p: np.ndarray, rate: float) -> float:
    """The two-way cutoff at which a share `rate` of applicants is declined (p >= cutoff)."""
    s = np.sort(np.asarray(p, dtype="float64"))[::-1]
    k = int(round(rate * len(s)))
    return float(s[k - 1]) if k > 0 else float(s[0]) + 1e-9


def equal_decline(d: PolicyData, e: PolicyEconomics, rate: float, preds: dict, reps: int, seed: int) -> dict:
    """D118: each model's two-way policy at the same validation decline rate; the age ratio among repayers of
    LightGBM C and XGBoost C minus CatBoost C's, with paired bootstrap intervals; profit lift beside it."""
    out, contrib = {}, {}
    g = ex.groups(d)
    for name, p in preds.items():
        t = cutoff_for_decline(p, rate)
        code = np.where(p < t, APPROVE, DECLINE)
        s = mt.summary(code, d.y, d.amount, e, d.thin, g["age_band"], g["gender"])
        contrib[name] = mt.contributions(code, d.y, d.amount, e)
        out[name] = {"cutoff": t, "declined": s["declined"], "lift": s["lift"],
                     "age_ratio": s["age_band"]["repayer_ratio"]}
    for name in preds:
        if name == "cat_C":
            continue
        a, b = contrib[name], contrib["cat_C"]
        out[name]["age_diff_vs_cat_C"] = out[name]["age_ratio"] - out["cat_C"]["age_ratio"]
        out[name]["age_diff_ci"] = mt.paired_difference(a, b, d.y, reps, seed, what="age", age_band=g["age_band"])
        out[name]["profit_vs_cat_C_ci"] = mt.paired_difference(a, (b[0], b[1]), d.y, reps, seed)
        lo, hi = out[name]["age_diff_ci"]
        out[name]["verdict"] = "better" if lo > 0 else "worse" if hi < 0 else "level"
    return out


def confirm(cfg: dict, e: PolicyEconomics, oof: dict, flagged_min_pd: float) -> dict:
    pol = cfg["frozen_policy"]
    e = e.with_(catch_model=pol["catch_model"], false_decline=pol["false_decline"])
    rec = model_record(pol["model"])
    d = load_fold("valid", pol["model"], seed=pol["seed"], record=rec)
    X = load_stage("C")
    gm = rc.GroupMap.from_config(yaml.safe_load(Path("configs/reason_codes.yaml").read_text()),
                                 json.loads(Path("configs/feature_manifest.json").read_text()))
    # D53 flags from the seed 42 model's SHAP values (Phase 6's validation cache, out of sample)
    risky = d.ids[d.p >= flagged_min_pd]
    C = shap_values(risky, rec, 42, X)
    _, fl = rc.decline_reasons(rc.group_matrix(C, X.loc[risky], gm), gm, k=4)
    d.flagged = pd.Series(fl, index=risky).reindex(d.ids, fill_value=False).to_numpy(dtype=bool)

    res = apply_frozen(d, e, pol)
    code = res["code"]
    s = ex.summarize(d, code, e)
    split = ex.band_split(d, {**res, "approve": res["approve"]}, e)
    prof, appr = mt.contributions(code, d.y, d.amount, e, p=d.p)
    base = mt.contributions(np.full(len(d), APPROVE), d.y, d.amount, e)[0]
    g = ex.groups(d)
    reps, seed = cfg["bootstrap"]["reps"], cfg["bootstrap"]["seed"]
    ci = mt.bootstrap({"frozen": (prof, appr, base)}, d.y, d.amount, g["age_band"], g["gender"], reps, seed)["frozen"]
    bcfg = yaml.safe_load(Path("configs/baselines.yaml").read_text())
    gates = mt.gates(s, bcfg["targets"], cfg["fallback_age_ratio"], pol["decline_cap"],
                     cfg["gates"]["decline_cap_tolerance"])
    sens = {}
    for f in (0.05, 0.10):
        sf = ex.summarize(d, code, e.with_(false_decline=f))
        sens[str(f)] = {"lift": sf["lift"], "age_ratio": sf["age_band"]["repayer_ratio"], "declined": sf["declined"]}

    # D126: every file that can end in a decline: auto-declines and every reviewed file
    can_decline = d.ids[(code == DECLINE) | (code == REVIEW)]
    C42 = shap_values(can_decline, rec, 42, X)
    rg, top42 = reasons_gate(C42, X, gm)
    gates["reasons_d126"] = rg["pass"]
    # top-reason stability across the five seeds, on the same files
    tops = [top42]
    for sd in SEEDS[1:]:
        tops.append(reasons_gate(shap_values(can_decline, rec, sd, X), X, gm)[1])
    rg["seed_agreement"] = rc.top_reason_agreement([np.asarray(t) for t in tops], np.ones(len(top42), bool))

    # D118
    preds = {"cat_C": d.p, **{b: np.asarray(model_record(b)["valid_pred"][pol["seed"]], dtype="float64")
                              for b in cfg["benchmarks"]}}
    d118 = equal_decline(d, e, s["declined"], preds, reps, seed)

    key = oof["policies"]["three_way_decline_10_d53"]
    return {"rows": int(len(d)), "observed_default": float(d.y.mean()), "mean_pd": float(d.p.mean()),
            "summary": s, "ci": ci, "gates": gates, "split": split,
            "d53": {"forced": float(res["forced"].mean()), "share_of_declines_flagged":
                    float((d.flagged & ~res["approve"]).sum() / max((~res["approve"]).sum(), 1))},
            "false_decline_sensitivity": sens, "reasons": rg,
            "gaps": gaps(key["summary"], s, ci, len(d)), "d118": d118,
            "fingerprint": pol["fingerprint"]}
