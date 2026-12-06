"""The MISSED CYCLES notice, when it cannot be dated (PG-P11, 20 Nov 2026).

`_gap_view` dates a closed gap by the Eastern market day of its end against the market day of the
reading. Its outermost `except` is the last line for a reading that cannot be dated at all (a naive
`now`, a gap stamp with no zone): the notice must still be shown, never hidden, and shown UNDATED
-- no "Wed 18 Nov" or "yesterday, Wed 18 Nov" in front of it, and no claim that it belongs to an
earlier day. The fall-back guessed: it said `is_today` False (an earlier day) and took the date
from `g.end.astimezone(ET)`, which for a stamp with no zone silently reads the machine's own zone
(CLAUDE.md section 1: a naive datetime is an error, not a default). Unknown is not false and not a
date: `is_today` and `date_et` are now `None` there.

Latent today: every stamp the monitor builds is aware. The review of 20 Nov (PG-P11) named it.
"""
from __future__ import annotations

import datetime as dt

import pytest

import tbot.ops.cadence as cadence
from tbot.market_calendar import ET
from tbot.ops.cadence import CadenceMonitor, Gap
from tests._cadence_support import fixed_power
from tests._host_sleep_support import FakeHost

CONFIG = {"symbol": "TSLA", "capital": 5000.0, "dry_run": True, "cycle_seconds": 60}


def et(y, mo, d, h=0, mi=0, s=0) -> dt.datetime:
    return dt.datetime(y, mo, d, h, mi, s, tzinfo=ET)


def _gap(start, end) -> Gap:
    return Gap(start=start, end=end, wall_s=(end - start).total_seconds(),
               in_session_s=108.6, state="late")


@pytest.fixture(autouse=True)
def _fresh_calendar_walk():
    cadence._previous_session_date.cache_clear()
    cadence._said.discard("gap-notice")
    yield
    cadence._previous_session_date.cache_clear()
    cadence._said.discard("gap-notice")


GOOD = _gap(et(2026, 11, 18, 15, 31, 38).astimezone(dt.UTC),
            et(2026, 11, 18, 15, 33, 26).astimezone(dt.UTC))


def _view(g: Gap, at: dt.datetime):
    return cadence._gap_view(g, at, None)


def test_an_undated_gap_showed_no_earlier_day_prefix(caplog):
    """A naive `now` cannot be dated: the gap is shown, with no day words, and does not claim to
    be from an earlier day."""
    naive_now = dt.datetime(2026, 11, 20, 10, 0)

    with caplog.at_level("ERROR", logger=cadence.log.name):
        view = _view(GOOD, naive_now)

    assert view is not None, "a gap that could not be dated was hidden"
    assert view.day_words is None and view.dated is False
    assert view.is_today is None, "an undated gap was called an earlier day"
    assert view.day == dt.date(2026, 11, 18), "the gap's own aware stamp still gives its date"
    assert any("could not be dated" in r.getMessage() for r in caplog.records), "not said"
    payload = CadenceMonitor._gap_json(GOOD, view)
    assert payload["is_today"] is None and payload["day_words"] is None
    assert payload["notice"].startswith("no cycle began from "), payload["notice"]
    assert payload["date_et"] == "2026-11-18"


def test_a_gap_stamp_with_no_zone_was_dated_by_the_machines_own_zone():
    """The fall-back read `g.end.astimezone(ET)`; on a naive stamp that is the host's zone."""
    naive_gap = _gap(dt.datetime(2026, 11, 18, 15, 31), dt.datetime(2026, 11, 18, 15, 33))

    view = _view(naive_gap, et(2026, 11, 19, 12, 0))

    assert view is not None
    assert view.day is None, "a stamp with no zone was given a date by guessing its zone"
    assert view.is_today is None and view.day_words is None
    assert CadenceMonitor._gap_json(naive_gap, view)["date_et"] is None


def test_a_dated_gap_still_carries_its_day_words():
    """Requirement zero: the ordinary path is unchanged. Yesterday's gap, read at 09:00, is
    dated and says so."""
    view = _view(GOOD, et(2026, 11, 19, 9, 0))
    assert view is not None
    assert view.is_today is False and view.day_words == "yesterday, Wed 18 Nov"
    assert view.day == dt.date(2026, 11, 18)
    same_day = _view(GOOD, et(2026, 11, 18, 15, 40))
    assert same_day is not None and same_day.is_today is True and same_day.day_words is None


def test_the_ordinary_snapshot_still_dates_the_gap():
    """Requirement zero, through the monitor's own snapshot: an aware reading is dated."""
    mon = CadenceMonitor(CONFIG, clock=FakeHost(et(2026, 11, 19, 9, 0)), power=fixed_power("ac"))
    mon.seed(None, [GOOD])

    snap = mon.snapshot(et(2026, 11, 19, 9, 0))

    assert snap.last_gap is not None and snap.last_gap["is_today"] is False
