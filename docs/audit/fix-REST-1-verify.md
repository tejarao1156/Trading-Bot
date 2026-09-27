# fix-REST-1 — independent verification

(The harness would not let me write to the shared-checkout path
`<repo>/docs/audit/fix-REST-1-verify.md` from this isolated worktree. This file
is its content, written to the worktree copy of the same path.)

Verifier: independent, did not write the fix. Commit under test:
`8b58c177534b9733158b64972f42f04d3f60c255` (ae0290e + 8b58c17 on top of base
bdfe5db), checked out detached in worktree `wf_d2116be0-de7-32`.
Scope claimed: BLIND-RUN-REST survivors 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 15, 126, 130.
Files changed: `src/tbot/broker/webull.py`, `src/tbot/broker/fees.py`, 11 new test files (49 tests).

## Verdict

**SAFE TO MERGE: YES.** Ruff is clean, the full suite is green, all 49 new
tests were mutation-proven, the call path from `tbot.app:main` reaches every
fixed site, and a read-only copy of the live ledger replayed and booted.
Survivor 15 is **not fixed**. The author says so in the commit message, and
merging this group does not make it worse. It stays open for the engine.py
group.

## 1. Lint and full suite (run, not read)

- `ruff check src tests scripts`: **All checks passed** (rc 0).
- `pytest -q -p no:randomly --junitxml=…` (full suite), counted from the junit XML:
  **4559 testcases, 0 failures, 0 errors, 9 skipped** (484 s). All 49 new tests are in that run.
- pytest's `pythonpath = ["src", "."]` means the worktree's own `src` was under
  test. The replay also asserted `tbot.__file__` is under the worktree.

## 2. Mutation proof: reinstate the defect, watch the named test fail, restore

Each mutant was a textual edit to `webull.py`/`fees.py`, followed by a run of
that test file (junit XML parsed per test). The original file was then written
back. `git status --porcelain` was clean after every round.

### Defect reinstatements (the named-after-the-mistake tests)

| survivor | mutant (defect reinstated) | tests that FAILED |
|---|---|---|
| 3 | `_book_rows` returns `_order_rows(body)` unconditionally | error_body_on_a_200_read_as_an_empty_book, error_body_made_the_first_reconcile_pass, error_body_on_history_counted_as_a_conclusive_absence, health_is_not_a_200_with_an_error_in_it |
| 4 | `_read_book` stops after page one | read_only_the_first_page_of_the_venue_book, fill_on_the_second_page_of_history_was_never_discovered, book_longer_than_the_page_cap_is_unread_not_short, history_past_the_page_cap_lost_the_pages_it_did_read, key_the_venue_repeats_does_not_loop |
| 4 (review fix) | `except _BookOverrun` removed, so history drops pages 1-5 | history_past_the_page_cap_lost_the_pages_it_did_read |
| 4 | page cap returns rows instead of raising | book_longer_than_the_page_cap_is_unread_not_short |
| 4 | `nxt in followed` removed | key_the_venue_repeats_does_not_loop |
| 5 | all-digit pre-check removed (fromisoformat reads "1789…") | epoch_ms_fill_time_was_read_as_a_1790_date, second_epoch_ms_stamp_in_the_1790_window |
| 5 | `filled_time` ordered before `filled_time_at` | filled_time_at_is_preferred_over_a_disagreeing_filled_time |
| 6/126 | `_say_venue_fee` returns immediately (fee never read) | venue_published_a_fee_and_the_adapter_said_none_was_published, venue_fee_is_said_once_per_order |
| 6 | `_venue_fee_said.add` removed (logged every cycle) | venue_fee_is_said_once_per_order_not_once_per_cycle |
| 6 | fee total starts at 0.0 (empty list read as zero) | empty_fee_list_is_unknown_not_zero |
| 126 | old claim "there is nothing to discard" put back in fees.py | no_docstring_still_says_there_is_nothing_to_discard |
| 7 | `if confirmed.may_place: return self._release_outcome(...)` disabled | stop_that_filled_during_its_release_read_as_gone, stop_cancelled_with_contracts_executed_is_not_gone, detail_the_venue_says_is_still_working_holds_the_exit, unreadable_detail_keeps_the_open_book_answer |
| 8 | `partial = None` | partly_filled_stop_was_repriced_at_its_original_size, stop_reported_partial_by_status_word_is_not_repriced |
| 8 | second open-book read put back | one_read_of_the_open_book_serves_the_ratchet |
| 10 | refusal-code branch disabled | rejected_standing_sell_was_resent_every_cycle_without_its_reason |
| 10 | cooldown check disabled | rejected_standing_sell_was_resent_every_cycle_without_its_reason |
| 11 | `cancel_order` in `_settle_one` removed | lost_order_still_working_was_never_cancelled |
| 12 | old `side = leg side or ""` with `else Side.BUY` | leg_with_no_side_was_booked_as_a_buy, row_that_names_no_side_anywhere_is_not_described, side_the_code_does_not_know_is_not_a_buy |
| 13 | multi-leg early return disabled | foreign_spread_was_booked_at_its_net_price_on_every_leg |
| 130 | `if blocking: raise` disabled | repriced_entry_bought_a_contract_the_venue_already_held |
| 130 | `_executed_unpriced.add` removed | repriced_entry_bought_a_contract_the_venue_already_held |

### Other-direction guards (a fix that went too far must also fail)

| mutant (over-fix) | test that FAILED |
|---|---|
| a bare empty list `[]` refused | a_bare_list_book_still_reads_as_empty |
| a recognised empty wrapper `{"data": []}` refused | the_live_empty_book_still_reads_as_empty |
| a keyless body followed anyway | a_book_with_no_key_is_still_one_call (and two others) |
| `filled_time_at` dropped | the_zoned_iso_fill_time_the_venue_sends_is_read |
| a naive stamp assumed UTC | an_iso_stamp_with_no_zone_still_falls_back |
| every stamp falls back to the clock | the_live_row_still_reads_its_own_fill_time (and four others) |
| a finished stop with nothing filled held as UNKNOWN | a_stop_the_venue_cancelled_is_still_released |
| `filled >= 0` read as partial | an_unfilled_stop_still_ratchets |
| silence (no rows, no code) read as a refusal | an_answer_with_no_rows_and_no_code_is_still_unknown |
| cooldown turned into a session latch | a_refused_standing_sell_is_tried_again_after_the_cooldown |
| id forgotten when the cancel is sent | lost_order_still_working_was_never_cancelled |
| id forgotten on a failed cancel | a_failed_cancel_of_a_lost_order_changes_nothing |
| held-open finished order cancelled too | a_finished_order_held_open_for_its_price_is_not_cancelled |
| settled order cancelled again | the_cancelled_lost_order_then_settles |
| every leg a SELL | the_live_rows_still_read_their_own_sides |
| single-leg fills refused too | a_single_leg_fill_is_still_booked |
| guard ignores which contract | another_contract_still_buys |
| guard applied to sells | a_sell_of_the_same_contract_is_not_refused_by_this_guard |
| guard never lifts after `_forget_unsettled` | the_guard_lifts_when_the_register_lets_the_id_go |
| guard on every lost order, even with no execution evidence | an_order_lost_with_no_evidence_of_execution_does_not_block_a_buy |

**Result: 49 of 49 new tests failed under at least one mutant. 0 are decorative.**
Every test named after a mistake failed when its own defect was put back.

Notes on the mutation runs:
- `test_a_failed_cancel_of_a_lost_order_changes_nothing` does **not** fail
  when the local try/except around `cancel_order` is removed. The outer
  `_settle_unsettled` catch-all absorbs the exception. It does fail when a
  failed cancel forgets the id, so it guards something real. With the local
  catch removed, one failing cancel would stop the other unsettled ids from
  settling in that reconcile. The local catch is present in the code, so this
  is only a note about what the test cannot see.
- `test_the_live_row_still_reads_its_own_fill_time` cannot detect field order
  (its docstring says so). It fails when fill-time parsing is disabled.
- Two mutant runs timed out under machine load (O3b, O8). Both were rerun
  alone and failed normally in under 2 s. They were not real hangs.

## 3. Call path from `tbot.app:main` (traced with an AST resolver)

- `app.main` → `build()` (app.py 3978). It calls `rebuild_portfolio` (4947)
  and constructs the broker through `_live_broker` → `WebullBroker(**creds, protective_orders_enabled=…)` (282).
- `app.main` → `Application.run_once` (5250) → `engine.tick` (app 1101).
  - `tick` → `broker.reconcile()` (engine 1081, inside try/except. A failed first reconcile returns the cycle.)
    → `_read_book(_open_page)` / `_read_book(_history_page)` → `_book_rows` (S3, S4);
    → `_settle_unsettled` (catch-all) → `_settle_unsettled_inner` → `_settle_one` → `cancel_order` (S11);
    → `_describe_foreign` → `_legs_from_row` (S12) → `_placed_from_row` → `_fills_from_row` (S13 multi-leg return) → `_filled_at` (S5); `_say_venue_fee` / `_venue_reported_fees` (S6/126); `_executed_unpriced.add` (S130 writer).
  - `tick` → entry `broker.submit` (engine 1421, `except Exception` at 1447) → contract guard `_unsettled_on` (S130 reader).
  - `tick` → `_maintain_protection` (engine 1193, try/except) → `_place_protection` → `protect` (cooldown, S10) → `_protection_from_answer` (S10 writer);
    `_maintain_one` → `reprice_protection` (S8 `_partly_filled`); `_maintain_protection`/`_withdraw` → `release_protection` → `_release_outcome` (S7). Both release call sites wrap it in try/except.
  - `Service._venue_status` → `broker.health()` → `_book_rows` (S3). Exceptions are caught inside `health`.
- New raises, every caller checked: `_book_rows`/`_read_book`/`_BookOverrun` are
  caught by `_read_open_rows`, reconcile (open: re-raised as BrokerError into
  engine's try; history: kept rows, `history_ok=False`) and `health`. The
  `submit` guard raises BrokerError before anything is sent, into engine's entry
  `except`. Exits are SELL and never reach it. `lab.py` submits to the simulator.
  `_filled_at`'s new ValueError is raised and caught inside its own try.
  None of the changed code is imported by `storage/trades.py` or any
  replay/boot path.
- SDK signatures checked against the installed webull SDK:
  `list_order_open(account_id, pagination_key=None)` and
  `list_order_history(account_id, start_time=None, end_time=None, pagination_key=None)`
  match the adapter's keyword calls.

## 4. Ledger replay on a copy

- The live `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied once
  with the sqlite backup API (146,501,632 bytes) into the worktree.
- `_read_ledger_at_boot` read 49 fills, unreadable=None.
  `rebuild_portfolio` → **OK**, cash $957.75, every position quantity 0.
- `build({"TBOT_DATA_DIR": copy dir, "TBOT_SQLITE_PATH": copy})` ran with
  `TBOT_*`/`WEBULL_*` removed and `SUPABASE_DB_URL=""` (no venue, no mirror).
  Result: **OK**. It returned `Application` with `StrandedBookBroker`, cash
  $957.75, "replayed 46 fills from the ledger: cash $957.75, 0 open". The
  cross-venue "replay skipped 3" ERROR and the boot halt message both exist
  before this change: nothing armed a venue, and replay does not touch
  `webull.py`.
- **boot replay: ok.** The copy and its directory were deleted afterwards.

## Open / residual (not blocking)

- **Survivor 15 is not fixed** (reconcile never reads positions). The author
  deferred it because it needs engine.py, and said so in the commit.
- Never measured live, as the author also says: the spelling of the
  `pagination_key` in a response body, and any 200 error body from Webull.
  The book reader now refuses a mapping with no recognised container. The live
  flat book `{"data": []}` is accepted and tested, but a live empty book in some
  other shape (for example `{"data": null}`, never observed) would fail
  reconcile and hold the desk closed. That is conservative, but it would be
  loud. Nothing in the repo shows that shape.
- `_protective_refused`, `_executed_unpriced` and `_venue_fee_said` live only in
  memory, like `_unsettled`. A restart forgets them, as stated.

## Hygiene

- No order was placed, cancelled, amended or previewed. The live service was
  not touched. The only contact was one read-only `curl` of `/api/status`.
- The ledger copy, mutation scripts, `__pycache__`, `.pytest_cache` and
  `.ruff_cache` were removed. The only thing left in the worktree is this notes file.
