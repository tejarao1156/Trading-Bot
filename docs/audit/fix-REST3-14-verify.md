# Independent verification: REST3-14

Commit under test: `4b237f2b144ee6a4ab5d6ec241264d92757e8a11` — "Fix REST3-14
(storage-books#1): shadow_report.py never excluded degraded windows"

Claim: `scripts/shadow_report.py` — the one shipped reader of
`shadow_prediction` — never called `tbot.storage.shadow.degraded_windows` /
`graded_by_signal`, so a prediction whose outcome resolved while the desk
could not exit was printed as an ordinary win and folded into the signal's
win rate and 95% CI. Fix calls `degraded_windows(conn)` on the same
read-only connection, excludes any row whose `outcome_at` lands inside a
window, and prints the count.

I did not read `docs/audit/BLIND-RUN-REST3.json` and did not read the
author's own account beyond the commit message needed to identify what to
check. Everything below is from running the code myself.

## 1. ruff + full suite

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, foreground, `--junitxml`, counted from the XML `testsuite`
attributes (never from a summary line):

```
tests=6130  failures=0  errors=0  skipped=10  time=231.1s
exit code: 0
```

(The run was slow — CPU-throttled to single digits early on, presumably
from the several other verifier worktrees running full suites on this
machine concurrently tonight — but it completed on its own; nothing was
paused (STAT was `SN`/`RN`, never `T`) and nothing was resumed.)

## 2. Mutation-proving the new test

The commit adds one new test file:
`tests/test_the_shadow_report_counted_degraded_periods.py`, containing one
test: `test_the_shadow_report_excludes_a_win_resolved_inside_an_outage`.

Procedure: backed up the fixed `scripts/shadow_report.py`, overwrote it with
the pre-fix version read from the parent commit (`59f3007`, the immediate
parent on this branch), ran the new test alone, then restored the fixed
file from the backup and confirmed `git diff` was empty (byte-identical to
the committed fix).

- **Defect reinstated → test FAILS**, on the assertion that is supposed to
  catch exactly this mistake:
  ```
  AssertionError: the shipped report never called degraded_windows/graded_by_signal,
  so an outage in the record was invisible to its one reader
  assert 'degraded window(s) found: 1' in '... (no such line in the pre-fix output) ...'
  ```
- **Fix restored → test PASSES**, along with the two other targeted tests
  the commit message names (`test_the_unfiltered_shadow_report_hid_the_degraded_windows.py`,
  `test_shadow_loop.py`) — 28 tests, all green.

Verdict: **genuinely guards**, not decorative. 1 of 1 new test counted as
mutation-proven; 0 decorative.

The test also asserts the clean win *outside* the outage window still
counts (`n=1 independent_n=1`, `win rate: 1/1 = 100.0%`), which is the
requirement-zero check that the exclusion doesn't over-reach — I did not
independently re-derive that assertion by hand, but it ran green with the
fix and failed with the defect (the "degraded window(s) found: 1" line
never printed pre-fix, so the whole assertion block never had anything to
pass against) — so both directions are exercised by the one mutation test.

## 3. Call path from `tbot.app:main` to the fixed code

Grepped `src/` and `scripts/` for every caller of `degraded_windows` and
`graded_by_signal`:

```
scripts/shadow_report.py:23: from tbot.storage.shadow import DETECTS, degraded_windows, load_shadow_predictions
scripts/shadow_report.py:51: windows = degraded_windows(conn)
```

No other caller anywhere in `src/` or `scripts/`. `graded_by_signal` (the
function `degraded_windows` was already wired into, before this fix) has no
caller at all outside its own test.

`grep -n "shadow_report" src/` : zero hits. `tbot.app` imports
`tbot.learning.shadow` (as `shadow_loop`, for the write side — recording
predictions and calibration) but never `tbot.storage.shadow.graded_by_signal`
or `degraded_windows`, and never imports or shells out to
`scripts/shadow_report.py`. `tbot.storage.db.rebuild_portfolio` (actually
`tbot.storage.trades.rebuild_portfolio`, checked directly at
`src/tbot/storage/trades.py:994`) touches fills only, and does not import
`tbot.storage.shadow` at all.

**Conclusion: `scripts/shadow_report.py` is not reachable from
`tbot.app:main`, `Engine`, or the boot/replay path at all.** It is a
standalone operator CLI (`python scripts/shadow_report.py`), run by hand.
This matches the commit's own claim and matters directly for the
near-miss lesson in tonight's brief: a change here cannot become a
boot-time traceback because nothing at boot calls this module. I traced
every caller rather than trusting that claim.

## 4. Ledger replay

Copied the live ledger **once**, from the read-only path
`~/.trading-bot/tbot.sqlite3` (opened only for `cp`, never opened `rw`)
into my worktree's scratch space, verified the copy's MD5 matched the
source, then ran two things against the copy inside one script:

1. `tbot.storage.trades.rebuild_portfolio(conn, 1000.0)` directly on the
   copied connection.
2. `tbot.app.build(env=..., read_only=True)` with `TBOT_DATA_DIR` /
   `TBOT_SQLITE_PATH` pointed at the copy (a scratch directory, never the
   live one), so `build()`'s own internal `rebuild_portfolio` call runs
   too, and so nothing was ever written into the live `~/.trading-bot`
   directory.

Both completed without raising:

```
STEP1 (rebuild_portfolio direct): ok: cash=$934.51 open_positions=0
STEP2 (app.build, read_only=True): ok: build() returned an Application
```

`build()` logged the already-known, already-documented 2026-09-22
cross-venue-fill skip (3 fills refused, logged at ERROR, not raised — this
is existing, tested behaviour in `rebuild_portfolio`, unrelated to this
fix) and a boot halt from the desk-halted-at-boot guard (also existing,
expected behaviour given the ledger's own history, not a crash — `build()`
still returned a normal `Application` object). Neither is new: this fix
touches only `scripts/shadow_report.py` and a new test file, and
`rebuild_portfolio`/`build()` are unrelated to and do not import
`tbot.storage.shadow`'s report-side functions.

Deleted the copy (both the sqlite file and its containing scratch
directory) after the run; confirmed with `ls` that nothing remains.

**Result: ok** (both `rebuild_portfolio` and `build()` replayed clean, no
exception, no new behaviour introduced by this fix on the boot/replay
path — consistent with the call-path trace in §3 showing this fix is not
on that path at all).

## 5. Requirement zero

This is a read-only reporting script with no order path and no risk gate,
so there is no direction in which a legitimate trade could be refused by
this change. The new test's second fixture row (a clean win entirely
outside the degraded window) is the two-directional proof: it must survive
the exclusion, and it does (`n=1`, `win rate: 1/1 = 100.0%`) after the fix
— that whole assertion block was unreachable before the fix, since the
file never printed "degraded window(s) found" at all pre-fix, so the test
failed on the earlier assertion and never got to it. The underlying
exclusion logic (`degraded_windows`/`graded_by_signal`) is pre-existing and
already covered by its own test
(`test_the_unfiltered_shadow_report_hid_the_degraded_windows.py`); this fix
only wires the one shipped reader to call it.

## Verdict

- ruff: clean
- full suite: 6130 tests, 0 failures, 0 errors, exit 0
- new test: 1 added, 1 mutation-proven genuine guard, 0 decorative
- call path: fix is confined to `scripts/shadow_report.py`, a standalone
  CLI never imported by `tbot.app`, `Engine`, or `rebuild_portfolio` — not
  on the boot/replay path
- ledger replay (copy of the live ledger, deleted after use):
  `rebuild_portfolio` ok, `build()` ok, no exception either way

**safe_to_merge: true**
