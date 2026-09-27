# Fix W4-10: independent verification

**Commit under test:** `5b4a85e25a0422b4291de21ecc28e0652e935750`. Its parent is `1940b0b`, which is an ancestor of `base_tsla` (`32fa71d`).

**Claims:** it fixes survivors 28 and 29 in `docs/audit/BLIND-RUN-BCD-W4.json`.
- **28:** after the flock was taken, a failed write of the holder record raised a raw `OSError`. The process exited 1 with a traceback, and the descriptor kept the lock.
- **29:** when the launchd service lost the lock to a hand-run bot, it exited 0. Because the plist sets `SuccessfulExit=false`, launchd then never restarted it.

**Files changed:** `src/tbot/ops/instance_lock.py` (+108/-14) and a new file, `tests/test_instance_lock_exit_status.py` (7 tests).

**Verifier:** a separate agent in its own worktree, detached at that commit. I ran the code rather than reading the author's report.

**Where this file is.** Worktree isolation refused a write to the shared checkout's `docs/audit/`. This file therefore lives at the same relative path in the verifier worktree (`.claude/worktrees/wf_cd197cf6-52c-44/docs/audit/fix-W4-10-verify.md`). Copy it to the main checkout's `docs/audit/` to sit with the other verify notes.

## Summary

| check | result |
|---|---|
| `ruff check src tests scripts` | All checks passed (rc 0) |
| Full suite, counted from junitxml | **4284 tests, 0 failures, 0 errors, 9 skipped** (391 s) |
| New tests | 7. All 7 are mutation-proven and none is decorative |
| Call path from `tbot.app:main` | traced (section 3) |
| Boot replay on a one-time copy of the live ledger | **ok** |
| Real-process check with no patching | ok (section 5) |
| Blocking issues open | **0** |
| **safe_to_merge** | **true** |

## 1. Lint and suite

- **Ruff.** `.venv/bin/python -m ruff check src tests scripts` printed "All checks passed!" and returned rc 0.
- **Suite.** I ran `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --junitxml=...` and counted from the XML, not the summary line.
  - Testsuite attributes: tests=4284, failures=0, errors=0, skipped=9.
  - There are 4284 `<testcase>` elements and none contains a failure or error.
  - All 7 new tests passed.
  - These numbers match the commit message.

## 2. Mutation proof: each defect reinstated, the named test run, then restored

Method:
- A script applied one textual mutation at a time to `src/tbot/ops/instance_lock.py`.
- It ran `tests/test_instance_lock_exit_status.py`, read failures from the junitxml, and wrote the original file back.
- After every mutation it asserted that the file was byte-identical to the original.

| mutation | tests that failed (of 7) |
|---|---|
| M1: the loser always exits `LOSER_EXIT_CODE` (**the original defect 29**) | `test_the_service_lost_to_a_hand_run_bot_exited_zero_and_launchd_never_restarted_it`, `test_the_service_lost_through_a_wrapper_script_and_still_exited_zero`, `test_the_service_exited_zero_when_launchd_did_not_name_it` |
| M2: the ppid==1 check removed | `test_the_service_exited_zero_when_launchd_did_not_name_it` |
| M3: the `XPC_SERVICE_NAME` check removed | `test_the_service_lost_through_a_wrapper_script_and_still_exited_zero` |
| M4: every loser exits 75 (over-correction) | `test_a_hand_run_double_start_still_exits_zero_for_the_operator` |
| M5: `SERVICE_LABEL` drifts to `ai.wybe.tbot2` | `test_the_service_label_the_lock_recognises_drifted_from_the_installer`, plus the wrapper-script test |
| M6: `_write` unguarded, with `self._fd = fd` set before it (**the original defect 28**) | `test_a_full_disk_after_the_flock_escaped_as_a_traceback_not_exit_75`, `test_a_failed_holder_write_kept_the_flock_it_could_not_describe` |
| M7: guarded, but no unlock and no close on failure | `test_a_failed_holder_write_kept_the_flock_it_could_not_describe` |
| M8: chown advice given for ENOSPC (`_STORAGE` branch disabled) | `test_a_full_disk_after_the_flock_escaped_as_a_traceback_not_exit_75` |
| M9: the service's "Exiting 75 ... retries" text dropped | `test_the_service_lost_to_a_hand_run_bot_exited_zero_and_launchd_never_restarted_it` |
| M7b: unlock kept but `os.close` dropped (descriptor leak) | **none**. See non-blocking note N1 |

I also swapped in the whole pre-fix `instance_lock.py` (`git show HEAD~1:...`) and ran the new file:
- 6 of the 7 tests failed.
- `test_a_hand_run_double_start_still_exits_zero_for_the_operator` passed. That is expected, because it guards the other direction (requirement zero), and M4 proves it.

Tally: **7 tests genuinely guard and 0 are decorative.**

The existing suite also catches the over-correction. With `_restartable_by_launchd()` forced to True, 8 of the 46 tests in `tests/test_instance_lock.py` fail. This matches the commit's "plus 8 existing" claim.

## 3. Call path from the entry point

- `pyproject.toml` defines `[project.scripts] tbot = "tbot.app:main"`.
- The live plist runs `.venv/bin/tbot --serve --port 8787`, with `KeepAlive={SuccessfulExit=false}` and `ThrottleInterval=30`.
- `tbot.app:main` (app.py:4779) takes the trading path (`--serve`, `--once`, or the default loop). At app.py:4916 it calls `acquire_for_process(load_config()["data_dir"], wait_s=LOCK_WAIT_S | 0.0)`. That happens **before** `build()` (app.py:4924).
- `acquire_for_process` constructs `InstanceLock(data_dir)` and calls `.acquire(wait_s)`. Both fixed sites sit on this path:
  - The guarded `_write` (instance_lock.py:534-544) is reached on every successful flock.
  - The `AlreadyRunning` branch calls `_restartable_by_launchd()`, which picks 75 or 0.
- **Callers of the new raise.** `acquire()` now raises `LockUnavailable` where it used to raise a raw `OSError`. Its callers are:
  - `acquire_for_process`, which catches `LockUnavailable` and returns 75.
  - `InstanceLock.__enter__`, which has no caller in `src` or `scripts`. I checked with grep for `InstanceLock(` and `with InstanceLock`.
- `api.py` uses only `instance_lock.peek` and `UNDETERMINED`, and neither changed.
- `rebuild_portfolio`, `build()` and the replay path do not import or call the lock. The replay in section 4 confirms this by execution.
- `_restartable_by_launchd()` reads only `os.getppid()` and `os.environ.get(...)`, and neither can raise.
- **The live job, read-only.** `launchctl list` shows pid 19160 for `ai.wybe.tbot`. `ps` gives it ppid 1, and `ps eww` gives `XPC_SERVICE_NAME=ai.wybe.tbot`. This independently confirms both signals the fix relies on. (The pid differs from the author's 12250 because the job has restarted since.)

## 4. Boot replay on a copy of the live ledger

1. **Copy.** I copied `~/.trading-bot/tbot.sqlite3` once, opened as `file:...?mode=ro`, via `sqlite3.backup` into `<worktree>/.verify/ledger/tbot.sqlite3` (122,703,872 bytes).
2. **Isolation.**
   - Non-unix sockets, `getaddrinfo` and `create_connection` were blocked in-process.
   - `TBOT_*` and venue environment variables were stripped.
   - `app.load_dotenv` was replaced with a no-op.
   - `_WEBULL_ARMED_AT_START` was False.
   - The script asserted that `tbot` was imported from the worktree `src`.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** It returned a Portfolio with cash 957.7500341999998.
4. **`acquire_for_process(copy_dir, wait_s=0)`: ok.** This is the fixed code, run on a copy of the real data directory. It returned exit_code 0 with the lock held and released cleanly.
5. **`build({"TBOT_DATA_DIR": copy_dir})`: ok.** It returned an `Application`.
   - It logged "replayed 46 fills from the ledger: cash $957.75, 0 open".
   - It logged the known refusal of 3 cross-venue simulator fills.
   - It logged "DESK HALTED AT BOOT", which is the designed guard for an unarmed Webull ledger.
   - `close()` was called.
6. **Cross-check.** A read-only `curl 127.0.0.1:8787/api/account` returned cash 957.7500341999998 and realised_pnl -40.00. This matches the replay.
7. **Cleanup.** The script removed the copy in a `finally` block and printed `copy removed: True`.

## 5. Real processes, no patching

Setup: a holder process took the lock on a scratch directory, and loser processes then ran `acquire_for_process`.
- **Loser from my shell:** ppid was the shell and `XPC_SERVICE_NAME=0` in this sandbox. It lost and exited **0**, so a hand-run double start is unchanged.
- **Loser orphaned to launchd:** started via `sh -c '... &'`, it slept until its parent had exited. It saw ppid=1, lost, and exited **75**.
- **After the holder released:** a fresh start took the lock and exited 0.

The environment in this sandbox cannot be overridden. Exported `XPC_SERVICE_NAME` values reach Python as `0`. So I could exercise the XPC-label sign only through the tests' monkeypatch and the M3 mutation, not with a real process.

## 6. Upstream and downstream

- **Writer.** `InstanceLock.acquire` runs once per process start from `main`, before `build()`. For the service, that is each launchd start or restart (throttled to 30 s) and the 06:00 `ai.wybe.tbot.morning-restart` job, which runs `launchctl kickstart -k gui/501/ai.wybe.tbot`.
- **Reader.** launchd's `KeepAlive/SuccessfulExit=false` reads the exit code. The stderr block goes to `logs/tbot.err.log` (StandardErrorPath). `/api/resilience` shows `peek()`, which is unchanged.
- **Across a restart.**
  - After a failed record write, the lock is released and closed, and `peek` reports FREE, as asserted by the test.
  - A service loser now exits 75, so launchd retries it and it acquires the lock once the holder exits. I showed this with real processes.
- **Venue.** None. This runs before any adapter exists.

## 7. Non-blocking notes

- **N1.** No test pins the `os.close(fd)` in the failure path. Dropping the close but keeping `LOCK_UN` passes all 7 new tests. The cost would be one leaked descriptor in a process that is about to exit 75. There is no lock or availability consequence.
- **N2.** Eight existing tests in `tests/test_instance_lock.py`, plus the hand-run test, now depend on the test runner's own ppid and `XPC_SERVICE_NAME`. If the suite ever ran as a direct child of launchd (ppid 1) or inherited `XPC_SERVICE_NAME=ai.wybe.tbot`, those 8 tests would fail spuriously. That is what forcing the predicate True showed. Normal terminal and agent runs are unaffected, since this run's ppid was a shell. The tests could pin `_restartable_by_launchd` to False with an autouse fixture.
- **N3.** `self._fd = fd` now sits after `_write`. If anything between the flock and `_write` raised a non-`OSError`, such as `socket.gethostname()` or JSON serialisation, the descriptor would leak while holding the lock, and `release()` could not free it. Before the fix, `self._fd` was set first. In practice the process exits and the kernel frees the flock. The `_write` path itself, which is the reported defect, is handled.
- **N4.** A service loser whose holder is a long-lived non-service process now retries every ~60 s and writes the operator block to `tbot.err.log` each time. The author states this cost: about 1.4 MB a day in the worst case. It is visible and it stops by itself.
- **N5.** Not verified: a real ENOSPC, EDQUOT or EIO. The failure was injected at `_write`, as the author also states. The recovery path that runs after the injection is real code.

## 8. Hygiene

- Every probe, the ledger copy, the scratch lock directories, junit files, `__pycache__` and `.ruff_cache` created in the worktree were deleted.
- Before this notes file was written, `git status --porcelain --ignored` in the worktree was empty. This file is the only addition.
- HEAD is still detached at `5b4a85e`.
- No branch was moved, nothing was merged or pushed, and the live bot was not touched beyond read-only `curl`, `launchctl list` and `ps`.
- No order was placed, previewed, amended or cancelled.

## Verdict

**safe_to_merge: true.**
- Lint is clean.
- The full suite is green at 4284 / 0 / 0 / 9 skipped.
- All 7 new tests are mutation-proven, including both original defects (M1 and M6) and the over-correction (M4).
- The call path from `tbot.app:main` is traced.
- The new raise cannot reach any boot or replay path.
- The live-ledger replay through `rebuild_portfolio` and `build()` is ok and matches the live book to the cent.
