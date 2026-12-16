"""Phase 10 step 6 (ADR 0015 D286; D345, D346): the challenger scored in shadow, offline, from the decision log.

The champion decides; the service and its image are unchanged (D286). A batch job reads each logged decision's 158
model inputs (D147) and scores the challenger with them, through the service's own decision code: `ShadowScorer` is the
served `Scorer` with only its model calls replaced by XGBoost's, so `decide` (cutoff, review band, D116's bureau-led
review, reasons) is the code that decides the champion.

    package  the shadow package (D346): XGBoost C's native model (the stored UBJSON bytes), the committed challenger
             policy (configs/challenger.yaml, 1f5cf5e7), the release bundle's reason groups, features and schema, the
             training categories of the 14 categorical inputs, and a manifest of hashes with a package id. It loads
             only through `load`, which checks every hash, the id and the pinned policy, as `bundle.load` does. It is
             not registered (D323, D337)
    run      every logged decision of a log (default: the stored Phase 9 runs S0-S4, read with immutable=1, D273)
             scored twice; the two runs must be identical; the log files hashed before and after; the shadow table
             written to data/models/phase10/shadow/<run>/shadow.parquet, or, if it exists, required back exactly
    report   R6.1 and the shares -> reports/shadow.md and .json (in `make check-reports`): recomputes every table and
             requires the stored ones back; checks S0 against the challenger's stored validation PDs (D345: S0 replays
             half B with its inputs unchanged, so the shadow PDs must equal them within 1e-7, XGBoost's float32 scale)

R6.1 (pre-registered, deterministic): shadow PDs for every logged decision of S0-S4; a second run identical; the logs'
hashes unchanged. Reported, not judged: the share of decisions the two systems decide differently, by route and by
scenario, and the decisions only the challenger approves (D288: their outcomes never arrive under the champion).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.serve import bundle as bd
from credit_risk.serve.scorer import Scorer

PACKAGE = Path("data/models/phase10/shadow/package")
OUT = Path("data/models/phase10/shadow")
RECORD = Path("data/models/phase6/xgb_C.pkl")
COMMITTED = Path("configs/challenger.yaml")
P9 = Path("data/models/phase9")
SCENARIOS = ("S0", "S1", "S2", "S3", "S4")
REPORTS = Path("reports")
FILES = ("model.ubj", "policy.json", "reason_codes.yaml", "features.json", "categories.json", "schema.json")
FROM_RELEASE = ("reason_codes.yaml", "features.json", "schema.json")
S0_TOL = 1e-7


def committed_policy(path: Path = COMMITTED) -> dict:
    return yaml.safe_load(Path(path).read_text())["challenger_policy"]


def package_id(files: dict, source: str, policy: str) -> str:
    body = json.dumps({"files": files, "source_record_sha256": source, "policy_fingerprint": policy}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:12]


# -------------------------------------------------------------------------------------------------------- package
def export(out: Path = PACKAGE, record: Path = RECORD, committed: Path = COMMITTED,
           release: Path = bd.BUNDLE_DIR, categories: dict | None = None) -> dict:
    """The shadow package from the stored XGBoost C record and the committed challenger policy (D346). `categories`
    defaults to the training categories of stage C's categorical inputs."""
    from credit_risk.models.tune_boost import load_pickle
    rec = load_pickle(record)
    m = rec["model"]
    pol = committed_policy(committed)
    bd.check_policy(pol, expect=pol["fingerprint"])
    if m.lib != "xgboost" or rec["id"] != pol["model"] or m.seed != pol["seed"]:
        raise ValueError(f"{record} is not the model of the committed policy ({pol['model']}, seed {pol['seed']})")
    feats = json.loads((Path(release) / "features.json").read_text())
    if feats["features"] != list(m.features):
        raise ValueError("the challenger's features differ from the release bundle's, in name or order")
    if categories is None:
        from credit_risk.features.build import load_stage
        X = load_stage("C")[feats["categorical"]]
        categories = {c: [str(v) for v in X[c].cat.categories] for c in feats["categorical"]}
    cats = categories
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.ubj").write_bytes(m.blob)
    (out / "policy.json").write_text(json.dumps(pol, indent=1, sort_keys=True) + "\n")
    (out / "categories.json").write_text(json.dumps({"rounds": int(m.rounds), "categories": cats}, indent=1) + "\n")
    for f in FROM_RELEASE:
        shutil.copyfile(Path(release) / f, out / f)
    files = {f: bd.sha256_file(out / f) for f in FILES}
    source = bd.sha256_file(record)
    man = {"files": files, "source_record": str(record), "source_record_sha256": source,
           "policy_fingerprint": pol["fingerprint"],
           "release_bundle_id": json.loads((Path(release) / "manifest.json").read_text())["bundle_id"],
           "package_id": package_id(files, source, pol["fingerprint"]),
           "note": "offline shadow scoring only (ADR 0015 D286, D346); never served, never registered"}
    (out / "manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    return man


def load(path: Path = PACKAGE, expect: str | None = None):
    """(bundle, categories) after checking every hash, the package id and the pinned challenger policy.
    ValueError on any mismatch. `expect` defaults to the committed challenger's fingerprint."""
    from credit_risk.models.boost import BoostModel
    path = Path(path)
    man = json.loads((path / "manifest.json").read_text())
    for f in FILES:
        if bd.sha256_file(path / f) != man["files"].get(f):
            raise ValueError(f"shadow package file {f} does not match its hash in manifest.json")
    if package_id(man["files"], man["source_record_sha256"], man["policy_fingerprint"]) != man["package_id"]:
        raise ValueError("the package id does not match the manifest's contents")
    pol = json.loads((path / "policy.json").read_text())
    bd.check_policy(pol, expect=expect or committed_policy()["fingerprint"])
    if pol["fingerprint"] != man["policy_fingerprint"]:
        raise ValueError("policy.json is not the policy recorded in manifest.json")
    feats = json.loads((path / "features.json").read_text())
    cat = json.loads((path / "categories.json").read_text())
    model = BoostModel("xgboost", feats["features"], {}, cat["rounds"], pol["seed"], 0,
                       blob=(path / "model.ubj").read_bytes(), done_rounds=cat["rounds"])
    b = bd.Bundle(path, model, pol, feats["features"], feats["categorical"], feats["blocks"],
                  yaml.safe_load((path / "reason_codes.yaml").read_text()),
                  json.loads((path / "schema.json").read_text()), {**man, "bundle_id": man["package_id"]})
    return b, cat["categories"]


class ShadowScorer(Scorer):
    """The served `Scorer` with XGBoost's model calls: `decide` is the code that decides the champion."""

    def __init__(self, bundle, categories: dict):
        super().__init__(bundle, threads=-1)
        self.categories = categories

    def frame(self, F: pd.DataFrame) -> tuple[pd.DataFrame, int]:
        """The logged inputs as the challenger was trained on them: the 14 categoricals with their training categories
        (a value outside them becomes missing and is counted), numbers as float32."""
        X = F[self.bundle.features].copy()
        unknown = 0
        for c, cats in self.categories.items():
            v = X[c].astype(object)
            col = pd.Categorical(v.where(v.notna(), None), categories=cats)
            unknown += int((v.notna() & pd.isna(col)).sum())
            X[c] = col
        num = [c for c in X.columns if c not in self.categories]
        X[num] = X[num].astype("float32")
        return X, unknown

    def pd_only(self, F: pd.DataFrame) -> np.ndarray:
        return self.bundle.model.predict_proba(self.frame(F)[0])

    def predict(self, F: pd.DataFrame) -> tuple[np.ndarray, pd.DataFrame]:
        X, _ = self.frame(F)
        return self.bundle.model.predict_proba(X), self.bundle.model.contributions(X)


# ------------------------------------------------------------------------------------------------------------ run
def shadow_table(L, sc: ShadowScorer) -> tuple[pd.DataFrame, int]:
    """One row per logged decision: the champion's logged answer beside the challenger's."""
    F = L.features[sc.bundle.features]
    p, shap = sc.predict(F)
    dec = sc.decide(p, shap, F, L.decisions["amount"].to_numpy(dtype="float64"))
    d = L.decisions
    t = pd.DataFrame({"applicant_id": d["applicant_id"].to_numpy(), "request_id": d["request_id"].to_numpy(),
                      "champion_pd": d["pd"].to_numpy(), "champion_decision": d["decision"].to_numpy(),
                      "champion_route": d["route"].to_numpy(), "challenger_pd": dec["pd"].to_numpy(),
                      "challenger_decision": dec["decision"].to_numpy(), "challenger_route": dec["route"].to_numpy(),
                      "challenger_flagged": dec["flagged"].to_numpy(),
                      "challenger_reasons": ["|".join(g) for g in dec["reason_groups"]]}, index=d.index)
    t.index.name = "decision_id"
    return t, (sc.frame(F)[1] if hasattr(sc, "frame") else 0)     # the champion's own Scorer has no category map


def log_files(log: Path) -> dict:
    """Every file of the log (the database and its journal files, and the JSON-lines form beside it)."""
    log = Path(log)
    return {p.name: bd.sha256_file(p) for p in sorted(log.parent.glob("decisions.*")) if p.is_file()}


def run_log(log: Path, out: Path, sc: ShadowScorer | None = None) -> dict:
    """R6.1 for one log: two runs identical, a PD for every decision, the log unchanged; the table stored once."""
    from credit_risk.monitor import log as mlog
    sc = sc or ShadowScorer(*load())
    before = log_files(log)
    L = mlog.read(log, immutable=True)
    t1, unknown = shadow_table(L, sc)
    t2, _ = shadow_table(L, sc)
    after = log_files(log)
    out = Path(out)
    stored = out / "shadow.parquet"
    res = {"log": str(log), "decisions": int(len(L.decisions)), "applicants": int(L.decisions["applicant_id"].nunique()),
           "every_decision_scored": bool(len(t1) == len(L.decisions) and t1["challenger_pd"].notna().all()),
           "second_run_identical": bool(t1.equals(t2)), "log_unchanged": before == after, "log_sha256": before,
           "unknown_category_values": unknown, "package_id": sc.bundle.manifest["package_id"],
           "model_version": sc.version}
    if stored.exists():
        res["stored_reproduced"] = bool(pd.read_parquet(stored).equals(t1))
    else:
        out.mkdir(parents=True, exist_ok=True)
        t1.to_parquet(stored)
        res["stored_reproduced"] = True
    res["r61"] = all(res[k] for k in ("every_decision_scored", "second_run_identical", "log_unchanged",
                                      "stored_reproduced"))
    res |= shares(t1)
    return res


def shares(t: pd.DataFrame) -> dict:
    """How the two systems differ (reported, not judged): by decision, and the decisions only one system approves."""
    cm, ch = t["champion_decision"], t["challenger_decision"]
    differ = cm != ch
    cross = {f"{a}->{b}": int(((cm == a) & (ch == b)).sum())
             for a in ("approve", "review", "decline") for b in ("approve", "review", "decline") if a != b}
    return {"differ": int(differ.sum()), "share": float(differ.mean()), "champion_to_challenger": cross,
            "only_challenger_approves": int(((ch == "approve") & (cm != "approve")).sum()),
            "only_champion_approves": int(((cm == "approve") & (ch != "approve")).sum()),
            "challenger_routes": {k: int(v) for k, v in t["challenger_route"].value_counts().sort_index().items()},
            "champion_routes": {k: int(v) for k, v in t["champion_route"].value_counts().sort_index().items()}}


def s0_consistency(out: Path = OUT) -> dict:
    """D345: S0's shadow PDs against the challenger's stored validation PDs for the same applicants."""
    from credit_risk.models.tune_boost import load_pickle
    from credit_risk.policy.data import load_fold
    t = pd.read_parquet(Path(out) / "S0" / "shadow.parquet")
    v = load_fold("valid", "xgb_C", seed=42, record=load_pickle(RECORD))
    stored = pd.Series(v.p, index=v.ids.astype("int64"))
    ref = stored.reindex(t["applicant_id"].astype("int64")).to_numpy()
    diff = np.abs(t["challenger_pd"].to_numpy() - ref)
    return {"decisions": int(len(t)), "matched": int(np.isfinite(ref).sum()), "max_abs_diff": float(np.nanmax(diff)),
            "identical": int((diff == 0).sum()), "within_tolerance": bool(np.isfinite(ref).all() and diff.max() <= S0_TOL),
            "tolerance": S0_TOL}


def run_all(scenarios=SCENARIOS, out: Path = OUT) -> dict:
    sc = ShadowScorer(*load())
    return {s: run_log(P9 / s / "decisions.sqlite", Path(out) / s, sc) for s in scenarios}


# --------------------------------------------------------------------------------------------------------- report
def build(out: Path = OUT) -> dict:
    for s in SCENARIOS:
        if not (Path(out) / s / "shadow.parquet").exists():
            raise SystemExit(f"no stored shadow table for {s}: `make shadow` first")
    runs = run_all(out=out)
    return {"package": json.loads((PACKAGE / "manifest.json").read_text()), "runs": runs,
            "s0_consistency": s0_consistency(out),
            "r61": all(r["r61"] for r in runs.values())}


def _yn(v) -> str:
    return {True: "yes", False: "**no**"}.get(v, str(v))


def markdown(s: dict) -> str:
    p, runs, c = s["package"], s["runs"], s["s0_consistency"]
    L = ["# Phase 10 step 6: the challenger in shadow, from the decision log (ADR 0015 D286, D345, D346)", "",
         "The champion decides; the service is unchanged. Each logged decision's 158 inputs are scored by XGBoost C "
         f"under its committed policy `{p['policy_fingerprint'][:8]}` through the service's own decision code "
         f"(shadow package `{p['package_id']}`, from `{p['source_record']}`; reasons, features and schema from release "
         f"bundle `{p['release_bundle_id']}`). Regenerate: `make check-reports ARGS=shadow` (every table recomputed "
         "twice and required back exactly).", "",
         f"**R6.1 (deterministic): {'pass' if s['r61'] else 'FAIL'}.**", "",
         "| Run | Decisions | Applicants | Every decision scored | Second run identical | Stored table reproduced | "
         "Log files unchanged | Unknown category values |", "|---|---|---|---|---|---|---|---|"]
    for k, r in runs.items():
        L += [f"| {k} | {r['decisions']:,} | {r['applicants']:,} | {_yn(r['every_decision_scored'])} | "
              f"{_yn(r['second_run_identical'])} | {_yn(r['stored_reproduced'])} | {_yn(r['log_unchanged'])} | "
              f"{r['unknown_category_values']:,} |"]
    L += ["", f"**S0 against the challenger's stored validation PDs (D345):** {c['matched']:,} of {c['decisions']:,} "
          f"decisions matched to their applicant; largest difference {c['max_abs_diff']:.2e} (tolerance "
          f"{c['tolerance']:.0e}); {c['identical']:,} identical. Within tolerance: {_yn(c['within_tolerance'])}.", "",
          "## Where the two systems decide differently (reported, not judged)", "",
          "| Run | Decided differently | Share | Only the challenger approves | Only the champion approves |",
          "|---|---|---|---|---|"]
    for k, r in runs.items():
        L += [f"| {k} | {r['differ']:,} | {r['share']:.2%} | {r['only_challenger_approves']:,} | "
              f"{r['only_champion_approves']:,} |"]
    L += ["", "By route, champion to challenger:", "",
          "| Run | " + " | ".join(runs["S0"]["champion_to_challenger"]) + " |",
          "|---" * (1 + len(runs["S0"]["champion_to_challenger"])) + "|"]
    for k, r in runs.items():
        L += [f"| {k} | " + " | ".join(f"{v:,}" for v in r["champion_to_challenger"].values()) + " |"]
    L += ["", "S0 is the reference run (half B, nothing changed): its share is the one step 8's disagreement-only "
          "design uses (D294, D343). The decisions only the challenger approves are the ones whose outcomes never "
          "arrive while the champion decides (D288). A review's final decision depends on the reviewer, so the "
          "share counts routes, an upper bound on final decisions (D343).", ""]
    return "\n".join(L)


def write(reports: Path = REPORTS, out: Path = OUT) -> dict:
    s = build(out)
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "shadow.json").write_text(json.dumps(s, indent=1, sort_keys=True) + "\n")
    (reports / "shadow.md").write_text(markdown(s))
    return s


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("package")
    r = sub.add_parser("run")
    r.add_argument("--log", type=Path, default=None, help="one decision log (default: the stored S0-S4)")
    r.add_argument("--out", type=Path, default=None, help="where the shadow table goes (with --log)")
    rp = sub.add_parser("report")
    rp.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    if a.cmd == "package":
        man = export()
        b, _ = load()
        print(f"shadow package {man['package_id']} verified: {ShadowScorer(b, {}).version}", file=sys.stderr)
    elif a.cmd == "run":
        if a.log:
            res = {"log": run_log(a.log, a.out or OUT / "log")}
        else:
            res = run_all()
        for k, v in res.items():
            print(f"{k}: R6.1 {'pass' if v['r61'] else 'FAIL'}; {v['decisions']:,} decisions; "
                  f"{v['share']:.2%} decided differently", file=sys.stderr)
        if not all(v["r61"] for v in res.values()):
            raise SystemExit(1)
    else:
        s = write(a.reports)
        print(f"R6.1 {'pass' if s['r61'] else 'FAIL'}; S0 within {S0_TOL:.0e}: "
              f"{s['s0_consistency']['within_tolerance']}", file=sys.stderr)


if __name__ == "__main__":
    main()
