# ADR 0012 — Phase 7 plan: the decision policy around a frozen model, and one look at the test fold

**Date:** 2026-12-05 · **Status:** Accepted (Claude as senior engineer, on the owner's instruction of 5 December to
"start working on Phase 7" after the manager's pre-Phase 7 review; written **before any policy was fitted**; the owner
may overturn any of it). **Reviewed by the manager on 6 December and accepted with amendments D123–D127** (end of
this record; `docs/18_manager_review_phase7.md`). Five items are **owner decisions** and stay open until the owner makes them (D122). ·
**Related:** D02, D08–D14, D16, D22, D23, D53, D54, D72, D73, D92, D98, D105, D110, ADR 0002, ADR 0003, ADR 0006,
ADR 0011, `docs/16_pre_phase7_review.md`

## Context

The model is fixed: CatBoost on the 158 stage C features, five seeds, seed 42 reported (D105). At the break-even
cutoff (16.7%) it gains +12.5% [+10.7%, +14.4%] over approving everyone on validation, declines 12.1% of applicants
(D14's cap is 10%) and fails only the age gate (0.773 [0.753, 0.794] among repayers against 0.8). Of its declines,
7.4% rest mainly on missing bureau history (D53), and about 10% lead with a feature no reason group names (D110).

Phase 7 chooses what happens around the model: the cutoff, the manual-review band and its size, the rule for
bureau-led declines and the applicant-facing reason names. It then scores the finished system on the test fold once
(D92). The pre-Phase 7 review (`docs/16_pre_phase7_review.md`, section 6) recommends the protocol below; this ADR
adopts it and fixes the details before any policy is fitted.

## Decisions

### D111 — Tune on out-of-fold training predictions, confirm on validation, read the test fold once

1. **Tune** every policy setting (cutoff, review band, conformal zone, D53 and E7 rules) on CatBoost C's out-of-fold
   predictions for the training fold: 215,251 applicants, from the five person-grouped CV models of seed 42 (D99).
2. **Confirm** the frozen policy on the validation fold (46,133 applicants): same metrics, same code, no change of
   any setting. Settings carry over as **probabilities and money thresholds**, not as shares (a cutoff is a PD; a
   review band is a minimum expected gain per file), so shifts in the score distribution show up as shifts in the
   shares, where they can be seen.
3. **Score the test fold once** (E5, D92) with the confirmed policy, through `make policy-test`, which refuses to run
   unless `configs/phase7.yaml` holds a frozen policy, and refuses to run a second time (it records the result and
   the policy's fingerprint, and stops if the record exists).

- **Why:** the validation fold already chose the model (D105); tuning the policy on it too would leave nothing honest
  before the test. The out-of-fold set is about five times larger, so the curves are smoother.
- **Known gap:** out-of-fold predictions come from models fitted on 80% of the training fold, validation predictions
  from the full-fold model. Validation predictions run 0.13 points low (D93). Validation reports every chosen
  setting's shares next to the out-of-fold ones; a difference is reported, never tuned away.

### D112 — The policy sees only predicted risk, loan amount and bureau-record status; never age or gender

- Inputs to any policy rule: the predicted PD, the loan amount (the review band is filled by expected value in money,
  ADR 0003), the loan term (E6 only) and whether the applicant has a bureau record (D53's rule and E7, which the
  business goal D01 names).
- **No rule uses age or gender, directly or by targeting a group** (D23 extends to the decision layer). The age gate
  is met, or not, through score-based levers only: the cutoff, a review band defined on predicted risk, and the D53
  rule.
- Bureau-record status is allowed because it is a credit-history fact the business goal is about, not chosen for its
  correlation with age. Thin-file applicants skew young (D56), so every E7 result reports the age ratio beside it.

### D113 — How a reviewed file is valued

Per application with principal *w*, predicted PD *p* and outcome *y*, with margin *m*, LGD *L*, review cost *c* (share
of principal, D08), reviewer catch rate *e* (D09) and the share *f* of good applicants a reviewer wrongly declines:

| Decision | Profit if repaid (y = 0) | Profit if defaulted (y = 1) | Approved with probability |
| --- | --- | --- | --- |
| Approve | *w·m* | −*w·L* | 1 |
| Review | *w·(1 − f)·m* − *w·c* | −*w·(1 − e)·L* − *w·c* | (1 − f) if repaid, (1 − e) if defaulted |
| Decline | 0 | 0 | 0 |

- Evaluation takes the expectation over the reviewer (no simulated coin flips), so results do not depend on a seed.
- **f = 0 is the primary assumption** (ADR 0002's simplification: reviewers never wrongly decline); E3 reports
  f = 0.1 and 0.2.
- **Files in the band are chosen by expected money gain** over the decision they would otherwise get:
  *w·[EV(review) − EV(approve)]* below the cutoff, *w·EV(review)* above it, with EV from the predicted PD. Capacity is a
  share of applications (files). Only files with a positive expected gain are reviewed.
- **Reviewer declines count as declines** in the decline rate (D14) and in every approval ratio (D72, D73). Approval
  rates use the expected approval probability above.

### D114 — Experiments E1–E7

All on the out-of-fold predictions (D111) unless marked; amount-weighted profit per 1,000 of principal (D54) with the
unit-weighted figure beside it; paired bootstrap 95% intervals (1,000 resamples, seed 42) for the lifts and ratios of
the settings that are carried forward.

| # | Question | Exactly what is run | Output |
| --- | --- | --- | --- |
| E1 | Review capacity | Capacity 0–15% of applications in steps of 0.5 points; cutoff at break-even; band filled by D113's expected gain | Profit and lift by capacity; marginal profit of each extra point; the capacity where it stops paying |
| E2 | Economics | Margin {8, 12, 18}% × LGD {50, 60, 75, 90}% × review cost {0.1, 0.3, 1.0}%; each cell gets its own break-even cutoff and a 5% band | Profit, lift over approving everyone, cutoff, decline rate, band value per cell |
| E3 | Reviewer accuracy | The band chosen at e = 30%, re-valued for e = 0–60% (steps of 5 points), f ∈ {0, 0.1, 0.2}, review cost 0.3% and 1.0% | Profit gain of the band over no band; **break-even catch rate e*** |
| E4 | Cutoffs | Profit curve for cutoffs 5–35% (steps of 0.25 points) with decline rate (applications and principal), default among approved, thin-file guardrails and the age and gender ratios along it; the three-way policy at the chosen capacity; then the conformal "unsure" zone (below) at the same capacity | The chart the owner chooses the decline cap on (D14, D122); approve / review / decline cutoffs and shares |
| E5 | Money on the test fold | Once, at the end (D111): the frozen system against approving everyone, the stage C scorecard (same cutoff and band rule) and LightGBM C, with intervals | The result table of D119 |
| E6 | Term-scaled margin | E4 repeated with each loan's own break-even from its term (ADR 0003): approve when *p* < *m_i / (m_i + L)* | Decline rate, profit and age ratio, flat against term-scaled |
| E7 | Thin file near the cutoff | Within the chosen capacity, thin-file applicants with *p* from the cutoff to cutoff + δ go to review before other files, δ ∈ {0, 2.5, 5, 10} points | Thin-file approval ratio (D72), age ratio, and the profit cost per extra thin-file approval |

**The conformal "unsure" zone (E4).** Split conformal prediction with one threshold per class (Mondrian), calibrated on
the out-of-fold predictions: label "default" is in an applicant's set when *p* is at least the α-quantile of *p* among
defaulters, label "repaid" when *p* is at most the (1 − α)-quantile among repayers. Sets {repaid} are approved,
{default} declined, {both} reviewed; α is set so that the {both} zone holds the chosen capacity. The formulation report
(E4) compares this with D113's band at equal capacity and keeps the more profitable. **Expected before running:** the
D113 band wins. With a calibrated model the value of reviewing a file depends only on its PD and amount, and D113 ranks
by exactly that; the conformal zone is centred where the two classes' errors balance, which is not the break-even,
and it also moves the approve / decline boundary there.

### D115 — The honesty rule, with numbers

The review band's value rests on two placeholders: review cost 0.3% (D08, low confidence) and catch rate 30% (D09,
very low). E3's break-even catch rate *e** decides how the band is reported:

| E3 result (review cost 0.3%, f = 0) | The band is reported as |
| --- | --- |
| e* ≤ 15% (it pays even if reviewers catch half as many defaults as assumed) | **A result**, conditional on the review cost |
| 15% < e* ≤ 30% | **A bet** on reviewer quality: kept only if the owner accepts it as one |
| No band pays at e = 30% | Not used |

The same rule is applied at review cost 1.0% and at f = 0.1, and every combination is reported. **Fairness gains
from the band are assumptions too:** the band approves repayers that the cutoff would decline only because reviewers
are assumed never to decline good applicants. The age ratio is therefore reported with the band at f = 0, 0.1 and
0.2, and if the age gate is met only at f = 0, the model card says so.

### D116 — Declines that rest on missing bureau history go to review (D53)

- A decline whose largest group contribution is the hidden bureau group (D94) cannot be explained honestly, because
  its main cause may never be cited (D53). **Such applicants go to manual review, before any other file**, and use
  capacity first. Their expected review gain (D113) is reported, usually negative: this is the price of D53.
- If the flagged files exceed the capacity, the rest are declined with their shown reasons, and the share is reported.
- Flags come from the seed 42 model's exact SHAP values (D94) on the training fold. The full-fold model has seen
  those rows, so the flag is an in-sample attribution; it does not use the outcome.
- The owner may choose instead to decline them with their shown reasons (D122).

### D117 — Every reason group gets an applicant-facing name before the test fold

`configs/reason_codes.yaml` gets a group for every feature that is still its own group: 94 features, in 15 new
groups and four history-length counts added to `earlier_loans`. Four of the new groups are
hidden (they count in the score but are never cited), because as a reason for refusing credit they would be
sensitive or arbitrary:

| Group | Why hidden |
| --- | --- |
| Household (family status, children, family size, who came with the applicant) | Marital and family status are protected grounds in human-rights law; as a decline reason it reads as discrimination even where it is predictive |
| Contact details (phones, e-mail, phone change date) | Arbitrary to an applicant (joins `PHONE_CHANGE_DAY0`, already hidden) |
| Documents provided (`FLAG_DOCUMENT_*`) | Arbitrary to an applicant (joins `DOCUMENT_COUNT`, already hidden) |
| Identity document date (`DAYS_ID_PUBLISH`) | Arbitrary to an applicant, and an age proxy (D40, D96): identity documents are reissued at fixed ages |

A test requires every feature of the manifest to be in a named group. Regenerating `reports/baselines.md` and
`reports/evaluation.md` changes their reason statistics only (top reasons, hidden share); the owner regenerates them on
the Mac (D104) in the same commit.

### D118 — The D105 check at an equal decline rate

On validation, after the policy is frozen: LightGBM C and XGBoost C get the cutoff that gives the same validation
decline rate as the chosen CatBoost policy, and their age ratio among repayers is compared with CatBoost's (paired
bootstrap). A significantly better alternative is reported to the owner; it does not switch the model (D105).

### D119 — Gates of the finished system, and what each test-fold outcome means (written before the test is read)

Measured on validation (confirmation) and once on the test fold, on the whole system: model, cutoff, band with
reviewer outcomes at the placeholders, D53 rule, reason codes.

| Gate | Threshold | Source |
| --- | --- | --- |
| Profit lift over approving everyone | ≥ +10% (amount-weighted, central economics) | D12, D71 |
| Default rate among auto-approved loans | ≤ 6.5% (also reported for all approved, reviewer approvals included) | D13 |
| Thin-file profit per 1,000 | ≥ approving everyone's thin-file profit | D72 |
| Thin-file approval ratio | ≥ 0.92 × record holders' | D72 |
| Gender ratio among repayers | ≥ 0.8 | D15, D73 |
| Age ratio among repayers | ≥ 0.8; else ≥ 0.75 (D98); else an owner-signed exception or no release | D73, D98 |
| Decline rate | ≤ the cap the owner sets (D122) | D14 |
| Reasons | Every decline has at least one shown, named reason; none cites a hidden group | D16, D53, D117 |

| Test-fold outcome | What it means | What happens |
| --- | --- | --- |
| Every gate passes and the lift's interval excludes zero | The system does what validation said | Phase 8 starts |
| A metric falls outside its validation 95% interval | A gap between folds; the validation figures were optimistic or the folds differ | Reported in the Phase 7 report and the model card with a search for a cause; **no setting changes** |
| Lift below +10% but its interval includes +10% | The target is met within noise on validation and not confirmed on test | Reported; the owner decides whether to ship (D12) |
| Age ratio 0.75–0.8 | D98's fallback applies | Model card states the 0.75 gate and why |
| Age ratio below 0.75, or any other gate fails | The system fails that gate | Owner-signed exception, or no release; never a re-tuned policy |

### D120 — What Phase 7 produces

- `configs/phase7.yaml` (grids, settings, and after D122 the `frozen_policy`); `credit_risk.policy`;
  `make policy` → `reports/decision_policy.md` and `.json` (E1–E4, E6, E7 on out-of-fold predictions; the validation
  confirmation and the D118 check once the policy is frozen), added to `make check-reports`;
  `make policy-test` → the test-fold result (E5), once.
- Updated model card (policy, test result, which age gate applied and why), a Phase 7 report, and these decisions.

### D121 — Expected results, written before the first run

So that the results can be judged against something fixed:
1. The out-of-fold profit-optimal cutoff is within 1 point of the break-even 16.7% (the model is calibrated, D93).
2. At the break-even the out-of-fold decline rate is near validation's 12.1%; a 10% cap needs a cutoff near 19% and
   costs under 1% of profit, and raises the age ratio.
3. Under the placeholders the band pays at every capacity up to 15%, with a falling marginal value (formulation
   report: reviewing pays for PDs between about 1.7% and 21.7%).
4. E3: e* is below 15% at review cost 0.3%; at 1.0% it is higher.
5. The D113 band beats the conformal zone at equal capacity (D114).
6. E6 raises the decline rate to about 16% (ADR 0003's preliminary figure).

### D122 — Owner decisions, scheduled

| Decision | When | Default if the owner does not decide |
| --- | --- | --- |
| The decline cap (D14): binding at 10%, another value, or none | After E4 and E6 (the chart in `reports/decision_policy.md`) | None: the policy is not frozen |
| Review capacity: the share of applications underwriters can take | After E1 | 5% (D11's start value) |
| D53 handling: review (D116) or decline with shown reasons | After E4 | Review (D116) |
| D13 sign-off (default among auto-approved ≤ 6.5%) | Before the test fold | Gate applied as proposed |
| An exception, only if the system ends below 0.75 on age | After the test fold | No release |

## What Phase 7 does not do

Refit, recalibrate or re-choose the model (D105); use validation to choose any setting (D111); read the test fold
more than once (D92); use age or gender in a rule (D112); serve the model (Phase 8).

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Where to tune | Validation fold | It chose the model; nothing honest would remain before the test (review recommendation 1) |
| Where to tune | Cross-fitted policy on validation | Five times fewer applicants than out of fold, and still the fold that chose the model |
| Band ranking | By distance from the break-even PD | Ignores loan size, which ADR 0003 says decides a file's worth; reported as a check only if needed |
| Reviewer model | Simulated reviewer decisions | Adds seed noise to a quantity that is pure assumption; the expectation is exact |
| Age gate | A lower cutoff, or a wider band, for young applicants | A rule targeting an age group (D23, D112) |
| D53 | Approve bureau-led declines | Approves applicants the model prices above the break-even without a reviewer |
| Names | Leave single features unnamed and cite their feature name | Not readable by an applicant (D110) |

## Amendment — manager review, 6 December 2026

Accepted with five amendments, written before any of them is run (`docs/18_manager_review_phase7.md`):

- **D123 — E3b.** The band's gain is reported split into the approve side and the decline side. 86% of the files and
  89% of the value of the 5% band sit below the cutoff, where the flat 30% catch rate is least plausible. A
  risk-dependent catch rate, e(p) = 30% × min(1, p / break-even), is tested, with the band re-chosen under it, and so
  is f = 5%. If the re-chosen band keeps at least half its value at 5% capacity, it becomes the primary band;
  otherwise the band is reported as a bet (D115) and the owner decides.
- **D124 — Gate conventions.** Point estimates decide, and intervals are reported. The decline cap is judged on
  validation and test as at most cap + 0.5 points.
- **D125 — Caches keyed by their inputs** (economics, Phase 7 config, reason groups, model fingerprint).
- **D126 — The reasons gate** is built for validation and test, on every decline, reviewer declines included.
- **D127 — E5 benchmarks:** approving everyone; the stage C scorecard at its own break-even with the same band rule;
  LightGBM C with the frozen settings.

## Owner decisions, 6 December 2026 (D128)

The owner decided the five items of D122 after reading `reports/decision_policy.md` and the manager review:

| Decision | Owner's choice |
| --- | --- |
| Decline cap (D14) | **10%, binding** |
| Review capacity (D11) | **5%** of applications |
| Bureau-led declines (D53, D116) | **Send to review** |
| D13: default among auto-approved ≤ 6.5% | **Signed** |
| Reviewer false declines, planning value | **0** (operations to be asked for a real figure) |

The frozen policy follows from these and from D123: cutoff PD 18.017%, a review band from an expected-gain threshold
of 10,936 per file, a risk-scaled catch rate, and bureau-led declines reviewed first. Out of fold it gains +14.1%
[+13.4%, +14.9%] and declines 10.0%, with an age ratio of 0.794. It is recorded with its fingerprint in
`configs/phase7.yaml`; `make policy` and `make policy-test` refuse an edited copy or changed economics. The result
table for validation and test was written before either was read (`docs/19_phase7_preregistered_results.md`).

## Owner decision and go, 6 December 2026 (D129)

Validation confirmed the frozen policy: every gate passes, with no gap from out of fold
(`docs/19_phase7_preregistered_results.md`). The D118 check found XGBoost C better on age at an equal decline rate
(+0.014 [+0.003, +0.026]). **The owner keeps CatBoost C, as D105 says**: the model was chosen by a rule fixed in
advance, and the finding is disclosed, not acted on. XGBoost C is a candidate for Phase 10's challenger.
**Step 7: go** to the test fold, after step 8 meets the conditions in `docs/20_phase7_go_no_go.md`.

## Amendment — manager review of step 8, 6 December 2026 (D130)

**A test-fold gap is a significant two-sample difference.** A measure shows a gap from validation when the 95%
interval of the difference, combining both folds' noise, excludes zero. This replaces D119's rule: "falls outside its
validation 95% interval". The rehearsal on training data showed that rule raises a false gap in about two runs out of
three. D119's rule is still reported beside the new one, and a gap still means "reported, with a search for a cause;
no setting changes". Written before the test fold is read. Also required before the single look
(`docs/21_manager_review_step8.md`): an attempt record written before the test fold is read, so that a crash cannot
hide a second look (F1).

## Result and close-out, 6 December 2026 (D131)

The test fold was read once, on the Mac, at commit `b28d907` (`reports/test_result.md`; one attempt). **Every gate
passes, the age gate by D98's 0.75 fallback** (0.794 [0.774, 0.814]). Lift is +14.8% [+13.2%, +16.5%], and no measure
differs significantly from validation (D130). By D119 the system does what validation said, and Phase 8 starts. Under
D98 no exception is needed; the model card states the 0.75 gate and why. Phase 7 report: `docs/22_phase7_report.md`;
closing review: `docs/23_phase7_closing_review.md`.

