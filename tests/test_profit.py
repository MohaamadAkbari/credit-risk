"""Profit of a decision policy (credit_risk.evaluate.profit) on hand-checked numbers."""
import numpy as np
import pytest

from credit_risk.evaluate.profit import Economics, contributions, paired_bootstrap_lift, profit_per_1000, term_margin


def test_break_even_and_config():
    e = Economics(margin=0.12, lgd=0.60)
    assert e.break_even == pytest.approx(0.12 / 0.72)
    assert Economics.load().break_even == pytest.approx(1 / 6, abs=1e-9)    # configs/economics.yaml (D10)


def test_profit_by_hand():
    y = np.array([0, 0, 1, 0])
    amount = np.array([100.0, 300.0, 200.0, 400.0])
    approve = np.array([1, 1, 1, 0])
    # repaid 100 and 300 earn 12% (48); the default of 200 loses 60% (120); the declined loan earns nothing
    assert profit_per_1000(approve, y, amount, 0.12, 0.6) == pytest.approx(1000 * (48 - 120) / 1000)
    assert profit_per_1000(approve, y, np.ones(4), 0.12, 0.6) == pytest.approx(1000 * (0.24 - 0.6) / 4)
    assert contributions(np.zeros(4), y, amount, 0.12, 0.6).sum() == 0


def test_term_margin():
    m = term_margin(np.array([12.0, 24.0, np.nan]), 0.12)
    assert m[0] == pytest.approx(0.12 * 1 * 13 / 24) and m[1] == pytest.approx(0.12 * 2 * 25 / 48)
    assert m[2] == 0.12                                              # no term recorded: flat margin


def test_paired_bootstrap_contains_point_and_is_reproducible():
    rng = np.random.default_rng(0)
    y = (rng.random(5000) < 0.08).astype(int)
    amount = rng.uniform(1, 10, 5000)
    base = contributions(np.ones(5000), y, amount, 0.12, 0.6)
    better = contributions(1 - y * (rng.random(5000) < 0.5), y, amount, 0.12, 0.6)   # declines half the defaults
    r = paired_bootstrap_lift({"base": base, "p": better}, [("p", "base")], n_rep=200)
    lift, lo, hi = r[("p", "base")]
    assert lo < lift < hi and lift > 0
    assert r == paired_bootstrap_lift({"base": base, "p": better}, [("p", "base")], n_rep=200)
