# Backtesting TSLA option strategies with zero paid data: free historical sources, modelled pricing, record-forward snapshotting, open-source backtesters, validation methodology, and result labelling

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 42 findings, 14 recommendations, 14 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] yfinance intraday lookback caps (from source code): 1m requests are clamped to an 8-day window (start = end - 691200 s) and Yahoo only serves ~30 days of 1m history (min_lookbacks['1m']=30 days); 2m/5m/15m/30m/90m are clamped to 60 days; 1h/60m to 730 days; 1d/1wk have no cap (period='max' works).

- Source: https://github.com/ranaroussi/yfinance/blob/main/yfinance/scrapers/history.py
- Dated: accessed 2026-09-02 (main branch)
- Notes: Practical rule: 1m needs 7-day chunked requests and only ~1 month total; anything longer than 2 years must be daily.

### 2. [high] yfinance Ticker.option_chain(date=None) returns only currently listed expirations (parsed from Yahoo's live optionChain.expirationDates); there is no historical chain endpoint. Columns: contractSymbol, lastTradeDate, strike, lastPrice, bid, ask, change, percentChange, volume, openInterest, impliedVolatility, inTheMoney, contractSize, currency.

- Source: https://github.com/ranaroussi/yfinance/blob/main/yfinance/ticker.py
- Dated: accessed 2026-09-02 (main branch)
- Notes: Requesting a non-listed date raises 'Expiration ... cannot be found'. Useful only as a live snapshot source.

### 3. [high] yfinance README: 'the Yahoo! finance API is intended for personal use only'; yfinance is not affiliated with Yahoo and users must consult Yahoo's terms of service for rights to downloaded data. License of the library itself: Apache 2.0.

- Source: https://github.com/ranaroussi/yfinance/blob/main/README.md
- Dated: accessed 2026-09-02
- Notes: Terms-of-use risk for any redistribution; fine for a personal paper-trading bot.

### 4. [medium] Yahoo's impliedVolatility values are unreliable: a 2016 analysis found call IV 50% vs put IV 32% at the same strike (decoupled, wrong forward), versus ~33% mid vols when re-implied via put-call parity; the author concluded he was 'not sure what use people can have of Yahoo implied volatilities'. Community threads also report IV errors outside RTH.

- Source: https://chasethedevil.github.io/post/yahoo_finance_implied_volatility/
- Dated: 2016-02-03 (blog); issue threads 2023-2024
- Notes: Recompute IV from bid/ask mid yourself (vollib) rather than trusting Yahoo's field.

### 5. [medium] yfinance Ticker.get_earnings_dates(limit=12, offset=0) returns upcoming and past earnings dates (default ~4 future + 8 past quarters), but multiple 2024-2025 GitHub issues report KeyError 'Earnings Date' and missing future dates.

- Source: https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_earnings_dates.html
- Dated: accessed 2026-09-02; issues #2123/#2143/#2566 (2024-2025)
- Notes: Keep a second earnings-date source (DoltHub earnings_calendar, see below).

### 6. [high] Cboe publishes free daily VIX history (1990-present) as CSV at https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv with header DATE,OPEN,HIGH,LOW,CLOSE; first row 01/02/1990. The same page offers VVIX, VIX9D, OVX, GVZ, VXEEM and single-stock vol indices only for AAPL (VXAPL) and AMZN (VXAZN) -- there is no Cboe TSLA volatility index.

- Source: https://www.cboe.com/tradable-products/vix/vix-historical-data/
- Dated: accessed 2026-09-02
- Notes: FRED mirrors VIX close as VIXCLS (latest 2026-09-01 = 16.34) but notes the data are copyrighted by Cboe.

### 7. [high] FRED series VIXCLS (Cboe Volatility Index close, daily, from 1990-01-02) is downloadable free; latest observation 2026-09-01 = 16.34; FRED states the data are copyrighted by Cboe and should be cited as Cboe via FRED.

- Source: https://fred.stlouisfed.org/series/VIXCLS
- Dated: accessed 2026-09-02

### 8. [high] DoltHub 'post-no-preference/options' (free, CC BY-SA 4.0) has table option_chain(date, act_symbol, expiration, strike, call_put, bid, ask, vol, delta, gamma, theta, vega, rho; PK date+symbol+expiration+strike+call_put) and volatility_history(date, act_symbol, hv_current/week_ago/month_ago/year_high/low + dates, iv_current/week_ago/month_ago/year_high/low + dates).

- Source: https://www.dolthub.com/repositories/post-no-preference/options
- Dated: queried 2026-09-02 via SQL API
- Notes: Schema obtained with SHOW CREATE TABLE via https://www.dolthub.com/api/v1alpha1/post-no-preference/options/master?q=... ; license text is in dolt_docs.

### 9. [high] DoltHub option_chain coverage for TSLA is a NARROW SLICE, not the full chain: on 2026-09-01 only 144 rows across 3 expirations (2026-09-16: 44 rows, strikes 290-435; 2026-10-02: 50 rows, 250-465; 2026-10-16: 50 rows, 250-465), i.e. ~22-25 strikes per side within roughly +/-25% of spot, IV ('vol') 0.385-0.588. Other sampled dates show 114-210 rows and 3 expirations.

- Source: https://www.dolthub.com/api/v1alpha1/post-no-preference/options/master?q=SELECT+expiration%2C+COUNT(*)+FROM+option_chain+WHERE+date%3D%272026-09-01%27+AND+act_symbol%3D%27TSLA%27+GROUP+BY+expiration
- Dated: queried 2026-09-02
- Notes: Contradicts blog claims of 'full option chains'. Enough for near-the-money 2-7 week strategies with real EOD bid/ask; not for far OTM, weeklies beyond ~2 weeks, or LEAPS.

### 10. [high] DoltHub TSLA option_chain history starts around Aug 2021 (no TSLA rows on 2019-02-01, 2020-01-03, 2021-04-01, 2021-06-01, 2021-07-01; rows present from 2021-08-02) and is NOT every trading day: e.g. 2023-01-03, 2024-01-02, 2024-01-04, 2024-09-03, 2024-09-05 returned nothing while 2023-01-04, 2024-01-03, 2024-01-08, 2024-09-04, 2024-09-09 had 114-162 rows. Latest TSLA date = 2026-09-01 (updated dai

ly).

- Source: https://www.dolthub.com/api/v1alpha1/post-no-preference/options/master?q=SELECT+date+FROM+option_chain+WHERE+act_symbol%3D%27TSLA%27+ORDER+BY+date+DESC+LIMIT+1
- Dated: queried 2026-09-02
- Notes: Medium article's '2019 to June 2024, 2098 symbols' is stale/inaccurate for TSLA. The SQL API times out (~'context deadline exceeded') on full-table scans; use `dolt clone post-no-preference/options` for bulk work.

### 11. [high] DoltHub volatility_history for TSLA spans 2021-01-01 to 2026-09-01 with 1,061 rows (~74% of trading days), giving a free daily TSLA IV proxy (iv_current) and 30-day-style HV (hv_current). Samples: 2021-09-01 iv 0.3845/hv 0.3320; 2023-09-01 iv 0.4517/hv 0.4793; 2025-09-02 iv 0.4691/hv 0.4322; 2026-09-01 iv 0.4053/hv 0.6118 (iv_year_high 0.6453, low 0.3717).

- Source: https://www.dolthub.com/api/v1alpha1/post-no-preference/options/master?q=SELECT+MIN(date)%2C+MAX(date)%2C+COUNT(*)+FROM+volatility_history+WHERE+act_symbol%3D%27TSLA%27
- Dated: queried 2026-09-02
- Notes: This is the best free TSLA IV history found. On 2026-09-01 TSLA IV/VIX ratio was ~0.405/0.163 = ~2.5x, but the ratio is regime-dependent -- prefer iv_current over VIX scaling.

### 12. [high] DoltHub 'post-no-preference/earnings' has earnings_calendar(act_symbol, date, when) plus eps_history, eps_estimate, income_statement etc.; TSLA rows: 2025-04-22, 2025-07-23, 2025-10-22, 2026-01-28, 2026-04-22, 2026-07-22, all 'After market close'.

- Source: https://www.dolthub.com/api/v1alpha1/post-no-preference/earnings/master?q=SELECT+*+FROM+earnings_calendar+WHERE+act_symbol%3D%27TSLA%27+ORDER+BY+date+DESC+LIMIT+6
- Dated: queried 2026-09-02
- Notes: Free earnings calendar for the IV-crush flagging logic.

### 13. [high] Alpaca Market Data 'Basic' plan is free: 200 API calls/min, equities real-time from IEX only with historical data 'Since 2016' and a 'latest 15 minutes' restriction (SIP history older than 15 min is accessible); options real-time via the 'Indicative Pricing Feed' with the same latest-15-minutes restriction; websocket 30 stock symbols / 200 option quotes. Algo Trader Plus is $99/mo with 10,000 call

s/min and full SIP/OPRA.

- Source: https://docs.alpaca.markets/docs/about-market-data-api
- Dated: accessed 2026-09-02

### 14. [high] Alpaca historical option data: 'Currently we only offer historical option data since February 2024.' Feeds: 'indicative' (free; 'the quotes are not actual OPRA quotes, they're just indicative derivatives. The trades are also derivatives and they're delayed by 15 minutes') and 'opra' (subscription). Endpoints: bars, trades, latest quotes, latest trades, snapshots, condition/exchange codes -- there 

is NO historical option quotes (bid/ask time series) endpoint; GitHub issue #269 'Option Quotes History' (opened 2024-12-21) is still open.

- Source: https://docs.alpaca.markets/docs/historical-option-data
- Dated: accessed 2026-09-02; issue https://github.com/alpacahq/Alpaca-API/issues/269
- Notes: So free history = trade-based OHLCV bars per contract since Feb 2024 (~2.5 years), no historical spreads.

### 15. [high] Alpaca /v1beta1/options/bars: comma-separated contract symbols 'with a limit of 100' per request; timeframes 1-59Min, 1-23Hour, 1Day, 1Week, 1/2/3/4/6/12Month; page limit default 1,000, max 10,000; fields o,h,l,c,v,n,vw,t; default end is 15 minutes ago without real-time access.

- Source: https://docs.alpaca.markets/reference/optionbars
- Dated: accessed 2026-09-02

### 16. [high] Alpaca option chain snapshot endpoint GET /v1beta1/options/snapshots/{underlying_symbol}: feed opra|indicative, limit 1-1000 (default 100), filters type, strike_price_gte/lte, expiration_date(_gte/_lte), root_symbol, updated_since, page_token; each contract returns latestQuote (bid/ask + sizes + exchange), latestTrade, greeks (delta, gamma, theta, vega, rho), impliedVolatility, and daily/minute ba

rs.

- Source: https://docs.alpaca.markets/reference/optionchain
- Dated: accessed 2026-09-02
- Notes: Core primitive for the record-forward recorder: ~8-10 paged calls per full TSLA chain snapshot, well inside 200 calls/min.

### 17. [high] Alpaca paper accounts: 'In the Paper environment, options trading capability will be enabled by default'; 'All paper trading accounts will automatically have access to Level 3 strategies' (multi-leg: straddles, strangles, iron condors/butterflies, credit/debit/calendar spreads) since 2025-02-25. Options orders: market, limit, stop, stop_limit; time_in_force day or gtc; extended_hours must be false

.

- Source: https://alpaca.markets/blog/level-3-options-trading-now-available-with-alpacas-trading-api/
- Dated: 2025-02-25 (blog); docs accessed 2026-09-02 https://docs.alpaca.markets/docs/options-trading
- Notes: Level 3 docs page notes equity-option combos unsupported and leg ratios must have GCD=1.

### 18. [high] Alpaca expiration handling: from 3:30 PM ET on expiration day no new option positions may be opened; long calls/puts ITM by $0.01 or more are auto-exercised if buying power suffices, otherwise liquidated; covered calls / cash-secured puts ITM by $0.01 are auto-assigned; OTM positions may be liquidated depending on market conditions. On PAPER, non-trade activities (exercise/assignment) appear in Ac

tivities only the next day.

- Source: https://docs.alpaca.markets/docs/options-trading-overview
- Dated: accessed 2026-09-02
- Notes: Backtest must mirror the 3:30 PM cutoff and $0.01 rule to match paper-trading behaviour.

### 19. [high] OCC 'exercise by exception' automatically exercises expiring equity options that are $0.01 or more in the money (customer, firm and market-maker accounts); exchanges' exercise-notice cut-off is 4:30 p.m. CT (5:30 p.m. ET), brokers usually earlier; 'your firm may have a different threshold'.

- Source: https://www.optionseducation.org/referencelibrary/faq/options-exercise
- Dated: accessed 2026-09-02

### 20. [high] Cboe serves a free, key-less, 15-minute-delayed full option chain JSON at https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json with a timestamp and per-contract fields bid, bid_size, ask, ask_size, iv, open_interest, volume, delta, gamma, vega, theta, rho, theo, change, open, high, low, tick, last_trade_price, last_trade_time, percent_change, prev_day_close; the nearest expiry alone (2

026-09-02) had 481 contracts with strikes 160-585; the file exceeds ~900 KB.

- Source: https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json
- Dated: accessed 2026-09-03 03:57 UTC (timestamp in file)
- Notes: Total contract count could not be read (response truncated by tool). Undocumented endpoint: may change or be rate-limited; pair with Alpaca snapshots.

### 21. [high] TSLA currently lists 22 expirations: Mon/Wed/Fri weeklies (2026-09-02, 09-04, 09-09, 09-11, 09-14, 09-16, 09-18, 09-25, 10-02, 10-09, 10-16), monthlies/quarterlies (2026-11-20, 12-18, 2027-01-15, 02-19, 03-19, 06-17, 09-17, 12-17) and LEAPS (2028-01-21, 06-16, 12-15).

- Source: https://www.stockoptionschannel.com/symbol/tsla/
- Dated: accessed 2026-09-02
- Notes: Combined with ~240 strikes/side on the front expiry (Cboe) and coarser $5/$10 strikes on LEAPS, the full chain is roughly 6,000-10,000 contracts (estimate).

### 22. [medium] Cboe strike-interval rules for equity options: $2.50 intervals for underlyings $5-$25, $5 for $25-$200, $10 above $200, plus programs allowing $1 strikes (limited classes) and $5 strikes above $200 in selected classes; exchanges adjust intervals per class over time.

- Source: https://cdn.cboe.com/resources/regulation/circulars/regulatory/RG11-004.pdf
- Dated: 2011 circular; still-current framework per 2021-2025 SEC filings
- Notes: Explains why TSLA's front expiries show dense strikes (160-585) while LEAPS are sparse -- affects storage estimates and strike-selection logic.

### 23. [high] Massive (formerly Polygon.io; polygon.io/pricing 301-redirects to massive.com) offers 'Options Basic' at $0/month: '5 API Calls / Minute', '2 Years Historical Data', 'End of Day Data', all US options tickers; paid tiers Starter $29 (15-min delayed, unlimited calls), Developer $79 (4 yrs, trades), Advanced $199 (real-time, quotes, 5+ yrs). 'Stocks Basic' is also $0: 5 calls/min, 2 years, EOD.

- Source: https://massive.com/options
- Dated: accessed 2026-09-02
- Notes: One call per contract for its history: ~8,000 currently listed TSLA contracts = ~27 hours at 5/min; expired contracts need the reference endpoint. Fine for spot-checks, not bulk.

### 24. [medium] ThetaData's current pricing page lists no free tier for options: Value $40/mo (4 years history, 1-minute intervals), Standard $80/mo (8 years, tick), Pro $160/mo (12 years, tick). Third-party 2026 articles claiming a free '30 days EOD' tier appear stale.

- Source: https://www.thetadata.net/pricing
- Dated: accessed 2026-09-02
- Notes: Verify at signup; excluded from the zero-cost stack.

### 25. [medium] Databento gives new accounts '$125 in free credits' that 'expire 6 months after signup', one set per team, usable on 'historical data from any of our datasets'; historical data is billed $/GB of uncompressed binary; OPRA (equity options incl. single names) is a supported dataset with trades, CBBO-1m, OHLCV, statistics and definitions.

- Source: https://databento.com/pricing
- Dated: accessed 2026-09-02
- Notes: Not zero-cost long-term, but a one-off free OPRA sample (e.g., TSLA CBBO-1m for a few weeks) can calibrate/validate the modelled pricer.

### 26. [medium] HistoricalData.net offers a free 1.8 GB archive of EOD US option chains for January-June 2013 (same CSV structure as paid data: bid, ask, sizes, volume, open_interest, implied_volatility, delta/gamma/theta/vega, plus matching underlying EOD files); sample rows include TSLA. Paid: $120 for last 365 days, $590 for 2002-present.

- Source: https://historicaldata.net/options.html
- Dated: accessed 2026-09-02
- Notes: TSLA in 2013 (~$30-$100 pre-splits) is a different regime; useful only to validate the pricing/backtest pipeline, not for strategy statistics.

### 27. [low] optionsDX's homepage markets 'Free Historical Options Trading Data' with 'pre-calculated greeks, IV, and underlying price at up to minutely intervals' for SPX, VIX, SPY, BTC, but the page does not enumerate which datasets are free or whether TSLA is available; historicaloptiondata.com (DeltaNeutral) offers free EOD sample files dated 2019-08-15 and delayed intraday samples dated 2026-03-19 (a few 

days each).

- Source: https://www.optionsdx.com/
- Dated: accessed 2026-09-02; samples page https://historicaloptiondata.com/sample-files/
- Notes: Treat both as pipeline-test samples only; confirm TSLA/free status in their stores.

### 28. [low] Kaggle dataset '$TSLA Option Chains - Q1 2019 - Q4 2022' (kylegraupe/tsla-daily-eod-options-quotes-2019-2022) contains historical EOD TSLA option quotes 2019-2022; columns, license and provenance could not be verified (page returned HTTP 403 to the fetcher).

- Source: https://www.kaggle.com/datasets/kylegraupe/tsla-daily-eod-options-quotes-2019-2022
- Dated: accessed 2026-09-02 (blocked)
- Notes: Check license and whether bid/ask/IV are included before use; also spans the 2020 5:1 and 2022 3:1 splits.

### 29. [high] QuantConnect: the Free tier does not include LEAN-CLI (local coding) or local data download; local data is priced per file in QuantConnect Credits (1 USD = 100 QCC) and 'To use the CLI, you must be a member in an organization on a paid tier.' The open-source Lean repo ships only tiny sample minute option data for aapl, foxa, goog, nwsa, spy, twx (AlgoSeek format: trade, quote, open interest; minut

e only) -- no TSLA.

- Source: https://www.quantconnect.com/pricing
- Dated: accessed 2026-09-02; Lean tree https://github.com/QuantConnect/Lean/tree/master/Data/option/usa/minute
- Notes: Lean locally with free TSLA option data is not viable; cloud free tier has options data but is not zero-friction for a custom bot.

### 30. [high] optopsy (goldspanlabs/optopsy, ~1.5k stars, AGPL-3.0, Python 3.12-3.13, pandas>=2.0) is a bring-your-own-CSV options backtester with 38 built-in strategies (singles, verticals, butterflies, condors/iron condors, calendars, diagonals, straddles/strangles, covered calls, collars), per-leg delta targeting, exit_dte, capital tracking, and slippage modelling ('mid, spread, liquidity-based, or per-leg s

lippage'). Required columns: underlying_symbol, option_type, expiration, quote_date, strike, bid, ask (+ underlying_price).

- Source: https://github.com/goldspanlabs/optopsy
- Dated: accessed 2026-09-02
- Notes: Its schema maps nearly 1:1 to DoltHub option_chain (add underlying_price from the stocks DB). Daily-chain oriented; intraday not documented.

### 31. [medium] backtrader has no native options support: the maintainer's forum answers state it can backtest options as OHLC time series but has no features for handling multiple expirations and strikes; users treat each contract as a separate data feed and drive trades from the underlying.

- Source: https://community.backtrader.com/topic/1115/is-anyone-successfully-backtesting-options-with-backtrader
- Dated: forum threads 2018-2020; site returned HTTP 522 on 2026-09-02, content via search excerpts
- Notes: vectorbt likewise documents no option-chain abstraction (no primary statement found; treat as unsupported).

### 32. [medium] OptionSuite (sirnfs/OptionSuite) is an open-source Python options backtester/live-trader skeleton with an abstract data handler and a CSV handler (csvData.py, combineCSVs.py) and option/call/put base classes; small project with open issues.

- Source: https://github.com/sirnfs/OptionSuite
- Dated: accessed 2026-09-02

### 33. [medium] Tradier sandbox: 'We delay our market data the industry standard 15-minutes for all sandbox data'; sandbox rate limits 60 requests/min for market data, standard and trading endpoints (production: 120/120/60). Historically a free developer sandbox required no funded brokerage account (2014 launch), but current getting-started docs route sandbox tokens through a Tradier brokerage login.

- Source: https://docs.tradier.com/docs/rate-limiting
- Dated: accessed 2026-09-02; FAQ https://docs.tradier.com/docs/faq
- Notes: Alternative snapshot source (chains with greeks) if Alpaca/Cboe fail; confirm account requirement at signup.

### 34. [high] Merton (1973): early exercise of an American call on a non-dividend-paying stock is never optimal, so its value equals the European (Black-Scholes) price. Tesla states it has 'never declared or paid any cash dividend' and does not anticipate doing so, so TSLA calls can be priced with plain BSM; only TSLA puts carry an early-exercise premium.

- Source: https://pages.stern.nyu.edu/~sfiglews/documents/American%20Call%20Valuation%20ver7.pdf
- Dated: paper 2017 (citing Merton 1973); TSLA dividend statement via 10-K language, accessed 2026-09-02
- Notes: Figlewski's paper argues practical frictions still give American calls slight extra value; immaterial for a paper bot. Check dividend status annually.

### 35. [high] Binomial CRR trees converge at O(1/N) with sign-oscillating error as step count increases; Leisen-Reimer (Peizer-Pratt inversion pinning the strike to a node) converges monotonically and smoothly; averaging adjacent step counts also damps oscillation. QuantLib-Python exposes BinomialVanillaEngine(process, 'crr'|'jr'|'eqp'|'trigeorgis'|'tian'|'lr'|'joshi4', steps), BaroneAdesiWhaleyApproximationEng

ine, BjerksundStenslandApproximationEngine, FdBlackScholesVanillaEngine and MCAmericanEngine for American exercise.

- Source: https://quantlib-python-docs.readthedocs.io/en/latest/pricing_engines/options.html
- Dated: accessed 2026-09-02; convergence via https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4702109
- Notes: Use LR with odd steps (e.g., 201-501) or BAW for American puts; CRR only with step averaging.

### 36. [medium] vollib/py_vollib implements Black, Black-Scholes and Black-Scholes-Merton prices, greeks and implied volatility using Peter Jaeckel's 'Let's Be Rational' (max-precision IV in ~2 iterations), orders of magnitude faster than iterative solvers; from v1.0.7 the canonical package name is again 'vollib' (py_vollib remains as a compatibility shim).

- Source: https://github.com/vollib/py_vollib
- Dated: accessed 2026-09-02
- Notes: Use for re-implying IV from recorded/DoltHub mids and for vectorised BSM pricing.

### 37. [medium] Black-Scholes with a single flat volatility systematically misprices ITM/OTM options because market IV varies by strike and maturity (volatility smile/skew, steeper for equities since 1987); pricing improves when the smile is taken into account; BSM ignores early-exercise value for American puts.

- Source: https://en.wikipedia.org/wiki/Volatility_smile
- Dated: accessed 2026-09-02
- Notes: No primary source quantifies TSLA-specific BSM error; measure it from recorded snapshots (see recommendations).

### 38. [medium] Carr & Wu (2009, Review of Financial Studies 22(3):1311-1341) synthesise variance swap rates from option portfolios and find variance risk premia are strongly negative for stock indexes, while for the 35 individual stocks the premia are weaker and often statistically insignificant -- i.e. IV-minus-realised-vol is not a reliable, constant edge for single names like TSLA.

- Source: https://ideas.repec.org/a/oup/rfinst/v22y2009i3p1311-1341.html
- Dated: 2009
- Notes: Implication for modelling: setting IV = realised vol x constant is a rough proxy; use DoltHub iv_current where available.

### 39. [low] Earnings IV crush (vendor study, 4,200 events, 120 names, Jan 2021-Dec 2025, front-month ATM straddle IV close-before vs open-after): mean crush 38.2%, median 36.8%, range 11.7-71.4%; TSLA average crush 44.1% with realised/implied move ratio 1.34x; ~72% of the crush occurs at the open, the rest over 3-5 sessions. OIC (July 2026) describes IV rising steadily into earnings and gives an 80% -> 30% ex

ample.

- Source: https://www.ipresage.com/research/earnings-iv-crush
- Dated: 2026-02-07 (iPresage); OIC 2026-07 https://www.optionseducation.org/news/the-crush-is-real
- Notes: Vendor research, not peer-reviewed; use as a prior for the earnings-jump term and validate against your own recorded snapshots around TSLA earnings.

### 40. [medium] Walk-forward analysis (Pardo 1992/2008) optimises on an in-sample window, tests on the following out-of-sample window, then rolls forward; 'anchored' keeps the in-sample start fixed (growing window) while 'rolling' keeps a constant-length window; concatenated OOS segments form the honest equity curve.

- Source: https://en.wikipedia.org/wiki/Walk_forward_optimization
- Dated: accessed 2026-09-02

### 41. [high] Bailey, Borwein, Lopez de Prado & Zhu, 'The Probability of Backtest Overfitting' (J. Computational Finance 2015): PBO is estimated by combinatorially symmetric cross-validation (CSCV) over S partitions of the performance matrix across all parameter trials; Bailey & Lopez de Prado, 'The Deflated Sharpe Ratio' (J. Portfolio Management 2014) corrects a Sharpe ratio for the number of trials N, varianc

e of trial Sharpes, skewness, kurtosis and track length T, and defines a Minimum Backtest Length.

- Source: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253
- Dated: 2015 / 2014; DSR PDF https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf
- Notes: Python implementation: https://github.com/esvhd/pypbo.

### 42. [low] Monte Carlo trade-sequence analysis: permutation (reshuffle without replacement, same final equity, different drawdown path) isolates ordering/sequence risk; bootstrap (with replacement) varies both final equity and drawdown; practitioner tests report 95th-percentile MC drawdown 1.5-2.5x the single backtest's drawdown; the method assumes trade independence, so use block bootstrap when P&L is autoc

orrelated (e.g., overlapping option positions).

- Source: https://backtrex.com/en/blog/monte-carlo-simulation-trading
- Dated: accessed 2026-09-02
- Notes: Practitioner sources only; the 1.5-2.5x figure is anecdotal.

---

## Recommendations

- Adopt a four-tier data model and tag every backtest row with `data_provenance` (never blend tiers in headline metrics): (R) RECORDED intraday chain snapshots you capture from day 1; (Q) QUOTED-EOD real bid/ask/IV from DoltHub option_chain (TSLA since ~Aug 2021, 3 expiries, +/-25% strikes, gaps); (T) TRADE-BARS from Alpaca historical option bars (since Feb 2024, trade-based OHLCV, no spreads); (M) MODELLED prices from BSM/LR-binomial on free underlying bars with an IV surface. Report R and Q results as 'realistic', T as 'trade-price approximation (no spread)', M as 'indicative / synthetic'.
- Start the record-forward recorder immediately, before any strategy work: every 5 min during RTH pull the Alpaca chain snapshot (`/v1beta1/options/snapshots/TSLA`, feed=indicative, limit=1000, paginate; ~8-10 calls) and every 15 min the Cboe delayed JSON (`cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json`, includes iv/greeks/OI/theo). Store one Parquet file per day partitioned by snapshot_ts with columns: ts, source, occ_symbol, expiry, strike, right, bid, bid_sz, ask, ask_sz, last, volume, oi, iv, delta, gamma, theta, vega, rho, underlying_px. Also snapshot the underlying quote and record wall-clock latency.
- Budget storage from these estimates (own arithmetic from 22 expiries x ~180 avg strikes x 2 sides = ~8,000 contracts; ~19 fields; CSV ~150-200 B/row, Parquet+zstd ~20-40 B/row): full chain at 5-min cadence = ~624k rows/day = ~100-125 MB CSV or ~12-25 MB Parquet per day = ~3-6 GB/yr; 15-min cadence ~1-2 GB/yr; EOD-only ~60 MB/yr. A filtered universe (8 nearest expiries, strikes within +/-20% of spot, ~1,000 contracts) at 5-min cadence is ~0.6 GB/yr. Keep the full chain at 15-min plus the filtered universe at 1-5 min.
- Backtest on recorded snapshots with an event-driven simulator that steps snapshot-by-snapshot: signals may only use snapshots with ts <= decision time; fills occur on the NEXT snapshot (not the signal snapshot) to avoid look-ahead; default fill = mid +/- 50% of the half-spread toward the passive side, stress case = full bid/ask crossing; reject fills when bid == 0, spread/mid > 25%, or ask_sz/bid_sz below the order size; write per-trade `fill_model` and `spread_at_fill`.
- Use DoltHub as the deep free history: `dolt clone post-no-preference/options` (and /stocks, /earnings) rather than the SQL API (which times out on full scans). Feed option_chain rows into optopsy (columns map directly: quote_date=date, underlying_symbol=act_symbol, option_type=call_put, bid, ask; join underlying_price from the stocks DB). Restrict Q-tier strategies to what the slice supports: 2-7 week DTE, deltas roughly 0.15-0.85, entries/exits at EOD mid or worse. Handle missing days explicitly (carry positions, do not synthesize quotes).
- Build the modelled pricer as: calls = Black-Scholes-Merton (TSLA pays no dividend, so American = European); puts = Leisen-Reimer binomial (odd steps, e.g. 301) or Barone-Adesi-Whaley via QuantLib; IV from a daily surface fitted to DoltHub `vol` (quadratic-in-log-moneyness smile per expiry + linear/sqrt-time term structure interpolated to target DTE); before Aug 2021 or when the fit fails, fall back to iv_current (volatility_history, from 2021-01-01) and, before 2021, to realised vol (20/60-day) scaled by the trailing median IV/HV ratio with VIX used only as a regime feature. Recompute IV yourself with vollib from mids; never trust Yahoo's impliedVolatility.
- Calibrate and publish the model error continuously: each day price every recorded contract with the pricer and store abs/relative error by (moneyness bucket, DTE bucket, time-of-day). Use the resulting MAPE bands to (a) add synthetic spreads to modelled fills and (b) attach an error bar to every M-tier metric. Promote a strategy from M-tier to paper only after it also survives R/Q-tier tests.
- Mirror the paper venue's expiry mechanics in the backtester: no new positions after 3:30 PM ET on expiry day; long options ITM by >= $0.01 at the 4:00 PM close are exercised (or liquidated if buying power is insufficient) and short ITM options are assigned; settle via intrinsic value against the official close and convert to a stock position where applicable; OTM expires worthless. Add a `pin_risk` flag when |spot - strike| < 0.5% at 3:30 PM.
- Model early assignment on short TSLA puts only (calls never rationally early-exercised): assume assignment at the close of any day when the put's extrinsic value (mid - intrinsic) < $0.05 and it is deep ITM; log it as an event so P&L attribution is explicit. Skip the rule for calls.
- Earnings handling: load TSLA earnings dates (DoltHub earnings_calendar 'After market close', cross-check yfinance get_earnings_dates) and tag every trade whose holding window spans an event. In the modelled pricer add an event-variance term to expiries that span earnings (sigma_total^2 T = sigma_diffusive^2 T + sigma_event^2, with sigma_event calibrated from recorded front-vs-back IV term-structure kink or a prior of ~40-45% front-month IV crush for TSLA) and remove it at the next open. Report earnings-spanning trades as a separate cohort.
- Validation protocol: rolling walk-forward (e.g., 12-month in-sample / 3-month out-of-sample, anchored variant as a robustness check) over Q+T+R data; compute PBO via CSCV (pypbo) and the Deflated Sharpe Ratio across ALL parameter trials you ran (log every trial); Monte Carlo resequencing of daily P&L using block bootstrap (block length >= typical holding period) to report 5th/95th percentile drawdown and time-to-recovery; require the DSR-implied minimum backtest length before promoting anything.
- Engine choice: use optopsy for EOD (Q-tier) strategy screening and a small custom snapshot-driven simulator (pandas/polars over Parquet) for R/T tiers; do not build on backtrader or vectorbt (no chain/expiry abstraction) or on Lean locally (paid tier required, no free TSLA option data).
- Zero-cost source stack: Alpaca Basic (paper trading with Level 3 enabled by default + indicative options data + IEX/SIP stock bars since 2016), Cboe delayed chain JSON, yfinance (daily underlying, earnings fallback; respect personal-use terms), DoltHub post-no-preference (options/stocks/earnings, CC BY-SA 4.0 -- attribute and share-alike), Cboe VIX_History.csv / FRED VIXCLS. Optional one-off: Databento's $125 signup credits (expire in 6 months) for a small OPRA TSLA CBBO-1m sample to validate the recorder and pricer; Massive Options Basic (5 calls/min, 2 yrs EOD) for spot checks only.
- Label results in every report and log with: tier (R/Q/T/M), quote source (alpaca_indicative | cboe_delayed | dolthub_eod | alpaca_trade_bar | model_bsm_surface | model_bsm_rv), delay (0 / 15 min), fill model, and a 'synthetic' boolean; store the pricer version hash and calibration MAPE alongside M-tier results so they can be re-run when the model improves.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Expiry P&L: OCC/Alpaca auto-exercise at >= $0.01 ITM against the 4:00 PM ET official close; OTM expires worthless; Alpaca blocks new positions from 3:30 PM ET on expiry day and may liquidate ITM longs if buying power is insufficient -- backtests that hold to 4:00 PM will diverge from paper.
- Pin risk and after-hours moves: the underlying can move after 4:00 PM before the 5:30 PM ET exercise cutoff; short options near the strike can be assigned unexpectedly; treat |spot - strike| < 0.5% at close as uncertain outcome.
- Early assignment on short puts (deep ITM, low extrinsic, high rates); TSLA calls are not rationally early-exercised because there is no dividend -- but re-check dividend policy annually.
- Bid/ask fill assumptions: mid fills are optimistic; recorded indicative quotes are 'indicative derivatives', not OPRA NBBO, and Cboe JSON is 15 minutes delayed; zero bids, one-sided quotes and tiny sizes are common far OTM; always store spread at fill and run a full-crossing stress case.
- IV crush around earnings (TSLA front-month IV typically drops ~40%+ at the next open) and the pre-earnings IV ramp; modelled prices without an event-variance term will overstate short-vol P&L or misprice long straddles.
- Modelled-price error: flat-vol BSM misprices OTM/ITM strikes (skew), ignores American put premium, and CRR trees oscillate with step count; errors are largest for short-dated far-OTM contracts -- exactly where premium-selling strategies live.
- Data gaps and slices: DoltHub TSLA option_chain only covers 3 expiries and ~+/-25% strikes, starts ~Aug 2021, and skips trading days; Alpaca option history starts Feb 2024 and has no historical bid/ask; yfinance 1m data lasts ~30 days.
- Corporate actions: TSLA 5:1 (Aug 2020) and 3:1 (Aug 2022) splits change strikes/multipliers and OCC symbols; any pre-2022 data must be split-adjusted consistently with the underlying series.
- Recorder failures: missed snapshots, clock skew, duplicate contracts across sources, undocumented Cboe endpoint changes, Alpaca 200 calls/min and 15-minute-latest restriction, Yahoo rate limiting -- log per-snapshot completeness and never backfill silently.
- Look-ahead and survivorship: only currently listed expirations are visible live; recorded snapshots must be consumed strictly by timestamp; parameter trials must be logged for PBO/DSR; Monte Carlo resequencing must use block bootstrap for overlapping positions.
- Liquidity and capacity: OI/volume-based position limits (e.g., <= 1-5% of OI), and trade-bar (T-tier) data only exists where trades occurred -- absence of bars is not absence of quotes.
- Assignment side-effects: assigned shares/short shares change buying power and require modelling of the resulting stock position, margin and forced liquidation in paper.
- Holidays and half-days (early 1:00 PM ET closes), Mon/Wed/Fri weeklies with holiday-shifted expirations, and 0DTE contracts whose full life spans one session.
- Licensing: DoltHub data is CC BY-SA 4.0 (attribution + share-alike); Yahoo data is 'personal use only'; Cboe VIX data is copyrighted -- avoid redistribution in any published artifact.

---

## Unresolved

- Total number of TSLA contracts in the full chain (Cboe JSON was truncated; Nasdaq API timed out; Yahoo chain failed to render). Confirm by paginating the Alpaca chain snapshot (limit=1000) once and counting.
- Time-of-day and source of the DoltHub option_chain snapshots (EOD close vs. intraday) and the reason for skipped days; the repo has no README. Confirm by comparing a recorded day's 4:00 PM Alpaca mids to that day's DoltHub bid/ask.
- Whether Alpaca's /v2/options/contracts reference endpoint returns expired TSLA contracts (needed to enumerate symbols for Feb-2024-onward historical bars); fallback is to construct OCC symbols directly and probe the bars endpoint.
- Accuracy of Alpaca's free 'indicative' quotes versus true OPRA NBBO; quantify with a one-off Databento credit purchase or by comparing to the Cboe delayed JSON at matched timestamps.
- Whether Massive 'Options Basic' EOD aggregates include expired contracts for the full 2-year window; test with a few expired TSLA OCC tickers.
- Kaggle TSLA 2019-2022 EOD options dataset columns, license and quality (page blocked); download and inspect before use.
- optionsDX free dataset list and whether any TSLA data is free; check their store directly.
- Whether Tradier's developer sandbox is still available without a brokerage account and whether sandbox chains include greeks/IV; test at developer.tradier.com.
- Cboe DataShop free trials appear (per SEC fee filings) to cover only Open-Close data, not quotes; not verified for TSLA options EOD quotes.
- TSLA-specific BSM/LR pricing error magnitude versus real quotes by moneyness/DTE -- no public figure found; must be measured from your recorded snapshots.
- Whether the vendor IV-crush statistics (38% mean, TSLA 44%) hold for TSLA's Mon/Wed/Fri weeklies specifically; verify with recorded snapshots around 2026-10-21/22 earnings.
