"""The replay harness end to end on a synthetic bundle, with no Kaggle data (ADR 0014, step 5; the CI step).

A synthetic release bundle (`scripts/synthetic_bundle.py`: the real frozen policy, reason groups and schema, a tiny
model) and synthetic applicants: 2 weeks of 50, five of them one per request. Both phases run in-process (scoring, then
the planning reviewer and a copy with e = 0), and these checks must hold:

    a  every planned applicant logged once per draw, request ids parse to weeks 1-2, the latency slice per week, no
       rejected request
    b  both log forms read identically, and give identical M1-M6 statistics
    d  week 1 run again into a fresh folder gives the same log, apart from decision ids, times and server times
    -  `make monitor` refuses to apply the reference and the frozen thresholds to this log (another model version,
       D184), and runs with --statistics-only

Usage: python -m credit_risk.monitor.selfcheck [--keep DIR]     (exit status 1 if a check fails)
"""
from __future__ import annotations

import argparse
import json
import runpy
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.monitor import client as mclient
from credit_risk.monitor import log as mlog
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import replay as rp
from credit_risk.monitor import scenarios as scn

REPO = Path(__file__).resolve().parents[3]
SCENARIO = scn.Scenario("ci", "half_b", seed=7, weeks=2, per_week=50, singles=5, about="CI self-check, synthetic")
IGNORED = ["decision_id", "created_utc", "server_ms"]


class SyntheticSource:
    """Applicants 1..80 made up from a few raw fields, as the serving tests build them; random outcomes."""

    name = "synthetic"

    def __init__(self, n: int = 80, seed: int = 0):
        self.pool = np.arange(1, n + 1, dtype="int64")
        rng = np.random.default_rng(seed)
        self._target = dict(zip(self.pool.tolist(), (rng.random(n) < 0.15).astype(int).tolist(), strict=True))
        self._ext = dict(zip(self.pool.tolist(), rng.uniform(0.01, 0.9, n).round(4).tolist(), strict=True))

    def check(self, ids) -> None:
        bad = np.setdiff1d(np.asarray(ids, dtype="int64"), self.pool)
        if len(bad):
            raise SystemExit(f"{len(bad)} applicant(s) outside the synthetic pool")

    def objects(self, ids) -> dict[int, dict]:
        out = {}
        for i in sorted({int(x) for x in ids}):
            app = {"SK_ID_CURR": i, "AMT_CREDIT": 50000.0 + 9000.0 * i, "AMT_ANNUITY": 24000.0,
                   "NAME_CONTRACT_TYPE": "Revolving loans" if i % 7 == 0 else "Cash loans",
                   "NAME_INCOME_TYPE": "Working" if i % 3 else "Pensioner", "EXT_SOURCE_2": self._ext[i]}
            obj = {"application": app}
            if i % 5:
                obj["bureau"] = [{"SK_ID_BUREAU": 10 * i, "CREDIT_ACTIVE": "Active", "DAYS_CREDIT": -400.0,
                                  "AMT_CREDIT_SUM": 90000.0, "DAYS_CREDIT_UPDATE": -10.0}]
                obj["bureau_balance"] = [{"SK_ID_BUREAU": 10 * i, "MONTHS_BALANCE": -1.0, "STATUS": "0"}]
            out[i] = obj
        return out

    def audit(self, ids) -> dict[int, dict]:
        bands = ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]
        return {int(i): {"gender": "F" if i % 2 else "M", "age_band": bands[int(i) % 6]} for i in ids}

    def targets(self, applicant_ids) -> np.ndarray:
        return np.array([self._target[int(i)] for i in applicant_ids], dtype="int64")


def _rows(path: Path, week: int | None = None) -> pd.DataFrame:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        d = pd.read_sql("SELECT * FROM decisions", c)
    finally:
        c.close()
    if week is not None:
        d = d[d.request_id.map(lambda r: rp.parse_request_id(r)[1] == week)]
    return d.drop(columns=IGNORED).sort_values(["request_id", "applicant_id"]).reset_index(drop=True)


def run(work: Path) -> dict:
    """Build, run and check; returns {"checks": {name: bool}, ...}."""
    t0 = time.time()
    work = Path(work)
    bundle = work / "bundle"
    if not (bundle / "manifest.json").exists():
        runpy.run_path(str(REPO / "scripts" / "synthetic_bundle.py"))["main"](str(bundle))
    settings = yaml.safe_load((REPO / "configs" / "serving.yaml").read_text())
    settings |= {"bundle": str(bundle), "limits": str(REPO / "configs" / "serving_limits.json")}
    spec = mlog.feature_spec(REPO / "configs" / "feature_manifest.json", bundle / "features.json")
    policy = json.loads((bundle / "policy.json").read_text())
    sc, src = SCENARIO, SyntheticSource()

    def cm(folder: Path):
        return lambda f=None: mclient.inprocess((f or folder) / rp.SQLITE, (f or folder) / rp.JSONL, settings)

    out = work / "ci"
    assert rp.score(sc, src, out, cm(out)), "score phase did not finish"
    rp.write_targets(sc, src, out, spec)
    reviews = [rp.review(sc, out, v, cm(out), policy, spec) for v in (rp.DEFAULT_VARIANT, "e0-f0")]

    L, J = mlog.read(out / rp.SQLITE, spec), mlog.read(out / rp.JSONL, spec)
    d, wk = L.decisions, mlog.weeks(L.decisions, "replay")
    size = d.groupby("request_id").size()
    single_weeks = wk[d.request_id.isin(size.index[size == 1])].value_counts().sort_index().to_dict()
    plan = json.loads((out / rp.PLAN).read_text())
    planned = sorted(i for w in plan.values() for r in w for i in r["ids"])
    profile = json.loads((REPO / "configs" / "monitoring_reference.json").read_text())
    stats = [mon.weekly(X, profile, mlog.weeks(X.decisions, "replay")) for X in (L, J)]
    stats = [s.sort_values(list(s.columns[:5])).reset_index(drop=True) for s in stats]

    again = work / "ci-again"
    assert rp.score(sc, src, again, cm(again), until_week=1)

    from credit_risk.monitor import run as mrun
    refused = False
    try:
        mrun.main(["--log", str(out / rp.SQLITE), "--name", str(work / "monitor"),
                   "--features-json", str(bundle / "features.json")])
    except SystemExit as err:
        refused = "D184" in str(err)
    mrun.main(["--log", str(out / rp.SQLITE), "--name", str(work / "monitor"), "--statistics-only",
               "--features-json", str(bundle / "features.json")])
    stats_only = pd.read_parquet(work / "monitor" / "statistics.parquet")

    checks = {
        "a_logged_as_planned": sorted(d.applicant_id.tolist()) == planned and len(d) == sc.weeks * sc.per_week,
        "a_weeks": sorted(set(wk)) == list(range(1, sc.weeks + 1)),
        "a_latency_slice": single_weeks == {w: sc.singles for w in range(1, sc.weeks + 1)},
        "a_no_rejected": not (out / rp.REJECTED).exists(),
        "b_forms_identical": mlog.same(L, J) == [],
        "b_statistics_identical": stats[0].equals(stats[1]) and len(stats[0]) > 0,
        "d_week1_rerun_identical": _rows(out / rp.SQLITE, 1).equals(_rows(again / rp.SQLITE)),
        "reviews_complete": all(r["complete"] for r in reviews) and reviews[1]["original_unchanged"] is True,
        "monitor_refuses_other_version": refused,
        "monitor_statistics_only_runs": len(stats_only) > 0,
    }
    return {"checks": checks, "decisions": int(len(d)), "reviews": [r["reviews_planned"] for r in reviews],
            "model_version": L.model_version, "seconds": round(time.time() - t0, 1)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--keep", type=Path, default=None, help="work in this folder and keep it")
    a = ap.parse_args(argv)
    if a.keep:
        res = run(a.keep)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            res = run(Path(tmp))
    print(json.dumps(res, indent=1), file=sys.stderr)
    failed = [k for k, v in res["checks"].items() if not v]
    if failed:
        raise SystemExit(f"replay self-check failed: {failed}")
    print(f"replay self-check: all {len(res['checks'])} checks pass ({res['seconds']} s)", file=sys.stderr)


if __name__ == "__main__":
    main()
