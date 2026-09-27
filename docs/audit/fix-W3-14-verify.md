# Independent verification: fix W3-14

Commit under review: `89f838d` ("Fix W3-14: the forecast band read overnight
gaps and printed coverage it never measured"), checked out detached in my own
worktree. Claims to fix BLIND-RUN-BCD-W3 survivors 35, 37, 45, all in
`src/tbot/compute/forecast.py`.

I did not read the author's report before running the code. Findings below
come from running ruff, the full suite, per-test mutation proving, a call-path
trace, and a live-ledger replay in my own worktree.

## 0. What changed

`src/tbot/compute/forecast.py`:
- `forecast_from_bars` now requires the bar rows to be timestamped `Bar`
  instances (else `None`, "unknown"), builds a `BarSeries`, prepares it as
  `regular_session().closed_only(now).gap_adjusted()` before differencing
  (was: raw closes over the whole window, gaps and forming/extended-hours bars
  included), and rescales with `interval_s` defaulting to the series' own
  spacing rather than treating a missing `interval_s` as "no rescale".
- `_k` / `band_for`: a horizon outside `HORIZONS` (5-60) or a nominal outside
  `NOMINALS` (0.80, 0.90) now returns `(None, None)` / `None` instead of
  silently clamping to an edge multiplier and printing that edge's measured
  coverage under the wrong label.
- New module constant `NOMINALS`.

`tests/test_the_forecast_band_read_gaps_and_borrowed_coverage.py`: 11 new
tests.

Survivor cross-check against `docs/audit/BLIND-RUN-BCD-W3.json` (read from the
main checkout, read-only): survivors 35, 37, 45 all reproduce the module,
trigger condition, and evidence the commit describes, and all three are
`final_severity: COSMETIC`, consistent with the commit's claim that no trading
decision reads the forecast.

## 1. ruff and full suite

`ruff check src tests scripts`: **All checks passed!** (clean, matches the
commit's claim).

Full suite, `--junitxml`, counted from the XML `<testsuite>` attributes, not a
summary line:
- **tests=4521, failures=0, errors=0, skipped=9** (time 617.9s).

This matches the commit message's own reported numbers exactly
(4521/0/0/9).

Machine was under heavy contention all night from many other parallel
verifier/build agents (load average ~6, dozens of concurrent pytest
processes visible in `ps`), so this run was slow (renice'd to background
priority by a resident script) but not itself informative about the fix.

## 2. Mutation-proving the 11 new tests

For every test, I reinstated the specific defect the commit's message says it
guards, ran only that test, confirmed it failed, then restored
`forecast.py` byte-for-byte from a pre-edit copy (verified with `diff` after
every restore) before moving to the next mutant. `app.py` was mutated and
restored the same way for the one test whose defect lives there.

| # | test | mutant reinstated | result |
|---|------|--------------------|--------|
| 1 | `test_an_overnight_gap_is_not_read_as_a_five_minute_move` | drop `.gap_adjusted()` | FAILED (guards) |
| 2 | `test_the_bar_still_forming_does_not_move_the_band` | drop `.closed_only(...)` | FAILED (guards) |
| 3 | `test_an_after_hours_print_does_not_move_the_band` | drop `.regular_session()` | FAILED (guards) |
| 4 | `test_a_forecast_needs_real_bars_and_says_unknown_otherwise` | restore raw-closes fallback for non-`Bar` rows | FAILED (guards) |
| 5 | `test_a_five_minute_series_is_rescaled_before_the_band_is_built` | drop the `one_minute_equivalent` rescale | FAILED (guards) |
| 6 | `test_an_unlabelled_series_is_rescaled_by_its_own_spacing_not_treated_as_one_minute` | treat missing `interval_s` as `60.0` instead of `series.interval_s()` | FAILED (guards) |
| 7 | `test_the_cycle_publishes_the_one_minute_equivalent_to_the_dashboard` | `app.py` run_once call site passes a hard-coded `interval_s=60.0` | FAILED (guards) |
| 8 | `test_a_horizon_beyond_the_fitted_range_borrows_no_coverage` | restore the old horizon clamp (drop the upper-bound check in `_k`) | FAILED (guards) |
| 9 | `test_an_unfitted_nominal_is_not_printed_over_a_fitted_band` | restore `idx = 0 if nominal <= 0.85 else 1` fall-through | FAILED (guards) |
| 10 | `test_a_one_minute_series_is_not_rescaled` | force a spurious rescale for sub-300s intervals | FAILED (guards) |
| 11 | `test_every_band_the_page_asks_for_is_still_served` | narrow the fitted-horizon bound (`<` instead of `<=` at 60) | FAILED (guards) |

**11 of 11 genuinely guard. 0 decorative.** Every named mutant reproduced
the exact symptom the commit describes (e.g. mutant 1 gives
`band.volatility == 0.000858` against the expected `0.000787`, matching the
commit's own measured ratio of 1.090).

After each mutation the file was restored and diffed clean against the
pre-mutation copy; final state of `forecast.py` and `app.py` in the worktree
matches the commit exactly (confirmed by `diff`, no residual edits).

Also ran `tests/test_forecast.py` (the pre-existing forecast test module)
standalone: 13 passed, unaffected by the change.

## 3. Call path trace, `tbot.app:main` to the fixed code

- `forecast_from_bars`: imported once at module load, `app.py:57`
  (`from tbot.compute.forecast import forecast_from_bars`) -- this import runs
  no code from the module beyond definitions. Its only call site is
  `app.py:1195`, inside `run_once`'s **dashboard block**, itself inside a
  `try/except Exception` (`app.py` ~1201-1202: "dashboard update failed;
  cycle unaffected"). It writes `self.dashboard.forecast`.
- `band_for`: imported at request time inside `web/api.py`'s `/api/forecast`
  handler (`api.py:3564`), called at `api.py:3574` in a loop over
  `HORIZONS x {0.80, 0.90}`; a `None` result is `continue`d, never raised
  through to the response.
- Neither function is imported or called by `storage/`, `engine/`, `risk/`,
  or `strategy/` (grepped; zero hits). `state.forecast`
  (`DashboardState.forecast`) is read only by `/api/forecast`, which backs
  the dashboard's forecast panel. **No trading decision reads it**, matching
  the commit's claim.
- `main` -> `build()` -> `rebuild_portfolio()` (in `storage/trades.py`, which
  never imports `tbot.compute.forecast`) is a completely separate path from
  the dashboard block above; the forecast fix cannot touch boot or replay.

## 4. Live-ledger replay

Per the safety rules: copied `~/.trading-bot/tbot.sqlite3` **once**, via
`sqlite3 ... ".backup"` against a `mode=ro` source URI, into my worktree's
scratch area (never inside the git worktree itself), as `tbot.sqlite3` under
a throwaway data dir.

- `rebuild_portfolio(conn, 100000.0)` directly: **OK**. Replayed 46 fills,
  cash $957.75, 0 open positions (a `no SUPABASE_DB_URL` info line and 3
  cross-venue-fill-skip errors were logged -- pre-existing reconciliation
  behavior unrelated to this fix, and the point of the guard is that it did
  **not** raise).
- `build({"TBOT_DATA_DIR": ..., "TBOT_DRY_RUN": "true"})` (full path
  including `rebuild_portfolio`): **OK**, no traceback. The desk correctly
  halted at boot (`DESK HALTED AT BOOT`) because the replayed book shows open
  lots at `webull` and no venue adapter was armed in this throwaway
  environment -- that is the existing 2026-09-22-incident guard behaving as
  designed, not a crash, and it is unrelated to `forecast.py`.
- `app.close()` returned cleanly.

**Replay result: ok.** The copied ledger file and its containing directory
were deleted immediately after the check; confirmed gone.

## 5. Requirement zero / near-miss check

Traced whether this commit introduces any new `raise` reachable from boot or
replay: it does not touch `storage/`, `rebuild_portfolio`, or any replay
path. The only new/changed control flow returns `None` (`band_for`, `_k`,
`forecast_from_bars`) or is guarded by `run_once`'s existing
`try/except Exception`. `BarSeries.closed_only`'s pre-existing `ValueError`
on a naive `now` is unchanged behavior, and the only caller of
`forecast_from_bars` (`app.py:1195`) passes no `now`, so it always gets the
aware wall clock.

`/api/forecast`'s `band is None: continue` (api.py:3576-3577) means the 8
`HORIZONS x {0.80, 0.90}` bands the page asks for are all still served with
their measured coverage -- confirmed directly by
`test_every_band_the_page_asks_for_is_still_served`, which is itself
mutation-proven (see row 11 above), not merely present.

## 6. Disk / workspace hygiene

`git status --porcelain --ignored` in my worktree shows only `__pycache__` /
`.pytest_cache` / `.ruff_cache` (all git-ignored); no stray tracked-file
changes. All scratch files (ledger copy, mutation scripts, junit XML) lived
under my scratchpad directory outside the worktree and were deleted.

## Verdict

- ruff: clean.
- Full suite: 4521 tests, 0 failures, 0 errors, 9 skipped.
- All 11 new tests are mutation-proven (11/11 genuinely guard, 0 decorative).
- Call path traced: dashboard-only, no trading path reads the forecast;
  boot/replay (`rebuild_portfolio`, `build()`) is untouched by this change.
- Live-ledger replay: ok (rebuild_portfolio direct and via build() both
  completed without raising; ledger copy deleted afterward).
- Workspace left clean (`git status --porcelain --ignored` shows only
  ignored cache dirs).

**safe_to_merge = true**
