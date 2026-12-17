# P01 Credit Default Risk — Manager's review of the Phase 10 plan (ADR 0015)

*15 December 2026. Manager. Reviewed: commit `5b46438` (ADR 0015, D280–D290, `scripts/adr0015_null_probabilities.py`)
against the brief `docs/47` and the record. Checked myself: the out-of-fold predictions stored in
`data/models/phase6/cat_C.pkl` and `xgb_C.pkl` (training fold only; no challenger prediction on validation was read).*

## Verdict

**ADR 0015 is accepted with amendments D291–D297.** Steps 2–4 can start now. Step 5 starts only after D292 and D294
are written into the ADR.

The plan's structure is right:
- the champion and the closed test fold are protected;
- steps 2–4 have deterministic gates that reproduce stored results;
- every probabilistic row states its null probability (D278);
- the conclusion is fixed before the data is read.

Moving the shadow out of the service (D286) is also right.

Two things are wrong, and both are in the challenger part. Each would have produced a phase that looked rigorous and
answered nothing.

## Findings

**1. The recalibration in D285 cannot fix D202, because the under-prediction does not exist out of fold.** In PD (0.14, 0.18]:

| Model | Files (out of fold) | Observed | Predicted | O/E [95%] |
| --- | --- | --- | --- | --- |
| CatBoost C (champion) | 10,983 | 15.82% | 15.84% | **0.999** [0.956, 1.042] |
| XGBoost C (challenger) | 10,876 | 16.04% | 15.85% | **1.012** [0.968, 1.056] |

The champion's five CV folds read 0.95–1.04. On validation the same champion reads 1.157 (D202). A map fitted out of
fold is therefore close to the identity in this band.

As a result, R5.1 no longer tests "recalibration works". It tests whether the challenger shows D202's gap on
validation. If the gap is real, R5.1 fails with probability 0.86, its own power line. Its 0.934 rests on a premise the
stored data contradicts.

Two explanations remain for D202, and Phase 10 should tell them apart, not paper over them:

- **Selection.** The interval was chosen after looking at validation (D202). The gap is 3.3 standard errors, which is
  large for selection alone, but not impossible.
- **The final refit.** The served model was refit on the whole training fold, while the out-of-fold predictions come
  from the five fold models. The refit could predict differently on new applicants.

**2. The A/B test in D290 cannot finish.** This is a rough estimate from the record's own numbers; step 8 must redo it
properly:
- D118's effect is +0.73% of approve-all profit, about 0.48 per 1,000 of principal.
- The per-loan SD is about 164 per 1,000.
- A whole-traffic A/B then needs about **1.9 million applications per arm: 36 years** at D175's 2,000 a week.

Randomising only the files where the two policies disagree is far better. At a 2–5% disagreement share, it takes
**2–5 years of enrolment, plus the 12-month outcome wait**.

D290's "run the A/B test" would therefore recommend an experiment that cannot be run. The rule needs a feasibility
condition, and the iteration plan must say plainly if no design fits.

**3. D286's first reason is not established.** On the Mac, XGBoost takes 9.1 MB, so "it does not fit in 16 MB" is
unproven for the image; the Linux wheel's size was not checked. The decision stands on its other reasons: no latency
in the request path, the champion's code untouched, and the log holds every input. Reword it.

**4. Step 5a's "out-of-fold fits" already exist.** `xgb_C.pkl` holds XGBoost C's 215,251 out-of-fold predictions and
its five fold models from Phase 6. Do not refit: a refit could drift from the model D118 compared.

**5. S5 needs a rule for when no strength reaches 0.95** (D287). Restricting draws to above-median under-25s may not
move the 13-week ratio enough even at 100%.

**6. Smaller points:**
- R5.2's thin-file SD is assumed (0.006). Take it from the champion's validation reading, which is already read.
- R4.1's "about 0.95" is acceptable as an engineering expectation, since the Mac is the reference environment (D104).
- O5 is the owner's to sign. I recommend yes: deferring one applicant whose bureau data the caller knows is missing
  is not the pause D255 rejected.

**7. Step 0 is still open.** The branch `feature/phase9-monitoring` is still on GitHub and the Mac, and D279 is not
written. The cloud VM's disk is 95% full, which blocks the engineer's environment there.

## Decisions

| ID | Decision | Status |
| --- | --- | --- |
| D291 | **ADR 0015 accepted with D292–D297.** Steps 2–4 proceed as written | Accepted (manager, 15 Dec) |
| D292 | **D285 amended: no recalibration of the challenger.** The challenger is XGBoost C as stored, with the policy set by D128's rule on its stored out-of-fold predictions. **D202 becomes a diagnostic of the champion on validation (already read):** O/E of the final model and of the average of the five fold models in (0.10, 0.14], (0.14, 0.18], (0.18, 0.22] and (0.22, 0.30], with 95% intervals. If the fold models are calibrated where the final model is not, the cause is the refit; it is recorded in `docs/limitations.md` and in D284's retraining notes, and not acted on in Phase 10. **R5.1 is replaced by:** the challenger's validation O/E in (0.14, 0.18], reported with its interval beside the champion's 1.157 | Accepted (manager, 15 Dec) |
| D293 | **Step 5a uses the stored Phase 6 out-of-fold predictions and fold models of `xgb_C.pkl`; no refit.** 5a commits the challenger policy and its fingerprint only | Accepted (manager, 15 Dec) |
| D294 | **D290 amended.** The recommendation is "run the test" only if R5.2 passes, both R5.3 point estimates are at least 0, **and** a design in `docs/iteration_plan.md` reaches 80% power at α = 0.05 within the owner's horizon (O6), measured at 2,000 applications a week plus the 12-month wait. The iteration plan computes both the whole-traffic A/B and the disagreement-only design, using step 6's measured disagreement share. Otherwise: "keep the champion"; the report names which condition failed and states the challenger's validation edge as unverified | Accepted (manager, 15 Dec); O6 owner |
| D295 | **D286's reason reworded:** XGBoost's size in the Linux image is unmeasured (9.1 MB on the Mac); the shadow stays out of the service for latency, separation and because the log holds every input | Accepted (manager, 15 Dec) |
| D296 | **S5's fallback (D287):** if no strength reaches 0.95 on half A, S5 runs at full strength and R7.1 carries its computed probability: rewritten if it is below 0.9, labelled a coin-flip if it is near 0.5 (D278) | Accepted (manager, 15 Dec) |
| D297 | **R5.2's thin-file SD** is taken from the champion's validation bootstrap in 5a, before 5b. **O5:** the manager recommends yes; the owner signs | Accepted (manager, 15 Dec); O5 owner |

## Instructions

**Owner, now:**

1. **Finish step 0.**
   ```bash
   git push origin --delete feature/phase9-monitoring && git branch -d feature/phase9-monitoring
   git branch -r --merged origin/main      # delete the phase3–phase8 branches it lists, the same way
   ```
   Then write D279: the wrong message on `9908dc2` and your Mac check results from D277.
2. **Answer two questions:**
   - **O5:** should `bureau_status = unavailable` get a 503 for that applicant? My recommendation is yes.
   - **O6:** what is the longest test you would run to settle the challenger? My suggestion is 2 years of enrolment
     plus the 12-month wait.
3. **Free the VM's disk:** in the Claude app, Help > Troubleshooting > Free Up Cowork Disk Space.
4. **Commit this review:**
   ```bash
   git add docs/48_manager_review_phase10_plan.md docs/decisions/0015-phase10-plan.md docs/decision_log.md
   git commit -m "Phase 10 plan review: ADR 0015 accepted with D291-D297 (no recalibration; D202 diagnostic; feasible-test condition)"
   git push
   ```

**Engineer, next:**

1. **Fold D292–D297 into ADR 0015's text.** Update D285, D286, D287, D289 (R5.1) and D290, and keep the amendment
   section as the record of what changed. Update `scripts/adr0015_null_probabilities.py` to match: drop R5.1's
   probability.
2. **Then step 2 (outcome feed).** Done when R2.1 and R2.2 hold.

Send me the commit, the `make lint && make test` output and the new decision-log rows.
