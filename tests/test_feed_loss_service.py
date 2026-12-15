"""Phase 10, step 3 (ADR 0015, D283): the service's feed-loss changes. R3.1 (without the new field nothing changes),
R3.5 (refused requests are logged), R3.6 (the pause switch), O5 (an unavailable bureau report is answered 503). A
synthetic bundle; no Kaggle data needed."""
import hashlib
import json
import sqlite3

from test_api import KEY, applicant, service  # noqa: F401  (service is a fixture)

from credit_risk.monitor import log as mlog
from credit_risk.serve.decision_log import DecisionLog


def _answers(r):
    return [{k: v for k, v in d.items() if k != "decision_id"} for d in r.json()["decisions"]]


def test_without_the_new_field_the_answers_and_inputs_are_unchanged(service):  # noqa: F811
    client, app, _ = service
    plain = client.post("/score", json={"request_id": "a", "applicants": [applicant(1), applicant(2)]})
    ok = client.post("/score", json={"request_id": "b", "applicants": [{**applicant(1), "bureau_status": "ok"},
                                                                      {**applicant(2), "bureau_status": "ok"}]})
    assert plain.status_code == ok.status_code == 200
    assert _answers(plain) == _answers(ok)                     # the field is logged, never scored
    rows = [app.state.log.get(d["decision_id"]) for d in plain.json()["decisions"] + ok.json()["decisions"]]
    assert [r["bureau_status"] for r in rows] == [None, None, "ok", "ok"]
    assert rows[0]["features"] == rows[2]["features"] and rows[0]["pd"] == rows[2]["pd"]


def test_no_record_scores_as_today_and_refuses_bureau_rows(service):  # noqa: F811
    client, app, _ = service
    thin = {k: v for k, v in applicant(3).items() if k not in ("bureau", "bureau_balance")}
    a = client.post("/score", json={"applicants": [thin]})
    b = client.post("/score", json={"applicants": [{**thin, "bureau_status": "no_record"}]})
    assert a.status_code == b.status_code == 200 and _answers(a) == _answers(b)
    bad = client.post("/score", json={"applicants": [{**applicant(3), "bureau_status": "no_record"}]})
    assert bad.status_code == 422 and "bureau rows attached" in bad.text
    typo = client.post("/score", json={"applicants": [{**applicant(3), "bureau_status": "lost"}]})
    assert typo.status_code == 422 and "bureau_status" in typo.text


def test_an_unavailable_bureau_report_is_answered_503_and_nobody_is_decided(service):  # noqa: F811
    client, app, _ = service
    before = app.state.log.count()["decisions"]
    r = client.post("/score", json={"request_id": "u-1", "applicants": [
        applicant(4), {**applicant(5), "bureau_status": "unavailable"}]})
    assert r.status_code == 503 and r.headers["Retry-After"] == "300"
    assert r.json()["detail"]["applicants"] == [5]
    assert app.state.log.count()["decisions"] == before              # applicant 4 is not decided either
    rej = app.state.log.rejected()[-1]
    assert (rej["status"], rej["reason"], rej["request_id"], rej["applicants"]) == (503, "bureau_unavailable", "u-1", 2)


def test_every_refused_request_is_logged_without_its_contents(service):  # noqa: F811
    client, app, _ = service
    body = json.dumps({"request_id": "x-1", "applicants": [{"application": {"SK_ID_CURR": "one"}}]}).encode()
    assert client.post("/score", content=body, headers={"Content-Type": "application/json"}).status_code == 422
    assert client.post("/score", content=b"{not json", headers={"Content-Type": "application/json"}).status_code == 422
    assert client.post("/score", content=b"{}", headers={"Content-Length": "abc"}).status_code in (400, 422)
    too_big = b"x" * 10_000_001
    assert client.post("/score", content=too_big).status_code == 413
    assert client.post("/score", json={"applicants": [applicant(6)]}).status_code == 200    # not logged as refused
    rows = app.state.log.rejected()
    assert [r["status"] for r in rows][:2] == [422, 422] and rows[0]["request_id"] == "x-1"
    assert rows[0]["body_sha256"] == hashlib.sha256(body).hexdigest() and rows[0]["body_bytes"] == len(body)
    assert rows[0]["reason"].startswith("applicants[0].application.SK_ID_CURR")
    assert rows[1]["request_id"] is None and rows[-1]["status"] == 413
    assert len(rows) == 4 and app.state.log.count()["rejected"] == 4
    with sqlite3.connect(app.state.log.path) as c:                 # nothing of the body is kept
        cols = [r[1] for r in c.execute("PRAGMA table_info(rejected)")]
    assert cols == ["rejection_id", "created_utc", "status", "reason", "request_id", "applicants", "body_sha256",
                    "body_bytes", "server_ms"]


def test_the_pause_flag_stops_scoring_but_not_reviews(service, tmp_path):  # noqa: F811
    client, app, settings = service
    flag = tmp_path / "PAUSED"
    assert flag.parent == app.state.log.path.parent
    first = client.post("/score", json={"applicants": [applicant(7)]}).json()["decisions"][0]
    flag.write_text("feed loss confirmed, incident 002\n")
    h = client.get("/health").json()
    assert h["status"] == "paused" and h["reason"] == "feed loss confirmed, incident 002"
    r = client.post("/score", json={"request_id": "p-1", "applicants": [applicant(8)]})
    assert r.status_code == 503 and r.headers["Retry-After"] == "60" and "incident 002" in r.text
    assert app.state.log.rejected()[-1]["reason"] == "paused"
    assert app.state.log.count()["decisions"] == 1
    if first["decision"] == "review":                               # a reviewer's outcome is still recorded
        assert client.post(f"/review/{first['decision_id']}", json={"outcome": "approve", "reviewer": "r1"}).status_code == 200
    flag.unlink()
    assert client.get("/health").json()["status"] == "ok"
    assert client.post("/score", json={"applicants": [applicant(8)]}).status_code == 200


def test_an_old_log_gains_the_column_and_the_table(tmp_path):
    p = tmp_path / "old.sqlite"
    with sqlite3.connect(p) as c:                                   # the Phase 9 schema, without D283's additions
        c.executescript("""CREATE TABLE decisions (decision_id TEXT PRIMARY KEY, request_id TEXT, created_utc TEXT NOT NULL,
            model_version TEXT NOT NULL, applicant_id INTEGER NOT NULL, request_sha256 TEXT NOT NULL, pd REAL NOT NULL,
            decision TEXT NOT NULL, route TEXT NOT NULL, reason_groups TEXT NOT NULL, amount REAL NOT NULL, gender TEXT,
            age_band TEXT, out_of_contract INTEGER NOT NULL, features TEXT NOT NULL, group_contributions TEXT NOT NULL,
            server_ms REAL, no_shown_reason INTEGER NOT NULL DEFAULT 0);""")
    log = DecisionLog(p)
    with sqlite3.connect(p) as c:
        assert "bureau_status" in [r[1] for r in c.execute("PRAGMA table_info(decisions)")]
    assert log.count() == {"decisions": 0, "reviews": 0, "rejected": 0}


def test_m1_counts_the_log_s_client_errors_by_live_week(tmp_path):
    log = DecisionLog(tmp_path / "log.sqlite")
    for i, (t, st) in enumerate([("2026-12-14T10:00:00.000+00:00", 422), ("2026-12-15T10:00:00.000+00:00", 413),
                                 ("2026-12-21T09:00:00.000+00:00", 422), ("2026-12-21T09:00:00.000+00:00", 503)]):
        log.record_rejected({"rejection_id": str(i), "created_utc": t, "status": st, "reason": "r",
                             "body_sha256": "0", "body_bytes": 0})
    s = mlog.rejected_live_weeks(tmp_path / "log.sqlite")
    monday = (mlog.pd.Timestamp("2026-12-14", tz="UTC") - mlog.LIVE_MONDAY0).days // 7
    assert s.to_dict() == {monday: 2.0, monday + 1: 1.0}            # the 503 is the feed check's, not M1's
    assert mlog.rejected_live_weeks(tmp_path / "log.sqlite", statuses=(503,)).to_dict() == {monday + 1: 1.0}
    with sqlite3.connect(tmp_path / "bare.sqlite") as c:
        c.execute("CREATE TABLE decisions (decision_id TEXT)")
    assert mlog.rejected_live_weeks(tmp_path / "bare.sqlite") is None


def test_a_failed_refusal_log_never_changes_the_answer(service, caplog):  # noqa: F811
    """D310: if the `rejected` table cannot be written, the client still gets its 422 or 503, and a warning is logged."""
    client, app, _ = service
    from fastapi.testclient import TestClient

    def broken(row):
        raise OSError("database or disk is full")

    app.state.log.record_rejected = broken
    raw = TestClient(app, headers={"X-API-Key": KEY}, raise_server_exceptions=False)
    with caplog.at_level("WARNING", logger="credit_risk.serve"):
        bad = raw.post("/score", content=b"{not json", headers={"Content-Type": "application/json"})
        gone = raw.post("/score", json={"applicants": [{**applicant(9), "bureau_status": "unavailable"}]})
    assert bad.status_code == 422 and gone.status_code == 503
    assert sum("could not log a refused request" in r.getMessage() for r in caplog.records) == 2
    assert raw.post("/score", json={"applicants": [applicant(9)]}).status_code == 200    # scoring is untouched
