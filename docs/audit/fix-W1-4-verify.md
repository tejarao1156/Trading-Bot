# Fix W1-4: independent verification

- **Where this file is.** It was written in the verifier's worktree (`.claude/worktrees/wf_114a5fc3-294-4/docs/audit/`). The worktree sandbox refused a write to the shared checkout's `docs/audit/`, so it needs copying there.
- **Commit verified:** `6e19e59`, checked out detached. It contains `ddd3429` and the review fix `6e19e59`, on top of `bdfe5db`.
- **Claimed scope:** survivors [14, 20] in `docs/audit/BLIND-RUN-BCD-W1.json`.
  - Survivor 14 (MONEY): R7 compares against a counter that holds only the entry half of each open round trip.
  - Survivor 20 (COSMETIC): `Portfolio.replay`, a rebuild path with no production caller.
- **Verifier:** independent. I did not write this fix. Every result below comes from running the code, not from the author's report.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | `All checks passed!` |
| Full suite (junitxml) | 4520 tests, 0 failures, 0 errors, 10 skipped |
| Added tests that fail with their defect reinstated | 10 of 10 |
| Decorative added tests | 0 |
| Boot replay on a one-time copy of the live ledger | **ok**: `rebuild_portfolio` ok, `build()` ok |
| Blocking issues for merging this commit | 0 |
| **safe_to_merge** | **true**, with the caveat below |

**Caveat, read before closing anything on the board.** This commit closes survivor 20. It does not close survivor 14 on the live path. The commit message says so itself, and I confirmed it by running the code.

- `friction_committed` and `friction_reserved` have no caller in `src` or `scripts`.
- R7's live input is still `engine.py:4312`, `friction_spent_today=self.portfolio.friction_spent(day)`. The paid counter is unchanged.
- The same holds at `research/lab.py:2786` and `research/intraday_exit_replay.py:1084`.

Merging is safe because it changes no live behaviour. But survivor 14 must stay **OPEN** on the tracker and be assigned to the group that owns `engine.py`. The wiring is a one-line change at each of the three call sites. Once it lands, the strict xfail described below will XPASS and fail the build until its marker is removed. That is the guard against forgetting the wiring.

## What changed (read from the diff)

- **`src/tbot/risk/portfolio.py`**
  - `Position` gains two fields and one method:
    - `exit_half_per_contract`: the half-spread paid on entry, weighted across adds.
    - `entry_day`: the Eastern `market_date` of the last fill that opened or added to the position.
    - `unpaid_exit_friction()`.
  - `Book` and `Portfolio` gain two methods:
    - `friction_reserved(day)`: the unpaid exit halves of open positions whose `entry_day` is `day`.
    - `friction_committed(day)`: paid plus reserved.
  - `apply_fill` sets the new fields in its three branches: open, add, and flip. It resets them to `0.0` / `None` when the position goes flat.
  - `friction_spent` is unchanged.
  - `Portfolio.replay` is deleted.
- **`tests/test_blind_w1_portfolio.py`**: new, with 10 tests. One of them is a strict xfail.
- **`tests/test_portfolio.py::test_replay_is_pure_and_reproducible`** and **`tests/test_a_per_contract_cap_that_only_capped_one_order.py::test_the_cap_still_sees_a_lot_the_book_replayed_after_a_restart`** were migrated from `Portfolio.replay` to `record_order` plus `rebuild_portfolio`, which is the boot path. Both pass.
- **No new raise.** `apply_fill`'s existing raise (`VenueMismatch`) and its naive-timestamp refusal are unchanged. The new code calls `market_date(fill.filled_at)` only after the existing naive-timestamp refusal has run, so it cannot raise on a naive timestamp. The same call already existed for `friction_by_day`, `fees_by_day` and `realised_by_day`.
- **Nothing drops the new fields.** No code copies a `Position` in a way that would lose them: the only constructors are portfolio.py:635 and :808, and no `dataclasses.replace` or `asdict` is applied to a `Position`.

## 1. Lint and full suite

- **Lint.** `.venv/bin/python -m ruff check src tests scripts` printed `All checks passed!` (rc 0).
- **Suite.** `.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratch>/w14.xml` exited with rc 0.
  - I parsed the junitxml with ElementTree: tests=4520, failures=0, errors=0, skipped=10. There are 4520 `<testcase>` elements.
  - The 10 skipped are:
    - 6 that need the network;
    - 2 that record "live ledger has moved on";
    - 1 pre-existing xfail in `test_broker`;
    - 1 new strict xfail: `test_r7_charged_a_full_round_trip_against_a_counter_holding_only_the_entry_half`.
  - All 9 other new tests passed.

## 2. Mutation proof of every added test

Each defect was reinstated in the source, the test file was run, and the source was restored. `git status --porcelain` was empty after every round.

| mutant (defect reinstated) | test(s) that FAIL |
|---|---|
| `unpaid_exit_friction` returns 0 (reserve nothing) | `test_the_book_counted_only_the_entry_half_of_each_open_round_trip`, `test_a_partial_exit_releases_only_the_contracts_it_closed`, `test_an_add_reserves_its_own_contracts_at_its_own_spread`, `test_the_reservation_belongs_to_the_session_that_opened_it`, `test_the_reservation_survives_a_restart_because_it_is_a_projection` |
| `friction_committed` = paid only | `test_the_book_counted_only_the_entry_half_of_each_open_round_trip` |
| `friction_committed` = 2 × paid (closed trip counted twice) | `test_a_closed_round_trip_is_not_reserved_a_second_time` |
| reservation = the full spread instead of half | `test_a_candidate_that_fits_beside_the_reserved_exits_is_still_admitted` (requirement zero), plus 5 others |
| reservation sized on the entry quantity, not what remains | `test_a_partial_exit_releases_only_the_contracts_it_closed` |
| an add keeps the first fill's spread | `test_an_add_reserves_its_own_contracts_at_its_own_spread` |
| reservation not keyed by entry day | `test_the_reservation_belongs_to_the_session_that_opened_it` |
| `load_fills` drops `spread_at_fill` (restart loses it) | `test_the_reservation_survives_a_restart_because_it_is_a_projection` |
| `entry_day` not set on open | `test_the_reservation_survives_a_restart_because_it_is_a_projection` |
| `Portfolio.replay` reinstated verbatim from `bdfe5db` | `test_a_second_rebuild_path_that_raised_on_the_live_ledgers_shape_is_gone`, `test_every_rebuild_path_agrees_with_boot_on_the_live_ledgers_cross_venue_shape` (VenueMismatch) |

**The strict xfail**, `test_r7_charged_a_full_round_trip_against_a_counter_holding_only_the_entry_half`:

| case | result |
|---|---|
| Shipped code, `--runxfail` | FAILS, because the defect is live on the engine path |
| Shipped code, plain | `x`, suite green |
| `engine.py:4312` wired to `friction_committed`, plain | `[XPASS(strict)]`, reported as FAILED. The marker cannot outlive the gap. |
| Engine wired, `--runxfail` | passes |
| Engine wired and reserve-nothing, `--runxfail` | FAILS |

- **Count:** 10 of 10 added tests are mutation-proven. None is decorative.
- **One harmless mutant.** Keeping `exit_half` and `entry_day` when the position goes flat is a redundant reset, because `friction_reserved` filters `is_open` and `unpaid_exit_friction` returns 0 when flat. So that mutant correctly changes no result, and the "double the paid counter" mutant was used for the double-count test instead.

## 3. Call path from `tbot.app:main`

- **Boot:** `app.main` (app.py:5071) → `build()` (app.py:5215) → `rebuild_portfolio(conn, capital)` (app.py:4947) → `Portfolio.apply_fill` (storage/trades.py:709, which already catches `VenueMismatch`). The new fields are written here.
- **Live cycle:** `Application.run` → `Engine.tick` (engine.py:860) → `portfolio.apply_order` (engine.py:1431, 2377) and `portfolio.apply_fill` (engine.py:1562). The new fields are written here too.
- **Reader:** there is none in production. `friction_reserved` and `friction_committed` are called only from `tests/test_blind_w1_portfolio.py`.
  - R7's input comes from `Engine._account_state` (engine.py:4312), which reads `friction_spent(day)`.
  - The reporting readers `app.py:1606` and `web/api.py:3548` also read `friction_spent`.
- **`Portfolio.replay`:** the only remaining mentions are a docstring (storage/trades.py:6) and comments or docstrings in tests. `lab.replay()` and `revived.replay()` are a different class's method. Nothing in `src` or `scripts` called the deleted method.

**Upstream and downstream in sync:**
- **Writer:** `apply_fill`, on each fill in every cycle, and at boot through `rebuild_portfolio`.
- **Reader:** tests only, until `engine.py` is wired. This is why survivor 14 stays open.
- **Restart:** the value is a pure projection of the fill log. I mutation-proved this with the `load_fills` mutant above.
- **Venue:** the value is per position. There is no venue branch.

## 4. Boot replay on a copy of the live ledger

1. **Copy.** `~/.trading-bot/tbot.sqlite3` was opened as `file:...?mode=ro` and copied once with `sqlite3.backup` to `<worktree>/.verify/ledger/tbot.sqlite3` (145,170,432 bytes).
2. **Isolation.**
   - Non-unix sockets, `getaddrinfo` and `create_connection` were blocked.
   - `TBOT_*`, `WEBULL_*`, `ALPACA_*`, `OPENROUTER_*` and `SUPABASE_*` were stripped.
   - `load_dotenv` was a no-op.
   - The harness asserted `_WEBULL_ARMED_AT_START` was False and that `tbot` was imported from the worktree's `src`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.**
   - 49 fills were read. Cash was 957.7500341999998, realised -40.00, 0 open.
   - The 3 known cross-venue simulator fills from 2026-09-22 were recorded and skipped, not raised.
   - Every closed position reserved 0.
   - A second rebuild gave identical cash and committed friction.
4. **Friction on the live ledger, per day:**

   | day | spent | reserved | committed |
   |---|---|---|---|
   | 2026-09-14 | 3.0 | 0 | 3.0 |
   | 2026-09-15 | 2.0 | 0 | 2.0 |
   | 2026-09-17 | 9.5 | 0 | 9.5 |
   | 2026-09-18 | 32.5 | 0 | 32.5 |
   | 2026-09-21 | 7.5 | 0 | 7.5 |
   | 2026-09-22 | 14.5 | 0 | 14.5 |

   Reserved is zero on every day because the book is flat now. The author reports a peak intraday unreserved figure of $12.50 on 09-18. I did not reproduce that figure.
5. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: "true"})`: ok.**
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open" and returned an `Application`.
   - It came up in "DESK HALTED AT BOOT". That is the designed behaviour for a Webull ledger with no venue armed.
6. **Cross-check.** A read-only `curl http://127.0.0.1:8787/api/account`, served by the live bot on the base code, returned cash 957.7500341999998 and realised_pnl -40.00. This is identical to the replay.
7. **Cleanup.** The copy was removed in a `finally` block (`copy removed: True`).

## 5. Not verified

- **Behaviour after the engine is wired.** Wiring is out of this commit's scope. Once wired, R7 on a whole float stays unbound by this change, as the triage notes (R16 × R3 caps a day at about $45). But I did not run a live or replay session with the wiring in place to measure how many real entries it would refuse. That measurement belongs to whoever wires `engine.py`.
- **Carried positions.** A position entered on an earlier day reserves nothing on the day it is flattened, while its exit half is booked to that day as paid. This is lenient, not a new refusal. I note it only for the wiring group.

## 6. Housekeeping

- I deleted the ledger copy, `.verify/`, every `__pycache__`, `.pytest_cache` and `.ruff_cache`. HEAD is still `6e19e59`.
- `git status --porcelain --ignored` in the worktree shows only this notes file.
- All mutations were restored. `git status --porcelain` was empty after each round.
- I did not touch the live bot, `.env`, any plist, or Webull. I did not merge, rebase or push.
- The scratch scripts in the session scratchpad were deleted.
