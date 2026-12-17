"""The decision log and the reviewers' outcomes (ADR 0013, D138, amended by D147 and D151). SQLite.

    decisions  one row per scored applicant: decision id, request id, time (UTC), model version, applicant id, the
               SHA-256 of the applicant's request object (never the request itself), PD, decision, route, the reason
               groups (shown groups only), loan amount, the audit block (gender, age band; D137), the out-of-contract
               count, the 158 model inputs and the reason-group contributions (D147), the server time, and whether a
               decline or review had no shown reason (D159), and the caller's `bureau_status` when it sent one
               (ADR 0015, D283; NULL otherwise); indexed by applicant and time for Phase 9
    reviews    at most one outcome per reviewed decision: approve or decline, a pseudonymous reviewer id, time
    rejected   one row per refused /score request (400, 413, 422, 503; ADR 0015 D283, closing D179's gap 1): time,
               HTTP status, a short reason, the request id and applicant count when the body could be read, the
               SHA-256 of the bytes received (never the body), the server time. Nothing about an applicant's inputs

Joined later with repayment outcomes, the reviews give the reviewer catch rate and false-decline rate that the review
band's value rests on (D08, D09, D113). A connection per operation, write-ahead logging and a busy timeout let several
worker processes write to one file (D149).
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY, request_id TEXT, created_utc TEXT NOT NULL, model_version TEXT NOT NULL,
    applicant_id INTEGER NOT NULL, request_sha256 TEXT NOT NULL, pd REAL NOT NULL, decision TEXT NOT NULL,
    route TEXT NOT NULL, reason_groups TEXT NOT NULL, amount REAL NOT NULL, gender TEXT, age_band TEXT,
    out_of_contract INTEGER NOT NULL, features TEXT NOT NULL, group_contributions TEXT NOT NULL, server_ms REAL,
    no_shown_reason INTEGER NOT NULL DEFAULT 0, bureau_status TEXT);
CREATE INDEX IF NOT EXISTS ix_decisions_applicant ON decisions(applicant_id);
CREATE INDEX IF NOT EXISTS ix_decisions_created ON decisions(created_utc);
CREATE TABLE IF NOT EXISTS reviews (
    decision_id TEXT PRIMARY KEY REFERENCES decisions(decision_id), outcome TEXT NOT NULL
    CHECK (outcome IN ('approve', 'decline')), reviewer TEXT NOT NULL, created_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rejected (
    rejection_id TEXT PRIMARY KEY, created_utc TEXT NOT NULL, status INTEGER NOT NULL, reason TEXT NOT NULL,
    request_id TEXT, applicants INTEGER, body_sha256 TEXT NOT NULL, body_bytes INTEGER NOT NULL, server_ms REAL);
CREATE INDEX IF NOT EXISTS ix_rejected_created ON rejected(created_utc);
"""
COLUMNS = ["decision_id", "request_id", "created_utc", "model_version", "applicant_id", "request_sha256", "pd",
           "decision", "route", "reason_groups", "amount", "gender", "age_band", "out_of_contract", "features",
           "group_contributions", "server_ms", "no_shown_reason", "bureau_status"]
REJECTED_COLUMNS = ["rejection_id", "created_utc", "status", "reason", "request_id", "applicants", "body_sha256",
                    "body_bytes", "server_ms"]
JSON_COLUMNS = ("reason_groups", "features", "group_contributions")


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class ReviewError(Exception):
    """A review that cannot be recorded: `status` 404 (unknown decision) or 409 (not a review, or already reviewed)."""

    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


class DecisionLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            have = {r[1] for r in c.execute("PRAGMA table_info(decisions)")}
            if have and "no_shown_reason" not in have:           # a log written before D159
                c.execute("ALTER TABLE decisions ADD COLUMN no_shown_reason INTEGER NOT NULL DEFAULT 0")
            if have and "bureau_status" not in have:             # a log written before D283
                c.execute("ALTER TABLE decisions ADD COLUMN bureau_status TEXT")
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        try:
            c.execute("PRAGMA foreign_keys=ON")
            yield c
            c.commit()
        finally:
            c.close()

    def record(self, rows: list[dict]) -> None:
        vals = [[json.dumps(r[k]) if k in JSON_COLUMNS else r.get(k) for k in COLUMNS] for r in rows]
        with self._conn() as c:
            c.executemany(f"INSERT INTO decisions ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                          vals)

    def get(self, decision_id: str) -> dict | None:
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            r = c.execute("SELECT * FROM decisions WHERE decision_id = ?", (decision_id,)).fetchone()
            rev = c.execute("SELECT outcome, reviewer, created_utc FROM reviews WHERE decision_id = ?",
                            (decision_id,)).fetchone()
        if r is None:
            return None
        out = {k: (json.loads(r[k]) if k in JSON_COLUMNS else r[k]) for k in r.keys()}
        out["review"] = dict(rev) if rev is not None else None
        return out

    def review(self, decision_id: str, outcome: str, reviewer: str) -> dict:
        """Record a reviewer's outcome for a decision that went to review (D138). Returns the logged decision."""
        with self._conn() as c:
            row = c.execute("SELECT decision FROM decisions WHERE decision_id = ?", (decision_id,)).fetchone()
            if row is None:
                raise ReviewError(404, "unknown decision id")
            if row[0] != "review":
                raise ReviewError(409, f"this decision was '{row[0]}', not 'review'")
            try:
                c.execute("INSERT INTO reviews VALUES (?, ?, ?, ?)", (decision_id, outcome, reviewer, now_utc()))
            except sqlite3.IntegrityError as err:
                raise ReviewError(409, "this decision already has a review outcome") from err
        return self.get(decision_id)

    def record_rejected(self, row: dict) -> None:
        """One refused request (D283). `row` has the keys of REJECTED_COLUMNS; missing ones are NULL."""
        with self._conn() as c:
            c.execute(f"INSERT INTO rejected ({', '.join(REJECTED_COLUMNS)}) VALUES "
                      f"({', '.join('?' * len(REJECTED_COLUMNS))})", [row.get(k) for k in REJECTED_COLUMNS])

    def rejected(self) -> list[dict]:
        with self._conn() as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute("SELECT * FROM rejected ORDER BY rowid")]

    def count(self) -> dict:
        with self._conn() as c:
            return {"decisions": c.execute("SELECT COUNT(*) FROM decisions").fetchone()[0],
                    "reviews": c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0],
                    "rejected": c.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]}


# ------------------------------------------------------------------------------------------------ JSON lines (D165)
PIPE_ATOMIC = 4096        # a write to a pipe up to this size is never interleaved with another worker's


def _short(v):
    """A float32 feature value in its shortest exact text (0.1, not 0.10000000149011612); other values as they are."""
    if isinstance(v, float):
        import numpy as np
        return float(str(np.float32(v)))
    return v


def json_line(kind: str, row: dict, features: list[str] | None = None) -> str:
    """One decision or review as one JSON line, for standard output and so CloudWatch Logs on AWS (D165).

    Same contents as the SQLite row (D147: model inputs, not raw records), made compact so a line stays under the
    4,096 bytes a pipe writes atomically when several workers share it: feature values as a list in the order of the
    158 stage C features (configs/feature_manifest.json; `records.build_features`), in their shortest exact float32
    text; group contributions rounded to 6 decimals."""
    if kind in ("review", "rejected"):
        out = {"type": kind, **row}
    else:
        out = {"type": "decision", **{k: v for k, v in row.items() if k not in ("features", "group_contributions")}}
        names = features or list(row["features"])
        out["features"] = [_short(row["features"].get(f)) for f in names]
        out["group_contributions"] = {g: round(v, 6) for g, v in row["group_contributions"].items()}
    return json.dumps(out, separators=(",", ":"))


def emit(lines: list[str]) -> None:
    """Write each line with one system call (whole lines, never split between workers)."""
    import os
    for line in lines:
        os.write(1, (line + "\n").encode())
