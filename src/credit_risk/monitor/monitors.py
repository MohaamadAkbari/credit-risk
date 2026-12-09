"""The weekly monitors M1-M6 as statistics (ADR 0014, D181, D182; step 3). No thresholds here: step 4 sets them.

Every window is built from **per-week sufficient statistics** (counts and sums), so a rolling window pools the weeks it
covers: a 4-week decline share is (declines over 4 weeks) / (decisions over 4 weeks), never the mean of four weekly
shares. Latency is the exception: a percentile cannot be pooled from sums, so the per-week values are kept.

    M1  service health   p99 server time of one-applicant requests (server_ms is per request, D179), reasonless
                         declines and reviews (D159), share with an out-of-contract value, rejected requests (a count
                         the caller passes in: rejected requests never reach the log, D179)
    M2  data quality     missing rate of each logged input, and its change from the reference
    M3  input drift      PSI of each input on the reference bins (the 20 alerted ones flagged, D180)
    M4  score drift      PSI of PD on the reference deciles; mean PD and its change
    M5  decision mix     shares approved / reviewed / declined and their change (weekly); the same over 4 weeks
                         (D14 cap, D184 capacity); PSI of the top reason among declines; route shares
    M6  fairness         over 13 weeks (D182): plain and estimated approval ratio, and each group's rates

Output: one long table, a row per (week, window, monitor, statistic, key): `week` is the last week of the window.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from credit_risk.monitor import log as mlog
from credit_risk.monitor import profile as pf
from credit_risk.monitor.stats import psi

DECISIONS = ["approve", "review", "decline"]
ROUTES = ["below_cutoff", "band", "missing_bureau_history", "above_cutoff"]
GROUPS = {"gender": ["F", "M"], "age_band": ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]}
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
    counts: dict[str, pd.DataFrame]         # name -> weeks x columns of counts or sums
    latency: dict[int, np.ndarray]          # week -> server_ms of one-applicant requests


def _bincount(pos, n_weeks, weights=None) -> np.ndarray:
    return np.bincount(pos, weights=weights, minlength=n_weeks)[:n_weeks].astype("float64")


def _crosstab(pos, codes, n_weeks, k) -> np.ndarray:
    return np.bincount(pos * k + codes, minlength=n_weeks * k)[:n_weeks * k].reshape(n_weeks, k).astype("float64")


def top_reasons(decisions: pd.DataFrame) -> pd.Series:
    """The first cited reason group of each decline ("(none)" if none), NaN for other decisions."""
    first = [g[0] if len(g) else "(none)" for g in decisions["reason_groups"]]
    return pd.Series(first, index=decisions.index).where(decisions["decision"] == "decline")


def aggregate(L: mlog.Log, profile: dict, week: pd.Series) -> Agg:
    """Per-week sufficient statistics of a log."""
    d = L.decisions
    w = week.reindex(d.index).to_numpy(dtype="int64")
    weeks = np.arange(w.min(), w.max() + 1)
    pos, nw = w - weeks[0], len(weeks)
    C: dict[str, pd.DataFrame] = {}
    req_week = pd.Series(w, index=d.index).groupby(d["request_id"].astype(str)).first()
    C["n"] = pd.DataFrame({
        "decisions": _bincount(pos, nw),
        "requests": _bincount(req_week.to_numpy() - weeks[0], nw),
        "out_of_contract": _bincount(pos, nw, (d["out_of_contract"] > 0).to_numpy(dtype="float64")),
        "reasonless": _bincount(pos, nw, d["no_shown_reason"].to_numpy(dtype="float64")),
        "pd_sum": _bincount(pos, nw, d["pd"].to_numpy()),
    }, index=weeks)
    for name, col, levels in (("decision", "decision", DECISIONS), ("route", "route", ROUTES)):
        codes = pd.Categorical(d[col], categories=levels).codes
        if (codes < 0).any():
            raise ValueError(f"unknown {col} values: {sorted(set(d[col]) - set(levels))}")
        C[name] = pd.DataFrame(_crosstab(pos, codes, nw, len(levels)), index=weeks, columns=levels)
    top = top_reasons(d)
    levels = sorted(set(profile.get("top_reason_among_declines", {})) | set(top.dropna()))
    m = top.notna().to_numpy()
    codes = pd.Categorical(top[m], categories=levels).codes
    C["top_reason"] = pd.DataFrame(_crosstab(pos[m], codes, nw, len(levels)), index=weeks, columns=levels)
    edges = profile["pd"]["edges"]
    pb = np.searchsorted(np.asarray(edges, dtype="float64"), d["pd"].to_numpy(), side="left")
    C["pd_bin"] = pd.DataFrame(_crosstab(pos, pb, nw, len(edges) + 1), index=weeks)
    for f, spec in profile["features"].items():
        k = pf.n_bins(spec)
        C[f"bin:{f}"] = pd.DataFrame(_crosstab(pos, pf.assign(L.features[f], spec), nw, k), index=weeks)
    notdec = (d["decision"] != "decline").to_numpy(dtype="float64")
    wt = 1.0 - d["pd"].to_numpy()
    for g, levels in GROUPS.items():
        cols = {}
        for lv in levels:
            sel = (d[g] == lv).to_numpy(dtype="float64")
            cols[(lv, "n")] = _bincount(pos, nw, sel)
            cols[(lv, "approved")] = _bincount(pos, nw, sel * notdec)
            cols[(lv, "w")] = _bincount(pos, nw, sel * wt)
            cols[(lv, "w_approved")] = _bincount(pos, nw, sel * wt * notdec)
        C[f"fair:{g}"] = pd.DataFrame(cols, index=weeks)
    size = d.groupby("request_id")["request_id"].transform("size")
    one = (size == 1).to_numpy()
    lat = pd.Series(d["server_ms"].to_numpy()[one], index=w[one])
    return Agg(weeks, C, {int(k): v.to_numpy() for k, v in lat.groupby(level=0)})


def window(df: pd.DataFrame, n: int) -> pd.DataFrame:
    """Sums over the `n` weeks ending at each week; only full windows."""
    return df.rolling(n, min_periods=n).sum().dropna(how="all")


def _rows(out: list, week, win, monitor, stat, value, key, alerted=False) -> None:
    out.append((int(week), int(win), monitor, stat, key, float(value), bool(alerted)))


def weekly(L: mlog.Log, profile: dict, week: pd.Series, rejected: pd.Series | None = None) -> pd.DataFrame:
    """M1-M6 for a log (`week`: an integer week per decision; `rejected`: rejected requests per week, if known)."""
    agg = aggregate(L, profile, week)
    C, out = agg.counts, []
    n = C["n"]
    alerted = set(profile.get("alerted_features", []))
    ref_dec = profile.get("decisions", {})
    ref_top = profile.get("top_reason_among_declines", {})
    ref_mean_pd = profile["pd"]["mean"]
    rej = (rejected if rejected is not None else pd.Series(dtype="float64")).reindex(n.index)
    for wk in n.index:
        nd = n.at[wk, "decisions"]
        if nd == 0:
            continue
        lat = agg.latency.get(int(wk))
        _rows(out, wk, 1, "M1", "p99_server_ms_single", np.percentile(lat, 99) if lat is not None and len(lat)
              else np.nan, "")
        _rows(out, wk, 1, "M1", "single_requests", 0 if lat is None else len(lat), "")
        _rows(out, wk, 1, "M1", "reasonless", n.at[wk, "reasonless"], "")
        _rows(out, wk, 1, "M1", "out_of_contract_share", n.at[wk, "out_of_contract"] / nd, "")
        if pd.notna(rej.get(wk)):
            r = rej.at[wk]
            _rows(out, wk, 1, "M1", "rejected_share", r / (r + n.at[wk, "requests"]), "")
        for f, spec in profile["features"].items():
            b = C[f"bin:{f}"].loc[wk].to_numpy()
            p = b / b.sum()
            _rows(out, wk, 1, "M2", "missing_rate", p[-1], f, f in alerted)
            _rows(out, wk, 1, "M2", "missing_change", p[-1] - spec["missing"], f, f in alerted)
            _rows(out, wk, 1, "M3", "psi", psi(p, spec["ref"]), f, f in alerted)
        pb = C["pd_bin"].loc[wk].to_numpy()
        _rows(out, wk, 1, "M4", "psi_pd", psi(pb / pb.sum(), profile["pd"]["ref"]), "")
        _rows(out, wk, 1, "M4", "mean_pd", n.at[wk, "pd_sum"] / nd, "")
        _rows(out, wk, 1, "M4", "mean_pd_change", n.at[wk, "pd_sum"] / nd - ref_mean_pd, "")
        for dec in DECISIONS:
            s = C["decision"].at[wk, dec] / nd
            _rows(out, wk, 1, "M5", "share", s, dec)
            _rows(out, wk, 1, "M5", "share_change", s - ref_dec.get(dec, np.nan), dec)
        tr = C["top_reason"].loc[wk]
        if tr.sum() > 0:
            q = np.array([ref_top.get(k, 0.0) for k in tr.index])
            _rows(out, wk, 1, "M5", "psi_top_reason", psi(tr.to_numpy() / tr.sum(), q), "")
    w4 = window(pd.concat([n[["decisions"]], C["decision"], C["route"]], axis=1), CAP_WINDOW)
    for wk, r in w4.iterrows():
        for dec in DECISIONS:
            _rows(out, wk, CAP_WINDOW, "M5", "share", r[dec] / r["decisions"], dec)
        for rt in ROUTES:
            _rows(out, wk, CAP_WINDOW, "M5", "route_share", r[rt] / r["decisions"], rt)
    for g in GROUPS:
        f13 = window(C[f"fair:{g}"], FAIR_WINDOW)
        for wk, r in f13.iterrows():
            plain, est = {}, {}
            for lv in GROUPS[g]:
                if r[(lv, "n")] > 0:
                    plain[lv] = r[(lv, "approved")] / r[(lv, "n")]
                    est[lv] = r[(lv, "w_approved")] / r[(lv, "w")]
                    _rows(out, wk, FAIR_WINDOW, "M6", "plain_rate", plain[lv], f"{g}={lv}")
                    _rows(out, wk, FAIR_WINDOW, "M6", "estimated_rate", est[lv], f"{g}={lv}")
            if len(est) >= 2:
                _rows(out, wk, FAIR_WINDOW, "M6", "plain_ratio", min(plain.values()) / max(plain.values()), g)
                _rows(out, wk, FAIR_WINDOW, "M6", "estimated_ratio", min(est.values()) / max(est.values()), g)
    return pd.DataFrame(out, columns=COLUMNS)
