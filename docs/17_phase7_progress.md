# P01 Credit Default Risk — Phase 7 progress: the plan, the first results, and the owner's decisions

*5 December 2026. Senior engineer's note at the first stop of Phase 7. Work on `feature/phase7-policy`, uncommitted.
Everything below comes from CatBoost C's **out-of-fold predictions on the training fold** (215,251 applicants), the
set ADR 0012 tunes the policy on. No Phase 7 code has read a validation outcome, and the test fold is untouched (D92).
Full numbers: `reports/decision_policy.md`.*

## Where Phase 7 stands

| Step (ADR 0012) | State |
| --- | --- |
| Housekeeping H3 (README) and H4 (CI comment) from the pre-Phase 7 review | Done |
| Plan: ADR 0012, D111–D122, written before any policy was fitted, with expected results (D121) | Done |
| Every reason group named (D117): 94 features in 15 new groups, 4 of them hidden | Done; a test enforces it |
| `credit_risk.policy`, `configs/phase7.yaml`, `make policy`, `make policy-test` (guard), `check-reports decision_policy` | Done; 23 new tests (186 in all), lint clean |
| E1–E4, E6, E7, D53 cost and the conformal comparison on out-of-fold predictions | Done; all seven expected results held |
| **Owner decisions (D122)** | **Needed now** |
| Validation confirmation, the D105 check (D118), the test-fold scoring code | After the owner decisions |
| The single test-fold read (E5), model card, Phase 7 report | End of Phase 7 |

## What the first results say

1. **The decline cap and the age gate pull the same way, cheaply.** The profit-optimal cutoff is 17.0%, next to the
   16.7% break-even, where 12.1% are declined and the age ratio among repayers is 0.755 [0.744, 0.765]. A 10% cap
   moves the cutoff to 18.7%, costs 0.3 points of lift (+13.0% → +12.7%; paired interval of the change −0.54% to
   −0.05% of profit, so small but real) and lifts the age ratio to **0.801 [0.791, 0.810]**. The pre-Phase 7 review
   feared this trade-off would be expensive; on these predictions it is not.
2. **The review band pays under the placeholders, and its honesty depends on false declines.** A 5% band adds about
   2.5 points of lift (+13.0% → +15.5%). Its break-even catch rate is 6.1% at a 0.3% review cost, so by D115 it is
   **a result** at the primary assumptions. It becomes **a bet** if a review costs 1.0% (e* 15.1%) or if reviewers
   wrongly decline 10% of good applicants (e* 19.5%), and it does **not pay** if they wrongly decline 20%. The
   reviewer's false-decline rate, which ADR 0002 set to zero for simplicity, is the assumption to get a real number for.
3. **The band itself barely moves the age ratio** (0.755 → 0.764 at 5%), and only because reviewers are assumed never
   to decline a good applicant. The cutoff is the lever that matters for age.
4. **D53 costs about 0.7% of profit.** 5.3% of declines (0.64% of applicants) rest mainly on missing bureau history.
   Their mean PD is 30.6% and only a third are worth reviewing on expected value; routing all of them to review uses
   13% of a 5% band and costs 0.55 per 1,000 of principal (lift +15.5% → +14.7%). Phase 6 measured 7.4% of declines
   on validation with the old, finer groups; regenerating its report with the named groups gives 5.6%, because larger
   named groups now outweigh the bureau group more often.
5. **The conformal "unsure" zone is the wrong tool here.** Sized to 5% it sits at PD 7.2–8.5%, where the two classes'
   errors balance, and declines everyone above it: 29% declined, lift +6.1% against +15.5% for the expected-value band.
   The band from D113 is kept, as the formulation report's rule says.
6. **The economics decide the age gate more than the model does.** Across the E2 grid the break-even cutoff runs from
   8% to 26% and the age ratio from 0.46 to 0.91. A term-scaled margin (E6) declines 15.9% and drops the age ratio to
   0.67, because short loans get a lower break-even. If real margins turn out to depend on the term, both the cap and
   the age gate become much harder.
7. **Thin-file applicants (E7) can be helped cheaply.** Sending thin-file applicants within 2.5 points above the cutoff
   to review first raises their approval ratio from 0.937 to 0.966 at a cost of about 0.9% of an average loan per extra
   approval, with no loss of lift at one decimal. It also raises the age ratio (0.764 → 0.776), because thin-file
   applicants skew young: that is a side effect to report, not a reason to choose it (D112).

One more thing worth knowing for Phase 8: scoring the validation features with the saved CatBoost model on Linux
reproduces the Mac's stored predictions to 1.1e-16. Training differs by platform (D89, D104); inference, on this
evidence, does not. The D110 check in Phase 8 should confirm it on the serving platform.

## The owner's decisions (D122), with my recommendation

| Decision | Options | Recommendation | Why |
| --- | --- | --- | --- |
| **Decline cap (D14)** | None (cutoff 16.7%); binding 10% (cutoff about 18.3–18.7%); another value | **Binding at 10%** | Costs 0.3 points of lift, keeps lift well above +10%, and is the only lever that brings the age ratio to about 0.8 without targeting anyone |
| **Review capacity** | 0–15% of applications | **5%** (D11's start value) unless you know the real underwriter headcount | The band pays all the way to 15% with falling marginal value, so the limit is staffing, not economics |
| **D53 handling** | Review bureau-led declines (D116) or decline them with their shown reasons | **Review** | About 0.7% of profit buys an honest explanation for every decline |
| **D13 sign-off** | Default among auto-approved ≤ 6.5% | **Sign** | Every candidate policy sits at 4.9–5.6% |
| **Reviewer false declines** | Keep f = 0 as the primary assumption, or set a planning value | **Keep 0 as primary; ask operations for a figure** | E3 shows the band's verdict turns on it |

*(5 December figures, flat catch rate; superseded by the 6 December update at the end.)* With these choices the
candidate policy is **"three-way + D53, cutoff for a 10% decline rate"**: cutoff 18.3%, 5%
band, lift +14.5% [+13.8%, +15.3%], 10.0% declined, default among auto-approved 5.1%, thin-file ratio 0.94, age ratio
0.797 [0.787, 0.806]. That is just under 0.8 on out-of-fold predictions, so D98's 0.75 fallback would apply if it held
on the test fold. Validation's age ratio ran higher than out of fold at the break-even (0.773 against 0.755), so the
confirmation may land above 0.8. Whichever way it lands, that is reported, not tuned for (D111, D119). If you would
rather put the age gate first, the two-way policy at the 10% cap reaches 0.801 and gives up the band's 1.8 points.

## Steps for the owner on the Mac (reference environment, D104)

```bash
git checkout feature/phase7-policy
.venv-lock/bin/python -m pytest -q && .venv-lock/bin/python -m ruff check src scripts tests
make evaluate PY=.venv-lock/bin/python ARGS=--no-mlflow     # reason statistics change with the new groups (D117)
make policy PY=.venv-lock/bin/python                          # regenerates reports/decision_policy.* on the Mac
make check-reports PY=.venv-lock/bin/python ARGS="baselines experiments evaluation decision_policy"
git add -A && git commit -m "Phase 7: plan (ADR 0012), named reason groups, decision-policy experiments on out-of-fold predictions"
git push -u origin feature/phase7-policy
```

- `reports/baselines.*` were regenerated here: the difference from `main` is in the reason statistics only, and the
  check reproduces. `reports/evaluation.*` must be regenerated on the Mac, because it records the environment. A dry
  run here, into a scratch folder, changed only the environment line and the reason statistics: bureau-led declines
  7.4% → 5.6%, education "would be cited" 0.1% → 1.5% (fewer shown groups now compete for the four slots; it is still
  never shown, D95), and the top-reason table, now by named group (external scores 74.7%, card use 8.3%, payment
  history 7.2%, ...). The proxy table is unchanged: `credit_risk.evaluate.phase6` now reads the two date features
  straight from the SHAP values, since each sits in a one-feature group.
- Still open from the pre-Phase 7 review: **H1** back up `data/models/` (now also `data/models/phase7/`, the D53 SHAP
  cache), **H2** confirm CI on the Phase 6 merge, and the optional `phase-6` tag.

## Next, once the decisions are in

1. Freeze the policy in `configs/phase7.yaml` (cutoff, capacity, band threshold, D53 rule, the cap).
2. Build and run the validation confirmation: the same measures and gates (D119), out of fold beside validation,
   and the D105 check at an equal decline rate (D118).
3. Build the test-fold scoring behind the existing guard, read the test fold once (E5), and write the model card
   update and the Phase 7 report.

## Update, 6 December: steps 1–2 of the manager's plan (`docs/18_manager_review_phase7.md`)

**Step 1: fixes and extensions, all tested** (30 policy tests, 194 in all; lint clean; `check-reports decision_policy` and
`baselines` reproduce):
- **D125, cache keys:** every cached result is now keyed by a hash of the economics, `configs/phase7.yaml`, the reason
  groups, the gates, the model file and the policy code. A change of any of them recomputes, and a test checks this.
  The D53 SHAP cache is named after the model file's fingerprint (`d53_shap_oof_db409737d8a1.parquet`).
- **D123, band split:** every three-way policy and every E1 row now reports the band's files and value below the cutoff
  (approve side) and above it (decline side).
- **D123, E3b:** a `catch_model` setting (`flat`, `risk_scaled`, or `d123`, meaning the rule decides). E3b runs first,
  and its verdict sets the catch model for every other experiment.
- **D124, gate conventions:** gates are judged on point estimates. The decline cap carries a tolerance of 0 out of fold
  and 0.5 points on validation and test (`gates.decline_cap_tolerance`).
- **Finding 6:** the unit-weighted lift now sits beside every amount-weighted one, and E1 says in words that the band
  never stops paying within 15%.

**Step 2: E3b result.** The re-chosen band, valued with the risk-scaled catch rate, keeps **78%** of the flat band's
value (+1.30 against +1.66 per 1,000 of principal; the bar was half). By D123's rule it is now the **primary band**,
and every three-way number in `reports/decision_policy.md` uses it. Both expectations of D123 held: the band moved
towards the cutoff (files below it 86% → 74%, the lowest reviewed PD 4.6% → 8.2%), and it kept more than half its value.

What changes for the owner's choice:

| | Flat band (5 Dec) | Risk-scaled band (now) |
| --- | --- | --- |
| Three-way, break-even, 5% band: lift | +15.5% | **+15.0%** [+14.2%, +15.8%] |
| Same: age ratio among repayers | 0.764 | **0.774** (more of the band now sits above the cutoff, where reviewers approve repayers) |
| Recommended candidate (D53, 10% cap): cutoff / lift | 18.3% / +14.5% | **18.0% / +14.1%** [+13.4%, +14.9%] |
| Same: declined / default auto-approved / age ratio | 10.0% / 5.1% / 0.797 | **10.0% / 5.0% / 0.794** [0.784, 0.803] |
| Break-even catch rate at review cost 0.3%, f = 0 (D115) | 6.1%: a result | **7.5%: a result** |
| Same with 10% false declines | 19.5%: a bet | **20.5%: a bet** |

Two things to note:
- **In the recommended candidate the band earns only +0.83 per 1,000** (+1.19 on the approve side, −0.36 on the decline
  side). The D53 files take capacity first, and with a mean PD of 31% most of them lose money in review. That is the
  price of D53 (about 0.52 per 1,000) made visible.
- **The age ratio rises with capacity under the risk-scaled band** (0.774 at 5%, 0.792 at 10%, 0.810 at 15%), because
  more of the band now sits above the cutoff. That gain rests on reviewers never declining a good applicant
  (0.771 at f = 5%), so it is reported, not counted on (D115).

The recommendations to the owner stand: a binding 10% cap, 5% capacity, review for D53, and sign D13. Steps 3 (Mac
run and commit) and 4 (decisions) are the owner's. For step 3, delete `data/models/phase7/` first: it still holds the
5 December caches, and the Mac should recompute the SHAP values itself (finding 5).

## Update, 6 December: step 6, the validation confirmation

`credit_risk.policy.confirm` applies the frozen policy (D128) to the validation fold. The cutoff and the band's gain
threshold are used as numbers; nothing is tuned. It measures every gate, the reasons gate over all 6,835 files that
can end in a decline (D126), the out-of-fold values beside validation, the false-decline sensitivity, and the D118
check. It runs in `make policy` with a keyed cache, and `check-reports decision_policy` reproduces it. SHAP values
come from Phase 6's Mac-computed validation cache; only the reviewed files below the break-even were added, for the
other four seeds. 36 policy tests, 199 in all.

**Result: every gate passes, and nothing shows a gap from out of fold.** Lift +14.0% [+12.3%, +15.7%], 9.93% declined,
5.1% reviewed, default among auto-approved 5.1%, thin-file ratio 0.940, gender 0.967, **age ratio 0.8003
[0.780, 0.820]: a pass by 0.0003**, and 100% of possible declines with a shown, named reason (none hidden). Four of the
six pre-registered expectations held. The bureau-led share was 0.01 points below its range. **D118 found XGBoost C
better on age at the same decline rate** (+0.014 [+0.003, +0.026]; [+0.001, +0.028] allowing for two comparisons),
and slightly more profitable. Details and both cautions are in `docs/19_phase7_preregistered_results.md`.

Step 7 (go / no-go, manager with owner) has two items to weigh: the age gate on a knife edge, and the D118 finding,
which D105 says is reported, not acted on, unless the owner records a new decision.

## Update, 6 December: step 8, the test-fold code (E5), built and rehearsed

`credit_risk.policy.final` (`make policy-test`) is built to the conditions of `docs/20_phase7_go_no_go.md`:

| Condition | How it is met |
| --- | --- |
| 1. Only `final` reads the test fold, after the guard | `test_fold()` is the only reader, called after `guard()`. The guard checks the frozen policy's fingerprint, the economics, that `reports/test_result.json` does not exist, and that there are **no uncommitted changes**. All of this runs before any data is loaded. Tested; a live run here was correctly refused permission, because the single look is the owner's |
| 2. The same code as validation | `confirm.measure()` was taken out of the validation run and is now used by both. The validation report reproduces after the refactor |
| 3. CatBoost on the test fold | Predictions from the saved seed 42 model, computed at run time on the Mac. D53 flags and the reasons gate come from its exact SHAP values; false declines are reported at 5% and 10% |
| 4. E5 benchmarks (D127) | Approving everyone; the stage C scorecard (refitted on the training fold, deterministic, about 7 s) at its own break-even with a 5% band by its own expected gain; LightGBM C with the frozen cutoff and band threshold and its own SHAP D53 flags. Each against the system, paired |
| 5. The record | `reports/test_result.json` and `.md`: date, policy fingerprint, git commit, environment, every number, and the D119 reading |
| 6. Rehearsal | `make policy-test ARGS=--rehearse`: 46,127 training applicants (the test fold's size, counted only) with out-of-fold predictions; output in `data/models/phase7/rehearsal/`. Runs end to end in about 10 s. Four new tests (the uncommitted-changes refusal, the D119 reading, the E5 benchmarks, two-sample differences); 203 in all |

**Rehearsal result** (training data, so not evidence about the test fold): lift +13.9%, 10.0% declined, age ratio
0.7992 (fallback). The scorecard trails the system by 3.2% [+2.4%, +4.1%]; LightGBM C is level (−0.4%
[−0.9%, +0.1%]). This only shows that the path works.

**For the manager's review (step 8b): D119's gap rule is too strict.** It flags a test value that falls outside
validation's 95% interval, which ignores the test fold's own noise. With equal noise on both folds, each measure is
flagged by chance about 17% of the time; over six measures, about two times in three there is at least one false
"gap". The rehearsal showed one: default among auto-approved 4.82% against [4.84%, 5.28%]. A two-sample test puts that
difference at −0.24 points [−0.55, +0.06], which is not significant.

- I kept D119 as written and added the two-sample difference beside it in the output. Which reading counts is the
  manager's call, and it must be made **before** the test is read. A gap only ever leads to "reported, with a search
  for a cause; no setting changes", so the strict rule costs explanations, not decisions.
- I also corrected one detail in the gap check: default among auto-approved is now measured over the auto-approved
  applicants, not all applicants. Validation's interval for it widens from [4.86%, 5.26%] to [4.84%, 5.28%]. No
  validation reading changes.

**For the owner, at step 9 (after 8b):** commit, so the guard sees a clean tree; then `make policy-test` once on the
Mac. It writes `reports/test_result.*`, which you commit as they are.
