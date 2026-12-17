# Phase 10 step 5b: the challenger on validation (ADR 0015 D285, D289, D290)

Read once at commit `64e95999` on Darwin arm64; regenerate with `make check-reports ARGS=challenger_5b` (it must reproduce the stored reading exactly). XGBoost C under its committed policy `1f5cf5e7` against the frozen champion `a524b440`.

**What this can show (D285):** R5.2 and R5.3 re-read the validation fold that D118 already read. They can show the challenger is not worse than the champion, not that it is better.

| Row | Pre-registered | Result |
|---|---|---|
| R5.1 | the challenger's O/E in (0.14, 0.18] beside the champion's 1.161 (reported, not judged) | 0.982 [0.888, 1.076] |
| R5.2 | every D284 gate on validation (null 0.9999) | pass |
| R5.3 | profit difference >= 0 and age ratio difference >= 0, paired (null 0.988 and 0.991) | pass: profit +0.53% [+0.03%, +1.06%], age +0.0191 [+0.0085, +0.0309] |

**D290:** condition 1 (R5.2) yes; condition 2 (both R5.3 point estimates >= 0) yes; condition 3 (a test design within the owner's horizon) is judged in step 8.

## The two systems on validation

Each under its own committed policy, set out of fold, so the decline and review rates need not match.

| Measure | Challenger | Champion |
|---|---|---|
| Declined | 9.89% | 9.93% |
| Reviewed | 4.95% | 5.14% |
| Lift over approving everyone | +14.57% | +13.96% |
| Default among auto-approved | 5.08% | 5.06% |
| Thin-file approval ratio | 0.9408 | 0.9396 |
| Gender ratio among repayers | 0.9630 | 0.9671 |
| Age ratio among repayers | 0.8194 | 0.8003 |

Lift difference: +0.60% points of approve-all profit. The challenger's age ratio is at least 0.80: yes (reported, not a gate; null 0.917).

## R5.2: the gates

| Gate | Challenger |
|---|---|
| age_d73 | pass |
| decline_cap_d14 | pass |
| default_d13 | pass |
| gender_d73 | pass |
| lift_d12 | pass |
| reasons_d126 | pass |
| thin_profit_d72 | pass |
| thin_ratio_d72 | pass |

## R5.1: observed over expected defaults by PD band

| PD band | Files | O/E [95%] |
|---|---|---|
| (0.10, 0.14] | 3,904 | 1.039 [0.954, 1.125] |
| (0.14, 0.18] | 2,299 | 0.982 [0.888, 1.076] |
| (0.18, 0.22] | 1,548 | 0.965 [0.865, 1.065] |
| (0.22, 0.30] | 1,750 | 1.039 [0.959, 1.119] |

The champion's (0.14, 0.18], recomputed: 1.161 [1.068, 1.254] on 2,369 files (D330's 1.161).

## Where the two systems decide differently (a validation preview of step 6)

2,459 of 46,133 applicants (5.33%) are routed differently.

| Champion -> challenger | Applicants |
|---|---|
| approve->decline | 271 |
| approve->review | 576 |
| decline->approve | 384 |
| decline->review | 283 |
| review->approve | 553 |
| review->decline | 392 |
