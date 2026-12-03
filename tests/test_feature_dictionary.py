"""Every feature has exactly one definition, and the dictionary covers every feature once."""
import json
from pathlib import Path

import pandas as pd
import yaml

from credit_risk.features.dictionary import build

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "configs" / "feature_manifest.json").read_text())
DEFS = yaml.safe_load((ROOT / "configs" / "feature_definitions.yaml").read_text())
RAW = pd.read_csv(ROOT / "configs" / "data_dictionary.csv")
RAW = set(RAW[RAW.table == "application_train"].column)
ALL = [f for b in MANIFEST["blocks"].values() for f in b["features"]]


def test_engineered_features_and_definitions_match_one_to_one():
    engineered = {f for f in ALL if f not in RAW}
    assert set(DEFS["features"]) == engineered


def test_every_definition_has_the_required_fields():
    for f, d in DEFS["features"].items():
        assert {"meaning", "how", "unit", "missing"} <= set(d), f


def test_every_block_is_described():
    assert set(DEFS["blocks"]) == set(MANIFEST["blocks"])


def test_raw_notes_name_form_features():
    assert set(DEFS["raw_notes"]) <= RAW & set(ALL)
    assert set(DEFS["raw_meaning"]) <= RAW & set(ALL)


def test_dictionary_covers_every_feature_once():
    df = build(ROOT / "configs" / "feature_manifest.json", ROOT / "configs" / "feature_definitions.yaml",
               ROOT / "configs" / "data_dictionary.csv", ROOT / "configs" / "feature_shapes.csv",
               ROOT / "configs" / "reason_codes.yaml")
    assert len(df) == len(ALL) == df.feature.nunique()
    assert df.meaning.str.len().min() > 0 and df.how.str.len().min() > 0
    assert (df[df.block == "bureau"].reason_group == "credit_bureau_history (not shown)").all()
    ext3 = df.set_index("feature").loc["EXT_SOURCE_3", "reason_group"]
    assert ext3.startswith("external_scores;") and "credit_bureau_history (not shown)" in ext3
    building = df[df.feature.str.endswith(("_AVG", "_MODE"))]
    assert building.meaning.str.startswith("Building where the client lives").all()
