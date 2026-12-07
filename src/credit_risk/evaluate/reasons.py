"""Reason codes from exact SHAP values, summed by reason group (ADR 0009, D94, D95; groups: configs/reason_codes.yaml).

Every tree model gives exact TreeSHAP contributions on the log-odds scale (LightGBM `pred_contrib`, XGBoost
`pred_contribs`, CatBoost `ShapValues`): for each applicant, how much each feature moved the predicted risk away from
the average applicant's. A positive contribution raises the risk of default.

Features that share a cause are summed into one reason group (D16, D52, D66), so redundant features cannot fill two of
the four slots. **The hidden bureau group is summed as one unit** (Phase 5 review finding 2): the tree models read "no
bureau record" from many missing bureau values, and only the group total says whether a decline rests on missing
history. A feature listed under `missing_to` credits its contribution to another group when its value is missing (a
missing external score 3 means no bureau history). Features outside every group are their own group.

A decline cites up to four SHOWN groups, largest risk-raising contribution first (D16). Hidden groups (the bureau
group, the arbitrary features under `hidden`, and education, D95) still count in the score but are never cited. A
decline whose largest group contribution of all is a `flag_groups` group (the bureau group) is flagged for Phase 7's
D53 rule.

    contributions -> per-feature SHAP values of a fitted candidate (LightGBM GBM or BoostModel)
    GroupMap      -> feature -> group, shown groups, missing_to, from the config and manifest
    group_matrix  -> applicants x groups, summed contributions
    decline_reasons -> up to k shown groups per applicant, and the flag
    reason_stats  -> share with at least one reason, mean number, share flagged, how often a group would be cited
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from credit_risk.evaluate.reason_groups import reason_maps

FLAG_GROUPS = ("credit_bureau_history",)


def contributions(model, X: pd.DataFrame) -> pd.DataFrame:
    """Exact TreeSHAP values per feature plus `expected_value` (log-odds); each row sums to the model's raw score."""
    if hasattr(model, "contributions"):                                   # XGBoost / CatBoost (credit_risk.models.boost)
        return model.contributions(X)
    c = model.booster.predict(X[model.features], num_iteration=model.rounds, pred_contrib=True)   # LightGBM GBM
    return pd.DataFrame(c, index=X.index, columns=[*model.features, "expected_value"])


@dataclass
class GroupMap:
    group: dict          # feature -> group
    shown: dict          # group -> may be cited
    missing_to: dict     # feature -> group credited when the feature is missing

    @classmethod
    def from_config(cls, cfg: dict, manifest: dict) -> "GroupMap":
        g, s, m = reason_maps(cfg, manifest)
        return cls(g, s, m)

    def of(self, feature: str) -> str:
        return self.group.get(feature, feature)

    def is_shown(self, group: str) -> bool:
        return bool(self.shown.get(group, True))


def group_matrix(contrib: pd.DataFrame, X: pd.DataFrame, gm: GroupMap) -> pd.DataFrame:
    """Applicants x reason groups: the sum of each group's feature contributions (expected value excluded)."""
    feats = [c for c in contrib.columns if c != "expected_value"]
    names = list(dict.fromkeys([gm.of(f) for f in feats] + [gm.missing_to[f] for f in feats if f in gm.missing_to]))
    col = {g: i for i, g in enumerate(names)}
    C = contrib[feats].to_numpy(dtype="float64")
    A = np.zeros((len(feats), len(names)))
    A[np.arange(len(feats)), [col[gm.of(f)] for f in feats]] = 1.0
    G = C @ A
    for j, f in enumerate(feats):
        if f in gm.missing_to:
            miss = X[f].isna().to_numpy()
            G[miss, col[gm.of(f)]] -= C[miss, j]
            G[miss, col[gm.missing_to[f]]] += C[miss, j]
    return pd.DataFrame(G, index=contrib.index, columns=names)


def decline_reasons(G: pd.DataFrame, gm: GroupMap, k: int = 4, also_show: tuple = (),
                    flag_groups: tuple = FLAG_GROUPS) -> tuple[list[list[str]], np.ndarray]:
    """Per applicant: up to k shown groups with a positive (risk-raising) total, largest first; and whether the
    largest positive group of all is a flag group. `also_show` cites hidden groups too (to measure D95)."""
    names = np.array(G.columns)
    V = G.to_numpy()
    shown = np.array([gm.is_shown(g) or g in also_show for g in names])
    S = np.where(shown & (V > 0), V, -np.inf)
    order = np.argsort(-S, axis=1, kind="stable")[:, :k]
    reasons = [[names[j] for j in row if np.isfinite(S[i, j])] for i, row in enumerate(order)]
    top = V.argmax(axis=1)
    flagged = (V.max(axis=1) > 0) & np.isin(names[top], list(flag_groups))
    return reasons, flagged


def top_reason(reasons: list[list[str]]) -> np.ndarray:
    return np.array([r[0] if r else "" for r in reasons], dtype=object)


def reason_stats(reasons: list[list[str]], flagged: np.ndarray, declined: np.ndarray,
                 with_hidden: list[list[str]] | None = None, watch: tuple = ("education",)) -> dict:
    """D94's measures over the declined applicants, and how often each `watch` group would be among the reasons if it
    were shown (D95)."""
    d = np.flatnonzero(np.asarray(declined, dtype=bool))
    n = np.array([len(reasons[i]) for i in d])
    out = {"declines": int(len(d)), "share_with_reason": float((n > 0).mean()) if len(d) else float("nan"),
           "mean_reasons": float(n.mean()) if len(d) else float("nan"),
           "share_flagged": float(np.asarray(flagged)[d].mean()) if len(d) else float("nan"),
           "top_reason_share": pd.Series([reasons[i][0] for i in d if reasons[i]]).value_counts(normalize=True)
           .round(4).to_dict()}
    if with_hidden is not None:
        out["would_be_cited"] = {g: float(np.mean([g in with_hidden[i] for i in d])) if len(d) else float("nan")
                                 for g in watch}
    return out


def top_reason_agreement(tops: list[np.ndarray], declined: np.ndarray) -> dict:
    """Across seeds: share of declined applicants whose top reason under each other seed equals the first seed's."""
    d = np.asarray(declined, dtype=bool)
    ref = tops[0][d]
    per = [float(np.mean(t[d] == ref)) for t in tops[1:]]
    allsame = np.all([t[d] == ref for t in tops[1:]], axis=0) if len(tops) > 1 else np.ones(d.sum(), bool)
    return {"vs_first_seed": per, "mean": float(np.mean(per)) if per else 1.0, "all_seeds_agree": float(allsame.mean())}
