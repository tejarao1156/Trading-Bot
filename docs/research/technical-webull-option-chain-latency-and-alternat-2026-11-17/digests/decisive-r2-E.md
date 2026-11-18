# Round-2 digest E: decisive cells (Alpaca, Massive, ThetaData, tastytrade, Webull timeout)

Accessed: 2026-11-17 (all claims). Method: WebSearch and WebFetch only. No sign-up, no login, no key.
Budget note: this run used about 36 tool calls and read about 20 pages. That is over the "about 20 calls / 12 sources" brief. I went over because WebFetch returns a small-model summary of each page, and many first fetches lacked the cell asked for.

Class key:
- PRIMARY-READ = I fetched the vendor's own page and the quoted text came from the fetch result.
- SEARCH-SUMMARY-ONLY = text appeared only in a WebSearch result summary. I did not read the page itself.
- THIRD-PARTY = not the vendor.
- Confidence: high / medium / low, for "is this what the vendor says today".

Caveat on every PRIMARY-READ claim: WebFetch passes each page through a small model before I see it. Quotes below are what that tool returned. They were not re-checked against raw HTML.

---

## 1. Alpaca Algo Trader Plus ($99/month, real-time OPRA options)

| # | Claim | Source URL | Publisher | pub_date | Conf. | Class |
|---|---|---|---|---|---|---|
| 1.1 | Algo Trader Plus is $99/month. It "includes complete market coverage for stocks and options as well." Real-time options coverage is listed as "OPRA Feed". | https://docs.alpaca.markets/docs/about-market-data-api | Alpaca (docs) | page metadata updatedAt 2026-10-06 | high | PRIMARY-READ |
| 1.2 | Marketing page shows Algo Trader Plus "$99/mo"; "US Options (Opra)": "Yes, real-time" (Free: "Yes, indicative"); latency "Yes, via websocket" (Free: "15 minute delay via API"); websocket "Unlimited symbols" (Free: "Limited to 30 symbols"); "Unlimited API calls" (Free: "200 API calls/min"). | https://alpaca.markets/data | Alpaca | undated (page shows (c) 2026) | high | PRIMARY-READ |
| 1.3 | CONFLICT on stream size. The docs page lists a websocket row of "1000 quotes" for Algo Trader Plus and "200 quotes" for Basic. The marketing page says "Unlimited symbols". The docs row may be for stocks, not options; I could not tell. | https://docs.alpaca.markets/docs/about-market-data-api vs https://alpaca.markets/data | Alpaca | 2026-10-06 / undated | medium | PRIMARY-READ (both), unreconciled |
| 1.4 | Access to the OPRA feed needs both the plan and a signed OPRA agreement: "users who have Algo Trader Plus subscription and signed the OPRA agreement, can access the OPRA feed." | https://alpaca.markets/docs/options-trading (shown in search result; this page's own fetch at docs.alpaca.markets/docs/options-trading did NOT contain that text) | Alpaca | undated | medium | SEARCH-SUMMARY-ONLY |
| 1.5 | A staff-answered forum thread shows the error "OPRA agreement is not signed" when real-time OPRA is requested without Algo Trader Plus. Without the plan the API defaults to now minus 15 minutes. | https://forum.alpaca.markets/t/error-opra-agreement-is-not-signed/18445 | Alpaca community forum (staff answer) | undated | medium | SEARCH-SUMMARY-ONLY |
| 1.6 | Basic (free) plan gives OPRA data delayed 15 minutes. Staff say real-time OPRA is unavailable on Basic "due to licensing". The Basic "indicative" options feed can differ from actual OPRA data and is meant for testing, not live decisions. | https://docs.alpaca.markets/docs/market-data ; https://forum.alpaca.markets/t/paper-trading-options-pricing/17795 | Alpaca / forum | undated | medium | SEARCH-SUMMARY-ONLY |
| 1.7 | Account needed. The data subscription follows the user ID, not the account type, so paper and live keys return the same data (staff forum answer). A purchase error ("country of residence") was traced by staff to the linked live account not having finished onboarding (tax information). Staff advised finishing live-account onboarding before subscribing. A paper-only account is linked to a live account behind the scenes. | https://forum.alpaca.markets/t/key-limitations-on-paper-trading-keys/17789 ; https://forum.alpaca.markets/t/alpaca-algo-trader-plus-purchase-issue-with-country-of-residence-error/19468 | Alpaca community forum (staff answers) | undated | low-medium | SEARCH-SUMMARY-ONLY |
| 1.8 | Alpaca's Elite tier bundles Algo Trader Plus free, and a separate Elite page says that bundle is for personal use only. | https://alpaca.markets/elite | Alpaca | undated | low | SEARCH-SUMMARY-ONLY |
| 1.9 | Automated-use wording on the marketing page concerns the brokerage, not the data licence: "Brokerage services are provided to customers who can write automated investment code and self-direct their own investments." The Trading API is described as for "individual traders and developers". No page I read gives data-licence terms for automated personal use. | https://alpaca.markets/data ; https://docs.alpaca.markets/docs/about-market-data-api | Alpaca | undated / 2026-10-06 | medium | PRIMARY-READ |

Answers to the brief's questions for item 1:
- Non-professional can get it? Not stated on any page I read. Item 1.4 and 1.5 imply an OPRA agreement flow exists. Its text (the non-professional or professional questionnaire) was NOT found.
- Funded live account required? Not stated by any vendor page. Weak, search-only forum evidence says the live account behind a paper account must have finished onboarding. No funding minimum was found either way.
- OPRA fee included in the $99? NOT FOUND. No page I read says so.
- Automated personal use terms? NOT FOUND for the data licence (see 1.9).

---

## 2. Massive (formerly Polygon.io) Options Advanced ($199/month)

| # | Claim | Source URL | Publisher | pub_date | Conf. | Class |
|---|---|---|---|---|---|---|
| 2.1 | Rename confirmed in Massive's words: "We have just renamed Polygon.io to Massive.com, effective today (October 30, 2025) at 4 PM ET." Existing API keys remain valid. No pricing or plan detail on that post. | https://massive.com/blog/polygon-is-now-massive | Massive.com | 2025-10-30 | high | PRIMARY-READ |
| 2.2 | Search summary adds: invoices now list Massive.com, Inc.; api.polygon.io keeps working and api.massive.com runs in parallel; a press release of 2025-11-03 confirms the date. | (same search) https://massive.com/blog/polygon-is-now-massive | Massive.com | 2025-10-30 / 2025-11-03 | medium | SEARCH-SUMMARY-ONLY |
| 2.3 | The $199/month Options Advanced price with real-time data (Developer $79 is 15-minute delayed) appears ONLY in a search summary of massive.com/docs/websocket/options/trades and in a THIRD-PARTY comparison (FlashAlpha, June 2026). On massive.com/pricing and /pricing?product=options the fetched page showed the $199 for STOCKS Advanced and no Options tier table. I could not confirm the Options Advanced price on a Massive page I read. | https://massive.com/docs/websocket/options/trades ; https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics | Massive / FlashAlpha | undated / 2026-06 | low-medium | SEARCH-SUMMARY-ONLY + THIRD-PARTY |
| 2.4 | Massive's options classification article: "Options Basic, Starter, Developer and Advanced are Individual plans and are for non-professional subscribers." Options Business holds the commercial licence. Exchanges "charge per user and per category". Test given: "answer yes to question one and no to the other ten and you are non-professional." | https://massive.com/knowledge-base/article/what-are-pro-and-non-pro-classifications-for-massives-options-date | Massive.com (knowledge base) | undated | high | PRIMARY-READ |
| 2.5 | That article does NOT say whether the OPRA non-professional fee is included in the $199. No Massive page I read states it either way. | same as 2.4 | Massive.com | undated | high (that it is silent) | PRIMARY-READ |
| 2.6 | WebSocket subscription cap: "users can subscribe to a maximum of 1,000 option contracts per connection." The limit applies per connection, not per API key. The page describes "real-time streaming access". It does NOT state a concurrent-connection limit or which plan unlocks the Quotes channel. | https://massive.com/docs/websocket/options/overview | Massive.com (docs) | undated | high | PRIMARY-READ |
| 2.7 | A concurrent-connection figure appears only on the BUSINESS options page: up to three concurrent WebSocket connections plus one per data expansion. It may not apply to the individual $199 plan. A third party (FlashAlpha) says Advanced has "unlimited WebSocket subscriptions"; this is unverified and in tension with 2.6. | https://massive.com/business-options ; FlashAlpha link above | Massive / FlashAlpha | undated / 2026-06 | low | SEARCH-SUMMARY-ONLY + THIRD-PARTY |
| 2.8 | Individuals Terms of Service: section 2 "You may use supported interfaces to build and run your own personal applications and analyses, subject to the Agreement", limited to "your own personal, non-commercial, and non-business purposes". Trading bots are not named. Section 6.1(o) bars circumventing rate limits and accessing the services other than through the interfaces provided. Section 6.2: "We may set, enforce, and change rate limits, usage quotas, and other technical limits at any time." Section 4.1: "You are responsible for separately disclosed network or third-party charges." Last Updated November 3, 2026. | https://massive.com/legal/individuals-terms-of-service | Massive.com | 2026-11-03 | high | PRIMARY-READ |
| 2.9 | Market Data Terms (search summary): data may not be used for any business or commercial purpose, nor to build an application for end users other than yourself. Massive "can also charge the difference between non-professional and professional rates, applied retroactively" if it decides you are a professional. Dated August 28, 2025 in the result I saw; an older Polygon.io PDF is dated October 9, 2024. | https://massive.com/legal/market-data-terms-of-service | Massive.com | 2025-08-28 (as shown in search result) | medium | SEARCH-SUMMARY-ONLY |

Answers for item 2:
- Polygon.io renamed Massive: CONFIRMED (2.1).
- $199 includes OPRA non-pro fee? NOT STATED on any page read. Two hints only: the terms say third-party charges are "separately disclosed" (2.8), and the Business page says "No Exchange Fees or Approvals" for the enterprise tier (search summary only). Neither settles it.
- WebSocket limits: 1,000 option contracts per connection (2.6). A 365-contract chain fits in one connection. Concurrent-connection cap not found for the individual plan.
- Automated personal use: personal applications are allowed (2.8); no text names bots, no text bars them.

---

## 3. ThetaData Options Standard ($80) and Pro ($160)

| # | Claim | Source URL | Publisher | pub_date | Conf. | Class |
|---|---|---|---|---|---|---|
| 3.1 | Tiers and prices (monthly): Value $40 (2 concurrent requests), Standard $80 (4), Pro $160 (8). Pro is labelled "Best for live trading." Individual plan: "Personal use only, no redistribution or business use." | https://www.thetadata.net/pricing | ThetaData | undated | high | PRIMARY-READ |
| 3.2 | A local Theta Terminal IS required: "To access any data, you must have the Theta Terminal running." Endpoint pages show a local address (`GET http://127.0.0.1:25503/v3/option/snapshot/quote`) and the line "The v3 Theta Terminal must be running to access data." (An unofficial no-JVM Rust client, "thetadatadx", exists per search results; not vendor-supported, not read.) | https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html ; https://thetadata.net/docs/operations/option_snapshot_quote.html | ThetaData (docs) | undated | high | PRIMARY-READ |
| 3.3 | Option quote snapshot is badged Value, Standard and Pro. Supports `expiration=*` (all expirations) and `strike=*` (default), so one call can return a whole chain. Response fields: `timestamp, symbol, expiration, strike, right, bid_size, bid_exchange, bid, bid_condition, ask_size, ask_exchange, ask, ask_condition`. So bid/ask WITH SIZES, no greeks. | https://thetadata.net/docs/operations/option_snapshot_quote.html | ThetaData (docs) | undated | high | PRIMARY-READ |
| 3.4 | The "all Greeks" option snapshot is badged "Pro" only. Fields: `bid, ask, delta, implied_vol, iv_error, theta, vega, gamma, rho` and higher orders, plus `underlying_price`. It has NO `bid_size`, `ask_size` or open interest. Supports `expiration=*`. | https://thetadata.net/docs/operations/option_snapshot_greeks_all.html | ThetaData (docs) | undated | high | PRIMARY-READ |
| 3.5 | The Subscriptions table lists real-time option snapshots for Quote, Open interest and OHLC on Value, Standard and Pro (Trade snapshot: Standard and Pro). It does NOT list snapshot Greeks or snapshot implied volatility rows. Its HISTORICAL table puts Implied Volatility and first-order Greeks on Standard and Pro and second/third-order on Pro. So whether Standard can pull a real-time IV snapshot is UNSETTLED (3.4 says Pro; the table is silent). | https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html | ThetaData (docs) | undated | medium | PRIMARY-READ |
| 3.6 | Open interest has its own snapshot endpoint (Standard and Pro per a search summary; the Subscriptions table shows Value too). Open interest is "reported around 06:30 ET every morning by OPRA and reflects the open interest at the end of the previous trading day." | https://http-docs.thetadata.us/operations/get-snapshot-option-open_interest.html (search result) | ThetaData (docs) | undated | medium | SEARCH-SUMMARY-ONLY |
| 3.7 | Concurrency: requests in flight Value 2 / Standard 4 / Pro 8. Option quote STREAM limits count contracts: Quotes 0 / 10,000 / 15,000 (Value / Standard / Pro). Trades 0 / 15,000 / unlimited with full trade stream on Pro only. The page does not mention a connection limit. A 365-contract chain is far below the Standard quote-stream cap. | https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html | ThetaData (docs) | undated | high | PRIMARY-READ |
| 3.8 | OPRA fee guide: three categories. Professional $31.50 per user per month; Non-Professional $1.25 per user per month, "paid on user's behalf by Theta Data" (but also "In some cases, Theta Data pays the fees on behalf of the user" and in others OPRA bills the user); Non-Display (Systems) $2,000 per month per category. Non-professional = "A 'natural' person using OPRA data for their personal, non-business use." Non-Display "Includes algorithmic trading, risk systems, and portfolio analytics where OPRA data can be accessed" by many people and machines, and fees can stack. | https://thetadata.net/articles/2026-05-29-opra-fee-guide-for-options-market-data | ThetaData | 2026-05-29 | high | PRIMARY-READ |
| 3.9 | The guide does NOT address a single individual's personal bot. It says "The delineation between professional and non-display is often nuanced" and tells readers to confirm with OPRA. It also says anyone in Professional or Non-Display "cannot simply sign up for a non-professional license on our pricing page." | same as 3.8 | ThetaData | 2026-05-29 | high | PRIMARY-READ |

Answers for item 3:
- Terminal required? YES (3.2).
- What does the Standard chain snapshot return? Quote snapshot: bid, ask, bid_size, ask_size, exchanges, conditions, timestamp (3.3). IV and greeks: only the Pro-badged all-Greeks snapshot is documented, and it has no sizes and no OI (3.4). OI: a separate endpoint (3.6). So one Standard call does not return sizes + greeks + IV + OI together; it takes separate calls and a join on the bot's side.
- Does a personal bot trigger Non-Display ($2,000)? NOT SETTLED. ThetaData lists "algorithmic trading" under Non-Display but defines it by access by many people and machines, and says to ask OPRA. No page I read says a single-person personal program is exempt, and none says it is charged. This is the biggest open risk for this candidate.
- Concurrency: see 3.7.

---

## 4. tastytrade API (DXLink streaming)

| # | Claim | Source URL | Publisher | pub_date | Conf. | Class |
|---|---|---|---|---|---|---|
| 4.1 | Streaming limits table: 25,000 subscriptions per session; 5 streaming sessions per set of credentials; subscription change rate 10,000 per minute; separate cap of 100 each for Candle, Order and Series (does not apply to Quote). "Exceeding them fails rather than throttles." | https://developer.tastytrade.com/docs/guides/rate-limits-and-backoff/ | tastytrade (developer docs) | undated (footer (c) 2017-2026) | high | PRIMARY-READ |
| 4.2 | DXLink event types listed: Quote, Trade, Summary, Greeks, TimeAndSale, Profile, Candle. Which a feed returns "depends on the feed and the token you connect with." The example FEED_SETUP frame requests: Quote `bidPrice, askPrice, bidSize, askSize`; Summary `openInterest, dayOpenPrice, dayHighPrice, dayLowPrice, prevDayClosePrice`; Greeks `volatility, delta, gamma, theta, rho, vega`. | https://developer.tastytrade.com/docs/guides/stream-market-data | tastytrade (developer docs) | undated (footer (c) 2017-2026) | medium-high | PRIMARY-READ |
| 4.3 | Caveat on 4.2: these are fields the EXAMPLE requests, not a full schema. The page does not call Greeks `volatility` "implied volatility". Treat "carries IV" as likely but not stated. | same as 4.2 | tastytrade | undated | high (that it is unstated) | PRIMARY-READ |
| 4.4 | Account requirement: you "must be a fully onboarded tastytrade customer." A username/password-only registration is rejected with `quote_streamer.customer_not_found_error`. | https://developer.tastytrade.com/docs/guides/stream-market-data | tastytrade | undated | medium-high | PRIMARY-READ |
| 4.5 | Search results: API access is included with a tastytrade brokerage account at no added charge; every account type includes API access; you register the customer profile and accept the Open API terms before the docs open. | https://tastyworks.freshdesk.com/support/solutions/articles/43000700385-tastytrade-open-api (404 when fetched; text seen only in search summary) ; https://tastytrade.com/learn/accounts/account-types/hedge-fund-accounts/ | tastytrade | undated | low-medium | SEARCH-SUMMARY-ONLY |
| 4.6 | Funding: tastytrade's funding help page says "we don't have minimum deposits for funding accounts." A third-party review lists an account minimum but the value was not shown. | https://tastytrade.com/learn/accounts/account-resources/how-to-fund/ | tastytrade | undated | low-medium | SEARCH-SUMMARY-ONLY |
| 4.7 | Market-data fee for a non-professional API user: NOT FOUND. The developer docs I read ("/docs/", "stream-market-data", "rate-limits") say nothing on fees, real-time vs delayed or pro/non-pro. A third party (TradersPost) claims the API has no market-data access; this contradicts the official docs and is disregarded. | https://developer.tastytrade.com/docs/ | tastytrade | undated | high (that it is silent) | PRIMARY-READ |

Answers for item 4:
- 25,000 subscriptions per session: CONFIRMED (4.1). A 365-contract chain needs one Quote + one Greeks + one Summary subscription per contract, roughly 1,100 subscriptions, far below the cap. This arithmetic is mine, not the vendor's.
- Market-data fee: NOT FOUND.
- Funding minimum: weak evidence of none (4.6); an onboarded, real customer account is required (4.4).
- Summary carries open interest: YES in the example frame. Greeks carries `volatility`: YES in the example frame, not called IV.

---

## 5. Webull OpenAPI "Timeout Mechanism"

| # | Claim | Source URL | Publisher | pub_date | Conf. | Class |
|---|---|---|---|---|---|---|
| 5.1 | CONFIRMED on one mirror: "The default connection timeout is 5 seconds and the read timeout is 10 seconds." Priority, highest to lowest: request object, client object, default value. | https://www.webullpay.com/api-doc/develop/advanced/timeout | webullpay.com (a Webull developer-docs mirror; ownership by Webull inferred from its identical page title and path, not verified) | undated | medium-high | PRIMARY-READ |
| 5.2 | On that same mirror, the trade-event and Quotes API subscriptions use a gRPC server-streaming connection. The page says there is currently no way to customise their timeout; it is managed by the default gRPC libraries. | same as 5.1 | webullpay.com | undated | medium | PRIMARY-READ |
| 5.3 | developer.webull.com/api-doc/develop/advanced/timeout appears in search results with the same title. A search summary of its snippet shows the precedence rule and a client example "connect 3 s, read 6 s", but states no HTTP defaults. My fetch of that URL returned text that did not contain timeouts at all, so I cannot confirm 5 s / 10 s on .com directly. A search summary also attributes MQTT defaults of connect 5 s, read 60 s to a regional page; that conflicts with 5.2 (gRPC) and is unverified. | https://developer.webull.com/api-doc/develop/advanced/timeout | Webull | undated | low | SEARCH-SUMMARY-ONLY |
| 5.4 | developer.webull.hk/api-doc/develop/advanced/timeout and the SDK file `webull/core/http/initializer/client_initializer.py` (GitHub `webull-inc/webull-openapi-python-sdk`, main) contained no timeout values when fetched. The SDK default lives in another file I did not locate. | https://developer.webull.hk/api-doc/develop/advanced/timeout ; https://raw.githubusercontent.com/webull-inc/webull-openapi-python-sdk/main/webull/core/http/initializer/client_initializer.py | Webull | undated | high (that nothing was found there) | PRIMARY-READ |

Verdict for item 5: the reported 5 s connect and 10 s read HTTP defaults are CONFIRMED on the webullpay.com mirror only. They are not yet confirmed on developer.webull.com, .hk or .co.jp, or in the SDK source.

---

## What I could not settle

1. Alpaca: the text of the OPRA agreement and the non-professional questionnaire; whether the $99 includes the OPRA non-pro fee; whether a funded (not just onboarded) live account is needed; the data-licence terms for automated personal use. The websocket quote limit conflicts between pages (1,000 vs "unlimited").
2. Massive: the Options Advanced $199 price on a Massive page (only seen in search summary and a third party); whether OPRA fees are in it; the concurrent-connection cap for the individual plan.
3. ThetaData: whether a single-person automated bot is Non-Display ($2,000 a month) or non-professional ($1.25). The vendor guide leaves it to OPRA. Also whether Standard can pull a real-time IV or greeks snapshot (Pro-badged endpoint vs silent tier table). Last, no single call gives sizes + greeks + OI.
4. tastytrade: any non-professional market-data fee; the funding minimum from a primary page I could read (the Freshdesk article 404'd); whether Greeks `volatility` is IV.
5. Webull: the 5 s / 10 s defaults on the .com and .hk pages and in the SDK source.
6. Page dates: almost every vendor page is undated. "pub_date: undated" means the page showed no date. A copyright footer is not a publication date.
7. WebFetch summarisation: every PRIMARY-READ quote passed through a small model. A decision that rests on one cell (for example ThetaData's `bid_size` field, or tastytrade's `openInterest` field) should have that cell re-read on the raw page before money is committed.

## Suggested next probes (for the caller; not done here)
- ThetaData: email or read OPRA's own Non-Display definition; ThetaData's own FAQ on "personal bot".
- Alpaca: the market-data agreement page that the dashboard shows at sign-up (needs a login, so it was off limits here).
- Massive: `https://massive.com/pricing` rendered with the Options tab selected, or `/docs/options` plan table.
- tastytrade: Open API terms page and the market-data subscriber-agreement page.
- Webull: `webull-inc/webull-openapi-python-sdk` search for `connect_timeout` in `webull/core/http/`.
