# Strategy-space backtest (STRATEGY-SPACE, group G2)

This tool measures the 18 adapted signals on the data this repository owns.
It writes one file: `src/tbot/strategy_space/evidence/backtest.json`.
The gate (`evidence.gate`) reads that file. The Strategies page shows what the gate decides.

**No edge is claimed.** These are textbook rules. The tool answers one question per
strategy side: did the direction hold, after the cost of trading?
Pre-registration: `docs/strategy-space.md` sections 4, 5, 13 and 14.2.

## 1. How to run it

1. Make sure the market is closed. The tool is read-only, but it uses one CPU for several minutes.
2. Run:

   ```
   python scripts/strategy_space_backtest.py --data-dir ~/.trading-bot
   ```

3. Read the one-line summary per side, and the hurdle line at the end.
4. Commit the new `backtest.json` only after you have read the numbers.

| Option | Meaning |
|---|---|
| `--data-dir DIR` | The bot's data directory. Required. Opened read-only. |
| `--out PATH` | Where to write. Default `src/tbot/strategy_space/evidence/backtest.json`. |
| `--float-in-force N` | Size the per-contract budget from this float (paper: 5000). Default: the declared capital. |

| Exit code | Meaning |
|---|---|
| 0 | The file is written. |
| 2 | Refused. `--out` is inside `--data-dir`, or `--data-dir` is not a directory. Nothing was read or written. |
| 3 | The data cannot be used. The reason is printed. Nothing is written. |

The tool never writes under `--data-dir`. It does not use the network, a model, a ledger or a broker.
It writes the output atomically (a temporary file, then a rename).
Expected run time on this machine: about 3 to 8 minutes. It prints progress.
A rehearsal on synthetic data of the real size (8 years of tape with both splits, 6 recorded book sessions)
took 2.3 minutes and 1.3 GB. Each further book session adds about 10 seconds.

### Writer and reader

* **Writer:** this CLI. You run it by hand, after the close. Nothing schedules it.
* **Reader:** `tbot.strategy_space.evidence.load_backtest` (group G3a). The gate uses the samples.
  The Strategies page shows the result through `view.json`.
* **Restart:** the file is committed. A restart changes nothing. A stale file is shown with its `generated_at` and `git_sha`.

## 2. What it reads

| Data | Where | What the tool does |
|---|---|---|
| Underlying tape | `databento_cache/*.bin` whose first line is `ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume` | Picks files by that header, never by name. |
| Daily bars | `replay_captures/20260925T000740Z/history_daily.json` | Newest first in the file. Split-adjusted. |
| Option books | `parquet/option_book/date=*/` | Uses only rows with `source == webull_chain`. |
| Webull minute bars | `bars/webull-YYYY-MM-DD.jsonl` | Read with `BarBook.load_bars`. |

### Rules for the tape (each has a test named after the mistake)

1. A row with any price above 1,000,000 dollars is a sentinel (9223372036854775807). It is dropped and counted.
2. Prices are integers times 1e-9. The tool multiplies by 1e-9.
3. Only the regular session stays. The session comes from the exchange calendar, so an early close (13:00) is right.
4. The tape is **not split-adjusted**. The tool finds each split in the data.
   It compares the tape's session closes with the daily file. It then asserts the ratios are 5 and 3 within 1%.
   It divides the earlier prices by the cumulative ratio. It never uses a typed split date.
5. Missing minutes stay missing. The count is in `data.minutes.missing_minutes`.
6. `instrument_id` is never used as a key.

## 3. The two tiers (never pooled)

| | Underlying tier | Option tier |
|---|---|---|
| Unit | basis points (bp) on TSLA | dollars per contract |
| History | full tape (2018-09 to 2026-09) | recorded `webull_chain` sessions only |
| Entry | open of the bar after the signal | the ask of the contract `select_contract` picks |
| Exit | close of the bar stamped min(entry + 60 min, 15:40 ET, last minute) | the live `should_exit`, sold at a later bid |
| Cost | minus the measured hurdle `h` | the real spread and the real fees |
| Says | whether the direction holds | what the option earned |

## 4. The underlying tier

For each fire of each side:

1. **Entry.** The open of the first 1-minute bar at or after `signals.actionable_at`.
   Intraday fire: the next minute. Daily or weekly fire: the next session's 09:45 bar.
2. **The fire can expire.** If the entry bar is later than the action window, the fire is skipped.
   The window is 2 minutes (intraday) or before 10:00 (daily, weekly). A live entry would expire the same way.
3. **Exit.** The close of the bar *stamped* `min(entry + 60 min, 15:40 ET, session's last minute)`.
   The bar stamped 15:40 closes at 15:41. If that bar did not print, the tool uses the last bar before it
   (the last price printed). If that bar is more than 2 minutes early, the fire is skipped.
4. **Outcome.** `+(exit/entry - 1)` in bp for a call. `-(exit/entry - 1)` for a put. Then **minus the hurdle `h`**.

Every fire is either scored or counted in `skipped`. The tests check this.

| `skipped` key | Meaning |
|---|---|
| `outside_the_tape` | The entry time is after the last bar. |
| `no_bar_in_that_session` | The session has no bar at or after that time (for example, a fire at the close). |
| `no_bar_inside_the_action_window` | The next bar is later than the window. |
| `entry_at_or_after_1540` | No time left to hold. |
| `no_time_to_hold`, `no_exit_bar` | The exit moment has no usable bar. |
| `no_actionable_time` | `actionable_at` returned `None`. |

### Folds

* Daily and weekly strategies: calendar years (`2024`).
* Intraday strategies: Monday-Friday weeks (`2026-W45`, ISO week).
* `fold_labels`, `fold_means`, `fold_counts` list **only folds with 5 or more fires**.
  A fold with 4 fires is not a period. Left-out folds are summed in `folds_below_min`.
* The fold is the session of the entry.

### Overlap

A strategy that fires every few minutes holds overlapping 60-minute positions.
`n_non_overlapping` is the number of fires a one-position-at-a-time book could take.
The pre-registered gate uses `n`, not this number. Read it before you trust `n` for `S-EMA921M1`.

## 5. The hurdle `h`

`h` is measured. It is never a typed number.

1. Take every regular-session snapshot of the recorded `webull_chain` books.
2. For each snapshot and each direction, find the contract `opening_drive.select_contract` picks
   under the paper defaults of `tbot.config` (`load_config({})`: no environment is read).
3. Compute `(ask - bid + round-trip fees per share) / (|delta| x spot) x 1e4`.
4. `h` is the **median** over all picks.

`backtest.json` stores `hurdle.bp`, `hurdle.how`, `hurdle.window_first`, `hurdle.window_last` and `hurdle.n`.
It also stores the quartiles, the snapshot count and the picks per side.
If no book exists, or no pick exists, the tool exits with code 3 and the reason. It writes nothing.

The pick uses the per-contract budget of `lab_budget`. With the declared capital (1,000) and 40% that is **$400**.
With `--float-in-force 5000` it is $1,500 (the paper cap). A bigger budget picks a higher delta and a smaller `h`.
**The two give very different hurdles.** The live selector sizes from the float in force, not from the declared capital.
Run the tool both ways. Commit the one that matches the float the selector trades with.
`hurdle.budget_dollars` in the file says which one it was.

## 6. The option tier

For each fire on a session that has a `webull_chain` book **and** Webull minute bars:

1. The signals run on the Webull minute bars (the bars the live bot uses).
2. The entry snapshot is the first one whose quotes were true at or after the fire is actionable.
   (A quote is placed at `ingest_ts - data_age_s`, never at capture time.)
   A fire with no snapshot inside the action window expires.
3. The contract is the pick of `select_contract` for the side. The cost gate is part of that pick.
   Each quote carries its own venue stamp (`quoted_at = ingest_ts - quote_age_s`), so a quote stamped
   before the open is refused, as it is live. No contract passes: `skipped.no_contract`. The fire is never scored.
4. The lot is bought at the **ask**.
5. The tool walks later observations of that contract. `Lot.observe` asks the live `should_exit`.
   It decides on one observation and sells into the **next** one at its **bid**.
6. Fees come from `tbot.broker.fees.round_trip_fees` on the exit date.
7. If the recording ends before the exit rules finish, the lot is not scored (`skipped.data_end`).
8. If one lot cannot be replayed (an unreadable row), it is counted (`skipped.replay_error`) and logged.
   The run goes on. The CLI prints a WARNING at the end. The hurdle does the same (`hurdle.pick_errors`).

Two fires on the same snapshot and side buy the same contract at the same price.
The tool replays that lot once and gives the result to both. They are not independent evidence.

### Why `Lot` and not `ExitLadder`

`ExitLadder` gives `should_exit` 12 of the 18 arguments the engine gives.
Three of the six it leaves out are `quote_age_s`, `printed_bid` and the give-back verdict.
The QUICK_PROFIT and GIVEBACK rungs read those three. Both rungs are on at the paper defaults.
Through `ExitLadder` they can never sell. `Lot` follows `ExitLadder` step for step and adds the three
(and `trail_sized_this_cycle`). `peak_bid` (the loser cut, off) and the MACD/RSI verdict stay unfed.
The live shadow book does the same, so its closed trades can join this tier.
Test: `test_the_option_replay_never_sold_a_quick_profit`.

## 7. The output

`backtest.json` is the schema of section 14.2, with these extra keys (a reader may ignore them).

| Key | Meaning |
|---|---|
| `sides[].underlying.samples_bp` | One number per scored fire, bp, hurdle subtracted. In time order. `first` and `last` are the first and last entry dates. |
| `sides[].underlying.fold_labels / fold_means / fold_counts` | Qualifying folds only (5 or more fires). |
| `sides[].underlying.folds_below_min` | `{folds, fires}` left out of the fold lists. |
| `sides[].underlying.n_non_overlapping` | See section 4. |
| `sides[].underlying.skipped` | Why fires were not scored. |
| `sides[].option.samples_dollars` | One number per scored lot, dollars per contract, fees included. |
| `sides[].option.skipped / exit_reasons` | Why fires were not scored. How the lots were sold. |
| `hurdle.*` | Section 5. |
| `data.minutes` | Rows read, sessions, missing minutes, dropped rows, the splits found. |
| `method` | The method in words. |

Floats that are NaN or infinite are written as `null`. Every time is an ISO string with a zone.
`git_sha` is `git rev-parse HEAD` of this checkout, or `"unknown"`.

## 8. How to read it on day one

* Expect the gate to refuse most or all sides. That is a result, not a fault.
* The option tier has a short window. Most sides have `n < 30` there. The gate then uses the underlying tier.
* 36 sides are tested together. Some will look good by luck. The corrected bound (z = 2.77) is the guard.
* A side with no fires has empty lists. It is not a zero.
* Read `hurdle.n` and `hurdle.window_*`. A hurdle from 3 sessions is a weak number.

## 9. What is not done (stated, not hidden)

1. **No volatility surface offline.** The rich-expiry skip is not replicated. `select_contract` runs with `vols=None`.
2. **Held and cooled-off contracts are empty.** A live selector may refuse a contract the backtest picks.
3. **The exit rules are the paper ones from `config`.** Per-position variants (`_rules_for_position`), the
   same-day flatten on earnings days and the loser cut are not modelled. `peak_bid` and the MACD/RSI verdict are not fed.
4. **`quote_age_s` is the row's own.** If a row has none, the quick profit and the give-back are withheld (unknown is not fresh).
5. **S-PULLBACK and S-BRK20D** read their daily levels from daily bars built from the same tape
   (`bars.daily_from_minutes`). `signals` reads one `"1d"` series, so S-PULLBACK's SMA50 comes from that series too,
   not from the daily file. `daily_from_minutes` drops a session that has a missing minute.
6. **Daily and weekly specs** have almost no option-tier fires. The daily file ends on 2026-09-24.
7. **No fill, no interpolation.** A missing minute is a missing minute.
8. **No finality grace.** A signal is actionable at its bar's close. Live waits about 5 seconds more for the
   Webull bar to be final. The entry is therefore at most a few seconds early, on both tiers.
9. **Fills are not capped by displayed size.** The lot is one contract. It sells at the printed bid.
   There are no partial fills. A bid with a displayed size of zero would still fill here.
10. **The sample is small.** No threshold in this file is tuned on the results.

## 10. Tests

All in `tests/test_strategy_space_backtest.py`. Fixtures: `tests/strategy_space_backtest_support.py`.

| Test | The mistake it catches |
|---|---|
| `test_the_tape_was_used_without_split_adjustment` | A 5:1 split made a false RSI fire. |
| `test_a_split_that_was_not_the_stated_ratio_was_accepted`, `..._not_in_the_data_was_assumed` | A split ratio or date was typed, not found. |
| `test_a_sentinel_price_reached_an_indicator` | A 9.2e9 price entered a series. |
| `test_an_extended_hours_minute_entered_a_regular_session_bar` | Pre-market or post-close bars, or a bar after a 13:00 close. |
| `test_a_tape_file_was_picked_by_its_name_alone` | An OPRA file was read as the tape. |
| `test_a_missing_minute_was_filled` | A gap was filled. |
| `test_an_unreadable_tape_file_ended_in_a_traceback` | A bad tape file crashed the run instead of naming the file. |
| `test_the_vectorised_scoring_disagreed_with_a_plain_loop` | The numpy scoring and a plain loop gave different outcomes on random fires with holes. |
| `test_the_backtest_entered_on_the_bar_that_gave_the_signal` | Entry on the signal bar. |
| `test_a_daily_fire_entered_before_0945` | A daily fire entered at the 09:30 open. |
| `test_a_put_outcome_kept_the_calls_sign` | A put gained when the price rose. |
| `test_the_hurdle_was_not_subtracted` | The outcome was not net of friction. |
| `test_a_fold_with_four_fires_was_counted` | A fold of fewer than 5 fires entered the fold means. |
| `test_the_exit_ran_past_the_1540_cutoff`, `..._an_early_close` | The hold ignored 15:40 or a 13:00 close. |
| `test_a_stale_signal_was_bought_late`, `test_an_option_entry_waited_past_the_action_window` | A fire was entered after its window. |
| `test_the_tiers_were_pooled` | Basis points and dollars were mixed. |
| `test_a_guessed_hurdle_was_written_when_the_books_were_missing` | A typed hurdle replaced a measurement. |
| `test_the_hurdle_was_measured_from_the_picks_the_selector_would_make`, `..._blended_two_sources`, `..._outside_the_regular_session` | The hurdle was a mean, mixed sources, or counted after-hours books. |
| `test_the_selection_prefilter_changed_the_pick` | The array prefilter changed `select_contract`'s answer. |
| `test_the_cli_wrote_under_the_data_dir` | The CLI changed the data directory. |
| `test_a_partial_file_was_left_after_a_failed_write` | The output was not atomic. |
| `test_the_option_tier_bought_at_the_mid_instead_of_the_ask` | The lot was bought at the mid. |
| `test_an_option_exit_did_not_go_through_should_exit` | The exit was not the live function, or sold on the decision's own book. |
| `test_the_option_replay_never_sold_a_quick_profit` | The quick-profit rung could not fire. |
| `test_the_lot_and_the_ladder_disagreed_with_the_extra_rungs_off` | `Lot` drifted from `ExitLadder` (stop, target, time, session end) when the extra rungs are off. |
| `test_a_fire_with_no_affordable_contract_was_counted_as_a_trade` | A fire with no contract was scored. |
| `test_a_fire_was_entered_on_a_book_older_than_the_signal` | The entry book was true before the signal. |
| `test_a_quote_stamped_before_the_open_was_picked` | A quote from before the bell was bought in the first minutes. |
| `test_one_unreadable_lot_ended_the_whole_run` | One bad lot or snapshot stopped the run, or was hidden. |
| `test_a_price_was_compared_with_a_level_from_another_source` | A 1-minute price was compared with a level from the daily file. |
| `test_a_fire_vanished_between_the_library_and_the_sample`, `test_the_option_tier_lost_a_fire_...` | A fire was neither scored nor counted. |
| `test_a_weekend_fire_was_entered_before_the_next_session` | A Friday fire was actionable on Saturday. |
| `test_a_naive_timestamp_was_read_as_utc` | A naive time was accepted. |
