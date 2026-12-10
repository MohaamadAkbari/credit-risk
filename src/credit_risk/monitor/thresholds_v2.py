"""`make monitor-thresholds-v2`: thresholds v2, fitted on a three-level null (ADR 0014, D232; step 6c). Half A only.

Step 4's procedure (`credit_risk.monitor.thresholds`: the same families, budget, floors, calibration weeks, fit and
validation code) with one change, the null (D232): each series first draws A*, half A's size from half A with
replacement, then the half-B-sized pool from A*, then the weeks; everything is still compared with half A's fixed
reference. M8's draws of c follow the same A* (D201): the c of each fit series' A*. M8 reads matured cohorts only
(D233), written into the config as `m8.matured_only`. Nothing from half B or any scenario is read.

    nulls    fit 10,000 and val 5,000 three-level series, one 2,000 one-level series, fresh seeds, into
             data/models/phase9/nulls_v2/ (chunks written whole, so several workers can share the work and a stopped
             run resumes: --worker i --workers n, --time-budget)
    report   configs/monitoring_v2.yaml (its own fingerprint; `configs/monitoring.yaml`, v1, is the record and is not
             touched) and reports/monitoring_thresholds_v2.md / .json: the v1/v2 spreads, the M7 spread of three
             segments, the levels beside v1's, the validation on fresh v2 series (and v1's levels on the same series),
             the per-family table, the D193 figure under v2. Reads only stored arrays and the half-A log, so
             `make check-reports` regenerates it

Usage: python -m credit_risk.monitor.thresholds_v2 [--only nulls|report] [--worker 0 --workers 3] [--time-budget 150]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import yaml

from credit_risk.monitor import alerts as al
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import nulls
from credit_risk.monitor import thresholds as v1
from credit_risk.monitor.halves import MANIFEST as HALVES_MANIFEST
from credit_risk.monitor.profile import r

NULL_DIR = Path("data/models/phase9/nulls_v2")
CONFIG = Path("configs/monitoring_v2.yaml")
REPORTS = v1.REPORTS
NAME = "monitoring_thresholds_v2"
KINDS = {"fit": (10_000, 1100, 3), "val": (5_000, 2100, 3), "one": (2_000, 3100, 1)}   # series, seed, levels
C_ROUTES = ("band", "missing_bureau_history")
SEGMENTS = (("Thin-file", "thin_file=yes"), ("Men", "gender=M"), ("Under-25s", "age_band=<25"))
SEGMENT_EVALS = (9, 25, 53)


def _err(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


def meta(profile: dict, codes: nulls.Codes) -> dict:
    m = v1.meta(profile, codes)
    m["kinds"] = {k: {"series": n, "seed": s, "levels": lv, "chunk": v1.CHUNK} for k, (n, s, lv) in KINDS.items()}
    m["a_size"] = int(codes.n)
    m["c_routes"] = list(C_ROUTES)
    return m


def chunks() -> list[tuple[str, int]]:
    return [(kind, k) for kind, (n, _, _) in KINDS.items() for k in range(n // v1.CHUNK)]


def chunk_path(kind: str, k: int) -> Path:
    return NULL_DIR / f"{kind}_{k:03d}.npz"


def make_chunk(kind: str, k: int, profile: dict, codes: nulls.Codes, m: dict) -> dict[str, np.ndarray]:
    _, seed, levels = KINDS[kind]
    rng = np.random.default_rng([seed, k])
    X, Ob, E, C = [], [], [], []
    for _ in range(v1.CHUNK):
        if levels == 3:
            a_star, idx = nulls.three_level_rows(rng, codes.n, m["pool_size"])
            c = nulls.c_of(codes, a_star)
            C.append([c.get(rt, np.nan) for rt in C_ROUTES])
        else:
            idx = nulls.series_rows(rng, codes.n, m["pool_size"], two_level=False)
        _, x = mon.stat_matrix(nulls.counts_for(codes, idx), profile)
        X.append(x[:, m["keep"]].astype("float32"))
        if kind != "one":
            _, o, e = nulls.m7_for(codes, idx, rng, m["eval_weeks"])
            Ob.append(o.astype("float32"))
            E.append(e.astype("float32"))
    out = {"X": np.stack(X)}
    if Ob:
        out |= {"O": np.stack(Ob), "E": np.stack(E)}
    if C:
        out["C"] = np.asarray(C, dtype="float64")
    return out


def generate(profile, codes, worker: int = 0, workers: int = 1, time_budget: float = 0) -> bool:
    """Write this worker's missing chunks (each whole, by rename); True when every chunk of every kind exists."""
    NULL_DIR.mkdir(parents=True, exist_ok=True)
    m = meta(profile, codes)
    mp = NULL_DIR / "meta.json"
    if mp.exists():
        if json.loads(mp.read_text()) != m:
            raise SystemExit(f"{mp} was written for other settings: remove {NULL_DIR} to start again")
    else:
        tmp = mp.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(m, indent=1) + "\n")
        os.replace(tmp, mp)
    t_end = time.time() + time_budget if time_budget else float("inf")
    for i, (kind, k) in enumerate(chunks()):
        f = chunk_path(kind, k)
        if i % workers != worker or f.exists():
            continue
        if time.time() > t_end:
            _err("time budget used; run again to continue")
            break
        t0 = time.time()
        arrays = make_chunk(kind, k, profile, codes, m)
        tmp = f.with_name(f"{f.stem}.{os.getpid()}.tmp.npz")
        np.savez(tmp, seconds=np.array(time.time() - t0), **arrays)
        os.replace(tmp, f)
        _err(f"  {f.name}: {v1.CHUNK} series in {time.time() - t0:.0f} s")
    return all(chunk_path(kind, k).exists() for kind, k in chunks())


def load(kind: str, null_dir: Path = NULL_DIR, n_series: int | None = None, cols=None) -> dict[str, np.ndarray]:
    """A kind's chunks concatenated; `cols`: only these statistic columns of X (to keep memory down)."""
    n = n_series or KINDS[kind][0]
    parts = [np.load(null_dir / f"{kind}_{k:03d}.npz") for k in range(n // v1.CHUNK)]
    out = {}
    for a in parts[0].files:
        if a == "seconds":
            out[a] = np.array([float(p[a]) for p in parts])
        elif a == "X" and cols is not None:
            out[a] = np.concatenate([p[a][:, :, cols] for p in parts])
        else:
            out[a] = np.concatenate([p[a] for p in parts])
    return out


# ------------------------------------------------------------------------------------------------------- report
def spreads(keys: list) -> list[dict]:
    """One-, two- (v1's fit) and three-level (v2's fit) spread of the step 4 statistics, weeks 13-26."""
    kix = {tuple(k[:4]): j for j, k in enumerate(keys)}
    want = (("13-week estimated age ratio", ("M6", "estimated_ratio", "age_band", 13)),
            ("4-week decline share", ("M5", "share", "decline", 4)), ("PSI of PD", ("M4", "psi_pd", "", 1)))
    cols = [kix[k] for _, k in want]
    one = load("one", cols=cols)["X"]
    two = load("fit", v1.NULL_DIR, v1.KINDS["fit"][0], cols=cols)["X"]
    three = load("fit", cols=cols)["X"]
    out = []
    for i, (label, _) in enumerate(want):
        a, b, c = (Z[:, v1.CAL[0] - 1:v1.CAL[1], i].astype("float64").ravel() for Z in (one, two, three))
        out.append({"statistic": label, "one_level_sd": r(np.std(a)), "two_level_sd": r(np.std(b)),
                    "three_level_sd": r(np.std(c)), "ratio_three_two": r(np.std(c) / np.std(b)),
                    "two_level_p01": r(np.quantile(b, 0.01)), "three_level_p01": r(np.quantile(c, 0.01)),
                    "two_level_p99": r(np.quantile(b, 0.99)), "three_level_p99": r(np.quantile(c, 0.99))})
    return out


def m7_spreads(F1: dict, F2: dict, k7: list, evals: list) -> list[dict]:
    """O/E of three segments at three evaluations in the v1 (two-level) and v2 (three-level) fit nulls."""
    out = []
    for label, key in SEGMENTS:
        j = k7.index(key)
        for t in SEGMENT_EVALS:
            i = evals.index(t)
            row = {"segment": label, "key": key, "eval_week": t}
            for tag, F in (("v1", F1), ("v2", F2)):
                o, e = F["O"][:, i, j].astype("float64"), F["E"][:, i, j].astype("float64")
                oe = o[e > 0] / e[e > 0]
                row |= {f"{tag}_median": r(np.median(oe)), f"{tag}_sd": r(np.std(oe))}
            row["ratio_sd"] = r(row["v2_sd"] / row["v1_sd"])
            out.append(row)
    return out


def d193(codes: nulls.Codes, c_draws: dict[str, list]) -> dict:
    rng = np.random.default_rng(193)
    band = np.asarray(c_draws["band"], dtype="float64")
    hw = {n: nulls.catch_halfwidth(codes, rng, n, band, reps=v1.D193_REPS, three_level=True) for n in v1.D193_GRID}
    enough = [n for n in v1.D193_GRID if hw[n] <= v1.D193_TARGET]
    nb = int(((codes.decision == 1) & (codes.route == mon.ROUTES.index("band"))).sum())
    per_week = nulls.PER_WEEK * nb / codes.n
    first = enough[0] if enough else None
    return {"half_width_by_files": {str(n): r(v) for n, v in hw.items()}, "target_half_width": v1.D193_TARGET,
            "files_needed": first, "band_files_per_week": r(per_week),
            "weeks_of_reviews": None if first is None else r(first / per_week)}


def build_config(m: dict, weekly: dict, monthly: dict, c_draws: dict, val: dict) -> dict:
    c_point = {k: r(v["c"]) for k, v in json.loads(v1.REFERENCE.read_text())["review_calibration"].items()}
    body = {
        "about": "Phase 9 alert thresholds v2 (ADR 0014, D232-D234; step 6c): step 4's procedure on half A's "
                 "three-level nulls (A*, then a half-B-sized pool, then weeks) and M8 on matured cohorts (D233). "
                 "Fitted on half A only, without reading any scenario. configs/monitoring.yaml (v1) is the record of "
                 "step 6; this file is the second reading's and step 7's. Regenerate with `make "
                 "monitor-thresholds-v2`; a change needs a new decision record.",
        "version": "v2",
        "reference_sha256": m["reference_sha256"],
        "halves_manifest_sha256": hashlib.sha256(Path(HALVES_MANIFEST).read_bytes()).hexdigest(),
        "null": {k: m[k] for k in ("weeks", "per_week", "pool_size", "a_size", "kinds")}
        | {"levels": 3, "calibration_weeks": list(v1.CAL)},
        "budget": {"weekly_alert": v1.ALPHA_W, "weekly_warn": v1.WARN_W, "monthly_alert": v1.ALPHA_M,
                   "monthly_warn": v1.WARN_M, "missing_change_floor": v1.MISSING_FLOOR},
        "schedule": {"assumed": "central"},
        "weekly": {k: v for k, v in weekly.items() if k != "reported"},
        "reported": weekly["reported"],
        "fixed": v1.FIXED,
        "monthly": monthly,
        "m8": {"matured_only": True, "c_point": c_point, "c_draws": c_draws,
               "c_draws_from": f"the A* of the first {v1.C_DRAWS:,} fit series (D201, D232)"},
        "validation": val,
    }
    return body | {"fingerprint": al.fingerprint(body)}


def _pct(x) -> str:
    return f"{x:.2%}"


def write_report(cfg: dict, cfg1: dict, m: dict, spread: list, m7s: list, val1: dict, families: list, d: dict,
                 d193_v1: dict, seconds: float, out: Path) -> None:
    v, w, mo = cfg["validation"], cfg["weekly"], cfg["monthly"]
    w1 = {(e["monitor"], e["statistic"], e["key"], e["window"]): e for e in cfg1["weekly"]["statistics"]}
    m71 = {(e["eval_week"], e["key"]): e for e in cfg1["monthly"]["statistics"]}
    m72 = {(e["eval_week"], e["key"]): e for e in mo["statistics"]}
    miss = [e for e in w["statistics"] if e["statistic"] == "missing_change"]
    cd = np.asarray(cfg["m8"]["c_draws"]["band"])
    lines = [
        "# Phase 9 alert thresholds v2 (ADR 0014, step 6c: D232, D233)",
        "",
        "*Generated by `make monitor-thresholds-v2` (`credit_risk.monitor.thresholds_v2`) from the stored null series; "
        "regenerated by `make check-reports`. Half A only; half B, the scenarios and the test fold are not read (D176, "
        "D232). Weeks are simulated: the data has no dates (C1). Do not edit by hand. Thresholds v1 "
        "(`configs/monitoring.yaml`, `reports/monitoring_thresholds.md`) stay as the record of step 6.*",
        "",
        "## The null (D232)",
        "",
        f"Each series draws A* ({m['a_size']:,} rows, half A's size, from half A with replacement: the population as "
        f"half A might have been), then a pool of {m['pool_size']:,} (half B's size) from A*, then {m['weeks']} weeks "
        f"of {m['per_week']:,} from the pool, and compares them with half A's fixed reference, as production does. "
        "The two-level null of v1 (D191) left out the first draw, so it measured how a second sample differs from half "
        "A as if half A were the population. Everything else is step 4's procedure, unchanged: the same families, "
        f"budget (6% of weeks, 7% per evaluation), floors and calibration weeks {v1.CAL[0]}-{v1.CAL[1]}. "
        f"{KINDS['fit'][0]:,} series set the levels; {KINDS['val'][0]:,} more, with other seeds, only check them; "
        f"{KINDS['one'][0]:,} one-level series are kept for the comparison. All seeds are new.",
        "",
        "| Statistic (weeks 13-26) | One-level SD | Two-level SD (v1) | Three-level SD (v2) | Three / two | "
        "p1, two / three | p99, two / three |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {s['statistic']} | {s['one_level_sd']:.4f} | {s['two_level_sd']:.4f} | {s['three_level_sd']:.4f} | "
          f"{s['ratio_three_two']:.2f} | {s['two_level_p01']:.4f} / {s['three_level_p01']:.4f} | "
          f"{s['two_level_p99']:.4f} / {s['three_level_p99']:.4f} |" for s in spread],
        "",
        "M7's observed over expected defaults among auto-approved files, for the three segments of `docs/39` (null "
        "series only; no scenario number is used here):",
        "",
        "| Segment | Evaluation | Median, v1 | SD, v1 | Median, v2 | SD, v2 | SD v2 / v1 | Alert level (lower bound), "
        "v1 / v2 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {s['segment']} | {s['eval_week']} | {s['v1_median']:.3f} | {s['v1_sd']:.3f} | {s['v2_median']:.3f} | "
          f"{s['v2_sd']:.3f} | {s['ratio_sd']:.2f} | "
          + " / ".join("—" if (s['eval_week'], s['key']) not in mm else f"{mm[(s['eval_week'], s['key'])]['alert']:.3f}"
                       for mm in (m71, m72)) + " |" for s in m7s],
        "",
        "## Levels",
        "",
        f"Weekly family: {len(w['statistics'])} statistics; common rank level {w['level_alert']:.6f} for an alert "
        f"(v1 {cfg1['weekly']['level_alert']:.6f}) and {w['level_warn']:.6f} for a warning (v1 "
        f"{cfg1['weekly']['level_warn']:.6f}). The common rank level barely moves: the budget is the same; what moves "
        "is each statistic's null quantile, which is now wider.",
        "",
        "| Monitor | Statistic | Key | Window | Direction | Centre | Warn | Alert | Alert, v1 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {e['monitor']} | {e['statistic']} | {e['key'] or '—'} | {e['window']} | {e['direction']} | "
          f"{format(e['center'], '.4f') if 'center' in e else '—'} | {v1._shown(e, 'warn')} | {v1._shown(e, 'alert')} | "
          + (v1._shown(w1[k], "alert") if (k := (e["monitor"], e["statistic"], e["key"], e["window"])) in w1 else "—")
          + " |" for e in w["statistics"] if e["statistic"] != "missing_change"],
        "",
        f"Missing-rate changes ({len(miss)} inputs, both directions): alert half-width from "
        f"{min(e['alert'] for e in miss):.4f} to {max(e['alert'] for e in miss):.4f}; at the "
        f"{cfg['budget']['missing_change_floor']:.1%} floor for "
        f"{sum(e['alert'] <= cfg['budget']['missing_change_floor'] for e in miss)} (v1: "
        f"{sum(e['alert'] <= v1.MISSING_FLOOR for e in cfg1['weekly']['statistics'] if e['statistic'] == 'missing_change')}).",
        "",
        f"Reported, outside the budget (D203): PSI of the other {len(cfg['reported'])} inputs, warning only, levels "
        f"{min(e['warn'] for e in cfg['reported']):.4f} to {max(e['warn'] for e in cfg['reported']):.4f}.",
        "",
        f"Monthly family (M7, 7% per evaluation; D209 keys): {len(mo['statistics'])} levels over "
        f"{len({e['eval_week'] for e in mo['statistics']})} evaluations (v1: {len(cfg1['monthly']['statistics'])}).",
        "",
        "Fixed limits: as v1 (`reports/monitoring_thresholds.md`); D235 reads their alerts as true readings, never "
        "false alerts. M8 reads reviewed band files of cohorts past the 52-week horizon only (D233); an earlier "
        "evaluation reports \"not matured\" and cannot alert.",
        "",
        "## Validation on fresh three-level series (never used to set a level)",
        "",
        "The last column applies v1's frozen levels to the same series: how often v1 would alert on a stable stream "
        "when half A's own sampling noise is counted.",
        "",
        "| Check | v2 | Target | v1's levels on the same series |",
        "| --- | --- | --- | --- |",
        f"| Weeks with any alert, weeks 13-26 | {_pct(v['alert_week_share']['weeks_13_26'])} | about 6% | "
        f"{_pct(val1['alert_week_share']['weeks_13_26'])} |",
        f"| Weeks with any alert, weeks 4-12 / 1-3 | {_pct(v['alert_week_share']['weeks_4_12'])} / "
        f"{_pct(v['alert_week_share']['weeks_1_3'])} | at most 6% | {_pct(val1['alert_week_share']['weeks_4_12'])} / "
        f"{_pct(val1['alert_week_share']['weeks_1_3'])} |",
        f"| Weeks with any warning, weeks 13-26 | {_pct(v['warn_week_share_13_26'])} | about 25% | "
        f"{_pct(val1['warn_week_share_13_26'])} |",
        f"| False-alert episodes per 13 weeks, weekly monitors | {v['episodes_per_13_weeks']:.2f} | — | "
        f"{val1['episodes_per_13_weeks']:.2f} |",
        f"| False alerts per 13 weeks, all monitors | {v['false_alerts_per_13_weeks_all_monitors']:.2f} | at most 1 "
        f"(D175) | {val1['false_alerts_per_13_weeks_all_monitors']:.2f} |",
        f"| Series with no false-alert episode in 26 weeks | {_pct(v['series_with_no_episode'])} | — | "
        f"{_pct(val1['series_with_no_episode'])} |",
        f"| M7: evaluations with any alert (mean / worst) | {_pct(v['m7_alert_share_per_evaluation']['mean'])} / "
        f"{_pct(v['m7_alert_share_per_evaluation']['max'])} | about 7% | "
        f"{_pct(val1['m7_alert_share_per_evaluation']['mean'])} / {_pct(val1['m7_alert_share_per_evaluation']['max'])} |",
        f"| Reported inputs over their warning (mean / worst) | {_pct(v['reported_warn_share']['mean'])} / "
        f"{_pct(v['reported_warn_share']['max'])} | — | {_pct(val1['reported_warn_share']['mean'])} / "
        f"{_pct(val1['reported_warn_share']['max'])} |",
        *[f"| Fixed: {k} | {_pct(x)} | — | {_pct(val1['fixed_rule_week_share'][k])} |"
          for k, x in v["fixed_rule_week_share"].items()],
        "",
        "Fixed-limit rates are what a stable half-B-like stream would show under the three-level null; they are business "
        "limits, not part of the budget (D184, D235).",
        "",
        "### Alert share by family (weeks 13-26)",
        "",
        f"Each budget family must alert in at least {v1.FAMILY_FLOOR:.2%} of null weeks (the step 4 test).",
        "",
        "| Monitor | Statistic | Statistics | Null weeks with an alert |",
        "| --- | --- | --- | --- |",
        *[f"| {x['monitor']} | {x['statistic'] or '—'} | {x['statistics']} | {_pct(x['alert_week_share'])} |"
          for x in families],
        "",
        f"Families under the floor: {', '.join(v1.quiet_families(families)) or 'none'}.",
        "",
        "## Reviewers under v2 (D193, D201, D233)",
        "",
        f"Calibration factor *c*: point {', '.join(f'{k} {x:.3f}' for k, x in cfg['m8']['c_point'].items())} (half "
        f"A, unchanged); {len(cd):,} draws for M8's interval, each the band's *c* on one fit series' A*: 95% range "
        f"{np.quantile(cd, 0.025):.3f} to {np.quantile(cd, 0.975):.3f} (v1: "
        f"{np.quantile(cfg1['m8']['c_draws']['band'], 0.025):.3f} to "
        f"{np.quantile(cfg1['m8']['c_draws']['band'], 0.975):.3f}).",
        "",
        "95% half-width of the catch rate at the cutoff, recomputed under v2 (files drawn from the band of an A* per "
        "replicate; *e* = 0.3 with D123's scaling, no false declines, outcomes final, one draw of *c* each). D187 #7 "
        "is not edited (D221); this is reported beside it.",
        "",
        "| Reviewed band files | " + " | ".join(d["half_width_by_files"]) + " |",
        "| --- | " + " | ".join("---" for _ in d["half_width_by_files"]) + " |",
        "| Half-width, v2 | " + " | ".join(f"{x:.3f}" for x in d["half_width_by_files"].values()) + " |",
        "| Half-width, v1 | " + " | ".join(f"{x:.3f}" for x in d193_v1.values()) + " |",
        "",
        (f"Under v2, **{d['files_needed']:,} reviewed band files** give a half-width of {d['target_half_width']} or "
         f"less (about {d['weeks_of_reviews']:.0f} simulated weeks at {d['band_files_per_week']:.0f} band files a week, "
         "then the 52-week outcome horizon)." if d["files_needed"] else
         f"Under v2, **no size in the grid reaches a half-width of {d['target_half_width']}**."),
        "",
        "The two figures answer different questions. v2 copies a scenario on half B: its reviewed files are drawn again "
        "and again from one finite sample (about a thousand band files), whose own make-up adds spread that more files "
        "cannot remove. v1 copies fresh applicants, as in production, where the floor is set by *c* alone. D187 #7's "
        "1,200 files is the production figure; the v2 row is the one to read beside S0.",
        "",
        f"Null generation took {seconds / 60:.0f} minutes of compute on the machine that ran it (the sum over chunks, "
        "several workers in parallel).",
        "",
        f"Config: `configs/monitoring_v2.yaml`, fingerprint `{cfg['fingerprint']}`. v1: `{cfg1['fingerprint']}`.",
        "",
    ]
    (out / f"{NAME}.md").write_text("\n".join(lines))
    js = {"fingerprint": cfg["fingerprint"], "v1_fingerprint": cfg1["fingerprint"], "validation": v,
          "validation_v1_levels": val1, "spreads": spread, "m7_spreads": m7s,
          "weekly_level_alert": w["level_alert"], "weekly_level_warn": w["level_warn"], "d193": d,
          "families": families}
    (out / f"{NAME}.json").write_text(json.dumps(js, indent=1) + "\n")


def report(profile, codes, out: Path, write_config: bool = True) -> dict:
    m = json.loads((NULL_DIR / "meta.json").read_text())
    keys, k7, evals = m["keys"], m["m7_keys"], m["eval_weeks"]
    cfg1 = yaml.safe_load(v1.CONFIG.read_text())
    F = load("fit")
    seconds = float(F["seconds"].sum())
    weekly = v1.fit_weekly(F["X"], keys)
    monthly = v1.fit_monthly(F["O"], F["E"], k7, evals)
    c_draws = {rt: [r(x) for x in F["C"][:v1.C_DRAWS, j]] for j, rt in enumerate(C_ROUTES)}
    del F["X"]
    F1 = load("fit", v1.NULL_DIR, v1.KINDS["fit"][0], cols=[0])
    m7s = m7_spreads(F1, F, k7, evals)
    del F, F1
    spread = spreads(keys)
    V = load("val")
    val = v1.validate(V, keys, weekly, monthly, k7, evals)
    val1 = v1.validate(V, keys, cfg1["weekly"] | {"reported": cfg1["reported"]}, cfg1["monthly"], k7, evals)
    families = v1.family_shares(V["X"], keys, weekly)
    seconds += float(V["seconds"].sum()) + float(load("one", cols=[0])["seconds"].sum())
    del V
    d = d193(codes, c_draws)
    cfg = build_config(m, weekly, monthly, c_draws, val)
    if write_config:
        CONFIG.write_text(yaml.safe_dump(cfg, sort_keys=False, width=120))
    d193_v1 = json.loads((v1.REPORTS / "monitoring_thresholds.json").read_text())["d193"]["half_width_by_files"]
    write_report(cfg, cfg1, m, spread, m7s, val1, families, d, d193_v1, seconds, out)
    return cfg


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", choices=["nulls", "report"], default=None)
    ap.add_argument("--time-budget", default=0, type=float)
    ap.add_argument("--worker", default=0, type=int)
    ap.add_argument("--workers", default=1, type=int)
    ap.add_argument("--reports", default=REPORTS, type=Path)
    ap.add_argument("--no-config", action="store_true", help="report only: do not write configs/ (make check-reports)")
    a = ap.parse_args(argv)
    profile, _, codes = v1.inputs()
    if a.only in (None, "nulls") and not generate(profile, codes, a.worker, a.workers, a.time_budget):
        return
    if a.only in (None, "report"):
        cfg = report(profile, codes, a.reports, not a.no_config)
        _err(f"{a.reports}/{NAME}.md; validation: {cfg['validation']['alert_week_share']}, "
             f"false alerts per 13 weeks {cfg['validation']['false_alerts_per_13_weeks_all_monitors']}")


if __name__ == "__main__":
    main()
