# Fix A3-4: independent verification

- **Verifier:** independent. I did not write this fix.
- **Commit:** `87617cab42ecb15b1af4364305b6fc25f7d758eb`, checked out detached in my own worktree. It merges `4e6bc86` and `06770bd` onto `base_tsla` at `1940b0b`.
- **Date:** 2026-09-23.
- **Method:** every number below comes from a run I made. None is taken from the author's report.
- **Where this file is:** the isolation guard refused a write to the shared checkout's `docs/audit/fix-A3-4-verify.md`, so these notes are in the worktree's `docs/audit/`. Copy them across if the tracker expects them in the shared path.

## Verdict

**safe_to_merge: true.**

| Check | Result |
|---|---|
| `ruff check src tests scripts` | **clean** ("All checks passed!") |
| Full suite, counted with `--junitxml` | **4332 tests, 0 failures, 0 errors, 9 skipped** (359 s) |
| Added regression tests that I mutation-tested | **39 of 39 guard their defect.** 0 are decorative. |
| Merged tests that were modified, re-checked | 4 of 4 still guard their defect |
| Mutants | 53 in total: 48 in the first batch and 5 in the second. **52 were killed.** The 1 survivor was a partial reinstatement; see 2.3. |
| Boot replay on a copy of the live ledger: `rebuild_portfolio`, then `build()` | **ok / ok** |
| Cross-check against the live bot | `/api/account` cash 957.7500342, realised -40.00, 0 open. **The replay matches to the cent.** |
| Blocking findings open | **0** |

**Two survivors this group does not resolve.** #23 and #63 are in the list this group claims, but the author's commit message says "Still open, as before: #23 and #63". I confirmed neither is touched:

- **#23:** nothing calls `fees.set_commission_per_contract`, and `config_table.py` is unchanged.
- **#63:** `order_events` is still written once per key, with `seq=0` and `ON CONFLICT DO NOTHING`.

Neither is a regression, so neither blocks the merge. But **the group closes 18 of its 20 claimed survivors, not 20.** The tracker should keep #23 and #63 open.

## 1. Lint and full suite

- **ruff:** `.venv/bin/ruff check src tests scripts` printed "All checks passed!".
- **Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree root. `pyproject` sets `pythonpath=["src","."]`, so the suite imports this worktree's `src`.
- **junitxml totals:** `tests=4332 failures=0 errors=0 skipped=9`. There are 4332 `<testcase>` elements.

## 2. Mutation proof of every added test

### 2.1 How it was run

- **Sandbox:** a copy of `src/`, `tests/`, `pyproject.toml` and `test_selfcheck.py`.
- **Control run:** all 12 new files and the 4 modified files were green before any mutant.
- **One mutant = one exact-string edit.** The harness asserted that the anchor appeared exactly once.
- **Running:** each named test was run with `-x`. A mutant counts as KILLED only if every named test exited with code 1. Code 1 means a test failure, not a collection error. The file was restored after each mutant.

### 2.2 Results by finding

| # | Mutants (all KILLED) | Test functions proven |
|---|---|---|
| 42 | 0-DTE kept on the curve; cutoff back to session+1 day; kink threshold bypassed (over-refusal) | `test_the_event_kink_filter_is_dead_on_every_tsla_expiration_day`, `test_a_flat_curve_on_an_expiration_day_refuses_nothing` |
| 44 | window None and ceiling 1.0; `structural_reading` called bare | `test_the_veto_fallback_escaped_the_ladder_ceiling_and_the_blackout` |
| 45 | discovered lessons dropped from `_learn`; `_on_order` append removed; quantity forced to 1; the belief check removed; the unapplied-leg filter removed; the submitted-orders generator removed | all 4 in `test_a_late_fill_found_by_discovery_was_never_learned_from.py` |
| 46 | each new branch disabled (VENUE MISMATCH, EXIT/NO STANDING SELL, signal desk crashed); an over-broad case-insensitive `"NO "` prefix | `test_a_venue_alarm_was_filed_as_nothing_worth_buying`, `test_a_routine_refusal_is_still_no_candidate`, `test_the_alarm_codes_survive_the_ledgers_own_relabel` |
| 47 | clear removed; stamp removed; final publish of the cap removed | both in `test_last_cycles_signals_were_served_as_this_cycles.py` |
| 48/58 | `_seed_todays_spend` lenient; `strict` ignored in `load_fills`; `ledger_unreadable=None` in `build`; boot read lenient; "empty = unreadable" (over-refusal); halt when not unreadable (over-refusal) | all 4 in `test_an_unreadable_ledger_was_read_as_an_empty_one.py` |
| 49 | `held=list(portfolio.positions)` reinstated | `test_a_closed_position_took_a_quote_overlay_slot` |
| 50 | old 4-name scrub list reinstated; floor 0; floor 40 | both in `test_the_trading_venues_credentials_were_not_scrubbed_from_prompts.py` |
| 52 | key drifted to `"opening_drive_x"` | both in `test_the_drive_read_its_record_by_a_literal_no_test_could_see.py` |
| 62 | full reinstatement (no pass-through for the vocabulary, fallback `'accepted'`); fallback-only | `test_an_order_whose_outcome_is_unknown_was_recorded_as_accepted` (parametrised), `test_the_unknown_outcome_reaches_the_panel_as_unknown`, `test_a_status_the_vocabulary_does_not_hold_is_not_called_accepted` |
| 64 | savepoint removed; SAVEPOINT replaced by BEGIN/COMMIT; `record_order`'s False discarded in `_on_order` | `test_a_failed_fill_write_left_a_half_recorded_order`, `test_a_write_inside_an_open_transaction_is_not_refused`, `test_a_ledger_write_that_failed_was_discarded_in_silence` |
| 65 | skipped files ignored in `settle_fill_touch`; loader no longer records skips | `test_an_unreadable_book_left_its_fills_asked_and_uncovered_for_ever`, `test_the_loader_says_which_files_it_could_not_read` |
| 66 | match on `snapshot_ts` again; a NULL delay read as 900 s (over-correction) | `test_a_fifteen_minute_delayed_book_was_the_touch_at_the_fill`, `test_only_delayed_quotes_near_the_ingest_are_uncovered_not_invented`, `test_a_measured_book_is_matched_exactly_as_before` |
| 73 | raw clear reinstated; cap over-applied (over-refusal) | `test_a_reading_the_chart_cap_holds_below_the_bar_was_recorded_as_cleared`, `test_a_chart_reading_under_an_open_cap_still_clears_and_trades` |
| 74 | `meta['confidence'] = reading.confidence` | `test_the_signal_desk_recorded_the_raw_reading_not_the_confidence_it_acted_on` |
| 76 | hold disabled; direction check removed; hold forever; writer removed; ledger seed removed; `last_fired=None`; gap 0 | `test_the_same_signal_reading_bought_again_next_cycle`, `test_a_re_fire_after_the_gap_or_in_the_other_direction_is_not_held`, `test_a_desk_fill_reaches_the_hold_and_survives_a_restart` |
| 81 | `_rotated` call removed | `test_two_signals_that_agree_are_both_graded_not_only_the_first_in_list_order` |

**Total: 39 of 39 added test functions are killed by a reinstated defect.** Every "requirement zero" test (the other direction) was killed by an over-refusal mutant.

### 2.3 The one survivor

`62-accepted-fallback` removed only the pass-through for the vocabulary. The new `submission_unknown` fallback still answered correctly, so the mutant did not reinstate the defect. It survived against the panel test.

The full two-edit reinstatement, `62-full-reinstate`, kills both tests. That is my mutant being too weak, not a decorative test.

### 2.4 Modified tests from merged fixes, re-checked

| Test | Mutant | Result |
|---|---|---|
| `test_the_signal_desk_sort_is_executed_not_reimplemented` | key swapped to cost-first at the early-return sort site | KILLED, early-return test |
| same | key swapped to cost-first at the final sort site | KILLED, news-cycle test |
| `test_learn_records_the_quantity_and_friction_it_was_handed` | quantity forced to 1 | KILLED |
| same | friction ×2 | KILLED |
| `test_lab_signal_provenance` | `reading_confidence` replaced by the scored value | KILLED |

The `test_app.py` change is a stub signature: it now accepts the new keyword arguments. There is nothing in it to mutate.

## 3. Call path from `tbot.app:main`

**At boot:** `main` (app.py:5071) calls `build()` (5215), which runs the following.

- **Schema migration.** `migrate(conn)` (3993) → `db._migrate_v8` → `settle_fill_touch` (#65, #66) → `load_option_book`, which now reports `skipped_files`.
- **Model-layer setup.** `_build_agents` (4832) → `_prompt_secrets` (#50).
- **Signal-desk memory.** `_desk_fires_from_ledger(conn)` (#76 seed) → `_make_proposer(..., desk_fires=)` → `Engine(propose=)`.
- **Ledger read.** `_read_ledger_at_boot` → `rebuild_portfolio(fills=)` → `_desk_broker(ledger_unreadable=)` (#48, #58).
- **Today's spend.** `_seed_todays_spend` (5002), a strict read (#48).
- **Order hook.** `Engine(on_order=_on_order)` (4996).

**Every cycle:** `main` → `_serve` or `_run_loop` → `Supervisor` → `Application.run` (1307) → `run_once` (998) → `engine.tick` (1101), which runs the following.

- **Chain fetch.** `Engine.fetch_chain` = `get_chain` (4711) → overlay `measured_quote_candidates(held=open_positions)` (#49).
- **Venue discovery.** `Engine._book_discovered` (engine 1101) → `_record` → `_on_order` → `DiscoveredBooking` into `discovered_entries` (#45), `_note_desk_fire` (#76), then `record_order`. `record_order` writes inside a SAVEPOINT (#64) and uses `_event_type` (#62). A False return is now logged at ERROR (#64).
- **Proposal.** `Engine.propose` (engine 1305, inside a `try`) → `propose` closure, which:
  - clears and stamps the signals (#47);
  - calls `_opening_drive_intents` with the `STRATEGY` key (#52);
  - calls `_candidate_universe(session=)` (#42);
  - applies the ceiling and blackout on the veto fallback (#44);
  - calls `propose_signal_desk(last_fired, refire_min_gap_min)` (#73, #74, #76, #81).

**After the tick,** `run_once` calls:

- `_learn` (1141, inside a `try`), which drains `discovered_entries` (#45);
- the rejection writer (1363) → `_refusal_code` (#46).

### New raises and their callers

- **`load_fills(strict=True)`.** It has only two callers. `_read_ledger_at_boot` catches `Exception`, and `_seed_todays_spend` catches `Exception`. `rebuild_portfolio`, `ledger_venues` (app.py:619) and every other reader stay lenient.
- **`_atomic`.** It re-raises inside `record_order`'s `except sqlite3.Error`. A non-sqlite exception propagated before this change as well, and `Engine._record` catches `Exception`.
- **The `OSError` in `settle_fill_touch`.** It is raised inside that function's own `try/except Exception`.
- **New boot helpers.** `_desk_fires_from_ledger` and `_read_ledger_at_boot` never raise.
- **Conclusion:** nothing new can escape `build` or the replay. The replay below confirms this.

### Downstream visibility

- **/api/signals:** `signals_cap=None` on a cleared cycle is handled by the endpoint's None-fallback (web/api.py:1319-1322).
- **Lessons:** `LearningLoop.record` is idempotent on `decision_id`. A discovered top-up of a lesson already recorded from a partial fill is therefore dropped, not double-counted. The author declared this gap.

## 4. Replay on a copy of the live ledger

1. **Copy.** I copied the ledger once: `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/_a34v_replay/tbot.sqlite3`, 122,384,384 bytes.
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `app.load_dotenv` was replaced with a no-op, and the worktree has no `.env`.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` imported from the worktree `src`.
3. **`load_fills`.** Lenient read: 49 fills. Strict read: 49 fills. The keys are identical.
4. **`rebuild_portfolio(conn, 1000.0)`.**
   - Lenient read: cash 957.7500342, 0 open, 0 shorts, realised -40.0.
   - Strict pre-read through `_read_ledger_at_boot`, then `rebuild_portfolio(fills=)`: identical. The unreadable reason was None.
   - It logged the 3 simulator fills against Webull positions as refused. That is pre-existing and already known.
   - **Result: ok.**
5. **`_desk_fires_from_ledger`.** It returned `{'mean_reversion': (2026-09-18 14:18:17.046 UTC, 'up')}`.
6. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`.**
   - Application returned. The log read "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The broker was `StrandedBookBroker` with DESK HALTED AT BOOT. That is the designed guard for an unarmed Webull ledger.
   - `discovered_entries` was `[]`.
   - `_learn` on an empty cycle did not raise.
   - **Result: ok.**
7. **Cross-check.** A read-only `curl :8787/api/account` returned cash 957.7500341999998, realised_pnl -40.00, open_positions 0. **The replay matches.**
8. **Cleanup.** The copy directory was deleted by the script, and I confirmed it no longer exists.

## 5. Non-blocking observations

- **#76, the re-fire hold.** It keys on `view.now` minus the last fill's `filled_at`. The ledger seed reads every historical desk fill, not only this session's. Only the latest fill per tag is kept, and the gap is in minutes, so there is no practical effect.
- **#81, the rotation.** It is applied inside `propose_signal_desk`. `propose` then re-sorts the desk intents with a stable sort on (hit rate needed, cost). The rotation therefore decides only among exact ties, which is the case the finding describes.
- **#66, stored touches.** Touches already stored on the live store are not re-asked (the author declared this). Only fills still unasked get the delay-corrected match at the next boot.
- **#42, R10.** R10 in `risk/rules.py` still has the Mon/Wed/Fri blind spot. The author declared it as outside this group's files.
- **Scratchpad housekeeping.** The session scratchpad is shared with other agents. My first harness write landed on an existing `scratchpad/mut.py`, which I then renamed and deleted. If another agent depended on that file, it was overwritten.
- **What I left behind.** Everything else I created was deleted: the sandbox, logs, junitxml, scripts, the ledger copy, the `__pycache__` directories and `.ruff_cache`. The only file left in the worktree is this notes file. HEAD is still detached at `87617ca`. Nothing was committed, merged or pushed.
