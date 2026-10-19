"""CADENCE-GUARD: a gap is judged on the session minutes it cost, from the exchange calendar.

**The mistake this prevents.** The loop keeps cycling after the close, and the
bot is restarted every morning at 07:00 ET. Judged on the wall clock, Friday
16:05 to Monday 07:00 is 63 hours of "gap" and the guard would raise a lost
session every Monday; judged on a hard-coded 16:00 it would be wrong on the two
13:00 early closes of 2026 and on 3 July (a full closure, not the half day a
casual reading assumes). CLAUDE.md 1: holidays and early closes come from the
exchange calendar, never a list.

**What these pin.** ``observe`` measures a gap in *session seconds*
(``market_seconds_between``): a night, a weekend, a holiday and the hours after an
early close are not gaps; a stall that straddles the close is judged on the minutes
inside the session it cost; and the page's ``state`` is ``outside_session`` whenever
the exchange is shut.
"""
import datetime as dt

from tbot.market_calendar import ET
from tbot.ops.cadence import CadenceMonitor
from tests._cadence_support import fixed_power
from tests._host_sleep_support import FakeHost


def _monitor(start: dt.datetime):
    host = FakeHost(start)
    return host, CadenceMonitor({"cycle_seconds": 60}, clock=host, power=fixed_power("ac"))


def _et(y, m, d, hh, mm, ss=0):
    return dt.datetime(y, m, d, hh, mm, ss, tzinfo=ET)


def test_the_gap_was_judged_outside_the_session():
    """Friday's last cycle at 16:05 and Monday's first at 07:00: 63 hours, no session."""
    host, mon = _monitor(_et(2026, 10, 9, 16, 5))
    assert mon.observe(host()[0]) is None
    host.sleep(62 * 3600 + 55 * 60, awake_s=0.0)          # to Monday 07:00 ET
    assert host.wall.astimezone(ET).strftime("%a %H:%M") == "Mon 07:00"
    assert mon.observe(host()[0]) is None, "a weekend was recorded as a lost session"
    assert mon.ladder_state() == "ok"


def test_a_stall_that_straddles_the_close_is_judged_on_the_session_minutes_it_cost():
    """15:50 -> 16:40: fifty minutes of wall clock, ten of them inside the session."""
    host, mon = _monitor(_et(2026, 10, 14, 15, 50))
    mon.observe(host()[0])
    host.sleep(50 * 60, awake_s=0.0)
    gap = mon.observe(host()[0])
    assert gap is not None and gap.in_session_s == 600.0 and gap.wall_s == 3000.0
    assert gap.state == "asleep", "ten session minutes is a lost close, not a quiet evening"

    host2, mon2 = _monitor(_et(2026, 10, 14, 15, 58))
    mon2.observe(host2()[0])
    host2.sleep(50 * 60, awake_s=0.0)                     # only two session minutes
    gap2 = mon2.observe(host2()[0])
    assert gap2 is not None and gap2.in_session_s == 120.0 and gap2.state == "act"


def test_a_session_that_has_not_opened_yet_is_not_a_gap_in_the_morning():
    """Last cycle 09:00, next 09:31: one minute of session, which is ordinary."""
    host, mon = _monitor(_et(2026, 10, 14, 9, 0))
    mon.observe(host()[0])
    host.sleep(31 * 60, awake_s=0.0)
    assert mon.observe(host()[0]) is None
    assert mon.ladder_state() == "ok"


def test_the_third_of_july_is_a_closure_and_not_a_half_day():
    """3 Jul 2026 (Independence Day observed) is a full closure: a silence across it
    costs no session at all. A list that treated it as an early close would call
    the afternoon lost."""
    host, mon = _monitor(_et(2026, 7, 3, 10, 0))
    mon.observe(host()[0])
    host.sleep(3 * 3600, awake_s=0.0)
    assert mon.observe(host()[0]) is None
    assert mon.snapshot().state == "outside_session"


def test_an_early_close_ends_the_session_at_one_not_four():
    """27 Nov 2026 closes at 13:00: a gap from 12:55 to 15:00 cost five minutes."""
    host, mon = _monitor(_et(2026, 11, 27, 12, 55))
    mon.observe(host()[0])
    host.sleep(125 * 60, awake_s=0.0)
    gap = mon.observe(host()[0])
    assert gap is not None and gap.in_session_s == 300.0, gap
    assert gap.state == "asleep", "five session minutes lost at the close is not a quiet afternoon"


def test_the_page_says_outside_session_when_the_exchange_is_shut():
    host, mon = _monitor(_et(2026, 10, 14, 17, 0))
    mon.observe(host()[0])
    host.run(8 * 3600)                                    # nothing ran all evening
    snap = mon.snapshot()
    assert snap.state == "outside_session" and snap.in_session is False
    assert snap.message == "" and snap.entries_blocked is False


def test_an_open_gap_inside_the_session_is_judged_while_the_loop_is_still_silent():
    host, mon = _monitor(_et(2026, 10, 14, 10, 0))
    mon.observe(host()[0])
    host.run(400.0)
    snap = mon.snapshot()
    assert snap.state == "asleep" and snap.last_cycle_age_s == 400.0
    assert "has not run a cycle for 6 minutes" in snap.message


def test_a_long_absence_is_not_turned_into_a_sessions_worth_of_gap():
    """A process that was not running for more than ten days was not installed; the
    calendar helper returns the plain wall clock there and that must not be
    recorded as a gap."""
    start = _et(2026, 9, 1, 10, 0)
    host, mon = _monitor(start)
    mon.seed(start.astimezone(dt.UTC), None)
    host.wall = _et(2026, 10, 14, 10, 0).astimezone(dt.UTC)
    assert mon.observe(host()[0]) is None
