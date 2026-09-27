# Fix W1-2: independent verification

(Written to the verifier's worktree copy of `docs/audit/`, because worktree isolation refused a write to the shared checkout. The intended destination is `<repo>/docs/audit/fix-W1-2-verify.md`.)

- Commit checked: `e8284beef799fa65d32efb95fa23def81a025967` (detached), whose parent is `7c4ee68`. It forked from `bdfe5db`.
- Verified 2026-09-24 by an independent verifier in worktree `wf_114a5fc3-294-14`.
- Scope: survivors [17, 21, 22, 23, 26, 27, 28, 29, 30, 32, 33, 34, 35, 36, 38, 39, 40, 42, 44, 45] from `docs/audit/BLIND-RUN-BCD-W1.json`.
- Files changed: `src/tbot/app.py` (+550/-43) and `tests/test_blind_w1_app.py` (new, 33 tests).

## Verdict

**SAFE TO MERGE, with three non-blocking caveats (section 6).** Every check ran green, and the code under test was the code that ran each time:

- ruff is clean.
- The full suite passes at the commit, and again on the clean merge with the current `base_tsla`.
- 32 of 33 new tests failed deterministically when their defect was put back. The 33rd failed 12 times in 15.
- The live ledger replayed cleanly through `rebuild_portfolio` and `build()`, and the result matches the live book to the cent.

**Survivor 36 is NOT fixed.** The commit says so itself. It must not be marked closed on the strength of this merge.

## 1. Lint and the full suite (counts from --junitxml)

| tree | ruff check src tests scripts | tests | failures | errors | skipped |
|---|---|---|---|---|---|
| `e8284be` (the commit as submitted) | All checks passed | 4543 | 0 | 0 | 9 |
| merge of `e8284be` into `base_tsla` @ `25a7fa9` (tree `4ddcebb`, from `git merge-tree`, clean, no conflicts) | All checks passed | 5136 | 0 | 0 | 13 |

The merged tree was extracted with `git archive` into a scratch directory, so no branch was merged or moved. The first merged run reported 5 failures. All 5 were `FileNotFoundError` on `docs/` files, because my first extraction left out `docs/`. After I added `docs/` from the same tree, the rerun gave 5136/0/0/13. `base_tsla` does not touch `app.py` between `bdfe5db` and `25a7fa9`.

## 2. Mutation testing (defect reinstated, named test run, file restored)

The harness is a scratch copy of `src`, `tests` and `pyproject.toml`. Each mutation is an exact string substitution that must match exactly once, and the file is restored afterwards. `tests/test_blind_w1_app.py` passed 33/33 both before the first mutation and after the last restore.

| # | defect reinstated | test(s) that must fail | result |
|---|---|---|---|
| 17 | proposer does not pass `held_cost` (filter not wired) | `test_a_held_contract_was_ranked_at_the_full_cap_while_r2_counts_what_is_held` | FAILS |
| 17 | over-refusal: any held contract refused | `test_a_held_contract_with_room_left_under_r2_is_still_ranked` | FAILS |
| 21/34 | `_serve` installs no SIGTERM/SIGINT handler | `test_sigterm_under_serve_killed_the_process_mid_cycle_and_skipped_close` | FAILS |
| 45 | loop end does not set `server.should_exit` | `test_serve_with_a_cycle_count_never_exited_after_the_loop_stopped` | FAILS |
| 22 | `ledger_venues(conn)` re-reads the ledger leniently | `test_the_venue_history_was_read_a_second_time_and_that_read_failed_open` | FAILS |
| 23 | no horizon check before grading | `test_a_reading_was_graded_on_a_price_fetched_before_its_horizon_ended` | FAILS |
| 23 | over-refusal: grading needs horizon + 1h | `test_a_reading_is_still_graded_on_a_book_fetched_after_its_horizon` | FAILS |
| 26/33 | watch never calls `_exit_hung` | `test_the_watchdog_could_not_end_a_hung_cycle_and_faked_its_heartbeat`, `test_a_cycle_still_silent_after_the_widened_grace_is_still_treated_as_hung` | both FAIL |
| 26/33 | observer beats the watchdog after asking | `test_the_watchdog_could_not_end_a_hung_cycle_and_faked_its_heartbeat` | FAILS |
| 26/33 | over-kill: expiry check removed | `test_a_loop_that_keeps_beating_is_never_killed_by_the_watchdog` | FAILS |
| 26/33 | watch ignores `_iterations` | `test_a_loop_whose_cycles_raise_is_restarted_not_killed_as_hung` | FAILS |
| 26/33 | `HUNG_GRACE_MULTIPLE` back to 1.0 | `test_a_slow_but_still_working_cycle_survives_a_single_timeouts_worth_of_silence` | **fails 12 of 15 runs** (a first batch: 3 of 5). The fixed code failed 0 of 15. Timing-dependent (see 6b). |
| 27 | fixed 300s `Watchdog` (build passes no timeout) | `test_a_cycle_seconds_at_the_watchdog_timeout_declared_every_cycle_stalled` | FAILS |
| 27 | `WATCHDOG_CYCLES` 6 (default widened) | `test_the_default_cadence_keeps_the_five_minute_watchdog` | FAILS |
| 28 | an indefinite run appends every result | `test_an_indefinite_loop_kept_every_cycle_result_for_the_life_of_the_process` | FAILS |
| 28 | a finite run drops its results | `test_a_finite_run_still_returns_its_results` | FAILS |
| 29 | rejection written with `occ_symbol=None` | `test_one_rule_refusing_several_contracts_was_recorded_as_one_rejection_row` | FAILS |
| 30 | pre-fix inline `note(q.last, at)` at the `run_once` call site | `test_an_hour_old_extended_print_voted_as_a_fresh_spot_reading`, `test_a_closing_price_of_unknown_age_was_noted_as_a_fresh_reading` | both FAIL |
| 30 | helper stamps the extended print with the cycle time | `test_an_hour_old_...`, `test_a_recent_extended_print_still_corroborates_the_spot` | both FAIL |
| 30 | helper drops the session check | `test_a_closing_price_of_unknown_age_was_noted_as_a_fresh_reading` | FAILS |
| 30 | over-refusal: regular-session price never noted | `test_a_regular_session_quote_still_corroborates_the_spot` | FAILS |
| 32 | `load_dotenv()` after `load_config` in `build` | `test_a_tbot_key_set_only_in_dotenv_was_ignored_and_pinned_its_row_away` | FAILS |
| 32 | `main` takes the lock before `.env` is read | `test_the_instance_lock_was_taken_on_a_data_dir_dotenv_had_not_set_yet` | FAILS |
| 38 | cadence not re-declared after the overlay | `test_the_store_kept_the_settings_rows_cadence_after_the_environment_won` | FAILS |
| 39 | bars gate back to `yahoo_allowed()` at call time | `test_dotenv_allow_yahoo_armed_the_bar_fallback_while_the_chain_stayed_off` | FAILS |
| 40 | `main` calls `build()` without `read_only` | `test_status_rewrote_lessons_and_trials_while_the_service_owned_them` | FAILS |
| 40 | `close` ignores `read_only` | same | FAILS |
| 40 | trial registry still saves when `read_only` | same | FAILS |
| 40 | over-refusal: the trading path never saves | `test_the_trading_path_still_saves_learning_on_close` | FAILS |
| 35 | the chosen book is aged at ingest | `test_a_retained_chain_book_never_aged_while_the_fetch_kept_failing` | FAILS |
| 35 | the back-filled mark is aged at ingest | `test_a_back_filled_mark_carries_the_age_of_its_book_now` | FAILS |
| 42 | marks keyed on the wall-clock second | `test_a_later_get_marks_in_the_same_cycle_erased_the_traded_contracts_basis` | FAILS |
| 42 | `latest["cycle_of"]` never wired in `build` | same | FAILS |
| 44 | no unmarked note | `test_lab_printed_open_positions_valued_at_cost_as_marked_equity` | FAILS |
| 44 | over-warning: note always printed | `test_lab_with_no_open_position_prints_no_unmarked_warning` | FAILS |
| - | `Application.read_only` defaults to True | `test_application_defaults_are_unchanged_for_injected_callers` | FAILS |
| 26/33 | **`run()` no longer increments `self._iterations`** (the wiring the watch depends on) | whole `test_blind_w1_app.py` | **NOTHING FAILS** (see 6c) |

**Tally**

- 33 tests were added.
- 32 are deterministically mutation-proven.
- 1 is probabilistically proven: `test_a_slow_but_still_working_cycle_survives_a_single_timeouts_worth_of_silence` detected its mutant 12 of 15 times and never failed on the fixed code.
- 0 are decorative: every test fails with at least one reinstated defect.
- Every requirement-zero test (the "still ranked / still graded / still saves / still corroborates / never killed" direction) was proven against an over-refusal mutant.

## 3. Call path from `tbot.app:main` (pyproject `tbot = "tbot.app:main"`)

- `main` calls `load_dotenv()` (new, before the lock), then `acquire_for_process(load_config()["data_dir"])`, then `build(read_only=not trading_path)`.
  - `build` calls `load_dotenv()` then `load_config(env)`, and later `apply_overlay` then `declare_cycle_seconds` (guarded). **[32, 38]**
  - `bars_allowed = yahoo_enabled`. **[39]**
  - `_read_ledger_at_boot` gives `boot_fills`, then `rebuild_portfolio(..., fills=boot_fills)` and `ledger_venues(conn, fills=boot_fills)`. **[22]**
  - `Engine(marks=get_marks, held_quotes=get_held_quotes, propose=_make_proposer(...))`, then `latest["cycle_of"]`. **[42]**
  - `TrialRegistry.save` is stubbed when `read_only`. **[40]**
  - `Application(watchdog=Watchdog(timeout_s=watchdog_timeout_s(config)), read_only=...)`. **[27, 40]**
- `main --serve` (the launchd plist runs `.venv/bin/tbot --serve --port 8787`) calls `_serve`. **[21, 34, 45]**
  - It installs `on_signal` for SIGINT and SIGTERM on the main thread, then builds `uvicorn.Server`.
  - Worker thread: `loop()` calls `supervisor.supervise()`, which calls `_supervised.run`, which calls `Application.run`.
    - `run` counts `_iterations`, keeps results only when finite, and waits on the `_wake` event. **[28, 26/33]**
    - `run_once` calls `_record_quote_spot`. **[30]**
    - It then calls `engine.tick`. That increments `cycles` at `engine.py:867` before any `marks()` call, so the `get_marks` cycle key really is the tick's cycle. It also calls `_age_now` on the chosen and back-fill books **[35, 42]**, and the proposer calls `_candidate_universe(held_cost, position_cap)`. **[17]**
    - Then `_record_refusals` pairs each refusal with its contract through `priced_candidates` **[29]**, and `_record_history` calls `_record_signal_readings`, where the `ingest_ts >= resolve_after` gate sits. **[23]**
  - `_watch(app)`: watch thread, restart ask, then `_exit_hung` → `os._exit(75)`. **[26, 33]**
  - `server.run()`, and in `finally`: `request_stop`, `worker.join(15s)`, return 128+sig, 3, or 0.
- `main --status/--lab` calls `build(read_only=True)`, then `_print_lab`. **[40, 44]**
- `main`'s `finally` calls `app.close()`, which skips the writers when `read_only`. **[40]**

**New ways to raise or exit, traced.**

- `os._exit(75)` is reachable only from the daemon watch thread. `_watch` is started only by `_serve` and `_run_loop`, never by `--once`, `--status`, `--lab`, `build` or replay.
- `declare_cycle_seconds` can raise `ValueError` and is guarded inside `build`.
- `_age_now` and `_record_quote_spot` swallow their own errors.
- `load_dotenv` in `main` has the same exposure as before (it used to be called unguarded inside `build`).
- `_serve` lets uvicorn's bind-failure `SystemExit(3)` propagate after `request_stop` and the join. That is the same non-zero exit as `uvicorn.run` gave before (checked in the uvicorn 0.53.0 source).
- `rebuild_portfolio` and replay are untouched.

## 4. Live-ledger replay

I copied `~/.trading-bot/tbot.sqlite3` once, from a `mode=ro` source through the sqlite backup API (146,153,472 bytes), into `<worktree>/w12v_replay`. The shell had no TBOT_/WEBULL_/HOOD_ variables and the cwd had no `.env`, so no venue could be armed. Then:

| tree | rebuild_portfolio | build(read_only=False) | build(read_only=True) |
|---|---|---|---|
| `e8284be` | OK: cash 957.75, 0 open | OK: StrandedBookBroker, cash 957.75, 0 open, watchdog 300s | OK, same |
| merged tree `4ddcebb` | OK: cash 957.75, 0 open | OK, same | OK, same |

The live bot, read-only (`GET /api/account` and `/api/positions`), reports cash 957.7500342 and positions `[]`. The replay matches to the cent. **Replay: ok.** The copy was deleted afterwards. Because the merged-tree replay reused the one copy, that copy had already been through one `build()` (a migration) before it.

## 5. Requirement zero and the live host

- **`.env` now loads before the config.** I read the key NAMES in `.env` and the plist's `EnvironmentVariables`, never the values. None of the 15 `.env` keys is a `config.ENV_OVERRIDES` key, and `active_profile` already saw `.env` through `apply_overlay`'s `enforce_profile`. So the live config and profile do not change at the next restart. The plist sets `TBOT_DATA_DIR`, so the lock directory does not change either.
- **Spot consensus in session.** Live `/api/quote` in session shows `extended: null` and `session: open`, and `/api/market` shows `realtime_sources ['pyth','stockanalysis']`. The new helper keeps noting the regular-session price, stamped with `fetched_at`, so the correction's second opinion survives. That direction is tested and mutation-proven.
- **Watchdog grace against the live log.** From `logs/tbot.err.log`, the gap between a restart ask and the loop actually handing back was at most 335s over 8 episodes (2026-09-22/23). The new exit fires no earlier than 2 × 300 = 600s after the ask (or after the last observed iteration), a margin of about 265s over the worst case seen. On this host `time.monotonic` is `mach_absolute_time`, and sleep is disabled (`pmset sleep 0`).
- **Held-contract filter.** It uses R2's own cap (float equity × fraction, without R16's per-contract ceiling) and touches only contracts already held.

## 6. Non-blocking caveats (for the merge ledger)

a. **Survivor 36 is not fixed.** `get_held_quotes` still has no age bound. The author says the fix belongs in `engine._held_quote_map` (`engine.py`, outside this file group). Keep 36 open, with the owner set to the engine group.

b. **The grace test is timing-based.** `test_a_slow_but_still_working_cycle_survives_a_single_timeouts_worth_of_silence` sleeps 0.24s against a mutant exit window of 0.2 to 0.25s at a 0.05s check cadence. It caught `HUNG_GRACE_MULTIPLE = 1.0` 12 of 15 times and never failed on the fixed code in 15 runs. It guards, but not deterministically. A follow-up could pin `HUNG_GRACE_MULTIPLE >= 2` directly, or widen the post-ask sleep to about 1.5 × timeout.

c. **Unguarded wiring: `Application.run` increments `self._iterations` in `finally`.** Removing that line fails no test, because every watchdog test drives a fake `_Loop` that increments the counter itself. If it regressed, a loop whose every cycle raises (alive, restartable) would be force-exited with status 75 about 600s after the restart ask, and launchd would relaunch it. That costs restarts, not money. A follow-up test should drive the real `Application.run` with a `run_once` that raises and assert that `_iterations` advances.

d. **Observation, not a defect.** On SIGTERM, `_serve` joins the worker for at most 15s and then runs `close()`, even if a longer cycle is still running (cycles of 600s or more appear in the live log). The old behaviour was instant death by signal, so the reconcile-on-restart coverage is unchanged. `close()` now runs concurrently with the tail of that cycle, within launchd's 20s grace.

## 7. Hygiene

- The worktree was restored to a clean detached `e8284be`, and `__pycache__`, `.ruff_cache` and the ledger copy were deleted. The only file left is this notes file.
- The scratch files (`w12v/`, `suite.sh`, `full_head.*`) were deleted.
- Note for the operator: this verifier's first harness write went to `scratchpad/mutate.py` and overwrote a file of the same name left by an earlier session in the shared scratchpad. It was moved into `w12v/` and deleted.
- No order was placed, and the live bot was only read through `GET /api/...`.
