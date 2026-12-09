# P01 Credit Default Risk — Phase 7 closing review

*6 December 2026. Manager's check that Phase 7 did what ADR 0012 committed to, that the single look at the test fold
was clean, and that everything is recorded before the merge. Branch `feature/phase7-policy`; the test result is commit
`209403d`, and the write-up is to be committed by the owner (below).*

## Verdict

**Phase 7 is complete. Merge it once the write-up is committed and CI passes.** The decision system was built, tuned,
frozen, confirmed and scored once, exactly as planned. Every change of plan was recorded before the data it touched was
read. The result passes every gate, the age gate at the owner's pre-set 0.75 fallback (D98).

## Did Phase 7 do what ADR 0012 committed to?

| Commitment | Done | Where |
| --- | --- | --- |
| Tune out of fold, confirm on validation, read the test fold once (D111) | Yes | `reports/decision_policy.md` §1–12; `reports/test_result.md` |
| No rule uses age or gender (D112) | Yes | Policy inputs: PD, amount, bureau status; a test shuffles age and gender and checks the decisions do not change |
| Reviewed files valued in expectation; honesty rule (D113, D115) | Yes | E3 and E3b; the band is reported as conditional on reviewer behaviour |
| E1–E4, E6, E7 run as specified (D114); E5 on test (D127) | Yes | Report §2–10; test E5 table |
| D53 rule (D116) and named reasons (D117) | Yes | 100% of possible declines named on validation and test; none hidden |
| D105 check at an equal decline rate (D118) | Yes | XGBoost C better on age; owner kept CatBoost (D129) |
| Gates and outcome meanings written before the test (D119), with D124 and D130 | Yes | `docs/19_phase7_preregistered_results.md`, written before validation; D130 before the test |
| Expected results written first (D121, D123, docs/19) | Yes | 8 of 8 out of fold; 4 of 6 on validation, both misses explained |
| Owner decisions (D122) | Yes | D128 (cap, capacity, D53, D13, false declines), D129 (model) |
| Outputs (D120) | Yes | `configs/phase7.yaml`, `credit_risk.policy`, `make policy` / `policy-test`, the reports, model card, Phase 7 report |

## Was the single look clean?

| Check | Result |
| --- | --- |
| One attempt | `reports/test_attempt.json` holds one entry (18:31, commit `b28d907`, no `--after-crash`) |
| Tied to a commit, clean tree | `git_commit` `b28d907`, `git_dirty: false` |
| Reference environment (D104) | macOS arm64 |
| Frozen policy unchanged | Fingerprint `a524b440a9fdd01f` in the result equals `configs/phase7.yaml` |
| Result committed untouched | `reports/test_result.md` regenerates byte for byte from the committed JSON; the result is its own commit (`209403d`) |
| Code reviewed before the look | `docs/21_manager_review_step8.md`, F1–F4 fixed |
| Nothing adjusted afterwards | No setting changed after the test; this write-up only reports the result |

## The result, read

| | Test | Gate | |
| --- | --- | --- | --- |
| Lift over approving everyone | +14.8% [+13.2%, +16.5%] | ≥ +10% | Pass, interval excludes zero |
| Declined | 9.91% | ≤ 10.5% | Pass |
| Default among auto-approved | 4.95% | ≤ 6.5% | Pass |
| Thin file | 0.932; profit above approve-all | ≥ 0.92 | Pass |
| Gender | 0.962 | ≥ 0.8 | Pass |
| Age | 0.794 [0.774, 0.814] | ≥ 0.8; fallback 0.75 | **Fallback (D98)**: no exception needed; stated in the model card |
| Reasons | 100%; 0 hidden | 100%; 0 | Pass |
| Against validation | No significant difference | D130 | No gap |

Two things I want on record:

- **The age result is honest, and it is marginal.** The target 0.8 was met on validation (0.8003) and missed on test
  (0.794). Both lie inside each other's noise. The fallback was set by the owner before Phase 7 and was not moved. The
  model card states which gate applied and why. Phase 9 must monitor it.
- **The band's value is a modelled value.** The +1.1 per 1,000 rests on reviewer behaviour that nobody has measured
  yet. Logging reviewer decisions from day one of deployment is the single most useful thing Phase 8 can add.

## Open items, after Phase 7

| # | Item | Closed by | When |
| --- | --- | --- | --- |
| 1 | Latency under 1 s at p99, reason codes at serving time (D16) | Phase 8 | Phase 8 |
| 2 | Serving-platform prediction check (D110); Linux already reproduces to 1e-16 | Phase 8 | Phase 8 |
| 3 | Log reviewer outcomes, so the catch rate and false-decline rate can be estimated (D08, D09, D113) | Phase 8 design; owner | Phase 8 |
| 4 | Monitor the age ratio, gender and age calibration (D106), the decline rate against the cap, and drift | Phase 9 | Phase 9 |
| 5 | XGBoost C as challenger (D129) | Phase 10 | Phase 10 |
| 6 | Real economics (D06–D09), then re-run the Phase 7 protocol | Owner, any time | — |
| 7 | Back up `data/models/` (now including `phase7/`) | Owner | Now (H1) |

## Merge (owner, on the Mac)

```bash
source .venv-lock/bin/activate
python -m pytest -q && python -m ruff check src scripts tests
make check-reports ARGS="baselines experiments evaluation decision_policy"   # four times "reproduces"
git add -A
git commit -m "Phase 7 write-up: model card, Phase 7 report, closing review, test column, README, decision log (D131)"
git push
gh pr create --base main --head feature/phase7-policy \
  --title "Phase 7: decision policy, validation, and the single test-fold result" \
  --body "Phase 7 per ADR 0012 (D111-D131). Test fold, read once: +14.8% [+13.2%, +16.5%] over approving everyone; every gate passes, age by the 0.75 fallback. See docs/22_phase7_report.md and docs/23_phase7_closing_review.md."
# after CI passes: merge on GitHub (or: gh pr merge --merge), then
git checkout main && git pull
git tag phase-7 && git push --tags
```

`reports/test_result.*` and `reports/test_attempt.json` must stay exactly as committed: they are the record of the one
look. The guard keeps `make policy-test` from running again while the result exists.
