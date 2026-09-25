"""DEF-2, round 2, N1: the calendar-staleness "goes red before it runs out"
alarms used to read `dt.datetime.now(ET)` against the REAL calendars
(`TSLA_SCHEDULE`, `MACRO_SCHEDULE`). That makes each one a timer wired
straight to the suite's own exit code rather than a test of a code change:
the deliveries alarm was due 2026-09-27 09:01 ET (three days after it was
written), and the earnings alarm 2026-10-07. From either moment the "full
suite green before merge" gate this repository runs before every fix group
merges would have failed for every group, whether or not what they touched
had anything to do with this calendar.

Round 2 rewrote all three alarms (deliveries, macro, earnings) to build a
synthetic schedule relative to a fixed, pinned `now`, so their proof is the
lead-time ARITHMETIC and never the wall clock or the real calendars' actual
dates. The runtime alarm -- `Engine.tick` calling `deliveries_coverage` and
`macro_schedule_coverage` every cycle, and R17 calling `earnings_coverage`
every cycle -- still watches the real calendars and is a visible WARNING in
`CycleResult.errors` and the dashboard. That is deliberate: CLAUDE.md's own
words for this trade-off are "It is not a failing test."

This test is the proof that the rewrite actually removed the wall-clock
read, not just moved it. It freezes `datetime.datetime.now` at the two
dates the round-2 review named -- 2026-09-28 (three days past when the
deliveries alarm was originally due) and 2026-10-08 (the day after the
earnings alarm was originally due) -- and runs the three alarm tests
directly under that frozen clock, with the real calendars still in place.

If any of them is still reading `dt.datetime.now()` internally -- the
mutant this test exists to catch -- it will see the real, now-exhausted
calendars through the frozen clock and go red exactly as the live suite
would have on those real dates. The pinned-clock fix must see neither,
because it no longer reads the wall clock at all.
"""
import datetime as dt
import importlib

from tbot.market_calendar import ET

# The three "goes red before it runs out" alarms this group's fix touched or
# rewrote. Named explicitly rather than pattern-matched across every test
# file, because a scan wide enough to catch a renamed alarm automatically is
# also wide enough to catch an unrelated test that merely mentions "red" or
# "runs_out" and fail for the wrong reason.
_ALARMS = (
    ("tests.test_deliveries_calendar_running_out_had_no_coverage_check",
     "test_the_deliveries_calendar_goes_red_before_it_runs_out"),
    ("tests.test_macro_schedule_running_out_had_no_coverage_check",
     "test_the_macro_calendar_goes_red_before_it_runs_out"),
    ("tests.test_earnings_calendar",
     "test_the_earnings_calendar_goes_red_before_r17_starts_refusing_everything"),
)

# The two dates the round-2 review named: three days past the deliveries
# alarm's original (wall-clock) trigger, and the day after the earnings
# alarm's.
_PINNED_DATES = (
    dt.datetime(2026, 9, 28, 9, 0, tzinfo=ET),
    dt.datetime(2026, 10, 8, 9, 0, tzinfo=ET),
)


def _frozen_datetime(moment: dt.datetime) -> type:
    """A `datetime.datetime` subclass whose `.now()` always answers
    `moment`, regardless of the real wall clock. Subclassing (rather than
    a bare stand-in) keeps every other classmethod and comparison working
    normally -- only `.now()` is overridden."""
    class _Frozen(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz) if tz is not None else moment
    return _Frozen


def test_the_suite_went_red_on_a_calendar_date_not_a_code_change(monkeypatch):
    alarm_fns = []
    for modname, funcname in _ALARMS:
        mod = importlib.import_module(modname)
        fn = getattr(mod, funcname, None)
        assert fn is not None, (
            f"{funcname} is missing from {modname} -- an alarm this test is "
            f"meant to guard was renamed or removed out of its reach")
        alarm_fns.append((modname, funcname, fn))

    for pinned in _PINNED_DATES:
        with monkeypatch.context() as mp:
            mp.setattr(dt, "datetime", _frozen_datetime(pinned))
            for _modname, _funcname, fn in alarm_fns:
                fn()  # AssertionError here fails this test, not just that one
