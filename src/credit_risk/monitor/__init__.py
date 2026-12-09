"""Phase 9: monitoring the served system from its own decision log (ADR 0014, D176-D195).

Nothing here is imported by `credit_risk.serve`, and nothing here changes what decides (D132, D176).

    halves     validation split into half A (reference, thresholds) and half B (scenarios), over persons (D176)
    log        one reader for the decision log, SQLite or JSON lines, with identical results (D179)
    profile    the reference profile: PSI bins, reference proportions and rates, importances (D180)
    reference  `make monitor-reference`: half A through the API into a log, then the profile and its report
"""
