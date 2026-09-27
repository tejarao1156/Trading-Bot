# EX-E, round 3: what must be cleared (orchestrator)

Read the refusing verifier's notes in full: `docs/audit/fix-EX-E-verify.md`. **Start from commit `e34e6c2`**, the
round-2 fix, which cleared the missing-volume item. Clear all of the following.

**A real Webull response is now on record**, from the production data key's read-only probe at 2026-09-24
19:22 ET: `docs/audit/webull-stock-bars-1m-recorded-2026-09-24.json`. Copy it verbatim into a new test fixture
file. It is a measurement, not a guess, and it settles NB2.

1. **B1.** `stock_bars` must read the recorded shape `{result:[{symbol, result:[{time, open, high, low, close,
   volume, trading_session}]}]}`:
   - add `result` to both the group keys and the bar-list keys;
   - parse the ISO `time` (`2026-09-24T19:59:00.000+0000`) as aware UTC, keeping epoch-ms as the fallback;
   - numbers arrive as strings.

   Test: `test_the_published_batch_bar_shape_was_read_as_no_bars`. It feeds the recorded body verbatim and must
   yield the recorded bar count. Mutation-prove each of the three mismatches separately.
2. **The empty-series companion.** An empty or unparseable response must never read as fresh. Either `stock_bars`
   returns `None` when no row parses, or `missed_bars` on an empty series reads as maximally stale. Correct the
   docstring to match what the code does. Test: `test_an_empty_bar_response_read_as_fresh`. CLAUDE.md §7: stale
   is always visibly stale.
3. **NB1.** A missing open, high or low is `nan`, never `close`, and a real `0.0` is not treated as missing. Test:
   `test_a_missing_high_was_invented_from_the_close`.
4. **NB2, settled by measurement.** The recorded session ends with a bar stamped 19:59:00Z, which is 15:59 ET: the
   last minute of the session. So Webull stamps a bar at its **open**, minute-aligned. Keep `closed_only` on that
   convention, cite the recorded fixture in the docstring, and add
   `test_the_last_bar_of_the_session_was_stamped_at_its_close`, which fails if the convention is flipped.
5. **NB3.** Enforce the regular session from the data: keep only bars whose `trading_session` is `RTH`. A bar with
   no session field is kept only if it falls inside 09:30-16:00 ET on the exchange calendar. Test:
   `test_a_pre_market_bar_voted_in_the_trend`.
6. **Order.** The body is newest first. The series handed on must be oldest first, and a test must prove it.

Then ruff and the full suite, counted from junit, with every mutation re-proven. Make no Webull call yourself: the
recorded fixture replaces it.
