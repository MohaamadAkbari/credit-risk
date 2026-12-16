"""Phase 10 step 7b (ADR 0015 D287, D363): S5's rules, its scenarios, the guard and the read-once store. No test runs
S5 on half B."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from credit_risk.monitor import expected as ex
from credit_risk.monitor import s5
from credit_risk.monitor import s5_run as sr
from credit_risk.monitor import scenarios as scn

COLS = ["week", "monitor", "statistic", "key", "window", "value", "level", "kind"]
HALVES = Path("data/models/phase9/halves.parquet")


def _alerts(rows):
    return pd.DataFrame(rows, columns=COLS)


def _run(rows, decisions=None, target=None):
    return ex.Run(stats=pd.DataFrame(), alerts=_alerts(rows), decisions=decisions, target=target)


def test_r71_needs_an_age_alert_in_weeks_13_to_17():
    hit = [(14, "M6", "estimated_ratio", "age_band", 13, 0.74, "alert", "fixed")]
    assert ex.row_r71(_run(hit))["pass"] and ex.row_r71(_run(hit))["observed"]["first_alert_week"] == 14
    late = [(18, "M6", "estimated_ratio", "age_band", 13, 0.70, "alert", "budget")]
    assert not ex.row_r71(_run(late))["pass"]
    warn_or_gender = [(13, "M6", "estimated_ratio", "age_band", 13, 0.76, "warn", "budget"),
                      (13, "M6", "estimated_ratio", "gender", 13, 0.90, "alert", "budget")]
    assert not ex.row_r71(_run(warn_or_gender))["pass"]                        # a warning or another key never counts
    assert not ex.row_r71(_run([]))["pass"]


def test_r72_no_m6_alert_of_any_line():
    assert ex.row_r72(_run([]))["pass"]
    assert ex.row_r72(_run([(20, "M6", "estimated_ratio", "age_band", 13, 0.76, "warn", "budget")]))["pass"]
    assert not ex.row_r72(_run([(26, "M6", "estimated_ratio", "gender", 13, 0.79, "alert", "fixed")]))["pass"]
    assert ex.row_r72(_run([(12, "M6", "estimated_ratio", "gender", 13, 0.79, "alert", "fixed")]))["pass"]   # not 13-26


def test_r73_uses_the_pooled_ratios_of_weeks_5_to_17():
    n = 400
    rng = np.random.default_rng(0)
    d = pd.DataFrame({"week": rng.integers(1, 27, n), "decision": rng.choice(["approve", "decline"], n, p=[0.8, 0.2]),
                      "pd": rng.uniform(0.02, 0.3, n), "gender": rng.choice(["F", "M"], n),
                      "age_band": rng.choice(["<25", "25-34", "35-44"], n)}, index=[f"d{i}" for i in range(n)])
    t = pd.Series(rng.integers(0, 2, n), index=d.index)
    r = ex.row_r73(_run([], d, t), tolerance=1.0)
    ref = ex.age_ratios(d, t, range(5, 18))
    assert r["pass"] and r["observed"]["abs_error"] == round(abs(ref["estimated"] - ref["true"]), 4)
    assert not ex.row_r73(_run([], d, t), tolerance=-1.0)["pass"]


def test_s5_scenarios_come_from_the_commitment_and_the_twin_shares_s5s_streams():
    rec = s5.load_committed()
    s, n = scn.get("S5"), scn.get("S5-null")
    assert s.seed == n.seed == rec["seed"] and dict(s.params)["strength"] == rec["strength"]
    assert dict(n.params)["strength"] == 0.0 and n.rng_name == "S5" and n.describe()["rng_name"] == "S5"
    for purpose in ("select", "singles", "records", "outcomes"):
        assert np.array_equal(s.rng(7, purpose).integers(0, 10**9, 5), n.rng(7, purpose).integers(0, 10**9, 5))
    s0 = scn.get("S0")
    assert "rng_name" not in s0.describe() and s0.rng_name == ""                # Phase 9's scenarios unchanged


@pytest.mark.skipif(not HALVES.exists(), reason="needs the halves and the stored predictions")
def test_s5_and_its_twin_draw_alike_except_the_replaced_young():
    from credit_risk.monitor.halves import load_halves
    h = load_halves()
    pool = np.asarray(h.index[h.half == "B"], dtype="int64")
    s, n = scn.get("S5"), scn.get("S5-null")
    for w in (1, 4):
        assert np.array_equal(s.week_ids(pool, w), n.week_ids(pool, w))          # before week 5: identical
    a, b = s.week_ids(pool, 6), n.week_ids(pool, 6)
    young = s5.half_b_attrs()["young"]
    differ = a != b
    assert differ.any() and young.reindex(b[differ]).all() and young.reindex(a[differ]).all()
    assert young.reindex(a).mean() == pytest.approx(young.reindex(b).mean())      # the young share is unchanged


def _git(dirty="", history="abc", head="h" * 40):
    def git(*args):
        return {"status": dirty, "log": history, "rev-parse": head}[args[0]]
    return git


def test_guard(monkeypatch):
    rec = {"strength": 0.5, "rows": {"R7.3": {"tolerance": 0.027}}}
    monkeypatch.setattr(s5, "load_committed", lambda path=None: rec)
    monkeypatch.setattr(s5, "load", lambda out=None, n_series=None: None)
    monkeypatch.setattr(s5, "choose", lambda sim: {"strength": 0.5, "r73_tolerance": 0.027})
    with pytest.raises(SystemExit, match="uncommitted"):
        sr.guard(_git(dirty=" M x"))
    with pytest.raises(SystemExit, match="history"):
        sr.guard(_git(history=""))
    assert sr.guard(_git()) == "h" * 40
    monkeypatch.setattr(s5, "choose", lambda sim: {"strength": 0.55, "r73_tolerance": 0.027})
    with pytest.raises(SystemExit, match="no longer choose"):
        sr.guard(_git())


def test_a_stored_reading_is_only_reproduced(monkeypatch, tmp_path):
    rows = [{"row": "R7.1", "pass": True}]
    monkeypatch.setattr(sr, "ROOT", tmp_path)
    monkeypatch.setattr(sr, "STORED", tmp_path / "s5_run.json")
    monkeypatch.setattr(sr, "guard", lambda git=None: "c" * 40)
    (tmp_path / "s5_run.json").write_text(json.dumps({"commit": "c" * 40, "machine": "m", "rows": rows}))
    for name in sr.NAMES:
        (tmp_path / name).mkdir()
        for f in sr.OUTPUTS:
            pd.DataFrame({"x": [1.0]}).to_parquet(tmp_path / name / f)

    def fake_monitor(name, root=None, log_root=None):
        for f in sr.OUTPUTS:
            (Path(root) / name).mkdir(parents=True, exist_ok=True)
            pd.DataFrame({"x": [1.0]}).to_parquet(Path(root) / name / f)
    monkeypatch.setattr(sr, "monitor", fake_monitor)
    monkeypatch.setattr(sr, "judge", lambda root=None: rows)
    replayed = []
    monkeypatch.setattr("credit_risk.monitor.replay.main", lambda argv: replayed.append(argv))
    assert sr.run_all()["commit"] == "c" * 40 and not replayed                  # no replay once a reading is stored
    monkeypatch.setattr(sr, "judge", lambda root=None: [{"row": "R7.1", "pass": False}])
    with pytest.raises(SystemExit, match="does not reproduce"):
        sr.run_all()
    assert json.loads((tmp_path / "s5_run.json").read_text())["rows"] == rows   # the stored reading stands


def test_report_refuses_before_the_run(monkeypatch, tmp_path):
    monkeypatch.setattr(sr, "STORED", tmp_path / "none.json")
    with pytest.raises(SystemExit, match="has not run"):
        sr.build()


def test_m8_minimum_counts_only_matured_readings(tmp_path):
    perf = pd.DataFrame({"eval_week": [5, 9, 69, 5, 9, 69], "cohort": "all", "monitor": "M8",
                         "statistic": "matured_files", "key": ["band"] * 3 + ["missing_bureau_history"] * 3,
                         "value": [0.0, 300.0, 1300.0, 0.0, 10.0, 200.0]})
    perf.to_parquet(tmp_path / "performance.parquet")
    _alerts([(5, "M8", "e_upper", "band", 1, 0.9, "alert", "fixed"),
             (69, "M8", "e_hat", "band", 1, 0.9, "alert", "budget")]).to_parquet(tmp_path / "alerts.parquet")
    r = sr.m8_minimum(tmp_path, tmp_path, tmp_path)
    assert r["provisional_evaluations"] == [5, 9] and r["first_counted_evaluation"] == 69
    assert [a["counts"] for a in r["alerts"]] == [False, True] and r["alerts_counted"] == 1
