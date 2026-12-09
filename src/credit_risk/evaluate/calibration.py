"""Calibration check and, only when needed, correction (ADR 0009, D93).

The profit rule approves below a break-even probability (D10), so the predicted probabilities must be probabilities.
D93 measures calibration on the training fold's out-of-fold predictions (the 5-fold CV) and reports it on the
validation fold too, overall and by thin file, age band and product. A candidate is corrected only if its OUT-OF-FOLD
decile error exceeds `max_decile_error` or its mean prediction is off by more than `max_mean_error`. A correction is
Platt scaling (logistic on the log-odds) or isotonic regression, whichever has the lower cross-fitted log-loss on the
out-of-fold predictions; it is fitted on out-of-fold training predictions, never on validation.

    summary        -> mean predicted vs observed, decile error, the decile table
    by_group       -> the same per level of a grouping column (thin file, age band, product, ...)
    needs_correction -> D93's test on the out-of-fold summary
    Calibrator     -> Platt or isotonic, fitted on out-of-fold predictions
    choose_calibrator -> the method with the lower cross-fitted log-loss over the CV folds
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

EPS = 1e-6


def logloss(y, p) -> float:
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def decile_table(p, y, n_bins: int = 10) -> pd.DataFrame:
    """Applicants in `n_bins` equal-count bins of predicted risk: mean predicted, observed default rate, count."""
    p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=float)
    d = pd.qcut(p, n_bins, labels=False, duplicates="drop")
    return pd.DataFrame({"pred": p, "obs": y, "d": d}).groupby("d").agg(
        pred=("pred", "mean"), obs=("obs", "mean"), n=("obs", "size"))


def summary(p, y) -> dict:
    """D93's two numbers (as Phase 5's `calibration`): the mean absolute gap over risk deciles, and the gap between the
    mean prediction and the observed default rate; both in probability units (0.005 = 0.5 points)."""
    p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=float)
    t = decile_table(p, y)
    return {"n": int(len(y)), "mean_pred": float(p.mean()), "mean_obs": float(y.mean()),
            "mean_error": float(p.mean() - y.mean()), "decile_error": float((t.pred - t.obs).abs().mean()),
            "logloss": logloss(y, p), "deciles": t.round(5).to_dict(orient="list")}


def by_group(p, y, groups) -> dict:
    """Mean predicted against observed for every level of `groups` (missing levels skipped)."""
    p, y, g = np.asarray(p, dtype=float), np.asarray(y, dtype=float), pd.Series(np.asarray(groups, dtype=object))
    out = {}
    for v in sorted({x for x in g.dropna().unique()}, key=str):
        m = (g == v).to_numpy()
        out[str(v)] = {"n": int(m.sum()), "mean_pred": float(p[m].mean()), "mean_obs": float(y[m].mean()),
                       "gap": float(p[m].mean() - y[m].mean())}
    return out


def needs_correction(oof_summary: dict, max_decile_error: float, max_mean_error: float) -> tuple[bool, list[str]]:
    """D93: correct only when the out-of-fold decile error or mean error exceeds its limit. Returns (needed, why)."""
    why = []
    if oof_summary["decile_error"] > max_decile_error:
        why.append(f"decile error {100 * oof_summary['decile_error']:.2f} points > {100 * max_decile_error:.2f}")
    if abs(oof_summary["mean_error"]) > max_mean_error:
        why.append(f"mean error {100 * oof_summary['mean_error']:+.2f} points, limit {100 * max_mean_error:.2f}")
    return bool(why), why


@dataclass
class Calibrator:
    """Maps a predicted probability of default to a corrected one. Fitted on out-of-fold training predictions."""
    method: str                       # "platt" or "isotonic"
    model: object = None

    def fit(self, p, y) -> "Calibrator":
        p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=int)
        if self.method == "platt":
            from sklearn.linear_model import LogisticRegression
            self.model = LogisticRegression(C=1e6, max_iter=1000).fit(_logit(p).reshape(-1, 1), y)
        elif self.method == "isotonic":
            from sklearn.isotonic import IsotonicRegression
            self.model = IsotonicRegression(y_min=EPS, y_max=1 - EPS, out_of_bounds="clip").fit(p, y)
        else:
            raise ValueError(f"method must be platt or isotonic, not {self.method!r}")
        return self

    def __call__(self, p) -> np.ndarray:
        p = np.asarray(p, dtype=float)
        if self.method == "platt":
            return self.model.predict_proba(_logit(p).reshape(-1, 1))[:, 1]
        return np.clip(self.model.predict(p), EPS, 1 - EPS)


def _logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def cross_fitted_logloss(method: str, oof, y, cv_fold) -> float:
    """Log-loss of a calibrator fitted on four CV folds' out-of-fold predictions and applied to the fifth, in turn."""
    oof, y, cv_fold = np.asarray(oof, dtype=float), np.asarray(y), np.asarray(cv_fold)
    out = np.empty_like(oof)
    for k in np.unique(cv_fold):
        m = cv_fold == k
        out[m] = Calibrator(method).fit(oof[~m], y[~m])(oof[m])
    return logloss(y, out)


def choose_calibrator(oof, y, cv_fold) -> tuple[Calibrator, dict]:
    """The method with the lower cross-fitted log-loss (D93), refitted on all out-of-fold predictions."""
    scores = {m: cross_fitted_logloss(m, oof, y, cv_fold) for m in ("platt", "isotonic")}
    best = min(scores, key=scores.get)
    return Calibrator(best).fit(oof, y), {"cross_fitted_logloss": scores, "uncorrected_logloss": logloss(y, oof),
                                          "chosen": best}
