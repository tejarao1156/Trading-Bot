# Frozen Webull option quotes: what the public record says

**Date:** 19 Nov 2026. **Type:** read-only internet research. **Builds on:**
`docs/research/technical-webull-option-chain-latency-and-alternat-2026-11-17/research.md` (not repeated here).
**Scope:** the outside world only. A parallel check covers our own pipeline.

Rules kept: only public pages. Neutral User-Agent. robots.txt checked first (see appendix).
No Webull API request. No sign-up, login, key or purchase. No `.env` read. Only this file was written.

"Primary" means the publisher wrote it about its own product or rules. "Secondary" means someone else
measured or summarised. Opinions are labelled **(opinion)**.

---

## 1. Bottom line

| # | Finding | Confidence |
|---|---|---|
| 1 | Webull's option snapshot has a field `quote_time`: "Last update time of the bid/ask quote". So a frozen `quote_time` with a frozen bid/ask means "no quote update reached Webull's answer". The row has no server "as of" time. The row alone cannot tell "market quiet" from "Webull stale". [1] | High (primary) |
| 2 | Webull documents no latency, no cache and no update rate for the option snapshot. Options have no push stream at Webull. Only stocks and ETFs can be subscribed. [1][7][8] | High (primary) |
| 3 | An expired entitlement most likely gives an error (HTTP 403 / "Insufficient permission") on production, not a silent 15-minute delay. For the OpenAPI, Webull states a 15-minute delay only for its sandbox. The production case after expiry is **not documented**. [3][4][9][10] | Medium |
| 4 | The 18 Nov app expiry is unlikely to be the cause. App subscriptions are "independent of OpenAPI". The timeouts began 10 Nov, before 18 Nov. A pure 15-minute delay would give a constant offset, not random frozen contracts. [3][38] | Medium |
| 5 | No public report of frozen Webull OpenAPI option quotes exists for Oct-Nov 2026. The closest public case is **Alpaca, 7-12 Aug 2026**: option quotes stuck or 20-40 s late while stock data stayed current. Alpaca staff blamed its own feed consumer. [27] | High that none found; the Alpaca case is documented |
| 6 | OPRA itself was healthy in the last published data (to Aug 2026). Median OPRA latency is 18.5 microseconds. The OPRA source cannot explain seconds-to-minutes freezes. [22] | High (primary), but data ends Aug 2026 |
| 7 | No public number for "how often a TSLA option's NBBO changes" was found. Rules and arithmetic still show that a contract with delta 0.30 or more cannot stay unchanged through a $1 TSLA move in a liquid market. [21][25][36] | Medium **(opinion)** on the arithmetic |

Most likely cause **(opinion)**: a Webull-side stale or conflated option-quote path, linked to the same
stress that causes the 3 s timeouts. Details and ranking are in section 7.

---

## 2. Webull OpenAPI option data (question 1)

### 2.1 What the option snapshot returns

Endpoint: `GET /market-data/options/snapshots/list`. Required: `symbols` (comma list, **at most 20**) and
`category=US_OPTION`. Summary line: "Retrieves a real-time option snapshot." [1]

| Field group | Fields | Notes |
|---|---|---|
| Identity | `instrument_id`, `symbol`, `strike_price` | |
| Last trade | `price`, `last_trade_time` (epoch ms) | "Timestamp of the last executed trade" |
| Day stats | `open`, `high`, `low`, `close`, `pre_close`, `volume`, `change`, `change_ratio`, `deal_amount` | |
| **Quote** | `bid`, `ask`, `bid_size`, `ask_size`, **`quote_time`** (epoch ms, UTC) | `quote_time`: "Last update time of the bid/ask quote" |
| Greeks | `delta`, `gamma`, `theta`, `vega`, `rho`, `imp_vol`, `open_interest` | Webull-supplied; source and refresh not stated |

Source: [1]. The page lists 26 fields. It has no field for server time, data age, or "delayed / real-time".

### 2.2 Which timestamp means what

| Field | Meaning (Webull's words) | What it does not tell you |
|---|---|---|
| `quote_time` | Last update of the bid/ask quote | When Webull last checked. A quiet market and a stale cache look the same. |
| `last_trade_time` | Last executed trade | Nothing about quotes. Deep contracts may not trade for days. |
| (none) | No snapshot or server time in the row | You must record your own receive time. The HTTP `Date` header is the only other clock. |

The bot's own observation matches the documented meaning: `quote_time` moves when the bid or ask changes. [1][38]

### 2.3 Cache, update rate, latency, freshness

| Question | Answer | Source |
|---|---|---|
| Is the snapshot cached server-side? | **Not stated.** | [1][2][5] |
| Update rate? | **Not stated** for snapshots. The stock stream is capped at 3 pushes a second per connection. | [7] |
| Stated latency or freshness? | None. "Real-time" is the only word. | [1][2] |
| Status page? | None found. | [14] |
| Doc change near the problem? | Changelog 7 Nov 2026: "Updated field descriptions for ... option snapshots" and option ticks. Text not diffed. | [6] |

### 2.4 Snapshot against streaming

| Item | Snapshot (HTTP) | Streaming (MQTT) |
|---|---|---|
| Options supported | Yes: `/market-data/options/snapshots/list` | **No.** `category` accepts `US_STOCK` and `US_ETF` only. The stream page lists stocks, ETFs, futures, crypto and event contracts. |
| Limit | 20 symbols per request; 300 requests per 60 s (production, Non-Display) | 5 connections per app key; at most 3 pushes a second per connection; 100 symbols per subscribe call |
| Timestamps | `quote_time`, `last_trade_time` | `timestamp` on every message; `trade_time` on snapshots |
| Statement on latency | None | None. "as they happen" |

Sources: [1][5][7][8]. Webull offers no push alternative for options. Polling is the only route.

### 2.5 Other option endpoints that can cross-check the snapshot

| Endpoint | Use | Limit |
|---|---|---|
| `GET /market-data/options/ticks/list` | Last N trades (`count` up to 1200) with `time` (epoch ms). If a trade is newer than the snapshot's `last_trade_time`, the snapshot lags. | 300/60 s |
| `GET /market-data/options/bars/list` | Historical bars; 180 days of minute bars | 300/60 s |

Sources: [12][5][2].

### 2.6 Limits and tiers

| Item | Value | Source |
|---|---|---|
| Option snapshot, production | 300 per 60 s per app key per endpoint ("Non-Display Solution") | [5] |
| Raised from 60 to 300 | 17 Oct 2026 | [6] |
| Display vs Non-Display on the rate page | Two section headings. The page does not say who gets which. | [5] |
| What "Display Solution" is | A framework for a "Distributor" to show data in a branded app to external subscribers (hosted display). | [39] |
| What "Non-Display Solution" is | The group that holds the option endpoints. Changelog calls it "for Retail/Buy-side Inst". | [5][6] |

Reading **(opinion)**: for one person's own bot, the Non-Display group is the right one, and the 300 figure applies.

---

## 3. Entitlements (question 2)

### 3.1 What the terms mean at OPRA (primary)

| Term | OPRA's text | Source |
|---|---|---|
| Real-time (current) | Data stays "current" until it is "delayed". | [19][24] |
| **Delayed** | "after at least 15 minutes have passed since the information was first transmitted". | [19] fn 6 |
| Display use | A person looks at the data on a device. Professional: $31.50 per display device a month (from 1 Jan 2018). Non-professional: vendor pays $1.25 per person a month (up to 75,000). | [19] |
| **Non-Display use** | Use "other than in support of ... display": "trading (such as in a 'black box' or ... automated trading, algorithmic trading ...)"; "investment analysis"; "risk management"; "portfolio valuation". | [19] fn 10; [20] |
| Non-Display fee | $2,000 a month per enterprise (categories 1 and 2) or per platform (category 3). | [19] |
| **Exemption** | The category 1 fee "shall not apply" in a month when the recipient "has a single UserID (a single natural person) ... is not a broker-dealer and does not place more than 390 orders in listed options per day on average" for its own accounts. | [19] fn 10 |
| Who pays | The "data recipient" is an OPRA vendor or a professional subscriber with a direct OPRA agreement. | [19][20] |

Note for the 17 Nov report **(opinion)**: that report quoted ThetaData that a bot "may count as Non-Display at $2,000".
OPRA's own text has a single-person exemption (above). The text is about OPRA's own fee. Each vendor adds its own rules.
Confirm with the vendor before any purchase.

### 3.2 What the terms mean on Webull

| Term | Webull's text | Source |
|---|---|---|
| **OpenAPI options entitlement** | "Subscribe OPRA Real-Time Non-display for options last sale and quotation." | [3] |
| App subscriptions | "independent of OpenAPI. You need a separate subscription specifically enabled for OpenAPI usage." | [3][4][9] |
| OpenAPI option access | "requires a paid market-data subscription, which grants the necessary authorization." The module "is under active development". | [2] |
| Skills page | `option-snapshot`: "requires option market data subscription". | [11] |
| Where to buy | Webull website, avatar (top right), "Advanced Quotes", "Advanced Quotes Center", "OpenAPI Advanced Quotes". The page does not say where to see status or expiry. | [9] |
| Price of the OpenAPI option service | **Not on any public page read.** | [2][3][9] |
| App: OPRA Real-Time Data (consumer) | Non-professional $2.99 a month; professional $45 a month. A search summary said $4.99; the page read says $2.99. | [15] |
| App: free OPRA | "complimentary OPRA quotes as long as they trade options at least once within a calendar month". "one-month free real-time options quotes upon being approved for options trading". | [15][16] |
| App: set-up | A questionnaire ("Get Started" on the options chain; desktop: lightning-bolt icon). "Subscription Profile" sets professional or non-professional. | [15] |

What "OPRA Real-Time Data - Free, Authorized - Expire on 11/18/2026" probably says **(opinion)**:
"Free" = the complimentary grant. "Authorized" = the questionnaire is done. "Expire" = the free grant has an end date.
Webull ties the free grant to options trading activity [15][16]. Singapore ties it to one trade every 30 days. [17]
Whether his 18 Nov date renews on a trade is not stated for his account.

### 3.3 What happens when a free or paid real-time grant ends

| Venue | After the grant ends | Source |
|---|---|---|
| Webull app (Hong Kong site) | "the data displayed will be delayed by 15 minutes by default". US pages do not say. | [17] |
| **Webull OpenAPI, sandbox** | "15-minute delayed data by default" for data that needs a subscription. Becomes real-time if production has the subscription. | [3][4] |
| **Webull OpenAPI, production** | Not documented. Getting-started page: market data "requires an active OpenAPI market data subscription"; "If you receive a 403 error ... you likely need to subscribe first". Skills page: "Insufficient permission". | [10][11] |
| MarketData.app | **Silent** fallback: "Without OPRA: Non-professional users get 15-minute delayed options quotes." "The API doesn't return an error when entitlements are missing." | [31] |
| Massive (Polygon) | Plan says "15-minute delayed or real-time". Response has `"timeframe": "DELAYED"` or `"REAL-TIME"`. | [33] |
| Interactive Brokers | Data type 3 "Free, delayed data is 15 - 20 minutes delayed". Delayed ticks use IDs 66-76. | [32] |

So vendors differ. Webull's docs point to an error on production. The silent-delay case exists at other vendors.
The Webull snapshot row has no "delayed" flag, so a silent delay would be invisible in the row. **(opinion)**

### 3.4 Could the 18 Nov expiry explain the frozen quotes?

| Test | Result | Reading |
|---|---|---|
| Timeline | Timeouts began **10 Nov** [38]. Expiry was **18 Nov**. | Expiry cannot explain the timeouts. |
| Scope | App subscriptions are "independent of OpenAPI". [3] | The app date should not switch the API entitlement. |
| OpenAPI date | He asked about "valid until 25th". | If the OpenAPI plan runs to 25 Nov, it was still active on 19 Nov. Check it (section 8). |
| Failure shape | Expiry gives an error or a uniform delay. | He sees contracts that stick while others move. That is not a uniform delay. |
| Unknown | The bot's frozen share on 10-18 Nov. | If it was the same before 18 Nov, expiry is ruled out. |

Conclusion **(opinion)**: expiry explains the frozen quotes with 10-15% confidence. Section 7 gives the test that settles it.

### 3.5 What the bot's data would show if options were 15 minutes late and TSLA were live

The option quote would lag the stock by at least 15 minutes. The Cboe example: an NVDA $145 call fell 17.24% from
$11.02 (10:15) to $9.12 (10:30) on 21 Nov 2024. A delayed reader "would have missed these movements". [26]

| Check | Healthy real-time | Uniform 15-minute delay | Per-contract freeze (what the bot sees) |
|---|---|---|---|
| Quote age = receive time - `quote_time` | Seconds; a long tail for quiet contracts | **900 s or more for nearly all contracts**, including busy ones | Many contracts fresh; some stuck for minutes; no common offset |
| Parity-implied spot (call mid - put mid + strike, same strike and expiry) against TSLA | Tracks TSLA within seconds | Tracks TSLA as it was about 15 minutes ago | Tracks TSLA for fresh contracts; off for stuck ones |
| Quote changes per minute | Many | About as many as healthy (a delayed copy of the same stream) | Fewer than healthy for the stuck set |
| First 15 minutes after 09:30 ET | Fresh opening quotes | No fresh opening quotes until about 09:45 | Normal |
| `last_trade_time` of busy contracts | Seconds old | 15+ minutes old | Seconds old |
| Error code | None | None (silent) or 403 (Webull docs) | None |

The delay row "quote changes per minute" matters. A delayed stream still changes at a normal rate. So the bot's own
"quote unchanged while TSLA moved" count would **not** be a clean sign of delay. The age row and the parity row are.
The table is an inference from OPRA's definition of "delayed" [19] and the vendor cases [27][31]. **(opinion)**

---

## 4. Known problems (question 3)

### 4.1 Webull

| Date | Source | What | Fit |
|---|---|---|---|
| Oct-Nov 2026 | GitHub issues, `webull-openapi-python-sdk`: 20 issues, 17 open | **None** on snapshot, quotes, staleness, timeout or latency. #15 (29 Jul) is a TLS fault on a WSS endpoint. #17 (27 Aug) is a streaming client hitting production. Newest is #23 (7 Nov), a cryptography pin. #13 closed 19 Nov (order events). [30] | None |
| Oct-Nov 2026 | `webull-openapi-mcp` repo | Troubleshooting only. No known-issues section. [30] | None |
| 15-19 Nov 2026 | StatusGator, Webull | 10 user reports: "Connectivity issue", "Error message", "Server not responding" (15 Nov about 1:24-1:32 PM; 17 Nov 2:21 AM, 12:57 PM, 3:27 PM; time zone not stated). **None mention options or quotes.** Market-data components shown "Up". One official incident entry in Chinese ("system collapse") started 22 Aug 2026; no end date or detail shown. [29] | Weak |
| 22 Oct 2025 | StatusGator | "Options trading and pricing not updating". One year old. [29] | Background |
| 22 Oct 2026 | Webull press release | Extended-hours options (7:30-9:25 and 16:00-16:15 ET) for select names **including Tesla**. No data-feed detail. [18] | Timing only |
| 1 Oct 2026 | StatusGator (17 Nov report) | One consumer report, "option data lagging". [38] | Weak |
| Any date | Reddit, forums | Nothing about the OpenAPI. One 2024 r/Webull thread: the app chain updates around 9:25-9:30. | None |

**Result: no public report of frozen or slow Webull OpenAPI option quotes exists for Oct-Nov 2026.** That says
little. The OpenAPI user base is small and the SDK tracker is quiet.

### 4.2 Other vendors (for pattern, not for Webull's cause)

| Date | Vendor | What | Cause given | Source |
|---|---|---|---|---|
| **7-12 Aug 2026** | **Alpaca** | OPRA option quotes late and stuck while SIP stock data stayed current. Median lag 2.1-32.8 s in several users' samples; worst 124 s; one contract frozen about 15 minutes while others moved. | Staff, 8 Aug: "heavy backpressure on the feed" and a restart. Staff, 13 Aug: a deployment on 7 Aug "introduced a performance issue in the OPRA feed consumer service". Rolled back 12 Aug. | [27] |
| 10-11 Sep 2025 | Alpaca | "Some options symbols are displaying outdated prices (bid/ask) and snapshots." Symbols starting H, J, K, L. About 24 hours. | Third-party data provider | [28] |
| Nov 2025 | Polygon | "option quote latency may lead to late responses" (title only, via search). | Not read | [search] |

The Alpaca case is the closest match to the bot's symptoms. Stock data stayed current. Option quotes froze per contract.
Alpaca users measured it as receive time minus exchange timestamp, with the stock feed as a control (section 6).

### 4.3 OPRA itself

| Item | Value | Source |
|---|---|---|
| System availability, Jul 2026 / Aug 2026 | 99.986% / 100.00% | [22] |
| Median latency, Aug 2026 | 18.5 microseconds | [22] |
| 99th percentile, Aug 2026 | 1,033.5 microseconds | [22] |
| Peak messages a second, Jul 2026 | 63.9 million | [22] |
| Data for Sep-Nov 2026 | Not yet published in the file read | [22] |
| Public OPRA incident for Nov 2026 | None found | search |

---

## 5. How option quotes normally behave (question 4)

### 5.1 What OPRA's rules say about when the NBBO changes (primary)

| Rule (OPRA BBO Guidelines) | Effect on a "frozen" reading | Source |
|---|---|---|
| A quote must improve the best price "by no less than one cent" to displace it. | A one-sided price can sit unchanged while others re-quote. | [21] |
| A size change alone is shown only if it moves "by at least ten contracts". | The quote can change inside the exchange and show no change on the consolidated feed. | [21] |
| Non-firm quotes are excluded. | A venue with trouble drops out. | [21] |

### 5.2 Numbers that exist

| Number | Value | Source and limit |
|---|---|---|
| Quotes to trades, Apple options, 2015 | 226.8 million quotes and 77,849 trades a day; ratio about 2,900 | [25] academic; 2015 data; all venues |
| SPY options expiring 20 Feb 2015 | More than 66 million quotes a day over 282 contracts: **about 240,000 quotes per contract per day**, about 10 a second over a 6.5 hour day | [25] footnote 21; per-venue quote messages, **not** NBBO changes |
| Share of quotes at identical millisecond | 3% to 12% by underlying | [25] |
| Minimum-size quotes, deep OTM | "for deep out-of-the-money options ask orders tend to dominate" | [25] footnote 19 |
| OPRA volume, then and now | 2015: 1.22 trillion quotes in 167 days = about 7.3 billion a day. Jul 2026 peak day: 259.8 billion. | [25][22]; average vs peak, so the true ratio is lower. Still more than ten times. **(opinion)** |
| Quote share of OPRA | Quotes are "the vast majority of messages" | [26] |

**Not found:** any published figure for the NBBO change rate of a TSLA option, by moneyness or tenor. The Andersen
paper has the table (its section 5.2) in figures that this read could not extract. TSLA's own counts would need raw OPRA data.

### 5.3 Do market makers re-quote when the stock moves?

| Evidence | Source |
|---|---|
| Option prices are driven by market-maker quotes, not by a limit-order book. | [25] (Lancaster working-paper summary of the same data) |
| Market makers must "provide continuously updated two-sided quotes". | [25] |
| The quote-to-trade ratio is about 3,000, so quotes change far more often than trades. | [25] |
| No source in this read measures the re-quote delay after a stock move. | gap |

### 5.4 Arithmetic: quiet or stale **(opinion; first-order, my calculation)**

Tick sizes (Penny Pilot, a 2015 broker page; TSLA's current class not checked here): $0.01 for premium under $3; $0.05 from $3. [36]

| TSLA move | Delta 0.30: option moves about | In nickel ticks | Reading if the NBBO is unchanged |
|---|---|---|---|
| $0.30 | $0.09 | 2 | Weak test. A wide quote can sit still. Do not use alone. |
| $1.00 | $0.30 | 6 | Strong test. A liquid, competitive book cannot ignore it. |
| $1.00, delta 0.05 (far OTM) | $0.05 | 1 | Weak test. Legitimate stillness is plausible. |

| Contract type | Legitimate unchanged time **(opinion, no source)** | Not legitimate |
|---|---|---|
| Near the money, 0-45 days, TSLA | Fractions of a second to a few seconds | Minutes, or any hold through a $1 TSLA move |
| Delta 0.30 or more | Seconds | A $1 stock move with no change |
| Far OTM, wide spread, or far expiry | Tens of seconds to minutes | An hour; or a move big enough to change delta |

The bot's "two thirds of same-quote cases had a $0.30+ stock move" figure should be split by delta and spread. The
$1+ and delta 0.30+ cases are the strong evidence. The $0.30 cases on low-delta, wide-spread contracts may be quiet markets.

---

## 6. How others judge quote freshness (question 5)

| Method | Who | Detail | Source |
|---|---|---|---|
| **Receive time minus exchange timestamp, with a stock feed as control** | Alpaca users, Aug 2026 | Healthy day: OPRA p50 18.31 ms, p99 237.8 ms, max 1.0 s. Bad days: p50 2-33 s, p99 30-40 s. Stock feed p50 7-10 ms throughout. | [27] |
| Two clocks on every message | Databento | `ts_event` (exchange) and `ts_recv` (vendor receive, UTC, monotonic per symbol). Latency is their difference (an inference; the page gives no formula). | [34] |
| Explicit data type | IBKR | `marketDataType` 1 live, 2 frozen, 3 delayed, 4 delayed-frozen; delayed ticks have their own IDs 66-76. | [32] |
| Explicit flag in the row | Massive | `timeframe`: `DELAYED` / `REAL-TIME`. | [33] |
| Age of an `updated` field | MarketData.app | Under 1 minute = real time; under 20 minutes = 15-minute delayed; 1 day or more = historical. "Test during market hours." | [31] |
| Spot movement and parity probe | FlashAlpha (vendor marketing) | Spot checked for movement every 5 minutes in session; an outside probe every 30 s "treats a spot or options feed that falls behind inside its own session as a failure"; checks "through put-call parity" that the option book prices the same spot. No numeric thresholds published. | [35] |
| Stale series refused, not served | FlashAlpha | HTTP 409 `stale_data` for a historical archive. | [35] |
| Clear stale quotes at the open | QuoteMedia (2018) | "OPRA sends an event around 9am that clears any stale quotes." | [40] |

What is missing in public sources: a published threshold that couples quote age to the stock's move. Every vendor page
read says to calibrate it yourself. A parity caution: one 2024 study (search summary, not read) found parity deviations
that are data-construction artefacts. Use near-the-money pairs and short expiries. **(opinion)**

---

## 7. Likely causes, ranked **(opinion; confidence is my own estimate, sums to 100%)**

| Rank | Cause | Confidence | For | Against |
|---|---|---|---|---|
| 1 | **Webull-side stale or conflated option-quote path.** Per-contract quotes stop updating in Webull's service or cache. Same stress as the 3 s timeouts. | **40%** | `quote_time` is documented as quote-update time, so freezing there means no update arrived. Timeouts stepped up on 10 Nov [38]. Alpaca's Aug 2026 case had the same shape at another vendor [27]. The docs state no cache or rate. | No Webull report; no Webull statement. Cause is unseen. |
| 2 | **Our own pipeline.** Old rows carried forward after a timeout, or a join that reuses a previous row. | **20%** | About 10% of requests time out; a carried-forward row looks like a frozen quote. | The parallel check decides this. Not assessable from outside. |
| 3 | **Entitlement lapse or downgrade** (OpenAPI or account) giving cached or delayed data. | **12%** | The operator's app shows an 18 Nov expiry; vendors differ on silent fallback [31]. | Timeouts began before 18 Nov. App and OpenAPI are separate [3]. Webull docs point to an error, not a delay. A uniform delay does not freeze single contracts. |
| 4 | **Legitimate quiet quotes** for part of the sample. | **8%** as the whole story (higher as a partial cause) | Far OTM, wide-spread contracts can sit still [21][25]. | The strong cases (delta 0.30+, $1+ move) cannot. |
| 5 | **Gateway or CDN caching** of identical requests. | **5%** | `api.webull.com` sits behind CloudFront [38]. A default CloudFront cache key ignores headers and can ignore query strings. [37] | Signed, nonce-bearing requests are normally uncacheable. It would also return the same answer for different symbols, which would be a loud fault. |
| 6 | Other or unknown (upstream OPRA consumer fault inside Webull, a change tied to the 22 Oct extended-hours launch or the 7 Nov doc update). | **15%** | Timing coincidences [6][18]. | Pure coincidence is possible. |

A feed fault outside OPRA is more likely than OPRA itself. OPRA's own metrics show microsecond latency and 99.986%
or better availability in Jul-Aug 2026. [22]

---

## 8. What the operator can check himself (no purchase)

| # | Where | What to look for | Why it matters |
|---|---|---|---|
| 1 | **Webull website** (not the app): log in, avatar top right, **"Advanced Quotes"**, **"Advanced Quotes Center"**, **"OpenAPI Advanced Quotes"** [9] | Is an option or OPRA Real-Time Non-display service listed as active? Its end date? Does it say it renews? Is "25th" that date? | The OpenAPI entitlement is separate from the app grant. The docs do not say where status appears; this is where it was bought. |
| 2 | **App or desktop**, TSLA, Options, options chain: the **"OPRA Real-Time Data"** icon or "Get Started"; then **"Subscription Profile"** [15] | The state he saw ("Free, Authorized, expire 11/18"). Is he "Non-professional"? Is the grant renewed after an options trade? | Tells whether his app real-time lapsed. Separate from OpenAPI, but a lapse in the app may signal the account state. |
| 3 | **Side-by-side test**, same second: pick 3 contracts the bot flagged frozen. Compare the app's bid and ask with the bot's snapshot row. | App moves and API does not: the API path is stale (cause 1 or 2). Both frozen: market or entitlement. | The cheapest outside check. |
| 4 | **Bot config**: the API host | It must be `api.webull.com` (production), not `api.sandbox.webull.com` (15-minute delayed by default) [3]. The 17 Nov report shows `api.webull.com`. | One-line sanity check. |
| 5 | **Calendar** | 25 Nov: his OpenAPI date. Ask support whether it renews on its own. | Avoid a silent lapse on the 25th. |

---

## 9. What to do next (no purchase)

| # | Action | Who | When |
|---|---|---|---|
| 1 | **Run the discriminating tests on data the bot already holds.** (a) Quote age = receive time minus `quote_time`; histogram per day, 10-19 Nov. (b) Parity-implied spot against TSLA at lags of 0-20 minutes; the best lag is the effective delay. (c) Frozen share by day, split by delta and spread. A step on 18-19 Nov points to entitlement. A level since 10 Nov points to Webull's service. A constant 900 s offset proves a 15-minute delay. | Operator or the parallel check | After the close. CLAUDE.md: no builds 09:30-16:00 ET. |
| 2 | **Log three response headers** on snapshot calls: `Date`, `Age`, `X-Cache` (and `Via`). `X-Cache: Hit from cloudfront` or `Age` above 0 would show CDN caching (cause 5). Costs no extra request. | Operator | Next build window. |
| 3 | **Write to Webull Market Data support**, `market-data.api@webull-us.com` [14]. Give 3 examples (contract, request time, returned `quote_time`, bid, ask, TSLA price). Ask: (a) Is our key's option entitlement active, and until when? (b) On production, what does the snapshot return when the entitlement lapses: an error or delayed data? (c) Is the option snapshot cached or conflated, at what rate? (d) What changed around 7-10 Nov? (Doc edit 7 Nov [6]; extended-hours options 22 Oct [18].) (e) Is there a published tier table? (The 17 Nov report found none.) | Operator | Today |
| 4 | **Treat quotes as unverified when stale-looking** until cause is known. A rule for later review, not built now: flag a quote stale when `quote_time` is unchanged and |TSLA move since `quote_time`| x |delta| is at least 6 nickel ticks ($0.30). Fits CLAUDE.md: "Unknown is not zero" and "A 200 response is not health". | Operator decides | After the tests in step 1 |
| 5 | **Do not buy a plan or a second feed yet.** The 17 Nov plan for a trial stays contingent. If a trial happens, run the same three tests on it first (age, parity lag, frozen share). | Operator | Later |
| 6 | **Re-check this report** after Webull replies and after 25 Nov. | | 26 Nov 2026 |

---

## 10. Side findings

| Finding | Source | Why it matters |
|---|---|---|
| The public rate page lists **Get Option Contracts at 60 per 60 s** (production). CLAUDE.md states the bot's listing cap is 240 and the operator's own page shows 1,500. The three do not agree. | [5]; CLAUDE.md section 2 | A 429 opens the reader's 900 s breaker. Ask support which number holds for his key. |
| A paper account alone does not give real-time data on the sandbox host. Sandbox is "15-minute delayed by default". | [4] | Confirms the host check in section 8. |
| OPRA's fee text has a single-person exemption for the category 1 Non-Display fee. | [19] | Refines the 17 Nov remark on ThetaData's $2,000 claim. Not legal advice. |
| Webull's snapshot row has no "delayed" flag, no server time. Massive, IBKR and MarketData.app give one. | [1][31][32][33] | A question for Webull, and a reason to store your own receive time. |
| 17 Nov report fact "OpenAPI options need OPRA Real-Time Non-display" is confirmed word for word. | [3] | |

---

## 11. What was not found

| Not found | Note |
|---|---|
| Any Webull statement on option snapshot cache, update rate or latency | Docs silent [1][2][5] |
| What Webull production does when an option entitlement lapses | Docs say 403 / "Insufficient permission" for missing subscription; nothing on expiry [10][11] |
| The price of the OpenAPI option service | Not on a public page [2][3][9] |
| Any Webull OpenAPI report of stale or frozen options, Oct-Nov 2026 | None on GitHub, StatusGator or searched forums |
| A TSLA-specific NBBO change rate | None published; needs raw OPRA data |
| OPRA metrics for Sep-Nov 2026 | File ends Aug 2026 [22] |
| Whether TSLA is in the current penny class | Not checked; the page read is from 2015 [36] |
| Tradier timestamp fields | Page returned 404; not used |

---

## 12. Sources

Accessed 19 Nov 2026 unless noted. **P** = primary. **S** = secondary. Page text was read through a fetch tool that summarises;
quotes are the tool's verbatim extracts. OPRA PDFs and the Alpaca thread were also read as raw text.

| [n] | Publisher | Date | URL | Type | Used for |
|---|---|---|---|---|---|
| [1] | Webull developer docs: List Option Snapshots | undated | https://developer.webull.com/apis/docs/reference/option-snapshot.md | P | Fields, `quote_time`, 20 symbols |
| [2] | Webull developer docs: Options Market Data | undated | https://developer.webull.com/apis/docs/reference/options-market-data | P | Paid subscription; "under active development" |
| [3] | Webull developer docs: Market Data API Overview | undated | https://developer.webull.com/apis/docs/market-data-api/overview.md | P | OPRA Non-display; independence from app; sandbox 15-minute delay |
| [4] | Webull developer docs: Market Data API FAQ | undated | https://developer.webull.com/apis/docs/market-data-api/faq.md | P | Sandbox delay; 300 requests per 60 s |
| [5] | Webull developer docs: Rate Limits | page added 14 Aug 2026 | https://developer.webull.com/apis/docs/rate-limits.md | P | 300/60 s snapshot; 60/60 s contracts; 429 |
| [6] | Webull developer docs: Changelog | entries to 18 Nov 2026 | https://developer.webull.com/apis/docs/changelog.md | P | 17 Oct limit raise; 7 Nov option snapshot doc edit |
| [7] | Webull developer docs: Data Streaming API | undated | https://developer.webull.com/apis/docs/market-data-api/data-streaming-api.md | P | No options in stream; 5 connections; 3 pushes a second |
| [8] | Webull developer docs: Subscribe (reference) | undated | https://developer.webull.com/apis/docs/reference/subscribe.md | P | `category`: `US_STOCK`, `US_ETF` only |
| [9] | Webull developer docs: Subscribe Advanced Quotes | undated | https://developer.webull.com/apis/docs/market-data-api/subscribe-quotes.md | P | Where to subscribe |
| [10] | Webull developer docs: Market Data Getting Started | undated | https://developer.webull.com/apis/docs/market-data-api/getting-started.md | P | "active OpenAPI market data subscription"; 403 |
| [11] | Webull developer docs: Agent Skills | undated | https://developer.webull.com/apis/docs/AI-friendly-Resources/skills/ | P | `option-snapshot` needs subscription; "Insufficient permission" |
| [12] | Webull developer docs: List Option Ticks | undated | https://developer.webull.com/apis/docs/reference/option-tick.md | P | Tick cross-check |
| [13] | Webull developer docs: Stock Snapshot | undated | https://developer.webull.com/apis/docs/reference/snapshot.md | P | Stock snapshot has `last_trade_time` only |
| [14] | Webull developer docs: Additional Resources | undated | https://developer.webull.com/apis/docs/resources.md | P | Support address; no status page |
| [15] | Webull US Help Center, FAQ 126 | undated, (c) 2026 | https://www.webull.com/help/faq/126-Available-Market-Data | P | Consumer OPRA price; free grant; questionnaire |
| [16] | Webull US: Options Trading | undated | https://webull.com/options | P | Free OPRA tied to options trading |
| [17] | Webull Hong Kong: US options offers | undated | https://www.webull.hk/en/activity/us-options-offers | P (other region) | "delayed by 15 minutes by default". Singapore 30-day rule from a search summary of webull.com.sg |
| [18] | Webull press release via PR Newswire / Finviz | 22 Oct 2026 | https://finviz.com/news/406560/webull-to-introduce-extended-hours-options-trading-expanding-access-beyond-the-regular-market-session | P | Extended-hours options incl. Tesla |
| [19] | OPRA: Fee Schedule (PDF, created 26 Feb 2026) | 26 Feb 2026 | https://cdn.opraplan.com/documents/OPRA_Fee_Schedule.pdf | P | Definitions; fees; exemption; "delayed" |
| [20] | OPRA: Non-Display Use Declaration | undated | https://cdn.opraplan.com/documents/OPRA_Non_Display_Declaration.pdf | P | Non-Display scope |
| [21] | OPRA: BBO Guidelines | undated | https://cdn.opraplan.com/documents/OPRA_BBO_Guidelines.pdf | P | One-cent and ten-contract rules |
| [22] | OPRA: SIP Key Operating Metrics, to Aug 2026 | Aug 2026 | https://cdn.opraplan.com/documents/OPRA_SIP_Metrics_August_2026.pdf | P | Availability, latency, peak rates |
| [23] | OPRA: Policy on the term "Nonprofessional" | undated | https://cdn.opraplan.com/documents/OPRA_Definition_Nonprofessional.pdf | P | Read; definition sits in the subscriber agreements; not used in the text |
| [24] | OPRA: Usage Based Fee Policies | undated | https://cdn.opraplan.com/documents/OPRA_Usage_Based_Fee_Policy.pdf | P | "current" = within 15 minutes |
| [25] | Andersen, Archakov, Grund, Hautsch, Li, Nasekin, Nolte, Pham, Taylor, Todorov, "A Descriptive Study of High-Frequency Trade and Quote Option Data" (Kellogg / Lancaster) | 21 Aug 2020 | https://www.kellogg.northwestern.edu/faculty/todorov/htm/papers/opr.pdf | S (academic, 2015 data) | Quote counts; BBO behaviour |
| [26] | Cboe Insights: The Necessity of Real-Time Options Data for Retail Participants | 3 Feb 2025 | https://www.cboe.com/insights/posts/the-necessity-of-real-time-options-data-for-retail-participants | P (exchange view) | NVDA 15-minute example |
| [27] | Alpaca Community Forum: "Options chain frozen" (staff posts: P; user figures: S) | 7-13 Aug 2026 | https://forum.alpaca.markets/t/options-chain-frozen/19462 | P / S | Closest analogue; lag measures |
| [28] | Alpaca status: Options Market Data Affected | 10-11 Sep 2025 | https://status.alpaca.markets/incidents/nndsynn3ztwv | P | Earlier stale-option incident |
| [29] | StatusGator: Webull | to 19 Nov 2026 | https://statusgator.com/services/webull | S | User reports Nov 2026 |
| [30] | GitHub: webull-inc SDK issues; webull-openapi-mcp | to 19 Nov 2026 | https://github.com/webull-inc/webull-openapi-python-sdk/issues | P (tracker) | No quote-staleness issue |
| [31] | MarketData.app docs: Real-Time Data Not Working | undated | https://www.marketdata.app/docs/api/troubleshooting/real-time-data/ | P (vendor) | Silent 15-minute fallback; age bands |
| [32] | Interactive Brokers: TWS API market data types | undated | https://interactivebrokers.github.io/tws-api/market_data_type.html | P | Delayed / frozen types |
| [33] | Massive docs: Option Chain Snapshot | undated | https://massive.com/docs/rest/options/snapshots/option-chain-snapshot.md | P | `timeframe` flag; plan recency |
| [34] | Databento docs: common fields | undated | https://databento.com/docs/standards-and-conventions/common-fields-enums-types | P | `ts_event`, `ts_recv` |
| [35] | FlashAlpha: Data quality methodology | undated | https://flashalpha.com/methodology/data-quality | P (vendor marketing; weak) | Parity and spot probes |
| [36] | Fidelity: Option Penny Pilot Program | (c) 1998-2015 | https://www.fidelity.com/research/options/optionpplaunch.shtml | P (old) | Tick sizes |
| [37] | AWS docs: Understand the cache key | undated | https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/understanding-the-cache-key.html | P | CloudFront default cache key |
| [38] | This repo: 17 Nov 2026 research report | 17 Nov 2026 | `docs/research/technical-webull-option-chain-latency-and-alternat-2026-11-17/research.md` | internal | Timeout step; host; CloudFront |
| [39] | Webull developer docs: Hosted Display Solution | undated | https://developer.webull.com/apis/docs/market-data-api/hosted-display-solution.md | P | What "Display Solution" means |
| [40] | QuoteMedia support: OPRA options chain market data timing | 23 May 2018 | https://support.quotemedia.com/support/solutions/articles/13000049673-opra-options-chain-market-data-timing-information | P (vendor, old) | Stale quotes cleared near 09:00 ET |

Read, nothing relevant: Intrinio "best practices for developers using real-time options data APIs" (18 Aug 2025,
https://intrinio.com/blog/best-practices-for-developers-using-real-time-options-data-apis).
Search summaries only, not read: Polygon "option quote latency" incident (Nov 2025); a 2024 study on parity artefacts in
OptionMetrics implied volatilities; Webull Singapore and Australia free-OPRA terms.

robots.txt checks (19 Nov 2026, User-Agent `Mozilla/5.0 (compatible; research-check)`): `developer.webull.com` returned 404 (no
file); `www.webull.com` disallows only unrelated paths (`/api/*`, `/policy*` and others; pages read are not on the list);
`www.opraplan.com` allows all; `cdn.opraplan.com` returned AccessDenied (no file); `forum.alpaca.markets` disallows admin paths only;
`www.cboe.com` disallows `/book/` only. `www.sec.gov` blocked the request (rate threshold page); nothing was taken from it.

Staleness: Webull docs and the changelog age fast. Re-check on 26 Nov 2026 and before any purchase.
