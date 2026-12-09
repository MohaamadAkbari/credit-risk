"""Decision rules of the three-way policy (ADR 0012, D113, D114). Pure functions on arrays.

A policy has a base cutoff (approve when the predicted PD is below it, decline otherwise; per loan under E6) and a
review band. A reviewed file is worth, per unit of principal (D113, with e the reviewer catch rate, f the share of good
applicants a reviewer wrongly declines, c the review cost):

    EV(approve) = (1 - p) m - p L        EV(review) = (1 - p)(1 - f) m - p (1 - e) L - c        EV(decline) = 0

The catch rate e is flat (D113) or risk-scaled (D123, E3b): e(p) = e x min(1, p / break-even), so reviewers catch as
assumed at the cutoff and proportionally less in files the model rates safer.

The band holds the files with the largest expected money gain over the decision they would otherwise get,
amount x [EV(review) - EV(base)], up to the capacity (a share of applications); files with no positive gain are never
reviewed. Files forced to review (D116: declines that rest on missing bureau history) take capacity first.

The conformal zone (E4) is split conformal prediction with one threshold per class: "default" is in an applicant's
set when p >= lo, "repaid" when p <= hi. {repaid} -> approve, {default} -> decline, both or neither -> review.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import yaml

APPROVE, REVIEW, DECLINE = 0, 1, 2
ECONOMICS = Path("configs/economics.yaml")


@dataclass(frozen=True)
class PolicyEconomics:
    margin: float
    lgd: float
    review_cost: float
    catch_rate: float
    false_decline: float = 0.0
    catch_model: str = "flat"       # "flat" (D113) or "risk_scaled" (D123)

    @property
    def break_even(self) -> float:
        return self.margin / (self.margin + self.lgd)

    def with_(self, **kw) -> "PolicyEconomics":
        return replace(self, **kw)

    def catch(self, p=None):
        """The catch rate per file: a number (flat) or an array e x min(1, p / break-even) (risk-scaled, D123)."""
        if self.catch_model == "flat":
            return self.catch_rate
        if self.catch_model != "risk_scaled":
            raise ValueError(f"unknown catch model {self.catch_model!r}")
        if p is None:
            raise ValueError("a risk-scaled catch rate needs the predicted PD of each file")
        return self.catch_rate * np.minimum(1.0, np.asarray(p, dtype="float64") / self.break_even)

    @classmethod
    def load(cls, path: Path = ECONOMICS, false_decline: float = 0.0, catch_model: str = "flat") -> "PolicyEconomics":
        c = yaml.safe_load(Path(path).read_text())
        return cls(margin=float(c["margin_on_repaid_loan"]["value"]), lgd=float(c["loss_given_default"]["value"]),
                   review_cost=float(c["manual_review_cost"]["value"]),
                   catch_rate=float(c["reviewer_catch_rate"]["value"]), false_decline=float(false_decline),
                   catch_model=catch_model)


def ev_approve(p, margin, lgd: float) -> np.ndarray:
    p = np.asarray(p, dtype="float64")
    return (1 - p) * margin - p * lgd


def ev_review(p, margin, e: PolicyEconomics) -> np.ndarray:
    p = np.asarray(p, dtype="float64")
    return (1 - p) * (1 - e.false_decline) * margin - p * (1 - e.catch(p)) * e.lgd - e.review_cost


def base_approve(p, cutoff) -> np.ndarray:
    """Two-way decision: approve below the cutoff (a number, or one cutoff per loan for E6)."""
    return np.asarray(p, dtype="float64") < np.asarray(cutoff, dtype="float64")


def review_gain(p, approve, margin, e: PolicyEconomics) -> np.ndarray:
    """Expected gain per unit of principal of reviewing a file instead of its base decision."""
    return ev_review(p, margin, e) - np.where(approve, ev_approve(p, margin, e.lgd), 0.0)


def n_files(capacity: float, n: int) -> int:
    return int(math.floor(capacity * n + 1e-9))


def select_band(gain_money: np.ndarray, capacity: float, forced: np.ndarray | None = None) -> tuple[np.ndarray, float]:
    """The review band at a capacity: forced files first (largest gain first if they alone exceed it), then the files
    with the largest positive expected money gain. Returns (mask, threshold): the threshold is the smallest gain taken
    among the non-forced files (inf if none), so that `apply_band` reproduces the band on other data."""
    g = np.asarray(gain_money, dtype="float64")
    n = n_files(capacity, len(g))
    band = np.zeros(len(g), bool)
    f = np.zeros(len(g), bool) if forced is None else np.asarray(forced, bool)
    fi = np.flatnonzero(f)
    if len(fi) > n:
        fi = fi[np.argsort(-g[fi], kind="stable")[:n]]
    band[fi] = True
    room = n - len(fi)
    cand = np.flatnonzero(~f & (g > 0))
    take = cand[np.argsort(-g[cand], kind="stable")[:max(room, 0)]]
    band[take] = True
    return band, (float(g[take].min()) if len(take) else math.inf)


def apply_band(gain_money: np.ndarray, threshold: float, forced: np.ndarray | None = None) -> np.ndarray:
    """A frozen band on new data: files whose expected money gain reaches the threshold, plus every forced file."""
    g = np.asarray(gain_money, dtype="float64")
    band = (g > 0) & (g >= threshold)
    return band if forced is None else band | np.asarray(forced, bool)


def codes(approve: np.ndarray, band: np.ndarray) -> np.ndarray:
    out = np.where(np.asarray(approve, bool), APPROVE, DECLINE)
    out[np.asarray(band, bool)] = REVIEW
    return out


# ------------------------------------------------------------------------------------------------- conformal (E4)
def _upper_quantile(v: np.ndarray, alpha: float) -> float:
    """Split-conformal quantile: the ceil((n + 1)(1 - alpha))-th smallest value (inf when that exceeds n)."""
    v = np.sort(np.asarray(v, dtype="float64"))
    k = math.ceil((len(v) + 1) * (1 - alpha))
    return math.inf if k > len(v) else float(v[k - 1])


def conformal_thresholds(p, y, alpha: float) -> tuple[float, float]:
    """Mondrian split conformal at miscoverage alpha per class. Nonconformity: 1 - p for defaulters, p for repayers.
    Returns (lo, hi): "default" is in the set when p >= lo, "repaid" when p <= hi."""
    p, y = np.asarray(p, dtype="float64"), np.asarray(y)
    lo = 1 - _upper_quantile(1 - p[y == 1], alpha)
    hi = _upper_quantile(p[y == 0], alpha)
    return float(lo), float(hi)


def conformal_codes(p, lo: float, hi: float) -> np.ndarray:
    p = np.asarray(p, dtype="float64")
    has_default, has_repaid = p >= lo, p <= hi
    out = np.full(len(p), REVIEW)
    out[has_repaid & ~has_default] = APPROVE
    out[has_default & ~has_repaid] = DECLINE
    return out


def conformal_for_capacity(p, y, capacity: float, tol: float = 1e-4) -> dict:
    """The alpha whose "both labels" zone holds `capacity` of the applicants, by bisection. The zone shrinks as alpha
    grows until the two class thresholds meet; below that point no applicant gets an empty set."""
    p = np.asarray(p, dtype="float64")

    def share(a):                       # the "both labels" zone only: it shrinks steadily as alpha grows
        lo, hi = conformal_thresholds(p, y, a)
        return float(np.mean((p >= lo) & (p <= hi))), lo, hi

    a_lo, a_hi = 1e-4, 0.5
    for _ in range(60):
        mid = (a_lo + a_hi) / 2
        s, _, _ = share(mid)
        if abs(s - capacity) < tol:
            break
        a_lo, a_hi = (mid, a_hi) if s > capacity else (a_lo, mid)
    s, lo, hi = share(mid)
    return {"alpha": mid, "lo": lo, "hi": hi, "review_share": s}
