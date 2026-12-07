"""`make score-batch`: score a folder of applications offline, on the API's code path (ADR 0013, D140; step 3).

Input: a folder of tables in the Kaggle schema, each `<table>.parquet` (as data/interim) or `<table>.csv` (as the raw
Kaggle download): the application file (`--application`, default Kaggle's unlabelled `application_test`) and bureau,
bureau_balance, previous_application, installments_payments, POS_CASH_balance, credit_card_balance. The rows of the
applicants are read once, then scored in chunks with the same `Scorer` as the API (features from the raw records,
PD, exact SHAP values, the frozen policy, reasons). Key checks apply as in the API (records.check_keys); the API's
size limits are counted, not enforced.

Output:
    data/models/phase8/batch/<label>_decisions.parquet   one row per applicant: PD, decision, route, notice reasons
                                                        (declines), risk factors (reviews), out-of-contract count,
                                                        model version; and, apart from them, gender, age band and thin
                                                        file for monitoring only (D137: never read by the scorer)
    reports/batch_<label>.md / .json                    decision mix against validation, out-of-contract values,
                                                        approval rates by gender and age band (no outcomes: the plain
                                                        approval ratio, not the D73 gate), and a sample sent through the
                                                        API that must match the batch exactly
Kaggle's application_test has no outcomes, so nothing is evaluated and the test fold (D92) is not involved; it is a
stand-in for production traffic and Phase 9's shifted population (D64, D97).
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.serve import bundle as bd
from credit_risk.serve.parity import approval_by_group
from credit_risk.serve.records import (
    APPLICATION,
    TABLES,
    contract_counts,
    out_of_contract_columns,
    read_interim,
    read_table,
    select,
)
from credit_risk.serve.schema import from_tables
from credit_risk.serve.scorer import Scorer

OUT = Path("data/models/phase8/batch")
REPORTS = Path("reports")
API_SAMPLE, CHUNK = 200, 10000
EXPECT_DECLINE_POINTS, EXPECT_FLAGGED = 0.02, 0.01      # D145 (6), written before the first run


def application_ids(folder: Path, application: str, limit: int = 0) -> np.ndarray:
    p = Path(folder)
    if (p / f"{application}.parquet").exists():
        ids = pd.read_parquet(p / f"{application}.parquet", columns=["SK_ID_CURR"]).SK_ID_CURR
    else:
        ids = pd.read_csv(p / f"{application}.csv", usecols=["SK_ID_CURR"]).SK_ID_CURR
    ids = np.sort(ids.to_numpy())
    return ids[:limit] if limit else ids


def monitoring_columns(folder: Path, application: str, ids, bureau: pd.DataFrame) -> pd.DataFrame:
    """Gender, age band and thin file per applicant, read apart from the scored records (D137; features.audit)."""
    from credit_risk.features.audit import audit_table
    app = read_table(folder, application, ["SK_ID_CURR", "CODE_GENDER", "DAYS_BIRTH", "NAME_CONTRACT_TYPE"], "SK_ID_CURR",
                [int(i) for i in ids])
    a = audit_table(app, bureau["SK_ID_CURR"])
    return a[["GENDER", "AGE_BAND", "THIN_FILE"]].rename(columns=str.lower)


def score_folder(scorer: Scorer, folder: Path, application: str, ids, chunk: int = CHUNK,
                 limits: dict | None = None) -> tuple[pd.DataFrame, dict, dict]:
    """Decisions for `ids`; also the tables (for the API sample) and the out-of-contract counts by column."""
    t0 = time.perf_counter()
    T = read_interim(folder, ids, scorer.bundle.schema, application_table=application)
    t_read = time.perf_counter() - t0
    outs, cols = [], {}
    for start in range(0, len(ids), chunk):
        part = select(T, ids[start:start + chunk])
        out, _, _ = scorer.score_full(part)
        out["out_of_contract"] = contract_counts(part, scorer.bundle.schema).reindex(out.index).to_numpy()
        for k, v in out_of_contract_columns(part, scorer.bundle.schema).items():
            cols[k] = cols.get(k, 0) + v
        outs.append(out)
    out = pd.concat(outs)
    out["notice_reasons"] = [r if d == "decline" else [] for r, d in zip(out.reasons, out.decision, strict=True)]
    out["risk_factors"] = [r if d == "review" else [] for r, d in zip(out.reasons, out.decision, strict=True)]
    over = 0
    if limits:
        n = {t: (T[t].groupby("SK_ID_CURR").size() if t != "bureau_balance" else
                 T[t].merge(T["bureau"][["SK_ID_BUREAU", "SK_ID_CURR"]], on="SK_ID_BUREAU").groupby("SK_ID_CURR").size())
             for t in TABLES if t != APPLICATION}
        bad = set()
        for t, s in n.items():
            bad |= set(s.index[s > limits[t]])
        over = len(bad)
    timing = {"read_s": t_read, "score_s": time.perf_counter() - t0 - t_read, "applicants": int(len(out))}
    return out, {"tables": T, "columns": cols, "over_limits": over}, timing


def api_sample(out: pd.DataFrame, T: dict, ids, settings: Path, n: int = API_SAMPLE) -> dict:
    """`n` applicants of the batch sent one at a time through the API (in-process): PD, decision and reasons must
    equal the batch's exactly (one code path, D140)."""
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    pick = np.sort(np.random.default_rng(140).choice(np.asarray(ids), min(n, len(ids)), replace=False))
    objs = from_tables(select(T, pick), pick)
    same = []
    with tempfile.TemporaryDirectory() as tmp:
        client = TestClient(create_app(settings, auth=False, log_path=Path(tmp) / "log.sqlite"))
        for i, obj in zip(pick, objs, strict=True):
            d = client.post("/score", json={"applicants": [obj]}).json()["decisions"][0]
            b = out.loc[i]
            same.append(d["pd"] == b["pd"] and d["decision"] == b["decision"] and d["route"] == b["route"]
                        and d["notice_reasons"] == list(b["notice_reasons"]) and d["risk_factors"] == list(b["risk_factors"])
                        and d["no_shown_reason"] == bool(b["no_shown_reason"]))
    return {"sent": int(len(pick)), "identical": int(sum(same))}


def summarise(out: pd.DataFrame, extra: dict, timing: dict, api: dict, groups: dict, scorer: Scorer, label: str,
              folder: Path, application: str) -> dict:
    shares = out.decision.value_counts(normalize=True)
    parity = json.loads(Path("reports/serving_parity.json").read_text())
    par = parity["decisions"]["shares"]
    mean_pd_valid = json.loads(Path("reports/decision_policy.json").read_text())["valid"]["mean_pd"]
    flagged = float((out.out_of_contract > 0).mean())
    named = {k.replace(f"{APPLICATION}.", f"{application}.", 1): v for k, v in extra["columns"].items()}   # F7
    top = dict(sorted(named.items(), key=lambda kv: -kv[1])[:10])
    s = {"label": label, "input": f"{folder}/{application}", "version": scorer.version, "applicants": int(len(out)),
         "shares": {k: float(shares.get(k, 0.0)) for k in ("approve", "review", "decline")}, "valid_shares": par,
         "routes": {k: int(v) for k, v in out.route.value_counts().sort_index().items()},
         "mean_pd": float(out.pd.mean()), "valid_mean_pd": float(mean_pd_valid),
         "pd_quantiles": {q: float(out.pd.quantile(q)) for q in (0.1, 0.5, 0.9, 0.99)},
         "flagged_share": flagged, "flagged_applicants": int((out.out_of_contract > 0).sum()),
         "flagged_columns": top, "over_limits": extra["over_limits"], "api_sample": api, "groups": groups,
         "no_shown_reason": int(out.no_shown_reason.sum()),
         "valid_groups": parity.get("auto_approval_by_group"),
         "timing": timing}
    s["expected"] = {"decline_within_2_points": abs(s["shares"]["decline"] - par["decline"]) <= EXPECT_DECLINE_POINTS,
                     "flagged_under_1pct": flagged < EXPECT_FLAGGED}
    s["gates"] = {"batch_equals_api": api["identical"] == api["sent"] > 0,
                  "no_reasonless_decision": s["no_shown_reason"] == 0,
                  "every_applicant_scored": s["applicants"] == timing["applicants"]}
    return s


def write_report(s: dict, out: Path = REPORTS) -> None:
    yes = lambda b: "**held**" if b else "**did not hold**"  # noqa: E731
    sh, vs, g = s["shares"], s["valid_shares"], s["groups"]
    t = s["timing"]
    lines = [
        f"# Batch scoring, `{s['label']}` (ADR 0013, D140)",
        "",
        "*Generated by `make score-batch` (`credit_risk.serve.batch`). No outcomes exist for these applicants, so "
        "nothing here is evaluated, and the test fold is not involved. Do not edit by hand.*",
        "",
        f"Input: `{s['input']}`. Served: `{s['version']}`. {s['applicants']:,} applicants scored in "
        f"{t['read_s'] + t['score_s']:.0f} s (reading {t['read_s']:.0f} s, scoring {t['score_s']:.0f} s: "
        f"{s['applicants'] / max(t['score_s'], 1e-9):,.0f} applicants per second).",
        "",
        "## Check",
        "",
        "| Check | Result | Gate |",
        "| --- | --- | --- |",
        f"| {s['api_sample']['sent']} applicants sent one at a time through the API equal the batch (PD, decision, "
        f"route, reasons) | {s['api_sample']['identical']} identical | "
        f"{'**pass**' if s['gates']['batch_equals_api'] else '**FAIL**'} |",
        f"| Declines and reviews with no shown reason (D159) | {s['no_shown_reason']} | "
        f"{'**pass**' if s['gates']['no_reasonless_decision'] else '**FLAGGED**: the owner decides (D159)'} |",
        "",
        "## Decisions against validation",
        "",
        "| | This batch | Validation (served, `reports/serving_parity.md`) | Difference |",
        "| --- | --- | --- | --- |",
        *[f"| {k} | {sh[k]:.2%} | {vs[k]:.2%} | {100 * (sh[k] - vs[k]):+.2f} points |" for k in ("approve", "review", "decline")],
        f"| mean PD | {s['mean_pd']:.2%} | {s['valid_mean_pd']:.2%} | {100 * (s['mean_pd'] - s['valid_mean_pd']):+.2f} points |",
        "",
        "Routes: " + ", ".join(f"{k} {v:,}" for k, v in s["routes"].items()) + ". PD quantiles (10%, 50%, 90%, 99%): "
        + ", ".join(f"{v:.1%}" for v in s["pd_quantiles"].values()) + ".",
        "",
        "## Values outside the recorded release (scored and counted, D134)",
        "",
        f"{s['flagged_applicants']:,} applicants ({s['flagged_share']:.2%}) carry at least one. "
        f"{s['over_limits']} applicants exceed the API's size limits (D148; counted here, not enforced).",
        "",
        "| Column | Values |",
        "| --- | --- |",
        *[f"| `{k}` | {v:,} |" for k, v in s["flagged_columns"].items()],
        "",
        "## Auto-approval by group (for Phase 9; not the D73 gate, which needs repayment outcomes)",
        "",
        "| Group | Auto-approval rate | Lowest / highest | Validation, same measure |",
        "| --- | --- | --- | --- |",
        *[f"| {grp} | " + ", ".join(f"{k} {v:.1%}" for k, v in g[grp]["rates"].items()) + f" | {g[grp]['ratio']:.3f} | "
          + (f"{s['valid_groups'][grp]['ratio']:.3f}" if s.get("valid_groups") else "—") + " |"
          for grp in ("gender", "age_band")],
        "",
        "Gender and age band are read apart from the scored records and never reach the scorer (D137).",
        "",
        "## Against the expected results (D145, item 6, written before the first run)",
        "",
        f"- The decline share is within 2 points of validation's: {yes(s['expected']['decline_within_2_points'])} "
        f"({100 * (sh['decline'] - vs['decline']):+.2f} points).",
        f"- Under 1% of applicants carry an out-of-contract value: {yes(s['expected']['flagged_under_1pct'])} "
        f"({s['flagged_share']:.2%}).",
        "",
    ]
    (Path(out) / f"batch_{s['label']}.md").write_text("\n".join(lines))
    (Path(out) / f"batch_{s['label']}.json").write_text(json.dumps(s, indent=1) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", default=Path("data/interim"), type=Path, help="folder of Kaggle-schema tables")
    ap.add_argument("--application", default="application_test", help="the application table's file name")
    ap.add_argument("--label", default="application_test")
    ap.add_argument("--bundle", default=bd.BUNDLE_DIR, type=Path)
    ap.add_argument("--settings", default=Path("configs/serving.yaml"), type=Path)
    ap.add_argument("--limit", default=0, type=int, help="score only the first N applicants (by SK_ID_CURR)")
    ap.add_argument("--chunk", default=CHUNK, type=int)
    ap.add_argument("--api-sample", default=API_SAMPLE, type=int)
    ap.add_argument("--out", default=OUT, type=Path)
    ap.add_argument("--reports", default=REPORTS, type=Path)
    a = ap.parse_args(argv)
    scorer = Scorer(bd.load(a.bundle))
    limits = json.loads(Path("configs/serving_limits.json").read_text())["max_rows_per_applicant"]
    ids = application_ids(a.input, a.application, a.limit)
    out, extra, timing = score_folder(scorer, a.input, a.application, ids, a.chunk, limits)
    mon = monitoring_columns(a.input, a.application, ids, extra["tables"]["bureau"])
    api = api_sample(out, extra["tables"], ids, a.settings, a.api_sample) if a.api_sample else {"sent": 0, "identical": 0}
    s = summarise(out, extra, timing, api, approval_by_group(out.decision, mon), scorer, a.label, a.input, a.application)
    a.out.mkdir(parents=True, exist_ok=True)
    cols = ["pd", "decision", "route", "notice_reasons", "risk_factors", "no_shown_reason", "out_of_contract"]
    res = out[cols].assign(notice_reasons=out.notice_reasons.map(json.dumps),
                           risk_factors=out.risk_factors.map(json.dumps), model_version=scorer.version)
    res.join(mon).to_parquet(a.out / f"{a.label}_decisions.parquet")
    write_report(s, a.reports)
    print(f"reports/batch_{a.label}.md: {s['applicants']:,} scored; batch equals API: {s['gates']['batch_equals_api']}; "
          f"expected results: {s['expected']}")


if __name__ == "__main__":
    main()
