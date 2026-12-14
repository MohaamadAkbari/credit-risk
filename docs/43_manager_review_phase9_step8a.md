# P01 Credit Default Risk — Manager review of Phase 9 step 8a, and the go-ahead for 8b (11 December 2026)

*Reviewer: Claude as manager, on the owner's instruction ("review the work on 8b"). Reviewed: the engineer's step 8a
(`docs/35`, step 8a; `monitor/container.py`; `scripts/phase9_container_run.sh`; `scripts/phase9_owner_checks.sh`;
`docs/42`; the runbook and incident changes; decision log section AE, D258–D262), against my brief in `docs/41`.
Uncommitted at review time, on top of `0534bfb`.*

## Where 8b stands

**Step 8b has not run.** I checked:

- There is no `data/models/phase9/container/` and no `reports/monitoring_container.*`.
- `git status` shows step 8a still uncommitted.

So there are no 8b results to review yet. This review accepts 8a and settles everything 8b depends on, so the
owner can run it in one sitting. The 8b review (`docs/44`) follows when the owner sends back the items listed at the
end of `docs/42`.

## Verdict on 8a

**Step 8a is accepted (D263).** Every "done when" of `docs/41` is met:

- D255 and D256 are in the runbook and the incident, and a test holds section 3 to D255.
- The comparison tool, the run script, the owner checks and the checklist exist.
- The dry run through an HTTP service matched the in-process run on every comparison.
- A planted difference failed.
- Nothing that decides changed, and the record logs are untouched (checked below).

D258–D262 are accepted. D260 and D262 are amended by D264 and D265, and D266 relabels D258.

## What I checked myself

1. **The record logs are unchanged.**
   - The five step 6 SQLite files still carry their 10 December times.
   - Their WAL files are empty (0 bytes).
   - Decisions and reviews count as before: 52,000 each, with reviews 2,580 / 0 / 2,673 / 2,627 / 2,564.

   The WAL and `-shm` times moved on 11 December because `monitor/log.py` opens SQLite read-write (a WAL reader needs
   the `-shm` file). Nothing reached the database files, but "never written" should be provable, not inferred. D267
   adds checksums before and after 8b. The baseline, taken today on the Mac's files:

   | File | SHA-256 |
   | --- | --- |
   | `S0/decisions.sqlite` | `63e370b3058e8c6cd243e37256596980299fc8988bd991aec239f00ecd13bb99` |
   | `S1/decisions.sqlite` | `553b5bd7964f129ba3fdc66d8ff49171a237e82d21f68dcb144d57a6f031c572` |
   | `S2/decisions.sqlite` | `cc4374d7f66841b369fdf54bac32690357b08d122549f8cf5adf619d77e6fe1a` |
   | `S3/decisions.sqlite` | `31c59dcefb9858dcbcd0c588e295f00190e4b762deeed158ca67ad5dbd74a9b8` |
   | `S4/decisions.sqlite` | `4948e0bf6a3be58dd404159431c16b1e0265be25767885c5abef2accf31d578f` |
   | `S0/decisions.jsonl` | `6c761915ba6e9970eb7c256e26701fd3775461ff0b61e1c8398a3ba0d1e90cf1` |
   | `S1/decisions.jsonl` | `1d1190ed05b80cf5b298ef745ac888f22a1e45813d5eae38a001ecfe9e45dc97` |
   | `S2/decisions.jsonl` | `3da2b0148306e61ccd4c706d4b35c60d0be0bd335a1ab0f2892e1c7a619d7fc0` |
   | `S3/decisions.jsonl` | `4c0f3230dad0c1fe5c88d61eb85da8b3fa0f89d1bcb18f7404a1ff9889ab7a57` |
   | `S4/decisions.jsonl` | `b27d0008e004fb84a62b16c15dda594a468d4959e5b956f8d6e15168b6cf3425` |

2. **The image will write both log forms.** The Dockerfile sets `CREDIT_RISK_JSON_LOG=1`,
   `CREDIT_RISK_SETTINGS=/app/configs/serving.yaml` and `CREDIT_RISK_WORKERS=2` in its environment.
   - `docker/serving.yaml` puts the SQLite log at `/data/decisions.sqlite`.
   - The script's command is the image's CMD with only `>> /data/decisions.jsonl` added (D259).

   So the docker path needs nothing the dry run's local path set by hand.
3. **The digest check can pass without a rebuild.** Phase 8 pushed from a `t4g.xlarge` (Graviton, arm64), the same
   architecture as a native `make image` on an Apple Silicon Mac. A push records its digest in the local image's
   `RepoDigests`, so D262's check is sound if the Phase 8 image is still on the Mac.
4. **The disk and time estimates hold.**
   - A step 6 scenario folder is about 430 MB: 330 MB of SQLite plus 114 MB of JSON lines.
   - Five scenarios come to about 2.2 GB plus monitor outputs, against 62 GB free.
5. **Tests and lint.**
   - `tests/test_monitor_replay.py` and `tests/test_runbook.py` pass: 29 tests, and 4 after my runbook edit.
   - Ruff is clean on the new files, and both scripts pass `bash -n`.
   - The full suite and the lock-file test are the owner's, in `phase9_owner_checks.sh`.
6. **Gaps in the comparison.** `compare_answers` gates on:
   - decisions, routes and reasons;
   - PD within 1e-12;
   - reviews;
   - completeness and the model version.

   The logged inputs and contributions are reported but not gated (D260). PD and the drift monitors catch most input
   differences, but not a logged input the model and monitors don't use. D264 settles before the run how they will be
   read.
7. **The 95% total-loss rule** (D258) is the runbook's own number, set after the scenarios like the patterns D256
   labels. The runbook didn't say so; I added the label (D266) and `tests/test_runbook.py` still passes.

## Decisions

| ID | Decision | Why |
| --- | --- | --- |
| D263 | **Step 8a accepted.** D258, D259, D261 accepted as written; D260 with D264; D262 with D265 | The brief is met, the dry run matched on everything, and a planted difference failed |
| D264 | **Inputs and contributions in 8b (amends D260), decided before the run:** a scenario's run is accepted only if `inputs_rows_differ` is 0 or `inputs_max_abs_diff` ≤ 1e-12, and `contributions_max_abs_diff` ≤ 1e-9. Otherwise the run is a finding, and 8b is not accepted until it is explained. It is not rerun, and the threshold is not moved | The container must build the same inputs as in-process: that is the question 8b asks. The tolerances are Phase 8's PD tolerance and the monitors' float tolerance (D260). They go into the 8b review, not the code, so the code the runs are locked to does not change |
| D265 | **If the Phase 8 image is gone (amends D262):** build it with `make image` and run 8b on the rebuilt image. Row 8 then reads *fail* on the digest line, with the new digest recorded; it is never relabelled. The comparison with step 6 stands as evidence about the rebuilt image | A rebuilt image is a different artifact. Stopping to ask would only delay a result whose reading is already fixed |
| D266 | **D258's 95% labelled as set after the scenarios** (D256), in the runbook | Same rule as the other post-scenario numbers |
| D267 | **The record logs are hashed before and after 8b**, against the table above. Any difference stops 8b and is reported. The logs are not restored and the scenarios are not rerun | "Never written" proved, not inferred (D257) |
| D268 | **S0 first, alone, under `caffeinate -i`;** then S1–S4 in one loop | S0 checks the container path end to end and gives the real time per scenario. `caffeinate` keeps the Mac awake (resuming works, but a sleep mid-request costs a torn-row check) |

**Open item for step 9 (closing):** open the step 6 logs read-only (SQLite `immutable=1`, since they are never
written again) in `monitor/log.py` and `monitor/reference.py`. It is not done before 8b because the runs are locked to
the reviewed code (D228).

## Instructions for the owner: step 8b

Follow `docs/42` with these additions.

**1. Commit 8a and this review in one commit** (they share the runbook and the decision log), then lock the runs to
HEAD:

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
git add src/credit_risk/monitor/{__init__,container}.py scripts/phase9_container_run.sh scripts/phase9_owner_checks.sh \
  Makefile tests/test_monitor_replay.py tests/test_runbook.py docs/runbook.md docs/incident_001.md \
  docs/42_phase9_step8_owner.md docs/35_phase9_progress.md docs/decision_log.md \
  docs/43_manager_review_phase9_step8a.md docs/decisions/0014-phase9-plan.md
git commit -m "Phase 9 step 8a and its review: container comparison, run script, owner checklist (D258-D262); accepted (D263); inputs gate, rebuilt-image reading, record checksums (D264-D268)"
git push
export COMMIT=$(git rev-parse HEAD)
git status --short          # must show nothing under src/credit_risk/monitor, configs or tests
```

**2. Environment, image and key** (`docs/42`, "Before you start", items 2–4):

```bash
source .venv-lock/bin/activate
docker image inspect credit-risk-service:aa8cfa983572 --format '{{.Id}} {{json .RepoDigests}}'
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
```

If the digest list doesn't contain `9516e7a99a36…`, or the image is missing, build it with `make image` and carry on
(D265).

**3. Checksums before** (D267):

```bash
(cd data/models/phase9 && shasum -a 256 S?/decisions.sqlite S?/decisions.jsonl) > /tmp/p9_record_before.txt
cat /tmp/p9_record_before.txt
```

The hashes must equal the table in this review. If any differs, stop and send the file.

**4. S0 alone, then the rest** (D268):

```bash
caffeinate -i scripts/phase9_container_run.sh S0
caffeinate -i sh -c 'for S in S1 S2 S3 S4; do scripts/phase9_container_run.sh $S || exit 1; done'
```

S0 should end with `S0: pass; answers True, forms True, monitors True, p99 … ms`. Note how long it took. If it fails,
stop and send `data/models/phase9/container/S0/check.json`. A torn row or a stopped run follows `docs/42`.

**5. Checksums after:**

```bash
(cd data/models/phase9 && shasum -a 256 S?/decisions.sqlite S?/decisions.jsonl) | diff /tmp/p9_record_before.txt - && echo "record unchanged"
```

**6. The officer screenshot, the owner checks and the report**, exactly as `docs/42`. The screenshot comes first so
`owner_checks.json` records it:

```bash
python -m credit_risk.monitor.container officer          # expect 102590
# ... the separate crs-p9-officer container and make officer, as in docs/42; save docs/img/officer_phase9.png
scripts/phase9_owner_checks.sh
make monitor-container-check
```

**7. Send back:**

- the last two lines of each scenario's run, and S0's elapsed time;
- the output of step 5;
- `reports/monitoring_container.md`;
- `data/models/phase9/container/owner_checks.json`;
- the screenshot;
- `git status --short`.

Don't commit the 8b report yet. It goes in with the 8b review, together with the `check_reports.py` line (`docs/42`,
last paragraph). I'll check it against D264 first.

## What the 8b review will judge

- **Pass (D263, D264):** for each scenario, `check.json` passes; inputs and contributions are within D264; and latency
  is within 2,000 ms in every week and over the run.
- **D187 row 8:** the digest (D265), `make test` and serving parity.
- **The record:** unchanged (D267).
- **Reading the result:** the latency figure is without load. The 10-client figure stays Phase 8's (727 ms). D187's record (1 of 11) and the second reading (2 of 11) are not reread because of 8b; 8b only settles row 8
  and the container part of row 1.
