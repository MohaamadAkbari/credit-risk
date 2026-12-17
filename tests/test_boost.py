"""Phase 6 chunked training (credit_risk.models.boost, .tune_boost, .fit_boost; ADR 0010, D100) on small synthetic
data: a run split over sessions gives exactly the result of one run, early stopping matches LightGBM's rule, SHAP
values add up to the model's log-odds, and a trial left unfinished is resumed rather than thrown away."""
import pickle

import numpy as np
import pytest
from _require import require
from test_baselines import _fold

require("xgboost")
require("catboost")
optuna = require("optuna")

from credit_risk.evaluate.profit import Economics  # noqa: E402
from credit_risk.models import boost, fit_boost, gbm, tune_boost  # noqa: E402
from credit_risk.models.training import TrainingData  # noqa: E402

FEATS = ["EXT_SOURCE_MEAN", "CREDIT_TERM", "BUR_DEBT", "EDUCATION"]
MANIFEST = {"stages": {"C": {"blocks": ["app"]}}, "blocks": {"app": {"features": FEATS}}}
BC = {"learning_rate": 0.3, "max_rounds": 60, "early_stopping_rounds": 6, "chunk": 4, "threads": 1,
      "xgboost": {"fixed": {"objective": "binary:logistic", "eval_metric": "logloss", "tree_method": "hist"},
                  "search_from": None},
      "catboost": {"fixed": {"loss_function": "Logloss"}, "search_from": None},
      "tuning": {"trials": 3, "startup_trials": 2, "seed": 7, "first_trial_from": "no-such-file.json"}}
SPACE = {"xgboost": {"max_depth": [2, 4], "subsample": [0.5, 1.0]},
         "catboost": {"depth": [2, 4], "l2_leaf_reg": [1.0, 10.0, "log"]}}
QUIET = dict(log=lambda *a, **k: None)


@pytest.fixture(scope="module")
def data():
    train = _fold(1_500, 5)
    valid = _fold(500, 6)
    return TrainingData(train, valid, np.arange(len(train.y)) % 3, MANIFEST, {})


@pytest.fixture(autouse=True)
def _space(monkeypatch, tmp_path):
    monkeypatch.setattr(tune_boost, "search_space", lambda cfg, name: SPACE[name])
    monkeypatch.setattr(boost, "SNAPSHOTS", tmp_path / "snapshots")


def _roundtrip(x):
    return pickle.loads(pickle.dumps(x))


def test_chunk_seed_is_stable_and_distinct():
    assert boost.chunk_seed(42, 0) == boost.chunk_seed(42, 0)
    seeds = {boost.chunk_seed(s, c) for s in (7, 42) for c in range(50)}
    assert len(seeds) == 100 and all(0 <= s < 2**31 for s in seeds)


def test_stop_round_follows_lightgbm_rule():
    curve = [5, 4, 3, 3.5, 3.2, 2.9, 3, 3, 3, 3, 1]
    assert boost.stop_round(curve, 3, 100) == (9, 6)          # best at 6; 3 rounds later, stop (round 11 never seen)
    assert boost.stop_round(curve[:8], 3, 100) is None        # patience not yet used up
    assert boost.stop_round([3, 2, 1], 10, 3) == (3, 3)       # max_rounds reached


@pytest.mark.parametrize("name", ["xgboost", "catboost"])
def test_split_cv_equals_whole_cv(data, name):
    L = boost.lib(name)
    X, y, folds = data.train.X[FEATS], data.train.y, gbm.fold_indices(data.cv_fold)
    p = L.params(BC, {"max_depth": 3} if name == "xgboost" else {"depth": 3})
    whole = boost.CVState.new(name, p, 42, len(folds), BC)
    while not whole.done:
        boost.cv_step(whole, X, y, folds)
    split = boost.CVState.new(name, p, 42, len(folds), BC)
    while not split.done:                                     # every step in a "new session"
        split = _roundtrip(boost.cv_step(_roundtrip(split), X, y, folds))
    a, b = boost.cv_result(whole, X, y, folds), boost.cv_result(split, X, y, folds)
    assert a.rounds == b.rounds and 0 < a.rounds <= BC["max_rounds"]
    assert np.array_equal(a.oof, b.oof) and a.logloss == b.logloss
    assert len({len(c) for c in whole.curves}) == 1                      # the folds grew in lockstep


@pytest.mark.parametrize("name", ["xgboost", "catboost"])
def test_model_in_steps_equals_one_fit_and_shap_adds_up(data, name):
    L = boost.lib(name)
    p = L.params(BC, {})
    tr, va = data.train, data.valid
    one = boost.BoostModel(name, FEATS, p, 10, 42, 4).fit(tr.X, tr.y)
    steps = boost.BoostModel(name, FEATS, p, 10, 42, 4)
    while not steps.fitted:
        steps = _roundtrip(steps.fit_step(tr.X, tr.y))
    assert steps.done_rounds == 10
    assert np.array_equal(one.predict_proba(va.X), steps.predict_proba(va.X))
    c = one.contributions(va.X)
    logit = np.log(one.predict_proba(va.X) / (1 - one.predict_proba(va.X)))
    assert list(c.columns) == [*FEATS, "expected_value"]
    assert np.allclose(c.sum(axis=1).to_numpy(), logit, atol=1e-4)
    imp = one.importance()
    assert set(imp.index) == set(FEATS) and imp.sum() == pytest.approx(1.0)


def test_catboost_cut_by_deadlines_equals_one_fit(data):
    """Sessions that end mid-fit (deadline), and a lost snapshot, still give the uninterrupted model (D100)."""
    import time
    L = boost.lib("catboost")
    tr, va = data.train, data.valid
    one = boost.BoostModel("catboost", FEATS, L.params(BC, {}), 40, 42, 4, tag="one").fit(tr.X, tr.y)
    cut = boost.BoostModel("catboost", FEATS, L.params(BC, {}), 40, 42, 4, tag="cut")
    steps = 0
    while not cut.fitted:
        cut = _roundtrip(cut.fit_step(tr.X, tr.y, deadline=time.time() + 0.002))
        steps += 1
        if steps == 2:
            boost.remove_snapshot(cut.snapshot)                    # a new session without the old snapshot
    assert steps > 2 and cut.done_rounds == 40
    assert np.array_equal(one.predict_proba(va.X), cut.predict_proba(va.X))


@pytest.mark.parametrize("name", ["xgboost", "catboost"])
def test_study_split_over_sessions_equals_one_run(data, tmp_path, name):
    cfg = {"boosting": BC}
    tr = data.train
    args = (cfg, name, tr.X[FEATS], tr.y, tr.amount, data.cv_fold)
    whole = tune_boost.run_study(*args, tune_boost.storage(tmp_path / "a.db"), econ=Economics(0.12, 0.6),
                                 models=tmp_path / "a", **QUIET)
    store = tmp_path / "b.db"
    for _ in range(200):                                       # three CV steps per "session"
        s = tune_boost.run_study(*args, tune_boost.storage(store), econ=Economics(0.12, 0.6), models=tmp_path / "b",
                                 max_steps=3, **QUIET)
        if len(tune_boost.complete(s)) == 3:
            break
    split = optuna.load_study(study_name=f"phase6_{name}_C", storage=tune_boost.storage(store))
    assert [t.params for t in tune_boost.complete(whole)] == [t.params for t in tune_boost.complete(split)]
    assert [t.value for t in tune_boost.complete(whole)] == [t.value for t in tune_boost.complete(split)]
    assert all(t.state != optuna.trial.TrialState.FAIL for t in split.trials)   # unfinished trials were resumed
    rec = tune_boost.best_record(whole, cfg, name)
    assert rec["trials"] == 3 and set(rec["params"]) == set(SPACE[name]) and rec["rounds"] > 0


def test_first_trial_is_enqueued(data, tmp_path, monkeypatch):
    monkeypatch.setattr(tune_boost, "first_trial", lambda cfg, name: {"max_depth": 2, "subsample": 0.75, "other": 1})
    tr = data.train
    s = tune_boost.run_study({"boosting": BC}, "xgboost", tr.X[FEATS], tr.y, tr.amount, data.cv_fold,
                             tune_boost.storage(tmp_path / "e.db"), n_trials=1, econ=Economics(0.12, 0.6),
                             models=tmp_path, **QUIET)
    assert tune_boost.complete(s)[0].params == {"max_depth": 2, "subsample": 0.75}


def test_fit_candidates_split_equals_whole(data, tmp_path):
    cfg = {"boosting": BC, "candidates": {"xgb_C": {"stage": "C", "variant": "full", "family": "xgboost"},
                                          "cat_C_reduced": {"stage": "C", "variant": "reduced", "family": "catboost"}}}
    p5 = {"seeds": [42, 7], "reduced_proxy_drop": ["CREDIT_TERM"], "cv": {"n_splits": 3, "seed": 42}}
    tuned = {"xgboost": {"max_depth": 3}, "catboost": {"depth": 3}}
    econ, ids = Economics(0.12, 0.6), ["xgb_C", "cat_C_reduced"]
    whole = fit_boost.fit_all(cfg, p5, data, ids, econ, models=tmp_path / "a", tuned=tuned, **QUIET)
    for _ in range(500):
        split = fit_boost.fit_all(cfg, p5, data, ids, econ, models=tmp_path / "b", tuned=tuned, max_steps=2, **QUIET)
        if len(split) == 2:
            break
    assert set(whole) == set(split) == set(ids)
    for cid in ids:
        a, b = whole[cid], split[cid]
        assert a["rounds"] == b["rounds"] and set(a["valid_pred"]) == {42, 7}
        assert all(np.array_equal(a["valid_pred"][s], b["valid_pred"][s]) for s in (42, 7))
        assert np.array_equal(a["oof"], b["oof"])
        for k in ("features", "cv_logloss", "cv_auc", "cv_lift", "train_auc", "importance", "model", "family"):
            assert k in a
    assert "CREDIT_TERM" not in whole["cat_C_reduced"]["features"]
    cat = whole["cat_C_reduced"]["valid_pred"]
    assert not np.array_equal(cat[42], cat[7])                                                     # seeds matter


def test_fold_models_kept_only_when_asked(data, tmp_path):
    """ADR 0015 D292's diagnostic (D327): `keep_fold_models` keeps the five CV fold models, and each, at the chosen
    rounds, gives exactly the stored out-of-fold predictions of its held-out rows; by default they are dropped."""
    cfg = {"boosting": BC, "candidates": {"cat_C": {"stage": "C", "variant": "full", "family": "catboost"}}}
    p5 = {"seeds": [42], "reduced_proxy_drop": ["CREDIT_TERM"], "cv": {"n_splits": 3, "seed": 42}}
    tuned, econ = {"catboost": {"depth": 3}}, Economics(0.12, 0.6)
    kept = fit_boost.fit_all(cfg, p5, data, ["cat_C"], econ, models=tmp_path / "k", tuned=tuned,
                             keep_fold_models=True, **QUIET)["cat_C"]
    dropped = fit_boost.fit_all(cfg, p5, data, ["cat_C"], econ, models=tmp_path / "d", tuned=tuned, **QUIET)["cat_C"]
    assert all(m is None for m in dropped["cv_state"].models)
    st = kept["cv_state"]
    assert all(m is not None for m in st.models) and np.array_equal(kept["oof"], dropped["oof"])
    L = boost.lib("catboost")
    for blob, (_, held) in zip(st.models, gbm.fold_indices(data.cv_fold), strict=True):
        assert np.array_equal(L.predict(blob, data.train.X[kept["features"]].iloc[held], st.rounds), kept["oof"][held])
