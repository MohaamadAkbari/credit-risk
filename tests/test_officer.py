"""Phase 8 step 7: the loan-officer page (ADR 0013, D144; scope in docs/30). The page's logic (app/officer_core.py) is
tested here against the real service in-process; the Streamlit file itself only draws and is checked by the owner."""
import ast
import json
import sys
from pathlib import Path

import pytest
from test_api import KEY, applicant, service  # noqa: F401 - the service fixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import officer_core as oc  # noqa: E402


def test_view_puts_reasons_under_the_right_heading():
    base = {"pd": 0.2345, "decision_id": "d1", "model_version": "v", "route": "band",
            "notice_reasons": [], "risk_factors": [], "no_shown_reason": 0, "out_of_contract": 0}
    dec = oc.view({**base, "decision": "decline", "route": "above_cutoff", "notice_reasons": ["A", "B"]})
    assert dec["heading"].startswith("Reasons for the applicant") and dec["reasons"] == ["A", "B"]
    assert dec["pd"] == "23.4%" and "declined automatically" in dec["route"] and not dec["needs_review"]
    rev = oc.view({**base, "decision": "review", "risk_factors": ["C"]})
    assert rev["heading"] == "Risk factors for the reviewer" and rev["needs_review"] and rev["reasons"] == ["C"]
    app = oc.view({**base, "decision": "approve", "route": "below_cutoff", "no_shown_reason": 0})
    assert app["reasons"] == [] and app["heading"] == "" and app["warnings"] == []
    flagged = oc.view({**base, "decision": "decline", "no_shown_reason": 1, "out_of_contract": 2})
    assert len(flagged["warnings"]) == 2                                            # D159 and out-of-contract


def test_parse_upload_takes_one_applicant_in_either_form():
    one = applicant()
    assert oc.parse_upload(json.dumps(one)) == one
    assert oc.parse_upload(json.dumps({"applicants": [one]}).encode()) == one
    for bad, msg in [("{", "Not valid JSON"), (json.dumps({"applicants": [one, one]}), "one applicant at a time"),
                     (json.dumps({"x": 1}), "'application' record"), ("[1]", "'application' record")]:
        with pytest.raises(oc.OfficerError, match=msg):
            oc.parse_upload(bad)


def test_score_and_review_through_the_service(service):  # noqa: F811
    client, app, _ = service
    svc = oc.Service(client)
    assert svc.status()["model_version"].startswith("cat_C-s42/policy-")
    d = svc.score(applicant(), {"gender": "F"})
    assert d["decision"] in ("approve", "decline", "review") and d["model_version"] and d["decision_id"]
    assert oc.view(d)["decision_id"] == d["decision_id"]
    assert app.state.log.get(d["decision_id"])["gender"] == "F"                       # the audit block reached the log

    from credit_risk.serve.decision_log import now_utc
    base = {"request_id": None, "created_utc": now_utc(), "model_version": "v", "applicant_id": 1, "request_sha256": "h",
            "pd": 0.19, "route": "band", "amount": 1e5, "gender": None, "age_band": None, "out_of_contract": 0,
            "features": {}, "group_contributions": {}, "server_ms": 1.0, "no_shown_reason": 0}
    app.state.log.record([{**base, "decision_id": "rev", "decision": "review", "reason_groups": ["loan_size"]}])
    with pytest.raises(oc.OfficerError, match="reviewer id"):
        svc.review("rev", "decline", "   ")
    with pytest.raises(oc.OfficerError, match="approve or decline"):
        svc.review("rev", "maybe", "u1")
    r = svc.review("rev", "decline", " officer-7 ")
    assert r["final_decision"] == "decline" and len(r["notice_reasons"]) == 1
    assert app.state.log.get("rev")["review"]["reviewer"] == "officer-7"
    with pytest.raises(oc.OfficerError, match="409"):
        svc.review("rev", "approve", "u2")                                          # one outcome per decision
    with pytest.raises(oc.OfficerError, match="404"):
        svc.review("nope", "decline", "u1")


def test_wrong_or_missing_key_and_no_service_give_plain_messages(service, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient
    client, _, _ = service
    with pytest.raises(oc.OfficerError, match="refused the key"):
        oc.Service(TestClient(client.app, headers={"X-API-Key": "wrong"})).score(applicant())
    monkeypatch.delenv(oc.KEY_ENV, raising=False)
    with pytest.raises(oc.OfficerError, match="never asks for the key"):
        oc.Service.connect("http://127.0.0.1:9")
    with pytest.raises(oc.OfficerError, match="does not answer"):
        oc.Service.connect("http://127.0.0.1:9", key="k", timeout=1).status()


def test_only_the_validation_sample_is_read(tmp_path):
    """D92: data/interim also holds the test fold; the page builds requests only for the validation sample."""
    with pytest.raises(oc.OfficerError, match="not in the validation sample"):
        oc.applicant_from_records(123, allowed={1, 2})


def test_examples_come_from_the_newest_local_check(tmp_path):
    rows = [{"kind": "main", "decision": d, "applicant_id": i} for i, d in
            enumerate(["approve", "decline", "review", "approve", "review"], 1)]
    rows.append({"kind": "audit", "decision": "decline", "applicant_id": 99})
    (tmp_path / "local_x.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "aws-graviton_x.jsonl").write_text(json.dumps({"kind": "main", "decision": "review", "applicant_id": 7}))
    assert oc.examples(tmp_path, per=1) == {"approve": [1], "decline": [2], "review": [3]}
    assert oc.examples(tmp_path / "none") == {}


def test_the_page_only_draws():
    """app/officer.py imports nothing but Streamlit, os and officer_core, and never handles the key itself."""
    src = (ROOT / "app" / "officer.py").read_text()
    mods = {n.module if isinstance(n, ast.ImportFrom) else a.name
            for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom))
            for a in (n.names if isinstance(n, ast.Import) else [n])}
    assert mods <= {"__future__", "os", "streamlit", "officer_core"}
    code = src.split('"""', 2)[2]                                                   # without the docstring
    assert "CREDIT_RISK_API_KEY" not in code and "X-API-Key" not in code and "password" not in code
    names = {a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module == "officer_core"
             for a in n.names}
    assert all(hasattr(oc, x) for x in names)


def test_deploy_scripts_are_executable_in_git():
    """docs/30, finding 2: the scripts lost their executable bit three times after edits; CI now catches it."""
    import shutil
    import subprocess
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    out = subprocess.run(["git", "ls-files", "-s", "deploy/aws"], cwd=ROOT, capture_output=True, text=True).stdout
    modes = {line.split()[3]: line.split()[0] for line in out.splitlines()}
    for s in ("deploy/aws/up.sh", "deploy/aws/down.sh", "deploy/aws/tunnel.sh"):
        assert modes.get(s) == "100755", (s, modes.get(s))


def test_the_page_scores_and_records_a_review(service, monkeypatch):  # noqa: F811
    """The page itself, driven by Streamlit's test harness against the in-process service: pick a sample applicant,
    score, and for a review record the outcome. Runs where Streamlit is installed (.venv-officer); skipped in CI."""
    testing = pytest.importorskip("streamlit.testing.v1")
    client, app, _ = service
    monkeypatch.setattr(oc.Service, "connect", classmethod(lambda cls, url, key=None, timeout=30: cls(client)))
    monkeypatch.setattr(oc, "sample_ids", lambda: [1, 2])
    monkeypatch.setattr(oc, "examples", lambda: {})
    monkeypatch.setattr(oc, "applicant_from_records", lambda i, allowed: applicant(int(i)))
    real_score = oc.Service.score
    monkeypatch.setattr(oc.Service, "score", lambda self, a, audit=None: {**real_score(self, a, audit),
                                                                            "decision": "review",
                                                                            "risk_factors": ["Loan amount"]})
    at = testing.AppTest.from_file(str(ROOT / "app" / "officer.py"), default_timeout=60)
    at.run()
    assert not at.exception and [s.value for s in at.sidebar.success] == ["Connected"]
    at.selectbox[0].set_value(1).run()
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert {m.label: m.value for m in at.metric}["Decision"] == "Review"
    decision_id = next(c.value for c in at.caption if c.value.startswith("Decision id")).split("`")[1]
    # the tiny model's decision was logged as it came; make it a review in the log, as the page was told
    import sqlite3
    with sqlite3.connect(app.state.log.path) as c:
        c.execute("UPDATE decisions SET decision = 'review' WHERE decision_id = ?", (decision_id,))
    next(t for t in at.text_input if t.label == "Reviewer id").input("officer-7")
    next(r for r in at.radio if r.label == "Outcome").set_value("decline")
    next(b for b in at.button if b.label == "Record the outcome").click().run()
    assert not at.exception, at.exception
    assert "Recorded: decline." in [s.value for s in at.success]
    assert app.state.log.get(decision_id)["review"]["reviewer"] == "officer-7"
