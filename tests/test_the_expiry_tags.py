"""W3-CAL C3-2 (DATA-7): the monthly-expiry label, four pure functions, record only.

``tbot.market_calendar`` answers four questions about a date, from the exchange calendar and
never from a typed list of dates:

* ``is_monthly_opex(day)``: is this the day monthly options expire. The third Friday of the month,
  or the trading day before it when that Friday is closed (Fri 18 Jun 2027 is Juneteenth observed,
  so Thu 17 Jun 2027).
* ``is_quad_witching(day)``: a monthly-opex day in March, June, September or December.
* ``days_to_monthly_opex(day)``: CALENDAR days to the next monthly-opex day on or after ``day``.
* ``expiry_is_monthly(expiry)``: a contract's expiry date is a monthly-opex day. A weekly that
  expires on the Thursday before a closed Friday (Thu 25 Mar 2027, Thu 23 Dec 2027) is not.

Nothing decides on these labels: no stored column, no rule, no reader on the trading path
(``tests/test_the_expiry_tag_cannot_reach_the_live_desk.py``). The brief
(``docs/audit/research/calendar-refresh-2026-11-21.md`` section 3) measured n = 3 third Fridays
against a floor of 30: INSUFFICIENT. Expected dates come from the exchange calendar plus one
secondary page (macroption.com, read 21 Nov 2026); the official OCC and Cboe 2027 calendars were
not fetched.
"""

from __future__ import annotations

import ast
import calendar
import datetime as dt
import inspect
from pathlib import Path

import pytest

from tbot import market_calendar as mc
from tbot.market_calendar import (
    ET,
    days_to_monthly_opex,
    expiry_is_monthly,
    is_monthly_opex,
    is_quad_witching,
    is_trading_day,
)

TAGS = (is_monthly_opex, is_quad_witching, days_to_monthly_opex, expiry_is_monthly)
ROOT = Path(__file__).resolve().parents[1]


def _third_friday(year: int, month: int) -> dt.date:
    """Independent of the code under test: the third Friday by the calendar module."""
    fridays = [d for d in calendar.Calendar().itermonthdates(year, month)
               if d.month == month and d.weekday() == 4]
    return fridays[2]


def _tagged_days(year: int, month: int) -> list[dt.date]:
    """Every day of the month ``is_monthly_opex`` calls an expiry day."""
    last = calendar.monthrange(year, month)[1]
    return [dt.date(year, month, d) for d in range(1, last + 1)
            if is_monthly_opex(dt.date(year, month, d))]


# ----------------------------------------------------------------- the closed third Friday
def test_a_closed_third_friday_was_tagged_as_the_expiry():
    """Counting the third Friday and stopping there tags a day the exchange is shut. Fri 19 Jun
    2026 and Fri 18 Jun 2027 are Juneteenth and Juneteenth observed: options expire on the
    Thursday before."""
    for third_friday, thursday in ((dt.date(2026, 6, 19), dt.date(2026, 6, 18)),
                                   (dt.date(2027, 6, 18), dt.date(2027, 6, 17))):
        assert _third_friday(third_friday.year, 6) == third_friday
        assert not is_trading_day(third_friday), "the premise: that Friday is a closed day"
        assert is_trading_day(thursday)
        assert is_monthly_opex(thursday) is True, thursday
        assert is_monthly_opex(third_friday) is False, third_friday
        assert expiry_is_monthly(thursday) is True
        assert expiry_is_monthly(third_friday) is False
        assert _tagged_days(third_friday.year, 6) == [thursday]


def test_good_friday_as_the_third_friday_moved_the_expiry():
    """April 2022: the third Friday (15 Apr 2022) was Good Friday, so the monthly expiry was Thu
    14 Apr 2022. The module's calendar reaches 2022 (checked here, not assumed)."""
    good_friday = dt.date(2022, 4, 15)
    assert _third_friday(2022, 4) == good_friday
    assert not is_trading_day(good_friday)
    assert _tagged_days(2022, 4) == [dt.date(2022, 4, 14)]


# --------------------------------------------------------------------- no typed date list
def test_the_expiry_tag_used_a_hard_coded_list():
    """CLAUDE.md section 1: holidays come from the exchange calendar, never a hard-coded list. Two
    checks. Behaviour: in every month of 2026 to 2029 exactly one day is tagged; it is a trading
    day; it is the third Friday, or, when that Friday is closed, the trading day before it, and no
    other day is. Source: the four functions and their helpers hold no year-like integer and no
    collection of dates."""
    for year in range(2026, 2030):
        for month in range(1, 13):
            tagged = _tagged_days(year, month)
            assert len(tagged) == 1, (year, month, tagged)
            day = tagged[0]
            assert is_trading_day(day), day
            third = _third_friday(year, month)
            if is_trading_day(third):
                assert day == third, (year, month, day)
            else:
                before = third - dt.timedelta(days=1)
                while not is_trading_day(before):
                    before -= dt.timedelta(days=1)
                assert day == before, (year, month, day)
            assert day.weekday() in (3, 4), f"{day} is neither a Friday nor a Thursday"

    names = {f.__name__ for f in TAGS} | {"_monthly_opex_of", "_third_friday", "_eastern_date"}
    tree = ast.parse(inspect.getsource(mc))
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {f.name for f in funcs} == names, "a helper this test names has moved"
    for func in funcs:
        for node in ast.walk(func):
            if isinstance(node, ast.Constant) and isinstance(node.value, int) \
                    and not isinstance(node.value, bool):
                assert not 1990 <= node.value <= 2100, (
                    f"{func.name} holds the year-like literal {node.value}")
            if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and len(node.elts) >= 3:
                calls = [e for e in node.elts if isinstance(e, ast.Call)
                         and ast.unparse(e.func) in ("dt.date", "date", "datetime.date")]
                assert not calls, f"{func.name} holds a typed list of dates"


# ------------------------------------------------------------------------- quad witching
def test_quad_witching_followed_the_third_friday_instead_of_the_expiry_day():
    """Quad witching is the monthly-opex DAY of March, June, September and December. In June 2027
    that is Thu 17 Jun, not the closed third Friday."""
    assert is_quad_witching(dt.date(2027, 6, 17)) is True
    assert is_quad_witching(dt.date(2027, 6, 18)) is False
    assert is_quad_witching(dt.date(2026, 6, 18)) is True
    quad = [dt.date(2026, 12, 18), dt.date(2027, 3, 19), dt.date(2027, 6, 17),
            dt.date(2027, 9, 17), dt.date(2027, 12, 17)]
    for day in quad:
        assert is_quad_witching(day) is True, day
        assert is_monthly_opex(day) is True, day
    # A monthly expiry that is not in a quarter-end month is not quad witching.
    for day in (dt.date(2027, 1, 15), dt.date(2027, 2, 19), dt.date(2027, 4, 16),
                dt.date(2026, 11, 20), dt.date(2026, 10, 16)):
        assert is_monthly_opex(day) is True, day
        assert is_quad_witching(day) is False, day
    # Sweep: four a year, always a monthly expiry, always in 3, 6, 9 or 12.
    for year in range(2026, 2030):
        days = [d for m in range(1, 13) for d in _tagged_days(year, m) if is_quad_witching(d)]
        assert len(days) == 4 and sorted({d.month for d in days}) == [3, 6, 9, 12], days


def test_the_monthly_expiry_dates_of_the_brief_match_the_exchange_calendar():
    """The brief's table (exchange calendar plus one secondary page). Typed here on purpose: this
    pins the data the code must reproduce, and the code does not read this list."""
    expected = [dt.date(2026, 9, 18), dt.date(2026, 10, 16), dt.date(2026, 11, 20),
                dt.date(2026, 12, 18), dt.date(2027, 1, 15), dt.date(2027, 2, 19),
                dt.date(2027, 3, 19), dt.date(2027, 4, 16), dt.date(2027, 5, 21),
                dt.date(2027, 6, 17), dt.date(2027, 7, 16), dt.date(2027, 8, 20),
                dt.date(2027, 9, 17), dt.date(2027, 10, 15), dt.date(2027, 11, 19),
                dt.date(2027, 12, 17)]
    got = [d for y, m in ((2026, 9), (2026, 10), (2026, 11), (2026, 12), *[(2027, k) for k in range(1, 13)])
           for d in _tagged_days(y, m)]
    assert got == expected


# --------------------------------------------------------------------- a weekly is not a monthly
def test_a_weekly_before_a_holiday_was_called_a_monthly():
    """Fri 26 Mar 2027 (Good Friday) and Fri 24 Dec 2027 (Christmas observed) are closed, so the
    weeklies expire on the Thursday before. Those Thursdays are not the third Friday's day:
    treating 'the Thursday before a closed Friday' as the monthly expiry would label them."""
    for thursday, closed_friday in ((dt.date(2027, 3, 25), dt.date(2027, 3, 26)),
                                    (dt.date(2027, 12, 23), dt.date(2027, 12, 24))):
        assert not is_trading_day(closed_friday), "the premise: that Friday is closed"
        assert is_trading_day(thursday)
        assert expiry_is_monthly(thursday) is False, thursday
        assert is_monthly_opex(thursday) is False, thursday
        assert is_quad_witching(thursday) is False, thursday
    # Any ordinary weekly Friday, and a day that is not an expiry at all.
    assert expiry_is_monthly(dt.date(2027, 3, 12)) is False
    assert expiry_is_monthly(dt.date(2027, 3, 13)) is False        # a Saturday


# ------------------------------------------------------------------------ calendar day counts
def test_days_to_monthly_opex_counted_from_a_closed_day():
    """Calendar days to the next expiry day on or after the date, 0 on the day itself, from a
    closed day too: Sat 19 Dec 2026 is 27 days from Fri 15 Jan 2027, across the year end."""
    assert days_to_monthly_opex(dt.date(2026, 12, 19)) == 27
    assert dt.date(2026, 12, 19) + dt.timedelta(days=27) == dt.date(2027, 1, 15)
    assert days_to_monthly_opex(dt.date(2026, 12, 18)) == 0
    assert days_to_monthly_opex(dt.date(2027, 6, 17)) == 0
    assert days_to_monthly_opex(dt.date(2027, 1, 15)) == 0
    # The day after: the NEXT expiry day, not the one just passed.
    assert days_to_monthly_opex(dt.date(2027, 1, 16)) == 34      # to Fri 19 Feb 2027
    # The closed third Friday itself: the next one is July's.
    assert dt.date(2027, 6, 18) + dt.timedelta(days=28) == dt.date(2027, 7, 16)
    assert days_to_monthly_opex(dt.date(2027, 6, 18)) == 28
    # The day before an expiry that was moved to a Thursday.
    assert days_to_monthly_opex(dt.date(2027, 6, 16)) == 1
    # Calendar days, not trading days: Sat 2 Jan 2027 to Fri 15 Jan 2027 is 13 days (9 sessions).
    assert days_to_monthly_opex(dt.date(2027, 1, 2)) == 13
    # Sweep: every day of 2027 is within a month of an expiry and the answer always lands on one.
    day = dt.date(2027, 1, 1)
    while day <= dt.date(2027, 12, 31):
        n = days_to_monthly_opex(day)
        assert 0 <= n <= 36, (day, n)
        assert is_monthly_opex(day + dt.timedelta(days=n)), (day, n)
        if n:
            for k in range(n):
                assert not is_monthly_opex(day + dt.timedelta(days=k)), (day, k)
        day += dt.timedelta(days=7)


# --------------------------------------------------------------- dates, datetimes, no guessing
@pytest.mark.parametrize("fn", TAGS, ids=lambda f: f.__name__)
def test_the_expiry_tag_accepted_a_naive_datetime(fn):
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1). The three labels
    of a DAY read an aware datetime by its Eastern date and refuse a naive one (``ValueError``).
    ``expiry_is_monthly`` takes a DATE: a contract's expiry is a date, and it refuses every
    datetime, naive or aware, with ``TypeError`` (REVIEW R7; see the next test)."""
    error = TypeError if fn is expiry_is_monthly else ValueError
    with pytest.raises(error):
        fn(dt.datetime(2027, 6, 17, 12, 0))


def test_expiry_is_monthly_read_a_utc_midnight_datetime_as_the_day_before():
    """REVIEW R7. An expiry is a date. A datetime built at 00:00 UTC for Fri 18 Dec 2026 is 19:00
    ET on Thu 17 Dec: read by its Eastern date it names the day BEFORE the expiry and answers
    False for the very contract it describes. ``expiry_is_monthly`` therefore refuses any
    datetime (``TypeError``), aware or naive, and the caller passes ``quote.expiry``, a ``date``.
    The three labels of a day keep the Eastern rule, because a moment has an Eastern day."""
    expiry = dt.date(2026, 12, 18)
    assert expiry_is_monthly(expiry) is True
    midnight_utc = dt.datetime(2026, 12, 18, 0, 0, tzinfo=dt.UTC)
    assert midnight_utc.astimezone(ET).date() == dt.date(2026, 12, 17), (
        "the premise: 00:00 UTC is the evening before in New York")
    with pytest.raises(TypeError):
        expiry_is_monthly(midnight_utc)
    with pytest.raises(TypeError):
        expiry_is_monthly(dt.datetime(2026, 12, 18, 12, 0, tzinfo=ET))
    # A pandas Timestamp is a datetime too.
    import pandas as pd
    with pytest.raises(TypeError):
        expiry_is_monthly(pd.Timestamp("2026-12-18", tz="UTC"))
    # The day labels still read the Eastern date of a moment.
    assert is_monthly_opex(midnight_utc) is False and is_monthly_opex(expiry) is True


@pytest.mark.parametrize("fn", TAGS, ids=lambda f: f.__name__)
def test_the_expiry_tag_guessed_what_a_string_or_a_number_meant(fn):
    """The inputs are dates. A string or a number is not coerced."""
    for bad in ("2027-06-17", 20270617, None):
        with pytest.raises(TypeError):
            fn(bad)


def test_the_expiry_tag_read_the_utc_date_in_the_evening():
    """An aware datetime is read by its EASTERN date. 23:00 ET on Fri 18 Dec 2026 is already 19
    Dec in UTC (04:00Z), the date the tag would have used and called a Saturday."""
    evening = dt.datetime(2026, 12, 18, 23, 0, tzinfo=ET)
    in_utc = evening.astimezone(dt.UTC)
    assert in_utc.date() == dt.date(2026, 12, 19), "the premise: UTC has moved to the next day"
    assert is_monthly_opex(evening) is True
    assert is_monthly_opex(in_utc) is True
    assert is_quad_witching(in_utc) is True
    assert days_to_monthly_opex(in_utc) == 0
    # And the other way: 01:00Z on 18 Jun 2027 is 21:00 ET on Thu 17 Jun 2027.
    assert is_monthly_opex(dt.datetime(2027, 6, 18, 1, 0, tzinfo=dt.UTC)) is True


# ------------------------------------------------------------------------ record only
def test_the_expiry_tag_was_stored_in_a_column():
    """Record only means no stored column: the label is a pure function of the date, so a
    look-back recomputes it. A column named for it in the schema or the migrations would be a
    second copy that can disagree with the calendar."""
    for rel in ("src/tbot/storage/schema.sql", "src/tbot/storage/db.py"):
        text = (ROOT / rel).read_text(encoding="utf-8").lower()
        for needle in ("opex", "witching", "expiry_is_monthly", "monthly_expiry"):
            assert needle not in text, f"{rel} mentions {needle!r}"
