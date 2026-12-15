"""Phase 10 step 5b (ADR 0015 D285, D290; D335): the guard, the read-once store, and the comparison. No test reads the
challenger's validation predictions: the data test uses the champion as a stand-in for the challenger."""
import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from _require import require

from credit_risk.models import challenger as ch
from credit_risk.models import challenger_5b as c5

STORED = [Path("data/models/phase6/cat_C.pkl"), Path("data/processed/features_C.parquet"),
          Path("data/models/phase7/valid_results.json"), Path("data/models/phase6/eval/shap_valid_cat_C_42.parquet")]
needs_data = pytest.mark.skipif(not all(p.exists() for p in STORED), reason="needs the stored Phase 6-7 models and data")


def _git(dirty="", history="abc", head="h" * 40):
    def git(*args):
        return {"status": dirty, "log": history, "rev-parse": head}[args[0]]
    return git


def test_guard_refuses_dirty_uncommitted_or_irreproducible(monkeypatch, tmp_path):
    monkeypatch.setattr(ch, "commit", lambda committed, write: {"status": "reproduces"})
    with pytest.raises(SystemExit, match="uncommitted"):
        c5.guard(_git(dirty=" M src/x.py"))
    with pytest.raises(SystemExit, match="history"):
        c5.guard(_git(history=""))
    assert c5.guard(_git()) == "h" * 40
    monkeypatch.setattr(ch, "commit", lambda committed, write: {"status": "DIFFERS from the committed 1f5cf5e7"})
    with pytest.raises(SystemExit, match="does not reproduce"):
        c5.guard(_git())


def test_disagreement_counts_routes():
    from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW
    cm = np.array([APPROVE, APPROVE, REVIEW, DECLINE, DECLINE, APPROVE])
    cc = np.array([APPROVE, REVIEW, REVIEW, APPROVE, DECLINE, APPROVE])
    g = c5.disagreement(cc, cm)
    assert g["differ"] == 2 and g["share"] == pytest.approx(2 / 6)
    assert g["champion_to_challenger"]["approve->review"] == 1 and g["champion_to_challenger"]["decline->approve"] == 1
    assert sum(g["champion_to_challenger"].values()) == 2


def test_read_once_then_only_reproduce(monkeypatch, tmp_path):
    result = {"R5.2": {"passed": True}, "R5.3": {"passed": True}, "d290": {"1_r52": True, "2_r53": True}, "x": 0.1}
    monkeypatch.setattr(c5, "STORED", tmp_path / "challenger_5b.json")
    monkeypatch.setattr(c5, "guard", lambda git=None: "c" * 40)
    monkeypatch.setattr(c5, "build", lambda *a, **k: dict(result))
    written = []
    monkeypatch.setattr(c5, "write_report", lambda rec, reports=None: written.append(rec))
    with pytest.raises(SystemExit, match="has not been read"):
        c5.report(tmp_path)                                       # a report is never the first read
    first = c5.read()
    assert first["commit"] == "c" * 40 and len(written) == 1 and c5.STORED.exists()
    again = c5.read()
    assert again["results"] == first["results"] and len(written) == 1           # reproduces; rewrites nothing
    result["x"] = 0.2
    with pytest.raises(SystemExit, match="does not reproduce"):
        c5.read()
    assert json.loads(c5.STORED.read_text())["results"]["x"] == 0.1             # the first reading stands
    with pytest.raises(SystemExit, match="differs"):
        c5.report(tmp_path)


def test_policy_must_match_the_candidate():
    with pytest.raises(SystemExit, match="not xgb_C"):
        c5.systems("xgb_C", {"model": "cat_C", "fingerprint": "x"})


@needs_data
def test_the_champion_as_its_own_challenger(tmp_path, monkeypatch):
    """The whole comparison with the champion standing in for the challenger: every difference is 0, the gates are
    Phase 7's, R5.1's band is D330's, and the challenger's validation predictions are never loaded."""
    require("catboost")
    from credit_risk.policy import data as pdata
    seen, real = [], pdata.load_fold

    def spy(fold, cid, *a, **k):
        seen.append((fold, cid))
        return real(fold, cid, *a, **k)
    monkeypatch.setattr(pdata, "load_fold", spy)
    frozen = yaml.safe_load(Path("configs/phase7.yaml").read_text())["frozen_policy"]
    s = c5.build("cat_C", frozen, tmp_path)
    assert ("valid", "xgb_C") not in seen
    p7 = json.loads(Path("data/models/phase7/valid_results.json").read_text())
    assert s["R5.2"]["passed"] and s["R5.2"]["gates"] == p7["gates"]
    assert s["R5.3"]["profit"]["point"] == 0 and s["R5.3"]["profit"]["ci"] == [0.0, 0.0]
    assert s["R5.3"]["age"]["point"] == 0 and s["R5.3"]["passed"] and s["d290"]["2_r53"]
    assert s["disagreement"]["differ"] == 0 and s["systems"]["challenger"] == s["systems"]["champion"]
    assert round(s["R5.1"]["challenger"][1]["oe"], 3) == 1.161 and s["R5.1"]["challenger"][1]["files"] == 2369
    md = c5.markdown({"commit": "c" * 40, "machine": "test", "results": json.loads(c5.canonical(s))})
    assert "R5.2 | every D284 gate" in md and "0 of 46,133 applicants" in md
