"""Phase 8 step 4: registering the release bundle in MLflow (ADR 0013, D141, D152). A synthetic bundle and a
temporary registry; no Kaggle data needed."""
import json

import pytest
from _require import require
from test_serve import _tiny_bundle

TEST_RESULT = {"summary": {"lift": 0.1479, "declined": 0.0991, "age_band": {"repayer_ratio": 0.7941}},
               "ci": {"lift": [0.1319, 0.1653]}, "gates": {"lift_d12": True, "age_d73": "fallback"},
               "git_commit": "b28d907"}


def test_register_once_then_check_byte_for_byte(tmp_path):
    require("mlflow")
    from credit_risk.serve import register as rg
    out, _, _ = _tiny_bundle(tmp_path)
    tr = tmp_path / "test_result.json"
    tr.write_text(json.dumps(TEST_RESULT))
    tracking = f"sqlite:///{tmp_path / 'mlflow.db'}"
    kw = {"tracking": tracking, "artifacts": tmp_path / "artefacts", "test_result": tr, "expect": None}
    man = json.loads((out / "manifest.json").read_text())
    (out / "manifest.json").write_text(json.dumps({**man, "git_dirty": True}))
    with pytest.raises(SystemExit, match="uncommitted"):
        rg.register(out, **kw)                                         # D152: only from a clean commit
    r = rg.register(out, allow_dirty=True, **kw)
    assert r["version"] == 1 and r["alias"] == "production"
    with pytest.raises(SystemExit, match="already registered"):
        rg.register(out, allow_dirty=True, **kw)                       # running it twice makes no version 2
    s = rg.check(out, tracking, tmp_path, expect=None)
    assert s["pass"] and s["versions"] == [1] and all(v["identical"] for v in s["files"].values())
    assert s["tags"]["test_age_gate"] == "0.75 fallback (D98)" and s["tags"]["bundle_id"] == r["bundle_id"]
    assert (tmp_path / "registry.md").exists()
