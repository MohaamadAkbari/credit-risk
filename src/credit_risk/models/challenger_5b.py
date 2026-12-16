"""Phase 10 step 5b (ADR 0015 D285, D289, D290; brief D335–D337): the challenger read on validation, once.

    read     `make challenger-5b`. Refuses unless the tree is clean, configs/challenger.yaml is in HEAD's history, and
             the policy stage reproduces the committed fingerprint. Then reads the challenger's stored validation PDs,
             computes its SHAP values on validation (the Mac, D104) and measures both systems with Phase 7's
             `confirm.measure`. The first run stores the results with the commit and machine
             (data/models/phase10/step5/challenger_5b.json) and writes reports/challenger_5b.*; every later run must
             reproduce them exactly, or exits 1 and replaces nothing
    report   reports/challenger_5b.* again (`make check-reports`). Refuses until `read` has stored results, so a
             report can never be the first read; recomputes and requires the stored results back exactly

Rows (pre-registered, ADR 0015 D289; point estimates decide, intervals reported, D124):
    R5.1  the challenger's O/E in (0.14, 0.18] on validation, beside the champion's 1.161 [1.068, 1.254] (D330, D333);
          reported, not judged; the other bands reported too
    R5.2  every D119 gate for the challenger under its committed policy (D284)
    R5.3  paired on validation, challenger minus champion, each under its own committed policy: profit (Phase 7's
          `paired_difference`, the challenger's profit over the champion's, minus 1, as D118) >= 0 and the age ratio
          among repayers >= 0
D290's conditions 1 (R5.2) and 2 (R5.3) are judged here; condition 3 (a test within the owner's horizon) is step 8's.
R5.2 and R5.3 re-read the fold D118 already read: they can show the challenger is not worse, not that it is better.
The test fold is never read. Nothing is registered (D337).
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml

from credit_risk.models import challenger as ch
from credit_risk.models import retrain as rn

STORED = ch.OUT / "challenger_5b.json"
REPORTS = Path("reports")
CHAMPION_BAND = (1.161, [1.068, 1.254])          # D330: the champion's (0.14, 0.18] on validation


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def guard(git=_git, committed: Path = ch.COMMITTED) -> str:
    """D335: the one read runs only from a clean, committed tree whose challenger policy reproduces. Returns HEAD."""
    if git("status", "--porcelain"):
        raise SystemExit("the tree has uncommitted changes: commit first, then read the challenger (D335)")
    if not git("log", "-1", "--format=%H", "--", str(committed)):
        raise SystemExit(f"{committed} is not in HEAD's history: step 5a's commitment is missing (D335)")
    res = ch.commit(committed=committed, write=False)
    if res["status"] != "reproduces":
        raise SystemExit(f"the challenger's policy does not reproduce the committed one: {res['status']} (D335)")
    return git("rev-parse", "HEAD")


def systems(cid: str = "xgb_C", pol: dict | None = None, out: Path = ch.OUT):
    """Both systems measured on validation: the candidate under `pol` (the committed challenger by default) and the
    frozen champion. Tests pass the champion itself as the candidate, so they never read the challenger."""
    from credit_risk.models.tune_boost import load_pickle
    pol = pol or yaml.safe_load(ch.COMMITTED.read_text())["challenger_policy"]
    if pol["model"] != cid:
        raise SystemExit(f"the policy is for {pol['model']}, not {cid}")
    cfg = {**rn.load_config(ch.CONFIG), "candidate": cid}
    cfg7 = yaml.safe_load(rn.P7.read_text())
    e = rn.economics(cfg7)
    rec_path = ch.P6 / f"{cid}.pkl"
    rec = load_pickle(rec_path)
    where = out / f"{cid}_validation"                 # the candidate's validation SHAP cache, named after its record
    where.mkdir(parents=True, exist_ok=True)
    d, block, dec = rn.measure_validation(rec, pol, cfg, cfg7, e, where, lambda *a: True, rn.sha256_file(rec_path))
    d0, block0, dec0, _ = ch.champion_validation()
    if not (np.array_equal(d.ids, d0.ids) and np.array_equal(d.y, d0.y)):
        raise SystemExit("the two systems' validation rows differ: no paired comparison")
    return (d, block, dec), (d0, block0, dec0), cfg7, pol


def _side(block: dict) -> dict:
    s = block["summary"]
    return {"declined": s["declined"], "reviewed": s["reviewed"], "lift": s["lift"],
            "default_auto_approved": s["default_auto_approved"], "thin_approval_ratio": s["thin_approval_ratio"],
            "gender_ratio": s["gender"]["repayer_ratio"], "age_ratio": s["age_band"]["repayer_ratio"]}


def disagreement(code_ch, code_cm) -> dict:
    """How many applicants the two systems route differently (a validation preview of step 6's shadow share)."""
    from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW
    names = {APPROVE: "approve", REVIEW: "review", DECLINE: "decline"}
    code_ch, code_cm = np.asarray(code_ch), np.asarray(code_cm)
    table = {f"{names[a]}->{names[b]}": int(((code_cm == a) & (code_ch == b)).sum())
             for a in names for b in names if a != b}
    n = int((code_ch != code_cm).sum())
    return {"applicants": int(len(code_ch)), "differ": n, "share": n / len(code_ch), "champion_to_challenger": table}


def build(cid: str = "xgb_C", pol: dict | None = None, out: Path = ch.OUT) -> dict:
    from credit_risk.policy import experiments as ex
    from credit_risk.policy import metrics as mt
    (d, block, dec), (d0, block0, dec0), cfg7, pol = systems(cid, pol, out)
    reps, seed = cfg7["bootstrap"]["reps"], cfg7["bootstrap"]["seed"]
    a, b = (dec["profit"], dec["approval"]), (dec0["profit"], dec0["approval"])
    g = ex.groups(d)
    side, side0 = _side(block), _side(block0)
    profit = {"point": float(a[0].sum() / b[0].sum() - 1), "ci": mt.paired_difference(a, b, d.y, reps, seed),
              "lift_points": side["lift"] - side0["lift"]}
    age = {"point": side["age_ratio"] - side0["age_ratio"],
           "ci": mt.paired_difference(a, b, d.y, reps, seed, what="age", age_band=g["age_band"])}
    passed = all(v in (True, "pass", "fallback") for v in block["gates"].values())
    r51 = [ch.oe(d.p, d.y, lo, hi) for lo, hi in ch.BANDS]
    return {
        "candidate": cid, "policy_fingerprint": pol["fingerprint"],
        "R5.1": {"challenger": r51, "champion_014_018": {"oe": CHAMPION_BAND[0], "ci": CHAMPION_BAND[1]},
                 "champion_014_018_recomputed": ch.oe(d0.p, d0.y, 0.14, 0.18)},
        "R5.2": {"gates": block["gates"], "passed": passed,
                 "failed": sorted(k for k, v in block["gates"].items() if v not in (True, "pass", "fallback")),
                 "age_ratio_080_reported": side["age_ratio"] >= 0.80},
        "R5.3": {"profit": profit, "age": age, "passed": profit["point"] >= 0 and age["point"] >= 0},
        "systems": {"challenger": side, "champion": side0},
        "ci": {"challenger": block["ci"], "champion": block0["ci"]},
        "disagreement": disagreement(dec["code"], dec0["code"]),
        "d290": {"1_r52": passed, "2_r53": profit["point"] >= 0 and age["point"] >= 0,
                 "3_design_within_horizon": "step 8"},
    }


def canonical(s: dict) -> str:
    return json.dumps(s, sort_keys=True, default=rn._dump)


def read(git=_git) -> dict:
    head = guard(git)
    s = build()
    if STORED.exists():
        stored = json.loads(STORED.read_text())
        if canonical(stored["results"]) != canonical(json.loads(canonical(s))):
            raise SystemExit("the reading does not reproduce the stored one; nothing replaced (D335)")
        print(f"reproduces the reading of {stored['commit'][:8]} on {stored['machine']}", file=sys.stderr)
        return stored
    rec = {"commit": head, "machine": f"{platform.system()} {platform.machine()}", "results": json.loads(canonical(s))}
    STORED.parent.mkdir(parents=True, exist_ok=True)
    STORED.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    write_report(rec)
    return rec


def report(reports: Path = REPORTS) -> dict:
    if not STORED.exists():
        raise SystemExit("step 5b has not been read: `make challenger-5b` first (a report is never the first read)")
    stored = json.loads(STORED.read_text())
    if canonical(stored["results"]) != canonical(json.loads(canonical(build()))):
        raise SystemExit("the recomputed reading differs from the stored one")
    write_report(stored, reports)
    return stored


# --------------------------------------------------------------------------------------------------------- report
def _yn(v) -> str:
    return {True: "yes", False: "**no**", None: "-"}.get(v, str(v))


def _gate(v) -> str:
    """D344: every gate as pass, fallback or fail (the gate code returns booleans, and "pass"/"fallback" for age)."""
    return {True: "pass", False: "**fail**", "pass": "pass", "fallback": "fallback"}.get(v, "**fail**")


def markdown(rec: dict) -> str:
    s = rec["results"]
    r1, r2, r3, sy, dg, d290 = s["R5.1"], s["R5.2"], s["R5.3"], s["systems"], s["disagreement"], s["d290"]
    L = ["# Phase 10 step 5b: the challenger on validation (ADR 0015 D285, D289, D290)", "",
         f"Read once at commit `{rec['commit'][:8]}` on {rec['machine']}; regenerate with `make check-reports "
         "ARGS=challenger_5b` (it must reproduce the stored reading exactly). XGBoost C under its committed policy "
         f"`{s['policy_fingerprint'][:8]}` against the frozen champion `a524b440`.", "",
         "**What this can show (D285):** R5.2 and R5.3 re-read the validation fold that D118 already read. They can "
         "show the challenger is not worse than the champion, not that it is better.", "",
         "| Row | Pre-registered | Result |", "|---|---|---|",
         f"| R5.1 | the challenger's O/E in (0.14, 0.18] beside the champion's 1.161 (reported, not judged) | "
         f"{r1['challenger'][1]['oe']:.3f} [{r1['challenger'][1]['ci'][0]:.3f}, {r1['challenger'][1]['ci'][1]:.3f}] |",
         f"| R5.2 | every D284 gate on validation (null 0.9999) | {'pass' if r2['passed'] else 'fail: ' + ', '.join(r2['failed'])} |",
         f"| R5.3 | profit difference >= 0 and age ratio difference >= 0, paired (null 0.988 and 0.991) | "
         f"{'pass' if r3['passed'] else 'fail'}: profit {r3['profit']['point']:+.2%} "
         f"[{r3['profit']['ci'][0]:+.2%}, {r3['profit']['ci'][1]:+.2%}], age {r3['age']['point']:+.4f} "
         f"[{r3['age']['ci'][0]:+.4f}, {r3['age']['ci'][1]:+.4f}] |", "",
         f"**D290:** condition 1 (R5.2) {_yn(d290['1_r52'])}; condition 2 (both R5.3 point estimates >= 0) "
         f"{_yn(d290['2_r53'])}; condition 3 (a test design within the owner's horizon) is judged in step 8.", "",
         "## The two systems on validation", "",
         "Each under its own committed policy, set out of fold, so the decline and review rates need not match.", "",
         "| Measure | Challenger | Champion |", "|---|---|---|"]
    rows = [("Declined", "declined", "{:.2%}"), ("Reviewed", "reviewed", "{:.2%}"), ("Lift over approving everyone",
            "lift", "{:+.2%}"), ("Default among auto-approved", "default_auto_approved", "{:.2%}"),
            ("Thin-file approval ratio", "thin_approval_ratio", "{:.4f}"), ("Gender ratio among repayers",
            "gender_ratio", "{:.4f}"), ("Age ratio among repayers", "age_ratio", "{:.4f}")]
    L += [f"| {n} | {f.format(sy['challenger'][k])} | {f.format(sy['champion'][k])} |" for n, k, f in rows]
    L += ["", f"Lift difference: {r3['profit']['lift_points']:+.2%} points of approve-all profit. The challenger's age "
          f"ratio is at least 0.80: {_yn(r2['age_ratio_080_reported'])} (reported, not a gate; null 0.917).", "",
          "## R5.2: the gates", "", "| Gate | Challenger |", "|---|---|"]
    L += [f"| {k} | {_gate(v)} |" for k, v in sorted(r2["gates"].items())]
    L += ["", "## R5.1: observed over expected defaults by PD band", "",
          "| PD band | Files | O/E [95%] |", "|---|---|---|"]
    L += [f"| ({r['band'][0]:.2f}, {r['band'][1]:.2f}] | {r['files']:,} | {r['oe']:.3f} [{r['ci'][0]:.3f}, "
          f"{r['ci'][1]:.3f}] |" for r in r1["challenger"]]
    c = r1["champion_014_018_recomputed"]
    L += ["", f"The champion's (0.14, 0.18], recomputed: {c['oe']:.3f} [{c['ci'][0]:.3f}, {c['ci'][1]:.3f}] on "
          f"{c['files']:,} files (D330's 1.161).", "",
          "## Where the two systems decide differently (a validation preview of step 6)", "",
          f"{dg['differ']:,} of {dg['applicants']:,} applicants ({dg['share']:.2%}) are routed differently.", "",
          "| Champion -> challenger | Applicants |", "|---|---|"]
    L += [f"| {k} | {v:,} |" for k, v in dg["champion_to_challenger"].items()]
    L += [""]
    return "\n".join(L)


def write_report(rec: dict, reports: Path = REPORTS) -> None:
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "challenger_5b.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    (reports / "challenger_5b.md").write_text(markdown(rec))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("read")
    r = sub.add_parser("report")
    r.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    rec = read() if a.cmd == "read" else report(a.reports)
    s = rec["results"]
    print(f"R5.2 {'pass' if s['R5.2']['passed'] else 'fail'}; R5.3 {'pass' if s['R5.3']['passed'] else 'fail'}; "
          f"D290 conditions 1-2: {s['d290']['1_r52'] and s['d290']['2_r53']}", file=sys.stderr)


if __name__ == "__main__":
    main()
