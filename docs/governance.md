# P01 Credit Default Risk — model governance pack

*Phase 10, step 8c (ADR 0015 D288; `docs/58`, D388, D389). 16 December 2026.*

**What this is.** The project's records, filed under the headings of OSFI's *Guideline E-23 – Model Risk Management
(2027)*. The guideline was published on 11 September 2025 and takes effect on 1 May 2027
(https://www.osfi-bsif.gc.ca/node/1893, read on 16 December 2026). Its headings and Appendix 1's inventory fields
are used as written there.

**What this is not.** It is not a claim of compliance. P01 is a portfolio project, not a federally regulated
financial institution, and the guideline does not apply to it. There is no institution, no enterprise framework and
no independent model reviewer. Where the guideline expects something P01 does not have, this pack says so under that
heading.

**Roles in this project.** The owner, Mohammad Akbari, makes every decision that changes what the system does. The
"manager" and "engineer" roles in the records (`docs/04`–`docs/58`) were played by an AI assistant, Claude, on the
owner's instructions. The manager's reviews challenge the engineer's work, but they are not independent model review:
both roles answer to one person, and the same assistant played both.

## Model inventory (Appendix 1)

Every field of Appendix 1, for the two models the project built for production use. The WoE scorecard (Phase 4) and
the other Phase 5–6 candidates were benchmarks, never deployed, and are not listed.

| Field | Champion | Challenger |
| --- | --- | --- |
| Model ID | `cat_C-s42/policy-a524b440/bundle-aa8cfa983572` (`reports/registry.md`) | XGBoost C, seed 42, policy `1f5cf5e7`, shadow package `0d7049b7790f` (`configs/challenger.yaml`, D346) |
| Name and description | Credit default decision system: a CatBoost PD model on 158 features, a cost-based cutoff, a 5% review band, D116's bureau-led review and up to four named decline reasons (`docs/model_card.md`) | The same decision code around XGBoost C, with its own policy set by D128's rule out of fold (D328) |
| Risk rating | High (illustrative; criteria below) | Not rated: never deployed |
| Owner | Mohammad Akbari | Mohammad Akbari |
| Developer | The project (owner and AI assistant) | The project (owner and AI assistant) |
| Origin | Internal. One input is a vendor's: the external credit scores (`EXT_SOURCE_*`), which lead 70% of test declines (`docs/model_card.md`) | Internal; the same vendor inputs |
| Version | MLflow `credit-risk-system` version 1 (D141) | Not registered (D346) |
| Production deployment date | Registered with alias `production` on 7 December 2026 (`3df6912`). Served from the image on the Mac and in one AWS session, torn down the same day (`docs/31_phase8_report.md`); no live traffic | None. Scored offline in shadow on S0–S4 (D350) |
| Reviewer | The project's manager role (`docs/04`–`docs/58`). **Not independent** (see D.2, model review) | The same |
| Approver | The owner: the frozen choice (D105), the policy (D128), the 2 s target (D173), Phase 10's options (D281, D298) | The owner: closed by D290's rule (D380) |
| Dependencies | The release bundle (model, policy, reasons, schema, hashes; D152); the feature code (`src/credit_risk/features/`); pandas below 3 (D168); CatBoost 1.2.10 | XGBoost (CPU build), the release bundle's reasons and schema (D346) |
| Data sources | Home Credit Default Risk, Kaggle: 307,511 labelled applications in eight tables (`data/README.md`) | The same |
| Approved uses | Approve, review or decline unsecured consumer-loan applications with reasons (`docs/model_card.md`, intended use) | None |
| Limitations | `docs/limitations.md` | `docs/limitations.md` ("Evidence about the challenger") |
| Last review date | 16 December 2026: the closing review (`docs/60_p01_closing_review.md`, D397) | 16 December 2026 (`docs/57`, D380) |
| Monitoring status | M1–M9 built and tested on simulated weeks (ADR 0014; `docs/runbook.md`). M7–M9 need an outcome feed that live use does not have (D253, D310) | Not monitored: closed (D380) |
| Next review date | On any retraining trigger, and at least every 6 months of matured cohorts (`docs/iteration_plan.md`, section 2) | Only if it reopens (D380) |
| Status | In production behind the alias `production`, which Phase 10 never moved (D280) | **Decommissioned as a candidate (D380), kept on record** |

## B. Enterprise-wide model risk management

### B.1 Organizational enablement

One person owns, develops and approves; see the roles above. There is no reporting line to a separate risk function.
**Gap:** the separation of development, review and approval that the guideline's organisational expectations rest on.

### B.2 Model risk management framework

None at the enterprise level. The project's own framework is its decision log (`docs/decision_log.md`, D01–D398),
its architecture decision records (`docs/decisions/0001`–`0015`) and the controls in D.1. **Gap:** an enterprise
framework.

### B.3 Use of models

The approved use, and the uses ruled out, are in the model card's intended-use section. The system decides with
reasons on every decline (D117), never uses age or gender as an input or a rule (D23, D112), and sends 5% of
applications to a human reviewer (D128).

## C. Risk-based approach to model risk management

### C.1 Model identification

The deployed system is one model for inventory purposes: the PD model and its decision policy are released, served
and registered together as one bundle (D141, D152). The monitors (ADR 0014) are not in the inventory. They compute
statistics with fixed thresholds and make no decision, except M6's fairness estimate, which is a model-based estimate
(D182). Its limits are in `docs/limitations.md`.

### C.2 Model risk rating

**An illustration, not a rating by any framework.** The criteria are the engineer's, not the guideline's:

| Criterion | Reading | Source |
| --- | --- | --- |
| What it decides | Every application, automatically, except the 5% sent to review | D128 |
| Financial impact | Profit and losses on every loan granted; the cutoff sits on assumed economics | D06–D09, E2 |
| Complexity | 4,146 boosted trees on 158 features; explained by SHAP reason groups | `docs/model_card.md` |
| Fairness exposure | The age ratio passes only the owner's 0.75 fallback (0.794 on test) | D98 |
| Data limits | Outcomes only for granted loans; no dates | `docs/limitations.md` |
| Monitoring gaps | No live outcome feed; M8 provisional until week 69 | D253, D371 |

On these readings the champion would rate high. The rating sets nothing in P01: no rule in the project depends on it.

### C.3 Risk management intensity

What a high rating would call for, and what P01 did instead:

| Practice | In P01 | Gap |
| --- | --- | --- |
| Independent review before use | The manager's reviews; the test fold read once (D92) | Not independent (see the roles above) |
| Approval by someone other than the developer | The owner approves | The owner is also a developer |
| Documented limits | `docs/limitations.md`, the model card | — |
| Ongoing monitoring | M1–M9, the runbook, feed-loss tools | Performance monitors need a feed that does not exist |
| Periodic revalidation | Retraining with gates, triggers (D284) | Never run on new data (D387) |

## D. Model lifecycle management

### D.1 Policies, procedures and controls

P01 has no model-risk policy. These controls stand in its place, and each is enforced in code or recorded in a
decision:

- **Pre-registration.** Expected results and judging rules are written before any run, with null pass probabilities
  from Phase 10 (D278, D289). A wrong prediction is recorded, not rewritten (D236, D303).
- **Gates.** Profit, default, thin-file and fairness gates are fixed before the models are scored (ADR 0006, D119).
- **One-read guards.** The test fold is read once, and `make policy-test` refuses to run again (D92). The
  challenger's validation read (D338) and S5's run (D364) refuse a dirty tree or an uncommitted config.
- **Reproduction.** Committed reports are rebuilt and compared by `make check-reports`. The reference environment is
  locked (D104), and machine differences are recorded (D89, D301, D328).
- **Frozen system.** Nothing that decides changed after Phase 7, except serving code with bit-identical answers
  (D132, D280).

### D.2 Components of the model lifecycle

| Component | Records |
| --- | --- |
| **Model rationale** | `docs/01_problem_brief.md`; the metric and economics (ADR 0001–0003); targets and gates (ADR 0006) |
| **Model data** | `data/README.md` (data card), `reports/leakage_table.md`, the person-grouped split (`configs/split_manifest.json`), `make validate` against the recorded release |
| **Model development** | Baselines (ADR 0005), experiments (ADR 0007, 0008), evaluation and the frozen choice (ADR 0009–0011, D105), the decision policy (ADR 0012, D128) |
| **Model review** | Manager reviews at every step (`docs/04`–`docs/58`); the test fold scored once (`reports/test_result.md`). **Gap:** no reviewer independent of development. Outcome analysis on live data is impossible without a feed |
| **Model approval** | The owner's decisions in `docs/decision_log.md`; promotion by moving the registry alias, the owner's decision only (D195) |
| **Model deployment** | `docs/deployment.md`; the parity gate on 261,384 applicants (`reports/serving_parity.md`); the image built from the registry (D141); R3.1 for Phase 10's serving changes (D311) |
| **Model monitoring** | ADR 0014, `docs/runbook.md`, `docs/incident_001.md`; Phase 10's outcome feed, feed-loss checks and S5 (`docs/59_phase10_report.md`) |
| **Model decommission** | Rollback rehearsed on a copy of the registry (R4.3, D316). The challenger is closed with its records kept (D380). Decision logs drop inputs after the outcome is known plus 3 months and keep the audit row (D175). **Gap:** no rule for retiring the champion itself |

**Changes to a deployed model.** The guideline has no separate change-control heading. In P01, a change reaches
production only as a new registry version: retrained with gates (D284), committed out of fold before validation is
read, read once, shadow-scored and tested, and then promoted by the owner (`docs/iteration_plan.md`, section 2).

## What P01 does not have, in one list

- An independent reviewer or a separate approver (B.1, C.3, D.2).
- An enterprise model-risk framework or policy (B.2, D.1).
- Monitoring of model performance in production: no outcome feed (D253).
- Revalidation on new data (D387).
- A rule for retiring the champion.
