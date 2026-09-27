# Independent verification: fix group REST3-5

Verifier role: did not author this fix. Ran the code; did not read the
author's own report before running it.

Target: `git checkout --detach 6b79efc` (tip of the REST3-5 branch as pointed
to by the harness). Claims to fix `survivors[8, 58, 63]` from
`docs/audit/BLIND-RUN-REST3.json`.

Branch shape (from `bea9100`, the merge-base with `base_tsla`, to `6b79efc`):

- `06cf73c` "Fix REST3-5 [8,58,63]: readings graded on the wrong source,
  score_by_tag unlocked" -- the substantive fix.
- `6b79efc` "Clear review finding on REST3-5: rewrite the decorative
  stranded-reading test" -- a follow-up that rewrote one test the fix's own
  reviewer flagged as decorative (`test_a_stranded_cross_source_reading_...`
  originally never routed the reading through the cross-source guard before
  calling `expire_stale_readings`, so it passed identically with the fix
  absent). This is the state actually checked out and verified below.

Combined diff (`bea9100..6b79efc`): `src/tbot/storage/signal_reading.py`
(+43/-5), plus two new test files. No other file touched.

## What the fix does

`src/tbot/storage/signal_reading.py`:

1. **Cross-source grading guard.** `ReadingRow` now carries `spot_source`.
   `due_readings` selects it back off `signal_reading.spot_source` (a column
   that already existed in `schema.sql` and was already being written by
   `record_reading`, just never read back). `resolve_reading` now refuses to
   grade (returns `False`, row stays pending) when the recorded source and the
   current grading cycle's source are both known and differ. An unknown
   source on either side still grades exactly as before (no regression for
   pre-fix rows or callers that cannot name a source).
2. **`score_by_tag` unlocked read.** Its `conn.execute(...).fetchall()` ran
   outside `write_lock()` -- a fourth reader of the `check_same_thread=False`
   shared connection found unlocked, after the 2026-09-14 fixes to
   `ledger_join`/`trades`/`db.has_column`/`journal_mode`. Now wrapped in
   `with write_lock():`.

## 1. ruff + full suite

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, foreground, `--junitxml`, real numbers read from the XML
attributes (not a summary line):

```
tests=5926  failures=0  errors=0  skipped=10  time=250.077s
```

Matches the commit message's own claim (5,926 / 0 / 0, 10 skipped).

## 2. Mutation-proving every added test

Reinstated each defect in place in the working tree, ran the specific test
file, confirmed the named tests fail, then `git checkout --
src/tbot/storage/signal_reading.py` to restore (confirmed clean via `git
status --porcelain` after each restore).

**Mutation A -- remove the cross-source guard** (delete the
`if row.spot_source and source and row.spot_source != source: return False`
block) and ran `tests/test_a_reading_graded_on_another_source.py`:

- `test_a_reading_recorded_on_one_source_is_not_graded_against_another`
  **FAILS** (asserts `resolve_reading(...) is False`; with the guard gone it
  returns `True`). Genuinely guards.
- `test_a_stranded_cross_source_reading_eventually_expires_unscored`
  **FAILS**, and fails at exactly the point its own docstring predicts: the
  setup assertion `resolve_reading(...) is False` (the guard stranding the
  reading) now sees `True` and raises "setup failure: the guard did not
  strand this reading". This is the test that was rewritten in `6b79efc`
  specifically because the original version passed with or without the
  guard; the rewrite is confirmed genuinely coupled to the fix, not
  decorative.
- `test_due_readings_carries_the_source_the_claim_was_recorded_on`,
  `test_the_same_source_still_grades_normally`,
  `test_an_unknown_source_on_either_side_still_grades_as_before` all still
  pass under this mutation (as expected -- they exercise other paths).

**Mutation B -- drop `spot_source` on the way out of `due_readings`**
(`spot_source=r["spot_source"]` -> `spot_source=None`), same test file:

- `test_due_readings_carries_the_source_the_claim_was_recorded_on` **FAILS**
  (asserts `row.spot_source == "cboe_delayed"`).
- `test_a_reading_recorded_on_one_source_is_not_graded_against_another`
  **FAILS** (guard never sees a source to compare, so it grades through).
- `test_a_stranded_cross_source_reading_eventually_expires_unscored`
  **FAILS**, same setup-assertion point as Mutation A.

**Mutation C -- remove `write_lock()` around `score_by_tag`'s read** (unindent
the `conn.execute(...).fetchall()`) and ran
`tests/test_score_by_tag_read_the_shared_connection_outside_the_write_lock.py`:

- `test_score_by_tag_read_the_shared_connection_outside_the_write_lock`
  **FAILS** (the `_LockWitness` records the statement as sent unlocked).
- `test_a_dashboard_reader_waits_while_the_loop_holds_the_lock` **FAILS**
  (the reader thread no longer blocks behind the lock holder, so
  `done.wait(0.3)` returns `True` and the assertion that it must not fires).
- `test_score_by_tag_still_answers_the_same_under_the_lock` still passes
  under this mutation (it does not test lock enforcement, only that taking
  the lock changes no answer -- correctly not coupled to this defect).

After each mutation: restored via `git checkout --
src/tbot/storage/signal_reading.py`; ran the full pair of new test files
clean (8/8 pass) to confirm the restore was exact; `git status --porcelain`
showed no diff.

**Verdict on the five new/rewritten tests: all five are mutation-proven, none
decorative.**

(`test_score_by_tag_still_answers_the_same_under_the_lock` is a "requirement
zero" test -- it does not fail under any of the mutations above by design,
since its job is to prove the lock doesn't change the answer, not that it's
present. Not counted as decorative for that reason; it has no defect to
mutate against.)

## 3. Call path traced from `tbot.app:main`

Writer side (every trading cycle):
`main` (`--serve`/loop path) -> `Application.run` (`src/tbot/app.py:1362`,
each cycle wrapped in `try/except Exception: log.exception(...)`, so a
raise here cannot take the process down) -> `run_once` ->
`_record_signal_readings` (`app.py:1716`, itself wraps the resolution block
in its own `try/except`) -> `signal_reading.due_readings` /
`signal_reading.resolve_reading(self.conn, row, spot_now=spot,
source=source)` at `app.py:1812-1813`, where `source` is the same chain-router
source variable used to write the row originally at `app.py:1772`
(`record_reading(..., spot_source=source, ...)`).

Reader side (dashboard, separate thread):
`web/api.py` HTTP handler -> `_learned_block` (`web/api.py:3621`, its own
docstring: "Reads the FAST record (`signal_reading`...)") -> line 3636
`from tbot.learning.learned_rate import learned_rates` -> `learned_rates`
(`learning/learned_rate.py:131`) -> `score_by_tag` (`learning/learned_rate.py:152`,
`storage/signal_reading.py:317`). This is the exact `/api/learning ->
learned_rates -> score_by_tag` path the fix's own comment names, and it runs
on the web server's thread while `Application.run` writes on its own -- the
`check_same_thread=False` connection `db.connect` opens (`storage/db.py:87`),
whose docstring says every writer *and* every reader must hold
`write_lock()`. Confirmed `score_by_tag` is the only remaining unlocked
reader the fix touches; did not do a full repo-wide re-scan for other
unlocked readers (out of scope for this fix's claimed surface).

No other caller of `resolve_reading`, `due_readings` or `score_by_tag` exists
in `src/` outside the paths above (`grep -rn` confirms).

## 4. Boot / ledger replay

Copied `~/.trading-bot/tbot.sqlite3` (source read-only, via `cp`, live bot
never touched) plus its `-wal`/`-shm` siblings once into a scratch data dir
under this session's scratchpad (`replay_data_dir/`), pointed `TBOT_DATA_DIR`
at it, stripped every `WEBULL_*`/`TBOT_WEBULL_*` env var so nothing could
arm a live venue, and ran, in-process:

1. `trades.load_fills` + `trades.rebuild_portfolio(conn, starting_cash=1000.0,
   fills=fills)` directly -- **OK**: 53 fills loaded, rebuilt cash
   $934.51, 15 positions, no exception.
2. `tbot.app.build(env=..., read_only=True)` -- **OK**, returned an
   `Application` instance, no exception. The run logged (not raised) the
   pre-existing, unrelated venue-mismatch guard ("DESK HALTED AT BOOT... no
   venue adapter here can retake the check") from replaying a real Webull
   ledger against the paper simulator with no venue armed -- an `ERROR` log
   line, not a traceback, and expected given the intentionally-stripped
   Webull environment. This is exactly the failure mode the harness's
   near-miss warning is about (a new raise escaping into `rebuild_portfolio`
   / `build()` at boot would show up here as an unhandled traceback); none
   occurred.

Deleted afterward: the copied `tbot.sqlite3`/`-wal`/`-shm`, the
`replay_data_dir`, and the replay script. Confirmed the live ledger's md5
unchanged after the copy (read-only access only) and that
`git status --porcelain --ignored` in the worktree shows nothing outside
`.gitignore`d cache directories.

## Conclusion

- ruff clean.
- Full suite: 5,926 tests, 0 failures, 0 errors (via `--junitxml`), matches
  the author's claim.
- All 5 added/rewritten tests are mutation-proven against the specific
  defects they name; none are decorative. The `6b79efc` rewrite of the
  stranded-reading test specifically fixes the decorative-test finding its
  own commit message describes, and the mutation run above confirms that fix
  actually took.
- Call path from `tbot.app:main` to both the writer (`_record_signal_readings`,
  every cycle, cannot raise past its own try/except) and the reader
  (`/api/learning -> learned_rates -> score_by_tag`, dashboard thread) is
  traced and matches the fix's own claims.
- Ledger replay (`rebuild_portfolio` then `build()`) against a real copy of
  the live ledger completed without raising.

**safe_to_merge = true**
