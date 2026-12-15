"""`make redecide`: rescore logged decisions with the applicants' full records, after a feed loss (ADR 0015, D283; D255).

    python -m credit_risk.serve.redecide --log L --ids FILE --records FOLDER --out DIR [--application TABLE]

Reads the given decisions from the decision log (only read), rescores each applicant with the records now available,
through the bundle's own `Scorer` (the API's code path: features from the raw records, PD, exact SHAP values, the frozen
policy, reasons), and writes old and new decisions side by side:

    DIR/redecided.parquet   one row per decision id: applicant, request id, old PD / decision / route / reason groups,
                            new PD / decision / route / reason groups, `changed` (decision or route differs)
    DIR/redecide.json       the log it read, the bundle, how many decisions changed and how (old -> new)

It contacts nobody, changes no logged decision and writes nothing to the log: whether the affected applicants are
contacted is the owner's choice (D255). An applicant appears once per decision id; each distinct applicant is scored
once, since the system is deterministic per applicant (D147). `--ids` is a text file of decision ids (one per line), or
a Parquet or CSV file with a `decision_id` column. `--records` is a folder of Kaggle-schema tables, as `make score-batch`
reads (`--application` names the application table; data/interim with application_train for the stored scenarios).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.serve import bundle as bd
from credit_risk.serve.records import APPLICATION, read_interim, select
from credit_risk.serve.scorer import Scorer

CHUNK = 500


def read_ids(path: Path) -> list[str]:
    p = Path(path)
    if p.suffix == ".parquet":
        return pd.read_parquet(p, columns=["decision_id"])["decision_id"].astype(str).tolist()
    if p.suffix == ".csv":
        return pd.read_csv(p, usecols=["decision_id"], dtype=str)["decision_id"].tolist()
    return [ln.strip() for ln in p.read_text().splitlines() if ln.strip()]


def logged(log: Path, ids: list[str]) -> pd.DataFrame:
    """The logged decisions of `ids` (decision id, request id, applicant, PD, decision, route, reason groups)."""
    c = sqlite3.connect(f"{Path(log).resolve().as_uri()}?mode=ro", uri=True)
    try:
        c.execute("CREATE TEMP TABLE want (decision_id TEXT PRIMARY KEY)")
        c.executemany("INSERT OR IGNORE INTO want VALUES (?)", [(i,) for i in ids])
        d = pd.read_sql("SELECT d.decision_id, request_id, model_version, applicant_id, pd, decision, route, "
                        "reason_groups FROM decisions d JOIN want USING (decision_id)", c)
    finally:
        c.close()
    missing = sorted(set(ids) - set(d.decision_id))
    if missing:
        raise SystemExit(f"{len(missing)} decision id(s) are not in {log}, e.g. {missing[:3]}")
    d["reason_groups"] = d["reason_groups"].map(json.loads)
    return d.set_index("decision_id").loc[list(dict.fromkeys(ids))]


def rescore(scorer: Scorer, records: Path, application: str, applicant_ids) -> pd.DataFrame:
    """New PD, decision, route and reason groups per distinct applicant, with the records in `records`."""
    ids = np.sort(np.unique(np.asarray(applicant_ids, dtype="int64")))
    T = read_interim(records, ids, scorer.bundle.schema, application_table=application)
    found = set(T[APPLICATION]["SK_ID_CURR"].astype("int64").tolist())
    lost = sorted(set(ids.tolist()) - found)
    if lost:
        raise SystemExit(f"{len(lost)} applicant(s) are not in {records}/{application}, e.g. {lost[:3]}")
    outs = []
    for start in range(0, len(ids), CHUNK):
        out, _, _ = scorer.score_full(select(T, ids[start:start + CHUNK]))
        outs.append(out[["pd", "decision", "route", "reason_groups"]])
    return pd.concat(outs)


def redecide(log: Path, ids: list[str], records: Path, application: str = "application_train",
             bundle_dir: Path = bd.BUNDLE_DIR, scorer: Scorer | None = None) -> tuple[pd.DataFrame, dict]:
    scorer = scorer or Scorer(bd.load(bundle_dir), threads=-1)
    old = logged(log, ids)
    versions = sorted(set(old.model_version))
    if versions != [scorer.version]:
        raise SystemExit(f"the decisions were made by {versions}, the bundle is {scorer.version}: rescore with the "
                         "bundle that made them")
    new = rescore(scorer, records, application, old.applicant_id).reindex(old.applicant_id.to_numpy())
    out = pd.DataFrame({
        "request_id": old.request_id.to_numpy(), "applicant_id": old.applicant_id.to_numpy(),
        "old_pd": old.pd.to_numpy(), "old_decision": old.decision.to_numpy(), "old_route": old.route.to_numpy(),
        "old_reason_groups": old.reason_groups.to_numpy(),
        "new_pd": new.pd.to_numpy(dtype="float64"), "new_decision": new.decision.to_numpy(),
        "new_route": new.route.to_numpy(), "new_reason_groups": [list(g) for g in new.reason_groups],
    }, index=old.index)
    out["changed"] = (out.old_decision != out.new_decision) | (out.old_route != out.new_route)
    trans = out.groupby(["old_decision", "new_decision"]).size()
    meta = {"log": str(log), "model_version": scorer.version, "bundle_id": scorer.bundle.bundle_id,
            "records": str(records), "application_table": application, "decisions": int(len(out)),
            "applicants": int(out.applicant_id.nunique()), "changed": int(out.changed.sum()),
            "transitions": {f"{a} -> {b}": int(n) for (a, b), n in trans.items()}}
    return out, meta


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", required=True, type=Path)
    ap.add_argument("--ids", required=True, type=Path)
    ap.add_argument("--records", required=True, type=Path)
    ap.add_argument("--application", default="application_train")
    ap.add_argument("--bundle", default=bd.BUNDLE_DIR, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    out, meta = redecide(a.log, read_ids(a.ids), a.records, a.application, a.bundle)
    a.out.mkdir(parents=True, exist_ok=True)
    out.reset_index().to_parquet(a.out / "redecided.parquet", index=False)
    (a.out / "redecide.json").write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: meta[k] for k in ("decisions", "applicants", "changed", "transitions")}), file=sys.stderr)


if __name__ == "__main__":
    main()
