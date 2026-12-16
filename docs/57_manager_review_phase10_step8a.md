# P01 Credit Default Risk — manager review of Phase 10 step 8a

*16 December 2026. Reviewed: `dbc05b1` (on the Mac), `reports/test_design.md` and `.json`,
`docs/iteration_plan.md`, `src/credit_risk/models/test_design.py`, `tests/test_test_design.py`, D375–D377.
Decisions D378–D382.*

## Verdict

**Step 8a is closed. D290's verdict is "keep the champion, close the challenger" (D378, D380).** The Mac's report
equals the VM's to the unit, and 5b's profit point (+0.5294%) was recomputed exactly. D374's rule decided it: neither
primary row reaches 80% power within 2 years of enrolment.

| Primary design (D118's effect) | Per arm | Enrolment | Power within 2 years |
| --- | ---: | ---: | ---: |
| Whole traffic | 1,957,210 | 37.6 years | 0.09 |
| Disagreement-only, routes differ (5.42%) | 10,749 | 3.8 years | 0.53 |

I rechecked the arithmetic by hand: the sample-size formula, weeks of enrolment (2n / (share × 2,000)) and power
within 104 weeks all agree. The holdout sizes follow from their formulas. D375–D377 are accepted.

## Findings

**1. D375 corrects my brief, and it is right.** D373 called +0.73% "of approve-all profit". It is the challenger's
profit over the champion's, minus 1, from Phase 7's paired difference at equal decline (D342). The engineer used the
number as measured and recorded the correction before the result. The verdict does not depend on it: at either
reading the primary design is years outside the horizon.

**2. The brief also asked for the wrong SD, and the engineer silently did the right thing (D379).** The brief said
"the paired difference per application, challenger minus champion". An A/B test gives each applicant one system, so
the arms are independent and the variance is σ²(challenger) + σ²(champion). That is what the code uses. A paired SD
would be far smaller, because the systems agree on 95% of applicants, and it would size a test that cannot be run.
The choice was right, but a departure from a brief gets a decision row (as in D321). This is that row.

**3. The swaps row is a real option, correctly kept out of the verdict.** Randomising only outright swaps reaches 80%
power in 1.4 years. But it carries 36% of the profit difference and none of the review routes. Running it would test
a different, smaller question than "is the challenger system better". D374 was written for exactly this case.

**4. A disagreement-only test needs both systems scored live (D381).** "Routes differ" is known only if the
challenger is scored at decision time. Step 6 built the shadow offline from the log (D347), so the service cannot run
this design today. The iteration plan's "if the test is ever run" paragraph must say so, and `docs/limitations.md`
must carry it.

**5. The report does not refuse a failed reproduction (D382).** If 5b's point is recomputed differently,
`test_design.py` prints "**no**" and still writes a verdict. It should exit 1 and write nothing, as `challenger-5b`
does. It reproduced, so nothing is wrong on the record, but the guard is missing.

**6. D290's full wording (D380).** D290 says "otherwise keep the champion, close the challenger". The report and the
plan say only "keep the champion", and the plan still describes the challenger as scored in shadow.

## Decisions

| ID | Decision |
| --- | --- |
| D378 | **Step 8a closed;** D375–D377 accepted, D376's targets included (±0.15 on *c*, ±0.10 on O/E above the cutoff). Under O2 both holdouts stay designs. Running either is the owner's decision (D132, D214) and is not taken in P01 |
| D379 | **The test's SD is per arm, not paired:** independent arms, variance σ²(challenger) + σ²(champion), as built. The brief's "paired difference" bullet is withdrawn |
| D380 | **D290's verdict in full: keep the champion, close the challenger.** XGBoost C is no longer a candidate for promotion or for a test. `configs/challenger.yaml` (`1f5cf5e7`), the shadow package `0d7049b7790f` and every step 5–6 report stay on record. No further shadow scoring. It reopens only if (a) traffic reaches about 3,800 a week, after `make test-design` is rerun, or (b) a retrain produces a new challenger, which replaces it |
| D381 | **A disagreement-only test needs live dual scoring,** which the service does not have (D347). It goes in the iteration plan as a precondition and in `docs/limitations.md` |
| D382 | **`make test-design` refuses** (exit 1, no report written) unless 5b's point is recomputed exactly; a test plants a different stored point |

## Instructions

**Owner:** nothing to run now. Commit this review and the decision-log rows (D378–D382) now, or with the engineer's
next hand-over.

**Engineer:** in the 8b hand-over, start with the 8a fixes, then 8b–8d as briefed in `docs/56`:
1. **D382:** the guard in `test_design.py` and a test for it.
2. **D380:** `docs/iteration_plan.md` gives the verdict in full and marks the challenger closed, with D380's two ways
   it reopens. Section 1's challenger and shadow rows read "closed (D380), kept on record".
3. **D381:** the plan's "if the test is ever run" paragraph names live dual scoring as a precondition.
4. **8b `docs/limitations.md`:** the list in `docs/56`, plus D379's correction (the brief's error, not the result's),
   D381, and the swaps row as an untested option.
5. **8c and 8d** as briefed. The report and the model card lead with D380's wording. The model card states that the
   recommendation rests on validation only (D342) and on a test that does not fit the horizon.

**Done when:** as in `docs/56`. The final hand-over runs `make lint`, `make test` and `make check-reports` with no
arguments on the Mac, all green, with skips listed (D321).
