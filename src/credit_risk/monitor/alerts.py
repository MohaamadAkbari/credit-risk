"""Alerts from statistics, with the frozen thresholds of `configs/monitoring.yaml` (ADR 0014, D184, D192; step 4).

    load_config   the frozen config; refused if its fingerprint or the reference profile it was fitted on changed
    extremeness   one scale for every direction: upper v, lower -v, both |v - center|; a statistic alerts when its
                  extremeness is above its level (a "both" level is a half-width around the null's median)
    evaluate      the weekly statistics (M1-M6) and the monthly ones (M7, M8) -> alert and warn rows, by kind:
                  budget (the D184 families), reported (the 138 inputs outside the budget, warn only, D203) and
                  fixed (limits outside the budget)
    episodes      D192: an episode opens in the first week over the level and closes after two consecutive weeks
                  below it; reports count episodes and alert-weeks
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CONFIG = Path("configs/monitoring.yaml")
REFERENCE = Path("configs/monitoring_reference.json")
ALERT_COLUMNS = ["week", "monitor", "statistic", "key", "window", "value", "level", "kind"]


def fingerprint(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load_config(path: Path = CONFIG, reference: Path = REFERENCE) -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    body = {k: v for k, v in cfg.items() if k != "fingerprint"}
    if fingerprint(body) != cfg.get("fingerprint"):
        raise ValueError(f"{path} does not match its fingerprint: thresholds are frozen; a change needs a new "
                         "decision record and `make monitor-thresholds`")
    ref_sha = hashlib.sha256(Path(reference).read_bytes()).hexdigest()
    if cfg["reference_sha256"] != ref_sha:
        raise ValueError(f"{path} was fitted on another reference profile than {reference}")
    return cfg


def extremeness(v, direction: str, center: float = 0.0):
    v = np.asarray(v, dtype="float64")
    if direction == "upper":
        return v
    if direction == "lower":
        return -v
    if direction == "both":
        return np.abs(v - center)
    raise ValueError(f"unknown direction {direction!r}")


def _key(m, s, k, w) -> tuple:
    return (m, s, "" if k is None else str(k), int(w))


def _fixed_hit(v, op: str, limit: float) -> np.ndarray:
    v = np.asarray(v, dtype="float64")
    return (v > limit) if op == ">" else (v < limit)


def evaluate(stats: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Alert and warn rows for a weekly statistics table (`monitors.weekly`)."""
    out = []
    idx = {_key(r["monitor"], r["statistic"], r["key"], r["window"]): r for r in cfg["weekly"]["statistics"]}
    rep = {_key(r["monitor"], r["statistic"], r["key"], r["window"]): r for r in cfg["reported"]}
    fixed = {_key(r["monitor"], r["statistic"], r["key"], r["window"]): r for r in cfg["fixed"] if r["monitor"] != "M8"}
    for row in stats.itertuples(index=False):
        k = _key(row.monitor, row.statistic, row.key, row.window)
        if k in idx:
            r = idx[k]
            x = float(extremeness(row.value, r["direction"], r.get("center", 0.0)))
            level = "alert" if x > r["alert"] else "warn" if x > r["warn"] else None
            if level:
                out.append((row.week, *k[:3], k[3], row.value, level, "budget"))
        if k in rep and float(extremeness(row.value, rep[k]["direction"])) > rep[k]["warn"]:
            out.append((row.week, *k[:3], k[3], row.value, "warn", "reported"))
        if k in fixed and bool(_fixed_hit(row.value, fixed[k]["op"], fixed[k]["value"])):
            out.append((row.week, *k[:3], k[3], row.value, "alert", "fixed"))
    return pd.DataFrame(out, columns=ALERT_COLUMNS)


def evaluate_monthly(perf_tab: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Alert and warn rows for M7 (budget, per evaluation week) and M8 (fixed limits on its interval)."""
    out = []
    m7 = {(int(r["eval_week"]), r["key"]): r for r in cfg["monthly"]["statistics"]}
    t = perf_tab[(perf_tab.monitor == "M7") & (perf_tab.cohort == "all") & (perf_tab.statistic == "oe_lower")]
    for row in t.itertuples(index=False):
        r = m7.get((int(row.eval_week), row.key))
        if r is not None and np.isfinite(row.value):
            level = "alert" if row.value > r["alert"] else "warn" if row.value > r["warn"] else None
            if level:
                out.append((int(row.eval_week), "M7", "oe_lower", row.key, 0, row.value, level, "budget"))
    m8 = perf_tab[(perf_tab.monitor == "M8") & (perf_tab.key == "band")]
    for r in [r for r in cfg["fixed"] if r["monitor"] == "M8"]:
        for row in m8[m8.statistic == r["statistic"]].itertuples(index=False):
            if bool(_fixed_hit(row.value, r["op"], r["value"])):
                out.append((int(row.eval_week), "M8", r["statistic"], "band", 0, row.value, "alert", "fixed"))
    return pd.DataFrame(out, columns=ALERT_COLUMNS)


def episodes(flags) -> list[tuple[int, int]]:
    """(first, last) positions of each episode in a run of weekly flags (D192): it opens at the first flagged week
    and closes once two consecutive weeks are unflagged; the last flagged week ends it."""
    out, start, last, gap = [], None, None, 0
    for i, f in enumerate(np.asarray(flags, dtype=bool)):
        if f:
            if start is None:
                start = i
            last, gap = i, 0
        elif start is not None:
            gap += 1
            if gap == 2:
                out.append((start, last))
                start, gap = None, 0
    if start is not None:
        out.append((start, last))
    return out


def episode_table(alerts: pd.DataFrame, weeks, level: str = "alert", kinds=("budget", "fixed")) -> pd.DataFrame:
    """Episodes per statistic and for the system as a whole ("any"), over the given consecutive weeks."""
    weeks = list(weeks)
    a = alerts[(alerts.level == level) & alerts.kind.isin(kinds)]
    rows = []
    groups = [("any", "", "", a)] + [(m, s, k, g) for (m, s, k), g in a.groupby(["monitor", "statistic", "key"])]
    for m, s, k, g in groups:
        hit = set(g.week)
        for first, last in episodes([w in hit for w in weeks]):
            rows.append((m, s, k, weeks[first], weeks[last], int(sum(w in hit for w in weeks[first:last + 1]))))
    return pd.DataFrame(rows, columns=["monitor", "statistic", "key", "first_week", "last_week", "alert_weeks"])
