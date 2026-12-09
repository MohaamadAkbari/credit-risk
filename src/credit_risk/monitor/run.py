"""`make monitor`: the M1-M9 statistics of a decision log (ADR 0014, step 3). Statistics only: no thresholds, no
alerts (step 4), no scenarios (step 6).

    weeks     replay: from the request ids `p9/<scenario>/<week>/<seq>` (D177); live: ISO weeks of `created_utc`;
              --pseudo-weeks N: the decisions cut in request order into N consecutive weeks (a smoke test on a log
              that has none, such as the half-A reference log)
    outcomes  --outcomes split: each applicant's TARGET from the split, its arrival simulated on --schedule (D178);
              validation applicants only, a test-fold applicant stops the run (D176). Without it, M7-M9 are skipped

Outputs: data/models/phase9/<name>/statistics.parquet (M1-M6) and performance.parquet (M7-M9); with the frozen
configs/monitoring.yaml (refused if its fingerprint does not match), alerts.parquet and episodes.parquet; a summary on
standard error.

Usage: python -m credit_risk.monitor.run --log data/models/phase9/reference/decisions.sqlite --name smoke
           --pseudo-weeks 11 --outcomes split
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import alerts as al
from credit_risk.monitor import log as mlog
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import outcomes as oc
from credit_risk.monitor import performance as perf

OUT = Path("data/models/phase9")
PROFILE = Path("configs/monitoring_reference.json")
POLICY = Path("data/models/phase8/bundle/policy.json")


def pseudo_weeks(decisions: pd.DataFrame, n: int) -> pd.Series:
    """Weeks 1..n: the decisions in request order, cut into n consecutive parts of near-equal size."""
    order = decisions.assign(_pos=np.arange(len(decisions))).sort_values(["request_id", "_pos"]).index
    w = np.empty(len(order), dtype="int64")
    for k, part in enumerate(np.array_split(np.arange(len(order)), n), start=1):
        w[part] = k
    return pd.Series(w, index=order).reindex(decisions.index)


def split_targets(decisions: pd.DataFrame) -> pd.Series:
    from credit_risk.data.split import load_split
    split = load_split()
    ids = decisions["applicant_id"]
    fold = split["fold"].reindex(ids.to_numpy())
    if (fold == "test").any() or fold.isna().any():
        raise SystemExit("the log holds applicants outside the training and validation folds: the test fold stays "
                         "closed (D176)")
    return pd.Series(split["TARGET"].reindex(ids.to_numpy()).to_numpy(), index=decisions.index)


def summary(stats: pd.DataFrame, perf_tab: pd.DataFrame | None) -> pd.DataFrame:
    """One row per week: the largest drift numbers and the decision mix (for reading, not for alerting)."""
    s = stats[stats.window == 1]
    rows = {}
    for wk, g in s.groupby("week"):
        psi = g[g.statistic == "psi"]
        miss = g[g.statistic == "missing_change"]
        share = g[(g.monitor == "M5") & (g.statistic == "share")].set_index("key")["value"]
        one = g.set_index("statistic")["value"][~g.set_index("statistic").index.duplicated()]
        rows[wk] = {"max_psi_alerted": psi[psi.alerted].value.max(), "max_psi_other": psi[~psi.alerted].value.max(),
                    "max_abs_missing_change": miss.value.abs().max(), "psi_pd": one.get("psi_pd"),
                    "mean_pd": one.get("mean_pd"), "approve": share.get("approve"), "review": share.get("review"),
                    "decline": share.get("decline"), "psi_top_reason": one.get("psi_top_reason")}
    return pd.DataFrame(rows).T.rename_axis("week")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", required=True, type=Path)
    ap.add_argument("--name", required=True)
    ap.add_argument("--mode", choices=["replay", "live"], default="replay")
    ap.add_argument("--pseudo-weeks", type=int, default=0)
    ap.add_argument("--outcomes", choices=["none", "split"], default="none")
    ap.add_argument("--schedule", default="central", help="the schedule outcomes arrive on (simulation)")
    ap.add_argument("--assumed", default="central", help="the schedule the monitors assume (M7, M8)")
    ap.add_argument("--profile", default=PROFILE, type=Path)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args(argv)
    profile = json.loads(a.profile.read_text())
    policy = json.loads(POLICY.read_text())
    L = mlog.read(a.log, expect_version=profile["model_version"])
    week = pseudo_weeks(L.decisions, a.pseudo_weeks) if a.pseudo_weeks else mon.week_index(L.decisions, a.mode)
    out = OUT / a.name
    out.mkdir(parents=True, exist_ok=True)
    stats = mon.weekly(L, profile, week)
    stats.to_parquet(out / "statistics.parquet", index=False)
    cfg = al.load_config() if al.CONFIG.exists() else None          # refuses a config that does not match (D184)
    ptab = None
    if a.outcomes == "split":
        o = oc.simulate(L.decisions, week, split_targets(L.decisions), L.reviews, a.schedule, a.seed, a.name)
        c = {k: v["c"] for k, v in profile.get("review_calibration", {}).items()}
        draws = cfg["m8"]["c_draws"] if cfg else None
        ptab = perf.performance(L, week, o, policy, assumed=a.assumed, c=c, c_draws=draws)
        ptab.to_parquet(out / "performance.parquet", index=False)
    if cfg is not None:
        alerts = al.evaluate(stats, cfg)
        if ptab is not None:
            alerts = pd.concat([alerts, al.evaluate_monthly(ptab, cfg)], ignore_index=True)
        alerts.to_parquet(out / "alerts.parquet", index=False)
        ep = al.episode_table(alerts[alerts.monitor != "M7"], range(int(week.min()), int(week.max()) + 1))
        ep.to_parquet(out / "episodes.parquet", index=False)
        n = alerts.groupby(["level", "kind"]).size().to_dict()
        print(f"alerts: {n}; system episodes (weekly monitors): {int((ep.monitor == 'any').sum())}", file=sys.stderr)
    with pd.option_context("display.width", 200, "display.max_columns", 20, "display.float_format", "{:.4f}".format):
        print(summary(stats, ptab).to_string(), file=sys.stderr)
        if ptab is not None:
            m7 = ptab[(ptab.monitor == "M7") & (ptab.cohort == "all") & (ptab.key == "all")]
            print(m7.pivot(index="eval_week", columns="statistic", values="value").to_string(), file=sys.stderr)
    print(f"{out}/statistics.parquet ({len(stats):,} rows)" + (f", performance.parquet ({len(ptab):,} rows)"
                                                               if ptab is not None else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
