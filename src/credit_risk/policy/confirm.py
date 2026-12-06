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


def _share_n(s: dict, key: str, n: int) -> int:
    """The number of applicants a share is measured over: default among auto-approved is a rate over the
    auto-approved, the other shares over all applicants."""
    return max(int(round(n * s["auto_approved"])), 1) if key == "default_auto_approved" else n


def gaps(oof: dict, val: dict, ci: dict, n_valid: int) -> list[dict]:
    """Out of fold beside validation. A gap: the out-of-fold value lies outside validation's 95% interval (bootstrap
    where available, otherwise a binomial half-width around the validation share, over its own denominator)."""
    rows = []

    def add(name, o, v, lo=None, hi=None, n=None):
        if lo is None:
            h = _half_width(v, n)
            lo, hi = v - h, v + h
        rows.append({"measure": name, "oof": o, "valid": v, "low": lo, "high": hi, "gap": bool(not lo <= o <= hi)})
    add("lift", oof["lift"], val["lift"], *ci["lift"])
    add("age_ratio", oof["age_band"]["repayer_ratio"], val["age_band"]["repayer_ratio"], *ci["age"])
    add("gender_ratio", oof["gender"]["repayer_ratio"], val["gender"]["repayer_ratio"], *ci["gender"])
    for k in ("declined", "reviewed", "default_auto_approved"):
        add(k, oof[k], val[k], n=_share_n(val, k, n_valid))
    return rows


def differences(test: dict, test_ci: dict, n_test: int, val: dict, val_ci: dict, n_valid: int) -> list[dict]:
    """Two-sample comparison of the test fold with validation: the difference and its 95% interval from BOTH folds'
    noise (bootstrap half-widths for lift and ratios, binomial for shares). Offered beside D119's rule, which
    compares a test value with validation's interval alone (manager's choice before the test is read)."""
    rows = []

    def add(name, t_, v_, ht, hv):
        h = float(np.hypot(ht, hv))
        rows.append({"measure": name, "test": t_, "valid": v_, "difference": t_ - v_, "low": t_ - v_ - h,
                     "high": t_ - v_ + h, "significant": bool(abs(t_ - v_) > h)})
    hw = lambda c: (c[1] - c[0]) / 2  # noqa: E731
    add("lift", test["lift"], val["lift"], hw(test_ci["lift"]), hw(val_ci["lift"]))
    add("age_ratio", test["age_band"]["repayer_ratio"], val["age_band"]["repayer_ratio"], hw(test_ci["age"]),
        hw(val_ci["age"]))
    add("gender_ratio", test["gender"]["repayer_ratio"], val["gender"]["repayer_ratio"], hw(test_ci["gender"]),
        hw(val_ci["gender"]))
    for k in ("declined", "reviewed", "default_auto_approved"):
        add(k, test[k], val[k], _half_width(test[k], _share_n(test, k, n_test)),
            _half_width(val[k], _share_n(val, k, n_valid)))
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


def group_map() -> rc.GroupMap:
    return rc.GroupMap.from_config(yaml.safe_load(Path("configs/reason_codes.yaml").read_text()),
                                   json.loads(Path("configs/feature_manifest.json").read_text()))


def flags_from_shap(d: PolicyData, X: pd.DataFrame, gm: rc.GroupMap, shap, min_pd: float) -> np.ndarray:
    """D116: the applicants whose largest SHAP group contribution is the hidden bureau group (PD >= min_pd only)."""
    risky = d.ids[d.p >= min_pd]
    _, fl = rc.decline_reasons(rc.group_matrix(shap(risky), X.loc[risky], gm), gm, k=4)
    return pd.Series(fl, index=risky).reindex(d.ids, fill_value=False).to_numpy(dtype=bool)


def measure(d: PolicyData, e: PolicyEconomics, pol: dict, cfg: dict, X: pd.DataFrame, gm: rc.GroupMap,
            shap) -> tuple[dict, dict]:
    """The frozen policy on one fold, measured: everything D119 judges, on validation (step 6) and on the test fold
    (step 9) alike. `shap(ids)` returns the seed 42 model's per-feature SHAP values for those applicants. Returns the
    result block and the decisions with their profit and approval arrays (for paired comparisons)."""
    d.flagged = flags_from_shap(d, X, gm, shap, cfg["d53"]["shap_min_pd"])
    res = apply_frozen(d, e, pol)
    code = res["code"]
    s = ex.summarize(d, code, e)
    split = ex.band_split(d, res, e)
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
    rg, top42 = reasons_gate(shap(can_decline), X, gm)
    gates["reasons_d126"] = rg["pass"]
    block = {"rows": int(len(d)), "observed_default": float(d.y.mean()), "mean_pd": float(d.p.mean()),
             "summary": s, "ci": ci, "gates": gates, "split": split,
             "d53": {"forced": float(res["forced"].mean()), "share_of_declines_flagged":
                     float((d.flagged & ~res["approve"]).sum() / max((~res["approve"]).sum(), 1))},
             "false_decline_sensitivity": sens, "reasons": rg, "fingerprint": pol["fingerprint"]}
    return block, {"code": code, "profit": prof, "approval": appr, "base": base, "can_decline": can_decline,
                   "top42": top42, "res": res}


def confirm(cfg: dict, e: PolicyEconomics, oof: dict, flagged_min_pd: float) -> dict:
    """Step 6: `measure` on validation, plus top-reason stability across seeds, the gaps from out of fold and D118."""
    pol = cfg["frozen_policy"]
    e = e.with_(catch_model=pol["catch_model"], false_decline=pol["false_decline"])
    rec = model_record(pol["model"])
    d = load_fold("valid", pol["model"], seed=pol["seed"], record=rec)
    X = load_stage("C")
    gm = group_map()
    block, dec = measure(d, e, pol, {**cfg, "d53": {**cfg["d53"], "shap_min_pd": flagged_min_pd}}, X, gm,
                         lambda ids: shap_values(ids, rec, 42, X))
    tops = [dec["top42"]]                       # top-reason stability across the five seeds, on the same files
    for sd in SEEDS[1:]:
        tops.append(reasons_gate(shap_values(dec["can_decline"], rec, sd, X), X, gm)[1])
    block["reasons"]["seed_agreement"] = rc.top_reason_agreement([np.asarray(x) for x in tops],
                                                                 np.ones(len(tops[0]), bool))
    preds = {"cat_C": d.p, **{b: np.asarray(model_record(b)["valid_pred"][pol["seed"]], dtype="float64")
                              for b in cfg["benchmarks"]}}
    block["d118"] = equal_decline(d, e, block["summary"]["declined"], preds, cfg["bootstrap"]["reps"],
                                  cfg["bootstrap"]["seed"])
    key = oof["policies"]["three_way_decline_10_d53"]
    block["gaps"] = gaps(key["summary"], block["summary"], block["ci"], len(d))
    return block
