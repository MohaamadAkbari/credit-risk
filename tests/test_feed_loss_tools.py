"""Phase 10, step 3 (ADR 0015, D283): the feed check (F1, F2) and `redecide`, on hand-built logs and a synthetic bundle.
No Kaggle data needed."""
import json

import pandas as pd
import pytest
from _require import require
from test_api import KEY
from test_serve import CONFIGS, _mini_interim, _tiny_bundle

from credit_risk.monitor import feedcheck as fc
from credit_risk.serve import records as rec
from credit_risk.serve import schema as sc


def _flags(rows):
    """rows: (week, BUR_NO_RECORD) per decision, in a replay log's request-id form."""
    return pd.DataFrame({"request_id": [f"p9/t/{w:03d}/{i:06d}" for i, (w, _) in enumerate(rows)],
                         "created_utc": "2026-12-14T10:00:00.000+00:00", "applicant_id": range(len(rows)),
                         "bur_no_record": [b for _, b in rows]}, index=[f"d{i}" for i in range(len(rows))])


def test_shortfall_confirms_only_records_that_went_missing():
    d = _flags([(1, 0), (1, 0), (1, 1), (2, 0), (2, 1), (2, 1)])
    up = pd.DataFrame({"window": [1, 2], "applications_with_bureau_records": [2, 3]})   # week 2: two arrived thin
    sf = fc.shortfall(d, up, "replay")
    assert sf["shortfall"].tolist() == [0, 2] and sf["confirmed_loss"].tolist() == [False, True]
    up_live = pd.DataFrame({"window": ["2026-12-14"], "applications_with_bureau_records": [3]})
    live = fc.shortfall(d.assign(request_id="live"), up_live, "live")
    assert live.loc["2026-12-14", "shortfall"] == 0                  # live windows are UTC days


def test_share_alerts_only_above_the_limit():
    d = _flags([(1, 0)] * 8 + [(1, 1)] * 2 + [(2, 0)] * 7 + [(2, 1)] * 3)
    sh = fc.share_by_week(d, "replay")
    assert sh["share"].tolist() == [0.2, 0.3]
    assert fc.share_alerts(sh, 0.25) == [2] and fc.share_alerts(sh, 0.3) == []


def test_the_simulated_upstream_counts_planned_applicants_with_records(tmp_path):
    plan = {"001": [{"request_id": "p9/t/001/000000", "ids": [1, 2]}, {"request_id": "p9/t/001/000001", "ids": [3]}],
            "002": [{"request_id": "p9/t/002/000000", "ids": [1, 1, 3]}]}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    status = pd.Series({1: True, 2: False, 3: True})
    up = fc.simulated_upstream(tmp_path, status)
    assert up.to_dict("list") == {"window": [1, 2], "applications_with_bureau_records": [2, 3]}
    with pytest.raises(SystemExit, match="not in"):
        fc.simulated_upstream(tmp_path, status.drop(3))


def test_the_config_is_half_a_s_share_plus_five_points(tmp_path, monkeypatch):
    monkeypatch.setattr(fc, "reference_share", lambda log=None: (1000, 150))
    cfg = fc.make_config()
    assert (cfg["half_a_share"], cfg["margin"], cfg["limit"]) == (0.15, 0.05, 0.2)


def test_redecide_gives_the_full_record_decision_and_changes_nothing_logged(tmp_path):
    """Applicants scored without their bureau records, then re-decided with them, get exactly what the service gives
    with the full records; the log is not changed."""
    require("catboost")
    from fastapi.testclient import TestClient

    from credit_risk.serve import bundle as bd
    from credit_risk.serve import redecide as rd
    from credit_risk.serve.api import create_app
    from credit_risk.serve.scorer import Scorer
    interim = _mini_interim(tmp_path)
    out, _, _ = _tiny_bundle(tmp_path)
    settings = {"bundle": str(out), "limits": str(CONFIGS / "serving_limits.json"),
                "decision_log": str(tmp_path / "log.sqlite"), "api_key_env": "UNUSED",
                "max_applicants_per_request": 100, "max_body_bytes": 10_000_000, "threads_per_worker": 1,
                "audit": {"genders": ["F", "M"], "age_bands": ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]}}
    app = create_app(settings, api_key=KEY, expect_policy=None)
    client = TestClient(app, headers={"X-API-Key": KEY})
    scorer = Scorer(bd.load(out, expect=None))
    T = rec.read_interim(interim, _ids(interim), scorer.bundle.schema)
    apps = sc.from_tables(T)
    with_bureau = [a for a in apps if a.get("bureau")]
    assert with_bureau, "the mini tables need applicants with bureau records"
    lost = [{k: v for k, v in a.items() if k not in ("bureau", "bureau_balance")} for a in with_bureau]
    thin = client.post("/score", json={"request_id": "lost", "applicants": lost}).json()["decisions"]
    full = client.post("/score", json={"request_id": "full", "applicants": with_bureau}).json()["decisions"]
    before = app.state.log.count()
    ids = [d["decision_id"] for d in thin]
    new, meta = rd.redecide(app.state.log.path, ids, interim, scorer=scorer)
    assert app.state.log.count() == before                          # nothing written to the log
    assert new["new_decision"].tolist() == [d["decision"] for d in full]
    assert new["new_route"].tolist() == [d["route"] for d in full]
    assert new["new_pd"].tolist() == pytest.approx([d["pd"] for d in full], abs=1e-12)
    assert new["old_decision"].tolist() == [d["decision"] for d in thin]
    assert meta["decisions"] == len(ids) and meta["changed"] == int(new["changed"].sum())
    with pytest.raises(SystemExit, match="not in"):
        rd.logged(app.state.log.path, ["no-such-id"])
    (tmp_path / "ids.txt").write_text("\n".join(ids) + "\n")
    assert rd.read_ids(tmp_path / "ids.txt") == ids


def _ids(interim):
    return pd.read_parquet(interim / "application_train.parquet", columns=["SK_ID_CURR"]).SK_ID_CURR.tolist()
