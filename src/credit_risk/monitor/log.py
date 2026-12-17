"""One reader for the decision log of record, in either of its two forms (ADR 0014, D179; ADR 0013, D138, D147, D165).

    SQLite      the service's working copy (`credit_risk.serve.decision_log.DecisionLog`): tables decisions, reviews
    JSON lines  what the service writes to standard output with CREDIT_RISK_JSON_LOG=1 (CloudWatch on AWS): one
                {"type": "decision"} or {"type": "review"} object per line; other lines are ignored

Both give the same `Log`, and the monitors must give identical results on either (a test checks it). The two forms
store the same values in different text, so the reader brings them to one form:

    features         numeric -> float32 (the training type; the JSON lines carry the shortest float32 text, SQLite the
                     float64 of the same float32), categorical -> str, missing -> NaN / None
    contributions    rounded to 6 decimals (the JSON lines' precision)
    reason_groups    tuple

The reader refuses a log that holds more than one model version (D179). It changes nothing in the service; a field the
monitors need and the log lacks is a finding for the manager, not a change to the scorer (C5). Known gaps: rejected
requests never reach the log, and `server_ms` is per request (D179).

Windows: in replay the simulated week travels in the request id, `p9/<scenario>/<week>/<seq>` (D177); in live use the
week is the ISO week of `created_utc`.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

FEATURE_MANIFEST = Path("configs/feature_manifest.json")
BUNDLE_FEATURES = Path("data/models/phase8/bundle/features.json")
DECISION_FIELDS = ["decision_id", "request_id", "created_utc", "model_version", "applicant_id", "request_sha256", "pd",
                   "decision", "route", "reason_groups", "amount", "gender", "age_band", "out_of_contract",
                   "no_shown_reason", "server_ms"]
REVIEW_FIELDS = ["decision_id", "outcome", "reviewer", "created_utc"]
CONTRIB_DECIMALS = 6
REPLAY_ID = re.compile(r"^p9/(?P<scenario>[^/]+)/(?P<week>\d+)/")


@dataclass
class Log:
    decisions: pd.DataFrame        # index decision_id; DECISION_FIELDS
    features: pd.DataFrame         # index decision_id; the 158 model inputs in the bundle's order
    contributions: pd.DataFrame    # index decision_id; reason-group contributions (log-odds)
    reviews: pd.DataFrame          # index decision_id; outcome, reviewer, created_utc
    model_version: str | None


def feature_spec(manifest: Path = FEATURE_MANIFEST, features_json: Path = BUNDLE_FEATURES) -> tuple[list[str], list[str]]:
    """The logged inputs and the categorical ones. The service logs every stage C feature it builds, in the feature
    manifest's order (`records.build_features`; the JSON lines list them in that order, D165); the bundle's model reads
    the same 158 (checked when the bundle is built). Categorical: the bundle's list, plus any column that holds text."""
    m = json.loads(Path(manifest).read_text())
    names = [f for b in m["stages"]["C"]["blocks"] for f in m["blocks"][b]["features"]]
    return names, list(json.loads(Path(features_json).read_text())["categorical"])


LIVE_MONDAY0 = pd.Timestamp("1970-01-05", tz="UTC")     # as `monitors.MONDAY0` (monitors imports this module)


def rejected_live_weeks(path: Path, statuses=(400, 413, 422)) -> pd.Series | None:
    """Refused /score requests per live week (weeks since 1970-01-05, as `monitors.week_index`) from the log's
    `rejected` table (ADR 0015, D283), for M1 in live use; None for a log written before the table existed. By default
    only the client errors D179 meant (400, 413, 422): a 503 is a pause or a missing bureau report, which the feed
    check reports (D283), not a malformed request."""
    p = Path(path)
    if p.suffix == ".jsonl":
        rows = [json.loads(ln) for ln in p.read_text().splitlines() if ln.startswith('{"type":"rejected"')]
    else:
        c = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)
        try:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rejected'").fetchone():
                return None
            rows = [{"created_utc": t, "status": st} for t, st in c.execute("SELECT created_utc, status FROM rejected")]
        finally:
            c.close()
    rows = [r for r in rows if int(r["status"]) in statuses]
    if not rows:
        return pd.Series(dtype="float64")
    t = pd.to_datetime(pd.Series([r["created_utc"] for r in rows]), utc=True)
    monday = (t - pd.to_timedelta(t.dt.weekday, unit="D")).dt.normalize()
    return ((monday - LIVE_MONDAY0).dt.days // 7).value_counts().sort_index().astype("float64")


def _read_sqlite(path: Path, immutable: bool = False) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    if not Path(path).exists():
        raise FileNotFoundError(path)
    if immutable:
        # A closed log (D257, item 50): SQLite opens it without locks or the -shm file and writes nothing. It also
        # ignores the WAL, so a log whose WAL still holds rows is refused rather than read without them.
        wal = Path(f"{path}-wal")
        if wal.exists() and wal.stat().st_size > 0:
            raise ValueError(f"{path} has rows in its WAL ({wal.stat().st_size:,} bytes): not a closed log; read it "
                             "without immutable, or after the service has stopped and checkpointed it")
        c = sqlite3.connect(f"{Path(path).resolve().as_uri()}?immutable=1", uri=True)
    else:
        c = sqlite3.connect(path, timeout=30)        # a live log: read only by use; WAL readers need the -shm file
    try:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute("SELECT * FROM decisions ORDER BY rowid")]
        revs = [{k: r[k] for k in REVIEW_FIELDS} for r in c.execute("SELECT * FROM reviews ORDER BY rowid")]
    finally:
        c.close()
    feats = [json.loads(r.pop("features")) for r in rows]
    contrib = [json.loads(r.pop("group_contributions")) for r in rows]
    for r in rows:
        r["reason_groups"] = json.loads(r["reason_groups"])
    return rows, feats, contrib, revs


def _read_jsonl(path: Path, names: list[str]) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    rows, feats, contrib, revs = [], [], [], []
    with open(path) as fh:
        for line in fh:
            if not line.startswith("{"):
                continue
            obj = json.loads(line)
            kind = obj.pop("type", None)
            if kind == "decision":
                values = obj.pop("features")
                if len(values) != len(names):
                    raise ValueError(f"{path}: a decision line has {len(values)} features, the bundle {len(names)}")
                feats.append(dict(zip(names, values, strict=True)))
                contrib.append(obj.pop("group_contributions"))
                rows.append(obj)
            elif kind == "review":
                revs.append({k: obj[k] for k in REVIEW_FIELDS})
    return rows, feats, contrib, revs


def read(path: Path, spec: tuple[list[str], list[str]] | None = None, expect_version: str | None = None,
         immutable: bool = False) -> Log:
    """The decision log at `path` (*.sqlite / *.db, or JSON lines) as a `Log`; `spec` = (names, categorical), by
    default `feature_spec()`. `immutable=True` for a closed log that is only read (the stored runs): SQLite then
    writes nothing, not even the -shm file, and a log with rows still in its WAL is refused (item 50)."""
    path = Path(path)
    names, cats = spec or feature_spec()
    if path.suffix in (".sqlite", ".db"):
        rows, feats, contrib, revs = _read_sqlite(path, immutable)
    else:
        rows, feats, contrib, revs = _read_jsonl(path, names)
    dec = pd.DataFrame(rows, columns=DECISION_FIELDS)
    dec["reason_groups"] = [tuple(g) for g in dec["reason_groups"]]
    for col, typ in (("applicant_id", "int64"), ("out_of_contract", "int64"), ("no_shown_reason", "int64"),
                     ("pd", "float64"), ("amount", "float64"), ("server_ms", "float64")):
        dec[col] = dec[col].astype(typ)
    dec = dec.set_index("decision_id")
    versions = sorted(set(dec["model_version"]))
    if len(versions) > 1:
        raise ValueError(f"{path} mixes model versions {versions}: one log, one served system (D179)")
    version = versions[0] if versions else None
    if expect_version is not None and version not in (None, expect_version):
        raise ValueError(f"{path} was written by {version}, not {expect_version}")
    F = pd.DataFrame(feats, columns=names, index=dec.index)
    for c in names:
        if c in cats or any(isinstance(v, str) for v in F[c].dropna().head(1000)):
            F[c] = F[c].astype(object).where(F[c].notna(), None).map(lambda v: v if v is None else str(v))
        else:
            F[c] = pd.to_numeric(F[c], errors="raise").astype("float32")
    G = pd.DataFrame(contrib, index=dec.index).astype("float64").round(CONTRIB_DECIMALS)
    G = G[sorted(G.columns)]
    rv = pd.DataFrame(revs, columns=REVIEW_FIELDS).set_index("decision_id")
    unknown = sorted(set(rv.index) - set(dec.index))
    if unknown:
        raise ValueError(f"{path}: {len(unknown)} review(s) of decisions not in the log, e.g. {unknown[:3]}")
    return Log(dec, F, G, rv, version)


def replay_weeks(decisions: pd.DataFrame) -> pd.DataFrame:
    """Scenario and simulated week of every decision, from its request id `p9/<scenario>/<week>/<seq>` (D177)."""
    m = decisions["request_id"].astype(str).str.extract(REPLAY_ID)
    if m["week"].isna().any():
        bad = decisions.index[m["week"].isna()][:3].tolist()
        raise ValueError(f"decisions without a replay request id (p9/<scenario>/<week>/<seq>), e.g. {bad}")
    return pd.DataFrame({"scenario": m["scenario"].to_numpy(), "week": m["week"].astype(int).to_numpy()},
                        index=decisions.index)


def live_weeks(decisions: pd.DataFrame) -> pd.Series:
    """The Monday (UTC) of the ISO week of each decision's `created_utc`, as YYYY-MM-DD."""
    t = pd.to_datetime(decisions["created_utc"], utc=True)
    monday = (t - pd.to_timedelta(t.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")
    return pd.Series(monday.to_numpy(), index=decisions.index, name="week")


def weeks(decisions: pd.DataFrame, mode: str) -> pd.Series:
    """The window key of each decision: the simulated week in replay, the ISO week in live use (D177)."""
    if mode == "replay":
        return replay_weeks(decisions)["week"].rename("week")
    if mode == "live":
        return live_weeks(decisions)
    raise ValueError(f"mode must be 'replay' or 'live', not {mode!r}")


def same(a: Log, b: Log) -> list[str]:
    """Differences between two readings of one log (empty when identical): the D179 both-forms check."""
    out = []
    if a.model_version != b.model_version:
        out.append(f"model version {a.model_version} vs {b.model_version}")
    for name in ("decisions", "features", "contributions", "reviews"):
        x, y = getattr(a, name), getattr(b, name)
        if not x.index.equals(y.index):
            x, y = x.sort_index(), y.sort_index()
        if list(x.columns) != list(y.columns) or not x.index.equals(y.index):
            out.append(f"{name}: different rows or columns")
            continue
        for c in x.columns:
            u, v = x[c], y[c]
            if pd.api.types.is_float_dtype(u) and pd.api.types.is_float_dtype(v):
                eq = (u.to_numpy() == v.to_numpy()) | (np.isnan(u.to_numpy()) & np.isnan(v.to_numpy()))
            else:
                eq = np.array([p == q or (p is None and q is None) or (p != p and q != q)
                               for p, q in zip(u.tolist(), v.tolist(), strict=True)])
            if not eq.all():
                out.append(f"{name}.{c}: {int((~eq).sum())} value(s) differ")
    return out
