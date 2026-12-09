"""`make policy`: experiments E1-E4, E6, E7 and the D53 rule on out-of-fold predictions (ADR 0012, D111-D116); once
the policy is frozen (configs/phase7.yaml `frozen_policy`), its confirmation on the validation fold.

Steps are cached in data/models/phase7/ and the run resumes after a time budget (`--time-budget S`). Every cache is
keyed by its inputs (D125): the economics, configs/phase7.yaml, the reason groups, the gates, the model file and the
policy code; a change of any of them recomputes.
    flags      D53 flags from exact SHAP values of the seed 42 model (training applicants with PD >= d53.shap_min_pd)
    E3b        D123 first: its rule decides the catch model (flat or risk-scaled) that every other experiment uses
    oof        E1-E4, E6, E7, conformal zone, D53 cost, and the key policies with paired bootstrap intervals
    valid      only with a frozen policy (D128): the same measures on validation, gates (D119, D124), the reasons
               gate (D126), out of fold beside validation, false-decline sensitivity, and the D105 check (D118)
Outputs: reports/decision_policy.md, reports/decision_policy.json, reports/figures/decision_policy_cutoff.png
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import yaml

from credit_risk.policy import experiments as ex
from credit_risk.policy import metrics as mt
from credit_risk.policy.data import MODELS7, d53_flags, load_fold, model_record
from credit_risk.policy.data import model_file as data_model_file
from credit_risk.policy.rules import APPROVE, DECLINE, PolicyEconomics

P7 = Path("configs/phase7.yaml")
BASE = Path("configs/baselines.yaml")
KEYED = (Path("configs/economics.yaml"), P7, Path("configs/reason_codes.yaml"), BASE)
CODE = Path(__file__).parent


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def cache_key(model_file: Path, files=KEYED, code_dir: Path = CODE) -> str:
    """D125: one hash of everything a cached result depends on."""
    h = hashlib.sha256()
    for f in [*files, model_file, *sorted(Path(code_dir).glob("*.py"))]:
        h.update(str(f.name).encode())
        h.update(file_sha(f).encode())
    return h.hexdigest()


def _dump(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.bool_,)):
        return bool(o)
    raise TypeError(type(o))


def _save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=_dump, allow_nan=True) + "\n")


def _load(path: Path):
    return json.loads(path.read_text()) if path.exists() else None


def key_policies(d, e: PolicyEconomics, cfg: dict) -> dict:
    """The settings the owner chooses between (D122), each as {cutoff, capacity, d53, code}."""
    cap = cfg["experiments"]["E4"]["capacity"]
    flags = d.flagged if d.flagged is not None and cfg["d53"]["rule"] == "review" else None
    t10 = ex._cap_cutoff(d, e, 0.10, 0.0)
    t10b = ex._cap_cutoff(d, e, 0.10, cap, flags)
    out = {"two_way_break_even": (e.break_even, 0.0, None),
           "two_way_decline_10": (t10, 0.0, None),
           "three_way_break_even": (e.break_even, cap, None)}
    if flags is not None:
        out["three_way_break_even_d53"] = (e.break_even, cap, flags)
        out["three_way_decline_10_d53"] = (t10b, cap, flags)
    else:
        out["three_way_decline_10"] = (t10b, cap, None)
    res = {}
    for k, (t, c, f) in out.items():
        pol = ex.three_way(d, e, t, c, forced=f)
        res[k] = {"cutoff": float(t), "capacity": c, "d53": f is not None, "band_threshold": pol["threshold"],
                  "code": pol["code"], "split": ex.band_split(d, pol, e) if c else None}
    return res


def primary_catch_model(cfg: dict, e3b: dict) -> str:
    """D123: the config may name the catch model; `d123` (the default) applies the pre-registered rule."""
    m = cfg["reviewer"].get("catch_model", "d123")
    return e3b["primary_catch_model"] if m == "d123" else m


def run_oof(cfg: dict, e: PolicyEconomics, budget, cache: bool = True) -> dict | None:
    out_path = MODELS7 / "oof_results.json"
    model_file = data_model_file(cfg["model"])
    key = cache_key(model_file)
    done = (_load(out_path) if cache else None) or {}
    if done.get("cache_key") != key:
        if done:
            print("inputs changed since the cached results (D125): recomputing")
        done = {"cache_key": key}
    rec = model_record(cfg["model"])
    d = load_fold("oof", cfg["model"], record=rec)
    flags = d53_flags(d, rec, cfg["d53"]["shap_min_pd"], budget=lambda: budget(40),
                      cache=MODELS7 / f"d53_shap_oof_{file_sha(model_file)[:12]}.parquet")
    if flags is None:
        print("time budget reached while computing D53 SHAP values; run again to continue")
        return None
    d.flagged = flags
    X = cfg["experiments"]
    if "E3b" not in done:                                          # D123 first: it decides the catch model
        done["E3b"] = ex.e3b(d, e, X["E3b"])
        if cache:
            _save(out_path, done)
    done["catch_model"] = primary_catch_model(cfg, done["E3b"])
    e = e.with_(catch_model=done["catch_model"])
    steps = {"E4": lambda: ex.e4_curve(d, e, X["E4"]), "E1": lambda: ex.e1_capacity(d, e, X["E1"]),
             "E2": lambda: ex.e2_grid(d, e, X["E2"]), "E3": lambda: ex.e3_reviewer(d, e, X["E3"]),
             "E6": lambda: ex.e6_term(d, e, X["E4"]), "E7": lambda: ex.e7_thin(d, e, X["E7"], forced=None),
             "D53": lambda: ex.d53(d, e, X["E4"]["capacity"]),
             "conformal": lambda: ex.conformal(d, e, X["E4"]["capacity"])}
    for k, f in steps.items():
        if k in done:
            continue
        if not budget(30):
            if cache:
                _save(out_path, done)
            print(f"time budget reached before {k}; run again to continue")
            return None
        t0 = time.time()
        done[k] = f()
        print(f"{k}: {time.time() - t0:.1f} s")
        if cache:
            _save(out_path, done)
    if "policies" not in done:
        if not budget(150):
            print("time budget reached before the bootstrap; run again to continue")
            return None
        pols = key_policies(d, e, cfg)
        base = mt.contributions(np.full(len(d), APPROVE), d.y, d.amount, e)[0]
        trip = {k: (*mt.contributions(v["code"], d.y, d.amount, e, p=d.p), base) for k, v in pols.items()}
        g = ex.groups(d)
        ci = mt.bootstrap(trip, d.y, d.amount, g["age_band"], g["gender"], cfg["bootstrap"]["reps"],
                          cfg["bootstrap"]["seed"])
        bcfg = yaml.safe_load(BASE.read_text())
        done["policies"] = {}
        for k, v in pols.items():
            s = ex.summarize(d, v["code"], e)
            done["policies"][k] = {**{kk: vv for kk, vv in v.items() if kk != "code"}, "summary": s, "ci": ci[k],
                                   "gates": mt.gates(s, bcfg["targets"], cfg["fallback_age_ratio"], 0.10)}
        two = np.where(d.p < e.break_even, APPROVE, DECLINE)
        pt = mt.contributions(two, d.y, d.amount, e, p=d.p)
        p10 = mt.contributions(pols["two_way_decline_10"]["code"], d.y, d.amount, e, p=d.p)
        done["cap_cost"] = {"profit_diff": mt.paired_difference(p10, pt, d.y, cfg["bootstrap"]["reps"],
                                                                cfg["bootstrap"]["seed"]),
                            "age_diff": mt.paired_difference(p10, pt, d.y, cfg["bootstrap"]["reps"],
                                                             cfg["bootstrap"]["seed"], what="age",
                                                             age_band=g["age_band"])}
        done["rows"] = int(len(d))
        done["observed_default"] = float(d.y.mean())
        done["mean_pd"] = float(d.p.mean())
        if cache:
            _save(out_path, done)
    return done


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Phase 7 decision policy (ADR 0012).")
    ap.add_argument("--time-budget", type=float, default=None)
    ap.add_argument("--reports", type=Path, default=Path("reports"))
    ap.add_argument("--fresh", action="store_true", help="recompute the cached experiment results (not the SHAP cache)")
    ap.add_argument("--no-cache", action="store_true", help="compute in memory, read and write no cached results "
                    "(used by `make check-reports`; the D53 SHAP cache is still read)")
    a = ap.parse_args(argv)
    start = time.time()

    def budget(need: float = 60.0) -> bool:
        return a.time_budget is None or time.time() - start + need <= a.time_budget

    if a.fresh and (MODELS7 / "oof_results.json").exists():
        (MODELS7 / "oof_results.json").unlink()
    cfg = yaml.safe_load(P7.read_text())
    e = PolicyEconomics.load(false_decline=cfg["reviewer"]["false_decline"])
    oof = run_oof(cfg, e, budget, cache=not a.no_cache)
    if oof is None:
        return
    from credit_risk.policy.final import verify_frozen
    frozen = verify_frozen(cfg, {"margin": e.margin, "lgd": e.lgd, "review_cost": e.review_cost,
                                 "catch_rate": e.catch_rate})
    if frozen:
        kp = oof["policies"].get("three_way_decline_10_d53", {})
        same = abs(kp.get("cutoff", -1) - frozen["cutoff"]) < 1e-12 and \
            abs(kp.get("band_threshold", -1) - frozen["band_gain_threshold"]) < 1e-6 * frozen["band_gain_threshold"]
        if not same or oof["catch_model"] != frozen["catch_model"]:
            raise SystemExit("the out-of-fold results no longer give the frozen policy's cutoff or band threshold: "
                             "something upstream changed since D128; investigate before going on")
        oof["frozen"] = {"policy": "three_way_decline_10_d53", "fingerprint": frozen["fingerprint"]}
    valid = None
    if frozen:                      # step 6: the frozen policy on validation (D111), cached by the same inputs (D125)
        from credit_risk.policy.confirm import confirm
        vpath = MODELS7 / "valid_results.json"
        cached = _load(vpath) if not a.no_cache else None
        if cached and cached.get("cache_key") == oof["cache_key"]:
            valid = cached
        else:
            valid = {"cache_key": oof["cache_key"], **confirm(cfg, e, oof, cfg["d53"]["shap_min_pd"])}
            if not a.no_cache:
                _save(vpath, valid)
    from credit_risk.policy.report import write
    e = e.with_(catch_model=oof["catch_model"])
    strip = lambda x: None if x is None else {k: v for k, v in x.items() if k != "cache_key"}  # noqa: E731  (D125:
    # the key hashes the code too, so it lives in the caches, not in the committed report)
    write({"economics": e.__dict__ | {"break_even": e.break_even}, "config": cfg, "oof": strip(oof),
           "valid": strip(valid)}, a.reports)
    print(f"report -> {a.reports}/decision_policy.md")


if __name__ == "__main__":
    main()
