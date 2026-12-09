"""Small statistics the monitors share (ADR 0014, D181). Pure functions.

    psi            population stability index of two proportion vectors, empty bins floored at 1e-4
    poisson_bounds exact two-sided interval of a Poisson mean from an observed count (chi-square form)
    auc            ROC-AUC by ranks (ties averaged); NaN without both classes
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FLOOR = 1e-4


def psi(p, q, floor: float = FLOOR) -> float:
    """sum((p - q) * ln(p / q)) over bins, each proportion floored at `floor` (an empty bin would be infinite)."""
    p = np.maximum(np.asarray(p, dtype="float64"), floor)
    q = np.maximum(np.asarray(q, dtype="float64"), floor)
    if p.shape != q.shape:
        raise ValueError(f"psi: {p.shape} bins against {q.shape}")
    return float(np.sum((p - q) * np.log(p / q)))


def poisson_bounds(observed: float, conf: float = 0.95) -> tuple[float, float]:
    """Exact (Garwood) interval for a Poisson mean given an observed count."""
    from scipy.stats import chi2
    a = (1 - conf) / 2
    o = float(observed)
    lo = 0.0 if o <= 0 else float(chi2.ppf(a, 2 * o) / 2)
    hi = float(chi2.ppf(1 - a, 2 * (o + 1)) / 2)
    return lo, hi


def poisson_bounds_array(observed, conf: float = 0.95) -> tuple[np.ndarray, np.ndarray]:
    """`poisson_bounds` for an array of counts at once."""
    from scipy.stats import chi2
    a = (1 - conf) / 2
    o = np.asarray(observed, dtype="float64")
    with np.errstate(invalid="ignore"):
        lo = np.where(o > 0, chi2.ppf(a, 2 * np.maximum(o, 1e-300)) / 2, 0.0)
    return lo, chi2.ppf(1 - a, 2 * (o + 1)) / 2


def auc(score, y) -> float:
    s = pd.Series(np.asarray(score, dtype="float64"))
    y = np.asarray(y, dtype="int64")
    n1, n0 = int(y.sum()), int(len(y) - y.sum())
    if n1 == 0 or n0 == 0:
        return float("nan")
    ranks = s.rank(method="average").to_numpy()
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))
