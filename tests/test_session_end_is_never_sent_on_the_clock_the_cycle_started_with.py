"""OPS-D1: "13 min to close" was true thirteen minutes earlier.

The session-end rule asks one question of the clock -- how long until 16:00 --
and the answer it got on 6 Oct 2026 was computed from 15:47:02, the instant the
cycle began. By the time the order was built the exchange was shut. The order
was placed at about 16:00:06, after the bell.

The sleep guard (``test_a_cycle_that_straddled_a_sleep_sends_no_order``) stops
that when the host *slept*. This file is the other half: a stall in which both
clocks keep running -- a hung call with no timeout, a swap storm, a VM pause
that resumes the monotonic clock -- leaves nothing hidden for the sleep guard to
find, and the cycle still holds a clock thirteen minutes old. The rule here is
that **the session is judged at the moment of sending**, on the cycle's clock
moved on by the real elapsed time, and never on the clock the cycle began with.

The elapsed time is added to the cycle's own clock rather than read off the
machine's calendar, so the rule means the same thing in production and in a
test that drives a 2026-10-06 session on whatever day the suite happens to run.
"""
import datetime as dt

from tbot.ops.hostclock import CycleWatch
from tests._host_sleep_support import (
    INCIDENT_START,
    FakeHost,
    SpyVenue,
    build_engine,
    held_quote,
    snapshot_at,
)


def _stalling_chain(host: FakeHost, seconds: float):
    """A chain fetch that hangs for ``seconds`` with the machine fully awake."""
    def fetch(now):
        host.run(seconds)
        return snapshot_at(now, held_quote())
    return fetch


def test_session_end_is_never_sent_on_the_clock_the_cycle_started_with():
    """The 6 Oct flatten, with the sleep taken out: both clocks ran.

    The cycle began at 15:47:02 and was held for 13 min 4 s by a stage that did
    not return. Its clock still says "13 min to close", the rule fires
    SESSION_END, and the wall clock at the moment of sending is 16:00:06.
    """
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(host, venue, at=INCIDENT_START,
                          fetch_chain=_stalling_chain(host, 13 * 60 + 4))
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert venue.sent == [], (
        f"a session-end flatten was sent after the bell: {venue.sent}")
    assert engine.portfolio.open_positions
    notes = [e for e in result.errors if e.startswith("stale_clock:")]
    assert len(notes) == 1, result.errors
    assert "16:00:06 ET" in notes[0], notes[0]
    assert "15:47:02 ET" in notes[0], notes[0]
    assert not any(e.startswith("host_sleep_gap:") for e in result.errors), (
        "the host did not sleep; the record must not say it did")


def test_a_flatten_that_is_still_inside_the_session_when_sent_goes_out():
    """The counter-case, which is the half that keeps this from being a way of
    never flattening: the same stall for three minutes ends at 15:50:02, ten
    minutes before the bell, and the exit is sent."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(host, venue, at=INCIDENT_START,
                          fetch_chain=_stalling_chain(host, 180.0))
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert len(venue.sent) == 1, f"the flatten was refused: {result.errors}"
    assert not engine.portfolio.open_positions
    assert not any(e.startswith(("stale_clock:", "host_sleep_gap:"))
                   for e in result.errors), result.errors


def test_the_cycles_clock_is_moved_on_by_elapsed_time_not_replaced_by_the_calendar():
    """The mechanism, in its smallest form.

    ``current()`` is the cycle's clock plus the wall time that has really
    passed. A test host that sits in 2026 and a cycle clock in September give
    September plus the elapsed seconds, not "now" -- which is what lets a
    replay or a test drive any date through the same guard.
    """
    cycle_now = dt.datetime(2026, 9, 3, 15, 47, 0, tzinfo=dt.UTC)
    host = FakeHost(INCIDENT_START)
    watch = CycleWatch(host, cycle_now, 20.0)

    assert watch.current() == cycle_now

    host.run(75.0)
    assert watch.current() == cycle_now + dt.timedelta(seconds=75)

    host.sleep(600.0)
    assert watch.current() == cycle_now + dt.timedelta(seconds=675)
    assert watch.elapsed()[0] > 20.0, "and the sleep is what is hidden"


def test_a_clock_that_went_backwards_does_not_move_the_cycles_clock_back():
    """An NTP step backwards must not make a closed session look open."""
    cycle_now = dt.datetime(2026, 10, 6, 16, 0, 30, tzinfo=dt.UTC)
    host = FakeHost(INCIDENT_START)
    watch = CycleWatch(host, cycle_now, 20.0)

    host.wall -= dt.timedelta(minutes=5)

    assert watch.current() == cycle_now
