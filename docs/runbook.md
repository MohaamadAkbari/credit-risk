# Runbook: monitoring the credit-risk service (Phase 9; feed-loss tools of Phase 10)

*Written in step 7 of ADR 0014 against thresholds v2 (`configs/monitoring_v2.yaml`, fingerprint `559a1ada…`; D232,
D233, D237, D248). Actions follow D195 as amended by D255 (a partial feed loss never pauses). The scenario evidence comes from `reports/monitoring_S0_v2.md` …
`monitoring_S4_v2.md` (the second reading, post hoc) and the record `reports/monitoring_S0.md` … `S4.md` (v1); the S3
numbers come from `reports/incident_001.md`. The weeks in all of them are simulated: the Home Credit data has no dates,
so a week is 2,000 applications drawn as each scenario says (C1). A test (`tests/test_runbook.py`) holds every alert
source of the v2 config to an entry here, by the tag in its heading. Phase 10 step 3 (ADR 0015, D283) added the pause
switch, the feed-health readings F1 and F2, `make redecide`, the `bureau_status` request field and the log of refused
requests; section 3 says how they are used.*

## 1. Roles and the actions each may take

| Role | Who | May do alone |
| --- | --- | --- |
| On-call engineer | The engineer running monitoring that week | Run the checks below; open an incident; **pause scoring on a correctness failure** (section 3) |
| Owner | Mohammad Akbari (project owner, risk and policy) | Everything else: rollback to an earlier registered version, routing a segment to review, any policy, threshold or economics change, resuming after a pause |
| Upstream feed owner | Whoever runs the system that sends bureau and bureau-balance records with each application | Confirms or denies a feed loss with their own record counts (section 3) |

Rejected outright (D195): **"send everything to review"**. Review capacity is about 5% of applications, so this
would be about 20 times capacity.

## 2. Running monitoring

Thresholds v2 are not the default of `make monitor` until Phase 9 closes (D248), so pass `--config v2` every time.

**Live use** (weeks are ISO weeks of the decision's `created_utc`):

```bash
make monitor ARGS="--log <the service's decisions.sqlite> --name live/<YYYY-Www> --mode live --config v2"
```

The service writes its log to its `/data` volume (SQLite, and JSON lines on standard output when
`CREDIT_RISK_JSON_LOG=1`). Either form gives the same statistics (D179). M7, M8 and M9 need outcomes: in live use,
from the outcome feed (`make outcomes-ingest`, then `make monitor ARGS="... --outcomes feed --feed <folder>"`, ADR 0015
D282). Refused requests are in the log's `rejected` table since Phase 10 (D283); in live mode M1's rejected share reads
its 400, 413 and 422 rows (a 503 is a pause or a missing bureau report, read by the feed check below).

**M7 trusts the feed (D310).** M7 counts the defaults the outcome feed has sent. If the feed loses default events,
observed defaults fall while expected defaults do not, so M7's observed-over-expected reads low and the model looks
better than it is: the direction that would hide a decay like S4's. Nothing in M7 can see this until a cohort is
12 months old. Then every granted loan should have an outcome, and `performance.parquet` counts the ones that do not
as `granted_matured_no_outcome`:

- **Above 0 for a cohort:** M7 and M9 are not trusted for that cohort. Tell the owner and the outcome feed owner the
  same week, with the count and the cohort; do not act on that cohort's M7 or M9 readings until the feed is complete.
- **Every month:** reconcile with the outcome feed owner: granted loans per cohort in the log (approved, plus reviewed
  and approved) against the loans the feed reports on. A shortfall is a feed problem before it is a model result.

```bash
python -c "import pandas as pd; t = pd.read_parquet('data/models/phase9/live/<YYYY-Www>/performance.parquet'); print(t[t.key == 'granted_matured_no_outcome'])"
```

**Replay** (weeks from the request ids `p9/<scenario>/<week>/<seq>`; outcomes simulated on the D178 schedule):

```bash
make monitor-report SCENARIO=S3 ARGS="--version v2"     # the report from the stored outputs in data/models/phase9/S3/v2
make monitor ARGS="--log data/models/phase9/S3/decisions.sqlite --name _checks/S3_v2 --outcomes scenario --config v2"
```

The stored outputs under `data/models/phase9/S0` … `S4` are the record and are never rewritten: rerun the monitors
into a scratch name, as above. The stored log is only read (`immutable=1`, D273).

**Outputs**, in `data/models/phase9/<name>/`:

| File | What it holds |
| --- | --- |
| `statistics.parquet` | Every M1–M6 statistic per week and window (`week, window, monitor, statistic, key, value, alerted`) |
| `performance.parquet` | M7–M9 per evaluation week (every 4 weeks), with outcomes only |
| `alerts.parquet` | One row per crossing: `week, monitor, statistic, key, window, value, level, kind` |
| `episodes.parquet` | D192 episodes of the weekly monitors |

To read this week's alerts:

```bash
python -c "import pandas as pd; a = pd.read_parquet('data/models/phase9/<name>/alerts.parquet'); print(a[a.week == a.week.max()].to_string())"
```

**Alert, warning, episode** (D184, D192):

- `level == "alert"`, `kind == "budget"` (alert): the statistic is beyond its v2 level. The levels are set together so
  that a stable system raises an alert in about 6% of weeks. On fresh stable series, v2 gives 0.86 false alerts per 13
  weeks across all monitors, within D175's one per quarter (`reports/monitoring_thresholds_v2.md`).
- `level == "alert"`, `kind == "fixed"` (fixed limit): a business limit was crossed. It is a true reading of the
  limit, never a false alert (D235), even when the system is working as designed.
- `level == "warn"` (warning, a looser level, 25% of stable weeks): reported only. A warning never triggers an
  action. `kind == "reported"` marks the 138 inputs outside the budget, which only ever warn (D203).
- **Episode:** it opens in the first week a statistic crosses its alert level and closes after two consecutive weeks
  below it. Count episodes, not alert rows: one cause usually raises many rows (S3: 9 inputs every week).

## 3. Correctness failures: the only reasons to pause without the owner (D195, as amended by D255)

Pausing scoring is the only action the on-call engineer takes alone, and only for one of the three failures below.
**Pausing means setting the pause flag** (Phase 10, D283): create the file `PAUSED` beside the decision log (in the
container, `/data/PAUSED`; or the path in `CREDIT_RISK_PAUSE_FILE`) and write the reason in it, for example
`echo "reasonless decision, incident 002" > /data/PAUSED`. While it exists, `/score` answers 503 with `Retry-After: 60`
and decides nobody, `/health` reports `"status": "paused"` with the reason, reviews go on, and every refused request is
logged in the `rejected` table. Stopping the service (`docker stop <container>`) remains the fallback if the flag
cannot be written. Tell the owner at once; only the owner resumes, by deleting the file.

| Correctness failure | Evidence that is enough |
| --- | --- |
| A reasonless decision | Any alert `[fixed M1 reasonless 1]` (section 4) |
| A model version that is not the registry's `production` | `GET /version` returns a `model_version` or `bundle_id` other than the `production` alias in MLflow (`make register ARGS=--check` on the Mac verifies the bundle byte for byte, D141). The monitor also refuses a log of another version (D184) |
| A confirmed **total** upstream feed loss | All three confirmation checks below, and **at least 95% of a whole day's decisions logged with `BUR_NO_RECORD = 1`** (D255's "near 100% for a day"; the 95% is this runbook's reading, D258, set after the scenarios and never tested on one, D256, D266). The usual share is about 14% (`reports/incident_001.md`, weeks 1–8) |

**A partial feed loss never pauses scoring (D255).** Losing 30% of bureau records (S3) changed 6.4% of the affected
decisions and cost about 0.5 per 1,000 of principal on them, at the model's own full-record PD. A pause stops all
lending (`docs/incident_001.md`). Instead, the on-call engineer does three things:

1. **The same day**, sends the owner a message with:
   - the affected window: the first and last `created_utc` of the period with the raised no-bureau-record share;
   - the decision ids logged with `BUR_NO_RECORD = 1` in that window, with the count and the decisions among them:

     ```sql
     SELECT decision_id, request_id, created_utc, decision, route FROM decisions
     WHERE json_extract(features, '$.BUR_NO_RECORD') = 1 AND created_utc BETWEEN :first AND :last;
     ```

     The list includes genuine thin-file applicants, about 14% of decisions in normal weeks. Only the upstream feed
     owner's records can say which applications really lost their bureau records.
   - the evidence below, and whether the upstream feed owner has confirmed.
2. Keeps monitoring: the episode stays open.
3. **When the feed is back**, the owner decides whether the declines and reviews among the affected applications are
   re-decided with full records (D255). Put the decision ids in a file (one per line), then:

   ```bash
   make redecide ARGS="--log <decisions.sqlite> --ids <ids.txt> --records <folder of restored records> --out <folder>"
   ```

   It rescores each applicant with the records now available, through the served bundle, and writes old and new
   decisions side by side (`redecided.parquet`, with the transitions in `redecide.json`). It contacts nobody and
   changes no logged decision; whom to contact is the owner's decision. On incident 001's 10,800 affected decisions it
   gives exactly the stored full-record decisions (`reports/feed_loss.md`, R3.3).

**Callers that know the bureau is unreachable** send `"bureau_status": "unavailable"` for the applicant (D283). The
request is answered 503 with `Retry-After: 300` and nobody in it is decided (O5, D298); the refusal is logged with the
reason `bureau_unavailable`. Their count per day is the caller's own feed-loss signal:

```sql
SELECT substr(created_utc, 1, 10) AS day, COUNT(*) FROM rejected WHERE reason = 'bureau_unavailable' GROUP BY day;
```

`"bureau_status": "no_record"` marks a genuine thin file (the bureau answered: no record). It is scored as today, D116's
route included, and may not carry bureau rows.

**How a feed loss is confirmed.** The service cannot tell a lost bureau feed from applicants with no credit history:
both arrive as missing bureau records (`docs/incident_001.md`). Three checks:

1. **The monitors:** an M2 alert on at least 3 inputs of one source block in the same week, all in the direction "more
   missing". The source blocks are bureau inputs (`BUR_*`, `BB_*`) and earlier loans (`PREV_*`, `INST_*`, `POS_*`,
   `CC_*`). In S3 this was 9 bureau inputs every week from week 9; missing-rate changes ran +0.25 to +0.26, against v2
   levels of at most 0.0395. *The rule of 3 inputs was set after the scenarios (S3: 9 inputs; S4's false alerts: 1
   each). It decides the order of checks; it is never a threshold (D256).*
2. **The log (F1):** the share of decisions logged with `BUR_NO_RECORD = 1` jumps against the previous 4 weeks. In S3,
   every one of the 10,800 applications sent without bureau records was logged with `BUR_NO_RECORD = 1`. The share went
   from about 14% to about 40%. `make feed-check ARGS="--log <decisions.sqlite> --mode live --live-log"` reports it per
   week against the fixed limit in `configs/feed_health.yaml`: half A's share (0.1464) plus 5 points, **0.1964**. It
   alerted in every S3 week from week 9 and in no S0 week (`reports/feed_loss.md`, R3.4).
3. **Upstream (F2):** the upstream feed owner reports their own count of applications sent with bureau records, per
   day, as a file with columns `window` (YYYY-MM-DD) and `applications_with_bureau_records`. Add
   `--upstream <file>` to the command above: the shortfall per day is that count minus the decisions logged with
   `BUR_NO_RECORD = 0`, and **a shortfall above 0 confirms the loss** for that day. This is the only evidence that
   separates a lost feed from a real arrival of thin-file applicants. S2's campaign raised the same M2 inputs: 256
   alerts on 20 inputs from week 5. In S3, the shortfall was 9,295, in each of weeks 9–26, and 0 in every other week
   and in S0 (R3.2).

**Who signs:** the on-call engineer and the upstream feed owner, in writing, in the incident. Without the upstream
count, a loss is not confirmed. A partial loss goes to the owner either way; for a total loss, an unconfirmed one also
goes to the owner, who decides on the pause.

## 4. One entry per alert source

Each entry gives:

- what the statistic measures;
- its v2 level (the full table is in `reports/monitoring_thresholds_v2.md`, section "Levels");
- what the scenarios showed (the v2 second reading, with the v1 record where it differs);
- the first checks, in order;
- who decides, and the allowed actions.

Reference values are half A's (`configs/monitoring_reference.json`): approve 85.38%, review 5.20%, decline 9.42%,
mean PD 0.0786.

### M1 · p99 latency of one-applicant requests `[fixed M1 p99_server_ms_single 1]`

- **Measures:** the 99th percentile of `server_ms` over the week's one-applicant requests, in milliseconds. Larger
  requests share one time, so they are not used (D179 gap 2).
- **Limit:** above 2,000 ms (D16 as amended by D173). It is judged only on the container: in-process runs make the
  number meaningless (D194).
- **Scenarios:** judged on the container in step 8b: p99 106–111 ms per scenario, at most 228 ms in any week, with one
  client sending requests one after another (`reports/monitoring_container.md`). Under 10 concurrent clients, Phase 8
  measured 727 ms in the Mac container and 1,581 ms on AWS (`docs/31_phase8_report.md`).
- **First checks:**
  1. `single_requests` for the week in `statistics.parquet`: under about 20 and the percentile is a few slow calls.
  2. The host: CPU, memory, other containers.
  3. Whether the slow calls cluster in one hour (`created_utc`).
- **Decides:** owner. **Actions:** none without the owner. Latency is not a correctness failure, and latency tuning
  is out of scope (D173; open item 34).

### M1 · reasonless decisions `[fixed M1 reasonless 1]`

- **Measures:** the number of declines or reviews logged with no shown reason (`no_shown_reason = 1`, D159).
- **Limit:** above 0, so one is enough.
- **Scenarios:** 0 in every scenario, as in Phase 8 testing.
- **First checks:**
  1. Find the decisions: `SELECT decision_id, request_id, decision, route, reason_groups FROM decisions WHERE
     no_shown_reason = 1`.
  2. `GET /version`: is the bundle the registry's `production`?
  3. Their inputs: an out-of-contract value? (`out_of_contract`).
- **Decides:** on-call engineer, for the pause. **Actions:** **pause scoring** (section 3) and tell the owner. An
  applicant would get a decline without a reason, against D16. Fixing it changes what decides, so it needs the owner.

### M1 · out-of-contract share `[fixed M1 out_of_contract_share 1]`

- **Measures:** the share of the week's applicants with any input outside the contract of the serving limits
  (`configs/serving_limits.json`).
- **Limit:** above 1% (D207: half A has none, so a null level would be 0 and alert on one value; D145 #6).
- **Scenarios:** 0 in every scenario.
- **First checks:**
  1. Which inputs: the `out_of_contract` count per decision, and the `features` JSON of a few of those decisions.
  2. A schema or unit change upstream (amounts in another currency, days with the opposite sign).
- **Decides:** owner. **Actions:** none alone. If it comes with a feed problem, treat it as a possible feed loss
  (section 3).

### M2 · missing-rate change `[budget M2 missing_change]`

- **Measures:** this week's missing rate of each of the 158 inputs minus half A's, in rate units (0.01 = one
  point). Both directions.
- **v2 level:** a half-width per input from 0.0050 to 0.0395 around its centre. 92 inputs sit at the 0.5-point floor
  (D208).
- **Scenarios:**
  - S0: none.
  - S1 (a real population): 671 alerts on 40 inputs, every week.
  - S2 (young thin-file applicants): 256 on 20 inputs from week 5.
  - S3 (feed loss): 163 on 10 inputs from week 9 (9 bureau inputs every week).
  - S4: 6 single inputs in 4 weeks (a false-alert pattern, section 5).
- **First checks:**
  1. How many inputs, and from which block (prefix)? Several inputs of one block in the same direction means one
     cause.
  2. The size against the level: 1–8% over it is the S4 pattern; a feed loss in S3 was 6 times the largest level.
  3. Does it persist next week?
  4. For a bureau or earlier-loans block, the feed-loss checks of section 3.
- **Decides:** on-call engineer (watch, open an incident), owner (anything else). **Actions:** watch; confirm or rule
  out a feed loss; pause only on a confirmed total feed loss. A partial loss goes to the owner the same day, with the
  window and the decision ids (section 3, D255).

### M3 · PSI of the 20 alerted inputs `[budget M3 psi]`

- **Measures:** the population stability index of each of the 20 inputs with the largest mean |SHAP| on half A,
  against half A's bins (training-fold deciles, D180). The PSI has no unit; 0 means no change.
- **v2 level:** 0.0104 to 0.0174, depending on the input (in the levels table).
- **Scenarios:**
  - S0: 1 (week 26).
  - S1: 358 on 19 inputs, every week (CREDIT_TERM among them from week 1).
  - S2: 32 on 8 inputs.
  - S3: BUR_ACTIVE_DEBT_RATIO every week from week 9, at 0.17–0.20, caused by the feed loss. One more
    (AMT_GOODS_PRICE, week 13) would have fired anyway (`reports/incident_001.md`).
  - S4: none (v1 had 1).
- **First checks:**
  1. Which inputs, and whether they belong to one block or one product (contract type, goods price).
  2. Whether M2 alerts on the same inputs. If so, start from M2: missing values move PSI too.
  3. Whether M4 moves: input drift that does not move the score matters less.
- **Decides:** owner. **Actions:** watch and report. Drift alone is not a correctness failure; retraining is Phase 10.

### M3 · PSI of the other 138 inputs (reported) `[reported M3 psi]`

- **Measures:** as above, for the inputs outside the 20. It only ever warns (`kind == "reported"`, D203); levels
  0.0000 to 0.0212.
- **Scenarios:** used in S1 to see the enquiry inputs and the contract type shift (5 of 6 enquiry inputs warned in
  week 1).
- **Actions:** none. Read it with M3 when looking for a cause.

### M4 · PSI of PD `[budget M4 psi_pd]`

- **Measures:** the PSI of this week's PDs against half A's PD deciles.
- **v2 level:** 0.0161.
- **Scenarios:**
  - S1: one alert (week 10). The real population barely moves the score: week-1 PSI 0.012, so the predicted week-1
    alert did not come (a wrong prediction, D236).
  - S2: 5.
  - S3: week 9 only, and that week's own draw would have raised it anyway (`reports/incident_001.md`).
  - S4: none.
- **First checks:**
  1. Mean PD (next entry) and the decision mix (M5): does the score shift change decisions?
  2. Which inputs moved (M2, M3).
  3. One week or several?
- **Decides:** owner. **Actions:** watch; a persistent shift with M5 moving goes to the owner.

### M4 · mean-PD change `[budget M4 mean_pd_change]`

- **Measures:** this week's mean PD minus half A's 0.0786.
- **v2 level:** ±0.0070.
- **Scenarios:**
  - S2: 15 alerts (weeks 8–24), the campaign's riskier applicants.
  - S1: week 7.
  - S3: week 9, the week's own draw (mean PD 0.0863 even with full records).
- **First checks:** as M4 PSI. The sign tells which way: up means riskier applicants arrive, or risk-raising inputs
  are lost.
- **Decides:** owner. **Actions:** watch; report with M5.

### M5 · weekly change of the decision shares `[budget M5 share_change]`

- **Measures:** this week's approve, review and decline shares minus half A's (85.38%, 5.20%, 9.42%).
- **v2 level:** ±0.0275 (approve), ±0.0180 (review), ±0.0230 (decline).
- **Scenarios:**
  - S1: 9 alerts.
  - S2: 15.
  - S3: week 9 (twice, the week's draw) and week 21.
  - S0 and S4: none.
- **First checks:**
  1. The 4-week shares (the cap entry below).
  2. M4: the score.
  3. One week or a run of weeks? One week of 2,000 moves the decline share by about 0.66 points by chance (ADR 0014
     scoping).
- **Decides:** owner. **Actions:** watch; a run of weeks goes to the owner, with the cap.

### M5 · PSI of the top reason among declines `[budget M5 psi_top_reason]`

- **Measures:** whether declines are declined for different reasons than in half A (the leading reason group of
  each decline).
- **v2 level:** 0.2672.
- **Scenarios:** S1 once (week 12); nowhere else.
- **First checks:**
  1. Which reason group gained.
  2. Whether it matches an input block in M2 or M3.
- **Decides:** owner. **Actions:** watch.

### M5 · 4-week review share (capacity) `[budget M5 share]`

- **Measures:** the share of the last 4 weeks' applications routed to review, against the frozen policy's own null
  range (D184).
- **v2 level:** above 0.0625.
- **Scenarios:** never alerted. S3 was predicted to raise reviews; they fell instead (the bureau-led review route
  emptied: 59 affected files with full records, 1 as sent; `reports/incident_001.md`).
- **First checks:**
  1. Which route grew (`route_share`, 4 weeks: `band` or `missing_bureau_history`).
  2. The reviewers' queue.
- **Decides:** owner. **Actions:** none alone; review capacity is the owner's (D14, D124).

### M5 · 4-week decline share above the cap `[fixed M5 share decline 4]`

- **Measures:** the share of the last 4 weeks' applications declined.
- **Limit:** above 10.5%: D14's 10% cap, judged at the cap plus half a point (D124).
- **Scenarios:**
  - S0: weeks 16–18 (10.51–10.79%). Half B declines 9.93% against half A's 9.42%, so a stable book here runs near
    the cap.
  - S2: weeks 8–26.
  - S3: weeks 9–12 and 21–24, caused by the feed loss. With full records the 4-week share stays under 10.5%
    (10.49% at most in weeks 9–12).
- **First checks:**
  1. The weekly decline shares of the 4 weeks: one large week or a steady rise?
  2. M4 and M2: riskier applicants, or lost information?
  3. Compare with the previous quarter's level.
- **Decides:** owner. It is a business event, not a false alarm (D235), and not a correctness failure.
  **Actions:** none alone; the owner decides whether the cap or the policy changes.

### M6 · 13-week estimated approval ratio among repayers `[budget M6 estimated_ratio]`

- **Measures:** D182's estimated ratio: the lowest group's approval rate among likely repayers over the highest
  group's, each applicant weighted by 1 − PD, over 13 weeks. Shown by age band and by gender.
- **v2 level:** below 0.7437 (age), below 0.9427 (gender).
- **Scenarios:** no v2 budget alert anywhere (the record had 5 for S1's age ratio, weeks 18–22).
- **First checks:**
  1. The plain ratio beside it (`plain_ratio`): it moves with risk as well as treatment.
  2. The group rates (`estimated_rate`): which group fell?
  3. M7 by group: is that group's risk mis-estimated?
- **Decides:** owner. **Actions:** none alone. This is an estimate, not an observation (section 6).

### M6 · age-band floor `[fixed M6 estimated_ratio age_band 13]`

- **Measures:** the same 13-week estimated ratio as the budget entry above, by age band.
- **Limit:** the estimated age ratio below 0.75 (D98's fallback floor).
- **Scenarios:** S1, weeks 18–21 (0.745–0.750), on Kaggle's real shifted population: a real reading, the only one of
  its kind in Phase 9.
- **Note:** v2's age budget level (0.7437) sits below the floor, so the floor fires first.
- **First checks:** as the budget entry above.
- **Decides:** owner (D98 is the owner's floor). **Actions:** none alone; the owner decides between watching,
  investigating the group's calibration (M7), and a policy change.

### M6 · gender floor `[fixed M6 estimated_ratio gender 13]`

- **Measures:** the same 13-week estimated ratio, women against men.
- **Limit:** the estimated gender ratio below 0.8 (D73).
- **Scenarios:** never crossed (the ratio stays near 0.96).
- **First checks:** as above. **Decides:** owner. **Actions:** as the age floor.

### M7 · observed over expected defaults `[monthly M7 oe_lower]`

- **Measures:** among auto-approved files, defaults seen to date over Σ PD × the share visible on the assumed
  schedule (D178), at evaluations every 4 weeks, overall and by segment.
- **Rule:** the alert is on the lower 95% bound of O/E, with a v2 level per segment and evaluation (336 levels). It
  needs outcomes, so it runs only in replay until an outcome feed exists.
- **Scenarios:**
  - S0: 2 alerts (thin-file at evaluation 5, men at 13). The record had 9: v1 left out half A's own noise (D232).
  - S2 and S3: none (the record had 29 and 2).
  - S4: the Working segment from the week-13 evaluation, 4 weeks after the change. The whole book from week 21.
    Under the slow schedule, week 33.
- **First checks:**
  1. One segment or several? Several segments together with `all` means the book.
  2. The same segment at the next evaluation: real decay persists and grows (S4: lower bound 1.078 → 1.230 → 1.389).
  3. The segment's own calibration history (section 6).
  4. Whether the schedule assumption could explain it (the slow-schedule reading).
- **Decides:** owner. **Actions:** none alone. Retraining or a cutoff change is the owner's decision; a challenger is
  Phase 10.

### M8 · reviewers' catch rate: upper bound below break-even `[fixed M8 e_upper band 0]`

- **Measures:** ê, the reviewers' catch rate at the cutoff on the band route (D183, D193), with a 95% interval. It
  reads only cohorts past the 52-week outcome horizon (D233).
- **Limit:** the upper bound below 0.075, E3's break-even: reviews would not pay.
- **Scenarios:** no alert in any v2 reading (the record's one, e0-f0 at evaluation 5, read immature cohorts).
- **First checks:**
  1. The number of matured band files (`files` in `performance.parquet`). **Below 1,200 the reading is provisional**
     (D246; next section).
  2. ê's trend over the last evaluations.
  3. *c*, which comes from half A; production's *c* is unknown until a review holdout exists (D214).
- **Decides:** owner. **Actions:** none alone. Changing the review policy is the owner's decision.

### M8 · reviewers' false declines: lower bound above 10% `[fixed M8 f_lower band 0]`

- **Measures:** f̂, the share of reviewed repayers the reviewers decline, with its interval; matured cohorts only.
- **Limit:** the lower bound above 0.10 (D181).
- **Scenarios:** no alert. At *f* = 0.1, S0's variant read f̂ = 0.084 [0.050, 0.114].
- **First checks:** as the entry above. **Decides:** owner. **Actions:** none alone.

### M9 · realised against expected profit `[reported M9]`

- **Measures:** profit per 1,000 of principal on matured cohorts against what the policy expected at scoring.
  Reported only: it follows from M7 under fixed economics, so alerting on it would count one fault twice (D181).
- **Actions:** none; read it with M7.

## 5. Known false-alert patterns (D247)

*These patterns were identified after the scenarios ran (D256). They decide the order of the checks, never whether
an alert counts; no threshold comes from them.*

| Pattern | Evidence | More likely real when | Less likely real when |
| --- | --- | --- | --- |
| **A single M2 input just over its level** | S4 (stable inputs): 4 episodes in 26 weeks, each one input (POS_DPD_MAX, NAME_TYPE_SUITE, BUR_ACTIVE_END_MAX, CC_UTIL_MEAN) over its level by 1–8%. A stable run has 4 or more episodes 2.2% of the time (`docs/40`) | Several inputs of one block cross together; the crossing is several times the level; it persists the next week | One input; just over; gone next week |
| **An M7 segment alert from a sample's own miscalibration** | S0 (stable): 2 alerts under v2 (thin-file at 5, men at 13); 9 under v1. With 7% per evaluation over 20 evaluations, one stable run in four has at least one (`docs/40`) | The lower bound keeps rising at later evaluations; `all` or related segments follow; S4's pattern | A segment already known to be miscalibrated (men, under-25s, thin-file; section 6); a single evaluation; early evaluations, when few defaults are visible |
| **The decline cap on a population near it** | S0: weeks 16–18 at 10.51–10.79% on half B, which declines 9.93% against half A's 9.42%. On stable three-level series the cap is crossed in 0.49% of weeks | It stays above for more than 4 weeks; M4's mean PD rises with it; an input block changed (S3) | One large week inside the 4-week window (S3's week 9 was 12.4% with full records) |

None of these is ignored: each is written in the week's monitoring note, and the patterns decide only the order of
the checks. A fixed-limit crossing stays a business event (D235).

## 6. Reading rules

- **M8 below 1,200 matured band files is provisional (D246).** D193's production figure: about 1,200 reviewed band
  files give a 95% half-width of 0.15. With fewer, the percentile interval is unreliable. In S3, whose reviewers were
  set to *e* = 0.3, the first matured evaluation (week 53, 99 files) read 0.794 [0.491, 1.045], excluding the truth.
  By week 81 (2,362 files) it read 0.433 [0.302, 0.550]. A provisional reading is shown and never acted on alone,
  and never pages anyone (D371). At 2,000 applications a week the band receives about 87 files a week, so the first
  reading with 1,200 matured band files is **week 69**, in every Phase 9 run and in S5 (D366, D371).
- **M7 per segment is read against that segment's own calibration.** Some segments were miscalibrated from the start.
  Their O/E at maturity in half A against half B, among approved files (`docs/39`): under-25s 0.88 against 1.25,
  thin-file 0.93 against 1.09, men 1.10 against 1.18. The v2 null medians (`reports/monitoring_thresholds_v2.md`) are
  close to half A's: thin-file 0.93, men 1.10, under-25s 0.87. A segment alert means "worse than this segment
  usually is", and the levels already carry that; the history says how unusual.
- **On age, the floor fires before the budget.** The v2 age budget level is 0.7437, below the 0.75 floor, so a
  falling age ratio shows first as the fixed floor alert.
- **Fairness is estimated, not observed (D182).** Production never sees who would have repaid among the declined, so
  M6 weights each applicant by 1 − PD. On a 26-week scenario, the estimate minus the truth has a standard deviation of
  about 0.009, from a bootstrap over the S0 log's applicants (`reports/monitoring_S0_v2.md`, row 6 in context). On
  half B it read +0.006 to +0.016 in four scenarios; on half A, −0.001. One half against another: bias is not
  established (D244). A crossing within about 0.02 of a floor is inside the estimator's noise; say so in the note.
- **The weeks and the outcome schedule are assumptions.** Every number from the scenarios rests on simulated weeks
  and on D178's invented schedule. Under the slow schedule, M7 caught S4's segment at week 33 instead of 13.

## 7. Weekly routine

1. Run `make monitor` with `--config v2` on the week's log (section 2).
2. List the week's alerts and open episodes; group alert rows by cause (one block, one segment).
3. For each group, follow its entry's first checks in order; check section 5 before calling anything a false alert.
4. Correctness failure: section 3. Anything else: a note to the owner, with the evidence and the entry's allowed
   actions.
5. Keep the week's outputs and note with the log (D175: inputs kept until the outcome is known plus 3 months).
