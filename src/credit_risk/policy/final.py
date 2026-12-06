"""`make policy-test`: E5, the single look at the test fold (D92; ADR 0012 D111, D119, D127; conditions of
docs/20_phase7_go_no_go.md).

    guard        a frozen policy with an intact fingerprint and unchanged economics; no earlier result; no unfinished
                 earlier attempt (F1); no uncommitted changes, so the result is tied to a commit; macOS, the
                 reference environment (F4, D104). Any failure stops before the test fold is touched
    attempt      reports/test_attempt.json is written BEFORE the test fold is read (F1): a crash afterwards leaves a
                 trace, and a rerun needs `--after-crash "<reason>"` and the attempt record committed
    test_fold    the ONLY code that reads the test fold: features, outcomes, audit columns and the seed 42 model's
                 predictions, computed now on this machine (D104)
    benchmarks   E5 (D127): approving everyone; the stage C scorecard at its own break-even with a 5% band chosen by
                 its own expected gain (no D53 rule: no SHAP groups); LightGBM C with the frozen cutoff and band
                 threshold and D53 flags from its own SHAP values. Each against the system, paired
    reading      D119's outcome table applied to the result; a gap is a significant two-sample difference (D130)
    --rehearse   the whole path on a training-fold sample the size of the test fold, with out-of-fold predictions
                 posing as test predictions; reads no test data; writes to data/models/phase7/rehearsal/

The measurement is `confirm.measure`, the same code that produced the validation result (step 6).
Outputs: reports/test_result.json and reports/test_result.md (once), or the rehearsal copies.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import platform
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import numpy as np
import yaml

P7 = Path("configs/phase7.yaml")
RESULT = Path("reports/test_result.json")
ATTEMPT = Path("reports/test_attempt.json")
REHEARSAL = Path("data/models/phase7/rehearsal")


def fingerprint(policy: dict) -> str:
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


def verify_frozen(cfg: dict, economics: dict | None = None) -> dict | None:
    """The frozen policy, after checking it was not edited (fingerprint) and that the placeholders it was tuned under
    still hold (configs/economics.yaml). None if no policy is frozen yet. SystemExit on any mismatch: a changed
    policy needs a new decision record, not an edit (D128)."""
    pol = cfg.get("frozen_policy")
    if not pol:
        return None
    body = {k: v for k, v in pol.items() if k != "fingerprint"}
    if fingerprint(body) != pol.get("fingerprint"):
        raise SystemExit("configs/phase7.yaml `frozen_policy` differs from its fingerprint: it was edited after it "
                         "was frozen (D128). Restore it, or record a new decision and refreeze")
    if economics is not None:
        diff = {k: (v, economics[k]) for k, v in pol["economics"].items() if abs(v - economics[k]) > 1e-12}
        if diff:
            raise SystemExit(f"the economics changed since the policy was frozen {diff}: refreeze under a new decision")
    if pol["model"] != cfg.get("model"):
        raise SystemExit(f"frozen policy is for {pol['model']}, the config names {cfg.get('model')}")
    return pol


def git_state() -> dict:
    def run(*a):
        return subprocess.run(["git", *a], capture_output=True, text=True).stdout.strip()
    return {"commit": run("rev-parse", "HEAD"), "dirty": bool(run("status", "--porcelain"))}


def guard(cfg: dict, result: Path = RESULT, economics: dict | None = None, require_clean: bool = True,
          git=git_state, attempt: Path | None = ATTEMPT, after_crash: str | None = None,
          allow_platform: bool = False, system=platform.system) -> dict:
    """The frozen policy, or SystemExit with the reason the test fold may not be read. A rehearsal passes
    require_clean=False, attempt=None and allow_platform=True."""
    pol = verify_frozen(cfg, economics)
    if not pol:
        raise SystemExit("the test fold is read once, on a frozen policy (D92, D111): configs/phase7.yaml "
                         "`frozen_policy` is empty; it is set after the owner decisions of D122")
    if result.exists():
        done = json.loads(result.read_text())
        raise SystemExit(f"the test fold was already read on {done.get('date')} for policy "
                         f"{done.get('policy_fingerprint', '?')[:12]}: there is no second look (D92)")
    if attempt is not None and attempt.exists():
        earlier = json.loads(attempt.read_text())
        last = earlier[-1] if earlier else {}
        if not after_crash:
            raise SystemExit(f"an earlier attempt read the test fold ({last.get('time')}, commit "
                             f"{last.get('commit', '?')[:7]}) and left no result: there is no silent second look "
                             "(F1). Commit reports/test_attempt.json, then rerun with --after-crash \"<what failed>\"; "
                             "the reason and every attempt are recorded in the result")
    elif after_crash:
        raise SystemExit("--after-crash is only for a rerun after an attempt that left no result")
    if not allow_platform and system() != "Darwin":
        raise SystemExit(f"the single look runs in the reference environment, macOS (D104); this is {system()}. "
                         "Use --allow-platform only with a written reason (it is recorded)")
    if require_clean and git()["dirty"]:
        raise SystemExit("uncommitted changes: commit (and push) first, so the single test result is tied to a commit "
                         "(docs/20_phase7_go_no_go.md, condition 1)")
    return pol


def record_attempt(attempt: Path, pol: dict, git: dict, after_crash: str | None) -> list[dict]:
    """F1: append this attempt to reports/test_attempt.json BEFORE the test fold is read; returns every attempt."""
    attempts = json.loads(attempt.read_text()) if attempt.exists() else []
    attempts.append({"time": dt.datetime.now().isoformat(timespec="seconds"), "commit": git["commit"],
                     "policy_fingerprint": pol["fingerprint"], "platform": platform.platform(),
                     "after_crash": after_crash})
    attempt.parent.mkdir(parents=True, exist_ok=True)
    attempt.write_text(json.dumps(attempts, indent=1) + "\n")
    return attempts


def environment() -> dict:
    out = {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version()}
    for lib in ("numpy", "pandas", "scikit-learn", "lightgbm", "xgboost", "catboost"):
        try:
            out[lib] = metadata.version(lib)
        except metadata.PackageNotFoundError:
            out[lib] = "not installed"
    return out


# ----------------------------------------------------------------------------------------------------- the folds
def _fold_data(name, ids, X, split, p):
    from credit_risk.features.build import load_stage
    from credit_risk.policy.data import PolicyData
    au = load_stage("audit").loc[ids]
    amt = X.loc[ids, "AMT_CREDIT"].to_numpy(dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        term = amt / X.loc[ids, "AMT_ANNUITY"].to_numpy(dtype="float64")
    return PolicyData(name, np.asarray(ids), np.asarray(p, dtype="float64"), split.loc[ids, "TARGET"].to_numpy(int),
                      amt, term, au.THIN_FILE.to_numpy(bool), au.AGE_BAND.to_numpy(object),
                      au.GENDER.to_numpy(object), au.CONTRACT_TYPE.to_numpy(object))


def test_fold(rec: dict, X, split):
    """THE TEST FOLD. Called only after `guard`."""
    ids = split.index[split.fold == "test"]
    return _fold_data("test", ids, X, split, rec["model"].predict_proba(X.loc[ids]))


def rehearsal_fold(rec: dict, X, split, seed: int = 42):
    """A training-fold sample the size of the test fold, out-of-fold predictions posing as test predictions. The
    test fold's rows are only counted, never read."""
    from credit_risk.policy.data import fold_ids
    tr = fold_ids("oof")
    n = int((split.fold == "test").sum())
    rows = np.sort(np.random.default_rng(seed).choice(len(tr), size=n, replace=False))
    return _fold_data("rehearsal", tr[rows], X, split, rec["oof"][rows]), rows


# ------------------------------------------------------------------------------------------------------ E5 (D127)
def benchmarks(d, e, pol: dict, cfg: dict, system: dict, sc_p: np.ndarray, gbm_p: np.ndarray, gbm_flags: np.ndarray,
               reps: int, seed: int) -> dict:
    """Approve everyone, the stage C scorecard and LightGBM C, each summarised and compared with the system (paired:
    lift of the system's profit over the benchmark's, with a 95% interval)."""
    from credit_risk.policy import experiments as ex
    from credit_risk.policy import metrics as mt
    from credit_risk.policy.confirm import apply_frozen
    out = {}
    sc = dataclasses.replace(d, p=np.asarray(sc_p, float), flagged=None, extra={})
    sc_pol = ex.three_way(sc, e, e.break_even, pol["review_capacity"])
    lg = dataclasses.replace(d, p=np.asarray(gbm_p, float), flagged=np.asarray(gbm_flags, bool), extra={})
    lg_pol = apply_frozen(lg, e, pol)
    sys_pc = (system["profit"], system["approval"])
    for name, dd, code in (("scorecard_C", sc, sc_pol["code"]), ("gbm_C", lg, lg_pol["code"])):
        s = ex.summarize(dd, code, e)
        pc = mt.contributions(code, dd.y, dd.amount, e, p=dd.p)
        out[name] = {"lift": s["lift"], "declined": s["declined"], "reviewed": s["reviewed"],
                     "default_auto_approved": s["default_auto_approved"],
                     "age_ratio": s["age_band"]["repayer_ratio"], "gender_ratio": s["gender"]["repayer_ratio"],
                     "system_over_benchmark": float(system["profit"].sum() / pc[0].sum() - 1),
                     "system_over_benchmark_ci": mt.paired_difference(sys_pc, pc, d.y, reps, seed)}
    out["approve_all"] = {"lift": 0.0, "declined": 0.0, "system_over_benchmark":
                          float(system["profit"].sum() / system["base"].sum() - 1)}
    return out


def reading(block: dict, diffs: list[dict], targets: dict) -> list[str]:
    """D119's test-fold outcome table, applied; a gap is a significant two-sample difference from validation (D130)."""
    g, s, ci = block["gates"], block["summary"], block["ci"]
    failed = [k for k, v in g.items() if v is False or v == "fail"]
    out = []
    if not failed and ci["lift"][0] > 0 and not any(x["significant"] for x in diffs):
        how = " (age by D98's 0.75 fallback)" if g["age_d73"] == "fallback" else ""
        out.append(f"Every gate passes{how} and the lift's interval excludes zero: the system does what validation "
                   "said; Phase 8 starts")
    for x in diffs:
        if x["significant"]:
            out.append(f"{x['measure']} differs significantly from validation (D130): reported with a search for a "
                       "cause; no setting changes")
    if s["lift"] < targets["min_lift"] and ci["lift"][1] >= targets["min_lift"]:
        out.append("Lift below +10% with +10% inside its interval: reported; the owner decides whether to ship (D12)")
    if g["age_d73"] == "fallback":
        out.append("Age ratio 0.75-0.8: D98's fallback applies; the model card states the 0.75 gate and why")
    if failed:
        out.append(f"Gates failed ({', '.join(failed)}): an owner-signed exception, or no release; never a re-tuned "
                   "policy")
    return out


def run(rehearse: bool, after_crash: str | None = None, allow_platform: str | None = None) -> dict:
    import pandas as pd

    from credit_risk.data.split import load_split
    from credit_risk.evaluate import reasons as rc
    from credit_risk.features.build import load_stage
    from credit_risk.models.baselines import Fold, fit_baselines, neutral_rule
    from credit_risk.models.training import load_training_data
    from credit_risk.policy.confirm import differences, gaps, group_map, measure
    from credit_risk.policy.data import model_record
    from credit_risk.policy.rules import PolicyEconomics

    cfg = yaml.safe_load(P7.read_text())
    e0 = PolicyEconomics.load()
    econ = {"margin": e0.margin, "lgd": e0.lgd, "review_cost": e0.review_cost, "catch_rate": e0.catch_rate}
    out_json = (REHEARSAL / "test_result.json") if rehearse else RESULT
    if rehearse:
        pol = guard(cfg, Path("/nonexistent"), econ, require_clean=False, attempt=None, allow_platform=True)
    else:
        pol = guard(cfg, RESULT, econ, after_crash=after_crash, allow_platform=bool(allow_platform))
    e = e0.with_(catch_model=pol["catch_model"], false_decline=pol["false_decline"])
    git = git_state()
    rec, gbm = model_record(pol["model"]), model_record("gbm_C")
    X, split = load_stage("C"), load_split()
    gm = group_map()
    reps, seed = cfg["bootstrap"]["reps"], cfg["bootstrap"]["seed"]

    attempts = []
    if rehearse:
        d, rows = rehearsal_fold(rec, X, split)
        from credit_risk.models.oof import oof_path
        gbm_p = np.load(oof_path("gbm_C"))[rows]
        # F3: the two prediction calls of the real run, on the rehearsal rows (in-sample, so not used; they must run)
        smoke = {"cat_C": rec["model"].predict_proba(X.loc[d.ids]), "gbm_C": gbm["model"].predict_proba(X.loc[d.ids])}
        smoke_rec = {k: {"rows": int(len(v)), "finite": bool(np.isfinite(v).all()), "mean": float(np.mean(v))}
                     for k, v in smoke.items()}
    else:
        attempts = record_attempt(ATTEMPT, pol, git, after_crash)     # F1: before the fold is read
        d = test_fold(rec, X, split)                                  # <- the single look (D92)
        gbm_p = gbm["model"].predict_proba(X.loc[d.ids])
    shap = lambda ids: rc.contributions(rec["model"], X.loc[ids])  # noqa: E731
    block, dec = measure(d, e, pol, cfg, X, gm, shap)

    # E5 benchmarks (D127)
    p5 = yaml.safe_load(Path("configs/phase5.yaml").read_text())
    data = load_training_data(p5["cv"])
    bcfg = yaml.safe_load(Path("configs/baselines.yaml").read_text())
    selected = json.loads(Path("configs/selected_features.json").read_text())["selected"]
    sel_cfg = yaml.safe_load(Path("configs/feature_selection.yaml").read_text())["no_record"]
    shapes = pd.read_csv(bcfg["scorecard"]["monotone_from"]).set_index("feature").monotone.to_dict()
    from credit_risk.evaluate.profit import Economics
    models = fit_baselines(Fold(data.train.X, data.train.y, data.train.amount), bcfg,
                           Economics(e.margin, e.lgd), selected, shapes, neutral_rule(sel_cfg, data.manifest))
    sc_p = models["scorecard_C"].predict_proba(X.loc[d.ids])
    lg = dataclasses.replace(d, p=np.asarray(gbm_p, float), extra={})
    from credit_risk.policy.confirm import flags_from_shap
    gbm_flags = flags_from_shap(lg, X, gm, lambda ids: rc.contributions(gbm["model"], X.loc[ids]),
                                cfg["d53"]["shap_min_pd"])
    block["e5"] = benchmarks(d, e, pol, cfg, dec, sc_p, gbm_p, gbm_flags, reps, seed)

    valid = json.loads(Path("reports/decision_policy.json").read_text())["valid"]
    block["gaps_from_validation"] = gaps(block["summary"], valid["summary"], valid["ci"], valid["rows"])
    block["differences_from_validation"] = differences(block["summary"], block["ci"], block["rows"],
                                                       valid["summary"], valid["ci"], valid["rows"])
    block["reading"] = reading(block, block["differences_from_validation"], bcfg["targets"])
    block.update({"mode": "rehearsal" if rehearse else "test", "date": dt.date.today().isoformat(),
                  "policy_fingerprint": pol["fingerprint"], "git_commit": git["commit"],
                  "git_dirty": git["dirty"], "environment": environment(), "attempts": attempts,
                  "allow_platform_reason": allow_platform})
    if rehearse:
        block["predict_smoke"] = smoke_rec
    out_json.parent.mkdir(parents=True, exist_ok=True)
    from credit_risk.policy.run import _dump
    out_json.write_text(json.dumps(block, indent=1, default=_dump) + "\n")
    from credit_risk.policy.report import write_test
    write_test(block, valid, out_json.with_suffix(".md"))
    return block


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="E5: the single look at the test fold (D92).")
    ap.add_argument("--rehearse", action="store_true", help="training-fold sample posing as test; reads no test data")
    ap.add_argument("--after-crash", default=None, metavar="REASON",
                    help="rerun after an attempt that left no result (F1); the reason is recorded")
    ap.add_argument("--allow-platform", default=None, metavar="REASON",
                    help="run the single look outside macOS (F4, D104); the reason is recorded")
    a = ap.parse_args(argv)
    b = run(a.rehearse, a.after_crash, a.allow_platform)
    where = REHEARSAL if a.rehearse else Path("reports")
    print(f"{b['mode']}: lift {b['summary']['lift']:+.2%}, declined {b['summary']['declined']:.2%}, age ratio "
          f"{b['summary']['age_band']['repayer_ratio']:.4f} -> {where}/test_result.md")
    for x in b["reading"]:
        print(" - " + x)
    sys.stdout.flush()


if __name__ == "__main__":
    main()
