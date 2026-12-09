"""Phase 7: the decision policy around the frozen model (ADR 0012, D111-D122).

    rules        approve / review / decline from a predicted PD; value of a reviewed file (D113); the review band
                 by expected money gain; the conformal "unsure" zone (E4)
    metrics      what a policy earns and whom it approves, with reviewer outcomes in expectation; paired bootstrap
    data         predictions and outcomes of one fold (out-of-fold training, validation; test only through the guard)
    experiments  E1-E4, E6, E7 on out-of-fold predictions; the validation confirmation of a frozen policy
    run          `make policy` -> reports/decision_policy.md / .json
"""
