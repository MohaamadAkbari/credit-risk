# Phase 10 step 7a: S5's strength, chosen on half A (ADR 0015 D287, D296; D354, D355)

2,000 simulated series per strength, built as v2's three-level null (D232) from half A; the restriction from week 5 with common random numbers (strength 0 is the null twin). M6 against `configs/monitoring_v2.yaml` (`559a1ada`): age band alert below 0.7437 (budget) or 0.75 (fixed); gender below 0.9427 or 0.80. Half B is not read. Regenerate: `make s5-report` (from the stored series).

| Row | Definition | Committed |
|---|---|---|
| R7.1 | an M6 age-band alert in weeks 13-17 at the chosen strength | strength **0.5**; probability 0.9540 (SE 0.0047) |
| R7.2 | the twin: no M6 alert (four lines) in weeks 13-26 | 0.9890 (SE 0.0023); committed (at least 0.9) |
| R7.3 | estimated against true age-band ratio, pooled weeks 5-17 | tolerance 0.027; coverage 0.9050 |

At the chosen strength the simulated age-band ratios average 0.6973 estimated and 0.6994 true over weeks 5-17; the twin's average 0.8101 and 0.8115.

The first stored chunk of 100 series, recomputed on this machine, is identical: yes. R7.1's estimate is a Monte Carlo number: its 95% interval is [0.945, 0.963]; the strength is the smallest on the grid whose estimate reaches 0.95, as written before the simulation.

## Detection by strength

| Strength | P(age-band alert in weeks 13-17) | P(no M6 alert, weeks 13-26) |
|---|---|---|
| 0.0 | 0.0055 | 0.9890 |
| 0.05 | 0.0205 | 0.9570 |
| 0.1 | 0.0595 | 0.8915 |
| 0.15 | 0.1480 | 0.7705 |
| 0.2 | 0.2705 | 0.6025 |
| 0.25 | 0.4265 | 0.4430 |
| 0.3 | 0.5850 | 0.2890 |
| 0.35 | 0.7350 | 0.1610 |
| 0.4 | 0.8450 | 0.0830 |
| 0.45 | 0.9095 | 0.0405 |
| 0.5 | 0.9540 | 0.0155 |
| 0.55 | 0.9805 | 0.0050 |
| 0.6 | 0.9920 | 0.0015 |
| 0.65 | 0.9975 | 0.0005 |
| 0.7 | 0.9995 | 0.0000 |
| 0.75 | 1.0000 | 0.0000 |
| 0.8 | 1.0000 | 0.0000 |
| 0.85 | 1.0000 | 0.0000 |
| 0.9 | 1.0000 | 0.0000 |
| 0.95 | 1.0000 | 0.0000 |
| 1.0 | 1.0000 | 0.0000 |

`configs/s5.yaml` `dcd6809f`: strength 0.5; matches this simulation yes.
