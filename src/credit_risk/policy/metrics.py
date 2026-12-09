"""What a three-way policy earns and whom it approves (ADR 0012, D113, D119). Pure functions on arrays.

Reviewer outcomes are taken in expectation (D113): a reviewed defaulter is declined with probability e (the catch
rate), a reviewed repayer with probability f; every reviewed file costs c x principal. So each application has an
expected profit and an expected probability of approval, and every rate below (decline rate, default among approved,
approval ratios) uses them. Profit is per 1,000 of principal applied for (D54), unit-weighted beside it.

    contributions -> expected profit and approval probability per application
    summary       -> profit, lift, shares, default rates, thin-file guardrails (D72), gender and age ratios (D73)
    bootstrap     -> paired 95% intervals: lift over approving everyone and the age and gender ratios, same resamples
"""
from __future__ import annotations

import numpy as np

from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW, PolicyEconomics


def contributions(code, y, amount, e: PolicyEconomics, margin=None, p=None) -> tuple[np.ndarray, np.ndarray]:
    """(expected profit per application, expected approval probability). `margin` overrides e.margin (E6: per loan);
    `p`, the predicted PD, is needed when the catch rate is risk-scaled (D123)."""
    code, y = np.asarray(code), np.asarray(y, dtype="float64")
    w = np.asarray(amount, dtype="float64")
    m = e.margin if margin is None else np.asarray(margin, dtype="float64")
    catch = e.catch(p) if (code == REVIEW).any() else 0.0      # no review, no reviewer: the PD is not needed
    approve = (1 - y) * m - y * e.lgd
    review = (1 - y) * (1 - e.false_decline) * m - y * (1 - catch) * e.lgd - e.review_cost
    profit = w * np.select([code == APPROVE, code == REVIEW], [approve, review], 0.0)
    appr = np.select([code == APPROVE, code == REVIEW], [np.ones_like(y), (1 - y) * (1 - e.false_decline)
                                                         + y * (1 - catch)], 0.0)
    return profit, appr


def encode(levels) -> tuple[np.ndarray, list]:
    """(integer code per row, sorted level names); -1 for missing. Pass the result anywhere a grouping is expected
    to avoid re-encoding in loops."""
    return _codes(levels)


def _codes(levels) -> tuple[np.ndarray, list]:
    if isinstance(levels, tuple):
        return levels
    v = np.asarray(levels, dtype=object)
    names = sorted({x for x in v if isinstance(x, str)})
    idx = {n: i for i, n in enumerate(names)}
    return np.array([idx.get(x, -1) for x in v]), names


def group_rates(appr, y, groups) -> dict:
    """Approval per level (expected), plain and among repayers; lowest over highest of each (D73)."""
    g, names = _codes(groups)
    appr, rep = np.asarray(appr, dtype="float64"), np.asarray(y) == 0
    ok = g >= 0
    k = len(names)
    plain = np.bincount(g[ok], appr[ok], k) / np.bincount(g[ok], minlength=k)
    m = ok & rep
    among = np.bincount(g[m], appr[m], k) / np.bincount(g[m], minlength=k)
    return {"approval": dict(zip(names, plain.round(6).tolist(), strict=True)),
            "approval_among_repayers": dict(zip(names, among.round(6).tolist(), strict=True)),
            "ratio": float(plain.min() / plain.max()), "repayer_ratio": float(among.min() / among.max()),
            "lowest": names[int(among.argmin())], "highest": names[int(among.argmax())]}


def summary(code, y, amount, e: PolicyEconomics, thin, age_band, gender, margin=None, term_margin=None,
            p=None) -> dict:
    """Every number D119 judges a policy by (point estimates; D124: point estimates decide)."""
    code, y = np.asarray(code), np.asarray(y)
    w = np.asarray(amount, dtype="float64")
    thin = np.asarray(thin, bool)
    profit, appr = contributions(code, y, w, e, margin, p)
    base, _ = contributions(np.full(len(y), APPROVE), y, w, e, margin, p)
    unit, _ = contributions(code, y, np.ones(len(y)), e, margin, p)
    unit_base, _ = contributions(np.full(len(y), APPROVE), y, np.ones(len(y)), e, margin, p)
    auto = code == APPROVE
    out = {
        "applicants": int(len(y)),
        "profit_amount": float(1000 * profit.sum() / w.sum()),
        "profit_unit": float(1000 * unit.mean()),
        "approve_all_amount": float(1000 * base.sum() / w.sum()),
        "lift": float(profit.sum() / base.sum() - 1),
        "approve_all_unit": float(1000 * unit_base.mean()), "lift_unit": float(unit.sum() / unit_base.sum() - 1),
        "auto_approved": float(auto.mean()), "reviewed": float((code == REVIEW).mean()),
        "auto_declined": float((code == DECLINE).mean()),
        "declined": float(1 - appr.mean()), "declined_principal": float(1 - np.average(appr, weights=w)),
        "default_auto_approved": float(y[auto].mean()) if auto.any() else float("nan"),
        "default_approved": float((appr * y).sum() / appr.sum()) if appr.sum() > 0 else float("nan"),
        "thin_profit_amount": float(1000 * profit[thin].sum() / w[thin].sum()),
        "thin_approve_all_amount": float(1000 * base[thin].sum() / w[thin].sum()),
        "thin_approval_ratio": float(appr[thin].mean() / appr[~thin].mean()),
        "age_band": group_rates(appr, y, age_band), "gender": group_rates(appr, y, gender),
    }
    if term_margin is not None:
        tp, _ = contributions(code, y, w, e, term_margin, p)
        tb, _ = contributions(np.full(len(y), APPROVE), y, w, e, term_margin, p)
        out["profit_term"] = float(1000 * tp.sum() / w.sum())
        out["lift_term"] = float(tp.sum() / tb.sum() - 1)
    return out


def gates(s: dict, targets: dict, fallback_age: float, decline_cap: float | None = None,
          cap_tolerance: float = 0.0) -> dict:
    """D119's gates on a summary, judged on point estimates (D124). The age gate reads 'pass' (>= 0.8), 'fallback'
    (>= D98's 0.75) or 'fail'. The decline cap is set out of fold (tolerance 0) and judged on validation and test as
    at most cap + `cap_tolerance` (D124: 0.5 points, for sampling and the prediction shift)."""
    age = s["age_band"]["repayer_ratio"]
    out = {"lift_d12": s["lift"] >= targets["min_lift"],
           "default_d13": s["default_auto_approved"] <= targets["max_default_approved"],
           "thin_profit_d72": s["thin_profit_amount"] >= s["thin_approve_all_amount"],
           "thin_ratio_d72": s["thin_approval_ratio"] >= targets["min_thin_approval_ratio"],
           "gender_d73": s["gender"]["repayer_ratio"] >= targets["min_repayer_ratio"],
           "age_d73": "pass" if age >= targets["min_repayer_ratio"] else "fallback" if age >= fallback_age else "fail"}
    if decline_cap is not None:
        out["decline_cap_d14"] = s["declined"] <= decline_cap + cap_tolerance + 1e-12
    return {k: (bool(v) if isinstance(v, (bool, np.bool_)) else v) for k, v in out.items()}


def bootstrap(policies: dict, y, amount, age_band, gender, n_rep: int = 1000, seed: int = 42,
              chunk: int = 20) -> dict:
    """Paired percentile 95% intervals over applications for each policy: lift over approving everyone, age and
    gender ratios among repayers. `policies` maps a name to (profit, approval probability, approve-all profit); every
    policy sees the same resamples."""
    y = np.asarray(y)
    rep = y == 0
    ga, na = _codes(age_band)
    gg, ng = _codes(gender)
    rng = np.random.default_rng(seed)
    n = len(y)
    acc = {k: {"lift": [], "age": [], "gender": []} for k in policies}

    def ratio(g, k, appr, idx):
        m = rep[idx] & (g[idx] >= 0)
        gi = g[idx][m]
        r = np.bincount(gi, appr[idx][m], k) / np.maximum(np.bincount(gi, minlength=k), 1)
        return r.min() / r.max()

    for start in range(0, n_rep, chunk):
        for _ in range(min(chunk, n_rep - start)):
            idx = rng.integers(0, n, n)
            for k, (profit, appr, base) in policies.items():
                acc[k]["lift"].append(profit[idx].sum() / base[idx].sum() - 1)
                acc[k]["age"].append(ratio(ga, len(na), appr, idx))
                acc[k]["gender"].append(ratio(gg, len(ng), appr, idx))
    q = lambda v: [float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))]  # noqa: E731
    return {k: {m: q(v) for m, v in d.items()} for k, d in acc.items()}


def paired_difference(a: tuple, b: tuple, y, n_rep: int = 1000, seed: int = 42, what: str = "profit",
                      age_band=None) -> list[float]:
    """95% interval of (a - b) for profit lift (a over b) or the age ratio among repayers, paired resamples."""
    y = np.asarray(y)
    rng = np.random.default_rng(seed)
    n = len(y)
    out = []
    if what == "age":
        g, names = _codes(age_band)
        rep = y == 0
    for _ in range(n_rep):
        idx = rng.integers(0, n, n)
        if what == "profit":
            out.append(a[0][idx].sum() / b[0][idx].sum() - 1)
        else:
            m = rep[idx] & (g[idx] >= 0)
            gi = g[idx][m]
            cnt = np.maximum(np.bincount(gi, minlength=len(names)), 1)
            ra = np.bincount(gi, a[1][idx][m], len(names)) / cnt
            rb = np.bincount(gi, b[1][idx][m], len(names)) / cnt
            out.append(ra.min() / ra.max() - rb.min() / rb.max())
    return [float(np.quantile(out, 0.025)), float(np.quantile(out, 0.975))]
