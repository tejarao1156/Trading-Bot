# HANDOFF: F16, the market lane (SPY and QQQ one-minute bars, record only)

Branch `ll/p24-market-bars`, from `c349e90f` (the live `base_tsla`). Built 24 Nov 2026, 03:31 to about 04:45 ET (the market is closed; no test run after 09:25 ET).
Brief: `docs/audit/research/spy-qqq-market-reading-2026-11-24.md` (ends `confident: yes`).
Operator approval (as the coordinator gave it, NOT checked against the transcript by this builder): 24 Nov 2026, 03:04:26 ET,
"I'm good with what all you suggested", after he was told it partly reverses his 19 Nov 2026 removal of SPY and QQQ requests (N13).

**Fix round of 24 Nov 2026 (after `REVIEW.md`, MERGE AFTER FIXES, 0 blocking): section 10.** Code head after the fix round: `5786b8fb`. F1 (the approval is a reading) is left to the integrator, as ordered.

## 0. Read this first: three places where the code disagrees with the brief

1. **No `market_bars` health row is registered. The brief's remedy does not do what the brief wants.** The brief (5.4 and Q6) says: register a
   non-critical `market_bars` row and add a test that "a dead lane never lowers the capability level". But
   `SourceRegistry.group_impaired` (`src/tbot/ops/health.py`) puts EVERY registered source that is not HEALTHY or UNKNOWN on the impaired list,
   critical or not, and the ladder then drops to `L3_REDUCED` ("impaired: market_bars"), which caps confidence at 0.75 for every strategy
   including `long_term`'s real paper trades. A dead record-only lane would have shrunk real paper trades (the existing `webull_bars` row has
   the same effect, by design: its comment says "a degraded source lowers the desk to L3"). So the lane registers NOTHING. It keeps its own
   counters (`MarketLane.status()`), logs a WARNING after 3 asked cycles in a row with no usable answer, and one INFO summary an hour.
   `tests/test_market_lane_wiring.py::test_a_dead_market_lane_changed_the_capability_level` pins BOTH halves: the premise (a registered non-critical
   dead source drops the level to L3, so the build must not register one) and the lane (dead for hours: registry and level unchanged; the
   module calls no `register`, no `record_failure`). **If you want a page row, it needs a display-only row that is NOT in the registry
   (a change to `web/api.py` and the page, not built).**
2. **The `tests/test_market_reading_claude_md_entry.py` of the brief's list is not built**: the entry is CLAUDE.md text, which this builder may not
   edit. Section 9 below is the draft; the join writes the entry and the test (wording pins and the revert order of section 7).
3. **A brief test name was wrong for what it must hold.** `test_the_market_lane_ran_before_the_exit_stage` is built as
   `test_the_market_lane_ran_before_the_tick` (the mistake is running the lane BEFORE the tick; the test requires tick, then watcher, then lane).

Other small departures, all in the brief's spirit: `market_lane_allowed` carries the reporting-process, data-folder, bars-switch and reader checks
too (the app's `_build_market_lane` only logs and builds); the lane yields to "its own breaker" through the gate AND the reader, so a held cycle is a
recorded `serve` line (answered false, reason in `problem`) and never a bar; the lane never runs outside 09:30 to 16:05 ET (the book's own finalising
request is 120 s after the bell and may take three attempts).

## 1. What changed

| Piece | File | What |
|---|---|---|
| The request | `src/tbot/data/webull_quotes.py` | `MARKET_BARS_SYMBOLS` ("SPY", "QQQ"), `MARKET_BARS_CATEGORY` ("US_ETF"), the lane's breaker constants, state in `__init__` (with one small lock: the request runs on a daemon thread), `market_bars_fetch(symbols, count, *, now)` and `market_bars_breaker_reason()`. **A NINTH SDK call site.** Its own breaker: 3 failures give 300 s, one 429 gives 900 s; it shares NOTHING with `_failures` (the shared pair), `_bar_*` (TSLA bars) or `_shadow_bars_*` (the watcher). The symbols must be exactly the ordered pair; each group is read only by its OWN `symbol` (the single-symbol "lone un-named group is this symbol's" rule is not used: it would hand one group to both symbols). A missing group is `None` for that symbol and is not a transport failure. Its log lines say `market bars` so no board pattern reads a lane 429 as the chain's or the TSLA bars' (`test_a_market_lane_429_line_was_counted_as_the_chains_or_the_bars_429`). |
| The lane | `src/tbot/data/market_lane.py` (new, bot-loaded) | `market_lane_allowed` (the switch, the pin's second lock, reporting process, data folder, bars switch, reader), `MarketLaneGate` (yields to the TSLA chain, the TSLA bars reader and its own breaker; own window `market_bars.json`, 6 sends in 60 s; does NOT read the option window), `_WallDeadlineBatch` (one daemon thread, one flight, deadline 8 s / 15 s for a history, cut to the room left less 1 s, no request with under 2 s of room, a late answer discarded, ERROR after 600 s), `MarketBarReader` (the two methods `WebullBarBook` needs over ONE batch: the first call of a cycle sends it, the second is cached; a failed batch is cached as no answer, no second request; the count is the larger of the book's and the other symbol's own need), `MarketLane` (two `WebullBarBook`s, sources `webull-SPY` and `webull-QQQ`, over one `BarBook`). |
| The loop | `src/tbot/app.py` (small; `hunks/app-py-market-bars.patch`) | `Application.market_lane`, `_build_market_lane` (boot line ON or OFF with the reason), `_run_market_lane`, one try-guarded step in `run_once` right after the watcher: `_tail_may_run("market_lane", ..., need=TAIL_NETWORK_MIN_ROOM_S, resumable=True)`. One import line (ruff moved it into place). |
| The switch | `src/tbot/config.py`, `src/tbot/web/api.py` | `market_reading_enabled` (DEFAULTS True), `MARKET_READING_PINNED` (False at every door on prod and with real-money credentials, judged with `is not`), `MARKET_READING_ROLLBACK` (kept by `standing_rollback_rows`), the Switches text. The key is new: nothing to clear at deployment. |
| Tests | see section 3 | 3 new files, 5 edited (2 pins 8 to 9, 3 dated sentences). |

The MACD/RSI watcher, `watch_bars.py`, `engine.py`, `risk/`, `paper_trading/` and the TSLA bar book are NOT edited.

## 2. Request cost

ONE batched request per cycle in session = 390 a session (about 1 a minute). **Since the fix round (F4) the reader sizes the request:** 1,200 bars only while a symbol has
NO bar at all (none delivered in this process and none stored on disk), else the larger of the two symbols' `max(10, minutes since the newest bar + 3)`. At the first live
restart the stored bars (20 Nov and earlier) are older than 1,200 minutes, so that request is still 1,200 bars (about 3 sessions of backfill, written as late-final copies,
file dates 23 and 24 Nov expected); a later restart asks only for the minutes it missed. A symbol that the venue answers without, for 3 asked cycles in a row, stops
setting the size (10 bars) and is asked for its long history once every 30 minutes.
With the TSLA bar book the bars endpoint sees about 2 a minute: 3.3% of 60 per 60 s (0.7% of 300). The old lane sent 2 a cycle. No ledger counts the
TSLA book's bars requests (the brief's Q3; not changed): the lane's own window `market_bars.json` (beside the chain's ledgers) counts only the lane.

## 3. Tests (named after the mistake) and results

Four new files (the fourth is the fix round's, section 10), 102 functions, 145 cases with the parametrized ones (39 + 57 + 30 + 19), all passing on the fix-round code head `5786b8fb`; the three files below were run on `cd08e885` first:

* `tests/test_market_bars_fetch.py` (26 functions): the request path. `test_the_market_lane_sent_two_requests_for_two_symbols`,
  `test_the_market_lane_asked_for_a_symbol_other_than_spy_or_qqq` (13 lists), `test_the_market_lane_asked_in_the_wrong_category`,
  `test_the_market_lane_paged_back_in_time`, `test_a_naive_time_was_read_as_utc`, `test_a_market_lane_429_opened_the_shared_breaker`,
  `test_a_market_lane_429_opened_the_tsla_bars_breaker`, `test_a_market_lane_failure_shut_the_watchers_tsla_look`,
  `test_a_watcher_429_opened_the_market_lane`, `test_a_tsla_bars_429_opened_the_market_lane`, `test_a_market_lane_429_line_was_counted_as_the_chains_or_the_bars_429`,
  `test_a_missing_group_counted_as_a_transport_failure`, `test_an_unnamed_group_was_read_as_both_symbols`, `test_a_symbol_came_back_in_the_other_symbols_group`,
  `test_a_delay_the_venue_did_not_declare_was_read_as_real_time`, `test_a_recorded_etf_batch_answer_was_read_wrongly` (the 5 Oct 2026 recorded answer),
  `test_the_market_lane_added_an_order_site` (AST: nine call sites; the ninth names the category constant and the list), and others.
* `tests/test_market_lane.py` (38 functions): the lane. `test_a_hung_market_request_held_the_loop`, `test_the_wall_followed_the_room_the_cycle_had_left`,
  `test_a_second_market_request_was_sent_while_the_first_still_hung`, `test_a_late_market_answer_was_written`, `test_a_failed_market_request_was_recorded_as_flat`,
  `test_a_yielded_market_cycle_wrote_a_bar`, `test_the_market_lane_sent_while_something_was_held` (chain, TSLA bars, own breaker),
  `test_the_market_lane_sent_with_its_own_window_spent`, `test_the_market_lane_counted_the_option_window`, `test_the_market_lane_wrote_the_chains_request_ledger`,
  `test_a_delayed_market_bar_was_recorded_under_the_real_time_label`, `test_the_market_lane_wrote_to_the_tsla_bar_file`, `test_an_etf_file_matched_the_tsla_panel_glob`,
  `test_the_market_lane_asked_outside_the_session` (13 times, the calendar: Thanksgiving, a Saturday, the 13:00 early close), `test_the_market_lane_ran_with_under_two_seconds_left`,
  `test_a_symbol_that_was_missing_from_the_answer_starved_its_own_catch_up`, `test_a_session_of_cycles_sent_one_request_each_and_healed_after_a_429` (a whole session
  through the real reader, breaker, gate and books), `test_a_market_bars_final_stamp_preceded_the_request_that_confirmed_it` (the fact a later reader needs), the switch tests
  (`...ran_off_the_switch`, `...ran_with_real_money_credentials`, `test_the_prod_profile_ran_the_market_lane`, `...fell_back_to_the_real_home`, `...ignored_the_bars_switch`).
* `tests/test_market_lane_wiring.py` (23 functions): the loop, the switch, the pin, the reach. `test_the_market_lane_ran_before_the_tick`,
  `test_a_market_lane_that_raised_stopped_the_cycle`, `test_the_market_lane_ran_with_under_ten_seconds_left`, `test_a_skipped_market_lane_was_never_forced`,
  `test_a_dead_market_lane_changed_the_capability_level`, `test_the_boot_never_reported_the_market_lane`, `test_the_market_lane_was_built_and_never_called`,
  `test_the_market_lane_was_built_where_it_must_not_be` (7 cases through `build`), `test_the_prod_profile_ran_the_market_lane` (every door),
  `test_the_market_reading_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints`, `test_the_switches_page_said_nothing_about_the_market_lane` (ASD-STE100 limits),
  `test_the_market_reading_reached_the_live_desk` (every importer in `src`, and a fresh interpreter), `test_the_market_lane_guard_lists_disagreed`.
* Edited with the reason: `tests/test_held_keep_trying_reader.py` and `tests/test_held_read_through_timeout_pause.py` (8 SDK calls to 9); one dated sentence in
  `tests/test_the_watcher_lane_asked_for_a_symbol_other_than_tsla.py`, `tests/test_macd_rsi_watch_bars.py` and `tests/test_macd_rsi_watch_spy_qqq_removed.py`
  (no assertion changed) and one in the docstring of `SHADOW_BARS_CATEGORIES`.

**Runs (every one with `PYTHONPATH=src`, `tbot.__file__` inside the worktree, no `-q`, under a load average of 16 to 59 from other builders):**

* Run 1: 139 test files (every file that names webull_quotes, shadow_bars, watch_bars or macd_rsi_watch; the tail budget; `test_config*.py`; the switch and page tests; the
  data-dir, N13 and r17 guards; every `*cannot_reach*`, `*boundary*` and `*import*` guard; the three new files): 3,218 passed, 2 skipped, 9 failed. **The 9 were mine, and
  are fixed**: 7 `test_a_directory_list_that_covered_a_moved_module...` (my wiring test held an unused list that names the `learning` folder: deleted),
  `test_app_py_still_said_the_watcher_watches_spy_and_qqq` (app.py named SPY and QQQ in my comments: reworded; every app.py sentence that names them must say N13 or removed)
  and `test_exactly_one_place_in_the_live_path_reads_this_module` (the lane's docstring named the reader's module: reworded; only `app.py` and the reader may). The files that held
  them were run again: green.
* Run 2 (on `cd08e885`, the final code head): the other 198 files that name `DEFAULTS`, `standing_rollback_rows`, `enforce_profile`, `_SWITCH_WHAT`, `/api/switches`, `Application(` or `run_once`, plus the three new files: **5,225 passed, 2 skipped, 2 xfailed, 0 failed** (18 min 20 s). Together runs 1 and 2 cover 337 of the test files; the full suite was not run (as instructed).
* `ruff check .` (the root gate): passes. `scripts/validate_requirements.py --dead`: exit 0, the same 201 baseline symbols at `c349e90f` and at the head (none of the lane's).
* The three new files, with the five guard files that failed in run 1 and the five files edited here, run again on `cd08e885`: **473 passed, 2 skipped, 0 failed**.


## 4. Mutation check (each defect put back in a scratch clone, the named test must FAIL)

Method: a scratch clone of the branch (no stash, the file restored with `git checkout --` after each run), the defect edited in, the named test(s) run with `-x`.
**68 defects (the first build's 50, less one that the fix round made obsolete, plus 19 of the fix round), all killed on the fix-round head `5786b8fb`.** History: of the first 50, two showed up as survivors and were repaired, not ignored: (1) "a failed batch is asked again by the second book" survived because my mutant left the `_note` guard in place (two guards stood on the one defect); the mutant now removes both. (2) "the lane is never given to the application" survived (no test built the lane through `build` with a reader): two tests were added. **The reviewer's three survivors (M05, M06, M18) are rows 49, 50 and 51 below (F3) and are killed.** The mutant "the batch asks only the first book's count" went with the old code (the reader no longer uses the book's count); its fix-round form is row 54.
Not killed by a behavioural test, said plainly: the "registers no row" half of `test_a_dead_market_lane_changed_the_capability_level` is an AST check (the behavioural half holds because the lane has no registry at all); the "lane imports the engine (reach)" mutant (it adds a broker import to the lane) is killed by the import-name check of `test_the_market_lane_placed_an_order_or_named_one`, not by a behaviour. The reviewer's equivalent mutant (N12, `flight.abandoned = False`) is not in this list.

| # | Defect put back | File | Test that fails |
|---|---|---|---|
| 1 | 429 on the lane opens the SHARED breaker | `webull_quotes.py` | `test_a_market_lane_429_opened_the_shared_breaker` |
| 2 | 429 on the lane opens the TSLA bars breaker | `webull_quotes.py` | `test_a_market_lane_429_opened_the_tsla_bars_breaker` |
| 3 | the lane shares the watcher's breaker | `webull_quotes.py` | `test_a_market_lane_failure_shut_the_watchers_tsla_look, test_a_watcher_429_opened_the_market_lane` |
| 4 | a symbol list that is not the pair is asked | `webull_quotes.py` | `test_the_market_lane_asked_for_a_symbol_other_than_spy_or_qqq` |
| 5 | the lane asks the stock category | `webull_quotes.py` | `test_the_market_lane_list_and_category_are_the_two_etfs_and_nothing_else, test_the_market_lane_sent_two_requests_for_two_symbols` |
| 6 | a lone un-named group is read as both symbols | `webull_quotes.py` | `test_an_unnamed_group_was_read_as_both_symbols` |
| 7 | a missing group counts as a transport failure | `webull_quotes.py` | `test_a_missing_group_counted_as_a_transport_failure` |
| 8 | one request per symbol (no batch cache) | `market_lane.py` | `test_the_market_lane_sent_two_requests_for_two_symbols` |
| 9 | a failed batch is asked again by the second book | `market_lane.py` | `test_the_market_lane_sent_a_second_request_after_a_failed_batch` |
| 10 | the loop waits for the request (no wall) | `market_lane.py` | `test_a_hung_market_request_held_the_loop` |
| 11 | a second request beside a hung one | `market_lane.py` | `test_a_second_market_request_was_sent_while_the_first_still_hung` |
| 12 | a late answer is served to the next cycle | `market_lane.py` | `test_a_late_market_answer_was_written` |
| 13 | no room check | `market_lane.py` | `test_the_market_lane_ran_with_under_two_seconds_left` |
| 14 | the wall ignores the room the cycle has left | `market_lane.py` | `test_the_wall_followed_the_room_the_cycle_had_left` |
| 15 | the chain hold is ignored | `market_lane.py` | `test_the_market_lane_sent_while_something_was_held` |
| 16 | the TSLA bars hold is ignored | `market_lane.py` | `test_the_market_lane_sent_while_something_was_held` |
| 17 | the lane's own breaker is ignored by the gate | `market_lane.py` | `test_the_market_lane_sent_while_something_was_held` |
| 18 | the own window is ignored | `market_lane.py` | `test_the_market_lane_sent_with_its_own_window_spent` |
| 19 | a send is never counted | `market_lane.py` | `test_the_market_lane_sent_with_its_own_window_spent` |
| 20 | the gate's hold is dropped before the books ask | `market_lane.py` | `test_a_yielded_market_cycle_wrote_a_bar` |
| 21 | a failed request returns a zero bar | `market_lane.py` | `test_a_failed_market_request_was_recorded_as_flat` |
| 22 | a delayed feed is recorded as real time | `market_lane.py` | `test_a_delayed_market_bar_was_recorded_under_the_real_time_label` |
| 23 | the lane writes the TSLA bar file | `market_lane.py` | `test_the_lane_lists_and_the_readers_lists_disagreed, test_the_market_lane_wrote_to_the_tsla_bar_file` |
| 24 | the lane asks outside the session | `market_lane.py` | `test_the_market_lane_asked_outside_the_session` |
| 25 | the lane counts in the chain's ledger | `market_lane.py` | `test_the_market_lane_wrote_the_chains_request_ledger` |
| 26 | the lane's cycle raises into the loop | `market_lane.py` | `test_the_market_lane_raised_into_the_cycle` |
| 27 | a naive clock is accepted | `market_lane.py` | `test_a_naive_cycle_clock_was_guessed` |
| 28 | the prod profile is not checked by the lane | `market_lane.py` | `test_the_prod_profile_ran_the_market_lane` |
| 29 | real-money credentials are not checked by the lane | `market_lane.py` | `test_the_market_lane_ran_with_real_money_credentials` |
| 30 | a missing switch reads as on | `market_lane.py` | `test_the_market_lane_ran_off_the_switch` |
| 31 | a reporting process asks the venue | `market_lane.py` | `test_a_reporting_process_asked_the_venue_for_market_bars` |
| 32 | no data folder falls back | `market_lane.py` | `test_the_market_lane_fell_back_to_the_real_home` |
| 33 | the bars switch is ignored | `market_lane.py` | `test_the_market_lane_ignored_the_bars_switch` |
| 34 | a reader without the lane is accepted | `market_lane.py` | `test_the_market_lane_was_built_with_no_reader_or_a_reader_without_the_lane` |
| 35 | the lane imports the engine (reach) | `market_lane.py` | `test_the_market_lane_placed_an_order_or_named_one` |
| 36 | the prod pin is not enforced | `config.py` | `test_the_prod_profile_ran_the_market_lane` |
| 37 | the rollback row is not kept | `config.py` | `test_the_market_reading_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints` |
| 38 | the default is off | `config.py` | `test_the_paper_account_kept_the_market_lane_it_was_given` |
| 39 | the switch has no description | `api.py` | `test_the_switches_page_said_nothing_about_the_market_lane` |
| 40 | the lane step is not behind a room check | `app.py` | `test_the_market_lane_ran_with_under_ten_seconds_left` |
| 41 | the lane step is never forced | `app.py` | `test_a_skipped_market_lane_was_never_forced` |
| 42 | the lane step shares the watcher's skip count | `app.py` | `test_a_market_lane_streak_leaked_into_the_watchers` |
| 43 | a raising lane stops the cycle | `app.py` | `test_a_market_lane_that_raised_stopped_the_cycle` |
| 44 | the boot says nothing | `app.py` | `test_the_boot_never_reported_the_market_lane` |
| 45 | the OFF reason is not logged | `app.py` | `test_the_boot_never_reported_the_market_lane` |
| 46 | the gate is built without the chain hold | `app.py` | `test_the_market_lane_built_with_the_chain_and_bars_holds_wired` |
| 47 | the lane is never given to the application | `app.py` | `test_the_market_lane_was_built_and_never_called` |
| 48 | the engine imports the lane | `engine.py` | `test_the_market_reading_reached_the_live_desk` |
| 49 | F3 the boot request gets the short deadline (factor 1.0) | `market_lane.py` | `test_a_slow_boot_request_was_abandoned_at_the_short_deadline, test_the_boot_request_got_the_short_deadline` |
| 50 | F3 the own cap is 600 | `market_lane.py` | `test_the_own_cap_of_the_lane_was_not_six` |
| 51 | F3 the gate judges its window at the cycle start | `market_lane.py` | `test_a_gate_clock_that_failed_was_used, test_a_send_was_counted_at_the_cycle_start_not_at_the_send_time` |
| 52 | F3 a naive gate clock is used | `market_lane.py` | `test_a_gate_clock_that_failed_was_used` |
| 53 | F3 a gate clock that runs behind is used | `market_lane.py` | `test_a_gate_clock_that_failed_was_used` |
| 54 | F4 the reader uses the book's own count | `market_lane.py` | `test_a_symbol_that_never_answered_kept_every_request_at_1200_bars, test_the_first_book_was_the_one_that_chose_the_count` |
| 55 | F4 a symbol is never called silent | `market_lane.py` | `test_a_symbol_that_never_answered_kept_every_request_at_1200_bars` |
| 56 | F4 a silent symbol is probed every cycle | `market_lane.py` | `test_a_silent_symbol_was_never_asked_for_again, test_a_symbol_that_never_answered_kept_every_request_at_1200_bars` |
| 57 | F4 a silent symbol is never probed | `market_lane.py` | `test_a_silent_symbol_was_never_asked_for_again` |
| 58 | F4 stored bars are not read | `market_lane.py` | `test_a_restart_asked_the_long_history_for_a_symbol_that_had_stored_bars` |
| 59 | F4 the stored bars are read before the book is seeded | `market_lane.py` | `test_a_restart_asked_the_long_history_for_a_symbol_that_had_stored_bars` |
| 60 | F4 the lane warns every time the symbol misses | `market_lane.py` | `test_a_symbol_that_never_answered_kept_every_request_at_1200_bars` |
| 61 | F4 a symbol that came back stays silent | `market_lane.py` | `test_a_symbol_that_came_back_kept_its_back_off` |
| 62 | F4 the missing-group warning is said every cycle | `webull_quotes.py` | `test_a_missing_group_was_warned_every_cycle` |
| 63 | F4 one silent symbol makes the lane warn as a failed cycle | `market_lane.py` | `test_a_symbol_that_never_answered_kept_every_request_at_1200_bars` |
| 64 | F5 the room skip said every cycle | `market_lane.py` | `test_a_lane_that_only_yielded_said_nothing, test_a_lane_that_yielded_for_lack_of_room_said_nothing` |
| 65 | F5 the room skip said nothing | `market_lane.py` | `test_a_lane_that_yielded_for_lack_of_room_said_nothing` |
| 66 | F5 a gate yield said nothing | `market_lane.py` | `test_a_lane_that_only_yielded_said_nothing` |
| 67 | F5 the end of the session did not end the episode | `market_lane.py` | `test_an_episode_that_spanned_the_close_was_said_again_the_next_morning` |
| 68 | the lane runs before the tick | `app.py` | `test_the_market_lane_ran_before_the_tick, test_the_market_lane_step_followed_the_watcher_in_the_source, test_the_market_lane_was_built_and_never_called` |

(The script is `p24_mutants.py` in the builder's scratchpad; it is not in the branch. The edits are the text in the table's first column; ask for the script if you want it.)

## 5. Bot-loaded: yes

`webull_quotes.py`, `market_lane.py`, `app.py`, `config.py`, `web/api.py` all load in the bot. It needs the bot's restart (while flat, outside 09:30 to 16:00 ET
and 05:45 to 06:15 ET). The model sidecar does not import any of it. Nothing to clear. The independent verifier should read `git diff c349e90f` first.

## 6. The app.py hunk

`hunks/app-py-market-bars.patch` is `git diff c349e90f -- src/tbot/app.py` (121 lines: the import, the field, the step, `_run_market_lane`, `_build_market_lane`,
the `build` call and the `Application(market_lane=...)` argument). Other builders also touch `app.py`: apply with `git apply --check` first. The hunks do not
overlap with the held-read, archive or drive-lock edits (the build call sits right after `_build_macd_rsi_watcher`'s).

## 7. Revert order (tried on a scratch clone)

Tried on a scratch clone of the branch at `3465d557` (twelve commits, `git revert --no-commit`, newest first, then compared the staged tree with `c349e90f`: **empty difference**; if a commit was added after `3465d557` it holds only this file's last edit, and it goes first):

```
git revert --no-commit 3465d557 5786b8fb f514dbd6 cd08e885 cbc06267 e6c9d768 4c6b8ec7 25ef8380 b51c5d0f 9d6e0c13 ad92eeea d347ccc5
```

(`3465d557` is the docs commit of the fix round; `5786b8fb` is the fix round's code; `f514dbd6` is the first docs commit, which adds this file and `hunks/app-py-market-bars.patch`; the other eight are the code commits of the first build. The docs commits touch nothing in `src` or `tests`. The ten code commits alone, without the three docs ones, also revert clean in this order.)
Partial orders tried on the same clone, all newest first, all clean: **the fix round alone** (`5786b8fb`: it gives back the reviewed head's reader, which sizes the batch by the book's count); **the loop only** (`cd08e885 cbc06267 e6c9d768 4c6b8ec7 25ef8380 b51c5d0f`, with or without `5786b8fb` first: it leaves the module and the reader's method, with the lane never built); **the loop and the module** (`5786b8fb cd08e885 cbc06267 e6c9d768 4c6b8ec7 25ef8380 b51c5d0f 9d6e0c13`). A single commit from the middle conflicts (`4c6b8ec7` alone does).
**At the join** the CLAUDE.md commit of this item (and any join fix) goes before all of these. The switch is the way back that needs no deploy: `market_reading_enabled` false, then a restart.

## 8. What a later reader must know (not built here)

* `final_at` of a market bar is the CYCLE clock, and the lane's request leaves 15 to 21 s after it, so `confirmed_by` is later than `final_at` (the tests
  hold 17 s with the fake clock). A reader must take a bar as held from `confirmed_by` (or from a cycle strictly after `final_at`).
* The 09:30 bar is first readable at about 09:32. A reader must refuse a tape whose newest final bar is old, and a `-delayed` file is never real time.
* The batch in session is unproven (the 5 Oct probe was pre-market only). The go-live check settles it (CLAUDE.md draft, below).

## 9. Draft CLAUDE.md entry (for the join; dated; his words as below, read as approval)

- **A record-only market lane: SPY and QQQ one-minute bars, one batched request a cycle (F16, 24 Nov 2026); paper account only, and enforced; it
  partly reverses N13.** One key, `market_reading_enabled`: `True` on paper, `False` on a prod profile at every door. It amends the N13 entry in
  section 2 (the dated sentence at its end).

  **Wave 5 (24 Nov 2026).** [the coordinator names the wave and the join here.] Built on 24 Nov 2026 from `c349e90f` (the live `base_tsla`), on its
  own branch `ll/p24-market-bars`, through every gate of Working practice. The brief is `docs/audit/research/spy-qqq-market-reading-2026-11-24.md`
  (local only; it ends `confident: yes`).

  **The operator's words (Eastern time).** His words that removed SPY and QQQ from the MACD/RSI watcher, copied from the N13 entry: 19 Nov 2026,
  11:07:28 ET: "Can you do spy and qqq from this? I don't want that to trade for spy and qqq, right? Add to a plan, remove it. Research and add to a
  plan." 11:18:29 ET: "Can you check if you're doing unwanted hits apart from tsla? Or we are just using tsla, or spy qqq, are we using that as well?
  If you're using that, can you plan to remove them?" 11:24:23 ET: "Can you do a detail the plan on removing these things? Once a plan, and make sure
  you're 100% sure it's ready to until you're 100% sure. Once done, let me know. We can start removing and do a safe restart." 11:41:46 ET: "So running
  spy and QQ causing the rate limits. Can you check on that?" 20 Nov 2026, 10:23:57 ET: "complete all today and once done safe merge". His approval
  of this lane, after he was told that it partly reverses those words: 24 Nov 2026, 03:04:26 ET, "I'm good with what all you suggested" [the join
  checks this line against the session transcript: the builder was given it by the coordinator and did not]. **Readings, said plainly.** (1) "what all
  you suggested" is read as yes to the brief's design as written: a separate, record-only lane with the defaults of its section 13 (no pre-market look,
  no VIX or VIXY, no per-symbol fallback, no count of the TSLA bars book's requests, the full book format, first-session backfill accepted). He named no
  key and no number. (2) "I don't want that to trade for spy and qqq" stays true: **nothing trades SPY or QQQ.** The lane places no order, records no
  shadow trade and sets no signal; the MACD/RSI watcher stays TSLA-only (`WATCHED_SYMBOLS`, `SHADOW_BARS_SYMBOLS`, `SHADOW_BARS_CATEGORIES` and the three
  N13 guard files are unchanged except for one dated sentence each). (3) "unwanted hits" and "rate limits": the old lane did not cause a 429 (two lines "rate
  limited (HTTP 429)" in the whole log, both on the option scan); this lane sends HALF the old lane's requests (one batch a cycle, not two requests).

  **What changes.** (1) `WebullQuotes.market_bars_fetch(symbols, count, *, now)` (`src/tbot/data/webull_quotes.py`): ONE `get_batch_history_bar` for
  exactly `("SPY", "QQQ")` in `US_ETF`, one-minute bars, no session field, no end time. **A ninth SDK call site**: the two pins of the count move from 8
  to 9 (`tests/test_held_keep_trying_reader.py`, `tests/test_held_read_through_timeout_pause.py`), and `tests/test_market_bars_fetch.py` pins that call
  (the category constant and the list, by AST). **A breaker of its own** (`_market_bars_*`: three failures in a row hold the lane 300 s; one HTTP 429
  holds it 900 s): it shares nothing with the shared pair (the chain, the listing, the stock print, the held read and the entry read stop on it), the
  TSLA bars breaker (the exits and the MACD/RSI rule read those bars) or the watcher's lane. A symbol list that is not exactly the ordered pair is refused
  before any request and is not a failure. A group is read only by its own `symbol` (never "the lone group"), and a symbol the answer does not name is
  `None` and not a transport failure. Its log lines say `webull quotes: market bars ...`, so no board pattern counts a lane 429 as the chain's or
  the TSLA bars' (`test_a_market_lane_429_line_was_counted_as_the_chains_or_the_bars_429`). (2) `tbot.data.market_lane` (new, bot-loaded): the gate
  (`MarketLaneGate`: yields while the TSLA chain is held, while the TSLA bars reader is held, while the lane's own breaker is open and while its own
  window `market_bars.json` is spent, 6 sends in 60 s; it does NOT read the option window), the wall (`_WallDeadlineBatch`: ONE daemon thread, one
  request in flight, 8 s, 15 s for a history of more than 200 bars, cut to the room the cycle has left less 1 s, no request with under 2 s of room, a
  late answer discarded, no second request while an abandoned one lives, one WARNING an episode and an ERROR after 600 s), `MarketBarReader` (the two
  methods a `WebullBarBook` needs, over one batch: the first call of a cycle sends it, the second reads the cache; a failed batch gives both books "no
  answer" and no second request) and `MarketLane` (two `WebullBarBook`s, sources `webull-SPY` and `webull-QQQ`, over one `BarBook`: the format of the 29
  old files, no schema change). (3) `Application.market_lane`, `_build_market_lane` and one step in `run_once` right after the watcher:
  `_tail_may_run("market_lane", ..., need=TAIL_NETWORK_MIN_ROOM_S (10 s), resumable=True)`, in its own `try`, named in the `cycle_late:` line. **After the
  tick**, so it can never delay an exit or an entry; skipped with under 10 s of the cycle left and forced after five skips in a row (the next request asks
  for the minutes it missed, up to 1,200). In session only (09:30 ET to five minutes after the bell, from the exchange calendar; the book's own
  finalising request is 120 s after the bell). (4) The boot says it, on and off, with the reason: `market lane: ON, record only ...` or `market lane: OFF
  (<why>)`. It is off in a reporting process, with no `data_dir` (it writes only under the configured folder), with the host's bar switch `TBOT_WEBULL_BARS` off
  ("off means no bars request from anyone"), with no Webull reader or one without the lane, on a prod profile and with real-money credentials.

  **Request cost.** One batched request a cycle in session: 390 a session, about 1 a minute (the old lane: 2 a cycle, 6,151 per symbol in 21 sessions).
  With the TSLA bars book the bars endpoint sees about 2 a minute: 3.3% of the 60 per 60 s the vendor documents for the Display tier and 0.7% of 300 (the
  tier of his key is not known). The first request after a boot asks 1,200 bars when a symbol has no stored bar or its newest one is older than 1,200 minutes (the first live restart: the old files stop on
  20 Nov) and writes the missing sessions (about three) as late-final copies; a later restart asks for the minutes it missed (the reader sizes the request, the book's own count is not used). The record is
  about 0.95 MB a day for the two symbols.

  **What it does not do, said plainly.** Nothing on the trading path reads it (`test_the_market_reading_reached_the_live_desk`: only `app.py` imports the
  lane, and a fresh interpreter that imports the engine, the risk rules and the proposers does not load it). **It registers no health row.** A source in
  the registry that is not healthy counts as impaired and drops the capability ladder to L3 (confidence ceiling 0.75 for every strategy, `long_term`'s real
  paper trades included), critical or not, so a dead record-only lane would have shrunk real trades; the lane keeps its own counters, logs a WARNING after
  three asked cycles in a row with no usable answer and one INFO line an hour (`test_a_dead_market_lane_changed_the_capability_level`). A reader of the files
  must know: (a) `final_at` is the CYCLE clock and the lane's request leaves 15 to 21 s after it, so the instant the bot held a bar is `confirmed_by`,
  not `final_at`; (b) the 09:30 bar is first readable at about 09:32, so the first two minutes of the session are unknown, and no pre-market look is built;
  (c) a yielded or failed cycle writes no bar (a `serve` line says why), so a hole is unknown, never flat; **the `serve` line of a yielded cycle carries `asked: true` although nothing was sent**
  (the shared bar book writes it for every refresh; the reason is in `problem`), so a count of requests over `serve` lines overcounts by the yielded cycles: count `answered`, or the lane's own `market_bars.json`; (d) a `-delayed` file is never real time. **A symbol that the venue leaves out of its answer is called silent after 3 asked cycles** (the request falls back to the short window, one WARNING `market lane: QQQ has delivered no bar ...`, one INFO when it returns), and **the lane says once, at INFO, when it stops asking** (under 2 s of room, or the gate says no, with the reason) and once when it asks again. **CPU:** about 0.1 s of CPU a cycle for the two books on the loop thread, and about 1.1 s once, at the first request after a boot that writes the backfill (the reviewer's simulation, under load); the wall bounds the request, not this work.

  **Not claimed.** That any market reading predicts TSLA: the repository's own measure (28 sessions, hit rates 0.47 to 0.53, every interval holds 0.50) found
  none, and my credence that a pre-registered market-agreement arm passes is about 3 to 5 percent (an opinion). The lane records; a later reading would be a
  pre-registered shadow arm, not built, and a rule that refuses, sizes or exits on a market reading needs his word and a new entry here. That the batch works in
  session: the one real ETF batch on record is the 5 Oct 2026 probe, pre-market only, four runs; the go-live check settles it (below). That the vendor counts a batch
  as one request, that its window is rolling or which tier his key has. That removing or restoring SPY and QQQ requests changes the missed cycles (N13 says the
  watcher was not the slow step in 3 of the 5 gaps of 18 Nov). That the first-session backfill happens as described (not run). **Not locked to paper in code beyond
  the pin:** `market_reading_enabled` is pinned `False` on a prod profile and with real-money credentials at every door (`MARKET_READING_PINNED`, judged with `is not`;
  the lane checks the exact value and the profile again); the wall, the cap of six, the cadence and the lists are module constants (no row, no `TBOT_*` variable), which a
  prod profile cannot reach because the lane is not built there.

  **Go-live check (the first session after the restart).** (1) The boot line says ON, record only, SPY and QQQ. (2) The first request is a batch of two symbols with
  `count` 1200 and both answer: `bars/webull-SPY-<day>.jsonl` and `bars/webull-QQQ-<day>.jsonl` appear (and the files of 23 and 24 Nov). (3) Over the session both answered in
  at least 95% of the cycles the lane asked; zero HTTP 429; fewer than 20% of cycles yielded. (4) No `cycle_late:` line names `market_lane` for more than 9 s and no ERROR from
  the wall. (5) After the close each file is 0.45 to 0.52 MB. (6) The capability level and the TSLA chain and bar book read as the day before. **If check 2 fails for the batch,
  stop (the row to False) and do not widen: the fallback is one request per symbol, the old proven shape (two a cycle), which is a new build.**

  **Rollback.** One row to SET, not clear: `market_reading_enabled` false (or `TBOT_MARKET_READING_ENABLED=false`), then a restart; `standing_rollback_rows` keeps it through a
  bare `config_sync --apply`. The key is new: nothing to clear. The files already written (`bars/webull-SPY-*`, `bars/webull-QQQ-*`, `market_bars.json`) stay on disk and nothing
  reads them; do not delete them without his word. By commit: `git revert --no-commit 5786b8fb cd08e885 cbc06267 e6c9d768 4c6b8ec7 25ef8380 b51c5d0f 9d6e0c13 ad92eeea d347ccc5` (the code commits of the branch; tried on a scratch clone of the branch head on 24 Nov 2026 with the two docs commits of HANDOFF.md reverted first: clean, the tree equals `c349e90f`; the join adds its own commits first).

  Files: `src/tbot/data/webull_quotes.py`, `src/tbot/data/market_lane.py`, `src/tbot/app.py`, `src/tbot/config.py`, `src/tbot/web/api.py`. Tests: `tests/test_market_bars_fetch.py`,
  `tests/test_market_lane.py`, `tests/test_market_lane_wiring.py`, `tests/test_market_lane_fix_round.py`; changed with the reason: `tests/test_held_keep_trying_reader.py` and `tests/test_held_read_through_timeout_pause.py`
  (the SDK call count, 8 to 9) and a dated sentence in `tests/test_the_watcher_lane_asked_for_a_symbol_other_than_tsla.py`, `tests/test_macd_rsi_watch_bars.py` and
  `tests/test_macd_rsi_watch_spy_qqq_removed.py` (no assertion changed). Tests named after the mistake: `test_a_market_lane_429_opened_the_shared_breaker`, `test_a_market_lane_429_opened_the_tsla_bars_breaker`, `test_a_watcher_429_opened_the_market_lane`, `test_the_market_lane_asked_for_a_symbol_other_than_spy_or_qqq`, `test_an_unnamed_group_was_read_as_both_symbols`, `test_a_hung_market_request_held_the_loop`, `test_a_second_market_request_was_sent_while_the_first_still_hung`, `test_a_late_market_answer_was_written`, `test_a_yielded_market_cycle_wrote_a_bar`, `test_a_failed_market_request_was_recorded_as_flat`, `test_a_delayed_market_bar_was_recorded_under_the_real_time_label`, `test_the_market_lane_wrote_to_the_tsla_bar_file`, `test_the_market_lane_ran_before_the_tick`, `test_a_skipped_market_lane_was_never_forced`, `test_a_dead_market_lane_changed_the_capability_level`, `test_the_prod_profile_ran_the_market_lane`, `test_the_market_reading_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints`, `test_the_market_reading_reached_the_live_desk`, `test_the_boot_never_reported_the_market_lane`, and of the fix round `test_the_boot_request_got_the_short_deadline`, `test_the_own_cap_of_the_lane_was_not_six`, `test_a_send_was_counted_at_the_cycle_start_not_at_the_send_time`, `test_a_symbol_that_never_answered_kept_every_request_at_1200_bars`, `test_a_missing_group_was_warned_every_cycle`, `test_a_restart_asked_the_long_history_for_a_symbol_that_had_stored_bars`, `test_a_lane_that_yielded_for_lack_of_room_said_nothing`.

  *Amended 24 Nov 2026 (F16; to be added at the end of the N13 entry, "MACD/RSI watcher, 20 Nov 2026: SPY and QQQ removed").* "SPY and QQQ removed" no longer means that no SPY or QQQ
  request is sent. A separate, record-only market lane (the entry above) sends one batched `US_ETF` bars request for SPY and QQQ a cycle in session, on his approval of 24 Nov 2026,
  03:04:26 ET. The MACD/RSI watcher itself is unchanged and TSLA-only: it still sends no request in session, holds no SPY or QQQ string, and `shadow_bars_fetch` still refuses SPY, QQQ and
  `US_ETF`. The sentences of N13 about the watcher, the 12 inert dials, the removed machinery and "the bars lane has no symbol allow-list" (amended 21 Nov) stand; "a category that
  is not listed is not asked" is true of `shadow_bars_fetch` only. The text above stays as the record of 20 Nov.

  *Amended 24 Nov 2026 (F16; to be added at the end of the HELD-READ-EVERY-5S entry, "The held read keeps trying", in section 4).* **The sentence "eight SDK request sites in `webull_quotes.py`" (CLAUDE.md, that entry's "The exit decision is untouched" line, about line 3897) is false since this build: it is NINE.** The ninth is the market lane's one batched bars request (`market_bars_fetch`), which has nothing to do with the held read; `tests/test_market_bars_fetch.py::test_the_market_lane_added_an_order_site` pins it, and the two pins of the count in `tests/test_held_keep_trying_reader.py` and `tests/test_held_read_through_timeout_pause.py` moved from 8 to 9 with the reason. The other counts of that sentence (`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`) are unchanged. The text above stays as the record of 22 Nov.


## 10. Fix round of 24 Nov 2026 (after `REVIEW.md`: MERGE AFTER FIXES, 0 blocking)

The coordinator's order: F3, F4, F5 in code and tests (tests first, named after the mistake), F2 as text in the draft entry, F1 left to the integrator.
Tests first, in `tests/test_market_lane_fix_round.py` (19 cases); the code then made them pass; each fix is held by mutants (section 4, rows 49 to 67).

| Finding | What was wrong | What changed | Tests (named after the mistake) |
|---|---|---|---|
| **F3** the three test gaps | The boot request's 15 s deadline (`HISTORY_DEADLINE_FACTOR`), the cap of six (`OWN_CAP_PER_60S`) and the gate's window at the SEND time (`clock=` of `MarketLaneGate`, wired at `app.py:_build_market_lane`) were pinned by nothing (the reviewer's survivors M05, M06, M18). | Tests only. | `test_the_boot_request_got_the_short_deadline` (15 s above 200 bars, 8 s below, cut to the room less 1 s), `test_a_slow_boot_request_was_abandoned_at_the_short_deadline` (real threads), `test_the_own_cap_of_the_lane_was_not_six`, `test_a_send_was_counted_at_the_cycle_start_not_at_the_send_time`, `test_a_gate_clock_that_failed_was_used` (raises, naive, a string, None, behind) |
| **F4** a symbol that never answers set every request to 1,200 bars | One request has one `count`; the first book's count and `_need` of a symbol that never delivered were both 1,200 for ever, so a venue that leaves QQQ out of a batch made about 390 full-size requests with a 15 s deadline and a WARNING each, a session. | `MarketBarReader` sizes the batch itself and ignores the book's count: per symbol, 1,200 only when it has no bar at all (none delivered in this process, none stored: a book is seeded from disk first), else the minutes since its newest bar + 3 (10 to 1,200). A symbol the venue answered without for `SILENT_AFTER_CYCLES` (3) asked cycles in a row is **silent**: the short window (10 bars) sets the size, ONE WARNING, its long history once every `SILENT_RETRY_S` (30 min), one INFO when it delivers again. The missing-group WARNING of `market_bars_fetch` is once per episode too (an INFO when the group returns). A failed cycle for the lane's warning is one in which NO symbol was answered (a symbol left out of an answer is the silent-symbol episode, not a failed cycle). A restart now asks for the minutes it missed, not 1,200, when both symbols have stored bars. | `test_a_symbol_that_never_answered_kept_every_request_at_1200_bars`, `test_a_silent_symbol_was_never_asked_for_again`, `test_a_symbol_that_came_back_kept_its_back_off`, `test_a_missing_group_was_warned_every_cycle`, `test_a_restart_asked_the_long_history_for_a_symbol_that_had_stored_bars`, `test_a_restart_after_days_asked_less_than_the_history_it_needed`, `test_the_first_book_was_the_one_that_chose_the_count` |
| **F5** a lane that only yields is silent | `MarketLane._account` warned only for cycles that were asked. | `MarketLane._episode`: ONE INFO when the lane stops asking (under 2 s of room, or the gate says no, with the reason), one when it asks again ("after N cycle(s) with no request"); the end of the session ends an episode silently. | `test_a_lane_that_yielded_for_lack_of_room_said_nothing`, `test_a_lane_that_only_yielded_said_nothing`, `test_an_episode_that_spanned_the_close_was_said_again_the_next_morning` |
| **F2** CLAUDE.md sentences | See the draft entry below. | Text only. | |

Behaviour change to know: **the first request after a restart is no longer always 1,200 bars.** It is 1,200 only when a symbol has no stored bar or its newest stored bar is older than
1,200 minutes (the first live restart: the old files stop on 20 Nov, so go-live check 2 still sees 1,200). A restart inside a session after a short stop asks for the minutes since the
newest stored final bar, plus 3. The cost is one more read of the tape at the first cycle after a boot (`book.series("1m", ...)`, a few ms).

Not changed, on purpose: F1 (the integrator writes it into the entry and the go-live list), F6 (documented in the entry, the shared book is not changed), F7 to F13 (notes). F5's
wider suggestion (a WARNING when no cycle was asked and answered for 15 minutes) and a display-only page line are not built.

**Runs after the fix round (on `5786b8fb`, `PYTHONPATH=src`, `tbot.__file__` inside the worktree, no `-q`):** 

* The same 337 test files as runs 1 and 2 above (every file that names webull_quotes, shadow_bars, watch_bars, macd_rsi_watch, `WebullQuotes`, `DEFAULTS`, `standing_rollback_rows`, `enforce_profile`, `_SWITCH_WHAT`, `/api/switches`, `Application(` or `run_once`; the tail budget; `test_config*.py`; every `*cannot_reach*`, `*boundary*` and `*import*` guard; the N13, r17 and data-dir guards) plus the four lane files: **8,355 passed, 4 skipped, 2 xfailed, 0 failed** (29 min 54 s, one process, load average 15 to 60 from other builders).
* The four lane files alone (`test_market_bars_fetch.py`, `test_market_lane.py`, `test_market_lane_wiring.py`, `test_market_lane_fix_round.py`): 145 passed.
* `ruff check .`: passes. `scripts/validate_requirements.py --dead`: exit 0, the same 201 baseline symbols as at `c349e90f` (none of the lane's).
* The mutants (section 4): 68 of 68 killed on `5786b8fb`, among them the reviewer's three survivors (rows 49 to 51) and the 19 of the fix round (rows 49 to 67).
* `hunks/app-py-market-bars.patch`: regenerated with `git diff c349e90f -- src/tbot/app.py`; **identical to the first one** (`app.py` was not edited in the fix round).
* Revert orders: section 7 (re-tried on a scratch clone with the fix round).
