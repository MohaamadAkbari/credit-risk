# P01 Credit Default Risk — Manager Review of Phase 3 (data pipeline and features)

*2 December 2026. Reviewed on `main` at `b05c96b` (Phase 3 merged as pull request #1): `reports/features.md`, every
module in `src/credit_risk/data/` and `src/credit_risk/features/`, the tests, the Makefile, the CI workflow and the
three manifests. Re-run in a clean environment (Python 3, pandas 2.3.3, scikit-learn 1.7.2). Every new number below
comes from that re-run; anything that uses the label uses the **training fold only**.*

## Verdict

Phase 3 is in good shape and **Phase 4 can start**. The pipeline is reproducible, the leakage rules are enforced by
code and tests rather than by care, and the split cannot change silently. I found **no leak and no High finding**.

Four Medium findings should be settled during Phase 4, because they affect what the baselines are built on or what
later phases can do:

1. **The pipeline only builds features for `application_train`.** There is no way yet to build them for Kaggle's test
   file (Phase 9 drift) or for one new application (Phase 8 `/score`).
2. **"Running loans" misses every open revolving loan** (credit cards and credit lines), so the feature is wrong for
   19% of training applicants.
3. **Half of the features carry almost no single-feature signal**, and no rule yet says which ones the scorecard uses.
4. **The Phase 2 analysis looked at outcomes in what is now the test fold.** No model has seen it, but this should
   be stated, and from now on only the training fold may be used for anything that looks at outcomes.

## What was re-run

| Check | Result |
| --- | --- |
| Unit tests (`make test`) | 62 pass |
| Lint (`make lint`) | Clean |
| Data checks (`make validate`) | 8 tables, 58,489,893 rows: 0 rule failures, 0 differences from the recorded release; 2 known exceptions noted (17 bureau rows, one region rating of −1 in Kaggle's test file) |
| Split rebuilt from the data | Identical to `configs/split_manifest.json` for all three folds, and to `data/processed/split.parquet` |
| Feature fingerprints (`make verify`) | All 4 tables match `configs/feature_manifest.json` |
| Full feature rebuild | Not re-run: it peaks at 3.3 GB and the review machine has 3 GB (see finding 9) |

## How the features were found

The features were **designed by hand**, not generated or selected automatically. Three sources fed them:

1. **The leakage table decides what may be used.** For the main table, stage A takes every column the leakage table
   allows at stage A, minus deliberate drops: 7 near-constant flags, 28 building-statistics duplicates, 2 more
   duplicates (D52). The 7 bureau-derived columns wait for stage B (D50). Hour and weekday are excluded (D51).
2. **Standard credit-risk families** for the related tables, one row per applicant:

   | Family | Question it answers | Examples |
   | --- | --- | --- |
   | Affordability | Can the applicant carry this loan? | credit/income, annuity/income, term, income per person |
   | Exposure | How much do they already owe? | active bureau debt and its ratio to credit, running loans, card balance and limit |
   | Delinquency history | Have they paid late before, and how badly? | worst days past due ever and in 12 months, late-instalment share, unpaid instalments |
   | Recency and velocity | Are they suddenly seeking credit? | bureau credits opened in 7 / 90 days, applications in the last 30 days |
   | Lender's past view | What did Home Credit decide before? | refused share, days since last refusal, reject reasons |
   | Utilisation | How stretched are their cards? | utilisation mean and latest, payments below the minimum |

3. **The Phase 2 findings:** placeholder codes become missing values plus flags (D55), process columns such as the
   application hour are left out (D51), and missing values are kept as information (D39).

The pipeline uses no outcome to build or choose a feature. Its only outcome-based step, feature shapes (D57), runs
on the training fold. (A few Phase 2 choices did look at outcomes on the whole file; see finding 4.) This is the right default for leakage. The cost is that the set is a first guess: Phase 5's ablation
(stage A → B → C) shows which blocks pay for themselves.

| Block | Stage | Features | Applicants with source rows |
| --- | --- | --- | --- |
| application | A | 83 | 307,511 |
| application_bureau | B | 10 | 307,511 |
| bureau + bureau_balance | B | 23 | 263,490 |
| previous applications | C | 17 | 291,057 |
| instalments | C | 8 | 291,643 |
| POS / cash months | C | 6 | 289,444 |
| credit-card months | C | 10 | 86,905 |
| **Total** | | **157** (A 83, B 116, C 157) | |

## Findings

| # | Severity | Finding | Affects | Action |
| --- | --- | --- | --- | --- |
| 1 | Medium | Features can only be built for `application_train` | Phase 8 serving, Phase 9 drift (D41) | Make the source table a parameter |
| 2 | Medium | "Running loans" misses all open revolving loans | `PREV_RUNNING_COUNT`, `PREV_RUNNING_ANNUITY_SUM`, reason codes | Fix the definition; check the effect |
| 3 | Medium | 71 of 143 numeric features have single-feature ROC-AUC below 0.52; no selection rule | Phase 4 scorecard | Decide a training-fold selection rule in Phase 4 |
| 4 | Medium | Phase 2 analysis used outcomes of the whole file, including today's test fold | Locked test set (D20) | Record it as a limit; training-fold-only rule from now on |
| 5 | Low | Bureau month 0 (the application month) is included; the planned ablation had not been run | D37 | **Closed by this review:** it adds almost nothing |
| 6 | Low | 65% of applicants with a bureau record have no monthly bureau history | Bureau delinquency features | Record it in the features report |
| 7 | Low | One redundant pair is not grouped for reason codes | `configs/reason_codes.yaml` | Group it |
| 8 | Low | One bureau amount ignores the currency rule | `BUR_MAX_OVERDUE_MAX`, D48 | Apply the rule |
| 9 | Low | No lock file; peak memory 3.3 GB on a 4 GB target | Reproducibility | Add a lock file; watch memory |
| 10 | — | The owner's 2 December decision on the no-credit-history reason is not yet in the configuration | D53, `configs/reason_codes.yaml` | Apply it |

## Details

### 1. Features only for `application_train` (Medium)

`application.build`, `application.build_bureau`, `audit.build` and `build.build_all` all name `application_train`
directly. That is fine for training, but two later phases need more:

- **Phase 9** uses Kaggle's test file as the shifted population (D41). Its features cannot be built today.
- **Phase 8** must score one new application through the same code as training. That is the reason the plan asks
  for "one code path". The functions themselves take a data frame and would work, but the builders only read the
  training file.

**Action.** Add a `--table` option (`application_train` or `application_test`) and an output name per table. Keep the
manifest per table. Fixing this now costs little; finding it in Phase 8 would force a rewrite under time pressure.

### 2. Running loans miss revolving loans (Medium)

`previous.py` counts a loan as running when it was approved, has no real last-due date, and its planned last due
date is in the future. Revolving loans have **no planned last-due date** (365243, recoded to missing), so the test
`DAYS_LAST_DUE_1ST_VERSION > 0` is false for all of them.

| Approved earlier loans still open (last due = 365243) | Open | Counted as running |
| --- | --- | --- |
| Cash loans | 69,836 | 69,300 |
| Consumer loans | 71,635 | 70,419 |
| Revolving loans | 69,750 | **0** |

On the training fold, **41,601 of 215,251 applicants (19%)** would get a different running-loan count under the
simpler rule "approved and last due = 365243". In the other direction, 7,264 loans counted as running were approved
but never started.

The single-feature signal is weak either way (ROC-AUC 0.504 now, 0.512 corrected), so the model will barely notice.
The real cost is meaning: as written, "running loans" would mislead a reviewer or a reason code. The credit-card
block covers card balances, but only for Home Credit's own cards.

**Action.** Count a loan as running when it was approved and its last due date is 365243 (not yet ended), whatever
the product. Check the approved-but-never-started loans separately: about half of the open revolving loans have no
first due date, which may simply mean an unused card. Add a unit test with a revolving loan.

### 3. Many weak features and no selection rule (Medium)

On the training fold, 71 of 143 numeric stage C features have a single-feature ROC-AUC below 0.52. Twenty-four are
missing for more than half of applicants, led by the card block (72–79%), the monthly bureau history (70–72%) and
building statistics (68–70%). The feature-shapes table says the same thing: 84 of 157 have information value below
0.02.

Gradient boosting copes with weak inputs. A **WoE scorecard** does not: it needs a short, stable list. Phase 4 will
otherwise pick its inputs by hand after seeing validation results.

**Action.** Before building the scorecard, write the selection rule into the decision log, for example: IV at least
0.02 on the training fold, one feature per reason-code group, and a cap on the count. Report how many features each
stage keeps.

### 4. Outcomes in the test fold were looked at (Medium)

The split was created in Phase 3. The Phase 2 notebook, `scripts/preliminary_check.py` and most of
`scripts/phase2_review_checks.py` computed default rates on all 307,511 applications, so they include the
46,127 that are now the test fold. Several choices used those numbers: the amount and term pattern (D54), keeping the
`EXT_SOURCE_2` tail at 43.6% default (D55), and excluding the application hour (D51).

This is common practice and the effect is likely small: the choices are coarse and no model has been fitted on the
test fold. But the test set is meant to be untouched, and a reviewer will ask.

**Action.** State it in `data/README.md` and in the eventual evaluation report. Add a rule to the decision log: from
Phase 4 on, any analysis that looks at outcomes uses the training fold, or the validation fold for model selection,
never the test fold.

### 5. Bureau month 0 (Low; closed)

D37 allows the application month in `bureau_balance` (610,965 rows at month 0) and plans an ablation with month −1.
I ran the ablation on the training fold:

| Feature | ROC-AUC, months ≤ 0 | ROC-AUC, months ≤ −1 | Applicants whose value changes |
| --- | --- | --- | --- |
| Worst days past due, ever | 0.5428 | 0.5412 | 1,124 |
| Worst days past due, 12 months | 0.5431 | 0.5406 | 1,894 |
| Share of late months | 0.5536 | 0.5519 | 39,100 |

Month 0 adds about 0.002 of ROC-AUC, so there is **no sign of a leak** through it. Keep month 0 as decided. Phase 5
can still run the full-model ablation, but it is no longer a risk.

### 6. Most bureau records have no monthly history (Low)

Of the 263,490 applicants with a bureau record, **171,259 (65%)** have no rows in `bureau_balance`. For them the
"worst days past due" features are missing and `BB_MONTHS_COUNT` is 0. This is a property of the data, not a bug,
and the D44 rule handles it correctly. It does mean the monthly bureau delinquency signal covers about a third of
bureau applicants. Add one line to the features report.

### 7. A redundant pair outside the reason-code groups (Low)

Only two pairs of stage C features correlate at 0.95 or more: `AMT_CREDIT` / `AMT_GOODS_PRICE` (0.987, already in one
reason-code group) and `PREV_APPROVED_COUNT` / `POS_LOAN_COUNT` (0.952, **not grouped**). Ungrouped features are their
own group, so one cause, the number of earlier Home Credit loans, could fill two of the four reason slots. Put them in
one group.

### 8. Currency rule not applied to one amount (Low)

D48 sums bureau amounts in the main currency only. `BUR_AMT_OVERDUE_SUM` follows it; `BUR_MAX_OVERDUE_MAX`
(from `AMT_CREDIT_MAX_OVERDUE`) does not. It affects 0.1% of rows, but the rule should hold everywhere.

### 9. Reproducibility at the edges (Low)

- `pyproject.toml` gives minimum versions only, and there is no lock file (the plan asks for `uv.lock`). The
  fingerprints matched under pandas 2.3.3. A future pandas could change the content hash, and `load_stage` would
  then refuse good tables. A lock file removes the risk.
- The feature build peaks at 3.3 GB, close to the 4 GB target machine. Stage C cannot grow much without chunked or
  DuckDB aggregation, as the features report already says.

### 10. Owner decision on the no-credit-history reason (open)

On 2 December the owner decided that "No or limited credit-bureau history" is **never** given as a decline
reason. `configs/reason_codes.yaml`, `configs/economics.yaml`, D53 and the features report still say it may be
given once. The bureau group should move to `hidden`: it still counts in the score but never appears as a reason.
Phase 7 then needs a rule for declines whose score comes mainly from missing bureau history, for example sending
them to review, which ties in with experiment E7.

## What Phase 3 got right

- **Leakage rules are structural.** Each module declares the columns it reads, the loader reads nothing else, and a
  test checks each declaration against the leakage table, including stage order. `EXT_SOURCE_3` cannot slip back
  into stage A.
- **The test set cannot change silently.** The split is by person, fingerprinted, refuses to change without
  `--relock`, and rebuilds identically.
- **Checks come before building.** `make validate` checks both rules and the exact release, and found a real problem
  the EDA had missed (the −1 region rating).
- **Results can be traced.** Content fingerprints tie every later result to the exact feature tables.
- **Missing values are handled on purpose.** No rows means 0 for counts and sums, but missing for ratios and
  maxima (D44), and this is tested.
- **Protected attributes are kept out of the model** in a separate audit table, and a test checks it.

## Before Phase 4 uses the features

| Must | Should | Can wait |
| --- | --- | --- |
| Feature selection rule for the scorecard (3) | Fix running loans (2) and rebuild, then commit the new manifest | `--table` option (1), before Phase 8 |
| Training-fold-only rule recorded (4) | Group the redundant pair (7); currency rule (8) | Lock file (9) |
| Owner's reason-code decision applied (10) | Note bureau coverage (6) | |

## Resolution (2 December 2026)

| # | Status | What was done | Where |
| --- | --- | --- | --- |
| 1 | Deferred (owner) | The owner decided to keep working on the training file only; building features for Kaggle's test file and for single applications waits for Phase 8 | D64 |
| 2 | Fixed | Running loans count every approved loan not yet ended, open credit lines included (59,356 applicants change); unit test added; features rebuilt | `credit_risk.features.previous`, senior review |
| 3 | Rule written | Scorecard features chosen per stage by a fixed rule on the training fold: 20 per stage. Redundancy is checked two ways, because WoE correlation alone missed loan amount and goods price (rank r 0.98, WoE r 0.68). The senior review added the no-record rule and evidence for the cap | D62, D67, ADR 0004, `make select` |
| 4 | Recorded | Training-fold-only rule; the Phase 2 analysis noted as a limit in the data card | D63, `data/README.md` |
| 5 | Closed | Ablation in this review | — |
| 6 | Fixed | Noted in the features report (92,231 of 263,490 bureau applicants have monthly history) | `reports/features.md` |
| 7 | Fixed | `PREV_APPROVED_COUNT` and `POS_LOAN_COUNT` share the reason "Number of earlier loans with us" | `configs/reason_codes.yaml` |
| 8 | Fixed | `BUR_MAX_OVERDUE_MAX` uses the main currency only (114 applicants change) | `credit_risk.features.bureau` |
| 9 | Open | No lock file yet | Decision log, open items |
| 10 | Done | The bureau group counts in the score but is never shown; the owner later added that bureau history can be a feature (`BUR_NO_RECORD`) and that external-score values give a reason | D53, D66, D67, `tests/test_reason_codes.py` |

Also added: a **feature dictionary** for all 158 features (D65). A senior review of this work followed the same day:
`docs/06_senior_review_phase4_prep.md`. Tests: 74 pass. Lint is clean.
