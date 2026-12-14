"""The reference profile's building blocks (ADR 0014, D180, D182, D183): pure functions, no I/O.

PSI bins (D180)
    numeric      the training fold's deciles, taken as observed values (no interpolation, so the edges are the same
                 numbers on every machine); bins (-inf, e1], (e1, e2], ..., (ek, inf) and one for missing
    categorical  the training levels holding at least 1% of rows, then "other" (an unseen or rare level) and missing

Fairness (D182): approval means "not declined at scoring" (approve or review), as Phase 7 measured the gate.
    plain      approval rate per group
    estimated  each applicant weighted by 1 - PD: sum((1 - PD) * approved) / sum(1 - PD), model-dependent
    true       approval rate among repayers (needs outcomes: labelled halves only)
The ratio is the lowest group's rate over the highest's.

Reviewer calibration (D183): c = observed defaults / sum of PD among reviewed files, per route.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

QUANTILES = np.linspace(0, 1, 11)[1:-1]
MIN_LEVEL_SHARE = 0.01
SIG = 10                                    # significant digits kept in the profile: machine-independent text


def diff_text(x: float) -> str:
    """A PD difference for the markdown: machine-independent below 1e-15, the JSON keeps the number (as
    `credit_risk.serve.parity`: scoring the same inputs on macOS and Linux differs at about 1e-16, D110)."""
    return "below 1e-15" if x < 1e-15 else f"{x:.1e}"


def r(x: float) -> float:
    """A float rounded to SIG significant digits (the last digits of a sum depend on the machine)."""
    return float(f"{float(x):.{SIG}g}")


# ----------------------------------------------------------------------------------------------------------- bins
def numeric_edges(x: pd.Series) -> list[float]:
    v = pd.to_numeric(x, errors="coerce").dropna().to_numpy(dtype="float64")
    if not len(v):
        return []
    return [float(e) for e in np.unique(np.quantile(v, QUANTILES, method="lower"))]


def categorical_levels(x: pd.Series, min_share: float = MIN_LEVEL_SHARE) -> list[str]:
    s = x.astype(object).where(x.notna(), None).dropna().map(str)
    share = s.value_counts() / len(x)
    return sorted(share.index[share >= min_share].tolist())


def bin_spec(F: pd.DataFrame, categorical: list[str]) -> dict:
    """{feature: {"kind": "numeric", "edges": [...]} | {"kind": "categorical", "levels": [...]}} from training rows."""
    out = {}
    for c in F.columns:
        if c in categorical:
            out[c] = {"kind": "categorical", "levels": categorical_levels(F[c])}
        else:
            out[c] = {"kind": "numeric", "edges": numeric_edges(F[c])}
    return out


def n_bins(spec: dict) -> int:
    """Bins of one feature, the missing bin last (numeric: edges + 1 ranges; categorical: levels, other)."""
    return len(spec["edges"]) + 2 if spec["kind"] == "numeric" else len(spec["levels"]) + 2


def assign(x: pd.Series, spec: dict) -> np.ndarray:
    """The bin of each value: 0 .. n_bins - 2 for values, n_bins - 1 for missing."""
    miss = n_bins(spec) - 1
    if spec["kind"] == "numeric":
        v = pd.to_numeric(x, errors="coerce").to_numpy(dtype="float64")
        b = np.searchsorted(np.asarray(spec["edges"], dtype="float64"), v, side="left")
        return np.where(np.isnan(v), miss, b).astype("int64")
    levels = {lv: i for i, lv in enumerate(spec["levels"])}
    other = len(levels)
    vals = x.astype(object).tolist()
    return np.array([miss if (v is None or v != v) else levels.get(str(v), other) for v in vals], dtype="int64")


def proportions(bins: np.ndarray, k: int) -> list[float]:
    counts = np.bincount(np.asarray(bins, dtype="int64"), minlength=k)[:k]
    return [r(c / max(len(bins), 1)) for c in counts]


def feature_profile(F: pd.DataFrame, spec: dict) -> dict:
    """Reference proportions per bin and the missing rate of every feature."""
    out = {}
    for c, s in spec.items():
        k = n_bins(s)
        p = proportions(assign(F[c], s), k)
        out[c] = {**s, "ref": p, "missing": p[-1]}
    return out


def pd_edges(pdv: np.ndarray) -> list[float]:
    return [float(e) for e in np.unique(np.quantile(np.asarray(pdv, dtype="float64"), QUANTILES, method="lower"))]


# ------------------------------------------------------------------------------------------------------ decisions
def shares(s: pd.Series, levels: list[str]) -> dict:
    vc = s.value_counts(normalize=True)
    return {k: r(vc.get(k, 0.0)) for k in levels}


def top_reason_shares(decisions: pd.DataFrame) -> dict:
    d = decisions[decisions.decision == "decline"]
    top = [g[0] if len(g) else "(none)" for g in d.reason_groups]
    vc = pd.Series(top, dtype=object).value_counts(normalize=True)
    return {k: r(v) for k, v in sorted(vc.items())}


# ------------------------------------------------------------------------------------------------------- fairness
def group_rates(approved: np.ndarray, groups: pd.Series, weight: np.ndarray | None = None) -> dict:
    """Approval rate per group (weighted when `weight` is given) and the lowest over the highest."""
    a = np.asarray(approved, dtype="float64")
    w = np.ones_like(a) if weight is None else np.asarray(weight, dtype="float64")
    g = pd.Series(groups.to_numpy(), dtype=object)
    keep = g.notna().to_numpy()
    df = pd.DataFrame({"g": g[keep].to_numpy(), "aw": (a * w)[keep], "w": w[keep]})
    s = df.groupby("g").sum()
    rate = (s["aw"] / s["w"]).sort_index()
    return {"rates": {str(k): r(v) for k, v in rate.items()}, "ratio": r(rate.min() / rate.max()),
            "lowest": str(rate.idxmin()), "highest": str(rate.idxmax())}


def fairness(decisions: pd.DataFrame, target: pd.Series | None = None) -> dict:
    """D182's measures by gender and by age band; `target` (indexed like decisions) adds the true ratio."""
    approved = (decisions["decision"] != "decline").to_numpy()
    out = {}
    for col in ("gender", "age_band"):
        g = decisions[col]
        out[col] = {"plain": group_rates(approved, g),
                    "estimated": group_rates(approved, g, 1.0 - decisions["pd"].to_numpy())}
        if target is not None:
            rep = (target.loc[decisions.index].to_numpy() == 0)
            out[col]["true"] = group_rates(approved[rep], g[rep])
    return out


# ------------------------------------------------------------------------------------------------------ reviewers
def review_calibration(decisions: pd.DataFrame, target: pd.Series) -> dict:
    """c = observed defaults / sum of PD among reviewed files, per route (D183)."""
    out = {}
    rv = decisions[decisions.decision == "review"]
    for route, g in rv.groupby("route"):
        obs = int(target.loc[g.index].sum())
        exp = float(g["pd"].sum())
        out[str(route)] = {"files": int(len(g)), "observed_defaults": obs, "sum_pd": r(exp), "c": r(obs / exp)}
    return out
