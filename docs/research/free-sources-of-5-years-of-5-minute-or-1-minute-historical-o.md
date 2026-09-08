# Free sources of ~5 years of 5-minute (or 1-minute) historical OHLCV bars for TSLA plus daily bars, for an event-study engine — verified 2026-09-03

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 41 findings, 10 recommendations, 19 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] Alpaca Basic (free) market-data plan: equities real-time from IEX only; historical data 'Since 2016' with 'latest 15 minutes' restricted; API rate limit '200 / min'; websocket limited to 30 symbols. Algo Trader Plus is $99/month with SIP real-time, 'Since 2016' history with 'no restriction', 10,000 req/min.

- Source: https://docs.alpaca.markets/docs/about-market-data-api
- Dated: undated docs page; fetched 2026-09-03
- Notes: Primary source. 'The Basic plan serves as the default option for both Paper and Live trading accounts.'

### 2. [high] Alpaca pricing page: Free plan '$0/mo', '7+ years' historical data, '200 API calls/min', exchanges 'IEX', 'Yes, via websocket 15 minute delay via API', 'Limited to 30 symbols'; both plans list Extended Hours, Corporate Actions, Aggregate Bars, Snapshots.

- Source: https://alpaca.markets/data
- Dated: undated marketing page; fetched 2026-09-03
- Notes: '7+ years' is consistent with data starting 2016.

### 3. [high] Alpaca support article: 'you can access historical minute data back 5 years - we currently do not have data further back than 2016' and 'there are a few missing data points towards the beginning'.

- Source: https://alpaca.markets/support/alpaca-data-timeline
- Dated: December 2022 (per article)
- Notes: Stale-ish (2022) but consistent with current plan table saying 'Since 2016'. Expect gaps in 2016 data.

### 4. [high] Alpaca historical bars endpoint GET https://data.alpaca.markets/v2/stocks/bars — required params symbols, timeframe ('[1-59]Min/T', '[1-23]Hour/H', '1Day/D', '1Week/W', '[1,2,3,4,6,12]Month/M'); optional start/end (RFC-3339 or YYYY-MM-DD; end defaults to now or 15 min prior), limit default 1000 max 10,000, adjustment raw(default)/split/dividend/spin-off/all (combinable), feed sip(default)/iex/boat

s/otc, sort asc/desc, asof, currency, page_token. Response bar fields t (RFC-3339, ns precision), o,h,l,c,v,n (trade count),vw (VWAP).

- Source: https://docs.alpaca.markets/reference/stockbars
- Dated: undated reference page; fetched 2026-09-03
- Notes: Results sorted by symbol then timestamp; use next_page_token -> page_token to paginate.

### 5. [high] Alpaca Market Data FAQ: 'Our free market data offering includes live data only from the IEX exchange' and 'For historical queries, the end parameter must be at least 15 minutes old to query SIP data without a subscription.'

- Source: https://docs.alpaca.markets/us/docs/market-data-faq
- Dated: undated docs page; fetched 2026-09-03
- Notes: This is the key rule that makes 5 years of consolidated (SIP) 5-minute bars free: only the most recent 15 minutes are gated.

### 6. [high] Alpaca staff (Dan Whitnable, forum, 2025-08-14): 'Anything older than 15 minutes is available with either the Free or Algo Trader Plus subscription' and 'it's always a good practice to explicitly specify the feed, for example feed=sip. The APIs will default to a feed but may not be what you expect.'

- Source: https://forum.alpaca.markets/t/iex-or-sip-with-a-free-account/17141
- Dated: 2025-06-18 question; 2025-08-14 staff reply
- Notes: Direct staff confirmation that free accounts get SIP history.

### 7. [high] Alpaca staff on paper account with free plan (Mar 2024): error '{"message":"subscription does not permit querying recent SIP data"}' occurs because end defaults to now; 'only historical SIP data can be fetched' and 'only IEX real time data is available' on free; fix is to always set feed explicitly and ensure end is at least 15 minutes in the past.

- Source: https://forum.alpaca.markets/t/paper-account-data-query-denied/13822
- Dated: 2024-03-11 to 2024-03-13
- Notes: Explains the 403/subscription error many blogs misattribute to paper accounts lacking SIP entirely.

### 8. [medium] Alpaca paper trading docs: 'Anyone globally can create an Alpaca Paper Only Account! All you need to do is sign up with your email address.' Paper accounts get their own API keys. Also: 'As an Alpaca Paper Only Account holder, you are only entitled to receive and make use of IEX market data.'

- Source: https://docs.alpaca.markets/docs/paper-trading
- Dated: undated docs page; fetched 2026-09-03
- Notes: The IEX-only sentence conflicts with the FAQ/staff statements that SIP history older than 15 minutes is available on the free plan; most likely it refers to real-time/streaming entitlement. Flagged as an unknown to verify empirically with one request.

### 9. [low] Third-party blog (Apr 2026) claims 'Hitting data.alpaca.markets/v2/stocks/bars with paper-account credentials throws a 403 with no helpful message' and recommends feed=DataFeed.IEX for free paper.

- Source: https://hmmtrade.com/blog/alpaca-paper-gotchas
- Dated: 2026-04-28
- Notes: Secondary source; likely the default end=now / recent-SIP issue described by Alpaca staff. Do not rely on it, but test.

### 10. [high] Alpaca bar timestamp is the OPENING time of the bar: alpaca-py Bar model documents timestamp as 'The opening timestamp of the bar.' Staff (Jan 2025) confirmed the API docs saying 'closing timestamp' was 'a mistake in the API docs'. Staff (Dec 2024): 'The bar's timestamp simply indicates the start of the bar.'

- Source: https://forum.alpaca.markets/t/alpaca-historical-data-bar-timestamp/15867
- Dated: 2025-01-13
- Notes: Corroborated by https://alpaca.markets/sdks/python/api_reference/data/models.html and https://forum.alpaca.markets/t/intra-day-5-min-bar/15620 (2024-12-17). Timestamps are UTC (RFC-3339 'Z').

### 11. [high] Alpaca staff: daily and minute bars are aggregated under different rules — 'the aggregating rules for minute and daily bars are different...it is very possible that the opening price of the 9:30 minute bar won't match the daily bar's.' A reported reconciliation failure was a UTC-vs-ET confusion (09:30 ET = 14:30Z).

- Source: https://forum.alpaca.markets/t/disconnect-between-daily-and-minute-bar-data-returned-via-v2-stocks-bars/16605
- Dated: 2025-03-28 to 2025-04-02
- Notes: Relevant to an event-study engine that mixes daily and intraday bars.

### 12. [medium] Alpaca adjustment=split has had bugs from missing split records in Alpaca's corporate-actions DB (e.g., SIRI 2024-09-10 reverse split added after user reports); thread active 2021-12-19 through 2025-11-25. One user noted SIP overnight bars (00:00-00:59 on 2022-01-13) were unadjusted.

- Source: https://forum.alpaca.markets/t/data-is-not-adjusted-for-splits-despite-adjustment-split-flag/7753
- Dated: 2021-12-19 to 2025-11-25
- Notes: Recommend fetching raw and applying your own TSLA split factors, then cross-checking against adjustment=split output.

### 13. [high] Alpaca staff: minute bars on IEX-only feed have more gaps; 'There will be less missing on minute bars with SIP. But there still can be some for less frequently traded stocks.' Real-time streams have no native 5-min bar; SIP bars 'contain all the trades from all US Exchanges (instead of IEX only)'.

- Source: https://forum.alpaca.markets/t/intra-day-5-min-bar/15620
- Dated: 2024-12-17 to 2024-12-18
- Notes: Historical REST endpoint does support timeframe=5Min server-side; the 'no 5-min' comment is about the websocket stream.

### 14. [medium] Alpaca historical-stock-data page: IEX is 'approximately ~2.5% of the market volume' and 'the only feed that can be used without a subscription'; SIP is '100% of the market volume'.

- Source: https://docs.alpaca.markets/docs/historical-stock-data-1
- Dated: undated docs page; fetched 2026-09-03
- Notes: The 'only feed without a subscription' sentence appears to describe real-time; the FAQ and staff say SIP history >15 min old is free. Internal doc inconsistency — flagged.

### 15. [high] yfinance history() docstring: 'Valid periods: 1d,5d,1mo,3mo,6mo,1y,2y,5y,10y,ytd,max'; 'Valid intervals: 1m,2m,5m,15m,30m,60m,90m,1h,1d,5d,1wk,1mo,3mo'; 'Intraday data cannot extend last 60 days'. Code caps period=max lookback: 1m = 8 days (691200 s), 5m/15m/30m = 60 days (5184000 s), 1h = 730 days (63072000 s), daily+ = 99 years. auto_adjust=True, back_adjust=False, prepost=False, actions=True, r

epair=False, keepna=False by default; intraday index is tz-localized to exchange timezone.

- Source: https://raw.githubusercontent.com/ranaroussi/yfinance/main/yfinance/scrapers/history.py
- Dated: main branch; fetched 2026-09-03
- Notes: So yfinance can give at most ~60 days of 5m and ~8 days of 1m for TSLA. Daily history is full (TSLA IPO 2010-06-29).

### 16. [high] Yahoo-side error for 5m beyond 60 days: '5m data not available for startTime=1669852800 and endTime=1675209600. The requested range must be within the last 60 days.' 1m error: 'Only 7 days worth of 1m granularity data are allowed to be fetched per request.'

- Source: https://github.com/ranaroussi/yfinance/issues/1389
- Dated: 2023-02-01 (issue #1389); issue #356 for the 1m message
- Notes: 1m: 7 days per request, ~8 days total lookback; 5m: 60 days total lookback.

### 17. [high] yfinance README: 'yfinance is not affiliated, endorsed, or vetted by Yahoo, Inc.' and 'the Yahoo! finance API is intended for personal use only.'

- Source: https://github.com/ranaroussi/yfinance/blob/main/README.md
- Dated: main branch; fetched 2026-09-03
- Notes: Licensing caveat for anything beyond personal research.

### 18. [high] Polygon.io rebranded to Massive effective 'October 30, 2025 at 4 PM ET'; 'Your existing code, keys, and logins remain valid'; new host api.massive.com, api.polygon.io kept in parallel. polygon.io/pricing 301-redirects to massive.com/pricing.

- Source: https://massive.com/blog/polygon-is-now-massive
- Dated: 2025-10-30
- Notes: Any PRD text saying 'Polygon.io' should say 'Massive (formerly Polygon.io)'.

### 19. [high] Massive Stocks Basic (free): '$0/month', '5 API Calls / Minute', '2 Years Historical Data', 'End of Day Data', includes 'Minute Aggregates'. Stocks Starter $29/mo: '5 Years Historical Data', '15-minute Delayed Data'. Developer $79/mo: 10 years. Advanced $199/mo: '20+ Years Historical Data', real-time.

- Source: https://massive.com/pricing
- Dated: undated pricing page; fetched 2026-09-03
- Notes: Free tier gives only 2 years of minute aggregates — not enough for 5 years. 5 years of 5-min requires the $29/mo Starter tier.

### 20. [high] Massive aggregates endpoint GET /v2/aggs/ticker/{stocksTicker}/range/{multiplier}/{timespan}/{from}/{to}; adjusted default true; limit 'Default 5000', 'Max 50000'; t is 'The Unix millisecond timestamp for the start of the aggregate window'; 'Records date back to September 10, 2003' with depth by plan (2 years for Basic).

- Source: https://massive.com/docs/rest/stocks/aggregates/custom-bars
- Dated: undated docs page; fetched 2026-09-03
- Notes: At 5 calls/min and 50k rows/call, 2 years of 5-min bars (~40k rows) is 1 call.

### 21. [high] Databento: 'Sign up and get $125 in free credits' usable 'towards historical data from any of our datasets'; credits 'expire 6 months after signup and each team is eligible for one set of credits'. Historical pricing is usage-based '$/GB'; Standard plan '$199 per month'.

- Source: https://databento.com/pricing
- Dated: undated pricing page; fetched 2026-09-03
- Notes: Per-GB unit prices for ohlcv-1m were not renderable; use metadata.get_cost() before downloading.

### 22. [high] Databento pricing change effective 'January 13, 2025': 'pay-as-you-go pricing for historical data will remain one of Databento's core features. Usage-based historical data is not being deprecated.' Standard plan includes 'unlimited access to the entire history of OHLCV-1s/-1m, definitions, statistics, and status data for US equities'; 'Free credits can now be used toward subscriptions'.

- Source: https://databento.com/blog/upcoming-changes-to-pricing-plans-in-january-2025
- Dated: 2024-12-11
- Notes: Historical OHLCV-1m for one symbol stays pay-as-you-go and can be paid from the $125 credit.

### 23. [high] Databento XNAS.ITCH (Nasdaq TotalView-ITCH): 'Historical data, starting from May 1, 2018'; includes 'OHLCV aggregates'; pricing 'metered and usage-based ($/GB)'; new users receive '$125 of historical data credits'.

- Source: https://databento.com/blog/nasdaq-totalview
- Dated: 2022-11-29
- Notes: TSLA is Nasdaq-listed, so XNAS.ITCH covers its primary listing venue, but it is a single-venue feed, not consolidated volume. 8+ years of 1-min history available.

### 24. [high] Databento EQUS.MINI (composite of several NMS exchanges/ATSs): 'Historical Databento US Equities Mini data starts from March 28, 2023'; historical 'available for usage-based rates or with any subscription'.

- Source: https://databento.com/blog/databento-us-equities-mini-now-available
- Dated: 2025-02-01
- Notes: Only ~3.4 years of history as of 2026-09 — insufficient alone for 5 years.

### 25. [high] Databento DBEQ.BASIC: bundle of NYSE Chicago, NYSE National, IEX, MIAX Pearl feeds 'free to license' (no exchange license fees) with 'Historical data starting from April 2023'; deprecated January 13, 2025 in favor of individual datasets. Users still pay Databento usage fees.

- Source: https://databento.com/blog/dbeq-basic
- Dated: 2023-10-04 (deprecation note added later)
- Notes: 'Free to license' != free of charge.

### 26. [medium] Tiingo Starter plan: '$0/month', 'Max Requests Per Hour 50', 'Max Requests Per Day 1000', 'Max Bandwidth Per Month 1 GB', 'Unique Symbols per Month 500', end-of-day 'Historical 30+ Years'. IEX intraday not checked for Starter; Power plan '$30/month'.

- Source: https://www.tiingo.com/about/pricing
- Dated: undated pricing page; fetched 2026-09-03
- Notes: Two fetches (about/pricing and /pricing) both showed IEX intraday not listed under Starter.

### 27. [medium] Tiingo IEX intraday prices endpoint (per riingo docs): 'This feed returns the most recent 2000 ticks of data at the specified frequency'; cannot request older than today minus 2000 data points; frequencies '1min', '5min', '2hour'.

- Source: https://business-science.github.io/riingo/reference/riingo_iex_prices.html
- Dated: undated package docs; fetched 2026-09-03
- Notes: Secondary source (R client docs). 2000 x 5-min bars ~ 26 regular-hours days. Tiingo's own /documentation/iex page did not state the limit in the rendered text.

### 28. [high] Twelve Data Basic plan is free with '8 API (800 a day)' credits and '8 trial WS'; includes 'Real-time US equities and ETFs'. Grow $79/mo (377 credits/min), Pro $229/mo.

- Source: https://twelvedata.com/pricing
- Dated: undated pricing page; fetched 2026-09-03
- Notes: 8 credits/minute, 800/day.

### 29. [high] Twelve Data /time_series: intervals '1min, 5min, 15min, 30min, 45min, 1h, 2h, 4h, 8h, 1day, 1week, 1month'; outputsize default 30, max 5000; start_date/end_date; adjust 'all, splits, dividends, none' default 'splits'; timezone param (Exchange, UTC, or IANA like America/New_York) applies only to intraday intervals.

- Source: https://twelvedata.com/docs
- Dated: undated docs; fetched 2026-09-03
- Notes: Support article (updated 2025-10-16) confirms 'A maximum of 5,000 data points can be retrieved in a single request.'

### 30. [medium] Twelve Data historical depth: 'The 1-minute OHLC data is available only from February 10, 2020, at market open (09:30 AM EST)'; other intraday intervals 'typically span multiple years'; daily 'contain data for the complete history since the first trading date'. Separately, the stocks marketing page says intraday is 'Available from 2022 onward'.

- Source: https://support.twelvedata.com/en/articles/5656039-how-to-get-historical-prices
- Dated: updated 2026-01-12
- Notes: Conflicting depth statements (2020 vs 2022); actual TSLA 5min depth unverified. Could partially cover 5 years; test one request.

### 31. [high] Finnhub free tier: 60 API calls/minute; Stock Candles (historical OHLCV) returns {"error":"You don't have access to this resource."} on free keys — GitHub issue 'Free plan does not offer US Stock candles?' opened 2025-04-15, no maintainer response.

- Source: https://github.com/finnhubio/Finnhub-API/issues/546
- Dated: 2025-04-15
- Notes: Not a viable free source for candles; finnhub.io/pricing page would not render.

### 32. [medium] Stooq offers free CSV downloads of daily, hourly, and 5-minute data; hourly 'up to the last 1400 data points ... roughly 9 months'; 5-minute 'upto the last 2000 data points for a security and equates to approximately 1 month'; US stocks covered.

- Source: https://www.quantstart.com/articles/an-introduction-to-stooq-pricing-data/
- Dated: undated article; fetched 2026-09-03
- Notes: Secondary source; stooq.com/db/h/ itself returned empty content to the fetcher. Good for free daily bars, useless for 5 years of intraday.

### 33. [medium] FirstRateData free intraday page: 'we offer 1 year of free intraday data for our most popular datasets' and 'samples are limited to two weeks data'; 'All data are 1-minute intraday bars (format : timestamp,open,high,low,close,volume)'. Stocks listed: AAPL, AMZN, MSFT, META, TSLA; the TSLA file is 'TSLA_1min_sample_firstratedata.zip'.

- Source: https://firstratedata.com/free-intraday-data
- Dated: undated page; fetched 2026-09-03
- Notes: TSLA file is named 'sample' -> likely two weeks, not one year. Full TSLA dataset (29-Jun-2010 to 1-Sep-2026, 1/5/30/60-min + daily, split/dividend adjusted and unadjusted, out-of-hours included) is paid: https://firstratedata.com/i/stock/TSLA.

### 34. [low] Kaggle has candidate datasets: 'NASDAQ 5min Historical Data' by sentinelx (updated ~3 months before 2026-09) and 'tesla||Stock Price||1min-1Day||2025' by yug201; also sentinelx 'NASDAQ 1min Historical Data'.

- Source: https://www.kaggle.com/datasets/sentinelx/nasdaq-5min-historical-data
- Dated: listing seen 2026-09-03; dataset pages not machine-readable
- Notes: Ticker coverage (TSLA?), date range, adjustment, provenance and license could not be verified — Kaggle pages render client-side. Treat as unverified.

### 35. [medium] Cboe DataShop Equity & ETF Trades: 'Available from 2010 to present', trade-level with NBBO, 'Download sample' offered; 1-min/n-min interval summaries exist as separate products; pricing not displayed without configuring an order. Free trials mentioned in search apply to options Open-Close data, not equity OHLCV.

- Source: https://datashop.cboe.com/equity-etf-trades
- Dated: undated product page; fetched 2026-09-03
- Notes: Paid; not a free path.

### 36. [low] Nasdaq Data Link: Quandl WIKI is discontinued; 'U.S. Equity Daily History' (USEDH) provides end-of-day data from all US exchanges 'with history back to January 2014' — a premium database; no free intraday equities product found.

- Source: https://data.nasdaq.com/databases/USEDH
- Dated: page would not render; description via search snippet 2026-09-03
- Notes: Price not obtainable. Not a free path for intraday or (likely) daily.

### 37. [high] Alpha Vantage TIME_SERIES_INTRADAY supports 1min/5min/15min/30min/60min with a month parameter ('Any month in the last 20+ years since 2000-01') and 'returns current and 20+ years of historical intraday OHLCV', but is marked 'Tip: This is a premium endpoint.' Free keys get '25 API requests per day'.

- Source: https://www.alphavantage.co/documentation/
- Dated: undated docs; fetched 2026-09-03 (limits from https://www.alphavantage.co/premium/)
- Notes: Not requested but commonly suggested; intraday history is premium ($49.99/mo+), so not a free path.

### 38. [high] Tesla 5-for-1 split: press release 2020-08-11; 'Each stockholder of record on August 21, 2020 will receive a dividend of four' additional shares 'to be distributed after close of trading on August 28, 2020'; 'Trading will begin on a stock split-adjusted basis on August 31, 2020'.

- Source: https://www.globenewswire.com/news-release/2020/08/11/2076760/0/en/Tesla-Announces-a-Five-for-One-Stock-Split.html
- Dated: 2020-08-11
- Notes: Company-issued press release; ir.tesla.com returned 403 to the fetcher.

### 39. [high] Tesla 3-for-1 split (SEC 8-K Exhibit 99.1): press release 2022-08-05; 'Each stockholder of record on August 17, 2022 will receive a dividend of two additional shares of common stock for each then-held share' 'to be distributed after close of trading on August 24, 2022'; 'Trading will begin on a stock split-adjusted basis on August 25, 2022'.

- Source: https://www.sec.gov/Archives/edgar/data/1318605/000156459022028207/tsla-ex991_6.htm
- Dated: 2022-08-05
- Notes: Primary source. Close 2022-08-24 ~$891.29 -> split-adjusted ~$297 on 2022-08-25 (CNBC). Cumulative factor for pre-2020-08-31 prices is 15x.

### 40. [high] NYSE core session is '9:30 a.m. to 4:00 p.m. ET'; late trading '4:00 p.m. to 8:00 p.m. ET'; early closes at '1:00 p.m.' on 2026-07-03, 2026-11-27, 2026-12-24, 2027-07-05, 2027-11-26, 2027-12-24, 2028-07-03, 2028-11-24.

- Source: https://www.nyse.com/markets/hours-calendars
- Dated: undated page listing 2026-2028 calendars; fetched 2026-09-03
- Notes: Regular session = 390 min = 78 five-minute bars; early-close day = 210 min = 42 bars. Nasdaq (TSLA's listing) keeps the same core hours.

### 41. [high] DuckDB reads Parquet directly ('SELECT * FROM 'test.parquet''), writes via 'COPY (SELECT * FROM tbl) TO 'result.parquet' (FORMAT parquet)', supports glob multi-file reads, hive_partitioning, and projection/filter pushdown into the Parquet reader.

- Source: https://duckdb.org/docs/current/data/parquet/overview.html
- Dated: current docs; fetched 2026-09-03
- Notes: Storage recommendation support.

---

## Recommendations

- PRIMARY FREE PATH (confirmed $0): Alpaca Basic plan via a Paper-Only account (sign up with email; no funding, no card). Call GET https://data.alpaca.markets/v2/stocks/bars?symbols=TSLA&timeframe=5Min&start=2021-09-01T00:00:00Z&end=<now minus >=15 min>&limit=10000&feed=sip&adjustment=raw&sort=asc, follow next_page_token until absent. ~98k regular-hours bars (or ~242k including 04:00-20:00 extended-hours bars, which Alpaca includes) = ~10-25 requests, far under the 200 req/min limit. Data exists back to 2016, so you can pull 10 years, not just 5.
- Always set feed=sip explicitly AND set end to at least 15 minutes in the past; otherwise the free plan returns 'subscription does not permit querying recent SIP data' (Alpaca staff, Mar 2024). Do not use feed=iex for history — IEX is ~2.5% of volume and has more missing bars.
- Daily bars: same Alpaca endpoint with timeframe=1Day (start=2016-01-01, feed=sip, adjustment=raw and separately adjustment=all). Free fallbacks for daily only: yfinance (period='max', auto_adjust=False to keep raw + actions=True for splits/dividends), Stooq CSV, Tiingo Starter EOD (50 req/hr, 1000/day, 500 symbols/mo).
- Adjustment strategy: store RAW prices plus a corporate-actions table (TSLA 5:1 effective 2020-08-31, 3:1 effective 2022-08-25). Apply adjustment in the engine (multiply pre-2022-08-25 prices by 1/3 and volume by 3; pre-2020-08-31 by 1/15 cumulative). Cross-check by also fetching adjustment=split from Alpaca and asserting 2022-08-24 adjusted close ~= 2022-08-25 open region (raw 891.29 -> ~297.10). Do not trust adjustment=split blindly — Alpaca has had missing-split bugs for other symbols through Nov 2025.
- Timezone handling: persist Alpaca's UTC RFC-3339 timestamps as tz-aware UTC (or int64 epoch-ns); derive a session_date and ET clock via America/New_York (handles DST: 09:30 ET = 13:30Z in summer, 14:30Z in winter). Timestamp is the bar OPEN. Filter regular-hours bars to 09:30 <= t_ET < 16:00 (and < 13:00 on early-close days). Never compare an ET-naive time against Alpaca's UTC 't'.
- Storage: ~98k-242k rows x 9 columns (~64 B/row raw) is a few MB. Store as a single Parquet file per symbol (or hive-partitioned by year: tsla/tf=5Min/year=2022/part.parquet) written with zstd; query with DuckDB or pandas/pyarrow. Keep raw and adjusted as separate columns or separate files; include columns t_utc, o,h,l,c,v,n,vw, feed, adjustment, ingested_at. A single SQLite table is also fine at this scale.
- BACKUP PATH if Alpaca proves unusable: Databento $125 sign-up credit (expires 6 months, one per team) -> XNAS.ITCH ohlcv-1m for TSLA from 2018-05-01 (Nasdaq primary venue; single-venue volume). Call metadata.get_cost() first; resample 1m -> 5m locally. Not free for a second team/account.
- PAID-BUT-CHEAP fallback: Massive (formerly Polygon.io) Stocks Starter $29/mo gives 5 years of minute aggregates (adjusted=true by default, 50k rows/request). The free Basic tier only reaches 2 years.
- Rule out for 5-year intraday: yfinance (5m: 60 days; 1m: ~8 days; 1h: 730 days), Finnhub (candles are premium-only), Stooq (5-min ~1 month), Tiingo IEX (last 2000 ticks), Twelve Data (1min only from 2020-02-10; 5min depth unverified, possibly 2020/2022+), Alpha Vantage (intraday is a premium endpoint; 25 req/day), FirstRateData (two-week sample), Cboe DataShop and Nasdaq Data Link (paid).
- Validation step for the PRD: on day one run one Alpaca 5Min request for 2021-09-01..2021-09-02 with feed=sip on the paper key to empirically confirm SIP history is returned (the paper-trading doc page says 'IEX market data' only, contradicting the FAQ and staff statements).

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Alpaca 'end' defaults to now -> free plan error 'subscription does not permit querying recent SIP data'; always pass end <= now-15min.
- Alpaca default feed is not guaranteed ('may not be what you expect') — pass feed=sip explicitly.
- Alpaca historical bars include pre-market (04:00 ET) and after-hours (to 20:00 ET) bars; filter to regular session or the 78-bars/day assumption breaks (192 bars/day with extended hours).
- Early-close days (1:00 pm ET) yield 42 five-minute bars, not 78; NYSE lists 2026-07-03, 2026-11-27, 2026-12-24 etc.
- DST: 09:30 ET maps to 13:30Z (EDT) or 14:30Z (EST); a fixed UTC offset will misalign bars twice a year.
- Bar timestamp = bar OPEN in UTC (staff-confirmed; older API docs wrongly said close).
- Daily bar open/close may not equal the 09:30 5-min bar open or the 15:55 bar close — different aggregation rules per Alpaca staff.
- Missing 5-min bars are possible when no trades print (rare for TSLA on SIP; common on IEX-only) — do not assume a dense grid; reindex and mark gaps.
- TSLA 3:1 split boundary (2022-08-25) sits inside any 5-year window ending 2026; the 5:1 split (2020-08-31) is inside a 10-year daily history. Raw volume must be multiplied by the split factor when adjusting.
- Alpaca adjustment=split has had missing corporate-action records for some symbols (forum thread through 2025-11-25); overnight SIP bars were seen unadjusted — verify TSLA around 2022-08-24/25.
- Alpaca 2016 data has acknowledged gaps ('a few missing data points towards the beginning').
- Alpaca pagination is sorted by symbol then time — single-symbol requests avoid interleaving; limit max 10,000.
- Alpaca websocket (30 symbols) and 200 req/min limits are irrelevant for a one-off backfill but matter if the engine live-updates.
- Paper-Only account entitlement text says 'IEX market data' only — potential conflict with SIP history access; verify empirically.
- yfinance auto_adjust=True (default) rewrites OHLC for splits AND dividends; set auto_adjust=False to get raw and reconcile with Alpaca raw. Yahoo ToS: personal use only.
- Polygon.io -> Massive rebrand (2025-10-30): api.polygon.io still works but new SDKs point to api.massive.com; docs/pricing URLs redirect.
- Databento credits expire 6 months after signup and are one-per-team; XNAS.ITCH is Nasdaq-only volume (TSLA primary venue but not consolidated).
- Twelve Data outputsize max 5000 rows/request and 8 credits/min -> ~20 requests for 98k rows, but intraday depth for TSLA 5min is unverified (1min starts 2020-02-10).
- Kaggle intraday datasets have unverified provenance/licensing and unknown adjustment status; do not build the PRD on them.

---

## Unresolved

- Databento per-GB unit price for ohlcv-1m on XNAS.ITCH (pricing/catalog pages would not render); whether $125 covers 8 years of TSLA 1-min (very likely, but unverified — check metadata.get_cost()).
- Whether an Alpaca Paper-Only account (never onboarded to live brokerage) receives SIP historical bars older than 15 minutes exactly like a Basic-plan live account; FAQ + staff say yes, paper-trading doc page says 'IEX market data' only.
- Exact alignment of Alpaca 5Min bars to clock boundaries (09:30, 09:35 ...) — staff did not confirm; assume clock-aligned and verify.
- Whether Alpaca's historical 5Min bars for the 2016-2017 period are complete for TSLA (support article notes early gaps).
- Twelve Data actual 5min history depth for TSLA (support says 'multiple years'; marketing page says 'from 2022 onward'; 1min from 2020-02-10).
- Which FirstRateData datasets get the full '1 year of free intraday data' vs two-week samples (TSLA file is named 'sample').
- Kaggle sentinelx 'NASDAQ 5min Historical Data' ticker list, date range, adjustment, license.
- Nasdaq Data Link USEDH subscription price and whether any free daily US equity dataset remains post-WIKI.
- Cboe DataShop per-file pricing for equity trades/interval products (requires configuring an order).
- Tiingo's own documented limit for /iex/{ticker}/prices history depth (only the R-client docs state the 2000-tick limit) and whether Starter has any IEX intraday access at all.
- Whether Alpaca's 'Extended Hours' bars can be excluded server-side for historical requests (no parameter seen; assume client-side filtering).
