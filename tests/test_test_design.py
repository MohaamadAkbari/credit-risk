"""Phase 10 step 8a (ADR 0015 D290, D294, D373, D374): the test designs, the holdouts, and D290's verdict rule."""
import json
from pathlib import Path

import numpy as np
import pytest

from credit_risk.models import test_design as td

DATA = [Path("data/models/phase10/step5/challenger_5b.json"), Path("reports/shadow.json"),
        Path("data/models/phase6/xgb_C.pkl"), Path("data/processed/features_C.parquet")]
needs_data = pytest.mark.skipif(not all(p.exists() for p in DATA), reason="needs 5b's reading and the shadow report")


def test_power_formula():
    n = td.n_per_arm(1.0, 1.0, 1.0)
    assert n == pytest.approx(2 * (1.959964 + 0.841621) ** 2, rel=1e-5)            # 15.70 per arm
    assert td.power_at(n, 1.0, 1.0, 1.0) == pytest.approx(0.8, abs=1e-9)
    assert td.power_at(4 * n, 1.0, 1.0, 1.0) > 0.99 and td.power_at(n / 4, 1.0, 1.0, 1.0) < 0.5


def test_shares_come_from_s0s_shadow(tmp_path):
    s0 = {"decisions": 1000, "differ": 54, "only_challenger_approves": 20, "only_champion_approves": 18,
          "champion_to_challenger": {"approve->decline": 6, "decline->approve": 8},
          "champion_routes": {"band": 44, "above_cutoff": 101}}
    p = tmp_path / "shadow.json"
    p.write_text(json.dumps({"runs": {"S0": s0}}))
    s = td.shares_from_shadow(p)
    assert s == {"routes differ": 0.054, "approval differs": 0.038, "outright swaps": 0.014,
                 "champion_band": 0.044, "champion_declines": 0.101}


def _decisions(n=2000, seed=0):
    from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW
    rng = np.random.default_rng(seed)
    cm = rng.choice([APPROVE, REVIEW, DECLINE], n, p=[0.85, 0.05, 0.10])
    ch = cm.copy()
    flip = rng.random(n) < 0.06
    ch[flip] = rng.choice([APPROVE, REVIEW, DECLINE], flip.sum())
    pb = rng.normal(100, 50, n)
    pa = pb.copy()
    pa[ch != cm] += 30.0                                          # the whole difference where routes differ
    return {"profit": pa, "code": ch}, {"profit": pb, "code": cm}


def test_designs_concentrate_the_effect_where_routes_differ():
    dec, dec0 = _decisions()
    shadow = {"routes differ": 0.05, "approval differs": 0.04, "outright swaps": 0.01}
    rows = td.designs(dec, dec0, point=0.01, shadow=shadow)
    whole = next(r for r in rows if r["design"] == "whole traffic" and r["primary"])
    rd = next(r for r in rows if r["design"].endswith("(routes differ)") and r["primary"])
    assert whole["delta_per_unit"] == pytest.approx(0.0073 * dec0["profit"].mean())
    assert rd["share_of_difference"] == pytest.approx(1.0)
    assert rd["delta_per_unit"] == pytest.approx(whole["delta_per_unit"] / rd["validation_share"])
    assert rd["enrolment_weeks"] == pytest.approx(2 * rd["n_per_arm"] / (2000 * 0.05))
    assert sum(r["primary"] for r in rows) == 2                   # only D118's whole and routes-differ rows decide
    sens = [r for r in rows if r["effect"].startswith("5b")]
    assert all(r["effect_value"] == 0.01 for r in sens)           # 5b's measured point, passed in


def test_a_feasible_sensitivity_row_never_changes_the_verdict(monkeypatch):
    dec, dec0 = _decisions()

    class D0:
        p = np.full(2000, 0.1)

        def __len__(self):
            return 2000
    monkeypatch.setattr(td, "shares_from_shadow", lambda path=None: {"routes differ": 0.05, "approval differs": 0.04,
                                                                       "outright swaps": 0.01})
    monkeypatch.setattr(td, "validation", lambda: (D0(), dec, dec0, {}, 0.01, 0.01))
    monkeypatch.setattr(td, "holdouts", lambda d0, dec0, cfg7, shadow: {})

    def fake_designs(dec, dec0, point, shadow):
        def row(primary, ok):
            return {"design": "x", "effect": "e", "primary": primary, "within_horizon": ok}
        return [row(True, False), row(True, False), row(False, True)]
    monkeypatch.setattr(td, "designs", fake_designs)
    assert td.build()["d290"]["verdict"] == td.KEEP == "keep the champion, close the challenger"
    monkeypatch.setattr(td, "designs", lambda *a: [{"design": "x", "effect": "e", "primary": True, "within_horizon": True}])
    assert td.build()["d290"]["verdict"] == td.RUN


def test_refuses_unless_5b_reproduces(monkeypatch, tmp_path):
    """D382: a recomputed point that differs from the stored one stops the build, and nothing is written."""
    dec, dec0 = _decisions()
    monkeypatch.setattr(td, "shares_from_shadow", lambda path=None: {"routes differ": 0.05, "approval differs": 0.04,
                                                                       "outright swaps": 0.01})
    monkeypatch.setattr(td, "validation", lambda: (None, dec, dec0, {}, 0.0052941867784439545, 0.0052941867784440))
    with pytest.raises(SystemExit, match="does not reproduce"):
        td.write(tmp_path)
    assert list(tmp_path.iterdir()) == []


@needs_data
def test_on_the_record():
    require = pytest.importorskip
    require("catboost")
    require("xgboost")
    s = td.build()
    assert s["check_5b"]["equal"] and s["d290"]["verdict"] == td.KEEP
    whole = next(r for r in s["designs"] if r["design"] == "whole traffic" and r["primary"])
    assert 1.5e6 < whole["n_per_arm"] < 2.5e6                     # docs/48's rough 1.9 million per arm
    assert s["holdouts"]["review"]["files"] > 0 and s["holdouts"]["reject_inference"]["loss_per_approved_decline"] > 0
