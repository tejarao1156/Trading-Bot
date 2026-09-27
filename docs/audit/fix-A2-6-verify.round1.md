# Independent verification: fix group A2-6 (survivors 59, 60, 61)

- **Verifier:** independent. I did not write this fix.
- **Commits under test:** `e49813e` ("The trades reader paired a Webull buy with the simulator's sell") and `e6d47fa` ("A real close after a phantom one re-admitted the phantom-graded lesson"). Both sit on `4dc7d6e`.
- **Checkout:** detached at `e6d47fae8a3b` in worktree `wf_b82cd86a-f33-63`.
- **Files changed:**
  - `src/tbot/storage/roundtrips.py`
  - `src/tbot/storage/ledger_join.py`
  - `src/tbot/learning/loop.py`
  - `tests/test_round_trips_pair_by_the_venue_the_replay_uses.py` (new)
- **Where this file is:** the worktree. The worktree isolation refused a write to the main checkout's `docs/audit/`.

## Verdict

| check | result |
|---|---|
| `ruff check src tests scripts` | **clean**. "All checks passed!", exit 0 |
| Full suite (junit count) | **3,919 tests, 0 failures, 0 errors, 9 skipped**. `<testcase>` count 3,919. Exit 0 |
| Added tests (20 cases in 19 functions) | **20 of 20 guard.** Each fails under at least one reinstated defect. **0 decorative** |
| Surviving mutations of the fix's own code | **2.** One is live-relevant and blocking (B1). One is latent (N1) |
| Call path from `tbot.app:main` | traced. Boot path included. No new `raise` |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **OK / OK**. Cash 957.75, 0 open, reserve 110.03. Matches live `/api/account` to the cent. `lessons.json` byte-identical after boot |
| **blocking open** | **1** (B1) |
| **safe_to_merge** | **false** |

The code behaves correctly on the live ledger today. It is not safe to merge because the one line that makes it correct on the live shape has no test (B1). This is the same situation as today's near-miss: the suite is green and nothing in it replays the production shape.

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python`. `pyproject` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src`. The mutation runs below prove it, because edits to the worktree source changed test results.
- **Outside pytest there is a trap:**
  - `PYTHONPATH` cannot carry this worktree's path, because it contains `https:` and the `:` splits it into two entries.
  - My first stats run of the fix silently imported the MAIN checkout's `src`. I discarded that run.
  - Every harness run since inserts the path with `sys.path.insert` and asserts that `tbot.__file__` starts with it.
- **ruff:** "All checks passed!", exit 0.
- **Suite:** `pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`.
  - The junit root reports tests=3919, failures=0, errors=0, skipped=9.
  - Counting `<testcase>` elements gives 3,919: 0 failures, 0 errors, 9 skipped.
  - Exit code 0.

## 2. Mutation testing

**Method.** For each mutation:

1. Replace exactly one anchor in the source. The harness asserts the anchor occurs once.
2. Run only the new test file with junit output and list the failing cases.
3. Restore the file byte for byte and assert the restore.

After all runs, `git status --porcelain` was empty.

**Control (no change): 0 of 20 cases fail.**

### Whole-file reinstatement

| source | failing cases |
|---|---|
| All three files at base `4dc7d6e` | 13/20: every 59/60/61 defect test fails. The 7 that pass are the "other direction" guards, which the base also satisfied |
| All three files at `e49813e` (before the review fix) | 5/20: `test_the_real_close_prices_the_trip_and_the_phantom_still_withholds_the_lesson`, **`test_a_real_close_after_a_phantom_one_re_admitted_the_phantom_graded_lesson`**, `test_a_real_round_trip_after_the_phantom_is_still_graded`, `test_a_phantom_sell_shadows_only_as_many_lots_as_it_sold`, `test_one_phantom_shadowed_lot_withholds_its_whole_two_lot_decision` |
| Only `loop.py` at `e49813e` | the same 5/20 |

### Targeted mutations

| mutation | fails |
|---|---|
| M59a venue-blind FIFO (`k = 0`): the defect of survivor 59 | 6: `test_round_trips_pair_by_the_venue_the_replay_uses`, `..._still_withholds_the_lesson`, `..._re_admitted_the_phantom_graded_lesson`, `..._never_closes_a_lot_opened_after_it`, `test_same_venue_trips_keep_their_first_in_first_out_order`, `test_one_phantom_shadowed_lot...` |
| M59b the fallback never pairs, so the phantom becomes an orphan and the lot stays open | 3: `test_a_phantom_close_the_venue_never_answered_is_still_held_apart`, both `two_venues` params |
| M59c the fallback ignores when a lot was opened | 1: `test_a_cross_venue_sell_never_closes_a_lot_opened_after_it` |
| M59d unknown venue counted as a disagreement | 1: `test_a_lot_with_no_recorded_venue_is_still_closed_by_any_sell` |
| Me6a no `phantom_close` mark (the defect of `e49813e`) | 5 (the same five as the whole-file `e49813e` run) |
| Me6b `cross_venue_artifacts` ignores the phantom mark | 5 |
| Me6c `recorded_venues` ignores the phantom mark | 5 |
| Me6d every open lot is shadowed, not one lot per sold contract | 1: `test_a_phantom_sell_shadows_only_as_many_lots_as_it_sold` |
| Me6e shadowing by contract, not by lot | 3, including `test_a_real_round_trip_after_the_phantom_is_still_graded` |
| **Me6f `taken` ignored** (`victim = next(iter(open_then))`) | **0 of 20. Full suite: 0 of 3,919.** See B1 |
| Me6g `_one_decision` drops the mark | 1: `test_one_phantom_shadowed_lot...` |
| Me6h `_one_decision` joins the mark the way `_joined` joins venues (unknown if any lot has none) | 1: `test_one_phantom_shadowed_lot...` |
| Me6i the phantom mark makes the trip MIXED on the money side | 5 |
| M60a keep only the first lot: the defect of survivor 60 | 5, including `test_a_two_lot_entry_joins_all_of_its_money_to_its_decision` |
| M60b / M60c the exit venue laundered to the last / first lot's venue | 2 each: both `two_venues` params |
| M60d lots from two different orders summed under one key | 1: `test_two_entry_orders_under_one_decision_are_still_a_duplicate` |
| M60e no `try` around the sum | 1: `test_summing_a_decisions_lots_never_raises_out_of_the_join` |
| **M60f entry price not quantity-weighted** | **0.** See N1 |
| M60g fees not summed | 1: `test_a_two_lot_entry_joins_all_of_its_money...` |
| M61a `read_round_trips` returns `([], [])`: the defect of survivor 61 | 1: `test_an_unreadable_ledger_is_not_a_ledger_with_no_trips` |
| M61b `_decision_of_order` returns `{}` | 1: `test_unreadable_order_keys_are_not_a_ledger_with_no_decisions` |
| M61c the join treats `None` as empty | 3, including `test_a_closed_connection_is_not_an_empty_ledger` |
| M61d over-enforcement: an empty ledger is reported unavailable | 1: `test_a_readable_empty_ledger_is_still_an_honest_zero` |
| M61e `load_round_trips` passes `None` through | 1: `test_load_round_trips_still_never_raises_on_an_unreadable_ledger` |

**Summary**

- Every one of the 20 cases fails under at least one mutation.
- Genuine guards: 20. Decorative: 0.
- Each named regression test for 59, 60, 61 and the `e49813e` review finding fails with its defect reinstated and passes once restored.

## Blocking finding B1: the fix's live-shape guard has no test

**The live shape.** Measured on the ledger copy, read-only:

- The phantom simulator sells are **multi-contract**:
  - `sim-20dd…`: -1 on 402.5C
  - `sim-bea1…`: -2 on 400C
  - `sim-595f…`: -3 on 397.5C
- They were booked against six one-contract Webull lots.
- Each contract of one foreign sell must shadow a *different* lot. The `taken` set in `read_round_trips`' cross-venue pass is the only thing that ensures this.

**The gap.** Every foreign sell in the new tests has quantity -1, so no test exercises `taken`.

- With `taken` removed, the new file passes 20/20.
- The **full suite passes 3,919/3,919**. I ran it with the mutation applied and restored the file afterwards.

**The consequence on the live ledger.** I measured it on the copy with `LearningLoop(path=<temp copy of lessons.json>, conn=ro).load()`, which is what `build()` runs at boot. The table compares that mutation with the fix as written.

| | fix as written | `taken` removed |
|---|---|---|
| phantom-marked trips | 6 | 3 |
| `cross_venue_artifacts` | 6 | 3 |
| `recorded_venues` | 16 | 19 |
| opening_drive n / wins / net | 12 / 2 / -123.12 | **15 / 4 / -141.48** |
| boot restates and saves `lessons.json` | no | **yes** (n 12 -> 15) |

**Why it blocks.** The defect `e6d47fa` exists to fix is phantom-priced lessons re-admitted to grading at boot. A plausible edit to one line brings back half of it (3 of 6 lessons, 2 phantom wins). Nothing in the suite would fail, and the boot would write the result into the primary learning store.

**Why it has to be fixed before merge.** CLAUDE.md requires a mutation-proven regression test for every bug. Today's near-miss has the same shape: the suite stayed green because no test reproduced the production ledger's shape.

**Required before merge.** Add a test that puts a multi-contract foreign sell against several one-contract lots. The live 397.5C shape is three Webull lots, a simulator -3, then Webull sells. The test must assert that every lot's decision is in `cross_venue_artifacts` and that none is in `recorded_venues`. Then prove it with Me6f.

## Non-blocking N1: latent gap in the survivor-60 fix

The quantity-weighted entry and exit prices in `_one_decision` survive mutation (M60f).

- The two-lot tests fill one order at a single price, so taking the first lot's price gives the same answer.
- The weighting only matters for one order filled in several rows at different prices, which is a partial fill.
- It is latent live: every entry is 1 contract. The live replay was unchanged under this mutation.
- A test for it is advisable, not blocking.

## 3. Call path from `tbot.app:main`

**Boot**

1. `main()` (app.py:4702) calls `build()` (app.py:4846).
2. `build()` opens `connect(sqlite_path)` and `migrate`.
3. It calls `rebuild_portfolio(conn, capital)` (app.py:4582). That function does not read the changed modules.
4. It then calls `LearningLoop(path=lessons.json, conn=conn)` and `learning.load()` (app.py:4644-4657).
5. `load()` calls `restate_path_performance()` (loop.py:1540).
6. That calls `round_trip_net`, `recorded_venues`, `ledger_tiers` and `cross_venue_artifacts` (loop.py:963-979).
7. Each calls `join_round_trips` (ledger_join.py:147), which calls `read_round_trips`, `_decision_of_order` and `_one_decision`.
8. `read_round_trips` calls `venues_disagree` (risk/portfolio.py:96). The new import `roundtrips -> risk.portfolio` creates no cycle: `portfolio` imports only `broker.base` and `compute.timeto`.

**Each cycle**

- `LearningLoop.recalibrate` (loop.py:644) reaches the same four readers (loop.py:691-698).

**Dashboard**

- `_serve` calls `create_app`.
- `/api/pnl`, `/api/trades` and `/api/webull` and two other handlers call `load_round_trips` (api.py:2979, 3278, 3765, 4075, 4094).
- The readiness view calls `join_round_trips` (api.py:1945), outside a `try`.

**Research**

- `research/option_book_replay.py:724` calls `load_round_trips`.

**Raises**

- The diff adds no `raise`.
- `read_round_trips` and `_decision_of_order` now return `None`. The only consumer of either `None` is `join_round_trips`, which maps it to `available=False`.
- `load_round_trips` keeps its `([], [])` contract (M61e proves it).
- `_one_decision` is wrapped in a `try` because readiness calls `join_round_trips` unguarded (M60e proves it).
- `round_trip_net` calls `join_round_trips` without a `try`, but `join_round_trips` guards every step that can raise.
- In the cross-venue pass, `sorted({lot venues})` could only raise on a `None` mixed with strings. That cannot happen: `venues_disagree(None, x)` is `False`, so an unknown-venue lot is paired directly and never reaches that pass.
- **The boot replay below exercised this path on the production ledger without a traceback.**

## 4. Live-ledger replay

**Copy**

- `~/.trading-bot/tbot.sqlite3` was opened `?mode=ro` and copied **once** into `<worktree>/replay_data/` using the SQLite backup API (120,623,104 bytes).
- `lessons.json` was copied beside it. The copy's hash, `4597415b9aea0914`, equalled the live file's.

**Isolation**

- `TBOT_DATA_DIR` pointed at the copy. The harness asserted that `sqlite_path` resolved there.
- The cwd was the worktree, which has no `.env`.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set but empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect` and `create_connection` were blocked.
- `tbot.__file__` was asserted to be in the worktree's `src`.

**Result**

- **`rebuild_portfolio`: OK.**
  - Cash 957.7500342, 0 open, realised -40.00, reserve 110.0308972.
  - It logged "replay skipped 3 cross-venue fill(s)", as before.
- **`build()`: OK.**
  - It logged the expected "DESK HALTED AT BOOT", because the venue was disarmed.
  - It logged six WARNING lines, each naming the simulator order a lesson was withheld for, via `phantom_close_note`.
  - `last_restatement.restated == []`, `saved False`.
  - opening_drive: n=12, wins=2, net=-123.12, set_aside_split_venue=6.
  - **`lessons.json` was byte-identical after boot.**
  - The live `lessons.json` was untouched.
- **It matches the live bot.** A read-only `GET /api/account` returned cash 957.7500341999998, reserve 110.0308971999998, realised_pnl -40.00000000000004 and open_positions 0. These agree with the replay to the cent.

**Read-only comparison across versions.** Each version ran against the same copy, using a temp copy of `lessons.json`.

| version | trips (tier) | orphans | artifacts | recorded_venues | opening_drive n / wins / net | boot rewrites lessons |
|---|---|---|---|---|---|---|
| base `4dc7d6e` | 23 (16 recorded, 6 mixed, 1 sim) | 6 no-buy | 6 | 16 | 12 / 2 / -123.12 | no |
| `e49813e` | 23 (22 recorded, 1 sim) | 6 cross_venue | **0** | **22** | **18 / 5 / -205.84** | **yes** |
| `e6d47fa` | 23 (22 recorded, 1 sim) | 6 cross_venue | 6 | 16 | 12 / 2 / -123.12 | no |

The author's measurements in the commit message are reproduced exactly.

**Cleanup.** `replay_data/` (the ledger and lessons copies) was **deleted**.

## 5. Upstream and downstream

- **Writer:** `record_order` writes `fill` and `order_events` on each submit and fill in the trading loop, and at reconcile on boot.
- **Readers:**
  - The trades, PnL and Webull panels, through `load_round_trips`.
  - The readiness view, through `join_round_trips`.
  - Learning grading, both on boot (`load` then `restate_path_performance`) and on each resolve (`recalibrate`). These are visible in `/api/learning` as `set_aside_split_venue`.
- **Restart:** nothing new is stored. The pairing is recomputed from the ledger on every call. The boot replay shows `lessons.json` byte-identical.
- **Venue:** pairing follows `venues_disagree`. Each orphan names its own venue and `held_at`. The phantom note names the foreign order id and the lot's own venue.

## 6. Hygiene

- The source was restored after every mutation, and each restore was asserted byte-identical.
- The worktree holds no source change.
- The `__pycache__`, `.ruff_cache` and `.pytest_cache` directories were removed.
- Probe scripts and junit files stayed in the session scratchpad and were deleted.
- The ledger copy was deleted.
- No order was placed, cancelled, amended or previewed.
- The live bot was not restarted or reconfigured.
- `.env` and the plists were not touched.
- No branch was moved. HEAD is detached at `e6d47fa`.
- This notes file is the only file left in the worktree.
