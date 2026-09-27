# Fix A3-1: independent verification

**Verdict: NOT SAFE TO MERGE as it stands. One blocking item: a decorative test.**

The production code passed every check I ran:
- the suite is green;
- 24 of the 25 added tests fail when their defect is put back;
- the fixed code is reached from `tbot.app:main` on every tick;
- the live-ledger replay is ok.

One added test, `test_an_exit_that_is_sent_raises_no_not_sent_finding`, passes whether or not its defect is present, and so does the whole suite. The fix is to strengthen that test; section 2.3 has a ready replacement. **No change to `src/` is needed.**

- **Commits verified:** `134b174` and `e9e49b9` (HEAD, detached at `e9e49b9`), on top of `base_tsla` = `fa08549`. Their merge-base is `617604c`.
- **Claimed targets:** survivors [2, 3, 4, 5, 6, 7, 8, 9, 10, 35] in `docs/audit/BLIND-RUN-A-2026-09-22.json`.
- **Files changed:**
  - `src/tbot/engine.py`
  - `src/tbot/risk/losing_streak.py`
  - 4 new test files, with 25 test functions in total

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (exit 0) |
| Full suite, counted from `--junitxml` (`-p no:randomly`) | **3,960 tests, 0 failures, 0 errors, 9 skipped** (146.4 s) |
| Added tests that fail with their defect reinstated | **24 of 25** |
| Decorative added tests | **1**: `test_an_exit_that_is_sent_raises_no_not_sent_finding` |
| Call path from `tbot.app:main` | Traced; every changed method is reached from `Engine.tick` (section 3) |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. 49 fill rows, cash $957.75, 0 open, 0 shorts, 0 non-int quantities |
| New `raise` statements in the diff | **none** (the only diff line that matches `raise` is a docstring) |
| **safe_to_merge** | **false**, with 1 blocking item open |

---

## 1. Lint and full suite

- `ruff check src tests scripts`: `All checks passed!`, exit 0.
- `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` over the whole tree:
  - junit `<testsuite tests="3960" failures="0" errors="0" skipped="9" time="146.423">`
  - 3,960 `<testcase>` elements
  - 25 of them are the added tests
- The author reported 3,960 / 0 / 0 / 9. **Reproduced exactly.**

## 2. Mutation proof of every added test

**Method:**
1. Reinstate each defect by editing the source text.
2. Run only the named test(s).
3. Record the pytest exit code and the failing assertion line, captured with `--tb=line`.
4. Restore the file.

**Results:**
- Every failure below is an `AssertionError` on the test's own named assertion. None is an import error or a crash.
- After all mutations, the 25 tests together ran green (`rc 0`).
- `git diff` of the worktree was empty.

### 2.1 Mutations and the tests they kill

| # | mutation (the defect reinstated) | named test | result |
|---|---|---|---|
| 1 | s2: `if pos.quantity < 0` guard in `_run_exits` → `if False` | `test_a_short_book_is_never_sold_as_though_it_were_long` | FAILS: "a SELL was sent against a book that is short" |
| 2 | s2, over-broad: guard → `pos.quantity < 2` | `test_a_long_book_still_sells_when_the_short_guard_is_in_place` | FAILS: `assert 0 == 1` |
| 3 | s2: `pos.quantity <= 0` guard in `_place_protection` → `False` | `test_a_short_book_is_never_given_a_standing_sell` | FAILS: "a standing sell was placed on a short" |
| 4 | s3: gate on `_exit_outcome_unknown` removed | `test_a_second_exit_is_never_sent_beside_one_whose_outcome_is_unknown` | FAILS: "a second sell was sent while the first may still be resting" |
| 4 | (same) | `test_a_lost_exit_still_blocks_a_second_sell_when_armed_and_the_release_asks_nothing` | FAILS: "a second sell was sent beside the lost exit" |
| 5 | s3: `resting is False` → `not resting` (an unreadable venue treated as clear) | `test_a_second_exit_is_never_sent_beside_one_whose_outcome_is_unknown` | FAILS: `assert 2 == 1`, at the unreadable step |
| 6 | s3, over-broad: the gate never clears | `test_an_exit_goes_out_once_the_venue_says_the_lost_order_is_gone` | FAILS: `assert 1 == 2` |
| 6 | (same) | `test_a_broker_that_cannot_be_asked_still_exits_after_a_failed_submit` | FAILS: "a failed submit stopped the next cycle's exit" |
| 6 | (same) | `test_a_failed_exit_submit_does_not_lock_out_every_later_exit_while_a_standing_sell_is_armed` | FAILS |
| 6 | (same) | `test_a_lost_exit_still_blocks_...` (its second half) | FAILS |
| 7 | s3: the gate block moved back before `_release_before_exit`, which is the `134b174` shape | `test_a_failed_exit_submit_does_not_lock_out_every_later_exit_while_a_standing_sell_is_armed` | FAILS: the log shows only `submit-raised`, `protect` and reads; no exit is sent |
| 8 | s3: gate only when not armed (`and self._protective_venue() is None`), the reviewer's rejected alternative | `test_a_lost_exit_still_blocks_a_second_sell_when_armed_and_the_release_asks_nothing` | FAILS: "a second sell was sent beside the lost exit" |
| 9 | s4: `int(delta)` conversion removed | `test_a_discovered_fill_books_a_whole_number_of_contracts` | FAILS: "a discovered fill booked a float quantity" |
| 10 | s5: venue check before `protect` removed | `test_a_standing_sell_is_never_placed_at_a_venue_that_does_not_hold_the_lot` | FAILS |
| 11 | s5: venue check before `reprice_protection` removed | `test_a_standing_sell_is_never_ratcheted_at_a_venue_that_does_not_hold_the_lot` | FAILS |
| 12 | s5, over-broad: the protect check always refuses | `test_a_standing_sell_is_still_placed_where_the_lot_is_held` | FAILS: `assert 0 == 1` |
| 13 | s5, over-broad: the reprice check always refuses | `test_a_standing_sell_is_still_ratcheted_where_the_lot_is_held` | FAILS: `assert 0 == 1` |
| 14 | s6: submit-failure branch no longer counted | `test_a_stop_whose_submit_keeps_failing_becomes_a_finding` | FAILS: `(2, [])` |
| 15 | s6: no-quote branch no longer counted | `test_a_stop_with_no_quote_to_sell_against_becomes_a_finding` | FAILS: `[]` |
| 16 | s6: threshold `n < UNFILLED_EXIT_CYCLES` → `n < 1` | `test_a_stop_whose_submit_keeps_failing_becomes_a_finding` | FAILS: the finding appears on cycle 0 |
| 16 | (same) | `test_an_exit_that_is_sent_raises_no_not_sent_finding` | **passes (rc 0)** |
| 17 | s6: the SENT path also counted as unsent | `test_an_exit_that_is_sent_raises_no_not_sent_finding` | **passes (rc 0)** |
| 18 | s6: `_unsent_exit_cycles.pop` → `.get`, so the run is not ended by another branch | `test_a_stop_whose_submit_keeps_failing_becomes_a_finding` | FAILS at the "clears when the rules stop wanting out" step |
| 19 | s7: partial branch removed | `test_a_partial_exit_is_not_recorded_as_closed` | FAILS: `'closed' != 'closed'` |
| 20 | s7, over-broad: `sold < asked` → `sold <= asked` | `test_a_whole_exit_is_still_recorded_as_closed` | FAILS |
| 21 | s8: `_deferred_exit_cycles.pop` → `.get` at the top of the turn | `test_a_held_back_exit_alarm_clears_when_the_rules_say_hold` | FAILS: EXIT NOT SENT still served at n=4 |
| 22 | s9: `count_trade=True`, so every delta is counted | `test_one_venue_order_that_grows_is_one_trade_not_two` | FAILS: "counted as two trades" |
| 23 | s9, over-broad: `first_booking` always False | `test_two_different_venue_orders_are_still_two_trades` | FAILS: `None == 2` |
| 24 | s10: message dropped from `submit failed:` | `test_a_failed_exit_submit_says_why_and_not_only_what_type` | FAILS |
| 25 | s35: `land_pending()` call replaced by `pass` | `test_a_streak_halt_that_could_not_be_written_lands_once_the_streak_breaks` | FAILS: "never reached the disk" |
| 26 | s35: persist before `record()` inside `land_pending` | `test_an_operators_clear_is_not_undone_by_the_retry` | FAILS: "the operator's clear was undone by the next cycle" |
| 27 | s35, over-broad: `land_pending` writes a halt unconditionally | `test_an_unbroken_book_writes_nothing_on_the_non_arming_branch` | FAILS |

**Count: 24 genuine guards, 1 decorative.**

### 2.2 The decorative test (blocking)

`tests/test_exits_that_could_not_go_out.py::test_an_exit_that_is_sent_raises_no_not_sent_finding`

- **What it claims to guard:** the "other direction" of survivor 6, that an ordinary exit is not an alarm.
- **Why it cannot guard it:** it runs **one** cycle, and "EXIT NOT SENT" is emitted only after `UNFILLED_EXIT_CYCLES` (3) consecutive cycles.

**Mutation 17** reinstates exactly the defect the test is named after: the sent path is counted as unsent.
- With it, the named test passes.
- The **full suite** with it also passes: I ran it separately, and it exited rc 0.

**Proof that the mutant is a real, observable defect, not a no-op.** I used a probe that sends an exit three times and has the venue cancel it unfilled each time:

| code | `EXIT NOT SENT` findings | other findings |
|---|---|---|
| fix | `[]` | `EXIT NOT FILLING` (correct) |
| mutant 17 | `EXIT NOT SENT: TSLA260914C00370000 -- the rules want out of ...` (false) | `EXIT NOT FILLING` |

A false "EXIT NOT SENT" goes to:
- `result.errors`;
- the rejection table and `/api/blockers`;
- `shadow.DESK_BLOCKED_MARKERS`.

**Severity is reporting-only, stated honestly.**
- The fix's production code does not have this defect.
- On this path `EXIT NOT FILLING` already marks the same cycles as desk-blocked, so learning exclusion would not change.
- The item is blocking because the repo's rule is that a test which passes both ways is decoration. The verifier stage exists to stop decoration being merged, and every earlier verified group in this series merged with 0 decorative tests.

### 2.3 Remedy (tests only)

Make the test run `UNFILLED_EXIT_CYCLES` cycles against a broker that **sends** and does not fill, and assert that no `EXIT NOT SENT` appears. For example, a `SimulatedBroker` subclass whose `submit` returns a `PlacedOrder` with `status=CANCELLED, fills=[]`.

My probe is exactly that shape:
- it kills mutant 17;
- it stays clean on the fix;
- it did not need any source change.

Keep the existing one-cycle closing assertion as well if wanted.

## 3. Call path from `tbot.app:main` to the fixed code

**Entry to the engine:**
1. `tbot.app:main` (app.py:4779) calls `build()` (app.py:3724).
2. `build()` constructs `Engine(..., broker=broker or _live_broker(...))` (app.py:4680).
3. `main` then runs `app.run_once()`, `_serve(...)` or `_run_loop(...)`.
4. Each of those reaches `Application` cycle → `self.engine.tick(at)` (app.py:1057).
5. After the tick, `self._record_refusals(at, result)` (app.py:1081, 1283) writes `result.errors` to the rejection table. That table feeds `/api/blockers`.

**Inside `Engine.tick` (engine.py:860):**

- **Line 972, and again at 1250 after exits:** `_consecutive_loss_gate()` → `ConsecutiveLossHalt.land_pending()` on the non-breached branch (engine.py:3648). Survivor 35.
  - The whole body is in `try/except Exception`.
  - `land_pending` itself catches everything and returns False.
- **Line 1101:** `_book_discovered(...)` inside `try` → `_unbooked_deltas` (int delta, survivor 4) and `_charge_discovered_entry(..., count_trade=first_booking)` → `_charge_entry` (survivor 9).
- **Line 1158:** `_run_exits(...)` inside `try`. Each position also has its own `try`. It covers:
  - BOOK SHORT (s2);
  - the `_exit_outcome_unknown` gate after `_release_before_exit` (s3);
  - `_unsent_exit_cycles` (s6);
  - the per-turn counter reset (s8);
  - `_exit_outcome` PARTIAL (s7);
  - the `submit failed:` message (s10).
- **Line 1166:** `exit_findings()` inside `try` → `result.errors`. It drains `_exit_stage_findings` and emits EXIT NOT SENT.
- **Line 1193:** `_maintain_protection` inside `try` → `_maintain_one` → `_place_protection`, with the short guard and venue check (s2, s5), and the reprice venue check (s5).
  - `_arm_protection` (engine.py:2986) also calls `_place_protection`, inside its own per-contract `try`.

**Wiring of the venue read on the live path.**
- The live `engine.broker` is `WebullBroker` directly: `_live_broker`, app.py:280. There is no wrapper, and there is no `__getattr__` delegation anywhere in `src/tbot`.
- `WebullBroker.resting_sell_on_contract` exists (webull.py:2106).
- So the survivor-3 gate asks the real venue. It does not fall into the "broker with no such read" branch.

**Boot and replay.**
- `rebuild_portfolio` (storage/trades.py:590) calls none of the changed methods.
- `grep` of `app.py` and `storage/trades.py` for `_run_exits`, `_maintain_protection`, `_book_discovered`, `_consecutive_loss_gate`, `land_pending` and `_charge_entry` finds no hits.
- **No new raise.** `git diff base_tsla...HEAD -- src/` has no added `raise` or `assert`.
- The new `self._exit_outcome_unknown &= held_now` operates set-on-set: `held_now` is a set comprehension.

**Upstream and downstream, checked against the code:**
- **Writers:** `_run_exits` and `_book_discovered`, both on every `Engine.tick` (the 60 s loop), plus `_consecutive_loss_gate` once or twice a tick.
- **Readers:** `exit_findings` → `result.errors` → the rejection table, `/api/blockers` and `DESK_BLOCKED_MARKERS` (`storage/shadow.py:440` = `("EXIT NOT SENT", "EXIT NOT FILLING")`). Also `last_exit_look` → the dashboard.
- **Restart:** the new counters and `_exit_outcome_unknown` are memory-only, as the author states. The streak halt now reaches disk.
- **Venue:** the live `/api/protection` read `armed: false`, so s5 and s8 are latent live. s3 is live.

## 4. Live-ledger replay

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once into the worktree, using `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`. The copy was 120,664,064 bytes.
2. **Import check.** The script asserted that `tbot.__file__` is under this worktree's `src/`.
3. **`rebuild_portfolio(copy, 1000.0)`:**
   - Returned with 49 `fill` rows.
   - Cash **$957.75**, **0 open**, 0 short positions, 0 non-`int` quantities.
   - It logged the 3 already-known cross-venue simulator fills as refused. That is pre-existing.
   - **Result: ok.**
   - My first attempt used the wrong table name and a bare connection. That was my script's error, not the code's. I re-ran on the same copy through `tbot.storage.db.connect`, and made no second copy.
4. **`build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: true})`:**
   - Run from the worktree, which has no `.env`. There was no mirror and no venue call.
   - It **returned an Application**.
   - It logged `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - The broker was `StrandedBookBroker`, with `DESK HALTED AT BOOT`. That is the designed boot guard for a Webull ledger with no credentials.
   - **Result: ok.**
5. **Dry exit stage.** On the built engine, `_run_exits(now, {}, None)` returned `[]`, `exit_findings()` returned `[]`, and `_consecutive_loss_gate()` returned `None`. Nothing raised.
6. **Cross-check against the live bot.** A read-only `curl :8787/api/account` gave cash 957.7500342, which matches the replay to the cent.
7. **Cleanup.** The copy and its data directory were deleted.

## 5. Non-blocking observations (not defects in this diff)

1. **A lost exit that rests without filling holds the position until the venue's DAY expiry.**
   - While `resting_sell_on_contract` keeps answering True, the gate refuses every new exit on that contract, SESSION_END flatten included. Nothing in this process cancels the lost order.
   - It is surfaced as EXIT NOT SENT after 3 cycles.
   - The author states this trade-off: a naked short is the worse outcome. I record it so the operator knows the remedy is manual.
2. **The trade count is keyed by prefix.** `first_booking` uses `booked_under(f"{base}:{i}")`, which is a prefix match.
   - With 32-hex venue order ids and fewer than 11 fills per order, no false match is possible.
   - I did not probe it further.

## 6. Hygiene

- Source files were restored after every mutation. `git diff` is empty.
- I deleted:
  - the ledger copy and its data directory;
  - `.ruff_cache`;
  - every `__pycache__` in the worktree;
  - my scratch scripts, probes, junit files and logs.
- Nothing was placed, cancelled, amended or previewed at any venue.
- The live bot was only read, with two GETs.
