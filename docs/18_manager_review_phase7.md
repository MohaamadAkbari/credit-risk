# P01 Credit Default Risk — Manager's review of Phase 7 so far, and the plan to finish it

*6 December 2026. Review of the work on `feature/phase7-policy` (uncommitted; nothing has been run on the Mac since the
progress note): ADR 0012, `credit_risk.policy`, `reports/decision_policy.md`, the named reason groups, and
`docs/17_phase7_progress.md`. Rechecked in the cloud workspace on the same out-of-fold predictions: band composition,
a fixed per-file review cost, declines led by any hidden group, and the caching code. Nothing was fitted on validation;
the test fold was not read.*

## Verdict

**Good work, accepted with amendments (D123–D127).** The protocol is right and was fixed before any result: tune out
of fold, confirm on validation, one look at the test. The code is tested, both reports reproduce, and all seven
pre-registered expectations held. The headline result is clear and useful: a 10% decline cap costs 0.3 points of lift
and brings the age ratio to about 0.80.

One finding changes how the review band must be read (finding 1), and one bug must be fixed before anything is
regenerated on the Mac (finding 2). Neither touches the model or the cutoff results.

## Findings

| # | Finding | Severity | Action |
| --- | --- | --- | --- |
| 1 | **The "review band" is mostly a check on loans the model would approve.** At 5% capacity, 86% of reviewed files sit below the cutoff (PD 4.6–16.7%), and they carry 89% of the band's value (+1.48 of +1.66 per 1,000). Their value comes entirely from reviewers catching 30% of defaulters among applicants the model rates as low risk. A flat 30% catch rate across all risk levels is the weakest assumption in the phase: a reviewer is unlikely to spot what the model cannot see in a 5%-PD file as easily as in a 17%-PD file. E3 cannot show this, because it scales one catch rate for the whole band. The formulation report pictured a band centred on the break-even; this one is not | **High** (it is 1.8 of the 2.5 points the band claims) | D123: experiment E3b, pre-registered below, before the band is frozen |
| 2 | **`make policy` reuses stale results.** `data/models/phase7/oof_results.json` is read back without any check that the economics, `configs/phase7.yaml`, the reason groups or the model are unchanged. Changing a placeholder and rerunning silently reports the old numbers. `check-reports` is safe (`--no-cache`), the report you read is not | **High** (silent wrong numbers) | D125: key every cache by its inputs |
| 3 | **Gate conventions are not written down.** D119 does not say whether a gate is judged on the point estimate or its interval. With an age ratio of 0.797 [0.787, 0.806], that choice decides between "pass", "fallback" and "fail". A decline cap set to exactly 10% out of fold will also miss by a hair on validation about half the time | Medium | D124 |
| 4 | **The finished system is not scoreable yet.** No validation confirmation, no D118 check, no reasons gate on validation or test, no E5 benchmarks. Expected at this stage, but E5 needs its benchmarks defined before they are built | Medium | D126, D127 |
| 5 | **The D53 SHAP cache was computed on Linux.** CatBoost inference reproduced the Mac's predictions to 1e-16, so it is very likely identical, but D104 says reported numbers come from the Mac | Low | Delete and recompute on the Mac (about a minute) |
| 6 | **ADR 0012 promises the unit-weighted profit beside every result**; the report omits it, and E1 does not say in words that capacity never stops paying within 15% | Low | Add both |
| 7 | **`reports/baselines.*` were regenerated on Linux.** Only reason statistics changed and the check reproduces, but the Mac must confirm | Low | In the owner's Mac run |

Three concerns checked and **cleared**:
- **Review cost per file instead of per unit of principal:** the band still prefers large loans (1.9× the average
  amount) and earns the same (+15.7% lift against +15.7%). The placeholder's form does not matter.
- **Hidden groups other than the bureau group leading a decline:** only 0.03% of declines (household 0.02%,
  identity-document date 0.01%), against 5.3% for the bureau group. D116 covers what matters; every decline still has
  four shown reasons.
- **The in-sample D53 flag:** 5.3% of declines out of fold, against 5.6% on validation with out-of-sample SHAP values.
  The flag does not depend on whether the model saw the row.

## Decisions (manager; amend ADR 0012, written before any of them is run)

### D123 — E3b: where in the band do reviewers add value?

1. Report the band's gain split into the **approve side** (files the cutoff would approve) and the **decline side**,
   in E1, E3 and the policy table.
2. **Risk-dependent catch rate:** e(p) = 30% × min(1, p / break-even). Reviewers catch as assumed at the cutoff, and
   proportionally less in files the model rates safer. The band is re-chosen and re-valued under e(p).
3. **Planning value for false declines:** also report f = 5%.
4. **Rule, fixed now:** if the band re-chosen under e(p) keeps at least half of its value at 5% capacity (+0.83 per
   1,000 or more), it replaces D113's band as the primary band: it is the more conservative of the two, and it can
   only move files towards the cutoff. If it keeps less than half, the band is reported as a **bet** (D115), and the
   owner decides whether to keep it.
5. **Expected before running:** the band moves towards the cutoff and keeps more than half its value.

### D124 — How gates are judged

- **Point estimates decide; intervals are reported beside them.** This is how Phases 4–6 judged every gate. For age,
  ≥ 0.8 passes, 0.75–0.8 is D98's fallback, and below 0.75 fails.
- **The decline cap** is enforced by the cutoff chosen out of fold. On validation and test it is judged as at most
  the cap + 0.5 points, which allows for sampling (about ±0.3 points on 46,000 applicants) and the 0.13-point
  prediction shift (D93). Anything above that is reported as a gap, never fixed by moving the cutoff.

### D125 — Caches are keyed by their inputs

`oof_results.json` stores a hash of `configs/economics.yaml`, `configs/phase7.yaml`, `configs/reason_codes.yaml` and
the model file's fingerprint. A mismatch recomputes. The D53 SHAP cache is keyed by the model file. A test changes the
economics and checks that the result changes.

### D126 — The reasons gate is built for the finished system

On validation and test: exact SHAP values for every decline, including reviewer declines. Every decline must cite at
least one shown, named group, and none may cite a hidden group. Also reported: the D53 share, and top-reason stability
across the five seeds.

### D127 — E5 benchmarks, fixed now

On the test fold, beside the frozen system:
- approving everyone;
- the stage C scorecard at its own break-even, with the same capacity and band rule applied to its own PDs;
- LightGBM C with the frozen policy settings.

Lifts use paired bootstrap intervals. The D118 check runs on validation only.

## The plan: how we finish Phase 7 together

**O** = owner, **E** = engineer (Claude), **M** = manager (Claude). A step starts only when the one before it is done.
Each ✋ marks a point where the next role needs something from you.

| # | Step | Who | What "done" means |
| --- | --- | --- | --- |
| 1 | **Fix and extend** the tools: cache keys (D125); band split, unit profit and the E1 sentence (findings 1, 6); E3b (D123); gate conventions in `metrics.gates` (D124); tests for each | E | Tests and lint pass; `make policy` and `check-reports decision_policy` reproduce |
| 2 | **Run E3b** and regenerate `reports/decision_policy.md`; write the band's verdict by D123's rule | E | Report section with the split, e(p) and f = 5%; verdict stated |
| 3 | ✋ **Mac run and first commit:** delete `data/models/phase7/`, then `make policy`, `make evaluate ARGS=--no-mlflow`, `check-reports` (baselines, experiments, evaluation, decision_policy), tests; commit and push the branch. Also H1 (backup) and H2 (CI) | O | Commit on `feature/phase7-policy`; CI green; all four reports reproduce on the Mac |
| 4 | ✋ **Owner decisions (D122 + D123):** the decline cap, review capacity, D53 handling, D13 sign-off, a planning value for false declines, and, if E3b calls the band a bet, keep it or drop it | O | Answers recorded in ADR 0012 and the decision log |
| 5 | **Freeze the policy:** `frozen_policy` in `configs/phase7.yaml` (cutoff, capacity, band threshold, catch-rate model, D53 rule, cap) with its fingerprint; the result table for validation and test written, empty, before validation is read | E | Config committed; `docs/19_phase7_preregistered_results.md` |
| 6 | **Build and run the validation confirmation:** the same measures, D119 gates as D124, the reasons gate (D126), out of fold beside validation, the f sensitivity, and the D118 check | E | `reports/decision_policy.md` §11 filled; the D118 verdict |
| 7 | ✋ **Go / no-go for the test fold:** a review of step 6. A gap is explained, never tuned | M (with O) | A written go, or the reason for no-go |
| 8 | **Build E5 behind the guard** (D127), rehearsed on a training-fold sample posing as test, as Phase 6 did (D103) | E | Rehearsal runs end to end; tests |
| 9 | ✋ **The single look:** `make policy-test` on the Mac | O | `reports/test_result.json` and the E5 table; the guard refuses a second run |
| 10 | **Write up:** model card (policy, test result, which age gate applied and why), Phase 7 report, README, decision log; `check-reports` | E | Documents committed |
| 11 | **Closing review**, then the pull request, merge and `phase-7` tag | M, then O | Review written; merged to `main` |

Roughly: steps 1–2 take one session; 3–4 are yours, about an hour plus decision time; 5–8 take one or two sessions;
9 takes minutes; 10–11 take one session.

## Risks

| Risk | Mitigation |
| --- | --- |
| The band's value shrinks under E3b, and the +14.5% headline falls towards +13% | Decided by D123's rule before running; even without a band, the policy clears +10% (two-way at the cap: +12.7%) |
| The age ratio lands either side of 0.8 by chance (0.797 out of fold) | Both outcomes are pre-registered (D98, D119, D124); the model card states which gate applied |
| Owner decisions take long and the branch drifts | Step 3 commits the work as it stands before the decisions |
| The test result shows a gap from validation | Reported with a search for its cause; there is no second look (D92) |
