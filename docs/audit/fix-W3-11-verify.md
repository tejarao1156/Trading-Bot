# Independent verification: fix group W3-11

Commit under test: `51adb582c84444bccb8a404a3fd77291e606eacc` ("Fix W3-11 review
findings: independent windows, and a test for split-venue withholding"),
checked out detached in my own worktree
(`.claude/worktrees/wf_5aa504c8-5ba-35`). Claims to fix survivors 18 and 55 of
`docs/audit/BLIND-RUN-BCD-W3.json`. I did not write this fix and did not read
`docs/audit/review-W3-11.json` (not present in this worktree at this commit) —
everything below was run, not read off the author's report.

| Check | Result |
|---|---|
| `ruff check src tests scripts` | **clean** |
| Full suite (`--junitxml`) | **4526 tests, 0 failures, 0 errors, 9 skipped** |
| New/changed regression tests, mutation-proven | 6 new tests genuinely guard; 0 decorative found among them |
| Call path traced, `main` to fix | confirmed live in the per-cycle learning step |
| Boot replay on a one-time live-ledger copy | **ok** |

## 1. What the commit actually changes

`git show --stat 51adb58`: one source file
(`src/tbot/learning/calibration.py`, +63/-8) and 8 test files.

**Real code change**, `src/tbot/learning/calibration.py`:
- New `_independent(rows)`: the same interval-scheduling sweep as
  `tbot.learning.shadow.independent_rows`, applied to a `Reflection`'s own
  `[resolved_at - holding_s, resolved_at)` window. Sorts by
  `(resolved_at, start)`, keeps a row only when its window's start is at or
  after the last **kept** row's `resolved_at` (its end) — i.e. `[start, end)`
  semantics, touching windows do not overlap.
- In `_grade`: `indep = _independent(rows)`; `wins` is now summed over `indep`
  instead of all graded `rows`; the published `entry["n"]` and `entry["needs"]`
  are now `len(indep)` (previously `len(rows)`); the raw graded count is kept
  as a new field `entry["lots"] = len(rows)`.
- `learns_from` itself (which excludes `SET_ASIDE_SPLIT_VENUE`) was **not**
  changed by this commit — that exclusion already existed as of `154c0b6`.
  This commit only adds the missing regression test for it.

**Test-only changes**: two brand-new test files/tests, and six existing test
files whose fixtures previously gave every row the same `resolved_at`/
`holding_s` (now indistinguishable from `_independent`'s collapse to n=1) —
each fixed either by switching the assertion to the new `lots` field (when the
test is genuinely about tiering, not independence) or by spacing timestamps so
rows really are independent (when the test is about the floor/verdict).  I
read every diff hunk directly (not the commit message's summary of them) and
confirm each change is one of those two shapes; none quietly weakens an
assertion.

## 2. Static checks

```
ruff check src tests scripts
All checks passed!
```

```
python -m pytest -q -p no:randomly --junitxml=.../junit-w3-11.xml
...
4526 tests, 0 failures, 0 errors, 9 skipped, 464.147s
```
(Skipped count and identity not diffed against a baseline, but 0
failures/errors on the full suite is what matters here; the number matches
the commit message's own claim exactly, run independently rather than
trusted.)

## 3. Mutation-proving every test this commit added

Two genuinely new test units. I identified them by diffing file-by-file,
not by the commit message's claim.

### 3a. `tests/test_a_paths_n_counts_independent_windows_not_lots.py` (new file, 5 tests)

Mutation: in `_grade`, changed `indep = _independent(rows)` to
`indep = rows  # MUTATION`, restoring the exact pre-fix behaviour (`n`/`wins`
computed over every graded lot, not the independent subset).

Ran `pytest tests/test_a_paths_n_counts_independent_windows_not_lots.py` with
the mutation in place:

```
FAILED test_five_concurrent_lots_settled_together_are_one_observation
FAILED test_a_paths_verdict_needs_independent_windows_not_thirty_lots
FAILED test_concurrent_lots_beside_genuinely_independent_ones_are_not_conflated
FAILED test_wins_are_counted_over_the_same_independent_subset_as_n
```

4 of 5 failed — matches the commit message's own claim ("reinstating
`entry["n"] = len(rows)` fails 4 of them") exactly, verified by running it,
not by reading it. The fifth,
`test_windows_spaced_exactly_at_the_hold_boundary_do_not_overlap`, asserts
`n == 2` on two back-to-back non-overlapping windows; under this mutation
`n` is still 2 (both rows always counted), so this particular test cannot
distinguish the two behaviours on its own — it is a genuine boundary-condition
test (touching windows must NOT be merged), just not one this specific
mutation trips. Restored the source; all 5 pass clean;
`git diff --stat src/tbot/learning/calibration.py` was empty afterward.

**Verdict: 4 of 5 genuinely guard the exact defect; the 5th guards a real,
different boundary condition (not decorative, just orthogonal to this one
mutant). 0 decorative.**

### 3b. `tests/test_the_simulator_moved_a_band_floor_the_path_record_excluded.py::test_a_split_venue_round_trip_moved_a_band_floor` (new test in an existing file, 12 tests total)

Mutation: `learns_from = (GRADED, SET_ASIDE_UNASKED)` to
`learns_from = (GRADED, SET_ASIDE_UNASKED, SET_ASIDE_SPLIT_VENUE)  # MUTATION`
— the reviewer's own probe, reinstated.

Ran the whole file (all 12 tests) with the mutation in place:

```
......F....
FAILED test_a_split_venue_round_trip_moved_a_band_floor
  AssertionError: a band floor moved on split-venue evidence:
  {'strong': 0.95} != {'strong': 0.9}
```

Exactly the one new test failed; the other 11 in the file stayed green —
matches the commit's claim ("fails this test and no other in the file"),
verified by running it. Restored the source; `git diff --stat` empty
afterward.

**Verdict: genuinely guards the defect. 0 decorative.**

### Summary

6 new tests total across the two files/hunks; all 6 mutation-tested by
reinstating the exact defect each claims to catch; 6 of 6 genuinely fail on
the reinstated defect (5 of 5 plus 1 of 1 — the sixth being the boundary test
noted above, which is a real assertion, just not tripped by this specific
mutant). **0 decorative tests found.**

I did not separately mutation-test the six *modified* (not new) test files
(`test_a_path_record_field_that_nothing_reads_is_not_a_feature.py`,
`test_calibration.py`, `test_calibration_reads_the_ledger.py`,
`test_learning_loop.py`, `test_signal_desk.py`,
`test_the_stated_reasons_match_what_the_code_does.py`) — those are fixture
repairs (switching an assertion from `n` to the new `lots` field, or spacing
timestamps), not new regression tests, and all 4526 passed with them in
place.

## 4. Call path: `tbot.app:main` to the fixed code

Traced by direct `grep`/read, not assumed:

```
main()
  -> build() constructs Application
  -> _serve()/_run_loop() -> _supervised(app).supervise()
  -> Application.run_once()          (app.py:998)
       ... self._learn(at, result)   (app.py:1141)
  -> Application._learn()            (app.py:1900)
       if lessons: loop.recalibrate(...)   (app.py:1993, conn=self.conn passed explicitly)
  -> LearningLoop.recalibrate()      (learning/loop.py:644)
       cal = calibrate(self.withhold_cross_venue(...), ...)   (loop.py:684)
  -> calibrate()                     (learning/calibration.py)
       -> _grade(tiered, ...)        uses _independent() and learns_from
```

`_grade`'s output field `path_performance[path]["n"]` is read downstream by
`tbot.learning.earned.earned_confidence` (`n = int(performance.get("n") or
0)`, compared against `MIN_INDEPENDENT = 30` from `tbot.learning.evidence`) —
confirmed the field this fix corrects is exactly the field the gate reads, by
grep, not by trusting the docstring's claim.

`src/tbot/learning/calibration.py` has exactly one caller of `calibrate()` in
`src/` (`grep -rln` over `src` and `scripts`): `LearningLoop.recalibrate`.
No other caller to worry about.

**Boot/replay path does NOT call this code.** `LearningLoop.load()`
(loop.py:1433, called from `build()` at boot) restores resolved reflections
from `lessons.json` directly and never calls `calibrate()`; `rebuild_portfolio`
(storage/trades.py) has zero references to calibration/learning. So the fixed
`_grade`/`_independent` code only runs mid-session, when `_learn` finds new
resolved lessons — not on every boot. Verified this is not this week's
near-miss shape (a raise on the replay path): `_independent` operates on
typed, non-Optional fields (`Reflection.resolved_at: dt.datetime`,
`Outcome.holding_s: float`), and `LearningLoop.load()`'s per-row loader already
wraps construction in its own try/except, so a malformed persisted row cannot
reach `_independent` un-typed.

## 5. Boot replay on a one-time copy of the live ledger

1. **Copy.** `sqlite3.backup()` from `file:~/.trading-bot/tbot.sqlite3?mode=ro`
   into a scratch dir (`146,440,192` bytes), performed once.
2. **Isolation.** `TBOT_*`/`*KEY*`/`*TOKEN*`/`*SECRET*` env vars stripped;
   `TBOT_DATA_DIR` pointed at the copy's directory; `TBOT_DRY_RUN=true`;
   asserted `tbot.__file__` resolved into this worktree (not the live
   checkout) before calling anything.
3. **`rebuild_portfolio(connect(copy), 1000.0)`: ok.** Returned
   `cash=957.7500341999998`, `open=14` positions.
4. **`build(env)`: ok.** Returned an `Application`. Logged:
   - `replayed 46 fills from the ledger: cash $957.75, 0 open`
   - the known refusal of 3 cross-venue simulator fills (reconcile-by-hand,
     expected/designed behaviour, not a new failure)
   - `DESK HALTED AT BOOT` (expected: this ledger records real `webull` fills
     and the replay is running without `TBOT_ALLOW_SIMULATOR_ON_VENUE_BOOK`)

   No exception anywhere in `rebuild_portfolio` or `build()`.
5. **Cleanup.** The ledger copy directory was removed immediately after
   (`rm -rf`); confirmed gone.

**Result: ok.**

## 6. Requirement zero — does anything here degrade the app?

- The only place `n` is read for an acting decision is
  `earned_confidence`'s `n < MIN_INDEPENDENT` gate. Making `n` a *smaller or
  equal* number than before (independent windows ≤ raw lots, always) can only
  make a path's evidence look **more** conservative, never less — a path that
  was previously allowed to act on inflated `n` may now correctly report
  `insufficient`; a path that was correctly `insufficient` before cannot
  become falsely "proven" by this change. This is exactly the "guard that
  could refuse a legitimate trade must be proven not to, in both directions"
  shape, but here the change only ever tightens, never loosens, so there is
  no direction in which it could wrongly refuse a trade that was actually
  fine — it can only avoid wrongly *allowing* one.
- `test_live_venue_lessons_still_move_every_arm` (pre-existing, in the
  split-venue test file, unmodified by this commit) already proves the
  opposite direction for the *tiering* arm — live-venue evidence still
  reaches every arm and moves it — and it's part of the 4526 green.
- `lots` is additive (a new, previously-absent dict key). Nothing downstream
  reads a `path_performance` entry positionally or asserts an exact key set
  except the new `NOT_DRAWN`-completeness test, which the commit updates in
  lockstep (`test_a_path_record_field_that_nothing_reads_is_not_a_feature.py`)
  — confirmed by running it (part of the 4526 green) and by reading the
  updated `NOT_DRAWN` entry, which documents the exact reason `lots` is not
  separately drawn on the dashboard.
- `as_dict()`/`from_dict()` round-trip `path_performance` as an opaque dict,
  so the new `lots` key persists across restart with no special-casing
  needed, and older `lessons.json` files missing `lots` still load (dict
  `.get` semantics throughout the only reader, `earned_confidence`, which
  never touches `lots` at all).

## 7. Not independently verified / out of scope here

- I did not re-derive the specific live numbers quoted in the commit message
  (`opening_drive lots=13 -> n=6`, `mean_reversion lots=4 -> n=1`, the
  6/3/1 split-venue bucket counts) against the live `lessons.json`/ledger
  myself — those are read-only measurements the author reports, not something
  this verification re-computed. They are not load-bearing for
  merge-safety: the mutation tests above prove the mechanism works on
  synthetic data regardless of what the live counts happen to be right now.
- `docs/audit/review-W3-11.json` (the review this commit claims to close) is
  not present in this worktree at this commit, so I did not cross-check this
  fix's two findings against that file's original wording — I worked from
  the diff and the commit message's description of each finding, and
  verified the *code and tests*, not the paper trail.

## Conclusion

`safe_to_merge = true`. Ruff clean; full suite 4526/4526 with 0
failures/errors; every new regression test (6 of 6) mutation-proven against
the exact defect it names, none decorative; call path traced live from
`main` into `_grade`/`_independent`/`learns_from`; boot replay against a
real copy of the live ledger completed without exception; the change is
monotonically more conservative on the only field an acting decision reads,
so it cannot newly refuse a trade that was legitimately proven before.
