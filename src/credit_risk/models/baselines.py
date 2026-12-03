"""Phase 4 baselines (D03): approve everyone, a one-rule external-score policy, and a WoE scorecard per stage.

Every model is fitted on the TRAINING fold and scored once on the VALIDATION fold (D20, D63); the test fold is not
read. Every policy approves or declines at the cost-based cutoff (D10): an application is approved when its predicted
probability of default is below the break-even margin / (margin + LGD) = 16.7%. Profit, the primary metric, is
amount-weighted (D54); every lift has a paired bootstrap 95% interval (D70). Each policy is checked against the gates
of D12, D13, D72 and D73 (configs/baselines.yaml, `targets`), and the profit comparison is repeated over a grid of
margins and losses given default (D71).

Policies are keyed by an ID (approve_all, rule_A, rule_BC, scorecard_A, scorecard_B, scorecard_C); the label shown in
reports comes from `labels`. The work is split so that each part can be tested on synthetic data:
    fit_baselines  -> the fitted rules and scorecards (training fold only)
    decide         -> approve / decline and predicted default for every policy
    evaluate       -> metrics, slices, gates, lifts and the economics sensitivity (validation fold)
    run            -> loads the locked data, calls the three, writes the points tables and the pickle

Outputs: reports/baselines.md, reports/baselines.json, reports/scorecard_points_{A,B,C}.csv,
data/models/baselines.pkl (not committed: the fitted scorecards and rules, for later phases and the D22 fallback)
Usage: python -m credit_risk.models.baselines   (or: make baselines)
"""
from __future__ import annotations

import argparse
import json
import pickle
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from credit_risk.data.split import load_split
from credit_risk.evaluate.profit import Economics, contributions, paired_bootstrap_lift, profit_per_1000, term_margin
from credit_risk.features.build import load_stage
from credit_risk.models.rules import ScoreRule
from credit_risk.models.scorecard import NeutralRule, Scorecard
from credit_risk.paths import FEATURE_MANIFEST, PROCESSED

CONFIG = Path("configs/baselines.yaml")
STAGES = ["A", "B", "C"]
APPROVE_ALL = "approve_all"


@dataclass
class Fold:
    """One fold: features, 0/1 outcome, principal applied for, and (validation only) the audit columns."""
    X: pd.DataFrame
    y: np.ndarray
    amount: np.ndarray
    audit: pd.DataFrame | None = None


# ---------------------------------------------------------------------------------------------------------- config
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


def neutral_rule(sel_cfg: dict, manifest: dict) -> NeutralRule:
    """The D67 rule: which features score the neutral NO_RECORD bin for applicants without a bureau record."""
    blocks = manifest["blocks"]
    always = {f for b in sel_cfg["always_neutral_blocks"] for f in blocks[b]["features"]} - {sel_cfg["flag"]}
    if_missing = {f for b in sel_cfg["neutral_if_missing_blocks"] for f in blocks[b]["features"]} - {sel_cfg["flag"]}
    return NeutralRule(sel_cfg["flag"], always, if_missing)


def rule_ids(cfg: dict) -> dict[str, tuple[str, list[str]]]:
    """One rule per distinct score feature: {"rule_A": ("EXT_SOURCE_12_MEAN", ["A"]), "rule_BC": (...)}."""
    by_feat: dict[str, list[str]] = {}
    for s in STAGES:
        by_feat.setdefault(cfg["rule"]["score"][s], []).append(s)
    return {f"rule_{''.join(st)}": (f, st) for f, st in by_feat.items()}


def stage_rule(cfg: dict, stage: str) -> str:
    return next(i for i, (_, st) in rule_ids(cfg).items() if stage in st)


def labels(models: dict, cfg: dict) -> dict[str, str]:
    """Policy ID -> the label used in reports."""
    out = {APPROVE_ALL: "Approve everyone"}
    for i, (feat, st) in rule_ids(cfg).items():
        if i in models:
            where = f"stage {st[0]}" if len(st) == 1 else f"stages {', '.join(st)}"
            out[i] = f"Rule: {feat} ≥ {models[i].threshold:.3f} ({where})"
    out.update({f"scorecard_{s}": f"Scorecard, stage {s}" for s in STAGES if f"scorecard_{s}" in models})
    return out


# ------------------------------------------------------------------------------------------------------------- fit
def fit_baselines(train: Fold, cfg: dict, econ: Economics, selected: dict, shapes: dict, neutral) -> dict:
    """Fit every rule and scorecard on the training fold. Returns {policy ID: fitted model} (approve_all has none)."""
    models = {}
    for i, (feat, _) in rule_ids(cfg).items():
        models[i] = ScoreRule(feat, tuple(cfg["rule"]["grid_quantiles"]), cfg["rule"]["missing"]).fit(
            train.X, pd.Series(train.y, index=train.X.index), pd.Series(train.amount, index=train.X.index),
            econ.margin, econ.lgd)
    for s in STAGES:
        models[f"scorecard_{s}"] = Scorecard(cfg["scorecard"], shapes).fit(
            train.X, pd.Series(train.y, index=train.X.index), selected[s], neutral)
    return models


def decide(models: dict, X: pd.DataFrame, cutoff: float) -> dict[str, tuple[np.ndarray, np.ndarray | None]]:
    """{policy ID: (approve 0/1, predicted default or None)}. Scorecards approve below `cutoff`; rules keep their
    own threshold."""
    out = {APPROVE_ALL: (np.ones(len(X)), None)}
    for i, m in models.items():
        if isinstance(m, ScoreRule):
            out[i] = (np.asarray(m.approve(X), dtype=float), None)
        else:
            p = m.predict_proba(X)
            out[i] = ((p < cutoff).astype(float), p)
    return out


# -------------------------------------------------------------------------------------------------------- metrics
def policy_metrics(approve, y, amount, m_term, econ, pd_hat=None) -> dict:
    a = np.asarray(approve, dtype=bool)
    out = {"declined": 1 - a.mean(), "declined_principal": 1 - np.average(a, weights=amount),
           "default_approved": y[a].mean() if a.any() else np.nan,
           "default_approved_amount": np.average(y[a], weights=amount[a]) if a.any() else np.nan,
           "profit_unit": profit_per_1000(a, y, np.ones(len(y)), econ.margin, econ.lgd),
           "profit_amount": profit_per_1000(a, y, amount, econ.margin, econ.lgd),
           "profit_term": profit_per_1000(a, y, amount, m_term, econ.lgd)}
    if pd_hat is not None:
        out.update({"roc_auc": roc_auc_score(y, pd_hat), "pr_auc": average_precision_score(y, pd_hat),
                    "brier": brier_score_loss(y, pd_hat), "mean_pd": float(np.mean(pd_hat))})
    return {k: float(v) for k, v in out.items()}


def slice_metrics(approve, y, amount, audit: pd.DataFrame, econ) -> dict:
    a = np.asarray(approve, dtype=bool)
    out = {}
    th = audit.THIN_FILE.to_numpy(dtype=bool)
    for name, m in {"thin_file": th, "with_record": ~th}.items():
        out[name] = {"applicants": int(m.sum()), "approved": float(a[m].mean()),
                     "default_approved": float(y[m & a].mean()) if (m & a).any() else float("nan"),
                     "observed_default": float(y[m].mean()),
                     "profit_amount": profit_per_1000(a[m], y[m], amount[m], econ.margin, econ.lgd)}
    out["thin_approval_ratio"] = out["thin_file"]["approved"] / out["with_record"]["approved"]
    repay = y == 0
    for col in ["GENDER", "AGE_BAND"]:
        g = audit[col].to_numpy()
        levels = [v for v in pd.unique(g) if isinstance(v, str)]
        appr = {v: float(a[g == v].mean()) for v in levels}
        appr_repay = {v: float(a[(g == v) & repay].mean()) for v in levels}
        out[col.lower()] = {"approval": appr, "approval_among_repayers": appr_repay,
                            "approval_ratio": min(appr.values()) / max(appr.values()),
                            "repayer_ratio": min(appr_repay.values()) / max(appr_repay.values())}
    return out


def gates(results: dict, slices: dict, lifts: dict, targets: dict) -> dict:
    """Each policy against the targets: D12 lift, D13 default rate, D72 thin-file guardrails, D73 / D15 fairness."""
    base_thin = slices[APPROVE_ALL]["thin_file"]["profit_amount"]
    out = {}
    for i, m in results.items():
        if i == APPROVE_ALL:
            continue
        sl, lift = slices[i], lifts[(i, APPROVE_ALL)]
        out[i] = {
            "lift_d12": bool(lift[0] >= targets["min_lift"]),
            "default_d13": bool(m["default_approved"] <= targets["max_default_approved"]),
            "thin_profit_d72": bool(sl["thin_file"]["profit_amount"] >= base_thin),
            "thin_ratio_d72": bool(sl["thin_approval_ratio"] >= targets["min_thin_approval_ratio"]),
            "gender_d15": bool(sl["gender"]["repayer_ratio"] >= targets["min_repayer_ratio"]),
            "age_d73": bool(sl["age_band"]["repayer_ratio"] >= targets["min_repayer_ratio"]),
        }
        out[i]["all"] = all(out[i].values())
    return out


def sensitivity(models: dict, valid: Fold, grid: dict) -> list[dict]:
    """D71: profit of every policy over a margin x LGD grid. Scorecards move their cutoff to each break-even; rules
    keep the threshold fitted at the central economics. Gain is in profit per 1,000 of principal; the relative lift
    is undefined (None) where approving everyone does not make money."""
    preds = decide(models, valid.X, cutoff=1.0)          # predictions only; approvals are recomputed per cell
    rows = []
    for margin in grid["margin"]:
        for lgd in grid["lgd"]:
            be = margin / (margin + lgd)
            prof = {}
            for i, (a, p) in preds.items():
                appr = a if p is None else (p < be).astype(float)
                prof[i] = profit_per_1000(appr.astype(bool), valid.y, valid.amount, margin, lgd)
            base = prof[APPROVE_ALL]
            rows.append({"margin": margin, "lgd": lgd, "break_even": be, "approve_all_profit": base,
                         "gain": {i: v - base for i, v in prof.items() if i != APPROVE_ALL},
                         "lift": {i: (v / base - 1 if base > 0 else None) for i, v in prof.items() if i != APPROVE_ALL}})
    return rows


def reason_stats(sc: Scorecard, declined: pd.DataFrame, maps: tuple, cfg: dict) -> dict:
    groups, shown, missing_to = maps
    rs = sc.reasons(declined, groups, shown, missing_to, cfg["reasons_per_decline"], cfg.get("reason_reference", "median"))
    n = max(len(rs), 1)
    counts = pd.Series([g for lst in rs.reasons for g in lst], dtype=object).value_counts()
    lost = rs.hidden_loss.sum() + rs.shown_loss.sum()
    return {"reference": cfg.get("reason_reference", "median"), "declines": int(len(rs)),
            "with_a_shown_reason": float((rs.reasons.str.len() > 0).mean()) if len(rs) else float("nan"),
            "mean_shown_reasons": float(rs.reasons.str.len().mean()) if len(rs) else float("nan"),
            "largest_loss_hidden": float(rs.largest_is_hidden.mean()) if len(rs) else float("nan"),
            "hidden_share_of_lost_points": float(rs.hidden_loss.sum() / lost) if lost > 0 else float("nan"),
            "group_shares": (counts / n).round(4).to_dict()}


def evaluate(models: dict, train: Fold, valid: Fold, econ: Economics, cfg: dict, maps: tuple) -> dict:
    """Score every policy on the validation fold; nothing here refits a model."""
    pol = decide(models, valid.X, econ.break_even)
    m_term = term_margin(valid.X.CREDIT_TERM.to_numpy(), econ.margin)
    results = {i: policy_metrics(a, valid.y, valid.amount, m_term, econ, p) for i, (a, p) in pol.items()}
    slices = {i: slice_metrics(a, valid.y, valid.amount, valid.audit, econ) for i, (a, _) in pol.items()}

    details = {}
    th = valid.audit.THIN_FILE.to_numpy(dtype=bool)
    for i, m in models.items():
        if isinstance(m, ScoreRule):
            details[i] = {"feature": m.feature, "threshold": float(m.threshold),
                          "train_quantile": float((train.X[m.feature] < m.threshold).mean())}
            continue
        p = pol[i][1]
        deciles = pd.qcut(p, 10, labels=False, duplicates="drop")
        calib = pd.DataFrame({"pred": p, "obs": valid.y, "d": deciles}).groupby("d").agg(
            pred=("pred", "mean"), obs=("obs", "mean"))
        details[i] = {
            "features_in": len(m.features) + len(m.removed), "features_kept": m.features, "removed": m.removed,
            "coef": m.coef.round(3).to_dict(), "vif_max": float(m.vif.max()),
            "train_roc_auc": float(roc_auc_score(train.y, m.predict_proba(train.X))),
            "calibration_deciles": calib.round(4).to_dict(orient="list"),
            "thin_file_pred": float(p[th].mean()) if th.any() else float("nan"),
            "thin_file_obs": float(valid.y[th].mean()) if th.any() else float("nan"),
            "ece": float((calib.pred - calib.obs).abs().mean()),
            "reasons": reason_stats(m, valid.X[p >= econ.break_even], maps, cfg["scorecard"]),
            "score_range": [float(m.points(valid.X).sum(axis=1).quantile(q)) for q in (0.01, 0.5, 0.99)],
        }

    contrib = {i: contributions(a, valid.y, valid.amount, econ.margin, econ.lgd) for i, (a, _) in pol.items()}
    pairs = [(i, APPROVE_ALL) for i in pol if i != APPROVE_ALL]
    pairs += [("scorecard_B", "scorecard_A"), ("scorecard_C", "scorecard_B"),
              ("scorecard_C", stage_rule(cfg, "C")), ("scorecard_A", stage_rule(cfg, "A"))]
    pairs = [(a, b) for a, b in pairs if a in pol and b in pol]
    ev = cfg["evaluation"]
    lifts = paired_bootstrap_lift(contrib, pairs, ev["bootstrap_reps"], ev["seed"])
    return {"labels": labels(models, cfg), "results": results, "slices": slices, "details": details,
            "gates": gates(results, slices, lifts, cfg["targets"]),
            "sensitivity": sensitivity(models, valid, cfg["sensitivity"]),
            "lifts": [{"policy": a, "reference": b, "lift": v[0], "low": v[1], "high": v[2]} for (a, b), v in lifts.items()]}


# ------------------------------------------------------------------------------------------------------------- run
def run(processed: Path = PROCESSED, config: Path = CONFIG, reports: Path = Path("reports"),
        models_dir: Path = Path("data/models")) -> dict:
    cfg = yaml.safe_load(Path(config).read_text())
    econ = Economics.load()
    manifest = json.loads(Path(FEATURE_MANIFEST).read_text())
    selected = json.loads(Path("configs/selected_features.json").read_text())["selected"]
    sel_cfg = yaml.safe_load(Path("configs/feature_selection.yaml").read_text())["no_record"]
    maps = reason_maps(yaml.safe_load(Path("configs/reason_codes.yaml").read_text()), manifest)
    shapes = pd.read_csv(cfg["scorecard"]["monotone_from"]).set_index("feature").monotone.to_dict()

    split = load_split(processed)
    X = load_stage("C", processed)
    audit = load_stage("audit", processed)
    tr, va = split.index[split.fold == "train"], split.index[split.fold == "valid"]
    y = split.TARGET.astype(int)
    train = Fold(X.loc[tr], y.loc[tr].to_numpy(), X.loc[tr, "AMT_CREDIT"].to_numpy(dtype="float64"))
    valid = Fold(X.loc[va], y.loc[va].to_numpy(), X.loc[va, "AMT_CREDIT"].to_numpy(dtype="float64"), audit.loc[va])

    models = fit_baselines(train, cfg, econ, selected, shapes, neutral_rule(sel_cfg, manifest))
    r = evaluate(models, train, valid, econ, cfg, maps)
    for s in STAGES:
        models[f"scorecard_{s}"].points_table().to_csv(Path(reports) / f"scorecard_points_{s}.csv", index=False,
                                                         float_format="%.4f")
    Path(models_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(models_dir) / "baselines.pkl", "wb") as fh:
        pickle.dump(models, fh)
    return {"economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": econ.break_even},
            "rows": {"train": int(len(tr)), "valid": int(len(va))},
            "features_C_sha256": manifest["files"]["features_C"]["sha256"], "targets": cfg["targets"], **r}


# -------------------------------------------------------------------------------------------------------- report
def _pct(x, d=1):
    return f"{100 * x:.{d}f}%"


def _flag(v: float) -> str:
    """A fairness ratio, in bold when under the D15 threshold of 0.8."""
    return f"**{v:.2f}**" if v < 0.8 else f"{v:.2f}"


def _ok(b: bool) -> str:
    return "yes" if b else "**no**"


def write_markdown(r: dict, path: Path, points: pd.DataFrame) -> None:
    """The report. `points` is the stage C points table (reports/scorecard_points_C.csv)."""
    res, det, sl, lab, tg = r["results"], r["details"], r["slices"], r["labels"], r["targets"]
    lift = {(x["policy"], x["reference"]): x for x in r["lifts"]}
    base = res[APPROVE_ALL]
    e = r["economics"]
    L = ["# Phase 4 baselines (validation fold)", "",
         "*Generated by `make baselines` (`credit_risk.models.baselines`); do not edit by hand. Settings: "
         "`configs/baselines.yaml`; numbers: `reports/baselines.json`; scorecard points: `reports/scorecard_points_{A,B,C}.csv`. "
         f"Fitted on the {r['rows']['train']:,} training-fold applicants, scored once on the {r['rows']['valid']:,} "
         "validation-fold applicants. The test fold is not read (D20, D63).*", "",
         "**What it answers:** how much money today's practice and two simple policies make, so that every later model "
         "is judged in money against them (D03, D12). Every policy approves an application when its predicted "
         f"probability of default is below the break-even {_pct(e['break_even'])} (margin {e['margin']:.0%}, loss given "
         f"default {e['lgd']:.0%}; D10). Profit is per 1,000 of principal applied for (D54); every lift has a paired "
         "bootstrap 95% interval over validation applicants (D70).", "",
         "## Results", "",
         "| Policy | ROC-AUC | Declined (applications / principal) | Default among approved (count / amount) | Profit per 1,000 of principal | Lift vs approve everyone [95% CI] | Unit-weighted lift | Term-scaled margin lift (E6) |",
         "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for i, m in res.items():
        auc = f"{m['roc_auc']:.3f}" if "roc_auc" in m else "—"
        if i == APPROVE_ALL:
            li, lu, lt = "—", "—", "—"
        else:
            x = lift[(i, APPROVE_ALL)]
            li = f"**{x['lift']:+.1%}** [{x['low']:+.1%}, {x['high']:+.1%}]"
            lu = f"{m['profit_unit'] / base['profit_unit'] - 1:+.1%}"
            lt = f"{m['profit_term'] / base['profit_term'] - 1:+.1%}"
        L.append(f"| {lab[i]} | {auc} | {_pct(m['declined'])} / {_pct(m['declined_principal'])} | "
                 f"{_pct(m['default_approved'], 2)} / {_pct(m['default_approved_amount'], 2)} | {m['profit_amount']:.1f} | {li} | {lu} | {lt} |")
    best = max((i for i in res if i != APPROVE_ALL), key=lambda i: res[i]["profit_amount"])
    bl = lift[(best, APPROVE_ALL)]
    L += ["", f"**Against the targets.** The best baseline, *{lab[best]}*, gains {bl['lift']:+.1%} over approving everyone "
          f"(95% CI {bl['low']:+.1%} to {bl['high']:+.1%}); the target for the final system is at least "
          f"{tg['min_lift']:+.0%} at the central economics (D12, kept by D71). Its default rate among approved loans is "
          f"{_pct(res[best]['default_approved'], 2)}, against the {_pct(tg['max_default_approved'])} limit (D13).", "",
          "## Gates (D12, D13, D72, D73)", "",
          "Every candidate in later phases is checked the same way. A baseline is not expected to pass them all; the "
          "table shows how far each simple policy gets.", "",
          f"| Policy | Lift ≥ {tg['min_lift']:.0%} (D12) | Default among approved ≤ {_pct(tg['max_default_approved'])} (D13) | "
          "Thin-file profit ≥ approve everyone's (D72) | Thin / record approval ratio ≥ "
          f"{tg['min_thin_approval_ratio']:.2f} (D72) | Gender ratio among repayers ≥ {tg['min_repayer_ratio']} (D15) | "
          f"Age ratio among repayers ≥ {tg['min_repayer_ratio']} (D73) |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    for i, g in r["gates"].items():
        s = sl[i]
        L.append(f"| {lab[i]} | {_ok(g['lift_d12'])} ({lift[(i, APPROVE_ALL)]['lift']:+.1%}) | "
                 f"{_ok(g['default_d13'])} ({_pct(res[i]['default_approved'], 2)}) | "
                 f"{_ok(g['thin_profit_d72'])} ({s['thin_file']['profit_amount']:.1f} vs "
                 f"{sl[APPROVE_ALL]['thin_file']['profit_amount']:.1f}) | {_ok(g['thin_ratio_d72'])} ({s['thin_approval_ratio']:.3f}) | "
                 f"{_ok(g['gender_d15'])} ({s['gender']['repayer_ratio']:.2f}) | {_ok(g['age_d73'])} ({s['age_band']['repayer_ratio']:.2f}) |")
    L += ["", "## What each step adds", "", "| Comparison | Profit lift [95% CI] |", "| --- | --- |"]
    for (a, b), x in lift.items():
        if b != APPROVE_ALL:
            L.append(f"| {lab[a]} over {lab[b]} | {x['lift']:+.1%} [{x['low']:+.1%}, {x['high']:+.1%}] |")
    sens = r["sensitivity"]
    pols = [i for i in res if i != APPROVE_ALL]
    L += ["", "## Economics sensitivity (D71)", "",
          "The margin and loss given default are placeholders (ADR 0002). Scorecards move their cutoff to each "
          "break-even; rules keep the threshold chosen at the central economics. *Gain* is extra profit per 1,000 of "
          "principal over approving everyone; the relative lift is shown in brackets where approving everyone makes "
          "money. The lift depends on the economics only through the break-even, and it is large where approving "
          "everyone barely breaks even, so the D12 target is read at the central economics and this table is reported "
          "beside it (D71).", "",
          "| Margin | LGD | Break-even | Approve everyone: profit | " + " | ".join(lab[i] for i in pols) + " |",
          "| --- | --- | --- | --- | " + " | ".join("---" for _ in pols) + " |"]
    for row in sens:
        cells = []
        for i in pols:
            lf = row["lift"][i]
            cells.append(f"{row['gain'][i]:+.1f}" + (f" ({lf:+.0%})" if lf is not None else " (n/a)"))
        star = " ◀ central" if abs(row["margin"] - e["margin"]) < 1e-9 and abs(row["lgd"] - e["lgd"]) < 1e-9 else ""
        L.append(f"| {row['margin']:.0%} | {row['lgd']:.0%} | {_pct(row['break_even'])} | "
                 f"{row['approve_all_profit']:.1f}{star} | " + " | ".join(cells) + " |")
    L += ["", "## Scorecards", "",
          "| Stage | Features selected / kept | Removed (reason) | Train ROC-AUC | Valid ROC-AUC | PR-AUC | Brier | Mean predicted vs observed default | Thin-file predicted vs observed | Calibration error (decile mean) | Score, 1st–50th–99th percentile |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for s in STAGES:
        i = f"scorecard_{s}"
        d, m = det[i], res[i]
        rem = "; ".join(f"`{f}` ({why})" for f, why in d["removed"]) or "none"
        L.append(f"| {s} | {d['features_in']} / {len(d['features_kept'])} | {rem} | {d['train_roc_auc']:.3f} | {m['roc_auc']:.3f} | "
                 f"{m['pr_auc']:.3f} | {m['brier']:.4f} | {_pct(m['mean_pd'], 2)} vs {_pct(base['default_approved'], 2)} | "
                 f"{_pct(d['thin_file_pred'], 2)} vs {_pct(d['thin_file_obs'], 2)} | {d['ece'] * 100:.2f} points | "
                 f"{' – '.join(f'{v:.0f}' for v in d['score_range'])} |")
    L += ["", "Scores use 600 points at good:bad odds of 50:1 and 20 points to double the odds; a higher score is safer.", "",
          "## Rules", "",
          "| Rule | Threshold (chosen on the training fold) | Training applicants below it |", "| --- | --- | --- |"]
    for i, d in det.items():
        if i.startswith("rule_"):
            L.append(f"| {lab[i]} | {d['threshold']:.3f} | {_pct(d['train_quantile'])} |")
    L += ["", "## Thin-file applicants (D30, D72)", "",
          "| Policy | Thin file: approved | Default among approved | Profit per 1,000 | With a bureau record: approved | Default among approved | Profit per 1,000 | Approval ratio, thin / record |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for i, x in sl.items():
        t, w = x["thin_file"], x["with_record"]
        L.append(f"| {lab[i]} | {_pct(t['approved'])} | {_pct(t['default_approved'], 2)} | {t['profit_amount']:.1f} | "
                 f"{_pct(w['approved'])} | {_pct(w['default_approved'], 2)} | {w['profit_amount']:.1f} | {x['thin_approval_ratio']:.3f} |")
    t0 = sl[APPROVE_ALL]["thin_file"]
    L += ["", f"Thin-file applicants: {t0['applicants']:,} in the validation fold, observed default "
          f"{_pct(t0['observed_default'], 2)}.", "",
          "## Fairness, measured (D15 as amended by D73; the audit is Phase 6)", "",
          "| Policy | Gender approval ratio | Gender ratio among people who repay | Age-band approval ratio (lowest / highest) | Age-band ratio among people who repay | Lowest-approval age band |",
          "| --- | --- | --- | --- | --- | --- |"]
    for i, x in sl.items():
        if i == APPROVE_ALL:
            continue
        g, a = x["gender"], x["age_band"]
        low = min(a["approval"], key=a["approval"].get)
        L.append(f"| {lab[i]} | {_flag(g['approval_ratio'])} | {_flag(g['repayer_ratio'])} | {_flag(a['approval_ratio'])} | "
                 f"{_flag(a['repayer_ratio'])} | {low} ({_pct(a['approval'][low])}) |")
    L += ["", "Ratios below 0.8 are in bold. The gate is the ratio among people who repay (D73): it compares applicants "
          "who would have repaid, so it is not driven by the difference in default rates between groups. The plain "
          "approval ratio is reported beside it. Phase 6 measures how much the age proxies (employment length, income "
          "type, document dates; D40, D74) drive the gap.", "",
          "## Decline reasons (stage C scorecard)", ""]
    rc = det["scorecard_C"]["reasons"]
    ref = "the median training applicant" if rc["reference"] == "median" else "each feature's best bin"
    L += [f"Points lost are measured against {ref} (D75), so a value held by most applicants is never cited. "
          f"Of {rc['declines']:,} declines, {_pct(rc['with_a_shown_reason'])} have at least one reason that may be shown, "
          f"{rc['mean_shown_reasons']:.1f} on average (up to 4, D16). For {_pct(rc['largest_loss_hidden'])} the largest "
          f"single loss of points is in the never-shown bureau group, and that group accounts for "
          f"{_pct(rc['hidden_share_of_lost_points'])} of all points lost by declined applicants"
          + (". Those declines need the Phase 7 rule of D53 (for example manual review)." if rc["largest_loss_hidden"] > 0
             else ", so in this scorecard no decline rests mainly on missing bureau history (D53)."), "",
          "| Reason group | Share of declines citing it |", "| --- | --- |",
          *[f"| {g} | {_pct(v)} |" for g, v in rc["group_shares"].items()], "",
          "## Stage C scorecard: points", "",
          "| Feature | Bin | Training rows | Default rate | Points |", "| --- | --- | --- | --- | --- |"]
    for row in points.itertuples():
        dr = "" if pd.isna(row.default_rate) else _pct(row.default_rate)
        L.append(f"| `{row.feature}` | {str(row.bin).replace('|', '/')} | {int(row.train_rows):,} | {dr} | {row.points:.0f} |")
    L += ["", "*NO_RECORD* is the neutral bin of applicants without a bureau record (D67); a *MISSING* bin with 0 rows or "
          "too few to estimate scores as neutral.", "",
          "## Limits", "",
          "- One validation fold; the test fold is scored once, at the end (Phase 6).",
          "- The economics are placeholders (ADR 0002); see the sensitivity table (D71). The term-scaled margin column is E6.",
          "- Approve or decline only, at the break-even cutoff; the manual-review band and the cutoff itself are Phase 7.",
          "- The label is payment difficulty, not write-off, and only granted loans have labels (reject inference)."]
    Path(path).write_text("\n".join(L) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Fit and score the Phase 4 baselines.")
    ap.add_argument("--processed", default=PROCESSED, type=Path)
    ap.add_argument("--reports", default=Path("reports"), type=Path)
    a = ap.parse_args(argv)
    r = run(a.processed, reports=a.reports)
    (a.reports / "baselines.json").write_text(json.dumps(r, indent=1, default=float) + "\n")
    write_markdown(r, a.reports / "baselines.md", pd.read_csv(a.reports / "scorecard_points_C.csv"))
    for i, m in r["results"].items():
        print(f"{r['labels'][i]:>45}: profit {m['profit_amount']:.1f}  declined {m['declined']:.1%}  AUC {m.get('roc_auc', float('nan')):.3f}")
    for x in r["lifts"]:
        print(f"  {x['policy']} vs {x['reference']}: {x['lift']:+.2%} [{x['low']:+.2%}, {x['high']:+.2%}]")
    for i, g in r["gates"].items():
        print(f"  gates {i}: {g}")


if __name__ == "__main__":
    main()
