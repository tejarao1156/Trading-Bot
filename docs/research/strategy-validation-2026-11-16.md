# Strategy validation report — 16 Nov 2026

Research only. No code, setting or live process was changed.
All numbers come from the live ledger (`~/.trading-bot/tbot.sqlite3`, read-only),
the live config loader (`tbot.config.load_config`), the live API on port 8787,
and `logs/tbot.err.log`. Checked 19:50-20:00 ET on 16 Nov 2026.

This report corrects three statements in
`docs/audit/PLAN-2026-11-16-fixes-and-enhancements.md`. See section 7.

## 1. The short answer

| # | Finding | Evidence |
|---|---|---|
| 1 | The three shadow strategies cannot place an order. This is a setting, not a fault. | Boot line 10:55:37 ET: `opening_drive_mode='shadow'`, `macd_rsi_mode='shadow'`, `signal_desk_mode='shadow'`, `long_term_mode='act'`. "every other listed strategy is shadow-tier (never ordered)". |
| 2 | The option chain fails in most minutes of the session. This blocks all four strategies, shadow grading and learning. | 16 Nov in session: 39 good chain cycles, 348 refused. Capability level: 316 cycles at L2 (no opening allowed), 68 at L3. |
| 3 | The chain failure became much worse on 10 Nov. | Webull read timeouts in session: 26-38 a day up to 6 Nov, 76 on 9 Nov, then 327, 242, 272, 340, 428. |
| 4 | The learning chain has never started. | Every proposal ever recorded is `insufficient` (22 of 22). No candidate rows. No auto-promotion rows. |
| 5 | `long_term` is the only strategy with a positive record. The sample is small. | 12 closed trades, 9 wins, net +$1,608.37. Floor is 30 trades. |
| 6 | `opening_drive` lost money when it traded for real. | 63 real trades, 15 wins (24%), net -$758.20. |

## 2. What "shadow" means in this application

A strategy has a tier. The tier is one settings row for each strategy.

| Strategy | Mode row | Tier | Can it order? |
|---|---|---|---|
| `long_term` | `long_term_mode='act'` | paper | Yes |
| `opening_drive` | `opening_drive_mode='shadow'` | shadow | No |
| `macd_rsi` | `macd_rsi_mode='shadow'` | shadow | No |
| `signal_desk` | `signal_desk_mode='shadow'` | shadow | No |

A shadow strategy only writes a row to `shadow_prediction` when its signal fires
and a contract can be priced. The bot then grades that row later.
So "no trades" from the shadow strategies is the expected result of the tier.
The real problem is different: they also write almost no shadow rows.

The fourth shadow item is the VRP shadow arm (premium selling, record only).
It has its own fault. See section 4.5.

## 3. The main blocker: the option chain

### 3.1 What happens

1. Each minute the bot asks Webull for about 313 option quotes, 20 symbols a request.
2. The read timeout is 3.0 s. The whole fetch has a 10 s budget (`BUDGET_S`, `src/tbot/data/webull_chain.py:170`).
3. In session, some requests time out. Each timeout loses 20 symbols and 3 s of budget.
4. The bot then has less than 90% of the hot band. It refuses the whole cycle.
5. The cycle log shows `L2  chain 0  cand 0  errors 1`. L2 forbids all new positions.

Log sample, 16 Nov 11:00:44 ET:
`webull quotes: snapshot failed for 20 symbol(s) (... Read timed out. (read timeout=3.0))`
then `hot coverage 19% (60/313) below the 90% floor (100/313 ... dispatched)`.

### 3.2 Measured, by day (09:30-16:00 ET)

| Day | Webull timeouts | L2 cycles | L3 cycles |
|---|---|---|---|
| 28 Oct | 26 | 0 | 388 |
| 3 Nov | 28 | 172 | 213 |
| 4 Nov | 29 | 95 | 287 |
| 5 Nov | 38 | 28 | 360 |
| 6 Nov | 37 | 130 | 257 |
| 9 Nov | 76 | 71 | 316 |
| 10 Nov | 327 | 321 | 64 |
| 11 Nov | 242 | 230 | 157 |
| 12 Nov | 272 | 257 | 130 |
| 13 Nov | 340 | 329 | 59 |
| 16 Nov | 428 | 316 | 68 |

The failure is not only at the open. On 16 Nov it was 42 to 58 refused cycles in every hour.

### 3.3 Probable cause

Webull answers more slowly since about 10 Nov.

| Measure | 5 Nov | 13 Nov | 16 Nov |
|---|---|---|---|
| Stock-bar request, median | 302 ms | 394 ms | 363 ms |
| Stock-bar request, 90th percentile | 413 ms | 858 ms | 868 ms |
| Good chain fetch, average time | 7.2 s | 10.9 s | — |

A good fetch now takes about as long as the full 10 s budget. One timeout breaks the cycle.
Not proven: why Webull is slower. No commit on 9-10 Nov changed the chain fetch
(`git log` on `src/tbot/data/`). The cause can be the vendor or the network.

### 3.4 Effect on each strategy

| Strategy | Effect |
|---|---|
| `long_term` | Can open only in the 60-130 good minutes a day. It still traded on 16 Nov at 13:57 and 14:58 ET. |
| `macd_rsi` | 12 signals since 19 Oct. 8 were lost to L2/L3. A signal is valid for one 5-minute bar only, so one bad minute loses it. |
| `opening_drive` | Its shadow rows need a priced contract. Few minutes have one. |
| `signal_desk` | Same. Also no chain means no GEX reading for its `negative_gamma` signal. |
| Learning | No shadow rows means no samples, so no proposal reaches the 20-trade floor. |

## 4. Each strategy

### 4.1 long_term (paper, trades for real)

| Item | Value |
|---|---|
| Closed trades | 12 (4-12 Nov) |
| Wins / losses | 9 / 3 |
| Net | +$1,608.37 |
| Average win / loss | +$239 / -$182 |
| Calls / puts | 10 calls (7 wins, +$1,284), 2 puts (2 wins, +$325) |
| Average cost | $828 a contract |
| Open now | 2 puts from 16 Nov, about -$115 unrealised at 16:15 ET |

How it works: one condition. TSLA moved 0.15% or more from the open. It buys in that direction.
It has no confidence gate. Entry window is 09:31 to 15:30 ET. Exit is +15% or -20%.

What the record shows:
- Five of the nine wins closed in 3 to 43 minutes. The others closed the next morning or the same afternoon.
- So in practice it is a momentum trade from the open, on a 2 to 4 week contract. It is not a multi-week hold.
- The price move gave +$1,755. Decay cost -$253 and spread cost -$280. The move paid for the costs.

When it can fail:
- A day that reverses after the first move. Both 10 Nov calls stopped out at -20% (-$195, -$165).
- A sideways market. The 0.15% trigger fires on noise and each stop is about -$180.
- A change of trend. 10 of 12 trades were calls in a rising market (strikes went from 367 to 415). The record does not test a falling market.
- 12 trades is below the 30-trade floor. This is a hypothesis, not a finding.

### 4.2 opening_drive (shadow since about 29 Oct)

| Item | Value |
|---|---|
| Real trades | 63 (14 Sep - 29 Oct) |
| Wins | 15 (24%) |
| Net | -$758.20 |
| Average win / loss | +$23.1 / -$23.0 |
| Calls | 22 trades, 1 win, -$544 |
| Puts | 41 trades, 14 wins, -$215 |
| Expiry | 1 to 6 days |
| Cost split | move -$143, decay -$131, spread -$93, volatility -$153 |

Why it lost:
- Win and loss are the same size, so it needs more than 50% wins. It had 24%.
- It uses the same trigger as `long_term` (move from the open). The difference is the contract: cheap, 1 to 6 days to expiry. Decay, spread and volatility loss were each as large as the move loss.
- Calls were almost always wrong (1 of 22).

Why it does not come back by itself:
- Its earn-back window never rolls. It holds 107 shadow trades at 21.5% wins. It needs 80%.
- That needs 313 wins in a row. The window only resets with a parameter-version change.

When it can fail: every market measured so far. It only made money on a few put trades on falling mornings.

### 4.3 macd_rsi (shadow)

| Item | Value |
|---|---|
| Real trades | 1 (28 Oct, +$5.88) |
| Signals since 19 Oct | 12 in 974 five-minute bars |
| Lost to L2/L3 chain failure | 8 |
| No contract passed the cost gate | 2 |
| Signal too old | 1 |
| Filled | 1 |

The signal itself looks acceptable on a very small sample: the 12 signals gave +23 bp
on average after 30 minutes (7 of 11 up). Loosening RSI to 40/60 made it negative (-5.5 bp, n=28).
Loosening ADX added no signal.

When it can fail:
- A strong trend day. RSI stays under 30 and price keeps falling. The rule buys a falling market.
- A flat day. No signal at all (by design).
- Any minute with no chain. The signal dies after one bar.

### 4.4 signal_desk (shadow)

| Item | Value |
|---|---|
| Real trades | 4, all `mean_reversion`, all on 18 Sep: 3 wins, net +$228.67 |
| Shadow rows | 5, all `mean_reversion`, all on 18 Sep, all graded LOSS, -$269 |
| Other four signals | 0 rows ever (`conviction`, `momentum`, `macd_cross`, `negative_gamma`) |
| Decision-feature rows | 2 ever (16 Nov, confidence 0.218, below the 0.33 floor) |

Two problems:
1. Four of five signals have never produced a direction. Nothing records why, so nobody can tune them.
2. The real ledger and the shadow grade disagree for the same day (+$228.67 against -$269).
   The shadow grade holds to a fixed time; the real trade sold at a profit. The shadow grade is
   what the learning loop reads. This needs a check before any shadow number is trusted.

When it can fail: unknown. There is no data.

### 4.5 VRP shadow arm (record only)

All 8 structures on 16 Nov opened outside market hours (6 at 00:00 ET, 2 at 08:01 ET).
All 64 structures in history opened outside market hours. 6 of 8 today were `UNRESOLVABLE`.
The safety gate `_safe_to_open_structure` exists and has no caller. So this arm has produced no usable evidence.

## 5. The learning loop

The chain is: shadow trades → proposal (20 trades) → candidate test → auto-apply (5 trades).

| Step | State |
|---|---|
| Proposals | 12 rows, all `insufficient`. History: 10 rows, all `insufficient`. |
| Candidates | 0 rows. The writer is wired (`app.py:1861`), but it only acts on a `proposed` row. |
| Auto-promotion | 0 rows ever. |
| Nearest key | `long_term` keys at 9 of 20. `macd_rsi` and `signal_desk` at 1 of 20. |
| `opening_drive_move_threshold` | 24 trades, but no winning trade has a readable `od_move`. |
| Daily review | Failed 3 of 3 on 16 Nov. No free model, and no paid fallback on that path. |

The loop is built. It has no input because the strategies produce almost no graded rows.

## 6. Suggestions, in order

No item here changes an entry threshold. No measurement supports that.

| # | Suggestion | Why | Risk |
|---|---|---|---|
| 1 | Repair the chain fetch. Options: a longer budget, a retry of a timed-out batch, parallel requests, a smaller hot band, or a per-strategy coverage rule in place of all-or-nothing. | It blocks all trades, all shadow rows and all learning. | Needs a design. The 60 requests a minute limit has no margin (CLAUDE.md section 2). A stale partial book is a money risk. |
| 2 | Let a `macd_rsi` signal live for 2 or 3 bars when the reason for no order was a chain failure. | 8 of 12 signals were lost to one bad minute. | Later entry at a worse price. Record it and measure. |
| 3 | Check why the shadow grade and the real result disagree for `mean_reversion` on 18 Sep. | Learning reads the shadow grade. | None. Read only. |
| 4 | Record every `signal_desk` reading, also "unclear" and "no view". | Four signals are silent and no data says why. | None. Record only. |
| 5 | Decide the future of `opening_drive`. Its rule is the same as `long_term`'s. The evidence says the contract (1-6 days, cheap) is the problem. One option: a shadow arm with a 14-28 day contract. | 63 trades, -$758. Earn-back cannot complete. | Shadow only. No money risk. |
| 6 | Add a trend filter test for `long_term` in shadow (for example: no call when the day reverses through the open). | All 3 losses were calls on a reversal. | Shadow only. 3 losses is a very small sample. |
| 7 | Wire the VRP gate. | The arm records nothing usable now. | Small. Shadow only. |
| 8 | Add the paid fallback to the daily review. Finish the "why no trade" console panel. | You see each day why a strategy was silent. | Small cost. Read only. |
| 9 | Promotion rule. A shadow strategy needs 30 trades and 80% wins. `long_term` itself has 75%. Decide if 80% is the correct bar. | With this bar no strategy is likely to leave shadow. | Your decision. A lower bar admits weaker strategies. |

## 7. Corrections to the earlier plan document

| Earlier statement | Correct statement |
|---|---|
| The chain fails in the morning. | It fails all session. 316 of 388 cycles were L2 on 16 Nov. |
| The candidate table is empty because of a wiring gap. | The writer is wired. It is empty because no proposal ever reached `proposed`. |
| `opening_drive` has 20 real trades. | It has 63. The page showed a 30-day window. |
| `macd_rsi` lost real orders to L2. | It lost shadow rows. Its tier is shadow, so no order was possible. |

## 8. Not verified

- Why Webull became slower on 10 Nov.
- The full test suite: the third run ended with exit code 0 and no failure or error mark
  in its progress lines (21:0x ET, commit `a90263d6`). The first two runs most likely also
  passed: `pyproject.toml` already sets `-q`, and a second `-q` on the command line removes
  the final summary line, so the "missing summary" was not a crash. Their exit codes were
  not captured, so that is an inference.
- Any edge. Every sample here is below 30 independent trades, except `opening_drive`, which is negative.

## 9. Second pass: why no virtual trades, and what to change (four agents, 16 Nov evening)

Read-only. Nothing was changed. This section replaces suggestions 1, 2, 4 and 5 in section 6.

### 9.1 Why a shadow strategy records almost nothing

A virtual trade is a by-product of the real-order path. The tier check is the last step
(`engine.py:2369`). Every real-money gate before it also stops the virtual trade.

| Gate | Where | Needed for a virtual trade? |
|---|---|---|
| Level L2, or no chain from this cycle: the proposers are not called | `engine.py:2241` | No. Only a real quoted price is needed. |
| Halt, kill switch, flatten window, cool-off | `engine.py:2216-2337` | No |
| `opening_drive` earned confidence 0.19 under 0.33 | `app.py:6492` | No. Main tag silent since 29 Oct. |
| `signal_desk` chart cap 0.264 under the 0.33 bar | `conviction.py:144-173`, `signal_desk.py:272` | No. Four of five signals can never act. |
| Budget, cost gate, rich-expiry skip | contract selection | Mostly no |

Last 10 trading days: `opening_drive` fired in 945 cycles and wrote 75 rows (side tag only);
`macd_rsi` had 9 signals and wrote 0; `signal_desk` had 632 readings and wrote 0.
The learner reads none of the side-tag rows (`tier_promotion.py:90-93`, `:358`).

### 9.2 The chain failure, corrected

The cause is not mainly timeouts. The fetch is sequential: about 16 batches of 20 symbols.
One request took 0.30 s on 5 Nov and takes 0.64 s now. 16 x 0.64 s is 10.2 s against a 10 s budget.
355 of 357 refused cycles on 13 Nov, and 346 of 347 on 16 Nov, stopped before all batches were sent.
The rate limit is not the constraint (17-23 requests a minute against 60).
Not settled: vendor latency or local CPU load (the bot process was at 72% CPU).

| Repair | Refused cycles recovered (model, 13 / 16 Nov) | Main risk |
|---|---|---|
| 3 parallel batches + one retry | 92% / 95% | Unknown vendor burst limit; a 429 costs 900 s. SDK thread safety not verified. |
| Budget 15 s, timeout 1.5 s, one retry | 43% / 58% | Takes time from news; a test pins that budget. |
| Smaller hot band | 35% / 35% | Fewer contracts ranked. |
| Last good chain under 120 s, shadow only | 12% / 15% | Stale price; age must be stored. |

### 9.3 The shadow grade is not the real exit

The grader takes the bid at entry + 2 hours. It does not model target, stop or give-back
(`learning/shadow.py:1110-1182`). That explains 18 Sep: real +$228.67, shadow -$269.
Those four real trades also came from a labelling fault that is now fixed, and three were one
signal bought on three cycles. They are not evidence of edge.

### 9.4 Replay of recorded data (all samples under the floor: hypotheses only)

| Strategy | Result | n |
|---|---|---|
| `opening_drive` | Loses in every slice. Calls: 1 win of 22. | 63 real, 33 independent shadow |
| `opening_drive` with a 14-30 DTE contract, same entries and exits | Worse: -$34 to -$43 a trade against -$10. "The contract is the problem" is NOT supported. | 60 |
| `opening_drive` puts with a move of 1% or more | +$1.0 a trade | 12 |
| `macd_rsi` baseline | +12.9 bp at 30 min on the underlying, 3 signals a week | 20 |
| `macd_rsi` "extreme within last 3 bars" | +14.6 bp at 60 min, 6.4 a week | 42 |
| `macd_rsi` without the second turn condition | +18.5 bp at 60 min, 5 a week | 33 |
| `long_term` entries with a move under 2% | 7 wins of 7, +$1,729 | 7 |
| `long_term` entries with a move of 2% or more | 2 wins of 5, -$121 | 5 |
| `long_term` stop at -50% in place of -20% | +$2,324 against +$1,714 on the real entries; +$2,326 against +$526 on a 26-day replay. Worst loss grows from about -$420 to -$700. | 12 and 26 |

No `macd_rsi` variant is more than 1.5 standard errors from zero, and 10 bp is about $12 on a
contract, under the measured $15-46 spread. Option P&L for `macd_rsi` cannot be measured:
one signal has option quotes.

### 9.5 Build order proposed

| # | Change | Result |
|---|---|---|
| 1 | Chain fetch: 3 parallel batches + one retry. Measure in session first. | Prices in most minutes. Helps all four strategies. |
| 2 | Shadow-only recording pass that does not depend on real-money gates. Store raw confidence and snapshot age. | `opening_drive`, `macd_rsi`, `signal_desk` write a virtual trade each time a signal fires and a quote exists. |
| 3 | A second shadow grade that replays the real exit rules. | Shadow results match what the strategy would do. |
| 4 | Let the learner read the virtual rows as a separate statistic. Promotion stays on the strict set. | The learning loop gets input. |
| 5 | Shadow arms: `long_term` move cap 2-2.5%, `long_term` wider stop, `long_term` first hour only, `macd_rsi` 3-bar variant, `opening_drive` puts only at 1%. | Evidence for each change before any live change. |

Expected time to 30 independent virtual trades after items 1 and 2: `opening_drive` about
3.5 weeks, `macd_rsi` about 5 weeks with the 3-bar variant (10 without), `long_term` 4-8 weeks.
`signal_desk` is not measured.
