# DEF-2, round 2: what must be cleared (orchestrator)

Start from commit `45d6743`. Read `docs/audit/fix-DEF-2-verify.md` in full. Keep every test it proved genuine (17).

1. **N1: no test may depend on today's date (a time bomb).**
   - T7 compares the real wall clock with the unconfirmed 2026-10-02 deliveries entry. It turns the whole suite red
     from 2026-09-27 09:01 ET, which would block every merge gate.
   - The older earnings test has the same pattern and goes red 2026-10-07.
   - Rewrite **every** calendar-staleness test in this group's reach to take a **pinned clock**. Prove each alarm
     fires at the right lead time and stays silent before it.
   - The **runtime** alarm stays: it is a visible WARNING and health state, so stale is visibly stale. It is not a
     failing test.
   - Never fabricate `confirmed=True` to silence anything.
   - Test: `test_the_suite_went_red_on_a_calendar_date_not_a_code_change`. It scans the test files for these alarms
     and runs them under a clock pinned to 2026-09-28 and to 2026-10-08. Both runs must be green.
2. **N3: T2 is decorative.** Give `test_r10_still_rejects_a_genuine_kink_in_the_next_three_expiries` a context whose
   fallback cannot refuse (`front_iv=None`, or a candidate expiry more than a day past `asof`), so only the
   own-expiry path can refuse the kink. Prove it fails under M1, M1b and M10.
3. **N2: the calendar alarm must not masquerade as NO_CANDIDATE.** The code that fixes this (`_refusal_code`) is in
   app.py, which another group owns, so do **not** touch app.py. Make the alarm's emitted detail carry a distinct
   prefix that app.py can map later. Record the app.py follow-up in the commit message: map it to a
   `CALENDAR_STALE` code, not NO_CANDIDATE.
4. **N4, for the record:** `behind[:3]` counts curve entries, not distinct expiries. Make "the next three" mean
   three **distinct** expiries, with `test_duplicate_readings_for_one_expiry_counted_as_three_expiries`, so a future
   producer cannot change the rule silently.

Then ruff and the full suite, counted from junit, with every mutation re-proven.
