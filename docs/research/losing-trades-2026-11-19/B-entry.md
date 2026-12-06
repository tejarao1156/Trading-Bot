# Losing trades of `long_term`, study B: entry quality (direction and timing)

Written Thu 19 Nov 2026, after the close. Research agent B. Read-only. Nothing in the repository, the settings or the bot was changed except this file.
The ledger `~/.trading-bot/tbot.sqlite3` was opened with `mode=ro` and `PRAGMA query_only=ON`. No venue was called. No POST was sent. `.env` was not read.
Labels: **(M)** Measured: a query or a script shows it. **(I)** Inferred: my reading of measured facts. **(O, x%)** Opinion with a credence.
Floors (CLAUDE.md section 5): under 30 independent observations is "insufficient". Under 10 it is "noisy".
Style: ASD-STE100. "bp" means basis point of the stock price (0.01%).

---

## 0. Result in one box

| Question | Answer |
|---|---|
| Is the direction right? | **No better than a coin.** Over the next 15, 30 and 60 minutes, by independent windows, the hit rate is 47% to 53% in every sample (M). Section 2. |
| Sample sizes | 21 real trades: 19 / 17 / 14 independent windows. The 302 proposals of 19 Nov: 24 / 12 / 6. All 1,294 proposals since 28 Oct: 166 / 101 / 58. The same rule re-run on 38 live sessions: 899 / 454 / 228. The same rule on 2,014 tape sessions: 24,096 (30 min) and 12,068 (60 min). |
| Headline number | **The direction is right 50.7% of the time at 30 minutes (230 of 454 independent windows, 95% interval 46% to 55%, p = 0.81 against a coin; mean signed move +4.3 bp).** The cost to beat is 17.6 to 23.7 bp. |
| Mirror ("always the opposite") | Right 49% of the time at 30 minutes (223 of 454). At option level on 51 one-hour windows the mirror lost 5.8% and the live pick gained 0.4%. The 6.2-point gap rests on 2 days (without them +1.8 points). |
| Does waiting help? | **A little on the 8-year tape, not in the live sample.** Skipping the first 30 minutes or waiting 15 minutes for confirmation lifts the share of first-touch wins (+1.3% before -1.4% on the stock) from 49.7% to 54.6%-55.8% on 2,014 tape sessions (M, screen only). On 38 live sessions and on the 1,247 what-if rows it does not (M). Even 55.8% is under the 61% to 66% a trade needs (I). |
| Inputs not yet used (IV, IV change, skew, GEX, open-drive state, distance from the open) | The data exists for 3,906 of 5,857 decision minutes (67%) from 28 Oct. **None separates good from bad entries** (cells of 14 to 41 independent windows, 7 to 16 sessions). |
| Best credence for any entry fix | **8%** (skip the first 30 minutes; wait 15 minutes). Nothing here nears the 70% bar. |
| Paper change needed? | None is recommended. Two shadow arms can start tonight (section 5). Any paper change needs the operator's word. |

Short reading. The direction rule has no measured skill at 15 to 60 minutes. So the losing trades are not mainly "wrong direction". Five of the eight losers were right at 15:40 (C-long-term-gaps M2, re-checked in section 2.4). The losses come from the path (reversal inside a 1.2% to 1.4% stop distance), from the cost, and from overnight gaps. An entry filter can only drop trades. On this evidence the best one drops the open's whipsaw and gains about 5 points of first-touch win share. That is not enough to turn the sign.

---

## 1. The decision path, exactly

### 1.1 Direction: `read_direction` (`src/tbot/paper_trading/compute/long_term.py:283`)

The rule has **one input**: the TSLA one-minute bars from the Webull bar book. It reads no option price, no volume, no news, no IV, no GEX, no other strategy's reading.

| Step | Line | What it does |
|---|---|---|
| Naive `now` | 320 | `ValueError`. Time must be aware. |
| Mode gates | 327-332 | `learning_mode` off, or the shared money gate refuses: no direction. |
| Window | 337-341 | Direction only from `DIRECTION_FIRST_ENTRY_MIN` = 1 minute (line 126) to `DIRECTION_LAST_ENTRY_MIN` = 360 minutes (line 129) after the official open. So 09:31 to 15:30 ET on a full day, or the close on an early-close day. |
| Open price | 349-352 | The `open` of the bar stamped exactly 09:30. No such bar: no direction. |
| Closed bar | 354-361 | Bar width must be known. Only a bar whose start plus width is at or before `now` counts. |
| Bar age | 361-365 | The newest closed bar may be at most `DIRECTION_MAX_BAR_AGE_BARS` = 3 widths old (line 133): 3 minutes. |
| Move | 370 | `move = (close of newest closed bar - open) / open`. It is measured from the official open, never from the previous close. |
| Threshold | 371-374 | `abs(move) < DIRECTION_MOVE_THRESHOLD` = 0.0015 (line 123): no direction. |
| Result | 374-379 | `move > 0` is "up" (buy a call). `move < 0` is "down" (buy a put). |

So: **the sign of (last closed 1-minute close minus the 09:30 open), once it is at least 0.15%.** There is no memory. The rule is read again at every 60-second cycle. It flips side the moment the price crosses the open by 0.15% the other way. (M) Over 38 live sessions the sign flips at least once in 23 sessions. The first signal differs from the 10:00 signal in 9 sessions.

### 1.2 What happens after a direction exists

| Step | Where | Rule |
|---|---|---|
| Proposer | `src/tbot/app.py:7459` `_long_term_intents`, called at `app.py:8579` | One intent at most per cycle. |
| Daily cap | `app.py:7501` | R20: `long_term_max_fires_per_day` = 10 (live). 0 refusals so far. |
| Contract | `compute/long_term.py:427` `pick_contract`, called at `app.py:7510` | Same side as the direction. DTE 14 to 90. \|delta\| 0.08 to 0.65. Spread under 5% of mid, open interest at least 200, cost at most $1,000. Not held, not in the re-buy cool-off. Sort: expiry nearest to 28 DTE, then \|delta\| nearest to 0.35 (lines 461-481). |
| Entry buffer | `src/tbot/engine.py:2372` | No new entry in the last 10 minutes before the same-day flatten (about 15:29 on a full day). |
| Risk rules | `src/tbot/risk/rules.py` | R2, R6, R14, R15, R16 (carved out), R17, R20 (`:1027`), R21 (`:1057`), buying power. R7 and the loss halts are off for `long_term` on paper. |

Live dials read from `~/.trading-bot/config_cache.json` (M): `long_term_target_dte` 28, take-profit 0.15, stop 0.20, same-day only true, `max_spread_fraction` 0.05, `min_open_interest` 200, `single_leg_delta_min/max` 0.08/0.65.

### 1.3 What the strategy does not look at (I)

No time-of-day rule. No extension cap. No confirmation. No volatility state. No news. The first signal appears before 09:36 on 38 of 38 live sessions (M). So the bot enters at the first minute an option quote is usable (I). Real first entries came at minute 2 to 9 on 5, 6 and 19 Nov (lots 71, 72, 73, 83) and at minute 17 on 9 Nov (lots 75, 76) (M). "Lot" in this file is the `trade_postmortem` id.

---

## 2. Question 1: is the direction right? (15, 30 and 60 minutes)

### 2.1 Method

- Reference price p0: the close of the newest closed 1-minute bar at the decision time. This is what the bot read. Same Webull bar book for p0 and for the later price (one source per snapshot, CLAUDE.md section 2).
- Later price: the close of the newest closed bar at decision time plus h minutes. A window that would end after 16:00 is dropped.
- "Right": the stock moved the way the contract needs (up for a call, down for a put). A tie counts as not right.
- **Independent windows**: the repository's own sweep (`tbot.learning.shadow.independent_rows`, `src/tbot/learning/shadow.py:1611`). Sort by end time. Keep a window only if it starts at or after the end of the last kept window. I used the window `[decision, decision + h]` for each horizon h.
- Coin flip: exact two-sided binomial test against 50%.
- Mirror: "always the opposite side". Right = the stock moved against the rule.
- Cost to beat: `long_term` needs a move of 17.6 bp (spread and fees) to 23.7 bp (with decay) to break even (ledger LL5, quoted in C-long-term-gaps M3).
- Where the what-if rows live: they are in `long_term_prediction` (1,294 rows, own resolution columns, one per cycle). `shadow_prediction` holds **no** `long_term` row (M). Of the 302 rows of 19 Nov, 15 were allowed and 287 refused.
- "Re-run on live tape": I rebuilt the rule from its code on every minute of 38 sessions of the bot's own bars (29 Sep to 19 Nov). On 19 Nov it reproduces 300 of the 302 proposal minutes, with the same side in 300 of 300 (M). On 18 Nov: 279 of 281, same side 279 of 279.

### 2.2 Result table (M)

| Sample | h min | Indep. n | Right | Hit | Wilson 95% | p vs coin | Mean signed move | Mirror right | Moves >= +20 bp | Moves <= -20 bp |
|---|---|---|---|---|---|---|---|---|---|---|
| 21 real trades (entry cycle) | 15 | 19 | 11 | 58% | 0.36-0.77 | 0.65 | +22.8 bp | 8 | 8 | 3 |
| 21 real trades | 30 | 17 | 8 | 47% | 0.26-0.69 | 1.00 | +41.2 bp | 9 | 7 | 5 |
| 21 real trades | 60 | 14 | 7 | 50% | 0.27-0.73 | 1.00 | +43.3 bp | 7 | 7 | 6 |
| 19 Nov, all 302 proposals | 15 | 24 | 12 | 50% | 0.31-0.69 | 1.00 | +9.2 bp | 12 | 9 | 8 |
| 19 Nov, all 302 proposals | 30 | 12 | 6 | 50% | 0.25-0.75 | 1.00 | +10.0 bp | 6 | 5 | 5 |
| 19 Nov, all 302 proposals | 60 | 6 | 3 | 50% | 0.19-0.81 | 1.00 | -19.5 bp | 3 | 2 | 2 |
| 19 Nov, 287 refused only | 15 / 30 / 60 | 24 / 12 / 6 | 12 / 6 / 4 | 50% / 50% / 67% | wide | 1.00 / 1.00 / 0.69 | +10.0 / +13.0 / -27.1 bp | 12 / 6 / 2 | 9 / 5 / 3 | 8 / 5 / 2 |
| All 1,294 proposals, 28 Oct to 19 Nov | 15 | 166 | 81 | 49% | 0.41-0.56 | 0.82 | +3.3 bp | 85 | 47 | 46 |
| All 1,294 proposals | 30 | 101 | 48 | 48% | 0.38-0.57 | 0.69 | +3.9 bp | 53 | 27 | 37 |
| All 1,294 proposals | 60 | 58 | 30 | 52% | 0.39-0.64 | 0.90 | +16.5 bp | 28 | 22 | 22 |
| Rule re-run, 38 live sessions | 15 | 899 | 475 | 53% | 0.50-0.56 | 0.10 | +3.6 bp | 421 | 215 | 186 |
| Rule re-run, 38 live sessions | 30 | 454 | 230 | 51% | 0.46-0.55 | 0.81 | +4.3 bp | 223 | 130 | 120 |
| Rule re-run, 38 live sessions | 60 | 228 | 118 | 52% | 0.45-0.58 | 0.64 | +8.5 bp | 109 | 77 | 75 |
| Always-up on the same 38-session windows | 15 / 30 / 60 | 899 / 454 / 228 | 441 / 232 / 108 | 49% / 51% / 47% | | | +0.5 / +0.9 / +1.4 bp | | | |
| Rule on the 2,014-session tape (screen) | 30 | 24,096 | | 50.2% | | | +0.69 bp (t +1.32) | | | |
| Rule on the 2,014-session tape (screen) | 60 | 12,068 | | 50.8% | | | +1.12 bp (t +1.07) | | | |

How to read it (M unless marked):

- Raw overlapping rows look better. On 19 Nov the 302 rows are right 59% / 58% / 77% of the time at 15 / 30 / 60 minutes. That is one falling day counted 300 times. By independent windows the hit rate is 50% at every horizon.
- Every sample is a coin flip. The best p is 0.10 (15 minutes, 38 sessions). The mean signed move is 3 to 9 bp. That is a quarter to a third of the cost hurdle (I).
- Moves large enough to clear the hurdle are almost symmetric: 215 up-side against 186 down-side at 15 minutes, 130 against 120 at 30, 77 against 75 at 60. The rule does not pick the larger-move side.
- The 21 real trades show a larger mean (+41 bp at 30 minutes). That is 21 trades from 8 days. The two 5 Nov puts (+595 and +316 bp at 30 minutes) carry it. The hit rate is 47%.
- Same-day close is the exception: 16 of 21 real trades were right at 15:40 (76%, p = 0.027). **This is not shown on the tape.** The first signal of the day on 38 live sessions is right at 15:40 in 23 (61%). On the 2,014-session tape it is right 49.6% (mean -9.4 bp). So it is one rally (I).

### 2.3 Option level: the mirror, graded on the same what-if windows (M)

For each of the 56 independent one-hour what-if windows I took the opposite-right contract. Same expiry, nearest \|delta\|. Bought at its ask in the entry snapshot, marked at its bid in the snapshot about 60 minutes later (option book parquet). 51 windows have both snapshots. The replica of the live pick matches the recorded `pnl_pct` to 0.4 points (n = 51).

| Arm | Wins of 51 | Mean one-hour return |
|---|---|---|
| Live pick (what the bot would have bought) | 19 | +0.4% |
| Mirror (opposite side) | 12 | -5.8% |
| Gap (live minus mirror) | | +6.2 points, 90% day-block interval +0.1 to +15.1 (15 days) |

- Without 28 Oct and 5 Nov the gap is +1.8 points (n = 49) (M).
- Reading (I): there is no stable difference between the rule and its opposite at one hour. The gap comes from the 5 Nov put (+110%) and one 28 Oct call. n = 51 windows from 15 days: below the floor for any day-level claim.
- Not done: the mirror at the strategy's own exits (+15% / -20% / flatten). A mirror contract is not recorded. Only the one-hour mark can be graded.

### 2.4 The eight losing trades, seen from the entry (M)

Move from the open and signed stock move after the entry cycle, in bp in the trade's direction. "Right at 15:40" means the stock ended the entry day the way the lot needed.

| Lot | Entry (ET) | Side | Extension at entry | +15 | +30 | +60 | To 15:40 | Net $ | Exit |
|---|---|---|---|---|---|---|---|---|---|
| 70 | 4 Nov 12:49 | C | +251 bp | +30 | -4 | +5 | -140 | -185 | stop, same day |
| 75 | 9 Nov 09:47 | C | +441 bp | +26 | +18 | +62 | +133 | -195 | stop, next open (overnight) |
| 76 | 9 Nov 09:48 | C | +451 bp | +19 | +22 | +50 | +123 | -165 | stop, next open (overnight) |
| 81 | 16 Nov 13:57 | P | -215 bp | +20 | +55 | +29 | +51 | -290 | stop, 18 Nov open (overnight) |
| 82 | 16 Nov 14:58 | P | -246 bp | +10 | -4 | -55 | +20 | -250 | stop, 18 Nov open (overnight) |
| 83 | 19 Nov 09:32 | C | +49 bp | -95 | -138 | -271 | -427 | -190 | stop, same day (reversal at the open) |
| 85 | 19 Nov 10:46 | P | -238 bp | -15 | -9 | -46 | +145 | -20 | operator Sell |
| 87 | 19 Nov 12:18 | P | -398 bp | -199 | -124 | -55 | -19 | -195 | stop, same day (bounce after a -4% day) |

- 5 of 8 losers were right at 15:40 (lots 75, 76, 81, 82, 85) (M). Four of them lost at an overnight gap (lots 75, 76, 81, 82). The same-day rule has removed that path since 19 Nov (I).
- Same-day losers (lots 70, 83, 85, 87): one was an open reversal (lot 83, entered 0.5% from the open). Three were entries at 2% or more from the open (lots 70, 85, 87).
- 7 of the 8 losers were entered at an extension of 2% or more from the open (M). 12 of the 21 trades were (5 won, -$669). The 9 trades under 2% won 8 (+$1,639). **The 8-year tape does not support an extension cap**: the hit rate is 50.2% to 50.5% in every extension bucket (section 4.2). So this split is most likely a feature of one rally and a small sample (O, 90%).

---

## 3. Question 2: entry timing

### 3.1 Variants, stated before I computed them

I wrote these in the script header before the first run. I had read the earlier agents' tables (for example "09:45 hit 69%" in C-long-term-gaps M3) before I did. So the live-sample results are not blind.

| Id | Rule (an entry minute is allowed only if...) |
|---|---|
| V0 | Baseline: the live rule at every minute with a direction. |
| V1 | **Confirm 5**: the direction has held for the last 5 minutes with no break, and the price is not behind its level 5 minutes ago in the signal's direction. |
| V2 | **Confirm 15**: the same with 15 minutes. |
| V3 | **Skip 30**: the minute is at or after 10:00 ET. Otherwise the live rule. |
| V4 | V3 and V1 together. |

Pre-stated metrics: (a) independent-window hit rate and mean signed bp at +30 and +60 minutes on the stream of allowed minutes; (b) the first allowed minute of each session: signed bp at +30, +60 and 15:40 (n = sessions), with a session-block bootstrap of V minus V0; (c) a barrier proxy for the strategy's own exits: first touch of +1.0% or +1.3% against -1.4% on the stock before 15:40 (stop first if both touch in one bar); (d) on the 21 trades and on the what-if rows: which entries each variant keeps, and the result.
All five are **in-sample** on the live data. The 8-year tape is a screen (section 3.5).

### 3.2 Live sample: 38 sessions, 29 Sep to 19 Nov (M, in-sample)

First allowed minute of each session (n = 38):

| Variant | Median entry | +30 min: right, mean | +60 min: right, mean | To 15:40: right, mean | Barrier +1.3 / -1.4: win / loss / open |
|---|---|---|---|---|---|
| V0 | 09:31 | 24/38 (63%), +51.6 bp | 23/38 (61%), +53.1 | 23/38 (61%), +49.7 | 19 / 10 / 9 |
| V1 | 09:37 | 21/38 (55%), +25.7 | 24/38 (63%), +20.4 | 24/38 (63%), +37.6 | 17 / 9 / 12 |
| V2 | 09:52 | 22/38 (58%), +18.9 | 19/38 (50%), +14.2 | 22/38 (58%), +40.0 | 16 / 7 / 15 |
| V3 | 10:00 | 21/38 (55%), +7.6 | 22/38 (58%), +6.6 | 23/38 (61%), +32.0 | 16 / 7 / 15 |
| V4 | 10:01 | 21/38 (55%), +16.9 | 23/38 (61%), +18.3 | 21/38 (55%), +25.9 | 13 / 5 / 20 |

Paired difference to V0 (session blocks, 4,000 resamples, 90% interval): V1 at +30: -25.9 bp [-58.5, +12.4]. V2 -32.7 [-77.4, +12.2]. V3 -44.0 [-93.4, +4.6]. V4 -34.7 [-87.6, +15.6]. All four means are negative. All four intervals contain zero.

Stream of all allowed minutes, independent windows:

| Variant | +30: n, hit, mean | +60: n, hit, mean |
|---|---|---|
| V0 | 454, 50.7%, +4.3 bp | 228, 51.8%, +8.5 |
| V1 | 414, 48.8%, +2.6 | 214, 51.9%, +4.5 |
| V2 | 362, 48.1%, +0.8 | 188, 49.5%, +0.4 |
| V3 | 416, 48.1%, +0.0 | 190, 47.9%, +0.1 |
| V4 | 383, 49.1%, +1.3 | 187, 48.1%, +3.4 |

Reading (I): on the live sample the earliest entries had the best underlying result (+52 bp at 30 minutes on 24 of 38 days). Waiting removed that. This sample has one strong rally (4 to 12 Nov). It contradicts the 8-year tape (section 3.5). I do not trust either as a finding.

### 3.3 The what-if rows and the 21 trades (M, in-sample)

What-if rows: 1,247 graded rows (16 sessions), one-hour mark, independent windows by the repository sweep.

| Variant | Rows kept | Indep. n | Wins | Mean one-hour result per window |
|---|---|---|---|---|
| V0 | 1,243 | 56 | 21 (38%, interval 26%-51%) | +$6.4 (+0.6%) |
| V1 | 570 | 46 | 14 (30%) | -$11.6 (-1.6%) |
| V2 | 529 | 45 | 13 (29%) | -$22.0 (-2.7%) |
| V3 | 1,132 | 51 | 11 (22%) | -$31.9 (-3.3%) |
| V4 | 526 | 40 | 14 (35%) | -$12.9 (-1.6%) |

On 19 Nov alone each variant has 6 independent windows: noisy, no reading.

The 21 real trades: would the variant have allowed the entry? "Kept" means allowed at the entry minute with the same side.

| Variant | Kept | Net of kept | Removed | Net of removed |
|---|---|---|---|---|
| V1 | 8 | -$143.05 | 13 | +$1,113.25 |
| V2 | 11 | +$1,058.54 | 10 | -$88.34 |
| V3 | 14 | +$931.15 | 7 | +$39.05 |
| V4 | 4 | -$82.51 | 17 | +$1,052.71 |

- V3 removes the 7 entries before 10:00. They are 4 wins and 3 losses: +$39.05. The other 14 made +$931. That fits the earlier note "09:30-10:00 mean +$5.58 against +$66.5" (C-long-term-gaps M3).
- V2 keeps the lots that were already confirmed. It removes 4 of the 8 losers (lots 81, 82, 83, 87) and 6 of the 13 winners. This is a partition made after the outcomes, on 21 trades from 8 days (I). It proves nothing.
- Moving the entry to the first allowed minute at or after the real one (same side in 20 of 21 for V2, V3, V4; one flips at 10:00 on 19 Nov):

| Variant | Mean delay | Stock move +30 min | +60 | To 15:40 |
|---|---|---|---|---|
| V0 (real) | 0 | +56.2 bp (12/21 right) | +60.9 (14/21) | +122.1 (16/21) |
| V1 | 2.0 min | +47.4 (12/21) | +45.0 (12/20) | +110.6 (16/21) |
| V2 | 6.4 min | +45.1 (15/21) | +60.0 (16/20) | +126.2 (19/21) |
| V3 | 6.3 min | +21.7 (11/21) | +39.7 (15/21) | +99.0 (17/21) |
| V4 | 7.9 min | +17.4 (11/21) | +42.1 (13/20) | +96.2 (17/21) |

- Partial option replay (I): the same contract bought at its first fresh ask at the shifted minute, then the strategy's rules (+15% target, -20% stop, flatten 15:40) on the lot's own recorded bid and ask, plus the 120-minute post-exit trace. Only lots whose recorded path reaches an exit can be graded. The replay of the **unchanged** entry reproduces the real net to $33 on 17 lots (+$654 against +$621).

| Variant | Lots graded | Replay net | Real net, same lots | Difference | Difference minus the V0 calibration (+$33) |
|---|---|---|---|---|---|
| V1 | 15 | +$679 | +$651 | +$28 | -$5 |
| V2 | 13 | +$667 | +$641 | +$26 | -$7 |
| V3 | 14 | +$524 | +$446 | +$78 | +$45 |
| V4 | 13 | +$705 | +$641 | +$64 | +$31 |

No variant changes the 21 trades by more than noise (I). 4 to 8 lots per variant could not be graded.

### 3.4 The cost side of "the entry clock" (M)

The research ledger calls the entry clock the lever (T04: carry plus friction $12.7 at 09:35, $3.1 at 12:00). For `long_term` it is mostly cost. Quoted spread of the picked contract, from the 1,294 what-if rows (median per half hour; rows are per cycle, so one session counts many times):

| Half hour | Rows | Sessions | Median spread per contract | Median spread / mid |
|---|---|---|---|---|
| 09:30 | 121 | 12 | $30 | 3.7% |
| 10:00 | 100 | 10 | $25 | 3.1% |
| 10:30 | 117 | 11 | $20 | 2.8% |
| 11:00 | 95 | 10 | $20 | 2.4% |
| 11:30 | 125 | 9 | $30 | 3.4% |
| 12:00 to 14:30 | 84-122 each | 7-9 | $20 to $25 | 2.2%-2.8% |
| 15:00 | 105 | 8 | $25 | 2.7% |

The spread at the open is the widest (M). The pattern is not smooth: the 11:30 bucket is $30 again, and each bucket mixes different sessions. Waiting 30 minutes saves about $5 a round trip, about 4% of a $120 target (I). That is a real but small effect.

### 3.5 The 8-year tape (screen only, M)

Data: `~/.trading-bot/databento_cache`, two XNAS.ITCH one-minute CSVs, 2,014 full sessions, 4 Sep 2018 to 16 Sep 2026. Underlying only. Nasdaq prints, not the bot's Webull bars: **a different source, so I compare the two samples and never mix them**.
The ledger says "no tape year is clean: the tape only screens: failing kills, passing proves nothing" (money-research Report 7, split rule 4). My first run printed a slice from Sep 2025 that overlaps the ledger's sealed final year (2025-09-17 to 2026-09-16). **Treat that seal as spent for these rule forms.** The slice agreed in direction for V2 to V4 (first-entry mean +9.5 to +14.1 bp at +30 minutes, against -0.1 for V0). It is not a separate test.

First allowed minute of each session (n = 2,014; always-long control in brackets):

| Variant | Median entry | +30 min: hit, mean (t) | +60 min: hit, mean (t) | To 15:40: hit, mean (t) | Barrier win share of decided (+1.3 / -1.4) | Paired t of per-session payoff vs V0 |
|---|---|---|---|---|---|---|
| V0 | 09:31 | 48.1%, **-8.6 bp (-2.42)** [+0.5] | 50.4%, -4.0 (-0.93) [+2.0] | 49.6%, -9.4 (-1.44) [+3.7] | 49.7% | |
| V1 | 09:39 | 50.9%, 0.0 (0.01) [+3.4] | 51.0%, +4.2 (1.12) [+3.2] | 51.8%, +10.3 (1.73) [+5.2] | 53.2% | +2.46 |
| V2 | 09:52 | 50.8%, +2.7 (1.02) [+0.6] | 51.5%, +5.3 (1.61) [+2.7] | 50.6%, +11.9 (2.18) [+3.7] | 55.7% | +3.94 |
| V3 | 10:00 | 51.1%, +3.6 (1.51) [+0.8] | 50.2%, +3.5 (1.11) [-0.8] | 51.7%, +13.9 (2.67) [+2.8] | 54.6% | +3.16 |
| V4 | 10:01 | 50.9%, +6.0 (2.57) [-0.0] | 51.4%, +8.3 (2.76) [-0.2] | 51.9%, +15.2 (2.99) [+3.1] | 55.8% | +3.86 |

- Following the very first move (V0) loses 8.6 bp over 30 minutes (t = -2.42). This matches the 5 Oct study (-6.8 bp at 15 and 30 minutes) (M).
- The barrier win share rises from 49.7% (V0) to 54.6%-55.8% (V2, V3, V4). The pattern is the same before 2024 (48.9% to 56.0%-57.0%) and from 2024 (51.4% to 54.4%-55.2%, V4 53.4%).
- The stream of all allowed minutes is a coin flip for every variant (50.0% to 50.5%, mean +0.7 to +1.6 bp at 30 minutes).
- The best first-allowed result, +15.2 bp at 15:40 (V4), is under the 17.6 to 23.7 bp cost hurdle. The barrier proxy needs 61% to 66% to break even and reaches 55.8% (I).
- Trials: 5 variants, 3 horizons, a barrier test and sub-periods. A Bonferroni bar over the 15 first-minute cells is about |t| 2.9. Only V4 at 15:40 (t 2.99) crosses it. The ledger's tape budget is 12 cells. I used more. Treat the whole table as a screen (I).
- Detectability (I, arithmetic): the paired per-session payoff difference is +0.08 to +0.14 percentage points of stock per session with a standard deviation of about 1.6. A live paired arm needs about 520 (V2), 540 (V4), 810 (V3) or 1,330 (V1) sessions to reach t = 2. At 100 sessions it can only see a difference of about 0.46 points (46 bp), three times the tape effect. **A forward shadow arm cannot confirm this effect in under about two years. It can only reject a large one.**

---

## 4. Question 3: inputs the bot already records

### 4.1 Which inputs exist per decision

"Decision minute" = a minute from 28 Oct to 19 Nov on which the rule gave a direction: 5,857 minutes. A reading counts as point in time if the snapshot is at or before the decision and at most 5 minutes older.

| Input | Where | Per decision? | n |
|---|---|---|---|
| ATM implied volatility, level | `chain_summary.atm_iv` | Yes, point in time | 3,906 of 5,857 minutes (67%), 16 sessions |
| IV change since the 09:35-10:05 snapshot | same table, differenced | Yes | 3,828 minutes |
| Contract IV at the pick | `long_term_prediction.iv` | Yes, every row | 1,294 rows; 18 of 21 trades have `trade_postmortem.iv_in` |
| Put/call open-interest ratio | `chain_summary.put_call_oi_ratio` | Yes | 3,906 minutes |
| 25-delta skew (put IV minus call IV, 14 to 35 DTE) | option book parquet, computed offline | Yes | 3,722 snapshots over 17 sessions; 3,899 minutes |
| GEX total, spot minus zero-gamma level, walls | `gex_levels` (1:1 with `chain_summary`, `oi_asof` is T-1) | Yes, point in time | 14,695 rows over 52 dates; 3,906 minutes. Total GEX was negative on 4 of 25 sessions that have a 10:00-10:30 snapshot (30 Sep, 14 Oct, 4 Nov, 5 Nov) |
| Opening-drive state | `shadow_decision_features.od_*` | **No row for `long_term` cycles.** The table holds 437 `opening_drive_confidence_refused` rows (10 to 19 Nov). The drive's move from the open is the same number `read_direction` computes. | 0 for `long_term` |
| Distance from the open | the 1-minute bars; text in `long_term_decision_features.why` (599 rows) | Yes, every minute | 12,932 direction-minutes on 38 sessions; 5,857 since 28 Oct |

All of this can be joined offline by time. No new recorder is needed for a first look (I). My scripts do it.

### 4.2 Does any of it separate good entries? (M, in-sample)

Terciles of each reading. Outcome: signed move at +30 and +60 minutes by independent windows. The sample is 16 sessions. Many cells hold one session's regime.

| Input | Low third: +30 / +60 (n windows, hit, mean) | Mid third | High third | Reading |
|---|---|---|---|---|
| ATM IV level (cuts 0.454 / 0.499) | 60: 50%, +3.7 bp / 30: 47%, +9.2 | 67: 49%, +12.1 / 37: 62%, +33.0 | 63: 51%, +10.5 / 34: 62%, +30.2 | No order |
| IV change since the open (cuts -0.019 / -0.006) | 60: 48%, +0.8 / 32: 59%, +9.1 | 66: 48%, +5.6 / 39: 56%, +12.5 | 68: 51%, +20.6 / 41: 51%, +30.8 | No order |
| 25-delta skew (cuts 0.040 / 0.068) | 88: 44%, +1.7 / 49: 51%, +16.7 | 103: 50%, +14.0 / 60: 60%, +22.9 | 74: 47%, +4.5 / 41: 51%, +6.2 | Middle best, no order |
| Put/call OI ratio (cuts 0.657 / 0.753) | 101: 42%, -0.3 / 60: 53%, +13.0 | 97: 45%, +3.1 / 54: 52%, +10.2 | 90: 53%, +13.2 / 52: 42%, +13.4 | Sign flips with horizon |
| Spot minus zero-gamma (cuts 256 / 516 bp) | 76: 46%, +13.2 / 44: 57%, +29.6 | 99: 48%, +9.7 / 57: 46%, +1.7 | 72: 39%, -12.6 / 41: 44%, +1.9 | High third weakest at 30 minutes |
| Total GEX sign | Negative: 24 windows, 62%, +54.2 bp (4 sessions); 60 min: 12 windows, 75%, +124.9 | Not negative: 159, 47%, +4.0; 83, 54%, +14.3 | | Noisy: 4 sessions |

Option what-if (one-hour mark, independent windows; every cell is 14 to 41 windows):

| Input | Low third | Mid | High |
|---|---|---|---|
| Contract IV | 27 windows, 30% win, -$15.2 | 29, 34%, +$1.4 | 14, 50%, +$1.2 |
| ATM IV | 30, 37%, +$22.8 | 22, 45%, +$15.0 | 21, 24%, -$23.6 |
| 25-delta skew | 39, 36%, +$3.2 | 35, 40%, +$7.3 | 27, 33%, -$25.6 |
| Put/call OI | 41, 27%, -$33.0 | 31, 16%, -$39.8 | 40, 30%, +$1.9 |
| Spot minus zero-gamma | 33, 30%, +$11.1 | 30, 20%, -$46.2 | 24, 29%, -$11.9 |
| Total GEX negative | 4 windows, 4 wins, +$320 (2 sessions) | | |

- The contract IV and the ATM IV give **opposite** pictures for the high third (50% against 24% win). That is a sign of noise (I).
- GEX stage 1 (the test of arm GEX-STATE in `new-strategy-rules-2026-11-18.md`): on 25 sessions the mean \|10:00 to 15:39 move\| is 82 bp on 4 negative-gamma sessions and 75 bp on 21 others. The ratio is 1.09. That file's retire rule needs at least 1.12. The range ratio is 1.33. With 4 negative sessions this is insufficient (M).
- Distance from the open, live 28 Oct to 19 Nov, independent windows at +30 / +60: 0.15%-0.5%: 44 windows, 48%, -9.4 bp / 28, 64%, +14.8. 0.5%-1%: 52, 54%, +20.3 / 34, 53%, +34.7. 1%-2%: 96, 49%, +14.2 / 57, 56%, +25.3. At least 2%: 108, 48%, +5.0 / 55, 51%, +9.0. No order (M).
- Same cut on the 2,014-session tape (n = 8,307 to 10,734 windows a bucket at 30 minutes): hit 50.0% to 50.5% in every bucket. Mean +0.2 to +1.9 bp at 30 minutes. +3.3 to +4.6 bp at 60 minutes in the two highest buckets (t 2.1 and 2.7), the opposite of "extended moves fail". **An extension cap is not supported** (M).
- Cuts looked at: 6 inputs, 2 horizons, 2 outcome types, about 12 cells each. No multiple-comparison correction. Treat every difference as descriptive.

Dead-family check (`docs/audit/research/dead-families.json`): distance from the open is `direction_filters_on_tape`. IV level against realised volatility is `realised_volatility_regime`. The drive's chart state is `price_bar_regime_classifiers` and `macd_rsi_threshold_forms`. GEX, skew and IV change are **not** in a dead family: no result in the ledger closes them for `long_term`. The ledger does have T05 (flow and skew on 8 sessions, 0 of 10, credence 2%-3%) and the GEX line "credence 3%".

---

## 5. Question 4: candidate fixes

Credence = my chance that the fix raises `long_term` expected net P&L by a useful amount (at least $20 a trade) over 30 independent sessions. All are opinion. The ledger's own range for any durable rule in this scope is 2% to 6%.

| # | Fix | Expected effect, n | Credence | Paper or shadow | Forward test |
|---|---|---|---|---|---|
| F1 | **Skip the first 30 minutes** (V3): no entry before 10:00 ET | Tape: first-touch win share +4.9 points (49.7% to 54.6%), first entry +12 bp at +30 minutes, n = 2,014 sessions (screen). Live: -44 bp at +30 on 38 sessions, interval spans 0. What-if rows: win 22% against 38%, n = 51 and 56 windows. 21 trades: 7 removed, +$39. Spread saved: about $5 a trip. | **8%** (3%-15%) | Paper change (entry window): needs the operator's word. Shadow arm: no word needed. | Rule file `long_term@skip30` (5.1). Expect no result for years (section 3.5). Judge on bought history first. |
| F2 | **Wait 15 minutes for confirmation** (V2): direction held 15 minutes and price not behind | Tape: win share +6.0 points (49.7% to 55.7%), paired t +3.94, first entry +11 bp at +30 minutes. Live: -33 bp at +30. 21 trades: keeps 11, +$1,059. | **8%** (3%-15%) | Paper change. Shadow arm needs a code task. | New features `signal_age_min` and `move_15m_in_direction_pct` (5.2). Two new trials. |
| F3 | Skip 30 plus confirm 5 (V4) | Tape: win share 55.8%, +15.2 bp at 15:40 (t 2.99). Live: -35 bp at +30. 4 of 21 trades kept. | 7% | Same as F2 | As F2, one more arm |
| F4 | **Mirror control** (`direction: inverse`) | Not a fix. It tests whether the loss is the direction. Tape: mirror hit 49%. Option level: 12 of 51 windows win against 19 for the live pick. | Mirror beats the base: 3% | Shadow only | `long_term@inverse` (5.3). Runs on the same entries as the control. |
| F5 | Cap the extension (no entry at 2% or more from the open) | In-sample split: 12 trades at 2% or more, 5 won, -$669. Tape: hit 50.5% in the top bucket, mean +1.9 bp (the wrong sign for a cap). | 3% | Paper change. Shadow arm. | `long_term@ext2` (5.4), registered to close the question |
| F6 | Condition on IV, IV change, skew, put/call ratio, GEX | Section 4.2: no cell separates. GEX stage 1 fails the 1.12 line (1.09, 4 sessions). | 2% to 3% each | Shadow, record only | No build. Join offline by time (section 4.1). Re-run at 30 negative-gamma sessions. At 4 of 25 sessions that is about 190 sessions away. |
| F7 | Direction fix (a better or different sign rule) | Tape and live: the rule is a coin flip. The ledger's dead family `direction_filters_on_tape` closes cheap signals on the tape: 0 of 11 on 1,173 sessions. | Under 3% | Not proposed | None |

Opinion on the combined picture (O, 85%): no entry-side change will make `long_term` profitable by itself. The decided win rate that the geometry needs is about 61% (C-long-term-gaps M1). The best entry filter on the 8-year screen reaches 55.8% of first touches on the stock, before the option's spread, theta and fill costs.

### 5.1 Draft rule file `long_term@skip30` (F1, not created in the repository)

Copy of `rules/seed/long_term@base.json` with one changed block. Same-day exit. Not a control. No `paper_setting`.

```json
{
  "schema": 1,
  "vocabulary": 1,
  "rule_id": "long_term@skip30",
  "version": 1,
  "parent": null,
  "origin": "claude",
  "hypothesis": "The live long_term entries, with no entry in the first 30 minutes after the open, do better per trip than the same entries taken from 09:31.",
  "stated_reason": "An open-reversal and cost test, not a direction claim. It sits next to the dead family time_of_day_alone by meaning, though not by the code predicate (the base is long_term, not clock). Reason it is not the same claim: it keeps the live direction reading and removes one window. Evidence: following the first move loses 8.6 bp over 30 minutes on 2,014 tape sessions (t -2.42); the first-touch win share is 49.7% from 09:31 and 54.6% from 10:00 on the same sessions; the quoted spread of the pick is 3.7% of mid in the 09:30 half hour and 2.2% to 2.8% in most later half hours (long_term_prediction, 121 rows against 84-125 a bucket; the 11:30 bucket is 3.4%). Against it: on 38 live sessions the first entries did better (+51.6 bp at 30 minutes against +7.6), the 7 real trades before 10:00 netted +$39 (4 wins), so early entry did not lose in sample, and T04 says midday is still -$5.20 a trade. n is far under 30 independent trips; every figure is insufficient. Kill rule (S5): retired when its mean session net is at or below zero at 50 exposure sessions, when the confidence sequence upper bound is under zero from the 30th, or when fewer than 15 of 60 judged sessions carry a lot. At S6 it is retired at look 1 if its t is under 1.28, at look 2 if not passed.",
  "status_wanted": "observed",
  "operator_words": null,
  "paper_setting": null,
  "entry": {
    "base": "long_term",
    "direction": "base",
    "window": { "start_minute": 30, "end_minute": 360 },
    "conditions": []
  },
  "instrument": { "side": "follow", "dte_min": 14, "dte_max": 90, "delta_min": 0.08, "delta_max": 0.65, "cost_cap": 1000.0, "max_spread_share": 0.05 },
  "exit": { "stop_fraction": 0.2, "max_hold_minutes": 370, "overnight": false, "rungs": [ { "kind": "target", "fraction": "base" } ], "agree": 1, "on_target": "sell" },
  "risk": { "max_open_lots": 5, "entries_per_day": 10, "cooloff_minutes": 0 }
}
```

The window field is minutes after the open (`schema.py:83`, `SESSION_MINUTES` 390). End 360 equals `DIRECTION_LAST_ENTRY_MIN`. The loop replays the base's own `read_direction` and checks the window (`interpret.py:625-633`).

### 5.2 Confirmation (F2, F3): a code task

Vocabulary 1 has no feature for "how long has this signal held". A rule cannot say it. Needed (each is a code task with source, grid and test, and counts as a trial; `vocabulary.py` docstring):

| New feature | Meaning | Grid |
|---|---|---|
| `signal_age_min` | Consecutive minutes the base direction has held without a break | 0, 2, 5, 10, 15, 20, 30 |
| `move_15m_in_direction_pct` | Change of the last closed close over the last 15 minutes, signed to the lot's side, in percent | -1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 1.0 |

Rule file `long_term@confirm15` (same blocks as 5.1 except `entry`): `window` null, `conditions`: `{"feature":"signal_age_min","op":">=","value":15}` and `{"feature":"move_15m_in_direction_pct","op":">=","value":0.0}`. The same `stated_reason` form as 5.1 with the V2 figures. Do not add it during market hours.

### 5.3 `long_term@inverse` (F4)

Copy of 5.1 with `"window": null` and `"direction": "inverse"` (`vocabulary.py:92`: `inverse` is the other side of the base's reading). `stated_reason`: "A calibration control, not a fix. It tells whether a loss of `long_term` comes from the side it chose. Tape: the mirror is right 49% of the time at 30 minutes (n = 454). Option level, 51 one-hour windows: mirror -5.8%, live +0.4%." `status_wanted`: `observed`.

### 5.4 `long_term@ext2` (F5)

Copy of 5.1 with `"window": null` and two conditions (the format has no absolute value): `{"feature":"move_from_open_pct","op":"<","value":2.0}` and `{"feature":"move_from_open_pct","op":">","value":-2.0}`. The family `direction_filters_on_tape` matches this rule (`vocabulary.py` `DEAD_FAMILY_MATCH`), so the file needs a `stated_reason`: "Registered to close a question with a count, expected to fail. The cut separates the 21 real trades (2% or more: 5 of 12 won, -$669; under 2%: 8 of 9, +$1,639) and does not separate 2,014 tape sessions (hit 50.5% against 50.2%). It is not a new direction filter."

### 5.5 What a forward test can and cannot do (I)

- The rule loop (`scripts/rule_loop.py nightly`) has not run yet (no `rule_loop.sqlite3`, C-refute section 2 E2). The seeds are files the operator registers.
- Thirty independent trips take about 30 sessions at one first-entry a day. That floor is for reporting, not for power.
- A forward arm of 100 exposure sessions can see a paired difference of about 46 bp a session. The tape effect is about 12 bp. So an arm cannot confirm F1 to F3. It can only kill a large claim.
- The honest route for F1 to F3 is the ledger's own: bought option history (Half A, Half B) with a frozen rule, not the live arm.

---

## 6. Not verified

- The 8-year tape is Nasdaq prints only. The live bot reads Webull consolidated bars. I did not compare the two on the same sessions. The rule hit rate on both is a coin flip, but the first-minute effect size may differ by source.
- The tape and the 38 live sessions have no option prices. The barrier proxy ignores spread, theta, IV change and the exit concession. A +15% option target is about +0.9% on the stock and a -20% stop is about -1.2% (delta 0.35, premium $8, spot $380). I used +1.3% and -1.4%, from C-long-term-gaps M11 and the 9 Nov note. It is a proxy.
- The partial option replay of delayed entries grades 13 to 15 of 21 lots, for the lots whose recorded bid path reaches a target, a stop or 15:40. It uses fresh quotes only (30 seconds) and no exit concession.
- The one-hour what-if rows are the mark of the bid against the entry ask. They are not a fill model. Many cells hold 3 days (2, 18, 19 Nov are 819 of 1,294 rows).
- Skew was computed offline from the option book: the put and the call nearest to \|delta\| 0.25 inside 14 to 35 DTE, with iv known and a two-sided quote. The first and last snapshot of a day may be pre-open or after-hours. I did not trim them (decision minutes are inside 09:31 to 15:30, snapshots at most 5 minutes old).
- I did not run the rule loop, the learners or any shadow arm. The rule files in section 5 are drafts. I did not validate them with `scripts/rule_loop.py register`.
- I did not test the opposite side at the strategy's own exits. A mirror contract is not recorded.
- I did not check the operator's quoted words in this file against the transcript. I quote none.
- The 302 proposals include the 15 that were allowed. They are the minutes where a contract passed the picker, not every minute with a direction (352 on 19 Nov). The tape re-run covers the other 52.
- Multiple comparisons: section 3.5 and section 4.2. No cell is a finding.
- The 38 sessions are one regime (a 4 to 12 Nov rally, a 16 to 18 Nov fall, a 19 Nov down day). The 21 trades are 8 days. Day-level clustering makes the effective n smaller than the independent-window counts.

## 7. Reproduction

Scripts (read-only, `nice -n 19`) are in `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/B/`. A reboot can clear the folder.

| File | What it does |
|---|---|
| `common.py`, `tapeidx.py`, `rule.py` | Bar loader, window sweep (same algorithm as `independent_rows`), the rebuilt `read_direction` |
| `q1_trades.py`, `q1_stream.py`, `q1_tape.py`, `q1_table.py` | Hit-rate tables (sections 2.1 to 2.2) |
| `q1_mirror_option.py` | Option-level mirror (section 2.3) |
| `q2_variants.py`, `q2_whatif.py`, `q2_trades.py`, `q2_replay.py` | Timing variants on the live sample (3.2, 3.3) |
| `q2_tape8y.py`, `q2_tape8y_ctl.py`, `q2_barrier8y.py`, `q2_power.py` | 8-year screen and power (3.5) |
| `q3_features.py`, `q3_tests.py`, `q3_whatif.py`, `q3_gexstage1.py`, `q3_ext8y.py`, `skew.py` | Candidate inputs (section 4) |

Files read in the repository: `CLAUDE.md` sections 4 and 5, `src/tbot/paper_trading/compute/long_term.py`, `src/tbot/app.py` (7425-7560, 8570-8590), `src/tbot/engine.py` (2360-2400), `src/tbot/learning/shadow.py` (1560-1720), `src/tbot/shadow_learning/rules/{schema,vocabulary,interpret,bases}.py`, `rules/seed/*.json`, `docs/audit/research/{LEDGER-what-has-been-tried.md,dead-families.json,entry-timing.md,long-term-direction-signal-2026-11-09.md,long-term-decision-features-2026-11-11.md}`, `docs/research/new-strategy-rules-2026-11-18.md`, `docs/research/gap-audit-2026-11-19/{C-long-term-gaps.md,C-refute.md}`.
