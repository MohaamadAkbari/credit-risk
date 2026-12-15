"""The monitors that wait for outcomes, M7-M9, as statistics (ADR 0014, D181, D183, D193, D201, D205; steps 3-4).

They read the log and an outcome table, simulated (`credit_risk.monitor.outcomes`) or from the outcome feed
(`credit_risk.monitor.feed`, ADR 0015 D282), at evaluation weeks, using only what would be visible by then on the
assumed schedule (D178). A granted file whose outcome the feed has not sent (default NaN) is left out of the matured
readings (M7's AUC, M9) and counted as `granted_matured_no_outcome` (D299); a simulated table never has one.

    M7  performance   auto-approved files (D205): observed defaults to date over expected (sum of PD x share
                      visible), with the exact Poisson bounds, pooled and per cohort, overall and by segment (income
                      type, age band, gender, thin file, contract type); AUC on cohorts at the horizon. `m7_arrays` is
                      the one implementation, shared with the null distributions (`nulls`)
    M8  reviewers     per review route, the catch rate at the cutoff and the false-decline rate (D183, D193):
                          e_hat = (c sum PD v - granted defaults seen) / (c sum PD s v)
                          f_hat = (reviewer declines - e_hat c sum PD s) / (N - c sum PD)
                      s = the policy's own risk scaling (`PolicyEconomics.catch` with catch rate 1, D123), v = share
                      visible, c = the route's calibration factor; with draws of c, percentile intervals over
                      replicates that resample the files and take one draw each (D201). With `m8_matured_only`
                      (D233, thresholds v2), only reviewed files of cohorts past the outcome horizon count; an
                      evaluation without any reports `matured_files` 0 ("not matured") and nothing else, so M8 cannot
                      alert on it. v1 (the record) reads every scored cohort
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
from credit_risk.monitor.stats import auc, poisson_bounds_array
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


def segment_codes(seg: pd.DataFrame) -> list[tuple[str, np.ndarray, list[str]]]:
    """[(name, integer codes, levels)] with "all" first: the column keys of `m7_arrays`."""
    out = [("all", np.zeros(len(seg), dtype="int64"), ["all"])]
    for name in seg.columns:
        levels = sorted(set(seg[name].astype(str)))
        out.append((name, pd.Categorical(seg[name].astype(str), categories=levels).codes.astype("int64"), levels))
    return out


# ------------------------------------------------------------------------------------------------------------ M7
def m7_keys(segs) -> list[str]:
    return [("all" if name == "all" else f"{name}={lv}") for name, _, levels in segs for lv in levels]


def m7_arrays(cohort, auto, pd_, arrival, segs, eval_weeks, assumed: str = "central"):
    """Observed (Ob) and expected (E) defaults to date among auto-approved files, at each evaluation week (rows) and
    for each segment level (columns, "all" first). `arrival`: the week a default becomes visible (NaN otherwise)."""
    cohort = np.asarray(cohort, dtype="float64")
    a = np.asarray(auto, dtype=bool)
    p = np.asarray(pd_, dtype="float64")
    arr = np.asarray(arrival, dtype="float64")
    offs = np.cumsum([0] + [len(levels) for _, _, levels in segs])
    Ob = np.zeros((len(eval_weeks), offs[-1]))
    E = np.zeros_like(Ob)
    for i, t in enumerate(eval_weeks):
        age = t - cohort
        scored = a & (age >= 0)
        vis = sch.share_visible(np.where(age >= 0, age, 0), assumed)
        seen = ((arr <= t) & scored).astype("float64")
        pv = p * vis
        for (_, codes, levels), o in zip(segs, offs[:-1], strict=True):
            Ob[i, o:o + len(levels)] = np.bincount(codes[scored], weights=seen[scored], minlength=len(levels))
            E[i, o:o + len(levels)] = np.bincount(codes[scored], weights=pv[scored], minlength=len(levels))
    return m7_keys(segs), Ob, E


def oe_stats(Ob, E) -> dict[str, np.ndarray]:
    lo, hi = poisson_bounds_array(Ob)
    ok = E > 0
    safe = np.where(ok, E, 1.0)
    return {"observed": Ob, "expected": E, "oe": np.where(ok, Ob / safe, np.nan),
            "oe_lower": np.where(ok, lo / safe, np.nan), "oe_upper": np.where(ok, hi / safe, np.nan)}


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


def catch_interval(files: pd.DataFrame, c_draws, seed: int = 0, conf: float = 0.95) -> dict[str, float]:
    """Percentile intervals of ê and f̂ over replicates that resample the files and take one draw of c each (D201)."""
    rng = np.random.default_rng(seed)
    a = files[["pd", "s", "visible", "default_seen", "declined"]].to_numpy(dtype="float64")
    est = np.array([[r["e_hat"], r["f_hat"]] for r in
                    (catch_estimate(*a[rng.integers(0, len(a), len(a))].T, c=c)
                     for c in np.asarray(c_draws, dtype="float64"))])
    q = (1 - conf) / 2
    return {"e_lower": float(np.nanquantile(est[:, 0], q)), "e_upper": float(np.nanquantile(est[:, 0], 1 - q)),
            "f_lower": float(np.nanquantile(est[:, 1], q)), "f_upper": float(np.nanquantile(est[:, 1], 1 - q))}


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
def default_eval_weeks(cohorts, every: int = 4) -> list[int]:
    c = np.asarray(cohorts, dtype="float64")
    first, last = int(np.nanmin(c)), int(np.nanmax(c) + np.ceil(sch.HORIZON_WEEKS))
    return list(range(first + every, last + every, every))


def performance(L: mlog.Log, week: pd.Series, outcomes: pd.DataFrame, policy: dict,
                eval_weeks: list[int] | None = None, assumed: str = "central",
                c: dict[str, float] | None = None, c_draws: dict[str, list] | None = None,
                seed: int = 0, m8_matured_only: bool = False) -> pd.DataFrame:
    """M7-M9 at each evaluation week. `outcomes` from `outcomes.simulate`; `assumed`: the schedule the monitor uses
    to compute what should be visible (the simulation may use another, to test the assumption); `c`: the calibration
    factor per review route (default 1); `c_draws`: draws of c per route, for M8's intervals (D201);
    `m8_matured_only`: M8 on cohorts past the horizon only (D233)."""
    d = L.decisions
    wk = week.reindex(d.index).to_numpy(dtype="float64")
    o = outcomes.reindex(d.index)
    e = policy_economics(policy)
    segs = segment_codes(segments(L))
    c, c_draws = c or {}, c_draws or {}
    rv = L.reviews["outcome"].reindex(d.index)
    p = d["pd"].to_numpy(dtype="float64")
    is_auto = (d["decision"] == "approve").to_numpy()
    is_rev = (d["decision"] == "review").to_numpy()
    s_all = scaling(p, e)
    arrival = o["arrival_week"].to_numpy(dtype="float64")
    granted = o["granted"].to_numpy(dtype=bool)
    unknown = granted & o["default"].isna().to_numpy()      # a granted file with no outcome yet (feed only, D299)
    evals = eval_weeks or default_eval_weeks(wk)
    keys, Ob, E = m7_arrays(wk, is_auto, p, arrival, segs, evals, assumed)
    st = oe_stats(Ob, E)
    rows: list = []
    for i, t in enumerate(evals):
        for j, k in enumerate(keys):
            if E[i, j] > 0 or Ob[i, j] > 0:
                for stat in ("observed", "expected", "oe", "oe_lower", "oe_upper"):
                    rows.append((int(t), "all", "M7", stat, k, float(st[stat][i, j])))
        age = t - wk
        scored = age >= 0
        vis = sch.share_visible(np.where(scored, age, 0), assumed) * scored
        seen = (arrival <= t) & scored
        for coh in np.unique(wk[is_auto & scored]):
            m = is_auto & (wk == coh)
            one = [("all", np.zeros(int(m.sum()), dtype="int64"), ["all"])]
            _, Oc, Ec = m7_arrays(wk[m], np.ones(int(m.sum()), bool), p[m], arrival[m], one, [t], assumed)
            for stat, v in oe_stats(Oc, Ec).items():
                rows.append((int(t), str(int(coh)), "M7", stat, "all", float(v[0, 0])))
        mature = (age >= sch.HORIZON_WEEKS) & granted & ~unknown
        if ((age >= sch.HORIZON_WEEKS) & unknown).any():
            rows.append((int(t), "all", "M7", "files", "granted_matured_no_outcome",
                         float(((age >= sch.HORIZON_WEEKS) & unknown).sum())))
        if mature.any():
            rows.append((int(t), "all", "M7", "auc", "granted_matured", auc(p[mature], o["default"].to_numpy()[mature])))
            rows.append((int(t), "all", "M7", "files", "granted_matured", float(mature.sum())))
        for route in sorted(set(d["route"][is_rev & scored])):
            m = is_rev & scored & (d["route"] == route).to_numpy() & rv.notna().to_numpy()
            if m8_matured_only:
                m &= age >= sch.HORIZON_WEEKS
                rows.append((int(t), "all", "M8", "matured_files", route, float(m.sum())))
            if not m.any():
                continue
            files = pd.DataFrame({"pd": p[m], "s": s_all[m], "visible": vis[m], "default_seen": (seen & granted)[m],
                                  "declined": (rv == "decline").to_numpy()[m]})
            r = catch_estimate(*files.to_numpy(dtype="float64").T, c=c.get(route, 1.0))
            if route in c_draws:
                r |= catch_interval(files, c_draws[route], seed=seed)
            for k, v in r.items():
                rows.append((int(t), "all", "M8", k, route, float(v)))
        done = (age >= sch.HORIZON_WEEKS) & ~unknown       # M9 counts only files whose outcome is known
        if done.any():
            pr = profit_per_1000(d[done], o[done], e)
            for k, v in pr.items():
                rows.append((int(t), "all", "M9", f"profit_per_1000_{k}", "matured", v))
            rows.append((int(t), "all", "M9", "profit_per_1000_gap", "matured", pr["realised"] - pr["expected"]))
    return pd.DataFrame(rows, columns=COLUMNS)
