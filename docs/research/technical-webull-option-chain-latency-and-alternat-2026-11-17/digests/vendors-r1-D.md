# Digest vendors-r1-D: market-data vendors for a TSLA option chain

Run: research assistant D, round 1. Method: choose between candidates.
Access date for every source below: 2026-11-17 (Tuesday). Tools used: WebSearch and WebFetch only. No sign-up, no login, no key.
Tool calls used: 21 (the brief said about 18). Sources read in full or in part: 12 (the cap).

## Read this first: limits of this digest

1. WebFetch returns a summary written by a small model, not the raw page. Every cell below that comes from a fetch is a summary of that page. For the cells that decide between the top two vendors, re-read the live page before you buy.
2. Vendor pricing pages carry no publication date. I mark them "live page, undated" and use 2026-11-17 as the access date.
3. I found NO independent latency or reliability report for any vendor. Every latency statement below is a vendor claim or a design fact, not a measurement.
4. I did not retrieve Python SDK pages for any vendor. SDK status is "not verified this run" for all of them.
5. I did not find the extra candidate vendor. See "What I could not find".

## Verdict in short (for the decision served)

| Rank | Vendor and plan | Why it stays | What decides it |
|---|---|---|---|
| 1 (tie) | Massive (Polygon.io) Options Advanced, $199 a month | Real-time, unlimited API calls, whole-chain snapshot in 2 pages of up to 250 contracts, WebSocket, greeks, IV, OI in the snapshot, bid and ask sizes in the quote object | Price is highest of the finalists. Streaming limits not retrieved. |
| 1 (tie) | ThetaData Options Standard $80 or Pro $160 a month | Lowest price that is real-time. Chain snapshots on Standard. Full all-greeks snapshot is described as Pro only. Streams. | Concurrency cap (2 to 8 depending on source). Local terminal needed (unverified). Fewer independent price checks of the snapshot cell. |
| 3 | Databento Standard $199 a month plus $1.25 OPRA personal fee | Raw OPRA consolidated BBO live (CMBP-1), the most direct path | No greeks, IV or OI in what I read. You must compute greeks yourself. Slow client messages are skipped. |
| 4 | MarketData.app Trader $75 or Quant $125 a month | Cheap, real-time options on self-service plans | No WebSocket on self-service plans. Credit cost per chain not confirmed. One source only. |
| 5 | ORATS Live Data API $299 a month | Live strikes with greeks | Update interval not stated. Needs a live data agreement. No Python SDK. Underlying price is derived. |

Cut: Cboe, Intrinio (reasons below).

## Comparison table

Legend: RT = real-time. D15 = 15-minute delayed. "n/r" = not retrieved this run. Citations in brackets point to the claim numbers in the Findings section.

| Gate or preference | Massive (Polygon.io) | ThetaData | Databento | MarketData.app | ORATS |
|---|---|---|---|---|---|
| Real-time vs D15 by plan | Basic: end of day. Starter $29 and Developer $79: D15. Advanced $199: RT. [C2, C3] | Options Value $40, Standard $80, Pro $160 all list data access "Live". Pricing page does not state a delay on any plan. [C8] | Live data is included with Standard, Plus and Unlimited. No delayed tier for live OPRA. [C13, C14] | Free: 24-hour delayed. Starter: D15. Trader, Quant, Prime: RT. [C18] | Delayed Data API $199: 15 minutes behind. Live Data API $299: RT. [C21] |
| Cheapest RT plan, single non-pro | $199 a month (monthly billing; annual saves 20%) [C2, C5] | $40 a month (Value) on the price list. Chain snapshot needs Standard $80. [C8, C9] | $199 a month plus $1.25 a month OPRA personal fee plus 2.9% processing fee [C13, C14, C15] | $75 a month on monthly billing ($30 a month on annual) for Trader [C18] | $299 a month (Live Data API), after live data agreements [C21] |
| Chain snapshot endpoint | GET /v3/snapshot/options/{underlyingAsset}; default 10, max 250 per page; next_url pagination. TSLA chain of about 365 needs 2 pages. [C4] | "Option chain snapshots" listed on Standard; "option root snapshots" on Pro; all-greeks snapshot by expiration documented as Pro [C8, C10] | No chain snapshot. Live subscription to the CMBP-1 schema; you build the book from the stream. [C13] | Option chain endpoint; one credit per request "usually"; cached chain "in one request for 1 credit" (plan coverage not confirmed). Contracts per call: not stated. [C18] | Live Strikes, Live Strikes by Expiry, Live Strikes by OPRA [C21] |
| Streaming | WebSocket on Starter and above. Real-time feed wss://socket.massive.com/options; delayed feed wss://delayed.massive.com/options. Subscription limits n/r. [C2, C6] | Standard: "15K trade streams". Pro: full stream of every option trade. NBBO quote streaming listed for Standard and Pro; per-stream limits unclear. [C8] | Live API, CMBP-1 supported. No symbol limit stated. Slow reader policy is always "skip". [C13, C16] | Not listed on self-service plans. WebSocket listed only for the Commercial plan. [C18] | None found. REST only. [C21] |
| Rate limits | Basic 5 a minute. Starter, Developer, Advanced: "Unlimited API Calls" [C2] | Not rate limited by count. Outstanding requests capped by tier. Sources disagree: 2, 4, 8 (price page) vs 1, 1, 2, 4 (docs) for Value, Standard, Pro [C8, C11] | n/r. Not stated on pages read. | Trader 100,000 credits a day. Quant 10,000 a minute. Prime 100,000 a minute [C18] | 20,000, 100,000 and 1,000,000 requests a month by plan. No per-second figure [C21] |
| Greeks, IV, OI | Greeks (delta, gamma, theta, vega), IV, OI in the snapshot. Greeks may be omitted for some contracts. OI is daily. [C2, C4] | Greeks documented (SOFR rate default, underlying override). OI and IV not stated on the price page. [C8, C10] | Not in anything I read. Raw OPRA quotes and trades. Statistics (possibly OI) not confirmed. [C13] | Not confirmed (fetch failed on docs). | Greeks and IV yes. OI not mentioned. [C21] |
| Bid and ask sizes | Yes in last_quote, only if the plan includes quotes (Advanced does). [C4] | NBBO quotes listed. Sizes not confirmed. | CMBP-1 is the consolidated BBO. Sizes not confirmed on the page I read. | Not confirmed. | "Bid ask quotes". Sizes not confirmed. |
| Python SDK | Not verified this run | Docs include Python operation pages (search snippet). Not verified. | Not verified this run | Not verified this run | None mentioned on the page [C21] |
| Terms: automated personal use, display, redistribution | "Individual use" label with a non-pro link. No redistribution text read. [C2] | "Personal use only, no redistribution or business use." [C8] | Personal licence covers a non-professional individual's own investment decisions. Data may not be shared or "used for profit". [C15] | Self-service plans are for users who qualify as non-professionals. [C18] | Underlying price is "for internal use only". Individual and Institution tabs. [C21] |
| Latency evidence | None independent | None independent | Vendor says it captures OPRA by UDP multicast in its NY4 data centre (design fact, not a measurement). [C17] | None independent | None independent |
| Reliability evidence | None found | None found. No incident report found in one search. [C11] | None found | None found | None found |
| Quick to integrate | Plain REST plus WebSocket; one paged call covers the chain | REST (and a local terminal, unverified); concurrency tuning | Needs a stream client and your own book and greeks code | Plain REST | Plain HTTPS JSON; live agreement step |

## OPRA non-professional fee: what it is and who charges it

- OPRA sets the fee. ThetaData's own article says "These fees are not set by Theta Data - they are defined by OPRA" [C19].
- Non-professional, internal use: $1.25 per user per month [C15, C19]. Cboe's DataShop fee page shows about $1.25 for options (search snippet, low confidence) [C24].
- Professional, internal use: $31.50 per user per month in the ThetaData article; "$31" in the Databento table [C15, C19]. Small mismatch, not decisive for a non-pro.
- Who collects it, by vendor:
  - Databento passes the venue fee through with no markup, charged monthly in advance, plus a 2.9% Stripe processing fee [C15].
  - ThetaData pays the non-professional fee on the user's behalf (its article). So it is in the plan price [C19].
  - Massive: its Options plan page says nothing about exchange fees. Whether the $199 includes the $1.25 is unknown from this run [C2].
  - MarketData.app: the Commercial plan says "No Exchange Licensing Or Fees". The self-service plans only say real-time is "for users who qualify as non-professionals" [C18].
- Delayed data (more than 15 minutes) carries no OPRA fee [C19].
- Risk to confirm: the ThetaData article lists a $2,000 a month non-display fee "per category" for systems such as algorithmic trading [C19]. Databento's table lists the personal fee as $1.25 per display OR non-display device [C15]. The two readings differ for a personal bot. The Databento reading (personal covers non-display at $1.25) fits a single individual. Ask each vendor in writing before you subscribe.

## Findings (claims)

Format: {claim, source URL, publisher, pub_date, accessed, confidence, class}. Confidence is my own rating (high, medium, low). Class: P = vendor pricing page, D = vendor documentation, V = vendor marketing or vendor-authored claim, S = secondary (competitor or aggregator), Q = search-result snippet only.

C1. Polygon.io appears to be now sold as Massive. massive.com hosts the Polygon-style Options plan ladder (Basic, Starter, Developer, Advanced), a docs index and a "Massive vs Intrinio" compare page. A third party writes "Massive / Polygon". Massive's own fetched page text did not contain the words "formerly Polygon.io", so the rebrand is inferred, not stated by Massive in what I read.
 - https://massive.com/options ; https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics
 - publisher: Massive; FlashAlpha (competitor)
 - pub_date: Massive page undated; FlashAlpha 2026-06-07, updated 2026-11-11
 - accessed: 2026-11-17 | confidence: medium | class: P, S

C2. Massive Options plans (monthly billing): Basic $0 (end of day, 5 calls a minute, 2 years history); Starter $29 (15-minute delayed, WebSocket yes, unlimited calls, 2 years); Developer $79 (15-minute delayed, adds trades, 4 years); Advanced $199 (real-time, adds trades and quotes, "5+ Years"). All paid plans list real-time Greeks and IV and daily open interest. All are labelled "Individual use" with a "non-pros only" link. Annual billing saves 20%.
 - https://massive.com/options
 - publisher: Massive | pub_date: undated live page | accessed: 2026-11-17
 - confidence: medium-high (price figures match a second source, see C3; one page, summarised) | class: P

C3. Second source for the Massive price ladder and the delay split: FlashAlpha lists the same prices ($0, $29, $79, $199, individual plans, checked 2026-11-10). Massive's own docs state the delayed vs real-time split by plan: Options Starter and Developer are 15-minute delayed; Options Advanced and Business are real-time.
 - https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics ; https://massive.com/docs/rest/options/snapshots/option-chain-snapshot.md
 - publisher: FlashAlpha; Massive | pub_date: 2026-06-07 (updated 2026-11-11); docs undated | accessed: 2026-11-17
 - confidence: high for prices (two sources); high for the delay split (vendor docs and vendor pricing page agree) | class: S, D

C4. Massive chain snapshot: GET /v3/snapshot/options/{underlyingAsset}. Default limit 10 contracts, maximum 250, paged through next_url. Fields: last_quote (bid, bid_size, ask, ask_size, last_updated, only if the plan includes quotes), greeks (delta, gamma, theta, vega; may be omitted for deep in-the-money contracts), implied_volatility, open_interest. Needs Starter or higher. A chain of about 365 contracts needs 2 pages at the maximum.
 - https://massive.com/docs/rest/options/snapshots/option-chain-snapshot.md
 - publisher: Massive | pub_date: undated | accessed: 2026-11-17
 - confidence: high on the endpoint, limit and fields (vendor docs, summarised); the "2 pages" is my arithmetic | class: D

C5. Massive annual billing is 20% cheaper; annual prices were not shown. Business pricing is on a separate page. The pricing page I first fetched (massive.com/pricing) showed Stocks only and "Individual use only".
 - https://massive.com/pricing | publisher: Massive | pub_date: undated | accessed: 2026-11-17
 - confidence: medium | class: P

C6. Massive options WebSocket has two feeds: real-time wss://socket.massive.com/options and delayed wss://delayed.massive.com/options; the docs say to connect to the feed your plan includes. Connection and subscription limits were not retrieved.
 - https://massive.com/docs/websocket/options/trades.md (seen as a search result, not fetched)
 - publisher: Massive | pub_date: undated | accessed: 2026-11-17
 - confidence: low-medium (search snippet only) | class: Q

C7. Latency: no independent latency number found for Massive.
 - (absence) | confidence: n/a | class: gap

C8. ThetaData Options plans (individual use): Value $40, Standard $80, Pro $160 a month. All "Live" data access. Concurrent requests 2, 4, 8. History 6, 10, 14 years. Value: fast snapshot access, 1-minute granularity. Standard: option chain snapshots, tick-level data, "15K trade streams", "every NBBO quote". Pro: option root snapshots, "full stream of every option trade", "every NBBO quote". Billing monthly, 3-month (5% off) or annual (20% off). Individual tier is "Personal use only, no redistribution or business use". The page does not state any 15-minute delay, any greeks, IV or OI, or an OPRA fee.
 - https://www.thetadata.net/pricing
 - publisher: ThetaData | pub_date: undated live page | accessed: 2026-11-17
 - confidence: medium-high (prices match C9; summarised; the "every NBBO quote" cell is ambiguous between tick history and live) | class: P

C9. Second source for the ThetaData prices: FlashAlpha lists Options Value $40, Standard $80, Pro $160 (personal-use pricing, checked 2026-11-10). It says it does not establish any provider's latency or availability.
 - https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics
 - publisher: FlashAlpha (competitor; author Tomasz Dobrowolski) | pub_date: 2026-06-07, updated 2026-11-11 | accessed: 2026-11-17
 - confidence: high for prices | class: S

C10. ThetaData docs describe an all-greeks snapshot by expiration ("real-time last greeks calculation for all option contracts that lie on a provided expiration") as a Pro-tier feature, with a rate type (default SOFR) and an underlying price override.
 - https://docs.thetadata.us/operations/option_snapshot_greeks_all.html (search result, not fetched)
 - publisher: ThetaData | pub_date: undated | accessed: 2026-11-17
 - confidence: low-medium (search snippet only) | class: Q

C11. ThetaData concurrency and rate limits: its docs say requests are not rate-limited, but outstanding requests are capped by tier and an overflow can return 429. One ThetaData page lists 1, 1, 2, 4 threads for Free, Value, Standard, Pro (default HTTP_CONCURRENCY 4); a third-party guide (ThetaDataDx) lists 1, 2, 4, 8; the price page lists 2, 4, 8 for Value, Standard, Pro. The sources conflict. An older subscriptions page mentions 20 requests a minute on free accounts (possibly outdated). A 429 with code OS_LIMIT means operating-system throttling; retry. No incident or status page result appeared in one search.
 - https://docs.thetadata.us/Articles/Data-And-Requests/Concurrent-Requests.html ; https://userfrm.github.io/ThetaDataDx/articles/concurrent-requests (search snippets)
 - publisher: ThetaData; third-party (userfrm) | pub_date: undated | accessed: 2026-11-17
 - confidence: low (contested) | class: Q

C12. ThetaData's local "Theta Terminal" and HTTP_CONCURRENCY setting appear in its docs and blog titles, which suggests a local process fronts the API. I did not read a page that says this, so treat it as an unverified inference.
 - (inference from search result titles) | confidence: low | class: Q

C13. Databento OPRA: the dataset (OPRA.PILLAR) carries top-of-book, last-sale and daily statistics from OPRA's binary feed. The consolidated BBO is the CMBP-1 schema. Live CMBP-1 subscriptions are supported. TCBBO gives the NBBO at the time of a trade. OPRA does not give trade side. Greeks and IV are not mentioned on the page.
 - https://databento.com/docs/venues-and-datasets/opra-pillar
 - publisher: Databento | pub_date: undated | accessed: 2026-11-17
 - confidence: medium-high | class: D

C14. Databento plans: Usage-based (historical only), Standard $199 a month, Plus $1,750 a month in licence fees (annual contract), Unlimited $4,500 a month in licence fees (annual contract). Standard includes live data; Plus and Unlimited include "enhanced" live data. Usage-based live OPRA was discontinued on 2025-06-03; live OPRA now comes through subscription plans. Real-time data is included with Standard, Plus or Unlimited.
 - https://databento.com/pricing ; https://databento.com/blog/introducing-new-opra-pricing-plans ; https://databento.com/docs/portal/live-data.md
 - publisher: Databento | pub_date: undated; 2025-06-03; undated ("2026 license fees") | accessed: 2026-11-17
 - confidence: high for the $199 figure (pricing page and blog agree); medium that Standard covers live OPRA for an individual (the pricing page does not tie OPRA to a plan; the live-data page says live is included with Standard) | class: P, V

C15. Databento OPRA licence fees (2026): Personal (non-professional) $1.25 per display or non-display device. Commercial: $2,000 per firm plus $1,500 distribution, plus $1.25 per personal user or $31 per commercial user. Fees are passed through at cost, paid monthly in advance, cancel any time, plus a 2.9% Stripe fee. The personal category covers a "non-professional individual's own investment decisions" and related research or education; data cannot be shared or used for profit.
 - https://databento.com/docs/portal/live-data.md
 - publisher: Databento | pub_date: undated (says "2026 license fees") | accessed: 2026-11-17
 - confidence: high on the $1.25 figure (also in C19 and C24); medium on the "used for profit" wording as it applies to trading your own account | class: D

C16. Databento live OPRA CMBP-1: slow-reader behaviour is always "skip", regardless of client settings. A slow consumer loses messages.
 - https://databento.com/docs/venues-and-datasets/opra-pillar | publisher: Databento | pub_date: undated | accessed: 2026-11-17
 - confidence: medium-high | class: D

C17. Databento says it receives OPRA over UDP multicast in its NY4 data centre and stamps ts_recv when a packet reaches its capture server. No latency figure is given. This is a vendor design statement, not an independent measurement. Vendor latency claims are marketing until an independent report supports them.
 - https://databento.com/docs/venues-and-datasets/opra-pillar | publisher: Databento | pub_date: undated | accessed: 2026-11-17
 - confidence: medium | class: V

C18. MarketData.app plans: Free $0 (100 credits a day, options 24-hour delayed); Starter $12 a month annual or $30 monthly (10,000 credits a day, options D15); Trader $30 annual or $75 monthly (100,000 credits a day, real-time options for non-pros); Quant $125 (10,000 requests a minute, real-time options from OPRA); Prime $250 (100,000 requests a minute, real-time); Commercial from $333 a month (WebSocket and REST, no exchange fees, not a non-pro plan). Each request is "usually one credit"; each ticker in a multi-ticker request costs a credit; "Cached Market Snapshots" can return "complete option chains in one request for 1 credit" (plan coverage not confirmed). Contracts per request not stated. Real-time on self-service plans is "for users who qualify as non-professionals". WebSocket is listed only for the Commercial plan.
 - https://www.marketdata.app/pricing/
 - publisher: MarketData.app | pub_date: undated live page | accessed: 2026-11-17
 - confidence: medium-low (one source only, and the extractor could not render the plan check marks; the monthly vs annual cells for Starter and Trader look odd and must be re-read) | class: P
 - arithmetic worth testing: if a chain costs one credit per contract, 365 contracts once a minute for a 390-minute session is about 142,000 credits a day, above Trader's 100,000. If a chain costs one credit (cached), it is about 390 credits a day. The credit rule decides whether Trader works.

C19. OPRA fee schedule as explained by ThetaData (a vendor, published 2026-05-29): OPRA sets the fees. Non-professional internal use $1.25 per user per month, paid by ThetaData on the user's behalf. Professional internal use $31.50 per user per month. Non-display (systems such as algorithmic trading, risk and portfolio analytics) $2,000 a month per category. Redistributor licence $1,500 a month, or $650 for query-only. No OPRA fee for data delayed more than 15 minutes.
 - https://thetadata.net/articles/2026-05-29-opra-fee-guide-for-options-market-data
 - publisher: ThetaData | pub_date: 2026-05-29 | accessed: 2026-11-17
 - confidence: medium-high (vendor article about an OPRA schedule; the $1.25 agrees with C15) | class: V

C20. Databento live OPRA price for a non-pro individual: I could not confirm Standard $199 as the entry price for live OPRA from one page. A catalogue snippet showed "$1,500 license fees per month, annual contract" for an unclear tier. The Plus tier on the pricing page is $1,750 in licence fees on an annual contract. Treat the $199 plus $1.25 plus 2.9% route as likely, not proven.
 - https://databento.com/catalog/opra/OPRA.PILLAR (search snippet) | publisher: Databento | pub_date: undated | accessed: 2026-11-17
 - confidence: low-medium | class: Q

C21. ORATS: Delayed Data API $199 (20,000 requests a month, 15 minutes behind); Live Data API $299 (100,000 requests a month; Live Strikes, Live Strikes by Expiry, Live Strikes by OPRA, Live Monies, Live SMV Summaries); Live Intraday API $599 (1,000,000); All-In API $899 (1,000,000 plus tools). Live endpoints need live data agreements signed after sign-up. Greeks and IV included, bid and ask quotes included; open interest not mentioned. No refresh interval stated for live endpoints. No per-second or per-minute limit stated. Underlying price is derived from option prices and "for internal use only". Plain HTTPS and JSON; no Python SDK mentioned. Whether personal or retail use is allowed is not stated; "Individual" and "Institution" tabs exist.
 - https://orats.com/data-api | publisher: ORATS | pub_date: undated live page | accessed: 2026-11-17
 - confidence: medium (one source, summarised) | class: P

C22. Intrinio: no official Intrinio pricing page was retrieved. A competitor (Massive) says the $150 a month Individual plan has delayed exchange data plus a derived real-time price, and that real-time SIP and OPRA is Enterprise with a $1,250 a month minimum. A third-party listing says full OPRA real-time is $2,500 a month with a business licence. Intrinio's lower-cost "OptionsEdge" gives real-time-feel options with bid and ask midpoint pricing and no OPRA licensing. These figures conflict and are secondary.
 - https://massive.com/compare/massive-vs-intrinio ; https://datarade.ai/data-products/us-options-data-packages-for-trading-research-education-s-intrinio (search results, not fetched)
 - publisher: Massive (competitor); Datarade | pub_date: undated | accessed: 2026-11-17
 - confidence: low | class: Q, S

C23. Cboe: no published LiveVol API price for an individual non-professional was found. Cboe DataShop pages list LiveVol Core (non-professional platform) at $105 a month ($1,050 a year) from 2025-02-13 and LiveVol Pro at $380 a month. These are desktop platforms. A third-party catalogue describes a "LiveVol All Access API" (REST, real-time and delayed quotes, greeks) without a price.
 - https://datashop.cboe.com/livevol-pro ; https://datashop.cboe.com/sip-fees (search result snippets, not fetched)
 - publisher: Cboe DataShop; API Evangelist | pub_date: undated | accessed: 2026-11-17
 - confidence: low | class: Q

C24. Cboe DataShop SIP fee page (snippet): non-professional options about $1.25 per subscriber a month, display about $31.50, non-display about $2,000, real-time options API about $600 a month, redistribution $1,500 plus $0.03 per query (real-time) or $650 (delayed). The snippet said the table layout was hard to read.
 - https://datashop.cboe.com/sip-fees (search snippet) | publisher: Cboe | pub_date: undated | accessed: 2026-11-17
 - confidence: low | class: Q

C25. Independent evidence on latency or reliability: the FlashAlpha article, the only independent-ish comparison I read, states that its arithmetic "does not establish any provider's latency or availability". I found no status page, incident history or developer report for any finalist.
 - https://flashalpha.com/articles/options-data-pricing-comparison-flashalpha-thetadata-polygon-spotgamma-squeezemetrics
 - publisher: FlashAlpha | pub_date: 2026-06-07, updated 2026-11-11 | accessed: 2026-11-17
 - confidence: high that it makes no such claim | class: S, gap

## Cuts and why

| Candidate | Cut? | Reason | Strength of the cut |
|---|---|---|---|
| Cboe (DataShop, LiveVol) | Cut | The only priced items for individuals are desktop platforms ($105 and $380 a month). The API appears in exchange-fee lines (about $600 a month real-time, redistribution $1,500 plus $0.03 a query) with no self-serve individual API plan found. Fails "usable by a single non-professional individual" and "quick to integrate" on the evidence I have. [C23, C24] | Low. Evidence is search snippets. Cboe was not read directly. A direct read of datashop.cboe.com could reverse this. |
| Intrinio | Cut | Real-time OPRA is priced at $1,250 to $2,500 a month on a business licence, per secondary sources. The individual plan is delayed plus a derived real-time price, which is not NBBO with sizes. Fails the real-time quote gate at an individual price. [C22] | Low-medium. Figures came from a competitor and a listing. Intrinio's own Options Silver, Gold and OptionsEdge pages were not read. |
| ORATS | Kept as weak finalist | Not cut, but weakest on the gates: no refresh interval, no OI, no SDK, needs a live data agreement, underlying price derived. [C21] | n/a |

## Leads

1. Re-read the live Massive Options Advanced page and its terms for three things: whether the $199 includes the $1.25 OPRA fee, the WebSocket connection and subscription limits, and the exact wording on automated personal use.
2. Ask ThetaData in writing: (a) what Standard's chain snapshot returns (greeks, IV, OI, sizes); (b) whether a personal algorithmic bot triggers the $2,000 non-display fee; (c) the true concurrency per tier; (d) whether a local terminal is required. Read http://docs.thetadata.us or http-docs.thetadata.us "Subscriptions" and "Making Requests".
3. MarketData.app: read the live option chain docs (the host docs.marketdata.app did not resolve; try www.marketdata.app/docs). Confirm the credit cost per chain and contracts per call. Look for a status page.
4. Databento: read the OPRA catalogue page for the Standard plan's live OPRA terms, and test whether statistics carry OI. Check whether its client library computes greeks (I believe not; unverified).
5. Reliability: look for each vendor's status page (status.massive.com, ThetaData status, Databento status) and for independent developer reports on Reddit, GitHub issues and trading forums. I did none of this.
6. Extra candidate vendors worth one search each (unverified beliefs from my background knowledge, not evidenced this run): Alpaca Market Data (OPRA feed on a paid plan, but needs an Alpaca account), Tradier (brokerage-linked), dxFeed. Alpaca and Tradier fail the "data only, no brokerage" frame in spirit.

## What I could not find

- Any independent latency number (median or p99) for Massive, ThetaData, Databento, MarketData.app or ORATS. Every latency statement here is a vendor claim or a design fact.
- Any status page or incident history. One ThetaData search returned no incident page.
- Python SDK name, version, last release or maintenance state for any vendor.
- WebSocket connection and subscription limits for Massive and ThetaData quotes.
- Whether Massive's $199 includes the OPRA non-professional fee.
- Contracts per call and credit cost for MarketData.app's chain endpoint.
- Greeks, IV and OI in Databento's live OPRA feed.
- Terms-of-service text on automated personal use for any vendor. I read only plan labels such as "Individual use", "Personal use only" and "non-professional".
- An extra credible candidate vendor. I did not run a search for one inside the budget.
- A direct, non-snippet read of Cboe and Intrinio pricing.
- Direct confirmation that Polygon.io was renamed Massive in the vendor's own words (inferred, C1).
