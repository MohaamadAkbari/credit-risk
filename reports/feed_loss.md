# P01 Credit Default Risk — the feed-loss tools on the stored S0 and S3 runs (R3.2–R3.4)

*ADR 0015, D283, D289. Every week here is simulated and the data has no dates (D177). Nothing is sent to the service; the stored Phase 9 logs are only read. S3 is incident 001: from week 9, 600 applications a week are sent without their bureau records. Rebuilt by `make check-reports ARGS=feed_loss`.*

| Row | What | Result |
| --- | --- | --- |
| R3.2 | F2 shortfall equals the records the hook removed, every week; 0 before week 9 and in S0 | **pass** |
| R3.3 | `redecide` on S3's affected decisions equals the stored full-record decisions | **pass** |
| R3.4 | F1 share limit: no alert in S0, an alert in S3's week 9 | **pass** |

## R3.2 — the upstream count confirms the loss

The upstream count is each week's planned applications whose applicants have bureau records with full records; the log's count is the decisions logged with `BUR_NO_RECORD = 0`.

| Run | Upstream with records | Logged with records | Shortfall | Weeks confirmed | Equal to the hook every week |
| --- | ---: | ---: | ---: | --- | --- |
| S0 | 44,511 | 44,511 | 0 | none | yes |
| S3 | 44,640 | 35,345 | 9,295 | 9–26 (18) | yes |

S3's shortfall is 9,295: the affected applications whose applicants have records. ADR 0015's R3.2 wrote 9,291, which is incident 001's count over the 10,794 affected applications its baseline covers; the hook itself gives the number above (D303).

## R3.3 — re-deciding with full records

`redecide` rescored 10,800 decisions (8,606 applicants) with their full records. 10,794 have a stored full-record decision of the same applicant; 6 do not.

| Compared with the stored full-record decision | Count |
| --- | ---: |
| Decision equal | 10,794 of 10,794 |
| Route equal | 10,794 of 10,794 |
| PD within 1e-12 | yes |
| Decisions the full records change | 595 (incident 001: 595 of the 10,794 it covers) |
| ... and route only, same decision | 10 |

| As sent → with full records | Decisions |
| --- | ---: |
| approve -> approve | 8,925 |
| approve -> decline | 45 |
| approve -> review | 127 |
| decline -> approve | 119 |
| decline -> decline | 965 |
| decline -> review | 103 |
| review -> approve | 154 |
| review -> decline | 47 |
| review -> review | 315 |

## R3.4 — the share of decisions without bureau records

Limit: half A's share 0.1464 (3,377 of 23,064) plus 0.05 = **0.1964**; `configs/feed_health.yaml` reproduces: yes.

| Run | Weekly share, lowest–highest | Alert weeks |
| --- | --- | --- |
| S0 | 0.1265–0.1580 | none |
| S3 | 0.1315–0.4130 | 9–26 (18) |

F1 says the inputs look thin; only F2 says why. A wave of thin-file applicants would raise F1 too (S2).
