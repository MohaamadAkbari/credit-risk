"""Phase 9, step 5 (ADR 0014): scenarios, the replay harness, simulated reviewers. No Kaggle data needed: the harness
runs on the synthetic bundle of scripts/synthetic_bundle.py with synthetic applicants (credit_risk.monitor.selfcheck)."""
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from _require import require

from credit_risk.monitor import log as mlog
from credit_risk.monitor import replay as rp
from credit_risk.monitor import scenarios as scn

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------------ pure functions
def test_week_selection_is_seeded_and_with_replacement():
    sc = scn.Scenario("t", "half_b", seed=1, weeks=3, per_week=500, singles=10)
    pool = np.arange(100, 400)
    a, b = sc.week_ids(pool, 1), sc.week_ids(pool, 1)
    assert np.array_equal(a, b) and not np.array_equal(a, sc.week_ids(pool, 2))
    assert len(a) == 500 and len(set(a)) < 500 and set(a) <= set(pool)               # repeats: with replacement
    other = scn.Scenario("t2", "half_b", seed=1, weeks=3, per_week=500)               # the name is in the seed
    assert not np.array_equal(a, other.week_ids(pool, 1))
    with pytest.raises(ValueError):
        scn.Scenario("t", "the_test_fold", seed=1, weeks=1)
    with pytest.raises(SystemExit, match="unknown scenario"):
        scn.get("S9")


def test_request_ids_round_trip_and_bad_ones_are_refused():
    rid = rp.request_id("smoke", 7, 42)
    assert rid == "p9/smoke/007/00042" and rp.parse_request_id(rid) == ("smoke", 7, 42)
    assert mlog.REPLAY_ID.match(rid)["week"] == "007"                                  # the monitor reads the same week
    for bad in ("p9/smoke/7/42", "p9/smoke/007", "api-check"):
        with pytest.raises(ValueError):
            rp.parse_request_id(bad)
    with pytest.raises(ValueError):
        rp.request_id("a/b", 1, 0)
    assert rp.parse_variant("e0.3-f0") == (0.3, 0.0) and rp.parse_variant("e0-f0.1") == (0.0, 0.1)
    with pytest.raises(ValueError):
        rp.parse_variant("e1.5-f0")


def test_packing_keeps_requests_valid_and_the_latency_slice_alone():
    rng = np.random.default_rng(0)
    for n, k in ((2000, 100), (377, 13), (250, 0)):
        ids = rng.integers(0, 60, n)                                                     # many repeats
        singles = set(rng.choice(n, k, replace=False).tolist())
        reqs = rp.pack(ids, singles)
        assert sorted(i for r in reqs for i in r["ids"]) == sorted(ids.tolist())
        assert sum(r["single"] for r in reqs) == k and all(len(r["ids"]) == 1 for r in reqs if r["single"])
        batches = [r["ids"] for r in reqs if not r["single"]]
        assert all(1 < len(b) <= rp.PER_REQUEST and len(set(b)) == len(b) for b in batches)  # no repeat, never 1


def test_scenario_source_refuses_applicants_outside_half_b():
    src = rp.HalfB.__new__(rp.HalfB)                                                     # no data: just the guard
    src.pool = np.array([5, 6, 7])
    src.check([5, 7, 7])
    with pytest.raises(SystemExit, match="D176"):
        src.check([5, 8])


def test_real_halves_refuse_half_a_and_test_fold_ids():
    from credit_risk.monitor.halves import MANIFEST
    if not Path(MANIFEST).exists() or not (ROOT / "data/processed/split.parquet").exists():
        pytest.skip("needs the halves and the split (Kaggle data)")
    from credit_risk.data.split import load_split
    src = rp.HalfB(schema={})
    split = load_split()
    a = int(src.halves.index[src.halves.half == "A"][0])
    test = int(split.index[split.fold == "test"][0])
    for i in (a, test):
        with pytest.raises(SystemExit, match="D176"):
            src.check([int(src.pool[0]), i])


def test_simulated_reviewer_recovers_e_and_f(monkeypatch):
    from credit_risk.monitor import performance as perf
    monkeypatch.setattr(perf, "policy_economics", lambda policy: None)
    monkeypatch.setattr(perf, "scaling", lambda p, e: np.where(np.asarray(p) > 0.15, 1.0, 0.5))
    n = 40_000
    rng = np.random.default_rng(1)
    idx = [f"d{i}" for i in range(n)]
    pd_ = rng.uniform(0.08, 0.25, n)
    dec = pd.DataFrame({"decision": "review", "request_id": [f"p9/t/{1 + i % 5:03d}/{i // 100:05d}" for i in range(n)],
                        "applicant_id": np.arange(n), "pd": pd_}, index=pd.Index(idx, name="decision_id"))
    L = mlog.Log(dec, pd.DataFrame(index=dec.index), pd.DataFrame(index=dec.index),
                 pd.DataFrame(columns=["outcome", "reviewer", "created_utc"]), "v")
    y = pd.Series((rng.random(n) < pd_).astype(int), index=dec.index)
    sc = scn.Scenario("t", "half_b", seed=3, weeks=5)
    out = rp.reviewer_outcomes(sc, L, y, {}, "e0.3-f0.1")
    dl = out.outcome == "decline"
    for s_val in (1.0, 0.5):
        m = (out.target == 1) & (out.s == s_val)
        assert abs(dl[m].mean() - 0.3 * s_val) < 0.02                                    # caught: e x s_i
    assert abs(dl[out.target == 0].mean() - 0.1) < 0.01                                 # false declines: f
    again = rp.reviewer_outcomes(sc, L, y, {}, "e0.3-f0.1")
    assert again.outcome.equals(out.outcome)                                             # seeded
    assert not rp.reviewer_outcomes(sc, L, y, {}, "e0.6-f0.1").outcome.equals(out.outcome)


# --------------------------------------------------------------------------------------- end to end, synthetic
@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    require("catboost")
    import runpy

    import yaml

    from credit_risk.monitor import client as mclient
    from credit_risk.monitor import selfcheck as sch
    work = tmp_path_factory.mktemp("replay")
    bundle = work / "bundle"
    runpy.run_path(str(ROOT / "scripts" / "synthetic_bundle.py"))["main"](str(bundle))
    settings = yaml.safe_load((ROOT / "configs" / "serving.yaml").read_text())
    settings |= {"bundle": str(bundle), "limits": str(ROOT / "configs" / "serving_limits.json")}
    spec = mlog.feature_spec(ROOT / "configs" / "feature_manifest.json", bundle / "features.json")

    def cm(folder):
        return lambda f=None: mclient.inprocess((f or folder) / rp.SQLITE, (f or folder) / rp.JSONL, settings)

    return {"work": work, "settings": settings, "spec": spec, "cm": cm, "source": sch.SyntheticSource(),
            "policy": json.loads((bundle / "policy.json").read_text()), "bundle": bundle}


def _content(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        d = pd.read_sql("SELECT * FROM decisions", c)
    finally:
        c.close()
    return d.drop(columns=["decision_id", "created_utc", "server_ms"]).sort_values(
        ["request_id", "applicant_id"]).reset_index(drop=True)


def test_selfcheck_passes(tmp_path):
    require("catboost")
    from credit_risk.monitor import selfcheck
    res = selfcheck.run(tmp_path)
    assert all(res["checks"].values()), res["checks"]


def test_resume_leaves_no_duplicates_and_a_torn_log_is_refused(synthetic):
    s = synthetic
    sc = scn.Scenario("res", "half_b", seed=11, weeks=2, per_week=40, singles=4)
    whole, part = s["work"] / "whole", s["work"] / "part"
    assert rp.score(sc, s["source"], whole, s["cm"](whole))
    assert not rp.score(sc, s["source"], part, s["cm"](part), max_requests=5)           # stopped partway
    assert rp.score(sc, s["source"], part, s["cm"](part))                               # resumed
    a, b = _content(whole / rp.SQLITE), _content(part / rp.SQLITE)
    assert a.equals(b) and not b.duplicated(["request_id", "applicant_id"]).any()
    lines = (part / rp.JSONL).read_text().splitlines()
    (part / rp.JSONL).write_text("\n".join(lines[:-1]) + "\n")                          # one JSON line lost
    with pytest.raises(SystemExit, match="stopped between"):
        rp.score(sc, s["source"], part, s["cm"](part))


def test_a_review_variant_leaves_the_scored_log_untouched(synthetic):
    s = synthetic
    sc = scn.Scenario("var", "half_b", seed=12, weeks=2, per_week=50, singles=5)
    out = s["work"] / "var"
    assert rp.score(sc, s["source"], out, s["cm"](out))
    rp.write_targets(sc, s["source"], out, s["spec"])
    main = rp.review(sc, out, rp.DEFAULT_VARIANT, s["cm"](out), s["policy"], s["spec"])
    rp.checkpoint(out / rp.SQLITE)
    before = rp.files_sha256(out / rp.SQLITE, out / rp.JSONL)
    other = rp.review(sc, out, "e0-f0.5", s["cm"](out), s["policy"], s["spec"])
    assert other["original_unchanged"] is True and before == rp.files_sha256(out / rp.SQLITE, out / rp.JSONL)
    assert main["complete"] and other["complete"] and other["reviews_planned"] == main["reviews_planned"]
    L0, L1 = mlog.read(out / rp.SQLITE, s["spec"]), mlog.read(out / "e0-f0.5" / rp.SQLITE, s["spec"])
    assert len(L0.reviews) == len(L1.reviews) == main["reviews_planned"]
    assert mlog.same(L1, mlog.read(out / "e0-f0.5" / rp.JSONL, s["spec"])) == []       # the copy's two forms agree
    assert set(L0.reviews.reviewer) <= {f"sim-{rp.DEFAULT_VARIANT}"} and set(L1.reviews.reviewer) <= {"sim-e0-f0.5"}


def test_hooks_reach_the_service_and_the_outcomes_without_harness_changes(synthetic):
    """The scenario interface takes S1-S4-like hooks unchanged: a reweighted draw, records changed from a week on,
    outcomes changed after scoring."""
    s = synthetic

    def evens(pool, week, rng, n):
        p = np.asarray(pool)
        return rng.choice(p[p % 2 == 0], n)

    def drop_bureau(week, apps, rng):
        if week < 2:
            return apps
        return [{k: v for k, v in a.items() if k not in ("bureau", "bureau_balance")} for a in apps]

    def all_default(L, week, target):
        return target.where(week < 2, 1)

    sc = scn.Scenario("hooks", "half_b", seed=13, weeks=2, per_week=40, singles=4, select=evens,
                      transform_records=drop_bureau, transform_outcomes=all_default)
    out = s["work"] / "hooks"
    assert rp.score(sc, s["source"], out, s["cm"](out))
    t = rp.write_targets(sc, s["source"], out, s["spec"])
    L = mlog.read(out / rp.SQLITE, s["spec"])
    wk = mlog.weeks(L.decisions, "replay")
    assert (L.decisions.applicant_id % 2 == 0).all()
    assert (L.features.loc[wk == 2, "BUR_NO_RECORD"] == 1).all()
    assert (L.features.loc[(wk == 1) & (L.decisions.applicant_id % 5 != 0), "BUR_NO_RECORD"] == 0).all()
    assert (t.loc[wk[wk == 2].index, "target"] == 1).all()


# ----------------------------------------------------------------------------------- thresholds report (finding 1)
def test_every_budget_family_alerts_on_the_null():
    """docs/37 finding 1: a switched-off family is invisible in the total alert share."""
    from credit_risk.monitor import thresholds as th
    js = json.loads((ROOT / "reports" / "monitoring_thresholds.json").read_text())
    fam = js["families"]
    assert fam and th.quiet_families(fam) == []
    assert {(x["monitor"], x["statistic"]) for x in fam} >= {("M2", "missing_change"), ("M3", "psi"), ("M6", "estimated_ratio")}


def test_a_switched_off_family_is_reported():
    from credit_risk.monitor import thresholds as th
    rng = np.random.default_rng(0)
    X = rng.normal(size=(500, 26, 2))
    keys = [("M3", "psi", "A", 1, True), ("M6", "estimated_ratio", "age_band", 13, False)]
    weekly = {"statistics": [
        {"monitor": "M3", "statistic": "psi", "key": "A", "window": 1, "direction": "upper", "alert": 2.0},
        {"monitor": "M6", "statistic": "estimated_ratio", "key": "age_band", "window": 13, "direction": "lower",
         "alert": 0.0}]}                                                                 # -x > 0: half the weeks
    rows = th.family_shares(X, keys, weekly)
    assert th.quiet_families(rows) == [] and rows[-1]["monitor"] == "any"
    weekly["statistics"][1]["alert"] = 99.0                                              # can never fire
    assert th.quiet_families(th.family_shares(X, keys, weekly)) == ["M6 estimated_ratio"]


def test_outcome_draws_follow_the_scenario_not_the_output_name():
    """D216: a reviewer variant, monitored under another --name, gets its scenario's outcome arrival draws."""
    from types import SimpleNamespace

    from credit_risk.monitor import run as mrun
    dec = pd.DataFrame({"request_id": ["p9/smoke/001/00000", "p9/smoke/002/00003"]}, index=["a", "b"])
    L = mlog.Log(dec, None, None, None, "v")
    assert mrun.outcome_seed_name(L, SimpleNamespace(mode="replay", pseudo_weeks=0, name="smoke/e0-f0")) == "smoke"
    assert mrun.outcome_seed_name(L, SimpleNamespace(mode="replay", pseudo_weeks=11, name="x")) == "x"
    assert mrun.outcome_seed_name(L, SimpleNamespace(mode="live", pseudo_weeks=0, name="y")) == "y"


# ------------------------------------------------------------------------------------------- S1-S4 hooks (step 6a)
def _attrs(n=10_000, seed=0):
    rng = np.random.default_rng(seed)
    young = rng.random(n) < 0.0409
    thin = np.where(young, rng.random(n) < 0.266, rng.random(n) < 0.14)
    return pd.DataFrame({"young": young, "thin": thin}, index=np.arange(1, n + 1))


def test_s2_reweights_from_week_5_and_keeps_the_rest_proportional():
    a = _attrs()
    sel = scn.young_thin_campaign(attrs=lambda: a)
    pool = a.index.to_numpy()
    rng = np.random.default_rng(1)
    before = a.reindex(sel(pool, 4, rng, 200_000))
    assert abs(before.young.mean() - a.young.mean()) < 0.002                                     # week 4: as half B
    x = sel(pool, 5, rng, 400_000)
    after = a.reindex(x)
    assert abs(after.young.mean() - 0.12) < 0.002
    assert abs(after.thin[after.young].mean() - 2 * a.thin[a.young].mean()) < 0.006               # 53.2% on half B
    others = pd.Series(x[~after.young.to_numpy()]).value_counts()
    old = a.index[~a.young]
    cnt = others.reindex(old, fill_value=0)
    assert abs(cnt[a.loc[old, "thin"]].mean() / cnt[~a.loc[old, "thin"]].mean() - 1) < 0.03     # equal weight within
    s2 = scn.get("S2")
    assert s2.describe()["params"] == {"start_week": 5, "young_share": 0.12, "thin_factor": 2.0}


def test_s3_drops_bureau_records_of_30_percent_from_week_9_only():
    hook = scn.bureau_feed_lost()
    apps = [{"application": {"SK_ID_CURR": i}, **({"bureau": [1], "bureau_balance": [2]} if i % 5 else {})}
            for i in range(2000)]
    rng = np.random.default_rng(0)
    assert hook(8, apps, rng) is apps
    out = hook(9, apps, rng)
    lost = [i for i, (a, b) in enumerate(zip(apps, out, strict=True)) if a != b]
    assert len(out) == 2000 and all(b["application"] == a["application"] for a, b in zip(apps, out, strict=True))
    assert all("bureau" not in out[i] and "bureau_balance" not in out[i] for i in lost)
    assert 480 - 40 < len(lost) < 480 + 40                    # 600 chosen (30%), of which 4 in 5 had bureau records
    again = hook(9, apps, np.random.default_rng(0))
    assert again == out                                                                         # seeded by the week


def test_s4_raises_the_segment_rate_by_half_and_changes_nothing_else():
    n = 200_000
    rng = np.random.default_rng(2)
    idx = pd.Index([f"d{i}" for i in range(n)])
    week = pd.Series(rng.integers(1, 27, n), index=idx)
    working = rng.random(n) < 0.52
    target = pd.Series((rng.random(n) < np.where(working, 0.1, 0.08)).astype(int), index=idx)
    dec = pd.DataFrame({"request_id": [f"p9/S4/{w:03d}/{i // 100:05d}" for i, w in enumerate(week)],
                        "applicant_id": np.arange(n)}, index=idx)
    F = pd.DataFrame({"NAME_INCOME_TYPE": np.where(working, "Working", "Pensioner")}, index=idx)
    L = mlog.Log(dec, F, None, None, "v")
    hook = scn.silent_decay(seed=7, base_rate=lambda: 0.1)
    new = hook(L, week, target)
    late = (week >= 9).to_numpy()
    assert new[~(working & late)].equals(target[~(working & late)])                             # nothing else changes
    assert (new >= target).all()                                                                # only 0 -> 1
    assert abs(new[working & late].mean() - 1.5 * target[working & late].mean()) < 0.004        # up by half
    assert hook(L, week, target).equals(new)                                                    # seeded


def test_s1_reads_application_test_only():
    src = rp.ApplicationTest.__new__(rp.ApplicationTest)
    src.pool = np.array([100001, 100005])
    src.check([100001, 100005])
    with pytest.raises(SystemExit, match="application_test"):
        src.check([100002])                                                                     # a training-file id
    with pytest.raises(SystemExit, match="no outcomes"):
        src.targets([100001])
    s1 = scn.get("S1")
    assert s1.source == "application_test" and not s1.has_outcomes


def test_s1_refuses_real_training_and_validation_ids():
    if not (ROOT / "data/interim/application_test.parquet").exists():
        pytest.skip("needs Kaggle's application_test")
    from credit_risk.data.split import load_split
    src = rp.ApplicationTest(schema={})
    split = load_split()
    for fold in ("train", "valid"):
        with pytest.raises(SystemExit, match="application_test"):
            src.check([int(src.pool[0]), int(split.index[split.fold == fold][0])])


def test_the_run_refuses_another_commit_or_changed_code(monkeypatch):
    monkeypatch.setattr(rp, "code_state", lambda: {"commit": "abc1234def", "dirty": False})
    assert rp.require_commit("abc1234")["commit"] == "abc1234def"
    with pytest.raises(SystemExit, match="not the pre-registered"):
        rp.require_commit("fff9999")
    monkeypatch.setattr(rp, "code_state", lambda: {"commit": "abc1234def", "dirty": True})
    with pytest.raises(SystemExit, match="differ"):
        rp.require_commit("abc1234")


def test_a_rejected_request_is_kept_out_counted_and_reaches_m1(synthetic):
    """docs/38 finding 1: a request the service refuses (422) goes to rejected.jsonl, is not sent again on resume, and
    shows in M1's rejected share for its week."""
    from credit_risk.monitor import monitors as mon
    s = synthetic

    def break_one(week, apps, rng):
        if week != 1:
            return apps
        return [{**apps[0], "application": {**apps[0]["application"], "AMT_CREDIT": "not a number"}}, *apps[1:]]

    sc = scn.Scenario("rej", "half_b", seed=14, weeks=2, per_week=40, singles=4, transform_records=break_one)
    out = s["work"] / "rej"
    assert rp.score(sc, s["source"], out, s["cm"](out))
    rej = rp.rejected_requests(out / rp.REJECTED)
    assert len(rej) == 1 and next(iter(rej.values()))["status"] == 422 and next(iter(rej.values()))["week"] == 1
    plan = json.loads((out / rp.PLAN).read_text())
    bad = next(iter(rej))
    n_bad = next(len(r["ids"]) for r in plan["001"] if r["request_id"] == bad)
    logged = rp.logged_requests(out / rp.SQLITE, "rej")
    assert bad not in logged and sum(logged.values()) == 80 - n_bad
    assert rp.score(sc, s["source"], out, s["cm"](out))                                     # resume: nothing resent
    assert rp.logged_requests(out / rp.SQLITE, "rej") == logged and len(rp.rejected_requests(out / rp.REJECTED)) == 1
    L = mlog.read(out / rp.SQLITE, s["spec"])
    profile = json.loads((ROOT / "configs" / "monitoring_reference.json").read_text())
    st = mon.weekly(L, profile, mlog.weeks(L.decisions, "replay"), rp.rejected_per_week(out))
    share = st[(st.monitor == "M1") & (st.statistic == "rejected_share")].set_index("week")["value"]
    assert share.loc[1] > 0 and share.loc[2] == 0
    # ADR 0015 R3.5 (D283): the service logs the refusal itself, and its count equals the harness's, by status
    with sqlite3.connect(out / rp.SQLITE) as c:
        own = c.execute("SELECT request_id, status FROM rejected").fetchall()
    assert own == [(bad, 422)] and [(k, v["status"]) for k, v in rej.items()] == own


def test_the_scenario_report_builds_from_stored_outputs(synthetic, tmp_path):
    from credit_risk.monitor import report as rpt
    from credit_risk.monitor import run as mrun
    from credit_risk.monitor.alerts import ALERT_COLUMNS
    s = synthetic
    sc = scn.Scenario("rep", "half_b", seed=15, weeks=2, per_week=40, singles=4)
    out = s["work"] / "rep"
    assert rp.score(sc, s["source"], out, s["cm"](out))
    rp.write_targets(sc, s["source"], out, s["spec"])
    mrun.main(["--log", str(out / rp.SQLITE), "--name", str(out), "--statistics-only",
               "--features-json", str(s["bundle"] / "features.json")])
    pd.DataFrame(columns=ALERT_COLUMNS).to_parquet(out / "alerts.parquet")
    rep = rpt.build("rep", s["work"])
    md = rpt.markdown(rep)
    assert md.startswith("# Phase 9 scenario rep") and "the Home Credit data has no dates" in md        # C1
    assert rep["volume"]["decisions"] == 80 and rep["d187_summary"] == "not judged (plumbing)"
    assert len(rep["timeline"]) == 2 and rep["fairness"]["age_band"]["true"] is not None
    p = rpt.write(rep, tmp_path)
    assert p.exists() and json.loads((tmp_path / "monitoring_rep.json").read_text())["volume"]["decisions"] == 80
    v2 = out / "v2"                                           # the second reading's outputs beside the record (D234)
    v2.mkdir()
    for f in ("statistics.parquet", "alerts.parquet"):
        (v2 / f).write_bytes((out / f).read_bytes())
    rep2 = rpt.build("rep", s["work"], "v2")
    md2 = rpt.markdown(rep2)
    assert md2.startswith("# Phase 9 scenario rep, second reading") and "Post hoc, not a test" in md2
    assert rep2["post_hoc"] and rpt.write(rep2, tmp_path).name == "monitoring_rep_v2.md"
    assert (tmp_path / "monitoring_rep.md").read_text() == md                      # the record's file is untouched


def test_a_torn_review_is_refused(synthetic):
    """D229: a review in SQLite whose JSON line is missing is refused, by the check and by the next run."""
    s = synthetic
    sc = scn.Scenario("tornrev", "half_b", seed=14, weeks=2, per_week=50, singles=5)
    out = s["work"] / "tornrev"
    assert rp.score(sc, s["source"], out, s["cm"](out))
    rp.write_targets(sc, s["source"], out, s["spec"])
    res = rp.review(sc, out, rp.DEFAULT_VARIANT, s["cm"](out), s["policy"], s["spec"])
    assert res["complete"] and rp.check_reviews(out) == res["reviews_planned"] > 0
    lines = (out / rp.JSONL).read_text().splitlines()
    k = max(i for i, x in enumerate(lines) if x.startswith('{"type":"review"'))
    (out / rp.JSONL).write_text("\n".join(lines[:k] + lines[k + 1:]) + "\n")           # one review line lost
    with pytest.raises(SystemExit, match="review\\(s\\) differ.*rerun the scenario"):
        rp.check_reviews(out)
    with pytest.raises(SystemExit, match="review\\(s\\) differ"):
        rp.check_forms(out, sc.name)
    with pytest.raises(SystemExit, match="review\\(s\\) differ"):
        rp.review(sc, out, rp.DEFAULT_VARIANT, s["cm"](out), s["policy"], s["spec"])


def test_the_incident_finds_exactly_the_applications_sent_without_bureau_records(synthetic):
    """Step 7 (D247): the S3 hook replayed on the stored plans names the applications the run sent without bureau
    records, and the log agrees: each is logged with BUR_NO_RECORD = 1; the others keep their records."""
    from credit_risk.monitor import incident as inc
    s = synthetic
    sc = scn.Scenario("feed", "half_b", seed=16, weeks=2, per_week=50, singles=5,
                      transform_records=scn.bureau_feed_lost(start_week=2, share=0.3))
    out = s["work"] / "feed"
    assert rp.score(sc, s["source"], out, s["cm"](out))
    aff = inc.affected_pairs(sc, json.loads((out / rp.PLAN).read_text()))
    assert set(aff.week) == {2} and len(aff) == 15                                     # round(0.3 x 50), week 2 only
    d = inc.decisions(out / rp.SQLITE)
    m = d.merge(aff, on=["request_id", "applicant_id", "week"], how="left", indicator=True)
    lost, kept = m[m._merge == "both"], m[(m._merge == "left_only") & (m.week == 2)]
    assert len(lost) == 15 and (lost.bur_no_record == 1).all()
    had = kept.applicant_id % 5 != 0                                                   # the synthetic source's rule
    assert (kept[had].bur_no_record == 0).all() and (kept[~had].bur_no_record == 1).all()


# ------------------------------------------------------------------------------------- step 8a: the container check
def _twin_runs(s, name, seed):
    """The same scenario run twice (as step 6 and as the container would), with statistics under v2/ in each."""
    from credit_risk.monitor import run as mrun
    sc = scn.Scenario(name, "half_b", seed=seed, weeks=2, per_week=40, singles=4)
    ref, box = s["work"] / f"{name}_ref" / name, s["work"] / f"{name}_box" / name
    for out in (ref, box):
        assert rp.score(sc, s["source"], out, s["cm"](out))
        rp.write_targets(sc, s["source"], out, s["spec"])
        rp.review(sc, out, rp.DEFAULT_VARIANT, s["cm"](out), s["policy"], s["spec"])
        mrun.main(["--log", str(out / rp.SQLITE), "--name", str(out / "v2"), "--statistics-only",
                   "--features-json", str(s["bundle"] / "features.json")])
    return ref.parent, box.parent


def test_the_container_check_passes_identical_runs_and_catches_each_planted_difference(synthetic, monkeypatch):
    """Step 8a (D257): two runs of one plan agree on everything but server time; a changed decision, a missing
    request, a PD beyond the tolerance and a torn review each fail."""
    import shutil

    from credit_risk.monitor import container as ct
    from credit_risk.monitor import expected as ex
    s = synthetic
    ref_root, box_root = _twin_runs(s, "twin", 17)
    monkeypatch.setattr(ex, "SERVED", sorted(set(ct.answers(ref_root / "twin" / rp.SQLITE).model_version))[0])
    monkeypatch.setattr(mlog, "feature_spec", lambda *a, **k: s["spec"])
    ok = ct.check("twin", box_root, ref_root)
    assert ok["pass"] and ok["answers"]["pd_max_abs_diff"] == 0 and ok["answers"]["reviews_differ"] == 0
    assert ok["latency"]["requests"] == 8 and ok["monitors"]["pass"]
    ref = ct.answers(ref_root / "twin" / rp.SQLITE)
    box = ct.answers(box_root / "twin" / rp.SQLITE)
    changed = box.copy()
    changed.iloc[0, changed.columns.get_loc("decision")] = "decline" if changed.decision.iloc[0] != "decline" else "approve"
    assert not ct.compare_answers(ref, changed)["pass"]
    assert ct.compare_answers(ref, box.iloc[1:])["missing_in_container"] == 1
    assert not ct.compare_answers(ref, box.iloc[1:])["pass"]
    nudged = box.copy()
    nudged.iloc[0, nudged.columns.get_loc("pd")] += 1e-9
    assert not ct.compare_answers(ref, nudged)["pass"]
    tiny = box.copy()
    tiny.iloc[0, tiny.columns.get_loc("pd")] += 1e-15
    assert ct.compare_answers(ref, tiny)["pass"]                                     # machine-level noise passes
    torn = s["work"] / "twin_torn" / "twin"
    shutil.copytree(box_root / "twin", torn)
    lines = (torn / rp.JSONL).read_text().splitlines()
    k = max(i for i, x in enumerate(lines) if x.startswith('{"type":"review"'))
    (torn / rp.JSONL).write_text("\n".join(lines[:k] + lines[k + 1:]) + "\n")
    bad = ct.check("twin", torn.parent, ref_root)
    assert not bad["pass"] and not bad["no_torn_request_or_review"] and not bad["forms_identical"]


def test_the_container_report_is_open_until_every_scenario_and_the_owner_checks_exist(tmp_path):
    from credit_risk.monitor import container as ct
    rep = ct.build(tmp_path)
    assert rep["scenarios_checked"] == [] and rep["row8"]["pass"] is None
    assert "none yet" in ct.markdown(rep)
    (tmp_path / "owner_checks.json").write_text(json.dumps({
        "image_repo_digests": [f"x.dkr.ecr.ca-central-1.amazonaws.com/credit-risk-service@{ct.DIGEST}"],
        "make_test_passed": True, "serving_parity_reproduces": True, "image_id": "sha256:abc"}))
    assert ct.build(tmp_path)["row8"]["pass"] is True
    (tmp_path / "owner_checks.json").write_text(json.dumps({"image_repo_digests": [], "make_test_passed": True,
                                                            "serving_parity_reproduces": True}))
    assert ct.build(tmp_path)["row8"]["pass"] is False
