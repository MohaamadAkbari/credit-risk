# P01 Credit Default Risk — closing review: Phase 10 and the project

*16 December 2026. Reviewer: Claude as manager, on the owner's instruction. Reviewed: `1bc3177` (steps 8c–8d,
pushed): `docs/governance.md`, `docs/59_phase10_report.md`, the model card, the README, `docs/writeup.md`,
`docs/limitations.md`, the runbook's change, D391–D394; then Phase 10 against ADR 0015, and P01 against the
portfolio plan's definition of done. Decisions D395–D398.*

## Verdict

**Steps 8c and 8d are accepted (D395). Phase 10 is closed, and P01 is complete (D397),** subject to the owner's Mac
lines and the pull request's checks.

- **Phase 10 delivered what ADR 0015 promised:**
  - an outcome feed and feed-loss tools;
  - retraining with gates and a rehearsed rollback;
  - a challenger taken through a fixed path to a verdict;
  - a fairness scenario judged on outcomes;
  - the close-out documents.

  Of 18 pre-registered rows, 17 were judged and all 17 passed. The two corrections, R2.1 and R3.2, are on the record,
  not hidden.
- **The verdict came from a rule written before the numbers:** keep the champion, close the challenger. Nothing that
  decides changed, `production` never moved, and the test fold was read once, in Phase 7.

## The last hand-over, checked

- **Every number I sampled traces.** I checked against the decision log and the reports: the 18-row table, the
  inventory fields, the model card's recommendation, and the write-up's figures. They match. The engineer's own check
  covered every number and every relative link.
- **The governance pack is honest about its own weakness.** It names the roles: an AI assistant played both the
  manager and the engineer, so the reviews are not independent. It also lists the five things P01 lacks, without
  softening. That is the right reading of D389.
- **D394 was a real catch.** D371 recorded a runbook change that was never made. The engineer found the gap while
  writing the report and closed it.
- **The write-up is accurate, and it is the owner's to edit.** It states the 2 of 11 and the age fallback plainly, and
  so it reads as an honest piece, not a pitch.

## Definition of done (portfolio plan)

| Item | Where | Met |
| --- | --- | --- |
| One-page problem brief with a business metric and cost assumptions | `docs/01_problem_brief.md`; ADR 0001–0003 | Yes |
| `make data && make train && make evaluate` reproduces the reported numbers | **`make train` did not exist** (finding 1). Added in this review (D396): `interim phase3 experiments fit-boost oof`, with the committed tuned settings; dry-run checked. `make check-reports` rebuilds every committed report from stored results | Yes, with D396 |
| Baselines, ablations and test results with confidence intervals | `reports/baselines.md`, `reports/experiments.md` (table ablation, reduced proxies, monotone), `reports/test_result.md` | Yes |
| A decision layer justified by cost or constraints | ADR 0012, `reports/decision_policy.md` (E1–E7) | Yes |
| Containerised service or batch job, CI green, tests for data, features and the API | `Dockerfile`; CI jobs: tests on Python 3.10, newest versions on 3.13, the image; `tests/test_validate.py`, `test_split.py`, `test_features.py`, `test_api.py` among them | Yes, on the pull request's run |
| Monitoring report plus runbook | `docs/45_phase9_report.md`, `docs/runbook.md`, incident 001 | Yes |
| Model card, data card, 2–3 decision records, a limitations section | `docs/model_card.md`, `data/README.md`, 15 ADRs, `docs/limitations.md` | Yes |
| A README a hiring manager can skim in 60 seconds | Result, status and recommendation at the top; problem; approach with diagram; how to run; limitations and what's next | **Yes, after finding 2** |

Phase 10's own artifacts in the plan are `docs/iteration_plan.md`, `docs/limitations.md` and a write-up: all three
exist.

Two items in the plan's Phase 10 goals are met differently, and the record says why:
- **"Automatic rollback."** P01 rehearses rollback but leaves it to the owner, because a rollback changes who decides
  (D195).
- **"Active learning."** It was not attempted. Reviewer outcomes are logged (Phase 8) and the outcome feed exists, but
  no labelling budget exists to spend.

## Findings

**1. `make train` was missing (D396).** The definition of done names a three-command reproduction, and the Makefile
had no `train`. The pieces existed under phase names. `train` now chains them: the data conversion, the Phase 3
pipeline, the Phase 5 candidates, the Phase 6 boosters and the out-of-fold predictions. `evaluate` needs all of them,
because the chosen model was picked from all eight. I checked the chain with `make -n`, not by running it: it takes
hours.

**2. The README had no short "how to run" (D396).** The full list of targets is long. A three-command quick start now
comes first.

**3. The Mac's final lines were not sent.** `1bc3177` changed only documents, and the VM suite and lint are green.
But the brief's done-when asks for `make test` and the full `make check-reports` on the Mac. Closing is conditional
on them (D397), as Phase 9's was (D277).

**4. Old "Proposed" statuses stay as written (D398).** Rows such as D280–D290 and D314–D316 still read "Proposed",
though later review rows accepted them (D291, D326). Rewriting statuses after the fact would change the record. The
accepting row is the status.

## Decisions

| ID | Decision |
| --- | --- |
| D395 | **Steps 8c and 8d accepted;** D391–D394 accepted |
| D396 | **`make train`** = `interim phase3 experiments fit-boost oof` with the committed tuned settings, so `make data && make train && make evaluate` works as the definition of done states. The README gains a three-command quick start. Made in the closing review, checked with `make -n` |
| D397 | **Phase 10 closes and P01 is complete** on: (a) the owner's Mac lines: `make lint` clean, `make test` 439 passed and 1 skipped, and the full `make check-reports` reproducing every report; (b) the pull request's green CI (tests, newest versions, image). Merge with a merge commit, as #9; then delete `feature/phase10-iterate` |
| D398 | **The log's final range is D01–D398.** Statuses of rows accepted by a later row are left as written; the accepting row is the status |

## Instructions

**Owner, to finish P01:**

```bash
cd ~/Documents/Claude/Projects/ML_projects/credit-risk
source .venv-lock/bin/activate
git pull
make lint
make test                     # expect 439 passed, 1 skipped
make check-reports            # every report must print "reproduces"
make -n train                 # the D396 chain, printed, not run
git add Makefile README.md docs/
git status --short            # only Makefile, README.md and docs/
git commit -m "P01 closing review: Phase 10 closed, project complete; make train and the README quick start (D395-D398)"
git push
```

Then open the pull request from `feature/phase10-iterate` into `main`:
- **Title:** "Phase 10: improve and iterate; P01 complete".
- **Body:** the headline of `docs/59_phase10_report.md` and a link to this review.

When CI is green, merge it with a merge commit, as #9, and delete the branch:

```bash
git checkout main && git pull
git push origin --delete feature/phase10-iterate
git branch -d feature/phase10-iterate
```

If any check-report does not reproduce, or a CI job fails, send me its output before merging. Nothing else is open.

**What P01 leaves, for whoever picks it up:** `docs/iteration_plan.md`, section 5. The three things that would change
what this system can learn are more traffic, a live outcome feed and the two holdouts.
