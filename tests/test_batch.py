"""Phase 8 step 3: batch scoring on the API's code path (ADR 0013, D140). Generated mini-tables and a synthetic bundle;
no Kaggle data needed."""
import pandas as pd
from _require import require
from test_serve import _mini_interim, _tiny_bundle

from credit_risk.serve import bundle as bd
from credit_risk.serve import records as rec
from credit_risk.serve.batch import application_ids, score_folder
from credit_risk.serve.scorer import Scorer

COLS = ["pd", "decision", "route", "notice_reasons", "risk_factors", "out_of_contract"]


def _setup(tmp_path):
    require("catboost")
    interim = _mini_interim(tmp_path)
    out, _, _ = _tiny_bundle(tmp_path)
    return interim, Scorer(bd.load(out, expect=None))


def test_batch_equals_the_scorer_and_does_not_depend_on_chunks(tmp_path):
    interim, scorer = _setup(tmp_path)
    ids = application_ids(interim, "application_train")
    one, extra, timing = score_folder(scorer, interim, "application_train", ids, chunk=len(ids))
    many, _, _ = score_folder(scorer, interim, "application_train", ids, chunk=7)
    pd.testing.assert_frame_equal(one[COLS], many[COLS])
    direct = scorer.score(rec.read_interim(interim, ids, scorer.bundle.schema))
    assert (one.pd == direct.pd).all() and (one.decision == direct.decision).all()
    assert timing["applicants"] == len(ids) and set(extra["tables"]) == set(rec.TABLES)
    assert all((one.notice_reasons.map(len) > 0) == (one.decision == "decline"))
    assert all((one.risk_factors.map(len) > 0) == (one.decision == "review"))


def test_csv_input_scores_exactly_like_parquet(tmp_path):
    """The raw Kaggle CSVs and data/interim give the same values once normalised (D140)."""
    interim, scorer = _setup(tmp_path)
    csv = tmp_path / "csv"
    csv.mkdir()
    for p in interim.glob("*.parquet"):
        pd.read_parquet(p).to_csv(csv / f"{p.stem}.csv", index=False)
    ids = application_ids(interim, "application_train")
    assert (application_ids(csv, "application_train") == ids).all()
    a, ea, _ = score_folder(scorer, interim, "application_train", ids)
    b, eb, _ = score_folder(scorer, csv, "application_train", ids)
    pd.testing.assert_frame_equal(a[COLS], b[COLS])
    assert ea["columns"] == eb["columns"]


def test_out_of_contract_columns_count_values():
    schema = {"application_train": {"key": "SK_ID_CURR", "columns": {
        "SK_ID_CURR": {"type": "int"}, "AMT_CREDIT": {"type": "float", "min": 100.0, "max": 1000.0},
        "NAME_CONTRACT_TYPE": {"type": "string", "levels": ["Cash loans"]}}}}
    df = rec.normalise("application_train", [{"SK_ID_CURR": 1, "AMT_CREDIT": 5000, "NAME_CONTRACT_TYPE": "Leasing"},
                                             {"SK_ID_CURR": 2, "AMT_CREDIT": 7000, "NAME_CONTRACT_TYPE": "Cash loans"}],
                       schema)
    assert rec.out_of_contract_columns({"application_train": df}, schema) == {
        "application_train.AMT_CREDIT": 2, "application_train.NAME_CONTRACT_TYPE": 1}
