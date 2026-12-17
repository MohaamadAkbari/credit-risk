"""Feed health (ADR 0015, D283): is the credit-bureau feed reaching the service?

Two readings, from the decision log alone plus, for the second, the feed owner's own count:

    share      F1, the share of decisions logged with BUR_NO_RECORD = 1 per week (simulated weeks in replay, ISO weeks
               in live use, as the monitors' weeks). A fixed limit (D235's sense: a reading, not a drift test), outside
               D175's false-alert budget as D184 allows: alert when a week's share exceeds half A's share plus 5
               points (`configs/feed_health.yaml`, from the half-A reference log). It shows that inputs look thin; it
               cannot say why: thin-file applicants arriving (S2) and a lost feed (S3) raise it alike
    shortfall  F2, per window (a simulated week in replay, a UTC day in live use): the feed owner's count of
               applications sent with bureau records, minus the log's count of decisions with BUR_NO_RECORD = 0. A
               shortfall above 0 CONFIRMS a loss: the runbook's third check (D250) as a command

The upstream count is a file with columns `window` and `applications_with_bureau_records`. In simulation it is the
scenario's plan before its records hook: each planned application counts if its applicant has bureau records with full
records (`BUR_NO_RECORD` = 0 in data/processed/features_C.parquet, built by the pipeline the service reproduces exactly,
D135). Stored logs are only read (immutable=1, D273).

    python -m credit_risk.monitor.feedcheck config                     configs/feed_health.yaml from the half-A log
    python -m credit_risk.monitor.feedcheck upstream --scenario-dir D --out FILE     the simulated upstream count
    python -m credit_risk.monitor.feedcheck check --log L [--upstream FILE] [--mode replay|live] [--out DIR]
    python -m credit_risk.monitor.feedcheck report [--reports DIR]     R3.2-R3.4 -> reports/feed_loss.md and .json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import yaml

from credit_risk.monitor import log as mlog

CONFIG = Path("configs/feed_health.yaml")
REFERENCE_LOG = Path("data/models/phase9/reference/decisions.sqlite")
FEATURES = Path("data/processed/features_C.parquet")
MARGIN = 0.05
UPSTREAM_COLUMNS = ["window", "applications_with_bureau_records"]


# ------------------------------------------------------------------------------------------------------- reading
def flags(log: Path, immutable: bool = True) -> pd.DataFrame:
    """Per decision: request id, time and the logged BUR_NO_RECORD, without unpacking the other 157 inputs."""
    uri = f"{Path(log).resolve().as_uri()}?{'immutable=1' if immutable else 'mode=ro'}"
    c = sqlite3.connect(uri, uri=True)
    try:
        d = pd.read_sql("SELECT decision_id, request_id, created_utc, applicant_id, "
                        "json_extract(features, '$.BUR_NO_RECORD') AS bur_no_record FROM decisions ORDER BY rowid", c)
    finally:
        c.close()
    return d.set_index("decision_id")


def weeks(d: pd.DataFrame, mode: str) -> pd.Series:
    """The monitors' week of each decision: simulated in replay, weeks since 1970-01-05 in live use."""
    if mode == "replay":
        return mlog.replay_weeks(d)["week"].astype("int64")
    t = pd.to_datetime(d["created_utc"], utc=True)
    monday = (t - pd.to_timedelta(t.dt.weekday, unit="D")).dt.normalize()
    return ((monday - mlog.LIVE_MONDAY0).dt.days // 7).astype("int64")


def windows(d: pd.DataFrame, mode: str) -> pd.Series:
    """The shortfall's window: the simulated week in replay, the UTC day (YYYY-MM-DD) in live use."""
    if mode == "replay":
        return weeks(d, mode)
    return pd.to_datetime(d["created_utc"], utc=True).dt.strftime("%Y-%m-%d")


# --------------------------------------------------------------------------------------------------- readings
def share_by_week(d: pd.DataFrame, mode: str) -> pd.DataFrame:
    w = weeks(d, mode)
    g = (d["bur_no_record"] == 1).groupby(w)
    return pd.DataFrame({"decisions": g.size(), "no_record": g.sum(), "share": g.mean()}).rename_axis("week")


def share_alerts(share: pd.DataFrame, limit: float) -> list[int]:
    return [int(w) for w in share.index[share["share"] > limit]]


def shortfall(d: pd.DataFrame, upstream: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Per window: upstream applications with bureau records, logged decisions with records, and the shortfall."""
    win = windows(d, mode)
    logged = (d["bur_no_record"] == 0).groupby(win).sum()
    up = upstream.set_index("window")["applications_with_bureau_records"]
    if mode == "replay":
        up.index = up.index.astype("int64")
    idx = sorted(set(up.index) | set(logged.index))
    out = pd.DataFrame({"upstream_with_records": up.reindex(idx).astype("float64"),
                        "logged_with_records": logged.reindex(idx).fillna(0).astype("int64")}).rename_axis("window")
    out["shortfall"] = out["upstream_with_records"] - out["logged_with_records"]
    out["confirmed_loss"] = out["shortfall"] > 0
    return out


# ---------------------------------------------------------------------------------------------------- config
def reference_share(log: Path = REFERENCE_LOG) -> tuple[int, int]:
    d = flags(log)
    return int(len(d)), int((d["bur_no_record"] == 1).sum())


def make_config(log: Path = REFERENCE_LOG) -> dict:
    n, k = reference_share(log)
    share = k / n
    return {"about": "Feed health F1 (ADR 0015, D283): alert when a week's share of decisions logged with "
                     "BUR_NO_RECORD = 1 exceeds half A's share plus 5 points. Written by "
                     "`python -m credit_risk.monitor.feedcheck config` from the half-A reference log.",
            "reference_log": str(log), "half_a_decisions": n, "half_a_no_record": k,
            "half_a_share": round(share, 6), "margin": MARGIN, "limit": round(share + MARGIN, 6)}


def load_config(path: Path = CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text())


# ---------------------------------------------------------------------------------------------- simulation
def full_record_status(features: Path = FEATURES) -> pd.Series:
    """True where the applicant has bureau records with full records (BUR_NO_RECORD = 0), by SK_ID_CURR."""
    f = pd.read_parquet(features, columns=["BUR_NO_RECORD"])
    return f["BUR_NO_RECORD"] == 0


def simulated_upstream(scenario_dir: Path, status: pd.Series | None = None) -> pd.DataFrame:
    """What the bureau feed sent per simulated week: the planned applications whose applicants have records."""
    plans = json.loads((Path(scenario_dir) / "plan.json").read_text())
    rows = [(int(w), int(i)) for w, reqs in plans.items() for r in reqs for i in r["ids"]]
    p = pd.DataFrame(rows, columns=["window", "applicant_id"])
    status = full_record_status() if status is None else status
    has = status.reindex(p["applicant_id"].to_numpy())
    if has.isna().any():
        raise SystemExit(f"{int(has.isna().sum())} planned applicant(s) are not in {FEATURES}")
    p["with_records"] = has.to_numpy(dtype=bool)
    out = p.groupby("window")["with_records"].sum().rename("applications_with_bureau_records").reset_index()
    return out[UPSTREAM_COLUMNS]


def read_upstream(path: Path) -> pd.DataFrame:
    p = Path(path)
    u = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p, dtype={"window": str})
    missing = [c for c in UPSTREAM_COLUMNS if c not in u]
    if missing:
        raise SystemExit(f"{p}: missing column(s) {missing}; an upstream count has {UPSTREAM_COLUMNS}")
    return u[UPSTREAM_COLUMNS]


# -------------------------------------------------------------------------------------------------- commands
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("config")
    u = sub.add_parser("upstream")
    u.add_argument("--scenario-dir", required=True, type=Path)
    u.add_argument("--out", required=True, type=Path)
    c = sub.add_parser("check")
    c.add_argument("--log", required=True, type=Path)
    c.add_argument("--upstream", type=Path)
    c.add_argument("--mode", choices=["replay", "live"], default="replay")
    c.add_argument("--live-log", action="store_true", help="the log is open (a running service): read it without "
                   "immutable=1")
    c.add_argument("--out", type=Path)
    r = sub.add_parser("report")
    r.add_argument("--reports", type=Path, default=Path("reports"))
    a = ap.parse_args(argv)
    if a.cmd == "config":
        CONFIG.write_text(yaml.safe_dump(make_config(), sort_keys=False, width=120))
        print(f"{CONFIG}: {load_config()}", file=sys.stderr)
    elif a.cmd == "upstream":
        a.out.parent.mkdir(parents=True, exist_ok=True)
        up = simulated_upstream(a.scenario_dir)
        (up.to_parquet(a.out, index=False) if a.out.suffix == ".parquet" else up.to_csv(a.out, index=False))
        print(f"{a.out}: {len(up)} windows", file=sys.stderr)
    elif a.cmd == "check":
        cfg = load_config()
        d = flags(a.log, immutable=not a.live_log)
        sh = share_by_week(d, a.mode)
        alerts = share_alerts(sh, cfg["limit"])
        print(f"F1 BUR_NO_RECORD share, limit {cfg['limit']:.4f}: alert in week(s) {alerts or 'none'}", file=sys.stderr)
        sf = shortfall(d, read_upstream(a.upstream), a.mode) if a.upstream else None
        if sf is not None:
            lost = sf[sf.confirmed_loss]
            print(f"F2 shortfall: {int(lost.shortfall.sum())} application(s) sent with bureau records are logged "
                  f"without them, in {len(lost)} window(s): {lost.index.tolist()[:10]}", file=sys.stderr)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            sh.assign(alert=sh.index.isin(alerts)).reset_index().to_parquet(a.out / "feed_share.parquet", index=False)
            if sf is not None:
                sf.reset_index().to_parquet(a.out / "feed_shortfall.parquet", index=False)
        with pd.option_context("display.width", 160, "display.max_rows", 60):
            print((sf if sf is not None else sh).to_string(), file=sys.stderr)
    else:
        from credit_risk.monitor import feedloss_report
        feedloss_report.write(a.reports)


if __name__ == "__main__":
    main()

