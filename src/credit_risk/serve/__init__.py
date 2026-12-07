"""Phase 8: serve the frozen decision system exactly as Phase 7 tested it (ADR 0013, D132-D146).

    records  an applicant's raw records (application form, bureau report, history with the lender) -> the 158 features,
             with the training feature functions (D134)
    bundle   the release bundle: native CatBoost model, frozen policy, reason groups, feature list, input schema, hashes
             (D133); export from the Phase 6/7 artefacts and load with every hash checked (D132)
    scorer   features -> PD -> approve / review / decline -> applicant-facing reasons (D136)
    parity   `make serve-parity`: the release gate of D135 on training and validation applicants, and the in-process
             latency of D139 -> reports/serving_parity.md / .json

The serving modules (records, bundle, scorer) import neither scikit-learn nor the training code (D142).
"""
