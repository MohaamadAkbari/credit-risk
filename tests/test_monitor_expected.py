"""Phase 9 step 6a (ADR 0014, D221): D187's judging rules on constructed monitor outputs, each passing and failing."""
import numpy as np
import pandas as pd

from credit_risk.monitor import expected as ex
from credit_risk.monitor.alerts import ALERT_COLUMNS
from credit_risk.monitor.monitors import COLUMNS


def A(*rows):
    """alerts: (week, monitor, statistic, key, window, level, kind)."""
    return pd.DataFrame([(w, m, s, k, win, 0.0, lv, kd) for w, m, s, k, win, lv, kd in rows], columns=ALERT_COLUMNS)


def S(rows):
    """statistics: (week, monitor, statistic, key, window, value)."""
    return pd.DataFrame([(w, win, m, s, k, v, False) for w, m, s, k, win, v in rows], columns=COLUMNS)


def run(alerts=None, stats=None, perf=None, d=None, target=None):
    return ex.Run(stats if stats is not None else S([]), alerts if alerts is not None else A(), perf, d, target)


def test_row1_counts_episodes_and_ignores_in_process_latency():
    ok = run(A((3, "M3", "psi", "X", 1, "alert", "budget"), (4, "M2", "missing_change", "Y", 1, "alert", "budget"),
               (5, "M1", "p99_server_ms_single", "", 1, "alert", "fixed"),
               (6, "M3", "psi", "X", 1, "warn", "budget")))
    r = ex.row1(ok)
    assert r["pass"] and r["observed"]["episodes"] == 1 and r["observed"]["fixed_alerts"] == 0
    many = run(A(*[(w, "M3", "psi", "X", 1, "alert", "budget") for w in (1, 5, 9, 13, 17)]))
    assert ex.row1(many)["observed"]["episodes"] == 5 and not ex.row1(many)["pass"]
    assert not ex.row1(run(A((21, "M8", "e_upper", "band", 0, "alert", "fixed"))))["pass"]
    assert not ex.row1(run(A((21, "M7", "oe_lower", "all", 0, "alert", "budget"))))["pass"]
    assert not ex.row1(run(A((4, "M5", "share", "decline", 4, "alert", "fixed"))))["pass"]


def _s1(with_term=True):
    keys = ["A", "B", "C", "D", ex.TERM if with_term else "E"]
    al = [(1, "M3", "psi", k, 1, "alert", "budget") for k in keys]
    al += [(1, "M3", "psi", k, 1, "warn", "reported") for k in [*ex.ENQUIRY[:3], "NAME_CONTRACT_TYPE"]]
    al += [(1, "M4", "psi_pd", "", 1, "alert", "budget"), (3, "M5", "share_change", "decline", 1, "alert", "budget")]
    st = S([(w, "M5", "share_change", "decline", 1, -0.013) for w in range(1, 27)])
    return run(A(*al), st)


def test_row2_needs_the_term_the_enquiries_m4_and_a_falling_decline_share():
    assert ex.row2(_s1())["pass"]
    r = ex.row2(_s1(with_term=False))
    assert not r["pass"] and not r["observed"]["parts"]["credit_term_alerts"]
    s = _s1()
    s.alerts = s.alerts[s.alerts.monitor != "M5"]                         # a 1.3-point fall that never alerts
    assert not ex.row2(s)["pass"] and not ex.row2(s)["observed"]["parts"]["decline_change_alerts"]
    s = _s1()
    s.alerts = pd.concat([s.alerts, A((20, "M6", "estimated_ratio", "age_band", 13, "alert", "fixed"))])
    assert not ex.row2(s)["pass"]


def _decisions_s2(young_declined=True):
    rows = []
    for w in range(1, 18):
        for i in range(40):
            young = i < 10 if w >= 5 else i < 2
            hi = young and w >= 5 and i % 2 == 0 and young_declined
            rows.append((f"d{w}-{i}", w, 0.6 if hi else 0.05, "decline" if hi else "approve", "F",
                         "<25" if young else "25-34", ex.SERVED))
    d = pd.DataFrame(rows, columns=["decision_id", "week", "pd", "decision", "gender", "age_band", "model_version"])
    return d.set_index("decision_id")


def _s2(m6_week=14):
    al = [(5, "M5", "share_change", "decline", 1, "alert", "budget"),
          (m6_week, "M6", "estimated_ratio", "age_band", 13, "alert", "budget")]
    st = S([(w, "M5", "share", k, 1, (0.09 if k == "decline" else 0.05) + (0.02 if w >= 5 else 0))
            for w in range(1, 18) for k in ("decline", "review")])
    return run(A(*al), st, d=_decisions_s2())


def test_row3_times_the_alerts_and_compares_plain_and_estimated_ratios():
    r = ex.row3(_s2())
    assert r["pass"], r["observed"]
    assert r["observed"]["moves"]["plain"] < r["observed"]["moves"]["estimated"] < 0       # plain falls further
    assert not ex.row3(_s2(m6_week=18))["pass"]                                             # 13 weeks after week 5
    s = _s2()
    s.decisions = _decisions_s2(young_declined=False)
    assert not ex.row3(s)["observed"]["parts"]["plain_moves_further"]


def _s3(cap=True):
    al = [(9, "M2", "missing_change", "BUR_COUNT", 1, "alert", "budget"),
          (9, "M2", "missing_change", "EXT_SOURCE_1", 1, "alert", "budget")]
    if cap:
        al.append((11, "M5", "share", "review", 4, "alert", "budget"))
    st = S([(w, "M5", "share", "review", 1, 0.05 + (0.03 if w >= 9 else 0)) for w in range(1, 27)])
    return run(A(*al), st)


def test_row4_needs_bureau_missingness_in_week_9_and_the_capacity_alert():
    r = ex.row4(_s3(), bureau=("BUR_COUNT", "BB_MONTHS_COUNT"))
    assert r["pass"] and r["observed"]["m2_week9_bureau"] == ["BUR_COUNT"]
    assert r["observed"]["m2_week9_other"] == ["EXT_SOURCE_1"]
    assert not ex.row4(_s3(cap=False), bureau=("BUR_COUNT",))["pass"]
    assert len(ex.bureau_inputs()) == 24 and "BUR_NO_RECORD" in ex.bureau_inputs()


def _m7(*weeks_keys):
    return [(w, "M7", "oe_lower", k, 0, "alert", "budget") for w, k in weeks_keys]


def test_row5_times_m7_on_the_segment_against_the_slow_schedule_and_the_whole():
    seg = "income_type=Working"
    s4, s0 = run(A(*_m7((17, seg), (25, "all")))), run(A())
    slow = run(A(*_m7((25, seg))))
    assert ex.row5(s4, s0, slow)["pass"]
    assert not ex.row5(run(A(*_m7((13, seg)))), s0, slow)["pass"]                          # 4 weeks: too early
    assert not ex.row5(s4, s0, run(A(*_m7((17, seg)))))["pass"]                             # slow not later
    assert not ex.row5(run(A(*_m7((17, seg), (17, "all")))), s0, slow)["pass"]             # whole not later
    noisy = run(A(*_m7((17, seg)), *[(w, "M3", "psi", "X", 1, "alert", "budget") for w in (1, 5, 9)]))
    assert not ex.row5(noisy, s0, slow)["observed"]["parts"]["weekly_as_s0"]


def test_row6_compares_the_estimator_with_the_truth():
    rng = np.random.default_rng(0)
    n = 4000
    young = rng.random(n) < 0.2
    p = np.where(young, 0.15, 0.07)
    y = (rng.random(n) < p).astype(int)
    dec = np.where(rng.random(n) < np.where(young, 0.8, 0.9), "approve", "decline")
    d = pd.DataFrame({"week": 1, "pd": p, "decision": dec, "gender": "F", "age_band": np.where(young, "<25", "35-44"),
                      "model_version": ex.SERVED}, index=[f"d{i}" for i in range(n)])
    r = ex.row6(run(d=d, target=pd.Series(y, index=d.index)), "S0")
    assert set(r["observed"]) >= {"plain", "estimated", "true", "estimate_minus_true"}
    assert r["pass"] == (abs(r["observed"]["estimate_minus_true"]) <= ex.FAIRNESS_TOL)
    biased = d.assign(decision=np.where(young & (y == 0), "decline", d.decision))          # repayers declined
    assert not ex.row6(run(d=biased, target=pd.Series(y, index=d.index)), "S2")["pass"]


def _m8(e_hat, half=0.15, f_hat=0.0):
    rows = []
    for ev in (53, 57):
        for k, v in {"files": 2400, "e_hat": e_hat, "e_lower": e_hat - half, "e_upper": e_hat + half,
                     "f_hat": f_hat, "f_lower": f_hat - 0.05, "f_upper": f_hat + 0.05}.items():
            rows.append((ev, "all", "M8", k, "band", v))
    return pd.DataFrame(rows, columns=["eval_week", "cohort", "monitor", "statistic", "key", "value"])


def test_row7_checks_coverage_the_d213_reading_and_no_m8_alert():
    v = {"e0-f0": run(perf=_m8(0.12)), "e0.3-f0": run(perf=_m8(0.40)), "e0.6-f0": run(perf=_m8(0.70)),
         "e0.3-f0.1": run(perf=_m8(0.38, f_hat=0.09))}
    r = ex.row7(v)
    assert r["pass"] and r["observed"]["covers"]["e0.3-f0.1"]["f"]
    v2 = dict(v, **{"e0.6-f0": run(perf=_m8(0.90))})
    assert not ex.row7(v2)["pass"]                                                          # 0.6 not covered
    v3 = dict(v, **{"e0-f0": run(A((57, "M8", "e_upper", "band", 0, "alert", "fixed")), perf=_m8(0.12))})
    assert not ex.row7(v3)["pass"]


def test_row8_stays_open_until_the_owner_runs_step_8():
    d = pd.DataFrame({"model_version": [ex.SERVED]}, index=["a"])
    assert ex.row8({"S0": run(d=d)}, None)["pass"] is None
    other = pd.DataFrame({"model_version": ["cat_C-s42/policy-a524b440/bundle-000000000000"]}, index=["b"])
    assert ex.row8({"S0": run(d=d), "S1": run(d=other)}, None)["pass"] is False
    assert ex.summary([{"pass": True}, {"pass": False}, {"pass": None}]) == "1 of 3 pass, 1 fail, 1 open"


# ------------------------------------------------------------------------------------- step 6c: the second reading
def test_the_second_reading_maps_folders_not_rules(tmp_path):
    """D234: under `report.second_reading`, the committed rules read <folder>/v2 (and <scenario>/v2/slow) with the
    same log; outside it they read the record."""
    from credit_risk.monitor import report as rpt
    root = tmp_path
    assert rpt.v2_folder(root / "S0", root) == root / "S0" / "v2"
    assert rpt.v2_folder(root / "S0" / "e0-f0", root) == root / "S0" / "e0-f0" / "v2"
    assert rpt.v2_folder(root / "S4" / "slow", root) == root / "S4" / "v2" / "slow"
    for sub, n in (("S0", 1), ("S0/v2", 2)):
        f = root / sub
        f.mkdir(parents=True, exist_ok=True)
        S([(w, "M4", "psi_pd", "", 1, 0.0) for w in range(1, n + 1)]).to_parquet(f / "statistics.parquet")
        A().to_parquet(f / "alerts.parquet")
    assert len(ex.Run.load(root / "S0").stats) == 1
    with rpt.second_reading(root):
        assert len(ex.Run.load(root / "S0").stats) == 2
    assert len(ex.Run.load(root / "S0").stats) == 1                                    # restored


def test_the_comparison_names_what_changed():
    from credit_risk.monitor import report as rpt
    a = {"row": 7, "scenario": "S0", "pass": False, "observed": {"m8_alerts": 1, "parts": {"x": True, "y": False}}}
    b = {"row": 7, "scenario": "S0", "pass": True, "observed": {"m8_alerts": 0, "parts": {"x": True, "y": True}}}
    c = {"row": 1, "scenario": "S0", "pass": False, "observed": {"episodes": 2, "keys": ["a", "b"]}}
    d = {"row": 1, "scenario": "S0", "pass": False, "observed": {"episodes": 2, "keys": ["a"]}}
    one, two = rpt.compare([a, c], [b, d])
    assert "record **FAIL**, second reading **pass**" in one and "y **FAIL** → **pass**" in one
    assert "m8_alerts 1 → 0" in one and "keys 2 → 1 items" in two and "episodes" not in two


def test_incident_impact_counts_transitions_and_prices_them():
    """Step 7: impact on hand-made decisions; contributions as `policy.metrics.contributions` with the served
    economics (approve: margin on repayers, LGD on defaulters; decline: nothing)."""
    from credit_risk.monitor import incident as inc
    from credit_risk.monitor import performance as perf
    e = perf.policy_economics({"economics": {"margin": 0.12, "lgd": 0.6, "review_cost": 0.003, "catch_rate": 0.3},
                               "false_decline": 0.0, "catch_model": "risk_scaled"})
    a = pd.DataFrame({"applicant_id": [1, 2, 3, 4], "amount": 1000.0, "target": [0, 1, 0, 0],
                      "base_decision": ["approve", "decline", "approve", "approve"],
                      "decision": ["decline", "approve", "approve", "approve"],
                      "base_pd": [0.05, 0.3, 0.05, 0.05], "pd": [0.3, 0.1, 0.05, 0.05],
                      "base_route": "below_cutoff", "route": "below_cutoff"})
    x = inc.impact(a, e)
    assert x["changed"] == 2 and x["transitions"]["approve->decline"] == 1 and x["transitions"]["decline->approve"] == 1
    assert x["newly_approved"] == 1 and x["defaults_among_newly_approved"] == 1
    assert x["newly_declined"] == 1 and x["repayers_among_newly_declined"] == 1
    # with full records: 3 repayers approved (+120 each); as sent: 2 repayers (+120 each) and a default (-600)
    assert x["contribution"]["change_total"] == -720.0
    assert x["contribution"]["change_per_1000_principal"] == -180.0
    assert inc._weeks([9, 10, 11, 13]) == "weeks 9-11, 13" and inc._weeks([18]) == "week 18"
