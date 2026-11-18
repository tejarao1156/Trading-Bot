# Digest brokers-r1-C: broker APIs as a TSLA option-data source

Run: 2026-11-17 (accessed date for every claim below). Method: choose between candidates. Scope: DATA only; Webull stays the order venue.

## 0. How to read this digest

Evidence classes used:

- **primary-read**: I fetched the vendor's own page this run and read the extracted text. Note: the fetch tool returns a small-model extraction, not raw HTML. I did not see the raw page.
- **secondary-search**: the search tool returned a synthesized summary that cites a page. I could not open that page myself (HTTP 403 or 404 to my fetcher). Treat as a lead with medium confidence at best.
- **third-party**: a source that is not the vendor.
- **unverified belief**: from training data. Stated only so a later run can test it. Not a finding.

Effort: about 26 tool calls (budget was about 18). Reason: six primary pages answered 403 or 404 to the fetcher (IBKR pricing and pacing pages, Tradier docs.tradier.com pages, IBKR support FAQ). Pages read successfully: 8 (limit was 12). No login, no key, no credential, no personal identifier in any query.

## 1. Comparison table

Legend: P = primary-read, S = secondary-search (not opened), T = third-party, U = unverified belief, NR = not retrieved.

| Gate or preference | Alpaca (Algo Trader Plus) | Tradier Brokerage | Interactive Brokers (TWS API / Client Portal Web API) | tastytrade (DXLink + REST) | Schwab Trader API |
|---|---|---|---|---|---|
| Real-time OPRA quotes, non-professional individual | Yes for the OPRA feed on the $99/month plan (P: C1, C2). Not stated whether the plan accepts non-professionals. The docs say OPRA is used only if the account has a real-time subscription AND "has signed the OPRA agreement" (P: C4). | "Real-time data for all Tradier Brokerage account holders" (S: C9). I could not open the page. Sandbox is delayed 15 min (S: C9). | Yes. Non-pro OPRA is $1.50/month, waived at over $20 commissions in a month (S: C13). Not read on the page itself (403). | REST quotes are "live" in production, no delayed REST quotes. Needs a funded account (P: C15). Streaming needs a fully onboarded customer (P: C16). OPRA or non-pro wording not on the pages. | NR. No primary or usable source found. |
| Account and funding minimum | Alpaca account. Funding minimum NR. Plan bought on the Trading API side (P: C1). | Tradier Brokerage minimum $0 (P: C10). | IBKR account. Funding minimum NR. One table lists $500 for individuals, unclear if it applies to data (S: C14). | Funded tastytrade account. Minimum NR. | Schwab brokerage account plus developer app. NR. |
| Market-data fee, monthly cost | $99 Algo Trader Plus for OPRA (P: C1, C3: two independent pages agree). Free Basic = indicative feed only (P: C1, C3). | Plans $0 / $10 / $35 for Lite / Pro / Pro Plus, API in all three. The page does not say what data each plan includes (P: C10). A third-party list says a $10 "API Developer" plan includes real-time data (T: C11, weak). | OPRA $1.50 (waived over $20 commissions). Quote Booster $30 per pack, +100 lines each (S: C13). | The market-data page states no fee (P: C15). Absence of a fee on the page is not proof of free. | NR. |
| Chain endpoint and contracts per request | `GET /v1beta1/options/snapshots/{underlying}`. `limit` default 100, max 1000 data points per page. Filters: type, strike gte/lte, expiration gte/lte, updated_since. One page can hold a full 365-contract TSLA chain (P: C4). | Chain endpoint: not read. | Web API snapshot: 100 conids per query, 50 fields (S: C17). TWS API: one line per contract (P: C6). | REST `GET /market-data/by-type`: max 100 symbols per request across all types (P: C15). | NR. |
| Streaming and symbol limits | WebSocket `wss://stream.data.alpaca.markets/v1beta1/{feed}`, msgpack only, quotes and trades. Wildcard `*` refused for option quotes. Docs table: 1,000 option quotes on Algo Trader Plus, 200 on Basic (P: C2, C1). The marketing page says "unlimited symbols" for a general stream and does not break out options (P: C3). The docs figure is the specific one. | Streaming not confirmed. A third-party integration says Tradier streaming is unavailable "due to exchange restrictions related to delayed data" (T/S: C12). | TWS API: default 100 simultaneous lines, raisable by boosters or by equity and commissions (P: C6, deprecated 2016 page; S: C13). | DXLink: 5 concurrent sessions, 25,000 subscriptions per session, 10,000 subscription changes/min. Events: Quote, Trade, Summary, Greeks, TimeAndSale, Profile, Candle (P: C16). | One streamer connection per user. `LEVELONE_OPTIONS` service exists. Symbol cap exists, number NR (T: C20, Scribd copy of the guide). |
| Rate limits | Basic 200/min. Algo Trader Plus 10,000/min (P: C1). The marketing page says "unlimited" for the plus plan (P: C3). Conflict: use the docs figure. 429 with X-RateLimit headers (P: C4). | 120/min for market data in production, 60/min in sandbox, per token, per minute (S: C9 from docs.tradier.com/docs/rate-limiting). I could not open it (404 to fetcher). | Web API: snapshot 10 req/s. Global 50 req/s per username, 10 req/s via the CP Gateway tool. 429 on breach (S: C17). Older page said global 10 req/s. | A 429 means back off. No numbers on the pages I read (P: C15, C16). | 120 calls/min overall (T: C18, a client library's notes). TD Ameritrade-era precedent only. |
| Greeks, IV, OI | Greeks (delta, gamma, theta, vega, rho) and IV, computed with Black-Scholes. Open interest not in the schema I read (P: C4). Alpaca computes these, they are not vendor-OPRA values. | Not read this run. | Not read this run. | Greeks event exists in DXLink (P: C16). IV and OI: the page does not say whether Summary carries OI. | NR. |
| Python SDK | NR for this run. Docs say "SDKs handle msgpack automatically" (P: C2). Which SDK and its upkeep: NR. | Community clients appear in search (a .NET wiki, awesome.ecosyste.ms entries). Upkeep NR. | NR for this run. | Community `tastytrade` package (tastyware) appears in search with readthedocs pages. Official SDK seen is JavaScript, `@tastytrade/api` 7.0.2 (T: C19). Upkeep NR. | Community clients seen only in Rust and JS (T: C18, C20). Python NR. |
| Terms on automated personal use | NR | NR | NR | NR | NR |
| Latency and reliability evidence | None retrieved | None retrieved | None retrieved | None retrieved | None retrieved |
| Quick to integrate (judgement from the retrieved evidence only) | High: one REST call per chain, filters, one key pair, plain WebSocket. | Medium: plain HTTP, 120/min is enough for several expirations a minute if the per-expiration chain call holds (U). | Low to medium: line cap of 100 is below 365, gateway or TWS process needed (U for the gateway need). | Medium: token plus DXLink handshake, 24 h quote token, keepalive every 30 s (P: C16). | Low: evidence gap too large to score. |

## 2. Findings as claims

Format: {claim, source URL, publisher, pub_date, accessed, confidence, class}. "pub_date: none shown" means the page carried no date except a copyright range.

### Alpaca

**C1**
- claim: Options data on the Trading API is the free Indicative Pricing Feed on Basic and the OPRA feed on Algo Trader Plus at $99/month. Historical-call rate limits: Basic 200/min, Algo Trader Plus 10,000/min. WebSocket option quote limits: Basic 200, Algo Trader Plus 1,000. Broker API options add-on is $1,000/month on lower tiers.
- source: https://docs.alpaca.markets/docs/about-market-data-api
- publisher: Alpaca (docs)
- pub_date: page states "updated October 6, 2026" (per the extraction)
- accessed: 2026-11-17
- confidence: high on the numbers (two pages agree on $99; see C3), medium on the WebSocket cell (conflicts with C3 wording)
- class: primary-read

**C2**
- claim: The option stream is `wss://stream.data.alpaca.markets/v1beta1/{feed}`, feed is `indicative` or `opra`. A feed the subscription lacks fails at authentication. Encoding is MessagePack only (HTTP 412 otherwise). Channels: trades and quotes. Subscribing to `*` for option quotes is refused (413). The page does not state max symbols per connection or connections per account.
- source: https://docs.alpaca.markets/docs/real-time-option-data
- publisher: Alpaca (docs)
- pub_date: none shown
- accessed: 2026-11-17
- confidence: high
- class: primary-read

**C3**
- claim: Alpaca's marketing data page lists Algo Trader Plus at $99/month with real-time US options (OPRA), and Basic as "Yes, indicative". It lists general WebSocket limits of 30 symbols (free) and unlimited (plus), and API calls 200/min (free) and "unlimited" (plus), with a headline of "up to 10,000 API calls/min". The page does not say if non-professionals qualify. This is the second independent source for the $99 figure. It disagrees with C1 on "unlimited": C1 is more specific to options and is preferred.
- source: https://alpaca.markets/data
- publisher: Alpaca (marketing)
- pub_date: none shown (copyright 2026)
- accessed: 2026-11-17
- confidence: high for $99, low for the "unlimited" cells
- class: primary-read

**C4**
- claim: The option chain endpoint is `GET /v1beta1/options/snapshots/{underlying_symbol}`. `limit` default 100, max 1000, counts total data points. Filters: `type`, `strike_price_gte/lte`, `expiration_date`, `expiration_date_gte/lte`, `root_symbol`, `updated_since`; pagination by `page_token`. Each contract returns latestQuote (bid, bid size, ask, ask size, exchanges, condition, timestamp), latestTrade, greeks and impliedVolatility (Black-Scholes), plus bars. Open interest is not mentioned. `opra` is the official feed; `indicative` is "a free feed where trades are delayed and quotes are modified". The feed defaults to `opra` only if the account has a real-time subscription and has signed the OPRA agreement, else `indicative`. A 403 means the subscription does not cover the data.
- source: https://docs.alpaca.markets/reference/optionchain
- publisher: Alpaca (API reference)
- pub_date: none shown
- accessed: 2026-11-17
- confidence: high
- class: primary-read
- note: "quotes are modified" on the free feed means the free tier fails the real-quote gate. Whether the Black-Scholes greeks match what the bot needs is a design question for the caller.

### Tradier

**C9**
- claim: Production market data is limited to 120 requests/min and sandbox to 60/min, per access token, counted by the minute. The market-data category covers /markets resources (option chains sit there). Real-time data is available to all Tradier Brokerage account holders for US stocks and options. Delayed data is 15 minutes. The sandbox is delayed.
- source: https://docs.tradier.com/docs/rate-limiting and https://docs.tradier.com/docs/market-data (both reported by the search tool). My own fetch of both returned a 404 page every time, so I did not read them.
- publisher: Tradier (docs)
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: medium
- class: secondary-search
- note: a 2014 forum post, also seen via search, quotes the same 120/min and says Tradier extended limits for some uses. Old. Treat the extension policy as unconfirmed.

**C10**
- claim: Tradier individual plans: Lite $0/month, Pro $10/month, Pro Plus $35/month. API access is included in all three. Tradier Brokerage account minimum is $0. Equity and ETF option commission is $0.35 per contract (Lite) and $0.00 (Pro, Pro Plus). The page does not say whether real-time data or streaming is included in any plan.
- source: https://tradier.com/individuals/pricing
- publisher: Tradier
- pub_date: none shown (copyright 2026; a fee table carries 1 Oct to 31 Dec 2026 entries)
- accessed: 2026-11-17
- confidence: high for the figures read, none for the data inclusion question
- class: primary-read

**C11**
- claim: A third-party site lists an "API Developer" plan at $10/month with real-time data included. The listing is not on Tradier's own pricing page as I read it, so it is not corroborated.
- source: surfaced by search from a third-party site (apis.io and apispine.com were in the result set)
- publisher: third party
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: low
- class: third-party

**C12**
- claim: QuantConnect's Tradier integration page says streaming Tradier data is unavailable "due to exchange restrictions related to delayed data". This may be QuantConnect's own limit, not Tradier's.
- source: https://www.quantconnect.com/docs/v2/cloud-platform/live-trading/brokerages/tradier.md (reported by the search tool)
- publisher: QuantConnect
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: low
- class: third-party and secondary-search

### Interactive Brokers

**C13**
- claim: The OPRA package costs $1.50/month for non-professionals, waived if the user generates over $20 commission in a month. Professional is $32.75/month. A Canadian pricing table also lists OPRA Top of Book (L1) at USD 1.50 with a USD 20.00 waiver. Another IBKR page lists a different bundle (US Equity and Options Add-On Streaming Bundle) waived at USD 30 commissions: do not mix them up. Quote Booster packs: USD 30 per pack, +100 simultaneous L1 quotes, up to 10 packs per account. Default is 100 concurrent lines. Line allowance grows with commissions or equity.
- source: https://www.interactivebrokers.com/support/faq/content/market-data-package-need-see-35797042 and https://www.interactivebrokers.ca/en/pricing/research-news-marketdata.php (both reported by the search tool. My fetch of both returned 403.)
- publisher: Interactive Brokers
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: medium
- class: secondary-search
- note: the same search says one regional page may differ from another. Check the page for the account's jurisdiction.

**C14**
- claim: A research-platform table lists USD 500 for individual accounts. It is unclear whether that is a market-data minimum. No clear general account minimum for OPRA was found.
- source: search summary of https://www.interactivebrokers.com/en/trading/research_platform.php
- publisher: Interactive Brokers
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: low
- class: secondary-search

**C6**
- claim: In the TWS API each active real-time top-of-book request uses one market data line. Market depth and real-time bars also count. The default is 100 lines. More come from quote booster packs or more equity and commissions. The page is marked deprecated and points to IBKR Campus.
- source: https://interactivebrokers.github.io/tws-api/market_data.html
- publisher: Interactive Brokers (GitHub Pages mirror of the old TWS API docs)
- pub_date: copyright 2016, deprecated
- accessed: 2026-11-17
- confidence: medium (old page, but it agrees with the search summary in C13)
- class: primary-read

**C17**
- claim: Client Portal Web API: `/iserver/marketdata/snapshot` is limited to 10 requests/s. The `conids` parameter is capped at 100 per query with at most 50 fields. A global limit of 50 requests/s per authenticated username applies, and 10 requests/s for the CP Gateway tool. Breach returns 429. A third-party mirror says violating IPs may be penalized for 10 minutes. An older page gave a global 10 req/s: the sources disagree, so the current figure needs a direct read. No source addressed option-chain pacing.
- source: https://www.interactivebrokers.com/docs/web-api/trading/usage-and-availability/pacing-limitations (my fetch returned 403) and the changelog at https://www.interactivebrokers.com/docs/web-api/changelog/2025/12/10 (reported by the search tool)
- publisher: Interactive Brokers
- pub_date: changelog entry URL carries 2025-12-10
- accessed: 2026-11-17
- confidence: medium
- class: secondary-search

### Schwab

**C18**
- claim: A Schwab client library's configuration notes say the overall Schwab API limit is 120 calls/min (HTTP 429 beyond it), with orders capped separately at 120/min. TD Ameritrade-era documentation, quoted in a community project, said private non-commercial apps were limited to 120 requests/min on all APIs except Accounts and Trading. Users report the limit resets each minute, not on a rolling basis. Nothing found on whether chains or real-time quotes sit under a different limit.
- source: https://github.kxpsado.workers.dev/slimandslam/schwab-client-js/blob/main/docs/SchwabConfig.md and https://github.hscsec.cn/alexgolec/tda-api/wiki/TD-Ameritrade-Request-Limit-Details (both mirrors or community pages, reported by the search tool)
- publisher: community developers
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: low
- class: third-party and secondary-search

**C20**
- claim: A copy of the Schwab Streamer Guide lists LEVELONE_OPTIONS as a Level 1 Options service, allows a maximum of 1 streamer connection per user, and has a REACHED_SYMBOL_LIMIT response code (number not in the snippet). Community SDKs found were Rust and JS.
- source: https://www.scribd.com/document/756325334/Schwab-Trader-API-Streamer-Guide (reported by the search tool, not opened)
- publisher: Scribd upload of a Schwab document
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: low
- class: third-party and secondary-search

### tastytrade

**C15**
- claim: REST market data is "available to funded account holders". Production REST quotes are live: no REST endpoint gives delayed quotes. The main endpoint is `GET /market-data/by-type` and covers equities, equity options, futures and others. Each request is capped at 100 symbols across all instrument-type parameters. The sandbox returns 502 for these routes. The page states no fee, no option-chain or greeks endpoint, and no numeric rate limit (a 429 means back off).
- source: https://developer.tastytrade.com/docs/concepts/market-data/
- publisher: tastytrade (developer docs)
- pub_date: none shown (copyright range 2017 to 2026)
- accessed: 2026-11-17
- confidence: high for what the page says, low for the fee question (silence)
- class: primary-read

**C16**
- claim: DXLink: quote tokens expire after 24 hours. Up to 5 concurrent sessions. 25,000 subscriptions per session (100 each for Candle, Order, Series), and 10,000 subscription changes per minute. Events: Quote, Trade, Summary, Greeks, TimeAndSale, Profile, Candle. Which types arrive "depends on the feed and the token you connect with". A fully onboarded tastytrade customer is required: registration with username and password alone fails with `quote_streamer.customer_not_found_error`. The connection closes after 60 s without KEEPALIVE (send about every 30 s). The page does not say whether Summary carries open interest.
- source: https://developer.tastytrade.com/docs/concepts/streaming/
- publisher: tastytrade (developer docs)
- pub_date: none shown (copyright range 2017 to 2026)
- accessed: 2026-11-17
- confidence: high
- class: primary-read
- arithmetic (mine): 365 contracts times 3 event types (Quote, Greeks, Summary) is about 1,100 subscriptions, far below 25,000.

**C19**
- claim: Search results list a community Python library (`tastytrade` by tastyware, with readthedocs pages) and an official JavaScript SDK (`@tastytrade/api` 7.0.2 on jsDelivr). The search tool also reported "US equity options ... market data is available for streaming once again" on an undated tastytrade docs page, which hints at a past outage. Undated, so no weight.
- source: https://awesome.ecosyste.ms/projects/github.com%2Ftastyware%2Ftastytrade and https://cdn.jsdelivr.net/npm/@tastytrade/api@7.0.2/README.md (listed by search, not opened)
- publisher: ecosyste.ms, jsDelivr
- pub_date: none retrieved
- accessed: 2026-11-17
- confidence: low
- class: third-party and secondary-search

### Unverified beliefs (training data, not evidence; for a later run to test)

- U1: Tradier's chain endpoint returns a full expiration with a `greeks=true` option, and includes open interest and IV fields.
- U2: Schwab Trader API needs an approved developer app, and its refresh token expires after about 7 days, which needs a human re-login.
- U3: IBKR's TWS and Client Portal APIs need a running local gateway or TWS process, and the first snapshot call for a contract can return empty.
- U4: dxFeed's Summary event carries open interest.

## 3. Reading the table: what the evidence supports (and does not)

1. **Alpaca Algo Trader Plus is the only candidate whose every cell I could read on a primary page.** Price $99/month (two pages), one REST call returns a whole 365-contract chain (limit 1000 per page), 10,000 calls/min, 1,000 option quotes on the WebSocket, bid and ask with sizes, greeks, IV. The gaps are: non-professional eligibility is not stated (only "signed the OPRA agreement"); open interest is not in the snapshot schema; the greeks are Alpaca's Black-Scholes values; and no latency number.
2. **tastytrade is the strongest streaming fit on paper** (25,000 subscriptions per session, 5 sessions) with no market-data fee stated, but needs a funded account and the page is silent on fees, OI and terms.
3. **Tradier is the cheapest on the evidence** ($0 minimum, plans $0 to $35, API in all) but real-time inclusion and the 120/min limit rest on pages I could not read, and streaming is doubtful (third-party).
4. **IBKR is the only one with an explicit non-pro OPRA price** ($1.50/month, waived over $20 commissions; secondary) but the 100-line default is below 365 contracts, so it needs boosters or a larger account. A second brokerage account would be needed while Webull stays the order venue.
5. **Schwab cannot be scored.** Nothing primary was reachable.

Which cells decide between the top two (Alpaca vs tastytrade, with Tradier close): non-pro eligibility for Alpaca OPRA, tastytrade market-data fee and funding minimum, open interest on both, and a measured latency for each. None is settled.

## 4. Cuts

| Item | Cut? | Why |
|---|---|---|
| Alpaca Basic (free, indicative) | Cut | Fails the real-quote gate: docs say indicative "quotes are modified" and trades delayed (C4). Also only 200 option quote subscriptions (C1). |
| Alpaca Broker API options add-on ($1,000/month) | Cut | Not usable by one individual and far above the cost preference (C1). |
| Schwab Trader API | Not cut, held as unscored | No primary evidence for any gate. Cannot pass or fail it on retrieved evidence. |
| Tradier | Not cut | Streaming doubt is third-party (C12). REST at 120/min may be enough for a once-a-minute chain (U1 needed to confirm the per-expiration chain call). |
| IBKR | Not cut | Fits the data gates on secondary evidence, but a weak fit on quick integration, line cap and the second account. |
| Additional broker | None added | Search did not surface a credible extra broker with evidence. |

## 5. Leads

- Tradier docs fetch returned 404 for every docs.tradier.com path while the search tool could read them. A different fetch route (raw .md via the `llms.txt` list, a cached copy, or a browser) may read: rate limits, chains endpoint, streaming, OI.
- IBKR pages are bot-blocked (403) for the fetcher. Read the IBKR Campus market-data and pacing pages by another route. Confirm the OPRA price, waiver and line allowance for the account's jurisdiction.
- tastytrade: read the Rate Limits and Backoff guide, the streaming rate-limit section, the release notes, and a page on fees and funding. Test whether Summary carries OI (U4).
- Alpaca: find the OPRA agreement flow (professional vs non-professional questionnaire) and any "market data agreement" page. Check whether a live funded account is required to buy Algo Trader Plus. Check Alpaca's status page and incident history.
- Schwab: read developer.schwab.com market-data docs by another route (login gated for me).
- Latency: no vendor publishes a quote-latency number on the pages I read. A measurement (timestamps in `latestQuote.t` or DXLink Quote times against a reference) is the only route to a number.

## 6. What I could not find

- Any latency number or status-page history for any of the five.
- Terms of service text on automated personal use for any of the five.
- Funding minimums for Alpaca, IBKR, tastytrade, Schwab.
- Open interest on any of the five from a primary page.
- Greeks and IV detail for Tradier, IBKR, Schwab, and IV for tastytrade.
- Python SDK upkeep (last release, issue activity) for any of the five.
- A primary read of Tradier's rate limit page, IBKR's OPRA price page and IBKR's pacing page.
- Whether a non-professional individual qualifies for Alpaca's OPRA feed at $99/month.

## 7. Source list (publisher, date, accessed 2026-11-17)

- Alpaca, docs, "updated October 6, 2026": https://docs.alpaca.markets/docs/about-market-data-api (read)
- Alpaca, docs, undated: https://docs.alpaca.markets/docs/real-time-option-data (read)
- Alpaca, API reference, undated: https://docs.alpaca.markets/reference/optionchain (read)
- Alpaca, marketing, undated (2026 copyright): https://alpaca.markets/data (read)
- tastytrade, docs, undated (2017 to 2026): https://developer.tastytrade.com/docs/concepts/market-data/ (read)
- tastytrade, docs, undated (2017 to 2026): https://developer.tastytrade.com/docs/concepts/streaming/ (read)
- Tradier, pricing, undated (2026): https://tradier.com/individuals/pricing (read)
- Interactive Brokers, deprecated TWS API docs, 2016: https://interactivebrokers.github.io/tws-api/market_data.html (read)
- Not opened (403 or 404 to my fetcher), cited only via search summary: docs.tradier.com rate-limiting and market-data pages; IBKR FAQ 35797042; IBKR ca pricing; IBKR Web API pacing page and changelog 2025-12-10.
