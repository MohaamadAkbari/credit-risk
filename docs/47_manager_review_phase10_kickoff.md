# P01 Credit Default Risk — Phase 10 brief (Improve and iterate)

*14 December 2026. Manager. Reviewed: `main` at `4637b8b` (pull request #9, Phase 9 merged), `docs/45` ("What Phase 10
inherits"), `docs/46` (D275–D278), the decision log and the remote branches. Next record: ADR 0015. Branch:
`feature/phase10-iterate` from `4637b8b`. Next decision: D279.*

## Verdict

**Phase 9 is closed and merged; Phase 10 can start.** It is the last phase of P01. Its job is to close the loop
(outcomes in, retrain, challenger, rollback) and to finish the project's documents. It is not a second modelling
phase. Per D278 it starts with a plan (ADR 0015), reviewed before any code.

## Housekeeping first (step 0, owner)

1. `git checkout main && git pull`, then `git checkout -b feature/phase10-iterate && git push -u origin HEAD`.
2. Delete the merged remote branch `feature/phase9-monitoring` (D277). Check `phase3`–`phase8` with
   `git branch -r --merged origin/main` and delete those that are merged (`docs/33` finding 3 is still open).
3. Commit `9908dc2` carries a wrong message ("Quiet MJX warp messages…"); it is the Phase 9 closing review. It is on
   `main`, so do not rewrite it: record it in one line under D279.
4. Write the result of the D277 Mac checks (`make test`, `make check-reports`) into D279.

## Rules for the whole phase

- **The test fold stays closed** (D132, D176). The test fold was used once, in Phase 7, and will not be used again.
  Challenger evidence comes from validation and simulation only, and the report says so.
- **The champion is not replaced in Phase 10.** The challenger runs in shadow; the phase ends with a promotion
  *recommendation* and the A/B plan that would settle it.
- **D278:** every pre-registered expectation about a stable or partly stable system states its pass probability under
  the null before it is committed; below 90% it is rewritten or labelled a coin-flip.
- **Prefer deterministic gates** (reproduce a stored report exactly) over probabilistic ones wherever possible.
- Every new number rebuilds with `make check-reports`. No AWS session (cost; nothing here needs the cloud).

## Owner decisions (answer in ADR 0015)

| # | Question | Manager's recommendation |
| --- | --- | --- |
| O1 | Evidently page (D274): build or drop? | **Drop.** M1–M9 and the S1 report already show the drift; it would be an illustration outside every record (D188) |
| O2 | Random review holdout (D214) and a reject-inference holdout (approve a small random share below the cutoff) | **Design only** (size, cost, power), not run: there is no live traffic |
| O3 | Latency (open item 34) | **Leave it** as a stated limitation; D173's 2 s target is met |
| O4 | Phase 10 size | Steps 1–8 below; anything not done goes to `docs/limitations.md`, not to a Phase 11 |

## Steps

| Step | Work | Done when |
| --- | --- | --- |
| 1 | **ADR 0015:** scope, O1–O4, gates, pre-registered expectations with null pass probabilities | Manager review accepts it, before any code |
| 2 | **Outcome feed** (inheritance 1): an outcomes contract keyed by decision id, an ingest command, and M7–M9 reading the log plus the feed instead of `--outcomes scenario` | Replaying S4 with the feed on the D178 schedule reproduces `monitoring_S4`'s M7–M9 exactly |
| 3 | **Feed-loss tooling** (inheritance 2–3): `bureau_status` request field, upstream record-count check, a pause switch that answers 503, a re-decide command for affected decision ids, logging of rejected requests | Incident 001 replayed: the runbook can now *confirm* the feed loss, and the re-decide command rescores the affected ids; runbook updated |
| 4 | **Retraining pipeline with gates and rollback:** `make retrain` → ADR 0006 gates and the D73 fairness gate → registry stage → rollback by stage revert | Retraining the champion from its own config reproduces its fingerprint; a deliberately failing candidate is refused; a rollback is tested |
| 5 | **Challenger:** XGBoost C (D118, D129) with recalibration in PD (0.14, 0.18] (D202), fitted on half A, judged on half B | Calibration in the band and profit and fairness against the champion reported with CIs, judged by the ADR 0015 rules |
| 6 | **Shadow mode:** the service scores the challenger beside the champion and logs both; decisions come from the champion only | Champion parity unchanged (0 differences, as Phase 8); shadow latency measured against 2 s; S0–S4 replayed with the challenger in shadow |
| 7 | **Monitoring carry-overs:** M8 minimum matured files (D246); a fairness scenario on labelled data that moves the within-band ratio (D236) | Both pre-registered under D278 and recorded, pass or fail |
| 8 | **Close-out:** `docs/iteration_plan.md` (retraining triggers, champion/challenger, A/B plan with power calculation, O2 designs), `docs/limitations.md` (including reject inference), a governance pack modelled on OSFI Guideline E-23, Phase 10 report, README, model card, a blog-style write-up | Closing review accepts it; PR merged; P01 closed against the portfolio plan's definition of done |

**Note on the governance pack:** E-23 is OSFI's final model-risk guideline, in force from 1 May 2027 for federally
regulated institutions. Use its structure (inventory, risk rating, lifecycle, validation, monitoring) as headings; do
not claim compliance.

## What to send after each step

The commit hash, `make lint && make test` output, the reports that step adds, and new decision-log rows. As before,
the manager reviews each step before the next starts.
