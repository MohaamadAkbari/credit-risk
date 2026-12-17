"""Phase 10 step 8a (ADR 0015 D288, D290, D294; D352, D373, D374): the test that could settle the challenger, and the
two holdouts of O2, sized on validation. Nothing is run: there is no live traffic (O2).

Inputs fixed before any calculation (D373):
    effect      D118's +0.73% (the challenger's profit over the champion's, minus 1: Phase 7's `paired_difference`;
                D288 and D373 call it "of approve-all profit", but the number is relative to the champion's profit,
                D375); sensitivity 5b's +0.53% (D342)
    share       the route share of S0's shadow, 5.42% (D352); sensitivity 3.84% (approval differs) and 1.45% (outright
                swaps), all from reports/shadow.json
    test        alpha 0.05 two-sided, power 0.8, independent arms of equal size, the difference in mean profit per
                application (z test); 2,000 applications a week (D175); outcomes at 12 months; the owner's horizon is
                2 years of enrolment plus the 12-month wait (O6)
    SD          per-application realised profit of each system on validation (5b's reading, recomputed by
                `challenger_5b.systems`; its R5.3 profit point is checked against the stored one)

Designs:
    whole       every application randomised; the effect per application is 0.73% of the champion's mean profit
    disagree    only the applications where the two systems disagree are randomised (D294); the whole effect is
                carried by them in the share measured on validation (`share_of_difference`), so the effect per
                randomised application is effect x mean profit x share_of_difference / validation share
The verdict (D374, in D290's words, D380): "run the A/B test" only if the primary row (disagreement-only at 5.42%,
D118's effect) or the whole-traffic primary reaches 80% power within the horizon; otherwise "keep the champion,
close the challenger". Sensitivity rows never change it. The build refuses unless 5b's R5.3 profit point is
recomputed exactly (D382).

Holdouts (O2, D214), design only, with targets proposed here (D376):
    review      a random share of the band's reviewed files approved without review, to measure the band's c (observed
                over predicted defaults) to +-0.15 at 95% (D213's "about"); cost: the review gain forgone on them
    reject      a random share of declines approved, to measure O/E above the cutoff to +-0.10 at 95%; cost: the
                realised loss of approving them (validation outcomes)

    python -m credit_risk.models.test_design [--reports DIR]   -> DIR/test_design.md and .json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

REPORTS = Path("reports")
SHADOW = Path("reports/shadow.json")
STORED_5B = Path("data/models/phase10/step5/challenger_5b.json")
ALPHA, POWER, PER_WEEK, WAIT_WEEKS, HORIZON_WEEKS = 0.05, 0.8, 2000, 52, 104
EFFECTS = {"D118 (primary)": 0.0073, "5b (sensitivity)": None}            # None: 5b's measured point
REVIEW_HW, REJECT_HW = 0.15, 0.10
REVIEW_SHARES, REJECT_SHARES = (0.05, 0.10, 0.20), (0.01, 0.02, 0.05)
_N = NormalDist()
RUN, KEEP = "run the A/B test", "keep the champion, close the challenger"     # D290's wording (D380)


def z(p: float) -> float:
    return _N.inv_cdf(p)


def n_per_arm(delta: float, sd_a: float, sd_b: float) -> float:
    """Applications per arm for a two-sided z test of the difference in means (independent arms)."""
    return (z(1 - ALPHA / 2) + z(POWER)) ** 2 * (sd_a ** 2 + sd_b ** 2) / delta ** 2


def power_at(n: float, delta: float, sd_a: float, sd_b: float) -> float:
    return _N.cdf(abs(delta) / math.sqrt((sd_a ** 2 + sd_b ** 2) / n) - z(1 - ALPHA / 2))


def shares_from_shadow(path: Path = SHADOW) -> dict:
    s0 = json.loads(Path(path).read_text())["runs"]["S0"]
    n = s0["decisions"]
    c = s0["champion_to_challenger"]
    return {"routes differ": s0["differ"] / n,
            "approval differs": (s0["only_challenger_approves"] + s0["only_champion_approves"]) / n,
            "outright swaps": (c["approve->decline"] + c["decline->approve"]) / n,
            "champion_band": s0["champion_routes"]["band"] / n,
            "champion_declines": s0["champion_routes"]["above_cutoff"] / n}


def validation():
    """Both systems on validation (5b's reading recomputed) and the check against the stored R5.3 point."""
    from credit_risk.models import challenger_5b as c5
    (d, _, dec), (d0, _, dec0), cfg7, _ = c5.systems()
    point = float(dec["profit"].sum() / dec0["profit"].sum() - 1)
    stored = json.loads(STORED_5B.read_text())["results"]["R5.3"]["profit"]["point"]
    return d0, dec, dec0, cfg7, point, stored


def subsets(dec, dec0) -> dict:
    from credit_risk.policy.rules import APPROVE, DECLINE
    a, b = dec["code"], dec0["code"]
    return {"routes differ": a != b, "approval differs": (a == APPROVE) != (b == APPROVE),
            "outright swaps": ((a == APPROVE) & (b == DECLINE)) | ((a == DECLINE) & (b == APPROVE))}


def designs(dec, dec0, point: float, shadow: dict) -> list[dict]:
    pa, pb = dec["profit"], dec0["profit"]
    mean_cm, diff = float(pb.mean()), pa - pb
    rows = []
    for eff_name, eff in EFFECTS.items():
        e = point if eff is None else eff
        delta_all = e * mean_cm
        n = n_per_arm(delta_all, float(pa.std()), float(pb.std()))
        rows.append(_row("whole traffic", eff_name, e, 1.0, 1.0, 1.0, delta_all, float(pa.std()), float(pb.std()), n))
        for name, m in subsets(dec, dec0).items():
            share_val, share_diff = float(m.mean()), float(diff[m].sum() / diff.sum())
            delta = delta_all * share_diff / share_val
            sa, sb = float(pa[m].std()), float(pb[m].std())
            rows.append(_row(f"disagreement-only ({name})", eff_name, e, shadow[name], share_val, share_diff, delta, sa,
                             sb, n_per_arm(delta, sa, sb)))
    return rows


def _row(design, eff_name, e, share, share_val, share_diff, delta, sa, sb, n) -> dict:
    weekly = PER_WEEK * share
    weeks = 2 * n / weekly
    n_h = HORIZON_WEEKS * weekly / 2
    return {"design": design, "effect": eff_name, "effect_value": e, "enrolment_share": share,
            "validation_share": share_val, "share_of_difference": share_diff, "delta_per_unit": delta,
            "sd_challenger": sa, "sd_champion": sb, "n_per_arm": n, "enrolment_weeks": weeks,
            "total_months": (weeks + WAIT_WEEKS) * 12 / 52, "within_horizon": weeks <= HORIZON_WEEKS,
            "applications_per_week_for_horizon": 2 * n / (share * HORIZON_WEEKS),
            "power_within_horizon": power_at(n_h, delta, sa, sb), "profit_forgone": n * abs(delta),
            "primary": eff_name.endswith("(primary)") and design in ("whole traffic",
                                                                     "disagreement-only (routes differ)")}


def holdouts(d0, dec0, cfg7, shadow: dict) -> dict:
    """O2's two holdouts on the champion's validation decisions (design only)."""
    from credit_risk.models import retrain as rn
    from credit_risk.policy import metrics as mt
    from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW
    res = dec0["res"]
    band = (dec0["code"] == REVIEW) & res["band"] & ~res["forced"]
    p = d0.p[band]
    n_c = z(0.975) ** 2 * float(np.mean(p * (1 - p))) / (REVIEW_HW ** 2 * float(np.mean(p)) ** 2)
    gain = float(np.mean(res["gain"][band]))
    rate_band = PER_WEEK * shadow["champion_band"]
    review = {"target": f"to +-{REVIEW_HW} at 95%", "files": n_c, "band_files_validation": int(band.sum()),
              "mean_pd": float(np.mean(p)), "gain_forgone_per_file": gain, "cost": n_c * gain,
              "band_per_week": rate_band,
              "by_share": [{"share": h, "weeks": n_c / (rate_band * h), "total_months": (n_c / (rate_band * h) + WAIT_WEEKS) * 12 / 52}
                           for h in REVIEW_SHARES]}
    dec = dec0["code"] == DECLINE
    q = d0.p[dec]
    n_r = z(0.975) ** 2 * float(np.mean(q * (1 - q))) / (REJECT_HW ** 2 * float(np.mean(q)) ** 2)
    e = rn.economics(cfg7)
    approve_all = mt.contributions(np.full(len(d0), APPROVE), d0.y, d0.amount, e)[0]
    loss = -float(np.mean(approve_all[dec]))
    rate_dec = PER_WEEK * shadow["champion_declines"]
    reject = {"target": f"O/E above the cutoff to +-{REJECT_HW} at 95%", "files": n_r, "declines_validation": int(dec.sum()),
              "mean_pd": float(np.mean(q)), "observed_default_rate": float(np.mean(d0.y[dec])),
              "loss_per_approved_decline": loss, "cost": n_r * loss, "declines_per_week": rate_dec,
              "by_share": [{"share": r, "weeks": n_r / (rate_dec * r), "total_months": (n_r / (rate_dec * r) + WAIT_WEEKS) * 12 / 52}
                           for r in REJECT_SHARES]}
    return {"review": review, "reject_inference": reject}


def build() -> dict:
    shadow = shares_from_shadow()
    d0, dec, dec0, cfg7, point, stored = validation()
    if point != stored:                                           # D382: the design rests on 5b's reading, exactly
        raise SystemExit(f"5b's R5.3 profit point does not reproduce: recomputed {point!r}, stored {stored!r}; "
                         "nothing written (D382)")
    rows = designs(dec, dec0, point, shadow)
    primary = [r for r in rows if r["primary"]]
    feasible = [r for r in primary if r["within_horizon"]]
    verdict = RUN if feasible else KEEP
    return {"inputs": {"alpha": ALPHA, "power": POWER, "per_week": PER_WEEK, "wait_weeks": WAIT_WEEKS,
                       "horizon_enrolment_weeks": HORIZON_WEEKS, "effects": {k: (point if v is None else v)
                                                                            for k, v in EFFECTS.items()},
                       "shadow_shares": shadow, "applications_validation": int(len(d0)),
                       "mean_profit_champion": float(dec0["profit"].mean()),
                       "mean_profit_challenger": float(dec["profit"].mean())},
            "check_5b": {"recomputed": point, "stored": stored, "equal": point == stored},
            "designs": rows, "holdouts": holdouts(d0, dec0, cfg7, shadow),
            "d290": {"condition_1_r52": True, "condition_2_r53": True,
                     "condition_3_design_within_horizon": bool(feasible), "verdict": verdict,
                     "reason": ("a primary design reaches 80% power within the horizon" if feasible else
                                "no primary design reaches 80% power within 2 years of enrolment")}}


def _m(x: float) -> str:
    return f"{x / 1e6:,.1f}M"


def markdown(s: dict) -> str:
    i, v = s["inputs"], s["d290"]
    L = ["# Phase 10 step 8a: the test that could settle the challenger, and O2's holdouts (ADR 0015 D288, D290)", "",
         "Sized on validation from 5b's reading (both systems recomputed; R5.3's profit point "
         f"{s['check_5b']['recomputed']:+.4%} equals the stored one: {'yes' if s['check_5b']['equal'] else '**no**'}). "
         "Inputs fixed before any calculation (D373). Nothing is run. Regenerate: `make test-design`.", "",
         f"## D290's verdict: **{v['verdict']}**", "",
         f"Conditions 1 (R5.2) and 2 (R5.3) hold (D340). Condition 3: {v['reason']}. The rule is D374's: only the "
         "primary rows decide; sensitivity rows are reported.", "",
         "## The two designs", "",
         f"Two-sided alpha {i['alpha']}, power {i['power']}, independent arms, difference in mean realised profit per "
         f"application; {i['per_week']:,} applications a week; outcomes {i['wait_weeks']} weeks later; the horizon is "
         f"{i['horizon_enrolment_weeks']} weeks of enrolment plus the wait (O6). Mean profit per application on "
         f"validation: champion {i['mean_profit_champion']:,.0f}, challenger {i['mean_profit_challenger']:,.0f}.", "",
         "| Design | Effect | Share randomised | Effect per randomised application | SD (challenger / champion) | "
         "Per arm | Enrolment | Total | Power in 2 years | Profit forgone by the worse arm |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in s["designs"]:
        tag = " **(primary)**" if r["primary"] else ""
        L += [f"| {r['design']}{tag} | {r['effect']} {r['effect_value']:+.2%} | {r['enrolment_share']:.2%} | "
              f"{r['delta_per_unit']:,.0f} | {r['sd_challenger']:,.0f} / {r['sd_champion']:,.0f} | {r['n_per_arm']:,.0f} | "
              f"{r['enrolment_weeks'] / 52:,.1f} years | {r['total_months'] / 12:,.1f} years | "
              f"{r['power_within_horizon']:.2f} | {_m(r['profit_forgone'])} |"]
    prim = [r for r in s["designs"] if r["primary"]]
    L += [""] + [f"**{r['design']}** would fit 2 years of enrolment at {r['applications_per_week_for_horizon']:,.0f} "
                 f"applications a week ({r['applications_per_week_for_horizon'] / PER_WEEK:.1f} times today's {PER_WEEK:,})."
                 for r in prim]
    sw = next(r for r in s["designs"] if r["design"].endswith("(outright swaps)") and r["effect"].endswith("(primary)"))
    L += ["", f"**Flagged:** randomising only outright swaps (one system approves, the other declines, no review on "
          f"either side) reaches 80% power in {sw['enrolment_weeks'] / 52:.1f} years ({sw['power_within_horizon']:.2f} "
          f"within 2 years), but it tests only the {sw['share_of_difference']:.0%} of the profit difference those "
          "applications carry, not the whole system. It is a sensitivity row: by D374 it does not change the verdict."]
    L += ["", "The disagreement-only rows assume the whole effect sits in the randomised applications in the share "
          "measured on validation (routes differ: "
          f"{next(r['share_of_difference'] for r in s['designs'] if r['design'].endswith('(routes differ)')):.1%} of the "
          "profit difference). A review's final decision depends on the reviewer, so routes differing is an upper "
          "bound on decisions differing (D343).", "",
          "## O2's holdouts (design only)", ""]
    rv, rj = s["holdouts"]["review"], s["holdouts"]["reject_inference"]
    L += [f"**Random review holdout (D214):** approve a random share of the band's reviewed files without review, to "
          f"measure the band's c {rv['target']}. Needs {rv['files']:,.0f} matured files (band PD averages "
          f"{rv['mean_pd']:.3f}); costs the review gain forgone, {rv['gain_forgone_per_file']:,.0f} a file, "
          f"{_m(rv['cost'])} in all. The band receives {rv['band_per_week']:.0f} files a week.", "",
          "| Holdout share | Enrolment | With the 12-month wait |", "|---|---|---|"]
    L += [f"| {h['share']:.0%} | {h['weeks']:,.0f} weeks | {h['total_months'] / 12:,.1f} years |" for h in rv["by_share"]]
    L += ["", f"**Reject-inference holdout:** approve a random share of declines, to measure {rj['target']}. Needs "
          f"{rj['files']:,.0f} matured files (declined PD averages {rj['mean_pd']:.3f}; observed default rate on "
          f"validation {rj['observed_default_rate']:.1%}); costs the loss of approving them, "
          f"{rj['loss_per_approved_decline']:,.0f} a file, {_m(rj['cost'])} in all. The champion declines "
          f"{rj['declines_per_week']:.0f} applications a week.", "",
          "| Holdout share | Enrolment | With the 12-month wait |", "|---|---|---|"]
    L += [f"| {h['share']:.0%} | {h['weeks']:,.0f} weeks | {h['total_months'] / 12:,.1f} years |" for h in rj["by_share"]]
    L += ["", "The holdouts' precision targets are proposed with this design (D376); they change sizes, not the verdict."]
    return "\n".join(L) + "\n"


def write(reports: Path = REPORTS) -> dict:
    s = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "test_design.json").write_text(json.dumps(s, indent=1, sort_keys=True) + "\n")
    (reports / "test_design.md").write_text(markdown(s))
    return s


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reports", type=Path, default=REPORTS)
    a = ap.parse_args(argv)
    s = write(a.reports)
    print(f"D290: {s['d290']['verdict']} ({s['d290']['reason']})", file=sys.stderr)


if __name__ == "__main__":
    main()
