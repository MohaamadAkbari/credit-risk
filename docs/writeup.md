# Building a credit decision system that says what it cannot see

*Mohammad Akbari, December 2026. A write-up of P01, a credit default decision system built end to end on public data:
[repository](https://github.com/MohaamadAkbari/credit-risk), [model card](model_card.md),
[limitations](limitations.md).*

Most credit-risk projects stop at a ROC curve. This one goes further: from a business question to a served,
monitored and retrainable system. The parts I learned most from are the ones where the honest answer was "we can't
know that yet".

## The question

A lender wants to approve more applicants with little or no credit history, without raising losses. Every application
gets one of three answers: **approve, send to an underwriter, or decline**. Every decline must come with reasons, and
approval rates must stay fair across gender and age.

The economics set the cutoff, not a 0.5 threshold. With a 12% margin on a repaid loan and 60% of the principal lost on
a default, one default costs about as much as the margin on five good loans. The break-even risk is therefore about
16.7%. The economic values are assumptions, so every result is shown across a grid of them.

## The data

Home Credit's Kaggle data: 307,511 applications with outcomes, plus credit-bureau records and earlier loans. That is
58 million rows in eight tables. I checked every date against the application date for leakage, and split the
applications by person, so that no applicant appears in two folds. The pipeline builds 158 features.

Gender and age are not model inputs. Other columns can reconstruct them, though (ROC-AUC 0.89 for gender, R² 0.72 for
age), so fairness is judged on outcomes, not on what the model is given.

## From scorecard to decision system

- **Baselines first.** A 20-feature weight-of-evidence scorecard, the industry standard, earns +8.3% more profit than
  approving everyone. That is the bar.
- **Models.** Gradient boosting on all 158 features earns about +12.9%. A logistic regression on the same features
  gets +10.8%, so roughly half the gain is more data and half is non-linearity.
- **Choosing the model by a rule fixed in advance.** Eight candidates finished level on profit. The pre-registered
  rule picked the one with the best age ratio among repayers: CatBoost. The choice was then frozen.
- **The decision layer** is where the money is:
  - a cutoff where the system declines 10%, a cap I set;
  - a review band of about 5% of applications, sized to underwriter capacity by the expected value of a review;
  - a rule that sends declines driven by missing bureau history to a human first, since "you have no credit history"
    may not be given as a reason;
  - up to four named reasons per decline, from SHAP values.

**The test fold was scored once.** The system gains **+14.8% [+13.2%, +16.5%]** in profit over approving everyone,
and +3.4% [+2.6%, +4.3%] over the scorecard. It declines 9.9%, and 4.95% of auto-approved loans default.

The age gate is the part I would tell a hiring manager about. The target was 0.8: repayers under 25 should be
approved at least 0.8 times as often as the best-served band. The system reached 0.794. Before the test, and after
seeing that every Phase 5 candidate sat between 0.74 and 0.79, I set a fallback of 0.75. The system passes
that fallback. Every summary says so, rather than calling it a pass at 0.8.

## Serving it without changing it

The service rebuilds features from an applicant's raw records with the training code. On all 261,384 training and
validation applicants, **0 of 41.3 million feature values differ**. Every decision and reason equals the offline
system's.

It runs in a container built from the model registry, and it gave the same answers in-process, on arm64 and amd64,
and on AWS. Under 10 concurrent clients on AWS, the p99 latency was 1.58 s. That is inside the 2 s target I set after
the measurement, and outside the original 1 s. The record says both.

## Monitoring, judged before it ran

Nine monitors read the service's own decision log. Their alert levels were fitted on half the validation data, for at
most one false alert a quarter. Five simulated scenarios tested them: stable, a real population shift, a young
thin-file campaign, a lost bureau feed, and silent decay in one segment.

**Against expectations written before any run, the record is 2 of 11.** Each failure has a stated cause: two
monitoring defects (fixed), four predictions about the system that turned out wrong, three rules tighter than their
own noise, and two true readings of business limits. Even so, the monitors caught a lost bureau feed in its first
week, on exactly the bureau inputs. They caught the segment decay four simulated weeks after it began. I wrote up the
lost feed as a postmortem.

## Iterating, and what I could not test

The last phase closed the loop as far as a project without live traffic can:

- **An outcome feed**, so the performance monitors could run in production.
- **Tools for a lost bureau feed:** a `bureau_status` field, a pause switch, an upstream count check, and a command
  that re-decides affected applicants with full records.
- **Retraining with gates.** Retrained from its config, the champion came back bit for bit. Candidates built to fail
  were refused. Rollback was rehearsed on a copy of the registry.
- **A challenger, XGBoost.** Its policy was committed before validation was read, it was read on validation once,
  then scored in shadow from the decision log.
- **A fairness scenario with outcomes.** It shifted young applicants' risk. The fairness monitor caught it in week
  13, the first week its window allowed.

All 17 judged pre-registered expectations passed. Two had to be corrected on the record along the way: one was
restated before its result counted, and one pre-registered number was simply wrong.

**The challenger was not worse, and I could not show it was better.** On validation it earned +0.53% more profit
[+0.03%, +1.06%]. But that fold had been read before, so the comparison is not new evidence. An A/B test is the
experiment that would be. At 2,000 applications a week, randomising everyone would take 37.6 years. Randomising only
the 5.42% of applications where the two systems disagree would take 3.8 years, against my horizon of two. So
the rule written in advance says: **keep the champion, close the challenger.** It reopens at about 3,800 applications
a week.

## The limit underneath everything

**Outcomes exist only for loans that were granted.** The model has never seen how a declined applicant would have
repaid. In production it never will, because it declines them. The cutoff can be checked only below it. The
challenger's extra approvals can never be judged from the champion's log. And the fairness estimate can tell risk
the model sees from risk it misses only with outcomes for declined applicants.

The way to learn this is to approve a random share of declines. I sized that holdout: 859 matured loans, about 39
million in losses, and 2.6 to 9.2 years, depending on the share. It is a business decision, not a modelling one, so
it is designed and not run.

## What I would do differently, and next

- **Keep the fold models.** A diagnostic in the last phase needed models the training code had thrown away, so the
  champion had to be refitted to recover them.
- **Write expected results with their null pass probabilities from the start.** I did this only in the last phase,
  and it made every result easier to judge.
- **Next:** a live outcome feed, the review holdout, and more traffic. Each changes what the system can learn; the
  [iteration plan](iteration_plan.md) says how.

## How it was built

I directed the project and made every decision that changes what the system does. An AI assistant (Claude) did the
engineering and wrote reviews of it, in separate roles, on my instructions. Every decision is in the
[decision log](decision_log.md) with its reason and the alternatives considered, and every reported number is
rebuilt by `make check-reports`. The [governance pack](governance.md) says what this setup lacks: an independent
reviewer.
