"""Validation halves A and B for Phase 9 (ADR 0014, D176, D190), locked by a manifest.

The test fold stays closed (D132, D92), so every labelled monitoring stream comes from the validation fold, split in
two over whole persons (the person key of D49, `credit_risk.data.split.PERSON_KEY`), stratified on each person's worst
outcome, seed 42:

    A   the reference profile, the null distributions and thresholds, the reviewer calibration factor (D180, D183, D184)
    B   every labelled scenario, the stable one included, so false-alarm rates are measured out of sample (D186)

The manifest (`configs/monitor_halves.json`) holds the counts, default rates and a SHA-256 of each half's sorted IDs;
`load_halves` refuses a halves file that differs from it, as `load_split` does for the folds.

Usage: python -m credit_risk.monitor.halves   (or: make monitor-halves)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

from credit_risk.data.io import load
from credit_risk.data.split import PERSON_KEY, fingerprint, load_split, person_groups
from credit_risk.paths import INTERIM

SEED = 42
HALVES_FILE = Path("data/models/phase9/halves.parquet")
MANIFEST = Path("configs/monitor_halves.json")


def make_halves(valid: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    """valid: SK_ID_CURR, TARGET and the PERSON_KEY columns of the validation applicants -> SK_ID_CURR, TARGET, half.

    Whole persons go to one half; stratification uses each person's worst outcome; row order does not matter."""
    valid = valid.sort_values("SK_ID_CURR").reset_index(drop=True)
    valid = valid.assign(PERSON=person_groups(valid).to_numpy())
    people = valid.groupby("PERSON", sort=True)["TARGET"].max().reset_index()
    a, b = train_test_split(people, test_size=0.5, stratify=people["TARGET"], random_state=seed)
    half = pd.concat([a.assign(half="A"), b.assign(half="B")])[["PERSON", "half"]]
    out = valid.merge(half, on="PERSON", how="left")
    return out[["SK_ID_CURR", "TARGET", "half"]].sort_values("SK_ID_CURR").reset_index(drop=True)


def manifest(halves: pd.DataFrame, seed: int = SEED) -> dict:
    parts = {}
    for h in ("A", "B"):
        p = halves[halves.half == h]
        parts[h] = {"rows": int(len(p)), "defaults": int(p.TARGET.sum()), "default_rate": round(float(p.TARGET.mean()), 5),
                    "sha256_ids": fingerprint(p.SK_ID_CURR)}
    return {"source": "validation fold of configs/split_manifest.json (the test fold is not read: D132, D176)",
            "seed": seed, "unit": "person group of SK_ID_CURR", "person_key": PERSON_KEY,
            "stratified_on": "TARGET (any default per person)", "halves": parts}


def load_halves(path: Path = HALVES_FILE, manifest_path: Path = MANIFEST) -> pd.DataFrame:
    """Read the halves (indexed by SK_ID_CURR), refusing them if either differs from the locked manifest."""
    h = pd.read_parquet(path)
    locked = json.loads(Path(manifest_path).read_text())["halves"]
    bad = [x for x in ("A", "B") if fingerprint(h.SK_ID_CURR[h.half == x]) != locked[x]["sha256_ids"]]
    if bad:
        raise ValueError(f"{path} differs from {manifest_path} for half {bad}: rebuild with `make monitor-halves`")
    return h.set_index("SK_ID_CURR")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--interim", default=INTERIM, type=Path)
    ap.add_argument("--out", default=HALVES_FILE, type=Path)
    ap.add_argument("--manifest", default=MANIFEST, type=Path)
    ap.add_argument("--relock", action="store_true", help="overwrite a manifest that differs (a new decision record)")
    a = ap.parse_args(argv)
    split = load_split()
    valid_ids = split.index[split.fold == "valid"]
    keys = load(a.interim, "application_train", ["SK_ID_CURR", *PERSON_KEY])
    valid = keys[keys.SK_ID_CURR.isin(valid_ids)].merge(split[["TARGET"]], left_on="SK_ID_CURR", right_index=True)
    halves = make_halves(valid)
    m = manifest(halves)
    if a.manifest.exists() and not a.relock:
        old = json.loads(a.manifest.read_text())
        if old["halves"] != m["halves"]:
            raise SystemExit(f"the halves differ from {a.manifest}; refusing (pass --relock with a decision record)")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    halves.to_parquet(a.out, index=False)
    a.manifest.write_text(json.dumps(m, indent=1) + "\n")
    print({h: (v["rows"], v["default_rate"]) for h, v in m["halves"].items()}, "->", a.out, a.manifest)


if __name__ == "__main__":
    main()
