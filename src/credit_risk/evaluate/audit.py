"""Fairness audit, slices and error analysis of a decision policy (ADR 0009, D96, D97). Pure functions on arrays.

    group_ratios     -> approval per group, plain and among repayers; lowest / highest ratio with bootstrap intervals
    pairwise_ratios  -> one group's approval among repayers against every other group's, with intervals (D96: the
                        under-25 ratio against each band)
    proxy_by_group   -> mean SHAP contribution of chosen features (or reason groups) per group: which inputs carry age
    slice_table      -> applicants, approval, default among approved, profit and ROC-AUC per level of a slice (D97)
    error_cases      -> the approved defaulters with the lowest predicted risk and the declined repayers with the
                        highest, each labelled by the reason group that moved its prediction most (D97)
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from credit_risk.evaluate.profit import profit_per_1000


def _levels(g) -> list:
    return sorted({v for v in pd.unique(np.asarray(g, dtype=object)) if isinstance(v, str)})


def _rates(a, g, levels, mask=None):
    m = np.ones(len(a), bool) if mask is None else mask
    return np.array([a[(g == v) & m].mean() if ((g == v) & m).any() else np.nan for v in levels])


def group_ratios(approve, y, groups, n_rep: int = 1000, seed: int = 42) -> dict:
    """Approval per group, plain and among repayers (y == 0), and the lowest-over-highest ratio of each, with a 95%
    bootstrap interval over applicants (D73 measures the ratio among repayers)."""
    a, y, g = np.asarray(approve, bool), np.asarray(y), np.asarray(groups, dtype=object)
    levels = _levels(g)
    rep = y == 0
    plain, among = _rates(a, g, levels), _rates(a, g, levels, rep)
    rng = np.random.default_rng(seed)
    bp, br = [], []
    for _ in range(n_rep):
        i = rng.integers(0, len(a), len(a))
        p, r = _rates(a[i], g[i], levels), _rates(a[i], g[i], levels, rep[i])
        bp.append(np.nanmin(p) / np.nanmax(p))
        br.append(np.nanmin(r) / np.nanmax(r))
    q = lambda v: [float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))]  # noqa: E731
    return {"levels": levels, "applicants": {v: int((g == v).sum()) for v in levels},
            "approval": dict(zip(levels, map(float, plain), strict=True)),
            "approval_among_repayers": dict(zip(levels, map(float, among), strict=True)),
            "ratio": float(np.nanmin(plain) / np.nanmax(plain)), "ratio_ci": q(bp),
            "repayer_ratio": float(np.nanmin(among) / np.nanmax(among)), "repayer_ratio_ci": q(br),
            "lowest": levels[int(np.nanargmin(among))], "highest": levels[int(np.nanargmax(among))]}


def pairwise_ratios(approve, y, groups, focus: str, n_rep: int = 1000, seed: int = 42) -> dict:
    """Approval among repayers of `focus` divided by that of each other group, with 95% bootstrap intervals."""
    a, y, g = np.asarray(approve, bool), np.asarray(y), np.asarray(groups, dtype=object)
    levels = [v for v in _levels(g) if v != focus]
    rep = y == 0

    def ratios(a_, g_, r_):
        f = a_[(g_ == focus) & r_].mean()
        return np.array([f / a_[(g_ == v) & r_].mean() for v in levels])
    point = ratios(a, g, rep)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_rep):
        i = rng.integers(0, len(a), len(a))
        boots.append(ratios(a[i], g[i], rep[i]))
    B = np.vstack(boots)
    return {v: {"ratio": float(point[k]), "low": float(np.quantile(B[:, k], 0.025)),
                "high": float(np.quantile(B[:, k], 0.975))} for k, v in enumerate(levels)}


def proxy_by_group(contrib: pd.DataFrame, groups, columns: list[str]) -> pd.DataFrame:
    """Mean contribution (log-odds; positive raises predicted risk) of each column per group, groups as rows."""
    g = pd.Series(np.asarray(groups, dtype=object), index=contrib.index)
    cols = [c for c in columns if c in contrib.columns]
    return contrib[cols].groupby(g).mean()


def slice_table(approve, y, amount, p, slice_values, margin: float, lgd: float, min_n: int = 30) -> pd.DataFrame:
    """One row per level (missing values become "missing"): applicants, share approved, observed default, default
    among approved, mean predicted risk, profit per 1,000 of principal, and ROC-AUC within the level."""
    a, y, amount, p = np.asarray(approve, bool), np.asarray(y), np.asarray(amount, float), np.asarray(p, float)
    s = pd.Series(slice_values).astype(object).where(pd.notna(slice_values), "missing").astype(str).to_numpy()
    rows = []
    for v in sorted(set(s)):
        m = s == v
        if m.sum() < min_n:
            continue
        auc = roc_auc_score(y[m], p[m]) if 0 < y[m].sum() < m.sum() else np.nan
        rows.append({"level": v, "applicants": int(m.sum()), "approved": float(a[m].mean()),
                     "observed_default": float(y[m].mean()), "mean_pred": float(p[m].mean()),
                     "default_approved": float(y[m & a].mean()) if (m & a).any() else np.nan,
                     "profit_amount": profit_per_1000(a[m], y[m], amount[m], margin, lgd), "roc_auc": float(auc)})
    return pd.DataFrame(rows)


def error_cases(p, y, approve, G: pd.DataFrame, n: int = 50, context: pd.DataFrame | None = None) -> dict:
    """D97: the `n` approved applicants who defaulted with the lowest predicted risk, and the `n` declined applicants
    who repaid with the highest. Each is labelled by its dominant reason group: for an approved defaulter, the group
    that LOWERED its predicted risk most (what made it look safe); for a declined repayer, the group that RAISED it
    most. With `context` (one categorical column per attribute, rows aligned with G), each case carries its context,
    and every attribute is tabulated against its share among ALL approved defaulters / ALL declined repayers, so
    over-representation shows (D107). Returns {kind: DataFrame of cases, kind + "_by_group": counts,
    kind + "_context": {attribute: {level: {"cases": n, "share": share among the cases, "population_share": ...}}}}."""
    p, y, a = np.asarray(p, float), np.asarray(y), np.asarray(approve, bool)
    idx = G.index
    fn_all = np.flatnonzero(a & (y == 1))
    fn = fn_all[np.argsort(p[fn_all], kind="stable")[:n]]
    fp_all = np.flatnonzero(~a & (y == 0))
    fp = fp_all[np.argsort(-p[fp_all], kind="stable")[:n]]
    V = G.to_numpy()
    names = np.array(G.columns)
    out = {}
    for kind, rows, pop, pick in [("approved_defaulters", fn, fn_all, np.argmin),
                                  ("declined_repayers", fp, fp_all, np.argmax)]:
        j = pick(V[rows], axis=1) if len(rows) else np.array([], int)
        df = pd.DataFrame({"id": idx[rows], "pred": p[rows], "dominant_group": names[j],
                           "contribution": V[rows, j] if len(rows) else []})
        if context is not None:
            ctx = context.reset_index(drop=True).astype(object)
            for col in ctx.columns:
                df[col] = ctx[col].to_numpy()[rows]
            out[kind + "_context"] = {
                col: {str(lv): {"cases": int((df[col] == lv).sum()), "share": float((df[col] == lv).mean()),
                                "population_share": float((ctx[col].to_numpy()[pop] == lv).mean()) if len(pop) else
                                float("nan")}
                      for lv in sorted(set(ctx[col].to_numpy()[pop]) | set(df[col]), key=str)}
                for col in ctx.columns}
        out[kind] = df
        out[kind + "_by_group"] = df.dominant_group.value_counts().to_dict()
    return out


def calibration_by_group(p, y, groups, min_n: int = 30) -> dict:
    """D106: per level with at least `min_n` applicants, mean predicted, observed default with an approximate 95%
    interval (normal approximation), and the gap predicted minus observed."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    g = pd.Series(groups).astype(object).where(pd.notna(groups), "missing").astype(str).to_numpy()
    out = {}
    for v in sorted(set(g)):
        m = g == v
        if m.sum() < min_n:
            continue
        o = y[m].mean()
        half = 1.96 * np.sqrt(o * (1 - o) / m.sum())
        out[v] = {"n": int(m.sum()), "mean_pred": float(p[m].mean()), "observed": float(o),
                  "observed_low": float(o - half), "observed_high": float(o + half), "gap": float(p[m].mean() - o),
                  "outside": bool(not (o - half <= p[m].mean() <= o + half))}
    return out
