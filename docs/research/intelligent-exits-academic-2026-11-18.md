# Intelligent exits for long single-leg TSLA options: academic and quantitative evidence

Written 18 Nov 2026, 12:08 ET (read from the clock). Read-only research. No code, setting or process was changed.
No personal identifier was sent in any request. Nothing here promises profit.

Source grades. **R** = I read the paper text. **A** = I read the abstract or a repository page only.
**S** = I read only a secondary summary (a digest or news page). Numbers come from R or A sources unless marked S.
Numbers marked "mine" are my own arithmetic, not a source.

## 1. The question

His words, 18 Nov 2026, after "And you have to intelligently sell. These are two rules.": "Similarly, why don't you do a deep
research in the internet on how we can enhance this particular thing?"

Question for this dimension: what do papers and regulator studies say about when a long single-leg option should be sold?
The rules in force tonight: +15% target, -20% stop, 45-day limit, event flatten, sale by 15:40 ET, and a give-back rung
(sell when a lot in profit gives back 25% of its peak gain, once the gain passed 5%). Real record: 14 trades, 9 wins, +$1,068.
Same-day: 8 trades, 7 wins, +$1,349. Overnight: 6 trades, 2 wins, -$281.

Short answer.
1. I found no paper that tests stop or target rules on long single-leg options. All stop evidence is on stocks, futures or stock portfolios.
2. Stops add value only when returns trend or switch regime. On a random walk they lower expected return. Tight stops lose to costs [1][2].
3. Delta-hedged option returns are negative at night and about zero or positive in the day [7][8]. This supports the sale by 15:40.
4. US retail buyers of short-dated options lose, mostly to the spread [10].
5. At 1-2 trades a day no exit variant can be proven this quarter. Test few variants and fix the plan first [23][25][26].

## 2. Evidence by topic

### 2.1 Stops and trailing stops

| Src | Study (market, period) | Finding | Gr |
|---|---|---|---|
| [1] Kaminski & Lo 2014, J. Financial Markets | Theory; US equity monthly 1950-2004 (working paper); daily index futures (journal) | Under a random walk a 0/1 stop-loss rule "always decrease[s] a strategy's expected return". With momentum or regime switching it can add value. Working paper: some rules added 50-100 bp a month in stop-out periods. Journal: "at longer sampling frequencies" some rules raise return and cut volatility. | A |
| [2] Lo & Remorov 2017, J. Financial Markets | US stocks 1964-2014; simulations | Tight stops lose to buy-and-hold because of trading costs. They win only with strong serial correlation. Downside cut is modest. Detail (S): cost 0.2% a trade; autocorrelation positive in the first half of the sample, negative in the second; wide 10-day stops about equal buy-and-hold risk-adjusted; the authors warn of snooping and of too-fast switching assumptions. | A, S |
| [3] Han, Zhou, Zhu 2014 (SSRN 2407199) | Monthly stock momentum 1926-2013 | A 10% stop cut the worst month of equal-weighted momentum from -49.79% to within -11.36%. Value-weighted: -64.97% to within -23.28%. Mean return and Sharpe "more than doubled". Turnover rose about 40%. Costs are argued by comparison, not modelled. | R |
| [4] Glynn & Iglehart 1995; [5] Shiryaev, Xu, Zhou 2008 | Theory, geometric Brownian motion | With positive drift, never use a trailing stop [4] (as described in the introduction of [6], which I read; I did not open [4]). The optimal rule is "buy and hold" or "sell at once", not an interior stop [5] (search abstract only). | R via [6], S |
| [6] Leung & Zhang (arXiv 1701.03960) | Theory, linear diffusions | A sell limit combined with a trailing stop is optimal. The best rule depends on the price process. | A |

Reading. A stop is a bet on serial correlation. The bot has no measured direction skill, so a random-walk prior is the safe one.

### 2.2 Profit targets, give-back and the disposition effect

| Src | Study | Finding | Gr |
|---|---|---|---|
| [16] Odean 1998, J. Finance | 10,000 discount-broker accounts, Jan 1987 - Dec 1993 | Investors realise winners faster than losers, except in December. The pattern is not justified by later performance and "leads to lower returns". Proportions 14.8% vs 9.8% are from a secondary page. | A, S |
| [15] Pitkäjärvi & Vacca 2024 (Tinbergen DP 24-039) | Finland, 15+ years of account records | Investors are 2.39 times more likely to sell a gain than a loss in options (1.34 in stocks). 96% of option investors show it. They let losing options expire. The worst results sit with the most biased. | R (intro) |
| [17] Locke & Mann 2005, JFE | Futures floor traders | Floor traders held losers longer than winners. The working paper says the more successful traders show less of it. | S |
| [22] Zarattini et al. 2024 (cites Wu et al. 2020) | Taiwan index futures, genetic-algorithm tuned | A profit target hurt and a stop helped. This is second hand and tuned in-sample. Low weight. | R (cited) |

Reading. "Sell a winner early" is the disposition pattern. The evidence says the human form of it costs money.
A fixed +15% target has the same shape. That is not proof the target is wrong. A rule can be measured; a person cannot.
Option returns are skewed and small samples mislead [10, footnote 36][29]. Three lots ran +68% to +81% on one day.

### 2.3 Options: day versus night, costs, short-dated retail

| Src | Study | Finding | Gr |
|---|---|---|---|
| [7] Muravyev & Ni 2020, JFE | S&P 500 index and equity options, Jan 2004 - Apr 2013, 1-minute quotes | Delta-hedged returns. Index: overnight -1.0% a day, intraday +0.3%. Equity options: overnight -0.4%, intraday +0.1%. Index options under 3 weeks to expiry: -2.6% overnight, +0.7% intraday. Short-term OTM: -5.3% and +0.75%. Morning about 0; last two of five intraday slices +0.16% and +0.19%. Sorting by spread did not remove it. Their reading: some investors do not update time to expiry continuously. | R (WP Nov 2015), A (JFE) |
| [8] Jones & Shemesh 2018, J. Finance | US equity options | Option returns are lower over non-trading periods, mostly weekends. They blame mispriced variance while markets are closed. | A |
| [9] Papagelis & Dotsis 2025, J. Futures Markets | Variance premium by session | The negative premium sits overnight. Intraday it is positive and often not significant. | A |
| [28] Coval & Shumway 2001, J. Finance | S&P 500 options | Zero-beta at-the-money straddles lose about 3% a week. | A |
| [10] Bryzgalova, Pavlova, Sikorskaya 2023, J. Finance | US retail options, Nov 2019 - Jun 2021 | Quoted spread under 1 week to expiry 12.6%; effective 6.6%. Retail "lose money for all horizons": -$2.10B at a 10-day hold. Cost to the mid: $6.4B. Losses sit in long positions in short-term options. Buys held to the close: gross -$2.40M a day (t = -1.49), net -$8.71M a day (t = -5.22); only entry cost counted. All retail trades, 1-3 months to expiry: net about 0 at 5-10 days. Retail lost on TSLA options (aggregate net performance by ticker). Performance is lower when the hold spans the week end. | R |
| [11] Muravyev & Pearson 2020, RFS | US equity options, 2003-2013 | About 40% of trades time their fills. For those: conventional effective spread 6.2 cents a share, quoted 8.1, timing-adjusted 1.3. Over all trades the timing-adjusted spread is 67% of the conventional one and 53% of quoted (mine: conventional is about 79% of quoted). Traders who cannot time pay the full conventional effective spread. | R (WP Mar 2015) |
| [12] Cao, Jacobs, Ke (Dec 2023 WP) | SPX options 2004-2020 | Percentage spreads are high at the open and shortly before the close. | R |
| [13] Beckmeyer, Branger, Gayda 2023 (SSRN 4404704) | SPX retail 0DTE, Jan 2021 - Feb 2023 | Retail lost about $70M. Mean daily loss rose from about $184,000 to $358,000 after daily expiries. Descriptive. | S |
| [14] Bogousslavsky & Muravyev 2024 | Journal-verified retail trades 2020-2022 | Mean option trade return about -0.8%, "small" against 5-20% spreads. This is the one study with mild losses. | S |
| [30] Barber, Lee, Liu, Odean 2014; [31] Chague et al. | Taiwan 1992-2006; Brazil futures | Under 1% of Taiwan day traders were reliably profitable after fees. Brazil: 3.0% had positive net daily returns. | S |
| [32] SEBI 2024 | India, F&O, FY24 | 91.1% of individuals lost; 91.5% in options. Different market. | S |

### 2.4 Intraday momentum and time of day

| Src | Study | Finding | Gr |
|---|---|---|---|
| [18] Gao, Han, Li, Zhou 2018, JFE | S&P 500 ETF 1993-2013 | First half-hour return predicts the last half-hour. R2 1.6% in-sample, 1.2% out-of-sample. Stronger on volatile days. Timing Sharpe 1.08. | R (WP Dec 2015) |
| [19] Baltussen, Da, Lammers, Martens 2021, JFE | 60+ futures, 1974-2020 | The rest of the day predicts the last 30 minutes. They tie it to short-gamma hedging by option dealers and leveraged ETFs. | R |
| [20] Heston et al. 2010; [21] Lou, Polk, Skouras 2019 | US stocks | Half-hour continuation at one-day lags [20]. Momentum profit sits overnight; intraday profit has the opposite sign [21]. | S |
| [22] Zarattini, Barbon, Aziz 2024 (SSRN 4729284) | 5-minute opening-range breakout, 7,000+ US stocks, 2016-2023 | Stop at 10% of the 14-day ATR; exit at the close; $0.0035 a share commission. All-stock version: +30% net ($7,500 on $25,000) against about +200% for the S&P 500. Top-20 "Stocks in Play": +1,600%, Sharpe 2.81, in-sample. TSLA is among the top names. I found no slippage model. One author lists day-trading firms. | R |

[22] is the nearest published match to this bot: direction from the opening move, same-day exit, a volatility-sized stop.
It trades stock, not options, and it is not peer reviewed as far as I could see.

### 2.5 Volatility-scaled exits
I found no peer-reviewed out-of-sample test of ATR or realised-volatility stops after costs. The only test is [22] (stock, in-sample).
The scale of the noise (mine; Black-Scholes; assumed S = $400, IV 45%, r = 4%; strike chosen so the premium is $7, a $700 contract):

| DTE | Delta | Theta a day, % of premium | Elasticity | 1-sd daily premium move |
|---|---|---|---|---|
| 14 | 0.32 | -6.6% | 18 | 52% |
| 28 | 0.25 | -4.2% | 14 | 41% |
| 45 | 0.21 | -3.0% | 12 | 34% |
| 90 | 0.16 | -1.8% | 9 | 26% |

Elasticity = delta x S / premium. The 1-sd move = elasticity x IV / sqrt(252). At IV 60% the 28-day row gives 44%.
Theta is per calendar day. A +15% target and a -20% stop sit at one third to three quarters of one daily 1-sd move (about half at 28 DTE).
Noise alone can hit them. Each exit pays 1-5% of premium.

### 2.6 Small-sample testing of exit variants

| Src | Point | Gr |
|---|---|---|
| [23] Bailey, Borwein, Lopez de Prado, Zhu, J. Comput. Finance 2017 | Hold-out tests are "unreliable and inaccurate" for backtests. They propose CSCV to estimate the probability of backtest overfitting. | R (abstract) |
| [24] Bailey & Lopez de Prado 2014; Bailey et al. 2014 | Minimum backtest length < 2 ln(N) / E[max_N]^2 years for N trials. Five years support about 45 independent configurations. | S |
| [25] Harvey, Liu, Zhu 2016, RFS | After data mining a new finding needs t > 3.0, not 2.0. | A, S |
| [26] Johari, Pekelis, Walsh (arXiv 1512.04922) | Ordinary p-values are "wholly unreliable" when you stop on what you see. Always-valid sequential tests fix it. | A |
| [27] Bajgrowicz & Scaillet 2012, JFE | Dow Jones from 1897: even with false-discovery control, the best technical rules could not be picked ex ante. In-sample gains were "completely offset" by low costs. | A |

## 3. What applies here and what does not

| Finding | Applies? | Why |
|---|---|---|
| Night bleed, weekend effect [7][8][10] | Yes, supports the 15:40 sale | Same class (equity options); stronger for short-dated. But the returns are delta-hedged. The bot's lots are not hedged, so TSLA's own overnight move dominates. The sample is 2004-2013 and not TSLA only. |
| Intraday option return at or above 0 [7][9] | Weakly | Small (+0.1% a day for equity options) and hedged. Retail buys held to the close lost net [10]. |
| Stops on stocks [1][2][3] | Partly | No theta, no convexity, and a quoted spread near 0.04% there (3.55 bp for S&P 500 stocks, quoted in [10]) against 1-5% here. So [2] "tight stops lose to costs" bites harder here. |
| Retail short-dated losses [10][13] | Yes for the cost lesson | Losses are worst under 1 week. The bot buys 14-90 DTE. [14] finds mild losses. |
| Disposition [15][16] | Partly | A bot has no regret. A rule coded from "sell a gain that may fall" copies the pattern. |
| Intraday momentum [18][19] | No for one stock | Index and futures results with R2 of 1-2%. They say nothing about TSLA. |
| Zarattini [22] | Weak | Stock, in-sample, commission only. Architecture is close. |
| Any option-exit rule with a number | Not found | No source tests a long single-leg option sold by target or stop. |

## 4. Variants worth a shadow test here

Design. Each arm is a counterfactual exit on the same lots. All arms stay flat by 15:40. Arms are compared with B0 (the rules in
force tonight). First run: 4 arms only (V1 twice, V2 twice) [24][25]. V3 waits.

| Arm | Parameters | Evidence for | Evidence against | Falsifier |
|---|---|---|---|---|
| V1 Ride after target (replaces the +15% sale and the +5% / 25% rung) | Below +15%: no give-back sale. From +15%: sell when the gain falls to peak x (1 - g). g = 0.40 (V1a) and 0.50 (V1b). | Skewed option payoffs; big winners drive small-sample totals [10 fn 36][29]. Loose rules cost less [2]. In-repo replay: the +5% / 25% rung cut winners (-$20 to -$325); riding gave +$275 on 3 lots of one day. | Random-walk theory is neutral to negative [1][4]. 3 lots, one day, is not a test. | Paired mean P&L per lot is at or below B0 after 60 trading days. Or the sign flips when the best day is dropped. |
| V2 Wide stop (B0 give-back and target stay) | -35% instead of -20% (V2a). No stop, only the 15:40 and event flatten (V2b). | [2]: tight stops lose to costs. [1]: on a random walk a stop lowers expected return. Loss is capped at 100% anyway. -20% is about half a daily 1-sd move at 28 DTE (section 2.5, mine). | If TSLA option premiums trend after a drop, the stop helps [1]. | -20% beats -35% on paired lots by more than the spread cost. Or most -20% stops keep falling to 15:40 (see M3). |
| V3 Volatility-scaled stop (later) | Stop = max(15%, 2 x elasticity x TSLA 30-minute realised volatility). Run only if V2 shows the stop matters. | Only [22]: stock, in-sample. Evidence is weak. | No out-of-sample test exists. | No gain over V2 on paired lots. |

Measurements first. These cost nothing and need no arm. They read the recorded book.
- **M1.** TSLA option spread (% of mid) for each minute 15:00-15:59. Compare with [12]. This decides if 15:30, 15:40 or 15:50 is best.
  The papers pull both ways: spreads widen near the close [12], and the index drifts in the last 30 minutes [18][19].
- **M2.** Premium change close to open for the 6 overnight lots, adjusted by delta. Compare with [7] (-0.4% a night, hedged). n = 6 proves nothing.
- **M3.** For each -20% stop, the bid at the stop against the bid at 15:40. This tells if stops stopped losses [1].
- **M4.** For each +15% target sale, the highest bid after the sale until 15:40. This sizes what V1 could win.
## 5. What the evidence says NOT to do

1. Do not add more trend or indicator rungs. Technical rules were not selectable ex ante and costs removed in-sample gains [27].
   The in-repo replay found the trend-turn rungs cut winners.
2. Do not tighten the stop or the give-back below the noise level. Tight rules lose to costs [2] and, on a random walk, to theory [1].
3. Do not hold overnight to "let winners run" on three lots. The night is where long options lose [7][8]. The overnight record is 2 wins in 6.
4. Do not sell small winners early because it feels like control. That is the disposition pattern [15][16].
5. Do not assume mid fills. A trader who cannot time fills pays the full effective spread [11]. Retail buys lost net to cost [10].
   Check that the paper venue charges the spread before trusting any exit P&L.
6. Do not tune parameters on 14 lots, and do not read the totals as they arrive. Overfitting [23][24][25]; peeking [26].
7. Do not borrow intraday momentum results for one stock. They are index and futures results [18][19].
8. Do not read +$1,068 as skill. n = 14. The 8 same-day trades give +$1,349, and the 6 overnight trades give -$281.

## 6. Test plan (arithmetic mine)

1. Unit: the trading day. Lots on one day share one price path.
2. Metric: net P&L per lot, variant minus B0, on the same lot, from recorded bids, with the same fee and spread model.
3. Write down arms, parameters, metric and stop date before the first look.
4. Sample size: n = ((z_alpha/2 + z_beta) x sd / delta)^2. With alpha 0.05 and power 0.8 this is (2.8 x sd / delta)^2.
   If sd = $80 and delta = $20 a lot: about 125 lots, or 60-125 trading days at 1-2 trades a day.
   With the t > 3.0 bar [25] for several arms: (3.84 x 4)^2, about 236 lots. The value of sd is a guess. The repo's shadow rows give the real one.
5. Peeking: fix the horizon (60 trading days) or use an always-valid sequential test [26].

## 7. Gaps

- Kaminski & Lo [1]: I read the abstract on three pages only. The MIT server returned HTTP 429, so I did not open the full text.
- [4], [5], [13], [14], [17], [20], [21], [24], [30]-[32] are S grade. Odean's 14.8% and 9.8% are from a secondary page.
- Locke & Mann [17]: IDEAS holds no abstract. The summary is secondary.
- Muravyev & Ni [7]: I read the Nov 2015 working paper. The JFE version may differ in detail. The headline numbers match its abstract.
- Every option number is delta-hedged or an all-trade total. None is an unhedged long call on TSLA sold intraday.
- Searches for stop, target or time-stop evidence on long options returned only stock studies, patents and practitioner pages.

## 8. Sources

1. Kaminski & Lo, J. Financial Markets 18 (2014) 234-254. https://dspace.mit.edu/handle/1721.1/114876 ; WP https://econpapers.repec.org/RePEc:hhs:sifrwp:0063
2. Lo & Remorov, J. Financial Markets 34 (2017) 1-15. https://dspace.mit.edu/handle/1721.1/107017 ; https://www.cxoadvisory.com/equity-premium/stop-losses-on-stock-positions-in-depth
3. Han, Zhou, Zhu, "Taming Momentum Crashes", Oct 2014. https://ssrn.com/abstract=2407199
4. Glynn & Iglehart, Management Science 41(6) (1995) 1096-1106. https://pubsonline.informs.org/doi/10.1287/mnsc.41.6.1096
5. Shiryaev, Xu, Zhou, Quantitative Finance 8(8) (2008) 765-776. https://econpapers.repec.org/RePEc:taf:quantf:v:8:y:2008:i:8:p:765-776
6. Leung & Zhang, "Optimal Trading with a Trailing Stop". https://arxiv.org/abs/1701.03960
7. Muravyev & Ni, JFE 136(1) (2020) 219-238. https://ideas.repec.org/a/eee/jfinec/v136y2020i1p219-238.html ; WP https://www.mcgill.ca/desautels/files/desautels/muravyevninov2015.pdf
8. Jones & Shemesh, J. Finance 73(2) (2018) 861-900. https://ideas.repec.org/a/bla/jfinan/v73y2018i2p861-900.html
9. Papagelis & Dotsis, J. Futures Markets 45(7) (2025) 752-770. https://econpapers.repec.org/RePEc:wly:jfutmk:v:45:y:2025:i:7:p:752-770
10. Bryzgalova, Pavlova, Sikorskaya, J. Finance 78(6) (2023) 3465-3514. https://doi.org/10.1111/jofi.13285
11. Muravyev & Pearson, RFS 33(11) (2020) 4973-5014. https://ideas.repec.org/a/oup/rfinst/v33y2020i11p4973-5014..html
12. Cao, Jacobs, Ke, "Derivative Spreads: Evidence from SPX Options", 28 Dec 2023. https://topcat.aeaweb.org/conference/2024/program/paper/DFs2GZND
13. Beckmeyer, Branger, Gayda, SSRN 4404704. https://www.cxoadvisory.com/individual-investing/retail-0dte-option-trader-performance
14. Bogousslavsky & Muravyev, "An Anatomy of Retail Option Trading" (2024). https://www.cxoadvisory.com/individual-investing/actual-retail-option-trading-returns
15. Pitkäjärvi & Vacca, "Striking Out", Tinbergen DP 24-039/IV. https://papers.tinbergen.nl/24039.pdf
16. Odean, J. Finance 53(5) (1998) 1775-1798. https://faculty.haas.berkeley.edu/odean/papers/disposition/disposition.html
17. Locke & Mann, JFE 76(2) (2005) 401-444. https://ideas.repec.org/a/eee/jfinec/v76y2005i2p401-444.html
18. Gao, Han, Li, Zhou, JFE 129(2) (2018) 394-414. https://econpapers.repec.org/RePEc:eee:jfinec:v:129:y:2018:i:2:p:394-414
19. Baltussen, Da, Lammers, Martens, JFE 142(1) (2021) 377-403. https://econpapers.repec.org/RePEc:eee:jfinec:v:142:y:2021:i:1:p:377-403
20. Heston, Korajczyk, Sadka, J. Finance 65(4) (2010) 1369-1407. https://arxiv.org/pdf/1005.3535.pdf
21. Lou, Polk, Skouras, JFE 134(1) (2019) 192-213. https://researchonline.lse.ac.uk/id/eprint/119010
22. Zarattini, Barbon, Aziz, SSRN 4729284 (16 Feb 2024). https://ssrn.com/abstract=4729284
23. Bailey, Borwein, Lopez de Prado, Zhu, J. Computational Finance 20(4) (2017). https://escholarship.org/uc/item/4w1110bb
24. Bailey & Lopez de Prado, J. Portfolio Management 40(5) (2014) 94-107. https://papers.ssrn.com/abstract=2460551
25. Harvey, Liu, Zhu, RFS 29(1) (2016) 5-68. https://nber.org/papers/w20592
26. Johari, Pekelis, Walsh, "Always Valid Inference". https://arxiv.org/abs/1512.04922
27. Bajgrowicz & Scaillet, JFE 106(3) (2012) 473-491. https://econpapers.repec.org/RePEc:eee:jfinec:v:106:y:2012:i:3:p:473-491
28. Coval & Shumway, J. Finance 56(3) (2001) 983-1009. https://econpapers.repec.org/RePEc:bla:jfinan:v:56:y:2001:i:3:p:983-1009
29. Broadie, Chernov, Johannes, RFS 22(11) (2009) 4493-4529. https://papers.ssrn.com/abstract=965739
30. Barber, Lee, Liu, Odean, J. Financial Markets 18 (2014) 1-24. https://econpapers.repec.org/RePEc:eee:finmar:v:18:y:2014:i:c:p:1-24
31. Chague, De-Losso, Giovannetti, "Day Trading for a Living?". https://econpapers.repec.org/RePEc:fgv:eesptd:525
32. SEBI study of F&O traders, Sep 2024 (press coverage). https://www.businesstoday.in/markets/story/93-of-individual-traders-incurred-losses-in-equity-fo-during-fy22-fy24-sebi-study-447102-2024-09-23
