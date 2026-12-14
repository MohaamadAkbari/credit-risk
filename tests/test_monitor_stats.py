"""Phase 9, step 3 (ADR 0014): the M1-M9 statistics on known values. No Kaggle data needed."""
import json
import math

import numpy as np
import pandas as pd
import pytest
from _require import require
from test_monitor import _applicant, _settings
from test_serve import _tiny_bundle

from credit_risk.monitor import log as mlog
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import outcomes as oc
from credit_risk.monitor import performance as perf
from credit_risk.monitor import profile as pf
from credit_risk.monitor import schedule as sch
from credit_risk.monitor.stats import auc, poisson_bounds, psi

POLICY = {"economics": {"margin": 0.12, "lgd": 0.6, "review_cost": 0.003, "catch_rate": 0.3},
          "false_decline": 0.0, "catch_model": "risk_scaled"}


# ---------------------------------------------------------------------------------------------------------- stats
def test_psi_poisson_and_auc_on_known_values():
    assert psi([0.5, 0.5], [0.25, 0.75]) == pytest.approx(0.25 * math.log(2) + 0.25 * math.log(1.5))
    assert psi([0.0, 1.0], [0.0, 1.0]) == 0.0                                  # an empty bin on both sides
    assert psi([0.0, 1.0], [0.5, 0.5]) == pytest.approx((1e-4 - 0.5) * math.log(1e-4 / 0.5) + 0.5 * math.log(2))
    lo, hi = poisson_bounds(0)
    assert lo == 0 and hi == pytest.approx(3.689, abs=1e-3)
    lo, hi = poisson_bounds(10)
    assert (lo, hi) == (pytest.approx(4.795, abs=1e-3), pytest.approx(18.390, abs=1e-3))   # Garwood's table
    assert auc([0.1, 0.2, 0.3, 0.4], [0, 0, 1, 1]) == 1.0
    assert auc([0.1, 0.1, 0.1], [0, 1, 0]) == 0.5 and math.isnan(auc([0.1, 0.2], [0, 0]))


def test_schedule_points_and_its_inverse():
    m = sch.MONTH_WEEKS
    assert sch.share_visible([0, 1 * m, 6 * m, 12 * m, 100], "central").tolist() == [0.0, 0.3, 0.9, 1.0, 1.0]
    assert sch.share_visible(1.5 * m, "slow") == pytest.approx(0.175)          # linear between the points
    assert sch.share_visible(-3) == 0.0
    u = np.linspace(0.01, 1, 50)
    for name in sch.SCHEDULES:
        assert sch.share_visible(sch.arrival_weeks(u, name), name) == pytest.approx(u)
    with pytest.raises(ValueError, match="unknown schedule"):
        sch.share_visible(1, "fast")


# ------------------------------------------------------------------------------------------------------- outcomes
def _decisions(n, week=0, decision="approve", pd_=0.1, route="below_cutoff", start=0):
    idx = [f"d{i}" for i in range(start, start + n)]
    return pd.DataFrame({"request_id": [f"p9/t/{week:03d}/{i:06d}" for i in range(start, start + n)],
                         "applicant_id": np.arange(start, start + n), "decision": decision, "route": route,
                         "pd": pd_, "amount": 1e5, "reason_groups": [()] * n, "out_of_contract": 0,
                         "no_shown_reason": 0, "server_ms": 50.0, "gender": "F", "age_band": "25-34"}, index=idx)


def test_outcome_simulation_follows_the_schedule_and_hides_reviewer_declines():
    d = pd.concat([_decisions(20000), _decisions(4, decision="review", route="band", start=20000)])
    week = pd.Series(0, index=d.index)
    target = pd.Series(1, index=d.index)
    target.iloc[:10000] = 0
    reviews = pd.DataFrame({"outcome": ["approve", "decline"]}, index=["d20000", "d20001"])
    o = oc.simulate(d, week, target, reviews, "central", seed=1, scenario="s")
    assert o.equals(oc.simulate(d, week, target, reviews, "central", seed=1, scenario="s"))    # deterministic
    assert o.loc["d20000", "granted"] and not o.loc["d20001", "granted"] and not o.loc["d20002", "granted"]
    assert np.isnan(o.loc["d20001", "default"]) and np.isnan(o.loc["d20001", "arrival_week"])
    arr = o["arrival_week"].dropna()
    assert len(arr) == 10001                                                   # 10,000 defaults + one reviewer-approved
    for months, share in ((1, 0.30), (3, 0.70), (6, 0.90)):
        assert (arr <= months * sch.MONTH_WEEKS).mean() == pytest.approx(share, abs=0.015)
    assert (o["confirmed_week"].dropna() == sch.HORIZON_WEEKS).all()
    other = oc.simulate(d, week, target, reviews, "central", seed=1, scenario="t")
    assert not other["arrival_week"].equals(o["arrival_week"])                 # the scenario seeds the draws


# -------------------------------------------------------------------------------------------------------- windows
def _log(d: pd.DataFrame, features: pd.DataFrame | None = None) -> mlog.Log:
    F = features if features is not None else pd.DataFrame({"X": np.zeros(len(d), "float32")}, index=d.index)
    return mlog.Log(d, F, pd.DataFrame(index=d.index), pd.DataFrame(columns=["outcome", "reviewer", "created_utc"]),
                    "v")


def _profile(L: mlog.Log, cats=()) -> dict:
    spec = pf.bin_spec(L.features, list(cats))
    p = L.decisions["pd"].to_numpy()
    edges = pf.pd_edges(p)
    return {"features": pf.feature_profile(L.features, spec), "alerted_features": list(L.features.columns[:1]),
            "pd": {"edges": edges, "ref": pf.proportions(np.searchsorted(edges, p), len(edges) + 1),
                   "mean": float(p.mean())},
            "decisions": pf.shares(L.decisions["decision"], mon.DECISIONS),
            "top_reason_among_declines": pf.top_reason_shares(L.decisions)}


def test_rolling_windows_pool_the_weeks_instead_of_averaging_them():
    parts = []
    for wk, (n, k) in enumerate([(10, 5), (30, 3), (10, 0), (50, 10)], start=1):
        d = _decisions(n, week=wk, start=wk * 1000)
        d.iloc[:k, d.columns.get_loc("decision")] = "decline"
        d.iloc[:k, d.columns.get_loc("route")] = "above_cutoff"
        d["reason_groups"] = [("g",) if x == "decline" else () for x in d["decision"]]
        parts.append(d)
    d = pd.concat(parts)
    L = _log(d)
    s = mon.weekly(L, _profile(L), mon.week_index(d, "replay"))
    four = s[(s.window == 4) & (s.statistic == "share") & (s.key == "decline")]
    assert four.week.tolist() == [4] and four.value.iloc[0] == pytest.approx(18 / 100)   # not (0.5+0.1+0+0.2)/4
    weekly = s[(s.window == 1) & (s.statistic == "share") & (s.key == "decline")].set_index("week").value
    assert weekly.to_dict() == pytest.approx({1: 0.5, 2: 0.1, 3: 0.0, 4: 0.2})


def test_fairness_window_pools_thirteen_weeks():
    parts = []
    for wk in range(1, 14):
        d = _decisions(4, week=wk, start=wk * 100)
        d["age_band"] = ["<25", "<25", "65+", "65+"]
        d["pd"] = [0.5, 0.0, 0.0, 0.0]
        d.iloc[0 if wk == 1 else 3, d.columns.get_loc("decision")] = "decline"
        d["route"] = np.where(d["decision"] == "decline", "above_cutoff", "below_cutoff")
        parts.append(d)
    d = pd.concat(parts)
    L = _log(d)
    s = mon.weekly(L, _profile(L), mon.week_index(d, "replay"))
    m6 = s[(s.monitor == "M6") & (s.window == 13)].set_index(["statistic", "key"]).value
    # weights 1 - PD: under 25 the files weigh 0.5 and 1; week 1 declines the 0.5 one, weeks 2-13 approve both
    w_lt = (1.0 + 12 * 1.5) / (13 * 1.5)
    w_65 = (2 + 12 * 1) / (13 * 2)                        # 65+: week 1 approves both, weeks 2-13 decline one
    assert m6[("estimated_rate", "age_band=<25")] == pytest.approx(w_lt)
    assert m6[("estimated_rate", "age_band=65+")] == pytest.approx(w_65)
    assert m6[("estimated_ratio", "age_band")] == pytest.approx(min(w_lt, w_65) / max(w_lt, w_65))


def test_latency_reads_one_applicant_requests_only():
    d = pd.concat([_decisions(1, week=1, start=1), _decisions(1, week=1, start=2), _decisions(3, week=1, start=10)])
    d["request_id"] = ["p9/t/001/a", "p9/t/001/b", "p9/t/001/c", "p9/t/001/c", "p9/t/001/c"]
    d["server_ms"] = [10.0, 30.0, 900.0, 900.0, 900.0]
    L = _log(d)
    s = mon.weekly(L, _profile(L), mon.week_index(d, "replay"), rejected=pd.Series({1: 2}))
    m1 = s[s.monitor == "M1"].set_index("statistic").value
    assert m1["single_requests"] == 2 and m1["p99_server_ms_single"] == pytest.approx(np.percentile([10, 30], 99))
    assert m1["rejected_share"] == pytest.approx(2 / (2 + 3))                  # 3 requests reached the log


# ----------------------------------------------------------------------------------------------------- reviewers
def test_scaling_is_the_policys_own():
    e = perf.policy_economics(POLICY)
    p = np.array([0.05, 0.1, 0.1667, 0.2, 0.5])
    assert perf.scaling(p, e) * e.catch_rate == pytest.approx(e.catch(p))
    assert perf.scaling(p, e)[-1] == 1.0 and perf.scaling(p, e.with_(catch_model="flat")).tolist() == [1.0] * 5


def test_catch_estimator_recovers_the_reviewers_rates():
    rng = np.random.default_rng(7)
    n = 400_000
    p = rng.uniform(0.08, 0.35, n)
    e = perf.policy_economics(POLICY)
    s = perf.scaling(p, e)
    for e_true, f_true in ((0.0, 0.0), (0.3, 0.0), (0.6, 0.1)):
        y = rng.random(n) < p
        caught = y & (rng.random(n) < e_true * s)
        wrong = ~y & (rng.random(n) < f_true)
        r = perf.catch_estimate(p, s, np.ones(n), y & ~caught, caught | wrong, c=1.0)
        assert r["e_hat"] == pytest.approx(e_true, abs=0.015) and r["f_hat"] == pytest.approx(f_true, abs=0.01)
    files = pd.DataFrame({"pd": p[:3000], "s": s[:3000], "visible": 1.0, "default_seen": (y & ~caught)[:3000],
                          "declined": (caught | wrong)[:3000]})
    a = perf.catch_interval(files, np.full(200, 1.0), seed=1)
    b = perf.catch_interval(files, rng.normal(1.0, 0.08, 200), seed=1)
    assert a["e_lower"] < 0.6 < a["e_upper"] and a["f_lower"] < 0.1 < a["f_upper"]
    assert (b["e_upper"] - b["e_lower"]) > (a["e_upper"] - a["e_lower"])      # c's noise widens the interval (D201)


# --------------------------------------------------------------------------------------------------- M7 and M9
def _perf_log(d):
    F = pd.DataFrame({"NAME_INCOME_TYPE": "Working", "NAME_CONTRACT_TYPE": "Cash loans",
                      "BUR_NO_RECORD": np.float32(0)}, index=d.index)
    return _log(d, F)


def test_observed_over_expected_uses_what_is_visible_by_then():
    d = _decisions(1000, pd_=0.1)
    L = _perf_log(d)
    week = pd.Series(0, index=d.index)
    o = pd.DataFrame({"cohort": 0.0, "granted": True, "default": 0.0, "arrival_week": np.nan,
                      "confirmed_week": sch.HORIZON_WEEKS}, index=d.index)
    o.iloc[:100, [2, 3]] = [1.0, 2.0]                     # 100 defaults, all visible by week 2
    t = perf.performance(L, week, o, POLICY, eval_weeks=[2, 60])
    m7 = t[(t.monitor == "M7") & (t.cohort == "all") & (t.key == "all")].set_index(["eval_week", "statistic"]).value
    assert m7[(60, "expected")] == pytest.approx(100.0) and m7[(60, "oe")] == pytest.approx(1.0)
    assert m7[(2, "expected")] == pytest.approx(100 * float(sch.share_visible(2)))     # early arrivals: O/E > 1
    assert m7[(60, "oe_lower")] == pytest.approx(poisson_bounds(100)[0] / 100)
    assert t[(t.monitor == "M7") & (t.key == "income_type=Working") & (t.eval_week == 60)].shape[0] == 5


def test_profit_per_1000_realised_and_expected_by_hand():
    d = pd.concat([_decisions(1, pd_=0.1), _decisions(1, decision="review", route="band", pd_=0.2, start=1)])
    d["amount"] = 100.0
    o = pd.DataFrame({"granted": [True, True], "default": [0.0, 0.0]}, index=d.index)
    r = perf.profit_per_1000(d, o, perf.policy_economics(POLICY))
    assert r["realised"] == pytest.approx(1000 * (12 + 12 - 0.3) / 200)
    ev_review = 0.8 * 0.12 - 0.2 * (1 - 0.3) * 0.6 - 0.003                      # catch at PD 0.2 > break-even: 0.3
    assert r["expected"] == pytest.approx(1000 * ((0.9 * 0.12 - 0.1 * 0.6) * 100 + ev_review * 100) / 200)


# ------------------------------------------------------------------------------------------------------ two forms
def test_both_log_forms_give_identical_statistics(tmp_path, monkeypatch, capfd):
    """C5: every monitor gives the same table on the SQLite log and on the JSON lines."""
    require("catboost")
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    out, _, _ = _tiny_bundle(tmp_path)
    monkeypatch.setenv("CREDIT_RISK_JSON_LOG", "1")
    c = TestClient(create_app(_settings(tmp_path, out), api_key="k", expect_policy=None), headers={"X-API-Key": "k"})
    capfd.readouterr()
    for w in range(1, 5):
        apps = [_applicant(10 * w + i, NAME_INCOME_TYPE="Working") for i in range(6)]
        assert c.post("/score", json={"request_id": f"p9/t/{w:03d}/000000", "applicants": apps}).status_code == 200
        assert c.post("/score", json={"request_id": f"p9/t/{w:03d}/000001",
                                      "applicants": [_applicant(10 * w + 9)]}).status_code == 200
    lines = [ln for ln in capfd.readouterr().out.splitlines() if ln.startswith("{")]
    (tmp_path / "log.jsonl").write_text("\n".join(lines) + "\n")
    spec = mlog.feature_spec(features_json=out / "features.json")
    a, b = mlog.read(tmp_path / "log.sqlite", spec), mlog.read(tmp_path / "log.jsonl", spec)
    text = [f for f in spec[0] if a.features[f].dtype == object]
    prof = _profile(a, text)
    wa, wb = mon.week_index(a.decisions, "replay"), mon.week_index(b.decisions, "replay")
    sa, sb = mon.weekly(a, prof, wa), mon.weekly(b, prof, wb)
    pd.testing.assert_frame_equal(sa, sb)
    assert set(sa.monitor) >= {"M1", "M2", "M3", "M4", "M5"} and (sa.statistic == "p99_server_ms_single").any()
    ta = pd.Series(np.arange(len(a.decisions)) % 2, index=a.decisions.sort_values("applicant_id").index)
    oa = oc.simulate(a.decisions, wa, ta, a.reviews, seed=3, scenario="t")
    ob = oc.simulate(b.decisions, wb, ta.reindex(b.decisions.index), b.reviews, seed=3, scenario="t")
    pd.testing.assert_frame_equal(oa.sort_index(), ob.sort_index())
    pol = json.loads((out / "policy.json").read_text())
    pd.testing.assert_frame_equal(perf.performance(a, wa, oa, pol, eval_weeks=[4, 60]),
                                  perf.performance(b, wb, ob, pol, eval_weeks=[4, 60]))
