# Independent verification: REST3-18 (survivors[96], SIDE-2026-09-23-desk-report)

Verifier: independent session, did not author the fix. Commit verified:
`5d1c81f8b0ae369c8d84461af703579aea20865b` ("Fix REST3-18: signal desk report
printed the raw confidence beside a threshold comparison computed from the
chart-capped value"), checked out detached in a dedicated worktree.

Everything below is measured by running the code, not by reading the
author's commit message.

## 1. ruff and full suite

`ruff check src tests scripts`: **clean, no findings.**

Full suite, `--junitxml`, counted from the XML attributes (never from a
printed summary line):

- First attempt: run with the pytest process **backgrounded via shell `&`**
  produced 2 failures, both in `tests/test_instance_lock.py`
  (`test_the_log_never_learned_a_second_bot_had_tried_to_start` and
  `test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`).
  Root-caused before trusting it: backgrounding with `&` and letting the
  invoking shell process exit reparents the pytest process to pid 1, and
  `tbot.ops.instance_lock._restartable_by_launchd()` treats
  `os.getppid() == 1` as "this is the launchd service" — a false positive
  from *how the suite was invoked*, not a defect in the code under test.
  Confirmed by inspecting `_restartable_by_launchd()`
  (`src/tbot/ops/instance_lock.py:757-770`) and by reproducing the same
  failure running only those two tests in isolation, still backgrounded.
- Re-run properly in the foreground (single blocking `Bash` call, no `&`,
  waited out to completion): **5950 tests, 0 failures, 0 errors, 10
  skipped.** This matches the author's claimed numbers exactly. This is the
  number to trust; the backgrounded run was a self-inflicted false
  failure and is not evidence about the fix.

Takeaway for future verifiers on this machine: never background the suite
invocation with `&`/detach it from the parent shell — it flips the
instance-lock "am I the launchd service" heuristic and produces two
unrelated failures that have nothing to do with the diff being checked.

## 2. Mutation-proving the added tests

`tests/test_the_desk_report_marked_a_number_above_the_bar_as_below_it.py`
adds two tests. Reinstated the exact defect (reverted the report f-string
from `actable` back to `reading.confidence`, keeping `cleared` computed from
`_actable()` as it already was), ran the file, restored the fix, reran green
(diff against `HEAD` is empty after restore — confirmed with
`git diff HEAD -- src/tbot/compute/signal_desk.py`).

- `test_the_desk_report_marked_a_number_above_the_bar_as_below_it`: **fails
  under the reinstated defect**, with exactly the failure mode the commit
  describes: `AssertionError: printed 0.78 beside '(<0.4)' -- a number above
  the bar, marked as below it: 'momentum: up 0.78 (<0.40)'`. This is a real,
  mutation-proven regression test, not decoration.
- `test_the_report_fix_does_not_change_which_signals_clear`: **passes under
  the reinstated defect too** (it does not catch this specific mistake — it
  asserts the unrelated invariant that `readings_out`'s `cleared`/`confidence`
  columns are untouched by the report-line fix, which the reverted line does
  not affect). It is a legitimate requirement-zero guard, but it is not the
  regression test for survivors[96]; only the first test is.

Count: 1 of 2 added tests genuinely guards the named mistake and is
mutation-proven; the second is a real (non-decorative) invariant test but for
a different property, and does not itself detect this defect.

## 3. Call-path trace, `main` to the fixed code

- `tbot.app.main` → `build()` (`app.py:4312`) constructs `Engine(... propose=
  _make_proposer(config, dashboard, drive_log, desk_fires=desk_fires), ...)`
  (`app.py:5539-5540`).
- `Application.run_once` (`app.py:1072`) calls `self.engine.tick(at)`
  (`app.py:1176`), which drives the `propose` closure defined inside
  `_make_proposer` (closure body starts `app.py:3638`).
- That closure calls `propose_signal_desk(...)` at `app.py:3845`, wrapped in
  its own `try/except Exception` (`app.py:3844-3868`) in addition to the
  `try/except` already inside `propose_signal_desk` itself — "a cycle never
  raises" holds on both sides of this call.
- The returned `signal_desk_note` (the string the fix changes) is appended to
  `result.errors` at `app.py:3874`.
- `Application.run_once` logs every entry of `result.errors` via
  `log.warning("cycle error: %s", err)` at `app.py:1178-1179` — this is the
  operator-visible live-log line the bug corrupted 11x on 2026-09-23, and
  it is unconditionally reached on every cycle that has a non-empty
  `result.errors`.

Confirmed the fixed line itself: `src/tbot/compute/signal_desk.py:234-235`
now prints `actable` (the number `_actable()` — `signal_desk.py:287` —
actually compared to `act_threshold`), not `reading.confidence`. `cleared`
(`signal_desk.py:224`) and the `readings_out` tuple
(`signal_desk.py:246-248`, still `float(reading.confidence)`) are
byte-for-byte unchanged, confirmed by test 2 above holding under the
reinstated defect (i.e., that invariant was never at risk from this change).

## 4. Near-miss check (raise reaching boot/replay)

`git diff HEAD~1 HEAD -- src tests scripts | grep -E '^\+' | grep -iE
'raise|rebuild_portfolio'` — **no match.** The diff touches only the report
f-string in `propose_signal_desk` (a display-only change, already downstream
of every gate) and adds a new, self-contained test file. It does not add a
`raise` anywhere, and `rebuild_portfolio` (`src/tbot/storage/trades.py:696`)
is untouched by this diff. Not a boot/replay-path change.

## 5. Ledger replay

Live bot confirmed running (`curl http://127.0.0.1:8787/api/status` →
`"live":true`). Copied `~/.trading-bot/tbot.sqlite3` **once**, via plain file
copy (`cp`, no live sqlite connection opened) into a scratch directory under
the worktree's scratchpad, then ran, against that copy only, with
`TBOT_DATA_DIR` pointed at the copy:

1. `tbot.storage.trades.rebuild_portfolio(conn, starting_cash=1000.0)` on a
   connection opened via `tbot.storage.db.connect` (the same helper the app
   uses) against the copy — **completed without raising**: `cash=934.51,
   0 open positions`, matching the app's own log line `replayed 50 fills
   from the ledger: cash $934.51, 0 open`. The three pre-existing 2026-09-22
   cross-venue phantom fills were skipped (not raised), exactly as
   `rebuild_portfolio`'s own docstring describes.
2. `tbot.app.build(read_only=True)` against the same copy — **completed
   without raising**. It logged the expected `DESK HALTED AT BOOT` safety
   halt (no venue adapter armed in this replay, and the ledger records fills
   at Webull, so the simulator refuses to trade the book rather than
   inventing fills against it) — a deliberate, documented halt, not a crash.

Both steps: **ok**. Deleted the copied ledger and the scratch data directory
immediately after (`rm -rf` on the scratch subdirectory only, nothing in
`~/.trading-bot` touched).

## 6. Safety

- Live bot (`ai.wybe.tbot`, port 8787) was never restarted, stopped, sent a
  signal, or had any order placed/cancelled/amended/previewed at Webull.
- The live ledger was read only via one `cp` (a plain file copy, not an
  opened sqlite connection); the copy lived under the worktree's scratchpad
  and was deleted before finishing.
- No stopped process was resumed; nothing paused by `bot_guard` was
  encountered in this run.
- No file this session did not create was deleted; `.env` and every plist
  were untouched.
- `git status --porcelain --ignored` in the worktree shows no untracked or
  modified files outside the ignored cache directories the venv/pytest
  create — the mutation edit to `signal_desk.py` was reverted with
  `git checkout --` and confirmed byte-identical to `HEAD` afterward.

## Verdict

`safe_to_merge = true`.

- ruff: clean.
- Full suite (properly run in the foreground): 5950 tests, 0 failures, 0
  errors, 10 skipped — matches the author's claim, and the one discrepancy
  found (2 failures) was traced to this verifier's own invocation method
  (backgrounding via `&`, causing pid-1 reparenting), not to the diff.
- 1 of 2 added tests is a mutation-proven regression test for the named
  mistake; the other is a real but different invariant test, not decoration,
  just not the guard for this specific bug.
- Call path traced end to end from `main` to the corrupted log line and
  back; the fix sits exactly where the commit claims.
- No `raise` added anywhere in the diff; `rebuild_portfolio` untouched —
  this is not a boot/replay-path change, unlike the incident CLAUDE.md warns
  about.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger: both completed without raising.
