"""Phase 9: monitoring the served system from its own decision log (ADR 0014, D176-D195, D207-D262).

Nothing here is imported by `credit_risk.serve`, and nothing here changes what decides (D132, D176).

    halves     validation split into half A (reference, thresholds) and half B (scenarios), over persons (D176)
    log        one reader for the decision log, SQLite or JSON lines, with identical results (D179)
    profile    the reference profile: PSI bins, reference proportions and rates, importances (D180)
    reference  `make monitor-reference`: half A through the API into a log, then the profile and its report
    stats      PSI, the exact Poisson interval, AUC
    schedule   when outcomes become visible (D178), and its inverse
    outcomes   simulated outcomes of granted files on the schedule; never sent to the service
    monitors   M1-M6 from per-week sums; rolling windows pool them (D181, D182)
    performance M7-M9: observed over expected, the reviewer estimator (D183, D193, D201), realised profit
    nulls      fast counts for null series: half-A rows to weekly sums without a log (D191), equal to `monitors`
    alerts     the frozen config (refused if its fingerprint differs), alert and warning rows, episodes (D184, D192)
    thresholds `make monitor-thresholds`: two-level nulls on half A, levels to the budget, validation, the D193 figure
                (v1: the record of step 6)
    thresholds_v2 `make monitor-thresholds-v2`: the same procedure on three-level nulls (D232), M8 on matured
                cohorts (D233): configs/monitoring_v2.yaml, the thresholds steps 6c and 7 run with
    scenarios  scenarios as data and three hooks (D186, D215)
    client     the in-process client writing both log forms, and an HTTP client
    replay     `make monitor-replay`: a scenario through the service, then simulated reviewers (D185, D194); torn
               decisions and reviews refused (D229)
    selfcheck  the harness end to end on a synthetic bundle (the CI step)
    expected   D187's expected results as judging rules, committed before any scenario runs (D221, D227)
    report     `make monitor-report`: one scenario's report from its stored log and outputs (D188, D225); with
               --version v2, the second reading beside the record (D234)
    run        `make monitor`: the statistics of a log and, with a frozen config (--config v1|v2), its alerts and
               episodes
    incident   incident 001 (S3) from stored data: the affected applications, their full-record decisions, the impact,
               and which alerts the lost feed caused (D247; reports/incident_001.md)
    container  step 8b: the owner's container runs against step 6, per scenario and as a report (D257;
               scripts/phase9_container_run.sh, reports/monitoring_container.md)
"""
