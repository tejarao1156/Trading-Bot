# Refutation of data-to-add-for-prediction-2026-11-19.md (independent refuter, read-only)

Written Thu 19 Nov 2026, 18:50 ET (read from `date`). Web and repository read only. I edited no code, setting or process. I wrote only this file.
No personal identifier went into any request. Neutral agent string for the plain requests (`Mozilla/5.0 (compatible; research-check)`). No login, no sign-up, no purchase. I did not read `.env`. I did not open the live database.
Method: I fetched the StockTwits terms, both robots files, the Unusual Whales docs and the one NBER PDF as raw files and read the text myself. The other web pages came through the fetch tool, which returns a small-model summary, so those figures are second-hand. I did not run bot code.
Verdict words: CONFIRMED = exists and matches. PARTLY = exists, but a number or the framing is off (correction given). NOT FOUND = I could not find the claim in the source it cites. WRONG = the source or the repository says something else.

---

## 0. Short answer

1. **StockTwits: POSSIBLY A PROBLEM, and a certain breach of the repository's own rule.** Section 5 of the terms bars automated extraction unless Stocktwits authorises it in writing or through an approved API. The bot's endpoint is a legacy public one. Nothing in writing covers it. The bot ships it enabled, and its source note says nothing about terms.
2. **The report treats this as a "side finding". It is not new.** The repository flagged the same clause on 2-3 Sep 2026 and named the same fix (email the developer address). Eleven weeks later nothing changed. The report also ranks StockTwits third, and says the parser fix needs no word. Both fit badly with its own finding.
3. **The top-ranked item has three defects the report does not state.** Its "exit timing" use is a dead family. Its tape may not be the consolidated tape (the feed's volume is 20.8 to 29.3 million shares a day, and the repository's own brief calls that unverified). Its "$0, already answers" rests on HTTP 200 from a probe that stored key names only.
4. **Four source errors matter.** Reaction speed to news [22] is misread (the paper says the opposite). Unusual Whales API prices are $99 to $375 a month, not $35 to $90. The "$250 a month" figure is not in the docs cited. The Cboe price is findable (about $7,200 a year, unverified).
5. **Counts (section 7): 48 claims checked. 23 CONFIRMED, 16 PARTLY, 5 NOT FOUND, 4 WRONG.**

---

## 1. StockTwits: the verdict, with the exact clauses

### 1.1 What the terms say (official page, fetched as raw HTML, read in full)

Page: `https://stocktwits.com/about/legal/terms/`. Header: "Last Revised: July 10, 2026". The report did not give the date. The 2 Sep research read the same version.

| Section | What it says | Why it matters here |
|---|---|---|
| 5 (title: "No Unauthorized Managed, Automated, or Scraping Access"), operative sentence | "You may not scrape, harvest, mirror, frame, deep-link to, data-mine, or otherwise extract data or content from the Service by automated means except as expressly authorized by us in writing or through an approved API, widget, developer offering, or other product rule." | This is the clause. A poll every 60 seconds is extraction by automated means. |
| 5, first sentence | Bars use of the Service through an unauthorised scraping, automation or signal service. | Not the bot's own case, but it shows the intent. |
| 5, last sentences | Stocktwits may suspend any access method used for unauthorised automated access. You answer for any agent acting for you. | The stated remedy is loss of access. |
| 1 | The "Service" includes APIs. Stocktwits may publish extra terms for APIs. | An API-specific term may exist and be unpublished. I found none (1.3). |
| 6 | Bars circumvention of rate limits or technical measures. | The bot does not circumvent: 60 requests an hour. |
| 8 | Stocktwits may license products derived from public content to financial institutions and investment firms. | They sell this kind of data. Free use for trading analytics is not their stated intent. |

The report's Section 6 puts this in quote marks: "unless Stocktwits authorizes it in writing or through an approved API". That string is not in the page. The real wording is "except as expressly authorized by us in writing or through an approved API, widget, developer offering, or other product rule". The meaning is close. The quote marks are wrong. The report also dropped the words "widget, developer offering, or other product rule", which are the part that could cover the bot's endpoint.

### 1.2 How the bot reads StockTwits (repository)

| Item | Finding | Where |
|---|---|---|
| Endpoint | `https://api.stocktwits.com/api/2/streams/symbol/TSLA.json`. No key. No query string. | `src/tbot/data/sources.py:1668-1671` |
| Rate | `min_interval_s=60.0`, so at most 60 requests an hour (the note says 200 an hour per IP). | same |
| Enabled | Yes. No `enabled=False`. The spec carries no terms switch. | same |
| Terms check in code | None. The note reads "200 req/hour per IP; sentiment only, capped at 0.30 confidence". | same |
| User agent | The fetcher default, `TSLA-PaperBot/0.1 (research)`. No identity, no browser disguise. | `src/tbot/data/fetch.py:102,149,250` |
| Robots check in code | None. The fetcher only handles crawl delays. | `src/tbot/data/fetch.py` |
| Use | Social cluster, reliability 0.20, capped at 0.30 confidence. A draft note (RT-C15) says the model-egress default excludes StockTwits; I found no mention of it under `src/tbot/llm/`. Stored in `news_item` (6,647 StockTwits rows by 2 Oct; the report counts 177,938 news rows in all). | `src/tbot/data/news.py:173,360`; `docs/audit/research/launch/wave-sat/llm_drafts.json` |
| Earlier flag | Research of 2-3 Sep: "s5 bans scraping 'except ... through an approved API' - public API is arguably approved but not explicitly for third-party bots." It lists "StockTwits ('approved API' wording)" as a gray zone and says to confirm by emailing developers@stocktwits.com. | `docs/research/free-legitimate-sources-of-tsla-tesla-moving-news-and-sentim.md` finding 22 and edge cases |
| Rule | CLAUDE.md section 8: "Sources that prohibit automated access are disabled by default with the reason stated in code." Working practice: check robots.txt before adding a source, not after. | `CLAUDE.md` |
| Precedent | `ir_tesla` is disabled by default because its terms were never read ("That is not a prohibition and it is not permission, and the repo rule says which way an unknown falls"). The Nasdaq chain test says: "Recording an unresolved question while continuing to call is not a neutral position: it is the decision, made silently and in the permissive direction." | `tests/test_a_source_shipped_enabled_on_terms_that_were_never_read.py`; `tests/test_a_source_that_answers_is_not_a_source_we_are_permitted_to_call.py` |

### 1.3 Robots and the developer pages (one request each)

| File | Result |
|---|---|
| `https://api.stocktwits.com/robots.txt` | HTTP 301 to `api-gw-prd.stocktwits.com/robots.txt`, then 200, 490 bytes. For `*`: disallows `/advanced/`, `/widgets/`, `/watchers`, `/followers`, `/following`, `/stocks`, `/liked`, `/watchlist` and **`/*?`** (every URL with a query string). The only mention of `/sentiment-api/` is an Allow line under Googlebot, not under `*`. |
| `https://stocktwits.com/robots.txt` | 200, 2,202 bytes. `*` disallows the same paths plus `/c/` and `/cdn-cgi/`. About 20 named crawlers are barred from `/`. |
| `https://api.stocktwits.com/developers` | 200. Says all APIs, docs and terms are under review and no new registrations are taken. Page footer 2021. |
| `https://api.stocktwits.com/developers/terms`, `https://stocktwits.com/about/legal/api-terms` | HTTP 404 both. No API-specific terms page found. |
| `github.com/stocktwits/stocktwits-mcp` (fetch summary) | README says the public API allows 200 requests an hour per IP and needs no key. It says nothing on permitted use of the data. |

Reading: the bot's path is not disallowed for `*` (it has no `?`). So robots allows it. Robots is not the terms. The report's line "does not list the sentiment API section as blocked" is true but thin. It misses `Disallow: /*?`. Any fix that pages with `?max=` or `?since=` (the natural fix for the missed-messages gap the report raises in 4.3) would hit that rule.

### 1.4 Verdict

**Possibly a problem. Not clearly forbidden, not clearly permitted. The ambiguity is real and nobody has resolved it.**

For: the official StockTwits repository documents the keyless endpoint and its 200-an-hour limit. That is an argument that it is an "approved API". The bot is polite (60 an hour, honest agent, no circumvention).
Against: no written authorisation exists. The developer pages say registration is closed and terms are under review. No API terms page exists to point at. The terms and the endpoint's own docs do not meet anywhere.

What is certain, whatever the legal reading:
1. **The repository's own rule says an unresolved terms question means disabled by default.** StockTwits is the opposite: enabled, with a note that never mentions terms. This is the exact pattern the two named tests were written to stop.
2. **The question has been open since 2-3 Sep.** The report calls it a side finding and gives it no history.
3. **The report's recommendation ("get written confirmation, or treat as disabled") is right.** Its ranking and its "needs your word" column do not follow it (section 4).

---

## 2. Check 2: the Webull stock snapshot

| Item | Finding | Evidence |
|---|---|---|
| What the bot sends | `get_snapshot([symbol], "US_STOCK")`. It sends a symbol and a category. It names no field. | `src/tbot/data/webull_quotes.py:2766,3023`; `_STOCK_CATEGORY` line 1464 |
| What the parser takes | `price` (or `close`), `bid`, `ask`, `quote_time`, `open`, `last_trade_time`. | `_stock_print_from`, `webull_quotes.py:2788-2822` |
| What `StockPrint` can hold | Those six values. No size, no volume, no high, no low. | `webull_quotes.py:1008-1036` |
| What the vendor sends | Per the vendor page: `bid_size`, `ask_size`, `volume`, `turnover`, `high`, `low`, `pre_close` and extended-hours and overnight fields. Up to 100 symbols per request. "Real-time" stated, no latency given. | `developer.webull.com/apis/docs/reference/snapshot.md` (fetch summary) |
| What the repository probe saw | `ask, ask_size, bid, bid_size, bps, change, change_ratio, close, eps, eps_ttm, fifty_two_wk_high, fifty_two_wk_low`. That list stops at 12 names in alphabetical order. It does not show `volume`, `high` or `low`. | `docs/audit/webull-data-capabilities.md` lines 48, 208 |
| What is stored | The scan keeps price only (`underlying_last`). Bid and ask are stored only by the held-lot watch recorder (`app.py:2713-2722`). Sizes and volume are stored nowhere. | finer-storage brief 2.2, 216-217 |

Verdict: **CONFIRMED in effect, PARTLY in wording.** "Fetches and throws away" is right about the response. The bot does not request the fields. The vendor returns them and the parser does not pick them up. The repository's own probe proves `bid_size` and `ask_size` only. `volume`, `high` and `low` rest on the vendor page. The finer-storage brief of 18 Nov already said this. The report does not say so.

---

## 3. Claim table

| # | Claim in the report | Verdict | Evidence | Correction |
|---|---|---|---|---|
| A1 | StockTwits terms bar automated extraction unless approved | CONFIRMED | Terms section 5, last revised 10 Jul 2026 | None |
| A2 | The quoted string "unless Stocktwits authorizes it in writing or through an approved API" | PARTLY | Real text: "except as expressly authorized by us in writing or through an approved API, widget, developer offering, or other product rule" | A paraphrase in quote marks. Quote the real clause. |
| A3 | The bot already reads StockTwits | CONFIRMED | `sources.py:1668-1671`, enabled, 60 s floor | Add: no terms text in the note |
| A4 | API-host robots "does not list the sentiment API section as blocked" | PARTLY | File read in full. `*` allows the bot's path. `/*?` is disallowed. `/sentiment-api/` appears only under Googlebot. | Say so. Warn that paging with a query string breaks robots. |
| A5 | Parser keeps text and time, drops the Bullish/Bearish tag, no per-poll count (`sources.py:463-501`) | CONFIRMED | `parse_stocktwits` reads `body`, `id`, `created_at` only | None |
| A6 | Tag drop and missed-message gap presented as two new "side findings" | PARTLY | `docs/audit/DESIGN-premarket-predictor-2026-09-28.md` F6 and section 3.3 (28 Sep): "The StockTwits parser keeps only the message body, and drops StockTwits' own Bullish/Bearish tag." | Not new. Cite F6. |
| A7 | 4.3 "Needs your word: ... No for the parser fix" | WRONG | Storing more fields (tags, user data, counts) from a source whose terms are unresolved deepens the use. The report itself says to switch the source off unless confirmed. | The parser fix needs the same word as the terms question. |
| A8 | CLAUDE.md section 8 says to disable a source whose terms forbid automated access | CONFIRMED | Rule text matches | Understates: the bot is already out of line with it (1.4) |
| B1 | Snapshot drops `bid_size`, `ask_size`, `volume`, `high`, `low` | CONFIRMED | Section 2 | None |
| B2 | "The bot fetches them and throws them away" | PARTLY | The bot names no field. The vendor sends them. | Reword: "the vendor sends them and the parser ignores them" |
| B3 | Tick endpoint: count max 1000, no time filter, side codes undefined, real time not stated | CONFIRMED | `reference/tick.md` (fetch summary) | None |
| B4 | "The Webull key already answers the three endpoints (HTTP 200 on 24 Sep)" | PARTLY | The 24 Sep 23:04 UTC probe (19:04 ET, after the close) lists only the response keys: `instrument_id, result, symbol` for ticks. No row count. The same probe returned 403 `MARKET_DATA_NOT_SUBSCRIBED` for `option_tick`. Eight weeks old. | CLAUDE.md section 2: a 200 is not health. "$0 and already answers" is not shown. Run one read and count rows. |
| B5 | Section 6: Webull tick, depth, snapshot "Usable" because the docs page has no robots rule | PARTLY | `docs/audit/webull-api-terms.md`: the agreement is shown only at app-key sign-up and was not read. Nothing found on long-term storage or recording of quotes. The FAQ does list "market data analysis and backtesting pipelines" as a use. | Robots-only reasoning is the `ir_tesla` pattern. Say the agreement is unread, and cite the FAQ line. |
| B6 | Snapshot: 100 symbols a request, real time | CONFIRMED | `reference/snapshot.md` | None |
| C1 | [5] Chordia, Roll, Subrahmanyam: order flow predicts 30 / 10 / 5 min in 1996 / 1999 / 2002 | CONFIRMED | CFA Institute digest. Sample: 150 large NYSE stocks, TAQ, three years. | Add the sample. It is NYSE large caps, before TSLA's era. |
| C2 | [9] Pan, Poteshman: more than 40 bp next day, more than 1% next week | CONFIRMED | NBER w10925 page. Data from the Chicago Board Options Exchange, buyer-initiated opening volume, low against high put-call ratio. Sample years (1990-2001) are not on that page; a search summary gives them. | Say "quintile spread, risk adjusted, CBOE public-customer open-buy volume" |
| C3 | No post-2005 out-of-sample test found | CONFIRMED | My own search found none either | None |
| C4 | [18] StockTwits sentiment change in the first half hour predicts the last half hour of the S&P 500 ETF | CONFIRMED | Renault, J. Banking & Finance 2017 (abstract) | The horizon is about five hours, not 15 to 60 min. The report cites it for a 15-60 min question without saying so. |
| C5 | [1] "Average R-squared about 65% in the same 10-second interval" | NOT FOUND | The abstract page gives: 50 US stocks, TAQ, "short time intervals", a linear relation. No R-squared, no 10 s. | The figure may be in the paper body. The report grades it A (abstract). Do not present it as read. |
| C6 | [3] "several minutes" and "decays rapidly" | PARTLY | Abstract: "short-term horizons" and "decays rapidly". It gives no length. | Drop "several minutes" |
| C7 | [8] VPIN is a mechanical function of volume | CONFIRMED | Kellogg page: predictive content "due primarily to a mechanical relation with the underlying trading intensity" | None |
| C8 | [4] Gould, Bonart: considerable gain for large-tick stocks, moderate for small-tick | CONFIRMED | arXiv abstract | None |
| C9 | TSLA is a small-tick stock (I) | NOT FOUND | No measurement. The class depends on spread against tick. A spread of one to two cents on a one-cent tick is not clearly small-tick. | The repository holds 5-second bid and ask while a lot is held. Measure it. |
| C10 | [15] short-run reversal under an hour; "sign is reversal" | PARTLY | Abstract: the headline is continuation at half-hour lags that are exact multiples of a trading day, lasting at least 40 days. The reversal under an hour is attributed to liquidity imbalances **and bid-ask bounce**. | Bid-ask bounce is a quote artefact. A buyer who pays the spread cannot harvest it. The 4.4 test uses the sign without this caveat. |
| C11 | [22] "Most of the reaction is in the first 5 seconds against 120 seconds" | WRONG | I extracted the PDF text (von Beschwitz, Keim, Massa, "Media-Driven High Frequency Trading", 2013, Dow Jones articles). Page 11: "After 10 seconds, 35.7% of the total reaction is incorporated into prices when RavenPack is live, while it is only 28.4% before April 2009." Page 3: the first-5-second share rises by 1.3 points, "10% relative to the mean", so the mean is about 13% (my arithmetic). Volume: 0.5 points is 9%, mean about 5.6%. | Only about a third of the 120 s reaction is in by 10 s. The paper says nothing on 15-60 min. The #5 test may still end with "the move came first" (the bot's feeds lag 0.8 to 2.6 min or more), but the stated reason is false. |
| C12 | [11] options do not lead stocks | CONFIRMED | Muravyev, Pearson, Broussard: "no economically significant price discovery occurs in the option market" | None |
| C13 | [12] first 30 min of option trading predicts the rest of the day, strongest in small stocks with wide stock spreads | CONFIRMED | Bergsma et al. abstract | The horizon is the rest of the day |
| C14 | [14] signed crossing-network trades predict 15-120 min in less liquid stocks | CONFIRMED | Nimalendran, Ray abstract | None |
| D1 | Databento Standard is $199 a month | CONFIRMED | Jan 2025 pricing post; intro-to-US-equities post | None |
| D2 | Standard lists 12 months of "L0 and L1" history | PARTLY | The intro post says 12 months of L0 and L1, one month of L2 and L3. The Jan 2025 post gives no month counts. A search found the catalog and pricing pages disagree on depth. | The vendor sources conflict. Ask the vendor or read the live page before planning on 12 months. |
| D3 | "from $0.40/GB" | NOT FOUND | The pricing page returned only its title. The repository's own priced design shows OPRA trades at $280 a GB. | The cost of the fast path is unknown. Per-GB price varies by dataset and schema. |
| D4 | Fast path: buy Standard ($199 a month) | PARTLY | Search summary: usage-based historical data has no subscription fee. The repository account is a grant account with a $100 host ceiling (`databento.py`; `data-purchase-design-2026-10-16.md`). $199 is above that ceiling. | The plan may not be needed for a one-off history pull. If it is, it breaks the ceiling. Neither point is in the report. |
| D5 | Unusual Whales: page lists no API price; "$35 to $90 a month" | WRONG | `unusualwhales.com/public-api` (fetch summary): API Options Starter $99, API Basic $150, API Advanced $375 a month. The vendor's own post of May 2025: Trial $50 a week, Basic $150, Advanced $375. WebSocket is Advanced only. The $35-90 figures are consumer-site plans. | Cost is 2x to 10x the report's range |
| D6 | UW "own docs say historical option trades cost $250 a month for the full market" | NOT FOUND | I read `llms.txt` (96 KB) and the Full Tape page (79 KB) as raw text. No "$250". The Full Tape page says lookback depends on plan, data since 1 Jan 2022. The public-api page lists 1 to 2 years of history inside the $99-$375 plans. A search attributes $250 to "a mirror of the API docs". | Cited source does not say it. Drop it or cite the mirror as secondary. |
| D7 | UW: individual use; automated trading not addressed | CONFIRMED | Pricing FAQ: individual use. Public-api page: "strictly for personal use". | None |
| D8 | Cboe Open-Close 10-min history from Oct 2019 (C1) and Jan 2020 (C2, BZX, EDGX) | PARTLY | The enhancement page gives those dates. The product page `volume-summary-data` gives C1 10-minute from 2011-01-03, C1 1-minute from 2019-10-07, and BZX, C2, EDGX 10- and 1-minute from 2019-03-01. | Two pages disagree. The report's "1,700 sessions" is the low end. |
| D9 | Cboe Open-Close price "not listed; a quote is needed" | PARTLY | Not on the pages the report read. A search found a DataShop page for a C1 annual subscription with a $7,200 subtotal, and a fee-schedule line of about $1,000 a month (garbled table, grade A). | A price scale exists. "Cheapest to test" (3, last line) is not true for row 5. |
| D10 | Cboe exchanges only | CONFIRMED | Product pages | This is a coverage limit: four of the US option exchanges. The share of TSLA volume is not measured here. The test sample is partial. |
| D11 | Massive Stocks Advanced $199, individual use, real time, WebSocket | CONFIRMED | `massive.com/pricing` | None |
| D12 | Alpaca free: IEX only, latest 15 minutes; Algo Trader Plus $99 | CONFIRMED | Alpaca docs | None |
| D13 | "The PDF tools on this host are missing" | WRONG | `pypdf` imports under `python3 -I` here. The fetch tool saved the NBER PDF and I extracted its text. | The limit was avoidable. It hid the [22] misreading. |
| E1 | B-entry: 50.7% at 30 min, 230 of 454, p = 0.81, 17.6 to 23.7 bp | CONFIRMED | `B-entry.md` lines 17, 76, 95 | None |
| E2 | SPY one-minute lead on TSLA +0.009, 26 sessions | CONFIRMED | `vix-signal-research-2026-11-19.md` lines 33, 125 | None |
| E3 | Row 1 "Dead? Not dead. Not tested." | PARTLY | Not dead for direction (new data tier, `direction_filters_on_tape`). But ledger W6 already named VWAP and order flow and said they are "blocked: this bot has no Level 2 or tick-level trade data". The report does not cite W6. | Cite W6. It is the reason the question was never tested. |
| E4 | "Best use of new data: exit and entry timing" (0.4), outcome for exits "the mean bid change of held lots after the feature flips" (4.1) | PARTLY | Dead family `exit_tuning_on_current_entries`: dead until "an entry that has passed the frozen Half B hold-out test". The report cites two families (`direction_filters_on_tape`, `realised_volatility_regime`) but never names this one against its own #1 use. | State it, or give a `stated_reason`. The dead-families file says a rule in a dead family is refused without one. |
| E5 | Credences: tape timing 8%, signed prints 4%, StockTwits direction 2% | NOT FOUND | No evidence in the report supports 8%. The ledger's class prior is 2% to 6%, central 3% (LL21). Options-flow signals sit at 3% (T05). Published intraday edges are 2 to 6 bp a day gross (LL11). The report's own sources say order-flow information is gone in 5 minutes (2002) and "decays rapidly". "Timing aid" has no pass criterion. | 8% is above the class prior and against the report's own evidence. |
| E6 | Ranking follows credence times use over cost | PARTLY | See section 4 | Order is not derived. #5 is not new data. |
| E7 | Operator "great great i want this" used to rank #1 | PARTLY | The words answered "TSLA is stored only as 1-minute bars" (finer-storage brief header). They are about storing finer price movement, not trade-sign order flow. | Do not read them as a vote for the tape |

---

## 4. Ranking and credences

| Question | Finding |
|---|---|
| Does 8% follow the evidence? | No. See E5. It is the report's highest number and it has the weakest support. |
| Does the order follow the stated rule? | No. #3 (StockTwits, direction 2%) ranks above #4 (context, 3%). Row 4 and row 5 (4% each) are bundled as #2, though row 5 needs a vendor quote near $7,200 a year and row 4's Webull route is the unread-entitlement one. The report gives no "size of the use", so the product is not computed. |
| Is #3 consistent with the report's own terms finding? | No. The report says "confirm in writing or treat as a disabled source". It still ranks it third and puts "No" under "needs your word" for the parser fix. |
| Is #5 new data? | No. The report says "a test of existing data, not new data". The question was "which new data". It also has a credence of 2% and an 80% chance of a null that the report states beforehand. |
| Is #1's data complete enough for its own feature? | Not shown. See section 5, items 1 and 2. |
| Does any top-5 item repeat a dead family or ledger result without saying so? | **Yes.** #1's exit use is `exit_tuning_on_current_entries` (E4). #1 skips ledger W6 and LL11 (E3, E5). #3 skips design note F6 (A6). #5 skips the repository's own n=1 measurement in `pm-c-premarket-predictor.md`: on 2 Oct "the price led the news by 1 to 3 minutes". That measurement supports the report's expected null and the report does not cite it. #2 does cite T05. #4 cites M4, M6 and F6. |

---

## 5. What the report missed

| # | Missing item | Evidence |
|---|---|---|
| 1 | **Tape completeness.** The finer-storage brief says the bar volume on this feed is 20.8 to 29.3 million shares a day and that it is "Not verified: that the price is the consolidated tape". The report never says this. Its features (a) and (c) divide by total volume and count volume at the ask. A partial tape biases both. | `finer-tsla-storage-2026-11-18.md` lines 169-170, 237, 374 |
| 2 | **The 1,000-tick cap against TSLA's print rate.** The tick call returns at most 1,000 ticks, has no time filter and no trade id. The report notes the join problem as an "unknown". It does not compare the cap with the number of prints in a busy minute. If a minute holds more than 1,000 prints, every poll loses prints silently, and the "30 sessions can decide" line fails. | `reference/tick.md`; finer-storage brief 2.5 |
| 3 | **Sign needs quotes.** Side code meanings are unknown (example "N"). The usual fallback infers sign from the quote at trade time. The bot holds no quotes at that resolution except the 5-second watch while a lot is held. The report says "store unknown as unknown" but not that the main feature may be uncomputable. | `reference/tick.md`; finer-storage brief 217 |
| 4 | **Databento coverage.** The report says XNAS.BASIC carries TRF prints. It does not say which dataset gives the full tape. A Nasdaq-only set would repeat item 1. | report row 10 |
| 5 | **StockTwits terms history and consequences.** Nothing on the 2-3 Sep flag, the repository's `ir_tesla` and Nasdaq precedents, the section 8 clause (they license derived data to firms), the section 5 remedy (access suspended), or `Disallow: /*?`. | section 1 |
| 6 | **Independence of windows.** 4.1 counts 3,000 windows as if independent (standard error 0.9 points). Windows in one session share trend and volatility. 4.2 says "if independent"; 4.1 does not. | 4.1 "Sessions needed" |
| 7 | **The repository's own cost evidence.** LL11 (published edges 2 to 6 bp a day gross) and LL21 (2% to 6% class prior) are the two closest ledger rows to the whole question. Neither is cited. | ledger lines 252, 262 |
| 8 | **Heston et al. continuation.** The report uses the paper's reversal line only. The paper's headline is continuation at 24-hour multiples. That is free to test on stored bars. It may fall under `time_of_day_alone`. The report neither tests nor files it. | C10 |
| 9 | **Webull agreement unread.** See B5. | `webull-api-terms.md` section 2 |

---

## 6. What the report got right

1. The core finding: no data type has a published 15-60 minute result that beats an option buyer's costs. Every source I checked agrees (C1, C2, C6, C7, C12).
2. It labels its figures M, I and O and says which web pages were summaries.
3. It says "needs your word" for SPY/QQQ, vendor load and purchases.
4. It states the order-flow information decays (30 to 5 minutes) correctly.
5. Repository numbers (E1, E2) match their files.
6. Its Massive, Alpaca, Chordia, Pan-Poteshman, Renault, VPIN, Muravyev, Bergsma and Nimalendran rows are right.

---

## 7. Counts

Claims checked: 48 (table rows A1 to E7).

| Verdict | Count | Rows |
|---|---|---|
| CONFIRMED | 23 | A1, A3, A5, A8, B1, B3, B6, C1, C2, C3, C4, C7, C8, C12, C13, C14, D1, D7, D10, D11, D12, E1, E2 |
| PARTLY | 16 | A2, A4, A6, B2, B4, B5, C6, C10, D2, D4, D8, D9, E3, E4, E6, E7 |
| NOT FOUND | 5 | C5, C9, D3, D6, E5 |
| WRONG | 4 | A7, C11, D5, D13 |

Item 3 sources, by name:

| Source | Verdict |
|---|---|
| Chordia, Roll, Subrahmanyam | CONFIRMED |
| Pan and Poteshman | CONFIRMED |
| StockTwits on the S&P 500 ETF (Renault) | CONFIRMED (horizon not 15-60 min) |
| Databento Standard price ($199) | CONFIRMED |
| Databento history depth (12 months L0/L1) | PARTLY |
| Unusual Whales pricing | WRONG |
| Cboe DataShop pricing and dates | PARTLY |

---

## 8. Limits of this refutation

1. Web figures other than the raw files named in the header came through a small-model summary. A summary can drop a number. Where I say NOT FOUND for an abstract page (C5), the figure may sit in the paper body.
2. Databento, Cboe and Unusual Whales prices change. Mine are as of 19 Nov 2026 and some rest on search summaries (D2, D6, D9). Check the live page before any buy.
3. I did not test whether the StockTwits endpoint is an "approved API". Only Stocktwits can say. The right step is the one the 3 Sep research named: ask `developers@stocktwits.com` in writing. I sent nothing.
4. I did not open the live database, so I could not measure TSLA's tick size against spread (C9), the StockTwits missed-message rate or the TSLA print rate (section 5, item 2). All three can be measured from files the bot already writes.
