# P01 Credit Default Risk — Phase 8 step 6: AWS runbook

*7 December 2026. Engineer. One owner session, about two hours, from the Docker builds to an empty AWS account again.
Plan: ADR 0013 with D153 (teardown), D164 (one task), D165 (JSON-line log to CloudWatch) and D166 (cheapest
setup: one EC2 Graviton instance (`t4g.xlarge`, 4 workers, since D167), no inbound port, Systems Manager tunnel, private ECR, CloudWatch Logs 7 days, a US$5
budget alarm, teardown the same day). Scripts: `deploy/aws/`. Nothing here reads the test fold (D92) or changes the
model, policy or reason groups (D132).*

**Rules for every block below.** Paste a block as it is (no inline comments, zsh-safe). Run from the repository root.
The API key lives only in your shell and, during the session, in Parameter Store; never type it into a command or a
file that is committed. AWS credentials stay on your Mac. The image goes only to a private ECR repository (Kaggle
rules, D152).

## What it costs

For a two-hour session in `ca-central-1`: the `t4g.xlarge` (eight times the `t4g.small`'s US$0.018, so about US$0.15
an hour; CPU-credit surcharge under load is cents at most), its public IPv4 address (US$0.005 an hour), an 8 GB disk, about 0.6 GB in ECR for a few hours and a few MB of CloudWatch Logs — well under US$1 in total
(D166 has the prices and sources). The budget alarm emails you at 50% of US$5 spent and when the month's forecast
passes US$5. Cost only continues if teardown is skipped: `down.sh` ends by checking that nothing is left.

## Part A — once: the Mac and the AWS account (15 minutes)

1. Install the AWS CLI v2 and the Session Manager plugin (the tunnel needs it):

```
brew install awscli
brew install --cask session-manager-plugin
aws --version
session-manager-plugin --version
```

2. **As the root user, once** (console, signed in with the account's email):
   - Turn on MFA for the root user (top right → Security credentials → Assign MFA device).
   - Account (top right → Account) → *IAM user and role access to Billing information* → Edit → Activate. Without
     it, no IAM user can create the budget alarm.
   - Sign out of root. Everything after this uses the operator user.

3. **The operator user, with only what the demo needs** (`deploy/aws/operator-policy.json`, D169). Still as root
   (or any administrator), in the console:
   - IAM → Policies → Create policy → JSON → paste the whole file → Next → name `p01-credit-risk-operator` → Create.
   - IAM → Users → Create user → name `p01-operator`, **no** console access → Attach policies directly → tick
     `p01-credit-risk-operator` → Create.
   - Users → `p01-operator` → Security credentials → Create access key → *Command Line Interface (CLI)* → Create.
     Copy both values straight into the next command; do not save them in a file or paste them in chat.

```
aws configure --profile p01
export AWS_PROFILE=p01
aws sts get-caller-identity
deploy/aws/down.sh --dry-run
```

   `aws configure` asks for the two key values, region `ca-central-1` and output `json`. `get-caller-identity` must
   end in `:user/p01-operator`. The dry run must print the region and account and list nothing: that proves the user
   can read everything it will later create and delete.

   The policy allows only: one budget, one parameter, one ECR repository, one log-group prefix, one role and
   instance profile (with only the two managed policies, passed only to EC2), and EC2 instances of type `t4g.small`
   or `t4g.xlarge` in `ca-central-1`; instances and security groups can be deleted only if tagged
   `Project=p01-credit-risk`. Another region means editing the policy's first statement.

4. Pick the session: region (default `ca-central-1`), the email for the budget alarm, and a two-hour slot you can
   finish in one sitting.

## Part B — step 5 on the Mac (about 1 hour; `docs/24`, Step 5 blocks 2–5)

Commit the open work first (D165 log, the AWS scripts, this runbook):

```
git add .gitignore Dockerfile README.md docs src tests deploy scripts/review_demo.py
git status --short
git commit -m "Phase 8 step 6 prep: JSON-line log to stdout (D165), AWS demo scripts and runbook (D166)"
```

Pin the base image by digest (D163), then build. `RepoDigests` gives the multi-architecture digest, so the same
line serves arm64 and amd64:

```
source .venv-lock/bin/activate
docker pull python:3.10-slim
DIGEST=$(docker image inspect --format '{{index .RepoDigests 0}}' python:3.10-slim)
echo $DIGEST
sed -i '' "s|^FROM python:3.10-slim$|FROM python:3.10-slim@${DIGEST#*@}|" Dockerfile
grep -n "^FROM" Dockerfile
make image
docker image ls credit-risk-service
```

Then run `docs/24` Step 5 blocks 2–5 as written (arm64 smoke and API check, the W=1,2,4 load loop, amd64). They
write `reports/api_check_docker-arm64.md`, `reports/load_docker-arm64-w{1,2,4}.md` and
`reports/api_check_docker-amd64.md`. Commit them with the Dockerfile:

```
git add Dockerfile reports
git commit -m "Phase 8 step 5: base image pinned by digest; container checks and load reports"
git push
```

## Part C — the go / no-go gate (`docs/27`)

Do not start Part D until every line is a yes. Send the manager the reports and the CI link; the manager answers go
or no-go in `docs/27`.

| # | Condition | Evidence |
|---|---|---|
| 1 | arm64 container: 2,000-applicant check passes | `reports/api_check_docker-arm64.md` |
| 2 | amd64 container passes, or a written reason | `reports/api_check_docker-amd64.md` |
| 3 | 4 workers: 1 client p99 ≤ 250 ms; 10 clients p99 ≤ 1 s; no errors | `reports/load_docker-arm64-w4.md` |
| 4 | image under 1 GB | `docker image ls credit-risk-service` |
| 5 | CI green on the pushed commit, `image` job included | GitHub Actions |
| 6 | base image pinned by digest | `grep -n "^FROM" Dockerfile` |
| 7 | JSON-line log built and tested; security group with no inbound rule | `tests/test_api.py::test_json_lines_for_cloudwatch`, `tests/test_deploy.py` |
| 8 | teardown written and dry-run first; budget alarm | `deploy/aws/down.sh --dry-run` (Part D, first command); `up.sh` step 1/8 |
| 9 | region, cost cap and session date chosen | Part A step 4 |

## Part D — the AWS session (about 45 minutes)

**Terminal 1** — the session's settings, a fresh key for this session only, then the dry run (it must list nothing;
if it lists something, a previous session was not torn down: run `deploy/aws/down.sh` first):

```
source .venv-lock/bin/activate
export AWS_PROFILE=p01
export AWS_REGION=ca-central-1
export BUDGET_EMAIL=you@example.com
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
deploy/aws/down.sh --dry-run
```

Bring it up (about 5 minutes: the push of 0.6 GB is most of it). Confirm the budget email AWS sends you.

```
deploy/aws/up.sh
```

`up.sh` prints eight steps and ends with `Up. Image …@sha256:… on i-…`. It refuses an image that is not arm64, and
stops if the security group has any inbound rule. If any step fails, run `deploy/aws/down.sh` and start again.

**Terminal 2** — the tunnel (keep it open until the end of Part D):

```
cd ~/path/to/credit-risk
deploy/aws/tunnel.sh
```

It prints `Waiting for connections...`. The service is now `http://127.0.0.1:8080` on your Mac and nowhere else.
If the session drops, the script reopens it within seconds and says so; keep this terminal's output for the review.
Run the demo commands below **one at a time**, and Part E only after the last one has finished: pasted together,
a failure runs straight into the teardown.

**Terminal 1** — the demo results. The first container start pulls the image, so the smoke test waits up to 5
minutes:

```
python scripts/smoke_service.py http://127.0.0.1:8080 --wait 300
make serve-check ARGS="--url http://127.0.0.1:8080 --label aws-graviton"
make serve-load ARGS="--url http://127.0.0.1:8080 --label aws-graviton --server 'EC2 t4g.xlarge Graviton, ca-central-1, 4 workers, through a Systems Manager tunnel'"
python scripts/review_demo.py http://127.0.0.1:8080 aws-graviton
```

Then the log of record in CloudWatch (D165): the last decision line, and the review just made:

```
aws logs tail /p01-credit-risk/service --since 1h --format short | tail -2
aws logs filter-log-events --log-group-name /p01-credit-risk/service --filter-pattern '{ $.type = "review" }' --query 'events[].message' --output text
```

What to expect:

- 8 smoke passes; `reports/api_check_aws-graviton.md` with 2,000 of 2,000 decisions and reasons equal to the Phase 7
  reference, and the model version `cat_C-s42/policy-a524b440/bundle-aa8cfa983572`.
- `reports/load_aws-graviton.md`. Read the **server** p99 against the targets: the client times include the tunnel
  (Mac → AWS → instance), which is not part of the service. The report records both.
- `review_demo.py` prints a reviewed decision, its risk factors, and the notice reasons after the reviewer's decline.
- CloudWatch shows one JSON line per decision (`"type":"decision"`, features and group contributions, no raw
  records, D147) and the review line.

Optional, for the write-up: a screenshot of the CloudWatch log group and of the EC2 instance page showing the
security group with no inbound rule.

## Part E — teardown, the same session

Ctrl-C the tunnel in terminal 2, then in terminal 1:

```
deploy/aws/down.sh
unset CREDIT_RISK_API_KEY
```

It terminates the instance and deletes the security group, the role and instance profile, the ECR repository with
its image, the log group, the parameter holding the key and the budget, then checks each one again and ends with
`nothing left: the demo costs nothing more`. If it prints a `LEFT:` line, run it again; if that line stays, delete
the named resource in the console. The next day, check Billing → Bills for the month: the demo should be cents.

The key was used only for this session and is gone with the parameter. `up.sh` wrote the image's digest, region and
bundle to `reports/aws_session.md` (no account number), so the run can be traced to the registered version.

Commit the AWS results:

```
git add reports/aws_session.md reports/api_check_aws-graviton.md reports/api_check_aws-graviton.json reports/load_aws-graviton.md
git status --short
git commit -m "Phase 8 step 6: AWS demonstration on Graviton (API check, load, review); torn down"
git push
```

Then ask the manager for the step 6 review. When Phase 8 is closed, delete the operator's access key (IAM → Users →
`p01-operator` → Security credentials → Actions → Delete); make a new one if AWS is needed again.

## The scripts

| File | What it does |
|---|---|
| `deploy/aws/config.sh` | Names, region, instance type, budget, retention; every resource tagged `Project=p01-credit-risk` |
| `deploy/aws/config.sh` overrides | `INSTANCE_TYPE=t4g.small WORKERS=2 deploy/aws/up.sh` runs D166's original size |
| `deploy/aws/up.sh` | Budget alarm → key to Parameter Store (SecureString) → private ECR repository and push → log group (7 days) → instance role (SSM core, ECR read, this log group, this parameter) → security group with no inbound rule (checked) → one Graviton instance (default `t4g.xlarge`), Amazon Linux 2023 arm64, IMDSv2 only, running the image **by digest** bound to `127.0.0.1:8000`, logs through the `awslogs` driver. Refuses to run twice. |
| `deploy/aws/tunnel.sh` | Systems Manager port forwarding: Mac `8080` → instance `127.0.0.1:8000` |
| `deploy/aws/down.sh` | Deletes everything `up.sh` makes, whatever state it was left in; `--dry-run` only lists; ends with a leftover check that exits 1 if anything remains |
| `scripts/review_demo.py` | One review cycle against a running service, using a reviewed decision from that service's API check |
| `tests/test_deploy.py` | The scripts parse; no inbound rule; the key never in the start-up script; the image by digest; IMDSv2; `down.sh` undoes every create in `up.sh` |
