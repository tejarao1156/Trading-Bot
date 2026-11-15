# X3 Prediction and signals for short-horizon TSLA options

Agent X3. Date of work: Sun 15 Nov 2026 (markets closed). Read-only. No profit is promised. Tags: [V] verified (source given), [NV] not verified. Evidence tiers: T1 measured in our own data, T2 primary source or paper, T3 secondary source, T4 reasoning only.

## 0 Short answer

1. Our own tests find no direction signal on TSLA that covers its cost, at any horizon from 1 minute to 20 days. The outside papers I read do not change that for one stock.
2. The only forecast with strong evidence is the size of the move (volatility, range, gap size). Options already price it. It is a state variable, not an entry signal.
3. Most published option-implied predictors are cross-sectional, weekly or monthly, and they decay. None is shown for one stock at our horizon.
4. One live anomaly needs an audit: up-crosses of the macd_cross signal grade 26 of 34 on our live record. The tape says 49.1% for crosses of both directions. This may be a timing artifact.
5. Six of 29 Strategy Lab books never opened a trade. The dealer-gamma idea was never exercised live.

## 1 Scope and method

What I read in full: CLAUDE.md (1,218 lines), LEDGER-what-has-been-tried.md (230 lines), docs/research/research.md (642 lines), docs/TEJAS-REVIEW.md (198 lines), docs/kronos-shadow.md, signal-scan-results-2026-10-16.md.

What I read in part: prediction-trials (W3) sections 0 to 3.1; premarket-predictability sections 0 to 3; flow-signals sections 0, 1, 6; kronos-integration sections 1 and 2; long-term-signal-audit and long-term-direction-signal heads; trend-volume and shock tests heads. I did NOT read signal-scan-prereg in full. I used its results note.

Code read: src/tbot/shadow_learning/research/lab_signals.py (signal definitions), shadow_learning/compute/signal_desk.py (lines 1-300), compute/forecast.py (docstring), compute/regime.py (head), compute/marketview.py (MarketView fields), and greps over src/tbot.

Our data queried read-only (counts, not trades):

| Source | Query | Result |
|---|---|---|
| ~/.trading-bot/tbot.sqlite3 (mode=ro) | table list | 58 tables. ledger.sqlite3 is 0 bytes since 8 Nov. The live store is tbot.sqlite3 (262 MB). |
| signal_reading | counts, grades | 3,293 rows, 28 dates, 2026-09-18 to 2026-11-12 |
| parquet/option_book | pyarrow metadata | 382 files, 6,368,571 rows, 44 date partitions, 44 columns |
| bars/*.jsonl | file list, content | 35 TSLA sessions (28 Sep to 13 Nov), 24 SPY and 24 QQQ sessions (13 Oct to 13 Nov) |
| databento_spend | grouped | OPRA TSLA cbbo-1m (49 settled requests), XNAS.ITCH ohlcv-1m for TSLA, SPY, QQQ (2018-09-04 to Oct 2026) |
| lab_events.jsonl | counts by book | 57,473 rows, 29 book ids, 547 closed trades |

External sources: primary pages and archive pages fetched 15 Nov 2026 with the header `Mozilla/5.0 (compatible; research-check)`. No name, email or account id was sent. Robots.txt was checked first: arxiv.org (allows /abs, crawl delay 15 s, kept), OpenAlex (allows), IDEAS and EconPapers (allow), raw.githubusercontent.com (no file), api.github.com. ScienceDirect disallows all robots, so I did not use it. SSRN returned HTTP 403 to my request, so I did not use it. Journal papers were read at abstract level only. Where a number is not in an abstract I say so.

Counts: 47 papers cited. Abstract read from an archive or index page: 40. Abstract not read, or secondary summary only: 7 (Andersen and Bollerslev 1997, Gould and Bonart, Ni et al. 2021, Barbon and Buraschi, Dim et al., Beckmeyer et al., de Silva et al.). Internal documents: 17 (6 whole, 11 in part). Repo writes: 0.

## 2 Findings

### 2A Our own record

**F1 [V]** The tape of 1-minute Nasdaq prints runs 2018-09-04 to 2026-09-16 for TSLA. SPY and QQQ prints run 2018-09-04 to Oct 2026. Source: databento_spend (read-only query) and LEDGER row M4. The tape has no quotes, no sizes and no trade sign.

**F2 [V]** The recorded option book has 44 date partitions. Only 38 dates have any regular-hours snapshot. Only 15 dates have 300 or more regular-hours minutes. 21 dates have 200 or more. 25 dates have 100 or more. Query: pyarrow read of snapshot_ts, converted to US Eastern, 09:30 to 16:00. November is thin: 10 Nov has 30 minutes, 13 Nov has 32. Any intraday option test has an effective n near 15 to 21 sessions. That is below the 30-window floor.

**F3 [V]** The recorded Webull TSLA 1-minute bars are complete. 34 sessions from 29 Sep to 13 Nov have 390 bars each (file scan). The bar record is healthy where the option book is not.

**F4 [V]** Direction has been tested many times and always failed. T01: 11 pre-registered hypotheses on 1,173 sessions, 0 survivors, final year never opened (LEDGER T01, signal-scan results section 0). W3 T-D: 13 features, logistic, boosted trees and GRU, 5,763 hourly decisions, AUC 0.511 to 0.520, gain 0.7 to 1.7 bp against a 15 bp cost (LEDGER W3). compute/forecast.py docstring: 24 causal features, 512 sessions, 193,840 rows, accuracy 0.5019 against a 0.5051 base rate. M1 (12 cells), M3 (walk-forward), M4 (24 cells), M5 (10 cells) and M6 (8 conditions): 0 survivors. T05: 10 option-flow predictors on 8 sessions, none survives Holm (min adjusted p 0.396). T10: 2,430 graded LLM answers, no predictive value.

**F5 [V]** Size is forecastable. W3 T-A: HAR-RV beats the last value, the 21-day window and the expanding mean. Holm-adjusted p 0.0008 (next day) and 0.0345 (next 5 days). Out-of-sample R-squared 0.22 against the 21-day window. The gain sits in a few volatility-shift episodes and vanishes in quiet regimes. The forecast error (11 to 13 vol points) is larger than the measured implied-minus-realised gap (-0.7 vol points). compute/forecast.py reports an 80% band that realised 0.7966. Options price this: realised over implied was 0.30, 0.29, 0.31 across inversion terciles (flow-signals section 0). That note says its even scaling of overnight variance biases the level. The equality across terciles is the point.

**F6 [V]** Live signal grades on the recorded record (signal_reading, source webull_chain, 5-minute horizon, de-overlapped to 5 minutes apart). Query result 15 Nov 2026:

| Tag | n | correct | rate | Wilson 95% | days |
|---|---|---|---|---|---|
| macd_cross | 71 | 42 | 59.2% | 47.5 to 69.8 | 20 |
| macd_cross, up only | 34 | 26 | 76.5% | 60.0 to 87.6 | 17 |
| macd_cross, down only | 37 | 16 | 43.2% | 28.7 to 59.1 | 17 |
| momentum | 63 | 31 | 49.2% | 37.3 to 61.2 | 11 |
| mean_reversion | 150 | 71 | 47.3% | 39.5 to 55.3 | 17 |
| conviction | 70 | 33 | 47.1% | 35.9 to 58.7 | 12 |

The base rate of an up 5-minute move in the 34 recorded sessions is 49.6% (13,090 overlapping windows; mean +0.48 bp). So drift does not explain the up-cross rate. The up/down split was made after I saw the total, so it is post hoc. The break-even hit rate is about 61.7% (LEDGER M1). The tape says 49.1% in real time (n=11,804 crosses, premarket-predictability E26). These two records disagree.

**F7 [V]** Strategy Lab (lab_events.jsonl, 14 Sep to 13 Nov): 547 closed trades, net -$15,265.66, mean -$27.91. Book sizes run 9 to 68 trades on 3 to 21 days. No book has 30 independent days. The scheduled-clock books have the most (up to 21 days). Six books never opened a trade: F_macd, F_macd_inv, G_neggamma, G_neggamma_inv (2,248 cycles each) and J_rsimacd_loose and its inverse (230 cycles). The dealer-gamma book G_neggamma has produced no evidence. The 09:46 call and put books together lost $584.78 on 39 trades (+$652.66 and -$1,237.44). The call side's gain may be market drift [T4]. I did not test that.

**F8 [V]** Kronos has no live record. No kronos_watch folder exists in ~/.trading-bot (find). The watcher is "not yet wired into tbot.app" (storage/kronos_log.py docstring). The only evidence is the offline replay: 200 non-overlapping windows per horizon, direction right 34.0% (5 min) and 43.0% (15 min), mean miss worse than the lazy baseline at both (docs/kronos-shadow.md).

**F9 [V]** No signal uses a volatility forecast, skew, order flow, VIX or a cross-asset feature. A grep of src/tbot/compute for HAR, GARCH, micro-price and order-flow terms found no such code. It found only put-call and term-structure display code. `grep -w vix` over src/tbot found 0 hits. The five live signals are conviction, momentum, mean_reversion, macd_cross, negative_gamma (signal_desk.py lines 100-106). The opening drive uses one number: last close against the 09:30 open, at least 0.15% (long-term-direction-signal section 1).

**F10 [V]** Cost sets the bar. The hourly break-even move for TSLA is 4.1 to 4.9 bp measured (LEDGER N4). The hurdle is 4.2, 4.4, 4.7, 5.3, 6.3, 7.3, 12.3 bp at 2, 5, 15, 30, 45, 60, 120 minutes (premarket-predictability header). CLAUDE.md section 4 sets a friction ceiling of $3.00 a contract.

**F11 [V]** Unresolved in-sample leads exist, all from large scans. Examples: fading yesterday's first 15 minutes (+15.1 bp, t 3.82, found after about 80 looks, +0.5 bp over the last 250 sessions), Mondays +57.8 bp (Holm about 0.25), 13:30 follow-the-day (z 3.91, +4.9 bp against a 7.3 bp cost) (premarket-predictability E11, E19, E28). None is an edge.

### 2B Outside evidence (all fetched 15 Nov 2026)

**F12 [V]** Decay is the norm. McLean and Pontiff, J Finance: 97 predictors, portfolio returns 26% lower out of sample and 58% lower after publication (OpenAlex abstract). Harvey, Liu and Zhu, RFS 2016: a new factor needs t above 3.0 (EconPapers abstract).

**F13 [V]** Order flow and microstructure. Cont, Kukanov and Stoikov (arXiv 1011.6402, NYSE TAQ, 50 stocks): price change is mainly driven by order flow imbalance, a linear relation, slope inversely proportional to depth. This is contemporaneous. Kolm, Turiel and Westray (Math Finance, 115 Nasdaq stocks): the effective horizon of stock-specific forecasts is about two average price changes. Briola et al. (arXiv 2403.09267): high forecasting power does not necessarily give actionable trading signals. Lucchese et al. (arXiv 2211.13777): high-frequency predictability is ubiquitous. None gives a net-of-cost return in its abstract.

**F14 [V]** Option-implied predictors are cross-sectional and slow:

| Paper | Signal | Reported size | Horizon |
|---|---|---|---|
| Pan and Poteshman, RFS 2006 | put-call ratio of buyer-initiated opening volume | more than 40 bp next day, more than 1% next week (low minus high ratio stocks) | day to week |
| Cremers and Weinbaum, JFQA 2010 | call minus put implied volatility | 50 bp per week; "predictability decreases over the sample period" | week |
| Xing, Zhang and Zhao, JFQA 2010 | smirk steepness | steepest smirks underperform by 10.9% a year, risk adjusted | 6 months |
| An, Ang, Bali and Cakici, J Finance 2014 | change in call or put implied volatility | about 1% a month, lasts 6 months | month |
| Johnson and So, JFE 2012 | option to stock volume ratio | 0.34% a week (19.3% a year) | week |
| Goyal and Saretto, JFE 2009 | historical minus implied volatility, straddles | "significant average monthly return" | month |
| Bali and Hovakimian, Mgmt Sci 2009 | realised minus implied spread | negative relation to returns | month |
| Bali et al., RFS 2023 | machine learning on option characteristics | long-short profits "even after transaction costs" (size not in abstract) | not in abstract [NV] |

All are portfolio sorts over many stocks. None tests one stock over one hour. Two papers dispute the mechanism. Muravyev, Pearson and Broussard (JFE 2012, 39 stocks, tick data): option quotes carry no economically significant information about future stock prices beyond the stock. Goncalves-Pinto et al. (Mgmt Sci 2020): stock price pressure is the main driver of the predictability.

**F15 [V]** Muravyev and Ni (JFE 2020, EconPapers abstract): delta-hedged S&P 500 index option returns are -0.7% a day. Overnight they are -1.0%. Open to close they are +0.3%. A similar pattern holds across maturities, moneyness and equity options. Option prices fail to reflect that stock volatility is higher intraday than overnight. A secondary summary says most results are gross of costs [NV].

**F16 [V]** Intraday momentum. Gao, Han, Li and Zhou (JFE 2018): S&P 500 ETF 1993 to 2013, the first half-hour return predicts the last half-hour return. It is stronger on volatile, high-volume, recession and macro-news days. Baltussen, Da, Lammers and Martens (JFE 2021): 60+ futures, 1974 to 2020, last 30 minutes predicted by the rest of the day, reverts over the next days, linked to gamma hedging. Heston, Korajczyk and Sadka (J Finance 2010): continuation at half-hour lags that are multiples of a day, lasts 40 days. On TSLA our H07 test found gross +3.5 bp, interval +0.2 to +6.9, against a 9 bp cost: excluded (signal-scan results 2.4).

**F17 [V]** Opening range. Zarattini, Barbon and Aziz (Swiss Finance Institute RP 24-98, a working paper): 7,000+ US stocks 2016 to 2023. The top 20 daily "stocks in play" gave net performance over 1,600%, Sharpe 2.81, alpha 36% a year, against 198% for the S&P 500 (IDEAS abstract). The abstract says "after considering transaction costs". It does not say option spreads. It is a stock-portfolio result.

**F18 [V]** Volatility models. Corsi (J Financial Econometrics): HAR-RV reproduces long memory with a simple model. Hansen and Lunde (J Applied Econometrics 2005): 330 ARCH-type models, no model beat GARCH(1,1) on exchange rates, but GARCH(1,1) lost to leverage models on IBM. Liu, Patton and Sheppard (J Econometrics 2015): "it is difficult to significantly beat 5-minute RV". Patton: loss functions that rank volatility forecasts correctly when the volatility proxy is noisy. Bollerslev, Patton and Quaedvlieg: HARQ improves on HAR for the S&P 500 and Dow stocks.

**F19 [V]** Variance risk premium. Bollerslev, Tauchen and Zhou (RFS 2009): the premium predicts aggregate market returns, strongest at the quarterly horizon, and needs model-free implied volatility. This is the index. For TSLA our own 33 sessions give implied 42.4 and realised 43.1 (LEDGER N4, T08).

**F20 [V]** Dealer gamma. Baltussen et al. link intraday momentum to short-gamma hedging (above). Barbon and Buraschi, "Gamma Fragility" (working paper): negative aggregate gamma goes with intraday momentum, with larger effect for less liquid stocks (secondary summary only [NV]). Dim, Eraker and Vilkov (2024, seminar listing, SSRN not readable): high 0DTE open-interest gamma does not propagate past volatility. TSLA is a liquid mega-cap, so the Barbon and Buraschi effect should be weaker there [T4].

**F21 [V]** Earnings. Martineau (Critical Finance Review 2022): post-earnings drift has been non-existent for large stocks since 2006. Two papers disagree on the straddle. Gao, Xing and Zhang (JFQA 2018): at-the-money straddles from 3 days before to the announcement date earned 3.34%, more for small and costly stocks. de Silva, Smith and So (cited in src/tbot/risk/rules.py R17, primary not re-fetched [NV]): straddles underperform by 11% (t=19.55) on high expected-volatility dates. The windows differ. Both numbers stand. TSLA's own 32 earnings give t about 0.6 for -11% (LEDGER T08).

**F22 [V]** News and language models. Tetlock (J Finance 2007): media pessimism predicts downward pressure then reversion. Lopez-Lira and Tang (arXiv 2304.07619): GPT-4 scores predict the drift "especially for small stocks and negative news", and strategy returns decline as LLM use rises. Glasserman and Lin (arXiv 2309.17322): look-ahead bias and a "distraction effect" affect backtests inside the model's training window.

**F23 [V]** Cross-asset. Chinco, Clark-Joseph and Ye (J Finance 2019): LASSO on the whole cross-section of lagged returns forecasts one minute ahead. Predictors are "unexpected, short-lived, and sparse" and tied to news. It needs the whole cross-section. Our M6: QQQ context at 5-minute bars adds nothing (Wald p 0.71, R-squared 0.4 to 0.8%).

**F24 [V]** Deep and foundation models. Kronos (arXiv 2508.02739): its own abstract says TSFMs on K-line data "often underperform non-pre-trained architectures"; it reports RankIC gains (a cross-sectional score). "Re(Visiting) Time Series Foundation Models in Finance" (arXiv 2511.18578): off-the-shelf pre-trained models "perform poorly" zero-shot and fine-tuned; models pre-trained from scratch on financial data do better. Zeng et al. (arXiv 2205.13504): simple linear models beat transformer forecasters on nine datasets. Gu, Kelly and Xiu (RFS 2020): trees and neural nets help for monthly cross-sectional returns.

**F25 [V]** Retail option cost. Bryzgalova, Pavlova and Sikorskaya (J Finance 2023): retail prefers cheap weekly options with an average bid-ask spread of 12.6% and loses money on average.

**F26 [V]** qlib. `Alpha158DL` (raw GitHub, loader.py, 15 Nov 2026): 9 K-bar shape features, 4 price ratios (OPEN, HIGH, LOW, VWAP over close), and 29 rolling operators over windows 5, 10, 20, 30, 60 (9 + 4 + 145 = 158). `Alpha360DL`: 6 series (close, open, high, low, vwap, volume) times 60 lags. Every feature is a transform of OHLCV(+VWAP) scaled by the latest close. The label is `Ref($close,-2)/Ref($close,-1) - 1` (handler.py): it starts one bar after the signal bar.

**F27 [V]** ML4T (GitHub API and README, 15 Nov 2026). Chapter 8 teaches a feature spec by horizon, driver hypothesis and role (signal or state); sections cover price-volume, microstructure, cross-instrument (term structure, lead-lag, options-implied) and calendar or macro (VIX regimes). Chapter 9 has GARCH and HAR notebooks and says "Volatility is the most forecastable part of the problem". It says regime and uncertainty outputs are best used "as conditioning features". Chapter 7 has triple-barrier labels and an MFE/MAE notebook. Chapters 12 and 13 say gradient boosting is the default for tabular finance and that linear baselines must be beaten first. Chapter 13 names "transfer mismatch and pretraining contamination" for foundation models.

**F28 [V]** The bot makes exactly one volatility judgement. `Richness.CHEAP` compares implied volatility with a 21-observation close-to-close realised volatility (`realised_vol(closes, window=21)`, compute/volatility.py line 332). CHEAP is the only lift: `CHEAP_FACTOR` 1.10 (volatility.py lines 118, 297). The docstring in compute/marketview.py says one large day owns the whole 21-day window. W3 found HAR-RV beats exactly that 21-day window (QLIKE gain +0.046, R-squared 0.22, 1,172 sessions). So a measured forecast gain exists for the bot's own input. The link from that gain to dollars is unmeasured (LEDGER W3).

## 3 Enhancement points and gaps

### 3A Evidence ladder: what has credible out-of-sample evidence, ranked by evidence for our use

Rule for ranking: first the strength of the evidence, then fit to one stock, then cost. "Gross" means the abstract gives no cost-adjusted figure.

| Rank | Family | Best evidence | Horizon | Effect after cost | Data needed | Have it? | Decay or crowding | Our status |
|---|---|---|---|---|---|---|---|---|
| 1 | Size forecasts: HAR, GARCH, range, event flags | T2: Corsi, Hansen-Lunde, Liu-Patton-Sheppard. T1: W3, n=1,172, Holm p 0.0008 | 1 to 5 sessions | No trade edge shown. Options price it (realised/implied 0.29 to 0.31 across terciles). | Daily and 5-min bars | Yes | Gain sits in vol-shift episodes (W3) | State variable only |
| 2 | Intraday and overnight seasonality of option returns | T2: Muravyev-Ni (delta-hedged -1.0% night, +0.3% day) | Night against day | Gross. We cannot hedge with shares (W6). | Option quotes at close and open | Yes: OPRA 33 sessions | Unknown after 2019 | Not tested on TSLA |
| 3 | Option-implied cross-section: put-call IV gap, smirk, call-IV change, O/S, HV-IV spread | T2: eight papers (F14) | Day to 6 months | 40 bp/day to 1%/month, gross, long-short over many stocks | IV, volume, open interest, buyer-initiated opening volume | IV, volume, OI yes. Opening buyer volume no. | Cremers-Weinbaum: fell over sample. Mechanism disputed (F14). | Not tested for one stock. T05: n=8 sessions, none. |
| 4 | Intraday momentum and gamma-hedging flow | T2: Gao 2018, Baltussen 2021 | Last 30 min | Small. Our TSLA gross +3.5 bp against 9 bp cost. | Bars, GEX | Yes | Effect larger on illiquid names (Barbon-Buraschi, secondary) | H07 excluded (T1) |
| 5 | Opening-range breakout on high-volume days | T3: working paper, 7,000 stocks, commissions only | Day | Sharpe 2.81 for a stock portfolio. Option spread not modelled. | 1-min bars, relative volume | Yes (tape) | Not yet replicated by us | H08 (plain ORB) excluded. Volume-gated version untested. |
| 6 | Earnings and event premium | T2, conflicting: Gao-Xing-Zhang +3.34%, de Silva et al. -11% | 3 days to event | Conflict | Option quotes around events | No. Purchase plan: 14 events since Apr 2023 (LEDGER N1) | PEAD gone for large caps (Martineau) | TSLA n too small |
| 7 | News and LLM sentiment | T2: Lopez-Lira-Tang | Minutes to days | Drift mainly small stocks, bad news. Falls as LLM use rises. | Timestamped news | Yes: 169,046 items | Look-ahead bias risk (Glasserman-Lin) | T10: no value, 2,430 answers |
| 8 | Cross-asset lead (SPY, QQQ, VIX, rates) | T2: Chinco, needs whole cross-section | 1 minute | Not given | 1-min bars of many stocks | SPY, QQQ only. No VIX. | Short-lived by design | M6: nothing at 5 min |
| 9 | Order-flow and queue imbalance, micro-price | T2: Cont et al., Kolm et al., Stoikov | Seconds | Contemporaneous. Not actionable (Briola). | Quotes, sizes, trade sign | No | Horizon about two price changes | Cannot pay a 4 to 5 bp cost |
| 10 | Deep sequence and foundation models on price | T2 mostly negative (F24). T1 negative. | Any | None | Prices | Yes | Zero-shot weak | Kronos worse than lazy; GRU AUC 0.51 |
| 11 | RSI, MACD, bands, trend rules | T1 and T2 negative (M1 to M6, Marshall et al. via LEDGER M2) | Any | Negative | Prices | Yes | n/a | Closed |

### 3B Points table

| ID | What is missing or could improve | Evidence tier + source | Why it matters | How to close it (no code) | Data needed | Rules touched | Prior work | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| X3-1 | Audit the macd_cross live grade. Up-crosses grade 26 of 34 (76.5%). The tape says 49.1%. | T1: signal_reading, n=71 windows, 17 to 20 days, 28 Sep to 12 Nov. T1: E26 n=11,804. | It is the only live signal above 50%. A timing artifact would be a look-ahead leak. | Replay the same windows from recorded final 1-minute bars. Signal at bar close, fill at next bar open. Compare to the live grade. | Have: bars/*.jsonl, signal_reading | Signal on bar close, fill next bar. Recorded and modelled never blended. | M1, E26 (84.9% on the cross bar itself). Not audited on live rows. | S | Low | **DO** |
| X3-2 | Six Lab books never opened a trade (F_macd, G_neggamma and mirrors, J_rsimacd_loose and mirror). | T1: lab_events, 2,248 and 230 cycles. | They produce no evidence. The dealer-gamma idea has no live record. | Retire them, or redesign each as a NEW pre-registered trial with a stated trigger that fires. | Have | Nothing adapts below 30. Trial count (K) grows. | Already tested at n=8: T05, none survives | S | Low | **DO** |
| X3-3 | Option book is complete on 15 of 38 dates. | T1: pyarrow query. | Every option-signal test needs 30 full sessions. | Fix recorder uptime. Report completeness per session. Owner: data agents. | Have recorder | Unknown is None. Periods when the system was degraded are excluded. | cadence-audit: host sleep lost 6 of 12 sessions | M | Low | **DO** (dependency) |
| X3-4 | Store the forecast next to every decision: HAR next-day variance, 1-2 DTE implied variance, forward variance between two expiries, intraday seasonal factor. | T1: W3 (HAR beats the 21-day window the bot uses). T2: F18. | The bot's only volatility judgement uses a 21-day window (F28). A record builds the dataset for X3-6 at no risk. | Record only. Code computes the numbers. No model sets a price. | Have tape and chain | A model never sets a price or size. Point-in-time. Unknown is None. | Partly tested: W3 T-E (20 sessions, flawed design) | S to M | Low | **DO** (record-only) |
| X3-5 | Test overnight against intraday carry on TSLA options (Muravyev-Ni replication). | T2: Muravyev-Ni. T1 pending. | It prices the overnight cost of `long_term` and of any overnight hold. It is not an entry signal. | PR-B below. | Have: OPRA 33 sessions | Tiers never blended. Fees charged. | Not tested on recorded quotes. E33 is MODELLED only. | S | Low | **STUDY** |
| X3-6 | Does HAR beat implied variance as a forecast? Fix the W3 flaw (intraday forecast against total variance). | T1: W3 T-E "cannot be settled". T2: F18. | It decides whether a forecast edge exists before any P&L test. | PR-C below. | Buy OPRA, 120+ fresh sessions, $10 to $20 (LEDGER N1) | Point-in-time. Next-bar fill for any later P&L test. | W3 T-E, N1 | M | Low | **STUDY** |
| X3-7 | TSLA earnings and deliveries premium, to settle the paper conflict. | T2 conflict (F21). T1: 14 events since Apr 2023. | R17 blocks entries around events. The rule rests on one cross-section. | PR-D below. | OPRA around events, $6 to $30 (N1) | Floor of 30. R17. | T08, N2 (n=1) | M | Low | **STUDY** (descriptive until n >= 30) |
| X3-8 | Opening-range breakout gated by relative volume, on the 8-year TSLA tape. | T3: Zarattini et al. working paper. | W9 asked for this test. | PR-E below. | Have tape | Next-bar fill. Costs 15 bp at 60 min. | Plain ORB already tested: H08 excluded. Volume gate: W10 design, trend-volume test INSUFFICIENT. | S | Low | **STUDY** (low) |
| X3-9 | Forward record of four option-implied predictors with signs fixed from the papers. | T2 (F14). T1: T05 null on 8 sessions. | Closes the open question "30 forward sessions". Expect a null. | PR-F below. No trading. | Have, but needs X3-3 | Floor of 30. Holm. | Already tested at n=8: T05 | S | Low | **STUDY** (free) |
| X3-10 | Add VIX, VIX1D, index futures, SPY and QQQ option implied volatility as state variables. | T4 for prediction. No primary evidence found for a cost-covering intraday lead. | Not stored today (F9). Useful for regime and crash work (X1). | Check source terms first (Cboe, FRED robots not read [NV]). | New | Robots.txt first (CLAUDE.md). | Already tested for QQQ at 5 min: M6, nothing | M | Low | **SKIP** for prediction |
| X3-11 | Stock quotes, sizes and trade sign (order flow). | T2: F13. | Real but gone in seconds. TSLA option cost is 4 to 5 bp an hour. | None. | Not held. Option trades and TCBBO were priced at $210 to $280 per GB (N1). Stock-quote price not checked [NV]. | Cost gates everything. | Not tested. Cost gate result: LEDGER N4 break-even 4.1 to 4.9 bp an hour. | L | Money | **SKIP** |
| X3-12 | More direction models on price: Alpha158 or Alpha360 features, deep nets, foundation models. | T1: F4, F8. T2: F24. | Adds trials, not information. The program count was 523 at M6. | Do not build. | n/a | Nothing adapts below 30. Deflated Sharpe. | Already tested: T-D, forecast.py, Kronos replay | L | Overfit | **SKIP** |
| X3-13 | Language-model or news direction signals. | T1: T10. T2: F22. | A graded record exists and shows nothing. | Keep record-only. | Have | A model never sets a price. | Already tested: T10, no value | S | Low | **SKIP** as direction |
| X3-14 | Store MAE and MFE for every lot (best and worst mark while held). | T1: CLAUDE.md TRADE-LEARNING-LOOP says it is not stored. | The tuner cannot propose exit changes without it. ML4T ch7 shows the method. | Record at each cycle. Owner: learning agent (I4). | Have marks | Unknown is None. | research.md | S | Low | **DO** (dependency) |
| X3-15 | Open the sealed final year (2025-09-17 to 2026-09-16) for any current lead. | T4: the best lead (E19, Mondays, +57.8 bp) would face an MDE of about 70 bp on about 50 Mondays (my arithmetic, assumed sd 200 bp [U]). | Opening it spends the last clean sample. | Do not open it for any lead below. | n/a | LEDGER T01: once, for one frozen rule. | T01 | S | Spends sample | **SKIP** |

### 3C New pre-registered hypotheses worth testing

Rules for all: the registration text is hashed before any outcome is read. A blind estimate of the standard deviation may be made first, as W3 did. Outcomes use natural fills and $0.12 a leg. The unit is the session or event. The floor is 30. Tests: the larger p of a studentised bootstrap and a studentised sign-flip (the pair LEDGER P1 and P3 registered). Correction: Holm inside the family, then the program-level bar. The program-level one-sided bar is z = 3.73 for K = 523 and z = 3.74 for K = 538 (Bonferroni at 0.05/K, my calculation). Each test below adds to K.

| ID | Hypothesis and exact test | Metric | n for 30 independent windows, and the n that resolves the effect | Correction | Expected result |
|---|---|---|---|---|---|
| PR-A (X3-1) | The live macd_cross grade falls to the tape rate when graded by a bar-close signal and a next-bar fill. Replay the 71 live windows from recorded final bars. | Paired difference of hit rate and of signed bp, live minus replay | 71 windows exist (34 up, 37 down). 30 is met now. | None: this is an audit, not a profit claim. K = 1. | The gap closes. If it does not close, the live signal needs a second audit before any use. |
| PR-B (X3-5) | On TSLA, delta-hedged option return per dollar of premium is lower overnight than intraday. Strata: 1-7 DTE and 14-45 DTE, \|delta\| 0.20 to 0.50, calls and puts pooled. Overnight = 15:59 snapshot to next 09:31. Intraday = 09:31 to 15:59. Delta and spot from the repo's own greeks and parity code. | Paired session difference D = intraday minus overnight, mean and interval | OPRA set: 33 sessions, so at most 32 overnight pairs. Barely above 30. The MDE needs a blind sd. | Holm over 2 strata. | Direction as in Muravyev-Ni (D > 0). Size on TSLA unknown. Weekend nights reported apart, not pooled. |
| PR-C (X3-6) | HAR next-session variance (including the overnight gap) forecasts realised close-to-close variance better than the 1-2 DTE implied variance, or adds to it. Forecast comparison, not a P&L test. | QLIKE loss difference, implied minus HAR, and minus a 50/50 mix. Session-block bootstrap. | 120 fresh OPRA sessions (30 per volatility stratum). MDE for a P&L overlay is far larger: a buyer top-minus-bottom tercile split with trade sd $33.19 needs about 2,000 sessions for $5 and about 520 for $10 (my arithmetic). So test the forecast first. | Holm over 2 comparisons. | Likely informative null: T08 found no implied-minus-realised gap on TSLA. A pass only opens the P&L question. |
| PR-D (X3-7) | The realised absolute move on TSLA earnings is not equal to the at-the-money straddle's implied move. Two outcomes: ratio of realised to implied move, and net straddle return held across the event. | Ratio and return, event unit | 32 earnings on the tape. LEDGER N1 plans 14 option-era events (since Apr 2023; the reason for that cut is [NV]). That is below the floor for options. Conclude nothing under 30. MDE about 50 points of premium at n=32 (reproduces LEDGER T08). | Holm over 2 outcomes. | Descriptive only. |
| PR-E (X3-8) | After a 5-minute opening bar with volume at or above 1.5 times its trailing 20-session mean, the bar's direction continues. Signal at 09:35 close. Entry at the 09:36 open. Exit at 60 minutes, 120 minutes and the close. | Net bp after the schedule (15, 20, 25 bp) | Qualifying sessions: about 230 to 400 on the 2,002-session tape [estimate]. MDE about 29 bp at sd 150 bp [U], alpha 0.05/3. 30 forward qualifying sessions would take about 30 weeks at a 1-in-5 rate. | Holm over 3 holds. Final year stays sealed. | Likely "cannot be settled": an effect under about 29 bp is invisible. |
| PR-F (X3-9) | Four predictors with fixed signs predict the next 60-minute and next-session TSLA return: (1) call minus put implied volatility, positive; (2) smirk steepness, negative; (3) one-day change in ATM call implied volatility, positive; (4) option to stock volume ratio, negative. | Rank correlation, session unit | 30 complete sessions. Today: 15 of 38 dates are complete. At that pace about 38 more trading dates (about 8 weeks) to reach 30. | Holm over 8 (4 signals, 2 horizons). | Null expected (F14, Muravyev-Pearson-Broussard). |

Hypotheses I considered and do NOT recommend: a 1-to-5-minute SPY or QQQ lead into TSLA (the hurdle is 4.2 to 4.7 bp at 2 to 15 minutes; M6 found nothing at 5 minutes; Chinco needs the whole cross-section); order-flow or queue imbalance (data not held, horizon seconds); fine-tuning Kronos on TSLA (no credible gain in F24); a Monday-long rule (E19; MDE about 70 bp).

### 3D Which of the five repos hold useful feature or label ideas

| Repo | Features or labels worth taking | Not worth taking |
|---|---|---|
| qlib (Alpha158, Alpha360) | One label convention: return from t+1 to t+2, so the signal bar is never traded (F26). Rank-IC as a score. The K-bar shape set (KMID, KUP, KLOW, KSFT) as a checklist. | The 158 and 360 features. All are OHLCV transforms. Our tests already used 13 to 24 such features (T-D, forecast.py) and found AUC 0.51 to 0.52. No quotes, options, news or cross-asset input. 158 features would add 158 trials. |
| ML4T ch 8 | The feature-spec method: horizon alignment, driver hypothesis, signal against state role, one knob at a time. The options-implied and calendar sections as a menu. | Its option data are daily, 2017 to 2021 (research.md). Whether TSLA is inside is [NV]. |
| ML4T ch 9 | HAR and GARCH notebooks (F18, F27). The rule: regime and uncertainty outputs are conditioning features, not signals. | Kalman, spectral, path signatures: no evidence at our horizon. |
| ML4T ch 7 | Triple-barrier labels and the MFE/MAE method for exits (X3-14). | n/a |
| ML4T ch 11 to 13 | The rule "beat a strong linear baseline first". Conformal intervals as an idea. The warning on foundation-model transfer mismatch. | Deep sequence models. Our sample is far too small (research.md). |
| FinRL | Nothing for features. | The turbulence index needs a basket. A policy sets size, which breaks the model boundary. |
| vectorbt | Nothing. | Its indicators duplicate ours. Same-bar fills and zero fees by default (research.md). |
| quantstats | Nothing for features or labels. | Reporting only. |

### 3E What to drop

| Item | Why | Evidence |
|---|---|---|
| Kronos watcher and its optional install | Offline replay is worse than "no change" at 5 and 15 minutes. No live record exists. The foundation-model papers agree. | F8, F24 |
| Any new price-only direction model (logistic, trees, GRU, transformer, Alpha158) | Four independent null results on the same information set. | F4 |
| RSI, MACD and band rules as signals, and their mirrors | M1 to M6: 0 survivors. Live: mean_reversion 47.3%. | F4, F6 |
| The six dead Lab books | They never fire. They cost review time and they count as trials. | F7 |
| Direction use of option flow, GEX walls or skew on a few sessions | T05: none survives. Mechanism disputed. | F4, F14 |

## 4 Already done or already refuted

Do not present any row below as new.

| Idea | Result | Where |
|---|---|---|
| Direction from price, volume, gap, calendar, overnight, ORB, first-to-last half hour (11 hypotheses) | 0 survivors. H06, H07, H08 excluded at the registered cost. | LEDGER T01, signal-scan results |
| Next-hour sign with logistic, trees, GRU | Not forecastable at a cost-covering size. AUC 0.511 to 0.520. | LEDGER W3 T-D |
| 24-feature logistic on 512 sessions | 0.5019 against 0.5051 base. | compute/forecast.py docstring |
| What is known by 09:29 (gap, pre-market, volume, calendar, nine models) | Day direction 50.3% [48.1, 52.6]. | premarket-predictability section 0 |
| RSI and MACD, learned, mirrored, with context, on TSLA, SPY, QQQ | 0 survivors in all cells. | LEDGER M1, M3, M4, M5, M6 |
| Options flow, put-call, skew, gamma walls, term structure as next-hour predictors | None survives Holm (min adjusted p 0.396). n=8. | LEDGER T05, R2 |
| HAR-RV, range, gap-size forecasts | Skill is real. Link to dollars unmeasured. | LEDGER W3 T-A, T-B, T-E |
| Implied against realised on TSLA | No premium: 42.4 against 43.1. | LEDGER N4, T08 |
| Language-model value | No predictive value shown (2,430 graded answers). | LEDGER T10 |
| Kronos | Worse than "no change" at 5 and 15 minutes. | docs/kronos-shadow.md |
| Volume-gated breakout and ADX filter on live fires | INSUFFICIENT: 9 of 63 fires have a volume ratio, max 1.03x. 22 fires have ADX on 8 days. | trend-volume-frozen-test-2026-11-05 |
| Mid-session shock and volume | Volume did not separate continuing shocks (40.1% to 45.5% in every bucket). | LEDGER W10, shock.py note |
| Overnight underlying drift | Positive on the tape (+21.1 bp a night, t 3.81) but fading: -5.5 bp over the last 250 nights. Excluded at the modelled 30 bp option cost. | premarket-predictability E30, H06 |
| Passive fills, other underlyings, five outside repos | Closed. | LEDGER N3, U1, N4; research.md |

## 5 NOT VERIFIED

| Item | Why it is open |
|---|---|
| Journal effect sizes in F14 to F25 | I read abstracts only. Full texts were behind publisher pages that disallow robots (ScienceDirect) or returned 403 (SSRN). Sizes may be gross or in-sample. |
| Gao et al. R-squared of 1.6% | It came from one secondary page. Not in the abstract. |
| Barbon-Buraschi, Dim et al. | Read through a secondary summary and a seminar listing. |
| de Silva, Smith and So (-11%, t 19.55) | Cited by src/tbot/risk/rules.py. I did not re-fetch the primary. LEDGER T08 and R3 say it is not a TSLA number. |
| Zarattini et al. peer review and cost model | It is a working paper. The abstract says "after considering transaction costs". Whether option spreads or only commissions are meant is unknown. |
| Cause of the macd_cross gap | I found the gap. I did not find its cause. The up/down split was post hoc. |
| Standard deviations in the MDEs (150 bp for ORB, 200 bp for Mondays, $33.19 for a trade) | Assumed or borrowed. A blind estimate must replace them before registration. |
| Whether the 33 OPRA sessions are consecutive | The cache files cover 24 Aug to 9 Oct 2026 by week. LEDGER says 33. I counted 34 weekdays in the file ranges. Not reconciled. |
| Source terms for VIX, VIX1D, FRED, futures | Robots.txt not read. |
| Price of stock quotes or MBP data from Databento | Not checked. |
| Program trial count K | 523 is the LEDGER M6 figure from 19 Oct. Later notes may have added trials. |
| signal-scan-prereg in full | I read the results note, not the registration text. |
| The 15-of-38 completeness pace | It comes from one 8-week window and may not hold. |

Weaknesses of this report: it leans on abstracts; four of its six hypotheses are likely to end in "cannot be settled"; and the live-grade numbers in F6 are one look at a table that has many cells.

## 6 Sources

Internal files (all under the repo root, read 15 Nov 2026): CLAUDE.md; docs/audit/research/LEDGER-what-has-been-tried.md; docs/audit/research/signal-scan-results-2026-10-16.md; docs/audit/research/prediction-trials-2026-10-16.md; docs/audit/research/premarket-predictability.md; docs/audit/research/flow-signals-2026-10-16.md; docs/audit/research/kronos-integration.md; docs/audit/research/trend-volume-frozen-test-2026-11-05.md; docs/kronos-shadow.md; docs/research/research.md; docs/TEJAS-REVIEW.md; src/tbot/shadow_learning/research/lab_signals.py; src/tbot/shadow_learning/compute/signal_desk.py; src/tbot/compute/forecast.py; src/tbot/compute/volatility.py; src/tbot/compute/marketview.py; src/tbot/storage/kronos_log.py. Data: ~/.trading-bot/tbot.sqlite3 (read-only), parquet/option_book, bars/, lab_events.jsonl, databento_cache listing.

External (fetched 15 Nov 2026, header `Mozilla/5.0 (compatible; research-check)`):
- arXiv abstracts: 1011.6402 (Cont, Kukanov, Stoikov); 2508.02739 (Kronos); 1808.03668 (DeepLOB); 2211.13777 (Lucchese et al.); 2403.09267 (Briola et al.); 2304.07619 (Lopez-Lira, Tang); 2309.17322 (Glasserman, Lin); 2511.18578 (Re(Visiting) TSFMs in Finance); 2205.13504 (Zeng et al.). URL pattern https://arxiv.org/abs/<id>.
- Zarattini, Barbon, Aziz, SFI Research Paper 24-98: https://ideas.repec.org/p/chf/rpseri/rp2498.html
- Gao, Han, Li, Zhou, JFE 2018: https://profiles.wustl.edu/en/publications/market-intraday-momentum/ (doi 10.1016/j.jfineco.2018.05.009)
- Muravyev, Ni, JFE 2020: https://econpapers.repec.org/article/eeejfinec/v_3a136_3ay_3a2020_3ai_3a1_3ap_3a219-238.htm
- Baltussen, Da, Lammers, Martens, JFE 2021: https://econpapers.repec.org/RePEc:eee:jfinec:v:142:y:2021:i:1:p:377-403
- Goyal, Saretto, JFE 2009: https://econpapers.repec.org/RePEc:eee:jfinec:v:94:y:2009:i:2:p:310-326
- Pan, Poteshman, RFS 2006: https://econpapers.repec.org/RePEc:oup:rfinst:v:19:y:2006:i:3:p:871-908
- Johnson, So, JFE 2012: https://econpapers.repec.org/RePEc:eee:jfinec:v:106:y:2012:i:2:p:262-286
- An, Ang, Bali, Cakici, J Finance 2014: https://econpapers.repec.org/RePEc:bla:jfinan:v:69:y:2014:i:5:p:2279-2337
- Hansen, Lunde, JAE 2005: https://econpapers.repec.org/RePEc:jae:japmet:v:20:y:2005:i:7:p:873-889
- Liu, Patton, Sheppard, J Econometrics 2015: https://econpapers.repec.org/RePEc:eee:econom:v:187:y:2015:i:1:p:293-311
- Harvey, Liu, Zhu, RFS 2016: https://econpapers.repec.org/RePEc:oup:rfinst:v:29:y:2016:i:1:p:5-68.
- Abstracts via the OpenAlex API (https://api.openalex.org/works, title search): Cremers-Weinbaum (doi 10.1017/s002210901000013x); Xing-Zhang-Zhao (10.1017/s0022109010000220); Bollerslev-Tauchen-Zhou (10.1093/rfs/hhp008); Muravyev-Pearson-Broussard (10.1016/j.jfineco.2012.09.003); Goncalves-Pinto et al. (10.1287/mnsc.2019.3398); Corsi (10.1093/jjfinec/nbp001); Bali et al. (10.1093/rfs/hhad017); Chinco et al. (10.1111/jofi.12733); Patton (10.1016/j.jeconom.2010.03.034); Bollerslev-Patton-Quaedvlieg (10.1016/j.jeconom.2015.10.007); Heston et al. (10.1111/j.1540-6261.2010.01573.x); Kolm et al. (10.1111/mafi.12413); Gu-Kelly-Xiu (10.1093/rfs/hhaa009); McLean-Pontiff (10.1111/jofi.12365); Bali-Hovakimian (10.1287/mnsc.1090.1063); Martineau (10.1561/104.00000122); Gao-Xing-Zhang (10.1017/s0022109018000285); Tetlock (10.1111/j.1540-6261.2007.01232.x); Bryzgalova et al. (10.1111/jofi.13285); Stoikov (10.1080/14697688.2018.1489139).
- Seminar listing for Dim, Eraker, Vilkov: https://www.maths.ox.ac.uk/node/67396
- qlib source: https://raw.githubusercontent.com/microsoft/qlib/main/qlib/contrib/data/loader.py and .../handler.py
- ML4T: https://api.github.com/repos/stefan-jansen/machine-learning-for-trading/contents/ (folders 03, 07, 08, 09, 11, 12, 13) and raw README.md of folders 07, 08, 09, 12, 13.
- Secondary search summaries used only as pointers: Gao et al. R-squared; Barbon-Buraschi; Muravyev-Ni "gross of costs".
