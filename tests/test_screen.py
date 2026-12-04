"""Screening runner (credit_risk.models.screen, ADR 0008) on small synthetic data: the sample, the search space, the
tuning loop, the evaluation, the figures and the report."""
import numpy as np
import pytest
from _require import require
from test_zoo import CFG as ZCFG
from test_zoo import _data

for lib in ("lightgbm", "xgboost", "catboost", "optuna", "matplotlib"):
    require(lib)

from credit_risk.evaluate.profit import Economics  # noqa: E402
from credit_risk.models import screen  # noqa: E402

CFG = {**ZCFG, "seed": 42,
       "sample": {"fit_per_fold": 300, "fit_folds": [0, 1, 2], "es_fold": 3, "holdout": 500, "holdout_fold": 4},
       "families": {"lightgbm": {"label": "LightGBM", "defaults": {"num_leaves": 7}},
                    "logreg_sgd": {"label": "Logistic regression (SGD)", "defaults": {}},
                    "mlp": {"label": "MLP", "defaults": {"hidden_layer_sizes": [8], "batch_size": 128}}},
       "tuning": {"top": 2, "trials": 3, "startup_trials": 2,
                  "search": {"lightgbm": {"num_leaves": [4, 16, "log"], "bagging_freq": [1]},
                             "logreg_sgd": {"alpha": [0.00001, 0.01, "log"]},
                             "mlp": {"hidden_layer_sizes": [[4], [8, 4]], "batch_size": [64, 128, 256]}}},
       "evaluation": {"bootstrap_reps": 50, "reference": "lightgbm"}}


@pytest.fixture(scope="module")
def world():
    X, y = _data(3000, 7)
    cvf = np.arange(len(y)) % 5
    amount = np.random.default_rng(1).uniform(1e4, 1e5, len(y))
    return X, y, cvf, amount, screen.sample_rows(cvf, y, CFG)


def test_sample_parts_are_disjoint_sized_and_stratified(world):
    X, y, cvf, _, idx = world
    assert len(idx["fit"]) == 900 and len(idx["es"]) == 300 and len(idx["hold"]) == 500
    assert set(cvf[idx["fit"]]) == {0, 1, 2} and set(cvf[idx["es"]]) == {3} and set(cvf[idx["hold"]]) == {4}
    assert not (set(idx["fit"]) & set(idx["es"]) or set(idx["fit"]) & set(idx["hold"]))
    assert abs(y[idx["hold"]].mean() - y[cvf == 4].mean()) < 0.01
    assert all(np.array_equal(idx[k], screen.sample_rows(cvf, y, CFG)[k]) for k in idx)    # fixed seed


def test_suggest_reads_ranges_and_choices():
    optuna = require("optuna")
    space = {"a": [1, 10], "b": [0.1, 1.0, "log"], "c": [[32], [128, 64]], "d": [256, 512, 1024], "e": [1]}
    t = optuna.trial.FixedTrial({"a": 3, "b": 0.5, "c": "[128, 64]", "d": "512", "e": "1"})
    assert screen.suggest(t, space) == {"a": 3, "b": 0.5, "c": [128, 64], "d": 512, "e": 1}


def test_runner_end_to_end(world, tmp_path):
    X, y, cvf, amount, idx = world
    results = {f"default:{f}": screen.run_model(f, screen.settings(f, CFG), CFG, X, y, idx, {}, "default", tmp_path)
               for f in CFG["families"]}
    again = screen.run_model("lightgbm", screen.settings("lightgbm", CFG), CFG, X, y, idx, {}, "default", tmp_path)
    assert np.array_equal(again["p_hold"], results["default:lightgbm"]["p_hold"])             # cached
    top = sorted(results, key=lambda m: results[m]["es_logloss"])[:2]
    studies = {}
    for m in top:
        f = m.split(":")[1]
        study = screen.tune_family(f, CFG, X, y, cvf, idx, f"sqlite:///{tmp_path}/o.db")
        studies[f] = screen.study_record(study, f, CFG)
        assert studies[f]["trials"] == 3 and studies[f]["best_so_far"][-1] == pytest.approx(studies[f]["best_cv_logloss"])
        results[f"tuned:{f}"] = screen.run_model(f, studies[f]["params"], CFG, X, y, idx, {}, "tuned", tmp_path)
    econ = Economics(0.12, 0.60)
    r = screen.evaluate(results, y[idx["hold"]], amount[idx["hold"]], econ, CFG)
    assert set(r["metrics"]) == set(results)
    pairs = {(x["policy"], x["reference"]) for x in r["lifts"]}
    assert all((m, "approve_all") in pairs for m in results) and ("default:mlp", "default:lightgbm") in pairs
    r["no_model"] = {"es": 0.28, "hold": 0.28}
    r = {"economics": {"margin": 0.12, "lgd": 0.6, "break_even": econ.break_even},
         "sizes": {k: len(v) for k, v in idx.items()}, "tuning": studies,
         "curves": {m: res["curve"] for m, res in results.items()}, **r}
    files = screen.figures(r, results, studies, CFG, tmp_path / "fig")
    assert {p.split("/")[-1] for p in files} == {"curves_default.png", "curves_tuned.png", "tuning.png", "holdout.png"}
    screen.write_markdown(r, tmp_path / "s.md", CFG)
    text = (tmp_path / "s.md").read_text()
    for h in ["## Hold-out results", "## Training curves at default settings", "## Tuning the three best families"]:
        assert h in text


def test_tuning_time_budget_stops_between_trials_and_resumes(world, tmp_path):
    X, y, cvf, _, idx = world
    storage = f"sqlite:///{tmp_path}/b.db"
    first = screen.tune_family("lightgbm", CFG, X, y, cvf, idx, storage, n_trials=1)        # one trial sets the pace
    assert len([t for t in first.trials if t.state.name == "COMPLETE"]) == 1
    stopped = screen.tune_family("lightgbm", CFG, X, y, cvf, idx, storage, time_budget=0.0)
    assert len([t for t in stopped.trials if t.state.name == "COMPLETE"]) == 1               # no room: nothing started
    done = screen.tune_family("lightgbm", CFG, X, y, cvf, idx, storage)
    whole = screen.tune_family("lightgbm", CFG, X, y, cvf, idx, f"sqlite:///{tmp_path}/c.db")
    assert [t.params for t in done.trials if t.state.name == "COMPLETE"] == \
        [t.params for t in whole.trials if t.state.name == "COMPLETE"]                       # same draws either way
