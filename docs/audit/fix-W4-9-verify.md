# Verification of fix group W4-9 (commit 74970d2)

**Scope.** Blind audit W4 survivors 26 and 27, both in `src/tbot/ops/supervisor.py`, class `Checkpoint`.

- **#26 (`save`):** a failed save leaves its `*.tmp` file behind.
- **#27 (`load`):** valid JSON that is not an object is handed back unchanged.

**Verifier.** Independent. I did not write this fix. My worktree was detached at `74970d2`. Its parent, `1940b0b`, is an ancestor of `base_tsla`.

**Diff.** The commit touches two files: `src/tbot/ops/supervisor.py` (+27/-1) and a new file, `tests/test_supervisor_checkpoint_regressions.py` (+110).

**Where this file is.** The harness refused writes to the shared checkout. This file is therefore in the verifier worktree: `.claude/worktrees/wf_cd197cf6-52c-39/docs/audit/fix-W4-9-verify.md`.

## Verdict

**Safe to merge: yes.**

| Check | Result |
|---|---|
| `ruff check src tests scripts` | All checks passed (exit 0) |
| Full suite, counted from junitxml | `tests=4293 failures=0 errors=0 skipped=9`, 4293 `<testcase>` elements, pytest exit 0 |
| Tests added | 7 functions, 16 cases |
| Mutation-proven | 7 of 7 functions and 16 of 16 cases. Each one failed under at least one mutant. |
| Decorative | 0 |
| Boot replay on a ledger copy: `rebuild_portfolio`, then `build()` | **ok** |
| Cross-check against the live bot | Replay cash 957.7500342, 0 open, realised -40.00. `/api/account` returns the same, to the cent. |
| Merge onto current `base_tsla` | `git merge-tree` gives a clean tree. `base_tsla` has not touched either file since `1940b0b`. |
| Blocking findings open | 0 |

## 1. Lint and full suite

**ruff:** `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!".

**Suite command:** `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...`, run from the worktree root. `pyproject` sets `pythonpath=["src","."]`, so the suite imports this worktree's `src`. The mutation kills in section 2 confirm this.

**junitxml totals:**

- testsuite attributes: `tests=4293 failures=0 errors=0 skipped=9`, time 452 s.
- An independent count of `<testcase>` elements gave 4293, with 0 failure, 0 error and 9 skipped children.
- 16 of those cases come from the new file.

## 2. Mutation proof

### How it was run

- **Sandbox:** a copy of `src/`, `pyproject.toml`, `tests/conftest.py` and the new test file. The full suite was running at the same time, so the real `src` was never edited.
- **Control run:** all 16 cases were green before any mutant.
- **One mutant = one exact-string edit.** The harness asserted that the anchor appeared exactly once.
- **Running:** every case ran by its node id in a separate pytest process. A case counts as KILLED only on exit code 1, which is a test failure, not a collection error. The file was restored after each mutant, and the harness checked that the restored file matched the original byte for byte.

### Mutants

| Mutant | What it reinstates |
|---|---|
| M1 | Removes the `unlink` in `save`'s except block. This is **the original defect #26**. |
| M2 | The cleanup also unlinks `self.path`, the previous good checkpoint. |
| M3 | Drops the `tmp is not None` guard, so `os.unlink(None)` raises a TypeError that `suppress(OSError)` does not catch. |
| M4 | Removes the `isinstance(data, dict)` guard in `load`. This is **the original defect #27**. |
| M5 | The guard rejects dicts too. This is the over-refusal direction and throws away a good checkpoint. |
| M6 | The cleanup runs on the healthy path: `unlink(tmp)` before `os.replace`. |

### Which mutants each test kills

| Test (cases) | Killed by |
|---|---|
| `test_a_failed_checkpoint_save_leaves_no_orphan_tmp_file_on_a_full_disk` [replace], [fsync], [dump] | M1, each case |
| `test_a_failed_save_does_not_destroy_the_previous_good_checkpoint` | M1, M2, M5, M6 |
| `test_a_save_that_cannot_even_create_its_temp_file_is_still_not_fatal` | M3 |
| `test_a_successful_save_is_unchanged_by_the_cleanup` | M6 |
| `test_a_checkpoint_that_is_valid_json_but_not_an_object_starts_fresh` [[1]], [7], ["x"], [null], [true], [[]] | M4, each case |
| `test_a_non_object_checkpoint_does_not_crash_the_boot_path_that_reads_it` [[1]], [7], ["x"] | M4, each case |
| `test_a_well_formed_checkpoint_still_resumes` | M5, M6 |

**Result: 16 of 16 cases genuinely guard, and 0 are decorative.**

**Requirement zero is tested in both directions:**

- **Save:** a healthy save still publishes, and M6 is killed. A failed save does not delete the good file, and M2 is killed.
- **Load:** a good dict still resumes, and M5 is killed. A non-object is refused, and M4 is killed.

## 3. Call path from `tbot.app:main`

### `Checkpoint.load` (defect #27, the boot path)

`main` → `_run_loop` (app.py:4963) or `_serve` (app.py:4961) → `_supervised` (app.py:5015) → `app.resume()` (app.py:5050, defined at app.py:916) → `self.checkpoint.load()`. The next statement is `prior.get("cycles", 0)` at app.py:5051-5053. It sits outside any handler, and it is the crash site the finding names.

### `Checkpoint.save` (defect #26, the loop path)

`main` → `_run_loop` / `_serve` → `supervisor.supervise()` → `run` → `Application.run` loop → `self.save_checkpoint()` (app.py:1268). That call is inside the cycle's `except Exception` guard, and it runs once per completed cycle. `save_checkpoint` is defined at app.py:897.

### Construction

`build()` → `Checkpoint(Path(sqlite_path).with_name("checkpoint.json"))` (app.py:4720) → `Application(checkpoint=ckpt)` (app.py:4765).

### Other callers

A grep of `src` and `scripts` for `Checkpoint`, `.checkpoint` and `checkpoint.json` finds no other reader. `scripts/validate_requirements.py` only checks that the class exists.

### Does anything raise more than before?

No.

- `save` now catches strictly more cleanup work, and every new operation is inside `suppress(OSError)`. The `tmp is None` path is guarded, and M3 proves that guard is needed.
- `load` only adds a `return {}`.
- `rebuild_portfolio` and the ledger replay never touch `Checkpoint`.

### Upstream and downstream

- **Writer:** `save_checkpoint`, once per cycle.
- **Reader:** `resume()` at boot. It is visible as the "resuming after a previous run" log line and is not served to the dashboard.
- **Across a restart:** the file is exactly what crosses a restart. A non-object file is now ignored and overwritten by the first completed cycle.
- **Venue:** none. This is process-wide operator state.

## 4. Replay on a copy of the live ledger

1. **Copy.** I copied the ledger once: `sqlite3.connect("file:~/.trading-bot/tbot.sqlite3?mode=ro", uri=True).backup(...)` into `<worktree>/.verify_tmp/replay/`, 122,621,952 bytes. `~/.trading-bot/checkpoint.json` was read-only copied alongside it.
2. **Isolation.**
   - Non-unix sockets and DNS were blocked in-process.
   - `TBOT_*`, `WEBULL*` and `ALPACA*` environment variables were removed.
   - `app.load_dotenv` was replaced with a no-op.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` imported from the worktree `src`.
3. **`build({TBOT_DATA_DIR: copy dir, TBOT_DRY_RUN: true})`: ok.**
   - Inside `build`, `rebuild_portfolio` ran on the copy and logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - The broker was `StrandedBookBroker` with DESK HALTED AT BOOT. That is the pre-existing, designed guard for an unarmed Webull ledger.
   - The Application returned.
4. **Fixed code on real data.**
   - `Checkpoint.load()` on the live checkpoint copy returned a dict with keys beats, cash, cycles, level, open_positions, restarts and saved_at (cycles 8, restarts 0). The healthy path is unchanged.
   - `app.resume()` returned the same dict, and the real `_supervised(app)` logged "resuming after a previous run: 8 cycles, 0 restarts".
   - I then overwrote the copy's checkpoint with `[1]`. The real `_supervised(app)` returned a Supervisor, logged "checkpoint is a JSON list, not an object; starting fresh", and `resume()` gave `{}`. **The boot crash from #27 is gone through the real boot function, not only the test's inline copy of it.**
5. **Standalone `rebuild_portfolio(conn, 1000.0)`: ok.**
   - My first standalone call failed with `TypeError: tuple indices must be integers`. That was a harness error: I had opened a plain connection without `row_factory = sqlite3.Row`, which `storage.db.connect` sets. It was not a code failure.
   - By then the copy had already been deleted. Rather than copy the ledger a second time, I re-ran the pure, SELECT-only `rebuild_portfolio` on the live ledger opened `mode=ro` with `row_factory=sqlite3.Row`.
   - Result: cash 957.7500341999998, 0 open, realised -40.00000000000004. The three known cross-venue simulator fills were logged as skipped, which is pre-existing.
6. **Cross-check.** A read-only `curl :8787/api/account` returned cash 957.7500341999998, realised_pnl -40.00000000000004, open_positions 0. **The replay matches to the cent.**
7. **Cleanup.** The copy directory was removed by the script's `finally`, and I confirmed it no longer exists.

## 5. Non-blocking observations

- **The boot-path test does not call `_supervised`.** `test_a_non_object_checkpoint_does_not_crash_the_boot_path_that_reads_it` calls `Application.resume` and then re-types the two `prior.get` statements inline. If `_supervised` later changed how it consumes `prior`, this test would not follow it. It still kills M4 on every case, and step 4 of the replay exercised the real `_supervised` with a `[1]` checkpoint. Not blocking.
- **Pre-existing orphan in the live data directory.** `~/.trading-bot` still holds the 0-byte `tmp1tx0x7ri.tmp` from 2026-09-15, which the author disclosed. This fix only prevents new orphans from `Checkpoint.save`. `drawdown.py` and `learning/loop.py` use the same mkstemp pattern and are outside this group. I did not verify whether they clean up on failure. I did not touch the file.
- **Interrupts are not covered.** A `BaseException` such as KeyboardInterrupt during `save` would still skip the cleanup, because the handler is `except Exception`. That is outside the finding's scope.

## 6. Housekeeping

- **Deleted:** everything I created in the worktree: the sandbox, logs, junitxml, harness scripts, the ledger copy, `__pycache__`, `.ruff_cache` and `.pytest_cache`.
- **Only file left in the worktree:** this notes file.
- **Left unchanged:** HEAD is still detached at `74970d2`. Nothing was committed, merged or pushed.
- **Live bot:** it was not restarted or reconfigured. No order was placed at, cancelled at or previewed with Webull.
