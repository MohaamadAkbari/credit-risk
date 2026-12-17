# P01 Credit Default Risk — the outcome feed against the scenario path (R2.1)

*ADR 0015, D282, D289, D301. Every week here is simulated and the data has no dates (D177). Each stored scenario's outcome draw is written as a feed (one event per granted file: `default` at the week it becomes visible, `repaid_12m` at 12 months), checked by the feed's rules and turned back into an outcome table. **Exact** compares the feed path with the scenario path computed on this machine: the outcome tables, then M7–M9, the alerts and the episodes, after the Parquet write `make monitor` does. **Stored** compares with the Phase 9 v2 outputs written on the Linux VM: every row, key, alert and episode identical, float values within a relative 1e-9 (D260), because another platform's floating point moves the last digits. Rebuilt by `make check-reports ARGS=outcome_feed`.*

**R2.1: pass.**

| Run | Stored output | Events | Defaults | Repaid | Refused | M7–M9 rows | M7–M9 alerts | Exact: outcome table | Exact: M7–M9, alerts, episodes | Stored: same within 1e-9 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| S0 central | `data/models/phase9/S0/v2` | 46,627 | 2,620 | 44,007 | 0 | 4,564 | 17 | yes | yes | yes |
| S2 central | `data/models/phase9/S2/v2` | 46,035 | 2,734 | 43,301 | 0 | 4,534 | 30 | yes | yes | yes |
| S3 central | `data/models/phase9/S3/v2` | 46,582 | 2,584 | 43,998 | 0 | 4,569 | 3 | yes | yes | yes |
| S4 central | `data/models/phase9/S4/v2` | 46,660 | 3,427 | 43,233 | 0 | 4,569 | 181 | yes | yes | yes |
| S0 slow | `data/models/phase9/S0/v2/slow` | 46,627 | 2,620 | 44,007 | 0 | 4,564 | 0 | yes | yes | yes |
| S4 slow | `data/models/phase9/S4/v2/slow` | 46,660 | 3,427 | 43,233 | 0 | 4,569 | 103 | yes | yes | yes |

The largest relative difference from the stored outputs, per table, is in `outcome_feed.json`. S1 has no outcomes (its applicants come from Kaggle's unlabelled `application_test`), so it has no feed. R2.2, the feed's refusals, is held by `tests/test_feed.py`.
