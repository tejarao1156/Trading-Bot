# Independent verification: fix group M2-2 (commit c8d6079)

Verifier: independent. I did not write this fix and did not take its commit message on trust.
Everything below comes from running the code in worktree `wf_9508a446-480-8`, detached at
`c8d6079`. Date: 2026-09-23.

Location: the task asked for these notes at
`<repo>/docs/audit/fix-M2-2-verify.md` in the main checkout. This agent is isolated to its
worktree, and the harness refused a write to the main-checkout path. The notes are therefore in
the worktree at the same relative path, `docs/audit/fix-M2-2-verify.md`.

Target: `survivors[3]` in `docs/audit/BLIND-RUN-BCD-M2.json`, id TI-2, severity MONEY. A Webull
CANCELLED row with `filled_quantity > 0` and no readable price became a terminal order with no
fills.

Diff scope: `src/tbot/broker/webull.py` (+35 lines) and one new test file,
`tests/test_a_cancelled_row_that_reported_a_fill_was_booked_as_nothing_executed.py` (+193 lines).
Nothing else changed.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | clean ("All checks passed!") |
| Full suite, counted from `--junitxml` | 3,941 tests, 0 failures, 0 errors, 9 skipped |
| New tests that fail with the defect put back | 6 of 6 |
| Decorative tests | 0 |
| Call path from `tbot.app:main` to the fix | traced (section 3) |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok**. The book matches the live `/api/account` to the cent. |
| New `raise` statements | none |
| Blocking issues open | 0 |
| **safe_to_merge** | **true** |

## 1. Lint and full suite

- `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!".
- `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` gave a
  testsuite element with `tests=3941 failures=0 errors=0 skipped=9`. Counting the 3,941
  `<testcase>` elements directly gives 0 with `<failure>` and 0 with `<error>`. All 6 new tests
  are in the XML and pass.
- This was a second full run. The first run's XML and log were written to a shared scratchpad
  path. Another agent overwrote and deleted them before I could read them, so I did not count
  that run. The run reported above wrote to a directory only I used.
- I checked that pytest imports the worktree's code. `pyproject.toml` sets
  `pythonpath = ["src", "."]`. The venv's own editable install points at the main checkout, which
  does not contain `_FINISHED`. The new tests depend on that name, and they pass.

## 2. Mutation testing

Method: I copied `src/` to a scratch directory and ran the tests with
`-o pythonpath=<copy> .`, so the worktree's own source was never edited while tests ran. M0,
which reinstates the parent commit's whole `webull.py`, fails where the unmutated baseline passes.
That shows the override loaded the mutated copy. Each mutant ran the new test file together with
`tests/test_webull_broker.py` and `tests/test_unsettled_ghost_clears.py`, 74 tests in total. I ran
the whole mutation set twice and got identical results both times.

| mutant | tests that failed |
|---|---|
| baseline (the fix as committed) | 0 of 74 |
| M0: whole `webull.py` from `c8d6079~1` (the real defect) | the 3 defect tests |
| M1: downgrade disabled (`if False and reported ...`) | the 3 defect tests |
| M2: guard widened to `reported >= 0` | `..._nothing_filled_still_settles_and_frees_the_decision`, `..._lost_order_cancelled_with_nothing_filled_still_leaves_the_register`, and 3 existing `test_unsettled_ghost_clears` tests |
| M3: downgrade made unconditional | both requirement-zero tests above, 6 `test_webull_broker` tests and 3 `test_unsettled_ghost_clears` tests (11 in total) |
| M4: `and not fills` dropped, so a priced cancelled partial is downgraded | `test_a_cancelled_partial_with_a_readable_price_still_books_its_contract` and existing `test_a_partial_fill_is_cancelled_and_the_filled_part_is_kept` |
| M5: new "finished at the venue" log branch removed | `test_a_lost_order_history_reported_cancelled_with_an_unpriced_fill_freed_the_decision` |
| M6: a missing quantity (`None`) treated as a fill | 6 existing `test_webull_broker` tests. No new test fails, but existing tests guard this. |

Each new test and the mutants that make it fail:

1. `test_a_cancelled_row_that_reports_a_fill_with_no_price_was_booked_as_nothing_executed`: M0, M1. **Guards.**
2. `test_the_filled_guard_cancelled_its_own_order_into_a_row_it_booked_as_nothing`: M0, M1. **Guards.**
3. `test_a_lost_order_history_reported_cancelled_with_an_unpriced_fill_freed_the_decision`: M0, M1, M5. **Guards.**
4. `test_a_cancelled_row_with_nothing_filled_still_settles_and_frees_the_decision`: M2, M3. **Guards requirement zero.**
5. `test_a_lost_order_cancelled_with_nothing_filled_still_leaves_the_register`: M2, M3. **Guards requirement zero.**
6. `test_a_cancelled_partial_with_a_readable_price_still_books_its_contract`: M4. **Guards requirement zero.**

Result: 6 of 6 fail against at least one mutant, and 0 are decorative. Tests 4 to 6 are meant to
pass on the pre-fix code. They check the other direction: a guard wider than this fix would
refuse legitimate settlements, and these tests catch that.

The mutant results agree with every mutation claim in the commit message.

## 3. Call path from `tbot.app:main`

- `main` (app.py:4779) calls `build()` (app.py:3724). `build` constructs
  `Engine(broker=... _live_broker(...))` at app.py:4680-4687. `_live_broker` (app.py:237)
  constructs `WebullBroker(**creds, protective_orders_enabled=protective)` at app.py:280.
- The loop runs `Application.run` (app.py:1243), then `run_once` (app.py:954), then
  `self.engine.tick(at)` (app.py:1057), which is `Engine.tick` (engine.py:797).
- **Reconcile path.** `Engine.tick` calls `self.broker.reconcile()` at engine.py:1018, inside
  `try`. That reaches `WebullBroker.reconcile` (webull.py:2547), then
  `_settle_unsettled` (2671, wrapped in `except Exception`), then `_settle_unsettled_inner`, then
  `_settle_one` (2798), then `_placed_from_row` (1613), where the new `elif` is. The new log branch
  is in `_settle_one`.
  - Reconcile also calls `_placed_from_row` from `_emit_known` (2666) and
    `_describe_foreign` (2960). A row downgraded to non-terminal there has no fills.
    `Engine._book_discovered` (engine.py:1394) skips any order without fills
    (`if not order.fills: continue`), so nothing is booked and nothing changes downstream.
  - `_refresh_protection` does not read these orders. The standing-sell state comes from
    `broker.protection_state`, which classifies status words with its own table in
    `broker/base.py`. It does not go through `_placed_from_row`.
- **Entry path.** `Engine.tick` calls `self.broker.submit(intent, key)` at engine.py:1358, inside a
  `try` that runs through engine.py:1384 `except Exception`. That reaches
  `WebullBroker.submit` (1369), then `_read_response` or `_poll`, then `_placed_from_row`. The
  row's status is now non-terminal, so `submit` keeps polling, then runs `_cancel_and_confirm`,
  then `_remember_unsettled`, then raises the existing `BrokerError("... outcome is unknown")`.
- **Exit path.** `submit` is also called at engine.py:2200. That call is inside a `try` that the
  handlers at engine.py:2234, 2252, 2260 and 2294 cover.

Raises: the diff adds no `raise`. The only raise this change makes reachable is `submit`'s
existing `BrokerError`, and both engine callers catch it. `_placed_from_row` does not raise.
`rebuild_portfolio` (storage/trades.py:590) and the boot path in `build()` never construct or
call this adapter's parsing. The replay in section 4 confirms that.

## 4. Live-ledger replay

- I opened `~/.trading-bot/tbot.sqlite3` with `mode=ro` and copied it **once**, using the SQLite
  backup API, to `<worktree>/replay_tmp/tbot.sqlite3` (120,373,248 bytes).
- The first attempt at `rebuild_portfolio` failed because my harness passed a plain
  `sqlite3.connect` connection, with no row factory, and `load_fills` indexes rows by column name.
  That was an error in my harness, not in the code. I reran on the same copy, opened through
  `tbot.storage.db.connect`, and did not make a second copy.
- Environment for the run: `TBOT_DATA_DIR` pointed at the copy.
  `TBOT_ALLOW_WEBULL=""` and `OPENROUTER_API_KEY=""`. `app._WEBULL_ARMED_AT_START` was forced to
  False. `socket.connect` was blocked, and 0 outbound connects were attempted. The worktree has no
  `.env`. The worktree `webull.py` (the one containing `_FINISHED`) was confirmed as the module
  loaded.
- **`rebuild_portfolio`: OK.** Cash 957.7500342, 0 open.
- **`build()`: OK.** "replayed 46 fills from the ledger: cash $957.75, 0 open". The broker was
  `StrandedBookBroker`, which is expected with the venue disarmed. Two ERROR lines appeared, the
  "replay skipped 3 cross-venue fill(s)" line and "DESK HALTED AT BOOT". Both exist before this
  change and neither comes from it.
- Read-only `curl http://127.0.0.1:8787/api/account` returned cash 957.7500341999998 and
  float_equity 847.719137. That is the same book to the cent.
- I deleted the copy and the whole `replay_tmp` directory afterwards.

## 5. Behaviour notes (none blocking)

- **Cycle cost.** A CANCELLED row with an unpriced fill is now non-terminal. `submit` therefore
  polls until `poll_until`, then spends up to the cancel reserve in `_cancel_and_confirm`. The
  cancel is a harmless request against an order that is already cancelled. The FILLED-without-price
  shape already took this path, and the time comes from the budget `submit` has already been
  given, so this is not new behaviour.
- **Re-proposing the same decision.** While the order is held unsettled, each re-proposal of that
  decision goes through `_settle_unknown`. That costs at most
  `max(MIN_SUBMIT_BUDGET_S=1.0, min(cycle budget, submit budget))` of polling and then raises the
  refusal. This is the existing path for a lost order.
- **Log wording for FILLED.** The new `_settle_one` branch keys on `word in _TERMINAL_STATUS`. A
  lost order whose history row says FILLED with no readable price is now logged as "finished at
  the venue ... fill cannot be read" instead of "STILL WORKING". This is more accurate, and it
  changes only the text of an ERROR line.
- **Restart.** The unsettled register lives in process memory. After a restart the re-buy guard
  for that decision is gone. This limitation existed before the change and the commit message
  states it.
- **Not observed live.** No row of this shape has been seen from the venue. It is reachable
  through the adapter's own FILLED guard, and the scripted venue reproduces it.

## 6. Cleanup

- The ledger copy was deleted. The mutation scratch copy of `src/`, the XML files and the scripts
  were removed from the scratchpad.
- The worktree's `__pycache__` directories and `.ruff_cache`, created by these runs, were removed.
  `git status --porcelain --ignored` in the worktree shows only this notes file.
- No order was placed, cancelled, amended or previewed. The running bot was not touched. The only
  request to it was one read-only `curl` to `/api/account`.
