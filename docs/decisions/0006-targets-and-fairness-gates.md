# ADR 0006 — Targets and gates for Phase 5 onward: profit, thin file, age fairness, decline reasons

**Date:** 2026-12-03 · **Status:** Accepted (decided by Claude on the owner's delegation, 3 December: "make decisions on
the issues"; the owner may overturn any of them) · **Related:** D01, D12, D13, D15, D30, D40, D63, D69, D70, D71–D75,
ADR 0002, ADR 0005, `docs/08_manager_review_phase4.md` findings 2–6

## Context

The Phase 4 review left four questions that decide what Phase 5 aims at, and two engineering choices:

1. The under-25 approval ratio of every scorecard is about 0.66 (95% interval 0.64–0.68), below the 0.8 line of D15.
2. The +10% profit target (D12) holds or fails depending on the placeholder margin and loss given default.
3. "Approve more thin-file applicants" (D01) cannot be measured: every policy declines thin-file applicants more often.
4. Decline reasons cite typical values, and education is cited for 35% of declines.
5. Tuning on the validation fold would flatter the tuned model against the scorecard.

The evidence below was computed on the **validation fold** with the Phase 4 models, as D63 allows for comparing
models; nothing was fitted on it, and the test fold was not read.

## Evidence

### Where the age gap comes from

Mean points by which applicants under 25 trail all others, stage C scorecard:

| Feature | Points behind | Share of the gap |
| --- | --- | --- |
| `EXT_SOURCE_MEAN` (external scores) | −13.4 | 54% |
| `DAYS_EMPLOYED` (employment length) | −3.8 | 15% |
| `EXT_SOURCE_3` | −2.2 | 9% |
| `CREDIT_TERM` | −1.3 | 5% |
| `BUR_DAYS_CREDIT_MIN` (age of oldest bureau loan) | −1.2 | 5% |
| All 20 features | −24.9 | 100% |

Under-25s also default more: 13.8% against 7.8% for everyone else. Part of the approval gap is risk, not bias, which is
why the plain approval ratio cannot be the gate (decision 3 below).

### What removing proxies costs

Stage C scorecard refitted on the training fold without some features, scored on validation:

| Variant | Profit lift vs approve everyone | Age approval ratio | Age ratio among people who repay |
| --- | --- | --- | --- |
| As built (Phase 4) | +8.33% | 0.66 | 0.70 |
| Without employment length and income type | +8.95% | 0.70 | 0.73 |
| Without employment, income type and bureau dates | +8.52% | 0.73 | 0.75 |
| Without the external scores | +4.93% | 0.80 | 0.82 |

Dropping the employment proxies costs nothing (the lift even rises, within the noise) and closes about a fifth of the
gap. Only dropping the external scores reaches 0.8, and it gives up 40% of the gain.

### What moving the cutoff costs

Stage C scorecard, one cutoff for everyone, raised above the break-even:

| Cutoff | Lift | Age approval ratio | Among people who repay |
| --- | --- | --- | --- |
| 16.7% (break-even) | +8.33% | 0.66 | 0.70 |
| 18.7% | +8.60% | 0.74 | 0.77 |
| 20.7% | +7.44% | 0.79 | 0.81 |
| 22.7% | +6.85% | 0.83 | 0.85 |

A slightly higher cutoff earns **more** on validation (+8.60% at 18.7%). The break-even cutoff is not the most
profitable one here; that is a Phase 7 question (the decision layer chooses the cutoff and the review band).

### Why the lift moves with the economics

For a policy approving the set *a*, profit = (margin + LGD) × Σ over approved loans of amount × (break-even − default).
So **a lift between two policies depends on the economics only through the break-even** margin / (margin + LGD), and
the gain in money scales with margin + LGD. Across the grid margin {8%, 12%, 18%} × LGD {50%, 60%, 75%, 90%}
(`reports/baselines.md`, "Economics sensitivity"), the stage C scorecard's lift runs from +1% (break-even 26.5%) to
+424% (break-even 8.2%, where approving everyone barely makes money). It is the most profitable policy in every row,
and the rows with the same break-even give the same lift.

An alternative, the share of the achievable gain (a perfect model's gain as the ceiling), also moved from 2.9% to 34.4%
across the same grid, so it does not stabilise the target.

### Thin-file applicants

| Policy | Thin-file approval / record-holder approval | Thin-file profit per 1,000 |
| --- | --- | --- |
| Approve everyone | 1.000 | 51.0 |
| Three-score rule | 0.881 | 55.4 |
| Stage C scorecard | 0.922 | 58.1 |

## Decisions

### 1. Keep the +10% target; report the economics beside it (D71)

**D12 stands as written: at least +10% amount-weighted profit over approving everyone, at the central economics
(margin 12%, LGD 60%).** It was set before any result was known; restating it now, after seeing +8.3%, would move the
goalposts in the direction of whatever the results happen to show. Every report of a lift also shows the sensitivity
grid, so a reader sees how much of the gain rests on the placeholders. The share-of-achievable-gain target is rejected
(it varies as much). If the business supplies a real margin or LGD (D06, D07), the target is re-read at that point and
the change is logged.

### 2. A measurable thin-file goal for D01 (D72)

Since the data contain only approved loans, "approve more thin-file applicants than today" is impossible for any policy
that declines anyone. D01 becomes two guardrails, measured on validation and on the test fold, with intervals:

- **Profit:** thin-file profit per 1,000 of principal at least that of approving everyone (51.0 on validation). The
  lender must not do worse with thin-file applicants than today.
- **Access:** thin-file approval at least **0.92 times** that of applicants with a bureau record, the stage C
  scorecard's level. A better model must not buy its gain by turning away thin-file applicants.

Experiment E7 (a wider review band for thin-file applicants, Phase 7) is the lever to raise the ratio.

### 3. Age fairness: the gate is approval among people who repay (D73, amends D15)

- **Gate:** for gender and age band, the approval ratio **among people who repay** (lowest group / highest) is at
  least 0.8. It compares applicants who would all have repaid, so it measures unequal treatment rather than a
  difference in default rates. The plain approval ratio is reported beside it but is not a gate, because base default
  rates differ 1.8× between the youngest band and the rest.
- **If a candidate fails**, it is not shipped as is. A search for a less discriminatory alternative runs first: proxy
  removal (D74), monotone or fairness constraints, and the Phase 7 review band. Among the candidates whose profit is
  **not significantly lower** than the most profitable one (the paired bootstrap 95% interval of the difference
  includes zero), the one with the highest age ratio is chosen.
- **If no candidate passes**, the system ships only with a written exception signed by the owner, giving the business
  reason, the size of the gap, and how it will be monitored.

Why not the plain approval ratio: holding it at 0.8 requires giving up 40% of the gain (dropping the external scores),
and part of what it measures is real risk. Why not drop the gate: the gap among repayers (0.70) is a real difference in
treatment of people who would have repaid, and it is not noise.

### 4. Phase 5 trains a reduced-proxy variant (D74)

Phase 5 trains every model family twice: **full**, and **reduced-proxy**, without `DAYS_EMPLOYED`, `EMPLOYED_NA`,
`NAME_INCOME_TYPE`, `DAYS_ID_PUBLISH` and `DAYS_REGISTRATION` (the age proxies of D40 that carry no business reason
the external scores do not already give). Both are compared in money and on the D73 gate, so Phase 6 can choose with
both in hand. Note for Phase 6: `ORGANIZATION_TYPE = "XNA"` is the pensioners' code, so it is an age proxy too; it is
kept in both variants and tested in the audit.

### 5. Decline reasons against the median applicant; education stays an input (D75, amends D69)

- Points lost are measured against the **median training applicant's points** for each feature, not against the best
  bin, and only groups with a real loss are cited. A reason now says what made the applicant riskier than usual. No
  score changes. On validation, 100% of declines still have a reason that may be shown, 4.0 on average.
- **Education stays a model input** (it is predictive and is not a protected attribute here). It can be cited only for
  an applicant below the median, and with the current two bins the median applicant has no degree, so **education is
  never cited** (0% of declines, against 35% before). If a later model makes it citable, the owner decides then. Phase 6
  tests it as a proxy (social background, age).

### 6. Phase 5 tunes by cross-validation inside the training fold (amends D70)

Hyperparameters and early stopping are chosen by **5-fold cross-validation inside the training fold**, each person in
one fold and stratified on the outcome (`credit_risk.data.split.cv_folds`, seed 42). The validation fold scores each
finished candidate **once**, to compare them with the baselines and each other. D63 is unchanged.

## Consequences

- `reports/baselines.md` now shows a **Gates** table (D12, D13, D72, D73) and the **Economics sensitivity** table.
  No Phase 4 baseline passes every gate: the stage C scorecard misses the lift (+8.3%) and the age gate (0.70).
- Phase 5 knows what it must show: a lift of at least +10% at the central economics, the D13 limit, both thin-file
  guardrails, and the age gate or a documented search for a less discriminatory alternative.
- The gate thresholds live in `configs/baselines.yaml` (`targets`), so every phase checks the same numbers.
- Phase 7 owns the cutoff: the break-even is not the most profitable cutoff on validation, and a higher cutoff also
  narrows the age gap.

## Alternatives considered

| Question | Alternative | Why not |
| --- | --- | --- |
| Target | Restate +10% as a share of the achievable gain | Moves from 2.9% to 34.4% across the same grid |
| Target | Drop the fixed percentage; judge against the scorecard only | Changes an agreed target after seeing results |
| Thin file | Thin-file approval equal to record holders' | Prices thin-file risk at zero; no model could meet it profitably |
| Age | Gate on the plain approval ratio | Partly measures real risk; costs 40% of the gain |
| Age | No gate until Phase 6 | Phase 5 would choose features blind to it |
| Reasons | Remove education as an input | It is predictive and lawful; the median rule already stops it being cited |
