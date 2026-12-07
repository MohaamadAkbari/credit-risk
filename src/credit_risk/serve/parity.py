"""`make serve-parity`: the release gate of ADR 0013 (D135) and the in-process latency of D139.

On TRAINING and VALIDATION applicants only (the test fold stays closed, D92, D132):

    features   every applicant's 158 features rebuilt from its raw records (credit_risk.serve.records) and compared
               with data/processed/features_C.parquet, value by value (missing equals missing)
    PD         the bundle's model on the rebuilt features against: validation, the seed 42 predictions recorded on the
               Mac in Phase 6 (D104); training, the Phase 6 seed 42 model on the stored features
    decisions  validation only: the served decisions against Phase 7's `apply_frozen`, with Phase 7's D53 flags from
               the Mac-computed SHAP values (read only, never written); approve / review / decline shares against
               reports/decision_policy.json
    reasons    every validation file that can end in a decline (auto-declines and reviews, D126): the served reason
               groups against Phase 7's, from the Mac SHAP values
    latency    a fixed sample of validation applicants scored ONE AT A TIME, end to end (features, PD, SHAP, policy,
               reasons), after a warm-up; and each single-applicant result against the batch result

Resumable (`--time-budget`): chunk results are cached in data/models/phase8/parity/, keyed by the bundle id, the
serving code and the chunking (D125's rule: a cache is keyed by everything it depends on).
Output: reports/serving_parity.md and .json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.paths import INTERIM
from credit_risk.serve import bundle as bd
from credit_risk.serve.records import build_features, read_interim, select
from credit_risk.serve.scorer import Scorer

CACHE = Path("data/models/phase8/parity")
REPORT = Path("reports/serving_parity")
PD_TOL = 1e-12
LATENCY_N, WARMUP = 300, 5


def _equal(a: pd.Series, b: pd.Series) -> np.ndarray:
    """Element-wise equality, missing equal to missing; categories compared as text."""
    if isinstance(b.dtype, pd.CategoricalDtype) or b.dtype == object or isinstance(a.dtype, pd.CategoricalDtype):
        x = a.astype(object).where(a.notna(), None).to_numpy()
        y = b.astype(object).where(b.notna(), None).to_numpy()
        return np.array([u == v for u, v in zip(x, y, strict=True)], dtype=bool)
    x, y = a.to_numpy("float64"), b.to_numpy("float64")
    return (x == y) | (np.isnan(x) & np.isnan(y))


def chunks(split: pd.DataFrame, size: int, sample: int = 0) -> list[tuple[str, np.ndarray]]:
    """Validation chunks first, then training; never the test fold."""
    out = []
    for fold in ("valid", "train"):
        ids = np.sort(split.index[split.fold == fold].to_numpy())
        if sample:
            ids = np.sort(np.random.default_rng(42).choice(ids, min(sample, len(ids)), replace=False))
        out += [(fold, ids[i:i + size]) for i in range(0, len(ids), size)]
    test = set(split.index[split.fold == "test"])
    assert not any(test.intersection(c) for _, c in out), "the test fold must not be read (D92)"
    return out


def run_chunk(fold: str, ids: np.ndarray, scorer: Scorer, X: pd.DataFrame, ref_p: pd.Series | None, ref_model) -> dict:
    T = read_interim(INTERIM, ids, scorer.bundle.schema)
    F = build_features(T)
    S = X.loc[ids]
    if list(F.columns) != list(S.columns):
        raise ValueError("rebuilt features are not in the manifest's order")
    mism = {c: int((~_equal(F[c], S[c])).sum()) for c in S.columns}
    res = {"fold": fold, "rows": int(len(ids)), "mismatches": {c: n for c, n in mism.items() if n},
           "cells": int(len(ids) * len(S.columns))}
    if fold == "valid":
        out = scorer.score(T)
        p = out["pd"].to_numpy()
        res["pd_max_diff"] = float(np.abs(p - ref_p.loc[ids].to_numpy()).max())
        out = out.assign(reason_groups=out.reason_groups.map(json.dumps), reasons=out.reasons.map(json.dumps))
        res["decisions"] = out.reset_index()
    else:
        p = scorer.pd_only(F)
        res["pd_max_diff"] = float(np.abs(p - ref_model.predict_proba(S)).max())
    return res


def phase7_reference(scorer: Scorer, X: pd.DataFrame, valid_ids: np.ndarray) -> dict:
    """Phase 7's decisions and reasons on validation, from its own code and the Mac SHAP caches (read only)."""
    from credit_risk.evaluate import reasons as rc
    from credit_risk.models.tune_boost import MODELS6
    from credit_risk.policy.confirm import apply_frozen, group_map
    from credit_risk.policy.data import MODELS7, load_fold, model_record

    cfg = yaml.safe_load(Path("configs/phase7.yaml").read_text())
    pol = cfg["frozen_policy"]
    rec = model_record(pol["model"])
    d = load_fold("valid", pol["model"], seed=pol["seed"], record=rec)
    parts = [pd.read_parquet(p) for p in (MODELS6 / "eval" / "shap_valid_cat_C_42.parquet",
                                          MODELS7 / "shap_valid_cat_C_42.parquet") if p.exists()]
    C = pd.concat(parts)
    C = C[~C.index.duplicated()]
    gm = group_map()
    risky = d.ids[d.p >= cfg["d53"]["shap_min_pd"]]
    missing = np.setdiff1d(risky, C.index.to_numpy())
    if len(missing):
        raise ValueError(f"{len(missing)} validation applicants lack Phase 7 SHAP values; run `make policy` first")
    _, fl = rc.decline_reasons(rc.group_matrix(C.loc[risky], X.loc[risky], gm), gm, k=4)
    d.flagged = pd.Series(fl, index=risky).reindex(d.ids, fill_value=False).to_numpy(dtype=bool)
    res = apply_frozen(d, scorer.economics, pol)
    code = pd.Series(res["code"], index=d.ids)
    can = d.ids[res["code"] != 0]
    reasons, _ = rc.decline_reasons(rc.group_matrix(C.loc[can], X.loc[can], gm), gm, k=4)
    return {"code": code, "flagged": pd.Series(d.flagged, index=d.ids), "reasons": pd.Series(reasons, index=can),
            "flag_domain": pd.Index(risky), "min_pd": float(cfg["d53"]["shap_min_pd"])}


def latency(scorer: Scorer, valid_ids: np.ndarray, batch: pd.DataFrame) -> dict:
    ids = np.sort(np.random.default_rng(8).choice(valid_ids, LATENCY_N, replace=False))
    T = read_interim(INTERIM, ids, scorer.bundle.schema)
    times, same = [], []
    for k, i in enumerate(ids):
        one = select(T, [i])
        tm: dict = {}
        out = scorer.score(one, tm)
        if k >= WARMUP:
            times.append(tm)
        b = batch.loc[i]
        same.append(bool(out["pd"].iloc[0] == b["pd"] and out["decision"].iloc[0] == b["decision"]
                         and json.dumps(out["reason_groups"].iloc[0]) == b["reason_groups"]))
    t = pd.DataFrame(times)
    q = {c: {"median": float(t[c].median()), "p95": float(t[c].quantile(0.95)), "p99": float(t[c].quantile(0.99)),
             "max": float(t[c].max())} for c in t.columns}
    return {"n": int(len(t)), "warmup": WARMUP, "ms": q, "single_equals_batch": float(np.mean(same))}


def summarise(chunk_res: list[dict], ref: dict, lat: dict, scorer: Scorer) -> dict:
    valid = pd.concat([c["decisions"] for c in chunk_res if c["fold"] == "valid"]).set_index("SK_ID_CURR")
    mism: dict = {}
    for c in chunk_res:
        for k, n in c["mismatches"].items():
            mism[k] = mism.get(k, 0) + n
    feat = {f: {"applicants": int(sum(c["rows"] for c in chunk_res if c["fold"] == f)),
                "cells": int(sum(c["cells"] for c in chunk_res if c["fold"] == f)),
                "pd_max_diff": max(c["pd_max_diff"] for c in chunk_res if c["fold"] == f)} for f in ("valid", "train")}
    code = valid["code"]
    rcode = ref["code"].loc[valid.index]
    # Phase 7 computed the D53 flag only where PD >= shap_min_pd (all possible declines); the service computes it for
    # every applicant but uses it only above the cutoff, so the flags are compared on Phase 7's domain.
    dom = valid.index.intersection(ref["flag_domain"])
    can = valid.index[valid["code"] != 0]
    rg = valid.loc[can, "reason_groups"].map(json.loads)
    rref = ref["reasons"].reindex(can)
    same_reasons = np.array([list(a) == list(b) if isinstance(b, list) else False for a, b in zip(rg, rref, strict=True)])
    rep = json.loads(Path("reports/decision_policy.json").read_text())["valid"]["summary"]
    hidden = {g for g, s in scorer.groups.shown.items() if not s}
    cites_hidden = int(sum(any(g in hidden for g in x) for x in rg))
    shares = valid["decision"].value_counts(normalize=True).to_dict()
    return {
        "bundle": scorer.bundle.manifest, "version": scorer.version,
        "machine": {"platform": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0]},
        "features": {**feat, "mismatching_values": int(sum(mism.values())), "mismatching_columns": mism},
        "pd_tolerance": PD_TOL,
        "decisions": {"applicants": int(len(valid)), "identical": int((code == rcode).sum()),
                      "flag_domain": f"PD >= {ref['min_pd']:.2f}", "flag_applicants": int(len(dom)),
                      "flags_identical": int((valid.loc[dom, "flagged"] == ref["flagged"].loc[dom]).sum()),
                      "shares": {k: float(v) for k, v in shares.items()},
                      "reported": {"approve": rep["auto_approved"], "review": rep["reviewed"]},
                      "routes": valid["route"].value_counts().to_dict()},
        "reasons": {"files": int(len(can)), "identical": int(same_reasons.sum()), "citing_hidden": cites_hidden,
                    "with_reason": float(np.mean([len(x) > 0 for x in rg]))},
        "latency": lat,
    }


def gates(s: dict) -> dict:
    d, r = s["decisions"], s["reasons"]
    return {
        "features_identical": s["features"]["mismatching_values"] == 0,
        "pd_within_tolerance": max(s["features"]["valid"]["pd_max_diff"], s["features"]["train"]["pd_max_diff"]) <= PD_TOL,
        "decisions_identical": d["identical"] == d["applicants"] and d["flags_identical"] == d["flag_applicants"],
        "shares_reproduce": abs(d["shares"].get("approve", 0) - d["reported"]["approve"]) < 1e-12
        and abs(d["shares"].get("review", 0) - d["reported"]["review"]) < 1e-12,
        "reasons_identical": r["identical"] == r["files"] and r["citing_hidden"] == 0 and r["with_reason"] == 1.0,
        "latency_p99_150ms": s["latency"]["ms"]["total_ms"]["p99"] <= 150,
        "single_equals_batch": s["latency"]["single_equals_batch"] == 1.0,
    }


def write_report(s: dict, path: Path = REPORT) -> None:
    g = s["gates"]
    f, d, r, lat = s["features"], s["decisions"], s["reasons"], s["latency"]
    ok = lambda b: "**pass**" if b else "**FAIL**"  # noqa: E731
    ms = lat["ms"]
    lines = [
        "# Serving parity (ADR 0013, D135) and in-process latency (D139)",
        "",
        "*Generated by `make serve-parity` (`credit_risk.serve.parity`). Training and validation applicants only; the "
        "test fold is not read (D92, D132). Do not edit by hand.*",
        "",
        f"Served: `{s['version']}`. Machine: {s['machine']['platform']} ({s['machine']['machine']}), "
        f"Python {s['machine']['python']}.",
        "",
        "## Release gate",
        "",
        "| Check | Population | Result | Gate |",
        "| --- | --- | --- | --- |",
        f"| Features rebuilt from raw records equal `features_C` | {f['valid']['applicants'] + f['train']['applicants']:,} "
        f"applicants × 158 ({f['valid']['cells'] + f['train']['cells']:,} values) | {f['mismatching_values']:,} differ | "
        f"{ok(g['features_identical'])} |",
        f"| PD, validation: bundle against the Mac's recorded predictions | {f['valid']['applicants']:,} | largest "
        f"difference {f['valid']['pd_max_diff']:.1e} | {ok(f['valid']['pd_max_diff'] <= PD_TOL)} (≤ {PD_TOL:.0e}) |",
        f"| PD, training: bundle against the Phase 6 model on stored features | {f['train']['applicants']:,} | largest "
        f"difference {f['train']['pd_max_diff']:.1e} | {ok(f['train']['pd_max_diff'] <= PD_TOL)} (≤ {PD_TOL:.0e}) |",
        f"| Decisions equal Phase 7's `apply_frozen` (and its D53 flags) | {d['applicants']:,} validation | "
        f"{d['identical']:,} identical; D53 flags {d['flags_identical']:,} of {d['flag_applicants']:,} "
        f"({d['flag_domain']}) | {ok(g['decisions_identical'])} |",
        f"| Shares equal `reports/decision_policy.json` | validation | approve {d['shares'].get('approve', 0):.4%} "
        f"(reported {d['reported']['approve']:.4%}), review {d['shares'].get('review', 0):.4%} (reported "
        f"{d['reported']['review']:.4%}), decline {d['shares'].get('decline', 0):.4%} | {ok(g['shares_reproduce'])} |",
        f"| Reasons equal Phase 7's, none hidden, every file has one (D126) | {r['files']:,} declines and reviews | "
        f"{r['identical']:,} identical; {r['citing_hidden']} cite a hidden group; {r['with_reason']:.2%} with a reason | "
        f"{ok(g['reasons_identical'])} |",
        f"| One applicant at a time equals the batch (PD, decision, reasons) | {LATENCY_N} validation | "
        f"{lat['single_equals_batch']:.2%} | {ok(g['single_equals_batch'])} |",
        "",
        f"**All pass: {'yes' if all(g.values()) else 'NO'}.**",
        "",
        "## Routes on validation",
        "",
        "| Route | Applicants |",
        "| --- | --- |",
        *[f"| {k} | {v:,} |" for k, v in d["routes"].items()],
        "",
        "## In-process latency, one applicant at a time (D139)",
        "",
        f"{lat['n']} validation applicants after {lat['warmup']} warm-up calls; milliseconds.",
        "",
        "| Stage | Median | p95 | p99 | Max |",
        "| --- | --- | --- | --- | --- |",
        *[f"| {k.replace('_ms', '')} | {v['median']:.1f} | {v['p95']:.1f} | {v['p99']:.1f} | {v['max']:.1f} |"
          for k, v in ms.items()],
        "",
        f"Budget: p99 ≤ 150 ms in-process ({ok(g['latency_p99_150ms'])}). The D16 gate (p99 < 1 s) is judged on AWS "
        "from a client (step 6).",
        "",
        "Features include building the 158 features from the raw records; model includes the PD and the exact SHAP "
        "values; policy includes reason grouping and the decision.",
        "",
    ]
    path.with_suffix(".md").write_text("\n".join(lines))
    path.with_suffix(".json").write_text(json.dumps(s, indent=1, default=str) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bundle", default=bd.BUNDLE_DIR, type=Path)
    ap.add_argument("--chunk", default=20000, type=int)
    ap.add_argument("--sample", default=0, type=int, help="per fold; 0 = every applicant (the gate)")
    ap.add_argument("--time-budget", default=0, type=float, help="seconds; stop between chunks and resume next run")
    ap.add_argument("--out", default=REPORT, type=Path)
    a = ap.parse_args(argv)
    t_end = time.time() + a.time_budget if a.time_budget else float("inf")

    from credit_risk.data.split import load_split
    from credit_risk.features.build import load_stage
    from credit_risk.policy.data import model_record

    scorer = Scorer(bd.load(a.bundle))
    split = load_split()
    plan = chunks(split, a.chunk, a.sample)
    code = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()
    cache = CACHE / f"{scorer.bundle.bundle_id}_{code[:10]}_{a.chunk}_{a.sample}"
    cache.mkdir(parents=True, exist_ok=True)
    X = load_stage("C")
    rec = model_record(scorer.policy["model"])
    vi = split.index[split.fold == "valid"]
    ref_p = pd.Series(np.asarray(rec["valid_pred"][scorer.policy["seed"]], dtype="float64"), index=vi)
    results = []
    for k, (fold, ids) in enumerate(plan):
        f = cache / f"chunk_{k:03d}.pkl"
        if f.exists():
            results.append(pd.read_pickle(f))
            continue
        if time.time() > t_end:
            print(f"time budget used: {len(results)} of {len(plan)} chunks done; run again to continue")
            return
        t0 = time.time()
        res = run_chunk(fold, ids, scorer, X, ref_p if fold == "valid" else None, rec["model"])
        pd.to_pickle(res, f)
        results.append(res)
        print(f"chunk {k + 1}/{len(plan)} ({fold}, {len(ids):,}): {len(res['mismatches'])} columns differ, "
              f"PD diff {res['pd_max_diff']:.1e} [{time.time() - t0:.0f}s]")
    valid_ids = np.concatenate([ids for fold, ids in plan if fold == "valid"])
    ref = phase7_reference(scorer, X, valid_ids)
    batch = pd.concat([c["decisions"] for c in results if c["fold"] == "valid"]).set_index("SK_ID_CURR")
    lat = latency(scorer, valid_ids, batch)
    s = summarise(results, ref, lat, scorer)
    s["gates"] = gates(s)
    s["sample_per_fold"] = a.sample
    write_report(s, a.out)
    print(f"{a.out}.md: all pass = {all(s['gates'].values())}", {k: v for k, v in s["gates"].items() if not v})


if __name__ == "__main__":
    main()
