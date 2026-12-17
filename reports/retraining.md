# Retraining with gates and rollback (Phase 10 step 4)

ADR 0015, D284; pre-registered rows R4.1-R4.3. Regenerate: `make retraining-report` (reads the stored results of `make retrain` and `make retrain-registry-test`; fits nothing).

| Row | Pre-registered | Result |
|---|---|---|
| R4.1 | `make retrain` of the champion's config on the Mac gives its validation PDs bit-identically (about 0.95) | pass |
| R4.2 | the shuffled-label and 12%-cutoff candidates are refused (deterministic) | shuffled pass, cap12 pass |
| R4.3 | `production` moved to a test version and back on a copy; the real registry untouched (deterministic) | pass |

## R4.1 The champion, retrained

Machine: Darwin arm64. CatBoost C, seed 42, from `configs/phase6.yaml` through `fit_boost.fit_all` (the code of `make fit-boost`), its policy by D128's rule on its own out-of-fold predictions, gated by Phase 7's `confirm.measure` on validation, exported by `serve.bundle.export` (the code of `make bundle`).

| Check | Result |
|---|---|
| Rounds (champion 4146) | 4146 |
| Validation PDs bit-identical (max difference) | yes (0) |
| Out-of-fold PDs bit-identical (max difference) | yes (0) |
| Policy fingerprint | `a524b440` (the frozen one) |
| Model content identical to the served bundle's (CatBoost JSON without `model_info`, D319) | yes |
| `model.cbm` bytes identical (information only: the file holds a GUID, a time and the snapshot folder) | no |
| Every gate passed | yes |
| Gates and numbers as Phase 7's validation reading | gates yes; 37 of 37 numbers equal |

## R4.2 Two candidates that must be refused

| Candidate | Machine | Lift | Declined | Failed gates | Expected | Bundle | Result |
|---|---|---|---|---|---|---|---|
| shuffled | Darwin arm64 | +0.34% | 0.04% | default_d13, lift_d12 | lift_d12 | none | pass |
| cap12 | Darwin arm64 | +14.47% | 11.91% | decline_cap_d14 | decline_cap_d14 | none | pass |

shuffled: CatBoost C on permuted training labels (validation keeps its true outcomes). cap12: the stored champion with its cutoff set out of fold for 12% declines, below break-even (`retrain.rate_cutoff`); its policy keeps D14's binding 10% cap.

Gates: lift >= +10% (D12); default among auto-approved <= 6.5% (D13); declined <= 10.5% (D14, D124); thin-file profit (D72); thin-file approval ratio >= 0.92 (D72); gender ratio >= 0.8 (D73); age ratio >= 0.8, fallback 0.75 (D73, D98); reasons complete (D126).

## R4.3 Promotion and rollback on a copy of the registry

Machine: Darwin arm64. The database and the artefact folder were copied, 4 URIs in the copy repointed to the copied artefacts, and the candidate (`champion`, bundle `f2844aefa823`) registered there as version 2 with the alias `challenger`.

| Step | Result |
|---|---|
| Real registry before | `production` = v1; sha256 `f72d4dabef318b74` |
| Promote: `production` -> v2; `check` and download | check yes; candidate's bundle yes |
| Roll back: `production` -> v1; `check` and download | check yes; byte-identical to the served bundle yes; policy `a524b440` |
| Failed candidates refused | cap12 yes, shuffled yes |
| Real registry after | `production` = v1; sha256 `f72d4dabef318b74` (unchanged) |
