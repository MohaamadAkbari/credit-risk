"""Phase 10 step 6 (ADR 0015 D286, D345, D346): the shadow package and shadow scoring from the decision log."""
import json
import pickle
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from _require import require

from credit_risk.models import shadow as sh
from credit_risk.serve import bundle as bd

RELEASE = Path("data/models/phase8/bundle")
SMOKE = Path("data/models/phase9/smoke/decisions.sqlite")
needs_release = pytest.mark.skipif(not (RELEASE / "features.json").exists(), reason="needs the release bundle")
needs_data = pytest.mark.skipif(not all(p.exists() for p in (RELEASE / "model.cbm", SMOKE, sh.RECORD,
                                                             Path("data/processed/features_C.parquet"))),
                                reason="needs the release bundle, the smoke log and the stored models")


def _tiny_package(tmp_path: Path, seed: int = 42):
    """A shadow package around a tiny XGBoost model on the release bundle's 158 features (synthetic data)."""
    require("xgboost")
    from credit_risk.models import boost
    feats = json.loads((RELEASE / "features.json").read_text())
    cats = {c: ["a", "b"] for c in feats["categorical"]}
    rng = np.random.default_rng(0)
    X = pd.DataFrame({c: rng.normal(size=200).astype("float32") for c in feats["features"]})
    for c in feats["categorical"]:
        X[c] = pd.Categorical(rng.choice(["a", "b"], 200), categories=["a", "b"])
    y = (rng.random(200) < 0.3).astype(int)
    L = boost.lib("xgboost")
    blob, _, _ = L.grow(None, [], {"objective": "binary:logistic", "max_depth": 2, "eta": 0.3, "nthread": 1},
                        L.dataset(X, y), 8, seed, 8)
    model = boost.BoostModel("xgboost", feats["features"], {}, 8, seed, 8, blob=blob, done_rounds=8)
    record = tmp_path / "xgb_C.pkl"
    record.write_bytes(pickle.dumps({"id": "xgb_C", "model": model}))
    body = {**{k: v for k, v in yaml.safe_load(Path("configs/phase7.yaml").read_text())["frozen_policy"].items()
               if k != "fingerprint"}, "model": "xgb_C", "seed": seed, "cutoff": 0.3}
    pol = {**body, "fingerprint": bd.policy_fingerprint(body)}
    committed = tmp_path / "challenger.yaml"
    committed.write_text(yaml.safe_dump({"challenger_policy": pol}))
    man = sh.export(tmp_path / "pkg", record, committed, RELEASE, categories=cats)
    return man, pol, X, model


@needs_release
def test_package_loads_only_as_exported(tmp_path):
    man, pol, X, model = _tiny_package(tmp_path)
    b, cats = sh.load(tmp_path / "pkg", expect=pol["fingerprint"])
    assert b.manifest["package_id"] == man["package_id"] and b.version.endswith(f"bundle-{man['package_id']}")
    np.testing.assert_array_equal(b.model.predict_proba(X), model.predict_proba(X))      # the stored bytes, unchanged
    with pytest.raises(ValueError, match="frozen policy"):
        sh.load(tmp_path / "pkg", expect="0" * 64)                                     # pinned to its own policy
    shutil.copytree(tmp_path / "pkg", tmp_path / "bad")
    (tmp_path / "bad" / "model.ubj").write_bytes((tmp_path / "pkg" / "model.ubj").read_bytes() + b"x")
    with pytest.raises(ValueError, match="hash"):
        sh.load(tmp_path / "bad", expect=pol["fingerprint"])
    p = json.loads((tmp_path / "pkg" / "policy.json").read_text())
    shutil.copytree(tmp_path / "pkg", tmp_path / "edited")
    (tmp_path / "edited" / "policy.json").write_text(json.dumps({**p, "cutoff": 0.2}))
    with pytest.raises(ValueError):
        sh.load(tmp_path / "edited", expect=pol["fingerprint"])


@needs_release
def test_the_policy_must_be_the_records(tmp_path):
    _tiny_package(tmp_path)
    pol = yaml.safe_load((tmp_path / "challenger.yaml").read_text())["challenger_policy"]
    body = {**{k: v for k, v in pol.items() if k != "fingerprint"}, "seed": 7}
    (tmp_path / "other.yaml").write_text(yaml.safe_dump({"challenger_policy": {**body,
                                                                               "fingerprint": bd.policy_fingerprint(body)}}))
    with pytest.raises(ValueError, match="not the model"):
        sh.export(tmp_path / "pkg2", tmp_path / "xgb_C.pkl", tmp_path / "other.yaml", RELEASE, categories={})


@needs_release
def test_frame_restores_training_categories_and_counts_unknowns(tmp_path):
    _, pol, X, model = _tiny_package(tmp_path)
    sc = sh.ShadowScorer(*sh.load(tmp_path / "pkg", expect=pol["fingerprint"]))
    F = X.copy()
    c0 = sc.bundle.categorical[0]
    for c in sc.bundle.categorical:                                    # as the log returns them: strings or None
        F[c] = F[c].astype(object)
    F.loc[F.index[0], c0] = "zzz"                                      # not a training category
    F.loc[F.index[1], c0] = None
    G, unknown = sc.frame(F)
    assert unknown == 1 and list(G[c0].cat.categories) == ["a", "b"] and G[c0].isna().sum() == 2
    keep = F.index[2:]
    np.testing.assert_array_equal(sc.pd_only(F.loc[keep]), model.predict_proba(X.loc[keep]))
    p, shap = sc.predict(F.loc[keep])
    assert list(shap.columns) == [*sc.bundle.features, "expected_value"] and len(p) == len(keep)


def test_shares_count_routes():
    t = pd.DataFrame({"champion_decision": ["approve", "approve", "review", "decline", "decline"],
                      "challenger_decision": ["approve", "review", "approve", "approve", "decline"],
                      "champion_route": ["below_cutoff"] * 5, "challenger_route": ["below_cutoff"] * 5})
    s = sh.shares(t)
    assert s["differ"] == 3 and s["share"] == pytest.approx(0.6)
    assert s["only_challenger_approves"] == 2 and s["only_champion_approves"] == 1
    assert s["champion_to_challenger"]["decline->approve"] == 1 and sum(s["champion_to_challenger"].values()) == 3


@needs_data
def test_the_champion_through_the_shadow_path_gives_its_logged_decisions():
    """The plumbing: the served Scorer fed by `shadow_table` from a log reproduces that log (D147)."""
    require("catboost")
    from credit_risk.monitor import log as mlog
    from credit_risk.serve.scorer import Scorer
    L = mlog.read(SMOKE, immutable=True)
    t, unknown = sh.shadow_table(L, Scorer(bd.load(), threads=-1))
    assert unknown == 0 and len(t) == len(L.decisions)
    assert (t["challenger_decision"] == t["champion_decision"]).all()
    assert (t["challenger_route"] == t["champion_route"]).all()
    assert np.abs(t["challenger_pd"] - t["champion_pd"]).max() <= 1e-12


@needs_data
def test_r61_on_the_smoke_log(tmp_path):
    """R6.1's checks on a real log: every decision scored, twice identical, the log unchanged, the stored table
    reproduced; a changed stored table is caught."""
    require("xgboost")
    require("catboost")
    sh.export(tmp_path / "pkg")
    sc = sh.ShadowScorer(*sh.load(tmp_path / "pkg"))
    before = sh.log_files(SMOKE)
    r = sh.run_log(SMOKE, tmp_path / "smoke", sc)
    assert r["r61"] and r["log_unchanged"] and r["unknown_category_values"] == 0 and sh.log_files(SMOKE) == before
    assert sh.run_log(SMOKE, tmp_path / "smoke", sc)["stored_reproduced"]
    t = pd.read_parquet(tmp_path / "smoke" / "shadow.parquet")
    t.iloc[0, t.columns.get_loc("challenger_pd")] += 1e-9
    t.to_parquet(tmp_path / "smoke" / "shadow.parquet")
    again = sh.run_log(SMOKE, tmp_path / "smoke", sc)
    assert not again["stored_reproduced"] and not again["r61"]
