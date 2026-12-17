# P01 Credit Default Risk — manager review of Phase 10 step 5b, and the step 6 brief

*15 December 2026. Reviewed: `64e9599` (the read, on Darwin arm64), `e7453dc` (its report, pushed),
`reports/challenger_5b.md`, D338–D339. Decisions D340–D346.*

## Verdict

**Step 5b is accepted, and step 5 is closed (D340).**
- The challenger was read once, from a clean committed tree, under its committed policy `1f5cf5e7`.
- R5.2 and R5.3 pass, so D290's first two conditions hold. Whether to recommend a test now turns only on condition 3,
  a design within the owner's horizon (step 8).
- D338 and D339 are accepted.

| Row | Result | Reading |
| --- | --- | --- |
| R5.1 | 0.982 [0.888, 1.076] in (0.14, 0.18] (champion 1.161 [1.068, 1.254]) | Reported, not judged (D341) |
| R5.2 | Every gate passes. Lift +14.57%, declined 9.89%, default among auto-approved 5.08%, thin-file 0.941, gender 0.963, age 0.819 | Pass (null 0.9999) |
| R5.3 | Profit +0.53% [+0.03%, +1.06%]; age ratio +0.0191 [+0.0085, +0.0309] | Pass (nulls 0.988, 0.991). Not new evidence (D342) |

## Findings

**1. R5.1 must not be read as "the challenger is better calibrated" (D341).** The band (0.14, 0.18] was chosen
after looking at the champion's validation PDs (D202). So the champion's reading in it carries that selection, and
the challenger's does not. D334 already showed the champion's excess is offset in the next band.

The challenger reading about 1.0 in the same band is what D334's explanation predicts. It is not a calibration
advantage, and no report may present it as one.

**2. R5.3 agrees with D118 and adds nothing new (D342).**
- D118 compared the two-way policies at an equal decline rate: profit +0.73% [+0.09%, +1.37%], age +0.014
  [+0.003, +0.026].
- The full systems, each under its own committed policy, give +0.53% [+0.03%, +1.06%] and +0.019 [+0.009, +0.031].

These are the same applicants and the same fold. The profit interval's lower bound is +0.03%, nearly zero. The
summary line stands: not worse, not shown better.

**3. The systems differ on 5.33% of applicants, by route (D343).** That is 2,459 of 46,133.
- In 937 of them, only the challenger approves: 384 the champion declines, and 553 it sends to review.
- In 663 of them, only the champion approves.

The rest move between review and decline. This matters in two places:
- **Step 8's disagreement-only test design (D294).** The unit there is an applicant whose final decision can differ.
  A review route's final decision depends on the reviewer. So 5.33% is an upper bound, and the design must say how
  review routes count.
- **D288's reject-inference point.** The 937 applicants only the challenger approves are the ones the champion's
  shadow can never learn outcomes for.

**4. Nit (D344).** The gate table mixes `True` and `pass`. Print every gate as pass, fallback or fail.

## Decisions

| ID | Decision |
| --- | --- |
| D340 | **Step 5 closed.** R5.1 reported; R5.2 and R5.3 pass; D290 conditions 1–2 hold; D338–D339 accepted |
| D341 | **R5.1 is read as consistent with D334, not as a calibration advantage.** Only the champion's band reading carries D202's selection. The Phase 10 report and model card say so |
| D342 | **R5.3 is reported beside D118's two-way result,** as a re-read of the same fold. The recommendation (D290) never cites it as proof of improvement |
| D343 | **Step 8's disagreement-only design** counts applicants whose final decision can differ, states how review routes are treated, and takes its share from step 6's S0 shadow (D294). Validation's 5.33% route share is an upper bound and a cross-check |
| D344 | **Gate tables print pass, fallback or fail,** fixed in the step 6 hand-over (5b's report is regenerated and must otherwise reproduce) |
| D345 | **Step 6 brief below** (D286, R6.1) |
| D346 | **The challenger's shadow package is not registered** (D323, D337). It is an offline artefact, verified like a bundle |

## Step 6 brief (D286; R6.1)

**What it is.** `make shadow ARGS="--log … --package challenger"` reads each logged decision's 158 inputs (D147),
scores the challenger, applies its committed policy (D53 flags from its SHAP values on the logged inputs), and writes a
`shadow` table keyed by decision id. Offline, from the log. The service and its image are unchanged.

**Packaging (D346).** A shadow package beside the release bundle: XGBoost's native model file, `policy.json` pinned to
`1f5cf5e7`, the reason groups, the input schema, and a manifest of hashes. It loads only through a verifier that checks
every hash and the pinned fingerprint, as `bundle.load` does. The release bundle's code path is not touched. XGBoost is
not added to the serving image.

**Rows and checks:**
- **R6.1 (pre-registered, deterministic):** shadow PDs for every logged decision of S0–S4; a second run identical; the
  logs' SHA-256 unchanged before and after (read with `immutable=1`, D273).
- **Consistency check:** S0 is half B replayed with unchanged inputs, and its logged inputs equal the stored features
  within 1e-12 (D264). So S0's shadow PDs must equal the challenger's stored validation PDs for the same applicants
  within 1e-7, on XGBoost's float32 scale (D328 measured 6e-8 across platforms). The engineer reports the largest
  difference.
- **Reported:** the disagreement share by scenario and route, and the applicants only the challenger approves.

**Where.** The Mac, the reference for XGBoost (D328). On the VM, test with a synthetic log and the stored model, and
list every skip (D321).

**Done when:** R6.1 passes on the Mac, `reports/shadow.md` reproduces in `check-reports`, and the shares are recorded
for step 8.

## Instructions

**Owner:** nothing to run now.
- Commit this review with the engineer's next hand-over: `docs/53` and the decision-log rows D340–D346 are in your
  working tree.
- Then run the step 6 commands from `docs/49` when the engineer hands them over.

**Engineer:**
1. D344.
2. Step 6 under the brief, with tests and `-rs`.
