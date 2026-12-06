# P01 Credit Default Risk — Phase 7 result table, written before validation and test are read

*6 December 2026. Step 5 of the manager's plan (`docs/18_manager_review_phase7.md`). The policy was frozen after the
owner's decisions (D128), and this table was written before any Phase 7 code read the validation or test fold. It
fixes what is measured, how each measure is judged (D119, D124), what we expect, and what each outcome means.
Steps 6 and 9 fill in the empty columns and change nothing else.*

## The frozen policy (`configs/phase7.yaml`, fingerprint `a524b440a9fdd01f`)

| Setting | Value | Source |
| --- | --- | --- |
| Model | CatBoost C, seed 42 | D105 |
| Cutoff | PD 18.017%: out of fold, the whole system declines 10.0% | D14, D128 |
| Review band | Files with an expected money gain of at least 10,936 per file (D113); out of fold that fills 5% of applications | D11, D128 |
| Catch model | Risk-scaled: 30% at the cutoff, proportionally less in safer files | D123 |
| False declines by reviewers | 0 (planning value) | D128 |
| Bureau-led declines | To review first, outside the threshold (D116) | D53, D128 |
| Decline cap | 10%, binding; judged on validation and test as ≤ 10.5% | D14, D124, D128 |
| Economics | Margin 12%, LGD 60%, review cost 0.3%, catch rate 30% (placeholders) | ADR 0002 |

The cutoff and the band threshold carry over as numbers (D111). The shares (declined, reviewed) are measured, not
forced, on validation and test.

## The result table

Point estimates decide; 95% paired-bootstrap intervals are reported beside them (D124).

| Measure | Gate | Out of fold (known) | Validation (step 6) | Test (step 9) |
| --- | --- | --- | --- | --- |
| Profit lift over approving everyone, amount-weighted [95% CI] | ≥ +10% (D12) | +14.1% [+13.4%, +14.9%] | | |
| Lift per application | Reported | +16.8% | | |
| Declined: auto-declines plus reviewer declines | ≤ 10.5% (D14, D124) | 10.0% | | |
| Sent to review: of which bureau-led (D53) | Reported | 5.0%; 0.6% | | |
| Band value per 1,000: approve side, decline side | Reported | +0.83: +1.19, −0.36 | | |
| Default among auto-approved loans | ≤ 6.5% (D13, signed) | 5.0% | | |
| Default among all approved, reviewer approvals included | Reported | 5.5% | | |
| Thin-file profit per 1,000, against approving everyone | ≥ approving everyone's (D72) | pass | | |
| Thin-file approval ratio | ≥ 0.92 (D72) | 0.94 | | |
| Gender ratio among repayers [95% CI] | ≥ 0.8 (D73) | 0.963 | | |
| **Age ratio among repayers [95% CI]** | ≥ 0.8 pass; 0.75–0.8 fallback (D98); < 0.75 fail | **0.794 [0.784, 0.803]: fallback** | | |
| Age ratio if reviewers wrongly decline 5% or 10% of good applicants (lift) | Reported (D115) | 0.791 (+13.6%); 0.788 (+13.0%) | | |
| Declines with at least one shown, named reason; declines citing a hidden group | 100%; 0 (D126) | not measured | | |
| Top reason identical across the five seeds | Reported | not measured | | |
| D118: age ratio of LightGBM C and XGBoost C at the same decline rate, minus CatBoost's [95% CI] | Reported, never switches the model (D105) | not measured | | — |
| E5: lift over approve-everyone for the stage C scorecard (own break-even, same band rule) and for LightGBM C (frozen settings), and the system against each, paired | Reported (D127) | — | — | |

## Expected, before reading validation

These are written so that the result can be judged against something fixed. They rest on Phase 6's validation
numbers, which are already known, and on the known 0.13-point prediction shift (D93).

1. **Declined 9.3–10.3%.** Validation predictions run 0.13 points lower than out of fold, so fewer applicants cross
   the same cutoff. The 10.5% gate passes.
2. **Age ratio 0.79–0.83, most likely a pass at 0.8.** At the break-even, validation ran 0.018 above out of fold
   (0.773 against 0.755).
3. **Lift +12% to +16%, interval wider than out of fold** (46,133 applicants against 215,251). Phase 6's two-way lift
   on validation was +12.5%, against +13.0% out of fold.
4. **Reviewed 4–6%, about 0.6–0.8% bureau-led** (Phase 6 regeneration: 5.6% of declines bureau-led on validation).
5. **Every other gate passes:** default among auto-approved about 5%, thin-file ratio about 0.94, gender about 0.96,
   reasons 100% with none hidden.
6. **D118: no significant difference.** In Phase 6, CatBoost minus LightGBM C was +0.0095 [−0.003, +0.023] at the
   break-even.

## What each validation outcome means (the go / no-go of step 7)

| Validation outcome | Meaning | Step 7 |
| --- | --- | --- |
| Every gate passes (the age gate as pass or fallback), no gap | Validation confirms the policy | **Go** to the test fold |
| A measure falls outside out of fold ± the validation interval's half-width | A gap between folds | Explained in writing (prediction shift, sample, a bug) before go. **No setting changes**: the policy stays frozen |
| Age ratio below 0.75, or any other gate fails | The policy fails that gate on validation | **No-go** until the owner decides: accept the failure as it is and go to test, or record a new decision (a new freeze, with the reason written down) |
| The decline rate is above 10.5% | The cap is missed by more than noise and the known shift | Explained; the cutoff is **not** moved to fit validation (D124) |
| A code or data problem is found | Not a result | Fixed, tests added, rerun; the policy settings stay as they are |

The test-fold outcomes and what they mean are fixed in D119.
