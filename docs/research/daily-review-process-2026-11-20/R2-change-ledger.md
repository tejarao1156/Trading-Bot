# R2. Retroactive change ledger, 27 Oct to 20 Nov 2026

Written Fri 20 Nov 2026, 14:25 ET. Read-only. No code, setting, order or file under `~/.trading-bot` was changed.
Today (20 Nov) is a partial session. Figures for 20 Nov are as of 14:08 to 14:23 ET and will move.

## 0. How to read this file

Labels. **M** = measured (a query or a log line I can name). **I** = inferred (my reading of M facts). **O** = opinion.
Under 30 independent observations a figure is "insufficient". Under 10 it is "noisy" (CLAUDE.md section 5).

Sources (all read only).
1. `CLAUDE.md` dated entries, `docs/BUILD-STATUS.md` "In-session authorisations", `docs/PLAN-2026-11-1*`, `docs/research/eod/*.md`, `docs/SHADOW-FIRST-PLAN-2026-11-16.md`, `docs/LESSONS.md`.
2. `git log` of `src/tbot/config.py`, `src/tbot/storage/config_table.py` (commit time) and `git reflog base_tsla` (merge time).
3. `logs/tbot.err.log`: boot lines. These give the **effective time** of a change (first boot with the new value in force). A commit time is NOT an effective time.
4. Ledger `~/.trading-bot/tbot.sqlite3`, opened with `mode=ro` and `PRAGMA query_only=ON`: `trade_postmortem`, `shadow_prediction`, `long_term_prediction`, `signal_reading`, `macd_rsi_bar`, `rejection`, `account_snapshot`, `host_gap`, `post_exit_price_trace`, `position_price_snapshot`, `strategy_parameter_*`, `capital_event`.
5. GET only: none needed. No other network.

Method notes.
- "Independent" = non-overlapping hold windows, one day at a time, by the repo's own rule (`independent_rows`: sort by resolve time, keep a row only if it starts at or after the last kept row ended). My figures include all graded rows. The review script's figures leave out degraded minutes, so they differ (19 Nov drive what-if: mine 6 windows, 4 wins, -$9; the script, -$178). [M]
- **All what-if grades are provisional.** The shadow grader picks the nearest book row with no age check. On 19 Nov, 78.7% of `long_term` what-if exit bids were carried copies and 14.2% of those grades flip win/loss on the next fresh bid (`docs/LESSONS.md`, 19 Nov; plan item N22). I did not re-grade. [M, from the lessons file]
- `trade_postmortem` holds closed lots only. Real-trade figures are after fees (the table's `net`). [M]
- Times are Eastern. Stored UTC stamps were converted with the zone database (EST from 1 Nov).
- Settings rows that equal the built-in default print no boot warning. A hand-set row that equals the default is invisible to me.

## 1. The ledger

"Made" = commit, row-write or operator-word time. "Live" = first boot line with the change in force. "Words" = the operator's own words as copied into the repo; "Reading" = the builder's reading of his words (the repo says so in the row).
Sessions after = live sessions only (host-asleep days are not counted; see section 2).

### 1.1 Code and setting changes

| ID | Made (ET) | Live (ET) | Strategy | Key or rule: old -> new | By | Stated reason | Sessions after | Outcome after | Status |
|---|---|---|---|---|---|---|---|---|---|
| C01 | 27 Oct 22:53 to 23:40 | 28 Oct 08:13:05 | `long_term` (new) | New strategy. $1,000 a contract, $2,000 envelope (R21), 14-90 DTE target 28, take-profit +15%, stop 25% -> **20%** (23:40, sweep), 2 fires a day (R20), 45-day max hold | Words 27 Oct ("looks like the strategies which we're using is not working. Let's go for long-term strategy...") plus builder additions (stop, R20, R21, max hold) | Short-term strategies not working | 28 Oct, 29 Oct, 2 Nov, 3 Nov (4 live; 26/27/30 Oct asleep) | **0 fills.** R2 refused 369 of 369 proposals (12, 17, 252, 88). First fill 4 Nov 11:59 [M] | Kept. The 2-week to 1-month hold was reversed by C21a |
| C02 | 27 Oct 23:36 | 28 Oct 08:13 | all proposers | `max_trades_per_day` 1 -> 15; `opening_drive_max_fires_per_day` 1 -> 15; `macd_rsi_max_fires_per_day` 1 -> 10 (defaults; CAP-REVERT) | Words 27 Oct ("if you make $10 trades per day, we'll make $120") | Undo FRIDAY-MODE's one trade a day (19 Oct) | 28 Oct on | 28 Oct: 8 real trades in one day [M]. Every one of 96 boot lines from 13 Oct to 20 Nov reads `max_trades_per_day=15 [settings row]` [M] | Kept. Moot: see R2 in section 3 |
| C03 | 28 Oct 02:16 | 28 Oct 08:13 | chain, all | Webull request cap 48 -> 60 a minute (RATELIMIT60) | Words 27/28 Oct ("puy 60 hitd prt min as max", read as 60 hits a minute) | Use the vendor's own limit | 28, 29 Oct | Chain usable 100% and 99% of in-session minutes [M] | Superseded by C19 (240) |
| C04 | 2 Nov 10:36 (0.30) and 10:52 (0.33) | **2 Nov 14:30:53** (row 0.40 outranked the default at the 14:28 boot) | shared: drive, desk, untagged | `learning_act_threshold` 0.40 -> 0.30 -> **0.33**. The desk's chart cap (0.8 x bar) fell 0.32 -> 0.264 | Words 2 Nov ("We have to become more sensitive...") read by the builder | Drive stuck near 0.19; "make more trades" | 14 sessions, 3 Nov to 20 Nov | Drive confidence is **0.186 on all 450 recorded refused fires**, 10 to 20 Nov. It is under 0.40 and under 0.33. 0 real drive trades since 29 Oct. 0 desk readings acted in the window [M] | Kept. No effect on any trade [I] |
| C05 | 2 Nov ~11:3x | **3 Nov 08:37:29** (row set 07:56 to 08:37) | desk, news path | `news_cluster_enabled` True -> False on paper (settings row) | Words 2 Nov ("we can ignore news for now"), reading | News adds little | 3 Nov to 20 Nov | Row still in force (621 log warnings to 20 Nov). Effect never measured [M] | Kept. Open |
| C06 | 3 Nov 01:29 to 07:55 | 3 Nov 07:56:06 | `strategy_space` (new, mode act) | 18 signal rules, 36 sides, gate: 30 trades and a Bonferroni bound | Words 3 Nov ("validate those end-to-end ... for each strategy, I want a box...") | Try many strategies | 4 Nov to 12 Nov | 7 shadow trades, all 4 Nov: 5 windows, 4 wins, -$18 (raw -$48). 0 of 36 sides ever eligible [M]. Insufficient | **Removed** 13 Nov 00:12:30 (C16) |
| C07 | 3 Nov 21:05 | 4 Nov (effective date) | account | Capital event +$479.75 ("bring the book to $2,000 total, replaces the earlier $5,000 Friday-mode plan") | Operator (note in `capital_event`) | Smaller book than the $5,000 of FRIDAY-MODE | 4 Nov on | Float $1,061.68 -> $1,541.43 [M] | Kept |
| C08 | 3 Nov 10:08 to 11:53 | 3 Nov 11:53:17 | caps | Stale rows cleared: `daily_trading_budget` 900 -> 1500, `max_dte` 45 -> 90, `option_book_max_dte` 60 -> 105. `max_cost_per_contract` 250 -> 1500, then a row at **1000** appeared (11:53 to 16:06) | By hand; author not recorded in the sources I read | FRIDAY-MODE (19 Oct) was **not in force**. Boot ERROR "FRIDAY-MODE SETTINGS NOT IN FORCE" 13 times, 28 Oct to 3 Nov 10:08 [M] | 3 Nov | The 1000 row was cleared by C10 on 4 Nov 10:33:31 | Kept. FRIDAY-MODE reached the live bot 15 days late (budget, DTE) and 16 days late ($1,500 cap) |
| C09 | 4 Nov ~10:1x | 4 Nov 10:33:31 | chain, paper | Hot band `hot_max_dte` 45 -> 21 days | Words 4 Nov ("Can you fix it and repush it?"), reading | Zero trades; chain refused most cycles | 4 Nov to 9 Nov | Chain usable minutes: 3 Nov 35%, 4 Nov 56%, 5 Nov 80%, 6 Nov 51%, 9 Nov 58%, then 10 Nov **8%** [M] | Partial. Cause fixed by C19 |
| C10 | 4 Nov ~11:4x | 4 Nov 11:54:33 | `long_term` | R2 ceiling for `long_term` = its own $1,000, not 40% of float (about $547) | Words 4 Nov ("find and all fix these"), reading | R2 refused every proposal | 4, 5, 6 Nov | First fill 11:59. 4 to 6 Nov: 5 lots, +$464.31 (4 wins) [M]. Insufficient | Kept |
| C11 | 6 Nov 04:35 | 6 Nov 06:00:30 | drive, `macd_rsi`, desk | Tier gate: `*_mode` shadow (no real order); `long_term_mode` act | Builder. His words not found in the sources I read | Strategy tiers | 6 Nov on | Real orders by the three after: 0. The drive's last real trade was 29 Oct, before the gate [M] | Kept. Changed no order [M] |
| C12 | 5 Nov (ask); 6 Nov 10:02 | **6 Nov 17:03:50** (row `long_term_max_fires_per_day`=2 outranked the new default 10 at the 17:01 boot) | `long_term` | R20 cap 1-5 -> 1-10; default 2 -> 10 | Words 5 Nov ("Oh, why don't you do it at 10?") | The cap closed him out on 5 Nov | 9 Nov to 20 Nov | Cap never reached. Most lots in a day: 7 (19 Nov). Binding rules were R7, R21, R9, then R14/R15 [M] | Kept. Not binding [I] |
| C13 | 9 Nov 04:19 | 9 Nov 06:00 | drive, `macd_rsi`, desk | Shadow auto-promotion, floor 5 independent trades | Words 9 Nov ("Low floor, e.g. 5 trades.") | Let shadow tune daily | 9 Nov to 20 Nov | **0 auto-promotion rows.** 12 tuner proposals, all "insufficient" (0 to 24 trades) [M] | Open. Nothing to learn from |
| C14 | 10 Nov 01:24 | 10 Nov 03:06:55 | drive | Record what-if rows for fires the confidence gate refused (cap 100 rows a day) | Builder | Refused fires were invisible 30 Oct to 9 Nov | 10 Nov on | 450 rows, 10 to 20 Nov. Cap hit 18 Nov 14:09 [M] | Cap raised by C21f |
| C15 | 10 Nov 03:05; 11 Nov 19:33 | 10 Nov 03:06; 11 Nov 19:35 | `long_term`, drive | Record-only: give-back shadow, trend/reversal shadow, drive earn-back readiness | Words 10 and 11 Nov ("I did not able to identify the reversals...") | Reversals | 10 Nov on | Give-back: 20 lots, 9 would have sold, bid-to-bid +$209. Trend: 18 lots, 11 sells (3 in profit, 8 in loss), -$239 [M]. Insufficient | Open |
| C16 | 12 Nov | 13 Nov 00:12:30 | `strategy_space` | Removed (code, routes, keys) | Operator | 7 trades, -$48, 0 eligible sides | n/a | Settings rows 170 -> 163 at that boot [M] | Done. Reverses C06 |
| C17 | 15 to 17 Nov | 16 Nov 02:49; 16 Nov 10:55; 17 Nov 16:14 | LLM layer, learning loop | "Run Council Now" buttons; rule-loop switches; Apply gate (refuses all `long_term` proposals) | Words | Learning | n/a | No trade effect. The nightly loop is not installed (EOD 19 Nov) [M] | Open |
| C18 | 17 Nov 15:41 (words) | 18 Nov 02:03:38 | chain | R4: 6 requests in flight, 2 retries, cap 60 -> **240** | Words 17 Nov ("I'll get you the premium with that. Maybe you can hit multiple times...") | Chain refused 79 to 92% of minutes, 10 to 16 Nov | 18, 19, 20 Nov | Chain usable 94%, 88%, 95%, against 8, 21, 18, 8, 10, 2% on 10 to 17 Nov [M]. No HTTP 429 answer [M] | Kept. See R8 |
| C19 | 17 Nov 22:51 ("yes to all"), 22:58 | 18 Nov 02:03:38 | `long_term` exits | HELD-WATCH-ACT: held lot is read in-cycle when the chain has no fresh quote (`held_read_mode` act) | Reading of "yes to all" | Two lots could not stop for 69 cycles on 17 Nov | 18 to 20 Nov | 18 Nov: both stops sold on a fresh book at 09:31. 19 Nov: 25 of 30 held reads skipped (pause rule) [M, EOD report] | Kept |
| C20 | **18 Nov 14:19:29** | 18 Nov 14:23:27 | `macd_rsi`, desk | 9 shadow rows (section 1.2) | Words 18 Nov 14:17 to 14:18 ("make it trade today ... more lenient"), reading | Shadow strategies do not trade | 18 (1h37m), 19, 20 Nov | See section 1.2 | One row reversed (C22). The rest kept |
| C21a | 18 Nov 14:29 | **19 Nov 06:18:24** | `long_term` | `long_term_same_day_only` False -> True: sell every lot the same day (15:40) | Words 18 Nov 10:32, 11:22; 22:50 ("can you push the long term changes for paper aswell?"), read as (a) | Overnight hold lost $540 | 19, 20 Nov | Before: 6 overnight lots, 2 wins, -$280.80. After: 11 lots, 8 wins, +$321.56 (20 Nov partial) [M]. Insufficient. Selection bias: see sections 4.1 and 6 | Kept |
| C21b | 18 Nov 15:20 | 19 Nov 06:18:24 | `long_term` | Loss halts and R7 off on paper: `paper_loss_halts_enabled` and `paper_friction_budget_enabled` True -> False | Words 18 Nov 10:32, 12:00; 22:50 | "paper ... shouldn't stop" | 19, 20 Nov | Lots a day: 14 lots in 9 sessions (4 to 16 Nov, 1.6 a day) -> 7 and 4+. R7 refusals gone; R14/R15 (buying power) now top [M]. No halt armed in the whole window; the only hit in the log is 7 to 8 Oct [M] | Kept. Insufficient |
| C21c | 18 Nov (item 9b) | 19 Nov 06:18:24 | `long_term` chain | Warm band reads `long_term`'s DTE and delta window first (3 of 6 warm batches) | Reading of 18 Nov 10:47 words | Warm rows older than R9's 300 s | 19, 20 Nov | p90 row age, in-session reads: 19 Nov median 404 s (74% of reads over 300 s); 20 Nov median 249 s (44% over). R9 refusals 133 (18 Nov) -> 76 -> 21 [M] | Kept. The model said 242 s; live is 249 to 404 s |
| C21d | 18 Nov (item 13) | 19 Nov 06:18:24 | chain | Send nothing more after an HTTP 429 | Builder (review finding) | A 429 kept the dispatcher sending | 19, 20 Nov | 0 rate-limit answers. **Not exercised** [M] | Kept. Untested live |
| C21e | 18 Nov 21:34 (item 19) | 19 Nov 06:18:24 | signal desk | Shadow-only what-if bar `signal_desk_shadow_act_threshold` 0.08 (shared bar stays 0.33) | Words 18 Nov 14:18 | 0 of 164 desk rows reached a contract | 19, 20 Nov | 110 rows (19 Nov): 6 windows, 1 win, -$146. 83 rows at 14:23 (20 Nov; windows as of 14:08): 4 windows, 0 wins, -$127. Pooled 10 windows, 1 win, -$273 [M]. Insufficient | Kept |
| C21f | 19 Nov ~06:17 (written between the 06:00 and 06:18 boots) | 19 Nov 06:18:18 | drive | `shadow_confidence_refusal_max_rows_per_day` 100 -> 400 (settings row) | Builder, under the 14:18 words | The 18 Nov record stopped at 14:09 | 19, 20 Nov | 19 Nov: 260 rows. 20 Nov: 13 (so far) [M] | Kept |
| C22 | 19 Nov 06:17:44 | 19 Nov 06:18:18 | desk | `signal_desk_macd_cross_floor` **0.0 -> 0.20** (correction of C20's wrong-way row) | Builder (item 18 direction check) | The code ADDS the floor to a cross's strength. 0.0 is the strictest value, not the loosest | 19, 20 Nov | Wrong value held 15 h 55 min; 1 h 37 min of it was live session [M] | Done. See R4 |
| C23 | 18 Nov 20:56 (words) | Not bot-loaded (a script) | 3 shadow strategies | SHADOW-DAILY-TUNING: one step a day, no sample floor | Words 18 Nov 20:56 ("i have asked you to remove 30 trade limit right it have to do it daily with what it got") | Shadow never reaches 30 trades | 19 Nov | Report 19 Nov: KEEP for all three. "Earlier changes: none recorded." Change record `[]` [M] | Open. The record is empty |
| C24 | 20 Nov 13:22 and 13:43 | none yet | all | Standing daily rule review asked ("we have to enhance the rukes right u didnt do it yesetrday?") | Words | Rules were not tuned on 19 Nov | n/a | `docs/rules-daily/` holds only a README [M] | New |

### 1.2 C20 in detail: the nine rows of 18 Nov 14:19 (parameter versions: `macd_rsi` v2, `signal_desk` v2)

| Key | Old -> new | Loosens? | Check against the code |
|---|---|---|---|
| `macd_rsi_rsi_low` / `_high` | 30 / 70 -> 45 / 55 | Yes | Boot line: CALL at RSI at or under 45, PUT at or over 55 [M] |
| `macd_rsi_adx_flat` | 20 -> 5 | Yes | "ignores a signal when ADX is under 5" [M] |
| `macd_rsi_last_signal_min` | 330 -> 385 | Yes | Window to 15:05 [M] |
| `macd_rsi_cooloff_min` | 15 -> 0 | Yes | |
| `macd_rsi_max_fires_per_day` | 10 -> 15 | Yes | |
| `signal_desk_mean_reversion_rsi_low` / `_high` | 30 / 70 -> 45 / 55 | Yes | |
| `signal_desk_macd_cross_floor` | 0.20 -> 0.0 | **NO. Strictest.** | `strength = min(0.75, floor + min(1, hist) * 0.55)` (CLAUDE.md, 18 Nov correction) |

Outcome after, `macd_rsi`. Signals per session with bars: 11 in 14 sessions before (0.8 a session); 1, 4, 5 on 18, 19, 20 Nov. Of the 10 after: 9 "no contract" (the cost gate refuses; friction $5 to $7 against $3.00 on 5+ DTE) [M for the counts, O for the cause]. Own what-if rows: 2 (-$5, -$15). Insufficient.
Outcome after, desk `mean_reversion`. Readings: 216 in 9 days before (24 a day, 46% right); 504 in 3 days after (168 a day, 47% right of 501 graded). Its mirror was right 54% before and 53% after. The loosening changed volume by about 7 times and information by nothing [M, I].

### 1.3 Not listed as separate rows

- 28 Oct to 29 Oct record-only builds (POSITION-SNAPSHOT, STRATEGY-STATUS, TREND-STRENGTH). No rule changed. [M]
- 9 Nov to 16 Nov LLM council, daily review, paid fallback, Run-Council buttons (C17 groups them). No trade-path effect (CLAUDE.md section 3).
- Changes before 23 Oct (FRIDAY-MODE 19 Oct, PROFIT-TURN 13 Oct) appear only where they explain a later row.

## 2. Day by day, last 20 sessions (26 Oct to 20 Nov)

`C..` marks the day a change took effect (live time in section 1). Chain % = share of 09:30 to 16:00 minutes with an accepted chain read (log lines `webull_chain: hot a/b` against "refusing the cycle"). What-if grades are provisional (section 0).

### 2.1 System and data (shared by every strategy)

| Date | Cycles in session (of about 389) | Chain usable | Live changes |
|---|---|---|---|
| Mon 26 Oct | 6 | n/a | Host asleep (gaps to 61 min) |
| Tue 27 Oct | 0 | n/a | Host asleep 17.2 h. Build night |
| Wed 28 Oct | 389 | 100% | C01, C02, C03 (08:13) |
| Thu 29 Oct | 389 | 99% | |
| Fri 30 Oct | 7 | n/a | Host asleep |
| Mon 2 Nov | 388 | 79% | C04 (14:30) |
| Tue 3 Nov | 388 | 35% | C06 (07:56), C05 (08:37), C08 (11:53); cap row 1000 from 11:53 |
| Wed 4 Nov | 388 | 56% | C09 (10:33; cap row cleared), C10 (11:54); capital +$479.75 (C07) |
| Thu 5 Nov | 389 | 80% | |
| Fri 6 Nov | 388 | 51% | C11 (06:00); C12 (17:03, after the close) |
| Mon 9 Nov | 388 | 58% | C13 (06:00) |
| Tue 10 Nov | 388 | **8%** | C14 (03:06) |
| Wed 11 Nov | 389 | 21% | C15 (19:35, after the close) |
| Thu 12 Nov | 388 | 18% | |
| Fri 13 Nov | 389 | **8%** | C16 (00:12) |
| Mon 16 Nov | 388 | 10% | C17 (02:49, 10:55) |
| Tue 17 Nov | 381 | **2%** (log; the 18 Nov review says 6%) | C17 (16:14); restart 15:54 |
| Wed 18 Nov | 379 | 94% | C18, C19 (02:03); C20 (14:23) |
| Thu 19 Nov | 389 | 88% | C21a to C21f, C22 (06:18) |
| Fri 20 Nov (to 14:08) | 281 | 95% | none. C24 asked 13:43 |

[M] for every cell. 26, 27 and 30 Oct have no usable data. Only 28 and 29 Oct count as live sessions in the first week after the 27 Oct decisions.

### 2.2 `long_term` (paper, real orders)

Columns: proposals (rows) / risk-allowed. Top refusing rules (rows; one row can carry several rules). Lots opened and closed. Closed: n / wins / net after fees. What-if = independent windows / wins / net (raw row sum). R2 = per-position cap. R6 = cost gate. R7 = day friction budget. R9 = quote age. R14 = intraday margin deficit. R15 = concurrent exposure. R21 = $2,000 envelope.

| Date | Proposals / allowed | Top refusals | Opened | Closed n / W / net | How they sold | What-if (raw) | Changes live |
|---|---|---|---|---|---|---|---|
| 28 Oct | 12 / 0 | R2 12, R15 12, R14 12 | 0 | 0 | | 1 / 1 / +270 (+910) | C01 |
| 29 Oct | 17 / 0 | R2 17, R15 16, R14 15 | 0 | 0 | | 3 / 0 / -220 (-1,660) | |
| 2 Nov | 252 / 0 | R2 252, R15 251, R14 180 | 0 | 0 | | 6 / 2 / -185 (-16,155) | C04 |
| 3 Nov | 88 / 0 | R2 88, R15 88, R14 82 | 0 | 0 | | 6 / 2 / -45 (-1,490) | C08 |
| 4 Nov | 55 / 2 | R2 47, R9 15, R15 6 | 2 | 2 / 1 / -25.27 | target +17.8%; stop -22.0% | 4 / 2 / +190 (-1,955) | C09, C10 (first fill 11:59) |
| 5 Nov | 5 / 4 | R15 1, R14 1 | 2 | 2 / 2 / +324.72 | 2 targets (+15.7%, +32.3%) | 1 / 1 / +1,015 (+4,165) | |
| 6 Nov | 21 / 3 | R7 17, R6 8, R9 2 | 2 | 1 / 1 / +164.86 | target +25.0% | 3 / 2 / +150 (-635) | C11, C12 |
| 9 Nov | 175 / 3 | R7 169, R15 168, R14 166, R21 166, R9 74 | 2 | 1 / 1 / +224.86 | target +28.8% (lot of 6 Nov) | 6 / 3 / +210 (+1,189) | C13 |
| 10 Nov | 5 / 1 | R7 4, R6 3 | 1 | 2 / 0 / -360.26 | 2 stops (-22.2%, -22.4%), lots of 9 Nov | 1 / 0 / -15 (-185) | C14 |
| 11 Nov | 34 / 0 | R7 34, R6 5 | 0 | 1 / 1 / +394.86 | target +37.0% at 09:30:39, lot of 10 Nov | 4 / 2 / -15 (+490) | C15 |
| 12 Nov | 31 / 5 | R15 21, R14 21, R21 21, R7 13 | 3 | 3 / 3 / +884.60 | 3 targets (+48% to +60%), 15:41 to 15:59 | 4 / 1 / -120 (-815) | |
| 13 Nov | 4 / 0 | R6 4 | 0 | 0 | | 1 / 0 / -5 | C16 |
| 16 Nov | 10 / 2 | R6 7, R7 7, R15 6, R14 5 | 2 | 0 | (2 puts held to 18 Nov) | 3 / 1 / -25 (-285) | C17 |
| 17 Nov | 2 / 0 | R15 2, R14 2, R21 2 | 0 | 0 | held lots could not stop (no fresh quote) | 1 / 0 / -50 (-85) | |
| 18 Nov | 281 / 0 | R7 281, R6 137, R9 133 | 0 | 2 / 0 / -540.26 | 2 stops (-31.8%, -36.4%) at 09:31 | 6 / 1 / -465 (-16,232) | C18, C19 |
| 19 Nov | 302 / 15 | R15 211, R14 211, R6 208, R9 76 | 7 | 7 / 4 / -97.91 | 2 stops (-24.2%, -21.0%), 3 manual Sells, 2 same-day sales at 15:41 | 6 / 3 / -331 (-61) | C21a to C21e |
| 20 Nov (to 14:08; rows 254 at 14:23, refusal counts at 14:08) | 254 / 23 | R15 188, R14 161, R6 149, R9 21, R21 16 | 4 | 4 / 4 / +419.47 | 3 targets (+16.5%, +15.2%, +16.7%), 1 manual Sell | 4 / 3 / +305 (+10,462) | none |

All real figures [M]. Whole record 4 Nov to 20 Nov: 25 lots, 17 wins, **+$1,389.67**. 64% of it (+$884.60) is the three lots of 12 Nov. Without 12 Nov: 22 lots, +$505.07. 25 lots is under 30: **insufficient**.

Exit classes over the 25 lots [M, from `exit:` log lines]: 12 targets +$2,513.37 (12 wins); 7 stops **-$1,470.91** (7 losses); 4 manual Sells +$284.46; 2 same-day sales +$62.75.
The seven stop sales fell on average **-25.7%** against a -20% stop (-22.0, -22.2, -22.4, -31.8, -36.4, -24.2, -21.0).

What-if raw sums swing by $10,000 to $16,000 a day (2 Nov -16,155; 18 Nov -16,232; 20 Nov +10,462). Independent windows swing -$465 to +$305. The raw sum counts the same move many times. [M]

### 2.3 `opening_drive` (shadow since 6 Nov; real orders in the window only 28 and 29 Oct)

| Date | Real trades n / W / net | What-if rows (refused fires) | Independent windows / W / net (raw) | Main refusal | Changes live |
|---|---|---|---|---|---|
| 28 Oct | 7 / 6 / +97.16 | none recorded | | what-if twins refused COST_GATE 3 | C01, C02 |
| 29 Oct | 2 / 1 / -28.24 | none recorded | | COST_GATE 3, SPREAD 3 | |
| 2 Nov to 9 Nov (6 sessions) | 0 | **none: not recorded** until 10 Nov 03:06 | | frozen confidence 0.186 under the bar (I) | C04 (2 Nov), C11 (6 Nov) |
| 10 Nov | 0 | 5 | 2 / 1 / +30 (-84) | CONFIDENCE_BELOW_THRESHOLD, 0.186 | C14 |
| 11 Nov | 0 | 28 | 5 / 2 / +75 (+143) | same | |
| 12 Nov | 0 | 31 | 4 / 1 / -57 (**+2,956**) | same | |
| 13 Nov | 0 | 2 | 1 / 0 / -11 | same | |
| 16 Nov | 0 | 9 | 3 / 1 / +7 (-34) | same | |
| 17 Nov | 0 | 2 | 1 / 0 / -29 (-56) | same | |
| 18 Nov | 0 | 100 (cap hit 14:09) | 5 / 0 / -112 (**-2,237**) | same | C18 |
| 19 Nov | 0 | 260 | 6 / 4 / -9 (**+5,801**) | same | C21f |
| 20 Nov (to 14:08) | 0 | 13 | 2 / 1 / +90 (+1,523) | same | |

Pooled what-ifs 10 to 20 Nov: **29 independent windows, 10 wins, -$16** (raw rows 446, +$8,001). Under 30: insufficient. [M] The confidence value is the same 0.186 on every row [M]. It is a learned number that only updates from real fills, and there have been none since 29 Oct [I].

### 2.4 `macd_rsi` (shadow since 6 Nov; one real trade, 28 Oct, +$5.88)

| Date | 5-min bars | Signals | Outcome of the signals | Own what-if rows | Changes live |
|---|---|---|---|---|---|
| 26, 30 Oct | 6 each | 0 | asleep | | |
| 28 Oct | 66 | 1 | filled (+$5.88 real) | 1 twin | C01 |
| 29 Oct | 66 | 0 | | | |
| 2 Nov | 66 | 1 | no contract | | |
| 3, 4, 6, 9, 11, 13, 16 Nov | 66 each | 1 each | blocked at L2/L3 (desk did not reach the proposer) or dropped (9 blocked, 1 dropped in all) | | C11 (6 Nov) |
| 5 Nov | 66 | 2 | blocked | | |
| 10, 12, 17 Nov | 66 | 0 | | | |
| 18 Nov | 77 | 1 | no contract; EOD: a 420 call refused by R7 | 1 (-$5) | **C20 (14:23)** |
| 19 Nov | 77 | **4** | 3 no contract; 1 inside the 15:40 flatten window | 0 | C21 |
| 20 Nov (to 14:08) | 56 | **5** | 5 no contract | 1 (-$15) | |

The bar table and the shadow rows differ by one on 18 and 20 Nov. I report both. [M] Insufficient: 3 own rows in 20 sessions.

### 2.5 `signal_desk` (shadow)

Readings = direction readings graded 5 minutes later (`signal_reading`). "Right" counts correct. A reading is "acted" when it clears the shared bar: **0 of all readings, every day**.

| Date | `macd_cross` n (right) | `mean_reversion` n (right) | `conviction` / `momentum` n (right) | What-if rows (independent / W / net) | Changes live |
|---|---|---|---|---|---|
| 28 Oct | 9 (6) | 65 (32) | | | C01 |
| 29 Oct | 24 (15) | | | | |
| 2 Nov | 14 (9) | 22 (9) | 7 (4) / 7 (4) | | C04 |
| 3 Nov | | 4 (1) | | | |
| 4 Nov | 4 (2) | 15 (12) | 15 (3) / 15 (3) | | |
| 5 Nov | 8 (5) | 49 (23) | | | |
| 6 Nov | 18 (5) | 5 (4) | 5 (1) / 5 (1) | | C11 |
| 9 Nov | 7 (6) | 47 (15) | 45 (30) / 45 (30) | | |
| 11 Nov | 1 (1) | 6 (3) | 6 (3) / 6 (3) | | |
| 12 Nov | 3 (2) | 3 (1) | 3 (1) / 3 (1) | | |
| 16 Nov | 1 (0) | | | | |
| 18 Nov | 56 (29) | 26 (12) | | none | **C20 (14:23)** |
| 19 Nov | 38 (19) | **221 (113)** | | 110 rows: 6 / 1 / -146 | C21e, C22 |
| 20 Nov (to 14:08) | 19 (11) | **257 (113 of 254)** | | 83 rows so far: 4 / 0 / -127 | |

`conviction` and `momentum` have been silent since 12 Nov and `negative_gamma` never fired (plan F-R1). [M]
Mirror signals on the two what-if days: `mean_reversion_inverted_below_bar` 21 rows, 16 wins of 19 graded; the straight signal 160 rows, 12 wins of 143. Both days TSLA fell. On 9 Nov (also a trend day) the straight signal was right 15 of 47 and its mirror 31 of 47. On 18 Nov the split was 12 / 14 of 26. So the mirror wins only on trend days. [M] That is a trend, not skill [I]. Direction hit rate of `mean_reversion` over all 1,177 readings since 21 Sep: 50.3% (G9 of the 16 Nov plan). [M]

## 3. Repeated or reversed mistakes

Each item: what happened, the evidence, and the one check that would have caught it. Nothing here was changed.

### R1. A stale settings row outranked a new default, and the change did not happen (6 incidents, 24 days). [M]

| # | Key | Row held | Default asked for | Wrong value in force | Found |
|---|---|---|---|---|---|
| 1 | `max_cost_per_contract`, `daily_trading_budget`, `max_dte`, `option_book_max_dte` (FRIDAY-MODE, 19 Oct) | 250 / 900 / 45 / 60 | 1500 / 1500 / 90 / 105 | At least 28 Oct 08:13 (first logged; the boot report did not exist in earlier boots) to 3 Nov 11:53. Probably from 19 Oct (I) | Boot ERROR, 13 times from 28 Oct |
| 2 | `max_cost_per_contract` | 1000 (set 3 Nov 11:53 to 16:06) | 1500 | to 4 Nov 10:33:31 | Boot WARNING |
| 3 | `learning_act_threshold` (C04) | 0.40 | 0.33 | 2 Nov 14:28 to 14:30 | Boot WARNING, then cleared |
| 4 | `long_term_max_fires_per_day` (C12) | 2 | 10 | 6 Nov until 17:03:50 | Boot WARNING |
| 5 | `max_trades_per_day` and the two fire caps (FRIDAY-MODE 1) | 15 | 1 | Every boot line 22 Oct to 20 Nov names 15 `[settings row]` | I: the one-a-day cap was probably never in force. The 20 and 21 Oct boot lines are not in the log |
| 6 | `news_cluster_enabled` | False (intended) | True | in force since 3 Nov 08:37 | Intended. Listed so the count is honest |

The rule "clear the row by name, then restart" is written in CLAUDE.md for each of these changes. It was missed in incidents 1 to 4. The first change that mattered here (`long_term` at $1,000) ran in its first week with incident 1 still open (R2 refused it for another reason, C10).
Check: after each restart, diff every changed DEFAULT against the boot "settings table says X, built-in says Y" lines. Mark a ledger row "live" only when its line is absent. [I]

### R2. A cap was set to 1, then back to 15, and the 1 was probably never live. [M for the boot lines, I for the conclusion]

FRIDAY-MODE (19 Oct) set `max_trades_per_day` 15 -> 1. CAP-REVERT (27 Oct 23:36) set it back to 15 ("if you make $10 trades per day, we'll make $120"). Every boot line 22 Oct to 20 Nov reads `max_trades_per_day=15 [settings row]` and `opening_drive_max_fires_per_day=15 [settings row]` (83 of 83 lines; 96 of 96 from 13 Oct). The settings row won both times. The revert changed a default nobody was running. It cost a night of build and two CLAUDE.md paragraphs. Related: the $5,000 capital of the same plan became a $2,000 book on 3 Nov (C07).

### R3. A dial was loosened where it could not bind (3 times). [M counts, I cause]

| Date | Dial | What binds instead | Evidence |
|---|---|---|---|
| 2 Nov | `learning_act_threshold` 0.40 -> 0.33 | The drive's learned confidence, 0.186 | 450 of 450 refused fires at 0.186. 0 real drive trades after 29 Oct. The desk's chart cap is 0.8 x bar, so no bar change lets a chart reading act (plan G3). First seen in the record 10 Nov (drive) and 16 Nov (plan) |
| 4 Nov | Hot band 45 -> 21 days | The fetch ran out of its 10 s budget (sequential requests) | The 4 Nov note itself says so ("the fetch loop running out of BUDGET_S"). Usable minutes 80% on 5 Nov, then 8 to 21% on 10 to 17 Nov. Fixed on 18 Nov by C18 |
| 18 Nov | `macd_rsi` RSI 45/55, cooloff 0, ADX 5 | The cost gate ($3.00 friction ceiling on 5+ DTE) | Signals 0.8 -> 4 a session; 9 of 10 "no contract". 0 priced shadow trades |

Check: before changing a dial, name the stage that stopped the last 5 fires, from the funnel (`rejection`, `macd_rsi_bar.outcome`, `shadow_prediction.refusing_rule`). If it is not that dial's stage, do not change it. [I]

### R4. A "lenient" setting moved the strict way, and the next review kept it. [M]

C20 set `signal_desk_macd_cross_floor` 0.20 -> 0.0 as lenient. The code adds the floor, so 0.0 is the strictest value (strength fell from about 0.20 to 0.01). The end-of-day review of 18 Nov (16:10) listed it as "H4 Keep ... (set 14:19)", with "1 signal since, insufficient". Item 18's direction check found it that night. The correction went live 19 Nov 06:18. The wrong value stood 15 h 55 min (1 h 37 min of session) and bumped the desk's parameter version twice in 16 hours (v2, v3), so the learning window reset twice. The other eight rows are the loosening direction (section 1.2). Low cost, because the desk never acts [I]. High signal: the review judged the row by "was there data" and not by "which way did it move". Check: for each hand-set row, store the sign of "looser" from the code (the repo now has `LOOSER_SIGN`). [M]

### R5. Row sums were read as results. [M]

| Day | What-if raw sum | Independent windows / wins / net |
|---|---|---|
| 12 Nov drive | +$2,956 (31 rows) | 4 / 1 / -$57 |
| 18 Nov drive | -$2,237 (100 rows) | 5 / 0 / -$112 |
| 19 Nov drive | +$5,801 (260 rows) | 6 / 4 / -$9 |
| 2 Nov `long_term` what-if | -$16,155 | 6 / 2 / -$185 |
| 18 Nov `long_term` what-if | -$16,232 | 6 / 1 / -$465 |
| 20 Nov `long_term` what-if | +$10,462 | 4 / 3 / +$305 |

A reviewer on 19 Nov who read "+$5,801 refused" would lower the gate. One on 18 Nov who read "-$2,237" would call the gate right. Both read the same constant 0.186 and the same trending day many times. Check: show independent n first and the raw sum only as a labelled overcount. [M]

### R6. One-day verdicts that the next days contradicted. [M]

| Verdict | Day | Next days |
|---|---|---|
| "The gate was right" (drive refused fires lost: 5 windows, 0 wins) | 18 Nov | 19 Nov: 6 windows, 4 wins. 20 Nov: 2 windows, 1 win. Pooled 29 windows, 10 wins, -$16: no verdict possible |
| "Overnight is the problem" (-$540.26) | 18 Nov | 20 Nov: 4 same-day lots, 4 wins, +$419 (TSLA fell about 5%); 19 Nov same-day: 4 wins of 7, -$97.91. Two sessions |
| "`long_term` works" (+$884.60, three lots) | 12 Nov | 18 Nov -$540; 19 Nov -$98. Whole record excluding 12 Nov: +$505 on 22 lots |
| "Stops cost -$360" | 10 Nov | 11 Nov: +$394.86 on the target. The 10 Nov stops sold at -22% and the bids recovered only 3 to 4% in 2 h (7.05 -> 7.35; 5.70 -> 5.85) |
| "R4 KEEP" | 18 Nov 09:46 (16 minutes of data) | The day held (94%), 19 Nov 88%. Right, on thin evidence |

### R7. Changes arrived in bundles, so no result can be tied to one change. [I]

- 18 Nov 02:03 one restart: R4 (6 in flight, 240 cap) + held read + paid-review fallback + learning-loop switches.
- 19 Nov 06:18 one restart: same-day sale + loss halts off + R7 off + warm priority + 429 stop + desk what-if bar + the row 100 -> 400. The desk's version window v3 holds three changes: the RSI 45/55 (live since 14:23 18 Nov), the floor fix, and the new what-if bar.
- `long_term`'s three sessions 18, 19, 20 Nov each ran under a different rule set (data fixed and blind stop fixed; then same-day and no R7). Comparing 19/20 Nov to 10/17 Nov mixes seven changes and a data regime (2 to 21% chain) change. Check: give every change a bundle ID and a "live" time; compare only across a single bundle edge.

### R8. A fix was judged on the next day, and the cause came back. [M, I for "same cause"]

The chain problem is the clearest case. 4 Nov: cause named (the fetch loop ran out of its 10 s budget); fix = narrower band. 5 Nov chain 80%, "fixed". 10 to 17 Nov: 8, 21, 18, 8, 10, 2%. 17 Nov: R4 (parallel requests). 18 Nov: 94%. The cause was named 14 days before it was fixed. Every `long_term` and shadow result from 10 to 17 Nov sits on a feed that was blind 79 to 98% of the time.
The R9 quote-age gate is the second case: 133 refusals (18 Nov), 76, 21; item 9b was "accepted" in the plan by a one-fixture model (242 s); live medians were 404 s and 249 s.

### R9. The learning layer made zero changes in 4 weeks. [M]

All 29 ledger rows are by hand or by the builder. Auto-promotion wrote 0 rows. The tuner holds 12 proposals, all "insufficient" (0 to 24 trades). The rule loop is not installed (no nightly report). The daily review of 19 Nov said KEEP three times and "no change recorded in an earlier report". `strategy_space` cost a build night and was removed after 9 days with 7 trades. The cause: every learner reads its own strategy's real fills, and no shadow strategy has any (`macd_rsi` has 3 own rows in 20 sessions). The operator asked about this on 18 Nov 14:18, 20:56 and 20 Nov 13:22. It is still open. [I]

### R10. Stop and target: I found no "stop changed and changed back". [M]

The only stop change in the window is `long_term_stop_fraction` 0.25 -> 0.20 (27 Oct 23:40, 47 minutes after the 0.25 first guess). It stayed. What repeated is a different thing. The stop level (-20%) is not the realized loss (average -25.7%, worst -36.4% on a gap). Seven of seven stop sales lost, -$1,470.91, which is 106% of the 25-lot net. Hindsight (post-exit bid traces, a maximum so an upper bound; the 4 Nov stop has no trace): 4 of the 6 traced stopped lots had a bid 5% to 29% above the sale price within 30 minutes (the two 10 Nov stops: 0%) (18 Nov: 350 put 5.05 -> 6.45, 360 put 7.00 -> 9.00; 19 Nov: 410 call 5.95 -> 6.25; 340 put 7.35 -> 7.70). The 15% target also sells at the first fresh read, between +15.2% and +60.2%. One replay-based exit advice (a 35% give-back) was wrong within an hour (`docs/LESSONS.md`, 19 Nov). Insufficient (n=7 stops). [M, I]

### R11. A reading of the operator's words became the authority. [M count, I effect]

Of the 29 ledger rows, 8 say they rest on a builder reading (C04, C05, C09, C10, C19, C20, C21a, C21c; the repo labels these "My reading, correctable in one word"). Corrected so far: item 6 (R7) was "no longer read as yes" on 18 Nov 11:58; plan v4 mis-stated why N15 needed his answer (`docs/LESSONS.md`, 19 Nov); "yes to all" was read as an answer to D4/D5, L2 and the (a)/(b) question. Each correction came from a review, not from the operator. The risk is a change in force that he never named.

### R12. Some changes had no instrument on the day they were made. [M]

The 2 Nov change could not be measured: refused drive fires were not recorded until 10 Nov 03:06. The desk had no what-if rows until 19 Nov. The review script's "earlier changes" list was empty on 19 Nov although 11 hand-set row writes (9 on 18 Nov 14:19, the floor fix and the 100 -> 400 row on 19 Nov 06:17) and 5 code items (4, 5, 9b, 13, 19) had gone live in the previous 26 hours. Also the host slept on 23, 26, 27 and 30 Oct: the first week after the `long_term` decision had 2 live sessions.

## 4. What a "yesterday only" reviewer got wrong

A one-day view, a 5-session view and the whole window, side by side. Paper = real `long_term` lots after fees. "Windows" = independent windows. All what-if figures provisional.

### 4.1 Wed 18 Nov (review written 16:10)

| View | Paper | Drive what-if | Data |
|---|---|---|---|
| Yesterday (18 Nov) | -$540.26, 2 lots, 0 wins | 5 windows, 0 wins, -$112 (raw -$2,237) | chain 94% |
| 5 sessions (12 to 18 Nov) | **+$344.34**, 5 lots, 3 wins | 14 windows, 2 wins, -$202 (raw +$618) | chain 18, 8, 10, 2, 94% |
| Whole window to 18 Nov | +$1,068.11, 14 lots, 9 wins | 21 windows, 5 wins, -$97 | |

What the one-day view got wrong. It named "overnight holding" as the cause. The two puts were bought 16 Nov, then **17 Nov had 2% chain**: the exit stage held a quote 4,929 s old and could not stop them for 69 cycles (09:30 to 10:38). HELD-WATCH-ACT (C19) fixed that blind stop at 02:03 on 18 Nov, before the day began. The plan's own re-price puts about $191 of the "overnight" loss on that blind stop. About $75 is left on 6 lots (n=6, insufficient). The six overnight lots total -$280.80, but the two winners are +$619.72 and the four losers -$900.52. Item 4 (same-day) went live on this day's evidence. Selection bias (I): a lot that hit its target the same day was sold the same day. A lot that did not became the overnight group. So the overnight group is the weaker group by construction. Before the rule, the 8 lots sold the day they were bought (4 to 12 Nov) had 6 wins and +$1,348.91. [M, I]

### 4.2 Thu 19 Nov (review written 16:43)

| View | Paper | Drive what-if | Desk what-if |
|---|---|---|---|
| Yesterday | -$97.91, 7 lots, 4 wins | 6 windows, 4 wins, -$9 (raw **+$5,801**); script -$178 | 6 windows, 1 win, -$146 (raw -$2,504) |
| 5 sessions (13 to 19 Nov) | **-$638.17**, 9 lots, 4 wins | 16 windows, 5 wins, -$154 (raw +$3,463) | same (2 days only) |
| Whole window | **+$970.20**, 21 lots, 13 wins | 27 windows, 9 wins, -$106 (raw +$6,478) | |

What the one-day view got wrong. The review set KEEP for all three shadow strategies because "n=0, no trades yet". A 20-session view shows the real gap: the drive has placed no order since 29 Oct, `macd_rsi` none since 28 Oct (3 own rows in all), and the plan counts 14 sessions with no shadow trade of its own. A daily "n=0, KEEP" repeats until someone looks back. That is the point the operator made on 20 Nov at 13:22. The sign of the paper result also flips with the window (-$98, -$638, +$970). [M]

### 4.3 Mon 2 Nov (threshold lowered)

One day: the drive sat at "0.19-ish readings all morning". Whole record (10 to 20 Nov): the value is 0.186 on every fire and never moves. The 2 Nov change could not unlock a value that is frozen and was not even recorded until 10 Nov. The same-day view also could not show that the row 0.40 outranked the new default for the first minutes (R1 incident 3). [M]

### 4.4 Wed 4 Nov (hot band 45 -> 21)

One day later (5 Nov) the chain was at 80%, the best day to date, so the fix looked proven. Over 5 sessions (3 to 9 Nov) it was 35, 56, 80, 51, 58%. Four of five days were under 60%. On 10 Nov it was 8%. The cause had been named on 4 Nov and was not fixed (R8). [M]

### 4.5 Thu 12 Nov (+$884.60)

One day: three call lots, +48% to +60%, all sold 15:41 to 15:59. It reads as "the 15% target works". The stored bids stayed under the +15% line (8.39 for the 405 call) until 15:41, when the bid jumped to 11.05. At 15:40 the held quote was 1,927 s old. 51 of 296 held cycles had a fresh quote (17%). Chain usable that day: 18%. So the realized profit is the late-day TSLA move (up to 397.7), not the target rule, and the target never had a fresh quote to act on earlier. Over 20 sessions the same rule sold 12 targets at +15.2% to +60.2% (+$2,513) and stops cost -$1,471. [M for the figures, I for the reading]

## 5. What the daily review needs to carry (from this evidence)

These are the fields that would have caught R1 to R12. They are suggestions, not changes.

1. One row per change: ID, bundle ID, made (ET), **live (ET, from the boot line)**, strategy, key, old -> new, who (words or reading), reason, rollback, the "looser" sign.
2. After each restart, a check of "settings table says X, built-in says Y" against that day's ledger rows. A row is "live" only when the warning is gone (R1).
3. Before a dial moves, the funnel stage that stopped the last fires (R3).
4. Each result as independent windows first; the raw sum only labelled as an overcount; "insufficient" under 30; the N22 provisional label (R5).
5. For every change, outcomes at 1, 5 and 20 sessions, and only across one bundle edge (R6, R7).
6. A data-quality line per day (cycles, chain %, asleep) so a "no trade" day is not read as a rule day (section 2.1).
7. A status per change: kept, reversed, or open, with the evidence line, so the same dial is not moved again without reading it (R2, R4, R10).

## 6. Not verified, and limits

- The 20 and 21 Oct boot lines are not in `logs/tbot.err.log`. FRIDAY-MODE's effective time before 22 Oct is unknown. [M]
- The author of the 3 Nov hand edits (C08) and the words behind the tier gate (C11) were not found in the sources I read.
- What-if grades use carried copies (provisional, section 0). I did not re-grade.
- The 17 Nov chain figure is 2% by the log lines and 6% by the 18 Nov review (22 of 390). The two methods differ. Both say "dead".
- 20 Nov is partial. Its 4 wins in 4 lots came on a day TSLA fell from about 369 to 351. It is not evidence for the same-day rule (n<30, one regime).
- Exit classes come from `exit:` log lines, not a table. Lot counts match `trade_postmortem` (25).
- "Selection bias" in C21a is an inference: lots that hit +15% the same day were sold early; lots that did not became the overnight group. I did not test it. [I]
- I did not read the LLM council boards, the daily-review board or the Strategy Lab books.
- Credence on "the one-a-day cap was never in force" (R2): O, about 85%. The 20 and 21 Oct boots are the gap.
- No code, setting or file outside this scratchpad was written.
