# P01 Credit Default Risk — Manager's closing review of Phase 8

*8 December 2026. Manager. Reviewed: the step 8 write-up — [`docs/31_phase8_report.md`](31_phase8_report.md),
[`docs/deployment.md`](deployment.md), the model card's new serving section and limitations, the README status — against
the reports and commits it cites (`613ea2e` to `c416ae5`); and the state of every Phase 8 step. Plan: ADR 0013.
Earlier reviews: `docs/25`, `26`, `27`, `29`, `30`.*

## Verdict

**Phase 8 is closed, with one requirement open and four small owner actions before the merge.** The phase did what
ADR 0013 asked: it served the frozen system without changing a decision, proved that with an exact gate on every
training and validation applicant, registered and packaged it, ran it on two architectures and on AWS with the same
answers, logged every decision, and gave reviewers a way to record outcomes. It also measured, honestly, that the
AWS instance tried is too slow under the design load (D170). D16 stays open; it is not a reason to hold the phase,
because the fix belongs to work Phase 8 was right not to start.

## The write-up, checked against its sources

| Claim | Source | Check |
|---|---|---|
| 0 of 41,298,672 feature values differ; PD below 1e-15 | `serving_parity.md` | matches |
| 46,133 decisions, 6,835 reasons identical; shares equal to four decimals | `serving_parity.md` | matches |
| 2,000 of 2,000 equal on arm64, amd64 and AWS; PD 1.7e-18 | `api_check_docker-arm64/amd64.md`, `api_check_aws-graviton.md` | matches |
| `application_test`: decline 8.36%, review 3.81%, 0.01% out of contract, 8 s | `batch_application_test.md` | matches (rounded) |
| Latency table: 57/71, 76/101, 310/486 ms; 727 and 1,581 ms at 10 clients | `serving_latency.md`, `load_docker-arm64-w4.json`, `load_aws-graviton.json` | matches |
| 4,141 decision lines, one review line | owner's CloudWatch output, 8 Dec | matches the request count exactly |
| Registry v1, alias `production`, byte for byte | `registry.md` | matches |
| D145 scorecard: 4 held, 1 missed, 1 pending | ADR 0013 D145 against the above | fair; see finding 2 |

**One correction made in review:** the draft said exactness "caught three problems a tolerance would have hidden",
including the IDs that wrapped above 2³¹. That one was found by probing the running service (`docs/26`), not by the
parity gate. The report now says so. The rest is stated as the evidence supports, including what went wrong.

## Findings

1. **Step 7's "done when" is not yet evidenced.** The page was committed (`c416ae5`) and checked here against the real
   service and bundle with Streamlit's test harness, but the owner's run on the Mac — the step's own condition — has
   not been reported, and the screenshot the write-up should show is not in `docs/img/`. Owner action A.
2. **D145 #5 (image under 1 GB) rests on the rehearsal (582 MB).** The Mac build's size was asked for at the go /
   no-go and never written down; CI prints it but does not gate it. Owner action B. If it is 1 GB or more, say so in
   the report; do not rebuild for it.
3. **D16 is open, and the record is right about why.** The report separates what was measured (four-times server time,
   queueing at 10 clients, the tunnel's 90 ms) from what was not (the cause). It does not quote an estimate for a
   larger instance. Keep it that way in any summary, the README and a CV line included: "correct on AWS; too slow
   under 10 concurrent clients on the instance tried".
4. **The deployment guide is usable on its own:** what is served, the bundle and gate, the API and its guards, how to
   run, the AWS choices with reasons, operations and limits. The runbook stays the step-by-step source; the guide
   links it rather than copying it.
5. **The model card now says the system is served, where it is not fast enough, and that pandas must stay below 3.**
   The test-fold sections are untouched, as they should be.
6. **Process, for the next phase:** several of Phase 8's problems were found by reviews or by the owner's first real
   run, not by tests: IDs wrapping and the public docs (the `docs/26` probe), the container's file permissions, the
   dropped tunnel, the review demo's file choice, the unchecked claim that the API check would resume, and the
   stripped executable bits. Each now has a test or a guard. The lesson to carry: a step is not done until it has run
   once where it will really run.

## D171 — Phase 8 is closed; D16 stays open

- Closed: steps 1–8 of ADR 0013, with D132–D170 as recorded. The release gate (`serve-parity`) stays in
  `make check-reports`.
- Open: D16 on AWS (D170; open item 34). Phase 9 (monitoring) can start; it needs the decision log, not the latency.
- The merge to `main` waits for owner actions A–D below and a green `test` and `image` on the pull request.

## Instructions

**Owner, before the pull request:**

A. **Step 7 on the Mac** — the commands in `docs/24` (Step 7, "Needed now"): the container, `make officer-env`,
`.venv-officer/bin/python -m pytest -q tests/test_officer.py` (expect 9 passed), `make officer`; score one approved,
one declined and one review applicant; record the review; save one screenshot as `docs/img/phase8_officer_page.png`.

B. **The image size:**

```
docker image ls credit-risk-service
```

Write the size of `credit-risk-service:aa8cfa983572` into `docs/31_phase8_report.md` (D145 table, row 5) in place of
"not yet recorded", and change "pending a record" to "held" (or "missed").

C. **AWS, closing:** Billing → Bills shows the demo's cost (expected well under US$1); delete the `p01-operator`
access key (IAM → Users → `p01-operator` → Security credentials → Actions → Delete); create a standing monthly account
budget as root.

D. **Commit and open the pull request:**

```
git add docs README.md
git commit -m "Phase 8 step 8: deployment guide, Phase 8 report, model card serving section; closing review (D171)"
git push
gh pr create --base main --head feature/phase8-deploy --title "Phase 8: package and deploy the frozen decision system" --body-file docs/31_phase8_report.md
```

Merge when `test` and `image` are green (the branch protection requires both); then delete the branch.

**Next phase:** Phase 9, monitoring — drift on the logged model inputs, decision mix and reason mix over time, the D73
fairness gate once outcomes exist, and reviewer outcomes against the review band's assumptions. A plan (ADR 0014)
comes first.
