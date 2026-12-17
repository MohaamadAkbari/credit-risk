"""Phase 10 step 5a (ADR 0015 D285, D292, D293, D297): what is fixed before the challenger is read on validation.

    commit   the challenger's policy: D128's rule on XGBoost C's stored out-of-fold predictions (`make retrain
             --stop-after policy`, configs/retrain/challenger.yaml), written once to configs/challenger.yaml with its
             fingerprint and its out-of-fold summary. Run again, it must give the same fingerprint (else exit 1).
             Validation is not read. Commit it from the Mac (D104): the D53 flags come from SHAP values computed on the
             machine, and XGBoost's float32 predictions differ between Linux and the Mac (by up to 6e-8 on validation)
    thin-sd  R5.2's thin-file SD (D297): the champion's thin-file approval ratio over Phase 7's validation bootstrap,
             the very resamples (same seed, same order, checked by reproducing Phase 7's stored lift, age and gender
             intervals exactly); then R5.2's null pass probability recomputed with it
    d202     D292's diagnostic of the champion on validation (already read): observed over expected defaults of the
             served (final) model, and of the mean of its five CV fold models when they exist (D327, proposed:
             configs/retrain/champion_folds.yaml), in PD (0.10, 0.14], (0.14, 0.18], (0.18, 0.22], (0.22, 0.30], with
             docs/48's 95% intervals (O/E +- 1.96 sqrt(sum p(1-p)) / E). Out-of-fold rows for both models are computed
             as a check of docs/48's table. The challenger's validation predictions are not read
    report   all of it -> reports/challenger_5a.md and .json (in `make check-reports`)

The test fold is never read; the challenger's validation predictions are not read until step 5b.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from math import sqrt
from pathlib import Path

import numpy as np
import yaml

from credit_risk.models import retrain as rn

CONFIG = Path("configs/retrain/challenger.yaml")
FOLDS_CONFIG = Path("configs/retrain/champion_folds.yaml")
COMMITTED = Path("configs/challenger.yaml")
OUT = Path("data/models/phase10/step5")
REPORTS = Path("reports")
P6 = Path("data/models/phase6")
P7 = Path("data/models/phase7")
BANDS = [(0.10, 0.14), (0.14, 0.18), (0.18, 0.22), (0.22, 0.30)]
DOCS48 = {"cat_C": (10983, 0.999, [0.956, 1.042]), "xgb_C": (10876, 1.012, [0.968, 1.056])}   # (0.14, 0.18], OOF
D202_VALID = (2369, 18.4, 15.9)   # D202's record: files, observed %, predicted % (its 1.157 is 18.4 / 15.9, rounded)


# --------------------------------------------------------------------------------------------------------- commit
def out_of_fold_summary(cfg: dict, pol: dict, out: Path) -> dict:
    """The committed policy out of fold: its decline and review shares and the D53 flags (no validation)."""
    from credit_risk.models.tune_boost import load_pickle
    from credit_risk.policy import experiments as ex
    from credit_risk.policy.confirm import apply_frozen
    rec_path = P6 / f"{cfg['candidate']}.pkl"
    rec = load_pickle(rec_path)
    cfg7 = yaml.safe_load(rn.P7.read_text())
    e = rn.economics(cfg7)
    d, flags = rn.oof_flags(rec, cfg, cfg7, out, lambda *a: True, rn.sha256_file(rec_path))
    d.flagged = flags
    code = apply_frozen(d, e, pol)["code"]
    s = ex.summarize(d, code, e)
    return {"rows": int(len(d)), "flagged": int(flags.sum()), "declined": s["declined"], "reviewed": s["reviewed"],
            "lift": s["lift"], "age_ratio": s["age_band"]["repayer_ratio"]}


def commit(out: Path = OUT, committed: Path = COMMITTED, write: bool = True) -> dict:
    cfg = rn.load_config(CONFIG)
    res = rn.run(cfg, out / cfg["name"], stop_after="policy")
    pol = res["policy"]
    body = {"challenger_policy": pol, "record": res["record"], "record_sha256": res["record_sha256"],
            "made_on": res["machine"], "out_of_fold": out_of_fold_summary(cfg, pol, out / cfg["name"])}
    if committed.exists():
        have = yaml.safe_load(committed.read_text())
        same = have["challenger_policy"]["fingerprint"] == pol["fingerprint"]
        body["status"] = "reproduces" if same else (f"DIFFERS from the committed {have['challenger_policy']['fingerprint'][:8]}"
                                                     f" (made on {have['made_on']})")
        return body
    if write:
        head = ("# ADR 0015 step 5a (D285, D292, D293): the challenger's policy, committed before step 5b reads the\n"
                "# challenger on validation. Written by `make challenger-policy` (credit_risk.models.challenger commit);\n"
                "# do not edit. D128's rule on XGBoost C's stored out-of-fold predictions; validation was not read.\n")
        committed.write_text(head + yaml.safe_dump(body, sort_keys=False))
        body["status"] = "committed"
    else:
        body["status"] = "not committed (check only)"
    return body


# --------------------------------------------------------------------------------------------------------- thin SD
def champion_validation():
    """Phase 7's `measure` of the frozen policy on validation, with Phase 6 and 7's SHAP caches only (read-only)."""
    import pandas as pd

    from credit_risk.features.build import load_stage
    from credit_risk.models.tune_boost import load_pickle
    from credit_risk.policy.confirm import group_map, measure
    from credit_risk.policy.data import load_fold
    cfg7 = yaml.safe_load(rn.P7.read_text())
    pol = cfg7["frozen_policy"]
    e = rn.economics(cfg7)
    rec = load_pickle(P6 / f"{pol['model']}.pkl")
    d = load_fold("valid", pol["model"], seed=pol["seed"], record=rec)
    X = load_stage("C")
    parts = [pd.read_parquet(p) for p in (P6 / "eval" / "shap_valid_cat_C_42.parquet", P7 / "shap_valid_cat_C_42.parquet")
             if p.exists()]
    have = pd.concat(parts)
    have = have[~have.index.duplicated()]

    def shap(ids):
        missing = np.setdiff1d(ids, have.index.to_numpy())
        if len(missing):
            raise SystemExit(f"{len(missing)} validation SHAP values are not in Phase 6/7's caches; nothing is computed")
        return have.loc[ids]
    block, dec = measure(d, e, pol, cfg7, X, group_map(), shap)
    return d, block, dec, cfg7


def thin_sd() -> dict:
    from credit_risk.policy import experiments as ex
    from credit_risk.policy import metrics as mt
    d, block, dec, cfg7 = champion_validation()
    reps, seed = cfg7["bootstrap"]["reps"], cfg7["bootstrap"]["seed"]
    g = ex.groups(d)
    appr, profit, base = dec["approval"], dec["profit"], dec["base"]
    thin = np.asarray(d.thin, bool)
    rep = np.asarray(d.y) == 0
    ga, na = mt._codes(g["age_band"])
    gg, ng = mt._codes(g["gender"])
    rng = np.random.default_rng(seed)               # `metrics.bootstrap`'s draws, in its order
    n = len(d)
    acc = {"lift": [], "age": [], "gender": [], "thin": []}

    def ratio(gc, k, idx):
        m = rep[idx] & (gc[idx] >= 0)
        r = np.bincount(gc[idx][m], appr[idx][m], k) / np.maximum(np.bincount(gc[idx][m], minlength=k), 1)
        return r.min() / r.max()
    for _ in range(reps):
        idx = rng.integers(0, n, n)
        acc["lift"].append(profit[idx].sum() / base[idx].sum() - 1)
        acc["age"].append(ratio(ga, len(na), idx))
        acc["gender"].append(ratio(gg, len(ng), idx))
        t = thin[idx]
        acc["thin"].append(appr[idx][t].mean() / appr[idx][~t].mean())
    q = lambda v: [float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))]  # noqa: E731
    stored = json.loads((P7 / "valid_results.json").read_text())["ci"]
    same = {m: q(acc[m]) == stored[m] for m in ("lift", "age", "gender")}
    t = np.asarray(acc["thin"])
    return {"reps": reps, "seed": seed, "thin_ratio": block["summary"]["thin_approval_ratio"],
            "thin_sd": float(t.std(ddof=1)), "thin_ci": q(t), "phase7_intervals_reproduced": same,
            "gates_as_phase7": block["gates"] == json.loads((P7 / "valid_results.json").read_text())["gates"]}


def null_rows(sd: float) -> dict:
    """R5.2's rows from `scripts/adr0015_null_probabilities.py`, with the measured thin-file SD."""
    spec = importlib.util.spec_from_file_location("adr0015_np", Path("scripts/adr0015_null_probabilities.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {k: v for k, v in mod.rows(thin_sd=sd).items() if k.startswith("R5.2")}


# ------------------------------------------------------------------------------------------------------------ D202
def oe(p, y, lo: float, hi: float) -> dict:
    p, y = np.asarray(p, float), np.asarray(y, float)
    m = (p > lo) & (p <= hi)
    n, e, o = int(m.sum()), float(p[m].sum()), float(y[m].sum())
    if n == 0:
        return {"band": [lo, hi], "files": 0}
    r, se = o / e, sqrt(float((p[m] * (1 - p[m])).sum())) / e
    return {"band": [lo, hi], "files": n, "observed": o / n, "predicted": e / n, "oe": r,
            "ci": [r - 1.96 * se, r + 1.96 * se]}


def fold_predictions(path: Path):
    """Validation PDs of each of the five CV fold models in a record that kept them, and that record's check
    against the stored champion (it must be the same CV: out-of-fold and validation PDs bit-identical)."""
    from credit_risk.features.build import load_stage
    from credit_risk.models import boost
    from credit_risk.models.tune_boost import load_pickle
    from credit_risk.policy.data import load_fold
    rec = load_pickle(path)
    st = rec["cv_state"]
    if any(m is None for m in st.models):
        return None, {"status": "the record has no fold models"}
    champ = load_pickle(P6 / "cat_C.pkl")
    check = {"oof_identical": bool(np.array_equal(np.asarray(rec["oof"]), np.asarray(champ["oof"]))),
             "valid_identical": bool(np.array_equal(np.asarray(rec["valid_pred"][42]),
                                                    np.asarray(champ["valid_pred"][42]))),
             "rounds": int(st.rounds), "champion_rounds": int(champ["rounds"])}
    d = load_fold("valid", "cat_C", seed=42, record=champ)
    X = load_stage("C").loc[d.ids, rec["features"]]
    L = boost.lib(st.lib)
    preds = np.vstack([L.predict(m, X, st.rounds) for m in st.models])
    return preds, check


def d202(folds_record: Path | None = None) -> dict:
    from credit_risk.models.tune_boost import load_pickle
    from credit_risk.policy.data import load_fold
    out = {"bands": [list(b) for b in BANDS]}
    oof_check = {}
    for cid in ("cat_C", "xgb_C"):                # out of fold only, for both (docs/48's table)
        rec = load_pickle(P6 / f"{cid}.pkl")
        o = load_fold("oof", cid, seed=42, record=rec)
        r = oe(o.p, o.y, 0.14, 0.18)
        n, ref, ci = DOCS48[cid]
        r["docs48"] = {"files": n, "oe": ref, "ci": ci,             # docs/48 printed 3 decimals: within 0.0015
                       "reproduced": r["files"] == n and abs(r["oe"] - ref) <= 0.0015
                       and all(abs(a - b) <= 0.0015 for a, b in zip(r["ci"], ci, strict=True))}
        oof_check[cid] = r
    out["out_of_fold_check"] = oof_check
    champ = load_pickle(P6 / "cat_C.pkl")
    v = load_fold("valid", "cat_C", seed=42, record=champ)
    out["final"] = [oe(v.p, v.y, lo, hi) for lo, hi in BANDS]
    b = out["final"][1]
    out["final_band_d202_reproduced"] = (b["files"], round(100 * b["observed"], 1), round(100 * b["predicted"], 1)) \
        == D202_VALID
    folds_record = folds_record or rn.OUT / rn.load_config(FOLDS_CONFIG)["name"] / "cat_C.pkl"
    if folds_record.exists():
        preds, check = fold_predictions(folds_record)
        out["folds_check"] = check
        if preds is not None:
            mean = preds.mean(axis=0)
            out["fold_mean"] = [oe(mean, v.y, lo, hi) for lo, hi in BANDS]
            out["paired_final_minus_fold"] = paired_oe_difference(v.p, mean, v.y)
            out["fold_each_014_018"] = [oe(p, v.y, 0.14, 0.18) for p in preds]
    else:
        out["folds_check"] = {"status": "not run (configs/retrain/champion_folds.yaml, D327 proposed)"}
    out["reading"] = reading(out)
    return out


PAIRED_BANDS = [(0.14, 0.18), (0.14, 0.22), (0.10, 0.30)]


def paired_oe_difference(final, fold, y, reps: int = 1000, seed: int = 42) -> list[dict]:
    """D334: O/E of the final model minus O/E of the fold models' mean, each with its own band membership, over paired
    resamples of the validation applicants (one generator, the band sets in turn, as the manager's check)."""
    final, fold, y = np.asarray(final, float), np.asarray(fold, float), np.asarray(y, float)
    rng = np.random.default_rng(seed)
    n = len(y)

    def ratio(p, idx, lo, hi):
        pp, yy = p[idx], y[idx]
        m = (pp > lo) & (pp <= hi)
        return yy[m].sum() / pp[m].sum()
    out, every = [], np.arange(n)
    for lo, hi in PAIRED_BANDS:
        diffs = []
        for _ in range(reps):
            idx = rng.integers(0, n, n)
            diffs.append(ratio(final, idx, lo, hi) - ratio(fold, idx, lo, hi))
        out.append({"band": [lo, hi], "final": ratio(final, every, lo, hi), "fold_mean": ratio(fold, every, lo, hi),
                    "difference": ratio(final, every, lo, hi) - ratio(fold, every, lo, hi),
                    "ci": [float(np.quantile(diffs, 0.025)), float(np.quantile(diffs, 0.975))]})
    return out


def reading(out: dict) -> str:
    """D292's two readings, applied to (0.14, 0.18], the band D202 found; with D334's paired difference when it
    exists (the manager's reading: the refit is not the cause when the difference's interval includes 0)."""
    pf = {tuple(r["band"]): r for r in out.get("paired_final_minus_fold") or []}
    if pf and out.get("folds_check", {}).get("oof_identical") and out["folds_check"].get("valid_identical"):
        r = pf[(0.14, 0.18)]
        if r["ci"][0] <= 0 <= r["ci"][1]:
            return ("the final model and the fold mean do not differ in this band (paired difference "
                    f"{r['difference']:+.3f} [{r['ci'][0]:+.3f}, {r['ci'][1]:+.3f}]): not the refit; the band's excess "
                    "is offset in (0.18, 0.22], as an interval chosen after looking would be (D334)")
        if r["ci"][0] > 0:
            return "the final model reads higher than its fold models in this band: the final refit contributes"
    if "fold_mean" not in out:
        return "open: the fold models are needed to tell the final refit from selection"
    if not (out["folds_check"].get("oof_identical") and out["folds_check"].get("valid_identical")):
        return "open: the refit with fold models does not reproduce the stored champion, so its folds are not D292's"
    f, m = out["final"][1], out["fold_mean"][1]
    final_gap, fold_gap = f["ci"][0] > 1, m["ci"][0] > 1
    if final_gap and not fold_gap:
        return "the fold models are calibrated where the final model is not: the final refit is the likelier cause"
    if final_gap and fold_gap:
        return "both show the gap: the interval's selection on validation (D202) is the likelier cause"
    return "the final model's interval in this band includes 1 at this reading"


# ---------------------------------------------------------------------------------------------------------- report
def champion_out_of_fold() -> dict:
    """D336: the frozen policy out of fold, by the same function as the challenger's column (Phase 7's SHAP cache, read
    only), checked against Phase 7's stored shares."""
    cfg7 = yaml.safe_load(rn.P7.read_text())
    cfg = {**rn.load_config(CONFIG), "name": "champion", "candidate": "cat_C"}
    s = out_of_fold_summary(cfg, cfg7["frozen_policy"], OUT / "champion")
    stored = json.loads((P7 / "oof_results.json").read_text())["policies"]["three_way_decline_10_d53"]["summary"]
    s["as_phase7"] = all(s[k] == stored[k] for k in ("declined", "reviewed", "lift"))
    return s


def build() -> dict:
    pol = yaml.safe_load(COMMITTED.read_text()) if COMMITTED.exists() else None
    t = thin_sd()
    return {"policy": pol, "champion_out_of_fold": champion_out_of_fold(), "thin": t, "r52": null_rows(t["thin_sd"]),
            "r52_assumed": null_rows(0.006), "d202": d202()}


def _f(x, k=3):
    return "-" if x is None else f"{x:.{k}f}"


def markdown(s: dict) -> str:
    L = ["# Phase 10 step 5a: fixed before the challenger is read (ADR 0015 D285, D292, D297)", "",
         "Regenerate: `make challenger-5a-report` (reads the committed policy, the champion's validation reading and the "
         "stored models; the challenger's validation predictions are not read).", ""]
    L += ["## The challenger's policy (committed)", ""]
    p = s["policy"]
    if p is None:
        L += ["Not committed yet (`make challenger-policy` on the Mac).", ""]
    else:
        c, o, k = p["challenger_policy"], p["out_of_fold"], s["champion_out_of_fold"]
        L += [f"XGBoost C, seed 42, as stored (`{p['record']}`, sha256 `{p['record_sha256'][:12]}`); D128's rule on its "
              f"out-of-fold predictions; made on {p['made_on']}.", "",
              "| | Challenger | Champion (frozen) |", "|---|---|---|",
              f"| Fingerprint | `{c['fingerprint'][:8]}` | `a524b440` |",
              f"| Cutoff | {c['cutoff']:.5f} | 0.18017 |",
              f"| Band gain threshold | {c['band_gain_threshold']:,.0f} | 10,936 |",
              f"| Out of fold: declined / reviewed | {o['declined']:.2%} / {o['reviewed']:.2%} | "
              f"{k['declined']:.2%} / {k['reviewed']:.2%} |",
              f"| Out of fold: lift / age ratio | {o['lift']:+.2%} / {o['age_ratio']:.4f} | "
              f"{k['lift']:+.2%} / {k['age_ratio']:.4f} |",
              f"| Out of fold: D53 flags (PD >= 0.10) | {o['flagged']:,} of {o['rows']:,} | "
              f"{k['flagged']:,} of {k['rows']:,} |", "",
              f"The champion's column is computed by the same function; its shares equal Phase 7's stored "
              f"`oof_results.json` {_yn(k['as_phase7'])}.", ""]
    t = s["thin"]
    L += ["## R5.2's thin-file SD (D297)", "",
          f"The champion's thin-file approval ratio on validation, {t['thin_ratio']:.4f}, over Phase 7's bootstrap "
          f"({t['reps']:,} resamples, seed {t['seed']}): SD **{t['thin_sd']:.4f}**, 95% [{t['thin_ci'][0]:.4f}, "
          f"{t['thin_ci'][1]:.4f}]. The same resamples: Phase 7's lift, age and gender intervals reproduced "
          f"({', '.join(f'{k} {_yn(v)}' for k, v in t['phase7_intervals_reproduced'].items())}); gates as Phase 7 "
          f"{_yn(t['gates_as_phase7'])}.", "",
          "| R5.2 row | SD 0.006 (assumed) | Measured SD |", "|---|---|---|"]
    for k in s["r52"]:
        L += [f"| {k[5:]} | {s['r52_assumed'][k]:.4f} | {s['r52'][k]:.4f} |"]
    L += [""]
    d = s["d202"]
    L += ["## D202 diagnostic of the champion on validation (D292)", "",
          "Observed over expected defaults with 95% intervals (O/E +- 1.96 sqrt(sum p(1-p)) / E, as `docs/48`).", "",
          "| PD band | Files (final) | O/E final model [95%] | Files (fold mean) | O/E mean of 5 fold models [95%] |",
          "|---|---|---|---|---|"]
    fm = d.get("fold_mean") or [None] * len(BANDS)
    for f, m in zip(d["final"], fm, strict=True):
        lo, hi = f["band"]
        if m is None:
            mm = "- | not run"
        else:
            mm = f"{m['files']:,} | {m['oe']:.3f} [{m['ci'][0]:.3f}, {m['ci'][1]:.3f}]"
        L += [f"| ({lo:.2f}, {hi:.2f}] | {f['files']:,} | {f['oe']:.3f} [{f['ci'][0]:.3f}, {f['ci'][1]:.3f}] | {mm} |"]
    fc = d["folds_check"]
    if "status" in fc:
        folds = fc["status"]
    else:
        folds = (f"refit keeping the fold models; out-of-fold PDs bit-identical to the stored champion "
                 f"{_yn(fc['oof_identical'])}, validation PDs {_yn(fc['valid_identical'])}, rounds {fc['rounds']} "
                 f"(stored {fc['champion_rounds']})")
    pf = d.get("paired_final_minus_fold")
    if pf:
        L += ["", "**Paired difference, final model minus fold mean (D334)**, over 1,000 paired resamples of the "
              "validation applicants (seed 42); each model's own band membership:", "",
              "| PD band | O/E final | O/E fold mean | Difference [95%] |", "|---|---|---|---|"]
        L += [f"| ({r['band'][0]:.2f}, {r['band'][1]:.2f}] | {r['final']:.3f} | {r['fold_mean']:.3f} | "
              f"{r['difference']:+.3f} [{r['ci'][0]:+.3f}, {r['ci'][1]:+.3f}] |" for r in pf]
    L += ["", f"Fold models: {folds}.",
          "", f"**Reading (0.14, 0.18]:** {d['reading']}.", "",
          f"Checks: the final model's (0.14, 0.18] has {d['final'][1]['files']:,} files, {d['final'][1]['observed']:.1%} "
          f"observed and {d['final'][1]['predicted']:.1%} predicted, as D202 recorded {_yn(d['final_band_d202_reproduced'])}. "
          f"Its O/E is {_f(d['final'][1]['oe'])}: the 1.157 carried since D202 is 18.4 / 15.9, a ratio of rounded "
          "percentages. `docs/48`'s out-of-fold rows (within its 3 decimals): " +
          ", ".join(f"{k} {r['files']:,} files {r['oe']:.3f} [{r['ci'][0]:.3f}, {r['ci'][1]:.3f}] "
                    f"{_yn(r['docs48']['reproduced'])}" for k, r in d["out_of_fold_check"].items()) + ".", ""]
    return "\n".join(L)


def _yn(v) -> str:
    return {True: "yes", False: "**no**", None: "-"}.get(v, str(v))


def write(reports: Path = REPORTS) -> dict:
    s = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "challenger_5a.json").write_text(json.dumps(s, indent=1, sort_keys=True, default=rn._dump) + "\n")
    (reports / "challenger_5a.md").write_text(markdown(s))
    return s


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("commit")
    c.add_argument("--check", action="store_true", help="compute and compare, write nothing")
    c.add_argument("--out", type=Path, default=OUT)
    r = sub.add_parser("report")
    r.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    if a.cmd == "commit":
        res = commit(a.out, write=not a.check)
        print(json.dumps({k: res[k] for k in ("status", "made_on", "out_of_fold")} |
                         {"fingerprint": res["challenger_policy"]["fingerprint"]}, indent=1), file=sys.stderr)
        if res["status"].startswith("DIFFERS"):
            raise SystemExit(1)
    else:
        s = write(a.reports)
        print(f"thin SD {s['thin']['thin_sd']:.4f}; R5.2 joint {s['r52']['R5.2 all gates (product)']:.4f}; "
              f"D202: {s['d202']['reading']}", file=sys.stderr)


if __name__ == "__main__":
    main()
