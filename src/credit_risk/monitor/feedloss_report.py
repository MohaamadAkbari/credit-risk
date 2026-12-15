"""R3.2-R3.4 (ADR 0015, D283, D289): the feed-loss tools on the stored S0 and S3 runs. Nothing is sent to the service;
the stored logs are only read.

    R3.2  `feedcheck` F2 on S3 (incident 001) and S0: per simulated week, the shortfall must equal the records the S3
          hook removed from applications that had them (the hook replayed with the run's seeded draw, as
          `incident.affected_pairs`; "had them" from data/processed/features_C.parquet), and be 0 in weeks 1-8 and in
          every S0 week
    R3.3  `redecide` on S3's affected decisions, with the applicants' full records from data/interim: every decision
          and route equal to the same applicant's stored full-record decision (D249's baseline: S0, S2, S4 and S3's
          unaffected decisions), PD within 1e-12 (Phase 8's tolerance, `serve.api_check`); applicants the baseline
          does not cover are counted
    R3.4  `feedcheck` F1 (BUR_NO_RECORD share, limit = half A's share + 5 points): no alert in S0's 26 weeks, an alert
          in S3's week 9; and `configs/feed_health.yaml` equals what the half-A log gives

    python -m credit_risk.monitor.feedcheck report [--reports DIR]   -> DIR/feed_loss.md and .json (about a minute)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from credit_risk.monitor import feedcheck as fc
from credit_risk.monitor import incident as inc
from credit_risk.monitor import scenarios as scn

ROOT = Path("data/models/phase9")
RECORDS = Path("data/interim")
PD_TOL = 1e-12


def affected(root: Path):
    s3 = inc.decisions(root / "S3" / inc.mlog_name())
    aff = inc.affected_pairs(scn.get("S3"), json.loads((root / "S3" / "plan.json").read_text()))
    key = s3.reset_index().merge(aff, on=["request_id", "applicant_id", "week"], how="inner").set_index("decision_id")
    if len(key) != len(aff):
        raise SystemExit("the S3 hook replay does not match the stored log")
    return s3, aff, key


def r32(root: Path, aff, status) -> dict:
    out = {}
    lost = aff.assign(had=status.reindex(aff.applicant_id.to_numpy()).to_numpy(dtype=bool))
    expected = lost[lost.had].groupby("week").size()
    for s in ("S0", "S3"):
        d = fc.flags(root / s / inc.mlog_name())
        sf = fc.shortfall(d, fc.simulated_upstream(root / s, status), "replay")
        want = (expected if s == "S3" else expected.iloc[:0]).reindex(sf.index).fillna(0).astype("int64")
        got = sf["shortfall"].astype("int64")
        out[s] = {"weeks": int(len(sf)), "upstream_with_records": int(sf.upstream_with_records.sum()),
                  "logged_with_records": int(sf.logged_with_records.sum()), "shortfall_total": int(got.sum()),
                  "weeks_confirmed": [int(w) for w in sf.index[sf.confirmed_loss]],
                  "expected_total": int(want.sum()), "equal_to_the_hook_every_week": bool((got == want).all()),
                  "negative_shortfall_weeks": int((got < 0).sum())}
    out["S3"]["zero_before_week_9"] = bool((fc.shortfall(fc.flags(root / "S3" / inc.mlog_name()),
                                                         fc.simulated_upstream(root / "S3", status), "replay")
                                            .loc[:8, "shortfall"] == 0).all())
    out["pass"] = bool(out["S3"]["equal_to_the_hook_every_week"] and out["S0"]["equal_to_the_hook_every_week"]
                       and out["S0"]["shortfall_total"] == 0 and out["S3"]["zero_before_week_9"])
    return out


def r33(root: Path, s3, key) -> dict:
    from credit_risk.serve import redecide as rd
    new, meta = rd.redecide(root / "S3" / inc.mlog_name(), key.index.tolist(), RECORDS)
    base, check = inc.baseline(root, s3, key.index)
    b = base.reindex(new.applicant_id.to_numpy())
    covered = b["decision"].notna().to_numpy()
    same_dec = new.new_decision.to_numpy()[covered] == b["decision"].to_numpy()[covered]
    same_route = new.new_route.to_numpy()[covered] == b["route"].to_numpy()[covered]
    dpd = np.abs(new.new_pd.to_numpy()[covered] - b["pd"].to_numpy(dtype="float64")[covered])
    return {"decisions": int(len(new)), "applicants": meta["applicants"], "covered_by_baseline": int(covered.sum()),
            "not_covered": int((~covered).sum()), "decision_equal": int(same_dec.sum()),
            "route_equal": int(same_route.sum()), "largest_pd_difference": float(dpd.max()) if dpd.size else 0.0,
            "pd_within_tolerance": bool((dpd <= PD_TOL).all()), "changed_by_full_records": meta["changed"],
            "decision_changed": int((new.old_decision != new.new_decision).sum()),
            "transitions": meta["transitions"], "baseline_check": {k: check[k] for k in (
                "applicants_with_more_than_one_decision", "largest_pd_difference_within_applicant")},
            "pass": bool(same_dec.all() and same_route.all() and (dpd <= PD_TOL).all())}


def r34(root: Path) -> dict:
    cfg = fc.load_config()
    fresh = fc.make_config()
    out = {"config": {k: cfg[k] for k in ("half_a_decisions", "half_a_no_record", "half_a_share", "margin", "limit")},
           "config_reproduces": bool(all(cfg[k] == fresh[k] for k in ("half_a_decisions", "half_a_no_record",
                                                                      "half_a_share", "margin", "limit")))}
    for s in ("S0", "S3"):
        sh = fc.share_by_week(fc.flags(root / s / inc.mlog_name()), "replay")
        out[s] = {"alert_weeks": fc.share_alerts(sh, cfg["limit"]), "share_min": round(float(sh.share.min()), 4),
                  "share_max": round(float(sh.share.max()), 4),
                  "share_by_week": {int(w): round(float(v), 4) for w, v in sh.share.items()}}
    out["pass"] = bool(out["config_reproduces"] and not out["S0"]["alert_weeks"]
                       and 9 in out["S3"]["alert_weeks"] and min(out["S3"]["alert_weeks"]) == 9)
    return out


def build(root: Path = ROOT) -> dict:
    status = fc.full_record_status()
    s3, aff, key = affected(root)
    rep = {"rows": {"R3.2": r32(root, aff, status), "R3.3": r33(root, s3, key), "R3.4": r34(root)},
           "decisions": ["D283", "D289", "D302", "D303"]}
    rep["result"] = {k: ("pass" if v["pass"] else "fail") for k, v in rep["rows"].items()}
    return rep


def markdown(rep: dict) -> str:
    a, b, c = (rep["rows"][k] for k in ("R3.2", "R3.3", "R3.4"))
    yn = {True: "yes", False: "**no**"}
    s3w = c["S3"]["alert_weeks"]
    lines = [
        "# P01 Credit Default Risk — the feed-loss tools on the stored S0 and S3 runs (R3.2–R3.4)",
        "",
        "*ADR 0015, D283, D289. Every week here is simulated and the data has no dates (D177). Nothing is sent to the "
        "service; the stored Phase 9 logs are only read. S3 is incident 001: from week 9, 600 applications a week are "
        "sent without their bureau records. Rebuilt by `make check-reports ARGS=feed_loss`.*",
        "",
        "| Row | What | Result |",
        "| --- | --- | --- |",
        f"| R3.2 | F2 shortfall equals the records the hook removed, every week; 0 before week 9 and in S0 | "
        f"**{rep['result']['R3.2']}** |",
        f"| R3.3 | `redecide` on S3's affected decisions equals the stored full-record decisions | "
        f"**{rep['result']['R3.3']}** |",
        f"| R3.4 | F1 share limit: no alert in S0, an alert in S3's week 9 | **{rep['result']['R3.4']}** |",
        "",
        "## R3.2 — the upstream count confirms the loss",
        "",
        "The upstream count is each week's planned applications whose applicants have bureau records with full records; "
        "the log's count is the decisions logged with `BUR_NO_RECORD = 0`.",
        "",
        "| Run | Upstream with records | Logged with records | Shortfall | Weeks confirmed | Equal to the hook every week |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    for s in ("S0", "S3"):
        r = a[s]
        wk = r["weeks_confirmed"]
        lines.append(f"| {s} | {r['upstream_with_records']:,} | {r['logged_with_records']:,} | {r['shortfall_total']:,} | "
                     f"{(f'{wk[0]}–{wk[-1]} ({len(wk)})' if wk else 'none')} | {yn[r['equal_to_the_hook_every_week']]} |")
    lines += [
        "",
        f"S3's shortfall is {a['S3']['shortfall_total']:,}: the affected applications whose applicants have records. "
        "ADR 0015's R3.2 wrote 9,291, which is incident 001's count over the 10,794 affected applications its baseline "
        "covers; the hook itself gives the number above (D303).",
        "",
        "## R3.3 — re-deciding with full records",
        "",
        f"`redecide` rescored {b['decisions']:,} decisions ({b['applicants']:,} applicants) with their full records. "
        f"{b['covered_by_baseline']:,} have a stored full-record decision of the same applicant; {b['not_covered']} do not.",
        "",
        "| Compared with the stored full-record decision | Count |",
        "| --- | ---: |",
        f"| Decision equal | {b['decision_equal']:,} of {b['covered_by_baseline']:,} |",
        f"| Route equal | {b['route_equal']:,} of {b['covered_by_baseline']:,} |",
        f"| PD within 1e-12 | {yn[b['pd_within_tolerance']]} |",
        f"| Decisions the full records change | {b['decision_changed']:,} (incident 001: 595 of the 10,794 it covers) |",
        f"| ... and route only, same decision | {b['changed_by_full_records'] - b['decision_changed']:,} |",
        "",
        "| As sent → with full records | Decisions |",
        "| --- | ---: |",
    ]
    lines += [f"| {k} | {v:,} |" for k, v in b["transitions"].items()]
    lines += [
        "",
        "## R3.4 — the share of decisions without bureau records",
        "",
        f"Limit: half A's share {c['config']['half_a_share']:.4f} ({c['config']['half_a_no_record']:,} of "
        f"{c['config']['half_a_decisions']:,}) plus {c['config']['margin']:.2f} = **{c['config']['limit']:.4f}**; "
        f"`configs/feed_health.yaml` reproduces: {yn[c['config_reproduces']]}.",
        "",
        "| Run | Weekly share, lowest–highest | Alert weeks |",
        "| --- | --- | --- |",
        f"| S0 | {c['S0']['share_min']:.4f}–{c['S0']['share_max']:.4f} | {c['S0']['alert_weeks'] or 'none'} |",
        f"| S3 | {c['S3']['share_min']:.4f}–{c['S3']['share_max']:.4f} | "
        f"{(f'{s3w[0]}–{s3w[-1]} ({len(s3w)})' if s3w else 'none')} |",
        "",
        "F1 says the inputs look thin; only F2 says why. A wave of thin-file applicants would raise F1 too (S2).",
        "",
    ]
    return "\n".join(lines)


def write(reports: Path) -> None:
    rep = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "feed_loss.json").write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")
    (reports / "feed_loss.md").write_text(markdown(rep))
    print(f"{reports / 'feed_loss.md'}: {rep['result']}")
