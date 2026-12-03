"""Feature selection for the Phase 4 scorecard, on the TRAINING fold only (D62, D63, D67, ADR 0004).

A WoE scorecard needs a short list of features that each carry signal, keep that signal across samples and do
not repeat one another. For each stage (A, B, C) the rule, with thresholds in configs/feature_selection.yaml, is:

  1. bin      numeric features into quantile bins plus a missing bin; categories keep their levels, with rare levels
              grouped as OTHER and missing as MISSING (the same bins as feature shapes, so the IVs agree)
  2. no record   applicants with no bureau record go to a neutral NO_RECORD bin (WoE 0) in the bureau block, and in
              the bureau-derived application columns when the value is missing. Their IV is measured on the other
              applicants: what they add among people who have a bureau history. The fact of having no record is
              carried once, by BUR_NO_RECORD, which is always included in stages B and C (D67)
  3. drop     near-constant features (one value covers 99% or more of the training fold)
  4. drop     weak features: information value (IV) below 0.02
  5. drop     unstable features: IV below 0.02 in either random half of the training fold, or a bin pattern that
              disagrees between the halves (rank correlation of bin WoE below 0.5)
  6. flag     IV of 0.5 or more for a leakage check (kept: the leakage table already allows every feature)
  7. drop     redundant features: in order of IV, a feature is dropped when it correlates 0.7 or more (absolute) with
              a feature already kept, by either measure: the rank correlation of the values where both are present
              (catches loan amount and goods price, 0.98), or the correlation of their WoE values over all rows (works
              for categories too). WoE alone understates redundancy: the missing bin and zig-zag patterns dilute it
              (loan amount and goods price: 0.68). Always-included features are not compared, since the neutral bin
              makes other bureau features differ from the flag by construction
  8. cap      at 20 features per stage, always-included features counted, strongest first

The validation and test folds are not read. The scorecard's coarse bins are chosen in Phase 4.

Outputs: configs/selected_features.json (lists per stage, with the fingerprints of the features and split read),
configs/feature_selection.csv (every feature, every stage, with the reason it was kept or dropped),
reports/feature_selection.md
Usage: python -m credit_risk.features.select   (or: make select)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from credit_risk.data.split import load_split
from credit_risk.features.build import load_stage
from credit_risk.features.shapes import fine_bins, woe_iv
from credit_risk.paths import FEATURE_MANIFEST, PROCESSED, SPLIT_MANIFEST

CONFIG = Path("configs/feature_selection.yaml")
NO_RECORD = "NO_RECORD"
STATUS_ORDER = ["selected", "over_cap", "redundant", "unstable", "weak", "near_constant"]
__all__ = ["fine_bins", "woe_table", "neutral_mask", "feature_stats", "screen", "redundancy", "select_stage", "run"]


def woe_table(bins: pd.Series, y: pd.Series) -> tuple[pd.Series, float]:
    """WoE per bin, ln(share of goods / share of bads), with the 0.5 smoothing of feature shapes, and the IV."""
    t, iv = woe_iv(bins, y)
    good = (t[0] + 0.5) / (t[0].sum() + 0.5)
    bad = (t[1] + 0.5) / (t[1].sum() + 0.5)
    return np.log(good / bad), iv


def neutral_mask(X: pd.DataFrame, c: str, no_record: pd.Series | None, always_neutral: set, neutral_if_missing: set) -> pd.Series:
    """Rows of feature c that go to the neutral NO_RECORD bin (step 2)."""
    if no_record is None or (c not in always_neutral and c not in neutral_if_missing):
        return pd.Series(False, index=X.index)
    return no_record if c in always_neutral else no_record & X[c].isna()


def feature_stats(X: pd.DataFrame, y: pd.Series, cfg: dict, no_record: pd.Series | None = None,
                  always_neutral: frozenset = frozenset(), neutral_if_missing: frozenset = frozenset()
                  ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per feature: top-value share, IV on the fold and on each half, pattern agreement; and the WoE matrix."""
    rng = np.random.default_rng(cfg["seed"])
    half = pd.Series(rng.random(len(X)) < 0.5, index=X.index)
    rows, woe = [], {}
    for c in X.columns:
        bins = fine_bins(X[c], cfg["fine_bins"], cfg["min_level_share"])
        neutral = neutral_mask(X, c, no_record, always_neutral, neutral_if_missing)
        bins = bins.where(~neutral, NO_RECORD)
        keep = ~neutral
        w, iv = woe_table(bins[keep], y[keep])
        w1, iv1 = woe_table(bins[keep & half], y[keep & half])
        w2, iv2 = woe_table(bins[keep & ~half], y[keep & ~half])
        both = w1.index.intersection(w2.index)
        rho = w1[both].corr(w2[both], method="spearman") if len(both) >= 2 else np.nan
        w[NO_RECORD] = 0.0
        rows.append({"feature": c, "n_bins": len(w) - 1, "neutral_share": float(neutral.mean()),
                     "top_share": float(X[c].value_counts(normalize=True, dropna=False).iloc[0]),
                     "iv": iv, "iv_half_1": iv1, "iv_half_2": iv2, "pattern_rho": rho})
        woe[c] = bins.map(w).astype("float32")
    return pd.DataFrame(rows).set_index("feature"), pd.DataFrame(woe, index=X.index)


def screen(stats: pd.DataFrame, cfg: dict) -> pd.Series:
    """Steps 3-5: a status per feature before redundancy ("candidate" if it passes)."""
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
                 cfg: dict, always: list[str] | None = None) -> pd.DataFrame:
    """Steps 7-8 within one stage's pool: always-included features first, then greedy by IV, dropping features too
    correlated with one already kept, up to the cap."""
    out = pd.DataFrame({"status": status[pool], "detail": ""}, index=pool)
    fixed = [f for f in (always or []) if f in pool]
    out.loc[fixed, ["status", "detail"]] = ["selected", "always included (D67)"]
    kept: list[str] = []                                          # compared for redundancy
    for f in stats.loc[pool].sort_values("iv", ascending=False).index:
        if status[f] != "candidate" or f in fixed:
            continue
        worst = None
        for kind, m in corr.items():
            r = m.loc[f, kept].abs().dropna() if kept else pd.Series(dtype=float)
            if len(r) and r.max() >= cfg["max_corr"] and (worst is None or r.max() > abs(worst[2])):
                worst = (kind, r.idxmax(), m.loc[f, r.idxmax()])
        if worst:
            kind, other, value = worst
            out.loc[f, ["status", "detail"]] = ["redundant", f"{kind} r = {value:.2f} with {other}"]
        elif len(kept) + len(fixed) >= cfg["max_features"]:
            out.loc[f, "status"] = "over_cap"
        else:
            kept.append(f)
            out.loc[f, "status"] = "selected"
    return out


def run(processed: Path = PROCESSED, manifest_path: Path = FEATURE_MANIFEST, config: Path = CONFIG,
        split_manifest: Path = SPLIT_MANIFEST) -> tuple[pd.DataFrame, dict]:
    cfg = yaml.safe_load(Path(config).read_text())
    manifest = json.loads(Path(manifest_path).read_text())
    split = load_split(processed, split_manifest)                     # refuses a split that is not the locked one
    train = split.index[split.fold == "train"]
    X = load_stage("C", processed, manifest_path).loc[train]          # refuses features that differ from the manifest
    y = split.loc[train, "TARGET"].astype(int)
    nr = cfg["no_record"]
    no_record = X[nr["flag"]].eq(1)
    block_feats = manifest["blocks"]
    always_neutral = frozenset(f for b in nr["always_neutral_blocks"] for f in block_feats[b]["features"]) - {nr["flag"]}
    if_missing = frozenset(f for b in nr["neutral_if_missing_blocks"] for f in block_feats[b]["features"]) - {nr["flag"]}
    stats, woe = feature_stats(X, y, cfg, no_record, always_neutral, if_missing)
    status = screen(stats, cfg)
    cand = list(status.index[status == "candidate"])
    corr = redundancy(woe[cand], X[cand], int(cfg["min_overlap_share"] * len(X)))
    block_of = {f: b for b, v in block_feats.items() for f in v["features"]}
    frames, chosen = [], {}
    for stage, v in manifest["stages"].items():
        pool = [f for b in v["blocks"] for f in block_feats[b]["features"]]
        res = select_stage(pool, stats, status, corr, cfg, cfg.get("always_include", {}).get(stage, []))
        frames.append(res.assign(stage=stage))
        sel = res[res.status == "selected"]
        fixed = list(sel.index[sel.detail.str.startswith("always")])
        chosen[stage] = fixed + list(stats.loc[sel.index.difference(fixed)].sort_values("iv", ascending=False).index)
    table = pd.concat(frames).rename_axis("feature").reset_index().merge(stats.round(4), left_on="feature", right_index=True)
    table["block"] = table.feature.map(block_of)
    table["review"] = table.iv >= cfg["review_iv"]
    table["status"] = pd.Categorical(table.status, STATUS_ORDER, ordered=True)
    table = table.sort_values(["stage", "status", "iv"], ascending=[True, True, False])
    locked = json.loads(Path(split_manifest).read_text())["folds"]
    result = {"rule": "ADR 0004 / D62, D67; configs/feature_selection.yaml", "fold": "train", "rows": int(len(train)),
              "features_C_sha256": manifest["files"]["features_C"]["sha256"],
              "split_sha256_ids": {f: v["sha256_ids"] for f, v in locked.items()},
              "config": cfg, "selected": chosen}
    return table, result


def write_markdown(table: pd.DataFrame, result: dict, path: Path, shapes: Path, dictionary: Path) -> None:
    cfg = result["config"]
    shp = pd.read_csv(shapes).set_index("feature")
    meaning = pd.read_csv(dictionary).set_index("feature")
    counts = table.groupby(["stage", "status"], observed=False).size().unstack(fill_value=0)[STATUS_ORDER]
    flag = cfg["no_record"]["flag"]
    lines = [
        "# Feature selection for the scorecard (training fold only)", "",
        "*Generated by `make select` (`credit_risk.features.select`) on the "
        f"{result['rows']:,} training-fold applicants; do not edit by hand. Rule: ADR 0004 (D62, D67); thresholds: "
        "`configs/feature_selection.yaml`; lists: `configs/selected_features.json`; every feature with its reason: "
        "`configs/feature_selection.csv`.*", "",
        "**What it answers:** which features the Phase 4 logistic scorecard may use. The gradient-boosting models of "
        "Phase 5 use every feature of their stage; a scorecard needs a short list whose features each carry signal, "
        "keep it across samples and do not repeat one another. Only the training fold is read.", "",
        "## The rule", "",
        "| Step | What happens | Threshold |", "| --- | --- | --- |",
        f"| No bureau record | applicants without a bureau record get a neutral bin (WoE 0) in bureau features, and in "
        f"bureau-derived application columns when missing; `{flag}` carries the fact once and is always included in "
        "stages B and C | — |",
        f"| Near-constant | dropped: one value covers the training fold almost entirely | top share ≥ {cfg['max_top_share']:.0%} |",
        f"| Weak | dropped: information value (IV) on the training fold is low | IV < {cfg['min_iv']} |",
        f"| Unstable | dropped: IV is low in either random half of the fold, or the bin pattern differs between halves | "
        f"IV < {cfg['min_iv_half']} in a half; rank correlation of bin WoE < {cfg['min_pattern_rho']} |",
        f"| Redundant | dropped: correlates strongly with a stronger feature already kept (in order of IV), as rank "
        f"correlation of the values where both are present, or as correlation of WoE values | "
        f"\\|r\\| ≥ {cfg['max_corr']} on either |",
        f"| Over the cap | dropped: the stage already has its maximum number of features | {cfg['max_features']} per stage |", "",
        f"Features with IV ≥ {cfg['review_iv']} are flagged (⚑) for a leakage check but kept, because the leakage table "
        "already allows every feature (D37, D38). IVs match [feature shapes](feature_shapes.md), which uses the same "
        "bins, except for bureau features, whose IV here leaves out applicants with no bureau record (the "
        "*Neutral %* column).", "",
        "## Count by stage", "",
        "| Stage | Pool | " + " | ".join(s.replace("_", " ").capitalize() for s in STATUS_ORDER) + " |",
        "| --- | --- | " + " | ".join("---" for _ in STATUS_ORDER) + " |",
        *[f"| {st} | {int(r.sum())} | " + " | ".join(str(int(r[s])) for s in STATUS_ORDER) + " |" for st, r in counts.iterrows()],
        "",
    ]
    for stage, feats in result["selected"].items():
        c = table[table.stage == stage].set_index("feature")
        lines += [f"## Selected for stage {stage} ({len(feats)})", "",
                  "| # | Feature | Block | Meaning | IV | IV halves | Neutral % | Shape | Missing % | Reason group |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for i, f in enumerate(feats, 1):
            r = c.loc[f]
            mark = " ⚑" if r.review else ""
            iv = f"{r.iv:.3f}" + (" (always)" if str(r.detail).startswith("always") else "")
            lines.append(f"| {i} | `{f}`{mark} | {r.block} | {str(meaning.loc[f, 'meaning']).replace('|', '/')} | {iv} | "
                         f"{r.iv_half_1:.3f} / {r.iv_half_2:.3f} | {100 * r.neutral_share:.1f} | {shp.loc[f, 'shape']} | "
                         f"{shp.loc[f, 'missing_pct']:g} | {meaning.loc[f, 'reason_group']} |")
        lines.append("")
    c = table[table.stage == "C"].set_index("feature")
    lines += ["⚑ = IV at or above the leakage-check threshold. *Neutral %* = share of applicants in the neutral "
              "no-record bin.", "",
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
