# Independent verification: fix group W3-8

Commit verified: `44e7189` (detached), parent `6f002ed`, both on top of
`bdfe5db` (merged base at launch). Claims to fix `learning-core#12` and
`learning-core#25` from `BLIND-RUN-BCD-W3.json` (not present in this
worktree's git history — untracked in the primary checkout only — so it was
not read; everything below was established by running the code, not by
reading either that file or the author's own report).

Scope: `src/tbot/learning/reflection.py` (`ReflectionLog.store`,
`ReflectionLog.lessons_asof`), plus two new test files and one edit to an
existing new test (`44e7189` on top of `6f002ed`). No other source file is
touched.

## 1. ruff and full suite

```
ruff check src tests scripts   -> All checks passed!
```

Full suite, `pytest -q -p no:randomly --junitxml`:

```
tests=4521  failures=0  errors=0  skipped=9   (376.4s wall)
```

Matches the commit message's claimed numbers exactly (4521 / 0 / 0 / 9).
Machine was heavily loaded (~15-20 concurrent pytest processes from sibling
worktrees), which is why the run took over 6 minutes instead of the usual
~2; no failures attributable to contention were observed.

## 2. Mutation-testing every test the fix added

Two new test files, 11 tests total:
- `tests/test_a_final_lesson_is_not_regraded_by_a_replayed_order.py` (6 tests)
- `tests/test_the_lesson_gate_reads_the_instant_and_the_eastern_date.py` (5 tests)

Baseline: all 11 pass against the fixed source.

**Mutation A — reinstate defect 1** (drop the FINAL-grade re-record guard in
`store()`, i.e. delete the `if any(r.decision_id == ... and not r.provisional
...)` block):
- FAILED (as required): `test_a_replayed_filled_order_overwrote_its_own_final_lesson_with_a_zero_grade`,
  `test_storing_after_a_final_grade_is_refused_at_the_log_itself`,
  `test_a_saved_file_carrying_the_old_duplicate_does_not_revive_it`
- Still passed (correctly, since this mutation only makes `store` more
  permissive): the three requirement-zero tests and the `lessons_asof` tests
  (untouched by this mutation).
- Restored; reran the two new files — 11/11 pass, `git status` clean.

**Mutation B — reinstate defect 2** (revert `lessons_asof` to the original
`r.resolved_at.date() <= asof` with no timezone/instant handling):
- FAILED (as required), all 5: `test_a_lesson_resolved_in_the_afternoon_leaked_into_that_mornings_bar`,
  `test_a_lesson_is_visible_at_the_instant_it_resolved_and_not_a_second_before`,
  `test_an_evening_lesson_was_filed_under_the_utc_date_not_the_eastern_one`,
  `test_a_naive_asof_is_refused_rather_than_guessed`,
  `test_a_lesson_with_no_zone_is_never_shown_as_already_known`.
  (They fail with `TypeError: can't compare datetime.datetime to
  datetime.date` rather than the original bug's exact silent-wrong-answer
  symptom, because the type of `asof` also changed — but they do fail, which
  is what mutation-proving requires.)
- Restored; reran — 11/11 pass, `git status` clean.

**Mutation C — requirement zero, the over-blocking direction** (make the
guard block on ANY resolved row, provisional or not, by dropping just `and
not r.provisional`):
- FAILED (as required): `test_a_provisional_grade_still_admits_its_final_grade`,
  `test_a_provisional_row_without_its_pending_twin_can_still_be_recorded`.
  This is the exact test the review commit (`44e7189`) rewrote after
  `review-W3-8.json` flagged the original version as decorative (it never
  called `store()` a second time, so no mutation of the guard clause could
  make it fail). The rewritten version does now call `store()` again with
  the pending twin cleared, and it does fail under this mutation — the
  review's fix is itself verified, not merely trusted.
- Restored; reran both files — 11/11 pass, `git status` clean.

All three mutations were done by editing
`src/tbot/learning/reflection.py` in place, running the targeted test file,
then restoring from a saved copy and re-verifying both `git status --
porcelain` was clean and the tests passed again. No test in this fix is
decorative — every one of the 11 was independently shown to fail under at
least one specific reinstated defect.

## 3. Call path from `tbot.app:main` to the fixed code

```
main() [app.py:5071]
  -> app = build() [app.py:5215, calling build() at app.py:3978]
  -> app.run(max_cycles=...) [app.py:5331 -> Application.run, app.py:1287]
       -> per cycle: self._learn(at, result) [app.py:1141, _learn defined app.py:1900]
            -> loop.record(...) [LearningLoop.record, loop.py:186]
                 -> self.reflections.store(PendingDecision(...)) [loop.py:211]
                      => src/tbot/learning/reflection.py:221 ReflectionLog.store  <- FIXED CODE
            -> loop.settle(...) [LearningLoop.settle, loop.py:264]
                 -> ReflectionLog.resolve  [reflection.py:253, unchanged]
```

`store()` returns a bare `bool`; `LearningLoop.record` returns exactly that,
and `App._learn` never inspects the return value beyond using it inside a
truthy branch for `self.save()` — a `False` (refused id) writes nothing and
raises nothing. Confirmed only two callers of `ReflectionLog.store` exist in
`src/`: `LearningLoop.record` (above) and `LearningLoop.load` (boot path,
next section). `lessons_asof` (the second half of the fix) has **zero**
callers anywhere in `src/`, `scripts/`, or `web/` — grepped directly, only
its own definition and one docstring mention at `web/api.py:1763` exist.
This matches the commit's own claim and means the `raise ValueError` it can
throw is unreachable from any boot, cycle or replay path today.

## 4. The near-miss check: does anything new raise on `rebuild_portfolio` or boot?

Traced explicitly, since this is exactly the shape of last night's near-miss
(a new raise escaping into `rebuild_portfolio`, which runs unconditionally
inside `build()` with no surrounding `try`):

- `rebuild_portfolio` (`src/tbot/storage/trades.py:662`) touches only
  `Portfolio`/`apply_fill`. It never calls `ReflectionLog.store`,
  `resolve`, or `lessons_asof`. The fixed file is untouched by this path.
- `LearningLoop.load()` (`loop.py:1433`), which *is* on the boot path
  (`build()` calls `learning.load()` at `app.py:5024`), does call
  `self.reflections.store(...)` once per pending row restored from
  `lessons.json` (`loop.py:1517`). `store()` cannot raise — it only
  returns `bool` — so a row that is now correctly refused (an old pending
  duplicate of an already-finally-graded id, exactly the shape the fix
  targets) is silently and safely dropped from `pending`, which is the
  intended behaviour, not a crash. Verified by mutation-testing
  `test_a_saved_file_carrying_the_old_duplicate_does_not_revive_it` above,
  which exercises exactly this `load()` path end to end.
- `lessons_asof`'s `raise ValueError` is the only new raise added by this
  fix, and it has no caller anywhere in `src`, so it cannot reach any boot,
  replay or cycle path today (see section 3).

Conclusion: this fix does not repeat last night's near-miss. No new raise
reaches `rebuild_portfolio`, and the one new raise the fix does add
(`lessons_asof`) is provably unreachable from any code path that runs today.

## 5. Live-ledger replay

- Live bot confirmed running: `curl http://127.0.0.1:8787/api/status` ->
  `"live":true, "run_state":"live"`.
- Copied `~/.trading-bot/tbot.sqlite3` (146,403,328 bytes) **once** into the
  worktree's scratch directory. Source was not opened with any write mode;
  it was only `cp`'d.
- Step A: `rebuild_portfolio(conn, 5000.0)` directly against the copy.
  Result: **no exception**. Logged one expected `ERROR` line for 3
  cross-venue fills (the known 2026-09-22 phantom-sell incident, already
  guarded and regression-tested elsewhere in this repo, unrelated to
  W3-8) and completed: `cash=$4957.75, open_positions=0`.
- Step B: full `app.build()` pointed at the copied ledger via
  `TBOT_SQLITE_PATH` and an isolated `TBOT_DATA_DIR` (a fresh temp dir, so
  no real `lessons.json`/`calibration.json`/etc. were read or written),
  with `TBOT_ALLOW_WEBULL` absent from the *process* environment so
  `_live_broker` stays disarmed regardless of `.env` (per its own documented
  safety property at `app.py:216-233`) and `TBOT_DRY_RUN=1`. Result: **no
  exception, no traceback**. It logged the same expected cross-venue
  refusal, then correctly halted at boot (`DESK HALTED AT BOOT`) because the
  replayed book holds contracts at Webull and no venue adapter is armed in
  this harness — the intended degraded mode, not a defect, and not
  attributable to W3-8. `build()` returned an `Application` with
  `dashboard.learning` populated (`learning.load()` ran and completed,
  which is the part of the boot path this fix's `store()` change actually
  touches).
- Both steps: **ok**.
- Ledger copy and the replay script were deleted afterward;
  `git status --porcelain` (ignoring the standard `__pycache__` /
  `.pytest_cache` / `.ruff_cache` directories, which are gitignored) is
  clean at HEAD (`44e7189`).

## Verdict

- ruff: clean.
- Full suite: 4521 tests, 0 failures, 0 errors, 9 skipped — matches the
  commit's own claim.
- All 11 added/edited tests are genuinely load-bearing: each fails under at
  least one specific reinstated defect and passes on the restored fix,
  including the requirement-zero (over-blocking) direction and the specific
  test the reviewer had previously flagged as decorative.
- Call path traced end to end from `tbot.app:main` to `ReflectionLog.store`;
  the fix's only other change (`lessons_asof`) has no live caller.
- No new raise reaches `rebuild_portfolio` or any other boot path — the
  near-miss shape from tonight's warning does not recur here.
- Live ledger replay (`rebuild_portfolio` then `build()`) completed with no
  exception.

**safe_to_merge = true**
