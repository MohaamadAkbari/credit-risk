"""`make monitor`: the M1-M9 statistics of a decision log, and with the frozen thresholds its alerts and episodes
(ADR 0014, steps 3-5).

    weeks     replay: from the request ids `p9/<scenario>/<week>/<seq>` (D177); live: ISO weeks of `created_utc`;
              --pseudo-weeks N: the decisions cut in request order into N consecutive weeks (a smoke test on a log
              that has none, such as the half-A reference log)
    outcomes  --outcomes split: each applicant's TARGET from the split, its arrival simulated on --schedule (D178);
              validation applicants only, a test-fold applicant stops the run (D176). --outcomes scenario: the
              eventual outcomes the replay harness fixed (`targets.parquet` beside the log, or beside the scored log for
              a review variant). --outcomes feed --feed DIR: the accepted events of an ingested outcome feed
              (`credit_risk.monitor.feed`, ADR 0015 D282), refused if DIR was ingested against another log; the only
              source in live use. Without any of them, M7-M9 are skipped
    rejected  in replay mode, the harness's count of rejected requests per week (`rejected.jsonl`, D179 gap 1) for M1;
              in live mode, the log's own `rejected` table (400, 413 and 422 only; ADR 0015, D283)
    version   the log must come from the served system the reference profile describes; otherwise the run stops.
              --statistics-only skips that check and every threshold (for a log of another bundle, e.g. in CI)

Outputs: data/models/phase9/<name>/statistics.parquet (M1-M6) and performance.parquet (M7-M9); with the frozen
config (refused if its fingerprint does not match), alerts.parquet and episodes.parquet; a summary on standard error.
--config v1 (default: configs/monitoring.yaml, the record) or v2 (configs/monitoring_v2.yaml: the three-level null,
D232, and M8 on matured cohorts, D233) or a path. The second reading writes to <scenario>/v2 (D234).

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
CONFIGS = {"v1": al.CONFIG, "v2": Path("configs/monitoring_v2.yaml")}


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


def outcome_seed_name(L: mlog.Log, a) -> str:
    """The name that seeds the outcome draws (D216): in replay mode the scenario of the request ids, so a reviewer
    variant (another folder, another --name) gets the same arrival draws as its scenario; otherwise --name."""
    if a.mode == "replay" and not a.pseudo_weeks:
        names = sorted(set(mlog.replay_weeks(L.decisions)["scenario"]))
        if len(names) == 1:
            return names[0]
    return a.name


def scenario_targets(log: Path, decisions: pd.DataFrame) -> pd.Series:
    """The eventual outcomes the replay harness fixed for this log's decisions (`targets.parquet`)."""
    from credit_risk.monitor.replay import TARGETS
    p = next((q / TARGETS for q in (Path(log).parent, Path(log).parent.parent) if (q / TARGETS).exists()), None)
    if p is None:
        raise SystemExit(f"no {TARGETS} beside {log} or its parent folder: run the harness's score phase to the end")
    t = pd.read_parquet(p)["target"]
    missing = ~decisions.index.isin(t.index)
    if missing.any():
        raise SystemExit(f"{int(missing.sum())} decision(s) of {log} have no target in {p}")
    return t.reindex(decisions.index)


def perf_table(L: mlog.Log, week: pd.Series, o: pd.DataFrame, profile: dict, cfg: dict | None,
               assumed: str = "central") -> pd.DataFrame:
    """M7-M9 from an outcome table (simulated, or from the feed), with the reference's review calibration and the
    config's c draws and M8 setting: the one call `main` and the feed's R2.1 check share."""
    policy = json.loads(POLICY.read_text())
    c = {k: v["c"] for k, v in profile.get("review_calibration", {}).items()}
    draws = cfg["m8"]["c_draws"] if cfg else None
    matured = bool(cfg.get("m8", {}).get("matured_only", False)) if cfg else False     # D233: v2 only
    return perf.performance(L, week, o, policy, assumed=assumed, c=c, c_draws=draws, m8_matured_only=matured)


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
    ap.add_argument("--outcomes", choices=["none", "split", "scenario", "feed"], default="none")
    ap.add_argument("--feed", type=Path, help="with --outcomes feed: the folder `feed ingest` wrote")
    ap.add_argument("--schedule", default="central", help="the schedule outcomes arrive on (simulation)")
    ap.add_argument("--assumed", default="central", help="the schedule the monitors assume (M7, M8)")
    ap.add_argument("--profile", default=PROFILE, type=Path)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--features-json", type=Path, default=mlog.BUNDLE_FEATURES,
                    help="the bundle's features.json (which logged inputs are text)")
    ap.add_argument("--statistics-only", action="store_true",
                    help="no model-version check against the reference and no thresholds (a log of another bundle)")
    ap.add_argument("--root", type=Path, default=OUT, help="outputs go to ROOT/<name> (default data/models/phase9)")
    ap.add_argument("--config", default="v1",
                    help="frozen thresholds: v1 (the record, default), v2 (D232, D233) or a path")
    a = ap.parse_args(argv)
    profile = json.loads(a.profile.read_text())
    spec = mlog.feature_spec(features_json=a.features_json)
    try:
        L = mlog.read(a.log, spec, expect_version=None if a.statistics_only else profile["model_version"],
                      immutable=True)                                   # a stored log, only read (item 50)
    except ValueError as err:
        if "was written by" not in str(err):
            raise
        raise SystemExit(f"{err}: the reference profile and the frozen thresholds belong to "
                         f"{profile['model_version']} (D184). Use --statistics-only for statistics without them.") from None
    week = pseudo_weeks(L.decisions, a.pseudo_weeks) if a.pseudo_weeks else mon.week_index(L.decisions, a.mode)
    out = Path(a.root) / a.name
    out.mkdir(parents=True, exist_ok=True)
    rejected = None
    if a.mode == "replay" and not a.pseudo_weeks:
        from credit_risk.monitor.replay import rejected_per_week
        rejected = rejected_per_week(a.log.parent)
    elif a.mode == "live":
        rejected = mlog.rejected_live_weeks(a.log)              # the log's own `rejected` table (ADR 0015, D283)
    stats = mon.weekly(L, profile, week, rejected)
    stats.to_parquet(out / "statistics.parquet", index=False)
    cfg_path = CONFIGS.get(a.config, Path(a.config))
    if a.config != "v1" and not cfg_path.exists():
        raise SystemExit(f"no config {cfg_path}")
    cfg = al.load_config(cfg_path) if cfg_path.exists() and not a.statistics_only else None   # refuses a mismatch
    ptab = None
    if a.outcomes == "feed":
        from credit_risk.monitor import feed as fd
        if a.feed is None:
            raise SystemExit("--outcomes feed needs --feed DIR (the folder `feed ingest` wrote)")
        o = fd.to_outcomes(fd.load(a.feed, L.decisions), L.decisions, L.reviews, week)
    elif a.outcomes != "none":
        target = split_targets(L.decisions) if a.outcomes == "split" else scenario_targets(a.log, L.decisions)
        o = oc.simulate(L.decisions, week, target, L.reviews, a.schedule, a.seed, outcome_seed_name(L, a))
    if a.outcomes != "none":
        ptab = perf_table(L, week, o, profile, cfg, a.assumed)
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
