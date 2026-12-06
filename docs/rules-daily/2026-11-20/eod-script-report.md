# End-of-day review, Fri 20 Nov 2026

Generated 21:13 ET, 0 rows still open (rows from the last hour resolve after the close, so an early run is not final). Read-only: no value was set and no row written.

## 1. Data quality first

- Coverage: 362 of 390 session minutes have a book snapshot (93%); 367 snapshots.
- Capability level in the session: L0 1 min, L3 389 min (L3 is the normal level here).
- Cycles with an R9 (quote too old) row: 21 in the usable part (21 in the whole session); cycles over the ingest budget: 23 in the usable part (23 in the whole session).
- Left out of every count below (rows, cycles, samples and the funnel: those decided or graded in the excluded minutes): 30 of 390 session minutes left out (28 with no book snapshot, 2 at capability L0-L2, 0 inside a degraded window; an overlap is counted once). Usable: 360 of 390 minutes (92%).
- Tuning lines are written: at least 50% of the session is usable. The excluded minutes stay out of every count (CLAUDE.md section 5: periods when the system was degraded are excluded).

## 2. What each strategy did

Independent count = non-overlapping hold windows (`independent_rows`). A raw sum of overlapping rows overstates and is shown only as such. A shadow strategy's day is used whatever the number of trades and carries a noise label (the operator, 18 Nov 2026: no 30-trade limit for shadow). Paper (`long_term`) keeps the 30-trade floor word "insufficient".

Paper (real orders, after fees, from the post-mortem record):
- long_term TSLA261218P00330000: net $134.87 (complete)
- long_term TSLA270115P00300000: net $134.87 (complete)
- long_term TSLA261218P00300000: net $89.87 (complete)
- long_term TSLA261204P00335000: net $59.86 (complete)
- long_term TSLA261218P00300000: net $99.87 (complete)
- long_term TSLA261218P00310000: net $49.87 (unavailable)
- long_term TSLA261218P00305000: net $129.86 (complete)
- long_term TSLA261218P00290000: net $69.87 (complete)

| Strategy | Kind | Stream | Rows | Contracts | Independent n | Wins | Net (independent) | Raw net (overlapping, overstates) | Unknown | Open | Left out (excluded window) | Sample |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| long_term | what_if | long_term proposals | 311 | 28 | 6 | 5 | $410.00 | $17,347.00 over 311 graded (241 W, 70 L) | 0 | 0 | 5 | insufficient |
| macd_cross_inverted_below_bar | what_if | macd_cross_inverted_below_bar | 1 | 1 | 1 | 1 | $105.00 | $105.00 over 1 graded (1 W, 0 L) | 0 | 0 | 0 | insufficient |
| macd_rsi | shadow | macd_rsi | 1 | 1 | 1 | 0 | -$15.00 | -$15.00 over 1 graded (0 W, 1 L) | 0 | 0 | 0 | noisy |
| mean_reversion_below_bar | what_if | mean_reversion_below_bar | 88 | 20 | 6 | 0 | -$162.00 | -$1,638.00 over 88 graded (10 W, 78 L) | 0 | 0 | 3 | insufficient |
| mean_reversion_inverted_below_bar | what_if | mean_reversion_inverted_below_bar | 13 | 9 | 3 | 3 | $442.00 | $798.00 over 13 graded (10 W, 3 L) | 0 | 0 | 0 | insufficient |
| opening_drive | what_if | opening_drive_confidence_refused | 14 | 13 | 3 | 2 | $113.00 | $1,546.00 over 14 graded (11 W, 3 L) | 0 | 0 | 0 | noisy |

**Trades by kind** (the dashboard's Trades view, one builder for page and file):
- opening_drive / what_if: 14 rows, 13 contracts, 3 independent trades, 2 wins, net $113.00 (noisy); unknown 0, open 0, left out as degraded 0
  - right: TSLA261123P00360000 $385.00 at 10:39 (CONFIDENCE_BELOW_THRESHOLD, 1 row(s))
  - right: TSLA261123P00355000 $325.00 at 11:24 (CONFIDENCE_BELOW_THRESHOLD, 1 row(s))
  - wrong: TSLA261125C00400000 -$68.00 at 10:03 (CONFIDENCE_BELOW_THRESHOLD, 1 row(s))
  - wrong: TSLA261123C00392500 -$43.00 at 10:09 (CONFIDENCE_BELOW_THRESHOLD, 1 row(s))
- macd_rsi / shadow: 1 rows, 1 contracts, 1 independent trades, 0 wins, net -$15.00 (noisy); unknown 0, open 0, left out as degraded 0
  - wrong: TSLA261127C00390000 -$15.00 at 12:12 (loss, 1 row(s))
- macd_rsi / blocked: 6 signals stopped before a priced row, of 6 signals in 77 bars (no dollars: underlying move)
  - stopped: call at 15:40: blocked:the desk did not reach the proposer this cycle (L3)
  - stopped: TSLA261127C00390000 at 12:10: no-contract (min_dte 5: no contract: 0 left after the cost gate (13 reached it; lowest friction $6.00 vs the $3.00 the gate admits); candidates if lifted alone: cost gate 13 (lowest friction $6.00 vs the $3.00 the gate admits), lab budget 1 (cheapest $1,945 vs $687.56); left: window 1244, not rich 1244, decay 1243, calls 625, fresh 625, delta 219, liquid 48, budget 13, offer 13, cost 0)
  - stopped: call at 11:50: no-contract (min_dte 5: no contract: 0 left after the cost gate (15 reached it; lowest friction $6.00 vs the $3.00 the gate admits); candidates if lifted alone: cost gate 15 (lowest friction $6.00 vs the $3.00 the gate admits); left: window 1222, not rich 1222, decay 1210, calls 603, fresh 603, delta 219, liquid 48, budget 15, offer 15, cost 0)
- long_term / paper: 8 rows, 7 contracts, 8 independent trades, 8 wins, net $768.94 (insufficient); unknown 0, open 0, left out as degraded 0
  - right: TSLA261218P00330000 $134.87 at 10:24 (long_term_target, 1 row(s))
  - right: TSLA270115P00300000 $134.87 at 11:42 (long_term_target, 1 row(s))
- long_term / what_if: 316 rows, 28 contracts, 6 independent trades, 5 wins, net $410.00 (insufficient); unknown 0, open 0, left out as degraded 0
  - right: TSLA261204P00340000 $315.00 at 11:12 (R15;R14, 1 row(s))
  - right: TSLA261218P00325000 $230.00 at 11:13 (R15;R14, 3 row(s))
  - wrong: TSLA261218P00305000 -$80.00 at 12:57 (R15;R14, 3 row(s))
  - wrong: TSLA261218P00315000 -$45.00 at 13:09 (R15;R14, 6 row(s))
- signal_desk / what_if: 105 rows, 29 contracts, 6 independent trades, 1 wins, net -$25.00 (noisy); unknown 0, open 0, left out as degraded 0
  - right: TSLA261123P00360000 $366.00 at 10:05 (BELOW_SHADOW_BAR, 1 row(s))
  - right: TSLA261123P00347500 $215.00 at 14:57 (BELOW_SHADOW_BAR, 1 row(s))
  - wrong: TSLA261123C00370000 -$80.00 at 11:38 (BELOW_SHADOW_BAR, 2 row(s))
  - wrong: TSLA261127C00360000 -$60.00 at 14:45 (BELOW_SHADOW_BAR, 1 row(s))
- writer ceiling, opening_drive confidence refusals: 14 of 400 rows
- writer ceiling, signal_desk what-if rows (below the shadow bar): 105 of 400 rows
- desk readings: 734 over 341 cycles; highest confidence 0.707 (mean_reversion); readings are not trades

The Trades view leaves out only the degraded windows, by the time each row's outcome landed (the dashboard's own rule); the stream table above also leaves out minutes at capability L0-L2 and with no book snapshot and rows decided inside a window, so its row counts can be lower for the same stream.

## 3. Why it did not trade (the funnel)

The first stage that stopped each cycle, in the code's order. Cycles are those in the usable part of the session with at least one `rejection` row. A note of 400 characters that lost its end is "unknown, text clipped" and is not guessed at. A rule is the sole blocker only when no other rule failed with it.

**opening_drive**: 361 cycles. Stages: unknown, text clipped 259; refused_confidence 64; no_note 28; no_signal 10. Read from the note: 74; not readable: 287.

**long_term**: 361 cycles. Stages: proposed 313; no_note 38; no_contract 10. Read from the note: 323; not readable: 38.
  - Risk rules, from 286 prediction rows: failed R14 215, R15 242, R21 75, R6 190, R9 21; sole blocker: R15 12, R6 36, R9 6.

**signal_desk**: 361 cycles. Stages: below_bar 336; no_note 20; no_signal 5. Read from the note: 341; not readable: 20.
  - Desk readings: macd_cross:below_bar 31, macd_cross_inverted:below_bar 31, mean_reversion:below_bar 331, mean_reversion_inverted:below_bar 331.

**macd_rsi**: 70 cycles. Stages: no-signal 65; no-contract 4; blocked:the desk did not reach the proposer this cycle (L3) 1. Read from the note: 70; not readable: 0.

Risk-rule rows with no strategy recorded (the `rejection` table has no strategy column): failed R14 215, R15 242, R21 75, R6 190, R9 21; sole blocker per contract and cycle: R15 12, R6 36, R9 6.

## 4. Opportunities in the day's data

Bar source: webull (one source, final bars only).

### 4a. Causal triggers (bars through minute t only; only these can become a rule)

Counts: drive_state 5, flip 16, impulse 11, leg30 8.
- 09:30 ET drive_state down at 366.16 (-1.10% from the open)
- 09:35 ET impulse up at 368.87 (+0.74% in 5 min)
- 09:35 ET flip up at 368.87 (reversal of 0.6% confirmed)
- 09:37 ET drive_state down at 368.55 (-0.45% from the open)
- 09:40 ET flip down at 367.40 (reversal of 0.6% confirmed)
- 09:47 ET flip up at 370.21 (reversal of 0.6% confirmed)
- 09:50 ET drive_state down at 369.17 (-0.28% from the open)
- 09:54 ET drive_state up at 371.37 (+0.31% from the open)
- 10:00 ET leg30 up at 372.94 (+1.85% in 30 min)
- 10:09 ET impulse down at 370.68 (-0.53% in 5 min)
- 10:09 ET flip down at 370.68 (reversal of 0.6% confirmed)
- 10:12 ET drive_state down at 369.58 (-0.17% from the open)

### 4b. Hindsight legs (a ceiling on what existed: NOT A RULE)

The pivots of a zig-zag are known only afterwards. Contract = an approximate re-pick from ONE recorded book snapshot (not the bot's picker); P&L = bid at the leg's end minus ask at entry, times 100, before fees. A hindsight upper bound.

| Leg (ET) | Move | Label | Pick | Ask | P&L at leg end | Note |
|---|---|---|---|---|---|---|
| 10:49-12:04 | -3.43% | hindsight, not a rule | short: TSLA261127P00360000 | $9.25 | $600.00 |  |
| 10:49-12:04 | -3.43% | hindsight, not a rule | long_term: TSLA261211P00335000 | $9.50 | $300.00 |  |
| 09:59-10:27 | -3.11% | hindsight, not a rule | short: TSLA261127P00360000 | $5.85 | $415.00 |  |
| 09:59-10:27 | -3.11% | hindsight, not a rule | long_term: TSLA261211P00345000 | $9.05 | $290.00 |  |
| 13:55-14:34 | -1.63% | hindsight, not a rule | short: TSLA261127P00350000 | $10.50 | $225.00 |  |
| 13:55-14:34 | -1.63% | hindsight, not a rule | long_term: TSLA261204P00330000 | $8.95 | $130.00 |  |
| 09:40-09:59 | +1.52% | hindsight, not a rule | short: TSLA261204C00370000 | $15.70 | $135.00 |  |
| 09:40-09:59 | +1.52% | hindsight, not a rule | long_term: TSLA261218C00400000 | $9.60 | $85.00 |  |
| 14:56-15:35 | -1.36% | hindsight, not a rule | short: TSLA261218P00335000 | $17.25 | $120.00 |  |
| 14:56-15:35 | -1.36% | hindsight, not a rule | long_term: TSLA261204P00322500 | $8.50 | $75.00 |  |

## 5. Tuning lines for tomorrow (one per shadow strategy, every day, code arithmetic, no model)

- settings: the code defaults under 176 row(s) of the local settings cache; the Postgres mirror and any TBOT_* environment line were not read
1. [opening_drive] KEEP, no setting changes. Sample: n=0 independent, 0 wins, net $0.00: one day, no trades yet. Left out of the day: 30 of 390 session minutes left out (28 with no book snapshot, 2 at capability L0-L2, 0 inside a degraded window; an overlap is counted once), and 0 prediction row(s) of this strategy. Evidence: 361 cycles stopped at unknown, text clipped 259, refused_confidence 64, no_note 28; would-be trades: n=3 independent, 2 wins, net $113.00: one day, noisy. Why: most of its fires were stopped by the confidence gate, which is not tunable here, so a lower move threshold would fire more and still be stopped at that gate. Judge: tomorrow's own trades after the change, on the same grading. Retire rule: none, nothing changed. This review sets nothing.
2. [macd_rsi] TIGHTEN one step: `macd_rsi_rsi_low` from 45.0 to 44.3 (grid: 2% of its BOUNDS range 10 to 45; a step is never more than 10% of the value). Sample: n=1 independent, 0 wins, net -$15.00: one day, noisy. Left out of the day: 30 of 390 session minutes left out (28 with no book snapshot, 2 at capability L0-L2, 0 inside a degraded window; an overlap is counted once), and 0 prediction row(s) of this strategy. Evidence: 70 cycles stopped at no-signal 65, no-contract 4, blocked:the desk did not reach the proposer this cycle (L3) 1. Why: its losses were calls; a lower RSI line asks for a deeper dip. Judge: tomorrow's own trades after the change, on the same grading. Retire rule: revert the row if tomorrow's independent net is below zero. The operator sets it with config_sync --set after the close. This review sets nothing.
3. [signal_desk] KEEP, no setting changes. Sample: n=0 independent, 0 wins, net $0.00: one day, no trades yet. Left out of the day: 30 of 390 session minutes left out (28 with no book snapshot, 2 at capability L0-L2, 0 inside a degraded window; an overlap is counted once), and 0 prediction row(s) of this strategy. Evidence: 361 cycles stopped at below_bar 336, no_note 20, no_signal 5. Why: every view stayed under the act bar (0.33) and, under live money, the chart cap holds a chart-carried view to 0.264 (0.8 x the bar), so no step of a desk setting can lift one over it; that needs a code change (a shadow-only act threshold), not a setting. Judge: tomorrow's own trades after the change, on the same grading. Retire rule: none, nothing changed. This review sets nothing.

Rules of this step: shadow settings only (never a `long_term_*` key, a risk rule, `learning_act_threshold`, `chart_cap`, a prod-pinned or never-loosened key); one line and one change per strategy per evening; a step is 2% of the key's BOUNDS range, from the value the bot runs on; each change is judged only on trades after its version bump; a failed shadow strategy is switched off by its `<strategy>_enabled` row and never deleted. The operator (18 Nov 2026): "it have to do it daily with what it got", so no trade count blocks a line; the noise label says how much to trust it. Degraded windows are left out of the sample and each line says how much; only a day with under half of its minutes usable gives facts only.

### Paper (needs your word)

- [long_term] paper: needs your word. Today: 8 closed trade(s), net $768.94; its proposals failed R14 215, R15 242, R21 75, R6 190, R9 21; sole blocker R15 12, R6 36, R9 6. This review names no setting and no value for a paper strategy and sets nothing.

### Earlier changes, judged on trades after each

No change was recorded in an earlier report.

## 6. Changes record (read by the next review)

<!-- changes:begin -->
```json
[]
```
<!-- changes:end -->

Not claimed: any edge. A what-if loss is a check on a hypothesis, not a measurement of a strategy.
