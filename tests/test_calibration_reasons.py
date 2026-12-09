"""Phase 6 calibration check (D93) and reason codes (D94, D95) on synthetic data."""
import numpy as np
import pandas as pd
import pytest
from _require import require

from credit_risk.evaluate import calibration as cal
from credit_risk.evaluate import reasons as rc


# ----------------------------------------------------------------------------------------------------- calibration
def _probs(n=20_000, seed=0, distort=1.0):
    rng = np.random.default_rng(seed)
    true = 1 / (1 + np.exp(-rng.normal(-2.4, 0.9, n)))
    y = (rng.random(n) < true).astype(int)
    return true ** distort, y, np.arange(n) % 5


def test_summary_of_calibrated_probabilities_passes():
    p, y, _ = _probs(n=400_000)                              # large enough that decile noise is well below 0.5 points
    s = cal.summary(p, y)
    assert abs(s["mean_error"]) < 0.003 and s["decile_error"] < 0.005 and len(s["deciles"]["pred"]) == 10
    assert cal.needs_correction(s, 0.005, 0.003) == (False, [])


def test_distorted_probabilities_need_and_get_a_correction():
    p, y, folds = _probs(distort=0.7)                       # every prediction too high
    s = cal.summary(p, y)
    need, why = cal.needs_correction(s, 0.005, 0.003)
    assert need and any("mean error" in w for w in why)
    c, info = cal.choose_calibrator(p, y, folds)
    assert info["chosen"] in ("platt", "isotonic")
    assert min(info["cross_fitted_logloss"].values()) < info["uncorrected_logloss"]
    assert abs(cal.summary(c(p), y)["mean_error"]) < 0.003


def test_by_group_reports_each_level():
    p, y, _ = _probs(n=1000)
    g = np.where(np.arange(1000) < 300, "a", "b").astype(object)
    g[0] = None
    out = cal.by_group(p, y, g)
    assert set(out) == {"a", "b"} and out["a"]["n"] == 299 and out["b"]["n"] == 700


# ------------------------------------------------------------------------------------------------------- reasons
MANIFEST = {"blocks": {"bureau": {"features": ["BUR_DEBT", "BUR_COUNT"]}, "application_bureau": {"features": ["EXT_SOURCE_3"]}}}
CFG = {"groups": {"credit_bureau_history": {"blocks": ["application_bureau", "bureau"], "except": ["EXT_SOURCE_3"],
                                            "show": False},
                  "external_scores": {"features": ["EXT_SOURCE_2", "EXT_SOURCE_3"],
                                      "missing_to": {"credit_bureau_history": ["EXT_SOURCE_3"]}},
                  "loan_size": {"features": ["AMT_CREDIT", "AMT_GOODS_PRICE"]},
                  "education": {"features": ["NAME_EDUCATION_TYPE"], "show": False}},
       "hidden": ["DOCUMENT_COUNT"]}


def _contrib():
    cols = ["EXT_SOURCE_2", "EXT_SOURCE_3", "BUR_DEBT", "BUR_COUNT", "AMT_CREDIT", "AMT_GOODS_PRICE",
            "NAME_EDUCATION_TYPE", "DOCUMENT_COUNT", "INCOME", "expected_value"]
    C = pd.DataFrame([[0.30, 0.10, 0.05, 0.05, 0.20, 0.15, 0.25, 0.9, -0.1, -2.0],     # loan size 0.35, ext 0.40
                      [0.10, 0.50, 0.20, 0.10, -0.1, 0.0, 0.0, 0.0, 0.05, -2.0]],     # EXT_SOURCE_3 missing
                     columns=cols, index=[1, 2])
    X = pd.DataFrame({"EXT_SOURCE_3": [0.5, np.nan]}, index=[1, 2])
    return C, X


def test_group_matrix_sums_groups_and_moves_missing_values():
    C, X = _contrib()
    gm = rc.GroupMap.from_config(CFG, MANIFEST)
    G = rc.group_matrix(C, X, gm)
    assert G.loc[1, "external_scores"] == pytest.approx(0.40) and G.loc[1, "loan_size"] == pytest.approx(0.35)
    assert G.loc[2, "external_scores"] == pytest.approx(0.10)                       # missing score 3 moved ...
    assert G.loc[2, "credit_bureau_history"] == pytest.approx(0.80)                 # ... to the bureau group
    assert G.loc[1, "INCOME"] == pytest.approx(-0.1)                                # unlisted feature: own group
    assert np.allclose(G.sum(axis=1), C.drop(columns="expected_value").sum(axis=1))


def test_reasons_cite_shown_groups_only_and_flag_bureau_led_declines():
    C, X = _contrib()
    gm = rc.GroupMap.from_config(CFG, MANIFEST)
    G = rc.group_matrix(C, X, gm)
    reasons, flagged = rc.decline_reasons(G, gm, k=4)
    assert reasons[0] == ["external_scores", "loan_size"]          # hidden (0.9), education (0.25) never cited
    assert reasons[1] == ["external_scores", "INCOME"]
    assert list(flagged) == [False, True]                          # row 2: the bureau group is the largest of all
    with_edu, _ = rc.decline_reasons(G, gm, k=4, also_show=("education",))
    assert "education" in with_edu[0]
    s = rc.reason_stats(reasons, flagged, np.array([True, True]), with_edu)
    assert s["share_with_reason"] == 1.0 and s["mean_reasons"] == 2.0 and s["share_flagged"] == 0.5
    assert s["would_be_cited"]["education"] == 0.5


def test_top_reason_agreement():
    a = np.array(["x", "y", "z"], dtype=object)
    b = np.array(["x", "q", "z"], dtype=object)
    out = rc.top_reason_agreement([a, a, b], np.array([True, True, False]))
    assert out["vs_first_seed"] == [1.0, 0.5] and out["all_seeds_agree"] == 0.5


def test_lightgbm_contributions_add_up_to_the_log_odds():
    require("lightgbm")
    from test_baselines import _fold

    from credit_risk.models import gbm
    tr = _fold(2_000, 3)
    feats = ["EXT_SOURCE_MEAN", "CREDIT_TERM", "BUR_DEBT", "EDUCATION"]
    p = {"objective": "binary", "learning_rate": 0.2, "verbose": -1, "num_threads": 1, "seed": 1}
    m = gbm.GBM(feats, p, 20).fit(tr.X, tr.y)
    c = rc.contributions(m, tr.X)
    q = m.predict_proba(tr.X)
    assert np.allclose(c.sum(axis=1), np.log(q / (1 - q)), atol=1e-6)
