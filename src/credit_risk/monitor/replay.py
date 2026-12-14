"""`make monitor-replay SCENARIO=<name>`: a scenario through the scoring service, then simulated reviewers
(ADR 0014, D177, D185, D194; step 5).

    score    For each simulated week, the scenario's applicants (drawn with replacement from its source) as raw
             records (data/interim through `serve.schema.from_tables`, as `make serve-check` builds them) with their
             audit block, sent to the service: `per_week - singles` applicants in requests of up to 100 (never one
             applicant twice in a request: the service refuses it) and a latency slice of `singles` applicants sent one
             per request, at seeded positions (D185). Request ids `p9/<scenario>/<week>/<seq>` (D177). The service
             writes the log of record in both forms (SQLite and JSON lines, D165, D179). A rejected request (413/422)
             is not logged by the service (D179 gap 1); the harness counts it in `rejected.jsonl` for M1. Then each
             logged decision's eventual outcome is fixed: the source's TARGET through the scenario's
             `transform_outcomes`, saved as `targets.parquet` (never sent to the service).
    review   For every decision routed to review, a simulated reviewer of variant `e<e>-f<f>`: a defaulter is caught
             (declined) with probability e x s_i, where s_i is the frozen policy's own risk scaling (D123, D193), and a
             repayer is declined with probability f; draws seeded by (seed, scenario, variant) in the fixed decision
             order of `outcomes.simulate` (D206); posted to POST /review/{decision_id}. The planning variant e0.3-f0
             writes into the scored log; every other variant first copies the scored log without its reviews to
             <out>/<variant>/ and posts to a service on the copy (D194), leaving the original byte-identical.

Simulated outcomes themselves are made by the monitor (`monitor.outcomes.simulate`, one implementation), from the
log, its reviews and `targets.parquet`.

Resumable by request: a request already in the log (or in `rejected.jsonl`) is not sent again. The service writes a
request's SQLite rows in one transaction and then its JSON lines; a run stopped between the two leaves the forms
different, which is detected at the next start and refused (delete the scenario folder and run again); the same
holds for reviews, compared line by line before and after the review phase (D229). Use
`--time-budget` (seconds) to stop cleanly between requests.

Sources: half B only so far (`application_test` is step 6). Any applicant outside the source is refused: half A, the
training fold and the test fold never reach a scenario (D176).

Usage:
    python -m credit_risk.monitor.replay smoke [--phase score|review|all] [--variant e0-f0 ...] [--time-budget 150]
    python -m credit_risk.monitor.replay smoke-http --url http://127.0.0.1:8765 --out <dir>   (a running service)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
import zlib
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import client as mclient
from credit_risk.monitor import log as mlog
from credit_risk.monitor import performance as perf
from credit_risk.monitor import scenarios as scn

ROOT = Path("data/models/phase9")
SQLITE, JSONL = "decisions.sqlite", "decisions.jsonl"
PLAN, META, REJECTED, TARGETS = "plan.json", "replay.json", "rejected.jsonl", "targets.parquet"
PER_REQUEST = 100
DEFAULT_VARIANT = "e0.3-f0"
VARIANT = re.compile(r"^e(?P<e>[0-9]*\.?[0-9]+)-f(?P<f>[0-9]*\.?[0-9]+)$")
REQUEST_ID = re.compile(r"^p9/(?P<scenario>[^/]+)/(?P<week>\d{3})/(?P<seq>\d{5})$")


def _err(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------------------------------- identifiers
def request_id(scenario: str, week: int, seq: int) -> str:
    if "/" in scenario or not 0 < week < 1000 or not 0 <= seq < 100_000:
        raise ValueError(f"cannot make a request id from {scenario!r}, {week}, {seq}")
    return f"p9/{scenario}/{week:03d}/{seq:05d}"


def parse_request_id(rid: str) -> tuple[str, int, int]:
    m = REQUEST_ID.match(rid)
    if m is None:
        raise ValueError(f"not a replay request id: {rid!r}")
    return m["scenario"], int(m["week"]), int(m["seq"])


def parse_variant(v: str) -> tuple[float, float]:
    m = VARIANT.match(v)
    if m is None or not (0 <= float(m["e"]) <= 1 and 0 <= float(m["f"]) <= 1):
        raise ValueError(f"a variant is e<catch rate>-f<false-decline rate>, e.g. e0.3-f0, not {v!r}")
    return float(m["e"]), float(m["f"])


# ----------------------------------------------------------------------------------------------------------- plan
def pack(ids, singles: set[int], per_request: int = PER_REQUEST) -> list[dict]:
    """The week's requests in send order: the positions in `singles` alone, the rest in requests of up to
    `per_request` with no applicant twice in one request (a repeat waits for the next request)."""
    requests, batch, seen, carry = [], [], set(), []

    def flush():
        nonlocal batch, seen
        if batch:
            requests.append({"single": False, "ids": batch})
        batch, seen = [], set()

    def add(i):
        if i in seen:
            carry.append(i)
            return
        batch.append(i)
        seen.add(i)
        if len(batch) == per_request:
            flush()
            refill()

    def refill():
        nonlocal carry
        waiting, carry = carry, []
        for j in waiting:
            add(j)

    for pos, i in enumerate(int(x) for x in ids):
        if pos in singles:
            requests.append({"single": True, "ids": [i]})
        else:
            add(i)
    flush()
    while carry:
        refill()
        flush()
    # M1 reads latency from one-applicant requests (D179), so a batch must never hold a single applicant: give a
    # one-applicant batch (only a repeat left at the end can make one) an applicant of the batch before it
    batches = [r["ids"] for r in requests if not r["single"]]
    for b in batches:
        if len(b) != 1:
            continue
        for donor in reversed(batches):                     # the latest batch that can spare one and stay above 1
            j = next((n for n in range(len(donor) - 1, -1, -1) if donor[n] != b[0]), None) if len(donor) > 2 else None
            if j is not None:
                b.insert(0, donor.pop(j))
                break
    return requests


def plan_week(sc: scn.Scenario, pool: np.ndarray, week: int) -> list[dict]:
    ids = sc.week_ids(pool, week)
    singles = set(sc.rng(week, "singles").choice(len(ids), sc.singles, replace=False).tolist()) if sc.singles else set()
    reqs = pack(ids, singles)
    for seq, r in enumerate(reqs):
        r["request_id"] = request_id(sc.name, week, seq)
    if sum(len(r["ids"]) for r in reqs) != sc.per_week or sum(r["single"] for r in reqs) != sc.singles:
        raise AssertionError("packing lost or added applicants")
    return reqs


# --------------------------------------------------------------------------------------------------------- source
class HalfB:
    """Validation half B (D176): raw records from data/interim, the audit block, TARGET from the split."""

    name = "half_b"

    def __init__(self, schema: dict):
        from credit_risk.monitor.halves import load_halves
        self.schema = schema
        self.halves = load_halves()
        self.pool = np.sort(self.halves.index[self.halves.half == "B"].to_numpy().astype("int64"))

    def check(self, ids) -> None:
        bad = np.setdiff1d(np.asarray(ids, dtype="int64"), self.pool)
        if len(bad):
            raise SystemExit(f"{len(bad)} applicant(s) outside half B, e.g. {bad[:3].tolist()}: scenarios read half B "
                             "only; half A sets the thresholds and the test fold stays closed (D176)")

    def objects(self, ids) -> dict[int, dict]:
        from credit_risk.paths import INTERIM
        from credit_risk.serve.records import read_interim
        from credit_risk.serve.schema import from_tables
        u = sorted({int(i) for i in ids})
        return dict(zip(u, from_tables(read_interim(INTERIM, u, self.schema), u), strict=True))

    def audit(self, ids) -> dict[int, dict]:
        from credit_risk.monitor.reference import audit_blocks
        return audit_blocks(sorted({int(i) for i in ids}))

    def targets(self, applicant_ids) -> np.ndarray:
        ids = np.asarray(applicant_ids, dtype="int64")
        self.check(ids)
        return self.halves["TARGET"].reindex(ids).to_numpy().astype("int64")


class ApplicationTest:
    """Kaggle's unlabelled application_test (S1; D41): raw records from data/interim, the audit block as `make batch`
    builds it (`serve.batch.monitoring_columns`). No outcomes, so no reviews and no M7-M9."""

    name = "application_test"

    def __init__(self, schema: dict):
        from credit_risk.paths import INTERIM
        self.schema = schema
        app = pd.read_parquet(INTERIM / "application_test.parquet", columns=["SK_ID_CURR"])
        self.pool = np.sort(app["SK_ID_CURR"].to_numpy().astype("int64"))

    def check(self, ids) -> None:
        bad = np.setdiff1d(np.asarray(ids, dtype="int64"), self.pool)
        if len(bad):
            raise SystemExit(f"{len(bad)} applicant(s) outside application_test, e.g. {bad[:3].tolist()}: S1 reads "
                             "Kaggle's unlabelled applications only (D176, D41)")

    def objects(self, ids) -> dict[int, dict]:
        from credit_risk.paths import INTERIM
        from credit_risk.serve.records import read_interim
        from credit_risk.serve.schema import from_tables
        u = sorted({int(i) for i in ids})
        T = read_interim(INTERIM, u, self.schema, application_table="application_test")
        return dict(zip(u, from_tables(T, u), strict=True))

    def audit(self, ids) -> dict[int, dict]:
        from credit_risk.paths import INTERIM
        from credit_risk.serve.batch import monitoring_columns
        u = sorted({int(i) for i in ids})
        bureau = pd.read_parquet(INTERIM / "bureau.parquet", columns=["SK_ID_CURR"])
        a = monitoring_columns(INTERIM, "application_test", u, bureau).reindex(u)    # indexed by SK_ID_CURR
        return {int(i): {"gender": g if g in ("F", "M") else None, "age_band": b if isinstance(b, str) else None}
                for i, g, b in zip(a.index, a["gender"], a["age_band"], strict=True)}

    def targets(self, applicant_ids) -> np.ndarray:
        raise SystemExit("application_test has no outcomes (S1): no targets, no reviews, no M7-M9")


def make_source(sc: scn.Scenario, schema: dict):
    if sc.source == "half_b":
        return HalfB(schema)
    if sc.source == "application_test":
        return ApplicationTest(schema)
    raise SystemExit(f"unknown source {sc.source!r}")


# ------------------------------------------------------------------------------------------------ code state (6b)
GUARDED = ("src/credit_risk/monitor", "configs", "tests")


def code_state() -> dict:
    """The commit the harness runs from, and whether the guarded paths differ from it (D221)."""
    import subprocess
    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", *args], capture_output=True, text=True, check=True).stdout
    return {"commit": git("rev-parse", "HEAD").strip(), "dirty": git("status", "--porcelain", "--", *GUARDED).strip() != ""}


def require_commit(expected: str) -> dict:
    """Refuse to run unless HEAD is `expected` (the owner's 6a commit, the pre-registration) and the guarded paths
    are clean (D221)."""
    st = code_state()
    if not st["commit"].startswith(expected) or len(expected) < 7:
        raise SystemExit(f"HEAD is {st['commit'][:12]}, not the pre-registered commit {expected}: refusing to run (D221)")
    if st["dirty"]:
        raise SystemExit(f"{', '.join(GUARDED)} differ from {expected}: refusing to run (D221)")
    return st


# ------------------------------------------------------------------------------------------------------ log state
def logged_requests(sqlite: Path, scenario: str) -> Counter:
    if not sqlite.exists():
        return Counter()
    c = sqlite3.connect(f"file:{sqlite}?mode=ro", uri=True, timeout=30)
    try:
        rows = c.execute("SELECT request_id FROM decisions WHERE request_id LIKE ?", (f"p9/{scenario}/%",)).fetchall()
    finally:
        c.close()
    return Counter(r[0] for r in rows)


def jsonl_requests(jsonl: Path) -> Counter:
    n = Counter()
    if jsonl.exists():
        with open(jsonl) as fh:
            for line in fh:
                if line.startswith('{"type":"decision"'):
                    n[json.loads(line)["request_id"]] += 1
    return n


def rejected_requests(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return {r["request_id"]: r for r in map(json.loads, path.read_text().splitlines())}


def rejected_per_week(log_dir: Path) -> pd.Series | None:
    """Rejected requests per simulated week, from the harness's sidecar (D179 gap 1), or None without one."""
    p = Path(log_dir) / REJECTED
    if not p.exists() and (Path(log_dir).parent / REJECTED).exists():
        p = Path(log_dir).parent / REJECTED                     # a review variant's folder: the scored run's sidecar
    if not p.exists():
        return None
    meta = json.loads((p.parent / META).read_text()) if (p.parent / META).exists() else {}
    weeks = range(1, int(meta.get("scenario", {}).get("weeks", 0)) + 1)
    s = pd.Series(0.0, index=list(weeks), dtype="float64")
    for r in rejected_requests(p).values():
        s.loc[int(r["week"])] = s.get(int(r["week"]), 0.0) + 1
    return s


def files_sha256(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        for q in (p, Path(f"{p}-wal")):
            h.update(q.name.encode())
            h.update(q.read_bytes() if q.exists() else b"")
    return h.hexdigest()


def checkpoint(sqlite: Path) -> None:
    c = sqlite3.connect(sqlite, timeout=30)
    try:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        c.close()


def logged_reviews(sqlite: Path) -> dict[str, str]:
    """decision_id -> outcome of every review in the SQLite form."""
    if not sqlite.exists():
        return {}
    c = sqlite3.connect(f"file:{sqlite}?mode=ro", uri=True, timeout=30)
    try:
        return dict(c.execute("SELECT decision_id, outcome FROM reviews").fetchall())
    finally:
        c.close()


def jsonl_reviews(jsonl: Path) -> dict[str, str]:
    """decision_id -> outcome of every review line in the JSON-lines form (a repeated line counts as a difference)."""
    out: dict[str, str] = {}
    if jsonl.exists():
        with open(jsonl) as fh:
            for line in fh:
                if line.startswith('{"type":"review"'):
                    r = json.loads(line)
                    out[r["decision_id"]] = "repeated" if r["decision_id"] in out else r["outcome"]
    return out


def check_reviews(out: Path) -> int:
    """Number of reviews; refuses a log whose two forms hold different reviews (D229: a review written to SQLite
    whose JSON line was never written, as when a run is killed between the service's two writes)."""
    sq, js = logged_reviews(out / SQLITE), jsonl_reviews(out / JSONL)
    torn = sorted(d for d in set(sq) | set(js) if sq.get(d) != js.get(d))
    if torn:
        raise SystemExit(f"{len(torn)} review(s) differ between {SQLITE} and {JSONL} in {out} (e.g. {torn[0]}): the "
                         f"review phase was stopped between the service's two writes. The log cannot be repaired: "
                         f"move {out} aside and rerun the scenario (scoring, then reviews) (D229).")
    return len(sq)


def check_forms(out: Path, scenario: str) -> Counter:
    """Requests in the SQLite log; refuses a log whose JSON lines lack part of a request or a review (an interrupted
    run; D229 for reviews)."""
    sq, js = logged_requests(out / SQLITE, scenario), jsonl_requests(out / JSONL)
    torn = sorted(r for r in set(sq) | set(js) if sq.get(r, 0) != js.get(r, 0))
    if torn:
        raise SystemExit(f"{len(torn)} request(s) differ between {SQLITE} and {JSONL} (e.g. {torn[0]}): the run was "
                         f"stopped between the service's two writes. Delete {out} and run again.")
    check_reviews(out)
    return sq


# ---------------------------------------------------------------------------------------------------------- score
def score(sc: scn.Scenario, src, out: Path, client_cm, until_week: int | None = None, time_budget: float = 0,
          max_requests: int | None = None, code: dict | None = None) -> bool:
    """Send the scenario's weeks. `client_cm()` opens a client (in-process: writing into out/). Returns True when
    every planned request of weeks 1..until_week is logged or rejected."""
    out.mkdir(parents=True, exist_ok=True)
    last = min(until_week or sc.weeks, sc.weeks)
    meta = {"scenario": sc.describe(), "per_request": PER_REQUEST}
    mp = out / META
    if mp.exists():
        old = json.loads(mp.read_text())
        if old["scenario"] != meta["scenario"]:
            raise SystemExit(f"{out} holds another run of {sc.name} (different settings); use another --out")
        if code is not None and old.get("code", {}).get("commit") not in (None, code["commit"]):
            raise SystemExit(f"{out} was started from commit {old['code']['commit'][:12]}, not {code['commit'][:12]}")
        meta = old | meta
    if code is not None:
        meta["code"] = code
    mp.write_text(json.dumps(meta, indent=1) + "\n")
    plans = json.loads((out / PLAN).read_text()) if (out / PLAN).exists() else {}
    done = check_forms(out, sc.name)
    rej = rejected_requests(out / REJECTED)
    t_end = time.time() + time_budget if time_budget else float("inf")
    sent, t0 = 0, time.time()
    with client_cm() as client:
        for week in range(1, last + 1):
            reqs = plan_week(sc, src.pool, week)
            key = f"{week:03d}"
            if key in plans and plans[key] != reqs:
                raise SystemExit(f"week {week}'s plan differs from the one stored in {out / PLAN}: the scenario or the "
                                 "harness changed; use another --out")
            plans[key] = reqs
            (out / PLAN).write_text(json.dumps(plans) + "\n")
            todo = [r for r in reqs if r["request_id"] not in done and r["request_id"] not in rej]
            if not todo:
                continue
            for r in todo:
                if done.get(r["request_id"], len(r["ids"])) != len(r["ids"]):
                    raise SystemExit(f"{r['request_id']} is logged with a different number of applicants")
            flat = [i for r in reqs for i in r["ids"]]
            src.check(flat)
            objs, audit = src.objects(flat), src.audit(flat)
            apps = sc.transform_records(week, [{**objs[i], "audit": audit[i]} for i in flat], sc.rng(week, "records"))
            pos = np.cumsum([0] + [len(r["ids"]) for r in reqs])
            by_rid = {r["request_id"]: apps[pos[k]:pos[k + 1]] for k, r in enumerate(reqs)}
            for r in todo:
                if time.time() > t_end or (max_requests is not None and sent >= max_requests):
                    _err(f"stopped after {sent} request(s) (week {week}); run again to continue")
                    return False
                resp = client.post("/score", json={"request_id": r["request_id"], "applicants": by_rid[r["request_id"]]})
                if resp.status_code in (413, 422):
                    rec = {"request_id": r["request_id"], "week": week, "status": resp.status_code,
                           "applicants": len(r["ids"]), "detail": resp.text[:300]}
                    with open(out / REJECTED, "a") as fh:
                        fh.write(json.dumps(rec) + "\n")
                    rej[r["request_id"]] = rec
                elif resp.status_code != 200:
                    raise SystemExit(f"HTTP {resp.status_code} for {r['request_id']}: {resp.text[:300]}")
                sent += 1
            _err(f"  {sc.name} week {week}: {len(reqs)} requests ({sum(len(r['ids']) for r in reqs):,} applicants); "
                 f"{sent} sent so far, {sent / max(time.time() - t0, 1e-9):.1f} requests/s")
    return True


def write_targets(sc: scn.Scenario, src, out: Path, spec=None) -> pd.DataFrame:
    """Each logged decision's eventual outcome: the source's TARGET through the scenario's hook (`targets.parquet`)."""
    if not sc.has_outcomes:
        return pd.DataFrame()
    L = mlog.read(out / SQLITE, spec)
    week = mlog.weeks(L.decisions, "replay")
    target = pd.Series(src.targets(L.decisions["applicant_id"].to_numpy()), index=L.decisions.index)
    target = sc.transform_outcomes(L, week, target).astype("int64")
    t = pd.DataFrame({"applicant_id": L.decisions["applicant_id"], "target": target}).rename_axis("decision_id")
    t.to_parquet(out / TARGETS)
    return t


# --------------------------------------------------------------------------------------------------------- review
def copy_without_reviews(src_dir: Path, dst_dir: Path) -> None:
    """The scored log of `src_dir` into `dst_dir` with no reviews, in both forms; `src_dir` is only read."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(f"file:{src_dir / SQLITE}?mode=ro", uri=True, timeout=30)
    d = sqlite3.connect(dst_dir / SQLITE, timeout=30)
    try:
        s.backup(d)
        d.execute("DELETE FROM reviews")
        d.commit()
        d.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        s.close()
        d.close()
    with open(src_dir / JSONL) as fi, open(dst_dir / JSONL, "w") as fo:
        for line in fi:
            if not line.startswith('{"type":"review"'):
                fo.write(line)


def reviewer_outcomes(sc: scn.Scenario, L: mlog.Log, target: pd.Series, policy: dict, variant: str) -> pd.DataFrame:
    """The simulated reviewer's outcome for each decision that went to review, in the fixed decision order."""
    e, f = parse_variant(variant)
    d = L.decisions[L.decisions["decision"] == "review"]
    wk = mlog.weeks(d, "replay")
    order = pd.DataFrame({"week": wk, "request_id": d["request_id"].astype(str), "applicant_id": d["applicant_id"],
                          "_id": d.index}, index=d.index).sort_values(["week", "request_id", "applicant_id", "_id"])
    d = d.loc[order.index]
    y = target.reindex(d.index)
    if y.isna().any():
        raise ValueError(f"{int(y.isna().sum())} reviewed decision(s) without a target")
    s = perf.scaling(d["pd"].to_numpy(dtype="float64"), perf.policy_economics(policy))
    rng = np.random.default_rng([sc.seed, zlib.crc32(sc.name.encode()), zlib.crc32(variant.encode())])
    u = rng.random(len(d))
    decline = np.where(y.to_numpy() == 1, u < e * s, u < f)
    return pd.DataFrame({"outcome": np.where(decline, "decline", "approve"), "target": y.to_numpy(), "s": s},
                        index=d.index)


def review(sc: scn.Scenario, out: Path, variant: str, client_cm, policy: dict, spec=None,
           time_budget: float = 0) -> dict:
    """Post the simulated reviewer's outcomes. Returns counts and the SHA-256 of the scored log before and after."""
    parse_variant(variant)
    vdir = out if variant == DEFAULT_VARIANT else out / variant
    before = files_sha256(out / SQLITE, out / JSONL)
    check_reviews(out)
    if vdir != out and not (vdir / SQLITE).exists():
        copy_without_reviews(out, vdir)
    check_reviews(vdir)
    targets = pd.read_parquet(out / TARGETS)["target"]
    L = mlog.read(vdir / SQLITE, spec)
    rv = reviewer_outcomes(sc, L, targets, policy, variant)
    todo = rv[~rv.index.isin(L.reviews.index)]
    t_end = time.time() + time_budget if time_budget else float("inf")
    posted = 0
    with client_cm(vdir) as client:
        for did, r in todo.iterrows():
            if time.time() > t_end:
                break
            resp = client.post(f"/review/{did}", json={"outcome": r["outcome"], "reviewer": f"sim-{variant}"})
            if resp.status_code == 409 and "already" in resp.text:
                continue
            if resp.status_code != 200:
                raise SystemExit(f"HTTP {resp.status_code} for review of {did}: {resp.text[:300]}")
            posted += 1
    check_reviews(vdir)
    after = files_sha256(out / SQLITE, out / JSONL) if vdir != out else None
    res = {"variant": variant, "folder": str(vdir), "reviews_planned": int(len(rv)), "posted": posted,
           "complete": posted == len(todo), "declined": int((rv.outcome == "decline").sum()),
           "declined_defaulters": int(((rv.outcome == "decline") & (rv.target == 1)).sum()),
           "defaulters": int((rv.target == 1).sum()),
           "original_unchanged": None if after is None else before == after}
    return res


# ------------------------------------------------------------------------------------------------------------ cli
def _bundle_policy(settings: Path) -> tuple[dict, dict]:
    import yaml

    from credit_risk.serve import bundle as bd
    b = bd.load(Path(yaml.safe_load(Path(settings).read_text())["bundle"]))
    return b.schema, b.policy


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scenario")
    ap.add_argument("--phase", choices=["score", "review", "all"], default="all")
    ap.add_argument("--variant", action="append", default=None,
                    help=f"reviewer variant(s) e<e>-f<f>; default {DEFAULT_VARIANT}")
    ap.add_argument("--out", type=Path, default=None, help="default data/models/phase9/<scenario>")
    ap.add_argument("--url", default=None, help="a running service (its log must be <out>/decisions.sqlite to review)")
    ap.add_argument("--settings", type=Path, default=mclient.SETTINGS)
    ap.add_argument("--until-week", type=int, default=None)
    ap.add_argument("--time-budget", type=float, default=0)
    ap.add_argument("--max-requests", type=int, default=None, help="stop after this many requests (resume test)")
    ap.add_argument("--require-commit", default=None,
                    help="refuse to run unless HEAD is this commit and the monitor code, configs and tests are clean "
                         "(step 6b: the owner's pre-registration commit, D221); recorded in replay.json")
    a = ap.parse_args(argv)
    sc = scn.get(a.scenario)
    code = require_commit(a.require_commit) if a.require_commit else None
    out = a.out or ROOT / sc.name
    schema, policy = _bundle_policy(a.settings)
    src = make_source(sc, schema)

    def client_cm(folder: Path = out):
        if a.url:
            return mclient.http(a.url)
        return mclient.inprocess(folder / SQLITE, folder / JSONL, a.settings)

    t0 = time.time()
    if a.phase in ("score", "all"):
        if not score(sc, src, out, client_cm, a.until_week, a.time_budget, a.max_requests, code):
            return
        if not a.until_week or a.until_week >= sc.weeks:
            write_targets(sc, src, out)
            if not a.url:
                checkpoint(out / SQLITE)
        _err(f"{out}: scored ({time.time() - t0:.0f} s)")
    if a.phase in ("review", "all") and not sc.has_outcomes:
        _err(f"{sc.name} has no outcomes: no review phase")
    elif a.phase in ("review", "all"):
        if code is not None:
            meta = json.loads((out / META).read_text())
            if meta.get("code", {}).get("commit") != code["commit"]:
                raise SystemExit(f"{out} was scored from another commit than {code['commit'][:12]}")
        res = [review(sc, out, v, client_cm, policy, time_budget=a.time_budget) for v in (a.variant or [DEFAULT_VARIANT])]
        if not a.url:
            for r in res:
                checkpoint(Path(r["folder"]) / SQLITE)
        rp = out / "reviews.json"
        prev = json.loads(rp.read_text()) if rp.exists() else {}
        rp.write_text(json.dumps(prev | {r["variant"]: r for r in res}, indent=1) + "\n")
        for r in res:
            _err(f"  reviews {r['variant']}: {r['posted']} posted of {r['reviews_planned']}; declined {r['declined']} "
                 f"({r['declined_defaulters']} of {r['defaulters']} defaulters); original unchanged: "
                 f"{'n/a (the reviews go into this log)' if r['original_unchanged'] is None else r['original_unchanged']}")


if __name__ == "__main__":
    main()
