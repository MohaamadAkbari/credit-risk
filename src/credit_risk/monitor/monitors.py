"""The weekly monitors M1-M6 as statistics (ADR 0014, D181, D182; steps 3-4). Thresholds live in `alerts`.

Two stages, so the log and the null distributions (`nulls`) share one set of formulas:

    counts   per-week sufficient statistics (counts and sums) as arrays, weeks x columns: from a log (`aggregate`)
             or from sampled rows of precomputed codes (`nulls.counts_for`)
    matrix   `stat_matrix(agg, profile)`: every statistic for every week at once, vectorised; a rolling window pools
             the weeks it covers (a 4-week decline share is declines over 4 weeks / decisions over 4 weeks, never the
             mean of four weekly shares)

    M1  service health   share with an out-of-contract value; reasonless declines and reviews (D159); from the log only:
                         p99 server time of one-applicant requests (server_ms is per request, D179) and rejected
                         requests (a count the caller passes in: they never reach the log)
    M2  data quality     missing rate of each logged input, and its change from the reference
    M3  input drift      PSI of each input on the reference bins (the 20 alerted ones flagged, D180)
    M4  score drift      PSI of PD on the reference deciles; mean PD and its change
    M5  decision mix     shares and their change (weekly); shares and route shares over 4 weeks (D14 cap, D184
                         capacity); PSI of the top reason among declines
    M6  fairness         over 13 weeks (D182): plain and estimated approval rate per group, and the ratios

`weekly` returns one long table, a row per (week, window, monitor, statistic, key); `week` is the window's last week.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd

from credit_risk.monitor import log as mlog
from credit_risk.monitor import profile as pf
from credit_risk.monitor.stats import FLOOR

DECISIONS = ["approve", "review", "decline"]
ROUTES = ["below_cutoff", "band", "missing_bureau_history", "above_cutoff"]
GROUPS = {"gender": ["F", "M"], "age_band": ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]}
FAIR_COLS = ["n", "approved", "w", "w_approved"]
N_COLS = ["decisions", "requests", "out_of_contract", "reasonless", "pd_sum"]
CAP_WINDOW, FAIR_WINDOW = 4, 13
COLUMNS = ["week", "window", "monitor", "statistic", "key", "value", "alerted"]
MONDAY0 = pd.Timestamp("1970-01-05", tz="UTC")


def week_index(decisions: pd.DataFrame, mode: str) -> pd.Series:
    """An integer week per decision: the simulated week in replay (D177), weeks since 1970-01-05 in live use."""
    if mode == "replay":
        return mlog.replay_weeks(decisions)["week"].astype("int64")
    monday = pd.to_datetime(mlog.weeks(decisions, "live"), utc=True)
    return ((monday - MONDAY0).dt.days // 7).astype("int64")


@dataclass
class Agg:
    weeks: np.ndarray                       # consecutive weeks, first to last
    counts: dict[str, np.ndarray]           # name -> weeks x columns of counts or sums
    top_levels: list[str]                   # columns of counts["top_reason"]
    latency: dict[int, np.ndarray]          # week -> server_ms of one-applicant requests (log only)


def top_levels(profile: dict, observed=()) -> list[str]:
    return sorted(set(profile.get("top_reason_among_declines", {})) | set(observed))


def top_reasons(decisions: pd.DataFrame) -> pd.Series:
    """The first cited reason group of each decline ("(none)" if none), NaN for other decisions."""
    first = [g[0] if len(g) else "(none)" for g in decisions["reason_groups"]]
    return pd.Series(first, index=decisions.index).where(decisions["decision"] == "decline")


def codes_of(series: pd.Series, levels: list[str], what: str) -> np.ndarray:
    c = pd.Categorical(series, categories=levels).codes
    if (c < 0).any():
        raise ValueError(f"unknown {what} values: {sorted(set(series) - set(levels))}")
    return c.astype("int64")


def _crosstab(pos, codes, nw, k, weights=None) -> np.ndarray:
    return np.bincount(pos * k + codes, weights=weights, minlength=nw * k)[:nw * k].reshape(nw, k).astype("float64")


def _sums(pos, nw, weights) -> np.ndarray:
    return np.bincount(pos, weights=weights, minlength=nw)[:nw].astype("float64")


def fair_counts(pos, nw, group_codes, n_levels, notdec, wt) -> np.ndarray:
    """weeks x (levels x [n, approved, w, w_approved]); rows with a missing group (code -1) are left out."""
    m = group_codes >= 0
    p, g = pos[m], group_codes[m]
    parts = [_crosstab(p, g, nw, n_levels, x) for x in (None, notdec[m], wt[m], (wt * notdec)[m])]
    return np.stack(parts, axis=2).reshape(nw, n_levels * 4)


def aggregate(L: mlog.Log, profile: dict, week: pd.Series) -> Agg:
    """Per-week sufficient statistics of a log."""
    d = L.decisions
    w = week.reindex(d.index).to_numpy(dtype="int64")
    weeks = np.arange(w.min(), w.max() + 1)
    pos, nw = w - weeks[0], len(weeks)
    C: dict[str, np.ndarray] = {}
    req_week = pd.Series(w, index=d.index).groupby(d["request_id"].astype(str)).first()
    C["n"] = np.column_stack([
        _sums(pos, nw, None), _sums(req_week.to_numpy() - weeks[0], nw, None),
        _sums(pos, nw, (d["out_of_contract"] > 0).to_numpy(dtype="float64")),
        _sums(pos, nw, d["no_shown_reason"].to_numpy(dtype="float64")), _sums(pos, nw, d["pd"].to_numpy())])
    C["decision"] = _crosstab(pos, codes_of(d["decision"], DECISIONS, "decision"), nw, 3)
    C["route"] = _crosstab(pos, codes_of(d["route"], ROUTES, "route"), nw, 4)
    top = top_reasons(d)
    levels = top_levels(profile, top.dropna())
    m = top.notna().to_numpy()
    C["top_reason"] = _crosstab(pos[m], codes_of(top[m], levels, "reason"), nw, len(levels))
    edges = profile["pd"]["edges"]
    pb = np.searchsorted(np.asarray(edges, dtype="float64"), d["pd"].to_numpy(), side="left")
    C["pd_bin"] = _crosstab(pos, pb, nw, len(edges) + 1)
    for f, spec in profile["features"].items():
        C[f"bin:{f}"] = _crosstab(pos, pf.assign(L.features[f], spec), nw, pf.n_bins(spec))
    notdec = (d["decision"] != "decline").to_numpy(dtype="float64")
    wt = 1.0 - d["pd"].to_numpy()
    for g, lv in GROUPS.items():
        gc = pd.Categorical(d[g], categories=lv).codes.astype("int64")         # missing or unknown -> -1, left out
        C[f"fair:{g}"] = fair_counts(pos, nw, gc, len(lv), notdec, wt)
    size = d.groupby("request_id")["request_id"].transform("size")
    one = (size == 1).to_numpy()
    lat = pd.Series(d["server_ms"].to_numpy()[one], index=w[one])
    return Agg(weeks, C, levels, {int(k): v.to_numpy() for k, v in lat.groupby(level=0)})


# ---------------------------------------------------------------------------------------------- the statistics
def rolling(x: np.ndarray, n: int) -> np.ndarray:
    """Sums over the `n` weeks ending at each week (NaN until a full window exists); weeks on axis 0."""
    c = np.cumsum(np.vstack([np.zeros((1,) + x.shape[1:]), x]), axis=0)
    out = c[n:] - c[:-n]
    return np.vstack([np.full((min(n - 1, len(x)),) + x.shape[1:], np.nan), out])[:len(x)]


def _psi_rows(counts: np.ndarray, ref) -> np.ndarray:
    tot = counts.sum(axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        p = np.maximum(counts / tot, FLOOR)
    q = np.maximum(np.asarray(ref, dtype="float64"), FLOOR)
    out = ((p - q) * np.log(p / q)).sum(axis=1)
    return np.where(tot[:, 0] > 0, out, np.nan)


def _div(a, b):
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(b > 0, a / np.where(b > 0, b, 1), np.nan)


def stat_matrix(agg: Agg, profile: dict) -> tuple[list[tuple], np.ndarray]:
    """(keys, weeks x statistics) for every M1-M6 statistic that counts give. A key is (monitor, statistic,
    key, window, alerted). NaN where a statistic does not exist that week (no decisions, no full window)."""
    C, keys, cols = agg.counts, [], []
    n = C["n"]
    nd = n[:, 0]
    alerted = set(profile.get("alerted_features", []))

    def add(monitor, stat, key, window, values, flag=False):
        keys.append((monitor, stat, key, window, flag))
        cols.append(np.where(nd > 0, values, np.nan) if window == 1 else values)

    add("M1", "out_of_contract_share", "", 1, _div(n[:, 2], nd))
    add("M1", "reasonless", "", 1, n[:, 3])
    for f, spec in profile["features"].items():
        b = C[f"bin:{f}"]
        miss = _div(b[:, -1], b.sum(axis=1))
        add("M2", "missing_rate", f, 1, miss, f in alerted)
        add("M2", "missing_change", f, 1, miss - spec["missing"], f in alerted)
        add("M3", "psi", f, 1, _psi_rows(b, spec["ref"]), f in alerted)
    add("M4", "psi_pd", "", 1, _psi_rows(C["pd_bin"], profile["pd"]["ref"]))
    mean_pd = _div(n[:, 4], nd)
    add("M4", "mean_pd", "", 1, mean_pd)
    add("M4", "mean_pd_change", "", 1, mean_pd - profile["pd"]["mean"])
    ref_dec = profile.get("decisions", {})
    for j, dec in enumerate(DECISIONS):
        s = _div(C["decision"][:, j], nd)
        add("M5", "share", dec, 1, s)
        add("M5", "share_change", dec, 1, s - ref_dec.get(dec, np.nan))
    ref_top = profile.get("top_reason_among_declines", {})
    add("M5", "psi_top_reason", "", 1, _psi_rows(C["top_reason"], [ref_top.get(k, 0.0) for k in agg.top_levels]))
    n4 = rolling(nd[:, None], CAP_WINDOW)[:, 0]
    d4, r4 = rolling(C["decision"], CAP_WINDOW), rolling(C["route"], CAP_WINDOW)
    for j, dec in enumerate(DECISIONS):
        add("M5", "share", dec, CAP_WINDOW, _div(d4[:, j], n4))
    for j, rt in enumerate(ROUTES):
        add("M5", "route_share", rt, CAP_WINDOW, _div(r4[:, j], n4))
    for g, levels in GROUPS.items():
        f13 = rolling(C[f"fair:{g}"], FAIR_WINDOW).reshape(len(agg.weeks), len(levels), 4)
        plain = _div(f13[:, :, 1], f13[:, :, 0])
        est = np.where(f13[:, :, 0] > 0, _div(f13[:, :, 3], f13[:, :, 2]), np.nan)
        for i, lv in enumerate(levels):
            add("M6", "plain_rate", f"{g}={lv}", FAIR_WINDOW, plain[:, i])
            add("M6", "estimated_rate", f"{g}={lv}", FAIR_WINDOW, est[:, i])
        enough = (~np.isnan(est)).sum(axis=1) >= 2
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)          # all-NaN rows: masked by `enough`
            add("M6", "plain_ratio", g, FAIR_WINDOW,
                np.where(enough, np.nanmin(plain, axis=1) / np.nanmax(plain, axis=1), np.nan))
            add("M6", "estimated_ratio", g, FAIR_WINDOW,
                np.where(enough, np.nanmin(est, axis=1) / np.nanmax(est, axis=1), np.nan))
    return keys, np.column_stack(cols)


def weekly(L: mlog.Log, profile: dict, week: pd.Series, rejected: pd.Series | None = None) -> pd.DataFrame:
    """M1-M6 for a log (`week`: an integer week per decision; `rejected`: rejected requests per week, if known)."""
    agg = aggregate(L, profile, week)
    keys, X = stat_matrix(agg, profile)
    rows = []
    nd, req = agg.counts["n"][:, 0], agg.counts["n"][:, 1]
    rej = (rejected if rejected is not None else pd.Series(dtype="float64")).reindex(agg.weeks)
    for i, wk in enumerate(agg.weeks):
        if nd[i] == 0:
            continue
        lat = agg.latency.get(int(wk))
        rows.append((int(wk), 1, "M1", "p99_server_ms_single", "",
                     float(np.percentile(lat, 99)) if lat is not None and len(lat) else np.nan, False))
        rows.append((int(wk), 1, "M1", "single_requests", "", float(0 if lat is None else len(lat)), False))
        if pd.notna(rej.iloc[i]):
            rows.append((int(wk), 1, "M1", "rejected_share", "", float(rej.iloc[i] / (rej.iloc[i] + req[i])), False))
    ii, jj = np.nonzero(~np.isnan(X))
    for i, j in zip(ii, jj, strict=True):
        m, s, k, win, flag = keys[j]
        rows.append((int(agg.weeks[i]), win, m, s, k, float(X[i, j]), flag))
    return pd.DataFrame(rows, columns=COLUMNS)
