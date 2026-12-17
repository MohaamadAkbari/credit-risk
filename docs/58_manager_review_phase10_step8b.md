# P01 Credit Default Risk — manager review of Phase 10 step 8b, and the 8c brief

*16 December 2026. Reviewed: `0e20c14` (on the Mac), `docs/limitations.md`, `docs/iteration_plan.md`,
`src/credit_risk/models/test_design.py`, `tests/test_test_design.py`, D383–D385. Decisions D386–D390.*

## Verdict

**Step 8b is accepted, with two lines to add to `docs/limitations.md` (D386, D387).** The Mac regenerated
`reports/test_design.md`, and only the verdict line changed. So the report reproduces, and it now reads in D290's
words: "keep the champion, close the challenger". The guard (D383) stops the build before anything is written, and
its test plants a point that differs as a double. The iteration plan closes the challenger with D380's two ways to
reopen, and names live dual scoring as the test's precondition (D384).

`docs/limitations.md` covers everything on `docs/56`'s list, and D379, D381 and the swaps row. Reject inference comes
first, as D288 asked. I spot-checked its numbers against the decision log, the model card and the reports. Each one
traces.

## Findings

**1. Two limits are missing (D387).**
- **Retraining has never seen new data.** R4.1 retrained the champion on its own training fold and got it back bit
  for bit (D324). R4.2 refused two candidates built to fail. No retrain has produced a *different* model that
  passed, and no trigger has fired on real drift. With no fresh labelled data (D280), the pipeline is shown to
  reproduce and to refuse. It is not shown to improve.
- **The data's scope.** The data comes from one lender, via Kaggle. Its currency and date range are unknown
  (`docs/model_card.md`), and all three folds come from the same period. The one population shift with real inputs
  is S1's unlabelled applications, which have no outcomes. How the model performs on a later population is unknown.

**2. The 8c headings in my brief are not the guideline's (D388).** OSFI published the final Guideline E-23 – Model
Risk Management (2027) on 11 September 2025. It takes effect on 1 May 2027, and its structure differs from my list:
- **C. Risk-based approach:** C.1 model identification, C.2 model risk rating, C.3 risk management intensity.
- **D. Model lifecycle management:** D.1 policies, procedures and controls; D.2 the lifecycle components (rationale,
  data, development, review, approval, deployment, monitoring, decommission).
- **Appendix 1, information tracking:** the inventory's fields. Every identified model needs an ID, name and
  description, risk rating, owner, developer and origin. Models in the inventory also need a version, production
  deployment date, reviewer, approver, dependencies, data sources, approved uses, limitations, last review date,
  monitoring status and next review date.

"Validation" in my brief is the guideline's *model review*. "Change control" is not a heading; it falls under
approval and the lifecycle. The pack follows the guideline's headings, not mine.

**3. The pack must say where P01 falls short (D389).** This is a one-person project. The manager's reviews are not
independent model review in E-23's sense: the same person directs and reviews. There is no approver separate from
the owner, and no institution or framework. The pack names these gaps under their headings, rather than leaving
fields blank.

## Decisions

| ID | Decision |
| --- | --- |
| D386 | **Step 8b accepted;** D383–D385 accepted. `reports/test_design.md` reproduces on the Mac, changed only in the verdict line |
| D387 | **Two lines added to `docs/limitations.md`:** retraining shown to reproduce and to refuse, never to improve, since there is no new data (D280, D324, R4.2); and the data's scope: one lender, unknown currency and dates, folds from one period, the only real shift (S1) unlabelled |
| D388 | **8c follows the final OSFI Guideline E-23 – Model Risk Management (2027)** (published 11 September 2025, effective 1 May 2027; https://www.osfi-bsif.gc.ca/node/1893): sections C.1–C.3, D.1–D.2 by lifecycle component, and Appendix 1's inventory fields. It replaces `docs/56`'s heading list. The pack cites the guideline and the date it was read |
| D389 | **`docs/governance.md`** claims no compliance. P01 is not a federally regulated institution, and the guideline does not apply to it. Each heading points to existing records (decision numbers, reports, ADRs) or says plainly what is missing: no independent reviewer or approver, no enterprise framework, and the risk rating as the engineer's illustration with its criteria stated. The champion and the closed challenger each get an inventory entry; the challenger's status is "decommissioned as a candidate (D380), kept on record" |
| D390 | **8d unchanged** (`docs/56`, `docs/57`). The model card's limitations section becomes a short summary that points to `docs/limitations.md` |

## Instructions

**Owner:** nothing to run. Commit this review and D386–D390:

```bash
git add docs/58_manager_review_phase10_step8b.md docs/decision_log.md
git commit -m "Phase 10 step 8b review: accepted; two limits to add; 8c follows E-23 (2027) (D386-D390)"
git push
```

**Engineer:** one hand-over for:
1. **D387:** the two lines in `docs/limitations.md`.
2. **8c (D388, D389):** `docs/governance.md`, under the guideline's own headings, with a citation and the date it
   was read.
3. **8d:** the Phase 10 report, README, model card and write-up, as briefed. The headline is D380's wording, with
   its reason.

The hand-over ends with `make lint`, `make test` and `make check-reports` (no arguments) on the Mac, all green, with
skips listed (D321). Then the closing review.
