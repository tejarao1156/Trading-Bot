# Independent verification: fix group A2-6 (survivors 59, 60, 61), round 2

- **Verifier:** independent. I did not write this fix. I did not read the author's report; the commit message was read only to learn which files changed.
- **Under test:** `5e83326` ("A three-contract phantom sell shadowed the same lot three times, untested"). The group is three commits on `4dc7d6e`: `e49813e`, `e6d47fa`, `5e83326`. `5e83326` is tests-only.
- **Checkout:** `git checkout --detach 5e83326` in worktree `wf_1c5b4167-cb3-2`. The merge base with `base_tsla` (`211a8db`) is `4dc7d6e`. `base_tsla` has 46 commits the group does not.
- **Files changed, `4dc7d6e..5e83326`:** 4 files, +940/-39:
  - `src/tbot/storage/roundtrips.py`
  - `src/tbot/storage/ledger_join.py`
  - `src/tbot/learning/loop.py`
  - `tests/test_round_trips_pair_by_the_venue_the_replay_uses.py` (new, 23 cases)
- **Previous round:** `fix-A2-6-verify.round1.md` refused `e6d47fa` on B1. B1 was that the `taken` set had no test. Section 2 re-proves it.
- **Where this file is:** the worktree's `docs/audit/`. The worktree isolation refused a write to the main checkout's `docs/audit/`. This file is untracked and is not part of the fix's commit.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean**. "All checks passed!", exit 0 |
| Full suite, counted from junit `<testcase>` | **3,922 tests, 0 failures, 0 errors, 9 skipped**. pytest exit 0 |
| Added tests | **23 cases (22 functions, one with 2 params). 23 genuine guards, 0 decorative.** Each fails under at least one reinstated defect. Control run: 0 of 23 fail |
| Round-1 blocker B1 (`taken` ignored) | **now caught** by 2 cases |
| Round-1 N1 (first-lot price) | **now caught** by 1 case, for the entry price and for the exit price |
| Call path from `tbot.app:main` | traced, boot path included. The diff adds no `raise` |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK**. Cash 957.75, 0 open, realised -40.00, reserve 110.03. These equal live `/api/account` to the cent. The copy's `lessons.json` is byte-identical after boot |
| blocking open | **0** |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python` (3.12). `pyproject` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src`. The mutation results in section 2 prove it: editing worktree source changed the test outcomes.
- **Import path outside pytest:** the venv's own import of `tbot` resolves to the main checkout. Every probe script therefore called `sys.path.insert(0, <worktree>/src)` and asserted that `tbot.__file__` started with the worktree path.
- **ruff:** `ruff check src tests scripts` printed "All checks passed!" and exited 0.
- **Suite:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, with `PYTHONDONTWRITEBYTECODE=1`.
  - Counted by parsing `<testcase>` elements: 3,922 total, 0 failures, 0 errors, 9 skipped.
  - The junit root attributes agree: tests=3922, failures=0, errors=0, skipped=9, 143.6 s.

## 2. Mutation testing

**Method.** For each mutation:

1. Replace exactly one anchor in the worktree source. The harness asserts the anchor occurs once.
2. Run only `tests/test_round_trips_pair_by_the_venue_the_replay_uses.py` with junit output, and list the failing cases.
3. Restore all four files byte for byte and assert each restore by SHA-256.

At the end, `git status --porcelain --ignored` was empty.

**Control (no change): 23 cases, 0 fail.**

### Whole-file reinstatement (the three source files replaced from an earlier commit)

| source | failing cases |
|---|---|
| all three at `4dc7d6e` (pre-fix) | 16 of 23 |
| all three at `e49813e` | 7 of 23 |
| `loop.py` alone at `e49813e` | 6 of 23 |
| all three at `e6d47fa` | 0 of 23. Expected: `5e83326` changes tests only |

### Single-anchor mutations

| mutation (the defect reinstated) | failing cases |
|---|---|
| **M59a** venue-blind FIFO, `k = 0`. This is survivor 59 | 8, including `test_round_trips_pair_by_the_venue_the_replay_uses` and `test_same_venue_trips_keep_their_first_in_first_out_order` |
| M59b the fallback never pairs (`k = None`) | 4: `test_a_phantom_close_the_venue_never_answered_is_still_held_apart`, `..._lot_paired_with_one_phantom_sell...`, both `two_venues` params |
| M59c the fallback ignores when a lot was opened | 1: `test_a_cross_venue_sell_never_closes_a_lot_opened_after_it` |
| M59d unknown venue treated as a disagreement (`lot[4] == venue`) | 1: `test_a_lot_with_no_recorded_venue_is_still_closed_by_any_sell` |
| Me6a no `phantom_close` mark set | 6, including `test_a_real_close_after_a_phantom_one_re_admitted_the_phantom_graded_lesson` |
| Me6b `cross_venue_artifacts` ignores the mark | 6 (the same six) |
| Me6c `recorded_venues` ignores the mark | 6 (the same six) |
| Me6d every open lot shadowed (over-enforcement) | 1: `test_a_phantom_sell_shadows_only_as_many_lots_as_it_sold` |
| Me6e the mark put on every trip once any phantom exists (over-enforcement) | 2: `test_a_real_round_trip_after_the_phantom_is_still_graded`, `test_a_phantom_sell_shadows_only_as_many_lots_as_it_sold` |
| **Me6f `taken` ignored, `victim = next(iter(open_then), None)`. This is round-1 B1** | **2: `test_a_three_contract_phantom_sell_shadowed_the_same_lot_three_times`, `test_a_lot_paired_with_one_phantom_sell_was_shadowed_by_another`** |
| Me6j no `taken.add` in the MIXED branch | 1: `test_a_lot_paired_with_one_phantom_sell_was_shadowed_by_another` |
| Me6g `_one_decision` drops the mark | 1: `test_one_phantom_shadowed_lot_withholds_its_whole_two_lot_decision` |
| Me6h the mark joined the way venues are ("unknown if any lot has none") | 1: the same test |
| Me6k `reason: cross_venue` dropped from the orphan | 3 |
| **M60a keep the first lot only (`if held:`). This is survivor 60** | 6, including `test_a_two_lot_entry_joins_all_of_its_money_to_its_decision` |
| M60b / M60c exit venue taken from the last / first lot | 2 each: both `two_venues` params |
| M60d lots from two different orders summed under one key | 1: `test_two_entry_orders_under_one_decision_are_still_a_duplicate` |
| M60e no `try` around the sum (`raise`) | 1: `test_summing_a_decisions_lots_never_raises_out_of_the_join` |
| **M60f entry price = first lot's. This is round-1 N1** | 1: `test_a_partly_filled_entry_was_priced_at_its_first_fill_only` |
| M60f2 exit price = first lot's | 1: the same test |
| M60g / M60h entry / exit fees not summed | 2 each |
| **M61a `read_round_trips` returns `([], [])`. This is survivor 61** | 1: `test_an_unreadable_ledger_is_not_a_ledger_with_no_trips` |
| M61b `_decision_of_order` returns `{}` | 1: `test_unreadable_order_keys_are_not_a_ledger_with_no_decisions` |
| M61c the join treats `None` as empty | 3, including `test_a_closed_connection_is_not_an_empty_ledger` |
| M61d an empty ledger reported unavailable (over-enforcement) | 1: `test_a_readable_empty_ledger_is_still_an_honest_zero` |
| M61e `load_round_trips` passes `None` through | 1: `test_load_round_trips_still_never_raises_on_an_unreadable_ledger` |

### Per-test guard (one mutation each test fails under)

1. `test_round_trips_pair_by_the_venue_the_replay_uses`: M59a
2. `test_the_real_close_prices_the_trip_and_the_phantom_still_withholds_the_lesson`: M59a, Me6a
3. `test_a_real_close_after_a_phantom_one_re_admitted_the_phantom_graded_lesson`: M59a, Me6a
4. `test_a_real_round_trip_after_the_phantom_is_still_graded`: Me6e (the over-enforcement direction)
5. `test_a_phantom_sell_shadows_only_as_many_lots_as_it_sold`: Me6d
6. `test_a_three_contract_phantom_sell_shadowed_the_same_lot_three_times`: Me6f
7. `test_a_lot_paired_with_one_phantom_sell_was_shadowed_by_another`: Me6j
8. `test_a_phantom_close_the_venue_never_answered_is_still_held_apart`: M59b
9. `test_a_cross_venue_sell_never_closes_a_lot_opened_after_it`: M59c
10. `test_a_lot_with_no_recorded_venue_is_still_closed_by_any_sell`: M59d
11. `test_same_venue_trips_keep_their_first_in_first_out_order`: M59a
12. `test_a_two_lot_entry_joins_all_of_its_money_to_its_decision`: M60a
13. `test_a_partly_filled_entry_was_priced_at_its_first_fill_only`: M60f
14. `test_a_two_lot_entry_closed_at_two_venues_is_held_apart[webull-then-simulator]`: M60b
15. `test_a_two_lot_entry_closed_at_two_venues_is_held_apart[simulator-then-webull]`: M60b
16. `test_one_phantom_shadowed_lot_withholds_its_whole_two_lot_decision`: Me6g
17. `test_two_entry_orders_under_one_decision_are_still_a_duplicate`: M60d
18. `test_summing_a_decisions_lots_never_raises_out_of_the_join`: M60e
19. `test_an_unreadable_ledger_is_not_a_ledger_with_no_trips`: M61a
20. `test_unreadable_order_keys_are_not_a_ledger_with_no_decisions`: M61b
21. `test_a_closed_connection_is_not_an_empty_ledger`: M61c
22. `test_a_readable_empty_ledger_is_still_an_honest_zero`: M61d
23. `test_load_round_trips_still_never_raises_on_an_unreadable_ledger`: M61e

**Totals: 23 guard, 0 decorative.** Each named test for survivors 59, 60 and 61 fails with its own defect reinstated and passes once the code is restored. The over-enforcement direction is covered by tests 4, 5 and 22.

## 3. Call path from `tbot.app:main`

**Boot (the replay path)**

1. `main()` (app.py:4702) calls `build()` (app.py:3647).
2. `build()` calls `connect`, `migrate`, then `rebuild_portfolio(conn, capital)` (app.py:4581). That function does not read the changed modules.
3. It calls `LearningLoop(path=lessons.json, conn=conn)` and then `learning.load()` (app.py:4644-4657).
4. `load()` calls `restate_path_performance()` (loop.py:1540).
5. That calls `round_trip_net`, `recorded_venues`, `ledger_tiers` and `cross_venue_artifacts` (loop.py:962-979).
6. Each of those calls `join_round_trips` (ledger_join.py:147).
7. `join_round_trips` calls `read_round_trips`, `_decision_of_order` and `_one_decision`.
8. `read_round_trips` calls `venues_disagree` (risk/portfolio.py:96).

The new import `storage.roundtrips -> risk.portfolio` creates no cycle, because `portfolio` imports only `broker.base` and `compute.timeto`. The full suite and `build()` both imported it without error.

**Each cycle**

- `_learn`, then `loop.recalibrate(...)` (app.py:1941, loop.py:644), reaches the same four readers (loop.py:691-703). This runs only on a cycle in which a lesson resolved.

**Dashboard**

- `load_round_trips` is called by `/api/trades` (api.py:2979), `_realised_by_venue` for `/api/account` (api.py:3263, 3278), api.py:3765, and `/api/pnl`-family handlers (api.py:4075, 4094).
- `/api/webull` shows `unmatched_sells` filtered to Webull venue (api.py:3089).
- The readiness view calls `join_round_trips` outside any `try` (api.py:1945).

**Operator tool and research**

- `scripts/repair_lessons_from_the_ledger.py` calls `repair_from_ledger` (loop.py:714). It is not on the boot path.
- `research/option_book_replay.py:724` calls `load_round_trips`.

**Raises**

- `git diff 4dc7d6e 5e83326 | grep '^+.*raise'` finds no new `raise` statement. The only matches are comments and test names.
- `read_round_trips` and `_decision_of_order` now return `None` rather than raising. Only `join_round_trips` consumes that `None`, and it maps it to `available=False`.
- `load_round_trips` keeps its `([], [])` contract for the dashboard handlers (M61e proves this).
- `_one_decision` is wrapped in `try`/`except Exception` inside `join_round_trips` (M60e proves this).
- Could the new cross-venue pass raise? It sorts `{lot venue}` only for lots whose venue disagrees with the sell's venue. `venues_disagree` returns False whenever either side is None or unknown, so none of those lots can have a None venue, and there is no None-against-str comparison.
- The pass joins `held_at`, which holds strings only, and calls `at.astimezone`, where `at` is already validated.
- `trips.sort` and `orphans.sort` key on `(row, contract)` tuples of ints only.
- **The boot replay below ran this path on the production ledger with no traceback.**

## 4. Live-ledger replay

**Copy**

- `~/.trading-bot/tbot.sqlite3` was opened with `?mode=ro` and copied **once**, with the SQLite backup API, into `<worktree>/replay_data/` (120,860,672 bytes).
- `lessons.json` was copied beside it by a byte read. The copy's hash, `4597415b9aea0914`, equals the live file's hash.

**Isolation**

- `TBOT_DATA_DIR` pointed at the copy.
- The cwd was the copy directory, which has no `.env`. `tbot.storage.postgres.load_dotenv` reads the cwd's `.env` only.
- No Webull, Postgres or model credentials were in the process environment. The log confirms: "no SUPABASE_DB_URL", "no OPENROUTER_API_KEY".
- `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect`, `connect_ex`, `create_connection` and `getaddrinfo` were blocked.
- `tbot.__file__` was asserted to be in the worktree's `src`.

**Result**

- **`rebuild_portfolio`: OK.**
  - Cash 957.7500342, 0 open, realised -40.00, reserve 110.0308972.
  - It logged "replay skipped 3 cross-venue fill(s)", which is expected and unchanged.
- **Reader on the copy:**
  - 23 trips: 22 recorded, 1 simulated.
  - 6 orphans, all `reason=cross_venue`, all simulator order ids, each with `held_at=['webull']`.
  - 6 trips carry `phantom_close`.
  - The join is available: 23 decisions, 0 unkeyed.
  - `cross_venue_artifacts` = 6 and `recorded_venues` = 16.
  - **The sum of trip gross is -40.00, equal to the replayed book's realised P&L.** The two readers of one ledger now agree to the cent. Net is -42.25, and fees are 2.25, which matches live `fees_paid` of 2.2499658.
- **`build()`: OK.**
  - It logged "DESK HALTED AT BOOT", which is expected with the venue disarmed.
  - It logged six WARNING lines. Each names the simulator order a lesson was withheld for (`sim-20dd…`, `sim-bea1…` ×2, `sim-595f…` ×3), through `phantom_close_note`. That is three different lots for the three-contract sell.
  - `last_restatement`: restated 0, unchanged 2, saved False.
  - opening_drive: n=12, wins=2, net_after_costs=-123.12, set_aside_split_venue=6. These equal the pre-fix base figures in round 1.
  - **The copy's `lessons.json` is byte-identical after boot. The live `lessons.json` is unchanged.**
- **Matches the live bot.** A read-only `GET /api/account` returned cash 957.7500341999998, reserve 110.0308971999998, realised_pnl -40.00000000000004 and fees_paid 2.2499658. These agree with the replay to the cent.
  - The live process runs the pre-fix code, and its `realised_by_venue` shows `webull->simulator` 6 trips, -61.72.
  - After merge, those six become `webull` trips. That is the intended change.
- **Cleanup:** `replay_data/`, holding the ledger copy and the lessons copy, was **deleted**.

## 5. Upstream and downstream

- **Writer:**
  - `record_order` writes `fill` and `order_events` rows as orders fill in the trading loop, and at venue reconcile on boot.
  - Nothing new is written. `phantom_close` is a derived field, recomputed on every read.
- **Readers, and where they are visible:**
  - The trades, P&L, Webull and account panels, through `load_round_trips`: `/api/trades`, `/api/pnl`, `/api/webull` `unmatched_sells`, and `/api/account` `realised_by_venue`.
  - The readiness view, through `join_round_trips`.
  - Learning grading, both at boot (`load`, then `restate_path_performance`) and on each resolving cycle (`recalibrate`). The result is visible as `set_aside_split_venue` in the learning view.
- **Restart:** no state is added. The boot replay leaves `lessons.json` byte-identical and restates nothing.
- **Venue:**
  - Pairing follows `venues_disagree`, the same rule `rebuild_portfolio` applies.
  - Each orphan names its own venue and `held_at`.
  - The phantom note names both the foreign order id and the lot's own venue.

## 6. Non-blocking observations

These were measured, and none blocks the merge.

**N-a: `repair_from_ledger` no longer sets these lessons aside.**
- `repair_from_ledger` (loop.py:793) checks only `cross_venue_note`, not `phantom_close_note`.
- On the live phantom-then-real shape, the trip is now RECORDED. A dry run on the test fixture therefore lists the phantom-settled lesson under `changed` (was -24.10, now -26.10), where it used to be listed under `cross_venue`.
- With `--apply`, the operator script would reprice that lesson to the real Webull money. That is what the venue paid, so it is arguably a correction. The lesson stays withheld from grading, because `cross_venue_artifacts` still returns it.
- The script is operator-run and dry-run by default, and it is not on the boot path. This behaviour change has no test either way.

**N-b: misleading readiness note on an unreadable ledger.**
- When `join_round_trips` now returns `available=False` for an unreadable ledger, the readiness view (api.py:1956) prints "no trade ledger is attached". That is inaccurate for "attached but unreadable". The effect is cosmetic.
- The fall-back also prices from reflections. That is the pre-existing unavailable branch; survivor 61's own triage called the change COSMETIC.

**N-c: multi-contract entries are latent live.**
- The multi-contract path (survivor 60) is latent live, because every live entry is 1 contract.
- It is fully mutation-covered: M60a through M60h.

## 7. Hygiene

- The source was restored after every mutation, and each restore was asserted byte-identical by SHA-256.
- Apart from this notes file, `git status --porcelain --ignored` in the worktree is empty.
- `.ruff_cache` and `__pycache__` were removed.
- The ledger copy was deleted.
- My probe scripts, junit files and logs in the session scratchpad were deleted. That directory is shared with another agent, whose files were left alone.
- No order was placed, previewed, cancelled or amended. The live bot, `.env` and plists were not touched. The live ledger was opened `mode=ro` only.
