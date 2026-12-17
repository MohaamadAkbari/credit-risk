"""The outcome feed (ADR 0015, D282): repayment outcomes keyed by the decision id of the log, so M7-M9 can run live.

The contract, one row per event:

    decision_id   the decision of the log the loan came from (the log's primary key)
    event         "default" (payment difficulties seen) or "repaid_12m" (repayment confirmed at 12 months)
    event_week    replay mode: the simulated week the event became known (D177), a float
    event_utc     live mode: when the event became known, ISO 8601 (converted to weeks as the log's live weeks are)
    source        who sent it (free text, kept)

`ingest` checks every row against the log and refuses, with a reason, and counts:

    unknown_event            `event` is not one of the two
    missing_time             no event_week (replay) or no parseable event_utc (live)
    unknown_decision         the decision id is not in the log
    not_granted              the file was declined, or went to review and was not approved: it has no loan (D183)
    before_decision          the event is earlier than the decision's own week
    repaid_before_horizon    a confirmed repayment earlier than 12 months after the decision (D178)
    second_event             a decision already has an earlier event
    default_after_repayment  a default after the decision's confirmed repayment

Accepted events become the same outcome table `outcomes.simulate` gives (cohort, granted, default, arrival_week,
confirmed_week), so the monitors cannot tell the two apart: in simulation the two paths must give identical M7-M9
numbers (R2.1). A granted file with no event has an unknown outcome (default NaN); the monitors leave it out of the
matured readings and count it (D299).

    python -m credit_risk.monitor.feed simulate --log L --out DIR [--schedule central]   events a scenario implies
    python -m credit_risk.monitor.feed ingest --log L --events FILE --out DIR [--mode replay|live]
    python -m credit_risk.monitor.feed report [--reports DIR]                            R2.1 -> outcome_feed.md/.json

`ingest` writes DIR/outcomes.parquet (accepted events), DIR/refused.parquet (with the reason) and DIR/feed.json (the
log it was checked against, counts). `make monitor ARGS="... --outcomes feed --feed DIR"` reads them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import outcomes as oc
from credit_risk.monitor import schedule as sch

EVENTS = ("default", "repaid_12m")
REASONS = ("unknown_event", "missing_time", "unknown_decision", "not_granted", "before_decision",
           "repaid_before_horizon", "second_event", "default_after_repayment")
OUTCOME_COLUMNS = ["cohort", "granted", "default", "arrival_week", "confirmed_week"]
FEED_DIR = Path("data/models/phase10/feed")
MONDAY0 = pd.Timestamp("1970-01-05", tz="UTC")      # live weeks count from here (`monitors.week_index`)


def log_fingerprint(decisions: pd.DataFrame) -> str:
    """SHA-256 of the sorted decision ids: which log a feed was checked against."""
    return hashlib.sha256("\n".join(sorted(map(str, decisions.index))).encode()).hexdigest()


def read_events(path: Path) -> pd.DataFrame:
    """A feed file: Parquet, CSV or JSON lines, by suffix."""
    p = Path(path)
    if p.suffix == ".parquet":
        return pd.read_parquet(p)
    if p.suffix == ".csv":
        return pd.read_csv(p, dtype={"decision_id": str})
    if p.suffix in (".jsonl", ".json"):
        return pd.read_json(p, lines=True, dtype={"decision_id": str})
    raise SystemExit(f"{p}: a feed is .parquet, .csv or .jsonl")


def event_weeks(events: pd.DataFrame, mode: str) -> pd.Series:
    """The week each event became known, on the log's own week scale; NaN when missing."""
    if mode == "replay":
        w = events["event_week"] if "event_week" in events else pd.Series(np.nan, index=events.index)
        return pd.to_numeric(w, errors="coerce").astype("float64")
    t = events["event_utc"] if "event_utc" in events else pd.Series(None, index=events.index, dtype=object)
    t = pd.to_datetime(t, utc=True, errors="coerce")
    return ((t - MONDAY0).dt.total_seconds() / (7 * 86400)).astype("float64")


def validate(events: pd.DataFrame, decisions: pd.DataFrame, reviews: pd.DataFrame, week: pd.Series,
             mode: str = "replay") -> tuple[pd.DataFrame, pd.DataFrame]:
    """(accepted, refused). Accepted: decision_id, event, event_week, source, one row per decision at most. Refused:
    the same plus `reason`. Row checks first, then, per decision, the earliest valid event wins (file order breaks a
    tie) and every later one is refused."""
    ev = pd.DataFrame({
        "decision_id": events["decision_id"].astype(str).to_numpy() if len(events) else np.array([], dtype=object),
        "event": events["event"].astype(str).to_numpy() if len(events) else np.array([], dtype=object),
        "event_week": event_weeks(events, mode).to_numpy() if len(events) else np.array([], dtype="float64"),
        "source": (events["source"].astype(str).to_numpy() if "source" in events else "")})
    ev["_order"] = np.arange(len(ev))
    ev["reason"] = None
    g = oc.granted(decisions, reviews)
    known = ev["decision_id"].isin(decisions.index)
    cohort = week.reindex(ev["decision_id"]).to_numpy(dtype="float64")
    is_granted = g.reindex(ev["decision_id"]).eq(True).to_numpy()
    checks = [
        ("unknown_event", ~ev["event"].isin(EVENTS)),
        ("missing_time", ev["event_week"].isna()),
        ("unknown_decision", ~known),
        ("not_granted", ~is_granted),
        ("before_decision", ev["event_week"].to_numpy() < cohort),
        ("repaid_before_horizon", (ev["event"] == "repaid_12m").to_numpy()
         & (ev["event_week"].to_numpy() < cohort + sch.HORIZON_WEEKS)),
    ]
    for reason, bad in checks:
        ev.loc[ev["reason"].isna() & np.asarray(bad, dtype=bool), "reason"] = reason
    ok = ev[ev["reason"].isna()].sort_values(["decision_id", "event_week", "_order"])
    first = ~ok["decision_id"].duplicated()
    head = ok[first].set_index("decision_id")["event"]
    later = ok[~first]
    after_repaid = (head.reindex(later["decision_id"]).to_numpy() == "repaid_12m") & (later["event"] == "default").to_numpy()
    ev.loc[later.index, "reason"] = np.where(after_repaid, "default_after_repayment", "second_event")
    cols = ["decision_id", "event", "event_week", "source"]
    accepted = ev.loc[ok[first].index].sort_values("_order")[cols].reset_index(drop=True)
    refused = ev[ev["reason"].notna()].sort_values("_order")[[*cols, "reason"]].reset_index(drop=True)
    return accepted, refused


def to_outcomes(accepted: pd.DataFrame, decisions: pd.DataFrame, reviews: pd.DataFrame,
                week: pd.Series) -> pd.DataFrame:
    """The outcome table the monitors read (`outcomes.simulate`'s columns) from accepted events: a default event
    gives default 1 at its week, a confirmed repayment default 0; a granted file without an event, default NaN."""
    g = oc.granted(decisions, reviews)
    a = accepted.set_index("decision_id").reindex(decisions.index)
    ok = g & a["event"].notna()                       # events of files no longer granted are not read
    is_def = ok & (a["event"] == "default")
    is_rep = ok & (a["event"] == "repaid_12m")
    default = pd.Series(np.nan, index=decisions.index)
    default[is_def] = 1.0
    default[is_rep] = 0.0
    return pd.DataFrame({
        "cohort": week.reindex(decisions.index).astype("float64"),
        "granted": g,
        "default": default.astype("float64"),
        "arrival_week": a["event_week"].where(is_def).astype("float64"),
        "confirmed_week": a["event_week"].where(is_rep).astype("float64"),
    }, index=decisions.index)[OUTCOME_COLUMNS]


def events_from_outcomes(o: pd.DataFrame, source: str) -> pd.DataFrame:
    """The feed a simulated outcome table implies: one event per granted file, at the week it becomes known."""
    d = o[o["granted"] & (o["default"] == 1)]
    r = o[o["granted"] & (o["default"] == 0)]
    ev = pd.concat([pd.DataFrame({"decision_id": d.index.astype(str), "event": "default",
                                  "event_week": d["arrival_week"].to_numpy()}),
                    pd.DataFrame({"decision_id": r.index.astype(str), "event": "repaid_12m",
                                  "event_week": r["confirmed_week"].to_numpy()})], ignore_index=True)
    ev["source"] = source
    return ev.sort_values(["event_week", "decision_id"], kind="mergesort").reset_index(drop=True)


def load(feed_dir: Path, decisions: pd.DataFrame) -> pd.DataFrame:
    """The accepted events of an ingested feed, refused if it was checked against another log."""
    meta = json.loads((Path(feed_dir) / "feed.json").read_text())
    if meta["log_sha256"] != log_fingerprint(decisions):
        raise SystemExit(f"{feed_dir} was ingested against another log ({meta['log']}): ingest it against this one")
    return pd.read_parquet(Path(feed_dir) / "outcomes.parquet")


# ------------------------------------------------------------------------------------------------------- commands
def _read_log(log: Path):
    from credit_risk.monitor import log as mlog
    from credit_risk.monitor.run import PROFILE
    profile = json.loads(PROFILE.read_text())
    return mlog.read(log, mlog.feature_spec(), expect_version=profile["model_version"], immutable=True), profile


def _scenario_name(decisions: pd.DataFrame) -> str:
    from credit_risk.monitor import log as mlog
    names = sorted(set(mlog.replay_weeks(decisions)["scenario"]))
    if len(names) != 1:
        raise SystemExit(f"a replay log of one scenario was expected, found {names}")
    return names[0]


def simulated_events(L, week: pd.Series, log: Path, schedule: str, seed: int = 42) -> pd.DataFrame:
    """The events `outcomes.simulate` implies for a stored scenario log, seeded as `make monitor` seeds it (D216)."""
    from credit_risk.monitor.run import scenario_targets
    name = _scenario_name(L.decisions)
    o = oc.simulate(L.decisions, week, scenario_targets(log, L.decisions), L.reviews, schedule, seed, name)
    return events_from_outcomes(o, f"simulation:{name}:{schedule}:seed{seed}")


def ingest(log: Path, events: pd.DataFrame, out: Path, mode: str = "replay", L=None) -> dict:
    from credit_risk.monitor import monitors as mon
    if L is None:
        L, _ = _read_log(log)
    week = mon.week_index(L.decisions, mode)
    accepted, refused = validate(events, L.decisions, L.reviews, week, mode)
    out.mkdir(parents=True, exist_ok=True)
    accepted.to_parquet(out / "outcomes.parquet", index=False)
    refused.to_parquet(out / "refused.parquet", index=False)
    meta = {"log": str(log), "log_sha256": log_fingerprint(L.decisions), "mode": mode, "rows": int(len(events)),
            "accepted": int(len(accepted)), "accepted_by_event": accepted["event"].value_counts().to_dict(),
            "refused": {r: int((refused["reason"] == r).sum()) for r in REASONS}}
    (out / "feed.json").write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
    return meta


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("simulate")
    s.add_argument("--log", required=True, type=Path)
    s.add_argument("--out", required=True, type=Path)
    s.add_argument("--schedule", default="central", choices=sorted(sch.SCHEDULES))
    s.add_argument("--seed", type=int, default=42)
    i = sub.add_parser("ingest")
    i.add_argument("--log", required=True, type=Path)
    i.add_argument("--events", required=True, type=Path)
    i.add_argument("--out", required=True, type=Path)
    i.add_argument("--mode", choices=["replay", "live"], default="replay")
    r = sub.add_parser("report")
    r.add_argument("--reports", type=Path, default=Path("reports"))
    a = ap.parse_args(argv)
    if a.cmd == "simulate":
        from credit_risk.monitor import monitors as mon
        L, _ = _read_log(a.log)
        ev = simulated_events(L, mon.week_index(L.decisions, "replay"), a.log, a.schedule, a.seed)
        a.out.mkdir(parents=True, exist_ok=True)
        ev.to_parquet(a.out / "events.parquet", index=False)
        print(f"{a.out / 'events.parquet'}: {len(ev):,} events {ev['event'].value_counts().to_dict()}", file=sys.stderr)
    elif a.cmd == "ingest":
        meta = ingest(a.log, read_events(a.events), a.out, a.mode)
        print(json.dumps({k: meta[k] for k in ("rows", "accepted", "accepted_by_event", "refused")}), file=sys.stderr)
    else:
        from credit_risk.monitor import feed_report
        feed_report.write(a.reports)


if __name__ == "__main__":
    main()
