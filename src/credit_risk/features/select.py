"""Feature selection for the Phase 4 scorecard, on the TRAINING fold only (D62, D63, ADR 0004).

A WoE scorecard needs a short list of features that each carry signal, keep that signal across samples and do
not repeat one another. For each stage (A, B, C) the rule, with thresholds in configs/feature_selection.yaml, is:

  1. bin      numeric features into quantile bins plus a missing bin (as in feature shapes); categories keep
              their levels, with rare levels grouped as OTHER and missing as MISSING
  2. drop     near-constant features (one value covers 99% or more of the training fold)
  3. drop     weak features: information value (IV) below 0.02 on the training fold
  4. drop     unstable features: IV below 0.02 in either random half of the training fold, or a bin pattern that
              disagrees between the halves (rank correlation of bin WoE below 0.5)
  5. flag     IV above 0.5 for a leakage check (kept: the leakage table already allows every feature)
  6. drop     redundant features: in order of IV, a feature is dropped when it correlates 0.7 or more (absolute)
              with a feature already kept, by either measure: the rank correlation of the values where both are
              present (catches pairs such as loan amount and goods price, 0.99), or the correlation of their WoE
              values over all rows (works for categories too). WoE alone understates redundancy, because the
              missing bin and zig-zag patterns dilute it (loan amount and goods price: 0.68)
  7. cap      at 20 features, strongest first

Bins are fine (deciles) here; the scorecard's coarse bins are chosen in Phase 4. The validation and test folds
are not read.

Outputs: configs/selected_features.json (lists per stage), configs/feature_selection.csv (every feature, every
stage, with the reason it was kept or dropped), reports/feature_selection.md
Usage: python -m credit_risk.features.select   (or: make select)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.features.build import load_stage
from credit_risk.features.shapes import woe_iv
from credit_risk.paths import FEATURE_MANIFEST, PROCESSED

CONFIG = Path("configs/feature_selection.yaml")
STATUS_ORDER = ["selected", "over_cap", "redundant", "unstable", "weak", "near_constant"]


def fine_bins(x: pd.Series, n_bins: int, min_level_share: float) -> pd.Series:
    """One bin label per row: quantile bins for numbers (values themselves if few), levels for categories."""
    miss = x.isna()
    if not pd.api.types.is_numeric_dtype(x):
        v = x.astype("object")
        share = v.value_counts(normalize=True)
        v = v.where(~v.isin(share[share < min_level_share].index) | miss, "OTHER")
        return v.where(~miss, "MISSING").astype(str)
    present = x[~miss]
    b = present if present.nunique() <= n_bins else pd.qcut(present, n_bins, duplicates="drop")
    return b.astype("object").reindex(x.index).where(~miss, "MISSING").astype(str)


def woe_table(bins: pd.Series, y: pd.Series) -> tuple[pd.Series, float]:
    """WoE per bin, ln(share of goods / share of bads), with the 0.5 smoothing of feature shapes, and the IV."""
    t, iv = woe_iv(bins, y)
    good = (t[0] + 0.5) / (t[0].sum() + 0.5)
    bad = (t[1] + 0.5) / (t[1].sum() + 0.5)
    return np.log(good / bad), iv


def feature_stats(X: pd.DataFrame, y: pd.Series, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per feature: top-value share, IV on the fold and on each half, pattern agreement; and the WoE matrix."""
    rng = np.random.default_rng(cfg["seed"])
    half = pd.Series(rng.random(len(X)) < 0.5, index=X.index)
    rows, woe = [], {}
    for c in X.columns:
        bins = fine_bins(X[c], cfg["fine_bins"], cfg["min_level_share"])
        w, iv = woe_table(bins, y)
        w1, iv1 = woe_table(bins[half], y[half])
        w2, iv2 = woe_table(bins[~half], y[~half])
        both = w1.index.intersection(w2.index)
        rho = w1[both].corr(w2[both], method="spearman") if len(both) >= 2 else np.nan
        rows.append({"feature": c, "n_bins": len(w), "top_share": float(X[c].value_counts(normalize=True, dropna=False).iloc[0]),
                     "iv": iv, "iv_half_1": iv1, "iv_half_2": iv2, "pattern_rho": rho})
        woe[c] = bins.map(w).astype("float32")
    return pd.DataFrame(rows).set_index("feature"), pd.DataFrame(woe, index=X.index)


def screen(stats: pd.DataFrame, cfg: dict) -> pd.Series:
    """Steps 2-4: a status per feature before redundancy ("candidate" if it passes)."""
    s = pd.Series("candidate", index=stats.index)
    unstable = ((stats[["iv_half_1", "iv_half_2"]].min(axis=1) < cfg["min_iv_half"]) |
                (stats.pattern_rho.fillna(1) < cfg["min_pattern_rho"]))
    s[unstable] = "unstable"
    s[stats.iv < cfg["min_iv"]] = "weak"
    s[stats.top_share >= cfg["max_top_share"]] = "near_constant"
    return s


def redundancy(woe: pd.DataFrame, X: pd.DataFrame, min_overlap: int) -> dict[str, pd.DataFrame]:
    """Two correlation matrices over the candidates: of WoE values (all rows), and rank (Spearman) correlation of
    the numeric values where both features are present (pairs sharing fewer than min_overlap rows are left out)."""
    num = [c for c in X.columns if pd.api.types.is_numeric_dtype(X[c])]
    rank = X[num].astype("float64").corr(method="spearman", min_periods=min_overlap)
    return {"WoE": woe.corr(), "rank": rank.reindex(index=woe.columns, columns=woe.columns)}


def select_stage(pool: list[str], stats: pd.DataFrame, status: pd.Series, corr: dict[str, pd.DataFrame],
                 cfg: dict) -> pd.DataFrame:
    """Steps 6-7 within one stage's pool: greedy by IV, dropping features too correlated with one already kept."""
    out = pd.DataFrame({"status": status[pool], "detail": ""}, index=pool)
    kept: list[str] = []
    for f in stats.loc[pool].sort_values("iv", ascending=False).index:
        if status[f] != "candidate":
            continue
        worst = None
        for kind, m in corr.items():
            r = m.loc[f, kept].abs().dropna() if kept else pd.Series(dtype=float)
            if len(r) and r.max() >= cfg["max_corr"] and (worst is None or r.max() > abs(worst[2])):
                worst = (kind, r.idxmax(), m.loc[f, r.idxmax()])
        if worst:
            kind, other, value = worst
            out.loc[f, ["status", "detail"]] = ["redundant", f"{kind} r = {value:.2f} with {other}"]
            continue
        if len(kept) >= cfg["max_features"]:
            out.loc[f, "status"] = "over_cap"
            continue
        kept.append(f)
        out.loc[f, "status"] = "selected"
    return out


def run(processed: Path = PROCESSED, manifest_path: Path = FEATURE_MANIFEST, config: Path = CONFIG) -> tuple[pd.DataFrame, dict]:
    cfg = yaml.safe_load(Path(config).read_text())
    manifest = json.loads(Path(manifest_path).read_text())
    split = pd.read_parquet(Path(processed) / "split.parquet").set_index("SK_ID_CURR")
    train = split.index[split.fold == "train"]
    X = load_stage("C", processed, manifest_path).loc[train]          # refuses features that differ from the manifest
    y = split.loc[train, "TARGET"].astype(int)
    stats, woe = feature_stats(X, y, cfg)
    status = screen(stats, cfg)
    cand = list(status.index[status == "candidate"])
    corr = redundancy(woe[cand], X[cand], int(cfg["min_overlap_share"] * len(X)))
    block_of = {f: b for b, v in manifest["blocks"].items() for f in v["features"]}
    frames, chosen = [], {}
    for stage, v in manifest["stages"].items():
        pool = [f for b in v["blocks"] for f in manifest["blocks"][b]["features"]]
        res = select_stage(pool, stats, status, corr, cfg)
        res.loc[res.status == "candidate", "status"] = "selected"     # cannot happen; kept for safety
        frames.append(res.assign(stage=stage))
        sel = res[res.status == "selected"].index
        chosen[stage] = list(stats.loc[sel].sort_values("iv", ascending=False).index)
    table = pd.concat(frames).rename_axis("feature").reset_index().merge(stats.round(4), left_on="feature", right_index=True)
    table["block"] = table.feature.map(block_of)
    table["review"] = table.iv >= cfg["review_iv"]
    table["status"] = pd.Categorical(table.status, STATUS_ORDER, ordered=True)
    table = table.sort_values(["stage", "status", "iv"], ascending=[True, True, False])
    result = {"rule": "ADR 0004 / D62; configs/feature_selection.yaml", "fold": "train", "rows": int(len(train)),
              "features_C_sha256": manifest["files"]["features_C"]["sha256"], "config": cfg, "selected": chosen}
    return table, result


def write_markdown(table: pd.DataFrame, result: dict, path: Path, shapes: Path, dictionary: Path) -> None:
    cfg = result["config"]
    shp = pd.read_csv(shapes).set_index("feature")
    meaning = pd.read_csv(dictionary).set_index("feature")
    c = table[table.stage == "C"].set_index("feature")
    counts = table.groupby(["stage", "status"], observed=False).size().unstack(fill_value=0)[STATUS_ORDER]
    lines = [
        "# Feature selection for the scorecard (training fold only)", "",
        "*Generated by `make select` (`credit_risk.features.select`) on the "
        f"{result['rows']:,} training-fold applicants; do not edit by hand. Rule: ADR 0004 (D62); thresholds: "
        "`configs/feature_selection.yaml`; lists: `configs/selected_features.json`; every feature with its reason: "
        "`configs/feature_selection.csv`.*", "",
        "**What it answers:** which features the Phase 4 logistic scorecard may use. The gradient-boosting models of "
        "Phase 5 use every feature of their stage; a scorecard needs a short list whose features each carry signal, "
        "keep it across samples and do not repeat one another. Only the training fold is read.", "",
        "## The rule", "",
        "| Step | Drops a feature when | Threshold |", "| --- | --- | --- |",
        f"| Near-constant | one value covers the training fold almost entirely | top share ≥ {cfg['max_top_share']:.0%} |",
        f"| Weak | its information value (IV) on the training fold is low | IV < {cfg['min_iv']} |",
        f"| Unstable | its IV is low in either random half of the fold, or the bin pattern differs between halves | "
        f"IV < {cfg['min_iv_half']} in a half; rank correlation of bin WoE < {cfg['min_pattern_rho']} |",
        f"| Redundant | it correlates strongly with a stronger feature already kept (taken in order of IV), either as "
        f"rank correlation of the values where both are present, or as correlation of WoE values | "
        f"\\|r\\| ≥ {cfg['max_corr']} on either |",
        f"| Over the cap | the stage already has its maximum number of features | {cfg['max_features']} per stage |", "",
        f"Features with IV ≥ {cfg['review_iv']} are flagged for a leakage check but kept, because the leakage table "
        "already allows every feature (D37, D38). Numeric features use the same ten quantile bins and missing bin as "
        "[feature shapes](feature_shapes.md), so their IV matches it; categories group levels rarer than "
        f"{cfg['min_level_share']:.0%} as OTHER, so their IV can be slightly lower.", "",
        "## Count by stage", "",
        "| Stage | Pool | " + " | ".join(s.replace("_", " ").capitalize() for s in STATUS_ORDER) + " |",
        "| --- | --- | " + " | ".join("---" for _ in STATUS_ORDER) + " |",
        *[f"| {st} | {int(r.sum())} | " + " | ".join(str(int(r[s])) for s in STATUS_ORDER) + " |" for st, r in counts.iterrows()],
        "",
    ]
    for stage, feats in result["selected"].items():
        lines += [f"## Selected for stage {stage} ({len(feats)})", "",
                  "| # | Feature | Block | Meaning | IV | IV halves | Shape | Missing % | Reason group |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for i, f in enumerate(feats, 1):
            r = c.loc[f]
            flag = " ⚑" if r.review else ""
            lines.append(f"| {i} | `{f}`{flag} | {r.block} | {str(meaning.loc[f, 'meaning']).replace('|', '/')} | {r.iv:.3f} | "
                         f"{r.iv_half_1:.3f} / {r.iv_half_2:.3f} | {shp.loc[f, 'shape']} | {shp.loc[f, 'missing_pct']:g} | "
                         f"{meaning.loc[f, 'reason_group']} |")
        lines.append("")
    lines += ["⚑ = IV above the leakage-check threshold.", "",
              "## Dropped as redundant (stage C)", "",
              "| Feature | IV | Correlated with |", "| --- | --- | --- |",
              *[f"| `{f}` | {r.iv:.3f} | {r.detail} |" for f, r in c[c.status == "redundant"].sort_values("iv", ascending=False).iterrows()],
              "", "## Dropped as unstable or over the cap (stage C)", "",
              "| Feature | Status | IV | IV halves | Pattern ρ |", "| --- | --- | --- | --- | --- |",
              *[f"| `{f}` | {r.status} | {r.iv:.3f} | {r.iv_half_1:.3f} / {r.iv_half_2:.3f} | {r.pattern_rho:.2f} |"
                for f, r in c[c.status.isin(["unstable", "over_cap"])].sort_values("iv", ascending=False).iterrows()],
              "", "Weak and near-constant features are listed in `configs/feature_selection.csv`.", ""]
    path.write_text("\n".join(lines))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Select scorecard features per stage, training fold only.")
    ap.add_argument("--processed", default=PROCESSED, type=Path)
    ap.add_argument("--out-json", default=Path("configs/selected_features.json"), type=Path)
    ap.add_argument("--out-csv", default=Path("configs/feature_selection.csv"), type=Path)
    ap.add_argument("--out-md", default=Path("reports/feature_selection.md"), type=Path)
    a = ap.parse_args(argv)
    table, result = run(a.processed)
    table.to_csv(a.out_csv, index=False)
    a.out_json.write_text(json.dumps(result, indent=1) + "\n")
    write_markdown(table, result, a.out_md, Path("configs/feature_shapes.csv"), Path("configs/feature_dictionary.csv"))
    for s, f in result["selected"].items():
        print(f"stage {s}: {len(f)} selected: {', '.join(f)}")


if __name__ == "__main__":
    main()
