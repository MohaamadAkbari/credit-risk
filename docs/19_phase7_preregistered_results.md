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
| Profit lift over approving everyone, amount-weighted [95% CI] | ≥ +10% (D12) | +14.1% [+13.4%, +14.9%] | +14.0% [+12.3%, +15.7%]: pass | +14.8% [+13.2%, +16.5%]: pass |
| Lift per application | Reported | +16.8% | +16.5% | +18.1% |
| Declined: auto-declines plus reviewer declines | ≤ 10.5% (D14, D124) | 10.0% | 9.93%: pass | 9.91%: pass |
| Sent to review: of which bureau-led (D53) | Reported | 5.0%; 0.6% | 5.1%; 0.59% | 5.1%; 0.53% |
| Band value per 1,000: approve side, decline side | Reported | +0.83: +1.19, −0.36 | +1.52: +1.40, +0.11 | +1.12: +1.26, −0.14 |
| Default among auto-approved loans | ≤ 6.5% (D13, signed) | 5.0% | 5.1%: pass | 4.95%: pass |
| Default among all approved, reviewer approvals included | Reported | 5.5% | 5.5% | 5.4% |
| Thin-file profit per 1,000, against approving everyone | ≥ approving everyone's (D72) | pass | 64.8 against 51.0: pass | 68.2 against 52.4: pass |
| Thin-file approval ratio | ≥ 0.92 (D72) | 0.94 | 0.940: pass | 0.932: pass |
| Gender ratio among repayers [95% CI] | ≥ 0.8 (D73) | 0.963 | 0.967 [0.961, 0.973]: pass | 0.962 [0.956, 0.968]: pass |
| **Age ratio among repayers [95% CI]** | ≥ 0.8 pass; 0.75–0.8 fallback (D98); < 0.75 fail | **0.794 [0.784, 0.803]: fallback** | **0.8003 [0.780, 0.820]: pass** (by 0.0003) | **0.7941 [0.774, 0.814]: 0.75 fallback (D98)** |
| Age ratio if reviewers wrongly decline 5% or 10% of good applicants (lift) | Reported (D115) | 0.791 (+13.6%); 0.788 (+13.0%) | 0.798 (+13.4%); 0.795 (+12.8%) | 0.791 (+14.2%); 0.788 (+13.7%) |
| Declines with at least one shown, named reason; declines citing a hidden group | 100%; 0 (D126) | not measured | 100% of 6,835 files (4.00 reasons each); 0: pass | 100% of 6,831 files; 0: pass |
| Top reason identical across the five seeds | Reported | not measured | 95.4% on average; all five agree on 91.0% | not measured (seed 42 only, as condition 3 of step 7) |
| D118: age ratio of LightGBM C and XGBoost C at the same decline rate, minus CatBoost's [95% CI] | Reported, never switches the model (D105) | not measured | At a 9.93% decline rate: LightGBM +0.009 [−0.004, +0.020], level; **XGBoost +0.014 [+0.003, +0.026], better** (and more profitable, +0.1% to +1.4%) | — |
| E5: lift over approve-everyone for the stage C scorecard (own break-even, same band rule) and for LightGBM C (frozen settings), and the system against each, paired | Reported (D127) | — | — | System over approving everyone +14.8%; over the scorecard **+3.4% [+2.6%, +4.3%]** (scorecard +11.0%, age 0.699); over LightGBM C −0.3% [−0.8%, +0.1%], level (LightGBM C +15.2% at 10.7% declined) |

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

## Validation result (step 6, 6 December; `reports/decision_policy.md` section 12)

**Every gate passes, and no measure shows a gap from out of fold.** By the table above, the reading is **go** to
the test fold. Step 7 (manager with owner) decides. Of the six expectations, four held and two did not:

| Expected | Observed | Held |
| --- | --- | --- |
| 1. Declined 9.3–10.3% | 9.93% | yes |
| 2. Age ratio 0.79–0.83, most likely a pass | 0.8003, a pass by 0.0003 | yes |
| 3. Lift +12% to +16% | +14.0% | yes |
| 4. Reviewed 4–6%, 0.6–0.8% bureau-led | 5.1%; 0.59% | no, by 0.01 points (immaterial) |
| 5. Every other gate passes | All pass | yes |
| 6. D118: no significant difference | LightGBM level; **XGBoost better** | **no** |

Two things for step 7:
- **The age gate passes on a knife edge.** 0.8003 [0.780, 0.820] could land either side of 0.8 on the test fold.
  Both sides are pre-registered: at 0.75–0.8, D98's fallback applies. With 5% false declines by reviewers it is 0.798.
- **D118 found XGBoost C better on age at the same decline rate:** +0.014 [+0.003, +0.026], and more profitable too
  (+0.1% to +1.4%). LightGBM C is level. D105 says this is reported to the owner and does not switch the model. Two
  cautions apply. First, it is one of two comparisons; with a 97.5% interval to allow for both, it still excludes
  zero, but barely: [+0.001, +0.028]. Second, it compares two-way policies at one decline rate, not the whole system. A switch would mean a new
  decision, a refreeze on XGBoost's out-of-fold predictions and a new validation run, all before the test fold.

**Step 7 (6 December, D129): go.** The owner keeps CatBoost C, as D105 says; the D118 finding is disclosed, not acted
on. Conditions for the test-fold code: `docs/20_phase7_go_no_go.md`.

## Test result (step 9, 6 December; `reports/test_result.md`, commit `209403d`)

**The single look, once, on the Mac, at commit `b28d907`** (one attempt recorded in `reports/test_attempt.json`).
Reading by the pre-registered table (D119, D130):

- **Every gate passes, the age gate by D98's 0.75 fallback**, and the lift's interval excludes zero, so the system
  does what validation said.
- **Lift +14.8% [+13.2%, +16.5%]**, 9.91% declined, default among auto-approved 4.95%, thin file and gender pass,
  reasons 100% with none hidden.
- **Age ratio 0.7941 [0.774, 0.814]: below 0.8 and above 0.75.** D98 applies, and the model card states the 0.75 gate
  and why. No exception is needed.
- **No measure differs significantly from validation (D130).** None falls outside validation's interval either (D119
  as written).
- **E5:** the system beats the stage C scorecard by +3.4% [+2.6%, +4.3%] and is level with LightGBM C.

