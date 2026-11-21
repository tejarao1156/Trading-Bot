"""L1 of the G4 review (20 Nov 2026), named after the mistake: the council runs once a trading day on
the first pass after midnight Eastern (the live ``council_nightly.json`` was written 00:31:38 ET),
and it read "today" before today exists. ``price_action(today)`` found no row (the ledger holds
chain rows only from 07:30 to 16:03 ET), so its market line was empty on its normal run, and had
been since RUN-COUNCIL-NOW. The market context the council should carry is the LAST COMPLETED
regular session, from the exchange calendar, named by its date in the line. Never an empty line
when a session exists, and never the pre-open book of a day that has not opened.

A pass in the middle of a session (a "Run Council Now" click) reads the session before it: today's
is not complete.
"""
from __future__ import annotations

import datetime as dt

import pytest
from _jev_support import build_rig

from tbot.llm import shadow as llm_shadow
from tbot.llm.daily_review_inputs import last_completed_session_day
from tbot.market_calendar import ET
from tests.test_the_day_summary_read_the_premarket_book import DAYS, _fill


def _at(day: dt.date, hour: int, minute: int) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


FRI_20 = dt.date(2026, 11, 20)
THU_19 = dt.date(2026, 11, 19)
MON_23 = dt.date(2026, 11, 23)
TUE_24 = dt.date(2026, 11, 24)
WED_25 = dt.date(2026, 11, 25)
FRI_27 = dt.date(2026, 11, 27)      # the day after Thanksgiving: a 13:00 early close


@pytest.mark.parametrize("now, expected", [
    (_at(FRI_20, 0, 31), THU_19),            # the council's normal pass: before the open
    (_at(FRI_20, 8, 0), THU_19),             # a retry before the open
    (_at(FRI_20, 10, 57), THU_19),           # a click in the middle of the session
    (_at(FRI_20, 16, 0), FRI_20),            # the bell: the session is complete
    (_at(FRI_20, 20, 30), FRI_20),           # the evening of the same day
    (_at(dt.date(2026, 11, 21), 12, 0), FRI_20),     # a Saturday
    (_at(MON_23, 0, 31), FRI_20),            # a Monday: the Friday before
    (_at(TUE_24, 0, 31), MON_23),
    (_at(FRI_27, 0, 31), WED_25),            # after a holiday: Thursday is closed
    (_at(FRI_27, 8, 0), WED_25),
    (_at(FRI_27, 12, 30), WED_25),           # before the 13:00 early close
    (_at(FRI_27, 13, 10), FRI_27),           # after it
    (_at(dt.date(2026, 7, 6), 0, 31), dt.date(2026, 7, 2)),   # 3 Jul 2026 is a full closure
])
def test_the_council_had_no_market_line_before_the_open(now, expected):
    assert last_completed_session_day(now) == expected


def test_a_naive_clock_is_an_error_not_utc():
    with pytest.raises(ValueError):
        last_completed_session_day(dt.datetime(2026, 11, 20, 0, 31))


class _Row:
    strategy = "macd_rsi"
    key = "macd_rsi_rsi_low"
    current_value = 30.0
    proposed_value = 25.0
    trading_days_spanned = None
    independent_n = None


@pytest.mark.parametrize("now, expected", [
    (_at(FRI_20, 0, 31), THU_19), (_at(FRI_20, 8, 0), THU_19), (_at(MON_23, 0, 31), FRI_20),
    (_at(FRI_27, 0, 31), WED_25),
])
def test_the_council_asked_for_a_day_that_had_not_happened(monkeypatch, now, expected):
    """``_council_ask_panel`` hands ``_council_full_context`` the session to summarise, not today."""
    seen = []
    monkeypatch.setattr(llm_shadow.Shadow, "_council_full_context",
                        lambda self, row, day: seen.append(day) or ({}, None, None))
    monkeypatch.setattr(llm_shadow, "build_prompt", lambda *a, **k: None)
    shadow = llm_shadow.Shadow.__new__(llm_shadow.Shadow)
    shadow._council_ask_panel(panel=[], row=_Row(), now=now, day=llm_shadow.market_date_of(now))
    assert seen == [expected]


def test_the_market_line_names_the_session_it_describes(tmp_path, monkeypatch):
    day = THU_19
    rig = build_rig(tmp_path, monkeypatch, now=_at(FRI_20, 0, 31))
    _fill(rig.ledger_path, day)
    _summaries, line, _trend = rig.shadow._council_full_context(_Row(), day)
    spots = DAYS[day]
    assert line is not None, "the previous session has rows and the line was empty"
    assert "Thu 19 Nov" in line, line
    assert f"opened {spots['open']:.2f}" in line and f"closed {spots['close']:.2f}" in line
    assert "last completed" in line


def test_a_session_with_no_rows_gives_no_line_not_the_premarket_book(tmp_path, monkeypatch):
    """Friday's pre-open book exists (07:30); Thursday's session has no rows. The line is empty,
    never Friday's pre-open book."""
    rig = build_rig(tmp_path, monkeypatch, now=_at(FRI_20, 0, 31))
    _fill(rig.ledger_path, FRI_20)
    _s, line, _t = rig.shadow._council_full_context(_Row(), THU_19)
    assert line is None


def test_no_session_in_reach_gives_no_line(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=_at(FRI_20, 0, 31))
    _s, line, _t = rig.shadow._council_full_context(_Row(), None)
    assert line is None
