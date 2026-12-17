# Phase 10 step 8a: the test that could settle the challenger, and O2's holdouts (ADR 0015 D288, D290)

Sized on validation from 5b's reading (both systems recomputed; R5.3's profit point +0.5294% equals the stored one: yes). Inputs fixed before any calculation (D373). Nothing is run. Regenerate: `make test-design`.

## D290's verdict: **keep the champion, close the challenger**

Conditions 1 (R5.2) and 2 (R5.3) hold (D340). Condition 3: no primary design reaches 80% power within 2 years of enrolment. The rule is D374's: only the primary rows decide; sensitivity rows are reported.

## The two designs

Two-sided alpha 0.05, power 0.8, independent arms, difference in mean realised profit per application; 2,000 applications a week; outcomes 52 weeks later; the horizon is 104 weeks of enrolment plus the wait (O6). Mean profit per application on validation: champion 44,498, challenger 44,734.

| Design | Effect | Share randomised | Effect per randomised application | SD (challenger / champion) | Per arm | Enrolment | Total | Power in 2 years | Profit forgone by the worse arm |
|---|---|---|---|---|---|---|---|---|---|
| whole traffic **(primary)** | D118 (primary) +0.73% | 100.00% | 325 | 114,349 / 115,050 | 1,957,210 | 37.6 years | 38.6 years | 0.09 | 635.8M |
| disagreement-only (routes differ) **(primary)** | D118 (primary) +0.73% | 5.42% | 5,884 | 149,825 / 158,032 | 10,749 | 3.8 years | 4.8 years | 0.53 | 63.3M |
| disagreement-only (approval differs) | D118 (primary) +0.73% | 3.84% | 2,531 | 164,026 / 164,723 | 66,201 | 33.2 years | 34.2 years | 0.10 | 167.6M |
| disagreement-only (outright swaps) | D118 (primary) +0.73% | 1.45% | 8,295 | 66,698 / 70,508 | 1,075 | 1.4 years | 2.4 years | 0.91 | 8.9M |
| whole traffic | 5b (sensitivity) +0.53% | 100.00% | 236 | 114,349 / 115,050 | 3,721,214 | 71.6 years | 72.6 years | 0.07 | 876.6M |
| disagreement-only (routes differ) | 5b (sensitivity) +0.53% | 5.42% | 4,268 | 149,825 / 158,032 | 20,437 | 7.2 years | 8.2 years | 0.31 | 87.2M |
| disagreement-only (approval differs) | 5b (sensitivity) +0.53% | 3.84% | 1,836 | 164,026 / 164,723 | 125,867 | 63.0 years | 64.0 years | 0.07 | 231.1M |
| disagreement-only (outright swaps) | 5b (sensitivity) +0.53% | 1.45% | 6,016 | 66,698 / 70,508 | 2,043 | 2.7 years | 3.7 years | 0.67 | 12.3M |

**whole traffic** would fit 2 years of enrolment at 37,639 applications a week (18.8 times today's 2,000).
**disagreement-only (routes differ)** would fit 2 years of enrolment at 3,812 applications a week (1.9 times today's 2,000).

**Flagged:** randomising only outright swaps (one system approves, the other declines, no review on either side) reaches 80% power in 1.4 years (0.91 within 2 years), but it tests only the 36% of the profit difference those applications carry, not the whole system. It is a sensitivity row: by D374 it does not change the verdict.

The disagreement-only rows assume the whole effect sits in the randomised applications in the share measured on validation (routes differ: 96.6% of the profit difference). A review's final decision depends on the reviewer, so routes differing is an upper bound on decisions differing (D343).

## O2's holdouts (design only)

**Random review holdout (D214):** approve a random share of the band's reviewed files without review, to measure the band's c to +-0.15 at 95%. Needs 959 matured files (band PD averages 0.151); costs the review gain forgone, 17,181 a file, 16.5M in all. The band receives 87 files a week.

| Holdout share | Enrolment | With the 12-month wait |
|---|---|---|
| 5% | 220 weeks | 5.2 years |
| 10% | 110 weeks | 3.1 years |
| 20% | 55 weeks | 2.1 years |

**Reject-inference holdout:** approve a random share of declines, to measure O/E above the cutoff to +-0.1 at 95%. Needs 859 matured files (declined PD averages 0.296; observed default rate on validation 29.4%); costs the loss of approving them, 45,358 a file, 39.0M in all. The champion declines 202 applications a week.

| Holdout share | Enrolment | With the 12-month wait |
|---|---|---|
| 1% | 425 weeks | 9.2 years |
| 2% | 212 weeks | 5.1 years |
| 5% | 85 weeks | 2.6 years |

The holdouts' precision targets are proposed with this design (D376); they change sizes, not the verdict.
