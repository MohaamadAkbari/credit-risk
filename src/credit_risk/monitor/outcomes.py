"""Simulated outcomes (ADR 0014, D177, D178, D185). The service never sees them; it has no place for them.

A file is **granted** when the service approved it, or when it went to review and the reviewer approved it. A file the
reviewer declined never gets an outcome (D183). For each granted file the eventual outcome (`target`, given by the
scenario: TARGET, or TARGET changed by S4) becomes visible on the D178 schedule: a default at its cohort's week plus a
delay drawn from the schedule's inverse distribution; a repayment at the cohort's week plus 12 months.

The draws are seeded by (seed, scenario, schedule) and assigned in a fixed order of the decisions (week, request id,
applicant, decision id), so both forms of a log give the same outcomes.
"""
from __future__ import annotations

import zlib

import numpy as np
import pandas as pd

from credit_risk.monitor import schedule as sch


def granted(decisions: pd.DataFrame, reviews: pd.DataFrame) -> pd.Series:
    """True for files approved by the service or by their reviewer."""
    rv = reviews["outcome"].reindex(decisions.index)
    return (decisions["decision"] == "approve") | ((decisions["decision"] == "review") & (rv == "approve"))


def simulate(decisions: pd.DataFrame, week: pd.Series, target: pd.Series, reviews: pd.DataFrame,
             schedule: str = "central", seed: int = 42, scenario: str = "") -> pd.DataFrame:
    """Per decision: cohort, granted, default (granted files only), arrival_week (defaults), confirmed_week
    (repayments). `target` is indexed like `decisions` (0/1)."""
    order = pd.DataFrame({"week": week, "request_id": decisions["request_id"].astype(str),
                          "applicant_id": decisions["applicant_id"]}, index=decisions.index)
    order = order.assign(_id=order.index).sort_values(["week", "request_id", "applicant_id", "_id"])
    rng = np.random.default_rng([seed, zlib.crc32(scenario.encode()), list(sch.SCHEDULES).index(schedule)])
    u = pd.Series(1.0 - rng.random(len(order)), index=order.index).reindex(decisions.index)    # in (0, 1]
    g = granted(decisions, reviews)
    y = target.reindex(decisions.index)
    if y.isna().any():
        raise ValueError(f"{int(y.isna().sum())} decision(s) without a target")
    cohort = week.reindex(decisions.index).astype("float64")
    is_def = g & (y == 1)
    return pd.DataFrame({
        "cohort": cohort,
        "granted": g,
        "default": y.where(g).astype("float64"),
        "arrival_week": (cohort + sch.arrival_weeks(u, schedule)).where(is_def),
        "confirmed_week": (cohort + sch.HORIZON_WEEKS).where(g & (y == 0)),
    }, index=decisions.index)
