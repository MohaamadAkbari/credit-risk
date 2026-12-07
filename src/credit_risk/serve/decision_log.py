"""The decision log and the reviewers' outcomes (ADR 0013, D138, amended by D147 and D151). SQLite.

    decisions  one row per scored applicant: decision id, request id, time (UTC), model version, applicant id, the
               SHA-256 of the applicant's request object (never the request itself), PD, decision, route, the reason
               groups (shown groups only), loan amount, the audit block (gender, age band; D137), the out-of-contract
               count, the 158 model inputs and the reason-group contributions (D147), the server time, and whether a
               decline or review had no shown reason (D159); indexed by applicant and time for Phase 9
    reviews    at most one outcome per reviewed decision: approve or decline, a pseudonymous reviewer id, time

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
    no_shown_reason INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_decisions_applicant ON decisions(applicant_id);
CREATE INDEX IF NOT EXISTS ix_decisions_created ON decisions(created_utc);
CREATE TABLE IF NOT EXISTS reviews (
    decision_id TEXT PRIMARY KEY REFERENCES decisions(decision_id), outcome TEXT NOT NULL
    CHECK (outcome IN ('approve', 'decline')), reviewer TEXT NOT NULL, created_utc TEXT NOT NULL);
"""
COLUMNS = ["decision_id", "request_id", "created_utc", "model_version", "applicant_id", "request_sha256", "pd",
           "decision", "route", "reason_groups", "amount", "gender", "age_band", "out_of_contract", "features",
           "group_contributions", "server_ms", "no_shown_reason"]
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
        vals = [[json.dumps(r[k]) if k in JSON_COLUMNS else r[k] for k in COLUMNS] for r in rows]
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

    def count(self) -> dict:
        with self._conn() as c:
            return {"decisions": c.execute("SELECT COUNT(*) FROM decisions").fetchone()[0],
                    "reviews": c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]}
