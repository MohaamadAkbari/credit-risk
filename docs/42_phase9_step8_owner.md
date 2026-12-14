# P01 Credit Default Risk — Phase 9 step 8b: the owner's checklist (the container run on the Mac)

*Written in step 8a (ADR 0014, D257). Step 8b is yours: the five scenarios of step 6 go through the served image on the
Mac, and their answers are compared with step 6's in-process runs. Nothing that decides changes, and the step 6 logs
in `data/models/phase9/S0` … `S4` are only read; the container's logs go to `data/models/phase9/container/<S>/`. The
weeks are simulated (C1).*

## What 8b proves

| Check | Pass when | Where it is judged |
| --- | --- | --- |
| Same answers as step 6 | Same request plans; every request once and nothing else; the served model version; decisions, routes and reasons identical; PD within 1e-12 (Phase 8's tolerance); reviews identical | `monitor/container.py`, per scenario (`check.json`) |
| The container's log is sound | Its SQLite and JSON lines read identically (D179); no torn request or review (D229) | the same |
| Monitors unchanged | Thresholds v2 on the container log give step 6's statistics, alerts and performance, except M1's latency rows | the same |
| Latency (D187 #1's container part, D194) | p99 of one-applicant requests at most 2,000 ms, each week and over the run (D16, D173) | the same |
| D187 #8 | The image digest is still `9516e7a99a36`; `make test` green; serving parity reproduces | `scripts/phase9_owner_checks.sh` |
| The officer page | A screenshot of a reviewed S0 applicant scored through the image | `docs/img/officer_phase9.png` |

## Before you start

1. **Commit step 8a** (the commands are in the engineer's handover). Then record its hash; every run is locked to it:
   ```bash
   export COMMIT=$(git rev-parse HEAD)
   ```
   The runs refuse to start if HEAD moves or anything under `src/credit_risk/monitor`, `configs` or `tests` changes
   (D228).
2. **The reference environment:** `source .venv-lock/bin/activate`, from the repository root.
3. **Docker Desktop running**, and the image present, **not rebuilt**:
   ```bash
   docker image inspect credit-risk-service:aa8cfa983572 --format '{{.Id}} {{json .RepoDigests}}'
   ```
   Phase 8 pushed this image to ECR as `credit-risk-service@sha256:9516e7a99a36…` (`reports/aws_session.md`), so its
   repository digests should include that value. If the image is missing, run `make image` (D141). Its digest will
   then be compared and reported, not assumed: a rebuild is not byte-for-byte identical.
4. **An API key** for the session:
   ```bash
   export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
   ```
5. **Disk:** about 2.5 GB (52,000 decisions per scenario at about 8.5 KB each, both forms). **Port** 8000 free (or set
   `PORT=`).
6. **Time:** about 15–20 minutes a scenario, so about 1.5 hours for the five; run them one after another. The estimate
   comes from step 5: about 25 s a simulated week in-process, of which the 100 one-applicant requests take about 10 s,
   plus HTTP and Docker overhead. The VM's dry run through a local HTTP service did 200 applicants in 4 s.

## The five runs

```bash
for S in S0 S1 S2 S3 S4; do scripts/phase9_container_run.sh $S || break; done
```

For each scenario the script does the following:

1. Starts `crs-p9-<S>` from the image with `data/models/phase9/container/<S>` as `/data`.
2. Checks `/version`.
3. Scores the 26 weeks through it, then posts the reviews (S1 has none).
4. Stops the container.
5. Runs the monitors under v2 on the container's log and compares everything with step 6.

The last line for each scenario reads `<S>: pass; answers True, forms True, monitors True, p99 … ms`, then
`<S>: done`.

- **If a run stops** (Ctrl-C, sleep, Docker restart): run the same command again. Scoring resumes by request; finished
  stages are skipped.
- **If the script says a request or review is torn** (the log's two forms differ): stop. Move
  `data/models/phase9/container/<S>` aside (do not delete it) and run that scenario again from scratch (D218, D229).
- **If a comparison fails** (`FAIL`, exit 1): stop and send `data/models/phase9/container/<S>/check.json`. **Never
  delete or move anything under `data/models/phase9/S0` … `S4`**: they are the record.

## The officer-page screenshot

Use a **separate** container, so the page's own scoring and review never enter a scenario's log:

```bash
ID=$(python -m credit_risk.monitor.container officer)       # an applicant reviewed in S0 that the page offers (102590 on the VM)
docker run -d --name crs-p9-officer -p 127.0.0.1:8001:8000 -e CREDIT_RISK_API_KEY -v crs-p9-officer:/data credit-risk-service:aa8cfa983572
CREDIT_RISK_URL=http://127.0.0.1:8001 make officer          # needs .venv-officer (make officer-env)
```

In the page:

1. Pick applicant `$ID` from "Validation sample" and press **Score**. The decision should be **review**, as in S0.
2. Record a reviewer outcome.
3. Take a screenshot showing the decision, its reasons or risk factors, and the review result.
4. Save it as `docs/img/officer_phase9.png`.

Then remove the container and its volume:

```bash
docker rm -f crs-p9-officer && docker volume rm crs-p9-officer
```

## D187 #8 and the report

```bash
scripts/phase9_owner_checks.sh        # make test, check-reports serving_parity, the image's id and digests, the screenshot
make monitor-container-check          # -> reports/monitoring_container.md and .json
```

`phase9_owner_checks.sh` writes `data/models/phase9/container/owner_checks.json`. Run it after the screenshot, so the
file records it. The serving-parity check rebuilds the Phase 8 release gate and takes a while; it needs the bundle
(`make bundle`, as in Phase 8).

## What to send back

1. The last lines of each scenario's run.
2. `reports/monitoring_container.md`.
3. `data/models/phase9/container/owner_checks.json`.
4. `docs/img/officer_phase9.png`.
5. `git status --short`.

Then commit:

```bash
git add reports/monitoring_container.md reports/monitoring_container.json docs/img/officer_phase9.png
git commit -m "Phase 9 step 8b: S0-S4 through the container, compared with step 6; D187 row 8 checks; officer screenshot"
git push
```

The container logs stay in `data/models/phase9/container/` (outside git, like step 6's, D224). After 8b, the report
joins `make check-reports`: one line in `scripts/check_reports.py`,
`"monitoring_container": ["credit_risk.monitor.container", "report"]`. That goes in the manager's step 8 review commit,
because before 8b there is nothing to rebuild.
