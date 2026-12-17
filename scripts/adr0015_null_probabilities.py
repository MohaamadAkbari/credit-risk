"""ADR 0015 (D289): the null pass probabilities of the pre-registered rows, from numbers already in the record.

    python scripts/adr0015_null_probabilities.py

Reads no fold and no model. Every input is a number committed before Phase 10, cited beside it:
`data/models/phase7/valid_results.json` (validation gates and D118's paired intervals), `reports/incident_001.md`
(S3's hook), `docs/runbook.md` (the usual BUR_NO_RECORD share). Normal approximations throughout; each row states what it assumes.

R5.1 has no probability: it is a reported reading, not a test (D292). R5.2's thin-file SD was assumed (0.006) until step
5a measured it from the champion's validation bootstrap (D297): `rows(thin_sd=...)` takes the measured value, and run
as a script it reads it from reports/challenger_5a.json when that exists (`make challenger-5a-report`).
"""
from __future__ import annotations

from math import sqrt
from statistics import NormalDist

_N = NormalDist()


def phi(z: float) -> float:
    return _N.cdf(z)


def se_from_ci(low: float, high: float) -> float:
    return (high - low) / (2 * 1.96)


def rows(thin_sd: float = 0.006) -> dict[str, float]:
    out: dict[str, float] = {}

    # R5.2: the system gates (D119 table) for the challenger on validation. Champion's validation values and CIs;
    # age moved by D118's +0.014 (challenger at the champion's decline rate).
    age_se = se_from_ci(0.7798, 0.8203)
    age = 0.8003 + 0.0140
    gates = {
        "lift >= 10% (D12)": phi((0.1396 - 0.10) / se_from_ci(0.1228, 0.1567)),
        "declined <= 10.5% (D14, D124)": phi((0.105 - 0.0993) / se_from_ci(0.09659, 0.10204)),
        "default among auto-approved <= 6.5% (D13)": phi((0.065 - 0.0506) / se_from_ci(0.04845, 0.05278)),
        "thin-file ratio >= 0.92 (D72)": phi((0.940 - 0.92) / thin_sd),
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
    import json
    from pathlib import Path
    measured = Path("reports/challenger_5a.json")
    sd = json.loads(measured.read_text())["thin"]["thin_sd"] if measured.exists() else 0.006
    print(f"R5.2 thin-file SD: {sd:.4f} ({'measured in 5a, D297' if measured.exists() else 'assumed'})")
    for name, value in rows(thin_sd=sd).items():
        print(f"{name:68s} {value:.4f}")
