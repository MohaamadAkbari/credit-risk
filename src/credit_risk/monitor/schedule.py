"""When outcomes arrive (ADR 0014, D178): a stated assumption, not a measurement.

Home Credit's TARGET has no date. Phase 9 assumes the share of a cohort's eventual defaults that is visible a given
number of months after the loan, linear between the points below and 0 at month 0; a repayment is confirmed only at 12
months. A month is 4.33 simulated weeks. The central schedule gives the headline, the slow one the sensitivity (D195).
"""
from __future__ import annotations

import numpy as np

MONTH_WEEKS = 4.33
MONTHS = (0.0, 1.0, 2.0, 3.0, 6.0, 12.0)
SCHEDULES = {"central": (0.0, 0.30, 0.55, 0.70, 0.90, 1.00),
             "slow": (0.0, 0.10, 0.25, 0.40, 0.70, 1.00)}
HORIZON_WEEKS = MONTHS[-1] * MONTH_WEEKS          # a repayment is confirmed this many weeks after the loan


def _shares(name: str) -> np.ndarray:
    if name not in SCHEDULES:
        raise ValueError(f"unknown schedule {name!r}: one of {sorted(SCHEDULES)}")
    return np.asarray(SCHEDULES[name])


def share_visible(age_weeks, name: str = "central") -> np.ndarray:
    """Share of eventual defaults visible `age_weeks` after the loan (0 before it, 1 from 12 months on)."""
    m = np.asarray(age_weeks, dtype="float64") / MONTH_WEEKS
    return np.interp(m, MONTHS, _shares(name), left=0.0, right=1.0)


def arrival_weeks(u, name: str = "central") -> np.ndarray:
    """Weeks from the loan until a default becomes visible, for uniform draws u in (0, 1]: the inverse of
    `share_visible`, so P(arrival <= a) = share_visible(a)."""
    return np.interp(np.asarray(u, dtype="float64"), _shares(name), MONTHS) * MONTH_WEEKS
