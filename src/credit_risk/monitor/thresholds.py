"""`make monitor-thresholds`: null distributions, alert thresholds and their validation, frozen in
`configs/monitoring.yaml` (ADR 0014 step 4; D184, D191, D192, D193, D201, D203, D207-D209). Half A only (D176).

    nulls    fit: 10,000 two-level null series (D191) with M7 outcomes; val: 5,000 more with fresh seeds, never used
             to set a level; one: 2,000 one-level series, only to show the difference D191 is about. Stored by chunk
             in data/models/phase9/nulls/, resumable (--time-budget)
    report   from the stored nulls: the levels, the validation, the D193 figure and the M8 calibration draws; writes
             configs/monitoring.yaml (fingerprinted) and reports/monitoring_thresholds.md / .json. The report stage
             reads only stored arrays, so `make check-reports` regenerates it

Weekly family (M1-M6, budget 6% of weeks, warn 25%): each statistic's extremeness (upper v, lower -v, both
|v - null median|) becomes its rank in its own null; one common rank level is set so that the maximum rank across the
family crosses it in 6% of null weeks; each statistic's level is its own null quantile at that rank. Calibrated on
weeks 13-26, where every window (4 and 13 weeks) exists. Monthly family (M7, 7% per evaluation): the same on the
lower bound of observed over expected, per evaluation week, on the keys with enough expected defaults (D209).

Usage: python -m credit_risk.monitor.thresholds [--only nulls|report] [--time-budget 150] [--no-config]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.monitor import alerts as al
from credit_risk.monitor import log as mlog
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import nulls
from credit_risk.monitor import performance as perf
from credit_risk.monitor.halves import MANIFEST as HALVES_MANIFEST
from credit_risk.monitor.halves import load_halves
from credit_risk.monitor.profile import r

NULL_DIR = Path("data/models/phase9/nulls")
CONFIG, REFERENCE = al.CONFIG, al.REFERENCE
LOG = Path("data/models/phase9/reference/decisions.sqlite")
POLICY = Path("data/models/phase8/bundle/policy.json")
REPORTS = Path("reports")
KINDS = {"fit": (10_000, 1000, True), "val": (5_000, 2000, True), "one": (2_000, 3000, False)}   # series, seed, 2-level
CHUNK = 500
ALPHA_W, WARN_W, ALPHA_M, WARN_M = 0.06, 0.25, 0.07, 0.25
CAL = (13, 26)                                  # calibration weeks: every window exists
MISSING_FLOOR = 0.005                           # D208: a missing-rate change below half a point never alerts
MIN_EXPECTED_MATURE, MIN_EXPECTED_EVAL = 30.0, 5.0     # D209: M7 keys in the budget
C_DRAWS, D193_GRID, D193_REPS, D193_TARGET = 1000, (100, 200, 300, 400, 500, 600, 800, 1000, 1200, 1500, 2000,
                                                     2500, 3000), 2000, 0.15
FIXED = [
    {"monitor": "M1", "statistic": "p99_server_ms_single", "key": "", "window": 1, "op": ">", "value": 2000.0,
     "note": "D16 as amended by D173; judged on the container run only (D194)"},
    {"monitor": "M1", "statistic": "reasonless", "key": "", "window": 1, "op": ">", "value": 0.0, "note": "D159"},
    {"monitor": "M1", "statistic": "out_of_contract_share", "key": "", "window": 1, "op": ">", "value": 0.01,
     "note": "D207: half A has none, so a null level would be 0 and alert on a single value; D145 #6's 1%"},
    {"monitor": "M5", "statistic": "share", "key": "decline", "window": 4, "op": ">", "value": 0.105,
     "note": "D14 cap of 10% judged as at most cap + 0.5 points (D124)"},
    {"monitor": "M6", "statistic": "estimated_ratio", "key": "age_band", "window": 13, "op": "<", "value": 0.75,
     "note": "D98 fallback floor"},
    {"monitor": "M6", "statistic": "estimated_ratio", "key": "gender", "window": 13, "op": "<", "value": 0.8,
     "note": "D73"},
    {"monitor": "M8", "statistic": "e_upper", "key": "band", "window": 0, "op": "<", "value": 0.075,
     "note": "E3: the band pays if reviewers catch 7.5% at the cutoff (D193)"},
    {"monitor": "M8", "statistic": "f_lower", "key": "band", "window": 0, "op": ">", "value": 0.10, "note": "D181"},
]


def _err(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


def check_half_a(applicant_ids, halves: pd.DataFrame) -> None:
    """Refuse any applicant outside half A: half B is the scenario pool, the test fold stays closed (D176)."""
    ids = pd.Index(np.asarray(applicant_ids))
    half = halves["half"].reindex(ids)
    if half.isna().any() or (half != "A").any():
        bad = ids[(half != "A") | half.isna()][:3].tolist()
        raise SystemExit(f"thresholds read half A only (D176); found applicants outside it, e.g. {bad}")


def role(key: tuple) -> tuple[str, str | None]:
    """(role, direction) of a statistic: family (the budget), reported (D203), keep (fixed rules), drop."""
    m, s, k, w, flag = key
    if (m, s) == ("M2", "missing_change"):
        return "family", "both"
    if (m, s) == ("M3", "psi"):
        return ("family", "upper") if flag else ("reported", "upper")
    if (m, s) == ("M4", "psi_pd") or (m, s) == ("M5", "psi_top_reason"):
        return "family", "upper"
    if (m, s) == ("M4", "mean_pd_change") or ((m, s) == ("M5", "share_change") and w == 1):
        return "family", "both"
    if (m, s, k, w) == ("M5", "share", "review", 4):
        return "family", "upper"
    if (m, s, w) == ("M6", "estimated_ratio", 13):
        return "family", "lower"
    if (m, s, k, w) in (("M5", "share", "decline", 4), ("M1", "out_of_contract_share", "", 1)):
        return "keep", None
    return "drop", None


# ------------------------------------------------------------------------------------------------------- inputs
def inputs():
    profile = json.loads(REFERENCE.read_text())
    policy = json.loads(POLICY.read_text())
    halves = load_halves()
    L = mlog.read(LOG, expect_version=profile["model_version"], immutable=True)
    check_half_a(L.decisions["applicant_id"], halves)
    target = pd.Series(halves["TARGET"].reindex(L.decisions["applicant_id"]).to_numpy(), index=L.decisions.index)
    return profile, policy, nulls.build_codes(L, profile, target, policy)


def meta(profile: dict, codes: nulls.Codes) -> dict:
    keys, _ = mon.stat_matrix(nulls.counts_for(codes, np.zeros((1, 1), dtype="int64")), profile)
    keep = [i for i, k in enumerate(keys) if role(k)[0] != "drop"]
    evals = perf.default_eval_weeks([1, nulls.WEEKS])
    return {"keys": [list(keys[i]) for i in keep], "keep": keep, "eval_weeks": evals,
            "m7_keys": perf.m7_keys(codes.segs), "weeks": nulls.WEEKS, "per_week": nulls.PER_WEEK,
            "pool_size": json.loads(Path(HALVES_MANIFEST).read_text())["halves"]["B"]["rows"],
            "reference_sha256": hashlib.sha256(REFERENCE.read_bytes()).hexdigest(),
            "kinds": {k: {"series": n, "seed": s, "two_level": t, "chunk": CHUNK} for k, (n, s, t) in KINDS.items()}}


def generate(profile, codes, time_budget: float = 0) -> bool:
    """Write the null chunks that are missing; True when every kind is complete."""
    NULL_DIR.mkdir(parents=True, exist_ok=True)
    m = meta(profile, codes)
    mp = NULL_DIR / "meta.json"
    if mp.exists():
        old = json.loads(mp.read_text())
        if {k: v for k, v in old.items() if k != "seconds"} != m:
            raise SystemExit(f"{mp} was written for other settings: remove {NULL_DIR} to start again")
        m["seconds"] = old.get("seconds", {})
    else:
        m["seconds"] = {}
    t_end = time.time() + time_budget if time_budget else float("inf")
    for kind, (n_series, seed, two) in KINDS.items():
        for k in range(n_series // CHUNK):
            f = NULL_DIR / f"{kind}_{k:03d}.npz"
            if f.exists():
                continue
            if time.time() > t_end:
                _err("time budget used; run again to continue")
                return False
            t0 = time.time()
            rng = np.random.default_rng([seed, k])
            X, Ob, E = [], [], []
            for _ in range(CHUNK):
                idx = nulls.series_rows(rng, codes.n, m["pool_size"], two)
                _, x = mon.stat_matrix(nulls.counts_for(codes, idx), profile)
                X.append(x[:, m["keep"]].astype("float32"))
                if kind != "one":
                    _, o, e = nulls.m7_for(codes, idx, rng, m["eval_weeks"])
                    Ob.append(o.astype("float32"))
                    E.append(e.astype("float32"))
            arrays = {"X": np.stack(X)} | ({"O": np.stack(Ob), "E": np.stack(E)} if Ob else {})
            np.savez(f, **arrays)
            m["seconds"][kind] = round(m["seconds"].get(kind, 0) + time.time() - t0, 1)
            mp.write_text(json.dumps(m, indent=1) + "\n")
            _err(f"  {f.name}: {CHUNK} series in {time.time() - t0:.0f} s")
    return True


def load(kind: str, n_series: int) -> dict[str, np.ndarray]:
    parts = [np.load(NULL_DIR / f"{kind}_{k:03d}.npz") for k in range(n_series // CHUNK)]
    return {a: np.concatenate([p[a] for p in parts]) for a in parts[0].files}


# ---------------------------------------------------------------------------------------------------------- fit
def ranks(x: np.ndarray) -> np.ndarray:
    """Each value's share of the column strictly below it (NaN ranks 0). Strictly: a statistic that never moves in
    the null (an input never missing in half A) then ranks 0 everywhere instead of 1, and cannot set the level."""
    x = np.where(np.isnan(x), -np.inf, x)
    return np.searchsorted(np.sort(x), x, side="left") / len(x)


def common_level(xs: list[np.ndarray], alpha: float) -> float:
    """The rank level that the maximum rank across the family crosses in a share alpha of null weeks."""
    mx = np.max(np.column_stack([ranks(x) for x in xs]), axis=1)
    return float(np.quantile(mx, 1 - alpha, method="higher"))


def level_of(x: np.ndarray, lvl: float) -> float:
    x = x[np.isfinite(x)]
    return float(np.quantile(x, lvl, method="higher")) if len(x) else float("inf")


def fit_weekly(X: np.ndarray, keys: list) -> dict:
    """Weekly levels from fit series X (series x weeks x kept statistics), calibrated on weeks CAL."""
    Xc = X[:, CAL[0] - 1:CAL[1], :].reshape(-1, X.shape[2]).astype("float64")
    fam = [(j, tuple(k), role(tuple(k))[1]) for j, k in enumerate(keys) if role(tuple(k))[0] == "family"]
    centers = {j: float(np.nanmedian(Xc[:, j])) for j, _, d in fam if d == "both"}
    xs = [al.extremeness(Xc[:, j], d, centers.get(j, 0.0)) for j, _, d in fam]
    la, lw = common_level(xs, ALPHA_W), common_level(xs, WARN_W)
    stats = []
    for (j, k, d), x in zip(fam, xs, strict=True):
        # The floor is for missing-rate changes only (D208). Levels live on the extremeness scale, so a lower-direction
        # statistic (the fairness ratios) has a negative level; flooring it at 0 would switch it off.
        floor = MISSING_FLOOR if k[:2] == ("M2", "missing_change") else -np.inf
        e = {"monitor": k[0], "statistic": k[1], "key": k[2], "window": k[3], "direction": d,
             "alert": r(max(level_of(x, la), floor)), "warn": r(max(level_of(x, lw), floor))}
        if d == "both":
            e["center"] = r(centers[j])
        stats.append(e)
    reported = [{"monitor": k[0], "statistic": k[1], "key": k[2], "window": k[3], "direction": "upper",
                 "warn": r(level_of(Xc[:, j], lw))}
                for j, k in enumerate(map(tuple, keys)) if role(k)[0] == "reported"]
    return {"level_alert": r(la), "level_warn": r(lw), "statistics": stats, "reported": reported}


def m7_family(Ob: np.ndarray, E: np.ndarray, k7: list[str]) -> np.ndarray:
    """Keys in M7's budget (D209): enough expected defaults at maturity and at the evaluation."""
    mature = np.median(E[:, -1, :], axis=0) >= MIN_EXPECTED_MATURE
    return mature[None, :] & (np.median(E, axis=0) >= MIN_EXPECTED_EVAL)


def fit_monthly(Ob, E, k7, evals) -> dict:
    lo = perf.oe_stats(Ob.astype("float64"), E.astype("float64"))["oe_lower"]
    fam = m7_family(Ob, E, k7)
    out = []
    for i, t in enumerate(evals):
        cols = np.flatnonzero(fam[i])
        if not len(cols):
            continue
        xs = [lo[:, i, j] for j in cols]
        la, lw = common_level(xs, ALPHA_M), common_level(xs, WARN_M)
        out += [{"eval_week": int(t), "key": k7[j], "alert": r(level_of(x, la)), "warn": r(level_of(x, lw))}
                for j, x in zip(cols, xs, strict=True)]
    return {"statistics": out, "min_expected_mature": MIN_EXPECTED_MATURE, "min_expected_eval": MIN_EXPECTED_EVAL,
            "eval_weeks": [int(t) for t in evals]}


# --------------------------------------------------------------------------------------------------- validate
def flags_weekly(X: np.ndarray, keys: list, weekly: dict, level: str = "alert") -> np.ndarray:
    """series x weeks: any budget statistic over its level."""
    idx = {(e["monitor"], e["statistic"], e["key"], e["window"]): e for e in weekly["statistics"]}
    hit = np.zeros(X.shape[:2], dtype=bool)
    for j, k in enumerate(keys):
        e = idx.get(tuple(k[:4]))
        if e is not None:
            x = al.extremeness(X[:, :, j].astype("float64"), e["direction"], e.get("center", 0.0))
            hit |= np.nan_to_num(x, nan=-np.inf) > e[level]
    return hit


def validate(V: dict, keys: list, weekly: dict, monthly: dict, k7: list, evals: list) -> dict:
    X = V["X"]
    a, w = flags_weekly(X, keys, weekly, "alert"), flags_weekly(X, keys, weekly, "warn")
    eps = np.array([len(al.episodes(s)) for s in a])
    out = {"series": int(X.shape[0]),
           "alert_week_share": {"weeks_13_26": r(a[:, 12:].mean()), "weeks_4_12": r(a[:, 3:12].mean()),
                                "weeks_1_3": r(a[:, :3].mean())},
           "warn_week_share_13_26": r(w[:, 12:].mean()),
           "episodes_per_13_weeks": r(eps.mean() * 13 / X.shape[1]),
           "series_with_no_episode": r((eps == 0).mean())}
    kix = {tuple(k[:4]): j for j, k in enumerate(keys)}
    fixed = {}
    for f in FIXED:
        j = kix.get((f["monitor"], f["statistic"], f["key"], f["window"]))
        if j is not None:
            v = X[:, :, j].astype("float64")
            ok = np.isfinite(v)
            fixed[f"{f['monitor']} {f['statistic']} {f['key']}".strip()] = r(al._fixed_hit(v[ok], f["op"], f["value"]).mean())
    out["fixed_rule_week_share"] = fixed
    rep = [(kix[(e["monitor"], e["statistic"], e["key"], e["window"])], e["warn"]) for e in weekly["reported"]]
    rates = [(X[:, 12:, j] > lv).mean() for j, lv in rep]
    out["reported_warn_share"] = {"mean": r(np.mean(rates)), "max": r(np.max(rates))}
    lo = perf.oe_stats(V["O"].astype("float64"), V["E"].astype("float64"))["oe_lower"]
    m = {(e["eval_week"], e["key"]): e for e in monthly["statistics"]}
    per_eval = []
    for i, t in enumerate(evals):
        cols = [(k7.index(key), e) for (tt, key), e in m.items() if tt == t]
        if cols:
            hit = np.zeros(lo.shape[0], dtype=bool)
            for j, e in cols:
                hit |= np.nan_to_num(lo[:, i, j], nan=-np.inf) > e["alert"]
            per_eval.append(hit.mean())
    out["m7_alert_share_per_evaluation"] = {"mean": r(np.mean(per_eval)), "max": r(np.max(per_eval))}
    # D175's budget for the whole system: weekly episodes plus M7 alerts at one evaluation every 4 weeks
    out["false_alerts_per_13_weeks_all_monitors"] = r(eps.mean() * 13 / X.shape[1] + 13 / 4 * np.mean(per_eval))
    return out


FAMILY_FLOOR = 0.0005          # a budget family alerting in fewer null weeks than this is taken as switched off


def family_shares(X: np.ndarray, keys: list, weekly: dict, weeks: tuple[int, int] = CAL) -> list[dict]:
    """Share of null weeks (`weeks`, 1-based) in which each budget family (monitor, statistic) alerts, and any. A
    family that never alerts on the null is invisible in the total, which other families fill (docs/37, finding 1)."""
    idx = {(e["monitor"], e["statistic"], e["key"], e["window"]): e for e in weekly["statistics"]}
    hits: dict[tuple[str, str], np.ndarray] = {}
    count: dict[tuple[str, str], int] = {}
    for j, k in enumerate(keys):
        e = idx.get(tuple(k[:4]))
        if e is None:
            continue
        x = al.extremeness(X[:, weeks[0] - 1:weeks[1], j].astype("float64"), e["direction"], e.get("center", 0.0))
        fk = (k[0], k[1])
        h = np.nan_to_num(x, nan=-np.inf) > e["alert"]
        hits[fk] = hits[fk] | h if fk in hits else h
        count[fk] = count.get(fk, 0) + 1
    rows = [{"monitor": m, "statistic": st, "statistics": count[(m, st)], "alert_week_share": r(h.mean())}
            for (m, st), h in sorted(hits.items())]
    anyh = np.logical_or.reduce(list(hits.values())) if hits else np.zeros((1, 1), bool)
    return rows + [{"monitor": "any", "statistic": "", "statistics": sum(count.values()),
                    "alert_week_share": r(anyh.mean())}]


def quiet_families(rows: list[dict], floor: float = FAMILY_FLOOR) -> list[str]:
    return [f"{x['monitor']} {x['statistic']}" for x in rows if x["monitor"] != "any" and x["alert_week_share"] < floor]


def spreads(F: np.ndarray, One: np.ndarray, keys: list) -> list[dict]:
    """D191: one-level against two-level spread of three statistics, weeks 13-26."""
    kix = {tuple(k[:4]): j for j, k in enumerate(keys)}
    out = []
    for label, k in (("13-week estimated age ratio", ("M6", "estimated_ratio", "age_band", 13)),
                     ("4-week decline share", ("M5", "share", "decline", 4)), ("PSI of PD", ("M4", "psi_pd", "", 1))):
        j = kix[k]
        a, b = (Z[:, CAL[0] - 1:CAL[1], j].astype("float64").ravel() for Z in (One, F))
        out.append({"statistic": label, "one_level_sd": r(np.std(a)), "two_level_sd": r(np.std(b)),
                    "one_level_p99": r(np.quantile(a, 0.99)), "two_level_p99": r(np.quantile(b, 0.99)),
                    "ratio_sd": r(np.std(b) / np.std(a))})
    return out


def d193(codes: nulls.Codes) -> dict:
    rng = np.random.default_rng(193)
    draws = nulls.c_draws(codes, rng, C_DRAWS)
    hw = {n: nulls.catch_halfwidth(codes, rng, n, draws["band"], reps=D193_REPS) for n in D193_GRID}
    enough = [n for n in D193_GRID if hw[n] <= D193_TARGET]
    band = int(((codes.decision == 1) & (codes.route == mon.ROUTES.index("band"))).sum())
    per_week = nulls.PER_WEEK * band / codes.n
    first = enough[0] if enough else None
    return {"half_width_by_files": {str(n): r(v) for n, v in hw.items()}, "target_half_width": D193_TARGET,
            "files_needed": first, "band_files_per_week": r(per_week),
            "weeks_of_reviews": None if first is None else r(first / per_week),
            "c_draws": {k: [r(x) for x in v] for k, v in draws.items()},
            "c_point": {k: r(v["c"]) for k, v in json.loads(REFERENCE.read_text())["review_calibration"].items()}}


# ------------------------------------------------------------------------------------------------ config, report
def build_config(m: dict, weekly: dict, monthly: dict, m8: dict, val: dict) -> dict:
    body = {
        "about": "Phase 9 alert thresholds (ADR 0014 step 4): fitted on half A's two-level nulls, frozen before any "
                 "scenario runs. Regenerate with `make monitor-thresholds`; a change needs a new decision record.",
        "reference_sha256": m["reference_sha256"],
        "halves_manifest_sha256": hashlib.sha256(Path(HALVES_MANIFEST).read_bytes()).hexdigest(),
        "null": {k: m[k] for k in ("weeks", "per_week", "pool_size", "kinds")} | {"calibration_weeks": list(CAL)},
        "budget": {"weekly_alert": ALPHA_W, "weekly_warn": WARN_W, "monthly_alert": ALPHA_M, "monthly_warn": WARN_M,
                   "missing_change_floor": MISSING_FLOOR},
        "schedule": {"assumed": "central"},
        "weekly": {k: v for k, v in weekly.items() if k != "reported"},
        "reported": weekly["reported"],
        "fixed": FIXED,
        "monthly": monthly,
        "m8": {"c_point": m8["c_point"], "c_draws": m8["c_draws"]},
        "validation": val,
    }
    return body | {"fingerprint": al.fingerprint(body)}


def _shown(e: dict, which: str) -> str:
    """A level in the statistic's own units: a lower-direction level is stored negated."""
    v = -e[which] if e["direction"] == "lower" else e[which]
    return f"{'below ' if e['direction'] == 'lower' else ''}{v:.4f}"


def write_report(cfg: dict, m: dict, spread: list, m8: dict, out: Path, families: list[dict] | None = None) -> None:
    v, w, mo = cfg["validation"], cfg["weekly"], cfg["monthly"]
    fam = pd.DataFrame(w["statistics"])
    lines = [
        "# Phase 9 alert thresholds (ADR 0014, step 4: D184, D191, D192, D193, D201, D203, D207-D209; step 5: docs/37)",
        "",
        "*Generated by `make monitor-thresholds` (`credit_risk.monitor.thresholds`) from the stored null series; "
        "regenerated by `make check-reports`. Half A only; half B and the test fold are not read (D176). Weeks are "
        "simulated: the data has no dates (C1). Do not edit by hand.*",
        "",
        "## The null (D191)",
        "",
        f"Each null series draws a pool of {m['pool_size']:,} applicants (the size of half B) from half A with "
        f"replacement, then {m['weeks']} weeks of {m['per_week']:,} from that pool, and compares them with half A's "
        "reference profile: how a scenario on half B is built. "
        f"{KINDS['fit'][0]:,} series set the levels; {KINDS['val'][0]:,} more, with other seeds, only check them; "
        f"{KINDS['one'][0]:,} one-level series (weeks straight from half A) show what D191 changed. Levels are "
        f"calibrated on weeks {CAL[0]}-{CAL[1]}, where every window exists.",
        "",
        "| Statistic (weeks 13-26) | One-level SD | Two-level SD | Two / one | One-level p99 | Two-level p99 |",
        "| --- | --- | --- | --- | --- | --- |",
        *[f"| {s['statistic']} | {s['one_level_sd']:.4f} | {s['two_level_sd']:.4f} | {s['ratio_sd']:.2f} | "
          f"{s['one_level_p99']:.4f} | {s['two_level_p99']:.4f} |" for s in spread],
        "",
        "## Levels",
        "",
        f"Weekly family: {len(fam)} statistics; common rank level {w['level_alert']:.6f} for an alert (6% of null "
        f"weeks with any alert) and {w['level_warn']:.6f} for a warning (25%). Missing-rate changes never alert below "
        f"{cfg['budget']['missing_change_floor']:.1%} (D208). The full table is in `configs/monitoring.yaml`.",
        "",
        "Upper: alert above the level. Both: alert when the distance from the centre exceeds it. Lower: alert below it "
        "(the config stores the negated value, as every level is on one scale where larger is more extreme).",
        "",
        "| Monitor | Statistic | Key | Window | Direction | Centre | Warn | Alert |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {e['monitor']} | {e['statistic']} | {e['key'] or '—'} | {e['window']} | {e['direction']} | "
          f"{format(e['center'], '.4f') if 'center' in e else '—'} | {_shown(e, 'warn')} | {_shown(e, 'alert')} |"
          for e in w["statistics"] if e["statistic"] != "missing_change"],
        "",
        f"Missing-rate changes ({int((fam.statistic == 'missing_change').sum())} inputs, both directions): alert "
        f"half-width from {fam[fam.statistic == 'missing_change'].alert.min():.4f} to "
        f"{fam[fam.statistic == 'missing_change'].alert.max():.4f}; at the floor for "
        f"{int((fam[fam.statistic == 'missing_change'].alert <= cfg['budget']['missing_change_floor']).sum())}.",
        "",
        f"Reported, outside the budget (D203): PSI of the other {len(cfg['reported'])} inputs, warning only, levels "
        f"{min(e['warn'] for e in cfg['reported']):.4f} to {max(e['warn'] for e in cfg['reported']):.4f}.",
        "",
        f"Monthly family (M7, 7% per evaluation; D209: keys with at least {mo['min_expected_mature']:.0f} expected "
        f"defaults at maturity and {mo['min_expected_eval']:.0f} at the evaluation): "
        f"{len(mo['statistics'])} levels over {len({e['eval_week'] for e in mo['statistics']})} evaluations, on the "
        "lower 95% bound of observed over expected defaults.",
        "",
        "Fixed limits, outside the budget:",
        "",
        "| Monitor | Statistic | Key | Window | Rule | Why |",
        "| --- | --- | --- | --- | --- | --- |",
        *[f"| {f['monitor']} | {f['statistic']} | {f['key'] or '—'} | {f['window'] or '—'} | {f['op']} {f['value']:g} | "
          f"{f['note']} |" for f in FIXED],
        "",
        "## Validation on fresh null series (never used to set a level)",
        "",
        "| Check | Result | Target |",
        "| --- | --- | --- |",
        f"| Weeks with any alert, weeks 13-26 | {v['alert_week_share']['weeks_13_26']:.2%} | about 6% |",
        f"| Weeks with any alert, weeks 4-12 / 1-3 | {v['alert_week_share']['weeks_4_12']:.2%} / "
        f"{v['alert_week_share']['weeks_1_3']:.2%} | at most 6% (fewer statistics exist) |",
        f"| Weeks with any warning, weeks 13-26 | {v['warn_week_share_13_26']:.2%} | about 25% |",
        f"| False-alert episodes per 13 weeks, weekly monitors | {v['episodes_per_13_weeks']:.2f} | — |",
        f"| False alerts per 13 weeks, all monitors (weekly episodes + M7 at 13 / 4 evaluations) | "
        f"{v['false_alerts_per_13_weeks_all_monitors']:.2f} | at most 1 (D175) |",
        f"| Series with no false-alert episode in 26 weeks | {v['series_with_no_episode']:.2%} | — |",
        f"| M7: evaluations with any alert (mean / worst) | {v['m7_alert_share_per_evaluation']['mean']:.2%} / "
        f"{v['m7_alert_share_per_evaluation']['max']:.2%} | about 7% |",
        f"| Reported inputs over their warning (mean / worst) | {v['reported_warn_share']['mean']:.2%} / "
        f"{v['reported_warn_share']['max']:.2%} | — |",
        *[f"| Fixed: {k} | {x:.2%} | near 0 on stable data |" for k, x in v["fixed_rule_week_share"].items()],
        "",
        *([] if families is None else [
            "### Alert share by family (weeks 13-26; `docs/37`, finding 1)",
            "",
            "A family that never alerts on the null would not show in the total, because the others fill the budget. "
            f"Each must alert in at least {FAMILY_FLOOR:.2%} of null weeks (a test holds it). Most false alerts come "
            "from the families with many statistics: one common rank level gives every statistic the same tail.",
            "",
            "| Monitor | Statistic | Statistics | Null weeks with an alert |",
            "| --- | --- | --- | --- |",
            *[f"| {x['monitor']} | {x['statistic'] or '—'} | {x['statistics']} | {x['alert_week_share']:.2%} |"
              for x in families],
            "",
            f"Families under the floor: {', '.join(quiet_families(families)) or 'none'}.",
            ""]),
        "## Reviewers (D193, D201)",
        "",
        f"Calibration factor *c* per route: point {', '.join(f'{k} {x:.3f}' for k, x in m8['c_point'].items())}; "
        f"{C_DRAWS:,} bootstrap draws of half A per route kept for M8's interval (D201), band 95% range "
        f"{np.quantile(m8['c_draws']['band'], 0.025):.3f} to {np.quantile(m8['c_draws']['band'], 0.975):.3f}.",
        "",
        "95% half-width of the catch rate at the cutoff, *e* = 0.3 with D123's scaling, no false declines, outcomes "
        "final, one draw of *c* per replicate:",
        "",
        "| Reviewed band files | " + " | ".join(m8["half_width_by_files"]) + " |",
        "| --- | " + " | ".join("---" for _ in m8["half_width_by_files"]) + " |",
        "| Half-width | " + " | ".join(f"{x:.3f}" for x in m8["half_width_by_files"].values()) + " |",
        "",
        (f"**{m8['files_needed']:,} reviewed band files** give a half-width of {m8['target_half_width']} or less: "
         f"about {m8['weeks_of_reviews']:.0f} simulated weeks at {m8['band_files_per_week']:.0f} band files a week, "
         "then the outcome horizon. This is the D193 figure written into D187 #7. Beyond about 2,000 files the "
         "half-width stops shrinking: the uncertainty of *c* itself, estimated from half A's band, sets the floor."
         if m8["files_needed"] else
         f"**No size in the grid reaches a half-width of {m8['target_half_width']}**: the D193 figure is above "
         f"{max(map(int, m8['half_width_by_files'])):,} reviewed band files."),
        "",
        f"Null generation took {sum(m.get('seconds', {}).values()) / 60:.0f} minutes on the machine that ran it "
        "(`data/models/phase9/nulls/meta.json`).",
        "",
        f"Config: `configs/monitoring.yaml`, fingerprint `{cfg['fingerprint']}`.",
        "",
    ]
    (out / "monitoring_thresholds.md").write_text("\n".join(lines))
    js = {"fingerprint": cfg["fingerprint"], "validation": v, "spreads": spread, "weekly_level_alert": w["level_alert"],
          "weekly_level_warn": w["level_warn"], "d193": {k: x for k, x in m8.items() if k != "c_draws"},
          "families": families}
    (out / "monitoring_thresholds.json").write_text(json.dumps(js, indent=1) + "\n")


def report(profile, codes, out: Path, write_config: bool = True) -> dict:
    m = json.loads((NULL_DIR / "meta.json").read_text())
    keys, k7, evals = m["keys"], m["m7_keys"], m["eval_weeks"]
    F = load("fit", KINDS["fit"][0])
    weekly = fit_weekly(F["X"], keys)
    monthly = fit_monthly(F["O"], F["E"], k7, evals)
    One = load("one", KINDS["one"][0])["X"]
    spread = spreads(F["X"], One, keys)
    del F, One
    V = load("val", KINDS["val"][0])
    val = validate(V, keys, weekly, monthly, k7, evals)
    families = family_shares(V["X"], keys, weekly)
    del V
    m8 = d193(codes)
    cfg = build_config(m, weekly, monthly, m8, val)
    text = yaml.safe_dump(cfg, sort_keys=False, width=120)
    if write_config:
        CONFIG.write_text(text)
    write_report(cfg, m, spread, m8, out, families)
    return cfg


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", choices=["nulls", "report"], default=None)
    ap.add_argument("--time-budget", default=0, type=float)
    ap.add_argument("--reports", default=REPORTS, type=Path)
    ap.add_argument("--no-config", action="store_true", help="report only: do not write configs/ (make check-reports)")
    a = ap.parse_args(argv)
    profile, _, codes = inputs()
    if a.only in (None, "nulls") and not generate(profile, codes, a.time_budget):
        return
    if a.only in (None, "report"):
        cfg = report(profile, codes, a.reports, not a.no_config)
        _err(f"{a.reports}/monitoring_thresholds.md; validation: {cfg['validation']['alert_week_share']}, "
             f"episodes per 13 weeks {cfg['validation']['episodes_per_13_weeks']}")


if __name__ == "__main__":
    main()
