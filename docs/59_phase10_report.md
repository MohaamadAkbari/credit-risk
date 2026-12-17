# P01 Credit Default Risk — Phase 10 report: improve and iterate

*16 December 2026. What Phase 10 set out to do, what it built, what it found, and what it leaves undone. Plan:
ADR 0015 (D280–D298) and its amendments (D299–D390). Reviews: `docs/47`, `docs/48`, `docs/50`–`docs/58`. The
documents that close it: [`docs/iteration_plan.md`](iteration_plan.md), [`docs/limitations.md`](limitations.md),
[`docs/governance.md`](governance.md).*

*Every week in this report is simulated: the data has no dates (D177), and outcomes arrive on an assumed schedule
(D178). The champion decided unchanged throughout, `production` never moved, and the test fold stayed closed (D280).
Each number names the committed report or decision it comes from. The reports are rebuilt by `make check-reports`.*

## The headline: keep the champion, close the challenger (D290, D380)

**The challenger is not worse than the champion on validation, and no test that could show it is better fits the
owner's horizon.**

- **Not worse.** XGBoost C, under its own policy committed before validation was read, passes every gate (R5.2). Paired
  with the champion, it earns +0.53% more profit [+0.03%, +1.06%] and has a higher age ratio among repayers, +0.019
  [+0.009, +0.031] (R5.3, `reports/challenger_5b.md`). But this re-reads the fold that Phase 7 already read, so it is
  no new evidence that the challenger is better (D342).
- **No test fits.** A test needs 80% power within 2 years of enrolment plus the 12-month outcome wait (O6, D298). At
  2,000 applications a week (`reports/test_design.md`):
  - randomising all traffic needs 1,957,210 applications per arm, 37.6 years of enrolment;
  - randomising only where the two systems route differently (5.42%) needs 10,749 per arm, 3.8 years, with power
    0.53 within 2 years.
- **So the rule fixed on 14 December (D290, applied by D374) gives "keep the champion, close the challenger".** The
  challenger stays on record and reopens only at about 3,800 applications a week, or when a retrain produces a new
  challenger (D380).

## In one paragraph

Phase 10 closed the loop that Phase 9 left open, as far as a project without live traffic can.

- **It built what monitoring needed to run in production:**
  - an outcome feed for M7–M9 (step 2);
  - tools for a lost bureau feed (step 3): a `bureau_status` field, a pause switch, an upstream count check and a
    re-decision command.
- **It built retraining with gates and a rehearsed rollback (step 4).** Retrained on its own data, the champion came
  back bit for bit. Candidates built to fail were refused.
- **It took the challenger through a fixed path (steps 5–6):** a policy committed out of fold, one guarded read on
  validation, and shadow scoring from the decision log.
- **It gave the fairness monitor its first test on outcomes (step 7):** S5, a shift in young applicants' risk.
  M6 caught it at the first window it could.
- **It designed the test that could settle the challenger, and two holdouts (step 8a).** None of them fits the
  owner's horizon at today's volume.

Of the 18 pre-registered rows, 17 were judged, and all 17 passed. R5.1 was reported, not judged. One row was restated
after a cross-platform result (R2.1), and one pre-registered number was wrong and is corrected on the record (R3.2).

## How the phase ran

| Step | What happened | Record |
| --- | --- | --- |
| 0, 1 | Phase 9 merged (#9); ADR 0015 with expected results and their null pass probabilities; plan review: no recalibration, a feasible-test condition; owner's O1–O6 | `5b46438`, `b7b7e7f`; D279–D298; `docs/47`, `docs/48` |
| 2, 3 | Outcome feed; feed-loss tooling; S0 through the rebuilt image on the Mac | `efe0c18`, `6581c3b`; D299–D312; `docs/50` |
| 4 | D310's fixes; `make retrain`, gates, rollback rehearsal on a copy of the registry | `47cbf6d`, `6439138`; D313–D326; `docs/51` |
| 5a | The challenger's policy committed out of fold; R5.2's measured SD; the D202 diagnostic, with the fold models recovered by a verified refit | `d149b7b`; D327–D337; `docs/52` |
| 5b | The one read of the challenger on validation | `64e9599`, `e7453dc`; D338–D346; `docs/53` |
| 6 | The challenger in shadow, offline from the log | `afc0fef`; D347–D355; `docs/54` |
| 7a, 7b | S5's strength chosen on half A by simulation; S5 and its twin run once on half B | `9c2de92`, `c1d28ab`, `fac5925`; D356–D374; `docs/55`, `docs/56` |
| 8a, 8b | Test design and iteration plan; limitations | `dbc05b1`, `0e20c14`; D375–D390; `docs/57`, `docs/58` |
| 8c, 8d | Governance pack; this report, the model card, README and write-up | `1bc3177`; D391–D394 |
| Close | The closing review: `make train`, the README's quick start; P01 complete | `docs/60`; D395–D398 |

## The pre-registered record (ADR 0015, D289)

| Row | Expected | Result | Source |
| --- | --- | --- | --- |
| R2.1 | M7–M9 through the feed equal the stored outputs | **Pass, restated.** The feed's outcome tables are exact; the stored outputs agree within 1e-9 with identical alerts and episodes. Exact equality passed on the Linux VM and failed on the Mac on float digits, so the row was restated before its Mac result counted (D301, D306) | `reports/outcome_feed.md` |
| R2.2 | The feed refuses each of eight bad events | Pass (tests) | `tests/test_feed.py` |
| R3.1 | Without the new field, the rebuilt image gives Phase 8's answers | Pass: S0 identical; image 984 MB; p99 108.8 ms, one client (D311) | `data/models/phase10/container/S0/check.json` |
| R3.2 | The upstream check finds exactly the records lost in incident 001 | **Pass, number corrected:** 9,295, not the 9,291 pre-registered (D303, D308) | `reports/feed_loss.md` |
| R3.3 | `redecide` gives the full-record decisions | Pass: all 10,794 covered; 595 decisions change, as incident 001 found | `reports/feed_loss.md` |
| R3.4 | The no-bureau-record limit: silent in S0, alerts in S3's week 9 | Pass: alerts in weeks 9–26 of S3, never in S0 | `reports/feed_loss.md` |
| R3.5 | Rejected requests logged as the harness counts them | Pass, weakly: S0 had none (0 = 0); a planted test carries it | `reports/feed_loss.md` |
| R3.6 | The pause switch answers 503 and decides nobody | Pass (tests) | `tests/test_feed_loss_service.py` |
| R4.1 | The champion retrained on the Mac gives its validation PDs bit for bit | Pass: 4,146 rounds, policy `a524b440`, 37 of 37 numbers (D324) | `reports/retraining.md` |
| R4.2 | Two failing candidates refused | Pass: shuffled labels (lift +0.34%), a 12% decline cutoff (11.91% declined) (D325) | `reports/retraining.md` |
| R4.3 | Promotion and rollback on a copy; the real registry untouched | Pass (D325) | `reports/retraining.md` |
| R5.1 | The challenger's O/E in PD (0.14, 0.18], reported | 0.982 [0.888, 1.076] against the champion's 1.161 [1.068, 1.254]. **Not a calibration advantage:** the band was chosen on the champion's validation (D341) | `reports/challenger_5b.md` |
| R5.2 | The challenger passes every gate | Pass: lift +14.57%, declined 9.89%, default among auto-approved 5.08%, thin-file 0.941, gender 0.963, age 0.819 (D340) | `reports/challenger_5b.md` |
| R5.3 | Paired profit and age ratio at least 0 | Pass: +0.53% [+0.03%, +1.06%]; +0.0191 [+0.0085, +0.0309] (D340) | `reports/challenger_5b.md` |
| R6.1 | Shadow PDs for every logged decision, twice identical, logs unchanged | Pass for S0–S4, 52,000 decisions each; S0's shadow PDs equal the stored validation PDs exactly on the Mac (D350) | `reports/shadow.md` |
| R7.1 | S5: M6 alerts within 13 weeks of week 5 | Pass: week 13, the first window it could; ratio 0.712 (D368) | `reports/s5.md` |
| R7.2 | S5's twin: no M6 alert | Pass: none; ratio 0.808–0.848 (D368) | `reports/s5.md` |
| R7.3 | The estimator within 0.027 of the true ratio | Pass: 0.683 estimated, 0.670 true, error 0.014 (D368) | `reports/s5.md` |

R5.1 is reported, not judged, so 17 of the 18 rows were judged, and all 17 passed.

## What Phase 10 found

**1. The challenger's edge cannot be tested at this volume (D377, D380).** The verdict is above. Two more
facts shape any future test:
- Shadow scoring cannot replace it: the champion declines the files only the challenger would approve, so their
  outcomes never arrive. On validation that is 937 applicants (D343).
- A test on disagreements needs both systems scored live at decision time, which the service does not do (D347,
  D381).

**2. The under-prediction near the cutoff is mostly selection (D334).** Phase 9's D202 read the served model's
O/E in PD (0.14, 0.18] as 1.161. The paired diagnostic against the mean of the five fold models is +0.059
[−0.013, +0.136] in that band. Both models under-predict by about 6–7% in (0.14, 0.22] on validation, against about
1.00 out of fold. Nothing was recalibrated (D292). The diagnostic needed the fold models, which Phase 6 never kept;
the champion was refitted with them, and the refit reproduced it bit for bit (D327, D332).

**3. The fairness estimator has two cases, and both are now on the record (D370).**
- In S5, the risk shift is one the model can see. The true age ratio among repayers fell from 0.785 to 0.670, and
  the estimate moved with it, to 0.683.
- In S2, re-read from Phase 9's stored log (D367), the true ratio fell from 0.802 to 0.778 while the estimate rose
  from 0.791 to 0.794.

The estimator tracks risk in the model's inputs and can miss risk outside them. Only outcomes for declined applicants
can tell the two apart.

**4. Two monitors are silent at first.** M8, the reviewer monitor, has its first reliable reading at week 69, when
1,200 matured band files exist; every Phase 9 run is provisional before that (D366, D371). M6 cannot alert before
week 13 of a fresh run (D362).

**5. The serving changes kept every answer.** The rebuilt image gave S0's Phase 9 answers exactly (R3.1). Re-deciding
incident 001's affected applicants with full records reproduces the 595 changed decisions (R3.3).

**6. Retraining reproduces and refuses; it has never improved.** There is no new labelled data (D280), so the
pipeline is shown only on the data it was built from (D387).

## What Phase 10 changed

**Code:**
- `src/credit_risk/monitor/`: the outcome feed (`feed.py`, `feed_report.py`), feed-loss checks (`feedcheck.py`,
  `feedloss_report.py`), S5 (`s5.py`, `s5_run.py`), and the rules R7.1–R7.3 in `expected.py`.
- `src/credit_risk/serve/`: `bureau_status`, the pause flag, the `rejected` table and `redecide.py`. Every answer to a
  request without the new field is unchanged (D280, R3.1).
- `src/credit_risk/models/`: `retrain.py`, `registry_test.py`, `retrain_report.py`, `challenger.py`,
  `challenger_5b.py`, `shadow.py`, `test_design.py`.

**Configs:**
- `configs/challenger.yaml`: the challenger's policy, committed before validation was read.
- `configs/s5.yaml`: S5's strength, committed before it ran.
- `configs/feed_health.yaml` and `configs/retrain/`.

**Reports:** 9 new reports in `make check-reports`: `outcome_feed`, `feed_loss`, `retraining`, `challenger_5a`,
`challenger_5b`, `shadow`, `s5_strength`, `s5`, `test_design`.

**Docs:**
- New: `docs/iteration_plan.md`, `docs/limitations.md`, `docs/governance.md`.
- Updated: `docs/runbook.md` (the feed, feed loss, and M8's week 69, added in 8d), `docs/incident_001.md` (action
  items), the model card and the README.

**Changed in what decides:** nothing. The champion, its policy and `production` are as Phase 7 and Phase 8 left
them.

## What Phase 10 did not do

The full list is in [`docs/limitations.md`](limitations.md) ("What Phase 10 did not do"):
- no holdout and no A/B test was run (O2);
- the challenger was never scored inside the service (D347);
- nothing was recalibrated (D292);
- latency was not diagnosed (O3);
- no real outcome feed or upstream count was connected;
- the Evidently page was dropped (O1).

## Reproducing Phase 10

```bash
make outcome-feed-report     # step 2: R2.1
make feed-loss-report        # step 3: R3.2-R3.4 on the stored S0 and S3 runs
make retraining-report       # step 4: R4.1-R4.3 from the stored results (make retrain-all refits; Mac, about 16 minutes each)
make challenger-5a-report    # step 5a
make challenger-5b-report    # step 5b, from the stored reading
make shadow-report           # step 6: R6.1
make s5-report               # step 7a: recomputes the first 100 series
make s5-run-report           # step 7b: R7.1-R7.3
make test-design             # step 8a: D290's verdict
make check-reports           # every committed report rebuilt and compared
```

The one-read steps (`make challenger-5b`, `make s5-run`) only recompute and compare now: their first reading is
stored and committed.
