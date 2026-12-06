# Gap audit C: the `long_term` strategy (read-only)

Written Thu 19 Nov 2026, 16:03 ET, at HEAD `0514e49d`. Agent C. Nothing in the repository, the settings or the running bot was changed.
The ledger was opened with `mode=ro` and `PRAGMA query_only=ON`. The local API was read with GET only. No venue was called.
Labels: **Measured** (a query or a log line shows it), **Inferred** (my reading of measured facts), **Opinion** (my judgement, with a credence).
Under 30 independent observations a result is "insufficient" (CLAUDE.md section 5). Most results here are below 30. They are facts about 21 trades, not findings.

---

## 0. Result in one box

| Item | Value |
|---|---|
| Real `long_term` round trips since the first fill (4 Nov 2026) | **21** (42 fills, 8 entry days). `/api/long_term` says `n_closed_trades` 21. |
| Net P&L after fees | **+$970.20** (13 wins, 8 losses). Gross +$973.00, fees $2.80. |
| Where it came from | 3 call lots bought on 12 Nov = +$884.60 (91%). The other 18 lots = +$85.60. |
| Since 13 Nov | 9 lots, **-$638.17** (16 Nov puts -$540.26, 19 Nov -$97.91). |
| Per entry day (n=8 days) | mean +$121, sd $464, t = 0.74. Per trade: mean +$46.20, sd $211, t = 1.0. Insufficient. |
| Days needed to tell | About 93 trades at the observed mean and sd (t = 2.1). Opinion: 50 to 90 sessions. |

**Top 5 gaps** (detail in section 4):

1. The record is not evidence of edge. 91% of the net is one day. About $780 of the $2,154 made by target sales came from selling later than the first fresh +15% touch (Inferred), because the exit stage had no fresh quote.
2. The exit stage was blind on most cycles for 6 of 21 lots (lots 9 to 14, entered 10, 12 and 16 Nov): a fresh bid on only 6% to 21% of cycles. On 19 Nov it was 92%. The in-cycle held read was still skipped on 25 of 30 needed cycles, because the 30-second Webull breaker was open.
3. The payoff geometry is near break-even before luck. Target +15%, stop -20%, about $30 of spread per round trip (25% of a $120 target). Break-even win rate is about 61%. Measured win rate on decisive exits is 56% (9 of 16).
4. Late entries (from about 11:30 ET) and 29-DTE contracts look worse under the same-day rule. Late entries: n=9, -$248. 29-DTE lots: 0 rule-target exits in 5. Both samples are tiny, from one rally.
5. The learners grade `long_term` with a 1-hour what-if mark, not with the strategy's own exits (sign agrees on 15 of 21 lots, rank correlation 0.38). Cash, not the $2,000 envelope, limits how many lots can be open.

**Top 5 enhancements** (detail in section 4):

1. Measure the "fresh-quote share while held" every day, and tag a sale that followed a blind stretch (record only, no word needed).
2. Add a second what-if grade that replays the strategy's own target, stop and same-day flatten on the recorded book (shadow only).
3. Let the held read pass the 30-second timeout breaker, never the 429 breaker (paper exit path: needs his word).
4. Record entry minute, extension from the open, DTE bucket and spread fraction per entry, so late-entry and DTE arms can be judged by session (record only).
5. Show the bid-based gain and the distance to the +15% target on the positions panel (read-only display).

---

## 1. Sources and method

| What | Where | Note |
|---|---|---|
| Fills | view `long_term_fills` (42 rows) joined to `option_contract` | Paired entry to exit by contract, oldest first. 21 pairs. |
| Exit reason, detail, printed bid | `order_events.payload_json` `$.meta` of each order | `reason` is `long_term_target`, `long_term_stop`, `long_term_session_end` or `operator_manual`. |
| Entry delta, DTE | `long_term_prediction` (allowed row of the entry cycle) and `long_term_decision_features` | Features exist only from 10 Nov. |
| Price path while held | `position_price_snapshot` (one row a cycle, `quote_age_s`) and `~/.trading-bot/held_watch/*.jsonl` (5-second ticks) | Fresh means age at most 30 s, the exits' own bound (`ExitRules.trail_max_quote_age_s`, `risk/exits.py:597`). |
| Path after exit | `post_exit_price_trace` (120 minutes) | Exists for the 15 lots closed from 10 Nov. |
| TSLA moves | `~/.trading-bot/bars/webull-2026-*.jsonl` (1-minute bars) | Spot at entry and exit = close of the last closed minute bar. |
| Whole-day book for 19 Nov | `~/.trading-bot/parquet/option_book/date=2026-11-19` (338 snapshots) | Older days are sparse. Rule replays use 19 Nov only. |
| Shadows | `long_term_giveback_shadow` (14 rows), `long_term_trend_shadow` (12 rows), `exit_shadow` (109 rows on these lots) | |
| Refusals | `long_term_prediction.refusing_rule` and `rejection` | |
| Logs | `logs/tbot.err.log` | Line numbers below. |
| Settings read | `~/.trading-bot/config_cache.json` | `long_term_stop_fraction` 0.2, `long_term_take_profit_fraction` 0.15, `long_term_max_fires_per_day` 10, `long_term_target_dte` 28, `long_term_same_day_only` True, `paper_loss_halts_enabled` False, `paper_friction_budget_enabled` False, `held_read_mode` act, `held_watch_mode` publish, `max_concurrent_positions` 5, `max_total_exposure_fraction` 0.95. |

Notes on the task text.
- `long_term_exit_snapshot` is not a table. It is an in-memory accessor on `Engine` (`engine.py:1597`). `position_price_snapshot` is the stored record. I used that.
- 19 Nov exits confirmed from the ledger and from the log (section 2, "19 Nov check").
- The strategy shipped 27 Oct. It placed no order until 4 Nov. Capital refused every candidate on 28 Oct, 29 Oct, 2 Nov and 3 Nov (`R2;R15;R14`, 12 + 17 + 252 + 88 candidate rows, 0 allowed). Example: 4 Nov `R2`: "would hold $740 ... over 40% of equity ($547)". The 4 Nov deposit of $479.75 ended that.

---

## 2. Every real trade

Time is Eastern. "ON" = held overnight. DTE = calendar days from the entry date to expiry. Delta is the entry-cycle delta. Net is after fees ($0.13 a round trip).
TSLA move is the signed move in the trade's direction (a put gains when TSLA falls), from the last closed 1-minute bar before the entry fill to the one before the exit fill.

| # | Entry (ET) | Exit (ET) | Contract | DTE | Delta | Paid | Sold | Exit reason | Net $ | Hold min | ON | TSLA in -> out (signed move in trade direction) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 11-04 11:59 | 11-04 12:42 | C 400 11-20 | 16 | +0.37 | 8.70 | 10.30 | target | +159.86 | 43 |  | 385.10 -> 389.44 (+1.13%) |
| 2 | 11-04 12:50 | 11-04 15:38 | C 405 11-20 | 16 | +0.37 | 8.65 | 6.80 | stop | -185.13 | 168 |  | 389.90 -> 384.76 (-1.32%) |
| 3 | 11-05 09:32 | 11-05 09:35 | P 357.5 11-20 | 15 | -0.35 | 9.25 | 10.50 | target | +124.86 | 3 |  | 368.96 -> 365.20 (+1.02%) |
| 4 | 11-05 09:39 | 11-05 09:44 | P 350 11-20 | 15 | -0.36 | 9.60 | 11.60 | target | +199.86 | 5 |  | 361.42 -> 354.06 (+2.04%) |
| 5 | 11-06 09:35 | 11-06 09:42 | C 367.5 11-20 | 14 | +0.35 | 8.20 | 9.85 | target | +164.86 | 7 |  | 348.91 -> 354.46 (+1.59%) |
| 6 | 11-06 12:13 | 11-09 09:35 | C 380 11-27 | 21 | +0.35 | 9.20 | 11.45 | target | +224.86 | 4161 | Y | 360.17 -> 367.60 (+2.06%) |
| 7 | 11-09 09:48 | 11-10 09:38 | C 395 11-27 | 18 | +0.35 | 9.00 | 7.05 | stop | -195.13 | 1431 | Y | 376.50 -> 376.13 (-0.10%) |
| 8 | 11-09 09:48 | 11-10 09:38 | C 400 11-27 | 18 | +0.31 | 7.35 | 5.70 | stop | -165.13 | 1430 | Y | 376.50 -> 376.13 (-0.10%) |
| 9 | 11-10 10:22 | 11-11 09:30 | C 390 11-27 | 17 | +0.39 | 9.05 | 13.00 | target | +394.86 | 1388 | Y | 377.09 -> 386.58 (+2.52%) |
| 10 | 11-12 10:44 | 11-12 15:41 | C 405 11-27 | 15 | +0.35 | 7.30 | 10.65 | target | +334.86 | 297 |  | 390.47 -> 397.99 (+1.93%) |
| 11 | 11-12 12:44 | 11-12 15:41 | C 415 11-27 | 15 | +0.27 | 5.00 | 7.25 | target | +224.87 | 177 |  | 392.51 -> 397.99 (+1.40%) |
| 12 | 11-12 11:04 | 11-12 15:59 | C 410 11-27 | 15 | +0.30 | 5.65 | 8.90 | target | +324.87 | 295 |  | 390.43 -> 397.78 (+1.88%) |
| 13 | 11-16 13:57 | 11-18 09:31 | P 360 12-04 | 18 | -0.31 | 9.90 | 7.00 | stop | -290.13 | 2614 | Y | 378.80 -> 387.95 (-2.42%) |
| 14 | 11-16 14:58 | 11-18 09:31 | P 350 12-04 | 18 | -0.25 | 7.55 | 5.05 | stop | -250.13 | 2552 | Y | 377.59 -> 387.95 (-2.74%) |
| 15 | 11-19 09:33 | 11-19 09:54 | C 410 12-04 | 15 | +0.33 | 7.85 | 5.95 | stop | -190.13 | 21 |  | 391.44 -> 386.42 (-1.28%) |
| 16 | 11-19 09:56 | 11-19 10:30 | P 355 12-18 | 29 | -0.25 | 9.15 | 10.15 | operator_manual | +99.86 | 34 |  | 386.12 -> 381.15 (+1.29%) |
| 17 | 11-19 10:46 | 11-19 11:00 | P 350 12-18 | 29 | -0.26 | 9.45 | 9.25 | operator_manual | -20.13 | 14 |  | 380.62 -> 381.18 (-0.15%) |
| 18 | 11-19 11:23 | 11-19 12:02 | P 360 12-04 | 15 | -0.28 | 7.60 | 9.05 | operator_manual | +144.87 | 39 |  | 380.60 -> 374.97 (+1.48%) |
| 19 | 11-19 12:18 | 11-19 12:26 | P 340 12-18 | 29 | -0.24 | 9.30 | 7.35 | stop | -195.13 | 8 |  | 374.38 -> 380.85 (-1.73%) |
| 20 | 11-19 13:02 | 11-19 15:41 | P 335 12-18 | 29 | -0.19 | 7.10 | 7.50 | session_end | +39.87 | 158 |  | 378.20 -> 375.26 (+0.78%) |
| 21 | 11-19 14:40 | 11-19 15:41 | P 300 12-18 | 29 | -0.08 | 2.68 | 2.91 | session_end | +22.88 | 61 |  | 377.03 -> 375.26 (+0.47%) |

Totals: 21 trades, 13 wins, **+$970.20**. 11 calls (+$1,093.52, 7 wins). 10 puts (-$123.32, 6 wins).

### 19 Nov check (the seven exits)

| Time ET | Lot | Reason | Ledger | Log line (`logs/tbot.err.log`) |
|---|---|---|---|---|
| 09:54:13 | C 410 12-04 | long_term_stop, bid $5.95 = -24.2% | fill 169, -$190.13 | 1762613 |
| 10:30:25 | P 355 12-18 | operator_manual (Sell button, request 10:29:43) | fill 171, +$99.86 | 1764519 |
| 11:00:29 | P 350 12-18 | operator_manual (request 10:59:38) | fill 173, -$20.13 | 1766051 |
| 12:02:36 | P 360 12-04 | operator_manual (request 12:01:37; book "history quoted 119s ago") | fill 175, +$144.87 | 1769116 |
| 12:26:39 | P 340 12-18 | long_term_stop, bid $7.35 = -21.0% | fill 177, -$195.13 | 1770308 |
| 15:41:09 | P 335 12-18 | long_term_session_end, "19 minute(s) to the close" | fill 180, +$39.87 | 1780515 |
| 15:41:17 | P 300 12-18 | long_term_session_end | fill 181, +$22.88 | 1780518 |

The seven lots net **-$97.91**. All seven were bought and sold on 19 Nov. Confirmed.

### Net by entry day

| Entry day | n | Wins | Net $ |
|---|---|---|---|
| 4 Nov | 2 | 1 | -25.27 |
| 5 Nov | 2 | 2 | +324.72 |
| 6 Nov | 2 | 2 | +389.72 |
| 9 Nov | 2 | 0 | -360.26 |
| 10 Nov | 1 | 1 | +394.86 |
| 12 Nov | 3 | 3 | +884.60 |
| 16 Nov | 2 | 0 | -540.26 |
| 19 Nov | 7 | 4 | -97.91 |

Leave one day out: without 12 Nov the net is +$85.60. Without 12 Nov and 10 Nov it is -$309.26. Without 16 Nov it is +$1,510.46.

### Price paths, shadows and what happened after the sale

Peak and lowest bid use fresh bids only (age at most 30 s), from the one-minute snapshots plus the 5-second watch ticks. "First fresh +15%" is the first fresh bid at or above 1.15 times the price paid. "Post-exit" is the bid during the 120 minutes after the sale, against the sale price (n/a = no trace before 10 Nov). Shadow rows exist from 10 Nov (give-back) and 12 Nov (trend).

| # | Contract | Exit | Peak bid gain (fresh, time) | Lowest bid gain | First fresh +15% | First fresh -20% | Sold at | Post-exit 2h: max / end bid vs sold | Give-back shadow fired (bid, raw $) | Trend shadow TR-DON(10) fired (mark, raw $) |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | C 400 11-20 | target 12:42 | +17.8% (12:42) | -4.0% | 12:42 @ 10.25 | - | 10.30 | n/a | no row | no row |
| 2 | C 405 11-20 | stop 15:38 | +6.4% (14:12) | -22.0% | - | 15:37 @ 6.90 | 6.80 | n/a | no row | no row |
| 3 | P 357.5 11-20 | target 09:35 | +15.7% (09:34) | -1.1% | 09:34 @ 10.70 | - | 10.50 | n/a | no row | no row |
| 4 | P 350 11-20 | target 09:44 | +35.9% (09:43) | -1.6% | 09:40 @ 11.20 | - | 11.60 | n/a | no row | no row |
| 5 | C 367.5 11-20 | target 09:42 | +25.0% (09:41) | -4.3% | 09:40 @ 9.60 | - | 9.85 | n/a | no row | no row |
| 6 | C 380 11-27 | target 09:35 | +28.8% (09:33) | -13.6% | 09:33 @ 10.70 | - | 11.45 | n/a | no row | no row |
| 7 | C 395 11-27 | stop 09:38 | +5.6% (09:57) | -38.3% | - | 09:30 @ 5.65 | 7.05 | 7.35 (+4%) / 6.65 (-6%) | no row | no row |
| 8 | C 400 11-27 | stop 09:38 | +6.1% (09:57) | -40.8% | - | 09:30 @ 4.45 | 5.70 | 5.85 (+3%) / 5.25 (-8%) | none | no row |
| 9 | C 390 11-27 | target 09:30 | +37.0% (09:30) | -13.3% | 09:30 @ 12.40 | - | 13.00 | 16.35 (+26%) / 15.15 (+17%) | 14:56, 9.30, +25 | no row |
| 10 | C 405 11-27 | target 15:41 | +69.2% (15:27) | -11.6% | 15:08 @ 8.50 | - | 10.65 | 11.05 (+4%) / 10.95 (+3%) | none | none |
| 11 | C 415 11-27 | target 15:41 | +68.0% (15:27) | -16.0% | 15:09 @ 5.75 | - | 7.25 | 7.40 (+2%) / 7.30 (+1%) | none | 12:56, 4.75, -25 |
| 12 | C 410 11-27 | target 15:59 | +81.4% (15:27) | -4.4% | 15:08 @ 6.60 | - | 8.90 | 8.95 (+1%) / 8.95 (+1%) | 11:17, 5.80, +15 | 11:33, 6.15, +50 |
| 13 | P 360 12-04 | stop 09:31 | +12.1% (10:55) | -33.3% | - | 09:30 @ 6.95 | 7.00 | 9.35 (+34%) / 8.40 (+20%) | 14:57, 9.95, +5 | 14:18, 9.80, -10 |
| 14 | P 350 12-04 | stop 09:31 | +8.6% (10:55) | -37.7% | - | 09:30 @ 6.00 | 5.05 | 6.65 (+32%) / 6.05 (+20%) | none | 15:10, 7.35, -20 |
| 15 | C 410 12-04 | stop 09:54 | +7.6% (09:35) | -24.2% | - | 09:53 @ 6.25 | 5.95 | 6.25 (+5%) / 3.80 (-36%) | 09:37, 8.00, +15 | 09:47, 6.65, -120 |
| 16 | P 355 12-18 | operator_manual 10:30 | +10.9% (10:30) | -6.0% | - | - | 10.15 | 13.20 (+30%) / 11.00 (+8%) | none | none |
| 17 | P 350 12-18 | operator_manual 11:00 | +3.7% (10:55) | -4.8% | - | - | 9.25 | 11.70 (+26%) / 10.05 (+9%) | none | none |
| 18 | P 360 12-04 | operator_manual 12:02 | +13.8% (11:53) | -17.1% | - | - | 9.05 | 10.85 (+20%) / 8.70 (-4%) | 11:54, 8.35, +75 | 11:37, 6.65, -95 |
| 19 | P 340 12-18 | stop 12:26 | -3.2% (12:19) | -21.0% | - | 12:26 @ 7.35 | 7.35 | 8.40 (+14%) / 7.95 (+8%) | none | none |
| 20 | P 335 12-18 | session_end 15:41 | +7.7% (15:21) | -10.6% | - | - | 7.50 | 7.80 (+4%) / 7.80 (+4%) | 13:20, 7.15, +5 | 13:21, 7.05, -5 |
| 21 | P 300 12-18 | session_end 15:41 | +11.9% (15:31) | -5.6% | - | - | 2.91 | 2.94 (+1%) / 2.92 (+0%) | 15:07, 2.82, +14 | 15:17, 2.84, +16 |

---

## 3. Measurements

### M1. P&L by exit reason (Measured, n = 21)

| Exit reason | n | Wins | Net $ | Mean $ |
|---|---|---|---|---|
| Target | 9 | 9 | +2,153.76 | +239.31 |
| Stop | 7 | 0 | -1,470.91 | -210.13 |
| Operator Sell button | 3 | 2 | +224.60 | +74.87 |
| Same-day sale (flatten) | 2 | 2 | +62.75 | +31.38 |
| All | 21 | 13 | +970.20 | +46.20 |

Decisive exits (target or stop): 9 target, 7 stop. Win rate 56%.
Break-even win rate, using the mean target $239 and mean stop $210: 47%. That uses the late, lucky target sales.
Using a prompt target (+15% of a mean $7.99 premium, about $120 net) and the mean loss on the five stops that were not large gap-open losses (-$186: lots 2, 7, 8, 15, 19): break-even is 186 / (186 + 120) = **61%** (Inferred).

### M2. Side against TSLA direction (Measured, n = 21)

| Cut | n | Wins | Net $ |
|---|---|---|---|
| Calls | 11 | 7 | +1,093.52 |
| Puts | 10 | 6 | -123.32 |

- Direction right at 15:40 ET on the entry day (TSLA signed move from entry to 15:40): **17 of 21** (mean signed move +1.16%).
- Of the 8 losing lots, **5 were right at 15:40 on the entry day**: both 9 Nov calls (+1.26%), both 16 Nov puts (+0.47%, +0.16%), and the 19 Nov P 350 (+1.41%). The four overnight ones lost at the next open. The 19 Nov P 350 was sold by hand.
- The 3 losing lots that were wrong at 15:40: 4 Nov C 405, 19 Nov C 410 (-4.13%), 19 Nov P 340 (-0.24%).
- All 13 wins were right over their hold. That is by construction (a stop sells an adverse move).
- Calls made money in a rally (4 to 12 Nov). The ledger (LL4) already says the result "is not separable from the rally".

### M3. Entry time of day (Measured, n = 21; Inferred where noted)

| Entry window (ET) | n | Wins | Net $ | Mean $ |
|---|---|---|---|---|
| 09:30 to 10:00 | 7 | 4 | +39.05 | +5.58 |
| 10:00 to 12:00 | 6 | 5 | +1,339.19 | +223.20 |
| 12:00 to 16:00 | 8 | 4 | -408.04 | -51.00 |
| Up to 11:30 | 12 | 8 | +1,218.38 | +101.53 |
| After 11:30 | 9 | 5 | -248.18 | -27.58 |

- Entry minutes after the open: 2, 3, 5, 9, 18, 18, 26, 52, 74, 76, 94, 113, 149, 163, 168, 194, 200, 212, 267, 310, 328.
- The 10:00 to 12:00 window holds two of the three 12 Nov winners (+$659.73). Without them it is +$679.46 on 4 lots. The third 12 Nov winner (12:44, +$224.87) is in the after-noon row. Without it that row is -$632.91 on 7 lots.
- The broader what-if record agrees in sign. One 1-hour what-if per day and hour (all candidates, `long_term_prediction`, `resolved=1`): hour 09 n=8, mean +$131 (5 wins); hours 10 to 15 n=5 to 9 each, means -$11 to -$32. Before 12:00 n=26, mean +$24 (10 wins). From 12:00 n=23, mean -$20 (4 wins). The 12 sessions behind it are not independent days. Insufficient.
- The TSLA tape agrees weakly. Rule rebuilt from the `read_direction` docstring (move from the 09:30 bar open of at least 0.15% on a closed bar; `compute/long_term.py:283`), 38 sessions with bars (28 Sep to 19 Nov). Signed TSLA move from the slot to 15:40, one sample per session:

| Slot | n | Hit | Mean signed move |
|---|---|---|---|
| 09:45 | 35 | 69% | +0.49% |
| 10:30 | 36 | 61% | +0.12% |
| 11:30 | 37 | 59% | +0.09% |
| 12:30 | 35 | 51% | +0.03% |
| 13:30 | 35 | 57% | -0.00% |
| 14:30 | 36 | 56% | +0.11% |

  The cost hurdle for `long_term` is 17.6 to 23.7 bp (ledger LL5). The after-noon drift (0 to 11 bp) is below it. The 09:45 drift (49 bp) is above it. The first signal fired before 09:40 in 38 of 38 sessions. First-signal results (one per session): right after 30 minutes in 25 of 38 (66%), after 60 minutes in 23 of 38 (61%), at 15:40 in 22 of 38 (58%); mean signed move +0.40%, +0.48%, +0.52%. In 9 of 38 sessions the sign of the move from the open at 12:00 differs from the first signal. Standard error of the difference between 09:45 and 12:30 is about 0.25 points, so it is about 1.9 sigma. One rally. The 8-year tape says direction filters on the tape are dead (`dead-families.json` `direction_filters_on_tape`). This does not overturn that.

### M4. Overnight against same day (Measured)

| Cut | n | Wins | Net $ |
|---|---|---|---|
| Held overnight (before 19 Nov) | 6 | 2 | -280.80 |
| Same day | 15 | 11 | +1,251.00 |
| Same day without 12 Nov | 12 | 8 | +366.40 |

Replay of the six overnight lots under the same-day rule (sold at the first fresh bid at or after 15:40 on the entry day, bid minus $0.13): **+$4.40 against -$280.80**. It would have avoided four stops (-$900.52 became +$39.60) and given up two winners (+$619.72 became -$35.20). Inferred. n=6, 4 days. This matches the plan's own re-pricing (`docs/PLAN-2026-11-18-EVENING-BUILD.md`).

### M5. Stop overshoot (Measured, n = 7 stops)

The stop level is -20% of the price paid. The sale bid is the fresh printed bid the rule read.

| Lot | Level | Bid read | Past the level | Why |
|---|---|---|---|---|
| C 405 11-20 (4 Nov) | 6.92 | 6.75 | 2.0 pts | One-minute cadence: 7.00 at 15:37, 6.75 at 15:38. |
| C 395 11-27 (10 Nov open) | 7.20 | 7.00 | 2.2 pts | First fresh bid after a stale book (15 to 22 minutes old). |
| C 400 11-27 (10 Nov open) | 5.88 | 5.70 | 2.4 pts | Same. |
| P 360 12-04 (18 Nov open) | 7.92 | 6.75 | **11.8 pts** | Overnight gap, first fresh bid at 09:31. |
| P 350 12-04 (18 Nov open) | 6.04 | 4.80 | **16.4 pts** | Same. |
| C 410 12-04 (19 Nov) | 6.28 | 5.95 | 4.2 pts | Cadence: bid 6.40 at 09:53:03 (-18.5%), 5.95 at 09:54:03. The 5-second watch saw 6.25 at 09:53:30. |
| P 340 12-18 (19 Nov) | 7.44 | 7.35 | 1.0 pts | Cadence: 7.85 at 12:25, 7.35 at 12:26. |

- Mean overshoot 5.7 points. Without the two gap lots, 2.4 points (about $21 a lot).
- Mean stop loss $210. A clean -20% stop on a $850 lot would be -$170.
- Would acting on the first fresh 5-second watch tick help? Inferred from the ticks, against the actual sale price. Clean cases: C 405 +$10, C 410 (19 Nov) +$30, P 340 no tick: **+$40 over 3 stops (about $13 each)**. Open-gap lots: the first fresh tick at 09:30:xx read 5.65 and 4.45 on 10 Nov (the sales at the next print were 7.05 and 5.70: acting on the tick would have lost $140 and $125) and 6.95 and 6.00 on 18 Nov (acting on the tick: -$5 and +$95). Net over the seven: **-$135**. The opening seconds are not a safe print. HELD-WATCH-ACT's known limit (a single wrong print) is real. Keep `held_watch_mode` at `publish`.

### M6. Target sales came late (Measured, Inferred for the dollars)

Target sale bid against +15%: 17.8, 15.7, 32.3, 25.0, 28.8, 37.0, 51.4, 48.0, 58.4 percent (mean +34.9%, 9 sales).

| Lot | First fresh +15% | Sold | Delay | Bid then / fill at sale | Sale fill minus first-touch bid, $ |
|---|---|---|---|---|---|
| C 400 11-20 | 12:42 | 12:42 | 0 | 10.25 / 10.30 | +5 |
| P 357.5 | 09:34:55 | 09:35 | 0 | 10.70 / 10.50 | -20 |
| P 350 | 09:40:57 | 09:44 | 3 min | 11.20 / 11.60 | +40 |
| C 367.5 | 09:40:35 | 09:42 | 2 min | 9.60 / 9.85 | +25 |
| C 380 11-27 | 09:33:05 (9 Nov) | 09:35 | 2 min | 10.70 / 11.45 | +75 |
| C 390 11-27 | 09:30 (11 Nov open) | 09:30 | 0 | 12.40 / 13.00 | +60 |
| C 405 11-27 | 15:08:50 | 15:41 | **32 min** | 8.50 / 10.65 | **+215** |
| C 415 11-27 | 15:09:21 | 15:41 | **32 min** | 5.75 / 7.25 | **+150** |
| C 410 11-27 | 15:08:50 | 15:59 | **50 min** | 6.60 / 8.90 | **+230** |

- Selling at the first fresh +15% tick would have earned **$780 less** over the nine lots (+$595 on the three 12 Nov lots). On 12 Nov the exit stage held no fresh quote between 15:08 and 15:41. Only 16% to 21% of its cycles had one (M7). HELD-WATCH-ACT (17/18 Nov) was built for this.
- The three 12 Nov lots would have made about +$290 (not +$885) with prompt sales (bid at first touch minus $0.13; before concession).
- "Touched +15% and came back": **0 of 21**. Every lot that touched +15% on fresh data was sold at or above +15%.
- Near misses without a target sale (peak +10% to +15%): 4 lots. P 360 12-04 peaked +13.8% (19 Nov, two times at bid 8.65, target bid 8.74), P 355 +10.9% (sold by hand), P 300 +11.9%, P 360 12-04 (16 Nov) +12.1%.

### M7. Was the exit stage blind? (Measured, n = 21 lots)

Share of in-session cycles with a fresh (age at most 30 s) bid while the lot was held, from `position_price_snapshot`:

| Lot(s) | Fresh share |
|---|---|
| 4 Nov C 400 / C 405 | 26% / 74% |
| 5 Nov puts | 67% / 80% (3 to 5 cycles) |
| 6 Nov C 367.5 / C 380 | 43% / 73% |
| 9 Nov C 395 / C 400 | 56% / 56% |
| 10 Nov C 390 | **7%** |
| 12 Nov C 405 / C 415 / C 410 | **17% / 21% / 16%** |
| 16 Nov P 360 / P 350 | **7% / 6%** |
| 19 Nov, seven lots | 100%, 79%, 64%, 79%, 88%, 97%, 98% (all lots 92%) |

19 Nov, held read (`logs/tbot.err.log`, lines with "held read (act)"): 30 cycles had a held lot with no fresh chain quote. The read was **sent and usable in 5 (17%)**. It was skipped in **25 (83%)** with "skipped: api.webull.com: breaker open (5s to 29s)". The same day shows 1,336 "snapshot failed" warnings and 55 "breaker closed" lines. 26 cycles logged "cycle error: HELD READ: ... gave nothing to sell on". Examples: lines 1763322, 1763414, 1763735. No 19 Nov exit was late on a measured basis: the first fresh bid beyond a level was the bid the rule sold (C 410, P 340). That is one day, 7 lots.

### M8. Manual sales against the rules (Measured, Inferred for the replay; n = 3)

Replay of the strategy's own rules (target +15%, stop -20%, flatten 15:40) on the recorded 19 Nov book (fresh bids, minus $0.13). The replay reproduces the real result on the four lots the rules sold: C 410 -$190.1 against -$190.13, P 340 -$195.1 against -$195.13, P 335 +$54.9 against +$39.87, P 300 +$25.9 against +$22.88.

| Lot | Operator sale | Rules would have | Difference |
|---|---|---|---|
| P 355 12-18 | 10:30, +$99.86 | target 10:57 at 10.70, +$154.9 | +$55 |
| P 350 12-18 | 11:00, -$20.13 | target 12:13 at 11.65, +$219.9 | +$240 |
| P 360 12-04 | 12:02, +$144.87 | target 12:04 at 9.90, +$229.9 | +$85 |
| Sum | +$224.60 | +$604.7 | +$380 |

All three sales were before the target level. All three lots reached it later. This is hindsight, one day (a down day), n=3. His 11:57 ET words (as quoted in the N15 brief: "It reached almost something like 14.5 or something ... I want to avoid these kinds of things") are the likely reason. The P 360 lot peaked at +13.8% on the bid (+17.4% on the mark). The screen shows the mark. The rule tests the bid (section 4, C13).

### M9. Give-back and trend shadows on these lots (Measured, n = 14 and 12)

Give-back shadow (PROFIT-TURN dials: $5 gate, 25% of the peak gain):
- Rows for 14 of 21 lots. Fired on 7. Raw gain at the fire: +25, +15, +5, +15, +75, +5, +14 dollars.
- On those 7 lots the real net was **+$447.09**. The shadow would have made +$154.00. Difference **-$293.09**.
- It would have saved two losing lots (P 360 16 Nov -$290.13 became +$5, C 410 19 Nov -$190.13 became +$15): +$500.26.
- It would have cut five winners: C 390 (-$369.86), C 410 11-27 (-$309.87), P 360 19 Nov (-$69.87), P 335 (-$34.87), P 300 (-$8.88): -$793.35.
- This matches the N15 brief (`docs/audit/research/long-term-giveback-act-2026-11-19.md` section 1.3): $25 against $415 on 12 closed lots. Both are in-sample. n=7 lots, 5 days.
- One more check: the P 360 lot of 19 Nov. The rule would have sold at 8.35 (+$75) at 11:54. The lot was back to 8.65 at 12:00 and the operator got $9.05. The rule would have sold $70 under the hand sale and $155 under the target replay.

Trend shadow (TR-DON(10), both sides):
- Rows for 12 of 21 lots. Fired on 8. In profit at the fire: 2 (+$50, +$16). At a loss: 6 (-$25, -$10, -$20, -$120, -$95, -$5).
- Raw shadow total -$209. Real net on the same 8 lots: +$26.97. The rung would have lowered the result by about $236.
- 6 of 8 fires were losses at the fire. 4 of those 6 were later marked "recovered" by the shadow itself. 2 were still adverse at the last check. This is the same sign as the old finding F10 (0 wins in 6 loss-side trend stops, `DESIGN-exits-v2.md`). n=8. Insufficient.

### M10. Refusals: R20, R21, buying power, R6, R7, R9 (Measured)

| Rule | Rows refused (`long_term_prediction`, 4 Nov to 19 Nov) | Note |
|---|---|---|
| R20 (fires a day, cap 10) | **0** | The most entries in a day was 7 (19 Nov). |
| R21 ($2,000 envelope) | 194 | **All 194 also carry R14 and R15.** R21 never decided alone. |
| R14 / R15 (cash, 95% of float equity) | 19 Nov: 211 each; 9 Nov: 166 / 168; 12 Nov: 21; 16 Nov: 5 / 6 | Example 19 Nov 20:28: "cost $1,000 exceeds buying power $321"; "would deploy $2,056, over 95% of $1,376". |
| R6 (cost gate) | 18 Nov: 137; 19 Nov: 208 | "target $100 below 4x friction ($100)": it works as a spread screen. Inferred: a contract under about $6.70 with a $0.25 spread fails. |
| R7 (friction budget, $50) | 6, 9, 10, 11, 12, 16, 18 Nov: 17, 169, 4, 34, 13, 7, 281 | Off for `long_term` since the 18/19 Nov restart. |
| R9 (quote age 300 s) | 4 Nov: 15; 9 Nov: 74; 12 Nov: 7; 18 Nov: 133; 19 Nov: 76 | Warm-band quotes. Item 9b changed this on 19 Nov. |

- Sessions with no entry since 4 Nov: 11 Nov (R7), 13 Nov (R6), 17 Nov (two lots held, capacity), 18 Nov (R7 on 281 of 281).
- The float is not $2,000. R15 reads "95% of $1,237" to "$1,525" on 19 Nov. `Portfolio.float_equity` is equity minus a swept reserve (`risk/portfolio.py:785-815`). Profit above the float is swept. A loss reduces the float. So cash allows one lot of $700 to $1,000, and a second only if it is cheap. 19 Nov entries were mostly one lot at a time (the last two overlapped: $710 + $268).
- With R7 and the loss halts off, the float shrinking with losses (R14, R15, R2) is the only automatic brake left on paper. Worst day by exit date: 18 Nov -$540.26 (about 36% of a $1,480 float; Inferred, the float figure is capital $1,000 plus the $479.75 deposit).
- What-if grade of the refused candidates (1-hour mark, one per hour, so non-overlapping; n below 30 everywhere): allowed 15 windows, mean +$49, 5 wins; capacity only 16 windows, mean +$38 (driven by 5 Nov +$890), 5 wins; R7 only 13 windows, mean -$30, 3 wins; R6 only 6 windows, mean -$57; R9 only 2 windows. Insufficient. The sign agrees with keeping R6 and R9.

### M11. Contract choice (Measured, n small)

| Cut | n | Wins | Net $ |
|---|---|---|---|
| DTE 14 to 21 | 16 | 10 | +1,022.85 |
| DTE 29 (all 19 Nov, after item 9b) | 5 | 3 | -52.65 |
| Paid under $6 | 3 | 3 | +572.62 |
| Paid $6 to $9 | 9 | 5 | +53.80 |
| Paid $9 and over | 9 | 5 | +343.78 |
| Entry extension from the open at least 2% (in the trade direction) | 12 | 5 | -668.57 |
| Entry extension under 2% | 9 | 8 | +1,638.77 |

- Before 19 Nov every pick was 14 to 21 DTE. R9 refused the warm 22 to 58 DTE quotes. On 19 Nov the picker reached its target of 28 DTE (item 9b). Picks became 29 DTE (Dec 18) from 09:56, except one 15-DTE re-buy at 11:23. The 09:33 call was 15 DTE.
- 1-hour return of the what-if candidate, one sample per day and hour: DTE up to 21: n=42, sd **21.3%** of premium; DTE 22 to 35: n=23, sd **12.3%**; mean return +0.5% and -2.5%. The 29-DTE contract moves 0.58 times as much per TSLA move. A fixed +15% / -20% barrier sits 1.7 times farther away in TSLA terms (Inferred from sd ratio; also mean |delta| 0.27 against 0.32).
- Rule target exits: 14 to 21 DTE, 9 of 16 lots. 29 DTE, **0 of 5**. Two ended at the flatten (+7.7%, +9.7%), two by hand, one by the stop. The replay on 19 Nov says two of the five (P 355 and P 350) would have hit the target later (M8). One day. Confounded by the day's trend.
- Extension split: of the 12 entries with at least 2% extension, 7 are same-day. Same-day only: extension at least 2% n=7, +$7.09; under 2% n=8, +$1,243.91. The tape check (M3) shows no harm from extension at 12:30 (n=15 sessions, +0.31%, 73% hit). Unresolved.
- P 300 12-18 (14:40, 19 Nov): delta -0.08, $268, bought when buying power was $321 and TSLA was already -3.2% from the open. The shared delta floor is 0.08 (`single_leg_delta_min`). Result +$22.88. n=1.
- Entry quote age (n=9 entries with a recorded age): 7 of 9 under 13 s; **65 s** (P 355) and **129 s** (P 300). R9 allows 300 s. Exits need 30 s.

### M12. Costs (Measured)

- Spread at the fill (`fill.spread_at_fill`): entry mean **$0.214**, exit mean **$0.386** (n=21 each). Exits pay 1.8 times the spread. Half of each side gives about **$30** a round trip.
- Nominal target on a $7.99 premium = $120. Friction is 25% of it.
- Fees are $0.13 a round trip ($2.80 on 21 trades): 0.3% of the $973 gross, 0.1% of a nominal target. Spread is the cost, not fees.
- Postmortem decomposition (12 `complete` rows, $760 gross): move +$857, volatility +$288, decay -$25, spread **-$285** (-$23.75 a lot), venue fill -$125, unexplained +$50, fees $1.60. Spread is 33% of the favourable move. Volatility helped winners (12 Nov IV rose 4 points).
- Fills against the displayed touch (14 fills with a touch): sells fill $0.104 under the touch bid on average, buys $0.054 under the ask. No sign of paper flattery in this sample. The 19 Nov touch fields are all NULL (section 4, C5). One manual sale filled $0.40 above the recorded bid (12:02).
- Must-fill flatten sales (15:41): P 335 printed bid 7.65, filled 7.50 (-$15). P 300 printed 2.94, filled 2.91 (-$3).
- Postmortem status: 12 `complete`, 6 `partial` (overnight), 3 `unavailable` (no book at the fill).

### M13. The learner yardstick (Measured, n = 21)

`tier_promotion` and `parameter_tuner` grade a `long_term` candidate by the mark one hour later (`long_term_prediction.resolution`, `hold_hours` 1). The strategy sells at +15%, -20% or 15:40.

- Allowed what-if rows matched to the 21 real entries: sign agrees on **15 of 21**. Rank correlation 0.38. Sum of what-if +$1,654 against real +$970.
- Examples: 5 Nov P 357.5 what-if +$1,015 (the lot sold at +15% after 3 minutes for +$125). 12 Nov C 410 what-if $0 against real +$324.87. 16 Nov P 360 what-if +$5 against real -$290.13.
- The stated blocker in CLAUDE.md section 5 for the exit knobs was "the position's own maximum favourable and adverse excursion is not stored". It is stored now: `position_price_snapshot` (one row a cycle since 29 Oct) and the 5-second watch ticks. Exit tuning is still a dead family (section 6).

### M14. What would tell us if there is an edge (Measured, arithmetic)

Observed per-trade mean +$46.20, sd $211.20, n=21. For t = 2.1 at that mean the count is (2.1 x 211.2 / 46.2)^2 = about 93 trades. The ledger (LL26) gives a minimum detectable effect of $88 at n=50 and $51 at n=150 at sd $210. The 21 trades are 8 entry days. Per-day sd is $464.

---

## 4. Gaps and enhancements

Credence = my chance that the enhancement improves expected paper P&L or removes the stated defect (Opinion unless noted). "Word" = needs the operator's word before it changes paper behaviour. Anything that only records, reports or displays needs none, but the market-hours rule still applies (no build 09:30 to 16:00 ET).

### (a) Defects: the code or the record does not do what it says

| ID | Gap | Evidence | n | Credence | Enhancement | Test | Risk | Word |
|---|---|---|---|---|---|---|---|---|
| C1 | The in-cycle held read (HELD-WATCH-ACT) is blocked by the 30-second transient Webull breaker that the scan's own timeouts open. It exists to cover scan failures, so it is silent when needed. | 19 Nov: 30 needed cycles, 5 usable, 25 skipped "breaker open (5s-29s)". Lines 1763322, 1763414, 1763735 and others. 1,336 snapshot failures and 55 breaker-closed lines that day. 26 "HELD READ ... nothing to sell on" cycle errors. Measured. | 30 cycles, 1 day | 75% that the block is as logged (Measured). 25% that lifting it changes P&L: each blind cycle costs at most one minute of overshoot (M5: 2 to 4 points on a clean stop). | Let `held_snapshot` send during the transient (timeout) breaker. Keep it blocked during a 429 breaker (900 s). One request a cycle, 5 s timeout, as now. | Replay the 19 Nov log: count how many of the 25 skipped cycles had a quote that would have crossed a level. Live: share of needed cycles that get a usable read, target at least 60%. | A real outage sends one 5 s request a cycle (about 8% of a 60 s cycle). A 429 still blinds it. | **Yes** (paper exit path) |
| C2 | The exit stage was blind on most cycles for 6 of 21 lots (9 to 14). The realised P&L includes sales that happened late. | M7: fresh share 7% (10 Nov), 17/21/16% (12 Nov), 7/6% (16 Nov to 18 Nov). M6: first fresh +15% to sale 32 to 50 minutes on three lots; the delay added $780. Measured; dollars Inferred. | 9 target sales, 21 lots | 80% that $600 to $800 of the $970 is late-sale luck | **Record only:** (1) a daily "fresh-quote share while held" line in the EOD review; (2) a `blind_exit` flag on each sale that followed a stretch with no fresh bid and a later higher or lower bid than the first touch. Learners and reports can then drop or label those lots. | EOD review shows 19 Nov 92% and lots 9 to 14 under 25%; flag is true for the three 12 Nov lots. | None for trading. | No |
| C3 | Entries accept an option quote up to 300 s old (R9). Exits need 30 s. | `long_term_decision_features.quote_age_s` at entry: 65 s (P 355, 09:56) and 129 s (P 300, 14:40) of 9 with data. | 9 entries | 20% that a 30 s entry bound improves P&L. | Refuse a `long_term` entry when the option quote is older than 30 s. Or record the age on every fill and report it. | Count the entries a 30 s bound would have refused over 30 sessions (about 2 in 9 now) and grade them with the what-if table. | Fewer entries in a degraded-feed hour. | **Yes** (changes paper entry) |
| C4 | Documents disagree with the live settings. | `docs/long-term.md` section 4 lists `long_term_stop_fraction` 0.25 and `long_term_max_fires_per_day` 2. Live: 0.2 and 10 (`config_cache.json`). The CLAUDE.md LONG-TERM text ("2 weeks to 1 month") has a pointer to the same-day entry. | 2 keys | 95% (Measured) | Update the table. | A test that reads the doc table against `DEFAULTS`. | None | No |
| C5 | Fill touch fields are empty for 19 Nov. Postmortem has no book for 3 of 21 lots. | `fill.touch_price` NULL on 14 of 14 fills of 19 Nov, 0 of 28 before. `trade_postmortem.status` `unavailable` on ids 80, 86, 89. The touch lookup in `storage/trades.py:1743` is "asked once"; I did not check when it runs. | 14 fills; 3 lots | Not verified why | Check that the touch backfill runs after the close. Mark `unavailable` lots in the EOD review. | Re-run the lookup and see 14 rows filled. | None | No |
| C6 | The shadow evidence on exits is thin. Give-back rows exist for 14 of 21 lots and trend rows for 12 of 21. The give-back shadow keeps one slot (the last lot of a cycle overwrites the first), and two rows record a peak that is too low (12 Nov C 405: peak $7.05 under the $7.30 paid, while bids reached $7.40+). | N15 brief facts 2 and section 1.3 (the one-slot finding is the N15 author's; I did not re-read `engine.py:1618`). I confirmed 14 and 12 rows and the C 405 row (peak_bid 7.05). | 14 + 12 rows | 60% | Key the shadow per lot (it is per lot in the table; the slot is the engine field). Build N15's act path from the per-lot local reading, as the brief says. | N15's two-lot test. | None | No |

### (b) Design gaps: it does what it says and still loses, for a stated reason

| ID | Gap | Evidence | n | Credence | Enhancement | Test | Risk | Word |
|---|---|---|---|---|---|---|---|---|
| C7 | **No measurable edge, and the geometry is near break-even before luck.** Target +15%, stop -20%, $30 friction. Break-even win rate about 61%. Measured decisive win rate 56%. 91% of net is one day. | M1, M14. Entry-day t = 0.74. Ledger LL4: without the five best calls the account loses $354. | 21 trades, 8 days | 90% that the strategy has no proven edge today | Do not read the +$970 as an estimate. Report per-day, leave-one-day-out and "prompt-sale" net each night. Keep all caps. | Re-state after 30 sessions. The 93-trade figure says about 50 to 90 sessions. | None | No |
| C8 | Late entries lose. The signal has no follow-through after midday on the tape, and each late entry pays the same $30. | M3: entries after 11:30 n=9, -$248; after 12:00 n=8, -$408. What-if after 12:00 n=23, mean -$20, against +$24 before 12:00 (n=26). Tape 12:30 drift +0.03% against +0.49% at 09:45 (1.9 sigma). | 8 to 9 lots; 12 sessions | 25% that a cutoff would raise P&L. Dead family `time_of_day_alone`: the ledger says time alone has no edge. | **Shadow first.** Tag each what-if row with entry minute (data exists in `cycle_at`) and report by bucket and by session. Test an arm "no entry after 11:30 ET" on the what-if rows only. Do not change paper. | Pre-register: arm better than live by more than $20 a trade over 30 sessions with at least 30 independent late windows. | A cutoff removes the afternoon trend days (4 of 8 late entries won). | Yes for paper; no for the shadow |
| C9 | Entry rule: first move of 0.15% from the open, re-read every cycle, buy the current direction after each exit. The first signal comes before 09:40 (38 of 38 replayed sessions; real first entries at minute 2 to 5 on 5, 6 and 19 Nov), it flips sides within a day (19 Nov: one call then six puts), and buys extended moves (extension at least 2% on 12 of 21 entries). | M2, M3, M11. `read_direction` (`compute/long_term.py:283`). 19 Nov put entries were at -0.99%, -2.38%, -2.39%, -3.98%, -3.00%, -3.23% from the open. | 21 entries | 15% that an extension gate helps (the tape says continuation, the trades say loss; unresolved). Dead family `direction_filters_on_tape`. | **Record only.** Add `extension_pct` and `minutes_after_open` as columns on `long_term_decision_features` (the value is in the `why` text already). Report by session. | After 30 sessions: compare entries with extension under and over 2% on the same-day lots. | None | No |
| C10 | The same-day mode now buys 29-DTE contracts (item 9b), which move 0.58 times as much per TSLA move. The fixed barriers are 1.7 times farther. More lots end at the flatten. | M11: return sd 12.3% (22-35 DTE, n=23) against 21.3% (up to 21 DTE, n=42). Rule target exits 9 of 16 (up to 21 DTE) against 0 of 5 (29 DTE). Replay: two of the five 29-DTE lots (P 355, P 350) would have hit the target later. | 5 lots; 65 samples | 40% that a shorter target DTE helps. Confounded by day type. | **Shadow first:** grade the what-if rows by DTE bucket with the strategy's own exits (see C12). Then, if it holds, set `long_term_target_dte` to 18 (bound 14 to 90). The `target_dte` is a paper dial. | Same entries, two contract sets: up to 21 DTE against 22 to 35 DTE. Metric: share ended by target or stop, net. 30 sessions. | A short DTE has more gamma and more spread risk near the flatten. | **Yes** (paper setting) |
| C11 | Capacity is the float, not the $2,000 envelope. R14 and R15 refused 211 candidate rows on 19 Nov, mostly while one lot was open. The effective envelope falls as losses accrue. R20 and R21 never decide. | M10: R21 194 rows, all with R14 and R15; R20 0 rows; R14/R15 211 rows on 19 Nov. `risk/portfolio.py:785`. | 211 + 194 rows | 80% (Measured) | Tell him. Show "effective envelope" (the smaller of $2,000, 95% of float equity, cash) on the long_term panel. If he wants $2,000 usable, the float must be about $2,105. That is a capital decision. | Panel shows the three numbers per cycle. | None for display | Display: no. Float change: **yes** |
| C12 | **The learners grade `long_term` with a 1-hour mark, not with the strategy's own exits.** | M13: sign agrees 15 of 21, rank correlation 0.38. `tier_promotion._graded_rows`. | 21 | 85% (Measured) | Add a second what-if grade, "policy grade": replay target, stop and the 15:40 flatten on the recorded book for each what-if row, only when the book has fresh bids for at least 90% of minutes; else NULL (never invent). Shadow table only. | Validate on 19 Nov: the replay already reproduces 4 real lots within $15 (M8). Run it on all days with a dense book. | Sparse book before 18 Nov: few rows get a grade. | No |
| C13 | The screen shows the mark. The target tests the bid. The two differ by 3.3 to 3.6 points. | 19 Nov P 360: bid peak +13.8%, mark +17.4% at 11:53 and 12:00 to 12:02; target bid 8.74, bid 8.65 twice. His words: "almost something like 14.5". `position_price_snapshot`. | 1 lot | 70% that it contributed to the manual sale | Show "bid gain %" and "distance to target (bid)" beside the mark on the positions panel. | A look at the page on the next lot. | None (read-only) | No |
| C14 | He sold early three times on 19 Nov, and the give-back rung planned in N15 costs more than it saves in-sample. | M8: manual +$224.60 against rules +$604.70 (n=3). M9: give-back real +$447.09 against shadow +$154.00 on 7 lots. Dead family `exit_tuning_on_current_entries` (until an entry passes Half B). | 3 and 7 lots | 20% that the give-back at $5 / 25% improves P&L. 35% for a gate as a share of the price (N15 option B). | Do not let the rung act at the PROFIT-TURN dials. If he still wants protection, build option B (gate 10% of paid) as a shadow arm first. Show him the 7-lot table. | 30 lots with a fired rung, paired, same entries. | It cuts the biggest winners (12 Nov). | **Yes** |
| C15 | When cash is short the picker steps down to a far-OTM lottery ticket. | P 300 12-18: delta -0.08, $268, buying power $321. Shared `single_leg_delta_min` 0.08 (`pick_contract`, `compute/long_term.py:427`). | 1 | 10% | Own delta floor for `long_term` (for example 0.15). Shadow it by marking what-if rows under the floor. | 30 picks below 0.15. | Fewer entries when cash is low. | **Yes** if applied |
| C16 | The stop overshoots because the cycle is 60 s. | M5: mean 2.4 points on clean stops (5.7 with gaps). Acting on the 5 s tick: +$13 a stop on three clean cases, but -$135 with the open-gap lots. | 7 stops | 15% | None. Keep `held_watch_mode` publish. The overnight part is gone with the same-day rule. | None | Opening ticks are not safe prints | No change |
| C17 | Exit spreads are 1.8 times the entry spread. | M12: $0.386 against $0.214. | 21 + 21 | 90% (Measured) | None possible without passive orders (dead family `passive_limit_orders`). Report it. | None | None | No |

### (c) Ideas to test in shadow first

| ID | Idea | Why | n now | Test that could confirm it | Needs |
|---|---|---|---|---|---|
| C18 | "Policy grade" what-if (see C12). | The learners cannot see the strategy's own exits. | 21 lots; 4 matched to within $15 | 30 sessions of graded rows. | Code, no word |
| C19 | DTE arm: up to 21 DTE against 22 to 35 DTE, same entries. | C10. | 65 day-hour samples | 30 sessions. | Code, no word |
| C20 | Late-entry arm and extension arm (C8, C9) as tags on the what-if rows. | Time and extension are the two cuts that split the record. | 21 lots; 49 day-hours | 30 sessions with at least 30 independent late windows. | Code, no word |
| C21 | Policy grade for a flat "first hour only" variant: enter only before 11:30 and sell by 15:40. | M3. | as C8 | as C8 | Same as C20 |
| C22 | Count-only metric: "break-even win rate" and "prompt-sale net" in the EOD review. | C7. | n/a | Present each night. | No |

Not proposed, because the ledger marks the family dead (section 6): a wider stop or target, a trend exit on the loss side, passive limits, longer DTE as a fix, tape direction filters.
My 19 Nov grid replay (target 25%, stop 20%) gave +$520 against +$300 for the live pair. It is n=7, one day, and in a dead family. I do not propose it.

---

## 5. Operator decisions that limit a change

| Decision | Effect on this list |
|---|---|
| 18 Nov 14:18 ET: "No, just don't touch the paper trading long term. But in the long term, in the shadow, you can touch it and make changes." Answered by 22:50 ET: "can you push the long term changes for paper aswell?" (read as (a)). | The same-day rule, the loss halts off and R7 off for `long_term` are his. Any other paper `long_term` change needs his word. The shadow side is open. |
| CLAUDE.md SHADOW-DAILY-TUNING (the file's wording, not his): "Every paper change needs his word, one setting at a time." | C1, C3, C10, C14, C15 are paper changes. |
| 18 Nov 14:15 ET: "So you have to turn it off, right? Instead of removing, you have to turn it off, right?" | A switch, never a deletion. |
| 19 Nov 11:57 ET, as quoted in the N15 brief and not checked against the transcript: "It reached almost something like 14.5 or something, the trade which is open. And it suddenly fell down. I want to avoid these kinds of things." | N15 (give-back acts) is queued. C14 says the in-sample evidence is negative at the planned dials. Decision D1 is his. |
| 27 Oct: $1,000 per contract, $2,000 envelope, 10% to 20% target. `long_term_stop_fraction` 0.20 is pinned by `tests/test_long_term_config.py`. | C11 and C7 do not move these without his word. |
| Paper only. `LONG_TERM_PINNED`, `LONG_TERM_SAME_DAY_PINNED`, `HELD_READ_PINNED` hold prod. | Every change must keep the pins. |
| Market hours: no build, review or merge from 09:30 to 16:00 ET. | Everything here is for tonight or later. |
| Section 5 floors: 30 independent observations. `long_term` is excluded from automatic promotion. | No tuner may change a `long_term` setting. |
| Learning-loop rule: shadow first, paper only through his word. | C8, C9, C10, C12 go to shadow first. |

---

## 6. Dead families touched (`docs/audit/research/dead-families.json`)

| Family | Touches | What I did |
|---|---|---|
| `exit_tuning_on_current_entries` | stop, target, give-back, trend exit (C14, C16, M5, M9) | Reported facts. No exit change proposed. Dead until an entry passes the frozen Half B test. |
| `time_of_day_alone` | C8 | Shadow only. My contrast is one rally, 1.9 sigma on the tape. |
| `direction_filters_on_tape` | C9, M3 | No filter proposed. My tape numbers are a screen of one rule on 38 sessions. They do not reopen the family. |
| `longer_dated_itm_vertical_structures` | C10 (DTE) | I propose a shorter DTE, not a longer one. |
| `passive_limit_orders` | C17 | No change. |
| `opening_drive_on_longer_contracts` | C10 | The 16 Nov result (loss follows direction, not contract) stands. C10 is about barrier distance, a different claim. |

---

## 7. Not verified

- Why the 19 Nov fill touch fields are NULL (C5). I did not read the lookup's schedule.
- The direction rule on the tape is rebuilt from the docstring, not run through the code. Spot is the Webull 1-minute bar close, not the bot's own spot.
- 5-second ticks at the open (09:30:xx) may be wide or odd prints. I treated them as the watch published them (age at most 30 s).
- The option book is dense only on 18 and 19 Nov. All rule replays use 19 Nov. Earlier days use post-exit traces and snapshots.
- `post_exit_price_trace` covers 120 minutes only. It cannot show a flatten at 15:40 for a lot sold at 10:30.
- Paper fills against real fills: unknown. The paper venue filled one sale $0.40 above the recorded bid. Real-money behaviour is not measured.
- About 25 cuts were looked at. I applied no multiple-comparison correction. Every p-like number is descriptive.
- Quotes of his words are copied from CLAUDE.md or from the N15 brief. I did not check them against the session transcript.
- I did not read the N16 or N17 briefs, the plan rows N15 to N17 beyond N15, or any file outside the list in the task, except the code files cited.
- The held-read count (30 cycles) comes from log lines with "held read (act)". A cycle with no such line could still have had a lot short of a quote.
- Nov 4 to Nov 12 `position_price_snapshot` cycles use `quote_age_s` as the bot stored it. I did not re-derive ages.
- The what-if grade uses the 1-hour bid minus the entry ask. It is not a fill model.
- `git status` showed unrelated modified docs at the start. I changed no file except this digest.

---

## 8. Reproduction

Scripts are in `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/` (`build.py`, `stats.py`, `stats2.py`, `q12.py` to `q30.py`, `tables.py`). A reboot can clear that folder. They open the ledger read-only. The tables above were generated from `trips3.json` in the same folder.
