# Alpaca paper trading for US equity options (TSLA) — capabilities, order rules, market data plans, paper mechanics, fees, alpaca-py SDK, news API

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 36 findings, 16 recommendations, 20 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] Paper accounts have options trading enabled by default and all paper accounts automatically receive Level 3 (multi-leg/spreads) access; live accounts must apply for approval.

- Source: https://docs.alpaca.markets/docs/options-trading
- Dated: page updated 2026-04-02; corroborated by https://alpaca.markets/blog/level-3-options-trading-now-available-with-alpacas-trading-api/ (2025-02-25) and https://alpaca.markets/learn/how-to-trade-options-with-alpaca (updated 2026-07-15)
- Notes: Docs quote: 'In the Paper environment, options trading capability will be enabled by default'. Blog/learn quote: 'All paper trading accounts will automatically have access to Level 3 strategies.'

### 2. [high] Options levels: 0=disabled, 1=Covered Call/Cash-Secured Put, 2=Long Call/Put, 3=Spreads/Straddles. GET /v2/account exposes options_approved_level, options_trading_level (= min(options_approved_level, config max_options_trading_level)) and options_buying_power.

- Source: https://docs.alpaca.markets/reference/getaccount-1
- Dated: accessed 2026-09-02

### 3. [high] Options level can be lowered/raised (up to the approved level) via PATCH /v2/account/configurations with integer field max_options_trading_level (0-3), or in the dashboard under Account > Configure (check the Paper vs Live toggle). Current config fields: trade_confirm_email, suspend_trade, no_shorting, fractional_trading, max_margin_multiplier ('1','2','4'), max_options_trading_level, disable_over

night_trading, ptp_no_exception_entry. pdt_check/dtbp_check are no longer present.

- Source: https://docs.alpaca.markets/reference/patchaccountconfig-1
- Dated: accessed 2026-09-02

### 4. [high] Single-leg option orders: type must be market, limit, stop or stop_limit (stop/stop_limit single-leg only); time_in_force must be day or gtc; extended_hours must be false or omitted; qty must be a whole number; notional not allowed. Multi-leg (mleg) orders: market or limit only. IOC, FOK, OPG, CLS are NOT supported for options.

- Source: https://docs.alpaca.markets/reference/postorder
- Dated: accessed 2026-09-02; TIF table in https://docs.alpaca.markets/us/docs/orders-at-alpaca.md updated 2026-08-10
- Notes: postorder reference quote: 'Options trading: market, limit, stop, stop_limit. Multileg Options trading: market, limit.' Changelog 2026-08-27 'Options orders support stop and stop limit order types' and 2026-08-28 'GTC time-in-force documented for options orders'.

### 5. [high] GTC for options launched 2026-03-05. GTC options orders are limit-only ('Market orders are not supported for GTC options'); Alpaca's aged-order policy auto-cancels GTC orders 90 days after creation.

- Source: https://alpaca.markets/learn/how-to-trade-good-til-canceled-options-trading-with-python-and-alpaca
- Dated: 2026-03-05; 90-day policy from https://docs.alpaca.markets/us/docs/orders-at-alpaca.md (updated 2026-08-10)

### 6. [high] Multi-leg orders: POST /v2/orders with order_class='mleg', top-level qty (required), no top-level symbol/side; legs array of 2–4 objects {symbol, ratio_qty, side, position_intent (buy_to_open|buy_to_close|sell_to_open|sell_to_close)}. GCD of ratio_qty values must be 1; every short leg must be covered by a long leg inside the same mleg order; equity legs not allowed. Documented strategies: long cal

l spread, long put spread, iron condor, rolling spreads.

- Source: https://docs.alpaca.markets/docs/options-level-3-trading
- Dated: page updated 2025-09-24; leg count 2–4 from https://raw.githubusercontent.com/alpacahq/alpaca-py/master/alpaca/trading/requests.py and postorder reference (legs <= 4)
- Notes: Examples use type=limit, time_in_force=day, positive limit_price. Whether mleg accepts gtc is not documented.

### 7. [high] Options trade only 9:30 a.m.–4:00 p.m. ET Mon–Fri; no extended hours for options; 'Options market orders are only allowed during market hours'.

- Source: https://alpaca.markets/support/when-do-options-trade
- Dated: Mar 2025; corroborated by https://docs.alpaca.markets/us/docs/options-trading-overview (updated 2026-07-09)

### 8. [high] Expiration handling: from 3:30 pm ET on expiration day Alpaca stops accepting orders that open/extend positions in expiring contracts. Long options ITM by >= $0.01 are auto-exercised; if the account lacks buying power (calls) or shares (puts) Alpaca liquidates the position within the hour before expiry while still ITM; OTM contracts are flattened (OPEXP activity).

- Source: https://docs.alpaca.markets/us/docs/options-trading-overview
- Dated: page updated 2026-07-09; also https://docs.alpaca.markets/docs/options-trading (2026-04-02)

### 9. [high] Exercise: POST /v2/positions/{symbol_or_contract_id}/exercise (exercises ALL held contracts of that symbol; processed immediately; rejected between market close and midnight; 403 40310000 no position, 403 40310001 cannot exercise short, 422 42210000 invalid symbol). Do-Not-Exercise: POST /v2/positions/{symbol_or_contract_id}/do-not-exercise (long positions only). Both available on paper-api.alpaca

.markets and api.alpaca.markets.

- Source: https://docs.alpaca.markets/reference/optionexercise
- Dated: accessed 2026-09-02; DNE from https://docs.alpaca.markets/us/reference/optiondonotexercise.md
- Notes: Older prose on options-trading page still says 'contact support' for DNE; the reference endpoint now exists.

### 10. [high] Exercise/assignment/expiry are NOT delivered over websocket; poll GET /v2/account/activities/{activity_type} (page_size default/max 100; params date, until, after, direction, page_token). Options activity types: OPEXC (exercise), OPASN (assignment), OPEXP (OTM expiry), OPTRD (resulting share trade), OPCA, OPCSH. Non-trade activity fields: id, activity_type, date, net_amount, status, symbol, qty, p

er_share_amount, activity_sub_type, group_id. Paper option NTAs are synced the next business day.

- Source: https://docs.alpaca.markets/docs/non-trade-activities-for-option-events
- Dated: page updated 2025-09-24; enum from https://docs.alpaca.markets/reference/getaccountactivitiesbyactivitytype-1; 'Paper: synced next business day' from https://docs.alpaca.markets/docs/options-trading
- Notes: Changelog 2026-08-24 'New identifier fields on options activity events' — exact new fields not captured.

### 11. [high] Contract discovery: GET /v2/options/contracts?underlying_symbols=TSLA with filters status, expiration_date, expiration_date_gte, expiration_date_lte (default: next weekend), root_symbol, type (call|put), style, strike_price_gte, strike_price_lte, show_deliverables, limit (default 100; alpaca-py docs say max 10,000), page_token. Single contract: GET /v2/options/contracts/{symbol_or_id}. Contract sy

mbols use OCC format e.g. TSLA250321C00250000.

- Source: https://docs.alpaca.markets/docs/options-trading
- Dated: page updated 2026-04-02; max 10,000 from https://alpaca.markets/sdks/python/api_reference/trading/requests.html
- Notes: Default expiration window is only ~1 week — always pass expiration_date_gte/lte explicitly.

### 12. [high] Positions/orders: GET /v2/positions returns option positions with asset_class 'us_option' and asset_id = contract id (exchange may be empty). Close one: DELETE /v2/positions/{symbol_or_asset_id}?qty=|percentage= (mutually exclusive) returns the closing Order. Close all: DELETE /v2/positions. GET /v2/orders?status=open|closed|all&limit<=500 (default 50)&nested=true rolls mleg legs under the parent'

s legs field; asset_class filter supported.

- Source: https://docs.alpaca.markets/reference/getallopenpositions
- Dated: accessed 2026-09-02; also https://docs.alpaca.markets/us/reference/deleteopenposition-1.md and https://docs.alpaca.markets/us/reference/getallorders-1.md

### 13. [high] Order-update stream: wss://paper-api.alpaca.markets/stream (live: wss://api.alpaca.markets/stream); send {"action":"auth","key":..,"secret":..} then {"action":"listen","data":{"streams":["trade_updates"]}}. Events: new, fill, partial_fill, canceled, expired, done_for_day, replaced, accepted, rejected, pending_new, etc. Mleg fill events include a legs array with per-leg execution_id, qty, price, or

der_id, symbol, timestamp.

- Source: https://docs.alpaca.markets/docs/websocket-streaming
- Dated: accessed 2026-09-02

### 14. [high] Market data plans (Trading API): Basic = $0 and the default for both Paper and Live accounts — options via 'Indicative Pricing Feed', options websocket limited to 200 quote symbols, stocks IEX-only with 30 websocket symbols, 200 API calls/min, historical data 'latest 15 minutes' restricted. Algo Trader Plus = $99/mo — OPRA feed, 1,000 option quote subscriptions, all US stock exchanges (SIP), unlim

ited stock websocket symbols, 10,000 API calls/min, no historical restriction.

- Source: https://docs.alpaca.markets/us/docs/about-market-data-api.md
- Dated: accessed 2026-09-02; pricing corroborated by https://alpaca.markets/data (accessed 2026-09-02)
- Notes: alpaca.markets/data says 'Unlimited API calls' for Algo Trader Plus while docs say 10,000/min — treat 10,000/min as the enforced number.

### 15. [high] Indicative feed definition: 'a free derivative of the original OPRA feed' — quotes are 'indicative derivatives', not actual OPRA quotes; trades are delayed 15 minutes. Alpaca staff: it is 'based upon real time OPRA data but it's randomized a bit ... not real data and should not be used for live trading but it provides numbers to use for debugging'. Paper vs live account type does not change which 

feed you get — the data subscription does.

- Source: https://docs.alpaca.markets/us/docs/historical-option-data
- Dated: accessed 2026-09-02; staff quotes from https://forum.alpaca.markets/t/paper-trading-options-pricing/17795 (2025-09-12) and https://forum.alpaca.markets/t/what-is-the-indicative-pricing-feed-for-options/14595 (2024-07-04)

### 16. [high] Options historical data (bars/trades) is only available from February 2024 onward.

- Source: https://docs.alpaca.markets/us/docs/historical-option-data
- Dated: accessed 2026-09-02

### 17. [high] Options REST endpoints (base https://data.alpaca.markets): GET /v1beta1/options/bars (symbols<=100, timeframe required, limit default 1000/max 10000, start/end/sort/page_token, NO feed param); GET /v1beta1/options/trades (same shape, no feed param); GET /v1beta1/options/quotes/latest?symbols=&feed=; GET /v1beta1/options/trades/latest?symbols=&feed=; GET /v1beta1/options/snapshots?symbols= (<=100 s

ymbols; limit 1-1000 default 100; updated_since; page_token); GET /v1beta1/options/meta/exchanges; GET /v1beta1/options/meta/conditions/{ticktype}. feed accepts opra|indicative and defaults to opra for subscribers, otherwise indicative.

- Source: https://docs.alpaca.markets/reference/optionsnapshots
- Dated: accessed 2026-09-02; also https://docs.alpaca.markets/reference/optionbars, /reference/optiontrades, /reference/optionlatestquotes, /reference/optionlatesttrades, /reference/optionmetaexchanges, /reference/optionmetaconditions
- Notes: There is no historical option QUOTES endpoint — only latest quotes and snapshots.

### 18. [high] Option chain: GET /v1beta1/options/snapshots/{underlying_symbol} with feed, limit (default 100, max 1000), updated_since, page_token, type (call|put), strike_price_gte/lte, expiration_date, expiration_date_gte/lte, root_symbol. Each snapshot has latestQuote, latestTrade, impliedVolatility (Black-Scholes), greeks {delta,gamma,theta,vega,rho}, dailyBar, minuteBar, prevDailyBar; next_page_token for p

agination.

- Source: https://docs.alpaca.markets/reference/optionchain
- Dated: accessed 2026-09-02

### 19. [high] Greeks/IV are only computed when the latest quote has non-zero bid AND ask and the contract expires after today; 0DTE contracts have no Greeks.

- Source: https://docs.alpaca.markets/us/docs/market-data-faq.md
- Dated: accessed 2026-09-02

### 20. [high] Options websocket: wss://stream.data.alpaca.markets/v1beta1/{indicative|opra}; msgpack ONLY (must send Content-Type: application/msgpack); channels trades ('t') and quotes ('q'); wildcard '*' is not allowed for option quotes. Data-stream connection limit is 1 per endpoint for most/no subscriptions (error 406 'connection limit exceeded'; 405 'symbol limit exceeded'; 409 'insufficient subscription')

.

- Source: https://docs.alpaca.markets/docs/real-time-option-data
- Dated: accessed 2026-09-02; limits/errors from https://docs.alpaca.markets/docs/streaming-market-data

### 21. [medium] Trading API rate limit is 200 requests/minute per account (paper and live counted separately), returning HTTP 429 when exceeded; the Algo Trader Plus data plan does NOT raise it (only raises data API to 10k/min); Alpaca Elite raises it to 1,000/min. Data API has its own, separate limit (200/min Basic). X-RateLimit-Limit/Remaining/Reset headers are documented but users report they are absent on 429

 responses.

- Source: https://forum.alpaca.markets/t/is-there-a-way-to-increase-the-200-min-api-call-limit-for-the-trading-endpoint/18110
- Dated: Alpaca staff reply 2025-11-13; per-account 200/min also in https://alpaca.markets/support/usage-limit-api-calls (Dec 2022); headers in https://docs.alpaca.markets/us/docs/broker-api-rate-limits.md (2026-07-11); missing-on-429 report https://forum.alpaca.markets/t/x-ratelimit-headers-missing-on-429-responses/19404
- Notes: No current docs.alpaca.markets page states the Trading API number; support article is from 2022.

### 22. [high] Paper account: created with $100,000 by default; 'you can reset the paper trading account at any time later with arbitrary amount as you configure'; balance cannot be changed after creation except by reset/new account. Current dashboard flow: click the paper account number (upper-left) > 'Open New Paper Account'; delete via Account Settings. New API keys must be generated for each new paper accoun

t. No API endpoint exists to reset or create paper accounts (dashboard only).

- Source: https://docs.alpaca.markets/us/docs/paper-trading.md
- Dated: page updated 2026-07-07; staff confirmation 'paper account equity cannot be changed' at https://forum.alpaca.markets/t/paper-trading-balance/17970 (2025-10-14)
- Notes: Minimum/maximum custom starting cash (e.g. $100 or $500) is not documented anywhere found.

### 23. [high] Paper fill simulation: orders fill when marketable against the current NBBO; when eligible, 10% of the time they receive a partial fill of random size; order quantity is NOT checked against NBBO size. Not simulated: market impact, information leakage, latency slippage, queue position, price improvement, dividends, regulatory fees, borrow fees ('Coming Soon'). Margin trading, short selling and pre/

after-hours are supported on paper like live.

- Source: https://docs.alpaca.markets/us/docs/paper-trading.md
- Dated: page updated 2026-07-07
- Notes: Which quote source the paper engine uses to fill OPTION orders (OPRA NBBO vs indicative) is not documented; a forum user observed fills consistent with ~15-min-delayed data (2025-09-12).

### 24. [high] Pattern Day Trader rule is gone: FINRA replaced PDT with an intraday margin framework effective 2026-06-04; Alpaca removed PDT flags and day-trade counting, and deleted daytrade_count, daytrading_buying_power, pattern_day_trader, dtbp_check and pdt_check from the Trading API on 2026-07-06. The $25,000 threshold no longer applies; $2,000 minimum equity applies for margin leverage (up to 4x intraday

).

- Source: https://alpaca.markets/blog/finra-retires-the-pdt-rule-introducing-alpacas-new-intraday-margin-framework/
- Dated: published 2026-04-27, updated 2026-06-04; removal date from https://docs.alpaca.markets/us/changelog/2026-06-03-pdt-651df23
- Notes: Older sources (github alpacahq/alpaca-docs paper-trading.md; alpaca.markets/support/pattern-day-trading-protection) still say paper simulates PDT rejections — STALE.

### 25. [medium] Intraday Margin Rule mechanics: Intraday Margin Level (IML) continuously tracks maintenance-margin excess/deficit; IML-reducing transactions include purchases, short option sales and long-option expiration; an Intraday Margin Deficit must be met within 2 business days, with a 90-day restriction (no new debits/shorts) if unmet by day 5; de minimis exception for deficits below the lower of $1,000 or

 5% of equity. Whether paper accounts enforce it is not stated.

- Source: https://docs.alpaca.markets/us/docs/the-intraday-margin-rule-1.md
- Dated: 2026-04-27
- Notes: Paper-trading page (2026-07-07) contains no mention of PDT or intraday margin.

### 26. [medium] Account multiplier semantics: 1 = limited-margin 1x (buying_power = cash), 2 = Reg T 2x (default for accounts with >= $2,000 equity), 4 = 4x intraday. A paper account funded below $2,000 therefore has multiplier 1 and buying_power = cash; options buying power is reported separately as options_buying_power.

- Source: https://docs.alpaca.markets/reference/getaccount-1
- Dated: accessed 2026-09-02
- Notes: Field descriptions still reference 'PDT account' wording — text is stale post-June-2026 but multiplier values are current.

### 27. [high] Live fees (Brokerage Fee Schedule revised 2026-09-01): options commission $0 for retail Trading API users; pass-through per contract: ORF $0.015 (buys & sells), OCC clearing $0.025 (buys & sells), FINRA TAF $0.00329 (sells only), SEC $0.0000206 x trade value (sells only), CAT $0.000003 per executed-equivalent share (1 contract = 100 shares, buys & sells). Index options add $0.50/contract plus exch

ange fees; 'professional' (CBOE 390-rule) order flow is charged $0.40→$0.10/contract tiered. Paper accounts charge none of these.

- Source: https://files.alpaca.markets/disclosures/library/BrokFeeSched.pdf
- Dated: revised 2026-09-01; $0 commission from https://alpaca.markets/support/what-are-the-commission-fees-per-option-contract (Mar 2025) and https://alpaca.markets/options; paper exemption from https://docs.alpaca.markets/us/docs/paper-trading.md
- Notes: Read directly from the PDF. Approx cost to mirror in paper P&L: ~$0.04/contract/side, plus ~$0.0033/contract + SEC fee on sells.

### 28. [high] alpaca-py latest release v0.44.0 published 2026-08-11 (requires Python >=3.10,<4.0; supports 3.10–3.14). v0.44.0 breaking change: validates order price requirements client-side. v0.43.5 (2026-07-02) added tolerance for Alpaca's deprecated PDT/DTBP account fields; v0.43.1 (2025-10-28) documented GetOptionContractsRequest.

- Source: https://api.github.com/repos/alpacahq/alpaca-py/releases?per_page=12
- Dated: accessed 2026-09-02; version/python from https://pypi.org/project/alpaca-py/

### 29. [high] alpaca-py options surface — TradingClient(api_key, secret_key, paper=True): get_option_contracts(GetOptionContractsRequest) -> GET /options/contracts; get_option_contract(symbol_or_id); exercise_options_position(symbol_or_contract_id) -> POST /positions/{id}/exercise; submit_order(MarketOrderRequest|LimitOrderRequest(..., order_class=OrderClass.MLEG, legs=[OptionLegRequest(symbol, ratio_qty, side,

 position_intent)])); close_position(symbol, ClosePositionRequest(qty|percentage)); get/set_account_configurations. Validators: mleg needs qty and 2–4 unique-symbol legs; non-mleg needs symbol+side; OptionLegRequest needs side or position_intent.

- Source: https://raw.githubusercontent.com/alpacahq/alpaca-py/master/alpaca/trading/client.py
- Dated: accessed 2026-09-02; request models from https://raw.githubusercontent.com/alpacahq/alpaca-py/master/alpaca/trading/requests.py
- Notes: No do-not-exercise method was observed in the fetched client.py excerpt — verify by grepping the source.

### 30. [high] alpaca-py data surface — OptionHistoricalDataClient(api_key, secret_key, sandbox=False, url_override=None): get_option_bars(OptionBarsRequest), get_option_trades(OptionTradesRequest), get_option_latest_quote(OptionLatestQuoteRequest{symbol_or_symbols, feed}), get_option_latest_trade, get_option_snapshot(OptionSnapshotRequest{symbol_or_symbols, feed}), get_option_chain(OptionChainRequest{underlying

_symbol, feed, type, strike_price_gte/lte, expiration_date(_gte/_lte), root_symbol, updated_since}), get_option_exchange_codes(). OptionDataStream(api_key, secret_key, feed=OptionsFeed.INDICATIVE default) with subscribe_trades/subscribe_quotes. Enums: OptionsFeed {OPRA, INDICATIVE}; DataFeed {IEX, SIP, DELAYED_SIP, OTC, BOATS, OVERNIGHT}.

- Source: https://raw.githubusercontent.com/alpacahq/alpaca-py/master/alpaca/data/requests.py
- Dated: accessed 2026-09-02; stream from https://alpaca.markets/sdks/python/api_reference/data/option/live.html; enums from https://raw.githubusercontent.com/alpacahq/alpaca-py/master/alpaca/data/enums.py

### 31. [high] News REST: GET https://data.alpaca.markets/v1beta1/news with symbols (comma list, e.g. TSLA), start, end, sort (asc|desc, default desc by updated), limit (1–50, default 10), include_content, exclude_contentless, page_token; response items: id, headline, author, created_at, updated_at, summary, content (may contain HTML), url, images, symbols, source. Provider is Benzinga; history back to 2015 (~13

0+ articles/day). Websocket: wss://stream.data.alpaca.markets/v1beta1/news with {"action":"subscribe","news":["*"]} or symbol list; message type 'n'.

- Source: https://docs.alpaca.markets/reference/news-3
- Dated: accessed 2026-09-02; depth/provider from https://docs.alpaca.markets/us/docs/historical-news-data.md (2025-09-24); stream from https://docs.alpaca.markets/docs/streaming-real-time-news

### 32. [medium] News API is offered free, with rate limits set by the market-data plan (200 calls/min on free, 10,000/min on paid); Alpaca warned pricing/limits could change after the beta period.

- Source: https://alpaca.markets/blog/introducing-news-api-for-real-time-fiancial-news/
- Dated: 2022-02-07 (STALE — the current about-market-data page does not list news explicitly)
- Notes: alpaca-py NewsClient(api_key, secret_key).get_news(NewsRequest) -> NewsSet, calls /news with page_size 50 (https://raw.githubusercontent.com/alpacahq/alpaca-py/master/alpaca/data/historical/news.py).

### 33. [high] Underlying (TSLA) stock data on Basic: GET /v2/stocks/quotes/latest?symbols=TSLA&feed=iex (default is sip for subscribers, iex otherwise; feeds: sip, iex, delayed_sip, boats, overnight, otc); GET /v2/stocks/snapshots?symbols=TSLA; GET /v2/stocks/bars?symbols=TSLA&timeframe=1Min&feed=iex (limit default 1000, max 10000; spec default feed=sip). Without a subscription, historical SIP queries require e

nd to be at least 15 minutes old. Stock websocket: wss://stream.data.alpaca.markets/v2/iex (30 symbols on Basic); delayed_sip stream is 15-min delayed.

- Source: https://docs.alpaca.markets/us/reference/stocklatestquotes-1.md
- Dated: accessed 2026-09-02; bars from https://docs.alpaca.markets/reference/stockbars; 15-min rule from https://docs.alpaca.markets/us/docs/market-data-faq.md; streams from https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data.md

### 34. [medium] Multi-leg (Level 3) options first shipped in Paper (Trading API + dashboard) around 2025-01-21, with the general-availability blog on 2025-02-25; supported strategies listed: straddles, strangles, iron butterflies, iron condors, credit/debit/calendar spreads.

- Source: https://x.com/AlpacaHQ/status/1881703433209627125
- Dated: ~2025-01-21 (tweet ID date); blog https://alpaca.markets/blog/level-3-options-trading-now-available-with-alpacas-trading-api/ 2025-02-25; changelog entry https://docs.alpaca.markets/changelog/multi-leg-level-3-options-trading-in-paper (undated)

### 35. [high] Wash-trade protection (auto-rejecting opposing orders that could cross) also applies to paper accounts; bracket/OCO/trailing-stop are exceptions.

- Source: https://docs.alpaca.markets/docs/user-protection
- Dated: page updated 2026-07-07

### 36. [medium] Alpaca's Basic plan restricts historical data to exclude the 'latest 15 minutes' for BOTH equities and options per the plan table; options bars/trades endpoints have no feed parameter, so recent-window requests on Basic may be rejected or truncated.

- Source: https://docs.alpaca.markets/us/docs/about-market-data-api.md
- Dated: accessed 2026-09-02
- Notes: Behavior for options endpoints specifically is not spelled out — needs an empirical test.

---

## Recommendations

- Target base URLs: trading https://paper-api.alpaca.markets/v2/..., data https://data.alpaca.markets, order-update stream wss://paper-api.alpaca.markets/stream. Pin alpaca-py>=0.44.0 on Python 3.10+ (older versions can choke on removed PDT fields); construct TradingClient(paper=True).
- Rely on the free Basic plan and pass feed='indicative' explicitly on every options data call (quotes/latest, snapshots, chain, OptionDataStream) so behavior is deterministic; treat indicative quotes as noisy/randomized and 15-min-delayed trades — use the bot for plumbing/logic validation, not edge measurement.
- Strategy scope that works on paper with zero setup: Level 2 single-leg long calls/puts and Level 3 debit spreads via order_class='mleg' (2–4 legs, GCD-1 ratio_qty, position_intent on every leg). On startup, read GET /v2/account.options_trading_level and abort if < required level (someone may have lowered max_options_trading_level in the dashboard).
- Order policy: use type=limit with time_in_force='day' (or gtc limit — never gtc market, never ioc/fok/opg/cls, never extended_hours=true) priced from the indicative mid; whole-number qty only; mleg orders limit or market only (no stop). Use stop/stop_limit only on single-leg exits.
- Time gating: call GET /v2/clock before acting; trade only 09:30–16:00 ET; refuse to open/extend positions in contracts expiring today after 15:30 ET; never call the exercise endpoint between market close and midnight.
- Expiry safety for a tiny account: close or roll all long options by ~15:00 ET on expiration day. Auto-exercise of an ITM TSLA call would require ~100 x strike in buying power; with $100–$500 Alpaca will force-liquidate within the hour before expiry, which is unpredictable. Optionally POST .../do-not-exercise as a backstop.
- Small starting balance: open a dedicated paper account via dashboard 'Open New Paper Account' and try to set the custom amount ($100/$500); if the UI rejects small amounts, keep the default and enforce a virtual budget in the bot (cap notional at premium x 100 x qty <= budget). Expect multiplier=1 and buying_power=cash below $2,000 equity.
- Mirror live costs in paper P&L: paper charges nothing, so deduct ~$0.04 per contract per side (ORF $0.015 + OCC $0.025), plus $0.00329/contract TAF and $0.0000206 x value SEC fee on sells; commission $0. Log both raw and fee-adjusted P&L.
- Rate budget: Trading API 200 req/min per paper account and Data API 200 req/min are separate pools shared by every process using those keys. Prefer one chain call per cycle: GET /v1beta1/options/snapshots/TSLA?feed=indicative&type=call|put&expiration_date_gte=...&expiration_date_lte=...&strike_price_gte=...&strike_price_lte=...&limit=1000, using updated_since to reduce payload. Implement exponential backoff with jitter on 429 (don't depend on X-RateLimit headers being present).
- Fill tracking: subscribe to trade_updates on the paper stream (mleg fills carry a legs array) and reconcile against GET /v2/orders?nested=true and GET /v2/positions (asset_class='us_option'). Poll GET /v2/account/activities/OPEXP, /OPASN, /OPEXC once per day after open — paper posts these the next business day.
- If streaming option quotes, use OptionDataStream (msgpack, feed=INDICATIVE), subscribe to explicit contract symbols (no '*'), keep <=200 symbols and a single connection per feed (limit is 1 — a second bot instance will get 406).
- Greeks/IV: only trust snapshot greeks when bid>0 and ask>0 and DTE>=1; skip 0DTE contracts for any greek-based filter or compute your own.
- Contract selection: query GET /v2/options/contracts?underlying_symbols=TSLA&expiration_date_gte=&expiration_date_lte=&strike_price_gte=&strike_price_lte=&status=active&limit=1000 — the default window is only 'next weekend'. Use root_symbol to exclude adjusted series (e.g. TSLA1) after corporate actions.
- News (free tier): GET /v1beta1/news?symbols=TSLA&limit=50&include_content=false&exclude_contentless=true, paginate with page_token; optionally stream wss://stream.data.alpaca.markets/v1beta1/news for TSLA. Count these calls against the 200/min data budget.
- Don't implement PDT/day-trade counting — the rule was abolished (June 2026) and the API fields were removed on 2026-07-06. Do watch equity/buying_power and avoid churn that would create an intraday margin deficit if paper enforces the new rule (test this).
- Underlying price: use GET /v2/stocks/snapshots?symbols=TSLA&feed=iex (or the /v2/iex websocket, 30-symbol cap); for historical bars on Basic pass feed=iex or ensure end <= now-15min.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Indicative feed values are randomized approximations and trades are 15 min stale — backtests/win-rates on paper will not transfer to live; log the quote timestamp (t) and flag stale data.
- Basic-plan 'latest 15 minutes' historical restriction may cause 4xx or truncated results on /v1beta1/options/bars and /trades for recent windows (no feed param to fall back on).
- Paper partial fills: 10% of eligible orders fill partially with a random size; the bot must handle leaves_qty and follow-up fills, including per-leg partials on mleg.
- Paper does not check order size vs NBBO size — a $500 bot can appear to fill oversized orders; cap qty to the quote's bid/ask size if realism matters.
- Orders opening/extending expiring contracts are rejected after 15:30 ET on expiry day; exercise requests are rejected between market close and midnight.
- Auto-exercise of ITM (>= $0.01) long options can turn into 100 TSLA shares or a forced sell-out within the last hour when buying power is insufficient — position may vanish or become equity unexpectedly.
- Option NTAs (OPEXP/OPASN/OPEXC) post the next business day on paper, so positions can look stale overnight; reconcile on the following morning.
- Order-validation rejections: gtc with market type on options, ioc/fok/opg/cls TIF, extended_hours=true, fractional qty, notional, stop/stop_limit on mleg, mleg with uncovered short leg, ratio_qty GCD != 1, >4 legs, duplicate leg symbols, equity leg inside mleg.
- GTC options limit orders are auto-cancelled after 90 days; replacing the order resets the clock.
- Greeks/IV absent when bid or ask is 0 or for 0DTE contracts — code must tolerate missing greeks in snapshots.
- Chain and multi-symbol endpoints paginate (limit applies across all symbols, sorted by symbol then time) — always follow next_page_token or a single strike can consume the whole page.
- Websocket limits: 1 concurrent data connection per feed (406), 200 option quote symbols on Basic (405), OPRA feed without subscription (409); option stream is msgpack-only and rejects '*' for quotes.
- Trading API 429s are per paper account (200/min) and reportedly come without X-RateLimit headers; a dashboard session plus bot plus data pulls can collide.
- Resetting/recreating the paper account invalidates API keys and wipes history; store the account number and rotate keys in config.
- options_trading_level can be lower than 3 if max_options_trading_level was lowered in the dashboard — check at startup and PATCH it back if needed.
- Legacy fields (daytrade_count, daytrading_buying_power, pattern_day_trader, pdt_check, dtbp_check) were removed 2026-07-06 — strict schemas or old SDKs will break.
- Sub-$2,000 paper equity means multiplier=1 and buying_power=cash; a $100 account may not afford even one TSLA contract (premiums often > $1.00 = $100) — expect 403 insufficient options buying power.
- Wash-trade protection on paper rejects simultaneous opposing orders on the same contract (e.g., a resting sell-to-close limit while placing a new buy-to-open).
- Adjusted option roots (e.g., TSLA1) after corporate actions have non-standard deliverables; filter by root_symbol == 'TSLA' and check show_deliverables.
- Market holidays/early closes: rely on /v2/clock and /v2/calendar instead of a hardcoded 09:30–16:00 schedule.

---

## Unresolved

- Minimum/maximum custom starting cash when creating a new paper account (is $100 or $500 accepted?). Confirm by opening the 'Open New Paper Account' dialog in the dashboard; no docs or API state a floor.
- Which quote source the paper matching engine uses to fill OPTION orders (real OPRA NBBO server-side vs the indicative feed the Basic user sees). Confirm by placing marketable limit orders and comparing fill prices/timestamps to feed=indicative quotes.
- Whether the new Intraday Margin Rule (IML/IMD checks, 90-day restriction) is simulated on paper accounts. Confirm by rapidly round-tripping a position that would create a deficit on a small-balance paper account.
- Whether the Basic plan's 'latest 15 minutes' historical restriction is enforced on /v1beta1/options/bars and /v1beta1/options/trades (which lack a feed param). Confirm with a request whose end=now vs end=now-16min.
- Whether impliedVolatility and greeks are populated on feed=indicative snapshots/chain (docs describe them generically). Confirm with a GET /v1beta1/options/snapshots/TSLA?feed=indicative call.
- Whether mleg orders accept time_in_force=gtc (docs/examples show only day). Confirm by submitting a 2-leg debit spread with gtc on paper.
- Whether alpaca-py exposes a do-not-exercise helper (not seen in the fetched TradingClient excerpt). Confirm by grepping alpaca/trading/client.py for 'do-not-exercise'.
- Current official Trading API rate-limit documentation: only a Dec-2022 support article and a Nov-2025 staff forum reply give 200/min per account; verify with X-RateLimit-Limit on a 200 OK response.
- Whether the News API remains free on Basic today (the 'free' statement is from the 2022 beta blog; the 2026 plan table omits news). Confirm with one GET /v1beta1/news call using Basic keys.
- Exact content of the 2026-08-24 changelog 'New identifier fields on options activity events' and 2026-08-27 'Options orders support stop and stop limit order types' (titles captured, bodies not). Read at https://docs.alpaca.markets/us/changelog.
- Whether options_buying_power on a sub-$2,000 paper account equals cash or is further constrained. Confirm via GET /v2/account after creating the small account.
- Whether paper option orders can be placed with a 'held' status before open (pre-market queueing) or are rejected outright — test submitting at 09:00 ET.
