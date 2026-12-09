"""Model screening on a sample of the training fold (ADR 0008, D85-D88): nine families with training curves, the best
three tuned, all compared on a hold-out that no choice reads.

    sample_rows  -> fitting rows (CV folds 0-2), early-stopping fold (CV fold 3), hold-out (CV fold 4), stratified
    run_model    -> one family with given settings: curve, chosen epoch, predictions on the early-stopping fold and
                    the hold-out (cached in data/models/screening/, keyed by everything that changes the fit)
    tune_family  -> Optuna study, mean 4-fold CV log-loss inside the 30,000 sample rows (resumable SQLite)
    evaluate     -> hold-out metrics and paired bootstrap profit lifts
    figures      -> training curves, tuning progress, tuned curves, hold-out comparison (reports/figures/screening/)
    write_markdown -> reports/screening.md

It is a screening, not a selection: the validation and test folds are not read, and what the results imply for the
final model is Phase 6's to judge.
Usage: python -m credit_risk.models.screen [--only defaults|tune|report]   (or: make screen)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split

from credit_risk.evaluate.profit import Economics, contributions, paired_bootstrap_lift, profit_per_1000
from credit_risk.models import zoo
from credit_risk.models.training import load_training_data

CONFIG = Path("configs/screening.yaml")
PHASE5 = Path("configs/phase5.yaml")
STORE = Path("data/models/screening")
FIGURES = Path("reports/figures/screening")
APPROVE_ALL = "approve_all"


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ----------------------------------------------------------------------------------------------------------- sample
def sample_rows(cv_fold: np.ndarray, y: np.ndarray, cfg: dict) -> dict[str, np.ndarray]:
    """Positions of the fitting rows, the early-stopping fold and the hold-out, each drawn within its CV fold and
    stratified on the outcome (D85). CV folds are person-grouped, so the three parts share no person."""
    s = cfg["sample"]

    def draw(fold: int, n: int) -> np.ndarray:
        idx = np.flatnonzero(cv_fold == fold)
        if n >= len(idx):
            return idx
        keep, _ = train_test_split(idx, train_size=n, stratify=y[idx], random_state=cfg["seed"])
        return np.sort(keep)

    fit = np.sort(np.concatenate([draw(f, s["fit_per_fold"]) for f in s["fit_folds"]]))
    return {"fit": fit, "es": draw(s["es_fold"], s["fit_per_fold"]), "hold": draw(s["holdout_fold"], s["holdout"])}


# ------------------------------------------------------------------------------------------------------------ models
def settings(name: str, cfg: dict, tuned: dict | None = None) -> dict:
    return {**cfg["families"][name]["defaults"], **(tuned or {})}


def _fit_key(name, params, cfg, fingerprints) -> str:
    return _key(name, params, cfg["seed"], cfg["threads"], cfg["sample"], cfg["boosting"], cfg["epochs"],
                cfg["forest"], fingerprints)


def run_model(name: str, params: dict, cfg: dict, X: pd.DataFrame, y: np.ndarray, idx: dict, fingerprints: dict,
              tag: str, store: Path | None = STORE) -> dict:
    """Fit on the fitting rows, stop on the early-stopping fold, record the curve with the hold-out. Cached."""
    key = _fit_key(name, params, cfg, fingerprints)
    path = Path(store) / f"{tag}_{name}.pkl" if store is not None else None
    if path is not None and path.exists():
        with open(path, "rb") as fh:
            res = pickle.load(fh)
        if res.get("key") == key:
            return res
    f, e, h = idx["fit"], idx["es"], idx["hold"]
    fitted = zoo.fit_family(name, params, X.iloc[f], y[f], X.iloc[e], y[e], cfg["seed"], cfg, X.iloc[h], y[h])
    res = {"key": key, "family": name, "tag": tag, "params": params, "curve": asdict(fitted.curve),
           "es_logloss": fitted.es_logloss, "seconds": fitted.seconds,
           "p_es": np.asarray(fitted.predict(X.iloc[e]), dtype=float),
           "p_hold": np.asarray(fitted.predict(X.iloc[h]), dtype=float)}
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            pickle.dump(res, fh)
    return res


# ------------------------------------------------------------------------------------------------------------ tuning
def suggest(trial, space: dict) -> dict:
    """[low, high] or [low, high, "log"] is a range (integer bounds give an integer); any other list is a choice."""
    out = {}
    for name, spec in space.items():
        is_range = (len(spec) == 2 and all(isinstance(v, (int, float)) for v in spec)) or \
                   (len(spec) == 3 and spec[2] == "log")
        if is_range:
            lo, hi, *rest = spec
            log = bool(rest)
            if isinstance(lo, int) and isinstance(hi, int):
                out[name] = trial.suggest_int(name, lo, hi, log=log)
            else:
                out[name] = trial.suggest_float(name, float(lo), float(hi), log=log)
        else:
            out[name] = json.loads(trial.suggest_categorical(name, [json.dumps(v) for v in spec]))
    return out


def cv_logloss(name: str, params: dict, cfg: dict, X: pd.DataFrame, y: np.ndarray, cv_fold: np.ndarray,
               idx: dict) -> float:
    """Mean log-loss over the four sample folds: each in turn is the early-stopping fold of a fit on the others."""
    rows = np.concatenate([idx["fit"], idx["es"]])
    folds = cfg["sample"]["fit_folds"] + [cfg["sample"]["es_fold"]]
    losses = []
    for k in folds:
        f, e = rows[cv_fold[rows] != k], rows[cv_fold[rows] == k]
        losses.append(zoo.fit_family(name, params, X.iloc[f], y[f], X.iloc[e], y[e], cfg["seed"], cfg).es_logloss)
    return float(np.mean(losses))


def tune_family(name: str, cfg: dict, X, y, cv_fold, idx, storage: str, n_trials: int | None = None,
                time_budget: float | None = None):
    """Run trials until the study has `n_trials` (default: the config's) finished ones. With `time_budget` (seconds),
    stop before a trial that would overrun it, judged by the longest trial so far; the study resumes next time."""
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    tc = cfg["tuning"]
    study = optuna.create_study(study_name=f"screen_{name}", storage=storage, load_if_exists=True, direction="minimize")
    for t in study.trials:
        if t.state == optuna.trial.TrialState.RUNNING:
            study._storage.set_trial_state_values(t._trial_id, optuna.trial.TrialState.FAIL)

    def done():
        return [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]
    start = time.time()
    longest = max([t.user_attrs.get("seconds", 0.0) for t in done()] + [0.0])
    while len(done()) < (n_trials or tc["trials"]):
        if time_budget is not None and time.time() - start + 1.2 * longest > time_budget:
            break
        n = len(done())
        study.sampler = optuna.samplers.TPESampler(seed=cfg["seed"] + n, n_startup_trials=tc["startup_trials"])
        trial = study.ask()
        params = settings(name, cfg, suggest(trial, tc["search"][name]))
        t = time.time()
        v = cv_logloss(name, params, cfg, X, y, cv_fold, idx)
        trial.set_user_attr("seconds", time.time() - t)
        study.tell(trial, v)
        longest = max(longest, time.time() - t)
        print(f"  {name} trial {n:>2}: CV log-loss {v:.5f} ({time.time() - t:.0f}s)", flush=True)
    return study


def study_record(study, name: str, cfg: dict) -> dict:
    import optuna
    trials = [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]
    trials.sort(key=lambda t: t.number)
    values = [t.value for t in trials]
    return {"family": name, "trials": len(trials), "values": values,
            "best_so_far": list(np.minimum.accumulate(values)), "best_trial": study.best_trial.number,
            "best_cv_logloss": study.best_value,
            "params": settings(name, cfg, _decode(study.best_trial.params, cfg, name))}


def _decode(params: dict, cfg: dict, name: str) -> dict:
    """Optuna stores choices as their JSON strings; turn them back into values."""
    space = cfg["tuning"]["search"][name]
    out = {}
    for k, v in params.items():
        spec = space[k]
        is_choice = not ((len(spec) == 2 and all(isinstance(s, (int, float)) for s in spec)) or
                         (len(spec) == 3 and spec[2] == "log"))
        out[k] = json.loads(v) if is_choice and isinstance(v, str) else v
    return out


# --------------------------------------------------------------------------------------------------------- evaluate
def evaluate(results: dict, y_h: np.ndarray, amount_h: np.ndarray, econ: Economics, cfg: dict) -> dict:
    """Hold-out metrics of every model and paired bootstrap profit lifts (D88)."""
    be = econ.break_even
    metrics, contrib = {}, {APPROVE_ALL: contributions(np.ones(len(y_h)), y_h, amount_h, econ.margin, econ.lgd)}
    base = profit_per_1000(np.ones(len(y_h), bool), y_h, amount_h, econ.margin, econ.lgd)
    for mid, r in results.items():
        p = r["p_hold"]
        a = p < be
        metrics[mid] = {"logloss": zoo.logloss(y_h, p), "roc_auc": float(roc_auc_score(y_h, p)),
                        "pr_auc": float(average_precision_score(y_h, p)), "brier": float(brier_score_loss(y_h, p)),
                        "mean_pred": float(p.mean()), "declined": float(1 - a.mean()),
                        "profit": profit_per_1000(a, y_h, amount_h, econ.margin, econ.lgd),
                        "es_logloss": r["es_logloss"], "seconds": r["seconds"], "best": r["curve"]["best"],
                        "unit": r["curve"]["unit"]}
        contrib[mid] = contributions(a.astype(float), y_h, amount_h, econ.margin, econ.lgd)
    ref = f"default:{cfg['evaluation']['reference']}"
    pairs = [(m, APPROVE_ALL) for m in results] + [(m, ref) for m in results if m != ref and ref in results]
    lifts = paired_bootstrap_lift(contrib, pairs, cfg["evaluation"]["bootstrap_reps"], cfg["seed"])
    return {"approve_all_profit": base, "observed_default": float(y_h.mean()), "metrics": metrics,
            "lifts": [{"policy": a, "reference": b, "lift": v[0], "low": v[1], "high": v[2]} for (a, b), v in lifts.items()]}


# ---------------------------------------------------------------------------------------------------------- figures
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = {"fit": "#257de0", "es": "#f47230", "hold": "#00b894"}           # categorical slots 1-3, validated all-pairs
NAMES = {"fit": "fitting rows", "es": "early-stopping fold", "hold": "hold-out"}


def _style(ax):
    ax.set_facecolor("white")
    ax.grid(True, color=GRID, linewidth=0.8, linestyle="-")
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#bdbdbd")
        ax.spines[s].set_linewidth(0.8)
    ax.tick_params(colors=INK2, labelsize=8, length=0)


def _end_labels(ax, items, x_end, ylim):
    """Direct labels at the right end of each line, nudged apart so they never overlap."""
    gap = (ylim[1] - ylim[0]) * 0.07
    items = sorted(items, key=lambda t: t[1])
    placed = []
    for name, yv in items:
        yv = min(max(yv, ylim[0]), ylim[1])
        if placed and yv - placed[-1] < gap:
            yv = placed[-1] + gap
        placed.append(yv)
        ax.text(x_end, yv, " " + name, color=INK2, fontsize=7, va="center", ha="left", clip_on=False)


def _curve_panel(ax, c: dict, title: str, no_model: float | None = None):
    _style(ax)
    keys = [k for k in ("fit", "es", "hold") if c[k]]
    x = np.asarray(c["x"])
    vals = np.concatenate([np.asarray(c[k]) for k in keys])
    start = max(1, int(len(x) * 0.08))                                   # zoom past the first steps
    tail = np.concatenate([np.asarray(c[k])[start:] for k in keys]) if len(x) > 3 else vals
    lo, hi = float(tail.min()), float(tail.max())
    pad = (hi - lo) * 0.08 or 0.01
    ylim = (lo - pad, hi + pad)
    for k in keys:
        ax.plot(x, c[k], color=SERIES[k], linewidth=2, solid_capstyle="round", solid_joinstyle="round", label=NAMES[k])
    ax.axvline(c["best"], color="#9e9e9e", linewidth=1)
    if no_model is not None and c["metric"] == "log-loss" and ylim[0] <= no_model <= ylim[1]:
        ax.axhline(no_model, color="#bdbdbd", linewidth=1)
        ax.text(x.min(), no_model, "  no model (predict the average)", color=INK2, fontsize=6, va="bottom", ha="left")
    ax.text(c["best"], ylim[1], f" chosen: {c['best']:,}", color=INK2, fontsize=7, va="top", ha="left")
    ax.set_ylim(*ylim)
    ax.set_xlim(x.min(), x.max())
    ax.set_title(title, fontsize=9, color=INK, loc="left")
    cut = vals.max() > ylim[1]
    ax.set_xlabel(c["unit"] + (" (axis zoomed: the first steps are above it)" if cut else ""), fontsize=8, color=INK2)
    ax.set_ylabel(c["metric"], fontsize=8, color=INK2)
    _end_labels(ax, [(NAMES[k].split()[0] if k != "es" else "early-stop", c[k][-1]) for k in keys], x.max(), ylim)


def figures(r: dict, results: dict, studies: dict, cfg: dict, out: Path = FIGURES) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    out.mkdir(parents=True, exist_ok=True)
    label = {k: v["label"] for k, v in cfg["families"].items()}
    files = []
    legend = [Line2D([0], [0], color=SERIES[k], linewidth=2, label=NAMES[k]) for k in ("fit", "es", "hold")]

    def grid_of(ids, title, fname, ncols):
        n = len(ids)
        nrows = int(np.ceil(n / ncols))
        fig, axes = plt.subplots(nrows, ncols, figsize=(4.2 * ncols, 3.1 * nrows), squeeze=False)
        for ax, mid in zip(axes.flat, ids, strict=False):
            res = results[mid]
            m = r["metrics"][mid]
            _curve_panel(ax, res["curve"], f"{label[res['family']]} — hold-out log-loss {m['logloss']:.4f}",
                         r.get("no_model", {}).get("hold"))
        for ax in list(axes.flat)[n:]:
            ax.axis("off")
        fig.legend(handles=legend, loc="upper right", ncol=3, frameon=False, fontsize=8, labelcolor=INK2)
        fig.suptitle(title, x=0.01, ha="left", fontsize=11, color=INK)
        fig.tight_layout(rect=(0, 0, 0.97, 0.94))
        fig.savefig(out / fname, dpi=140, facecolor="white")
        plt.close(fig)
        files.append(str(out / fname))

    defaults = [f"default:{f}" for f in cfg["families"] if f"default:{f}" in results]
    grid_of(defaults, "Training curves at default settings (sample of the training fold; validation and test unread)",
            "curves_default.png", 4)
    tuned = [m for m in results if m.startswith("tuned:")]
    if tuned:
        grid_of(tuned, "Training curves after tuning", "curves_tuned.png", len(tuned))
        fig, ax = plt.subplots(figsize=(7.5, 3.6))
        _style(ax)
        cols = ["#257de0", "#f47230", "#00b894"]
        lo, hi = np.inf, -np.inf
        ends = []
        for col, (name, s) in zip(cols, studies.items(), strict=False):
            x = np.arange(1, len(s["best_so_far"]) + 1)
            ax.plot(x, s["values"], linestyle="none", marker="o", markersize=4, color=col, alpha=0.35)
            ax.plot(x, s["best_so_far"], color=col, linewidth=2, label=label[name])
            lo, hi = min(lo, min(s["best_so_far"])), max(hi, max(s["best_so_far"]))
            ends.append((label[name], s["best_so_far"][-1]))
        pad = (hi - lo) * 0.25 or 0.002
        ax.set_ylim(lo - pad, hi + pad * 2)
        ax.set_xlim(1, max(len(s["values"]) for s in studies.values()))
        _end_labels(ax, ends, ax.get_xlim()[1], ax.get_ylim())
        from matplotlib.ticker import MaxNLocator
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_xlabel("trial", fontsize=8, color=INK2)
        ax.set_ylabel("4-fold CV log-loss (line: best so far)", fontsize=8, color=INK2)
        ax.legend(frameon=False, fontsize=8, labelcolor=INK2, loc="upper right")
        ax.set_title("Tuning progress of the three best families (dots: each trial; some trials sit above the frame)",
                     fontsize=9, color=INK, loc="left")
        fig.tight_layout(rect=(0, 0, 0.93, 1))
        fig.savefig(out / "tuning.png", dpi=140, facecolor="white")
        plt.close(fig)
        files.append(str(out / "tuning.png"))
    # hold-out comparison: profit lift over approving everyone with 95% intervals
    lift = {x["policy"]: x for x in r["lifts"] if x["reference"] == APPROVE_ALL}
    order = sorted(lift, key=lambda m: lift[m]["lift"])
    fig, ax = plt.subplots(figsize=(7.5, 0.34 * len(order) + 1.2))
    _style(ax)
    ax.grid(True, axis="x", color=GRID, linewidth=0.8)
    ax.grid(False, axis="y")
    for i, m in enumerate(order):
        x = lift[m]
        col = "#f47230" if m.startswith("tuned:") else "#257de0"
        ax.plot([100 * x["low"], 100 * x["high"]], [i, i], color=col, linewidth=2, solid_capstyle="round")
        ax.plot([100 * x["lift"]], [i], marker="o", markersize=8, color=col, markeredgecolor="white", markeredgewidth=2)
        ax.text(100 * x["high"], i, f"  {100 * x['lift']:+.1f}%", va="center", fontsize=7, color=INK2)
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([("tuned " if m.startswith("tuned:") else "") + label[m.split(":")[1]] for m in order],
                       fontsize=8, color=INK)
    ax.axvline(0, color="#9e9e9e", linewidth=1)
    ax.set_xlabel("profit lift over approving everyone, hold-out, % (bar: 95% interval)", fontsize=8, color=INK2)
    ax.legend(handles=[Line2D([0], [0], color="#257de0", marker="o", linewidth=2, label="default settings"),
                       Line2D([0], [0], color="#f47230", marker="o", linewidth=2, label="tuned")],
              frameon=False, fontsize=8, labelcolor=INK2, loc="lower right")
    ax.set_title(f"Hold-out comparison ({len(results)} models, 15,000 applicants)", fontsize=9, color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(out / "holdout.png", dpi=140, facecolor="white")
    plt.close(fig)
    files.append(str(out / "holdout.png"))
    return files


# ----------------------------------------------------------------------------------------------------------- report
def write_markdown(r: dict, path: Path, cfg: dict) -> None:
    label = {k: v["label"] for k, v in cfg["families"].items()}
    M = r["metrics"]
    lift = {(x["policy"], x["reference"]): x for x in r["lifts"]}
    ref = f"default:{cfg['evaluation']['reference']}"

    def name(m):
        return ("Tuned " if m.startswith("tuned:") else "") + label[m.split(":")[1]]
    s = r["sizes"]
    L = ["# Model screening on a sample (ADR 0008)", "",
         "*Generated by `make screen` (`credit_risk.models.screen`); do not edit by hand. Settings: "
         "`configs/screening.yaml`; numbers: `reports/screening.json`; figures: `reports/figures/screening/`. "
         f"Sample of the training fold: {s['fit']:,} fitting rows (CV folds 0–2), a {s['es']:,}-row early-stopping fold "
         f"(CV fold 3) and a {s['hold']:,}-row hold-out (CV fold 4) that no choice reads. The validation and test folds "
         "are not read. This is a screening, not a selection: what it means for the final model is for Phase 6.*", "",
         "## Hold-out results", "",
         f"Profit at the break-even cutoff ({100 * r['economics']['break_even']:.1f}%), per 1,000 of principal; approving "
         f"everyone earns {r['approve_all_profit']:.1f} on this hold-out (observed default "
         f"{100 * r['observed_default']:.2f}%). Intervals are paired bootstrap 95% over hold-out applicants. For scale: "
         f"predicting the average default rate of the fitting rows for everyone (no model) gives a log-loss of "
         f"{r['no_model']['es']:.4f} on the early-stopping fold and {r['no_model']['hold']:.4f} on the hold-out.", "",
         "| Model | Stopped at | Early-stopping log-loss | Hold-out log-loss | ROC-AUC | PR-AUC | Brier | Declined | Profit per 1,000 | Lift vs approve everyone [95% CI] | vs default LightGBM [95% CI] | Fit time |",
         "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for m in sorted(M, key=lambda k: M[k]["logloss"]):
        x = M[m]
        a = lift[(m, APPROVE_ALL)]
        b = lift.get((m, ref))
        vs = f"{b['lift']:+.1%} [{b['low']:+.1%}, {b['high']:+.1%}]" if b else "—"
        L.append(f"| {name(m)} | {x['best']:,} {x['unit']}{'s' if x['best'] != 1 and not x['unit'].endswith('s') else ''} | "
                 f"{x['es_logloss']:.4f} | **{x['logloss']:.4f}** | {x['roc_auc']:.4f} | {x['pr_auc']:.4f} | "
                 f"{x['brier']:.4f} | {100 * x['declined']:.1f}% | {x['profit']:.1f} | "
                 f"{a['lift']:+.1%} [{a['low']:+.1%}, {a['high']:+.1%}] | {vs} | {x['seconds']:.0f} s |")
    L += ["", "Sorted by hold-out log-loss. *Stopped at*: the epoch, round or number of trees chosen on the early-stopping "
          "fold. Fit time includes recording the curves.", "",
          "![Hold-out comparison](figures/screening/holdout.png)", "",
          "## Training curves at default settings", "",
          "Each panel shows the loss on the fitting rows, the early-stopping fold and the hold-out after every epoch, "
          "boosting round or 25 trees. The grey line marks the point chosen on the early-stopping fold; the hold-out line "
          "is recorded, never used. The SVMs show their training objective (hinge loss); their probabilities come from "
          "Platt scaling afterwards. Axes are zoomed past the first steps.", "",
          "![Training curves, default settings](figures/screening/curves_default.png)", "",
          "| Model | Unit | Points | Chosen | Fitting rows at chosen | Early-stopping fold at chosen | Hold-out at chosen | Gap hold-out − fitting |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for m in [k for k in M if k.startswith("default:")] + [k for k in M if k.startswith("tuned:")]:
        c = r["curves"][m]
        i = c["x"].index(c["best"])
        L.append(f"| {name(m)} | {c['unit']} ({c['metric']}) | {len(c['x'])} | {c['best']:,} | {c['fit'][i]:.4f} | "
                 f"{c['es'][i]:.4f} | {c['hold'][i]:.4f} | {c['hold'][i] - c['fit'][i]:+.4f} |")
    st = r.get("tuning", {})
    if st:
        L += ["", "## Tuning the three best families (D87)", "",
              "Chosen by early-stopping log-loss at their default settings: "
              + ", ".join(f"{label[f]} ({M['default:' + f]['es_logloss']:.4f})" for f in st) + ". "
              f"Each got {cfg['tuning']['trials']} Optuna trials, scored by mean 4-fold CV log-loss inside the sample.", "",
              "![Tuning progress](figures/screening/tuning.png)", "",
              "| Family | Default: hold-out log-loss | Tuned: hold-out log-loss | Best CV log-loss | Best trial | Tuned settings |",
              "| --- | --- | --- | --- | --- | --- |"]
        for f, s2 in st.items():
            ps = ", ".join(f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}" for k, v in s2["params"].items())
            L.append(f"| {label[f]} | {M['default:' + f]['logloss']:.4f} | {M['tuned:' + f]['logloss']:.4f} | "
                     f"{s2['best_cv_logloss']:.4f} | {s2['best_trial']} of {s2['trials']} | {ps} |")
        L += ["", "![Training curves after tuning](figures/screening/curves_tuned.png)"]
    L += ["", "## Limits", "",
          "- A sample: 22,500 rows to fit, 15,000 to judge. Profit intervals are about ±2 points wide; differences "
          "smaller than that are noise. Phase 5's full-data results stand.",
          "- Default settings are reasonable starting points, not each family's best; only three families were tuned.",
          "- The SVMs train on hinge loss and get probabilities by Platt scaling; the RBF SVM is a Nyström "
          "approximation with 1,000 components.",
          "- Choosing a model, and whether any family here deserves a full-data run, is Phase 6's question (ADR 0008)."]
    Path(path).write_text("\n".join(L) + "\n")


# --------------------------------------------------------------------------------------------------------------- run
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Screen model families on a sample of the training fold.")
    ap.add_argument("--only", choices=["defaults", "tune", "report"], default=None)
    ap.add_argument("--families", default=None, help="comma-separated (default: all in the config)")
    ap.add_argument("--person-keys", type=Path, default=None)
    ap.add_argument("--reports", type=Path, default=Path("reports"))
    ap.add_argument("--storage", default=f"sqlite:///{STORE}/optuna.db")
    ap.add_argument("--time-budget", type=float, default=None,
                    help="seconds for tuning in this run; stops between trials and resumes next time")
    a = ap.parse_args(argv)
    t0 = time.time()
    cfg = yaml.safe_load(CONFIG.read_text())
    econ = Economics.load()
    data = load_training_data(yaml.safe_load(PHASE5.read_text())["cv"], keys_path=a.person_keys)
    X, y, amount, cvf = data.train.X, data.train.y, data.train.amount, data.cv_fold
    idx = sample_rows(cvf, y, cfg)
    fams = a.families.split(",") if a.families else list(cfg["families"])
    STORE.mkdir(parents=True, exist_ok=True)

    results = {}
    for f in fams:
        t = time.time()
        results[f"default:{f}"] = run_model(f, settings(f, cfg), cfg, X, y, idx, data.fingerprints, "default")
        rr = results[f"default:{f}"]
        print(f"{f:>14}: stopped at {rr['curve']['best']} {rr['curve']['unit']}, early-stopping log-loss "
              f"{rr['es_logloss']:.4f} ({time.time() - t:.0f}s)", flush=True)
    if a.only == "defaults":
        return
    top = sorted(results, key=lambda m: results[m]["es_logloss"])[: cfg["tuning"]["top"]]
    studies = {}
    for m in top:
        f = m.split(":")[1]
        budget = None if a.time_budget is None else max(0.0, a.time_budget - (time.time() - t0))
        study = tune_family(f, cfg, X, y, cvf, idx, a.storage, time_budget=budget) if a.only != "report" else \
            __import__("optuna").load_study(study_name=f"screen_{f}", storage=a.storage)
        finished = [t for t in study.trials if t.state.name == "COMPLETE"]
        if len(finished) < cfg["tuning"]["trials"]:
            print(f"{f}: {len(finished)} of {cfg['tuning']['trials']} trials; run again to continue")
            return
        studies[f] = study_record(study, f, cfg)
        results[f"tuned:{f}"] = run_model(f, studies[f]["params"], cfg, X, y, idx, data.fingerprints, "tuned")
    if a.only == "tune":
        return
    yh, ah = y[idx["hold"]], amount[idx["hold"]]
    r = evaluate(results, yh, ah, econ, cfg)
    p0 = float(y[idx["fit"]].mean())
    r["no_model"] = {"es": zoo.logloss(y[idx["es"]], np.full(len(idx["es"]), p0)),
                     "hold": zoo.logloss(yh, np.full(len(yh), p0))}
    r = {"economics": {"margin": econ.margin, "lgd": econ.lgd, "break_even": econ.break_even},
         "sizes": {k: int(len(v)) for k, v in idx.items()}, "fingerprints": data.fingerprints,
         "tuning": studies, "curves": {m: res["curve"] for m, res in results.items()}, **r}
    (a.reports / "screening.json").write_text(json.dumps(r, indent=1, default=float) + "\n")
    write_markdown(r, a.reports / "screening.md", cfg)
    files = figures(r, results, studies, cfg, a.reports / "figures" / "screening")
    for m in sorted(r["metrics"], key=lambda k: r["metrics"][k]["logloss"]):
        x = r["metrics"][m]
        print(f"{m:>24}: hold-out log-loss {x['logloss']:.4f}  AUC {x['roc_auc']:.4f}  profit {x['profit']:.1f}")
    print("figures:", ", ".join(files))


if __name__ == "__main__":
    main()
