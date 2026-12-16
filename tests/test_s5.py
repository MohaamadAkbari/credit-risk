"""Phase 10 step 7a (ADR 0015 D287, D296; D354, D355): S5's restriction, its M6 formula, the strength rule and the
commitment."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from credit_risk.monitor import s5
from credit_risk.monitor.scenarios import draw_with_replacement

HALF_A = [Path("data/models/phase9/reference/decisions.sqlite"), Path("configs/monitoring_reference.json"),
          Path("configs/monitoring_v2.yaml")]
needs_half_a = pytest.mark.skipif(not all(p.exists() for p in HALF_A), reason="needs half A's log and the v2 thresholds")


def test_restrict_replaces_only_young_and_nests_by_strength():
    rng = np.random.default_rng(0)
    young = rng.random(1000) < 0.1
    pd_pool = rng.random(1000)
    high = s5.risky_young(pd_pool, young)
    assert high.sum() == young.sum() // 2 and (pd_pool[high] > np.median(pd_pool[young])).all()
    pos = rng.integers(0, 1000, 20000)
    same = s5.restrict(pos, young, high, 0.0, np.random.default_rng(1))
    assert np.array_equal(same, pos)                                            # strength 0: the twin's draws
    full = s5.restrict(pos, young, high, 1.0, np.random.default_rng(1))
    assert high[full[young[pos]]].all() and np.array_equal(full[~young[pos]], pos[~young[pos]])
    assert young[full].mean() == pytest.approx(young[pos].mean())             # the young share is unchanged
    half = s5.restrict(pos, young, high, 0.5, np.random.default_rng(1))
    changed_half, changed_full = half != pos, full != pos
    assert (changed_half <= changed_full).all()                                 # common random numbers: nested
    assert 0.4 < (high[half[young[pos]]]).mean() < 0.85


def test_campaign_hook_draws_as_s0_before_week_5():
    ids = np.arange(100, 400)
    attrs = pd.DataFrame({"young": np.arange(300) % 5 == 0, "pd": np.linspace(0, 1, 300)}, index=ids)
    hook = s5.campaign(1.0, attrs=lambda: attrs)
    for week in (1, 4):
        a = hook(ids, week, np.random.default_rng(7), 500)
        b = draw_with_replacement(ids, week, np.random.default_rng(7), 500)
        assert np.array_equal(a, b)
    got = hook(ids, 5, np.random.default_rng(7), 5000)
    young = attrs.loc[got, "young"].to_numpy()
    med = attrs.loc[attrs.young, "pd"].median()
    assert (attrs.loc[got[young], "pd"] > med).all()                            # strength 1: only the risky half
    with pytest.raises(ValueError, match="without age band"):
        hook(np.array([1, 2, 3]), 5, np.random.default_rng(0), 10)


def test_base_draws_are_the_three_level_null():
    from credit_risk.monitor import nulls
    pool, pos = s5.base_draws(500, 800, 3)
    a_star, rows = nulls.three_level_rows(np.random.default_rng([s5.SEED, 3]), 500, 800)
    assert np.array_equal(pool[pos], rows)


def _sim(det_by_strength, n=1000, twin_alert=0.01):
    rng = np.random.default_rng(0)
    g = len(s5.GRID)
    first = np.zeros((n, g), dtype="int64")
    for j, p in enumerate(det_by_strength):
        first[:, j] = np.where(rng.random(n) < p, 13, 0)
    anym6 = np.zeros((n, g), bool)
    anym6[:, 0] = rng.random(n) < twin_alert
    err = np.tile(np.linspace(0, 0.05, n)[:, None], (1, g))
    return {"first_age_alert": first, "any_m6_alert": anym6, "abs_error": err,
            "estimated": np.full((n, g), 0.7), "true": np.full((n, g), 0.71)}


def test_the_strength_rule():
    det = [0.0] + [min(1.0, 0.1 * j) for j in range(1, len(s5.GRID))]          # reaches 0.95 at strength 0.5
    c = s5.choose(_sim(det))
    assert c["strength"] in (0.45, 0.5, 0.55) and c["r71_probability"] >= 0.95 and not c["fallback_full_strength"]
    assert all(d < 0.95 for s, d in zip(c["grid"], c["detect_by_strength"], strict=True) if 0 < s < c["strength"])
    assert c["r72_committed"] and c["r73_tolerance"] >= 0.045 and c["r73_coverage"] >= 0.9
    weak = s5.choose(_sim([0.0] + [0.5] * (len(s5.GRID) - 1)))
    assert weak["fallback_full_strength"] and weak["strength"] == 1.0              # D296
    noisy = s5.choose(_sim(det, twin_alert=0.2))
    assert not noisy["r72_committed"]                                              # R7.2 below 0.9: not committed


def test_commit_once_and_detect_edits(tmp_path, monkeypatch):
    thr = {"fingerprint": "f" * 64, "budget:gender": 0.94, "budget:age_band": 0.74, "fixed:age_band": 0.75,
           "fixed:gender": 0.8}
    det = [0.0] + [min(1.0, 0.1 * j) for j in range(1, len(s5.GRID))]
    monkeypatch.setattr(s5, "lines", lambda path=None: thr)
    monkeypatch.setattr(s5, "load", lambda out=None, n_series=None: _sim(det))

    class Codes:
        n = 23064

    import credit_risk.monitor.thresholds as v1
    monkeypatch.setattr(v1, "inputs", lambda: (None, None, Codes()))
    path = tmp_path / "s5.yaml"
    first = s5.commit(path)
    assert first["status"] == "committed" and s5.load_committed(path)["strength"] == first["strength"]
    assert s5.commit(path)["status"] == "reproduces"
    monkeypatch.setattr(s5, "load", lambda out=None, n_series=None: _sim([0.0] + [1.0] * (len(s5.GRID) - 1)))
    with pytest.raises(SystemExit, match="committed once"):
        s5.commit(path)                                                            # never overwritten
    rec = yaml.safe_load(path.read_text())
    rec["strength"] = 0.3
    path.write_text(yaml.safe_dump(rec))
    with pytest.raises(ValueError, match="fingerprint"):
        s5.load_committed(path)


@needs_half_a
def test_m6_is_stat_matrix_on_half_a():
    from credit_risk.monitor import monitors as mon
    from credit_risk.monitor import nulls
    from credit_risk.monitor import thresholds as v1
    profile, _, codes = v1.inputs()
    _, idx = nulls.three_level_rows(np.random.default_rng(11), codes.n, 23069)
    keys, X = mon.stat_matrix(nulls.counts_for(codes, idx), profile)
    mine = s5.m6(codes, idx)
    for g in ("age_band", "gender"):
        j = keys.index(("M6", "estimated_ratio", g, 13, False))
        assert np.array_equal(X[:, j], mine[g], equal_nan=True)
    thr = s5.lines()
    assert thr["fixed:age_band"] == 0.75 and 0.74 < thr["budget:age_band"] < 0.75
    r = s5.series(codes, 0, grid=(0.0, 1.0), thr=thr)
    assert r["estimated"][1] < r["estimated"][0] and r["true"][1] < r["true"][0]    # S5 moves both ratios down
