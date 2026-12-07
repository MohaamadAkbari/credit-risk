"""reports/decision_policy.md and .json, and the owner's chart (ADR 0012, D120). Written by `make policy`."""
from __future__ import annotations

import json
import math
from pathlib import Path

LABELS = {"two_way_break_even": "Two-way, break-even cutoff (no review)",
          "two_way_decline_10": "Two-way, cutoff for a 10% decline rate",
          "three_way_break_even": "Three-way: break-even cutoff + 5% review band",
          "three_way_break_even_d53": "Three-way + D53 rule: break-even cutoff, 5% band, bureau-led declines reviewed",
          "three_way_decline_10_d53": "Three-way + D53 rule, cutoff for a 10% decline rate",
          "three_way_decline_10": "Three-way, cutoff for a 10% decline rate"}


def _num(o):
    import numpy as np
    if isinstance(o, (np.integer, np.floating, np.bool_)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def _p(x, d=1):
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.{d}f}%"


def _s(x, d=1):
    return "–" if x is None else f"{'+' if x >= 0 else '−'}{abs(100 * x):.{d}f}%"


def _r(x, d=3):
    return "–" if x is None else f"{x:.{d}f}"


def _ci(lo, hi, f=_r):
    return f"[{f(lo)}, {f(hi)}]"


def _rng(s):
    return "–" if s is None or s.get("pd_range") is None else f"{_p(s['pd_range'][0])}–{_p(s['pd_range'][1])}"


def _gate(v):
    return {True: "pass", False: "**fail**", "pass": "pass", "fallback": "0.75 fallback", "fail": "**fail**"}[v]


def figure(o: dict, path: Path) -> None:
    """Profit lift and age ratio against the decline rate along the cutoff curve (E4), with the marks."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = [r for r in o["E4"]["rows"] if r["declined"] <= 0.30]
    x = [100 * r["declined"] for r in rows]
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=120)
    ax.plot(x, [100 * r["lift"] for r in rows], color="#2a6f97", lw=2, label="Profit lift over approving everyone")
    ax.set_xlabel("Decline rate, % of applications (two-way policy; out-of-fold training predictions)")
    ax.set_ylabel("Profit lift, %", color="#2a6f97")
    ax.axhline(10, color="#2a6f97", ls=":", lw=1)
    ax2 = ax.twinx()
    ax2.plot(x, [r["age_ratio"] for r in rows], color="#c8553d", lw=2, label="Age ratio among repayers")
    ax2.axhline(0.8, color="#c8553d", ls=":", lw=1)
    ax2.axhline(0.75, color="#c8553d", ls=":", lw=0.8, alpha=0.6)
    ax2.set_ylabel("Age ratio among repayers (gate 0.8; fallback 0.75)", color="#c8553d")
    for k, lab in (("two_way_break_even", "break-even 16.7%"), ("two_way_decline_10", "10% decline cap")):
        s = o["policies"][k]["summary"]
        ax.axvline(100 * s["declined"], color="grey", lw=0.8)
        ax.text(100 * s["declined"] + 0.2, ax.get_ylim()[0] + 0.5, lab, rotation=90, fontsize=8, color="grey",
                va="bottom")
    ax.set_title("E4: what the cutoff trades (each point is a cutoff from 5% to 35%)", fontsize=10)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=8, frameon=False)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def expectations(o: dict, e: dict) -> list[tuple[str, str, bool]]:
    """D121, judged automatically."""
    E4, pol = o["E4"], o["policies"]
    be = pol["two_way_break_even"]["summary"]
    t10 = pol["two_way_decline_10"]
    cost = t10["summary"]["lift"] - be["lift"]
    e1 = o["E1"]["rows"]
    marg = [r["marginal_per_point"] for r in e1[1:]]
    e3 = {(v["review_cost"], v["false_decline"]): v["break_even_catch_rate"] for v in o["E3"]["break_even"]}
    b3 = o["E3b"]
    return [
        ("Profit-optimal cutoff within 1 point of the break-even",
         f"{_p(E4['marks']['profit_optimal'], 2)} against {_p(e['break_even'], 2)}",
         abs(E4["marks"]["profit_optimal"] - e["break_even"]) <= 0.01),
        ("Decline rate at the break-even near validation's 12.1%", _p(be["declined"]), abs(be["declined"] - 0.121) < 0.01),
        ("A 10% cap needs a cutoff near 19% and costs under 1% of profit, raising the age ratio",
         f"cutoff {_p(t10['cutoff'], 2)}; lift {_s(cost, 2)} points; age ratio {_r(be['age_band']['repayer_ratio'])} → "
         f"{_r(t10['summary']['age_band']['repayer_ratio'])}",
         abs(t10["cutoff"] - 0.19) < 0.01 and t10["summary"]["profit_amount"] / be["profit_amount"] - 1 > -0.01
         and t10["summary"]["age_band"]["repayer_ratio"] > be["age_band"]["repayer_ratio"]),
        ("The band pays at every capacity up to 15%, with falling marginal value",
         f"marginal profit per point: {marg[0]:.2f} at 0–0.5% → {marg[-1]:.2f} at 14.5–15% (per 1,000 of principal)",
         all(m > 0 for m in marg) and marg[-1] < marg[0]),
        ("E3: e* below 15% at review cost 0.3%; higher at 1.0%",
         f"{_p(e3[(0.003, 0.0)])} and {_p(e3[(0.01, 0.0)])}", e3[(0.003, 0.0)] < 0.15 and e3[(0.01, 0.0)] > e3[(0.003, 0.0)]),
        ("The expected-gain band beats the conformal zone at equal capacity",
         f"lift {_s(o['conformal']['ev_band']['lift'])} against {_s(o['conformal']['conformal']['lift'])}",
         o["conformal"]["winner"] == "ev_band"),
        ("E6 raises the decline rate to about 16%", _p(o["E6"]["per_loan_cutoff"]["declined"]),
         abs(o["E6"]["per_loan_cutoff"]["declined"] - 0.16) < 0.015),
        ("D123 (6 Dec): under a risk-scaled catch rate the band moves towards the cutoff and keeps more than half its "
         "value", f"approve-side share {_p(b3['shape']['flat_band']['approve_side']['share_of_band'], 0)} → "
         f"{_p(b3['shape']['risk_scaled_band']['approve_side']['share_of_band'], 0)}; value kept "
         f"{_p(b3['kept_share'], 0)}",
         b3["shape"]["risk_scaled_band"]["approve_side"]["share_of_band"]
         < b3["shape"]["flat_band"]["approve_side"]["share_of_band"] and b3["kept_share"] > 0.5),
    ]


def write(r: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "decision_policy.json").write_text(json.dumps(r, indent=1, allow_nan=True, default=_num) + "\n")
    figure(r["oof"], out / "figures" / "decision_policy_cutoff.png")
    o, e, cfg = r["oof"], r["economics"], r["config"]
    pol = o["policies"]
    L = []
    w = L.append
    w("# Decision policy (Phase 7)\n")
    w("*Generated by `make policy` (`credit_risk.policy`) under ADR 0012 (D111–D122). Every number below comes from "
      f"CatBoost C's **out-of-fold predictions on the training fold** ({o['rows']:,} applicants; observed default "
      f"{_p(o['observed_default'], 2)}, mean predicted {_p(o['mean_pd'], 2)}), the set the policy is tuned on (D111). "
      "The validation fold is read only to confirm a frozen policy, and the test fold once, at the end (D92). "
      f"Economics: margin {_p(e['margin'], 0)}, LGD {_p(e['lgd'], 0)}, review cost {_p(e['review_cost'], 1)} of "
      f"principal, reviewer catch rate {_p(e['catch_rate'], 0)}, false declines {_p(e['false_decline'], 0)} "
      f"(placeholders, ADR 0002); break-even PD {_p(e['break_even'], 2)}. Profit is per 1,000 of principal applied "
      "for (D54), with the unit-weighted lift (per application) beside it; reviewer outcomes are in expectation (D113). "
      f"Intervals: paired bootstrap, {cfg['bootstrap']['reps']} resamples. Gates are judged on point estimates "
      "(D124).*\n")
    cm = o["catch_model"]
    w(f"**Catch model in force: {'risk-scaled' if cm == 'risk_scaled' else 'flat'}** "
      + ("(reviewers catch 30% of defaulters at the cutoff and proportionally fewer in safer files, e(p) = 30% × "
         "min(1, p / break-even); chosen by D123's pre-registered rule, section 5). Every three-way result below uses it."
         if cm == "risk_scaled" else
         "(D113: reviewers catch 30% of defaulters at every risk level). " +
         ("E3b found the risk-scaled band keeps less than half the band's value, so the band is reported as a **bet** "
          "(D123, D115), section 5." if o["E3b"]["verdict"] == "bet" else "Set in `configs/phase7.yaml`.")) + "\n")

    w("## 1. The settings the owner chooses between (D122)\n")
    w("| Policy | Cutoff | Review | Lift over approving everyone [95% CI] | Lift per application | Declined | "
      "Default, auto-approved | Thin-file approval ratio | Age ratio among repayers [95% CI] | Gender ratio | "
      "Gates failed |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for k, v in pol.items():
        s, ci, g = v["summary"], v["ci"], v["gates"]
        failed = [n for n, x in g.items() if x is False or x == "fail"]
        age_note = " (0.75 fallback)" if g["age_d73"] == "fallback" else ""
        star = " **← frozen (D128)**" if o.get("frozen", {}).get("policy") == k else ""
        w(f"| {LABELS.get(k, k)}{star} | {_p(v['cutoff'], 2)} | {_p(s['reviewed'], 1)} | {_s(s['lift'])} "
          f"{_ci(*ci['lift'], f=_s)} | {_s(s['lift_unit'])} | {_p(s['declined'])} | {_p(s['default_auto_approved'])} | "
          f"{_r(s['thin_approval_ratio'], 2)} | {_r(s['age_band']['repayer_ratio'])} {_ci(*ci['age'])}{age_note} | "
          f"{_r(s['gender']['repayer_ratio'])} | {', '.join(failed) or '–'} |")
    sp = [(k, v["split"]) for k, v in pol.items() if v.get("split")]
    if sp:
        w("")
        w("Where the band's value comes from (D123), per 1,000 of principal over the same cutoff without a band:\n")
        w("| Policy | Band value | Approve side: files (share of band), PD, value | Decline side: files, PD, value |")
        w("| --- | --- | --- | --- |")
        for k, x in sp:
            a, dd = x["approve_side"], x["decline_side"]
            w(f"| {LABELS.get(k, k)} | {x['value']:+.2f} | {_p(a['files'], 2)} ({_p(a['share_of_band'], 0)}), "
              f"{_rng(a)}, {a['value']:+.2f} | {_p(dd['files'], 2)}, {_rng(dd)}, {dd['value']:+.2f} |")
    cc = o["cap_cost"]
    w(f"\nA 10% decline cap on the two-way policy changes profit by {_ci(*cc['profit_diff'], f=lambda x: _s(x, 2))} and the age ratio "
      f"by {_ci(*cc['age_diff'], f=lambda x: f'{x:+.3f}')} (paired 95% intervals). Gates as D119 (`decline_cap_d14` "
      "reads against a 10% cap, the value under discussion). Three-way rows assume reviewers catch "
      f"{_p(e['catch_rate'], 0)} of defaults" + (" at the cutoff, proportionally fewer in safer files," if
                                               o["catch_model"] == "risk_scaled" else "") +
      " and never wrongly decline a good applicant; section 4 shows what happens "
      "if they do; section 5, if they catch fewer defaults in safer files.\n")

    w("## 2. E4: the cutoff\n")
    w("![Profit lift and age ratio against the decline rate](figures/decision_policy_cutoff.png)\n")
    m = o["E4"]["marks"]
    w(f"Profit-optimal cutoff on the grid: **{_p(m['profit_optimal'], 2)}** (break-even {_p(m['break_even'], 2)}). "
      f"Cutoff that declines 10%: {_p(m['decline_0.10'], 2)}.\n")
    w("| Cutoff | Profit per 1,000 | Lift | Declined (applications) | Declined (principal) | Default among approved | "
      "Thin-file ratio | Age ratio | Gender ratio |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in o["E4"]["rows"]:
        if row["cutoff"] < 0.10 - 1e-9 or row["cutoff"] > 0.30 + 1e-9 or round(row["cutoff"] * 1000) % 10:
            continue
        w(f"| {_p(row['cutoff'], 0)} | {row['profit_amount']:.2f} | {_s(row['lift'])} | {_p(row['declined'])} | "
          f"{_p(row['declined_principal'])} | {_p(row['default_auto_approved'])} | {_r(row['thin_approval_ratio'], 2)}"
          f" | {_r(row['age_ratio'])} | {_r(row['gender_ratio'])} |")

    w("\n## 3. E1: review capacity (break-even cutoff)\n")
    w(f"Under the placeholders {_p(o['E1']['share_with_positive_gain'])} of applicants would be worth reviewing, so "
      "capacity, not the economics, sets the band (formulation report). Files are taken by expected money gain "
      "(D113).\n")
    marg = [r["marginal_per_point"] for r in o["E1"]["rows"][1:]]
    stop = next((r["capacity"] for r in o["E1"]["rows"][1:] if r["marginal_per_point"] <= 0), None)
    w(("**The band never stops paying within 0–15%:** " if stop is None else
       f"**The band stops paying at {_p(stop, 1)} capacity:** ") +
      f"each extra half point adds {min(marg) * 0.5:.3f} to {max(marg) * 0.5:.3f} per 1,000 of principal, so the "
      "capacity is a staffing decision, not an economic one.\n")
    w("| Capacity | Profit per 1,000 | Lift | Lift per application | Profit added by the last point | Declined | "
      "Default, auto-approved | Band's PD range | Approve-side share of the band | Age ratio |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    prev = None
    for row in o["E1"]["rows"]:
        if round(row["capacity"] * 1000) % 10:
            continue
        rng = "–" if row["band_pd_low"] is None else f"{_p(row['band_pd_low'])}–{_p(row['band_pd_high'])}"
        mg = "–" if prev is None else \
            f"{(row['profit_amount'] - prev['profit_amount']) / (100 * (row['capacity'] - prev['capacity'])):.2f}"
        prev = row
        w(f"| {_p(row['capacity'], 0)} | {row['profit_amount']:.2f} | {_s(row['lift'])} | {_s(row['lift_unit'])} | {mg}"
          f" | {_p(row['declined'])} | {_p(row['default_auto_approved'])} | {rng} | "
          f"{'–' if not row['reviewed'] else _p(row['approve_side_share'], 0)} | {_r(row['age_ratio'])} |")

    w("\n## 4. E3: how good must reviewers be? (the honesty rule, D115)\n")
    w(f"The band chosen at a {_p(e['catch_rate'], 0)} catch rate "
      f"({'risk-scaled, D123' if o['E3'].get('catch_model') == 'risk_scaled' else 'flat'}; "
      f"{_p(o['E3']['band_share'])} of applicants, PD "
      f"{_p(o['E3']['band_pd'][0])}–{_p(o['E3']['band_pd'][1])}), re-valued as if reviewers were worse or better. "
      "e* is the catch rate at which the band stops paying for itself.\n")
    w("| Review cost | Good applicants wrongly declined | Break-even catch rate e* | Reported as (D115) | "
      "Age ratio with the band |")
    w("| --- | --- | --- | --- | --- |")
    ages = {(x["review_cost"], x["false_decline"]): x["age_ratio"] for x in o["E3"]["rows"]}
    for v in o["E3"]["break_even"]:
        w(f"| {_p(v['review_cost'])} | {_p(v['false_decline'], 0)} | {_p(v['break_even_catch_rate'])} | "
          f"{v['verdict']} | {_r(ages[(v['review_cost'], v['false_decline'])])} |")

    b = o["E3b"]
    w("\n## 5. E3b: where in the band reviewers add value (D123)\n")
    w("Written before it was run (manager review, 6 December). The flat-catch band of D113 against a band re-chosen "
      "with a risk-scaled catch rate e(p) = 30% × min(1, p / break-even), each valued under both catch models, at "
      f"f = 0 and the planning value f = {_p(cfg['experiments']['E3b']['false_decline'], 0)}. 5% capacity, "
      "break-even cutoff.\n")
    w("| Band | Files below the cutoff (share of band) | PD range below / above the cutoff | Mean loan vs all |")
    w("| --- | --- | --- | --- |")
    for k, lab in (("flat_band", "Chosen with a flat catch rate (D113)"),
                   ("risk_scaled_band", "Re-chosen with the risk-scaled catch rate")):
        x = b["shape"][k]
        a, dd = x["approve_side"], x["decline_side"]
        amt = (a["amount_vs_mean"] or 0) * a["share_of_band"] + (dd["amount_vs_mean"] or 0) * dd["share_of_band"]
        w(f"| {lab} | {_p(a['share_of_band'], 0)} | {_rng(a)} / {_rng(dd)} | {amt:.2f}× |")
    w("\n| Band | Valued with | False declines | Band value (approve side, decline side) | Lift | Declined | Age ratio |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for x3 in b["rows"]:
        w(f"| {'flat' if x3['band'] == 'flat_band' else 'risk-scaled'} | "
          f"{'flat' if x3['valued_with'] == 'flat' else 'risk-scaled'} catch | {_p(x3['false_decline'], 0)} | "
          f"{x3['value']:+.2f} ({x3['approve_side_value']:+.2f}, {x3['decline_side_value']:+.2f}) | "
          f"{_s(x3['lift'])} | {_p(x3['declined'])} | {_r(x3['age_ratio'])} |")
    verdict_text = ("**the risk-scaled band becomes the primary band**" if b["verdict"] == "risk_scaled" else
                    "**the band is reported as a bet** (D115); the owner decides whether to keep it")
    w(f"\n**D123's rule:** the re-chosen band, valued with the risk-scaled catch rate, is worth "
      f"{b['risk_scaled_value']:+.2f} per 1,000, {_p(b['kept_share'], 0)} of the flat band's {b['reference_value']:+.2f} "
      f"under the flat model (the bar is {b['threshold']:+.2f}, half). So {verdict_text}. Its break-even catch rate at "
      f"the cutoff is {_p(b['risk_scaled_break_even_catch_rate'])}.\n")
    w("\n## 6. E2: economics grid (break-even cutoff per cell, 5% band)\n")
    w("| Margin | LGD | Break-even | Approve everyone | Two-way lift | Three-way lift | Band adds (per 1,000) | "
      "Declined | Age ratio |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in o["E2"]:
        if abs(row["review_cost"] - e["review_cost"]) > 1e-12:
            continue
        w(f"| {_p(row['margin'], 0)} | {_p(row['lgd'], 0)} | {_p(row['break_even'])} | "
          f"{row['approve_all_amount']:.1f} | {_s(row['two_way_lift'])} | {_s(row['three_way_lift'])} | "
          f"{row['band_value']:+.2f} | {_p(row['declined'])} | {_r(row['age_ratio'])} |")
    rc = [x for x in o["E2"] if x["margin"] == e["margin"] and x["lgd"] == e["lgd"]]
    w("\nAt the central margin and LGD, the band adds " + ", ".join(
        f"{x['band_value']:+.2f} at review cost {_p(x['review_cost'])}" for x in rc) + " per 1,000 of principal.\n")

    t = o["E6"]
    w("## 7. E6: a margin that grows with the loan term\n")
    w(f"Per-loan margin: median {_p(t['margin_per_loan']['median'])}, amount-weighted mean "
      f"{_p(t['margin_per_loan']['amount_weighted_mean'])}; per-loan break-even {_p(t['break_even_per_loan']['p05'])} "
      f"(5th percentile) to {_p(t['break_even_per_loan']['p95'])} (95th), median "
      f"{_p(t['break_even_per_loan']['median'])}.\n")
    w("| Policy | Declined | Profit, flat margin (lift) | Profit, term-scaled margin (lift) | Thin-file ratio | Age ratio |")
    w("| --- | --- | --- | --- | --- | --- |")
    for k, lab in (("flat_cutoff", "Flat cutoff 16.7%"), ("per_loan_cutoff", "Per-loan cutoff"),
                   ("per_loan_three_way", "Per-loan cutoff + 5% band")):
        x = t[k]
        w(f"| {lab} | {_p(x['declined'])} | {x['profit_amount']:.2f} ({_s(x['lift'])}) | {x['profit_term']:.2f} "
          f"({_s(x['lift_term'])}) | {_r(x['thin_approval_ratio'], 2)} | {_r(x['age_ratio'])} |")

    w("\n## 8. E7: thin-file applicants just above the cutoff go to review first (5% band)\n")
    w("| Width above the cutoff | Thin-file files sent | Lift | Declined | Thin-file approval ratio | Age ratio | "
      "Cost per extra thin-file approval (share of an average loan) |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for row in o["E7"]:
        c = row["cost_per_extra_thin_approval"]
        w(f"| {_p(row['delta'], 1)} | {row['thin_forced']:,} | {_s(row['lift'])} | {_p(row['declined'])} | "
          f"{_r(row['thin_approval_ratio'], 3)} | {_r(row['age_ratio'])} | {'–' if c is None else _p(c, 2)} |")

    d = o["D53"]
    w("\n## 9. D53: declines that rest on missing bureau history (D116)\n")
    w(f"At the break-even cutoff, {d['flagged']:,} of {d['declines']:,} declines ({_p(d['share_of_declines'])}; "
      f"{_p(d['share_of_applicants'], 2)} of applicants) have the hidden bureau group as their largest contribution. "
      f"Their mean PD is {_p(d['flagged_mean_pd'])}; {_p(d['flagged_with_positive_gain'])} of them are worth reviewing "
      f"on expected value. Sending all of them to review uses {_p(d['capacity_used_by_flagged'])} of a 5% band and "
      f"costs {d['cost_per_1000']:.2f} per 1,000 of principal (lift {_s(d['band_only']['lift'])} → "
      f"{_s(d['band_with_d53']['lift'])}); the age ratio moves {_r(d['band_only']['age_ratio'])} → "
      f"{_r(d['band_with_d53']['age_ratio'])}. Flags come from the full-fold model's exact SHAP values (in-sample "
      "attribution; the outcome is not used).\n")

    c = o["conformal"]
    w("## 10. E4: the conformal \"unsure\" zone against the expected-gain band (5% capacity)\n")
    w(f"Mondrian split conformal at α = {c['alpha']:.3f}: the zone is PD {_p(c['lo'], 2)}–{_p(c['hi'], 2)}; it "
      f"approves {_p(c['approve'])}, reviews {_p(c['review'])} and declines {_p(c['decline'])}.\n")
    w("| Policy | Lift | Declined | Default, auto-approved | Age ratio |")
    w("| --- | --- | --- | --- | --- |")
    for k, lab in (("ev_band", "Expected-gain band at the break-even (D113)"), ("conformal", "Conformal zone")):
        x = c[k]
        w(f"| {lab} | {_s(x['lift'])} | {_p(x['declined'])} | {_p(x['default_auto_approved'])} | "
          f"{_r(x['age_ratio'])} |")
    w(f"\n**Kept: {'the expected-gain band' if c['winner'] == 'ev_band' else 'the conformal zone'}** (the formulation "
      "report's rule: the more profitable at equal capacity). The conformal zone sits where the two classes' error "
      "rates balance, well below the break-even, so it declines every applicant above it.\n")

    w("## 11. Expected results (D121, D123), written before they were run\n")
    w("Judged under the catch model in force. On 5 December, under the flat catch model, the first seven all held.\n")
    w("| Expected | Observed | Held |")
    w("| --- | --- | --- |")
    for a, b, ok in expectations(o, e):
        w(f"| {a} | {b} | {'yes' if ok else '**no**'} |")

    w("\n## 12. Validation confirmation\n")
    if r.get("valid") is not None:
        validation_section(w, r["valid"], o)
    elif r.get("valid") is None and o.get("frozen"):
        w(f"**The policy is frozen** (D128, fingerprint `{o['frozen']['fingerprint'][:16]}`): "
          f"{LABELS[o['frozen']['policy']]}. The confirmation on validation is the next step; its result table was "
          "written beforehand (`docs/19_phase7_preregistered_results.md`). The validation fold has not been read by "
          "any Phase 7 code.\n")
    elif r.get("valid") is None:
        w("Not run yet: the policy is frozen only after the owner decisions of D122 (`configs/phase7.yaml` "
          "`frozen_policy` is empty). The validation fold has not been read by any Phase 7 code.\n")
    (out / "decision_policy.md").write_text("\n".join(L) + "\n")


def validation_expectations(v: dict) -> list[tuple[str, str, bool]]:
    """docs/19_phase7_preregistered_results.md, 'Expected, before reading validation', judged automatically."""
    s = v["summary"]
    d118 = [x for k, x in v["d118"].items() if k != "cat_C"]
    return [
        ("Declined 9.3–10.3%", _p(s["declined"], 2), 0.093 <= s["declined"] <= 0.103),
        ("Age ratio 0.79–0.83, most likely a pass at 0.8", _r(s["age_band"]["repayer_ratio"]),
         0.79 <= s["age_band"]["repayer_ratio"] <= 0.83),
        ("Lift +12% to +16%", _s(s["lift"]), 0.12 <= s["lift"] <= 0.16),
        ("Reviewed 4–6%, about 0.6–0.8% bureau-led", f"{_p(s['reviewed'])}; {_p(v['d53']['forced'], 2)}",
         0.04 <= s["reviewed"] <= 0.06 and 0.006 <= v["d53"]["forced"] <= 0.008),
        ("Every other gate passes (default, thin file, gender, reasons)",
         ", ".join(f"{k} {_gate(x)}" for k, x in v["gates"].items() if k not in ("lift_d12", "age_d73",
                                                                                 "decline_cap_d14")),
         all(x is True for k, x in v["gates"].items() if k not in ("lift_d12", "age_d73", "decline_cap_d14"))),
        ("D118: no significant difference", ", ".join(x["verdict"] for x in d118),
         all(x["verdict"] == "level" for x in d118)),
    ]


def validation_section(w, v: dict, o: dict) -> None:
    s, ci, g = v["summary"], v["ci"], v["gates"]
    w(f"The frozen policy (D128, fingerprint `{v['fingerprint'][:16]}`) on the validation fold: {v['rows']:,} "
      f"applicants, observed default {_p(v['observed_default'], 2)}, mean predicted {_p(v['mean_pd'], 2)}. The cutoff "
      "and the band's gain threshold are applied as numbers (D111); nothing was tuned here. Result table written "
      "beforehand: `docs/19_phase7_preregistered_results.md`.\n")
    w("| Measure | Gate | Out of fold | Validation [95% CI] | Gate result |")
    w("| --- | --- | --- | --- | --- |")
    k = o["policies"]["three_way_decline_10_d53"]["summary"]
    rows = [
        ("Profit lift over approving everyone", "≥ +10%", _s(k["lift"]), f"{_s(s['lift'])} {_ci(*ci['lift'], f=_s)}",
         g["lift_d12"]),
        ("Lift per application", "reported", _s(k["lift_unit"]), _s(s["lift_unit"]), None),
        ("Declined (auto + reviewer)", "≤ 10.5%", _p(k["declined"], 2), _p(s["declined"], 2), g["decline_cap_d14"]),
        ("Sent to review; of which bureau-led", "reported", _p(k["reviewed"]), f"{_p(s['reviewed'])}; "
         f"{_p(v['d53']['forced'], 2)}", None),
        ("Default among auto-approved", "≤ 6.5%", _p(k["default_auto_approved"]), _p(s["default_auto_approved"]),
         g["default_d13"]),
        ("Default among all approved", "reported", _p(k["default_approved"]), _p(s["default_approved"]), None),
        ("Thin-file profit per 1,000 against approving everyone", "≥", f"{k['thin_profit_amount']:.1f} vs "
         f"{k['thin_approve_all_amount']:.1f}", f"{s['thin_profit_amount']:.1f} vs {s['thin_approve_all_amount']:.1f}",
         g["thin_profit_d72"]),
        ("Thin-file approval ratio", "≥ 0.92", _r(k["thin_approval_ratio"], 3), _r(s["thin_approval_ratio"], 3),
         g["thin_ratio_d72"]),
        ("Gender ratio among repayers", "≥ 0.8", _r(k["gender"]["repayer_ratio"]),
         f"{_r(s['gender']['repayer_ratio'])} {_ci(*ci['gender'])}", g["gender_d73"]),
        ("**Age ratio among repayers**", "≥ 0.8; 0.75 fallback", _r(k["age_band"]["repayer_ratio"]),
         f"**{_r(s['age_band']['repayer_ratio'])}** {_ci(*ci['age'])}", g["age_d73"]),
        ("Reasons: every possible decline has a shown, named reason; none cites a hidden group", "100%; 0",
         "not measured", f"{_p(v['reasons']['share_with_reason'], 1)}; {v['reasons']['citing_hidden']}",
         g["reasons_d126"]),
    ]
    for name, gate, oo, vv, res in rows:
        w(f"| {name} | {gate} | {oo} | {vv} | {'–' if res is None else _gate(res)} |")
    a = s["age_band"]
    w("\nAge bands among repayers (approval): " + ", ".join(
        f"{b} {_p(x)}" for b, x in sorted(a["approval_among_repayers"].items())) +
      f". Lowest {a['lowest']}, highest {a['highest']}.\n")
    sp = v["split"]
    w(f"**The band on validation:** value {sp['value']:+.2f} per 1,000 (approve side {sp['approve_side']['value']:+.2f} "
      f"on {_p(sp['approve_side']['files'], 2)} of applicants, decline side {sp['decline_side']['value']:+.2f} on "
      f"{_p(sp['decline_side']['files'], 2)}); out of fold {o['policies']['three_way_decline_10_d53']['split']['value']:+.2f}. "
      f"Bureau-led declines are {_p(v['d53']['share_of_declines_flagged'])} of the applicants above the cutoff.\n")
    fs = v["false_decline_sensitivity"]
    w("**If reviewers wrongly decline good applicants (D115):** " + "; ".join(
        f"{_p(float(f), 0)}: lift {_s(x['lift'])}, age ratio {_r(x['age_ratio'])}, declined {_p(x['declined'])}"
        for f, x in fs.items()) + ".\n")
    rg = v["reasons"]
    w(f"**Reasons (D126):** {rg['files']:,} files can end in a decline (auto-declines and every reviewed file); "
      f"{_p(rg['share_with_reason'], 1)} have at least one shown, named reason, {rg['mean_reasons']:.2f} on average; "
      f"{rg['citing_hidden']} cite a hidden group. The top reason is the same under the other four seeds for "
      f"{_p(rg['seed_agreement']['mean'], 1)} of them on average (all five agree: "
      f"{_p(rg['seed_agreement']['all_seeds_agree'], 1)}). Top reasons: " + ", ".join(
          f"{g_} {_p(x, 1)}" for g_, x in rg["top_reason_share"].items()) + ".\n")
    w("**Out of fold beside validation** (a gap: the out-of-fold value lies outside validation's 95% interval, "
      "bootstrap or binomial):\n")
    w("| Measure | Out of fold | Validation [95%] | Gap |")
    w("| --- | --- | --- | --- |")
    for x in v["gaps"]:
        f = _r if x["measure"].endswith("ratio") else (_s if x["measure"] == "lift" else (lambda z: _p(z, 2)))
        w(f"| {x['measure'].replace('_', ' ')} | {f(x['oof'])} | {f(x['valid'])} {_ci(x['low'], x['high'], f=f)} | "
          f"{'**gap**' if x['gap'] else '–'} |")
    w("\n**D118, the D105 check:** each model's two-way policy at CatBoost's validation decline rate "
      f"({_p(v['d118']['cat_C']['declined'], 2)}); age ratio among repayers and the difference from CatBoost, paired.\n")
    w("| Model | Cutoff | Lift | Age ratio | Minus CatBoost [95% CI] | Profit against CatBoost [95% CI] | Verdict |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    for name, x in v["d118"].items():
        lab = {"cat_C": "CatBoost C (chosen)", "gbm_C": "LightGBM C", "xgb_C": "XGBoost C"}.get(name, name)
        if name == "cat_C":
            w(f"| {lab} | {_p(x['cutoff'], 2)} | {_s(x['lift'])} | {_r(x['age_ratio'])} | – | – | – |")
        else:
            w(f"| {lab} | {_p(x['cutoff'], 2)} | {_s(x['lift'])} | {_r(x['age_ratio'])} | "
              f"{x['age_diff_vs_cat_C']:+.3f} {_ci(*x['age_diff_ci'], f=lambda z: f'{z:+.3f}')} | "
              f"{_ci(*x['profit_vs_cat_C_ci'], f=_s)} | {x['verdict']} |")
    w("\n**Expected before reading validation** (docs/19), judged:\n")
    w("| Expected | Observed | Held |")
    w("| --- | --- | --- |")
    for a_, b_, ok in validation_expectations(v):
        w(f"| {a_} | {b_} | {'yes' if ok else '**no**'} |")
    failed = [n for n, x in g.items() if x is False or x == "fail"]
    gaps_ = [x["measure"] for x in v["gaps"] if x["gap"]]
    if not failed and not gaps_:
        verdict = ("every gate passes" + (" (age by D98's 0.75 fallback)" if g["age_d73"] == "fallback" else "") +
                   " and no measure shows a gap: by the pre-registered table, **go** to the test fold (step 7 decides)")
    elif failed:
        verdict = f"gates failed: {', '.join(failed)}: by the pre-registered table, **no-go** until the owner decides"
    else:
        verdict = (f"every gate passes, with gaps in {', '.join(gaps_)}: each needs a written explanation before go; "
                   "no setting changes")
    w(f"\n**Reading by the pre-registered table:** {verdict}.\n")


def write_test(b: dict, valid: dict, path: Path) -> None:
    """reports/test_result.md: the single look (E5), beside validation."""
    s, ci, g, v = b["summary"], b["ci"], b["gates"], valid["summary"]
    L = []
    w = L.append
    title = "Test fold" if b["mode"] == "test" else "REHEARSAL (training-fold sample; not the test fold)"
    how = ("Produced once by `make policy-test` (D92)" if b["mode"] == "test" else
           "A dry run of `make policy-test ARGS=--rehearse`: out-of-fold predictions on training applicants posing as "
           "the test fold; no test data was read")
    w(f"# {title}: the frozen decision policy (E5)\n")
    w(f"*{b['date']}; policy fingerprint `{b['policy_fingerprint'][:16]}`; commit `{b['git_commit'][:7]}`"
      f"{' (uncommitted changes)' if b['git_dirty'] else ''}; {b['environment']['platform']}. {b['rows']:,} applicants, "
      f"observed default {_p(b['observed_default'], 2)}, mean predicted {_p(b['mean_pd'], 2)}. {how}; "
      "the table and what each outcome means were fixed beforehand "
      "(`docs/19_phase7_preregistered_results.md`, D119, D124).*\n")
    w("| Measure | Gate | Validation | This fold [95% CI] | Gate result |")
    w("| --- | --- | --- | --- | --- |")
    rows = [("Profit lift over approving everyone", "≥ +10%", _s(v["lift"]), f"{_s(s['lift'])} {_ci(*ci['lift'], f=_s)}",
             g["lift_d12"]),
            ("Lift per application", "reported", _s(v["lift_unit"]), _s(s["lift_unit"]), None),
            ("Declined (auto + reviewer)", "≤ 10.5%", _p(v["declined"], 2), _p(s["declined"], 2), g["decline_cap_d14"]),
            ("Sent to review; of which bureau-led", "reported", _p(v["reviewed"]),
             f"{_p(s['reviewed'])}; {_p(b['d53']['forced'], 2)}", None),
            ("Default among auto-approved", "≤ 6.5%", _p(v["default_auto_approved"]), _p(s["default_auto_approved"]),
             g["default_d13"]),
            ("Default among all approved", "reported", _p(v["default_approved"]), _p(s["default_approved"]), None),
            ("Thin-file profit per 1,000 against approving everyone", "≥", f"{v['thin_profit_amount']:.1f} vs "
             f"{v['thin_approve_all_amount']:.1f}", f"{s['thin_profit_amount']:.1f} vs {s['thin_approve_all_amount']:.1f}",
             g["thin_profit_d72"]),
            ("Thin-file approval ratio", "≥ 0.92", _r(v["thin_approval_ratio"]), _r(s["thin_approval_ratio"]),
             g["thin_ratio_d72"]),
            ("Gender ratio among repayers", "≥ 0.8", _r(v["gender"]["repayer_ratio"]),
             f"{_r(s['gender']['repayer_ratio'])} {_ci(*ci['gender'])}", g["gender_d73"]),
            ("**Age ratio among repayers**", "≥ 0.8; 0.75 fallback", _r(v["age_band"]["repayer_ratio"], 4),
             f"**{_r(s['age_band']['repayer_ratio'], 4)}** {_ci(*ci['age'])}", g["age_d73"]),
            ("Reasons: shown, named reason for every possible decline; hidden cited", "100%; 0",
             f"{_p(valid['reasons']['share_with_reason'])}; {valid['reasons']['citing_hidden']}",
             f"{_p(b['reasons']['share_with_reason'])}; {b['reasons']['citing_hidden']}", g["reasons_d126"])]
    for name, gate, vv, tt, res in rows:
        w(f"| {name} | {gate} | {vv} | {tt} | {'–' if res is None else _gate(res)} |")
    fs = b["false_decline_sensitivity"]
    w("\n**If reviewers wrongly decline good applicants (D115):** " + "; ".join(
        f"{_p(float(f), 0)}: lift {_s(x['lift'])}, age ratio {_r(x['age_ratio'])}" for f, x in fs.items()) + ".\n")
    sp = b["split"]
    w(f"**The band:** {sp['value']:+.2f} per 1,000 (approve side {sp['approve_side']['value']:+.2f}, decline side "
      f"{sp['decline_side']['value']:+.2f}).\n")
    w("## E5: money against the alternatives (D127)\n")
    w("| Policy | Lift over approving everyone | Declined | Reviewed | Default, auto-approved | Age ratio | "
      "System over it [95% CI] |")
    w("| --- | --- | --- | --- | --- | --- | --- |")
    w(f"| **The system** (CatBoost C, frozen policy) | {_s(s['lift'])} | {_p(s['declined'])} | {_p(s['reviewed'])} | "
      f"{_p(s['default_auto_approved'])} | {_r(s['age_band']['repayer_ratio'])} | – |")
    labs = {"approve_all": "Approving everyone", "scorecard_C": "Stage C scorecard, own break-even, 5% band",
            "gbm_C": "LightGBM C, frozen settings"}
    for k in ("approve_all", "scorecard_C", "gbm_C"):
        x = b["e5"][k]
        if k == "approve_all":
            w(f"| {labs[k]} | – | 0.0% | 0.0% | – | 1.000 | {_s(x['system_over_benchmark'])} |")
        else:
            w(f"| {labs[k]} | {_s(x['lift'])} | {_p(x['declined'])} | {_p(x['reviewed'])} | "
              f"{_p(x['default_auto_approved'])} | {_r(x['age_ratio'])} | {_s(x['system_over_benchmark'])} "
              f"{_ci(*x['system_over_benchmark_ci'], f=_s)} |")
    w("\n## Against validation\n")
    w("A gap is a significant two-sample difference, whose 95% interval allows for both folds' noise (D130). D119's "
      "original rule (this fold's value outside validation's 95% interval) is shown beside it.\n")
    w("| Measure | Validation [95%] | This fold | Outside validation's interval (D119 as written) | "
      "Difference [95%, both folds] | **Gap (D130)** |")
    w("| --- | --- | --- | --- | --- | --- |")
    diffs = {x["measure"]: x for x in b.get("differences_from_validation", [])}
    for x in b["gaps_from_validation"]:
        f = _r if x["measure"].endswith("ratio") else (_s if x["measure"] == "lift" else (lambda z: _p(z, 2)))
        dfx = diffs.get(x["measure"])
        fd = (lambda z: f"{z:+.3f}") if x["measure"].endswith("ratio") else (lambda z: f"{100 * z:+.2f} pts")
        dcell = "–" if dfx is None else f"{fd(dfx['difference'])} {_ci(dfx['low'], dfx['high'], f=fd)}"
        sig = "–" if dfx is None else ("**yes**" if dfx["significant"] else "no")
        w(f"| {x['measure'].replace('_', ' ')} | {f(x['valid'])} {_ci(x['low'], x['high'], f=f)} | {f(x['oof'])} | "
          f"{'**gap**' if x['gap'] else '–'} | {dcell} | {sig} |")
    w("\n## Reading by the pre-registered outcome table (D119, D130)\n")
    for x in b["reading"]:
        w(f"- {x}")
    if b.get("attempts"):
        w("\n**Attempts at the single look (F1):** " + "; ".join(
            f"{a['time']} (commit {a['commit'][:7]}{', after a crash: ' + a['after_crash'] if a['after_crash'] else ''})"
            for a in b["attempts"]) + ".")
    if b.get("allow_platform_reason"):
        w(f"\n**Run outside macOS (F4):** {b['allow_platform_reason']}.")
    if b.get("predict_smoke"):
        w("\n**Rehearsal check of the real run's prediction calls (F3):** " + "; ".join(
            f"{k} {x['rows']:,} rows, all finite: {x['finite']}" for k, x in b["predict_smoke"].items()) + ".")
    path.write_text("\n".join(L) + "\n")
