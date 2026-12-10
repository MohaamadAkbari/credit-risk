"""Phase 9 scenarios as data and three hooks (ADR 0014, D177, D186; D215).

A `Scenario` names its source of applicants, its seed, its length and three hooks the replay harness calls:

    select(pool, week, rng)               the week's applicant ids: `per_week` drawn with replacement from the pool
                                          (D177). S2 reweights the draw from week 5
    transform_records(week, apps, rng)    the applicant objects of the week as they will be sent (plan order); S3
                                          removes the bureau records of 30% from week 9. They act on the request, which
                                          is where a lost feed shows (D215)
    transform_outcomes(L, week, target)   the eventual outcome of each logged decision; S4 turns repayers in one
                                          segment into defaulters from week 9. The service never sees it (D185)

Every random draw comes from `Scenario.rng(week, purpose)`, seeded by (seed, scenario name, week, purpose), so a week
can be rebuilt alone and a resumed run sends the same requests. Implemented now: S0 and the plumbing scenarios
`smoke` (2 weeks) and `smoke-http` (one week of 200, for the HTTP check). S1-S4 come in step 6 through the same
hooks, with no change to the harness.
"""
from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

PURPOSES = ("select", "singles", "records")
SOURCES = ("half_b", "application_test")


def draw_with_replacement(pool: np.ndarray, week: int, rng: np.random.Generator, n: int) -> np.ndarray:
    return np.asarray(pool)[rng.integers(0, len(pool), n)]


def same_records(week: int, apps: list[dict], rng: np.random.Generator) -> list[dict]:
    return apps


def same_outcomes(L, week: pd.Series, target: pd.Series) -> pd.Series:
    return target


@dataclass(frozen=True)
class Scenario:
    name: str
    source: str
    seed: int
    weeks: int
    per_week: int = 2000
    singles: int = 100                          # the latency slice: applicants sent one per request (D185)
    has_outcomes: bool = True                   # S1 (application_test) has none: M7-M9 do not run
    select: Callable = field(default=draw_with_replacement, repr=False)
    transform_records: Callable = field(default=same_records, repr=False)
    transform_outcomes: Callable = field(default=same_outcomes, repr=False)
    about: str = ""

    def __post_init__(self):
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, not {self.source!r}")
        if not 0 <= self.singles <= self.per_week:
            raise ValueError("singles must be between 0 and per_week")

    def rng(self, week: int, purpose: str) -> np.random.Generator:
        return np.random.default_rng([self.seed, zlib.crc32(self.name.encode()), int(week), PURPOSES.index(purpose)])

    def week_ids(self, pool: np.ndarray, week: int) -> np.ndarray:
        ids = np.asarray(self.select(pool, week, self.rng(week, "select"), self.per_week), dtype="int64")
        if len(ids) != self.per_week:
            raise ValueError(f"{self.name} week {week}: select gave {len(ids)} applicants, not {self.per_week}")
        return ids

    def describe(self) -> dict:
        return {"name": self.name, "source": self.source, "seed": self.seed, "weeks": self.weeks,
                "per_week": self.per_week, "singles": self.singles, "has_outcomes": self.has_outcomes,
                "select": self.select.__name__, "transform_records": self.transform_records.__name__,
                "transform_outcomes": self.transform_outcomes.__name__, "about": self.about}


SCENARIOS: dict[str, Scenario] = {s.name: s for s in [
    Scenario("S0", "half_b", seed=1860, weeks=26, about="stable: half B as it is (D186)"),
    Scenario("smoke", "half_b", seed=5005, weeks=2, about="plumbing only (step 5): never S0, never judged against D187"),
    Scenario("smoke-http", "half_b", seed=5006, weeks=1, per_week=200, singles=10,
             about="plumbing only (step 5): the HTTP path against a local service"),
]}


def get(name: str) -> Scenario:
    if name not in SCENARIOS:
        raise SystemExit(f"unknown scenario {name!r}; known: {', '.join(SCENARIOS)} (S1-S4 come in step 6)")
    return SCENARIOS[name]
