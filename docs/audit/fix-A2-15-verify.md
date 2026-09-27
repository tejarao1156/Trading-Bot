# Fix A2-15: independent verification

- **Commit verified:** `e88f6e0`, checked out detached in worktree `wf_b82cd86a-f33-55`. Its parent is `617604c`.
- **Claims to fix:** BLIND-RUN-A `survivors[77]`, a decorative test at `read_drive` -> `OpeningDriveLog.blocked(move=move, now=local)`.
- **Diff:** one new file, `tests/test_read_drive_permits_a_second_fire_on_a_new_move.py`, 125 lines, 3 tests. No source file changed and no `raise` was added.
- **Where these notes are:** in the worktree, at `docs/audit/fix-A2-15-verify.md`. The sandbox refused a write to the shared checkout path, so they were written here.

## Verdict

**SAFE TO MERGE.**

| check | result |
|---|---|
| `ruff check src tests scripts` | clean ("All checks passed!", run with `--no-cache`) |
| Full suite, counted from junitxml | tests=3938, failures=0, errors=0, skipped=9 |
| New tests mutation-proven | 3 of 3 |
| Decorative | 0 |
| Call path from `tbot.app:main` | traced, reachable every cycle (section 3) |
| Live-ledger replay | `rebuild_portfolio` OK, `build()` OK; cash matches live `/api/account` to the cent |
| Blocking issues | 0 |

## 1. Lint and suite

- **Command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=... tests`, run from the worktree. Exit code 0.
- **Counts,** parsed from the junitxml `testsuite` attributes: tests 3938, failures 0, errors 0, skipped 9.
- **pytest ran the worktree's code, not the main checkout's.** The mutations below were made only to the worktree's `src/tbot/compute/opening_drive.py`, and they turned the new tests red.

## 2. Mutation proof

### Method

- Each mutation was a string replacement at the `read_drive` call site (`opening_drive.py` around lines 684-690).
- Each replacement was asserted to match exactly once.
- The new test file was run under each mutation, then the file was restored byte for byte. The restore was confirmed and `git status` was clean afterwards.

### Results

| mutation | permits_a_second_fire | refuses_same_move_after_hold | refuses_new_move_before_hold |
|---|---|---|---|
| M1 `move=None, now=None` (the finding's exact mutation) | FAIL | FAIL | FAIL |
| M2 `move=None, now=local` | FAIL | FAIL | pass |
| M3 `move=move, now=None` | pass | pass | FAIL |
| M4 gate dropped (`blocked = None`) | pass | FAIL | FAIL |
| M5 `limit=1` (per-day cap ignored) | FAIL | FAIL | FAIL |
| M6 `min_gap_min=0.0` | pass | pass | FAIL |
| M7 `min_move_change=0.0` | pass | FAIL | pass |

- **Every test fails under at least one defect it is named for:**
  - The permit test kills M1, M2 and M5.
  - The same-move test kills M1, M2, M4, M5 and M7.
  - The before-the-hold test kills M1, M3, M4, M5 and M6.
- **Both directions are covered.** The permit test guards the new behaviour. The two refusal tests stop anyone "fixing" it by letting every re-fire through (M4).
- **Full suite under M1.** I ran the whole suite with the finding's exact mutation in place. The only failures were the 3 new tests, so the survivor is now killed, and only by this file. The file was restored and `git status` was clean.
- **Result:** 3 tests genuinely guard, 0 are decorative.

## 3. Call path from `tbot.app:main`

1. `main` (app.py:4779) calls `build()` (app.py:4923).
2. `build()`:
   - constructs `drive_log = OpeningDriveLog(path=data_dir/"opening_drive.json")` (app.py:4557);
   - passes it into `_make_proposer(config, dashboard, drive_log)` (app.py:4704);
   - wires `_on_order` so that it calls `_note_opening_drive(drive_log, order)` (app.py:4610). This is the **writer**, and it records the move and the fill time.
3. The loop runs `_run_loop` or `_serve`, then `_supervised`, then `Application.run`, then `run_once` (app.py:1263), then `engine.tick(at)` (app.py:1057).
4. `engine.tick` calls `self.propose(...)` (engine.py:1242), which is the `propose` closure built by `_make_proposer`.
5. `propose` calls `_opening_drive_intents(...)` when `drive_log` is set (app.py:3236-3240).
6. `_opening_drive_intents` calls `read_drive(..., drive_log=drive_log)` (app.py:2542).
7. `read_drive` calls `drive_log.blocked(move=move, now=local, ...)` (opening_drive.py:684). This is the call site under test.

Other points:

- **Reader visibility:** `/api/opening_drive` answered HTTP 200 on the live bot (read-only curl).
- **Restart:** the tests reload `OpeningDriveLog` from its on-disk file before the second read, which is the same persistence the production log relies on.
- **Venue:** the drive log is not per-venue (one log per process), so no venue question arises.

## 4. Live-ledger replay

### How it was run

- `~/.trading-bot/tbot.sqlite3` was opened `mode=ro` and copied **once** with the sqlite backup API into `<worktree>/replay_data/`. The copy was 120,528,896 bytes.
- The environment:
  - `TBOT_DATA_DIR` pointed at the copy's folder.
  - `TBOT_ALLOW_WEBULL` and `OPENROUTER_API_KEY` were set present-but-empty.
  - `_WEBULL_ARMED_AT_START` was forced to False.
  - Socket connects were blocked.
  - `tbot` was asserted to import from the worktree's `src`, and it did.
- `PYTHONPATH` could not be used for this. The path contains `https:`, so the `:` splits it, and the first attempt imported the main checkout; the assertion caught it. The run used `sys.path.insert` instead.

### Results

- **`rebuild_portfolio`: OK.** Cash 957.7500341999998.
- **`build()`: OK.**
  - The log says "replayed 46 fills from the ledger: cash $957.75, 0 open".
  - The pre-existing "DESK HALTED AT BOOT" message also appeared. It is expected with the venue disarmed and is not related to this change.
- **Live `/api/account`** (read-only) showed cash 957.7500341999998, which matches to the cent.

### Cleanup

- The copy and its side files were deleted, along with my scratch scripts, logs and junitxml.

## 5. Notes

- **This change is test-only.** The shipped code path is unchanged, so boot and replay behaviour cannot move.
- **The tests pin the shipped paper defaults** (`drive_refire_min_gap_min == 30`, `opening_drive_move_threshold == 0.003`, max fires > 1). A later config change will fail loudly in `_paper()`, not silently turn these into window-edge tests. That is intended.
- **Scratchpad hygiene.** A concurrent agent overwrote a shared scratchpad filename (`replay.py`) during this run. I re-ran under a unique name, and no copy had been made by the overwritten attempt. I did not touch the other agent's file.
- **Worktree state.** The only untracked file is this notes file.
