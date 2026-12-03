"""Expected profit of a decision policy, the project's primary metric (D17, ADR 0001, ADR 0003).

For each application the lender approves:
    repaid    + margin x amount
    default   - LGD x amount            (exposure = full principal, a conservative simplification, ADR 0002)
A declined application earns nothing. Profit is reported per 1,000 of principal applied for (amount-weighted, the
primary measure, D54), per 1,000 applications (unit-weighted), and amount-weighted with a margin that grows with the
loan term (sensitivity experiment E6). Margin and LGD come from configs/economics.yaml; with a flat margin the
break-even probability of default is margin / (margin + LGD), the same for every loan (D10).

Lift compares two policies on the same applications: profit(policy) / profit(reference) - 1. Its confidence interval
comes from a paired bootstrap over applications: every resample scores both policies on the same rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml

ECONOMICS = Path("configs/economics.yaml")


@dataclass(frozen=True)
class Economics:
    margin: float
    lgd: float

    @property
    def break_even(self) -> float:
        return self.margin / (self.margin + self.lgd)

    @classmethod
    def load(cls, path: Path = ECONOMICS) -> "Economics":
        cfg = yaml.safe_load(Path(path).read_text())
        return cls(margin=float(cfg["margin_on_repaid_loan"]["value"]), lgd=float(cfg["loss_given_default"]["value"]))


def term_margin(term_months: np.ndarray, margin: float) -> np.ndarray:
    """Lifetime margin of an equal-instalment loan, E6 (ADR 0003): annual margin x years x (n + 1) / 2n.
    Loans without a term (no annuity recorded) keep the flat margin."""
    n = np.asarray(term_months, dtype="float64")
    m = margin * (n / 12) * (n + 1) / (2 * n)
    return np.where(np.isfinite(m) & (n > 0), m, margin)


def contributions(approve: np.ndarray, y: np.ndarray, weight: np.ndarray, margin: float | np.ndarray,
                  lgd: float) -> np.ndarray:
    """Profit of each application under a policy, before dividing by the total weight."""
    approve, y = np.asarray(approve, dtype="float64"), np.asarray(y, dtype="float64")
    return np.asarray(weight, dtype="float64") * approve * ((1 - y) * margin - y * lgd)


def profit_per_1000(approve: np.ndarray, y: np.ndarray, weight: np.ndarray, margin: float | np.ndarray,
                    lgd: float) -> float:
    """1,000 x total profit / total weight (weight 1 per loan: per 1,000 applications; the amount: per 1,000 of
    principal applied for)."""
    w = np.asarray(weight, dtype="float64")
    return float(1000 * contributions(approve, y, w, margin, lgd).sum() / w.sum())


def paired_bootstrap_lift(contrib: dict[str, np.ndarray], pairs: list[tuple[str, str]], n_rep: int = 1000,
                          seed: int = 42, chunk: int = 50) -> dict[tuple[str, str], tuple[float, float, float]]:
    """For each (policy, reference) pair: lift = sum(policy) / sum(reference) - 1, with a 95% percentile interval
    from n_rep paired resamples of the applications. Returns {pair: (lift, low, high)}."""
    names = sorted({n for p in pairs for n in p})
    m = np.vstack([contrib[n] for n in names])                       # policies x applications
    idx = {n: i for i, n in enumerate(names)}
    rng = np.random.default_rng(seed)
    n = m.shape[1]
    sums = []
    for start in range(0, n_rep, chunk):
        draw = rng.integers(0, n, size=(min(chunk, n_rep - start), n))
        sums.append(m[:, draw].sum(axis=2).T)                          # reps x policies
    s = np.vstack(sums)
    out = {}
    for a, b in pairs:
        point = m[idx[a]].sum() / m[idx[b]].sum() - 1
        lift = s[:, idx[a]] / s[:, idx[b]] - 1
        out[(a, b)] = (float(point), float(np.quantile(lift, 0.025)), float(np.quantile(lift, 0.975)))
    return out
