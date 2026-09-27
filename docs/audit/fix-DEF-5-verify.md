# DEF-5 independent verification (survivors[25], test-integrity#14)

Verifier run against commit `f9bba468630359e00c738e2d8914614a57c7794c`
("Fix DEF-5 (survivors[25], test-integrity#14): guard the exit order's cancel
call"), checked out detached in a dedicated worktree
(`.claude/worktrees/wf_b4028e82-4fa-23`). I did not read the author's report
before running the code; everything below is from direct execution.

## What the commit actually touches

```
git diff HEAD~1 HEAD --stat
 tests/test_deferred_wave_g25.py | 109 ++++++++++++++++++++++++++++++++++++++++
 1 file changed, 109 insertions(+)

git diff HEAD~1 HEAD -- src/tbot/engine.py   # empty
```

Confirmed: this is a test-only, coverage-closing change. No source file is
touched. The claim that `Engine._run_exits` already calls
`self._cancel_remainder(order)` (engine.py:2497) and the fix only adds a
caller-side test for that call site is correct on inspection.

## 1. ruff and full suite

- `ruff check src tests scripts` -> **All checks passed!**
- Full suite, `--junitxml`, counted from the XML (not a summary line):
  - `tests=6024 failures=0 errors=0 skipped=10`, run time 263.9s.
  - This matches the commit message's claimed numbers exactly (6024/0/0/10).
- One earlier attempt at running the full suite (piped through `tail`) reported
  a shell exit code of 144 with no stdout, but the `--junitxml` file it wrote
  is intact and complete (verified by parsing it with `xml.etree`), timestamped
  consistent with a normal finish. Treated as a pipeline/tail artifact, not a
  test failure -- the XML is authoritative and was parsed directly, not read
  as a tail of text output.

## 2. Mutation-proving the new test

`tests/test_deferred_wave_g25.py` adds exactly one test:
`test_a_resting_exit_order_is_actually_cancelled_not_just_assumed_to_be`.

- Baseline: ran `tests/test_deferred_wave_g25.py` + `tests/test_exits_and_marks.py`
  together -- all green.
- Reinstated the defect by hand: commented out
  `order = self._cancel_remainder(order)` at `src/tbot/engine.py:2497`
  (the exact line the commit message names).
- Reran `tests/test_deferred_wave_g25.py` alone: **FAILED**, with
  `AssertionError: ... got cancel calls: []` / `assert [] == ['rest-1']` --
  the exact failure the commit message describes.
- Restored the line exactly (`git diff --stat` on `src/tbot/engine.py` empty
  again after restore).
- Reran the test: green again.

Result: **1 of 1 new test genuinely guards the named defect; 0 decorative.**
It is mutation-proven in both directions (fails with the defect present,
passes with it absent).

## 3. Call path trace, `tbot.app:main` to the fixed code

- `main` (`app.py:5621`) -> for the live service, `--serve` -> `_serve`
  (`app.py:6001`), or `--once`/loop paths -> `Application.run_once`
  (`app.py:1072`).
- `run_once` -> `self.engine.tick(at)` (`app.py:1176`) -> `Engine.tick`
  (`engine.py:883`).
- `Engine.tick`, stage 5 ("Exits, before anything else and before the
  may_open gate"), guarded by `if acting.may_close:` -> calls
  `self._run_exits(now, marks, snapshot, started)` (`engine.py:1226`).
- `Engine._run_exits` (`engine.py:2202`) submits the exit and immediately
  calls `order = self._cancel_remainder(order)` (`engine.py:2497`) -- the
  exact call site the finding and the new test target.

This is the real path the running launchd service (`ai.wybe.tbot`, `--serve`)
takes every cycle whose exit stage finds a position to close. The new test's
own path (`Engine._run_exits` called directly with a fake broker) exercises
the same method, just below the `tick`/`run_once`/`main` wrapper -- consistent
with how the sibling tests in `tests/test_exits_and_marks.py` already test
this method.

## 4. Boot/replay caller trace (per the CLAUDE.md near-miss)

No `raise` was added by this commit (it adds only a test file), so there is no
new caller to trace into `rebuild_portfolio` or boot. I still replayed the
live ledger end to end as instructed, both because the task required it and
because it is unconditionally the check for this class of change.

- Copied `~/.trading-bot/tbot.sqlite3` **once**, read-only source (`cp`, which
  only opens the source for reading), into a scratch directory outside the
  repo (`.../scratchpad/ledger-replay/tbot.sqlite3`). Never opened the live
  path itself for writing at any point.
- Ran `tbot.storage.trades.rebuild_portfolio` directly against a connection to
  the copy: **OK** -- replayed cleanly, no exception, book: `cash=1934.51,
  positions=15` (arbitrary starting cash used for this isolated call; the
  bank balance number is not the point, a clean replay with no raise is).
- Ran `tbot.app.build(env=..., read_only=True)` with `TBOT_DATA_DIR` /
  `TBOT_SQLITE_PATH` pointed at the copy and no `TBOT_ALLOW_WEBULL` in the
  environment (so the only broker wired is `SimulatedBroker` -- no live venue
  call is possible from this replay): **OK, did not raise.** `build()`
  internally calls `rebuild_portfolio` on the copied ledger too (`app.py:5487`)
  and logged `replayed 50 fills from the ledger: cash $934.51, 0 open`,
  `engine.portfolio` afterwards read `cash=934.51, positions=15`, consistent
  with the log line.
  - The run then logged `DESK HALTED AT BOOT` because this ledger's fills are
    recorded at `webull` and the replay's only wired broker is a simulator --
    this is the system correctly refusing to let a simulator "adopt" a real
    venue's book (its own message: *"A simulator running against it would
    write fills that never happened into the record this system judges itself
    on"*). This is expected, designed behavior for a `SimulatedBroker` replay
    of a real ledger, not a crash and not related to DEF-5's diff (which never
    touches this path).
- Deleted the ledger copy and the scratch directory it lived in immediately
  after (verified gone; also removed `mirror_queue.db`, a side-effect file
  `build()` wrote into that same scratch dir, so nothing of mine was left
  behind).

**Boot/replay on ledger copy: `ok`.**

## Bottom line

- Diff is test-only, source untouched (`git diff` on `engine.py` is empty).
- ruff clean.
- Full suite: 6024 tests, 0 failures, 0 errors, 10 skipped -- matches the
  commit's claim.
- The one new test is mutation-proven: fails with the named defect reinstated,
  passes with the fix in place. 1/1 guards, 0 decorative.
- Call path traced from `main` through `_serve`/`run_once` to
  `Engine.tick` -> `_run_exits` -> `_cancel_remainder`, confirming this is the
  real cycle path the live service runs, not a dead call site.
- No raise was added, so no new boot-path hazard; the ledger replay
  (`rebuild_portfolio` then `build()`) against a one-time, read-only copy of
  the live ledger completed without raising either way, and the copy was
  deleted afterward.
- Worktree left clean: `git status --porcelain --ignored` shows only ignored
  cache directories, no stray edits.

**safe_to_merge: true**
