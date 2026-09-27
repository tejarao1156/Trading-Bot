# REST survivors[14] recheck, checker 1 of 2

**Verdict: does not reproduce on HEAD (bdfe5db). Closed by deaa04e. Guarded by a named test, and I mutation-checked that test.**

## The finding

BLIND-RUN-REST.json survivors[14] (unit webull-2, inner index 13, rest_from W7#14, OPERATIONAL, unhandled-exception).
`WebullBroker._filled_at` sent an epoch `filled_time` to `dt.datetime.fromtimestamp` with no guard.

- `"nan"` raised ValueError.
- `"inf"` and `"1e30"` raised OverflowError.
- `"0"` dated the fill 1970, and `schedule_for` then raised.

`_poll` caught only BrokerError, so the exception left `_cancel_and_confirm` inside `submit`'s finally. The coid was then in neither `_unsettled` nor `_by_key`, so the same decision could be placed twice. `reconcile` raised on every cycle while the row stayed in history.

The planner's reason (plan:REST, journal wf_c0c2a1fa-7a3) was "Fixed on HEAD: _filled_at rejects non-finite/non-positive epochs, catches fromtimestamp errors, falls back before the earliest fee schedule." I checked that claim myself before accepting it.

## What HEAD does

The code is in `src/tbot/broker/webull.py`.

- `_filled_at` (about lines 1831-1885):
  - rejects an epoch that is not finite or is `<= 0` (`not math.isfinite(epoch) or epoch <= 0`)
  - wraps `fromtimestamp` in `except (ValueError, OverflowError, OSError)`
  - wraps `market_date(parsed)` in `except (ValueError, OverflowError)`
  - returns the fallback when the Eastern date is earlier than `_EARLIEST_FEE_DATE = min(s.effective_from for s in SCHEDULES)` (line 284)
- `_poll` now ends with `except Exception` and returns None, so it cannot raise through `submit`'s finally.

The fix commit is `deaa04e`, "Fix A3-2: the Webull adapter's unguarded fill time, ...", dated 2026-09-23. It is an ancestor of HEAD. I found it with `git log -S'_EARLIEST_FEE_DATE'` and `git log -S'if not math.isfinite(epoch) or epoch <= 0'`, and both return only deaa04e.

## Probe: stamps beyond the ones the guard test lists (temporary file, now deleted)

The temporary file was `tests/test_probe_rest14_recheck.py`. It had three checks, each run once per stamp:

1. The static `_filled_at` must return the fallback.
2. For a PARTIAL_FILLED row, `submit` must raise BrokerError, the coid must be registered in `_unsettled`, and a retry must leave `len(venue.placed) == 1`.
3. `reconcile()` of a FILLED foreign row must return fills stamped with the engine clock.

Stamps: `1e30, -inf, Infinity, -nan, 1e400, 1e-300, -0, 1e11, 253402300800, 99999999999999999999, 0001-01-01T12:00:00-05:00, 2024-12-31T23:59:59-05:00, 1790094090000000000, "  nan  "`

On HEAD: 59 passed and 2 failed, with no exception from any path. The only failures were `test_static[1e11]` and `test_reconcile[1e11]`. That stamp is read as seconds and returns year 5138 without raising. It fails only my stricter "must fall back" assertion (see the residual below). For the same stamp, `submit` still registered the coid and placed once.

## Guarding test and mutation check

The guard is `tests/test_a_fill_time_the_calendar_cannot_hold_escaped_submit_and_reconcile.py`. It covers `0, -1, a microsecond epoch, nan, inf, 0001-01-01 ISO, 2025-01-01T02:00Z` (which is 2024-12-31 Eastern). Its tests:

- `test_a_fill_time_the_calendar_cannot_hold_escaped_submit_and_the_retry_placed_again`
- `test_a_fill_time_the_calendar_cannot_hold_stopped_reconcile`
- `test_a_readable_venue_fill_time_is_still_the_venues_own`
- `test_a_poll_that_could_not_read_the_row_raised_through_submits_finally`
- `test_an_unholdable_fill_time_falls_back_to_the_engines_clock`

All of them pass on HEAD.

**Mutation 1.** I put back the original `return dt.datetime.fromtimestamp(epoch, dt.UTC)` and removed the Eastern-date and earliest-fee-date checks. Results:

- `..._stopped_reconcile`: all 7 cases FAIL, with the exact exceptions the finding named:
  - `no fee schedule effective on 1969-12-31`
  - `year 58695 is out of range`
  - `Invalid value NaN`
  - `OverflowError: timestamp out of range`
  - `OverflowError: date value out of range` (the year-1 ISO stamp)
  - `no fee schedule effective on 2024-12-31`
- `..._retry_placed_again[0]`: FAILS with ValueError out of `submit -> _cancel_and_confirm -> _poll -> _fills_from_row -> schedule_for`.
- `..._venues_own` (3 cases): FAIL, because the `"0"` half of each case raises.
- `test_an_unholdable_fill_time_falls_back_to_the_engines_clock`: FAILS (`'0' -> 1970-01-01`).

**Mutation 2.** I removed only the `except Exception` block in `_poll`. `test_a_poll_that_could_not_read_the_row_raised_through_submits_finally` FAILS, because the ValueError escapes.

After both mutations I restored the source with `git checkout -- src/tbot/broker/webull.py` and deleted the probe. The worktree status is clean.

## Residual (not this finding, reported for a separate decision)

An epoch between 1e10 and 1e11, such as `"1e11"` or `"99999999999"`, is read as seconds and gives a fill dated years 2286 to 5138. It does not raise. `schedule_for` uses the latest schedule, and the fill is recorded with the venue's absurd future time instead of falling back. No such stamp has been seen live; the one live stamp is milliseconds, `1790014907276`. This is a data-honesty edge, not the unhandled-exception defect this finding describes. I have not graded its severity.

## Caveat

The test runs were slowed by dozens of concurrent pytest processes from other agents on this machine. One combined run under mutation, piped through grep, did not finish within 400s, and I killed it. I re-ran each test individually with its output written to a file, and every result above comes from those individual runs.
