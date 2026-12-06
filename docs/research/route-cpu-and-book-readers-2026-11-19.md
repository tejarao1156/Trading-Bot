# Dashboard route CPU cost (B12, N9) and option-book readers that take a carried copy for a fresh quote (B12b, N22 b)

Written Thu 19 Nov 2026, from `date` at 16:23 ET. Read-only research. No repository file, setting or process was changed. Only this file was written.
Labels: **Measured** (a command or a file shows it), **Inferred** (I reasoned from measured facts), **Opinion** (my judgement).
Times in the ledger tables are UTC. Times in this text are ET unless a "Z" follows.

What I ran: `ps`, `ps -M`, `lsof`, `netstat` (local, read-only); 12 single GETs to `127.0.0.1:8787` (listed in section 1.4); the CPU sampler CSV; `grep -a` on `logs/tbot.err.log`; SQLite with `mode=ro` and `query_only=ON`; pyarrow on the parquet book of 19 Nov. Scratch scripts are in the session scratchpad and are not kept.
What I did not run: pytest, any POST, any profiler attached to the bot, any load test.

---

## 0. Answers in 12 lines

| # | Answer |
|---|---|
| 1 | **Measured.** The bot process used 58% of one core since its start at 06:19 (343 CPU-min in 592 min). In session (10:12-16:00) the sampler reads mean 61.5%, median 76.8%, p90 84.9%. |
| 2 | **Measured.** Only 10% of that CPU time (35 of 343 CPU-min) sits in the 36 threads that are alive now. 90% (308 CPU-min) was spent in threads that have ended. |
| 3 | **Inferred (strong).** The ended threads are the dashboard's request threads. anyio ends a worker after 10 s idle (`anyio/_backends/_asyncio.py:1045`). The trading loop is one long-lived thread. It holds 27 CPU-min (4.5% of a core). The dashboard takes about 52% of a core. |
| 4 | **Measured.** The page sends 55 GETs per refresh, waits 5 s after the refresh ends, never checks if the tab is hidden, and fetches every tab's data while it paints only the visible tab. |
| 5 | **Measured.** Two routes were slow in 2 of 2 single requests: `/api/lab` (3.8 s, 3.1 s) and `/api/strategy_boxes` (2.7 s, 4.2 s). Neither is cached. Everything else I timed was under 0.7 s, except one cold `news` call (2.8 s, then 0.06 s). |
| 6 | **Measured.** CPU peaks do not line up with slow cycles. Cycle time vs CPU: r = 0.02 (n = 101). No cycle was slow (max 26 s, start gaps 60-61 s). A cycle is 10 s of Webull network wait out of 15 s. |
| 7 | **Measured (today's book).** 43.8% of session rows are carried copies. Hot tier: 0.000% carried (age p50 9.9 s). Warm tier: 84.6% carried (age p50 189 s, p90 610 s). |
| 8 | **Measured.** Worst reader: `resolve_due` (`learning/shadow.py:1405-1452`). It grades a shadow or `long_term` what-if on the bid of the book row nearest in `snapshot_ts`, with no age or carried check. Of 286 `long_term` what-if grades of 19 Nov, 78.7% used a carried bid (p50 186 s old, p90 668 s). 14.2% of them change sign if the next fresh bid is used. |
| 9 | **Measured (code).** The learning-loop replay stamps a lot's "last valid bid" at the book's `ingest_ts` (`replay.py:748, 961`), whatever the row's age. Its freshness limit is the 90th percentile of row ages (479 s for its "hot" label, 605 s for "warm"). A carried copy therefore counts as a fresh bid. |
| 10 | **Measured (code).** The live repricer sizes its quote-age allowance from the book age (hot-row median, about 10 s), not from the contract's own age (`app.py` `_offer`/`_offered`, `lab.py:3010`, `signal_desk.py:624`). Two of today's 7 buys used carried rows (65 s and 129 s old). |
| 11 | **Measured.** R9, the exits' 30 s fresh-bid rule, the post-mortem, `entry_arms` and `cost_alternatives` read the row's own vendor stamp. A carried copy looks old to them. They are correct. |
| 12 | **Opinion.** Part 1: cache `lab` and `strategy_boxes` per published view, and poll slower when the market is closed or the tab is hidden. Part 2: tonight's `fetched_at`/`carried` flag must reach `resolve_due`, the replay, the EOD review and the fill-touch first. The repricer needs no new flag, only the per-contract age. |

---

# Part 1. What do the dashboard routes cost the bot's CPU? (B12, N9)

**Said plainly: nothing here was measured under a controlled load.** The sampler is a 3-second reading once a minute. The route timings are single requests taken while a browser tab was polling.

## 1.1 CPU share by hour

Source: `~/tbot-wt/cpu-2026-11-19.csv`. Header: `et_time,bot_pid,bot_cpu_pct,load1`. One row a minute, 10:12:48 to 16:05:55, 359 rows, one PID (18397).
The sampler (`~/tbot-wt/cpu_sampler_2026-11-19.sh`) runs `top -l 2 -s 3 -pid PID`. So each row is the bot's CPU over a **3-second window**, not over the minute. 100% is one core. The host has 8 cores (Apple M1).

| Hour (ET) | n | Mean % | Median % | p90 % | Max % | Share of samples at 80% or more | Idle samples (under 1%) | Load avg 1 min (mean / max) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 10 (from 10:12) | 48 | 67.5 | 80.0 | 86.5 | 100.1 | 50% | 2 | 2.39 / 4.49 |
| 11 | 61 | 60.8 | 73.5 | 82.3 | 101.5 | 30% | 6 | 2.41 / 3.82 |
| 12 | 61 | 60.1 | 74.0 | 82.3 | 95.1 | 31% | 5 | 2.57 / 4.13 |
| 13 | 61 | 63.9 | 77.9 | 88.1 | 92.8 | 41% | 2 | 2.13 / 3.03 |
| 14 | 61 | 54.7 | 65.6 | 84.1 | 92.1 | 36% | 5 | 2.30 / 4.21 |
| 15 | 61 | 63.6 | 76.8 | 83.4 | 95.4 | 39% | 2 | 2.34 / 3.41 |
| All to 16:00 | 353 | 61.5 | 76.8 | 84.9 | 101.5 | | 22 | |

Measured. This agrees with the gap audit (B17: median 77%, p90 85%, max 102% on 343 samples to 15:50).
The bot is 0.6 of one core. That is 7.7% of the machine. The host load average (about 2.3) is mostly other programs.
After the close the picture does not change: samples at 16:00:59 0.1%, 16:02:58 0.1%, 16:03:57 **80.9%**, 16:04:56 0.1%, 16:05:55 **78.9%**. The loop was doing 2-second "market closed" cycles. The only nightly pass ran at 16:01:13-16:01:15 (`logs/tbot.err.log`). So the 80% samples at 16:03 and 16:05 are not trading work. (Measured.)

## 1.2 Where the CPU time goes

| Item | Value | Source |
|---|---|---|
| Process age, CPU time | 09:51:48, 343:19 CPU-min = 58.0% of one core since 06:19 | `ps -o etime,time -p 18397` at 16:11 |
| Live threads | 36 threads, 35.3 CPU-min in all | `ps -M -p 18397 -o pid,utime,stime`, summed |
| Threads that have ended | 343.3 - 35.3 = **308 CPU-min (89.7%)** | arithmetic. macOS `ps TIME` counts ended threads. `ps -M` shows live threads only. |
| Biggest live thread | 26.9 CPU-min (4.5% of the process age). Probably `tbot-loop`. | `ps -M` |
| Main thread (uvicorn event loop) | 4.8 CPU-min (0.8%) | `ps -M` |
| Cycle effect on the sampler | Windows fully inside a cycle: mean 68.9% (n = 89). Windows fully outside: mean 57.6% (n = 243). | `cyc.py`/`corr.py` on the log and the CSV |

Reading (Inferred):
1. The trading loop is about 3-5% of a core. The in-cycle excess (11 points over 25% of each minute) is about 3 points. The loop thread's own total is 4.5%. These agree.
2. The other 52-55% is in short-lived threads. In this process the short-lived threads are anyio worker threads, which run every sync `def` route handler (all 60 routes in `api.py` are sync `def`; the only `async def` are the middleware and the error handler). anyio ends a worker after `MAX_IDLE_TIME = 10` s idle.
3. I saw such threads at work. `ps -M` at 16:09:11-16:09:19, with the loop idle: a new thread at 97% with 1.8 s of CPU, one at 87% with 3.1 s, one at 73% with 4.1 s. Each is a young thread running a handler for seconds.
4. `lsof` at 16:08: Brave (PID 870) has 1 ESTABLISHED and 5 CLOSE_WAIT sockets to port 8787. `netstat` at 16:13:35-16:13:47: 12 ESTABLISHED entries (6 connections) and 10-20 TIME_WAIT. A browser is polling now. No other client has a socket.
5. Not proven: I did not attach a profiler. `sample` and `py-spy` stop or read the live bot, so I did not use them.

Back-calculation (Inferred, one tab, GIL-serialised): dashboard CPU is 52% of a core. A refresh waits 5 s after it ends. So CPU per refresh X satisfies X / (X + 5) = 0.52. X is about 5.4 s. The period is about 10.4 s. That is about 5.8 refreshes a minute and about 320 requests a minute. If the real number of tabs is 2, each tab does half as much. I cannot see how many tabs there are.

Design note (Measured): `app.py:12430-12457` runs uvicorn on the main thread and the trading loop in a thread of the **same process**. CLAUDE.md section 7 says "Separate process; either can die alone." The two share one GIL. This is a gap between the rule and the code.

## 1.3 What the page does (`src/tbot/web/static/index.html`)

| Fact | Evidence |
|---|---|
| Poll delay: 5,000 ms **after** a refresh ends. No overlap. | `REFRESH_EVERY_MS=5000` line 9025; `tick()` lines 9027-9033 |
| One refresh = **55 GETs**: 13 in batch 1, 9 in batch 2, 2 started with batch 3 (`research_daily`, `macd_rsi`), 18 in batch 3, 13 one after another (`rule_loop`, `watch_macd_rsi`, `long_term`, `strategy_status`, `strategy_boxes`, `all_trades`, `parameter_proposals`, `shadow_auto_promotions`, `drive_earn_back`, `model_proposed_books`, `llm_council`, `daily_review`, `llm_console`). The comment at line 8419 says 45: it is stale. | lines 8425-8497 |
| Every tab's data is fetched on every refresh. Only the painting is limited to the shown tab. | `want(tab)` line 6660; `paint` line 8504 |
| No hidden-tab logic. `visibilityState`, `document.hidden`, `visibilitychange`: 0 hits in the file. | `grep -n` |
| Per-read timeout 120 s | `READ_TIMEOUT_MS` line 6049 |
| The header says "not current" after 20 s without a good refresh | `REFRESH_STALE_S=20` line 9025; `watchRefresh` lines 9034-9059 |
| Old-path aliases are the same handlers | `api_namespace.py` |

Inferred: a tab that is hidden for more than 5 minutes may be slowed by the browser (Chromium "intensive throttling" of chained timers). That depends on the browser build and I did not test it. Do not rely on it.

## 1.4 Which routes cost the most

**Single GET each, 16:10:58-16:11:36 ET, after the close, the browser polling at the same time.** 12 requests in all. Wall time is not CPU time. The GIL and the loop add waiting. The order is more reliable than the numbers.

| Route (page path) | Work per request (code) | Cached? | Wall time (1st / 2nd) | Rank (Inferred) |
|---|---|---|---|---|
| `lab` (`/api/shadow_learning/lab`, `api.py:13359`) | `board.diagnosis()` plus `book_diagnosis()` for every book. Each call copies the journal list (62,584 rows) and loops all of it: 25 or more passes. Then `board.leaderboard(marks)`. Body 96 KB. `lab_journal.py:111-114`, `lab_heartbeat.py:395-440` | **No** | 3.84 s / 3.12 s | **1** |
| `strategy_boxes` (`api.py:10988`, builder `api.py:6552`) | Holds `_ro_lock`; reads decision-feature tables; one box per strategy; calls `signals()` and `macd_rsi()` again; lab books' history. Body 82 KB. | **No** | 2.72 s / 4.20 s | **2** |
| `news` (`api.py:11654`) | Scores, classifies and explains every fresh cluster; two calendars. Body 23 KB. | No (in code) | 2.84 s / **0.06 s** | 3 (first call unexplained: Inferred contention or a warm-up) |
| `blockers` (`api.py:12181`) | Scores every cluster; `_recorded_news_ceiling` reads `news_cluster` (22,728 rows) under `write_lock` (`api.py:2407`). The page calls it once, and `news_to_trade` calls it again. | No | 0.67 s | 4 |
| `news_to_trade` (`api.py:12453`) | Runs `news()` and `blockers()` a second time. | No | 0.17 s | 5 |
| `refusals` (`api.py:12873`) | Two full SELECTs on `rejection` (45,769 rows) under the **shared** `write_lock` (`api.py:12915`); per-view extras are cached. | Part | gap audit B17: 3.2 s cold | 6 |
| `all_trades?days=5` (`api.py:13024`) | Facts cached per view (`api.py:7165-7166`). | **Yes** | gap audit B17: 1.5 s cold | low after the first call |
| `positions` (`api.py:10302`) | Loops open lots; reads the long-term log per lot. | No | gap audit B17: 1.4 s cold | 7 |
| `market`, `potential?limit=400`, `contracts` | GEX, a 15-point gamma profile, `week_table`, `_week_row` per row. | No | 0.12 s, 0.07 s, 0.02 s **after the close**. In session: not measured. | unknown in session |
| `quote` (baseline) | One in-memory object. | No | 0.17 s | the floor under load |
| `pnl`, `trades`, `money_confidence` | `read_round_trips` on the shared connection under `write_lock` (`roundtrips.py:706`). Ledger has 181 fills, so small. | `trades` post-mortem part yes | not timed | low |
| `watchlist`, `intraday`, `shadow`, `exit_arms` | Cached per published view. | **Yes** | not timed | low |
| Others (status, account, health, router, switches, ...) | In-memory reads or small JSON files. Files: `llm_trade_board.json` 54 KB, `lessons.json` 163 KB, MACD/RSI watch files about 190 KB each. | mixed | not timed | low |

Caching rule in the code (Measured): `_ledger_cached` (`api.py:5318`) keeps a value per (published view, Eastern date). The view changes about once a minute. So a cached route costs at most one compute a minute. An uncached route costs one compute per refresh. That is about 6 a minute (Inferred).

Lock note (Measured by reading, effect not measured): `_ro_read` uses a private read-only connection under a web-only lock (`api.py:5055`). But `read_round_trips`, `_recorded_news_ceiling`, `_learned_block` and `refusals` take `write_lock()`, the lock the trading loop takes for its writes. A long scan there can make the loop wait. I did not measure a hold time.

## 1.5 Do CPU peaks line up with slow cycles?

**Measured: no.**

| Check | Result |
|---|---|
| Session cycles | 389. Start gaps 60-61 s. None over 70 s. |
| Cycle length (header time to log time) | p50 15 s, p90 21 s, p99 24 s, max 26 s. No cycle over 30 s. |
| By hour, mean cycle length | 9h 12.7 s, 10h 16.4 s, 11h 15.2 s, 12h 15.5 s, 13h 16.9 s, 14h 15.7 s, 15h 15.1 s |
| Chain request time (log), mean by hour | 9h 7.5 s, 10h 10.3 s, 11h 9.9 s, 12h 9.9 s, 13h 9.4 s, 14h 9.3 s, 15h 9.2 s. So 10 s of a 15 s cycle is Webull network wait. |
| Per-cycle CPU (samples inside the cycle) vs cycle length | Pearson r = 0.02, Spearman 0.04, n = 101 |
| Chain request time vs CPU | r = 0.23, n = 91 |
| Cycles with CPU 80% or more vs under 50% | 16.9 s (n = 56) vs 16.1 s (n = 22) |
| Hourly mean CPU vs hourly mean cycle length | r = 0.41 on 6 points (not significant) |
| "ingest over budget" lines | 28 on 19 Nov: 3 at 00h, 2 at 01h, 23 in session. CPU within 30 s of them: mean 66.7% vs 61.5% overall. |

Reading (Inferred): the CPU load does not make the cycles late at this sampling. Network wait dominates. A busy GIL could still slow the loop's own Python steps by some seconds. A 3-second sample a minute cannot see that.

## 1.6 Cheap fixes, each with its risk

| ID | Fix | Saves (Inferred) | Risk |
|---|---|---|---|
| F1 | Cache `lab` and `strategy_boxes` per published view, with `_ledger_cached` or the `watchlist` pattern. Also share one `news` and one `blockers` result with `news_to_trade`. | These two routes are the biggest items. From about 6 computes a minute to 1. Maybe a quarter to a third of a core. | The data can lag one cycle (60 s): shadow rows are written after the tick, so a view-keyed cache may show them one cycle late. The page already shows "as of". No money path. Needs a test that a new view recomputes. |
| F2 | Slow the poll when the market is closed (30 s), and skip it while the tab is hidden (one refresh on `visibilitychange`). | After the close and overnight: from 5.8 to 2 refreshes a minute, or none. In session: no change for a visible tab. | The header watchdog (`REFRESH_STALE_S=20`) would call a slow poll "not refreshing". Raise it with the interval. Tests pin the constants and the bootstrap (`test_a_panel_that_stopped_refreshing_kept_its_last_render.py`). Headless page checks (`scripts/browser_check.py`) must still see a visible page. No money path. |
| F3 | Fetch only the reads the shown tab needs, plus batch 1 (the Home pair region). Refresh once on a tab change. | Removes 20 or more of 55 GETs on Home, including `lab`. | The largest change. A test pins "every endpoint is fetched by exactly one panel" (`test_dashboard_render.py`). Each read needs a tab label. A tab opened from `lastD` would show old data until the next refresh. Not a tonight item. No money path. |
| F4 | `/api/lab`: one pass over the journal that groups by book, in place of 25 passes. Same output. | The `summarise` part of `lab`. | Lab code, not API code. Needs an equality test on the live journal. Low. No money path. |

Opinion: F2 first (page only, smallest), then F1. F3 later. F4 only if `lab` is still slow after F1.

---

# Part 2. Which readers of the option book take a carried copy for a fresh quote? (B12b, N22 b)

## 2.1 What is a carried row, and how I found them on 19 Nov

Background: `docs/research/frozen-quote-check-2026-11-19.md` (sections 2 and 4). The chain builder keeps warm answers in `_warm_cache` for up to 900 s. It writes them again at every read with a **new `ingest_ts`** and the **old vendor stamp** (`quoted_at`). The book has no flag for this yet. N22 (a) adds one tonight.

My proxy, used only for the readers below: a row is **carried** when 14 fields (bid, ask, both sizes, last, last trade time, volume, open interest, iv, delta, gamma, theta, vega, `quoted_at`) are identical to the previous row of the same contract. The frozen-quote check found 0.005% false matches on hot rows. Here the hot tier has 0.000% carried rows.

Data: `~/.trading-bot/parquet/option_book/date=2026-11-19`, 215,847 rows, 350 snapshots. Session = `ingest_ts` 09:31-16:00 ET: 211,815 rows. Hot tier = dte 21 or less and |delta| 0.06-0.70 (`app.py:11099-11100`, `hot_max_dte: 21` on paper).

| Set (session rows) | Rows | Carried | `quote_age_s` p50 | p90 |
|---|---:|---:|---:|---:|
| All | 211,815 | **43.8%** | | |
| Hot tier | 102,079 | **0.000%** | 9.9 s | 13.5 s |
| Warm tier | 109,736 | **84.6%** | 189 s | 610 s |
| Warm, dte 0-21 (outside the delta band) | 14,547 | 87.9% | 360 s | 724 s |
| Warm, dte 22-45 | 74,555 | 83.9% | 186 s | 607 s |
| Warm, dte 46-58 | 20,634 | 84.8% | 187 s | 605 s |
| dte 22-58 (the `long_term` pick window) | 95,189 | 84.1% | | 35.3% older than 300 s |

## 2.2 Every reader, with the timestamp it uses

Key: "Looks fresh?" = would a carried copy pass as current for that reader.

### A. Live path (in-memory `ChainSnapshot`)

| # | Reader (file:line) | Age timestamp | Looks fresh? | Feeds | Impact |
|---|---|---|---|---|---|
| A1 | R9 `r9_quote_freshness` through `quote_age_for` (`risk/rules.py:687`, `data/chain.py:848`) | the row's own `quoted_at` against `ingest_ts` | **No.** The copy reads its true age (up to about 900 s). | Real paper order gate (entry). The limit is 300 s: `max_chain_staleness_s` is clamped to `WEBULL_ENTRY_MAX_AGE_S` after the settings overlay (`app.py:10366-10367`; the cached config still shows the pre-clamp 1200). | Correct. It is why 35% of dte 22-58 rows fail R9 at any read (the `long_term` "stale or none" symptom, B12c). A copy up to 300 s old still passes. |
| A2 | Exit stage fresh-printed-bid rule (30 s), `long_term_exits.decide` | same per-row age | **No.** | Real exits | Correct. A held lot is hot, so its rows are fresh. 335 `position_price_snapshot` rows today: age p50 11.5 s, p90 16.3 s, max 177 s. |
| A3 | **Live entry repricer**: `reprice(..., staleness_s=snapshot.data_age_s)` at `app.py` `_offer` (6732, 7312), `_offered` (6820, 7358), `propose` (8972), the three shadow stages (6263, 6338, 6444); `lab.py:3010`; `signal_desk.py:624` | the **book** age: `ingest_ts - snapshot_ts`. `snapshot_ts` is the median stamp of the **hot** rows (about 10 s). | **Yes.** | Real entry limit and the "market asks above fair value" veto (`repricer.py:479-509`) | The age allowance is sized for 10 s, not for the contract's own age. Money path. See 2.3 case 3. |
| A4 | GEX and the volatility surface (`compute/gex.py`, `build_surface`) | none. No age filter in either (grep). | **Yes.** Carried rows count in full. | `negative_gamma` signal, rich-expiry veto, dashboard | About 40% of the |gamma x OI| weight comes from carried rows (2.3 case 6). Open interest is T-1, so only gamma and IV are old. Inferred: small. |
| A5 | Strategy Lab entry and exit (`lab.py:2547, 3047`) | per-row (`quote_age_for`) | No for the gate. Yes for the repricer (same as A3). | Lab books (shadow) | 24 of 24 lab opens and closes today used fresh rows (age 3-14 s). Exposed in principle for the `dte22_45` book. |
| A6 | Dashboard `/api/contracts`, `/api/potential`, `/api/market` (`api.py:9429` `_chain_age_fields`, `api.py:2163` `_week_row`) | caption: `data_age_s` (hot median) and age since ingest. No per-row age in `_week_row` (grep). | **Yes.** A carried warm row is shown under "about 10 s". | Display | Breaks "stale data is always visibly stale" (CLAUDE.md section 7). |
| A7 | `post_exit_price_trace` writer (`app.py:3516`, `storage/post_exit_trace.py`) | none. The table has bid, ask, mark and no age column. | **Yes.** | Display in `/api/trades` ("did the price keep going") | Today: 640 rows, 7 contracts. Consecutive samples with identical bid and ask: **85.4%** for dte 22+ (364 pairs), 26.7% for dte 21 or less (232 pairs). A copy looks like a flat market. |
| A8 | `market_detail_log` (`storage/market_detail_log.py`, `app.py:3227`) | `snapshot_ts` | **Yes.** | Record only: GEX by strike, flow leaders, chain table | Same as A4. No carried marker. |
| A9 | Interval flow (`compute_flow`, `max_dte=7`) | n/a | No. It reads only dte 7 or less, which is hot. | Dashboard | None. |

### B. Readers of the recorded book and of recorded rows

| # | Reader (file:line) | Age timestamp | Looks fresh? | Feeds | Impact |
|---|---|---|---|---|---|
| B1 | **`resolve_due`** (`learning/shadow.py:1405-1452`; tolerance `DEFAULT_EXIT_TOLERANCE_S = 900 s`, line 147) | `snapshot_ts` (one value per snapshot, the hot median). Columns read: `occ_symbol, snapshot_ts, bid, ask, snapshot_key`. | **Yes.** | WIN/LOSS and exit price of every `shadow_prediction` and `long_term_prediction` row. Downstream: tier promotion, parameter tuner, shadow auto-promotion, council inputs, daily review, EOD review, `/api/all_trades`, `/api/strategy_boxes`. | **Highest.** 2.3 case 1. |
| B2 | Entry side of the same rows (`learning/shadow.py` `decision_features`, `entry_price`) | records `od_quote_age_s` as a feature, but no gate | **Yes** for the price. | `entry_price` of what-if rows | 80.4% of the 286 `long_term` what-if entry rows were carried (age p50 130 s, p90 484 s). Both ends carried: 64.0%. |
| B3 | **Learning-loop replay** (`shadow_learning/rules/research/replay.py`, `inputs.py`) | An observation is at `max(ingest_ts)` (`inputs.py:174-177`). Entry gate: the row's `quote_age_s` through R9 (`replay.py:778-780`): honest. Exit sale: `fresh_printed_bid` with the row age: honest. | **Yes** in four places: (a) `last_bid[lot] = (obs.at, row.bid)` for any two-sided row (`replay.py:748, 961`), so `lot_bid_is_fresh` (`inputs.py:320`) measures time since the lot last appeared in the book, not the bid's age; (b) `fresh_within` = p90 of row ages by band (`replay.py:619-623`); (c) the "hot" label is dte 45 or less (`replay.py:589-592`), but the paper chain's hot band is 21; (d) `_fill_pending` (`replay.py:913-950`) fills on the next observation's ask with no age check. | Nightly rule results (kind S), end-of-session lot valuation, "judged" state | 2.3 case 2. Not run yet. The nightly loop is not installed. The first run is by hand after GO (B10). |
| B4 | **EOD review** (`research/eod_review.py`) | Graded rows come from B1. `pick_from_book` limit: quote age 120 s (line 1016-1031). `leg_result` exit bid (lines 1071-1090): **no age check at all.** | Yes (exit bid and graded rows). Partly (a pick may be up to 120 s old). | Tonight's B7 review, shadow tuning lines (B9) | 2.3 case 4. |
| B5 | Fill touch (`storage/trades.py:1852-1891`) | `snapshot_ts - assumed_delay_s`. For a measured book that is `snapshot_ts`. The local column is named `quoted_at` but is not the vendor stamp. | **Yes.** | `fill.touch_price`, `touch_residual` (execution-realism record) | Today's 14 fills: 2 buys had a carried nearest row (fill 170, age 65 s; fill 179, age 129 s). Touch is not yet settled for today's fills. Record only. |
| B6 | `BookQuote.effective_at = ingest_ts - data_age_s` (`research/option_book_replay.py:520-570`). Users: `entry_track.py` (13 uses), `option_book_replay.py`, `scripts/replay_exits_v2.py`, `scripts/param_evidence_report.py` | the **book** age | **Yes.** A carried row is placed about 10 s before ingest. | Research evidence (the replays cited in CLAUDE.md section 4) | While a lot is held its row is hot, so trips are mostly safe. Entry rows (before the buy) and rows after the sale can be copies. |
| B7 | `entry_arms.py`, `cost_alternatives.py`, `intraday_exit_replay.py` | per-row `quote_age_s`; excluded as `stale_quote` above a limit | **No.** | Shadow arm studies | Correct. They count `stale_quote` exclusions. |
| B8 | Post-mortem (`storage/postmortem.py:171-176, 327`) | the row's `quoted_at` (vendor stamp), with `entry_gap_s` and `exit_gap_s` | **No.** A copy is placed at its true quote time. | `/api/trades` post-mortem | Correct. The only reader that already dates rows by the vendor stamp. |
| B9 | Research scripts: `replay_exit_arms.py`, `replay_open_clocks.py`, `measure_struck_at_drift.py`, `measure_t6_greek_term.py`, `rehearse_open.py`, `controlled_replay.py`, `replay_entry_arms.py`, `replay_flip_shadow.py`, `cost_alternatives_report.py`, `check_webull_bars_session.py` | mostly `ingest_ts` or `snapshot_ts`; 4 use `quote_age_s` | mixed | Off-line evidence only | Not traced one by one. Anything quoted from them about warm-band contracts needs the carried split. |
| B10 | `llm/gex_greeks_summary.py` (book-level `data_age_s`), `risk/loser_cut.py` (switch off), `data/quote_overlay.py` (not on the Webull path), `research/backtest.py` | book-level | n/a | LLM text, off, unused | Not traced in depth. |

## 2.3 One concrete case per affected reader (19 Nov book and ledger)

**Case 1, `resolve_due` (B1, B2).**
- 302 `long_term_prediction` and 369 `shadow_prediction` rows were graded WIN or LOSS today. 286 of the `long_term` rows are dte 22 or more.
- Exit row carried: `long_term` dte 22+: **78.7%** (age p50 185.6 s, p90 668 s, 37.4% over 300 s). `shadow_prediction` (all dte 21 or less): 3.5%.
- Size of the error: for the 225 carried exits with a later fresh row, the median |next fresh bid - carried bid| is $0.20 a share ($20 a contract), p90 $0.40. The sign of the P&L differs in **32 of 225 (14.2%)**. The median gap to the next fresh row is 177 s. The true grade is between the two bids. The book cannot say which side.
- Example, prediction 2318, TSLA261218P00300000: opened 17:11:22Z, hold 1 h, exit row at 18:09:36Z. The bid $2.55 was stamped 17:55:34Z, **850 s earlier**. Entry $3.10, graded -$55. The next fresh bid, $2.79 at 18:13:43Z, gives -$31.
- Example, prediction 2263, TSLA261218P00310000: carried bid $2.77 (848 s old), graded -$23 LOSS. The next fresh bid $3.10 gives +$10.
- Today's `UNKNOWN` count is 1. A carried copy is never `UNKNOWN`: it looks like a good row.

**Case 2, learning-loop replay (B3).** Computed on today's session rows with the replay's own rules:
- Replay "hot" label (dte 45 or less): 191,181 rows. 39.0% of them are dte 22-45, which the chain treats as warm. The p90 of that label is **479 s**. The real hot tier's p90 is 13.5 s. The "warm" label (dte over 45) has a p90 of 605 s. The floor is 3 cycles = 180 s.
- So `fresh_within(lot)` allows a bid up to about 480-600 s old, and `last_bid` is stamped at ingest time, so even a 900 s copy resets it. A lot whose contract is carried is "valued" and "judged".
- Exit sales are safe: they need a row age of 30 s or less. For warm-band lots that means a sale can happen only on a refreshed row (16% of reads for the priority window, 4.5% for the rest: frozen-quote check 4.3). The replay sells later than the live bot, which has the held-lot read. Direction of the bias: unknown.
- Entry fill: a decision on a row aged 300 s or less fills on the next observation's ask. For a warm row, the next row is a copy of the same quote about 84% of the time (carried share for the tier). The "fill on the next bar" is then the same old price.

**Case 3, live repricer (A3).** Staleness part of the buffer = |delta| x spot x iv x sqrt(age_min / 98,280) (`repricer.py:479-509`).
- Fill 179 (buy TSLA261218P00300000, $2.68, 19:40:07Z): row age 129 s; delta -0.08, iv 0.63. Buffer at the book age (10 s): $0.025. At the row age: $0.091. Short by $0.066 a share ($7 a contract).
- Fill 170 (buy TSLA261218P00355000, $9.15, 14:56:18Z): row age 65 s, delta -0.25. Short by $0.100 ($10 a contract).
- At delta 0.4, iv 0.45, spot 375: 60 s gives $0.215, 300 s gives $0.481, 900 s gives $0.834. The book age (10 s) gives $0.088. R9 lets a row up to 300 s in. So the shortfall can reach about $39 a contract (300 s) and $75 (900 s, only if R9 were not in the way).
- Effect on the veto direction: Opinion, a buffer that is too small refuses more offers where the stale ask looks rich against the live-spot fair value. I did not trace which strategy owns each call site.

**Case 4, EOD review (B4).**
- `leg_result` takes `exit_snap.quotes[pick].bid` with no age test. For a `long_term` leg (14-90 dte, nearest 28) that bid is a carried copy about 84% of the time.
- Tonight's review also reads the graded `long_term` rows (case 1), which `kind_of_row` labels "what_if".
- The pick limit of 120 s lets a copy up to 120 s old be the entry (about 40-50% of warm rows are that young: age p50 is 186 s).

**Case 5, fill touch (B5).** Fills 170 and 179 above. Their `touch_price` is still empty. When it is settled (`settle_fill_touch` runs at boot), the nearest row by `snapshot_ts` is a carried row, so the "touch" is a copy up to 15 min old.

**Case 6, GEX (A4, A8).** Per snapshot, the share of |gamma x open interest| (recorded band only) that comes from carried rows: median **40.5%**, p10 31.8%, p90 49.4%. The recorded band is |delta| 0.02-0.70 and dte 58 or less, so this is a lower view of the whole chain.

**Case 7, post-exit trace (A7).** 85.4% of consecutive samples are identical for dte 22+ contracts. The two `long_term` contracts sold at the 15:40 flatten have 20 samples each.

## 2.4 What tonight's `fetched_at` / `carried` flag (N22 a) must reach, in order of impact

Plan N22 (a): `OptionQuote.fetched_at` and `OptionQuote.carried` (default False) in `data/chain.py`, the same two columns in `storage/option_book.py`, record-only. The flag must reach these readers. Order is my Opinion on impact.

| Order | Reader | What it must do with the flag | Needs the flag? |
|---|---|---|---|
| 1 | `resolve_due` (`learning/shadow.py:1430-1452`) | Add `carried`/`fetched_at` to `columns`. Choose the nearest row among not-carried rows (or `fetched_at` within the tolerance). If none: defer, then `UNKNOWN`. Never grade from a copy. | Yes |
| 2 | Learning-loop replay (`replay.py:589-592, 619-623, 748, 913-950, 961`; `inputs.py:174`) | Stamp `last_bid` and the "fresh" test with `fetched_at`. Split bands by chain tier (dte 21, delta band), not dte 45. Build the p90 from fetched rows only. Fill on a fetched row, or say "copy" in the unfilled counts. | Yes |
| 3 | EOD review (`eod_review.py:1016-1031, 1071-1090`) and every graded-row consumer | Exit bid and pick only from not-carried rows. Label tonight's report "provisional" (gap audit B10). | Yes |
| 4 | Live repricer (A3) | Pass the contract's own age (`quote_age_for(quote)`) as `staleness_s`. **No new flag is needed.** It is a money-path change: needs a design, a verifier, and the operator's word. Not a tonight item. | No |
| 5 | `BookQuote.effective_at` (`option_book_replay.py:520-570`) and `entry_track.py` | Place a carried row at `fetched_at` (or `quoted_at`). | Yes |
| 6 | Fill touch (`trades.py:1852-1891`) | Use not-carried rows, or the row's vendor stamp. | Yes |
| 7 | Dashboard (`_week_row`, `_chain_age_fields`) | Show a per-row age or a "copy" marker. Caption the age by tier: "hot rows about 10 s; warm rows up to 15 min". | Yes (or the existing `quote_age_s`) |
| 8 | Post-exit trace, `market_detail_log`, `position_price_snapshot` | Add a `carried` field or the share of carried GEX weight. Record only. | Yes |
| 9 | GEX and the surface | Leave as they are. Record the carried share beside the result. | Optional |
| 10 | The planned minute record (`docs/research/minute-indicator-store-2026-11-19.md`) | Write `carried` share and the hot-tier age from day one. | Yes (design note) |

Points the build must handle:
1. **Old rows have no flag.** Files of 13-19 Nov lack the columns. `load_option_book` reads old files with nulls (`schema=SCHEMA`). A reader must read null as **unknown**, never as "fresh" (CLAUDE.md section 2). For old sessions, the 14-field identity rule above is a usable offline proxy for the warm tier. It found 0.000% carried in the hot tier on 19 Nov.
2. **`quote_age_s` is not enough.** It mixes two cases. A fresh quote on a quiet contract has an old vendor stamp but a current price. A carried copy has an old vendor stamp and an old price. `fetched_at` separates them. The age of the information is `ingest_ts - fetched_at`. For a quiet fresh row that is 0, for a carried row it is the time in the cache.
3. **Do not relax R9 with the flag.** R9 reads the vendor stamp, which is the safe bound. Keep it.
4. **Prod uses a hot band of 45 days** (`app.py:11099`: the 21 is set only off prod). Prod is not running, but the replay's dte 45 label matches prod, not paper.

---

# 3. Proposed fixes

| ID | Fix | Files | Risk | Money path? |
|---|---|---|---|---|
| F1 | Cache `lab`, `strategy_boxes` (and one shared `news` / `blockers`) per published view | `src/tbot/web/api.py` | Data up to one cycle old; add a test that a new view recomputes | No |
| F2 | Slow poll when the market is closed; no poll while the tab is hidden; scale `REFRESH_STALE_S` | `src/tbot/web/static/index.html`; tests that pin the bootstrap | Watchdog banner timing; headless checks | No |
| F3 | Fetch only the shown tab's reads | `index.html`; `tests/test_dashboard_render.py` | Largest; tab labels; stale tab on open | No |
| F4 | One-pass `summarise` by book for `/api/lab` | `src/tbot/shadow_learning/research/lab_heartbeat.py`, `lab.py` | Equality test needed | No |
| F5 | Align CLAUDE.md section 7 with the code (dashboard shares the bot's process), or split the process later | `CLAUDE.md`; later `app.py:12430-12457` | Doc change is low; a split is large | No (a split would touch the loop) |
| R1 | `resolve_due` grades only from not-carried rows; else defer, then `UNKNOWN` | `src/tbot/learning/shadow.py`, `storage/option_book.py` (columns) | Fewer graded rows; more `UNKNOWN`; sample floors take longer | No (learning), but feeds shadow auto-promotion settings |
| R2 | Replay: `last_bid` and freshness by `fetched_at`; bands by chain tier; p90 from fetched rows; fill-on-fetched | `shadow_learning/rules/research/replay.py`, `inputs.py` | Results change; tests pin the old label | No |
| R3 | EOD review: age or carried test on the exit bid and the pick; "provisional" stamp tonight | `src/tbot/research/eod_review.py` | Fewer legs priced | No |
| R4 | Repricer: `staleness_s` = the contract's own age | `app.py` (`_offer`, `_offered`, `propose`), `lab.py:3010`, `signal_desk.py:624` | Changes real entry limits and the veto; needs design, verifier, operator word | **Yes** |
| R5 | `effective_at` and `entry_track`: use `fetched_at` or `quoted_at` for carried rows | `research/option_book_replay.py`, `research/entry_track.py` | Past replays change | No |
| R6 | Fill touch: not-carried rows or the vendor stamp | `src/tbot/storage/trades.py` | Fewer touches settled | No |
| R7 | Dashboard: per-row age or a "copy" marker; tier-aware caption | `src/tbot/web/api.py` (`_week_row`, `_chain_age_fields`), `index.html` | Page lock tests pin markup | No |
| R8 | Post-exit trace and `market_detail_log`: record `carried` | `storage/post_exit_trace.py`, `storage/market_detail_log.py`, `schema.sql` | New column or file field; migration | No |
| R9 | Label tonight's EOD review, loop report and tuning notes "provisional: 43.8% of session book rows are carried copies; 78.7% of `long_term` what-if exits" | the reports | None | No |

---

# 4. Not verified

| Item | What I did not do |
|---|---|
| Route CPU | I did not measure CPU per route. I timed 12 single GETs (wall time) while the browser polled. After the close the chain routes (`market`, `potential`, `contracts`) are cheap; in session I did not time them. |
| Who polls | I do not know how many tabs are open, which tab is visible, or if the browser slows a hidden tab. `lsof` shows only one active Brave connection. |
| Dead-thread CPU | I took it to be anyio worker threads from thread lifetimes and the anyio source. I did not profile. I relied on macOS `ps TIME` counting ended threads. |
| Refresh rate | 5.8 refreshes a minute and 320 requests a minute are a back-calculation from one assumption set. |
| Lock waits | I did not measure how long dashboard routes hold `write_lock()` or whether the loop's writes wait. Cycle length gives no sign of trouble. |
| Carried flag | The proxy is byte identity over 14 fields. It was not checked against a true fetched flag, because the book has none. Sessions before 19 Nov were not re-run. |
| Replay behaviour | I read the replay code. I did not run the replay or the nightly loop. "Last bid stamped at ingest" is from `replay.py:748, 961`. |
| Dashboard rows | "No per-row age in `_week_row`" is from grep and a read, not a render. |
| Auto-promotion exposure | I did not trace which book table `strategy_parameter_candidate` is graded from, so I do not say that shadow auto-promotion reads carried exits. Its strategies are dte 21 or less, where 3.5% of exits are carried. `long_term` is excluded from it by design. |
| Repricer call sites | I did not trace which strategy owns each `reprice` call. The fills 170 and 179 are `long_term` buys by contract (dte 29); I did not read their order tags. |
| Fill rows | The book row for a fill is the nearest within 120 s. Touch values are not yet settled for today's fills. |
| Other readers | Not traced in depth: B9 scripts one by one, `gex_greeks_summary.py`, `loser_cut.py`, `quote_overlay.py`, `backtest.py`. |
| GEX effect | I measured the carried share of the GEX weight, not the effect on the GEX numbers. |
| Timing of the 12 GETs | They were taken at 16:10-16:11, after the close, with the browser polling. First `news` call (2.84 s then 0.06 s) is unexplained. |
