"""Phase 9, step 2 (ADR 0014): the halves, the log reader and the profile's building blocks. No Kaggle data needed:
the log tests use the synthetic bundle of tests/test_serve.py."""
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from _require import require
from test_serve import CONFIGS, _tiny_bundle

from credit_risk.monitor import log as mlog
from credit_risk.monitor import profile as pf
from credit_risk.monitor.halves import make_halves, manifest


# ------------------------------------------------------------------------------------------------------- halves
def _labels(n_people=400, seed=0):
    rng = np.random.default_rng(seed)
    rows, sid = [], 100000
    for p in range(n_people):
        for _ in range(2 if p % 10 == 0 else 1):        # every tenth person applied twice
            rows.append({"SK_ID_CURR": sid, "TARGET": int(rng.random() < 0.1), "CODE_GENDER": "F" if p % 2 else "M",
                         "DAYS_BIRTH": -10000 - p, "DAYS_ID_PUBLISH": -100 - p, "DAYS_REGISTRATION": -50.0 - p})
            sid += 1
    return pd.DataFrame(rows)


def test_halves_keep_each_person_whole_and_do_not_depend_on_row_order():
    lab = _labels()
    h = make_halves(lab)
    person = lab.set_index("SK_ID_CURR")[["CODE_GENDER", "DAYS_BIRTH", "DAYS_ID_PUBLISH", "DAYS_REGISTRATION"]]
    j = h.set_index("SK_ID_CURR").join(person)
    assert j.groupby(["DAYS_BIRTH"])["half"].nunique().max() == 1          # a person never straddles the halves
    assert set(h.half) == {"A", "B"} and abs((h.half == "A").mean() - 0.5) < 0.05
    shuffled = make_halves(lab.sample(frac=1, random_state=3))
    assert h.equals(shuffled)
    m = manifest(h)
    assert m["halves"]["A"]["rows"] + m["halves"]["B"]["rows"] == len(lab)
    assert len(m["halves"]["A"]["sha256_ids"]) == 64


# -------------------------------------------------------------------------------------------------------- reader
KEY = "test-key"


def _settings(tmp_path, out):
    return {"bundle": str(out), "limits": str(CONFIGS / "serving_limits.json"),
            "decision_log": str(tmp_path / "log.sqlite"), "api_key_env": "UNUSED", "max_applicants_per_request": 100,
            "max_body_bytes": 10_000_000, "threads_per_worker": 1,
            "audit": {"genders": ["F", "M"], "age_bands": ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]}}


def _applicant(sid, **app):
    return {"application": {"SK_ID_CURR": sid, "AMT_CREDIT": 450000.0 + sid, "NAME_CONTRACT_TYPE": "Cash loans",
                            "AMT_ANNUITY": 24000.0, "EXT_SOURCE_2": 0.1 * (sid % 9) + 0.05, **app},
            "bureau": [{"SK_ID_BUREAU": 10 * sid, "CREDIT_ACTIVE": "Active", "DAYS_CREDIT": -400.0,
                        "AMT_CREDIT_SUM": 90000.0, "DAYS_CREDIT_UPDATE": -10.0}],
            "bureau_balance": [{"SK_ID_BUREAU": 10 * sid, "MONTHS_BALANCE": -1.0, "STATUS": "0"}],
            "audit": {"gender": "F" if sid % 2 else "M", "age_band": "25-34"}}


def test_sqlite_and_json_lines_read_identically(tmp_path, monkeypatch, capfd):
    """D179: the two forms of one log give the same Log, so every monitor gives the same result on either."""
    require("catboost")
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    from credit_risk.serve.decision_log import json_line, now_utc
    out, _, _ = _tiny_bundle(tmp_path)
    monkeypatch.setenv("CREDIT_RISK_JSON_LOG", "1")
    app = create_app(_settings(tmp_path, out), api_key=KEY, expect_policy=None)
    c = TestClient(app, headers={"X-API-Key": KEY})
    capfd.readouterr()
    for w, ids in ((1, [1, 2, 3]), (2, [4, 5])):
        r = c.post("/score", json={"request_id": f"p9/test/{w:03d}/000000",
                                   "applicants": [_applicant(i, NAME_INCOME_TYPE="Working") for i in ids]})
        assert r.status_code == 200
    lines = [ln for ln in capfd.readouterr().out.splitlines() if ln.startswith("{")]
    first = json.loads(lines[0])["decision_id"]
    rv = {"decision_id": first, "outcome": "decline", "reviewer": "u1", "created_utc": now_utc()}
    con = sqlite3.connect(tmp_path / "log.sqlite")                 # a review row, as the review endpoint writes one
    con.execute("INSERT INTO reviews VALUES (?, ?, ?, ?)", tuple(rv.values()))
    con.commit()
    con.close()
    lines.append(json_line("review", {**rv, "model_version": json.loads(lines[0])["model_version"]}))
    (tmp_path / "log.jsonl").write_text("not json: a uvicorn line\n" + "\n".join(lines) + "\n")
    spec = mlog.feature_spec(features_json=out / "features.json")       # the tiny model reads 2 of the 158 logged
    a = mlog.read(tmp_path / "log.sqlite", spec)
    b = mlog.read(tmp_path / "log.jsonl", spec)
    assert mlog.same(a, b) == []
    assert len(a.decisions) == 5 and len(a.reviews) == 1 and a.features.shape[1] == 158
    text = [f for f in spec[0] if a.features[f].dtype == object]
    assert "NAME_INCOME_TYPE" in text and all(a.features[f].dtype == np.float32 for f in spec[0] if f not in text)
    assert a.features.loc[first, "NAME_INCOME_TYPE"] == "Working"
    assert list(mlog.weeks(a.decisions, "replay").sort_values()) == [1, 1, 1, 2, 2]


SPEC = (["X", "C"], ["C"])


def _row(did, version="v1", **kw):
    return {"decision_id": did, "request_id": "p9/s/001/000000", "created_utc": "2026-12-09T10:00:00.000+00:00",
            "model_version": version, "applicant_id": 1, "request_sha256": "h", "pd": 0.1, "decision": "approve",
            "route": "below_cutoff", "reason_groups": [], "amount": 1e5, "gender": "F", "age_band": "25-34",
            "out_of_contract": 0, "features": {"X": 0.1, "C": "a"}, "group_contributions": {"g": 0.1234567891},
            "server_ms": 5.0, "no_shown_reason": 0, **kw}


def test_reader_refuses_a_mixed_log_and_unknown_reviews(tmp_path):
    from credit_risk.serve.decision_log import DecisionLog
    log = DecisionLog(tmp_path / "mixed.sqlite")
    log.record([_row("a"), _row("b", version="v2")])
    with pytest.raises(ValueError, match="mixes model versions"):
        mlog.read(tmp_path / "mixed.sqlite", SPEC)
    one = DecisionLog(tmp_path / "one.sqlite")
    one.record([_row("a")])
    L = mlog.read(tmp_path / "one.sqlite", SPEC)
    assert L.contributions.loc["a", "g"] == 0.123457                    # the JSON lines' precision (D165)
    with pytest.raises(ValueError, match="written by v1"):
        mlog.read(tmp_path / "one.sqlite", SPEC, expect_version="v9")
    (tmp_path / "orphan.jsonl").write_text(json.dumps({"type": "review", "decision_id": "zz", "outcome": "approve",
                                                       "reviewer": "u", "created_utc": "t"}) + "\n")
    with pytest.raises(ValueError, match="not in the log"):
        mlog.read(tmp_path / "orphan.jsonl", SPEC)


def test_a_closed_log_is_read_immutably_and_a_log_with_rows_in_its_wal_is_refused(tmp_path):
    """Item 50 (docs/44): the stored runs are read with SQLite's immutable=1, which writes nothing (no -shm, no -wal)
    and ignores the WAL, so a log whose WAL still holds rows must be refused, not read without them."""
    from credit_risk.serve.decision_log import DecisionLog
    path = tmp_path / "closed.sqlite"
    DecisionLog(path).record([_row("a"), _row("b")])
    for side in ("-wal", "-shm"):
        Path(f"{path}{side}").unlink(missing_ok=True)
    before = path.read_bytes()
    a = mlog.read(path, SPEC, immutable=True)
    b = mlog.read(path, SPEC)
    pd.testing.assert_frame_equal(a.decisions, b.decisions)
    pd.testing.assert_frame_equal(a.contributions, b.contributions)
    for side in ("-wal", "-shm"):
        Path(f"{path}{side}").unlink(missing_ok=True)
    mlog.read(path, SPEC, immutable=True)
    assert path.read_bytes() == before
    assert not Path(f"{path}-wal").exists() and not Path(f"{path}-shm").exists()

    live = sqlite3.connect(path)                       # a writer that has not checkpointed: rows only in the WAL
    try:
        live.execute("PRAGMA wal_autocheckpoint=0")
        row = _row("c")
        cols = list(row)
        vals = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in row.values()]
        live.execute(f"INSERT INTO decisions ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
        live.commit()
        assert Path(f"{path}-wal").stat().st_size > 0
        with pytest.raises(ValueError, match="rows in its WAL"):
            mlog.read(path, SPEC, immutable=True)
        assert len(mlog.read(path, SPEC).decisions) == 3                # the live reader sees the WAL's row
    finally:
        live.close()


def test_replay_and_live_weeks():
    d = pd.DataFrame({"request_id": ["p9/S0/003/000001", "p9/S0/012/000002"],
                      "created_utc": ["2026-12-09T23:59:00.000+00:00", "2026-12-14T00:00:00.000+00:00"]},
                     index=["a", "b"])
    assert mlog.replay_weeks(d).to_dict("list") == {"scenario": ["S0", "S0"], "week": [3, 12]}
    assert mlog.weeks(d, "live").tolist() == ["2026-12-07", "2026-12-14"]       # Mondays (UTC)
    with pytest.raises(ValueError, match="replay request id"):
        mlog.replay_weeks(d.assign(request_id=["api-check", "p9/S0/001/0"]))
    with pytest.raises(ValueError, match="mode"):
        mlog.weeks(d, "daily")


# ------------------------------------------------------------------------------------------------------- profile
def test_numeric_bins_are_observed_deciles_with_a_missing_bin():
    x = pd.Series(np.arange(1, 101, dtype="float32"))
    edges = pf.numeric_edges(x)
    assert edges == [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0]   # observed values, no interpolation
    spec = {"kind": "numeric", "edges": edges}
    b = pf.assign(pd.Series([10.0, 10.5, 90.0, 95.0, np.nan, -5.0]), spec)
    assert b.tolist() == [0, 1, 8, 9, 10, 0]                                   # (-inf, 10], (10, 20], ..., missing last
    assert pf.numeric_edges(pd.Series([0.0, 1.0] * 50)) == [0.0, 1.0]           # a flag: two bins and missing
    p = pf.proportions(pf.assign(x, spec), pf.n_bins(spec))
    assert abs(sum(p) - 1) < 1e-9 and p[-1] == 0


def test_categorical_bins_keep_levels_above_one_percent():
    x = pd.Series(["a"] * 60 + ["b"] * 39 + ["rare"] + [None] * 0, dtype="category")
    spec = {"kind": "categorical", "levels": pf.categorical_levels(x)}
    assert spec["levels"] == ["a", "b", "rare"]                                # 1 of 100 is exactly 1%: kept
    x2 = pd.Series(["a"] * 199 + ["rare"])
    spec2 = {"kind": "categorical", "levels": pf.categorical_levels(x2)}
    assert spec2["levels"] == ["a"]
    b = pf.assign(pd.Series(["a", "rare", "unseen", None, np.nan]), spec2)
    assert b.tolist() == [0, 1, 1, 2, 2]                                       # level, other, other, missing, missing


def test_fairness_measures_and_their_estimator():
    d = pd.DataFrame({"decision": ["approve", "decline", "review", "decline"], "pd": [0.1, 0.5, 0.2, 0.3],
                      "gender": ["F", "F", "M", "M"], "age_band": ["<25", "<25", "65+", "65+"]},
                     index=list("abcd"))
    target = pd.Series([0, 1, 0, 0], index=list("abcd"))
    f = pf.fairness(d, target)
    assert f["gender"]["plain"]["rates"] == {"F": 0.5, "M": 0.5}
    assert f["gender"]["estimated"]["rates"]["F"] == pf.r(0.9 / (0.9 + 0.5))   # weights 1 - PD
    assert f["gender"]["true"]["rates"] == {"F": 1.0, "M": 0.5}                 # among repayers only
    assert f["gender"]["true"]["ratio"] == 0.5 and f["gender"]["true"]["lowest"] == "M"


def test_review_calibration_per_route():
    d = pd.DataFrame({"decision": ["review"] * 4 + ["approve"], "route": ["band"] * 3 + ["missing_bureau_history",
                                                                                         "below_cutoff"],
                      "pd": [0.2, 0.2, 0.1, 0.5, 0.01]}, index=list("abcde"))
    target = pd.Series([1, 0, 0, 1, 1], index=list("abcde"))
    c = pf.review_calibration(d, target)
    assert c["band"] == {"files": 3, "observed_defaults": 1, "sum_pd": 0.5, "c": 2.0}
    assert set(c) == {"band", "missing_bureau_history"}


def test_profile_numbers_are_machine_independent_text():
    assert pf.r(0.1 + 0.2) == 0.3 and pf.r(1 / 3) == 0.3333333333
    assert pf.diff_text(0.0) == pf.diff_text(1.1e-16) == "below 1e-15"      # VM and Mac write the same line
    assert pf.diff_text(3e-13) == "3.0e-13"


# ----------------------------------------------------------------------------------------------------- separation
def test_monitoring_is_never_in_the_service_or_its_image():
    """D176: monitoring reads the log and changes nothing that decides. The service never imports it, and the image's
    build context leaves it out, so adding it cannot change the image."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    served = [*(root / "src/credit_risk/serve").glob("*.py"), *(root / "app").rglob("*.py")]   # service and page
    for f in served:
        assert not re.search(r"^\s*(from|import)\s+credit_risk\.monitor", f.read_text(), re.M), f.name
    for m in ("replay", "scenarios", "client", "selfcheck", "thresholds_v2"):  # steps 5-6c sit in the package
        assert (root / "src/credit_risk/monitor" / f"{m}.py").exists()        # the image leaves out (D197)
    assert "monitor" not in (root / "Dockerfile").read_text()
    lines = [ln.strip() for ln in (root / ".dockerignore").read_text().splitlines()]
    assert "!src/credit_risk" in lines and "src/credit_risk/monitor" in lines
    assert lines.index("src/credit_risk/monitor") > lines.index("!src/credit_risk")    # the later line wins
