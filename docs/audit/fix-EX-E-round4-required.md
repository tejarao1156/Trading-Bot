# EX-E, round 4: what must be cleared (orchestrator)

Start from commit `3c5b007`. Read `docs/audit/fix-EX-E-verify.md` (round 3) in full. The code already meets the
round-3 list. Clear all of the following.

1. **B1 (the time-of-day decorative test).** Tag the `no_timestamp` row `"trading_session": "RTH"` in
   `test_the_bar_feed_went_quiet_and_the_trend_kept_voting`. Re-prove M2 with the wall clock pinned **outside**
   09:30-16:00 ET and **inside** it: it must fail both times. **No test in this group may depend on the time of
   day it runs.** Pin the clock or tag the fixtures in every one, and prove it by running the file with a pinned
   22:36 ET and a pinned 11:00 ET clock.
2. **N1.** A lone batch group whose `symbol` names **another** symbol is never read as this symbol's bars. Take
   `top[0]` only when its `symbol` is absent or blank; never mix sources. Test:
   `test_another_symbols_bars_were_read_as_this_symbols`.
3. **N2.**
   - (a) An ISO stamp that overflows in `astimezone` drops the row and never escapes `stock_bars`. Test:
     `test_an_overflowing_timestamp_escaped_the_bar_reader`.
   - (b) The docstring says a naive `now=` is a `ValueError` (CLAUDE.md §1).
4. **N3.** A non-finite open, high, low or close (`nan`, `inf`) drops the bar; it never becomes a fresh bar. Test:
   `test_a_nan_close_became_a_fresh_bar`.
5. **N4.** The untagged-bar fallback uses the exchange calendar (`market_calendar.session_for`), not the clock
   alone, so holidays and 13:00 closes are honoured (CLAUDE.md §1). Test:
   `test_an_untagged_bar_on_a_holiday_was_kept_as_regular_session`.
6. **N5 (trading-relevant).** A failure on the bars endpoint, 429 included, must not open the breaker that the
   option-chain snapshots and overlays use. One 429 on bars must not silence Webull prices for 900 s. Give the bars
   endpoint its own breaker, keyed per endpoint on the same reader, or its own rate budget, whichever is the smaller
   honest change. Test: `test_a_bar_rate_limit_silenced_the_option_chain`.

Then ruff and the full suite, counted from junit, with every mutation re-proven, including the pinned-clock runs.
