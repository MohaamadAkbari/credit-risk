"""R2.1 (ADR 0015, D282, D289): M7-M9 read through the outcome feed give the scenario path's numbers.

For each stored run (S0, S2, S3, S4 on the central schedule; S0 and S4 on the slow one; S1 has no outcomes): the events
the scenario's outcome draw implies are written as a feed, checked by `feed.validate` and turned back into an outcome
table by `feed.to_outcomes`. Two comparisons (D301):

    same machine, exact   the feed's outcome table equals `outcomes.simulate`'s, and M7-M9, the alerts and the
                          episodes computed from each are identical (DataFrame equality after the Parquet write
                          `make monitor` does). This is R2.1: the feed path is the scenario path.
    stored, D260's rule   against the stored Phase 9 v2 outputs (written on the Linux VM): every row, key, alert and
                          episode identical; float values within a relative 1e-9 (absolute 1e-12), the largest
                          difference recorded. Another platform's floating point moves the last digits (the Mac, 15 Dec).

The stored logs are only read (immutable=1). Nothing is written but the report.

    python -m credit_risk.monitor.feed report [--reports DIR]   -> DIR/outcome_feed.md and .json
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pandas as pd

from credit_risk.monitor import alerts as al
from credit_risk.monitor import feed as fd
from credit_risk.monitor import monitors as mon
from credit_risk.monitor import outcomes as oc
from credit_risk.monitor import run as mrun

ROOT = Path("data/models/phase9")
CASES = [("S0", "central"), ("S2", "central"), ("S3", "central"), ("S4", "central"), ("S0", "slow"), ("S4", "slow")]


def as_stored(df: pd.DataFrame) -> pd.DataFrame:
    """A table as `make monitor` stores it: through Parquet, which fixes the dtypes (an empty M7-M9 alert table
    leaves the concatenated columns `object` in memory; the stored file has them int64)."""
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    buf.seek(0)
    return pd.read_parquet(buf)


def stored_dir(scenario: str, schedule: str) -> Path:
    return ROOT / scenario / "v2" / ("slow" if schedule == "slow" else "")


RTOL, ATOL = 1e-9, 1e-12          # D260: float noise between platforms


def close(new: pd.DataFrame, old: pd.DataFrame) -> dict:
    """Same rows and columns, every non-float column identical, float columns within RTOL/ATOL (NaN equal to NaN)."""
    if list(new.columns) != list(old.columns) or len(new) != len(old):
        return {"same": False, "max_rel_diff": float("nan")}
    floats = [c for c in new.columns if pd.api.types.is_float_dtype(new[c])]
    others = [c for c in new.columns if c not in floats]
    same = new[others].reset_index(drop=True).equals(old[others].reset_index(drop=True))
    worst = 0.0
    for c in floats:
        a, b = new[c].to_numpy(dtype="float64"), old[c].to_numpy(dtype="float64")
        nan = np.isnan(a) | np.isnan(b)
        same &= bool((np.isnan(a) == np.isnan(b)).all())
        same &= bool(np.allclose(a[~nan], b[~nan], rtol=RTOL, atol=ATOL))
        d = np.abs(a[~nan] - b[~nan]) / np.maximum(np.abs(b[~nan]), ATOL)
        worst = max(worst, float(d.max()) if d.size else 0.0)
    return {"same": bool(same), "max_rel_diff": worst}


def tables(L, week, o, profile: dict, cfg: dict, stats: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """M7-M9, alerts and episodes from one outcome table, as `make monitor` stores them."""
    ptab = as_stored(mrun.perf_table(L, week, o, profile, cfg))
    alerts = as_stored(pd.concat([al.evaluate(stats, cfg), al.evaluate_monthly(ptab, cfg)], ignore_index=True))
    ep = as_stored(al.episode_table(alerts[alerts.monitor != "M7"], range(int(week.min()), int(week.max()) + 1)))
    return {"performance": ptab, "alerts": alerts, "episodes": ep}


def check_case(L, profile: dict, cfg: dict, log: Path, scenario: str, schedule: str) -> dict:
    week = mon.week_index(L.decisions, "replay")
    events = fd.simulated_events(L, week, log, schedule)
    accepted, refused = fd.validate(events, L.decisions, L.reviews, week, "replay")
    o_feed = fd.to_outcomes(accepted, L.decisions, L.reviews, week)
    o_sim = oc.simulate(L.decisions, week, mrun.scenario_targets(log, L.decisions), L.reviews, schedule, 42,
                        fd._scenario_name(L.decisions))
    folder = stored_dir(scenario, schedule)
    stats = pd.read_parquet(folder / "statistics.parquet")
    t_feed, t_sim = tables(L, week, o_feed, profile, cfg, stats), tables(L, week, o_sim, profile, cfg, stats)
    stored = {k: close(t_feed[k], pd.read_parquet(folder / f"{k}.parquet")) for k in t_feed}
    alerts = t_feed["alerts"]
    return {
        "scenario": scenario, "schedule": schedule, "stored": str(folder),
        "events": int(len(events)), "defaults": int((events.event == "default").sum()),
        "repaid": int((events.event == "repaid_12m").sum()), "refused": int(len(refused)),
        "performance_rows": int(len(t_feed["performance"])),
        "m7_m9_alerts": int(alerts.monitor.isin(["M7", "M8", "M9"]).sum()),
        "exact_outcome_table": bool(o_feed.equals(o_sim)),
        "exact_tables": bool(all(t_feed[k].equals(t_sim[k]) for k in t_feed)),
        "stored_same": bool(all(v["same"] for v in stored.values())),
        "stored_max_rel_diff": {k: v["max_rel_diff"] for k, v in stored.items()},
    }


def build() -> dict:
    cfg = al.load_config(mrun.CONFIGS["v2"])
    rows, cache = [], {}
    for scenario, schedule in CASES:
        log = ROOT / scenario / "decisions.sqlite"
        if scenario not in cache:
            cache.clear()
            cache[scenario] = fd._read_log(log)
        L, profile = cache[scenario]
        rows.append(check_case(L, profile, cfg, log, scenario, schedule))
    keys = ("exact_outcome_table", "exact_tables", "stored_same")
    passed = all(r[k] for r in rows for k in keys) and all(r["refused"] == 0 for r in rows)
    return {"row": "R2.1", "decisions": ["D282", "D289", "D299", "D301"], "config": "v2",
            "tolerance_vs_stored": {"rtol": RTOL, "atol": ATOL}, "cases": rows,
            "result": "pass" if passed else "fail"}


def markdown(rep: dict) -> str:
    yn = {True: "yes", False: "**no**"}
    lines = [
        "# P01 Credit Default Risk — the outcome feed against the scenario path (R2.1)",
        "",
        "*ADR 0015, D282, D289, D301. Every week here is simulated and the data has no dates (D177). Each stored "
        "scenario's outcome draw is written as a feed (one event per granted file: `default` at the week it becomes "
        "visible, `repaid_12m` at 12 months), checked by the feed's rules and turned back into an outcome table. "
        "**Exact** compares the feed path with the scenario path computed on this machine: the outcome tables, then "
        "M7–M9, the alerts and the episodes, after the Parquet write `make monitor` does. **Stored** compares with the "
        "Phase 9 v2 outputs written on the Linux VM: every row, key, alert and episode identical, float values within "
        "a relative 1e-9 (D260), because another platform's floating point moves the last digits. Rebuilt by "
        "`make check-reports ARGS=outcome_feed`.*",
        "",
        f"**R2.1: {rep['result']}.**",
        "",
        "| Run | Stored output | Events | Defaults | Repaid | Refused | M7–M9 rows | M7–M9 alerts | "
        "Exact: outcome table | Exact: M7–M9, alerts, episodes | Stored: same within 1e-9 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for r in rep["cases"]:
        lines.append(f"| {r['scenario']} {r['schedule']} | `{r['stored']}` | {r['events']:,} | {r['defaults']:,} | "
                     f"{r['repaid']:,} | {r['refused']} | {r['performance_rows']:,} | {r['m7_m9_alerts']} | "
                     f"{yn[r['exact_outcome_table']]} | {yn[r['exact_tables']]} | {yn[r['stored_same']]} |")
    lines += ["", "The largest relative difference from the stored outputs, per table, is in `outcome_feed.json`. "
              "S1 has no outcomes (its applicants come from Kaggle's unlabelled `application_test`), so it has no feed. "
              "R2.2, the feed's refusals, is held by `tests/test_feed.py`.", ""]
    return "\n".join(lines)


def write(reports: Path) -> None:
    rep = build()
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "outcome_feed.json").write_text(json.dumps(rep, indent=1, sort_keys=True) + "\n")
    (reports / "outcome_feed.md").write_text(markdown(rep))
    print(f"{reports / 'outcome_feed.md'}: R2.1 {rep['result']}")
