# P01 Credit Default Risk — manager review of Phase 10 step 5a, and the step 5b brief

*15 December 2026. Reviewed: `d149b7b` (pushed), `reports/challenger_5a.md`, `configs/challenger.yaml`, D327–D331.
Decisions D332–D337.*

## Verdict

**Step 5a is accepted (D332).** The challenger's policy is in git before anything reads it on validation. The Mac's
fingerprint `1f5cf5e7` equals the VM's, so the SHAP-based review flags did not flip between platforms. The report
reproduces, and the tree is clean and pushed. D327–D331 are accepted as proposed.

## Findings

| # | Finding | Decision |
| --- | --- | --- |
| 1 | **D327 worked.** The refit kept its fold models and reproduced the stored champion bit for bit (out-of-fold and validation PDs, 4,146 rounds), so they are the folds behind the stored out-of-fold predictions. Phase 6 dropping them was reasonable then; D292 and D293 assumed otherwise without checking. The lesson stands for step 8's limitations: a diagnostic designed on files nobody had opened | D332 |
| 2 | **The thin-file SD (0.0050) is measured on Phase 7's own resamples,** proved by reproducing its three stored intervals exactly. R5.2's null pass probability is 0.9999 | D332 |
| 3 | **The 1.157 → 1.161 correction is right and is now the comparator.** R5.1 reports the challenger beside 1.161 [1.068, 1.254] | D333 |
| 4 | **The D202 reading is right, but the report's binary rule says less than the data.** "Both show the gap" rests on a fold-mean lower bound of 1.008. I checked the difference directly with a paired bootstrap over validation applicants (1,000 resamples, the refit's fold models): final minus fold mean is **+0.059 [−0.013, +0.136]** in (0.14, 0.18], **−0.007 [−0.048, +0.032]** in (0.14, 0.22], and −0.002 [−0.018, +0.014] in (0.10, 0.30]. Overall O/E is 1.017 and 1.019. So the refit did not cause D202. The excess in the narrow band is offset in the next one (the final model's 0.936 in (0.18, 0.22]), which is the signature of an interval chosen after looking. A mild shared under-prediction remains, about 6–7% in (0.14, 0.22] for both models, against about 1.00 out of fold | D334 |
| 5 | Nit: the policy table shows "-" for the champion's out-of-fold declined and reviewed shares; Phase 7's `oof_results.json` has them. Fill them in 5b's report | D336 |

## Decisions

| ID | Decision |
| --- | --- |
| D332 | **Step 5a accepted; D327–D331 accepted.** The fold-model refit (D327) is the source of D292's fold models; the policy committed from the Mac (D328) equals the VM's; the thin-file SD 0.0050 and R5.2 0.9999 (D329); the corrected 1.161 (D330); the VM environment (D331) |
| D333 | **R5.1's comparator is 1.161 [1.068, 1.254]** (D330), and the ADR's R5.1 row is annotated. The row stays reported, not judged |
| D334 | **D202 is closed as selection plus a mild shared under-prediction, not the refit.** It is recorded with the paired difference (finding 4) in `docs/limitations.md` at step 8 and in D284's retraining notes. No action in Phase 10. The engineer adds the paired difference (final minus fold mean, the three band sets, 1,000 resamples, seed 42) to `reports/challenger_5a.md` so that the record carries it, not only this review |
| D335 | **Step 5b reads the challenger on validation once, under the brief below** |
| D336 | **5b's report sets the two systems side by side,** the champion's out-of-fold shares included |
| D337 | **Nothing is registered in 5b** (as D323). Whether and how the challenger is packaged for shadow scoring (step 6; the served bundle is CatBoost-only, D133) is step 6's question |

## Step 5b brief (D285, D290, D335)

**What is read:** the challenger's stored validation PDs (`xgb_C.pkl`, seed 42), its SHAP values on validation
(computed on the Mac), and the committed policy. Nothing else is new: the champion's validation reading is Phase 7's.
The test fold stays closed.

**Guard.** `make challenger-5b` refuses if:
- the tree is dirty;
- `configs/challenger.yaml` is not in HEAD's history;
- the retrain policy stage does not reproduce its fingerprint.

The results record the commit they ran at. A rerun may only reproduce them (`check-reports`); it never replaces them.

**Rows (pre-registered, ADR 0015 D289; judged by D124's point estimates, intervals reported):**

| Row | Measure |
| --- | --- |
| R5.1 | The challenger's O/E in (0.14, 0.18] on validation with its interval, beside 1.161 [1.068, 1.254]. Reported, not judged; the other three bands are reported too |
| R5.2 | Phase 7's `confirm.measure` with the committed challenger policy: every D119 gate (D284). Null pass probability 0.9999 |
| R5.3 | Paired on validation, challenger minus champion, each system under its own committed policy (three-way, with its D53 flags): profit (lift) difference ≥ 0 and age ratio among repayers difference ≥ 0, with paired bootstrap intervals (Phase 7's seed and resamples). Null pass probabilities 0.988 and 0.991 |

**Also reported, never judged:** both systems' decline and review rates on validation (they are set out of fold, so
they need not match), default among auto-approved, the thin-file and gender ratios, and the challenger's age ratio
≥ 0.80 (null 0.917). Also how many applicants the two systems decide differently, by route. That count is a preview
of step 6's disagreement share, labelled as validation, not shadow.

**D290's first two conditions are judged here** (R5.2 passes; both R5.3 point estimates ≥ 0). The third (a test
design within the owner's horizon) is step 8's. Every summary states D285's line: R5.2 and R5.3 re-read the fold D118
already read; they can show the challenger is not worse, not that it is better.

**On the VM** the engineer builds and tests 5b against a scratch copy, **without reading the challenger's validation
predictions**: test it with the champion as a stand-in for the challenger, or with synthetic data. The one real read
is the owner's run on the Mac.

**Done when:** `reports/challenger_5b.md` is committed from the Mac, reproduces in `check-reports`, and R5.1–R5.3 and
D290's first two conditions are recorded in the decision log.

## Instructions

**Owner:** nothing to run now. When the engineer hands over 5b:

```bash
make lint && make test
make challenger-5b            # the one read of the challenger on validation
make check-reports ARGS="challenger_5b challenger_5a"
git add docs/ reports/challenger_5b.* src/ tests/ Makefile scripts/
git commit -m "Phase 10 step 5b: the challenger on validation (R5.1-R5.3)"
git push
```

Do not run `make challenger-5b` on an uncommitted tree; the guard refuses it.

**Engineer:**
1. D334 (the paired difference into the 5a report) and D336, in the same hand-over as 5b.
2. Step 5b under the brief, with tests that never read the challenger's validation predictions, and `-rs` (D321).
3. The ADR's R5.1 row annotated with 1.161 (D333).
