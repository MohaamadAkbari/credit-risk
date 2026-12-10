"""`make monitor-report SCENARIO=<name>`: one scenario's report, rebuilt from its stored log and monitor outputs
(ADR 0014, D188, D225; step 6).

Reads data/models/phase9/<scenario>/ (the log, `replay.json`, `targets.parquet`, and what `make monitor` wrote there:
statistics, alerts, performance), plus the review variants and the slow-schedule outputs that D187's rows need
(`monitor.expected`). Writes reports/monitoring_<scenario>.md and .json. Nothing is recomputed from data/interim and
nothing is sent to the service, so the report rebuilds in seconds wherever the outputs are.

Second reading (D234, step 6c): `--version v2` reads the monitor outputs written under thresholds v2 (the
three-level null, D232; M8 on matured cohorts, D233) in <scenario>/v2, <scenario>/v2/slow and S0/<variant>/v2, with the
same logs, and judges them with the same committed rules (`monitor.expected`, unchanged: its folders are mapped, not
its rules). It writes reports/monitoring_<scenario>_v2.md and .json, labelled post hoc, with the record's result beside
each row; the record (v1) files are not touched.

Usage: python -m credit_risk.monitor.report S0 [--root data/models/phase9] [--reports reports] [--version v2]
"""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import pandas as pd
import yaml

from credit_risk.monitor import alerts as al
from credit_risk.monitor import expected as ex

REPORTS = Path("reports")
CONFIG = al.CONFIG
VERSIONS = {"v1": CONFIG, "v2": Path("configs/monitoring_v2.yaml")}
MARK = {True: "**pass**", False: "**FAIL**", None: "open"}


def v2_folder(folder: Path, root: Path) -> Path:
    """Where the second reading of a v1 output folder is: S0 -> S0/v2, S0/e0-f0 -> S0/e0-f0/v2, S4/slow -> S4/v2/slow."""
    parts = Path(folder).relative_to(root).parts
    if parts[-1] == "slow":
        return Path(root, *parts[:-1], "v2", "slow")
    return Path(root, *parts, "v2")


@contextmanager
def second_reading(root: Path):
    """`expected.Run.load` reads the v2 outputs of each folder, with the same log (D234). The rules are not touched."""
    root = Path(root)
    load = ex.Run.load.__func__

    def mapped(cls, folder, log_folder=None, with_log=False):
        return load(cls, v2_folder(folder, root), log_folder or folder, with_log)

    with mock.patch.object(ex.Run, "load", classmethod(mapped)):
        yield


def _changes(a: dict, b: dict) -> list[str]:
    """Observed values that differ between the record and the second reading: numbers and short values as
    "x → y", lists by their length; nested tables (intervals per variant) are left to the full tables below."""
    out = []
    for k, x in a.items():
        y = b.get(k)
        if k == "parts" or x == y or isinstance(x, dict):
            continue
        if isinstance(x, list) and isinstance(y, list):
            out.append(f"{k} {len(x)} → {len(y)} items")
        else:
            out.append(f"{k} {x} → {y}")
    return out


def compare(record: list[dict], second: list[dict]) -> list[str]:
    """One line per D187 row: the record's result, the second reading's, the parts and the values that changed."""
    out = []
    for a, b in zip(record, second, strict=True):
        pa, pb = a["observed"].get("parts", {}), b["observed"].get("parts", {})
        parts = [f"{k} {MARK[bool(pa[k])]} → {MARK[bool(pb[k])]}" for k in pa if k in pb and bool(pa[k]) != bool(pb[k])]
        values = _changes(a["observed"], b["observed"])
        out.append(f"Row {a['row']} ({a['scenario']}): record {MARK[a['pass']]}, second reading {MARK[b['pass']]}"
                   + (f"; parts changed: {', '.join(parts)}" if parts else "")
                   + (f"; values changed: {', '.join(values)}" if values else "; nothing changed") + ".")
    return out


def _r(x, k=4):
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else round(float(x), k)


def timeline(alerts: pd.DataFrame, weeks: int) -> list[dict]:
    """Per week and weekly monitor: budget alerts, fixed alerts and warnings."""
    out = []
    for w in range(1, weeks + 1):
        a = alerts[alerts.week == w]
        row = {"week": w}
        for m in ex.WEEKLY:
            x = a[a.monitor == m]
            row[m] = {"alert": int(((x.level == "alert") & (x.kind == "budget")).sum()),
                      "fixed": int(((x.level == "alert") & (x.kind == "fixed")).sum()),
                      "warn": int((x.level == "warn").sum())}
        out.append(row)
    return out


def evaluations(perf: pd.DataFrame | None, alerts: pd.DataFrame) -> list[dict]:
    """M7 (all files, and the Working segment) and M8 (band) at each evaluation."""
    if perf is None or perf.empty:
        return []
    p = perf[perf.cohort.astype(str) == "all"]
    out = []
    for ev, g in p.groupby("eval_week"):
        def v(mon, stat, key, g=g):
            x = g[(g.monitor == mon) & (g.statistic == stat) & (g.key == key)].value
            return _r(x.iloc[0]) if len(x) else None
        a = alerts[(alerts.week == ev) & (alerts.level == "alert")]
        out.append({"eval_week": int(ev),
                    "m7_all": {s: v("M7", s, "all") for s in ("observed", "expected", "oe", "oe_lower")},
                    "m7_working": {s: v("M7", s, "income_type=Working") for s in ("observed", "expected", "oe_lower")},
                    "m7_alert_keys": sorted(a[a.monitor == "M7"].key),
                    "m8_band": {s: v("M8", s, "band") for s in ("files", "e_hat", "e_lower", "e_upper", "f_hat")},
                    "m8_alert": bool((a.monitor == "M8").any())})
    return out


ROW6_REPS, ROW6_SEED = 2000, 6


def row6_context(folder: Path, reps: int = ROW6_REPS, seed: int = ROW6_SEED) -> dict:
    """`docs/39` finding 9, report only: the sampling spread of D187 #6's numbers for a 26-week half-B scenario. A
    bootstrap over the applicants of the scenario's log (each applicant with all its rows, as the weeks reuse them):
    the true age ratio among repayers, the estimated one, and their difference, against the 0.01 tolerance."""
    import sqlite3

    import numpy as np
    c = sqlite3.connect(f"file:{Path(folder) / 'decisions.sqlite'}?mode=ro", uri=True)
    try:
        d = pd.read_sql("SELECT decision_id, applicant_id, pd, decision, age_band FROM decisions", c).set_index(
            "decision_id")
    finally:
        c.close()
    d = d[d.age_band.notna().to_numpy()]
    y = pd.read_parquet(Path(folder) / "targets.parquet")["target"].reindex(d.index).to_numpy()
    a = (d.decision != "decline").to_numpy(dtype="float64")
    rep, w1 = (y == 0).astype("float64"), 1.0 - d["pd"].to_numpy(dtype="float64")
    bands = sorted(set(d.age_band))
    b = pd.Categorical(d.age_band, categories=bands).codes
    u, inv = np.unique(d.applicant_id.to_numpy(), return_inverse=True)
    k = len(bands)
    X = np.zeros((len(u), 4 * k))
    for j, v in enumerate((a * rep, rep, a * w1, w1)):
        np.add.at(X, (inv, j * k + b), v)
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(reps):
        S = np.bincount(rng.integers(0, len(u), len(u)), minlength=len(u)).astype("float64") @ X
        t, e = S[:k] / S[k:2 * k], S[2 * k:3 * k] / S[3 * k:]
        out.append((t.min() / t.max(), e.min() / e.max()))
    o = np.asarray(out)
    diff = o[:, 1] - o[:, 0]
    S = np.ones(len(u)) @ X
    t, e = S[:k] / S[k:2 * k], S[2 * k:3 * k] / S[3 * k:]
    return {"applicants": int(len(u)), "decisions": int(len(d)), "reps": reps,
            "true": _r(t.min() / t.max()), "estimated": _r(e.min() / e.max()),
            "sd_true": _r(o[:, 0].std()), "sd_estimated": _r(o[:, 1].std()), "sd_difference": _r(diff.std()),
            "difference_95": [_r(np.quantile(diff, 0.025)), _r(np.quantile(diff, 0.975))],
            "tolerance_in_sd": _r(ex.FAIRNESS_TOL / diff.std(), 2)}


def build(scenario: str, root: Path = ex.ROOT, version: str = "v1") -> dict:
    folder = Path(root) / scenario
    meta = json.loads((folder / "replay.json").read_text())
    run = ex.Run.load(folder if version == "v1" else v2_folder(folder, Path(root)), folder, with_log=True)
    weeks = int(meta["scenario"]["weeks"])
    d = run.decisions
    cfg = yaml.safe_load(VERSIONS[version].read_text())
    rejected = sum(1 for _ in open(folder / "rejected.jsonl")) if (folder / "rejected.jsonl").exists() else 0
    reviews = json.loads((folder / "reviews.json").read_text()) if (folder / "reviews.json").exists() else {}
    fair = {}
    for grp in ("age_band", "gender"):
        from credit_risk.monitor import profile as pf
        f = pf.fairness(d, run.target)[grp]
        fair[grp] = {k: _r(v["ratio"]) for k, v in f.items()}
    ep = al.episode_table(run.alerts[run.alerts.monitor.isin(ex.WEEKLY)], range(1, weeks + 1), kinds=("budget",))
    commit = meta.get("code", {}).get("commit")
    if version == "v1":
        rows, extra = ex.judge(scenario, root, commit), {}
    else:
        record = ex.judge(scenario, root, commit)
        with second_reading(Path(root)):
            rows = ex.judge(scenario, root, commit)
        extra = {"version": version, "post_hoc": True, "d187_record_summary": ex.summary(record) if record else None,
                 "comparison": compare(record, rows)}
        if any(r["row"] == 6 for r in rows):
            extra["row6_context"] = row6_context(folder)
    return extra | {"scenario": meta["scenario"], "code_commit": commit, "config_fingerprint": cfg["fingerprint"],
            "volume": {"decisions": int(len(d)), "weeks": weeks, "requests": int(d.request_id.nunique()),
                       "rejected_requests": rejected,
                       "decision_mix": {k: _r(v) for k, v in d.decision.value_counts(normalize=True).sort_index().items()},
                       "reviews": {k: {"posted": r["posted"], "declined": r["declined"]} for k, r in reviews.items()}},
            "timeline": timeline(run.alerts, weeks),
            "episodes": ep.to_dict(orient="records"),
            "evaluations": evaluations(run.perf, run.alerts),
            "fairness": fair, "d187": rows, "d187_summary": ex.summary(rows) if rows else "not judged (plumbing)"}


def _cell(t: dict) -> str:
    s = (f"{t['alert']}" if t["alert"] else "·") + (f" +{t['fixed']}f" if t["fixed"] else "")
    return s


def _second_reading_head(rep: dict) -> list[str]:
    sc = rep["scenario"]
    return [
        f"# Phase 9 scenario {sc['name']}, second reading (thresholds v2, post hoc, not a test): {sc['about']}",
        "",
        "**Post hoc, not a test (D234).** The record is `reports/monitoring_" + sc["name"] + ".md`, judged under "
        "thresholds v1 and unchanged. This second reading runs the monitors again on the same stored log, under "
        "thresholds v2 (`configs/monitoring_v2.yaml`: the three-level null, D232; M8 on matured cohorts only, D233), "
        "and judges them with the same committed rules (`monitor.expected`). S0 motivated the change, so it cannot test "
        "it: v2 was fitted on half A only, before this reading, but the decision to refit was taken after seeing the "
        "record.",
        "",
        f"Record (v1): {rep['d187_record_summary'] or 'not judged'}. Second reading (v2): {rep['d187_summary']}.",
        "",
        *[f"- {x}" for x in rep["comparison"]],
        "",
        *([] if "row6_context" not in rep else _row6_lines(rep["row6_context"])),
    ]


def _row6_lines(c: dict) -> list[str]:
    return [
        "### Row 6 in context (`docs/39`, finding 9; report only)",
        "",
        f"Sampling spread of the whole-scenario age ratios, by a bootstrap over this log's {c['applicants']:,} applicants "
        f"(each with all its rows, {c['decisions']:,} decisions with an age band; {c['reps']:,} replicates). Thresholds "
        "play no part, so this is the same under v1 and v2.",
        "",
        "| Measure | Value | Bootstrap SD |",
        "| --- | --- | --- |",
        f"| True age ratio among repayers | {c['true']:.4f} | {c['sd_true']:.4f} |",
        f"| Estimated age ratio among repayers (D182) | {c['estimated']:.4f} | {c['sd_estimated']:.4f} |",
        f"| Estimated minus true | {c['estimated'] - c['true']:+.4f} | {c['sd_difference']:.4f} (95%: "
        f"{c['difference_95'][0]:+.4f} to {c['difference_95'][1]:+.4f}) |",
        "",
        f"D187 #6's tolerance of {ex.FAIRNESS_TOL} is {c['tolerance_in_sd']:.2f} standard deviations of the difference "
        "for a scenario of this size.",
        "",
    ]


def markdown(rep: dict) -> str:
    sc = rep["scenario"]
    v = rep["volume"]
    mark = MARK
    lines = [] if rep.get("version") is None else _second_reading_head(rep)
    h = "##" if rep.get("version") is None else "###"
    lines += [
        f"# Phase 9 scenario {sc['name']}: {sc['about']}" if rep.get("version") is None else
        "## The second reading in full",
        "",
        "*The weeks are simulated: the Home Credit data has no dates, so a week is 2,000 applications drawn as the "
        "scenario says, and outcomes arrive on an assumed schedule (D177, D178; C1). Generated by `make monitor-report` "
        "(`credit_risk.monitor.report`) from the stored log and monitor outputs; regenerated by `make check-reports`. "
        "Do not edit by hand.*",
        "",
        f"Settings: source {sc['source']}, seed {sc['seed']}, {sc['weeks']} weeks of {sc['per_week']:,} "
        f"({sc['singles']} one per request), hooks `{sc['select']}` / `{sc['transform_records']}` / "
        f"`{sc['transform_outcomes']}`" + (f", parameters {sc['params']}" if sc.get("params") else "") + ". "
        f"Run from commit `{rep['code_commit'] or 'not recorded'}`; frozen thresholds `{rep['config_fingerprint'][:12]}…`.",
        "",
        f"Volume: {v['decisions']:,} decisions in {v['requests']:,} requests, {v['rejected_requests']} rejected; mix "
        + ", ".join(f"{k} {x:.2%}" for k, x in v["decision_mix"].items()) + "."
        + ("" if not v["reviews"] else " Reviews: " + "; ".join(f"{k} {r['posted']} posted, {r['declined']} declined"
                                                                for k, r in v["reviews"].items()) + "."),
        "",
        f"{h} Expected results (D187): {rep['d187_summary']}",
        "",
    ]
    if rep["d187"]:
        lines += ["| Row | Expected | Observed | Result |", "| --- | --- | --- | --- |"]
        for r in rep["d187"]:
            obs = {k: x for k, x in r["observed"].items() if k != "parts"}
            lines.append(f"| {r['row']} ({r['scenario']}) | {r['expected']} | `{json.dumps(obs, sort_keys=True)}` | "
                         f"{mark[r['pass']]} |")
        lines += ["", "How each row was measured (fixed before any scenario ran, D221):", ""]
        lines += [f"- Row {r['row']}: {r['how']}." + (" Parts: " + ", ".join(f"{k} {mark[bool(x)]}" for k, x in
                                                                              r["observed"]["parts"].items())
                                                      if "parts" in r["observed"] else "") for r in rep["d187"]]
        lines.append("")
    lines += [f"{h} Alert timeline (weekly monitors)", "",
              "Budget alerts per monitor and week (· none; +nf fixed-rule alerts).", "",
              "| Week | " + " | ".join(ex.WEEKLY) + " |", "| --- | " + " | ".join("---" for _ in ex.WEEKLY) + " |"]
    lines += [f"| {t['week']} | " + " | ".join(_cell(t[m]) for m in ex.WEEKLY) + " |" for t in rep["timeline"]]
    sys_ep = [e for e in rep["episodes"] if e["monitor"] == "any"]
    lines += ["", f"System episodes (D192): {len(sys_ep)}" + (": " + ", ".join(
        f"weeks {e['first_week']}-{e['last_week']}" for e in sys_ep) if sys_ep else "") + ".", ""]
    if rep["evaluations"]:
        lines += [f"{h} Outcomes and reviewers at each evaluation (M7, M8)", "",
                  *([] if h == "##" else ["M8 shows — where no reviewed cohort had passed the 52-week horizon yet: "
                                          "not matured, so no estimate and no alert (D233).", ""]),
                  "| Eval week | M7 O / E | O/E (lower) | Working O/E lower | M7 alerts | M8 band files | ê [95%] | f̂ | "
                  "M8 alert |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for e in rep["evaluations"]:
            m, w, b = e["m7_all"], e["m7_working"], e["m8_band"]
            fmt = (lambda x, k=3: "—" if x is None else f"{x:.{k}f}")  # noqa: E731
            lines.append(f"| {e['eval_week']} | {fmt(m['observed'], 0)} / {fmt(m['expected'], 1)} | {fmt(m['oe'])} "
                         f"({fmt(m['oe_lower'])}) | {fmt(w['oe_lower'])} | {', '.join(e['m7_alert_keys']) or '—'} | "
                         f"{fmt(b['files'], 0)} | {fmt(b['e_hat'])} [{fmt(b['e_lower'])}, {fmt(b['e_upper'])}] | "
                         f"{fmt(b['f_hat'])} | {'yes' if e['m8_alert'] else '—'} |")
        lines.append("")
    lines += [f"{h} Fairness over the whole scenario (D182)", "",
              "| Group | Plain ratio | Estimated among repayers | True among repayers |", "| --- | --- | --- | --- |"]
    for g, f in rep["fairness"].items():
        lines.append(f"| {g.replace('_', ' ')} | {f['plain']} | {f['estimated']} | {f.get('true', '—')} |")
    lines.append("")
    return "\n".join(lines)


def write(rep: dict, out: Path = REPORTS) -> Path:
    out = Path(out)
    name = rep["scenario"]["name"] + ("" if rep.get("version") is None else f"_{rep['version']}")
    (out / f"monitoring_{name}.md").write_text(markdown(rep))
    (out / f"monitoring_{name}.json").write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + "\n")
    return out / f"monitoring_{name}.md"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scenario")
    ap.add_argument("--root", type=Path, default=ex.ROOT)
    ap.add_argument("--reports", type=Path, default=REPORTS)
    ap.add_argument("--version", choices=sorted(VERSIONS), default="v1",
                    help="v1: the record; v2: the second reading (D234), written beside it")
    a = ap.parse_args(argv)
    rep = build(a.scenario, a.root, a.version)
    p = write(rep, a.reports)
    print(f"{p}: D187 {rep['d187_summary']}", file=sys.stderr)


if __name__ == "__main__":
    main()
