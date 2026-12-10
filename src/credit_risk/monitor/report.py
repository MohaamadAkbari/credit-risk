"""`make monitor-report SCENARIO=<name>`: one scenario's report, rebuilt from its stored log and monitor outputs
(ADR 0014, D188, D225; step 6).

Reads data/models/phase9/<scenario>/ (the log, `replay.json`, `targets.parquet`, and what `make monitor` wrote there:
statistics, alerts, performance), plus the review variants and the slow-schedule outputs that D187's rows need
(`monitor.expected`). Writes reports/monitoring_<scenario>.md and .json. Nothing is recomputed from data/interim and
nothing is sent to the service, so the report rebuilds in seconds wherever the outputs are.

Usage: python -m credit_risk.monitor.report S0 [--root data/models/phase9] [--reports reports]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import yaml

from credit_risk.monitor import alerts as al
from credit_risk.monitor import expected as ex

REPORTS = Path("reports")
CONFIG = al.CONFIG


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


def build(scenario: str, root: Path = ex.ROOT) -> dict:
    folder = Path(root) / scenario
    meta = json.loads((folder / "replay.json").read_text())
    run = ex.Run.load(folder, with_log=True)
    weeks = int(meta["scenario"]["weeks"])
    d = run.decisions
    cfg = yaml.safe_load(CONFIG.read_text())
    rejected = sum(1 for _ in open(folder / "rejected.jsonl")) if (folder / "rejected.jsonl").exists() else 0
    reviews = json.loads((folder / "reviews.json").read_text()) if (folder / "reviews.json").exists() else {}
    fair = {}
    for grp in ("age_band", "gender"):
        from credit_risk.monitor import profile as pf
        f = pf.fairness(d, run.target)[grp]
        fair[grp] = {k: _r(v["ratio"]) for k, v in f.items()}
    ep = al.episode_table(run.alerts[run.alerts.monitor.isin(ex.WEEKLY)], range(1, weeks + 1), kinds=("budget",))
    commit = meta.get("code", {}).get("commit")
    rows = ex.judge(scenario, root, commit)
    return {"scenario": meta["scenario"], "code_commit": commit, "config_fingerprint": cfg["fingerprint"],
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


def markdown(rep: dict) -> str:
    sc = rep["scenario"]
    v = rep["volume"]
    mark = {True: "**pass**", False: "**FAIL**", None: "open"}
    lines = [
        f"# Phase 9 scenario {sc['name']}: {sc['about']}",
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
        f"## Expected results (D187): {rep['d187_summary']}",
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
    lines += ["## Alert timeline (weekly monitors)", "",
              "Budget alerts per monitor and week (· none; +nf fixed-rule alerts).", "",
              "| Week | " + " | ".join(ex.WEEKLY) + " |", "| --- | " + " | ".join("---" for _ in ex.WEEKLY) + " |"]
    lines += [f"| {t['week']} | " + " | ".join(_cell(t[m]) for m in ex.WEEKLY) + " |" for t in rep["timeline"]]
    sys_ep = [e for e in rep["episodes"] if e["monitor"] == "any"]
    lines += ["", f"System episodes (D192): {len(sys_ep)}" + (": " + ", ".join(
        f"weeks {e['first_week']}-{e['last_week']}" for e in sys_ep) if sys_ep else "") + ".", ""]
    if rep["evaluations"]:
        lines += ["## Outcomes and reviewers at each evaluation (M7, M8)", "",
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
    lines += ["## Fairness over the whole scenario (D182)", "",
              "| Group | Plain ratio | Estimated among repayers | True among repayers |", "| --- | --- | --- | --- |"]
    for g, f in rep["fairness"].items():
        lines.append(f"| {g.replace('_', ' ')} | {f['plain']} | {f['estimated']} | {f.get('true', '—')} |")
    lines.append("")
    return "\n".join(lines)


def write(rep: dict, out: Path = REPORTS) -> Path:
    out = Path(out)
    name = rep["scenario"]["name"]
    (out / f"monitoring_{name}.md").write_text(markdown(rep))
    (out / f"monitoring_{name}.json").write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + "\n")
    return out / f"monitoring_{name}.md"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("scenario")
    ap.add_argument("--root", type=Path, default=ex.ROOT)
    ap.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    rep = build(a.scenario, a.root)
    p = write(rep, a.reports)
    print(f"{p}: D187 {rep['d187_summary']}", file=sys.stderr)


if __name__ == "__main__":
    main()
