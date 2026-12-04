"""The workflow scripts: the report checker's comparison and the lock writer's package set."""
import importlib.util
from pathlib import Path

import pytest


def _load(name):
    spec = importlib.util.spec_from_file_location(name, Path("scripts") / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_report_diff_tolerates_float_noise_only():
    diff = _load("check_reports").diff
    a = {"x": 0.1 + 0.2, "y": [1, 2, {"z": "s"}], "n": float("nan")}
    assert diff(a, {"x": 0.3, "y": [1, 2, {"z": "s"}], "n": float("nan")}) == []
    assert diff(a, {"x": 0.31, "y": [1, 2, {"z": "s"}], "n": float("nan")}) == ["/x: 0.30000000000000004 vs 0.31"]
    assert diff({"a": 1}, {"b": 1})                                   # structure must match
    assert diff([1, 2], [1]) == [": length 2 vs 1"]
    assert diff({"v": "yes"}, {"v": "no"})


def test_lock_covers_the_project_and_its_model_extra():
    pytest.importorskip("packaging")
    lock = _load("write_lock")
    names = set(lock.closure())
    assert {"numpy", "pandas", "scikit-learn", "pytest", "ruff"} <= names
    if importlib.util.find_spec("lightgbm") and importlib.util.find_spec("optuna"):
        assert {"lightgbm", "optuna"} <= names
    assert "jupyter" not in names and "credit-risk" not in names
