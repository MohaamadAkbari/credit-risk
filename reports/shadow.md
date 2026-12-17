# Phase 10 step 6: the challenger in shadow, from the decision log (ADR 0015 D286, D345, D346)

The champion decides; the service is unchanged. Each logged decision's 158 inputs are scored by XGBoost C under its committed policy `1f5cf5e7` through the service's own decision code (shadow package `0d7049b7790f`, from `data/models/phase6/xgb_C.pkl`; reasons, features and schema from release bundle `aa8cfa983572`). Regenerate: `make check-reports ARGS=shadow` (every table recomputed twice and required back exactly).

**R6.1 (deterministic): pass.**

| Run | Decisions | Applicants | Every decision scored | Second run identical | Stored table reproduced | Log files unchanged | Unknown category values |
|---|---|---|---|---|---|---|---|
| S0 | 52,000 | 20,739 | yes | yes | yes | yes | 0 |
| S1 | 52,000 | 31,999 | yes | yes | yes | yes | 0 |
| S2 | 52,000 | 20,418 | yes | yes | yes | yes | 0 |
| S3 | 52,000 | 20,611 | yes | yes | yes | yes | 0 |
| S4 | 52,000 | 20,608 | yes | yes | yes | yes | 0 |

**S0 against the challenger's stored validation PDs (D345):** 52,000 of 52,000 decisions matched to their applicant; largest difference 0.00e+00 (tolerance 1e-07); 52,000 identical. Within tolerance: yes.

## Where the two systems decide differently (reported, not judged)

| Run | Decided differently | Share | Only the challenger approves | Only the champion approves |
|---|---|---|---|---|
| S0 | 2,820 | 5.42% | 1,078 | 919 |
| S1 | 2,527 | 4.86% | 993 | 804 |
| S2 | 2,967 | 5.71% | 1,134 | 995 |
| S3 | 2,906 | 5.59% | 998 | 1,079 |
| S4 | 2,855 | 5.49% | 1,061 | 1,004 |

By route, champion to challenger:

| Run | approve->review | approve->decline | review->approve | review->decline | decline->approve | decline->review |
|---|---|---|---|---|---|---|
| S0 | 601 | 318 | 641 | 473 | 437 | 350 |
| S1 | 516 | 288 | 524 | 394 | 469 | 336 |
| S2 | 594 | 401 | 624 | 457 | 510 | 381 |
| S3 | 704 | 375 | 583 | 498 | 415 | 331 |
| S4 | 662 | 342 | 637 | 443 | 424 | 347 |

S0 is the reference run (half B, nothing changed): its share is the one step 8's disagreement-only design uses (D294, D343). The decisions only the challenger approves are the ones whose outcomes never arrive while the champion decides (D288). A review's final decision depends on the reviewer, so the share counts routes, an upper bound on final decisions (D343).
