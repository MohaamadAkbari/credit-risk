# P01 Credit Default Risk — manager review of Phase 10 step 7a, and the step 7b brief

*16 December 2026. Reviewed: `9c2de92` (pushed, tree clean), `configs/s5.yaml`, `reports/s5_strength.md`,
D356–D358. Decisions D359–D363.*

## Verdict

**Step 7a is accepted (D359).**
- S5's strength, **0.5**, and its probabilities are committed with a fingerprint before half B is read.
- The Mac recomputed the first 100 series identically, so the VM's stored series stand as the record.
- M6 is computed with the monitors' own code, against the frozen v2 lines.
- D356–D358 are accepted.

| Row | Committed | Reading |
| --- | --- | --- |
| R7.1 | Strength 0.5: an M6 age-band alert in weeks 13–17 with probability 0.954 (95% [0.945, 0.963]) | Accepted as the rule chose it (D360) |
| R7.2 | The twin: no M6 alert in weeks 13–26, 0.989 | Clears 0.9; committed |
| R7.3 | Tolerance 0.027 (coverage 0.905) | Accepted, with a stated limit (D361) |

## Findings

**1. The 0.954 borderline is handled correctly (D360).** The rule was written before the simulation: the smallest
grid strength whose estimate reaches 0.95. Moving to 0.55 after seeing 0.954 would be choosing on the result. 0.954
is recorded with its Monte Carlo interval. Every number is above D278's 0.9 line, so no row needs a "coin-flip"
label.

**2. S5 is a favourable test of the estimator, and the record must say so (D361).** S5 selects young applicants on
the champion's own PD, and the estimated ratio weights each applicant by one minus that same PD. So the estimator
can see exactly the shift S5 makes. That is why the simulated estimated and true ratios agree so closely (0.697
against 0.699).

R7.3 therefore shows the estimator tracks a shift the model can see. It does not show the estimator tracking a shift
the model cannot see, such as risk that is not in the inputs. That case is the one that matters for reject
inference, and S4's silent decay is the closest Phase 9 came to it. This goes into `docs/limitations.md` in step 8.

**3. M6's 13-week window sets a floor on detection (D362).** No 13-week window exists before week 13, so "within 13
weeks of week 5" really means weeks 13–17. The first window still holds four unrestricted weeks. In a live service
past its first quarter, a window exists every week and detection would come earlier. The Phase 10 report states this
when it reports R7.1. Nothing is changed.

## Decisions

| ID | Decision |
| --- | --- |
| D359 | **Step 7a closed;** D356–D358 accepted; `configs/s5.yaml` (strength 0.5) is the commitment 7b reads |
| D360 | **R7.1 stands at 0.954** with its interval [0.945, 0.963]. The strength is not revisited |
| D361 | **Limitation recorded:** S5 selects on the champion's PD, which the estimator itself weights by; R7.3 shows the estimator tracks shifts the model can see, not hidden ones. Into `docs/limitations.md` (step 8) |
| D362 | **Detection latency:** M6 cannot alert before week 13 of a fresh run; the Phase 10 report says so beside R7.1 |
| D363 | **Step 7b brief below** |

## Step 7b brief (D287, D354, D355)

**What runs:** S5 and S5-null on half B through Phase 9's replay harness: in-process, the same path as S0–S4, the v2
thresholds, and outcomes on the central schedule. Both take seed 1865. S5 uses `s5.campaign` at the strength read from
`configs/s5.yaml`; S5-null uses `s5.campaign(0.0)`, which draws exactly as S0's select does. The strength is read
from the committed file, never typed.

**Guard (as 5b, D335):** the run refuses if:
- the tree is dirty;
- `configs/s5.yaml` is not in HEAD's history;
- its fingerprint does not reproduce;
- the stored series no longer give the same choice.

The first run stores its outputs with the commit. A second run must reproduce them, or it exits without replacing
anything.

**Judging rules as code first (D227's way):** R7.1–R7.3 are written as functions in `monitor/expected.py`, each tested
with a passing and a failing case, before S5 runs.
- **R7.1:** the first M6 age-band alert (budget or fixed) falls in weeks 13–17.
- **R7.2:** S5-null has no M6 alert of the four lines in weeks 13–26.
- **R7.3:** the absolute difference between the estimated and true age-band ratios, pooled over weeks 5–17 from the
  log with the simulated outcomes, is within 0.027.

**M8's minimum (D246, D287):** S0–S4 and S5 are re-read with no M8 alert counted on fewer than 1,200 matured band
files; readings below it are marked provisional. This is a post hoc reading in a new report beside the record. It
never edits the frozen v2 config or the stored Phase 9 outputs.

**Report:** `reports/s5.md`, in `make check-reports`. It holds R7.1–R7.3 against the committed numbers, the S2 and S5
contrast (D236: S5 moves the ratio among repayers through composition), D361's limit and D362's latency, and the M8
re-reading.

**Where:** the code and tests on the VM, with the S5 runs replaced by a short synthetic run there. The real 7b runs
on the Mac, as Phase 9's scenarios did. Every skip is listed (D321).

**Done when:** S5 and S5-null have run once on the Mac under the guard, R7.1–R7.3 are judged by the committed rules,
`reports/s5.md` reproduces, and the M8 re-reading is recorded.

## Instructions

**Owner:** nothing to run now. Commit this review (`docs/55` and the decision-log rows D359–D363) with the
engineer's next hand-over. Then ask the engineer for step 7b.

**Engineer:** step 7b under the brief: the S5 scenarios and guard, R7.1–R7.3 as tested rules, the M8 re-reading, and
the report. S5 does not run on half B until the code is committed.
