"""The owner's container run script decides when a scenario is scored from its plan and its log (D269).

The 8a script took `targets.parquet` as the sign that scoring was finished; S1, which has no outcomes, never writes
one, so its finished scoring was taken for unfinished (14 December). These tests run the script's own `scored`
function, cut from the script, on small folders.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from credit_risk.monitor import replay as rp
from credit_risk.monitor import scenarios as scn

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "phase9_container_run.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _function() -> str:
    text = SCRIPT.read_text()
    m = re.search(r"^scored\(\) \{\n.*?^\}\n", text, flags=re.S | re.M)
    assert m, "scripts/phase9_container_run.sh has no scored() function"
    return m.group(0)


def _scored(scenario: str, out: Path) -> bool:
    env = {**os.environ, "S": scenario, "OUT": str(out), "PY": sys.executable,
           "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")}
    r = subprocess.run(["bash", "-c", _function() + "\nscored"], env=env, cwd=ROOT, capture_output=True, text=True)
    assert r.returncode in (0, 1), r.stderr
    return r.returncode == 0


def _folder(tmp: Path, scenario: str, *, drop: int = 0, targets: bool = False, reject_last: bool = False) -> Path:
    """A scenario folder: a plan of the scenario's weeks (two requests each), a log holding every request but the
    last `drop`, optionally the last one rejected instead, and optionally targets.parquet."""
    out = tmp / scenario
    out.mkdir()
    weeks = scn.get(scenario).weeks
    plans = {f"{w:03d}": [{"request_id": f"p9/{scenario}/{w:03d}/{k}", "ids": [w * 10 + k]} for k in range(2)]
             for w in range(1, weeks + 1)}
    (out / rp.PLAN).write_text(json.dumps(plans) + "\n")
    rids = [r["request_id"] for w in plans.values() for r in w]
    logged = rids[:len(rids) - drop] if drop else rids
    c = sqlite3.connect(out / rp.SQLITE)
    c.execute("CREATE TABLE decisions (decision_id TEXT, request_id TEXT)")
    c.executemany("INSERT INTO decisions VALUES (?, ?)", [(f"d{i}", r) for i, r in enumerate(logged)])
    c.commit()
    c.close()
    if reject_last:
        (out / rp.REJECTED).write_text(json.dumps({"request_id": rids[-1], "status": 422}) + "\n")
    if targets:
        (out / rp.TARGETS).write_bytes(b"")
    return out


def test_a_finished_scenario_without_outcomes_is_scored(tmp_path):
    assert not scn.get("S1").has_outcomes
    assert _scored("S1", _folder(tmp_path, "S1"))


def test_a_finished_scenario_with_outcomes_is_scored_once_its_targets_exist(tmp_path):
    assert scn.get("S0").has_outcomes
    assert _scored("S0", _folder(tmp_path, "S0", targets=True))


def test_a_scenario_with_outcomes_but_no_targets_is_not_scored(tmp_path):
    assert not _scored("S0", _folder(tmp_path, "S0", targets=False))


def test_an_empty_folder_is_not_scored(tmp_path):
    (tmp_path / "S1").mkdir()
    assert not _scored("S1", tmp_path / "S1")


def test_a_missing_request_is_not_scored(tmp_path):
    assert not _scored("S1", _folder(tmp_path, "S1", drop=1))


def test_a_rejected_request_counts_as_done(tmp_path):
    assert _scored("S1", _folder(tmp_path, "S1", drop=1, reject_last=True))


def test_a_plan_short_of_the_scenario_weeks_is_not_scored(tmp_path):
    out = _folder(tmp_path, "S1")
    plans = json.loads((out / rp.PLAN).read_text())
    plans.pop(max(plans))
    (out / rp.PLAN).write_text(json.dumps(plans) + "\n")
    assert not _scored("S1", out)


def test_another_scenarios_log_does_not_count(tmp_path):
    out = _folder(tmp_path, "S1")
    assert not _scored("S2", out)
