"""Reason groups from configs/reason_codes.yaml (D16, D52, D53, D66, D117), with no dependency beyond the standard
library, so that the serving package (ADR 0013, D142) can read them without scikit-learn or the training modules.

Moved here from `credit_risk.models.baselines` in Phase 8; `baselines` re-exports it, so existing imports still work.
"""
from __future__ import annotations


def reason_maps(cfg: dict, manifest: dict) -> tuple[dict, dict, dict]:
    """feature -> reason group, group -> shown?, feature -> group for its missing / no-record values."""
    groups, shown, missing_to = {}, {"hidden": False}, {}
    for name, g in cfg["groups"].items():
        members = list(g.get("features", []))
        for b in g.get("blocks", []):
            members += manifest["blocks"][b]["features"]
        groups.update({f: name for f in members if f not in g.get("except", [])})
        shown[name] = g.get("show", True)
        for target, feats in g.get("missing_to", {}).items():
            missing_to.update({f: target for f in feats})
    groups.update({f: "hidden" for f in cfg.get("hidden", [])})
    return groups, shown, missing_to
