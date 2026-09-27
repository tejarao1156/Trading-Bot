# Independent verification: fix group DEF-1

- Commit under test: `1db59253aa6f5c524b0e9aaee3c8149b8e7a64bd` (2 commits: `f75e59e` fix, `1db5925` review-finding fix)
- Claims to fix: `BLIND-RUN-DEFERRED.json` survivors [9, 11, 20, 33] = engine-3#5, engine-3#9, test-integrity#0, REST2-1b#33
- Verified on 2026-09-24 in worktree `wf_b4028e82-4fa-28`, checked out detached at the commit. I did not read the author's report. Every result below comes from a run.
- This file sits in the verifier's worktree because the harness refused a write to the shared checkout path. Its intended home is `docs/audit/fix-DEF-1-verify.md` in the main checkout.

## 0. Base drift

- The fix branch's merge-base is `aee1d6d`. `base_tsla` is now `2c4384c`: four merges landed since then (DEF-5, CR-3b, EXV-2, FU-2).
- None of those four touch `src/tbot/engine.py`. The fix changes only `engine.py` and adds 5 test files.
- `git merge-tree --write-tree base_tsla 1db5925` merges cleanly, giving tree `70d4bf86`. No ref was moved.
- I ran the full suite on that trial-merge tree too (see section 1).

## 1. Lint and full suite (counted from the junit XML)

| run | tests | failures | errors | skipped |
|---|---|---|---|---|
| fix commit `1db5925` (worktree) | **6028** | **0** | **0** | 10 |
| trial merge `base_tsla` + fix (tree `70d4bf86`, extracted by `git archive`) | 6061 | 5* | 0 | 10 |

\* All 5 were `FileNotFoundError` for `docs/...` files. My first extraction left out `docs/`, so this came from my harness, not the code. With `docs/` added, those 5 tests (17 cases in their 3 files) ran and got **17 passed, 0 failed**. So the trial merge is green on 6061 once that is corrected.

- `ruff check src tests scripts`: **All checks passed**.
- I paused or resumed no process. No test was timing-sensitive in these runs.

## 2. Mutation proof of every added test

Each defect was put back into a scratch copy of the tree (`src/tbot/engine.py` only). All 5 new tests ran against each mutant, and the copy was restored and confirmed with `cmp` afterwards.

| mutant | what was reinstated | tests that FAILED | all others |
|---|---|---|---|
| M1 | pre-fix code: `if not already_held: apply_order(...)`, then `if already_held:` | larger_cumulative, closed_position | pass |
| M1a | skip `apply_order` when already_held (branch left fixed) | larger_cumulative, closed_position | pass |
| M1b | intermediate commit `f75e59e` state: unconditional apply, coarse `if already_held:` | closed_position only | pass |
| M2 | `if missing:` (history layer ungated when allow_remembered=False) | frozen_history | pass |
| M3 | `return` after the "left alone" error removed (falls into the ratchet) | mismatched_standing_sell | pass |
| M4 | `equity = self.portfolio.float_equity(marks)` | unrealised_gain_kill_switch | pass |

I confirmed the failure text is the named mistake, not a setup error:
- M3: `'reprice' not in [...'reprice'...]`
- M1b: `NOT SENT: the venue returned an order this book already holds ... still open` on a cycle that closed it
- M2: `STRANDED ... 6 consecutive cycles` from one frozen history print

Results:
- `tests/test_a_larger_cumulative_under_an_already_seen_key_was_never_booked.py`: **guards** (M1, M1a)
- `tests/test_a_closed_position_under_an_already_held_prefix_was_reported_not_filling.py`: **guards** (M1, M1a, M1b)
- `tests/test_a_frozen_history_quote_strands_a_position_by_itself.py`: **guards** (M2)
- `tests/test_a_mismatched_standing_sell_was_repriced_while_logged_left_alone.py`: **guards** (M3)
- `tests/test_an_unrealised_gain_does_not_release_the_daily_kill_switch.py`: **guards** (M4)

**5 of 5 mutation-proven, 0 decorative.** Each test fails only under its own mutant, so there is no cross-coupling.

### Both directions (requirement zero)

Two of these changes tighten a guard: the kill switch fires in more states, and stranding needs a fresh book. The other two change a branch. I checked the direction that must still work:

- **Kill switch.** The new test only asserts the halting direction, so I ran an uncommitted probe (deleted afterwards). $500 float, 30% limit, one leg held at $1.00:
  - -$80 realised: **not killed** at marks {}, 0.10, 2.00, 4.00 or 40.00. A marked gain cannot create a halt.
  - -$100 realised: not killed at cost. **Killed at 33.2%** with the leg marked 0.01, so a marked loss still tightens the switch.
  - This matches the `min(marked, at-cost)` design: the switch fires strictly more often only when the realised loss is at or past the limit measured at cost.
  - Existing suite tests for the "not halted" direction also pass: `test_blind_w1_s07` line 98 and `test_float_and_reserve`.
- **Stranding.** When the current snapshot carries the contract with no bid, the position is still stranded. `tests/test_halts_book_exits.py::test_a_bid_that_goes_to_zero_does_not_freeze_the_desk_for_ever` passes.
- **Ratchet.** When the standing sell's quantity matches the position, the stop is still repriced. `tests/test_protection_engine.py` asserts `"reprice" in kinds` (line 528), and it passes.
- **Exit non-fill.** An order that was already fully booked still takes the NOT-SENT / non-fill branch. The existing `test_an_exit_that_booked_nothing_was_reported_closed` passes.

## 3. Call path from `tbot.app:main`

- `main` (app.py:5621) calls `build()` (app.py:4312). That calls `rebuild_portfolio` (5487), then `Engine(..., held_quotes=get_held_quotes)` (5514/5544).
- The loop runs `Application.run` (1362), then `run_once` (1072), then `self.engine.tick(at)` (1176).
- Inside `Engine.tick` (engine.py:883):
  - `_mark_the_unsellable` (966) calls `_held_quote_map(snapshot, allow_remembered=False)` (4265), which is the engine-3#5 change at 4109.
  - `_kill_switch(local.date(), marks)` (982 and 1332) is the test-integrity#0 change at 3912.
  - `_run_exits` (1226, under `acting.may_close`) calls `Portfolio.apply_order` unconditionally, with the `already_held and not booked` branch (2529/2548). This is REST2-1b#33 plus the review fix.
  - `_maintain_protection` (1262) calls `_maintain_one` (3429), which returns early on a quantity mismatch (3494). This is engine-3#9.
- All four sites are on the live cycle path, not dead code.
- `_held_quote_map(..., allow_remembered=False)` has exactly one caller, `_mark_the_unsellable`, so the history-layer gate reaches nothing else.

### Raise / boot / replay trace (the near-miss rule)

- The diff adds **no `raise`**.
- The one new call is `Portfolio.apply_order` in the already_held case. It can raise `VenueMismatch` or anything `apply_fill` raises, but it sits inside `_run_exits`' per-position `try`: an `except VenueMismatch` branch (which records a finding) plus the outer `except Exception`. A cycle still never raises.
- `rebuild_portfolio` and `build()` call none of the four changed methods.
- `float_equity({})` is the existing at-cost path and sits inside `_kill_switch`'s own `try` / `return False, ""`.

### Upstream / downstream

| change | writer | reader | across a restart |
|---|---|---|---|
| REST2-1b#33 | the venue's order returned from `broker.submit` in `_run_exits`, every cycle | the book: `portfolio.positions`, plus `_unfilled_exit_cycles` / `exit_findings()` and DESK_BLOCKED_MARKERS on the dashboard and in learning's degraded-cycle exclusion | fills are keyed `{key}:{i}:{cum}`, and the ledger replays them identically (checked in section 4) |
| engine-3#5 | `app.get_held_quotes` over `latest["recent"]`, which `_publish` writes each cycle | `_no_bid_cycles`, the STRANDED line in `result.errors`, and the L1 freeze | in-memory, rebuilt from zero |
| engine-3#9 | the venue's `_protection_of` reading, every cycle | the error line in `result.errors` and the rejection table | none persisted |
| test-integrity#0 | ledger fills and the cycle's marks | the entry gate and the ladder (1332) | recomputed each tick from the replayed book |

Venue: the exit booking reads `order.venue` / `broker.venue` exactly as before. The other three changes are not per-venue.

## 4. Live-ledger replay

- I copied `~/.trading-bot/tbot.sqlite3` **once**, using the SQLite backup API from a `mode=ro` URI connection. The copy was 161,079,296 bytes, placed in `<worktree>/.vtmp/ledger/`.
- The run used `cwd` set to that directory (no `.env` there). No `WEBULL*`, `PG*` or `DATABASE*` variables were set. `TBOT_DATA_DIR` and `TBOT_SQLITE_PATH` pointed at the copy, with `read_only=True`. So no venue was armed: the broker wired was `StrandedBookBroker`, and no order was possible.
- `rebuild_portfolio(connect(copy), 1000.0)`: **OK**. cash=934.51, 0 open.
- `build(env=..., read_only=True)`: **OK, did not raise**. It logged `replayed 50 fills from the ledger: cash $934.51, 0 open`.
- On the built engine: `_kill_switch(today, {})` returned `(False, '')`, and `_held_quote_map(None, now, allow_remembered=False)` returned `{}`. Neither raised.
- Other lines it logged:
  - `replay skipped 3 cross-venue fill(s)`
  - `DESK HALTED AT BOOT`, which is expected when replaying a Webull ledger with no venue armed
- **The same copy through the pre-fix code (`aee1d6d` src) gave the identical output**: 934.51, 0 open, the same log lines. The diff does not touch the replay path. The 3 skipped cross-venue fills are ledger state that already existed; DEF-1 did not cause them.
- The copy, plus the `mirror_queue.db` that build() wrote beside it, was **deleted** afterwards.

**boot_replay_on_ledger_copy: ok**

## 5. Observations (not blocking)

- **Stranding needs a fresh book.** After engine-3#5, a held contract that the winning snapshot does not carry can no longer be stranded from history-layer prints. It stays unpriceable, and the desk stays frozen, until a winning snapshot quotes it without a bid. This is the conservative direction and matches the docstring's intent and the "unknown is not zero" rule. Still, during a long run of narrow-source winners, a genuinely bid-less held contract now keeps the L1 freeze longer than before.
- **Mismatched standing sell.** After engine-3#9, when the standing sell covers a different quantity than the book holds, its stop is no longer ratcheted up. The engine's own exit stage still manages that position. The survivor's final severity was COSMETIC.
- **Exit-path VenueMismatch.** In the already_held case, `apply_order` now runs its `VenueMismatch` pre-check. A fill naming a different known venue than the held lot now produces a durable `VENUE MISMATCH` finding. Before, it produced a silent non-fill with the key retired. This is reachable only if the venue returns fills labelled differently from `broker.venue` after the pre-submit gate passed. The new behaviour is the louder, correct outcome.

## 6. Hygiene

- No order was placed, previewed, cancelled or amended.
- The live bot, `.env` and plists were not touched.
- No process was resumed.
- Every scratch file I created was deleted: the mutation copy, the trial-merge extract, the ledger copy, the junit files, `__pycache__` directories and `.ruff_cache`.
- `git status --porcelain --ignored` in the worktree shows only this notes file.
- No branch was moved, merged, rebased or pushed.

## Verdict

- Lint is clean.
- The suite has 6028 tests with 0 failures and 0 errors, and the trial merge onto the current base is also green.
- 5 of 5 new tests are mutation-proven.
- The call paths are live.
- No new raise was added, and the replay of the live ledger copy is ok and identical to the pre-fix code.

**safe_to_merge: true**. Merge onto the current `base_tsla` (the trial merge is clean), with the full suite re-run after merging as usual.
