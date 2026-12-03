"""Phase 5 runner end to end (credit_risk.models.experiments) on small synthetic data: fit, evaluate, verdicts, report."""
import numpy as np
import pytest
from _require import require  # noqa: E402
from test_baselines import CFG, SELECTED, _fold

require("lightgbm")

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
                     "gbm_mono_C_reduced": {"stage": "C", "variant": "reduced", "monotone": True},
                     "logreg_C": {"stage": "C", "variant": "full", "family": "logreg"},
                     "logreg_C_reduced": {"stage": "C", "variant": "reduced", "family": "logreg"},
                     "mlp_C": {"stage": "C", "variant": "full", "family": "mlp"}},
      "sklearn": {"logreg": {"fixed": {"max_iter": 500}, "grid": {"C": [0.01, 1.0]}, "tune_on": "logreg_C"},
                  "mlp": {"fixed": {"solver": "adam", "batch_size": 256, "learning_rate_init": 0.01, "max_iter": 20,
                                    "early_stopping": True, "validation_fraction": 0.1, "n_iter_no_change": 3},
                          "grid": {"hidden_layer_sizes": [[8]], "alpha": [0.001]}, "tune_on": "mlp_C"}},
      "comparisons": [["gbm_C", "gbm_A"], ["gbm_mono_C_reduced", "gbm_C"], ["gbm_A", "scorecard_A"],
                      ["gbm_C", "logreg_C"]],
      "hypotheses": {"H1": {"text": "beats scorecard", "policy": "gbm_C", "reference": "scorecard_C", "test": "above_zero"},
                     "H2": {"text": "target", "policy": "gbm_C", "reference": "approve_all", "test": "point_at_target"},
                     "H7": {"text": "seeds", "policy": "gbm_C", "test": "seed_sd", "max_sd": 0.05},
                     "H10": {"text": "mlp no gain", "policy": "mlp_C", "reference": "gbm_C", "test": "not_above_zero"}},
      "tracking": {"mlflow_uri": "sqlite:///unused.db", "experiment": "test"}}
TUNED = {"num_leaves": 7, "feature_fraction": 0.8, "bagging_fraction": 0.8}


@pytest.fixture(scope="module")
def run():
    train, valid = _fold(20_000, 1), _fold(8_000, 2)
    data = TrainingData(train, valid, np.arange(len(train.y)) % 5, MANIFEST, {"features_C_sha256": "x"})
    econ = Economics(0.12, 0.60)
    shapes = {"EXT_SOURCE_MEAN": -1, "BUR_DEBT": 1}
    cands = {}
    for cid, c in P5["candidates"].items():
        sk_params = cands["logreg_C"]["params"] if cid == "logreg_C_reduced" else None
        cands[cid] = fit_candidate(cid, c, P5, TUNED, data, shapes, econ, sk_params)
    models = fit_baselines(train, CFG, econ, SELECTED, {}, NeutralRule("BUR_NO_RECORD", {"BUR_DEBT"}, set()))
    r = evaluate(cands, decide(models, valid.X, econ.break_even), labels(models, CFG), data, P5, econ)
    return cands, r, econ, data


def test_candidates_use_their_features_and_seeds(run):
    cands, _, _, _ = run
    assert cands["gbm_A"]["features"] == MANIFEST["blocks"]["app"]["features"]
    assert "CREDIT_TERM" not in cands["gbm_mono_C_reduced"]["features"]
    assert cands["gbm_mono_C_reduced"]["n_constrained"] == 2 and cands["gbm_C"]["n_constrained"] == 0
    for c in cands.values():
        assert set(c["valid_pred"]) == {42, 7}
        if c["family"] == "lightgbm":
            assert 0 < c["rounds"] <= 300 and c["params"] == TUNED and c["importance"] is not None
        if c["family"] == "logreg":                                         # deterministic: one model for every seed
            assert c["rounds"] is None and np.array_equal(c["valid_pred"][42], c["valid_pred"][7])
        else:
            assert not np.allclose(c["valid_pred"][42], c["valid_pred"][7])  # the seed drives sampling or weights
    assert "CREDIT_TERM" not in cands["logreg_C_reduced"]["features"]
    assert cands["logreg_C_reduced"]["params"] == cands["logreg_C"]["params"]          # reused, not re-searched
    assert len(cands["logreg_C"]["grid_results"]) == 2 and len(cands["logreg_C_reduced"]["grid_results"]) == 1


def test_evaluate_reports_every_pair_gate_and_hypothesis(run):
    _, r, _, _ = run
    pairs = {(x["policy"], x["reference"]) for x in r["lifts"]}
    for c in ["gbm_A", "gbm_C", "gbm_mono_C_reduced"]:
        assert (c, APPROVE_ALL) in pairs and (c, "scorecard_C") in pairs and c in r["gates"]
    assert ("gbm_C", "gbm_A") in pairs and ("gbm_A", "scorecard_A") in pairs
    assert set(r["hypotheses"]) == {"H1", "H2", "H7", "H10"}
    assert all(h["verdict"].split(" (")[0] in {"supported", "not supported", "inconclusive", "contradicted"}
               for h in r["hypotheses"].values())
    assert ("gbm_C", "logreg_C") in pairs and ("mlp_C", "gbm_C") in pairs
    assert r["labels"]["logreg_C"] == "Logistic regression, all features, stage C"
    assert "gain_by_block" not in r["details"]["logreg_C"] and r["details"]["logreg_C"]["params"] in ({"C": 0.01}, {"C": 1.0})
    prods = r["products"]["gbm_C"]                                     # D83: per-product results
    assert set(prods) == {"Cash loans", "Revolving loans"}
    assert sum(x["applicants"] for x in prods.values()) == 8_000
    assert r["seed_spread"]["gbm_C"]["sd"] >= 0 and len(r["seed_spread"]["gbm_C"]["lifts"]) == 2
    assert set(r["details"]["gbm_C"]["gain_by_block"]) <= {"app", "bur"}
    assert r["labels"]["gbm_mono_C_reduced"] == "LightGBM, monotone, stage C, reduced-proxy"


def test_report_writes(run, tmp_path):
    _, r, econ, _ = run
    r = {"economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": econ.break_even},
         "rows": {"train": 20_000, "valid": 8_000}, **r}
    tuning = {"trials": 3, "seed": 42, "tuned_on": "gbm_C", "objective": "log-loss", "best_trial": 1, "cv_logloss": 0.2,
              "cv_auc": 0.7, "cv_lift": 0.1, "rounds": 50, "logloss_vs_lift_spearman": -0.5,
              "logloss_vs_auc_spearman": -0.9, "params": {"num_leaves": 7, "lambda_l2": 0.5}}
    write_markdown(r, tmp_path / "e.md", tuning, P5)
    text = (tmp_path / "e.md").read_text()
    for heading in ["## Results", "## Pre-registered hypotheses", "## Gates", "## Ablations", "## Seed spread",
                    "## Calibration", "## Results per product", "## Grid search", "## Economics sensitivity",
                    "## Tuning"]:
        assert heading in text
    assert "LightGBM, stage C" in text and "C=" in text


def test_verdicts():
    lifts = {("a", "b"): (0.02, 0.01, 0.03), ("c", "b"): (0.01, -0.01, 0.03), ("d", "b"): (-0.02, -0.03, -0.01),
             ("e", "z"): (0.09, 0.07, 0.11)}
    t = {"min_lift": 0.10}
    assert verdict({"test": "above_zero", "policy": "a", "reference": "b"}, lifts, {}, t)[0] == "supported"
    assert verdict({"test": "above_zero", "policy": "c", "reference": "b"}, lifts, {}, t)[0] == "inconclusive"
    assert verdict({"test": "above_zero", "policy": "d", "reference": "b"}, lifts, {}, t)[0] == "contradicted"
    v, ev = verdict({"test": "not_below_zero", "policy": "c", "reference": "b"}, lifts, {}, t)
    assert v == "supported (no significant cost)" and ev.endswith("the cost may be up to 1.0%")   # D82: give the bound
    assert verdict({"test": "not_below_zero", "policy": "d", "reference": "b"}, lifts, {}, t)[0] == \
        "not supported (significant cost)"
    v, ev = verdict({"test": "not_above_zero", "policy": "c", "reference": "b"}, lifts, {}, t)
    assert v == "supported (no significant gain)" and ev.endswith("the gain may be up to 3.0%")
    assert verdict({"test": "not_above_zero", "policy": "a", "reference": "b"}, lifts, {}, t)[0] == \
        "not supported (significant gain)"
    assert verdict({"test": "not_above_zero", "policy": "d", "reference": "b"}, lifts, {}, t)[0] == \
        "supported (significantly lower)"
    assert verdict({"test": "not_below_zero", "policy": "a", "reference": "b"}, lifts, {}, t)[0] == \
        "supported (significantly higher)"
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


def test_mlflow_logs_one_run_per_candidate(run, tmp_path):
    mlflow = require("mlflow")
    from credit_risk.models.experiments import log_mlflow
    cands, r, _, data = run
    cfg = {**P5, "tracking": {"mlflow_uri": f"sqlite:///{tmp_path}/m.db", "experiment": "t"}}
    log_mlflow(r, cands, data, cfg)
    runs = mlflow.search_runs(experiment_names=["t"])
    assert len(runs) == len(cands) and set(runs["tags.mlflow.runName"]) == set(cands)
    assert {"metrics.lift_vs_scorecard_C", "params.family", "tags.git_commit"} <= set(runs.columns)


def test_fit_all_reduced_sklearn_variant_waits_for_and_reuses_its_full_variant(tmp_path, monkeypatch):
    import json

    from credit_risk.models import experiments
    params = tmp_path / "gbm_params.json"
    params.write_text(json.dumps({"params": TUNED}))
    monkeypatch.setattr(experiments, "PARAMS", params)
    train, valid = _fold(4_000, 5), _fold(1_000, 6)
    data = TrainingData(train, valid, np.arange(len(train.y)) % 5, MANIFEST, {"features_C_sha256": "x"})
    cfg = {**P5, "cv": {"n_splits": 5, "seed": 42}}
    econ = Economics(0.12, 0.60)
    assert experiments.fit_all(cfg, data, ["logreg_C_reduced"], econ, models_dir=tmp_path) == {}   # waits
    out = experiments.fit_all(cfg, data, ["logreg_C", "logreg_C_reduced"], econ, models_dir=tmp_path)
    assert out["logreg_C_reduced"]["params"] == out["logreg_C"]["params"]
