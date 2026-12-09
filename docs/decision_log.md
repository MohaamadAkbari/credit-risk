# Decision log

Every decision that shapes the system: what was decided, why, and what else was considered. Larger decisions also
have an architecture decision record in `docs/decisions/`. Other documents cite decisions by ID (D01…).

**Status values**

| Status | Meaning |
| --- | --- |
| Accepted | Agreed by the business owner and in use |
| Provisional | In use; to be re-confirmed before the locked test set is scored |
| Proposed | Waiting for sign-off |
| Deferred | Decided later, at the point stated |
| Assumption | A placeholder value with no real figure behind it; tested by sensitivity experiments, not trusted |

## A. Business problem (Phase 0)

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D01 | **Goal:** approve more applicants with thin credit history without raising losses; maximise expected profit per 1,000 applications | A lender loses either by declining good applicants or approving bad ones; profit captures both | Minimise default rate (shrinks the business); maximise approval rate (ignores losses) | Provisional; measurable form for thin file: D72 |
| D02 | **Three outcomes per application:** auto-approve, auto-decline, manual review | Underwriters can check only some files; the uncertain middle is where they add most value | Approve/decline only; review everything (too costly) | Provisional |
| D03 | **Baselines:** (a) logistic-regression scorecard; (b) approve everyone, the observed status quo, since every row is a granted loan; (c) **a one-rule policy: approve when the external score is at or above a threshold** (added by the owner, 2 Dec; threshold chosen on the training fold) | The system must beat today's practice in money, not only in ML scores; the one-rule policy shows how much of the gain a single number already gives | Compare to a trivial model only | Provisional |
| D04 | **Out of scope for v1:** pricing, credit limits, collections, a full solution to reject inference | One decision per system; reject inference is a research problem of its own | Pricing as a second model | Provisional |
| D05 | **All amounts are a share of loan principal** | The data does not state its currency | Choose a currency | Provisional |

## B. Economic assumptions (ADR 0002)

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D06 | **Margin on a repaid loan: 12% of principal** | Bottom of a 12–18% net-interest-margin range from one public source | 8%, 18% | Assumption (low confidence); tested 8–18% in E2 |
| D07 | **Loss given default: 60%** | Public glossaries give 50–70% and 60–90% for unsecured consumer loans | 50%, 75%, 90% | Assumption (medium confidence); tested 50–90% |
| D08 | **Manual review cost: 0.3% of principal per file** | No consumer-loan figure found | 0.1%, 1.0% | Assumption (low confidence); tested 0.1–1.0% |
| D09 | **Reviewers catch 30% of the defaults in the review band** | Without a value the review band cannot be sized; nothing public found | 0%, 60% | Assumption (very low confidence); tested 0–60% in E3 |
| D10 | **Break-even PD is derived:** margin / (margin + LGD), about 16.7% | The cutoff must come from costs, not from 0.5 | Fixed 0.5; a target approval rate | Provisional |

## C. Review capacity

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D11 | **Review capacity is chosen by experiment:** start at 5% of applications, measure profit for 0–15% (E1) | The right size depends on what a reviewed file is worth, which needs a model to measure | Fix 5% | Accepted |

## D. Targets and guardrails

| ID | Decision | Rationale | Status |
| --- | --- | --- | --- |
| D12 | **Primary target: expected profit at least +10% over approving everyone.** The comparison with the scorecard is reported with a confidence interval, not used as a gate | A preliminary run gains +9 to +11% over approving everyone but only +1.9% over a scorecard-like model (`reports/preliminary_check.md`). **19 Nov:** now measured amount-weighted (D54), where the same run gains +9.2%; the owner re-confirmed the target under this measure | Accepted (re-confirmed amount-weighted, 19 Nov) |
| D13 | Default rate among auto-approved loans at most **6.5%** (portfolio 8.07%) | Profit must not be bought with hidden risk | Accepted (owner, 6 Dec 2026; D128) |
| D14 | **Decline cap of 10%:** whether it overrides the profit-optimal cutoff is decided after experiment E4 | Profit must not be bought by shrinking the business; preliminary cutoff declines 10–11% | Accepted (owner, 6 Dec 2026, after E4 and E6): **binding at 10%** (D128) |
| D15 | **Fairness audit on gender and age band:** approval-rate ratio and approval ratio among people who repay, each at least 0.8. Age bands fixed in D56 | Base default rates differ (men 10.1%, women 7.0%), so two metrics; preliminary gender ratios 0.95 and 0.97. **3 Dec: amended by D73** — the gate is the ratio among people who repay; the plain approval ratio is reported only | Amended by D73 (see D40, D56) |
| D16 | Scoring under **1 second** (p99); four reason codes per decline | The applicant is waiting; adverse decisions must be explained | Proposed (latency: Phase 8) |

## E. ML formulation (Phase 1, ADR 0001)

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D17 | **Primary metric: expected profit**; ROC-AUC, PR-AUC, Brier score and calibration support it | Equal AUC can mean unequal profit; the cutoff is a probability | AUC; accuracy (92% by approving everyone) | Provisional |
| D18 | **Target: `TARGET` (payment difficulty), predicted at the application date** | The label the data provides; the moment of decision | Write-off label (not available) | Provisional |
| D19 | **Calibrated binary classifier, then a separate decision rule** | Policy can change without retraining | One model that outputs the decision | Provisional |
| D20 | **Stratified random 70/15/15 split; test set locked and scored once.** Since 19 Nov the unit is the person, not the application (D49) | No application dates, so no time split; the application ID is not a hidden time order either (default 7.9–8.3% across ID deciles, checked 19 Nov) | Time-based split (impossible) | Provisional |
| D21 | **Leakage rules:** known-at-application check per column; drop related records dated after the application; fit preprocessing on training data only | The most common reason credit models look better on paper than in use | — | Provisional |
| D22 | **Fallback when the model is down:** scorecard, then manual queue; never approve without a score | Production safety | Fail open | Provisional |

## F. Scope and fairness

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D23 | **Gender and age are excluded from model inputs** and kept for fairness monitoring; proxies are tested | Standard practice; exclusion alone is not enough | Use them as inputs | Accepted |
| D24 | **One model for all products**, contract type as an input, results reported per product | Simpler to build and govern | Separate cash and revolving models | Accepted |
| D25 | **Main table first; related tables as a measured ablation** (A application form; B + credit-bureau information; C all). Bureau-derived main-table columns count as B (D50) | Shows what each source adds | All tables from day one | Accepted |
| D26 | **Stretch goals in scope after the core:** survival model, counterfactual explanations | Kept in scope | Defer | Accepted |

## G. Data handling and process

| ID | Decision | Rationale | Status |
| --- | --- | --- | --- |
| D27 | **The data is downloaded by the account holder** under the Kaggle competition rules and never committed | Licence terms | Accepted |
| D28 | **Reports are written for readers with little ML background**, with a glossary | Audience includes business and risk staff | Accepted |
| D29 | **Decisions are recorded as they are made** (this log and `docs/decisions/`) | Auditability | Accepted |
| D30 | **Thin file = no record in the bureau table** (14.3% of applications); approval, default and profit reported for this slice | The goal is about thin-file applicants but the data has no flag | Accepted |
| D31 | **Raw data lives in `data/home-credit-default-risk/`** and is excluded from git | 721 MB zip, 58 million rows | Accepted |
| D32 | **Dates in related tables:** past events are on or before the application; planned end dates may be positive; 365243 means "no date"; bureau rows updated after the application are excluded | Checked against the data | Accepted |
| D33 | **Repository files are the master copy** of every report | One source of truth | Accepted |
| D34 | **One cloud deployment, on AWS** | Matches the deployment plan; account available | Accepted |
| D35 | **A preliminary profit check** (`scripts/preliminary_check.py`) gives first numbers; it is not the official baseline | Replace guesses with data before fixing targets | Accepted |

## H. Data understanding (Phase 2)

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D36 | **Interim layer:** raw CSVs converted to Parquet in `data/interim/` (IDs int32, other numbers float32) by `credit_risk.data.interim`; raw files untouched; features read raw values | 58 million rows do not fit in 4 GB as pandas frames; Parquet loads by column | Chunked CSV reads every time | Accepted |
| D37 | **A leakage verdict for every column** (`configs/feature_availability.csv`, 218 columns). Drop 17 bureau rows updated after the application; allow the two planned end dates; allow `bureau_balance` month 0 with a month ≤ −1 ablation | These are the only positive dates in the data | Drop every positive date (loses 826,995 legitimate planned dates) | Provisional |
| D38 | **Seven columns with undocumented timing are kept** (three external scores, four social-circle counts), marked `review` | Strongest inputs; presented as application-time data. A real deployment must confirm with the provider | Drop them | Provisional |
| D39 | **Missingness is kept as information:** indicator flags and a "missing" category level | Missingness predicts default in both directions | Median or mode filling | Provisional |
| D40 | **Excluding gender and age does not make the model blind to them:** other columns recover gender (ROC-AUC 0.89) and age (R² 0.72). Fairness is judged on outcomes (D15); Phase 6 tests whether removing or constraining the strongest proxies narrows any gap, and at what profit cost. The strongest age proxy, `FLAG_EMP_PHONE`, is in fact **pension status** (it equals the pensioner flag in all but 12 rows), so the Phase 6 question is whether income type may be used | Proxy test in `notebooks/01_eda.ipynb`, sections 7 and 10 | Drop all proxy columns now | Proposed |
| D41 | **Kaggle's `application_test` is not used for evaluation**; it serves as a shifted population for drift tests (features for it deferred, D64). The shift is strong: a model tells it from the training file with ROC-AUC 0.887, mainly through shorter loans (median 16.3 vs 20.0 months), fewer revolving loans (0.9% vs 9.5%) and bureau enquiries recorded in other time buckets | No labels; the locked test set comes from `application_train` (D20) | Ignore it | Provisional |

## I. Data pipeline and features (Phase 3)

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D42 | **Split fixed and fingerprinted:** seed 42, rows sorted by applicant ID before splitting, whole persons per fold (D49), SHA-256 of each fold's IDs in `configs/split_manifest.json`; a rebuild that differs is refused unless `--relock` | The test set must not change silently between experiments | Re-split on every run | Accepted |
| D43 | **Feature modules declare the exact columns they read**, and the loader reads nothing else; a test checks every declared column against the leakage table | Makes the leakage rules structural rather than a matter of care | Review by hand | Accepted |
| D44 | **No rows in a related table means zero** for counts and sums; ratios, means and maxima stay missing | "No credits" is information, not unknown | Leave everything missing | Provisional |
| D45 | **35 main-table columns left out:** 7 near-constant flags and 28 building-statistics duplicates (`_MEDI` r ≥ 0.99, numeric `_MODE` r ≥ 0.97 with `_AVG`) | Duplicates add width, not information | Keep all three versions | Provisional |
| D46 | **Protected and slicing attributes in a separate audit table** (gender, age, age band, thin file, product), never in a feature table | Keeps them out of the model while available for fairness reports | Keep them in the feature table and drop at training | Accepted |
| D47 | **Preprocessing fitted on the training fold only:** caps at the 0.1% / 99.9% quantiles, median imputation with missing flags, one-hot with levels under 50 rows grouped, optional scaling for linear models | Implements D21 and D39 in one reusable transformer | Fit on all data (leaks) | Provisional |
| D48 | **Bureau amounts summed in the main currency only** (99.9% of rows) | Amounts in different currencies are not comparable | Convert (no rates available) | Provisional |
| D60 | **The data is checked before anything is built** (`make validate`, `credit_risk.data.validate`): rules true of any release (keys, label, flags, score and rating ranges, dates not after the application, columns as in the leakage table, joins) and the profile of this release in `configs/data_contract.json` (row counts, types, missing counts, ranges, levels, raw-file SHA-256). Split and features depend on it; `make data` checks the archive hash. Region ratings outside 1–3 become missing (one −1 in Kaggle's test) | The plan requires schema and quality checks; until now the tests ran on made-up tables only, so a different download would have produced different numbers silently. Our own module reads one column at a time and fits in 4 GB | Pandera or Great Expectations (load whole tables, extra dependencies); checks inside each feature module | Accepted |
| D61 | **Feature tables are fingerprinted by content** (SHA-256 of names, types, index and values) in `configs/feature_manifest.json`; `make verify` and `load_stage` refuse a table that differs | Ties every Phase 4+ result to the exact features; hashing values rather than file bytes survives a change of Parquet writer | DVC (another tool and remote for 4 files); file-byte hashes | Accepted |

## J. Phase 2 manager review (19 November 2026)

Findings and evidence: `docs/04_manager_review_phase2.md`; numbers from `scripts/phase2_review_checks.py` (`make checks`,
also notebook section 10). Decided by Claude in the engineer role, on the owner's instruction to resolve the review with
its recommendations; the owner may overturn any of them.

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D49 | **The split keeps each person in one fold.** A person is an application group sharing gender, birth date, ID-document date and registration date (588 groups, 1,176 applications); folds are drawn over persons, stratified on any default. Relocked 19 Nov | 289 of these people sat in two folds; the split was by application, not by applicant as D20 intended. Fixing it costs nothing before any model is trained | Keep the old split and document the 0.4% overlap | Provisional |
| D50 | **Bureau-derived main-table columns enter at stage B:** `EXT_SOURCE_3` and the six `AMT_REQ_CREDIT_BUREAU_*` counts. Stage A combines only external scores 1 and 2 (`EXT_SOURCE_12_*`); stage B adds the three-score mean, minimum and count | They are missing for 96.9% and 94.3% of thin-file applicants (6.9% and 0% otherwise): bureau information. Left in A they would make the A → B ablation understate what the bureau adds | Keep them in A and caveat the ablation | Provisional |
| D51 | **Application hour and weekday are excluded from inputs** (verdict `exclude`) | They describe the process, not the applicant. The hour's signal is mostly region / time zone (22% of region-3 applications start by 7 am vs 0.6% in region 1); weekday has none. As a decline reason, "applied at 6 am" would be indefensible | Keep both, hide them from reason codes | Provisional |
| D52 | **Two duplicates dropped** (`FLAG_EMP_PHONE` = 1 − `EMPLOYED_NA` in all but 12 rows; `OBS_60_CNT_SOCIAL_CIRCLE`, r = 0.998 with `OBS_30`). Other related columns are **grouped for reason codes** in `configs/reason_codes.yaml`, one reason per group | Duplicates split SHAP credit and fill two of four reason slots with one cause; they also make scorecard coefficients unstable | Drop every correlated pair (loses the credit-to-goods ratio, a strong signal) | Provisional |
| D53 | **"No or limited credit-bureau history" may be a model input but is never given as a decline reason.** It enters as `BUR_NO_RECORD` and through the bureau features (D67). All bureau features, the flag and their missing flags stay one group (`show: false` in `configs/reason_codes.yaml`): they count in the score but never appear among the four reasons; a missing external score 3 counts as missing history (D66). Phase 7 needs a rule for declines that rest mainly on this group (for example manual review); experiment **E7** tests a wider review band for thin-file applicants near the cutoff | The business goal is to approve more thin-file applicants (D01); a reason that amounts to "no history" works against it, while using the fact in the score prices the risk correctly. **2 Dec:** owner decisions (never a reason; can be a feature), replacing the engineer's proposal of 19 Nov (allowed at most once) | Allow it once (19 Nov proposal); allow it without limit; keep it out of the model | Accepted (owner, 2 Dec) |
| D54 | **Profit is weighted by loan amount** (per 1,000 of principal applied for); unit-weighted reported too. **The margin stays flat at 12%**; a term-scaled margin is experiment **E6** (ADR 0003) | Default is hump-shaped in the amount and lower for large loans (7.52% amount-weighted vs 8.07%); a flat per-loan margin misprices 10- and 34-month loans | Unit weights; term-scaled margin as primary | Accepted (engineer); D12 re-confirmed under it (19 Nov) |
| D55 | **Two more codes recoded to missing plus a flag:** `OWN_CAR_AGE` 64/65 (3,334 rows, `CAR_AGE_CODED`) and `DAYS_LAST_PHONE_CHANGE` 0 (37,672 rows, `PHONE_CHANGE_DAY0`). `EXT_SOURCE_2` below 0.001 is kept: a continuous tail (202 rows, 43.6% default) | Spikes of thousands of rows next to neighbours with 1–3 rows are codes, not values | Leave as values (misleads linear models) | Provisional |
| D56 | **Fairness age bands fixed:** <25, 25–34, 35–44, 45–54, 55–64, 65+ (as in the audit table and `configs/economics.yaml`). Thin-file results are reported together with age, because thin-file applicants skew young (7.7% under 25 vs 3.4%) | Fixing the bands before any model exists prevents choosing them after seeing results. Every gender × age cell has at least 1,504 applicants (men 65+, default 5.6% ± 1.2 points) | Decide in Phase 6 | Provisional |
| D57 | **Feature shapes, from the training fold only, guide scorecard bins and monotone constraints** (`reports/feature_shapes.md`, `configs/feature_shapes.csv`): +1 / −1 only for features whose risk rises or falls steadily; none for hump-shaped or irregular ones such as loan amount and term | A monotone constraint on a non-monotone feature would force a wrong shape; the training fold keeps validation and test unseen | Constrain every feature by intuition | Provisional |

## K. Stakeholder reporting (19 November 2026)

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D58 | **A data dictionary is generated for every column** (`make dictionary`): group, kind, unit, description, range, levels, missing share, Kaggle's note, IV on the training fold, and the chart that suits its kind | The EDA covered leakage per column but not what each column means or how to read it | A hand-written dictionary (drifts from the data) | Accepted |
| D59 | **The stakeholder dashboard reads only aggregated, fixed files** made by `make dashboard` (`reports/dashboard/`), each carrying the script that made it; no applicant-level rows leave the machine | The data cannot be redistributed under the Kaggle rules, and aggregates are all a stakeholder needs | Live queries (no connector holds the data); applicant-level files | Accepted |

## L. Phase 3 manager review and Phase 4 preparation (2 December 2026)

Findings and evidence: `docs/05_manager_review_phase3.md`. D64 is the owner's decision; D62, D63 and D65 were
written by Claude in the engineer role at the owner's request, and the owner may overturn them.

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D62 | **The scorecard's features are chosen by a fixed rule on the training fold** (ADR 0004, `make select`): applicants with no bureau record get a neutral bin in bureau features (D67); then drop near-constant (≥ 99%), weak (IV < 0.02), unstable (IV < 0.02 in a random half, or bin patterns that disagree) and redundant features (\|r\| ≥ 0.7 by rank correlation or WoE correlation, in order of IV); at most 20 per stage. Gradient boosting uses every feature of its stage | A scorecard needs a short, stable list, and choosing it before modelling stops it being picked after seeing validation results (Phase 3 review finding 3). Result: 20 per stage; the cap binds in B and C. A validation check supports the cap: ROC-AUC 0.7536 at 20, 0.7553 at 25, wrong-sign coefficients from 30 (senior review) | One feature per reason group; stepwise on validation ROC-AUC; L1 logistic regression; no cap | Accepted (owner, 2 Dec) |
| D63 | **Anything that looks at outcomes uses the training fold**; the validation fold only compares and tunes models; the test fold is scored once (D20). The Phase 2 analysis used outcomes of the whole file, including today's test fold, before the split existed: recorded as a limit | The test set must stay unseen by every choice, not only by models (review finding 4) | Re-split to get a fresh test fold (throws away the locked split for a small effect) | Provisional |
| D64 | **Work stays on the training file** (`application_train`): features are built only for it. Building them for Kaggle's test file (drift tests, D41) and for a single new application (Phase 8) is deferred | Owner decision; the review found the builders read only the training file (finding 1) | Add a `--table` option now | Accepted (owner, 2 Dec) |
| D65 | **A feature dictionary is generated** (`make feature-dictionary`, `reports/feature_dictionary.md`) from `configs/feature_definitions.yaml`: meaning, computation, rows, unit, missing rule, reason group, IV. A test requires one definition per engineered feature | The data dictionary covers raw columns only, and the meaning of the 79 engineered features is not visible from their names | Comments in code only | Provisional |

## M. Senior review and owner decisions (2 December 2026, evening)

Findings and evidence: `docs/06_senior_review_phase4_prep.md`. D66 is the owner's decision; D67 was written by Claude
in the engineer role, following the owner's decision that no or limited bureau history can be a feature.

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D66 | **External-score values give the "External credit scores" reason**, including score 3 and the three-score mean and minimum; only their missing values count as missing bureau history and stay hidden (`missing_to` in `configs/reason_codes.yaml`) | Under D50 and D53 the two strongest features sat in the never-shown bureau group, so a decline driven by a low score would have cited weaker reasons. A low score is not the same as no history | Keep them hidden (ADR 0004, first version) | Accepted (owner, 2 Dec) |
| D67 | **"No bureau record" is carried once, by `BUR_NO_RECORD`** (1 when the applicant has no bureau credit). In the scorecard, applicants with no record get a neutral bin (WoE 0) in the bureau features, and in bureau-derived application columns when missing; the flag is always included in stages B and C. Gradient boosting simply gets the flag as one more input | Spread over four features' missing bins, a quick scorecard under-predicted thin-file default (9.50% vs 9.98% observed on validation); carried once, 9.97%, with the same ROC-AUC (0.7536). One feature also lets Phase 7 see when a decline rests on missing history (D53) | Leave it in each feature's missing bin | Accepted (owner, 2 Dec) |

## N. Phase 4 baselines (2 December 2026)

Evidence: `reports/baselines.md`, ADR 0005. D68's existence is the owner's decision; its details, D69 and D70 were
written by Claude in the engineer role, and the owner may overturn them.

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D68 | **One-rule baseline:** approve when the strongest score a stage may use is at or above a threshold: the mean of external scores 1 and 2 in stage A, the three-score mean in stages B and C. The threshold is the training-fold quantile (0.5% to 40%) that gives the most amount-weighted profit on the training fold; applicants with no score are approved | Shows how much of the gain a single number gives (owner, 2 Dec). Result: +6.1% [+4.5%, +7.8%] over approving everyone for the three-score rule, about three quarters of the scorecard's gain | A fixed, round threshold; a rule on several scores | Accepted (owner: include it, 2 Dec); details Provisional |
| D69 | **Scorecard construction** (ADR 0005): coarse bins of at least 5% of the fold, monotone for steady shapes (D57), missing bins (D39) and the neutral no-record bin (D67); unpenalised logistic regression on WoE; remove wrong-sign or VIF > 5 features, lowest IV first, never `BUR_NO_RECORD`; 600 points at 50:1, 20 points to double the odds; four reasons per decline from points lost, hidden groups never shown (D53, D66). **3 Dec: points lost are measured against the median applicant (D75)** | The industry-standard explainable model, also the fallback when the main model is down (D22); every bin and every point can be explained to an applicant and a reviewer | Penalised logistic regression (hides wrong signs); fixed or business-chosen bins | Provisional |
| D70 | **Baseline evaluation protocol:** fit on the training fold, score once on the validation fold; approve below the break-even 16.7% (D10), no tuned cutoff; amount-weighted profit per 1,000 of principal (D54) with unit-weighted and term-scaled (E6) next to it; a paired bootstrap 95% interval (1,000 resamples) for every lift; thin-file results reported (D30); fairness ratios measured but not judged until Phase 6. **3 Dec, for Phase 5 on:** tuning by 5-fold cross-validation inside the training fold, by person (`cv_folds`); the validation fold scores each finished candidate once; every policy is checked against the gates of D12, D13, D72, D73 | Comparisons in money, on the same applicants, with honest uncertainty; the cutoff belongs to the decision layer (Phase 7) | Tune the cutoff on validation; compare by ROC-AUC only | Provisional |

## O. Phase 4 review decisions (3 December 2026)

Decided by Claude on the owner's delegation ("make decisions on the issues", 3 Dec); the owner may overturn any of
them. Evidence and alternatives: ADR 0006; the review: `docs/08_manager_review_phase4.md`.

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D71 | **The +10% target (D12) stays, read at the central economics** (margin 12%, LGD 60%); every lift is reported with the margin × LGD sensitivity grid. Re-read if real economics arrive (D06, D07) | Set before results; restating it after seeing +8.3% would move the goalposts. A lift depends on the economics only through the break-even, so one grid shows the whole dependence (+1% to +424% for the scorecard) | Share of the achievable gain (varies 2.9%–34.4%, no more stable); drop the fixed percentage | Accepted (delegated, 3 Dec) |
| D72 | **Thin-file guardrails for D01:** thin-file profit per 1,000 at least approve-everyone's (51.0 on validation), and thin-file approval at least 0.92 × record holders' (the stage C scorecard's level); reported with intervals; E7 (Phase 7) is the lever to raise it | Only approved loans have outcomes, so "approve more than today" is impossible for any policy that declines; these two say "do not lose money on them, do not shut them out more than the scorecard does" | Equal approval to record holders (prices thin-file risk at zero); no measure | Accepted (delegated, 3 Dec) |
| D73 | **Fairness gate (amends D15):** for gender and age band, the approval ratio among people who repay is at least 0.8; the plain approval ratio is reported only. A failing candidate triggers a search for a less discriminatory alternative (proxy removal, constraints, review band); among candidates not significantly less profitable (paired 95% interval of the difference includes zero) the highest age ratio wins. If none passes, ship only with an owner-signed exception | Under-25s default 1.8× as often, so the plain ratio partly measures risk; the ratio among repayers (stage C: 0.70) measures unequal treatment of people who would have repaid. External scores drive 54% of the gap; dropping them reaches 0.80 but costs 40% of the gain | Gate on the plain approval ratio; no gate until Phase 6 | Accepted (delegated, 3 Dec); fallback of 0.75 after Phase 7 added by D98 (owner, 4 Dec) |
| D74 | **Phase 5 trains a full and a reduced-proxy variant** of every model family; the reduced one drops `DAYS_EMPLOYED`, `EMPLOYED_NA`, `NAME_INCOME_TYPE`, `DAYS_ID_PUBLISH`, `DAYS_REGISTRATION` (D40). `ORGANIZATION_TYPE = "XNA"` (pensioners) is an age proxy to test in Phase 6 | Dropping employment and income type costs nothing in the scorecard (+8.95% vs +8.33%) and closes about a fifth of the age gap; Phase 6 needs both to choose | Drop the proxies outright; wait for Phase 6 | Accepted (delegated, 3 Dec) |
| D75 | **Decline reasons are measured against the median applicant (amends D69).** Education stays a model input; it is cited only when the applicant is below the median, which with the current bins is never (0% of declines, was 35%). Phase 6 tests it as a proxy | A reason should say what made the applicant riskier than usual; the best-bin method cited the typical case (no degree). Still 100% of declines have a showable reason, 4.0 on average | Best bin (cites typical values); remove education as an input (it is predictive and lawful) | Accepted (delegated, 3 Dec) |

## P. Phase 5 protocol, review and screening (3–4 December 2026)

Engineer decisions under the owner's delegation, fixed before any Phase 5 model was scored on the validation fold;
the owner may overturn any of them. Records: ADR 0007 (D76–D84) and ADR 0008, the screening on a sample (D85–D89).

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D76 | **Phase 5 candidates:** LightGBM at stages A, B, C, each full and reduced-proxy (D74), plus monotone LightGBM (D57 shapes) at stage C, full and reduced; all features of the stage, never gender or age (D23). A small MLP follows under the same protocol; CatBoost only if a gap remains | Covers the main model, the D25 data ablation, the D74 proxy cost and the regulator-friendly monotone variant in one comparable set | Scorecard features only (hides what boosting adds); every family at once (budget) | Provisional |
| D77 | **Tuning:** one Optuna TPE study (seed 42, 40 trials, 10 random) on stage C full; objective mean 5-fold person-grouped CV log-loss inside the training fold; learning rate 0.05, trees by early stopping (100); other candidates reuse the settings with their own CV tree count; CV ROC-AUC and out-of-fold profit recorded per trial | Proper, smooth, rewards the calibration the break-even cutoff needs; profit in small folds is noisy and tunes the cutoff implicitly (Phase 7's job); one study keeps ablations about data, not tuning luck | Tune on validation (biased, Phase 4 review finding 5); profit objective; a study per candidate | Provisional |
| D78 | **No class weights or resampling** | Probabilities are compared with a break-even probability (D10); re-weighting would bias them | Class weights, SMOTE | Provisional |
| D79 | **Evaluation of candidates:** scored once on validation at the break-even cutoff with the Phase 4 code; lifts vs approve everyone and vs the stage C scorecard with paired bootstrap intervals; gates of ADR 0006; five seeds per candidate, seed 42 reported (fixed in advance); Phase 5 reports, Phase 6 chooses (D73 rule) and scores the test fold once | Fair, paired, honest about noise; no best-seed or best-of-many selection on validation | Report the best seed; choose the final model in Phase 5 | Provisional |
| D80 | **Tracking:** an MLflow run per candidate (local SQLite, not committed) with settings, metrics, gates, git commit and data fingerprints; the committed record is generated (`reports/experiments.md/.json`, `reports/tuning_trials.csv`, `configs/gbm_params.json`) | Every number traceable to code, data and settings, while the repository stays free of binary stores | Commit the MLflow store; no tracking | Provisional |
| D81 | **Two more families after the Phase 5 review** (ADR 0007 amendment, pre-registered before fitting): L2 logistic regression and an MLP on all 158 stage C features through the D47 preprocessor, full and reduced-proxy; settings from fixed grids (C ∈ {0.01, 0.1, 1}; hidden layers (64) or (128, 64) × alpha ∈ {0.0001, 0.01}) by the same CV. Result: logistic regression +10.8%, MLP +10.8%, LightGBM +12.9% over approving everyone | Separates "more features" from "non-linear model" in the gain over the scorecard (review finding 1); completes the MLP of D76 | CatBoost (no sign LightGBM left a gap); larger grids (these models answer a question, they are not expected to win) | Provisional |
| D82 | **Hypotheses H8–H10, and "no cost" verdicts give their bound**: an interval that includes zero reads "no significant cost; the cost may be up to x%"; a favourable significant difference says so | "No significant cost" is not "no cost" (review finding 4); the D73 rule is unchanged | Keep "supported" alone | Provisional |
| D83 | **Results per product** (cash, revolving; D24) reported beside every candidate | D24 promised it; the review found it missing (finding 9) | Wait for Phase 6 | Provisional |
| D84 | **Workflow:** CI installs the `models` extra and fails rather than skips when a model library is missing (`REQUIRE_MODEL_LIBS=1`); `make check-reports` regenerates a report in a temporary folder and compares it with the committed one; `make lock` writes the lock file from the environment; `make help` lists hyphenated targets | The review reproduced the reports by hand and found the Phase 5 tests silently skipped in CI and the lock file incomplete; these make the checks one command each | Manual checks at each review | Accepted (owner asked for workflow improvements, 3 Dec) |
| D85 | **Model screening on a sample** (ADR 0008, owner's request 3 Dec): 22,500 fitting rows (CV folds 0–2), a 7,500-row early-stopping fold (fold 3) and a 15,000-row hold-out (fold 4), all from the training fold and stratified; the hold-out is only scored | Lets nine families and their tuning run in about an hour while the validation fold stays for real candidates (D63) | The full training fold (hours); scoring the sample models on validation | Accepted (owner asked, 3 Dec) |
| D86 | **Nine families with fixed defaults and training curves:** SGD logistic regression, linear SVM, RBF SVM (Nyström), random forest, MLP, LightGBM, XGBoost, CatBoost (+ approve everyone); every curve on fitting rows, early-stopping fold and hold-out; stopping reads the early-stopping fold only | The owner wanted the families compared and the training seen over epochs; the three lines show over-fitting; a test proves the hold-out never changes a model | k-nearest neighbours and an exact kernel SVM (no training curve; the SVM scales with rows squared) | Accepted (owner asked, 3 Dec) |
| D87 | **The three families with the lowest early-stopping log-loss are tuned:** 20 Optuna trials each, mean 4-fold CV log-loss inside the sample. Result: CatBoost, LightGBM, XGBoost; tuned, they finish within 0.0012 hold-out log-loss of each other | Tuning everything triples the compute for families already behind; ranking on the hold-out would spend it | Tune all nine; rank on the hold-out | Provisional |
| D88 | **Reported:** hold-out log-loss, ROC-AUC, PR-AUC, Brier, profit at the break-even with paired bootstrap intervals, curves and tuning figures (`reports/screening.md`); XGBoost pinned at 3.2.0, the newest for Python 3.10, so the lock file reproduces the numbers. What the screening implies for the model is Phase 6's | A sample result cannot choose the model; the owner asked to wait for Phase 6 for anything that belongs there | — | Provisional |
| D89 | **Committed reports are produced in the environment the lock file describes** (owner's machine, Python 3.10). CatBoost's screening fits were rerun there (default 0.2460, tuned 0.2454 hold-out log-loss; were 0.2465 and 0.2452 from the cloud workspace) | CatBoost is deterministic per machine but its builds differ by platform: refitted on the owner's machine it stopped at round 424 instead of 447 (closing review finding 1). A report the lock file cannot reproduce breaks D84 | Keep the cloud numbers with a note | Accepted (manager, 4 Dec) |

## Q. Phase 6 plan (4 December 2026)

D90–D97 decided by Claude as manager on the owner's delegation ("be a manager… make decisions for Phase 6", 4 Dec);
D98 and D99 are the owner's own amendments the same day. Record: ADR 0009; review: `docs/11_phase5_closing_review.md`.

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D90 | **LightGBM is the model family;** CatBoost, XGBoost, random forest, MLP, SVMs and linear models stop at Phase 5. The stage C scorecard (D22 fallback) and the all-feature logistic regression are reported as benchmarks | No family beats it: XGBoost and CatBoost are level after tuning on the sample; the logistic regression and MLP are 1.8–1.9% less profitable on the full data. Only LightGBM has full-data tuning, seed and variant evidence, cross-machine reproducibility and built-in exact SHAP | Carry CatBoost or XGBoost; carry the logistic regression as a candidate | Amended by D99 (owner, 4 Dec): XGBoost and CatBoost carried too |
| D91 | **Candidates: the four stage C LightGBM variants** (full, reduced-proxy, monotone, monotone reduced-proxy), seed 42; the D73 rule applied once on validation after the calibration check. On Phase 5's numbers it selects **LightGBM C, reduced-proxy** (profit −0.07% [−0.63%, +0.46%] vs LightGBM C; age ratio 0.765, highest of the four) | The rule is fixed before Phase 6 so the choice cannot follow other criteria; dropping five age proxies costs nothing measurable | Monotone variant for explainability (lowest age ratio of the four); choose in Phase 5 | Rule accepted (delegated, 4 Dec); candidate set amended by D99 (eight) |
| D92 | **The test fold is scored once, at the end of Phase 7, on the frozen system** (model, calibration, cutoff, review band, reason codes); Phase 6 uses validation only. Amends the plan's Phase 6 and D79 | Phase 7 changes the decision policy; a Phase 6 test score would be stale and a second one would make the test fold a tuning set | Score in Phase 6 as planned | Accepted (delegated, 4 Dec) |
| D93 | **Calibration** measured on out-of-fold training predictions and on validation; recalibrated (Platt or isotonic, fitted on out-of-fold training predictions) only if the decile error exceeds 0.5 points or the mean error 0.3 points | D10 compares probabilities with the break-even; Phase 5 measured 0.32 points, so no correction is expected; validation never fits a calibrator | Always recalibrate; fit on validation | Accepted (delegated, 4 Dec) |
| D94 | **Reason codes from LightGBM's exact SHAP values** summed by reason group (D52); the hidden bureau group summed as one unit; up to four shown groups per decline (D16); declines led by the hidden group flagged for Phase 7's D53 rule | The model reads "no bureau record" from many missing bureau values (Phase 5 review finding 2); only the group total shows whether a decline rests on missing history | Per-feature reasons; a separate explainer library | Accepted (delegated, 4 Dec) |
| D95 | **Education stays an input and is never shown as a decline reason** (`show: false`, set when Phase 6 builds the reason codes) | Predictive and lawful (D75), but as the reason for refusing credit it is sensitive and close to social background; D75 left it to the owner for when a model makes it citable, which SHAP will | Show it when it ranks in the top four | Accepted (delegated, 4 Dec) |
| D96 | **Fairness audit:** gender and age ratios with intervals, the under-25 ratio against each band, thin file, products, proxies by band (external scores, employment, document dates, `ORGANIZATION_TYPE = "XNA"`); the age gate judged on the whole system after Phase 7, then an owner-signed exception if it still fails (D73) | Under-25 repayers are approved at 0.90 of the 25–34 rate but 0.76 of the 65+ rate; the owner needs to see what drives the gap before signing anything | Judge the model alone in Phase 6 | Accepted (delegated, 4 Dec); the exception route amended by D98 |
| D97 | **Evaluation content:** slices (income type, age, gender, product, thin file, education, region, external-score availability), error analysis of 100 cases, the economics grid (D71), the decline rate against D14; Kaggle's test file and the drift test move to Phase 9; outputs `reports/evaluation.md` (generated, `make evaluate`), `docs/model_card.md` | The plan's Phase 6 content, scoped to what the decision layer and the owner need | Robustness tests on Kaggle's test file now (no labels; a monitoring question) | Accepted (delegated, 4 Dec) |
| D98 | **Age-gate fallback:** the age ratio among repayers stays gated at 0.8 through Phase 6 and Phase 7; if the frozen system still fails it at the end of Phase 7, the gate becomes **0.75**, measured the same way. Below 0.75 the D73 exception (owner-signed) still applies; the gender gate stays 0.8. `configs/baselines.yaml` keeps 0.8 for the committed reports; Phase 7 adds the fallback | Owner decision. Set after Phase 5's results were known (candidates 0.744–0.765 on validation, intervals straddling 0.75); the model card states which gate was used and why | Keep 0.8 with an owner-signed exception (D73, D96) | Accepted (owner, 4 Dec) |
| D99 | **XGBoost and CatBoost carried into Phase 6** (amends D90, D91): stage C full and reduced-proxy each; tuned as D77 (40 trials, 5-fold CV log-loss on the training fold, screening's best settings enqueued first), five seeds, scored once on validation as D79; CatBoost fitted on the owner's machine (D89). Eight candidates; D93 on each, then the D73 rule once over all eight; reason codes from each library's exact TreeSHAP (D94) | Owner decision: the sample put the three libraries level and could not separate them; full data can | LightGBM only (D90 as first written) | Accepted (owner, 4 Dec) |

**Phase 6 fitting protocol (4 December 2026, engineer, under the owner's delegation).** Written before any of the four
new candidates was fitted. Record: ADR 0010; progress: `docs/12_phase6_progress.md`.

| ID | Decision | Why | Rejected | Status |
| --- | --- | --- | --- | --- |
| D100 | **Training stops and resumes without changing the models.** XGBoost grows in 100-round chunks from its saved model with a seed per chunk; CatBoost resumes from its own snapshots (bit-identical to uninterrupted training). CV folds grow in lockstep; early stopping scans the mean curve as LightGBM's does. Optuna's SQLite store uses a truncated journal | The owner's machine ends each shell session after 3 minutes and kills background work; a CatBoost CV takes 15–20 minutes. Checked on the training fold: chunked XGBoost costs nothing (0.23679 vs 0.23710), CatBoost snapshots match to the last digit | CatBoost `init_model` continuation (0.0006 log-loss worse, steadily); `catboost.cv` (no snapshots); fewer trials or a sample (D99 fixes them); the cloud workspace (D89) | Accepted |
| D101 | **Search spaces from `configs/screening.yaml`; trial 0 is the screening's best setting**; 10 random trials then TPE, as D77 | D99 says so; the screening's best is a strong start | Copying the spaces into a new config | Accepted |
| D102 | **Hypotheses H11–H14**: XGBoost and CatBoost level with LightGBM C (interval includes zero); dropping the age proxies costs each no significant profit | Fixed before the fits, with what each outcome means; no outcome changes the D73 rule | — | Accepted; judged at `make evaluate` |
| D103 | **Validation predictions saved, not scored, until all eight candidates exist**; the evaluation code is rehearsed on a training-fold sample with out-of-fold predictions | Keeps the single look of D91; lets the pipeline be tested early | Scoring the six finished candidates now | Accepted |
| D104 | **The owner's Mac is the reference environment from here on** (amends D89): `.venv-lock` from `scripts/setup_lock_env.sh` (Python 3.10.12, the locked versions). The CatBoost study restarts from trial 0 there (two Linux trials archived). `scripts/check_platform.py` runs first; a LightGBM check that fails means the four LightGBM candidates are refitted on the Mac, an XGBoost check that fails means its study and candidates are rerun there. `make lock` on the Mac at the end | No three-minute session limit; CatBoost results differ by platform, so one study does not mix machines | Continue in the three-minute Linux sessions (about 12 more hours of slices) | Accepted (owner, 4 Dec). Check run on the Mac: LightGBM reproduces (within 1e-16); XGBoost does not (1,972 vs 2,214 rounds, predictions up to 0.15 apart), so its study and candidates are rerun there; Linux results archived |

**Phase 6 results (5 December 2026, Claude as manager under the owner's delegation).** Record: ADR 0011; review:
`docs/13_manager_review_phase6.md`.

| ID | Decision | Why | Rejected | Status |
| --- | --- | --- | --- | --- |
| D105 | **CatBoost C is the model; the choice is frozen** (`frozen_choice: cat_C`). Phase 7 reports LightGBM C and XGBoost C at the same decline rate as a check | The pre-registered D73 rule chose it; all eight are level on profit, and the age-ratio edge is within noise (+0.0095 [−0.0026, +0.0228] vs LightGBM C), so the model card says the libraries are interchangeable | Switch to LightGBM C or XGBoost C; a new tie-breaker written after the results | Accepted (delegated) |
| D106 | **Calibration within gender, age band, income type, region, bureau record and product is reported, not gated** | Every model understates men's risk about 1 point and overstates women's about 0.4; correcting it needs gender (D23) | Gate now (cannot be met); ignore it | Accepted (delegated); owner may make it a gate |
| D107 | **Error analysis redone**: each of the 100 cases with context (external scores, bureau record, product, earlier loans, loan size, income, age) against its population share, plus a written read | 82 of 100 cases shared one label; D97 asks which errors are fixable | — | Accepted (delegated) |
| D108 | **Phase 6 closes when**: evaluation regenerated on the Mac with D106/D107, environment and an MLflow run; `evaluation` in `check-reports`, which reproduces with baselines and experiments; `make lock` on the Mac; model card and Phase 6 report; committed and merged | Reproducibility (D104) and the outputs D97 lists | — | Accepted (delegated) |
| D109 | **No more CatBoost tuning**; `rsm` from 0.05 if ever re-tuned | D99 fixed 40 trials; cannot change the choice | 20 more trials | Accepted (delegated) |
| D110 | **Carried forward**: reason-group names and the D105 check (Phase 7); serving-platform prediction check and pinned retraining (Phase 8); calibration-by-group monitoring (Phase 9) | Open items of the review | — | Accepted (delegated) |

## R. Phase 7 plan (5 December 2026)

D123–D127 are the manager's amendments of 6 December (`docs/18_manager_review_phase7.md`). D111–D122 were decided by
Claude as senior engineer on the owner's instruction to start Phase 7, following the manager's pre-Phase 7
review (`docs/16_pre_phase7_review.md`), **before any policy was fitted**; the owner may overturn any of them. D122
lists the decisions that stay the owner's. Record: ADR 0012; first results: `reports/decision_policy.md`,
`docs/17_phase7_progress.md`.

| ID | Decision | Why | Rejected | Status |
| --- | --- | --- | --- | --- |
| D111 | **Tune the policy on CatBoost C's out-of-fold training predictions** (215,251 applicants), confirm the frozen policy on validation with no change, score the test fold once through `make policy-test`, which refuses without a frozen policy and refuses a second run. Settings carry over as probabilities and money thresholds, not shares | Validation chose the model (D105); tuning on it too would leave nothing honest before the test; out of fold is five times larger | Tune on validation; cross-fit on validation | Accepted (engineer) |
| D112 | **Policy inputs: predicted PD, loan amount, loan term (E6 only), bureau-record status.** No rule uses age or gender, directly or by targeting a group (D23 extended to the decision layer) | The age gate must be met by score-based levers only | A lower cutoff or wider band for young applicants | Accepted (engineer) |
| D113 | **Value of a reviewed file** in expectation: reviewers catch e of defaulters, wrongly decline f of good applicants (f = 0 primary, 0.1 and 0.2 in E3), cost c × principal; the band holds the files with the largest expected money gain over their base decision, up to the capacity; reviewer declines count as declines and in every approval ratio | Exact, seed-free, and ranks files by what ADR 0003 says decides their worth | Simulated reviewers; ranking by distance from the break-even | Accepted (engineer) |
| D114 | **E1–E7 defined exactly** (grids in `configs/phase7.yaml`); the conformal zone is Mondrian split conformal sized to the band's capacity and compared with the D113 band at equal capacity | Fixed before the first run so no grid or comparison is chosen on results | — | Accepted (engineer) |
| D115 | **Honesty rule:** the band is a *result* if its break-even catch rate e* ≤ 15% (review cost 0.3%, f = 0), a *bet* if 15–30%, not used above; applied at review cost 1.0% and f = 0.1 too. Fairness gains from the band are reported at f = 0, 0.1, 0.2 | The band's value rests on two placeholders (D08, D09) | Report the band at the placeholders only | Accepted (engineer) |
| D116 | **Declines led by the hidden bureau group go to review first** (D53), using capacity before other files; flags from the seed 42 model's exact SHAP values | Their main cause may never be cited; review is D53's own example | Approve them; decline with the shown reasons (owner may choose, D122) | Accepted (engineer); owner may switch |
| D117 | **Every feature in a named reason group:** 94 features in 15 new groups (4 hidden: household, contact details, documents provided, identity-document date) and 4 history counts added to earlier loans; a test enforces it. Phase 4 and 6 reports regenerate with changed reason statistics only | D110: about 10% of declines led with an unnamed feature; two late-payment features could fill two of four slots | Cite feature names | Accepted (engineer) |
| D118 | **The D105 check** on validation after freezing: LightGBM C and XGBoost C at the same decline rate, age ratio compared by paired bootstrap; reported, never switches the model | ADR 0011 | — | Accepted (engineer) |
| D119 | **Gates of the finished system and the meaning of each test-fold outcome**, written before the test is read; a gap between folds is reported, never tuned away | One look (D92) | — | Accepted (engineer) |
| D120 | **Outputs:** `make policy` → `reports/decision_policy.md/.json` (in `make check-reports`), `make policy-test`, updated model card and a Phase 7 report | Reproducibility (D84) | — | Accepted (engineer) |
| D121 | **Expected results written before the first run** (cutoff near break-even; 10% cap near 19% for under 1% of profit; band pays to 15%; e* < 15%; band beats conformal; E6 declines ~16%). All seven held | Something fixed to judge the results against | — | Accepted; judged in `reports/decision_policy.md` §10 |
| D122 | **Owner decisions:** decline cap (after E4/E6); review capacity (default 5%, D11); D53 handling (default review); D13 sign-off; an exception only below 0.75 on age after the test | They set business limits, not modelling choices | — | **Open (owner)** |
| D123 | **E3b:** the band's gain split by approve side and decline side; a risk-dependent catch rate e(p) = 30% × min(1, p / break-even) and f = 5% tested; a band re-chosen under e(p) that keeps at least half its value becomes the primary band, otherwise the band is a bet (D115) | 86% of the 5% band's files and 89% of its value are approve-side reviews, which rely on reviewers catching defaults the model rates as low risk | Keep the flat catch rate | Accepted (manager, 6 Dec). **Result:** the risk-scaled band keeps 78% (+1.30 against +1.66 per 1,000), so it is the primary band |
| D124 | **Gate conventions:** point estimates decide, intervals reported; the decline cap is judged on validation and test as ≤ cap + 0.5 points | An age ratio of 0.797 [0.787, 0.806] needs a rule fixed in advance; a cap set out of fold misses by a hair half the time | Judge on interval bounds | Accepted (manager, 6 Dec) |
| D125 | **Policy caches keyed by their inputs** (economics, `phase7.yaml`, reason groups, model fingerprint) | `make policy` reused stale results silently | — | Accepted (manager, 6 Dec) |
| D126 | **Reasons gate built for validation and test:** SHAP values for every decline, reviewer declines included; at least one shown, named reason; no hidden group cited | D119 lists the gate; nothing measures it yet | — | Accepted (manager, 6 Dec) |
| D127 | **E5 benchmarks:** approving everyone; the stage C scorecard at its own break-even with the same band rule; LightGBM C with the frozen settings; paired intervals | Fixed before they are built | — | Accepted (manager, 6 Dec) |
| D128 | **Owner decisions (D122):** decline cap 10%, binding; review capacity 5%; bureau-led declines to review; D13 signed; reviewer false declines 0 for planning. **The policy is frozen** in `configs/phase7.yaml` with a fingerprint: cutoff PD 18.017%, band threshold 10,936 expected gain per file, risk-scaled catch rate (D123), D53 review; out of fold +14.1% [+13.4%, +14.9%], 10.0% declined, age ratio 0.794. Result table written before validation: `docs/19_phase7_preregistered_results.md` | The owner's choices on the E4/E1/E3b evidence | Other caps; no band | Accepted (owner, 6 Dec) |
| D129 | **Keep CatBoost C after D118 (owner); go to the test fold (manager).** D118 found XGBoost C better on age at an equal decline rate (+0.014 [+0.003, +0.026]) and slightly more profitable; the model is not switched (D105) and the finding is disclosed in the model card and the Phase 7 report; XGBoost C goes to Phase 10 as challenger. Validation passed every gate with no gap, so the frozen policy goes to the test fold once, after step 8 meets the conditions of `docs/20_phase7_go_no_go.md` (guard refuses uncommitted changes; same code as validation; E5 benchmarks as specified; rehearsal first) | The model was chosen by a rule fixed before the results; switching on validation evidence would choose on results and need a refreeze and a new validation run | Switch to XGBoost C now | Accepted (owner and manager, 6 Dec) |
| D130 | **A test-fold gap is a significant two-sample difference** (95% interval of test minus validation, both folds' noise, excludes zero); amends D119's "outside validation's 95% interval", which stays reported beside it. Before the single look: an attempt record written before the test fold is read (F1); `reading()` uses D130 (F2) | The rehearsal (training data) showed D119's rule gives a false gap in about two runs of three; decided before the test is read | Keep D119 as written | Accepted (manager, 6 Dec) |
| D131 | **Phase 7 result: the frozen system passes every gate on the test fold, the age gate by D98's 0.75 fallback** (0.794 [0.774, 0.814]); lift +14.8% [+13.2%, +16.5%], +3.4% [+2.6%, +4.3%] over the scorecard; 9.91% declined; no significant difference from validation (D130). Read once on the Mac (commit `b28d907`, one attempt). No exception needed (D98). Phase 7 closed | Outcome of the pre-registered reading (D119, D124, D130); recorded so the model card and Phase 8 rest on it | — | Accepted (6 Dec) |

## S. Phase 8 plan (6 December 2026)

ADR 0013, written before the serving code was judged on any full population. D147–D153 are the manager's amendments of 6 December (`docs/25_manager_review_phase8.md`).

| ID | Decision | Rationale | Alternatives considered | Status |
| --- | --- | --- | --- | --- |
| D132 | **Serve the frozen system unchanged** (D128–D131): seed 42 CatBoost C, the frozen policy (fingerprint `a524b440`), its economics and the D117 reason groups. The service refuses to start on any fingerprint or hash mismatch. Serving checks use training and validation applicants only; the test fold is not read again | Phase 8's risk is serving something other than what was tested | Re-express thresholds as shares; check on the test fold | Proposed (engineer) |
| D133 | **Release bundle:** `model.cbm` (native CatBoost, seed 42), `policy.json`, `reason_codes.yaml`, `features.json`, `schema.json`, `manifest.json` with SHA-256s and a bundle id. Model version `cat_C-s42/policy-a524b440/bundle-<id>` in every response and log line | One unit to register, build and serve; no pickle in serving | The Phase 6 pickle (code coupling, unsafe loading) | Proposed (engineer) |
| D134 | **Requests carry raw records** (application form, bureau report, history with the lender); the service computes the 158 features with the training feature functions. Schema from the data contract; out-of-contract values accepted and flagged; loan amount must be positive; no imputation in the service; a request that breaks the key structure the features rely on (a loan of two applicants, two rows for one loan and month) is refused | One feature implementation; skew becomes testable | Client sends features; feature-store lookup | Proposed (engineer) |
| D135 | **Parity is the release gate:** features identical for 261,384 training and validation applicants; PD within 1e-12; validation decisions and reasons identical to Phase 7's; every later platform reruns PD and decision parity on 2,000 validation applicants through the API (D110) | Proves the served system is the tested one | Spot checks | Proposed (engineer) |
| D136 | **Response:** request id, PD, decision, route (below or above the cutoff, band, missing bureau history), up to four applicant-facing reasons for declines and reviews, model version, server time. SHAP on every call; hidden groups never returned | D16, D126; one code path; worst-case latency always measured | Reasons for declines only; SHAP only when needed | Proposed (engineer) |
| D137 | **Age band and gender only in an `audit` block**, written to the decision log for Phase 9, never passed to features or policy; a test shows they change nothing | Production fairness monitoring needs them (age ratio 0.794); D23, D112 | Not accepting them | Proposed (engineer) |
| D138 | **Decision log** (one record per call: hash of the request, not the request; PD, decision, route, reasons, amount, audit block, flags, latency) **and `POST /review/{request_id}`** for the reviewer's outcome | Gives real values for the catch rate and false-decline rate (D08, D09, D113); data minimisation | Log full requests | Proposed (engineer); retention is an owner decision (D146) |
| D139 | **Latency (D16) measured in three places:** in-process p99 ≤ 150 ms; container over HTTP ≤ 250 ms; AWS from the owner's Mac < 1 s (the gate) | The applicant feels the whole path | In-process only | Proposed (engineer) |
| D140 | **Batch CLI on the same `Scorer`;** Kaggle's unlabelled `application_test` (48,744) scored as stand-in production traffic | One code path; no outcomes, so D92 is untouched; Phase 9's shifted population (D64, D97) | A separate batch implementation | Proposed (engineer) |
| D141 | **MLflow registry:** model `credit-risk-system` v1 with bundle id, policy fingerprint, manifest hash, commit and test result as tags; alias `production`; the image is built from it; no registry call at run time | Lineage from registry to image; immutable image | Registry at run time; no registry | Proposed (engineer) |
| D142 | **Container:** `python:3.10-slim`, serving dependencies only, pinned to the lock (`requirements-serve.txt`), non-root, bundle inside, health check, linux/arm64 and linux/amd64; CI builds it and smoke-tests a synthetic bundle (model and data are not in the repository); the D135 sample check runs in the real image where the data are; the serving package imports neither scikit-learn nor the training modules | Small, reproducible, checked on both architectures | Full lock in the image | Proposed (engineer) |
| D143 | **One AWS deployment, private and temporary:** default ECR + ECS Fargate on Graviton (arm64) behind a load balancer, API key, no real applicant data, cost cap and teardown date set first; engineer writes scripts and runbook, owner runs them | Kaggle rules govern the data; credentials stay with the owner | A public endpoint | Proposed (engineer); service, region, cap and date are owner decisions (D146) |
| D144 | **Loan-officer page** (Streamlit) calling the API, with a form that records the reviewer's outcome | Project-plan deliverable; how D138's outcomes would be captured | None | Proposed (engineer); owner may drop it (D146) |
| D145 | **Expected results before the full runs:** feature parity exact; PD ≤ 1e-15 on arm64 and ≤ 1e-12 on amd64; decisions and reasons exact; latency about 0.1 s in-process, 0.15 s in the container, under 0.5 s on AWS; image under 1 GB; `application_test` decline share within 2 points of validation's, under 1% flagged | Something fixed to judge the results against | — | Proposed (engineer) |
| D146 | **Owner decisions:** AWS service, region, cost cap and teardown date (before step 6); endpoint access (default: owner's API key only); log retention (default D138); loan-officer page in or out (default in); the `data/models/` backup (now) | Business, cost and data limits, not engineering choices | — | **Open (owner)** |
| D147 | **The decision log keeps the model's inputs** (amends D138): the 158 feature values and the reason-group contributions beside the request hash; never raw records; age band and gender in their own columns | Phase 9 needs production feature distributions (PSI, calibration and fairness by group); a disputed decision must be explainable again | Hash only (Phase 9 blind) | Accepted (manager, 6 Dec); retention is an owner decision (D146) |
| D148 | **Strict input types and size limits:** wrong type → HTTP 422 with the field named; right type with an unseen value → accepted and flagged; per table at most twice the training fold's largest rows per applicant; at most 100 applicants per request | A number or boolean sent for a text column became an unseen category and was scored (`1.0` → `"1.0"`, `true` → `"True"`) | Coerce everything to text | Accepted (manager, 6 Dec) |
| D149 | **Design load and worker model** (amends D139): default 10 concurrent clients; worker processes, CatBoost one thread each; container p99 ≤ 250 ms with 1 client and ≤ 1 s under the design load; D16 on AWS judged under the design load; every p99 on at least 1,000 calls | 4 concurrent requests in one process: median 248 ms, p99 345 ms, throughput flat at about 17 per second; the step 1 p99 rested on 3 calls | One process; no load target | Accepted (manager, 6 Dec); the owner may change the design load (D146) |
| D150 | **Parity reference independent of the serving code:** economics and policy from the configs through Phase 7's code | The step 1 reference used the scorer's own economics (an independent rebuild gave 46,133 of 46,133 identical) | — | Accepted (manager, 6 Dec) |
| D151 | **Notice reasons on declines, risk factors on reviews** (amends D136); a reviewer's decline returns the reasons logged at scoring, never recomputed | A reviewed applicant has not been refused | Applicant-facing reasons on reviews | Accepted (manager, 6 Dec) |
| D152 | **Release discipline:** register and build from a clean commit with the same bundle id; image only in a private registry | The step 1 bundle was exported from an uncommitted tree; the model derives from Kaggle data | — | Accepted (manager, 6 Dec) |
| D153 | **AWS:** Fargate arm64 confirmed; amd64 image must pass the 2,000-applicant parity check first; teardown script written and tested before the first deployment; budget alarm | CI and most alternative hosts are amd64; an unbounded bill is the main operational risk | arm64 only | Accepted (manager, 6 Dec) |
| D154 | **A `serve` extra (FastAPI, Uvicorn, httpx2) in `pyproject.toml` and in the lock's closure** (`scripts/write_lock.py`); the three new pins (`httpx2`, `httpcore2`, `truststore`) added by hand from the VM and confirmed on the Mac by `write_lock.py --check` | The locked Starlette (1.7) asks for `httpx2` for its test client; the service's dependencies belong in the lock | `httpx` (deprecated by Starlette) | Accepted (engineer, 6 Dec) |
| D155 | **API contract details:** one object per applicant with the raw records keyed by Kaggle table name and `application` for the form; unknown fields refused (a typo would otherwise be dropped and scored as missing); child rows may omit `SK_ID_CURR`; a UUID decision id per applicant; a review is accepted once, only for a decision that went to review (409 otherwise) | Strictness of D148 applied to names as well as types; one outcome per reviewed file keeps the catch-rate data clean | Ignore unknown fields; allow repeated reviews | Accepted (engineer, 6 Dec); for the manager's code review |
| D156 | **Batch scoring trusts typed files, not JSON:** Parquet or CSV in the Kaggle schema, normalised as in the API; key checks apply; the API's size limits are counted, not enforced; gender, age band and thin file are read apart from the scored records and written beside the decisions for monitoring only (D137); auto-approval by gender and age band on validation is added to `reports/serving_parity.md` as the like-for-like reference | One code path for scoring (D140) without refusing offline data the API would refuse for size; Phase 9 needs group approval rates on traffic without outcomes | Send batches through the JSON checks | Accepted (engineer, 6 Dec); for the manager's code review |
| D157 | **Inputs must fit the trained types:** IDs integers 1–2,147,483,647; numbers within float32; a bureau credit once per applicant; no repeated JSON key; otherwise HTTP 422 (API) or refusal (batch) | An ID of 2³² + n wrapped silently to n: a crash, or one credit's monthly rows given to another (wrong features, no error) | Wrap as training did | Accepted (manager, 7 Dec) |
| D158 | **Hardening:** `/docs`, `/redoc`, `/openapi.json` off; body read as a stream and cut at the limit (400 on a malformed length); `--no-auth` only on 127.0.0.1 | The documentation was public; a chunked body was buffered whole before the size check; an open service could listen anywhere | — | Accepted (manager, 7 Dec) |
| D159 | **No silent reasonless decision:** a decline or review with no shown reason carries `no_shown_reason: true` in the response, log and batch output, with a warning; counted in reports; Phase 9 alerts. The decision is not changed (D132); a fallback needs an owner decision | D16/D126 were measured on validation and test only; 0 of 94,877 applicants so far | Route such files to review now (a policy change) | Accepted (manager, 7 Dec) |
| D160 | **Serving requirements:** `requirements-serve.txt`, the complete closure (24 pins equal to the lock), installed with `--no-deps`: CatBoost's plotting dependencies, scikit-learn, pyarrow and the training libraries stay out of the image | 582 MB of packages instead of the full lock; the serving code never imports them (tests) | The full lock in the image | Accepted (engineer, 7 Dec); for the go / no-go |
| D161 | **The application columns are read once and pinned to the bundle:** `records` reads the leakage table at import only; `bundle.load` refuses a bundle whose `schema.json` columns differ | The leakage table was read twice per request (about 3.6 ms) and could have changed the served features without changing the bundle | Add the column lists to the bundle (a new bundle id and a re-registration) | Accepted (engineer, 7 Dec); for the go / no-go |
| D162 | **The image:** `python:3.10.12-slim`, non-root, the registered `production` bundle downloaded and verified at build time (`make image-bundle`, with `registry.json` shown by `/version`), the API key only at run time, the decision log in the volume `/data`; CI builds and smoke-tests it around a synthetic bundle. The base image's age (August 2023) is an open question for the manager | The image is the registered bundle and nothing else; GitHub never sees the model | Bake the key; build from a local bundle | Accepted (engineer, 7 Dec); base image: manager (go / no-go) |
| D163 | **Base image `python:3.10-slim`, pinned by digest after the first build** | `python:3.10.12-slim` was last rebuilt in August 2023; the 3.10 line was rebuilt in October 2026 with both architectures; the container's 2,000-applicant check guards the change | Keep 3.10.12 (exact, unpatched) | Accepted (manager, 7 Dec) |
| D164 | **Exactly one Fargate task on AWS**, with workers inside it | `/review` reads the task's own SQLite; two tasks would not see each other's decisions | Several tasks with a shared store (Phase 9/10) | Accepted (manager, 7 Dec) |
| D165 | **On AWS: CloudWatch Logs is the log of record and HTTPS only.** Every decision and review is written as a JSON line to standard output (same contents as D147; retention per D146); SQLite stays as the task's working copy; the load balancer listens on HTTPS only (TLS 1.2+) | Fargate's disk is ephemeral and SQLite is unsafe on a network file system; the API key must not cross the internet in clear text | EFS-backed SQLite; plain HTTP | Accepted (manager, 7 Dec) |
| D166 | **AWS as cheaply as possible, for a few demo results** (owner's wish; amends D143, D164, D165): one EC2 `t4g.small` (Graviton) running the same image, no inbound port, reached through a Systems Manager tunnel from the Mac; JSON-line log to CloudWatch Logs (7 days); one session of about two hours, then teardown; a US$5 budget alarm. Results: smoke test, the 2,000-applicant check, latency at 1 and 10 clients, a review cycle, nothing left running | About $0.018/h for the instance plus $0.005/h for its public IPv4; the tunnel is free; no load balancer, domain or certificate | Fargate behind an HTTPS load balancer; Lambda (a different image, cold starts, one SQLite per instance); App Runner | Accepted (owner and manager, 7 Dec); region, cap and date default to `ca-central-1`, US$5, same day |
| D167 | **The AWS instance has 4 vCPUs** (amends D166's size): `t4g.xlarge`, 4 workers — the setting that passed on the Mac (10 clients p99 727 ms). With 2 workers the Mac passed by 30 ms (970 ms), and a Graviton core is slower than the Mac's | About US$0.15/h instead of US$0.018/h: the two-hour session stays under US$1 | `t4g.small` and accept a likely fail at 10 clients; `c7g.xlarge` (faster, dearer, no burst credits needed for two hours) | Accepted (manager, 7 Dec); `INSTANCE_TYPE` / `WORKERS` override it |
| D168 | **pandas below 3** (`pyproject.toml`: `pandas>=2.2,<3`): pandas 3.1 gives float32 groupby sums and means that depend on row layout (1 ulp; float64 means on one path), so one applicant's features would no longer equal the full build's bit for bit (D135). Found by CI's newest-versions job | Parity stays exact; the locked 2.3.3 in the image and lock is unchanged; a direct test guards it | Accept 1-ulp differences (a tolerance in the parity gate); cast to float64 before aggregating (changes training features: a retrain) | Accepted (engineer, 7 Dec; for the manager's note) |
| D169 | **A least-privilege AWS operator** (`p01-operator`, policy `deploy/aws/operator-policy.json`): the demo's named resources only, `ca-central-1` only, `t4g.small`/`t4g.xlarge` only, deletes only of resources tagged for the project; root with MFA, not used from the CLI; access key deleted when Phase 8 closes | A leaked key or a script error can touch nothing else and cannot start a large instance; a test checks the policy covers every call | `AdministratorAccess` on a user (simpler, but any mistake has the whole account); IAM Identity Center with short-lived credentials (better for a team, more setup for one person and one session) | Accepted (owner asked, 8 Dec) |
| D170 | **D16 is not met on AWS; recorded, not tuned in Phase 8**: on one `t4g.xlarge`, 4 workers, the design load gives p99 1,581 ms at the client and 1,409 ms at the server (budget 1 s); one client 486 ms at the server (D149 budget 250 ms). Every correctness gate passes on AWS. Server time is four times the Mac container's (310 vs 76 ms median); the cause is not isolated (CPU likeliest; log driver and EBS-backed SQLite not excluded) | Phase 8 deploys and measures the frozen system (D132); tuning now means new parity runs and sessions for a result already shown | Resize or add workers in the session; relax D16 to fit the demo machine | Accepted (manager, 8 Dec); D16 stays open; levers in open item 34 |
| D171 | **Phase 8 is closed; D16 stays open**: steps 1–8 of ADR 0013 done (`docs/31`, `docs/deployment.md`, model card serving section); the release gate stays in `make check-reports`; the merge to `main` waits for the owner's step 7 check on the Mac, the image size on record, the AWS close-out and green `test` and `image` checks | The phase served the frozen system unchanged and proved it; the latency fix needs work Phase 8 rightly did not start | Hold Phase 8 until D16 passes on AWS | Accepted (manager, 8 Dec; `docs/32`) |

## Open items

1. ~~Decline cap~~ **Decided (D128): 10%, binding.** Was: decline cap (D14): **E4 and E6 are done** (`reports/decision_policy.md`); the owner decides now (D122). On out-of-fold
   predictions a 10% cap (cutoff 18.7%) costs 0.3 points of lift and raises the age ratio from 0.755 to 0.801; the
   term-scaled margin declines 15.9%.
2. D13 signed (D128); D16 (latency and reason codes) still open, latency in Phase 8 (D139: p99 measured in-process, in the container and on AWS). D15/D40 are settled for now by D73 and D74 (3 Dec).
3. **Owner may overturn** D49–D52 and D54–D57 (decided on the owner's instruction in the Phase 2 review). D53 was decided by the owner on 2 December.
4. Real values for D06–D09 if any become available.
5. Experiments E1–E4, E6, E7 run on out-of-fold predictions (ADR 0012); review capacity from E1 (owner, D122); E5 is
   the test-fold read at the end of Phase 7.
6. **Phase 4 is done, reviewed and its review resolved** (`reports/baselines.md`, `docs/08_manager_review_phase4.md`,
   ADR 0006): the stage C scorecard gains +8.3% [+6.8%, +9.8%] over approving everyone, so Phase 5 must add about 1.7
   points to reach +10% (D12, kept by D71). It passes D13 and both thin-file guardrails (D72) and fails the age gate
   (D73: 0.70 among repayers). **Phase 5 is done and reviewed (3 December)** under ADR 0007 (D76–D84):
   LightGBM stage C gains +12.9% [+11.0%, +14.8%] over approving everyone, +4.2% [+3.1%, +5.4%] over the scorecard
   (about half from using all 158 features, half from non-linearity); a logistic regression and an MLP on all features
   reach +10.8%. Every candidate passes every gate but age (0.74–0.79 among repayers). `docs/09_phase5_report.md`,
   `docs/10_manager_review_phase5.md`, `reports/experiments.md`. A screening of nine families on a sample (ADR 0008,
   D85–D89, `reports/screening.md`) puts the three tuned boosting libraries level, ahead of the random forest, MLP,
   SVMs and SGD logistic regression. **Phase 5 is closed** (`docs/11_phase5_closing_review.md`); Phase 6 follows ADR 0009
   (D90–D99): LightGBM, XGBoost and CatBoost at stage C (eight candidates, the two new libraries fitted on the full
   training fold first), the D73 rule on validation, and the test fold once at the end of Phase 7. The age gate falls
   back to 0.75 if the finished system still fails 0.8 (D98).
7. **Age fairness:** gated by D73 from Phase 5 on (0.8; fallback 0.75 after Phase 7, D98); Phase 5 trains the
   reduced-proxy variant (D74); Phase 6 runs the audit and the less-discriminatory-alternative search; Phase 7 checks the
   cutoff and review band, which also narrow the gap (a cutoff of 18.7% earns +8.6% with an age ratio of 0.77 among repayers on validation).
8. The drift test of the selected features on Kaggle's test file (D64, senior review finding 10) moves to Phase 9 (D97). The lock file (Phase 3 finding 9) is done: `requirements-lock.txt`.
9. **Phase 6 in progress (4 Dec):** XGBoost tuned (CV log-loss 0.23659 against LightGBM's 0.23696) and its two
   candidates fitted; CatBoost study restarts on the owner's Mac (D104); calibration check on out-of-fold
   predictions: only the monotone LightGBM variant needs a correction (0.57 points). Every model overstates the risk
   of under-25s by about 2 points out of fold; the external scores carry most of the age signal. D95 applied (education
   hidden; Phase 4 report regenerated). `docs/12_phase6_progress.md`.
10. **Phase 6 is closed (5 Dec)** pending the commit and merge: CatBoost C chosen by the D73 rule and frozen (D105);
   +12.5% [+10.7%, +14.4%] over approving everyone; fails only the age gate (0.773). Gender calibration gap reported
   (D106). `docs/14_phase6_report.md`, `docs/model_card.md`, `docs/15_phase6_closing_review.md`. Phase 7 next.
11. **Phase 7 started (5 Dec):** ADR 0012 (D111–D122) fixed before any policy was fitted; housekeeping H3/H4 done; every
   reason group named (D117); first results on out-of-fold predictions in `reports/decision_policy.md` and
   `docs/17_phase7_progress.md`. Waiting for the owner decisions of D122.
12. **Phase 7 reviewed (6 Dec):** accepted with amendments D123–D127 (`docs/18_manager_review_phase7.md`). Before freezing:
   E3b (where reviewers add value), cache keys, and gate conventions. The plan to close the phase has 11 steps; next are
   engineer fixes, then the owner's Mac run, commit and D122 decisions.
13. **Steps 1–2 done (6 Dec):** cache keys (D125), band split, E3b, gate conventions (D124), unit-weighted lifts. E3b made
   the risk-scaled band primary (D123). Recommended candidate: cutoff 18.0%, 5% band, D53 review, lift +14.1%
   [+13.4%, +14.9%], 10.0% declined, age ratio 0.794. Next: the owner's Mac run, commit and D122 decisions (steps 3–4).
14. **Steps 3–5 done (6 Dec):** the owner's Mac run reproduced every report and the branch is pushed (`8903c0c`); the
   owner's decisions are recorded (D128); the policy is frozen with a fingerprint, and the result table was written
   before validation (`docs/19_phase7_preregistered_results.md`). Next: step 6, the validation confirmation.
15. **Step 6 done (6 Dec): the frozen policy passes every gate on validation** (lift +14.0% [+12.3%, +15.7%], 9.93%
   declined, age ratio 0.8003 [0.780, 0.820], reasons 100%), with no gap from out of fold
   (`docs/19_phase7_preregistered_results.md`). **D118: XGBoost C is better on age at the same decline rate** (+0.014
   [+0.003, +0.026]); reported to the owner, the model is not switched (D105). Next: step 7, go / no-go for the test fold.
16. **Step 7 (6 Dec): go** (D129). CatBoost C kept after D118 (owner); test-fold code to be built to the conditions of
   `docs/20_phase7_go_no_go.md` (step 8), reviewed, then read once on the Mac (step 9).
17. **Step 8 done (6 Dec):** `make policy-test` built to the conditions of `docs/20_phase7_go_no_go.md` and rehearsed on
   training data (no test data read). Open for the manager's review (8b), before the test is read: D119's gap rule
   ignores the test fold's own noise; a two-sample difference is reported beside it. Which reading counts is to be decided.
18. **Step 8b (6 Dec): manager review** (`docs/21_manager_review_step8.md`): the conditions are met; the test-only code
   paths reproduce on validation; D130 replaces D119's gap rule. Must fix before the single look: F1 (attempt record)
   and F2 (`reading()` uses D130); should: F3, F4.
19. **Step 8c (6 Dec): F1–F4 fixed** (`docs/21_manager_review_step8.md`): attempt record before the test fold is read,
   `--after-crash` to rerun; D130 reading; rehearsal covers the real run's prediction calls; macOS required unless
   `--allow-platform`. Next: step 9, the single look on the Mac (owner).
20. **Phase 7 closed (6 Dec), D131:** on the test fold, once: lift +14.8% [+13.2%, +16.5%], 9.91% declined, age ratio
   0.794 (D98's 0.75 fallback), every gate passes, no gap from validation. Model card, Phase 7 report
   (`docs/22_phase7_report.md`) and closing review (`docs/23_phase7_closing_review.md`) written. Still open: D16 latency
   (Phase 8); real economics and reviewer data (D06–D09); monitoring (Phase 9); XGBoost C challenger (Phase 10).
21. **Phase 8 started (6 Dec):** ADR 0013 (D132–D146) written before the full serving runs; branch
   `feature/phase8-deploy`. Step 1 (scoring core, release bundle, parity on training and validation) in
   `docs/24_phase8_progress.md` and `reports/serving_parity.md`. Waiting for the manager's review of the plan and for
   the owner decisions of D146 (the `data/models/` backup first).
22. **Phase 8 plan reviewed (6 Dec):** accepted with amendments D147–D153; step 1 accepted
   (`docs/25_manager_review_phase8.md`). Next: owner backs up `data/models/` and commits; engineer does step 1b
   (D150 reference, gate report in `check-reports`, size limits) and step 2 (API). Owner decisions before step 2 is
   merged: log retention and the design load (D146, D149).
23. **Phase 8 steps 1b and 2 done (6 Dec):** independent parity reference (D150), gate report in `make check-reports`,
   latency report on 1,000 calls (p99 71 ms), size limits (D148); the API with strict inputs, the decision log with
   the model's inputs (D147), notice reasons and risk factors (D151) and the review endpoint. Through the API, 2,000
   validation applicants match the reference exactly (`reports/api_check_local.md`). D154, D155. Next: step 3, then
   the manager's code review.
24. **Phase 8 step 3 done (6 Dec):** `make score-batch` on the API's code path (D140, D156); Kaggle's `application_test`
   (48,744, no outcomes) scored: 87.8% auto-approved, 3.8% reviewed, 8.4% declined (validation 85.2 / 5.1 / 9.7), mean
   PD 7.3% (7.9%); 0.01% out of contract; 200 applicants through the API equal the batch. D145 (6) held. Next: the
   manager's code review of the API, the log and the batch; then step 4 (MLflow).
25. **Code review of Phase 8 up to step 3 (7 Dec):** steps 1b–3 accepted; D154–D156 accepted; amendments D157–D159
   (`docs/26_manager_review_phase8_api.md`). Next: engineer step 3b (fixes F1–F3, F6–F8) and `make register`; then the
   owner registers on the Mac (step 4).
26. **Phase 8 step 3b done (7 Dec):** D157–D159 and fixes F6–F8, each tested; the parity report unchanged and
   reproducing; batch and API-check reports gained only the D159 row (0 reasonless decisions). `make register` written
   and rehearsed (step 4); the owner registers on the Mac from a clean commit.
27. **Phase 8 step 4 done (7 Dec):** `credit-risk-system` version 1 registered on the Mac from `5b3ed79`
   (`reports/registry.md`, check passed). **Step 5 written and rehearsed (7 Dec):** Dockerfile, serving requirements
   (D160), application columns pinned to the bundle (D161), image built from the registry (D162), load test, CI job.
   The image's environment passed the 2,000-applicant check over HTTP on the VM. Next: the owner builds and measures on
   the Mac (arm64, amd64); then the manager's go / no-go for AWS.
28. **Step 5 reviewed before the builds (7 Dec):** step 4 and the step 5 code accepted; D163 (base image
   `python:3.10-slim`, fixed), load-throughput fix, D164 (one task), D165 (CloudWatch log of record, HTTPS only); go /
   no-go conditions for AWS written (`docs/27_manager_review_phase8_step5.md`). Next: owner builds on the Mac; the
   engineer prepares step 6 without deploying.
29. **Owner, 7 Dec: AWS as cheaply as possible, a few demo results.** D166: one Graviton instance, no inbound port, SSM
   tunnel, a two-hour session (`docs/27_manager_review_phase8_step5.md`, addendum). Next: the owner commits and builds
   step 5; the engineer prepares step 6 for D166 without deploying.
30. **Step 6 prepared (7 Dec, engineer):** D165 built and tested; `deploy/aws/` (up, tunnel, down with `--dry-run`
   and a leftover check) and `scripts/review_demo.py`; one runbook, `docs/28_aws_runbook.md`, from the step 5 builds
   through the go / no-go gate to teardown. Nothing deployed. Next: the owner runs Parts A–C; the manager answers go
   or no-go; then Parts D–E in one session.
31. **Step 5 reviewed after the builds (7 Dec, manager):** arm64 and amd64 containers pass all 2,000-applicant gates
   (PD within 1.7e-18; decisions and reasons identical); 4 workers pass the load budget (p99 108 ms and 727 ms).
   D167: `t4g.xlarge`, 4 workers, on AWS. Go / no-go: `docs/29_manager_review_step5_results.md`.
32. **CI newest-versions job red (7 Dec):** pandas 3.1.2 broke the one-applicant feature test by one float32 ulp in
   three features. D168: `pandas<3`, with a direct test. Before pandas 3: layout-independent aggregations and the
   parity gate again.
33. **AWS operator (8 Dec):** D169. The owner creates `p01-operator` with `deploy/aws/operator-policy.json`
   (runbook Part A); `down.sh --dry-run` must end "every read was allowed".
34. **Step 6 done (8 Dec, manager, `docs/30`):** on AWS the answers equal Phase 7 (2,000 of 2,000), the review cycle
   and the log of record work, and everything was torn down. D170: D16 not met on `t4g.xlarge` under the design
   load. Later phase, in order: isolate the four-times gap on AWS (stage timing in the container, log driver
   non-blocking, decision log off EBS); a faster or larger Graviton; a faster one-applicant feature build under the
   parity gate. Next: step 7 (loan-officer page, off AWS), step 8 (write-up), closing review, pull request.
35. **Phase 8 closed (8 Dec, manager, `docs/32`, D171).** Owner before the merge: step 7 on the Mac with a
   screenshot, the image size into the report, the AWS close-out (bill, delete the key, standing budget), the pull
   request with green `test` and `image`. Open: D16 on AWS (item 34). Next: Phase 9 (monitoring), plan first.
