# Digest webull-r1-B: what Webull's own documents and developer reports say about option-snapshot latency

Run date and access date for every item: 2026-11-17. Researcher: assistant B. Tools: WebSearch and WebFetch only. No login, no credential, no identifier sent.

## Method notes (read first)

- WebFetch returns a summary written by a small model, not the raw page. Quotes below are quotes from that extraction. Verify the two load-bearing numbers (20 symbols, 60 vs 300 per 60 s) against the raw page before you build on them.
- WebSearch also returns a model summary. Claims that rest only on a search summary are marked "search-summary only".
- Budget overrun, stated plainly: about 23 tool calls and 13 pages fetched, against a plan of about 15 and 10. I overran to close questions 1, 3 and 4. Two fetches returned 404 and one returned the wrong page.
- Webull docs pages show no publication date. The only dated Webull source is the changelog. Where a page has no date, pub_date says "not shown".

## Answer in short

1. Max symbols per option-snapshot request is 20. Stated by Webull.
2. The rate-limit picture is split into two tiers, "Display" and "Non-Display". Options Snapshot appears only under Non-Display. Production Non-Display was raised from 60 to 300 per 60 s on 2026-10-17. The "60 per 60 s per app_key per endpoint" figure in the brief is the Display figure and the old Non-Display figure. Which tier an individual's app_key is on is NOT settled by any page I read.
3. No Webull page I read gives a latency figure, an SLA, a priority rule, or a server-capacity statement. Nothing in the docs explains slower answers in market hours.
4. The "Basic vs Premium, $3.99, 300 vs 1500 req/min, Max Symbols 100" plan table was not found on any Webull page I read. It is unverified. The Webull "Subscribe Advanced Quotes" page describes one service with no tiers.
5. The MQTT stream docs list stocks, ETFs, futures, crypto and event contracts. They do not list options. Option quotes by stream are not documented.
6. The Python SDK issue tracker has no report about timeouts, latency, option snapshots or rate limits. No later release note mentions a fix for such a thing.
7. No official Webull status page found. No document announces a latency or capacity change in Oct-Nov 2026.

## Findings

### Q1. Option snapshot endpoint, limits, entitlement

**C1. Option snapshot takes at most 20 symbols per request.**
- Claim: `GET /market-data/options/snapshots/list`; query `symbols` "maximum 20 symbols per query"; `category` must be `US_OPTION`. The endpoint is described as "a real-time option snapshot (price, change, volume, best bid/ask). US options only." Response includes Greeks, `imp_vol`, `open_interest`, `bid`, `ask`, `bid_size`, `ask_size`, `quote_time`, `last_trade_time` (epoch ms).
- Source: https://developer.webull.com/apis/docs/reference/option-snapshot.md
- Publisher: Webull (developer docs). pub_date: not shown. accessed: 2026-11-17.
- Confidence: high. Class: primary, vendor documentation.

**C2. The option-snapshot page itself states no rate limit, no latency figure and no named entitlement.**
- Claim: the page says "Rate limit: not stated", no latency, no subscription name. Its 401 example message reads "Insufficient permission".
- Source: same as C1. Confidence: medium-high (absence in one page). Class: primary, absence.

**C3. Rate limits are split Display vs Non-Display; options sit only in Non-Display.**
- Claim: the Rate Limits page lists, as sandbox / production:
  - Market Data, Display: stock quotes (Snapshot, Historical Bars, Tick, Quotes Depth), screeners, instruments, event-contract quotes, Streaming Subscribe/Unsubscribe: 30 / 60 per 60 s.
  - Market Data, Non-Display: "Options: Tick, Snapshot, Historical Bars" and stock, futures, crypto, event, streaming, news, screeners, watchlist, fundamentals: 30 / 300 per 60 s.
  - Trading API instruments incl. Option Contracts: 30 / 60 per 60 s.
  - Rules: counters are per endpoint; most endpoints count per `app_key`; over the limit returns HTTP 429, "no partial processing occurs"; "Repeatedly exceeding rate limits may result in temporary IP-level blocking."
  - The Display table, as extracted, has no options row.
- Source: https://developer.webull.com/apis/docs/rate-limits
- Publisher: Webull. pub_date: not shown (changelog says the page was added 2026-08-14). accessed: 2026-11-17.
- Confidence: medium-high (small-model restructuring, not verbatim). Class: primary, vendor documentation.

**C4. Non-Display production limit raised 60 to 300 per 60 s on 2026-10-17.**
- Claim: changelog entry 2026-10-17: "Production rate limit for all Non-Display Solution (for Retail/Buy-side Inst) endpoints raised to 300/60s." Table row: raised "from 60/60s to 300/60s".
- Source: https://developer.webull.com/apis/docs/changelog/
- Publisher: Webull. pub_date: 2026-10-17 (entry date). accessed: 2026-11-17.
- Confidence: high for the date and the number. Medium for the label. A search summary of the same changelog quoted the label as "(for Sell-side Inst)". The two readings conflict. I did not resolve it.
- Class: primary, vendor changelog.
- Bearing: the bot's own cap of 60 per 60 s (an earlier audit quoted the old figure) may now be stale IF the app_key is Non-Display. Latency, not 429, is the observed fault, so a higher limit does not by itself fix it.

**C5. The Display tier and the option endpoints are recent in the docs.**
- Claim: changelog 2026-05-30: "Added Client-To-Server auth endpoints and a Display Solution tier with streaming Subscribe/Unsubscribe. Added Option Tick, Option Snapshot, and Option Historical Bars." This is the date the docs were added, not proof of the date the service launched.
- Source: https://developer.webull.com/apis/docs/changelog/ . pub_date 2026-05-30. accessed 2026-11-17. Confidence: medium. Class: primary.

**C6. FAQ states one HTTP figure that does not match the Rate Limits page.**
- Claim: Market Data FAQ Q4: "The Data API (HTTP) has a rate limit of 300 requests per 60 seconds." Streaming subscribe/unsubscribe: no limit. The Rate Limits page lists a limit for streaming subscribe (60 Display, 300 Non-Display). The FAQ is older text or simplified. Treat the Rate Limits page plus changelog as newer.
- Source: https://developer.webull.com/apis/docs/market-data-api/faq.md . pub_date not shown. accessed 2026-11-17. Confidence: medium. Class: primary, internally inconsistent.

**C7. Entitlement for options is "OPRA Real-Time Non-display"; the subscription is separate for OpenAPI.**
- Claim: Market Data overview permissions table: "Subscribe Nasdaq Basic (Level 1) or Nasdaq Totalview (Level 2) for Non-Display OpenAPI usage" for stocks and ETFs; options need "Subscribe OPRA Real-Time Non-display for options last sale and quotation". Subscriptions bought in the Webull app or desktop do not carry over to OpenAPI. Sandbox gives "15-minute delayed data" by default. Level 1 and Level 2 data work on one device at a time. Crypto and event contracts need no extra subscription.
- Source: https://developer.webull.com/apis/docs/market-data-api/overview.md . pub_date not shown. accessed 2026-11-17.
- Confidence: medium-high. Class: primary.
- Gap: no page says what an INDIVIDUAL gets by default for options in production, or whether the individual path is "real-time OPRA" or delayed. The snapshot page says "real-time". The overview says an OPRA Real-Time Non-display subscription is needed. These two together suggest real-time requires the paid entitlement. That is an inference, not a Webull statement.

### Q2. Plans: Basic vs Premium

**C8. The plan table in the brief was not found.**
- Claim: Webull's "Subscribe Advanced Quotes" page describes one "OpenAPI Advanced Market Data Subscription Service" (tick-by-tick, depth, order queues, time-and-sales). It lists no tiers, no price, no rate limit, no connection count and no Max Symbols. It says OpenAPI needs its own subscription and app-bought subscriptions do not apply. The marketing page https://www.webull.com/open-api has no price table either; it links to webull.com/pricing, which I did not fetch.
- Source: https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes.md ; https://www.webull.com/open-api . pub_date not shown. accessed 2026-11-17.
- Confidence: medium-high that these pages do not hold the table. It may exist elsewhere (webull.com/pricing, the Advanced Quotes Center after login).
- Class: primary, absence.
- Result for the questions asked: "what changes between Basic and Premium", "Max Symbols 100 per connection or total", "does Premium change latency or priority": NOT EVIDENCED this run. Treat the brief's plan table as an unverified belief. Do not use it in the decision until a Webull page is found.
- Related, from a search summary only (not fetched): regional Webull docs name "Nasdaq Basic (free)" and "Nasdaq Totalview" for US stocks. The word "Basic" in Webull's own text is the Nasdaq Basic entitlement, not obviously a plan name. This may be the source of the brief's "Basic".

**C9. No Webull page read says that any paid tier changes latency, priority or server capacity.**
- Claim: absence across overview, data-api, faq, about, subscribe-quotes, changelog, option-snapshot, rate-limits, marketing page.
- Confidence: medium (I did not read the whole site). Class: primary, absence.

### Q3. Streaming

**C10. The documented MQTT stream does not list options.**
- Claim: Data Streaming API page, US categories: "Stocks, ETFs, Futures, Crypto, Event Contracts". `US_OPTION` is not mentioned. Protocol: MQTT v3.1.1 over TCP or WebSocket. "Each App Key supports a maximum of 5 concurrent connections" (error 105 beyond). "The server pushes messages at a maximum rate of 3 times per second per connection." No per-connection or per-app symbol cap stated on this page. Subscribe and Unsubscribe go through HTTP endpoints. The page says the Webull SDK "handles MQTT connection, authentication, and message parsing automatically"; Python is implied (it lists the Eclipse Paho Python client for manual use) but the page does not name Python for the SDK.
- Source: https://developer.webull.com/apis/docs/market-data-api/data-streaming-api.md . pub_date not shown. accessed 2026-11-17.
- Confidence: medium-high for "options not listed". Class: primary.
- Bearing: if options are not streamable, a stream cannot replace snapshot polling for the option chain. Not proven: a stream for options might exist but be undocumented. Also note the 3 messages per second per connection ceiling.
- Weak related signals: SDK release 2.0.15 (25 Jul) "Add option event subscribe" is most likely order/trade events, not quotes (unverified). Regional (Hong Kong) docs, per a search summary, add "OPRA Real-Time for options" to the permissions list.

**C11. FAQ on MQTT.** MQTT subscriptions are not restored after a disconnect; call Subscribe again (search-summary and FAQ extraction agree). Test broker host `data-api.sandbox.webull.com:1883` is sandbox only. Source: https://developer.webull.com/apis/docs/market-data-api/faq.md . Confidence: medium. Class: primary.

### Q4. Developer reports

**C12. The official Python SDK issue tracker holds no report about slow responses, timeouts, option snapshots or rate limits.**
- Claim: repository `webull-inc/webull-openapi-python-sdk`, issue list read (20 issues: 18 open, 2 closed). Titles, with open dates:
  - #23 "Please permit patched cryptography on Python 3.12/3.13" (7 Nov 2026, open)
  - #22 multi-leg option strategies for SG (4 Nov 2026, open)
  - #20 Thai market request (27 Sep), #19 multiple portfolios (27 Sep), #16 screeners via API (4 Aug)
  - #17 "DataStreamingClient routes to production despite sandbox config (401 UNAUTHORIZED)" (27 Aug, open)
  - #15 "QuotesClient TLS handshake fails against documented WSS endpoint..." (29 Jul, open); the extraction says a gRPC token-refresh leg was intermittently UNAVAILABLE
  - #13 "No ORDER_STATUS_CHANGED events pushed despite access token NORMAL + SubscribeSuccess..." (24 Jul, open)
  - #14 option assignments (24 Jul), #12 Funding, #11, #10 "Tradetmus@marketprice-all" (17 Jul, unclear)
  - #9 "Get Account Cash Activities returning empty list in production" (closed 6 Aug)
  - #8 OAuth for gRPC trade events (3 Jun), #7 "Order History Endpoint Returns 404 Not Found" (14 May), #6 paper trading (13 May), #5 docs lack SDK samples (closed 9 May), #4 V3 combo order sample (12 Apr), #2 TP/SL for bought option (6 Feb), #1 order history pagination (26 Jan 2026)
- Source: https://github.com/webull-inc/webull-openapi-python-sdk/issues?q=is%3Aissue
- Publisher: GitHub / Webull. pub_date: per issue, above. accessed 2026-11-17.
- Confidence: medium (I read titles only, not issue bodies; the list had no labels). Class: primary, absence.
- Observation (inference): 18 of 20 issues are still open. Maintainer response time looks slow. Do not expect a vendor fix to come from this tracker.

**C13. Release history has no note about timeouts, retries, HTTP client or option snapshot.**
- Claim: latest 3.0.4 dated "19 Oct" (year not shown on the page; I assume 2026) "add market data api and start_time and end_time for bars/list"; 3.0.1 (16 Sep); 3.0.0 (8 Sep) pagination changes; 2.0.19 (31 Aug); 2.0.15 (25 Jul) "Add option event subscribe". Only commit titles were shown.
- Source: https://github.com/webull-inc/webull-openapi-python-sdk/releases . accessed 2026-11-17. Confidence: medium. Class: primary.
- Result: no evidence that any latency or timeout complaint was fixed in a later version, because I found no such complaint.

**C14. SDK default timeouts (search-summary only, NOT verified).**
- Claim: Webull's "Timeout Mechanism" page reportedly gives HTTP default connect timeout 5 s and read timeout 10 s, overridable at client level and at request level (request level wins). MQTT stream read timeout default 60 s. My direct fetch of `https://developer.webull.com/api-doc/develop/advanced/timeout` returned the Welcome page, so I could not confirm.
- Source (unfetched): https://developer.webull.com/api-doc/develop/advanced/timeout (same page also listed for .hk and .co.jp hosts).
- Confidence: low-medium. Class: primary (unverified read).
- Bearing: if confirmed, the bot's 3.0 s timeout is its own choice, below the SDK default of 10 s. The measured p90 of 2.6-3.6 s is under 10 s. This bears on the choice "code fix" but is a lead until verified.

**C15. Community anecdotes.**
- Claim: one search snippet (StatusGator, a third-party outage tracker for Webull the consumer service) lists a user report "Option data lagging or frozen all day so far on October 1, 2026". Another snippet lists an undated incident "Options trading and pricing not updating". These are about the Webull consumer platform, not OpenAPI.
- Source: https://statusgator.com/services/webull (snippet only; page not fetched). pub_date: 2026-10-01 (as quoted). accessed 2026-11-17.
- Confidence: low. Class: anecdote, single report. Not a pattern. No Reddit, Discord or forum post about OpenAPI option-snapshot slowness turned up in two searches.

### Q5. Region, status, incidents, announced changes

**C16. No document names the API server location.** The docs give HTTPS and sandbox hosts only (`api.sandbox.webull.com`, `data-api.sandbox.webull.com`; sandbox hosts moved to `*.sandbox.webull.com` on 2026-07-08 per the changelog). No production host region, no cloud region, no CDN statement was found. Source: changelog, faq, about-open-api. Confidence: medium. Class: primary, absence.

**C17. No official Webull status page found.** The `llms.txt` index of the developer site lists no status page. Third-party trackers (StatusGator, Entireweb) gave conflicting, undated summaries; one Entireweb snapshot is dated 29 Jul 2026 and shows no outage. Sources: https://developer.webull.com/apis/llms.txt ; https://www.entireweb.com/status/webull (snippet). Confidence: medium. Class: absence plus anecdote.

**C18. Announced changes, Oct-Nov 2026, from the changelog.** None addresses latency or capacity. Entries that touch market data:
- 2026-10-17 Non-Display limit to 300 per 60 s; 11 endpoints added; option historical bars got `start_time`/`end_time`.
- 2026-10-24 List Structured Targets; 2026-10-31 query range limits (180 days minute bars, 5 years daily bars, 180 days footprints).
- 2026-11-07 Enumerations page; tick, snapshot, depth, NOII field descriptions updated.
- 2026-11-14 and 2026-11-16: Broker and FAQ edits, no market-data change.
- Source: https://developer.webull.com/apis/docs/changelog/ . accessed 2026-11-17. Confidence: medium-high. Class: primary.

## Bearing on the decision (inference, labelled as such)

- The documents give no reason for the in-session slowdown. They are silent on latency, SLA and capacity. The slowdown is therefore an observation to measure, not a documented limit.
- Rate limit is not the cause on the evidence: no 429 seen. The 17 Oct raise to 300 per 60 s only matters if the app_key is Non-Display. That tier question is the one open item with a possible cheap payoff. Ask Webull support or read the dashboard, not the docs.
- "Upgrade the Webull plan" cannot be assessed: no Webull page shows the plan table, and no page says a paid tier changes latency or priority.
- "Use the stream instead": options are not in the documented MQTT categories. Do not plan on it.
- Code-fix options hold up on documents alone: 20 symbols is the cap per request; the SDK default read timeout is reportedly 10 s (unverified); the bot's 3.0 s is its own setting.

## Leads worth chasing

1. Find the real plan or pricing page: fetch https://www.webull.com/pricing and any "OpenAPI market data" page on webull.com. Check the Basic/Premium table, "Max Symbols 100", "1500 req/min".
2. Settle the tier label: re-read the 2026-10-17 changelog entry raw. Is Non-Display "for Retail/Buy-side" or "Sell-side"? Does an individual app_key get Display (60/60 s, no options row) or Non-Display (300/60 s, options)? Ask Webull API support.
3. Verify C14: fetch the timeout page through the .hk or .co.jp mirror (`developer.webull.hk/api-doc/develop/advanced/timeout`), which a search listed.
4. Open the bodies of SDK issues #15 (TLS, UNAVAILABLE), #13, #10 and #17. Check the sibling repo `webull-inc/openapi-python-sdk` and any Java or Node SDK repos for latency reports.
5. Try Reddit and forum searches with `site:reddit.com` (r/webull, r/algotrading) and Webull community forum, with the words "openapi", "snapshot", "timeout".
6. Regional docs (JP, HK) were quoted by search summaries with option limits of 60 per minute for snapshot and tick. Check whether regional docs lag the .com docs or describe different services.
7. Own measurement (not research): time one request with 1 symbol and one with 20 symbols, in and out of session, from the bot and from a second network. This separates per-symbol cost from queueing.

## Looked for and not found

- Any Webull statement of latency, SLA, priority, or server capacity.
- The Basic/Premium plan table, price $3.99, "Max Symbols 100", "1500 req/min".
- Production API host region or location.
- An official Webull status page or incident history.
- Any GitHub issue, Reddit or Discord post about OpenAPI option-snapshot slowness, ReadTimeout, or in-session degradation (two independent reports: zero found).
- Any statement that option quotes are available by MQTT or WebSocket.
- Any Webull statement of what an individual (non-institution) gets for options: real-time OPRA or delayed.
- Release notes that fix a timeout or latency problem.

## Sources read (fetched)

1. https://developer.webull.com/apis/docs/rate-limits
2. https://developer.webull.com/apis/docs/changelog/
3. https://developer.webull.com/apis/llms.txt (index)
4. https://developer.webull.com/apis/docs/reference/option-snapshot.md
5. https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes.md
6. https://developer.webull.com/apis/docs/market-data-api/data-streaming-api.md
7. https://developer.webull.com/apis/docs/market-data-api/faq.md
8. https://developer.webull.com/apis/docs/market-data-api/data-api.md
9. https://developer.webull.com/apis/docs/market-data-api/overview.md
10. https://developer.webull.com/apis/docs/about-open-api
11. https://www.webull.com/open-api
12. https://github.com/webull-inc/webull-openapi-python-sdk/issues?q=is%3Aissue
13. https://github.com/webull-inc/webull-openapi-python-sdk/releases

Fetch failures: `/apis/docs/market-data-api/subscribe-to-market-data` (404), `/apis/docs/reference/option-market-data` on .com and .co.jp (404), `/api-doc/develop/advanced/timeout` (returned the Welcome page). No robots.txt block was met. I did not fetch StatusGator or Entireweb pages; their content came from search snippets only.
