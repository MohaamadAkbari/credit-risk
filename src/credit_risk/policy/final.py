"""`make policy-test`: E5, the single look at the test fold (D92, ADR 0012 D111, D119).

It refuses to run unless configs/phase7.yaml holds a `frozen_policy` (set after the owner decisions of D122 and the
validation confirmation), and refuses to run a second time: the first run writes reports/test_result.json with the
frozen policy's fingerprint, and any later run stops when that file exists. The scoring itself is built together with
the validation confirmation, once the policy is frozen; until then this module only guards the fold.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import yaml

P7 = Path("configs/phase7.yaml")
RESULT = Path("reports/test_result.json")


def fingerprint(policy: dict) -> str:
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


def guard(cfg: dict, result: Path = RESULT) -> dict:
    """The frozen policy, or SystemExit with the reason the test fold may not be read."""
    pol = cfg.get("frozen_policy")
    if not pol:
        raise SystemExit("the test fold is read once, on a frozen policy (D92, D111): configs/phase7.yaml "
                         "`frozen_policy` is empty; it is set after the owner decisions of D122")
    if result.exists():
        done = json.loads(result.read_text())
        raise SystemExit(f"the test fold was already read on {done.get('date')} for policy "
                         f"{done.get('policy_sha256', '?')[:12]}: there is no second look (D92)")
    return pol


def main(argv: list[str] | None = None) -> None:
    guard(yaml.safe_load(P7.read_text()))
    sys.exit("the test-fold scoring is not built yet: it is written with the validation confirmation (ADR 0012, D120)")


if __name__ == "__main__":
    main()
