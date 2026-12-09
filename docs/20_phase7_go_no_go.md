# P01 Credit Default Risk — Phase 7 step 7: go / no-go for the test fold

*6 December 2026. Manager's decision with the owner, on the validation confirmation committed in `2679d8d` and
reproduced on the Mac (D104): every number in `reports/decision_policy.md` section 12 matches the cloud run, including
the five-seed reason stability. The pre-registered table: `docs/19_phase7_preregistered_results.md`.*

## Decision

**Go: the frozen policy (D128, fingerprint `a524b440a9fdd01f`) is scored on the test fold once, as it stands.** The test
is read at step 9, on the Mac, by the owner, and only after step 8 meets the conditions below.

**Why:** validation fell in the first row of the pre-registered outcome table. Every gate passes:
- lift +14.0% [+12.3%, +15.7%];
- 9.93% declined;
- default among auto-approved 5.1%;
- thin-file profit and approval ratio pass;
- gender ratio 0.967;
- age ratio 0.8003;
- reasons 100%, none hidden.

No measure shows a gap from out of fold, and no code or data problem was found.

## What was weighed

| Item | Assessment |
| --- | --- |
| **Age ratio 0.8003 [0.780, 0.820]: a pass by 0.0003** | Not a reason to stop. Both sides of 0.8 were pre-registered before validation (D98, D119, D124). A test result of 0.75–0.8 means the fallback gate, stated in the model card; below 0.75 means an owner-signed exception or no release. Nothing may be adjusted towards 0.8 |
| **D118: XGBoost C is better on age at an equal decline rate** (+0.014 [+0.003, +0.026]; [+0.001, +0.028] allowing for two comparisons), and slightly more profitable | **Owner decision (D129): keep CatBoost C, as D105 says.** The model was chosen by a rule fixed before Phase 6's results; switching now would mean choosing on validation results, and would need a refreeze and a new validation run. The difference is small, measured on a two-way policy at one decline rate, and close to zero once the second comparison is allowed for. It is disclosed in the model card and the Phase 7 report. Phase 10's challenger model is where XGBoost C is tested properly |
| The band's value differs between folds: +1.52 per 1,000 on validation, +0.83 out of fold | Within noise for 5% of files. It depends on the placeholder catch rate and false-decline rate; the test reports it, it is not gated |
| Reviewer outcomes are assumed (D113, D123) | Unchanged. With 5% false declines, validation reads lift +13.4% and age 0.798. Reported beside the test result, as D115 requires |

## Conditions for step 8 (the E5 code), fixed before it is written

The test fold has no second look (D92), so the code that reads it is specified now and rehearsed before it runs.

1. **Only `credit_risk.policy.final` reads the test fold, after the guard.** The guard checks that a frozen policy
   exists, that its fingerprint and the economics match, and that `reports/test_result.json` does not exist. It also
   refuses to run with **uncommitted changes**, so the result is tied to a commit.
2. **The same code as validation.** The decisions come from `confirm.apply_frozen`, the metrics from the functions
   behind section 12, and the gates from D119 with D124's conventions (decline cap ≤ 10.5%).
3. **CatBoost on the test fold:** predictions from the saved seed 42 model, computed on the Mac. The D53 flags come
   from that model's exact SHAP values for applicants with PD ≥ 10%. The reasons gate (D126) covers every
   auto-decline and every reviewed file. The false-decline sensitivity is reported at f = 5% and 10%.
4. **E5 benchmarks (D127), each against the system with paired bootstrap intervals:**
   - approving everyone;
   - the stage C scorecard at its own break-even. Its band is the 5% of test applicants with the largest expected
     gain from its own PDs (a capacity rule, because the scorecard has no out-of-fold threshold). It has no D53 rule,
     since it has no SHAP groups;
   - LightGBM C with the frozen cutoff and band threshold, and D53 flags from its own exact SHAP values.
5. **What is recorded:** `reports/test_result.json`, holding the date, the policy fingerprint, the git commit, the
   environment, and every number of the table. The test column of `docs/19_phase7_preregistered_results.md` is filled
   from it, and nothing else in that document changes.
6. **Rehearsal first.** `make policy-test ARGS=--rehearse` runs the whole path on a training-fold sample the size of
   the test fold, with out-of-fold predictions posing as test predictions (as D103 did in Phase 6). Its output goes to
   `data/models/phase7/rehearsal/`, never to `reports/`, and it reads no test data. Unit tests cover the guard,
   including the uncommitted-changes check, and the one-look record.
7. **A short manager review of step 8** before the owner runs step 9.

## Next

| Step | Who | |
| --- | --- | --- |
| 8 | Engineer | Build E5 to the conditions above; rehearse; tests |
| 8b | Manager | Review the step 8 code and the rehearsal output |
| 9 | Owner | `make policy-test` on the Mac, once |
| 10–11 | Engineer, then manager and owner | Model card, Phase 7 report, closing review, pull request, merge, `phase-7` tag |
