"""ADR 0015 (D289): the null pass probabilities of the pre-registered rows, from numbers already in the record.

    python scripts/adr0015_null_probabilities.py

Reads no fold and no model. Every input is a number committed before Phase 10, cited beside it:
D202 (band under-prediction), D93 (out-of-fold to validation shift), `data/models/phase7/valid_results.json`
(validation gates and D118's paired intervals), `reports/incident_001.md` (S3's hook), `docs/runbook.md` (the usual
BUR_NO_RECORD share). Normal approximations throughout; each row states what it assumes.
"""
from __future__ import annotations

from math import sqrt
from statistics import NormalDist

_N = NormalDist()


def phi(z: float) -> float:
    return _N.cdf(z)


def se_from_ci(low: float, high: float) -> float:
    return (high - low) / (2 * 1.96)


def rows() -> dict[str, float]:
    out: dict[str, float] = {}

    # R5.1: recalibrated challenger, O/E in PD (0.14, 0.18] on all of validation within [0.90, 1.10].
    n_valid, rate = 2369, 0.16                       # D202: files in the interval on validation; rate after recal
    n_oof = n_valid * 215251 / 46133                 # same share of the training fold, out of fold (fit noise)
    se = sqrt((rate * (1 - rate) / n_valid) / rate**2 + (rate * (1 - rate) / n_oof) / rate**2)
    shift = 0.0013 / 0.0794                          # D93: validation PDs 0.13 points below out of fold
    lo, hi = 0.90, 1.10
    out["R5.1 O/E standard error"] = se
    out["R5.1 null, no shift"] = phi((hi - 1) / se) - phi((lo - 1) / se)
    out["R5.1 null, D93 shift"] = phi((hi - 1 + shift) / se) - phi((lo - 1 + shift) / se)
    out["R5.1 power: recal does nothing (O/E 1.157, D202)"] = phi((hi - 1.157) / se) - phi((lo - 1.157) / se)

    # R5.2: the system gates (D119 table) for the challenger on validation. Champion's validation values and CIs;
    # age moved by D118's +0.014 (challenger at the champion's decline rate).
    age_se = se_from_ci(0.7798, 0.8203)
    age = 0.8003 + 0.0140
    gates = {
        "lift >= 10% (D12)": phi((0.1396 - 0.10) / se_from_ci(0.1228, 0.1567)),
        "declined <= 10.5% (D14, D124)": phi((0.105 - 0.0993) / se_from_ci(0.09659, 0.10204)),
        "default among auto-approved <= 6.5% (D13)": phi((0.065 - 0.0506) / se_from_ci(0.04845, 0.05278)),
        "thin-file ratio >= 0.92 (D72; sd 0.006 assumed)": phi((0.940 - 0.92) / 0.006),
        "gender ratio >= 0.8 (D73)": phi((0.967 - 0.8) / se_from_ci(0.961, 0.973)),
        "age ratio >= 0.75 (D98)": phi((age - 0.75) / age_se),
    }
    joint = 1.0
    for name, p in gates.items():
        out[f"R5.2 {name}"] = p
        joint *= p
    out["R5.2 all gates (product)"] = joint
    out["R5.2 age ratio >= 0.80 (reported, not a gate)"] = phi((age - 0.80) / age_se)

    # R5.3: paired challenger minus champion on validation, D118's intervals (a re-reading of the same fold).
    out["R5.3 profit difference >= 0"] = phi(((0.000914 + 0.013707) / 2) / se_from_ci(0.000914, 0.013707))
    out["R5.3 age difference >= 0"] = phi(0.014002 / se_from_ci(0.002893, 0.025960))

    # R3.4: BUR_NO_RECORD share, fixed limit = half A's share + 5 points; week = 2,000 applications; share ~14%.
    share = 0.14
    sd = sqrt(share * (1 - share) / 2000)
    weekly = 1 - phi(0.05 / sd)
    out["R3.4 weekly sd, points"] = 100 * sd
    out["R3.4 S0: no alert in 26 weeks"] = (1 - weekly) ** 26
    jump = 9291 / 10800 * 600 / 2000                 # incident 001: records lost per week, as a share
    out["R3.4 S3: alert in the first affected week"] = 1 - phi((0.05 - jump) / sd)
    return out


if __name__ == "__main__":
    for name, value in rows().items():
        print(f"{name:52s} {value:.4f}")
