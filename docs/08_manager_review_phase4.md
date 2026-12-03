# P01 Credit Default Risk — Manager Review of Phase 4 (baselines)

*2 December 2026. Reviewed at commit `571cd2e` ("Phase 4 add baselines"): `reports/baselines.md`, ADR 0005, D68–D70,
the Phase 4 report, and the code in `credit_risk.evaluate.profit` and `credit_risk.models`. Re-run: tests, lint, feature
fingerprints and the baselines (identical output). New checks reload the saved model and score the **validation fold**,
as D63 allows for comparing models; nothing was fitted on it. The test fold was not read.*

## Verdict

The baselines are sound and the bar for Phase 5 stands: **the stage C scorecard gains +8.3% [+6.8%, +9.8%] over
approving everyone**. Its bins are stable from training to validation, it is calibrated, it meets the 6.5% limit on
defaults among approved loans, and every number reproduces.

The review found **one defect, now fixed**: the saved scorecard could not be loaded by any other program. Five more
findings need decisions before Phase 5 starts. Three are for the owner, because they decide what Phase 5 aims at:

1. **Age fairness is a real gap, not noise.** The under-25 approval ratio is 0.66, with a 95% interval of 0.64–0.68,
   against the 0.8 line of D15.
2. **The +10% target depends heavily on the placeholder economics.** Within the ranges ADR 0002 already gives, the same
   scorecard gains anything from +2.2% to +35.7%.
3. **The thin-file goal of D01 cannot be measured against approving everyone.** Every policy declines thin-file
   applicants more often than others.

Two are engineering choices:

4. **The planned Phase 5 tuning would bias the comparison** with the scorecard.
5. **The decline-reason method cites things that are typical**, such as not having a degree.

## Findings

| # | Severity | Finding | Action | Owner |
| --- | --- | --- | --- | --- |
| 1 | High | The saved scorecard could not be loaded outside the script that fitted it | **Fixed in this review**; test added | — |
| 2 | High | Age: under-25 approval ratio 0.66 [0.64, 0.68], below 0.8 (D15) | Decide D15, or the features Phase 5 may use, before Phase 5 | Owner |
| 3 | Medium | The +10% target (D12) holds or fails depending on placeholder margin and LGD | Restate the target against the economics, or confirm it as is | Owner |
| 4 | Medium | "Approve more thin-file applicants" (D01) has no measurable form; every policy declines them more than others | Define a thin-file goal Phase 5–7 can be judged on | Owner |
| 5 | Medium | Tuning Phase 5 on the validation fold and comparing on the same fold flatters gradient boosting | Tune by cross-validation inside the training fold; use validation only to compare finished models | Engineer |
| 6 | Medium | Reasons measured against each feature's best bin cite typical values: "education" for 35% of declines | Measure points lost against the median applicant; owner view on education as a reason | Engineer and owner |
| 7 | Low | The stage B → C scorecard comparison is limited by the 20-feature cap | Word the conclusion as a scorecard result only | Engineer |
| 8 | Low | No end-to-end test of `make baselines`; policies looked up by label text | Add a small end-to-end test; key policies by ID | Engineer |
| 9 | Low | The bootstrap resamples applications, not people (588 people have two) | Note it; the effect is negligible | — |

## Details

### 1. The saved model could not be loaded (High; fixed)

The scorecard holds the rule that sends no-record applicants to the neutral bin (D67). That rule was defined in the
script `credit_risk.models.baselines`, which runs as the main program, so Python recorded it under `__main__`.
Loading `data/models/baselines.pkl` from any other program failed. That breaks the scorecard's second job, the
fallback when the main model is down (D22), and every later phase that reuses it.

**Done:** the rule moved to `credit_risk.models.scorecard`, the baselines were re-run with identical results, and the
saved model now reloads and reproduces the validation ROC-AUC (0.752). A new test pickles a fitted scorecard and checks
that its predictions survive.

### 2. The age gap is real (High)

| | Under 25 | 25–34 | 35–44 | 45–54 | 55–64 | 65+ |
| --- | --- | --- | --- | --- | --- | --- |
| Validation applicants | 1,869 | 10,763 | 12,792 | 10,479 | 9,091 | 1,139 |

For the stage C scorecard, the approval ratio between the lowest and highest band is 0.66 (95% bootstrap interval
0.64–0.68), and 0.70 (0.67–0.72) among people who repay. Both are well below 0.8, so this is not sample noise. Every
scorecard and the three-score rule show it; only the stage A rule passes (0.90).

D15 is still Proposed, and Phase 6 was to test the age proxies (employment length, income type, document dates; D40).
But Phase 5 will choose models and features, and a model built without a fairness constraint may later need rebuilding.
**The owner should decide before Phase 5:**
- whether D15 applies to age as written;
- whether Phase 5 also trains a variant without the strongest age proxies, so Phase 6 has a model to compare.

### 3. The target depends on placeholder economics (Medium)

The stage C scorecard, re-scored at each combination of margin and loss given default within the ranges ADR 0002 already
names. The cutoff moves with them (D10), and the rule keeps its threshold:

| Margin | LGD | Break-even | Declined | Approve everyone, per 1,000 | Scorecard lift | Rule lift |
| --- | --- | --- | --- | --- | --- | --- |
| 12% | 50% | 19.4% | 8.9% | 72.9 | +4.8% | +2.3% |
| **12%** | **60%** | **16.7%** | **12.4%** | **65.3** | **+8.3%** | **+6.1%** |
| 12% | 75% | 13.8% | 17.1% | 53.9 | +18.4% | +14.0% |
| 12% | 90% | 11.8% | 21.6% | 42.5 | +35.7% | +26.0% |
| 8% | 60% | 11.8% | 21.6% | 28.3 | +35.7% | +26.0% |
| 18% | 60% | 23.1% | 5.7% | 120.7 | +2.2% | −0.9% |

A percentage lift over approving everyone grows as approving everyone earns less, so the same model can miss the +10%
target or beat it four times over depending on assumptions nobody has measured (D06, D07 are placeholders). Two things
hold in every row: the scorecard beats the rule, and the order of the policies does not change.

**Options for the owner:**
- **Keep +10% at the central economics** and report the sensitivity table with every result.
- **Restate the target as a share of the achievable gain:** the gain of a perfect model (decline exactly the
  defaulters) is the ceiling, and the target is a share of it.
- **Judge Phase 5 against the scorecard in money** with a confidence interval, as D12 already does, and drop the fixed
  percentage.

I recommend the first, because it changes nothing already agreed and makes the dependence visible.

### 4. The thin-file goal has no measurable form (Medium)

D01 says "approve more applicants with thin credit history without raising losses". In this data every applicant was
approved (only granted loans have outcomes), so any policy that declines anyone approves fewer thin-file applicants
than today:

| Policy | Thin file declined | With a bureau record declined | Thin-file profit per 1,000 (approve everyone: 51.0) |
| --- | --- | --- | --- |
| Three-score rule | 22.1% | 11.6% | 55.4 |
| Scorecard, stage C | 18.3% | 11.4% | 58.1 |

The scorecard does make thin-file lending more profitable (+14%), and it declines fewer thin-file applicants than the
rule. But "approve more" cannot be checked as written. **The owner should choose a measurable form.** For example:
- thin-file approval at least *x* times the approval of applicants with a record (0.92 today);
- thin-file profit per 1,000 at least that of approving everyone;
- the thin-file decline rate at the same risk level, compared with the scorecard's.

E7, the wider review band for thin-file applicants, is the natural lever, in Phase 7.

### 5. Phase 5 tuning would flatter gradient boosting (Medium)

D63 and D70 let the validation fold "compare and tune" models. If gradient boosting is tuned on the validation fold
and then compared with the scorecard on the same fold, its result is optimistic: the tuning has already looked at those
outcomes, while the scorecard was fitted without them. With hundreds of tuning trials, the bias can be as large as the
1.7 points Phase 5 must find.

**Action:**
- Tune by 5-fold cross-validation inside the training fold, with each person in one fold (D49).
- Score each finished candidate once on the validation fold.
- Reword D70 accordingly (an engineer decision, D63 stays as is).

### 6. Decline reasons cite typical values (Medium)

D69 measures each feature's lost points against its best bin. Education has two groups: a degree (35 points) and no
degree (26 points). So every declined applicant without a degree loses 9 points on education, and "education" is
cited for 35% of declines. Yet about three quarters of applicants have no degree: it is the typical case.

Across all 22,888 cited reasons, 9.5% are features where the applicant scores at or above the median applicant. A
reason should say what made the applicant riskier than usual.

**Actions:**
- Measure points lost against the median applicant's points for each feature, and cite only groups with a real loss.
  This is a common alternative to the best-bin method and changes no score.
- **Owner:** education may be a lawful credit factor, but as a decline reason it is sensitive and close to social
  background; the owner should say whether it may be shown.

### 7–9. Smaller points (Low)

- **The stage C comparison is capped.** Stage C's scorecard holds only 20 features, and the history tables got five
  of the slots. "Home Credit's own history adds +0.3%" holds for a 20-feature scorecard, not for the tables
  themselves; the reports already say "in a scorecard" and Phase 5 tests it properly.
- **The runner has no end-to-end test**, and it finds the rule policies by the text of their labels. A short test on
  mini-tables and policy IDs would stop a silent break.
- **The bootstrap resamples applications.** The 588 people with two applications are 0.4% of rows; grouping them
  would not move the intervals noticeably.

## What Phase 4 got right

- **Everything was decided before it was measured.** The feature rule, the cutoff, the bins and the evaluation
  protocol were written first; nothing was tuned on validation.
- **The bins are stable.** The share of applicants per bin barely moves between training and validation (PSI below
  0.001 for every feature). Default rates by bin keep their order (rank correlation 0.94–1.00). The zig-zag of loan
  term reproduces too: loans of about a year default at 14%, against 5% for those just shorter. That is a real pattern,
  not noise.
- **The scorecard is calibrated**, thin-file applicants included (9.93% predicted, 9.98% observed), and every lift
  has an interval.
- **The rule baseline earned its place.** It shows that a single external score gives three quarters of the gain,
  which frames what a complex model must add.
- **It reproduces.** Two runs give byte-identical results, and the saved model now reloads.

The scorecard approves when the score is above about **534 points** (break-even 16.7%); that is the number an
operations team would use.

## Checks

84 unit tests pass (1 new); lint is clean; `make verify` matches; `make baselines` reproduces `reports/baselines.json`
byte for byte after the fix.

## Before Phase 5

| Must | Should | Can wait |
| --- | --- | --- |
| Owner: age fairness and D15 (2) | Reason method against the median; owner view on education (6) | End-to-end test, policy IDs (8) |
| Owner: confirm or restate the +10% target (3) | Reword D70 for cross-validated tuning (5) | Lock file (Phase 3 finding 9) |
| Owner: a measurable thin-file goal (4) | | |

## Resolution (3 December 2026)

The owner delegated the decisions ("make decisions on the issues, and fix engineering issues; wait for Phase 5").
Recorded as D71–D75 with the evidence in ADR 0006; the owner may overturn any of them.

| # | Status | What was done |
| --- | --- | --- |
| 1 | Fixed (2 Dec) | `NeutralRule` moved to `scorecard.py`; pickle round-trip test |
| 2 | Decided | **D73** (amends D15): gate on the approval ratio among people who repay, ≥ 0.8; less-discriminatory-alternative search, then an owner-signed exception. **D74**: Phase 5 trains a reduced-proxy variant. Evidence: external scores are 54% of the under-25 points gap; dropping them reaches 0.80 / 0.82 but cuts the lift to +4.9%; dropping employment and income type costs nothing and gives 0.70 / 0.73 |
| 3 | Decided | **D71**: +10% stays at the central economics. Lift depends on the economics only through the break-even, so the new sensitivity table in `reports/baselines.md` shows the whole dependence. The share-of-achievable-gain option was tested and rejected (2.9%–34.4% across the grid) |
| 4 | Decided | **D72**: thin-file profit ≥ approve-everyone's (51.0) and thin / record approval ratio ≥ 0.92 |
| 5 | Fixed | D70 amended; `credit_risk.data.split.cv_folds` (person-grouped, stratified, seed 42) with a test. scikit-learn's `StratifiedGroupKFold(shuffle=True)` balanced default rates poorly (0.079–0.087 across folds), so the seed permutes the rows and the splitter runs unshuffled (0.0815 in every fold) |
| 6 | Fixed and decided | **D75**: reasons against the median applicant (`reason_reference: median`). Education stays an input; it is cited for 0% of declines (was 35%). Every decline still has a showable reason (4.0 on average); 0.3% now have their largest loss in the hidden bureau group, which Phase 7 handles under D53 |
| 7 | Noted | Wording kept as "in a scorecard" |
| 8 | Fixed | Policies keyed by ID; runner split into `fit_baselines`, `decide`, `evaluate`; `write_markdown` takes the points table as an argument; `tests/test_baselines.py` runs the whole chain on synthetic data |
| 9 | Noted | No change |

Also: a **Gates** table in `reports/baselines.md` checks every policy against D12, D13, D72 and D73 (no baseline passes
all; the stage C scorecard misses the lift and the age gate); the gate thresholds live in `configs/baselines.yaml`;
`requirements-lock.txt` closes Phase 3 finding 9; a scorecard drops a single-bin feature instead of failing.

**Re-run:** `make baselines` gives the same profits, lifts and intervals as before to the last digit; 89 tests pass;
lint is clean. A new observation for Phase 7: on validation a cutoff of 18.7% earns slightly more than the break-even
(+8.6% against +8.3%) and narrows the age gap (0.77 among repayers), so the decision layer should choose the cutoff.

**Phase 5 has not started.**

