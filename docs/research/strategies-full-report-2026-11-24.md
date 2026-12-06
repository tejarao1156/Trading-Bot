# The four strategies: what each does, how it performed, when it works, and every gap found (11 to 24 Nov 2026)

Written Tue 24 Nov 2026, from 13:30 to about 14:05 ET (times read from the clock). Research only: no code, setting, rule or live process was changed for this report. The session of 24 Nov was still open when it was written, so today's figures stop at about 13:47 ET.

**His request (24 Nov 2026, in chat):** "can you create a file with what all each and every strategy is doing, and how did it perform, and write all the scenarios where how and it will work ... It has to find all the gaps, something like on Friday it worked, Monday, Tuesday it failed ... make no mistakes on how are we getting the data, what are we looking to trade" and then "Also include how did the market go, on that day, and what all position you bought, how much you sold, what time, everything ... And what was the direction, and to make the direction, what parameters did you use ... from last 10 days ... on this day, what all gaps you found, what did you enhance, how did the result is."

**Labels.** M = measured (a query, a file or a log line shows it). I = inferred. O = opinion. Under 30 independent observations a figure is "insufficient"; under 10 it is "noisy" (CLAUDE.md section 5). "What-if" rows are modelled, before fees, never real orders.

**Contents.** 1 Short answer. 2 What the bot trades. 3 How it gets its data. 4 Risk rules and the shared exit ladder. 5 to 8 The four strategies, from the code. 9 Results. 10 Day by day: the market, every trade, the shadow results. 10A Every shadow practice trade, day by day. 11 Day by day: what went live, the gaps found, what was done. 11A Each change and what happened after it. 12 Scenarios: which kind of day each strategy wins or loses. 13 Every gap, in one list. 14 Possible enhancements. 15 How this report was made, and what it does not claim. 16 Everything made on 24 Nov. Appendix A: why Friday worked. Appendix B: the direction and rules review.

**Where to find each question:** how the bot gets its data: section 3. How each strategy decides up or down: 5.2 (`long_term`), 6.2 (`opening_drive`), 7.1 (`macd_rsi`), 8.2 (`signal_desk`). What it buys and sells: 5.3 to 5.7. Every trade with times and prices: 10 (paper) and 10A (shadow). What changed each day: 11. How each change worked: 11A. When it works and when it fails: 12. The gaps: 13. Everything made today: 16 and the appendices.

## Live status (times read from the clock, Eastern)

| # | Part | Status | Note |
|---|---|---|---|
| 1 | Results per strategy and per day (ledger, read-only) | done | sections 9 and 10 |
| 2 | How the bot gets its data; risk rules and the exit ladder (from the code) | done, checked | sections 3 and 4 |
| 3 | The four strategies (from the code) | done, checked; one claim corrected | sections 5 to 8 |
| 4 | Day by day: what went live, gaps found, what was done | done; go-live times checked against the bot's boot lines | section 11 |
| 5 | Scenarios, the gap list, possible enhancements | done | sections 12 to 14 |
| 6 | File complete | 13:54 ET | |
| 7 | Section 11A added: each change and what happened after it (two data measures per day) | done, 14:01 ET | |
| 8 | Section 10A (every shadow practice trade and MACD/RSI signal), section 16 (everything made on 24 Nov) and Appendices A and B added; the test-variant row of 9.3 re-read | done, 14:05 ET | |
| 9 | The final figures of 24 Nov, after the 16:00 close | to do | the open 12:45 call and any later trade |

## 1. Short answer

1. **Only one strategy trades: `long_term`.** It sends real orders to the Webull paper account. The other three (`opening_drive`, `macd_rsi`, `signal_desk`) are shadow strategies: they record what they would do and send nothing. (M; sections 5 to 8)
2. **`long_term`'s whole direction rule is one number.** At each minute from 09:31 to 15:30 ET it compares TSLA's last closed 1-minute price with the 09:30 open. 0.15% or more above: buy a call. 0.15% or more below: buy a put. Nothing else (no trend, no volume, no IV, no market, no news) is read. (M; 5.2)
3. **It then buys one contract** 14 to 90 days out (nearest to 28 days, delta nearest 0.35, at most $1,000), at a price read seconds before the order. It sells at +15%, at -15% (the stop since today), at the same-day sale at 15:40, or by the new profit floor. (M; 5.3 to 5.7)
4. **Results:** 37 real lots since 4 Nov, 23 wins, +$968.09. The same-day era (19 to 24 Nov) is 23 lots, -$100.02, and all its profit came from Friday 20 Nov (+$768.94). (M; 9.2)
5. **Why Friday worked and Monday and Tuesday did not:** Friday was a one-way day: TSLA fell 6.59% from the open, steadily. The rule follows the move from the open, so on a one-way day every buy keeps going its way: 8 lots, 8 wins. Monday gapped +8.39% and then went sideways: calls bought after the move lost (-$530.53). Tuesday whipsawed (up, down, up): each buy came after a move that then reversed (-$240.52 closed, one call open). (M; 10, 12)
6. **Across the 12 days of the record:** on the 6 days with a large one-way move, +$2,270.07 (5 of 6 days won). On the other 6 days, -$1,301.98 (1 of 6 won). No input of the bot tells the two kinds of day apart in the morning. (M for the sums; 12.1)
7. **The changes since Friday did not cause the losses.** The direction code and the contract picker are byte for byte the same as on Friday. What changed: the order price (a fresh read; every order now fills), a one-side rule (no effect yet), the held read (prices more often), and today the 15% stop (about $80 better than 20% today) and the profit floor (not yet triggered). (M; 11, and `docs/research/why-friday-worked-2026-11-24.md`)
8. **The shadow strategies cannot give usable evidence today**: the signal desk can never reach a contract at its acting bar; `macd_rsi` rarely finds a contract and got worse after the 18 Nov loosening; the opening drive is locked out by its old record and cannot earn back. (M; 6 to 9)
9. **The largest gaps** (section 13): the direction is a level, not a trend (A1); it buys late in moves (A2); it stacks lots on one side (A5); it re-buys right after a sale or a stop (A6, A7); the target is farther than the stop in stock terms (B1); no forward test runs (E3); the what-if grades do not match the real exits (E2).
10. **Not claimed:** any edge; that any enhancement would have made money; that 4 same-day sessions show anything beyond what happened.

## 2. What the bot trades, and how the account works

| Item | Value | Source |
|---|---|---|
| Underlying | TSLA only | `config["symbol"]` |
| Instrument | single-leg long options: buy a call or buy a put, one contract per order; no spreads, no selling to open | 5.1; R12 |
| Venue | the Webull **paper** account (`api.sandbox.webull.com`); market data from `api.webull.com` | log 24 Nov 07:03 |
| Money | the float in force is $2,000 (the `capital` setting reads 1,000; a capital event of 4 Nov brought the book to $2,000) | CLAUDE.md RULES-11 amendment; boot log |
| Strategies | `long_term`: mode `act`, real paper orders. `opening_drive`, `macd_rsi`, `signal_desk`: mode `shadow`, record only | settings rows |
| Cycle | one decision cycle every 60 s; exits are decided before entries | 3.1 |
| Daily restart | 06:00 ET (a launch agent) | 3.1 |
| Who changes rules | code changes go through research, tests, review, an independent verifier and the full suite; a paper setting changes only on the operator's word, one at a time; shadow steps from the daily review only after his approval of each day's list | CLAUDE.md "Working practice"; DR-LEARN |
| Live code | `680af31e` (wave 5), live since 24 Nov 07:04 ET; docs commit `20529576` | go-live record |

## 3. How the bot gets its data

Read on 24 Nov 2026 about 13:40 ET. "(log)" means `logs/tbot.err.log` of the running process.

### 3.1 The cycle

| Fact | Detail | Source |
|---|---|---|
| Cadence | one cycle every 60 s (`cycle_seconds` 60); chain reads 56 to 65 s apart (log) | `config.py:826`; `app.py:3129` |
| Daily restart | 06:00 ET by a launch agent on the host (`ai.wybe.tbot.morning-restart`); the log shows "stop requested" at 06:00 on 22 and 23 Nov. The plist itself: not verified | `ops/service.py:235`; `docs/ops/README.md:41`; log |
| Market closed | the chain is read at most every 900 s | `engine.py:1350`, `10098` |

Order of one cycle (`Application.run_once`, `app.py:2214`): the TSLA bar book refresh (one request); the chart read (5-minute bars from the bar book); the stock quote and one spot source; the venue check, capital events, the Sell-button pickup; **the engine tick**; then the records (manual-close resolve, post-exit trace, history and option-book write, MACD/RSI record, watcher, market lane, post-mortem, refusal rows, Strategy Lab, shadow records, learning, nightly gates, archive, page publish, the Postgres mirror last).

Order inside the engine tick (`Engine.tick`, `engine.py:2119`): (1) the chain fetch, then news if the chain took under 15 s; (2) marks, kill switch, drawdown, the capability level; (3) the reconcile with the venue; (4) **exits, before entries**; (5) entries: propose, the risk rules, the tier gate, dry run, submit. No entry when the level forbids it or there is no book (`engine.py:2665`).

### 3.2 Option prices (the Webull OpenAPI chain)

Market data comes from `api.webull.com`; paper orders go to `api.sandbox.webull.com` (log 24 Nov 07:03). `webull_chain` is the only option source (`app.py:13180`).

| Item | Value | Source |
|---|---|---|
| Hot band (must be answered) | held contracts, then 0 to 21 days to expiry (paper) and delta 0.06 to 0.70 | `webull_chain.py:1230-1232`; `app.py:8983` |
| Warm band (rotated, cached) | 0 to 90 days, delta 0.007 to 0.70 | `webull_chain.py:1233-1235` |
| `long_term` priority window | warm rows of 14 to 90 days, delta 0.08 to 0.65, ask at most $12.50; 4 of the 6 warm batches a read | `app.py:13147-13152`; `webull_chain.py:376` |
| Batch | 20 symbols a request; 6 requests in flight; 2 retries, for timeouts only | `webull_chain.py:175`, `245`, `299` |
| Warm batches a read | 6 (120 symbols), stalest first | `webull_chain.py:366` |
| Request cap | 240 per rolling 60 s per endpoint (shared ledger file) | `webull_chain.py:416`, `547` |
| Time budget | 10 s, checked before each request; router 12 s; engine ingest 15 s | `webull_chain.py:181`; `chain_router.py:413`; `engine.py:1373` |
| Hot coverage floor | under 90% of the hot band answered: **the whole book is refused** | `webull_chain.py:360`, `2349-2370` |
| Spot of the book | implied from put-call parity of the hot rows; the stock print only as a fallback | `webull_chain.py:2582-2616` |
| Contract list | cached up to 4 hours | `webull_chain.py:567` |

Today (log, 13:31 to 13:33): "hot 367/367 warm 120/120 tradeable 358/358, 26 requests in 1.6 to 2.0 s, age 2 to 4 s".

**The breaker** (shared by the chain, the listing, the stock print and the entry read): 3 failures in a row open it. Timeout-only runs wait 30 s, then 60, 120, 240, 480, up to 900 s. A 429, a 5xx, a 401 or an unknown failure opens it for the full **900 s** (a 429 on the first one). Socket timeouts: connect 2 s, read 3 s. After a 429 in a scan nothing more is sent in that read (`webull_quotes.py:417-482`; `webull_chain.py:355`).

**The warm cache**: warm rows are kept up to 900 s and marked `carried`. Only records and research read that flag; no trading rule does.

**A quote** (`OptionQuote`, `data/chain.py:147-354`): contract (symbol, expiry, right, strike); bid, ask, sizes, last; volume, open interest (yesterday's, T-1); IV, delta, gamma, theta, vega with "known" flags; the vendor stamp `quoted_at`; `fetched_at`, `carried`, field sources.

### 3.3 The held read and the entry read

| Read | What and when | Bounds |
|---|---|---|
| Idle-gap watch (`held_watch_mode` publish) | every 5 s between cycles while a lot is held; **page only**: the engine never sells off a tick | at most 12 option requests a minute |
| In-cycle held read (`held_read_mode` act) | before the exit stage, for each open `long_term` lot (or a lot with a pending Sell) whose book quote is missing or older than 30 s; one batched request, a second only after a timeout, connection or server error within 4 s | stamp at most 2 s ahead of the clock; at most 30 s old at the decision |
| After a 429 / 401 or 403 | the held read waits 60, 120, 300, then 900 s / 60 s | |
| Entry read (`long_term_entry_read_mode` read_resend) | for a `long_term` pick every rule allowed: reads that one contract; a usable read sets the limit and the rules run again | at least 8 s left in the tick; two-sided, stamped, at most 30 s old, newer than the chain row |

### 3.4 Freshness rules

| Rule | Value in force | Source |
|---|---|---|
| R9 quote age | 300 s (the setting 1,200 is clamped to 300 at boot) | `app.py:12378-12387`; `rules.py:775` |
| What age R9 reads | the worse of the book's age and the row's own vendor stamp | `chain.py:940` |
| Fresh bid for an exit | at most 30 s old (`trail_max_quote_age_s`): every `long_term` exit and the shared ladder's quick-profit, give-back, MACD/RSI and loser-cut rungs | `exits.py:597`, `2000-2028` |
| The shared ladder's TARGET and STOP | no age argument; the STOP uses the bid, else the mark | `exits.py:2426`, `2467-2471` |

### 3.5 Stock bars

| Item | Detail | Source |
|---|---|---|
| TSLA 1-minute bar book | mode `on`: one batched bars request per cycle from Webull; stockanalysis is not consulted (log) | `webull_bars.py:3`; `app.py:6080` |
| Intervals | 1, 3, 5 and 10 minutes, all built from the one 1-minute tape | `webull_bars.py:80` |
| When a bar is "final" | a minute stamped T is final 65 s after T **and** after a later request confirmed it; a trading read sees only final bars | `webull_bars.py:10-24`; `bar_aggregate.py:54` |
| Who reads it | `long_term`'s direction, the opening drive, the chart regime, the exits' trend check. **With no 1-minute tape, `long_term` has no direction and trades nothing** | `app.py:6280-6300`, `8952-8980` |
| SPY and QQQ (market lane, since 24 Nov) | **record only**: one batched request a cycle, its own breaker, no health row; nothing on the trading path reads it. 60 of 60 cycles answered an hour today (log) | `market_lane.py:5-145` |
| MACD/RSI watcher | TSLA only, pre-market from 08:00, one request every 5 minutes; none in session | `watch_bars.py:60-100` |

### 3.6 Spot, news, the calendar

- **Spot** (context only): one source per cycle (stockanalysis; Pyth answers 403). Today: "uncorroborated, one source" (log). The book's own spot is the parity spot (3.2).
- **News**: about 22 feeds (`data/sources.py:1532-1769`); `reuters_business`, `stocktwits` and `google_news` are off in code. **On paper `news_cluster_enabled` is False**, so news never chooses a direction (`marketview.py:948-953`). The feeds still count in the capability level (3.7).
- **Calendar** (`data/events.py`): the Q3 2026 rows are confirmed. Q4 deliveries (2 Jan 2027), **Q4 earnings (27 Jan 2027 16:05, unconfirmed)**, Q1 deliveries and Q1 earnings are estimates. FOMC rows run to Nov 2027; the CPI rows end 10 Dec 2026 and the jobs rows 4 Dec 2026.
- **R17 on paper** (`earnings_blackout_mode` `same_day`): no new position from 14:00 ET on an after-the-close report day until the report; a contract that lives through the next report is refused outside that window (today that refuses expiries on or after 27 Jan 2027). With no earnings row ahead, R17 refuses everything (after 27 Jan 2027 16:05 if Q4 stays unconfirmed).

### 3.7 The capability level

| Level | Entries | Exits | Size | Confidence ceiling |
|---|---|---|---|---|
| L4 full | yes | yes | 1.0 | 1.0 |
| L3 reduced | yes | yes | 0.5 | 0.75 |
| L2 defensive | no | yes | 0 | 0 |
| L1 frozen | no | yes | 0 | 0 |
| L0 halted | no | no | 0 | 0 |

The level is chosen in this order (`ops/health.py:866-940`): market closed L0; venue unreachable L0; kill switch L2; a held position that cannot be priced L1; a critical source dead L2; **any source not healthy L3**; else L4. A downgrade applies at once; an upgrade needs 2 confirmations. `webull_chain` is critical: three refused reads in a row make it dead, so L2 and no entries.

**The last L4 was on 5 Oct 2026** (log and the `capability_event` table, checked). Today the level is L3 because of news and NHTSA feeds (`globe_newswire`, `nhtsa_model_3`, `nhtsa_model_y`) and `webull_chain`. `long_term` buys 1 contract, so L3's half size does not change it; L2 and lower stop its entries.

### 3.8 What is stored and where (the data folder `~/.trading-bot`)

| Store | Content |
|---|---|
| SQLite ledger `tbot.sqlite3` (schema v24) | primary: orders and events, fills, positions, decisions, refusals, account snapshots, chain summaries, GEX levels, shadow and `long_term` predictions, decision features, post-mortems, price snapshots, post-exit traces, capability events, news, capital events, Sell requests |
| Option book (Parquet), `parquet/option_book/date=YYYY-MM-DD/` | every recorded snapshot, delta 0.02 to 0.70, up to 105 days; keeps the source, age, `carried`, `fetched_at` |
| Bar files, `bars/webull-<day>.jsonl` (TSLA), `webull-SPY-...`, `webull-QQQ-...` | append-only closed bars, with the instant each became final |
| Day logs | `market_detail/` (GEX by strike, flow), `held_watch/` (5-second ticks) |
| Settings | the Postgres table first, the local `config_cache.json` if it cannot be reached (log: "188 settings loaded from postgres") |
| Postgres mirror | a secondary copy of the ledger |
| Learning state | `lessons.json`, `calibration.json`, `long_term.json` and others, with a locked version archive |

### 3.9 Data weak points

| # | Weak point | Evidence |
|---|---|---|
| 1 | **No total time limit on a chain read**; only the socket timeouts bound each request. A 103.9 s read happened on 18 Nov; the fix (F-N4) was cut | `webull_chain.py:1716`, `1742` |
| 2 | **Under 90% hot coverage, the whole book is refused.** 23 Nov: 12 to 21 refused reads an hour of about 60. 24 Nov: 1 in session | log |
| 3 | **Warm rows can be older than R9's 300 s** (kept up to 900 s; p90 487 s on 19 Nov). Today p90 64 to 128 s | `webull_chain.py:376-405`; log |
| 4 | **The entry read cannot rescue a stale row**: it runs only after the rules allowed the chain row | `engine.py:9641` |
| 5 | **The capability level sits at L3 almost always**, lowered by news and NHTSA feeds that do not choose any direction | `health.py:800`; log |
| 6 | **`long_term`'s direction depends on the 1-minute bar book**; with no tape it trades nothing | `app.py:8970-8975` |
| 7 | **Host clock**: it ran 7.9 s fast on 23 Nov, so quote ages read too old by that much. Fixed by the operator on 24 Nov: sntp at about 10:19 ET read +0.015 s (measured) | sntp |
| 8 | **The vendor's real rate limit is not known**; a 429 opens the shared breaker for 900 s | `webull_quotes.py:466` |
| 9 | **One spot source** (Pyth 403) | log |
| 10 | **Open interest is yesterday's** (T-1) | `webull_chain.py:397` |
| 11 | **R9's spot-lag half cannot fire** (the spot's age is the book's own) | `rules.py:700-745` |
| 12 | **The earnings calendar cliff** after 27 Jan 2027 16:05 if Q4 stays unconfirmed | `events.py:601-625`; `rules.py:1381` |
| 13 | **The CPI and jobs calendars end** 10 and 4 Dec 2026 (an alarm, not a refusal) | `events.py` |

## 4. Risk rules and the shared exit ladder

### 4.1 Every risk rule (`src/tbot/risk/rules.py`, run in the order of `RULES`, `rules.py:1505-1528`; all run even after one fails)

| Rule | Checks | Value in force | On a `long_term` buy (paper)? |
|---|---|---|---|
| R13 session | the order time is inside the exchange session | calendar open to close | yes |
| R8 limit only | a limit order, finite positive price, quantity above 0 | | yes |
| R12 defined risk | no uncovered short leg | | yes |
| R9 freshness | quote age; spot lag | 300 s; 120 s | yes |
| R3 liquidity | spread at most 5% of mid, open interest 200 or more, premium $0.50 or more | 0.05, 200, 0.50 | yes |
| R1 capital floor | spreads need a margin account with $2,000 equity | | not reached (single legs) |
| R2 max position | holding after the order within a cap | others min(0.40 x float, $1,500); **`long_term` $1,000** | yes |
| R4 delta | absolute delta in the band | 0.08 to 0.65 | yes |
| R5 spread width | debit spreads 15 to 30 points | | not reached |
| R6 profit target vs friction | target at least 4 x the round-trip spread | multiple 4.0; **`long_term`: its 15% target, so a spread of at most 3.75% of the premium** | yes |
| R7 friction budget | the day's spread spend at most 5% of min(equity, capital) = $50 a day | | **no**: off for `long_term` on paper (his decision, 18 Nov) |
| R10 event guard | no entry into an IV kink of 0.15 or more | 0.15 | yes |
| R11 expiry discipline | no 0-day option opened from 15:00 | | yes (moot: 14 days minimum) |
| R17 events | earnings, deliveries and macro windows; contracts living through a report; calendar coverage | 3.6 | yes |
| R18 no 0-day buy | never buy an option expiring today | | yes |
| R15 exposure | at most 5 open positions; deployed at most 95% of equity | 5; 0.95 | yes |
| R16 operator limits | cost per contract, daily spend, trades a day | $1,500; $1,500; 15 | **no**: steps aside for `long_term` |
| R14 buying power | cost within buying power; no margin deficit | account | yes |
| R20 | `long_term` fills a day | 10 | `long_term` only |
| R21 | open `long_term` cost plus the candidate | $2,000 | `long_term` only |
| R22 | no opposite-side `long_term` lot while one is held | on | `long_term` only |
| R19 | an optional model refusal, opening drive only | off | not reached |

Other gates in the engine: the tier gate (only a strategy in `act` mode can send); `long_term`'s last-entry buffer (15:29); the pause after a profit-floor sale (15 minutes); duplicate-key, lost-order and venue checks.

### 4.2 The cost gate (`risk/cost_gate.py`; R6's arithmetic)

- Multiple 4.0: the target must be at least 4 x the round-trip spread.
- For every strategy but `long_term`, the target is the smallest of the stated target, the ladder's +50% of premium, and the quick-profit tier **max($12, 4% of the price paid x 100)**. So the spread ceiling is **$3.00 a contract** for premiums from $0.24 to $3.00, and equal to the premium in dollars above $3.00 (for example $5.00 on a $5.00 premium).
- For `long_term` the target is 15% of the ask, so the spread may be at most 3.75% of the premium ($37.50 on a $1,000 contract).

### 4.3 Halts (all off on paper)

`paper_loss_halts_enabled` is False (his decision, 18 Nov). Each halt still computes and logs its reading and returns "not halted":

| Halt | Setting | Source |
|---|---|---|
| Daily kill switch | a day's realised loss of 0.5 of float equity | `engine.py:8044`; `config.py:1276` |
| Cumulative drawdown | float equity at or below 0.8 of the float | `engine.py:8094`; `config.py:213` |
| Losing days | the default is 2 days; the boot log says 30 days, so a host setting overrides it (not verified) | `engine.py:8177`; log |

### 4.4 The shared exit ladder `should_exit` (`risk/exits.py:2125`)

It serves every lot that is not a `long_term` lot. Today the other three strategies place no orders, so it governs only untagged, discovered or hand-opened lots, and the shadow replays. First match wins:

| # | Rung | Condition, value in force |
|---|---|---|
| 1 | EXPIRY | already expired |
| 2 | UNPRICEABLE | no mark |
| 3 | EXPIRY floor | under 1 day to expiry and 30 minutes or less to the close |
| 4 | SESSION_END | 20 minutes or less to the close (15:40); 30 minutes on the two days before a release and on an after-close release day |
| 5 | TARGET | mark +50%; skipped while a trailing stop holds the lot |
| 6 | QUICK_PROFIT | fresh printed bid at least max($12, 4% of the price paid x 100) above the price paid |
| 7 | STOP | bid (else mark) at or below -25% |
| 8 | GIVEBACK | after the bid was $5 above the price paid: sell when the bid falls 25% of the peak gain (and two ticks) below the peak, still at or above the price paid |
| 9 | MACD_RSI | MACD/RSI strategy's own lots, in profit |
| 10 | TRAIL | bid within one tick of a volatility-scaled trailing stop |
| 11 | TREND | closed 1-minute bars break their 10-bar channel against a lot in profit (after fees) |
| 12 | LOSER_CUT | off |
| 13 | THETA | decay spent at 20% or more of the premium over the hours held |
| 14 | TIME | held 1 trading hour; carried to 4 hours while the stock still moves its way by 0.2% or more |
| 15 | HOLD | otherwise |

Sell offers: 3 ticks under the printed bid (6 for STOP, TRAIL, SESSION_END, EXPIRY, UNPRICEABLE); one in-cycle retry.

`long_term` never uses this ladder: it has its own (section 5.7).

## 5. Strategy 1: `long_term` (paper, real orders)

"In force" = the settings row if there is one, else the built-in default (`src/tbot/config.py`). Line numbers are from `base_tsla` on 24 Nov 2026. This is the only strategy that sends real orders to the Webull paper account. It is one proposer plus its own exit function; every order goes through the engine's single `broker.submit`.

### 5.1 What it trades

| Item | Value in force | Source |
|---|---|---|
| Underlying | TSLA | `config["symbol"]` |
| Instrument | one long call or one long put, one leg | `app.py:9203-9209` |
| Quantity | 1 contract per order, fixed | `app.py:9206` |
| Switches | `long_term_enabled` True, `long_term_mode` `act` | settings rows; tier gate `engine.py:9303` |
| Days to expiry | 14 to 90 calendar days | `long_term.py:593` |
| Target days to expiry | 28 | `long_term.py:613` |
| Delta (absolute) | 0.08 to 0.65; ranked toward 0.35 (a fixed number in the code) | `long_term.py:601`, `613` |
| Cost cap | $1,000 per contract (ask x 100) | `long_term.py:606` |
| Capital envelope | $2,000 of open cost across all `long_term` lots (R21) | `rules.py:1057` |
| Daily fire cap | 10 filled entries (R20) | `long_term.py:238`, `287`; `rules.py:1027` |
| Take-profit / stop | **+15% / -15%** of the price paid (the stop is a settings row from 24 Nov; the built-in default is 0.20, `config.py:1861`) | settings rows |
| Same-day sale | on: every lot is sold by about 15:40 ET | `long_term.py:290` |
| Max hold | 45 days (a backstop) | `long_term_exits.py:516-528` |

Because of the same-day sale, the 14 to 90 day window and the 28-day target now only choose which contract is bought for a hold of hours.

### 5.2 How it decides call or put (`read_direction`, `long_term.py:415-511`)

| Step | What the code does | Line |
|---|---|---|
| Gates | No direction with `learning_mode` off, or when the money gate refuses (a prod profile, or dry run off with no venue reading) | 459-464 |
| Day and window | No direction on a closed day, or outside **09:31 to 15:30 ET** (open + 1 min to open + 360 min, or the close if earlier) | 466-473; constants 127-137 |
| Bars | The shared 1-minute tape: the Webull bar book's FINAL bars only, regular session, today | 477-480; `app.py:8975` |
| "Open" | The `open` of the bar stamped exactly 09:30 ET. **Not** the previous close: the overnight gap is ignored | 481-484 |
| Newest closed bar | The newest bar whose end is not after `now`, at most 3 bars (180 s) old | 137, 486-497 |
| Threshold | move = (close of the newest closed bar - open) / open. Under 0.15% in size: no direction. +0.15% or more: **up, buy a call**. -0.15% or more: **down, buy a put** | 502-506, 127 |

- The key line is `if abs(move) + _MOVE_EPS < DIRECTION_MOVE_THRESHOLD: return no(...)` (line 503), then `direction = "up" if move > 0 else "down"` (line 506).
- The threshold, the window and the age limit are constants in the code, not settings (`long_term.py:114-140`).
- Missing data gives no direction, never a guess: no bars, no 09:30 bar, an unknown bar width, no closed bar or a stale newest bar.
- A bar becomes final at least 65 s after its minute and after a later fetch confirms it (`bar_aggregate.py:54`, `webull_bars.py:432-440`). So the 09:30 bar is first usable at about 09:31:05.
- **No other input is used**: no volume, no IV, no news, no MACD or RSI, no market (SPY/QQQ) reading, no other strategy's reading. The module says the rule was copied from the opening drive on 11 Nov 2026 and is "UNPROVEN at this horizon" (`long_term.py:22-40`).
- The direction is recomputed every cycle, so it can flip inside a day.
- Each entry order records the reason in plain words, for example: "+0.59% from the 383.89 open clears long_term's own +/-0.15% threshold on a closed bar 1.9 minutes old" (`meta.long_term.why`, `app.py:9229`). A cycle with no direction stores no reason.

### 5.3 How it picks the contract (`pick_contract`, `long_term.py:559-614`)

Filters, in order (each skips the contract):
1. 14 to 90 days to expiry (calendar days from the Eastern date).
2. The right side: calls for up, puts for down.
3. Delta known, finite, absolute value 0.08 to 0.65.
4. Liquidity: spread 5% of mid or less, open interest 200 or more, both known (`long_term.py:514-528`).
5. Ask known, above 0, and ask x 100 at most $1,000. Cash is not used here.
6. Not already held, and not in a re-buy cool-off.

Ranking: nearest to 28 days to expiry first, then delta nearest to 0.35 (line 613, checked). Further ties keep the chain's order. Spread, open interest and IV do not rank.

The proposer returns at most one intent per cycle (`app.py:9283`). Its limit is the printed ask; its stated target is 0.15 x ask x 100.

### 5.4 When it may buy

Exits always run before entries in each tick (`engine.py:2532`).

| Stop | Condition | Value in force | Source |
|---|---|---|---|
| Market and capability level | market open; capability level allows opening; the first venue reconcile succeeded | | `engine.py:2160-2300`, `2665` |
| Loss halts | kill switch, drawdown halt, losing-streak halt: **all off on paper** (`paper_loss_halts_enabled` False) | | `engine.py:8082`, `8122`, `8200` |
| Flatten gate | no entry for any strategy from about 15:39 ET | 20 min + 1 cycle | `engine.py:2689`; `exits.py:3175-3224` |
| Direction | must be up or down (5.2) | | `app.py:9165` |
| Fire cap | fewer than 10 fills today | 10 | `app.py:9174` |
| Contract | a contract passes the picker (5.3) | | `app.py:9183-9188` |
| Loss cool-off | the same contract closed at a loss: not bought again for 1 trading hour, same session | `max_hold_hours` 1.0 | `engine.py:2748`, `8965-8984` |
| Profit cool-off | the same contract sold at its target or by the profit floor: not bought again for 15 trading minutes | 15 | `engine.py:2763`, `8986-9018` |
| Last-entry buffer | no `long_term` entry from **15:29 ET** (15:19 before a release; 12:29 on a 13:00 close) | 10 min before the flatten | `engine.py:2782`; `long_term_exits.py:126`, `419-448` |
| Profit-floor pause | after a profit-floor sale, no `long_term` entry for 15 trading minutes | 15 | `engine.py:2796`, `9085-9112` |
| Tier | `long_term_mode` must be `act` | `act` | `engine.py:2852`, `9303` |
| Same key, venue, lost order | an identical decision this cycle, a venue mismatch, or an earlier entry of unknown outcome | | `engine.py:2866-2925` |
| Risk rules | every rule of section 4.1 | | `engine.py:2822`; `rules.py:1507-1528` |

**After a stop there is no pause except for that same contract.** The next strike or expiry on the same side can be bought on the next cycle. **While the direction holds, every cycle proposes another contract** (stacking), limited only by R20, R21, R15 and cash.

### 5.5 Risk rules on a `long_term` buy (summary; full table in 4.1)

R7 (the daily friction budget) is **off** for a `long_term` buy on paper (`paper_friction_budget_enabled` False; `engine.py:9363-9378`; `rules.py:588`, checked). R16 steps aside for `long_term`. The rules that refuse most cycles: R14 (buying power), R15 (at most 5 positions and 95% deployed), R21 ($2,000 envelope), R6 (spread at most 3.75% of the ask, from 4 x friction against a 15% target), R9 (quote at most 300 s old), and R22 (no opposite-side lot while one is held). **The picker does not apply R6's 3.75% line, R9, R14, R15, R17 or R21 before it chooses**; it returns one contract, and any of these can refuse it.

### 5.6 How the buy is priced

1. The intent's limit is the chain row's ask (`app.py:9209`). The rules run on that price.
2. **Fresh entry read** (`long_term_entry_read_mode` `read_resend`, since 22 Nov; `engine.py:9566-9806`): for a candidate every rule allowed, the engine reads that one contract from Webull and judges it with `fresh_entry_quote` (`held_read.py:275-344`): two-sided; vendor-stamped, the stamp not more than 2 s ahead of the clock; at most 30 s old at the decision; the same contract; not older than the chain row.
3. A usable read: the limit becomes the fresh ask, every rule runs again on a fresh account state, and a refusal now means no order.
4. A read with a zero or crossed price: refused (R3), never priced off the old ask.
5. No usable read (no answer, breaker, full request window, old stamp, under 8 s left in the engine's 30 s tick deadline): the order goes out at the chain-row ask, with a note.
6. Placement: the adapter waits for a fill and cancels the rest; about 8 s, less a 2.5 s cancel reserve (`webull.py:373`, `392`). An unfilled entry is not chased.
7. **One re-send** (`engine.py:613`, `9824-9880`) only when the first order was cancelled with no fill, it was priced off a usable read, 6 s of the tick are left, and a second look still shows it cancelled. The re-send passes every gate again with a new read.

Measured: since this went live, every entry order filled at once (9 of 9 on 23 and 24 Nov), against 15 of 39 on 19 and 20 Nov (section 9).

### 5.7 Exits (`long_term_exits.decide`, `long_term_exits.py:451-591`)

Used instead of the shared ladder for every `long_term` lot (`engine.py:5482-5504`). Rungs in the order the code checks them:

| # | Rung (reason) | Condition | Value in force | Line |
|---|---|---|---|---|
| 1 | Expired | the expiry is before today | | 483-486 |
| 2 | Unpriceable | no usable mark | | 490-492 |
| 3 | Event flatten (`long_term_event_flatten`) | a Tesla earnings or deliveries date is 0 to 3 days away, with a fresh bid. **Skipped for a lot opened today** while the same-day sale and `earnings_blackout_mode` `same_day` are on | 3 days | 497-511 |
| 4 | Max hold (`long_term_max_hold`) | held 45 days or more | 45 | 516-528 |
| 5 | **Target** (`long_term_target`) | fresh printed bid at **+15%** or more of the price paid | 0.15 | 534-541 |
| 6 | **Stop** (`long_term_stop`) | fresh printed bid at **-15%** or less | 0.15 | 542-546 |
| 7 | **Same-day sale** (`long_term_session_end`) | the lot is from an earlier day, or it is 20 minutes or less to the close (30 before a release): **15:40 ET** on a full day. Needs a fresh bid, else it holds and asks again | 20 / 30 min | 551-570 |
| 7a | **Profit floor** (`long_term_profit_floor`, from 24 Nov) | the lot's fresh bid once reached **+10%**, and the latest fresh bid is at or under the price paid | arm 0.10, level 0.0 | 579-587 |
| 8 | Hold | otherwise | | 588-591 |

- **Fresh printed bid** (`exits.py:2000-2029`): the lower of the sellable mark and the printed bid, at most 30 s old, positive. With none, no price-based sale happens (a hold).
- **The held read** (`held_read_mode` `act`, `held_read_keep_trying` True; `engine.py:8325-8450`): a held lot whose chain quote is missing or older than 30 s is read once before the exit stage (one batched request; one retry after a failure). A 429 holds it 60 s, then 120, 300, 900 s; a 401 or 403 holds it 60 s. The 5-second idle watch only publishes to the page; **the engine never sells on a watch tick**.
- **The sell price** (`engine.py:5757-5788`; `exits.py:2862-3030`): the printed bid rounded down, minus 3 ticks. Only the same-day sale is a must-fill reason (6 ticks). The stop, target, event flatten, max hold and profit floor are offered 3 ticks under the bid. Never below 85% of the printed bid. Each unfilled cycle lowers it 5% more (to 50%). One in-cycle retry, lower again. A target retry is not sent below the price paid; a profit-floor retry can be.
- If a sale does not fill, the lot stays open and the next cycle decides again. After 16:00 no sale can fill; the next session sells it at the first fresh bid.
- The operator's manual Sell bypasses `decide` and uses the same order path (`engine.py:5388-5420`).
- The shared give-back, trend and loser-cut rungs are computed for `long_term` lots but only recorded as shadow rows (`engine.py:5516-5575`).

### 5.8 What it records

- `long_term.json`: fires per day and each lot (for R20 and the exit dispatch).
- `order_events` meta per entry: direction, days to expiry, delta, cost, spread, fires today, the `why` sentence, quote age and stamp, book tier, the fresh read (`entry_read`), and since 24 Nov the entry record (`entry_record`: gap, minutes since the open, the TSLA move the target and the stop need, IV context, copies of three other readings).
- `long_term_prediction`: one row per priced pick per cycle, allowed or refused, graded as a **one-hour what-if**, not by the real exit rungs. Siblings: `long_term_decision_features`, `long_term_gate_first` (record only).
- `long_term_giveback_shadow` and `long_term_trend_shadow`: one row per lot (record only).
- `position_price_snapshot` (bid, ask, mark each cycle held) and `trade_postmortem` (the cost split of each closed lot).

### 5.9 Across a restart

Remembered: fires and lots (`long_term.json`, re-seeded from the ledger); today's profit and floor sales (for the cool-offs and the pause); the settings rows (read once at boot; `long_term_mode` is re-read each cycle). Forgotten: profit-floor peaks (a lot is "not armed" until a fresh bid reaches +10% again), the held-read waits, and other in-memory counters. The first reconcile re-reads the venue's open orders before any decision.

### 5.10 Weak points visible in the code

1. **The direction is a level against the 09:30 open, not a trend.** No momentum, volume, gap, IV or market input (`long_term.py:481-506`). After a gap it stays on one side all day; in a choppy day it flips (24 Nov: call 09:34, puts 10:14, 10:28 and 11:37, call 12:45).
2. **One missing 09:30 bar disables the day** (`long_term.py:481-484`). At 09:31 the "move" is the first candle's own body.
3. **The module's own audit calls the direction unproven** (`long_term.py:16-50`); the 0.15% is a constant, not a dial.
4. **The contract choice and the hold disagree**: it buys a 28-day contract (delta 0.35) and sells it the same day.
5. **Target and stop are equal in percent, but the lot starts under water**: it buys at the ask and is judged on the bid; R6 allows a spread up to 3.75% of the ask. In stock terms on 24 Nov the target needed about $4.90 to $6.89 of TSLA and the 15% stop only about $4.13 to $5.20 (section 9).
6. **The stop is not a must-fill sale** (3 ticks), and it is checked once a cycle on a bid up to 30 s old; 17 Nov stops sold at -29% and -33% (CLAUDE.md; not re-measured).
7. **The picker ignores the rules that refuse most cycles** (R6 line, R9, R14, R15, R17, R21): one pick, often refused. The gate-first shadow records alternatives but never trades them.
8. **R17 will block it before the Q4 report**: a 28-day contract spans the report. No entry is possible 30 Dec 2026 to 22 Jan 2027, and R17 refuses everything from 27 Jan 2027 16:05 ET unless the Q4 row in `events.py` is confirmed (CLAUDE.md).
9. **No pause after a stop**, except for the same contract (`engine.py:9141`).
10. **Same-side stacking**: one lot per cycle while the direction holds, up to R20, R21, R15 and cash.
11. **No loss halt on paper**: a bad day is bounded only by R20 (10 fills), R21 ($2,000 open at a time) and cash.
12. **Exits are decided about once a minute**; the 5 s watch only publishes.
13. **A same-day sale with no fresh bid holds**, so a lot can pass the bell.
14. **Profit floor**: it can sell under the price paid on a gap; it is armed only by bids this process saw; its memory is lost at a restart; its sale is not must-fill.
15. **The what-if grade is not the real exit**: `long_term_prediction` rows use a one-hour hold. A learner reading them does not measure the live exits.
16. **Text drift**: the built-in stop default is 0.20 and `docs/long-term.md` still says 0.25; the live value is 0.15. A bare `config_sync --apply` would delete the 0.15 row.

## 6. Strategy 2: `opening_drive` (shadow)

Paths are relative to the repository. "Settings row" = the value in the settings table (`~/.trading-bot/config_cache.json`); "default" = `DEFAULTS` in `src/tbot/config.py`. Ledger facts were read read-only at about 13:35 ET on 24 Nov 2026.

### 6.0 Status today

| Item | Fact | Source |
|---|---|---|
| Mode | `opening_drive_mode` = `shadow` (settings row; default `config.py:1992`) | |
| Orders | None. Two separate locks stop them | |
| Lock 1: confidence gate | min(earned confidence, capability ceiling) must reach 0.33, or the drive returns no intent | `app.py:8123-8135` |
| Lock 2: tier gate | The engine never sends an intent of a shadow-tier strategy | `engine.py:2853`, `9303-9320` |
| Earned confidence | **0.1857**. Record: 31 independent windows, 10 wins, 49 lots, net -$471.56. Bounds 0.1857 to 0.4986 | `~/.trading-bot/lessons.json`; re-computed with `learning/earned.py:108` |
| Last real drive fill | 29 Oct 2026 | ledger |

So the drive fires on paper, is refused at the confidence gate, and records "what-if" rows (6.5).

### 6.1 What it would trade, and how the contract is chosen

| Item | Rule | Value in force | Source |
|---|---|---|---|
| Side | TSLA. A move up buys a call; a move down buys a put | | `contract_selection.py:536`, `app.py:7726` |
| Size | 1 contract times the capability multiplier | | `app.py:8339`, `compute/decision.py:841` |
| Days to expiry | 1 to `max_dte`; never 0 days | `max_dte` 90 | `contract_selection.py:80`, `578`, `588` |
| Delta | 0.08 to 0.65 (absolute) | settings row | `contract_selection.py:639` |
| Liquidity | mid $0.50 or more; spread 5% of mid or less; open interest 200 or more | settings rows | `risk/rules.py:328-353` |
| Budget | min(max(capital, float) x 0.40, $1,500) x share 1.0, and not over min(0.40 x float equity, $1,500). About **$800** at a $2,000 float | capital 1,000, float $2,000 | `contract_selection.py:157-228`, `risk/portfolio.py:1606-1680` |
| R6 cost gate | friction x 4 must be at most min(ladder +50%, max($12, 4% x price x 100)) | 4.0, $12, 0.04 | `risk/cost_gate.py:125-199`, `245-300` |
| Friction | one full bid-ask spread x 100, no fees | | `data/chain.py:495-503` |
| Rich-expiry skip | skip an expiry the surface calls RICH with premium over 0.09; an expiry with no reading is refused | `opening_drive_rich_premium_max` 0.09 | `contract_selection.py:231-279`, `591-598` |
| Decay ceiling | theta budget 0.20 x 6.5 h / 1 h = **130% of premium a day**; unreadable theta is refused | `entry_decay_horizon_hours` 1.0 | `contract_selection.py:574-577`, `629-632` |

Ranking: the **nearest expiry** that has any admitted contract, then the **highest absolute delta**; ties on the symbol (`contract_selection.py:912-913`). No score and no quote-age stage. Pricing: `reprice`, then `entry_limit(max_cost=budget)` (`app.py:8315-8330`).

### 6.2 When it fires

It fires on a level, not on a cross (`read_drive`, `shadow_learning/compute/opening_drive.py:1157`):

| Gate | Rule | Value in force | Source |
|---|---|---|---|
| Switches | `opening_drive_enabled`, `learning_mode`; a prod profile is refused | | `opening_drive.py:1245`, `1278` |
| Window | open + 1 min to open + 360 min: **09:31 to 15:30 ET** on a full day; the end is not tied to an early close | 1.0 and 360.0 | `opening_drive.py:1295-1301` |
| Open price | the open of the bar stamped exactly 09:30 (not the previous close: the gap is left out) | | `opening_drive.py:1038-1062` |
| Last price | the close of the newest FINAL 1-minute Webull bar, at most 180 s old | | `app.py:6276-6284`; `opening_drive.py:1128` |
| Trigger | move = (last - open) / open; fires at abs(move) **0.15%** or more | `opening_drive_move_threshold` 0.0015 | `opening_drive.py:1323`, `1375` |
| Chart gate | record mode (6.3) | | |

Re-fire limits (`OpeningDriveLog.blocked`, `opening_drive.py:849-929`): 15 fires a day; 1 minute between fires; the move must extend by 0.30% (0.15% when the chart passed) on the same side; a move across the open is a new signal. **These limits count real fills only** (`_note_opening_drive`, `app.py:8617`), and the drive has not filled since 29 Oct. So in shadow the drive "fires" on every cycle with abs(move) of 0.15% or more.

At 09:31 the newest final bar is the 09:30 bar, so the first reading is the body of the first one-minute candle.

### 6.3 The chart gate (record mode)

- Mode `record`: the verdict is computed and stored, and it never refuses (`opening_drive.py:442-476`).
- Input: 5-minute bars of the same Webull tape, closed bars only, gap-adjusted; 200 bars needed, at most 3 missed (`app.py:6286-6299`, `regime.py:208`, `219`).
- An up move "passes" when all three hold: the MACD(12,26,9) histogram is above 0 and not below the previous bar's; the close is above its 20-period EMA; RSI(14) is under 75 (mirrored for down, RSI over 25) (`opening_drive.py:618-629`).
- In `veto` mode a veto or an unreadable chart would refuse the fire (`opening_drive.py:1383`).
- One effect remains in record mode: a PASS shortens the re-fire move change to 0.15%.
- In the recent log, 1,053 reads said `veto` and 358 said `pass`; every one went ahead.

### 6.4 The confidence gate, and why it does not act

1. `earned_confidence` starts from the drive's prior 0.55 (`opening_drive.py:301`) and reads the drive's record of real fills (`path_performance["opening_drive"]`).
2. Under 30 independent windows it returns the prior. At 30 or more it applies a Wilson lower bound (z 1.96). A record whose upper bound is at or under the break-even is a "proven loser" and drops to its lower bound (`earned.py:277`, `336-358`).
3. The break-even is read as `config.get("drive_break_even", 0.70)` (`app.py:8118`). The key is in neither the defaults nor the settings table, so **0.70** runs.
4. Checked by running the function: 31 windows with 10 wins gives 0.1857; 15 wins 0.3197; 16 wins 0.3484; 17 wins 0.55 (the prior).
5. The gate refuses when confidence < 0.33 (`learning_act_threshold`) and the override is off (`app.py:8123-8135`).
6. **Drive lock:** the record judged at the floor (31 windows, 10 wins, 22 Nov) is kept if a later count falls under 30; an unreadable lock state holds the drive at 0.0 (`earned.py:74`, `222-257`).
7. `opening_drive_earn_back_override` = False. It opens only the confidence gate, not the tier gate.
8. The earn-back readiness check needs 30 trades, 5 days, 80% wins and a mean of $0 or more. It counts only rows with signal `opening_drive`, and there are none since 29 Oct (`tier_promotion.py:98`, `224-235`, `508`).

### 6.5 What it records while refused

**A. What-if row** (`opening_drive_confidence_refused`, `risk_allowed` False; `learning/shadow.py:941-1010`): one row per fired cycle, keyed (cycle, contract), on the contract `select_contract` returns at the drive's own limit. Daily ceiling 400 (settings row; default 100). Ledger: 785 rows from 10 to 24 Nov.

**B. Arms N0, L1, L2** (`arm_picks`, `opening_drive.py:1414-1530`): N0 any expiry from 1 day; L1 5 to 9 days; L2 10 days or more. Each takes the nearest expiry in its range and the highest delta, with the cost gate, the spread rule and the rich skip lifted. Once per Eastern day and side; at most 6 rows a day. Since 24 Nov they are also staged while the drive is refused (`app.py:7885-7926`).

**C. Grading** (`learning/shadow.py:1651-1790`): held 1 hour; the exit is the recorded bid nearest the due time (from 120 s before to 900 s after). **No stop, target or other exit rung is applied**: a one-hour time exit at the bid.

### 6.6 The exit ladder it would use if it acted

See section 4.3 (`should_exit`). In short: the session-end sale at 15:40 (15:30 near a release), TARGET +50%, QUICK_PROFIT max($12, 4% of the price paid) on a fresh bid, STOP -25%, GIVEBACK after +$5, TRAIL, TREND (10-bar channel, in profit only), THETA, TIME (1 trading hour, carried to 4 hours while the stock moves its way).

### 6.7 Data it reads

The Webull 1-minute final bar book for the move; the 5-minute aggregate of the same tape for the chart gate; the Webull option chain (hot band 0 to 21 days, warm band to 90 days) and the volatility surface for the contract; `lessons.json` for its record.

### 6.8 Weak points visible in the code

1. **The re-fire limits are inert in shadow** (6.2): every cycle over 0.15% is a fire, so the rows are strongly correlated; only the 400-a-day ceiling limits them.
2. **The trigger is a level and mostly one minute**: at 09:31 the "move" is the body of the first candle. The open is the first print of that bar; a comment records a $0.11 to $0.69 difference from the vendor's open, against a trigger of about $1.10 (`opening_drive.py:1038-1050`).
3. **The chart gate is stale at the open**: from 09:31 to 09:35 the newest closed 5-minute bar is the previous session's last (`opening_drive.py:640-645`).
4. **The what-if grade does not test the real exits** (6.5 C): it cannot say how the strategy would have done with its ladder.
5. **The ladder is lopsided**: the take-profit max($12, 4%) against a -25% stop. At a $1.00 premium that is +$12 against -$25 (about 68% wins needed before costs); at $2.00, +$12 against -$50 (about 81%). The 0.70 break-even is not re-derived for the current ladder (not verified).
6. **A dead end in learning**: the gate reads only real fills, and the drive cannot fill. What-if and arm rows are counterfactual and never count. Only the override or a code change can move 0.1857.
7. **Two locks**: the override still meets the tier gate; the mode must also be `act`.
8. **Cycles with poor data quality never reach the what-if staging** (`app.py:8069-8079`).
9. **What-if rows run no risk rule** (R1 to R22, R9 staleness); a recorded contract may be one the engine would refuse.
10. **The what-if prices on a different clock** than the main path (`app.py:7804-7830`: "a reasonable, not exact, stand-in").
11. **An arm look can be spent with no row** (`app.py:7749-7760`).
12. **Half day (inferred, not run)**: the window ends at open + 360 min whatever the close. On Fri 27 Nov (13:00 close) a what-if inside the flatten window is graded at once, close to a loss of the spread.
13. **Stale text**: the comment above `opening_drive_max_fires_per_day` says "One" (value 15) (`config.py:1506-1516`); the `blocked` docstring says "twenty on paper" (`opening_drive.py:839`).
14. **The record is old and mixed**: the 31 windows are from before 29 Oct and span the 5 Oct quick-profit change and the 13 Oct trigger and stop changes. The gate judges today's strategy on that mix.

## 7. Strategy 3: `macd_rsi` (shadow)

**In one paragraph.** This is the operator's reversal rule of 18 Oct 2026. It reads closed 5-minute TSLA bars. It buys a CALL when RSI is low and the MACD histogram has just turned up, and a PUT on the mirror. `macd_rsi_mode` is `shadow` (`src/tbot/config.py:1993`), so the engine builds and risk-checks the order and never sends it (`src/tbot/engine.py:2853-2855`, `9303-9320`). It only records. Its own notes say no edge was found (7.6).

### 7.0 Settings: defaults beside the values in force

| Key | Default (`config.py` line) | In force | Allowed range |
|---|---|---|---|
| `macd_rsi_enabled` / `macd_rsi_mode` | True / `shadow` (1733, 1993) | True / `shadow` | `act` is the only value that orders |
| `macd_rsi_indicator_exit_enabled` | True (1739) | True | |
| `macd_rsi_rsi_low` (CALL line) | 30 (1745) | **44.3** | 10 to 45 |
| `macd_rsi_rsi_high` (PUT line) | 70 (1746) | **55** | 55 to 90 |
| `macd_rsi_rsi_exit` | 50 (1747) | 50 | 40 to 60 |
| `macd_rsi_adx_flat` | 20 (1748) | **5** | 5 to 40 |
| `macd_rsi_first_signal_min` | 5 (1754) | 5 | |
| `macd_rsi_last_signal_min` | 330 (1755) | **385** | 60 to 385 |
| `macd_rsi_max_fires_per_day` | 10 (1768) | **15** | at most 15 |
| `macd_rsi_cooloff_min` | 15 (1771) | **0** | 0 to 120 |
| `macd_rsi_take_profit_dollars` | 30 (1779) | 30 | 20 to 40 |
| `macd_rsi_min_dte` | 5 (1787) | 5 | 0 to 30 |

The six bold rows are lenient shadow rows set by hand on 18 Nov 2026 at 14:19 ET; `rsi_low` moved from 45 to 44.3 on 21 Nov on his word (19:00:26 ET). They are listed as deliberate in `ACKNOWLEDGED_SHADOW_ROWS` (`config.py:4430-4442`). Five of the six sit at, or 0.7 from, the edge of their range (all values checked in the settings table).

### 7.1 The entry rule

**Bars.** The Webull bar book's FINAL 1-minute bars (mode `on`; any other mode gives no reading, `app.py:8738-8747`), built into 5-minute bars from the open. A 5-minute bar is used only when all five minutes are final; a missing minute is a hole, never filled in (`data/bar_aggregate.py:148-200`). The forming bar is never read. Indicators run on gap-adjusted closes, so the overnight gap is left out (`macd_rsi.py:451`). RSI is Wilder 14, MACD 12/26/9 (histogram = MACD line - signal line), ADX Wilder 14. At least 183 closed 5-minute bars are needed.

**Condition** (`macd_rsi.py:615-619`, checked):
- **CALL**: RSI at or under `rsi_low` (44.3) AND histogram below 0 AND histogram above the previous one AND the previous one at or under the one before. That is the first up-tick of a falling or flat negative histogram.
- **PUT**: RSI at or over `rsi_high` (55) AND histogram above 0 AND histogram below the previous AND the previous at or over the one before.
- A signal is `flat-ignored` if ADX is under `adx_flat` (5) (line 622).
- A signal older than 300 s is dropped (`SIGNAL_VALID_S`, line 125).

**Window.** The first bar close is 09:35; the last is open + 385 min = **15:55** (the default 330 gives 15:00). But the engine stops all proposals from 15:39 (the flatten gate), so the last bar that can lead to a proposal closes at 15:35. Bars closing 15:40 to 15:55 are recorded as "blocked".

**Caps.** 15 fires a day, one open position, the same signal not taken twice, 0-minute cool-off, 1 contract. **In shadow none of these caps can bind**: they read a log that only real fills write (`app.py:9303-9333`).

**Side.** CALL buys a call (right C); PUT buys a put (right P). Expiries under 5 days are removed first (`app.py:8851-8853`).

### 7.2 How a signal becomes a contract

The strategy calls the opening drive's `select_contract` with a reading in the signal's direction (`app.py:8826-8856`). The stages (`contract_selection.py:423-424`, `588-700`): today's book; 1 to 90 days; the rich-expiry skip; a decay ceiling of 130% of premium a day; side; quote not older than the open; delta 0.08 to 0.65; mid $0.50 or more, spread 5% of mid or less, open interest 200 or more; the budget (0.40 x the larger of capital and float, at most $1,500); the R6 cost gate; not held, not cooling off. Among survivors the **nearest expiry wins**, then the **highest delta**. Pricing: `reprice`, then `entry_limit` (a marketable limit at the ask).

**Why most signals end `no-contract`.** R6 takes the smallest of the ladder's +50% and the global quick-profit tier max($12, 4% of premium), and needs friction x 4 at most that. So a contract passes only with a **spread of 3 cents or less, or 1% of the price when that is larger**. R6 reads the global $12 tier, not the strategy's own $30 target (documented as deliberate, `docs/macd-rsi.md` 3.6). At $30, a $7.50 friction would pass. Ledger, all signals 19 Oct to 24 Nov: 30 signals, best outcome `no-contract` 16, `blocked` 10, `proposed` 2, `filled` 1 (28 Oct), dropped 1.

### 7.3 Exits, if it acted

- **Own take-profit**: max($30, 4% of the price paid x 100), on a fresh printed bid (`exits.py:2064-2122`). A $10 contract sells at +$40, not $30.
- **Indicator exit** (`macd_rsi.py:692-745`): a CALL lot is sold when RSI crosses up through 50 or the histogram turns down; a PUT lot on the mirror. Only on a fresh bid **above the price paid**: it never helps a loser.
- **The shared ladder** (section 4.3): session end 15:40, TARGET +50%, STOP -25%, GIVEBACK after +$5, TRAIL, TREND, THETA, TIME 1 hour (to 4 hours while the stock moves its way).

### 7.4 What it records

- `macd_rsi_bar`: one row per 5-minute slot in the window: status (`signal`, `flat-ignored`, `no-signal`, `warming`, `stale`, `gap`, `no-bars`), RSI, MACD, histogram, ADX, close, the outcome, and grades of the stock move 30 and 60 minutes later (signed in the signal's favour).
- The outcome ladder, lowest first: `none`; `ignored:flat market` / `dropped:signal older than one bar`; `blocked:<why>`; `no-contract`; `refused-by-<rule>`; `proposed`; `filled`. `best_outcome` keeps the furthest rung reached.
- `shadow_prediction` rows with signal `macd_rsi` (`docs/macd-rsi.md:212` says it does not use this table; the code does). They are graded as **a flat one-hour hold** at the bid, so they do not apply the strategy's own $30 target or indicator exit.

### 7.5 The watcher

- **Pre-market look, TSLA only**: from 08:00 ET to the open, one bars request every 5 minutes; it records RSI, MACD and ADX at the previous close and what the rule would look for at the open; written once from 09:20.
- **Second profile `learned_15m`, in session**: reads the bot's own tape (no request). CALL only: RSI(14) at or under 20 on a 15-minute bar, histogram under zero, ADX 20 or more. Exits on the stock: RSI back over 50, a 15 bp target, 120 minutes, the 15:40 flatten. **No stop.** Graded in basis points of the stock, not option prices.
- It no longer watches SPY or QQQ (N13, 20 Nov). A separate record-only market lane reads SPY and QQQ bars since 24 Nov (section 3).

### 7.6 Weak points visible in the code or its own notes

1. **No measured edge**: a near cousin of the rule gave +0.58 bp at 30 min (t +0.25) and its reversal exit -4.77 bp (t -1.68); the literal rule "has NOT been measured on a long history" (`macd_rsi.py:19-30`). The watcher's notes say none of 12 pre-registered forms made money after costs (`macd_rsi_watch.py:24-28`).
2. **The lenient rows widen the rule far past the textbook one**: a CALL needs RSI 44.3 or less (the default is 30), a PUT 55 or more (70). ADX 5 almost never filters. Measured (ledger): before the 18 Nov loosening, 8 of 12 signals went the right way at 30 minutes (+23.5 bp on average); since, 6 of 16 (-30.8 bp).
3. **The shadow caps are dead** (7.1), so one signal can be proposed again on each cycle inside its 300 s.
4. **The shadow grade is not the strategy** (7.4): tuning on these rows tunes toward a flat one-hour hold.
5. **R6 uses the global $12 tier** (7.2): a 3-cent spread cap; most signals end `no-contract`. The sample is thin (7 graded what-if rows in all).
6. **The $30 target is not always $30** (7.3).
7. **The indicator exit never helps a loser**; a losing lot waits for the stop, the clock or theta.
8. **Proposals end earlier than the window says** (15:39, not 15:55).
9. **`learned_15m` adds a 15 bp target of its own**; its own label says it spans zero out of sample and "loses since 2023 (-38 bp)" (`macd_rsi_watch.py:596-600`).
10. **`learned_15m` can book a zero-length trade** at 15:45 (derived from code, not checked on data).
11. **`macd_rsi_watch_stop_bp` is unused** (`macd_rsi_watcher.py:418-419`).
12. **Text drift** in `docs/macd-rsi.md`: the window (15:00), the bars needed (181), the stages (8, the code has 12), the flat $30, the fires cap (10), old file paths.

## 8. Strategy 4: `signal_desk` (shadow)

**Status.** `signal_desk_mode` is `shadow`. The desk places no order. If one of its candidates cleared the acting bar, it would be risk-checked, recorded, and then blocked by the tier gate (`src/tbot/engine.py:2818-2854`, `9303-9320`). With the values in force nothing can clear (8.3), so the desk writes only what-if rows, readings and counts.

In this section `src/...` means `src/tbot/...`.

### 8.0 Values in force

| Key | In force | Source |
|---|---|---|
| `signal_desk_mode` / `signal_desk_enabled` | shadow / True | settings row |
| five per-signal switches (`signal_desk_<name>_enabled`) | all True | settings rows; keys at `src/shadow_learning/compute/signal_desk.py:109-115` |
| `learning_mode` | True | DEFAULTS `src/config.py:1086` |
| `learning_act_threshold` (the acting bar) | 0.33 | settings row; `config.py:1202` |
| `chart_cap` (key) / effective chart cap | 0.35 / **0.264** | effective = min(0.35, 0.80 x 0.33) (`src/compute/conviction.py:144-173`, `src/app.py:10281-10312`); the boot log of 24 Nov 07:03:24 ET says "the chart cap is unchanged at 0.264" |
| `news_cluster_enabled` | **False** | settings row (DEFAULTS True, `config.py:2463`) |
| `signal_desk_mean_reversion_rsi_low` / `_high` | **45 / 55** | settings rows; DEFAULTS 30 / 70 (`config.py:1794-1795`); lenient shadow rows set by hand on 18 Nov (`config.py:4442-4443`) |
| `signal_desk_macd_cross_floor` | 0.20 | settings row |
| `signal_desk_refire_min_gap_min` | 30 | settings row |
| `signal_desk_shadow_bar_enabled` / `signal_desk_shadow_act_threshold` | True / **0.08** | settings rows |
| `shadow_signal_desk_max_rows_per_day` | 400 | settings row |
| `max_hold_hours` | 1.0 | settings row |
| `signal_grading_horizon_min` | 5.0 | settings row |
| Candidate filters | `max_dte` 90, delta 0.08 to 0.65, `min_premium` 0.50, `max_spread_fraction` 0.05, `min_open_interest` 200, `target_friction_multiple` 4.0, quick profit $12 / 4%, `entry_decay_horizon_hours` 1.0, `max_cost_per_contract` 1500, `max_position_fraction` 0.40 | settings rows |

### 8.1 What a "view" is and what it reads

A view is one `MarketView`. It is built once per cycle and shared by every strategy and the Strategy Lab (`src/app.py:6914-6981`; `build_view` at `src/compute/marketview.py:777-999`). The proposer calls `publish_view`, then `propose_signal_desk` (`app.py:10385`, `10611-10634`).

| Part | Source |
|---|---|
| Chart (`view.chart`) | The 5-minute Webull bars through `read_regime` (`app.py:12635`, `src/compute/regime.py:234-339`). Only closed regular-session bars, gap-adjusted. It needs 200 bars (`MIN_BARS`) and at most 3 missed bars, or the chart is "unknown". RSI 14. MACD (12, 26, 9). Momentum is RISING if the histogram is above +0.02, FALLING if below -0.02, else FLAT. RSI 70 or more is OVERBOUGHT; 30 or less is OVERSOLD (`regime.py:239-241`, `309-321`). `just_crossed` means the histogram changed sign on the last closed bar (`regime.py:323-328`). |
| Chart direction | `Regime.direction` returns "up" only when momentum is RISING and the chart is OVERBOUGHT. Otherwise it returns "unclear". **It never returns "down"** (`regime.py:138-142`, checked). |
| `view.reading` (the thesis) | News if `news_cluster_enabled`, else a structural reading, else a chart-only reading (`marketview.py:944-989`). **News is skipped on paper** (`marketview.py:953`). The structural reading needs a chart "up" and a cheap front expiry; its confidence is min(0.80, 0.80 x buyer_factor / 1.10, ceiling) (`marketview.py:291-338`). The chart-only reading is a flat 0.20 with direction "up" (`marketview.py:341-369`). |
| Data quality (`view.accuracy`) | `assess_data`. Tradeable at a score of 0.60 or more (`src/compute/confidence.py:383-385`). The score is a factor in the contract score. |
| Gamma (`view.gamma`) | `read_gamma_regime`: POSITIVE, NEGATIVE or UNKNOWN (UNKNOWN when the flip estimates straddle spot) (`src/compute/gex.py:1082-1142`). |
| Volatility, surface, marks | Realised against implied per expiry (`buyer_factor` 0.70 to 1.10), the fitted surface, corrected marks (`marketview.py:889-943`). |
| Flow | Per contract, volume over open interest (`src/compute/decision.py:247-330`). |

**Candidate rows.** The desk does not see the whole chain. It gets the rows of `_candidate_universe` (`app.py:10131-10278`):
- the cap: min(float equity x 0.40, `max_cost_per_contract`) (`src/risk/portfolio.py:1651-1678`);
- 1 day or more to expiry (R18), up to `max_dte`;
- the liquidity filters of R3 (premium, spread, open interest) (`src/risk/rules.py:328-353`);
- delta 0.08 to 0.65;
- the R6 cost gate (`marketview.py:631`);
- a decay ceiling of 130% of premium a day (`app.py:10206-10207`);
- the front-expiry event kink, and "no room in a held contract".

### 8.2 The five signals

The desk runs five signals (`signal_desk.py:83`, `lab_signals.py:503-510`). Each runs twice a cycle: as itself and as its mirror (`signal_desk.py:313`).

| Signal | Reads when | Direction | Strength | Source |
|---|---|---|---|---|
| `conviction` | `view.reading` exists. News is off, so this is the structural or chart-only reading, combined with `chart_path(view.chart, cap=chart_cap)`; the stronger wins | "up" only (the chart gives no "down") | max(reading, chart score). Structural can reach 0.80 | `lab_signals.py:125-198`; `conviction.py:270-315`, `400-470` |
| `momentum` | Data tradeable AND RSI 70 or more AND MACD histogram above +0.02 | "up" only | min(0.90, 0.20 + abs(RSI-50)/50 x 0.90), +0.05 (max 0.95) on a fresh up-cross. RSI 70 gives 0.56 | `lab_signals.py:201-231`; `conviction.py:295-315` |
| `mean_reversion` | Chart known, data tradeable, RSI at or below the low line or at or above the high line (45 / 55 in force) | RSI 45 or less gives "up"; 55 or more gives "down" | min(0.90, 0.20 + abs(RSI-50)/50 x 0.90). RSI 45 or 55 gives 0.29 | `lab_signals.py:80-89`, `234-289` |
| `macd_cross` | Chart known, `just_crossed` is up or down, data tradeable | The direction of the cross | min(0.75, floor + min(1.0, abs(histogram)) x 0.55), floor 0.20 | `lab_signals.py:292-332` |
| `negative_gamma` | A gamma flip exists AND the regime is NEGATIVE; then it returns `momentum(view)`, so it also needs RSI 70 or more and a rising histogram | "up" only | Same as `momentum` | `lab_signals.py:378-400` |

**The `_inverted` mirror.** `invert_reading` swaps up and down and keeps the same confidence (`lab_signals.py:105-121`, called at `597`). A mirror is silent when its parent is silent. Mirror tags are `<name>_inverted`. They are the way the desk makes a put from a chart-up signal.

**What is recorded.** For each up or down reading the desk keeps (tag, direction, raw confidence, cleared) (`signal_desk.py:391-394`). The readings are graded against the stock 5 minutes later (`signal_reading`, `app.py:5176-5235`). One `signal_desk_decision_features` row holds RSI, MACD, momentum, extension, gamma regime and net GEX (`signal_desk.py:491-529`).

### 8.3 The two bars, and why the desk reaches no contract at the acting bar

**Bar 1: the reading.** The desk compares `actable`, not the raw reading (`signal_desk.py:365-368`, `469-488`):
- actable = min(reading confidence, capability-ladder ceiling);
- a reading carried by the chart is also held to the chart cap;
- cleared = actable at 0.33 or more.

The chart cap is 0.264, below 0.33. So **no chart-carried reading can ever clear**. With news off, all five signals are chart-carried.

**Bar 2: the contract score.** `_best_intent` ranks with `rank_contracts(...)` and `apply_volatility` (`signal_desk.py:788-790`). The score is conviction x flow x precedent x regime x gamma x data quality, then x the volatility factor 0.70 to 1.10 (`decision.py:691`, `785-838`):
- conviction = the reading, held at the chart cap (`decision.py:598`);
- flow = 0.95 (volume/open interest 2.0x or more), 0.85 (1.2x), 0.70 (0.5x), else 0.55; 0.50 with no open interest (`decision.py:220-225`);
- precedent, regime and gamma = 1.0 (not passed);
- data = `view.accuracy.score` (about 0.88, `config.py:2254`).

The upper bound is 0.264 x 0.95 x 1.10 = **0.276**, under 0.33. So the desk cannot reach a contract at the acting bar, for two separate reasons. Measured on 18 Nov: 0 of 164 desk rows reached a contract; the best contract score was 0.198, the median 0.122 (`config.py:2238-2256`).

### 8.4 The shadow bar: the what-if path

`desk_shadow_bar` (`src/learning/shadow.py:1071-1089`) is on only on the paper profile, with the switch true and 0 < bar < the acting bar. For a reading that did not clear, `_stage_shadow_view` (`signal_desk.py:698-748`) acts when 0.08 <= actable < 0.33. It calls the same `_best_intent` with 0.08 as the bar. That builds an `OrderIntent` in memory, reads its quote, limit and ages, and **drops it** (`signal_desk.py:733-742`). The record (`DeskShadowView`) has no side and no quantity and never reaches the engine.

| Item | Value |
|---|---|
| Table / signal | `shadow_prediction`, signal `<tag>_below_bar` (ten names, `src/storage/shadow.py:203-209`) |
| Risk fields | `risk_allowed` false, refusing rule `BELOW_SHADOW_BAR`: no risk rule ever saw it |
| Confidence stored | the contract score |
| Size, entry | one contract, entry at the limit |
| Daily ceiling | 400 new rows per Eastern date across the ten names |
| Key | unique on (cycle, contract): two views on one contract in one cycle keep only the first |
| Learner use | the names are counterfactual signals: they never count as the desk's own record (`storage/shadow.py:227-228`) |

**Grading** (`resolve_due`, `learning/shadow.py:1651-1790`): due 1 hour after the view, or 20 minutes before the close if sooner. The exit is the recorded bid nearest the due time, from 120 s before to 900 s after. P&L = (bid - entry limit) x 100. WIN above zero. No stop, no target, no fees.

### 8.5 Fates and silence

Both go into `signal_desk_silence` as counts per day (`src/storage/signal_silence.py`). Nothing on the trading path reads them.

**Silence** (one code per signal per cycle): `read`; `off`; `error`; the rule said no (`rsi_below_overbought`, `momentum_not_rising`, `no_reading`, `combined_unclear`, `gamma_not_negative`, `rsi_inside_band`, `no_cross_on_last_closed_bar`); unknown (`chart_unknown`, `data_not_tradeable`, `gamma_unknown`, `unexplained`) (`lab_signals.py:600-781`).

**Fates** (one per directional reading per cycle, `code = "fate:<fate>"`):

| Fate | Meaning |
|---|---|
| `cleared_intent`, `cleared_held`, `cleared_no_contract`, `cleared_pricing_error` | Cleared the 0.33 bar (not reachable today, 8.3) |
| `under_shadow_bar` | actable not in [0.08, 0.33) |
| `no_contract:<stage>` | In the window, but no contract; the stage is the furthest one reached: `no_side_rows`, `no_actionable_score`, `over_cap`, `unpriced`, `limit_refused`, `friction_unknown`, `cost_gate_refused`, `qty_zero` |
| `stage_fault` | the staging raised |
| `duplicate_contract_in_cycle` | another view already claimed the contract this cycle |
| `view_unreadable` | the staged record could not be read |
| `row_written` / `row_updated` | row inserted / updated |
| `over_ceiling` | the 400-a-day ceiling was reached |
| `displaced` | another strategy's row held the key |
| `write_failed` | the write failed |

### 8.6 How a what-if contract is picked and priced

`_best_intent` (`signal_desk.py:751-906`) makes one candidate per tag per cycle:
1. Side: "up" wants calls, "down" wants puts. Only rows of that side that pass the cost gate are kept.
2. R6: friction x 4.0 must be at most min(0.50 x premium, max($12, 4% x premium)) in dollars (`src/risk/cost_gate.py:159-199`).
3. Rank by score; keep scores at or above the bar (0.08 for a what-if).
4. Walk down the ranking until one contract passes: a quote with ask x 100 inside the cap; a fair value from `reprice`; a limit from `entry_limit` (refused above fair value); known friction; the cost gate on the real limit; a quantity above zero.

### 8.7 Exits

What-if rows: no exit ladder (8.4). If the desk ever acted on paper, its fills would use the shared ladder `should_exit` (section 4).

### 8.8 Weak points visible in the code or its own notes

1. **The acting bar cannot be reached** (8.3): chart cap 0.264 < 0.33, and the contract score is bounded at about 0.276.
2. **The chart has no "down" leg** (`regime.py:138-142`). `conviction`, `momentum` and `negative_gamma` can only say "up". Puts come only from the mirrors, from `mean_reversion` at RSI 55 or more, and from `macd_cross` down-crosses.
3. **Three of five signals share one trigger**: RSI 70 or more with a rising histogram (`conviction` chart path, `momentum`, `negative_gamma`). The 70 line is a default argument of `read_regime` (`regime.py:239`), not a setting. On days whose highest RSI was 56.6 they wrote nothing for days (`signal_silence.py:3-7`).
4. **The chart cap flattens strength**: at 45/55 every `mean_reversion` reading is 0.29 or more, so its actable is always 0.264. RSI 45 and RSI 30 look the same to the score.
5. **`mean_reversion` at 45/55 is almost always on**: it is silent only while RSI is between 45 and 55. The lines are hand-set lenient rows, not a measured band.
6. **The code's own evidence is negative**: `mean_reversion` up-rate 40.0% against a 50.2% base (n=140, `lab_signals.py:240-245`); `macd_cross` up 42.6% of 136 against 48.7% (`lab_signals.py:302-304`). The desk's header says "Not a claim of edge" (`signal_desk.py:15-19`).
7. **Parent and mirror are opposite bets on one trigger.** Both pay the spread. Pooled totals depend on row order (+$205 or -$25 on 20 Nov); the review prints them apart since F13.
8. **What-if rows skip every risk rule** (R17, R16, R2 and the rest) (`signal_desk.py:132-137`).
9. **The what-if grade is not the exit ladder**: hold 1 hour at the bid, no stop, no target, no fees.
10. **No re-fire gap on what-if rows**: the 30-minute gap runs only for cleared readings (`signal_desk.py:410-417`). One idea writes a row every cycle; count independent windows, never rows.
11. **Rows can be lost**: before the attribution table, 37% of what-if attempts lost their row to another strategy's row on the same key (CLAUDE.md W2-RECORDS; not re-measured).
12. **The contract score leaves out gamma, precedent and the chart factor** on purpose (`signal_desk.py:32-38`).
13. **Early-session flow bias**: volume/open interest reads low in the morning (67 of 74 candidates on the 0.55 floor at 09:48 on one capture, `decision.py:109-119`: "known and unfixed").
14. **Stale text**: the `signal_desk.py` header says "20 trades a day, 4 concurrent positions, $250 a contract" (`signal_desk.py:44-47`); the values in force are 15 trades, $1,500 a contract.

## 9. Results of each strategy (measured, read-only ledger, 24 Nov 2026 about 13:40 ET; the test-variant row re-read at about 14:03)

Real trades are after fees. What-if rows are modelled, before fees, graded at a fixed one-hour hold at the recorded bid (not by each strategy's own exits), and counted as **independent windows** (overlapping rows of one idea count once). Under 30 independent windows every figure is "insufficient"; under 10 it is "noisy".

### 9.1 Real paper trades, all time

| Strategy | Venue | Round trips | Wins | Net | Dates |
|---|---|---|---|---|---|
| `long_term` | Webull paper | 37 | 23 | **+$968.09** | 4 Nov to 24 Nov 2026 |
| `opening_drive` | Webull paper | 62 | 15 | **-$693.12** | 15 Sep to 29 Oct 2026 (none since: the confidence gate) |
| `opening_drive` | simulator | 1 | 0 | -$65.08 | 14 Sep 2026 |
| `mean_reversion` (before the signal desk had its name) | Webull paper | 4 | 3 | +$228.67 | 18 Sep 2026 |
| `macd_rsi` | Webull paper | 1 | 1 | +$5.88 | 28 Oct 2026 |
| `signal_desk` | | 0 | | | never reached a contract (section 8.3) |

### 9.2 `long_term` in detail (37 lots)

| Split | Lots | Wins | Net |
|---|---|---|---|
| Sold at the +15% target | 15 | 15 | +$2,892.96 |
| Sold at the stop | 13 | 0 | -$2,401.68 |
| Operator's Sell button | 5 | 4 | +$334.33 |
| Same-day sale (15:40) | 4 | 4 | +$142.48 |
| Puts | 21 | 15 | +$590.23 |
| Calls | 16 | 8 | +$377.86 |
| Overnight era (4 to 18 Nov, lots held overnight) | 14 | 9 | +$1,068.11 |
| **Same-day era (19 to 24 Nov, every lot sold the same day)** | **23** | **14** | **-$100.02** |

- Average win +$147.39 (23 lots); average loss -$172.99 (14 lots). With these sizes the strategy needs about **54% wins to break even**; it has 62% (23 of 37).
- The median hold is 60 minutes.
- All of the same-day era's profit came from one day (20 Nov, +$768.94); the other 15 same-day lots lost $868.96.
- Entry orders: on 19 and 20 Nov, 15 of 39 filled (24 cancelled); since the fresh-price entry read (22 Nov), 9 of 9 filled.
- `long_term`'s own picks that the rules refused, as one-hour what-ifs since 19 Nov: 21 windows, 12 wins, -$120. Its allowed picks, graded the same way: 11 windows, 4 wins, -$671. The real exits did better than a one-hour hold on the same entries (I).

### 9.3 Shadow (what-if) records

| Strategy and signal | Rows | Independent windows | Wins | Net (before fees) | Since 16 Nov: windows / wins / net |
|---|---|---|---|---|---|
| `opening_drive` while refused (`opening_drive_confidence_refused`, from 10 Nov) | 785 | 39 | 13 | -$122 | 27 / 9 / -$159 |
| `opening_drive` own rows (to 29 Oct) | 519 | 33 | 8 | -$497 | none |
| `opening_drive` rich-lifted (16 to 22 Oct) | 624 | 5 | 4 | +$70 | none |
| Drive test variants N0 / L1 / L2 (16 Oct to 24 Nov; one trade per session and side, so counted per trade) | 9 each | 9 trades each | 4 each | -$237 / -$171 / -$207 | 2 each (both 24 Nov): -$299 / -$268 / -$180 |
| `signal_desk` `mean_reversion` plain (from 19 Nov) | 378 | 17 | 3 | **-$385** | same |
| `signal_desk` `mean_reversion` mirror (opposite bet) | 148 | 12 | 7 | **+$299** | same |
| `signal_desk` `macd_cross` plain / mirror | 10 / 10 | 6 / 5 | 4 / 1 | +$376 / -$17 | same |
| `signal_desk` momentum, conviction, conviction mirror | 1 each | 1 each | 0 / 0 / 1 | -$16 / -$11 / +$6 | same |
| `macd_rsi` (shadow rows) | 7 | 4 | 1 | -$63 | 3 / 0 / -$84 |

`macd_rsi` signal bars (all 30, 19 Oct to 24 Nov), graded on the stock in the signal's favour: right at 30 minutes 14 of 28 (average -7.5 bp), at 60 minutes 11 of 26 (-18.8 bp). **Before the 18 Nov loosening: 8 of 12 right at 30 minutes (+23.5 bp). Since: 6 of 16 (-30.8 bp).**

### 9.4 Per day, last 11 sessions

"Trend ratio" = (open-to-close move) / (the day's high-to-low range), in size: 1 is a straight line, 0 is back where it started.

| Day | TSLA open to close | Trend ratio | `long_term` lots, net | Drive what-if (windows / wins / net) | Desk plain | Desk mirror |
|---|---|---|---|---|---|---|
| Tue 10 Nov | +2.49% | 0.97 | 2, -$360.26 (held from 9 Nov) | 2 / 1 / +$30 | - | - |
| Wed 11 Nov | +1.10% | 0.47 | 1, +$394.86 (held from 10 Nov) | 5 / 2 / +$75 | - | - |
| Thu 12 Nov | +3.01% | 0.72 | 3, **+$884.60** | 4 / 1 / -$57 | - | - |
| Fri 13 Nov | -2.91% | 0.63 | 0 | 1 / 0 / -$11 | - | - |
| Mon 16 Nov | -1.90% | 0.52 | 0 closed (2 bought, held) | 3 / 1 / +$7 | - | - |
| Tue 17 Nov | -0.57% | 0.25 | 0 (feed dead most of the day) | 1 / 0 / -$29 | - | - |
| Wed 18 Nov | -0.38% | 0.13 | 2, **-$540.26** (held from 16 Nov) | 5 / 0 / -$112 | - | - |
| Thu 19 Nov | -3.97% | 0.68 | 7, -$97.91 | 6 / 4 / -$9 | 6 / 1 / -$170 | 4 / 2 / -$73 |
| **Fri 20 Nov** | **-6.59%** | **0.83** | **8, +$768.94** | 3 / 2 / +$113 | 6 / 0 / -$162 | 4 / 4 / +$547 |
| **Mon 23 Nov** | +2.83% | 0.49 | **4, -$530.53** | 6 / 1 / -$80 | 3 / 1 / -$35 | 4 / 1 / -$33 |
| **Tue 24 Nov** (to 13:40) | -0.1% | 0.03 | **4, -$240.52** (+1 open) | 3 / 1 / -$49 | 4 / 1 / -$49 | 3 / 2 / -$14 |

Per-day desk sums can differ by a row from earlier reviews: a tie between a plain and a mirror row on one key is settled by row order (CLAUDE.md, DR-MONEY).

## 10. Day by day: the market, every `long_term` trade, and the shadow results (11 to 24 Nov 2026)

From the ledger and the bot's own 1-minute bars (read-only). Times are Eastern. "Direction and why" is the sentence the entry order itself recorded (the direction rule of 5.2). "TSLA at the buy" is the close of the 1-minute bar in which the buy happened. Net is after fees. Shadow results are one-hour what-ifs before fees, as independent windows.

### Wed 11 Nov 2026

**Market.** TSLA closed the previous session at $379.78; opened $386.58 (gap +1.79%); high $395.43 at 10:56, low $386.35 at 09:30; close $390.84 (+1.10% from the open). Range 2.3% of the open; trend ratio 0.47 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $389.68, 11:00 $394.89, 12:00 $392.64, 13:00 $392.65, 14:00 $394.06, 15:00 $391.56, 15:59 $390.84.
Market: SPY gap +0.91%, open to close +0.40% (high 13:45, low 09:47); QQQ gap +1.84%, open to close +0.46% (high 13:45, low 09:50).

**long_term (paper) entry orders sent: 0** (none).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 77 | 10 Nov 10:22 | 27 Nov 390C | 9.05 | $905 | - | $377.31 (+1.83%) | -: (no reason text on this order) (bought the day before; held overnight) | 09:30:39 | 13.0 | target | +394.86 |

Closed on this day: 1 lots, net +394.86 after fees.
long_term had a priced pick on 34 cycles; the risk rules allowed 0. Refusals by rule: R7 34, R6 5, R9 1.
Shadow (what-if, before fees, independent one-hour windows): drive 5 windows, 2 wins, +75; desk plain none graded; desk mirror none graded; macd_rsi 1 signals (0 of 1 right after 30 min).

### Thu 12 Nov 2026

**Market.** TSLA closed the previous session at $390.84; opened $385.85 (gap -1.28%); high $401.22 at 15:26, low $385.20 at 09:30; close $397.45 (+3.01% from the open). Range 4.2% of the open; trend ratio 0.72 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $391.60, 11:00 $391.45, 12:00 $391.91, 13:00 $391.36, 14:00 $390.69, 15:00 $389.96, 15:59 $397.45.
Market: SPY gap -0.78%, open to close +0.43% (high 11:23, low 09:30); QQQ gap -1.46%, open to close +1.16% (high 11:20, low 09:31).

**long_term (paper) entry orders sent: 5** (2 cancelled, 3 filled).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 78 | 10:44:08 | 27 Nov 405C | 7.3 | $730 | +0.35, 15 | $390.44 (+1.19%) | up: (no reason text on this order) | 15:41:30 | 10.65 | target | +334.86 |
| 80 | 11:04:12 | 27 Nov 410C | 5.65 | $565 | +0.30, 15 | $390.27 (+1.14%) | up: (no reason text on this order) | 15:59:24 | 8.9 | target | +324.87 |
| 79 | 12:44:42 | 27 Nov 415C | 5.0 | $500 | +0.27, 15 | $392.63 (+1.76%) | up: (no reason text on this order) | 15:41:37 | 7.25 | target | +224.87 |

Closed on this day: 3 lots, net +884.60 after fees.
long_term had a priced pick on 31 cycles; the risk rules allowed 5. Refusals by rule: R14 21, R15 21, R21 21, R7 13, R6 10, R9 7.
Shadow (what-if, before fees, independent one-hour windows): drive 4 windows, 1 wins, -57; desk plain none graded; desk mirror none graded; macd_rsi 0 signals (0 of 0 right after 30 min).

### Fri 13 Nov 2026

**Market.** TSLA closed the previous session at $397.45; opened $401.94 (gap +1.13%); high $404.40 at 09:31, low $385.83 at 11:16; close $390.22 (-2.91% from the open). Range 4.6% of the open; trend ratio 0.63 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $390.80, 11:00 $389.99, 12:00 $390.00, 13:00 $390.42, 14:00 $390.97, 15:00 $391.78, 15:59 $390.22.
Market: SPY gap +0.38%, open to close -0.74% (high 09:30, low 11:38); QQQ gap +0.05%, open to close -1.25% (high 09:30, low 11:22).

**long_term (paper) entry orders sent: 0** (none).

No long_term lot was bought or sold.
long_term had a priced pick on 4 cycles; the risk rules allowed 0. Refusals by rule: R6 4.
Shadow (what-if, before fees, independent one-hour windows): drive 1 windows, 0 wins, -11; desk plain none graded; desk mirror none graded; macd_rsi 1 signals (1 of 1 right after 30 min).

### Mon 16 Nov 2026

**Market.** TSLA closed the previous session at $390.22; opened $387.11 (gap -0.80%); high $389.80 at 09:30, low $375.63 at 14:45; close $379.74 (-1.90% from the open). Range 3.7% of the open; trend ratio 0.52 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $377.45, 11:00 $381.19, 12:00 $381.25, 13:00 $378.76, 14:00 $378.28, 15:00 $377.46, 15:59 $379.74.
Market: SPY gap -0.62%, open to close -1.30% (high 09:30, low 14:47); QQQ gap -1.31%, open to close -1.38% (high 09:45, low 15:38).

**long_term (paper) entry orders sent: 2** (2 filled).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 81 | 13:57:35 | 4 Dec 360P | 9.9 | $990 | -0.31, 18 | $378.95 (-2.11%) | down: -2.15% from the 387.11 open clears long_term's own +/-0.15% threshold on a closed bar 1.3 minutes old | 18 Nov 09:31 | 7.0 | stop | -290.13 |
| 82 | 14:58:44 | 4 Dec 350P | 7.55 | $755 | -0.25, 18 | $377.52 (-2.48%) | down: -2.46% from the 387.11 open clears long_term's own +/-0.15% threshold on a closed bar 1.5 minutes old | 18 Nov 09:31 | 5.05 | stop | -250.13 |

Closed on this day: 0 lots, net +0.00 after fees.
long_term had a priced pick on 10 cycles; the risk rules allowed 2. Refusals by rule: R6 7, R7 7, R15 6, R14 5, R21 5, R9 1.
Shadow (what-if, before fees, independent one-hour windows): drive 3 windows, 1 wins, +7; desk plain none graded; desk mirror none graded; macd_rsi 1 signals (1 of 1 right after 30 min).

### Tue 17 Nov 2026

**Market.** TSLA closed the previous session at $379.74; opened $382.28 (gap +0.67%); high $382.84 at 09:46, low $374.15 at 10:51; close $380.11 (-0.57% from the open). Range 2.3% of the open; trend ratio 0.25 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $381.45, 11:00 $379.64, 12:00 $379.97, 13:00 $380.11, 14:00 $378.26, 15:00 $378.34, 15:59 $380.11.
Market: SPY gap -0.20%, open to close -0.82% (high 09:58, low 10:54); QQQ gap +0.14%, open to close -0.86% (high 09:42, low 10:54).

**long_term (paper) entry orders sent: 0** (none).

No long_term lot was bought or sold.
long_term had a priced pick on 2 cycles; the risk rules allowed 0. Refusals by rule: R15 2, R14 2, R21 2, R6 1.
Shadow (what-if, before fees, independent one-hour windows): drive 1 windows, 0 wins, -29; desk plain none graded; desk mirror none graded; macd_rsi 0 signals (0 of 0 right after 30 min).

### Wed 18 Nov 2026

**Market.** TSLA closed the previous session at $380.11; opened $385.19 (gap +1.34%); high $389.27 at 09:30, low $378.36 at 11:21; close $383.72 (-0.38% from the open). Range 2.8% of the open; trend ratio 0.13 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $385.74, 11:00 $381.00, 12:00 $381.74, 13:00 $383.58, 14:00 $385.21, 15:00 $383.32, 15:59 $383.72.
Market: SPY gap +0.14%, open to close -0.45% (high 09:32, low 11:21); QQQ gap +0.62%, open to close -0.23% (high 10:00, low 11:21).

**long_term (paper) entry orders sent: 0** (none).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 81 | 16 Nov 13:57 | 4 Dec 360P | 9.9 | $990 | -0.31, 18 | $378.95 (-2.11%) | down: -2.15% from the 387.11 open clears long_term's own +/-0.15% threshold on a closed bar 1.3 minutes old (bought the day before; held overnight) | 09:31:13 | 7.0 | stop | -290.13 |
| 82 | 16 Nov 14:58 | 4 Dec 350P | 7.55 | $755 | -0.25, 18 | $377.52 (-2.48%) | down: -2.46% from the 387.11 open clears long_term's own +/-0.15% threshold on a closed bar 1.5 minutes old (bought the day before; held overnight) | 09:31:15 | 5.05 | stop | -250.13 |

Closed on this day: 2 lots, net -540.26 after fees.
long_term had a priced pick on 281 cycles; the risk rules allowed 0. Refusals by rule: R7 281, R6 137, R9 133.
Shadow (what-if, before fees, independent one-hour windows): drive 5 windows, 0 wins, -112; desk plain none graded; desk mirror none graded; macd_rsi 1 signals (1 of 1 right after 30 min).

### Thu 19 Nov 2026

**Market.** TSLA closed the previous session at $383.72; opened $389.90 (gap +1.61%); high $393.60 at 09:35, low $370.81 at 12:06; close $374.41 (-3.97% from the open). Range 5.8% of the open; trend ratio 0.68 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $387.05, 11:00 $381.19, 12:00 $376.22, 13:00 $377.25, 14:00 $376.72, 15:00 $375.17, 15:59 $374.41.
Market: SPY gap +1.01%, open to close -2.94% (high 09:34, low 15:05); QQQ gap +1.75%, open to close -3.88% (high 11:54, low 15:11).

**long_term (paper) entry orders sent: 15** (7 filled, 8 cancelled).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 83 | 09:33:12 | 4 Dec 410C | 7.85 | $785 | +0.33, 15 | $391.65 (+0.45%) | up: +0.49% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 2.0 minutes old | 09:54:13 | 5.95 | stop | -190.13 |
| 84 | 09:56:18 | 18 Dec 355P | 9.15 | $915 | -0.25, 29 | $386.19 (-0.95%) | down: -0.99% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 2.1 minutes old | 10:30:24 | 10.15 | operator_manual | +99.86 |
| 85 | 10:46:26 | 18 Dec 350P | 9.45 | $945 | -0.26, 29 | $380.93 (-2.30%) | down: -2.38% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 1.2 minutes old | 11:00:28 | 9.25 | operator_manual | -20.13 |
| 86 | 11:23:30 | 4 Dec 360P | 7.6 | $760 | -0.28, 15 | $381.40 (-2.18%) | down: -2.39% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 1.2 minutes old | 12:02:35 | 9.05 | operator_manual | +144.87 |
| 87 | 12:18:44 | 18 Dec 340P | 9.3 | $930 | -0.24, 29 | $373.94 (-4.09%) | down: -3.98% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 1.4 minutes old | 12:26:38 | 7.35 | stop | -195.13 |
| 88 | 13:02:44 | 18 Dec 335P | 7.1 | $710 | -0.19, 29 | $378.81 (-2.84%) | down: -3.00% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 1.5 minutes old | 15:41:08 | 7.5 | session_end | +39.87 |
| 89 | 14:40:07 | 18 Dec 300P | 2.68 | $268 | -0.08, 29 | $378.27 (-2.98%) | down: -3.23% from the 389.90 open clears long_term's own +/-0.15% threshold on a closed bar 1.8 minutes old | 15:41:14 | 2.91 | session_end | +22.88 |

Closed on this day: 7 lots, net -97.91 after fees.
long_term had a priced pick on 302 cycles; the risk rules allowed 15. Refusals by rule: R14 211, R15 211, R6 208, R9 76.
Shadow (what-if, before fees, independent one-hour windows): drive 6 windows, 4 wins, -9; desk plain 6 windows, 1 wins, -170; desk mirror 4 windows, 2 wins, -73; macd_rsi 4 signals (2 of 3 right after 30 min).

### Fri 20 Nov 2026

**Market.** TSLA closed the previous session at $374.41; opened $370.22 (gap -1.12%); high $373.88 at 10:00, low $344.33 at 15:35; close $345.82 (-6.59% from the open). Range 8.0% of the open; trend ratio 0.83 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $372.94, 11:00 $362.76, 12:00 $354.18, 13:00 $352.16, 14:00 $350.74, 15:00 $347.63, 15:59 $345.82.
Market: SPY gap -0.35%, open to close -3.31% (high 10:00, low 15:56); QQQ gap -0.97%, open to close -4.75% (high 10:00, low 15:56).

**long_term (paper) entry orders sent: 24** (16 cancelled, 8 filled).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 90 | 09:51:35 | 18 Dec 330P | 8.2 | $820 | -0.22, 28 | $370.23 (+0.00%) | down: -0.28% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.4 minutes old | 10:24:46 | 9.55 | target | +134.87 |
| 91 | 10:24:48 | 15 Jan 300P | 8.25 | $825 | -0.17, 56 | $361.52 (-2.35%) | down: -2.18% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.5 minutes old | 11:42:58 | 9.6 | target | +134.87 |
| 92 | 11:29:02 | 18 Dec 300P | 5.4 | $540 | -0.14, 28 | $358.21 (-3.24%) | down: -3.16% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.8 minutes old | 12:03:01 | 6.3 | target | +89.87 |
| 93 | 12:03:02 | 4 Dec 335P | 10.0 | $1000 | -0.32, 14 | $352.70 (-4.73%) | down: -4.47% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.9 minutes old | 13:47:16 | 10.6 | operator_manual | +59.86 |
| 94 | 13:57:21 | 18 Dec 300P | 6.7 | $670 | -0.17, 28 | $351.75 (-4.99%) | down: -4.80% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.1 minutes old | 14:35:29 | 7.7 | target | +99.87 |
| 95 | 14:03:13 | 18 Dec 310P | 8.8 | $880 | -0.22, 28 | $350.36 (-5.37%) | down: -5.25% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.1 minutes old | 14:41:24 | 9.3 | operator_manual | +49.87 |
| 97 | 14:40:27 | 18 Dec 290P | 6.05 | $605 | -0.15, 28 | $348.95 (-5.74%) | down: -5.77% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.2 minutes old | 15:40:37 | 6.75 | session_end | +69.87 |
| 96 | 14:46:28 | 18 Dec 305P | 8.6 | $860 | -0.21, 28 | $348.51 (-5.86%) | down: -5.66% from the 370.22 open clears long_term's own +/-0.15% threshold on a closed bar 1.2 minutes old | 15:36:31 | 9.9 | target | +129.86 |

Closed on this day: 8 lots, net +768.94 after fees.
long_term had a priced pick on 316 cycles; the risk rules allowed 25. Refusals by rule: R15 247, R14 220, R6 192, R21 75, R9 21.
Shadow (what-if, before fees, independent one-hour windows): drive 3 windows, 2 wins, +113; desk plain 6 windows, 0 wins, -162; desk mirror 4 windows, 4 wins, +547; macd_rsi 6 signals (0 of 5 right after 30 min).

### Mon 23 Nov 2026

**Market.** TSLA closed the previous session at $345.82; opened $374.84 (gap +8.39%); high $393.83 at 10:32, low $371.99 at 09:30; close $385.46 (+2.83% from the open). Range 5.8% of the open; trend ratio 0.49 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $388.36, 11:00 $390.57, 12:00 $389.68, 13:00 $388.04, 14:00 $386.23, 15:00 $387.39, 15:59 $385.46.
Market: SPY gap +4.95%, open to close -0.23% (high 10:32, low 09:41); QQQ gap +7.81%, open to close -0.76% (high 10:25, low 09:41).

**long_term (paper) entry orders sent: 4** (4 filled).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 98 | 09:38:08 | 18 Dec 420C | 9.85 | $985 | +0.31, 25 | $387.29 (+3.32%) | up: +2.97% from the 374.84 open clears long_term's own +/-0.15% threshold on a closed bar 1.9 minutes old | 09:52:11 | 7.7 | stop | -215.13 |
| 99 | 10:04:15 | 11 Dec 420C | 7.25 | $725 | +0.28, 18 | $388.86 (+3.74%) | up: +3.75% from the 374.84 open clears long_term's own +/-0.15% threshold on a closed bar 2.0 minutes old | 12:49:43 | 5.75 | stop | -150.13 |
| 100 | 10:11:10 | 11 Dec 415C | 8.6 | $860 | +0.32, 18 | $389.32 (+3.86%) | up: +3.47% from the 374.84 open clears long_term's own +/-0.15% threshold on a closed bar 2.0 minutes old | 13:36:45 | 6.85 | stop | -175.13 |
| 101 | 13:38:49 | 18 Dec 415C | 9.65 | $965 | +0.32, 25 | $386.86 (+3.21%) | up: +3.23% from the 374.84 open clears long_term's own +/-0.15% threshold on a closed bar 1.7 minutes old | 15:40:12 | 9.75 | session_end | +9.86 |

Closed on this day: 4 lots, net -530.53 after fees.
long_term had a priced pick on 230 cycles; the risk rules allowed 4. Refusals by rule: R15 207, R14 207, R21 89, R6 85, R9 46, R3 1.
Shadow (what-if, before fees, independent one-hour windows): drive 6 windows, 1 wins, -80; desk plain 3 windows, 1 wins, -35; desk mirror 4 windows, 1 wins, -33; macd_rsi 2 signals (0 of 2 right after 30 min).

### Tue 24 Nov 2026

**Market (to 13:39 ET; the session was still open when this was written).** TSLA closed the previous session at $385.46; opened $383.89 (gap -0.41%); high $390.09 at 09:36, low $375.50 at 11:41; last $383.50 (-0.10% from the open). Range 3.8% of the open; trend ratio 0.03 (1 = a straight line from open to close, 0 = back where it started).
TSLA at each hour: 10:00 $387.59, 11:00 $378.84, 12:00 $377.89, 13:00 $384.81, 13:39 $383.50.
Market: SPY gap -0.99%, open to last +0.53% (high 10:00, low 09:31); QQQ gap -1.69%, open to last -0.11% (high 10:00, low 11:15).

**long_term (paper) entry orders sent: 5** (5 filled).

| Lot | Bought (ET) | Contract | Paid | Cost | Delta, DTE | TSLA at the buy, from its open (bars) | Direction and why (as the order recorded it) | Sold (ET) | Sold at | Exit reason | Net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 102 | 09:34:58 | 18 Dec 415C | 10.0 | $1000 | +0.32, 24 | $387.68 (+0.99%) | up: +0.59% from the 383.89 open clears long_term's own +/-0.15% threshold on a closed bar 1.9 minutes old | 10:07:07 | 8.15 | stop | -185.13 |
| 103 | 10:14:10 | 18 Dec 350P | 8.95 | $895 | -0.24, 24 | $382.99 (-0.23%) | down: -0.17% from the 383.89 open clears long_term's own +/-0.15% threshold on a closed bar 2.0 minutes old | 10:28:10 | 10.45 | target | +149.86 |
| 105 | 10:28:15 | 18 Dec 325P | 5.6 | $560 | -0.16, 24 | $376.97 (-1.80%) | down: -1.60% from the 383.89 open clears long_term's own +/-0.15% threshold on a closed bar 2.1 minutes old | 12:40:36 | 4.75 | stop | -85.12 |
| 104 | 11:37:31 | 24 Dec 330P | 8.0 | $800 | -0.20, 30 | $376.24 (-1.99%) | down: -2.03% from the 383.89 open clears long_term's own +/-0.15% threshold on a closed bar 1.3 minutes old | 12:12:27 | 6.8 | stop | -120.13 |

| (open) | 12:45:29 | 18 Dec 415C | 9.45 | $945 | +0.31, 24 | - | up: +0.21% from the 383.89 open clears long_term's own +/-0.15% threshold on a closed bar 1.5 minutes old | still held at 13:47 | bid 8.25 at 13:46 (-12.7%); stop at 8.03 | - | open |
Closed on this day: 4 lots, net -240.52 after fees.
long_term had a priced pick on 186 cycles; the risk rules allowed 5. Refusals by rule: R15 158, R14 141, R6 111, R21 32, R22 2.
Shadow (what-if, before fees, independent one-hour windows): drive 3 windows, 1 wins, -49; desk plain 4 windows, 1 wins, -49; desk mirror 3 windows, 2 wins, -14; macd_rsi 5 signals (3 of 5 right after 30 min).

## 10A. Every shadow practice trade, day by day (11 to 24 Nov 2026)

Each line is one **independent window**: overlapping what-if rows of one strategy are counted once (the first row of each non-overlapping one-hour window is kept, the method of section 9). A what-if is modelled: bought at the row's limit, sold at the recorded bid about one hour later (or at 15:40), before fees, never a real order. Times are Eastern. Rows not yet graded are left out. The arms are graded one row per arm.

### Wed 11 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 5 windows, 2 wins, +75

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:52 | drive refused | 13 Nov 397.5C | 2.53 | 10:47 | 4.05 | +152 |
| 11:13 | drive refused | 13 Nov 407.5C | 1.28 | 12:23 | 1.05 | -23 |
| 12:36 | drive refused | 13 Nov 400C | 2.80 | 13:23 | 2.82 | +2 |
| 13:56 | drive refused | 13 Nov 407.5C | 1.24 | 14:56 | 0.81 | -43 |
| 14:56 | drive refused | 13 Nov 405C | 1.16 | 15:36 | 1.03 | -13 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 1

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 10:20 | put | 73.7 | +0.631 | 41.9 | blocked:the desk did not reach the proposer this cycle (L2) | -30 bp | +19 bp |

### Thu 12 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 4 windows, 1 wins, -57

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:33 | drive refused | 13 Nov 407.5C | 0.80 | 10:29 | 0.32 | -48 |
| 10:40 | drive refused | 13 Nov 397.5C | 1.67 | 11:39 | 1.96 | +29 |
| 12:44 | drive refused | 13 Nov 397.5C | 2.13 | 13:39 | 1.86 | -27 |
| 14:05 | drive refused | 13 Nov 400C | 1.00 | 14:59 | 0.89 | -11 |

### Fri 13 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 1 windows, 0 wins, -11

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 11:54 | drive refused | 16 Nov 370P | 0.76 | 12:43 | 0.65 | -11 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 1

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 10:10 | call | 28.8 | -1.449 | 35.0 | blocked:the desk did not reach the proposer this cycle (L2) | +20 bp | -2 bp |

### Mon 16 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 3 windows, 1 wins, +7

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 11:11 | drive refused | 20 Nov 347.5P | 1.21 | 11:58 | 1.13 | -8 |
| 13:57 | drive refused | 18 Nov 365P | 2.40 | 14:57 | 2.56 | +16 |
| 15:12 | drive refused | 18 Nov 357.5P | 1.51 | 15:39 | 1.50 | -1 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 1

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 10:10 | call | 27.3 | -1.095 | 31.4 | blocked:the desk did not reach the proposer this cycle (L2) | +61 bp | +93 bp |

### Tue 17 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 1 windows, 0 wins, -29

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 15:16 | drive refused | 18 Nov 367.5P | 1.83 | 15:32 | 1.54 | -29 |

### Wed 18 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 5 windows, 0 wins, -112

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:41 | drive refused | 20 Nov 355P | 1.65 | 10:42 | 1.33 | -32 |
| 10:44 | drive refused | 20 Nov 350P | 0.89 | 11:43 | 0.76 | -13 |
| 11:50 | drive refused | 20 Nov 352.5P | 0.92 | 12:51 | 0.62 | -30 |
| 12:57 | drive refused | 20 Nov 357.5P | 0.98 | 13:57 | 0.83 | -15 |
| 13:57 | drive refused | 20 Nov 410C | 0.73 | 14:57 | 0.51 | -22 |

**macd_rsi (shadow rows)**: 1 windows, 0 wins, -5

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 14:37 | macd_rsi | 27 Nov 420C | 1.31 | 15:37 | 1.26 | -5 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 1

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 14:30 | call | 43.1 | -0.410 | 18.7 | no-contract | +30 bp | +4 bp |

### Thu 19 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 6 windows, 4 wins, -9

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:32 | drive refused | 20 Nov 407.5C | 1.04 | 10:23 | 0.18 | -86 |
| 10:33 | drive refused | 20 Nov 370P | 2.00 | 11:33 | 1.50 | -50 |
| 11:33 | drive refused | 20 Nov 370P | 1.52 | 12:33 | 2.00 | +48 |
| 12:34 | drive refused | 20 Nov 370P | 2.02 | 13:34 | 2.20 | +18 |
| 13:34 | drive refused | 20 Nov 357.5P | 0.62 | 14:34 | 0.68 | +6 |
| 14:34 | drive refused | 20 Nov 362.5P | 1.20 | 15:34 | 1.75 | +55 |

**signal_desk plain**: 6 windows, 1 wins, -170

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:51 | mean_reversion | 20 Nov 402.5C | 1.07 | 10:46 | 0.32 | -75 |
| 10:53 | mean_reversion | 20 Nov 390C | 1.91 | 11:53 | 1.09 | -82 |
| 11:55 | mean_reversion | 20 Nov 392.5C | 0.93 | 12:55 | 1.15 | +22 |
| 13:24 | mean_reversion | 23 Nov 405C | 0.67 | 14:24 | 0.58 | -9 |
| 14:25 | mean_reversion | 23 Nov 400C | 1.05 | 15:25 | 0.90 | -15 |
| 15:27 | mean_reversion | 27 Nov 412.5C | 1.00 | 15:39 | 0.89 | -11 |

**signal_desk mirror (opposite bet)**: 4 windows, 2 wins, -73

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:40 | mean_reversion_inverted | 23 Nov 410C | 1.53 | 10:40 | 0.52 | -101 |
| 10:59 | mean_reversion_inverted | 20 Nov 360P | 0.73 | 11:59 | 1.09 | +36 |
| 13:57 | mean_reversion_inverted | 20 Nov 357.5P | 0.76 | 14:57 | 0.82 | +6 |
| 15:29 | mean_reversion_inverted | 23 Nov 350P | 1.58 | 15:39 | 1.44 | -14 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 4

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 10:40 | call | 31.6 | -0.783 | 29.9 | no-contract | +4 bp | +32 bp |
| 12:10 | call | 29.9 | -0.580 | 38.1 | no-contract | +90 bp | +56 bp |
| 15:15 | call | 43.8 | -0.106 | 17.3 | no-contract | -2 bp | - |
| 15:35 | call | 42.0 | -0.072 | 16.0 | blocked:the desk did not reach the proposer this cycle (L3) | - | - |

### Fri 20 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 3 windows, 2 wins, +113

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:56 | drive refused | 23 Nov 395C | 0.65 | 10:56 | 0.22 | -43 |
| 11:15 | drive refused | 23 Nov 335P | 0.87 | 12:15 | 2.20 | +133 |
| 14:24 | drive refused | 27 Nov 300P | 1.50 | 15:24 | 1.73 | +23 |

**signal_desk plain**: 6 windows, 0 wins, -162

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:39 | mean_reversion | 23 Nov 392.5C | 0.67 | 10:39 | 0.37 | -30 |
| 10:44 | mean_reversion | 23 Nov 387.5C | 0.62 | 11:44 | 0.20 | -42 |
| 11:45 | mean_reversion | 23 Nov 375C | 1.01 | 12:45 | 0.66 | -35 |
| 12:46 | mean_reversion | 23 Nov 370C | 1.21 | 13:47 | 1.01 | -20 |
| 13:57 | mean_reversion | 23 Nov 375C | 0.66 | 14:57 | 0.46 | -20 |
| 14:57 | mean_reversion | 27 Nov 385C | 1.11 | 15:40 | 0.96 | -15 |

**signal_desk mirror (opposite bet)**: 4 windows, 4 wins, +547

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:59 | macd_cross_inverted | 23 Nov 345P | 0.82 | 10:59 | 1.87 | +105 |
| 11:39 | mean_reversion_inverted | 23 Nov 342.5P | 2.80 | 12:39 | 3.90 | +110 |
| 13:56 | mean_reversion_inverted | 23 Nov 340P | 2.83 | 14:56 | 4.00 | +117 |
| 14:57 | mean_reversion_inverted | 23 Nov 347.5P | 6.55 | 15:40 | 8.70 | +215 |

**macd_rsi (shadow rows)**: 1 windows, 0 wins, -15

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 12:12 | macd_rsi | 27 Nov 390C | 0.98 | 13:12 | 0.83 | -15 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 6

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 09:40 | call | 39.7 | -0.184 | 20.1 | no-contract | -21 bp | -148 bp |
| 10:30 | call | 35.6 | -0.736 | 25.9 | no-contract | -59 bp | -218 bp |
| 11:05 | call | 33.4 | -0.308 | 32.9 | no-contract | -166 bp | -224 bp |
| 11:45 | call | 23.2 | -0.587 | 44.4 | no-contract | -80 bp | -88 bp |
| 12:05 | call | 29.3 | -0.386 | 51.2 | no-contract | -54 bp | -49 bp |
| 15:35 | call | 35.9 | -0.031 | 39.3 | blocked:the desk did not reach the proposer this cycle (L3) | - | - |

### Mon 23 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 6 windows, 1 wins, -80

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:55 | drive refused | 27 Nov 400C | 5.00 | 11:05 | 4.90 | -10 |
| 11:07 | drive refused | 25 Nov 415C | 0.95 | 12:07 | 0.79 | -16 |
| 12:07 | drive refused | 25 Nov 415C | 0.81 | 13:07 | 0.47 | -34 |
| 13:08 | drive refused | 25 Nov 410C | 0.90 | 14:08 | 0.75 | -15 |
| 14:09 | drive refused | 27 Nov 412.5C | 1.10 | 15:09 | 0.89 | -21 |
| 15:09 | drive refused | 25 Nov 410C | 0.65 | 15:39 | 0.81 | +16 |

**signal_desk plain**: 3 windows, 1 wins, -35

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 10:21 | momentum | 27 Nov 420C | 1.16 | 11:21 | 1.00 | -16 |
| 11:38 | mean_reversion | 27 Nov 350P | 1.25 | 12:38 | 1.03 | -22 |
| 14:40 | mean_reversion | 27 Nov 415C | 0.80 | 15:39 | 0.83 | +3 |

**signal_desk mirror (opposite bet)**: 4 windows, 1 wins, -33

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 10:24 | conviction_inverted | 27 Nov 355P | 1.14 | 11:24 | 1.20 | +6 |
| 12:47 | mean_reversion_inverted | 27 Nov 350P | 1.25 | 13:47 | 0.95 | -30 |
| 14:16 | macd_cross_inverted | 27 Nov 360P | 1.48 | 15:16 | 1.48 | +0 |
| 15:20 | macd_cross_inverted | 27 Nov 352.5P | 0.99 | 15:39 | 0.90 | -9 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 2

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 09:55 | put | 68.3 | +1.480 | 39.6 | no-contract | -124 bp | -80 bp |
| 10:05 | put | 67.2 | +1.340 | 40.9 | no-contract | -135 bp | -87 bp |

### Tue 24 Nov 2026 (shadow)

**opening_drive (what-if while refused)**: 4 windows, 1 wins, -104

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:32 | drive refused | 25 Nov 360P | 0.95 | 10:33 | 0.87 | -8 |
| 10:33 | drive refused | 25 Nov 360P | 0.90 | 11:33 | 1.17 | +27 |
| 11:33 | drive refused | 25 Nov 360P | 1.20 | 12:33 | 0.52 | -68 |
| 12:45 | drive refused | 25 Nov 392.5C | 2.26 | 13:45 | 1.71 | -55 |

**signal_desk plain**: 4 windows, 1 wins, -49

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:34 | mean_reversion | 27 Nov 410C | 1.28 | 10:40 | 0.40 | -88 |
| 10:35 | mean_reversion | 25 Nov 390C | 2.14 | 11:35 | 1.29 | -85 |
| 11:35 | mean_reversion | 25 Nov 390C | 1.32 | 12:35 | 2.71 | +139 |
| 12:35 | mean_reversion | 25 Nov 370P | 1.45 | 13:35 | 1.30 | -15 |

**signal_desk mirror (opposite bet)**: 4 windows, 2 wins, -61

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:34 | mean_reversion_inverted | 27 Nov 360P | 1.33 | 10:35 | 1.76 | +43 |
| 10:44 | mean_reversion_inverted | 25 Nov 360P | 1.01 | 11:44 | 1.19 | +18 |
| 11:44 | mean_reversion_inverted | 25 Nov 360P | 1.22 | 12:44 | 0.47 | -75 |
| 12:44 | mean_reversion_inverted | 25 Nov 395C | 1.59 | 13:44 | 1.12 | -47 |

**drive arms N0/L1/L2**: 6 windows, 3 wins, -747

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 09:32 | arm N0 | 25 Nov 380P | 5.25 | 10:33 | 5.55 | +30 |
| 09:32 | arm L1 | 30 Nov 350P | 1.72 | 10:33 | 1.75 | +3 |
| 09:32 | arm L2 | 4 Dec 355P | 5.30 | 10:33 | 5.60 | +30 |
| 09:34 | arm N0 | 25 Nov 390C | 5.40 | 10:35 | 2.11 | -329 |
| 09:34 | arm L1 | 30 Nov 397.5C | 5.70 | 10:35 | 2.99 | -271 |
| 09:34 | arm L2 | 4 Dec 410C | 5.65 | 10:35 | 3.55 | -210 |

**macd_rsi (shadow rows)**: 1 windows, 0 wins, -64

| Bought | Signal | Contract | Entry | Sold (graded) | Exit bid | Result |
|---|---|---|---|---|---|---|
| 10:53 | macd_rsi | 11 Dec 430C | 2.99 | 11:53 | 2.35 | -64 |

**macd_rsi signal bars** (graded on the stock, in the signal's favour): 5

| Bar (5 min) | Side | RSI | Histogram | ADX | Furthest outcome | Stock +30 min | +60 min |
|---|---|---|---|---|---|---|---|
| 10:30 | call | 40.4 | -0.810 | 20.0 | no-contract | -38 bp | -75 bp |
| 10:45 | call | 37.0 | -0.621 | 23.1 | proposed | -53 bp | -20 bp |
| 11:20 | call | 37.6 | -0.226 | 28.9 | proposed | +1 bp | +118 bp |
| 11:40 | call | 41.8 | -0.016 | 31.3 | no-contract | +102 bp | +183 bp |
| 12:40 | put | 65.6 | +0.935 | 26.6 | no-contract | +13 bp | +45 bp |

## 11. Day by day: what went live, the gaps found, and what was done (11 to 24 Nov 2026)

**How to read this section.**
- All times are Eastern. A day with no session says so.
- "Live" means the restart that loaded the code or the settings row. I took the time from the boot line in `logs/tbot.err.log` (the "replayed N fills from the ledger" line, written 25 to 45 s after the restart). A commit time is not a go-live time. Where I joined a commit to a restart only by its time, I write "inferred".
- The launchd job restarts the bot at 06:00 every day onto whatever is on disk. Those boots load nothing new unless I say so.
- Source tags: `BS:n` is `docs/BUILD-STATUS.md` line n. `log:n` is `logs/tbot.err.log` line n. `CL` is `CLAUDE.md`. `RD` is `docs/rules-daily/`. `WFW` is `docs/research/why-friday-worked-2026-11-24.md`.
- Effect classes: **buys** = changes what is bought. **sells** = changes when/how a lot is sold. **price** = changes the order price/fill. **data** = changes data. **record** = record/report only. **shadow** = shadow only.
- A "gap" is called "open" only when I found no build in the sources. I did not read every commit.

---

### Wed 11 Nov 2026 (session)

**Session (`long_term`).** One lot sold: 27 Nov 390 call, target sale at +37.0% (bid $12.40 against $9.05 paid) at 09:30:39 (log:1498891). Net +$394.86 (CL LONG-TERM-SAME-DAY; WFW section 3). It was bought on 10 Nov at 10:23 (log:1459872; inferred link). No new entry (fills 151 to 152; log:1492768, log:1513528). Chain usable only 2% to 21% of minutes on 10 to 17 Nov (RD/2026-11-20.md section 1a).

**Went live (all after the close).**

| Time (log) | Change | Class | Commit | What it changed |
|---|---|---|---|---|
| 19:35:07 (log:1513528) | DRIVE-EARN-BACK readiness snapshot and `long_term` trend/reversal shadow table | shadow | c5825ba5 | Writes evidence only. Real trading resumes only by a hand-set key `opening_drive_earn_back_override`. |
| 21:08:01 (log:1515381) | `long_term_prediction` and `long_term_decision_features` tables, read-only ledger views (segregation E) | record | fabd5453 | `long_term` gets its own prediction tables. |
| 21:10:45 (log:1515510) | One Switches table per strategy (segregation D) | record | 581f1421 | Display only. |
| 22:31:57 (log:1517175) | Shared contract selection moved out of `opening_drive` (segregation C) | record | 8f6d5969 | Refactor. The tracker says `/api/refusals` and `/api/strategies` were identical before and after. |
| 23:07:10 (log:1517946) | `long_term` reads its own direction: move from the 09:30 bar to the newest closed bar, at least 0.15%, 09:31 to 15:30 | **buys** | 5f2a0dfb | It borrowed the opening drive's reading before. The commit says 0 disagreements on 3,935 recorded cycle clocks (12 sessions): a decoupling, not a better signal. |

**Gaps found.** No day-review file exists for 11 Nov. The segregation plan names "the one real violation": `long_term` read the opening drive's reading, so a drive change could move what paper bought. Fixed the same night (5f2a0dfb).

**Operator decisions.**
- Words behind DRIVE-EARN-BACK (dated 10 Nov in CL): "What I did or what I declared.md files for the question number one, and just make this happen" (10 Nov 09:12:24, CL).
- Quoted in `docs/SEGREGATION-PLAN-2026-11-11.md` (undated in the file): "told everything to be separate except the common things" and "I want the paper trading to be in a separate folder, everything separately, and shadow to be everything separately."
- Branch split at 23:32 to 23:35: paraphrased in `docs/SEGREGATION-TRACKER-2026-11-11.md` (row of 11 Nov 23:32-23:35). `base_tsla` pinned at 5f2a0dfb; folder moves F/G/H on a separate branch.

---

### Thu 12 Nov 2026 (session)

**Session.** Three lots bought at 10:43:53, 11:03:57 and 12:44:27 (log:1531964, log:1532625, log:1536068). All sold on `long_term_target` from 15:41 (+51.4%, +60.2%/+58.4%, +48.0%; log:1542436 to log:1543045). Two first sale offers "did not fill; cancelled" and a retry filled. Net +$884.60 (WFW section 3; the cash change 2,265.20 to 3,149.80, log:1529453 and log:1552930, agrees).

**Went live.**

| Time | Change | Class | Commit | What it changed |
|---|---|---|---|---|
| 06:00:44 | daily boot | – | 5f2a0dfb | Nothing new. `base_tsla` was pinned. |
| 09:04:29 (log:1529453; tracker says 09:05) | Segregation F, G, H merged: `long_term`'s six files and about 57 shadow files moved; API routes namespaced by bucket, old paths kept | record | 72ed09af (e45f8dc1, 99f8d463) | No decision change. 337 files, fast-forward from 5f2a0dfb. |

**Gaps found.** The post-close validation pass (tracker row of 12 Nov 16:00-17:20) found no defect: 17,069 passed, 1 failed (a known caplog flake); 35 old ruff issues, none from this merge; trades reconciled. No day-review file.

**Operator decisions.** Merge before the open instead of after the close: paraphrased in the tracker row of 12 Nov 09:05 ("on the operator's explicit revised instruction"). No exact words found in the files I read.

---

### Fri 13 Nov 2026 (session)

**Session.** No `long_term` order (fills stay at 158; log:1552930 to log:1590876).

**Went live (boots from the log; commit link inferred by commit time).**

| Time | Change | Class | Commit |
|---|---|---|---|
| 00:12:30 (log:1552930) | `strategy_space` removed (package, routes, 7 keys; 2 Strategy Lab books) | shadow | ac1b49af (committed 00:14:01) |
| 05:58:43 (log:1559855) | Richer per-decision data capture for the 4 strategies (schema v16 to v19); Strategies page de-duplicated | record | b9ccebbb, 0b2bcbbe |
| 07:44:54 (log:1562059) | New per-decision data shown on the dashboard | record | d8180b4c |
| 08:34:52 (log:1563114) | Per-strategy rulebooks and GEX/Greeks summary for the model sidecar | record | 6ecea312 |

**Gaps found.** None filed. The LLM Console plan starts on this day.

**Operator decisions.**
- The 13 Nov about 19:3x authorisation to amend CLAUDE.md section 7 for the dashboard buttons: paraphrased in `docs/LLM-CONSOLE-PLAN-2026-11-13.md`.
- Quoted in the same plan (no date in the file): "I want to have a physical button in UI to sell".
- Removal of `strategy_space`: paraphrased in CL ("the operator removed `strategy_space` entirely").

---

### Sat 14 Nov 2026 (no session)

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 16:03:02 and 16:04:44 (log:1602883, log:1602963) | Restart while flat (158 fills, cash $3,149.80, 0 open) loading the LLM Console features, including the dashboard Sell, Apply and Reject controls | record; the dashboard Sell queues an operator sale: **sells** (operator only) | Committed later as 43724ed6 (15 Nov 13:35) |

Source: `docs/LLM-CONSOLE-PLAN-2026-11-13.md` ("Restarted both live processes ... replayed 158 fills ... cash $3149.80"). The reason for the second boot at 16:04:44 is not verified.

**Gaps found.** None filed. **Decisions.** None found.

---

### Sun 15 Nov 2026 (no session)

**Went live.** Nothing. Only the 06:00:40 boot (log:1619547). Commit 43724ed6 (13:35) and the Monday checklist (19:07 to 19:41) were written; no restart followed until 16 Nov 02:49. **Gaps.** None. **Decisions.** None found. "On-demand council trigger" is described in CL RUN-NOW-TRIGGER (15 Nov) as the operator's instruction, paraphrased.

---

### Mon 16 Nov 2026 (session)

**Session.** Two puts bought: 4 Dec 360 put 13:57 and 4 Dec 350 put 14:58 (`docs/MONDAY-VALIDATION-CHECKLIST-2026-11-16.md`; log:1659795, log:1661739). Both held overnight. `webull_chain` was below its 90% hot-coverage floor from 09:30:40 (39 of 388 minutes usable, 10%; plan of 17 Nov section 2.2). One "VENUE HALTED" cycle at 14:39:47.

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 02:49:28 (log:1644469) | On-demand "Run Council Now" trigger; full-context council prompt; proposal history (schema v20/v21) | record | af530e9b (inferred) |
| 10:55:37 (log:1655010), in session, book flat | Per-strategy "Run Council Now" buttons (schema v22) | record | a90263d6 |

**Gaps found (Monday checklist, 19 items).**
- Live issue outside the 19 items: `webull_chain` below the floor from the open.
- Item 11 (Jev advisory and VRP arm): broken, unwired.
- Item 6: the daily LLM review failed loudly, as designed.
- Item 14: no boot line names the credential source.
- Item 18: nine old panels read NOT VISIBLE.
- Item 19: the three write buttons had no CLAUDE.md entry.

**What was done.**

| Gap | Action |
|---|---|
| Chain below floor | R4, live 18 Nov 02:03:37. |
| Item 19 | Entry "Apply, Reject and Sell, documented at last" written 17 Nov (CL section 7). |
| Item 6 | See 17 Nov; first success 19 Nov 16:15 to 16:18. |
| Item 11 | Parked: "the Jev items are parked" (`docs/PLAN-2026-11-18-EVENING-BUILD.md` row 00). |
| Items 14, 18 | No fix found. Not verified. |

**Operator decisions.**
- Between 09:16 and 09:2x (BS authorisation row, Mon 16 Nov): "So if you think that the existing trading system will not affect, then just complete this. And whenever you get time, just do a safe restart so that nothing get lost." Follow-up: "What you can do is you can keep on building. In the back, you can keep on building, and once everything is done and verified, then you can do a safe merge for today."
- Quoted in CL (RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov, no time): "for each trade I need to have one thing... a button to run it".

---

### Tue 17 Nov 2026 (session)

**Session.** No entry. Both puts held. The in-session record: 8 of 387 minutes usable (2%; plan of 17 Nov section 2.2). The two lots "could neither stop out nor take profit for 69 cycles in a row, 09:30 to 10:38 ET" (CL HELD-WATCH-ACT). Log lines "exit: ... unpriceable: no mark available" at 15:55 to 15:59 (log:1705088).

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 15:54:32 (log:1704970) | Restart in session with the two puts open, same code, to load the Premium-plan login (words "RESTART AND TRY"; kickstart 15:53:24, BS) | – | none |
| 16:14:24 (log:1705680) | G9 (rule-loop report route, panel, red failure banner) and G11 (RUN-NOW-DAY-FIX: a mid-day click no longer uses up the after-close pass) | record | fe16e3e4, be695ea5 |

Merges to `base_tsla` during the day (rule-replay fixes, 07:03 to 11:22) loaded nothing: the bot loads files only at a restart.

**Gaps found** (plan of 17 Nov, section 2.2).

| Gap | Evidence | What was done |
|---|---|---|
| Webull stalls 3 s on 13.6% of chain requests since 10 Nov | 409 timeouts that day | R4 (6 in flight, 2 retries, cap 240), live 18 Nov 02:03:37 |
| 8 usable minutes of 387 | cycle lines | same fix |
| Stop and target cannot act without a fresh chain | 649 "stale book" refusals | HELD-WATCH-ACT (L2), live 19 Nov 06:18:23 |
| Old price shown as fresh (up to 82 min) | page | G13, live 18 Nov 02:03:37 (batch B) |
| Mid-day council click used up the close pass | 16 Nov 10:57 | G11, live 17 Nov 16:14 |
| Daily LLM review failed every day since 9 Nov | `NoUsableDailyReviewPanel` | L3 paid fallback, live 19 Nov 06:18; first success 19 Nov 16:15 to 16:18 |
| `long_term` cannot buy more: $1,745 of $2,000 in two puts | – | "Not a bug" (plan) |
| Staging fails 2 guard tests | – | Repaired in the join |

**Operator decisions** (BS authorisation table):
- About 01:20: "even if the market closes, keep market open, keep on running, keep on building until everything is completed. Whenever you got some time, just safely merge all these changes".
- 09:11 (recorded 09:13): "This script writing is done. Complete all the remaining things and do safely merge during during working as well. If you're confident that it works good, then keep on merging into main branch and restart it."
- 14:27: "yes" to the R4 proposal. 15:41: "I'll get you the premium with that. Maybe you can hit multiple times and get most of the things right." 15:53: "RESTART AND TRY". 17:04: "1. yes".
- 22:16: "whever ur confident start building in parallel like yesterday". 22:49: "Q1 yes". 22:51: "yes to all". 22:58: "try getting this done by mng".

---

### Wed 18 Nov 2026 (session)

**Session.** At 09:31:14 and 09:31:16 both puts sold on `long_term_stop` at -31.8% and -36.4% of the price paid (log:1736608, log:1736611). Net -$290.13 and -$250.13, total -$540.26 (BS:534). The stop could act for the first time since 16 Nov because the book was fresh (7 s old). R7 then refused all 281 `long_term` proposals (`docs/research/eod/2026-11-18-by-hand.md`). Chain 356 of 380 minutes usable (94%).

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 02:03:37 (log:1725166; kickstart 02:02:53, BS:534) | **R4**: 6 option requests in flight, up to 2 retries, cap 240 a minute | **data** | 01e42846 (J) |
| same | Batch B: rule-loop nightly runner and gates (G8, G10, G12), mark dating on the page (G13), Apply gate and `rule_loop_enabled` | record (the Apply gate only adds a refusal) | 01e42846 |
| 14:23:36 (log:1746614; kickstart 14:22:42, BS:542) | Nine shadow settings rows (written 14:19): `macd_rsi_rsi_low` 30 to 45, `_rsi_high` 70 to 55, `_adx_flat` 20 to 5, `_last_signal_min` 330 to 385, `_cooloff_min` 15 to 0, `_max_fires_per_day` 10 to 15, desk RSI low 30 to 45 and high 70 to 55, desk `macd_cross_floor` 0.20 to 0.0 | shadow | settings rows |

The held read is NOT in the 02:03 boot: its boot line first appears at 19 Nov 06:18:23 (log:1757588). Two documents disagree with the log (see "Source conflicts").

**Gaps found** (first review, done by hand, 16:09; `docs/research/eod/2026-11-18-by-hand.md` section 4).

| ID | Gap | What was done |
|---|---|---|
| H1 | The signal desk never reaches a contract (0 of 164 readings at the 0.33 bar) | Item 19, desk shadow bar 0.08; live 19 Nov 06:18:23 (0514e49d) |
| H2 | Drive what-if cap of 100 rows a day | Row set to 400 at the 19 Nov restart |
| H3 | R7 refused 281 `long_term` proposals | Items 4 and 5, live 19 Nov 06:18:23 (see below) |
| H4 | Keep MACD/RSI at 45/55 | Kept |
| H5 | Re-check a MACD/RSI "no contract" signal next cycle | Not verified |
| H6 | A reversal entry rule | Not registered (causal test negative) |
| H7 | MACD/RSI contracts fail the cost gate | Not proposed; needs his word |

Also found: two paper puts held overnight and lost -$540.26 at the open. That is the case for the same-day sale.

**Operator decisions** (BS authorisation table and CL).
- 10:32 (CL LONG-TERM-SAME-DAY): "In the long term, what I have identified is, if you're doing overnight trading, if you're not selling by the end of the day, next day morning it is not able to predict where the market is going. So what you can do is, you can ignore, write a rule where it has to be sold in that day. That's the one of the rule. And can do a research where what we can enhance in a long term trade. What rules we can write for better efficient trading. And you can say to start trading again."
- 10:32 (CL PAPER-LOSS-HALTS-OFF): "And other thing is that paper trading is just for trading, right? It shouldn't stop. When we can remove that particular rule saying that two consecutive days something, right? Losing or some money,"
- 10:47: "This looks good. Did you plan anything for the learning? The above ones can add to a plan and do a research on this. How do we automatically make it learn so that it gets the best parameters out of it, and so that in your production it doesn't make any issue?"
- 11:01: "So you can start building during the trading hours. Not an issue."
- 12:00: "I've told you in paper trading we don't need to write all these rules, but maybe for the real money we can have these rules. For learning, I think it should be good, right? think if the paper money fails, why is shadow learning stopped? Because it is anyway not reading anything. Why did it stop?"
- 14:17, 14:18:06 and 14:18:18: "Posting a new fix that thing so that at least it can trade today. ..." / "and just try making the rules more lenient so that it trades will know which is good and which is bad, right? ..." / "No, just don't touch the paper trading long term. But in the long term, in the shadow, you can touch it and make changes."
- 20:56 (CL SHADOW-DAILY-TUNING): "i have asked you to remove 30 trade limit right it have to do it daily with what it got".
- 22:50: "can you push the long term changes for paper aswell?" Read as yes to items 4 and 5 (the bot's reading).
- 23:36: "trvalling with me for sfo".
- 23:50: "tmws validation includes browser testing aswell rigjt".

---

### Thu 19 Nov 2026 (session)

**Session.** Seven lots, 4 wins, net -$97.91 after fees (RD/2026-11-19.md). TSLA fell 3.97%.
- Stops: 09:54:13 (410 call, -24.2%) and 12:26:39 (340 put, -21.0%).
- Manual Sells: 10:30:25, 11:00:29, 12:02:36. The 12:02 one was priced off a book quoted 119 s earlier (log:1764519, log:1766051, log:1769116).
- Same-day sales at 15:41:09 (+7.7%) and 15:41:17 (+9.7%) (log:1780515, log:1780518).
- 7 of 15 entry orders filled; 24 of 34 warm-band orders on 19 and 20 Nov were cancelled (RD/2026-11-20.md section 2).
- Chain 88% of minutes usable.

**Went live.**
- The bot was down from 01:15:17 to 05:15:20. The laptop was in flight; the log shows "stop requested" then "Postgres mirror connected" (log:1756100 to log:1756107).
- Boots at 05:15:50 and 06:00:31 ran the old code (fcef0c2c).
- At **06:18:23** (log:1757566) `base_tsla` `ll/m` 0514e49d went live (BS:526 "go live before open"; fast-forward 06:16):

| Change | Class | Source |
|---|---|---|
| Item 4: `long_term` sells every lot the same day (last rung `long_term_session_end` inside the flatten window, normally 15:40; no new entry in the last 10 minutes) | **sells**, also **buys** (entry cut-off) | log:1757579 |
| Item 5: paper loss halts off; R7 off for real-tier `long_term` buys | **buys** | log:1757581 |
| L2 (HELD-WATCH-ACT): one batched read of a held contract before the exit stage when the chain quote is older than 30 s | **sells** | log:1757588 |
| Item 9b: warm band reads `long_term`'s window first (3 of 6 batches) | **data** | CL |
| Item 13: no more requests after a 429 | **data** | CL |
| Item 19: desk shadow bar 0.08 | shadow | – |
| Items 17, 18: all-trades dashboard view and end-of-day review script | record | – |
| L3: daily LLM review paid fallback and the council breaker fix | record | – |
| Seed arms and report script (items 8 and 10) | record | – |
| Rows set: drive what-if cap 400; desk floor 0.20 (reset after the 18 Nov 0.0 mistake) | shadow | – |
| Eight approved shadow rules registered (trials 86 to 94) | shadow | – |

Source for the table: `docs/PLAN-2026-11-18-EVENING-BUILD.md` section 00 and rows A, B, C, K. Rollback `ll/m-rollback-tonight` (ad8618b8). Item 19's independent verifier was cut short (plan row 00).

**Gaps found** (RD/2026-11-19.md section 2, written 20 Nov 14:16). The gap audit of 19 Nov (`docs/research/gap-audit-2026-11-19.md`) weighed 96 findings: 83 kept, 10 dropped, 3 contested. What was done for the 14 review gaps:

| ID | Gap | What was done |
|---|---|---|
| G1 | One lot at a time (float; R14/R15, R21) | Not changed. Cap 500 with capital 1,000 (LF-1) is held by him: "Just hold on to 20th. Don't approve it yet." (21 Nov 18:28:57) |
| G2 | Take-profit dial also sets the R6 entry line (15% / 4 = 3.75%) | L-C7 boot line and Switches row, live 21 Nov 15:36:46 (d960fc80, befb56fd, 6b30b8e4). Row 46 (tie R6 to the target) held by him |
| G3 | Warm-band entry orders cancelled | Row 16: fresh read before the buy and one re-send, live 22 Nov 09:12:02 (e8620a6e). 23 Nov: 4 of 4 filled (day review); 24 Nov to 13:21: 5 of 5 (WFW) |
| G4 | Entry at minute 3 into a reversal | No build found (`long_term@skip15`, row 25, "after Q6"). Open |
| G5 | Stops sold past -20% | No fix. 23 Nov stops sold at -21.8%, -20.7%, -20.3% |
| G6 | Manual Sells cut winners | L-C6 log of the rule's verdict beside a manual Sell, live 21 Nov (b591423a). Row 49 held by him |
| G7 | Exits blind while the breaker is open | Row 19, live 22 Nov 09:12:02 (7997051a); never-stop held reads, live 23 Nov 06:37:51 (147fc276) |
| G8 | Direction flips; nothing stops an opposite lot | R22 one-side rule, live 22 Nov 09:12:02 (58e98316) |
| G9 | Same-day sale offered under the bid | By design; no change |
| G10 | Picker returns one contract | Gate-first record only, live 22 Nov 09:12:02. Live gate-first picker not built |
| G11 | Drive's what-if record silent | Funnel line S-C2, live 21 Nov; drive arms while refused (F8), live 24 Nov 07:03 |
| G12 | MACD/RSI signals rarely reach a contract | S-C8 (count once), live 22 Nov 02:25:25. S-C1 (min DTE) needs his word. F9 not built (brief "confident: no") |
| G13 | Three desk signals silent | S-C7 silence record, live 22 Nov 02:25:25; desk reading fates, live 24 Nov 07:03 |
| G14 | Stage text cut at 400 characters | Limit raised to 1,000 (S-C3), live 21 Nov 15:36:46 |

**Operator decisions** (CL; time in the quote header).
- 01:09 (BS:526): "go live before open".
- 10:07:09: "see shadow i see this error on dahborad plan to what is issue". 10:42:47: "i foiund some gaps fix all those and add to plan".
- 11:07:28: "Can you do spy and qqq from this? I don't want that to trade for spy and qqq, right? Add to a plan, remove it. Research and add to a plan."
- 11:41:46: "So running spy and QQ causing the rate limits. Can you check on that?"
- 12:01:30: "and I observed that cell is taking around 1 minute to sell. That will change a lot of priority. It has to be instant. How can we do that? Can you add that to the plan as well? What all you think, just add the plan. So that once the market closes, then we can start working on it."
- 13:19:09 and 13:23:15: the questions on quiet prices and "really a data issue". 14:06:50: "So you're saying that if we fix that, we'll be getting the data all day without any issues." 14:09:52: "Can you add this to the plan, that need to be go today evening, post market close? And do enough research on this, how do we fix this?"
- 21:27 "safe stop" (named in BS:519).
- 10:23:12 "i dont see sell button in ui" (CL N16 entry; the file does not state its date: not verified).

---

### Fri 20 Nov 2026 (session)

**Session.** Eight lots, 8 wins, net +$768.94 after fees; 5 independent windows, +$559.33 (RD/2026-11-20.md). Five targets, 2 operator Sells, 1 same-day sale (15:40:40), 0 stops. TSLA fell 6.59% (trend ratio 0.83); every lot was a put. 8 of 24 entry orders filled. One lot came to $0.24 above its -20% stop line, then won. Chain 94% of minutes usable; 1 of 19 held reads sent (18 skipped, breaker open). Code in force was the 19 Nov build.

**Went live at 21:33:09** (kickstart; log:1825554 at 21:33:38; BS:524; base_tsla `32c4ed56`, join head 316fca0a). No change reached the bot during the session.

| Change | Class | Commit | What it changed |
|---|---|---|---|
| N16 slice 1: Sell fast lane. A Sell click is seen within about 1 s; an exit-only pass reads the contract once and sells off a read at most 30 s old | **sells** (operator Sell only) | babff186, 443b340c | Prod pinned off. `manual_close_fast_lane` is the one-row rollback. |
| N5: warm split 3/3 to 4/2; N23 P3: warm window leaves out contracts costing over the cap | **data** | fffcdf0f, 4beae2fe | Order of requests only. |
| N22(a): `fetched_at` and `carried` on every quote and book row | record | fffcdf0f | |
| N2, N3a: `cycle_late:` line; record-only steps get a time budget | record | 443b340c | |
| N13, N3b: SPY and QQQ removed from the MACD/RSI watcher; 15 s wall on its bars request | shadow | 40cdc1a3 | |
| N1, N6, N7: page texts | record | 9c913234 | |
| N4 (a hard wall on the chain read) was built, verified twice and **cut** at 13:51 (F-N4) | – | – | The dispatcher still waits with no time limit. |

**Gaps found** (RD/2026-11-20.md section 2).
- G1 to G14 came back (see 19 Nov table).
- New: G15 to G20.
- A gap hunt that evening (22:01, `docs/research/gap-hunt-2026-11-20/README.md`): 63 gaps reported; 25 confirmed as reported, 31 confirmed at lower severity, 6 already known, 1 fixed that night (OPS-2, a tool outside the repo), 0 refuted, 0 touch an order.

| ID | Gap | What was done |
|---|---|---|
| G15 / RD20-1 | Paper lots called "independent" when they overlap (8 against 5) | Windows rule on the page and in the review, live 21 Nov 15:36:46 (5e08e820) |
| G16 / RD20-2 | 3 of 15 lots had no cost split (entry quote 133 to 182 s old) | Report added (292d433e). Real cause found 23 Nov: the Mac clock ran 7.9 s fast. Fix live 24 Nov 07:03 (277393d2) |
| G17 / RD20-3 | No per-lot excursion table | Added to the review, 21 Nov (a2f3646e) |
| G18 / RD20-4 | Entry order carried no quote age or stamp | `meta.long_term` gained `quote_age_s`, `quote_stamp`, `carried`, `book_tier`, 21 Nov (4052e5da, 22aee480) |
| G19 / RD20-5 | Postgres mirror failed 1,236 lines unrecorded | Failure windows in the review (9a608a41); dead-link fix OPS-1/RULES-9, live 21 Nov (bebc357b) |
| G20 | The tuning line named a step that changes nothing (`macd_rsi_rsi_low` 45 to 44.3) | Plan row 22 waited for his word. A "reach of at least one" rule came with DR-LEARN, live 23 Nov 06:37:51 |

Where the 63 hunt gaps went (from the CL entries; I did not check every row):
- Wave 1: RULES-1, DATA-9, LINT-1, PG-P11, OPS-1, DATA-6, LEARN-1, 3, 4, 5, 7, 9, RULES-3, 5, 6, 7, 8, 11, 12, DATA-1, UIS-1 to 14 (the page).
- Wave 2: DATA-2, DATA-3, DATA-8, PAPER-1, PAPER-3, PAPER-5, LEARN-2 text.
- Wave 3: LEARN-6 (drive lock), DATA-4.
- Waiting for him: PAPER-2 (a stop resting at Webull), DATA-5, OPS-3 to 5, OPS-8, RULES-10.

**Operator decisions** (BS:519 and following rows; CL).
- 01:12:23 "startr" (BS:519). 10:23:57: "complete all today and once done safe merge". 10:40:24: "do safe merge oif possiblwe". 11:54:39: "complete all and do safe merges". 13:09:22: "restart post market close".
- 13:22:42: "we have to enhance the rukes right u didnt do it yesetrday?"
- 13:43:45: "1. i want you to look at all the stratgies how it perfirmed yuesterday and make necessary enhancements to the rules 2. next you have to storage in the repo on what all gaps you found for that day and why did you take that rule what happends. it need to happen daily"
- 14:25:45: "and all the gaps ou found in last 3 days add all and check later if any fixed". 14:30:02: "once done let me know dont start building".
- 16:39:40: "i asked about some ui chanegs right did you look into it and found issues and added to build plan"
- 21:10:40: "just do it, dont have to wait do reaseach and find all gaps". 22:06:19: "start implementation". 23:56:30: "complete evetything dont ask for muy permission once agents are free continue with remianing work".

---

### Sat 21 Nov 2026 (no session)

**Went live.**
- 06:44:12 boot after a host sleep (battery, lid closed; log:1829507). The 06:00 restart did not happen.
- 12:38:42 boot after a Mac reboot (log:1830508). BS says 12:36:21: a 2-minute difference. Same code.
- **15:36:46 wave 1** (log:1834126 at 15:37:12; BS:590; docs commit `c621dc5e`; full suite on the join head: 20,572 tests, 4 failed, 3 fixed in 02ffbc17, 1 an environmental test). Five groups plus DATA-4:

| Group | Change | Class | Commit |
|---|---|---|---|
| G2 MONEY | After a restart the day's R16 seed no longer counts `long_term` fills (RULES-2) | **buys** (other proposers only; none acting) | 88222504 |
| G2 MONEY | Sell lane waits at most 0.2 s for the write lock (F-L1b); stale Sell requests expire after 300 s or after a re-buy (slice 2a) | **sells** (operator Sell only) | 9e3d1815 .. dc90db32 |
| G2 MONEY | Bar session follows the exchange calendar (RULES-8) | **data** | dc90db32, 929a1c94 |
| G2 MONEY | Entry-order quote record; manual-Sell rule verdict log; R6 spread line | record | 4052e5da, b591423a, d960fc80 |
| G3 REVIEW | Lots against windows; why a recorder wrote nothing; what-if grading window (LEARN-5) | record (LEARN-5 marks a break in graded what-if rows) | 6f71426d |
| G4 LEARN | Tuner counts `long_term` trades only with a filled entry order (LEARN-3), more | record | 7e1896bc |
| G5 DATA | Mirror drops a dead link (OPS-1); polite polling; StockTwits off (DATA-6) | **data** (feeds) | fd3487ef |
| G1 PAGE | Dashboard honesty (UI-N1 to N25, UIS) | record | 59c1e93d |
| DATA-4 | Eight 2027 FOMC rows; per-family macro alarm | **buys** (no change before 17 Mar 2027) | ea63d8a6 |

Rollback `ll/w1-rollback-1121` (aaddba90). GR-5 (the `long_term` version mark) was NOT done here; it moved to wave 2. Sidecar started 15:37:49.

**Gaps found.**
- Shadow-tab audit (`docs/research/shadow-tab-consistency-2026-11-21.md`): 24 numbers that disagree. Fixed: 5 by wave 2, 1 by wave 3, group G1 (S8, S9, N4) live 23 Nov 06:37:51. 18 not fixed; groups G2 and G3 approved, not started (plan rows 73, 77, 220).
- Cross-check of the wave-3 plan (`p21-w3-map-v2`): 48 gaps, 7 blocking (plan A3).
- Question on sudden moves at the open (plan A4, rows 70 to 72): researched 22 Nov, no pass (Holm p 0.06 to 0.21).

**Operator decisions** (BS lines 590 to 626; CL).
- 00:37 "safe stop"; 11:25 "continue"; 12:32 "save stop" (read as safe stop); 12:38 "continue".
- 17:48:54: "once all are done let me know push everything is remote repo and let me know". 17:49:05: "dont start with other items".
- 18:28:57: "Just hold on to 20th. Don't approve it yet. I'll let you know. I'm not sure on the 46th as well, wait for it. Wait on the 49th as well. wait on the q12 aswell. and the paper 2 can we go by default stop loss. So that if it goes down by default it sells. Laptop turns off. Wait on the Vix as well. We can start with 2000 as capital. I think now Mac has enough memory. I'm talking about OPS3. Can you hold on row 52? Apart from it, whatever you have told, everything is good. You can start on the remaining stuff. ..." (cut)
- 19:00:26: "Okay, I approve 1. For the second question, I didn't understand it. and 12. Okay, you can do it. ..." (cut). 12 = `macd_rsi_rsi_low` 45 to 44.3, set 22 Nov 02:23:37.
- 19:13:40 on R7: "I think this is too much, right? I think this is spending $100 is too much, right? Can we make it $50 for everything? After all, it's spread for everything. Paper trading and shadow trading." Then: "Okay, keep it whatever you think is best, which makes us more money." No change to R7.
- 19:16:28: "I think you can skip 3B. Because anyway we will not be stopping the application. If the application starts, we can see, but for now ignore it. Give me next one." 19:21:08: "Ignore this. Next one."
- 19:23:24: "Let's do it once a day. What do you think? ... Do it daily."
- 19:32:22: "Yeah, that should be good. Yeah, go with that. And fix it. It should be good."
- 19:40:04: "every day check if traded or not if not change rules". 19:42:31: "end of the day i will ask it run the checks you have to run it. store all rules in this git and pish it so that it oicks up when i sa yso". 19:44:20: "So give me another shadow that if you're doing it in the shadow, then you have to update the parameters and rerun it again. Not stopping it. ..."
- 19:47:11: "anyway we look at all the values right it shouldnt stop trading it have to trade whateevr it is" (R17 for every report).
- 19:54:12: "Whatever I told you, yes, can you start working on it right now? Use max agents."
- 19:55:28 to 20:01:05: "Before you start building each feature, do a detailed research upstream and downstream. ..." and "once ur confident start until all are done".
- 21:09:18: "i have asked for ui changes right did you work on it?" 21:13:01: "in the shadow i see lots of inconsistent data right i am talking baout it" 21:14:17: "once done i have a plan how it need to be enhanced or optimized the ui we can work on it".
- 21:46:06: "complete which are above 90%" (safe stop at 21:50). About 23:3x: "continue and start on items now", then "go".

---

### Sun 22 Nov 2026 (no session)

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 02:22:17 | GR-5: ledger row cutting `long_term`'s learning series at 19 Nov 11:18:23 UTC (version 2) | record | no commit |
| 02:23:37 | `macd_rsi_rsi_low` 45 to 44.3 (setting) | shadow | settings row |
| **02:25:25** (log:1843784 at 02:25:49; BS:627; docs `04a39e66`, join head 2901ccf4) | **Wave 2.** Full suite 21,319 passed, 0 failed | – | – |
| | W2-MONEY M-1 LONG-TERM-EDGE and LADDER-EDGE: a bid exactly at +15% or -20% (the ladder's +50%, -25%) sells now. Before, float error held it a tick | **sells** (exact edge only) | f3eac7e4, 090b1360 |
| | W2-MONEY M-2: a closed `long_term` lot no longer counts in the other proposers' R16 count | **buys** (other proposers only) | 0b16cb52, c73bd3b0 |
| | W2-MONEY M-3, M-6, M-7, M-9 (PAPER-1/3/5): duplicate-order false ERROR; stall tracer; one exit snapshot per lot; order timing in the payload | record | – |
| | W2-SCHEMA: schema v23; `session_phase`, `book_scope`; unknown `last` stored as NULL; log URLs without query | record | ff971159 |
| | W2-RECORDS, W2-LEARN, W2-PAGE (S-C8, F-19a, S-C7, DATA-3, PD-2; reader list for `long_term_prediction`; P-2 to P-18) | record, shadow | c7c2ca68, e891f117, c8cabd29 |
| | Four tables, one index and nine columns sent to the shared Postgres | record | b0165a08 |
| **09:12:02** (log:1851010 at 09:12:30; BS:669; docs `a97625df`, join head 6119d041) | **Wave 3.** Full suite 22,529 passed, 0 failed | – | – |
| | Row 16 (W3-MONEY-B): fresh one-contract read before each `long_term` buy; limit struck at the fresh ask; every rule re-run; one re-send after a cancel | **price** (and can remove an entry) | e8620a6e |
| | R22 (W3-MONEY-A): no `long_term` buy on the opposite right while a lot is held | **buys** (refusal only) | 58e98316 |
| | Row 19 (W3-HELDREAD): held read goes through a pause opened by timeouts alone | **sells** | 7997051a |
| | W3-R17: after-close Tesla reports get the 14:00 cut-off on paper; a lot opened today is not event-flattened | **buys** (first effect Mon 25 Jan 2027) | 7c15441f |
| | Gate-first record; opening_drive lock (mark kept if count falls under 30; fail-closed); schema v24 (candidate key holds the contract; held from shared Postgres); W3-CAL Q1 2027 Tesla rows; W3-REVIEW change ledger and one applier; W3-LEARN rule-loop wave 3; W3-PAGE escaping | record, shadow | 58e98316, e99ebbc8, 5374ec15, 8f43f800, e0b892ee, 6da13734, 49424939 |
| 09:13:22 | `long_term` parameter version 3 written (restart instant 14:12:02 UTC) | record | no commit |

Rollbacks: `ll/w3-rollback-1122` (d39be3d9).

**Gaps found.**
- Research: why `opening_drive` loses (12:35): direction right in 22 of 51 windows (43%), break-even 54%; keep it locked and recording.
- Four Friday analyses (23:50 to 23:53):
  - signal desk: no change;
  - `macd_rsi`: no change; 44.3 against 45 gives the same 65 signals;
  - `long_term`: change nothing in paper (85%);
  - independent check of the 20 Nov review: "RELIABLE WITH CORRECTIONS". Corrections: Sell click to fill was 35.2 s and 13.2 s, not 24 and 16 s; R21 was never the sole blocker; mirror outage counts; one wrong G16 claim.

**What was done.** No rule change was made on 22 Nov. Review corrections went into the 23 Nov compare file. His standing rule of 23:40:52 holds all later changes.

**Operator decisions** (BS lines 643 to 1020).
- 02:29:56: "Try completing bottle. I have approved and everything. Remaining things we'll look in the morning. Okay."
- 11:45 (withdrawn 11:46:45): "i am am turning off i will ask you to safe stop and you can continue once done"; then "when i am gng out i will tell you to do safe stop then you can do it".
- 11:55:47: "what do you think it is good and do you take the previous chnages into consifderation aswell ... and if a rule is working and making money never mess it." 12:00:48: "that looks good. if i am good with this you do a research and u will be 100% sure befor eyou make any build right. same with all features?" 12:03:10: "add this to rules this has to work for all features".
- 12:14:07: "why dont you research on why it is losing money and why dotn you do necessary enhancemnets?"
- 13:04:53: "do it in shqdow only do research on how we can enhace the rules ..." (cut). 13:07:08: "make sure you look at previous chnages what you made for this opening drive ..." (cut). 13:29:44: "that shoukld work". 13:32:44: "maybe go with 1 and anyway after eod we will run right to optimize the parameetrs". 13:33:14: "when running the evenin update we can add this to that".
- 13:20:06: "can we do it for all? have 2 to 3 copies, one is running copy and locked one which stores the versions of it. what say" 13:28:01: "cool creating new copy everytime thats great".
- 13:37:36: "it have to keep on trying never stop trying it have to try every 5 sec for holding items". 13:39:22 (BS says about 13:39:34): "yes and next item". 13:58:20: "go with your recommendation".
- 13:42:54: "we are not having overnight trades 1st, you are keep tracking on the stock price once the market opens you look into the data befor eyou buy, what is the issue. i dont want that rule to be there remove it it have to trade all year".
- 14:02:51 to 14:27:47 on the review: "what do you suggest on 6 it have to best and optimized to decrease wrong trades yyou look at previous trades and chanegs adn do based on it. main goal it to make it better"; 14:07:37 "all the trades have to be looked by every day eod"; 14:07:58 "this rule applies to all stargtegies"; 14:27:47 "advice on all".
- 14:53:39: "can you add this to backlog and lets waiut until rnning things are done". 14:59:41: "once done merge all and restart". 15:37:37: "you have to safe stop all now". 23:06:48 "continue".
- 23:40:52 (standing rule): "dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead". 23:46:33: "what ia approved go with it i asked you to tell me rules changes based on the fridays trading day right once done tell me what changes are you making to rules and how does it can effect the trading tomorrow".

---

### Mon 23 Nov 2026 (session)

**Session.** Four lots, 1 win, net -$530.53 after fees (`docs/research/day-review-2026-11-23.md`).
- Entries: 09:38 (18 Dec 420 call, $9.85), 10:04 (11 Dec 420 call, $7.25), 10:11 (11 Dec 415 call, $8.60), 13:38 (18 Dec 415 call, $9.65). All 4 entry orders filled.
- Exits: stops at 09:52:19 (-20.8%), 12:49:51 (-20.7%) and 13:36:54 (-20.3%, off a held read); 15:40:22 same-day sale (+1.0%) (log:1864752, log:1872178, log:1874201, log:1879322).
- TSLA gapped +8.39% and went flat after 10:11. The direction rule read "up" on 230 of 230 cycles.
- Webull: 24.3% of option requests timed out; a 401 at 10:32:59 and three 500s kept the chain book out from 10:32 to 11:06; held lots were priced in 110 of 121 cycles.
- 0 late cycles.

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 06:00:25 (log:1859668) | daily boot on wave-3 code | – | `a97625df` |
| **06:37:51** (log:1860564 at 06:38:20; BS:1131; docs `c349e90f`; join head 69bb3cd6; full suite 23,299 passed, 0 failed) | **Wave 4**, six items, each VERIFIED WITH NOTES | – | – |
| | HELD-READ-EVERY-5S (paper only): the held read stops only for a 429 (60 s, then 120/300/900 s) or refused access (60 s); one more request after a failed one | **sells** | 147fc276, 18f0840c |
| | LEARNING-ARCHIVE: locked, versioned copy of the learning state; restore at boot | record | b6e987a6, ea32f13b |
| | DR-MONEY, DR-LEARN (daily review judges a step by money; a profit lock; fixed list of splits; his approval before any step) | record | 56a5c850, 523f3d32 |
| | DRIVE-ARMS (ADX feature and arm files; nothing registered) | shadow | fc3ed206 |
| | SHADOWTAB-LAB (Lab TRADES/NET say what they leave out) | record | af4d551f |

Rollback `ll/w4-rollback-1123` (289978cd). No commit after 06:39 and no setting changed during the session (day review section 5).

**Gaps found** (`docs/research/day-review-2026-11-23.md` section 4, G1 to G21). What was done by 24 Nov per the plan (A7) and BS:

| ID | Gap | Status |
|---|---|---|
| G1 | Mac clock 7.9 s fast | His action. `sntp` read +0.015 s at about 10:19 on 24 Nov (plan A8 row HR1) |
| G2 | One 401 shut the chain scan for 900 s | Open (candidate D2, needs his word) |
| G3 | The 401 text says "fix the key" | F11, live 24 Nov 07:03 (ef83de80, 996a2727) |
| G4 | 3-timeout breaker trips in 28% of reads | Open (candidate D1, needs his word) |
| G5 | Warm priority rows too old (318 s against 300 s) | Open: 24 Nov 10:15 median p90 366 s (plan A8) |
| G6 | Mark falls back to an old chain row | Open (D5) |
| G7 | Post-mortem "unavailable" for 3 of 4 lots | F6 (host send time), live 24 Nov 07:03 (277393d2). The 3 stored rows are not rewritten |
| G8 | Give-back/trend shadows keep one lot each; trend fired on a stale mark | F7, live 24 Nov 07:03 (eb65b3c1) |
| G9 | Drive's arms record nothing while it is refused | F8, live 24 Nov 07:03 (2178ef14) |
| G10 | `macd_rsi` budget under every liquid put | F9 not built: brief says "confident: no"; row 239 waits for his choice |
| G11 | 85 of 235 drive fires left no row | Not in the plan list. Open |
| G12 | Gate-first table and desk readings have no reader | Desk plain and mirror rows apart (F13) done; gate-first reader not built |
| G13 | No gap trigger in the big-move record | Entry record F5 now stores the gap at each buy; the big-move trigger is not built |
| G14, G15, G16 | Sidecar empty replies, sidecar clock gate, 225 archive versions a day | Not in the plan list. Open |
| G17 | `globe_newswire` 403 and `pyth` dead keep capability at L3 | Open (D6, his `.env` edit) |
| G18 | Board false reds and a crashing off-hours pass | Tool outside the repo. Re-point after 16:05 on 24 Nov |
| G19, G20 | Quote-age table reads the fresh age; WARNING says "bot was not running" | Not in the plan list. Open |
| G21 | Process: stale plan table; three figures for the 10% stop | Corrected in the report's section 7 |

Earlier-mistake check: 4 of 12 repeated (bought into the opening run; stacked lots from one signal; IV fell after a long-premium entry; direction no better than a coin).

**Operator decisions** (BS lines 1060 to 1096; plan A6).
- 00:1x "safe stop". 04:18:25 "continue".
- 04:18:27: "let me know once what changes you are planning to make for rules" and "confim i confirm you can make changes". Read as yes to the Friday list: no rule change; so none was applied.
- 04:28:40: "we fixed from mon to thurs and after friday we didnt rihht i wan ttiu to check on friday and compare how it chanhes and what all changes can we make".
- 04:33:32: "look at these i am sleeping make sure you are 100% confident and found all gaps and everything for ythis if you are sure then fix and add. all the runninhg items try completing my tmw market open". 04:34:27: "make sure make no misyakes nefore market opens restart and make sure all are worlimng and bit is started".
- 13:05:13: "dont make any changes understand and how we can ehnaxwe it".
- 13:50:17: "Just to make note, maybe once the market closes, you need to understand what failed and how we can fix it. Second thing is that so we have the loss percentage of 20%, right? We have to get down to 10%. And the profit will be same 15%."
- 14:16:42: "Can you look into why today's streets are filled in paper trading and shadow trading, and what do you suggest? ... Don't start implementing right away" (the middle is cut in plan A6; ends "Don't start implem").
- 16:39:02: "Okay, now mark it closed, right? Can you do a detailed research on today's trades from paper trading and shadow trading, and can you try finding gaps? Why does this happen? And the ways we can enhance it. So make sure that previously whatever mistakes we made, we shouldn't be making that today."

---

### Tue 24 Nov 2026 (session, not closed at the time of writing; log ends 13:43)

**Session so far** (log lines; dollars not verified; `WFW`).
- Entry cycles (ORDERS 1): 09:34:59 (18 Dec 415 call, $10.00), 10:14:11 (18 Dec 350 put, $8.95), 10:28:16 (18 Dec 325 put, $5.60), 11:37:31 (24 Dec 330 put, $8.00), 12:45:39 (18 Dec 415 call, $9.45). A 10:09 entry read for the 18 Dec 330 put shows no order (outcome not verified).
- Exits:
  - 10:07:07 stop on the 415 call, -18.0%, "at or below the -15% stop" (log:1893749);
  - 10:28:11 target on the 350 put, +17.3% (log:1894528);
  - 12:12:28 stop on the 24 Dec 330 put, -15.0% (log:1898638);
  - 12:40:37 stop on the 325 put, -15.2% (log:1899737).
- WFW (13:23): 4 closed lots, 1 win, -$240.52, one lot open. The profit floor never armed. The 15% stop lost about $80 less than a 20% stop on today's recorded prices (hindsight, before fees).
- Entry reads on all 5 orders were usable (log: "entry read (read_resend)"). 0 late cycles in session (10 `cycle_late` lines are from 03:49 to 04:39, pre-market). One ERROR at 13:08:48: `webull is not answering: reconcile ... Read timed out` (sandbox host; cause not verified).

**Went live.**

| Time | Change | Class | Commit |
|---|---|---|---|
| 03:05:51 (setting); loaded at the 06:00 boot (log:1888206 at 06:02:58) | **`long_term_stop_fraction` 0.20 to 0.15**, this week only (24, 25, 27 Nov). Rollback `config_sync --set long_term_stop_fraction=0.2` | **sells** | settings row (CL LONG-TERM-STOP-15) |
| **07:03** (log:1889579 at 07:03:23; BS:1156 says restart 07:01:01 to 07:04:38, PID 73928; plan HR1 says 07:02:44; docs `20529576`; join head 680af31e; full suite 24,208 passed, 0 failed) | **Wave 5**, ten items | – | – |
| | **Profit floor**: a lot whose fresh printed bid reached +10% is sold at the first later fresh printed bid at or under its price paid; no new `long_term` entry for 15 trading minutes after a floor sale | **sells**, also **buys** (entry pause) | 75d7d21c, merge 7c8b61af |
| | F16: SPY and QQQ one-minute bars, one batched request a cycle, own breaker (partly reverses N13; first request at 09:31 backfilled 20 and 23 Nov) | **data** (record only) | edff6510, merge 31e5c537 |
| | F5 entry record on each `long_term` order: gap, climb made, move needed, IV rank, other readings | record | 1c09302a |
| | F6 post-mortem host clock; F7 one record per lot; F8 drive arms while refused; F10 desk reading fates | record, shadow | 277393d2, eb65b3c1, 2178ef14, b9ffcb36 |
| | F11 (401 text), F12 to F14 (review tables), F15 (header chip) | record | ddc6acb4 |
| | Vocabulary 4 and registration prep (the bot loads none of it) | shadow | 020b873e, 132a7177 |
| | Not built: item 9 (`macd_rsi` priced rows, brief "confident: no"); item 17 (R17 all year, waits for his word) | – | – |

Rollback `ll/w5-rollback-1124`. Sidecar restarted 07:05 (PID 75410). The 07:00:12 WARNINGs "no such setting" came from the old process before the restart (the blue-green candidate seeded the new keys); harmless.

**Gaps found.**
- `docs/research/direction-and-rules-review-2026-11-24.md` (done 03:19; section 2, G1 to G9): "up" means "above today's open", not "rising"; no check for buying late in a move; no gap or market awareness; no check of the option price; stacking one signal; no pause after a stop; no profit protection; equal target and stop in stock terms plus the spread up front; blind held-read minutes 10:31:57 to 10:39:30.
- Plan A8 row HR1 (10:15): board false red V20-no-etf (SPY/QQQ files are the new lane, by design); warm-priority p90 366 s, the only data failure; wave 5 checks read-only: entry record on both morning buys, desk fates 82 = 82 readings, drive arms 6 rows while refused, post-mortem `complete` (host lead -0.3 s and -1.5 s).
- WFW (13:23): "The changes did not cause the losses." The direction and picker code have the same source hash on Friday and today. The strategy wins on one-way days: Fri +$768.94; Mon, Tue lose.

**What was done.**
- No rule change. The 10% stop and the +13% to +18% band stay held (evidence says no).
- Done: stop 15%; profit floor; the records of wave 5.
- Shadow tests (`@stop20`, `@one_lot`, `@floor_ride`, `@dte21`, trend agrees, market agrees) need registration. As of 24 Nov 02:50 nothing was registered, the nightly loop was not installed and the daily review had never run (plan row 189).

**Operator decisions** (plan A7; BS:1156).
- 02:19:52: "Can you do a detailed research on what is going on? Because you're buying calls, but a market is going up, but the Tesla was not going up, right? ..." (cut)
- 02:58:33: "So I want to go with the 10% stop loss. And let's try it for this week of 10% stop loss, and later what all rules we are changing. For the strategies, what all we are adding or updating. Can you give me an overview?" 02:59:14: "Once I confirm, you can start making those changes. And it has to be ready by tomorrow morning before the market opens." 03:01:29: "Just tell me all the things that you are planning to apply and how will that affect the application. Just give me all those here. So that once I give approval, then you can start implementing."
- 03:04:26: "Maybe let's have the stop loss of 15%, not 20%. And one more thing, I asked you depending upon the yesterday's trades it was not working right. I asked what all enhancement the rules or strategies will be doing. I'm good with what all you suggested. I want to know about those as well. And can you add these to the build plan? Friday 20, that particular file. Build plan 2026 11:20 evening build file."
- 03:13:23: "Once you're done with, I want these rules to be added. by tomorrow morning open." 03:14:28: "So these rules, these strategy rules and 50% rule and these are the things, and other things what all we are discussing in this chat from today. I want everything to be moved. And restarted before the market opens."
- Question on the day's loss (WFW; time not stated): "Yesterday we made some changes. And so day before yesterday on Friday we made it was working good. We didn't know, I don't know, but yesterday we was losing. Then we made some changes. So and we are losing again today. Can you try comparing why it worked last week, why didn't it work yesterday and today?"

---

### Source conflicts noted

- **Held read go-live.** `RD/2026-11-20.md` section 5 and `RD/2026-11-20-compare.md` row 2 say the held read went live "18 Nov 02:03". The log shows its first boot line "held read: ON, act" at 19 Nov 06:18:23 (log:1757588, none earlier). The 18 Nov plan puts L2 in staging K, live 19 Nov 06:18. I used the log.
- **21 Nov reboot restart.** BS says 12:36:21; the log boot is 12:38:42 (log:1830508).
- **24 Nov 06:00 boot.** BS says PID 26452 started 06:00; the log boot lines start 06:02:58. Not explained.
- **Wave 5 restart time.** BS: 07:01:01 to 07:04:38; plan HR1: 07:02:44; log: 07:03:17 to 07:03:35.
- **"yes and next item".** CL: 13:39:22; BS: about 13:39:34.
- **Desk figure of 19 and 20 Nov.** -$171 or +$59 depending on row order (CL DR-MONEY, corrected 23 Nov).
- **Sell click to fill on 20 Nov.** 24 s and about 16 s (RD/2026-11-20.md) against 35.2 s and 13.2 s (independent check, BS line 1042).
- **23 Nov totals.** The 14:35 report said -$540.39 on 3 lots; final -$530.53 on 4 lots (day review section 7).

---

### Changes that affected `long_term`'s trading, in order

| Live (ET) | Change | Class | Commit |
|---|---|---|---|
| 11 Nov 23:07:10 | `long_term` reads its own direction from the tape, not the drive's reading | buys | 5f2a0dfb |
| 14 Nov 16:03:02 | Dashboard Sell, Apply, Reject controls (operator Sell queued from the page) | sells (operator only) | 43724ed6 (committed 15 Nov) |
| 18 Nov 02:03:37 | R4: 6 chain requests in flight, 2 retries, cap 240 a minute | data | 01e42846 |
| 19 Nov 06:18:23 | Same-day sale; no entry in the last 10 minutes before the flatten | sells, buys | 0514e49d |
| 19 Nov 06:18:23 | Paper loss halts off; R7 off for real-tier `long_term` buys | buys | 0514e49d |
| 19 Nov 06:18:23 | Held read before the exit stage (act) | sells | 66dd5c2e (in 0514e49d) |
| 19 Nov 06:18:23 | Warm band reads `long_term`'s window first; no more requests after a 429 | data | e4a6d544 (in 0514e49d) |
| 20 Nov 21:33:09 | Sell fast lane (exit-only pass, operator Sell) | sells (operator only) | babff186, 443b340c |
| 20 Nov 21:33:09 | Warm split 4/2; window leaves out contracts over the cap | data | fffcdf0f, 4beae2fe |
| 21 Nov 15:36:46 | Stale Sell-request expiry; bounded lock for the Sell lane | sells (operator only) | 9e3d1815 .. dc90db32 |
| 21 Nov 15:36:46 | Bar session follows the exchange calendar (no effect before 27 Nov) | data | dc90db32, 929a1c94 |
| 21 Nov 15:36:46 | Polite polling; StockTwits off; mirror drops a dead link | data | fd3487ef |
| 22 Nov 02:25:25 | Exact-edge sale at +15% / -20% | sells | f3eac7e4, 090b1360 |
| 22 Nov 09:12:02 | Fresh read before each buy, limit at the fresh ask, one re-send | price | e8620a6e |
| 22 Nov 09:12:02 | R22: no opposite-side lot while one is held | buys (refusal) | 58e98316 |
| 22 Nov 09:12:02 | Held read through a timeout-only pause | sells | 7997051a |
| 22 Nov 09:12:02 | R17 same-day for every Tesla report on paper; lot opened today not event-flattened (first possible effect Mon 25 Jan 2027) | buys, sells | 7c15441f |
| 23 Nov 06:37:51 | Held read keeps trying (429 wait 60 s, ladder to 900 s) | sells | 147fc276, 18f0840c |
| 24 Nov 06:00 boot (log 06:02:58) | `long_term_stop_fraction` 0.15 (setting written 03:05:51) | sells | settings row |
| 24 Nov 07:03 | Profit floor (+10% arm, sell at price paid) and 15-minute entry pause after a floor sale | sells, buys | 75d7d21c |
| 24 Nov 07:03 | SPY and QQQ record-only bar lane (nothing that trades reads it) | data (record only) | edff6510 |

## 11A. Each change, and what happened after it

The changes of section 11 that touch trading or data, each with what it was meant to do and what the record shows after it went live. M = measured from the ledger or the log; "not yet" = no event since it went live. Under 30 independent observations, no result is a finding.

**Two measures of data quality, per session (M):**

| Day | Minutes with a recorded option book (of 390) | Held `long_term` lot-cycles with a quote 30 s old or less |
|---|---|---|
| Tue 10 Nov | 30 | 25 of 351 (7%) |
| Wed 11 Nov | 81 | 1 of 1 |
| Thu 12 Nov | 71 | 136 of 766 (18%) |
| Fri 13 Nov | 32 | (no lot held) |
| Mon 16 Nov | 39 | 44 of 181 (24%) |
| Tue 17 Nov | **8** | **16 of 772 (2%)** |
| *R4 live 18 Nov 02:03* | | |
| Wed 18 Nov | 346 | 2 of 2 |
| *Held read live 19 Nov 06:18* | | |
| Thu 19 Nov | 338 | 309 of 335 (92%) |
| Fri 20 Nov | 362 | 408 of 435 (94%) |
| Mon 23 Nov | 257 (401 and timeout spells) | 483 of 505 (96%) |
| Tue 24 Nov (to 13:55) | 265 of 265 so far | 287 of 287 (100%) |

**Each change:**

| Live (ET) | Change | Meant to | What happened after (M unless marked) | Result |
|---|---|---|---|---|
| 11 Nov 23:07 | `long_term` reads its own direction from the tape | separate it from the shadow drive; the same rule | the same bets by construction | neutral |
| 14 Nov 16:03 | Sell, Apply, Reject buttons | let the operator sell from the page | 5 operator Sells: 4 wins, +$334.33. On 19 and 20 Nov the Sells left money on the table in hindsight (about $210 on 20 Nov; about $590 over two days; n = 5, I) | mixed |
| 18 Nov 02:03 | R4: 6 chain requests in flight, cap 240 a minute | more usable option books | minutes with a book: 8 to 81 a day before, 338 to 362 after (23 Nov 257 during 401 and timeout spells) | **worked** |
| 19 Nov 06:18 | Same-day sale; no entry in the last 10 minutes | end the overnight gap risk | the overnight losses ended (10 Nov -$360.26 and 18 Nov -$540.26 were overnight lots); but the same-day era is -$100.02 on 23 lots, against +$1,068.11 on 14 overnight-era lots, and the overnight winners went too (11 Nov +$394.86) | mixed (less risk, less profit; different weeks) |
| 19 Nov 06:18 | Loss halts off; R7 off for `long_term` | let paper keep trading | entry orders a day: 0 to 5 before, then 15, 24, 4, 5; lots a day 0 to 3 before, then 7, 8, 4, 5. R7 had refused 34 cycles on 11 Nov and 281 on 18 Nov | **worked as meant**: more trades, not better trades |
| 19 Nov 06:18 | Held read before the exit stage | a fresh price for every held lot | fresh-price share 2% to 24% before, 92% to 100% after | **worked** |
| 19 Nov 06:18; 20 Nov 21:33 | Warm priority window, then the 4/2 split | `long_term`'s rows under R9's 300 s | the window's p90 age: 487 s (19 Nov), 318 s (23 Nov), 366 s (24 Nov 10:15); still over 300 s | not enough |
| 20 Nov 21:33 | Sell fast lane | a Sell within seconds | no operator Sell since it went live | not yet |
| 22 Nov 02:25 | Exact-edge target and stop | sell at exactly +15% / -stop | no lot sat exactly on an edge (I) | no effect seen |
| 22 Nov 09:12 | Fresh price before each buy, one re-send | fewer cancelled entries | 15 of 39 orders filled (19 and 20 Nov) against **9 of 9** (23 and 24 Nov). Whether a fill at the fresh ask is a better entry: not measured | **worked** (fills) |
| 22 Nov 09:12 | R22: one side at a time | no call beside a held put | 2 refusals on 24 Nov, both also refused by R14 and R15 | no effect yet |
| 22 Nov 09:12; 23 Nov 06:38 | Held read through a timeout pause; keeps trying | no blind minutes | 23 Nov: still 7.5 minutes with no price (10:31:57 to 10:39:30: timeouts, HTTP 500, then 401) at the day's high; 24 Nov 100% fresh | partly |
| 24 Nov 06:00 (setting) | Stop 15% (was 20%) | smaller losses per stop | 24 Nov about $80 better than 20% (hindsight replay); 23 Nov +$135, 20 Nov -$275, 19 Nov -$240 | trial; his review after Fri 27 Nov 13:00 |
| 24 Nov 07:03 | Profit floor | keep a lot that reached +10% from ending at the stop | never armed on 24 Nov | not yet |
| 24 Nov 07:03 | Records: entry record, desk fates, drive arms while refused, one shadow record per lot, the post-mortem clock | measure what each buy looked like | all working at 10:15 (entry record on every buy; fates 82 of 82 readings; 6 arm rows; post-mortems complete) | **worked** (records) |
| 24 Nov (operator) | Host clock fixed | correct quote ages and post-mortems | sntp +0.015 s at about 10:19; the 24 Nov post-mortems are complete | **worked** |
| 18 Nov 14:19 (shadow rows) | Lenient `macd_rsi` and desk rows | make the shadow strategies trade | `macd_rsi`: 8 of 12 signals right at 30 minutes before, 6 of 16 after; the desk began writing what-if rows on 19 Nov (plain -$385, mirror +$299) | `macd_rsi` worse; desk now measurable |
| 21 Nov (shadow row) | `macd_rsi_rsi_low` 45 to 44.3 | tighten the CALL line | 0 of 23 signals ever sat between 44.3 and 45 | no effect |

**In short:** the data changes worked (books 338 to 362 minutes a day, held prices 92% to 100% fresh, every order fills). The rule changes made the bot trade more and trade the same day. They did not change how it chooses up or down: that is still the one 0.15% rule of section 5.2. So the results still follow the kind of day (section 12).

## 12. Scenarios: what each strategy does on each kind of day

Each row is a kind of TSLA day. "Seen on" names real days of the record. Results are measured (M) when a day is named; the behaviour is from the code (sections 5 to 8). Few days of each kind exist: every line is an observation, not a finding.

### 12.1 `long_term` (paper, real money of the paper account)

| Kind of day | What `long_term` does (from the code) | Seen on | Result (M) |
|---|---|---|---|
| **Steady trend down all day** | Reads "down" from about 09:31 and keeps reading it; buys puts one after another (up to R20/R21/cash); each keeps moving its way; targets fire | 20 Nov (-6.59%, trend 0.83); 5 Nov (-8.11%) | 20 Nov: 8 of 8 won, +$768.94. 5 Nov: 2 of 2, +$324.72 |
| **Steady trend up all day** | Reads "up"; buys calls; targets fire | 12 Nov (+3.01%; most of the rise late); 9 Nov (+4.94%) | 12 Nov: 3 of 3, +$884.60 (held to 15:41, targets). 9 Nov: 1 of 1, +$224.86 |
| **Gap up, then flat** | The gap is left out of "move", but the first minutes after the open often run on; it reads "up" all day (230 of 230 cycles on 23 Nov) and buys calls after the move, at a high option price after the gap. The calls need about +$4.40 to +$5.55 of TSLA; the stock goes sideways; stops fire | 23 Nov (gap +8.39%, then flat after 10:11) | 4 lots, 1 win, **-$530.53** |
| **Early top, then fall, then flat** (gap and fade) | Buys a call in the first minutes (still above the open); the reversal stops it; then buys puts as TSLA falls; puts bought after the fall lose in the flat afternoon | 19 Nov (gap +1.61%, top 09:35, fell to 12:06, flat after) | 7 lots, 4 wins, -$97.91 (the 09:33 call -$190.13; the 12:18 put -$195.13) |
| **Whipsaw around the open** (up, down, up) | The direction flips as TSLA crosses its open; each buy comes after a move that then reverses; stops on both sides; R22 refuses an opposite buy only while a lot is held | 24 Nov (up to 09:36, down to 11:41, up again; trend 0.03) | 4 closed, 1 win, **-$240.52**; one call open |
| **Quiet range, small moves** | ±0.15% is crossed in minutes on almost any day, so it still buys; small moves do not reach +15% before the 15:40 sale | 18 Nov (trend 0.13), 17 Nov (0.25) | no same-day lots on those days (17 Nov: dead feed; 18 Nov: R7 still on) |
| **Overnight hold** (before 19 Nov only) | A lot was carried to the next day; the next morning's gap decided it | 10, 11, 18 Nov | 10 Nov -$360.26; 11 Nov +$394.86; 18 Nov -$540.26 |
| **Data outage while a lot is held** | No fresh bid means no target, no stop and no same-day sale: the lot holds blind | 17 Nov (feed dead; the 16 Nov puts sat under their stop line, sold 18 Nov 09:31 at -29% and -33%); 23 Nov 10:31 to 10:39 (no price at the day's high) | 18 Nov -$540.26 |
| **Data outage with no lot** | No usable book: no pick, no buy | 17 Nov (2 cycles with a pick in the whole day) | no trade |
| **Earnings or deliveries nearby** | R17 refuses a contract that lives through the report; a 28-day pick will span the Q4 report | none in this window; first effect 30 Dec 2026 | (none yet) |
| **Half day** (13:00 close) | Last entry 12:29; same-day sale from 12:40 | next: Fri 27 Nov 2026 | (none yet) |
| **Market-wide gap** (SPY/QQQ gap too) | Nothing reads SPY or QQQ; the market lane records them only (since 24 Nov) | 23 Nov (QQQ +7.81% gap, then -0.76% open to close) | (part of the 23 Nov loss) |

**The pattern (M, 12 days, 37 lots):** on the 6 days with a trend ratio of 0.57 or more and a range of 4% or more, +$2,270.07 on 22 lots (5 of 6 days won). On the other 6 days, -$1,301.98 on 15 lots (1 of 6 days won). The strategy follows the move from the open, so it is paid on one-way days and charged on days that turn. Nothing in the code tells the two kinds of day apart in advance.

### 12.2 The shadow strategies

| Kind of day | `opening_drive` (would act like `long_term`'s direction rule, with the shared ladder) | `macd_rsi` (reversal: buys a dip in a falling histogram) | `signal_desk` `mean_reversion` (RSI 45/55 bands, plus its mirror) |
|---|---|---|---|
| Steady trend down (20 Nov) | what-if 3 windows, 2 wins, +$113 (puts) | 6 call signals, 0 of 5 right at 30 min: it buys dips in a falling market | plain (buys calls on low RSI) 6 windows, 0 wins, -$162; mirror (puts) 4 of 4, +$547 |
| Gap then flat (23 Nov) | 6 windows, 1 win, -$80 | 2 signals, 0 of 2 right | plain 3 / 1 / -$35; mirror 4 / 1 / -$33 |
| Whipsaw (24 Nov, to 13:40) | 3 windows, 1 win, -$49 | 5 signals, 3 of 5 right | plain 4 / 1 / -$49; mirror 3 / 2 / -$14 |
| Trend up (12 Nov) | 4 windows, 1 win, -$57 | no signal | (desk what-if rows start 19 Nov) |

Reading: `opening_drive` and `long_term` share one direction rule, so they win and lose on the same days. `macd_rsi` and the desk's plain `mean_reversion` bet on reversals, so they lose on trend days and do better on choppy days; the desk's mirror (the opposite bet) is a trend bet and did best on 20 Nov. None of these records reaches 30 independent windows.

## 13. All gaps found, in one list

Status: **open** (nothing done), **built** (a change is live; its effect is not yet measured), **fixed**, **held** (waits for the operator's word), **by decision** (the operator chose it). Evidence is the day or the section that shows it. A gap is a fact about the system; whether to change it is the operator's decision (section 14).

### A. Direction and entry (`long_term`)

| # | Gap | Evidence | Status |
|---|---|---|---|
| A1 | The direction is a **level** (TSLA above or below today's 09:30 open by 0.15%), not a trend. It cannot tell a day that keeps going from a day that turns | 5.2; 23 Nov "up" on 230 of 230 cycles; 24 Nov flips 4 times | open (the dead families `direction_filters_on_tape` and `price_bar_regime_classifiers` cover most fixes: 0 of 11 signals on 1,173 sessions) |
| A2 | No check for **buying late in a move** | 23 Nov buys 65% to 72% of the way from the open to the high; 24 Nov the 09:34 call 2 minutes before the day's high | open |
| A3 | **No market (SPY/QQQ) or gap input** | 23 Nov QQQ gapped +7.81% and closed below its open | open; the market lane records SPY/QQQ since 24 Nov (record only) |
| A4 | **No option-price (IV) check** at entry | 23 Nov window IV above every earlier session at that clock; IV fell after each buy | open; the entry record keeps the IV rank since 24 Nov |
| A5 | **Same-side stacking**: one more lot per cycle while the direction holds | 23 Nov lot 3 bought 7 minutes after lot 2 while lot 2 was open; 24 Nov the 11:37 put while the 10:28 put was losing | open; the arm `long_term@one_lot` is prepared, not registered |
| A6 | **No pause after a stop** (only that contract is cooled off) | 23 Nov lot 4 bought 2 minutes after lot 3's stop | open |
| A7 | **Buys again in the minute it sells at a target** (the profit cool-off is per contract) | 24 Nov: the 325 put bought 10:28:15, five seconds after the 350 put sold at its target; -$85.12 | open |
| A8 | **At 09:31 the "move" is one candle's body** (the 09:30 bar against its own open) | 5.2; 24 Nov first buy at 09:34 | open |
| A9 | **The picker ignores the rules that refuse most cycles** (R6 3.75% line, R9, R14, R15, R17, R21): one pick per cycle, often refused | 19 Nov 287 of 302 cycles refused; 24 Nov 181 of 186 | open; the gate-first shadow records alternatives |
| A10 | **It buys a 28-day contract and sells it the same day**: a high premium and high exposure to an IV fall | 5.10 item 4; 23 Nov IV loss -$181 to -$216 | open |
| A11 | **One missing 09:30 bar disables the whole day's direction** | 5.2 | open |

### B. Exits (`long_term`)

| # | Gap | Evidence | Status |
|---|---|---|---|
| B1 | **The lot starts under water and the stop is nearer than the target in stock terms**: bought at the ask, judged on the bid (the spread can be 3.75% of the premium); at 15%/15% the target needed $4.90 to $6.89 of TSLA and the stop $4.13 to $5.20 | 24 Nov entry records | open |
| B2 | **The stop is not a must-fill sale** and is checked once a cycle on a bid up to 30 s old: overshoot | 18 Nov stops at -29% and -33% | open |
| B3 | **No profit protection** until 24 Nov | 23 Nov lots 2 and 3 reached +11% and +12%, then stopped | built 24 Nov (profit floor: arms at +10%, sells at the price paid); not yet triggered |
| B4 | **The stop size**: 15% against 20% is better on choppy days and worse on trend days | 19 Nov -$240, 20 Nov -$275, 23 Nov +$135, 24 Nov about +$80 (15% minus 20%) | by decision: 15% for the week; his review after Fri 27 Nov 13:00 |
| B5 | **Exits decided about once a minute**; the 5-second watch only publishes | 5.7 | open |
| B6 | **A sale with no fresh bid holds**, so a lot can pass the bell or wait blind | 17 Nov (feed dead): the 16 Nov puts held under their stop line all day | open; held read keeps trying since 23 Nov |
| B7 | **Before 19 Nov lots were held overnight**: the next morning's gap decided them | 10 Nov -$360.26; 18 Nov -$540.26 | fixed 19 Nov (same-day sale; his decision 18 Nov) |

### C. Risk and sizing

| # | Gap | Evidence | Status |
|---|---|---|---|
| C1 | **No loss halt on paper**: a bad day is bounded only by R20 (10 fills), R21 ($2,000 open) and cash | 4.3 | by decision (18 Nov: "paper trading is just for trading ... It shouldn't stop") |
| C2 | **R7 off for `long_term`**: up to 10 entries' spread a day | 4.1 | by decision (18 Nov) |
| C3 | **The account is small for $1,000 contracts**: R14/R15 refuse most cycles; one or two lots at a time | 24 Nov R15 158 and R14 141 of 186 cycles | open |
| C4 | **R17 cliff before the Q4 report**: no `long_term` entry 30 Dec 2026 to 22 Jan 2027 (a 28-day pick spans the report), and every position refused from 27 Jan 2027 16:05 ET unless the Q4 date is confirmed by hand | 3.6 | open (a person must confirm the date after the 2 to 4 Jan release) |

### D. Data

| # | Gap | Evidence | Status |
|---|---|---|---|
| D1 | **Webull chain refusals and timeouts**; under 90% hot coverage the whole book is refused | 17 Nov: 22 of 390 minutes usable; 23 Nov: 12 to 21 refused reads an hour; 24 Nov: 1 in session (the best this month) | open, improving |
| D2 | **Warm rows older than R9's 300 s** | 19 Nov p90 487 s; 23 Nov p90 318 s; 24 Nov 64 to 128 s | open |
| D3 | **One 401 or 429 shuts the chain scan for 900 s** | 23 Nov 10:32: 34 minutes with no book | partly fixed (the held read keeps trying since 23 Nov; the scan still waits 900 s) |
| D4 | **No total time limit on a chain read** | 18 Nov a 103.9 s read | open (F-N4 cut) |
| D5 | **Host clock 7.9 s fast** | 23 Nov post-mortems blank | fixed 24 Nov (operator; +0.015 s at 10:19 ET) |
| D6 | **One spot source** (Pyth 403); **news and NHTSA feeds keep the level at L3** although news chooses nothing on paper; last L4 on 5 Oct | 3.7 | open |
| D7 | **No price during a Webull 401/500 spell**, at the day's high | 23 Nov 10:31:57 to 10:39:30 | partly fixed (held read keeps trying) |
| D8 | **The 401 text blamed the API key** | 23 Nov | fixed 24 Nov (F11) |

### E. Learning and measurement

| # | Gap | Evidence | Status |
|---|---|---|---|
| E1 | **The samples are tiny**: 37 real lots, 23 in the same-day era over 4 sessions; nothing reaches 30 independent windows | 9 | open (time) |
| E2 | **What-if grades are a one-hour hold**, not each strategy's own exits: a learner on these rows measures a different strategy | 5.8, 6.5, 7.4, 8.4 | open |
| E3 | **No forward test runs**: the nightly rule loop is not installed; no control or arm is registered | 14 | held (his two commands and the registration, tonight) |
| E4 | **Many changes in a short time**: each restart is a break in the series (`long_term` parameter versions 2 on 19 Nov, 3 on 22 Nov, 4 on 24 Nov); days are not comparable | 11 | open |
| E5 | **Post-mortems "unavailable"** for 3 of 4 lots on 23 Nov (the clock) | 9 | fixed for new rows 24 Nov; the 23 Nov rows stay |
| E6 | **`opening_drive` cannot earn its way back**: the gate reads only real fills, and it cannot fill | 6.8 item 6 | open |
| E7 | **The daily review has never written a change row**; the review steps wait for his approval of each day's list | CLAUDE.md DR-LEARN | by decision (22 Nov 23:40:52 ET) |

### F. Shadow strategies

| # | Gap | Evidence | Status |
|---|---|---|---|
| F1 | `signal_desk` **can never reach a contract at the acting bar** (chart cap 0.264 < 0.33; score bounded at 0.276); the chart has no "down" leg | 8.3, 8.8 | open |
| F2 | `signal_desk` `mean_reversion` at RSI 45/55 is almost always on; **plain loses, mirror wins** | 9.3: plain 17 windows -$385; mirror 12 windows +$299 | open |
| F3 | `macd_rsi` **got worse after the 18 Nov loosening** | 9.3: 8 of 12 right before; 6 of 16 since | open |
| F4 | `macd_rsi` **R6 uses the global $12 tier**, a 3-cent spread cap; most signals end `no-contract` | 7.2: 16 of 30 | open |
| F5 | `opening_drive`'s **re-fire limits are inert in shadow**; rows are strongly correlated | 6.8 item 1 | open |
| F6 | `opening_drive`'s **ladder is lopsided** (+$12 or 4% against -25%) | 6.8 item 5 | open |
| F7 | **What-if rows run no risk rule** (all three shadow strategies) | 6.8, 8.8 | open |

### G. Text and process

| # | Gap | Evidence | Status |
|---|---|---|---|
| G1 | **Text drift**: `docs/long-term.md` stop 0.25, built-in 0.20, live 0.15; `docs/macd-rsi.md` (window, stages, $30 flat, fires 10); the `signal_desk.py` header ($250, 20 trades); `config.py` comments ("One" fire) | 5.10, 6.8, 7.6, 8.8 | open |
| G2 | **A bare `config_sync --apply` would delete the 0.15 stop row** | CLAUDE.md LONG-TERM-STOP-15 | open (do not run it this week) |
| G3 | **The 23 Nov review said "no L4 since 10 Nov"**; the log and the table show the last L4 on 5 Oct | 3.7 | corrected here |

## 14. Possible enhancements (for the operator's decision; none is built or proposed as proven)

Each line is a hypothesis. By the standing rules, each one is tested in shadow first, needs a research brief that ends `confident: yes`, and changes paper only on his word, one setting at a time. "Evidence so far" is what the record says, under the floor of 30 in every case.

| # | Candidate | Gaps | Evidence so far | What is ready |
|---|---|---|---|---|
| 1 | **Register the comparison arms and install the nightly loop**, so every idea gets forward evidence | E3, E1 | none can exist without it | the arms (`long_term@stop20`, `@one_lot`, `@stop25`, `@dte21`) and the pre-registration are prepared; the pin step, his `register`, and his two LaunchAgent commands are left |
| 2 | **One open `long_term` lot at a time** | A5 | 23 Nov lots 2 and 3, 24 Nov the 11:37 put: stacked lots lost together | arm `long_term@one_lot` prepared |
| 3 | **A pause after a stop** (no new `long_term` lot for N minutes after any stop) | A6 | 23 Nov lot 4 two minutes after a stop (+$9.86); 24 Nov | not built |
| 4 | **No buy in the minutes after a sale** (any contract), as the profit floor already does | A7 | 24 Nov 10:28 (-$85.12) | the 15-minute pause code exists for floor sales only |
| 5 | **Keep the 15% stop or go back to 20%** | B4 | four days split 2-2; insufficient | his decision after Fri 27 Nov 13:00; the evening review prints both |
| 6 | **A shorter contract for a same-day hold** (lower premium and less IV exposure) | A10, B1 | the 21-day arm `long_term@dte21` is prepared; the replay of a different contract had the same sign on 12 of 12 lots (direction review R3) | arm prepared |
| 7 | **A market (QQQ) reading as a shadow arm** | A3 | QQQ-from-open leaned 52% to 56% right at 30 minutes on 28 sessions, post hoc | the market lane records SPY/QQQ since 24 Nov |
| 8 | **A "late in the move" or trend check** | A1, A2 | the dead families say no on 1,173 sessions; credence low | vocabulary 4 (15- and 30-minute returns, gap) is built for rule files; no arm yet |
| 9 | **Make the stop a must-fill sale** | B2 | 18 Nov overshoot to -29% and -33% (overnight lots) | not built |
| 10 | **Fix the shadow strategies' own blocks** so they can produce evidence: the desk's chart cap under the acting bar; `macd_rsi`'s R6 tier; the drive's what-if graded by its real ladder | F1, F4, E2, E6 | they produce almost no usable record today | not built |
| 11 | **Take the 18 Nov lenient `macd_rsi` rows back** | F3 | 8 of 12 right before, 6 of 16 since | one settings row each; shadow only |
| 12 | **Confirm the Q4 2026 earnings date in January** | C4 | the calendar row is an estimate | a person reads Tesla's release on 2 to 4 Jan 2027 |
| 13 | **A read wall on the chain** (F-N4 step 2) | D4 | 18 Nov 103.9 s read | the timing record (step 1) is live |
| 14 | **Fix the text drift** | G1 | 5.10, 6.8, 7.6, 8.8 | text only |

Not candidates, already tested or dead (from the 23 and 24 Nov reviews): a 10% stop (-$1,094 on 20 days); a +13% to +18% target band; waiting after the open; one entry a day; an extension cap; skipping gap days; the chart-gate veto on paper; longer or in-the-money contracts; wider MACD/RSI lines.

## 15. How this report was made, and what it does not claim

**How.**
- Sections 3 to 8 were written by five read-only research agents, one per area, from the code, each with a file and line for every claim. I then checked their strongest claims against the source myself: the chart reading returns only "up" or "unclear" (`regime.py:138-142`); the desk's RSI lines 45/55; `long_term`'s ranking (`long_term.py:613`); the 30 s tick deadline (`engine.py:1349`); the MACD/RSI condition (`macd_rsi.py:615-619`) and its six settings; the drive's break-even (`app.py:8118`); the last L4 (5 Oct). **One agent claim was wrong and is corrected here:** the drive's 0.70 break-even is a setting read with a fallback, not a fixed literal (6.4).
- Sections 9 and 10 come from read-only queries of the ledger (`mode=ro`, `PRAGMA query_only=ON`), the bot's own 1-minute bar files (TSLA, SPY, QQQ) and today's recorded option book. The scripts are in the session's scratch folder; nothing was written under `~/.trading-bot`.
- Section 11 was compiled by a sixth agent from the build records, the reviews, `git log` and the bot log. I checked its go-live times against the boot lines of the log (each boot writes one "replayed ... fills from the ledger" line): they match, the agent giving each restart's start, 25 to 30 s before its boot line. The log also shows restarts inside the session on 19 Nov (10:29, 10:59, 12:01) and 20 Nov (13:46, 14:41).
- No `.env` or credential file was read. No setting, code or process was changed. No request was sent outside this machine.

**Limits of the figures.**
- "TSLA at the buy" in section 10 is the close of the 1-minute bar in which the buy happened, from the bar files. The direction used the last CLOSED bar before it, which is the figure in the order's own "why" sentence. The two can differ by a few cents.
- What-if figures are one-hour holds at the recorded bid, before fees, counted as independent windows. They are not the strategies' own exits.
- Per-day desk sums can differ by a row from earlier reviews (a plain and a mirror row tie on one key).
- Older orders (before 16 Nov) carry no "why" sentence or delta; the table says so.

**Not claimed.**
- Any edge for any strategy or any enhancement.
- That the trend-day pattern of section 12 will repeat: 12 days and 37 lots.
- That the shadow records say how a strategy would do with its own exits.
- That every gap has been found: this list holds what the code, the record and the reviews show today.

## 16. Everything made on Tue 24 Nov 2026

Times are Eastern, from the files' own stamps, the git log and the bot log.

| Time | What | Kind | Where | In one line |
|---|---|---|---|---|
| 02:19 to 03:19 | **Direction and rules review** (five research parts and an independent check) | research | `docs/research/direction-and-rules-review-2026-11-24.md`; **Appendix B** | Why the calls lost on 23 Nov: bought after the move; the "bullish" reading is one level against the open; no reading beats a coin on 40 sessions |
| 03:05:51 | **`long_term_stop_fraction` 0.20 to 0.15**, on his word of 03:04:26 ("Maybe let's have the stop loss of 15%, not 20%.") | settings row | settings table; CLAUDE.md LONG-TERM-STOP-15 | Live at the 06:00 boot; a trial for 24, 25 and 27 Nov; rollback `config_sync --set long_term_stop_fraction=0.2` |
| 03:xx to 06:46 | **Wave 5 built**: ten items, each with a research brief, tests first, an adversarial review, a fix round and an independent verifier; joined on `ll/p24-w5-join`; full suite on `680af31e`: 24,208 passed, 0 failed | code | branches `ll/p24-*`; CLAUDE.md wave-5 entries | The list is below |
| 04:52 | Docs commit `55bfcecc`: the 23 Nov day review, the direction review, the build plan brought up to date (sections A to E, A7 = today's list) | docs | `docs/PLAN-2026-11-20-EVENING-BUILD.md` section A7 | |
| 06:58 | **Long-term arms pre-registration** (wave 5 item 6) | protocol | `docs/research/long-term-arms-preregistration-2026-11-24.md` | Four comparison arms under one freeze (`@stop20`, `@one_lot`, `@stop25`, `@dte21`); two looks at the 30th and 60th paired session; pins placeholder until the pin step |
| 07:03:23 | **Wave 5 live**: restart while flat (PID 73928); sidecar 07:05 (PID 75410); rollback branch `ll/w5-rollback-1124`; docs commit `20529576` (07:07) | go-live | `docs/BUILD-STATUS.md` | Boot checks: 0 Traceback, 0 ERROR |
| 10:15 | **Hourly review HR1** of the validation board | check | build plan section A8 | 1 new red (V20-no-etf: the new SPY/QQQ files, a false red); 0 real defects; every wave-5 record confirmed live; host clock +0.015 s (fixed) |
| 13:25 | **Why Friday worked** | research | `docs/research/why-friday-worked-2026-11-24.md`; **Appendix A** | The changes did not cause the losses; the rule wins on one-way days |
| 13:30 to 14:05 | **This report** (sections 1 to 16) | research | `docs/research/strategies-full-report-2026-11-24.md` | |

**The ten wave-5 items (live from 07:03).** His approval: "I'm good with what all you suggested" (03:04:26) and "I want everything to be moved. And restarted before the market opens." (03:14:28); the readings are in CLAUDE.md's wave-5 paragraph.

| # | Item | What it does | Affects trading? |
|---|---|---|---|
| 1 | One give-back and one trend shadow record per `long_term` lot (F7) | a second lot no longer overwrites the first one's record; the trend shadow is priced only on a fresh bid | no (record) |
| 2 | Post-mortem clock (F6) | each fill is judged against a stamp of its own clock, so the cost split is no longer blank when the host clock is off | no (record) |
| 3 | Drive test variants record while the drive is refused (F8) | the N0, L1, L2 rows are written again (none since 29 Oct) | no (shadow) |
| 4 | Signal desk reading fates (F10) | every desk reading gets one recorded fate a day | no (record) |
| 5 | Entry record on each `long_term` buy (F5) | the gap, the minutes since the open, the TSLA move the target and stop need, the IV context, three other readings | no (record) |
| 6 | Registration prep | the arms pre-registration, `@stop20` and `@one_lot` seeds, the pin-step script | no (nothing registered) |
| 7 | Rule vocabulary 4 | 15- and 30-minute returns and the overnight gap as rule features | no (rule files only) |
| 8 | **Profit floor** | a lot that reached +10% is sold if it falls back to the price paid; no new `long_term` entry for 15 minutes after such a sale | **yes** (sells) |
| 9 | Texts F11 to F15 | the 401 text; a fair-price benchmark, the desk's two streams apart and the 15%-against-20% table in the daily review; the header chip | no (text, review) |
| 10 | SPY and QQQ market lane (F16) | one batched bars request a cycle, record only; nothing that trades reads it | no (data, record only) |

Not built: item 9 of the list (`macd_rsi` practice trades with a budget: the brief ended `confident: no`) and item 17 (`long_term` through the report windows: waits for his word).

**Waiting, today or tonight:** the final figures of 24 Nov after the 16:00 close (this report will be updated); the evening 15%-against-20% table; re-pointing the board checks; the market lane's file-size check; the registration (the pin step, then his `register`); the nightly loop (his two LaunchAgent commands); the daily review on his "run the checks".

## Appendix A. Why Friday worked (written 24 Nov 2026, 13:23 ET; copied in full from `docs/research/why-friday-worked-2026-11-24.md`)

### Why `long_term` made money on Friday and lost on Monday and today (24 Nov 2026)

Written Tue 24 Nov 2026, 13:23 ET (clock read with `date`). Research only: no code, setting or live process was changed.
Today's figures stop at about 13:21 ET. One lot is still open (18 Dec 415 call, bought 12:45 at $9.45, bid $8.80 at 13:21).

His question (24 Nov 2026, in chat): "Yesterday we made some changes. And so day before yesterday on Friday we made it was working good.
We didn't know, I don't know, but yesterday we was losing. Then we made some changes. So and we are losing again today. Can you try comparing
why it worked last week, why didn't it work yesterday and today?"

Data read: the ledger `~/.trading-bot/tbot.sqlite3` with `mode=ro` and `PRAGMA query_only=ON` (`trade_postmortem`, `order_events`,
`long_term_prediction`, `strategy_parameter_version`); the bot's 1-minute TSLA bars (`~/.trading-bot/bars/webull-<day>.jsonl`); today's recorded
option book (`~/.trading-bot/parquet/option_book/date=2026-11-24/`); `config_cache.json`; `git` on `6a426998` (Friday's code) and `680af31e` (today's code).
Labels: M measured, I inferred, O opinion. Under 30 independent observations every figure is "insufficient" (CLAUDE.md section 5).

#### 0. Short answer

1. **The changes did not cause the losses.** The part of `long_term` that decides "call or put" (`read_direction`) and the part that picks the
   contract (`pick_contract`) are the same code on Friday and today (identical source hash, M). The changes since Friday change how an order is
   priced and how a lot is sold, not which way the bot bets.
2. **Friday was a one-way day.** TSLA fell 6.59% from the open, steadily, all day (trend ratio 0.83). The bot buys puts when TSLA is below the
   open, so every put it bought kept going its way. 8 lots, 8 wins, +$768.94 (M).
3. **Monday was a gap, then flat.** TSLA opened +8.39%, ran 3.7% more in the first 8 minutes, and did nothing after 10:11. The bot bought calls
   after the move, at a high option price. 4 lots, 1 win, -$530.53 (M).
4. **Today is a whipsaw.** TSLA went up $6 in 6 minutes, down $14.59 to 11:41, and back up $9. Open to now: +0.11% (trend ratio 0.01). The bot
   bought a call near the top and puts near the bottom, and each time TSLA turned. 4 closed lots, 1 win, -$240.52, plus one open call (M).
5. **The pattern of the whole record is the same.** The strategy makes money on days when TSLA moves far in one direction and keeps going. It
   loses on gap-then-flat days and on choppy days (section 3). This is a property of the rule, not of a change. No reading tested so far can tell
   in the morning which kind of day it will be (`docs/research/direction-and-rules-review-2026-11-24.md`, R1).
6. **Today's new 15% stop did not cause today's loss.** On today's recorded prices the 15% stop lost about $80 less than a 20% stop
   (-$230 against -$310 before fees, section 4). The new profit floor never armed today. On Friday a 15% stop would have cost about $275 (the
   morning review's replay): a tighter stop helps on choppy days and hurts on trend days.

#### 1. What changed between Friday and today, and what each change did

| Change (live from) | What it changes | What it did on Mon 23 and Tue 24 Nov | Label |
|---|---|---|---|
| Direction reading and contract picker | Nothing: same code | Same bets as Friday's code would make | M (source hash `f6be619f406c` and `a1bcaf6ae360` on both commits) |
| Fresh price before each buy, one re-send (wave 3, from Sun 22 Nov) | The buy limit is struck from a price read seconds before the order | 9 of 9 entry orders filled at once (Thu and Fri: 15 of 39 filled, 24 cancelled). The bot now buys at the minute its signal says | M |
| R22, no call beside a held put and the reverse (wave 3) | Refuses an opposite-side buy | 1 refusal today (12:54 put); R14 and R15 refused the same pick anyway. No effect | M |
| Held read keeps trying (wave 4, from Mon 23 Nov) | A fresh price for a held lot more often | Lets the stop and the target act on time. It does not choose any trade | I |
| Exact target and stop edge (wave 2) | A bid exactly at the target or the stop sells one tick sooner | Its verifier found no recorded `long_term` lot that changes (4,028 bids); not checked for Mon and Tue | I |
| 15% stop (settings row, from 06:00 today) | Stop at -15% of the price paid, not -20% | Today: about $80 better than 20% (section 4) | M, hindsight |
| Profit floor (wave 5, from 07:04 today) | After +10%, sell at the price paid | Never armed today: no lot reached +10% without first reaching +15% | M |
| The other wave-5 items (records, market lane, reviews) | Record only | Nothing | M (each entry says record only) |

What I cannot measure: what Monday and today would have looked like with the old order pricing, where most orders were cancelled and the first
fill came minutes later. That needs a replay with a fill model, which does not exist. On a gap-then-flat day or a choppy day, a later fill gives a
different entry point, but there is no evidence that it gives a better one (I).

#### 2. The four days, side by side (M)

| | Thu 19 Nov | **Fri 20 Nov** | **Mon 23 Nov** | **Tue 24 Nov (to 13:21)** |
|---|---|---|---|---|
| TSLA gap at the open | +1.61% | -1.12% | **+8.39%** | -0.41% |
| TSLA open to close | -3.97% | **-6.59%** | +2.83% | +0.11% |
| Day's range | 5.8% | 8.0% | 5.8% | 3.8% |
| Trend ratio (open-to-close move / day's range) | 0.68 | **0.83** | 0.49 | **0.01** |
| Shape | Fell to 12:06, flat after | Fell all day | Rose in the first hour, flat after 10:11 | Up, down, up |
| Lots / wins | 7 / 4 | **8 / 8** | 4 / 1 | 4 / 1 (+1 open) |
| Net after fees | -$97.91 | **+$768.94** | -$530.53 | -$240.52 |
| TSLA move in the lot's favour 30 min after the buy (average a lot) | +$0.30 | **+$2.13** | +$1.77 | **-$0.31** |
| Post-mortem split: stock move / volatility / spread | -$139 / +$3 / -$150 | **+$713 / +$235 / -$240** | (1 lot complete; morning review: stock about -$157, volatility -$181 to -$216, spread -$140 to -$180) | -$152 / +$65 / -$138 |
| Entry orders filled / sent | 7 / 15 | 8 / 24 | 4 / 4 | 5 / 5 |

Notes:
- **Friday:** the put gains came from the stock move ($713) and from volatility, which rises when TSLA falls (+$235). Both helped puts on a
  down day. One lot came within $24 of the 20% stop and then won (the 20 Nov review): the day's real margin was thin (M).
- **Monday:** TSLA did move the calls' way within an hour (+$4.50 to +$6.54), about as far as on Friday. The lots still lost. The calls were
  bought at a high option price after the gap. Each needed about +$4.40 to +$5.55 of TSLA for its +15% target. The first lot was stopped
  14 minutes after the buy by a dip, before the rise. Lots 2 and 3 reached +11% and +12% and then fell to the stop (M; the morning review).
- **Today:** the four buys came after moves that then reversed: the 09:34 call at +0.99% from the open (TSLA peaked at 09:36), the 10:28 and
  11:37 puts at -1.80% and -1.99% (TSLA bottomed at 11:41). Only the 10:14 put caught a move (+$149.86 at its target, M).

#### 3. The whole record by day: the strategy wins on one-way days (M)

Lots counted on the day they closed. Before 19 Nov, lots were held overnight, so those days mix two sessions.

| Day | TSLA open to close | Trend ratio | Lots | Wins | Net |
|---|---|---|---|---|---|
| Wed 4 Nov | +1.42% | 0.33 | 2 | 1 | -$25.27 |
| Thu 5 Nov | -8.11% | 0.84 | 2 | 2 | +$324.72 |
| Fri 6 Nov | +2.67% | 0.57 | 1 | 1 | +$164.86 |
| Mon 9 Nov | +4.94% | 0.80 | 1 | 1 | +$224.86 |
| Tue 10 Nov | +2.49% | 0.97 | 2 | 0 | -$360.26 (2 lots from 9 Nov, held overnight) |
| Wed 11 Nov | +1.10% | 0.47 | 1 | 1 | +$394.86 (held overnight) |
| Thu 12 Nov | +3.01% | 0.72 | 3 | 3 | +$884.60 |
| Wed 18 Nov | -0.38% | 0.13 | 2 | 0 | -$540.26 (held overnight) |
| Thu 19 Nov | -3.97% | 0.68 | 7 | 4 | -$97.91 |
| **Fri 20 Nov** | **-6.59%** | **0.83** | **8** | **8** | **+$768.94** |
| **Mon 23 Nov** | +2.83% | 0.49 | 4 | 1 | **-$530.53** |
| **Tue 24 Nov** (to 13:21) | +0.11% | 0.01 | 4 | 1 | **-$240.52** |

- Days with a trend ratio of 0.57 or more and a range of 4% or more (5, 6, 9, 12, 19, 20 Nov): +$2,270.07 on 22 lots; 5 of the 6 days made
  money. 19 Nov is the exception: it fell 3.97%, but all of it by 12:06, and the afternoon lots lost (M for the sums; the grouping is mine, I).
- The other 6 days (4, 10, 11, 18, 23, 24 Nov): -$1,301.98 on 15 lots; 1 of the 6 made money (I; the overnight lots of 10, 11 and 18 Nov
  make the split rough).
- The same-day era (19 to 24 Nov, 23 lots so far): -$100.02. All of the profit came from Friday (M).
- 12 days and 37 lots are far under the floor of 30 independent windows: insufficient. This describes what happened. It is not proof of an edge
  on trend days (O: it is what a "buy in the direction of the move from the open" rule is expected to do).

#### 4. Today's lots replayed at a 15% and a 20% stop (M, hindsight, before fees)

Fresh recorded bids only (quote age 30 s or less), target +15%, sale at 15:40; today's book to 13:21.

| Lot | Paid | Best bid after the buy | 15% stop | 20% stop |
|---|---|---|---|---|
| 18 Dec 415 call, 09:34 | $10.00 | $10.60 at 09:37 | stop 10:07 at $8.20: -$180 | stop 10:11 at $7.95: -$205 |
| 18 Dec 350 put, 10:14 | $8.95 | $11.10 at 11:40 | target 10:28 at $10.50: +$155 | same: +$155 |
| 18 Dec 325 put, 10:28 | $5.60 | $5.85 at 11:43 | stop 12:40 at $4.75: -$85 | still open, bid $4.60: -$100 |
| 24 Dec 330 put, 11:37 | $8.00 | $7.75 at 11:37 | stop 12:12 at $6.80: -$120 | stop 12:40 at $6.40: -$160 |
| **Total** | | | **-$230** | **-$310** (one lot open) |

- The profit floor arms at +10%. No lot reached +10% except the 350 put, which reached its +15% target first, so the floor did nothing.
- With a 20% stop the 325 put would still be open at 12:45, and R22 would have refused the 12:45 call. That call is -$40 now (I).
- In stock terms today, a lot's +15% target needed about $4.90 to $6.89 of TSLA, and its 15% stop about $4.13 to $5.20 (from the new entry
  record, `meta.long_term.entry_record.needed`). The stop is nearer than the target. On a choppy day the stop is hit first more often (M for
  the figures; I for the effect).
- Three days of the 15% stop against 20% (morning replay for 19, 20 and 23 Nov; this file for today): Thu -$240, Fri -$275, Mon +$135,
  Tue about +$80. Better on the choppy days, worse on the trend days. Insufficient: the week's trial ends Fri 27 Nov 13:00 ET (his decision).

#### 5. What this means

1. The losses are the strategy meeting two days of the kind it loses on. Friday's profit and this week's losses are the same rule on different
   days (I).
2. The rule has one input for direction: is TSLA above or below today's open? It cannot tell a day that keeps going from a day that turns.
   The morning review found that no reading in the first 30 to 60 minutes predicts what TSLA does after minute 60, on 40 recorded sessions and
   1,743 tape sessions (M, from that review).
3. So a fix is not a matter of undoing a change. Undoing the 15% stop would have lost about $80 more today. Undoing the fresh-price entry would
   bring back the cancelled orders of last week, with no evidence that later fills are better.
4. What could reduce the damage on bad days, each a hypothesis that needs his word and a shadow test first (none is built, none is proposed as
   proven):
   - Stacking: on 23 Nov lot 3 was bought 7 minutes after lot 2 while lot 2 was open; today the 11:37 put was bought while the 10:28 put was open
     and losing. A rule of one open lot at a time (the arm `long_term@one_lot`, prepared last night for registration) tests this.
   - Re-entry right after a sale: today the 10:28 put was bought in the same minute the 10:14 put sold at its target, and lost $85.
   - The stop size: the week's 15% trial is running; its daily 15%-against-20% table is in the evening review.
   - A "stop for the day after 2 stops" rule: on the four same-day days it changes little. It would skip only 3 small closed lots (+$72.61 in
     all) and today's open 12:45 call (I).
5. The registration of the comparison arms (`@stop20`, `@one_lot`, `@stop25`, `@dte21`) and the nightly loop are what would give forward
   evidence on these questions. Both wait for his command tonight.

#### 6. Not claimed

- That any change would have made Monday or today profitable.
- That trend days can be found in advance. No tested reading does it.
- That Friday shows an edge: one day, 5 independent windows.
- That the 15% stop is better or worse: 2.5 sessions of a trial, by construction insufficient.
- That the old order pricing would have done better or worse on Monday and today: not measured.

## Appendix B. Direction and rules review (written 24 Nov 2026, 02:19 to 03:19 ET; copied in full from `docs/research/direction-and-rules-review-2026-11-24.md`)

### Why calls lost on an up day: the direction reading, every rule, and what to change (24 Nov 2026)

Research only. No code, setting, rule or live process is changed by this work. Every proposal waits for his word, one item at a time.

#### Live status (updated as each part lands; times read from the clock, Eastern)

| # | Part | Status | Started | ETA | Note |
|---|---|---|---|---|---|
| R1 | Every bullish/bearish reading: what it measures, what it said on 23 Nov, how often it is right | **done** | 02:23 | 02:54 | The buy signal is a level (above today's open), not a trend; no reading beats a coin on 40 sessions |
| R2 | The market against TSLA: was the market up, how TSLA follows it, what a market reading would cost to add | **done** | 02:23 | 02:44 | All of the market's gain was the gap: QQQ closed 0.75% below its open; TSLA rose 2.83% from its open |
| R3 | Why a right direction still lost money: option prices, IV, spread, contract choice, day type | **done** | 02:23 | 02:56 | The lots needed about +1.1% to +1.4% of TSLA after entry; TSLA gave at most +1.25% and then gave it back |
| R4 | Every rule of the four strategies, its evidence, and how each can be validated | **done** | 02:23 | 02:45 | Every rule has unit tests; none has a running forward money test (the nightly loop is not installed) |
| R5 | Outside evidence: gap days, IV after gaps, intraday trend signals, market data sources | **done** | 02:23 | 02:39 | 23 Nov was a market-wide rebound (S&P +4.73%, Nasdaq +6.51%); most of it was in the opening gap |
| V | Independent check of the report's numbers and proposals | **done** | 03:01 | 03:19 | 11 of 13 claims confirmed; the IV and spread split, the 10% arithmetic and the market reading corrected; a 15% stop replay added |
| F | Final report | **done** | 03:19 | 03:19 | This file |

#### His words (24 Nov 2026, 02:19:52 ET, copied from the session)

"Can you do a detailed research on what is going on? Because you're buying calls, but a market is going up, but the Tesla was not going up, right? This is one of the issue. I'm not able to understand what is exactly wrong with this thing, because market is going up, but we were not able to make money, right? So there are multiple things. So you have a thing which shows you it is bullish or bearish. Can you look into everything, and can you look into all the rules and how we can validate and how we can enhance those? And if we need something that need to be integrated, also do that research, do that end-to-end, make no mistake, and then suggest me what changes we have to make. In terms of code and everything, all the new features, and as well as strategies and rules. Make no mistakes."


#### 0. Short answer

1. **Why the paper calls lost on 23 Nov (-$530.53, 4 lots).** They were bought after the move was over. TSLA gapped +8.39% at the open and rose 3.7% more in 8 minutes. The 4 buys came at $387 to $389, about 65% to 72% of the way from the open to the day's high. After 10:11 TSLA went nowhere ($388.88 at 10:11, $388.48 at 15:40). Each lot needed about +$4.40 to +$5.40 of TSLA for its +15% target; TSLA gave at most +$4.85 and then gave it back. IV fell after each buy, and the spread cost about $140. (M; R1, R3, V)
2. **The "bullish" reading.** It is one number: is TSLA's last closed price at least 0.15% above today's 09:30 open? It is a level, not a direction of motion. After a large gap it stays "up" all day unless TSLA falls back 3% to 5%. On 23 Nov it read "up" on 230 of 230 recorded cycles. The header chip "drive up +x%" shows the same number. (M; R1, V C1)
3. **"The market went up, TSLA did not."** The data says the opposite inside the day. All of the market's gain was the opening gap: QQQ opened +7.81% and closed 0.75% below its open; SPY +5.00% and -0.28%. TSLA rose 2.83% from its open and led QQQ by 4.0 to 4.6 points at every snapshot from 10:02 to 15:01. The calls lost because the move was already spent, not because TSLA lagged the market. (M; R2, V C8)
4. **Other readings did turn away from "up"** (the chart gate, the 5-minute MACD, the trend check, the MACD/RSI rule), but `long_term` reads none of them. On 40 sessions none of them, and no simple alternative, beats a coin at 30 or 60 minutes. The live rule is right 50.4% of 30-minute windows (n=419). (M; R1, V C7)
5. **The economics.** The +15% target and the 20% stop need about the same stock move (about $5). The spread costs about 3.5% of the premium up front. A fair-price model gives about -$21 to -$30 a lot for this rule with no edge. The same-day era (19 lots, 3 sessions) made +$140.50, and all of it came from one trend day (20 Nov, +$768.94); the other 13 lots lost $628. (M and modelled; R3, V C10, C11)
6. **A data gap at the day's high.** The held price read got no price from 10:31:57 to 10:39:30 ET (read timeouts, HTTP 500, then HTTP 401), and TSLA made its high at 10:32 inside that gap. Lot 3's unseen peak may have reached its +15% target (a delta estimate, I); the bot could not sell on a price it never received. (M for the gap; I for the peak; V C3)
7. **Stops.** On the 18 same-day lots, replayed on recorded fresh bids: stop 20% +$751; stop 15% +$371; stop 10% +$176 (target 15% in each). 15% was better only on 23 Nov (+$135) and worse on 19 Nov (-$240) and 20 Nov (-$275). The operator chose 15% for this week on 24 Nov at 03:04:26 ET; it is set (section 6). (M, hindsight, before fees, insufficient; V C6, C6b)
8. **Validation.** Every rule has unit tests. None has a running forward money test: the nightly loop is not installed, no control rule is registered, and the daily review has never written a row. Without these, no idea gets forward evidence. (M; R4, V C9)
9. **Not claimed:** any edge; that any proposed rule would have made money beyond Monday; that 2.5 sessions of the 15% stop can show anything (insufficient by construction).

#### 1. What happened on Mon 23 Nov 2026 (M)

| Item | Value | Source |
|---|---|---|
| TSLA Friday close, Monday open | 345.82, 374.84 (+8.39%) | bot bars; public close 385.46 matches to the cent |
| TSLA high | 393.83 at 10:32 ET | bars |
| TSLA at 10:11 and 15:40 | 388.88 and 388.48 (bar opens) | bars |
| QQQ | +7.81% gap, -0.75% open to close, +7.00% close to close | stockanalysis.com, stocktitan.net (R2, V) |
| SPY | +5.00% gap, -0.28% open to close | same |
| Lot 1: 18 Dec 420C | 09:38 $9.85 -> stop 09:52 $7.70: -$215.13 | ledger |
| Lot 2: 11 Dec 420C | 10:04 $7.25 -> stop 12:49 $5.75: -$150.13 (best recorded bid +11.0%) | ledger |
| Lot 3: 11 Dec 415C | 10:11 $8.60 -> stop 13:36 $6.85: -$175.13 (best recorded bid +12.2%) | ledger |
| Lot 4: 18 Dec 415C | 13:38 $9.65 -> 15:40 sale $9.75: +$9.86 | ledger |
| Split of -$530.53 | stock about -$157; IV -$181 to -$216; spread and slip -$140 to -$180; time -$14 (the IV and spread parts depend on the entry quote used) | R3, V C4 |

#### 2. The gaps in `long_term`'s rules

| # | Gap | Evidence |
|---|---|---|
| G1 | "Up" means "above today's open", not "rising" | R1: 230 of 230 cycles "up"; flat after 10:11 |
| G2 | No check for buying late in a move | buys 65% to 72% of the way from the open to the high |
| G3 | No gap or market awareness | QQQ was below its own open at every buy (R2) |
| G4 | No check of the option price | window IV above every earlier recorded session at that clock (R3); IV fell after each buy |
| G5 | Stacking on one signal | lot 3 bought 7 minutes after lot 2 while lot 2 was open; R22 blocks only the opposite side |
| G6 | No pause after a stop | lot 4 bought 2 minutes after lot 3's stop |
| G7 | No profit protection | lots 2 and 3 reached +11% and +12% and ended at the -20% stop |
| G8 | Target and stop of equal size in stock terms; the spread up front | R3 section 6.1 |
| G9 | Blind minutes on the held read during a Webull 401/500 spell | V C3: no price 10:31:57 to 10:39:30 |

What the evidence says about fixing them (R1, R2, R3, V; LEDGER and dead-families): G1 and G2 sit in the dead families `direction_filters_on_tape` and `price_bar_regime_classifiers` (0 of 11 signals on 1,173 sessions; the extension cap tested worse in 8 of 9 sets). G3: a QQQ-from-open reading leans 52% to 56% right at 30 minutes on 28 sessions, post hoc and not established (V corrected R2's "no prediction"). G4: IV level did not separate winners from losers on the lots. No reading in the first 30 or 60 minutes predicts what TSLA does after minute 60 (1,743 tape sessions, Holm p 1.0). So no gap has a measured fix; each candidate is a hypothesis.

#### 3. The readings in the bot (R1)

| Reading | What it measures | Acts or records | On 23 Nov |
|---|---|---|---|
| `long_term` `read_direction` | last closed close vs the 09:30 open, at least 0.15% | **acts** (paper buys) | up on every cycle |
| opening drive chart gate | 5-min MACD histogram not shrinking, close vs EMA20, RSI not exhausted | records (mode `record`) | pass at lot 1; veto at lots 2, 3, 4; 203 of 235 reads were vetoes |
| 5-min MACD/RSI rule | RSI extremes plus a histogram turn | shadow | PUT signals at 10:00 and 10:10 |
| desk mean reversion | RSI bands | shadow | "down" 75 times from 09:35 to 12:29 |
| Donchian trend, regime | 10-bar channel; momentum regime | records / exit shadow | down at lot 4 |
| header chip "drive up +x%" | the same move from the open | display | showed "up" all day |

#### 4. What is not a fix (already tested or dead)

Stop 10% (-$1,094 on 20 days; -$575 on 18 lots), the +13% to +18% band, an early sale near +10% or a give-back (Q12, held), waiting after the open, one entry a day, an extension cap, skipping gap days, the chart-gate veto on paper, a different contract (R3: alternatives had the same sign on 12 of 12 lots), longer or in-the-money contracts, and wider MACD/RSI lines (since the 18 Nov loosening 3 of 11 signals were right, against 8 of 12 before). See `docs/research/day-review-2026-11-23.md` section 6.3.

#### 5. What changes, as approved on 24 Nov 2026 (the build plan, section A7)

Paper (`long_term`): (1) the stop 15% for this week (done 03:05:51 ET); (2) a profit floor (arm +10%, sell at the price paid), research and replay running, live only when every gate passes. Records (bot code, no decision change): the entry record with the gap, the climb already made, the move needed, the IV against the same clock, the other readings; the post-mortem fix; one give-back and trend record per lot; the drive arms while refused; the `macd_rsi` priced what-if rows; the desk's silent readings; the 401 text; SPY and QQQ recorded (no trading; VIX stays held, Q4). Reports: the fair-price benchmark; desk plain and mirror apart; the daily 15% against 20% table. Page: the chip says "above today's open". Shadow tests, one field each against the current rule: `@stop20`, one open lot, a pause after a stop, `@floor_ride`, `@dte21`, trend agrees, market agrees, skip expensive options, the stop on the mid, `macd_rsi` default lines, the drive's ADX and fade, and chain-derived direction. **Arms that use price-bar features (trend agrees, gap) are in dead families: each needs a stated reason in its rule file; his words of 24 Nov are that reason, a hypothesis acted on by decision.** Nothing touches a held row (20, 46, 49, Q12, Q4, 52, PAPER-2).

#### 6. The 15% stop (set 24 Nov 2026, 03:05:51 ET)

One settings row, `long_term_stop_fraction` 0.15 (was 0.2), read back; `long_term` parameter version 4; loaded at the 06:00 restart. A 15% stop fires on a TSLA fall of about $3.4 to $4.0 for these calls (IV flat), against about $4.8 to $5.7 at 20%. The replay of the same-day lots favours 20% (section 0, item 7). Rollback: `config_sync --set long_term_stop_fraction=0.2`, then a restart. Side effects: a WARNING line on each settings refresh; never run a bare `config_sync --apply` (it would delete the row). Dated entry: CLAUDE.md, LONG-TERM-STOP-15.

#### 7. Sources

Digests (local, scratch): R1 direction readings, R2 market, R3 option economics, R4 rules and validation, R5 outside evidence, V the checker: `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/research-1124/digests/`. Ledger copy of 23 Nov 16:39:53 ET. CLAUDE.md, LEDGER-what-has-been-tried.md, dead-families.json.

#### 8. Not verified

The unseen peak of lot 3 (no price exists). R5's news causes for the market rebound (outside sources, not checked by the checker). The fair-price model is a model (its time convention moves each cell by up to about $15). The 15% replay uses about one book snapshot a minute; the real stop reads 5-second ticks.



--------------------------------------

fixes that needed to be done:
Trading Bot — Complete Gap Register and Resolutions (24 Nov 2026)
24 Nov 2026 · @wybe
How to use this document (for Claude Code)
1.  Read sections 0, 9, 12 and 13 first. Sections A-H are the register; 11 is the per-trade evidence; 10 is what is unverified.
2.  Work in the order of section 9 and the phases of 13.3. Do not start a phase until the previous gate passes.
3.  Anything tagged FIX may be built and shipped at the next Sunday restart after the full suite passes. Anything tagged ARM is registered against the control and never touches paper until 30 paired sessions pass the rule in section 9. Anything tagged DECIDE waits for the operator's written one-line approval naming the setting and value. RETIRE means remove.
4.  Before building, close the V items in section 10 by reading the code and ledger; if a C claim turns out wrong, correct the row and say so in the commit.
5.  Every number shown on a page or in a review carries n and a standard error. No post-hoc splits.
6.  Never two live changes in one restart. Never a paper change without a written decision rule dated before the data.
7.  The backtester (13.4) is the only thing that may set enabled in the edge ledger. Not a review, not a chat, not a bandit, not an RL policy.
8.  If the Phase 1 gate says no cell has a positive lower bound, the correct build is the shares/index track, not a new filter on long_term.
Decisions only the operator can make (collected from every DECIDE row)
#
Decision
Default if no answer
Row
1
Install the nightly loop and register the control and arms tonight
nothing runs; no evidence accrues
E1
2
R17 narrowed to the 2-day report window now; Q4 date confirmed by hand 2-4 Jan
bot stops 30 Dec and everything is refused from 27 Jan
G1
3
Daily stop count (3 stops = done) on paper, reversing the 18 Nov "never stop"
unbounded bad days; record not measurable
C4, R-E
4
One paper change per week, Sunday restart, pre-registered
confounded changes continue
E4, E5, H1
5
Keep 15% as the control and run @stop20 as an arm, rather than deciding Friday
a 4-day coin flip decides a rule
E6
6
Hold horizon for long_term: 1 hour, to close, or last 30 min
DTE and target stay mismatched
B11
7
Drop opening_drive (same bet as long_term) or keep it as the shadow control
two names, one bet
F14
8
Approve the Phase 1 backtester and the Phase 2 constituent data pull (Webull non-display bars)
no gate can be judged
13.3
9
Accept that if Phase 1 says no, paper moves to the shares/index track
long_term keeps trading a measured-negative trade
13.5
10
Approve the premium-selling research track as a separate family
the only documented options edge stays unused
13.3 Phase 5
11
Accept this as the rule: "flat by evidence" is a trade; the bot does not have to trade every day
"make it trade" keeps generating cost, not data
13.6, H3
0. Read this first
Source. docs/research/strategies-full-report-2026-11-24.md (the 24 Nov full report) and its two appendices. Nothing below was verified against the code or the ledger by me; every claim is traceable to a section of that report or to arithmetic on its numbers. Items that need the code or ledger are marked V.
Confidence legend. C = certain from the report's own measurements. H = high confidence (arithmetic/logic on report data). V = needs code or ledger to verify. $ = direct P&L effect.
Resolution legend. FIX = mechanical, no evidence needed, do it. ARM = hypothesis; register against the control, 30 paired sessions before it touches paper. DECIDE = operator's call. RETIRE = stop doing it.
What is certain and what is not
Claim
Confidence
Basis
Why it lost: the signal is a level with no measured edge and the trade is negative-EV by construction
~100%
50.4% right, n=419; 0 of 11 filters on 1,173 sessions; fair-price -$21 to -$30 per lot; stop nearer than target in stock terms
This register is complete
No
Complete against the report only. The report was written by the agents that built the system
Any fix will make money
Never 100%, for anyone
Forward-test question. Needs 30+ paired sessions per arm. The nightly loop is not installed
Why it was losing money
1.  The direction rule is a coin flip. It asks only whether TSLA is 0.15% ($0.57) above or below the 09:30 open. That is where price is, not where it is going. Right 50.4% of 30-minute windows (n=419). It buys calls after a rise and puts after a fall, so it always enters late. Monday: gap +8.4%, flat after 10:11, rule read "up" 230/230 cycles, 4 calls at the top, -$531. Tuesday: up-down-up, call 2 minutes before the high, puts near the low, -$241. Friday won (+$769) only because TSLA fell 6.6% in a straight line.
2.  Every trade starts in a hole. Bought at the ask, judged on the bid; spread up to 3.75% of premium. Target needs $4.90-$6.89 of TSLA; stop needs $4.13-$5.20. With a 50% signal the stop is hit first more often. Fair-price model: -$21 to -$30 per lot with zero edge. 37 lots x -$25 = about -$925 expected; actual +$968 is within one standard error (about $970) of zero. Same-day era: 23 lots, -$100, all profit from one day.
3.  Wrong instrument for the hold. 28-DTE, 0.35-delta contract held for hours: a month of IV and theta paid for a 1-hour bet. Monday IV collapse alone: -$181 to -$216 of the -$531.
4.  Each mistake is multiplied. One new lot per cycle while the sign holds; no pause after a stop; re-buy 5 s after a sale. One wrong read became 3 losing calls Monday and 2 losing puts Tuesday.
5.  Nothing was learning. Three shadow strategies cannot produce evidence; no forward test runs; what-if grades use a different exit than the live one. Six days of changes fixed data plumbing (which worked) and never touched the signal.
One line: it pays 3-4% friction per trade to bet on a 50/50 direction call with a stop closer than the target, and wins only on days the market moves in a straight line.
A. Signal (decides the sign of P&L)
#
Gap
Evidence
Conf
Resolution
Type
A1
Direction = sign of (last closed close - 09:30 open), threshold 0.15%. A level, not a trend; cannot tell a day that keeps going from one that turns
Report 5.2; 23 Nov "up" 230/230 cycles; 24 Nov 4 flips
C $
Backtest first (1,743 tape sessions, option model, fees): level-vs-open vs opening-range breakout (15/30 min) vs VWAP side vs QQQ-relative vs do-nothing. Ship nothing until one beats do-nothing after costs, n >= 30 sessions. If none does: retire options on this signal
ARM / DECIDE
A2
0.15% of $380 = $0.57, less than one minute's noise; the sign is "on" within minutes on any day
5.2; 12.1 "crossed in minutes on almost any day"
H $
Make the threshold a setting; backtest 0.5%, 1.0%, ATR-scaled
ARM
A3
The "open" is the 09:30 bar's first print, off the vendor open by $0.11-$0.69 against a $1.10 trigger: half the trigger is noise
6.8 item 2
C
Anchor on the exchange official open (or 1-min VWAP of the 09:30 bar)
FIX
A4
After a gap the sign never flips; on chop it flips 4x
23 Nov; 24 Nov
C $
Same as A1
-
A5
No "late in the move" check: buys at 65-72% of open-to-high; 24 Nov call 2 min before the high
App. B G2
C $
Extension cap already tested worse in 8 of 9 sets: do not rebuild it; retire A1 instead
RETIRE
A6
No market (SPY/QQQ) or gap input; market lane records only
13 A3
C
QQQ-agrees arm only. 52-56% on 28 sessions is post hoc, not evidence
ARM
A7
No IV/option-price check at entry; IV fell after every Monday buy
App. B G4
C $
Refuse entry when IV rank > X; arm using the entry record now stored
ARM
A8
Direction recomputed every cycle: the sign can flip during a lot's life and buy the other side next cycle
5.2
C
Lock the sign at entry for the lot's life; the live sign gates new entries only
FIX
A9
One missing 09:30 bar disables the whole day
5.10 item 2
C
Fall back to the official open
FIX
A10
At 09:31 the "move" is the first candle's own body
5.10 item 2
C
No entry before 09:45 (>= 15 final bars)
FIX
A11
Threshold, window and age limit are constants, not settings; the module header says UNPROVEN
5.2
C
Move to settings so arms can vary them
FIX
A12
Already measured dead end: no first-hour reading predicts after minute 60 (1,743 tape sessions, Holm p=1.0); dead families 0 of 11 signals on 1,173 sessions
App. B section 2
C
Accept it or change the horizon/instrument. Do not keep adding price-bar filters
DECIDE
B. Trade construction (decides the EV given the signal)
#
Gap
Evidence
Conf
Resolution
Type
B1
Bought at ask, judged on bid; spread up to 3.75% of premium up front (R6 line = 15%/4)
5.10 item 5; 4.2
C $
Judge target and stop on mid; tighten R3 spread cap to 2% of mid for long_term
FIX + ARM
B2
Target needs $4.90-$6.89 of TSLA, stop $4.13-$5.20: P(stop first) about 55-58% under a random walk
24 Nov entry records
C $
Set stop and target in stock-move terms (equal $ distance), not % of premium
ARM
B3
Required win rate 54% at avg win $147 / avg loss $173; the signal gives about 50%
9.2
C $
Follows from A1 + B1
-
B4
28-DTE, delta 0.35 contract for a < 1-day hold: a month of IV and theta for an hour
5.10 item 4; A10
C $
Arms: @dte21 (prepared), @dte7, @dte2. Also an arm on TSLA shares (or TSLL) with the same signal, to isolate signal from option friction
ARM
B5
Fair-price model: -$21 to -$30 per lot with zero edge
App. B 0.5
C $
Not a rule fix; it is the sum of A1 + B1 + B4
-
B6
15% stop on a low-gamma contract = about $4 of TSLA; TSLA 1-hour 1-sigma is about $2.5-$3: stops hit by noise
App. B section 6
H $
Wider stop in stock terms, or shorter DTE (higher gamma)
ARM
B7
Stop offered 3 ticks under the bid, not must-fill; checked once a cycle on a bid up to 30 s old; overshoot to -29% / -33% seen
5.7; 18 Nov
C $
Stop and session-end become must-fill (6 ticks, then the 5%-per-cycle ladder to 50%)
FIX
B8
Exits decided about once a minute; the 5 s held-watch only publishes to the page
5.7
C $
Let the 5 s watch act for stop, target and floor (it already has the price)
FIX
B9
Profit floor (24 Nov) sells at or under price paid, 3 ticks under, not must-fill: turns +10% winners into scratches; untested; went live the same morning as the 15% stop (confounded)
5.7 rung 7a; 11A
H $
Freeze as-is this week; then register @floor_ride vs @no_floor as a proper arm
ARM
B10
Same-day sale with no fresh bid holds: a lot can pass the bell
5.10 item 13
C
Session-end fires on the last known bid at 15:50 regardless of age
FIX
B11
15:40 time exit on a 28-day instrument: no stated thesis for holding to 15:40 vs 1 hour
5.1
H
Define the hold horizon explicitly, then pick DTE to match
DECIDE
B12
Floor retry can be sent below price paid
5.7
C
Floor retry floors at paid - 1 tick
FIX
B13
Picker ranks on DTE nearest 28 then delta nearest 0.35; spread, OI and IV do not rank
5.3
C
Rank by (spread/mid) and IV rank after the DTE filter
ARM
C. Sizing, stacking and risk
#
Gap
Evidence
Conf
Resolution
Type
C1
Same-side stacking: one new lot per cycle while the sign holds, bounded only by R20/R21/R15/cash
5.4; 23 Nov lot 3 bought 7 min after lot 2
C $
@one_lot: one open long_term lot at a time. Strongest candidate arm
ARM
C2
No pause after a stop (only that contract cools off 1 h)
23 Nov lot 4 bought 2 min after lot 3's stop
C $
15-min no-entry after any long_term exit (generalize the floor-pause code)
FIX
C3
Re-buy 5 s after a target sale (profit cool-off is per contract)
24 Nov 10:28:15, -$85.12
C $
Same as C2
FIX
C4
No loss halt on paper: worst day about 10 fills x $900
4.3 (operator decision 18 Nov)
C
3 stops in a day = done for the day, paper included. Not for safety: for measurability (one 10-stop day swamps 30 sessions of evidence)
DECIDE
C5
R7 (friction budget) off for long_term
4.1
C
Leave off if C4 is adopted
-
C6
$2,000 float vs $1,000 contracts: R14/R15 refuse 85-95% of cycles; picker returns one pick, usually refused
24 Nov R15 158 / R14 141 of 186
C
Gate-first picker: run R6/R9/R14/R15/R21 inside pick_contract and return the best allowed contract
FIX
C7
R22 blocks the opposite side only while a lot is held; after a stop the flipped sign can buy the other side next cycle
4.1
C $
Covered by C2
FIX
C8
5 operator manual Sells (+$334) sit inside the 37-lot record
9.2
C
Tag and exclude operator_manual from every strategy evaluation
FIX
C9
Sandbox fills: 9 of 9 entries filled instantly at the ask; live markets will not; stop offers 3 ticks under will not always fill
5.6
H $
Fill model in all grades: entry ask + 1 tick, exit bid - 3 ticks, 50% of at-the-touch limits cancelled
FIX
C10
Capability L3 halves size, but long_term buys 1 contract so the ladder cannot reduce it; L2 stops it outright
3.7
C
Accept, or give long_term a 0-size at L3 when D6 is fixed
DECIDE
D. Data and infrastructure
#
Gap
Evidence
Conf
Resolution
Type
D1
Under 90% hot coverage the whole book is refused
3.9 item 2; 17 Nov 22 of 390 min
C
Serve the partial book for held contracts; refuse only new entries
FIX
D2
One 401 or 429 opens the shared breaker for 900 s; 34 blind minutes at Monday's high
23 Nov 10:32
C $
401: retry once after 5 s, then 60 s. 429: honour Retry-After, else 60 s. Never 900 s for the held read
FIX
D3
No total wall on a chain read (103.9 s seen; F-N4 cut)
3.9 item 1
C
Rebuild F-N4 step 2: hard 12 s wall on the dispatcher
FIX
D4
Warm rows exceed R9's 300 s (p90 318-487 s)
3.9 item 3
C
Keep warm rows at most 300 s; drop the 900 s carry for long_term's window
FIX
D5
Entry read cannot rescue a stale row: it runs after the rules
3.9 item 4
C
Run the entry read before R9
FIX
D6
Capability stuck at L3 since 5 Oct because of news/NHTSA feeds that choose nothing on paper
3.7
C
Drop non-deciding feeds from the ladder on paper
FIX
D7
One spot source (Pyth 403)
3.6
C
Add the Webull stock quote as a second spot source
FIX
D8
Open interest is T-1
3.9 item 10
C
Accept; note it in R3's threshold
-
D9
R9 spot-lag half can never fire
3.9 item 11
C
Remove or re-point at the stock print
FIX
D10
Vendor rate limit unknown; cap 240/min is a guess
3.9 item 8
C
Measure 429 rate per request rate; set cap from data
FIX
D11
Host clock drifted 7.9 s (fixed by hand 24 Nov); nothing watches for recurrence
13 D5
H
Boot check: refuse to trade if sntp offset > 1 s; hourly alarm
FIX
D12
13:08:48 sandbox reconcile timeout unexplained
11, 24 Nov
V
Read the log
V
D13
10:09 entry read for the 18 Dec 330 put with no order; outcome unknown
11, 24 Nov
V
Query order_events + log
V
D14
Profit-floor peak lost at restart (lot is "not armed" until +10% is seen again)
5.9
C
Persist the peak per lot in the ledger
FIX
D15
Settings: Postgres first, local cache fallback: split-brain if Postgres is down at boot
3.8
V
Boot line names the source; alarm on fallback
V
D16
Launchd 06:00 restart plist not verified; 21 Nov the 06:00 restart did not happen (host asleep)
3.1; 11 (21 Nov)
V
Verify the plist; alarm if no boot by 06:05
V
D17
Earnings calendar: Q4 2026 row unconfirmed; CPI/jobs rows end 10/4 Dec
3.6
C
See G1, G3
-
E. Measurement and learning (why nothing can improve)
#
Gap
Evidence
Conf
Resolution
Type
E1
No forward test runs: nightly loop not installed, no control or arm registered, daily review never wrote a row
13 E3; 14 item 1
C
Tonight: pin step, operator register, the two LaunchAgent commands. Highest-value single action
DECIDE (operator runs it)
E2
What-if grades are a flat 1-hour hold at the bid, before fees, no stop or target. Every shadow number in the report measures a strategy nobody runs
6.5 C, 7.4, 8.4
C
Grade every what-if with the strategy's own ladder + fill model + fees; re-grade history
FIX
E3
No fee or slippage model anywhere in shadow
9
C
Part of E2
FIX
E4
Three long_term parameter versions in 5 days (19, 22, 24 Nov): days are not comparable
13 E4
C
One paper change per week, pre-registered; changes land only at the Sunday restart
DECIDE
E5
15% stop and profit floor went live the same morning: confounded
11 (24 Nov)
C
Never two live changes in one restart
DECIDE
E6
15% vs 20% stop: 2-2 on 4 days; cannot resolve by Friday
11A
C
Do not decide Friday. Keep 15% as control, register @stop20, 30 sessions
DECIDE
E7
+$968 all-time is about 1 standard error (about $970) from zero
9.2 (avg abs P&L about $160, n=37)
H
Show P&L with SE and n on every page and review
FIX
E8
The trend-day split (6 vs 6) was chosen after seeing results
App. A section 3 (admitted)
C
Ban unregistered splits from reviews; pre-register any day-type classifier
FIX
E9
Shadow rows are strongly correlated (drive fires every cycle); rows are not windows
6.8 item 1
C
Enforce the re-fire gap in shadow; grade windows only (already done)
FIX
E10
Lenient macd_rsi rows (18 Nov) made it worse: 8 of 12 right before, 6 of 16 after
9.3
C
Revert the six rows to defaults
FIX (shadow)
E11
The 44.3 vs 45 change touched 0 of 23 signals
11A
C
Nothing; evidence that "change something" is not a method
-
E12
Drive gate reads only real fills, so it can never earn back; its prior spans two rule changes
6.4, 6.8 item 14
C
Reset the drive's record at the next rule version; let correctly graded what-if windows count toward earn-back
FIX
E13
37% of desk what-if rows lost to key collisions before the attribution table; not re-measured
8.8 item 11
V
Re-measure since the fix
V
E14
lessons.json judges today's rule on October records
6.4
C
Version the learning record with the rule version (archive exists; use it)
FIX
E15
Tuner reads one-hour grades, so it tunes toward the wrong strategy
5.10 item 15
C
Part of E2; tuner reads the re-graded rows only
FIX
E16
long_term_prediction grades (one-hour) say allowed picks lost -$671 and refused picks lost -$120: the "refusals helped" reading is an artifact of the wrong grade
9.2
H
Part of E2
FIX
F. Shadow strategies (four strategies; one trades, three produce nothing)
#
Gap
Evidence
Conf
Resolution
Type
F1
signal_desk can never clear the 0.33 acting bar: chart cap 0.264, contract score bounded at 0.276
8.3
C
Raise the chart cap to >= 0.40, or lower the shadow acting bar to 0.20
FIX
F2
The chart has no "down" leg: conviction, momentum, negative_gamma can only say "up"
8.8 item 2
C
Give Regime.direction a down branch (FALLING + OVERSOLD)
FIX
F3
Three of five desk signals share one trigger (RSI >= 70 + rising histogram)
8.8 item 3
C
Drop two or make them distinct
FIX
F4
mean_reversion at RSI 45/55 is almost always on; plain -$385 (17 windows), mirror +$299 (12): the strategy is the inverse of itself
9.3
C
Revert bands to 30/70. If the mirror keeps beating plain after 30 windows, that is a trend signal: register it as one
FIX / ARM
F5
macd_rsi R6 uses the global $12 tier: 3-cent spread cap, 16 of 30 signals no-contract
7.2
C
R6 reads the strategy's own $30 target
FIX
F6
macd_rsi indicator exit never helps a loser
7.3
C
Allow the indicator exit below price paid (it is a stop by another name)
ARM
F7
macd_rsi shadow caps are dead: one signal re-proposed every cycle inside its 300 s
7.1
C
Caps read the shadow log, not only real fills
FIX
F8
opening_drive ladder is lopsided (+$12 or 4% vs -25%): needs 68-81% wins
6.8 item 5
C
Symmetric ladder (-12% / +12%) as an arm
ARM
F9
Drive re-fire limits inert in shadow
6.8 item 1
C
Enforce in shadow
FIX
F10
What-if rows run no risk rule (all three)
6.8 item 9, 8.8 item 8
C
Run R3, R9, R17 on what-if rows
FIX
F11
Drive half-day window not tied to the 13:00 close; a what-if inside the flatten is graded at once
6.8 item 12
C
Tie the window end to the exchange close. Before Fri 27 Nov
FIX
F12
learned_15m has no stop; its own label says it loses since 2023
7.5, 7.6 item 9
C
Retire the profile
RETIRE
F13
macd_rsi is a reversal rule (buys dips in a falling histogram): 0 of 5 right on the 20 Nov trend day. The literature finds end-of-day reversal in single stocks but not mid-day reversal
10A, 20 Nov; see section 10
C
Test it only in the last hour, or retire
ARM
F14
opening_drive shares long_term's direction rule: two strategies, one bet
12.2
C
Keep one; the drive adds no information
DECIDE
G. Time bombs (dated)
#
Gap
Fires
Conf
Resolution
Type
G1
R17: no long_term entry 30 Dec 2026 to 22 Jan 2027 (a 28-day pick spans the Q4 report); every contract refused from 27 Jan 2027 16:05 unless the Q4 date is hand-confirmed
30 Dec; 27 Jan
C
Now: R17 refuses only the 2-day report window on paper, not every spanning contract. Jan 2-4: confirm the Q4 date from Tesla IR and set the row
DECIDE now
G2
A bare config_sync --apply deletes the 0.15 stop row
any sync
C
Put 0.15 in DEFAULTS so sync is idempotent; or pin the row
FIX
G3
CPI calendar ends 10 Dec, jobs 4 Dec (alarm, not refusal)
4 Dec
C
Load the 2027 rows
FIX
G4
Fri 27 Nov half day: drive window not tied to the 13:00 close; long_term cut-offs 12:29/12:40 unverified in a dry run
27 Nov
C
F11 + dry-run the early-close path Thursday night
FIX
G5
Text drift: stop 0.25 (docs) / 0.20 (default) / 0.15 (live); macd-rsi.md window, stages, fires; signal_desk.py header
now
C
Doc sweep; add a test that docs match live settings
FIX
G6
Last capability L4 was 5 Oct; the 23 Nov review said 10 Nov. Reviews are being written from memory, not the table
now
C
Reviews query the table
FIX
G7
Paper account cash ($3,149) vs stated float ($2,000) vs capital setting (1,000): three numbers for one thing
now
V
One source of truth for float; R21/R15 read it
V
G8
Webull production market-data limit raised 60 to 300 per 60 s per endpoint on 17 Oct 2026 (vendor changelog); the bot's 240 cap and shared breaker were set when the vendor rate limit was "not known"
now
C (vendor docs)
Set the cap per endpoint from the published table; keep a 20% margin; stop sharing one breaker across endpoints (limits are per endpoint). Note the vendor warns repeated 429s can cause temporary IP blocking: a candidate cause for the 401 spells (V)
FIX
H. Process
#
Gap
Resolution
H1
5 code waves and 24,208 unit tests in 6 days; 0 money tests
Rule: no paper change without (a) a registered arm, (b) 30 paired sessions, (c) a decision rule written before the data
H2
Rule decisions at 02:00-03:00 under "make no mistakes"
Decisions in a written weekly review, daytime, with the numbers in front of you
H3
"Make it trade" and "never stop trading" conflict with learning: a trade is data only if it is graded correctly (E2); otherwise it is cost
Fewer, correctly graded trades beat more trades
H4
"If a rule is working, never mess it" cannot be applied: nothing has enough data to be called working
Define "working" as a number: n >= 30 windows, lower confidence bound > 0 after fees
H5
Five research agents wrote the report; one agent claim was wrong (the drive break-even). The system reviews itself
An independent verifier on every review, with repo access and no stake in the build
H6
Operator instructions are read from chat transcripts ("can you push the long term changes for paper aswell?" read as approval of two items)
Every paper change has a written one-line approval naming the setting and value
9. Order of execution and the evidence rule
The evidence rule (applies to every ARM)
1.  Control = the live rule, frozen. Arm = one change. Same signal, same sessions, paired.
2.  Decision rule written before the data: keep the arm if, after 30 paired sessions, its mean paired difference after fees is positive and its 90% lower bound is above zero. Kill it otherwise. No peeking before session 30 except one look at 15 for a safety stop.
3.  One paper change per week; changes land only at the Sunday restart; never two in one restart.
4.  Manual Sells excluded from every comparison.
5.  At about one session a day, each question costs about 6 weeks. That is the real constraint; no document shortens it.
Tonight (24 Nov)
Step
Items
Touches paper?
1
E1: pin step, operator register, two LaunchAgent commands
no
2
G1: R17 narrowed to the report window; G2: pin the 0.15 row; G3: 2027 calendar rows
G1 yes (refusal only)
3
F11/G4: drive window tied to the exchange close; dry-run the early-close path
no
4
E10: revert the six lenient macd_rsi rows
shadow only
This week (code; no new paper rule beyond one)
Step
Items
5
E2/E3/C9: re-grade every what-if with the real ladder, fees, fill model; re-grade history
6
B7/B8/B10: must-fill stop and session-end; the 5 s watch acts; session-end fires on the last known bid
7
C2/C3/C7: 15-min no-entry after any long_term exit. This is the week's one paper change. Register it as an arm first if you prefer; otherwise ship it Sunday with a written decision rule
8
D1-D7, D9-D11, D14, G8: data fixes, breaker per endpoint, clock check
9
F1/F2/F5/F7/F9/F10: unblock the three shadow strategies so they produce correctly graded evidence
10
C6: gate-first picker; C8: tag manual Sells; E7/E8: SE and n on every page
Next 2 weeks
Step
Items
11
The backtest (A1/A2/B4): 1,743 tape sessions, option model, fees, fill model. Candidates: level-vs-open (current), opening-range breakout 5/15/30 min, VWAP side, QQQ-relative, first-half-hour sign held to the last half-hour only (the one pattern with published support), do-nothing. Horizon: 1 h, to close, last 30 min. Instrument: options at 2/7/21/28 DTE, and shares. This decides whether long_term keeps trading options at all
12
B1/B2/B13: stop and target in stock terms; rank picks by spread and IV rank. Arms
Then, one arm at a time, 30 sessions each
@one_lot (C1) -> @dte7 (B4) -> stock-terms stop/target (B2) -> @stop20 (E6) -> @floor_ride vs @no_floor (B9) -> QQQ-agrees (A6) -> IV-rank gate (A7).
What is NOT a fix (already tested, do not rebuild)
10% stop (-$1,094 on 20 days); +13% to +18% target band; waiting after the open; one entry a day; extension cap (worse in 8 of 9 sets); skipping gap days; chart-gate veto on paper; longer or in-the-money contracts; wider MACD/RSI lines.
10. Outside evidence, and what is not verified
Outside evidence (checked 24 Nov 2026)
Finding
Source
What it means for this bot
Market-level intraday momentum exists: the first half-hour return (measured from the previous close, so including the overnight gap) predicts the last half-hour return of SPY; predictive R-squared about 1.6%; stronger on high-volatility days
Gao, Han, Li, Zhou, Market Intraday Momentum, J. Financial Economics 2018
The only published intraday-continuation pattern is: first 30 min (gap included) -> last 30 min, at the index level. The bot (a) excludes the gap, (b) trades a single stock, (c) enters any minute from 09:31 to 15:29 and (d) holds about 1 hour mid-day. None of those four matches the published effect. A 1.6% R-squared is also far too small to pay a 3-4% option spread
Individual stocks show end-of-day reversal, opposite to the index pattern
Baltussen et al. / Notre Dame working paper on end-of-day reversal
A single-stock continuation bet into the afternoon runs against the documented single-stock pattern
Overnight gaps tend to partly reverse intraday; the effect has weakened for S&P 500 names and is strongest in smaller, illiquid stocks
Branch and Ma retrospective; 2026 thesis on overnight-to-intraday reversal
Monday (gap +8.4%, then flat/down) is the textbook case. Buying calls after a large gap is the documented wrong side, weakly
Opening-range breakout (first 5-min candle direction): gross +0.13 R per trade, hit rate 23%; after spread and slippage of 6-12% of risk, net zero or negative in every market tested, and negative out of sample 2015-2017. The first candle carries information worth about one round-trip cost
Zarattini and Aziz, SSRN 4416622; independent replication on NQ/SPX/Dow/DAX/FTSE, 2015-2026
This is the closest published cousin of the bot's rule, and the verdict is: the signal is real but worth exactly its cost on futures. Options cost 3-10x more per round trip than index futures, so the same signal on options is negative by construction. This is the strongest outside confirmation of the diagnosis
Webull OpenAPI production market-data limits: 300 requests per 60 s per endpoint for options snapshots/ticks/bars and non-display stock snapshots/bars (raised from 60 on 17 Oct 2026); 60/60 s for the option-contracts list and display stock bars; sandbox 30/60 s everywhere. Limits are per endpoint and per app_key. 429 rejects the request whole. Repeated 429s can cause temporary IP-level blocking. No Retry-After header is documented
developer.webull.com rate-limits page and changelog
G8: the bot's 240/min shared cap is under the 300 snapshot limit but over the 60/min contract-list and display-bars limits if those paths are used (V). One breaker across endpoints is over-conservative. The IP-blocking warning is a candidate cause of the 401/500 spells (V)
Not verified (needs the repo and ~/.trading-bot)
#
Item
How to close
V1
Every C claim above relies on the report's reading of the code. The report's agents were wrong once (drive break-even)
Independent read of long_term.py, long_term_exits.py, engine.py entry/exit paths, rules.py
V2
D12 13:08 sandbox reconcile timeout
log
V3
D13 10:09 entry read with no order
order_events, log
V4
D15 settings source at boot; D16 launchd plist
host
V5
E7 standard error: recompute from per-lot P&L in the ledger
trade_postmortem
V6
E13 row-loss rate since the attribution table
shadow_prediction
V7
G7 float: which number R21/R15 read
config, account snapshots
V8
G8: which Webull endpoints each read uses (display vs non-display, snapshot vs quote) and whether the 401s correlate with 429 bursts
webull_chain.py, webull_quotes.py, log
V9
Whether the 24 Nov 12:45 call closed and at what (report cut at 13:47)
ledger
What would make the word "sure" honest
• Diagnosis: sure now, on the report's measurements, and independently supported by the published record above.
• Register completeness: sure only after V1-V9.
• Any fix making money: sure only after 30 paired sessions per arm under the evidence rule in section 9. There is no shortcut.
11. Every losing trade: what caused it, and which enhancement addresses it
All long_term losing lots in the record (report section 10). Hindsight, before fees, n tiny: this says what each rule would have done on these days, not what it will do.
Lot
Day, time
Trade
Net
What went wrong
Gap
Enhancement that addresses it
Status
9 Nov lots (2)
sold 10 Nov
calls held overnight
-$360.26
Overnight gap went against them
B7
Same-day sale
Fixed 19 Nov
81, 82
16 Nov 13:57, 14:58 -> 18 Nov 09:31
4 Dec 360P, 350P
-$290.13, -$250.13
Held overnight; 17 Nov feed dead so stops could not act; sold at -29% / -33% instead of -20%
B7, D1, B7 (must-fill)
Same-day sale (fixed); held read keeps trying (fixed); must-fill stop (open)
2 of 3 fixed
83
19 Nov 09:33
4 Dec 410C
-$190.13
Bought 3 min after the open on a +1.61% gap; top was 09:35; reversed
A10, A6
No entry before 09:45; gap-fade awareness
Open
85
19 Nov 10:46
18 Dec 350P
-$20.13
Operator manual Sell 14 min later
C8
Exclude manual Sells from evaluation
Open
87
19 Nov 12:18
18 Dec 340P
-$195.13
Bought at -4.09% from the open, 12 min after the day's low (12:06); put IV at its peak; afternoon went flat
A5, A7
Late-in-move check (tested dead); IV-rank gate
Open (ARM)
98
23 Nov 09:38
18 Dec 420C
-$215.13
8 min after the open, after a +8.39% gap plus +3.3% run; IV above every prior session at that clock; dipped to the stop in 14 min
A10, A6, A7
No entry before 09:45; gap awareness; IV-rank gate
Open
99
23 Nov 10:04
11 Dec 420C
-$150.13
Reached +11%, fell to the -20% stop
B3 (no profit protection)
Profit floor (arm +10%, sell at paid)
Built 24 Nov
100
23 Nov 10:11
11 Dec 415C
-$175.13
Bought 7 min after lot 99 while 99 was open (stacking); reached +12%, fell to the stop
C1, B3
@one_lot (skips it); profit floor (cuts it to about -$5)
Floor built; one_lot ARM
102
24 Nov 09:34
18 Dec 415C
-$185.13
4 min after the open, 2 min before the day's high; reversed
A10
No entry before 09:45
Open
105
24 Nov 10:28
18 Dec 325P
-$85.12
Bought 5 s after lot 103 sold at its target; TSLA bottomed 11:41 then rose
C3
15-min no-entry after any exit
Open
104
24 Nov 11:37
24 Dec 330P
-$120.13
Bought while 105 was open and losing (stacking), 4 min before the day's low
C1, A5
@one_lot
ARM
(open)
24 Nov 12:45
18 Dec 415C
-12.7% at 13:46
Bought at +0.21% from the open (the smallest possible signal) after a whipsaw
A2
Threshold above noise
ARM
Pattern across the 12 losers. 3 were bought in the first 10 minutes (all 3 lost). 3 were stacked on an open lot. 2 reached +11-12% and gave it all back. 1 was a 5-second re-buy. 2 were bought at a local extreme after a 4% move. 3 were overnight holds (now impossible). No loser was caused by the data plumbing except the 17-18 Nov pair.
What each enhancement would have done on the same-day era (19-24 Nov, 23 lots), both sides counted
Enhancement
Losers avoided or cut
Winners lost
Net on these 4 days
Reading
No entry before 09:45 (A10)
83, 98, 102: +$590
none (no winner was bought before 09:45)
+$590
3 of 3 early buys lost. But the 23 Nov review reports "waiting after the open" tested dead on 20 days. Both are tiny samples; register it as an arm, do not ship on this
Profit floor (B3)
99, 100: about +$305 (each ends about -$5 instead of -$150/-$175)
none on Friday (no lot fell back to paid)
+$305
Already live. Its cost shows up on days a lot dips to paid and then runs: not yet seen
@one_lot (C1)
100: +$175; 104: +$120
Friday lots 92, 95, 97 overlapped an open lot: -$210
+$85
Wins on chop, loses on trend: the same trade-off as the stop size. Needs the arm
15-min no-entry after any exit (C2/C3)
105: +$85
Friday 91 (bought 2 s after 90's target) and 93 (1 s after 92's): -$195
-$110
Negative on this sample. The re-buy-right-after-a-sale rule is what made Friday's 8-for-8. Do not ship without the arm
IV-rank gate (A7)
98, 99, 100, 101 all above every prior session at that clock: about +$530
unknown: Friday's puts also had rising IV; a gate may have refused them
unknown
Needs the backtest with the IV record
Must-fill stop + 5 s acting (B7/B8)
81, 82 overshoot about +$180; 23 Nov overshoots about +$20
none
+$200 (mostly the dead-feed pair)
Mechanical; ship it
Threshold above noise (A2)
the 12:45 call
unknown
unknown
Backtest
What this table shows. The two rules that look best in hindsight (no-entry-before-09:45, IV gate) each rest on 3-4 lots. Two rules that look obvious (one-lot, cooldown) are near zero or negative once Friday's winners are counted. That is why nothing ships on this table: it is the arm list and its order, not a verdict.
12. Hard rules to avoid future losses (ship without an arm: they remove failure modes, not bets)
#
Rule
Removes
R-A
No long_term entry before 09:45 ET and none after 15:29
first-candle noise entries (3 of 3 lost); already has the 15:29 side
R-B
Stop and session-end are must-fill; the 5 s watch may sell
overshoot past the stop; blind minutes
R-C
Session-end sells on the last known bid at 15:50 even if stale
lots passing the bell
R-D
Sign locked at entry; the live sign gates new entries only
mid-lot flips buying the other side
R-E
3 long_term stops in a day = no more entries that day (paper too)
a 10-stop day; keeps the record measurable
R-F
No entry while the held read is in a pause or the book is refused
buying into a blind spell
R-G
No entry when the chosen contract's spread > 2% of mid
the 3.75% friction floor
R-H
Refuse to trade if the host clock is off by > 1 s at boot or hourly
23 Nov blank post-mortems
R-I
R17 refuses only the 2-day report window, not every spanning contract; Q4 date confirmed by hand in January
the 30 Dec - 27 Jan silent stop
R-J
One paper change per week, Sunday restart, pre-registered, decision rule written first
confounded changes; un-comparable days
Rules that are NOT hard rules (bets; arm first)
One lot at a time (C1); cooldown after any exit (C2/C3); IV-rank gate (A7); stop size (E6); profit floor on/off (B9); shorter DTE (B4); stop and target in stock terms (B2); threshold above noise (A2); QQQ-agrees (A6). Each wins on one kind of day and loses on the other; only the paired test says which kind of day TSLA gives more of.
13. Build spec: the intelligent bot (hand this section to Claude Code)
13.0 The frame, stated once
Goal as asked: a bot that trades in any circumstance and makes money. Goal as buildable: a bot that has a measured action for every circumstance, including "stay flat", trades only where its measured edge after costs is positive, and learns only from correctly graded outcomes. That is what "intelligent" means here. No system can promise profit in every circumstance; a system that claims to is the one that loses. The current bot is the opposite of this: one unmeasured signal, always on, on the most expensive instrument available.
13.1 Research verdicts that shape the design (checked 24 Nov 2026)
Question
Verdict
Source
Design consequence
Is buying single-stock options a way to express a directional view?
No. Buyers pay the variance risk premium; expected returns on bought options are negative; a machine-learning study of single-stock options concludes the underlying's expected return fails to forecast option returns and that options are not a suitable instrument to harvest stock risk premia
Stockholm School of Economics working paper Betting on Stocks with Options; Hu and Jacobs on volatility and expected option returns
The bot's core trade (buy a call or put on a direction call) is structurally negative. Direction bets go on shares or a leveraged ETF; options are used only when the trade is about volatility, or when IV rank is low enough that the premium is cheap, and never as the default
What do retail buyers of short-dated options earn?
Aggregate losses; about 60% of daily losses are transaction costs; buyers do particularly poorly because they pay the variance risk premium
Beckmeyer, Branger, Gayda, Retail Traders Love 0DTE Options... But Should They? (SSRN 4404704); Bryzgalova, Pavlova, Sikorskaya, J. Finance 2023
Shorter DTE does not rescue the trade; it raises the cost share. @dte2 is a research arm, not a fix
Is intraday direction predictable from price alone on one stock?
Not after costs. Single-stock, price-only ML gives no abnormal profit after transaction costs. First-candle direction carries about +0.13 R gross and nets zero after spread and slippage
Anghel, intraday ML on a frontier market; Zarattini-Aziz ORB and its 2015-2026 replication (net zero, 4 of 5 markets negative)
Price-only features on TSLA are a dead end, consistent with the bot's own 1,743-session result. Stop building price-bar filters
Where does intraday predictability exist after costs?
At the market/index level, from the cross-section of constituent returns and factor returns, with regularized ML; Sharpe about 1.0 after costs; strongest mid-day, on high-volatility days and in stress periods. First-half-hour -> last-half-hour momentum at the index level (R-squared 1.6%)
Huddleston, Liu, Stentoft, J. Financial Econometrics 2023; Aleti, Bollerslev, Siggaard, Management Science 2025; Gao, Han, Li, Zhou, JFE 2018
If the bot is to have a signal with published support, its inputs must include the cross-section (SPY/QQQ constituents or at least the mega-caps) and its target is more plausibly QQQ/SPY (or TSLA's beta to them) than TSLA alone. The new SPY/QQQ lane is the first brick
Does reinforcement learning solve this?
Not by itself. Surveys of 167 papers: results are not comparable across studies, overfitting is the dominant failure, data is scarce and RL is sample-inefficient, and implementation quality plus domain knowledge outweigh algorithmic complexity
Pippas, Ludvig, Turkay, ACM Computing Surveys 2025; 2025 systematic review of 167 articles; Zhang et al. on overfitting in RL execution
RL is a Phase-4 research track under a strict protocol, never the first move. With about 1,700 sessions of one stock, deep RL will fit noise. A contextual bandit over a small library of pre-validated signals is the right amount of learning for this data size
Where is the cheap, persistent edge in options?
On the sell side: the variance risk premium is negative on average for indices and most single stocks; selling index options in months when the premium is rich is the documented strategy
Carr and Wu, Review of Financial Studies 2009; JFQA study on jump risk and selling index options
A defined-risk premium-selling book (credit spreads, iron condors, sized small) is a legitimate second strategy family with the opposite exposure to the current one. It needs its own risk model (tail risk) and is a separate research track, not a patch
13.2 Target architecture (seven layers; each has an acceptance test)
Layer
What it does
Replaces
Acceptance test
L0 Data
TSLA 1-min tape; SPY, QQQ 1-min; the top-20 QQQ constituents 1-min (cross-section); TSLA option chain with IV surface and IV rank by clock; official open; event calendar; fees and a fill model. All timestamped by the host clock after an sntp check
the TSLA-only tape plus a record-only SPY/QQQ lane
99% of session minutes have every feed; every row carries age and source; clock offset < 1 s
L1 Regime
A pre-registered classifier of the day so far: gap size, realized range vs ATR, trend ratio so far, QQQ agreement, IV rank, time of day. Output is a state, not a trade
nothing (the bot has no notion of day type)
Walk-forward: the state must be known at decision time; no look-ahead; states are stable across years
L2 Signal library
A small set of signals, each with its own edge ledger: walk-forward hit rate, mean return after costs, n, by regime. Candidates: cross-section-driven market direction (Huddleston/Aleti family), first-half-hour -> last-half-hour (index level), level-vs-open (current, as the control), VWAP side, QQQ-beta residual. Each signal says "up / down / no view"
one hard-coded 0.15% rule
A signal is enabled in a regime only when its ledger shows lower confidence bound > 0 after costs with n >= 100 walk-forward sessions
L3 Instrument
Picks how to express the view: TSLA shares (default), TSLL/TSLS, or an option only when IV rank is below a threshold and the move needed for target < 0.6 x expected move to the horizon. A separate premium-selling family when IV rank is high
always one long option
Backtest shows the chosen instrument has higher after-cost expectancy than the alternatives in that regime
L4 Execution
Mid-based limits with a 2-step ladder; must-fill exits; the 5 s watch may sell; fill model applied to every grade; per-endpoint rate limits from the vendor table
ask-struck entries, 3-tick stops once a minute
Paper fills reconcile with the fill model within 10%
L5 Risk
Hard rules R-A to R-J (section 12); position sizing by stop distance (risk 1% of float per trade); daily stop count; one lot per signal unless an arm says otherwise
R20/R21 and nothing else
No day can lose more than 3% of float; verified by replay
L6 Learning
Offline: walk-forward backtester that is the single source of truth for enabling anything. Online: paired control/arm forward tests (section 9 rule) and a contextual bandit that allocates weight among already-validated signals by regime. RL only as Phase 4
one-hour-hold what-if grades, nothing registered
Every enabled rule has a ledger row with n, mean, SE, by regime; the bandit never enables a signal the backtester did not
L7 Evaluation
P&L with SE and n everywhere; pre-registered splits only; manual trades excluded; weekly review from the tables, daytime
reviews written from memory at 02:00
A reviewer with no stake can reproduce every number from the ledger
13.3 Phased build plan (each phase gated; do not start the next until the gate passes)
Phase 0: stop the bleeding and make the record usable (this week). Items: section 9 "Tonight" and "This week". Gate: nightly loop running; every what-if re-graded with real ladder + fees + fill model; hard rules R-A to R-J live; no new paper bet.
Phase 1: the backtester (2 weeks). Build research/backtest/: loads the 1,743 tape sessions plus SPY/QQQ plus the option-book snapshots; walk-forward (train 12 months, test 1 month, roll); option pricing by the recorded book where available, else a Black-Scholes bridge with recorded IV; fill model; fees. Runs the signal library of L2 against the regimes of L1 on shares and on options. Gate: reproduces the live record's 37 lots within fees; reports for every (signal, regime, instrument) the mean after-cost return, SE, n, max drawdown. Decision at the gate: if no (signal, regime, instrument) cell has a lower bound > 0, long_term goes to shadow and the shares/index track becomes the paper strategy.
Phase 2: data expansion (parallel with Phase 1). Add the top-20 QQQ constituents 1-min (Webull non-display bars, 300/60 s), IV rank by clock, official open, event calendar through 2027. Gate: L0 acceptance.
Phase 3: signals with published support (3-4 weeks). Implement the cross-section market-direction signal (regularized linear on lagged constituent returns, 5-min horizon, per Huddleston et al.) and the index first-half-hour -> last-half-hour rule as L2 members; target QQQ/SPY first, TSLA via beta second. Gate: walk-forward lower bound > 0 after costs on at least 24 months out of sample. Then one paper arm at a time under the section 9 rule.
Phase 4: learning (after Phase 3 has at least one validated signal). Contextual bandit (Thompson sampling) over validated signals, context = L1 state; reward = after-cost P&L per trade. Then, and only then, an RL research track under a written protocol: offline RL on the backtester's simulator, fixed train/validation/test by time, leakage audit, execution assumptions stated, and a published-benchmark comparison before any shadow deployment. Gate: the RL policy must beat the bandit out of sample after costs on 12 months; otherwise it is shelved with its report.
Phase 5: the premium-selling family (research track, separate risk model). Defined-risk credit spreads on QQQ/SPY (and TSLA only if its own ledger supports it) when IV rank is high; sized so a max-loss day is under 2% of float; event windows excluded. Gate: same as Phase 3.
13.4 Specs Claude Code needs
Backtester. Inputs: bars/webull-<day>.jsonl (TSLA, SPY, QQQ), parquet/option_book/date=*/, the event calendar, a fees table (per-contract commission + regulatory fees + spread model). Protocol: no bar used before it would have been final (65 s + confirmation); decisions at the cycle clock; walk-forward only; every parameter sweep reported with the number of configurations tried (multiple-testing correction, Holm or White's reality check). Output: one row per (signal, regime, instrument, horizon, parameter set) with n, mean, SE, hit rate, after-cost Sharpe, max drawdown, and the same for the control.
Fill model. Entry: limit at mid + 1 tick, filled with probability 0.7 if the touch is reached within 2 cycles, else cancelled; options: mid + 2 ticks. Exit: stop at bid - 3 ticks must-fill (assume fill at bid - 1 tick on average); target at bid. Session-end: fill at bid - 2 ticks. Calibrate against the 2 weeks of recorded paper fills and re-fit monthly.
Option pricing bridge. Use the recorded book when a snapshot exists within 60 s; otherwise Black-Scholes with the recorded IV at that clock and strike, with theta accrued; mark the row as modelled. Never grade a modelled row as evidence for enabling a rule; it is for ranking only.
Regime features (L1). gap %, minutes since open, realized range so far / 20-day ATR, trend ratio so far, QQQ open-to-now, TSLA-QQQ beta residual, IV rank at clock, days to next event. Discretize to at most 12 states or the ledger will never reach n.
Edge ledger schema. edge_ledger(signal, regime, instrument, horizon, params_hash, window_start, window_end, n, mean_after_cost, se, hit_rate, sharpe, max_dd, enabled, enabled_by, enabled_at). Only the backtester and the paired-arm job may write enabled.
Bandit. Thompson sampling, Gaussian reward, one arm per validated (signal, instrument); context = regime state; prior from the ledger; exploration capped at 10% of trades; reset on any code version change of the signal.
RL protocol (Phase 4 only). Environment = the backtester's simulator with the fill model; state = L1 features + position; action = {flat, long, short} x size in {0, 1}; reward = after-cost P&L minus a drawdown penalty; offline data = the walk-forward windows; train on 2018-2023, validate 2024, test 2025-2026, never re-touch test; report the number of seeds and configurations; compare to the bandit and to do-nothing; deploy to shadow only if it wins on test after costs.
13.5 Kill criteria (written now so they are not argued later)
Condition
Action
Phase 1 gate: no (signal, regime, instrument) cell with lower bound > 0 after costs
long_term to shadow; paper moves to the shares/index track
Any paper arm: 30 paired sessions, lower bound < 0
arm killed and logged; never re-run with the same parameters
Any live strategy: after-cost P&L lower bound < 0 at n = 60
strategy to shadow
RL: fails to beat the bandit on the untouched test window
shelved with report; no second attempt without new data
Premium-selling: any single day loses > 2% of float in backtest
sizing cut or family shelved
13.6 What "trades in any circumstance" becomes
For every regime state the bot has one of three measured actions: a validated signal with a validated instrument; a validated premium-selling position; or flat, by evidence. Flat is a trade. A bot that is flat on days its ledger says it loses is the bot that makes money on the other days.
13.7 Confidence statement for this section
• The research verdicts in 13.1 are from peer-reviewed or widely replicated sources named in the table; I am confident in them as stated.
• The architecture in 13.2 is the standard shape of a measured trading system; I am confident it is the right shape and that the current bot is the wrong shape.
• That any specific signal in 13.3 will pass its gate on TSLA: not known. The published edges are at the index level; TSLA may inherit some through beta, or none. Phase 1 answers this, and it may answer "no". That answer is also a result: it tells you to move the capital to where the edge is measured.
14. Implementation spec, one per gap (anti-hallucination rules apply)
Rules for the builder. File and line references come from the 24 Nov report and were true for base_tsla at commit 680af31e; re-locate every one with grep before editing, because lines move. Anything marked VERIFY is not known from the report: read the code, confirm, and write what you found in the commit message. Never invent a key, a function or a table name; if it is not named here and not in the code, stop and ask. Every spec has: Where, Now, Change, Settings, Tests, Live check, Rollback. Class = buys / sells / price / data / record / shadow (section 11 vocabulary).
14.A Signal
A1 / A4 / A12 — direction is a level, no edge. Where: src/tbot/strategies/long_term.py read_direction (report lines 415-511; threshold constant DIRECTION_MOVE_THRESHOLD at 127; _MOVE_EPS near 137). Now: returns up/down when |close - open09:30| / open >= 0.0015. Change: no edit to the rule itself in Phase 0. The rule becomes the control in the edge ledger (13.4). Phase 1 builds the backtester and runs the candidates against it. Only a candidate that passes the gate replaces it. Settings: none now. Tests: none now. Live check: none. Rollback: n/a. Class: none. Reason this is not a code change: the report already shows no price-bar filter beat it on 1,173 sessions; changing the rule by hand would be the same mistake again.
A2 — threshold is noise-sized. Where: long_term.py:127 (DIRECTION_MOVE_THRESHOLD = 0.0015). Change: read from a setting long_term_move_threshold (default 0.0015 so nothing changes), range 0.0010-0.0300, registered in src/tbot/config.py DEFAULTS with a range entry and in ACKNOWLEDGED_SHADOW_ROWS only if a shadow row is set. Tests: unit test that the setting is read and the default reproduces current behaviour on a recorded day (replay 24 Nov: same 5 entries). Live check: boot line prints the value. Rollback: delete the row; default is the old constant. Class: buys (no change at default).
A3 — bar-open vs official open. Where: long_term.py:481-484 (reads open of the bar stamped 09:30) and shadow_learning/compute/opening_drive.py:1038-1062. Now: the open is the first print of the 09:30 bar. Change: add official_open to the stock quote path (app.py stock quote, VERIFY which field Webull's snapshot carries for the session open; if none, use the 09:30 bar's VWAP = sum(price x volume)/sum(volume) from the 1-min bar if the bar book carries volume, VERIFY in webull_bars.py). read_direction uses official_open when present, else the current field, and records which in meta.long_term.open_source. Tests: unit test with a synthetic 09:30 bar where open != VWAP; replay 23 Nov and 24 Nov and diff the entries (expect 0-1 changes). Live check: open_source on every entry order. Rollback: setting long_term_open_source = bar_open. Class: buys.
A5 — late-in-move. No build. Record only: the entry record (F5, live) already stores "climb made". Phase 1 tests it as a feature. Class: none.
A6 — market input. Where: src/tbot/market_lane.py:5-145 (record only). Change in Phase 0: none. Phase 1: expose qqq_move_from_open and tsla_minus_beta_qqq as L1 regime features to the backtester. Phase 3: an arm long_term@qqq_agrees that refuses an entry when sign(QQQ move from open) != sign(direction). Tests: the arm's rule file + a unit test on a synthetic day. Live check: refusal rows with reason qqq_disagrees in the shadow table. Rollback: arm off. Class: shadow until the gate.
A7 — IV check. Where: entry record meta.long_term.entry_record (F5) stores IV context (VERIFY the exact field name, report says "IV context" and "IV rank"). Change: Phase 1 feature; Phase 3 arm long_term@iv_rank_max refusing entries when IV rank at that clock > long_term_iv_rank_max (start 0.80). Tests/Live/Rollback as A6. Class: shadow.
A8 — sign recomputed every cycle. Where: long_term.py read_direction is called each cycle in the proposer (app.py:9165). Change: store direction_at_entry on each lot in long_term.json (src/tbot/strategies/long_term.py lot record, VERIFY schema) and in order_events.meta.long_term. Exits do not read the live direction (they do not today, VERIFY). New entries still read the live direction. This spec is record-only unless combined with C2. Tests: unit test that a lot keeps its stored direction across a flip. Live check: field present on every lot. Rollback: none needed. Class: record.
A9 — missing 09:30 bar. Where: long_term.py:481-484. Change: if the 09:30 bar is absent, use official_open (A3); if that is absent too, return no direction as now and write one WARNING line per day long_term: no 09:30 bar and no official open. Tests: unit test, both branches. Live check: the WARNING count per day on the review. Rollback: A3's setting. Class: buys.
A10 — first-candle entries. Where: long_term.py:466-473 window constants (open + 1 min). Change: new setting long_term_first_entry_min default 1 (no change) range 1-60; hard rule R-A sets it to 15 on paper by operator decision (section 12). Tests: replay 19, 23, 24 Nov with 15: expect lots 83, 98, 102 absent, all others present. Live check: boot line; first entry time per day on the review >= 09:45. Rollback: set to 1. Class: buys.
A11 — constants to settings. Where: long_term.py:114-140. Change: DIRECTION_MOVE_THRESHOLD, window start/end minutes, MAX_BAR_AGE (180 s) each become settings with defaults equal to the constants; config_sync knows them. Tests: default replay identical. Live check: boot line lists all four. Rollback: delete rows. Class: none at default.
14.B Trade construction
B1 — spread up front; R6 line. Where: src/tbot/risk/rules.py R3 (328-353: spread <= 5% of mid) and R6 (risk/cost_gate.py:125-199, long_term branch: target 15% of ask => spread <= 3.75%). Change: new setting long_term_max_spread_fraction default 0.05 (no change), set to 0.02 on paper by decision (R-G). R6's long_term branch unchanged. Tests: unit test refusing a 3% spread at 0.02; replay 20 Nov to count how many of the 8 fills would have been refused (report it; expect few since Friday's spreads are not in the report, VERIFY). Live check: R3 refusal counts by reason. Rollback: 0.05. Class: buys.
B2 / B6 — stop and target in stock terms. Where: src/tbot/strategies/long_term_exits.py target rung 534-541, stop rung 542-546 (fractions long_term_take_profit_fraction, long_term_stop_fraction). Change (ARM, not live): new exit mode long_term_exit_mode = premium (now) | stock_move. In stock_move, at entry compute target_px = S0 +/- k_t x sigma_h and stop_px = S0 -/+ k_s x sigma_h where S0 is TSLA at entry, sigma_h = 20-day ATR scaled to the hold horizon (B11), k_t, k_s settings (start 1.0 / 1.0); the exit fires on the stock bar close crossing the level, then sells the option must-fill. Needs the lot to carry S0, target_px, stop_px (schema v25). Tests: unit tests on synthetic paths; replay all 23 same-day lots under both modes and print both P&L columns. Live check: the arm's shadow rows carry both exits. Rollback: mode premium. Class: sells (ARM).
B4 — DTE mismatch. Where: long_term.py:593 (14-90 days), :613 (target 28). Already settings? VERIFY (long_term_min_dte, long_term_max_dte, long_term_target_dte are implied by the arm names @dte21; confirm keys in config.py). Change: none live; arms @dte21, @dte7, @dte2 registered; plus a shares arm: long_term@shares that buys 100 x delta-equivalent TSLA shares (or 1 TSLL share lot) instead of the option, graded by the same ladder on the stock price. Requires a shares instrument path in the shadow grader only (no live stock orders in Phase 0). Tests: grader unit tests. Live check: arm rows. Rollback: arms off. Class: shadow.
B7 — must-fill stop. Where: src/tbot/engine.py:5757-5788 and src/tbot/risk/exits.py:2862-3030 (sell price: bid - 3 ticks; must-fill = 6 ticks only for long_term_session_end). Change: the must-fill set becomes {long_term_session_end, long_term_stop, long_term_profit_floor}; the per-cycle lowering ladder (5% steps to 50%) unchanged; in-cycle retry count for these three = 2. Setting long_term_must_fill_reasons (list) so it is reversible. Tests: unit test that a stop sale is offered at bid - 6 ticks and retried twice; replay 23 Nov stops and show the modelled fill. Live check: order_events for stop sales show ticks_under = 6. Rollback: list back to [long_term_session_end]. Class: sells. Hard rule R-B.
B8 — 5 s watch acts. Where: held_watch_mode publish path (report 3.3; engine.py:8325-8450 is the in-cycle held read; the 5 s watch lives in VERIFY app.py idle-gap loop). Change: new mode held_watch_mode = act: on each 5 s tick, for each long_term lot, run long_term_exits.decide with the tick's bid; if the verdict is stop, target, floor or session-end, enqueue a sale through the Sell fast lane (N16, manual_close_fast_lane path, VERIFY it accepts a non-operator reason) with reason unchanged. Guard: at most one sale enqueue per lot per 30 s; the 60 s engine tick remains authoritative for entries. Tests: unit test that a bid crossing the stop on a tick produces exactly one enqueue; a test that the engine tick does not double-sell a lot with a pending fast-lane sale (VERIFY the duplicate-key check covers it). Live check: order_events.meta.source = held_watch. Rollback: mode publish. Class: sells.
B9 — profit floor. Where: long_term_exits.py:579-587. Change: none live this week. Register @no_floor (floor off) as the arm against the live control. Add persistence (D14). Tests: as D14. Class: sells (ARM).
B10 — session-end with stale bid. Where: long_term_exits.py:551-570 (needs a fresh bid; else holds). Change: if no fresh bid and clock >= close - 10 min, use the last known bid regardless of age, must-fill, reason long_term_session_end_stale. Tests: unit test both branches. Live check: count of lots open after 16:00 = 0. Rollback: setting long_term_session_end_stale_ok false. Class: sells. Hard rule R-C.
B11 — hold horizon. DECIDE. When decided, long_term_hold_horizon_min becomes a setting read by B2's sigma_h and by the what-if grader (E2). Class: record until B2.
B12 — floor retry below paid. Where: engine.py:5757-5788 retry logic ("a profit-floor retry can be" below paid). Change: floor the retry at paid - 1 tick. Tests: unit. Live check: no floor sale fills below paid - 1 tick. Rollback: flag. Class: sells.
B13 — picker ranking. Where: long_term.py:613 (rank by |DTE - 28| then |delta - 0.35|). Change (ARM): setting long_term_rank_mode = dte_delta (now) | cost: after the DTE and delta filters, rank by spread/mid ascending, then IV rank ascending, then |delta - 0.35|. Tests: unit on a synthetic chain. Live check: gate-first record shows the alternative. Rollback: mode. Class: buys (ARM).
14.C Sizing, stacking, risk
C1 — one lot at a time (ARM @one_lot). Where: entry gates in src/tbot/engine.py:2748-2925 (loss cool-off, profit cool-off, last-entry buffer, floor pause, tier, same-key). Now: nothing refuses a second long_term lot while one is open except R22 (opposite side) and R21/R15 (money). Change: new gate after the floor pause: if long_term_max_open_lots (default 0 = unlimited; arm sets 1) > 0 and open long_term lots >= it, refuse with reason long_term_max_open_lots. Count open lots from the reconciled position book, not long_term.json (VERIFY which is authoritative after a restart; use the venue reconcile). Tests: unit test with 1 open lot and setting 1 refuses, setting 0 allows; replay 20, 23, 24 Nov and print which lots disappear (expect 92, 95, 97 on 20 Nov; 100 on 23 Nov; 104 on 24 Nov). Live check: refusal rows with that reason. Rollback: 0. Class: buys (ARM; the arm is the shadow copy, paper stays at 0 until the gate).
C2 / C3 / C7 — no-entry after any exit. Where: engine.py:2796, 9085-9112 (15-min pause after a profit-floor sale). Now: the pause exists for floor sales only; loss cool-off (:2748, 8965-8984) and profit cool-off (:2763, 8986-9018) are per contract. Change: generalize the floor pause into long_term_post_exit_pause_min (default 0 = off; hard rule R-D/C2 sets 15 on paper by decision) applied after any long_term exit reason except long_term_session_end. Keep the per-contract cool-offs. Persist the last exit time in long_term.json so a restart does not clear it (VERIFY the floor pause already persists; report 5.9 says floor peaks are lost, pause not stated). Tests: unit test per reason; replay 24 Nov: lot 105 absent; replay 20 Nov: lots 91 and 93 absent (document the -$195 cost in the test's docstring so nobody "fixes" it later). Live check: refusal reason long_term_post_exit_pause. Rollback: 0. Class: buys. Note: section 11 shows this rule is net negative on the 4-day sample; it is listed as a hard rule only if the operator accepts that trade-off (decision 11 in the top table). Otherwise it is an ARM.
C4 — daily stop count. Where: engine.py:8044-8200 (kill switch, drawdown, losing-days; all return "not halted" on paper because paper_loss_halts_enabled False). Change: a new, separate gate long_term_max_stops_per_day (default 0 = off; set 3 by decision) counting long_term_stop fills today from the ledger (order_events where reason = long_term_stop and fill date = today ET); when reached, refuse new long_term entries with reason long_term_daily_stop_count; exits unaffected. It does not touch paper_loss_halts_enabled. Tests: unit; replay 23 Nov with 3: lot 101 absent (+$9.86 lost, note it). Live check: refusal reason; review prints stops per day. Rollback: 0. Class: buys. Hard rule R-E.
C5 — R7. No change.
C6 — gate-first picker. Where: long_term.py:559-614 pick_contract; the gate-first record already exists (wave 3, long_term_gate_first, record only). Change: setting long_term_picker_mode = one (now) | gate_first. In gate_first, pick_contract returns the ranked list (top 10); the proposer (app.py:9183-9188) runs the cheap rules in order R6-line (spread <= 3.75% of ask, or B1's setting), R9 (age), R21 (envelope), R15 (count/deployed), R14 (buying power) on each candidate using the same functions the engine uses (VERIFY they can be called outside the engine tick without side effects; if not, factor pure predicates out of rules.py) and proposes the first that passes. R17, R3, R22 and the rest still run in the engine as now. Tests: unit on a synthetic chain where the first pick fails R9 and the second passes; replay 24 Nov and count how many of the 181 refused cycles would have produced an allowed pick (report the number; expect it to be large, which is why this is a buys change and goes to paper only by decision). Live check: meta.long_term.picker_rank on each entry. Rollback: mode one. Class: buys.
C8 — exclude manual Sells. Where: evaluation scripts (docs/research/eod/ script, the daily review, the all-trades view; VERIFY paths in scripts/ or src/tbot/review/). Change: every P&L aggregate gets two columns, all and rules_only (exit reason != operator_manual); the ledger and arm comparisons use rules_only. Tests: a fixture with one manual lot. Live check: both columns on the review. Class: record.
C9 — fill model. Where: the what-if grader src/tbot/learning/shadow.py:1651-1790 (resolve_due) and long_term_prediction grading (5.8). Change: new module src/tbot/learning/fill_model.py with entry_fill(quote, side) -> (price, filled: bool) and exit_fill(quote, reason) -> price per 13.4; parameters in settings with the 13.4 defaults; a monthly calibration script that fits them to recorded paper fills (order_events with both the quote at submit and the fill). All graders call it. Tests: unit per branch; a calibration test on the 23-24 Nov fills (9 of 9 filled at ask: the model must not assume that; document the gap). Live check: grader rows carry fill_model_version. Class: record.
C10 — capability ladder vs 1 contract. No change until D6.
14.D Data and infrastructure
D1 — partial book for held contracts. Where: src/tbot/data/webull_chain.py:360, 2349-2370 (under 90% hot coverage: whole book refused). Change: on a refused read, still build a HeldOnlyBook from the rows that answered for held contracts (and only those); the exit stage may price from it; the entry stage sees "no book". Flag book_scope = held_only (the book_scope column exists since schema v23, VERIFY values). Tests: unit with 80% coverage and 2 held rows answered. Live check: cycles with book_scope = held_only > 0 on bad days; blind minutes = 0. Rollback: flag off. Class: sells.
D2 — 401/429 breaker. Where: src/tbot/data/webull_quotes.py:417-482 (3 failures open; 429/5xx/401/unknown = 900 s). Change: per-endpoint breakers (vendor limits are per endpoint, section 10) keyed by path; 429: wait 60 s (no documented Retry-After; if a header appears, honour it), then 120 s; 401/403: one retry after 5 s, then 60 s, and a token re-check call (VERIFY the OpenAPI token-check endpoint exists in the client; the vendor docs list POST /openapi/auth/token/check); 5xx: 30 s ladder as timeouts. 900 s never for the held read (D7). Settings: breaker_429_s, breaker_401_s, breaker_5xx_s. Tests: unit per status; a test that a 429 on the options snapshot does not open the stock bars breaker. Live check: breaker-open seconds per endpoint per day on the review. Rollback: settings back to 900. Class: data.
D3 — read wall. Where: webull_chain.py:1716, 1742 (dispatcher waits with no limit; F-N4 step 1 timing record is live). Change: F-N4 step 2 as designed: asyncio.wait_for (or the thread equivalent, VERIFY the concurrency model) around the whole read with chain_read_wall_s = 12; on expiry, keep the rows that answered, mark the book partial, log one line. Tests: unit with a slow fake endpoint. Live check: max chain read time per day <= 12.5 s. Rollback: wall = 0 (off). Class: data.
D4 — warm rows over 300 s. Where: webull_chain.py:376-405 (warm rows kept 900 s, carried). Change: warm_carry_max_s = 300 for rows inside long_term's priority window, 900 elsewhere; R9 unchanged. Tests: unit. Live check: p90 age of priority rows <= 300 s. Rollback: 900. Class: data.
D5 — entry read before R9. Where: engine.py:9641 (entry read runs after the rules allowed the chain row) and 9566-9806. Change: when the only failing rule is R9 (age), run the entry read, and if it is usable re-run the rules on the fresh quote (the re-run path already exists). Guard: at most one such rescue per cycle; 8 s tick budget respected. Tests: unit with a 400 s row and a fresh read. Live check: entry_read.reason = r9_rescue count. Rollback: flag. Class: buys.
D6 — capability L3 from non-deciding feeds. Where: src/tbot/ops/health.py:800, 866-940. Change: setting capability_feeds_ignored_on_paper listing globe_newswire, nhtsa_model_3, nhtsa_model_y (and any feed with news_cluster_enabled False); those feeds still log health but do not lower the level. webull_chain stays critical. Tests: unit: with those feeds dead and the chain healthy, level = L4. Live check: boot line; capability_event shows L4 for the first time since 5 Oct. Rollback: empty list. Class: data.
D7 — second spot source. Where: app.py spot step (3.6; stockanalysis, Pyth 403). Change: add the Webull stock snapshot (/market-data/stocks/snapshots/list, non-display 300/60 s, display 60/60 s: VERIFY which entitlement the key has) as a spot source; corroboration = two sources within 0.2%. Tests: unit. Live check: spot line says "corroborated". Class: data.
D8 no change. D9 — R9 spot-lag. Where: rules.py:700-745. Change: compute spot lag from the stock print's own stamp (D7) instead of the book's; keep 120 s. Tests: unit. Class: data.
D10 — rate caps from the vendor table. Where: webull_chain.py:416, 547 (240 per 60 s shared). Change: per-endpoint caps from a table in config.py: options snapshot 300, options contracts list 60, stock bars non-display 300 (display 60), stock snapshot as above, all with a 0.8 safety factor; sandbox (api.sandbox.webull.com) trading endpoints 30/60 s where the table says so. Tests: unit on the limiter. Live check: 429 count per day = 0. Rollback: single 240 cap. Class: data.
D11 — clock check. Where: boot in src/tbot/app.py (VERIFY a startup hook) and the hourly review. Change: run sntp -t 2 time.apple.com (or ntpdate -q; VERIFY what the Mac has) at boot and hourly; offset > 1 s: log ERROR, set a clock_bad flag that the entry stage refuses on (reason host_clock), exits unaffected. Tests: unit with a fake offset. Live check: boot line prints the offset. Hard rule R-H. Class: buys (refusal only).
D12, D13, D15, D16 — VERIFY items. Procedure: D12: grep the log for 13:08:4 on 24 Nov, read 2 minutes around it, record the cause in docs/research/eod/2026-11-24.md. D13: SELECT * FROM order_events WHERE ts BETWEEN '2026-11-24 15:08' AND '2026-11-24 15:11' UTC plus the entry_read log lines; if the read happened and no order, find which gate refused and why it was not logged; fix the missing log line. D15: read the settings loader; add a boot line settings source = postgres|cache; alarm on cache. D16: launchctl print gui/$UID/ai.wybe.tbot.morning-restart; add a 06:05 check that a boot line exists, else alert.
D14 — floor peak persistence. Where: long_term_exits.py:579-587 and the lot record. Change: write floor_armed_at, floor_peak_bid to the lot in long_term.json and the ledger on each change; read at boot. Tests: unit: arm, restart, still armed. Live check: field present. Class: sells.
D17 — calendar. Where: src/tbot/data/events.py:601-625. Change: add 2027 CPI and jobs rows (BLS schedule, VERIFY from bls.gov when building); Q4 2026 earnings row stays unconfirmed with a loud daily WARNING from 15 Dec until confirmed. Tests: unit that the alarm fires. Class: buys (R17 inputs).
14.E Measurement and learning
E1 — install the loop and register. Where: the pin-step script and register command from wave 5 item 6 (docs/research/long-term-arms-preregistration-2026-11-24.md); the two LaunchAgent commands in docs/ops/README.md (VERIFY exact commands; do not invent them). Operator runs: (1) the pin step, (2) register for the control and @stop20, @one_lot, @dte21, @no_floor, (3) the two launchctl load commands. Builder adds: a boot-time check that prints the number of registered arms and the nightly job's last run time; an ERROR line if the loop has not run in 36 h. Live check: docs/BUILD-STATUS.md records the first nightly run; the daily review writes its first change row. Class: record.
E2 / E3 / E15 / E16 — re-grade everything with the real ladder, fees and fills. Where: src/tbot/learning/shadow.py:1651-1790 (resolve_due: 1-hour hold at the recorded bid), long_term_prediction grading (5.8), the tuner's reader (7e1896bc LEARN-3, VERIFY module). Change: resolve_due gains a grader parameter: flat_1h (now, kept for comparison) and strategy_ladder. strategy_ladder walks the recorded position_price_snapshot-style bids from entry forward (the option book snapshots per minute, parquet/option_book) and applies the strategy's own decide function (long_term_exits.decide for long_term rows; should_exit for the others) at each snapshot with the fill model (C9) and a fees table; stops when an exit fires or at the session-end rung. Both grades are stored (pnl_flat_1h, pnl_ladder, fees, grader_version). The tuner, the earned-confidence reader (E12) and the edge ledger read pnl_ladder only. A one-off script re-grades every row since 10 Nov and writes a comparison table (flat vs ladder, by strategy) into the review. Tests: unit on a synthetic bid path that hits the stop at minute 7 (flat grade shows a different number); a test that a row with no snapshot within 60 s of a decision is marked modelled not measured. Live check: review shows both columns; grader_version on every new row. Rollback: grader = flat_1h. Class: record (but it changes every learning input).
E4 / E5 / H1 — one change per restart, one per week. Where: process + docs/BUILD-STATUS.md. Change: a CHANGE-LEDGER.md row is required for every restart that changes a trading setting or trading code: date, setting/commit, class, decision rule, who approved (one line, quoted), rollback. A pre-restart script refuses to restart if more than one row is dated for that restart with class in {buys, sells, price}. Tests: script unit. Class: process.
E6 — 15 vs 20. Operator decision. If the arm route is chosen: @stop20 registered (E1), paper stays 0.15. The evening table already prints both. Class: none.
E7 / E8 — SE and n everywhere; no post-hoc splits. Where: the dashboard P&L panels, the daily review, the Strategy Lab. Change: a shared summarize_pnl(rows) -> {n, mean, se, lower90, upper90, hit_rate} in src/tbot/review/stats.py used by every panel; every figure renders as mean (n=…, SE=…); a review may only split by fields in a registered list (regime states from L1 once built; until then: day, strategy, exit reason, side). Tests: unit on a known sample. Class: record.
E9 — correlated shadow rows. Where: OpeningDriveLog.blocked (opening_drive.py:849-929) counts real fills only (_note_opening_drive, app.py:8617). Change: in shadow mode, _note_opening_drive is also called for what-if rows so the re-fire limits apply; windows logic in the grader unchanged. Tests: unit: two fires 30 s apart in shadow, second blocked. Class: shadow.
E10 — revert lenient rows. Operator word, then six config_sync --set calls back to defaults: macd_rsi_rsi_low 30, macd_rsi_rsi_high 70, macd_rsi_adx_flat 20, macd_rsi_last_signal_min 330, macd_rsi_cooloff_min 15, macd_rsi_max_fires_per_day 10; remove them from ACKNOWLEDGED_SHADOW_ROWS (config.py:4430-4442); desk signal_desk_mean_reversion_rsi_low/high back to 30/70 (config.py:1794-1795, 4442-4443). Live check: boot line prints the values. Class: shadow.
E12 / E14 — drive earn-back and stale prior. Where: src/tbot/learning/earned.py:74, 108, 222-257, 277, 336-358; tier_promotion.py:98, 224-235, 508; ~/.trading-bot/lessons.json path_performance["opening_drive"]. Change: (a) path_performance keyed by (strategy, rule_version); a new rule version starts an empty record and the prior; (b) the earn-back readiness check counts ladder-graded what-if windows (E2) with signal = opening_drive as trades, with a flag counterfactual = true and a higher bar (n >= 60 windows instead of 30, same 80% / mean >= 0 rule, operator decision on the numbers); (c) the "drive lock" (earned.py:222-257) resets on a rule-version change. Tests: unit per branch. Live check: lessons.json has the version key; the readiness line in the review. Rollback: flag. Class: shadow.
E13 — row loss. Procedure: SELECT date, count(*) FROM signal_desk_silence WHERE code = 'fate:displaced' GROUP BY date since the attribution table went live; if > 5% of attempts, fix the key to (cycle, strategy, contract); otherwise close. Class: record.
14.F Shadow strategies
F1 — desk cannot clear. Where: src/compute/conviction.py:144-173 (effective chart cap = min(0.35, 0.80 x acting threshold) = 0.264), app.py:10281-10312, signal_desk.py:365-368, 469-488. Change: setting signal_desk_chart_cap_factor default 0.80 (no change); on paper set 1.25 so the effective cap = min(0.35, 0.4125) = 0.35 > 0.33; or lower learning_act_threshold for the desk alone via signal_desk_act_threshold = 0.20. Pick one (operator); the first keeps the global threshold intact. Tests: unit: a chart-carried reading of 0.34 clears. Live check: first fate:cleared_* rows ever. Rollback: 0.80. Class: shadow (the tier gate still blocks orders).
F2 — no down leg. Where: src/compute/regime.py:138-142 (Regime.direction: "up" only when RISING and OVERBOUGHT). Change: return "down" when momentum is FALLING and the chart is OVERSOLD (mirror), else "unclear". Every caller that assumed only up/unclear must be checked (lab_signals.py:125-198, 201-231, 378-400; marketview.py:291-369). Tests: unit on a synthetic falling chart; a regression test that the structural reading can now be "down". Live check: signal_reading rows with direction down from conviction. Rollback: flag regime_down_leg_enabled. Class: shadow.
F3 — shared trigger. Where: lab_signals.py:201-231 (momentum), 378-400 (negative_gamma -> momentum), conviction's chart path. Change: no code; after F1/F2 produce rows, the edge ledger will show whether the three are one signal; if their readings are identical on > 95% of cycles over 30 sessions, retire two. Class: shadow.
F4 — mean-reversion bands. Part of E10 (desk rows back to 30/70). Then F4's second half is an ARM: signal_desk@mr_mirror_as_trend registers the mirror as its own signal name so it stops being a counterfactual. Where: src/storage/shadow.py:203-209, 227-228 (counterfactual names). Class: shadow.
F5 — macd_rsi R6 tier. Where: risk/cost_gate.py:245-300 (quick-profit tier max($12, 4%)); docs/macd-rsi.md 3.6 documents the $12 choice as deliberate. Change: the cost gate takes the strategy's own target when the strategy declares one (macd_rsi_take_profit_dollars = 30): target = min(ladder +50%, max(own_target, 4% x price x 100)). Setting cost_gate_use_strategy_target default False (no change), True on paper for shadow strategies. Tests: unit: a 7-cent spread passes at $30 and fails at $12. Live check: macd_rsi_bar.best_outcome distribution shifts from no-contract to proposed. Rollback: False. Class: shadow.
F6 — indicator exit below paid (ARM). Where: macd_rsi.py:692-745 (only on a fresh bid above the price paid). Change: setting macd_rsi_indicator_exit_below_paid default False; arm sets True. Tests: unit. Class: shadow.
F7 — dead shadow caps. Where: app.py:9303-9333 (caps read a log only real fills write). Change: in shadow mode, the fill log also records proposed rows for cap purposes (same key), so 15 fires/day, one open position and the cool-off bind in shadow. Tests: unit. Class: shadow.
F8 — drive ladder symmetry (ARM). Where: shared ladder exits.py:2125 rungs 5-7 (TARGET +50%, QUICK_PROFIT max($12, 4%), STOP -25%). Change: arm opening_drive@sym12 with QUICK_PROFIT = +12% and STOP = -12% via two settings scoped to the arm. Tests: unit. Class: shadow.
F9 — re-fire in shadow. Same change as E9. F10 — risk rules on what-if rows. Where: learning/shadow.py:941-1010 (drive what-if), signal_desk.py:132-137 (desk what-if skips rules). Change: run R3, R9, R17, R18 on each what-if candidate; store the refusal in the row (risk_rule), keep the row, and let the grader exclude risk_rule != null rows from the ledger. Tests: unit. Class: shadow.
F11 — half-day window. Where: opening_drive.py:1295-1301 (open + 360 min). Change: end = min(open + 360 min, session close - 20 min) using the exchange calendar (RULES-8, live 21 Nov). Tests: unit with a 13:00 close. Live check: Fri 27 Nov: no drive fire after 12:40. Class: shadow. Build before Thursday night.
F12 — retire learned_15m. Where: macd_rsi_watch.py:596-600, macd_rsi_watcher.py:418-419. Change: setting macd_rsi_watch_learned_15m_enabled False; remove the unused macd_rsi_watch_stop_bp. Class: shadow.
F13 — macd_rsi only in the last hour (ARM). Change: arm macd_rsi@last_hour with macd_rsi_first_signal_min = 330 and last_signal_min = 385 scoped to the arm. Class: shadow. F14 — drop or keep opening_drive. Operator decision; if dropped, opening_drive_enabled False and its what-if staging off; its record stays.
14.G Time bombs and text
G1 — R17. Where: rules.py:1381, events.py:601-625, earnings_blackout_mode. Change: new mode value window_only: refuse entries from 14:00 on an after-close report day until the report, and refuse any contract expiring inside the 2 trading days after the report; stop refusing contracts merely because they span the report. With no earnings row ahead, refuse nothing and WARN daily (instead of refusing everything). Tests: unit for each branch and for the empty-calendar case. Live check: no refusals with reason R17 before 23 Jan 2027. Rollback: mode same_day. Class: buys. Operator decision; the report says the operator already asked for "it have to trade all year" (22 Nov 13:42:54).
G2 — config_sync deletes the 0.15 row. Where: config.py:1861 (default 0.20), config_sync --apply. Change: DEFAULTS long_term_stop_fraction = 0.15 and a CHANGE-LEDGER row; or a pinned_settings list that --apply never deletes. Tests: unit for --apply dry run. Class: process.
G3 / D17 — 2027 rows. As D17. G4 — half day. As F11 plus a dry run of long_term's 12:29/12:40 path with a fake calendar. G5 — text drift. docs/long-term.md (stop 0.25 -> "see settings"), docs/macd-rsi.md (window, 12 stages, $30 rule, fires cap), signal_desk.py:44-47 header, config.py:1506-1516 comment, opening_drive.py:839 docstring; add a test that greps docs for numbers that must match DEFAULTS. G6 — reviews from the table. The last-L4 line in the review is a query on capability_event. G7 — float. One setting float_usd read by R21, R15 and the page; the capital-event logic writes it; the boot line prints it. G8 — rate caps. As D10.
15. Self-correction: how the bot detects its own errors and stops repeating them
The operator's requirement: "even if it makes errors, it has to be able to correct it, so that it doesn't make the same mistake every day." There are two kinds of error and they need two different loops. Mixing them is how the current system ended up with 24,208 unit tests and no idea whether it is losing.
15.1 Operational errors (the bot did not do what its rules say)
Examples from the record: stops not acting because the book was stale (17 Nov); 34 blind minutes after a 401 (23 Nov); a lot held past the bell; post-mortems blank from a clock drift; entry orders cancelled; the 06:00 restart not happening. These are detectable the same day and must be fixed by code, never by a rule change.
Build: an invariant checker (src/tbot/ops/invariants.py, run every cycle and once after the close), each invariant with a code, a severity and an action:
Code
Invariant
Checked
Action when broken
INV-01
Every held long_term lot has a bid <= 30 s old
each cycle
WARN; after 3 cycles, ERROR + the entry stage refuses (R-F)
INV-02
No long_term lot open after 16:00:30 ET
after close
ERROR; next-day review item; B10 path must fire at 15:50
INV-03
Every stop sale filled within 2 cycles of its verdict
after close
ERROR with the lot and the ticks; feeds B7's calibration
INV-04
Every entry order has a why, an entry_record, a quote stamp and an open_source
each cycle
ERROR; the order is still sent, the gap is logged
INV-05
Host clock offset < 1 s
boot + hourly
ERROR; entries refused (R-H)
INV-06
A boot line exists by 06:05 ET on a trading day
06:05
alert (push/email, VERIFY the alert path the host has)
INV-07
Chain read time < wall; 429 count = 0; breaker-open seconds per endpoint < 300 per day
after close
WARN; D2/D3/D10 calibration
INV-08
Every what-if row has pnl_ladder, fees, grader_version
nightly
ERROR; the nightly loop refuses to score until fixed
INV-09
Settings loaded from Postgres (not the cache)
boot
WARN; review item
INV-10
No two trading changes landed in one restart
pre-restart
the restart script refuses
INV-11
Every P&L figure on the page carries n and SE
page build
the panel shows "n/a" rather than a bare number
INV-12
The registered control is unchanged (hash of its rule file)
nightly
ERROR; the arm comparison is void until re-pinned
Every broken invariant writes one row to ops_incident(date, code, detail, resolved_at, resolved_by_commit). The same-mistake rule: the daily review lists every code that fired on two consecutive days with no resolved_by_commit; that list is the first item of the next build, before any feature. This is what "it shouldn't make the same mistake every day" means in code: a mistake is a row, and a repeated row blocks new work.
15.2 Strategic errors (the rules did what they say, and lost)
Examples: Monday's four calls, Tuesday's whipsaw. These are not detectable the same day: a losing day is not evidence that a rule is wrong, and a winning day is not evidence it is right (Friday). The only loop that corrects strategic errors is the paired forward test of section 9 plus the backtester of 13.4. The bot "learns" a strategic correction when, and only when, the edge ledger flips enabled on a cell. What the bot must never do is what it did on 18 Nov and 24 Nov: change a rule because yesterday lost.
Build: the correction loop (nightly, after E1 is installed):
1.  Grade today's rows with the real ladder (E2).
2.  Update the edge ledger per (signal, regime, instrument) with n, mean, SE.
3.  For each registered arm: compute the paired difference against the control; if n >= 30 and the lower bound > 0, write a promotion_candidate row and stop (the operator promotes); if n >= 30 and the upper bound < 0, write killed and disable the arm.
4.  For the live control: if its own lower bound < 0 at n >= 60, write demotion_candidate (operator moves it to shadow).
5.  Print the review: P&L with n and SE; invariants fired; arms' status; the repeated-mistake list; the next decision needed from the operator, in one line.
No step of this loop changes a paper setting. The operator does, by writing the one-line approval the CHANGE-LEDGER requires. That is deliberate: an automatic loop that changes trading rules on 30 observations is an automatic way to overfit.
15.3 What the bot does during an error it cannot fix
Situation
Behaviour
Spec
Held lot cannot be priced
hold; try every 5 s; no new entries; sell on the first fresh bid if the stop or target is crossed; must-fill at 15:50 regardless
D1, D2, B8, B10
Chain book refused
exits from the held-only book; no entries
D1, R-F
Clock bad
no entries; exits unaffected
D11
Calendar empty ahead
WARN daily; trade (G1 window_only)
G1
Nightly loop did not run
ERROR at boot; trading continues on yesterday's settings; the review says so
E1
3 stops already today
no entries; exits unaffected
C4
Rate limit hit
per-endpoint back-off; other endpoints unaffected
D2, D10
15.4 Why this is enough, and what it is not
With 15.1 the bot stops repeating operational mistakes within one day, because a repeat blocks the next build. With 15.2 it stops changing rules on noise, which is the strategic mistake it has been repeating. What this does not do is guarantee profit: a correctly self-correcting bot can conclude, correctly, that it has no edge on TSLA options and should be flat or elsewhere. Section 13 says where "elsewhere" is.
