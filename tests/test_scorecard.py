"""WoE scorecard and one-rule policy (credit_risk.models) on small synthetic data."""
import warnings

import numpy as np
import pandas as pd
import pytest

from credit_risk.models.rules import ScoreRule
from credit_risk.models.scorecard import MISSING, NEUTRAL, OTHER, Scorecard, _coarsen, fit_bins

CFG = {"start_bins": 20, "min_bin_share": 0.05, "min_missing_share": 0.005, "max_vif": 5.0,
       "never_remove": [], "points": {"base_score": 600, "base_odds": 50, "pdo": 20}}


def _data(n=40_000, seed=0):
    rng = np.random.default_rng(seed)
    risk = rng.random(n)
    y = pd.Series((rng.random(n) < 0.02 + 0.2 * risk).astype(int))
    X = pd.DataFrame({"rising": risk + rng.normal(0, 0.1, n),
                      "falling": -risk + rng.normal(0, 0.3, n),
                      "cat": pd.Series(np.where(risk > 0.7, "bad", np.where(risk > 0.3, "mid", "good"))).astype("category")})
    X.loc[:1999, "falling"] = np.nan
    return X, y


def no_neutral(X, f):
    return pd.Series(False, index=X.index)


def test_coarsen_merges_small_and_enforces_monotone():
    groups, n, bad = [[0], [1], [2], [3]], [100, 5, 100, 100], [5, 1, 4, 20]
    _coarsen(groups, n, bad, min_n=50, monotone=1)
    rates = np.array(bad) / np.array(n)
    assert min(n) >= 50 and (np.diff(rates) >= 0).all()


def test_bins_respect_size_monotone_and_missing():
    X, y = _data()
    b = fit_bins("rising", X["rising"], y, no_neutral(X, "rising"), CFG, monotone=1)
    sizes = [b.n[lab] for lab in b.labels]
    assert min(sizes) >= 0.05 * len(X)
    woe = [b.woe[lab] for lab in b.labels]
    assert all(np.diff(woe) <= 0)                     # risk rises, so WoE (good / bad) falls
    f = fit_bins("falling", X["falling"], y, no_neutral(X, "falling"), CFG)
    assert f.n[MISSING] == 2000 and f.woe[MISSING] != 0


def test_neutral_rows_score_zero_and_scorecard_points_add_up():
    X, y = _data()
    neutral_mask = pd.Series(np.arange(len(X)) % 10 == 0, index=X.index)

    def neutral(D, f):
        return neutral_mask.reindex(D.index) if f == "rising" else pd.Series(False, index=D.index)

    sc = Scorecard(CFG).fit(X, y, ["rising", "falling", "cat"], neutral)
    W = sc.woe(X)
    assert (W.loc[neutral_mask, "rising"] == 0).all()
    assert (sc.labels(X).loc[neutral_mask, "rising"] == NEUTRAL).all()
    assert (sc.coef < 0).all()                        # higher WoE means lower risk
    score = sc.points(X).sum(axis=1)
    p = sc.predict_proba(X)
    odds = np.exp((score - sc.offset) / sc.factor)    # good:bad odds implied by the score
    assert np.allclose(1 / (1 + odds), p, atol=1e-9)


def test_wrong_sign_feature_removed():
    X, y = _data()
    X["copy"] = X["rising"] + np.random.default_rng(1).normal(0, 0.01, len(X))   # a near-duplicate flips a sign
    sc = Scorecard(CFG).fit(X, y, ["rising", "copy", "cat"], no_neutral)
    assert len(sc.removed) >= 1 and len(sc.features) < 3


def test_rule_threshold_beats_approving_everyone_on_training():
    X, y = _data()
    X["score"] = -X["rising"]
    r = ScoreRule("score", (0.01, 0.4, 0.01)).fit(X, y, pd.Series(np.ones(len(X))), 0.12, 0.6)
    a = r.approve(X)
    assert 0 < 1 - a.mean() < 0.41
    assert r.train_profit > 1000 * ((1 - y) * 0.12 - y * 0.6).mean()
    X.loc[0, "score"] = np.nan
    assert r.approve(X)[0] == 1                        # no score: approve, as today
    with pytest.raises(KeyError):
        ScoreRule("absent", (0.01, 0.4, 0.01)).fit(X, y, pd.Series(np.ones(len(X))), 0.12, 0.6)


def test_fitted_scorecard_survives_pickling_in_an_importable_module():
    """The saved model must load in any program (the D22 fallback, later phases), so every object it holds must live
    in an importable module, not in the script that fitted it (Phase 4 review)."""
    import pickle

    from credit_risk.models.scorecard import NeutralRule
    X, y = _data()
    X["flag"] = 0.0
    sc = Scorecard(CFG).fit(X, y, ["rising", "cat"], NeutralRule("flag", {"rising"}, set()))
    assert type(sc.neutral).__module__ == "credit_risk.models.scorecard"
    back = pickle.loads(pickle.dumps(sc))
    assert np.allclose(back.predict_proba(X), sc.predict_proba(X))


def test_reasons_measured_against_the_median_applicant():
    X, y = _data()
    sc = Scorecard(CFG).fit(X, y, ["rising", "falling", "cat"], no_neutral)
    groups, shown = {"rising": "r", "falling": "f", "cat": "c"}, {"r": True, "f": True, "c": True}
    pts = sc.points(X)
    typical = X[(pts >= sc.reference_points - 1e-9).all(axis=1)]   # at or above the median applicant everywhere
    assert len(typical) > 0
    assert (sc.reasons(typical, groups, shown, {}).reasons.str.len() == 0).all()
    assert (sc.reasons(typical, groups, shown, {}, reference="best").reasons.str.len() > 0).mean() > 0.5   # old rule


def test_unseen_and_missing_levels_label_without_warnings():
    X, y = _data()
    b = fit_bins("cat", X["cat"], y, no_neutral(X, "cat"), CFG)
    new = pd.Series(["never seen", None, "never seen"], index=[0, 1, 2])
    with warnings.catch_warnings():
        warnings.simplefilter("error")                # pandas 3 warns when a float column is filled with a string
        lab = b.label(new, pd.Series(False, index=new.index))
    assert lab.tolist() == [OTHER, MISSING, OTHER]
    assert (b.transform(new, pd.Series(False, index=new.index)) == 0).all()
