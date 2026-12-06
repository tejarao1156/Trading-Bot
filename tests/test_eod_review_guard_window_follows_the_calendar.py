"""W3-REVIEW R3-5 (21 Nov 2026), named after the mistake: the end-of-day review refused 09:20 to a typed 16:05 ET on
every trading day. On a 13:00 close (Fri 27 Nov 2026, Thu 24 Dec 2026) a run at 13:45, the time the operator set for a
13:00 close ("about 13:45 on a 13:00 close", 21 Nov 2026, 19:32:37 ET), was refused until 16:05.

CLAUDE.md section 1: holidays and early closes come from the exchange calendar, never from a typed time. The refusal now
ends five minutes after that day's own close.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er


def _at(day: dt.date, hour: int, minute: int) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ET)


EARLY = [dt.date(2026, 11, 27), dt.date(2026, 12, 24)]


@pytest.mark.parametrize("day", EARLY)
def test_a_thirteen_hundred_close_was_refused_until_the_sixteen_hundred_literal(day):
    session = session_for(day)
    assert session is not None and session.close.astimezone(ET).time() == dt.time(13, 0)
    assert er.refusal(_at(day, 13, 45)) is None, "13:45 on a 13:00 close is after the close and must be allowed"
    assert er.refusal(_at(day, 13, 5)) is None
    assert er.refusal(_at(day, 13, 4)), "inside the five minutes after the close is still refused"
    assert er.refusal(_at(day, 12, 0)), "market hours are refused"
    assert er.refusal(_at(day, 9, 20)) and er.refusal(_at(day, 9, 19)) is None


def test_a_normal_close_keeps_its_old_window():
    day = dt.date(2026, 11, 18)
    assert er.refusal(_at(day, 16, 4)) and er.refusal(_at(day, 16, 5)) is None
    assert er.refusal(_at(day, 9, 20)) and er.refusal(_at(day, 9, 19)) is None


def test_the_refusal_end_is_not_a_typed_time():
    """The module must not hold a 16:05 literal for the end of the window: the end comes from the calendar."""
    assert not hasattr(er, "GUARD_END"), "a typed end-of-window time survived"
    assert dt.timedelta(minutes=5) == er.GUARD_AFTER_CLOSE


def test_a_non_trading_day_is_never_refused():
    assert er.refusal(_at(dt.date(2026, 11, 26), 11, 0)) is None       # Thanksgiving
    assert er.refusal(_at(dt.date(2026, 11, 21), 11, 0)) is None       # a Saturday
