"""`python -m credit_risk.monitor.incident`: the numbers of incident 001 (S3, a lost bureau feed) from stored data
(ADR 0014 step 7; D247). Writes reports/incident_001.md and .json; `make check-reports` rebuilds them.

Nothing is rescored and nothing is sent to the service. The numbers come from:

    affected     S3's records hook (`scenarios.bureau_feed_lost`) replayed on the stored request plans
                 (data/models/phase9/S3/plan.json) with the scenario's own seeded draw: the same function and the same
                 seed as the run, applied to placeholders, so it says which (request, applicant) pairs were sent
                 without bureau records. Checked against the log: every affected decision must show BUR_NO_RECORD = 1
    baseline     the served system's decision for the same applicant with full records, from stored decision logs
                 of the same bundle: S0, S2 and S4 (whose records are unchanged) and S3's own unaffected decisions.
                 The system is deterministic per applicant (D147; step 6b), which is checked again here: every
                 applicant must have one decision and one PD across all its stored full-record decisions
    impact       per affected decision: decision transitions, the PD shift, routes; with S3's targets.parquet (S3
                 keeps half B's own outcomes), the defaults among applications approved that would not have been
                 and the repayers declined that would have been approved; contributions with the served policy's
                 economics (the bundle's policy.json, equal to configs/economics.yaml: margin 12%, LGD 60%, review
                 cost 0.3%, catch rate 30% at the cutoff with D123's scaling), reviewers in expectation (as
                 `policy.metrics.contributions`), per 1,000 of principal applied for (D54) and per 1,000 applications
    timeline     weeks 6-14 of S3 under thresholds v2 (S3/v2: statistics and alerts) and the record (S3: alerts)
    full records the same S3 weeks rebuilt with each affected decision replaced by the same applicant's stored
                 full-record decision (its PD, decision, route, reasons, inputs and contributions), then run through
                 the monitor code (`monitors.weekly`) and thresholds v2 (`alerts.evaluate`): which alerts the lost
                 feed caused, and which the weeks' own draws would have raised anyway. The as-sent statistics are
                 recomputed the same way and must equal the stored S3/v2 ones

Usage: python -m credit_risk.monitor.incident [--root data/models/phase9] [--reports reports]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import alerts as al
from credit_risk.monitor import log as mlog
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import performance as perf
from credit_risk.monitor import scenarios as scn
from credit_risk.policy import metrics as pm
from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW

ROOT = Path("data/models/phase9")
REPORTS = Path("reports")
POLICY = Path("data/models/phase8/bundle/policy.json")
PROFILE = Path("configs/monitoring_reference.json")
CONFIG_V2 = Path("configs/monitoring_v2.yaml")
BOOT_REPS, BOOT_SEED = 2000, 1
NAME = "incident_001"
SCENARIO = "S3"
BASELINE_LOGS = ("S0", "S2", "S4")
TIMELINE = (6, 14)
DECISIONS = ("approve", "review", "decline")
CODE = {"approve": APPROVE, "review": REVIEW, "decline": DECLINE}


def _r(x, k=4):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), k)


# ------------------------------------------------------------------------------------------------------ reading
def decisions(sqlite: Path) -> pd.DataFrame:
    """The columns the incident needs, with the logged BUR_NO_RECORD, without unpacking the 158 inputs."""
    c = sqlite3.connect(f"file:{sqlite}?mode=ro", uri=True)
    try:
        d = pd.read_sql("SELECT decision_id, request_id, model_version, applicant_id, pd, decision, route, amount, "
                        "json_extract(features, '$.BUR_NO_RECORD') AS bur_no_record FROM decisions", c)
    finally:
        c.close()
    d = d.set_index("decision_id")
    d["week"] = mlog.replay_weeks(d)["week"]
    return d


def affected_pairs(sc: scn.Scenario, plans: dict) -> pd.DataFrame:
    """(request_id, applicant_id, week) of every application the scenario sent without bureau records: the hook
    itself, with the run's seeded draw, on placeholders in the plan's order."""
    rows = []
    for key in sorted(plans):
        week, reqs = int(key), plans[key]
        flat = [(r["request_id"], int(i)) for r in reqs for i in r["ids"]]
        sent = sc.transform_records(week, [{"bureau": 1, "bureau_balance": 1} for _ in flat], sc.rng(week, "records"))
        rows += [(rid, aid, week) for (rid, aid), a in zip(flat, sent, strict=True) if "bureau" not in a]
    return pd.DataFrame(rows, columns=["request_id", "applicant_id", "week"])


def baseline(root: Path, s3: pd.DataFrame, aff_ids: pd.Index) -> tuple[pd.DataFrame, dict]:
    """One full-record decision per applicant (PD, decision, route) from the stored logs, and the consistency check."""
    parts = [decisions(root / s / mlog_name()).assign(source=s) for s in BASELINE_LOGS if (root / s / mlog_name()).exists()]
    parts.append(s3.loc[~s3.index.isin(aff_ids)].assign(source=SCENARIO))
    allf = pd.concat(parts)
    versions = sorted(set(allf.model_version))
    g = allf.groupby("applicant_id")
    check = {"decisions_read": int(len(allf)), "applicants": int(g.ngroups), "model_versions": versions,
             "applicants_with_more_than_one_decision": int((g.decision.nunique() > 1).sum()),
             "largest_pd_difference_within_applicant": float((g.pd.max() - g.pd.min()).max()),
             "sources": {s: int((allf.source == s).sum()) for s in [*BASELINE_LOGS, SCENARIO]}}
    base = g.agg(pd=("pd", "first"), decision=("decision", "first"), route=("route", "first"),
                 bur_no_record=("bur_no_record", "first"))
    return base, check


def mlog_name() -> str:
    from credit_risk.monitor.replay import SQLITE
    return SQLITE


# ------------------------------------------------------------------------------------------------------- impact
def contributions(decision: pd.Series, y: np.ndarray, p: np.ndarray, amount: np.ndarray, e) -> np.ndarray:
    return pm.contributions(decision.map(CODE).to_numpy(), y, amount, e, p=p)[0]


def impact(a: pd.DataFrame, e) -> dict:
    """`a`: affected decisions with columns decision, pd, route, amount, target and base_decision, base_pd,
    base_route."""
    trans = pd.crosstab(a.base_decision, a.decision).reindex(index=DECISIONS, columns=DECISIONS, fill_value=0)
    changed = a.decision != a.base_decision
    y = a.target.to_numpy(dtype="float64")
    now = contributions(a.decision, y, a.pd.to_numpy(), a.amount.to_numpy(), e)
    then = contributions(a.base_decision, y, a.base_pd.to_numpy(), a.amount.to_numpy(), e)
    principal = float(a.amount.sum())
    bp = a.base_pd.to_numpy()
    exp_now = contributions(a.decision, bp, a.pd.to_numpy(), a.amount.to_numpy(), e)
    exp_then = contributions(a.base_decision, bp, bp, a.amount.to_numpy(), e)
    u, inv = np.unique(a.applicant_id.to_numpy(), return_inverse=True)
    dn, da = np.bincount(inv, weights=now - then), np.bincount(inv, weights=a.amount.to_numpy())
    rng = np.random.default_rng(BOOT_SEED)
    boot = []
    for _ in range(BOOT_REPS):
        k = np.bincount(rng.integers(0, len(u), len(u)), minlength=len(u))
        boot.append(1000 * (k @ dn) / (k @ da))
    newly_appr = (a.base_decision != "approve") & (a.decision == "approve")
    newly_decl = (a.base_decision != "decline") & (a.decision == "decline")
    lost_appr = (a.base_decision == "approve") & (a.decision != "approve")
    dpd = a.pd - a.base_pd
    return {
        "decisions": int(len(a)),
        "changed": int(changed.sum()), "changed_share": _r(changed.mean()),
        "transitions": {f"{i}->{j}": int(trans.loc[i, j]) for i in DECISIONS for j in DECISIONS},
        "decision_shares": {"with_full_records": {k: _r((a.base_decision == k).mean()) for k in DECISIONS},
                            "as_sent": {k: _r((a.decision == k).mean()) for k in DECISIONS}},
        "routes": {"with_full_records": {k: int(v) for k, v in a.base_route.value_counts().sort_index().items()},
                   "as_sent": {k: int(v) for k, v in a.route.value_counts().sort_index().items()}},
        "pd": {"mean_with_full_records": _r(a.base_pd.mean()), "mean_as_sent": _r(a.pd.mean()),
               "mean_shift": _r(dpd.mean()), "median_shift": _r(dpd.median()),
               "share_up": _r((dpd > 1e-12).mean()), "share_down": _r((dpd < -1e-12).mean()),
               "p05_shift": _r(dpd.quantile(0.05)), "p95_shift": _r(dpd.quantile(0.95))},
        "default_rate": {"all": _r(y.mean()), "newly_approved": _r(y[newly_appr.to_numpy()].mean()) if newly_appr.any() else None,
                         "approved_with_full_records_but_not_now": _r(y[lost_appr.to_numpy()].mean()) if lost_appr.any() else None},
        "newly_approved": int(newly_appr.sum()),
        "defaults_among_newly_approved": int(y[newly_appr.to_numpy()].sum()),
        "newly_declined": int(newly_decl.sum()),
        "repayers_among_newly_declined": int((1 - y[newly_decl.to_numpy()]).sum()),
        "approved_with_full_records_but_not_now": int(lost_appr.sum()),
        "repayers_among_them": int((1 - y[lost_appr.to_numpy()]).sum()),
        "contribution": {"as_sent_per_1000_principal": _r(1000 * now.sum() / principal, 3),
                         "with_full_records_per_1000_principal": _r(1000 * then.sum() / principal, 3),
                         "change_per_1000_principal": _r(1000 * (now.sum() - then.sum()) / principal, 3),
                         "change_per_1000_applications": _r(1000 * (now.sum() - then.sum()) / len(a), 1),
                         "change_total": _r(now.sum() - then.sum(), 1), "principal": _r(principal, 0),
                         "change_per_1000_principal_95": [_r(np.quantile(boot, 0.025), 3), _r(np.quantile(boot, 0.975), 3)],
                         "expected_change_per_1000_principal_at_full_record_pd":
                             _r(1000 * (exp_now.sum() - exp_then.sum()) / principal, 3)},
    }


def build(root: Path = ROOT) -> dict:
    root = Path(root)
    sc = scn.get(SCENARIO)
    folder = root / SCENARIO
    plans = json.loads((folder / "plan.json").read_text())
    s3 = decisions(folder / mlog_name())
    targets = pd.read_parquet(folder / "targets.parquet")["target"]
    aff = affected_pairs(sc, plans)
    key = s3.reset_index().merge(aff, on=["request_id", "applicant_id", "week"], how="inner").set_index("decision_id")
    if len(key) != len(aff):
        raise SystemExit(f"{len(aff) - len(key)} affected application(s) not found in {folder / mlog_name()}")
    base, check = baseline(root, s3, key.index)
    a = key.join(base, on="applicant_id", rsuffix="_base").rename(
        columns={"pd_base": "base_pd", "decision_base": "base_decision", "route_base": "base_route",
                 "bur_no_record_base": "base_bur_no_record"})
    covered = a.base_decision.notna()
    a["target"] = targets.reindex(a.index).to_numpy()
    e = perf.policy_economics(json.loads(POLICY.read_text()))
    weeks_after = s3[s3.week >= min(aff.week)]
    rep = {
        "scenario": sc.describe(), "code_commit": json.loads((folder / "replay.json").read_text()).get("code", {}).get(
            "commit"),
        "affected": {"applications": int(len(aff)), "per_week": {int(k): int(v) for k, v in aff.week.value_counts().sort_index().items()},
                     "first_week": int(aff.week.min()), "share_of_applications_from_then": _r(len(aff) / len(weeks_after)),
                     "logged_bur_no_record_1": int((key.bur_no_record == 1).sum()),
                     "had_bureau_records_with_full_records": None},
        "baseline": check | {"affected_covered": int(covered.sum()), "affected_coverage": _r(covered.mean())},
    }
    if not (key.bur_no_record == 1).all():
        raise SystemExit("an affected decision was logged with bureau records: the hook replay does not match the run")
    if check["applicants_with_more_than_one_decision"] or check["largest_pd_difference_within_applicant"] > 1e-12:
        raise SystemExit("the stored full-record decisions disagree for some applicant: the baseline is not unique")
    a = a[covered]
    had = (a.base_bur_no_record == 0).to_numpy()
    rep["affected"]["had_bureau_records_with_full_records"] = int(had.sum())
    rep["impact_all_affected"] = impact(a, e)
    rep["impact_with_bureau_records"] = impact(a[had], e)
    allw = s3[s3.week >= rep["affected"]["first_week"]]
    rep["whole_book_from_week"] = {"applications": int(len(allw)), "principal": _r(float(allw.amount.sum()), 0),
                                   "change_per_1000_principal": _r(1000 * rep["impact_all_affected"]["contribution"][
                                       "change_total"] / float(allw.amount.sum()), 3)}
    rep["full_records"] = full_record_alerts(root, key.index)
    no_rec = s3.bur_no_record.astype("float64").copy()
    full = no_rec.copy()
    full.loc[a.index] = a.base_bur_no_record.astype("float64").to_numpy()
    rep["full_records"]["no_bureau_record_as_sent"] = {int(w): _r(v) for w, v in no_rec.groupby(s3.week).mean().items()}
    rep["full_records"]["no_bureau_record_full_records"] = {int(w): _r(v) for w, v in full.groupby(s3.week).mean().items()}
    rep["timeline"] = timeline(root, rep["full_records"])
    rep["attribution"] = attribution(rep["full_records"], rep["affected"]["first_week"])
    return rep


# ------------------------------------------------------------------------------------------------- full records
def full_record_alerts(root: Path, aff_ids: pd.Index) -> dict:
    """v2 alerts per week of S3 as sent and rebuilt with full records (see the module's docstring)."""
    import yaml
    spec = mlog.feature_spec()
    profile = json.loads(PROFILE.read_text())
    cfg = yaml.safe_load(CONFIG_V2.read_text())
    L = mlog.read(root / SCENARIO / mlog_name(), spec, expect_version=profile["model_version"], immutable=True)
    week = mon.week_index(L.decisions, "replay")
    sent = mon.weekly(L, profile, week)
    stored = pd.read_parquet(root / SCENARIO / "v2" / "statistics.parquet")
    k = ["week", "window", "monitor", "statistic", "key"]
    both = sent.merge(stored, on=k, suffixes=("", "_stored"))
    gap = float(np.nanmax(np.abs(both.value - both.value_stored))) if len(both) else np.inf
    if len(both) != len(stored) or gap > 1e-9:
        raise SystemExit(f"recomputed S3 statistics differ from the stored S3/v2 ones (largest gap {gap})")
    need = L.decisions.loc[aff_ids, "applicant_id"]
    cols = ["pd", "decision", "route", "reason_groups", "out_of_contract", "no_shown_reason"]
    found_d, found_f, found_c = [], [], []
    have: set = set()

    def take(Lx, mask):
        d = Lx.decisions[mask & Lx.decisions.applicant_id.isin(need).to_numpy() & ~Lx.decisions.applicant_id.isin(have).to_numpy()]
        d = d[~d.applicant_id.duplicated()]
        found_d.append(d[["applicant_id", *cols]])
        found_f.append(Lx.features.loc[d.index].set_index(d.applicant_id))
        found_c.append(Lx.contributions.loc[d.index].set_index(d.applicant_id))
        have.update(d.applicant_id.tolist())

    take(L, ~L.decisions.index.isin(aff_ids))
    for s in BASELINE_LOGS:
        if (root / s / mlog_name()).exists() and len(have) < need.nunique():
            Lx = mlog.read(root / s / mlog_name(), spec, expect_version=profile["model_version"], immutable=True)
            take(Lx, np.ones(len(Lx.decisions), bool))
            del Lx
    D = pd.concat(found_d).set_index("applicant_id")
    F, C = pd.concat(found_f), pd.concat(found_c)
    ids = aff_ids[need.isin(D.index).to_numpy()]
    src = L.decisions.loc[ids, "applicant_id"].to_numpy()
    for c in cols:
        L.decisions.loc[ids, c] = D.loc[src, c].to_numpy()
    L.features.loc[ids] = F.loc[src, L.features.columns].to_numpy()
    L.contributions.loc[ids] = C.loc[src, L.contributions.columns].to_numpy()
    full = mon.weekly(L, profile, week)
    out = {"replaced": int(len(ids)), "recomputed_equals_stored": True}
    for tag, st in (("as_sent", sent), ("full_records", full)):
        a = al.evaluate(st, cfg)
        a = a[a.level == "alert"]
        out[tag] = {int(w): sorted(f"{r.monitor} {r.statistic}" + (f" {r.key}" if r.key else "")
                                   + (f" ({r.window}w)" if r.window > 1 else "") + (" [fixed]" if r.kind == "fixed" else "")
                                   for r in g.itertuples()) for w, g in a.groupby("week")}
        x = st[(st.monitor == "M5") & (st.statistic == "share") & (st.key == "decline")]
        out[f"decline_{tag}"] = {int(r.week): _r(r.value) for r in x[x.window == 1].itertuples()}
        out[f"decline_4w_{tag}"] = {int(r.week): _r(r.value) for r in x[x.window == 4].itertuples()}
        m = st[(st.monitor == "M4") & (st.statistic == "mean_pd")]
        out[f"mean_pd_{tag}"] = {int(r.week): _r(r.value) for r in m.itertuples()}
    return out


# ----------------------------------------------------------------------------------------------------- timeline
def timeline(root: Path, fr: dict) -> list[dict]:
    s = pd.read_parquet(root / SCENARIO / "v2" / "statistics.parquet")
    av2 = pd.read_parquet(root / SCENARIO / "v2" / "alerts.parquet")
    av1 = pd.read_parquet(root / SCENARIO / "alerts.parquet")
    out = []
    for w in range(TIMELINE[0], TIMELINE[1] + 1):
        x = s[s.week == w]

        def one(mon, stat, key="", win=1, x=x):
            v = x[(x.monitor == mon) & (x.statistic == stat) & (x.key == key) & (x.window == win)].value
            return _r(v.iloc[0]) if len(v) else None

        def alerts(a, w=w):
            b = a[(a.week == w) & (a.level == "alert")]
            return sorted(f"{r.monitor} {r.statistic}" + (f" {r.key}" if r.key else "") + (f" ({r.window}w)" if r.window > 1 else "")
                          + (" [fixed]" if r.kind == "fixed" else "") for r in b.itertuples())

        miss = x[(x.monitor == "M2") & (x.statistic == "missing_change")]
        out.append({"week": w, "decline": one("M5", "share", "decline"), "review": one("M5", "share", "review"),
                    "decline_4w": one("M5", "share", "decline", 4), "review_4w": one("M5", "share", "review", 4),
                    "bureau_led_route_4w": one("M5", "route_share", "missing_bureau_history", 4),
                    "mean_pd": one("M4", "mean_pd"), "psi_pd": one("M4", "psi_pd"),
                    "max_missing_change": _r(miss.value.max()),
                    "alerts_v2": alerts(av2), "alerts_v1_only": sorted(set(alerts(av1)) - set(alerts(av2))),
                    "decline_full_records": fr["decline_full_records"].get(w),
                    "decline_4w_full_records": fr["decline_4w_full_records"].get(w),
                    "mean_pd_full_records": fr["mean_pd_full_records"].get(w),
                    "weekly_alerts_full_records": fr["full_records"].get(w, []),
                    "no_bureau_record": fr["no_bureau_record_as_sent"].get(w),
                    "no_bureau_record_full_records": fr["no_bureau_record_full_records"].get(w),
                    "caused_by_the_feed_loss": sorted(set(fr["as_sent"].get(w, [])) - set(fr["full_records"].get(w, []))),
                    "without_the_feed_loss_only": sorted(set(fr["full_records"].get(w, [])) - set(fr["as_sent"].get(w, [])))})
    return out


def attribution(fr: dict, first: int) -> dict:
    """Weekly alerts (M1-M6, v2) from the first affected week to the end, by family: only as sent (the feed loss),
    in both (the weeks' own draws), only with full records."""
    out = {"only_as_sent": {}, "both": {}, "only_with_full_records": {}}
    weeks = sorted(set(fr["as_sent"]) | set(fr["full_records"]))
    for w in (w for w in weeks if w >= first):
        a, b = set(fr["as_sent"].get(w, [])), set(fr["full_records"].get(w, []))
        for tag, items in (("only_as_sent", a - b), ("both", a & b), ("only_with_full_records", b - a)):
            for i in items:
                fam = " ".join(i.split(" ")[:2]) + (" [fixed]" if i.endswith("[fixed]") else "")
                out[tag].setdefault(fam, {"alerts": 0, "weeks": set()})
                out[tag][fam]["alerts"] += 1
                out[tag][fam]["weeks"].add(w)
    return {t: {f: {"alerts": v["alerts"], "weeks": sorted(v["weeks"])} for f, v in sorted(d.items())}
            for t, d in out.items()}


# ------------------------------------------------------------------------------------------------------- report
def _range(v) -> str:
    v = list(v)
    return f"{min(v):,}" if min(v) == max(v) else f"{min(v):,}-{max(v):,}"


def _pct(x):
    return "—" if x is None else f"{x:.2%}"


def _weeks(ws: list[int]) -> str:
    """Consecutive weeks as ranges: [9, 10, 11, 13] -> "weeks 9-11, 13"; [18] -> "week 18"."""
    out, start = [], None
    for i, w in enumerate(ws):
        if start is None:
            start = w
        if i == len(ws) - 1 or ws[i + 1] != w + 1:
            out.append(f"{start}" if start == w else f"{start}-{w}")
            start = None
    return ("week " if len(ws) == 1 else "weeks ") + ", ".join(out)


def _summarise_alerts(items: list[str]) -> str:
    if not items:
        return "—"
    m2 = [i for i in items if i.startswith("M2 ")]
    rest = [i for i in items if not i.startswith("M2 ")]
    return "; ".join(([f"M2 missing-rate change on {len(m2)} inputs"] if m2 else []) + rest)


def markdown(rep: dict) -> str:
    af, b = rep["affected"], rep["baseline"]
    i, j = rep["impact_all_affected"], rep["impact_with_bureau_records"]

    def block(x: dict, title: str) -> list[str]:
        t = x["transitions"]
        return [
            f"### {title}: {x['decisions']:,} decisions",
            "",
            "| With full records → as sent | approve | review | decline |",
            "| --- | --- | --- | --- |",
            *[f"| {k} | {t[f'{k}->approve']:,} | {t[f'{k}->review']:,} | {t[f'{k}->decline']:,} |" for k in DECISIONS],
            "",
            f"Changed: {x['changed']:,} ({_pct(x['changed_share'])}). Shares with full records / as sent: "
            + ", ".join(f"{k} {_pct(x['decision_shares']['with_full_records'][k])} / {_pct(x['decision_shares']['as_sent'][k])}"
                        for k in DECISIONS) + ".",
            "",
            f"PD: mean {x['pd']['mean_with_full_records']:.4f} with full records, {x['pd']['mean_as_sent']:.4f} as sent "
            f"(mean shift {x['pd']['mean_shift']:+.4f}, median {x['pd']['median_shift']:+.4f}; up for "
            f"{_pct(x['pd']['share_up'])}, down for {_pct(x['pd']['share_down'])}; 5th-95th percentile of the shift "
            f"{x['pd']['p05_shift']:+.4f} to {x['pd']['p95_shift']:+.4f}).",
            "",
            f"Routes with full records: {x['routes']['with_full_records']}; as sent: {x['routes']['as_sent']}.",
            "",
            f"Outcomes (S3 keeps half B's own): {x['newly_approved']:,} applications approved that would not have been, "
            f"{x['defaults_among_newly_approved']:,} of them defaults ({_pct(x['default_rate']['newly_approved'])}); "
            f"{x['approved_with_full_records_but_not_now']:,} approved with full records but reviewed or declined as "
            f"sent, {x['repayers_among_them']:,} of them repayers; {x['newly_declined']:,} newly declined, "
            f"{x['repayers_among_newly_declined']:,} of them repayers.",
            "",
            f"Contribution (served economics, reviewers in expectation): {x['contribution']['with_full_records_per_1000_principal']:.3f} "
            f"per 1,000 of principal with full records, {x['contribution']['as_sent_per_1000_principal']:.3f} as sent: "
            f"**{x['contribution']['change_per_1000_principal']:+.3f} per 1,000 of principal** "
            f"({x['contribution']['change_per_1000_applications']:+,.1f} per 1,000 applications, in the data's currency; "
            f"95% interval over applicants {x['contribution']['change_per_1000_principal_95'][0]:+.3f} to "
            f"{x['contribution']['change_per_1000_principal_95'][1]:+.3f}). Measured instead at the full-record PD (the "
            f"model's own view of these applicants' risk), the change is "
            f"{x['contribution']['expected_change_per_1000_principal_at_full_record_pd']:+.3f} per 1,000 of principal.",
            "",
        ]

    lines = [
        "# Incident 001 (S3, a lost bureau feed): the numbers",
        "",
        "*The weeks are simulated: the Home Credit data has no dates, so a week is 2,000 applications drawn from "
        "validation half B, and the feed loss is the S3 scenario (D177, D186, D222; C1). Generated by "
        "`python -m credit_risk.monitor.incident` from the stored logs, plans and monitor outputs; nothing is rescored; "
        "regenerated by `make check-reports`. Do not edit by hand. The write-up is `docs/incident_001.md`.*",
        "",
        "## Which applications lost their bureau records",
        "",
        f"The S3 records hook, replayed with the run's seeded draw on the stored plans: **{af['applications']:,} "
        f"applications** from week {af['first_week']} ({_pct(af['share_of_applications_from_then'])} of the "
        f"applications from then; {_range(af['per_week'].values())} a week), run from "
        f"commit `{rep['code_commit']}`. All {af['logged_bur_no_record_1']:,} are logged with BUR_NO_RECORD = 1. "
        f"{af['had_bureau_records_with_full_records']:,} of them had bureau records; the others had none to lose.",
        "",
        "## What they would have got with full records",
        "",
        f"From {b['decisions_read']:,} stored decisions of the same bundle ({', '.join(b['model_versions'])}) on "
        f"{b['applicants']:,} half-B applicants with full records: "
        + ", ".join(f"{s} {n:,}" for s, n in b["sources"].items())
        + f" ({SCENARIO}: its unaffected decisions). Every applicant has one decision and one PD across them "
        f"(largest PD difference {b['largest_pd_difference_within_applicant']:.1e}). Coverage of the affected "
        f"applications: {b['affected_covered']:,} ({_pct(b['affected_coverage'])}).",
        "",
        "## Impact",
        "",
        *block(j, "Affected applications that had bureau records"),
        *block(i, "All affected applications"),
        f"Over the whole book from week {af['first_week']} ({rep['whole_book_from_week']['applications']:,} "
        f"applications), the change is **{rep['whole_book_from_week']['change_per_1000_principal']:+.3f} per 1,000 of "
        "principal**.",
        "",
        "## Timeline (thresholds v2; the record where it differs)",
        "",
        "As sent, the weeks the monitors saw:",
        "",
        "| Week | Declines | Reviews | Declines, 4 weeks | Reviews, 4 weeks | Bureau-led route, 4 weeks | Mean PD | PSI of PD | "
        "Largest missing-rate change | Alerts (v2) | Only in the record (v1) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {t['week']} | {_pct(t['decline'])} | {_pct(t['review'])} | {_pct(t['decline_4w'])} | {_pct(t['review_4w'])} | "
          f"{_pct(t['bureau_led_route_4w'])} | {t['mean_pd']:.4f} | {t['psi_pd']:.4f} | {t['max_missing_change']:+.4f} | "
          f"{_summarise_alerts(t['alerts_v2'])} | {_summarise_alerts(t['alerts_v1_only'])} |" for t in rep["timeline"]],
        "",
        f"The same weeks rebuilt with full records ({rep['full_records']['replaced']:,} affected decisions replaced by "
        "the same applicants' stored full-record decisions, inputs and contributions; the monitor code and thresholds "
        "v2 run on both; the as-sent statistics recomputed this way equal the stored ones):",
        "",
        "| Week | Logged with no bureau record, as sent / full records | Declines, as sent / full records | "
        "Declines 4 weeks, as sent / full records | Mean PD, as sent / full records "
        "| Weekly alerts with full records | Caused by the feed loss |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {t['week']} | {_pct(t['no_bureau_record'])} / {_pct(t['no_bureau_record_full_records'])} | "
          f"{_pct(t['decline'])} / {_pct(t['decline_full_records'])} | {_pct(t['decline_4w'])} / "
          f"{_pct(t['decline_4w_full_records'])} | {t['mean_pd']:.4f} / {t['mean_pd_full_records']:.4f} | "
          f"{_summarise_alerts(t['weekly_alerts_full_records'])} | {_summarise_alerts(t['caused_by_the_feed_loss'])} |"
          for t in rep["timeline"]],
        "",
        f"From week {af['first_week']} to week 26, weekly alerts (v2) by family:",
        "",
        "| Family | Caused by the feed loss (only as sent) | Would have fired anyway (both) | Only with full records |",
        "| --- | --- | --- | --- |",
        *[f"| {fam} | " + " | ".join(
            (f"{rep['attribution'][t][fam]['alerts']} in {_weeks(rep['attribution'][t][fam]['weeks'])}"
             if fam in rep["attribution"][t] else "—") for t in ("only_as_sent", "both", "only_with_full_records")) + " |"
          for fam in sorted(set().union(*[set(d) for d in rep["attribution"].values()]))],
        "",
    ]
    return "\n".join(lines)


def write(rep: dict, out: Path = REPORTS) -> Path:
    out = Path(out)
    (out / f"{NAME}.md").write_text(markdown(rep))
    (out / f"{NAME}.json").write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + "\n")
    return out / f"{NAME}.md"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    rep = build(a.root)
    p = write(rep, a.reports)
    x = rep["impact_with_bureau_records"]
    print(f"{p}: {rep['affected']['applications']:,} affected, {x['changed']:,} of {x['decisions']:,} with bureau "
          f"records changed; {x['contribution']['change_per_1000_principal']:+.3f} per 1,000 of principal",
          file=sys.stderr)


if __name__ == "__main__":
    main()
