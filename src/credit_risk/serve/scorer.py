"""Features -> PD -> approve / review / decline -> applicant-facing reasons, from a release bundle (ADR 0013, D136).

Exactly Phase 7's frozen system (D128), with the same functions Phase 7 measured it with:

    PD           the seed 42 CatBoost C model (`model.cbm`), categories passed as strings as in training
    SHAP         exact TreeSHAP values on every call (D136), summed by reason group (credit_risk.evaluate.reasons)
    policy       approve below the cutoff PD; review a file whose expected money gain reaches the band threshold, and
                 every decline whose largest group contribution is the hidden bureau group (D116); decline the rest
                 (credit_risk.policy.rules, as `apply_frozen` in credit_risk.policy.confirm)
    reasons      up to four shown groups, largest risk-raising first, as applicant-facing texts, for every decline and
                 every review (D16, D126); hidden groups are never returned

Routes: `below_cutoff` (approved), `above_cutoff` (declined), `band` (reviewed for its expected gain) and
`missing_bureau_history` (reviewed by D116's rule). `no_shown_reason` marks a decline or review with no shown reason
(D159): never seen in testing, flagged rather than changed (D132).
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from credit_risk.evaluate import reasons as rc
from credit_risk.evaluate.reason_groups import reason_maps
from credit_risk.policy.rules import (
    APPROVE,
    DECLINE,
    REVIEW,
    PolicyEconomics,
    apply_band,
    base_approve,
    codes,
    review_gain,
)
from credit_risk.serve.bundle import Bundle
from credit_risk.serve.records import build_features

DECISION = {APPROVE: "approve", REVIEW: "review", DECLINE: "decline"}


def cat_frame(X: pd.DataFrame, cats: list[str]) -> pd.DataFrame:
    """Categories as strings, missing as "MISSING": what the model was trained on (credit_risk.models.boost.cat_frame;
    a test checks the two agree)."""
    X = X.copy()
    for c in cats:
        X[c] = X[c].astype(object).where(X[c].notna(), "MISSING").astype(str)
    return X


class Scorer:
    def __init__(self, bundle: Bundle, threads: int = -1):
        """`threads`: CatBoost threads per call; -1 uses every core (batch), 1 is the API's worker model (D149).
        Predictions do not depend on it."""
        self.bundle = bundle
        self.threads = int(threads)
        pol = bundle.policy
        ec = pol["economics"]
        self.policy = pol
        self.economics = PolicyEconomics(margin=float(ec["margin"]), lgd=float(ec["lgd"]),
                                         review_cost=float(ec["review_cost"]), catch_rate=float(ec["catch_rate"]),
                                         false_decline=float(pol["false_decline"]), catch_model=pol["catch_model"])
        g, s, m = reason_maps(bundle.reason_cfg, {"blocks": {b: {"features": f} for b, f in bundle.blocks.items()}})
        self.groups = rc.GroupMap(g, s, m)
        self.text = {name: grp["reason"] for name, grp in bundle.reason_cfg["groups"].items()}
        self.version = bundle.version

    # ------------------------------------------------------------------------------------------------------ model
    def _pool(self, F: pd.DataFrame):
        from catboost import Pool

        cats = self.bundle.categorical
        return Pool(cat_frame(F[self.bundle.features], cats), cat_features=cats)

    def pd_only(self, F: pd.DataFrame) -> np.ndarray:
        """PD for each row of the feature table, without SHAP values (batch checks)."""
        return self.bundle.model.predict_proba(self._pool(F), thread_count=self.threads)[:, 1].astype("float64")

    def predict(self, F: pd.DataFrame) -> tuple[np.ndarray, pd.DataFrame]:
        """PD and per-feature SHAP values (log-odds, plus `expected_value`) for each row of the feature table."""
        pool = self._pool(F)
        p = self.bundle.model.predict_proba(pool, thread_count=self.threads)[:, 1].astype("float64")
        sv = self.bundle.model.get_feature_importance(pool, type="ShapValues", thread_count=self.threads)
        return p, pd.DataFrame(sv, index=F.index, columns=[*self.bundle.features, "expected_value"])

    # ----------------------------------------------------------------------------------------------------- policy
    def decide(self, p: np.ndarray, shap: pd.DataFrame, F: pd.DataFrame, amount: np.ndarray,
               G: pd.DataFrame | None = None) -> pd.DataFrame:
        """Decisions from PD and SHAP values; `G` (applicants x reason groups) is computed when not given."""
        pol, e = self.policy, self.economics
        G = rc.group_matrix(shap, F, self.groups) if G is None else G
        groups, flagged = rc.decline_reasons(G, self.groups, k=4)
        approve = base_approve(p, pol["cutoff"])
        gain = review_gain(p, approve, e.margin, e) * amount
        forced = (flagged & ~approve) if pol["d53_rule"] == "review" else np.zeros(len(p), bool)
        band = apply_band(gain, pol["band_gain_threshold"], forced)
        code = codes(approve, band)
        route = np.where(code == APPROVE, "below_cutoff",
                         np.where(code == DECLINE, "above_cutoff",
                                  np.where(forced, "missing_bureau_history", "band")))
        cited = [list(g) if c != APPROVE else [] for g, c in zip(groups, code, strict=True)]
        return pd.DataFrame({
            "pd": p, "decision": [DECISION[c] for c in code], "code": code, "route": route,
            "reason_groups": cited, "reasons": [[self.text.get(g, g) for g in gs] for gs in cited],
            "no_shown_reason": [c != APPROVE and not gs for gs, c in zip(cited, code, strict=True)],   # D159
            "flagged": flagged, "gain": gain, "amount": amount}, index=F.index)

    # -------------------------------------------------------------------------------------------------- end to end
    def score(self, tables: dict[str, pd.DataFrame], timings: dict | None = None) -> pd.DataFrame:
        """Decisions for every applicant in the application rows of `tables` (normalised, credit_risk.serve.records).
        `timings` receives the milliseconds of each stage."""
        return self.score_full(tables, timings)[0]

    def score_full(self, tables: dict[str, pd.DataFrame],
                   timings: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """As `score`, and also the feature table and the reason-group contributions (for the decision log, D147)."""
        t0 = time.perf_counter()
        F = build_features(tables)
        amount = F["AMT_CREDIT"].to_numpy(dtype="float64")
        if not np.all(np.isfinite(amount) & (amount > 0)):
            bad = F.index[~(np.isfinite(amount) & (amount > 0))].tolist()
            raise ValueError(f"the loan amount (AMT_CREDIT) must be positive (D134); not for {bad[:5]}")
        t1 = time.perf_counter()
        p, shap = self.predict(F)
        t2 = time.perf_counter()
        G = rc.group_matrix(shap, F, self.groups)
        out = self.decide(p, shap, F, amount, G)
        t3 = time.perf_counter()
        if timings is not None:
            timings.update(features_ms=1e3 * (t1 - t0), model_ms=1e3 * (t2 - t1), policy_ms=1e3 * (t3 - t2),
                           total_ms=1e3 * (t3 - t0))
        return out, F, G
