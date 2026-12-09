"""configs/reason_codes.yaml must refer only to features that exist, and each feature to one group."""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "configs" / "reason_codes.yaml").read_text())
MANIFEST = json.loads((ROOT / "configs" / "feature_manifest.json").read_text())
ALL = {f for b in MANIFEST["blocks"].values() for f in b["features"]}


def members(g: dict) -> set:
    out = set(g.get("features", []))
    for b in g.get("blocks", []):
        out |= set(MANIFEST["blocks"][b]["features"])
    return out - set(g.get("except", []))


def test_listed_features_and_blocks_exist():
    for name, g in CFG["groups"].items():
        assert set(g.get("features", [])) <= ALL, name
        assert set(g.get("except", [])) <= ALL, name
        assert set(g.get("blocks", [])) <= set(MANIFEST["blocks"]), name
        for target, feats in g.get("missing_to", {}).items():
            assert target in CFG["groups"] and set(feats) <= members(g), name
    assert set(CFG["hidden"]) <= ALL


def test_each_feature_in_at_most_one_group():
    seen = {}
    for name, g in CFG["groups"].items():
        for f in members(g):
            assert f not in seen, f"{f} in {seen[f]} and {name}"
            seen[f] = name
    assert not set(CFG["hidden"]) & set(seen)


def test_no_credit_history_is_never_a_decline_reason():
    """Owner decision, 2 December 2026 (D53): the bureau group counts in the score but is never shown,
    and a missing external score 3 (no bureau history) goes to it."""
    assert CFG["groups"]["credit_bureau_history"]["show"] is False
    assert "BUR_NO_RECORD" in members(CFG["groups"]["credit_bureau_history"])
    ext = CFG["groups"]["external_scores"]
    assert set(ext["missing_to"]["credit_bureau_history"]) == {"EXT_SOURCE_3", "EXT_SOURCE_MEAN", "EXT_SOURCE_MIN"}


def test_external_score_values_give_the_external_scores_reason():
    """Owner decision, 2 December 2026 (D66)."""
    ext = members(CFG["groups"]["external_scores"])
    assert {"EXT_SOURCE_3", "EXT_SOURCE_MEAN", "EXT_SOURCE_MIN"} <= ext
    assert CFG["groups"]["external_scores"].get("show", True)
