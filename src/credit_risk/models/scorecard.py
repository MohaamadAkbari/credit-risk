"""Weight-of-evidence (WoE) logistic scorecard, the Phase 4 interpretable baseline (D03, ADR 0005).

Built on the training fold only, from the features chosen by the D62 rule:

1. Coarse bins per feature. Numeric features start from quantile bins and adjacent bins are merged until every bin
   holds at least 5% of the fold; features whose risk rises or falls steadily (D57) are also merged until their default
   rate moves one way. Categories are ordered by default rate and adjacent levels merged until each group holds 5%.
   Missing values keep their own bin (D39) unless it is too small to estimate. Applicants with no bureau record get a
   neutral bin (WoE 0) in the bureau features (D67).
2. WoE per bin: ln(share of goods / share of bads), smoothed by 0.5. Unseen categories score 0.
3. Logistic regression on the WoE values. A feature whose coefficient has the wrong sign (higher WoE must mean lower
   risk) or whose variance inflation factor is above 5 is removed, the one with the lowest IV first, and the model
   refitted. BUR_NO_RECORD is never removed (D67). Removed features are not replaced.
4. Points: 600 points at good:bad odds of 50:1, 20 points to double the odds; the intercept is spread evenly over
   the features, so an applicant's score is the sum of the points of their bins.
5. Reasons for a decline (D16): the points each feature loses against the MEDIAN training applicant's points for
   that feature (D75; the first version used each feature's best bin, which cited typical values such as having no
   degree), summed per reason group of configs/reason_codes.yaml. Only groups with a real loss are cited; hidden groups
   are never shown (D53), and missing or no-record bins of features with `missing_to` count for that group (D66). The
   four groups losing most points are the reasons.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

MISSING, NEUTRAL, OTHER = "MISSING", "NO_RECORD", "UNSEEN"


def _woe(good: np.ndarray, bad: np.ndarray, g_tot: float, b_tot: float) -> np.ndarray:
    return np.log(((good + 0.5) / (g_tot + 0.5)) / ((bad + 0.5) / (b_tot + 0.5)))


def _merge(groups: list, n: list, bad: list, i: int) -> None:
    """Merge group i with group i + 1 in place."""
    groups[i:i + 2] = [groups[i] + groups[i + 1]]
    n[i:i + 2] = [n[i] + n[i + 1]]
    bad[i:i + 2] = [bad[i] + bad[i + 1]]


def _coarsen(groups: list, n: list, bad: list, min_n: int, monotone: int) -> None:
    """Merge adjacent groups until each has at least min_n rows and, if monotone is +1 / -1, rates move one way."""
    while len(groups) > 1:
        rate = np.array(bad) / np.maximum(n, 1)
        if monotone:
            step = np.diff(rate) * monotone
            bad_steps = np.flatnonzero(step < 0)
            if len(bad_steps):
                _merge(groups, n, bad, int(bad_steps[0]))
                continue
        small = [i for i in range(len(groups)) if n[i] < min_n]
        if not small:
            return
        i = min(small, key=lambda k: n[k])
        if i == 0:
            j = 0
        elif i == len(groups) - 1:
            j = i - 1
        else:
            j = i - 1 if abs(rate[i] - rate[i - 1]) <= abs(rate[i] - rate[i + 1]) else i
        _merge(groups, n, bad, j)


@dataclass
class FeatureBins:
    name: str
    numeric: bool
    edges: np.ndarray = field(default_factory=lambda: np.array([]))   # numeric: upper edges between bins
    level_group: dict = field(default_factory=dict)                     # categorical: level -> group label
    labels: list = field(default_factory=list)
    woe: dict = field(default_factory=dict)                            # bin label -> WoE (MISSING, NO_RECORD included)
    n: dict = field(default_factory=dict)
    bad_rate: dict = field(default_factory=dict)
    iv: float = 0.0

    def label(self, x: pd.Series, neutral: pd.Series) -> pd.Series:
        miss = x.isna()
        if self.numeric:
            idx = np.searchsorted(self.edges, x.to_numpy(dtype="float64"), side="right")
            lab = pd.Series(np.asarray(self.labels, dtype=object)[np.minimum(idx, len(self.labels) - 1)], index=x.index)
        else:
            # astype(object) after map: when no level is known the map gives float64 NaN, and pandas 3 refuses to fill
            # a float column with a string
            lab = x.astype("object").map(self.level_group).astype("object").fillna(OTHER)
        lab = lab.where(~miss, MISSING)
        return lab.where(~neutral, NEUTRAL)

    def transform(self, x: pd.Series, neutral: pd.Series) -> pd.Series:
        return self.label(x, neutral).map(self.woe).fillna(0.0).astype("float64")


def fit_bins(name: str, x: pd.Series, y: pd.Series, neutral: pd.Series, cfg: dict, monotone: int = 0) -> FeatureBins:
    """Coarse bins and WoE of one feature on the training fold (step 1 and 2)."""
    min_n = int(np.ceil(cfg["min_bin_share"] * len(x)))
    keep = ~neutral
    xs, ys = x[keep], y[keep]
    miss = xs.isna()
    numeric = pd.api.types.is_numeric_dtype(x)
    fb = FeatureBins(name, numeric)
    if numeric:
        xp = xs[~miss].to_numpy(dtype="float64")
        yp = ys[~miss].to_numpy()
        edges = np.unique(np.quantile(xp, np.linspace(0, 1, cfg["start_bins"] + 1)[1:-1])) if len(xp) else np.array([])
        idx = np.searchsorted(edges, xp, side="right")
        groups = [[k] for k in range(len(edges) + 1)]
        n = [int((idx == k).sum()) for k in range(len(edges) + 1)]
        bad = [int(yp[idx == k].sum()) for k in range(len(edges) + 1)]
        nonempty = [k for k in range(len(groups)) if n[k] > 0]
        groups, n, bad = [groups[k] for k in nonempty], [n[k] for k in nonempty], [bad[k] for k in nonempty]
        _coarsen(groups, n, bad, min_n, monotone)
        fb.edges = np.array([edges[g[-1]] for g in groups[:-1]]) if len(edges) else np.array([])
        lows = [-np.inf, *fb.edges]
        highs = [*fb.edges, np.inf]
        fb.labels = [f"[{lo:.4g}, {hi:.4g})" for lo, hi in zip(lows, highs, strict=True)]
    else:
        v = xs[~miss].astype("object")
        t = pd.crosstab(v, ys[~miss]).reindex(columns=[0, 1], fill_value=0)
        t = t.assign(rate=t[1] / (t[0] + t[1])).sort_values("rate")
        groups = [[lvl] for lvl in t.index]
        n = list((t[0] + t[1]).astype(int))
        bad = list(t[1].astype(int))
        _coarsen(groups, n, bad, min_n, 0)
        fb.labels = [" / ".join(map(str, g)) for g in groups]
        fb.level_group = {lvl: lab for g, lab in zip(groups, fb.labels, strict=True) for lvl in g}
    g_tot, b_tot = float((ys == 0).sum()), float((ys == 1).sum())
    woe = _woe(np.array(n, dtype=float) - np.array(bad), np.array(bad, dtype=float), g_tot, b_tot) if groups else []
    fb.woe = dict(zip(fb.labels, map(float, woe), strict=True))
    fb.n = dict(zip(fb.labels, n, strict=True))
    fb.bad_rate = {lab: b / max(k, 1) for lab, b, k in zip(fb.labels, bad, n, strict=True)}
    n_miss, b_miss = int(miss.sum()), int(ys[miss].sum())
    if n_miss >= cfg["min_missing_share"] * len(x):
        fb.woe[MISSING] = float(_woe(np.array([n_miss - b_miss]), np.array([b_miss]), g_tot, b_tot)[0])
    else:
        fb.woe[MISSING] = 0.0
    fb.n[MISSING], fb.bad_rate[MISSING] = n_miss, (b_miss / n_miss if n_miss else np.nan)
    fb.woe[NEUTRAL], fb.n[NEUTRAL] = 0.0, int(neutral.sum())
    fb.bad_rate[NEUTRAL] = float(y[neutral].mean()) if neutral.any() else np.nan
    # IV over the estimated bins (neutral rows left out, as in D67)
    lab = fb.label(xs, pd.Series(False, index=xs.index))
    t = pd.crosstab(lab, ys).reindex(columns=[0, 1], fill_value=0)
    pg, pb = t[0] / g_tot, t[1] / b_tot
    fb.iv = float(((pg - pb) * t.index.map(fb.woe).to_numpy()).sum())
    return fb


def vif(W: pd.DataFrame) -> pd.Series:
    """Variance inflation factor of each column: the diagonal of the inverse correlation matrix."""
    c = np.corrcoef(W.to_numpy(dtype="float64"), rowvar=False)
    return pd.Series(np.diag(np.linalg.pinv(np.atleast_2d(c))), index=W.columns)


class NeutralRule:
    """Rows of a feature that go to the neutral no-record bin (D67). Reads the no-record flag from the rows it is
    given, so it works on any applicants, not only those it was built on."""

    def __init__(self, flag: str, always: set, if_missing: set):
        self.flag, self.always, self.if_missing = flag, set(always), set(if_missing)

    def __call__(self, X: pd.DataFrame, name: str) -> pd.Series:
        nr = X[self.flag].eq(1)
        if name in self.always:
            return nr
        if name in self.if_missing:
            return nr & X[name].isna()
        return pd.Series(False, index=X.index)


class Scorecard:
    def __init__(self, cfg: dict, monotone: dict[str, int] | None = None, never_remove: list[str] | None = None):
        self.cfg, self.monotone = cfg, monotone or {}
        self.never_remove = set(never_remove or cfg.get("never_remove", []))
        self.bins: dict[str, FeatureBins] = {}
        self.removed: list[tuple[str, str]] = []

    # neutral: callable (X, feature) -> boolean Series of rows that go to the neutral no-record bin
    def _woe_matrix(self, X: pd.DataFrame, feats: list[str], neutral) -> pd.DataFrame:
        return pd.DataFrame({f: self.bins[f].transform(X[f], neutral(X, f)) for f in feats}, index=X.index)

    def fit(self, X: pd.DataFrame, y: pd.Series, features: list[str], neutral) -> "Scorecard":
        self.neutral = neutral
        self.bins = {f: fit_bins(f, X[f], y, neutral(X, f), self.cfg, self.monotone.get(f, 0)) for f in features}
        W = self._woe_matrix(X, features, neutral)
        active = [f for f in features if W[f].nunique() > 1]
        self.removed += [(f, "one bin") for f in features if f not in active]   # no information: one WoE value
        while True:
            lr = LogisticRegression(C=np.inf, max_iter=5000).fit(W[active], y)    # no penalty (penalty=None is deprecated)
            coef = pd.Series(lr.coef_[0], index=active)
            wrong = [f for f in active if coef[f] > 0 and f not in self.never_remove]
            v = vif(W[active]) if len(active) > 1 else pd.Series(1.0, index=active)
            high = [f for f in active if v[f] > self.cfg["max_vif"] and f not in self.never_remove]
            pick = wrong or high
            if not pick:
                break
            f = min(pick, key=lambda k: self.bins[k].iv)
            self.removed.append((f, "wrong sign" if wrong else f"VIF {v[f]:.1f}"))
            active.remove(f)
        self.features, self.model, self.coef, self.vif = active, lr, coef, v
        self.intercept = float(lr.intercept_[0])
        p = self.cfg["points"]
        self.factor = p["pdo"] / np.log(2)
        self.offset = p["base_score"] - self.factor * np.log(p["base_odds"])
        self.reference_points = self.points(X).median()          # the median training applicant, per feature (D75)
        return self

    def woe(self, X: pd.DataFrame) -> pd.DataFrame:
        return self._woe_matrix(X, self.features, self.neutral)

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(self.woe(X))[:, 1]

    def _point(self, f: str, w):
        share = (self.offset - self.factor * self.intercept) / len(self.features)
        return -self.factor * self.coef[f] * w + share

    def points_table(self) -> pd.DataFrame:
        rows = []
        for f in self.features:
            b = self.bins[f]
            for lab in [*b.labels, MISSING, NEUTRAL]:
                if b.n.get(lab, 0) == 0 and lab != MISSING:
                    continue
                rows.append({"feature": f, "bin": lab, "train_rows": b.n.get(lab, 0), "default_rate": b.bad_rate.get(lab),
                             "woe": b.woe[lab], "points": self._point(f, b.woe[lab])})
        return pd.DataFrame(rows)

    def points(self, X: pd.DataFrame) -> pd.DataFrame:
        W = self.woe(X)
        return pd.DataFrame({f: self._point(f, W[f]) for f in self.features}, index=X.index)

    def labels(self, X: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame({f: self.bins[f].label(X[f], self.neutral(X, f)) for f in self.features}, index=X.index)

    def reasons(self, X: pd.DataFrame, groups: dict, shown: dict, missing_to: dict, k: int = 4,
                reference: str = "median") -> pd.DataFrame:
        """Per applicant: points lost per reason group against the reference applicant (the median training applicant,
        D75, or each feature's best bin), and the top k shown groups with a real loss."""
        pts, labs = self.points(X), self.labels(X)
        if reference == "median":
            ref = self.reference_points
        else:
            ref = pd.Series({f: max(self._point(f, w) for w in self.bins[f].woe.values()) for f in self.features})
        loss = ref - pts
        by_group: dict[str, pd.Series] = {}
        for f in self.features:
            g = pd.Series(groups.get(f, f), index=X.index)
            if f in missing_to:
                g = g.where(~labs[f].isin([MISSING, NEUTRAL]), missing_to[f])
            for name in g.unique():
                part = loss[f].where(g == name, 0.0)
                by_group[name] = by_group.get(name, 0.0) + part
        G = pd.DataFrame(by_group)
        visible = G[[c for c in G.columns if shown.get(c, True)]]
        hidden = G[[c for c in G.columns if not shown.get(c, True)]]
        top = visible.apply(lambda r: [c for c in r.sort_values(ascending=False).index if r[c] > 1e-9][:k], axis=1)
        return pd.DataFrame({"reasons": top, "hidden_loss": hidden.sum(axis=1) if hidden.shape[1] else 0.0,
                             "shown_loss": visible.sum(axis=1),
                             "largest_is_hidden": G.idxmax(axis=1).map(lambda c: not shown.get(c, True)) & (G.max(axis=1) > 0)})
