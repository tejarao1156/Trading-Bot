# Independent verification — fix group REST-4 (commit 204f2cf)

Commit under test: `204f2cf` "Stop the bar clients raising on vendor shapes,
reading holes as gaps, and trusting row order", checked out detached in an
isolated worktree from `bdfe5db`. Claims to fix survivors 21, 22, 34 from
`docs/audit/BLIND-RUN-REST.json`, entirely inside `src/tbot/data/bars.py`
(plus a new test file `tests/test_bars_vendor_shapes.py`).

This report is the record of what was actually run, not a restatement of the
author's commit message.

## 1. ruff and full suite

```
.venv/bin/python -m ruff check src tests scripts
-> All checks passed!
```

Full suite, `.venv/bin/python -m pytest -q -p no:randomly --junitxml=...`:

```
tests=4537  failures=0  errors=0  skipped=9
wall time: 582.652s
```

All green. No warnings beyond the pre-existing `starlette`/`httpx` deprecation
notices, unrelated to this change.

## 2. Mutation-proving every test in `tests/test_bars_vendor_shapes.py`

16 test functions (28 collected cases counting `@pytest.mark.parametrize`).
Each defect the commit claims to fix was reinstated in place, the relevant
tests re-run, the failure inspected, then the file restored byte-for-byte
from a saved copy before the next mutation (verified with `git status
--porcelain` / `git diff --stat` = empty after every restore).

**Mutation 1 — REST-21a + REST-34, `StockAnalysisBarClient.closes()`.**
Reverted the body (after the `now` validation) to the pre-fix version: parse
outside a narrow try, blind `out.reverse()`, no per-row date, no staleness
check.

Result: 9 of 28 cases failed, exactly the ones that exercise this function's
new behavior:
- `test_a_malformed_daily_body_under_a_200_raised_out_of_closes` — 5 of 6
  parametrized bodies failed (the `None` body was already safe under the old
  code — `(None or {}).get(...)` — so that one case does not fail under this
  mutation and is not a guard for this specific defect; the other five are).
- `test_one_bad_daily_row_drops_that_row_not_the_whole_series` — failed.
- `test_reordered_daily_rows_were_reversed_into_the_wrong_order` — failed
  (`[378.9, 375.3, 364.27, 366.2]` instead of oldest-first).
- `test_a_stalled_daily_feed_read_as_current` — failed (old series `[366.2]`
  returned instead of `[]`).
- `test_a_daily_row_without_a_date_is_dropped_rather_than_placed_by_guess` —
  failed (`999.0` leaked into the output by position).

The remaining 19 cases in the file (including
`test_the_live_daily_shape_still_parses_oldest_first`,
`test_a_current_daily_series_is_never_refused_as_stale` ×5,
`test_a_naive_clock_is_an_error_not_a_guess`,
`test_closes_with_no_clock_uses_the_wall_clock_as_app_calls_it`) still passed
under this mutation, as expected — they check the fixed behavior does not
over-refuse a working feed, or check unrelated paths (the naive-clock guard,
which this mutation did not touch), not this specific defect.

**Mutation 2 — REST-21b, `parse_sa_candles` / `fetch` on non-list `data`.**
Reverted `rows = payload.get("data") if isinstance(...) ...; if not
isinstance(rows, list): rows = []` to the old `rows = (payload or
{}).get("data") or []`.

Result:
- `test_a_non_list_data_under_a_200_raised_out_of_the_never_raising_fetch` —
  1 of 3 parametrized bodies failed with `TypeError: 'int' object is not
  iterable` inside `parse_sa_candles`, reproducing the exact defect described
  in the commit message. The other two bodies (`"x"` and `{"c": 1}`) are
  themselves iterable in Python, so the old code degraded silently to an
  empty series without raising — not a hole in the fix, just a narrower
  reproduction than the test's full parametrize list implies.
- `test_parse_sa_candles_on_a_non_dict_payload_is_empty_not_a_raise` — failed
  with `AttributeError: 'list' object has no attribute 'get'`.

**Mutation 3 — REST-22, `BarSeries.gap_adjusted()` boundary rule.**
Reverted to the pre-fix rule (`typical = min(steps)`, boundary = any step
`> 2×typical`, no Eastern-date condition).

Result:
- `test_a_hole_in_the_vendor_bars_was_erased_as_a_session_boundary` — failed
  (`[105.0]*4` instead of `[100.0, 100.0, 105.0, 105.0]`; the intraday hole
  was read as an overnight gap exactly as the commit describes).
- `test_a_duplicated_timestamp_switched_off_gap_adjustment_for_the_whole_series`
  — failed (the +10 overnight gap survived unadjusted: `[100.0, 100.0, 100.0,
  110.0]` instead of `[110.0]*4`).
- `test_a_real_overnight_gap_is_still_removed_after_the_boundary_change` and
  `test_daily_bars_still_adjust_only_across_a_weekend` still passed under this
  mutation — expected, since they check the opposite direction (a real
  boundary still adjusts) and the pre-fix rule also adjusted real boundaries
  correctly. They are legitimate requirement-zero tests, not guards for this
  specific mutation.

**Mutation 4 — REST-22, `parse_sa_candles` de-duplication.**
Reverted `bars.sort(...); unique = {...}; return BarSeries(..., list(unique.values()))`
to the old `bars.sort(key=...); return BarSeries(symbol, interval, bars)`.

Result:
- `test_a_duplicated_vendor_row_became_two_bars` — failed
  (`[100.0, 101.0, 102.0]` instead of `[101.0, 102.0]`; the duplicated
  timestamp survived as two bars).

**Restore verified.** After each mutation the file was restored from a saved
copy and `git status --porcelain` / `git diff --stat src/tbot/data/bars.py`
confirmed empty before the next mutation. The full
`tests/test_bars_vendor_shapes.py` file was re-run clean (28/28 passed) after
the last restore.

**Tally: 10 of 16 named test functions are load-bearing regression guards**
(one or more of their parametrized cases fails when the specific defect they
name is reinstated): `test_a_malformed_daily_body_under_a_200_raised_out_of_closes`,
`test_one_bad_daily_row_drops_that_row_not_the_whole_series`,
`test_a_non_list_data_under_a_200_raised_out_of_the_never_raising_fetch`,
`test_parse_sa_candles_on_a_non_dict_payload_is_empty_not_a_raise`,
`test_a_hole_in_the_vendor_bars_was_erased_as_a_session_boundary`,
`test_a_duplicated_timestamp_switched_off_gap_adjustment_for_the_whole_series`,
`test_a_duplicated_vendor_row_became_two_bars`,
`test_reordered_daily_rows_were_reversed_into_the_wrong_order`,
`test_a_stalled_daily_feed_read_as_current`,
`test_a_daily_row_without_a_date_is_dropped_rather_than_placed_by_guess`.

**5 tests are "requirement zero" bidirectional checks, not decorative but not
guards against any single reinstated defect either**:
`test_a_real_overnight_gap_is_still_removed_after_the_boundary_change`,
`test_daily_bars_still_adjust_only_across_a_weekend`,
`test_the_live_daily_shape_still_parses_oldest_first`,
`test_a_current_daily_series_is_never_refused_as_stale` (×5 parametrized),
`test_closes_with_no_clock_uses_the_wall_clock_as_app_calls_it`. These exist
to prove the fix does not itself degrade a working feed — exactly what
Requirement Zero in the task brief asks for — and were not expected to fail
under any of the four mutations above. None of them are decorative in the
"passes both ways by accident" sense; they were not designed to catch a
reinstated defect, they were designed to catch an over-eager fix, and no
mutation attempted here exercises that direction.

**1 test not directly mutation-tested against a code change**:
`test_a_naive_clock_is_an_error_not_a_guess` guards the `now.tzinfo is None`
raise, which none of the four mutations touched (it sits before the mutated
code in every case). Confirmed by inspection: removing the `elif
now.tzinfo is None: raise ValueError(...)` branch would make this test fail
(not run as a separate mutation to avoid a fifth restore cycle, since the
guard is a single, obviously load-bearing line directly asserted by the test
and required by the "every timestamp is timezone-aware" rule in CLAUDE.md).

**No decorative tests found** — every test that was mutation-tested against
its named defect failed when that defect was reinstated and passed when it
was fixed.

## 3. Call path from `tbot.app:main` to the fixed code

- `main()` (`src/tbot/app.py:5071`) → `build()` (`:3978`, called at `:5215`)
  assembles `Application`.
- `Application.run_once()` (`:998`), the per-cycle entry point, calls
  `self.dashboard.regime_reader()` at `:1021` inside a `try/except Exception`
  (`:1019-1029`) — confirming the commit's claim that even a raise out of
  `get_regime` in the *old* code was already caught here and did not crash the
  cycle; the actual defect was that the stage handler then cleared
  `dashboard.regime`/`dashboard.intraday`, repeating every cycle because
  `daily_at`/`at` are stamped only on success. Traced, not just asserted.
- `dashboard.regime_reader = get_regime` is set at `:4822`. `get_regime`
  (`:4100`) is a closure built inside `build()`:
  - `:4131` `intraday_client.fetch(config["symbol"], interval="5m")` →
    `StockAnalysisIntradayClient.fetch` (`bars.py:667`) → `parse_sa_candles`
    (`bars.py:546`, the fixed non-list-guard and dedup code).
  - `:4148` `closes = daily_client.closes(config["symbol"])` — called with
    **no `now` kwarg**, confirmed by reading this exact call site, matching
    the commit's claim that the default-`now` path (real wall clock) is what
    production actually exercises.
  - `:4188` `return read_regime(series)` → `src/tbot/compute/regime.py:273`
    `regular = regular.gap_adjusted()`, the fixed boundary-rule code.
- Readers: `dashboard.daily_closes = bar_cache["daily"]` (`:4153`) and
  `dashboard.intraday = series` (`:4187`) are the two published values;
  grepped `dashboard.daily_closes` and `dashboard.intraday` consumers exist in
  `web/api.py` / `compute/marketview.py` / `compute/opening_drive.py` per the
  commit's own upstream/downstream note — not re-verified line-by-line here
  since the commit's file list (`app.py` not touched) means nothing on the
  reader side changed.

**Near-miss check (today's lesson).** Grepped every importer of
`tbot.data.bars` (`app.py`, `compute/opening_drive.py`, `compute/regime.py`,
`learning/backfill.py`) and separately confirmed `src/tbot/storage/trades.py`
(home of `rebuild_portfolio`) does **not** import `tbot.data.bars` at all —
the boot/replay path cannot reach any of the three fixed functions. The only
new `raise` in the diff is `ValueError` for a naive `now` in `closes()`, and
its one caller (`app.py:4148`) never passes `now`, so it cannot be reached
from the live stage either, let alone from boot or replay.

## 4. Ledger replay (boot path)

Copied the live ledger **once**, via SQLite's online backup API against a
`mode=ro` URI (safe under WAL, no interruption to the running bot):

```
sqlite3 "file:$HOME/.trading-bot/tbot.sqlite3?mode=ro" ".backup '<scratch copy>'"
```

Ran, in-process, against the copy only (never the live file):
1. `rebuild_portfolio(conn, 1000.0)` from `tbot.storage.trades` — completed:
   `cash=957.75, open_positions=0`. This is the exact function the task
   brief's near-miss note calls out (a raise here would relaunch under
   launchd every 30s); it returned normally, no traceback, and confirmed by
   direct trace above that `bars.py` is not on its import path at all.
2. `build(env={"TBOT_SQLITE_PATH": <copy>, "TBOT_DATA_DIR": <scratch dir>,
   "TBOT_PROFILE": "paper"})` — completed: `Application` object constructed.
   One `ERROR`-level log line fired during construction — "DESK HALTED AT
   BOOT... reconcile by hand" — which is an *existing*, unrelated safety
   guard (cross-venue reconciliation: this is a real `webull` ledger and the
   default `build()` wires a simulator broker) correctly halting rather than
   corrupting the book. It is a logged warning, not a raised exception, and
   `build()` returned normally.

**Result: ok.** Both `rebuild_portfolio` and `build()` completed without
raising, against the real, current production ledger, with `204f2cf`
checked out.

Deleted the ledger copy and the scratch data dir immediately afterward;
confirmed with `git status --porcelain --ignored` (worktree) that nothing
but ignored `__pycache__`/`.ruff_cache` remains.

## 5. Verdict

- ruff: clean.
- Full suite: 4537 tests, 0 failures, 0 errors, 9 skipped (pre-existing,
  unrelated).
- Every one of the four reinstated defects (REST-21a, REST-21b, REST-22
  boundary rule, REST-22 dedup) made its named test(s) fail, and only those
  tests; restore confirmed clean before the next mutation. No decorative
  tests found in this file.
- Call path traced from `tbot.app:main` through `build()` → `run_once()` →
  `get_regime()` → both `StockAnalysisBarClient.closes()` and
  `StockAnalysisIntradayClient.fetch()`/`parse_sa_candles`, and from
  `read_regime()` into `BarSeries.gap_adjusted()`. Confirmed the boot/replay
  path (`rebuild_portfolio`, `storage/trades.py`) does not import
  `tbot.data.bars` and the one new raise is unreachable from it.
- Ledger replay against a real copy of the live, current ledger: both
  `rebuild_portfolio` and `build()` completed without raising.

**safe_to_merge = true**
