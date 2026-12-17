"""`make retrain` (ADR 0015, D284; step 4): a candidate fitted, given its policy, judged and, if it passes, registered,
each stage with the code that made the champion. Nothing here is a second implementation:

    fit       `models.fit_boost.fit_all`, the code of `make fit-boost` (D99, D100): the lockstep 5-fold CV inside the
              training fold for the number of rounds and the out-of-fold predictions, then one refit on the whole
              training fold with the candidate's seed. Resumable with --time-budget, as `make fit-boost`. Writes
              <out>/<candidate>.pkl in Phase 6's format. `fit_from: phase6` takes the stored Phase 6 record instead
    policy    D128's rule on the candidate's own out-of-fold predictions (`policy.run.key_policies`' rule): the D53 flags
              from the candidate's SHAP values (`policy.data.d53_flags`), then the lowest cutoff whose three-way policy
              declines at most the config's `decline_rate` (`policy.experiments._cap_cutoff`, 5% review capacity) and
              the band threshold that fills it (`three_way`). The policy carries the binding decline cap of D14 (10%)
              whatever rate the cutoff was set for. Fingerprinted as Phase 7 fingerprints (`policy.final.fingerprint`)
    gates     Phase 7's measurement on validation (`policy.confirm.measure`): D119's gates with D124's conventions and
              D126's reasons gate. A candidate passes when every gate passes (the age gate by 0.8 or D98's 0.75)
    champion  for a config with `compare_to_champion: true` (R4.1): the candidate's validation and out-of-fold
              predictions against the stored champion's (`data/models/phase6/cat_C.pkl`), its policy fingerprint against
              the frozen one, its exported `model.cbm` against the served bundle's
    bundle    a candidate that passes is exported with `serve.bundle.export` (CatBoost only), its own policy pinned

The test fold is never read. Validation is read, as every Phase 7 gate reading did (D111). Outputs go to
data/models/phase10/retrain/<name>/ (models, out of git): the fit, policy.json, gates.json, the SHAP caches, bundle/ and
result.json. Registration and rollback are in `models.registry_test` (R4.3).

Caches (D320): the SHAP caches are named after the record file's SHA-256 (as D125 names Phase 7's), and policy.json and
gates.json are reused only when stages.json records the same key: the record's SHA-256 and the config (and, for the
gates, the policy's fingerprint). Anything else is recomputed. A candidate that fails leaves no bundle behind, even one
an earlier passing config exported. The model is compared with the served one by content, not by bytes (D319): CatBoost
writes the snapshot folder, the finish time and a GUID into the saved file.

    python -m credit_risk.models.retrain --config configs/retrain/champion.yaml [--time-budget 150] [--out DIR]
    (make retrain ARGS="--config configs/retrain/champion.yaml --time-budget 150")
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import platform
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

OUT = Path("data/models/phase10/retrain")
P6 = Path("configs/phase6.yaml")
P5 = Path("configs/phase5.yaml")
P7 = Path("configs/phase7.yaml")
CHAMPION = Path("data/models/phase6/cat_C.pkl")
SERVED_MODEL = Path("data/models/phase8/bundle/model.cbm")
D14_CAP = 0.10                      # the binding decline cap (D14, D128), carried by every candidate's policy
CAPACITY = 0.05                     # review capacity (D128)
PD_TOL = 1e-12                      # Phase 8's tolerance between machines (`serve.api_check`), for R4.1's fallback


def load_config(path: Path) -> dict:
    c = yaml.safe_load(Path(path).read_text())
    c.setdefault("seed", 42)
    c.setdefault("labels", "as_is")
    c.setdefault("label_seed", 0)
    c.setdefault("boosting", {})
    c.setdefault("fit_from", None)
    c.setdefault("decline_rate", D14_CAP)
    c.setdefault("compare_to_champion", False)
    c.setdefault("keep_fold_models", False)
    if c["labels"] not in ("as_is", "shuffled"):
        raise SystemExit(f"labels must be as_is or shuffled, not {c['labels']!r}")
    if c["fit_from"] not in (None, "phase6"):
        raise SystemExit(f"fit_from must be empty or phase6, not {c['fit_from']!r}")
    if c["fit_from"] and (c["labels"] != "as_is" or c["boosting"] or c["keep_fold_models"]):
        raise SystemExit("fit_from takes the stored fit: labels, boosting overrides and kept fold models cannot apply")
    return c


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _dump(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def write_json(path: Path, obj) -> None:
    Path(path).write_text(json.dumps(obj, indent=1, sort_keys=True, default=_dump) + "\n")


# ----------------------------------------------------------------------------------------------------------- fit
def shuffle_labels(data, seed: int):
    """The training labels permuted (R4.2's failing candidate); validation keeps its true outcomes, so the gates
    judge the candidate against reality."""
    y = np.random.default_rng(seed).permutation(data.train.y)
    return dataclasses.replace(data, train=dataclasses.replace(data.train, y=y))


def fit(cfg: dict, out: Path, budget: float | None) -> dict | None:
    """The candidate's record (Phase 6's format), or None while the time budget runs out (run again)."""
    from credit_risk.models.tune_boost import MODELS6, load_pickle
    cid = cfg["candidate"]
    if cfg["fit_from"] == "phase6":
        rec = load_pickle(MODELS6 / f"{cid}.pkl")
        if rec is None or cfg["seed"] not in rec.get("valid_pred", {}):
            raise SystemExit(f"no stored Phase 6 fit of {cid} with seed {cfg['seed']}")
        return rec
    from credit_risk.evaluate.profit import Economics
    from credit_risk.models.fit_boost import fit_all
    from credit_risk.models.training import load_training_data
    c6 = yaml.safe_load(P6.read_text())
    if cid not in c6["candidates"]:
        raise SystemExit(f"{cid} is not a candidate of {P6}")
    c6 = {**c6, "boosting": {**c6["boosting"], **cfg["boosting"]}, "candidates": {cid: c6["candidates"][cid]}}
    p5 = yaml.safe_load(P5.read_text())
    p5 = {**p5, "seeds": [cfg["seed"]]}       # one refit, with the candidate's seed (the champion's was seeds[0] = 42)
    data = load_training_data(p5["cv"])
    if cfg["labels"] == "shuffled":
        data = shuffle_labels(data, cfg["label_seed"])
    from credit_risk.models import boost
    boost.SNAPSHOTS = out / "snapshots"        # this run's own CatBoost snapshots (D100): never another run's, whose
    #                                            names hash the settings but not the labels
    done = fit_all(c6, p5, data, [cid], Economics.load(), models=out, time_budget=budget,
                   keep_fold_models=cfg["keep_fold_models"])
    return done.get(cid)


# -------------------------------------------------------------------------------------------------------- policy
def economics(cfg7: dict):
    from credit_risk.policy.rules import PolicyEconomics
    pol = cfg7["frozen_policy"]
    return PolicyEconomics.load(false_decline=cfg7["reviewer"]["false_decline"]).with_(
        catch_model=pol["catch_model"], false_decline=pol["false_decline"])


def oof_flags(rec: dict, cfg: dict, cfg7: dict, out: Path, budget_ok, rec_sha: str) -> tuple[object, np.ndarray] | None:
    from credit_risk.policy.data import MODELS7, d53_flags, load_fold
    d = load_fold("oof", cfg["candidate"], seed=cfg["seed"], record=rec)
    cache = out / f"d53_shap_oof_{rec_sha[:12]}.parquet"        # named after the model it explains (D320, as D125)
    if cfg["fit_from"] == "phase6":             # the very model Phase 7 cached its SHAP values for (D125's key)
        from credit_risk.policy.run import file_sha
        phase7 = MODELS7 / f"d53_shap_oof_{file_sha(CHAMPION)[:12]}.parquet"
        if cfg["candidate"] == "cat_C" and phase7.exists():
            cache = phase7
    if not (d.p >= cfg7["d53"]["shap_min_pd"]).any():  # nobody at the flagging PD: no flags (D116), nothing to explain
        return d, np.zeros(len(d.ids), dtype=bool)
    flags = d53_flags(d, rec, cfg7["d53"]["shap_min_pd"], cache=cache, budget=budget_ok)
    return None if flags is None else (d, flags)


def rate_cutoff(d, e, rate: float, capacity: float, forced=None) -> float:
    """The cutoff whose three-way policy declines `rate` of applicants out of fold, WITHOUT D128's break-even floor
    (`_cap_cutoff` never goes below the break-even PD, where a decline loses money). Only for a policy that is wrong on
    purpose (R4.2's 12% candidate): bisection on the same `three_way` and approval arrays as `_cap_cutoff`."""
    from credit_risk.policy import experiments as ex
    from credit_risk.policy import metrics as mt
    lo, hi = 0.0, 0.6
    for _ in range(40):
        mid = (lo + hi) / 2
        appr = mt.contributions(ex.three_way(d, e, mid, capacity, forced)["code"], d.y, d.amount, e, p=d.p)[1]
        lo, hi = (lo, mid) if 1 - appr.mean() <= rate else (mid, hi)
    return float(hi)


def derive_policy(d, flags: np.ndarray, e, cfg: dict, cfg7: dict) -> dict:
    """D128's rule on out-of-fold predictions; the same dict, keys and fingerprint as `configs/phase7.yaml`. A
    `decline_rate` other than D14's 10% is a deliberately wrong policy: its cutoff comes from `rate_cutoff`."""
    from credit_risk.policy import experiments as ex
    from credit_risk.policy.final import fingerprint
    d.flagged = flags
    rate = float(cfg["decline_rate"])
    if rate == D14_CAP:
        cutoff = ex._cap_cutoff(d, e, rate, CAPACITY, flags)          # D128's rule, as `policy.run.key_policies`
    else:
        cutoff = rate_cutoff(d, e, rate, CAPACITY, flags)
    thr = ex.three_way(d, e, cutoff, CAPACITY, forced=flags)["threshold"]
    frozen = cfg7["frozen_policy"]
    pol = {"model": cfg["candidate"], "seed": int(cfg["seed"]), "cutoff": float(cutoff),
           "review_capacity": CAPACITY, "band_gain_threshold": float(thr), "catch_model": frozen["catch_model"],
           "false_decline": frozen["false_decline"], "d53_rule": "review", "decline_cap": D14_CAP,
           "economics": {"margin": e.margin, "lgd": e.lgd, "review_cost": e.review_cost, "catch_rate": e.catch_rate}}
    pol["fingerprint"] = fingerprint(pol)
    return pol


# --------------------------------------------------------------------------------------------------------- gates
class ShapCache:
    """Exact SHAP values of the candidate's model on validation applicants, computed in chunks and kept in a parquet
    cache (as `d53_flags` does), so a stopped run continues."""

    def __init__(self, rec: dict, X: pd.DataFrame, path: Path):
        self.model, self.X, self.path = rec["model"], X, Path(path)
        self.table = pd.read_parquet(self.path) if self.path.exists() else None

    def missing(self, ids) -> np.ndarray:
        have = set() if self.table is None else set(self.table.index)
        return np.array([i for i in ids if i not in have])

    def fill(self, ids, budget_ok, chunk: int = 2000) -> bool:
        from credit_risk.evaluate import reasons as rc
        todo = self.missing(ids)
        for start in range(0, len(todo), chunk):
            if not budget_ok():
                return False
            part = rc.contributions(self.model, self.X.loc[todo[start:start + chunk]]).astype("float32")
            self.table = part if self.table is None else pd.concat([self.table, part])
            self.table.to_parquet(self.path)
        return True

    def __call__(self, ids) -> pd.DataFrame:
        if len(ids) == 0:                                # nobody to explain (a candidate with no high PDs)
            return pd.DataFrame(columns=list(self.X.columns), dtype="float32")
        if len(self.missing(ids)):
            raise RuntimeError("SHAP values requested before they were computed")
        return self.table.loc[np.asarray(ids)]


def gates(rec: dict, pol: dict, cfg: dict, cfg7: dict, e, out: Path, budget_ok, rec_sha: str) -> dict | None:
    """Phase 7's `measure` on validation with the candidate's predictions, policy and SHAP values."""
    got = measure_validation(rec, pol, cfg, cfg7, e, out, budget_ok, rec_sha)
    if got is None:
        return None
    block = got[1]
    block["passed"] = all(v in (True, "pass", "fallback") for v in block["gates"].values())
    block["failed_gates"] = sorted(k for k, v in block["gates"].items() if v not in (True, "pass", "fallback"))
    return block


def measure_validation(rec: dict, pol: dict, cfg: dict, cfg7: dict, e, out: Path, budget_ok, rec_sha: str):
    """`confirm.measure` on validation for a candidate: (its fold, the result block, the decisions with their profit
    and approval arrays), or None if the time budget ran out. Step 5b reads the challenger through this (D335)."""
    from credit_risk.features.build import load_stage
    from credit_risk.policy.confirm import apply_frozen, flags_from_shap, group_map, measure
    from credit_risk.policy.data import load_fold
    from credit_risk.policy.rules import DECLINE, REVIEW
    d = load_fold("valid", cfg["candidate"], seed=cfg["seed"], record=rec)
    X = load_stage("C")
    gm = group_map()
    min_pd = cfg7["d53"]["shap_min_pd"]
    cache = out / f"shap_valid_{rec_sha[:12]}.parquet"            # named after the model it explains (D320)
    stored = Path("data/models/phase6/eval") / f"shap_valid_{cfg['candidate']}_{cfg['seed']}.parquet"
    if cfg["fit_from"] == "phase6" and stored.exists() and not cache.exists():
        import shutil  # the stored fit's own values, Phase 6's cache (as `confirm`)
        shutil.copyfile(stored, cache)
    shap = ShapCache(rec, X, cache)
    risky = d.ids[d.p >= min_pd]
    if not shap.fill(risky, budget_ok):
        return None
    d.flagged = flags_from_shap(d, X, gm, shap, min_pd)
    code = apply_frozen(d, e, pol)["code"]
    if not shap.fill(d.ids[(code == DECLINE) | (code == REVIEW)], budget_ok):
        return None
    d.flagged = None                                 # `measure` sets the flags again, from the same values
    block, dec = measure(d, e, pol, {**cfg7, "d53": {**cfg7["d53"], "shap_min_pd": min_pd}}, X, gm, shap)
    return d, block, dec


# ------------------------------------------------------------------------------------------------------ champion
def model_content(path: Path) -> dict:
    """A CatBoost model file's content (D319): its JSON export without `model_info`, which holds the training's finish
    time, a GUID, the output options and the snapshot folder. What is left (trees, leaf values, borders, features, CTR
    data, scale and bias) is what scores."""
    import catboost as cb
    m = cb.CatBoost()
    m.load_model(str(path))
    with tempfile.TemporaryDirectory() as tmp:
        m.save_model(str(Path(tmp) / "model.json"), format="json")
        content = json.loads((Path(tmp) / "model.json").read_text())
    content.pop("model_info", None)
    return content


def content_sha256(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def compare_to_champion(rec: dict, pol: dict, cfg7: dict, bundle_dir: Path | None) -> dict:
    """R4.1: the retrained candidate against the stored champion and the served bundle."""
    from credit_risk.models.tune_boost import load_pickle
    champ = load_pickle(CHAMPION)
    seed = 42
    a = np.asarray(rec["valid_pred"][seed], dtype="float64")
    b = np.asarray(champ["valid_pred"][seed], dtype="float64")
    oa, ob = np.asarray(rec["oof"], dtype="float64"), np.asarray(champ["oof"], dtype="float64")
    out = {"rounds": int(rec["rounds"]), "champion_rounds": int(champ["rounds"]),
           "valid_identical": bool(np.array_equal(a, b)), "valid_max_abs_diff": float(np.max(np.abs(a - b))),
           "oof_identical": bool(np.array_equal(oa, ob)), "oof_max_abs_diff": float(np.max(np.abs(oa - ob))),
           "policy_fingerprint": pol["fingerprint"], "frozen_fingerprint": cfg7["frozen_policy"]["fingerprint"],
           "policy_identical": pol["fingerprint"] == cfg7["frozen_policy"]["fingerprint"]}
    if bundle_dir is not None and (bundle_dir / "model.cbm").exists():
        out["model_cbm_sha256"] = sha256_file(bundle_dir / "model.cbm")
        out["served_model_cbm_sha256"] = sha256_file(SERVED_MODEL)
        out["model_cbm_identical"] = out["model_cbm_sha256"] == out["served_model_cbm_sha256"]   # information only
        out["model_content_sha256"] = content_sha256(model_content(bundle_dir / "model.cbm"))
        out["served_model_content_sha256"] = content_sha256(model_content(SERVED_MODEL))
        out["model_content_identical"] = out["model_content_sha256"] == out["served_model_content_sha256"]
    out["bit_identical"] = out["valid_identical"] and out["oof_identical"] and out["rounds"] == out["champion_rounds"]
    return out


def export_bundle(rec_path: Path, pol: dict, out: Path) -> dict:
    """`serve.bundle.export` with the candidate's own policy pinned (a phase7-shaped file holding it)."""
    from credit_risk.serve import bundle as bd
    with tempfile.TemporaryDirectory() as tmp:
        p7 = Path(tmp) / "phase7.yaml"
        p7.write_text(yaml.safe_dump({"frozen_policy": pol}, sort_keys=False))
        return bd.export(out / "bundle", model_file=rec_path, phase7=p7, expect=pol["fingerprint"])


# ---------------------------------------------------------------------------------------------------------- run
def stage_key(rec_sha: str, cfg: dict, *extra) -> str:
    """What a cached stage was computed from (D320): the record file, the whole config, and anything else it read."""
    return hashlib.sha256(json.dumps({"record": rec_sha, "config": cfg, "extra": list(extra)}, sort_keys=True,
                                     default=_dump).encode()).hexdigest()


def cached(out: Path, stage: str, key: str) -> dict | None:
    """The stage's stored result if stages.json says it was computed under `key`, else None (recompute)."""
    path, keys = out / f"{stage}.json", out / "stages.json"
    if not (path.exists() and keys.exists()):
        return None
    return json.loads(path.read_text()) if json.loads(keys.read_text()).get(stage) == key else None


def store(out: Path, stage: str, key: str, obj) -> None:
    write_json(out / f"{stage}.json", obj)
    keys = out / "stages.json"
    k = json.loads(keys.read_text()) if keys.exists() else {}
    write_json(keys, {**k, stage: key})


def run(cfg: dict, out: Path, budget: float | None = None, stop_after: str | None = None) -> dict | None:
    """Fit, policy, gates, export. `stop_after="policy"` stops once the policy is set out of fold, before validation
    is read (ADR 0015 D285: step 5a commits the challenger's policy before 5b reads it)."""
    start = time.time()

    def budget_ok(need: float = 30.0) -> bool:
        return budget is None or time.time() - start + need <= budget

    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "config.json", cfg)
    cfg7 = yaml.safe_load(P7.read_text())
    e = economics(cfg7)
    rec = fit(cfg, out, None if budget is None else max(budget - (time.time() - start), 0))
    if rec is None:
        print(f"{cfg['name']}: fitting; run again to continue", file=sys.stderr)
        return None
    rec_path = (Path("data/models/phase6") if cfg["fit_from"] == "phase6" else out) / f"{cfg['candidate']}.pkl"
    rec_sha = sha256_file(rec_path)
    pkey = stage_key(rec_sha, cfg)
    pol = cached(out, "policy", pkey)
    if pol is None:
        got = oof_flags(rec, cfg, cfg7, out, budget_ok, rec_sha)
        if got is None:
            print(f"{cfg['name']}: out-of-fold SHAP values; run again to continue", file=sys.stderr)
            return None
        pol = derive_policy(*got, e, cfg, cfg7)
        store(out, "policy", pkey, pol)
    if stop_after == "policy":
        return {"name": cfg["name"], "candidate": cfg["candidate"], "seed": cfg["seed"], "policy": pol,
                "record": str(rec_path), "record_sha256": rec_sha,
                "machine": f"{platform.system()} {platform.machine()}"}
    gkey = stage_key(rec_sha, cfg, pol["fingerprint"])
    block = cached(out, "gates", gkey)
    if block is None:
        block = gates(rec, pol, cfg, cfg7, e, out, budget_ok, rec_sha)
        if block is None:
            print(f"{cfg['name']}: validation SHAP values; run again to continue", file=sys.stderr)
            return None
        store(out, "gates", gkey, block)
    res = {"name": cfg["name"], "candidate": cfg["candidate"], "seed": cfg["seed"], "labels": cfg["labels"],
           "fit_from": cfg["fit_from"], "decline_rate": cfg["decline_rate"], "boosting": cfg["boosting"],
           "machine": f"{platform.system()} {platform.machine()}", "record": str(rec_path),
           "record_sha256": rec_sha, "policy": pol, "passed": block["passed"],
           "failed_gates": block["failed_gates"], "gates": block["gates"],
           "summary": {k: block["summary"][k] for k in ("lift", "declined", "reviewed", "default_auto_approved",
                                                        "thin_approval_ratio")}
           | {"age_ratio": block["summary"]["age_band"]["repayer_ratio"],
              "gender_ratio": block["summary"]["gender"]["repayer_ratio"]},
           "registered": False}
    bundle = None
    if block["passed"] and rec["model"].lib == "catboost":
        res["bundle"] = export_bundle(rec_path, pol, out)
        bundle = out / "bundle"
    elif block["passed"]:
        res["bundle"] = None                   # the served bundle is CatBoost's native format (D133)
    else:
        res["refused"] = f"failed gate(s): {', '.join(block['failed_gates'])}; not exported, never registered"
        if (out / "bundle").exists():          # an earlier, passing config's export: never left beside a refusal
            import shutil
            shutil.rmtree(out / "bundle")
    if cfg["compare_to_champion"]:
        res["champion"] = compare_to_champion(rec, pol, cfg7, bundle)
    write_json(out / "result.json", res)
    verdict = "passes every gate" if res["passed"] else res["refused"]
    print(f"{cfg['name']}: {verdict}", file=sys.stderr)
    return res


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--time-budget", type=float, default=None, help="seconds; stop before a step would overrun")
    ap.add_argument("--out", type=Path, default=OUT, help="results go to OUT/<config name>/")
    ap.add_argument("--stop-after", choices=["policy"], default=None,
                    help="stop once the policy is set out of fold (validation not read)")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    res = run(cfg, a.out / cfg["name"], a.time_budget, a.stop_after)
    if res is not None and a.stop_after:
        print(json.dumps(res, indent=1, default=_dump), file=sys.stderr)
        return
    if res is not None:
        keep = ("passed", "failed_gates", "summary", "champion")
        print(json.dumps({k: res[k] for k in keep if k in res}, indent=1, default=_dump), file=sys.stderr)


if __name__ == "__main__":
    main()
