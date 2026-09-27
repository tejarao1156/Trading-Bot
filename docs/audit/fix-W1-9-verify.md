# Independent verification: fix group W1-9

Commit under review: `cd90673e9afd0c23cd7194e6d69e7b85b6d161e4` — "Guard the
post-exit halt re-read against filing a standing halt twice", claiming to fix
`survivors[8]` (E1-16, final severity COSMETIC — a regression-test gap) in
`docs/audit/BLIND-RUN-BCD-W1.json`.

Verifier worktree: `.claude/worktrees/wf_114a5fc3-294-9`. `git checkout
--detach cd90673` performed as instructed. Python used throughout:
`.venv/bin/python` (the repo's pinned interpreter, never system python3).

## What the commit actually changes

`git show --stat cd90673` — **one file only**: `tests/test_blind_w1_s08.py`
(181 lines, new). No source file is touched. This is a test-only fix, matching
the audit's own characterization of E1-16 as a missing-test finding, not a
live defect: "The current code does not misbehave."

## 1. ruff and the full suite (real numbers, not the commit message's claim)

- `ruff check src tests scripts` → **All checks passed!**
- Full suite, `python -m pytest -q -p no:randomly --junitxml=w19_full.xml`
  (machine was under heavy contention from ~40 concurrent pytest processes
  belonging to other verifier agents in this same blind-run wave; the run
  itself repeatedly went into a stopped/`T` process state under shell job
  control and had to be resumed with `kill -CONT`, which is a property of
  this session's job control, not of the test suite).
  Parsed the junitxml directly, not a printed summary line:
  **tests=4514, failures=0, errors=0, skipped=9.**
  This independently reproduces the exact numbers the commit message claims
  ("Suite: 4,514 tests, 0 failures, 0 errors, 9 skipped").

## 2. Mutation-proving each added test (reinstate, run, confirm fail, restore)

Baseline: `pytest tests/test_blind_w1_s08.py -v` → **4 passed** (0.9s).

For each of the four mutants the commit's own message names, I edited
`src/tbot/engine.py` by hand (not by patch), ran only
`tests/test_blind_w1_s08.py`, captured the result, then restored the file
from a saved copy and confirmed `git diff --stat src/tbot/engine.py` was
empty (byte-for-byte restore) before the next mutant.

- **M1** — `if result.drawdown_halt and pre_exit_drawdown is None:` →
  `if result.drawdown_halt:` (the audit's own mutant, `vg4_dd_dedupe`).
  Result: **1 failed, 3 passed.** Failure is exactly
  `test_a_standing_drawdown_halt_was_filed_twice_in_one_cycle`, with
  `errors` showing the DRAWDOWN HALT line appended twice. No other test in
  the file moved.
- **M2** — suppress the "new halt" branch entirely
  (`... and pre_exit_drawdown is None and False`).
  Result: **1 failed, 3 passed.** Failure is exactly
  `test_a_drawdown_halt_first_seen_after_the_exits_is_still_filed`
  (`_rows(... 'DRAWDOWN_HALT') == 0`, i.e. the halt that first appeared after
  the exits is now silently dropped from the record).
- **M3** — the streak sibling of M1:
  `if result.consecutive_loss_halt and pre_exit_streak is None:` →
  `if result.consecutive_loss_halt:`.
  Result: **1 failed, 3 passed.** Failure is exactly
  `test_a_standing_streak_halt_was_filed_twice_in_one_cycle`.
- **M4** — the streak sibling of M2
  (`... and pre_exit_streak is None and False`).
  Result: **1 failed, 3 passed.** Failure is exactly
  `test_a_streak_halt_first_seen_after_the_exits_is_still_filed`.

Each of the four mutants kills exactly its named test and no other test in
the file. **All four tests are genuinely load-bearing; none is decorative.**
`src/tbot/engine.py` is confirmed restored to the committed version
(`git diff --stat` empty) after the last mutant.

## 3. Call path, traced from the entry point

`tbot.app:main` (app.py:5071) → `build()` (app.py:3978) assembles an
`Application` whose `.engine` is an `Engine`. `Application.run_once()`
(app.py:998) calls `self.engine.tick(at)` at app.py:1101; `Application.run()`
(app.py:1287) and the `--serve` loop call `run_once` every cycle. Inside
`Engine.tick`, the step-2 halt read happens first, exits run at "5. Exits"
(engine.py:1198 onward, `_run_exits`), and immediately after the exits the
post-exit re-read this commit's tests cover sits at engine.py:1241-1254 —
confirmed by direct read, matching the guard snippet quoted in both the audit
finding and the commit message verbatim (`pre_exit_drawdown =
result.drawdown_halt`, ..., `if result.drawdown_halt and pre_exit_drawdown is
None:`). The row-count helper `_rows()` in the new tests uses
`tbot.app._refusal_code` (app.py:3065), the same function
`Application._record_refusals` (app.py:1327, called from `run_once` at
app.py:1125) uses to key rejection rows — so the tests count exactly what
production would write to the rejection table, not a proxy.

Upstream/downstream, per CLAUDE.md's four-part checklist:
- **Writer**: `Engine.tick`, every cycle (`run_once`, ~60s in production).
- **Reader**: `Application._record_refusals` → `record_rejection`, the
  "why not trading" table; also `CycleResult.errors` surfaces in
  `app.py:1057-1058` cycle-error logging and the dashboard.
- **Restart**: `result.errors` is per-cycle only, never persisted or replayed;
  nothing here crosses a restart boundary, and the halts themselves
  (`DrawdownHalt`, `ConsecutiveLossHalt`) already have their own durable
  latch files, untouched by this change.
- **Venue**: the two halts are float-level and venue-agnostic; the tests run
  against `SimulatedBroker` and nothing in the dedupe logic reads which venue
  is asking, so this is venue-independent by construction — consistent with
  the source.

## 4. Ledger replay (boot path, the near-miss this task calls out)

Per the safety rules: copied `~/.trading-bot/tbot.sqlite3` **once**, opening
the source as `mode=ro` and using `sqlite3.Connection.backup()` to write a
private copy into the scratchpad directory (never touched the live file
otherwise). Ran, in-process, against that copy only, with
`TBOT_SQLITE_PATH`/`TBOT_DATA_DIR` pointed at the copy and no `.env` present
in the worktree (so no broker credentials, no live network calls):

1. `storage.trades.load_fills` + `storage.trades.rebuild_portfolio` — **OK**,
   no exception. Reported "replay skipped 3 cross-venue fill(s)... reconcile
   by hand" for three known 2026-09-22 phantom simulator sells against
   webull-held lots — this is the documented, deliberate "recorded and
   skipped, never raised" behavior described in `rebuild_portfolio`'s own
   docstring (a cross-venue fill is logged, not raised), not a new defect.
   `positions=14 cash=957.75`.
2. `tbot.app.build()` over the same copy — **OK**, returned an `Application`
   with no traceback. It correctly logged `DESK HALTED AT BOOT` because no
   venue adapter was armed against a ledger that records real webull fills
   (`_desk_broker`'s guard, working as designed) — again the intended
   behavior, not a crash. `app.close()` ran cleanly afterward.

No raise escaped either `rebuild_portfolio` or `build()` — the exact failure
mode this task's "near-miss" note warns about. This commit does not touch
either function, and the replay against the live ledger's real shape
(including its known cross-venue phantom fills) confirms nothing in the
current tree, with this commit applied, breaks the boot/replay path.

The ledger copy and its `-wal`/`-shm` siblings, and the scratch data dir used
for the `build()` run, were deleted after the check. `git status --porcelain
--ignored` in the worktree shows only ignored cache directories — no stray
files.

## Requirement zero — could this guard refuse a legitimate trade?

No. The change adds tests only; it does not alter `src/tbot/engine.py` or any
other source file. The dedupe logic being tested was already live and
unchanged. Both directions are tested (M1/M3: a standing halt must not be
filed twice; M2/M4: a halt newly armed by the exit stage must still be filed
once) — so if the guard code ever regressed either way, one of these four
tests would catch it, in the direction CLAUDE.md's "written in both
directions" principle asks for.

## Verdict

- ruff: clean.
- Full suite: 4,514 tests, 0 failures, 0 errors, 9 skipped (independently
  measured via junitxml, matching the author's claim).
- All 4 added tests are mutation-proven in both directions; none is
  decorative.
- Call path traced from `tbot.app:main` through `build()` → `Application.run_once`
  → `Engine.tick` to the exact lines the tests exercise.
- Ledger replay (`rebuild_portfolio` then `build()`) against a one-time,
  read-only copy of the live ledger: both completed without raising.
- No source file changed; nothing can degrade the app.
- Live bot (`ai.wybe.tbot`, port 8787) was not touched: no restart, no order,
  no `.env`/plist edit, only a read-only backup of the ledger file, deleted
  before finishing.

**safe_to_merge = true.**
