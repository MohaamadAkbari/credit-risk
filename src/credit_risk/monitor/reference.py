"""`make monitor-reference`: the reference profile from validation half A, built from the log the service writes
(ADR 0014, step 2; D176, D179, D180, D182, D183).

    score    half A through the API (in-process test client, 100 applicants per request, request ids
             `p9/reference/000/<seq>`, the audit block from the audit table), into a SQLite log and, with
             CREDIT_RISK_JSON_LOG=1, the JSON lines the service writes to standard output (sent to a file here).
             Resumable: applicants already in the log are skipped.
    profile  both log forms read with `credit_risk.monitor.log` and compared (they must be identical, D179); the
             logged inputs re-scored with the bundle (they must give the logged PD and decision: the log is enough to
             explain every decision, D147); PSI bins from the training fold, reference proportions from half A's log,
             the PD deciles, decision and reason mix, the D182 fairness measures, the D183 calibration factor per review
             route, and the 20 features with the largest mean |SHAP| (D180).

Outputs:
    data/models/phase9/reference/decisions.sqlite, decisions.jsonl   the half-A log (not committed)
    configs/monitoring_reference.json                                the profile (committed; step 4 fingerprints it)
    reports/monitoring_reference.md / .json                          checks and summary (in `make check-reports`)

If scoring is interrupted between a decision's SQLite write and its JSON line, the two forms differ and resuming
does not repair them; the profile's forms gate then fails. Delete both files in data/models/phase9/reference/ and run
again (about 3 minutes).

Half A's outcomes are joined offline from the split, as the simulated outcomes of Phase 9 are: the service never sees
them. The test fold is not read (D176).

Usage: python -m credit_risk.monitor.reference [--only score|profile] [--time-budget SECONDS]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import log as mlog
from credit_risk.monitor import profile as pf
from credit_risk.monitor.halves import MANIFEST as HALVES_MANIFEST
from credit_risk.monitor.halves import load_halves
from credit_risk.paths import INTERIM, PROCESSED

LOG_DIR = Path("data/models/phase9/reference")
SQLITE, JSONL = LOG_DIR / "decisions.sqlite", LOG_DIR / "decisions.jsonl"
PROFILE = Path("configs/monitoring_reference.json")
REPORTS = Path("reports")
SETTINGS = Path("configs/serving.yaml")
SCENARIO, PER_REQUEST, CHUNK, TOP = "reference", 100, 1000, 20
GENDERS = ("F", "M")


def _err(*a) -> None:
    print(*a, file=sys.stderr, flush=True)


def audit_blocks(ids) -> dict[int, dict]:
    """The audit block of each applicant (D137): gender F or M (else null) and age band, from the audit table."""
    au = pd.read_parquet(PROCESSED / "audit.parquet")
    if "SK_ID_CURR" in au.columns:
        au = au.set_index("SK_ID_CURR")
    au = au.loc[list(ids)]
    return {int(i): {"gender": g if g in GENDERS else None, "age_band": b}
            for i, g, b in zip(au.index, au["GENDER"], au["AGE_BAND"], strict=True)}


def done_applicants(path: Path = SQLITE) -> tuple[set[int], int]:
    """Applicants already logged by this command, and the number of its requests so far."""
    if not path.exists():
        return set(), 0
    import sqlite3
    c = sqlite3.connect(path, timeout=30)
    try:
        rows = c.execute("SELECT applicant_id, request_id FROM decisions WHERE request_id LIKE ?",
                         (f"p9/{SCENARIO}/%",)).fetchall()
    finally:
        c.close()
    return {int(a) for a, _ in rows}, len({q for _, q in rows})


def score(halves: pd.DataFrame, settings: Path = SETTINGS, time_budget: float = 0) -> bool:
    """Half A through the API into the log. Returns True when every half-A applicant is logged."""
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    from credit_risk.serve.records import read_interim
    from credit_risk.serve.schema import from_tables

    ids = sorted(int(i) for i in halves.index[halves.half == "A"])
    done, seq = done_applicants()
    todo = [i for i in ids if i not in done]
    if not todo:
        return True
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["CREDIT_RISK_JSON_LOG"] = "1"                    # D165: the service writes JSON lines to stdout
    client = TestClient(create_app(settings, auth=False, log_path=SQLITE))
    schema = client.app.state.scorer.bundle.schema
    audit = audit_blocks(todo)
    t_end = time.time() + time_budget if time_budget else float("inf")
    t0, n = time.time(), 0
    sys.stdout.flush()
    fh = open(JSONL, "ab")
    saved = os.dup(1)
    os.dup2(fh.fileno(), 1)                                     # the service's standard output -> decisions.jsonl
    try:
        for k in range(0, len(todo), CHUNK):
            chunk = todo[k:k + CHUNK]
            objs = from_tables(read_interim(INTERIM, chunk, schema), chunk)
            for j in range(0, len(chunk), PER_REQUEST):
                apps = [{**o, "audit": audit[i]} for o, i in zip(objs[j:j + PER_REQUEST], chunk[j:j + PER_REQUEST],
                                                                 strict=True)]
                resp = client.post("/score", json={"request_id": f"p9/{SCENARIO}/000/{seq:06d}", "applicants": apps})
                if resp.status_code != 200:
                    raise SystemExit(f"HTTP {resp.status_code} for request {seq}: {resp.text[:300]}")
                seq += 1
                n += len(apps)
            _err(f"  {len(done) + n:,} of {len(ids):,} half-A applicants logged ({n / (time.time() - t0):.0f}/s)")
            if time.time() > t_end:
                _err("time budget used; run again to continue")
                return False
    finally:
        os.dup2(saved, 1)
        os.close(saved)
        fh.close()
    return True


# --------------------------------------------------------------------------------------------------------- profile
def training_features(names: list[str]) -> pd.DataFrame:
    from credit_risk.data.split import load_split
    from credit_risk.features.build import load_stage
    split = load_split()
    F = load_stage("C")
    return F.loc[F.index.isin(split.index[split.fold == "train"]), names]


def rescore(L: mlog.Log, names: list[str]) -> dict:
    """The logged inputs through the bundle again: PD, decision and reasons must equal the logged ones (D147)."""
    from credit_risk.serve import bundle as bd
    from credit_risk.serve.scorer import Scorer
    sc = Scorer(bd.load(), threads=-1)
    F = L.features[names]
    p, shap = sc.predict(F)
    out = sc.decide(p, shap, F, F["AMT_CREDIT"].to_numpy(dtype="float64"))
    d = L.decisions
    groups_same = [tuple(a) == tuple(b) for a, b in zip(out["reason_groups"], d["reason_groups"], strict=True)]
    imp = shap[names].abs().mean()
    return {"pd_max_diff": float(np.abs(p - d["pd"].to_numpy()).max()),
            "decisions_identical": int((out["decision"].to_numpy() == d["decision"].to_numpy()).sum()),
            "reasons_identical": int(sum(groups_same)), "n": int(len(d)), "importance": imp}


def build(halves: pd.DataFrame, sqlite: Path = SQLITE, jsonl: Path = JSONL) -> tuple[dict, dict]:
    """(profile, checks) from the two forms of the half-A log."""
    names, cats = mlog.feature_spec()
    L = mlog.read(sqlite, (names, cats))
    J = mlog.read(jsonl, (names, cats))
    form_diffs = mlog.same(L, J)
    wk = mlog.replay_weeks(L.decisions)
    if set(wk.scenario) != {SCENARIO}:
        raise ValueError(f"{sqlite} holds scenarios {sorted(set(wk.scenario))}, expected only {SCENARIO!r}")
    d = L.decisions
    a_ids = set(int(i) for i in halves.index[halves.half == "A"])
    logged = d["applicant_id"]
    checks = {"decisions_sqlite": int(len(d)), "decisions_jsonl": int(len(J.decisions)),
              "forms_identical": not form_diffs, "form_differences": form_diffs[:10],
              "applicants_in_half_a": len(a_ids), "applicants_logged": int(logged.nunique()),
              "logged_once_each": bool(logged.is_unique), "only_half_a": bool(set(logged) <= a_ids),
              "all_of_half_a": bool(a_ids <= set(logged)), "model_version": L.model_version,
              "reviews": int(len(L.reviews))}
    rs = rescore(L, names)
    imp = rs.pop("importance")
    checks["rescored"] = {k: (pf.r(v) if isinstance(v, float) else v) for k, v in rs.items()}
    target = halves["TARGET"]
    tgt = pd.Series(target.loc[logged.to_numpy()].to_numpy(), index=d.index)
    spec = pf.bin_spec(training_features(names), cats)
    feats = pf.feature_profile(L.features[names], spec)
    ranked = sorted(names, key=lambda f: (-pf.r(imp[f]), f))
    pdv = d["pd"].to_numpy()
    edges = pf.pd_edges(pdv)
    pd_bins = np.searchsorted(np.asarray(edges), pdv, side="left")
    halves_sha = hashlib.sha256(Path(HALVES_MANIFEST).read_bytes()).hexdigest()
    profile = {
        "about": "Phase 9 reference profile (ADR 0014, D180): validation half A through the API; regenerate with "
                 "`make monitor-reference`, never edit by hand",
        "model_version": L.model_version, "halves_manifest_sha256": halves_sha, "applicants": int(len(d)),
        "alerted_features": ranked[:TOP],
        "importance_mean_abs_shap": {f: pf.r(imp[f]) for f in ranked},
        "pd": {"edges": edges, "ref": pf.proportions(pd_bins, len(edges) + 1), "mean": pf.r(pdv.mean())},
        "decisions": pf.shares(d["decision"], ["approve", "review", "decline"]),
        "routes": pf.shares(d["route"], ["below_cutoff", "band", "missing_bureau_history", "above_cutoff"]),
        "top_reason_among_declines": pf.top_reason_shares(d),
        "out_of_contract_share": pf.r((d["out_of_contract"] > 0).mean()),
        "reasonless_decisions": int(d["no_shown_reason"].sum()),
        "fairness": pf.fairness(d, tgt),
        "review_calibration": pf.review_calibration(d, tgt),
        "calibration": {"mean_pd": pf.r(pdv.mean()), "default_rate": pf.r(tgt.mean()),
                        "observed_over_expected": pf.r(tgt.sum() / pdv.sum())},
        "features": feats,
    }
    return profile, checks


def profile_text(profile: dict) -> str:
    return json.dumps(profile, indent=1) + "\n"


def write_report(profile: dict, checks: dict, sha: str, halves_manifest: dict, out: Path = REPORTS) -> None:
    rs = checks["rescored"]
    gates = {"forms_identical": checks["forms_identical"],
             "half_a_logged_once_each": checks["all_of_half_a"] and checks["only_half_a"] and checks["logged_once_each"],
             "pd_reproduced": rs["pd_max_diff"] <= 1e-12,
             "decisions_reproduced": rs["decisions_identical"] == rs["n"],
             "reasons_reproduced": rs["reasons_identical"] == rs["n"],
             "no_reasonless_decision": profile["reasonless_decisions"] == 0}
    ok = lambda b: "**pass**" if b else "**FAIL**"  # noqa: E731
    fa, dec = profile["fairness"], profile["decisions"]
    hv = halves_manifest["halves"]
    lines = [
        "# Phase 9 reference profile (ADR 0014, step 2: D176, D179, D180)",
        "",
        "*Generated by `make monitor-reference` (`credit_risk.monitor.reference`) from the half-A decision log; "
        "regenerated by `make check-reports`. Validation applicants only; the test fold is not read (D176). "
        "Do not edit by hand.*",
        "",
        "## The halves (D176)",
        "",
        "| Half | Applicants | Defaults | Default rate | Use |",
        "| --- | --- | --- | --- | --- |",
        f"| A | {hv['A']['rows']:,} | {hv['A']['defaults']:,} | {hv['A']['default_rate']:.2%} | reference, thresholds |",
        f"| B | {hv['B']['rows']:,} | {hv['B']['defaults']:,} | {hv['B']['default_rate']:.2%} | scenarios |",
        "",
        "Drawn over whole persons (D49), stratified on each person's worst outcome, seed 42; locked by "
        "`configs/monitor_halves.json`.",
        "",
        "## The log (D179, D147)",
        "",
        f"Half A sent through the API in-process, {PER_REQUEST} applicants per request. Served: `{checks['model_version']}`.",
        "",
        "| Check | Result | Gate |",
        "| --- | --- | --- |",
        f"| SQLite and JSON lines read identically | {checks['decisions_sqlite']:,} and {checks['decisions_jsonl']:,} "
        f"decisions; differences: {len(checks['form_differences'])} | {ok(gates['forms_identical'])} |",
        f"| Every half-A applicant logged once, nothing else | {checks['applicants_logged']:,} of "
        f"{checks['applicants_in_half_a']:,} | {ok(gates['half_a_logged_once_each'])} |",
        f"| Logged inputs re-scored: PD | largest difference {pf.diff_text(rs['pd_max_diff'])} | {ok(gates['pd_reproduced'])} "
        "(≤ 1e-12) |",
        f"| Logged inputs re-scored: decision | {rs['decisions_identical']:,} of {rs['n']:,} identical | "
        f"{ok(gates['decisions_reproduced'])} |",
        f"| Logged inputs re-scored: reason groups | {rs['reasons_identical']:,} of {rs['n']:,} identical | "
        f"{ok(gates['reasons_reproduced'])} |",
        f"| Declines and reviews with no shown reason (D159) | {profile['reasonless_decisions']} | "
        f"{ok(gates['no_reasonless_decision'])} |",
        "",
        f"**All pass: {'yes' if all(gates.values()) else 'NO'}.**",
        "",
        "## Reference",
        "",
        f"Decisions: approve {dec['approve']:.2%}, review {dec['review']:.2%}, decline {dec['decline']:.2%}. "
        f"Mean PD {profile['calibration']['mean_pd']:.2%} against an observed default rate "
        f"{profile['calibration']['default_rate']:.2%} (observed / expected "
        f"{profile['calibration']['observed_over_expected']:.3f}). Applicants with an out-of-contract value: "
        f"{profile['out_of_contract_share']:.2%}.",
        "",
        "Fairness (D182; approval = not declined at scoring; ratio = lowest group over highest):",
        "",
        "| Group | Plain ratio | Estimated ratio among repayers | True ratio among repayers | Estimate − true |",
        "| --- | --- | --- | --- | --- |",
        *[f"| {g.replace('_', ' ')} | {fa[g]['plain']['ratio']:.4f} | {fa[g]['estimated']['ratio']:.4f} | "
          f"{fa[g]['true']['ratio']:.4f} | {fa[g]['estimated']['ratio'] - fa[g]['true']['ratio']:+.4f} |"
          for g in ("gender", "age_band")],
        "",
        "Review routes and the calibration factor *c* = observed defaults / Σ PD (D183):",
        "",
        "| Route | Files | Observed defaults | Σ PD | c |",
        "| --- | --- | --- | --- | --- |",
        *[f"| {k} | {v['files']:,} | {v['observed_defaults']:,} | {v['sum_pd']:.1f} | {v['c']:.3f} |"
          for k, v in profile["review_calibration"].items()],
        "",
        f"## The {TOP} alerted features (M3; mean |SHAP| of the served model on half A, D180)",
        "",
        "| # | Feature | Mean \\|SHAP\\| | Missing in half A | Bins |",
        "| --- | --- | --- | --- | --- |",
        *[f"| {k + 1} | `{f}` | {profile['importance_mean_abs_shap'][f]:.4f} | "
          f"{profile['features'][f]['missing']:.2%} | {len(profile['features'][f]['ref'])} |"
          for k, f in enumerate(profile["alerted_features"])],
        "",
        f"Profile: `{PROFILE}`, SHA-256 `{sha}`.",
        "",
    ]
    out = Path(out)
    (out / "monitoring_reference.md").write_text("\n".join(lines))
    s = {"gates": gates, "checks": checks, "profile_sha256": sha, "halves": halves_manifest["halves"],
         "summary": {k: profile[k] for k in ("decisions", "routes", "calibration", "fairness", "review_calibration",
                                             "alerted_features", "out_of_contract_share", "reasonless_decisions")}}
    (out / "monitoring_reference.json").write_text(json.dumps(s, indent=1) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", choices=["score", "profile"], default=None)
    ap.add_argument("--time-budget", default=0, type=float, help="score: stop after this many seconds (resumable)")
    ap.add_argument("--reports", default=REPORTS, type=Path)
    ap.add_argument("--no-config", action="store_true", help="profile: do not write configs/ (make check-reports)")
    a = ap.parse_args(argv)
    halves = load_halves()
    if a.only in (None, "score"):
        complete = score(halves, time_budget=a.time_budget)
        if not complete:
            return
    if a.only in (None, "profile"):
        profile, checks = build(halves)
        text = profile_text(profile)
        sha = hashlib.sha256(text.encode()).hexdigest()
        if not a.no_config:
            PROFILE.write_text(text)
        write_report(profile, checks, sha, json.loads(Path(HALVES_MANIFEST).read_text()), a.reports)
        g = json.loads((Path(a.reports) / "monitoring_reference.json").read_text())["gates"]
        _err(f"{a.reports}/monitoring_reference.md: all pass = {all(g.values())}", {k: v for k, v in g.items() if not v})


if __name__ == "__main__":
    main()
