"""Phase 4 baselines (D03): approve everyone, a one-rule external-score policy, and a WoE scorecard per stage.

Every model is fitted on the TRAINING fold and scored once on the VALIDATION fold (D20, D63); the test fold is not
read. Every policy approves or declines at the cost-based cutoff (D10): an application is approved when its predicted
probability of default is below the break-even margin / (margin + LGD) = 16.7%. Profit, the primary metric, is
amount-weighted (D54); every lift has a paired bootstrap 95% interval (D70).

Outputs: reports/baselines.md, reports/baselines.json, reports/scorecard_points_{A,B,C}.csv,
data/models/baselines.pkl (not committed: the fitted scorecards and rules, for later phases and the D22 fallback)
Usage: python -m credit_risk.models.baselines   (or: make baselines)
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from credit_risk.data.split import load_split
from credit_risk.evaluate.profit import Economics, contributions, paired_bootstrap_lift, profit_per_1000, term_margin
from credit_risk.features.build import load_stage
from credit_risk.models.rules import ScoreRule
from credit_risk.models.scorecard import Scorecard
from credit_risk.paths import FEATURE_MANIFEST, PROCESSED

CONFIG = Path("configs/baselines.yaml")
STAGES = ["A", "B", "C"]
APPROVE_ALL = "Approve everyone"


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
                     "default_approved": float(y[m & a].mean()), "observed_default": float(y[m].mean()),
                     "profit_amount": profit_per_1000(a[m], y[m], amount[m], econ.margin, econ.lgd)}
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


def run(processed: Path = PROCESSED, config: Path = CONFIG) -> dict:
    cfg = yaml.safe_load(Path(config).read_text())
    econ = Economics.load()
    manifest = json.loads(Path(FEATURE_MANIFEST).read_text())
    selected = json.loads(Path("configs/selected_features.json").read_text())["selected"]
    sel_cfg = yaml.safe_load(Path("configs/feature_selection.yaml").read_text())["no_record"]
    reasons_cfg = yaml.safe_load(Path("configs/reason_codes.yaml").read_text())
    shapes = pd.read_csv(cfg["scorecard"]["monotone_from"]).set_index("feature").monotone.to_dict()

    split = load_split(processed)
    X = load_stage("C", processed)
    audit = load_stage("audit", processed)
    tr, va = split.index[split.fold == "train"], split.index[split.fold == "valid"]
    y = split.TARGET.astype(int)
    Xtr, Xva, ytr, yva = X.loc[tr], X.loc[va], y.loc[tr], y.loc[va].to_numpy()
    amt_tr, amt_va = Xtr.AMT_CREDIT.astype("float64"), Xva.AMT_CREDIT.to_numpy(dtype="float64")
    m_term = term_margin(Xva.CREDIT_TERM.to_numpy(), econ.margin)

    blocks = manifest["blocks"]
    always = {f for b in sel_cfg["always_neutral_blocks"] for f in blocks[b]["features"]} - {sel_cfg["flag"]}
    if_missing = {f for b in sel_cfg["neutral_if_missing_blocks"] for f in blocks[b]["features"]} - {sel_cfg["flag"]}
    neutral = NeutralRule(sel_cfg["flag"], always, if_missing)
    groups, shown, missing_to = reason_maps(reasons_cfg, manifest)

    policies, details, models = {}, {}, {}
    policies[APPROVE_ALL] = (np.ones(len(va)), None)
    rules_done = {}
    for s in STAGES:
        feat = cfg["rule"]["score"][s]
        if feat not in rules_done:
            r = ScoreRule(feat, tuple(cfg["rule"]["grid_quantiles"]), cfg["rule"]["missing"]).fit(
                Xtr, ytr, amt_tr, econ.margin, econ.lgd)
            rules_done[feat] = r
            label = f"Rule: {feat} ≥ {r.threshold:.3f} (stage{'s B, C' if s == 'B' else ' ' + s})"
            policies[label] = (r.approve(Xva), None)
            details[label] = {"feature": feat, "threshold": r.threshold,
                              "train_quantile": float((Xtr[feat] < r.threshold).mean())}
            models[f"rule_{s}"] = r
    for s in STAGES:
        sc = Scorecard(cfg["scorecard"], shapes).fit(Xtr, ytr, selected[s], neutral)
        p = sc.predict_proba(Xva)
        label = f"Scorecard, stage {s}"
        policies[label] = ((p < econ.break_even).astype(float), p)
        ptr = sc.predict_proba(Xtr)
        th = audit.loc[va, "THIN_FILE"].to_numpy(dtype=bool)
        deciles = pd.qcut(p, 10, labels=False, duplicates="drop")
        calib = pd.DataFrame({"pred": p, "obs": yva, "d": deciles}).groupby("d").agg(pred=("pred", "mean"), obs=("obs", "mean"))
        details[label] = {
            "features_in": len(selected[s]), "features_kept": sc.features, "removed": sc.removed,
            "coef": sc.coef.round(3).to_dict(), "vif_max": float(sc.vif.max()),
            "train_roc_auc": float(roc_auc_score(ytr, ptr)),
            "calibration_deciles": calib.round(4).to_dict(orient="list"),
            "thin_file_pred": float(p[th].mean()), "thin_file_obs": float(yva[th].mean()),
            "ece": float((calib.pred - calib.obs).abs().mean()),
        }
        pts = sc.points_table()
        pts.to_csv(Path(f"reports/scorecard_points_{s}.csv"), index=False, float_format="%.4f")
        declined = Xva[p >= econ.break_even]
        rs = sc.reasons(declined, groups, shown, missing_to, cfg["scorecard"]["reasons_per_decline"])
        counts = pd.Series([g for lst in rs.reasons for g in lst]).value_counts()
        details[label]["reasons"] = {
            "declines": int(len(rs)), "with_a_shown_reason": float((rs.reasons.str.len() > 0).mean()),
            "mean_shown_reasons": float(rs.reasons.str.len().mean()),
            "largest_loss_hidden": float(rs.largest_is_hidden.mean()),
            "hidden_share_of_lost_points": float(rs.hidden_loss.sum() / (rs.hidden_loss.sum() + rs.shown_loss.sum())),
            "top_groups": (counts / len(rs)).round(3).head(8).to_dict()}
        details[label]["score_range"] = [float(sc.points(Xva).sum(axis=1).quantile(q)) for q in (0.01, 0.5, 0.99)]
        models[f"scorecard_{s}"] = sc

    results = {name: policy_metrics(a, yva, amt_va, m_term, econ, p) for name, (a, p) in policies.items()}
    slices = {name: slice_metrics(a, yva, amt_va, audit.loc[va], econ) for name, (a, _) in policies.items()}
    contrib = {name: contributions(a, yva, amt_va, econ.margin, econ.lgd) for name, (a, _) in policies.items()}
    rule_b = next(n for n in policies if n.startswith("Rule: EXT_SOURCE_MEAN"))
    pairs = [(n, APPROVE_ALL) for n in policies if n != APPROVE_ALL]
    pairs += [("Scorecard, stage B", "Scorecard, stage A"), ("Scorecard, stage C", "Scorecard, stage B"),
              ("Scorecard, stage C", rule_b), ("Scorecard, stage A", next(n for n in policies if n.startswith("Rule: EXT_SOURCE_12")))]
    ev = cfg["evaluation"]
    lifts = paired_bootstrap_lift(contrib, pairs, ev["bootstrap_reps"], ev["seed"])
    Path("data/models").mkdir(parents=True, exist_ok=True)
    with open("data/models/baselines.pkl", "wb") as fh:
        pickle.dump(models, fh)
    return {"economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": econ.break_even},
            "rows": {"train": int(len(tr)), "valid": int(len(va))},
            "features_C_sha256": manifest["files"]["features_C"]["sha256"],
            "results": results, "slices": slices, "details": details,
            "lifts": [{"policy": a, "reference": b, "lift": v[0], "low": v[1], "high": v[2]} for (a, b), v in lifts.items()]}


def _pct(x, d=1):
    return f"{100 * x:.{d}f}%"


def _flag(v: float) -> str:
    """A fairness ratio, in bold when under the D15 threshold of 0.8."""
    return f"**{v:.2f}**" if v < 0.8 else f"{v:.2f}"


def write_markdown(r: dict, path: Path) -> None:
    res, det, sl = r["results"], r["details"], r["slices"]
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
    for name, m in res.items():
        auc = f"{m['roc_auc']:.3f}" if "roc_auc" in m else "—"
        if name == APPROVE_ALL:
            li, lu, lt = "—", "—", "—"
        else:
            x = lift[(name, APPROVE_ALL)]
            li = f"**{x['lift']:+.1%}** [{x['low']:+.1%}, {x['high']:+.1%}]"
            lu = f"{m['profit_unit'] / base['profit_unit'] - 1:+.1%}"
            lt = f"{m['profit_term'] / base['profit_term'] - 1:+.1%}"
        L.append(f"| {name} | {auc} | {_pct(m['declined'])} / {_pct(m['declined_principal'])} | "
                 f"{_pct(m['default_approved'], 2)} / {_pct(m['default_approved_amount'], 2)} | {m['profit_amount']:.1f} | {li} | {lu} | {lt} |")
    best = max((n for n in res if n != APPROVE_ALL), key=lambda n: res[n]["profit_amount"])
    bl = lift[(best, APPROVE_ALL)]
    L += ["", f"**Against the targets.** The best baseline, *{best}*, gains {bl['lift']:+.1%} over approving everyone "
          f"(95% CI {bl['low']:+.1%} to {bl['high']:+.1%}); the target for the final system is at least +10% (D12). "
          f"Its default rate among approved loans is {_pct(res[best]['default_approved'], 2)}, against the 6.5% limit (D13).", "",
          "## What each step adds", "",
          "| Comparison | Profit lift [95% CI] |", "| --- | --- |"]
    for (a, b), x in lift.items():
        if b != APPROVE_ALL:
            L.append(f"| {a} over {b} | {x['lift']:+.1%} [{x['low']:+.1%}, {x['high']:+.1%}] |")
    L += ["", "## Scorecards", "",
          "| Stage | Features selected / kept | Removed (reason) | Train ROC-AUC | Valid ROC-AUC | PR-AUC | Brier | Mean predicted vs observed default | Thin-file predicted vs observed | Calibration error (decile mean) | Score, 1st–50th–99th percentile |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for s in STAGES:
        n = f"Scorecard, stage {s}"
        d, m = det[n], res[n]
        rem = "; ".join(f"`{f}` ({why})" for f, why in d["removed"]) or "none"
        L.append(f"| {s} | {d['features_in']} / {len(d['features_kept'])} | {rem} | {d['train_roc_auc']:.3f} | {m['roc_auc']:.3f} | "
                 f"{m['pr_auc']:.3f} | {m['brier']:.4f} | {_pct(m['mean_pd'], 2)} vs {_pct(base['default_approved'], 2)} | "
                 f"{_pct(d['thin_file_pred'], 2)} vs {_pct(d['thin_file_obs'], 2)} | {d['ece'] * 100:.2f} points | "
                 f"{' – '.join(f'{v:.0f}' for v in d['score_range'])} |")
    L += ["", "Scores use 600 points at good:bad odds of 50:1 and 20 points to double the odds; a higher score is safer.", "",
          "## Rules", "",
          "| Rule | Threshold (chosen on the training fold) | Training applicants below it |", "| --- | --- | --- |"]
    for n, d in det.items():
        if n.startswith("Rule"):
            L.append(f"| {n} | {d['threshold']:.3f} | {_pct(d['train_quantile'])} |")
    L += ["", "## Thin-file applicants (D30)", "",
          "| Policy | Thin file: approved | Default among approved | Profit per 1,000 | With a bureau record: approved | Default among approved | Profit per 1,000 |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    for n, x in sl.items():
        t, w = x["thin_file"], x["with_record"]
        L.append(f"| {n} | {_pct(t['approved'])} | {_pct(t['default_approved'], 2)} | {t['profit_amount']:.1f} | "
                 f"{_pct(w['approved'])} | {_pct(w['default_approved'], 2)} | {w['profit_amount']:.1f} |")
    t0 = sl[APPROVE_ALL]["thin_file"]
    L += ["", f"Thin-file applicants: {t0['applicants']:,} in the validation fold, observed default "
          f"{_pct(t0['observed_default'], 2)}.", "",
          "## Fairness, measured not judged (D15; the audit is Phase 6)", "",
          "| Policy | Gender approval ratio | Gender ratio among people who repay | Age-band approval ratio (lowest / highest) | Age-band ratio among people who repay | Lowest-approval age band |",
          "| --- | --- | --- | --- | --- | --- |"]
    for n, x in sl.items():
        if n == APPROVE_ALL:
            continue
        g, a = x["gender"], x["age_band"]
        low = min(a["approval"], key=a["approval"].get)
        L.append(f"| {n} | {_flag(g['approval_ratio'])} | {_flag(g['repayer_ratio'])} | {_flag(a['approval_ratio'])} | "
                 f"{_flag(a['repayer_ratio'])} | {low} ({_pct(a['approval'][low])}) |")
    L += ["", "The D15 threshold is 0.8 for each ratio; values below it are in bold. Age is a protected attribute here; "
          "Phase 6 measures how much the age proxies (employment length, income type, document dates; D40) drive the gap.", "",
          "## Decline reasons (stage C scorecard)", ""]
    rc = det["Scorecard, stage C"]["reasons"]
    L += [f"Of {rc['declines']:,} declines, {_pct(rc['with_a_shown_reason'])} have at least one reason that may be shown, "
          f"{rc['mean_shown_reasons']:.1f} on average (up to 4, D16). For {_pct(rc['largest_loss_hidden'])} the largest "
          f"single loss of points is in the never-shown bureau group, and that group accounts for "
          f"{_pct(rc['hidden_share_of_lost_points'])} of all points lost by declined applicants"
          + (". Those declines need the Phase 7 rule of D53 (for example manual review)." if rc["largest_loss_hidden"] > 0
             else ", so in this scorecard no decline rests mainly on missing bureau history (D53)."), "",
          "| Reason group | Share of declines citing it |", "| --- | --- |",
          *[f"| {g} | {_pct(v)} |" for g, v in rc["top_groups"].items()], "",
          "## Stage C scorecard: points", "",
          "| Feature | Bin | Training rows | Default rate | Points |", "| --- | --- | --- | --- | --- |"]
    pts = pd.read_csv("reports/scorecard_points_C.csv")
    for row in pts.itertuples():
        dr = "" if pd.isna(row.default_rate) else _pct(row.default_rate)
        L.append(f"| `{row.feature}` | {str(row.bin).replace('|', '/')} | {int(row.train_rows):,} | {dr} | {row.points:.0f} |")
    L += ["", "*NO_RECORD* is the neutral bin of applicants without a bureau record (D67); a *MISSING* bin with 0 rows or "
          "too few to estimate scores as neutral.", "",
          "## Limits", "",
          "- One validation fold; the test fold is scored once, at the end (Phase 6).",
          "- The economics are placeholders (ADR 0002); the term-scaled margin column is the E6 sensitivity.",
          "- Approve or decline only; the manual-review band is Phase 7.",
          "- The label is payment difficulty, not write-off, and only granted loans have labels (reject inference)."]
    path.write_text("\n".join(L) + "\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Fit and score the Phase 4 baselines.")
    ap.add_argument("--processed", default=PROCESSED, type=Path)
    ap.add_argument("--out-json", default=Path("reports/baselines.json"), type=Path)
    ap.add_argument("--out-md", default=Path("reports/baselines.md"), type=Path)
    a = ap.parse_args(argv)
    r = run(a.processed)
    a.out_json.write_text(json.dumps(r, indent=1, default=float) + "\n")
    write_markdown(r, a.out_md)
    for name, m in r["results"].items():
        print(f"{name:>45}: profit {m['profit_amount']:.1f}  declined {m['declined']:.1%}  AUC {m.get('roc_auc', float('nan')):.3f}")
    for x in r["lifts"]:
        print(f"  {x['policy']} vs {x['reference']}: {x['lift']:+.2%} [{x['low']:+.2%}, {x['high']:+.2%}]")


if __name__ == "__main__":
    main()
