"""Phase 8 serving core (ADR 0013): records -> features with the training functions (D134), the release bundle (D133),
the frozen policy as Phase 7 applied it (D132, D136), protected attributes kept out (D137), and a light import (D142).
No Kaggle data needed: mini-tables are generated, and the real configs are used where they matter."""
import json
import pickle
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from _require import require
from test_build import AVAIL, N, _table

from credit_risk.features import application, audit, bureau, installments, monthly, previous
from credit_risk.features.build import build_all
from credit_risk.serve import bundle as bd
from credit_risk.serve import records as rec
from credit_risk.serve.parity import _equal, chunks

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"


# ------------------------------------------------------------------------------------------------- mini interim data
def _mini_interim(tmp_path: Path) -> Path:
    rng = np.random.default_rng(3)
    avail = pd.read_csv(AVAIL)
    kinds = {r.column: ("text" if pd.isna(r.min) else "num") for r in avail.itertuples()}
    interim = tmp_path / "interim"
    interim.mkdir()
    need: dict = {}
    for src in [application.sources(AVAIL), application.bureau_sources(AVAIL), bureau.SOURCES, previous.SOURCES,
                installments.SOURCES, monthly.SOURCES, audit.SOURCES, {"application_train": ["TARGET"]}]:
        for t, cols in src.items():
            need.setdefault(t, set()).update(cols)
    for t, cols in need.items():
        n = N if t == "application_train" else 200
        df = _table(sorted(cols), kinds, n, rng)
        if t == "application_train":
            df["SK_ID_CURR"] = np.arange(N) + 100_000
            docs = [c for c in df.columns if c.startswith("FLAG_DOCUMENT_")]
            df[docs] = (df[docs] > 0.5).astype("float32")  # flags are 0 / 1, as in the data
        elif "SK_ID_CURR" in df:
            # Loans and bureau credits belong to one applicant, as in the data (checked by check_keys)
            for k in ("SK_ID_PREV", "SK_ID_BUREAU"):
                if k in df:
                    df[k] = (df.SK_ID_CURR * 10 + rng.integers(0, 3, len(df))).astype("int32")
            if t == "bureau":                              # every bureau credit is listed once, as in the data (D157)
                df["SK_ID_BUREAU"] = (df.SK_ID_CURR * 1000 + df.groupby("SK_ID_CURR").cumcount()).astype("int32")
            if "MONTHS_BALANCE" in df:
                df = df.drop_duplicates(["SK_ID_PREV", "MONTHS_BALANCE"])
            df = df[df.SK_ID_CURR != 100_000 + N - 1]      # the last applicant has no history and no bureau record
        df.to_parquet(interim / f"{t}.parquet")
    bu = pd.read_parquet(interim / "bureau.parquet")
    bb = pd.read_parquet(interim / "bureau_balance.parquet")
    bb["SK_ID_BUREAU"] = rng.choice(bu.SK_ID_BUREAU.unique(), len(bb)).astype("int32")
    bb.to_parquet(interim / "bureau_balance.parquet")
    return interim


def _schema(interim: Path) -> dict:
    """A data contract read off the mini-tables (types and levels), in the shape of configs/data_contract.json."""
    tables = {}
    for t in rec.TABLES:
        df = pd.read_parquet(interim / f"{t}.parquet")
        cols = {}
        for c in df.columns:
            s = df[c]
            if pd.api.types.is_numeric_dtype(s):
                cols[c] = {"type": "int" if c in rec.IDS else "float", "min": float(s.min()), "max": float(s.max())}
            else:
                cols[c] = {"type": "string", "levels": sorted(s.dropna().unique().tolist())}
        tables[t] = {"columns": cols}
    return rec.schema_from_contract({"tables": tables})


def test_features_from_records_equal_the_full_build(tmp_path):
    interim = _mini_interim(tmp_path)
    build_all(interim, tmp_path / "processed", AVAIL)
    full = pd.read_parquet(tmp_path / "processed" / "features_C.parquet")
    schema = _schema(interim)
    ids = full.index.to_numpy()
    T = rec.read_interim(interim, ids, schema)
    F = rec.build_features(T)
    assert list(F.columns) == list(full.columns) and list(F.index) == list(full.index)
    for c in full.columns:
        assert _equal(F[c], full[c]).all(), c
    for i in (ids[0], ids[-1]):                           # one request per applicant, the last with no history
        one = rec.build_features(rec.select(T, [i]))
        assert all(_equal(one[c], full.loc[[i], c]).all() for c in full.columns)
    assert full.loc[ids[-1], "BUR_NO_RECORD"] == 1
    shared = {**T, "POS_CASH_balance": T["POS_CASH_balance"].assign(SK_ID_PREV=np.int32(7))}
    with pytest.raises(ValueError, match="more than one applicant"):
        rec.build_features(shared)                        # a loan of two applicants: refused, not scored
    one = T["POS_CASH_balance"].iloc[:1]
    with pytest.raises(ValueError, match="same month"):
        rec.build_features({**T, "POS_CASH_balance": pd.concat([T["POS_CASH_balance"], one])})


def test_normalise_gives_training_types_from_json_like_rows():
    schema = {"bureau": {"key": "SK_ID_CURR", "columns": {
        "SK_ID_CURR": {"type": "int"}, "SK_ID_BUREAU": {"type": "int"}, "DAYS_CREDIT": {"type": "float"},
        "CREDIT_ACTIVE": {"type": "string", "levels": ["Active", "Closed"]}}}}
    rows = [{"SK_ID_CURR": 1, "SK_ID_BUREAU": 10, "DAYS_CREDIT": -5, "CREDIT_ACTIVE": "Active"},
            {"SK_ID_CURR": 1, "SK_ID_BUREAU": 11, "CREDIT_ACTIVE": None, "EXTRA": "ignored"}]
    df = rec.normalise("bureau", rows, schema)
    assert list(df.columns) == ["SK_ID_CURR", "SK_ID_BUREAU", "DAYS_CREDIT", "CREDIT_ACTIVE"]
    assert df.SK_ID_CURR.dtype == "int32" and df.DAYS_CREDIT.dtype == "float32"
    assert isinstance(df.CREDIT_ACTIVE.dtype, pd.CategoricalDtype) and df.CREDIT_ACTIVE.isna().tolist() == [False, True]
    assert np.isnan(df.DAYS_CREDIT[1])                    # a missing number stays missing: no imputation (D134)
    empty = rec.normalise("bureau", [], schema)
    assert len(empty) == 0 and list(empty.columns) == list(df.columns)
    with pytest.raises(ValueError):
        rec.normalise("bureau", [{"SK_ID_CURR": 1, "SK_ID_BUREAU": 2, "DAYS_CREDIT": "soon"}], schema)


def test_out_of_contract_values_are_counted_not_refused():
    schema = {"application_train": {"key": "SK_ID_CURR", "columns": {
        "SK_ID_CURR": {"type": "int"}, "AMT_CREDIT": {"type": "float", "min": 100.0, "max": 1000.0},
        "NAME_CONTRACT_TYPE": {"type": "string", "levels": ["Cash loans"]}}}}
    df = rec.normalise("application_train", [{"SK_ID_CURR": 1, "AMT_CREDIT": 500, "NAME_CONTRACT_TYPE": "Cash loans"},
                                             {"SK_ID_CURR": 2, "AMT_CREDIT": 5000, "NAME_CONTRACT_TYPE": "Leasing"}],
                       schema)
    assert rec.out_of_contract("application_train", df, schema).out_of_contract.tolist() == [0, 2]


def test_protected_attributes_cannot_reach_the_features():
    """D137 (extends D23, D112): age and gender are not among the columns a request is read for."""
    cols = set(rec.TABLES[rec.APPLICATION][1])
    assert not cols & {"CODE_GENDER", "DAYS_BIRTH", "TARGET"}
    schema = rec.schema_from_contract(json.loads((CONFIGS / "data_contract.json").read_text()))
    row = {c: None for c in schema[rec.APPLICATION]["columns"]} | {"SK_ID_CURR": 1, "CODE_GENDER": "F",
                                                                     "DAYS_BIRTH": -9000}
    assert not {"CODE_GENDER", "DAYS_BIRTH"} & set(rec.normalise(rec.APPLICATION, [row], schema).columns)


def test_serving_modules_import_neither_sklearn_nor_training_code():
    code = ("import sys, credit_risk.serve.scorer, credit_risk.serve.bundle, credit_risk.serve.records; "
            "bad = [m for m in sys.modules if m.split('.')[0] in ('sklearn', 'lightgbm', 'xgboost', 'optuna', 'mlflow')"
            " or m.startswith('credit_risk.models')]; print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


def test_cat_frame_matches_training():
    from credit_risk.models.boost import cat_frame as train_cat_frame
    from credit_risk.serve.scorer import cat_frame
    X = pd.DataFrame({"A": pd.Categorical(["x", None, "y"]), "B": [1.0, np.nan, 2.0]})
    pd.testing.assert_frame_equal(cat_frame(X, ["A"]), train_cat_frame(X, ["A"]))


def test_policy_fingerprint_matches_phase7_and_the_pinned_policy():
    from credit_risk.policy.final import fingerprint
    pol = yaml.safe_load((CONFIGS / "phase7.yaml").read_text())["frozen_policy"]
    body = {k: v for k, v in pol.items() if k != "fingerprint"}
    assert bd.policy_fingerprint(body) == fingerprint(body) == pol["fingerprint"] == bd.FROZEN_POLICY
    bd.check_policy(pol)
    with pytest.raises(ValueError, match="edited"):
        bd.check_policy({**pol, "cutoff": 0.2})


def test_parity_equality_and_chunks():
    a = pd.Series([1.0, np.nan, 3.0], dtype="float32")
    assert _equal(a, a.copy()).all() and not _equal(a, pd.Series([1.0, np.nan, 3.5])).all()
    c = pd.Series(pd.Categorical(["x", None]))
    assert _equal(c, pd.Series(pd.Categorical(["x", None], categories=["y", "x"]))).all()
    split = pd.DataFrame({"fold": ["train"] * 5 + ["valid"] * 3 + ["test"] * 4}, index=range(12))
    plan = chunks(split, 2)
    assert plan[0][0] == "valid" and not set(np.concatenate([i for _, i in plan])) & set(range(8, 12))


# ------------------------------------------------------------------------------------------- bundle and decisions
def _tiny_bundle(tmp_path: Path, expect_real: bool = False):
    """A bundle around a tiny CatBoost model on two features, with a policy that is NOT the frozen one."""
    cb = require("catboost")
    from credit_risk.models.boost import BoostModel
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"AMT_CREDIT": rng.uniform(1e4, 1e6, 300), "NAME_CONTRACT_TYPE":
                      rng.choice(["Cash loans", "Revolving loans"], 300)})
    y = (rng.random(300) < 0.2).astype(int)
    m = cb.CatBoostClassifier(iterations=20, depth=2, verbose=False, random_seed=42, allow_writing_files=False)
    m.fit(X, y, cat_features=["NAME_CONTRACT_TYPE"])
    model_file = tmp_path / "cat_C.pkl"
    bm = BoostModel("catboost", list(X.columns), {}, 20, 42, 20, pickle.dumps(m), 20)
    model_file.write_bytes(pickle.dumps({"id": "cat_C", "model": bm}))
    real = yaml.safe_load((CONFIGS / "phase7.yaml").read_text())
    body = {k: v for k, v in real["frozen_policy"].items() if k != "fingerprint"} | {"cutoff": 0.25}
    p7 = tmp_path / "phase7.yaml"
    p7.write_text(yaml.safe_dump({"frozen_policy": {**body, "fingerprint": bd.policy_fingerprint(body)}}))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"blocks": {"application": {"features": list(X.columns)}}}))
    reasons = tmp_path / "reasons.yaml"
    reasons.write_text(yaml.safe_dump({"groups": {"loan_size": {"reason": "Loan amount", "features": ["AMT_CREDIT"]},
                                                  "product": {"reason": "Type of credit applied for",
                                                              "features": ["NAME_CONTRACT_TYPE"]}}}))
    out = tmp_path / "bundle"
    bd.export(out, model_file, p7, reasons, manifest, CONFIGS / "data_contract.json", expect=None)
    return out, X, m


def test_bundle_exports_verifies_and_refuses_tampering(tmp_path):
    out, X, m = _tiny_bundle(tmp_path)
    b = bd.load(out, expect=None)
    assert b.version.startswith("cat_C-s42/policy-") and b.categorical == ["NAME_CONTRACT_TYPE"]
    np.testing.assert_array_equal(b.model.predict_proba(X)[:, 1], m.predict_proba(X)[:, 1])
    with pytest.raises(ValueError, match="frozen policy"):
        bd.load(out)                                       # not the policy Phase 7 tested (D132)
    again = bd.export(tmp_path / "again", tmp_path / "cat_C.pkl", tmp_path / "phase7.yaml", tmp_path / "reasons.yaml",
                      tmp_path / "manifest.json", CONFIGS / "data_contract.json", expect=None)
    assert again["bundle_id"] == b.bundle_id               # the same artefacts give the same id
    pol = json.loads((out / "policy.json").read_text())
    (out / "policy.json").write_text(json.dumps({**pol, "cutoff": 0.3}))
    with pytest.raises(ValueError, match="hash"):
        bd.load(out, expect=None)


class _FakeBundle:
    """What Scorer.decide needs: the real frozen policy and reason groups, no model."""
    def __init__(self):
        self.policy = yaml.safe_load((CONFIGS / "phase7.yaml").read_text())["frozen_policy"]
        self.reason_cfg = yaml.safe_load((CONFIGS / "reason_codes.yaml").read_text())
        man = json.loads((CONFIGS / "feature_manifest.json").read_text())
        self.blocks = {b: v["features"] for b, v in man["blocks"].items()}
        self.features = [f for b in man["stages"]["C"]["blocks"] for f in self.blocks[b]]
        self.version = "test"


def test_decisions_equal_phase7_apply_frozen():
    """D132: the served policy is Phase 7's `apply_frozen`, applicant by applicant, with its D53 flags."""
    from credit_risk.evaluate import reasons as rc
    from credit_risk.policy.confirm import apply_frozen
    from credit_risk.policy.data import PolicyData
    from credit_risk.serve.scorer import Scorer
    b = _FakeBundle()
    s = Scorer(b)
    rng = np.random.default_rng(1)
    n = 4000
    F = pd.DataFrame(rng.random((n, len(b.features))), columns=b.features)
    F.loc[rng.random(n) < 0.3, "EXT_SOURCE_3"] = np.nan
    shap = pd.DataFrame(rng.normal(0, 0.3, (n, len(b.features))), columns=b.features).assign(expected_value=-2.4)
    p = rng.beta(1.2, 9, n)
    amount = rng.uniform(5e4, 1.5e6, n)
    out = s.decide(p, shap, F, amount)
    _, flagged = rc.decline_reasons(rc.group_matrix(shap, F, s.groups), s.groups, k=4)
    z = np.zeros(n)
    d = PolicyData("valid", np.arange(n), p, z.astype(int), amount, z, z.astype(bool), z, z, z, flagged=flagged)
    ref = apply_frozen(d, s.economics, b.policy)
    np.testing.assert_array_equal(out["code"].to_numpy(), ref["code"])
    assert set(out.decision) == {"approve", "review", "decline"}
    assert (out.loc[out.decision == "approve", "reasons"].map(len) == 0).all()
    assert (out.loc[out.decision != "approve", "reasons"].map(len) > 0).all()
    hidden = {g for g, shown in s.groups.shown.items() if not shown}
    assert not any(set(g) & hidden for g in out.reason_groups)
    forced = out.route == "missing_bureau_history"
    assert forced.any() and (out.loc[forced, "decision"] == "review").all() and out.loc[forced, "flagged"].all()
    assert (out.loc[out.route == "above_cutoff", "pd"] >= b.policy["cutoff"]).all()


def test_a_reasonless_decline_is_flagged_not_changed():
    """D159: risk that comes only from hidden groups gives a decline with no shown reason: flagged, never silent, and
    the decision is Phase 7's (D132)."""
    from credit_risk.serve.scorer import Scorer
    b = _FakeBundle()
    s = Scorer(b)
    hidden = [f for f in b.features if s.groups.of(f) == "household"]
    F = pd.DataFrame(np.ones((2, len(b.features))), columns=b.features)
    shap = pd.DataFrame(-0.1 * np.ones((2, len(b.features))), columns=b.features).assign(expected_value=-2.4)
    shap.loc[:, hidden] = 2.0                                  # the risk is all in a hidden (never cited) group
    out = s.decide(np.array([0.30, 0.02]), shap, F, np.array([1e5, 1e5]))
    assert list(out.decision) == ["decline", "approve"]
    assert out.reasons.iloc[0] == [] and list(out.no_shown_reason) == [True, False]


def test_records_refuse_values_the_trained_types_cannot_hold():
    """D157 on the batch path: IDs beyond int32 and numbers beyond float32 are refused, not wrapped or made infinite;
    a bureau credit listed twice is refused by the key checks."""
    schema = {"bureau": {"key": "SK_ID_CURR", "columns": {"SK_ID_CURR": {"type": "int"}, "SK_ID_BUREAU": {"type": "int"},
                                                          "AMT_CREDIT_SUM": {"type": "float"}}}}
    ok = [{"SK_ID_CURR": 1, "SK_ID_BUREAU": 5, "AMT_CREDIT_SUM": 1.0}]
    assert rec.normalise("bureau", ok, schema).SK_ID_BUREAU.tolist() == [5]
    with pytest.raises(ValueError, match="D157"):
        rec.normalise("bureau", [{**ok[0], "SK_ID_BUREAU": 2**32 + 5}], schema)
    with pytest.raises(ValueError, match="D157"):
        rec.normalise("bureau", [{**ok[0], "AMT_CREDIT_SUM": 1e300}], schema)
    tables = {t: pd.DataFrame(columns=["SK_ID_CURR", "SK_ID_BUREAU", "SK_ID_PREV", "MONTHS_BALANCE"]) for t in rec.TABLES}
    tables[rec.APPLICATION] = pd.DataFrame({"SK_ID_CURR": [1]})
    tables["bureau"] = pd.DataFrame({"SK_ID_CURR": [1, 1], "SK_ID_BUREAU": [5, 5]})
    with pytest.raises(ValueError, match="listed twice"):
        rec.check_keys(tables)


def test_bundle_refuses_feature_columns_that_changed_since_export(tmp_path, monkeypatch):
    """The application columns come from the leakage table, read once at import; a bundle whose schema was exported
    with other columns is refused, so a changed table cannot change the served features silently."""
    out, _, _ = _tiny_bundle(tmp_path)
    bd.load(out, expect=None)
    key, cols = rec.TABLES[rec.APPLICATION]
    monkeypatch.setitem(rec.TABLES, rec.APPLICATION, (key, cols[:-1]))
    with pytest.raises(ValueError, match="differ from the bundle"):
        bd.load(out, expect=None)


def test_pandas_float32_groupby_does_not_depend_on_row_layout():
    """D168: serving builds one applicant's features; training built all of them together. They match bit for bit only
    if a float32 groupby sum or mean gives the same answer whatever other rows are present and however they are
    ordered. pandas 2.x does; pandas 3.1 does not (1 float32 ulp, and float64 means on one path), hence pandas<3."""
    rng = np.random.default_rng(0)
    one = pd.DataFrame({"k": [1] * 7, "v": (rng.random(7) * 3).astype("float32")})
    two = pd.concat([one, pd.DataFrame({"k": [2] * 5, "v": rng.random(5).astype("float32")})])
    for df in (two, two.sample(frac=1, random_state=1)):
        for how in ("sum", "mean"):
            a, b = getattr(one.groupby("k").v, how)(), getattr(df.groupby("k").v, how)()
            assert a.dtype == b.dtype == np.float32 and a.loc[1] == b.loc[1], (how, pd.__version__)
