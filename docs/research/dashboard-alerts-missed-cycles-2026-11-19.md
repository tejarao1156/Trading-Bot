# Dashboard alerts of 19 Nov 2026: "MISSED CYCLES" and "Automatic failure check not run"

Written 19 Nov 2026, 10:13 ET. Read-only research. No code, setting or process of the bot was changed.

## Status

| # | Item | Status | Time (ET) |
|---|---|---|---|
| 1 | Diagnose alert 1 (MISSED CYCLES) | done | 10:12 |
| 2 | Diagnose alert 2 (Automatic failure check not run) | done | 10:12 |
| 3 | Read-only CPU sampler of the bot, one row a minute (`~/tbot-wt/cpu-2026-11-19.csv`) | running until 16:10 | started 10:12 |
| 4 | Watch the cycles in the same-day sale window, 15:25-15:50 (at 15:25 two `long_term` lots were open: TSLA261218P00335000 and TSLA261218P00300000; the 355 put of this morning was sold by your Sell at 10:30:25) | **done.** Every cycle on time (longest gap 60.5 s from 15:27). The first cycle after 15:40 (started 15:40:56) sold both by the same-day rule (`long_term_session_end`, fresh printed bid, book 10 s old): the 335 put filled at $7.50 (paid $7.10, +5.6%; decided on the $7.65 printed bid) at 15:41:09 and the 300 put at $2.91 (paid $2.68, +8.6%; bid $2.94) at 15:41:17, fees $0.08 and $0.07, net +$39.87 and +$22.88. The cycle that started at 15:39:56 was before the window and held | 15:41 |
| 5 | Fixes A-F below | proposed, waiting for your word | tonight, after 16:05 |

## Short answer

| Alert | What it means | Is it a problem today? |
|---|---|---|
| MISSED CYCLES "15:31 to 15:33 ET" | A gap from **yesterday, 18 Nov**. The page keeps a gap for 24 hours and does not show its date, so it looks like today. It goes away at 15:33 ET today | **No.** Today: 30 of 30 cycles in the last 30 minutes, longest gap 60 s, 0 gaps since the open |
| Automatic failure check not run | The nightly learning loop has never run on this laptop (its LaunchAgent is not installed), so no loop report exists | **No new risk.** But the sentence is misleading: no automatic pause exists in the code yet (plan task T5.6 was never built), so a loop report alone will not add one |

Yesterday's gaps are real and have causes worth fixing tonight (section 1.3). They all came on 18 Nov between 14:54 and 15:33 ET: that is just before the 15:40 sale time.

## 1. Alert 1: MISSED CYCLES

### 1.1 The gap shown is from yesterday

- `/api/status` at 10:07 ET: `cadence.state` = `ok`, 30 of 30 cycles, longest gap 60.3 s.
- Its `last_gap` is `2026-11-18T20:31:38Z` to `20:33:26Z` = 18 Nov, 15:31 to 15:33 ET, 108.6 s.
- `src/tbot/ops/cadence.py:197`: `GAP_NOTICE_S = 24 * 3600`. A closed gap stays on the page for 24 hours. The docstring says "for the rest of that day and the morning after". 24 hours is longer than that: it covers almost all of the next session.
- The notice text has the times only ("15:31 to 15:33 ET"), not the date (`_gap_json`, `cadence.py`). A gap from yesterday reads as today.
- The gap survives the restart: `seed(recent_gaps=...)` loads the closed gaps from the store at boot.

**Defect (display only):** the page shows yesterday's gap as if it was today's. No decision reads this notice.

### 1.2 Gaps per day

| Day | Gaps ("no cycle began") | Cycles over 60 s, in the session |
|---|---|---|
| 11, 12, 13, 14, 17 Nov | 0 each | 13 Nov: 1; 17 Nov: 11 in the day (not split by hour) |
| **18 Nov** | **5**, all 14:54-15:33 | 8 (10h: 1, 14h: 2, 15h: 5) |
| 19 Nov, to 10:12 | 0 | 0 (3 at 01:00, after the laptop restart, outside the session) |

The 5 gaps of 18 Nov:

| Gap | Length | What the log shows |
|---|---|---|
| 14:54-14:56 | 102 s | The tick ended at 14:55:13. The record-only steps after the tick then ran about 65 s more (to 14:56:18) |
| 15:03-15:05 | 118 s | **The chain fetch took 103.9 s** against a 15 s budget. Three option-snapshot requests failed together at 15:05:13 with "read timeout=3.0", about 98 s after the read started (15:03:33) |
| 15:15-15:17 | 104 s | The tick was 54 s (truncated at 43.1 s; ingest 18.8 s). The steps after the tick ran about 49 s more |
| 15:26-15:31 | 5 min | The tick ended at 15:26:54. Then **no log line for 4.5 minutes**. At 15:31:25 the SPY/QQQ watcher's bars request failed (SSL error from api.webull.com) |
| 15:31-15:33 | 109 s | The chain took 18.9 s. The steps after the tick ran about 68 s more |

Timing measured from the cycle lines in `logs/tbot.err.log`:

| Window | Cycles | Tick p50 / p90 / max | Spare time to the next start, p10 / min |
|---|---|---|---|
| 18 Nov 09:30-14:22 | 290 | 17 / 22 / 35 s | 39 / 25 s |
| 18 Nov 14:22-16:00 | 90 | 17 / 25 / **110 s** | 38 / **8 s** |
| 19 Nov 09:30-10:07 | 40 | 13 / 19 / 21 s | 41 / 39 s |

### 1.3 Causes (evidence and hypotheses)

| # | Cause | Kind |
|---|---|---|
| C1 | **The record-only steps after the tick run on the trading loop's thread**, before the next cycle can start (`app.py` about lines 1850-1910: history write, MACD/RSI record, the SPY/QQQ watcher, post-mortems). The code comment says the watcher "can never delay" this cycle's exits and entries. That is true. But it can delay the **next** cycle's exits and entries, and on 18 Nov it did | Measured: on 4 of the 5 gaps, the slow part came after the tick |
| C2 | **One network request can block the loop for minutes.** At 15:26-15:31 the only line in 4.5 minutes is the watcher's bars request, which then failed with an SSL error. The SDK's own retry is off (`auto_retry=False`, `webull_quotes.py:2306`), so it was not SDK retries | Likely, not proven: the bot does not log how long each step takes |
| C3 | **An R4 chain read ran 103.9 s.** The R4 entry in CLAUDE.md says the cycle waits "at most the budget plus one request's worst case". A 3 s read timeout bounds each socket read, not the whole request, so a slow answer, a DNS lookup or a connection wait can run longer. Which one it was is not known | Measured (103.9 s); cause not known. 18 Nov was R4's first live day. Other slow reads that day in the session: 15.3 s, 24.2 s, 18.9 s |
| C4 | **Extra load on 18 Nov from 14:22.** The bot restarted at 14:22 ET with nine looser shadow settings (more MACD/RSI and desk work in every cycle). My builds, reviews and tests ran on the same laptop in that window (review 15:22, research 15:35, a builder from 15:41) | Correlation only: all 5 gaps came after 14:22. Today: same looser settings, no test load, 0 gaps |
| C5 | **The bot uses most of one CPU core.** Samples at 10:1x ET: 67-86% of one core. It is one Python process, so the loop, the dashboard API, the watchers and the held reads share that core. An open dashboard tab polls the API and takes time on the same core | Measured (CPU); its effect on the cycle time is a hypothesis. The sampler (status row 3) collects the evidence |

**Correction, 11:10 ET (from the G-loop brief, `docs/audit/research/loop-after-tick-budget-2026-11-19.md`, checked against the log).** The slow part of gaps 1, 3 and 5 is narrower than C1 says. From the cycle line to the line "mirrored N local rows to Postgres" (the end of the history write) took 60 s, 44 s and 59 s (14:55:13 to 14:56:13; 15:16:25 to 15:17:09; 15:32:14 to 15:33:13). In the next, normal cycle the same span took 5-12 s. The steps after it, the watcher included, took only 1-9 s. So in those three gaps the watcher was **not** the cause; the time went into the steps up to and including the history write and the Postgres mirror (manual-close resolution, post-exit trace, history write). Which one is not in the log: fix N2 names it. C2 (the watcher hang) applies to gap 4 only, and is still not proven. N3 alone would not have prevented gaps 1, 3 and 5.

### 1.4 Why it matters today

One `long_term` lot is open. The same-day rule sells it from 15:40 ET (the last entry is at 15:29). A sale needs cycles that run on time from 15:29 to 15:50. Yesterday's gaps were at 14:54-15:33. Today has no test load and a lot of spare time (≥ 39 s a cycle), so I expect the sale window to be normal. That is an opinion. I will watch it (status row 4). Nothing here can be changed in market hours.

## 2. Alert 2: Automatic failure check not run

- `/api/rule_loop`: `available: false`, `status: missing`, note "no loop report has been written yet: the nightly loop has not produced rule_loop/latest.json on this machine".
- The nightly loop runs only when something starts it. Its LaunchAgent is not installed (`~/Library/LaunchAgents` has `ai.wybe.tbot` and the morning restart only), and `~/.trading-bot/rule_loop/` does not exist. `rule_loop_enabled` is true. This is decision P10: your two install commands in `docs/ops/README.md`, or a run by hand.
- **No automatic pause exists yet.** Plan task T5.6 (automatic pause and switch) was not built: `paper_auto_switch_enabled` and an automatic-pause step are not in `src`. The page's sentence "Nothing pauses long_term automatically while there is no loop report" is true, but it suggests that a report would bring a pause. It would not. After the loop runs, the page will still show an "Automatic failure check not run" item ("no failure check was reported") until T5.6 is built.
- On paper the loss halts are off by your decision of 18 Nov (PAPER-LOSS-HALTS-OFF). What still protects each `long_term` lot: the -20% stop, the +15% target, the same-day sale at 15:40, $1,000 a contract and the $2,000 envelope (R21).

## 2b. Shadow trading: "I see trades, but the numbers show no trades" (added 10:16 ET)

What the database holds today (read-only, `shadow_prediction`, 09:32-10:13 ET): **52 rows, and all of them are what-if rows.** 22 are signal-desk views under the shared bar (item 19, new today: `mean_reversion_below_bar` 19, three others 1 each). 30 are opening-drive picks refused for low confidence. **0 rows are a strategy's own shadow trade** (`opening_drive`, `macd_rsi`, `signal_desk`): each of them is still held below its own bar today.

`/api/all_trades` (the "All trades" section) at 10:14 ET:

| Strategy | Kind | Rows | With a result | Open (waiting) |
|---|---|---|---|---|
| opening_drive | what-if | 31 | 0 | 31 |
| signal_desk | what-if | 23 | 0 | 23 |
| long_term | what-if | 33 | 0 | 33 |
| opening_drive, macd_rsi, signal_desk | shadow (own) | 0 | 0 | 0 |
| long_term | paper | 1 | 1 | 0 |

Two reasons the numbers are empty. Both are by design, and the page does not say them clearly:

1. **No row has a result yet.** A what-if is graded 1 hour after it is recorded (`hold_hours` 1.0). The first one is due at 10:32:59 ET. Until then every row is "open" and there is no dollar figure. Grading itself works: yesterday's what-if rows were graded (last at 15:09 ET, 18 Nov).
2. **What-if rows never count in a strategy's own numbers.** The strategy boxes and the Shadow stats table count only a strategy's own trades (CLAUDE.md, DESK-SHADOW-BAR: what-if names "never count as `signal_desk`'s own record ... and never make `/api/shadow` look fresh"). So the boxes show the last own trade: `signal_desk` 18 Sep, `opening_drive` 29 Oct, `macd_rsi` 18 Nov 15:37 ET. The what-if dollars appear only in the "All trades" section, once graded.

So nothing is out of sync between the two stores; the page shows two different counts and does not explain the gap well enough. Proposed fix H (section 3).

The page you pasted at 10:16 ET shows three more places where two numbers disagree. Each one comes from a different window or source, and none is a lost record:

| On the page | Says | Why it differs |
|---|---|---|
| "Open (not yet graded)" in the glance block | 0 | It counts only a strategy's own shadow trades. The 54 what-if rows that are open are counted lower down ("54 waiting for their hold to end") |
| `macd_rsi` box "Day" | 0W / 1L | "Day" is the **last 24 hours** (`_TREND_WINDOWS`, `api.py:6193`), not today's session. The loss closed 18 Nov 15:37 ET, so it shows until 15:37 today. The top table's "Today" is the Eastern market date: 0W / 0L |
| "35 graded trades across 4 strategies" against "All time 472 graded" | 35 vs 472 | 35 is "How each strategy is grading": real paper lessons, per path. 472 is the modelled top-picks record (`shadow_prediction`). Two different populations under similar words |

Fix H covers these too: name the window ("last 24 h"), say "own trades only" next to each own-trade count, and put the what-if count beside it.

Paper today, for the record: `long_term` bought the TSLA 4 Dec 410 call at $7.85 at 09:33 and its -20% stop sold it at $5.95 at 09:54 (-$190.13 after fees). It then bought the TSLA 18 Dec 355 put at $9.15 at 09:56 (bid $8.95 at 10:15). That lot is due for the same-day sale from 15:40 ET.

## 3. Plan (proposed; each item waits for your word)

Market hours today: read-only only (CLAUDE.md working practice).

| # | When | Item | Size | Bot loads? |
|---|---|---|---|---|
| T1 | Today 10:12-16:10 | CPU sampler of the bot, one row a minute (running) | — | No |
| T2 | Today 15:25-15:50 | Watch the cycle gaps and the same-day sale of TSLA261218P00355000; report at 15:50 | — | No |
| A | Tonight | The gap notice says its date when the gap is not from today ("yesterday, 18 Nov, 15:31 to 15:33 ET"), and a gap from an earlier session leaves the page once today's session has run on time. Test: `test_a_gap_from_yesterday_read_as_today` | Small | Yes (page + `cadence.py`) |
| B | Tonight | Log the time of each step after the tick when a cycle runs late (one line, with the slowest step named), so C1 and C2 can be proven from the log | Small | Yes (record-only log line) |
| C | Tonight, after B | The record-only steps after the tick may not delay the next cycle: a time budget for them (skip and say so when the next cycle is due), and the SPY/QQQ watcher's request off the loop thread or under a hard deadline | Medium; loop thread, so full review + independent verifier | Yes |
| D | Tonight | R4 tail: record, per option-snapshot request, when it was sent and when it ended; find why a 3 s read timeout let a read run about 98 s; then a hard wall deadline for the whole read (stop waiting at the budget plus a margin, keep what arrived). R4's rollback branch stays as it is | Medium; data path | Yes |
| E | Tonight | Alert 2 says what is true: "No automatic pause exists yet (T5.6 is not built). Paper loss halts are off on paper by your decision of 18 Nov. Each long_term lot keeps its stop, target and same-day sale." | Small | Yes (page) |
| F | Your decision | The nightly loop: install the LaunchAgent (your two commands, `docs/ops/README.md`), or I run `scripts/rule_loop.py nightly` by hand after 16:20 ET. It makes the shadow rule replays run; it adds no pause | — | No |
| G | Research, tonight | Which dashboard routes cost the bot the most CPU, and whether the page should poll less (C5) | Research | No |
| H | Tonight | Each shadow strategy box shows a second line: "what-if today: N rows, M graded, net $X (before fees; not this strategy's own record)", and says "no own shadow trade today: held below its bar" when that is the case. The own-record numbers do not change | Small | Yes (page + one read) |
| T3 | Today about 10:37 | Check that the first what-if rows got their results (graded > 0 in `/api/all_trades`). **Done 10:37 ET: grading works.** opening_drive what-if 48 rows, 3 graded (1 independent, a loss, net -$86); long_term what-if 50 rows, 4 graded (net -$340 on 1 independent); signal_desk what-if 38 rows, 0 graded, as expected (its first row is due at 10:40). Paper long_term: 2 trades, net -$90.27 (-$190.13 and the manual sale +$99.86) | — | No |

Order: A, B and E are small and independent. C waits for B's first evening log, or for the CPU sample. D is separate (the chain module). Every bot-loaded item: tests first, review, independent verifier, full suite; merge after the close; restart only while the book is flat.

## 4. Not claimed

- That C2 is the cause of the 4.5-minute gap. The bot does not log the time of each step; fix B makes it provable.
- Why the R4 read ran 103.9 s with a 3 s read timeout. The causes in C3 are possibilities, not findings.
- That the 18 Nov test load caused the gaps. The time match is a correlation.
- That today's sale window will be clean. Today's spare time says it probably will be (an opinion).
