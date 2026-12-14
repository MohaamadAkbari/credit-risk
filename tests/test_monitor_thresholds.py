"""Phase 9, step 4 (ADR 0014): thresholds, alerts and episodes, the fast null count. No Kaggle data needed."""
import json

import numpy as np
import pandas as pd
import pytest
import yaml
from test_monitor_stats import POLICY, _decisions, _log, _profile

from credit_risk.monitor import alerts as al
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import nulls
from credit_risk.monitor import thresholds as th


# ---------------------------------------------------------------------------------------------------- max-rank
def test_identical_statistics_act_as_one_and_independent_ones_need_a_stricter_level():
    rng = np.random.default_rng(0)
    x = rng.normal(size=40_000)
    same = th.common_level([x] * 10, 0.06)
    assert same == pytest.approx(0.94, abs=0.002)                              # ten copies of one statistic
    indep = th.common_level([rng.normal(size=40_000) for _ in range(10)], 0.06)
    assert indep == pytest.approx(0.94 ** (1 / 10), abs=0.001)                  # (1 - alpha)^(1/K)
    with_flat = th.common_level([rng.normal(size=40_000) for _ in range(10)] + [np.zeros(40_000)], 0.06)
    assert with_flat == pytest.approx(indep, abs=0.001)                         # a statistic that never moves: no effect
    assert th.ranks(np.array([0.0, 0.0, 0.0])).tolist() == [0.0, 0.0, 0.0]       # ties rank strictly below


def test_lower_levels_are_not_floored_and_missing_ones_are():
    rng = np.random.default_rng(0)
    X = np.stack([0.80 + 0.01 * rng.normal(size=(400, 26)), 0.001 * rng.normal(size=(400, 26)),
                  rng.normal(size=(400, 26))], axis=2)
    keys = [("M6", "estimated_ratio", "age_band", 13, False), ("M2", "missing_change", "X", 1, False),
            ("M4", "psi_pd", "", 1, False)]
    w = th.fit_weekly(X, keys)
    m6, m2 = w["statistics"][0], w["statistics"][1]
    assert m6["direction"] == "lower" and -0.80 < m6["alert"] < -0.75             # alert below about 0.77, not "below 0"
    assert m2["alert"] == th.MISSING_FLOOR                                       # a tiny null spread hits the floor
    s = pd.DataFrame([(20, 13, "M6", "estimated_ratio", "age_band", 0.70, False)], columns=mon.COLUMNS)
    assert al.evaluate(s, {"weekly": w, "reported": [], "fixed": []}).level.tolist() == ["alert"]


def test_directions_and_roles():
    assert al.extremeness([1.0, -2.0], "upper").tolist() == [1.0, -2.0]
    assert al.extremeness([1.0, -2.0], "lower").tolist() == [-1.0, 2.0]
    assert al.extremeness([1.0, -2.0], "both", center=0.5).tolist() == [0.5, 2.5]
    with pytest.raises(ValueError):
        al.extremeness([1.0], "sideways")
    assert th.role(("M3", "psi", "X", 1, True)) == ("family", "upper")
    assert th.role(("M3", "psi", "X", 1, False)) == ("reported", "upper")
    assert th.role(("M2", "missing_change", "X", 1, False)) == ("family", "both")
    assert th.role(("M6", "estimated_ratio", "age_band", 13, False)) == ("family", "lower")
    assert th.role(("M5", "share", "review", 4, False)) == ("family", "upper")
    assert th.role(("M1", "out_of_contract_share", "", 1, False)) == ("keep", None)      # a fixed rule (D207)
    assert th.role(("M5", "share", "approve", 4, False)) == ("drop", None)


def _cfg():
    return {"weekly": {"statistics": [
                {"monitor": "M3", "statistic": "psi", "key": "X", "window": 1, "direction": "upper", "alert": 0.02,
                 "warn": 0.01},
                {"monitor": "M6", "statistic": "estimated_ratio", "key": "age_band", "window": 13,
                 "direction": "lower", "alert": -0.70, "warn": -0.75},
                {"monitor": "M2", "statistic": "missing_change", "key": "X", "window": 1, "direction": "both",
                 "center": 0.0, "alert": 0.05, "warn": 0.02}]},
            "reported": [{"monitor": "M3", "statistic": "psi", "key": "Y", "window": 1, "direction": "upper",
                          "warn": 0.01}],
            "fixed": [{"monitor": "M5", "statistic": "share", "key": "decline", "window": 4, "op": ">", "value": 0.105},
                      {"monitor": "M8", "statistic": "e_upper", "key": "band", "window": 0, "op": "<", "value": 0.075}],
            "monthly": {"statistics": [{"eval_week": 9, "key": "all", "alert": 1.2, "warn": 1.1}]}}


def test_evaluate_reads_each_direction_and_kind():
    s = pd.DataFrame([(1, 1, "M3", "psi", "X", 0.03, True), (2, 1, "M3", "psi", "X", 0.015, True),
                      (13, 13, "M6", "estimated_ratio", "age_band", 0.69, False),
                      (14, 13, "M6", "estimated_ratio", "age_band", 0.80, False),
                      (1, 1, "M2", "missing_change", "X", -0.06, False), (1, 1, "M3", "psi", "Y", 0.5, False),
                      (4, 4, "M5", "share", "decline", 0.11, False)], columns=mon.COLUMNS)
    a = al.evaluate(s, _cfg())
    got = {(r.week, r.statistic, r.level, r.kind) for r in a.itertuples()}
    assert got == {(1, "psi", "alert", "budget"), (2, "psi", "warn", "budget"),
                   (13, "estimated_ratio", "alert", "budget"), (1, "missing_change", "alert", "budget"),
                   (1, "psi", "warn", "reported"), (4, "share", "alert", "fixed")}
    p = pd.DataFrame([(9, "all", "M7", "oe_lower", "all", 1.25), (13, "all", "M7", "oe_lower", "all", 9.0),
                      (9, "all", "M8", "e_upper", "band", 0.05)], columns=["eval_week", "cohort", "monitor",
                                                                           "statistic", "key", "value"])
    m = al.evaluate_monthly(p, _cfg())
    assert set(zip(m.monitor, m.level, m.kind, strict=True)) == {("M7", "alert", "budget"), ("M8", "alert", "fixed")}


def test_episodes_close_after_two_quiet_weeks():
    assert al.episodes([1, 0, 1, 0, 0, 1]) == [(0, 2), (5, 5)]
    assert al.episodes([1, 1, 0, 0, 0]) == [(0, 1)]
    assert al.episodes([0, 0, 1, 1]) == [(2, 3)]                               # still open at the end
    assert al.episodes([0, 0, 0]) == []
    a = pd.DataFrame([(w, "M3", "psi", "X", 1, 0.1, "alert", "budget") for w in (3, 5)],
                     columns=al.ALERT_COLUMNS)
    ep = al.episode_table(a, range(1, 9))
    assert ep[ep.monitor == "any"][["first_week", "last_week", "alert_weeks"]].values.tolist() == [[3, 5, 2]]


def test_config_is_refused_when_changed(tmp_path):
    ref = tmp_path / "reference.json"
    ref.write_text("{}")
    import hashlib
    body = {"reference_sha256": hashlib.sha256(ref.read_bytes()).hexdigest(), "weekly": {"level_alert": 0.99}}
    cfgp = tmp_path / "monitoring.yaml"
    cfgp.write_text(yaml.safe_dump(body | {"fingerprint": al.fingerprint(body)}))
    assert al.load_config(cfgp, ref)["weekly"]["level_alert"] == 0.99
    cfgp.write_text(yaml.safe_dump(body | {"weekly": {"level_alert": 0.5}, "fingerprint": al.fingerprint(body)}))
    with pytest.raises(ValueError, match="fingerprint"):
        al.load_config(cfgp, ref)
    cfgp.write_text(yaml.safe_dump(body | {"fingerprint": al.fingerprint(body)}))
    ref.write_text('{"changed": 1}')
    with pytest.raises(ValueError, match="another reference"):
        al.load_config(cfgp, ref)


def test_thresholds_read_half_a_only():
    halves = pd.DataFrame({"half": ["A", "A", "B"], "TARGET": [0, 1, 0]}, index=[1, 2, 3])
    th.check_half_a([1, 2], halves)
    with pytest.raises(SystemExit, match="half A only"):
        th.check_half_a([1, 3], halves)                                        # half B
    with pytest.raises(SystemExit, match="half A only"):
        th.check_half_a([1, 99], halves)                                       # not in the halves: the test fold


# ------------------------------------------------------------------------------------------------- fast count
def _synthetic(n=600, seed=0):
    rng = np.random.default_rng(seed)
    d = _decisions(n, week=0)
    d["pd"] = rng.uniform(0.01, 0.4, n)
    d["decision"] = np.where(d["pd"] > 0.3, "decline", np.where(d["pd"] > 0.25, "review", "approve"))
    d["route"] = np.where(d["decision"] == "decline", "above_cutoff",
                          np.where(d["decision"] == "review", "band", "below_cutoff"))
    d["reason_groups"] = [("g1",) if x == "decline" and i % 2 else ("g2",) if x == "decline" else ()
                          for i, x in enumerate(d["decision"])]
    d["gender"] = rng.choice(["F", "M", None], n)
    d["age_band"] = rng.choice(["<25", "25-34", "65+"], n)
    d["out_of_contract"] = (rng.random(n) < 0.02).astype(int)
    F = pd.DataFrame({"X": np.where(rng.random(n) < 0.1, np.nan, rng.normal(size=n)).astype("float32"),
                      "NAME_INCOME_TYPE": rng.choice(["Working", "Pensioner", None], n),
                      "NAME_CONTRACT_TYPE": "Cash loans", "BUR_NO_RECORD": rng.choice([0.0, 1.0], n).astype("float32")},
                     index=d.index)
    L = _log(d, F)
    return L, pd.Series((rng.random(n) < d["pd"]).astype(int), index=d.index)


def test_fast_count_equals_the_log_path():
    L, target = _synthetic()
    prof = _profile(L, ["NAME_INCOME_TYPE", "NAME_CONTRACT_TYPE"])
    c = nulls.build_codes(L, prof, target, POLICY)
    idx = nulls.series_rows(np.random.default_rng(1), c.n, 400, weeks=14, per_week=50)
    k2, X2 = mon.stat_matrix(nulls.counts_for(c, idx), prof)
    rows = idx.ravel()
    d = L.decisions.iloc[rows].copy()
    d.index = [f"r{i}" for i in range(len(d))]
    d["request_id"] = [f"p9/n/{w:03d}/{i:06d}" for i, w in enumerate(np.repeat(np.arange(1, 15), 50))]
    F = L.features.iloc[rows].copy()
    F.index = d.index
    k1, X1 = mon.stat_matrix(mon.aggregate(_log(d, F), prof, mon.week_index(d, "replay")), prof)
    assert k1 == k2 and np.array_equal(np.isnan(X1), np.isnan(X2))
    assert np.nanmax(np.abs(X1 - X2)) == 0.0
    assert any(k[:2] == ("M6", "estimated_ratio") for k in k1) and not np.isnan(X2[-1, -1])   # 13-week window exists


def test_fast_m7_counts_every_auto_approved_default_by_the_horizon():
    L, target = _synthetic()
    prof = _profile(L, ["NAME_INCOME_TYPE", "NAME_CONTRACT_TYPE"])
    c = nulls.build_codes(L, prof, target, POLICY)
    idx = nulls.series_rows(np.random.default_rng(2), c.n, 400, weeks=3, per_week=100)
    keys, Ob, E = nulls.m7_for(c, idx, np.random.default_rng(3), [2, 60])
    rows = idx.ravel()
    auto = c.decision[rows] == 0
    assert keys[0] == "all" and Ob[1, 0] == (c.target[rows][auto] == 1).sum()      # every default visible at week 60
    assert E[1, 0] == pytest.approx(c.pd[rows][auto].sum())                       # share visible 1 at the horizon
    assert Ob[0, 0] <= Ob[1, 0] and E[0, 0] < E[1, 0]


def test_frozen_config_on_disk_matches_its_fingerprint_if_present():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    p = root / "configs/monitoring.yaml"
    if not p.exists():
        pytest.skip("no frozen config yet")
    cfg = yaml.safe_load(p.read_text())
    assert al.fingerprint({k: v for k, v in cfg.items() if k != "fingerprint"}) == cfg["fingerprint"]
    assert json.loads((root / "configs/monitoring_reference.json").read_text())       # the reference it names exists


# ------------------------------------------------------------------------------------------------- step 6c (v2)
def _reviewed_band(n=3000, pd_=0.2, arrive=2.0):
    """Reviewed band files scored in week 1, all granted (no reviewer declines), a share pd_ of defaulters whose
    defaults all show by week `arrive`: early arrivals make an immature cohort look as if reviewers caught nobody."""
    from test_monitor_stats import _perf_log

    from credit_risk.monitor import log as mlog
    from credit_risk.monitor import schedule as sch
    d = _decisions(n, week=1, decision="review", route="band", pd_=pd_)
    L0 = _perf_log(d)
    L = mlog.Log(L0.decisions, L0.features, L0.contributions, pd.DataFrame({"outcome": "approve", "reviewer": "t",
                                                                    "created_utc": ""}, index=d.index), "v")
    k = int(n * pd_)
    o = pd.DataFrame({"cohort": 1.0, "granted": True, "default": 0.0, "arrival_week": np.nan,
                      "confirmed_week": 1 + sch.HORIZON_WEEKS}, index=d.index)
    o.iloc[:k, [2, 3]] = [1.0, 1.0 + arrive]
    return L, pd.Series(1, index=d.index), o


def test_m8_never_alerts_on_an_immature_cohort_and_still_can_on_a_matured_one():
    """D233: with matured_only, an evaluation before the horizon reports matured_files 0 and no estimate, so M8
    cannot alert; after it, the same files can. v1 (the record) alerts on the immature evaluation."""
    from credit_risk.monitor import performance as perf
    L, week, o = _reviewed_band()
    draws = {"band": [1.0] * 200}
    cfg = _cfg()
    v1 = perf.performance(L, week, o, POLICY, eval_weeks=[5, 60], c_draws=draws)
    v2 = perf.performance(L, week, o, POLICY, eval_weeks=[5, 60], c_draws=draws, m8_matured_only=True)
    a1, a2 = al.evaluate_monthly(v1, cfg), al.evaluate_monthly(v2, cfg)
    assert 5 in set(a1[a1.monitor == "M8"].week)                                        # the step 6 artefact
    m8 = v2[(v2.monitor == "M8") & (v2.key == "band")]
    assert m8[m8.eval_week == 5].set_index("statistic").value.to_dict() == {"matured_files": 0.0}
    assert set(a2[a2.monitor == "M8"].week) == {60}                                      # matured: it can alert
    assert m8[(m8.eval_week == 60) & (m8.statistic == "matured_files")].value.item() == 3000
    pd.testing.assert_frame_equal(v1[v1.monitor != "M8"].reset_index(drop=True),        # nothing else changes
                                  v2[v2.monitor != "M8"].reset_index(drop=True))


def test_three_level_rows_draw_a_star_first_and_keep_v1_draws():
    rng = np.random.default_rng(3)
    a_star, idx = nulls.three_level_rows(rng, 1000, 1200, weeks=4, per_week=50)
    assert len(a_star) == 1000 and idx.shape == (4, 50) and set(idx.ravel()) <= set(a_star)
    r1, r2 = np.random.default_rng(5), np.random.default_rng(5)
    assert np.array_equal(nulls.series_rows(r1, 1000, 1200, levels=3, weeks=4, per_week=50),
                          nulls.three_level_rows(r2, 1000, 1200, weeks=4, per_week=50)[1])
    r1, r2 = np.random.default_rng(6), np.random.default_rng(6)                        # v1's draws are unchanged
    pool = r2.integers(0, 1000, 1200)
    assert np.array_equal(nulls.series_rows(r1, 1000, 1200, weeks=4, per_week=50),
                          pool[r2.integers(0, 1200, (4, 50))])


def test_the_three_level_null_is_wider_than_the_two_level_one():
    """D232 on a mean: the spread of a week's mean around the reference sample's mean, with A's own noise counted."""
    rng = np.random.default_rng(11)
    x = rng.normal(size=2000)
    def sd(levels):
        g = np.random.default_rng(12)
        return np.std([x[nulls.series_rows(g, len(x), len(x), levels=levels, two_level=levels == 2, weeks=1,
                                           per_week=4000)].mean() - x.mean() for _ in range(1500)])
    assert sd(3) / sd(2) == pytest.approx(np.sqrt(5 / 3), rel=0.1)          # var: 1/2000 + 1/2000 + 1/4000 vs 1/2000 + 1/4000


def test_c_of_is_observed_over_predicted_per_route():
    c = nulls.Codes(n=4, decision=np.array([1, 1, 1, 0]), route=np.array([1, 1, 2, 0]), top=None, top_levels=[],
                    pd=np.array([0.2, 0.3, 0.5, 0.1]), pd_bin=None, pd_k=0, ooc=None, reasonless=None, fbin=None,
                    feat_k=[], feat_names=[], groups={}, target=np.array([1, 0, 0, 1]), segs=[], s=None)
    assert nulls.c_of(c, np.arange(4)) == {"band": pytest.approx(2.0), "missing_bureau_history": 0.0}
    assert nulls.c_of(c, np.array([0, 0, 1])) == {"band": pytest.approx(2 / 0.7)}


def test_v2_config_is_frozen_on_half_a_and_leaves_v1_alone():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    p1, p2 = root / "configs/monitoring.yaml", root / "configs/monitoring_v2.yaml"
    if not p2.exists():
        pytest.skip("no configs/monitoring_v2.yaml")
    c1, c2 = yaml.safe_load(p1.read_text()), yaml.safe_load(p2.read_text())
    assert c1["fingerprint"].startswith("7053dd9a") and "matured_only" not in c1["m8"]            # the record
    body = {k: v for k, v in c2.items() if k != "fingerprint"}
    assert al.fingerprint(body) == c2["fingerprint"] and c2["version"] == "v2"
    assert c2["null"]["levels"] == 3 and c2["m8"]["matured_only"] is True
    assert c2["reference_sha256"] == c1["reference_sha256"]                         # half A's reference, as v1
    assert c2["budget"] == c1["budget"] and c2["fixed"] == c1["fixed"]               # step 4's settings, unchanged
    assert c2["null"]["calibration_weeks"] == c1["null"]["calibration_weeks"]
    v = c2["validation"]
    assert v["false_alerts_per_13_weeks_all_monitors"] <= 1.0 and 0.04 < v["alert_week_share"]["weeks_13_26"] < 0.08
