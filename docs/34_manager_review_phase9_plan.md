# P01 Credit Default Risk — Manager's review of the Phase 9 plan (ADR 0014)

*9 December 2026. Manager. Reviewed: ADR 0014 (D176–D189) against the brief `docs/33`, ADR 0013, the serving code
(`credit_risk.serve.api`, `decision_log`, `schema`), the bundle's feature list, and the engineer's scoping numbers,
which I re-ran on the Phase 8 parity cache (validation only). The owner delegated the open decisions to the manager
("make the best decision", 9 Dec 11:22); they are taken in D195.*

## Verdict

**Accepted with amendments D190–D195. Step 2 can start.** The plan does what the brief asked, and in two places it
does better. It catches the brief's own error on the test fold (C1). It finds the three facts that decide whether the
monitoring is honest: weekly fairness is noise, the policy's limits sit inside weekly noise, and a reviewer's decline
hides its outcome. It also reports two logging gaps rather than quietly changing the scorer.

One flaw would have broken the headline result. **The null distributions do not reproduce how the scenarios are
built**, so the stable scenario would have been judged against a null about half as wide as its real spread (finding
1). The reviewer estimator also targets a different quantity from the alert it feeds (finding 2). Both are fixed
below, before any threshold exists, which is when they are cheap to fix.

## Findings

1. **The nulls are too narrow for the rolling statistics (D184).** Half B's scenarios draw weeks from a fixed pool of
   about 23,000 and compare them with half A's reference. The planned nulls draw weeks from half A and compare them
   with half A's own reference, which leaves out the difference between the two pools. I measured it on validation
   with the served system's decisions, estimated age ratio, 300 random halvings:

   | Spread of the 13-week estimated age ratio, minus the reference | SD |
   |---|---|
   | Null as planned: windows from A against A | 0.0117 |
   | What S0 will see: windows from B against A | 0.0216 |
   | Of which, A against B alone | 0.0177 |

   A threshold set on the planned null would sit at roughly half the real spread. S0's fairness monitor would then
   either alert for most of the 26 weeks or never, depending on which halves were drawn. That is the failure the
   phase exists to avoid: a stable-data result that is luck. The same gap exists in live use, where the reference is
   also a finite sample. The weekly statistics are hit much less (a 2,000-row week is far noisier than the
   difference between two 23,000-row pools), but the fix costs nothing, so it applies everywhere. **D191.**
2. **M8 compares an average with a point (D181, D183).** The policy's catch rate is risk-scaled (D123): 30% at the
   cutoff, proportionally less in safer files. E3's 7.5% break-even is a catch rate *at the cutoff*. The planned ê is
   an average over the band, and the planned simulated reviewers use a flat rate, so the alert would compare two
   different quantities. Also, a fifth of reviewed files come by the bureau-led route (273 of 2,370 on validation,
   D53), which has its own economics. **D193.**
3. **Alerts on rolling windows persist (D184, D187 #1).** One crossing of a 13-week statistic stays crossed for
   weeks. Counting alert-weeks against "one false alert a quarter" would turn one event into many; counting weekly
   exceedance probability, as planned, is right for calibration but wrong for reporting. **D192.**
4. **The plan runs nine scoring passes where five are needed (D185, D186).** Reviewer variants (*e* = 0, 0.6;
   *f* = 0.1) and the slow schedule change only what happens *after* scoring. Rescoring 52,000 applicants for each
   would cost hours on the Mac and prove nothing new. Also, `/review` takes one outcome per decision, so variants
   cannot share a log. **D194.**
5. **In-process latency means nothing against the 2 s target.** The test client has no network, no container and no
   workers. M1's latency is judged only on the container run (step 8); in-process runs report it as not applicable.
   **D194.**
6. **The two logging gaps are real and correctly handled** (D179). I checked `api.py`: a 413 or 422 is raised before
   `_score`, and `server_ms` is computed once per request. Not fixing them in Phase 9 is right (D132).
7. **A third gap, found while deciding the runbook (D195):** the request schema cannot say "the bureau was not
   reached". A lost bureau feed (S3) produces applicants the service cannot tell from people with no credit history,
   and D53 then routes or scores them as thin-file applicants. Monitoring can see it (M2); the service cannot refuse
   it. A `bureau_status` field is a schema change, so it is carried to Phase 10, and the S3 incident write-up must
   say so.
8. **Checked and fine:**
   - **Monitor segments are in the log.** `NAME_INCOME_TYPE`, `NAME_CONTRACT_TYPE` and `BUR_NO_RECORD` are among the
     bundle's 158 features, so M7's segments and S4's "Working" segment can be read from the log without the raw
     records.
   - **The D182 estimator** reproduces Phase 7's gate definition: approval as "not declined at scoring" gives 0.8003
     among repayers on validation.
   - **The plain ratio stays a report.** It reads 0.758 and would always fail 0.8; keeping it out of the alerts is
     right.

## Amendments

### D190 — C1 amended: the test fold stays closed (accepts D176)

The brief was wrong. D132 and D92 say the test fold is not read again, and a monitoring phase is no exception. C1 of
`docs/33` now reads: "labelled streams come from validation halves A and B; the test fold stays closed (D132,
D176)". The halves follow D176: over persons, stratified, seed 42, fingerprinted.

### D191 — Null distributions copy how the scenarios are built (amends D184)

Every null is a **two-level bootstrap**:

1. Draw a pool the size of half B from half A, with replacement.
2. Draw the scenario's weeks from that pool, exactly as D177 draws them from B.
3. Compare them with half A's reference.

This holds for weekly, rolling and cohort statistics alike. `reports/monitoring_thresholds.md` shows the one-level
and two-level spreads side by side for the 13-week age ratio, the 4-week decline share and PSI of PD, so this finding
stays checkable. The budget split (6% a week, 7% a month) and the max-rank method stand.

### D192 — Alerts are counted as episodes (amends D184, D187 #1)

Calibration stays on the weekly exceedance probability of D184. Reports count **episodes**: an episode opens in the
first week a statistic crosses its alert level and closes when it has been below it for two consecutive weeks. D175's
budget is read as episodes. D187 #1 becomes: *S0 — at most 4 false alert episodes in 26 weeks (about 2 expected); no
fixed-rule alert; no M7 or M8 alert.* Reports list both episodes and alert-weeks.

### D193 — Reviewer outcomes follow D123's shape; ê targets the catch rate at the cutoff (amends D183, D181 M8, D187 #7)

- Simulated reviewers catch a reviewed defaulter with probability *e*·*s*ᵢ, where *s*ᵢ is the frozen policy's
  risk-scaling of file *i* (D123; *s* = 1 at the cutoff). Settings: *e* = 0, 0.3, 0.6; *f* = 0 and 0.1.
- The estimator targets *e* directly. The expected granted defaults are Σ *c*·PDᵢ·(1 − *e*·*s*ᵢ), so
  **ê = (c·Σ PDᵢ − observed granted defaults) / (c·Σ PDᵢ·*s*ᵢ)**. f̂ follows as before, with *e*·*s*ᵢ in place of
  *e*.
- The estimator runs separately for the band route and the bureau-led route. M8 alerts on the band route only,
  against E3's 7.5% at the cutoff, now the same quantity. The bureau-led route is reported.
- D187 #7 is restated: the number of reviewed files that gives a 95% half-width of 0.15 is **re-derived in step 4 on
  half A under this shape**. The 550 in the plan came from a flat rate and is withdrawn as a prediction. The
  timeline, "first evidence some weeks after launch, plus the outcome wait", stands.

### D194 — Five scoring passes; latency only on the container (amends D185, D186)

- **One scoring pass per scenario (S0–S4).** S0's reviewer variants are posted through the real `/review` endpoint to a
  service started on a *copy* of S0's log, one copy per variant. The *e* = 0.3, *f* = 0 run is the original. The slow
  schedule is applied to the outcome file alone. About 260,000 scorings in all.
- **M1 latency** is reported only from the container run of step 8, and judged against 2 s there. In-process runs mark
  it "not applicable". Everything else must match between in-process and container exactly.

### D195 — The owner's open decisions, taken by the manager on delegation (closes D189)

| Decision | Taken | Why |
|---|---|---|
| D178 outcome schedule | **As written**, with the central schedule for the headline and the slow schedule as sensitivity | Nothing in the data dates outcomes; any schedule is invented. This one is plausible for "payment difficulties in the first instalments", and the slow run shows how much the conclusions depend on it. Every report labels it an assumption |
| Evidently HTML for S1 | **In**, with conditions: pinned in its own `requirements-monitor.txt` and `.venv-monitor`; never in the image, the serving requirements or `make check-reports`; marked "illustration — the numbers of record are in `reports/monitoring_S1.md`" | The project plan names Evidently, and reviewers recognise it. Its PSI bins differ from ours, so two sets of numbers must never compete |
| Runbook actions without the owner | **Pause scoring (HTTP 503) on a correctness failure only:** any reasonless decision (D159), a model version in the log that differs from the registry's `production`, or a confirmed upstream feed loss (S3). **Everything else needs the owner:** rolling back the registry alias, routing a segment to review, any policy or threshold change | Pausing is safe and reversible: the applicant waits, nobody is decided wrongly. "Send everything to review" is rejected: at 2,000 a week it is twenty times the review capacity. A rollback changes which system decides, so it is the owner's call. Monitoring finds; the owner decides |

**Carried to Phase 10:** a `bureau_status` field in the request (finding 7), and a decision log entry for rejected
requests (D179 gap 1).

## Status of ADR 0014

D176–D188 are accepted as amended by D190–D194; D189 is closed by D195. The expected-results table (D187) is fixed as
amended in #1 and #7. Nothing else may change after step 4 freezes `configs/monitoring.yaml`.

## Instructions

**Engineer, next:** step 2. Draw halves A and B (D176) and fingerprint them. Build the log reader with the both-forms
test (D179), the half-A reference through the API, and the importances. Then step 3, with unit tests for the D193
estimator on a hand-built log where *e* and *s* are known. Step 4 includes the D191 side-by-side table; the manager
reviews it before any scenario runs.

**Owner:** commit the plan and this review on `feature/phase9-monitoring`:

```
git add docs
git commit -m "Phase 9: plan (ADR 0014, D176-D189) and manager review (D190-D195)"
git push
```
