# R3. Published practice for a daily after-close review with small samples

Date written: 20 Nov 2026. Scope: web research, report only. No code was changed.

## 0. How to read this report

Each source has a read-status tag. Trust a claim only as far as its tag allows.

| Tag | Meaning |
|---|---|
| [F] | I downloaded the document and extracted its full text myself. I read the quoted passages. |
| [A] | I read only an abstract page, a publisher page or the fetch tool's summary of an HTML page. |
| [S] | I saw only a secondary description (search result text, a blog, a vendor help page). The primary source is NOT read. |

Rules I kept: neutral client identity, no personal data in any query or request, no sign-up, no purchase. Where a host refused (403 or 404), I did not try to bypass it. I used another public copy and say so.

"Own calculation" means I computed the number in this session with a short Python script (formulas from the cited papers). The script is `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/daily-review-research/tools/calc.py`.

"Inference" means my own conclusion from the sources. It is not a published claim.

## 1. The short answer

1. A few trades a day cannot measure a parameter. They can only detect faults. Faults are things the code can check without statistics: a stale quote, a missed exit, a rule that did not fire, a setting that did not load.
2. Every variant you look at is a trial. The best of N trials looks good by chance. The published fix is to count N and raise the bar as N grows (Bailey et al., Harvey and Liu).
3. Looking every day is also a multiple test. Own calculation: ten daily looks at a zero-edge change give a 19% chance of at least one "significant" result.
4. Stability comes from rules, not from care. The rules that have support: separate "enter" and "leave" thresholds (hysteresis), a dead zone, one change at a time, a cooling-off period, partial moves toward the evidence, and a budget of changes.
5. A change record must be written BEFORE the change, with its test and its check date. A lesson written after the outcome is a postdiction (Nosek et al. 2018).
6. Judge a change by a paired comparison on the same days (old rule against new rule), not by before and after. Both SR 11-7 and the Google canary chapter say this.
7. Judge across comparable days. In-sample tuning on a one-regime stretch can make the out-of-sample result worse, not only noisy (Bailey et al., Proposition 6.1).
8. Automation may compute, flag, propose and run shadow arms. It may tighten risk. A human approves anything that loosens risk or touches paper or real money.

## 2. Look-back windows and walk-forward analysis

### What the sources say

- Walk-forward analysis [S]. Optimise on a window. Test on the next, unseen window. Roll forward and repeat. Join the unseen pieces. Pardo introduced it in 1992 and expanded it in the 2008 book. In "anchored" mode the window start is fixed and the window grows. In "rolling" mode the window length is fixed. One secondary description says neither is better in every case. A vendor help page says a walk-forward run of at least 10 tests is more reliable [S, vendor page, not a study]. I did not read Pardo.
- Window length is a bias and variance trade-off. Pesaran and Timmermann (2007) [F, working-paper version]. If the process has a break, using only post-break data has low bias but high variance. They show it can be optimal to also use pre-break data when the break is not large. They propose cross-validation to choose the window, and combining forecasts from several window lengths.
- Hold-out is weak for small samples. Bailey, Borwein, López de Prado, Zhu, "The Probability of Backtest Overfitting" [F]: "hold-out is clearly inadequate for small samples". They cite Weiss and Kulikowski: do not hold out with fewer than 1,000 observations. Their example: a weekly strategy needs 20 years for a hold-out.
- Hold-out is rarely out of sample. Harvey and Liu, "Backtesting" (2015) [F]: if you retry after a failed test, the next test is not out of sample. If you know what the economy did, no historical test is truly out of sample. A 50-50 split loses true discoveries in the short in-sample half. A 90-10 split leaves too little out-of-sample data to tell good from bad.
- Walk-forward is one historical path [S]. López de Prado (Advances in Financial Machine Learning, ch. 12) is described as calling it a single scenario. The proposed fix is combinatorial purged cross-validation. At a few trades a day there are not enough observations to build many paths.
- Match the test frequency to the outcome horizon. SR 11-7 [F via FDIC copy]: back-testing compares outcomes with forecasts "at an observation frequency that matches the forecast horizon or performance window". When outcomes accumulate slowly, add "early warning" metrics over shorter periods. These are "not substitutes for back-testing, which should still be performed over the longer time period".
- Sharpe ratio noise. Lo (2002) [A]: for independent returns the standard error is about sqrt((1 + SR^2/2) / n). Serial correlation changes it a lot.
- Minimum backtest length (MinBTL). Bailey et al. (Notices of the AMS, 2014) [F]: MinBTL (years) is less than (2 ln N / E[max])^2. With 5 years of data, try no more than 45 independent configurations, or expect an in-sample annualised Sharpe of 1 with an out-of-sample Sharpe of 0. With 2 years, 7 configurations give the same result. MinBTL is "a necessary, non-sufficient condition".

### How it applies at a few trades a day

- Count the window in independent trades, not in days. At 1 to 2 trades a day for one strategy, a 20-trade window is 10 to 20 sessions. Section 9, table F has the numbers.
- Use two windows with two jobs. A short rolling window is an early-warning monitor. A long expanding window is the judge of a parameter. This follows SR 11-7 (early warning is a complement, not a substitute).
- Do not drop older days. Down-weight them or pool several windows (Pesaran and Timmermann). Inference: one week is too short to be the only window.
- A hold-out of the last few days is almost empty. At 20 trades a week the hold-out has about 4 trades. Use a paired same-day comparison instead (section 4).
- Review daily for faults. Review weekly for parameters. The weekly unit is my inference, not a published rule.

## 3. Overfitting from frequent re-tuning

### What the sources say

- Expected best of N null trials. Bailey et al. [F] give E[max of N] = (1 - gamma) Z^-1(1 - 1/N) + gamma Z^-1(1 - 1/(N e)) for N independent standard-normal trials (gamma = 0.5772). With N = 10 and true Sharpe zero, the best in-sample annualised Sharpe is expected near 1.57. Hold-out "does not take into account the number of trials attempted". A backtest that "does not report the number of trials N ... makes it impossible to assess the risk of overfitting".
- Probability of backtest overfitting (PBO). Same authors, Journal of Computational Finance 20(4), 2017 [F, Nov 2014 revision]. Method: combinatorially symmetric cross-validation (CSCV). Split the performance matrix of all trials into S blocks (S = 16 gives 12,780 combinations). For each combination, pick the best in-sample trial and see where it ranks out of sample. PBO is the share of combinations where it ranks below the median. It needs the whole matrix of trials, so you must keep every trial.
- Deflated Sharpe ratio (DSR). Bailey and López de Prado, Journal of Portfolio Management, 2014 [F]. DSR is a probabilistic Sharpe ratio whose threshold is raised for N trials, the variance of the trial Sharpe ratios, the sample length T, skewness and kurtosis. Their example: an annualised Sharpe of 2.5 over 5 years of daily data passes the 95% test after 46 independent trials. At the N the strategist actually reported (the value was lost in my text extraction), the DSR is about 0.90 and the investor refuses. The same result would pass at N = 46. If the returns were Normal it would pass up to N = 88, so non-Normality also hurt. They say trials are not independent in general and show how to estimate an "implied" N from average correlation (Appendix 3). They also say the winner's curse is "regression to the mean in the shrinkage estimation literature".
- When to stop testing. Same paper [F]: plan multiple testing in advance. A secretary-problem rule: sample about 1/e (37%) of the justified configurations, then take the first one that beats all earlier ones.
- Higher bar for a new finding. Harvey, Liu and Zhu (Review of Financial Studies, 2016) [A via search]: a new factor needs a t-ratio above 3.0, not 2.0. Harvey and Liu, "Backtesting" [F]: convert Sharpe to a t-ratio, adjust the p-value for the number of tests, convert back. The result is a "haircut". The haircut is nonlinear: marginal results lose most. It "depends on" the number of tests you assume. You must "take a stand" on that number.
- Peeking. Johari, Pekelis, Walsh (arXiv 2015; Operations Research 2022 with Koomen) [A]: fixed-sample p-values are "wholly unreliable" if you stop when the result looks good. "Always valid" p-values stay valid at any stopping time. McPherson (1974), quoted in a secondary summary [S]: ten unadjusted interim looks raise a nominal 5% error to nearly 20%. My own simulation agrees (section 9, table D).
- Small noisy samples exaggerate. Gelman and Carlin (2014) [A]: a significant result from a small noisy study is likely to overstate the size of the effect (Type M error) and can have the wrong sign (Type S error). Gelman and Stern (2006) [A]: "significant" in one period and "not significant" in the next is not itself evidence of a change.

### How many daily changes can a small sample support?

Short answer: almost none that the data can confirm. Own calculation, normal and independent trades (optimistic):

- 20 trades support 4 variants if you accept a lucky "best" per-trade Sharpe of 0.25. They support 1 variant if you want that lucky best to stay under 0.10.
- 80 trades support 45 variants at 0.25, but only 3 at 0.10.
- To detect a true edge of 0.1 sd per trade with 80% power, one test needs about 620 trades. Five tests need about 1,000.

A per-trade Sharpe of 0.1 is a guess at what a real edge for single-leg intraday options could look like. No source here measures it. The repository's own research ledger is the better source for that number.

Real trades are worse than this model. Trades on one underlying on one day move together, so the effective N of trades is smaller. Option P&L is skewed with fat tails, which raises the standard error (Lo; DSR paper).

## 4. Rules that stop flip-flopping

| Rule | What supports it | How to use it here |
|---|---|---|
| Hysteresis. Use different thresholds to enter a state and to leave it. | Dixit (1989) [A]: with switching costs, the optimal rule has separate entry and exit triggers, and the band is wide even when sunk costs are small. Gârleanu and Pedersen (2013) [A]: with trading costs, move only part way to the target. | A change has a cost: it restarts the evidence window and breaks attribution. Ask for stronger evidence to change a setting than to keep it. Ask for a stronger signal to reverse a change than to confirm it. |
| Dead zone. Ignore a proposed step smaller than some size. | SR 11-7 [F]: act when outcomes "consistently fall outside the bank's predetermined thresholds of acceptability". Adjustments follow "the principle of conservatism". | Fix the threshold before the data arrive. A step inside the dead zone is logged, not applied. |
| One change at a time. | Google SRE Workbook, canarying chapter [A]: metric changes must be "clearly attributable to the change"; run one canary at a time; before and after comparisons are weak because time itself changes metrics (the example is weekday against weekend). Sculley et al. 2015 [S]: ML systems entangle settings, so isolating one improvement is hard. | One parameter per strategy in flight. No second change until the first has its verdict. |
| Cooling-off period per parameter. | Follows from the two rows above. No source gives a number. | At least as long as it takes to gather the minimum independent trades for that strategy (section 9, table F). Inference. |
| Same sign in several windows. | PBO paper [F]: judge by rank stability across many partitions. Pesaran and Timmermann [F]: cross-validate across windows. Vendor guidance: at least 10 walk-forward tests [S]. | Weak with few trades. Own calculation: under zero edge, the same sign appears in 3 of 3 blocks 25% of the time, 4 of 4 12.5%, 5 of 5 6%. Use it as a veto only (no agreement means no change), never as proof. |
| Partial moves and shrinkage. | Efron and Morris (1977) [S]: shrinking 18 batting averages toward the grand mean predicted the rest of the season better than the raw averages. Jorion (1986) [A]: a Bayes-Stein estimator beat the sample mean in portfolio choice. DSR paper [F]: winner's curse is regression to the mean. | Move a setting a fraction of the way to the evidence. The fraction is n / (n + m) for a prior strength m (table E). Shrink toward a prior of "no edge after costs", not toward the sample mean. Coval and Shumway (2001) [A]: zero-beta at-the-money straddles lost about 3% a week on average. That is a reason for a negative or zero prior for long option premium. |
| Change budget. | SRE error budget [A]: releases continue while the budget lasts and stop when it is spent. Alpha-spending (Lan and DeMets 1983 [S]) and alpha-investing (Foster and Stine 2008 [S]; Javanmard and Montanari, arXiv 2016 [A]): a fixed pool of allowed false discoveries, spent test by test. Bonferroni splitting is the simplest version. | Give each week a fixed false-positive budget. Each proposed change spends part of it. Table C shows what that costs in trades. |

James-Stein shrinkage needs at least three means to give a gain. With four strategies the gain is small. This is a standard result that I did not open in a source. Treat it as unchecked.

## 5. Change control, registries and records

### What the sources say

- SR 11-7 (Fed and OCC, 4 Apr 2011) [F, read as the FDIC re-publication, FIL-22-2017]:
  - Code needs "rigorous quality and change control procedures ... cannot be altered except by approved parties, and ... all changes are logged and can be audited".
  - "Material changes to models should also be subject to validation."
  - "Parallel outcomes analysis, under which both the original and adjusted models' forecasts are tested against realized outcomes". If the adjusted model does not beat the original, more change or redesign is likely needed before it replaces the original.
  - Track overrides. A high override rate, or overrides that consistently help, show a model weakness.
  - The inventory holds: purpose, expected use and restrictions, inputs and sources, when it was last updated, exceptions to policy, who is responsible, dates of validation, and "the time frame during which the model is expected to remain valid".
  - Documentation must let "parties unfamiliar with a model" understand it. Review each model at least yearly.
  - I read the FDIC copy, not the Fed's page. The Fed URLs for SR 11-7 returned 404 to my fetch. I did not diff the two.
- SR 26-2 (Fed, FDIC, OCC, 17 Apr 2026) [F]. It "supersedes and replaces" SR 11-7. It is risk-based and tailored to materiality. It is shorter. It keeps: outcomes analysis, ongoing monitoring (is the model "performing as expected" given changes in market conditions), an inventory with "sufficient information to understand model risks", and documentation that supports "tracking of recommendations, responses, and exceptions". Footnote 3: generative AI and agentic AI models are NOT in scope. The principles still apply to traditional statistical and quantitative models and to non-generative AI models. If the learning loop uses a language model, no bank guidance covers that part.
- FINRA Regulatory Notice 15-09 (Mar 2015) [A]. Practices for algorithmic strategies: track new code and material changes, with review of test results and approvals scaled to the change; keep a basic summary of each strategy; archive code versions; deploy new strategies in limited pilots with a quick way to disable; test in a segregated environment; keep test records; review risk-control parameters periodically.
- EU RTS 6, Delegated Regulation 2017/589 [A]. Article 6: test before deployment or material update. A search snippet also says firms must keep records of any material software change. I did not confirm which article holds that sentence. Article 12: an immediate "kill" function for unexecuted orders.
- Knight Capital, SEC order, Release 34-70694, 16 Oct 2013 [F]. A new code path reused a flag that once meant something else. One of eight servers did not get the new code. No second person reviewed the deployment. No written deployment procedure existed. Old code stayed on the servers and had not been retested after a 2005 change. Loss: over $460 million in about 45 minutes. Lesson for a bot: never reuse the meaning of an existing setting. Review every deployment. The order says a written double-check would have caught it.
- Pre-registration. Nosek, Ebersole, DeHaven, Mellor, PNAS 2018 [A]. Commit to questions and the analysis plan before seeing outcomes. This keeps the line between prediction (new data, confirmatory) and postdiction (existing data, exploratory). Record deviations with reasons. Report every registered outcome. The authors admit limits: plans change mid-study; the evidence that pre-registration works is mostly correlational. Olken, Journal of Economic Perspectives 2015 [A], says pre-specification "comes at a cost". I did not read what the costs are. Leinweber and Sisk, as described in the Notices paper [F], published a rule and waited months for pure out-of-sample data ("model sequestration").
- After-action review. US Army TC 25-20 [S]: what was supposed to happen; what happened; why it differed; what to sustain and what to improve. A search result says TC 7-0.1 (2025) may now hold the procedure. I did not verify.
- Blameless postmortem. Google SRE book, "Postmortem Culture" [A]: define triggers before incidents; blame nobody; fix systems; review and publish. "An unreviewed postmortem might as well never have existed." The chapter does not say how to track action items to closure.
- Architecture decision record. Nygard (2011) [A]: title, context, decision, status (proposed, accepted, deprecated, superseded), consequences, all consequences and not only the good ones. Keep it to one or two pages. Never delete a reversed record. Mark it superseded.
- ML Test Score. Breck et al. (2017) [F]: model specs reviewed and checked in; "the impact of model staleness is known"; validate quality before serving, with a veto; "models can be quickly and safely rolled back"; practise the rollback because it is an emergency procedure.

### What a good change record holds

| Field | Why | Source |
|---|---|---|
| Change ID and previous value, new value, setting name | Auditable log; no reused meaning | SR 11-7; Knight order |
| Reason, written before the change | Separates prediction from postdiction | Nosek 2018 |
| Evidence: n independent trades, window, regime tags, number of variants examined (N) | Lets a later reader deflate the result | Bailey et al.; Harvey and Liu |
| Expected effect and its size, with the pass rule and a minimum n | A test that cannot fail is not a test | Nosek; SR 11-7 (thresholds) |
| Check date, or check at n trades, whichever is later | "Time frame during which the model is expected to remain valid" | SR 11-7 inventory |
| Comparison arm (old rule running in shadow on the same days) | Parallel outcomes analysis | SR 11-7; SRE canary |
| Rollback step and who may run it | Practised, quick, safe | ML Test Score; FINRA 15-09 |
| Approver and level (auto, shadow, human) | Approvals scaled to the change | FINRA 15-09 |
| Status: proposed, active, confirmed, not confirmed, insufficient, superseded | Keep history, never delete | Nygard |
| Link to the lesson or postmortem that caused it | Stops repeats | SRE postmortem; AAR |
| Verdict written by code on the check date | No self-grading | Sections 7 and 8 below |

## 6. Regime awareness

### What the sources say

- Regimes differ in mean, volatility and autocorrelation, and they persist. Ang and Timmermann, Annual Review of Financial Economics 2012 (NBER w17182) [A].
- Selection on a regime-bound stretch can hurt. Bailey et al., Notices, section 6 [F]. If performance has "memory" (a compensation effect), "IS backtest optimization is in fact detrimental to OOS performance". Proposition 6.1: with a global constraint, the better a configuration looks in sample, the worse it looks out of sample. In simple words: after a trending week, the setting that fits the trend will look best, and it will do worse when the market reverses.
- Breaks and windows. Pesaran and Timmermann [F]: with breaks, pre-break data can still help; use cross-validated or pooled windows.
- Time changes metrics. SRE canarying [A]: before and after comparisons are weak because of weekday and weekend effects. A control arm on the same time is better.
- Regime as a memorisation test. Benhenda (2026, Look-Ahead-Bench) [A] measures how much a language model's performance decays across market regimes to detect look-ahead bias.

### How it applies

Inference, not a published rule:

1. Tag each day by code, before any language model reads it. Suggested tags: realised-volatility bucket, trend or range day, gap size, event day (earnings, Fed, CPI, expiry), implied-volatility level. The tag rule is fixed in advance.
2. Judge a change inside comparable tags. If all the evidence comes from one tag, the verdict is "insufficient: regime-bound". It is never "confirmed".
3. Require the paired comparison (old rule against new rule on the same quotes). A paired comparison removes the regime from the difference.
4. Do not read a good week as evidence of a good setting. Under Proposition 6.1 it may be evidence of the opposite.
5. Long single-leg options earn or lose mainly on realised against implied volatility, so a volatility tag is the first one to add. The Coval and Shumway result is the prior.

## 7. Learning from mistakes: memory for automated agents

### What the sources say

- Reflexion. Shinn et al. (2023), arXiv 2303.11366 v4 [F]. The agent writes a verbal reflection after a failed trial and stores it in an episodic memory buffer. It reads that buffer on the next trial. No weights change. Reported gain: 91% pass@1 on HumanEval against 80% for GPT-4.
- Its own limits [F]:
  - "Policy optimization ... may still succumb to non-optimal local minima."
  - Memory is "a sliding window with maximum capacity": the paper keeps the last 1 to 3 reflections.
  - It relies on "the power of the LLM's self-evaluation capabilities ... and not having a formal guarantee for success".
  - It struggles where escape needs "extremely creative behavior" (WebShop).
  - Its tasks give clear success signals: tests pass, the environment says solved. A noisy daily P&L is a much weaker signal.
- Self-correction needs outside feedback. Huang et al., "Large Language Models Cannot Self-Correct Reasoning Yet" (ICLR 2024; arXiv 2310.01798) [A]: without external feedback, models struggle to self-correct and sometimes get worse.
- Look-ahead bias in language models. Look-Ahead-Bench (arXiv 2601.13770, Jan 2026) [A]: standard models show significant look-ahead bias. Other 2026 papers from a search, abstract only [S] (arXiv 2605.24564, 2512.23847, 2604.02279), say the same, and one says bias can leak through retrieved data and through the agent layer. I did not read them.
- A reflection written after the outcome is a postdiction (Nosek 2018).

### How it applies

Inference from the sources above:

1. The verdict on a past lesson must come from code on ledger data, never from a model grading itself.
2. A lesson is a hypothesis with a status, not a fact. Store these fields: the rule it implies, its scope (strategy, regime tag), n supporting trades, n contradicting trades, the date it was written, an expiry or re-check date, the change ID it caused.
3. Keep memory small and queryable. Retrieve lessons by matching scope. Do not paste the whole file into every prompt. Retire a lesson when new trades contradict it.
4. Count each lesson-driven change in N (section 3).
5. A lesson about a mechanical fault (the stop did not fire; the quote was stale) is different from a lesson about a parameter. The first is checkable at once and can become a test. The second needs the statistics in section 3.
6. The system must read lessons only through a forward pass on new days when you test whether the memory helps. A replay over old days with a model that knows those days is contaminated.

## 8. Automation: what can run unattended after the close

### What the sources say

- SR 11-7 [F]: ongoing monitoring and outcomes analysis are continuing processes. Adjustments need independent review and "the principle of conservatism".
- ML Test Score [F]: an automated system inspects a new model and either "bless[es] the model or veto[es] it". Rollback is a practised procedure.
- FINRA 15-09 [A]: monitors, alerts and reconciliations after deployment; limited pilots; a quick way to disable. Approvals "scaled to the change".
- RTS 6 Article 12 [A, snippet]: an emergency cancel-all function for unexecuted orders, with compliance staff always in contact with the people who can use it.
- Knight order [F]: the loss came from an unreviewed deployment and a missing automatic limit, not from a bad idea.
- Johari et al. [A]: valid inference under continuous monitoring is possible if you use the right method.
- SR 26-2 [F]: language-model agents are outside its scope. Add your own control for them.

### Suggested split (inference, built from the sources above)

| Class | Examples | Basis |
|---|---|---|
| Unattended, always | Pull the day's ledger and quotes. Run invariant checks (stale data, missed or late exits, rule violations, unfilled orders, setting loaded versus setting in force). Compute metrics. Tag the regime. Write the day's report. Write a proposal to the registry. Compute the verdict of every change whose check date has come. Raise an alert. | Monitoring and outcomes analysis are routine in SR 11-7 and FINRA 15-09. |
| Unattended, tightening only | Disable a shadow strategy that met its pre-set stop rule. Lower a shadow risk limit. Pause new entries on a fault. | Safe direction. Kill and disable functions in RTS 6 and FINRA 15-09. |
| Unattended, shadow only, inside bounds | Move a shadow parameter one dead-zone step, spend change budget, respect the cooling-off period, run beside the old value. | Parallel outcomes analysis; limited pilot. No order reaches a venue. |
| Human approval | Any change to a path that places a paper or real order. Any loosening of a risk limit, cost gate or kill threshold. Any change to the evaluation code or to a pass rule. Any code merge. Any use of a language model's output as a number. | SR 11-7 independent review; FINRA 15-09 approvals; Knight; SR 26-2 scope note. |

Two further rules with support:

- The automatic job may write a verdict and a proposal. It may not apply a proposal above shadow level. A human applies it, once, with the record ID.
- Never let one pass both write a hypothesis and grade it. The grader reads only the ledger and the pre-set rule.

## 9. Own numbers

All tables assume independent trades with equal variance, Normal returns, and no correlation between variants. Real life is worse on every point. Formulas: Bailey et al. eq. 2.4 (expected maximum), Wilson interval, Bonferroni, a Monte Carlo simulation (20,000 runs, seed 12345).

### A. How good the "best of N" looks by luck alone (per-trade Sharpe = E[max z] / sqrt(T))

| N variants | E[max z] | T = 20 | T = 40 | T = 80 | T = 160 |
|---|---|---|---|---|---|
| 1 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| 3 | 0.85 | 0.19 | 0.13 | 0.095 | 0.067 |
| 5 | 1.19 | 0.27 | 0.19 | 0.133 | 0.094 |
| 10 | 1.57 | 0.35 | 0.25 | 0.176 | 0.124 |
| 20 | 1.90 | 0.43 | 0.30 | 0.213 | 0.150 |
| 50 | 2.28 | 0.51 | 0.36 | 0.255 | 0.180 |

The N = 10 value of 1.57 matches Bailey et al.

Largest N that T trades can carry while the lucky best stays at or below a target:

| Target lucky per-trade Sharpe | T = 20 | T = 40 | T = 80 | T = 160 |
|---|---|---|---|---|
| 0.25 | 4 | 10 | 45 | 724 |
| 0.15 | 2 | 3 | 6 | 19 |
| 0.10 | 1 | 2 | 3 | 5 |

### B. Win-rate noise: 95% Wilson interval around an observed 50%

| Trades | Interval | Width (points) |
|---|---|---|
| 5 | 17% to 83% | 66 |
| 10 | 24% to 76% | 53 |
| 20 | 30% to 70% | 40 |
| 30 | 33% to 67% | 34 |
| 60 | 38% to 62% | 25 |
| 100 | 40% to 60% | 19 |

### C. Trades needed to detect a true mean of d standard deviations per trade (80% power, one-sided, Bonferroni over K changes tested per week)

| K changes | z threshold | d = 0.5 | d = 0.3 | d = 0.2 | d = 0.1 |
|---|---|---|---|---|---|
| 1 | 1.64 | 25 | 69 | 155 | 619 |
| 3 | 2.13 | 36 | 98 | 221 | n/c |
| 5 | 2.33 | 41 | 112 | 251 | 1,004 |
| 10 | 2.58 | 47 | 130 | 292 | about 1,170 |
| 20 | 2.81 | 54 | 148 | 333 | n/c |

"n/c" means I did not compute it.

### D. Peeking: chance that a zero-edge change shows |z| above 1.96 at ANY daily look (4 trades a day)

| Days watched | Chance |
|---|---|
| 1 | 5.3% |
| 5 | 13.8% |
| 10 | 19.2% |
| 20 | 25.1% |
| 60 | 33.4% |

One-sided (z above 1.645, "the change looks like it helps"): 5.0%, 13.1%, 17.3%, 21.0%, 28.2% for the same days. The 10-look figure agrees with the "nearly 20%" in the secondary summary of McPherson (1974).

### E. Weight on the data when you shrink toward a prior worth m trades: n / (n + m)

| Trades n | m = 10 | m = 20 | m = 30 |
|---|---|---|---|
| 5 | 0.33 | 0.20 | 0.14 |
| 10 | 0.50 | 0.33 | 0.25 |
| 20 | 0.67 | 0.50 | 0.40 |
| 30 | 0.75 | 0.60 | 0.50 |
| 60 | 0.86 | 0.75 | 0.67 |
| 100 | 0.91 | 0.83 | 0.77 |

The beta-binomial form is standard textbook Bayes. I did not open a source for it. The choice of m is a judgement; no source gives one.

### F. Sessions needed to collect a trade floor, by trades per day for ONE strategy

| Trades per day | 20 trades | 30 trades |
|---|---|---|
| 1 | 20 sessions | 30 |
| 1.5 | 13 | 20 |
| 2 | 10 | 15 |
| 4 | 5 | 7.5 |

## 10. A routine that fits these sources (design sketch, inference)

Run after the close, by a job that writes files and orders nothing.

1. Fault pass. Code checks invariants on the day's ledger and logs. Output: a list of faults with evidence. Each fault is fixed on its own merits. No statistics needed.
2. Tag pass. Code labels the day (volatility, trend or range, gap, event, implied-volatility level). Fixed rules.
3. Verdict pass. For every open change whose check date and minimum n have arrived, code reads only trades after the change, runs the paired comparison inside matching tags, and writes one of: confirmed, not confirmed, insufficient, regime-bound. It applies nothing.
4. Lesson pass. Each lesson gets its counts updated by code. A lesson with contradicting evidence is marked for retirement.
5. Proposal pass. A model or a person may draft hypotheses. Code checks each against the budget (N examined this week, change slots left), the dead zone, the cooling-off list and the one-change-per-strategy rule. Passing proposals are written as "proposed" records with their pre-set test.
6. Shadow pass. A proposal at shadow level may start in a parallel arm beside the old value, inside bounds. Anything else waits for a human.
7. Report. One page: faults, verdicts, budget left, proposals waiting for approval, and the numbers N and n behind each claim. Where n is below the floor, the report says "insufficient" and shows the Wilson interval.
8. Weekly, not daily: a look-back across the week and the previous weeks: verdicts against expectations, lessons that repeated, changes that flipped.

## 11. Where this meets what the repository already does

I read CLAUDE.md as it was given to me. I did not read the code. These notes are for the owner's decision. They are not findings about the code.

- Good match: a 2% of range dead zone; "judge each change only on trades after its version bump"; parameter version bumps; point-in-time gating; no learning from degraded periods; propose and never apply for paper; a shadow arm beside the live rule; records of the owner's own words with dates.
- Tension: the "daily shadow tuning with no sample floor" entry. The sources say a step from a few trades is noise (table B), and a daily step is a daily look (table D). The entry's own safeguards (one step, a dead zone, judge after the bump) are the right kind. They are stronger if the step also spends from a weekly budget, honours a cooling-off period, and shrinks toward a no-edge prior. As it stands, treat each such step as bounded exploration, not as a finding.
- Tension: a 5-trade floor for shadow auto-promotion. At 5 trades the 95% interval on a win rate is 17% to 83%. The entry already says "not claimed: any edge". The sources support keeping it a shadow-only decision.
- Gap to check: the nightly rule loop replays every registered rule. Each rule examined is a trial. The sources ask you to record N and to deflate the best result for it (DSR, haircut). I did not find a count of trials examined in what I read.
- Gap to check: an inventory field for "time frame during which the change is expected to remain valid" and a registered pass rule written before the change.

## 12. Gaps and cautions

- Books and paywalled papers not read: Pardo (1992, 2008), López de Prado (2018), Efron and Morris (1977), Dixit (1989), Gârleanu and Pedersen (2013), Jorion (1986), Coval and Shumway (2001), Lo (2002), Foster and Stine (2008), Lan and DeMets (1983), Armitage et al. (1969), Gelman and Carlin (2014), Gelman and Stern (2006), Olken (2015), Ang and Timmermann (2012), Harvey, Liu and Zhu (2016), the Army circular. Those claims come from abstracts or secondary text and carry [A] or [S].
- For HTML pages marked [A], the fetch tool returned a model-written summary of the page. A summary can drop or alter detail. For PDFs marked [F] I extracted the text myself.
- The DSR PDF lost its symbols and some numbers in text extraction. I quote only numbers that survived (46 trials; 95%; N = 88 mentioned without its value).
- Dates and versions: the Notices paper is the April 2014 preprint version; the PBO paper is the November 2014 revision (published 2017); the DSR paper is the 31 Jul 2014 version; the Pesaran and Timmermann file is the January 2006 working paper (published 2007).
- Several 2026 arXiv papers on look-ahead bias are newer than my own knowledge. I saw abstracts only.
- No source here measures an edge for TSLA single-leg intraday options. All sample-size tables use stated assumptions, not data from the bot.
- SR 11-7 has been replaced by SR 26-2 (17 Apr 2026). SR 26-2 is lighter on change tracking and excludes generative and agentic AI. Cite SR 11-7 as the detailed older text, and SR 26-2 as the current one.

## 13. Source list

Full text read [F]
1. Bailey, D., Borwein, J., López de Prado, M., Zhu, Q.J. (2014). "Pseudo-Mathematics and Financial Charlatanism: The Effects of Backtest Overfitting on Out-of-Sample Performance." Notices of the AMS 61(5):458-471. https://www.ams.org/notices/201405/rnoti-p458.pdf (my fetch got 403; read copy: https://carmamaths.org/jon/backtest.pdf)
2. Bailey, D., Borwein, J., López de Prado, M., Zhu, Q.J. (2017). "The Probability of Backtest Overfitting." Journal of Computational Finance 20(4). SSRN 2326253. https://papers.ssrn.com/abstract=2326253 (read copy, Nov 2014 revision: https://carmamaths.org/jon/backtest2.pdf)
3. Bailey, D., López de Prado, M. (2014). "The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and Non-Normality." Journal of Portfolio Management. https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf
4. Harvey, C.R., Liu, Y. (2015). "Backtesting." Journal of Portfolio Management, Fall 2015. https://people.duke.edu/~charvey/Research/Published_Papers/P120_Backtesting.PDF
5. Pesaran, M.H., Timmermann, A. (2007). "Selection of Estimation Window in the Presence of Breaks." Journal of Econometrics 137(1):134-161. Working-paper copy: https://rady.ucsd.edu/_files/faculty-research/timmermann/estimation-window.pdf
6. Board of Governors, FDIC, OCC (2011). SR 11-7 "Supervisory Guidance on Model Risk Management." Read as the FDIC attachment to FIL-22-2017: https://www.fdic.gov/sites/default/files/2024-03/fil17022a.pdf (Fed URLs returned 404)
7. Board of Governors, FDIC, OCC (17 Apr 2026). SR 26-2 "Revised Guidance on Model Risk Management." https://www.federalreserve.gov/supervisionreg/srletters/sr2602.htm ; attachment https://www.federalreserve.gov/supervisionreg/srletters/SR2602a1.pdf
8. US SEC (16 Oct 2013). In the Matter of Knight Capital Americas LLC, Release 34-70694. https://www.sec.gov/files/litigation/admin/2013/34-70694.pdf
9. Breck, E., Cai, S., Nielsen, E., Salib, M., Sculley, D. (2017). "The ML Test Score: A Rubric for ML Production Readiness and Technical Debt Reduction." IEEE Big Data. https://research.google/pubs/pub46555/ (read: https://static.googleusercontent.com/media/research.google.com/en//pubs/archive/46555.pdf)
10. Shinn, N., Cassano, F., Berman, E., Gopinath, A., Narasimhan, K., Yao, S. (2023). "Reflexion: Language Agents with Verbal Reinforcement Learning." arXiv:2303.11366 (v4). https://arxiv.org/abs/2303.11366

Abstract or summary page read [A]
11. Johari, R., Pekelis, L., Walsh, D. (2015). "Always Valid Inference: Bringing Sequential Analysis to A/B Testing." arXiv:1512.04922. https://arxiv.org/abs/1512.04922 (later: Operations Research 2022 with Koomen)
12. Harvey, C.R., Liu, Y., Zhu, H. (2016). "... and the Cross-Section of Expected Returns." Review of Financial Studies 29(1):5-68. https://www.nber.org/papers/w20592
13. Javanmard, A., Montanari, A. (2016). "Online Rules for Control of False Discovery Rate and False Discovery Exceedance." arXiv:1603.09000. https://arxiv.org/abs/1603.09000
14. Nosek, B., Ebersole, C., DeHaven, A., Mellor, D. (2018). "The preregistration revolution." PNAS 115(11):2600-2606. https://pmc.ncbi.nlm.nih.gov/articles/PMC5856500
15. Google SRE book: "Embracing Risk" (error budgets) https://sre.google/sre-book/embracing-risk/ ; "Postmortem Culture: Learning from Failure" https://sre.google/sre-book/postmortem-culture/ ; SRE Workbook, "Canarying Releases" https://sre.google/workbook/canarying-releases/
16. FINRA (Mar 2015). Regulatory Notice 15-09. https://www.finra.org/rules-guidance/notices/15-09
17. Commission Delegated Regulation (EU) 2017/589 (RTS 6), Article 6 on legislation.gov.uk. https://www.legislation.gov.uk/eur/2017/589/article/6 (Article 12 and the change-record sentence came from search snippets)
18. Nygard, M. (2011). "Documenting Architecture Decisions." https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions
19. Huang, J. et al. (2023; ICLR 2024). "Large Language Models Cannot Self-Correct Reasoning Yet." arXiv:2310.01798. https://arxiv.org/abs/2310.01798
20. Benhenda, M. (2026). "Look-Ahead-Bench." arXiv:2601.13770. https://arxiv.org/abs/2601.13770
21. Ang, A., Timmermann, A. (2012). "Regime Changes and Financial Markets." Annual Review of Financial Economics 4:313-337. https://www.nber.org/papers/w17182
22. Coval, J., Shumway, T. (2001). "Expected Option Returns." Journal of Finance 56(3):983-1009 (abstract via https://econpapers.repec.org/RePEc:bla:jfinan:v:56:y:2001:i:3:p:983-1009)
23. Dixit, A. (1989). "Entry and Exit Decisions under Uncertainty." Journal of Political Economy 97(3):620-638 (abstract via https://econpapers.repec.org/RePEc:ucp:jpolec:v:97:y:1989:i:3:p:620-38)
24. Gârleanu, N., Pedersen, L.H. (2013). "Dynamic Trading with Predictable Returns and Transaction Costs." Journal of Finance 68(6):2309-2340. https://www.nber.org/papers/w15205
25. Jorion, P. (1986). "Bayes-Stein Estimation for Portfolio Analysis." JFQA 21(3):279-292 (abstract via econpapers)
26. Gelman, A., Carlin, J. (2014). "Beyond Power Calculations: Assessing Type S (Sign) and Type M (Magnitude) Errors." Perspectives on Psychological Science. https://sites.stat.columbia.edu/gelman/research/published/PPS551642_REV2.pdf (not opened; abstract via search)
27. Gelman, A., Stern, H. (2006). "The Difference Between 'Significant' and 'Not Significant' is not Itself Statistically Significant." The American Statistician 60(4):328-331 (via search)
28. Olken, B. (2015). "Promises and Perils of Pre-Analysis Plans." Journal of Economic Perspectives 29(3):61-80. https://economics.mit.edu/research/publications/promises-and-perils-pre-analysis-plans (abstract only)

Secondary only [S]
29. Pardo, R. (1992; 2008). "Design, Testing and Optimization of Trading Systems"; "The Evaluation and Optimization of Trading Strategies." Described via Wikipedia (https://en.wikipedia.org/wiki/Walk_forward_optimization), a vendor help page (https://help.tradestation.com/09_01/tswfo/topics/frequently_asked_questions.htm) and a reference entry.
30. López de Prado, M. (2018). "Advances in Financial Machine Learning," ch. 12. Excerpt: https://www.oreilly.com/library/view/advances-in-financial/9781119482086/c12.xhtml
31. Lo, A. (2002). "The Statistics of Sharpe Ratios." Financial Analysts Journal 58(4):36-52.
32. Efron, B., Morris, C. (1977). "Stein's Paradox in Statistics." Scientific American, May 1977.
33. Armitage, P., McPherson, C.K., Rowe, B.C. (1969). "Repeated Significance Tests on Accumulating Data." JRSS A 132(2):235-244. The "nearly 20% at ten looks" figure is McPherson (1974) as quoted in a review.
34. Foster, D., Stine, R. (2008). "Alpha-investing." JRSS B 70(2):429-444. Lan, K.K.G., DeMets, D. (1983). "Discrete sequential boundaries for clinical trials." Biometrika 70(3):659-663.
35. US Army, TC 25-20 "A Leader's Guide to After-Action Reviews" (1993); possible replacement TC 7-0.1 (https://www.army.mil/article/283214/).
36. Sculley, D. et al. (2015). "Hidden Technical Debt in Machine Learning Systems." NIPS 2015. https://research.google/pubs/hidden-technical-debt-in-machine-learning-systems/
37. Leinweber, D., Sisk, J. (2011). "Event Driven Trading and the 'New News'." Cited in item 1 for "model sequestration".
