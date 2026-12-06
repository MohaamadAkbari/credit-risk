"""Phase 7 decision policy (ADR 0012, D111-D117) on synthetic data: review economics, band selection, conformal zone,
expected outcomes, metrics, experiments, the test-fold guard, and the reason-group names."""
import json
import math

import numpy as np
import pytest
import yaml

from credit_risk.policy import experiments as ex
from credit_risk.policy import metrics as mt
from credit_risk.policy import rules as r
from credit_risk.policy.data import PolicyData, fold_ids

E = r.PolicyEconomics(margin=0.12, lgd=0.6, review_cost=0.003, catch_rate=0.3)


def _data(n=40_000, seed=0) -> PolicyData:
    rng = np.random.default_rng(seed)
    p = 1 / (1 + np.exp(-rng.normal(-2.5, 1.0, n)))
    y = (rng.random(n) < p).astype(int)
    return PolicyData("oof", np.arange(n), p, y, rng.lognormal(12, 0.6, n), rng.uniform(6, 36, n),
                      rng.random(n) < 0.15, rng.choice(["<25", "25-34", "35-44", "45-54", "55-64", "65+"], n),
                      rng.choice(["F", "M"], n), rng.choice(["Cash loans", "Revolving loans"], n),
                      flagged=rng.random(n) < 0.01)


# ------------------------------------------------------------------------------------------------------- economics
def test_break_even_and_the_value_of_review_match_the_formulation_report():
    assert E.break_even == pytest.approx(0.12 / 0.72)
    p = np.array([0.0167, 0.10, 0.2167])
    approve = r.base_approve(p, E.break_even)
    g = r.review_gain(p, approve, E.margin, E)
    # below the cutoff review beats approval from c / (e L) = 1.67%; above it beats declining up to 21.7%
    assert g[0] == pytest.approx(0.0, abs=2e-5) and g[1] > 0 and g[2] == pytest.approx(0.0, abs=2e-4)
    assert r.review_gain(np.array([0.3]), np.array([False]), E.margin, E)[0] < 0


def test_false_declines_and_review_cost_lower_the_value_of_a_review():
    p, a = np.array([0.15]), np.array([True])
    base = r.review_gain(p, a, E.margin, E)[0]
    assert r.review_gain(p, a, E.margin, E.with_(false_decline=0.1))[0] < base
    assert r.review_gain(p, a, E.margin, E.with_(review_cost=0.01))[0] < base


def test_economics_load_from_the_project_config():
    e = r.PolicyEconomics.load()
    assert (e.margin, e.lgd, e.review_cost, e.catch_rate, e.false_decline) == (0.12, 0.6, 0.003, 0.3, 0.0)


# ------------------------------------------------------------------------------------------------------------ band
def test_band_takes_forced_files_first_then_the_largest_positive_gain():
    g = np.array([5.0, 4.0, 3.0, -1.0, 2.0, 1.0, 0.5, 9.0, -2.0, 0.1])
    forced = np.zeros(10, bool)
    forced[8] = True                                    # a forced file with a negative gain still goes first (D116)
    band, thr = r.select_band(g, 0.4, forced)
    assert band.sum() == 4 and band[8] and band[7] and band[0] and band[1] and thr == 4.0
    band0, _ = r.select_band(g, 1.0)
    assert not band0[3] and not band0[8]                 # never review a file with no positive gain
    assert band0.sum() == 8


def test_a_frozen_band_reproduces_on_the_same_data():
    d = _data()
    pol = ex.three_way(d, E, E.break_even, 0.05)
    again = r.apply_band(pol["gain"], pol["threshold"])
    assert np.array_equal(again, pol["band"]) and pol["band"].mean() == pytest.approx(0.05, abs=1 / len(d))


def test_codes_put_the_band_over_the_base_decision():
    c = r.codes(np.array([True, False, True, False]), np.array([False, False, True, True]))
    assert c.tolist() == [r.APPROVE, r.DECLINE, r.REVIEW, r.REVIEW]


# ------------------------------------------------------------------------------------------------------- conformal
def test_conformal_thresholds_cover_each_class_at_one_minus_alpha():
    d = _data(n=100_000, seed=1)
    lo, hi = r.conformal_thresholds(d.p, d.y, 0.1)
    assert np.mean(d.p[d.y == 1] >= lo) >= 0.9 and np.mean(d.p[d.y == 0] <= hi) >= 0.9
    c = r.conformal_codes(d.p, lo, hi)
    assert set(np.unique(c)) <= {r.APPROVE, r.REVIEW, r.DECLINE}


def test_conformal_zone_is_sized_to_the_capacity():
    d = _data(seed=2)
    c = r.conformal_for_capacity(d.p, d.y, 0.05)
    assert c["review_share"] == pytest.approx(0.05, abs=0.002) and c["lo"] <= c["hi"]


# --------------------------------------------------------------------------------------------------------- metrics
def test_reviewer_outcomes_are_taken_in_expectation():
    code = np.array([r.APPROVE, r.REVIEW, r.REVIEW, r.DECLINE])
    y = np.array([1, 0, 1, 1])
    e = E.with_(false_decline=0.1)
    profit, appr = mt.contributions(code, y, np.full(4, 100.0), e)
    assert profit.tolist() == pytest.approx([-60.0, 100 * (0.9 * 0.12 - 0.003), 100 * (-0.7 * 0.6 - 0.003), 0.0])
    assert appr.tolist() == pytest.approx([1.0, 0.9, 0.7, 0.0])


def test_summary_of_approving_everyone_has_zero_lift_and_ratios_of_one():
    d = _data()
    s = ex.summarize(d, np.full(len(d), r.APPROVE), E)
    assert s["lift"] == pytest.approx(0) and s["declined"] == 0 and s["reviewed"] == 0
    assert s["age_band"]["repayer_ratio"] == pytest.approx(1) and s["thin_approval_ratio"] == pytest.approx(1)


def test_gates_read_the_age_fallback():
    s = {"lift": 0.12, "default_auto_approved": 0.05, "thin_profit_amount": 1, "thin_approve_all_amount": 0,
         "thin_approval_ratio": 0.95, "gender": {"repayer_ratio": 0.9}, "age_band": {"repayer_ratio": 0.77},
         "declined": 0.11}
    t = {"min_lift": 0.1, "max_default_approved": 0.065, "min_thin_approval_ratio": 0.92, "min_repayer_ratio": 0.8}
    g = mt.gates(s, t, 0.75, 0.10)
    assert g["age_d73"] == "fallback" and g["decline_cap_d14"] is False and g["lift_d12"] is True
    s["age_band"]["repayer_ratio"] = 0.70
    assert mt.gates(s, t, 0.75)["age_d73"] == "fail"


def test_bootstrap_interval_contains_the_point_estimate():
    d = _data(n=20_000)
    code = np.where(d.p < E.break_even, r.APPROVE, r.DECLINE)
    prof, appr = mt.contributions(code, d.y, d.amount, E)
    base, _ = mt.contributions(np.full(len(d), r.APPROVE), d.y, d.amount, E)
    ci = mt.bootstrap({"x": (prof, appr, base)}, d.y, d.amount, d.age_band, d.gender, n_rep=200)["x"]
    lift = prof.sum() / base.sum() - 1
    assert ci["lift"][0] <= lift <= ci["lift"][1]
    lo, hi = mt.paired_difference((prof, appr), (base, np.ones(len(d))), d.y, n_rep=200)
    assert lo <= lift <= hi


# ----------------------------------------------------------------------------------------------------- experiments
def test_capacity_zero_is_the_two_way_policy_and_the_band_pays_when_reviewers_catch_defaults():
    d = _data()
    rows = ex.e1_capacity(d, E, {"capacity": [0.0, 0.1, 0.05]})["rows"]
    two = ex.summarize(d, np.where(d.p < E.break_even, r.APPROVE, r.DECLINE), E)
    assert rows[0]["profit_amount"] == pytest.approx(two["profit_amount"]) and rows[0]["reviewed"] == 0
    assert rows[-1]["profit_amount"] > rows[0]["profit_amount"]


def test_profit_optimal_cutoff_of_calibrated_predictions_is_near_the_break_even():
    d = _data(n=200_000, seed=3)
    m = ex.e4_curve(d, E, {"cutoff": [0.05, 0.35, 0.0025], "marks": [0.10]})["marks"]
    assert abs(m["profit_optimal"] - E.break_even) < 0.02
    assert np.mean(d.p >= m["decline_0.10"]) <= 0.10


def test_break_even_catch_rate_is_where_the_band_stops_paying():
    d = _data()
    cfg = {"capacity": 0.05, "catch_rate": [0.0, 0.6, 0.05], "false_decline": [0.0], "review_cost": [0.003],
           "honesty": {"result_if_break_even_at_most": 0.15}}
    out = ex.e3_reviewer(d, E, cfg)
    e_star = out["break_even"][0]["break_even_catch_rate"]
    rows = [x for x in out["rows"]]
    below = [x["band_gain"] for x in rows if x["catch_rate"] < e_star - 0.05]
    above = [x["band_gain"] for x in rows if x["catch_rate"] > e_star + 0.05]
    assert all(v < 0 for v in below) and all(v > 0 for v in above)
    assert ex.verdict(0.06, 0.15, 0.3) == "result" and ex.verdict(0.2, 0.15, 0.3) == "bet"
    assert ex.verdict(0.35, 0.15, 0.3) == "not used"


def test_decline_cap_cutoff_meets_the_cap():
    d = _data()
    t = ex._cap_cutoff(d, E, 0.10, 0.05, d.flagged)
    code = ex.three_way(d, E, t, 0.05, forced=d.flagged)["code"]
    assert 1 - mt.contributions(code, d.y, d.amount, E)[1].mean() <= 0.10 + 1e-9 and t > E.break_even


def test_thin_file_rule_and_d53_only_use_bureau_status_and_risk():
    d = _data()
    rows = ex.e7_thin(d, E, {"delta": [0.0, 0.05], "capacity": 0.05})
    assert rows[1]["thin_approval_ratio"] >= rows[0]["thin_approval_ratio"]
    out = ex.d53(d, E, 0.05)
    assert out["flagged"] == int((d.flagged & (d.p >= E.break_even)).sum())


def test_policy_decisions_do_not_depend_on_age_or_gender():
    """D112: shuffling the audit columns changes how a policy is judged, never what it decides."""
    d = _data()
    a = ex.three_way(d, E, 0.18, 0.05, forced=d.flagged)["code"]
    rng = np.random.default_rng(9)
    d.age_band, d.gender = rng.permutation(d.age_band), rng.permutation(d.gender)
    assert np.array_equal(a, ex.three_way(d, E, 0.18, 0.05, forced=d.flagged)["code"])


# ----------------------------------------------------------------------------------------------- guard and config
def test_the_test_fold_cannot_be_loaded_by_the_policy_code():
    with pytest.raises(PermissionError):
        fold_ids("test")


def test_phase7_config_matches_adr_0012():
    cfg = yaml.safe_load(open("configs/phase7.yaml"))
    assert cfg["model"] == "cat_C" and cfg["fallback_age_ratio"] == 0.75
    assert cfg["experiments"]["E3"]["honesty"]["result_if_break_even_at_most"] == 0.15
    assert cfg["reviewer"]["false_decline"] == 0.0 and cfg["d53"]["rule"] in ("review", "decline_with_shown_reasons")


def test_every_feature_is_in_a_named_reason_group():
    """D117: no feature is its own group; hidden groups are flagged show: false and have no applicant-facing use."""
    from credit_risk.models.baselines import reason_maps
    cfg = yaml.safe_load(open("configs/reason_codes.yaml"))
    manifest = json.load(open("configs/feature_manifest.json"))
    group, shown, _ = reason_maps(cfg, manifest)
    feats = [f for b in manifest["blocks"].values() for f in b["features"]]
    assert all(f in group for f in feats)
    for g in ("household", "contact_details", "documents", "id_document", "education", "credit_bureau_history"):
        assert shown[g] is False
    named = {g for g, v in cfg["groups"].items() if v.get("reason")}
    assert {group[f] for f in feats} - {"hidden"} <= named


def test_rounding_helpers_handle_infinity():
    assert math.isinf(r.select_band(np.array([-1.0, -2.0]), 1.0)[1])


def test_policy_test_refuses_without_a_frozen_policy_and_a_second_time(tmp_path):
    from credit_risk.policy.final import fingerprint, guard
    with pytest.raises(SystemExit, match="frozen_policy"):
        guard({"frozen_policy": None}, tmp_path / "r.json")
    body = {"model": "cat_C", "cutoff": 0.18}
    cfg = {"model": "cat_C", "frozen_policy": {**body, "fingerprint": fingerprint(body)}}
    (tmp_path / "r.json").write_text(json.dumps({"date": "2026-12-20", "policy_sha256": "abc"}))
    clean = lambda: {"commit": "abc", "dirty": False}  # noqa: E731
    mac = lambda: "Darwin"  # noqa: E731
    with pytest.raises(SystemExit, match="no second look"):
        guard(cfg, tmp_path / "r.json", git=clean, attempt=tmp_path / "a.json", system=mac)
    assert guard(cfg, tmp_path / "none.json", git=clean, attempt=tmp_path / "a.json", system=mac)["cutoff"] == 0.18


# ------------------------------------------------------------------------------------- manager review, D123-D125
def test_risk_scaled_catch_rate_falls_below_the_cutoff_and_is_flat_above():
    rs = E.with_(catch_model="risk_scaled")
    p = np.array([0.0, E.break_even / 2, E.break_even, 0.4])
    assert rs.catch(p).tolist() == pytest.approx([0.0, 0.15, 0.3, 0.3])
    assert E.catch(p) == 0.3
    with pytest.raises(ValueError):
        rs.catch()
    # reviewing a safe file is worth less when reviewers catch less there; above the cutoff nothing changes
    a = np.array([True, False])
    q = np.array([0.08, 0.2])
    g_flat, g_rs = r.review_gain(q, a, E.margin, E), r.review_gain(q, a, E.margin, rs)
    assert g_rs[0] < g_flat[0] and g_rs[1] == pytest.approx(g_flat[1])


def test_risk_scaled_outcomes_use_each_files_pd():
    rs = E.with_(catch_model="risk_scaled")
    code, y, p = np.array([r.REVIEW, r.REVIEW]), np.array([1, 1]), np.array([E.break_even / 2, 0.3])
    profit, appr = mt.contributions(code, y, np.full(2, 100.0), rs, p=p)
    assert appr.tolist() == pytest.approx([0.85, 0.7])
    assert profit.tolist() == pytest.approx([100 * (-0.85 * 0.6 - 0.003), 100 * (-0.7 * 0.6 - 0.003)])


def test_band_split_adds_up_to_the_band():
    d = _data()
    pol = ex.three_way(d, E, E.break_even, 0.05)
    s = ex.band_split(d, pol, E)
    assert s["approve_side"]["value"] + s["decline_side"]["value"] == pytest.approx(s["value"])
    assert s["approve_side"]["share_of_band"] + s["decline_side"]["share_of_band"] == pytest.approx(1.0)
    assert s["approve_side"]["pd_range"][1] < E.break_even <= s["decline_side"]["pd_range"][0]


def test_e3b_moves_the_band_towards_the_cutoff_and_applies_d123s_rule():
    d = _data(n=60_000, seed=4)
    out = ex.e3b(d, E, {"capacity": 0.05, "false_decline": 0.05, "keep_at_least": 0.5})
    sh = out["shape"]
    assert sh["risk_scaled_band"]["approve_side"]["pd_range"][0] >= sh["flat_band"]["approve_side"]["pd_range"][0]
    assert out["verdict"] == ("risk_scaled" if out["risk_scaled_value"] >= 0.5 * out["reference_value"] else "bet")
    assert out["primary_catch_model"] in ("flat", "risk_scaled")
    assert {(x["band"], x["valued_with"], x["false_decline"]) for x in out["rows"]} == {
        (b, m, f) for b in ("flat_band", "risk_scaled_band") for m in ("flat", "risk_scaled") for f in (0.0, 0.05)}
    strict = ex.e3b(d, E, {"capacity": 0.05, "false_decline": 0.05, "keep_at_least": 10.0})
    assert strict["verdict"] == "bet" and strict["primary_catch_model"] == "flat"


def test_decline_cap_tolerance_applies_only_where_asked():
    s = {"lift": 0.12, "default_auto_approved": 0.05, "thin_profit_amount": 1, "thin_approve_all_amount": 0,
         "thin_approval_ratio": 0.95, "gender": {"repayer_ratio": 0.9}, "age_band": {"repayer_ratio": 0.8},
         "declined": 0.103}
    t = {"min_lift": 0.1, "max_default_approved": 0.065, "min_thin_approval_ratio": 0.92, "min_repayer_ratio": 0.8}
    assert mt.gates(s, t, 0.75, 0.10)["decline_cap_d14"] is False                      # out of fold: the cap exactly
    assert mt.gates(s, t, 0.75, 0.10, cap_tolerance=0.005)["decline_cap_d14"] is True   # validation / test (D124)
    assert mt.gates(s, t, 0.75)["age_d73"] == "pass"                                     # point estimate decides


def test_cache_key_changes_with_any_input(tmp_path):
    from credit_risk.policy.run import cache_key
    files = [tmp_path / n for n in ("economics.yaml", "phase7.yaml")]
    for f in files:
        f.write_text("a: 1\n")
    model = tmp_path / "m.pkl"
    model.write_bytes(b"model")
    code = tmp_path / "code"
    code.mkdir()
    (code / "x.py").write_text("x = 1\n")
    k0 = cache_key(model, files, code)
    assert cache_key(model, files, code) == k0
    files[0].write_text("a: 2\n")
    k1 = cache_key(model, files, code)
    (code / "x.py").write_text("x = 2\n")
    k2 = cache_key(model, files, code)
    model.write_bytes(b"other")
    assert len({k0, k1, k2, cache_key(model, files, code)}) == 4


def test_the_config_names_the_catch_model_or_defers_to_d123():
    from credit_risk.policy.run import primary_catch_model
    e3b = {"primary_catch_model": "risk_scaled"}
    assert primary_catch_model({"reviewer": {"catch_model": "d123"}}, e3b) == "risk_scaled"
    assert primary_catch_model({"reviewer": {"catch_model": "flat"}}, e3b) == "flat"
    cfg = yaml.safe_load(open("configs/phase7.yaml"))
    assert cfg["reviewer"]["catch_model"] == "d123" and cfg["gates"]["decline_cap_tolerance"] == 0.005
    assert cfg["experiments"]["E3b"]["keep_at_least"] == 0.5


def test_policies_without_reviews_need_no_pd_under_a_risk_scaled_catch_rate():
    rs = E.with_(catch_model="risk_scaled")
    profit, appr = mt.contributions(np.array([r.APPROVE, r.DECLINE]), np.array([0, 1]), np.full(2, 100.0), rs)
    assert profit.tolist() == pytest.approx([12.0, 0.0]) and appr.tolist() == [1.0, 0.0]


def test_the_frozen_policy_matches_its_fingerprint_and_the_owner_decisions():
    """D128: the committed frozen policy is intact and says what the owner decided."""
    from credit_risk.policy.final import verify_frozen
    cfg = yaml.safe_load(open("configs/phase7.yaml"))
    econ = r.PolicyEconomics.load()
    pol = verify_frozen(cfg, {"margin": econ.margin, "lgd": econ.lgd, "review_cost": econ.review_cost,
                              "catch_rate": econ.catch_rate})
    assert pol["decline_cap"] == 0.10 and pol["review_capacity"] == 0.05 and pol["d53_rule"] == "review"
    assert pol["false_decline"] == 0.0 and pol["catch_model"] == "risk_scaled" and pol["model"] == "cat_C"
    assert econ.break_even < pol["cutoff"] < 0.2


def test_an_edited_frozen_policy_or_changed_economics_is_refused():
    from credit_risk.policy.final import fingerprint, guard, verify_frozen
    body = {"model": "cat_C", "cutoff": 0.18, "economics": {"margin": 0.12, "lgd": 0.6}}
    pol = {**body, "fingerprint": fingerprint(body)}
    cfg = {"model": "cat_C", "frozen_policy": pol}
    assert verify_frozen(cfg, {"margin": 0.12, "lgd": 0.6}) == pol
    with pytest.raises(SystemExit, match="economics changed"):
        verify_frozen(cfg, {"margin": 0.15, "lgd": 0.6})
    edited = {"model": "cat_C", "frozen_policy": {**pol, "cutoff": 0.17}}
    with pytest.raises(SystemExit, match="fingerprint"):
        verify_frozen(edited)
    with pytest.raises(SystemExit, match="fingerprint"):
        guard(edited)


# ------------------------------------------------------------------------------------- step 6: the confirmation
def test_the_frozen_settings_reproduce_the_tuned_policy_on_the_tuning_data():
    """D111: a cutoff and a gain threshold carried as numbers give back the same decisions where they were tuned."""
    from credit_risk.policy.confirm import apply_frozen
    d = _data()
    rs = E.with_(catch_model="risk_scaled")
    t = ex._cap_cutoff(d, rs, 0.10, 0.05, d.flagged)
    tuned = ex.three_way(d, rs, t, 0.05, forced=d.flagged)
    pol = {"cutoff": t, "band_gain_threshold": tuned["threshold"], "d53_rule": "review"}
    assert np.array_equal(apply_frozen(d, rs, pol)["code"], tuned["code"])


def test_cutoff_for_a_decline_rate_and_the_equal_decline_check():
    from credit_risk.policy.confirm import cutoff_for_decline, equal_decline
    d = _data(n=20_000)
    t = cutoff_for_decline(d.p, 0.10)
    assert np.mean(d.p >= t) == pytest.approx(0.10, abs=1e-4)
    noisy = np.clip(d.p + np.random.default_rng(1).normal(0, 0.01, len(d)), 1e-4, 1)
    out = equal_decline(d, E, 0.10, {"cat_C": d.p, "gbm_C": noisy}, reps=100, seed=42)
    assert out["gbm_C"]["declined"] == pytest.approx(0.10, abs=1e-3)
    lo, hi = out["gbm_C"]["age_diff_ci"]
    assert lo <= out["gbm_C"]["age_diff_vs_cat_C"] <= hi and out["gbm_C"]["verdict"] in ("better", "worse", "level")


def test_a_gap_is_an_out_of_fold_value_outside_validations_interval():
    from credit_risk.policy.confirm import gaps
    base = {"lift": 0.14, "age_band": {"repayer_ratio": 0.79}, "gender": {"repayer_ratio": 0.96}, "declined": 0.10,
            "reviewed": 0.05, "default_auto_approved": 0.05, "auto_approved": 0.85}
    val = {**base, "lift": 0.10, "age_band": {"repayer_ratio": 0.80}}
    ci = {"lift": [0.08, 0.12], "age": [0.78, 0.82], "gender": [0.95, 0.97]}
    g = {x["measure"]: x["gap"] for x in gaps(base, val, ci, 46_133)}
    assert g == {"lift": True, "age_ratio": False, "gender_ratio": False, "declined": False, "reviewed": False,
                 "default_auto_approved": False}


# ------------------------------------------------------------------------------------- step 8: the test-fold code
def _frozen_cfg():
    from credit_risk.policy.final import fingerprint
    body = {"model": "cat_C", "cutoff": 0.18, "economics": {"margin": 0.12, "lgd": 0.6}}
    return {"model": "cat_C", "frozen_policy": {**body, "fingerprint": fingerprint(body)}}


def test_policy_test_refuses_uncommitted_changes_but_a_rehearsal_does_not(tmp_path):
    from credit_risk.policy.final import guard
    dirty = lambda: {"commit": "abc", "dirty": True}  # noqa: E731
    clean = lambda: {"commit": "abc", "dirty": False}  # noqa: E731
    kw = {"attempt": tmp_path / "a.json", "system": lambda: "Darwin"}
    with pytest.raises(SystemExit, match="uncommitted"):
        guard(_frozen_cfg(), tmp_path / "r.json", git=dirty, **kw)
    assert guard(_frozen_cfg(), tmp_path / "r.json", git=clean, **kw)["cutoff"] == 0.18
    assert guard(_frozen_cfg(), tmp_path / "r.json", require_clean=False, git=dirty, attempt=None,
                 allow_platform=True, system=lambda: "Linux")["cutoff"] == 0.18     # the rehearsal's settings


def test_the_reading_follows_d119():
    from credit_risk.policy.final import reading
    gates = {"lift_d12": True, "default_d13": True, "thin_profit_d72": True, "thin_ratio_d72": True,
             "gender_d73": True, "age_d73": "pass", "decline_cap_d14": True, "reasons_d126": True}
    block = {"gates": dict(gates), "summary": {"lift": 0.14}, "ci": {"lift": [0.12, 0.16]}}
    t = {"min_lift": 0.10}
    assert reading(block, [{"measure": "lift", "significant": False}], t)[0].startswith("Every gate passes")
    block["gates"]["age_d73"] = "fallback"
    out = reading(block, [{"measure": "age_ratio", "significant": True}], t)
    assert any("fallback" in x for x in out) and any("age_ratio differs significantly" in x for x in out)
    assert not any(x.startswith("Every gate passes") for x in out)
    block = {"gates": {**gates, "age_d73": "fail"}, "summary": {"lift": 0.09}, "ci": {"lift": [0.07, 0.11]}}
    out = reading(block, [], t)
    assert any("owner decides whether to ship" in x for x in out) and any("age_d73" in x for x in out)


def test_e5_benchmarks_compare_each_policy_with_the_system():
    from credit_risk.policy.confirm import apply_frozen
    from credit_risk.policy.final import benchmarks
    d = _data(n=20_000)
    rs = E.with_(catch_model="risk_scaled")
    pol = {"cutoff": 0.18, "band_gain_threshold": 5_000.0, "d53_rule": "review", "review_capacity": 0.05}
    res = apply_frozen(d, rs, pol)
    prof, appr = mt.contributions(res["code"], d.y, d.amount, rs, p=d.p)
    base = mt.contributions(np.full(len(d), r.APPROVE), d.y, d.amount, rs)[0]
    system = {"profit": prof, "approval": appr, "base": base}
    rng = np.random.default_rng(3)
    sc_p = np.clip(d.p * rng.lognormal(0, 0.4, len(d)), 1e-4, 0.99)     # a weaker ranking
    out = benchmarks(d, rs, pol, {}, system, sc_p, d.p, d.flagged, reps=100, seed=42)
    assert set(out) == {"scorecard_C", "gbm_C", "approve_all"}
    assert out["gbm_C"]["system_over_benchmark"] == pytest.approx(0.0, abs=1e-12)   # same predictions, same policy
    assert out["scorecard_C"]["system_over_benchmark"] > 0 and out["scorecard_C"]["reviewed"] == pytest.approx(0.05,
                                                                                                                abs=1e-4)
    lo, hi = out["scorecard_C"]["system_over_benchmark_ci"]
    assert lo <= out["scorecard_C"]["system_over_benchmark"] <= hi
    assert out["approve_all"]["system_over_benchmark"] == pytest.approx(prof.sum() / base.sum() - 1)


def test_two_sample_differences_allow_for_both_folds_noise():
    from credit_risk.policy.confirm import differences, gaps
    s = {"lift": 0.14, "age_band": {"repayer_ratio": 0.80}, "gender": {"repayer_ratio": 0.967}, "declined": 0.10,
         "reviewed": 0.051, "default_auto_approved": 0.0506, "auto_approved": 0.85}
    t = {**s, "default_auto_approved": 0.0482}
    ci = {"lift": [0.123, 0.157], "age": [0.78, 0.82], "gender": [0.961, 0.973]}
    g = {x["measure"]: x["gap"] for x in gaps(t, s, ci, 46_133)}
    d = {x["measure"]: x for x in differences(t, ci, 46_127, s, ci, 46_133)}
    assert g["default_auto_approved"] is True              # outside validation's own interval ...
    assert d["default_auto_approved"]["significant"] is False   # ... but within the noise of two folds
    assert d["lift"]["difference"] == pytest.approx(0.0) and not d["lift"]["significant"]


# ----------------------------------------------------------------------------------- step 8c: review fixes F1, F4
def test_an_unfinished_attempt_blocks_a_silent_second_look(tmp_path):
    """F1: the attempt is recorded before the test fold is read; a rerun without a result needs a stated reason."""
    from credit_risk.policy.final import guard, record_attempt
    att, res = tmp_path / "test_attempt.json", tmp_path / "test_result.json"
    kw = {"git": lambda: {"commit": "abc1234", "dirty": False}, "attempt": att, "system": lambda: "Darwin"}
    cfg = _frozen_cfg()
    with pytest.raises(SystemExit, match="only for a rerun"):
        guard(cfg, res, after_crash="nothing crashed", **kw)
    pol = guard(cfg, res, **kw)
    record_attempt(att, pol, {"commit": "abc1234"}, None)                # the run crashes after this
    with pytest.raises(SystemExit, match="no silent second look"):
        guard(cfg, res, **kw)
    assert guard(cfg, res, after_crash="out of memory in the benchmarks", **kw)["cutoff"] == 0.18
    attempts = record_attempt(att, pol, {"commit": "def5678"}, "out of memory in the benchmarks")
    assert len(attempts) == 2 and attempts[1]["after_crash"].startswith("out of memory")
    res.write_text("{}")
    with pytest.raises(SystemExit, match="no second look"):                # a result ends it, whatever the reason
        guard(cfg, res, after_crash="again", **kw)


def test_the_single_look_runs_on_macos_unless_allowed(tmp_path):
    """F4 (D104): the reference environment."""
    from credit_risk.policy.final import guard
    kw = {"git": lambda: {"commit": "abc", "dirty": False}, "attempt": tmp_path / "a.json"}
    with pytest.raises(SystemExit, match="reference environment"):
        guard(_frozen_cfg(), tmp_path / "r.json", system=lambda: "Linux", **kw)
    assert guard(_frozen_cfg(), tmp_path / "r.json", system=lambda: "Linux", allow_platform=True, **kw)
    assert guard(_frozen_cfg(), tmp_path / "r.json", system=lambda: "Darwin", **kw)
