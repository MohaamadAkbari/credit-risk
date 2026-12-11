# P01 Credit Default Risk — Manager review of Phase 9 step 7 (11 December 2026)

*Reviewer: Claude as manager, on the owner's instruction. Reviewed: the engineer's step 7 (`docs/35`, step 7;
`docs/runbook.md`; `docs/incident_001.md`; `reports/incident_001.md`; `monitor/incident.py`; the model card's
monitoring section; decision log section AD, D249–D253), against my brief in `docs/40`. Uncommitted at review time,
on top of `d678672`.*

## Verdict

**Step 7 is accepted (D254).** Every "done when" of `docs/40` is met:

- The runbook covers all 19 alert sources of thresholds v2, and a test holds it to the config.
- The incident is told from detection to action items, and its numbers rebuild from stored data in `check-reports`.
- The model card has its monitoring section.
- The configs, the committed rules and everything that decides are unchanged.

D249, D250, D252 and D253 are accepted. D251 is settled by D255 below: D195 was my decision on the owner's delegation,
so its amendment is mine too, and the owner may overrule it.

The work is good. The incident goes further than the brief asked: rebuilding S3 with the full-record decisions shows
which alerts the lost feed caused and which the week's own draw raised. That corrects my brief (D252), and I accept the
correction.

## What I checked myself

1. **The incident's count against the raw log.** In S3's log, weeks 9–26 have 14,372 decisions with no bureau record.
   The incident says 10,800 applications lost their records, 1,509 of which were thin-file anyway. The weeks before the
   loss run at a 14.27% thin share, which predicts about 5,137 + 9,291 = 14,428. The two agree within sampling noise.
2. **Reproducibility.** `check-reports incident_001` reproduces on the VM, and `tests/test_runbook.py` passes (3 tests).
3. **The attribution method.** The baseline decisions come from stored logs of the same bundle (S0, S2, S4, and S3's
   unaffected rows). None of those scenarios changes an applicant's records: S2 changes who is drawn, S4 only outcomes.
   Determinism is checked: one decision and one PD per applicant, with a largest PD difference of 0. Before being
   compared, the rebuilt as-sent statistics must equal the stored ones. The method is sound.
4. **The runbook against what exists.** The commands match `run.py` (`--config v2`, `--mode live`), and the
   correctness checks name real endpoints (`/version`) and targets (`make register ARGS=--check`). The two gaps it states
   are real: the service has no pause switch, and live use has no outcome feed.

## Findings

1. **D195's feed-loss pause was decided on a rationale the incident disproves.** D195 says pausing "decides nobody
   wrongly". True, but it also lends to nobody. The book contributes about 78 per 1,000 of principal. The S3 loss cost
   0.56 per 1,000 on the affected applications at the model's own PD, about 0.17 across the book. A week's pause
   therefore costs roughly 450 times what a week of the partial loss costs.

   Continuing has a cost the money does not show: 595 of 9,291 affected applicants were decided on incomplete
   information, 222 of them newly declined, 168 of those repayers. The remedy is not a pause; it is re-deciding those
   applicants once the feed is back (D255).
2. **The most important monitor cannot run in production yet.** M7, which caught S4's decay, needs repayment outcomes;
   live use has no outcome feed (D253). Until one exists, production monitoring covers inputs, scores, decisions and
   fairness estimates, not model performance. **This limitation leads the Phase 9 report**, beside the record (D245).
3. **The runbook's "at least 3 inputs of one block" is a reading rule chosen after seeing S3 (9 inputs) and S4 (single
   inputs).** It is reasonable, and it is guidance, not a threshold. It must say it was set after the scenarios (D256).
4. **Feed-loss confirmation depends on an upstream count that does not exist** (incident action item 2). Until it
   does, the runbook can never confirm a feed loss: the on-call engineer can only escalate. That is acceptable under
   D255, because confirmation no longer triggers a pause.
5. **Minor:** the decision log's project copy is still stale (tool size limit); the repository copy is the master.

## Decisions

| ID | Decision | Status |
| --- | --- | --- |
| D254 | **Step 7 accepted.** D249, D250, D252 and D253 accepted | Accepted (manager, 11 Dec) |
| D255 | **D195 amended (manager, on the owner's delegation, as D195 was): a partial feed loss is never a reason to pause.** The on-call engineer tells the owner the same day, with the affected window and the decision ids logged with no bureau record in it. When the feed is back, the owner decides whether the declines and reviews among them are re-decided with full records (a Phase 10 capability; until then, by hand from the log). A pause on a feed loss stays only for a **total** loss: the no-bureau-record share near 100% for a whole day, when the system runs outside anything validated. Reasonless decisions and a version mismatch still pause. Replaces D251. The owner may overrule | Accepted (manager, 11 Dec) |
| D256 | The runbook labels its block rule ("at least 3 inputs of one block") and its false-alert patterns as **set after the scenarios**: guidance for the order of checks, never a threshold | Accepted (manager, 11 Dec) |
| D257 | **Step 8 in two parts.** 8a (engineer, on the VM): a container-comparison tool, the owner's run script and checklist, a dry run. 8b (owner, on the Mac): S0–S4 through the container, the officer-page screenshot, row 8's checks. The container's logs go to `data/models/phase9/container/<S>/`; the step 6 logs are never touched | Accepted (manager, 11 Dec) |

## Instructions to the owner

1. Commit step 7 and this review:

```bash
git add src/credit_risk/monitor/{__init__,incident}.py scripts/check_reports.py \
  tests/test_runbook.py tests/test_monitor_expected.py tests/test_monitor_replay.py \
  reports/incident_001.{md,json} docs/runbook.md docs/incident_001.md docs/model_card.md \
  docs/35_phase9_progress.md docs/decision_log.md
git commit -m "Phase 9 step 7: runbook against v2, incident 001 (S3) from stored data, model card monitoring section (D249-D253)"
git add docs/41_manager_review_phase9_step7.md docs/decisions/0014-phase9-plan.md
git commit -m "Phase 9 step 7 review: accepted (D254); feed-loss pause amended (D255); step 8 in two parts (D257)"
git push
```

2. On the Mac: `make test`, then `make check-reports ARGS="incident_001"`. The incident report reads four logs, peaks
   at about 2 GB, and takes about 15 s.
3. If you disagree with D255 (no pause on a partial feed loss), say so before step 8a. Otherwise it stands.
4. Give the engineer the step 8a prompt below.

## Step 8a prompt (for the engineer)

```text
Be the MLE. Do step 8a of ADR 0014 (docs/41, D257): prepare the owner's container run. Then stop for the manager's
review. Do not run step 8b; that is the owner's, on the Mac.

MANAGER DECISIONS ALREADY TAKEN
- docs/41: step 7 accepted (D254); D249, D250, D252, D253 accepted; D251 replaced by D255; D256; D257. Record them in
  docs/decision_log.md (section AE) as "Accepted (manager, 11 Dec)".
- Apply D255 and D256 to docs/runbook.md: section 3 (a partial feed loss never pauses; the same-day message to the
  owner with the window and decision ids; re-decision when the feed is back; a total loss still pauses, with its
  definition) and the "set after the scenarios" labels. Update docs/incident_001.md's runbook table and action item 4
  to match. tests/test_runbook.py must still pass; add a check that section 3 states D255.

HARD RULES
- Nothing that decides changes (D132): src/credit_risk/serve, configs/phase7.yaml, the bundle, the Dockerfile.
- No threshold, rule or scenario changes; v1, v2, expected.py and every existing report unchanged.
- The step 6 logs under data/models/phase9/S0..S4 are never written. Container runs go to
  data/models/phase9/container/<scenario>/.
- Never stash, reset, check out or clean in the owner's working tree (D204).
- VM: ~/venv9, PYTHONPATH=src, 180 s per call; one log-wide job at a time (D230).
- Do not commit or push. Give the owner the commands.

TASKS
1. A comparison module, credit_risk.monitor.container (make monitor-container-check), that takes the container runs
   and the step 6 runs and writes reports/monitoring_container.md/.json:
   a. per scenario: the request plans identical; every (request_id, applicant_id) of step 6 present once in the
      container log and nothing else; model_version the served one; decision, route and reason groups identical;
      the largest PD difference (expected at the D110 level, about 1e-16; say what tolerance you judge by and why);
      reviews (e0.3-f0) identical by (request_id, applicant_id);
   b. both log forms of each container run identical (the existing reader, D179) and no torn request or review
      (D229);
   c. M1 latency on the container: p99 of one-applicant requests per week and over the run, against D16's 2,000 ms
      (D173); this is the part of D187 #1 that D194 left for the container; report it beside rows 1 and 8;
   d. the monitors under v2 on each container log, compared with the step 6 v2 outputs: identical statistics and
      alerts except M1 latency (list any other difference);
   e. D187 row 8's remaining parts, as the owner reports them (the image digest, make test, serving parity): read from
      a small owner-filled file (data/models/phase9/container/owner_checks.json); open until it exists.
   It must rebuild from stored files in seconds once the runs exist; add it to check-reports only after 8b (say how).
2. scripts/phase9_container_run.sh <scenario>: start the served image with the scenario's container folder mounted as
   /data (the service writes its log there; the harness reads it, step 5 finding 4), wait for /health, check /version
   is the registry's production bundle, run `make monitor-replay SCENARIO=<S> ARGS="--url ... --out
   data/models/phase9/container/<S> --require-commit <8a commit> --time-budget ..."` until complete (resumable), then
   the review phase (e0.3-f0; S1 has none), then stop the container. Find how Phase 8 recorded the image digest
   9516e7a99a36 and the image tag, and use the existing image (no rebuild); if the image is missing, say what to run
   and that the digest will then be compared, not assumed.
3. docs/42_phase9_step8_owner.md: the owner's checklist for 8b: prerequisites (Docker running, the image present, the
   API key, disk: about 2.5 GB, time: your estimate per scenario from step 5's HTTP throughput), the five runs, the
   review phase, make monitor-container-check, make test, the serving-parity check, the image digest, the officer-page
   screenshot (make officer against the running container, a reviewed S0 decision, saved as
   docs/img/officer_phase9.png), what to send back, and what to do if a run stops (resume) or a comparison fails (stop
   and report; never delete step 6 logs).
4. Dry run on the VM: the script's replay and the comparison against a local `python -m credit_risk.serve.api` (no
   Docker on the VM) on the smoke-http scenario, compared with an in-process smoke-http run; show the comparison
   passes, and fails on a planted difference (a test).
5. Tests for the comparison (identical runs pass; a changed decision, a missing request, a PD difference above the
   tolerance, a torn review each fail); lint; make test; check-reports for every existing report.
6. Docs: docs/35 step 8a section; decision log section AE (from D258) and open item 49. Save the runbook, the incident,
   docs/35 and docs/42 to the project.

DONE WHEN
- the runbook and incident carry D255 and D256 (test);
- the comparison module, the run script and the owner's checklist exist, and the dry run passes and catches a planted
  difference;
- make test and make lint are green; check-reports reproduces everything; nothing that decides and no step 6 log
  changed.
Then stop for the manager's review.
```
