"""`make retrain-registry-test` (ADR 0015, D284, R4.3): promotion and rollback, rehearsed on a COPY of the registry.

    1  the real registry (data/models/mlflow.db with any -wal/-shm, and every file under data/models/mlartifacts) is
       hashed, and its `production` alias read through a read-only, immutable SQLite connection (D273's way)
    2  every R4.2 candidate is refused: a candidate whose gates failed has no bundle and is never registered
    3  mlflow.db and data/models/mlartifacts are copied to a scratch folder, and every URI in the copied database that
       names the real artefact folder is rewritten to the copy's (none may remain): MLflow only ever opens the copy
    4  the passing candidate's bundle (`make retrain`, configs/retrain/champion.yaml) is registered in the copy as a
       new version of `credit-risk-system`, in an experiment whose artefacts live in the scratch folder (never in
       data/models/mlartifacts), with the alias `challenger`
    5  promotion: `production` -> the new version; `serve.register.check` and `download` must return the candidate,
       verified as the service verifies a bundle (every hash, the bundle id, the candidate's pinned policy)
    6  rollback: `production` -> the version it named before; `check` and `download` must return the served Phase 8
       bundle byte for byte, with the frozen policy a524b440
    7  the real registry is hashed and read again: every hash and the `production` alias unchanged

Needs MLflow, so it runs on the Mac (`make register` did too). Writes data/models/phase10/retrain/registry_test.json;
the scratch folder is deleted unless --keep.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from credit_risk.serve import bundle as bd
from credit_risk.serve import register as rg

DB = Path("data/models/mlflow.db")
RETRAIN = Path("data/models/phase10/retrain")
OUT = RETRAIN / "registry_test.json"
EXPERIMENT = "p01-credit-risk-phase10-registry-test"
CHALLENGER = "challenger"
REFUSED = ("shuffled", "cap12")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def registry_state(db: Path | None = None, artifacts: Path | None = None) -> dict:
    """Hashes of the registry's files and its aliases, read without writing (immutable=1: no lock, no journal)."""
    db, artifacts = Path(db or DB), Path(artifacts or rg.ARTIFACTS)
    files = {str(p): sha256_file(p) for p in sorted(Path(db).parent.glob(Path(db).name + "*")) if p.is_file()}
    tree = {str(p.relative_to(artifacts)): sha256_file(p) for p in sorted(Path(artifacts).rglob("*")) if p.is_file()}
    con = sqlite3.connect(f"file:{Path(db).resolve()}?mode=ro&immutable=1", uri=True)
    try:
        aliases = {f"{n}@{a}": int(v) for n, a, v in
                   con.execute("SELECT name, alias, version FROM registered_model_aliases ORDER BY name, alias")}
        versions = sorted(int(v) for (v,) in con.execute("SELECT version FROM model_versions WHERE name = ?",
                                                         (rg.MODEL,)))
    finally:
        con.close()
    h = hashlib.sha256(json.dumps({"files": files, "tree": tree}, sort_keys=True).encode()).hexdigest()
    return {"db_files": files, "artifact_files": len(tree), "artifacts_sha256": hashlib.sha256(
        json.dumps(tree, sort_keys=True).encode()).hexdigest(), "aliases": aliases, "versions": versions,
        "sha256": h}


def candidate(name: str) -> tuple[dict, Path | None]:
    res = json.loads((RETRAIN / name / "result.json").read_text())
    b = RETRAIN / name / "bundle"
    return res, (b if (b / "manifest.json").exists() else None)


def refusals() -> dict:
    """R4.2: a failed candidate has no bundle, so there is nothing a registration could take."""
    out = {}
    for name in REFUSED:
        res, b = candidate(name)
        out[name] = {"passed": res["passed"], "failed_gates": res["failed_gates"], "bundle": b is not None,
                     "refused": (not res["passed"]) and b is None}
    return out


def repoint(db: Path, old: str, new: str) -> int:
    """Every text field of the copied database that starts with `old` (the real artefact folder's URI) now starts
    with `new`. Returns how many fields changed; refuses if any mention of `old` is left."""
    con = sqlite3.connect(db)
    n = 0
    try:
        tables = [t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for t in tables:
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")') if "CHAR" in r[2].upper()
                    or "TEXT" in r[2].upper()]
            for c in cols:
                cur = con.execute(f'UPDATE "{t}" SET "{c}" = ? || substr("{c}", ?) WHERE substr("{c}", 1, ?) = ?',
                                  (new, len(old) + 1, len(old), old))
                n += cur.rowcount
        con.commit()
        left = sum(con.execute(f'SELECT count(*) FROM "{t}" WHERE "{c}" LIKE ?', (f"%{old}%",)).fetchone()[0]
                   for t in tables for c in [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')
                                             if "CHAR" in r[2].upper() or "TEXT" in r[2].upper()])
    finally:
        con.close()
    if left:
        raise SystemExit(f"{left} field(s) of the copy still name the real artefact folder: stopped")
    return n


def register_copy(c, bundle_dir: Path, res: dict, artifacts: Path) -> int:
    """The candidate as a new version in the COPY, artefacts under the scratch folder, alias `challenger`."""
    b = bd.load(bundle_dir, expect=res["policy"]["fingerprint"])
    exp = c.get_experiment_by_name(EXPERIMENT)
    exp_id = exp.experiment_id if exp else c.create_experiment(EXPERIMENT, artifact_location=artifacts.as_uri())
    tags = {"bundle_id": b.bundle_id, "policy_fingerprint": res["policy"]["fingerprint"], "model": res["candidate"],
            "seed": str(res["seed"]), "gates": "pass", "retrain_config": res["name"], "phase": "10", "adr": "0015"}
    run = c.create_run(exp_id, run_name=f"retrained {res['name']} {b.bundle_id}", tags=tags)
    c.log_artifacts(run.info.run_id, str(bundle_dir), artifact_path="bundle")
    c.set_terminated(run.info.run_id)
    mv = c.create_model_version(rg.MODEL, source=f"{run.info.artifact_uri}/bundle", run_id=run.info.run_id,
                                tags=tags, description=f"Retrained candidate {res['name']} (ADR 0015 R4.3 rehearsal).")
    c.set_registered_model_alias(rg.MODEL, CHALLENGER, mv.version)
    return int(mv.version)


def served(dest: Path, tracking: str, expect: str) -> dict:
    """What a deployment would take: `production`, downloaded and verified (`make image-bundle`'s path)."""
    info = rg.download(dest, tracking=tracking, expect=expect)
    info["files"] = {f: sha256_file(dest / f) for f in rg.FILES}
    return info


def run(name: str = "champion", keep: bool = False) -> dict:
    before = registry_state()
    if before["aliases"].get(f"{rg.MODEL}@{rg.ALIAS}") is None:
        raise SystemExit(f"the real registry has no {rg.MODEL}@{rg.ALIAS}: nothing to roll back to")
    res, bundle_dir = candidate(name)
    if not res["passed"] or bundle_dir is None:
        raise SystemExit(f"{name} did not pass its gates: refused, never registered (R4.2)")
    out = {"machine": f"{platform.system()} {platform.machine()}", "candidate": name,
           "candidate_bundle": bd.load(bundle_dir, expect=res["policy"]["fingerprint"]).bundle_id,
           "real_before": before, "refused": refusals()}
    scratch = Path(tempfile.mkdtemp(prefix="registry-test-"))
    try:
        for p in DB.parent.glob(DB.name + "*"):               # the database and its journal files, if any
            shutil.copyfile(p, scratch / p.name)
        shutil.copytree(rg.ARTIFACTS, scratch / "mlartifacts")
        out["uris_repointed"] = repoint(scratch / DB.name, rg.ARTIFACTS.resolve().as_uri(),
                                        (scratch / "mlartifacts").resolve().as_uri())
        tracking = f"sqlite:///{(scratch / DB.name).resolve()}"
        c = rg._client(tracking)
        v1 = int(c.get_model_version_by_alias(rg.MODEL, rg.ALIAS).version)
        v2 = register_copy(c, bundle_dir, res, (scratch / "mlartifacts" / "registry-test").resolve())
        out |= {"production_before": v1, "challenger": v2}
        reports = scratch / "reports"                         # `check` writes a report: never over reports/registry.md
        reports.mkdir()
        c.set_registered_model_alias(rg.MODEL, rg.ALIAS, v2)
        promo = rg.check(bundle_dir, tracking=tracking, reports=reports, expect=res["policy"]["fingerprint"])
        got = served(scratch / "promoted", tracking, res["policy"]["fingerprint"])
        out["promoted"] = {"version": promo["version"], "check_pass": promo["pass"], "bundle_id": got["bundle_id"],
                           "is_candidate": got["bundle_id"] == out["candidate_bundle"]}
        c.set_registered_model_alias(rg.MODEL, rg.ALIAS, v1)  # the rollback: one alias move
        back = rg.check(bd.BUNDLE_DIR, tracking=tracking, reports=reports, expect=bd.FROZEN_POLICY)
        got = served(scratch / "rolled_back", tracking, bd.FROZEN_POLICY)
        live = {f: sha256_file(bd.BUNDLE_DIR / f) for f in rg.FILES}
        out["rolled_back"] = {"version": back["version"], "check_pass": back["pass"], "bundle_id": got["bundle_id"],
                              "identical_to_served": got["files"] == live,
                              "policy": bd.load(scratch / "rolled_back", expect=bd.FROZEN_POLICY).policy[
                                  "fingerprint"]}
        out["copy_versions"] = sorted(int(v.version) for v in c.search_model_versions(f"name='{rg.MODEL}'"))
    finally:
        if keep:
            print(f"scratch kept: {scratch}", file=sys.stderr)
        else:
            shutil.rmtree(scratch, ignore_errors=True)
    out["real_after"] = after = registry_state()
    out["real_untouched"] = after == before
    out["pass"] = (out["real_untouched"] and out["uris_repointed"] > 0 and all(r["refused"] for r in out["refused"].values())
                   and out["promoted"]["check_pass"] and out["promoted"]["is_candidate"]
                   and out["rolled_back"]["check_pass"] and out["rolled_back"]["identical_to_served"]
                   and out["rolled_back"]["version"] == v1)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--candidate", default="champion")
    ap.add_argument("--keep", action="store_true", help="keep the scratch registry copy (its path is printed)")
    a = ap.parse_args(argv)
    out = run(a.candidate, a.keep)
    print(json.dumps({k: out[k] for k in ("promoted", "rolled_back", "real_untouched", "pass")}, indent=1))
    if not out["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
