# What new data could help predict TSLA's next 15 to 60 minutes (19 Nov 2026)

Written Thu 19 Nov 2026, 18:35 ET (read from `date`), after the close. Research agent. Read-only.
I changed no code, setting, process or database. I wrote only this file.
I used the default fetch and search tools. No name, email or account id went into any request.
I opened no login page, no sign-up page and no paid page. I used no API key. I did not read `.env`.
I did not run any bot code and did not open the live database.
Style: ASD-STE100. "bp" means basis point (0.01%) of the TSLA price.

**Labels.** **(M)** Measured: a repository file or a source page shows it. **(I)** Inferred: my reading of facts.
**(O, x%)** Opinion with a credence. A credence here is my chance that the data, after one pre-registered
out-of-sample test, improves net profit per trade. It is not a measurement.

**Read grades for web sources.** **R** = I fetched the page (the fetch tool returns a small-model summary, so figures
are second-hand). **A** = I saw an abstract or a search summary only. **S** = secondary (blog, vendor, press).
I read no full academic paper: the PDF tools on this host are missing. Check any figure in section 8 before you quote it.

Short answer first, then tables.

---

## 0. Short answer

1. **No data type below has a published result that predicts a large single stock's direction over 15 to 60 minutes
   and also beats an option buyer's costs.** I looked for one in 14 families. I did not find one. (I, from sections 3 and 8.)
2. **The information that exists decays too fast.** Order flow predicted returns for 30 minutes in 1996, 10 minutes in
   1999 and 5 minutes in 2002 (A, [5]). Newer work says "several minutes" and "decays rapidly" ([3]). Today it is
   probably seconds. The bot holds for 15 to 60 minutes and needs about 17.6 to 23.7 bp to break even (M, B-entry).
3. **The data with a real mechanism works on a different clock.** Option volume predicts the next day and week
   (Pan and Poteshman: more than 40 bp next day, more than 1% next week, 1990-2001, [9]). Short interest works over
   20 days ([19]). News is priced in seconds ([22]). Neither fits a 15 to 60 minute hold.
4. **Best use of new data: exit and entry timing, not direction.** The B-entry study found direction is a coin flip
   (50.7%, 454 windows) and that the losses come from the path (M, B-entry section 0). Short-horizon order flow is
   the only new data with a mechanism for the path (I). It is also the cheapest: the bot's Webull key already offers it
   (the endpoints answered HTTP 200 on 24 Sep; real time is not verified).
5. **Ranked shortlist (section 4):** (1) TSLA trade tape and best-quote sizes, (2) signed option prints,
   (3) StockTwits attention and sentiment from rows already stored, (4) market-context record (needs your word for
   SPY/QQQ), (5) news-arrival latency test on rows already stored.
6. **Expected result of every test: nothing.** My credences are 2% to 8% (section 3). The repository's bar is 70%.
   I list them so you can choose the cheap ones, not because I expect a profit.
7. **Two side findings.** (a) StockTwits terms bar automated extraction unless Stocktwits approves in writing or
   through an approved API (R, [31]). The bot already reads StockTwits. CLAUDE.md section 8 says to disable a source
   whose terms forbid automated access. Get written confirmation or switch it off. (b) The bot's StockTwits parser keeps
   only the message text and time. It drops the user's Bullish/Bearish tag and does not record how many messages a poll
   missed (M, `src/tbot/data/sources.py:463-501`).
8. **SPY, QQQ, futures and index data as an input feature need your word.** You removed SPY/QQQ from the bot's
   Webull requests today. I mark every row where this applies.

---

## 1. What the repository already says (so nobody repeats it)

| Item | Result | Source |
|---|---|---|
| Direction of `long_term` at 15, 30, 60 min | Coin flip. 50.7% at 30 min, 230 of 454 independent windows, p = 0.81. Needs 61% to 66% to break even. | (M) `docs/research/losing-trades-2026-11-19/B-entry.md` section 0 |
| Cost hurdle per trade | 17.6 bp of TSLA (spread and fees) to 23.7 bp (with decay) | (M) B-entry section 0 |
| Inputs already recorded (IV, IV change, skew, GEX, open-drive state, distance from open) | None separates good from bad entries. Cells of 14 to 41 windows. | (M) B-entry section 0 |
| Options flow, put/call, skew, gamma walls, term structure vs next hour | 0 of 10 survive Holm on 8 sessions. Flow mirrors the last 30 minutes of price: partial correlation with next hour +0.05 to +0.07. Closed until 30 forward healthy sessions. | (M) ledger T05, `flow-signals-2026-10-16.md` |
| Cheap direction filters on the 8-year tape (overnight, opening range, vol regime, FOMC, premarket) | 0 of 11. 357 trials. Dead family `direction_filters_on_tape`. Reopens only with "a new data tier (not 1-minute prints)". | (M) `dead-families.json`, ledger T01 |
| Pre-market predictability | 1,659 sessions, 322 trials, none tradeable | (M) `dead-families.json` |
| SPY one-minute return vs TSLA next minute | Correlation +0.009 (interval -0.011 to +0.032), 26 sessions, Webull tier | (M) `vix-signal-research-2026-11-19.md` section 2 |
| SPY/QQQ context for MACD/RSI | 0 of 24 and 0 of 8. Not tested for `long_term`. | (M) ledger M4, M6, F6 |
| VIX | Credence 5%. No lawful feed (Cboe forbids automatic extraction). VIXY (ETF) is readable on the Webull key. | (M) VIX note section 2; `new-strategy-rules-2026-11-18.md` F7 |
| Realised or implied volatility regime | Priced. TSLA implied minus realised -0.7 vol points. Term-structure inversion widens the range but the premium widens by the same factor. | (M) ledger T05, T08, W3 |
| LLM (Jev) as a decider | No predictive value shown | (M) ledger T10 |

**What the bot already stores about TSLA** (M, `minute-indicator-store-2026-11-19.md` section 1 and
`finer-tsla-storage-2026-11-18.md` section 1):

| Stored | Detail |
|---|---|
| 1-minute bars with volume | 390 a day, all sessions since 28 Sep |
| Option book per cycle | bid, ask, sizes, IV, greeks, volume, `last`, in a research band. Gaps when the chain was refused (0.3 to 1.0 MB on 10-17 Nov). |
| `chain_summary`, `gex_levels` | spot, ATM IV, put/call OI ratio, GEX. OI is T-1. |
| News | titles and times only (177,938 rows). StockTwits median lag 0.8 min; wires 2.6 min. |
| Stock bid and ask | only in the held-lot watch (5 s), only while a lot is held |
| **Dropped at parse** | stock `bid_size`, `ask_size`, `volume`, `high`, `low` (the vendor returns them) |

---

## 2. The horizon problem in one table

The question is not "does this data have information". The question is "does it still have information
15 to 60 minutes later, and is it larger than 17.6 to 23.7 bp".

| Data | How long the published information lasts | Fit to a 15 to 60 min hold | Source |
|---|---|---|---|
| Order flow imbalance, same interval | Explains the move already made. Average R-squared about 65% in the same 10-second interval. This is not a forecast. | None (contemporaneous) | [1] (A) |
| Lagged order imbalance | 30 min in 1996, 10 min in 1999, 5 min in 2002 | Poor, and shrinking | [5] (A) |
| Cross-asset order flow | "short-term horizons", "decays rapidly", several minutes | Poor | [3] (R, abstract) |
| Deep-learning order flow models | "approximately two average price changes" | None | [2] (A) |
| Queue (best-quote size) imbalance | Direction of the next mid-price move | None | [4] (A) |
| Order book beyond the best quotes | About 22% of price discovery (ASX, 2009) | Unknown | [7] (A) |
| Index futures lead over cash | Hasbrouck estimates at 1-second resolution and finds the E-mini dominates price discovery. An old study found a 5-minute futures lead over the index; I read that as a stale-index effect (I). | None for TSLA | [16], [17] (A) |
| Headline news | Most of the reaction is in the first 5 seconds against 120 seconds | None for a poller with minute lag | [22] (A) |
| Option volume (signed, open-buy) | Next day and next week, cross-section of stocks | Weak (hours to days) | [9] (A) |
| Short interest, borrow | 20 trading days. Published 7 business days after settlement. | None | [19], [34] (A) |
| Short-run reversal | "temporary liquidity imbalances lasting less than an hour" | Same size as the hold. Sign is reversal. | [15] (A) |

(I) Reading: only the last row has the right clock, and it says the sign of the last 30 minutes' move tends to
reverse. The bot's rule is a momentum sign from the open. The repository's own 8-session test found a
preceding-30-minute return with rho -0.27 against the next hour (M, flow note finding 4). This is not new data.

---

## 3. The candidate table

"Dead?" uses `dead-families.json` and the ledger. "Have?" says what the bot already holds. Credence is (O):
the chance that a pre-registered out-of-sample test finds a rule that improves net profit per trade.

| # | Data | Published or measured evidence for TSLA-like stock, 15 to 60 min | Cost and where | Have? | Dead? | Credence (O) |
|---|---|---|---|---|---|---|
| 1 | **Stock trade tape** (trade-sign imbalance, share of buys at the ask, large prints) | Contemporaneous: strong [1]. Predictive: 5 to 30 min and shrinking [5]; "decays rapidly" [3]. Not shown net of an option buyer's cost. VPIN, a famous volume-bucket version, was shown to be a mechanical function of volume [8]. | **$0**: Webull `stocks/ticks/list` (time, price, size, side), already answered HTTP 200 on 24 Sep. History: Databento Standard, $199 a month, lists 12 months of "L0 and L1" history [28]. | Not stored. Tape never kept. | Not dead. Not tested. | Timing aid 8%. 30-60 min direction 2%. |
| 2 | **Best-quote sizes and imbalance** (L1), 5-second sampling | Next-move direction at seconds [4]. Moderate gain for small-tick stocks; TSLA at about $400 with a $0.01 tick is small-tick (I). | **$0**: Webull stock snapshot already carries `bid_size`, `ask_size`, `volume`. The bot drops them. | Fetched, thrown away | Not dead | 3% |
| 3 | **Stock order book depth** (L2) | Book beyond best quotes adds about 22% of price discovery (ASX 2009) [7]. No TSLA result. | Webull `depths/list`, default 10 levels per the docs [25]. In the first 24 Sep probe the sandbox refused depth above 1; later runs answered. One-device rule for streams. | No | Not dead | 2% |
| 4 | **Signed option prints** (aggressor side, size, sweeps, premium, share bought at the ask) | Cross-section, next day and week: [9], [10]. Intraday: first 30 min of option trading predicts the rest of the day, strongest in small stocks with wide stock spreads [12]. TSLA is the opposite case (I). Options do not lead stocks in price discovery [11]. No study of sweeps found. | Webull `options/ticks/list` (one contract per request, 60 a minute, no time filter, side codes "B S G L N" unexplained; one earlier probe on another key got HTTP 403 "not subscribed to US_OPTION", so check the entitlement). Unusual Whales API: full tape per date, side and sweep tags, individual use only; price not on the page I read. | Part: volume change and `last` vs bid/ask inside the snapshot (the T05 flow). No side. | Options flow closed until 30 forward healthy sessions (T05). Signed prints are a new tier. | 4% |
| 5 | **Opening vs closing option volume, by buyer type** (the Pan-Poteshman signal) | Strongest published options signal: more than 40 bp a day for top against bottom put/call quintile, 1990-2001 [9]. Not shown for 2020s or one mega-cap. | **Cboe DataShop Open-Close, 10-minute interval**, history from Oct 2019 (C1) and Jan 2020 (C2, BZX, EDGX). Buy/sell, open/close, customer type [30]. Price not listed. Not real time. Cboe exchanges only. | No | Not dead (new tier) | 4% (as history only) |
| 6 | **Market context**: S&P and Nasdaq futures, SPY, QQQ, sector ETFs | The E-mini dominates price discovery at 1-second resolution [16]. Bot's own SPY to TSLA one-minute lead +0.009 (M). 0 of 8 for MACD/RSI context. **Needs your word for SPY/QQQ.** | $0 if SPY/QQQ ride in the stock snapshot request (up to 100 symbols per request, M, finer-storage brief 2.1). Futures: the Webull stream lists futures; entitlement untested. | SPY/QQQ bars until today | Partly (M4, M6 for MACD/RSI only) | 3% |
| 7 | **Dollar and rates moves** | No intraday TSLA evidence found. | Not researched for a lawful free real-time feed. | No | Pre-FOMC drift weakened since 2016 [23]. FOMC 0 of 11 on tape (T01). | 1% |
| 8 | **VIX level, VIX futures, term structure** | Daily and longer, small, period-dependent [VIX note]. TSLA term-structure range effect is priced (T05 H10). | VIX index: no lawful feed (Cboe forbids automatic extraction). VIXY (ETF) via Webull works. | No | Nearest dead family: `realised_volatility_regime` | 5% (the VIX note's figure) |
| 9 | **Short interest and borrow fee** | 1.16% over 20 days for heavy against light shorting [19]. Not a 15 to 60 min effect. | FINRA short interest: twice a month, 7 business days late. FINRA daily short-sale volume: free for non-commercial use, posted by 18:00 ET the same day [34]. Borrow fee: no free API found. | No | No | 1% |
| 10 | **Dark-pool and off-exchange prints** | Signed crossing-network trades predict 15 to 120 min in less liquid stocks; liquid stocks and blocks carry less [14]. Retail-trade identification from sub-penny prices finds about 35% of retail trades [20]. | Venue ID not in Webull tick page. Databento XNAS.BASIC carries TRF prints (R). Unusual Whales has a dark-pool endpoint. | No | Not dead | 2% |
| 11 | **Retail attention and sentiment** (StockTwits count and Bullish share; Reddit) | StockTwits sentiment change in the first half hour predicts the last half hour of the S&P 500 ETF [18]. No TSLA 15 to 60 min result found. | StockTwits: free endpoint the bot already polls; terms issue (section 6). Reddit: not usable (section 6). | Text and time only. Sentiment tag dropped. | Not dead | 2% |
| 12 | **Timestamped news and sentiment** | Reaction is in seconds [22]. Negative news has a delayed reaction at days to weeks (A, search summary). | Already read: RSS, SEC, NHTSA, halts, StockTwits. | Yes, with minute-level lag | T10 (LLM) dead for now | 2% |
| 13 | **Company events** (deliveries, filings, CEO posts on X) | Most careful Musk-tweet event study: no significant effect, 33 events [24]. Deliveries and earnings move the range, not a priced direction. | X: not usable (section 6). EDGAR, NHTSA, calendars: already read. | Yes, except X | R17 and event calendars exist | 2% |
| 14 | **Pre-market and overnight moves; macro calendar times** | Dead on 1,659 sessions. Calendar times raise range, not direction. | Webull snapshot carries pre-market and overnight fields (R, [25]). | Calendars yes. Pre-market recorder off. | **Dead** (`direction_filters_on_tape`) | 1% |

(O, 85%) None of these reaches 70%. Rows 1, 2, 4, 5 and 11 are the cheapest to test.

---

## 4. Ranked shortlist (top 5)

Ranking rule (O): expected value is credence times the size of the use, divided by cost and effort.
Cheap and quick tests come first. A test that can only end in "no" still has value: it closes a question.

### 4.1 First: TSLA trade tape and best-quote sizes (rows 1, 2)

| Item | Detail |
|---|---|
| What | A record of TSLA trades (time, price, size, side) and of best bid/ask with sizes, in a JSONL file per session. Not a new table (CLAUDE.md: a new table costs Postgres reconnect time, M, minute-store note section 0 row 8). |
| Why it ranks first | $0 data cost. The Webull key already answers the three endpoints (M, `webull-data-capabilities.md`: `stock_snapshot` and `stock_tick` OK). It is the only new data with a mechanism for the path of a held lot, which is where the losses are (M, B-entry). It matches item 28 of the plan. On 18 Nov you said of finer TSLA storage "great great i want this", and asked for the report before any build (M, finer-storage brief header). |
| Evidence | Strong for the next few seconds ([1], [4]). Weak and shrinking at 5 to 30 min ([5]). None net of an option buyer's cost. |
| Features to pre-register | (a) net signed trade volume over the last 1, 5 and 15 minutes divided by total volume; (b) average (bid_size - ask_size) / (bid_size + ask_size) over the last 60 seconds; (c) share of volume at or above the ask. One sign each. |
| Outcome | TSLA return at +5, +15, +30, +60 minutes from stored bars. For exits: the mean bid change of held lots after the feature flips. |
| Controls (so VPIN's trap does not repeat, [8]) | Control for volume and for the preceding 30-minute return (the T05 flow features were 0.47 correlated with it, M). |
| Fast path | Buy history instead of waiting. Databento Standard ($199 a month) lists 12 months of "L0 and L1" history (R, [28]). I read those tiers as trades and top-of-book (I). One year is about 250 sessions. The repository already holds a Databento account and a $100 budget guard (M, `data-purchase-design-2026-10-16.md`). Databento's free cost estimate gives the exact price first. A later Databento roadmap post says some L2/L3 history was pulled from Standard (A), so confirm the plan page. My size guess for one year of TSLA trades plus top-of-book: about 10 to 20 GB raw (O, not measured). The page I found lists history "from $0.40/GB" ([28], A). |
| Forward path | Slice 1 of the finer-storage brief: store the sizes, volume and receive time the bot already fetches once a minute (zero new requests). Slice 2: a 5-second stock sampler (12 requests a minute on its own counter; the bot's own cap for that endpoint is 30 a minute). That adds vendor traffic, so it needs your word (CLAUDE.md R4 entry: a 429 opens the reader's breaker for 900 s). |
| Sessions needed | History: 0 extra, 250 sessions at once, about 3,000 windows, standard error 0.9 points, sees an edge of 2.5 points. Forward: 30 sessions gives about 360 non-overlapping 30-minute windows (B-entry counted 454 over 38 sessions, so about 12 a session). That detects a hit rate of 57% or more with about 80% power. It cannot see 52%. A rule needs 61% or more to pay (M), so 30 sessions can decide the question that matters. |
| Unknowns to settle first | What the Webull tick `side` codes mean (the page points to a "trade direction" section I could not see; example value "N"). Whether the tick feed is real time. No trade id and no time filter, so two polls overlap and cannot be joined without guessing (M, finer-storage brief 2.5). **Unknown side is stored as unknown, never as buy or sell** (CLAUDE.md section 2). |
| Needs your word | Yes for the 5-second sampler and any purchase. No for slice 1. |
| Credence (O) | Useful exit or entry timing: 8%. 30 to 60 minute direction: 2%. |

### 4.2 Second: signed option prints (rows 4, 5)

| Item | Detail |
|---|---|
| What | Option trades with aggressor side, size, premium and sweep flag for TSLA near the money. Optionally the Cboe open/close buyer-type buckets. |
| Why second | It has the strongest published information link of any candidate, but at a daily to weekly clock ([9], [10]). The intraday studies favour small stocks with wide spreads ([12]); TSLA is the reverse (I). Options do not lead the stock ([11]). The bot's own unsigned version found nothing on 8 sessions (M, T05). |
| Routes | (a) **Webull `options/ticks/list`**: free on the existing key, one contract per request, 60 requests a minute, side codes unexplained. A set of 10 to 20 near-the-money contracts once a minute is feasible but adds vendor load (needs your word). (b) **Unusual Whales API**: full tape per date, side and sweep tags, WebSocket on the Advanced plan; individual use only ([29]). The pricing page I read lists no API price; third-party guides give $35 to $90 a month for dashboards (S), unverified. Its own docs say historical option trades cost $250 a month for the full market (R). (c) **Cboe DataShop Open-Close, 10-minute buckets**, history from Oct 2019, buy/sell and open/close by customer type, four Cboe exchanges only ([30]). Price not listed; a quote is needed. Redistribution is restricted. It is a history product, not a live feed. |
| Test | Pre-register one feature: net opening-buy call minus opening-buy put volume, as a share of total, per 10-minute bucket. One sign (calls positive). Outcome: TSLA return over the next 15, 30 and 60 minutes. Control for the preceding 30-minute return. |
| Sessions needed | History (route c): about 1,700 sessions, about 20,000 windows. If the windows were independent (they are not fully), the standard error would be 0.35 points and a 1-point edge would show. Forward (routes a, b): 30 sessions, same power as 4.1. Under 30 independent observations the result is "insufficient" (CLAUDE.md section 5). |
| Needs your word | Yes: purchase, and vendor load for route (a). Not tested: whether a personal trading bot counts as "individual use" at Unusual Whales ("Automated trading: not addressed" on the page). |
| Credence (O) | 4%. |

### 4.3 Third: StockTwits attention and sentiment, from rows already stored (row 11)

| Item | Detail |
|---|---|
| What | Messages per 5 minutes against the same time of day, and the Bullish share. |
| Why third | $0, and rows exist now (177,938 news rows, StockTwits median lag 0.8 min, M). The one published intraday result is a half-hour sentiment change predicting the last half hour of the S&P 500 ETF ([18]). It says nothing about TSLA. Attention more likely predicts range and volume than direction (O). |
| Data fix first | The parser keeps text (first 200 characters) and time. It drops the user sentiment tag and the message count per poll (M, `sources.py:463-501`). A poll returned 30 messages on 23 Sep (M, parser comment). If a poll returns one page of about 30, a 60-second poll can miss messages at TSLA's pace (I, not measured). Store: message id, time, sentiment tag, messages returned, oldest time in the page. Then message rate is a count with a known gap, not a guess. |
| Test | Pre-register: burst = rate above its 90th percentile for that time of day. Outcome: absolute TSLA move and signed move over the next 15 to 60 minutes. |
| Sessions needed | First look: existing rows, no wait (text only, no tag: a crude keyword split is not the user's tag and must be labelled as such). Proper test: 30 sessions after the parser fix. |
| Terms risk | StockTwits terms bar scraping and data-mining by automated means unless Stocktwits authorises it in writing or through an approved API ([31]). The bot's source note says "200 req/hour per IP". Confirm in writing, or treat as a disabled source (CLAUDE.md section 8). |
| Needs your word | Yes for the terms question. No for the parser fix. |
| Credence (O) | Direction 2%. Range 10%, but the range is priced in IV. |

### 4.4 Fourth: a market-context record (row 6; row 8 as VIXY)

| Item | Detail |
|---|---|
| What | One record per minute: SPY, QQQ and VIXY prices; later, futures if Webull entitles them. |
| **Needs your word** | **Yes. You removed SPY/QQQ today. Using SPY, QQQ, futures or index data as an input only is a separate question.** A record-only capture is not a trade, but it restores the vendor requests you removed. The finer-storage brief found SPY and QQQ can ride in the same stock-snapshot request as TSLA (up to 100 symbols per request, M), so the request count may not change. That is not verified on this key. |
| Why fourth | The bot has already measured a null: SPY return leads TSLA by +0.009 at one minute (M). The E-mini dominates price discovery at 1-second resolution ([16]), so a once-a-minute record cannot use a lead. The use is not direction. It is a market-adjusted move (TSLA return minus beta times QQQ return) to tell a TSLA-only move from a market move. The repository filed this as "record `qqq_move_from_open_pct` only, no arm" (M, F6). |
| Test | Does a TSLA-only move (market part removed) revert over 15 to 60 minutes, while a market move continues? One sign, from [15] (reversal under one hour) and the literature in F5. |
| Sessions needed | 30 forward sessions. Or reuse the 23 stored SPY/QQQ bar sessions for a first look, if the files are kept (M, I1; the removal plan stops new writes, I did not check what happens to old files). |
| Credence (O) | 3%. |

### 4.5 Fifth: a news-arrival latency test, from rows already stored (row 12)

| Item | Detail |
|---|---|
| What | For every news cluster that passed the bot's floor, compare TSLA's return in the 5 minutes before the bot received it with the return in the 15 to 60 minutes after. |
| Why fifth | $0 and quick. It is a test of existing data, not new data. Published work says the price reacts in the first seconds ([22]), and the bot's feeds arrive minutes late (M: StockTwits 0.8 min, wires 2.6 min, Bing 41 hours). I expect the answer to be "the move came first" (O, 80%). That would close the news question and free the news stage from tuning. |
| Sessions needed | Existing rows. Count the clusters first. Under 30 independent clusters it is "insufficient". |
| Credence (O) | 2%. |

---

## 5. What I did not rank, and why

| Data | Reason |
|---|---|
| Short interest, borrow fee (row 9) | Horizon is 20 days. Data arrives days late. No intraday use. |
| Dark pool, sub-penny retail flow (row 10) | Liquid stocks carry less information ([14]). The sub-penny method finds about 35% of retail trades ([20], S). No venue field on the Webull tick. |
| L2 depth (row 3) | The repository's own audit said "not worth doing now" (M, I1). One-device limit on streams. Add only if row 2 shows value. |
| VIX and term structure (row 8) | VIX note: credence 5%, no lawful index feed. VIXY can ride in the context record (4.4). |
| Dollar, rates, macro times (rows 7, 14) | No TSLA intraday evidence found. Calendar times are already in R17 and the event files. |
| CEO posts on X (row 13) | Not usable (section 6). The careful study found no effect ([24]). |
| Pre-market, overnight (row 14) | Dead family. 322 trials. |

---

## 6. Sources that are not usable, or usable only with a condition

| Source | Status | Reason |
|---|---|---|
| Reddit (site and API) | **Not usable** | My fetch tool refused `reddit.com`. Third-party summaries in 2026 say the Data API needs an OAuth app, approval for non-commercial use, and a contract for commercial use (S, [33]). One says new access requests stop on 31 Oct 2026 (S, unverified). I may not sign up or hold a key. |
| X (Twitter) | **Not usable** | The developer agreement licenses X content only through its API tiers (R, [32]). That needs an account and a paid plan. The repository's earlier note says "X and Truth Social both prohibit automated access outright" (M, `sources.py`, `ir_tesla` note). |
| Cboe delayed VIX JSON | **Not usable** | Earlier research found the terms forbid "AUTO-EXTRACTION" (M, C2-36, C2-37). `cdn.cboe.com/robots.txt` returns 403 (M, X5). |
| Google News RSS, Yahoo Finance RSS | **Not usable** | robots.txt disallows (M, `sources.py` notes). |
| StockTwits public endpoint | **Conditional** | The terms bar scraping and data-mining by automated means "unless Stocktwits authorizes it in writing or through an approved API" (R, [31]). `robots.txt` on the API host does not list the sentiment API section as blocked (R). The bot already reads it. Ask for written confirmation. |
| Cboe DataShop Open-Close | **Conditional** | Proprietary. Redistribution restricted. Subscription, price not published, not real time (A, [30]). `robots.txt` has a crawl delay of 10 s and blocks query strings (R). |
| Unusual Whales API | **Conditional** | "Retail and API plans are for individual use". Business use needs a licence. Automated trading is not addressed (R, [29]). `robots.txt` allows the pricing page and docs (R). |
| FINRA daily short-sale volume | **Conditional, low value** | Free for non-commercial use (A). Posted after the close. `cdn.finra.org/robots.txt` returned 403 earlier (M, X5). |
| Webull tick, depth, snapshot, option tick | **Usable** | On the existing key. The docs page for each endpoint has no robots rule (the host serves 404, M). Rate limits per endpoint: 60 per 60 s Display, 300 for Non-Display (M, finer-storage brief 2.1). The plan tier of this key is not verified. |
| Databento (history) | **Usable** | The repository's earlier note: no licence is needed for history older than 24 hours (M, `data-purchase-design-2026-10-16.md` line 266, quoting the vendor). Price per GB for TSLA trades not verified. |
| Massive (ex-Polygon) Stocks Advanced | **Usable, paid** | $199 a month, individual use only, real-time, WebSocket (R, [26]). Not needed for the first tests. |
| Alpaca free tier | **Usable, weak** | IEX only. History limited to the latest 15 minutes (R, [27]). The $99 Algo Trader Plus gives all exchanges. |
| Barchart, Market Chameleon, FlowAlgo and similar web pages | **Not checked** | I did not read their terms. Web scraping of such pages is the pattern CLAUDE.md section 8 warns about. |

---

## 7. Not found

| Question | Result |
|---|---|
| A published test of TSLA direction over 15 to 60 minutes from any data above | Not found |
| A published net-of-cost profit for a retail option buyer using flow, order imbalance or sentiment | Not found. The published net numbers for retail option buyers are negative (M, D-published section 1). |
| Any study of option sweeps or the intermarket-sweep flag against stock returns | Not found |
| Size in bp of Bergsma et al. (2020) and of the half-hour continuation in Heston et al. (2010) | Not in the abstracts I saw |
| Price of Cboe DataShop Open-Close, Unusual Whales API plans, Databento per-GB price for XNAS.BASIC trades | Not found on the pages I could read |
| Whether Webull's stock tick and depth data are real time, and what the key's plan tier is | Not stated in the docs. Not verified. |
| Meaning of the Webull tick `side` codes (stocks: example "N"; options: "B S G L N") | Not found |
| Intraday predictive R-squared of index futures for a single stock | Not found |
| Intraday evidence for dollar or rates moves on TSLA | Not found |
| Nasdaq opening-cross imbalance (NOII) as a predictor of TSLA's first hour | Not researched |
| Leveraged single-stock ETF rebalancing flow near the close | Not researched |
| A Wall Street Bets intraday result | Not found (Reddit pages not reachable) |
| An out-of-sample test of Pan and Poteshman's signal after 2005 | Not found in the search summaries |

---

## 8. Sources

Repository files (M): `docs/audit/research/LEDGER-what-has-been-tried.md` (rows T01, T05, T08, T10, M4, M6, F6, W3),
`docs/audit/research/dead-families.json`, `docs/research/vix-signal-research-2026-11-19.md`,
`docs/research/minute-indicator-store-2026-11-19.md`, `docs/research/losing-trades-2026-11-19/B-entry.md`,
`D-published.md`, `docs/research/technical-webull-option-chain-latency-and-alternat-2026-11-17/research.md`,
`docs/audit/research/finer-tsla-storage-2026-11-18.md`, `docs/audit/research/flow-signals-2026-10-16.md`,
`docs/audit/webull-data-capabilities.md`, `docs/audit/webull-api-terms.md`,
`docs/research/enhancement-report/raw/I1-data.md`, `X5-data-sources.md`, `C2-data.md`,
`docs/research/new-strategy-rules-2026-11-18.md`, `src/tbot/data/sources.py`, `CLAUDE.md` sections 2, 5 and 8.

Web sources. Grades as in the header.

| # | Source | Grade |
|---|---|---|
| 1 | Cont, Kukanov, Stoikov, "The price impact of order book events", J. Financial Econometrics 12(1): https://arxiv.org/abs/1011.6402 | A |
| 2 | Kolm, Turiel, Westray, "Deep order flow imbalance", Mathematical Finance 33(4): https://papers.ssrn.com/abstract=3900141 | A |
| 3 | "Cross-impact of order flow imbalance in equity markets": https://arxiv.org/abs/2112.13213 | R (abstract) |
| 4 | Gould, Bonart, "Queue imbalance as a one-tick-ahead price predictor": https://arxiv.org/abs/1512.03492 | A |
| 5 | Chordia, Roll, Subrahmanyam, "Evidence on the speed of convergence to market efficiency", JFE 76(2): https://econpapers.repec.org/RePEc:eee:jfinec:v:76:y:2005:i:2:p:271-292 ; CFA Institute digest: https://rpc.cfainstitute.org/research/cfa-digest/2005/11/evidence-on-the-speed-of-convergence-to-market-efficiency-digest-summary | A |
| 6 | Chordia, Subrahmanyam, "Order imbalance and individual stock returns", JFE 72: https://escholarship.org/uc/item/34k8f3pv | A |
| 7 | Cao, Hansch, Wang, "The information content of an open limit-order book", J. Futures Markets 29(1): https://econpapers.repec.org/RePEc:wly:jfutmk:v:29:y:2009:i:1:p:16-41 | A |
| 8 | Andersen, Bondarenko, "VPIN and the flash crash", J. Financial Markets 17: https://www.kellogg.northwestern.edu/academics-research/research/detail/2014/vpin-and-the-flash-crash/ | A |
| 9 | Pan, Poteshman, "The information in option volume for future stock prices", RFS 19(3): https://www.nber.org/papers/w10925 | A |
| 10 | Hu, "Does option trading convey stock price information?", JFE 111(3): https://econpapers.repec.org/RePEc:eee:jfinec:v:111:y:2014:i:3:p:625-645 | A |
| 11 | Muravyev, Pearson, Broussard, "Is there price discovery in equity options?", JFE 107(2): https://econpapers.repec.org/RePEc:eee:jfinec:v:107:y:2013:i:2:p:259-283 | A |
| 12 | Bergsma, Fodor, Singal, Tayal, "Option trading after the opening bell and intraday stock return predictability", Financial Management 49(3): https://econpapers.repec.org/RePEc:bla:finmgt:v:49:y:2020:i:3:p:769-804 | R (abstract) |
| 13 | Michael, Cucuringu, Howison, "Option volume imbalance as a predictor for equity market returns": https://arxiv.org/abs/2201.09319 | R (abstract) |
| 14 | Nimalendran, Ray, "Informational linkages between dark and lit trading venues", J. Financial Markets 17: https://econpapers.repec.org/RePEc:eee:finmar:v:17:y:2014:i:c:p:230-261 | A |
| 15 | Heston, Korajczyk, Sadka, "Intraday patterns in the cross-section of stock returns", JF 65(4): https://arxiv.org/abs/1005.3535 | A |
| 16 | Hasbrouck, "Intraday price formation in U.S. equity index markets", JF 58(6): https://econpapers.repec.org/RePEc:bla:jfinan:v:58:y:2003:i:6:p:2375-2400 | A |
| 17 | Stoll, Whaley, "The dynamics of stock index and stock index futures returns", JFQA 25(4): https://ideas.repec.org/a/cup/jfinqa/v25y1990i04p441-468_00.html | A |
| 18 | Renault, "Intraday online investor sentiment and return patterns in the U.S. stock market", J. Banking and Finance 84: https://econpapers.repec.org/RePEc:eee:jbfina:v:84:y:2017:i:c:p:25-40 | A |
| 19 | Boehmer, Jones, Zhang, "Which shorts are informed?", JF 63(2): https://econpapers.repec.org/RePEc:bla:jfinan:v:63:y:2008:i:2:p:491-527 | A |
| 20 | Boehmer, Jones, Zhang, Zhang, JF 76(5); Barber, Huang, Jorion, Odean, Schwarz, "A (sub)penny for your thoughts", JF 79(4): https://ideas.repec.org/a/bla/jfinan/v79y2024i4p2403-2427.html | A / S |
| 21 | Boudoukh, Feldman, Kogan, Richardson, RFS 32(3): https://econpapers.repec.org/RePEc:oup:rfinst:v:32:y:2019:i:3:p:992-1033 | A |
| 22 | NBER conference paper on RavenPack and speed of reaction: https://conference.nber.org/conf_papers/f69879.pdf . The same search also summarised Heston and Sinha (positive news acts fast, negative news is delayed); I did not open that paper. | A |
| 23 | Lucca, Moench, "The pre-FOMC announcement drift", JF 70(1); Kurov, Wolfe, Gilbert (2020): https://libertystreeteconomics.newyorkfed.org/2018/11/the-pre-fomc-announcement-drift-more-recent-evidence.html | A |
| 24 | Musk-tweet event studies: https://cjssp.uni-corvinus.hu/index.php/cjssp/article/view/977 | A / S |
| 25 | Webull API reference pages: https://developer.webull.com/apis/docs/reference/tick.md , `.../quotes.md` , `.../snapshot.md` , `.../option-tick.md` (fetched 19 Nov 2026) | R |
| 26 | Massive pricing page: https://massive.com/pricing (fetched 19 Nov 2026; Stocks Advanced $199, individual use) | R |
| 27 | Alpaca market data plans: https://docs.alpaca.markets/docs/about-market-data-api | R |
| 28 | Databento blogs: https://databento.com/blog/upcoming-changes-to-pricing-plans-in-january-2025 , https://databento.com/blog/introducing-databento-us-equities ; search summary for the `$0.40/GB` figure and the later roadmap note | R / A |
| 29 | Unusual Whales: https://unusualwhales.com/pricing?product=api , https://api.unusualwhales.com/docs/llms.txt | R |
| 30 | Cboe DataShop: https://datashop.cboe.com/product-enhancement-10-minute-interval-open-close-data-now-available-for-c1-c2-bzx-edgx , https://datashop.cboe.com/volume-summary-data | R / A |
| 31 | StockTwits terms: https://stocktwits.com/about/legal/terms ; robots: https://api-gw-prd.stocktwits.com/robots.txt | R |
| 32 | X developer agreement: https://docs.x.com/developer-terms/agreement.md | R |
| 33 | Reddit API 2026 (third-party): https://www.activepieces.com/blog/reddit-api-access-in-2026-how-to-get-started | S |
| 34 | FINRA short sale volume and short interest: https://www.finra.org/finra-data/browse-catalog/short-sale-volume , https://finra.org/finra-data/browse-catalog/equity-short-interest | A |

Robots files read today: `unusualwhales.com` (no blanket block), `massive.com` (no rules), `stocktwits.com` and its API host
(specific paths only), `datashop.cboe.com` (crawl delay 10 s, query strings blocked). Each page was fetched once.
`reddit.com` could not be fetched by the tool.

---

## 9. What would change my mind

| If this happens | Then |
|---|---|
| The one-year trade-tape test (4.1) shows 61% or more at 15 or 30 minutes, with the lower bound of the 95% interval above 55% | Build the 5-second sampler, with your word, and a shadow arm |
| It shows a smaller effect (52% to 58%) | Use it only as an exit timer in a shadow arm, because costs of 17.6 to 23.7 bp need about 61% |
| It shows nothing | Stop adding stock-side order-flow data. Move to row 5 (Cboe open/close history) only if you want one more settled question |
| The option-print test (4.2) shows nothing on 30 sessions | Close T05 for good on both the unsigned and signed tiers |

(O, 85%) Most likely every test ends with "no measured edge". That result is useful: it closes the question of new
inputs. Build time can then go to the other findings of the 19 Nov study: the losses come from the path, the cost and
the overnight gaps (M, B-entry section 0).
