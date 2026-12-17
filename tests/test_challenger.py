"""Phase 10 step 5a (ADR 0015 D285, D292, D297): the challenger's policy committed before validation is read, R5.2's
thin-file SD from Phase 7's own resamples, and D292's calibration diagnostic."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from _require import require

from credit_risk.models import challenger as ch

STORED = [Path("data/models/phase6/cat_C.pkl"), Path("data/models/phase6/xgb_C.pkl"),
          Path("data/processed/features_C.parquet"), Path("data/models/phase7/valid_results.json"),
          Path("data/models/phase6/eval/shap_valid_cat_C_42.parquet")]
needs_data = pytest.mark.skipif(not all(p.exists() for p in STORED), reason="needs the stored Phase 6-7 models and data")


def test_oe_is_docs48s_interval():
    p = np.array([0.15, 0.15, 0.17, 0.17, 0.30, 0.05])
    y = np.array([1, 0, 0, 1, 1, 0])
    r = ch.oe(p, y, 0.14, 0.18)                       # four files in the band; the 0.30 and 0.05 are outside
    e, o = 0.64, 2.0
    se = np.sqrt(2 * 0.15 * 0.85 + 2 * 0.17 * 0.83) / e
    assert r["files"] == 4 and r["oe"] == pytest.approx(o / e)
    assert r["ci"] == pytest.approx([o / e - 1.96 * se, o / e + 1.96 * se])
    assert ch.oe(p, y, 0.40, 0.50) == {"band": [0.40, 0.50], "files": 0}
    assert ch.oe(np.array([0.14, 0.18]), np.array([1, 1]), 0.14, 0.18)["files"] == 1   # (lo, hi]: 0.14 is outside


def test_readings_follow_d292():
    def band(lo, hi):
        return {"ci": [lo, hi]}
    ok = {"oof_identical": True, "valid_identical": True}
    base = {"final": [None, band(1.07, 1.25)], "folds_check": ok}
    assert "refit" in ch.reading({**base, "fold_mean": [None, band(0.95, 1.10)]})
    assert "selection" in ch.reading({**base, "fold_mean": [None, band(1.02, 1.20)]})
    assert "includes 1" in ch.reading({"final": [None, band(0.98, 1.10)], "folds_check": ok,
                                       "fold_mean": [None, band(0.95, 1.10)]})
    assert ch.reading({"final": [None, band(1.07, 1.25)], "folds_check": {}}).startswith("open")
    bad = {**base, "fold_mean": [None, band(0.95, 1.10)], "folds_check": {"oof_identical": False}}
    assert "does not reproduce" in ch.reading(bad)


def test_the_paired_difference_decides_when_present():
    ok = {"oof_identical": True, "valid_identical": True}

    def pf(lo, hi):
        return [{"band": [0.14, 0.18], "difference": 0.059, "ci": [lo, hi]}]
    base = {"final": [None, {"ci": [1.07, 1.25]}], "folds_check": ok, "fold_mean": [None, {"ci": [1.01, 1.2]}]}
    assert "not the refit" in ch.reading({**base, "paired_final_minus_fold": pf(-0.013, 0.136)})
    assert "contributes" in ch.reading({**base, "paired_final_minus_fold": pf(0.01, 0.136)})
    y = np.array([1, 0, 0, 1] * 50, float)
    p = np.full(200, 0.16)
    r = ch.paired_oe_difference(p, p, y, reps=20)
    assert [x["band"] for x in r] == [[0.14, 0.18], [0.14, 0.22], [0.10, 0.30]]
    assert all(x["difference"] == 0 and x["ci"] == [0.0, 0.0] for x in r)


def test_r52_rows_take_the_measured_sd():
    a, b = ch.null_rows(0.006), ch.null_rows(0.005)
    key = "R5.2 thin-file ratio >= 0.92 (D72)"
    assert a[key] == pytest.approx(0.9996, abs=5e-5) and b[key] > a[key]
    assert a["R5.2 all gates (product)"] == pytest.approx(0.9995, abs=5e-5)            # the ADR's row, unchanged
    spec = importlib.util.spec_from_file_location("np_script", Path("scripts/adr0015_null_probabilities.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.rows()[key] == a[key]                                                     # default: the assumed SD


def test_commit_writes_once_then_only_compares(tmp_path, monkeypatch):
    pol = {"model": "xgb_C", "seed": 42, "cutoff": 0.19, "fingerprint": "f" * 64}

    def fake_run(cfg, out, stop_after=None):
        assert stop_after == "policy"                   # validation is never read in 5a
        return {"policy": dict(pol), "record": "r.pkl", "record_sha256": "a" * 64, "machine": "Darwin arm64"}
    monkeypatch.setattr(ch.rn, "run", fake_run)
    monkeypatch.setattr(ch, "out_of_fold_summary", lambda cfg, p, out: {"declined": 0.1})
    committed = tmp_path / "challenger.yaml"
    assert ch.commit(tmp_path, committed, write=False)["status"].startswith("not committed")
    assert not committed.exists()
    assert ch.commit(tmp_path, committed)["status"] == "committed"
    assert yaml.safe_load(committed.read_text())["challenger_policy"]["fingerprint"] == "f" * 64
    assert ch.commit(tmp_path, committed)["status"] == "reproduces"
    pol["fingerprint"] = "e" * 64
    assert ch.commit(tmp_path, committed)["status"].startswith("DIFFERS")
    assert yaml.safe_load(committed.read_text())["challenger_policy"]["fingerprint"] == "f" * 64     # never rewritten


@needs_data
def test_thin_sd_uses_phase7s_resamples():
    require("catboost")
    t = ch.thin_sd()
    assert all(t["phase7_intervals_reproduced"].values()) and t["gates_as_phase7"]
    assert 0.002 < t["thin_sd"] < 0.01 and t["thin_ci"][0] < t["thin_ratio"] < t["thin_ci"][1]


@needs_data
def test_d202_reproduces_the_record_and_reads_no_challenger_validation(monkeypatch):
    require("catboost")
    from credit_risk.policy import data as pdata
    seen = []
    real = pdata.load_fold

    def spy(fold, cid, *a, **k):
        seen.append((fold, cid))
        return real(fold, cid, *a, **k)
    monkeypatch.setattr(pdata, "load_fold", spy)
    d = ch.d202(Path("no/such/record.pkl"))
    assert ("valid", "xgb_C") not in seen                     # 5b reads the challenger on validation, not 5a
    assert d["final_band_d202_reproduced"] and all(r["docs48"]["reproduced"] for r in d["out_of_fold_check"].values())
    assert d["final"][1]["files"] == 2369 and d["reading"].startswith("open")
    json.dumps(d)
