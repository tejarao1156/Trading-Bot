# Fix A2-11: independent verification

- **Commit under test:** `0a27a04` ("Guard what _learn hands the loop by value, not by keyword name"). Its parent is `617604c`.
- **Claimed target:** `survivors[51]` in `docs/audit/BLIND-RUN-A-2026-09-22.json`. This is the decorative-test gap over `Application._learn`'s `loop.record(...)` arguments (`quantity`, `entry_friction`, `portfolio`).
- **Verifier:** independent. I did not write the fix. The worktree was detached at `0a27a04`.
- **Date:** 2026-09-23.
- **Location of these notes:** this file sits in the verifier's worktree, not the main checkout. Worktree isolation refused a write to the shared checkout path.

## Summary

| check | result |
|---|---|
| Files changed | 1 added: `tests/test_learn_records_the_quantity_and_friction_it_was_handed.py` (154 lines). No `src/` change: `git diff HEAD~1 HEAD --stat -- src` is empty. |
| `ruff check src tests scripts` | "All checks passed!", exit code 0 |
| Full suite, junit, final run | **3940 tests, 0 failures, 0 errors, 9 skipped**. Exit code 0. The `<testcase>` count agrees. |
| New tests that guard (mutation-proven) | **5 of 5** |
| Decorative new tests | **0** |
| New `raise` statements | none, because no source changed |
| Call path from `tbot.app:main` to `_learn` | traced, see section 3 |
| Live-ledger replay: `rebuild_portfolio`, then `build()` | **ok / ok**. Cash 957.7500342, 0 open, matching the live `/api/account` to the cent |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Interpreter:** `.venv/bin/python`. `pyproject` sets `pythonpath = ["src", "."]`, so pytest imports the worktree's `src`.
- **ruff:** clean.
- **First full run: 3940 tests, 1 failure, 0 errors, 9 skipped.**
  - The failing test was `tests/test_venue_identity.py::test_a_concurrent_reader_tore_a_pragma_row_and_returned_500`.
  - The error was an SQLite `OperationalError("Could not decode to UTF-8 column 'type' ...")` raised inside a thread-race test.
  - This run overlapped with my ledger replay, which was a CPU- and IO-heavy process running at the same time.
  - The commit does not touch that test, `venue_identity`, or any source file. The test was last changed in `980a37e` (2026-09-22).
- **Isolation check:** I ran that one test alone 10 times on `0a27a04`. It passed 10 of 10.
- **Second full run, with nothing else running: 3940 tests, 0 failures, 0 errors, 9 skipped.** Exit code 0. Counts come from the junit root and from counting `<testcase>` elements.
- **Conclusion on the failure:** it is a timing-sensitive race test that failed under contention. It is not caused by this commit. It is recorded here because it happened.

## 2. Mutation testing of every added test

**Method**

- Each mutant was applied to `src/tbot/app.py` inside `_learn`'s `loop.record(...)` call.
- For each mutant, I ran only the new test file with junit output and counted the failing cases.
- The file was then restored byte for byte. The script checked `restored=True` after every mutant, and `git status --porcelain` was empty at the end.

| mutant | failing cases (of 5) |
|---|---|
| M0 control, no change | 0 |
| **M1: the audit's defect** (`quantity=1` and `entry_friction=None`) | 4: `test_a_three_contract_fill_was_graded_as_one`, `test_every_lesson_recorded_a_spread_cost_of_zero`, `test_a_one_lot_is_still_a_one_lot_and_its_friction_is_its_own`, `test_an_unmeasured_spread_stays_unknown_rather_than_becoming_zero` |
| M2: `quantity=1` only | 2: `test_a_three_contract_fill_was_graded_as_one`, `test_an_unmeasured_spread_stays_unknown_rather_than_becoming_zero` |
| M3: `entry_friction=None` only | 2: `test_every_lesson_recorded_a_spread_cost_of_zero`, `test_a_one_lot_is_still_a_one_lot_and_its_friction_is_its_own` |
| M4: whole round trip booked at entry (`50.0` becomes `100.0`) | 2: `test_every_lesson_recorded_a_spread_cost_of_zero`, `test_a_one_lot_...` |
| M5: `* abs(fill.quantity)` dropped from friction | 1: `test_every_lesson_recorded_a_spread_cost_of_zero` |
| M6: an unknown spread becomes `0.0` instead of `None` | 1: `test_an_unmeasured_spread_stays_unknown_rather_than_becoming_zero` |
| M7: `portfolio=None` | 1: `test_a_reentered_contract_inherited_its_lifetime_pnl_from_an_empty_map` |
| M8: `quantity` keyword removed (the loop default of 1 applies) | 2: `test_a_three_contract_...`, `test_an_unmeasured_spread_...` |
| M9: over-inflation (quantity doubled) | 3: `test_a_three_contract_...`, `test_a_one_lot_...`, `test_an_unmeasured_spread_...` |
| M10: `loop.record` skipped entirely | 5 of 5 |

**What this shows**

- **Every named test fails when the mistake it is named after is reinstated:**
  - `..._graded_as_one` fails under M2 and M8.
  - `..._spread_cost_of_zero` fails under M3, M4 and M5.
  - `..._stays_unknown_rather_than_becoming_zero` fails under M6.
  - `..._lifetime_pnl_from_an_empty_map` fails under M7.
- **Both directions are covered.** `test_a_one_lot_is_still_a_one_lot_and_its_friction_is_its_own` fails when a single fill is inflated (M9) or its friction is multiplied (M4). It passes on the correct code.
- **Genuine guards: 5. Decorative: 0.**
- The expected dollar amounts ($15.00 and $5.00) are written as literals. They are not recomputed from the fill, so the tests do not agree with themselves.
- The tests call the real `Application._learn` with a real `LearningLoop()` and a real `Portfolio`.
  - The `Application` is created with `__new__`, and a small engine stub supplies `portfolio`, `last_snapshot=None` and `marks()`.
  - `LearningLoop()` has `path=None` by default, so `save()` writes nothing, which I confirmed in `loop.py:1321`. The tests leave no files behind.
- **Not changed by this commit:** the two older decorative tests in `tests/test_open_session_gaps.py`, the AST keyword-name check and the formula recomputation, remain as they were. They are now backed by value-level guards.

## 3. Call path from `tbot.app:main`

1. `main()` (app.py:4779) calls `app = build()` (app.py:3724).
   - `build()` constructs `learning = LearningLoop(...)` (4721) and passes `learning=learning` to `Application` (4765).
   - The book is `rebuild_portfolio(conn, ...)` (4659), and it is the same object as `engine.portfolio`.
2. `main()` then dispatches on the arguments:
   - `--once` calls `app.run_once()`.
   - `--serve` calls `_serve`, which calls `_supervised`, which runs `app.run(max_cycles=...)` in a worker thread.
   - The default calls `_run_loop`, which calls `_supervised`, which calls `app.run(...)`.
3. `Application.run` (1243) calls `self.run_once()` (954) once per cycle.
4. `run_once` calls `self._learn(at, result)` (1097). The call is inside `try/except Exception: log.exception("learning failed; trading unaffected")`, so a cycle never raises from here.
5. `_learn` (1856) calls `loop.record(..., portfolio=self.engine.portfolio, quantity=int(abs(fill.quantity)) or 1, entry_friction=spread*50*|qty| or None)` (1874-1922) for every order in `result.orders` that has a fill.

**Boot and replay paths:** `_learn` is not called from `rebuild_portfolio` or `build()`. The commit adds no raise and changes no source, so no boot or replay path can change.

## 4. Live-ledger replay

**Setup**

- `~/.trading-bot/tbot.sqlite3` was opened `?mode=ro` and copied **once** into `<worktree>/replay_data/` with the SQLite backup API (120,393,728 bytes).
- `TBOT_DATA_DIR` pointed at the copy. The script asserted that `sqlite_path` resolved there and that `tbot.__file__` was inside the worktree.
- `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were empty, and `app._WEBULL_ARMED_AT_START` was set to False.
- `socket.connect` and `create_connection` were blocked, so no network access was possible.

**Results**

- **`rebuild_portfolio`: ok.** Cash 957.7500341999998, 0 open.
- **`build()`: ok.** It logged "replayed 46 fills from the ledger: cash $957.75, 0 open", and `app.learning` is a `LearningLoop`.
  - Two ERROR lines also appeared: "replay skipped 3 cross-venue fill(s)" and "DESK HALTED AT BOOT". The halt is expected with the venue disarmed.
  - Both are pre-existing messages that earlier verifiers also recorded. Neither comes from this change.
- **It matches the live bot.** A read-only `curl /api/account` returned cash 957.7500341999998, realised_pnl -40.00, and reserve 110.0309. This agrees with the replay to the cent.

**Cleanup**

- The copy (`replay_data/`) was **deleted**, and I confirmed it is absent.
- The live `~/.trading-bot/checkpoint.json` kept updating on the live bot's roughly 60-second cadence (04:09:04, then 04:10:02 CDT). The replay's checkpoint went into the copy directory.

## 5. Hygiene

- `src/tbot/app.py` was restored after every mutant.
- `.ruff_cache` and every `__pycache__` that the runs created were removed.
- The probe scripts, junit XML and logs in the session scratchpad were deleted.
- No order was placed, cancelled, amended or previewed.
- The live bot was not restarted or reconfigured, and `.env` and the plists were not touched.
- No branch was moved. HEAD is detached at `0a27a04`.
- The only file this verifier leaves is this notes file. `git status --porcelain --ignored` shows only this file.
