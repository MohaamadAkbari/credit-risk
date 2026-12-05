"""Phase 6 fairness audit, slices and error analysis (credit_risk.evaluate.audit; D96, D97) on synthetic data."""
import numpy as np
import pandas as pd
import pytest

from credit_risk.evaluate import audit


def _policy(n=6_000, seed=0):
    rng = np.random.default_rng(seed)
    g = rng.choice(["<25", "25-34", "65+"], n, p=[0.2, 0.5, 0.3]).astype(object)
    y = (rng.random(n) < 0.08).astype(int)
    base = {"<25": 0.70, "25-34": 0.85, "65+": 0.95}
    a = rng.random(n) < np.array([base[v] for v in g]) - 0.3 * y
    return a, y, g


def test_group_ratios_match_hand_computation_and_cover_the_point():
    a, y, g = _policy()
    r = audit.group_ratios(a, y, g, n_rep=200)
    rep = y == 0
    lo = a[(g == "<25") & rep].mean()
    hi = a[(g == "65+") & rep].mean()
    assert r["lowest"] == "<25" and r["highest"] == "65+"
    assert r["repayer_ratio"] == pytest.approx(lo / hi)
    assert r["repayer_ratio_ci"][0] < r["repayer_ratio"] < r["repayer_ratio_ci"][1]
    assert sum(r["applicants"].values()) == len(a)


def test_pairwise_ratios_against_each_band():
    a, y, g = _policy()
    r = audit.pairwise_ratios(a, y, g, "<25", n_rep=200)
    assert set(r) == {"25-34", "65+"} and r["65+"]["ratio"] < r["25-34"]["ratio"] < 1
    assert all(x["low"] < x["ratio"] < x["high"] for x in r.values())


def test_proxy_by_group_and_slice_table():
    rng = np.random.default_rng(1)
    G = pd.DataFrame({"external_scores": rng.normal(size=100), "employment": rng.normal(size=100)})
    grp = np.where(np.arange(100) < 40, "<25", "65+")
    t = audit.proxy_by_group(G, grp, ["external_scores", "missing_column"])
    assert list(t.columns) == ["external_scores"] and t.loc["<25", "external_scores"] == pytest.approx(
        G.external_scores[:40].mean())
    y = (rng.random(100) < 0.3).astype(int)
    s = audit.slice_table(np.ones(100, bool), y, np.ones(100), rng.random(100), np.where(grp == "<25", None, "x"),
                          0.12, 0.6, min_n=10)
    assert list(s.level) == ["missing", "x"] and s.applicants.sum() == 100


def test_error_cases_pick_the_extremes_and_label_them():
    p = np.array([0.01, 0.02, 0.5, 0.9, 0.3, 0.05])
    y = np.array([1, 1, 0, 0, 0, 0])
    approve = p < 0.167
    G = pd.DataFrame({"a": [-1.0, 0.1, 2.0, 0.3, 0.1, 0], "b": [0.5, -0.4, 0.1, 1.5, 0.2, 0]})
    out = audit.error_cases(p, y, approve, G, n=1)
    assert out["approved_defaulters"].pred.tolist() == [0.01] and out["approved_defaulters_by_group"] == {"a": 1}
    assert out["declined_repayers"].pred.tolist() == [0.9] and out["declined_repayers_by_group"] == {"b": 1}
    ctx = pd.DataFrame({"product": ["cash", "rev", "cash", "rev", "cash", "cash"]}, index=G.index)
    out = audit.error_cases(p, y, approve, G, n=1, context=ctx)
    a = out["approved_defaulters_context"]["product"]        # all approved defaulters: rows 0, 1 (cash, rev)
    assert a["cash"] == {"cases": 1, "share": 1.0, "population_share": 0.5} and a["rev"]["cases"] == 0
    assert out["declined_repayers"]["product"].tolist() == ["rev"]


def test_calibration_by_group_flags_gaps_outside_the_interval():
    rng = np.random.default_rng(3)
    g = np.repeat(["F", "M"], 5000)
    y = (rng.random(10_000) < np.where(g == "M", 0.10, 0.07)).astype(int)
    p = np.full(10_000, 0.085)                               # one prediction for everybody, between the two rates
    out = audit.calibration_by_group(p, y, g)
    assert out["M"]["gap"] < 0 < out["F"]["gap"] and out["M"]["outside"] and out["F"]["n"] == 5000
    assert out["M"]["observed_low"] < out["M"]["observed"] < out["M"]["observed_high"]
