# EX-A, round 2: what must be cleared (orchestrator, 2026-09-24 21:48 ET)

Read the refusing verifier's notes in full: `docs/audit/fix-EX-A-verify.md`. Clear **all** of the following. Its m2-m5
are made **required** here: this file decides when a live position is sold.

1. **B1.** Each high-water-mark reading carries its quote age. Two identical stale readings must never move the HWM.
   Freezing only the sizing is not enough, because the polluted HWM survives the freeze. Rewrite
   `test_a_trail_ratcheted_on_a_phantom_high_from_a_delayed_book` so it feeds **repeated** stale prints, not one
   flash, and add `test_two_identical_stale_prints_moved_the_high_water_mark`.
2. **B2.** The TR-DON verdict persists as §3.3 says. Record the Donchian level at the first adverse edge since entry,
   and fire while the newest close stays beyond it. Withdraw only when the state recovers. Add
   `test_the_trend_exit_withdrew_while_the_close_was_still_below_the_level`.
3. **m1.** Rewrite the decorative `test_a_trend_verdict_supplied_with_the_mode_off_changed_nothing` so that it fails
   when `trend_mode` is ignored.
4. **m2.** Implement §1.3 in G-A. A desired stop at or above bid − 1 tick means exit now, never send. Make the TRAIL
   tests fail under the `<=`→`<` mutation. The test that carries the §1.3 name must test §1.3.
5. **m3.** Measure the spread freeze against the **mid** and correct the docstring. Add
   `test_a_wide_spread_did_not_freeze_the_trail_because_it_was_measured_against_the_high`.
6. **m4.** `trend_exit_fees_assumed` must come from `fees.py` exit fees, not the $15-46 round-trip spread figure.
   Keep the parameter so G-C can pass real exit fees. Add
   `test_the_trend_profit_check_counted_the_spread_twice`.
7. **m5.** A naive datetime into `update_high_water_mark` is an error (CLAUDE.md §1). Refuse it with a clear, typed
   result or a documented `ValueError`, consistently, and say which in the docstring so G-C can guard the call. Add
   `test_a_naive_stamp_moved_the_high_water_mark`.

Keep the 60,000-input switch-off equivalence (0 mismatches with every switch off). Re-run it and report it. Then
ruff and the full suite, counted from junit, with every mutation re-proven.
