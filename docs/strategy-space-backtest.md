# Strategy-space backtest (STRATEGY-SPACE, group G2)

This tool measures the 18 adapted signals on the data this repository owns.
It writes one file: `src/tbot/shadow_learning/strategy_space/evidence/backtest.json`
(the package moved under `tbot.shadow_learning` on 12 Nov 2026, segregation Group G).
The gate (`evidence.gate`) reads that file. The Strategies page shows what the gate decides.

**No edge is claimed.** These are textbook rules. The tool answers one question per
strategy side: did the direction hold, after the cost of trading?
Pre-registration: `docs/strategy-space.md` sections 4, 5, 13 and 14.2.

## 1. How to run it

1. Make sure the market is closed. The tool is read-only, but it uses one CPU for several minutes.
2. **Choose the budget.** The per-contract budget changes the hurdle a lot. There is no default.
   You must give exactly one of two flags:

   ```
   # What the live selector sizes from since FRIDAY-MODE: the float in force. $1,500 a contract.
   python scripts/strategy_space_backtest.py --data-dir ~/.trading-bot --float-in-force 5000

   # The declared capital alone: the pre-FRIDAY-MODE budget. $400 a contract.
   # Use it only to reproduce an older run. Write to another file so the first is not overwritten.
   python scripts/strategy_space_backtest.py --data-dir ~/.trading-bot --declared-capital --out ~/backtest-400.json
   ```

3. Read the one-line summary per side, and the last line. The last line repeats the budget:
   `... ; per-contract budget $1,500 (float in force $5,000)`.
4. Commit the new `backtest.json` only after you have read the numbers.
   Commit the file that matches the float the selector trades with.

| Option | Meaning |
|---|---|
| `--data-dir DIR` | The bot's data directory. Required. Opened read-only. |
| `--out PATH` | Where to write. Default `src/tbot/shadow_learning/strategy_space/evidence/backtest.json`. |
| `--float-in-force N` | Size the budget from this float, as the live selector does (paper: 5000, which is $1,500). N must be a positive, finite number. |
| `--declared-capital` | Size the budget from the declared capital alone ($400). Cannot be combined with `--float-in-force`. |

One of the last two is required. Without one, the tool stops with a usage error (exit code 2) and reads nothing.
A float that is not above the declared capital does not shrink the budget (`lab_budget` takes the larger).
The file and the console then say "declared capital".

| Exit code | Meaning |
|---|---|
| 0 | The file is written. |
| 2 | Refused. `--out` is inside `--data-dir`, or `--data-dir` is not a directory, or the options are wrong (no budget flag, both flags, a bad number). Nothing was read or written. |
| 3 | The data cannot be used. The reason is printed. Nothing is written. |

The tool never writes under `--data-dir`. It does not use the network, a model, a ledger or a broker.
It writes the output atomically (a temporary file, then a rename).
Expected run time on this machine: about 3 to 8 minutes. It prints progress.
Before the review fixes, a rehearsal on synthetic data of the real size (8 years of tape with both splits,
6 recorded book sessions) took 2.3 minutes and 1.3 GB. Each further book session added about 10 seconds.
The fixes add a few seconds. That was not re-measured at full size.

### Writer and reader

* **Writer:** this CLI. You run it by hand, after the close. Nothing schedules it.
* **Reader:** `tbot.strategy_space.evidence.load_backtest` (group G3a). The gate uses the samples.
  The Strategies page shows the result through `view.json`.
* **Restart:** the file is committed. A restart changes nothing. A stale file is shown with its `generated_at` and `git_sha`.

## 2. What it reads

| Data | Where | What the tool does |
|---|---|---|
| Underlying tape | `databento_cache/timeseries.get_range.*.bin`, kept only if the first line is `ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume` | Looks only at files with that name pattern. Keeps one only when its first line is that header. The OPRA files beside them have other headers and are skipped. |
| Daily bars | `replay_captures/20260925T000740Z/history_daily.json` | Newest first in the file. Split-adjusted. |
| Option books | `parquet/option_book/date=*/` | Uses only rows with `source == webull_chain`. |
| Webull minute bars | `bars/webull-YYYY-MM-DD.jsonl` | Read with `BarBook.load_bars`. |

### Rules for the tape (each has a test named after the mistake)

1. A row with any price above 1,000,000 dollars is a sentinel (9223372036854775807). It is dropped and counted.
2. Prices are integers times 1e-9. The tool multiplies by 1e-9.
3. Only the regular session stays. The session comes from the exchange calendar, so an early close (13:00) is right.
4. The tape is **not split-adjusted**. The tool finds each split in the data.
   It compares the tape's session closes with the daily file. It then asserts the ratios are 5 and 3 within 1%.
   It divides each earlier price by the product of the splits still to come (15 before the 5:1, 3 between the two, 1 after).
   It never uses a typed split date. The default path takes both splits.
5. Missing minutes stay missing. The count is in `data.minutes.missing_minutes`.
6. `instrument_id` is never used as a key.

## 3. The two tiers (never pooled)

| | Underlying tier | Option tier |
|---|---|---|
| Unit | basis points (bp) on TSLA | dollars per contract |
| History | full tape (2018-09 to 2026-09) | recorded `webull_chain` sessions only |
| Entry | open of the bar after the signal | the ask of the contract `select_contract` picks |
| No entry | inside the session-end flatten window (from 15:39; from 12:39 on a 13:00 close) | the same window |
| Exit | close of the bar stamped min(entry + 60 min, 15:40 ET, last minute) | the live `should_exit`, sold at a later bid |
| Cost | minus the measured hurdle `h` | the real spread and the real fees |
| Says | whether the direction holds | what the option earned |

## 4. The underlying tier

For each fire of each side:

1. **Entry.** The open of the first 1-minute bar at or after `signals.actionable_at`.
   Intraday fire: the next minute. Daily or weekly fire: the next session's 09:45 bar.
2. **The fire can expire.** If the entry bar is later than the action window, the fire is skipped.
   The window is 2 minutes (intraday) or before 10:00 (daily, weekly). A live entry would expire the same way.
3. **The engine may refuse it.** The live engine opens nothing inside the session-end flatten window
   (`tbot.risk.exits.too_late_to_open`). That is the last 21 minutes: the 20-minute flatten plus one 60-second cycle.
   It is 15:39 on a normal day and 12:39 on a 13:00 early close. A fire that enters there is skipped.
   The tool asks `too_late_to_open` itself for each bar. It does not copy the arithmetic.
4. **Exit.** The close of the bar *stamped* `min(entry + 60 min, 15:40 ET, session's last minute)`.
   The bar stamped 15:40 closes at 15:41, so the longest hold is 61 minutes.
   If that bar did not print, the tool uses the last bar before it (the last price printed).
   If that bar is more than 2 minutes early, the fire is skipped.
   On a 13:00 close the exit is the bar stamped 12:59, which closes at 13:00. The live flatten starts at 12:40.
   **The designer must ratify this reading.** The pre-registration says `min(entry + 60 minutes, 15:40 ET)`.
   The reading is disclosed here, in `method` and in a test (`test_the_exit_ran_past_the_1540_cutoff`). It is not tuned.
5. **Outcome.** `+(exit/entry - 1)` in bp for a call. `-(exit/entry - 1)` for a put. Then **minus the hurdle `h`**.

Every fire is either scored or counted in `skipped`. The tests check this.

| `skipped` key | Meaning |
|---|---|
| `no_actionable_time` | `actionable_at` returned `None`. |
| `outside_the_tape` | The entry time is after the last bar. |
| `no_bar_in_that_session` | The session has no bar at or after that time (for example, a fire at the close). |
| `no_bar_inside_the_action_window` | The next bar is later than the window. |
| `entry_inside_flatten_window` | The live engine would not open it (see step 3). |
| `no_time_to_hold`, `no_exit_bar` | The exit moment has no usable bar. |

### Folds

* Daily and weekly strategies: calendar years (`2024`).
* Intraday strategies: Monday-Friday weeks (`2026-W45`, ISO week).
* `fold_labels`, `fold_means`, `fold_counts` list **only folds with 5 or more fires**.
  A fold with 4 fires is not a period. Left-out folds are summed in `folds_below_min`.
* The fold is the session of the entry.

### Overlap

A strategy that fires every few minutes holds overlapping 60-minute positions.
`n_non_overlapping` is the number of fires a one-position-at-a-time book could take.
The pre-registered gate uses `n`, not this number. The console prints both, side by side.

**A fast signal's `n` is not independent.** This was measured on 3 Nov 2026 in a throwaway simulation.
It is not in the repository. The set-up: a driftless random walk of 1-minute returns (5 bp each),
a call on the EMA9 cross above EMA21 of the 1-minute closes, a 61-minute hold inside the session,
120 sessions, 5,000 runs on each of two seeds. The fold check was left out.

| Count used as `n` | Runs called ELIGIBLE (no edge exists) |
|---|---|
| Every fire (mean 912 fires) | 2.8% and 3.1% |
| Non-overlapping fires only (mean 441) | 0.3% and 0.4% |
| What the bound promises (z = 2.77) | 0.28% |

So for a 1-minute signal the bound with `n` = every fire is about ten times too easy to pass.
The reason is the overlap: neighbouring holds share most of their price path.
The rule in `docs/strategy-space.md` section 5 stays as written. A change needs the designer
and group G3a (the gate): for example a day-block `n`, or the gate on `n_non_overlapping`.
Until then, read `n_non_overlapping` before you trust `n` for any signal that fires more than once an hour.

## 5. The hurdle `h`

`h` is measured. It is never a typed number.

1. Take every regular-session snapshot of the recorded `webull_chain` books.
2. For each snapshot and each direction, find the contract `opening_drive.select_contract` picks
   under the paper defaults of `tbot.config` (`load_config({})`: no environment is read).
3. Compute `(ask - bid + round-trip fees per share) / (|delta| x spot) x 1e4`.
4. `h` is the **median** over all picks.

`backtest.json` stores `hurdle.bp`, `hurdle.how`, `hurdle.window_first`, `hurdle.window_last` and `hurdle.n`.
It also stores the quartiles, the snapshot count, the picks per side, `hurdle.budget_dollars`,
`hurdle.float_in_force` (`null` for the declared capital) and `hurdle.budget_basis` (words, for example `float in force $5,000`).

The tool exits with code 3 and the reason, and writes nothing, when:

* no book exists, or no pick exists;
* more than 1% of the snapshot reads failed (`MAX_PICK_ERROR_FRACTION`). Each snapshot is read twice, once per side.
  Fewer failures are counted in `hurdle.pick_errors` and printed as a WARNING at the end.
  More would make the median a subset nobody chose.

The pick uses the per-contract budget of `lab_budget`. With the declared capital (1,000) and 40% that is **$400**.
With `--float-in-force 5000` it is $1,500 (the paper cap). A bigger budget picks a higher delta and a smaller `h`.
**The two give very different hurdles.** The live selector sizes from the float in force, not from the declared capital.
That is why the budget flag has no default, and why the console prints the budget on its last line.
Both runs on a synthetic book are in `test_the_float_in_force_never_reached_the_hurdle_or_the_lots`.

## 6. The option tier

For each fire on a session that has a `webull_chain` book **and** Webull minute bars:

1. The signals run on the Webull minute bars (the bars the live bot uses).
2. The entry snapshot is the first one whose quotes were true at or after the fire is actionable.
   (A quote is placed at `ingest_ts - data_age_s`, never at capture time.)
   A fire with no snapshot inside the action window expires.
3. **The engine may refuse it.** If the entry snapshot is inside the session-end flatten window
   (`too_late_to_open`, judged on the entry snapshot's time, not on the signal's), the fire is skipped.
   The live engine returns before it proposes. Scoring it would count a round trip that the selector never takes.
   A fire before the window is a real trade: a lot bought at 15:38 is flattened at 15:40, and that loss is the strategy's.
4. The contract is the pick of `select_contract` for the side. The cost gate is part of that pick.
   Each quote carries its own venue stamp (`quoted_at = ingest_ts - quote_age_s`), so a quote stamped
   before the open is refused, as it is live. No contract passes: `skipped.no_contract`. The fire is never scored.
5. The lot is bought at the **ask**.
6. The tool walks later observations of that contract. `Lot.observe` asks the live `should_exit`.
   It decides on one observation and sells into the **next** one at its **bid**.
   It uses only observations inside the regular session and inside the day of the buy.
7. Fees come from `tbot.broker.fees.round_trip_fees` on the exit date.
8. If the recording ends before the exit rules finish, the lot is not scored (`skipped.data_end`).
9. **A recording gap is not a market outcome.** CLAUDE.md section 5 excludes degraded periods.
   `option_book_replay` measures one as the longest silence from the buy, through each observation the exit
   rules were given, to the observation the lot was sold into. It is degraded when that is more than
   three cycles: 180 s at the paper defaults. The tool uses the same constant. A lot with such a gap is not
   scored (`skipped.recording_gap`). The live bot would have decided inside the hole, on books this tier never had.
   A silence of exactly 180 s is allowed. The CLI prints how many fires were left out for this, as a NOTE
   on stderr after the summary.
10. If one lot cannot be replayed (an unreadable row), it is counted (`skipped.replay_error`) and logged.
    The run goes on. The CLI prints a WARNING at the end. The hurdle does the same (`hurdle.pick_errors`).

Two fires on the same snapshot and side buy the same contract at the same price.
The tool replays that lot once and gives the result to both. They are not independent evidence.

| `skipped` key | Meaning |
|---|---|
| `no_actionable_time` | `actionable_at` returned `None`. |
| `session_not_recorded` | The fire is on a day with no `webull_chain` book and Webull bars. |
| `book_unreadable` | The day's book rows could not be loaded. |
| `no_snapshot_after_the_signal` | No snapshot was true at or after the signal. |
| `no_snapshot_inside_the_action_window` | The first snapshot is later than the window, or outside the regular session. |
| `entry_inside_flatten_window` | The live engine would not open it (step 3). |
| `no_contract` | No contract passed every stage, the cost gate included. |
| `no_observation_after_the_buy` | The recording holds no two-sided observation of the contract after the buy. |
| `data_end` | The recording ended before the exit rules finished. |
| `recording_gap` | The recording was silent for more than three cycles between the buy and the sale (step 9). |
| `replay_error` | One lot could not be replayed. It is logged. |

### Why `Lot` and not `ExitLadder`

`ExitLadder` gives `should_exit` 12 of the 18 arguments the engine gives.
Three of the six it leaves out are `quote_age_s`, `printed_bid` and the give-back verdict.
The QUICK_PROFIT and GIVEBACK rungs read those three. Both rungs are on at the paper defaults.
Through `ExitLadder` they can never sell. `Lot` follows `ExitLadder` step for step and adds the three
(and `trail_sized_this_cycle`). `peak_bid` (the loser cut, off) and the MACD/RSI verdict stay unfed.
The live shadow book does the same, so its closed trades can join this tier.
Tests: `test_the_option_replay_never_sold_a_quick_profit` and the `test_the_option_replay_never_*` group.
Each one fails when `Lot` stops giving `should_exit` one argument (the give-back, the chart exit, the trail,
the hold extension, the theta) or one of its two session guards (no sale after the close, none on another day).

### The age the exit rules read

The rungs that sell early read the age of the quote. A quote older than 30 s is withheld from them.
The live engine reads the **worse of two**: the row's own venue stamp and the book's `data_age_s`
(`ChainSnapshot.quote_age_for`). `Lot` reads the same (`live_quote_age_s`). A fresh row on an old book is withheld.
A row with no stamp of its own is withheld too. Live would age it at the oldest stamp in its book.
The replay is stricter on that one case. The age of the greeks' solve time (`priced_age_s`) is not read.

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
| `hurdle.*` | Section 5, including `budget_dollars`, `float_in_force` and `budget_basis`. |
| `data.minutes` | Rows read, sessions, missing minutes, dropped rows, the splits found. |
| `method` | The method in words. |

Floats that are NaN or infinite are written as `null`. Every time is an ISO string with a zone.
`git_sha` is `git rev-parse HEAD` of this checkout, or `"unknown"`.

## 8. How to read it on day one

* Expect the gate to refuse most or all sides. That is a result, not a fault.
* The option tier has a short window. Most sides have `n < 30` there. The gate then uses the underlying tier.
* 36 sides are tested together. Some will look good by luck. The corrected bound (z = 2.77) is the guard.
* For a signal that fires often, `n` overstates the evidence (section 4, Overlap). Read `n_non_overlapping`.
* A side with no fires has empty lists. It is not a zero.
* Read `hurdle.n`, `hurdle.window_*` and `hurdle.budget_basis`. A hurdle from 3 sessions is a weak number.

## 9. What is not done (stated, not hidden)

1. **No volatility surface offline.** The rich-expiry skip is not replicated. `select_contract` runs with `vols=None`.
2. **Held and cooled-off contracts are empty.** A live selector may refuse a contract the backtest picks.
3. **The exit rules are the paper ones from `config`.** Per-position variants (`_rules_for_position`), the
   same-day flatten on earnings days (15:30 on release days) and the loser cut are not modelled.
   `peak_bid` and the MACD/RSI verdict are not fed. The flatten window is the normal one (20 minutes + 1 cycle).
4. **The quote age is the worse of the row's stamp and the book's age** (section 6). A row with no stamp
   is withheld, where live would age it from its book. The greeks' solve age is not read.
5. **S-PULLBACK and S-BRK20D** read their daily levels from daily bars built from the same tape
   (`bars.daily_from_minutes`). `signals` reads one `"1d"` series, so S-PULLBACK's SMA50 comes from that series too,
   not from the daily file. `daily_from_minutes` drops a session that has a missing minute.
6. **Daily and weekly specs** have almost no option-tier fires. The daily file ends on 2026-09-24.
7. **No fill, no interpolation.** A missing minute is a missing minute.
8. **No finality grace and no cycle delay.** A signal is actionable at its bar's close.
   Live waits about 5 seconds more for the Webull bar to be final.
   The selector also runs once per 60-second cycle. So a live entry is later than this one
   by up to about 65 seconds, and by about half a cycle (30 s) on average.
   Both tiers are optimistic by that amount. It is not measured.
   It matters most for the 1-minute signals (S-EMA921M1, S-PULLBACK, S-BRK20D, S-BRK12M30), where one minute is a large part of the hold.
   The `method` text in the file says the same.
9. **Fills are not capped by displayed size.** The lot is one contract. It sells at the printed bid.
   There are no partial fills. A bid with a displayed size of zero would still fill here.
10. **The exit clock** is the bar stamped `min(entry + 60 min, 15:40 ET, last minute)`. See section 4, step 4.
    It needs the designer's ratification.
11. **The sample is small.** No threshold in this file is tuned on the results.

## 10. Changes after the pre-registration (dated, with the reason)

`docs/strategy-space.md` says that a rule changed after the results are seen must say so.
No `backtest.json` has been committed yet (3 Nov 2026), so no rule below was changed after a result was seen.
Review found each one on 3 Nov 2026. They are in the harness, not in the signals or the gate.

| Change | Reason | Effect |
|---|---|---|
| Both tiers refuse an entry inside the session-end flatten window. The underlying tier used to stop at 15:40. The option tier had no limit. | Section 2, rule 7: "live entries must match what the backtest measured". The live engine opens nothing there. | Underlying: loses the 15:39 bar start (1 of 390 entry minutes) and the last 21 minutes of a 13:00 close. Those were holds of 21 minutes or less. Option: loses fires from 15:39. Each was a lot sold by the flatten within two cycles: the spread and the fees, nothing else. |
| A lot with a recording gap over three cycles is not scored. | CLAUDE.md section 5: degraded periods are excluded. | Some option-tier lots move from `samples_dollars` to `skipped.recording_gap`. |
| The exit rules read the worse of the row's age and the book's age. | The live engine does. The shadow book's trades are pooled into this tier. | A quick profit or give-back off a fresh row on an old book is withheld. |
| The budget flag is required. | The default measured a selector that no longer exists. | A run says which budget it used. |
| A hurdle with over 1% failed reads is refused. | A median over a subset nobody chose is not a measurement. | Exit code 3 instead of a file with a warning. |

## 11. Tests

All in `tests/test_strategy_space_backtest.py`. Fixtures: `tests/strategy_space_backtest_support.py`.

| Test | The mistake it catches |
|---|---|
| `test_the_tape_was_used_without_split_adjustment` | A 5:1 split made a false RSI fire. |
| `test_the_second_split_was_applied_on_the_first_splits_basis` | The default two-split path divided the middle of the tape by the first split's ratio. |
| `test_the_default_splits_were_never_run_through_the_cli` | Every CLI test passed `expected_splits=()`; the real run takes the default. |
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
| `test_the_underlying_tier_entered_inside_the_flatten_window`, `test_the_entry_limit_was_not_the_live_predicate` | An entry the live engine refuses was scored, or the tool's window differed from `too_late_to_open` at some bar. |
| `test_a_stale_signal_was_bought_late`, `test_an_option_entry_waited_past_the_action_window` | A fire was entered after its window. |
| `test_the_tiers_were_pooled` | Basis points and dollars were mixed. |
| `test_a_guessed_hurdle_was_written_when_the_books_were_missing` | A typed hurdle replaced a measurement. |
| `test_the_hurdle_was_measured_from_the_picks_the_selector_would_make`, `..._blended_two_sources`, `..._outside_the_regular_session` | The hurdle was a mean, mixed sources, or counted after-hours books. |
| `test_a_hurdle_from_a_book_that_mostly_failed_to_read_was_written` | A hurdle was written from a book where over 1% of the reads failed. |
| `test_the_selection_prefilter_changed_the_pick` | The array prefilter changed `select_contract`'s answer. |
| `test_the_prefilter_cut_the_traded_expiry_window` | The prefilter's expiry cap was short of `max_dte` (90). Every snapshot holds only 60 to 91 day contracts. |
| `test_a_run_silently_used_the_declared_capital_budget` | A run used the $400 budget without saying so, or the flag was ignored. |
| `test_the_float_in_force_never_reached_the_hurdle_or_the_lots` | `run` gave the float to one measurement and not the other. |
| `test_the_cli_wrote_under_the_data_dir` | The CLI changed the data directory. |
| `test_a_partial_file_was_left_after_a_failed_write` | The output was not atomic. |
| `test_the_option_tier_bought_at_the_mid_instead_of_the_ask` | The lot was bought at the mid. |
| `test_an_option_exit_did_not_go_through_should_exit` | The exit was not the live function, or sold on the decision's own book. |
| `test_the_option_replay_never_sold_a_quick_profit` | The quick-profit rung could not fire. |
| `test_the_option_replay_never_gave_back_a_winner` | The give-back rung could not fire. |
| `test_the_option_replay_never_sold_on_the_chart_exit` | The chart-reading exit could not fire, or fired on a loss. |
| `test_the_option_replay_never_trailed_a_winner` | The trailing stop could not fire. |
| `test_the_option_replay_never_held_a_trending_lot_past_the_clock` | The trend did not extend a hold past the clock. |
| `test_the_option_replay_charged_a_published_theta_as_unknown` | A published theta was charged as unknown, or an unknown one as free. |
| `test_the_option_replay_sold_a_lot_after_the_close`, `..._on_another_day` | A lot was sold on a book outside the session or on another day. |
| `test_the_lot_and_the_ladder_disagreed_with_the_extra_rungs_off` | `Lot` drifted from `ExitLadder` (stop, target, time, session end) when the extra rungs are off. |
| `test_a_recording_gap_was_scored_as_a_market_outcome`, `..._before_the_first_book_after_the_buy_was_scored` | A lot was scored across a silent recording (180 s allowed, 181 s not; counted from the buy). |
| `test_lots_left_out_for_a_recording_gap_were_not_said_on_the_console` | The CLI left out lots for a recording gap and did not say how many. |
| `test_a_fresh_row_on_an_old_book_sold_a_quick_profit` | The exit read the row's age and not the worse of it and the book's. |
| `test_the_option_tier_scored_a_fire_the_engine_refuses`, `..._judged_the_flatten_window_on_the_signal_instead_of_the_entry` | A fire inside the flatten window was scored, or the window was judged on the wrong clock. |
| `test_a_fire_with_no_affordable_contract_was_counted_as_a_trade` | A fire with no contract was scored. |
| `test_a_fire_was_entered_on_a_book_older_than_the_signal` | The entry book was true before the signal. |
| `test_a_quote_stamped_before_the_open_was_picked` | A quote from before the bell was bought in the first minutes. |
| `test_one_unreadable_lot_ended_the_whole_run` | One bad lot or snapshot stopped the run, or was hidden. |
| `test_a_price_was_compared_with_a_level_from_another_source` | A 1-minute price was compared with a level from the daily file. |
| `test_a_fire_vanished_between_the_library_and_the_sample`, `test_the_option_tier_lost_a_fire_...` | A fire was neither scored nor counted. |
| `test_a_weekend_fire_was_entered_before_the_next_session` | A Friday fire was actionable on Saturday. |
| `test_a_naive_timestamp_was_read_as_utc` | A naive time was accepted. |
