"""R4.1-R4.3 (ADR 0015, D284; step 4): the retraining results, read from what `make retrain` and
`make retrain-registry-test` stored. Nothing is fitted or registered here.

    R4.1  `make retrain` of the champion's config (configs/retrain/champion.yaml) on the Mac: validation and out-of-fold
          PDs bit-identical to data/models/phase6/cat_C.pkl, the same rounds, D128's rule giving the frozen policy
          a524b440, the exported model.cbm identical to the served bundle's, every gate passed with Phase 7's numbers
          (data/models/phase7/valid_results.json)
    R4.2  the shuffled-label and 12%-cutoff candidates refused by their gates (lift; decline cap), with no bundle, and
          so never registered
    R4.3  promotion and rollback on a copy of the registry; the real registry's hashes and `production` alias the
          same before and after

    python -m credit_risk.models.retrain_report [--reports DIR]   -> DIR/retraining.md and .json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

RETRAIN = Path("data/models/phase10/retrain")
PHASE7_VALID = Path("data/models/phase7/valid_results.json")
REPORTS = Path("reports")
GATE_NAMES = {"lift_d12": "lift >= +10% (D12)", "default_d13": "default among auto-approved <= 6.5% (D13)",
              "decline_cap_d14": "declined <= 10.5% (D14, D124)", "thin_profit_d72": "thin-file profit (D72)",
              "thin_ratio_d72": "thin-file approval ratio >= 0.92 (D72)", "gender_d73": "gender ratio >= 0.8 (D73)",
              "age_d73": "age ratio >= 0.8, fallback 0.75 (D73, D98)", "reasons_d126": "reasons complete (D126)"}


def _load(path: Path):
    return json.loads(path.read_text()) if path.exists() else None


def _numbers(o, pre=""):
    if isinstance(o, dict):
        for k, x in o.items():
            yield from _numbers(x, f"{pre}.{k}")
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield pre, float(o)


def r41(res: dict | None, gates: dict | None, phase7: dict | None) -> dict:
    if res is None:
        return {"status": "not run"}
    ch = res["champion"]
    out = {"machine": res["machine"], "rounds": ch["rounds"], "champion_rounds": ch["champion_rounds"],
           "valid_identical": ch["valid_identical"], "valid_max_abs_diff": ch["valid_max_abs_diff"],
           "oof_identical": ch["oof_identical"], "oof_max_abs_diff": ch["oof_max_abs_diff"],
           "policy_fingerprint": ch["policy_fingerprint"], "policy_identical": ch["policy_identical"],
           "model_cbm_identical": ch.get("model_cbm_identical"),
           "model_content_identical": ch.get("model_content_identical"), "gates_passed": res["passed"],
           "failed_gates": res["failed_gates"]}
    if gates is not None and phase7 is not None:
        a, b = dict(_numbers(phase7["summary"])), dict(_numbers(gates["summary"]))
        common = sorted(set(a) & set(b))
        out["phase7_gates_equal"] = phase7["gates"] == gates["gates"]
        out["phase7_numbers"] = len(common)
        out["phase7_numbers_differing"] = sum(a[k] != b[k] for k in common)
    content = out["model_content_identical"]           # D319: by content; the bytes carry a GUID and a time
    if not (ch["policy_identical"] and res["passed"]):
        out["status"] = "fail"
    elif ch["bit_identical"] and content is True:
        out["status"] = "pass"
    elif ch["bit_identical"] and content is None:
        out["status"] = "open: the model's content was not compared (run `make retrain-all` again)"
    elif not ch["bit_identical"] and ch["valid_max_abs_diff"] <= 1e-12:
        out["status"] = "open: within 1e-12, not bit-identical; the fallback needs every decision and reason equal (D322)"
    else:
        out["status"] = "fail"
    return out


def r42(results: dict) -> dict:
    out = {}
    for name, gate in (("shuffled", "lift_d12"), ("cap12", "decline_cap_d14")):
        res = results.get(name)
        if res is None:
            out[name] = {"status": "not run"}
            continue
        bundle = (RETRAIN / name / "bundle" / "manifest.json").exists()
        out[name] = {"machine": res["machine"], "failed_gates": res["failed_gates"], "expected_gate": gate,
                     "lift": res["summary"]["lift"], "declined": res["summary"]["declined"], "bundle": bundle,
                     "status": "pass" if (not res["passed"] and gate in res["failed_gates"] and not bundle)
                     else "fail"}
    return out


def r43(rt: dict | None) -> dict:
    if rt is None:
        return {"status": "not run"}
    b, a = rt["real_before"], rt["real_after"]
    return {"machine": rt["machine"], "candidate": rt["candidate"], "candidate_bundle": rt["candidate_bundle"],
            "real_sha256_before": b["sha256"], "real_sha256_after": a["sha256"],
            "production_before": b["aliases"].get("credit-risk-system@production"),
            "production_after": a["aliases"].get("credit-risk-system@production"), "real_untouched": rt["real_untouched"],
            "uris_repointed": rt["uris_repointed"], "copy_versions": rt["copy_versions"],
            "challenger": rt["challenger"], "promoted": rt["promoted"], "rolled_back": rt["rolled_back"],
            "refused": {k: v["refused"] for k, v in rt["refused"].items()},
            "status": "pass" if rt["pass"] else "fail"}


def build() -> dict:
    results = {n: _load(RETRAIN / n / "result.json") for n in ("champion", "shuffled", "cap12")}
    p7 = _load(PHASE7_VALID)
    return {"R4.1": r41(results["champion"], _load(RETRAIN / "champion" / "gates.json"), p7),
            "R4.2": r42(results), "R4.3": r43(_load(RETRAIN / "registry_test.json"))}


def _yn(v) -> str:
    return {True: "yes", False: "**no**", None: "-"}.get(v, str(v))


def markdown(s: dict) -> str:
    a, b, c = s["R4.1"], s["R4.2"], s["R4.3"]
    L = ["# Retraining with gates and rollback (Phase 10 step 4)", "",
         "ADR 0015, D284; pre-registered rows R4.1-R4.3. Regenerate: `make retraining-report` (reads the stored "
         "results of `make retrain` and `make retrain-registry-test`; fits nothing).", "",
         "| Row | Pre-registered | Result |", "|---|---|---|",
         f"| R4.1 | `make retrain` of the champion's config on the Mac gives its validation PDs bit-identically "
         f"(about 0.95) | {a['status']} |",
         "| R4.2 | the shuffled-label and 12%-cutoff candidates are refused (deterministic) | "
         + ", ".join(f"{k} {v['status']}" for k, v in b.items()) + " |",
         f"| R4.3 | `production` moved to a test version and back on a copy; the real registry untouched "
         f"(deterministic) | {c['status']} |", ""]
    L += ["## R4.1 The champion, retrained", ""]
    if a["status"] == "not run":
        L += ["Not run yet (`make retrain ARGS=\"--config configs/retrain/champion.yaml\"` on the Mac).", ""]
    else:
        L += [f"Machine: {a['machine']}. CatBoost C, seed 42, from `configs/phase6.yaml` through `fit_boost.fit_all` "
              "(the code of `make fit-boost`), its policy by D128's rule on its own out-of-fold predictions, gated by "
              "Phase 7's `confirm.measure` on validation, exported by `serve.bundle.export` (the code of "
              "`make bundle`).", "",
              "| Check | Result |", "|---|---|",
              f"| Rounds (champion {a['champion_rounds']}) | {a['rounds']} |",
              f"| Validation PDs bit-identical (max difference) | {_yn(a['valid_identical'])} "
              f"({a['valid_max_abs_diff']:.3g}) |",
              f"| Out-of-fold PDs bit-identical (max difference) | {_yn(a['oof_identical'])} "
              f"({a['oof_max_abs_diff']:.3g}) |",
              f"| Policy fingerprint | `{a['policy_fingerprint'][:8]}` ({'the frozen one' if a['policy_identical'] else '**not the frozen one**'}) |",
              f"| Model content identical to the served bundle's (CatBoost JSON without `model_info`, D319) | "
              f"{_yn(a['model_content_identical'])} |",
              f"| `model.cbm` bytes identical (information only: the file holds a GUID, a time and the snapshot "
              f"folder) | {'yes' if a['model_cbm_identical'] else 'no'} |",
              f"| Every gate passed | {_yn(a['gates_passed'])} |"]
        if "phase7_gates_equal" in a:
            L += [f"| Gates and numbers as Phase 7's validation reading | gates {_yn(a['phase7_gates_equal'])}; "
                  f"{a['phase7_numbers'] - a['phase7_numbers_differing']} of {a['phase7_numbers']} numbers equal |"]
        L += [""]
    L += ["## R4.2 Two candidates that must be refused", "",
          "| Candidate | Machine | Lift | Declined | Failed gates | Expected | Bundle | Result |", "|---|---|---|---|---|---|---|---|"]
    for k, v in b.items():
        if v["status"] == "not run":
            L += [f"| {k} | - | - | - | - | - | - | not run |"]
        else:
            L += [f"| {k} | {v['machine']} | {v['lift']:+.2%} | {v['declined']:.2%} | "
                  f"{', '.join(v['failed_gates'])} | {v['expected_gate']} | {'**exported**' if v['bundle'] else 'none'} | "
                  f"{v['status']} |"]
    L += ["", "shuffled: CatBoost C on permuted training labels (validation keeps its true outcomes). cap12: the stored "
          "champion with its cutoff set out of fold for 12% declines, below break-even (`retrain.rate_cutoff`); its "
          "policy keeps D14's binding 10% cap.", "", "Gates: " + "; ".join(GATE_NAMES.values()) + ".", ""]
    L += ["## R4.3 Promotion and rollback on a copy of the registry", ""]
    if c["status"] == "not run":
        L += ["Not run yet (`make retrain-registry-test` on the Mac, after R4.1).", ""]
    else:
        p, r = c["promoted"], c["rolled_back"]
        L += [f"Machine: {c['machine']}. The database and the artefact folder were copied, {c['uris_repointed']} "
              "URIs in the copy repointed to the copied artefacts, and the candidate "
              f"(`{c['candidate']}`, bundle `{c['candidate_bundle']}`) registered there as version "
              f"{c['challenger']} with the alias `challenger`.", "",
              "| Step | Result |", "|---|---|",
              f"| Real registry before | `production` = v{c['production_before']}; sha256 `{c['real_sha256_before'][:16]}` |",
              f"| Promote: `production` -> v{p['version']}; `check` and download | check {_yn(p['check_pass'])}; "
              f"candidate's bundle {_yn(p['is_candidate'])} |",
              f"| Roll back: `production` -> v{r['version']}; `check` and download | check {_yn(r['check_pass'])}; "
              f"byte-identical to the served bundle {_yn(r['identical_to_served'])}; policy `{r['policy'][:8]}` |",
              "| Failed candidates refused | " + ", ".join(f"{k} {_yn(v)}" for k, v in c["refused"].items()) + " |",
              f"| Real registry after | `production` = v{c['production_after']}; sha256 `{c['real_sha256_after'][:16]}` "
              f"({'unchanged' if c['real_untouched'] else '**changed**'}) |", ""]
    return "\n".join(L)


def write(reports: Path = REPORTS) -> dict:
    s = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "retraining.json").write_text(json.dumps(s, indent=1, sort_keys=True) + "\n")
    (reports / "retraining.md").write_text(markdown(s))
    return s


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    s = write(a.reports)
    parts = []
    for k, v in s.items():
        status = v["status"] if "status" in v else ", ".join(f"{n} {x['status']}" for n, x in v.items())
        parts.append(f"{k}: {status}")
    print("; ".join(parts))


if __name__ == "__main__":
    main()
