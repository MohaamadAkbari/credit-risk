"""Optional model libraries: skip their tests locally when missing, but fail in CI (REQUIRE_MODEL_LIBS=1), so a
missing install can never turn the Phase 5 tests into silent skips."""
import importlib
import os

import pytest


def require(name: str):
    if os.environ.get("REQUIRE_MODEL_LIBS"):
        return importlib.import_module(name)
    return pytest.importorskip(name)
