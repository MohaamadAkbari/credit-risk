# Deployment — P01 credit decision service

*8 December 2026, Phase 8 (ADR 0013, D132–D170). How the frozen Phase 7 decision system is packaged, served, checked,
deployed and taken down. For the numbers see the [Phase 8 report](31_phase8_report.md); for the step-by-step AWS
session, the [runbook](28_aws_runbook.md).*

## What is served

The system Phase 7 tested once on the untouched test fold, and nothing else (D132): CatBoost stage C (seed 42), the
frozen policy (fingerprint `a524b440`: cut-off PD 0.18017, a review band, D53 bureau-led declines to review) and the
reason groups. Serving rebuilds the 158 features from an applicant's **raw records** with the training code itself
(D134), so there is no second feature implementation to drift.

```mermaid
flowchart LR
  R["Applicant's raw records\n(8 Kaggle tables, JSON)"] --> V["Strict validation\n(schema, limits, types)"]
  V --> F["158 features\n(training code)"] --> M["CatBoost PD\n+ exact SHAP"] --> P["Frozen policy\n+ reason groups"]
  P --> A["Answer: PD, decision,\nroute, reasons"]
  P --> L[("Decision log\nSQLite + JSON lines")]
  O["Reviewer: /review/{id}"] --> L
```

One version names everything: `cat_C-s42/policy-a524b440/bundle-aa8cfa983572`.

## The release bundle and the registry

| | |
|---|---|
| Bundle (D133) | `model.cbm`, `policy.json`, `reason_codes.yaml`, `features.json`, `schema.json`, `manifest.json` (hashes, source model `db409737d8a1…`, git commit). `make bundle` builds it; the service refuses a bundle whose policy fingerprint is not the frozen one |
| Release gate (D135, D150) | `make serve-parity`: for all 261,384 training and validation applicants, features from raw records equal the training features (0 of 41,298,672 values differ), PD within 1e-15, every validation decision and reason equal to Phase 7's, against a reference built independently of the scorer. Part of `make check-reports` |
| Registry (D141, D152) | MLflow model `credit-risk-system`, version 1, alias `production`, registered from a clean commit; `make register ARGS="--check"` downloads it and compares it byte for byte. The image is built from the registry's version (`make image-bundle`), never from a working copy |

## The service

FastAPI on Uvicorn, one CatBoost thread per worker process, as many workers as CPUs (D149).

| Endpoint | Key | What it does |
|---|---|---|
| `GET /health` | no | Liveness and the model version |
| `GET /version` | yes | The full version, bundle manifest and registry entry |
| `POST /score` | yes | 1 to 100 applicants (raw records), 10 MB at most; answers PD, decision, route, notice reasons (declines) or risk factors (reviews), out-of-contract flags, a decision id |
| `POST /review/{decision_id}` | yes | A reviewer's outcome (approve or decline, a pseudonymous reviewer id) for a decision in review, once; a decline returns the notice reasons logged at scoring, never recomputed (D138, D151) |

- **Inputs are strict (D148, D157):** unknown fields, wrong types, IDs outside 1..2³¹−1, non-finite or float32-overflowing
  numbers, duplicate keys and over-limit row counts are refused with 422 and the field named. Values outside what the
  model saw in training are scored and flagged (D134).
- **Age and gender** may come only in an `audit` block: logged for fairness monitoring, never passed to features or
  policy (D137); tests prove the answer does not change.
- **The API key** (header `X-API-Key`) is compared with the variable named in `configs/serving.yaml`; without it the
  service will not start, except on 127.0.0.1 for local tests (D158). Interactive docs are off; request bodies are read
  in a stream and cut at the limit.
- **Every decline and review shows a reason;** a decision with none is flagged (`no_shown_reason`, D159).
- **The decision log (D138, D147):** SQLite (WAL) with the request hash, the 158 model inputs, the reason-group
  contributions, PD, decision, route, timing and the audit fields — no raw records. With `CREDIT_RISK_JSON_LOG=1`
  (set in the image) each decision and review is also one JSON line on standard output (D165), under 4 KB so lines
  from several workers never interleave.

## Build and run on one machine

The image (D142, D160–D163): `python:3.10-slim` pinned by digest, the 24 pinned packages of
`requirements-serve.txt` installed without their optional extras, the bundle from the registry, a non-root user,
the decision log on a `/data` volume. CI builds it on every push around a synthetic bundle and smoke-tests it.

```
make image
export CREDIT_RISK_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
docker run -d --name crs \
  -p 8000:8000 \
  -e CREDIT_RISK_API_KEY \
  -e CREDIT_RISK_WORKERS=4 \
  -v crs-data:/data \
  credit-risk-service:aa8cfa983572
python scripts/smoke_service.py http://127.0.0.1:8000 --wait 60
make serve-check ARGS="--url http://127.0.0.1:8000 --label docker-arm64"
```

`-e CREDIT_RISK_API_KEY` without a value passes the shell's key into the container, so it never appears in a command.
`make image-amd64` builds the linux/amd64 image with buildx.

| Other ways in | |
|---|---|
| Batch (D140, D156) | `make score-batch`: a folder of Kaggle-schema tables scored offline on the same code path; Kaggle's 48,744 unlabelled applications in 8 s |
| Loan-officer page (D144) | `make officer-env`, then `make officer` against a running service (`CREDIT_RISK_URL`, default `:8000`); Streamlit in its own environment, outside the image; key from the environment only |
| Load test (D149) | `make serve-load ARGS="--url … --label … --server '…'"`: 1 and 10 concurrent clients, 1,000 counted calls each |

## Deploy to AWS (D166, D167, D169)

The cheapest setup that shows the system working in the cloud, for one session of about an hour, then removed:

| Choice | Why |
|---|---|
| One EC2 Graviton instance (`t4g.xlarge`, 4 workers), Amazon Linux 2023 arm64 | The architecture already checked on the Mac; no load balancer, domain or certificate for a demo |
| **No inbound port;** reached only by a Systems Manager tunnel from the owner's Mac | Nothing on the internet can connect; the tunnel needs the owner's AWS credentials, the service then the API key |
| The image in a **private** ECR repository, run **by digest** | Kaggle's rules forbid redistributing the data the model was trained on (D152); the digest pins exactly what was checked |
| The key in Parameter Store (SecureString), read at start-up | Never in the image, the start-up script or git; deleted at teardown |
| IMDSv2 only; an instance role with only SSM, ECR read, its log group and its parameter | The instance can do nothing else |
| CloudWatch Logs, 7 days, through Docker's `awslogs` driver | The log of record off the machine (D165) |
| A least-privilege operator user, `p01-operator` | Only the demo's named resources, one region, two instance types; deletes only what the demo tagged; tested against every call the scripts make (D169) |
| A US$5 budget alarm while the demo exists | Cost guard |

```
deploy/aws/down.sh --dry-run
deploy/aws/up.sh
deploy/aws/tunnel.sh
deploy/aws/down.sh
```

`up.sh` refuses an image that is not arm64, a second run, and a security group with any inbound rule; it records the
digest in `reports/aws_session.md`. `tunnel.sh` reopens the tunnel if it drops. `down.sh` deletes everything in any
state and ends by checking that nothing is left; `--dry-run` fails if any read is refused. The full session, with
the go / no-go gate, is in the [runbook](28_aws_runbook.md). Two sessions on 8 December cost well under US$1.

## What the checks showed

| | Mac container (arm64) | Mac container (amd64, emulated) | AWS t4g.xlarge |
|---|---|---|---|
| 2,000 validation applicants: answers equal Phase 7's | yes | yes | yes |
| Server p99, 1 client | 101 ms | 165 ms | **486 ms** |
| Client p99, 10 clients (budget 1 s) | 727 ms | — | **1,581 ms** |

**On AWS the system decides correctly but is not fast enough at 10 concurrent clients** (D170): each request takes
about four times as long on the instance as on the Mac. The cause is not isolated; see the report.

## Operating it

- **Review:** a decision in review waits for `/review/{id}`; one outcome per decision; the loan-officer page is the
  human way in.
- **Logs:** decisions and reviews in SQLite on the volume and, on AWS, in CloudWatch for 7 days. Retention is the life
  of the demo (D146); nothing is kept after teardown.
- **Keys:** a new API key per session; the AWS operator's access key is kept inactive between sessions and deleted
  when Phase 8 closes.
- **Updating the model** means a new registry version, a new bundle id, the parity gate again and a new image; the
  service will not load a policy with a different fingerprint.

## Limits

- D16 latency (2 s since D173) is met on the AWS instance tried with 0.42 s to spare; the original 1 s was not (D170),
  and the four-times gap to the Mac container is not explained.
- One instance, no high availability, no autoscaling, no HTTPS endpoint: a demonstration, not a lending system.
- pandas must stay below 3 (D168): pandas 3.1 changes float32 group sums by row layout, which breaks the bit-for-bit
  feature parity the release gate requires.
- Fairness in production (D73) needs repayment outcomes; the decision log keeps the audit fields for Phase 9.
