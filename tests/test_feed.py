"""Phase 10, step 2 (ADR 0015, D282): the outcome feed. R2.2: every refusal, by hand; and the feed path gives the
simulated path's numbers exactly. No Kaggle data needed."""
import json

import numpy as np
import pandas as pd
import pytest
from test_monitor_stats import POLICY, _decisions, _perf_log

from credit_risk.monitor import feed as fd
from credit_risk.monitor import outcomes as oc
from credit_risk.monitor import performance as perf
from credit_risk.monitor import schedule as sch

H = sch.HORIZON_WEEKS


def _book():
    """d0-d3 approved in week 2; d4 reviewed and approved, d5 reviewed and declined, d6 reviewed and not yet decided;
    d7 declined."""
    d = pd.concat([_decisions(4, week=2), _decisions(3, week=2, decision="review", route="band", start=4),
                   _decisions(1, week=2, decision="decline", start=7)])
    reviews = pd.DataFrame({"outcome": ["approve", "decline"], "reviewer": "r", "created_utc": ""},
                           index=["d4", "d5"])
    week = pd.Series(2, index=d.index)
    return d, reviews, week


def _events(rows):
    return pd.DataFrame(rows, columns=["decision_id", "event", "event_week", "source"])


def test_every_refusal_has_its_reason_and_valid_events_pass():
    d, rv, week = _book()
    ev = _events([
        ("d0", "default", 5.0, "a"),            # valid
        ("d1", "repaid_12m", 2 + H, "a"),       # valid: exactly 12 months after the decision
        ("d2", "charged_off", 5.0, "a"),        # unknown_event
        ("d3", "default", np.nan, "a"),         # missing_time
        ("zz", "default", 5.0, "a"),            # unknown_decision
        ("d5", "default", 5.0, "a"),            # not_granted: the reviewer declined
        ("d6", "default", 5.0, "a"),            # not_granted: no reviewer outcome yet
        ("d7", "default", 5.0, "a"),            # not_granted: declined at scoring
        ("d4", "default", 1.0, "a"),            # before_decision (week 2)
        ("d4", "repaid_12m", 2 + H - 1, "a"),   # repaid_before_horizon
        ("d0", "default", 6.0, "b"),            # second_event
        ("d1", "default", 3 + H, "b"),          # default_after_repayment
    ])
    acc, ref = fd.validate(ev, d, rv, week)
    assert acc[["decision_id", "event"]].values.tolist() == [["d0", "default"], ["d1", "repaid_12m"]]
    assert ref["reason"].tolist() == ["unknown_event", "missing_time", "unknown_decision", "not_granted",
                                      "not_granted", "not_granted", "before_decision", "repaid_before_horizon",
                                      "second_event", "default_after_repayment"]
    assert set(ref["reason"]) == set(fd.REASONS)


def test_the_earliest_event_wins_whatever_the_file_order():
    d, rv, week = _book()
    ev = _events([("d0", "default", 9.0, "late"), ("d0", "default", 4.0, "early")])
    acc, ref = fd.validate(ev, d, rv, week)
    assert acc["source"].tolist() == ["early"] and ref["reason"].tolist() == ["second_event"]
    assert ref["source"].tolist() == ["late"]


def test_to_outcomes_marks_unknown_and_ignores_files_no_longer_granted():
    d, rv, week = _book()
    acc = _events([("d0", "default", 5.0, "a"), ("d1", "repaid_12m", 2 + H, "a")])
    o = fd.to_outcomes(acc, d, rv, week)
    assert list(o.columns) == fd.OUTCOME_COLUMNS
    assert o.loc["d0", "default"] == 1 and o.loc["d0", "arrival_week"] == 5.0 and np.isnan(o.loc["d0", "confirmed_week"])
    assert o.loc["d1", "default"] == 0 and o.loc["d1", "confirmed_week"] == 2 + H
    assert np.isnan(o.loc["d2", "default"]) and o.loc["d2", "granted"]             # granted, no outcome yet
    assert not o.loc["d5", "granted"] and np.isnan(o.loc["d5", "default"])


def test_the_feed_gives_the_simulated_outcome_table_and_monitors_exactly():
    d = pd.concat([_decisions(3000, week=w, start=3000 * w) for w in range(1, 5)]
                  + [_decisions(40, week=2, decision="review", route="band", start=20000)])
    d["pd"] = np.linspace(0.02, 0.4, len(d))
    rv = pd.DataFrame({"outcome": ["approve", "decline"] * 20, "reviewer": "r", "created_utc": ""},
                      index=[f"d{i}" for i in range(20000, 20040)])
    week = pd.Series([int(r.split("/")[2]) for r in d["request_id"]], index=d.index)
    target = pd.Series((np.random.default_rng(0).random(len(d)) < d["pd"]).astype(int), index=d.index)
    L = _perf_log(d)
    for schedule in sch.SCHEDULES:
        o = oc.simulate(d, week, target, rv, schedule, seed=7, scenario="t")
        acc, ref = fd.validate(fd.events_from_outcomes(o, "sim"), d, rv, week)
        assert ref.empty
        o_feed = fd.to_outcomes(acc, d, rv, week)
        pd.testing.assert_frame_equal(o_feed, o)
        pd.testing.assert_frame_equal(perf.performance(L, week, o_feed, POLICY), perf.performance(L, week, o, POLICY))


def test_matured_files_without_an_outcome_are_counted_and_left_out():
    d = _decisions(1000, week=0, pd_=0.1)
    L = _perf_log(d)
    week = pd.Series(0, index=d.index)
    o = pd.DataFrame({"cohort": 0.0, "granted": True, "default": 0.0, "arrival_week": np.nan,
                      "confirmed_week": H}, index=d.index)
    o.iloc[:100, [2, 3]] = [1.0, 2.0]
    full = perf.performance(L, week, o, POLICY, eval_weeks=[60])
    assert not (full.key == "granted_matured_no_outcome").any()                  # a simulated table never has it
    gap = o.copy()
    gap.iloc[100:300, 2] = np.nan                                                # 200 repayments not sent yet
    gap.iloc[100:300, 4] = np.nan
    t = perf.performance(L, week, gap, POLICY, eval_weeks=[60])
    t = t[t.cohort == "all"].set_index(["monitor", "statistic", "key"]).value
    assert t[("M7", "files", "granted_matured_no_outcome")] == 200
    assert t[("M7", "files", "granted_matured")] == 800
    m9 = perf.profit_per_1000(d.iloc[np.r_[0:100, 300:1000]], gap.iloc[np.r_[0:100, 300:1000]],
                              perf.policy_economics(POLICY))
    assert t[("M9", "profit_per_1000_realised", "matured")] == pytest.approx(m9["realised"])


def test_live_events_are_read_on_the_log_s_week_scale():
    d, rv, _ = _book()
    week = pd.Series(2000, index=d.index)                                        # 2000 weeks after 1970-01-05
    t0 = fd.MONDAY0 + pd.Timedelta(weeks=2000)
    ev = pd.DataFrame({"decision_id": ["d0", "d1"], "event": ["default", "default"],
                       "event_utc": [(t0 + pd.Timedelta(days=10)).isoformat(), "not a time"], "source": "bureau"})
    acc, ref = fd.validate(ev, d, rv, week, mode="live")
    assert acc["event_week"].iloc[0] == pytest.approx(2000 + 10 / 7)
    assert ref["reason"].tolist() == ["missing_time"]


def test_ingest_writes_its_files_and_a_feed_is_refused_against_another_log(tmp_path):
    d, rv, week = _book()
    d["request_id"] = [f"p9/t/{2:03d}/{i:06d}" for i in range(len(d))]
    L = _perf_log(d)
    L.reviews = rv
    ev = _events([("d0", "default", 5.0, "a"), ("zz", "default", 5.0, "a")])
    ev.to_csv(tmp_path / "events.csv", index=False)
    meta = fd.ingest(tmp_path / "log.sqlite", fd.read_events(tmp_path / "events.csv"), tmp_path / "f", L=L)
    assert meta["accepted"] == 1 and meta["refused"]["unknown_decision"] == 1
    assert json.loads((tmp_path / "f" / "feed.json").read_text())["log_sha256"] == fd.log_fingerprint(d)
    assert fd.load(tmp_path / "f", d)["decision_id"].tolist() == ["d0"]
    with pytest.raises(SystemExit, match="another log"):
        fd.load(tmp_path / "f", d.iloc[:-1])


def test_the_stored_comparison_allows_float_noise_only():
    from credit_risk.monitor.feed_report import close
    old = pd.DataFrame({"week": [1, 2], "key": ["a", "b"], "value": [0.5, np.nan]})
    assert close(old.copy(), old) == {"same": True, "max_rel_diff": 0.0}
    noise = old.assign(value=[0.5 * (1 + 1e-14), np.nan])
    assert close(noise, old)["same"] and close(noise, old)["max_rel_diff"] == pytest.approx(1e-14, rel=1e-3)
    assert not close(old.assign(value=[0.5 * (1 + 1e-6), np.nan]), old)["same"]      # a real difference
    assert not close(old.assign(value=[0.5, 1.0]), old)["same"]                       # NaN against a number
    assert not close(old.assign(key=["a", "c"]), old)["same"]                         # another key: another alert
    assert not close(old.iloc[:1], old)["same"]                                       # a missing row
