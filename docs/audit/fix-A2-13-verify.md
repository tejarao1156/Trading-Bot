# Fix A2-13: independent verification

- Verified: f1b4831, checked out detached in worktree `wf_b82cd86a-f33-66`.
- Group commits on top of merge-base 617604c: 898d91f and f1b4831.
- Claims to fix: survivors[56] in `BLIND-RUN-A-2026-09-22.json`, a decorative-test finding. The guard `test_the_calibrator_is_handed_the_trade_ledger_at_both_sites` checked only that a keyword named `conn` was present. Setting `conn=None` at both `app.py` sites left the suite green.
- Date: 2026-09-23.
- Where these notes are: the requested path was `<repo>/docs/audit/fix-A2-13-verify.md` in the shared checkout. Worktree isolation refused that write, so the notes are at the same relative path inside this worktree. Copy them across if the tracker needs them there.

**Verdict: SAFE TO MERGE.**

## 0. What the group changes

The group changes tests only. No file under `src/` changes, so runtime behaviour, boot and replay are the same as base.

- **New file:** `tests/test_the_calibrator_is_handed_a_ledger_not_a_keyword.py`, with 2 tests.
- **Rewritten:** `tests/test_a_restored_calibration_does_not_republish_its_precorrection_net.py::test_the_calibrator_is_handed_the_trade_ledger_at_both_sites`. It no longer checks the AST. It builds the app and checks object identity against `Application.conn` at both sites. At site two it uses a loop built with `conn=None` and a spy on `recalibrate`. The unused `_recalibrate_calls` helper was removed, and one docstring was reworded.
- **Rewritten:** `tests/test_a_lesson_the_ledger_can_tier_is_not_untiered.py::test_build_hands_the_learning_loop_the_trade_ledger`. The AST keyword-name check is replaced by a real `build()`, a check that `loop.conn is app.conn`, and a check that the seeded round trip can be seen through `join_round_trips(loop.conn)`. The unused `ast` and `pathlib` imports were removed.

## 1. Lint and full suite (run by me)

- `ruff check src tests scripts`: **All checks passed** (rc 0).
- Full suite: `pytest -q -p no:randomly -p no:cacheprovider --junitxml=... tests`. Counted from the junitxml:
  - **tests=3937, failures=0, errors=0, skipped=9**
  - time 154.5 s

## 2. Mutation proof (the defect reinstated in `src/tbot/app.py`, then restored byte-for-byte)

| Test | Result on base code | M1: `build()` `conn=None` | M2: `_learn` `conn=None` | M3: both `None` (the audit's exact mutation) | M4: `_learn` `conn=loop.conn` | M5: `_learn` keyword deleted | M6: `build()` keyword deleted |
|---|---|---|---|---|---|---|---|
| T1 `test_build_hands_the_learning_loop_the_trade_ledger` | pass | **FAIL** | pass | **FAIL** | pass | pass | **FAIL** |
| T2 `test_the_calibrator_is_handed_the_trade_ledger_at_both_sites` | pass | **FAIL** | **FAIL** | **FAIL** | **FAIL** | **FAIL** | **FAIL** |
| T3 `test_build_hands_the_learning_loop_a_ledger_not_a_keyword_set_to_none` | pass | **FAIL** | pass | **FAIL** | pass | pass | **FAIL** |
| T4 `test_learn_hands_recalibrate_a_ledger_not_a_keyword_set_to_none` | pass | pass | **FAIL** | **FAIL** | **FAIL** | **FAIL** | pass |

- Every test fails under the audit's exact mutation (M3) and under the one-site mutation for the site it names. Each site is also guarded by at least two tests that work independently of each other:
  - `build()` by T1, T2 and T3;
  - `_learn` by T2 and T4.
- T1 and T3 do not react to `_learn` mutations, and T4 does not react to `build()` mutations. That matches what each one's name and docstring say it guards.
- Before M3, the audit reports that the full suite stayed green. After this group, M3 fails 4 named tests.
- **Mutation-proven: 4 of 4. Decorative: 0.**
- After each mutation, `src/tbot/app.py` was restored from a byte copy and confirmed identical with `cmp`.

## 3. Call path, from the entry point to the code under guard

- `pyproject.toml` `[project.scripts] tbot = "tbot.app:main"`
  - `main()` (app.py:4779) calls `app = build()` (4923).
    - `build()` (3724): `conn = connect(sqlite_path)` (3738), then `rebuild_portfolio(conn, capital)` (4659), then `LearningLoop(path=.../lessons.json, conn=conn)` (4721/4733), then `Application(learning=learning, conn=conn, ...)` (4765). This is site one.
  - The main loop calls `app.run_once()` (4958).
    - `run_once()` (954) calls `self._learn(at, result)` (1097). That call sits inside a `try/except` that logs, so a cycle never raises.
      - `_learn()` (1856) calls `loop.settle(...)`, and `if lessons:` it calls `loop.recalibrate(..., conn=self.conn)` (1943/1958). This is site two.

What stays in sync upstream and downstream:

- **Writer:** the fills ledger is written by `record_order` on each cycle's fills.
- **Readers:**
  - `recalibrate`, then `round_trip_net`, `recorded_venues` and `ledger_tiers`, feed `path_performance[...]["net_source"]`.
  - That result is published to `dashboard.calibration` / `/api/learning`.
- **Across a restart:** `build()` re-hands the same ledger connection. My replay below confirmed `app.learning.conn is app.conn` on the production ledger copy.
- **Venue:** the ledger join tiers by venue through `recorded_venues`. T3 and T4 seed the round trip at `venue="webull"`.

## 4. Replay of the production ledger

- **Copy:**
  - Source `~/.trading-bot/tbot.sqlite3`, opened as `file:...?mode=ro` (URI).
  - Copied once into `<worktree>/replay_probe/` with the sqlite backup API: 120,688,640 bytes.
- **Environment:**
  - Run against the worktree's `src` (confirmed `tbot.__file__`).
  - `SUPABASE_DB_URL` unset, no `.env` in the cwd, `TBOT_DRY_RUN=true`, `TBOT_DATA_DIR` set to the probe dir.
- **`rebuild_portfolio(connect(copy), 1000.0)`: OK.** Cash $957.75.
  - My probe printed a positions-dict length of 14. That counts every contract the dict holds. `build()`'s own log reports 0 open.
- **`build()`: OK.**
  - "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - The 3 known cross-venue simulator fills were skipped and logged, not raised.
  - Broker is `StrandedBookBroker`. The desk halted at boot as designed, because no venue was armed.
  - `app.learning.conn is app.conn` is True.
  - `app.close()` was clean.
- **Replay: OK.**
- This group adds no raise and touches no `src/` file, so no boot or replay caller can be newly affected.

## 5. Notes that do not block

- T2's site-two half stubs `settle` to return one lesson. The real settle path is T4, which drives `loop.record`, then a clock past `horizon_min`, then a real `settle` off the portfolio rebuilt at boot, then `_learn`.
- `_learn` calls `set_learned_reliability`, which is module-global state. `tests/conftest.py:129-133` resets it around every test, so it does not leak.
- T2 and T4 both drive `build()` against a ledger seeded with webull fills, so the desk halts at boot inside the test. This is the same pattern as `test_app.py`, `test_end_to_end.py` and others.
  - Everything the tests write is under `tmp_path`.
  - No order is placed: dry run, and `StrandedBookBroker`.

## 6. Hygiene

- Deleted everything I created in the worktree: the ledger copy, `lessons.json`, `mirror_queue.db` and `trials.json` that `build()` made beside it, plus `__pycache__` and `.ruff_cache`.
- The probe scripts and the junitxml were in the session scratchpad and are deleted.
- This notes file is the only thing left in the worktree.
- The live bot was not touched:
  - one read-only `curl /api/status` returned 200;
  - no `.env` or plist edits;
  - nothing was sent to Webull.
