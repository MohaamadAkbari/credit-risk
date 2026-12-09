"""The monitors that wait for outcomes, M7-M9, as statistics (ADR 0014, D181, D183, D193, D201; step 3).

They read the log and a simulated outcome table (`credit_risk.monitor.outcomes`), at evaluation weeks, using only
what would be visible by then on the assumed schedule (D178).

    M7  performance   auto-approved files: observed defaults to date over expected (sum of PD x share visible), with
                      the exact Poisson bounds, pooled and per cohort, overall and by segment (income type, age band,
                      gender, thin file, contract type); AUC on cohorts at the horizon. Reviewed files are M8's: their
                      outcomes depend on the reviewer
    M8  reviewers     per review route, the catch rate at the cutoff and the false-decline rate (D183, D193):
                          e_hat = (c sum PD v - granted defaults seen) / (c sum PD s v)
                          f_hat = (reviewer declines - e_hat c sum PD s) / (N - c sum PD)
                      s = the policy's own risk scaling (`PolicyEconomics.catch` with catch rate 1, D123), v = share
                      visible, c = the route's calibration factor; `catch_interval` takes draws of c (D201)
    M9  business KPI  matured cohorts: realised profit per 1,000 of principal applied for (`evaluate.profit`, review
                      cost on every reviewed file) against the expected profit at scoring (`policy.metrics`, the
                      planning economics). Reported only (D181)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from credit_risk.evaluate import profit as ep
from credit_risk.monitor import log as mlog
from credit_risk.monitor import schedule as sch
from credit_risk.monitor.stats import auc, poisson_bounds
from credit_risk.policy import metrics as pm
from credit_risk.policy.rules import APPROVE, DECLINE, REVIEW, PolicyEconomics

COLUMNS = ["eval_week", "cohort", "monitor", "statistic", "key", "value"]
SEGMENTS = {"income_type": "NAME_INCOME_TYPE", "contract_type": "NAME_CONTRACT_TYPE"}
CODES = {"approve": APPROVE, "review": REVIEW, "decline": DECLINE}


def policy_economics(policy: dict) -> PolicyEconomics:
    """The served policy's economics, built as the scorer builds them (`credit_risk.serve.scorer.Scorer`)."""
    ec = policy["economics"]
    return PolicyEconomics(margin=float(ec["margin"]), lgd=float(ec["lgd"]), review_cost=float(ec["review_cost"]),
                           catch_rate=float(ec["catch_rate"]), false_decline=float(policy["false_decline"]),
                           catch_model=policy["catch_model"])


def scaling(pd_, e: PolicyEconomics) -> np.ndarray:
    """s_i: each file's catch rate per unit of the catch rate at the cutoff, from the policy's own function."""
    return np.broadcast_to(np.asarray(e.with_(catch_rate=1.0).catch(pd_), dtype="float64"), np.shape(pd_)).copy()


def segments(L: mlog.Log) -> pd.DataFrame:
    """The M7 segments of each decision, from the logged inputs and the audit block."""
    d = L.decisions
    out = {k: L.features[c].astype(object).where(L.features[c].notna(), "(missing)") for k, c in SEGMENTS.items()}
    out["age_band"] = d["age_band"].astype(object).where(d["age_band"].notna(), "(missing)")
    out["gender"] = d["gender"].astype(object).where(d["gender"].notna(), "(missing)")
    out["thin_file"] = np.where(L.features["BUR_NO_RECORD"].to_numpy() == 1, "yes", "no")
    return pd.DataFrame(out, index=d.index)


# ------------------------------------------------------------------------------------------------------------ M8
def catch_estimate(pd_, s, visible, default_seen, declined, c: float = 1.0) -> dict:
    """ê and f̂ for one set of reviewed files with a known reviewer outcome (D183, D193)."""
    p, s, v = (np.asarray(x, dtype="float64") for x in (pd_, s, visible))
    seen = float(np.asarray(default_seen, dtype="float64").sum())
    dec = float(np.asarray(declined, dtype="float64").sum())
    denom = c * float((p * s * v).sum())
    e_hat = (c * float((p * v).sum()) - seen) / denom if denom > 0 else np.nan
    n_rep = len(p) - c * float(p.sum())
    f_hat = (dec - e_hat * c * float((p * s).sum())) / n_rep if n_rep > 0 else np.nan
    return {"files": len(p), "defaults_seen": seen, "reviewer_declines": dec, "e_hat": float(e_hat),
            "f_hat": float(f_hat)}


def catch_interval(files: pd.DataFrame, c_draws, seed: int = 0, conf: float = 0.95) -> tuple[float, float]:
    """Percentile interval of ê over replicates that resample the files and take one draw of c each (D201)."""
    rng = np.random.default_rng(seed)
    cols = ["pd", "s", "visible", "default_seen", "declined"]
    a = files[cols].to_numpy(dtype="float64")
    est = []
    for c in np.asarray(c_draws, dtype="float64"):
        x = a[rng.integers(0, len(a), len(a))]
        est.append(catch_estimate(*x.T, c=c)["e_hat"])
    q = (1 - conf) / 2
    return float(np.nanquantile(est, q)), float(np.nanquantile(est, 1 - q))


# ------------------------------------------------------------------------------------------------------------ M9
def profit_per_1000(decisions: pd.DataFrame, out: pd.DataFrame, e: PolicyEconomics) -> dict:
    """Realised and expected profit per 1,000 of principal applied for, for decisions whose outcomes are final."""
    amount = decisions["amount"].to_numpy(dtype="float64")
    reviewed = (decisions["decision"] == "review").to_numpy()
    y = out["default"].fillna(0).to_numpy(dtype="float64")
    realised = ep.contributions(out["granted"].to_numpy(), y, amount, e.margin, e.lgd) - e.review_cost * amount * reviewed
    code = decisions["decision"].map(CODES).to_numpy()
    p = decisions["pd"].to_numpy(dtype="float64")
    expected, _ = pm.contributions(code, p, amount, e, p=p)          # linear in y: the expectation at y = PD
    total = amount.sum()
    return {"realised": float(1000 * realised.sum() / total), "expected": float(1000 * expected.sum() / total)}


# ----------------------------------------------------------------------------------------------------------- all
def default_eval_weeks(cohorts: pd.Series, every: int = 4) -> list[int]:
    first, last = int(cohorts.min()), int(cohorts.max() + np.ceil(sch.HORIZON_WEEKS))
    return list(range(first + every, last + every, every))


def _oe(out: list, t, cohort, key, stat_prefix, o, ex) -> None:
    lo, hi = poisson_bounds(o)
    for stat, v in (("observed", o), ("expected", ex), ("oe", o / ex if ex > 0 else np.nan),
                    ("oe_lower", lo / ex if ex > 0 else np.nan), ("oe_upper", hi / ex if ex > 0 else np.nan)):
        out.append((int(t), cohort, "M7", f"{stat_prefix}{stat}", key, float(v)))


def performance(L: mlog.Log, week: pd.Series, outcomes: pd.DataFrame, policy: dict,
                eval_weeks: list[int] | None = None, assumed: str = "central",
                c: dict[str, float] | None = None) -> pd.DataFrame:
    """M7-M9 at each evaluation week. `outcomes` from `outcomes.simulate`; `assumed`: the schedule the monitor uses
    to compute what should be visible (the simulation may use another, to test the assumption); `c`: the calibration
    factor per review route (default 1)."""
    d = L.decisions
    wk = week.reindex(d.index).astype("float64")
    o = outcomes.reindex(d.index)
    e = policy_economics(policy)
    seg = segments(L)
    c = c or {}
    rv = L.reviews["outcome"].reindex(d.index)
    is_auto = (d["decision"] == "approve").to_numpy()
    is_rev = (d["decision"] == "review").to_numpy()
    s_all = scaling(d["pd"].to_numpy(), e)
    rows: list = []
    for t in eval_weeks or default_eval_weeks(wk):
        age = t - wk.to_numpy()
        scored = age >= 0
        vis = sch.share_visible(np.where(scored, age, 0), assumed) * scored
        seen = (o["arrival_week"].to_numpy() <= t) & scored
        # M7: auto-approved files
        a = is_auto & scored
        exp = d["pd"].to_numpy() * vis
        _oe(rows, t, "all", "all", "", float(seen[a].sum()), float(exp[a].sum()))
        for name in seg.columns:
            vals = seg[name].to_numpy()
            for lv in sorted(set(vals[a])):
                m = a & (vals == lv)
                _oe(rows, t, "all", f"{name}={lv}", "", float(seen[m].sum()), float(exp[m].sum()))
        for coh in np.unique(wk.to_numpy()[a]):
            m = a & (wk.to_numpy() == coh)
            _oe(rows, t, str(int(coh)), "all", "", float(seen[m].sum()), float(exp[m].sum()))
        mature = (age >= sch.HORIZON_WEEKS) & o["granted"].to_numpy()
        if mature.any():
            rows.append((int(t), "all", "M7", "auc", "granted_matured",
                         auc(d["pd"].to_numpy()[mature], o["default"].to_numpy()[mature])))
            rows.append((int(t), "all", "M7", "files", "granted_matured", float(mature.sum())))
        # M8: reviewed files with a reviewer outcome, per route
        for route in sorted(set(d["route"][is_rev & scored])):
            m = is_rev & scored & (d["route"] == route).to_numpy() & rv.notna().to_numpy()
            if not m.any():
                continue
            r = catch_estimate(d["pd"].to_numpy()[m], s_all[m], vis[m], (seen & o["granted"].to_numpy())[m],
                               (rv == "decline").to_numpy()[m], c.get(route, 1.0))
            for k, v in r.items():
                rows.append((int(t), "all", "M8", k, route, float(v)))
        # M9: matured cohorts, all decisions of those cohorts
        done = (age >= sch.HORIZON_WEEKS)
        if done.any():
            pr = profit_per_1000(d[done], o[done], e)
            for k, v in pr.items():
                rows.append((int(t), "all", "M9", f"profit_per_1000_{k}", "matured", v))
            rows.append((int(t), "all", "M9", "profit_per_1000_gap", "matured", pr["realised"] - pr["expected"]))
    return pd.DataFrame(rows, columns=COLUMNS)
