"""Feature dictionary: what each of the model's features means and how it is computed.

The data dictionary (credit_risk.data.dictionary) describes the 218 raw columns. This one describes the 158
features the model can use, in stages A, B and C:

  origin       "form" (taken from the application as recorded, possibly cleaned) or "engineered"
  meaning      plain words; for form columns, Kaggle's description
  how          the computation; for form columns, "as recorded" plus any cleaning rule
  rows         which source rows count (the block's rows unless narrower)
  unit, missing_when, note
  reason_group the decline-reason group from configs/reason_codes.yaml ("not shown" for hidden ones)
  iv_train, shape_train, missing_pct_train   from configs/feature_shapes.csv (training fold only)

It reads only committed files, so it needs no data: configs/feature_manifest.json, configs/feature_definitions.yaml,
configs/data_dictionary.csv, configs/feature_shapes.csv and configs/reason_codes.yaml.

Outputs: configs/feature_dictionary.csv, reports/feature_dictionary.md
Usage: python -m credit_risk.features.dictionary   (or: make feature-dictionary)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import yaml

from credit_risk.paths import FEATURE_MANIFEST

CONFIGS = Path("configs")
DEFINITIONS = CONFIGS / "feature_definitions.yaml"
DATA_DICTIONARY = CONFIGS / "data_dictionary.csv"
SHAPES = CONFIGS / "feature_shapes.csv"
REASON_CODES = CONFIGS / "reason_codes.yaml"
BLOCK_TITLES = {"application": "Application form", "application_bureau": "Bureau-derived columns of the application",
                "bureau": "Credits at other lenders (credit bureau)", "previous": "Earlier Home Credit applications",
                "installments": "Instalments of earlier Home Credit loans", "pos": "Earlier POS and cash loans, monthly",
                "credit_card": "Earlier Home Credit cards, monthly"}
COLUMNS = ["feature", "stage", "block", "origin", "source", "meaning", "how", "rows", "unit", "missing_when", "note",
           "reason_group", "iv_train", "shape_train", "missing_pct_train"]


def first_stage(manifest: dict) -> dict[str, str]:
    """Block -> the first stage that includes it."""
    out = {}
    for stage, v in manifest["stages"].items():
        for b in v["blocks"]:
            out.setdefault(b, stage)
    return out


def reason_group_of(reasons: dict, manifest: dict) -> dict[str, str]:
    """Feature -> its reason group as a reader should see it (hidden groups and missing-value routing marked)."""
    out = {f: "not shown (hidden)" for f in reasons.get("hidden", [])}
    for name, g in reasons["groups"].items():
        label = name if g.get("show", True) else f"{name} (not shown)"
        members = list(g.get("features", []))
        for b in g.get("blocks", []):
            members += manifest["blocks"][b]["features"]
        out.update({f: label for f in members if f not in g.get("except", [])})
        for target, feats in g.get("missing_to", {}).items():
            shown = reasons["groups"][target].get("show", True)
            out.update({f: f"{label}; missing value: {target}{'' if shown else ' (not shown)'}" for f in feats})
    return out


def building_meaning(column: str, spec: dict) -> str | None:
    """Plain meaning of a normalised building column such as FLOORSMAX_AVG, or None."""
    for suffix, stat in spec["stat"].items():
        if column.endswith(suffix) and column[: -len(suffix)] in spec["what"]:
            return spec["description"].format(what=spec["what"][column[: -len(suffix)]], stat=stat)
    return None


def build(manifest_path: Path = FEATURE_MANIFEST, definitions: Path = DEFINITIONS, data_dictionary: Path = DATA_DICTIONARY,
          shapes: Path = SHAPES, reason_codes: Path = REASON_CODES) -> pd.DataFrame:
    manifest = json.loads(Path(manifest_path).read_text())
    defs = yaml.safe_load(Path(definitions).read_text())
    raw = pd.read_csv(data_dictionary)
    raw = raw[raw.table == "application_train"].set_index("column")
    shp = pd.read_csv(shapes).set_index("feature")
    reason = reason_group_of(yaml.safe_load(Path(reason_codes).read_text()), manifest)
    stage_of = first_stage(manifest)
    rows = []
    for block, v in manifest["blocks"].items():
        b = defs["blocks"][block]
        for f in v["features"]:
            if f in defs["features"]:
                d = defs["features"][f]
                row = {"origin": "engineered", "meaning": d["meaning"], "how": d["how"], "rows": d.get("rows", ""),
                       "unit": d["unit"], "missing_when": d["missing"], "note": d.get("note", "")}
            elif f in raw.index:
                r = raw.loc[f]
                cleaning = defs["raw_notes"].get(f, "")
                meaning = (defs.get("raw_meaning", {}).get(f) or building_meaning(f, defs["building_statistics"])
                           or str(r.description))
                row = {"origin": "form", "meaning": meaning,
                       "how": "as recorded" + (f"; {cleaning}" if cleaning else ""), "rows": "",
                       "unit": str(r.unit),
                       "missing_when": ("never" if f in shp.index and shp.loc[f, "missing_pct"] == 0
                                        else "not recorded, or recoded (see how)" if cleaning else "not recorded"),
                       "note": "" if pd.isna(r.special) else str(r.special)}
            else:
                raise KeyError(f"{f}: no definition in {definitions} and not a column of application_train")
            s = shp.loc[f] if f in shp.index else None
            rows.append({"feature": f, "stage": stage_of[block], "block": block, "source": b["source"], **row,
                         "reason_group": reason.get(f, "own group"),
                         "iv_train": None if s is None else s.iv, "shape_train": None if s is None else s["shape"],
                         "missing_pct_train": None if s is None else s.missing_pct})
    return pd.DataFrame(rows, columns=COLUMNS)


def _cell(x) -> str:
    return "" if x is None or (isinstance(x, float) and pd.isna(x)) else str(x).replace("|", "/").replace("\n", " ")


def write_markdown(df: pd.DataFrame, defs: dict, path: Path) -> None:
    by_block = df.groupby("block", sort=False)
    lines = [
        "# Feature dictionary", "",
        "*Generated by `make feature-dictionary` (`credit_risk.features.dictionary`) from committed configuration files; "
        "do not edit by hand. Definitions live in `configs/feature_definitions.yaml`; machine-readable copy: "
        "`configs/feature_dictionary.csv`.*", "",
        "**What it answers:** what each feature the model can use means, how it is computed from the raw tables, which "
        "rows it uses and when it is missing. The raw columns themselves are described in "
        "[the data dictionary](data_dictionary.md); risk shapes in [feature shapes](feature_shapes.md).", "",
        "**How to read it.** *Days* are days before the application date (−30 = 30 days earlier). *Form* features come "
        "from the application as recorded; *engineered* ones summarise several rows of a related table into one value "
        "per applicant. IV (information value) and missing share are measured on the training fold only: IV below 0.02 "
        "means no signal on its own, 0.02–0.1 weak, 0.1–0.3 medium, above 0.3 strong. *Reason group* is the decline "
        "reason a feature feeds (`configs/reason_codes.yaml`); \"not shown\" counts in the score but is never given as "
        "a reason.", "",
        "## Count by block", "",
        "| Block | Stage | Source | Form | Engineered | Total |", "| --- | --- | --- | --- | --- | --- |",
    ]
    for block, g in by_block:
        n = g.origin.value_counts()
        lines.append(f"| {BLOCK_TITLES.get(block, block)} (`{block}`) | {g.stage.iloc[0]} | {g.source.iloc[0]} | "
                     f"{n.get('form', 0)} | {n.get('engineered', 0)} | {len(g)} |")
    n = df.origin.value_counts()
    lines += [f"| **Total** | | | **{n.get('form', 0)}** | **{n.get('engineered', 0)}** | **{len(df)}** |", "",
              "Stage A uses the application form; B adds credit-bureau information; C adds Home Credit's own history "
              "(D25). Stage sizes: " + ", ".join(f"{s} {int((df.stage <= s).sum())}" for s in sorted(df.stage.unique())) + ".", ""]
    for block, g in by_block:
        lines += [f"## {BLOCK_TITLES.get(block, block)} (`{block}`, stage {g.stage.iloc[0]})", "",
                  f"**Rows used:** {_cell(defs['blocks'][block]['rows'])}", "",
                  "| Feature | Meaning | How it is computed | Unit | Missing when | Reason group | IV | Missing % |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in g.itertuples():
            how = r.how + (f" ({r.rows})" if r.rows else "") + (f". *Note: {r.note}*" if r.note else "")
            iv = "" if pd.isna(r.iv_train) else f"{r.iv_train:.3f}"
            mp = "" if pd.isna(r.missing_pct_train) else f"{r.missing_pct_train:g}"
            lines.append(f"| `{r.feature}` | {_cell(r.meaning)} | {_cell(how)} | {_cell(r.unit)} | {_cell(r.missing_when)} "
                         f"| {_cell(r.reason_group)} | {iv} | {mp} |")
        lines.append("")
    path.write_text("\n".join(lines))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Write the feature dictionary from committed configuration files.")
    ap.add_argument("--out-csv", default=CONFIGS / "feature_dictionary.csv", type=Path)
    ap.add_argument("--out-md", default=Path("reports/feature_dictionary.md"), type=Path)
    a = ap.parse_args(argv)
    df = build()
    df.to_csv(a.out_csv, index=False)
    write_markdown(df, yaml.safe_load(DEFINITIONS.read_text()), a.out_md)
    print(df.groupby(["stage", "origin"]).size().unstack(fill_value=0).to_string())


if __name__ == "__main__":
    main()
