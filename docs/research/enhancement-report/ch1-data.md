# Chapter 1. Data: what we store and what we need

Sun 15 Nov 2026, markets closed. Report only; no repo file changed; no profit is promised. Tags: [V] verified (report and section, file:line, or query); [NV] not verified. Tiers: T1 own data, T2 primary source or paper, T3 secondary, T4 reasoning or my arithmetic. "Ledger" is `~/.trading-bot/tbot.sqlite3` (`ledger.sqlite3` is a 0-byte stub [V ls]). Counts are live and drift.

## 1 Answer first

1. The option book is thin. Over 35 sessions (28 Sep to 13 Nov) it holds 6,462 of 13,650 possible in-session Webull snapshots (47.3%). Only 13 sessions reach 300 minutes; 11 reach 90% [V C2-04, C2-07].
2. Two causes, in two periods. Host power loss and sleep explain 65.8% of lost minutes (October). Chain refusals explain 31.9% (2 to 13 Nov): request time doubled against a fixed 10 s sequential budget [V C2-09, C2-11]. A higher Webull rate cap does not fix this [V C2-28].
3. The 21 Oct earnings window is missing because the host died on battery (1%) from 19 Oct 19:36 ET to 22 Oct 13:00 ET [V query, C2-08]. Buying the 20 to 23 Oct OPRA data costs about $1.16 (guard reserve $1.45), after a free quote and the operator's approval [V C2-32].
4. Capture at decision time is thin and unproven live: 66, 74 and 0 feature rows; no settings history; one event per order; "no partial fills" is false; 110 shadow rows are UNKNOWN with no reason [V I1 F15, C6 A7, C3 X4-12].
5. One disk holds everything: no scheduled backup, no Time Machine destination, newest ledger copy 11 Nov [V C2-19]. Vendor facts changed: do not poll the Cboe delayed JSON; VIX needs a terms step; multi-week history costs $55 to $81, not "$31 to $50" [V C2-37, C2-36, C2-33]. No source here has a measured edge; new data buys measurement, not profit.

## 2 How it works today

### 2.1 Inventory of every store (corrected counts)

| Store | Rows or size | Dates (2026) | Writer to reader | Status |
|---|---|---|---|---|
| Ledger `tbot.sqlite3` | 57 tables (58 with `sqlite_sequence`), 20 empty, 262 MB, news about 204 MB [V C2-01, C2-22, C2-44] | 13 Sep to 15 Nov | many to many | Live, WAL; 14 tables mirrored |
| `fill`, `order_events`, `decision`, `trade_postmortem` | 163 fills (158 Webull, 5 simulator); 288 order events (283 Webull), all `seq` 0; 114 decisions, all `buy`; 80 postmortems: 43 complete, 5 partial, 32 unavailable [V C6 A1, A5, 1.1; query] | 14 Sep to 12 Nov | `storage/trades.py`, `postmortem.py` to roundtrips, app, learning; `decision` has no reader in `src/` [V I1 F20] | Live |
| `account_snapshot` | 48,862, one row a minute incl. weekends [V query, C6 M9] | 20 Sep to 15 Nov | trades to trades | Equity only; no float/reserve split |
| `chain_summary`, `gex_levels` | 13,908 each; cboe_delayed 1,844, nasdaq_chain 5,421, webull_chain 6,643 [V query] | 13 Sep to 13 Nov | history to app, jev_inputs | Tiers overlap 25 and 28 Sep [V C6 M8] |
| `rejection`; news | 39,145 (30,528 `NO_CANDIDATE`); `news_item` 169,055, 80,176 distinct titles; `bing_news` 83,860 rows, 1,088 titles [V C2-22] | 14 Sep to 15 Nov | trades, news_store | Counts inflated; titles only |
| Shadow evidence | `shadow_prediction` 1,243 (588 WIN, 592 LOSS, 63 UNKNOWN) [V C6 G1]; `long_term_prediction` 699, all `hold_hours` 1.0 [V C2-20]; `signal_reading` 3,293; `macd_rsi_bar` 908 | 17 Sep to 13 Nov | shadow to tuner | long_term graded at 1 h |
| Feature tables | `shadow_decision_features` 66; `long_term_decision_features` 74; `signal_desk_decision_features` 0 [V C3 X4-12] | 10 to 13 Nov | shadow to display, tuner | signal_desk never live |
| Path tables | `position_price_snapshot` 2,319 (14 lots); `post_exit_price_trace` 399 (6 lots); `exit_shadow` 136 [V C2-23] | 29 Oct to 12 Nov | engine to nothing, by test | Thin, stale quotes |
| Health, spend, arms | `host_gap` 29 rows; `databento_spend` 125 (116 SETTLED, 9 RESERVED) [V C2-17]; `vrp_shadow_structure` 56 rows, opened at 00:00 ET and on weekends [V C2-21] | Sep to Nov | CLIs, vrp_shadow | VRP rows invalid |
| Parquet option book | 44 folders (40 weekday, 4 weekend), 44 columns, 6,368,857 rows, 210,132,383 B, 33.0 B a row at C2's read; nasdaq 1,543,782, cboe 914,295, webull about 3.91 M [V C2-03, C6 H7] | 16 Sep to 13 Nov | `option_book.py` to `load_option_book` (`:860`) | Not mirrored; 13 Nov folder still changing |
| `bars/` | 83 files, 32 MB. TSLA 390 bars on 34 of 35 files (28 Sep has 30); SPY, QQQ 24 files each, 23 full [V C2-15] | 28 Sep to 13 Nov | bar_book | 20 to 22 Oct backfilled on 22 Oct [V C4 M1] |
| `lab_events.jsonl` | 57,473 lines, 28.8 MB; 29 books in journal, 27 in registry, 21 traded; 547 closes [V C6 G4, G6] | 14 Sep to 13 Nov | Strategy Lab | Live |
| Record-only logs | `held_watch` 8,583 lines; `market_detail` 5 files; `macd_rsi_watch` 4.6 MB [V I1 F10] | 19 Oct to 13 Nov | watchers | Follow chain gaps |
| `databento_cache` | 22 GB: 98 `.bin` (15.7 GB), 62 `.csv` (7.6 GB, duplicates). OPRA cbbo-1m: 30 historic sessions (2018 to 2024) and 19 requests in 2026 covering 34 sessions, last data date 9 Oct [V C2-18, M12]. TSLA tape 1,730,015 rows, 2,019 dates [V C5 N1]. SPY and QQQ tapes: 18 SETTLED requests (about $2.48), files missing [V C4 C42] | | databento CLI | Research only |
| LLM, JSON, log | `llm.sqlite3` 5 `jev_view` rows [V C2-43]; `lessons.json` 83; `event_study.json` as_of 3 Oct; `webull_listing.json` 4,976 contracts, overwritten daily; `tbot.err.log` 209 MB, never rotated [V I1 F1, F22] | | | No listing history |

Disk: the data volume was 93% used with 32 GiB free at 02:20 ET [V C2-38]; I read 92% and 36 GiB at 02:36 ET [V df]. Stray: 0-byte `ledger.sqlite3`, `tbot.db`, repo-root `tbot.sqlite3`; `strategy_space/` (feature removed 12 Nov) [V ls].

### 2.2 The thin option book and its causes (corrected)

One snapshot a 60 s cycle. A row is one contract with abs(delta) 0.02 to 0.70 and DTE up to 105 (`config.py:1963`). Webull rows carry bid, ask, sizes, last, volume, OI, IV, greeks and quote age on 100% of rows [V I1 F4].

| Fact | Corrected value | Source |
|---|---|---|
| In-session Webull snapshots, 35 sessions | 6,462 of 13,650 = 47.3% = 16.6 full sessions | [V C2-04, C6 H1] |
| Sessions by coverage | 11 at 90%+, 6 at 50-90%, 6 at 10-50%, 12 under 10% | [V C2-04] |
| Full 390 snapshots | 1 session (30 Sep). 300+ min: 13 Webull sessions ("15 of 38" pools two delayed days). 370+ min: 9 | [V C6 H7, C2-07, C4 C38] |
| 10 to 13 Nov | 30, 81, 71, 32 (09:30 to 15:59). With the 16:00 minute: 31, 82, 78, 34. I4's 39, 90, 87, 44 counts all hours | [V my parquet recount, C2-06, C4 C57] |
| Quote age, wing vs body | median 183.4 s vs 5.6 s on 29 Oct; 303.3 s vs 8.8 s on 5 Nov | [V C2-13] |

Loss split of 7,188 missing snapshot-minutes [V C2 section 2.5]:

| Cause | Sessions | Minutes | Share |
|---|---|---|---|
| Bot absent, asleep or halted (under 135 in-session cycles) | 13 in October | 4,727 | 65.8% |
| Chain refused, bot running | 2 to 13 Nov (10) | 2,293 | 31.9% |
| Other | 12 | 168 | 2.3% |

Host power: 24 of 29 `host_gap` rows say lid closed on battery. The 19 Oct row (65.4 h) shows battery 1%, lid open [V query]. `caffeinate -dim` cannot hold a lid-closed sleep on battery; no in-session gap since 30 Oct [V C2 M3].

Refusals: in-session refusals per day, 2 to 13 Nov: 81, 251, 172, 78, 190, 164, 356, 308, 316, 357. Snapshots plus refusals equal 386 to 391 each day [V C2-10]. Mean seconds per request (successful cycles only, so lower bounds): 0.19 (28, 29 Oct), 0.27 (2 Nov), 0.38 to 0.48 (4 to 13 Nov). The loop is sequential with `BUDGET_S = 10.0` (`webull_chain.py:170`). On 12 Nov 10:31:02 only 140 of 278 symbols went out. The rate limiter logged "spent" 0 times on 10 to 13 Nov [V C2-11]. Why latency doubled is [NV].

### 2.3 The 21 Oct hole

No chain, account or signal row exists from 19 Oct 19:36 ET to 22 Oct 13:02 ET (last `account_snapshot` 19 Oct 23:36:00 UTC, next 22 Oct 17:02 UTC [V query]). `host_gap` gives the cause: battery 1%, discharging. No fill exists 16 to 23 Oct, so no position was exposed [V C4 M1]. (C4 M1 says "down from 19 Oct 16:02"; I use the ledger stamps.) TSLA bars for 20 to 22 Oct exist because the feed backfilled them on 22 Oct 13:02 [V C2-12]. Tesla's 8-K (Items 2.02, 9.01) was accepted 21 Oct 20:41:42 UTC (16:41 ET), an upper bound on release time [V C2-12, C4 C20]. The reaction window, 22 Oct 09:30 to about 10:45 ET, is absent; no option price exists for the print. The OPRA fallback in plan N2 was not bought: no OPRA request names a data date after 12 Oct [V C2-12].

### 2.4 What is recorded at decision time, and what is not

| Strategy | Recorded | Not recorded |
|---|---|---|
| opening_drive (shadow since 29 Oct) | `shadow_prediction`: bid, ask, mid, greeks, IV, spot, confidence, risk verdict, 1-hour result. 66 feature rows, 10 to 13 Nov, all `opening_drive_confidence_refused` [V I1 F15, C3] | Features for the 62 real Webull trips (63 with the simulator); dial values; sizes in the row; gamma regime, news, VIX, SPY |
| long_term (real paper) | 699 prediction rows; 74 feature rows; 12 real trips | `why`, `quote_age_s`, `underlying_age_s` on 4 of 74 rows; `confidence` NULL on 699; greeks in order meta on 4 of 12 entries [V C2-20, C1 s4] |
| macd_rsi; signal_desk | 908 bars (11 with a signal, 1 filled); 3,293 `signal_reading` rows | signal_desk feature table 0 rows; no `signal_reading` after 12 Nov |
| Strategy Lab | 55,056 beats, 547 opens and closes | iv, sizes, indicator values, path, refused-candidate result |
| All | | Settings in force; VIX or SPY context; event id; shared key. `decision` has 114 rows against 145 entry orders [V C6 M10; cause NV] |

Also:

1. All 288 order events have `seq` 0 [V C6 A5].
2. Touch fields exist on 155 of 158 Webull fills [V C6 A3].
3. Fifteen filled 2- or 3-lot exit orders each booked 1 contract (18 to 29 Sep). No venue reply is stored [V C6 A7].
4. 88 Webull fills (to 1 Oct) carry modelled fees; 70 (5 Oct on) carry venue-recorded fees [V C6 E2].
5. Live signal rows exist only at chain quality 0.60 or better, so they are a selected subset [V C4 C37].

### 2.5 Data quality and tier mixing

- Three tiers: Nasdaq (modelled greeks, to 20 Sep), Cboe (15-minute delay, to 28 Sep), Webull (real time from 28 Sep) [V C6 1.3]. CLAUDE.md section 5 forbids pooling.
- Headlines already pool: "35 independent windows" for opening_drive is 14 delayed plus 21 real-time; neither reaches 30 [V C6 C4, M7].
- The 13 Nov folder is re-written on a closed Sunday: two `part-webull_chain-2026-11-13T21-00-03...` files re-record Friday's frozen snapshot (`data_age_s` 121,928). Duplicates rose from 272 (1.8%) to 575 (3.8%); two `chain_summary.recorded_at` values changed; writer [NV] [V C2-14, C6 M2].
- The tape is not split-adjusted (2020-08-31 5:1, 2022-08-25 3:1); 4 undefined-price rows, all after hours [V C4 s1, M11].

### 2.6 Backups and the Postgres mirror

Postgres mirrors 14 ledger tables (`postgres.py:400-458`), queue 0 pending. It also holds `bot_config`, one row a key, no history (`config_table.py:985-992`) [V C2-19, C2-41]. Not mirrored: book, bars, Lab, held_watch, market_detail, shadow and news tables. One new ledger table used 18.02 s of a 19 s reconnect budget (now 21 s, `postgres.py:255-290`) [V I1 F14], so bulk capture belongs in a local file.

No code schedules a backup. `tmutil` shows no destination; git remote `backup` is on the same disk. Newest ledger copy: 11 Nov 21:07 (`quick_check` ok, 157 fills vs 163). `backups/` (2.3 GB) ends 19 Oct. `docs/audit/` is git-ignored: 0 of 305 research entries tracked [V C2-19, C3 M6].

## 3 What the evidence says

### 3.1 Stage 1 and 2 claims the challenge changed

| Claim | Corrected | Ref |
|---|---|---|
| "Raise Webull cap to 300; denser book, free" (X5-1, DO) | REFUTED as a fix: limiter never bound; the 10 s sequential budget did. Now STUDY | C2-28 |
| "Poll Cboe delayed JSON, 8 calls a cycle" (I1-7, DO) | REFUTED: the repo's own note quotes Cboe "STRICTLY PROHIBITED ... AUTO-EXTRACTION"; host now answers 307 | C2-37 |
| "$31 to $50 buys multi-week history" (X5-4) | Parts add: $55 to $81; 10-minute alignment may quote a slice at 10 times bytes | C2-33 |
| "Databento settled $32.03; $1.60 per GB" | Guard counts $33.00; quote basis $26.40; bill [NV]; price $2.00 per GiB | C2-17, C2-31 |
| "MAE/MFE not stored" (CLAUDE.md:785-796) | Incomplete: paths stored (2,319 rows); no value computed; no module may read them | C2-24, C5 C72 |
| "No partial fills"; "24 to 27 orders a day" | 15 multi-lot exits booked 1 lot. I recomputed 283 Webull orders on 25 Eastern days: mean 11.3, max 40 (C2-34: 10.3, 43 by another day rule). Far under 390 | C6 A7, A9 |

### 3.2 Webull limits: what they fix and what they do not

| Fact | Status |
|---|---|
| Changelog 17 Oct 2026: non-display production limit 300/60 s. Option snapshot (`/market-data/options/snapshots/list`) 300/60 s; contract list (`/trading/instruments/options/contracts/list`) stays 60/60 s [V C2-25] | CONFIRMED |
| Constants: `SNAPSHOT_REQUESTS_PER_60S = 60` (`webull_chain.py:261`), `LISTING_REQUESTS_PER_60S = 60` (`:354`, right), stock snapshot 30 (`:335`). The 27/28 Oct decision used the 27 Sep table, replaced 17 Oct [V C2-26, M10] | Doc gap, not a fault |
| Our key may not be "Non-Display (Retail)". No page maps an app_key to a class; entitlement "OPRA Real-Time Non-display" is live since 24 Sep [V C2-27] | UNVERIFIABLE |
| Only 2 vendor 429s in 1.6 M log lines (1 Oct 10:54 ET, 13 Oct 07:00 ET) [V C2 M9] | Only live evidence |
| A higher cap fixes the thin book | REFUTED (C2-28) |
| A higher cap allows a larger sweep | PARTLY: 249 calls cover 4,976 contracts, 50 to 125 s at 0.2 to 0.5 s each, over the 10 s budget; cap share 28% at 60, 5.5% at 300 [V C2-42] |

### 3.3 Vendors (fetched 15 Nov 2026, USD)

| Item | Verified fact | Terms and verdict |
|---|---|---|
| Databento OPRA Standard | $199 a month (blog 3 Jun 2025); personal licence $1.25 a device plus 2.9% Stripe fee: $200.29 if the fee skips the $199. $125 credit: first month only, expires in 6 months; balance [NV]. Plus and Unlimited prices [NV] [V C2-29, C2-30] | Personal licence "own investment decisions, research". Free L1 history on Standard [NV] |
| Databento history, per GiB | CBBO-1m $2.00; TCBBO $210; Trades $280; OHLCV-1s/1m $280; OHLCV-1h/1d $600; Definition $5; Statistics $11; CMBP-1 $0.16. One TSLA session about $0.28209 [V C2-31, C2-32] | Before 2023-03-28 subsampled; splits change symbols |
| Databento ledger | 110 rows say "held at the reservation ... none was measured" [V C2 M4] | Show quote basis, reserve basis, "bill unknown" |
| ThetaData | Free EOD from 2023-06-01, 30 req/min (page also says "1 year"). Value $40 (1-minute NBBO, from 2020). Standard $80 (tick, IV, chain snapshots, from 2016). Pro $160 [V C2-40] | "Personal use only"; terminal need [NV] |
| ORATS | $199 (20,000 requests, EOD to 2007), $299, $599 (1-minute from Aug 2020), $899 [V C2-40] | Smoothed IV is a modelled tier |
| Massive $199, Alpaca $99, Tradier Lite $0 plus $0.35 a contract, IBKR OPRA L1 $1.50 [V C2-40]; LiveVol, OptionMetrics, DataShop [NV] | Live feeds | Not needed |
| OPRA fee schedule | Category 1 non-display fee waived for one natural person, not a broker-dealer, 390 orders a day or fewer [V C2-34] | We are near 11 a day |

### 3.4 Free sources: terms and robots

| Source | Finding | Status |
|---|---|---|
| `developer.webull.com` | robots 404 (no rule). FAQ lists "algorithmic or quantitative trading" and "backtesting pipelines". Agreement shown only at key registration [V C2-39] | In use; storage terms [NV] |
| Cboe delayed-quote JSON | Auto-extraction "STRICTLY PROHIBITED"; IP blocks [V C2-37] | REJECTED |
| Cboe index CSVs (VIX from 1990, VIX9D 2011, VIX3M 2009, SKEW 1990; 13 Nov: 19.30, 17.82, 20.62, 147.14) | Files exist [V C2-35]. robots 403 (no rules). `cboe.com/terms` bars storing the Materials in an electronic retrieval system; `/use-of-content` needs prior approval [V C2-36] | CONDITIONAL, leaning adverse |
| FRED VIXCLS | One day behind; "reprinted with permission"; free key; `realtime_start` gives point-in-time; robots allow [V X5 F34] | Terms re-check [NV] |
| Webull calendar and option-bar endpoints | Calendars 300/60 s; entitlement [NV]. Option bars: 180 days of minute bars, trades only, no bid or ask [V C2-39] | Closed-day probe |

### 3.5 What data can and cannot do

The ledger found no tested idea with a measured edge. Data was never the binding constraint; one stock, one calm regime, 33 option sessions and the spread were [V X5 F48]. Already tested, null: options-derived predictors (T05: 0 of 10 survive Holm, 8 sessions), SPY and QQQ context (M6: 0 of 8; M4: 0 of 24), passive fills (N3). New data earns a place only if it adds independent observations, closes a measured hole, or gives a second source [T4, X5 F49]. A hold of a month would give one window per 4 weeks, so 30 such windows would need about 120 weeks forward [T4, X5 F50]. But real `long_term` lots lasted 0.1 to 69.4 hours, because the +15% and -20% exits hit fast. At today's rate, 30 windows take about 14 trading days, all in one regime (ch2 BUY-2; review R-05). Bought history is the fast route only for month-long holds or for a second regime.

## 4 Gaps and enhancement points

Every row is capture, measurement or reporting; none changes a trade. "Rules" are CLAUDE.md section numbers (1 time, 2 data honesty, 3 model boundary, 4 risk, 5 learning integrity, 6 resilience, 7 interface, 8 honesty). "None acts" means no decision path reads the data.

| Global ID | Source IDs | What | Challenge status | Tier and n | Why it matters | How to close it (no code) | Rules | Prior work | Eff | Risk | Verdict | Gate before it may act |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DATA-1 | I1-1b, X3-3, X5-2, X2-3, C1 M2, C4 M2 | Per-cycle chain log; per-session completeness and freshness report | CHANGED: cause half found (C2-11) | T1; 35 sessions | Held-lot quotes were fresh (30 s or less) in 7 to 21% of cycles on 10 to 13 Nov (C1 M2); 20.4% of quotes were older than 30 s on 5 Nov (C4 M2) | New local file, not `schema.sql`: calls, symbols sent, s per request, status, coverage. Daily report: Webull-only snapshots, lost minutes by cause, share of held-lot quotes over 30 s. "Complete" = 370+ min. Guard: `test_a_session_under_370_minutes_is_not_called_complete`. Rollback: delete file | 2, 5, 6 | LEDGER T11; `host_gap` | S | Low | DO | None acts |
| DATA-2 | I1-1c, I4-10 | Store the partial book of a refused cycle as its own tier | SURVIVED (C3) | T1; 10 sessions | Refused cycles fetched 14 to 73% of the hot band (I4-10); today it is dropped | Write beside the chain builder with a coverage stamp; 90% floor stays. Guard: `test_a_partial_book_row_is_never_read_by_a_decision`. Rollback: setting off | 2, 6 | none | M | Medium: money-path module | STUDY | Verifier; replay shows decisions unchanged; flat restart |
| DATA-3 | X5-1, X5-2, I1-1c | Redesign the chain time budget | CHANGED: "raise the cap" REFUTED (C2-28) | T1; 10 sessions; 0.18 to 0.38-0.48 s a request | Cause of 31.9% of lost minutes | Operator picks one: parallel dispatch inside the cap; budget sized to measured latency; smaller hot band. `webull_chain.py` `BUDGET_S` (:170), `_ask` loop. Guard: `test_a_higher_snapshot_cap_alone_does_not_dispatch_more_symbols_in_the_budget`. Rollback: constants | 2 ceiling, 6 | `webull_chain.py:197-208` | M | High: money path | STUDY | Operator's word; verifier; replay on recorded latency; flat blue-green restart |
| DATA-4 | X5-1, C2-26, C2-27 | Prove our key's ceiling; date the rule text | CHANGED: DO to STUDY | T2 page; key class UNVERIFIABLE | CLAUDE.md s2 and `webull_chain.py:262-266` quote a replaced table | Closed-day probe, reader paused (429 at 61 in 60 s means 60; none near 300 means 300), or ask Webull. Dated line only on the operator's word | 2 ceiling, breaker | `docs/audit/webull-rate-limits-2026-09-27.md` | S | 429 opens a 900 s breaker; IP-block warning | STUDY | Operator decides constant; no profile pin exists |
| DATA-5 | I1-1a, X1-4, C4 M1, C2 M3 | Keep host powered; event-day check | SURVIVED, narrowed | T1; 29 gaps, 24 lid-closed on battery | Host loss caused 65.8% of lost minutes and the 21 Oct hole | AC power, lid open in session. T-30 min check before an event (fresh book write, host awake, disk) with a stale banner. Next events: deliveries 2 Jan 2027 (a Saturday; doubtful), earnings 27 Jan 2027 (unconfirmed). Guard: `test_an_event_day_with_no_fresh_book_write_shows_a_stale_banner` | 2, 6, 7 | 16 Oct capture plan failed | S | None | DO | None |
| DATA-6 | I1-2, X5-3 | Buy OPRA cbbo-1m and definitions for 20, 21, 22, 23 Oct | SURVIVED (C2-32) | T1, T2; 4 x $0.28209 + $0.034 = $1.162; reserve $1.453 | The one earnings print in the option era has no option price (IV crush n=1) | Free `get_cost` first; one session a request; tier O apart from tier W. Disk about 0.6 to 0.9 GB | 2 tiers, 5; $100 guard | LEDGER N2, not done | S | Tiny spend | DO | Operator approval |
| DATA-7 | X5-4, X1-9, X4-13, I4-22, C4 M5 | Multi-week history; fill 12 Oct to 13 Nov; SPY, QQQ tapes | CHANGED: cost restated | T2, T4; stamps $31.3 ($19.6 to 52.9); entry windows $25.5 to 51.0; both $55 to 81; guard may count $67 of $67 room | The fast route to 30 windows of month-long holds or of a second regime. Real lots lasted 0.1 to 69.4 hours, so forward data gives 30 windows in about 14 trading days, in one regime (review R-05) | Free `get_cost` for a 1-minute slice at 10-minute-aligned times first. Join per day on `raw_symbol`. Gap fill: 21 sessions, about $6.1 [T4]. SPY/QQQ re-buy about $2.48 only for a frozen test. Raise `databento_budget_usd` (`config.py:1911`) only after the quote. Disk [T4: cost / $2 per GiB]: stamps and definitions 5 to 11 GB, entry windows 13 to 26 GiB; keep needed rows only | 2, 5; spend guard | LEDGER N1, RP-1 | M | Money; disk; data before 2023-03-28 subsampled | STUDY | Frozen pre-registration; tier O apart; 30 independent windows, not days |
| DATA-8 | X5-6, X5-7, X5-9 | Second chain source (ThetaData free then $80; Tradier Lite; ORATS $199) | SURVIVED (C2-40) | T2 | No independent NBBO check (9 Nov note) | Free tiers first; own tier label | 2, 8 | none | M | Terms [NV] | STUDY | Own tier; never in one snapshot |
| DATA-9 | I1-13, X5-8, X3-11 | OPRA trades, TCBBO, or Standard plan $200.29 | SURVIVED gross; net [NV] | T2; passive-then-chase -$5.11 a trade, 33 sessions | Question N3 left open | Do nothing now | 2 tiers | LEDGER N3 (credence 2%) | M | $200; 10 to 40 GB | STUDY (low) | Frozen test first |
| DATA-10 | I1-7, I1-12, X1-1, R3-8, X3-4, X4-12 | One context row a cycle from own data: underlying bid, ask, sizes; SPY, QQQ move; TSLA ATM IV and term gap; realised-vol percentile; GEX regime; shock flag; minutes to event; optional HAR forecast | CHANGED: Cboe part removed; X1-1 PARTLY (lift 1.3 to 3.0, C4 C10) | T1; 1,918 to 2,008 days; a VIX-25 gate would block 4 trades, net +$29.46 | Nothing can be sliced by regime | Local JSONL or Parquet; None when missing. Guard: `test_a_regime_tag_reads_only_bars_closed_before_the_decision`. About 0.2 MB a day [T4] | 2, 5, 7 | M6: context 0 of 8 | M | Low | DO (record only) | No gate reads it; about 3 stress episodes a year |
| DATA-11 | X5-5, I1-7, X3-10, X5-10 | VIX-family daily values; FRED macro actuals | CHANGED: JSON REFUTED; CSV to STUDY | T2; terms lean adverse (C2-36) | Free regime label; about 4 stress episodes in 3.5 years | Ask `permissions@cboe.com`, or use FRED VIXCLS (one-day lag). Derived values only. Day D usable from the next session | 5; robots rule | `docs/research/free-us-option-chain-...md:54` | S | Terms | STUDY | Operator reads terms; no live poll |
| DATA-12 | I1-3, R1-1, I4-13, R3-10 | Append-only settings history plus daily config hash; one as-of reader | SURVIVED | T1; `bot_config` one row a key; `strategy_parameter_version` 0 rows | Outcomes cannot be tied to the setting in force | Write at `config_sync --set/--apply` and boot. New `storage/asof.py` `asof_read(rows, known_at, t)`; first callers: the two bar-journal readers (`shadow_learning/research/flip_shadow.py` near :340-418, `entry_arms.py` near :1745-1772). Guards (R1-1): `test_an_asof_read_never_sees_a_row_first_seen_after_the_decision_instant`, `test_an_unknown_known_at_is_none_not_a_guessed_date`. Rollback: keep old readers until byte-equal on 35 sessions | 1, 5 | `lessons_asof` (`reflection.py:331`) has no caller | S, M | Low | DO | Research reads only |
| DATA-13 | I1-18, X4-12, R4-5, I4-17 | Daily capture audit; reason code on every UNKNOWN row | SURVIVED (C3) | T1; 66, 74, 0 rows; 63 + 47 UNKNOWN | Working practice: run on live data before believing it | After the next close list rows per table against expected. `reason_code` from a closed list. Guard: `test_an_unknown_outcome_is_never_stored_without_a_reason`. Writers never fired: `signal_reading_hold`, `reading_prior_verdict`, `model_proposed_book` | Working practice | R4-5 | S | Low | DO | None acts |
| DATA-14 | I1-8, I1-19, C6 M10 | Nullable `decision_key`; `window_key` on resolved shadow rows | SURVIVED | T1; 114 decisions vs 145 entry orders; 36 LOSS rows share one exit snapshot | Joins use `occ_symbol` plus a time window | Local file or column; weigh the 21 s reconnect budget | 6 | 9, 11 Nov notes | M | Schema cost | STUDY | None acts |
| DATA-15 | I1-4, I2-1 | long_term forward marks at trading days 1, 2, 3, 5, 10, 20 and at target or stop; keep the 1-hour grade as a separate label | CONFIRMED (C2-20) | T1; 699 rows, 12 dates | The tuner reads an outcome the strategy never trades | Offline file from the book. A contract leaving delta 0.02 to 0.70 ends its path (censored) [T4]. Needs DATA-1 | 5 | none | M | Low | DO (capture only) | No adapting below 30 windows |
| DATA-16 | R3-1, I4-14, X3-14, I1-5 | Offline MAE and MFE table from stored paths | CHANGED: no new recorder (C4 C47, C5 C72) | T1; 14 lots, 2,319 rows (870, 154, 702, 593 by quote age); 11 disjoint windows | Measures stop overshoot and regret | Script outside `src/tbot` (`tests/test_nothing_reads_the_position_price_snapshot.py:87-95` bans readers). Quotes of 60 s or less only; censor at our exit; percentiles at 30+ windows. Guard: `test_a_quote_older_than_60s_never_sets_an_extreme` | 2, 5 | LEDGER T03 | M | Low | STUDY | Descriptive only |
| DATA-17 | I1-6, I3-5, C6 A7 | Order lifecycle and raw venue reply; per stop: bid at decision, bid at order, fill, cycle gap | NEW (C6 REFUTED "no partial fills") | T1; 288 events, all `seq` 0; 15 exits of 2 to 3 lots booked 1 | Real-money readiness needs latency and fill quality | Write the event types the table allows, in the poll loop. Guard: `test_a_two_lot_exit_that_fills_one_lot_is_recorded_as_partial` | 4 limit orders; 6 | LEDGER N3, T06 | M | Money path | STUDY | Verifier; flat restart |
| DATA-18 | I3-17, C2 M11 | Unknown is None: `or 0.0` on delta, gamma, theta (`webull_quotes.py:1389-1391`); vega 0.0 on 11 of 72 entry greeks; greeks on every entry; float/reserve split; post-exit trace for shared-ladder exits | SURVIVED | T1; 0.00% zeros in 3.91 M book rows today | Zero reads as a measurement | `*_known` flag or None. Guard: `test_a_missing_vendor_greek_is_none_not_zero` | 2 | none | S | Low | DO | None acts |
| DATA-19 | I1-9, I1-20, I4-16, C2-14, C6 M2 | Hygiene: stop closed-market re-writes of a past partition; quarantine 56 `vrp_shadow_structure` rows; key bing rows on target URL; rotate the 209 MB log | SURVIVED; NEW part (C6 M2) | T1; duplicates 272 to 575 (3.8%) in hours | Footer counts and first-seen times are unstable | Find the writer read-only first [NV]. Guard: `test_a_closed_market_cycle_never_rewrites_a_past_partition`. No bulk delete without the operator's go | 2, 5 | 9 Nov note | S | Low | DO | None acts |
| DATA-20 | I1-10 | Scheduled backups; restore test | SURVIVED, stronger (C2-19) | T1 | One disk holds the whole record | Nightly SQLite online backup after 16:05 ET; nightly copy of parquet, bars, lab, held_watch, market_detail, llm, JSON state and `docs/audit/research` to a second disk or private store; weekly restore test. Guard: `test_a_backup_that_wrote_nothing_is_reported_failed`. Not to Postgres (free tier 500 MB [T3, not rechecked]; news is 204 MB) | 6 | 16 Oct note F2 | S | Low | DO | None acts |
| DATA-21 | I1-16, I2-15, I3-13, X1-10 | Calendar CSVs into a versioned folder; `event_id` and minutes-to-event on each decision; confirm Q4 dates in January; store the front-straddle implied move at T-1 | SURVIVED | T1; 359 rows git-ignored; 14 events since Apr 2023 | R17 and event studies need slices | Copy files; add the field | 5 | 3 Oct calendar wave | S | Low | DO (calendar); STUDY (implied move) | None acts |
| DATA-22 | I1-11, I1-14 | Wing and tail sweep; archive the daily listing (`webull_listing.json`, 3.6 MB, overwritten) | CHANGED: arithmetic stale; time, not cap, limits | T1; wings about 5 min old (C2-13) | Crash puts and spread legs need the tails | After DATA-1 and DATA-3. About 4 MB a day [T4] | 2 ceiling | D1 design | M | 429 breaker | STUDY | After DATA-3 |
| DATA-23 | I1-15, I1-17, X5-11 | Low-value probes: RSS summaries; extended-hours bars (`premarket_recorder_enabled` False, `config.py:2123`); free Webull probes (expired-contract option bars, earnings calendar) | SURVIVED | T4 | No measured value | One read-only call each on a closed day; check feed terms | 3, 8 | none | S | Terms | STUDY (low) | None acts |
| DATA-24 | X5-12, X5-13 | Disk plan; non-professional status | SURVIVED | T1, T2 | Disk 92 to 93% used; OPRA waiver needs 390 orders a day or fewer | Parquet, not CSV; one stamp a day; duplicate-CSV cleanup only on the operator's go; questionnaire answered as a natural person | 8 | LEDGER actions 2, 3 | S | A wrong answer may trigger the $2,000 OPRA Category 1 fee [V C2-34] | DO | Operator |
| DATA-25 | I1-21, C2 recs 7 to 9 | Correct stale notes with dated edits (3.1; Lab roster: journal 29, registry 27, traded 21; CLAUDE.md s3 says 24) | SURVIVED | T1 | A reader acts on a false line | CLAUDE.md edits only on the operator's word | 8 | none | S | None | DO | Operator |
| DATA-26 | I2-3, C6 G15, M3 | Reconcile `lessons.json` and `calibration.json` with the ledger, read-only | NEW | T1; lessons 83 vs ledger 80 (3 pre-ledger trades); calibration 49 opening_drive lots vs 56 trips; long_term 2 vs 12 | Which store is the record | Name the 3 trades; report only | 5 | none | S | None | DO | None acts. Overlaps Ch7 |

## 5 Do not do

| Item | Why | Evidence |
|---|---|---|
| Poll Cboe delayed-quote JSON from the bot | Prohibition notice; IP block; 307; `iv30` on the VIX index is meaningless | REFUTED C2-37 |
| Raise `SNAPSHOT_REQUESTS_PER_60S` on the changelog alone | Limiter never bound; key class unproven; 429 opens a 900 s breaker | C2-27, 28 |
| Level-2 depth; contract OHLC, rho, deal_amount; borrow data | No decision uses them; sandbox refused depth above 1 | I1-14, I1-12 |
| Live pre-market volume feed for the 8x flag (X1-14) | Flags 0.4% of sessions; split-adjusted 7 flags, 0 of 7 hit 4%; recorder off | C4 C06 to C08 |
| A second live OPRA stream (Databento, Alpaca, Massive, IBKR) | Live speed is not the constraint; median quote age 5 to 6 s | X5-14, I4 F6 |
| OptionMetrics, Nasdaq Data Link, LiveVol, DataShop, FINRA, `www.sec.gov` scraping; IV rank on own history; qlib `.bin` store | No priced path, unclear terms, 44 folders too short, cannot hold a short leg | X5-15, I2-10, R1-8 |
| Learning tables into the Postgres mirror | 500 MB free tier [T3]; news alone 204 MB | I1-10 |
| Quoting "$31 to $50", "settled $32.03", "$1.60 per GB", "disk 26%" | Refuted | C2-33, -17, -38 |

## 6 Data to store or add (ranked)

| # | Field | Source | Cost | Terms | Storage a day |
|---|---|---|---|---|---|
| 1 | Chain request log (calls, s per request, status, coverage) | own loop | $0 | own | about 40 KB [T4] |
| 2 | Settings changes and daily config hash | own | $0 | own | under 10 KB |
| 3 | OPRA cbbo-1m and definitions, 20 to 23 Oct (tier O) | Databento | $1.16 (reserve $1.45) | personal licence [V] | one-off 0.6 to 0.9 GB |
| 4 | Context row, incl. underlying bid, ask, sizes | Webull (already fetched), bars | $0 | Webull storage terms [NV] | about 0.2 MB [T4] |
| 5 | long_term forward marks | recorded book | $0 | n/a | about 35 KB [T4] |
| 6 | Order lifecycle, venue reply | own broker | $0 | n/a | under 50 KB [T4] |
| 7 | Backups | second disk | disk price | n/a | about 15 MB [T4] plus 262 MB per full ledger copy |
| 8 | Calendars with `event_id` | own files | $0 | public | about 0 |
| 9 | Multi-week OPRA history | Databento | $55 to $81 one-off (guard $67) | personal licence | one-off 5 to 10 GB stamps, 13 to 26 GiB windows [T4] |
| 10 | VIX family | Cboe CSV or FRED | $0 | CONDITIONAL | under 1 KB |
| 11 | Wing sweep; daily listing; news text; extended-hours bars | Webull; RSS | $0 | as Webull; feed terms [NV] | about 4 MB; 3.6 MB; 0.7 MB; 0.2 MB a symbol [T4] |
| 12 | OPRA trades or TCBBO | Databento | $200.29 a month | personal licence | 24 to 160 MB [NV: print count assumed] |

## 7 Order of work and dependencies

1. Now, no code: AC power and lid (DATA-5); free quote and approval for 20 to 23 Oct (DATA-6); Databento questionnaire (DATA-24); backup job (DATA-20).
2. First build window (market closed, bot flat): DATA-1, 13, 12, 18, 19; then DATA-17 with a verifier; then DATA-10, 15, 21, 16.
3. DATA-3 follows the DATA-1 measurements and the operator's choice; DATA-2 and DATA-22 follow DATA-3; DATA-15 needs DATA-1 coverage.
4. DATA-7 needs a free quote, a disk plan (DATA-24) and a frozen test plan. DATA-8 and DATA-9 follow DATA-6. DATA-11 waits for terms.

Constraint: no build, review or merge from 09:30 to 16:00 ET on a trading day (CLAUDE.md working practice). The 06:00 daily restart runs whatever is on disk (53 modified files [V C1 M4]), so merge only when closed and flat.

## 8 Questions only the operator can answer

1. Approve the free Databento quote and a purchase of about $1.16 (reserve $1.45) for 20 to 23 Oct?
2. After a quote, raise `databento_budget_usd` above $100 for $55 to $81 of history, given the disk need in DATA-7?
3. Cboe: write to `permissions@cboe.com`, use FRED VIXCLS, or skip VIX?
4. Chain budget: parallel dispatch, a time budget sized to latency, or a smaller hot band? Keep the 90% floor?
5. Webull ceiling: probe on a closed day with the reader paused, ask Webull, or leave 60? May CLAUDE.md section 2 get a dated line?
6. Where should backups go? May duplicate Databento CSVs be archived?
7. Will the host stay on AC power, lid open, in session? Will you answer the Databento questionnaire as a natural person?
8. May stale lines in CLAUDE.md (MAE/MFE sentence, Lab roster, Webull table) be corrected?
9. Spend on a second source only after the free tiers fail?

## 9 Source ID map

| Source IDs | Fate |
|---|---|
| I1-1 | MERGED into DATA-1 (b), DATA-2 (c), DATA-5 (a) |
| I1-2, 3, 4, 6, 8, 10, 11, 16, 18, 21 | KEPT: I1-2 as DATA-6; I1-3 as 12; I1-4 as 15; I1-6 as 17; I1-8 as 14; I1-10 as 20; I1-11 as 22; I1-16 as 21; I1-18 as 13; I1-21 as 25 |
| I1-5, 9, 13, 15, 17, 19 | MERGED: I1-5 into DATA-16; I1-9 into 19; I1-13 into 9; I1-15 and I1-17 into 23; I1-19 into 14 |
| I1-7 | MERGED into DATA-10 (own data) and DATA-11 (VIX); "DO capture of Cboe JSON" DROPPED: REFUTED, C2-37 |
| I1-12 | MERGED into DATA-10 (underlying quote); contract OHLC, rho, deal_amount DROPPED: no decision uses them |
| I1-14 | DROPPED (section 5) |
| I1-20 | MERGED into DATA-19 (quarantine); the arm itself BELONGS TO Ch6 Spreads |
| X5-1 | KEPT as DATA-4 and DATA-3 (CHANGED) |
| X5-2, 3, 4, 5, 8, 10, 11, 12, 13 | X5-2 MERGED into DATA-1 and 3; X5-3 KEPT as DATA-6; X5-4 as 7; X5-5 as 11; X5-8 into 9; X5-10 into 11; X5-11 into 23; X5-12 and X5-13 into 24 |
| X5-6, X5-7, X5-9 | MERGED into DATA-8 |
| X5-14, X5-15 | DROPPED (section 5) |
| X1-1, X1-4, X1-9, X1-10 | KEPT or MERGED as DATA-10, 5, 7, 21 |
| X1-2, X1-3, X1-5 to X1-8, X1-11 to X1-13, X1-15 to X1-21 | BELONGS TO Ch5 Crash (data notes: split-adjusted volume; Webull halt field [NV]) |
| X1-14 | DROPPED: not reproduced (section 5) |
| X3-3, X3-4, X3-10, X3-11, X3-14 | MERGED into DATA-1, 10, 11, 9, 16 (X3-4 CHANGED, C4 C41; X3-10 for regime only) |
| X3-1, X3-2, X3-5 to X3-9, X3-12, X3-13, X3-15 | BELONGS TO Ch3 Predict (X3-9 needs DATA-1) |
| X2-3 | MERGED into DATA-1 |
| X2-1, X2-2, X2-4 to X2-12 | BELONGS TO Ch6 Spreads (X2-1 rows: DATA-19) |
| I2-1, I2-3, I2-15 | KEPT as DATA-15, 26, 21 |
| I2-4 | MERGED into DATA-19 |
| I2-5, I2-8 | BELONGS TO Ch2 Buy (R9 effective 300 s, C1 C12; size data exists since Oct) |
| I2-10, I2-14 | DROPPED: SKIP (section 5) |
| I3-5, I3-17 | MERGED into DATA-17, DATA-18 |
| I3-13 | MERGED into DATA-21; macro flatten study BELONGS TO Ch5 |
| I3-9, I3-14, I3-15 | BELONGS TO Ch5 (halt feed latency [NV]), Ch4 Sell, Ch4 Sell |
| I4-10, I4-13, I4-14, I4-16, I4-22 | MERGED into DATA-2 and 3, 12, 16, 19, 7 |
| I4-15, I4-17 | BELONGS TO Ch7 Self-learning (I4-17 writers listed in DATA-13) |
| X4-12, X4-13 | MERGED into DATA-13 (and 10, 16), DATA-7 |
| X4-11 | BELONGS TO Ch7 |
| R1-1, R3-1, R3-8, R3-10, R4-5 | MERGED into DATA-12, 16, 10, 12, 13 |
| R1-8 | DROPPED: cannot hold a short leg or expiry |
| R1-4, R3-9, R4-8, R5-2, R5-3, R5-7, R5-10, R5-12 | BELONGS TO Ch7 or Ch8 Backtesting (R5-2 needs DATA-18 float/reserve split) |
| New refuter items | C6 M2 to DATA-19; C6 A7, M1 to DATA-17; C6 M3, G15 to DATA-26; C2 M3 and C4 M1 to DATA-5; C2 M4, M5 to DATA-7, 25; C4 M2 and C1 M2 to DATA-1; C4 M5 to DATA-7; C1 M4 to section 7 |
| All other IDs in I2, I3, I4, X4, X2, R1 to R5 | BELONGS TO Ch2 to Ch9 (no data content) |

## 10 NOT VERIFIED

- Why Webull latency doubled after 2 Nov; causes of thin 2, 6, 9 and 12 Oct [C2 N2, N12].
- Whether our key has the 300/60 s ceiling [C2 N1].
- Webull storage terms (agreement unread); tick, depth, futures and halt endpoints; expired-contract option bars; calendar entitlement.
- Cboe terms status for the CSVs; FRED terms re-check.
- The Databento bill, credit balance, per-request minimum, free L1 history on Standard, Plus and Unlimited prices, the 2.9% fee scope, the 10-minute quote rule on a 1-minute slice.
- Postgres contents; which process re-writes the 13 Nov partition.
- Whether the 13 Nov capture build works on a live session (markets closed).
- The next Tesla dates (27 Jan 2027 earnings, 2 Jan 2027 deliveries).
- My T4 arithmetic: disk volume of history, the 21-session gap-fill cost, per-day storage figures, print counts for OPRA trades and TCBBO.
