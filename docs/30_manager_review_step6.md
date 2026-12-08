# P01 Credit Default Risk — Manager review: Phase 8 step 6 (AWS)

*8 December 2026. Manager. Reviewed: commits `f05d7f1` to `0e15631`; `reports/api_check_aws-graviton.md`,
`reports/load_aws-graviton.md` (and `.json`), `reports/aws_session.md`; the API-check answers cached in
`data/models/phase8/api_check/`; the owner's terminal output for both sessions; `docs/24` (step 6 entries);
`deploy/aws/` and `operator-policy.json`. Plan: ADR 0013, D153, D164–D169. Before: `docs/29`.*

## Verdict

**Step 6 is done.** The released system was deployed to AWS from the registered image, by digest, behind no open
port; it gave **the same answers as Phase 7 on all 2,000 sample applicants**; every decision and the review reached
the log of record; and everything was torn down and checked twice. **The latency requirement was not met on this
instance** (D170). That is a real result, measured properly, and it is recorded as such — not tuned away in the
session and not hidden in the write-up.

## What step 6 had to show (ADR 0013, step 6: "D135 sample and D16 latency from the owner's Mac; torn down")

| Result | Evidence | Verdict |
|---|---|---|
| Deployed from the registry's image, by digest, private ECR | `aws_session.md`: `sha256:9516e7a9…`, bundle `aa8cfa983572`, both sessions | **met** |
| No inbound port; reached only through Systems Manager; IMDSv2; least-privilege operator | `up.sh` checks the security group; `operator-policy.json` (D169); tests | **met** |
| D135 on AWS: 2,000 applicants | 2,000 answered, 0 errors; PD within 1.7e-18 of the Mac; 2,000 decisions and reason texts identical; 100 of 100 audit-invariant; 0 reasonless | **met** |
| D16 latency under the design load (D149) | 10 clients: client p99 **1,581 ms**, server p99 1,409 ms; budget 1,000 ms | **not met** (D170) |
| Review cycle (D138, D151) | decision `78f83434…`, route band, PD 0.154; the reviewer's decline turned the four risk factors into the notice reasons | **met** |
| Log of record (D165) | CloudWatch: 4,141 decision lines = 2,100 API-check + 2 × 1,020 load + 1 smoke, so none lost; the review as one JSON line | **met** |
| Torn down the same day | `down.sh` twice: "nothing left" | **met**; owner to confirm in Billing tomorrow |

## The latency result

| Server time, one client | Median | p99 |
|---|---|---|
| In-process, aarch64 Linux VM (`serving_latency`) | 57 ms | 71 ms |
| Mac container, 4 workers (`load_docker-arm64-w4`) | 76 ms | 101 ms |
| **AWS t4g.xlarge, 4 workers** (`load_aws-graviton`) | **310 ms** | **486 ms** |

| AWS, through the tunnel | Client p99 | Server p99 | Throughput | Budget |
|---|---|---|---|---|
| 1 client | 620 ms | 486 ms | 2.4 /s | ≤ 250 ms: fail (D149); ≤ 1 s: would pass D16 |
| 10 clients (design load) | 1,581 ms | 1,409 ms | 10.9 /s | ≤ 1 s: **fail** (D16, D149) |

What the numbers say, and what they do not:

1. **The tunnel is not the problem.** Client minus server is 89 ms median, 184 ms p99. Remove it entirely and the
   server alone still misses both budgets.
2. **Every request is about four times slower on the server itself** (310 vs 76 ms) — same image, same
   architecture, from the first request to the last (no warm-up or credit-throttling pattern in the 2,100 server
   times). The likeliest cause is the CPU: a Graviton2 core running single-threaded Python against an Apple core.
   **It is not isolated.** Two other suspects remain open: the `awslogs` driver (blocking by default) taking each
   2 KB decision line, and the SQLite decision log on an EBS volume. Neither was measured on AWS.
3. **Capacity scales with workers.** 2.4 → 10.9 requests a second from 1 to 10 clients on 4 workers (×4.5), as on the
   Mac (12 → 22 → 40 with 1, 2, 4 workers). So the design-load miss is queueing on 4 slow workers, and more vCPUs
   or faster per-request work would both move it. **Neither was tried; no estimate is a result.**
4. **Where the request time goes is known only on the Mac:** features 42 ms, model and SHAP 14 ms, policy 1 ms of
   57 ms in-process. Building 158 features from raw records with pandas is three quarters of the work on any
   machine.

## D170 — D16 is not met on AWS; recorded, not tuned in Phase 8

- **The finding stands as measured:** on one `t4g.xlarge` with 4 workers, D16 fails under the design load (p99
  1.58 s from the client, 1.41 s at the server), and D149's one-client container budget fails (486 ms at the
  server). The correctness gates all pass. The write-up says both, with this table, in that order of importance:
  the system decides correctly on AWS; it is not fast enough there at 10 concurrent clients.
- **No tuning inside Phase 8.** Phase 8's job was to package and deploy the frozen system and measure it honestly
  (D132). Changing the instance, the worker count or the feature code now would mean new parity runs and another
  session for a demo that has already shown what it set out to show.
- **The next levers, in order, for a later phase (open item 34):** (a) isolate the four-times gap on AWS — stage
  timing inside the container, the log driver in `non-blocking` mode, the decision log on the container's own
  disk; (b) a faster or larger Graviton instance; (c) a faster per-applicant feature build (numpy paths for one
  applicant), under the same parity gate (D135), since features are three quarters of the time everywhere.
- **D16 stays open** in the decision log, with this result against it. The owner may relax it (D146) only with a
  reason a lender would accept; "the demo machine was slow" is not one.

## Findings

1. **The first session lost its tunnel after 257 answers, cause unknown.** Terminal 2's output was not kept.
   Mitigated (`tunnel.sh` reopens; the API check retries) and the second session ran with 0 errors, one call of
   11.7 s (applicant 1,257 of 2,100; server time 381 ms, so a tunnel stall, absorbed). If terminal 2's output from
   either session still exists, add it to `docs/24`; otherwise record "not known".
2. **Scripts lost their executable bit three times** after edits from the engineer's workspace; once it reached a
   commit (`31beae1`, `up.sh` as `100644`). Fix in step 7: a test that `deploy/aws/*.sh` are executable in git
   (`git ls-files -s` mode `100755`), so CI catches it. Engineers editing from that workspace say so in the
   commands they hand over.
3. **Two engineer slips cost a re-run and a confused review step:** the API check's cache is keyed to its code, so
   the retry fix restarted the check from zero (the runbook had promised it would resume), and `review_demo.py`
   picked its file by name, not date. Both fixed; neither touched a result. Lesson recorded: a claim about how a
   run will behave ("it resumes from 258") is checked before it is handed to the owner.
4. **Commands pasted as one block ran straight into the teardown** in session 1. Harmless (teardown is safe), but it
   ended the session. The runbook now says one command at a time.
5. **The account has no standing budget now.** `down.sh` deletes the demo's budget with everything else, which is
   right for the demo; the account itself should keep one. Owner, as root: Billing → Budgets → a monthly cost
   budget (US$5 or what you choose), email alerts. Not part of the repository.
6. **Credentials:** the operator key is deactivated after the session (owner to confirm) and is deleted when Phase
   8 closes (D169). No account number, key or ARN with the account is in the repository (checked).
7. **Good:** the go / no-go gate was written before the builds and followed; every condition had evidence; the
   least-privilege policy is tested against every call; `down.sh` was dry-run before each session and found
   nothing; the review line and the decision count check the log of record exactly, not "some lines arrived".

## Instructions

**Owner, now:**
1. Tomorrow, Billing → Bills: EC2, ECR, VPC (public IPv4), CloudWatch together should be well under US$1. Note the
   figure in `docs/24` (step 6) when you next commit.
2. Confirm the `p01-operator` key is **inactive**. Create the standing account budget (finding 5).
3. Commit this review:

```
git add docs
git commit -m "Phase 8 step 6 manager review: done; D16 not met on AWS t4g.xlarge (D170)"
git push
```

**Engineer, step 7 (D144, loan-officer page)** — kept, small, and off AWS:
- One Streamlit file under `app/` and a separate `officer` extra; **not** in the service image or its requirements.
- It calls the running service (`--url`, default the local container) with the key from `CREDIT_RISK_API_KEY`;
  the key is never typed into or shown on the page.
- Pick a validation applicant by id (the API check's fixed sample) or upload one JSON applicant; show PD,
  decision, route, notice reasons or risk factors, and the model version; for a decision in review, a form records
  the outcome through `/review/{id}` and shows the resulting notice reasons.
- The logic (request building, formatting the answer) in plain functions with tests; the page itself is checked
  by the owner on the Mac container, with one screenshot for the write-up.
- Also finding 2's test.
- Done when: the tests pass; the owner scores one approved, one declined and one reviewed applicant on the Mac
  container and records a review from the page.

**Engineer, step 8 (write-up)**, after step 7: `docs/deployment.md` (how it is built, run, deployed and torn
down; the security choices; the runbook as an appendix), a serving section in `docs/model_card.md` (including D170),
the Phase 8 report, then the manager's closing review and the pull request to `main` (which the branch protection
now gates on `test` and `image`).
