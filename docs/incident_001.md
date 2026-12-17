# Incident 001: bureau records lost for 30% of applications (scenario S3)

*Simulated. The Home Credit data has no dates; a "week" is 2,000 applications drawn from validation half B, and this
incident is the S3 scenario of ADR 0014 (D186, D222): from week 9, the bureau and bureau-balance records of 30% of each
week's applications were not sent to the service (C1). Blameless postmortem, written in step 7 (D247). Every number
comes from `reports/incident_001.md` / `.json` (`python -m credit_risk.monitor.incident`, rebuilt by `make
check-reports` from the stored logs, nothing rescored) or from the S3 reports (`reports/monitoring_S3_v2.md`, the
second reading under thresholds v2; `reports/monitoring_S3.md`, the record under v1). Thresholds: v2 unless stated.*

## Summary

From week 9, 600 applications a week (10,800 in all) reached the service without their credit-bureau records. The
service cannot tell a lost feed from an applicant with no credit history: both arrive as missing bureau records, so it
scored them as thin-file applicants.

- **Detection:** M2 detected the loss in its first week, on 9 bureau inputs.
- **Decisions:** 595 of the 9,291 affected applications that had bureau records got a different decision (6.4%).
  Their declines rose from 8.91% to 10.31%; reviews and approvals fell.
- **Cost:** measured at the model's own full-record PD, the loss cost 0.56 per 1,000 of principal on those
  applications. On their actual outcomes, the change cannot be told from zero: +0.14, 95% interval −1.07 to +1.31.
- **Decline cap:** the loss pushed a book that already ran near the cap over it, in weeks 9–12 and 21–24.
- **The prediction was wrong:** D187 #4 expected reviews to rise. They fell, because the review route for files led
  by bureau history emptied.

## Timeline (simulated weeks)

| Week | What happened | What the monitors showed (v2) |
| --- | --- | --- |
| 1–8 | Normal. About 14–15% of applications logged with no bureau record (thin-file); 4-week declines 9.9–10.0% | Nothing |
| **9** | The feed loss starts: 600 of 2,000 applications sent without bureau records. Logged with no bureau record: 39.75% (14.40% with full records) | **M2 on 9 bureau inputs** (missing-rate change up to +0.251); **M3 on BUR_ACTIVE_DEBT_RATIO** (PSI 0.175); the decline cap (4-week share 10.54%). Also M4 (mean PD and PSI of PD) and M5 (approve and decline changes), but these would have fired without the loss: week 9's own draw declines 12.40% even with full records |
| 10–12 | The loss continues | M2 (9 inputs) and M3 every week; the decline cap every week (10.62%, 10.54%, 10.82%; with full records 10.44%, 10.22%, 10.42%) |
| 13–20 | The loss continues | M2 and M3 every week; the cap clears (10.01% in week 13) |
| 21–24 | The loss continues | The decline cap again; M5's decline change in week 21 |
| 25–26 | The loss continues | M2 and M3 |

From week 9 to 26, the loss caused 162 M2 alerts, 18 M3 alerts, 8 decline-cap weeks and 1 M5 alert. The record (v1)
showed the same, plus M3 on EXT_SOURCE_MIN (week 11), M4's mean PD (week 21) and two M7 segment alerts (thin-file
at evaluation 9, 65+ at 13), none of which v2 raises. M7 under
v2 never alerted in S3: outcomes were not changed, only the information.

The clearest single signal, BUR_NO_RECORD (PSI 0.338 in week 9, 0.369 in week 10), only warns. It is one of the 138
inputs outside the alerted 20 (D203), so it is reported, never alerted (`data/models/phase9/S3/v2/statistics.parquet`).

## Detection

- **What worked:** M2 caught the loss in its first week, cleanly and specifically. All 9 alerted inputs belong to the
  bureau block, every week from 9 to 26, with missing-rate changes of about +0.25 against v2 levels of at most 0.0395.
  Nothing outside the block alerted on M2 (a single input once, in week 18, would have fired anyway). M3 on
  BUR_ACTIVE_DEBT_RATIO, a bureau input, corroborated it.
- **What did not help:** the decision mix. Week 9's M4 and M5 alerts look like detection, but rebuilding the week
  with full records shows that the week's draw raised them, not the loss. The loss itself moved the book's
  decline share by about 0.4 points (30% of applications, 1.4 points among those with bureau records). The weekly
  decline share's standard deviation on stable data is about 0.66 points (ADR 0014 scoping).
- **The cap alert is real but indirect:** the loss pushed the 4-week decline share over 10.5% in weeks 9–12 and
  21–24. With full records it stays under. Half B already runs near the cap (9.93% declines), so a small push was
  enough.

## Impact (`reports/incident_001.md`)

Applications sent without bureau records: 10,800. Of these, 9,291 had bureau records to lose; the others were
thin-file anyway. Their decisions with full records come from 197,200 stored decisions of the same bundle (S0, S2,
S4 and S3's unaffected decisions), covering 99.94% of the affected applications. The system was checked to be
deterministic per applicant: one decision and one PD for every applicant, across all stored decisions.

For the 9,291 that lost records:

| With full records → as sent | approve | review | decline |
| --- | --- | --- | --- |
| approve | 7,740 | 154 | 119 |
| review | 127 | 220 | 103 |
| decline | 45 | 47 | 736 |

- **Decisions:** 595 changed (6.40%). Approvals fell from 86.24% to 85.16%, reviews from 4.84% to 4.53%, and
  declines rose from 8.91% to 10.31%.
- **PD:** up for 73% of them; the mean rose from 0.0755 to 0.0803. Bureau records more often lowered risk than raised
  it.
- **Routes:** the bureau-history review route (D116) went from 59 files to 1. A decline led by the hidden bureau group
  goes to review; without bureau records, no decline is led by it. That is why reviews fell when D187 #4 predicted a
  rise.
- **Outcomes:**
  - 172 applications were approved that would not have been; 34 of them defaulted (19.8%).
  - 273 were approved with full records but reviewed or declined as sent; 230 of them were repayers.
  - 222 were newly declined, 168 of them repayers.
- **Money** (the served economics: margin 12%, LGD 60%, review cost 0.3%, reviewers catching 30% at the cutoff):
  - At the model's full-record PD (its own view of these applicants' risk): **−0.564 per 1,000 of principal**.
  - On the actual outcomes: +0.141 per 1,000 of principal, 95% interval over applicants −1.071 to +1.307. Not
    distinguishable from zero.
  - Over the whole book from week 9 (36,000 applications), the realised change is +0.037 per 1,000 of principal.

The money is small because the loss is diluted. Only 6% of the affected decisions change, and they change both
ways: 172 newly approved against 273 approvals lost. That may not hold for a feed that fails for a different 30%,
for example for one product or one region.

## Root cause

The request format has no way to say "this applicant's bureau records are missing because the feed failed" as
opposed to "this applicant has no bureau history". The service builds the same features from both: no bureau rows,
BUR_NO_RECORD = 1, every BUR_* and BB_* input missing. The model then scores a thin-file applicant. This is by design
(D132: nothing that decides changes in Phase 9), and it was known (ADR 0014 D195, carried to Phase 10 as a
`bureau_status` field). The simulation also shows the second-order effect D187 did not foresee: the D116 review route
relies on bureau evidence being present, so a feed loss quietly removes those files from review.

## What the runbook would have done (D195)

| Week | Runbook step | Who |
| --- | --- | --- |
| 9 | Group the alerts by cause. M2 on 9 bureau inputs → the feed-loss checks (`docs/runbook.md`, section 3): the monitors (yes: 9 inputs of one block, "more missing"); the log (yes: 39.75% logged with no bureau record against 14–15% in weeks 6–8); ask the upstream feed owner for their record counts. Open an incident; tell the owner. M4 and M5 in the same week: "one large week" (runbook section 5); note them, do not act on them | On-call engineer |
| 9 | **No pause: a 30% loss is partial (D255).** The same day, a message to the owner with the window (from the first week-9 decision) and the decision ids logged with BUR_NO_RECORD = 1 in it (`docs/runbook.md`, section 3) | On-call engineer |
| 9–10 | The upstream count, when it comes, confirms or denies the loss. Under the original D195 a confirmed loss would have paused scoring; under D255 it does not | On-call engineer and upstream feed owner |
| 10–12 | The decline cap alerts: a business event (D235), for the owner, with the attribution above | Owner |
| When the feed is back | The owner decides whether the affected declines and reviews are re-decided with full records: 222 newly declined (168 of them repayers) and 154 + 119 lost approvals in this incident. By hand from the log's decision ids until Phase 10 provides re-decision | Owner |

The simulation cannot produce the upstream count, so in S3 the loss could not have been confirmed from our data
alone. That is the honest limit of the runbook: our own log shows "more applicants without bureau records", never
"the feed failed".

## What went right

- M2 was specific and immediate: the right block, the first week, every week, and no spill into other blocks.
- The incident's numbers were rebuilt from stored data alone. The full-record decisions for 99.94% of the affected
  applications were already in other logs of the same bundle, and the system's determinism made them a valid
  baseline.
- Thresholds v2 removed the two M7 alerts of the record (v1) that had nothing to do with the loss.

## What went wrong

- **D187 #4 predicted the wrong direction for reviews** (D236). It assumed bureau-led declines go to review (D53).
  With no bureau records, nothing is bureau-led any more.
- **Week 9's decision-mix alerts were coincidence**, and only a rebuild with full records showed it. In live use that
  rebuild is impossible: the full records never arrive. The runbook therefore tells the on-call engineer to weigh "one
  large week" before reading M4 or M5 as a cause.
- **The best single signal only warns.** BUR_NO_RECORD's PSI jumped from 0.0002 to 0.34, but it is outside the 20
  alerted inputs (D203), chosen by importance, not by role.
- **Pausing would have cost more than the loss.** D195 let the on-call engineer pause on a confirmed feed loss. Here the
  loss cost about 0.5 per 1,000 of principal on the affected applications (model view); a pause stops every
  application. Settled by D255 (manager, 11 Dec): a partial loss never pauses; affected applicants are re-decided when
  the feed is back.
- **The service has no pause switch.** "Pause scoring (503)" means stopping the service. A planned maintenance answer
  would be kinder to callers and is out of scope in Phase 9 (D132).

## Action items

| # | Action | Owner | When |
| --- | --- | --- | --- |
| 1 | Add a `bureau_status` field (sent, not found, feed unavailable) to the request, so a feed loss is visible in the log (ADR 0014, carried) | Owner (a schema change) | Done in Phase 10 (D283): `ok`, `no_record`, `unavailable`; logged with each decision; `unavailable` answered 503 (O5, D298) |
| 2 | Agree with the upstream feed owner on a daily count of bureau records sent per application, the evidence the runbook needs to confirm a loss | Owner and upstream feed owner | Before go-live. The check exists (Phase 10, D283: `make feed-check --upstream`, F2); on S3 it finds 9,295 applications that lost their records, each week from week 9, and none in S0 (`reports/feed_loss.md`). The agreement with a real feed owner remains |
| 3 | Alert on BUR_NO_RECORD's share (or add it to the alerted inputs) as a feed-health statistic, outside the drift budget | Owner (a new decision; thresholds are frozen) | Done in Phase 10 (D283): F1, a fixed limit of half A's share plus 5 points (0.1964), outside the budget; alerts in S3 weeks 9–26, none in S0 |
| 4 | Revisit D195's pause on a partial feed loss, with this incident's numbers | Manager, on the owner's delegation | Done: D255 (11 Dec). A partial loss never pauses; a total loss still does; re-decision of the affected declines and reviews when the feed is back |
| 5 | Decide what happens to D116's review route when bureau records are missing for a known reason | Owner | Done in Phase 10 (D298, D302): records known to be unavailable are not scored at all (503); a known `no_record` is a thin file, scored as today, D116's route included |
| 6 | A pause switch that answers 503 without stopping the process (a serving change) | Owner | Done in Phase 10 (D283): the `PAUSED` flag file beside the log; `/health` reports it; reviews go on |
