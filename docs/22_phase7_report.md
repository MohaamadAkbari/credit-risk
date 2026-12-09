# P01 Credit Default Risk — Phase 7 report: the decision policy

*6 December 2026. What Phase 7 set out to do, how it was done, what it found, and what it leaves for Phases 8–10.
Plan: ADR 0012 (D111–D130). Numbers: `reports/decision_policy.md` (tuning and validation) and `reports/test_result.md`
(the single look at the test fold).*

## In one paragraph

Phase 7 built the decision layer around the frozen CatBoost model: a cost-based cutoff, a manual-review band, a rule
for declines that rest on missing bureau history, and named reasons for every decline. Every setting was tuned on
out-of-fold training predictions and frozen after the owner's decisions. It was confirmed unchanged on validation and
then scored once on the untouched test fold. **On the test fold the system gains +14.8% [+13.2%, +16.5%] in profit
over approving everyone and +3.4% [+2.6%, +4.3%] over the industry-standard scorecard. It declines 9.9% and passes
every gate, the age gate at the owner's 0.75 fallback** (0.794 against a target of 0.8). No test measure differed
significantly from validation, and nothing was adjusted after either.

## How the phase ran

| Step | What happened | Record |
| --- | --- | --- |
| Plan | Protocol, experiment designs, gates and expected results written before any policy was fitted | ADR 0012, D111–D122 |
| Experiments | E1–E4, E6, E7 and the D53 rule on 215,251 out-of-fold predictions; all seven expectations held | `reports/decision_policy.md` §1–11 |
| Manager review | The band was mostly a check on loans the model would approve anyway; E3b, cache keys, gate conventions | `docs/18_…`, D123–D127 |
| E3b | A band re-chosen with a risk-scaled catch rate kept 78% of the value and became primary | D123 |
| Owner decisions | 10% binding decline cap; 5% review capacity; D53 files to review; D13 signed; false declines 0 for planning | D128 |
| Freeze | Policy and fingerprint in `configs/phase7.yaml`; result table written before validation | `docs/19_…` |
| Validation | Every gate passes, no gap; D118 found XGBoost C better on age; owner kept CatBoost | `reports/decision_policy.md` §12, D129 |
| Test-fold code | Built, rehearsed on training data, reviewed. The review replaced the gap rule (D130) and added an attempt record against a silent second look | `docs/20_…`, `docs/21_…` |
| The single look | Once, on the Mac, at commit `b28d907`, one attempt | `reports/test_result.md` |

## What we found

1. **The decline cap and the age gate pull the same way.** The profit-optimal cutoff is the break-even (17.0% against
   16.7%), where 12.1% are declined. A binding 10% cap moves the cutoff to about 18% and costs about 0.3 points of
   lift. In exchange it raises the age ratio among repayers by about 0.05. It is the only lever that brings the age
   ratio near 0.8 without a rule that targets anyone.
2. **Where the review band earns its money matters more than how much it earns.** Ranked with a flat 30% catch rate,
   86% of reviewed files were loans the model would approve anyway. Their value came entirely from reviewers spotting
   defaulters among applicants the model rates as safe. With a catch rate that falls in safer files, the band moved
   towards the cutoff and kept 78% of its value. On test the band adds about +1.1 per 1,000 of principal. It remains
   a bet on reviewers: it stops paying if they wrongly decline 20% of the good applicants they see.
3. **The economics decide much of the fairness outcome.** Across plausible margins and losses, the break-even runs from
   8% to 26%, and the age ratio from 0.46 to 0.91. A term-scaled margin would decline about 16% and push the age ratio
   to about 0.67.
4. **A conformal "unsure" zone is the wrong tool for this decision** (+5.5% lift against +15.0% for the expected-gain
   band). It sits where the two classes' errors balance, far below the break-even, so it declines 29% of applicants.
5. **Explanations are complete.** Every feature is now in a named reason group, and 100% of possible declines cite at
   least one shown reason. About 5% of declines rest mainly on missing bureau history; reviewing them costs about 0.5
   per 1,000 of principal.
6. **The models are interchangeable on money.** On test, LightGBM C under the same settings is level with the system.
   On validation, XGBoost C was slightly better on age at an equal decline rate. The pre-registered choice stands,
   disclosed (D129).
7. **Inference is platform-independent, even though training is not.** The saved CatBoost model scores identically on
   Linux and macOS (to 1e-16). Phase 8 needs exactly this.

## The single look

| | Validation | Test |
| --- | --- | --- |
| Lift over approving everyone | +14.0% [+12.3%, +15.7%] | **+14.8% [+13.2%, +16.5%]** |
| Declined / reviewed | 9.93% / 5.1% | 9.91% / 5.1% |
| Default among auto-approved | 5.1% | 4.95% |
| Gender ratio | 0.967 | 0.962 |
| Age ratio | 0.8003: passes 0.8 | **0.794: D98's 0.75 fallback** |
| Reasons: complete, none hidden | 100%; 0 | 100%; 0 |
| System over scorecard / over LightGBM C | — | +3.4% [+2.6%, +4.3%] / −0.3% [−0.8%, +0.1%] |

**Reading by the pre-registered table:** every gate passes, the age gate by the fallback; the lift's interval
excludes zero; no gap. Per D119: "the system does what validation said; Phase 8 starts".

## How well we predicted ourselves

| Set | Held |
| --- | --- |
| Out of fold, written before the first run (D121, D123) | 8 of 8 |
| Validation, written before it was read (`docs/19`) | 4 of 6. Bureau-led share 0.01 points under its range; D118 found XGBoost better, not level |
| Test, fixed in D119, D124 and D130 | The outcome fell in pre-registered rows, with no surprise |

## What we changed on the way, and why it was allowed

Every change was made before the data it affects was read, and is written down:
- **D123:** the risk-scaled band, after the band was found to be approve-side.
- **D124:** gate conventions.
- **D125:** cache keys, after a stale-result bug.
- **D130:** the gap rule, after the rehearsal showed D119's rule raised false gaps two times in three.
- **F1:** the attempt record, after the review found a crash could hide a second look.

No setting was changed after validation or test.

## Carried forward

| To | Item |
| --- | --- |
| Phase 8 | Serve the frozen policy as it is: cutoff, band threshold, D53 rule, reasons. Confirm serving-platform predictions (D110; Linux already reproduces to 1e-16). Latency under 1 s at p99 (D16) |
| Phase 8 | Log every reviewer decision, so the catch rate and false-decline rate stop being placeholders |
| Phase 9 | Monitor the age ratio (0.794, between its gates), calibration by gender and age (D106), the decline rate against the cap, and drift |
| Phase 10 | XGBoost C as challenger (D129); real economics and reviewer data, then re-run the Phase 7 protocol; reject inference |
| Owner, any time | Real margin, LGD, review cost and reviewer accuracy (D06–D09): each changes the cutoff, the band, and the age ratio |
