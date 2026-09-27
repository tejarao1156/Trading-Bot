# REST survivors[14] -- recheck, checker 2 of 2

**Finding** (BLIND-RUN-REST.json survivors[14], unit webull-2, W7#14, OPERATIONAL):
`WebullBroker._filled_at` passed an epoch parsed from the venue's `filled_time`
into `dt.datetime.fromtimestamp` unguarded. `'nan'` raised ValueError;
`'inf'` and `'1e30'` raised OverflowError. `'0'` produced a 1970 date, and
`schedule_for` then raised on it. `_poll` caught only BrokerError. The result
was that `reconcile` raised every cycle, and on the submit path the coid was in
neither `_unsettled` nor `_by_key`, so a second placement was possible.

**Verdict: does NOT reproduce on HEAD bdfe5db. It is closed and guarded.**

I did not rely on the planner's reason. Everything below was measured in my
own worktree at HEAD.

## Closing commit

`deaa04e` "Fix A3-2: the Webull adapter's unguarded fill time, silent place
failure, ..." (2026-09-23 03:07 -0500). It is an ancestor of HEAD. `git log -S`
on both the guard comment and `_EARLIEST_FEE_DATE` returns only this commit.
It added three independent layers:

1. `src/tbot/broker/webull.py` `_filled_at`, epoch branch: returns the fallback
   when `not math.isfinite(epoch) or epoch <= 0`, and wraps `fromtimestamp` in
   `except (ValueError, OverflowError, OSError)`, which also returns the fallback.
2. `_filled_at`: a fill whose market (Eastern) date is before
   `_EARLIEST_FEE_DATE`, or whose `market_date` raises, falls back to the
   engine clock. This means `schedule_for` is never asked about a date it has
   no schedule for.
3. `_poll`: a broad `except Exception` after `except BrokerError` returns None
   (one missing observation, logged at WARNING). No reader error can now
   escape through `submit`'s `finally`.

## Probe (temporary, now deleted)

The probe was `tests/test_zz_probe_rest14_2.py`. It ran 17 stamps through three
paths: the static `_filled_at`, `reconcile()` on a foreign FILLED history row,
and `submit()` on a PARTIAL_FILLED row followed by a retry (which asserts the
coid is in `_unsettled` and that `venue.placed == 1`).

The stamps were: nan, inf, -inf, **1e30**, 0, -0, 1e-9, NaN, Infinity, 1e308,
-1e30, 9e15, 0x10, "  0  ", 0.0, 9999-12-31T23:59:59+00:00 and
1970-01-01T00:00:00Z.

- On HEAD: all 51 probe cases pass. The existing guard file also passes: 19 of 19.
- With all three layers removed (the defect reinstated): every probe submit
  case fails, including `1e30`, `0` and `nan`. The probe therefore detects the
  defect. It is not a vacuous pass.

## Guard test and mutation check

Guard: `tests/test_a_fill_time_the_calendar_cannot_hold_escaped_submit_and_reconcile.py`

| mutation | named tests that fail |
|---|---|
| M1: drop the isfinite/<=0 check and the try around `fromtimestamp` | `..._stopped_reconcile[nan, inf, 1790094090000000]`, `test_an_unholdable_fill_time_falls_back_to_the_engines_clock` |
| M2: drop the `< _EARLIEST_FEE_DATE` check | `..._stopped_reconcile[0001-01-01..., 2025-01-01T02:00Z]`, `test_an_unholdable_fill_time_falls_back_to_the_engines_clock` |
| M3: drop `_poll`'s broad `except Exception` | `test_a_poll_that_could_not_read_the_row_raised_through_submits_finally` |
| M1+M2+M3 (the original defect) | `test_a_fill_time_the_calendar_cannot_hold_escaped_submit_and_the_retry_placed_again[0,-1,nan,inf,1790094090000000,0001-...,2025-01-01...]`, plus all of the above |

Each layer is killed by at least one named test, so the guard is real.

## Observations (not blocking)

- Under M1 alone, the submit double-place tests still pass, because layer 3
  absorbs the raise. The submit path is therefore protected twice. The
  reconcile path relies on layers 1 and 2 only, and each of those is
  independently guarded.
- `'1e30'`, the finding's own example, is not in the guard's `UNHOLDABLE` list.
  It takes the same code path (OverflowError from `fromtimestamp`) as `'inf'`,
  which is listed, and M1 kills the `inf` case. I consider this covered. Adding
  `'1e30'` to the list would make the finding's own example guarded verbatim.
- The live millisecond stamp `'1790014907276'` is still read as the venue's own
  time. This is asserted by `test_a_readable_venue_fill_time_is_still_the_venues_own`.

## Hygiene

- Every mutation was restored, and before these notes were written
  `git status` was clean.
- The probe and the backup were deleted.
- No order was placed or previewed, the live DB was not opened, the bot was not
  touched, and the full suite was not run.
- The notes were written into this worktree, because a direct write to the
  shared checkout's `docs/audit/` was refused by the worktree isolation.
