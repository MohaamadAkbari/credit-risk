# P01 Credit Default Risk — iteration plan

*Phase 10, step 8a (ADR 0015 D288, D290); updated after the manager's review (`docs/57`, D380, D381). How the
deployed system is retrained, compared and changed, and what it would take to learn what it cannot learn now. Every
number comes from a committed report or decision, named beside it.*

**Recommendation (D290, D380): keep the champion, close the challenger.** The challenger passes every gate and is not
worse on validation (R5.2, R5.3). But no test that could show it is *better* reaches 80% power within the owner's
horizon of 2 years of enrolment plus the 12-month outcome wait (`reports/test_design.md`). Its validation edge stays
unverified. Nothing moves `production`.

**The challenger is closed (D380).** XGBoost C is no longer a candidate for promotion or for a test, and it is no
longer shadow-scored. Its committed policy, its shadow package and the step 5–6 reports stay on record. It reopens
only if:
1. traffic reaches about 3,800 applications a week, and `make test-design` rerun at that volume gives a primary
   design within the horizon; or
2. a retrain produces a new challenger, which then replaces it (section 2).

## 1. The systems as they stand

| Role | What | Where | Status |
| --- | --- | --- | --- |
| Champion | CatBoost C, seed 42, frozen policy `a524b440` (cutoff 0.18017, band threshold 10,936, 5% review capacity, D116's bureau-led review), release bundle `aa8cfa983572` | registry `credit-risk-system` v1, alias `production` (D141) | Serves every decision |
| Challenger | XGBoost C, seed 42, as stored (`data/models/phase6/xgb_C.pkl`), its own policy `1f5cf5e7` by D128's rule out of fold (cutoff 0.18997, band threshold 11,440) | `configs/challenger.yaml` (step 5a); shadow package `0d7049b7790f`, never registered (D337, D346) | Closed (D380), kept on record. Read once on validation (step 5b) and scored in shadow (step 6) |
| Shadow | The challenger scored offline from the decision log, through the served decision code (`make shadow`, D286, D348) | `data/models/phase10/shadow/` | Closed (D380), kept on record: S0–S4 were scored once; no further shadow scoring |

**What validation says (step 5b, `reports/challenger_5b.md`).** Both systems are under their own committed policies.
- Lift: challenger +14.57%, champion +13.96%.
- Age ratio among repayers: 0.819 against 0.800.
- Profit difference: +0.53% [+0.03%, +1.06%].
- Age-ratio difference: +0.019 [+0.009, +0.031].

This re-reads the fold D118 already read, so it can show the challenger is not worse, not that it is better (D285,
D342). Its band reading (0.982 against the champion's 1.161) is not a calibration advantage: the band was chosen on
the champion's own validation (D341).

**What the shadow shows (step 6, `reports/shadow.md`).** The two systems route 5.42% of S0's decisions differently,
4.86%–5.71% across S0–S4 (D351).
- In S0, the challenger alone approves 1,078 decisions and the champion alone 919.
- The challenger sends fewer files to review: 4.65% of decisions against 4.96% (D353).

## 2. Retraining (D284; step 4, `reports/retraining.md`)

- **How:** `make retrain ARGS="--config configs/retrain/<name>.yaml"`.
  - It fits with the code that built the champion (`fit_boost.fit_all`) and sets the policy by D128's rule on the
    candidate's own out-of-fold predictions.
  - It judges the candidate with Phase 7's gates on validation (D119, D124 conventions) and exports a passing CatBoost
    candidate with `serve.bundle.export`.
  - It never registers anything (D314).
- **Reproducible:** retraining the champion's config on the Mac gives its validation and out-of-fold predictions bit
  for bit (R4.1, D324). A failing candidate is refused and has no bundle (R4.2).
- **Rollback:** move `production` back to the earlier version and rebuild the image with `make image-bundle` (D141).
  It is rehearsed on a copy of the registry; the real one is hashed before and after (R4.3, D316).
- **Triggers:** each one starts `make retrain`. None moves `production`; promotion is the owner's decision (D195).

| Trigger | When |
| --- | --- |
| Schedule | Every 6 months of matured cohorts |
| Performance | An M7 alert (observed over expected defaults), once the outcome feed is trusted for the cohort (D310) |
| Drift | M3 or M4 (input or score drift) at alert level for 4 consecutive weeks |

- **A passing candidate becomes the new challenger.** It goes through what XGBoost C went through:
  1. a policy committed out of fold before validation is read (5a);
  2. one guarded read on validation (5b);
  3. shadow scoring from the log (step 6);
  4. a test design (below) before any promotion.

## 3. The test that could settle the challenger (D290, D294, D373; `reports/test_design.md`)

**The inputs were fixed before any calculation (D373):**
- **Effect:** D118's +0.73%, the challenger's profit over the champion's minus 1 (D375), with 5b's +0.53% as a
  sensitivity row.
- **Test settings:** α 0.05 two-sided, power 0.8, independent arms, and the difference in mean realised profit per
  application.
- **Variability:** the per-application profit SD on validation is about 115,000, against a mean profit of 44,498.
- **Traffic:** 2,000 applications a week.
- **Horizon:** 2 years of enrolment plus the 12-month wait.

| Design (D118's effect) | Per arm | Enrolment | Power within 2 years | Would fit 2 years at |
| --- | ---: | ---: | ---: | ---: |
| Whole traffic | 1,957,210 | 37.6 years | 0.09 | 37,639 applications a week |
| **Disagreement-only, routes differ (5.42%)** | 10,749 | 3.8 years | 0.53 | 3,812 applications a week |
| Disagreement-only, approval differs (3.84%) | 66,201 | 33.2 years | 0.10 | 33,150 applications a week |
| Disagreement-only, outright swaps (1.45%) | 1,075 | 1.4 years | 0.91 | 1,423 applications a week |

With 5b's smaller effect, every row is longer. The primary disagreement-only design would need 7.2 years.

**Why it is "keep the champion, close the challenger".** The verdict rests on D374's rule, which uses only the two
primary rows (whole traffic and routes differ, D118's effect), and neither fits the horizon. The primary design fits
at about 1.9 times today's volume. At the current volume it needs 3.8 years of enrolment and 4.8 years in all.

**The outright-swaps design (flagged in the report).** It randomises only the applications that one system approves and
the other declines outright. It would reach 80% power in 1.4 years. But it tests only the 36% of the profit difference
those applications carry. It says nothing about the review routes, where most of the disagreement lies. It is a
sensitivity row and does not change the verdict.

**If the test is ever run.** It needs one thing the service does not have: **both systems scored live at decision
time (D381).** An application can be randomised only if its two routes are known to differ when it arrives, and
step 6 built the shadow offline from the log (D347). With live dual scoring in place: randomise at decision time
among applications whose two routes differ, keep the reviewers blind to the arm, and read the outcomes at 12 months.
The cost is the profit the worse arm gives up: about 63 million in the primary design's currency units if the
challenger is truly better by D118's effect.

## 4. The two holdouts (O2, D214; design only)

Neither holdout is run. There is no live traffic, and each is a policy change the owner decides (D132, D214). The
sizes follow the precision targets proposed with this plan (D376).

**Random review holdout (D214).**
- **What:** a random share of the band's reviewed files is approved without review, so their outcomes arrive. This
  measures the band's *c* (observed over predicted defaults) in production. Today *c* comes from half A, and M8 rests
  on it.
- **Size:** 959 matured files for ±0.15 at 95%.
- **Cost:** the review gain forgone, 17,181 a file, 16.5 million in all.

| Share of band files held out | Enrolment | With the wait |
| --- | ---: | ---: |
| 5% | 220 weeks | 5.2 years |
| 10% | 110 weeks | 3.1 years |
| 20% | 55 weeks | 2.1 years |

**Reject-inference holdout.**
- **What:** a random share of declined applications is approved, so their outcomes arrive. This measures observed over
  expected defaults above the cutoff, where the champion never sees an outcome.
- **Why it matters:** it is the only way to learn whether the declines are right. It is also the only way to learn
  about the challenger's extra approvals. The 937 validation applicants that only the challenger approves (D343) are
  exactly the files the champion's log can never label.
- **Size:** 859 matured files for ±0.10 at 95%.
- **Cost:** the loss of approving them, 45,358 a file, 39.0 million in all. Declined applicants default at 29.4% on
  validation.

| Share of declines approved | Enrolment | With the wait |
| --- | ---: | ---: |
| 1% | 425 weeks | 9.2 years |
| 2% | 212 weeks | 5.1 years |
| 5% | 85 weeks | 2.6 years |

## 5. What would change the plan

- **More traffic.** At about 3,800 applications a week, the primary disagreement-only test fits the horizon.
  `make test-design` recomputes every row from the same inputs. The challenger reopens only then (D380), and the test
  also needs live dual scoring (D381).
- **A live outcome feed.** M7 and M9, and so the performance trigger, are only as good as the feed (D310). Until a feed
  owner reconciles granted loans monthly, the performance trigger is advisory.
- **A review holdout.** It would replace half A's *c* with production's, and end M8's dependence on a historical number
  (D214). M8 stays provisional until 1,200 matured band files, week 69 at today's volume (D371).
- **A better-founded fairness signal.** M6's estimated ratio tracks risk the model can see (S5, R7.3) and can miss risk
  it cannot (S2, D370). Only outcomes for declined applicants, from the reject-inference holdout, can close that gap.
