# Independent verification: fix group W3-21

Commit under review: `accb483` — "Volatility nobody measured was written up
as \"$0 of volatility\"". Checked out with `git checkout --detach accb483` in
an isolated worktree. Claims to fix `survivors[53]` in
`docs/audit/BLIND-RUN-BCD-W3.json` (`unit: learning-rest`, `index: 7`,
`defect_class: unknown-as-zero`, location
`src/tbot/learning/attribution.py:145-148 and :230-235`).

Everything below was run, not read from the author's own commit message.

## 0. What the diff actually is

`git show accb483 -- src/tbot/learning/attribution.py`: 22 lines changed in
one function (`_read`), plus a new test file
(`tests/test_volatility_nobody_measured_was_written_up_as_zero_dollars.py`,
110 lines, 8 tests). No other file touched. `git diff base_tsla..accb483
--stat` shows a huge unrelated diff (118 files) because `base_tsla` has
advanced ~98 commits past this fix's own base while other groups merged
tonight (`git log --oneline accb483..base_tsla | wc -l` = 98,
`base_tsla..accb483` = 1) — expected given the parallel-worktree process, not
a defect in this commit. I verified the commit in isolation, as instructed.

The change: `unvolled` (a one-line caveat, "Implied volatility was not
measured at both ends, so a volatility collapse cannot be ruled out.") is
computed once and appended to the three losing verdicts that can fire when
`v is None` (`cost:*`, `decay`, `direction`). The winning-on-a-wrong-move
branch (`net > 0 and d <= 0`) replaces `(v or 0)` with an explicit
`"volatility was not measured, so what offset it is unknown"` when `v is
None`, and keeps `f"offset by ${v:,.0f} of volatility"` when it is not.
`primary_cause` selection is untouched in every branch. No `raise` added
anywhere in the diff.

## 1. ruff and full suite — real numbers, not the commit message's

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, `--junitxml`, counted from the XML (not a summary line):

```
tests 4518  failures 2  errors 0  skipped 9
```

The 2 failures were both in `tests/test_instance_lock.py`
(`test_the_log_never_learned_a_second_bot_had_tried_to_start`,
`test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account`), a
file this diff does not touch and that has no relationship to
`attribution.py`. Reran that file alone: **46/46 pass, 100%.** Reran the two
specific tests alone a second time under the same heavy concurrent host load
(`ps aux | grep -c "pytest -q"` = 25 other pytest processes running
simultaneously on this machine from other verifier agents tonight): **both
pass.** This is host-contention noise (the instance-lock test is
PID/timing-sensitive and races against every other pytest process on the
box), not a regression from this commit. With that discounted: **4518
tests, 0 failures attributable to this diff, 0 errors, 9 skipped** — matches
the commit message's own claim, now independently reproduced rather than
trusted.

`git status --porcelain --ignored` before and after: clean except the
standard gitignored `__pycache__`/`.pytest_cache`/`.ruff_cache` directories.

## 2. Mutation-proving every added test

Backed up `attribution.py`, applied three mutations in turn against the
*unmodified checked-out commit* (not a rewrite of my own), ran only
`tests/test_volatility_nobody_measured_was_written_up_as_zero_dollars.py`
each time, then restored via `cp` from the backup and confirmed
`git diff` was empty afterward.

- **Mutation A — reinstate `(v or 0)`** in the winner branch (revert to the
  pre-fix `f"offset by ${(v or 0):,.0f} of volatility"`):
  **exactly 1 failure** —
  `test_unmeasured_volatility_is_not_written_up_as_zero_dollars_of_volatility`
  — the other 7 tests still pass. Genuine.
- **Mutation B — strip `{unvolled}`** from all three losing-verdict f-strings
  (the caveat computed but never appended): **exactly 3 failures** — the
  three "named when a wrong call / decay / right view still loses" tests —
  the other 5 still pass. Genuine, and matches the commit message's claim
  precisely.
- **Mutation C — force the caveat on unconditionally** (drop the `if v is
  None else ""` guard on `unvolled`): **exactly 1 failure** —
  `test_measured_volatility_adds_no_caveat_to_the_losing_verdicts` — the
  collapse-still-fires test does *not* fail here because that branch
  (`if (v or 0) < 0 and abs(v or 0) > abs(d)`) never included `unvolled` in
  either version; confirmed by reading it, not assumed.
- **Mutation D (my own, for the two "measured" tests mutation A/B/C don't
  touch)** — force the winner-branch `offset` string to always read
  "not measured" regardless of `v`: **exactly 2 failures** —
  `test_measured_volatility_is_still_credited_with_its_figure` and
  `test_a_measured_zero_volatility_move_is_still_reported_as_zero`.

7 of the 8 added tests were directly mutation-proven to fail when their
guarded behaviour is reverted, and pass only the tests they should. The 8th
(`test_a_measured_volatility_collapse_still_fires_and_carries_no_caveat`)
pins a branch this diff does not modify; I did not separately mutate that
branch (out of scope of this diff), but it passes and is not decorative by
inspection — it asserts on `primary_cause` and exact lesson substrings, not
a tautology.

**0 decorative tests found. 8/8 genuinely guard something; 7/8 directly
mutation-proven here.**

## 3. Call path, traced not assumed

`grep` confirms `attribute()` is imported only by
`src/tbot/learning/loop.py:53`, and called only at `loop.py:369`, inside
`LearningLoop.settle`. `settle` is called only at `app.py:1977`, inside
`Application._learn`. `_learn` is called only at `app.py:1141`, inside
`Application.run_once`, and that call site is wrapped:

```python
try:
    self._learn(at, result)
except Exception:
    log.exception("learning failed; trading unaffected")
```

`run_once` is the per-cycle entry point invoked from `Application.run`
(called from `main`). So: **writer** = `LearningLoop.settle` /
`attribute` / `_read`, on every live trading cycle after a position closes;
**reader** = `Reflection.lesson`, persisted to `~/.trading-bot/lessons.json`
(`loop.py:1344`) and logged (`loop.py:441/476`); **restart** = lessons are
restored verbatim (`loop.py:1468`), so this diff only changes the wording of
*new* lessons, not the three existing "$0 of volatility" rows already on
disk (matches the commit message, verified by reading `loop.py:1468`, not
assumed); **venue** = the text is venue-agnostic, no per-venue behavior to
check.

## 4. Today's near-miss, applied

No `raise` is added anywhere in this diff (confirmed by reading the full
`git show` diff — every change is f-string construction). `attribute` /
`_read` are never called from `rebuild_portfolio`
(`src/tbot/storage/trades.py:662`) or from `app.build()`
(`app.py:3978`) — confirmed by `grep -rn "attribute(\|_read("` across `src/`:
the only production call site is `loop.py:369`, and `build()` calls
`rebuild_portfolio` directly (`app.py:4947`) with no path through
`learning/attribution.py` at all. This diff cannot affect boot or replay,
by construction, not by assertion.

## 5. Ledger replay

Copied the live ledger **once**: `sqlite3.connect("file:...tbot.sqlite3?mode=ro", uri=True).backup()`
into a scratch file inside my own worktree (never opened the live file for
writing, never a plain `cp` against the WAL-active file). Confirmed no
`WEBULL`/`HOOD`-named env var present and this worktree has no live `.env`
(only `.env.example`) before running.

- **Step 1, `rebuild_portfolio` directly** (via `tbot.storage.db.connect`,
  matching production wiring, not a bare `sqlite3.connect` — my first attempt
  used the wrong connection helper and hit a `TypeError` from my own script,
  not the product code; fixed and reran): **no raise.**
  `cash=957.7500341999998, open_positions=14`. Logged the same
  already-documented cross-venue-fill skip (`trades.py:662`'s own comment
  about the three 2026-09-22 phantom sells) — caught, not raised, exactly as
  that code's docstring describes and exactly as another verifier
  (`fix-W1-6-verify.md`) independently observed on the same ledger.
- **Step 2, `build()`** with `TBOT_DATA_DIR` pointed at a scratch temp dir,
  `TBOT_SQLITE_PATH` pointed at the ledger copy, `TBOT_DRY_RUN=1`: **no
  raise.** `cash=957.7500341999998, open_positions=14, broker type:
  StrandedBookBroker`. Correctly detected the ledger holds real
  Webull-venue lots with no venue adapter armed in this isolated
  environment, and halted into the documented degraded mode ("DESK HALTED AT
  BOOT... Restart with the venue armed... or set
  TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK=1") rather than raising or silently
  trading a phantom book.
- **Result: ok.** Both replay and full boot completed cleanly, no traceback.
  Ledger copy (`.verify-ledger-copy.sqlite3`) and helper scripts deleted
  immediately after; confirmed gone via `ls`.

## 6. Safety compliance

- Live bot (`ai.wybe.tbot`, port 8787) never touched, restarted, stopped or
  reconfigured. No curl to it was needed for this verification.
- Live ledger opened only via the one `mode=ro` backup copy; copy and every
  scratch/helper file I created in the worktree were deleted before
  finishing (`.verify-copy-ledger.py`, `.verify-replay.py`,
  `.verify-ledger-copy.sqlite3`, `.verify-w321-junit.xml`,
  `.verify-w321-run.log`). Full-suite output was first sent to the shared
  scratchpad directory named in my environment; that file vanished mid-run
  (very likely another concurrent agent's cleanup, since that scratchpad
  directory is shared across every parallel verifier tonight) so I reran
  writing output into my own worktree instead, which survived.
- No order placed, previewed, cancelled or amended anywhere — the replay
  never constructed a live broker (no credentials in environment, no `.env`
  in this worktree).
- No `.env` or plist edited.
- Did not merge, rebase onto `base_tsla`, or push. Stayed detached at
  `accb483` throughout; `git status --porcelain --ignored` at the end shows
  only the standard gitignored cache directories, no tracked changes.

## Verdict

- ruff: clean.
- Full suite: 4518 tests, 0 failures attributable to this diff (2 observed
  failures in an unrelated file independently reproduced as host-contention
  noise: 100% pass rate for that file and those two tests in isolation, twice,
  under the same heavy concurrent load), 0 errors, 9 skipped.
- 8 added tests, 0 decorative, 7/8 directly mutation-proven here (the 8th
  pins a pre-existing branch this diff does not modify).
- Call path traced end to end: `main` -> `run_once` -> `_learn` (guarded by
  `try/except Exception`) -> `LearningLoop.settle` -> `attribute` -> `_read`.
- No `raise` added; confirmed by direct grep that `attribute`/`_read` are
  never reachable from `rebuild_portfolio` or `build()` — this diff cannot
  touch the boot/replay path described in today's near-miss.
- Ledger replay (`rebuild_portfolio` then `build()`) against the real,
  once-copied, read-only-sourced live ledger: both completed cleanly, no
  traceback, the same documented degraded-mode halt another verifier
  observed independently tonight.

**safe_to_merge: true.**
