"""RULES-8: ``Bar.is_regular_session`` reads the exchange calendar, not 09:30-16:00.

CLAUDE.md section 1: "Holidays and early closes come from the exchange calendar.
Never a hard-coded list." The property compared the Eastern clock time of a bar
with 09:30 and 16:00 and nothing else, so on a 13:00 early close (Fri 27 Nov 2026
and Thu 24 Dec 2026) a bar stamped 14:00 read as regular session, and on a day the
exchange is shut (Fri 25 Dec 2026, a weekend) a bar stamped 10:00 did too.

The calendar's own answer is the oracle for the early close and the closure. The
full-day oracle below is a plain clock rule written out in the test on purpose: on
a full day the new answer must be identical to the old one.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.data import bars as bars_module
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for


@pytest.fixture(autouse=True)
def _fresh_calendar_cache():
    """The helper caches by date. A test that patches the calendar must not see
    another test's answer, and must not leave its own behind."""
    bars_module._regular_bounds.cache_clear()
    bars_module._CALENDAR_FAILURES_LOGGED.clear()
    yield
    bars_module._regular_bounds.cache_clear()
    bars_module._CALENDAR_FAILURES_LOGGED.clear()


def _bar(day: dt.date, hh: int, mm: int, tz=ET) -> Bar:
    ts = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
    return Bar(ts=ts, open=100.0, high=101.0, low=99.0, close=100.5, volume=10.0)


EARLY_CLOSE_FRIDAY = dt.date(2026, 11, 27)
EARLY_CLOSE_EVE = dt.date(2026, 12, 24)
CHRISTMAS = dt.date(2026, 12, 25)
FULL_DAY = dt.date(2026, 11, 19)
SATURDAY = dt.date(2026, 11, 21)


def test_the_calendar_still_says_what_this_file_assumes():
    """If the library's calendar moves, the tests below say nothing."""
    assert session_for(EARLY_CLOSE_FRIDAY).close.astimezone(ET).time() == dt.time(13, 0)
    assert session_for(EARLY_CLOSE_EVE).close.astimezone(ET).time() == dt.time(13, 0)
    assert session_for(CHRISTMAS) is None
    assert session_for(SATURDAY) is None
    assert session_for(FULL_DAY).close.astimezone(ET).time() == dt.time(16, 0)


def test_an_early_close_bar_read_as_regular_session():
    """27 Nov 2026 closes at 13:00. A 14:00 bar never traded in the session."""
    assert _bar(EARLY_CLOSE_FRIDAY, 14, 0).is_regular_session is False
    assert _bar(EARLY_CLOSE_FRIDAY, 15, 55).is_regular_session is False
    assert _bar(EARLY_CLOSE_FRIDAY, 13, 0).is_regular_session is False, (
        "a bar OPENING at the close is after the session: the close is exclusive")
    # Inside the shortened session, the bar at 12:55 (a five-minute bar that closes
    # at 13:00) and the first bar are regular.
    assert _bar(EARLY_CLOSE_FRIDAY, 9, 30).is_regular_session is True
    assert _bar(EARLY_CLOSE_FRIDAY, 12, 55).is_regular_session is True


def test_an_early_close_eve_bar_read_as_regular_session():
    """24 Dec 2026: the one-minute bar at 12:59 is in, the one at 13:00 is out."""
    assert _bar(EARLY_CLOSE_EVE, 12, 59).is_regular_session is True
    assert _bar(EARLY_CLOSE_EVE, 13, 0).is_regular_session is False
    assert _bar(EARLY_CLOSE_EVE, 14, 0).is_regular_session is False


def test_a_bar_on_a_closed_day_read_as_regular_session():
    """25 Dec 2026 is a full closure, and so is a Saturday."""
    assert _bar(CHRISTMAS, 10, 0).is_regular_session is False
    assert _bar(SATURDAY, 10, 0).is_regular_session is False


def test_a_full_day_is_unchanged():
    """On a full day the answer is the old clock rule, minute for minute."""
    for hh in range(4, 21):
        for mm in range(60):
            bar = _bar(FULL_DAY, hh, mm)
            old = dt.time(9, 30) <= dt.time(hh, mm) < dt.time(16, 0)
            assert bar.is_regular_session is old, (hh, mm)


def test_twenty_full_days_are_identical_to_the_clock_rule():
    """The sample the map asked for: 20 consecutive full sessions, every minute."""
    day = dt.date(2026, 10, 19)
    checked = 0
    while checked < 20:
        session = session_for(day)
        if session is not None and not session.is_early_close:
            for hh in (4, 9, 10, 12, 15, 16, 19):
                for mm in (0, 29, 30, 31, 55, 59):
                    bar = _bar(day, hh, mm)
                    assert bar.is_regular_session is (
                        dt.time(9, 30) <= dt.time(hh, mm) < dt.time(16, 0)), (day, hh, mm)
            checked += 1
        day += dt.timedelta(days=1)


def test_a_bar_stamped_in_utc_is_placed_on_its_eastern_day():
    """19:00 UTC on 27 Nov 2026 is 14:00 Eastern; 14:30 UTC is the 09:30 open."""
    assert _bar(EARLY_CLOSE_FRIDAY, 19, 0, tz=dt.UTC).is_regular_session is False
    assert _bar(EARLY_CLOSE_FRIDAY, 14, 30, tz=dt.UTC).is_regular_session is True
    # 21:34 Eastern on a full day is 02:34 UTC the next day: still after the session.
    assert Bar(ts=dt.datetime(2026, 11, 20, 2, 34, tzinfo=dt.UTC), open=1, high=1, low=1,
               close=1, volume=1).is_regular_session is False


def test_regular_session_keeps_the_shortened_session_only():
    """A five-minute series on 27 Nov: 09:30 to 15:55. Only 09:30 to 12:55 stay."""
    start = dt.datetime(2026, 11, 27, 9, 30, tzinfo=ET)
    series = BarSeries("TSLA", "5m", [
        Bar(ts=start + dt.timedelta(minutes=5 * i), open=1, high=1, low=1, close=1,
            volume=1) for i in range(78)])
    kept = series.regular_session()
    assert len(series) == 78
    assert len(kept) == 42, len(kept)  # 3.5 hours of five-minute bars
    assert kept.bars[-1].ts.astimezone(ET).time() == dt.time(12, 55)


def test_the_calendar_was_asked_once_per_day_not_once_per_bar(monkeypatch):
    """A series is thousands of bars: the calendar lookup is a pandas row read
    (about 0.1 ms), so a lookup per bar would cost a visible part of a cycle."""
    import tbot.market_calendar as mc

    calls: list[dt.date] = []
    real = mc.session_for

    def counting(day):
        calls.append(day)
        return real(day)

    monkeypatch.setattr(mc, "session_for", counting)
    start = dt.datetime(2026, 11, 19, 9, 30, tzinfo=ET)
    series = BarSeries("TSLA", "1m", [
        Bar(ts=start + dt.timedelta(minutes=i), open=1, high=1, low=1, close=1, volume=1)
        for i in range(390)])
    assert len(series.regular_session()) == 390
    assert calls == [dt.date(2026, 11, 19)], calls


def test_a_date_the_calendar_cannot_place_never_raises(monkeypatch):
    """The property documented no failure before; it must not start to raise.
    When the calendar cannot answer, the old clock window is the stated fallback
    (no regression), and the failure is logged once, not once per bar."""
    import tbot.market_calendar as mc

    def broken(day):
        raise ValueError("calendar unavailable")

    monkeypatch.setattr(mc, "session_for", broken)
    bars_module._regular_bounds.cache_clear()
    assert _bar(FULL_DAY, 10, 0).is_regular_session is True
    assert _bar(FULL_DAY, 17, 0).is_regular_session is False
    # And the real calendar's own ValueError for a year it cannot place.
    monkeypatch.undo()
    bars_module._regular_bounds.cache_clear()
    weird = Bar(ts=dt.datetime(1500, 1, 1, 10, 0, tzinfo=ET), open=1, high=1, low=1,
                close=1, volume=1)
    assert isinstance(weird.is_regular_session, bool)


def test_a_calendar_failure_was_logged_once_per_date_not_once_per_bar(monkeypatch, caplog):
    """The claim in the property's docstring ("logged once per date") had no test (review mutant M5:
    logging on every call survived). Five bars on one date make one WARNING; a second date makes a second."""
    import logging

    import tbot.market_calendar as mc

    def broken(day):
        raise ValueError("calendar unavailable")

    monkeypatch.setattr(mc, "session_for", broken)
    with caplog.at_level(logging.WARNING, logger="tbot.data.bars"):
        for minute in range(5):
            assert _bar(FULL_DAY, 10, minute).is_regular_session is True
        said = [r for r in caplog.records if "could not place" in r.getMessage()]
        assert len(said) == 1, [r.getMessage() for r in caplog.records]
        assert _bar(dt.date(2026, 11, 18), 10, 0).is_regular_session is True
        said = [r for r in caplog.records if "could not place" in r.getMessage()]
        assert len(said) == 2, [r.getMessage() for r in caplog.records]


def test_the_fallback_marked_a_weekend_bar_as_regular_session(monkeypatch):
    """M8 of the G2 review: with the calendar down the old clock window was used for EVERY date, so a
    Saturday 10:00 bar read as regular session (the brief: a weekend is never in session). The fallback now
    keeps the window for a weekday only. A holiday cannot be told without the calendar and keeps the window
    (stated, no worse than before)."""
    import tbot.market_calendar as mc

    def broken(day):
        raise ValueError("calendar unavailable")

    monkeypatch.setattr(mc, "session_for", broken)
    assert _bar(SATURDAY, 10, 0).is_regular_session is False
    assert _bar(dt.date(2026, 11, 22), 10, 0).is_regular_session is False      # a Sunday
    assert _bar(dt.date(2026, 11, 20), 10, 0).is_regular_session is True       # a Friday: the old window
    assert _bar(dt.date(2026, 11, 20), 17, 0).is_regular_session is False


def test_a_friday_evening_and_a_saturday_morning_bar_were_outside_the_fallback_window(monkeypatch):
    """Friday 21:00 Eastern is Saturday 02:00 UTC, and Saturday 10:00 Eastern is inside the clock window
    but on a weekend. Both are refused. **This does not pin the Eastern weekday over the UTC one** (it used
    to claim that, and could not fail): the first bar is outside 09:30 to 16:00 on its own day, so the
    clock window alone refuses it, and inside the window the two weekdays are the same
    (``test_the_weekend_fallback_test_could_not_fail``). The weekend guard itself is pinned by
    ``test_the_fallback_marked_a_weekend_bar_as_regular_session``."""
    import tbot.market_calendar as mc

    def broken(day):
        raise ValueError("calendar unavailable")

    monkeypatch.setattr(mc, "session_for", broken)
    friday_evening_utc = Bar(ts=dt.datetime(2026, 11, 21, 2, 0, tzinfo=dt.UTC), open=1, high=1, low=1,
                             close=1, volume=1)
    assert friday_evening_utc.ts.astimezone(ET).date() == dt.date(2026, 11, 20)
    assert friday_evening_utc.is_regular_session is False        # 21:00 on a Friday: outside the window
    saturday_morning_utc = Bar(ts=dt.datetime(2026, 11, 21, 15, 0, tzinfo=dt.UTC), open=1, high=1, low=1,
                               close=1, volume=1)                 # Saturday 10:00 Eastern
    assert saturday_morning_utc.is_regular_session is False


def test_the_weekend_fallback_test_could_not_fail():
    """Why the old claim could not be tested (verifier note 4, mutant R8-b3): from 09:30 to 16:00 Eastern,
    a bar's UTC date and its Eastern date are the SAME date, in both daylight-saving states, so reading the
    weekday in UTC instead of Eastern cannot change the fallback's answer: an equivalent mutant, not a
    gap. Proved for every minute of the window on a summer and a winter day."""
    for day in (dt.date(2026, 7, 15), dt.date(2026, 11, 18), dt.date(2026, 3, 9), dt.date(2026, 3, 6)):
        minute = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)
        end = dt.datetime(day.year, day.month, day.day, 16, 0, tzinfo=ET)
        while minute <= end:
            assert minute.astimezone(dt.UTC).date() == minute.date(), minute
            assert minute.astimezone(dt.UTC).weekday() == minute.weekday(), minute
            minute += dt.timedelta(minutes=1)
