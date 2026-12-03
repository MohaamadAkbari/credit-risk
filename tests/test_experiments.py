"""Phase 5 runner end to end (credit_risk.models.experiments) on small synthetic data: fit, evaluate, verdicts, report."""
import numpy as np
import pytest
from test_baselines import CFG, SELECTED, _fold

pytest.importorskip("lightgbm")

from credit_risk.evaluate.profit import Economics  # noqa: E402
from credit_risk.models.baselines import APPROVE_ALL, decide, fit_baselines, labels  # noqa: E402
from credit_risk.models.experiments import (  # noqa: E402
    candidate_label,
    evaluate,
    fit_candidate,
    sensitivity,
    verdict,
    write_markdown,
)
from credit_risk.models.scorecard import NeutralRule  # noqa: E402
from credit_risk.models.training import TrainingData  # noqa: E402

MANIFEST = {"stages": {"A": {"blocks": ["app"]}, "C": {"blocks": ["app", "bur"]}},
            "blocks": {"app": {"features": ["EXT_SOURCE_MEAN", "EXT_SOURCE_12_MEAN", "CREDIT_TERM", "EDUCATION",
                                            "AMT_CREDIT"]},
                       "bur": {"features": ["BUR_NO_RECORD", "BUR_DEBT"]}}}
P5 = {"lightgbm": {"fixed": {"objective": "binary", "learning_rate": 0.1, "verbose": -1, "num_threads": 1,
                             "deterministic": True, "force_row_wise": True, "bagging_freq": 1},
                   "max_rounds": 300, "early_stopping_rounds": 20, "monotone_constraints_method": "basic"},
      "seeds": [42, 7],
      "reduced_proxy_drop": ["CREDIT_TERM"],
      "candidates": {"gbm_A": {"stage": "A", "variant": "full"}, "gbm_C": {"stage": "C", "variant": "full"},
                     "gbm_mono_C_reduced": {"stage": "C", "variant": "reduced", "monotone": True}},
      "comparisons": [["gbm_C", "gbm_A"], ["gbm_mono_C_reduced", "gbm_C"], ["gbm_A", "scorecard_A"]],
      "hypotheses": {"H1": {"text": "beats scorecard", "policy": "gbm_C", "reference": "scorecard_C", "test": "above_zero"},
                     "H2": {"text": "target", "policy": "gbm_C", "reference": "approve_all", "test": "point_at_target"},
                     "H7": {"text": "seeds", "policy": "gbm_C", "test": "seed_sd", "max_sd": 0.05}}}


@pytest.fixture(scope="module")
def run():
    train, valid = _fold(20_000, 1), _fold(8_000, 2)
    data = TrainingData(train, valid, np.arange(len(train.y)) % 5, MANIFEST, {"features_C_sha256": "x"})
    econ = Economics(0.12, 0.60)
    shapes = {"EXT_SOURCE_MEAN": -1, "BUR_DEBT": 1}
    cands = {cid: fit_candidate(cid, c, P5, {"num_leaves": 7, "feature_fraction": 0.8, "bagging_fraction": 0.8}, data, shapes, econ) for cid, c in P5["candidates"].items()}
    models = fit_baselines(train, CFG, econ, SELECTED, {}, NeutralRule("BUR_NO_RECORD", {"BUR_DEBT"}, set()))
    r = evaluate(cands, decide(models, valid.X, econ.break_even), labels(models, CFG), data, P5, econ)
    return cands, r, econ


def test_candidates_use_their_features_and_seeds(run):
    cands, _, _ = run
    assert cands["gbm_A"]["features"] == MANIFEST["blocks"]["app"]["features"]
    assert "CREDIT_TERM" not in cands["gbm_mono_C_reduced"]["features"]
    assert cands["gbm_mono_C_reduced"]["n_constrained"] == 2 and cands["gbm_C"]["n_constrained"] == 0
    for c in cands.values():
        assert set(c["valid_pred"]) == {42, 7} and 0 < c["rounds"] <= 300
        assert not np.allclose(c["valid_pred"][42], c["valid_pred"][7])     # the seed drives row / feature sampling


def test_evaluate_reports_every_pair_gate_and_hypothesis(run):
    _, r, _ = run
    pairs = {(x["policy"], x["reference"]) for x in r["lifts"]}
    for c in ["gbm_A", "gbm_C", "gbm_mono_C_reduced"]:
        assert (c, APPROVE_ALL) in pairs and (c, "scorecard_C") in pairs and c in r["gates"]
    assert ("gbm_C", "gbm_A") in pairs and ("gbm_A", "scorecard_A") in pairs
    assert set(r["hypotheses"]) == {"H1", "H2", "H7"}
    assert all(h["verdict"] in {"supported", "not supported", "inconclusive", "contradicted"}
               for h in r["hypotheses"].values())
    assert r["seed_spread"]["gbm_C"]["sd"] >= 0 and len(r["seed_spread"]["gbm_C"]["lifts"]) == 2
    assert set(r["details"]["gbm_C"]["gain_by_block"]) <= {"app", "bur"}
    assert r["labels"]["gbm_mono_C_reduced"] == "LightGBM, monotone, stage C, reduced-proxy"


def test_report_writes(run, tmp_path):
    _, r, econ = run
    r = {"economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": econ.break_even},
         "rows": {"train": 20_000, "valid": 8_000}, **r}
    tuning = {"trials": 3, "seed": 42, "tuned_on": "gbm_C", "objective": "log-loss", "best_trial": 1, "cv_logloss": 0.2,
              "cv_auc": 0.7, "cv_lift": 0.1, "rounds": 50, "logloss_vs_lift_spearman": -0.5,
              "logloss_vs_auc_spearman": -0.9, "params": {"num_leaves": 7, "lambda_l2": 0.5}}
    write_markdown(r, tmp_path / "e.md", tuning, P5)
    text = (tmp_path / "e.md").read_text()
    for heading in ["## Results", "## Pre-registered hypotheses", "## Gates", "## Ablations", "## Seed spread",
                    "## Calibration", "## Economics sensitivity", "## Tuning"]:
        assert heading in text
    assert "LightGBM, stage C" in text


def test_verdicts():
    lifts = {("a", "b"): (0.02, 0.01, 0.03), ("c", "b"): (0.01, -0.01, 0.03), ("d", "b"): (-0.02, -0.03, -0.01),
             ("e", "z"): (0.09, 0.07, 0.11)}
    t = {"min_lift": 0.10}
    assert verdict({"test": "above_zero", "policy": "a", "reference": "b"}, lifts, {}, t)[0] == "supported"
    assert verdict({"test": "above_zero", "policy": "c", "reference": "b"}, lifts, {}, t)[0] == "inconclusive"
    assert verdict({"test": "above_zero", "policy": "d", "reference": "b"}, lifts, {}, t)[0] == "contradicted"
    assert verdict({"test": "not_below_zero", "policy": "c", "reference": "b"}, lifts, {}, t)[0] == "supported"
    assert verdict({"test": "not_below_zero", "policy": "d", "reference": "b"}, lifts, {}, t)[0] == "not supported"
    assert verdict({"test": "point_at_target", "policy": "e", "reference": "z"}, lifts, {}, t)[0] == "not supported"
    assert verdict({"test": "seed_sd", "policy": "a", "max_sd": 0.003}, lifts, {"a": {"sd": 0.001}}, t)[0] == "supported"


def test_sensitivity_moves_cutoffs_of_probability_models_only():
    class V:
        y = np.array([0, 0, 1, 0, 1])
        amount = np.ones(5)
    p = np.array([0.05, 0.15, 0.5, 0.12, 0.3])
    pol = {APPROVE_ALL: (np.ones(5), None), "rule": (np.array([1, 1, 0, 1, 1.0]), None), "m": ((p < 0.2) * 1.0, p)}
    rows = sensitivity(pol, V, {"margin": [0.12], "lgd": [0.6, 0.1]})
    assert rows[0]["break_even"] == pytest.approx(0.12 / 0.72)
    # LGD 10%: break-even 54.5%, the model approves everyone, so its gain over approving everyone is zero
    assert rows[1]["gain"]["m"] == pytest.approx(0.0) and rows[1]["gain"]["rule"] != 0


def test_candidate_label():
    assert candidate_label({"monotone": False, "stage": "B", "variant": "full"}) == "LightGBM, stage B"


def test_fit_all_resumes_from_a_partial_candidate(tmp_path, monkeypatch):
    """Progress is saved per step; a candidate missing a seed refits only that seed, with identical results."""
    import json
    import pickle

    from credit_risk.models import experiments
    params = tmp_path / "gbm_params.json"
    params.write_text(json.dumps({"params": {"num_leaves": 7, "feature_fraction": 0.8, "bagging_fraction": 0.8}}))
    monkeypatch.setattr(experiments, "PARAMS", params)
    train, valid = _fold(6_000, 3), _fold(2_000, 4)
    data = TrainingData(train, valid, np.arange(len(train.y)) % 5, MANIFEST, {"features_C_sha256": "x"})
    cfg = {**P5, "cv": {"n_splits": 5, "seed": 42}, "candidates": {"gbm_A": P5["candidates"]["gbm_A"]}}
    econ = Economics(0.12, 0.60)
    first = experiments.fit_all(cfg, data, ["gbm_A"], econ, models_dir=tmp_path)
    path = tmp_path / "gbm_A.pkl"
    res = pickle.loads(path.read_bytes())
    kept = res["valid_pred"].pop(7)
    path.write_bytes(pickle.dumps(res))
    again = experiments.fit_all(cfg, data, ["gbm_A"], econ, models_dir=tmp_path)
    assert np.allclose(again["gbm_A"]["valid_pred"][7], kept)
    assert np.allclose(again["gbm_A"]["valid_pred"][42], first["gbm_A"]["valid_pred"][42])
    path.write_bytes(b"cut off mid-wri")                  # a truncated file is refitted, not an error
    assert set(experiments.fit_all(cfg, data, ["gbm_A"], econ, models_dir=tmp_path)["gbm_A"]["valid_pred"]) == {42, 7}
