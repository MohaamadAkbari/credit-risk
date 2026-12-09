# Test fold: the frozen decision policy (E5)

*2026-12-06; policy fingerprint `a524b440a9fdd01f`; commit `b28d907`; macOS-27.2.1-arm64-arm-64bit. 46,127 applicants, observed default 8.08%, mean predicted 8.00%. Produced once by `make policy-test` (D92); the table and what each outcome means were fixed beforehand (`docs/19_phase7_preregistered_results.md`, D119, D124).*

| Measure | Gate | Validation | This fold [95% CI] | Gate result |
| --- | --- | --- | --- | --- |
| Profit lift over approving everyone | ≥ +10% | +14.0% | +14.8% [+13.2%, +16.5%] | pass |
| Lift per application | reported | +16.5% | +18.1% | – |
| Declined (auto + reviewer) | ≤ 10.5% | 9.93% | 9.91% | pass |
| Sent to review; of which bureau-led | reported | 5.1% | 5.1%; 0.53% | – |
| Default among auto-approved | ≤ 6.5% | 5.1% | 5.0% | pass |
| Default among all approved | reported | 5.5% | 5.4% | – |
| Thin-file profit per 1,000 against approving everyone | ≥ | 64.8 vs 51.0 | 68.2 vs 52.4 | pass |
| Thin-file approval ratio | ≥ 0.92 | 0.940 | 0.932 | pass |
| Gender ratio among repayers | ≥ 0.8 | 0.967 | 0.962 [0.956, 0.968] | pass |
| **Age ratio among repayers** | ≥ 0.8; 0.75 fallback | 0.8003 | **0.7941** [0.774, 0.814] | 0.75 fallback |
| Reasons: shown, named reason for every possible decline; hidden cited | 100%; 0 | 100.0%; 0 | 100.0%; 0 | pass |

**If reviewers wrongly decline good applicants (D115):** 5%: lift +14.2%, age ratio 0.791; 10%: lift +13.7%, age ratio 0.788.

**The band:** +1.12 per 1,000 (approve side +1.26, decline side -0.14).

## E5: money against the alternatives (D127)

| Policy | Lift over approving everyone | Declined | Reviewed | Default, auto-approved | Age ratio | System over it [95% CI] |
| --- | --- | --- | --- | --- | --- | --- |
| **The system** (CatBoost C, frozen policy) | +14.8% | 9.9% | 5.1% | 5.0% | 0.794 | – |
| Approving everyone | – | 0.0% | 0.0% | – | 1.000 | +14.8% |
| Stage C scorecard, own break-even, 5% band | +11.0% | 11.4% | 5.0% | 5.2% | 0.699 | +3.4% [+2.6%, +4.3%] |
| LightGBM C, frozen settings | +15.2% | 10.7% | 5.0% | 4.8% | 0.792 | −0.3% [−0.8%, +0.1%] |

## Against validation

A gap is a significant two-sample difference, whose 95% interval allows for both folds' noise (D130). D119's original rule (this fold's value outside validation's 95% interval) is shown beside it.

| Measure | Validation [95%] | This fold | Outside validation's interval (D119 as written) | Difference [95%, both folds] | **Gap (D130)** |
| --- | --- | --- | --- | --- | --- |
| lift | +14.0% [+12.3%, +15.7%] | +14.8% | – | +0.83 pts [-1.56 pts, +3.21 pts] | no |
| age ratio | 0.800 [0.780, 0.820] | 0.794 | – | -0.006 [-0.035, +0.022] | no |
| gender ratio | 0.967 [0.961, 0.973] | 0.962 | – | -0.005 [-0.014, +0.003] | no |
| declined | 9.93% [9.66%, 10.20%] | 9.91% | – | -0.02 pts [-0.40 pts, +0.37 pts] | no |
| reviewed | 5.14% [4.94%, 5.34%] | 5.14% | – | -0.00 pts [-0.29 pts, +0.28 pts] | no |
| default auto approved | 5.06% [4.84%, 5.28%] | 4.95% | – | -0.11 pts [-0.41 pts, +0.20 pts] | no |

## Reading by the pre-registered outcome table (D119, D130)

- Every gate passes (age by D98's 0.75 fallback) and the lift's interval excludes zero: the system does what validation said; Phase 8 starts
- Age ratio 0.75-0.8: D98's fallback applies; the model card states the 0.75 gate and why

**Attempts at the single look (F1):** 2026-12-06T18:31:17 (commit b28d907).
