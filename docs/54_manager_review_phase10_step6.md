# P01 Credit Default Risk — manager review of Phase 10 step 6, and the step 7 brief

*15 December 2026. Reviewed: `afc0fef` (pushed, tree clean), `reports/shadow.md`, D347–D349. Decisions D350–D355.*

## Verdict

**Step 6 is accepted (D350).**
- **R6.1 passes on the Mac for S0–S4.** Each run's 52,000 decisions were scored, a second run was identical, the
  stored table reproduced, the log files were unchanged, and no logged category fell outside the training lists.
- **S0 is exact on the Mac.** All 52,000 shadow PDs equal the challenger's stored validation PDs (largest difference
  0). That is better than the 1e-7 tolerance, and it confirms that D328's 6e-8 was a Linux-against-Mac difference only.
- **Every share and route count equals the VM's.** So the SHAP-based review flags did not flip between platforms here
  either.
- D347–D349 are accepted. The owner's choice to keep shadow offline (D347) is recorded as the owner's.

## Findings

**1. The disagreement share needs one definition before step 8 (D352).** S0 gives three candidates:

| Definition | S0 decisions | Share |
| --- | ---: | ---: |
| Routes differ (any of the six moves) | 2,820 | 5.42% |
| Approval differs (one system approves, the other does not) | 1,997 | 3.84% |
| Outright swaps (approve ↔ decline, no review on either side) | 755 | 1.45% |

A test can only randomise on what is known when the decision is made, and that is the route, not the reviewer's
answer. So the route-level share, 5.42%, is the design share. Step 8 shows 3.84% and 1.45% as sensitivity rows,
because reviewers who decide as the other system would dilute the effect. A design that reaches 80% power only at
5.42% says so plainly.

**2. The share is stable across scenarios: 4.86% to 5.71% (D351).** None of the drifts S1–S4 move it much, so the
shadow share is not a drift signal. It is not added as a monitor. One detail is worth reporting: under S3's feed loss,
the champion alone approves more often than the challenger alone (1,079 against 998), the only run where that holds.

**3. The challenger sends fewer files to review (D353).** In S0 the challenger reviews 2,417 decisions (4.65%) and the
champion 2,580 (4.96%). Most of the difference is bureau-led reviews (245 against 312). This goes in the Phase 10
report as reviewer load. It is not a gate.

## Decisions

| ID | Decision |
| --- | --- |
| D350 | **Step 6 closed.** R6.1 passes on the Mac for S0–S4; S0 equals the stored validation PDs exactly; D347–D349 accepted |
| D351 | **The shadow share is reported, not monitored:** 4.86%–5.71% across S0–S4 |
| D352 | **Step 8's disagreement-only design randomises where routes differ:** S0's 5.42% is the design share, with 3.84% (approval differs) and 1.45% (outright swaps) as sensitivity rows. This settles D343 |
| D353 | **Reviewer load is reported:** challenger 4.65%, champion 4.96% of S0 decisions; bureau-led reviews 245 against 312 |
| D354 | **Step 7 brief below** (D287) |
| D355 | **Step 7 keeps step 5's discipline:** 7a commits S5's strength and its probabilities, with a fingerprint, before 7b runs S5 and its null twin once on half B; the M8 re-reading of S0–S4 is post hoc and labelled so |

## Step 7 brief (D287; R7.1–R7.3, and M8's minimum)

**7a, on half A only, by simulation:**
- S5 as a hook built the same way as S2's `young_thin_campaign`. From week 5, under-25 draws come only from the
  under-25s whose champion PD is above the under-25 median. The strength is the share of young draws so restricted.
- Choose the smallest strength on a grid that gives M6 at least 0.95 probability of alerting within 13 weeks of
  week 5 (R7.1).
- At that strength, compute the null twin's probability of no M6 alert in 26 weeks (R7.2; committed only if at least
  0.9). Also compute the estimator's error tolerance at 0.9 coverage (R7.3).
- Commit all of it in a config with its fingerprint (`configs/s5.yaml`).
- If no strength reaches 0.95, S5 runs at full strength and R7.1 carries its computed probability, as D296 provides.

**7b, on half B, once:**
- S5 and its null twin through the replay harness Phase 9 used, under the guard of step 5b: a clean tree, `s5.yaml` in
  HEAD's history, and its fingerprint reproduced.
- R7.1–R7.3 are judged against the committed numbers.
- A second run must reproduce the first.

**M8's minimum (D246):** no M8 alert on fewer than 1,200 matured band files. Readings below that are reported as
provisional. S0–S4 are re-read under the minimum, post hoc and beside the record, never as a test.

**Where:** the VM can do 7a and test everything. 7b runs on the Mac, as Phase 9's scenarios did. Every hand-over lists
its skips (D321).

**Done when:** `configs/s5.yaml` is committed before 7b, R7.1–R7.3 are recorded, and the M8 re-reading is in the
monitoring report beside the record.

## Instructions

**Owner:** nothing to run now. Commit this review (`docs/54` and the decision-log rows D350–D355) with the engineer's
next hand-over. Then ask the engineer for step 7a.

**Engineer:** step 7a under the brief: the S5 hook, the strength search on half A, `configs/s5.yaml` with R7.1–R7.3's
probabilities. Do not run S5 on half B.
