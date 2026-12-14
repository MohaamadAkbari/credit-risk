# P01 Credit Default Risk — Manager's review of Phase 9 step 4, and the brief for step 5

*9 December 2026. Manager. Reviewed: commit `a006bcc` (nulls, thresholds, alerts), `docs/35` (step 4),
`reports/monitoring_thresholds.md/.json`, `configs/monitoring.yaml` (fingerprint `7053dd9a…`),
`src/credit_risk/monitor/{nulls,alerts,thresholds,monitors,performance,run}.py`, `tests/test_monitor_thresholds.py`,
ADR 0014 D187 #7 and D207–D210. The owner's Mac run: `make test` 311 passed, 1 skipped; `make lint` green. Checked
again on the stored validation nulls and on half A's band files; no half-B row and no scenario was read.*

## Verdict

**Step 4 is accepted, and D207–D210 are accepted (D211). Step 5 can start.** The thresholds were set on one set of
null series and checked on another, and they meet the budget: 5.94% of null weeks raise an alert against 6%, and 0.89
false alerts a quarter across all monitors against D175's 1. The step did what a calibration step is for. It found
two bugs that would have produced convincing but wrong monitoring: a level pinned at 1.0 by ties, and fairness alerts
switched off by a floor meant for missing rates. Both are fixed and tested. The one miss (M7's worst evaluation, 7.58%
against 7%) was reported, not re-tuned. The D193 figure went into D187 #7 before any scenario ran.

Below are one design limit that has to be stated before S0 runs (finding 3), one gap in how the step checks itself
(finding 1) and some smaller points.

## Findings

1. **The second bug was found by reading a table, not by a check.** Fairness alerts could never fire, yet validation
   still looked right: 5.72% of weeks alerted against a 6% budget, because the other monitors filled it. A family
   that is switched off is invisible in a total. I split the validation nulls by monitor family (weeks 13–26, 5,000
   series):

   | Family | Null weeks with an alert |
   |---|---|
   | M2 missing-rate change (158) | 2.91% |
   | M3 PSI, alerted inputs (20) | 2.32% |
   | M5 weekly share changes (3) | 0.38% |
   | M6 13-week estimated ratios (2) | 0.23% |
   | M4 mean-PD change / PSI of PD | 0.10% / 0.08% |
   | M5 top-reason PSI / 4-week review share | 0.10% / 0.07% |
   | Any | 5.94% |

   The report should carry this table, and a test should fail if any family in the budget never alerts on the null.
   That is step 5, task 6. It changes the report, not the config.

2. **What the table means for the runbook.** One common rank level gives every statistic the same tail probability,
   so families with many statistics take most of the budget: about nine false alerts in ten will be M2 or M3. An M4 or
   M6 alert on noise happens about once in 400–1,300 weeks, so it deserves more weight. This is a property of D184 and
   it is correct. The runbook (step 7) must say so.

3. **M8's break-even alert cannot fire, and on half B ê reads high. I state both now, before S0 (D213).** I simulated
   ê on half A's 1,069 band files with *c* drawn from its 1,000 bootstrap values (D201), as `nulls.catch_halfwidth`
   does:

   | Reviewed band files | *e* = 0: ê 2.5% / median / 97.5% | *e* = 0.3 | *e* = 0, *c* of half B |
   |---|---|---|---|
   | 1,200 | −0.21 / 0.00 / 0.18 | 0.13 / 0.30 / 0.45 | −0.08 / 0.12 / 0.28 |
   | 2,400 (about S0) | −0.19 / 0.00 / 0.16 | 0.16 / 0.30 / 0.42 | −0.05 / 0.12 / 0.26 |
   | 5,000 | −0.17 / 0.00 / 0.15 | 0.17 / 0.30 / 0.40 | −0.04 / 0.12 / 0.25 |

   M8 alerts when the upper bound of ê falls below 7.5%. Even with reviewers who catch nobody and 5,000 files, the
   upper bound stays near 0.15. The cause is *c*: it was estimated from 192 defaults, and its uncertainty does not
   shrink as reviews accumulate. **No amount of review data can show the band is below break-even while *c* comes
   from half A.** On top of that, *c* is 1.19 on half A and 1.06 on half B (D201), so on every half-B scenario ê reads
   about 0.1 too high. The interval still covers the true *e*, so D187 #7's "recovers *e* within its interval" can
   still hold. Decision: keep the rule, because it is E3's economic line and the right question. Report it as
   unreachable under the current *c*, and add the expected readings to D187 #7 now (done below). The remedy is to
   measure *c* in production, which needs a policy change: a small random share of band files decided without review
   (D214, Phase 10, the owner's decision).

4. **The D193 figure is a boundary value.** At 1,200 files the half-width is 0.150 against a target of 0.15. The table
   also has simulation noise (0.132 at 2,000 files, then 0.134 at 2,500). Read the figure as "about 1,200, somewhere
   between 1,000 and 1,500". The written figure stands. It answers "how long before 0.3 can be told from 0", not "how
   long before the break-even can be tested" (finding 3).

5. **M7's worst evaluation, 7.58% against 7%, is accepted (D212).** One level covers 20 evaluations whose visible
   defaults differ, so evaluations differ around the 7% mean (6.93%). D175's budget is for the whole system, and it
   holds (0.89). Re-tuning per evaluation would add 20 parameters to fit on the same nulls for a 0.6-point gain.

6. **Smaller points, all accepted:**
   - The 13-week age-ratio alert level (0.757) sits just above the 0.75 floor, so the two age alerts nearly coincide.
     The runbook should treat them as one alert.
   - Some reported (not alerted) inputs never vary in half A, so their warning level is 0.0000. `FLAG_CONT_MOBILE` is
     one: any change will warn, but only as a report.
   - The missing-rate floor binds for 92 of 158 inputs. S3 moves the bureau inputs by about 30 points, so the floor
     cannot hide it.
   - The config was fingerprinted three times inside the step (`3e42…`, `a707…`, `7053…`). That is acceptable, because
     every version came before any scenario. **From now on it is frozen.** `make check-reports` must keep reproducing
     the thresholds report, and the monitor refuses a config that does not match its fingerprint.
   - `make monitor` already refuses a log whose model version is not the reference's (`expect_version`). Step 5's CI
     run on the synthetic bundle must show that refusal, not work around it.

7. **The owner's Mac check is half done.** `make test` and `make lint` are green on the Mac (311 tests, including the
   lock-file and model-library tests the VM skips). `make check-reports ARGS="monitoring_reference
   monitoring_thresholds"` was not reported. It is required before step 6 (the first full scenario), not before step 5.

8. **Housekeeping.** The project's copy of `docs/decision_log.md` was not updated in step 4, because the file is too
   large for the upload tool in one read. The repository is the master copy (D33). The project copy needs to be
   refreshed by hand or once the tool allows it.

## Decisions

| ID | Decision | Status |
|---|---|---|
| D211 | **Phase 9 step 4 accepted; D207–D210 accepted.** Frozen config `7053dd9a9d6131dbd5263e7487b88e17a92495d4b4ad57a9f1917ec8ded3b10f`; any change needs a new decision | Accepted (manager, 9 Dec) |
| D212 | **M7's per-evaluation spread accepted as reported** (mean 6.93%, worst 7.58% against 7%); not re-tuned per evaluation; the system budget (0.89 a quarter) is what D175 limits | Accepted (manager, 9 Dec) |
| D213 | **M8's break-even rule is kept and declared unreachable under *c* from half A:** with reviewers who catch nobody the upper bound of ê stays near 0.15 at any number of files, so it never falls below 0.075. On half B, ê reads about 0.1 high (*c* 1.19 on A against 1.06 on B). Both are written into D187 #7 before S0 runs. M8 is reported with the interval and the D193 timeline | Accepted (manager, 9 Dec) |
| D214 | **Carried to Phase 10 (owner's decision there):** measure *c* in production with a random review holdout. A small share of band files (for example 5–10%) gets its base decision without review and is followed to outcome, which gives the band's own default rate, so ê no longer depends on a historical *c*. It is a policy change (D132), and its cost is the review value forgone on the held-out files | Accepted (manager, 9 Dec); owner decides in Phase 10 |

**Added to ADR 0014 D187 #7 (manager, 9 December 2026, before any scenario):** "On half B, ê reads about 0.1 above
the *e* that was set, because *c* is 1.19 on half A and 1.06 on half B (D201). At S0's roughly 2,400 band files the
interval is about ±0.15. The *e* = 0 variant reads about 0.12 (interval about −0.05 to 0.26), and M8 does not alert:
with *c* from half A its upper bound cannot fall below 0.075 (D213)."

## Step 5 — the replay harness and the smoke scenario (engineer)

The prompt for the engineer follows. It is also the record of what step 5 must deliver.

```text
Be the MLE. Do step 5 of ADR 0014: the replay harness and the 2-week smoke scenario, in-process and in CI.
Then stop for the manager's review. Do not start step 6.

MANAGER DECISIONS ALREADY TAKEN
- docs/37: step 4 accepted; D207-D210 accepted (D211); D212, D213, D214. Record them in docs/decision_log.md as
  "Accepted (manager, 9 Dec)" (section Y), and mark D207-D210 accepted. D187 #7's addendum is already in ADR 0014.

HARD RULES
- The test fold stays closed (D176). The harness takes applicants from half B or Kaggle's application_test only, and
  refuses half A or test-fold ids (a test shows it).
- Nothing that decides changes (D132, D176): no edit under src/credit_risk/serve, configs/phase7.yaml, the bundle or
  the Dockerfile. The harness lives in src/credit_risk/monitor, which stays out of the image (D197). monitor may
  import serve; serve never imports monitor.
- configs/monitoring.yaml (7053dd9a...) and configs/monitoring_reference.json (57c4fa36...) stay byte-identical.
  No threshold changes. `make check-reports ARGS="monitoring_reference monitoring_thresholds"` must reproduce.
- Run only the scenario `smoke`: 2 weeks of 2,000 from half B, with its own name and seed, never reused as S0. Do not
  run S0 in full or any of S1-S4. Do not judge smoke's alerts against D187: it tests the plumbing.
- Never stash, reset, check out or clean in the owner's working tree (D204).
- VM: ~/venv9 with PYTHONPATH=src. Each shell call has a 180 s limit, so make runs resumable and do them in chunks.
- Do not commit or push. Give the owner the commands at the end.

TASKS
1. Scenarios (monitor/scenarios.py). A Scenario has a name, a source (half B or application_test), a seed, weeks,
   per_week, and three hooks:
   - select(week, rng): applicant ids, drawn with replacement, seeded per (scenario seed, week), as in D177;
   - transform_records(week, tables): S3 uses this later;
   - transform_outcomes(...): S4 uses this later.
   Implement S0 and smoke now (smoke = S0's hooks, 2 weeks, a different seed). S1-S4 are step 6. The interface must
   take them without changes: show that with a unit test using toy hooks.
2. Harness (monitor/replay.py, `make monitor-replay SCENARIO=<name> ARGS=...`), in two phases (D194).
   a. Score phase. For each week:
      - raw records from the interim tables through serve.schema.from_tables, as serve-check does, plus the audit
        block (age band, gender);
      - request ids p9/<scenario>/<week>/<seq>;
      - 1,900 applicants in requests of 100, and a latency slice of 100 sent one per request, at seeded positions
        recorded in the run's metadata (D185);
      - SQLite and JSON lines written as `make monitor-reference` does. Reuse that client code; do not copy it;
      - rejected requests (413/422) counted by the harness in a per-week sidecar file for M1 (D179 gap 1);
      - resumable by request: requests already in the log are skipped. Find out how the service writes a
        multi-applicant request (one transaction or not), and make a half-written request either impossible or
        detected and refused with instructions.
      In-process by default; `--url` for HTTP (step 8 uses it on the Mac container).
   b. Review phase. For every decision routed to review, a simulated reviewer:
      - catches a defaulter with probability e x s_i (s_i from PolicyEconomics.catch's scaling, D193);
      - declines a repayer with probability f;
      - draws seeded by (seed, scenario, variant), in decision order (as D206);
      - posts POST /review/{decision_id}.
      The variant e=0.3, f=0 writes into the scored log. Any other variant first copies the scored log to
      data/models/phase9/<scenario>/<variant>/ and posts to a service started on the copy; the original must be
      byte-identical afterwards.
   c. Outcomes. One implementation only: monitor.outcomes.simulate. The harness sends no outcome to the service. If
      a file of outcomes is written, it comes from that function.
3. Monitor the smoke log with the frozen config:
   `make monitor ARGS="--log data/models/phase9/smoke/decisions.sqlite --name smoke --outcomes split"`
   The output must include statistics, alerts and episodes, and M8 rows for both variants.
4. Smoke checks, in-process on the VM. Put the results table in docs/35.
   a. 2 x 2,000 decisions, each logged once; request ids parse to weeks 1-2; 100 one-applicant requests per week;
      0 rejected.
   b. Both log forms read identically, and every monitor table built from them is identical.
   c. Every decision equals the served system's answer for that applicant (Phase 8 parity cache): PD within 1e-12,
      decision and reasons identical, and repeated applicants answered identically.
   d. Determinism: week 1 rerun into a fresh folder gives the same log, except decision ids, created_utc and
      server_ms.
   e. Resume: stop week 2 partway (after N requests), resume, and get the same content as an uninterrupted run, with
      no duplicates.
   f. Reviews: one outcome for every review decision in both variants (e=0.3 f=0, and e=0 f=0 on a copy); the
      original log's SHA-256 unchanged by the copy variant.
   g. HTTP: one week of 200 applicants against a local uvicorn on 127.0.0.1 gives the same answers as in-process,
      apart from latency.
   h. Throughput, and an estimate of the runtime of the full S0 and of all five passes (D194).
5. CI: add the harness to the existing test job. Use the synthetic test bundle and synthetic tables: 2 weeks x about
   50 applicants, in-process, both phases, with checks a, b and d. No real data, no thresholds. Show that `make monitor`
   refuses to apply the frozen config to the synthetic bundle's log (model version differs) and that the
   statistics-only path runs. Under about one minute.
6. Thresholds report (docs/37 finding 1): add the per-family alert shares on the validation nulls, plus a test that
   fails if any budget family alerts in fewer than 0.05% of null weeks. Only the report and its JSON change. The config
   and its fingerprint must not, and check-reports must reproduce afterwards.
7. Tests:
   - week selection is seeded and with replacement;
   - request ids round-trip;
   - half A and test-fold ids are refused;
   - the simulated reviewer recovers e and f on synthetic data;
   - resume leaves no duplicates;
   - a variant copy leaves the original untouched;
   - serve never imports monitor (extend the existing test).
8. Docs:
   - docs/35, a step-5 section;
   - docs/decision_log.md: section Y with D211-D214; new decisions from D215; open item 44;
   - the README's make targets, if listed there.
   Save the updated docs to the project.

DONE WHEN
- make test and make lint green (the lock-file test may fail on the VM);
- `make check-reports ARGS="monitoring_reference monitoring_thresholds"` reproduces;
- nothing under src/credit_risk/serve, the bundle, configs/phase7.yaml or the two monitoring configs changed
  (show `git diff --stat` for them);
- the smoke runs end to end with checks a-h in docs/35;
- the CI step is added;
- new decisions logged.
Then stop for the manager's review.
```

## Owner

- Before step 6: run `make check-reports ARGS="monitoring_reference monitoring_thresholds"` on the Mac and report
  the result (finding 7).
- Phase 10: D214 (a review holdout to measure *c*) is yours to decide. It trades some review value for a monitor that
  can test the band's economics.
