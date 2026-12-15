"""Phase 10 step 4 (ADR 0015, D284; R4.1-R4.3): `make retrain`, the refusal of failing candidates, and promotion and
rollback on a copy of the registry with the real one untouched."""
import json
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pytest
import yaml
from _require import require

from credit_risk.models import registry_test as rt
from credit_risk.models import retrain as rn
from credit_risk.models import retrain_report as rr

CONFIGS = Path("configs")
FROZEN = "a524b440a9fdd01ffeed0f54e418dcb61b03ab821b7bcd2f4024df2da4580323"
STORED = [Path("data/models/phase6/cat_C.pkl"), Path("data/processed/features_C.parquet"),
          Path("data/models/phase7/valid_results.json"), Path("data/models/phase8/bundle/model.cbm")]


def test_configs_load_and_bad_ones_are_refused(tmp_path):
    names = {p.stem: rn.load_config(p) for p in sorted((CONFIGS / "retrain").glob("*.yaml"))}
    assert set(names) == {"champion", "shuffled", "cap12"}
    assert all(c["name"] == n and c["candidate"] == "cat_C" and c["seed"] == 42 for n, c in names.items())
    assert names["champion"]["compare_to_champion"] and not names["champion"]["fit_from"]
    assert names["champion"]["boosting"] == {} and names["champion"]["labels"] == "as_is"   # exactly Phase 6's fit
    assert names["shuffled"]["labels"] == "shuffled" and names["cap12"]["decline_rate"] == 0.12
    bad = tmp_path / "bad.yaml"
    for body, msg in (({"name": "x", "candidate": "cat_C", "labels": "noisy"}, "labels"),
                      ({"name": "x", "candidate": "cat_C", "fit_from": "phase6", "boosting": {"max_rounds": 9}},
                       "stored fit")):
        bad.write_text(yaml.safe_dump(body))
        with pytest.raises(SystemExit, match=msg):
            rn.load_config(bad)


def test_shuffled_labels_permute_training_only():
    import dataclasses

    @dataclasses.dataclass
    class Fold:
        y: np.ndarray

    @dataclasses.dataclass
    class Data:
        train: Fold
        valid: Fold

    y = np.r_[np.zeros(90), np.ones(10)].astype(int)
    d = Data(Fold(y.copy()), Fold(y.copy()))
    s = rn.shuffle_labels(d, 0)
    assert sorted(s.train.y) == sorted(y) and not np.array_equal(s.train.y, y)   # same labels, other order
    assert np.array_equal(s.valid.y, y) and np.array_equal(d.train.y, y)          # validation and input untouched
    assert np.array_equal(rn.shuffle_labels(d, 0).train.y, s.train.y)            # seeded


def test_snapshots_are_the_runs_own(monkeypatch, tmp_path):
    """D100's snapshot names hash the settings, not the labels: each retrain resumes only its own."""
    from credit_risk.models import boost
    seen = {}

    def fake_fit_all(c6, p5, data, ids, econ, models, time_budget):
        seen["snap"], seen["seeds"], seen["models"] = boost.SNAPSHOTS, p5["seeds"], models
        seen["boosting"] = c6["boosting"]
        return {}
    import credit_risk.models.fit_boost as fb
    import credit_risk.models.training as tr
    monkeypatch.setattr(fb, "fit_all", fake_fit_all)
    monkeypatch.setattr(tr, "load_training_data", lambda cv, **k: None)
    monkeypatch.setattr(boost, "SNAPSHOTS", boost.SNAPSHOTS)
    cfg = rn.load_config(CONFIGS / "retrain" / "champion.yaml")
    assert rn.fit(cfg, tmp_path / "champion", None) is None
    assert seen["snap"] == tmp_path / "champion" / "snapshots" and seen["seeds"] == [42]
    p6 = yaml.safe_load((CONFIGS / "phase6.yaml").read_text())["boosting"]
    assert seen["boosting"] == p6 and seen["models"] == tmp_path / "champion"   # Phase 6's settings, unchanged


@pytest.mark.skipif(not all(p.exists() for p in STORED), reason="needs the stored Phase 6-8 models and data")
def test_the_stored_champion_gives_the_frozen_policy_and_phase7_gates(tmp_path):
    """The policy and gate path of `make retrain`, on the stored fit: D128's rule must give a524b440 and Phase 7's
    validation reading, and the exported model.cbm must be the served one (R4.1 without the fit)."""
    require("catboost")
    cfg = {**rn.load_config(CONFIGS / "retrain" / "champion.yaml"), "name": "stored", "fit_from": "phase6"}
    res = rn.run(cfg, tmp_path / "stored")
    assert res["passed"] and res["policy"]["fingerprint"] == FROZEN
    ch = res["champion"]
    assert ch["bit_identical"] and ch["policy_identical"] and ch["model_cbm_identical"]
    p7 = json.loads(Path("data/models/phase7/valid_results.json").read_text())
    g = json.loads((tmp_path / "stored" / "gates.json").read_text())
    assert g["gates"] == p7["gates"]
    a, b = dict(rr._numbers(p7["summary"])), dict(rr._numbers(g["summary"]))
    assert len(set(a) & set(b)) >= 30 and all(a[k] == b[k] for k in set(a) & set(b))


@pytest.mark.skipif(not all(p.exists() for p in STORED), reason="needs the stored Phase 6-8 models and data")
def test_a_candidate_past_the_cap_is_refused_and_not_exported(tmp_path):
    """R4.2 (b) on the stored fit: 12% declines out of fold fails D14's cap on validation; nothing is exported."""
    require("catboost")
    res = rn.run(rn.load_config(CONFIGS / "retrain" / "cap12.yaml"), tmp_path / "cap12")
    assert not res["passed"] and res["failed_gates"] == ["decline_cap_d14"]
    assert res["summary"]["declined"] > 0.105 and res["policy"]["decline_cap"] == 0.10
    assert not (tmp_path / "cap12" / "bundle").exists() and "never registered" in res["refused"]


# ------------------------------------------------------------------------------------------------- registry (R4.3)
def _fake_registry(tmp_path: Path) -> tuple[Path, Path]:
    db, art = tmp_path / "mlflow.db", tmp_path / "mlartifacts"
    (art / "run1" / "bundle").mkdir(parents=True)
    (art / "run1" / "bundle" / "model.cbm").write_bytes(b"model")
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE registered_model_aliases (name TEXT, alias TEXT, version INTEGER);"
                      "CREATE TABLE model_versions (name VARCHAR(256), version INTEGER, source VARCHAR(500));"
                      "CREATE TABLE experiments (artifact_location VARCHAR(256));")
    uri = art.resolve().as_uri()
    con.execute("INSERT INTO registered_model_aliases VALUES ('credit-risk-system', 'production', 1)")
    con.execute("INSERT INTO model_versions VALUES ('credit-risk-system', 1, ?)", (f"{uri}/run1/bundle",))
    con.execute("INSERT INTO experiments VALUES (?)", (uri,))
    con.commit()
    con.close()
    return db, art


def test_registry_state_reads_without_writing(tmp_path):
    db, art = _fake_registry(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    s = rt.registry_state(db, art)
    assert s["aliases"] == {"credit-risk-system@production": 1} and s["versions"] == [1] and s["artifact_files"] == 1
    assert rt.registry_state(db, art) == s and sorted(p.name for p in tmp_path.iterdir()) == before  # no journal
    (art / "run1" / "bundle" / "model.cbm").write_bytes(b"other")
    assert rt.registry_state(db, art)["sha256"] != s["sha256"]                    # any artefact change shows


def test_repoint_moves_every_uri_and_leaves_none(tmp_path):
    db, art = _fake_registry(tmp_path)
    copy = tmp_path / "copy.db"
    shutil.copyfile(db, copy)
    new = (tmp_path / "scratch").resolve().as_uri()
    assert rt.repoint(copy, art.resolve().as_uri(), new) == 2
    con = sqlite3.connect(copy)
    assert con.execute("SELECT source FROM model_versions").fetchone()[0] == f"{new}/run1/bundle"
    assert con.execute("SELECT artifact_location FROM experiments").fetchone()[0] == new
    con.close()
    assert rt.registry_state(db, art)["db_files"] == {str(db): rt.sha256_file(db)}  # the original is not touched


def test_promotion_and_rollback_on_a_copy(tmp_path, monkeypatch):
    """R4.3 end to end on a temporary 'real' registry: the candidate promoted then rolled back on the copy, the
    'real' one byte for byte the same afterwards."""
    require("mlflow")
    from test_serve import _tiny_bundle

    from credit_risk.serve import bundle as bd
    from credit_risk.serve import register as rg
    work = tmp_path / "work"
    work.mkdir()
    served, _, _ = _tiny_bundle(work)
    pol = json.loads((served / "policy.json").read_text())
    body = {k: v for k, v in pol.items() if k != "fingerprint"} | {"cutoff": 0.3}
    cand_pol = {**body, "fingerprint": bd.policy_fingerprint(body)}
    retrain = tmp_path / "retrain"
    (work / "p7c.yaml").write_text(yaml.safe_dump({"frozen_policy": cand_pol}))
    bd.export(retrain / "champion" / "bundle", work / "cat_C.pkl", work / "p7c.yaml", work / "reasons.yaml",
              work / "manifest.json", CONFIGS / "data_contract.json", expect=None)
    (retrain / "champion" / "result.json").write_text(json.dumps(
        {"name": "champion", "candidate": "cat_C", "seed": 42, "passed": True, "policy": cand_pol}))
    for name, gate in (("shuffled", "lift_d12"), ("cap12", "decline_cap_d14")):
        (retrain / name).mkdir()
        (retrain / name / "result.json").write_text(json.dumps({"passed": False, "failed_gates": [gate]}))
    real = tmp_path / "real"
    real.mkdir()
    tracking = f"sqlite:///{real / 'mlflow.db'}"
    tr = work / "test_result.json"
    tr.write_text(json.dumps({"summary": {"lift": 0.1, "declined": 0.1, "age_band": {"repayer_ratio": 0.8}},
                              "ci": {"lift": [0.1, 0.2]}, "gates": {}, "git_commit": "x"}))
    rg.register(served, tracking=tracking, artifacts=real / "mlartifacts", test_result=tr, allow_dirty=True,
                expect=None)
    monkeypatch.setattr(rt, "DB", real / "mlflow.db")
    monkeypatch.setattr(rt, "RETRAIN", retrain)
    monkeypatch.setattr(rt, "OUT", retrain / "registry_test.json")
    monkeypatch.setattr(rg, "ARTIFACTS", real / "mlartifacts")
    monkeypatch.setattr(bd, "BUNDLE_DIR", served)
    monkeypatch.setattr(bd, "FROZEN_POLICY", pol["fingerprint"])
    before = rt.registry_state(real / "mlflow.db", real / "mlartifacts")
    out = rt.run("champion")
    assert out["pass"] and out["real_untouched"] and out["uris_repointed"] > 0
    assert out["promoted"]["is_candidate"] and out["rolled_back"]["identical_to_served"]
    assert out["copy_versions"] == [1, 2] and out["rolled_back"]["version"] == 1 and out["challenger"] == 2
    assert rt.registry_state(real / "mlflow.db", real / "mlartifacts") == before
    c = rg._client(tracking)
    assert [int(v.version) for v in c.search_model_versions("name='credit-risk-system'")] == [1]  # nothing added
    shutil.rmtree(retrain / "champion" / "bundle")
    (retrain / "champion" / "result.json").write_text(json.dumps({"passed": False, "policy": cand_pol}))
    with pytest.raises(SystemExit, match="refused"):
        rt.run("champion")                                     # a failed candidate is never registered


def test_report_marks_what_has_not_run(tmp_path, monkeypatch):
    monkeypatch.setattr(rr, "RETRAIN", tmp_path / "none")
    s = rr.write(tmp_path)
    assert s["R4.1"]["status"] == s["R4.3"]["status"] == "not run"
    assert all(v["status"] == "not run" for v in s["R4.2"].values())
    assert "Not run yet" in (tmp_path / "retraining.md").read_text()
