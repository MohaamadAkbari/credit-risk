"""Null distributions for the thresholds (ADR 0014 step 4; D184, D191, D201). Half A only (D176).

Fast counting: every half-A decision is turned into codes once (decision, route, top reason, PD bin, the bin of each of
the 158 inputs, group, weight, outcome, segment). A null week is then a set of row indices, and its sufficient
statistics are bincounts over those rows: no log is re-read and no request is re-sent. The counts go through the same
`monitors.stat_matrix` and `performance.m7_arrays` as a real log, so the formulas cannot drift apart (a test holds
`counts_for` equal to `monitors.aggregate` on the same rows).

A null series copies how a scenario is built (D191, two-level): a pool the size of half B drawn from half A with
replacement, then 26 weeks of 2,000 drawn from the pool, compared with half A's reference. The one-level null (weeks
straight from half A) is kept only to show the difference. Outcomes on the central schedule (D178) give M7's null.

Thresholds v2 (D232, three-level): first A*, half A's size drawn from half A with replacement (the population as half
A might have been), then the pool from A*, then the weeks; still compared with half A's fixed reference. The two-level
null left out half A's own sampling noise, so it was too narrow on slow, small-count statistics (`docs/39`). M8's
draws of c follow the same A* (D201): `c_of` on each series' A*.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from credit_risk.monitor import log as mlog
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import performance as perf
from credit_risk.monitor import profile as pf
from credit_risk.monitor import schedule as sch

WEEKS, PER_WEEK = 26, 2000


@dataclass
class Codes:
    n: int
    decision: np.ndarray            # 0 approve, 1 review, 2 decline
    route: np.ndarray
    top: np.ndarray                 # index in top_levels for declines, -1 otherwise
    top_levels: list[str]
    pd: np.ndarray
    pd_bin: np.ndarray
    pd_k: int
    ooc: np.ndarray                # 1.0 if any out-of-contract value
    reasonless: np.ndarray
    fbin: np.ndarray                # rows x features: bin code + the feature's offset in the stacked bins
    feat_k: list[int]
    feat_names: list[str]
    groups: dict[str, np.ndarray]   # gender / age_band codes, -1 when missing
    target: np.ndarray
    segs: list                      # M7 segments: [(name, codes, levels)]
    s: np.ndarray                   # the policy's risk scaling of each file (D123)


def build_codes(L: mlog.Log, profile: dict, target: pd.Series, policy: dict) -> Codes:
    d = L.decisions
    top = mon.top_reasons(d)
    levels = mon.top_levels(profile, top.dropna())
    tc = np.full(len(d), -1, dtype="int64")
    m = top.notna().to_numpy()
    tc[m] = mon.codes_of(top[m], levels, "reason")
    feats = list(profile["features"])
    ks = [pf.n_bins(profile["features"][f]) for f in feats]
    offs = np.cumsum([0] + ks[:-1])
    fbin = np.column_stack([pf.assign(L.features[f], profile["features"][f]) + o
                            for f, o in zip(feats, offs, strict=True)]).astype("int32")
    p = d["pd"].to_numpy(dtype="float64")
    return Codes(
        n=len(d), decision=mon.codes_of(d["decision"], mon.DECISIONS, "decision"),
        route=mon.codes_of(d["route"], mon.ROUTES, "route"), top=tc, top_levels=levels, pd=p,
        pd_bin=np.searchsorted(np.asarray(profile["pd"]["edges"], dtype="float64"), p, side="left"),
        pd_k=len(profile["pd"]["edges"]) + 1,
        ooc=(d["out_of_contract"] > 0).to_numpy(dtype="float64"), reasonless=d["no_shown_reason"].to_numpy(dtype="float64"),
        fbin=fbin, feat_k=ks, feat_names=feats,
        groups={g: pd.Categorical(d[g], categories=lv).codes.astype("int64") for g, lv in mon.GROUPS.items()},
        target=target.reindex(d.index).to_numpy(dtype="int64"),
        segs=perf.segment_codes(perf.segments(L)),
        s=perf.scaling(p, perf.policy_economics(policy)))


def counts_for(c: Codes, idx: np.ndarray) -> mon.Agg:
    """The per-week sufficient statistics of the rows `idx` (weeks x rows per week), weeks numbered from 1."""
    nw, per = idx.shape
    rows = idx.ravel()
    pos = np.repeat(np.arange(nw), per)
    C: dict[str, np.ndarray] = {}
    C["n"] = np.column_stack([np.full(nw, float(per)), np.zeros(nw), mon._sums(pos, nw, c.ooc[rows]),
                              mon._sums(pos, nw, c.reasonless[rows]), mon._sums(pos, nw, c.pd[rows])])
    C["decision"] = mon._crosstab(pos, c.decision[rows], nw, 3)
    C["route"] = mon._crosstab(pos, c.route[rows], nw, 4)
    t = c.top[rows]
    m = t >= 0
    C["top_reason"] = mon._crosstab(pos[m], t[m], nw, len(c.top_levels))
    C["pd_bin"] = mon._crosstab(pos, c.pd_bin[rows], nw, c.pd_k)
    ktot = int(sum(c.feat_k))
    flat = (pos[:, None] * ktot + c.fbin[rows]).ravel()
    allb = np.bincount(flat, minlength=nw * ktot)[:nw * ktot].reshape(nw, ktot).astype("float64")
    o = 0
    for f, k in zip(c.feat_names, c.feat_k, strict=True):
        C[f"bin:{f}"] = allb[:, o:o + k]
        o += k
    notdec = (c.decision[rows] != 2).astype("float64")
    wt = 1.0 - c.pd[rows]
    for g, lv in mon.GROUPS.items():
        C[f"fair:{g}"] = mon.fair_counts(pos, nw, c.groups[g][rows], len(lv), notdec, wt)
    return mon.Agg(np.arange(1, nw + 1), C, c.top_levels, {})


def series_rows(rng: np.random.Generator, n_a: int, pool_size: int, two_level: bool = True,
                weeks: int = WEEKS, per_week: int = PER_WEEK, levels: int | None = None) -> np.ndarray:
    """Row indices (weeks x per_week) of one null series: weeks drawn from a pool drawn from half A (D191), or
    straight from half A (one-level), or (levels=3, D232) from a pool drawn from A*, itself drawn from half A."""
    if levels == 3:
        return three_level_rows(rng, n_a, pool_size, weeks, per_week)[1]
    if two_level:
        pool = rng.integers(0, n_a, pool_size)
        return pool[rng.integers(0, pool_size, (weeks, per_week))]
    return rng.integers(0, n_a, (weeks, per_week))


def three_level_rows(rng: np.random.Generator, n_a: int, pool_size: int, weeks: int = WEEKS,
                     per_week: int = PER_WEEK) -> tuple[np.ndarray, np.ndarray]:
    """(A*, row indices weeks x per_week) of one three-level null series (D232)."""
    a_star = rng.integers(0, n_a, n_a)
    pool = a_star[rng.integers(0, n_a, pool_size)]
    return a_star, pool[rng.integers(0, pool_size, (weeks, per_week))]


def c_of(c: Codes, rows: np.ndarray) -> dict[str, float]:
    """The calibration factor per review route (observed over predicted defaults among reviewed files) of a set of
    half-A rows: on an A*, one draw of c that follows the series (D201, D232)."""
    out = {}
    for j, route in enumerate(mon.ROUTES):
        m = (c.decision[rows] == 1) & (c.route[rows] == j)
        if m.any():
            out[route] = float(c.target[rows][m].sum() / c.pd[rows][m].sum())
    return out


def m7_for(c: Codes, idx: np.ndarray, rng: np.random.Generator, eval_weeks: list[int], schedule: str = "central"):
    """O and E of M7 for one null series: outcomes from half A's TARGET, arrival drawn on the schedule (D178)."""
    nw, per = idx.shape
    rows = idx.ravel()
    cohort = np.repeat(np.arange(1, nw + 1), per).astype("float64")
    auto = c.decision[rows] == 0
    u = 1.0 - rng.random(len(rows))
    arrival = np.where((c.target[rows] == 1) & auto, cohort + sch.arrival_weeks(u, schedule), np.nan)
    segs = [(name, codes[rows], levels) for name, codes, levels in c.segs]
    return perf.m7_arrays(cohort, auto, c.pd[rows], arrival, segs, eval_weeks, schedule)


def c_draws(c: Codes, rng: np.random.Generator, n_draws: int, pool_size: int | None = None) -> dict[str, np.ndarray]:
    """Draws of the calibration factor per review route from bootstrap pools of half A (D201)."""
    pool_size = pool_size or c.n
    out = {}
    for j, route in enumerate(mon.ROUTES):
        rv = (c.decision == 1) & (c.route == j)
        if not rv.any():
            continue
        draws = []
        for _ in range(n_draws):
            pool = rng.integers(0, c.n, pool_size)
            m = rv[pool]
            draws.append(c.target[pool][m].sum() / c.pd[pool][m].sum())
        out[route] = np.asarray(draws)
    return out


def catch_halfwidth(c: Codes, rng: np.random.Generator, n_files: int, c_band: np.ndarray, e: float = 0.3,
                    reps: int = 2000, three_level: bool = False) -> float:
    """95% half-width of ê from n_files reviewed band files (D193): files resampled from half A's band (or, with
    three_level, from the band of an A* drawn per replicate, D232), reviewers catching a defaulter with probability
    e x s (D123), no false declines, outcomes final, one draw of c each."""
    is_band = (c.decision == 1) & (c.route == mon.ROUTES.index("band"))
    band = np.flatnonzero(is_band)
    if three_level:                         # D232: the files come from A*, itself drawn from half A
        pick = np.empty((reps, n_files), dtype="int64")
        for i in range(reps):
            a_star = rng.integers(0, c.n, c.n)
            b = a_star[is_band[a_star]]
            pick[i] = b[rng.integers(0, len(b), n_files)]
    else:
        pick = band[rng.integers(0, len(band), (reps, n_files))]
    p, s, y = c.pd[pick], c.s[pick], c.target[pick] == 1
    caught = y & (rng.random(pick.shape) < e * s)
    seen = (y & ~caught).sum(axis=1)
    cc = c_band[rng.integers(0, len(c_band), reps)]
    est = (cc * p.sum(axis=1) - seen) / (cc * (p * s).sum(axis=1))
    lo, hi = np.quantile(est, [0.025, 0.975])
    return float((hi - lo) / 2)
