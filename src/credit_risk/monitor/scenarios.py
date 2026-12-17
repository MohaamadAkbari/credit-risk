"""Phase 9 scenarios as data and three hooks (ADR 0014, D177, D186, D215, D222).

A `Scenario` names its source of applicants, its seed, its length and three hooks the replay harness calls:

    select(pool, week, rng, n)            the week's n applicant ids, drawn with replacement from the pool (D177). S2
                                          reweights the draw from week 5
    transform_records(week, apps, rng)    the applicant objects of the week as they will be sent (plan order); S3
                                          removes the bureau records of 30% from week 9. They act on the request, which
                                          is where a lost feed shows (D215)
    transform_outcomes(L, week, target)   the eventual outcome of each logged decision; S4 turns repayers in one
                                          segment into defaulters from week 9. The service never sees it (D185)

Every random draw comes from `Scenario.rng(week, purpose)`, seeded by (seed, scenario name, week, purpose), so a week
can be rebuilt alone and a resumed run sends the same requests.

The scenarios (D186, with D222's numbers, fixed from half B before any scenario ran):

    S0  stable: half B as it is
    S1  real shift: Kaggle's application_test, with replacement; no outcomes, so no reviews and no M7-M9
    S2  young thin-file campaign: from week 5, under-25s are 12% of each week's draw and 53.2% of them have no bureau
        record (twice half B's 26.6%); within each of the three groups (young with no bureau record, young with one,
        everyone else) applicants keep equal weight, so the rest of the mix is as before
    S3  bureau feed lost: from week 9, the bureau and bureau_balance records of 30% of each week's applications are not
        sent (exactly round(0.3 x 2,000) = 600 a week, chosen by the week's records draw)
    S4  silent decay: from week 9 cohorts, each "Working" repayer's decision becomes a default with probability
        p = 0.5 r / (1 - r), r being half B's Working default rate (computed here: 9.54% gives p = 5.27%), so the
        segment's rate rises by half in expectation; each decision draws separately (repeat applicants are separate
        loans); inputs unchanged; reviewers see the changed outcomes

`smoke` and `smoke-http` are plumbing scenarios (step 5), never judged against D187.
"""
from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pandas as pd

PURPOSES = ("select", "singles", "records", "outcomes")
SOURCES = ("half_b", "application_test")


def draw_with_replacement(pool: np.ndarray, week: int, rng: np.random.Generator, n: int) -> np.ndarray:
    return np.asarray(pool)[rng.integers(0, len(pool), n)]


def same_records(week: int, apps: list[dict], rng: np.random.Generator) -> list[dict]:
    return apps


def same_outcomes(L, week: pd.Series, target: pd.Series) -> pd.Series:
    return target


# ------------------------------------------------------------------------------------------------- half B context
@lru_cache(maxsize=1)
def half_b_audit() -> pd.DataFrame:
    """young (under 25) and thin (no bureau record, D30) for every training-file applicant, from the audit table."""
    from credit_risk.paths import PROCESSED
    au = pd.read_parquet(PROCESSED / "audit.parquet")
    au = au.set_index("SK_ID_CURR") if "SK_ID_CURR" in au.columns else au
    return pd.DataFrame({"young": (au["AGE_BAND"] == "<25").to_numpy(), "thin": au["THIN_FILE"].astype(bool).to_numpy()},
                        index=au.index)


@lru_cache(maxsize=1)
def half_b_working_rate() -> float:
    """Half B's default rate among applicants whose income type is "Working" (D222)."""
    from credit_risk.monitor.halves import load_halves
    from credit_risk.paths import INTERIM
    h = load_halves()
    b = h[h.half == "B"]
    inc = pd.read_parquet(INTERIM / "application_train.parquet", columns=["SK_ID_CURR", "NAME_INCOME_TYPE"])
    inc = inc.set_index("SK_ID_CURR")["NAME_INCOME_TYPE"].reindex(b.index)
    return float(b["TARGET"][(inc == "Working").to_numpy()].mean())


# ----------------------------------------------------------------------------------------------------------- hooks
def young_thin_campaign(start_week: int = 5, young_share: float = 0.12, thin_factor: float = 2.0,
                        attrs: Callable[[], pd.DataFrame] = half_b_audit) -> Callable:
    """S2's select hook: uniform before `start_week`; then young applicants make `young_share` of the draw and the
    share of them with no bureau record is `thin_factor` times the pool's, everyone else keeping equal weight."""
    def young_thin_campaign(pool, week, rng, n):
        if week < start_week:
            return draw_with_replacement(pool, week, rng, n)
        pool = np.asarray(pool)
        a = attrs().reindex(pool)
        if a.isna().any().any():
            raise ValueError("applicants without age band or bureau flag in the pool")
        young, thin = a["young"].to_numpy(bool), a["thin"].to_numpy(bool)
        thin_share = min(1.0, thin_factor * thin[young].mean())
        groups = [(young & thin, young_share * thin_share), (young & ~thin, young_share * (1 - thin_share)),
                  (~young, 1 - young_share)]
        w = np.zeros(len(pool))
        for mask, share in groups:
            if mask.any():
                w[mask] = share / mask.sum()
        return pool[rng.choice(len(pool), n, p=w / w.sum())]
    return young_thin_campaign


def bureau_feed_lost(start_week: int = 9, share: float = 0.3) -> Callable:
    """S3's records hook: from `start_week`, exactly round(share x week) applications are sent without their bureau
    and bureau_balance records."""
    def bureau_feed_lost(week, apps, rng):
        if week < start_week:
            return apps
        k = int(round(share * len(apps)))
        lost = set(rng.choice(len(apps), k, replace=False).tolist())
        return [{key: v for key, v in a.items() if key not in ("bureau", "bureau_balance")} if i in lost else a
                for i, a in enumerate(apps)]
    return bureau_feed_lost


def silent_decay(seed: int, name: str = "S4", start_week: int = 9, column: str = "NAME_INCOME_TYPE",
                 level: str = "Working", increase: float = 0.5,
                 base_rate: Callable[[], float] = half_b_working_rate) -> Callable:
    """S4's outcomes hook: from `start_week` cohorts, each repayer's decision in the segment becomes a default with
    p = increase x r / (1 - r), so the segment's rate rises by `increase` in expectation. Draws in the fixed decision
    order of `outcomes.simulate` (D206), seeded by (seed, name)."""
    def silent_decay(L, week, target):
        r = base_rate()
        p = increase * r / (1.0 - r)
        d = L.decisions
        order = pd.DataFrame({"week": week, "request_id": d["request_id"].astype(str), "applicant_id": d["applicant_id"],
                              "_id": d.index}, index=d.index).sort_values(["week", "request_id", "applicant_id", "_id"])
        rng = np.random.default_rng([seed, zlib.crc32(name.encode()), 0, PURPOSES.index("outcomes")])
        u = pd.Series(rng.random(len(order)), index=order.index).reindex(d.index)
        seg = (L.features[column].astype(object) == level).reindex(d.index).fillna(False).to_numpy(bool)
        flip = seg & (week.reindex(d.index).to_numpy() >= start_week) & (target.to_numpy() == 0) & (u.to_numpy() < p)
        return target.where(~flip, 1)
    return silent_decay


@dataclass(frozen=True)
class Scenario:
    name: str
    source: str
    seed: int
    weeks: int
    per_week: int = 2000
    singles: int = 100                          # the latency slice: applicants sent one per request (D185)
    has_outcomes: bool = True                   # S1 (application_test) has none: no reviews, no M7-M9
    select: Callable = field(default=draw_with_replacement, repr=False)
    transform_records: Callable = field(default=same_records, repr=False)
    transform_outcomes: Callable = field(default=same_outcomes, repr=False)
    about: str = ""
    params: tuple = ()                          # (name, value) pairs of the hooks' settings, recorded in replay.json
    rng_name: str = ""                          # another scenario's random streams (a null twin, ADR 0015 D287)

    def __post_init__(self):
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, not {self.source!r}")
        if not 0 <= self.singles <= self.per_week:
            raise ValueError("singles must be between 0 and per_week")

    def rng(self, week: int, purpose: str) -> np.random.Generator:
        name = self.rng_name or self.name
        return np.random.default_rng([self.seed, zlib.crc32(name.encode()), int(week), PURPOSES.index(purpose)])

    def week_ids(self, pool: np.ndarray, week: int) -> np.ndarray:
        ids = np.asarray(self.select(pool, week, self.rng(week, "select"), self.per_week), dtype="int64")
        if len(ids) != self.per_week:
            raise ValueError(f"{self.name} week {week}: select gave {len(ids)} applicants, not {self.per_week}")
        return ids

    def describe(self) -> dict:
        out = {"name": self.name, "source": self.source, "seed": self.seed, "weeks": self.weeks,
               "per_week": self.per_week, "singles": self.singles, "has_outcomes": self.has_outcomes,
               "select": self.select.__name__, "transform_records": self.transform_records.__name__,
               "transform_outcomes": self.transform_outcomes.__name__, "about": self.about}
        if self.params:
            out["params"] = dict(self.params)
        if self.rng_name:
            out["rng_name"] = self.rng_name
        return out


CHANGE_WEEK = {"S2": 5, "S3": 9, "S4": 9}           # the week each scenario's change starts (D186, D222)
S4_SEED = 1864

SCENARIOS: dict[str, Scenario] = {s.name: s for s in [
    Scenario("S0", "half_b", seed=1860, weeks=26, about="stable: half B as it is (D186)"),
    Scenario("S1", "application_test", seed=1861, weeks=26, has_outcomes=False,
             about="real shift: Kaggle's application_test, no outcomes (D186, D41)"),
    Scenario("S2", "half_b", seed=1862, weeks=26, select=young_thin_campaign(),
             about="young thin-file campaign from week 5 (D186, D222)",
             params=(("start_week", 5), ("young_share", 0.12), ("thin_factor", 2.0))),
    Scenario("S3", "half_b", seed=1863, weeks=26, transform_records=bureau_feed_lost(),
             about="bureau feed lost for 30% of applications from week 9 (D186, D222)",
             params=(("start_week", 9), ("share", 0.3))),
    Scenario("S4", "half_b", seed=S4_SEED, weeks=26, transform_outcomes=silent_decay(S4_SEED),
             about="silent decay: Working repayers turn defaulters from week 9 cohorts (D186, D222)",
             params=(("start_week", 9), ("segment", "NAME_INCOME_TYPE=Working"), ("increase", 0.5))),
    Scenario("smoke", "half_b", seed=5005, weeks=2, about="plumbing only (step 5): never S0, never judged against D187"),
    Scenario("smoke-http", "half_b", seed=5006, weeks=1, per_week=200, singles=10,
             about="plumbing only (step 5): the HTTP path against a local service"),
]}


def s5_scenarios() -> dict[str, Scenario]:
    """ADR 0015 step 7b (D287, D363): S5 and its null twin, built from the committed `configs/s5.yaml` (fingerprint
    checked): the strength is read, never typed. The twin draws with S5's random streams (`rng_name`), so the two
    differ only where the restriction replaces a draw."""
    from credit_risk.monitor import s5
    rec = s5.load_committed()
    st = float(rec["strength"])
    base = {"source": rec["source"], "seed": int(rec["seed"]), "weeks": int(rec["weeks"]),
            "per_week": int(rec["per_week"])}
    common = (("start_week", int(rec["start_week"])), ("config_fingerprint", rec["fingerprint"]))
    return {"S5": Scenario("S5", **base, select=s5.campaign(st, int(rec["start_week"])),
                           about="riskier young applicants from week 5 (ADR 0015 D287)",
                           params=(*common, ("strength", st))),
            "S5-null": Scenario("S5-null", **base, select=s5.campaign(0.0, int(rec["start_week"])), rng_name="S5",
                                about="S5's null twin: the same draws, no restriction (ADR 0015 D287)",
                                params=(*common, ("strength", 0.0)))}


def get(name: str) -> Scenario:
    if name in ("S5", "S5-null"):
        return s5_scenarios()[name]
    if name not in SCENARIOS:
        raise SystemExit(f"unknown scenario {name!r}; known: {', '.join(SCENARIOS)}")
    return SCENARIOS[name]
