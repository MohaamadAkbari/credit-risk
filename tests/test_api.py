"""Phase 8 step 2: the scoring service (ADR 0013; D136-D138 amended by D147-D151). A synthetic bundle (a tiny CatBoost
model, the real input schema and size limits); no Kaggle data needed."""
import json

import pandas as pd
import pytest
from _require import require
from test_serve import CONFIGS, _FakeBundle, _tiny_bundle

from credit_risk.serve import records as rec
from credit_risk.serve import schema as sc

KEY = "test-key"


@pytest.fixture()
def service(tmp_path):
    require("catboost")
    testclient = pytest.importorskip("fastapi.testclient")
    from credit_risk.serve.api import create_app
    out, _, _ = _tiny_bundle(tmp_path)
    settings = {"bundle": str(out), "limits": str(CONFIGS / "serving_limits.json"),
                "decision_log": str(tmp_path / "log.sqlite"), "api_key_env": "UNUSED_IN_TESTS",
                "max_applicants_per_request": 100, "max_body_bytes": 10_000_000, "threads_per_worker": 1,
                "audit": {"genders": ["F", "M"], "age_bands": ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]}}
    app = create_app(settings, api_key=KEY, expect_policy=None)
    client = testclient.TestClient(app, headers={"X-API-Key": KEY})
    return client, app, settings


def applicant(sid=1, **app):
    return {"application": {"SK_ID_CURR": sid, "AMT_CREDIT": 450000.0, "NAME_CONTRACT_TYPE": "Cash loans",
                            "AMT_ANNUITY": 24000.0, "EXT_SOURCE_2": 0.4, **app},
            "bureau": [{"SK_ID_BUREAU": 10 * sid, "CREDIT_ACTIVE": "Active", "DAYS_CREDIT": -400.0,
                        "AMT_CREDIT_SUM": 90000.0, "DAYS_CREDIT_UPDATE": -10.0}],
            "bureau_balance": [{"SK_ID_BUREAU": 10 * sid, "MONTHS_BALANCE": -1.0, "STATUS": "0"}],
            "POS_CASH_balance": [{"SK_ID_PREV": 100 * sid, "MONTHS_BALANCE": -2.0, "SK_DPD": 0.0}],
            "audit": {"gender": "F", "age_band": "25-34"}}


def test_key_is_required_except_for_health(service, tmp_path):
    client, _, settings = service
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    bare = TestClient(client.app)
    assert bare.get("/health").status_code == 200
    assert bare.post("/score", json={"applicants": [applicant()]}).status_code == 401
    assert bare.get("/version", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/version").json()["model_version"].startswith("cat_C-s42/policy-")
    with pytest.raises(SystemExit, match="no API key"):
        create_app(settings, expect_policy=None)                  # the named variable is not set


def test_score_returns_decisions_and_logs_inputs_not_records(service):
    client, app, _ = service
    obj = applicant()
    r = client.post("/score", json={"request_id": "r-1", "applicants": [obj, applicant(2)]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["request_id"] == "r-1" and body["model_version"] == app.state.scorer.version
    d = body["decisions"][0]
    assert d["applicant_id"] == 1 and d["decision"] in ("approve", "review", "decline") and 0 < d["pd"] < 1
    assert (d["notice_reasons"] == []) == (d["decision"] != "decline")           # D151
    assert (d["risk_factors"] == []) == (d["decision"] != "review")
    assert d["no_shown_reason"] is False                                         # D159
    row = app.state.log.get(d["decision_id"])
    assert row["request_sha256"] == sc.canonical_hash(obj)                       # D138: a hash, not the request
    assert len(row["features"]) == 158 and "BUR_COUNT" in row["features"]       # D147: the model's inputs
    assert row["features"]["BUR_COUNT"] == 1.0 and row["group_contributions"]
    assert (row["gender"], row["age_band"]) == ("F", "25-34")                    # D137: logged apart
    assert not {"application", "bureau", "CODE_GENDER", "DAYS_BIRTH"} & set(row) and "DAYS_BIRTH" not in row["features"]
    assert app.state.log.count() == {"decisions": 2, "reviews": 0, "rejected": 0}


def test_audit_block_changes_nothing(service):
    """D137: age band and gender are logged, never scored."""
    client, _, _ = service
    a, b = applicant(), applicant()
    b["audit"] = {"gender": "M", "age_band": "65+"}
    c = applicant()
    c.pop("audit")
    out = [client.post("/score", json={"applicants": [x]}).json()["decisions"][0] for x in (a, b, c)]
    keep = ("pd", "decision", "route", "notice_reasons", "risk_factors")
    assert all({k: o[k] for k in keep} == {k: out[0][k] for k in keep} for o in out)


@pytest.mark.parametrize("edit, loc", [
    (lambda o: o["application"].update(FLAG_OWN_CAR=True), "applicants[0].application.FLAG_OWN_CAR"),
    (lambda o: o["application"].update(NAME_CONTRACT_TYPE=1.0), "applicants[0].application.NAME_CONTRACT_TYPE"),
    (lambda o: o["application"].update(AMT_INCOME_TOTAL="high"), "applicants[0].application.AMT_INCOME_TOTAL"),
    (lambda o: o["application"].update(AMT_INCOME_TOTAL=True), "applicants[0].application.AMT_INCOME_TOTAL"),
    (lambda o: o["bureau_balance"][0].update(STATUS=1), "applicants[0].bureau_balance[0].STATUS"),
    (lambda o: o["application"].update(SK_ID_CURR=1.5), "applicants[0].application.SK_ID_CURR"),
    (lambda o: o["application"].update(CODE_GENDER="F"), "applicants[0].application.CODE_GENDER"),
    (lambda o: o["application"].update(AMT_CREDIT=0.0), "applicants[0].application.AMT_CREDIT"),
    (lambda o: o["application"].pop("AMT_CREDIT"), "applicants[0].application.AMT_CREDIT"),
    (lambda o: o["bureau_balance"][0].update(SK_ID_BUREAU=999), "applicants[0].bureau_balance[0].SK_ID_BUREAU"),
    (lambda o: o["POS_CASH_balance"][0].update(SK_ID_CURR=7), "applicants[0].POS_CASH_balance[0].SK_ID_CURR"),
    (lambda o: o["POS_CASH_balance"][0].pop("SK_ID_PREV"), "applicants[0].POS_CASH_balance[0].SK_ID_PREV"),
    (lambda o: o["audit"].update(gender="X"), "applicants[0].audit.gender"),
    (lambda o: o.update(extra=[]), "applicants[0].extra"),
    (lambda o: o.update(bureau=[{"SK_ID_BUREAU": i} for i in range(233)]), "applicants[0].bureau"),
    # D157: values that would not survive the trained types
    (lambda o: o["application"].update(SK_ID_CURR=2**32 + 1), "applicants[0].application.SK_ID_CURR"),
    (lambda o: o["application"].update(SK_ID_CURR=0), "applicants[0].application.SK_ID_CURR"),
    (lambda o: o["bureau"][0].update(SK_ID_BUREAU=2**31), "applicants[0].bureau[0].SK_ID_BUREAU"),
    (lambda o: o["application"].update(AMT_INCOME_TOTAL=1e300), "applicants[0].application.AMT_INCOME_TOTAL"),
    (lambda o: o["bureau"].append(dict(o["bureau"][0])), "applicants[0].bureau[1].SK_ID_BUREAU"),
])
def test_wrong_types_and_broken_requests_are_refused(service, edit, loc):
    """D148: a wrong type is refused with the field named, never coerced and scored."""
    client, app, _ = service
    obj = applicant()
    edit(obj)
    r = client.post("/score", json={"applicants": [obj]})
    assert r.status_code == 422 and loc in [e["loc"] for e in r.json()["detail"]], r.text
    assert app.state.log.count()["decisions"] == 0


def test_request_level_limits_and_keys(service):
    client, _, settings = service
    assert client.post("/score", json={"applicants": [applicant(i) for i in range(101)]}).status_code == 422
    assert client.post("/score", json={"applicants": [applicant(), applicant()]}).status_code == 422   # twice
    two = [applicant(1), applicant(2)]
    two[1]["POS_CASH_balance"][0]["SK_ID_PREV"] = 100                    # a loan of two applicants (check_keys)
    r = client.post("/score", json={"applicants": two})
    assert r.status_code == 422 and "more than one applicant" in r.text
    nan = json.dumps({"applicants": [applicant()]}).replace("0.4", "NaN")
    assert client.post("/score", content=nan, headers={"content-type": "application/json"}).status_code == 422
    big = json.dumps({"applicants": [applicant()], "request_id": "x" * 20}) + " " * settings["max_body_bytes"]
    assert client.post("/score", content=big, headers={"content-type": "application/json"}).status_code == 413


def test_unseen_value_of_the_right_type_is_scored_and_counted(service):
    client, _, _ = service
    obj = applicant(NAME_CONTRACT_TYPE="Leasing", AMT_INCOME_TOTAL=1e12)
    r = client.post("/score", json={"applicants": [obj]})
    assert r.status_code == 200 and r.json()["decisions"][0]["out_of_contract"] == 2


def test_review_flow(service):
    """D138, D151: a reviewer's decline returns the reasons logged at scoring, never recomputed; one outcome only."""
    client, app, _ = service
    from credit_risk.serve.decision_log import now_utc
    base = {"request_id": None, "created_utc": now_utc(), "model_version": "v", "applicant_id": 1, "request_sha256": "h",
            "pd": 0.19, "route": "band", "amount": 1e5, "gender": None, "age_band": None, "out_of_contract": 0,
            "features": {}, "group_contributions": {}, "server_ms": 1.0, "no_shown_reason": 0}
    app.state.log.record([{**base, "decision_id": "rev", "decision": "review", "reason_groups": ["loan_size"]},
                          {**base, "decision_id": "app", "decision": "approve", "reason_groups": []}])
    assert client.post("/review/rev", json={"outcome": "maybe", "reviewer": "u1"}).status_code == 422
    r = client.post("/review/rev", json={"outcome": "decline", "reviewer": "u1"})
    assert r.status_code == 200 and r.json()["notice_reasons"] == ["Loan amount"]
    assert client.post("/review/rev", json={"outcome": "approve", "reviewer": "u2"}).status_code == 409
    assert client.post("/review/app", json={"outcome": "decline", "reviewer": "u1"}).status_code == 409
    assert client.post("/review/none", json={"outcome": "decline", "reviewer": "u1"}).status_code == 404
    assert app.state.log.get("rev")["review"]["outcome"] == "decline"


def test_request_objects_round_trip_through_tables(service):
    """schema.from_tables (clients, the API check) and to_tables (the service) are inverse on checked requests."""
    client, app, _ = service
    schema = app.state.scorer.bundle.schema
    objs = [applicant(1), applicant(2)]
    for o in objs:
        o.pop("audit")
    rows = sc.to_tables(objs)
    tables = {t: rec.normalise(t, rows[t], schema) for t in rec.TABLES}
    back = sc.from_tables(tables)
    limits = json.loads((CONFIGS / "serving_limits.json").read_text())["max_rows_per_applicant"]
    assert sc.check_request({"applicants": back}, schema, limits, {"genders": [], "age_bands": []}, 100) == []
    again = sc.to_tables(back)
    for t in rec.TABLES:
        a, b = rec.normalise(t, again[t], schema), rec.normalise(t, rows[t], schema)
        pd.testing.assert_frame_equal(a, b, check_categorical=False)


def test_parity_reference_economics_are_independent_and_equal():
    """D150: the reference builds its economics from configs/, and they equal the scorer's (from the bundle)."""
    import yaml

    from credit_risk.serve.parity import reference_economics
    from credit_risk.serve.scorer import Scorer
    cfg = yaml.safe_load((CONFIGS / "phase7.yaml").read_text())
    assert reference_economics(cfg) == Scorer(_FakeBundle()).economics


def test_size_limits_are_twice_the_training_maximum():
    from credit_risk.serve.limits import limits
    got = limits({"application_train": {"max": 1}, "bureau": {"max": 116}, "bureau_balance": {"max": 0}})
    assert got == {"application_train": 1, "bureau": 232, "bureau_balance": 1}
    doc = json.loads((CONFIGS / "serving_limits.json").read_text())
    assert set(doc["max_rows_per_applicant"]) == set(rec.TABLES)
    assert all(v == (1 if t == rec.APPLICATION else max(1, 2 * doc["training_fold"][t]["max"]))
               for t, v in doc["max_rows_per_applicant"].items())


def test_hardening(service, tmp_path, monkeypatch):
    """D158: no public documentation; a repeated JSON key, a malformed length and an oversized chunked body are
    refused; a service without a key may only listen on this machine."""
    client, app, settings = service
    for url in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(url).status_code == 404
    dup = json.dumps({"applicants": [applicant()]}).replace('"AMT_CREDIT": ', '"AMT_CREDIT": 1.0, "AMT_CREDIT": ', 1)
    r = client.post("/score", content=dup, headers={"content-type": "application/json"})
    assert r.status_code == 422 and "repeated key" in r.text                     # D157
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import app_from_env, check_no_auth, create_app
    small = TestClient(create_app({**settings, "max_body_bytes": 500}, api_key=KEY, expect_policy=None),
                       headers={"X-API-Key": KEY})
    body = json.dumps({"applicants": [applicant()]}).encode()
    assert len(body) > 500
    r = small.post("/score", content=iter([body[:300], body[300:]]), headers={"content-type": "application/json"})
    assert r.status_code == 413 and "content-length" not in {k.lower() for k in r.request.headers}
    with pytest.raises(SystemExit, match="only on 127.0.0.1"):
        check_no_auth("0.0.0.0")
    check_no_auth("127.0.0.1")
    monkeypatch.setenv("CREDIT_RISK_NO_AUTH", "1")
    monkeypatch.setenv("CREDIT_RISK_HOST", "0.0.0.0")
    with pytest.raises(SystemExit, match="only on 127.0.0.1"):
        app_from_env()


def test_malformed_content_length_is_400(service):
    """D158, at the ASGI level (an HTTP client would correct the header)."""
    import asyncio
    _, app, _ = service
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(msg):
        sent.append(msg)
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/score", "raw_path": b"/score", "query_string": b"", "root_path": "",
             "headers": [(b"content-type", b"application/json"), (b"content-length", b"abc"),
                         (b"x-api-key", KEY.encode())], "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
    asyncio.run(app(scope, receive, send))
    assert sent[0]["status"] == 400


def test_service_fails_closed_when_the_log_cannot_be_written(service, monkeypatch):
    """F6: no decision leaves the service unlogged."""
    import sqlite3

    from fastapi.testclient import TestClient
    _, app, _ = service

    def broken(rows):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(app.state.log, "record", broken)
    r = TestClient(app, headers={"X-API-Key": KEY}, raise_server_exceptions=False).post(
        "/score", json={"applicants": [applicant()]})
    assert r.status_code == 500 and "decisions" not in r.text
    assert app.state.log.count()["decisions"] == 0


def test_json_lines_for_cloudwatch(tmp_path, monkeypatch, capfd):
    """D165: with CREDIT_RISK_JSON_LOG=1 every decision and review is one JSON line on standard output, under the
    4,096 bytes a pipe writes whole, carrying the model's inputs (not the records) exactly."""
    import numpy as np
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    from credit_risk.serve.decision_log import PIPE_ATOMIC
    require("catboost")
    out, _, _ = _tiny_bundle(tmp_path)
    settings = {"bundle": str(out), "limits": str(CONFIGS / "serving_limits.json"),
                "decision_log": str(tmp_path / "log.sqlite"), "api_key_env": "UNUSED", "max_applicants_per_request": 100,
                "max_body_bytes": 10_000_000, "threads_per_worker": 1,
                "audit": {"genders": ["F", "M"], "age_bands": ["<25", "25-34", "35-44", "45-54", "55-64", "65+"]}}
    monkeypatch.setenv("CREDIT_RISK_JSON_LOG", "1")
    app = create_app(settings, api_key=KEY, expect_policy=None)
    c = TestClient(app, headers={"X-API-Key": KEY})
    capfd.readouterr()
    d = c.post("/score", json={"applicants": [applicant(1), applicant(2)]}).json()["decisions"][0]
    lines = [ln for ln in capfd.readouterr().out.splitlines() if ln.startswith("{")]
    assert len(lines) == 2 and all(len(ln.encode()) + 1 < PIPE_ATOMIC for ln in lines)
    rec = json.loads(lines[0])
    row = app.state.log.get(d["decision_id"])
    assert rec["type"] == "decision" and rec["decision_id"] == d["decision_id"] and len(rec["features"]) == 158
    want = [row["features"][f] for f in row["features"]]
    assert all((a is None and b is None) or a == b or np.float32(a) == np.float32(b) for a, b in zip(rec["features"], want,
                                                                                                    strict=True))
    assert "application" not in rec and rec["gender"] == "F"
    from credit_risk.serve.decision_log import now_utc
    base = {"request_id": None, "created_utc": now_utc(), "model_version": "v", "applicant_id": 9, "request_sha256": "h",
            "pd": 0.19, "route": "band", "amount": 1e5, "gender": None, "age_band": None, "out_of_contract": 0,
            "features": {}, "group_contributions": {}, "server_ms": 1.0, "no_shown_reason": 0}
    app.state.log.record([{**base, "decision_id": "rv", "decision": "review", "reason_groups": ["loan_size"]}])
    c.post("/review/rv", json={"outcome": "decline", "reviewer": "u1"})
    rv = [json.loads(ln) for ln in capfd.readouterr().out.splitlines() if ln.startswith("{")]
    assert rv[-1]["type"] == "review" and rv[-1]["outcome"] == "decline" and rv[-1]["decision_id"] == "rv"


def test_api_check_retries_a_dropped_connection_then_stops_clearly(monkeypatch):
    """8 Dec, AWS: the tunnel dropped mid-check and the run ended in a traceback. A transport failure is retried
    (3 s apart); after the last try the check stops with a message, and the answers so far stay in its cache."""
    import httpx2

    from credit_risk.serve import api_check as ac

    monkeypatch.setattr(ac.time, "sleep", lambda s: None)

    class Flaky:
        def __init__(self, fails):
            self.fails = fails

        def post(self, *a, **k):
            if self.fails:
                self.fails -= 1
                raise httpx2.RemoteProtocolError("Server disconnected without sending a response.")
            return httpx2.Response(200, json={"decisions": [{"decision": "approve"}], "server_ms": 1.0,
                                              "model_version": "v"})

    assert ac.call(Flaky(2), {})["decision"] == "approve"
    with pytest.raises(SystemExit, match="run the same command again"):
        ac.call(Flaky(ac.RETRIES + 1), {})
