"""Phase 4 baselines end to end (credit_risk.models.baselines) on small synthetic data: fit, decide, evaluate, report."""
import numpy as np
import pandas as pd

from credit_risk.evaluate.profit import Economics
from credit_risk.models.baselines import (
    APPROVE_ALL,
    Fold,
    decide,
    evaluate,
    fit_baselines,
    labels,
    rule_ids,
    stage_rule,
    write_markdown,
)
from credit_risk.models.scorecard import NeutralRule

CFG = {
    "scorecard": {"start_bins": 20, "min_bin_share": 0.05, "min_missing_share": 0.005, "max_vif": 5.0,
                  "never_remove": ["BUR_NO_RECORD"], "points": {"base_score": 600, "base_odds": 50, "pdo": 20},
                  "reasons_per_decline": 4, "reason_reference": "median"},
    "rule": {"score": {"A": "EXT_SOURCE_12_MEAN", "B": "EXT_SOURCE_MEAN", "C": "EXT_SOURCE_MEAN"},
             "grid_quantiles": [0.01, 0.40, 0.01], "missing": "approve"},
    "evaluation": {"bootstrap_reps": 50, "seed": 42},
    "targets": {"min_lift": 0.10, "max_default_approved": 0.065, "min_thin_approval_ratio": 0.92,
                "min_repayer_ratio": 0.8},
    "sensitivity": {"margin": [0.08, 0.12], "lgd": [0.6, 0.9]},
}
SELECTED = {"A": ["EXT_SOURCE_12_MEAN", "CREDIT_TERM"],
            "B": ["EXT_SOURCE_MEAN", "CREDIT_TERM", "BUR_NO_RECORD", "BUR_DEBT"],
            "C": ["EXT_SOURCE_MEAN", "CREDIT_TERM", "BUR_NO_RECORD", "BUR_DEBT", "EDUCATION"]}
GROUPS = ({"EXT_SOURCE_MEAN": "external_scores", "EXT_SOURCE_12_MEAN": "external_scores",
           "CREDIT_TERM": "repayment_burden", "BUR_NO_RECORD": "credit_bureau_history",
           "BUR_DEBT": "credit_bureau_history"},
          {"hidden": False, "credit_bureau_history": False, "external_scores": True, "repayment_burden": True},
          {"EXT_SOURCE_MEAN": "credit_bureau_history"})


def _fold(n, seed):
    rng = np.random.default_rng(seed)
    risk = rng.random(n)
    nr = rng.random(n) < 0.05 + 0.2 * risk            # no bureau record is commoner among riskier applicants
    X = pd.DataFrame({
        "EXT_SOURCE_MEAN": 1 - risk + rng.normal(0, 0.15, n),
        "EXT_SOURCE_12_MEAN": 1 - risk + rng.normal(0, 0.25, n),
        "CREDIT_TERM": 12 + 30 * risk + rng.normal(0, 5, n),
        "BUR_NO_RECORD": nr.astype(int),
        "BUR_DEBT": np.where(nr, np.nan, risk + rng.normal(0, 0.4, n)),
        "EDUCATION": pd.Categorical(np.where(rng.random(n) < 0.25, "higher", "secondary")),  # not a Series: X has its own index
        "AMT_CREDIT": rng.uniform(50_000, 1_000_000, n)}, index=pd.RangeIndex(seed * 10**6, seed * 10**6 + n))
    y = (rng.random(n) < 0.01 + 0.3 * risk**2).astype(int)
    audit = pd.DataFrame({"THIN_FILE": nr, "GENDER": np.where(rng.random(n) < 0.5, "F", "M"),
                          "AGE_BAND": np.where(risk + rng.normal(0, 0.5, n) > 0.8, "under 25", "25+"),
                          "CONTRACT_TYPE": np.where(rng.random(n) < 0.1, "Revolving loans", "Cash loans")},
                         index=X.index)
    return Fold(X, y, X.AMT_CREDIT.to_numpy(), audit)


def _fit():
    train, valid = _fold(30_000, 1), _fold(10_000, 2)
    econ = Economics(0.12, 0.60)
    neutral = NeutralRule("BUR_NO_RECORD", {"BUR_DEBT"}, set())
    models = fit_baselines(train, CFG, econ, SELECTED, {}, neutral)
    return train, valid, econ, models


def test_policy_ids_and_labels():
    assert rule_ids(CFG) == {"rule_A": ("EXT_SOURCE_12_MEAN", ["A"]), "rule_BC": ("EXT_SOURCE_MEAN", ["B", "C"])}
    assert stage_rule(CFG, "C") == "rule_BC"
    _, _, _, models = _fit()
    assert set(models) == {"rule_A", "rule_BC", "scorecard_A", "scorecard_B", "scorecard_C"}
    lab = labels(models, CFG)
    assert lab["scorecard_C"] == "Scorecard, stage C" and lab["rule_BC"].endswith("(stages B, C)")


def test_decide_uses_cutoff_for_scorecards_only():
    _, valid, _, models = _fit()
    lo, hi = decide(models, valid.X, 0.05), decide(models, valid.X, 0.30)
    assert lo[APPROVE_ALL][0].all()
    assert (lo["rule_BC"][0] == hi["rule_BC"][0]).all()                 # rules keep their own threshold
    assert lo["scorecard_C"][0].sum() < hi["scorecard_C"][0].sum()


def test_evaluate_end_to_end(tmp_path):
    train, valid, econ, models = _fit()
    r = evaluate(models, train, valid, econ, CFG, GROUPS)
    lifts = {(x["policy"], x["reference"]): x for x in r["lifts"]}
    assert ("scorecard_C", "rule_BC") in lifts and ("scorecard_A", "rule_A") in lifts
    x = lifts[("scorecard_C", APPROVE_ALL)]
    assert x["low"] <= x["lift"] <= x["high"] and x["lift"] > 0         # a real signal beats approving everyone
    assert set(r["gates"]) == set(models) and all("all" in g for g in r["gates"].values())
    # sensitivity: one row per grid cell; the central cell matches the main result
    assert len(r["sensitivity"]) == 4
    central = next(s for s in r["sensitivity"] if s["margin"] == 0.12 and s["lgd"] == 0.6)
    gain = r["results"]["scorecard_C"]["profit_amount"] - r["results"][APPROVE_ALL]["profit_amount"]
    assert abs(central["gain"]["scorecard_C"] - gain) < 1e-9
    # reasons against the median applicant: the majority education level is never cited
    rc = r["details"]["scorecard_C"]["reasons"]
    assert rc["reference"] == "median" and "credit_bureau_history" not in rc["group_shares"]
    sc = models["scorecard_C"]
    if "EDUCATION" in sc.features:
        rs = sc.reasons(valid.X[valid.X.EDUCATION == "secondary"], *GROUPS)
        assert not rs.reasons.map(lambda g: "EDUCATION" in g).any()
    # the report renders from the results alone
    r.update({"economics": {"margin": 0.12, "lgd": 0.6, "break_even": econ.break_even},
              "rows": {"train": len(train.y), "valid": len(valid.y)}, "targets": CFG["targets"]})
    out = tmp_path / "baselines.md"
    write_markdown(r, out, sc.points_table())
    text = out.read_text()
    assert "## Gates" in text and "## Economics sensitivity (D71)" in text and "Scorecard, stage C" in text
