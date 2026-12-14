"""`make monitor-container-check`: step 8b's container runs against step 6's in-process runs (ADR 0014, D185, D194,
D257). The container runs are the owner's, on the Mac (`scripts/phase9_container_run.sh`); their logs live in
data/models/phase9/container/<scenario>/ and the step 6 logs are only read.

    check <S>   after a scenario's container run and its `make monitor --config v2`: reads both logs (and both forms
                of the container's) and writes data/models/phase9/container/<S>/check.json. Heavy: about 2 GB
    report      the check files, each run.json (written by the run script) and owner_checks.json (written by
                `scripts/phase9_owner_checks.sh`) -> reports/monitoring_container.md and .json. Seconds; in
                `make check-reports` once step 8b has run
    officer     an applicant id for the officer-page screenshot: reviewed in S0 and in the API check's fixed sample,
                which is the list the officer page offers

What is judged, per scenario:

    plans       the request plans (plan.json) identical
    requests    every (request_id, applicant_id) of step 6 once in the container log, and nothing else
    answers     the served model version; decision, route and reason groups identical; PD within 1e-12. That is
                Phase 8's tolerance for the same comparison (`serve.api_check.PD_TOL`): four orders above the
                differences between machines (about 1e-16, D110) and far below anything that could move a decision,
                which must be identical anyway. The inputs and contributions are compared and reported too
    reviews     the reviewer's outcome per (request_id, applicant_id) identical (e0.3-f0; S1 has none)
    forms       the container's SQLite and JSON lines read identically (`log.same`, D179), no torn request or review
                (`replay.check_forms`, D229)
    latency     p99 server time of one-applicant requests per week and over the run, against D16's 2,000 ms (D173):
                the part of D187 #1 that D194 left for the container. One client sends requests one after another,
                so this is latency without load; D149's load test is Phase 8's
    monitors    container/<S>/v2 against <S>/v2 (thresholds v2): statistics, alerts and performance identical except
                M1's latency rows, which come from server time

Row 8 of D187 adds the owner's checks: the image digest against 9516e7a99a36, `make test`, serving parity.

Usage: python -m credit_risk.monitor.container check S0 | report | officer
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import expected as ex
from credit_risk.monitor import log as mlog
from credit_risk.monitor import replay as rp

ROOT = Path("data/models/phase9")
CONTAINER = ROOT / "container"
REPORTS = Path("reports")
NAME = "monitoring_container"
SCENARIOS = ("S0", "S1", "S2", "S3", "S4")
PD_TOL = 1e-12                          # serve.api_check.PD_TOL (Phase 8)
P99_LIMIT_MS = 2000.0                   # D16 as amended by D173
DIGEST = "sha256:9516e7a99a36f260706db36c2f6bbae56a3ba657e3122af7425714b60e260652"   # reports/aws_session.md
LATENCY = ("p99_server_ms_single",)


def _r(x, k=6):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), k)


# ------------------------------------------------------------------------------------------------------ reading
def answers(sqlite: Path) -> pd.DataFrame:
    """The decision columns compared, keyed by (request_id, applicant_id)."""
    c = sqlite3.connect(f"file:{sqlite}?mode=ro", uri=True)
    try:
        d = pd.read_sql("SELECT decision_id, request_id, applicant_id, model_version, pd, decision, route, reason_groups, "
                        "group_contributions, features, server_ms FROM decisions", c)
        r = pd.read_sql("SELECT decision_id, outcome FROM reviews", c)
    finally:
        c.close()
    d = d.merge(r, on="decision_id", how="left")
    if d.duplicated(["request_id", "applicant_id"]).any():
        raise SystemExit(f"{sqlite}: a (request_id, applicant_id) pair is logged twice")
    return d.set_index(["request_id", "applicant_id"]).sort_index()


def _json_gap(a: pd.Series, b: pd.Series) -> tuple[int, float]:
    """Rows whose JSON objects differ, and the largest numeric difference between them."""
    rows, gap = 0, 0.0
    for x, y in zip(a.tolist(), b.tolist(), strict=True):
        if x == y:
            continue
        rows += 1
        u, v = json.loads(x), json.loads(y)
        if set(u) != set(v):
            return rows, float("inf")
        for k in u:
            p, q = u[k], v[k]
            if isinstance(p, (int, float)) and isinstance(q, (int, float)):
                gap = max(gap, abs(float(p) - float(q)))
            elif p != q:
                return rows, float("inf")
    return rows, gap


def compare_answers(ref: pd.DataFrame, box: pd.DataFrame) -> dict:
    """Step 6 (`ref`) against the container (`box`), both from `answers`."""
    missing = ref.index.difference(box.index)
    extra = box.index.difference(ref.index)
    both = ref.index.intersection(box.index)
    a, b = ref.loc[both], box.loc[both]
    pd_gap = float(np.max(np.abs(a.pd.to_numpy() - b.pd.to_numpy()))) if len(both) else 0.0
    feat_rows, feat_gap = _json_gap(a.features, b.features)
    con_rows, con_gap = _json_gap(a.group_contributions, b.group_contributions)
    ra, rb = a.outcome, b.outcome
    rev_differ = int(((ra.fillna("") != rb.fillna(""))).sum())
    out = {
        "decisions_step6": int(len(ref)), "decisions_container": int(len(box)),
        "missing_in_container": int(len(missing)), "extra_in_container": int(len(extra)),
        "examples_missing": [list(map(str, i)) for i in missing[:3]], "examples_extra": [list(map(str, i)) for i in extra[:3]],
        "model_versions": sorted(set(box.model_version)),
        "decision_differ": int((a.decision != b.decision).sum()), "route_differ": int((a.route != b.route).sum()),
        "reasons_differ": int((a.reason_groups != b.reason_groups).sum()),
        "pd_max_abs_diff": pd_gap, "pd_identical": int((a.pd.to_numpy() == b.pd.to_numpy()).sum()),
        "inputs_rows_differ": feat_rows, "inputs_max_abs_diff": feat_gap,
        "contributions_rows_differ": con_rows, "contributions_max_abs_diff": con_gap,
        "reviews_step6": int(ra.notna().sum()), "reviews_container": int(rb.notna().sum()), "reviews_differ": rev_differ,
    }
    out["pass"] = bool(out["missing_in_container"] == 0 and out["extra_in_container"] == 0
                       and out["model_versions"] == [ex.SERVED] and out["decision_differ"] == 0
                       and out["route_differ"] == 0 and out["reasons_differ"] == 0 and pd_gap <= PD_TOL
                       and rev_differ == 0)
    return out


def latency(box: pd.DataFrame) -> dict:
    """p99 server time of one-applicant requests, per simulated week and over the run (D179 gap 2, D194)."""
    d = box.reset_index()
    size = d.groupby("request_id").applicant_id.transform("size")
    one = d[size == 1]
    week = mlog.replay_weeks(one.set_index("decision_id"))["week"].to_numpy()
    ms = one.server_ms.to_numpy(dtype="float64")
    per = {int(w): _r(np.percentile(ms[week == w], 99), 1) for w in sorted(set(week))}
    p99 = float(np.percentile(ms, 99)) if len(ms) else float("nan")
    return {"requests": int(len(ms)), "p99_ms": _r(p99, 1), "median_ms": _r(np.median(ms), 1) if len(ms) else None,
            "max_ms": _r(ms.max(), 1) if len(ms) else None, "worst_week_p99_ms": _r(max(per.values()), 1) if per else None,
            "per_week_p99_ms": per, "limit_ms": P99_LIMIT_MS,
            "pass": bool(len(ms) and p99 <= P99_LIMIT_MS and max(per.values()) <= P99_LIMIT_MS)}


def compare_monitors(ref_dir: Path, box_dir: Path) -> dict:
    """The v2 monitor outputs of the two runs: identical except M1's latency rows."""
    out = {}
    for f, keys in (("statistics", ["week", "window", "monitor", "statistic", "key"]),
                    ("alerts", ["week", "monitor", "statistic", "key", "window", "level", "kind"]),
                    ("performance", ["eval_week", "cohort", "monitor", "statistic", "key"])):
        a, b = ref_dir / f"{f}.parquet", box_dir / f"{f}.parquet"
        if not a.exists() and not b.exists():
            continue
        if not (a.exists() and b.exists()):
            out[f] = {"pass": False, "note": f"{f}.parquet missing on one side"}
            continue
        x, y = pd.read_parquet(a), pd.read_parquet(b)
        x, y = (z[~z.statistic.isin(LATENCY)] for z in (x, y))
        m = x.merge(y, on=keys, how="outer", suffixes=("_6", "_c"), indicator=True)
        only = int((m._merge != "both").sum())
        v6, vc = m.value_6.to_numpy(dtype="float64"), m.value_c.to_numpy(dtype="float64")
        same = (v6 == vc) | (np.isnan(v6) & np.isnan(vc))
        gap = float(np.nanmax(np.abs(v6 - vc))) if len(m) and np.isfinite(v6 - vc).any() else 0.0
        diff = m[(m._merge == "both") & ~same]
        out[f] = {"rows": int(len(m)), "only_one_side": only, "values_differ": int(len(diff)), "max_abs_diff": gap,
                  "examples": diff[keys].head(3).astype(str).values.tolist(),
                  "pass": bool(only == 0 and (len(diff) == 0 or gap <= 1e-9))}
    out["pass"] = bool(out) and all(v["pass"] for v in out.values() if isinstance(v, dict))
    return out


def check(scenario: str, container_root: Path = CONTAINER, reference_root: Path = ROOT) -> dict:
    box_dir, ref_dir = Path(container_root) / scenario, Path(reference_root) / scenario
    res: dict = {"scenario": scenario}
    p6, pc = ref_dir / rp.PLAN, box_dir / rp.PLAN
    res["plans_identical"] = bool(pc.exists() and json.loads(p6.read_text()) == json.loads(pc.read_text()))
    try:
        rp.check_forms(box_dir, scenario)
        res["no_torn_request_or_review"] = True
    except SystemExit as e:
        res["no_torn_request_or_review"], res["torn"] = False, str(e)[:300]
    ref, box = answers(ref_dir / rp.SQLITE), answers(box_dir / rp.SQLITE)
    res["answers"] = compare_answers(ref, box)
    res["latency"] = latency(box)
    del ref
    spec = mlog.feature_spec()
    sq = mlog.read(box_dir / rp.SQLITE, spec, immutable=True)
    js = mlog.read(box_dir / rp.JSONL, spec)
    diffs = mlog.same(sq, js)
    res["forms_identical"], res["forms_differences"] = not diffs, diffs[:5]
    del sq, js
    res["monitors"] = compare_monitors(ref_dir / "v2", box_dir / "v2")
    res["pass"] = bool(res["plans_identical"] and res["no_torn_request_or_review"] and res["answers"]["pass"]
                       and res["forms_identical"] and res["monitors"]["pass"])
    (box_dir / "check.json").write_text(json.dumps(res, indent=1, sort_keys=True, default=str) + "\n")
    return res


# ------------------------------------------------------------------------------------------------------- report
def owner_row8(owner: dict | None) -> dict:
    if owner is None:
        return {"pass": None, "note": "open: data/models/phase9/container/owner_checks.json not written yet"}
    digests = owner.get("image_repo_digests") or []
    parts = {"image_digest_unchanged": any(DIGEST in d for d in digests),
             "make_test_green": bool(owner.get("make_test_passed")),
             "serving_parity_reproduces": bool(owner.get("serving_parity_reproduces"))}
    return {"parts": parts, "pass": all(parts.values()), "image_id": owner.get("image_id"),
            "image_repo_digests": digests, "make_test": owner.get("make_test_summary"),
            "officer_screenshot": owner.get("officer_screenshot")}


def build(container_root: Path = CONTAINER) -> dict:
    root = Path(container_root)
    runs = {}
    for s in SCENARIOS:
        c = root / s / "check.json"
        if c.exists():
            runs[s] = {"check": json.loads(c.read_text()),
                       "run": json.loads((root / s / "run.json").read_text()) if (root / s / "run.json").exists() else {}}
    owner = json.loads((root / "owner_checks.json").read_text()) if (root / "owner_checks.json").exists() else None
    lat = {s: r["check"]["latency"] for s, r in runs.items()}
    all_done = len(runs) == len(SCENARIOS)
    return {"scenarios_checked": sorted(runs), "all_scenarios": all_done, "runs": runs,
            "same_answers_as_step6": all_done and all(r["check"]["pass"] for r in runs.values()),
            "latency_row1": {"pass": all_done and all(x["pass"] for x in lat.values()),
                             "worst_p99_ms": max((x["p99_ms"] for x in lat.values()), default=None)},
            "row8": owner_row8(owner)}


def _mark(x):
    return {True: "**pass**", False: "**FAIL**", None: "open"}[x]


def markdown(rep: dict) -> str:
    lines = [
        "# Phase 9 step 8b: the scenarios through the container",
        "",
        "*The weeks are simulated: the Home Credit data has no dates (C1). The owner ran S0–S4 through the served image "
        "on the Mac (`scripts/phase9_container_run.sh`), with the same plans as step 6; this compares the container's "
        "logs with step 6's in-process logs (ADR 0014, D185, D194, D257). Generated by `make monitor-container-check` "
        "from the stored check files; regenerated by `make check-reports`. Do not edit by hand.*",
        "",
        f"Scenarios checked: {', '.join(rep['scenarios_checked']) or 'none yet'}. Same answers as step 6: "
        f"{_mark(rep['same_answers_as_step6'] if rep['all_scenarios'] else None)}. Latency (D187 #1's container part): "
        f"{_mark(rep['latency_row1']['pass'] if rep['all_scenarios'] else None)}. D187 #8: "
        f"{_mark(rep['row8']['pass'] if rep['all_scenarios'] else None)}.",
        "",
        "| Scenario | Plans | Requests (missing / extra) | Decisions, routes, reasons differ | Largest PD difference | "
        "Reviews differ | Both forms | Torn | Monitors (v2) | p99, one-applicant (worst week) | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s, r in rep["runs"].items():
        c = r["check"]
        a, lt, mo = c["answers"], c["latency"], c["monitors"]
        lines.append(
            f"| {s} | {'same' if c['plans_identical'] else 'DIFFERENT'} | {a['decisions_container']:,} "
            f"({a['missing_in_container']} / {a['extra_in_container']}) | {a['decision_differ']} / {a['route_differ']} / "
            f"{a['reasons_differ']} | {a['pd_max_abs_diff']:.1e} | {a['reviews_differ']} of {a['reviews_container']:,} | "
            f"{'identical' if c['forms_identical'] else 'DIFFER'} | {'none' if c['no_torn_request_or_review'] else 'TORN'} | "
            f"{'identical' if mo['pass'] else 'DIFFER'} | {lt['p99_ms']:,.0f} ms ({lt['worst_week_p99_ms']:,.0f}) | "
            f"{_mark(c['pass'] and lt['pass'])} |")
    lines += ["", f"PD tolerance {PD_TOL:g} (Phase 8's, `serve.api_check`); decisions, routes and reasons must be "
              "identical. Latency: one client sending requests one after another, against D16's 2,000 ms (D173); "
              "M1's latency rows are the only monitor rows allowed to differ.", ""]
    for s, r in rep["runs"].items():
        run, a = r["run"], r["check"]["answers"]
        lines.append(f"- {s}: image `{run.get('image', '?')}` ({run.get('image_id', '?')[:19]}), "
                     f"{run.get('workers', '?')} workers, {run.get('host', '?')}; inputs differ in {a['inputs_rows_differ']} "
                     f"rows, contributions in {a['contributions_rows_differ']} (largest {a['contributions_max_abs_diff']:.1e}); "
                     f"PD identical in {a['pd_identical']:,} of {a['decisions_container']:,}.")
    r8 = rep["row8"]
    lines += ["", "## D187 #8 (the owner's checks)", ""]
    if r8["pass"] is None and "parts" not in r8:
        lines.append(r8["note"] + ".")
    else:
        lines += [f"- {k.replace('_', ' ')}: {_mark(v)}" for k, v in r8["parts"].items()]
        lines += [f"- Image id `{r8['image_id']}`; repository digests {r8['image_repo_digests']}; expected `{DIGEST}`.",
                  f"- `make test`: {r8['make_test']}.", f"- Officer-page screenshot: `{r8['officer_screenshot']}`."]
    lines.append("")
    return "\n".join(lines)


def write(rep: dict, out: Path = REPORTS) -> Path:
    out = Path(out)
    (out / f"{NAME}.md").write_text(markdown(rep))
    (out / f"{NAME}.json").write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + "\n")
    return out / f"{NAME}.md"


def officer_pick(root: Path = ROOT) -> int:
    """An applicant reviewed in S0 that the officer page offers (the API check's fixed sample)."""
    from credit_risk.data.split import load_split
    from credit_risk.serve.api_check import sample_ids
    ids = set(int(i) for i in sample_ids(load_split()))
    c = sqlite3.connect(f"file:{Path(root) / 'S0' / rp.SQLITE}?mode=ro", uri=True)
    try:
        rev = [int(x[0]) for x in c.execute("SELECT DISTINCT applicant_id FROM decisions WHERE decision = 'review' "
                                            "ORDER BY applicant_id").fetchall()]
    finally:
        c.close()
    both = [i for i in rev if i in ids]
    if not both:
        raise SystemExit("no applicant reviewed in S0 is in the officer page's sample")
    return both[0]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=["check", "report", "officer"])
    ap.add_argument("scenario", nargs="?")
    ap.add_argument("--container-root", type=Path, default=CONTAINER)
    ap.add_argument("--reference-root", type=Path, default=ROOT)
    ap.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    if a.what == "check":
        if not a.scenario:
            raise SystemExit("check needs a scenario")
        r = check(a.scenario, a.container_root, a.reference_root)
        print(f"{a.scenario}: {'pass' if r['pass'] else 'FAIL'}; answers {r['answers']['pass']}, forms "
              f"{r['forms_identical']}, monitors {r['monitors']['pass']}, p99 {r['latency']['p99_ms']} ms",
              file=sys.stderr)
        if not r["pass"]:
            raise SystemExit(1)
    elif a.what == "report":
        p = write(build(a.container_root), a.reports)
        print(p, file=sys.stderr)
    else:
        print(officer_pick(a.reference_root))


if __name__ == "__main__":
    main()
