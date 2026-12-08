"""`make serve-check`: the D135 sample check THROUGH THE API, for any platform (ADR 0013, D110, D135, D153).

A fixed sample of 2,000 validation applicants (the same on every platform) is sent to the service ONE APPLICANT PER
REQUEST, as raw records built from data/interim (credit_risk.serve.schema.from_tables). Each answer is compared with
references the service never sees:

    PD         the seed 42 predictions recorded on the Mac in Phase 6 (D104): within 1e-12
    decision   Phase 7's `apply_frozen` with the configs' economics and Phase 7's D53 flags (D150): identical
    reasons    the texts of Phase 7's reason groups (configs/reason_codes.yaml): notice reasons on a decline, risk
               factors on a review (D151), none on an approval: identical
    audit      the first 100 applicants sent again with another age band and gender: identical answers (D137)

Targets: in-process (FastAPI's test client, the default) or a running service (`--url`, with the key in the variable
CREDIT_RISK_API_KEY): the container (step 5) and AWS (step 6). Client and server times are reported, single client,
sequential (latency under load is measured separately, D149).

Resumable (`--time-budget`): answers are appended to data/models/phase8/api_check/<label>_<bundle>_<code>.jsonl.
Output: reports/api_check_<label>.md and .json (measured, so not in `make check-reports`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.paths import INTERIM
from credit_risk.serve import bundle as bd
from credit_risk.serve.records import read_interim
from credit_risk.serve.schema import from_tables

CACHE = Path("data/models/phase8/api_check")
REPORTS = Path("reports")
N, AUDIT_N, SEED, PD_TOL = 2000, 100, 135, 1e-12
OTHER_AUDIT = {"gender": "M", "age_band": "65+"}


def sample_ids(split: pd.DataFrame, n: int = N) -> np.ndarray:
    valid = split.index[split.fold == "valid"].to_numpy()
    return np.sort(np.random.default_rng(SEED).choice(valid, n, replace=False))


def make_client(url: str | None, settings: Path, log: Path | None):
    if url:
        import httpx2
        key = os.environ.get("CREDIT_RISK_API_KEY")
        if not key:
            raise SystemExit("set CREDIT_RISK_API_KEY to the service's key")
        return httpx2.Client(base_url=url, headers={"X-API-Key": key}, timeout=30)
    from fastapi.testclient import TestClient

    from credit_risk.serve.api import create_app
    return TestClient(create_app(settings, auth=False, log_path=log))


RETRIES = 5                     # a running service only: transport failures (e.g. a tunnel reopening), 3 s apart


def call(client, obj: dict) -> dict:
    for attempt in range(RETRIES + 1):
        t0 = time.perf_counter()
        try:
            r = client.post("/score", json={"request_id": "api-check", "applicants": [obj]})
            break
        except OSError as e:                         # httpx2's transport errors are not OSError: see _transport_error
            err = e
        except Exception as e:  # noqa: BLE001
            if not _transport_error(e):
                raise
            err = e
        if attempt == RETRIES:
            raise SystemExit(f"no answer after {RETRIES + 1} tries ({type(err).__name__}: {err}). Is the tunnel open? "
                             "The answers so far are kept: run the same command again to continue.") from None
        time.sleep(3)
    ms = 1e3 * (time.perf_counter() - t0)
    if r.status_code != 200:
        return {"status": r.status_code, "error": r.text[:500], "client_ms": ms}
    body = r.json()
    return {"status": 200, **body["decisions"][0], "server_ms": body["server_ms"], "client_ms": ms,
            "model_version": body["model_version"]}


def _transport_error(e: Exception) -> bool:
    """httpx2's connection-level errors (refused, reset, disconnected); a retried call can at worst log one decision
    twice on the server, never change an answer."""
    try:
        import httpx2
    except ImportError:
        return False
    return isinstance(e, httpx2.TransportError)


def quantiles(v) -> dict:
    v = pd.Series(v, dtype="float64")
    return {"n": int(len(v)), "median": float(v.median()), "p95": float(v.quantile(0.95)),
            "p99": float(v.quantile(0.99)), "max": float(v.max())}


def compare(res: pd.DataFrame, audit: pd.DataFrame, ref_p: pd.Series, ref: dict, texts: dict) -> dict:
    ok = res[res.status == 200]
    ids = ok.applicant_id.to_numpy()
    names = {0: "approve", 1: "review", 2: "decline"}
    want_dec = ref["code"].loc[ids].map(names).to_numpy()
    want_txt = [[texts[g] for g in ref["reasons"].get(i, [])] if names[ref["code"].loc[i]] != "approve" else []
                for i in ids]
    got_txt = [r.notice_reasons if r.decision == "decline" else r.risk_factors if r.decision == "review" else []
               for r in ok.itertuples()]
    both_empty = [(r.notice_reasons == [] or r.decision == "decline") and (r.risk_factors == [] or r.decision == "review")
                  for r in ok.itertuples()]
    keep = ["pd", "decision", "route", "notice_reasons", "risk_factors"]
    a = audit.set_index("applicant_id")
    o = ok.set_index("applicant_id").loc[a.index]
    same_audit = [all(json.dumps(o.loc[i, k]) == json.dumps(a.loc[i, k]) for k in keep) for i in a.index]
    return {"sent": int(len(res)), "answered": int(len(ok)), "errors": int((res.status != 200).sum()),
            "pd_max_diff": float(np.abs(ok.pd.to_numpy() - ref_p.loc[ids].to_numpy()).max()),
            "decisions_identical": int((ok.decision.to_numpy() == want_dec).sum()),
            "reasons_identical": int(sum(g == w for g, w in zip(got_txt, want_txt, strict=True))),
            "reason_fields_consistent": int(sum(both_empty)),
            "out_of_contract": int(ok.out_of_contract.sum()),
            "no_shown_reason": int(ok.no_shown_reason.sum()),
            "versions": sorted(set(ok.model_version)),
            "audit_sent": int(len(a)), "audit_identical": int(sum(same_audit)),
            "shares": {k: float(v) for k, v in ok.decision.value_counts(normalize=True).sort_index().items()},
            "client_ms": quantiles(res.client_ms), "server_ms": quantiles(ok.server_ms)}


def write_report(s: dict, label: str, out: Path = REPORTS) -> None:
    c = s["check"]
    g = s["gates"]
    ok = lambda b: "**pass**" if b else "**FAIL**"  # noqa: E731
    lines = [
        f"# API check, `{label}` (ADR 0013, D135, D110)",
        "",
        "*Generated by `make serve-check` (`credit_risk.serve.api_check`). Measured, so not in `make check-reports`. "
        "Validation applicants only; the test fold is not read. Do not edit by hand.*",
        "",
        f"Target: {s['target']}. Served: `{', '.join(c['versions'])}`. Client machine: {s['machine']['platform']} "
        f"({s['machine']['machine']}), Python {s['machine']['python']}.",
        "",
        f"{c['sent']:,} validation applicants (fixed sample, seed {SEED}), one applicant per request, one client.",
        "",
        "| Check | Result | Gate |",
        "| --- | --- | --- |",
        f"| Answered (HTTP 200) | {c['answered']:,} of {c['sent']:,}; {c['errors']} errors | {ok(g['all_answered'])} |",
        f"| PD against the Mac's recorded predictions | largest difference {c['pd_max_diff']:.1e} | "
        f"{ok(g['pd_within_tolerance'])} (≤ {PD_TOL:.0e}) |",
        f"| Decisions against Phase 7's `apply_frozen` (D150) | {c['decisions_identical']:,} identical | "
        f"{ok(g['decisions_identical'])} |",
        f"| Reason texts against Phase 7's groups: notice reasons on declines, risk factors on reviews (D151) | "
        f"{c['reasons_identical']:,} identical; fields consistent {c['reason_fields_consistent']:,} | "
        f"{ok(g['reasons_identical'])} |",
        f"| Another age band and gender changes nothing (D137) | {c['audit_identical']} of {c['audit_sent']} identical | "
        f"{ok(g['audit_changes_nothing'])} |",
        f"| Out-of-contract values (expected none: validation is in the recorded release) | {c['out_of_contract']} | "
        f"{ok(g['no_out_of_contract'])} |",
        f"| Declines and reviews with no shown reason (D159) | {c['no_shown_reason']} | "
        f"{ok(g['no_reasonless_decision'])} |",
        "",
        f"**All pass: {'yes' if all(g.values()) else 'NO'}.**",
        "",
        "Decision shares in the sample: " + ", ".join(f"{k} {v:.2%}" for k, v in c["shares"].items()) + ".",
        "",
        "## Time per request, one client, sequential (milliseconds)",
        "",
        "| Measured at | Calls | Median | p95 | p99 | Max |",
        "| --- | --- | --- | --- | --- | --- |",
        *[f"| {k.replace('_ms', '')} | {v['n']:,} | {v['median']:.1f} | {v['p95']:.1f} | {v['p99']:.1f} | {v['max']:.1f} |"
          for k, v in (("server_ms", c["server_ms"]), ("client_ms", c["client_ms"]))],
        "",
        "Server: from receiving the body to the answer, as the service reports it. Client: the whole call. "
        "Latency under the design load is measured in step 5 and judged on AWS in step 6 (D149, D16).",
        "",
    ]
    (Path(out) / f"api_check_{label}.md").write_text("\n".join(lines))
    (Path(out) / f"api_check_{label}.json").write_text(json.dumps(s, indent=1) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=None, help="a running service; default: in-process test client")
    ap.add_argument("--label", default="local")
    ap.add_argument("--settings", default=Path("configs/serving.yaml"), type=Path)
    ap.add_argument("--log", default=None, type=Path, help="in-process only: the decision log to write to")
    ap.add_argument("--n", default=N, type=int)
    ap.add_argument("--time-budget", default=0, type=float)
    ap.add_argument("--reports", default=REPORTS, type=Path)
    a = ap.parse_args(argv)
    t_end = time.time() + a.time_budget if a.time_budget else float("inf")

    from credit_risk.data.split import load_split
    from credit_risk.features.build import load_stage
    from credit_risk.policy.data import model_record
    from credit_risk.serve.parity import phase7_reference

    cfg = yaml.safe_load(a.settings.read_text())
    b = bd.load(Path(cfg["bundle"]))                 # the local bundle: only to name the cache and read the schema
    split = load_split()
    ids = sample_ids(split, a.n)
    code = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / f"{a.label}_{b.bundle_id}_{code[:10]}_{a.n}.jsonl"
    done = {}
    if cache.exists():
        for line in cache.read_text().splitlines():
            r = json.loads(line)
            done[(r["kind"], r["applicant_id"])] = r
    todo = [("main", int(i)) for i in ids] + [("audit", int(i)) for i in ids[:AUDIT_N]]
    todo = [t for t in todo if t not in done]
    if todo:
        T = read_interim(INTERIM, sorted({i for _, i in todo}), b.schema)
        objs = dict(zip(sorted({i for _, i in todo}), from_tables(T, sorted({i for _, i in todo})), strict=True))
        client = make_client(a.url, a.settings, a.log)
        with open(cache, "a") as fh:
            for k, (kind, i) in enumerate(todo):
                if time.time() > t_end:
                    print(f"time budget used: {len(done)} of {len(done) + len(todo) - k} done; run again to continue")
                    return
                obj = {**objs[i], "audit": {"gender": "F", "age_band": "35-44"} if kind == "main" else OTHER_AUDIT}
                r = {"kind": kind, **call(client, obj)}
                r["applicant_id"] = i
                done[(kind, i)] = r
                fh.write(json.dumps(r) + "\n")
    res = pd.DataFrame([r for (kind, _), r in done.items() if kind == "main"])
    aud = pd.DataFrame([r for (kind, _), r in done.items() if kind == "audit" and r["status"] == 200])
    rec = model_record(b.policy["model"])
    vi = split.index[split.fold == "valid"]
    ref_p = pd.Series(np.asarray(rec["valid_pred"][b.policy["seed"]], dtype="float64"), index=vi)
    ref = phase7_reference(load_stage("C"))
    texts = {g: v["reason"] for g, v in yaml.safe_load(Path("configs/reason_codes.yaml").read_text())["groups"].items()}
    c = compare(res, aud, ref_p, ref, texts)
    gates = {"all_answered": c["errors"] == 0 and c["answered"] == c["sent"],
             "pd_within_tolerance": c["pd_max_diff"] <= PD_TOL,
             "decisions_identical": c["decisions_identical"] == c["answered"],
             "reasons_identical": c["reasons_identical"] == c["answered"] == c["reason_fields_consistent"],
             "audit_changes_nothing": c["audit_identical"] == c["audit_sent"] > 0,
             "no_out_of_contract": c["out_of_contract"] == 0,
             "no_reasonless_decision": c["no_shown_reason"] == 0}
    s = {"label": a.label, "target": a.url or "in-process (FastAPI test client)", "sample_seed": SEED, "check": c,
         "gates": gates, "machine": {"platform": platform.platform(), "machine": platform.machine(),
                                     "python": sys.version.split()[0]}}
    write_report(s, a.label, a.reports)
    print(f"reports/api_check_{a.label}.md: all pass = {all(gates.values())}", {k: v for k, v in gates.items() if not v})


if __name__ == "__main__":
    main()
