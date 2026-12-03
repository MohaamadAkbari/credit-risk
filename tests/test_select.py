"""Scorecard feature selection (credit_risk.features.select) on small synthetic data."""
import numpy as np
import pandas as pd
import pytest

from credit_risk.features.select import feature_stats, fine_bins, redundancy, screen, select_stage

CFG = {"seed": 0, "fine_bins": 10, "min_level_share": 0.01, "max_top_share": 0.99, "min_iv": 0.02,
       "min_iv_half": 0.02, "min_pattern_rho": 0.5, "review_iv": 0.5, "max_corr": 0.7, "min_overlap_share": 0.01,
       "max_features": 2}


def _data(n=20_000):
    rng = np.random.default_rng(1)
    risk = rng.random(n)
    y = pd.Series((rng.random(n) < 0.02 + 0.25 * risk).astype(int))
    X = pd.DataFrame({
        "strong": risk + rng.normal(0, 0.05, n),
        "twin": 3 * risk + rng.normal(0, 0.05, n),               # same information as "strong"
        "other": rng.random(n) + 0.5 * (y + rng.normal(0, 1, n)),  # weaker, independent signal
        "third": rng.normal(0, 1, n) + 0.4 * y,                    # weaker still; falls over the cap of 2
        "noise": rng.random(n),
        "constant": np.where(rng.random(n) < 0.995, 1.0, 0.0),
        "cat": pd.Series(np.where(risk > 0.5, "high", "low")).astype("category"),
    })
    X.loc[:999, "other"] = np.nan                                  # missing values get their own bin
    return X, y


def test_fine_bins_missing_and_rare_levels():
    x = pd.Series(["a"] * 990 + ["b"] * 5 + [None] * 5, dtype="object")
    b = fine_bins(x, 10, 0.01)
    assert set(b) == {"a", "OTHER", "MISSING"}
    n = pd.Series([np.nan, *range(99)], dtype="float64")
    assert fine_bins(n, 10, 0.01).nunique() == 11                  # ten quantile bins plus missing


def test_screen_drops_weak_and_near_constant():
    X, y = _data()
    stats, _ = feature_stats(X, y, CFG)
    s = screen(stats, CFG)
    assert s["noise"] == "weak" and s["constant"] == "near_constant"
    assert s[["strong", "twin", "other", "third", "cat"]].eq("candidate").all()


def test_redundant_twin_dropped_and_cap_applied():
    X, y = _data()
    stats, woe = feature_stats(X, y, CFG)
    s = screen(stats, CFG)
    cand = list(s.index[s == "candidate"])
    corr = redundancy(woe[cand], X[cand], 200)
    out = select_stage(list(X.columns), stats, s, corr, CFG)
    kept_one = {"strong", "twin"} & set(out.index[out.status == "selected"])
    assert len(kept_one) == 1                                      # one of the two, not both
    assert out.loc[({"strong", "twin"} - kept_one).pop(), "status"] == "redundant"
    assert (out.status == "selected").sum() == CFG["max_features"]
    assert "over_cap" in set(out.status)


def test_no_record_rows_are_neutral_and_flag_always_included():
    """D67: applicants with no bureau record get WoE 0 in bureau features; the flag carries the fact once."""
    X, y = _data()
    no_record = pd.Series(np.arange(len(X)) % 7 == 0, index=X.index)
    X["bur"] = X["strong"].where(~no_record)                       # a bureau feature: missing when there is no record
    X["flag"] = no_record.astype(float)
    stats, woe = feature_stats(X, y, CFG, no_record, frozenset({"bur"}), frozenset())
    assert (woe.loc[no_record, "bur"] == 0).all() and stats.loc["bur", "neutral_share"] == pytest.approx(no_record.mean())
    s = screen(stats, CFG)
    cand = list(s.index[s == "candidate"])
    out = select_stage(list(X.columns), stats, s, redundancy(woe[cand], X[cand], 200), CFG, always=["flag"])
    assert out.loc["flag", "status"] == "selected" and (out.status == "selected").sum() == CFG["max_features"]
