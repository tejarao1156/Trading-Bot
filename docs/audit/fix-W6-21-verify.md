# Independent verification: fix group W6-21

Commit verified: `7e9ac1a6832b2b8726b3261ca74c68d05e514004`
("W6-21: the drift script read a naive timestamp as UTC, and divided by an
empty table")

Claims to fix `survivors[88]` in `docs/audit/BLIND-RUN-BCD-W6.json`.

Verifier worked in an isolated git worktree, `git checkout --detach 7e9ac1a`,
and ran the code rather than reading the author's report first.

## 1. ruff and the full suite

```
.venv/bin/python -m ruff check src tests scripts
-> All checks passed!
```

Full suite, junitxml, no randomization:

```
.venv/bin/python -m pytest -q -p no:randomly --junitxml=<scratch>/junit_w6_21.xml
```

Parsed from the junitxml `<testsuite>` attributes (never a printed summary
line):

- tests: **5,055**
- failures: **0**
- errors: **0**
- skipped: **12**

This matches the commit message's claimed numbers exactly.

## 2. Mutation-testing every new test

New file: `tests/test_the_drift_script_read_a_naive_timestamp_as_utc.py`, 6
tests. Each described defect was reinstated in
`scripts/measure_struck_at_drift.py`, the new test file run alone, the
failure observed, and the file restored from a pristine copy before the next
mutation. `git status --porcelain` / `git diff` against HEAD confirmed the
file was byte-identical to the committed version after each restore.

**Mutation A** -- revert `_aware` to the original silent-UTC-attach body
(`if x.tzinfo is None: x = x.replace(tzinfo=dt.UTC); return x`):

```
FAILED test_the_drift_script_refuses_a_naive_timestamp_instead_of_calling_it_utc
FAILED test_a_naive_chain_summary_row_is_refused_not_shifted_into_the_session
FAILED test_no_site_in_the_drift_script_defaults_a_naive_value_to_utc
```
(The AST-scan test fails too, because the reinstated line reintroduces a bare
`.replace(tzinfo=...)` call inside `_aware` itself.)

**Mutation B** -- reinstate the unguarded division in `store_counts`
(`100.0 * unmeasured / total` with no `max(1, ...)`), on an empty
`chain_summary`:

```
FAILED test_an_empty_chain_summary_does_not_divide_by_zero
  ZeroDivisionError: float division by zero
```

**Mutation C** -- requirement-zero direction: make `_aware` refuse an *aware*
timestamp too (`raise ValueError(...)` unconditionally):

```
FAILED test_an_aware_timestamp_still_converts_to_the_eastern_clock
FAILED test_aware_chain_summary_rows_are_counted_as_before
```

All 6 new tests were shown to fail under at least one targeted mutation and
to pass on the restored (fixed) code (6 passed, confirmed after each restore
and again as part of the full-suite run above). None are decorative.

Decorative tests found: **0**.

## 3. Call path from `tbot.app:main` to the fixed code

- `grep -rn "measure_struck_at_drift"` across `src/`, `scripts/`, `tests/`:
  the only appearances inside `src/` are two **prose** mentions in
  `src/tbot/data/nasdaq_chain.py` docstrings, and one prose comment in
  `src/tbot/web/static/index.html` (`// ./.venv/bin/python
  scripts/measure_struck_at_drift.py --quick --check`). Neither is an
  `import`.
- `grep -n "^import\|^from" src/tbot/app.py | grep -i "scripts\|measure_struck"`
  returns nothing: `app.py` does not import the script or anything from
  `scripts/` at all.
- No `.plist`, `.yaml`, `.yml`, `.json` or `.sh` file anywhere in the repo
  references `measure_struck_at_drift`, so no launchd job runs it.
- `rebuild_portfolio` (the boot/replay entry point named in the brief) lives
  in `src/tbot/storage/trades.py` and is called from `src/tbot/app.py:4947`
  inside `build()`. It has no connection to `scripts/measure_struck_at_drift.py`
  -- different file, different module, nothing imports the other.
- Conclusion: the new `_aware` raise (`ValueError` on a naive timestamp) is
  reachable only when an operator runs
  `./.venv/bin/python scripts/measure_struck_at_drift.py` by hand. It is not
  on the boot path, the replay path, or the trading cycle. This matches the
  author's traced claim and is the exact class of near-miss named in the
  brief (a new raise escaping into `rebuild_portfolio` at boot) -- confirmed
  here **not** to apply to this change.

## 4. Live-ledger replay: `rebuild_portfolio` then `build()`

Copied `~/.trading-bot/tbot.sqlite3` **once**, source opened strictly
`mode=ro` via `sqlite3.connect(f"file:{path}?mode=ro", uri=True)`, backed up
into a throwaway copy inside the worktree (`_verify_tmp/tbot.sqlite3`) with
the sqlite3 backup API. `TBOT_DATA_DIR` / `TBOT_SQLITE_PATH` were pointed at
that copy only; the live path was never opened for write and no launchd
process was touched.

- `rebuild_portfolio(conn, 1000.0)` on the copy: **ok** -- replayed 50 fills,
  cash $934.51, 15 open positions, 3 cross-venue fills correctly refused
  (logged, not raised) per the existing reconciliation guard.
- `tbot.app.build(env=...)` against the same copy: **ok**, no traceback.
  Confirmed the module-level `_WEBULL_ARMED_AT_START` was `False` in this
  process (clean shell env, no `TBOT_ALLOW_WEBULL`), so `_live_broker`
  correctly declined and the engine fell through to the desk-halt guard
  ("DESK HALTED AT BOOT" -- the documented, intentional safe behaviour for a
  ledger holding real Webull lots replayed without venue credentials, not a
  failure). `build()` returned an `Application` with no exception.
- All `application._closers` were run, `conn` was closed, then the entire
  `_verify_tmp/` directory (including the ledger copy) was deleted.
- `git status --porcelain --ignored` after cleanup shows only the normal
  gitignored cache directories (`.pytest_cache`, `.ruff_cache`,
  `__pycache__`), nothing else -- the worktree is clean.

**Result: ok** on both `rebuild_portfolio` and `build()`.

## 5. Requirement zero -- does the guard ever refuse a legitimate call?

Covered directly by test 4/5 above (mutation C): a version of `_aware` that
refuses an *aware* timestamp fails
`test_an_aware_timestamp_still_converts_to_the_eastern_clock` and
`test_aware_chain_summary_rows_are_counted_as_before`, proving the shipped
guard does **not** do this -- it passes an aware timestamp through unchanged
and only raises on a genuinely naive one. Since this script touches no
trading decision (read-only re-derivation tool, not on the cycle or boot
path), "a legitimate trade refused" does not apply here at all; the closest
analogue -- a legitimate re-derivation refused -- was checked and is fine.

## Verdict

- ruff: clean.
- Full suite: 5,055 tests, 0 failures, 0 errors, 12 skipped -- matches the
  commit's claim.
- 6 new tests, all 6 mutation-proven (none decorative).
- Call path traced: the new raise is reachable only from a hand-run script,
  never from boot, replay, or the trading cycle.
- Ledger replay (`rebuild_portfolio` + `build()`) against a real copy of the
  live ledger: both ok, no traceback.
- Worktree left clean; ledger copy deleted.

**safe_to_merge: true**
