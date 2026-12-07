# P01 Credit Default Risk — Manager review: step 5 results and the AWS go / no-go

*7 December 2026. Manager. Reviewed: commits `31beae1` (step 6 preparation) and `840be6e` (container checks), the
working tree, and the five reports `api_check_docker-{arm64,amd64}`, `load_docker-arm64-w{1,2,4}`. Go / no-go
conditions: `docs/27`. Runbook: `docs/28_aws_runbook.md`.*

## Verdict

**Conditional go.** The container is correct on both architectures and fast enough at 4 workers. Four small things
stand between this and AWS, all on the owner's side and none needing another review: commit the working tree (the
digest pin and the permission fix are not in git yet), push, see CI green, and note the image size. Then Part D.

## What the reports show

| | arm64 (native) | amd64 (emulated) |
|---|---|---|
| 2,000 answered, 0 errors | yes | yes |
| PD, largest difference from the Mac's recorded predictions | 1.7e-18 | 1.7e-18 |
| Decisions, reasons, audit-invariance, no-reason gate | all identical / pass | all identical / pass |
| Server p99, one client | 98 ms | 165 ms (emulation; not a target) |

The decision shares (85.05% approve, 9.40% decline, 5.55% review) equal the local check. **The same bundle gives the
same answers in the container, on both CPU architectures, as in Phase 7.** That was the point of step 5.

| Workers | 1 client p99 | 10 clients p99 | Throughput | Budget (≤ 250 ms; ≤ 1 s) |
|---|---|---|---|---|
| 1 | 100 ms | 1,260 ms | 12 /s | fail at 10 clients |
| 2 | 96 ms | 970 ms | 22 /s | pass, by 30 ms |
| 4 | 108 ms | 727 ms | 40 /s | **pass** |

Throughput scales with workers (12 → 22 → 40 a second), as D149 expected: one CatBoost thread per worker, about
80 ms of CPU per request. The latency at 10 clients is queueing, not slowness.

## D167 — the AWS instance has 4 vCPUs (amends D166's size)

D166 chose a `t4g.small`: 2 vCPUs, so 2 workers. On the Mac 2 workers passed by 30 ms, and a Graviton2 core is
slower than an Apple core, so on a `t4g.small` the 10-client budget would very likely fail, and the demo would
show a failure the design had already avoided. A `t4g.xlarge` has 4 vCPUs and runs the 4-worker setting that passed.
It costs eight times as much — about US$0.15 an hour instead of US$0.018 — so the two-hour session goes from a few
cents to well under a dollar. The rest of D166 stands (no inbound port, tunnel, private ECR, 7-day logs, budget
alarm, same-day teardown). `deploy/aws/config.sh` now defaults to `t4g.xlarge` with 4 workers;
`INSTANCE_TYPE=t4g.small WORKERS=2 deploy/aws/up.sh` gives the original.

Judge AWS latency on the **server** p99 in `reports/load_aws-graviton.md`; the client times include the tunnel to
Canada. If the server p99 at 10 clients is over 1 s, record it as a finding; do not resize and rerun in the session.

## The go / no-go conditions

| # | Condition | Status |
|---|---|---|
| 1 | arm64 container check | **met** (`api_check_docker-arm64`) |
| 2 | amd64 container check | **met** (`api_check_docker-amd64`) |
| 3 | 4 workers within budget, no errors | **met** (`load_docker-arm64-w4`) |
| 4 | image under 1 GB | **to note:** `docker image ls credit-risk-service` |
| 5 | CI green, `image` job included | **to see** after the push below |
| 6 | base image pinned by digest | **in the working tree, not committed** (`HEAD` still says `FROM python:3.10-slim`) |
| 7 | JSON-line log; no inbound rule | **met**: tests, and on the Mac (13:59) the container wrote `{"type":"decision",…}` between Uvicorn's access lines; the image's env has `CREDIT_RISK_JSON_LOG=1` |
| 8 | teardown written, dry run first; budget alarm | **met** in code; the dry run is Part D's first command |
| 9 | region, cap, date | **owner:** `ca-central-1`, US$5 and today unless you say otherwise |

## Findings

1. **The committed reports were made from an uncommitted Dockerfile.** The digest pin and the `chmod` fix are only in
   the working tree. Nothing is wrong with the results, but git must hold what produced them. Commit now (below).
2. **`deploy/aws/up.sh` is `100644` in git** (`31beae1`); the working tree has it executable. The same commit fixes it.
3. **Good:** the permission failure was found by the first real run, fixed in the Dockerfile rather than on one Mac,
   and tested; the smoke script now explains a refused connection.

## Instructions

1. Commit and push:

```
git add Dockerfile deploy scripts/smoke_service.py tests docs
git commit -m "Phase 8 step 5 review: pin and permission fix committed; D167 (t4g.xlarge, 4 workers on AWS)"
git ls-files -s deploy/aws
git push
```

   `git ls-files` must show `100755` for `up.sh`, `down.sh` and `tunnel.sh`.

2. Conditions 4 and 7:

```
docker image ls credit-risk-service
docker logs crs 2>/dev/null | grep -m1 '"type":"decision"' | cut -c1-200
docker rm -f crs
```

   The size must be under 1 GB; the command must print a line starting `{"type":"decision"`.

3. Wait for CI to be green on the pushed commit.
4. Then `docs/28_aws_runbook.md` Part A (if not done), Part D and Part E, in one sitting.
