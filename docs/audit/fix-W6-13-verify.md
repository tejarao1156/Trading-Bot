# Independent verification: fix group W6-13

Commit under review: `f9fb0c7` ("Repair script: print the cross-venue lessons
it leaves alone, and refuse --apply while a bot holds the directory"),
checked out detached in my own worktree. Claims to fix survivors[70, 75] from
`docs/audit/BLIND-RUN-BCD-W6.json`.

Scope of the change: `scripts/repair_lessons_from_the_ledger.py` (+94/-6) and
a new test file
`tests/test_the_repair_script_applied_while_the_bot_held_the_lessons.py`
(+187). Nothing under `src/` is touched.

## 1. ruff and full suite

- `ruff check src tests scripts` -> **All checks passed!**
- Full suite via `--junitxml`, parsed from the XML attributes (not a summary
  line): **tests=4548, failures=0, errors=0, skipped=9**. Matches the
  author's claimed numbers exactly.

## 2. Mutation-testing every test the commit added

Six tests in the new file, all driven through `main()` (not through
`LearningLoop.repair_from_ledger` directly). For each defect claimed fixed, I
reinstated it in the working tree, reran the file, confirmed the right
test(s) failed, then restored the file to the committed version
(`git checkout -- scripts/repair_lessons_from_the_ledger.py`, verified
byte-identical afterwards).

Baseline: all 6 pass on the unmodified commit.

- **Mutation A -- delete the `cross_venue` print block.**
  Failed: `test_the_repair_script_never_printed_the_cross_venue_lessons_it_left_alone`
  and `test_the_repair_script_accounts_for_every_lesson_it_read`. Both guard
  genuinely.

- **Mutation B -- `if False and args.apply:` (skip taking the lock on
  `--apply`).**
  Failed: `test_the_repair_script_applied_while_the_bot_held_the_lessons_in_memory`
  (assertion: `lessons.json` was rewritten while a `_RunningBot` held the
  directory's real kernel `flock`). Guards genuinely.

- **Mutation C -- `finally: pass` (never release the lock after `--apply`).**
  Failed: `test_the_repair_script_gives_the_lock_back_after_applying` (a
  second `flock` attempt raised `BlockingIOError` because the script's lock
  was still held). Guards genuinely.

- **Mutation D -- `if True:` instead of `if args.apply:` (lock the dry run
  too).**
  Failed: `test_the_repair_script_dry_run_is_not_refused_while_the_bot_runs`
  (dry run got REFUSED while a bot held the directory, violating requirement
  zero: looking must never be refused). Guards genuinely.

- **Mutation E -- `_take_locks` always returns `None` (refuses `--apply` even
  with no bot running).**
  Failed: `test_the_repair_script_applies_when_no_bot_holds_the_directory`,
  plus (as expected, same code path) the "in memory" and "gives the lock
  back" tests. This is the requirement-zero-in-the-other-direction guard: a
  legitimate `--apply` with nothing running must not be refused. Guards
  genuinely.

All 6 tests are mutation-proven. None are decorative.

Every mutation was applied to the actual file, run, and reverted; the file
was left byte-identical to the commit (confirmed via `git status
--porcelain` showing no diff) before moving on.

## 3. Call path from `tbot.app:main` to the fixed code

- `grep -rn "repair_lessons_from_the_ledger\|repair_from_ledger" src/` finds
  only: `LearningLoop.repair_from_ledger`'s own definition
  (`src/tbot/learning/loop.py:714`) and one comment referencing the script by
  name (`loop.py:858`, prose only, not a call).
- `grep -rn "\.repair_from_ledger(" src/ scripts/` finds exactly one call
  site: `scripts/repair_lessons_from_the_ledger.py:155`, inside the script
  itself.
- Repo-wide search for the script's filename
  (`grep -rln "repair_lessons_from_the_ledger" . --include=*.py --include=*.plist
  --include=*.sh --include=*.md --include=*.yml --include=*.yaml
  --include=*.toml`) turns up only: the two test files that exercise it, one
  doc (`docs/VALIDATION-end-to-end.md`), the script itself, and the one
  comment in `loop.py`. No plist, no cron, no launchd config, nothing in
  `ops/service.py` invokes it.
- `tbot.app:main` -> `build()` -> ... never imports or calls into
  `scripts/repair_lessons_from_the_ledger.py`, and never calls
  `LearningLoop.repair_from_ledger` (the only caller of that method anywhere
  in the tree is the script). The script is operator-run, offline, by hand.

Conclusion: no boot, replay, restart, or cycle path reaches this commit's
code. This matches the commit message's own claim, and I traced it
independently rather than trusting the prose.

The `tbot.ops.instance_lock` module the script now imports
(`InstanceLock`, `AlreadyRunning`, `LockUnavailable`, `LockUnsupported`) is
pre-existing (not introduced by this commit) and already used by the live
boot path (`src/tbot/app.py` around `acquire_for_process`); the script only
reuses its public API (`InstanceLock(dir).acquire()` / `.release()`), it does
not modify that module. I confirmed the class/exception names and the
`acquire()`/`release()` signatures the script calls actually exist in
`src/tbot/ops/instance_lock.py`.

## 4. Ledger replay

- Live bot health checked read-only: `curl http://127.0.0.1:8787/api/health`
  responded normally; the live launchd service was never touched.
- Copied `~/.trading-bot/tbot.sqlite3` **once**, opened as `mode=ro`, via
  `sqlite3.Connection.backup()` into a scratch file under my scratchpad
  directory (not under the repo).
- Step 1: `rebuild_portfolio(conn, 20000.0)` directly against the copy --
  **ok**: `cash=19934.51`, 15 positions, no exception. It correctly refused 3
  cross-venue fills and logged them rather than inventing a resolution
  (matches "missing/ambiguous data must never become invented data").
- Step 2: `build(env)` (the real `tbot.app.build`, i.e. what `main()` calls)
  against a scratch `TBOT_DATA_DIR` containing the copy, `TBOT_DRY_RUN=true`,
  and Webull deliberately **not armed** (`TBOT_ALLOW_WEBULL` and all
  `WEBULL_*` vars removed from the environment before the call, so no
  request to a real venue was possible) -- **ok**: `build()` returned a live
  `Application` with no exception. It logged `DESK HALTED AT BOOT` and used a
  `StrandedBookBroker`, which is the *correct* degraded-mode behaviour for a
  ledger that records real Webull fills replayed with no venue adapter
  armed -- not a crash, and not this commit's code (this commit touches only
  `scripts/`, nothing in `src/`, so it cannot have introduced or fixed this
  behaviour either way; it is reported here only as evidence the replay ran
  end to end without a traceback).
- Deleted the scratch ledger copy and scratch data directory immediately
  after. Verified via `ls` that neither remains in the scratchpad.

Result: **rebuild_portfolio ok, build() ok.** No raise anywhere in the boot/
replay path, consistent with this commit changing nothing under `src/`.

## 5. Requirement zero, both directions

- A legitimate dry run is never refused, even while a bot holds the
  directory (Mutation D's failing test proves the guard exists; the
  unmutated baseline proves it isn't refused in practice).
- A legitimate `--apply` with no bot running still writes the repair
  (`test_the_repair_script_applies_when_no_bot_holds_the_directory` passes at
  baseline, and Mutation E shows it would fail if the lock ever refused an
  uncontended `--apply`).
- No new `raise` was added to any code path that boot or replay reaches
  (confirmed by the call-path trace in section 3, and the replay in section
  4 completing without a traceback).

## 6. Worktree hygiene

- `git status --porcelain --ignored` (ignoring the standard
  `__pycache__`/`.pytest_cache`/`.ruff_cache` dirs) shows a clean tree at
  `f9fb0c7`, matching the commit under review exactly -- every mutation
  during step 2 was reverted and confirmed clean before moving to the next.
- No `.env` or plist touched. Live bot was only read via one `curl` to
  `/api/health`; no order was previewed, placed, cancelled or amended.
- The one-time ledger copy was deleted along with its scratch directory
  before finishing.

## Verdict

**safe_to_merge = true.**

- ruff clean.
- Full suite: 4548 tests, 0 failures, 0 errors, 9 skipped (matches the
  author's claim).
- All 6 new tests are mutation-proven (none decorative); both requirement-
  zero directions are independently covered and verified failing under the
  right mutation.
- Traced independently: nothing in `src/`, no boot/replay/cycle path, and no
  plist/cron/launchd config reaches this script or `repair_from_ledger`
  outside of it. This is genuinely an offline, operator-typed tool.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger completed with no exception.
- No src/ changes at all in this commit, which is the strongest possible
  answer to "did this endanger boot or replay": it structurally cannot have,
  and the replay confirms nothing else in the tree currently breaks either.
