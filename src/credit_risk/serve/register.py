"""`make register`: the release bundle into the MLflow model registry (ADR 0013, D141, D152; step 4).

    make register                    register the verified bundle as model `credit-risk-system`, a new version with
                                     the bundle's lineage and the Phase 7 test result as tags, and point the alias
                                     `production` at it. Refused when the bundle was exported from an uncommitted tree
                                     or from another commit than HEAD (D152), and when its bundle id is already
                                     registered: running it twice never makes a second version
    make register ARGS=--check       download the version behind `production`, verify it as the service would (every
                                     hash, the bundle id, the pinned policy: D132) and compare every file with the local
                                     bundle, byte for byte -> reports/registry.md / .json
    make image-bundle                `--download build/bundle`: the verified `production` version, plus registry.json
                                     (model, version, run), for the image (D141; step 5)

The registry is the project's MLflow store (`sqlite:///data/models/mlflow.db`, as in Phases 5 and 6), with this
phase's artefacts under data/models/mlartifacts/ so the models backup covers them. SQLite cannot write there from
the Linux VM (the folder forbids deleting files), so this runs on the Mac. The service never calls the registry: the
image is built from the bundle that `--check` verified (D141).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from credit_risk.serve import bundle as bd

TRACKING = "sqlite:///data/models/mlflow.db"
ARTIFACTS = Path("data/models/mlartifacts")
EXPERIMENT = "p01-credit-risk-phase8"
MODEL = "credit-risk-system"
ALIAS = "production"
REPORTS = Path("reports")
FILES = (*bd.FILES, "manifest.json")


def _head() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def lineage_tags(b: bd.Bundle, test: dict) -> dict[str, str]:
    """What a registered version must say about itself: the bundle's lineage and the result it was released on."""
    s, ci = test["summary"], test["ci"]
    feats = json.loads((b.path / "features.json").read_text())
    return {
        "bundle_id": b.bundle_id, "model_version": b.version, "policy_fingerprint": b.policy["fingerprint"],
        "feature_manifest_sha256": feats["feature_manifest_sha256"],
        "source_model_sha256": b.manifest["source_model_sha256"], "git_commit": str(b.manifest["git_commit"]),
        "test_lift": f"{s['lift']:.4f}", "test_lift_ci": f"[{ci['lift'][0]:.4f}, {ci['lift'][1]:.4f}]",
        "test_declined": f"{s['declined']:.4f}", "test_age_ratio": f"{s['age_band']['repayer_ratio']:.4f}",
        "test_age_gate": "0.75 fallback (D98)" if test["gates"].get("age_d73") == "fallback" else "0.8 (D73)",
        "test_all_gates": str(all(v in (True, "fallback") for v in test["gates"].values())),
        "test_commit": str(test["git_commit"]), "decisions": "D131 (test), D141 (registry), D152 (release)",
    }


def _client(tracking: str):
    from mlflow.tracking import MlflowClient
    return MlflowClient(tracking_uri=tracking, registry_uri=tracking)


def register(bundle_dir: Path = bd.BUNDLE_DIR, tracking: str = TRACKING, artifacts: Path = ARTIFACTS,
             test_result: Path = Path("reports/test_result.json"), allow_dirty: bool = False,
             expect: str | None = bd.FROZEN_POLICY) -> dict:
    b = bd.load(bundle_dir, expect=expect)
    man = b.manifest
    if not allow_dirty:
        if man.get("git_dirty") is not False:
            raise SystemExit("the bundle was exported from an uncommitted tree: commit, then `make bundle`, then "
                             "register (D152)")
        if man.get("git_commit") != _head():
            raise SystemExit(f"the bundle was exported at {str(man.get('git_commit'))[:8]}, not at HEAD: run `make "
                             "bundle` again (D152)")
    c = _client(tracking)
    from mlflow.exceptions import MlflowException
    try:
        c.get_registered_model(MODEL)
        have = c.search_model_versions(f"name='{MODEL}'")
    except MlflowException:
        have = None
    for v in have or []:
        if v.tags.get("bundle_id") == b.bundle_id:
            raise SystemExit(f"bundle {b.bundle_id} is already registered as {MODEL} version {v.version}: nothing to do")
    tags = lineage_tags(b, json.loads(Path(test_result).read_text()))
    exp = c.get_experiment_by_name(EXPERIMENT)
    if exp is None:
        artifacts = Path(artifacts)
        artifacts.mkdir(parents=True, exist_ok=True)
        exp_id = c.create_experiment(EXPERIMENT, artifact_location=artifacts.resolve().as_uri())
    else:
        exp_id = exp.experiment_id
    run = c.create_run(exp_id, run_name=f"release bundle {b.bundle_id}", tags={**tags, "phase": "8", "adr": "0013"})
    rid = run.info.run_id
    c.log_artifacts(rid, str(bundle_dir), artifact_path="bundle")
    c.set_terminated(rid)
    if have is None:
        c.create_registered_model(MODEL, tags={"project": "p01-credit-risk", "adr": "0013"},
                                  description="The frozen Phase 7 decision system: model, policy, reason groups and "
                                              "input schema, served unchanged (ADR 0013).")
    mv = c.create_model_version(MODEL, source=f"{run.info.artifact_uri}/bundle", run_id=rid, tags=tags,
                                description=f"Release bundle {b.bundle_id} ({b.version}).")
    c.set_registered_model_alias(MODEL, ALIAS, mv.version)
    return {"model": MODEL, "version": int(mv.version), "alias": ALIAS, "run_id": rid, "source": mv.source,
            "bundle_id": b.bundle_id}


def check(bundle_dir: Path = bd.BUNDLE_DIR, tracking: str = TRACKING, reports: Path = REPORTS,
          expect: str | None = bd.FROZEN_POLICY) -> dict:
    """Download the `production` version and compare it with the local bundle, file by file (step 4's done-when)."""
    import mlflow.artifacts
    c = _client(tracking)
    mv = c.get_model_version_by_alias(MODEL, ALIAS)
    local = bd.load(bundle_dir, expect=expect)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(mlflow.artifacts.download_artifacts(artifact_uri=mv.source, dst_path=tmp, tracking_uri=tracking))
        got = bd.load(path, expect=expect)                    # every hash, the bundle id and the pinned policy
        files = {f: {"registry": bd.sha256_file(path / f), "local": bd.sha256_file(Path(bundle_dir) / f)}
                 for f in FILES}
    for v in files.values():
        v["identical"] = v["registry"] == v["local"]
    s = {"model": MODEL, "alias": ALIAS, "version": int(mv.version), "run_id": mv.run_id, "source": mv.source,
         "tags": dict(mv.tags), "registry_bundle_id": got.bundle_id, "local_bundle_id": local.bundle_id,
         "files": files, "versions": sorted(int(v.version) for v in c.search_model_versions(f"name='{MODEL}'"))}
    s["pass"] = (all(v["identical"] for v in files.values()) and got.bundle_id == local.bundle_id
                 == mv.tags.get("bundle_id"))
    write_report(s, reports)
    return s


def download(dest: Path, tracking: str = TRACKING, expect: str | None = bd.FROZEN_POLICY) -> dict:
    """The `production` version into `dest`, verified as the service will verify it, with registry.json beside the
    bundle files (not hashed: it names the registry entry the image was built from)."""
    import shutil

    import mlflow.artifacts
    c = _client(tracking)
    mv = c.get_model_version_by_alias(MODEL, ALIAS)
    dest = Path(dest)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(mlflow.artifacts.download_artifacts(artifact_uri=mv.source, dst_path=tmp, tracking_uri=tracking))
        got = bd.load(path, expect=expect)
        dest.mkdir(parents=True, exist_ok=True)
        for f in FILES:
            shutil.copyfile(path / f, dest / f)
    info = {"model": MODEL, "version": int(mv.version), "alias": ALIAS, "run_id": mv.run_id,
            "bundle_id": got.bundle_id}
    (dest / "registry.json").write_text(json.dumps(info, indent=1) + "\n")
    bd.load(dest, expect=expect)
    return info


def write_report(s: dict, out: Path = REPORTS) -> None:
    t = s["tags"]
    lines = [
        "# Model registry (ADR 0013, D141, D152)",
        "",
        "*Generated by `make register ARGS=--check` (`credit_risk.serve.register`) on the machine that holds the "
        "registry (`data/models/mlflow.db`). Do not edit by hand.*",
        "",
        f"`{s['model']}` version **{s['version']}** (alias `{s['alias']}`; versions in the registry: "
        f"{', '.join(map(str, s['versions']))}). Run `{s['run_id']}`.",
        "",
        "| Tag | Value |",
        "| --- | --- |",
        *[f"| `{k}` | {v} |" for k, v in sorted(t.items())],
        "",
        "## The registered bundle against the local one",
        "",
        "| File | Byte for byte | SHA-256 (first 12) |",
        "| --- | --- | --- |",
        *[f"| `{f}` | {'identical' if v['identical'] else '**DIFFERENT**'} | `{v['registry'][:12]}` |"
          for f, v in s["files"].items()],
        "",
        f"The downloaded version loads with every check the service makes (hashes, bundle id "
        f"`{s['registry_bundle_id']}`, the pinned policy). **Check: {'pass' if s['pass'] else 'FAIL'}.**",
        "",
    ]
    (Path(out) / "registry.md").write_text("\n".join(lines))
    (Path(out) / "registry.json").write_text(json.dumps(s, indent=1) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="verify the production version against the local bundle")
    ap.add_argument("--download", type=Path, default=None, help="copy the verified production version here (image)")
    ap.add_argument("--bundle", default=bd.BUNDLE_DIR, type=Path)
    ap.add_argument("--tracking", default=TRACKING)
    ap.add_argument("--artifacts", default=ARTIFACTS, type=Path)
    ap.add_argument("--reports", default=REPORTS, type=Path)
    ap.add_argument("--allow-dirty", action="store_true", help="rehearsal only: skip the clean-commit rule (D152)")
    a = ap.parse_args(argv)
    if a.download:
        info = download(a.download, a.tracking)
        print(f"{MODEL}@{ALIAS} = version {info['version']} (bundle {info['bundle_id']}) -> {a.download}")
        return
    if a.check:
        s = check(a.bundle, a.tracking, a.reports)
        print(f"{s['model']}@{s['alias']} = version {s['version']}: {'pass' if s['pass'] else 'FAIL'} "
              f"({a.reports}/registry.md)")
        raise SystemExit(0 if s["pass"] else 1)
    r = register(a.bundle, a.tracking, a.artifacts, allow_dirty=a.allow_dirty)
    print(f"registered {r['model']} version {r['version']} (alias {r['alias']}), bundle {r['bundle_id']}; now run "
          "`make register ARGS=--check`")


if __name__ == "__main__":
    main()
