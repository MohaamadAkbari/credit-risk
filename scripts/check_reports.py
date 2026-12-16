"""Check that a committed report reproduces: regenerate it into a temporary folder and compare.

    baselines    -> reports/baselines.md and .json            (python -m credit_risk.models.baselines)
    experiments  -> reports/experiments.md and .json          (python -m credit_risk.models.experiments)
    screening    -> reports/screening.md and .json            (python -m credit_risk.models.screen --only report)
    evaluation   -> reports/evaluation.md and .json           (python -m credit_risk.evaluate.phase6 --no-mlflow)
    decision_policy -> reports/decision_policy.md and .json   (python -m credit_risk.policy.run --no-cache)
    serving_parity  -> reports/serving_parity.md and .json    (python -m credit_risk.serve.parity --no-cache; Phase 8,
                       machine-independent by design, so it also checks the serving platform: D135, D110)
    monitoring_reference -> reports/monitoring_reference.md and .json (python -m credit_risk.monitor.reference --only
                       profile; Phase 9, from the stored half-A log; also fingerprints configs/monitoring_reference.json)
    monitoring_thresholds -> reports/monitoring_thresholds.md and .json (python -m credit_risk.monitor.thresholds
                       --only report; Phase 9, from the stored null series, which are measured: about 25 minutes)
    monitoring_S0 .. monitoring_S4 -> reports/monitoring_S<k>.md and .json (python -m credit_risk.monitor.report S<k>;
                       Phase 9 step 6b, from the stored scenario logs and monitor outputs, D225)
    monitoring_thresholds_v2 -> reports/monitoring_thresholds_v2.md and .json (python -m
                       credit_risk.monitor.thresholds_v2 --only report; Phase 9 step 6c, the three-level nulls, D232)
    monitoring_S0_v2 .. monitoring_S4_v2 -> the second reading under thresholds v2 (python -m credit_risk.monitor.report
                       S<k> --version v2; D234), beside the unchanged record
    incident_001 -> reports/incident_001.md and .json (python -m credit_risk.monitor.incident; Phase 9 step 7, S3's
                       impact and alert attribution from the stored logs, no rescoring, D247)
    monitoring_container -> reports/monitoring_container.md and .json (python -m credit_risk.monitor.container report;
                       Phase 9 step 8b, from the stored per-scenario check files and the owner's checks, D257, D260)
    outcome_feed -> reports/outcome_feed.md and .json (python -m credit_risk.monitor.feed report; Phase 10 step 2, R2.1:
                       M7-M9 through the outcome feed: exact against the scenario path on this machine, within 1e-9 of the stored
                       Phase 9 v2 outputs, D282, D301)
    feed_loss -> reports/feed_loss.md and .json (python -m credit_risk.monitor.feedcheck report; Phase 10 step 3, R3.2-R3.4:
                       the feed check and `redecide` on the stored S0 and S3 runs, D283; rescores S3's affected
                       applicants with their full records, about a minute)
    retraining -> reports/retraining.md and .json (python -m credit_risk.models.retrain_report; Phase 10 step 4,
                       R4.1-R4.3 from the stored results of `make retrain` and `make retrain-registry-test`, D284)
    challenger_5a -> reports/challenger_5a.md and .json (python -m credit_risk.models.challenger report; Phase 10 step 5a:
                       the committed challenger policy, R5.2's thin-file SD on Phase 7's resamples, D292's diagnostic)
    challenger_5b -> reports/challenger_5b.md and .json (python -m credit_risk.models.challenger_5b report; Phase 10 step 5b:
                       refuses before `make challenger-5b` has stored its one reading, then must reproduce it exactly)
    shadow -> reports/shadow.md and .json (python -m credit_risk.models.shadow report; Phase 10 step 6: every shadow
                       table recomputed twice from the S0-S4 logs and required back exactly; a few minutes)
    s5_strength -> reports/s5_strength.md and .json (python -m credit_risk.monitor.s5 report; Phase 10 step 7a: S5's
                       strength from the stored half-A series, the first chunk recomputed on this machine)
    s5 -> reports/s5.md and .json (python -m credit_risk.monitor.s5_run report; Phase 10 step 7b: refuses before
                       `make s5-run`; the rows recomputed from the stored outputs must equal the stored reading)
    test_design -> reports/test_design.md and .json (python -m credit_risk.models.test_design; Phase 10 step 8a: the A/B
                       designs and O2's holdouts from 5b's reading recomputed; D290's verdict)

The markdown must match byte for byte; the JSON must match in structure and in every number to a relative 1e-9
(the last digits of a sum depend on the machine's floating-point order). Experiments reuse the fitted models in
data/models/phase5/ when they match the current settings, so a check takes about a minute; without them it refits
everything. Nothing in reports/ is touched, and MLflow is not written.

Usage: python scripts/check_reports.py [baselines] [experiments]   (or: make check-reports). Exit 1 on any difference.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

REPORTS = Path("reports")
MODULES = {"baselines": ["credit_risk.models.baselines"],
           "experiments": ["credit_risk.models.experiments", "--no-mlflow"],
           "screening": ["credit_risk.models.screen", "--only", "report"],
           "evaluation": ["credit_risk.evaluate.phase6", "--no-mlflow"],    # D108; reads cached SHAP values
           "decision_policy": ["credit_risk.policy.run", "--no-cache"],      # D120; reads the cached D53 SHAP values
           "serving_parity": ["credit_risk.serve.parity", "--no-cache"],     # D135, D150; needs make bundle first
           "monitoring_reference": ["credit_risk.monitor.reference", "--only", "profile", "--no-config"],  # D180
           "monitoring_thresholds": ["credit_risk.monitor.thresholds", "--only", "report", "--no-config"],  # D184
           **{f"monitoring_S{k}": ["credit_risk.monitor.report", f"S{k}"] for k in range(5)},  # D225
           "monitoring_thresholds_v2": ["credit_risk.monitor.thresholds_v2", "--only", "report", "--no-config"],  # D232
           **{f"monitoring_S{k}_v2": ["credit_risk.monitor.report", f"S{k}", "--version", "v2"] for k in range(5)},  # D234
           "incident_001": ["credit_risk.monitor.incident"],  # D247
           "monitoring_container": ["credit_risk.monitor.container", "report"],  # D257, D270
           "outcome_feed": ["credit_risk.monitor.feed", "report"],  # Phase 10, R2.1 (ADR 0015, D282)
           "feed_loss": ["credit_risk.monitor.feedcheck", "report"],  # Phase 10, R3.2-R3.4 (ADR 0015, D283)
           "retraining": ["credit_risk.models.retrain_report"],  # Phase 10, R4.1-R4.3 (ADR 0015, D284)
           "challenger_5a": ["credit_risk.models.challenger", "report"],  # Phase 10 step 5a (ADR 0015, D285, D292, D297)
           "challenger_5b": ["credit_risk.models.challenger_5b", "report"],  # Phase 10 step 5b (ADR 0015, D335)
           "shadow": ["credit_risk.models.shadow", "report"],  # Phase 10 step 6, R6.1 (ADR 0015, D286, D345)
           "s5_strength": ["credit_risk.monitor.s5", "report"],  # Phase 10 step 7a (ADR 0015, D287, D354)
           "s5": ["credit_risk.monitor.s5_run", "report"],  # Phase 10 step 7b (ADR 0015, D287, D363)
           "test_design": ["credit_risk.models.test_design"]}  # Phase 10 step 8a (ADR 0015, D373, D374)
RTOL = 1e-9


def diff(a, b, path: str = "") -> list[str]:
    """Differences between two JSON values: structure exactly, numbers to RTOL."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = [f"{path}/{k}: only in one file" for k in set(a) ^ set(b)]
        for k in sorted(set(a) & set(b)):
            out += diff(a[k], b[k], f"{path}/{k}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} vs {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in diff(x, y, f"{path}[{i}]")]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        same = (math.isnan(a) and math.isnan(b)) if (a != a or b != b) else math.isclose(a, b, rel_tol=RTOL, abs_tol=1e-12)
        return [] if same else [f"{path}: {a!r} vs {b!r}"]
    return [] if a == b else [f"{path}: {a!r} vs {b!r}"]


def check(name: str, extra: list[str]) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [sys.executable, "-W", "ignore", "-m", *MODULES[name], "--reports", tmp, *extra]
        run = subprocess.run(cmd, capture_output=True, text=True)
        if run.returncode != 0:
            return [f"{name}: regeneration failed\n{run.stderr[-2000:]}"]
        problems = []
        md_new, md_old = Path(tmp, f"{name}.md").read_text(), (REPORTS / f"{name}.md").read_text()
        if md_new != md_old:
            problems.append(f"{name}.md differs from the committed report")
            changed = [f"    committed: {a!r}\n    now:       {b!r}"
                       for a, b in zip(md_old.splitlines(), md_new.splitlines(), strict=False) if a != b]
            problems += changed[:5] or ["    (the files differ in length only)"]
        problems += [f"{name}.json{d}" for d in diff(json.loads(Path(tmp, f"{name}.json").read_text()),
                                                       json.loads((REPORTS / f"{name}.json").read_text()))]
        return problems


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    names = [a for a in args if a in MODULES] or ["experiments"]
    extra = [a for a in args if a not in MODULES]
    bad = []
    for n in names:
        found = check(n, extra if n in ("experiments", "screening") else [])
        print(f"{n}: {'reproduces' if not found else f'{len(found)} difference(s)'}")
        bad += found
    for b in bad[:30]:
        print("  " + b)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
