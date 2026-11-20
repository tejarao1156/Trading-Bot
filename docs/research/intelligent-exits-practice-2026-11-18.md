# Intelligent exits for long single-leg TSLA options: practitioner methods and published backtests

Written 18 Nov 2026, 12:04 ET (read from the clock). Read-only web research. No code, setting or process was changed.
Scope: practitioner and published-backtest evidence. Academic papers are another agent's brief. No profit is promised.
Outbound requests carried no identifier. Standard search and fetch tools only; no logins, sign-ups or paid pages opened.

## 1. The question

The operator, 18 Nov 2026: "Similarly, why don't you do a deep research in the internet on how we can enhance this particular thing?"
He asked it after "And you have to intelligently sell. These are two rules."

The strategy: one long call or put, 14-90 DTE, target 28, about $500-$1,000 a contract. Exits: +15% target, -20% stop, 45-day limit,
event flatten. Tonight it gains a 15:40 same-day sale and a give-back rung (25% of the peak gain, once the gain is 5% of the price paid).
The 14 real lots: 9 wins, +$1,068. Same-day 8 lots, +$1,349. Overnight 6 lots, -$281. The replay on those lots: give-back and trend-turn
cut winners (-$20 to -$325); "ride after the target" gained +$275 on 3 lots of one day.

## 2. Bottom line first

1. No published study tests exits for 7-45 DTE long single-leg options held intraday, with a stated sample and costs. I searched tastylive,
   Option Alpha, ORATS, Market Chameleon, SpotGamma, Option Omega, QuantConnect, Quantpedia, Moontower and the IBKR Campus republications.
   Each gives a tool, a short-premium study, or no numbers. The shadow arms below are therefore the only way to answer it.
2. The nearest evidence is from stocks and futures. Its three repeated findings (sections 3 and 6): wide trails beat tight ones, the win
   rate misleads, and costs remove small edges.
3. The live give-back rung at its gate (5% gain, 25% give-back) sells on a 1.25%-of-price-paid dip. That is inside one bid-ask width
   (1-5%). My arithmetic in section 4 says this is noise, not a reversal. A spread floor is the cheapest fix to test.

## 3. Methods by topic, with evidence

Fit: H = same instrument class and horizon; M = same idea, other instrument; L = different structure (short premium) or no costs.

### 3.1 Profit-taking levels (fixed, scale-out, runner)

| Source (who, year) | Method, sample, costs | Result | Fit |
|---|---|---|---|
| [FlashAlpha, "When to Exit Short Options?", 11 Nov 2026](https://flashalpha.com/articles/when-to-exit-short-options-take-profit-stop-loss-backtest) (vendor) | 481,467 short-option trades, 11 symbols incl. TSLA, 2018-Oct 2026; halfway fills + $1 a side; daily-close checks | Take-profit at 75% / 50% / 25% of credit cost -0.07 / -0.14 / -0.30 Sharpe. No rule beat holding. Looser targets cost least | L (seller) but the shape is the point |
| [Nakayama, MQL5 blog, 27 Aug 2026](https://www.mql5.com/en/blogs/post/774899) | Gold, M1 2010-2026, 36,409 simulated trades; spread and slippage modelled (about 18.6% of stop distance); 15 live trades only | Stop 0.5 ATR: take-profit 1 ATR = -0.0735 R, 2 ATR = +0.0989, 4 ATR = +0.274, none = +0.5433 R. Best 5% of trades = 103.8% of profit | M; in-sample, one author |
| [Reid, Enlightened Stock Trading](https://enlightenedstocktrading.com/trend-following-profit-targets-do-they-work) (no date) | 1,432-trade ASX breakout system; targets 25-150%, sell 0-100%; costs not stated | Every partial-exit variant lowered return. One outlier matched on MAR | L; costs unstated |
| [Lay Quant, Substack, 15 Jul 2025](https://layquant.substack.com/p/emergency-qqq-orb-strategy-update) | QQQ options ORB, 2022-Jul 2025, long call/put, $0.02 slippage a side, close 15:55 | Author saw gains of 50-100% in the first 1-2 hours, then reversals to the stop. Trade count and P&L not given (charts) | M-H; no numbers |
| [Market Chameleon, Aug 2023](https://marketchameleon.com/articles/b/2023/8/11/profitability-analysis-of-tsla-s-1-month-at-the-money-call-option) (IBKR Campus copy) | TSLA 1-month ATM call since 2017, 25 days to expiry, 3 methods | Buying and waiting beat the active methods; some trades above +500% lifted the mean. Page unreachable (410/403): search summary only | M; hold to expiry, not intraday |

Reading: where payoffs are heavy-tailed, a tight cap removes the edge. The long option is convex, so this applies. Three internal lots ran
+68% to +81% on one day. Three lots on one day cannot show it is real.

### 3.2 Trailing stops: percent of peak, ATR, option versus underlying

| Source | Method, sample, costs | Result | Fit |
|---|---|---|---|
| [Krueger, MQL5, 27 Sep 2026](https://www.mql5.com/en/blogs/post/776237) | 66,511 breakout trades (DAX, FTSE, Dow, Nasdaq), 2015-Jun 2026, same paths for every exit; costs charged at entry, amount unstated | Trail (break-even at +0.5R, trail 1.0R, step 0.5R): +0.082 R, t 16.4. Hold to session end: +0.053 R. Counter-candle exits: -0.007 to +0.025 R. Trail beat the counter-candle exit in all 4 markets | M; intraday, session flat |
| [SetupAlpha, Substack, 9 Aug 2026](https://setup4alpha.substack.com/p/trailing-stop-vs-fixed-stop-tested) (paywalled) | 56 exits on 105,708 Russell 1000 trades, 26 years; costs included, amounts unstated | Give-back-of-profit exit: highest win rate, least money. Tightest setting -0.14% a trade (t -3.6). Middle -0.02%. Lows-based channels beat closes-based. Fixed time exit +0.52% beat the price exits shown | M; daily stocks |
| [Lay Quant, 2025](https://layquant.substack.com/p/emergency-qqq-orb-strategy-update) | Fixed 50% stop vs 50% trailing vs none, QQQ options | Trailing "slightly better Sharpe and Sortino"; no figures. Same post: Option Alpha's backtester had a data leak that cut returns by more than half | M-H; no numbers |
| [Option Omega docs](https://docs.optionomega.com/backtesting/backtesting-faq) | 1-minute data; mid-price fills plus optional slippage; trail starts only after profit and uses the current premium; first option datapoint 9:32 ("previous two minutes are too noisy") | Method note, no result | Method |
| [Dai, Marshall, Nguyen, Visaltanachoti 2019, via CXO](https://www.cxoadvisory.com/technical-trading/trailing-stop-loss-effectiveness-for-stocks) (academic, FYI) | 25,997 US stocks, 1926-2016; 1/5/10/20% trails; gross | Lower return and volatility, lower tail risk. Tight stops mean high turnover | L; gross |
| [Hull, text via forum summary](https://forum.bionicturtle.com/threads/stop-loss-question.1799) | "Stop-loss strategy" in Hull is a hedge for a written call, shown as a straw man against delta hedging | Not a long-option exit rule. Lesson: a rule that flips near a trigger pays the spread each time | L |

Option trail or underlying trail: broker and forum sources split (E*TRADE favours the option price; others the underlying). No backtest
compares them. The underlying has a penny spread, so an underlying trigger avoids option-quote noise; it ignores theta and IV.

### 3.3 Exits on the underlying; time of day; same-day flat versus overnight

| Source | Method, sample, costs | Result | Fit |
|---|---|---|---|
| [Zarattini, Aziz, Barbon, SFI WP 24-97, 2024](https://www.sfi.ch/fr/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy); frictions and rules from [CXO summary](https://www.cxoadvisory.com/momentum-investing/complex-intraday-time-series-momentum-strategy-applied-to-spy/) | SPY, 1-minute, May 2007-Apr 2024; $0.0035 commission + $0.001 slippage a share; enter on a noise-band break at :00/:30; stop = higher of band or VWAP (long); flat at close | 19.6% a year net, Sharpe 1.33, max drawdown -25%; in-sample. With/without VWAP stop not visible (paywall) | M; shares, not options |
| [Krueger, MQL5, 25 Sep 2026](https://www.mql5.com/en/blogs/post/776235) | Replicates the Zarattini-Aziz ORB paper on 5 indices, 2015-Jun 2026, with spread and slippage | Gross matches the paper (+0.13 R). Net: NQ +0.002 R, four others -0.04 to -0.08 R. The rule beat random direction by 0.10-0.13 R; costs ate it | M; cost lesson |
| ["spy-0dte-research", 2026](https://spy-0dte-research.pages.dev/research/) (anonymous; Option Alpha; $0.05 a leg; no live trades) | 450+ configs, about 30,000 trades, 2-year windows | Targets and stops reduced or removed edge on the short structures. A 1 PM exit destroyed edge. One long put, 9:40 entry, 11:00 time exit: PF 1.34, 39.7% wins, N 234. Many configs tried: multiple-testing risk | L-M |
| [Quantpedia, Dujava, 21 Aug 2024](https://quantpedia.com/lunch-effect-in-the-u-s-stock-market-indices/) | SPY hourly, May 2010-May 2024; charts only | Open-11:00 modest gain; 11:00-12:00 negative; 13:00-14:00 up; then sideways. No figures | M; weak |
| Muravyev and Ni 2016, [via CXO](https://www.cxoadvisory.com/equity-options/intraday-versus-overnight-option-returns/) (academic, FYI) | S&P 500 options 2004-2013, delta-hedged, gross | Overnight -1.0%, intraday +0.3% on average; worse for OTM and short-dated. Not a test of unhedged long holders | M; supports same-day flat only weakly |

I found no sourced test of EMA-cross, momentum-fade or volume-climax exits on options. The volume-climax material is definitions and scripts
with no results (CMT/TradingView pages). Treat those exits as untested.

### 3.4 Greeks-aware exits

| Source | What it gives | Fit |
|---|---|---|
| [Moontower, "Pricing 0dte's", 6 Jan 2026](https://moontowermeta.com/pricing-0dtes/) | Straddle ~ 0.8 S sigma sqrt(T); theta grows toward expiry; the straddle is the expected move, theta is its consumption. Time assumptions matter more than vol near expiry | Formula only; 0-1 DTE |
| Vendor pages on IV crush (SpotGamma and others, search summary) | Premium loss = vega x IV drop. Sell-side rules only; no long-option threshold. Marketing, no sample | L |

No source tests a theta-per-hour, delta-target or IV-change exit on long options. Section 4 has the arithmetic for this bot.

### 3.5 Execution near exits

| Source | Method, sample, costs | Result | Fit |
|---|---|---|---|
| [FlashAlpha, "What Fills Do...", 11 Nov 2026](https://flashalpha.com/articles/what-fills-do-to-an-options-backtest-mid-halfway-bid-ask-study) | 1.35M short-premium trades, 2018-2026, 11 symbols incl. TSLA; mid vs halfway vs bid/ask, quote replay, no orders | Index-ETF Sharpe 0.10 (mid), -0.25 (halfway), -0.37 (bid/ask + 1c). 0DTE lost 0.82 Sharpe mid to halfway; 1-month 0.09. Median spread cost 7.1% of credit (index ETFs), 12.7% (others). "Spreads tighter at 15:55 than 09:35": not supported, median 2 cents at both. Resting limit orders not tested | L, but the best fill-model data |
| [ORATS University](https://orats.com/university/custom-backtesting) | Default single-leg slippage 75% of the bid-ask width; commission $1.00 a contract in the main text, $0.65 intraday default; intraday data from Aug 2020 | Assumptions, not results. ORATS publishes no long-option exit result: the [50M-backtest post](https://orats.com/blog/behind-the-scenes-of-over-50-million-options-backtests) lists stops -25/-50/-75% and targets +25% to +300%, no outcomes | Method |
| [Volos, Apr 2025](https://www.volossoftware.com/insights/improving-0dte-trading-returns) | NDX options, 25% of mid-to-bid slippage assumed | About 300-350 bps a year to roll daily. Expiring ITM options averaged about 6 bps of spot spread, more than twice the close average. Sample size unstated | L; expiry day only |
| SpotGamma 0DTE guide (vendor, search summary) | "Few cents at the open to $0.50 or more by 3 PM" for OTM 0DTE | No dataset. Do not rely on it | L |
| arXiv 2407.16527, "Negative drift of a limit order fill" (academic, FYI, futures) | Fill cost about half a tick from mid | Passive orders fill when price moves against the passive side | L |

## 4. What fits this bot's data and costs

My arithmetic, not a source. Inputs are illustrative; the bot has the real IV and delta in every chain row. Check each against its own rows.

| Quantity | Working | Value |
|---|---|---|
| Option price, TSLA ~ $380 | 2% of spot, delta 0.3 | $7.60 ($760 a contract) |
| Option move for a 1% TSLA move | 0.3 x $3.80 / $7.60 | about +15% |
| TSLA 1-hour sigma at 60% IV | 0.60 / sqrt(252) / sqrt(6.5) | about 1.5% |
| Option 1-hour sigma | 1.5% x 15 | about 22% |
| +15% target / -20% stop in hourly sigmas | 15/22 and 20/22 | 0.7 and 0.9 |
| ATM theta per calendar day | premium / (2T) | 28 DTE 1.8%; 14 DTE 3.6%; 7 DTE 7.1% |
| Theta per trading hour (decay in 6.5 h) | the day figure / 6.5 | 28 DTE 0.3%; 7 DTE 1.1% |
| Give-back trigger at the gate | 25% x 5% gain | 1.25% of price paid |

What follows from it:

1. **Both barriers sit inside one hourly sigma.** The ladder is a noisy first-passage race. Direction and cost decide the result, not theta.
2. **Theta is not an intraday lever at 14-90 DTE.** Intraday noise is 20-70 times theta per hour. A theta-per-hour exit has no support. Theta matters for overnight and gap risk.
3. **The spread is the main cost.** Entry at the ask and exit at the bid costs one spread, 1-5% of premium. That is 7-33% of a +15% target.
4. **The 1.25% give-back trigger is smaller than one spread.** A bid-based trigger of that size fires on quote jitter. SetupAlpha's tightest give-back
   lost money on 105,708 trades (t -3.6); the middle setting was near zero. Tonight's replay gave about no change at the 5% gate (-$20) and
   -$434 at the $5 gate. This agrees: the gate and threshold must scale with the spread.
5. **One contract cannot scale out.** A $500-$1,000 lot is mostly one contract. Reid's test also found every partial exit lowered return.
6. **The 5-second watch is the data edge.** It allows two-read confirmation, which none of the sources had.
7. **TSLA's underlying is the clean signal.** Its spread is a penny. VWAP, ATR and 5-minute channels are derivable from the bars the bot holds.
   The only evidence for them is on shares and futures. The bot's own Donchian trend-turn replay cut winners (-$135 to -$325).

## 5. Ranked shadow arms

Rank is expected information per arm slot, not expected profit. Every arm is shadow-only, profit-side only unless stated, flat by 15:40,
priced on the fresh printed bid (never a stale or modelled one), paired lot by lot against the live ladder on the same entries.
Judge on the paired difference per lot in dollars after the spread and $0.14 fees. Floor: 30 lots where the arm differs from the live rule
(CLAUDE.md section 5). Illustration: detecting +$20 a lot with a per-lot SD of $80 needs about 125 differing lots (80% power, 5% test); use
the bot's own SD once it has 30 lots.

| # | Arm and exact parameters | Bot data needed | Evidence | Falsified if | Lots to judge |
|---|---|---|---|---|---|
| 1 | `@ride_40`, `@ride_50`: no sale at +15%. Once the bid has reached +15% (armed), sell when the fresh bid is at or below max(peak - f x (peak - paid), paid x 1.10), with f = 0.40 or 0.50; 2 reads 5 s apart; else 15:40. The -20% stop is live before arming | 5-s bid, peak tracker (exists), 15:40 flat | Internal replay +$275 on 3 lots, one day. Convexity and tail-concentration (Nakayama; FlashAlpha shape: looser targets cost least). Against: Lay Quant's early gains reversed | Paired mean per target-reaching lot is 0 or lower after costs; or the extra dollars on lots that ran past +15% are smaller than the dollars lost on lots sold below +15% | 30 target-reaching lots; about 30-60 sessions if half reach +15% |
| 2 | `@giveback_floor`: live rung, but trigger = max(0.25 x peak gain, 2.5 x the quoted spread in dollars), 2 reads 5 s apart, gate stays 5% | 5-s bid and ask | SetupAlpha (tight give-back loses, t -3.6); the 1.25% vs spread arithmetic; internal -$20/-$80/-$434 by gate | Same paired test shows no gain over the live rung | 30 lots where the live rung fired (so far 3 fired in `long_term_giveback_shadow`) |
| 3 | `@ratchet_R`: R = 20% of price paid. At +10% (+0.5R) move stop to paid + round-trip cost. Then stop = peak rounded down to 0.5R, minus 1.0R, never below break-even. No +15% sale. Flat 15:40 | 5-s bid | Krueger, 66,511 trades: this shape +0.082 R, t 16.4 vs hold +0.053 R. Not options; the +15% target is below its 1.0R trail, so it gives back a lot on reversals | Paired mean 0 or lower, or break-even sales on lots that then ran to +15% outweigh the winners it keeps | 30 lots |
| 4 | `@vwap_loss`: armed at bid +10%. Sell when two consecutive TSLA 5-min closes are on the wrong side of session VWAP (calls below, puts above) and bid is at or above paid | TSLA 5-min bars and volume; VWAP computed | Zarattini-Aziz-Barbon VWAP stop (SPY, 19.6% a year net, in-sample). Internal trend-turn replay cut winners | Fires before +15% on most lots and pays less on average | 30 lots |
| 5 | `@chandelier`: armed at bid +10%. Calls: sell when a TSLA 5-min close is below (highest high since entry) - 3.0 x ATR(14, 5-min); puts mirrored | TSLA 5-min bars | LeBeau 22-period, 3 x ATR convention (an untested default). SetupAlpha: lows-based channels beat closes-based; tight channels worse | Same | 30 lots |
| 6 | `@exit_limit_ladder`: for target, give-back and 15:40 exits record whether the bid reached mid within 20 s, 40 s, 60 s; compare mid-if-reached with selling at the bid at once. Stops: bid at once, no ladder | 5-s bid and ask | ORATS 75%-of-width default; FlashAlpha fill-model spread; limit-order drift paper. Resting-limit fills are untested by FlashAlpha | Reach rate within 60 s below 50%, or the late fallback to the bid costs more than the saved half-spread | 30 exits |
| 7 | Measurement, not an exit: log every lot's peak gain, worst dip, IV and vega-and-theta split each cycle, and TSLA move since the open | Chain greeks, IV, bars | Sweeney's MAE/MFE method (practitioner) sets trails from the strategy's own excursions; vega x IV-change P&L split | n/a | feeds arms 1-3 and a real IV-drop test |

Slots: arms 1a, 1b, 2, 3, 4, 5, 6 make seven. Arm 7 is a record. If fewer slots exist, keep 1a, 2, 3.

## 6. What not to do

1. Do not scale out at one contract. Do not cap winners at +10% or below: the tight-target numbers above (FlashAlpha, Nakayama) all lose.
2. Do not set any trail narrower than the quoted spread. Do not use a bid-based trigger on a single read.
3. Do not rank rungs by win rate. The highest-win-rate give-back exit made the least money (SetupAlpha).
4. Do not read short-premium studies as long-option proof. A seller earns theta; a buyer pays it. FlashAlpha and spy-0dte-research say early
   exits hurt sellers. That is silent on buyers. Only "loose targets cost least" carries across, as a shape.
5. Do not build a theta-per-hour exit. The arithmetic puts it at 1/20 to 1/70 of the intraday noise.
6. Do not trust a backtest that leaves out costs. Option Alpha's ORB leak halved a returns estimate (Lay Quant); an ORB paper reproduced
   gross and was zero net (Krueger); one QuantConnect 0DTE page listed $0 fees (search summary).
7. Do not promote on three lots of one day. That is the "ride after the target" evidence today.
8. Do not assume spreads widen at 15:40-16:00, and do not assume they do not. FlashAlpha found 2 cents at 09:35 and 15:55 (index-heavy);
   Volos found expiry-day widening; SpotGamma claims $0.50 with no data. Measure TSLA's own 15:30-15:55 spread from the recorded book first.
9. Do not copy ORATS, Option Alpha or Option Omega results into a decision. The vendors publish tools, defaults and templates, not long-option exit outcomes.

## 7. Source quality notes

| Item | State |
|---|---|
| IBKR Campus copies of ORATS "180 million strategies" and the TSLA call study | 403/410; search summaries only. Not read |
| SetupAlpha, CXO, Concretum SOXX exits, FlashAlpha Alpha/Enterprise pages | Paywalled or gated. Only the visible parts used |
| Zarattini-Aziz-Barbon PDF | Binary; tables not read. Frictions and rules are from the CXO summary |
| tastylive Market Measures (long 80-delta call, 2016; short-premium 50% studies) | Episode pages carried no text; search summaries only. All profit-take studies are short premium |
| FlashAlpha, Volos, SpotGamma, Option Alpha | Vendors. FlashAlpha and Volos state samples and costs; SpotGamma and Option Alpha pages mostly do not |
| Krueger, Nakayama, Lay Quant, SetupAlpha | Self-published, unreviewed, in-sample. Treat as leads |
