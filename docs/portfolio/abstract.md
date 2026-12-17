### Credit decision system: approve, review or decline for profit, with reasons and fairness checks

[![Test fold, scored once: the decision system earns 76.1 per 1,000 of principal against 66.3 for approving everyone (+14.8%) and 73.6 for an industry scorecard](credit-risk-card.png)](https://claude.ai/artifact/LmHQvEXXpw7BGQSRdBEW1U)

An end-to-end credit decision system built on 307,511 Home Credit loan applications (58 million rows in eight
tables). A calibrated CatBoost model feeds a profit-based policy that approves, sends to an underwriter or declines
each application, gives four named reasons for every decline, and is audited for approval-rate fairness by gender and
age. Scored once on a held-out test fold, it earns **+14.8% [+13.2%, +16.5%]** more profit than approving everyone
and **+3.4%** more than an industry scorecard, declining 9.9% of applications. The system is served as a FastAPI
service whose answers match the offline system on all 261,384 training and validation applicants, monitored by nine
monitors on its own decision log, and retrained behind gates with a rehearsed rollback. Every decision (D01–D398) is
logged with its reason, and every reported number is rebuilt from code.

**[Read the full report](https://claude.ai/artifact/LmHQvEXXpw7BGQSRdBEW1U)** ·
[Repository](https://github.com/MohaamadAkbari/credit-risk)

*Python · scikit-learn · LightGBM · XGBoost · CatBoost · MLflow · FastAPI · Docker · AWS*
