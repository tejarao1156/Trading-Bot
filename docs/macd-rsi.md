# MACD/RSI: the operator's reversal rule on PAPER

This document uses Simplified Technical English. Code names, numbers and file names do not change.

**This is a decision to run the operator's rule on paper money. It is NOT a measured edge. The document does not promise profit.**

## 1. The operator's words

The operator wrote these words on 18 Oct 2026. He overrode his own "70% hold" for this strategy only.

> "can you do a detailed research on just use macd rsi to buy a sell the options you can make money out of it. beacuse when macd and rsi at lowest and buy it will go up and sell max money and when macd and rsi in top it iwll come down you can buy puts you can make money. detect when flat and ignore."

He then wrote: "dont implement all just implement this macd and rsi end to end to make money". He also wrote: "make existing stable and make sure macd adn rsi works for tmw".

Later in the session he gave these decisions:

| Decision | Result in the build |
|---|---|
| Start the signal window at 09:35 ET | `macd_rsi_first_signal_min` is 5 |
| Keep R17 for this strategy | The strategy has no R17 exemption |
| Make more trades | `macd_rsi_max_fires_per_day` is 10 |
| Use longer-dated contracts | `macd_rsi_min_dte` is 5 |
| Sell at $30 to $40 per trade | `macd_rsi_take_profit_dollars` is 30 |
| Look at the 5-minute graph for a sudden pump or dump | The table records the bar move (record only) |

## 2. What the evidence says

The repository has its own evidence. The evidence says the rule shows no edge.

| Source | Result |
|---|---|
| `docs/audit/research/entry-timing.md`, first study, 5 Oct 2026 | 2,014 sessions, 1,526 signals |
| Hold 30 minutes | +0.58 bp, t +0.25 |
| Hold 60 minutes | -1.88 bp, t -0.59 |
| Exit when RSI and MACD reverse | -4.77 bp, t -1.68 (hold-out since 2024: -9.23 bp, t -2.07) |
| `signal_desk`, RSI mean reversion | 40.0% against a 50.2% base |

The study had a pass bar of |t| 2.4 and 4.6 bp. No result passed the bar. The study ignored option decay and spread. These costs make each number worse.

The study used a near rule. It fired after RSI crossed back out of the 30/70 line. The operator's rule fires while RSI is still at or under the line. Nobody measured the literal rule on a long history.

The replay in `scripts/macd_rsi_replay.py` shows what the rule does on four recorded sessions. Four sessions are four independent windows. The floor is 30. The replay output is not a finding.

## 3. What the strategy does

The strategy is an isolated proposer. It runs beside the opening drive. It runs once each cycle.

1. Read the newest closed five-minute bar.
2. Compute RSI(14), MACD(12,26,9) and ADX(14) on closed bars.
3. Decide if the bar gives a signal.
4. Pick a contract with the selection of the opening drive.
5. Send the order through the risk rules.

### 3.1 The signal

All values come from the newest closed five-minute bar `t`.

| Side | Rule |
|---|---|
| CALL | RSI(14) is at or under `macd_rsi_rsi_low` (30). The histogram is under zero. The histogram turned up: `h[t] > h[t-1]` and `h[t-1] <= h[t-2]`. |
| PUT | RSI(14) is at or over `macd_rsi_rsi_high` (70). The histogram is over zero. The histogram turned down: `h[t] < h[t-1]` and `h[t-1] >= h[t-2]`. |
| Flat | ADX(14) is under `macd_rsi_adx_flat` (20). The strategy ignores the signal. The record says `flat-ignored`. |

The window uses the bar close time. The first bar close is 09:35 ET. The last bar close is 15:00 ET. On an early-close day the window ends at the close.

The strategy proposes the order on a cycle after the signal bar closed. A signal older than one bar (300 s) is dropped.

### 3.2 The decision statuses

| Status | Meaning |
|---|---|
| `signal` | The rule holds. This status can lead to an order. |
| `flat-ignored` | The rule holds. ADX is under the flat line. |
| `no-signal` | The bar was read. The rule does not hold. |
| `warming` | RSI or MACD has too few bars. |
| `stale` | The bar that just closed is not served. Or the newest bar is over two bar periods old. |
| `gap` | The newest three bars are not consecutive. Or more than 3 buckets are missing. |
| `no-bars` | No closed five-minute bar exists. |
| `out-of-window` | The bar close is outside the window. |

### 3.3 The bars

The strategy reads the final one-minute bars of the Webull bar book. The book must be in mode `on` (`TBOT_WEBULL_BARS=on`). The strategy reads no other provider.

`aggregate_bars` builds each five-minute bar. A bar needs all five minutes. The bucket must end at least 5 seconds before the clock. The strategy never reads the forming bar.

The indicators are `rsi(values, 14)` and `macd(values, 12, 26, 9)` of the repository. They are not changed. Their warm-up is 180 bars. The series removes the overnight gap (`BarSeries.gap_adjusted`).

The bar book keeps five sessions. A boot also fetches 1,200 minutes. So the morning has the bars of earlier sessions. At 09:35 the series has about 240 bars. The rule needs 181.

### 3.4 The contract

The strategy calls `select_contract` with a reading that has the direction of the signal. The stages are the same as for the drive:

1. the expiry window
2. the rich-expiry skip
3. the decay ceiling
4. the delta band
5. the liquidity gate
6. the budget
7. the cost gate
8. the held and cool-off exclusions

The strategy adds one filter before these stages. It removes expiries under `macd_rsi_min_dte` (5) calendar days. If no expiry qualifies, the row says `no-contract` and `min_dte`. The strategy does not use a shorter expiry.

The strategy prices the order like the drive. It uses `reprice` and then `entry_limit`. It uses limit orders only.

The builder ran the selection once on the 15 recorded real books of the repository. The run used the shipped paper configuration and the recorded asks. It did not apply the repriced offer test. The table shows how many books gave a pick.

| Expiry floor | Books with a call | Books with a put |
|---|---|---|
| 1 day (the drive's own floor) | 15 of 15 | 15 of 15 |
| 5 days (`macd_rsi_min_dte`) | 15 of 15 | 10 of 15 |

The calls at 5 days or more had delta 0.08 to 0.24 and an ask of $0.83 to $2.42. A $1 move of the stock changes such a contract by about $8 to $24. So the $30 target needs a stock move of about $1.25 to $3.75. This is arithmetic from the delta. It is not a measurement of the strategy.

### 3.5 The caps

| Cap | Value |
|---|---|
| Entries each day | `macd_rsi_max_fires_per_day` (10) |
| Open positions of this strategy | 1 |
| Wait after a sale of this strategy | `macd_rsi_cooloff_min` (15) minutes |
| Account-wide caps | Unchanged. Rules R1 to R19 still apply. |

### 3.6 The exits

The exit ladder of the repository applies to each lot. It has the stop, the give-back rung, the chart-reading exit, the hold limit and the 15:40 flatten.

The strategy changes two things. Both apply only to lots that this strategy opened.

| Change | Rule |
|---|---|
| Profit target | The strategy sells when a fresh printed bid is `macd_rsi_take_profit_dollars` (30) above the price paid. This target replaces the global $12 quick-profit tier for these lots. The reason name stays `quick_profit`. |
| Indicator exit | The strategy sells a lot in profit when RSI crosses `macd_rsi_rsi_exit` (50) or the histogram turns against the lot. A PUT lot uses the mirror. The reason name is `macd_rsi_exit`. |

The indicator exit never sells at or under the price paid. It needs a fresh printed bid. Switch: `macd_rsi_indicator_exit_enabled`.

The cost gate (R6) is not changed. It keeps the global $12 tier. This is the stricter reading.

## 4. Why the strategy is not a signal-desk tag

The signal desk holds a chart reading under the chart cap. The desk acts only when the reading reaches `learning_act_threshold`. A desk tag would never act. A learned confidence could also stop the rule without notice.

So the strategy has its own proposer: `tbot.app._macd_rsi_intents`. It records the belief 0.55. It compares the belief with nothing. The ladder ceiling still caps it.

The strategy is not in `ALL_PATHS` of the promotion registry. So `admits("macd_rsi")` is false. This is correct: the strategy must never trade real money.

## 5. The entry point for other symbols

The rule has no symbol in its code. One frozen dataclass holds everything that can change between symbols.

```python
@dataclass(frozen=True, slots=True)
class MacdRsiProfile:
    symbol: str
    rsi_low: float
    rsi_high: float
    rsi_exit: float
    adx_flat: float
    window_start_min: float      # minutes after the open of the first bar close (5 = 09:35)
    window_end_min: float        # minutes after the open of the last bar close (330 = 15:00)
    take_profit_dollars: float
    max_fires_per_day: int
    min_dte: int
    rsi_period: int = 14
    adx_period: int = 14
```

The pure module `src/tbot/compute/macd_rsi.py` has one entry point:

```python
def evaluate_bars(one_minute: Sequence[Bar], profile: MacdRsiProfile,
                  now: dt.datetime) -> Decision
```

| Item | Description |
|---|---|
| `one_minute` | Final one-minute `Bar` objects, oldest first |
| `profile` | The numbers for one symbol |
| `now` | The clock of the cycle. It must have a time zone. |
| Result | A frozen `Decision` |

`Decision` has these fields and properties:

| Name | Meaning |
|---|---|
| `status` | One of the statuses in section 3.2 |
| `reason` | The rule's own words |
| `side` | `call`, `put` or `None` |
| `is_signal` | True only for `status == "signal"` |
| `slot_ts` | The open time of the bar slot that just closed |
| `reading` | A `BarReading` with RSI, MACD, signal, histogram, ADX, close, `move_pct` and `move_mult` |
| `record()` | The columns of one `macd_rsi_bar` row |

The function `exit_reading(side, one_minute, *, opened_at, now, profile)` reads the exit. The function `profile_from_config(config, symbol)` builds the profile from the configuration. A later watcher for SPY or QQQ builds its own profile and calls `evaluate_bars` without change. This build trades TSLA only.

## 6. The record

The table `macd_rsi_bar` holds one row for each evaluated closed bar in the window. The key is `(day, bar_ts)`. A repeated cycle writes the same row.

| Column group | Content |
|---|---|
| Reading | status, side, reason, RSI, MACD, signal, histogram, previous histogram, ADX, close |
| Pump or dump (record only) | `move_pct` and `move_mult` (the move as a multiple of the 20-bar median absolute move) |
| Outcome | `blocked:<why>`, `no-contract`, `proposed`, `refused-by-<rules>` or `filled` |
| Grade, underlying | The open of the one-minute bar after the signal bar. Then the open 30 and 60 minutes later. The return is in bp in the signal direction. |
| Grade, contract | The recorded ask at the proposal. Then the recorded bid in the live book after each horizon. |

A real reading is never overwritten by a weaker status. A `filled` outcome is final. A horizon past the close is `NA`. A horizon with no bars is `UNKNOWN`. No grade is zero.

The strategy does not use `shadow_prediction`. That table needs a contract for each row. It has one horizon. It has no column for the underlying.

## 7. R17 and the coming days

Rule R17 refuses all new premium from 2 days before TSLA earnings to 1 day after. The earnings date is Wed 21 Oct 2026 after the close.

| Day | Result |
|---|---|
| Mon 19 Oct to Thu 22 Oct 2026 | R17 refuses every order |
| Fri 23 Oct 2026 | The first possible order |

The strategy has no R17 exemption. It still runs on the blackout days. It reads each bar. It picks a contract. It builds the order. The risk rules refuse the order. The record shows `refused-by-R17`.

R17 has a second test. It refuses a contract whose life spans the next earnings date. So before Fri 23 Oct, a contract that expires after Wed 21 Oct is also refused. The dial `macd_rsi_min_dte` (5) makes this refusal certain on Fri 16 Oct. The record shows the same `refused-by-R17`.

## 7.1 The replay on four recorded sessions

The command is `python scripts/macd_rsi_replay.py --verify`. It reads the recorded Webull bars of 13 to 16 Oct 2026. It runs the same pure module as the bot. It assumes a cycle 30 seconds after each five-minute close.

| Session | Signals | Detail |
|---|---|---|
| Tue 13 Oct | 1 | PUT at the 11:30 close. RSI 73.0, histogram +0.152 (previous +0.158, before that +0.144), ADX 29.8. The underlying moved +21.1 bp at 30 minutes and +18.7 bp at 60 minutes. |
| Wed 14 Oct | 0 | 66 bars read, no signal |
| Thu 15 Oct | 0 | 66 bars read, no signal |
| Fri 16 Oct | 3 | CALL at 11:30 (RSI 29.8, ADX 44.1): -9.5 bp, -41.3 bp. CALL at 13:15 (RSI 24.4, ADX 53.5): +40.4 bp, -0.3 bp. CALL at 13:25 (RSI 24.6, ADX 56.5): +44.9 bp, +5.7 bp. |

The returns use the open of the next one-minute bar as the entry. They show the underlying, not the option. Four signals are far below the floor of 30. The script recomputes RSI and the histogram with plain loops for each signal. The two results agree to six decimals on all four signals.

## 8. The four things for each value

| Value | Writer and cycle | Reader | After a restart | Venue |
|---|---|---|---|---|
| Bar row | `Application._record_macd_rsi`, after the tick, each cycle | `GET /api/macd_rsi` and the dashboard block | The table is on disk. The key stops a second row. | One underlying, one bar series |
| Fires, lots, last sale | `MacdRsiLog` (`macd_rsi.json`), on each fill | The proposer caps and the exit hooks | The file is on disk. The ledger re-seeds it at boot. | The lot carries the venue of the fill |
| Lot origin | The ledger (`order_events` meta `carried_by`) | `_macd_rsi_hooks` for the engine | The ledger rebuilds it | The position carries the venue |
| Exit reading | The closed bars, each cycle | `Engine._macd_rsi_verdict` and `should_exit` | The bars rebuild it. Nothing else is kept. | Not applicable |
| Configuration keys | `app.build` from the final configuration | `profile_from_config`, the Switches page, the boot line | Rows and lines are read at each start | The prod pin applies at each door |

## 9. Configuration

| Key | Default | Bounds | Note |
|---|---|---|---|
| `macd_rsi_enabled` | true | bool | Prod profile pins it to false |
| `macd_rsi_indicator_exit_enabled` | true | bool | Prod profile pins it to false |
| `macd_rsi_rsi_low` | 30 | 10 to 45 | |
| `macd_rsi_rsi_high` | 70 | 55 to 90 | |
| `macd_rsi_rsi_exit` | 50 | 40 to 60 | A PUT lot uses 100 minus this value |
| `macd_rsi_adx_flat` | 20 | 5 to 40 | |
| `macd_rsi_first_signal_min` | 5 | 5 to 90 | Minutes after the open. 5 is 09:35. |
| `macd_rsi_last_signal_min` | 330 | 60 to 385 | 330 is 15:00 |
| `macd_rsi_max_fires_per_day` | 10 | 1 to 15 | A value that is not a whole number gives 0 entries |
| `macd_rsi_cooloff_min` | 15 | 0 to 120 | |
| `macd_rsi_take_profit_dollars` | 30 | 20 to 40 | |
| `macd_rsi_min_dte` | 5 | 0 to 30 | Calendar days to expiry |

All keys are new. No old settings row can hide a new default.

## 10. Rollback and deployment

To stop the strategy without a deploy:

1. Set the settings row `macd_rsi_enabled` to false. Or set `TBOT_MACD_RSI_ENABLED=false`.
2. Restart the bot.

A bare `config_sync --apply` keeps this row.

To deploy the strategy:

1. Merge the branch.
2. Check the settings table. No row needs a clear, because all keys are new.
3. Check that `TBOT_WEBULL_BARS` is `on` in the host environment.
4. Restart the bot only while the book is flat.
5. Find the boot line that starts with `macd_rsi ON`.
6. Check that the line shows the values and their sources.

The boot line shows an ERROR when the strategy is on and the bar book is not `on`.

## 11. The files

| File | Role |
|---|---|
| `src/tbot/compute/macd_rsi.py` | The pure rule. No input or output. |
| `src/tbot/storage/macd_rsi.py` | The table writer, grader and reader |
| `src/tbot/storage/macd_rsi_log.py` | The durable day log and the lot origin |
| `src/tbot/storage/schema.sql` | The table `macd_rsi_bar` |
| `src/tbot/app.py` | The proposer, the recorder, the hooks and the boot line |
| `src/tbot/risk/exits.py` | `ExitReason.MACD_RSI`, `MacdRsiExitVerdict` and `profit_target_rules` (the $30 target) |
| `src/tbot/engine.py` | The hooks `macd_rsi_exit` and `macd_rsi_take_profit` |
| `src/tbot/research/lab.py` | One keyword (`macd_rsi_exit=None`) so the lab and the desk close on the same predicate |
| `src/tbot/config.py`, `src/tbot/storage/config_table.py` | Keys, bounds, ranges and the prod pins |
| `src/tbot/web/api.py`, `src/tbot/web/static/index.html` | The read-only endpoint and the dashboard block |
| `scripts/macd_rsi_replay.py` | The read-only replay of recorded sessions |

## 12. What this build does not show

1. The build does not show that the rule earns money.
2. The build did not run on the live bot. The host `.env` was not read. The live bar-book mode is not verified now. The boot check of 14 Oct in `docs/BUILD-STATUS.md` says "bar book on".
3. The replay covers four sessions of one symbol.
4. The suite for the merge gate was not run. The build ran focused tests only.
5. The build has no test on real option prices. The wiring tests use a constructed chain.
6. The dial `macd_rsi_min_dte` (5) and the cost gate (friction at most $3.00 a contract) can leave no contract. The record then shows `no-contract` with the stage that emptied the list. The probe in section 3.4 found a put on only 10 of 15 recorded books. It did not apply the repriced offer test. Real days can differ.
7. The row bounds allow `macd_rsi_first_signal_min` up to 90 and `macd_rsi_last_signal_min` down to 60. A settings row can make an empty window. The page then shows `out-of-window` with a reason.
8. The text on the Switches page names the R17 dates of Oct 2026. The text is old after Fri 23 Oct.
