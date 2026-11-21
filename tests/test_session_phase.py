"""DATA-2: ``session_phase`` says which part of the exchange's day an instant falls in.

Each test is named after the mistake it catches. Every time here is written in Eastern time and
converted, so a test cannot pass by agreeing with a UTC reading of the same wall clock.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tbot.data import session_phase as sp
from tbot.data.session_phase import PHASES, session_phase

ET = ZoneInfo("America/New_York")


def at(y, mo, d, h, mi, s=0, us=0) -> dt.datetime:
    return dt.datetime(y, mo, d, h, mi, s, us, tzinfo=ET)


def test_the_phase_used_the_utc_date_in_the_evening():
    """CLAUDE.md section 1. Friday 20 Nov 19:30 Eastern is 00:30 UTC on Saturday: read on the UTC
    date it is a weekend, and a post-market book is called closed."""
    ts = at(2026, 11, 20, 19, 30)
    assert ts.astimezone(dt.UTC).date() == dt.date(2026, 11, 21)
    assert session_phase(ts) == "post"


def test_a_book_at_the_close_read_as_a_session_book():
    """The live case: snapshots stamped 16:00:00.860 and 16:00:00.973 held 495 and 479 contracts
    against 1,082 a second before. The close belongs to ``post``."""
    assert session_phase(at(2026, 11, 19, 15, 59, 59, 999_000)) == "session"
    assert session_phase(at(2026, 11, 19, 16, 0, 0, 0)) == "post"
    assert session_phase(at(2026, 11, 19, 16, 0, 0, 860_000)) == "post"


def test_the_open_belongs_to_the_session():
    assert session_phase(at(2026, 11, 20, 9, 29, 59, 999_999)) == "pre"
    assert session_phase(at(2026, 11, 20, 9, 30)) == "session"


def test_a_pre_market_book_at_half_past_seven_was_not_called_pre():
    """The 20 Nov 07:30 read ('hot 369/369 warm 120/120') is a pre-market book."""
    assert session_phase(at(2026, 11, 20, 7, 30, 55)) == "pre"


@pytest.mark.parametrize("hour, minute, expected", [
    (1, 11, "closed"),     # overnight on a trading day: the bot reads the chain, the market is shut
    (3, 59, "closed"),
    (4, 0, "pre"),         # the calendar's own pre-market start
    (19, 59, "post"),
    (20, 0, "closed"),     # the calendar's own post-market end
    (21, 15, "closed"),    # the 19 Nov book recorded at 21:15 with a vendor stamp of 16:00:00
])
def test_the_overnight_hours_were_called_pre_or_post(hour, minute, expected):
    assert session_phase(at(2026, 11, 19, hour, minute)) == expected


def test_a_half_day_was_given_a_four_oclock_close():
    """Friday 27 Nov 2026 closes at 13:00. The close, and the 17:00 end of the post-market, come
    from the calendar, not from a literal 16:00 and 20:00."""
    assert session_phase(at(2026, 11, 27, 12, 59)) == "session"
    assert session_phase(at(2026, 11, 27, 13, 0)) == "post"
    assert session_phase(at(2026, 11, 27, 16, 59)) == "post"
    assert session_phase(at(2026, 11, 27, 17, 0)) == "closed"


@pytest.mark.parametrize("day", [
    dt.date(2026, 11, 26),   # Thanksgiving
    dt.date(2026, 7, 3),     # a full closure, not the half day a casual reading assumes
    dt.date(2026, 11, 21),   # Saturday
    dt.date(2026, 11, 22),   # Sunday
])
def test_a_holiday_or_a_weekend_hour_was_called_a_trading_hour(day):
    for hour in (5, 10, 14, 18):
        assert session_phase(at(day.year, day.month, day.day, hour, 0)) == "closed"


def test_the_summer_offset_moved_the_open_by_an_hour():
    """In July the open is 13:30 UTC, in November 14:30 UTC. A fixed offset reads one of them an
    hour wrong."""
    assert session_phase(dt.datetime(2026, 7, 6, 13, 29, tzinfo=dt.UTC)) == "pre"
    assert session_phase(dt.datetime(2026, 7, 6, 13, 30, tzinfo=dt.UTC)) == "session"
    assert session_phase(dt.datetime(2026, 11, 20, 14, 29, tzinfo=dt.UTC)) == "pre"
    assert session_phase(dt.datetime(2026, 11, 20, 14, 30, tzinfo=dt.UTC)) == "session"


def test_a_utc_stamp_is_read_as_the_same_instant():
    assert session_phase(dt.datetime(2026, 11, 19, 21, 0, 0, 860_000, tzinfo=dt.UTC)) == "post"


@pytest.mark.parametrize("bad", [
    dt.datetime(2026, 11, 20, 10, 0),           # naive: a zone is never guessed
    "2026-11-20T10:00:00-05:00", None, 1_760_000_000, dt.date(2026, 11, 20),
])
def test_a_stamp_with_no_zone_was_read_as_utc_or_as_a_phase(bad):
    assert session_phase(bad) is None


def test_a_year_the_calendar_cannot_answer_raised_into_the_recorder(monkeypatch, caplog):
    """The recorder derives the phase inside the row it is about to write; an exception there
    would drop the history row. It is unknown instead, said once."""
    def boom(year):
        raise RuntimeError("no calendar")
    monkeypatch.setattr(sp, "_extended_schedule", boom)
    sp._warned.clear()
    assert session_phase(at(2026, 11, 20, 10, 0)) is None
    assert session_phase(at(2026, 11, 20, 10, 1)) is None
    assert sum("could not answer" in r.getMessage() for r in caplog.records) == 1


def test_every_word_it_can_return_is_in_the_published_list():
    seen = {session_phase(at(2026, 11, 20, h, 0)) for h in range(0, 24)}
    assert seen == set(PHASES)
