"""Experiments E1-E4, E6, E7 of the formulation report on out-of-fold predictions (ADR 0012, D114-D116).

Every function takes a PolicyData (normally the out-of-fold training fold, D111) and the economics, and returns plain
numbers for reports/decision_policy.json. Nothing here reads the validation or test fold.

    three_way   the policy at a cutoff and capacity (base decision, review band by expected money gain, D53 files first)
    e4_curve    profit, decline rate, default, thin-file and fairness measures along the cutoff grid; marks
    e1_capacity profit by review capacity at the break-even cutoff; marginal value of each extra point
    e2_grid     margin x LGD x review cost: own break-even cutoff, two-way and three-way profit
    e3_reviewer the band chosen at the central catch rate, re-valued over catch rate, false declines and review cost;
                the break-even catch rate e* and D115's verdict
    e3b         D123: where in the band reviewers add value (approve side, decline side); the band under a
                risk-scaled catch rate, re-chosen; f = 5%; D123's rule picks the primary catch model
    band_split  the band's files and value on each side of the cutoff
    e6_term     per-loan break-even from a term-scaled margin against the flat cutoff
    e7_thin     thin-file applicants just above the cutoff go to review first
    d53         what routing bureau-led declines to review costs (D116)
    conformal   the Mondrian conformal "unsure" zone at the same capacity as the band (E4)
"""
from __future__ import annotations

import math

import numpy as np

from credit_risk.evaluate.profit import term_margin
from credit_risk.policy import metrics as mt
from credit_risk.policy.data import PolicyData
from credit_risk.policy.rules import (
    APPROVE,
    DECLINE,
    REVIEW,
    PolicyEconomics,
    base_approve,
    codes,
    conformal_codes,
    conformal_for_capacity,
    review_gain,
    select_band,
)


def grid(spec) -> np.ndarray:
    lo, hi, step = spec
    return np.round(np.arange(lo, hi + step / 2, step), 6)


def groups(d: PolicyData) -> dict:
    if "groups" not in d.extra:
        d.extra["groups"] = {"age_band": mt.encode(d.age_band), "gender": mt.encode(d.gender)}
    return d.extra["groups"]


def summarize(d: PolicyData, code, e: PolicyEconomics, margin=None, term=None) -> dict:
    g = groups(d)
    return mt.summary(code, d.y, d.amount, e, d.thin, g["age_band"], g["gender"], margin=margin, term_margin=term,
                      p=d.p)


def light(s: dict) -> dict:
    """The columns of a curve row."""
    return {"profit_amount": s["profit_amount"], "lift": s["lift"], "profit_unit": s["profit_unit"],
            "lift_unit": s["lift_unit"], "declined": s["declined"],
            "declined_principal": s["declined_principal"], "reviewed": s["reviewed"],
            "default_auto_approved": s["default_auto_approved"], "default_approved": s["default_approved"],
            "thin_approval_ratio": s["thin_approval_ratio"],
            "thin_profit_ok": s["thin_profit_amount"] >= s["thin_approve_all_amount"],
            "age_ratio": s["age_band"]["repayer_ratio"], "gender_ratio": s["gender"]["repayer_ratio"],
            **({"profit_term": s["profit_term"], "lift_term": s["lift_term"]} if "profit_term" in s else {})}


def three_way(d: PolicyData, e: PolicyEconomics, cutoff, capacity: float, forced=None, margin=None) -> dict:
    """{code, approve, band, threshold, gain}: the base decision at `cutoff`, then the review band (D113)."""
    m = e.margin if margin is None else margin
    a = base_approve(d.p, cutoff)
    g = review_gain(d.p, a, m, e) * d.amount
    f = None if forced is None else np.asarray(forced, bool) & ~a
    band, thr = select_band(g, capacity, f)
    return {"code": codes(a, band), "approve": a, "band": band, "threshold": thr, "gain": g}


def band_split(d: PolicyData, pol: dict, e: PolicyEconomics, margin=None) -> dict:
    """D123: the band's files and its value over the two-way policy at the same cutoff, below the cutoff (approve
    side: reviewers can only decline) and above it (decline side: reviewers can approve). Per 1,000 of principal."""
    two = np.where(pol["approve"], APPROVE, DECLINE)
    gain = mt.contributions(pol["code"], d.y, d.amount, e, margin, p=d.p)[0] - \
        mt.contributions(two, d.y, d.amount, e, margin, p=d.p)[0]
    w = d.amount.sum()
    b, a = pol["band"], pol["approve"]
    out = {"files": float(b.mean()), "value": float(1000 * gain.sum() / w)}
    for side, m in (("approve_side", b & a), ("decline_side", b & ~a)):
        out[side] = {"files": float(m.mean()), "share_of_band": float(m.sum() / max(b.sum(), 1)),
                     "value": float(1000 * gain[m].sum() / w),
                     "pd_range": [float(d.p[m].min()), float(d.p[m].max())] if m.any() else None,
                     "amount_vs_mean": float(d.amount[m].mean() / d.amount.mean()) if m.any() else None}
    return out


def _cap_cutoff(d: PolicyData, e: PolicyEconomics, cap: float, capacity: float, forced=None) -> float:
    """The lowest cutoff whose policy (band included) declines at most `cap` of applicants (bisection)."""
    lo, hi = e.break_even, 0.6
    if mt.contributions(three_way(d, e, lo, capacity, forced)["code"], d.y, d.amount, e, p=d.p)[1].mean() >= 1 - cap:
        return lo
    for _ in range(40):
        mid = (lo + hi) / 2
        appr = mt.contributions(three_way(d, e, mid, capacity, forced)["code"], d.y, d.amount, e, p=d.p)[1]
        lo, hi = (lo, mid) if 1 - appr.mean() <= cap else (mid, hi)
    return float(hi)


# --------------------------------------------------------------------------------------------------------------- E4
def e4_curve(d: PolicyData, e: PolicyEconomics, cfg: dict) -> dict:
    cuts = grid(cfg["cutoff"])
    rows = []
    for t in cuts:
        s = summarize(d, np.where(d.p < t, APPROVE, DECLINE), e)
        rows.append({"cutoff": float(t), **light(s)})
    best = max(rows, key=lambda r: r["profit_amount"])
    marks = {"break_even": e.break_even, "profit_optimal": best["cutoff"]}
    for cap in cfg.get("marks", []):
        marks[f"decline_{cap:.2f}"] = float(np.quantile(d.p, 1 - cap, method="higher")) + 1e-12
    return {"rows": rows, "marks": marks}


# --------------------------------------------------------------------------------------------------------------- E1
def e1_capacity(d: PolicyData, e: PolicyEconomics, cfg: dict) -> dict:
    rows = []
    for c in grid(cfg["capacity"]):
        pol = three_way(d, e, e.break_even, float(c))
        s = summarize(d, pol["code"], e)
        sp = band_split(d, pol, e)
        rows.append({"capacity": float(c), **light(s), "band_threshold": pol["threshold"],
                     "approve_side_value": sp["approve_side"]["value"], "decline_side_value": sp["decline_side"]["value"],
                     "approve_side_share": sp["approve_side"]["share_of_band"],
                     "band_pd_low": float(d.p[pol["band"]].min()) if pol["band"].any() else None,
                     "band_pd_high": float(d.p[pol["band"]].max()) if pol["band"].any() else None})
    for i, r in enumerate(rows):
        r["marginal_per_point"] = None if i == 0 else \
            (r["profit_amount"] - rows[i - 1]["profit_amount"]) / ((r["capacity"] - rows[i - 1]["capacity"]) * 100)
    pos = int((d.p >= 0).sum())
    g_all = review_gain(d.p, base_approve(d.p, e.break_even), e.margin, e)
    return {"rows": rows, "share_with_positive_gain": float((g_all > 0).sum() / pos)}


# --------------------------------------------------------------------------------------------------------------- E2
def e2_grid(d: PolicyData, e: PolicyEconomics, cfg: dict) -> list[dict]:
    out = []
    for m in cfg["margin"]:
        for L in cfg["lgd"]:
            for c in cfg["review_cost"]:
                ec = e.with_(margin=float(m), lgd=float(L), review_cost=float(c))
                two = summarize(d, np.where(d.p < ec.break_even, APPROVE, DECLINE), ec)
                three = summarize(d, three_way(d, ec, ec.break_even, cfg["capacity"])["code"], ec)
                out.append({"margin": m, "lgd": L, "review_cost": c, "break_even": ec.break_even,
                            "approve_all_amount": two["approve_all_amount"],
                            "two_way_profit": two["profit_amount"], "two_way_lift": two["lift"],
                            "three_way_profit": three["profit_amount"], "three_way_lift": three["lift"],
                            "band_value": three["profit_amount"] - two["profit_amount"],
                            "declined": three["declined"], "age_ratio": three["age_band"]["repayer_ratio"]})
    return out


# --------------------------------------------------------------------------------------------------------------- E3
def e3_reviewer(d: PolicyData, e: PolicyEconomics, cfg: dict) -> dict:
    """The band is chosen once at the central economics, then re-valued: what if reviewers are worse or better?"""
    pol = three_way(d, e, e.break_even, cfg["capacity"])
    two = np.where(d.p < e.break_even, APPROVE, DECLINE)
    w = d.amount.sum()
    rows, verdicts = [], []
    for c in cfg["review_cost"]:
        for f in cfg["false_decline"]:
            ef = e.with_(review_cost=float(c), false_decline=float(f))
            base = mt.contributions(two, d.y, d.amount, ef, p=d.p)[0].sum()
            vals = []
            for ce in grid(cfg["catch_rate"]):
                ee = ef.with_(catch_rate=float(ce))
                prof, appr = mt.contributions(pol["code"], d.y, d.amount, ee, p=d.p)
                s = summarize(d, pol["code"], ee)
                gain = 1000 * (prof.sum() - base) / w
                vals.append(gain)
                rows.append({"review_cost": c, "false_decline": f, "catch_rate": float(ce), "band_gain": gain,
                             "lift": s["lift"], "age_ratio": s["age_band"]["repayer_ratio"],
                             "declined": s["declined"]})
            # the gain is linear in the catch rate: solve gain(e*) = 0 from the grid's end points
            x = grid(cfg["catch_rate"])
            slope = (vals[-1] - vals[0]) / (x[-1] - x[0])
            e_star = float(x[0] - vals[0] / slope) if slope > 0 else math.inf
            verdicts.append({"review_cost": c, "false_decline": f, "break_even_catch_rate": e_star,
                             "verdict": verdict(e_star, cfg["honesty"]["result_if_break_even_at_most"],
                                                e.catch_rate)})
    return {"rows": rows, "break_even": verdicts, "band_share": float(pol["band"].mean()),
            "catch_model": e.catch_model, "split": band_split(d, pol, e),
            "band_pd": [float(d.p[pol["band"]].min()), float(d.p[pol["band"]].max())]}


def e3b(d: PolicyData, e: PolicyEconomics, cfg: dict) -> dict:
    """D123 (written before it was run): the flat-catch band of D113 against a band re-chosen under the risk-scaled
    catch rate, each valued under both catch models and at the planning false-decline rate; then D123's rule: the
    risk-scaled band becomes primary if, valued under its own model, it keeps at least `keep_at_least` of the flat
    band's value under the flat model; otherwise the band is a bet (D115) and the owner decides."""
    cap, be = cfg["capacity"], e.break_even
    flat, scaled = e.with_(catch_model="flat"), e.with_(catch_model="risk_scaled")
    bands = {"flat_band": three_way(d, flat, be, cap), "risk_scaled_band": three_way(d, scaled, be, cap)}
    rows = []
    for bname, pol in bands.items():
        for model, em in (("flat", flat), ("risk_scaled", scaled)):
            for f in (0.0, cfg["false_decline"]):
                ee = em.with_(false_decline=float(f))
                sp = band_split(d, pol, ee)
                s = summarize(d, pol["code"], ee)
                rows.append({"band": bname, "valued_with": model, "false_decline": f, "value": sp["value"],
                             "approve_side_value": sp["approve_side"]["value"],
                             "decline_side_value": sp["decline_side"]["value"], "lift": s["lift"],
                             "declined": s["declined"], "age_ratio": s["age_band"]["repayer_ratio"]})
    shape = {k: band_split(d, pol, flat if k == "flat_band" else scaled) for k, pol in bands.items()}
    ref = next(r["value"] for r in rows if r["band"] == "flat_band" and r["valued_with"] == "flat"
               and r["false_decline"] == 0)
    kept = next(r["value"] for r in rows if r["band"] == "risk_scaled_band" and r["valued_with"] == "risk_scaled"
                and r["false_decline"] == 0)
    # the scaled band's break-even scale of the catch rate (its value is linear in the catch rate)
    pol = bands["risk_scaled_band"]
    v0 = band_split(d, pol, scaled.with_(catch_rate=0.0))["value"]
    e_star = float(scaled.catch_rate * (-v0) / (kept - v0)) if kept > v0 else math.inf
    primary = "risk_scaled" if kept >= cfg["keep_at_least"] * ref else "bet"
    return {"rows": rows, "shape": shape, "reference_value": ref, "risk_scaled_value": kept,
            "kept_share": kept / ref if ref else None, "threshold": cfg["keep_at_least"] * ref,
            "risk_scaled_break_even_catch_rate": e_star, "verdict": primary,
            "primary_catch_model": "risk_scaled" if primary == "risk_scaled" else "flat"}


def verdict(e_star: float, result_at_most: float, central: float) -> str:
    """D115."""
    if e_star <= result_at_most:
        return "result"
    if e_star <= central:
        return "bet"
    return "not used"


# --------------------------------------------------------------------------------------------------------------- E6
def e6_term(d: PolicyData, e: PolicyEconomics, cfg_e4: dict) -> dict:
    m_i = term_margin(d.term, e.margin)
    be_i = m_i / (m_i + e.lgd)
    flat = summarize(d, np.where(d.p < e.break_even, APPROVE, DECLINE), e, term=m_i)
    term = summarize(d, np.where(d.p < be_i, APPROVE, DECLINE), e, term=m_i)
    term3 = summarize(d, three_way(d, e, be_i, cfg_e4["capacity"], margin=m_i)["code"], e, term=m_i)
    q = np.quantile(be_i, [0.05, 0.5, 0.95])
    return {"break_even_per_loan": {"p05": float(q[0]), "median": float(q[1]), "p95": float(q[2])},
            "margin_per_loan": {"median": float(np.median(m_i)),
                                "amount_weighted_mean": float(np.average(m_i, weights=d.amount))},
            "flat_cutoff": light(flat), "per_loan_cutoff": light(term), "per_loan_three_way": light(term3)}


# --------------------------------------------------------------------------------------------------------------- E7
def e7_thin(d: PolicyData, e: PolicyEconomics, cfg: dict, forced=None) -> list[dict]:
    out, ref = [], None
    for delta in cfg["delta"]:
        near = d.thin & (d.p >= e.break_even) & (d.p < e.break_even + delta)
        f = near if forced is None else (near | forced)
        pol = three_way(d, e, e.break_even, cfg["capacity"], forced=f)
        prof, appr = mt.contributions(pol["code"], d.y, d.amount, e, p=d.p)
        s = summarize(d, pol["code"], e)
        row = {"delta": delta, "thin_forced": int((near & ~pol["approve"]).sum()), **light(s),
               "thin_approved": float(appr[d.thin].sum()), "profit_sum": float(prof.sum())}
        if ref is None:
            ref = row
        extra = row["thin_approved"] - ref["thin_approved"]
        row["extra_thin_approvals"] = extra
        row["cost_per_extra_thin_approval"] = None if extra <= 0 else \
            float((ref["profit_sum"] - row["profit_sum"]) / extra / d.amount.mean())
        out.append(row)
    return out


# -------------------------------------------------------------------------------------------------------------- D53
def d53(d: PolicyData, e: PolicyEconomics, capacity: float) -> dict:
    a = base_approve(d.p, e.break_even)
    flagged = d.flagged & ~a
    plain = three_way(d, e, e.break_even, capacity)
    routed = three_way(d, e, e.break_even, capacity, forced=d.flagged)
    sp, sr = summarize(d, plain["code"], e), summarize(d, routed["code"], e)
    g = review_gain(d.p, a, e.margin, e)
    return {"declines": int((~a).sum()), "flagged": int(flagged.sum()), "share_of_declines": float(flagged.mean() /
            (~a).mean()), "share_of_applicants": float(flagged.mean()),
            "flagged_mean_pd": float(d.p[flagged].mean()) if flagged.any() else None,
            "flagged_with_positive_gain": float((g[flagged] > 0).mean()) if flagged.any() else None,
            "capacity_used_by_flagged": float(flagged.mean() / capacity) if capacity else None,
            "band_only": light(sp), "band_with_d53": light(sr),
            "cost_per_1000": sp["profit_amount"] - sr["profit_amount"]}


# -------------------------------------------------------------------------------------------------------- conformal
def conformal(d: PolicyData, e: PolicyEconomics, capacity: float) -> dict:
    c = conformal_for_capacity(d.p, d.y, capacity)
    code = conformal_codes(d.p, c["lo"], c["hi"])
    s = summarize(d, code, e)
    ev = summarize(d, three_way(d, e, e.break_even, capacity)["code"], e)
    return {**c, "approve": float((code == APPROVE).mean()), "review": float((code == REVIEW).mean()),
            "decline": float((code == DECLINE).mean()), "conformal": light(s), "ev_band": light(ev),
            "winner": "ev_band" if ev["profit_amount"] >= s["profit_amount"] else "conformal"}
