"""Session gating — the Phase 0 acceptance test.

These assertions are ground truth queried from the NYSE calendar, not from
memory. One of them corrects a note in an earlier draft: 2026-07-03 is a full
closure, not an early close.
"""
import datetime as dt

import pytest

from tbot.market_calendar import (
    ET,
    RejectReason,
    can_submit_order,
    expected_bar_count,
    is_trading_day,
    session_for,
)

# NYSE 2026 holidays, verified against pandas_market_calendars
HOLIDAYS_2026 = [
    dt.date(2026, 1, 1),   # New Year's Day
    dt.date(2026, 1, 19),  # MLK
    dt.date(2026, 2, 16),  # Presidents
    dt.date(2026, 4, 3),   # Good Friday
    dt.date(2026, 5, 25),  # Memorial
    dt.date(2026, 6, 19),  # Juneteenth
    dt.date(2026, 7, 3),   # Independence Day observed — a CLOSURE, not a half day
    dt.date(2026, 9, 7),   # Labor Day
    dt.date(2026, 11, 26), # Thanksgiving
    dt.date(2026, 12, 25), # Christmas
]

# The only two 13:00 ET early closes in 2026
EARLY_CLOSES_2026 = [dt.date(2026, 11, 27), dt.date(2026, 12, 24)]


@pytest.mark.parametrize("day", HOLIDAYS_2026)
def test_holidays_are_closed(day):
    """EC-03: an order on a holiday is rejected, never rolled forward."""
    assert not is_trading_day(day)
    assert session_for(day) is None
    ts = dt.datetime(day.year, day.month, day.day, 11, 0, tzinfo=ET)
    allowed, reason = can_submit_order(ts)
    assert not allowed
    assert reason == RejectReason.HOLIDAY


@pytest.mark.parametrize("day", EARLY_CLOSES_2026)
def test_early_closes_end_at_1300(day):
    """EC-02: session end comes from the calendar, not a constant."""
    session = session_for(day)
    assert session is not None
    assert session.is_early_close
    assert session.close.astimezone(ET).hour == 13
    assert session.close.astimezone(ET).minute == 0


def test_july_3_2026_is_a_holiday_not_an_early_close():
    """Regression: an earlier draft listed this as a 13:00 close. It is closed."""
    assert not is_trading_day(dt.date(2026, 7, 3))


def test_early_close_yields_42_bars_not_78():
    """EC-06: bar-count expectations derive from the calendar."""
    assert expected_bar_count(dt.date(2026, 11, 27)) == 42
    assert expected_bar_count(dt.date(2026, 12, 24)) == 42


def test_normal_day_yields_78_bars():
    assert expected_bar_count(dt.date(2026, 9, 3)) == 78


def test_closed_day_yields_zero_bars():
    assert expected_bar_count(dt.date(2026, 7, 3)) == 0
    assert expected_bar_count(dt.date(2026, 9, 5)) == 0  # Saturday


def test_order_at_one_tenth_second_before_close_is_accepted():
    """EC-01: 15:59:59.9 is inside the session."""
    ts = dt.datetime(2026, 9, 3, 15, 59, 59, 900_000, tzinfo=ET)
    allowed, reason = can_submit_order(ts)
    assert allowed, reason


def test_order_exactly_at_close_is_rejected():
    """EC-01: 16:00:00.000 cannot be matched."""
    ts = dt.datetime(2026, 9, 3, 16, 0, 0, tzinfo=ET)
    allowed, reason = can_submit_order(ts)
    assert not allowed
    assert reason == RejectReason.AFTER_CLOSE


def test_early_close_day_applies_the_same_logic_at_1300():
    before = dt.datetime(2026, 11, 27, 12, 59, 59, 900_000, tzinfo=ET)
    at = dt.datetime(2026, 11, 27, 13, 0, 0, tzinfo=ET)
    assert can_submit_order(before)[0]
    assert can_submit_order(at) == (False, RejectReason.AFTER_CLOSE)


def test_before_open_is_rejected():
    ts = dt.datetime(2026, 9, 3, 9, 29, 59, tzinfo=ET)
    assert can_submit_order(ts) == (False, RejectReason.BEFORE_OPEN)


def test_weekend_is_rejected_distinctly_from_holiday():
    ts = dt.datetime(2026, 9, 5, 11, 0, tzinfo=ET)  # Saturday
    assert can_submit_order(ts) == (False, RejectReason.WEEKEND)


def test_dst_spring_forward_keeps_0930_et_open():
    """EC-04: DST begins 2026-03-08. A fixed UTC offset breaks this."""
    friday_est = session_for(dt.date(2026, 3, 6))
    monday_edt = session_for(dt.date(2026, 3, 9))
    assert friday_est.open.astimezone(ET).hour == 9
    assert monday_edt.open.astimezone(ET).hour == 9
    # The UTC offsets differ across the transition, which is the whole point.
    assert friday_est.open.utcoffset() != monday_edt.open.utcoffset()


def test_dst_fall_back_keeps_0930_et_open():
    """EC-04: DST ends 2026-11-01."""
    before = session_for(dt.date(2026, 10, 30))
    after = session_for(dt.date(2026, 11, 2))
    assert before.open.astimezone(ET).hour == 9
    assert after.open.astimezone(ET).hour == 9
    assert before.open.utcoffset() != after.open.utcoffset()


def test_naive_timestamp_is_an_error_not_a_guess():
    """Guessing a timezone is how sessions end up an hour wrong."""
    with pytest.raises(ValueError):
        can_submit_order(dt.datetime(2026, 9, 3, 11, 0))


def test_utc_input_is_converted_correctly():
    """A UTC timestamp during the session must be accepted."""
    ts = dt.datetime(2026, 9, 3, 14, 30, tzinfo=dt.UTC)  # 10:30 ET (EDT)
    allowed, reason = can_submit_order(ts)
    assert allowed, reason


def test_2026_has_251_trading_days():
    from tbot.market_calendar import _schedule

    assert len(_schedule(2026)) == 251
