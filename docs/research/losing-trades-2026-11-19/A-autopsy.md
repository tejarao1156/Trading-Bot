# Autopsy of the losing `long_term` trades (agent A, read-only)

Written Thu 19 Nov 2026, 18:20 ET, at HEAD `0514e49d`. Agent A of the "how to fix the losing trades" study.
Nothing in the repository, the settings or the running bot was changed. The only file written is this digest.
The ledger (`~/.trading-bot/tbot.sqlite3`) was opened with `mode=ro` and `PRAGMA query_only=ON`. The local API was not needed. No venue or market-data call was made. `.env` was not read.
Labels: **Measured** (a query or a file shows it), **Inferred** (my reading of measured facts), **Opinion** (my judgement, with a credence).
Under 30 independent observations a statistic is "insufficient". Under 10 it is "noisy" (CLAUDE.md section 5). There are 8 losers and 13 winners. The losers come from 4 entry days. All 21 lots come from 8. **Every comparison below is noisy or insufficient. Nothing here is a finding.**
The 21 trades, their P&L and the stop numbers match `C-long-term-gaps.md` and `C-refute.md` (checked: 21 trips, net +$970.20, stops -$1,470.91, overshoot $278). I rebuilt every table from the ledger and the bar store.
The result is in section 1. The comparison list and the cause rules are in section 0. I wrote section 0 first, before any winner-against-loser split.

## 0. PRE-STATEMENT (written BEFORE any winner-against-loser split was computed)

What I had seen before writing this section: the trade list and cause statements of `C-long-term-gaps.md` and `C-refute.md` (so I know the 21 trades, their P&L and that 8 lost). I had NOT computed any feature split. I say this plainly: the blind is not perfect. The comparisons below are chosen from the fields the bot records at the decision, plus several derived from the tape and the day's order list, before I looked at any of their values by outcome.

### 0.1 Group definition

- Loser = net P&L after fees below zero. Winner = above zero. (8 and 13; no zero lots.)
- Primary set: all 21 lots. Secondary set: the 15 same-day lots only (4 losers, 11 winners: noisy), because the 6 overnight lots were made under a rule that is no longer live.

### 0.2 The list of comparisons (all of them are reported, striking or not)

Recorded at the decision (the entry cycle's `long_term_prediction` row, the entry order's `meta`):

| ID | Feature | Test |
|---|---|---|
| X1 | Side: call or put | Fisher exact (share of calls) |
| X2 | Days to expiry (DTE), continuous | exact permutation of the mean difference; rank AUC |
| X3 | DTE class: 29 (the item 9b target) against 14 to 21 | Fisher exact |
| X4 | \|delta\| at entry | permutation; AUC |
| X5 | Premium paid per share (fill price) | permutation; AUC |
| X6 | Spread at entry, dollars per share (ask minus bid) | permutation; AUC |
| X7 | Spread at entry as a percent of the mid | permutation; AUC |
| X8 | Decay rate at entry: \|theta\| as a percent of the mid, per day | permutation; AUC |
| X9 | Implied volatility at entry | permutation; AUC |
| X10 | Open interest (recorded for 13 lots only) | permutation; AUC; "insufficient" |
| X11 | Volume (recorded for 13 lots only) | permutation; AUC; "insufficient" |

The direction reading and the tape at the decision (the reading is "move from the 09:30 bar open to the newest closed bar's close, at least 0.15%"; for lots 1 to 12 the move is recomputed from the 1-minute bar store, for lots 13 to 21 it is in the order's `why` text and I check the two agree):

| ID | Feature | Test |
|---|---|---|
| X12 | Minutes after the 09:30 open at entry | permutation; AUC |
| X13 | Extension: the reading's move, signed in the trade direction (percent from the open) | permutation; AUC |
| X14 | TSLA's signed move (trade direction) in the 15 minutes BEFORE entry | permutation; AUC |
| X15 | Entry rank in the day (1st, 2nd, ... entry of that day) | permutation; AUC |
| X16 | Flip: entry is on the opposite side to the previous entry of the same day | Fisher exact |

Regime split (not an entry feature; listed so it is not hidden):

| ID | Feature | Test |
|---|---|---|
| X17 | Held overnight (exit on a later Eastern day) | Fisher exact |

That is 17 comparisons. With 17 looks, about 0.85 comparisons at p below 0.05 are expected by chance under no effect. The Bonferroni line is p below 0.003. I do not correct anything. I list every p.

Tests: exact two-sided permutation of the group labels over all C(21,8) = 203,490 splits for continuous features (statistic: difference in group means); Fisher exact for binary features. "AUC" is the share of loser-winner pairs where the loser has the higher value (0.5 = no separation). The same list is run on the 15 same-day lots as a secondary check (4 losers: noisy; only direction of the effect is read).

Outcome-type variables (TSLA's move after entry, peak and worst bid, the exit) are NOT used as predictors. They are used only to classify why a loser lost.

### 0.3 The cause rules for the 8 losers (pre-stated; first match wins)

Inputs for each lot: entry time; exit time; TSLA's signed move (trade direction) from the entry cycle's last closed bar to the last closed bar before the exit and at +15 and +30 minutes; the lot's fresh bids (age 30 s or less) from `position_price_snapshot` and the 5-second watch ticks; the order meta (reason, printed bid, concession); the entry and exit mids.

1. **Overnight gap.** The exit was on a later Eastern day AND the last fresh bid at or before 15:45 ET on the entry day was above the stop level (or, if no fresh bid in the last 30 minutes, "overnight, unproven"). The loss came across the close.
2. **Wrong direction.** (Not rule 1.) TSLA's signed move over the first 30 minutes (or to the exit if the lot left sooner) is at or below minus 0.15%, the strategy's own direction threshold. TSLA moved against the side at once.
3. **Cost.** (Not rules 1 or 2.) Round-trip friction (entry crossing cost + exit crossing cost + fees, in dollars, against the mid) is at least half of the net loss. The market gave about nothing; the spread took the rest.
4. **Right direction, too slow, or late reversal.** (Not rules 1 to 3.) TSLA did not move against the side by 0.15% in the first 30 minutes and friction is under half the loss. The premium fell anyway (decay, implied volatility, a later reversal). Sub-label "late reversal" when TSLA's move at the exit is at or below minus 0.15%, else "slow / decay".
5. **Stop overshoot** is NOT a main cause by rule. It is reported for every stop as a component (dollars beyond the -20% level). It becomes the main cause only if it exceeds half the loss; I expect none.

Additive accounting for every lot, so the dollars close: net = market move at the mid (dollars) minus entry crossing cost minus exit crossing cost minus fees. The market move at the mid is split into the part explained by delta times TSLA's move (delta effect) and the rest (decay, implied volatility, gamma, noise). Where `trade_postmortem` is `complete` I show its own split beside mine.

Dollars per cause are the sum of net P&L of the lots in each class.

### 0.4 Deviations from the pre-statement (added after the work, so they are on record)

- **One bug fixed before any comparison was read.** For exits sent before the first bar of a day had closed (lots 9, 13, 14), my first exit spot was the previous day's last bar. I switched to the bot's own spot in `trade_postmortem.spot_out` for those three. This changed the accounting (lots 13 and 14 delta effect) and the TSLA-to-exit figure. It touched none of the 17 pre-stated entry features. The comparisons were run once before and once after the fix, with the same entry-feature output.
- **Rule 2 is read at the end point.** I used TSLA's signed move at the earlier of +30 minutes and the exit, not the worst point in the window. The worst point is shown in 7.4.
- **Rule 4's "too slow" sub-label stayed empty.** "Late reversal" was the pre-stated sub-label and holds lot 2.
- **Section 7.3 is new** (cuts added after looking, labelled as such).

---

## 1. Result in one box

| Item | Value | Label |
|---|---|---|
| Trades | 21 round trips (42 fills), 4 to 19 Nov. 13 won, 8 lost. Net +$970.20. | Measured |
| The 8 losers | **-$1,491.04** in total. Mean -$186.38. They come from 4 entry days (4, 9, 16, 19 Nov). | Measured |
| Main cause, in dollars (the pre-stated rules of section 0.3) | **Overnight gap -$900.52 (60.4%)**, 4 lots, 2 entry days. **Wrong direction -$385.26 (25.8%)**, 2 lots, 1 day. **Late reversal -$185.13 (12.4%)**, 1 lot. **Cost -$20.13 (1.4%)**, 1 lot. Right direction but too slow: $0, none. | Measured, rules are my judgement |
| Stop overshoot | -$278 over 7 stops (18.6% of the loser dollars). A part of every stop loss. The main cause of none. | Measured |
| Market against friction (all 8 losers) | Mid-price move -$1,317.50 (88.4%). Friction (entry and exit crossing cost, fees) -$173.54 (11.6%). | Measured |
| The 4 same-day losers | -$590.52. Delta times TSLA's move explains $519.7 of their $520.0 mid loss. Decay and implied volatility net to -$0.3. They lost because TSLA moved against the side, not because the option bled. | Measured, first-order split |
| Entry features | 17 pre-stated winner-against-loser comparisons. Smallest exact p = 0.087 (extension from the open). Nothing separates the groups. With 17 looks a p that small turns up by chance about 8 times in 10. | Measured; chance figure Inferred |
| What does separate them | Only what happened after entry. Same-day lots: TSLA's move in the first 30 minutes, median -0.67% for losers against +0.68% for winners. | Measured (outcome variable, not a predictor) |
| Fix that already ran | Sell every lot the same day (live since 19 Nov). On the 4 overnight losers a first-fresh-bid sale at 15:40 gives +$39.48 against -$900.52. On the 2 overnight winners it gives -$35.26 against +$619.72. The rule's net effect on these 6 lots: +$285. | Inferred (no concession; n=6; insufficient) |

**Opinion (credence 85%):** no entry filter built from these 21 lots will survive 30 more independent windows. The only large cause (overnight) was already removed on 19 Nov. The next cause (wrong direction, 2 lots, 1 day) has no entry feature that tells it apart.

---

## 2. Sources and method

| What | Where | Note |
|---|---|---|
| Fills | view `long_term_fills` joined to `option_contract`; paired first in, first out by contract | 42 fills, 21 pairs. The folder file `ledger.sqlite3` is 0 bytes; the live ledger is `tbot.sqlite3`. |
| Exit reason, printed bid, concession | `order_events.payload_json` `$.meta` of each order | `reason` is `long_term_target`, `long_term_stop`, `long_term_session_end` or `operator_manual`. |
| Entry quote, delta, theta, IV | `long_term_prediction`, the row whose `cycle_at` equals the entry order time | Found for 21 of 21. The entry price in that row is the ask. |
| Reading and its inputs | `long_term_decision_features` (rows from 10 Nov) and the entry order's `meta.long_term` block (from 12 Nov) | The `why` text (move from the open, open price, closed-bar age) is stored for lots 13 to 21 only. For lots 1 to 12 I recomputed the reading from the bar store. On the 9 lots that have both, the two agree within 0.02 points. |
| TSLA tape | `~/.trading-bot/bars/webull-2026-*.jsonl`, 1-minute bars, newest final version of each bar (`src/tbot/storage/bar_book.py`) | "Last closed bar" = the newest bar with start + 60 s at or before the clock. Spot at entry = close of that bar at the entry cycle. |
| Price path while held | `position_price_snapshot` (one row a cycle) and `~/.trading-bot/held_watch/*.jsonl` (5-second ticks) | Fresh = quote age at most 30 s, the exits' own bound. Peak and worst use fresh bids only. |
| Costs | my own accounting from the above; checked against `trade_postmortem` | On the 12 `complete` post-mortem rows my entry plus exit crossing cost equals post-mortem spread plus venue fill to the cent. |
| Overnight counterfactual | first fresh bid at or after 15:40 ET on the entry day, from `position_price_snapshot` | Printed bid, no concession, fees only. |
| `long_term_exit_snapshot` | an in-memory accessor on `Engine`, not a table (C says the same) | I used `position_price_snapshot`. |

**Accounting identity used for every lot.** Net = market move at the mid - entry crossing cost - exit crossing cost - fees. Market move at the mid = 100 x (exit mid - entry mid). Entry crossing cost = 100 x (fill - mid at the decision). Exit crossing cost = 100 x (mid at the exit decision - fill). "Delta effect" = delta at entry x TSLA's move from the entry bar to the exit, x 100. "Other" = the rest (decay, implied volatility, gamma, noise).

---

## 3. The 21 trades

Times are Eastern. "Spread" is ask minus bid at the decision. "% of mid" is the spread over the mid price (the premium). Move from the open is signed in the trade direction (a put gains when TSLA falls). "Minutes after open" counts from 09:30.
TSLA moves are signed in the trade direction, from the close of the last closed bar at the entry cycle. A positive number means TSLA moved with the side.
Peak and worst bid are fresh bids over the hold, as a percent of the price paid.

### 3.1 Entry: what the bot saw and bought

| # | Entry (ET) | Contract | DTE | Delta | Paid | Bid / ask at decision | Spread $ (% of mid) | Reading: move from the open in the trade direction (open price; closed-bar age) | Minutes after open | Entry no. of the day |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 11-04 11:59:34 | C 400 11-20 | 16 | +0.37 | 8.70 | 8.60 / 8.75 | 0.15 (1.7%) | +1.39% (379.80; not stored) | 150 | 1 |
| 2 | 11-04 12:49:41 | C 405 11-20 | 16 | +0.37 | 8.65 | 8.50 / 8.65 | 0.15 (1.7%) | +2.51% (379.80; not stored) | 200 | 2 |
| 3 | 11-05 09:32:02 | P 357.5 11-20 | 15 | -0.35 | 9.25 | 9.00 / 9.25 | 0.25 (2.7%) | +1.35% (374.02; not stored) | 2 | 1 |
| 4 | 11-05 09:39:04 | P 350 11-20 | 15 | -0.36 | 9.60 | 9.65 / 9.80 | 0.15 (1.5%) | +3.37% (374.02; not stored) | 9 | 2 |
| 5 | 11-06 09:34:50 | C 367.5 11-20 | 14 | +0.35 | 8.20 | 8.35 / 8.60 | 0.25 (2.9%) | +0.43% (348.92; not stored) | 5 | 1 |
| 6 | 11-06 12:13:27 | C 380 11-27 | 21 | +0.35 | 9.20 | 9.00 / 9.20 | 0.20 (2.2%) | +3.22% (348.92; not stored) | 163 | 2 |
| 7 | 11-09 09:47:42 | C 395 11-27 | 18 | +0.35 | 9.00 | 8.80 / 9.00 | 0.20 (2.2%) | +4.41% (360.25; not stored) | 18 | 1 |
| 8 | 11-09 09:48:43 | C 400 11-27 | 18 | +0.31 | 7.35 | 7.20 / 7.40 | 0.20 (2.7%) | +4.51% (360.25; not stored) | 19 | 2 |
| 9 | 11-10 10:22:42 | C 390 11-27 | 17 | +0.39 | 9.05 | 9.00 / 9.10 | 0.10 (1.1%) | +1.77% (370.54; not stored) | 53 | 1 |
| 10 | 11-12 10:43:53 | C 405 11-27 | 15 | +0.35 | 7.30 | 7.05 / 7.30 | 0.25 (3.5%) | +1.04% (385.85; not stored) | 74 | 1 |
| 11 | 11-12 12:44:27 | C 415 11-27 | 15 | +0.27 | 5.00 | 4.85 / 5.00 | 0.15 (3.0%) | +1.73% (385.85; not stored) | 194 | 3 |
| 12 | 11-12 11:03:57 | C 410 11-27 | 15 | +0.30 | 5.65 | 5.50 / 5.65 | 0.15 (2.7%) | +1.19% (385.85; not stored) | 94 | 2 |
| 13 | 11-16 13:57:16 | P 360 12-04 | 18 | -0.31 | 9.90 | 9.55 / 9.90 | 0.35 (3.6%) | +2.15% (387.11; 1.3 min) | 267 | 1 |
| 14 | 11-16 14:58:28 | P 350 12-04 | 18 | -0.25 | 7.55 | 7.35 / 7.55 | 0.20 (2.7%) | +2.46% (387.11; 1.5 min) | 328 | 2 |
| 15 | 11-19 09:32:59 | C 410 12-04 | 15 | +0.33 | 7.85 | 7.90 / 8.20 | 0.30 (3.7%) | +0.49% (389.90; 2.0 min) | 3 | 1 |
| 16 | 11-19 09:56:03 | P 355 12-18 | 29 | -0.25 | 9.15 | 8.90 / 9.20 | 0.30 (3.3%) | +0.97% (389.90; 2.1 min) | 26 | 2 |
| 17 | 11-19 10:46:09 | P 350 12-18 | 29 | -0.26 | 9.45 | 9.20 / 9.45 | 0.25 (2.7%) | +2.38% (389.90; 1.2 min) | 76 | 3 |
| 18 | 11-19 11:23:14 | P 360 12-04 | 15 | -0.28 | 7.60 | 7.35 / 7.60 | 0.25 (3.3%) | +2.39% (389.90; 1.2 min) | 113 | 4 |
| 19 | 11-19 12:18:23 | P 340 12-18 | 29 | -0.24 | 9.30 | 9.00 / 9.30 | 0.30 (3.3%) | +3.98% (389.90; 1.4 min) | 168 | 5 |
| 20 | 11-19 13:02:30 | P 335 12-18 | 29 | -0.19 | 7.10 | 6.85 / 7.10 | 0.25 (3.6%) | +3.00% (389.90; 1.5 min) | 213 | 6 |
| 21 | 11-19 14:39:47 | P 300 12-18 | 29 | -0.08 | 2.68 | 2.59 / 2.68 | 0.09 (3.4%) | +3.23% (389.90; 1.8 min) | 310 | 7 |

**Measured notes on the entry table.**
- Direction in the order `meta` matches the side for 21 of 21 (up = call, down = put). The recomputed move from the open has the same sign for 21 of 21. The smallest move at an entry is +0.43% (lot 5), so no entry sat near the 0.15% threshold.
- Mean spread at the decision is $0.214, 2.75% of the mid. Entry fills averaged $5.21 over the decision mid, against a half-spread of $10.69. The paper venue fills 10 to 33 s after the decision, at the quote of that moment (lot 15 filled $0.35 below its ask).
- Lots 17 to 21 (19 Nov) were all bought after TSLA had already fallen 2.4% to 4.0% from the open. The reading has no cap on how far the move has gone.
- `long_term_decision_features` has no row for lots 1 to 8. For lot 9 it holds only volume and open interest. So volume and open interest exist for 13 lots (9 to 21).

### 3.2 Hold and exit

| # | TSLA signed move +15 / +30 / +60 min | Peak / worst fresh bid (% of paid) | Exit (ET) | Reason | Printed bid -> fill | Fill minus printed bid | Net after fees | Hold (min) | Held overnight |
|---|---|---|---|---|---|---|---|---|---|
| 1 | -0.01% / +0.68% / +1.57% | +17.8% / -4.0% | 11-04 12:42:58 | target | 10.25 -> 10.30 | +0.05 | +159.86 | 43 |  |
| 2 | +0.30% / -0.04% / +0.05% | +6.4% / -22.0% | 11-04 15:38:19 | stop | 6.75 -> 6.80 | +0.05 | -185.13 | 168 |  |
| 3 | +4.80% / +5.95% / +5.38% | +15.7% / -1.1% | 11-05 09:35:24 | target | 10.50 -> 10.50 | +0.00 | +124.86 | 3 |  |
| 4 | +3.83% / +3.16% / +3.20% | +35.9% / -1.6% | 11-05 09:44:23 | target | 12.70 -> 11.60 | -1.10 | +199.86 | 5 |  |
| 5 | +1.22% / +1.70% / +2.35% | +25.0% / -4.3% | 11-06 09:42:12 | target | 9.85 -> 9.85 | +0.00 | +164.86 | 7 |  |
| 6 | -0.19% / -0.53% / -0.47% | +28.8% / -13.6% | 11-09 09:35:01 | target | 11.45 -> 11.45 | +0.00 | +224.86 | 4161 | yes |
| 7 | +0.26% / +0.18% / +0.62% | +5.6% / -38.3% | 11-10 09:38:46 | stop | 7.00 -> 7.05 | +0.05 | -195.13 | 1431 | yes |
| 8 | +0.19% / +0.22% / +0.50% | +6.1% / -40.8% | 11-10 09:38:47 | stop | 5.70 -> 5.70 | +0.00 | -165.13 | 1430 | yes |
| 9 | -0.09% / -0.48% / -0.31% | +37.0% / -13.3% | 11-11 09:30:39 | target | 12.40 -> 13.00 | +0.60 | +394.86 | 1388 | yes |
| 10 | +0.37% / +0.59% / +0.49% | +69.2% / -11.6% | 11-12 15:41:30 | target | 10.65 -> 10.65 | +0.00 | +334.86 | 297 |  |
| 11 | -0.18% / -0.24% / -0.18% | +68.0% / -16.0% | 11-12 15:41:37 | target | 7.40 -> 7.25 | -0.15 | +224.87 | 177 |  |
| 12 | +0.36% / +0.28% / +0.28% | +81.4% / -4.4% | 11-12 15:59:24 | target | 8.95 -> 8.90 | -0.05 | +324.87 | 295 |  |
| 13 | +0.20% / +0.55% / +0.28% | +12.1% / -33.3% | 11-18 09:31:13 | stop | 6.75 -> 7.00 | +0.25 | -290.13 | 2614 | yes |
| 14 | +0.10% / -0.04% / -0.55% | +8.6% / -37.7% | 11-18 09:31:15 | stop | 4.80 -> 5.05 | +0.25 | -250.13 | 2553 | yes |
| 15 | -0.95% / -1.38% / -2.71% | +7.6% / -24.2% | 11-19 09:54:13 | stop | 5.95 -> 5.95 | +0.00 | -190.13 | 21 |  |
| 16 | +0.19% / +1.13% / +1.68% | +10.9% / -6.0% | 11-19 10:30:24 | operator_manual | 10.15 -> 10.15 | +0.00 | +99.86 | 34 |  |
| 17 | -0.15% / -0.09% / -0.46% | +3.7% / -4.8% | 11-19 11:00:28 | operator_manual | 9.25 -> 9.25 | +0.00 | -20.13 | 14 |  |
| 18 | -0.70% / +0.95% / +0.62% | +13.8% / -17.1% | 11-19 12:02:35 | operator_manual | 8.65 -> 9.05 | +0.40 | +144.87 | 39 |  |
| 19 | -1.99% / -1.24% / -0.55% | -3.2% / -21.0% | 11-19 12:26:38 | stop | 7.35 -> 7.35 | +0.00 | -195.13 | 8 |  |
| 20 | +0.43% / -0.12% / +0.39% | +7.7% / -10.6% | 11-19 15:41:08 | session_end | 7.65 -> 7.50 | -0.15 | +39.87 | 158 |  |
| 21 | +0.35% / +0.56% / +0.58% | +11.9% / -5.6% | 11-19 15:41:14 | session_end | 2.94 -> 2.91 | -0.03 | +22.88 | 61 |  |

**Measured notes on the hold and exit table.**
- TSLA moved with the side at +15, +30 and +60 minutes in 13, 12 and 14 of 21 lots (62%, 57%, 67%). On the 15 same-day lots: 9, 9 and 11. This is a descriptive count, noisy.
- The stop fills were at or above the printed bid in 7 of 7 (+$0.05, +$0.05, 0, +$0.25, +$0.25, 0, 0). Stop sales did not lose money to the fill.
- Seven of the 8 losers peaked above the price paid before they lost (+3.7% to +12.1%). The best any loser reached was +12.1% (lot 13). None came near the +15% target.
- Lot 4 sold $1.10 below the printed bid (12.70 to 11.60) and still won. It shows that target sales can slip. It is not a loser.
- Only the 7 lots of 19 Nov (lots 15 to 21) were made under the live same-day rule. The other 8 "same-day" lots (1 to 5, 10 to 12) left the same day because their target or stop fired first. That is selection by outcome: a lot that was quick to resolve left the same day.

---

## 4. The 8 losers, one by one (the pre-stated rules applied, first match wins)

| Lot | Contract, entry | Net | Rule 1: overnight and above the stop at 15:45 on the entry day? | Rule 2: TSLA with the side at the earlier of +30 min and the exit (line: -0.15%) | Rule 3: friction against half the loss | Cause |
|---|---|---|---|---|---|---|
| 2 | C 405 11-20, 4 Nov 12:49 | -185.13 | No. Same day. | +30 min: -0.04%. Fails. | $7.63 against $92.57. Fails. | **Late reversal** (rule 4). TSLA at exit -1.17%. For 2 hours the bid moved between +4% and -7% of cost (peak +6.4% at 14:12). After 15:00 TSLA slid 0.6% to 0.8%. Stop 15:38. |
| 7 | C 395 11-27, 9 Nov 09:47 | -195.13 | Yes. Last fresh bid 9.00 at 15:44:58 (0.0%), level 7.20. TSLA +1.33% at 15:40. Next open gap -1.99%. IV 0.475 to 0.436. | n/a | n/a | **Overnight gap** |
| 8 | C 400 11-27, 9 Nov 09:48 | -165.13 | Yes. 7.30 (-0.7%), level 5.88. TSLA +1.23% at 15:40. Gap -1.99%. IV 0.471 to 0.433. | n/a | n/a | **Overnight gap** |
| 13 | P 360 12-04, 16 Nov 13:57 | -290.13 | Yes. 10.05 at 15:44:30 (+1.5%), level 7.92. TSLA +0.51% at 15:40. Two nights: gaps -0.67% and -1.34% against, TSLA 378.8 to 388.2. | n/a | n/a | **Overnight gap** (2 nights) |
| 14 | P 350 12-04, 16 Nov 14:58 | -250.13 | Yes. 7.25 (-4.0%), level 6.04. TSLA +0.20% at 15:40. Same two nights. | n/a | n/a | **Overnight gap** (2 nights). Also blind on 17 Nov, see note. |
| 15 | C 410 12-04, 19 Nov 09:33 | -190.13 | No. Same day. | Hold 21 min. At exit -1.38% (+15 min -0.95%). Passes. | n/a | **Wrong direction** |
| 17 | P 350 12-18, 19 Nov 10:46 | -20.13 | No. Same day. | Hold 14 min. At exit **-0.146%**. Fails by 0.004 points. | $30.13 against $10.07. Passes. | **Cost** (sold by hand) |
| 19 | P 340 12-18, 19 Nov 12:18 | -195.13 | No. Same day. | Hold 8 min. At exit -1.73% (+15 min -1.99%). Passes. | n/a | **Wrong direction** |

Notes (Measured unless marked).
- **Lot 17 is on the knife-edge of rule 2.** TSLA at the exit was 0.004 points short of the -0.15% line. If rule 2 had caught it, the $20 would move from "cost" to "wrong direction". The lot was sold by hand after 14 minutes. The rules would not have sold it. Its mid price was +$10 at the sale; friction was $30. C-M8 replays it as a target sale at 12:13 for +$219.9 (hindsight, one day, and the cash limit made the replay not additive, per C-refute row 22).
- **Lot 14, 17 Nov (Inferred from the 5-second ticks).** The watch saw bid 6.00 at 09:30:51 and a low of 5.65 at 09:46:59. The stop level was 6.04. The exit stage held a fresh bid on a small share of cycles (6% to 7% over the whole hold per C M7; 2% on 17 Nov alone per the stale-candidates note), so it could not sell. The lot sold on 18 Nov at 5.05. A stop at about 6.00 on 17 Nov would have lost about $95 less. Lot 13 never reached its level on 17 Nov (low 8.05 against 7.92); the 18 Nov open took it to 7.00.
- **Lots 7 and 8 lost with TSLA unchanged.** At the 10 Nov exit TSLA was at its entry level (376.13). The calls lost $1.70 and $1.50 of mid price to one night of decay and a 3.5 to 3.9 point fall in implied volatility, after a +1.2% to +1.3% gain on the day that the overnight gap took back. Inferred from the post-mortem IV (partial rows).
- **All four overnight losers were right at 15:40.** TSLA was +1.33%, +1.23%, +0.51% and +0.20% with the side. The two overnight winners (lots 6, 9) were flat at 15:40 (-0.00%, +0.04%). So 15:40 direction did not tell the overnight winners from the losers (n=2 against 4; the dead family `direction_filters_on_tape` says the night before cannot be called).
- Lot 15 was bought at minute 3 on a +0.49% reading, about 3 minutes before the day's high (393.60, in the 09:35 bar). TSLA fell 1.4% in 20 minutes. Lot 19 was bought at minute 168, 3.98% under the open and 12 minutes after the day's low (370.81 at 12:06). TSLA rose 1.7% in 8 minutes. Both entries followed the direction rule exactly as coded.

---

## 5. Cause table, with dollars

| Cause | Lots | Net $ | Share of -$1,491.04 | Of which stop overshoot past -20% | Of which friction (crossing + fees) | Entry days | Can it recur under today's rule? |
|---|---|---|---|---|---|---|---|
| Overnight gap | 7, 8, 13, 14 | **-900.52** | 60.4% | $224 (15 + 18 + 92 + 99) | $103.0 | 2 (9, 16 Nov) | No. Every lot is sold the same day since 19 Nov. |
| Wrong direction | 15, 19 | **-385.26** | 25.8% | $42 (33 + 9) | $32.8 | 1 (19 Nov) | Yes |
| Late reversal (right at first, then TSLA turned) | 2 | **-185.13** | 12.4% | $12 | $7.6 | 1 (4 Nov) | Yes |
| Cost (spread and fees larger than the market move) | 17 | **-20.13** | 1.4% | none (hand sale) | $30.1 | 1 (19 Nov) | Yes |
| Right direction, too slow (decay and implied volatility) | none | 0 | 0% | | | | |
| **All losers** | 8 | **-1,491.04** | 100% | $278 | $173.5 | 4 | |

- Under the live rule, 4 of the 8 losers (60% of the dollars) cannot happen in that form. The 4 that can (lots 2, 15, 17, 19) lost $590.52 on 4 lots, on 2 days (4 Nov and 19 Nov).
- **Stop overshoot** (fill beyond the -20% level): $278. $191 of it is the two 2-night gap exits (lots 13, 14). $33 is the two next-morning open exits (lots 7, 8). **$54 is plain 60-second cycle cadence on three same-day stops** (lots 2, 15, 19: $12, $33, $9). It is the main cause of none.
- Right-direction-too-slow is empty for losers. It holds only small winners: lots 20 and 21 reached the 15:40 flatten with peak bids of +7.7% and +11.9%. They sold at +5.6% and +8.6% for +$39.87 and +$22.88.
- Independent observations: 4 entry days for the 8 losers. Overnight cause: 2 days. Wrong direction: 1 day. All noisy.

---

## 6. Where the dollars went

### 6.1 Additive accounting for the 8 losers (dollars)

| Lot | Net | Mid move | Delta effect | Other | Entry crossing | Exit crossing | Fees |
|---|---|---|---|---|---|---|---|
| 2 | -185.13 | -177.5 | -167.9 | -9.6 | 7.5 | 0.0 | 0.13 |
| 7 | -195.13 | -170.0 | +0.1 | -170.1 | 10.0 | 15.0 | 0.13 |
| 8 | -165.13 | -150.0 | -11.4 | -138.6 | 5.0 | 10.0 | 0.13 |
| 13 | -290.13 | -247.5 | -291.6 | +44.1 | 17.5 | 25.0 | 0.13 |
| 14 | -250.13 | -230.0 | -264.3 | +34.3 | 10.0 | 10.0 | 0.13 |
| 15 | -190.13 | -195.0 | -180.4 | -14.6 | -20.0 | 15.0 | 0.13 |
| 17 | -20.13 | +10.0 | -14.2 | +24.2 | 12.5 | 17.5 | 0.13 |
| 19 | -195.13 | -157.5 | -157.2 | -0.3 | 15.0 | 22.5 | 0.13 |
| **Losers** | **-1,491.04** | **-1,317.5** | **-1,086.9** | **-230.6** | **57.5** | **115.0** | **1.04** |
| Overnight losers (7, 8, 13, 14) | -900.52 | -797.5 | -567.2 | -230.3 | 42.5 | 60.0 | 0.52 |
| Same-day losers (2, 15, 17, 19) | -590.52 | -520.0 | -519.7 | -0.3 | 15.0 | 55.0 | 0.52 |
| All 21 lots | +970.20 | +1,596.0 | +1,276.3 | +319.7 | 109.5 | 513.5 | 2.80 |
| 13 winners | +2,461.24 | +2,913.5 | +2,363.2 | +550.3 | 52.0 | 398.5 | 1.76 |

- Friction on the 21 lots: $625.78 (entry $109.5, exit $513.5, fees $2.80). That is 64% of the net +$970.20 and 39% of the gross mid move of $1,596. Mean $29.80 a lot. It matches C's "about $30".
- Exit crossing is 4.7 times entry crossing ($24.45 against $5.21 a lot). Of the exit part: structural half-spread $390.5 (mean $18.6) and net slippage of the fill against the decision bid $123.0 (mean $5.9; lot 4 alone is $110, lot 9 is -$60 in our favour).
- Delta effect for the overnight lots is rough: delta at entry times the move from the entry bar. It misses overnight delta drift. The overnight "other" (-$230.3) mixes decay, the implied-volatility change and gamma.
- Cross-check with `trade_postmortem` (complete rows of the same-day losers 2, 15, 17, 19): its move term is -185.3, -166.4, -20.6, -154.6. My delta effect is -167.9, -180.4, -14.2, -157.2. The two agree within $18 a lot.

### 6.2 The 7 stops: designed loss against overshoot

| Lot | Paid | Level (-20%) | Printed bid | Fill | Designed loss (20% of cost) | Overshoot (level minus fill) | Fees | Total |
|---|---|---|---|---|---|---|---|---|
| 2 | 8.65 | 6.92 | 6.75 | 6.80 | 173.00 | 12.00 | 0.13 | 185.13 |
| 7 | 9.00 | 7.20 | 7.00 | 7.05 | 180.00 | 15.00 | 0.13 | 195.13 |
| 8 | 7.35 | 5.88 | 5.70 | 5.70 | 147.00 | 18.00 | 0.13 | 165.13 |
| 13 | 9.90 | 7.92 | 6.75 | 7.00 | 198.00 | 92.00 | 0.13 | 290.13 |
| 14 | 7.55 | 6.04 | 4.80 | 5.05 | 151.00 | 99.00 | 0.13 | 250.13 |
| 15 | 7.85 | 6.28 | 5.95 | 5.95 | 157.00 | 33.00 | 0.13 | 190.13 |
| 19 | 9.30 | 7.44 | 7.35 | 7.35 | 186.00 | 9.00 | 0.13 | 195.13 |
| **Total** | | | | | **1,192.00** | **278.00** | **0.91** | **1,470.91** |

The designed -20% loss is 81% of the stop dollars. Overshoot is 19%, of which two thirds is the two 2-night gap exits.

---

## 7. Winners against losers on the pre-stated entry features

The list is section 0.2, written before any split was computed. All 17 comparisons are reported here, striking or not. For a yes-or-no feature the cells show "how many have it" (call, DTE 29, flip, held overnight). Test: exact two-sided permutation of the group labels over all 203,490 splits (continuous), or Fisher exact (yes or no). AUC is the chance that a random loser has a larger value than a random winner (0.5 = no separation). **n is 8 losers against 13 winners: noisy. Nothing is a finding.**

### 7.1 All 21 lots (primary)

| ID | Feature | Losers (mean / median) | Winners (mean / median) | n losers / winners | Exact p | AUC |
|---|---|---|---|---|---|---|
| X1 | call (1) vs put (0) | 4 of 8 | 7 of 13 | 8 / 13 | 1.000 | n/a |
| X2 | DTE (days) | 20.1 / 18 | 18.8 / 15 | 8 / 13 | 0.630 | 0.68 |
| X3 | DTE = 29 (vs 14-21) | 2 of 8 | 3 of 13 | 8 / 13 | 1.000 | n/a |
| X4 | abs delta | 0.302 / 0.309 | 0.299 / 0.348 | 8 / 13 | 0.930 | 0.42 |
| X5 | premium paid $/share | 8.63 / 8.82 | 7.58 / 8.2 | 8 / 13 | 0.197 | 0.65 |
| X6 | spread $/share (ask-bid) | 0.244 / 0.225 | 0.195 / 0.2 | 8 / 13 | 0.142 | 0.68 |
| X7 | spread % of mid | 2.84 / 2.71 | 2.7 / 2.95 | 8 / 13 | 0.698 | 0.53 |
| X8 | abs theta % of mid per day | 4.66 / 4.78 | 5.24 / 4.99 | 8 / 13 | 0.236 | 0.37 |
| X9 | implied vol | 0.505 / 0.499 | 0.488 / 0.491 | 8 / 13 | 0.573 | 0.58 |
| X10 | open interest (n=13) | 5,760 / 1,800 | 5,450 / 2,460 | 5 / 8 | 0.952 | 0.53 |
| X11 | volume (n=13) | 326 / 205 | 198 / 138 | 5 / 8 | 0.507 | 0.64 |
| X12 | minutes after open | 135 / 122 | 108 / 94 | 8 / 13 | 0.579 | 0.57 |
| X13 | extension from open, trade dir (%) | 2.86 / 2.48 | 1.93 / 1.73 | 8 / 13 | 0.087 | 0.71 |
| X14 | TSLA prior-15m move, trade dir (%) | 1.01 / 0.115 | 1.09 / 0.176 | 8 / 13 | 0.928 | 0.41 |
| X15 | entry rank in day | 2.12 / 2 | 2.54 / 2 | 8 / 13 | 0.630 | 0.47 |
| X16 | flip vs previous entry same day | 0 of 8 | 1 of 13 | 8 / 13 | 1.000 | n/a |
| X17 | held overnight | 4 of 8 | 2 of 13 | 8 / 13 | 0.146 | n/a |

- Smallest p: **X13 extension from the open, 0.087** (losers 2.86% on average, winners 1.93%; AUC 0.71). Next: X6 spread in dollars 0.142; X17 held overnight 0.146 (4 of 6 overnight lots lost, 4 of 15 same-day lots lost); X5 premium paid 0.197. All the others are above 0.2.
- With 17 looks and no true effect, the chance that the smallest p is 0.087 or lower is about 79% (1 - 0.913^17; the tests are not independent, so this is rough: Inferred). The Bonferroni line is p = 0.003. No comparison is close.
- Not separated at all (AUC 0.4 to 0.6): side, delta, spread as a percent of mid, implied vol, minutes after open, prior-15-minute move, entry rank in the day, flip.
- Spread in dollars and premium paid are higher for losers. They are not a risk signal. A -20% stop costs more dollars on a dearer contract, but the chance of the stop is not shown to differ. X5 is also pulled by the three cheap 12 Nov and 19 Nov winners (lots 11, 12, 21).
- X10 and X11 have 13 lots (5 losers, 8 winners). Insufficient.

### 7.2 The 15 same-day lots (secondary: 4 losers, 11 winners: noisy)

| ID | Feature | Losers (mean / median) | Winners (mean / median) | n losers / winners | Exact p | AUC |
|---|---|---|---|---|---|---|
| X1 | call (1) vs put (0) | 2 of 4 | 5 of 11 | 4 / 11 | 1.000 | n/a |
| X2 | DTE (days) | 22.2 / 22.5 | 18.8 / 15 | 4 / 11 | 0.341 | 0.69 |
| X3 | DTE = 29 (vs 14-21) | 2 of 4 | 3 of 11 | 4 / 11 | 0.560 | n/a |
| X4 | abs delta | 0.3 / 0.294 | 0.286 / 0.295 | 4 / 11 | 0.784 | 0.48 |
| X5 | premium paid $/share | 8.81 / 8.98 | 7.29 / 7.6 | 4 / 11 | 0.191 | 0.75 |
| X6 | spread $/share (ask-bid) | 0.25 / 0.275 | 0.204 / 0.25 | 4 / 11 | 0.283 | 0.72 |
| X7 | spread % of mid | 2.86 / 2.98 | 2.89 / 3.05 | 4 / 11 | 0.932 | 0.48 |
| X8 | abs theta % of mid per day | 4.31 / 4.2 | 5.43 / 5.49 | 4 / 11 | 0.116 | 0.25 |
| X9 | implied vol | 0.497 / 0.494 | 0.495 / 0.509 | 4 / 11 | 0.969 | 0.52 |
| X10 | open interest (n=13) | 8,810 / 8,010 | 6,060 / 3,590 | 3 / 7 | 0.733 | 0.67 |
| X11 | volume (n=13) | 430 / 205 | 214 / 139 | 3 / 7 | 0.325 | 0.67 |
| X12 | minutes after open | 112 / 122 | 108 / 94 | 4 / 11 | 0.949 | 0.52 |
| X13 | extension from open, trade dir (%) | 2.34 / 2.44 | 1.83 / 1.39 | 4 / 11 | 0.443 | 0.61 |
| X14 | TSLA prior-15m move, trade dir (%) | 0.549 / 0.115 | 1.3 / 0.291 | 4 / 11 | 0.532 | 0.32 |
| X15 | entry rank in day | 2.75 / 2.5 | 2.73 / 2 | 4 / 11 | 1.000 | 0.55 |
| X16 | flip vs previous entry same day | 0 of 4 | 1 of 11 | 4 / 11 | 1.000 | n/a |
| X17 | held overnight | 0 of 4 | 0 of 11 | 4 / 11 | 1.000 | n/a |

- Direction of the effect only. X13 extension: AUC 0.61, p 0.443. X5 premium: AUC 0.75, p 0.191. X8 decay rate: losers lower (AUC 0.25, p 0.116). Nothing is near 0.05. With 4 losers, nothing could be.
- **Selection caution.** Before 19 Nov a lot was "same-day" if its target or stop fired the same day. That is chosen by outcome. Only the 7 lots of 19 Nov are same-day by rule. The same-day set here is therefore biased toward quick winners.

### 7.3 Added after looking (NOT pre-stated; labelled so)

| Cut | Where it came from | Result | Reading |
|---|---|---|---|
| Extension at least 2.0% (trade direction) | The threshold is C's (M11), itself chosen after looking | All 21: losers 7 of 8, winners 5 of 13, Fisher p 0.067. Net in the cut -$668.57 (12 lots), outside +$1,638.77 (9 lots). Same-day only: 3 of 4 against 4 of 11, p 0.282, net in the cut +$7.09 (7 lots). | Double-looked. The all-lots result comes from the overnight lots 7, 8, 13, 14 (4 of the 7 losers in the cut). Under the same-day set the cut is worth about $0. |
| Extension at least 3.0% | My own round number, chosen after seeing the 2% result | All 21: losers 3 of 8, winners 4 of 13, p 1.000. Net in the cut -$67.92 (7 lots). Same-day only: 1 of 4 against 3 of 11, p 1.000, net in the cut +$67.48 (4 lots). | A 3% cap would have gained $68 on all 21 lots and lost $67 on the same-day lots. About zero either way. |
| TSLA against the side by 0.15% or more at the earlier of +30 min and the exit | The rule-2 line, applied to all lots | All 21: losers 2 of 8, winners 3 of 13, p 1.000 (the 3 winners are lots 6, 9, 11). Same-day only: 2 of 4 against 1 of 11, p 0.154. | A wrong first 30 minutes did not predict a loss across all lots. Overnight lots are decided overnight. |

### 7.4 Outcome-type variables (descriptive only; they are known after entry, so they are not predictors)

| Variable | All 21: losers median / winners median | Same-day 15: losers median / winners median |
|---|---|---|
| TSLA with the side, +15 min | +0.14% / +0.35% (AUC 0.30) | -0.55% / +0.36% (AUC 0.14) |
| TSLA with the side, +30 min | -0.04% / +0.59% (AUC 0.24) | -0.67% / +0.68% (AUC 0.09) |
| TSLA with the side, +60 min | -0.20% / +0.58% (AUC 0.21) | -0.50% / +0.62% (AUC 0.02) |
| Worst move against the side in the first 30 min (bar lows and highs) | -0.49% / -0.29% (AUC 0.41) | -1.06% / -0.28% (AUC 0.23) |
| Peak fresh bid, % of paid | +6.2% / +25.0% (by construction) | +5.0% / +17.8% (by construction) |
| Worst fresh bid, % of paid | -28.8% / -6.0% (by construction) | -21.5% / -5.6% (by construction) |

For the same-day lots TSLA's first 30 to 60 minutes nearly sorts the two groups (loser AUC 0.02 to 0.14). That is what a stop and a target do: they fire on that move. It says the outcome of a same-day lot is decided by TSLA's early path. It does not say the entry could have known that path. Counts: 4 against 11. Noisy.

---

## 8. Fix candidates, by cause

Columns: **Dead family?** = the family in `docs/audit/research/dead-families.json` (and `DEAD_FAMILY_MATCH` in `src/tbot/shadow_learning/rules/vocabulary.py`). A rule in a dead family needs a `stated_reason`. **Paper or shadow?** = "paper" needs the operator's word, one setting at a time (CLAUDE.md section 5, SHADOW-DAILY-TUNING). "Shadow" needs no word. Market hours (09:30 to 16:00 ET) are research only, so every build is for tonight or later. **Credence** = my chance (Opinion) that the change raises expected paper P&L. All are low because the sample is 21 lots.

| ID | Cause ($) | Candidate | Dead family? | Paper or shadow? | Exact forward test | Credence |
|---|---|---|---|---|---|---|
| F1 | Overnight gap (-$900.52) | **Keep `long_term_same_day_only` true** (the 19 Nov change). Do not reopen a carry rule. | Hold limits sit in `exit_tuning_on_current_entries`. The file `rules/seed/long_term@overnight.json` carries a `stated_reason`, so it may be registered. | Paper change already live since 19 Nov (his 18 Nov 22:50 ET words, as CLAUDE.md records). | Nightly loop: control `long_term@base` (same-day) against observed `long_term@overnight`, replay on the recorded book. The operator registers the seeds (`python scripts/rule_loop.py register <file>`) and installs the nightly runner (EOD review, row 9: not installed). Judge by the loop's own floors: under 30 exposure sessions is "insufficient". Live check: every lot is same-day from now on, so count the 15:40 sales and their fills. | 50% that same-day beats overnight in expectation. It removed the 4 big losses and the 2 big wins together (net +$285, n=6). 95% that it lowers the worst loss. |
| F2 | Overnight gap | A carry filter ("carry only if X at 15:40") | `direction_filters_on_tape` (night-before call 54.8% against 54.65% always-up, ledger) | Shadow | None to build. At 15:40 the 4 overnight losers were right (+0.2% to +1.3%) and the 2 overnight winners were flat. Bid gain at 15:40: losers +1.5%, 0.0%, -0.7%, -4.0%; winners -1.6%, -2.2%. No variable separates them (n = 4 against 2). | 3% |
| F3 | Wrong direction (-$385.26) | **Extension cap**: skip a side once TSLA has moved 3% from the open in that direction. | `direction_filters_on_tape` (`move_from_open_pct`). Needs a `stated_reason`. The family's own reopen line is a new data tier, so the reason is weak. | Shadow first. Paper needs his word. | Pre-register NOW, before more data: cap 3.0%. (a) Re-cut the `long_term_prediction` what-if rows by extension bucket (under 2%, 2% to 3%, 3% and over), one row per independent 1-hour window, in the nightly report. (b) Loop rule `long_term@ext3`: `entry.conditions` = `move_from_open_pct` >= -3.0 and <= 3.0 (both on the grid; the format allows up to three conditions; not run through the validator). Pass line: the arm beats the control by more than $20 a trade over at least 30 independent windows, with at least 30 in the 3%-and-over bucket. In sample (7.3) the cap is worth about $0. | 8% |
| F4 | Wrong direction | Entry confirmation ("not before minute N", or the reading must persist) | `time_of_day_alone` if `minute_of_day` is the only condition | Shadow | C-M3: entries in the first hour have the best what-if mean (hour 09: n=8, +$131). A later start would remove the best hour. Lot 15 was a minute-3 entry; lots 3 and 5 were minute-2 and minute-5 entries that won. Not recommended. If tried: loop rule with `minute_of_day` >= 15 and a stated reason; same pass line as F3. | 5% |
| F5 | Wrong direction, late reversal | Faster exit on a fast adverse move, or a peak give-back rung | `exit_tuning_on_current_entries` (hold limits, give-back, trend exits) | Shadow (tables exist) | `long_term_giveback_shadow` (14 rows, 7 fired) and `long_term_trend_shadow` (12 rows) already record it. Seven of 8 losers peaked at +3.7% to +12.1%, so a small give-back gate would have fired on them. It also cuts winners (C-M9: 5 of 7 fired lots were winners that lost $793 in total). Pass line: 30 lots with a fired rung, paired, same entries. | 10% |
| F6 | Cost (-$20.13; friction $625.78 over all 21 lots) | Report friction per lot and the break-even win rate each night. No contract-choice rule. | `passive_limit_orders` for any cheaper-exit idea (not expressible) | Record only | Spread in dollars and as a percent of mid do not separate losers from winners (7.1). A nightly line "friction per lot, share of gross mid move" costs nothing and needs no word. | n/a (a report) |
| F7 | Cost (the hand sale of lot 17) | Show the bid-based gain and the distance to the +15% target on the positions panel (C13) | No | Display only; no word | Look at the panel on the next lot. | 15% that it changes a hand sale |
| F8 | Stop overshoot (-$278; $54 of it on three same-day stops) | Let the held read pass the 30-second timeout pause (the plan's N23 P2, Q11) | No | Paper exit path: his word (already Q11) | Share of "held lot, no fresh chain quote" cycles that get a usable read. Target at least 60% (C's line, C1). On 19 Nov it was 5 of 30. Also the 17 Nov blind stop on lot 14 (about $95) is the type of loss this removes, but every lot is now same-day. | 25% |
| F9 | Late reversal (-$185.13) | None. One lot, the stop worked as designed (-$173 designed + $12 overshoot). | n/a | n/a | n/a | n/a |
| F10 | All | Re-run this autopsy offline every night from the stored bars and snapshots, until 30 same-day losers exist | No | Record only. A script under `scripts/`, because `tests/test_nothing_reads_the_position_price_snapshot.py` bans reading that table from `src/` (C-refute E1). | Scripts: section 12. | n/a |

**Do not build** (credence under 5% and a dead family, or negative in sample): a wider stop or target; a trend exit on the loss side (C-M9: 6 of 8 loss-side fires, 4 later recovered); acting on a 5-second tick (C-M5: net -$135 over the 7 stops); a time-of-day cutoff; a vwap or range filter.

**Opinion (credence 70%).** The largest recurring cost is not a loser cause. It is friction: $625.78, 64% of the net, $29.80 a lot, about 25% of a +15% target on an $8 contract. It hits every trade, and no listed fix lowers it (passive orders are a dead family). C-M1 puts the break-even win rate near 61% (Inferred). TSLA moved with the side in 57% of lots at +30 minutes and 67% at +60 minutes (Measured, n=21). That leaves little margin for the loser causes above.

---

## 9. Top 3 fix candidates (one line each)

1. **F1: keep the same-day rule live and measure it forward against `long_term@overnight` in the nightly loop.** It removes the 60% cause (-$900.52 on 4 lots becomes about +$39 at a 15:40 sale) and gives up $620 of overnight winners; net +$285 on n=6, insufficient. The paper change is already live; the test needs the operator to register the seeds and install the runner.
2. **F3: pre-register a 3% extension cap as a shadow arm on the what-if rows and as loop rule `long_term@ext3`.** It aims at the wrong-direction cause (-$385.26, lots 15 and 19) but the in-sample value under the same-day regime is about $0 (7.3), the family is dead (needs a stated reason) and credence is 8%; it is the only entry feature with any signal (X13, p 0.087, noisy).
3. **F8: let the held read pass the timeout-only pause (N23 P2, Q11)** to cut stop overshoot (-$54 on three same-day stops) and the blind-stop type of loss (about $95 on lot 14); needs his word; small dollars, but the only candidate that is plumbing, not a bet on direction.

---

## 10. Not verified

1. **The cause rules were written after I had read C and C-refute.** The blind is not perfect. The lines (0.15%, 30 minutes, half the loss, 15:45) are judgement calls. Lot 17 sits 0.004 points from the rule-2 line. Change one line and a lot can move class.
2. **Exit mids come from the snapshot of the decision cycle**, not from the fill moment. Fills came 10 to 33 s after the decision. Lot 18's snapshot is 119 s old. My crossing costs equal `trade_postmortem` on its 12 complete rows, which suggests the same timing noise, not a different truth.
3. **Peak and worst bids use fresh bids only.** Fresh points per lot run from 22 (lot 3) to 2,296 (lot 7). Lots 3, 4, 5, 17 and 19 have 22 to 41 points. There are no 5-second ticks for 11 Nov and 13 Nov, and only 5 for 18 Nov. A peak or low between points is missed.
4. **The delta effect is first order** (delta at entry times TSLA's move). It ignores gamma and delta drift. For the 2-night lots (13, 14) and the open-gap lots the split between "TSLA" and "other" is rough.
5. **TSLA is the Webull 1-minute bar close, not the bot's own spot.** They differ by up to $0.44 at an entry (lot 18). The bar store has no bars before 09:30, so for exits sent before the first bar of a day closed (lots 9, 13, 14) I used `trade_postmortem.spot_out`, the bot's own spot.
6. **The overnight counterfactual** uses the printed bid with no concession. Real flatten sales on 19 Nov filled $0.03 and $0.15 under the printed bid (n=2). Subtract about $3 to $15 a lot. The CLAUDE.md 20-day replay says overnight against same-day has no stable sign. I did not re-run it.
7. **Implied-volatility moves for lots 7, 8, 13, 14** come from `trade_postmortem` rows with status `partial`. I did not check how those rows pick the exit book.
8. **No multiple-comparison correction.** 17 pre-stated comparisons, plus three added after looking (7.3), plus the outcome-type table. Every p is descriptive.
9. **Same-day by outcome.** Before 19 Nov a lot left the same day because a target or stop fired. Only 7 lots (19 Nov) are same-day by rule. Statistics on the same-day set (7.2, 7.3, 6.1) are biased toward quick winners.
10. **Paper fills are not real fills.** Entry fills averaged $5.48 better than paying the ask (Inferred from $5.21 over mid against a $10.69 half-spread). Stop fills were at or above the printed bid in 7 of 7. Real-money behaviour is not measured.
11. **The rule format.** I did not run the validator on a `long_term@ext3` file. That conditions combine with AND, and that two conditions on one feature are allowed, is my reading of `schema.py` (it says "up to three"). I read `rules/seed/*.json`, `vocabulary.py` and `schema.py` for this; they were not in the task list.
12. **What-if grades may change.** The EOD review says 78.7% of `long_term` what-if exit bids on 19 Nov are carried copies of old rows (N22 fixes the readers). My F3 and F4 tests grade on those rows until N22 lands.
13. **The 17 Nov blind-stop claim for lot 14** reads the 5-second ticks (6.00 at 09:30:51, low 5.65). I did not replay the exit code on them. HELD-WATCH-ACT was not live that day.
14. **Quotes of his words** are not used here. I checked no transcript.
15. I read the research ledger by search (`long_term` rows, LL4 to LL6, LL22, LL26, LL30 to LL32), not in full.

---

## 11. Facts I checked against C and C-refute

| Fact | C or C-refute | Mine |
|---|---|---|
| 21 trips, 13 wins, net +$970.20 | same | same |
| 7 stops, -$1,470.91 | same | same |
| Stop overshoot $278 | C-refute "about $278 at best" | $278.00 |
| Overnight six: -$280.80, replay +$4.40 | C-M4 | -$280.80; +$4.22 (first fresh bid at or after 15:40, minus fees) |
| Overnight losers at a 15:40 sale | C-M4: -$900.52 became +$39.60 | -$900.52 becomes +$39.48 |
| Spread, entry / exit | C-M12 at the fill: $0.214 / $0.386 a share | mine at the decision cycle: $0.214 / $0.372 a share (exit half-spread $18.6 a lot) |
| Friction about $30 a lot | C-M12 | $29.80 |
| Direction right at 15:40 for the 4 overnight losers | C-M2 | +1.33%, +1.23%, +0.51%, +0.20% |

---

## 12. Reproduction

Scripts are in `/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/autopsyA/` (a reboot can clear that folder). They open the ledger with `mode=ro`.

| Script | What it does |
|---|---|
| `common.py`, `lib.py` | read-only connection; bar-store loader and "last closed bar" rule |
| `build1.py` | fills to 21 trips with order meta (`trips_raw.json`) |
| `master.py` | the per-trade dataset (`master.json`): prediction row, reading, TSLA moves, paths, exit, accounting |
| `acct.py`, `exitcost.py`, `cf.py` | additive accounting; exit cost split; overnight 15:40 counterfactual |
| `compare.py` | the 17 pre-stated comparisons (exact permutation, Fisher, AUC) |
| `outcome.py`, `trace.py` | outcome-type descriptives and post-hoc cuts; bid and TSLA traces of the same-day losers |

