# P01 Credit Default Risk — Manager's review of Phase 8 step 5 (before the builds), and the road to AWS

*7 December 2026. Review of the uncommitted step 5 on `feature/phase8-deploy` (after `3df6912`): `Dockerfile`,
`.dockerignore`, `docker/serving.yaml`, `requirements-serve.txt`, `credit_risk.serve.{load,register,records,bundle}`,
`scripts/{smoke_service,synthetic_bundle}.py`, the CI job `image`, `tests/test_container.py`, D160–D162 and the runbook
in `docs/24`. Step 4 checked: `reports/registry.md`, version 1, every file identical. Nothing has been built with
Docker yet; the builds and measurements are the owner's, on the Mac.*

## Verdict

**Step 4 is accepted. Step 5's code is accepted, with two fixes I made and three amendments.** The owner can build
now with the runbook in `docs/24_phase8_progress.md`, step 5, "Needed now".

The engineer did more than ask for a Dockerfile. The image's Python environment, file layout and start command were
rehearsed without Docker; the image is built from the registry, not from a local copy; CI builds it without the
model. Finding the leakage table read twice per request (D161) was a good catch: it was a way to change the served
features without changing the bundle.

## What I checked

| Check | Result |
| --- | --- |
| Step 4: `reports/registry.md` | Version 1, alias `production`, six files identical, exported from the clean `5b3ed79`, lineage and D131 result in the tags |
| Every `COPY` source exists and is let through `.dockerignore`; no key in the image; non-root | Yes (`tests/test_container.py`) |
| `requirements-serve.txt` against the lock | 24 pins, all equal; no training library |
| The rehearsal numbers in `docs/24` | Match the reports the engineer left in the VM's scratch folder |
| `make -n image image-amd64 serve-load` | The commands the owner will run are the ones documented |
| CI workflow | Parses; `image` runs after `test` |

## Findings

| # | Finding | Severity | Action |
| --- | --- | --- | --- |
| 1 | **The base image is three years stale.** `python:3.10.12-slim` was last rebuilt in August 2023. `python:3.10-slim` was rebuilt in October 2026 and has arm64 and amd64 variants. The patch version of Python does not change NumPy's or CatBoost's wheels, and the 2,000-applicant check through the container would show any change | Medium | **D163; fixed** (Dockerfile) |
| 2 | **The load report understates throughput** by about 4%. It counted only the measured calls, but timed the warm-up as well | Low | **Fixed** (`load.py`: every call answered over the wall time) |
| 3 | **Python 3.10 itself reached the end of its support in October 2026.** Nothing breaks, but it will receive no more security fixes. Moving serving to a newer Python is a Phase 10 item: the parity gate makes it safe to test | Low | Phase 10 register |
| 4 | **On AWS, the decision log would live and die with the task.** Fargate's disk is ephemeral; SQLite does not work safely on a network file system; and two tasks would each have their own log, so a `/review` for a decision made by the other task would get 404 | **High for step 6** | D164, D165 |
| 5 | **Plain HTTP.** The API key would cross the internet in clear text without TLS | **High for step 6** | D165: HTTPS only at the load balancer |
| 6 | **The pip install has no hashes.** A compromised package index could change the image | Low | Phase 10 register (`--require-hashes`) |

## Amendments (manager; amend ADR 0013)

### D163 — The base image is `python:3.10-slim`, pinned by digest after the first build

- **Why:** it is patched (rebuilt October 2026), not frozen in 2023, and has both architectures.
- **Pin it:** the owner's first build prints the digest; the engineer pins `FROM python:3.10-slim@sha256:…` in the
  next commit, so every later build uses the same base.
- **What protects the change:** the 2,000-applicant check through the container (D135) and the parity gate.

### D164 — One task on AWS

The service runs as **exactly one** Fargate task, with as many workers inside it as the task has vCPUs. `/review`
looks up decisions in the task's own SQLite file, which would not see another task's decisions. More than one task
needs a shared store: that is Phase 9 or 10, not this demonstration.

### D165 — On AWS, the log of record is CloudWatch Logs, and every call is over HTTPS

- **The log:** the service writes every decision record and every review outcome as one JSON line to its standard
  output. On AWS those lines go to CloudWatch Logs. That is the log of record: it outlives the task, and Phase 9 can
  read it. It keeps the same contents as the SQLite rows (D147: model inputs, not raw records), and its retention is
  the owner's D146 decision. SQLite stays as the task's working copy for `/review`.
- **HTTPS:** the load balancer accepts HTTPS only (TLS 1.2 or later) and forwards to the task. There is no plain HTTP
  listener.
- The engineer builds both in the step 6 preparation, with tests, before anything is deployed.

## Go / no-go conditions for AWS (written before the builds)

AWS starts only when every row holds. The manager writes the go / no-go against this table.

| # | Condition | Evidence |
| --- | --- | --- |
| 1 | The arm64 container passes the 2,000-applicant check | `reports/api_check_docker-arm64.md` |
| 2 | The amd64 container passes it, or a written reason why it cannot run on the Mac and where it runs instead | `reports/api_check_docker-amd64.md` |
| 3 | Latency budgets with 4 workers: 1 client p99 ≤ 250 ms; 10 clients p99 ≤ 1 s; no errors | `reports/load_docker-arm64-w4.md` |
| 4 | Image under 1 GB | The `docker image ls` line |
| 5 | CI green, `image` job included | GitHub Actions |
| 6 | Base image pinned by digest (D163) | Dockerfile |
| 7 | D165 built and tested: JSON-line log, HTTPS-only listener in the scripts | Tests; the scripts |
| 8 | The teardown script written and tested first (D153); a budget alarm | Runbook; a dry run |
| 9 | Owner decisions: region, monthly cap, teardown date, log retention, design load (D146) | Recorded in the decision log |

## Instructions

**1. Now: commit step 5 and build** (`docs/24_phase8_progress.md`, step 5, "Needed now", blocks 1 to 5). Two changes
from the engineer's version: the base image is `python:3.10-slim`, and block 2 has two new lines that print the
base image's digest and the Python version inside the image. Send both to the engineer.

The commit message for block 1:

```bash
git commit -m "Phase 8 step 5: image, serving requirements, load test, CI image job; manager review (D163-D165)"
```

**2. Your decisions, now or with the results** (D146; they decide conditions 8 and 9):
- **Region:** default `ca-central-1`.
- **Monthly cost cap:** a figure you choose. A budget alarm is set at it.
- **Teardown date:** a date you choose.
- **Decision-log retention:** default 30 days in CloudWatch Logs, or for the life of the demo.
- **Design load:** default 10 concurrent clients.
- **Project A templates:** reuse them, or have the engineer write plain AWS CLI scripts.

**3. Then start the engineer** with:

> As the MLE, pin the base image digest (D163) and do the step 6 preparation of docs/27_manager_review_phase8_step5.md:
> D165 (JSON-line decision log to stdout, HTTPS-only listener), the AWS scripts with teardown first (D153, D164), and
> the runbook. Do not deploy. Stop when go / no-go conditions 6–8 can be checked, and update
> docs/24_phase8_progress.md.

**4. Then ask me** for the go / no-go: *"Be the manager. Go / no-go for AWS."*

## Addendum — 7 December, later: the owner wants AWS as cheaply as possible, for a few demo results

**The owner's decision:** AWS is used only to obtain a few demonstration results, at the lowest cost. That changes
the step 6 design (D166); everything else stands.

### D166 — One small Graviton instance, no public port, a few hours (amends D143, D164, D165)

| | Before (D143, D165) | Now (D166) |
| --- | --- | --- |
| Compute | ECS Fargate task behind a load balancer | **One EC2 `t4g.small`** (Graviton, arm64: the architecture already checked), Amazon Linux, running **the same image** with Docker |
| Access | HTTPS load balancer (needs a domain and a certificate; billed every hour) | **No inbound port at all.** The owner reaches the service through an AWS Systems Manager port-forwarding tunnel from the Mac (encrypted; nothing listens on the internet) |
| Log of record | CloudWatch Logs | Unchanged: the JSON lines of D165 go to CloudWatch Logs through Docker's `awslogs` driver, with 7-day retention |
| One task (D164) | One Fargate task | One instance: the review endpoint and its SQLite are on the same machine |
| Life | Until a teardown date | **One session, about two hours:** create, measure, copy the reports home, tear down. A budget alarm in case the teardown is forgotten |

**Why this is the cheapest that still answers the questions.**
- **The instance:** about $0.018 an hour on demand in `ca-central-1` (third-party price list; the AWS bill is what
  counts).
- **Its public IPv4 address:** AWS charges $0.005 per hour. It is needed so the instance can reach ECR and Systems
  Manager without a NAT gateway, which would cost more.
- **The tunnel:** Session Manager is free for EC2 instances.
- **Altogether:** disk, the image in ECR and a few megabytes of logs add cents. A two-hour session should cost well
  under one US dollar.

**What was ruled out:**
- **Lambda:** almost free, but it needs an adapter in the image, so it would serve a different image from the one
  tested. Each concurrent call can land on another instance with its own SQLite, which breaks `/review` (D164). And
  cold starts would dominate a short demo.
- **Fargate behind a load balancer:** billed every hour, and HTTPS needs a domain.
- **App Runner:** HTTPS without a domain, but a different runtime to verify for a one-off demo.

### The demonstration results (all from the Mac, through the tunnel)

| # | Result | Tool | Why |
| --- | --- | --- | --- |
| 1 | Smoke test | `scripts/smoke_service.py` | The service started from the registered image |
| 2 | 2,000-applicant check | `make serve-check --label aws-graviton` | D110: the serving platform reproduces the tested system |
| 3 | Latency, 1 and 10 clients, 1,000 calls each | `make serve-load --label aws-graviton` | D16 under the design load (through the tunnel: a conservative measure) |
| 4 | One review cycle, and its lines in CloudWatch Logs | `curl`; the console | D138, D165 |
| 5 | Nothing left running | The teardown script's own check | D153 |

### Go / no-go conditions, revised

Conditions 1–6 stand. Condition 7 becomes "D165's JSON-line log built and tested; the instance's security group has
no inbound rule". Condition 8 stands: the teardown script is written and dry-run first, and a budget alarm is set.
Condition 9 becomes the owner's region, cost cap and session date.

**Defaults, if the owner says nothing else:** `ca-central-1`; a US$5 monthly budget alarm; tear down the same day.

### Instructions, revised

1. **Prepare the Mac** (once):
   - Install the AWS CLI v2 and the Session Manager plugin for it.
   - Sign in, with permissions for EC2, ECR, IAM roles, Systems Manager, CloudWatch Logs and Budgets.
   - Check the sign-in: `aws sts get-caller-identity`.
2. **Build step 5.** Its code is committed (`c2bdcb5`); run blocks 2 to 5 of `docs/24_phase8_progress.md`, step 5,
   and commit this addendum together with the reports.
3. **Start the engineer** with:

> As the MLE, pin the base image digest (D163) and do the step 6 preparation for D166 in
> docs/27_manager_review_phase8_step5.md (addendum): the JSON-line decision log to stdout (D165), scripts that create
> and tear down one t4g.small instance with no inbound port, reached through an SSM tunnel, the image in a private ECR
> repository, logs in CloudWatch with 7-day retention, a budget alarm; teardown written and dry-run first. Do not
> deploy. Stop when go / no-go conditions 6–8 can be checked, and update docs/24_phase8_progress.md.

4. **Then ask me** for the go / no-go.
