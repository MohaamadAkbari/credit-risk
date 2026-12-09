# P01 Credit Default Risk — Phase 8 report: packaging and deployment

*8 December 2026. What Phase 8 set out to do, how it was done, what it found, and what it leaves for later phases.
Plan: ADR 0013 (D132–D146) and its amendments (D147–D170). How it runs: [`docs/deployment.md`](deployment.md).
Numbers: `reports/serving_parity.md`, `serving_latency.md`, `api_check_*.md`, `batch_application_test.md`,
`registry.md`, `load_*.md`, `aws_session.md`.*

## In one paragraph

Phase 8 put the frozen Phase 7 system behind an API without changing a single decision. Features are rebuilt from an
applicant's raw records with the training code, and **for all 261,384 training and validation applicants they equal the
training features exactly (0 of 41.3 million values differ); every validation PD, decision and reason equals Phase 7's.**
The system was registered in MLflow, packaged in a 24-package image built from the registry, and gave the same answers
in containers on both CPU architectures and on AWS (2,000 of 2,000 each time). It logs every decision with its inputs
and records reviewers' outcomes. **One requirement failed as first set:** on the AWS instance tried, a request took four times as
long as on the Mac, and the p99 under 10 concurrent clients was 1.58 s against a 1 s budget (D16, D170). That is
recorded, not tuned away. On 9 December, after the measurement, the owner raised the D16 target to 2 s (D173); the
AWS result is inside it with 0.42 s to spare, and the original 1 s stays missed in this record. The deployment was torn down the same day; the two sessions cost well under US$1.

## How the phase ran

| Step | What happened | Record |
| --- | --- | --- |
| Plan | Exact parity as the release gate; serve raw records with the training code; one version for model, policy and bundle; expected results written first | ADR 0013, D132–D146 |
| 1. Scoring core | Bundle and scorer; the parity gate on 261,384 applicants; in-process p99 71 ms | `613ea2e`, `serving_parity`, `serving_latency` |
| Manager review | An independent parity reference, a decision log with inputs, strict inputs, design load and workers, teardown | `docs/25`, D147–D153 |
| 1b, 2. API | `/score`, `/review`, `/health`, `/version`; the decision log; 2,000 applicants through the API equal the reference | `8f94668`, `api_check_local` |
| 3. Batch | Same code path offline; Kaggle's 48,744 unlabelled applications in 8 s | `18dca2b`, `batch_application_test` |
| Code review | IDs that wrapped silently, docs left public, buffered bodies, decisions without a reason | `docs/26`, D157–D159; `5b3ed79` |
| 4. Registry | `credit-risk-system` v1, alias `production`, checked byte for byte | `3df6912`, `registry` |
| 5. Container | Image from the registry, digest-pinned base, non-root; arm64 and amd64 checks; load at 1, 2, 4 workers | `c2bdcb5`, `840be6e`, `docs/27`, `docs/29`, D160–D168 |
| 6. AWS | Go / no-go gate; least-privilege operator; two sessions on one Graviton instance; torn down | `f05d7f1`–`0e15631`, `docs/28`, `docs/30`, D166–D170 |
| 7. Officer page | Streamlit page outside the image: score, read the reasons, record a review | `c416ae5`, D144 |
| 8. Write-up | This report, `docs/deployment.md`, the model card's serving section | — |

## What we found

1. **Exact parity is achievable, and worth requiring.** Serving the training code on raw records gave bit-identical
   features; PD differences stayed below 1e-15 in-process and 1.7e-18 through the API on every platform. Requiring
   exactness, not a tolerance, caught two problems a tolerance would have hidden: a monthly aggregate that depended on
   row order when keys repeated (fixed with key checks), and pandas 3.1 changing float32 group sums by row layout
   (D168). Probing the running service, rather than its tests, caught a third: IDs above 2³¹ wrapping silently (D157).
2. **The answers are the same everywhere.** 2,000 validation applicants, one per request, through the API: in-process,
   in the arm64 and amd64 containers and on AWS, all equal to Phase 7 in PD, decision and reason text; changing age band
   and gender changed nothing (100 of 100, D137); no decline or review lacked a reason (D159).
3. **The unlabelled Kaggle applications look like validation.** Decline 8.4% (validation 9.7%), review 3.8% (5.1%); 7
   applicants (0.01%) carry a value outside the training range; none exceeds the API's size limits.
4. **Speed depends on the machine more than expected.**

   | Server time, 1 client | Median | p99 |
   |---|---|---|
   | In-process (aarch64 VM) | 57 ms | 71 ms |
   | Mac container, 4 workers | 76 ms | 101 ms |
   | AWS `t4g.xlarge`, 4 workers | 310 ms | 486 ms |

   Throughput grows with workers (Mac: 12, 22, 40 requests a second with 1, 2, 4), so the 10-client p99 is queueing:
   727 ms on the Mac, 1,581 ms on AWS. The tunnel adds about 90 ms; the gap is on the server. The CPU is the likeliest
   cause, but the AWS log driver and the decision log on EBS were not ruled out (D170). Building features from raw
   records is three quarters of the request on any machine (42 of 57 ms in-process).
5. **The log of record is complete.** On AWS, CloudWatch held 4,141 decision lines for 4,141 scored requests and the
   one review, each a single JSON line.

## The predictions we wrote first (D145)

| # | Expected | Result | |
|---|---|---|---|
| 1 | No differing feature value among 261,384 × 158 | 0 of 41,298,672 | held |
| 2 | PD within 1e-15 on arm64, 1e-12 on amd64; no decision changes | below 1e-15 in-process; 1.7e-18 through the API on both; 0 changes | held |
| 3 | Decisions and reasons exact; shares reproduce Phase 7's validation block | 46,133 and 6,835 identical; shares equal to four decimals | held |
| 4 | Latency: in-process p99 about 0.1 s; container about 0.15 s; AWS below 0.5 s from Canada | 71 ms; 101 ms (4 workers); **620 ms** from the Mac through the tunnel (1 client) | **missed on AWS** |
| 5 | Image under 1 GB | Mac build `aa8cfa983572`: 984 MB on disk (arm64; amd64 971 MB), 228 MB compressed; 582 MB in the rehearsal | held, by 16 MB on disk |
| 6 | `application_test` decline within 2 points of validation; under 1% out of contract | −1.3 points; 0.01% | held |

Five held and one missed; row 5 held narrowly on disk (D174). The miss is the one we
knew least about: no AWS machine had been measured before the plan was written.

## What we changed on the way, and why it was allowed

Nothing that decides changed: model, policy, reason groups and their texts are Phase 7's, and the parity gate proves
it after every change. What changed was how the system is served and checked:

| Change | Why |
|---|---|
| An independent parity reference (D150) | The first reference reused the scorer's economics, so it could not catch an error in them |
| A decision log with the model's inputs and reason contributions, no raw records (D147) | Monitoring and audit need the inputs; privacy needs the records left out |
| Strict inputs, docs off, streamed bodies, reasonless decisions flagged (D148, D157–D159) | Found by probing the service, not by its tests |
| The feature-availability table read once and checked against the bundle (D161) | A hidden runtime dependency, read twice per request |
| Base image `python:3.10-slim` pinned by digest (D163) | The first pin was 15 months stale |
| JSON-line log to standard output (D165) | CloudWatch as the log of record without an agent |
| AWS as cheap as possible: one instance, no inbound port, a tunnel (D166), 4 vCPUs (D167) | The owner's wish; 2 workers had passed the Mac budget by only 30 ms |
| pandas below 3 (D168) | The newest-versions CI job found that pandas 3.1 breaks bit-exact parity |
| A least-privilege AWS operator (D169) | The owner asked for it; the policy is tested against every call |

## What did not go well

- **The engineer's workspace stripped the scripts' executable bit** three times; once it reached a commit. CI now checks
  it.
- **The first AWS session lost its tunnel** after 257 answers; the cause is unknown because the tunnel's output was not
  kept. The tunnel now reopens itself and the API check retries.
- **Two slips cost a re-run:** a claim that the API check would resume, made without checking how its cache is keyed,
  and a review demo that picked its input by file name. Neither touched a result.
- **The latency expectation for AWS was a guess,** and it was wrong by a wide margin.

## Carried forward

| Item | For |
|---|---|
| D16 met on AWS only under the 2 s target set after the measurement (D173), with 0.42 s of headroom from one session; the four-times gap to the Mac is unexplained. Isolate it (stage timing in the container, log driver, decision log off EBS) before relying on the headroom | optional, a later phase (open item 34); p99 watched in Phase 9 |
| D73 fairness gate in production needs repayment outcomes; the decision log keeps the audit fields | Phase 9 |
| Reviewer outcomes: the review band's value rests on assumed catch rates (Phase 7); the log now records real outcomes | Phase 9 |
| pandas 3: make the aggregations layout-independent, then the parity gate | when pandas 2 is retired |
| The image size of the Mac build (D145 #5) | done (owner, 9 Dec): 984 MB on disk, held |
| Delete the AWS operator's access key; keep a standing account budget | owner, 9 Dec: no instance running, bill US$0.11, key deleted; monthly budget created |
