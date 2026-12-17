"""Phase 10 step 7b (ADR 0015 D287, D363): S5 and its null twin on half B, once, judged by the committed rules.

    run      `make s5-run`. Refuses unless the tree is clean, configs/s5.yaml is in HEAD's history, its fingerprint
             holds, and the stored half-A series still choose its strength and tolerance (D355, D363). Then each of
             S5 and S5-null (seed 1865; the strength read from configs/s5.yaml; the twin on S5's random streams) goes
             through Phase 9's replay harness in-process (`monitor.replay`, with `--require-commit HEAD`: scored by the
             service, then the planning reviewer e0.3-f0), and through `make monitor` with the v2 thresholds and the
             scenario's outcomes on the central schedule, into data/models/phase10/s5/<name>/. The rules
             (`expected.row_r71`-`row_r73`, written and tested first) judge them; the reading is stored with its commit
             in data/models/phase10/s5/s5_run.json. The replay is resumable by request. Once a reading is stored,
             `run` only recomputes the monitors from the stored logs into a scratch folder and requires every output
             and every row back exactly; it never replaces the reading
    report   reports/s5.md and .json from the stored reading and outputs (in `make check-reports`), with the S2 and
             S5 contrast (D236), the limits D361 and D362, and M8's minimum (D246) re-read on S0-S4 and S5

M8's minimum is a post hoc reading beside the record: no M8 alert counts on fewer than 1,200 matured band files, and a
reading below that is provisional. Neither configs/monitoring*.yaml nor any stored Phase 9 output is changed; the
Phase 9 logs are read with immutable=1 (D273).
"""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

from credit_risk.monitor import expected as ex
from credit_risk.monitor import log as mlog
from credit_risk.monitor import s5

ROOT = Path("data/models/phase10/s5")
STORED = ROOT / "s5_run.json"
NAMES = ("S5", "S5-null")
OUTPUTS = ("statistics.parquet", "alerts.parquet", "performance.parquet", "episodes.parquet")
P9 = Path("data/models/phase9")
REPORTS = Path("reports")
M8_MIN = 1200
M8_FOLDERS = ("S0", "S0/e0-f0", "S0/e0.6-f0", "S0/e0.3-f0.1", "S0/slow", "S2", "S3", "S4", "S4/slow")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def guard(git=_git) -> str:
    """D363: a clean committed tree whose S5 commitment holds. Returns HEAD."""
    if git("status", "--porcelain"):
        raise SystemExit("the tree has uncommitted changes: commit first, then run S5 (D363)")
    if not git("log", "-1", "--format=%H", "--", str(s5.COMMITTED)):
        raise SystemExit(f"{s5.COMMITTED} is not in HEAD's history: step 7a's commitment is missing (D363)")
    rec = s5.load_committed()                                   # its fingerprint, or ValueError
    c = s5.choose(s5.load())
    if c["strength"] != rec["strength"] or c["r73_tolerance"] != rec["rows"]["R7.3"]["tolerance"]:
        raise SystemExit("the stored half-A series no longer choose the committed strength and tolerance (D363)")
    return git("rev-parse", "HEAD")


def monitor(name: str, root: Path | None = None, log_root: Path | None = None) -> None:
    from credit_risk.monitor import run
    root, log_root = Path(root or ROOT), Path(log_root or ROOT)
    run.main(["--log", str(log_root / name / "decisions.sqlite"), "--name", name, "--root", str(root),
              "--outcomes", "scenario", "--config", "v2"])


def judge(root: Path | None = None) -> list[dict]:
    return ex.judge_s5(Path(root or ROOT), float(s5.load_committed()["rows"]["R7.3"]["tolerance"]))


def _canon(x) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def reproduce(stored: dict) -> dict:
    """Recompute the monitors from the stored logs into a scratch folder: every output and every row identical."""
    diffs = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in NAMES:
            monitor(name, Path(tmp))
            for f in OUTPUTS:
                a, b = pd.read_parquet(ROOT / name / f), pd.read_parquet(Path(tmp) / name / f)
                if not a.equals(b):
                    diffs.append(f"{name}/{f}")
    rows = judge()
    if _canon(rows) != _canon(stored["rows"]):
        diffs.append("rows")
    if diffs:
        raise SystemExit(f"the stored S5 reading does not reproduce ({', '.join(diffs)}); nothing replaced (D363)")
    print(f"reproduces the reading of {stored['commit'][:8]} on {stored['machine']}", file=sys.stderr)
    return stored


def run_all(git=_git) -> dict:
    head = guard(git)
    if STORED.exists():
        return reproduce(json.loads(STORED.read_text()))
    from credit_risk.monitor import replay
    for name in NAMES:
        replay.main([name, "--out", str(ROOT / name), "--require-commit", head])
        if not (ROOT / name / "targets.parquet").exists():
            raise SystemExit(f"{name} is not finished: run `make s5-run` again to continue")
        monitor(name)
    rec = {"commit": head, "machine": f"{platform.system()} {platform.machine()}",
           "config_fingerprint": s5.load_committed()["fingerprint"], "rows": judge()}
    STORED.write_text(json.dumps(rec, indent=1, sort_keys=True, default=str) + "\n")
    write()
    return rec


# ---------------------------------------------------------------------------------------------------- M8's minimum
def m8_minimum(folder: Path, v2_folder: Path, alerts_folder: Path) -> dict:
    """M8 re-read with D246's minimum: per evaluation week the matured band files (from the v2 outputs, which count
    them: D233), M8's alerts in `alerts_folder` (v1 or v2), and which of them count (at least 1,200 matured band files)."""
    perf = pd.read_parquet(Path(v2_folder) / "performance.parquet")
    m = perf[(perf.monitor == "M8") & (perf.statistic == "matured_files") & (perf.cohort == "all")]
    band = m[m.key == "band"].set_index("eval_week")["value"]
    a = pd.read_parquet(Path(alerts_folder) / "alerts.parquet")
    a8 = a[(a.monitor == "M8") & (a.level == "alert")]
    alerts = [{"week": int(r.week), "statistic": str(r.statistic), "key": str(r.key), "kind": str(r.kind),
               "matured_band_files": float(band.get(int(r.week), 0.0)),
               "counts": bool(band.get(int(r.week), 0.0) >= M8_MIN)} for r in a8.itertuples()]
    return {"folder": str(folder), "evaluations": int(len(band)),
            "provisional_evaluations": [int(w) for w, v in band.items() if v < M8_MIN],
            "first_counted_evaluation": next((int(w) for w, v in band.items() if v >= M8_MIN), None),
            "max_matured_band_files": float(band.max()) if len(band) else 0.0,
            "alerts": alerts, "alerts_counted": sum(x["counts"] for x in alerts)}


def m8_reading() -> list[dict]:
    out = []
    for f in M8_FOLDERS:
        v2 = report_v2_folder(P9 / f)
        out.append({"run": f, "record_v1": m8_minimum(P9 / f, v2, P9 / f), "second_v2": m8_minimum(P9 / f, v2, v2)})
    for name in NAMES:
        r = m8_minimum(ROOT / name, ROOT / name, ROOT / name)
        out.append({"run": name, "record_v1": None, "second_v2": r})
    return out


def report_v2_folder(folder: Path) -> Path:
    from credit_risk.monitor.report import v2_folder
    return v2_folder(folder, P9)


# ---------------------------------------------------------------------------------------------- S2 against S5 (D236)
def _decisions_immutable(sqlite: Path) -> pd.DataFrame:
    """`expected.decisions` with immutable=1: a stored Phase 9 log is only read (D273)."""
    c = sqlite3.connect(f"{Path(sqlite).resolve().as_uri()}?immutable=1", uri=True)
    try:
        d = pd.read_sql("SELECT decision_id, request_id, model_version, pd, decision, gender, age_band FROM decisions", c)
    finally:
        c.close()
    d = d.set_index("decision_id")
    d["week"] = mlog.replay_weeks(d)["week"]
    return d


def contrast() -> dict:
    out = {}
    for name, folder in (("S2", P9 / "S2"), ("S5", ROOT / "S5"), ("S5-null", ROOT / "S5-null")):
        d = _decisions_immutable(folder / "decisions.sqlite")
        t = pd.read_parquet(folder / "targets.parquet")["target"].reindex(d.index)
        out[name] = {"weeks_1_4": ex.age_ratios(d, t, range(1, 5)), "weeks_5_17": ex.age_ratios(d, t, range(5, 18))}
    return out


def m6_path(name: str) -> list[dict]:
    s = pd.read_parquet(ROOT / name / "statistics.parquet")
    m = s[(s.monitor == "M6") & (s.statistic == "estimated_ratio") & (s.key == "age_band") & (s.window == 13)]
    return [{"week": int(r.week), "value": float(r.value)} for r in m.sort_values("week").itertuples() if r.value == r.value]


# ---------------------------------------------------------------------------------------------------------- report
def build() -> dict:
    if not STORED.exists():
        raise SystemExit("S5 has not run: `make s5-run` first (a report is never the first run)")
    stored = json.loads(STORED.read_text())
    rows = judge()
    if _canon(rows) != _canon(stored["rows"]):
        raise SystemExit("the rows recomputed from the stored outputs differ from the stored reading")
    cfg = s5.load_committed()
    return {"stored": stored, "committed": {"strength": cfg["strength"], "fingerprint": cfg["fingerprint"],
                                            "rows": cfg["rows"]},
            "m6_path": {n: m6_path(n) for n in NAMES}, "contrast": contrast(), "m8": m8_reading()}


def _mark(v) -> str:
    return {True: "**pass**", False: "**FAIL**", None: "open"}[v]


def markdown(b: dict) -> str:
    st, cm, rows = b["stored"], b["committed"], {r["row"]: r for r in b["stored"]["rows"]}
    r1, r2, r3 = rows["R7.1"], rows["R7.2"], rows["R7.3"]
    L = ["# Phase 10 step 7b: S5 and its null twin on half B (ADR 0015 D287, D363)", "",
         f"Run once at commit `{st['commit'][:8]}` on {st['machine']}, under `configs/s5.yaml` `{cm['fingerprint'][:8]}` "
         f"(strength {cm['strength']}, chosen on half A in 7a). Both runs went through Phase 9's replay harness and "
         "`make monitor` with the v2 thresholds; S5-null draws with S5's random streams and no restriction. "
         "Regenerate: `make check-reports ARGS=s5` (the rows recomputed from the stored outputs).", "",
         "| Row | Pre-registered (7a) | Result |", "|---|---|---|",
         f"| R7.1 | {r1['expected']} (probability {cm['rows']['R7.1']['probability']}) | {_mark(r1['pass'])}: first alert "
         f"week {r1['observed']['first_alert_week']} ({', '.join(r1['observed']['first_alert_kinds']) or '-'}) |",
         f"| R7.2 | {r2['expected']} (probability {cm['rows']['R7.2']['probability']}) | {_mark(r2['pass'])}: "
         f"{len(r2['observed']['alerts'])} alert row(s) |",
         f"| R7.3 | {r3['expected']} (probability {cm['rows']['R7.3']['probability']}) | {_mark(r3['pass'])}: estimated "
         f"{r3['observed']['estimated']}, true {r3['observed']['true']}, error {r3['observed']['abs_error']} |", "",
         "**Read with:** M6 cannot alert before week 13 of a fresh run, so weeks 13-17 are the first five 13-week "
         "windows, the first holding four unrestricted weeks (D362); a live service past its first quarter has a window "
         "every week. S5 selects on the champion's own PD, which the estimated ratio weights by, so R7.3 shows the "
         "estimator tracking a shift the model can see, not risk outside its inputs (D361).", "",
         "## M6's 13-week estimated age ratio", "", "| Week | S5 | S5-null |", "|---|---|---|"]
    null = {p["week"]: p["value"] for p in b["m6_path"]["S5-null"]}
    L += [f"| {p['week']} | {p['value']:.4f} | {null.get(p['week'], float('nan')):.4f} |" for p in b["m6_path"]["S5"]]
    L += ["", "Alert lines (v2): below 0.7437 (budget) or 0.75 (fixed, D98).", "",
          "## S2 against S5: how each moves the age ratio (D236)", "",
          "| Run | Weeks | Plain | Estimated | True among repayers |", "|---|---|---|---|---|"]
    for name, c in b["contrast"].items():
        for w, r in (("1-4", c["weeks_1_4"]), ("5-17", c["weeks_5_17"])):
            L += [f"| {name} | {w} | {r['plain']:.4f} | {r['estimated']:.4f} | {r.get('true', float('nan')):.4f} |"]
    L += ["", "S2 brings more young applicants without bureau records; S5 changes which young applicants come, toward "
          "higher champion PDs, so the ratio among repayers moves through composition where approval rates really "
          "differ (D287).", "",
          f"## M8's minimum, re-read post hoc (D246): no alert on fewer than {M8_MIN:,} matured band files", "",
          "The record (v1) and the second reading (v2) of each Phase 9 run, and S5 (v2 only). Matured band files come "
          "from the v2 outputs, which count them (D233). Nothing here changes a frozen config or a stored output.", "",
          "| Run | Reading | M8 alerts | Counted under the minimum | Provisional evaluations | First counted evaluation | "
          "Most matured band files |", "|---|---|---|---|---|---|---|"]
    for r in b["m8"]:
        for label, x in (("record (v1)", r["record_v1"]), ("second (v2)", r["second_v2"])):
            if x is None:
                continue
            pv = x["provisional_evaluations"]
            prov = f"{len(pv)} of {x['evaluations']} (weeks {pv[0]}-{pv[-1]})" if pv else "none"
            first = x["first_counted_evaluation"] if x["first_counted_evaluation"] is not None else "none"
            L += [f"| {r['run']} | {label} | {len(x['alerts'])} | {x['alerts_counted']} | {prov} | week {first} | "
                  f"{x['max_matured_band_files']:,.0f} |"]
    L += ["", "At 2,000 applications a week, the band holds about 87 files a week; a cohort matures 52 weeks after its "
          "decisions, so the first evaluation with 1,200 matured band files is week 69 in every Phase 9 run. Before it, "
          "every M8 reading is provisional. The one M8 alert in the record (S0's e0-f0 variant, week 5, on cohorts with "
          "no matured file) would not count."]
    return "\n".join(L) + "\n"


def write(reports: Path = REPORTS) -> dict:
    b = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "s5.json").write_text(json.dumps(b, indent=1, sort_keys=True, default=str) + "\n")
    (reports / "s5.md").write_text(markdown(b))
    return b


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    r = sub.add_parser("report")
    r.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        rec = run_all()
    else:
        rec = write(a.reports)["stored"]
    print("; ".join(f"{r['row']} {'pass' if r['pass'] else 'FAIL'}" for r in rec["rows"]), file=sys.stderr)


if __name__ == "__main__":
    main()
