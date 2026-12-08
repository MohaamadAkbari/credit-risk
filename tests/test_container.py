"""Phase 8 step 5: what the image is built from (ADR 0013, D142). No Docker needed: the files that define the image
are checked against the lock, the settings and the request contract."""
import importlib.util
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _pins(path: Path) -> dict:
    return dict(line.split("==") for line in path.read_text().splitlines() if "==" in line and not line.startswith("#"))


def test_serving_requirements_are_locked_and_light():
    serve, lock = _pins(ROOT / "requirements-serve.txt"), _pins(ROOT / "requirements-lock.txt")
    assert {k: v for k, v in serve.items() if lock.get(k) != v} == {}            # every pin equals the lock's
    names = {k.lower().replace("_", "-") for k in serve}
    assert not names & {"scikit-learn", "lightgbm", "xgboost", "mlflow-skinny", "optuna", "pyarrow", "matplotlib",
                        "plotly", "graphviz"}
    assert {"catboost", "fastapi", "uvicorn", "pandas", "numpy", "pyyaml", "scipy"} <= names


def test_container_settings_equal_the_local_ones_but_for_paths():
    local = yaml.safe_load((ROOT / "configs/serving.yaml").read_text())
    box = yaml.safe_load((ROOT / "docker/serving.yaml").read_text())
    assert set(local) == set(box)
    assert {k: v for k, v in box.items() if k not in ("bundle", "limits", "decision_log")} == \
           {k: v for k, v in local.items() if k not in ("bundle", "limits", "decision_log")}
    assert box["decision_log"].startswith("/data/") and box["bundle"] == "/app/bundle"


def test_every_file_the_dockerfile_copies_exists_and_is_not_ignored():
    docker = (ROOT / "Dockerfile").read_text()
    allowed = [ln[1:] for ln in (ROOT / ".dockerignore").read_text().splitlines() if ln.startswith("!")]
    for src in [s for line in re.findall(r"^COPY (.+)$", docker, re.M) for s in line.split()[:-1]]:
        assert any(src == a or src.startswith(a + "/") for a in allowed), src
        assert src == "build/bundle" or (ROOT / src).exists(), src
    assert "USER app" in docker                                   # not root
    assert not re.search(r"^\s*(ENV|ARG)\b.*CREDIT_RISK_API_KEY", docker, re.M)   # no key in the image (D158)


def test_smoke_applicant_is_a_valid_request():
    spec = importlib.util.spec_from_file_location("smoke", ROOT / "scripts/smoke_service.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    from credit_risk.serve.records import schema_from_contract
    from credit_risk.serve.schema import check_request
    schema = schema_from_contract(json.loads((ROOT / "configs/data_contract.json").read_text()))
    limits = json.loads((ROOT / "configs/serving_limits.json").read_text())["max_rows_per_applicant"]
    audit = yaml.safe_load((ROOT / "configs/serving.yaml").read_text())["audit"]
    assert check_request({"applicants": [smoke.APPLICANT]}, schema, limits, audit, 100) == []


def test_synthetic_bundle_passes_the_service_checks(tmp_path):
    """What CI builds the image around: the real frozen policy, so the pinned-policy check passes."""
    from _require import require
    require("catboost")
    spec = importlib.util.spec_from_file_location("synth", ROOT / "scripts/synthetic_bundle.py")
    synth = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(synth)
    synth.main(str(tmp_path / "bundle"))
    from credit_risk.serve import bundle as bd
    b = bd.load(tmp_path / "bundle")                       # FROZEN_POLICY pinned, as in the image
    assert b.policy["fingerprint"] == bd.FROZEN_POLICY and len(b.features) == 3


def test_files_are_readable_by_the_service_user_whatever_the_checkout_modes():
    """7 Dec: files that were 600 on the Mac made the non-root container fail with PermissionError on api.py."""
    lines = (ROOT / "Dockerfile").read_text().splitlines()
    chmod = next(i for i, x in enumerate(lines) if x.startswith("RUN chmod -R a+rX"))
    assert chmod > max(i for i, x in enumerate(lines) if x.startswith("COPY "))
    assert chmod < next(i for i, x in enumerate(lines) if x.startswith("USER "))
