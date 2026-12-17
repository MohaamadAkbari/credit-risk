"""Phase 10 step 7a (ADR 0015 D287, D296; D354, D355): S5, a fairness scenario on labelled data, sized on half A.

S5 (D287): from week 5, a young applicant drawn into the week is, with probability `strength`, replaced by one drawn from
the pool's under-25s whose champion PD is above the under-25 median (a channel bringing riskier young applicants). The
young share does not change; their mix does, and approval rates really differ inside it, so the ratio among repayers
moves through composition, which S2 did not do (D236). Strength 1 is D287's "drawn only from" the riskier half.

7a chooses the strength on half A only, by simulation, and commits it before S5 runs on half B (7b):

    series   as v2's three-level null (D232): A* (half A's size, drawn from half A), a pool of half B's size drawn from
             A*, 26 weeks of 2,000 drawn from the pool; the restriction applied to weeks 5-26 at every strength of the
             grid with common random numbers (the same base draws at every strength; strength 0 is the null twin)
    M6       the 13-week estimated ratio per group from the same pieces as `monitors.stat_matrix` (`fair_counts`,
             `rolling`; a test holds them equal), against configs/monitoring_v2.yaml's four M6 lines: budget alerts
             (age band < 0.7437, gender < 0.9427) and fixed floors (age band < 0.75, D98; gender < 0.8, D73)

Rows (pre-registered in ADR 0015 D289, defined here before any half-B read):
    R7.1  an M6 alert on the age-band estimated ratio (budget or fixed) in weeks 13-17: 13-week windows exist from
          week 13, and week 17 is 13 weeks after week 5. The strength is the smallest on the grid whose probability
          is at least 0.95; if none is, full strength with its probability (D296)
    R7.2  the null twin (same seed, strength 0): no M6 alert of any of the four lines in weeks 13-26. Committed only
          if its probability is at least 0.9
    R7.3  |estimated - true| age-band ratio among repayers, pooled over weeks 5-17 (D182's three ratios, as S2's row),
          within a tolerance: the 0.9 quantile of the simulated errors at the chosen strength, rounded up to 0.001

    python -m credit_risk.monitor.s5 simulate [--time-budget S]   chunks of series -> data/models/phase10/s5/ (resumable)
    python -m credit_risk.monitor.s5 commit                       configs/s5.yaml (refuses to overwrite a different one)
    python -m credit_risk.monitor.s5 report [--reports DIR]       reports/s5_strength.md and .json (stored chunks)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.monitor import monitors as mon

OUT = Path("data/models/phase10/s5")
COMMITTED = Path("configs/s5.yaml")
THRESHOLDS = Path("configs/monitoring_v2.yaml")
REPORTS = Path("reports")
SEED = 1865                                      # S5's seed (S0-S4 used 1860-1864)
START, WEEKS, PER_WEEK, WINDOW = 5, 26, 2000, mon.FAIR_WINDOW
DETECT = (WINDOW, START + 12)                    # weeks 13-17
NULL_WEEKS = (WINDOW, WEEKS)                     # weeks 13-26
ERR_WEEKS = (START, START + 12)                  # weeks 5-17, pooled
GRID = tuple(round(0.05 * k, 2) for k in range(0, 21))     # 0 (the twin), 0.05, ..., 1.0
SERIES, CHUNK = 2000, 100
TARGET_DETECT, TARGET_NULL, COVERAGE = 0.95, 0.9, 0.9
YOUNG = mon.GROUPS["age_band"].index("<25")


# ------------------------------------------------------------------------------------------------ the restriction
def risky_young(pd_pool: np.ndarray, young_pool: np.ndarray) -> np.ndarray:
    """The pool's under-25s whose champion PD is above the under-25 median of the pool."""
    young_pool = np.asarray(young_pool, bool)
    if not young_pool.any():
        raise ValueError("no young applicant in the pool")
    med = float(np.median(np.asarray(pd_pool)[young_pool]))
    return young_pool & (np.asarray(pd_pool) > med)


def restrict(positions: np.ndarray, young_pool: np.ndarray, high_pool: np.ndarray, strength: float,
             rng: np.random.Generator) -> np.ndarray:
    """S5's draw: each young position, with probability `strength`, replaced by a risky young one. The coin and the
    replacement are drawn for every position, so strengths share their random numbers (strength 0 = the twin)."""
    pos = np.array(positions, dtype="int64", copy=True)
    hi = np.flatnonzero(high_pool)
    coin = rng.random(pos.shape)
    repl = hi[rng.integers(0, len(hi), pos.shape)]
    m = np.asarray(young_pool, bool)[pos] & (coin < strength)
    pos[m] = repl[m]
    return pos


@lru_cache(maxsize=1)
def half_b_attrs() -> pd.DataFrame:
    """young (audit table) and the champion's PD (Phase 6's stored validation predictions, seed 42) per applicant."""
    from credit_risk.models.tune_boost import load_pickle
    from credit_risk.monitor.scenarios import half_b_audit
    from credit_risk.policy.data import load_fold
    v = load_fold("valid", "cat_C", seed=42, record=load_pickle(Path("data/models/phase6/cat_C.pkl")))
    a = half_b_audit()
    return pd.DataFrame({"young": a["young"].reindex(v.ids).to_numpy(), "pd": v.p}, index=v.ids)


def campaign(strength: float, start_week: int = START, attrs=half_b_attrs):
    """S5's select hook for the replay harness (7b): `draw_with_replacement`'s draw, then `restrict` from week 5."""
    def young_risky_campaign(pool, week, rng, n):
        pool = np.asarray(pool)
        pos = rng.integers(0, len(pool), n)                     # exactly `draw_with_replacement`'s draw
        if week < start_week:
            return pool[pos]
        a = attrs().reindex(pool)
        if a.isna().any().any():
            raise ValueError("applicants without age band or champion PD in the pool")
        young = a["young"].to_numpy(bool)
        return pool[restrict(pos, young, risky_young(a["pd"].to_numpy(), young), strength, rng)]
    return young_risky_campaign


# ---------------------------------------------------------------------------------------------------------- M6
def m6(codes, idx: np.ndarray) -> dict[str, np.ndarray]:
    """The 13-week estimated ratio per group for rows `idx` (weeks x rows): `stat_matrix`'s M6 formula."""
    nw, per = idx.shape
    rows = idx.ravel()
    pos = np.repeat(np.arange(nw), per)
    notdec = (codes.decision[rows] != 2).astype("float64")
    wt = 1.0 - codes.pd[rows]
    out = {}
    for g, levels in mon.GROUPS.items():
        f = mon.fair_counts(pos, nw, codes.groups[g][rows], len(levels), notdec, wt)
        f13 = mon.rolling(f, WINDOW).reshape(nw, len(levels), 4)
        with np.errstate(invalid="ignore", divide="ignore"):
            est = np.where(f13[:, :, 0] > 0, mon._div(f13[:, :, 3], f13[:, :, 2]), np.nan)
            enough = (~np.isnan(est)).sum(axis=1) >= 2
            ratio = np.full(nw, np.nan)
            ok = enough & np.isfinite(np.nanmax(np.where(np.isnan(est), -np.inf, est), axis=1))
            ratio[ok] = np.nanmin(est[ok], axis=1) / np.nanmax(est[ok], axis=1)
        out[g] = ratio
    return out


def lines(path: Path = THRESHOLDS) -> dict:
    """The four M6 alert lines of the frozen v2 thresholds (fingerprint checked by `alerts.load_config`)."""
    from credit_risk.monitor import alerts as al
    cfg = al.load_config(path)
    out = {"fingerprint": cfg["fingerprint"]}
    for r in cfg["weekly"]["statistics"]:
        if r["monitor"] == "M6" and r["statistic"] == "estimated_ratio" and r["window"] == WINDOW:
            assert r["direction"] == "lower"
            out[f"budget:{r['key']}"] = -float(r["alert"])             # alert when the ratio is below this
    for r in cfg["fixed"]:
        if r["monitor"] == "M6" and r["statistic"] == "estimated_ratio" and r["window"] == WINDOW:
            assert r["op"] == "<"
            out[f"fixed:{r['key']}"] = float(r["value"])
    if len(out) != 5:
        raise ValueError(f"expected four M6 lines in {path}, found {len(out) - 1}")
    return out


def ratios_pooled(codes, idx: np.ndarray, weeks: tuple[int, int]) -> tuple[float, float]:
    """(estimated, true) age-band ratio among repayers pooled over `weeks` (D182; `profile.fairness`'s formulas)."""
    rows = idx[weeks[0] - 1:weeks[1]].ravel()
    g = codes.groups["age_band"][rows]
    appr = (codes.decision[rows] != 2).astype("float64")
    w = 1.0 - codes.pd[rows]
    rep = codes.target[rows] == 0
    k = len(mon.GROUPS["age_band"])
    m = g >= 0
    est = np.bincount(g[m], appr[m] * w[m], k) / np.bincount(g[m], w[m], k)
    mr = m & rep
    tru = np.bincount(g[mr], appr[mr], k) / np.maximum(np.bincount(g[mr], minlength=k), 1)
    present_e, present_t = np.bincount(g[m], minlength=k) > 0, np.bincount(g[mr], minlength=k) > 0
    return (float(est[present_e].min() / est[present_e].max()), float(tru[present_t].min() / tru[present_t].max()))


# ------------------------------------------------------------------------------------------------------- simulate
def base_draws(n_a: int, pool_size: int, k: int) -> tuple[np.ndarray, np.ndarray]:
    """(pool, positions weeks x per_week) of series k: the draws of `nulls.three_level_rows` with the series' generator
    (a test holds pool[positions] equal to its rows)."""
    rng = np.random.default_rng([SEED, k])
    a_star = rng.integers(0, n_a, n_a)
    pool = a_star[rng.integers(0, n_a, pool_size)]
    return pool, rng.integers(0, pool_size, (WEEKS, PER_WEEK))


def series(codes, k: int, grid=GRID, pool_size: int | None = None, thr: dict | None = None) -> dict[str, np.ndarray]:
    """One series at every strength of the grid: first alert week of the age-band lines, any M6 alert in weeks
    13-26, and the R7.3 error."""
    pool_size = pool_size or _half_b_size()
    thr = thr or lines()
    pool, pos = base_draws(codes.n, pool_size, k)
    young_pool = codes.groups["age_band"][pool] == YOUNG
    high_pool = risky_young(codes.pd[pool], young_pool)
    first = np.full(len(grid), 0, dtype="int64")
    anym6 = np.zeros(len(grid), bool)
    err = np.full(len(grid), np.nan)
    est_r = np.full(len(grid), np.nan)
    true_r = np.full(len(grid), np.nan)
    for j, s in enumerate(grid):
        r2 = np.random.default_rng([SEED, k, 1])                   # the same coins at every strength
        p = pos.copy()
        p[START - 1:] = restrict(pos[START - 1:], young_pool, high_pool, s, r2)
        idx = pool[p]
        r = m6(codes, idx)
        weeks = np.arange(1, WEEKS + 1)
        age_hit = (r["age_band"] < thr["budget:age_band"]) | (r["age_band"] < thr["fixed:age_band"])
        gen_hit = (r["gender"] < thr["budget:gender"]) | (r["gender"] < thr["fixed:gender"])
        hits = weeks[age_hit & (weeks >= DETECT[0])]
        first[j] = int(hits[0]) if len(hits) else 0
        span = (weeks >= NULL_WEEKS[0]) & (weeks <= NULL_WEEKS[1])
        anym6[j] = bool((age_hit | gen_hit)[span].any())
        e, t = ratios_pooled(codes, idx, ERR_WEEKS)
        est_r[j], true_r[j], err[j] = e, t, abs(e - t)
    return {"first_age_alert": first, "any_m6_alert": anym6, "abs_error": err, "estimated": est_r, "true": true_r}


@lru_cache(maxsize=1)
def _half_b_size() -> int:
    from credit_risk.monitor.halves import load_halves
    return int((load_halves().half == "B").sum())


def chunk_path(c: int, out: Path = OUT) -> Path:
    return Path(out) / f"chunk_{c:03d}.npz"


def simulate(codes, time_budget: float = 0, out: Path = OUT, n_series: int = SERIES) -> bool:
    """Resumable: one file per chunk of series; returns True when every chunk exists."""
    start, longest = time.time(), 0.0
    Path(out).mkdir(parents=True, exist_ok=True)
    thr = lines()
    for c in range(math.ceil(n_series / CHUNK)):
        path = chunk_path(c, out)
        if path.exists():
            continue
        if time_budget and time.time() - start + 1.2 * longest > time_budget:
            print(f"stopped at chunk {c}; run again to continue", file=sys.stderr)
            return False
        t = time.time()
        rs = [series(codes, k, thr=thr) for k in range(c * CHUNK, min((c + 1) * CHUNK, n_series))]
        np.savez(path, **{key: np.stack([r[key] for r in rs]) for key in rs[0]},
                 grid=np.asarray(GRID), thresholds=json.dumps(thr))
        longest = max(longest, time.time() - t)
    return True


def load(out: Path = OUT, n_series: int = SERIES) -> dict[str, np.ndarray]:
    parts = []
    for c in range(math.ceil(n_series / CHUNK)):
        path = chunk_path(c, out)
        if not path.exists():
            raise SystemExit(f"{path} is missing: `make s5-simulate` first")
        z = np.load(path)
        if tuple(z["grid"]) != GRID:
            raise SystemExit(f"{path} was simulated on another grid")
        parts.append({k: z[k] for k in ("first_age_alert", "any_m6_alert", "abs_error", "estimated", "true")})
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


# ------------------------------------------------------------------------------------------------- choose, commit
def choose(sim: dict) -> dict:
    n = len(sim["first_age_alert"])
    det = ((sim["first_age_alert"] >= DETECT[0]) & (sim["first_age_alert"] <= DETECT[1])).mean(axis=0)
    no_alert = (~sim["any_m6_alert"]).mean(axis=0)
    grid = list(GRID)
    ok = [j for j, s in enumerate(grid) if s > 0 and det[j] >= TARGET_DETECT]
    j = ok[0] if ok else len(grid) - 1
    fallback = not ok
    tol = math.ceil(float(np.quantile(sim["abs_error"][:, j], COVERAGE)) * 1000) / 1000
    cover = float((sim["abs_error"][:, j] <= tol).mean())
    twin = float(no_alert[0])
    se = lambda p: math.sqrt(p * (1 - p) / n)  # noqa: E731
    return {"series": n, "grid": grid, "detect_by_strength": [float(x) for x in det],
            "no_m6_alert_by_strength": [float(x) for x in no_alert],
            "strength": grid[j], "fallback_full_strength": fallback,
            "r71_probability": float(det[j]), "r71_se": se(float(det[j])),
            "r72_twin_no_alert_probability": twin, "r72_se": se(twin), "r72_committed": twin >= TARGET_NULL,
            "r73_tolerance": tol, "r73_coverage": cover,
            "mean_estimated_ratio": float(sim["estimated"][:, j].mean()), "mean_true_ratio": float(sim["true"][:, j].mean()),
            "twin_mean_estimated_ratio": float(sim["estimated"][:, 0].mean()),
            "twin_mean_true_ratio": float(sim["true"][:, 0].mean())}


def fingerprint(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def body(sim: dict, thr: dict) -> dict:
    c = choose(sim)
    return {"scenario": "S5", "twin": "S5-null", "seed": SEED, "source": "half_b", "weeks": WEEKS, "per_week": PER_WEEK,
            "start_week": START, "strength": c["strength"], "fallback_full_strength": c["fallback_full_strength"],
            "rows": {"R7.1": {"what": "an M6 alert (budget or fixed) on the 13-week age-band estimated ratio in weeks "
                                      f"{DETECT[0]}-{DETECT[1]}", "probability": round(c["r71_probability"], 4)},
                     "R7.2": {"what": f"the twin (strength 0, same seed): no M6 alert of the four lines in weeks "
                                      f"{NULL_WEEKS[0]}-{NULL_WEEKS[1]}", "probability": round(c["r72_twin_no_alert_probability"], 4),
                              "committed": c["r72_committed"]},
                     "R7.3": {"what": "|estimated - true| age-band ratio among repayers pooled over weeks "
                                      f"{ERR_WEEKS[0]}-{ERR_WEEKS[1]}", "tolerance": c["r73_tolerance"],
                              "probability": round(c["r73_coverage"], 4)}},
            "simulation": {"series": c["series"], "levels": 3, "half_a_rows": None, "grid": c["grid"]},
            "thresholds": {"file": str(THRESHOLDS), "fingerprint": thr["fingerprint"],
                           **{k: v for k, v in thr.items() if k != "fingerprint"}}}


def commit(path: Path = COMMITTED, out: Path = OUT) -> dict:
    thr = lines()
    b = body(load(out), thr)
    from credit_risk.monitor import thresholds as v1
    b["simulation"]["half_a_rows"] = int(v1.inputs()[2].n)
    rec = {**b, "fingerprint": fingerprint(b)}
    if path.exists():
        have = yaml.safe_load(path.read_text())
        if have.get("fingerprint") != rec["fingerprint"]:
            raise SystemExit(f"{path} exists with another fingerprint ({str(have.get('fingerprint'))[:8]}): S5 is "
                             "committed once (D355); nothing written")
        return {**rec, "status": "reproduces"}
    head = ("# ADR 0015 step 7a (D287, D354, D355): S5's strength and its pre-registered probabilities, chosen on half A by\n"
            "# simulation and committed before S5 runs on half B (7b). Written by `make s5-commit`; do not edit.\n")
    path.write_text(head + yaml.safe_dump(rec, sort_keys=False))
    return {**rec, "status": "committed"}


def load_committed(path: Path = COMMITTED) -> dict:
    rec = yaml.safe_load(Path(path).read_text())
    b = {k: v for k, v in rec.items() if k != "fingerprint"}
    if fingerprint(b) != rec.get("fingerprint"):
        raise ValueError(f"{path} does not match its fingerprint: it was edited after it was committed (D355)")
    return rec


# ---------------------------------------------------------------------------------------------------------- report
def recheck_chunk0(out: Path = OUT) -> bool:
    """The first stored chunk recomputed on this machine: every array equal (the stored series are the record)."""
    from credit_risk.monitor import thresholds as v1
    codes = v1.inputs()[2]
    thr = lines()
    z = np.load(chunk_path(0, out))
    rs = [series(codes, k, thr=thr) for k in range(CHUNK)]
    return all(np.array_equal(np.stack([r[key] for r in rs]), z[key], equal_nan=True) for key in rs[0])


def build(out: Path = OUT) -> dict:
    sim = load(out)
    c = choose(sim)
    c["chunk0_recomputed_equal"] = recheck_chunk0(out)
    have = load_committed() if COMMITTED.exists() else None
    c["committed"] = None if have is None else {"fingerprint": have["fingerprint"], "strength": have["strength"],
                                                "matches": have["strength"] == c["strength"]
                                                and have["rows"]["R7.3"]["tolerance"] == c["r73_tolerance"]}
    c["thresholds"] = lines()
    return c


def markdown(c: dict) -> str:
    t = c["thresholds"]
    L = ["# Phase 10 step 7a: S5's strength, chosen on half A (ADR 0015 D287, D296; D354, D355)", "",
         f"{c['series']:,} simulated series per strength, built as v2's three-level null (D232) from half A; the "
         "restriction from week 5 with common random numbers (strength 0 is the null twin). M6 against "
         f"`configs/monitoring_v2.yaml` (`{t['fingerprint'][:8]}`): age band alert below {t['budget:age_band']:.4f} "
         f"(budget) or {t['fixed:age_band']:.2f} (fixed); gender below {t['budget:gender']:.4f} or {t['fixed:gender']:.2f}. "
         "Half B is not read. Regenerate: `make s5-report` (from the stored series).", "",
         "| Row | Definition | Committed |", "|---|---|---|",
         f"| R7.1 | an M6 age-band alert in weeks {DETECT[0]}-{DETECT[1]} at the chosen strength | "
         f"strength **{c['strength']}**{' (full strength: no strength reached 0.95, D296)' if c['fallback_full_strength'] else ''}; "
         f"probability {c['r71_probability']:.4f} (SE {c['r71_se']:.4f}) |",
         f"| R7.2 | the twin: no M6 alert (four lines) in weeks {NULL_WEEKS[0]}-{NULL_WEEKS[1]} | "
         f"{c['r72_twin_no_alert_probability']:.4f} (SE {c['r72_se']:.4f}); "
         f"{'committed (at least 0.9)' if c['r72_committed'] else '**not committed: below 0.9**'} |",
         f"| R7.3 | estimated against true age-band ratio, pooled weeks {ERR_WEEKS[0]}-{ERR_WEEKS[1]} | tolerance "
         f"{c['r73_tolerance']:.3f}; coverage {c['r73_coverage']:.4f} |", "",
         f"At the chosen strength the simulated age-band ratios average {c['mean_estimated_ratio']:.4f} estimated and "
         f"{c['mean_true_ratio']:.4f} true over weeks 5-17; the twin's average {c['twin_mean_estimated_ratio']:.4f} "
         f"and {c['twin_mean_true_ratio']:.4f}.", "",
         f"The first stored chunk of {CHUNK} series, recomputed on this machine, is identical: "
         f"{'yes' if c['chunk0_recomputed_equal'] else '**no**'}. R7.1's estimate is a Monte Carlo number: its 95% "
         f"interval is [{c['r71_probability'] - 1.96 * c['r71_se']:.3f}, {c['r71_probability'] + 1.96 * c['r71_se']:.3f}]; "
         "the strength is the smallest on the grid whose estimate reaches 0.95, as written before the simulation.", "",
         "## Detection by strength", "", "| Strength | P(age-band alert in weeks 13-17) | P(no M6 alert, weeks 13-26) |",
         "|---|---|---|"]
    L += [f"| {s} | {d:.4f} | {n:.4f} |" for s, d, n in zip(c["grid"], c["detect_by_strength"],
                                                              c["no_m6_alert_by_strength"], strict=True)]
    if c["committed"]:
        L += ["", f"`configs/s5.yaml` `{c['committed']['fingerprint'][:8]}`: strength {c['committed']['strength']}; "
              f"matches this simulation {'yes' if c['committed']['matches'] else '**no**'}."]
    else:
        L += ["", "`configs/s5.yaml` not committed yet (`make s5-commit`)."]
    return "\n".join(L) + "\n"


def write(reports: Path = REPORTS) -> dict:
    c = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "s5_strength.json").write_text(json.dumps(c, indent=1, sort_keys=True) + "\n")
    (reports / "s5_strength.md").write_text(markdown(c))
    return c


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("simulate")
    s.add_argument("--time-budget", type=float, default=0)
    sub.add_parser("commit")
    r = sub.add_parser("report")
    r.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    if a.cmd == "simulate":
        from credit_risk.monitor import thresholds as v1
        done = simulate(v1.inputs()[2], a.time_budget)
        print("all chunks done" if done else "not finished", file=sys.stderr)
    elif a.cmd == "commit":
        rec = commit()
        print(f"{rec['status']}: S5 strength {rec['strength']}, fingerprint {rec['fingerprint'][:8]}", file=sys.stderr)
    else:
        c = write(a.reports)
        print(f"strength {c['strength']}; R7.1 {c['r71_probability']:.4f}; R7.2 {c['r72_twin_no_alert_probability']:.4f}; "
              f"R7.3 tolerance {c['r73_tolerance']:.3f}", file=sys.stderr)


if __name__ == "__main__":
    main()
