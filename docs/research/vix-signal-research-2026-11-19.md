# VIX research: does the VIX help the bot decide? (19 Nov 2026)

Written Thu 19 Nov 2026, 12:38 ET (read from the clock), in market hours. Read-only research.
No code, setting, process or database was changed. The live database was opened with `mode=ro` and `query_only=1`.
Every outbound request carried a neutral agent string or none. No account, key or purchase was used.
Kind of every credence below: my opinion (kind S), not a measurement. No profit is promised.

Evidence tags used in this note:

| Tag | Meaning |
|---|---|
| [V] | I read the primary page or file today, or I ran the code today |
| [S] | I saw it only in a search result or in a secondary summary. Check the paper before you quote it |
| [R] | It comes from an earlier repo note. I did not re-measure it |
| [M] | Recalled from memory. Not checked |

## 1. The question and my reading of it

The operator, 19 Nov 2026, about 12:23 ET (speech to text): "can you also do in parallel research on Wix? Looks like whenever the Wix goes up, all the stock market goes down. If the Wix goes down, stock market goes up. Can do a detailed research on this as well, how we can implement this for decision making and buying all contracts or something."

Readings, said plainly:

| Words | My reading | Reason |
|---|---|---|
| "Wix" | VIX, the Cboe Volatility Index | Speech to text. Nothing else fits "goes up, market goes down" |
| "buying all contracts" | buying option contracts, calls and puts | A reading. It could also mean "all strategies" |
| "implement for decision making" | find out if, and how, VIX can feed the bot's decisions | He did not ask for a build. This note builds nothing |

## 2. Short answer

1. The relation he sees is real, and it is mostly at the same moment. VIX is computed from S&P 500 option quotes every 15 seconds [V]. When the index falls, put prices rise, so VIX rises. VIX "goes up" because the market already went down.
2. Published work finds a predictive link only at longer horizons (days to quarters), for the index, small, and dependent on the period [S]. I found no study of VIX against the next minute, hour or day of TSLA.
3. The bot's own minute data shows no lead from the market to TSLA. The SPY return of one minute predicts TSLA's next minute with correlation +0.009 (interval -0.011 to +0.032, 26 sessions) [V, Webull tier]. VIX is a slower copy of the same information.
4. VIX was never tested as a signal in this repo. It was described once, as a daily "more big days" flag with no direction [R]. A VIX gate would have changed 4 of 12 real trades by +$29.46 net [R].
5. I skipped the daily check (part 3 of the task). No VIX history file passes both the robots.txt test and the terms test (section 6).
6. The bot cannot read the VIX index. Its Webull key reads a VIX proxy, the ETF VIXY: HTTP 200 and delay 0 on 5 Oct 2026 [V]. VIXY is not VIX.
7. Credence that any VIX rule improves results here after costs: **5%** (range 2% to 9%), opinion. The repo's own bar for building a rule live is 70%.
8. Next step: one record-only context capture (VIXY and SPY moves stored beside every decision), with its own pre-registration. Section 9.

## 3. What this repo already says about VIX

| Question | Answer | Source |
|---|---|---|
| Is VIX in the bot's code? | No. Zero hits in `src/`. The only VIXY mentions are a probe script and its test | `grep` over the repo today [V]; `scripts/probe_webull_premarket.py`, `tests/test_probe_webull_premarket.py` |
| Is a VIX series stored? | No. No file named `*vix*` holds data. Two text copies of the Cboe VIX methodology exist | `find` today [V] |
| Was VIX ever tested as a signal? | **No.** The ledger lists "VIX" as "Not tested" in M6 (market context for MACD/RSI) | `LEDGER-what-has-been-tried.md` line 208 (M6) [V] |
| What did the ledger test that is close? | T01: 11 direction signals on the 8-year tape, including TSLA's own volatility regimes: 0 of 11 survive. W3: HAR-RV volatility forecasts beat a baseline on size but not on tradable value. T05: option signals incl. TSLA term structure: none survives | ledger lines 20, 24, 163 [V] |
| Dead family that applies? | `realised_volatility_regime` (TSLA's own realised-vol regime as an entry or sizing condition) and `direction_filters_on_tape`. VIX is implied volatility of the S&P 500, so it is a different variable. The dead family is the nearest evidence: a regime label for TSLA volatility did not pay | `docs/audit/research/dead-families.json` [V] |
| Descriptive VIX study | X1 (15 Nov 2026): TSLA daily data 2018-09 to 2026-09 (2,011 sessions) against Cboe daily closes. A VIX close of 25 or more lifts the chance of a non-earnings 7% day in the next 5 sessions to 48.6% from a base near 25% (lift 1.96). It has 22 independent episodes in 8 years, under the 30 floor. About 12 trials, no multiplicity correction. "They do not give a direction" | `docs/research/enhancement-report/raw/X1-crash-regime.md` F20 to F22 [R] |
| The one live stress day | 5 Nov 2026: TSLA -10.77%. The prior VIX close was 16.61. VIX closed 28.18 that day. No VIX flag warned | X1 F24 [R] |
| A VIX gate on real trades | Rule "no new buy when the prior VIX close is 25 or more" blocks 4 of 12 `long_term` trades: two wins (+$389.72) and two stops (-$360.26). Net effect on the total: -$29.46. "A coin flip on 4 trades in 2 days" | X1 F28 [R] |
| Plan of record | `docs/research/new-strategy-rules-2026-11-18.md` F7: "VIX level or term structure: BLOCKED" (no lawful feed). `SESSION-STATUS-2026-11-11.md` item 6 and the data-capture audit rank 5: record VIX level and term ratio beside each decision. Nothing built | [V] |
| Terms history | Earlier research (C2-36, C2-37) found the Cboe delayed-quote JSON forbids "AUTO-EXTRACTION" and the Cboe terms lean against an automated daily store. Verdict: CONDITIONAL, leaning adverse | `docs/research/enhancement-report/raw/C2-data.md` [R] |

## 4. Question 1: the relation itself

### 4.1 Same time, or ahead of time?

VIX is not an independent measure of fear. It is a formula over S&P 500 option quotes.
The Cboe methodology states: "Intraday VIX Index values are based on snapshots of SPX option bid/ask quotes every 15 seconds". It also states that the components are options with more than 23 and fewer than 37 days to expiry, and that the index measures 30-day expected volatility [V: `docs/audit/research/data-sources-and-ibkr_sourcecheck/cboe/VIX_Methodology.txt` lines 16, 95; the document is Cboe, "Cboe Volatility Index methodology", `https://cdn.cboe.com/resources/vix/VIX_Methodology.pdf`, stored in the repo earlier].

So three links exist at the same moment:

| Link | Direction | Meaning |
|---|---|---|
| Index falls, put prices rise | price to VIX | VIX rises because the market fell |
| Leverage and volatility feedback | price to volatility | Falling prices raise the debt ratio and raise expected volatility. Bekaert and Wu (2000) test this [M] |
| Hedging demand | volatility to price | Dealers hedge. Their hedging can move the futures market for reasons that are not information [S: Bangsgaard and Kokholm 2024] |

The first link makes "VIX up, market down" true almost by definition. A chart of both shows one move, drawn twice.

### 4.2 What published work finds

| Horizon | Finding | Strength | Source |
|---|---|---|---|
| Same time | VIX changes and index returns are negative together, and the link is asymmetric: falls lift VIX more than rises lower it | Strong, old, many papers | Whaley (2000), "The Investor Fear Gauge", Journal of Portfolio Management 26(3): 12-17 (citation [S]; the asymmetry claim I could verify only for Whaley's later 2009 paper and for Giot's 2002 working paper [S]) |
| Seconds to minutes | VIX futures lead S&P futures on average, but the link changes over time. It is weak when volatility is low. When volatility is high, the two are strongly negative and VIX futures lead, for a short time. Dealer hedging also moves the S&P futures with no information | Medium, futures data, not stocks | Bangsgaard and Kokholm (2024), Journal of Financial Markets 67 [S: abstract-level, via search]. Also Bollen, O'Neill and Whaley (2017), "Tail Wags Dog: Intraday Price Discovery in VIX Markets", Journal of Futures Markets 37(5): 431-451 [S: title only] |
| Days to weeks | Very high VIX levels came before positive index returns over short horizons. Average-to-moderately high levels came before poor mean-variance returns. The paper urges a short-term view only | Medium, one index, one era. I read only the 2002 working paper summary and later citations, not the final text | Giot (2005), "Relationships between implied volatility indexes and stock index returns", Journal of Portfolio Management 31(3): 92-100 [S] |
| Days to months, term structure | A steep upward VIX-futures curve (contango) came before weaker later index returns. The curve was called a contrarian timing signal. One study's sample is dominated by 2008 to 2009 | Weak to medium. Mostly working papers | Fassas and Hourvouliades (2019), "VIX Futures as a Market Timing Indicator", J. Risk Financial Manag. 12(3): 113 [S]; Fassas (2012) working paper via CXO Advisory [S]; Johnson (2011) job-market paper: VIX level has little power, term structure predicts next-quarter return with adjusted R-squared 5.2% [S, not a journal paper] |
| Quarters | The variance premium (VIX squared minus expected variance) predicts index returns. Conditional volatility does not predict returns | Medium to strong at long horizons | Bekaert and Hoerova (2014), Journal of Econometrics 183(2): 181-192 [S]; builds on Bollerslev, Tauchen and Zhou (2009), Review of Financial Studies [S via Bekaert-Hoerova; the horizon is not checked here] |
| Cross-section of stocks | Stocks with high exposure to VIX changes earn lower average returns. The daily VIX change is a good proxy for volatility "innovations" at the daily level, not at the monthly level | Strong for long-run averages. It says nothing about next-day direction | Ang, Hodrick, Xing and Zhang (2006), Journal of Finance 61(1): 259-299 [S] |
| Next-day TSLA | Not found | none | No study located |

Plain reading:

1. The same-time link is certain.
2. A lead exists in futures at seconds to minutes. It is short, regime-dependent and not shown for single stocks.
3. A lead exists for the index at days to quarters. It is small, mostly "very high VIX, then a rebound", and in-sample.
4. The two leads have opposite signs in the table (a rise in VIX means the market fell; a very high level means a rebound). A rule that says "sell when VIX rises" and a rule that says "buy after a spike" both have a paper behind them. The horizon decides which one applies, and the bot trades at the hour-to-day horizon, where no paper decides.

### 4.3 VIX and high-beta stocks such as TSLA

Ang et al. (2006) [S] tie stock returns to VIX changes through exposure ("VIX beta"). That is a long-run average result across thousands of stocks. It does not say TSLA goes down the day after VIX rises.
The repo's own descriptive result is about size, not sign: a VIX close at 25 or more lifts the odds of a big TSLA day about 2 times, and gives no direction [R: X1 F20].

## 5. Question 2: TSLA-specific

### 5.1 What the bot's own data holds

| Data | Exists? | Detail |
|---|---|---|
| VIX or VIX3M series | No | Section 3 |
| TSLA 1-minute bars, Nasdaq-print tape | Yes | 2018-09-04 to 2026-09-16, 2,019 dates, in `databento_cache` [R: `signal-scan-prereg-2026-10-16.md` T1, T2] |
| Daily TSLA closes | Derived only | Take the 15:59 close of the tape (T3: "none stored; derive") [R] |
| TSLA 1-minute bars, Webull tier | Yes | 39 files, 28 Sep to 19 Nov 2026 [V] |
| SPY and QQQ 1-minute bars, Webull tier | Yes | 28 files each, 13 Oct to 19 Nov 2026 [V] |
| VIXY bars | One probe only | 5 Oct 2026, pre-market, 3 rows. No series [V: `docs/audit/webull-premarket-probe-2026-10-05.json`] |
| TSLA ATM implied volatility | Yes | `chain_summary.atm_iv`, 13 Sep to 19 Nov 2026, 14,496 rows. Three sources: `cboe_delayed` (to 28 Sep), `nasdaq_chain` (14 to 21 Sep), `webull_chain` (25 Sep on). I used `webull_chain` only [V] |
| TSLA IV by contract | Yes | The option book and `gex_levels` [R] |

The tiers are never pooled. The Webull results below stand alone. They are not blended with the Nasdaq tape.

### 5.2 My measurements (Webull tier, descriptive, below the floors)

I ran one small script at low priority (1.6 s). Sessions: 26 with complete TSLA, SPY and QQQ final 1-minute bars, 14 Oct to 18 Nov 2026. This includes the 5 Nov crash. The floor is 30 sessions, so every row below is descriptive and "insufficient" for any claim. Interval = bootstrap over sessions (1,500 resamples).

| Measure | Result |
|---|---|
| TSLA beta to SPY, 1-minute returns | 1.79 (95% 1.66 to 1.91), correlation 0.58, n = 10,140 |
| TSLA beta to SPY, 5-minute returns | 1.77 (1.59 to 1.95), correlation 0.58, n = 2,028 |
| TSLA beta to SPY, 30-minute returns | 2.02 (1.38 to 2.45), correlation 0.61, n = 338 |
| TSLA beta to QQQ (1, 5, 30 minutes) | 1.20, 1.16, 1.32; correlation 0.61 to 0.62 |
| TSLA beta to SPY, daily close to close | 2.01 (about 1.27 to 2.75), correlation 0.76, n = 25 pairs |
| Daily, SPY down days against up days | TSLA mean -1.45% (13 days) against +1.93% (12 days) |
| Does SPY in minute t predict TSLA in minute t+1? | correlation +0.009 (-0.011 to +0.032), n = 10,114 |
| Same, 5-minute steps | +0.052 (-0.044 to +0.147), n = 2,002 |
| Same, 15-minute steps | +0.036 (-0.088 to +0.145), n = 650 |
| Does TSLA lead SPY? (1, 5, 15 minutes) | +0.012, +0.066, +0.030. Nothing resolved |
| TSLA's own lag-1 autocorrelation (1, 5, 15 minutes) | +0.024, +0.104, +0.073. Not examined. Out of scope |
| TSLA ATM IV change against TSLA return, day over day | correlation -0.69, n = 23 pairs. Without 5 and 6 Nov: -0.42, n = 21. Slope -1.23 vol points per +1% TSLA |
| TSLA ATM IV change against SPY return | correlation -0.81, n = 15. Slope -3.68 vol points per +1% SPY |

What this means:

1. TSLA moves about 1.8 to 2.0 times the market and about 1.2 times QQQ. It is a high-beta stock. A market fall brings a bigger TSLA fall. That is the true part of the operator's picture.
2. At minute scale the market return does not lead TSLA. The effect is inside the same bar. VIX is a function of option quotes on the same index, so I expect it to carry no more lead than SPY does. This is an inference. I did not measure VIXY against TSLA, because no VIXY series exists.
3. TSLA's own IV falls when TSLA rises and rises when it falls (correlation -0.69, or -0.42 without the two crash days). This is the same leverage pattern as VIX against the S&P. For pricing the contracts the bot buys, the variable that matters is TSLA's own IV, which the bot already records.

Limits: 26 sessions; one crash; ATM IV is a daily median of 10:00 to 15:30 ET snapshots (days with at least 20 snapshots) against a 15:59 close; the IV definition belongs to the source; coverage is uneven (27 usable days).

### 5.3 TSLA IV against VIX: an anecdote, not evidence

I could place TSLA's IV beside VIX on four days. The VIX values come from earlier repo notes and one FRED page I read today. I did not download any series. n = 2 moves.

| Day | TSLA median ATM IV (chain_summary, webull_chain) | VIX close | Source of the VIX value |
|---|---|---|---|
| 4 Nov 2026 | 45.1% | 16.61 | [R] X1 F24 |
| 5 Nov 2026 | 62.9% | 28.18 | [R] X1 F24 |
| 12 Nov 2026 | 42.3% | 18.70 | [R] X5 F34 (FRED page, 15 Nov) |
| 18 Nov 2026 | 50.7% | 24.56 | [V] FRED page VIXCLS, read 19 Nov |

TSLA IV rose about 1.5 vol points per VIX point on 4 to 5 Nov (+17.8 against +11.6) and about 1.4 on 12 to 18 Nov (+8.4 against +5.9). TSLA IV sits at about 2 to 2.7 times the VIX level. Two points. It says nothing about a rule.

## 6. Question 3: the small check at daily frequency

**I skipped it.** The condition was: a free public daily VIX file, and robots.txt and the terms both allow an automated download. No source passes.

| Source | Robots | Terms | Result |
|---|---|---|---|
| Cboe `VIX_History.csv` on `cdn.cboe.com` | `cdn.cboe.com/robots.txt` and `cdn-api.cboe.com/robots.txt` answer HTTP 403 AccessDenied (no rules can be read). `www.cboe.com/robots.txt` disallows only `/book/` and volume reports [V] | `www.cboe.com/terms` (updated 16 Nov 2022): "You may view, print and download one copy of the Materials for your personal non-commercial use in connection with products and services offered by Cboe"; "You may not otherwise copy, reproduce, alter, store either in hard copy or in an electronic retrieval system"; the Materials "are not intended for trading purposes" [V] | **Skip.** Robots unreadable. The terms do not clearly cover a research store for a trading bot |
| FRED series VIXCLS | `fred.stlouisfed.org/robots.txt`: `/graph/fredgraph.csv` is not disallowed; `Crawl-delay: 1` [V] | FRED legal page: personal, non-commercial use only; "scripts, spiders, scrapers, bots, or any manual or automatic technology" are prohibited uses; for third-party data "The Bank cannot give you such permission". The VIXCLS notes say "Copyright, 2016, Chicago Board Options Exchange, Inc. Reprinted with permission." [V] | **Skip.** The owner is Cboe, and the FRED terms bar scripts |
| Stooq | `User-agent: *` `Disallow: /` [V] | not read | **Skip** |
| Yahoo Finance (`query1`) | `User-agent: *` `Disallow: /` [V] | not read | **Skip** |
| Alpha Vantage and similar | Needs a key or a sign-up | | **Skip** (no sign-ups, no keys) |
| Webull, the bot's own key | not applicable (licensed API) | The bot's licence | No VIX index. VIXY only, and one pre-market probe, no series |

I also did not use any copy of a VIX history that an earlier agent may have fetched. The terms question is the same for it, and none sits in the repo by name.

To run the check later, the operator can ask Cboe for permission (the Cboe use-of-content page names `permissions@cboe.com` [R: C2-36]). I did not contact anyone.

### 6.1 Pre-registration (written now, before any VIX value is read; NOT run)

Frozen: Thu 19 Nov 2026, 12:38 ET. Content hash to be added by the builder who runs it.

**Data.** VIX and VIX3M daily closes from a source the operator has cleared. TSLA from the Nasdaq-print tape, Databento cache (T1 and T2): open = open of the 09:30 bar, close = close of the 15:59 bar, regular sessions only, early closes from the exchange calendar (`tbot.market_calendar`). Eastern dates (CLAUDE.md section 1).

**Point in time.** The VIX close is stamped 16:15 ET. The 15:59 TSLA close comes before it. So any rule that trades on VIX day t trades only from the **next session open**. The same-day correlation (H1) is a description, not a trading test.

**Split.** Development: 2018-09-05 to 2025-09-16 (about 1,760 sessions). Sealed hold-out: 2025-09-17 to 2026-09-16 (about 250 sessions), the repo's own sealed final year. Nobody reads the hold-out until the development estimates, their intervals and the decision are written to the file and hashed.
Disclosure: X1 [R] already printed VIX-lift statistics over all 2,011 sessions, including the hold-out year. So the hold-out is not clean for H6 (size). It was never scored for direction (H2 to H5): X1 F28 looked at 12 live trades only.

**Closed list of hypotheses (Holm over H2 to H5; H6 is a positive control; H1 is a description):**

| ID | Statement | Test |
|---|---|---|
| H1 | Same day: corr(change in ln VIX, TSLA close-to-close log return) is negative | Pearson, Newey-West 5 lags. Expected strongly negative. Description only |
| H2 | Next-session open-to-close TSLA return is linked to today's change in ln VIX | OLS slope on standardised variables, Newey-West 5 lags, two-sided |
| H3 | Next-session open-to-close return after a VIX day-change of +10% or more differs from other days | Difference in means, session-block bootstrap, two-sided. Independent unit = episode (runs separated by more than 10 sessions) |
| H4 | Next-session return when the VIX close is 25 or more differs from other days | Same, episodes |
| H5 | Next-session return when VIX / VIX3M is 1.00 or more (backwardation) differs from other days | Same, episodes |
| H6 (control) | The next-session absolute TSLA return is larger after a VIX close of 25 or more | If this fails, the data or the code is wrong. Stop |

**Sample floors (CLAUDE.md section 5).** Under 30 independent observations for a cell: report "insufficient", never a finding. X1 counted 22 episodes for VIX 25 or more in 8 years [R]. So H3 to H5 are expected to be "insufficient" before the test starts.

**Power, computed without data.**

| Sample | n (sessions) | Smallest correlation seen at 80% power, alpha 0.05 | At Holm alpha 0.01 |
|---|---|---|---|
| Development | about 1,760 | 0.067 | 0.082 |
| Hold-out | about 250 | 0.177 | 0.216 |

Formula: (z_alpha/2 + 0.84) / sqrt(n). TSLA's daily standard deviation is about 3.97% [R: X1 F13]. A correlation of 0.067 means about 27 bp of expected next-day move per one standard deviation of the signal. The `long_term` break-even is 17.6 to 23.7 bp [R: LL5]. So the development sample can resolve only an effect about as large as the whole cost. The hold-out cannot resolve an effect that matters.

**Decision rule.** Report effect size, n and the 95% interval for each. An effect "counts" only if the Holm-adjusted p is under 0.05 in development, the sign agrees in the hold-out, and the net effect after the cost line above is positive. Otherwise: "no evidence". Refusing to conclude is a valid outcome (CLAUDE.md section 8).

**Not allowed:** changing a threshold after reading data; adding hypotheses; reading the hold-out early; pooling with the Webull tier.

## 7. Question 4: live data access

| Route | Gives | Real time? | Cost (official page) | Terms and risk |
|---|---|---|---|---|
| Webull OpenAPI, the bot's key | US stocks and ETFs, options, futures (CBOT, CME, COMEX, NYMEX), crypto, event contracts. **No index quotes named.** VIX futures trade on CFE, which is not in the listed groups | Real time with the right subscription (sandbox: 15-minute delay). VIXY answered with `delay_minutes` 0 on 5 Oct [V] | No new cost for VIXY: the bot already pays for the stock entitlement. Nasdaq Basic (Level 1) is the stated subscription. The page shows no prices | Use the existing `watch_bars` lane. Adds one request per symbol per cycle to a lane capped at 6 a minute [V: `watch_bars.py`] |
| VIXY, the ETF (ProShares) | 1x the S&P 500 VIX Short-Term Futures Index: a rolling mix of 1-month VIX futures. Expense ratio 0.85% | Same as above | Not applicable | **Not VIX.** It loses value from the roll, and it can fall "over periods even as short as one day". Its level has no fixed link to the VIX level. Use changes, not levels [V: proshares.com/our-etfs/strategic/vixy] |
| SPY option IV from the bot's own chain reader | A home-made 30-day IV for the S&P 500 (SPY options track the same index) | Real time (OPRA entitlement the bot holds) | None extra | Needs new option-contract requests. They share the cap and the 900 s breaker (CLAUDE.md section 2). I did not measure how close SPY IV tracks VIX. A build must test that first |
| Cboe Global Indices Feed | VIX and other Cboe indices | Real time, streaming | The Cboe page lists no price: "Requesting a quote to license Cboe Indices or index data is easy" [V: cboe.com/data/global-indices-feed]. Cboe DataShop SIP-fee page lists "Index, Real-Time $14.95" and "Index, Delayed $4.85" as "estimated monthly fees, per subscriber", and "External Distribution $1,500" [V: datashop.cboe.com/sip-fees; no date shown, footer 2026] | Needs a licence request. Never buy. Whether a bot's non-display use falls under the $14.95 line is not stated |
| Massive (ex-Polygon) Indices | Index tickers. The page does not name VIX in each plan. Its FAQ says VIX needs a paid tier | Starter 15-minute delay; Advanced real time | Starter $49 a month; Advanced $99 a month (my fetch of massive.com/indices, 19 Nov). Plans are "Individual use" | Terms for a bot not read. Never buy |
| Interactive Brokers market-data page | Cboe index data (VIX inclusion not confirmed) | Streaming | "Cboe Streaming Market Indexes $3.50" per an earlier repo note [R: X5 F28]. My fetch of the page today returned HTTP 403, so I could not recheck | Needs an IBKR account. Not rechecked |
| Cboe free delayed page and CDN JSON | VIX with a delay | Delayed | Free | The Cboe delayed-quote pages forbid "AUTO-EXTRACTION PROGRAMS" and Cboe says it will block IP addresses [R: C2-37]. **Do not poll** |
| Cboe `VIX_History.csv`, FRED | Daily history | End of day | Free | Section 6. Terms block it for the bot |

Delay matters here. VIX is computed every 15 seconds. A 15-minute-delayed VIX shows the market as it was 15 minutes ago. Against TSLA, which moves 25 bp in 5 minutes (my table), that is stale. A delayed feed cannot serve an intraday gate.

## 8. Question 5: how a VIX input could be used

The bot's strategies: `opening_drive`, `macd_rsi`, `signal_desk` (shadow) and `long_term` (paper, sold the same day since 19 Nov). Entries come after a move. A VIX rise says the market already fell.

| Use | How | Evidence | Risk | Worth a shadow test? |
|---|---|---|---|---|
| (a) Gate: no new calls (or no new buys) when VIX or VIXY jumps X% in Y minutes | Skip entries in stress | Lift 1.3 to 3.0 times for a big day, no sign [R]. A prior-close gate on 12 real trades: +$29.46 net change, "a coin flip" [R]. The two 5 Nov puts, bought 09:32 and 09:39 and sold in 3 to 5 minutes for +$324.72, may have sat inside such a spike. Whether VIX had already jumped at 09:32 is not known | A gate is not free. It can block the trades that earn most on stress days. The threshold X is a fitted number with about 22 independent stress episodes in 8 years | **Yes, as a what-if row** (record the buy that the gate would have blocked, apply nothing). Same pattern as DESK-SHADOW-BAR |
| (b) Direction input: VIX up means puts, VIX down means calls | A vote beside the drive's direction | Same-time link only. No lead at 1 minute for the market return itself (+0.009). Horizon-split literature: opposite signs at different horizons | Late entry: the move is done when VIX shows it. Double counting with the TSLA move and SPY/QQQ, which M6 found useless as a filter for MACD/RSI (0 of 8) [R] | Only as a recorded feature. No arm that trades |
| (c) Pick calls against puts, or the expiry | Use VIX level and term structure as a regime label | Term-structure papers are about index returns over weeks to quarters [S]. Dead family `longer_dated_itm_vertical_structures` and the 14-30 DTE result [R] | Expiry choice has already lost in the ledger. A regime label with 22 episodes cannot be graded | No. Record the label only |
| (d) Price: VIX up makes options dearer, so buying after a spike pays more and then loses from IV falling back | Avoid paying market-wide IV that mean-reverts | Real mechanism. Two real stops on 10 Nov came from IV drift with a flat stock: vega loss -$116.6 and -$108.3 [R: X1 F29]. TSLA IV moved 1.4 to 1.5 vol points per VIX point on two episodes (anecdote) | TSLA's own IV is the better variable, and the bot records it. The surface and the rich-expiry skip (band 0.09) already use TSLA's own IV. VIX would add only the market part of IV, and TSLA's IV history here starts 13 Sep 2026 (about 45 sessions), too short for an IV percentile | **Test with TSLA's own IV first, on data that exists:** does entry-time IV (above its own recent median) predict the vega part of `trade_postmortem` P&L? No VIX needed. Sample is small (about 12 to 25 trips), so expect "insufficient" |

### 8.1 What a test needs

| Test | Sample unit | Floor | Time at the current pace | Note |
|---|---|---|---|---|
| Continuous context feature (VIXY or SPY change, 5, 15 and 30 minutes) against the 1-hour result of existing shadow rows | Session | 30 sessions to say anything but "insufficient" (about 6 weeks) | 6 weeks to a first look. From my SPY data, the 5-minute lead-lag interval is +/-0.095 at 26 sessions. To reach +/-0.03 I need about 260 sessions (one year). At the 1-minute step, +/-0.022 now, so +/-0.01 needs about 126 sessions (6 months) | VIXY adds its own noise (an ETF with wider spreads). The SPY numbers are a lower bound on the time needed |
| What-if gate rows | Episode (a spike window) | 30 independent episodes | Unknown until the spike rate of VIXY is measured. For VIX 25 or more, 22 episodes in 8 years means about 11 years for 30. Intraday spikes are more frequent, but cluster on stress days | Likely "insufficient" for a long time. Say so in the pre-registration |
| Own-IV against vega P&L | Trade | 30 trips | The ledger holds about 12 to 25 real trips since 13 Sep | Likely "insufficient" now |

Each test needs its own pre-registration with a frozen threshold list and a sealed period, before the first row is read.

## 9. Recommendation

**Credence (opinion, kind S).** Any VIX or VIXY rule (a to d below) improves net results here after costs, within one year, on paper: **5%** (range 2% to 9%). This is the union of the four lines below. They are not independent, so I did not add them.

| Sub-claim | Credence | Reason |
|---|---|---|
| (a) A spike gate removes more loss than gain | 4% | It can lower variance. 4 real trades say nothing |
| (b) VIX change predicts TSLA direction after costs | 2% | Coincident by construction. Costs 17.6 to 23.7 bp. Ledger range for any durable rule: 2% to 6% [R] |
| (c) VIX regime picks side or expiry | 1% | Same dead families |
| (d) VIX adds to TSLA's own IV for pricing | 2% | Own IV is already used and is the closer variable |

The repo's rule is 70% plus a pre-registered out-of-sample pass before anything goes live [R: memory note "Operator 70% rule, 16 Oct"]. Nothing here is near it. So: record-only.

**Next step (record-only, after 16:00 ET, no build during market hours):**

1. Add VIXY (US_ETF) to the shadow bar watcher and store its 1-minute bars the way SPY and QQQ are stored. One more request per cycle. The 5 Oct probe shows it answers.
2. Store one context row per decision and per shadow prediction: VIXY and SPY change over 5, 15 and 30 minutes and day to date, the bar stamp, and the age. A missing bar is `None`, never zero and never a filled-forward value.
3. Optional, after a separate review of request load: SPY 30-day ATM IV from the bot's own chain reader, as a home-made VIX. Test first how close it tracks VIX once VIX data can be used lawfully.
4. Add a what-if column "would the (a) gate have blocked this?" with a frozen threshold, in the style of DESK-SHADOW-BAR. Apply nothing.
5. Write the pre-registration (hypotheses, frozen thresholds, sealed period, floors) before the first context row is read.
6. In parallel, with data that exists: the own-IV against vega test of row (d).
7. Operator decision, not mine: whether to ask Cboe for permission to use the daily history for research. If yes, run the section 6 pre-registration as written.

**Exact files a later build would touch (record-only).** I read `watch_bars.py` and the schema pattern. The other files need the builder to trace them.

| File | Change |
|---|---|
| `src/tbot/data/watch_bars.py` | Add `"VIXY": "US_ETF"` to `SYMBOL_CATEGORY` (a symbol not listed is not asked) |
| `src/tbot/app.py` | Wire the lane and the context writer (trace how the SPY and QQQ lanes are built) |
| `src/tbot/shadow_learning/compute/macd_rsi_watch.py`, `src/tbot/shadow_learning/research/macd_rsi_watcher.py` | VIXY must **not** join `WATCHED_SYMBOLS`. It is context, never a watched trade |
| `src/tbot/storage/schema.sql`, `src/tbot/storage/db.py` | New table, for example `market_context_row`, local disk only. A migration that uses `ALTER TABLE ADD COLUMN` where needed (the repo has been bitten before by `CREATE TABLE IF NOT EXISTS` on an existing table) |
| `src/tbot/learning/vix_context_shadow.py` (new) | Read-only writer. Imports nothing of the order path |
| `src/tbot/learning/vix_context_boot.py` (new) | Boot line: the switch, its source, what is recorded |
| `src/tbot/config.py` | Switch `vix_context_record_enabled`, paper only, with a prod pin and a rollback row, as DESK-SHADOW-BAR does |
| `src/tbot/web/api.py`, `src/tbot/web/static/index.html` | A read-only view, so the record has a reader (the repo's "built, tested, never called" rule) |
| `CLAUDE.md` | A dated entry with the operator's words and my reading of them, before the build goes live |
| Later, only if a test passes: `src/tbot/risk/rules.py`, `src/tbot/engine.py` | A gate. Needs its own entry, a prod pin and 70% |

**Tests named after the mistake:**

| Test | The mistake it guards |
|---|---|
| `test_a_vix_close_from_after_the_decision_was_read_as_known` | The 16:15 VIX close used for a 15:59 TSLA decision. Point in time |
| `test_a_missing_vixy_bar_was_filled_forward_as_a_reading` | Unknown is not zero, and not the last price |
| `test_vixy_level_was_read_as_the_vix_level` | VIXY is a decaying futures ETF. Use changes. Never compare its level to 25 or 30 |
| `test_a_vixy_answer_with_an_old_stamp_counted_as_fresh` | A 200 response is not health. Judge the bar's own stamp |
| `test_vixy_and_tsla_rows_from_different_tiers_were_blended` | Tiers are never pooled (Webull against the Nasdaq tape) |
| `test_vixy_joined_the_watched_symbols_and_was_traded` | The context symbol reached a decision universe |
| `test_the_vix_context_writer_reached_the_order_path` | Import-closure guard, like `test_drive_earn_back_cannot_reach_the_live_desk` |
| `test_the_prod_profile_recorded_vix_context` | Paper-only pin held at every door |
| `test_overlapping_spike_windows_were_counted_as_independent_episodes` | Episodes, not days or minutes, are the sample |
| `test_the_sealed_year_was_read_before_the_estimates_were_written` | A holdout opened early is not a holdout |
| `test_a_what_if_gate_row_changed_an_order` | The what-if gate must apply nothing |
| `test_a_delayed_vix_quote_was_used_as_real_time` | A 15-minute delay is stale against TSLA's pace |

## 10. Not claimed

1. That VIX has no value for TSLA. I found no test. That is not a test result.
2. That the operator's picture is wrong. "VIX up, market down" is true at the same moment. I claim only that it is the same move.
3. Any result from the daily check. It was not run. The pre-registration is a plan.
4. That VIXY behaves like VIX. It does not, by design. Its minute-level link to TSLA is unmeasured.
5. That SPY's lack of lead at 1 to 15 minutes carries over to VIX. It is an inference from how VIX is built.
6. Any number from the Webull-tier measurements as a finding: 26 sessions, one crash, below the 30 floor. They describe; they do not establish. The beta figures are not out-of-sample.
7. The TSLA IV against VIX table: two moves, VIX values from earlier notes and one page I read. It is an anecdote.
8. That the academic results hold for TSLA, intraday, or after costs. Most are about the index, at days to quarters, and several are working papers or secondary summaries [S].
9. The prices in section 7. They come from official pages I read today, are labelled "estimated" by Cboe, and say nothing on what a non-display bot licence costs. I bought nothing and contacted no vendor.
10. That the Cboe or FRED terms forbid a one-time personal download. I judged the terms unclear for this use and chose not to proceed. A lawyer's reading may differ. The operator decides.
11. Any claim of profit. Credence 5% is an opinion.

## 11. What I ran

| Step | Detail |
|---|---|
| Repo reads | `CLAUDE.md`, the ledger, `dead-families.json`, X1, X5, C2, ch1, ch5, `new-strategy-rules-2026-11-18.md`, `watch_bars.py`, `schema.sql`, the Webull probe file and fixture |
| Live DB | Read only (`mode=ro`, `PRAGMA query_only=1`): `chain_summary` only |
| Bar files | `~/.trading-bot/bars/webull-*.jsonl`: only bars the file marked final (matching `content_hash`), regular hours 09:30 to 15:59 |
| Script | A single read-only Python file in the session scratchpad (`vix_proxy_check.py`), run at `nice 19`, 1.6 s. It writes nothing. It is not in the repo. The method: log returns on 1, 5 and 30-minute steps inside each session; OLS slope; session-block bootstrap; lead-lag correlations; daily 15:59 closes; day-over-day change of the median ATM IV |
| Web | robots.txt of `www.cboe.com`, `cdn.cboe.com`, `cdn-api.cboe.com`, `datashop.cboe.com`, `fred.stlouisfed.org`, `stooq.com`, `query1.finance.yahoo.com`, `www.alphavantage.co`. Pages: Cboe terms, FRED legal page and VIXCLS series page, Webull market-data overview, Cboe VIX page, Cboe Global Indices Feed, Cboe DataShop SIP fees, ProShares VIXY, massive.com/indices. IBKR pricing returned 403. No data file was downloaded. No identity went out |
| Not run | pytest, ruff, the bot, any download of a VIX series, any heavy job |

## 12. Sources

| # | Publisher, date | Item | URL |
|---|---|---|---|
| 1 | Cboe, VIX methodology (stored in the repo; no date on the extract) | "Cboe Volatility Index methodology": 15-second snapshots, 23 to 37 day options, 30-day horizon | https://cdn.cboe.com/resources/vix/VIX_Methodology.pdf (repo copy: `docs/audit/research/data-sources-and-ibkr_sourcecheck/cboe/VIX_Methodology.txt`) |
| 2 | Cboe, terms, updated 16 Nov 2022 | Website terms | https://www.cboe.com/terms |
| 3 | Cboe, robots.txt, read 19 Nov 2026 | `www.cboe.com` disallows `/book/` and volume reports. CDN hosts answer 403 | https://www.cboe.com/robots.txt |
| 4 | Federal Reserve Bank of St. Louis, read 19 Nov 2026 | FRED robots.txt, legal terms, VIXCLS page (latest 2026-11-18 = 24.56, updated 19 Nov 8:38 AM CST) | https://fred.stlouisfed.org/robots.txt ; https://fred.stlouisfed.org/legal/ ; https://fred.stlouisfed.org/series/VIXCLS |
| 5 | Stooq, Yahoo Finance, read 19 Nov 2026 | robots.txt: `Disallow: /` | https://stooq.com/robots.txt ; https://query1.finance.yahoo.com/robots.txt |
| 6 | Webull, undated | OpenAPI market-data overview: categories, subscriptions, sandbox 15-minute delay | https://developer.webull.com/apis/docs/market-data-api/overview |
| 7 | Webull probe, 5 Oct 2026 (repo) | VIXY bars HTTP 200, `delay_minutes` 0 | `docs/audit/webull-premarket-probe-2026-10-05.json` |
| 8 | ProShares, read 19 Nov 2026 | VIXY: 1x S&P 500 VIX Short-Term Futures Index, expense ratio 0.85%, roll-cost and one-day loss warnings | https://www.proshares.com/our-etfs/strategic/vixy |
| 9 | Cboe, read 19 Nov 2026 | Global Indices Feed: real time streaming, VIX on the MAIN channel, "Requesting a quote" | https://www.cboe.com/data/global-indices-feed/ |
| 10 | Cboe DataShop, footer 2026, no page date | SIP fees: Index real time $14.95, delayed $4.85 (estimated monthly, per subscriber); external distribution $1,500 | https://datashop.cboe.com/sip-fees |
| 11 | Massive, read 19 Nov 2026 | Indices plans: Basic $0 end of day, Starter $49 delayed, Advanced $99 real time; "Individual use" | https://massive.com/indices |
| 12 | Whaley, R. (2000) | "The Investor Fear Gauge", Journal of Portfolio Management 26: 12-17, doi:10.3905/jpm.2000.319728 | https://doi.org/10.3905/jpm.2000.319728 (citation [S]) |
| 13 | Giot, P. (2005) | "Relationships between implied volatility indexes and stock index returns", J. Portfolio Management 31(3): 92-100, doi:10.3905/jpm.2005.500363; working paper 2002 | https://ideas.repec.org/p/cor/louvrp/1848.html ; https://econpapers.repec.org/RePEc:cor:louvco:2002050 |
| 14 | Ang, Hodrick, Xing, Zhang (2006) | "The Cross-Section of Volatility and Expected Returns", Journal of Finance 61(1): 259-299; NBER w10852 | https://www.nber.org/papers/w10852 |
| 15 | Bekaert, G. and Hoerova, M. (2014) | "The VIX, the variance premium and stock market volatility", J. Econometrics 183(2): 181-192 | https://econpapers.repec.org/RePEc:eee:econom:v:183:y:2014:i:2:p:181-192 |
| 16 | Fassas, A. and Hourvouliades, N. (2019) | "VIX Futures as a Market Timing Indicator", J. Risk Financial Manag. 12(3): 113 | https://www.mdpi.com/1911-8074/12/3/113 |
| 17 | CXO Advisory, summary of Fassas (2012) | Change in VIX futures term structure as a stock-market return predictor | https://cxoadvisory.com/volatility-effects/change-in-vix-futures-term-structure-as-stock-market-return-predictor |
| 18 | Johnson, T. (2011) | Job-market paper, term structure of variance premium; not a journal paper | https://www.bauer.uh.edu/departments/finance/documents/seminars/Johnson_020712.pdf |
| 19 | Bangsgaard and Kokholm (2024) | VIX futures and S&P futures lead-lag, Journal of Financial Markets 67 | https://ideas.repec.org/a/eee/finmar/v67y2024ics1386418123000496.html |
| 20 | Bollen, O'Neill, Whaley (2017) | "Tail Wags Dog: Intraday Price Discovery in VIX Markets", J. Futures Markets 37(5): 431-451 | https://ideas.repec.org/a/wly/jfutmk/v37y2017i5p431-451.html |
| 21 | This repo | Ledger, dead families, X1, X5, C2, ch1, ch5, new-strategy-rules | `docs/audit/research/LEDGER-what-has-been-tried.md`; `docs/audit/research/dead-families.json`; `docs/research/enhancement-report/raw/X1-crash-regime.md`; `docs/research/enhancement-report/raw/X5-data-sources.md`; `docs/research/enhancement-report/raw/C2-data.md`; `docs/research/enhancement-report/ch5-crash.md`; `docs/research/new-strategy-rules-2026-11-18.md` |
