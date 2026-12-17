"""ADR 0014 D187's expected results as code: the judging rules, committed before any scenario runs (step 6a, D221).

One function per D187 row. Each reads the monitor outputs (`statistics`, `alerts`, `performance`, written by
`make monitor` into the scenario's folder) and, where it must, the logged decisions and the scenario's outcomes, and
returns {"row", "scenario", "expected", "observed", "pass", "how"}. Every choice D187 leaves open is fixed here and
listed in `how`; a rule found wrong after the runs is reported, not edited (D221).

Common choices:
    alert        a row of alerts.parquet with level "alert"; "budget" alerts are the frozen thresholds (D184),
                 "fixed" alerts the absolute limits; warnings never count as alerts
    episodes     D192's episodes of the weekly monitors M1-M6, budget alerts only, over weeks 1-26 ("any" row)
    latency      M1's p99 rule is judged on the container run only (D194): left out in-process
    first alert  for M7 and M8, the first evaluation week (eval weeks 5, 9, 13, ...) with an alert, after the change
                 week when there is one; earlier alerts are reported as false alerts
    variants     S0's reviewer variants are the folders S0/e0-f0, S0/e0.6-f0, S0/e0.3-f0.1 and S0 itself (e0.3-f0)
    slow         the slow-schedule monitor outputs are in <scenario>/slow
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from credit_risk.monitor import alerts as al
from credit_risk.monitor import log as mlog
from credit_risk.monitor import profile as pf

ROOT = Path("data/models/phase9")
SERVED = "cat_C-s42/policy-a524b440/bundle-aa8cfa983572"
WEEKS = 26
WEEKLY = ("M1", "M2", "M3", "M4", "M5", "M6")
TERM = "CREDIT_TERM"
ENQUIRY = tuple(f"AMT_REQ_CREDIT_BUREAU_{p}" for p in ("HOUR", "DAY", "WEEK", "MON", "QRT", "YEAR"))
CHANGE = {"S2": 5, "S3": 9, "S4": 9}
VARIANTS = {"e0-f0": (0.0, 0.0), "e0.3-f0": (0.3, 0.0), "e0.6-f0": (0.6, 0.0), "e0.3-f0.1": (0.3, 0.1)}
D213_E0 = (0.12, 0.15)                      # e = 0 reads about 0.12; "about" = within the interval half-width 0.15
FAIRNESS_TOL = 0.01


def bureau_inputs(manifest: Path = mlog.FEATURE_MANIFEST) -> tuple[str, ...]:
    """The inputs built from the bureau and bureau_balance tables (feature manifest block "bureau")."""
    return tuple(json.loads(Path(manifest).read_text())["blocks"]["bureau"]["features"])


@dataclass
class Run:
    """The monitor outputs of one scenario folder, and (if asked) its logged decisions and outcomes."""
    stats: pd.DataFrame
    alerts: pd.DataFrame
    perf: pd.DataFrame | None = None
    decisions: pd.DataFrame | None = None
    target: pd.Series | None = None

    @classmethod
    def load(cls, folder: Path, log_folder: Path | None = None, with_log: bool = False) -> Run:
        folder = Path(folder)
        perf = pd.read_parquet(folder / "performance.parquet") if (folder / "performance.parquet").exists() else None
        r = cls(pd.read_parquet(folder / "statistics.parquet"), pd.read_parquet(folder / "alerts.parquet"), perf)
        if with_log:
            lf = Path(log_folder or folder)
            r.decisions = decisions(lf / "decisions.sqlite")
            t = lf / "targets.parquet"
            if t.exists():
                r.target = pd.read_parquet(t)["target"].reindex(r.decisions.index)
        return r


def decisions(sqlite: Path) -> pd.DataFrame:
    """The decision columns the rules need, without the 158 inputs (fast)."""
    c = sqlite3.connect(f"file:{sqlite}?mode=ro", uri=True)
    try:
        d = pd.read_sql("SELECT decision_id, request_id, model_version, pd, decision, gender, age_band FROM decisions", c)
    finally:
        c.close()
    d = d.set_index("decision_id")
    d["week"] = mlog.replay_weeks(d)["week"]
    return d


def _out(row, scenario, expected, observed, ok, how) -> dict:
    return {"row": row, "scenario": scenario, "expected": expected, "observed": observed,
            "pass": None if ok is None else bool(ok), "how": how}


def _alerts(a: pd.DataFrame, monitor=None, statistic=None, key=None, window=None, kind=None, level="alert",
            weeks=None) -> pd.DataFrame:
    m = a.level == level
    for col, v in (("monitor", monitor), ("statistic", statistic), ("key", key), ("window", window), ("kind", kind)):
        if v is not None:
            m &= a[col].isin(v) if isinstance(v, (tuple, list, set)) else (a[col] == v)
    if weeks is not None:
        m &= a.week.isin(list(weeks))
    return a[m]


def weekly_episodes(a: pd.DataFrame, weeks: int = WEEKS) -> int:
    """D192 episodes of M1-M6 budget alerts, system-wide."""
    b = _alerts(a, monitor=WEEKLY, kind="budget")
    ep = al.episode_table(b, range(1, weeks + 1), kinds=("budget",))
    return int((ep.monitor == "any").sum())


def _stat(s: pd.DataFrame, monitor, statistic, key, window, weeks) -> float:
    m = (s.monitor == monitor) & (s.statistic == statistic) & (s.key == key) & (s.window == window) & s.week.isin(weeks)
    return float(s.loc[m, "value"].mean())


def first_alert(a: pd.DataFrame, monitor: str, key: str, after: int = 0) -> int | None:
    w = _alerts(a, monitor=monitor, key=key)
    w = sorted(int(x) for x in w.week if x > after)
    return w[0] if w else None


def age_ratios(d: pd.DataFrame, target: pd.Series | None, weeks=None) -> dict:
    """D182's three age-band ratios (plain, estimated among repayers, true among repayers) over the given weeks."""
    x = d if weeks is None else d[d.week.isin(list(weeks))]
    fa = pf.fairness(x, None if target is None else target.reindex(x.index))["age_band"]
    return {k: float(v["ratio"]) for k, v in fa.items()}


# ----------------------------------------------------------------------------------------------------------- rows
def row1(s0: Run) -> dict:
    a = s0.alerts
    eps = weekly_episodes(a)
    fixed = _alerts(a, kind="fixed")
    fixed = fixed[~((fixed.monitor == "M1") & (fixed.statistic == "p99_server_ms_single"))]
    m7, m8 = _alerts(a, monitor="M7"), _alerts(a, monitor="M8")
    ok = eps <= 4 and fixed.empty and m7.empty and m8.empty
    return _out(1, "S0", "at most 4 false alert episodes (M1-M6) in 26 weeks; no fixed-rule alert; no M7 or M8 alert",
                {"episodes": eps, "fixed_alerts": int(len(fixed)), "m7_alerts": int(len(m7)), "m8_alerts": int(len(m8)),
                 "fixed_rules": sorted(set(fixed.statistic + " " + fixed.key))}, ok,
                "every S0 alert is false; episodes of M1-M6 budget alerts (D192); fixed rules except M1 latency (D194); "
                "M7 and M8 alerts at any evaluation")


def row2(s1: Run) -> dict:
    a, s = s1.alerts, s1.stats
    m3 = set(_alerts(a, monitor="M3", statistic="psi", kind="budget", weeks=[1]).key)
    rep = set(_alerts(a, monitor="M3", statistic="psi", kind="reported", level="warn", weeks=[1]).key)
    enquiry = sorted(rep & set(ENQUIRY))
    m4 = sorted(set(_alerts(a, monitor="M4", kind="budget", weeks=[1]).statistic))
    change = _stat(s, "M5", "share_change", "decline", 1, range(1, WEEKS + 1))
    m5 = sorted(int(w) for w in _alerts(a, monitor="M5", statistic="share_change", key="decline", kind="budget").week)
    m6 = _alerts(a, monitor="M6", kind="fixed")
    parts = {"m3_week1_at_least_5": len(m3) >= 5, "credit_term_alerts": TERM in m3,
             "enquiry_warn_at_least_3_of_6": len(enquiry) >= 3, "contract_type_warns": "NAME_CONTRACT_TYPE" in rep,
             "m4_alerts_week1": bool(m4), "decline_share_falls": change < 0, "decline_change_alerts": bool(m5),
             "m6_no_floor": m6.empty}
    return _out(2, "S1", "M3 alerts in week 1 on >= 5 of the 20 alerted inputs, the term among them, the enquiry "
                "features (D41) also shifting; M4 alerts; M5's decline share falls about 1.3 points and alerts as a "
                "change; M6 crosses no floor",
                {"m3_week1": sorted(m3), "enquiry_warn_week1": enquiry, "contract_type_warn_week1":
                 "NAME_CONTRACT_TYPE" in rep, "m4_week1": m4, "mean_decline_change": round(change, 4),
                 "decline_change_alert_weeks": m5, "m6_floor_alerts": int(len(m6)), "parts": parts}, all(parts.values()),
                "week 1 budget alerts on M3 PSI (>= 5, CREDIT_TERM among them); the enquiry inputs "
                "AMT_REQ_CREDIT_BUREAU_* and NAME_CONTRACT_TYPE are not alerted (D203), so judged on reported PSI over "
                "the warn level in week 1 (>= 3 of the 6 enquiry inputs, and NAME_CONTRACT_TYPE); any M4 budget alert in "
                "week 1; the mean weekly change of the decline share over weeks 1-26 below 0, and a budget alert on it "
                "in any week (its alert level is a change of 2.2 points, larger than the predicted 1.3); no M6 fixed "
                "(floor) alert in any week")


def row3(s2: Run) -> dict:
    a, s, c = s2.alerts, s2.stats, CHANGE["S2"]
    m5 = sorted(set(_alerts(a, monitor="M5", weeks=[c, c + 1]).statistic + " " +
                    _alerts(a, monitor="M5", weeks=[c, c + 1]).key))
    up = {k: _stat(s, "M5", "share", k, 1, [c, c + 1]) - _stat(s, "M5", "share", k, 1, range(1, c))
          for k in ("decline", "review")}
    m6 = first_alert(_alerts(a, monitor="M6", statistic="estimated_ratio", kind="budget"), "M6", "age_band", c - 1)
    pre, post = age_ratios(s2.decisions, None, range(1, c)), age_ratios(s2.decisions, None, range(c, c + 13))
    moves = {k: post[k] - pre[k] for k in ("plain", "estimated")}
    parts = {"m5_alerts_weeks_5_6": bool(m5), "declines_and_reviews_up": all(v > 0 for v in up.values()),
             "m6_age_alert_by_week_17": m6 is not None and m6 <= c + 12,
             "plain_moves_further": abs(moves["plain"]) > abs(moves["estimated"])}
    return _out(3, "S2", "M5 alerts within 2 weeks of week 5 (declines and reviews up); M6's estimated age ratio crosses "
                "its threshold within 13 weeks; the plain ratio moves further than the estimated one",
                {"m5_alerts_weeks_5_6": m5, "share_change_vs_weeks_1_4": {k: round(v, 4) for k, v in up.items()},
                 "m6_first_age_alert_week": m6, "age_ratio_weeks_1_4": {k: round(v, 4) for k, v in pre.items()},
                 "age_ratio_weeks_5_17": {k: round(v, 4) for k, v in post.items()},
                 "moves": {k: round(v, 4) for k, v in moves.items()}, "parts": parts}, all(parts.values()),
                "any M5 alert (budget or fixed) in week 5 or 6; the weekly decline and review shares of weeks 5-6 above "
                "their mean over weeks 1-4; an M6 budget alert on the 13-week estimated age ratio in weeks 5-17 (the "
                "13-week windows exist from week 13); the plain and estimated age ratios pooled over weeks 1-4 and over "
                "weeks 5-17 from the log (no 13-week window ends in week 4), the plain one changing more in absolute "
                "value")


def row4(s3: Run, bureau: tuple[str, ...] | None = None) -> dict:
    a, s, c = s3.alerts, s3.stats, CHANGE["S3"]
    bureau = bureau or bureau_inputs()
    m2 = set(_alerts(a, monitor="M2", statistic="missing_change", kind="budget", weeks=[c]).key)
    up = _stat(s, "M5", "share", "review", 1, range(c, c + 4)) - _stat(s, "M5", "share", "review", 1, range(1, c))
    cap = sorted(int(w) for w in _alerts(a, monitor="M5", statistic="share", key="review", window=4,
                                         weeks=range(c, c + 4)).week)
    parts = {"m2_bureau_alerts_week9": bool(m2 & set(bureau)), "review_share_rises": up > 0, "capacity_alert_by_12": bool(cap)}
    return _out(4, "S3", "M2 alerts in week 9 on the bureau inputs; M5's review share rises and the rolling capacity "
                "alert fires within 4 weeks",
                {"m2_week9_bureau": sorted(m2 & set(bureau)), "m2_week9_other": sorted(m2 - set(bureau)),
                 "bureau_inputs": len(bureau), "review_share_change_weeks_9_12_vs_1_8": round(up, 4),
                 "capacity_alert_weeks": cap, "parts": parts}, all(parts.values()),
                "M2 budget alerts on missing-rate change in week 9 on at least one of the 24 inputs of the bureau block "
                "of the feature manifest (BUR_*, BB_*; the AMT_REQ_CREDIT_BUREAU_* inputs come from the application and "
                "do not change); the weekly review share's mean over weeks 9-12 above its mean over weeks 1-8; a budget "
                "alert on M5's 4-week review share in weeks 9-12")


def row5(s4: Run, s0: Run, s4_slow: Run) -> dict:
    c, seg = CHANGE["S4"], "income_type=Working"
    e4, e0 = weekly_episodes(s4.alerts), weekly_episodes(s0.alerts)
    central = first_alert(s4.alerts, "M7", seg, c)
    slow = first_alert(s4_slow.alerts, "M7", seg, c)
    overall = first_alert(s4.alerts, "M7", "all", c)
    early = sorted(int(w) for w in _alerts(s4.alerts, monitor="M7", key=seg).week if w <= c)
    parts = {"weekly_as_s0": e4 <= e0 + 2,
             "segment_alert_6_to_16_weeks_after": central is not None and c + 6 <= central <= c + 16,
             "slow_later": central is not None and (slow is None or slow > central),
             "overall_later": central is not None and (overall is None or overall > central)}
    return _out(5, "S4", "M1-M6 behave as S0; M7 alerts on the Working segment 6-16 weeks after week 9 under the central "
                "schedule, later under the slow one; overall M7 later than the segment",
                {"episodes_s4": e4, "episodes_s0": e0, "segment_first_alert": central, "segment_first_alert_slow": slow,
                 "overall_first_alert": overall, "segment_alerts_before_change": early, "parts": parts},
                all(parts.values()),
                "M1-M6 episodes in S4 at most S0's + 2; M7 budget alerts on key income_type=Working (all cohorts to "
                "date, as evaluate_monthly judges); the first evaluation after week 9 with an alert must be week 15-25 "
                "(of the evaluations 17, 21, 25); under the slow schedule it must come later or not at all; the first "
                "alert on key all after week 9 later than the segment's or none; a segment alert before week 9 is "
                "reported as false")


def row6(run: Run, scenario: str) -> dict:
    r = age_ratios(run.decisions, run.target)
    err = r["estimated"] - r["true"]
    return _out(6, scenario, f"the estimated age ratio over the whole scenario within {FAIRNESS_TOL} of the true ratio",
                {k: round(v, 4) for k, v in r.items()} | {"estimate_minus_true": round(err, 4)},
                abs(err) <= FAIRNESS_TOL,
                "D182 measures over all decisions of weeks 1-26 from the log; true = approval rate among repayers by the "
                "scenario's outcomes (targets.parquet, so S4's changed outcomes); age band ratio")


def row7(variants: dict[str, Run]) -> dict:
    obs, cover, alerts = {}, {}, 0
    for v, (e, f) in VARIANTS.items():
        p = variants[v].perf
        m8 = p[(p.monitor == "M8") & (p.key == "band")]
        last = m8[m8.eval_week == m8.eval_week.max()].set_index("statistic")["value"]
        obs[v] = {k: round(float(last[k]), 4) for k in ("files", "e_hat", "e_lower", "e_upper", "f_hat", "f_lower",
                                                         "f_upper")} | {"eval_week": int(m8.eval_week.max())}
        cover[v] = {"e": bool(last["e_lower"] <= e <= last["e_upper"]), "f": bool(last["f_lower"] <= f <= last["f_upper"])}
        alerts += len(_alerts(variants[v].alerts, monitor="M8"))
    e0 = obs["e0-f0"]["e_hat"]
    parts = {"covers_e_at_0_0.3_0.6": all(cover[v]["e"] for v in ("e0-f0", "e0.3-f0", "e0.6-f0")),
             "no_m8_alert": alerts == 0, "d213_e0_about_0.12": abs(e0 - D213_E0[0]) <= D213_E0[1]}
    return _out(7, "S0", "ê's interval covers e at 0, 0.3 and 0.6 on the band; at e = 0 ê reads about 0.12 and M8 does "
                "not alert (D213)", {"variants": obs, "covers": cover, "m8_alerts": alerts, "parts": parts},
                all(parts.values()),
                "M8 on the band route at the last evaluation (all cohorts past the horizon), central schedule; coverage "
                "of e by [e_lower, e_upper] for e0-f0, e0.3-f0 and e0.6-f0; f's coverage reported (D187 names e only); "
                "no M8 alert in any of the four variants; 'about 0.12' read as within 0.15 (the interval half-width)")


PHASE9_END = "4637b8b"     # Phase 9's merge commit: row 8 reads Phase 9's code, not Phase 10's (ADR 0015, D304)


def row8(runs: dict[str, Run], commit: str | None) -> dict:
    versions = sorted({v for r in runs.values() if r.decisions is not None for v in set(r.decisions.model_version)})
    serve_diff = None
    if commit:
        serve_diff = subprocess.run(["git", "--no-optional-locks", "diff", "--stat", commit, PHASE9_END, "--",
                                     "src/credit_risk/serve", "configs/phase7.yaml", "Dockerfile",
                                     "requirements-serve.txt"], capture_output=True, text=True).stdout.strip()
    vm_ok = versions == [SERVED] and not serve_diff                 # serve_diff None: no commit given, not checked
    return _out(8, "all", "serve-parity unchanged; image digest 9516e7a99a36 unchanged; make test green",
                {"model_versions": versions, "serve_code_changed_since_commit": serve_diff,
                 "image_digest_and_make_test": "owner, step 8"}, None if vm_ok else False,
                "on the VM: every scenario log written by the served bundle (model version) and no change to the "
                "serving code, its requirements, the Dockerfile or the policy since the pre-registered commit; the image "
                "digest and make test on the owner's Mac in step 8, so the row stays open (pass = None) until then")


# ------------------------------------------------------------------------------------------------------- per scenario
def judge(scenario: str, root: Path = ROOT, commit: str | None = None) -> list[dict]:
    """D187's rows that belong to a scenario's report."""
    root = Path(root)
    if scenario == "S0":
        s0 = Run.load(root / "S0", with_log=True)
        rows = [row1(s0), row6(s0, "S0")]
        variants = {v: (s0 if v == "e0.3-f0" else Run.load(root / "S0" / v)) for v in VARIANTS}
        rows.append(row7(variants))
        logs = {s: Run(pd.DataFrame(), pd.DataFrame(), decisions=decisions(root / s / "decisions.sqlite"))
                for s in ("S0", "S1", "S2", "S3", "S4") if (root / s / "decisions.sqlite").exists()}
        rows.append(row8(logs, commit))
        return rows
    if scenario == "S1":
        return [row2(Run.load(root / "S1"))]
    if scenario == "S2":
        r = Run.load(root / "S2", with_log=True)
        return [row3(r), row6(r, "S2")]
    if scenario == "S3":
        r = Run.load(root / "S3", with_log=True)
        return [row4(r), row6(r, "S3")]
    if scenario == "S4":
        r = Run.load(root / "S4", with_log=True)
        return [row5(r, Run.load(root / "S0"), Run.load(root / "S4" / "slow")), row6(r, "S4")]
    return []


def summary(rows: list[dict]) -> str:
    n = len(rows)
    passed = sum(r["pass"] is True for r in rows)
    failed = sum(r["pass"] is False for r in rows)
    return f"{passed} of {n} pass, {failed} fail, {n - passed - failed} open"



# ----------------------------------------------------------------------------- ADR 0015 step 7b: S5 (D287, D363)
# Written and tested before S5 runs on half B. The weeks come from `monitor.s5`, the definitions 7a simulated with;
# the tolerance from the committed configs/s5.yaml.

def row_r71(s5run: Run) -> dict:
    from credit_risk.monitor import s5
    lo, hi = s5.DETECT
    hits = _alerts(s5run.alerts, monitor="M6", statistic="estimated_ratio", key="age_band", kind=("budget", "fixed"))
    weeks = sorted({int(w) for w in hits.week})
    first = weeks[0] if weeks else None
    kinds = sorted(set(hits[hits.week == first].kind)) if first is not None else []
    return _out("R7.1", "S5", f"an M6 alert (budget or fixed) on the 13-week estimated age ratio in weeks {lo}-{hi}",
                {"first_alert_week": first, "first_alert_kinds": kinds, "alert_weeks": weeks},
                first is not None and lo <= first <= hi,
                "the first alert-level row of alerts.parquet for M6 estimated_ratio, key age_band, kind budget or "
                f"fixed (configs/monitoring_v2.yaml); pass when it falls in weeks {lo}-{hi}: 13-week windows exist "
                "from week 13 (D362), and week 17 is 13 weeks after week 5")


def row_r72(null: Run) -> dict:
    from credit_risk.monitor import s5
    lo, hi = s5.NULL_WEEKS
    hits = _alerts(null.alerts, monitor="M6", statistic="estimated_ratio", kind=("budget", "fixed"),
                   weeks=range(lo, hi + 1))
    seen = sorted({(int(r.week), str(r.key), str(r.kind)) for r in hits.itertuples()})
    return _out("R7.2", "S5-null", f"no M6 alert in weeks {lo}-{hi} (the four lines: age band and gender, budget and "
                "fixed)", {"alerts": seen}, not seen,
                "alert-level rows of alerts.parquet for M6 estimated_ratio, any key, kind budget or fixed, weeks "
                f"{lo}-{hi}; pass when there is none")


def row_r73(s5run: Run, tolerance: float) -> dict:
    from credit_risk.monitor import s5
    lo, hi = s5.ERR_WEEKS
    r = age_ratios(s5run.decisions, s5run.target, range(lo, hi + 1))
    err = abs(r["estimated"] - r["true"])
    return _out("R7.3", "S5", f"the estimated age ratio within {tolerance} of the true ratio among repayers, pooled over "
                f"weeks {lo}-{hi}", {"estimated": round(r["estimated"], 4), "true": round(r["true"], 4),
                                     "plain": round(r["plain"], 4), "abs_error": round(err, 4), "tolerance": tolerance},
                err <= tolerance,
                "D182's ratios from the logged decisions of weeks 5-17 and the scenario's outcomes (targets.parquet), "
                "as row 6; the tolerance committed in configs/s5.yaml (7a: the 0.9 quantile of the simulated error)")


def judge_s5(root: Path, tolerance: float) -> list[dict]:
    root = Path(root)
    s5run = Run.load(root / "S5", with_log=True)
    return [row_r71(s5run), row_r72(Run.load(root / "S5-null")), row_r73(s5run, tolerance)]
