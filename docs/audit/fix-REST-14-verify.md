# Independent verification: fix group REST-14

Commit under review: `f15798674aeac373b3b16ba30474125c81904dd0`
"Mirror: re-send rewritten rows, refuse a foreign ledger, bound the whole stage"

Claims to fix survivors 92, 93, 94, 95, 96, 97, 99, 100, 146 from
`docs/audit/BLIND-RUN-REST.json`, touching only:
- `src/tbot/storage/postgres.py`
- `tests/test_the_mirror_disagreed_with_the_ledger_it_copies.py` (17 new tests)

This file records what I ran, not what the author's commit message claims.
Everything below was executed in my own worktree
(`.claude/worktrees/wf_d2116be0-de7-43`), checked out detached at the commit
under review.

## 1. ruff and full suite

```
ruff check src tests scripts        -> All checks passed!
pytest -q -p no:randomly --junitxml -> 4656 tests, 0 failures, 0 errors, 9 skipped
```

Matches the commit message's own numbers, but this is a real run, not a read
of the report. Junit XML was written to a scratch dir (disk is nearly full,
and I deleted it after reading). The summary attribute pulled from the XML
was `{'errors': '0', 'failures': '0', 'skipped': '9', 'tests': '4656'}`.

## 2. Mutation-proving all 17 added tests

All 17 tests in `tests/test_the_mirror_disagreed_with_the_ledger_it_copies.py`
were mutation-tested: for each, I reinstated the specific defect the test's
docstring/name describes by editing `src/tbot/storage/postgres.py`, ran the
test, confirmed it failed, then restored the file with `git checkout --`
before the next mutation (verified clean via `git diff HEAD --stat` between
rounds).

To fit the machine's load (15+ concurrent verifier processes competing for
CPU during this run), independent mutations were combined into batches and
the whole test file run once per batch, then interpreted from the per-test
JUnit XML. Batches were only combined when I could show the code paths don't
interact (documented per-test below); two batches (B, D) show real
cross-contamination from a global mutation, which is noted and does not
weaken the per-test conclusion since each test also has a clean, isolated
failure recorded in Batch A/C.

**Batch A** (9 independent mutations, one run, `batchA.xml`: 9 failed / 8
passed, exactly the targeted 9):
- `fill.rewritten` True->False: `test_a_fill_rewritten_after_the_tail_copied_it_never_reached_the_mirror` FAILED (AssertionError: touch_price stayed NULL)
- `option_contract.rewritten` True->False: `test_a_contract_retraded_after_it_was_copied_kept_a_stale_last_seen` FAILED
- removed `_measure_backlog` call in the unkeyed branch of `_mirror_local`: `test_a_table_the_mirror_cannot_key_was_reported_as_zero_rows_behind` FAILED
- `_remember_schema` reverted to a single slot (`self._schemas = {digest: sql}`): `test_the_settings_ddl_overwrote_the_remembered_ledger_schema` FAILED
- removed `connect()`'s auto-remember-ledger-schema block: `test_a_boot_time_outage_left_the_mirror_with_no_ledger_schema` FAILED
- removed `and not lone_bad_row` from `_send`'s skip condition: `test_one_refused_fill_stalled_the_whole_fill_table` FAILED (rejected==2 not 1; also visible again as collateral in Batch B)
- `_remember_sent`'s `keep = spec.rewritten or partial` -> `keep = spec.rewritten`: `test_rows_copied_while_postgres_lacked_a_column_kept_null_after_it_was_added` FAILED
- removed the `mirror_meta` persistence block in `_enqueue` (kept only in-memory `self.dropped += excess`): `test_the_queue_drop_count_reset_to_zero_on_restart` FAILED
- removed the `try/except sqlite3.Error` around `_ensure_queue_bookkeeping()` in `_ensure_queue`: `test_a_queue_file_that_cannot_take_the_new_tables_does_not_stop_the_boot` FAILED -- and it fails with an **uncaught `sqlite3.OperationalError: attempt to write a readonly database` raised out of `PostgresMirror.__init__`**, i.e. exactly the boot-crash shape the task's near-miss warning describes. This is the test I traced most carefully (see #3).

**Batch B** (5 mutations, one run, `batchB.xml`: 6 failed -- the 5 targeted
plus 1 collateral -- / 11 passed):
- `_sweep`'s `if payload and known.get(rid) != _digest(payload)` -> `if payload`: `test_a_row_nobody_rewrote_is_not_sent_again_every_cycle` FAILED (unchanged fills went up again). Side effect: because `fill.rewritten` is still `True` in this batch, the same mutation also made the just-copied row get swept and resent inside the *same* cycle in `test_one_refused_fill_stalled_the_whole_fill_table`, doubling its refusal count (2 vs 1) -- collateral, not a false result (that test already has its own clean failure in Batch A).
- `_queue_poison` narrowed to only classes 22/23 (dropped the "class 42 but not table-level" clause): `test_one_queued_row_postgres_refuses_blocked_the_queue_and_redialled` FAILED (the refused row never reached Postgres and was never set aside)
- `_row_level` forced to always return `True`: `test_a_lone_row_refused_because_the_table_is_wrong_still_stalls` FAILED (`"fill" not in stalled`)
- `_same_ledger` short-circuited to `return True` before the identity check: `test_a_fresh_ledger_overwrote_the_mirror_under_recycled_ids` FAILED (the surviving contract was overwritten)
- `_out_of_time` forced to always return `False`: `test_a_slow_postgres_held_the_mirror_stage_for_minutes_per_statement_bound` FAILED (147s spent in one stage against a 22s bound)

**Batch C** (2 independent mutations, one run, `batchC.xml`: 2 failed, exactly
the targeted 2 / 15 passed clean, confirming no cross-contamination between
the drain-path and identity-check mutations):
- `_queue_poison` treats a blank SQLSTATE as poison too, and the `closed`-connection short-circuit was removed from `_drain` (both changes were needed together -- the `closed` check otherwise intercepts before `_queue_poison` is even consulted for this fake's link-drop exception): `test_a_queued_row_is_never_dead_lettered_because_the_link_dropped` FAILED (the row was wrongly dead-lettered)
- `_same_ledger`'s match branch narrowed from "no row there, or the row matches" to only "no row there" (so a genuine match is now also refused): `test_a_mirror_whose_cursor_file_was_lost_is_not_refused_on_its_own_ledger` FAILED (a mirror re-reading its own unchanged ledger was refused)

**Batch D** (1 mutation, deliberately run alone since it is global): `_out_of_time`
forced to always return `True`. `batchD.xml`: 13 failed (the target plus 12
collateral, expected -- this mutation guts every stage-bounded code path in
the module) / 4 passed. `test_a_healthy_mirror_does_everything_inside_one_stage`
is in the failed set, confirming it genuinely guards (a healthy mirror that
is falsely told it is out of time copies nothing and reports an overrun).

**Result: all 17 added tests fail when their specific defect is reinstated,
and pass on the real code. None are decorative.** File restored to the
commit's exact state after every round (`git diff HEAD --stat` empty
throughout except during an active mutation).

## 3. Call path: `tbot.app:main` to the fixed code

```
main() -> build()                                          [src/tbot/app.py:5071, :3978]
  build(): mirror = PostgresMirror(queue_path=...)          [app.py:3998]  <- boot,
           PostgresMirror.__post_init__ -> _ensure_queue     once
           -> _ensure_queue_bookkeeping()                    [postgres.py:1718,1741]
  build(): if mirror.enabled and mirror.connect():
               mirror.apply_schema(to_postgres_schema(schema.sql))  [app.py:4002-4004]
Application.run() -> ... -> _record_observability/_write_history (per tick)
  -> self._mirror_ledger()                                   [app.py:1478, :1848]
     try:
         self.mirror.mirror_local(self.conn)                 [app.py:1881]
         if self.mirror.pending(): self.mirror.drain(limit=200)  [app.py:1886]
     except Exception: log.debug(...)                        # never reaches the loop
```

`mirror_local` -> `_mirror_local` -> `_key_for`, `_same_ledger`, `_copy_table`,
`_sweep`, `_send`, `_remember_sent` (the fixed functions). `drain` -> `_drain`
-> `_queue_poison`. Confirmed by reading `src/tbot/app.py` directly, not by
grepping for the function names in isolation.

**No new `raise`.** `git show HEAD -- src/tbot/storage/postgres.py | grep
'^+.*raise'` returns only a docstring line ("Never raises") and two comments
-- no executable `raise` was added. Checked specifically against the task's
near-miss: `src/tbot/storage/trades.py`, which defines `rebuild_portfolio`,
does not import `tbot.storage.postgres` or reference `PostgresMirror` at all
(`grep -n "postgres\|mirror" src/tbot/storage/trades.py` -> no matches), so
nothing in this diff is reachable from the boot-time ledger replay.

`_mirror_ledger`'s own `try/except Exception` around `mirror_local`/`drain`
(app.py:1880-1888, unchanged by this commit) is the backstop for the trading
loop even if that guarantee were ever violated later.

The one call site NOT inside a try/except is `app.build`'s
`PostgresMirror(queue_path=...)` constructor itself (app.py:3998, boot, before
any lock or loop). This is exactly the shape the task's near-miss warning
describes, so I read `PostgresMirror.__post_init__` -> `_ensure_queue`
specifically for it: the two *original* tables (`pending`, `mirror_cursor`)
are created outside any try/except (pre-existing code, unchanged by this
diff), but the three *new* bookkeeping tables this commit adds
(`mirror_sent`, `dead_letter`, `mirror_meta`) are created inside
`_ensure_queue_bookkeeping()`, which is wrapped in
`try: ... except sqlite3.Error as exc: log.warning(...)`. I mutation-tested
this exact guard (Batch A, mutation 9 above): removing the try/except
reproduces an uncaught `sqlite3.OperationalError` raised straight out of
`PostgresMirror.__init__`, i.e. a boot crash under launchd every 30s on a
read-only/full-disk queue file -- and `test_a_queue_file_that_cannot_take_the_new_tables_does_not_stop_the_boot`
catches it. With the real (unmutated) code, the same test passes: the
constructor returns, `pending()` still reads the pre-existing row, and
`status()` reports `dropped=0, dead_letter=0` rather than crashing.

## 4. Live ledger replay

Per the safety rules: the live ledger was opened only via a read-only SQLite
URI (`file:...?mode=ro`) and copied exactly once with `sqlite3 .backup` into
a scratch directory inside my worktree (`.replay-scratch/tbot.sqlite3`,
147,132,416 bytes, matching the live file's size at copy time). The
launchd-run bot itself was never touched (no writes, no port 8787 calls, no
`.env`/plist edits).

Ran, against that copy, in order:

1. `rebuild_portfolio(connect(copy), 25000.0)` directly (the pure replay
   function itself, `src/tbot/storage/trades.py`):
   **OK** -- `cash=$24957.75`, `open_lots=14`, no exception. (Internally it
   logged, at ERROR level, that 3 fills reported by the simulator against a
   position now held at webull were skipped and need a manual reconcile --
   that is `rebuild_portfolio`'s own pre-existing, correct behaviour
   ("refused a fill... reconcile by hand"), not a crash and not something
   introduced by this commit.)
2. `build({"TBOT_DATA_DIR": <scratch dir>, "TBOT_DRY_RUN": "true"})` (the
   full boot path, unpatched): **OK**, returned a live `Application` object
   (`engine=Engine`, `mirror=PostgresMirror`). It logged `DESK HALTED AT
   BOOT` because this ledger's fills are at `webull` and no venue adapter was
   armed in this replay -- that is `_desk_broker`'s pre-existing safety guard
   working as designed (`StrandedBookBroker`), not an exception, and exactly
   what should happen when a real venue ledger is replayed without live
   credentials.
3. `app.mirror.mirror_local(app.conn)` (the fixed code itself, exercised
   directly against the real column shapes and row volumes of the live
   ledger): **OK**, returned `0` (no `SUPABASE_DB_URL` in this environment,
   so the mirror is `enabled=False` and short-circuits, by design) and
   `status()` returned normally with all 21 expected keys including the four
   this commit adds (`dead_letter`, `resent`, `stage_budget_s`,
   `stage_overruns`). No exception anywhere in the whole three-step replay.

**Replay: ok.**

The one thing this replay could not exercise is a live Postgres connection
(no `SUPABASE_DB_URL` here, matching the commit's own "Not verified: the live
Supabase itself" disclosure) -- so the identity-check refusal path
(`_same_ledger`) was proven correct by the mutation tests above and by the
commit's own stated dry run against a migrated-SQLite stand-in, not against
the real Supabase, on this replay.

Per the safety rules, the copy and everything boot created under it
(`.replay-scratch/`, including `tbot.sqlite3`, `mirror_queue.db`,
`checkpoint.json`, `lessons.json`, `trials.json`) was deleted before finishing.
`git status --porcelain --ignored` in the worktree now shows nothing but the
standard gitignored `__pycache__`/`.ruff_cache` directories.

## Verdict

safe_to_merge = true

- ruff clean; full suite 4656 tests, 0 failures, 0 errors, 9 skipped (run,
  not read).
- All 17 added regression tests are mutation-proven: each fails when its
  named defect is reinstated and passes on the real code. None decorative.
- Call path traced from `main()` through `build()` and the per-cycle
  `_mirror_ledger()` to every changed function; no new `raise` was added
  anywhere in the diff, and specifically not on the boot/replay path
  (`rebuild_portfolio` in `trades.py` does not import this module at all).
  The one boot-time call not wrapped in a try/except (`PostgresMirror()`'s
  constructor in `app.build`) is itself guarded internally for exactly the
  new code this commit adds, and that guard is mutation-tested.
- Live ledger replay (read-only copy, deleted after use): `rebuild_portfolio`
  and `build()` both completed without exception against the real ledger,
  and the fixed `mirror_local`/`status()` ran cleanly against its real row
  shapes.
