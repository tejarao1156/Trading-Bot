# Fix group A-1: independent verification

- **Verifier:** independent verifier. I did not write this fix. Every result below comes from running the code, not from reading the author's report.
- **Tree:** `72db152`, detached in worktree `wf_1d328f88-92d-12`. Its parents are `5f55621` (the fix) and `72db152` (the test repair), on base `4dc7d6e` (= `base_tsla`).
- **Claims:** BLIND-RUN-A-2026-09-22 survivors 0, 57, 1 and 21, all rated MONEY.
- **Date:** 2026-09-23, roughly 01:30 to 02:45 CT.
- **Where this file lives:** worktree isolation refused a write to the shared checkout's `docs/audit/`. This file is therefore at `.claude/worktrees/wf_1d328f88-92d-12/docs/audit/fix-A-1-verify.md`. It is the only file this worktree leaves behind.

## Verdict: SAFE TO MERGE

| check | result |
|---|---|
| `ruff check src tests scripts` | **All checks passed** (rc 0) |
| Full suite, counted from the junitxml | **3,908 tests, 0 failures, 0 errors, 9 skipped** (423 s) |
| New tests, mutation-proven | **9 of 9** fail when their defect is reinstated. **0 are decorative.** |
| Modified test (`test_venue_discovery`) | Fails on the pre-fix code and under M1/M1b, as it should |
| Call path from `tbot.app:main` | Traced below. Both fixes are on the live cycle path and the boot path. |
| Live-ledger replay (copy made once, mode=ro source) | **ok.** `rebuild_portfolio` and `build()` both succeed. Copy deleted. |
| Blocking open items | **0** |

## 1. Lint and suite

- `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!`.
- `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` exited with rc 0. The junitxml testsuite reads tests=3908, failures=0, errors=0, skipped=9. There are 3,908 `<testcase>` elements and none carries a failure or error child.
- All 9 new tests appear in that junitxml and all 9 passed.
- `pyproject.toml` sets `pythonpath = ["src", "."]`, so the suite imports the worktree's `src`. The replay script asserted `tbot.__file__` sits under the worktree.

## 2. Mutation proofs

For each mutation I edited the source, ran the named tests, and restored the file. A final `git diff` was empty. The failure text shown is the first `E ... AssertionError` line of each run.

### 2a. The whole defect: pre-fix `src/` from 4dc7d6e with the new tests

I checked out `engine.py` and `trades.py` from 4dc7d6e and ran the new and modified tests against them.

These tests **FAIL**, each on its intended assertion:
- `test_a_discovered_remainder_reaches_the_ledger_under_the_key_the_book_used`: `['...:0'] == ['...:0:2']`
- `test_a_discovered_remainder_survives_a_restart`: `the book holds 1 while the venue holds 2` (`assert 1 == 2`)
- `test_the_venue_fill_line_named_a_key_the_book_does_not_hold`
- `test_a_second_round_trip_reused_the_first_exits_key`: the same key `exit|2026-09-14|...|1|1.00#0` twice
- `test_an_exit_that_booked_nothing_was_reported_closed`: `[closed]` printed with nothing booked
- `tests/test_venue_discovery.py::test_a_discovered_fill_replays_identically_after_a_restart`

These tests **PASS** on the pre-fix code, by design. Each guards the other direction, against a mistake the *fix* could make, and each is proven against its own mutation in 2b:
- `test_the_same_cumulative_after_a_restart_is_still_booked_once`
- `test_the_exit_key_is_the_same_after_a_restart`
- `test_a_zone_spelled_differently_on_replay_changed_the_exit_key`
- `test_a_sell_the_book_refused_is_not_retried_as_a_collision`

### 2b. Targeted mutations on the fixed tree

| mutation | tests that FAIL (on the intended assertion) | tests that pass under it |
|---|---|---|
| M1: `record_order` ignores `fill_keys` (`booked_as = None`) | `..._reaches_the_ledger_under_the_key_the_book_used`, `..._survives_a_restart`, `test_a_discovered_fill_replays_identically_after_a_restart` | `..._still_booked_once` (expected) |
| M1b: engine records the pre-fix `replace(order, idempotency_key=base, fills=fills)` | the same three | none |
| M2: VENUE FILL line names `f"{base}:{i}"` | `test_the_venue_fill_line_named_a_key_the_book_does_not_hold` | none |
| M3: exit key built with `round_trip=None` | `test_a_second_round_trip_reused_the_first_exits_key` | none |
| M4: `already_held` forced to False | `test_an_exit_that_booked_nothing_was_reported_closed` | `test_a_second_round_trip...` (the key fix alone saves it, as expected) |
| M3+M4: the original exit defect | `test_a_second_round_trip...`, `test_an_exit_that_booked_nothing...` | none |
| M6: `round_trip=now` | `test_the_exit_key_is_the_same_after_a_restart`, `test_a_zone_spelled_differently...` | none |
| M7: collision detected by `apply_order(order) == 0` | `test_a_sell_the_book_refused_is_not_retried_as_a_collision` (the line reads `NOT SENT`) | none |
| M8: `.astimezone(dt.UTC)` removed | `test_a_zone_spelled_differently_on_replay_changed_the_exit_key` | none |
| M9: ledger key drifts from the book key (suffix `x`) | `test_the_same_cumulative_after_a_restart_is_still_booked_once` (rediscovery re-booked: `['VENUE FILL:...'] == []`), `..._reaches_the_ledger...` | none |
| M10: the `already_held` branch does not retire the key | `test_an_exit_that_booked_nothing...` (`the spent key was offered again`) | none |
| M11: the `already_held` branch passes the real order to `_count_the_non_fill` | `test_an_exit_that_booked_nothing...` (`EXIT NOT FILLING counter was cleared`) | none |

- **Result:** each of the 9 added tests fails under at least one mutation of the code it names, so **9 genuine and 0 decorative.** The one modified test also fails under M1 and M1b.
- **The 72db152 repair holds.** `test_the_exit_key_is_the_same_after_a_restart` now fails under M6. The review of 5f55621 had found that it did not.

## 3. Call path from `tbot.app:main`

- `app.main` (app.py:4702) calls `build()` (app.py:4846).
- Inside `build()`:
  - `rebuild_portfolio(conn, capital)` (app.py:4582) replays `fill.idempotency_key` exactly as stored. For a discovered delta that key is now `{base}:{leg}:{cum}`.
  - `Engine(..., on_order=_on_order, known_order_key=_known_order_key)` (app.py:4603/4628).
  - `_on_order` calls `record_order(conn, order)` (app.py:4529-4534).
- The loop runs `_serve`/`_run_loop` (app.py:4884/4886), then `Application.run_once`, then `self.engine.tick(at)` (app.py:1055).
- **Discovery fix.** `Engine.tick` calls `self._book_discovered(found, ...)` (engine.py:1038, inside try/except). That calls `apply_fill(..., fill_key=f"{base}:{i}:{cum}")`, then `self._record(_as_booked(order, base, fills, fill_keys))` (engine.py:1500). `_record` is guarded by try/except and calls `on_order`, which calls `record_order`. `record_order` reads `getattr(order, "fill_keys", None)` and writes those exact keys (trades.py:269-290).
- **Exit fix.** `Engine.tick` calls `self._run_exits(...)` (engine.py:1095, inside try/except).
  - The key is `self._idempotency_key(intent, now, kind="exit", round_trip=pos.opened_at)` (engine.py:2193).
  - Then `broker.submit`, `_attempt_settled`, the `already_held` check through `Portfolio.has_fill`, `apply_order`, `_record`, and on a collision `_retire_attempt` plus `_count_the_non_fill(replace(order, fills=[]))`.
  - All of this runs inside the per-position `try` (outer `except Exception` at engine.py:~2250).
- **Venue cache.** `WebullBroker.submit` (webull.py:1359-1363) returns `self._orders[known]` for a key it has already seen. This is the same cache as `SimulatedBroker`, so the exit-key fix applies at the live venue too.

**Raise audit** (today's near-miss rule):
- The diff adds no `raise`.
- `DiscoveredBooking` is a frozen, slots subclass of the frozen, slots `PlacedOrder`. Import succeeded across all 3,908 tests.
- `record_order` still catches `sqlite3.Error` and never raises.
- The only change to `rebuild_portfolio` is a comment.
- `round_trip.astimezone(dt.UTC)` on a naive `opened_at` does not raise; Python treats it as local time. It is also inside the per-position try.

**Upstream and downstream:**

| | discovered-delta key | exit round-trip key |
|---|---|---|
| Writer | `_book_discovered`, every tick after a successful reconcile | `_run_exits`, every tick where `level.may_close` |
| Reader | `rebuild_portfolio` at boot, which feeds `_unbooked_deltas` through `booked_under` | `broker.submit` (Webull `client_order_id` digest, and the `_by_key` cache) |
| Across a restart | replayed byte-identical | `opened_at` is rebuilt from the same opening fill, normalised to UTC |
| Venue | `base` carries the venue (`venue-fill|webull|...`) | — |

## 4. Live-ledger replay

1. I copied `~/.trading-bot/tbot.sqlite3` once, through `sqlite3.connect("file:...?mode=ro", uri=True).backup(...)`, into the worktree (119,263,232 bytes).
2. `rebuild_portfolio(copy, 1000.0)` returned 49 fills in the ledger and 0 `venue-fill` rows, so no legacy unqualified discovered row exists. There were 26 exit rows.
   - The book is **flat**, cash **$957.75**.
   - At 2000.0 capital the cash is $1,957.75, which matches the author's figure.
   - It logged the 3 already-known cross-venue simulator fills as refused, which is pre-existing.
3. `build({TBOT_DATA_DIR: <copy dir>, TBOT_DRY_RUN: true}, no TBOT_/WEBULL/SUPABASE vars)`:
   - Run from the worktree, which has no `.env`, so there was no mirror and no venue call.
   - It **returned an Application**.
   - Its log line: `replayed 46 fills from the ledger: cash $957.75, 0 open`.
   - The broker was `StrandedBookBroker(webull)`, and the log reported `DESK HALTED AT BOOT`. That is the designed boot guard for a Webull ledger with no credentials, not a failure of this diff.
4. **Result: ok.** I deleted the copy and its data dir.
5. Because the live book is flat, deploying the new exit-key format carries no mid-position risk.
6. The live API on :8787 did not answer a read-only curl at about 02:32 CT (HTTP 000). I did not touch it.

## Non-blocking observations for the tracker (not defects in this diff)

1. **Out of scope, and present on base too.** `_unbooked_deltas` still reads an unqualified `{key}:{leg}` as "the whole cumulative is booked". The submit path books a partial fill under exactly that unqualified key (`Portfolio.apply_order`).
   - **Unit probe:** `apply_order(own order, 1 of 2)` then `_unbooked_deltas(key, cumulative 2)` returned `[]`.
   - **Consequence:** if `_cancel_remainder` leaves a remainder working ("remainder left working at the venue") and it later fills, discovery never books it.
   - A-1's survivors are about *discovered* orders, so this is outside the claim.
   - I demonstrated the mechanism only at unit level. I did **not** verify end-to-end reachability at Webull.
   - It deserves its own triage.
2. **Edge case, low severity.** `load_fills` orders the replay by `filled_at` text, while the live book applies fills in arrival order. If a same-contract fill with an earlier `filled_at` arrives *after* a later opening fill, the replayed `opened_at` can differ from the live one, and so can the post-restart exit key.
   - The only thing that key protects is the crash between submit and record.
   - On restart, reconcile and discovery book the lost order's fills before `_run_exits` runs, so I did not find a path to a double sell.
   - Not verified by a run.

## Cleanup

- Deleted every file I created in the worktree: the ledger copy, the replay data dir, the junitxml, the mutation and replay scripts, the probe, `.ruff_cache` and `__pycache__`.
- `git status --porcelain --ignored` shows only this notes file. HEAD is still `72db152`, detached.
- I made no commits, merges or branch moves.
- I placed, cancelled, amended and previewed no order.
- I left `.env` and the plist untouched.
