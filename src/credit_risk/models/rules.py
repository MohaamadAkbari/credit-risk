"""One-rule policy (D03 c): approve when an external score is at or above a threshold chosen on the training fold."""
from __future__ import annotations

import numpy as np
import pandas as pd

from credit_risk.evaluate.profit import profit_per_1000


class ScoreRule:
    def __init__(self, feature: str, grid_quantiles: tuple[float, float, float], missing: str = "approve"):
        self.feature, self.grid, self.missing = feature, grid_quantiles, missing

    def fit(self, X: pd.DataFrame, y: pd.Series, amount: pd.Series, margin: float, lgd: float) -> "ScoreRule":
        """Threshold that maximises amount-weighted profit on the training fold."""
        s = X[self.feature]
        lo, hi, step = self.grid
        cands = np.unique(np.quantile(s.dropna(), np.arange(lo, hi + step / 2, step)))
        prof = [profit_per_1000(self._approve(s, t), y, amount, margin, lgd) for t in cands]
        self.threshold = float(cands[int(np.argmax(prof))])
        self.train_profit = float(max(prof))
        return self

    def _approve(self, s: pd.Series, t: float) -> np.ndarray:
        ok = (s >= t).to_numpy()
        return np.where(s.isna().to_numpy(), self.missing == "approve", ok).astype(float)

    def approve(self, X: pd.DataFrame) -> np.ndarray:
        return self._approve(X[self.feature], self.threshold)
