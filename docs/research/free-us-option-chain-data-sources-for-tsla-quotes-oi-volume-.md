# Free US option-chain data sources for TSLA (quotes, OI, volume, IV, greeks) and computing GEX / options-flow tables at 1-2 minute cadence at zero cost

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 35 findings, 12 recommendations, 18 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] CBOE delayed-quotes JSON at https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json needs no key, no auth and no special headers. Top-level keys: timestamp, data, symbol. data carries underlying fields (symbol, security_type, exchange_id, current_price, price_change, price_change_percent, bid, ask, bid_size, ask_size, open, high, low, close, prev_day_close, volume, iv30, iv30_change, iv30

_change_percent, seqno, last_trade_time, tick) plus data.options[].

- Source: https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json
- Dated: accessed 2026-09-03 (file timestamp 2026-09-03 03:57:51)
- Notes: Verified with a direct curl; body was 2,186,259 bytes.

### 2. [high] Each CBOE data.options[] entry has exactly these keys: option, bid, bid_size, ask, ask_size, iv, open_interest, volume, delta, gamma, vega, theta, rho, theo, change, open, high, low, tick, last_trade_price, last_trade_time, percent_change, prev_day_close. Example: {"option":"TSLA260902C00160000","bid":193.9,"ask":198.05,"iv":0.0,"open_interest":3.0,"volume":19.0,"delta":1.0,"gamma":0.0,...,"theo":

196.9349,"last_trade_time":"2026-09-02T12:47:59"}. Greeks are per-share (gamma ~0.01 ATM); deep-ITM rows carry iv=0 and gamma=0.

- Source: https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json
- Dated: accessed 2026-09-03
- Notes: OCC-style symbol: ROOT + YYMMDD + C/P + strike*1000 zero-padded to 8 digits.

### 3. [high] The CBOE TSLA file contained the full listed chain: 4,902 contracts across 22 expirations (260902, 260904, 260909, 260911, 260914, 260916, 260918, 260925, 261002, 261009, 261016, 261120, 261218, 270115, 270219, 270319, 270617, 270917, 271217, 280121, 280616, 281215). Summed volume 2,895,366 and summed OI 5,933,040 at that snapshot.

- Source: https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json
- Dated: accessed 2026-09-03
- Notes: One request = whole chain; no pagination.

### 4. [medium] CBOE JSON HTTP response headers include Last-Modified (Thu, 03 Sep 2026 03:57:53 GMT), ETag, and cache-control: max-age=0, s-maxage=5; served via CloudFront behind Cloudflare (sets a __cf_bm cookie). The in-body `timestamp` (2026-09-03 03:57:51) matched Last-Modified in GMT, i.e. `timestamp` is UTC with no zone suffix, whereas `last_trade_time` values (e.g. 2026-09-02T15:59:59 for the 16:00 ET clo

se) are US-Eastern with no zone suffix.

- Source: https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json
- Dated: accessed 2026-09-03
- Notes: Timezone inference is from one after-hours observation; confirm during RTH. ETag/Last-Modified enable cheap conditional GETs.

### 5. [high] At 03:57 UTC on 2026-09-03 the CBOE file still contained the already-expired 2026-09-02 (260902) expiry with volume and OI populated, and the file was regenerated after hours (iv30 changed 41.414 -> 41.368 between two fetches minutes apart with no new trades). A changed timestamp therefore does not imply new market activity.

- Source: https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json
- Dated: accessed 2026-09-03
- Notes: Filter expiration >= today's date and use volume deltas / last_trade_time to detect real activity.

### 6. [high] The sibling endpoint https://cdn.cboe.com/api/global/delayed_quotes/quotes/TSLA.json returns underlying-only data (current_price, bid/ask, OHLC, volume, iv30, last_trade_time) with no options array.

- Source: https://cdn.cboe.com/api/global/delayed_quotes/quotes/TSLA.json
- Dated: accessed 2026-09-03

### 7. [high] Cboe's delayed-quotes web pages carry this notice: "IT IS STRICTLY PROHIBITED TO DOWNLOAD DELAYED QUOTE TABLE DATA FROM THIS WEB SITE BY USING AUTO-EXTRACTION PROGRAMS/QUERIES AND/OR SOFTWARE. CBOE WILL BLOCK IP ADDRESSES OF ALL PARTIES WHO ATTEMPT TO DO SO. THIS DATA IS PROPERTY OF CBOE LIVEVOL OR ITS DATA PROVIDERS. DOWNLOADING THIS DATA IN ANY OTHER WAY THAN BY MANUAL TICKER SYMBOL ENTRY IS STR

ICTLY PROHIBITED."

- Source: https://www.cboe.com/delayed_quotes/tsla/quote_table
- Dated: accessed 2026-09-03 (page footer ©2025)
- Notes: Notice is on the HTML quote-table page; whether it legally covers the cdn.cboe.com JSON the page itself loads is ambiguous. Treat automated polling as ToS-risky; Cboe's licensed alternative is the paid All Access API (datashop.cboe.com/cboe-all-access-api).

### 8. [medium] The exact delay of the CBOE 'delayed_quotes' feed is not stated in the JSON or on the page; the only wording found is 'Delayed Quotes'. The industry-standard OPRA delayed tier is 15 minutes (Yahoo lists 'US Options (OPRA): 15 min'; Tradier: 'industry standard 15-minutes').

- Source: https://help.yahoo.com/kb/finance-for-web/SLN2310.html
- Dated: accessed 2026-09-03
- Notes: Assume >= 15 min for CBOE; verify by comparing option last_trade_time to file timestamp during RTH.

### 9. [high] OpenBB's default (free) options-chain provider is Cboe and it fetches https://cdn.cboe.com/api/global/delayed_quotes/options/{symbol}.json (with an underscore-prefixed variant for indexes), mapping iv->implied_volatility, theo->theoretical_price, and computing dte = (expiration - now).days + 1; option symbols parsed with regex ^(?P<Ticker>\D*)(?P<expiration>\d*)(?P<option_type>\D*)(?P<strike>\d*).

- Source: https://raw.githubusercontent.com/OpenBB-finance/OpenBB/develop/openbb_platform/providers/cboe/openbb_cboe/models/options_chains.py
- Dated: accessed 2026-09-03
- Notes: Useful as a reference parser; OpenBB is Apache-licensed.

### 10. [medium] CBOE quote-table CSV: the quote_table page offers a manual download (older URL http://www.cboe.com/delayedquote/quote-table-download used by jensolson/SPX-Gamma-Exposure produced a .dat/CSV). Columns used by community scripts include ExpirationDate, StrikePrice, CallGamma, CallOpenInt, PutGamma, PutOpenInt. Automated retrieval is what the Cboe notice prohibits; VandersonTorres/gamma-exposure-indic

ator automates it with Playwright anyway (Apache-2.0).

- Source: https://github.com/jensolson/SPX-Gamma-Exposure
- Dated: accessed 2026-09-03
- Notes: See also https://gist.github.com/dstadelman/5269a28366040b9223e76a7b6b3bf5fd and https://github.com/VandersonTorres/gamma-exposure-indicator

### 11. [high] yfinance 1.7.0 (released 2026-08-26): Ticker.option_chain(date=None, tz=None) returns a namedtuple (calls, puts, underlying). DataFrame columns: contractSymbol, lastTradeDate, strike, lastPrice, bid, ask, change, percentChange, volume, openInterest, impliedVolatility, inTheMoney, contractSize, currency. Data comes from {base}/v7/finance/options/{ticker}?date=<unix>; expirations from optionChain.re

sult[0].expirationDates. No greeks are returned.

- Source: https://raw.githubusercontent.com/ranaroussi/yfinance/main/yfinance/ticker.py
- Dated: accessed 2026-09-03; version from https://pypi.org/project/yfinance/
- Notes: One HTTP call per expiration; ~22 calls for the full TSLA chain.

### 12. [high] Yahoo Finance US options (OPRA) quotes are delayed 15 minutes per Yahoo's exchange-delay table.

- Source: https://help.yahoo.com/kb/finance-for-web/SLN2310.html
- Dated: accessed 2026-09-03

### 13. [high] yfinance README: "yfinance is not affiliated, endorsed, or vetted by Yahoo, Inc. ... intended for research and educational purposes" and "the Yahoo! finance API is intended for personal use only". Yahoo aggressively rate-limits: YFRateLimitError / HTTP 429 'Too Many Requests' issues persist across versions (#2128, #2411, #2480, #2518); mitigation is lower frequency, delays, and caching.

- Source: https://github.com/ranaroussi/yfinance/issues/2480
- Dated: accessed 2026-09-03
- Notes: README: https://raw.githubusercontent.com/ranaroussi/yfinance/main/README.md

### 14. [high] Nasdaq's undocumented JSON API https://api.nasdaq.com/api/quote/TSLA/option-chain?assetclass=stocks&limit=5000&fromdate=all&todate=undefined&excode=oprac&callput=callput&money=all&type=all returned the full chain in one call: totalRecord 2352 rows = 2331 strike rows + 21 expiry-group header rows. Row fields: expirygroup, expiryDate, c_Last, c_Change, c_Bid, c_Ask, c_Volume, c_Openinterest, c_colou

r, strike, p_Last, p_Change, p_Bid, p_Ask, p_Volume, p_Openinterest, p_colour, drillDownURL. All values are strings; missing = "--". data.lastTrade = "LAST TRADE: $357.01 (AS OF SEP 2, 2026)". No IV or greeks in this endpoint.

- Source: https://api.nasdaq.com/api/quote/TSLA/option-chain?assetclass=stocks&limit=5000&fromdate=all&todate=undefined&excode=oprac&callput=callput&money=all&type=all
- Dated: accessed 2026-09-03
- Notes: Requires browser-like headers (User-Agent, Accept: application/json, Origin/Referer https://www.nasdaq.com); a bare curl failed (HTTP/2 INTERNAL_ERROR, Akamai). fromdate=YYYY-MM-DD&todate=YYYY-MM-DD filters one expiry (136 rows for 2026-09-04). filterlist exposes excode per exchange (oprac composite, cbo, ise, ...), callput, money, type (week/stad/quart).

### 15. [medium] Nasdaq greeks endpoint https://api.nasdaq.com/api/quote/TSLA/option-chain/greeks?assetclass=stocks&date=YYYY-MM-DD returns per-contract cDelta,cGamma,cRho,cTheta,cVega,cIV,strike,pDelta,...,pIV,url for ONE expiration selected by `date=` (fromdate/todate are ignored; default = nearest, even if expired). Quirks observed after hours: IV columns were 0.0 for every row; each row is a single contract (t

ype only inferable from the url suffix ...c00355000 / ...p00355000) while values populate the c* columns regardless of type.

- Source: https://api.nasdaq.com/api/quote/TSLA/option-chain/greeks?assetclass=stocks&date=2026-09-18
- Dated: accessed 2026-09-03
- Notes: Greeks present for live expiries (e.g. 355C gamma 0.01296, delta 0.55096 for 2026-09-18) but IV=0 makes it unusable for recomputation; verify behaviour during RTH.

### 16. [medium] Cross-source mismatch observed after the 2026-09-02 close: CBOE summed TSLA option volume 2,895,366 vs Nasdaq 952,165; summed OI 5,933,040 vs 5,692,068. Volume from the Nasdaq endpoint appears incomplete or differently scoped; OI is roughly consistent.

- Source: https://api.nasdaq.com/api/quote/TSLA/option-chain?assetclass=stocks&limit=5000&fromdate=all&todate=undefined&excode=oprac&callput=callput&money=all&type=all
- Dated: accessed 2026-09-03
- Notes: Do not mix sources inside one snapshot; use one primary and treat others as sanity checks with tolerance.

### 17. [medium] Barchart Unusual Options Activity (US) screening rule: option volume > 500, open interest > 100, last price > 0.10, and Vol/OI >= 1.25. Premier members can pick report dates (history back to 05/14/2020) and download CSV; non-members see the current-day list only.

- Source: https://www.barchart.com/options/unusual-activity
- Dated: accessed 2026-09-03 (search snippet of page text)
- Notes: Page is client-rendered and bot-protected: curl received an HTTP 202 challenge page (1,993 bytes), so it is not scrapable with plain HTTP.

### 18. [medium] Barchart's free per-ticker GEX page states: gamma exposure levels are "calculated on 4 nearby expirations, based on a 1% move of the underlying security using gamma and open interest" and are "calculated and updated throughout the day".

- Source: https://www.barchart.com/stocks/quotes/TSLA/gamma-exposure
- Dated: accessed 2026-09-03 (search snippet)
- Notes: Useful only as a visual cross-check; no API, JS-rendered.

### 19. [medium] OptionCharts (optioncharts.io) shows TSLA GEX by strike/expiration for free with ads; its GEX is defined as the estimated dollar amount market makers must hedge per 1% spot move; 'Intraday' mode uses the latest available (delayed) data. Paid upgrade unlocks all charts, real-time options data, data downloads, full-screen, ad-free. No public API.

- Source: https://optioncharts.io/options/TSLA/gamma-exposure
- Dated: accessed 2026-09-03
- Notes: Pricing page is client-rendered; prices not captured.

### 20. [medium] MarketChameleon free registered accounts get "Market Data Delayed 15 Minutes"; option-trade viewing for basic users is limited to trades of quantity >= 200 for the current date only; premium ($99/mo) lifts this to >= 50 contracts with 10-day history and downloads.

- Source: https://marketchameleon.com/Subscription/Registered
- Dated: accessed 2026-09-03
- Notes: Web only; no free API.

### 21. [high] Tradier sandbox base URL https://sandbox.tradier.com/v1/ (production https://api.tradier.com/v1/, streaming https://stream.tradier.com/v1/). You must "sign up for a Tradier Brokerage account and create a paper trading access token". FAQ: "We delay our market data the industry standard 15-minutes for all sandbox data." Rate limits: sandbox 60 req/min (standard, market data, trading); production 120

/120/60.

- Source: https://docs.tradier.com/docs/endpoints
- Dated: accessed 2026-09-03
- Notes: FAQ: https://docs.tradier.com/docs/faq ; rate limits: https://docs.tradier.com/docs/rate-limiting

### 22. [high] Tradier GET /v1/markets/options/chains?symbol=TSLA&expiration=YYYY-MM-DD&greeks=true returns bid, ask, last, open/high/low/close, volume, average_volume, open_interest and greeks {delta, gamma, theta, vega, rho, phi, bid_iv, mid_iv, ask_iv, smv_vol, updated_at} "courtesy of ORATS". The Market Data page lists Greeks availability as "Hourly" for the Brokerage (production) API and "Not Available" for

 Sandbox.

- Source: https://docs.tradier.com/docs/market-data
- Dated: accessed 2026-09-03
- Notes: Sandbox is therefore fine for delayed OI/volume/quotes but cannot supply greeks; production greeks refresh only hourly. Endpoint doc: https://docs.tradier.com/reference/brokerage-api-markets-get-options-chains

### 23. [high] Alpaca Basic (free) plan options data: "Real-time market coverage: Indicative Pricing Feed", "Historical data limitation*: latest 15 minutes", "Historical API calls: 200 / min". Algo Trader Plus ($99/month): OPRA feed, no historical restriction, 10,000 calls/min.

- Source: https://docs.alpaca.markets/docs/about-market-data-api
- Dated: accessed 2026-09-03

### 24. [high] Alpaca defines the indicative feed as: "Indicative Pricing Feed is a free derivative of the original OPRA feed: the quotes are not actual OPRA quotes, they're just indicative derivatives." and "The trades are also derivatives and they're delayed by 15 minutes." Staff (forum, 2024-07-04): values are "calculated and rather 'close' or 'indicative' of the actual OPRA data", intended for debugging rath

er than strategy validation.

- Source: https://docs.alpaca.markets/docs/historical-option-data
- Dated: accessed 2026-09-03
- Notes: Forum: https://forum.alpaca.markets/t/what-is-the-indicative-pricing-feed-for-options/14595

### 25. [high] Alpaca GET https://data.alpaca.markets/v1beta1/options/snapshots?symbols=<up to 100 contract symbols>&feed=indicative|opra&limit=<1-1000>&updated_since=&page_token= returns per contract latestQuote, latestTrade, impliedVolatility ("calculated using the Black-Scholes model") and greeks (delta, gamma, theta, vega, rho). feed defaults to opra with a subscription, otherwise indicative, where "trades a

re delayed and quotes are modified".

- Source: https://docs.alpaca.markets/reference/optionsnapshots
- Dated: accessed 2026-09-03
- Notes: Needs a free API key (paper account). Whether greeks/IV are populated on the indicative feed was not verified.

### 26. [high] Polygon.io is now Massive.com (rename effective 2025-10-30; APIs unchanged). Options plans: Basic $0 = "5 API Calls / Minute", "2 Years Historical Data", "End of Day Data", no real-time greeks; Starter $29/mo = unlimited calls, 15-minute delayed, real-time greeks and IV; Developer $79/mo adds trades; Advanced $199/mo = real-time. The option-chain snapshot endpoint GET /v3/snapshot/options/{underly

ingAsset} (greeks, implied_volatility, open_interest, day.volume, last_quote, last_trade; max 250 per page) is listed as "Options Basic: Not included".

- Source: https://massive.com/pricing?product=options
- Dated: accessed 2026-09-03
- Notes: Snapshot doc: https://massive.com/docs/rest/options/snapshots/option-chain-snapshot ; rename: https://massive.com/blog/polygon-is-now-massive . Free tier is unusable for intraday; fine for EOD baselines.

### 27. [medium] Finnhub free tier is 60 API calls/min. Endpoint GET https://finnhub.io/api/v1/stock/option-chain?symbol=TSLA&token=... exists (finnhub-python: client.option_chain(symbol=...)). GitHub issue #545 (opened 2025-04-09, still open, no staff reply) reports NVDA option asks off by >80% vs live ("This discrepancy is not a delay — it's incorrect by >80%"), while "Greeks and contract metadata appear accurat

e".

- Source: https://github.com/finnhubio/Finnhub-API/issues/545
- Dated: accessed 2026-09-03
- Notes: Whether option-chain is on the free plan could not be confirmed (docs and pricing pages are client-rendered). Treat as unreliable for quotes.

### 28. [high] Unusual Whales is paid: Retail Basic $50/mo, Retail Pro $75/mo, Retail Max $120/mo (Labor Day 20% promo shown); API Basic $150/mo (80,000 req/day, 2-yr lookback), API Advanced $375/mo (unlimited), API trial $50/week with a free one-week trial. Free account = limited data, 15-min delayed.

- Source: https://unusualwhales.com/pricing?product=api
- Dated: accessed 2026-09-03
- Notes: Note only; not a zero-cost source. Dashboard pricing: https://unusualwhales.com/pricing

### 29. [high] Standard GEX formula (Perfiliev): GEX = Option Gamma x Contract Size (100) x Open Interest x Spot^2 x 0.01, giving dollars of dealer delta-hedging per 1% spot move. Convention: calls positive, puts multiplied by -1 (dealers assumed long calls / short puts), which the author calls "crude" and notes is debatable for single stocks. Black-Scholes gamma used: gamma = exp(-qT) * N'(d1) / (S * vol * sqrt

(T)).

- Source: https://perfiliev.com/blog/how-to-calculate-gamma-exposure-and-zero-gamma-level/
- Dated: accessed 2026-09-03
- Notes: Derivation: one S factor converts 1% into points (0.01*S), gamma x that = delta change in shares, second S converts shares to dollars.

### 30. [high] Zero-gamma / gamma-flip method (Perfiliev): recompute Black-Scholes unit gamma for every contract at each of ~60 hypothetical spot levels, multiply by OI (calls +, puts -) and sum to get a gamma profile; the flip is the spot where the profile crosses zero, via linear interpolation zeroGamma = posStrike - ((posStrike - negStrike) * posGamma/(posGamma-negGamma)). Time to expiry = business days / 262

, with 0DTE floored at 1/262.

- Source: https://perfiliev.com/blog/how-to-calculate-gamma-exposure-and-zero-gamma-level/
- Dated: accessed 2026-09-03
- Notes: jensolson/SPX-Gamma-Exposure implements the same with np.interp(x=0, xp=gex_series, fp=spot_levels) and a BDTE>=1 filter: https://github.com/jensolson/SPX-Gamma-Exposure/blob/master/GEX.py

### 31. [high] SpotGamma: GEX "estimates the aggregate gamma of modeled dealer option positions across the strikes and expirations included by a provider"; "A call-positive/put-negative public-data formula is a simplifying inventory convention—not a rule of option mathematics and not a direct observation of every dealer book." Positive gamma regime -> dealers sell rallies/buy dips (dampening); negative -> buy ra

llies/sell dips (amplifying). 'Zero Gamma' = modeled spot where aggregate GEX crosses zero; SpotGamma's 'Volatility Trigger' is proprietary and not a plain zero crossover.

- Source: https://spotgamma.com/gamma-exposure-gex/
- Dated: accessed 2026-09-03

### 32. [medium] FlashAlpha worked example (SPY 2024-06-05, spot 530.10, 530 strike 0DTE): Call GEX = 0.12584 x 16,525 x 281,006 = +$584.3M per 1%; Put GEX = 0.11959 x 11,636 x 281,006 = -$391.0M; net +$193.3M (281,006 = 100 x 530.10^2 x 0.01). Data notes: "Open interest updates once a day, before the open. Intraday GEX changes come from gamma and spot, not OI."; "OI is T-1" (OCC end-of-day); "0DTE greeks are unst

able".

- Source: https://flashalpha.com/articles/how-to-calculate-gamma-exposure-gex-formula-worked-example
- Dated: accessed 2026-09-03
- Notes: Secondary source; arithmetic checks out. FlashAlpha also has a free single-expiry GEX tool (5 requests/day) at https://flashalpha.com/tools/gamma-exposure covering TSLA.

### 33. [high] Open-source GEX implementations on CBOE data: Matteo-Ferrara/gex-tracker ("Call gamma = spot price * gamma * open interest * contract size * spot price * 0.01", "Put gamma = - spot price * gamma * ..."; deps pandas/requests/matplotlib; plots by strike, by expiration, surface); dstadelman gist (CallGEX = CallGamma*CallOpenInt; PutGEX = PutGamma*PutOpenInt*-1; TotalGamma = CallGEX + PutGEX; finds th

e 'gex balance' strike from CBOE quote-table CSV); phammings/SPX500-Gamma-Exposure-Calculator; VandersonTorres/gamma-exposure-indicator (Apache-2.0, Playwright CSV automation, flip gamma, call/put walls, TradingView Pine output).

- Source: https://github.com/Matteo-Ferrara/gex-tracker
- Dated: accessed 2026-09-03
- Notes: Others: https://gist.github.com/dstadelman/5269a28366040b9223e76a7b6b3bf5fd , https://github.com/phammings/SPX500-Gamma-Exposure-Calculator , https://github.com/VandersonTorres/gamma-exposure-indicator ; OpenBB discussion with delta-neutral/gamma-neutral/gamma-max solvers on the same JSON: https://github.com/OpenBB-finance/OpenBB/discussions/2741

### 34. [high] US equity options have a contract multiplier of 100 shares (Cboe equity options product specification: unit of trade "Generally, 100 shares"), so contract notional/premium = price x 100 per contract.

- Source: https://www.cboe.com/exchange-traded-stock/equity-options-spec/
- Dated: accessed 2026-09-03
- Notes: Adjusted (non-standard) series after corporate actions can differ; the OCC symbol root changes (e.g. TSLA1).

### 35. [medium] Cboe publishes free daily market-statistics put/call ratios and call/put volume by product class (Total, Index, Equity, ETP, VIX) at cboe.com/us/options/market_statistics/daily/ — useful as an end-of-day sanity check for a flow table's aggregate P/C ratio; no CSV links were visible and intraday timing is not stated.

- Source: https://www.cboe.com/us/options/market_statistics/daily/
- Dated: accessed 2026-09-03

---

## Recommendations

- Primary intraday feed: poll https://cdn.cboe.com/api/global/delayed_quotes/options/TSLA.json once every 60-120 s using conditional GET (If-None-Match with the ETag / If-Modified-Since); only parse when the body's `timestamp` advances. One request returns the whole ~4,900-contract chain with iv, delta, gamma, vega, theta, rho, theo, bid/ask, volume, open_interest and the underlying's current_price, so no extra calls are needed. Keep a single ticker, low cadence, a descriptive User-Agent, and an on/off switch, because Cboe's page notice prohibits auto-extraction and threatens IP blocks; document this ToS risk in the PRD.
- Fallback #1 for OI/volume/quotes (no greeks): api.nasdaq.com option-chain endpoint with browser-like headers (User-Agent, Accept: application/json, Origin/Referer nasdaq.com). Parse strings ('--' -> null), skip rows where strike is null (expiry-group headers), infer contract type/expiry from drillDownURL. Do NOT rely on its greeks endpoint (IV came back 0.0 and columns are mis-typed); instead recompute Black-Scholes gamma yourself from a mid-IV solved from bid/ask.
- Fallback #2: yfinance 1.7.0 Ticker.option_chain(exp) for openInterest, volume, impliedVolatility (no greeks). Cache the expirations list, fetch only the 3-6 nearest expiries per cycle (~1 HTTP call each), back off on YFRateLimitError, and never exceed a few calls per minute. Compute gamma with Black-Scholes from impliedVolatility.
- Optional cross-check with a free API key: Alpaca /v1beta1/options/snapshots on the free 'indicative' feed (200 req/min, 100 symbols per call -> ~50 calls for the full chain, so restrict to near-the-money strikes of near expiries). Treat its quotes as approximate ('indicative derivatives', trades delayed 15 min). Use only to sanity-check CBOE greeks/IV, never as the trade-decision feed.
- Do not plan on Tradier sandbox for greeks (Market Data page: greeks 'Not Available' in Sandbox; hourly in production). Do not plan on Massive/Polygon free tier for intraday (EOD only, snapshot endpoint 'Not included' on Basic; 5 calls/min). Use them, if at all, only for nightly OI baselines and backtests. Skip Finnhub for quotes (open >80% pricing-discrepancy issue, tier unconfirmed). Unusual Whales, MarketChameleon premium, OptionCharts premium, Barchart Premier are paid and out of scope.
- Implement one Black-Scholes gamma function (gamma = exp(-qT) N'(d1) / (S sigma sqrt(T)), T = business days / 262, floor T at 1/262 for 0DTE, r ~ 3-5%, q = 0 for TSLA) so every source can be normalized to the same per-share gamma; prefer the feed's gamma when present and non-zero, else recompute from IV, else drop the row.
- GEX per contract = gamma_per_share x OI x 100 x spot^2 x 0.01, sign +1 for calls and -1 for puts (Perfiliev/SpotGamma convention). Net GEX per strike = sum over both types and all expiries at that strike; per expiry = sum over strikes; total = sum of all. Also store call_gex and put_gex separately and an 'absolute' variant (|gamma| x OI) so the PRD can expose call wall (max call GEX strike) and put wall (min put GEX strike). Report in $ millions per 1% move and label the dealer-positioning assumption explicitly, since for a single stock like TSLA it is a modelling convention rather than an observation.
- Gamma flip: build a gamma profile by recomputing BS gamma at 41-61 spot levels spanning +/-10-15% around the delayed current_price, multiply by OI with signs, sum, and find the zero crossing with linear interpolation (np.interp or the Perfiliev formula). Recompute the profile at most every poll; recompute OI-weighted structure only when OI changes (once per day pre-open).
- Flow table per poll interval: for each contract store volume_cum from the feed and compute d_volume = max(volume_cum_now - volume_cum_prev, 0); premium_interval = d_volume x mid_price_now x 100 (approximation: cumulative volume x one price is NOT true premium traded); premium_day ~ volume_cum x VWAP proxy (use last_trade_price or mid). Aggregate call_volume, put_volume, put_call_volume_ratio, call_premium, put_premium, and top-N contracts by premium and by Vol/OI. Flag 'unusual' with Barchart's public rule: volume > 500 AND OI > 100 AND last > 0.10 AND volume/OI >= 1.25. Mark side classification (bought at ask / sold at bid) as unavailable with delayed aggregate data.
- Timestamps: convert everything to UTC on ingest. Treat CBOE `timestamp` as UTC and `last_trade_time` as America/New_York (verify during RTH), Nasdaq lastTrade as a display string. Store ts_source (feed timestamp), ts_ingest (wall clock), and data_age = ts_ingest - ts_source; reject a snapshot for decisions when data_age exceeds a threshold (e.g. 20 min during RTH) or when ts_source has not advanced for N polls.
- Look-ahead hygiene for paper trading and replay: never mix sources within one snapshot; persist every raw snapshot (gzip; ~2.2 MB per CBOE pull -> ~0.8 GB/day uncompressed at 1/min) so replays only use snapshots with ts_source <= decision_time - assumed_delay (>= 15 min). OI is T-1 (posted pre-open): a backtest must use the OI that was visible at decision time, not the end-of-day value. Filter expirations < today, and drop rows with iv == 0 or gamma == 0 (deep ITM / stale) before computing GEX.
- Sanity checks each poll: sum of OI within +/-10% of yesterday's baseline, number of contracts stable, spot within 5% of previous, per-strike gamma non-negative, and, once per day, compare CBOE vs Nasdaq summed OI (observed within ~4%) while ignoring volume mismatches (observed 3x apart). Emit a health status the bot must read before acting.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Expired contracts remain in the CBOE file (and Nasdaq default greeks view) after expiration until the next-day roll; filter by expiration >= today in America/New_York.
- CBOE file is regenerated after hours with recomputed iv30/theo values, so an advancing `timestamp` does not mean new trades; detect real activity via volume deltas and last_trade_time.
- Mixed time zones: CBOE `timestamp` appears to be UTC while `last_trade_time` is US-Eastern, both without zone suffixes; Nasdaq lastTrade is a free-text string ('AS OF SEP 2, 2026' after hours).
- Deep-ITM / illiquid contracts carry iv=0, gamma=0 (CBOE) or IV=0.0 for every row (Nasdaq greeks after hours); recomputing gamma from zero IV divides by zero.
- Nasdaq values are strings with '--' for missing and include expiry-group header rows with null strike; Nasdaq greeks rows are single contracts whose type is only encoded in the url suffix and whose values sit in the c* columns.
- Bot protection: api.nasdaq.com rejects bare clients (HTTP/2 INTERNAL_ERROR) without browser headers; Barchart returns an HTTP 202 challenge page; Yahoo returns 429 / YFRateLimitError after bursts; Cboe threatens IP blocks for auto-extraction. The bot needs per-source circuit breakers and fallbacks.
- Undocumented endpoints (CBOE cdn JSON, Nasdaq API, Yahoo v7) can change schema or disappear without notice; validate schema on every parse and alert on key drift.
- Stale feed during outages: ETag/Last-Modified unchanged for many polls during RTH must trigger a 'stale' state rather than repeated identical GEX outputs.
- OI is updated once daily pre-open (T-1); intraday OI is constant, so intraday GEX moves only via gamma and spot; on the morning update GEX can jump discontinuously.
- 0DTE / near-expiry gamma explodes as T -> 0 near the strike; floor T (1/262 business-year) and consider excluding contracts within the last ~30 minutes of their life from flip calculations.
- Volume deltas can be negative if a source restates cumulative volume; clamp to zero and log.
- Cross-source disagreement: observed CBOE vs Nasdaq summed volume 2.90M vs 0.95M on the same day; never mix sources within one snapshot.
- Non-standard OCC roots after corporate actions (e.g. TSLA1) and fractional strikes (322.5 -> 00322500) must be handled by the symbol parser; deliverable multiplier may differ from 100 for adjusted series.
- Market holidays, early closes (13:00 ET) and pre-market: feeds may not update, OI may not yet be posted, and delayed data at the open reflects the previous close for the first 15 minutes.
- Spot mismatch: CBOE current_price is delayed; using a real-time spot from another source with delayed option greeks shifts the computed flip level.
- Sign-convention ambiguity for single stocks: call OI dominated by covered-call sellers or put OI by hedgers can invert the dealer-positioning assumption; label GEX as model output, not truth.
- Storage growth: ~2.2 MB per CBOE pull; at 1-minute cadence that is ~0.8 GB/day raw, so compress or store per-contract diffs.
- Yahoo/yfinance requires ~1 call per expiration (22 for TSLA) and cookie/crumb handshakes; a full-chain refresh every minute will be rate-limited.

---

## Unresolved

- Exact delay and intraday refresh cadence of the CBOE cdn JSON (page says only 'Delayed Quotes'; no refresh interval documented). Confirm by polling ETag/Last-Modified and comparing max(last_trade_time) to `timestamp` every 30 s during one full RTH session.
- Whether Cboe's 'auto-extraction prohibited' notice on the HTML quote-table page legally applies to the cdn.cboe.com JSON that page loads. Confirm by reading Cboe website terms (cboe.com/terms) or emailing Cboe data licensing; if it does, the free path is manual CSV download or a paid All Access API licence.
- Nasdaq.com terms of use regarding automated access and any rate limits for api.nasdaq.com (terms page fetch timed out twice). Confirm by reading https://www.nasdaq.com/terms-of-use and by measuring the request rate at which Akamai starts returning challenges.
- Whether Finnhub's /stock/option-chain is included in the free plan (docs and pricing pages are client-rendered). Confirm by calling the endpoint with a free token and checking for a 403 'premium' response.
- Whether Alpaca's free indicative feed populates impliedVolatility and greeks in /v1beta1/options/snapshots, and whether the by-underlying chain snapshot endpoint exists on Basic. Confirm with a free paper-account key.
- Whether Nasdaq's greeks endpoint returns non-zero IV during regular trading hours (observed 0.0 after hours). Confirm with an RTH probe.
- Whether a Tradier sandbox token can be obtained without funding the brokerage account (docs only say 'sign up for a Tradier Brokerage account'). Confirm via onboarding.tradier.com.
- OptionCharts premium price and exact delay on the free tier (pricing page is client-rendered). Confirm in a browser.
- Actual OPRA-vs-CBOE basis: how closely CBOE's delayed gamma/iv track a real-time source for TSLA. Confirm by comparing to a brokerage's greeks for ATM strikes during one session.
