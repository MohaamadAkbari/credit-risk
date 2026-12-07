"""The release bundle: what is registered, built into the image and served (ADR 0013, D132, D133).

    model.cbm          the seed 42 CatBoost C model in CatBoost's native format (no pickle)
    policy.json        the `frozen_policy` of configs/phase7.yaml (D128), its fingerprint checked on export and load
    reason_codes.yaml  the reason groups and their applicant-facing texts (D117)
    features.json      the 158 features in model order, the categorical ones, the manifest blocks the reason groups
                       refer to, and the feature manifest's hash
    schema.json        the input schema: per source table, the columns read, their type and the levels or range seen
                       in the recorded data release (configs/data_contract.json; D134)
    manifest.json      SHA-256 of every file above and of the source model file, the git commit, and the bundle id

The bundle id is the first 12 hex digits of a hash over the files' hashes, the source model's hash and the policy
fingerprint: the same artefacts always give the same id, whenever and wherever they are exported. `load` refuses a
bundle whose files do not match their hashes, whose id does not match, or whose policy is not the frozen one (D132).

Usage: python -m credit_risk.serve.bundle            export to data/models/phase8/bundle (make bundle)
       python -m credit_risk.serve.bundle --check    load and verify an exported bundle
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

from credit_risk.serve.records import TABLES, schema_from_contract

BUNDLE_DIR = Path("data/models/phase8/bundle")
MODEL_FILE = Path("data/models/phase6/cat_C.pkl")
FILES = ("model.cbm", "policy.json", "reason_codes.yaml", "features.json", "schema.json")
# The policy Phase 7 froze and tested (D128, D131). Serving another policy needs a new decision record and a code
# change here, never an edited file (D132).
FROZEN_POLICY = "a524b440a9fdd01ffeed0f54e418dcb61b03ab821b7bcd2f4024df2da4580323"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def policy_fingerprint(body: dict) -> str:
    """As credit_risk.policy.final.fingerprint: SHA-256 of the settings, keys sorted (tests check the two agree)."""
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def check_policy(pol: dict, expect: str | None = FROZEN_POLICY) -> None:
    body = {k: v for k, v in pol.items() if k != "fingerprint"}
    if policy_fingerprint(body) != pol.get("fingerprint"):
        raise ValueError("the policy differs from its fingerprint: it was edited after it was frozen (D128)")
    if expect is not None and pol["fingerprint"] != expect:
        raise ValueError(f"policy {pol['fingerprint'][:8]} is not the frozen policy {expect[:8]} that Phase 7 tested "
                         "(D132): a new policy needs a new decision record")


def bundle_id(files: dict, source_sha: str, policy_fp: str) -> str:
    body = json.dumps({"files": files, "source_model_sha256": source_sha, "policy_fingerprint": policy_fp},
                      sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def _git_commit() -> dict:
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True).stdout.strip())
        return {"git_commit": head, "git_dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "git_dirty": None}


def export(out: Path = BUNDLE_DIR, model_file: Path = MODEL_FILE, phase7: Path = Path("configs/phase7.yaml"),
           reasons: Path = Path("configs/reason_codes.yaml"), manifest: Path = Path("configs/feature_manifest.json"),
           contract: Path = Path("configs/data_contract.json"), expect: str | None = FROZEN_POLICY) -> dict:
    """Write the bundle from the frozen artefacts. Only the export unpickles the Phase 6 model file."""
    import pickle

    pol = dict(yaml.safe_load(Path(phase7).read_text())["frozen_policy"])
    check_policy(pol, expect)
    with open(model_file, "rb") as fh:
        rec = pickle.load(fh)
    m = rec["model"]
    if rec.get("id") != pol["model"] or m.lib != "catboost" or int(m.seed) != int(pol["seed"]):
        raise ValueError(f"{model_file} holds {rec.get('id')} ({m.lib}, seed {m.seed}), not the frozen "
                         f"{pol['model']} seed {pol['seed']}")
    cb = pickle.loads(m.blob)
    if cb.tree_count_ != m.rounds:
        cb.shrink(m.rounds)
    if list(cb.feature_names_) != list(m.features):
        raise ValueError("the CatBoost model's feature names differ from the candidate's feature list")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cb.save_model(str(out / "model.cbm"))
    (out / "policy.json").write_text(json.dumps(pol, indent=1, sort_keys=True) + "\n")
    shutil.copyfile(reasons, out / "reason_codes.yaml")
    man = json.loads(Path(manifest).read_text())
    cats = [cb.feature_names_[i] for i in cb.get_cat_feature_indices()]
    (out / "features.json").write_text(json.dumps({
        "model": pol["model"], "seed": int(m.seed), "rounds": int(m.rounds), "features": list(m.features),
        "categorical": cats, "blocks": {b: v["features"] for b, v in man["blocks"].items()},
        "feature_manifest_sha256": sha256_file(Path(manifest))}, indent=1) + "\n")
    (out / "schema.json").write_text(json.dumps(schema_from_contract(json.loads(Path(contract).read_text())),
                                                indent=1) + "\n")
    files = {f: sha256_file(out / f) for f in FILES}
    source = sha256_file(Path(model_file))
    record = {"bundle_id": bundle_id(files, source, pol["fingerprint"]), "files": files,
              "source_model": str(model_file), "source_model_sha256": source,
              "policy_fingerprint": pol["fingerprint"], **_git_commit()}
    (out / "manifest.json").write_text(json.dumps(record, indent=1) + "\n")
    return record


@dataclass
class Bundle:
    path: Path
    model: object               # catboost.CatBoostClassifier
    policy: dict
    features: list[str]
    categorical: list[str]
    blocks: dict
    reason_cfg: dict
    schema: dict
    manifest: dict

    @property
    def bundle_id(self) -> str:
        return self.manifest["bundle_id"]

    @property
    def version(self) -> str:
        """Model version in every response and log line (D133)."""
        return f"{self.policy['model']}-s{self.policy['seed']}/policy-{self.policy['fingerprint'][:8]}/bundle-{self.bundle_id}"


def load(path: Path = BUNDLE_DIR, expect: str | None = FROZEN_POLICY) -> Bundle:
    """Load a bundle after checking every hash, the bundle id and the policy (D132). ValueError on any mismatch."""
    from catboost import CatBoostClassifier

    path = Path(path)
    man = json.loads((path / "manifest.json").read_text())
    for f in FILES:
        got = sha256_file(path / f)
        if got != man["files"].get(f):
            raise ValueError(f"bundle file {f} does not match its hash in manifest.json (D132)")
    if bundle_id(man["files"], man["source_model_sha256"], man["policy_fingerprint"]) != man["bundle_id"]:
        raise ValueError("bundle id does not match the manifest's contents (D132)")
    pol = json.loads((path / "policy.json").read_text())
    check_policy(pol, expect)
    if pol["fingerprint"] != man["policy_fingerprint"]:
        raise ValueError("policy.json is not the policy recorded in manifest.json")
    schema = json.loads((path / "schema.json").read_text())
    for table, (_, cols) in TABLES.items():
        if list(schema[table]["columns"]) != list(cols):
            raise ValueError(f"the columns read from {table} differ from the bundle's schema.json: the leakage table "
                             "(configs/feature_availability.csv) or the feature code changed since the export (D132)")
    feats = json.loads((path / "features.json").read_text())
    model = CatBoostClassifier()
    model.load_model(str(path / "model.cbm"))
    if list(model.feature_names_) != feats["features"]:
        raise ValueError("model.cbm's features differ from features.json")
    return Bundle(path, model, pol, feats["features"], feats["categorical"], feats["blocks"],
                  yaml.safe_load((path / "reason_codes.yaml").read_text()),
                  schema, man)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Export or check the Phase 8 release bundle (ADR 0013, D133).")
    ap.add_argument("--out", default=BUNDLE_DIR, type=Path)
    ap.add_argument("--model-file", default=MODEL_FILE, type=Path)
    ap.add_argument("--check", action="store_true", help="load and verify an exported bundle; export nothing")
    a = ap.parse_args(argv)
    if not a.check:
        rec = export(a.out, a.model_file)
        print(f"exported bundle {rec['bundle_id']} to {a.out}")
    b = load(a.out)
    print(f"bundle {b.bundle_id} verified: {b.version}; {len(b.features)} features, {len(b.categorical)} categorical")


if __name__ == "__main__":
    main()
