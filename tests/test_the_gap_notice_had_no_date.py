"""N1 (20 Nov 2026): the MISSED CYCLES notice showed yesterday's gap with no date.

**What happened (19 Nov 2026, 10:07 ET).** ``/api/status`` carried ``cadence.last_gap`` for
a gap of 18 Nov, 15:31 to 15:33 ET. The notice read "no cycle began from 15:31 to 15:33 ET",
with times only, so the page showed it as if it were today's; the rule that kept it was a
24-hour age (``GAP_NOTICE_S``), which on a normal day is most of the next session and, on a
Friday, ends on Saturday before Monday's session has run.

**The rule now (date and calendar, never an age).** ``day`` is the Eastern market date of the
gap's end (``tbot.compute.timeto.market_date``, never the UTC date: at 21:34 ET the UTC date
is already tomorrow) and ``today`` is the Eastern market date of the reading.

* ``day >= today``: shown, undated.
* ``day`` is the previous trading session (read from the exchange calendar, never "yesterday
  by weekday"): shown, dated, until 30 minutes after today's open, or for as long as today has
  no session.
* anything older: not shown (``host_gap`` keeps it).

A gap that starts and ends on different Eastern dates carries dated endpoints and no prefix.
An unreadable calendar shows the notice and says why once; it never hides a gap.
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
TAIL = ("exits and entries were not evaluated in that time, and nothing was watching any "
        "open position")


def et(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> dt.datetime:
    return dt.datetime(y, mo, d, h, mi, s, tzinfo=ET)


def _gap(start: dt.datetime, end: dt.datetime, in_session_s: float = 108.6) -> Gap:
    return Gap(start=start.astimezone(dt.UTC), end=end.astimezone(dt.UTC),
               wall_s=(end - start).total_seconds(), in_session_s=in_session_s, state="late")


def _monitor(*gaps: Gap) -> CadenceMonitor:
    mon = CadenceMonitor(CONFIG, clock=FakeHost(et(2026, 11, 19, 9, 0)),
                         power=fixed_power("ac"))
    mon.seed(None, list(gaps))
    return mon


# 18 Nov 2026, the gap the operator saw: 15:31:38 to 15:33:26 ET.
WED_GAP = _gap(et(2026, 11, 18, 15, 31, 38), et(2026, 11, 18, 15, 33, 26))
WED_TEXT = ("no cycle began from 15:31 to 15:33 ET (109 seconds of the session): " + TAIL)


@pytest.fixture(autouse=True)
def _fresh_calendar_walk():
    cadence._previous_session_date.cache_clear()
    yield
    cadence._previous_session_date.cache_clear()


def test_a_gap_from_yesterday_read_as_today():
    mon = _monitor(WED_GAP)

    same_day = mon.snapshot(et(2026, 11, 18, 15, 40)).last_gap
    assert same_day is not None
    assert same_day["notice"] == WED_TEXT, "a same-day gap must read exactly as before"
    assert same_day["is_today"] is True and same_day["day_words"] is None
    assert same_day["date_et"] == "2026-11-18"

    morning_after = mon.snapshot(et(2026, 11, 19, 9, 59, 59)).last_gap
    assert morning_after is not None
    assert morning_after["notice"] == "yesterday, Wed 18 Nov: " + WED_TEXT, (
        "yesterday's gap was shown with times only, so it read as today's")
    assert morning_after["is_today"] is False
    assert morning_after["date_et"] == "2026-11-18"
    assert morning_after["day_words"] == "yesterday, Wed 18 Nov"

    after_midnight = mon.snapshot(et(2026, 11, 19, 1, 0)).last_gap
    assert after_midnight is not None
    assert after_midnight["notice"].startswith(
        "yesterday, Wed 18 Nov: no cycle began from 15:31 to 15:33 ET")


def test_a_gap_from_the_last_session_outlived_the_morning_after():
    mon = _monitor(WED_GAP)
    assert mon.snapshot(et(2026, 11, 18, 15, 40)).last_gap is not None
    assert mon.snapshot(et(2026, 11, 19, 9, 59, 59)).last_gap is not None
    assert mon.snapshot(et(2026, 11, 19, 10, 0, 0)).last_gap is None, (
        "a gap from yesterday must leave the page 30 minutes into today's session")
    # the planned 21:30 restart reseeds the same gap from the store: still gone
    assert mon.snapshot(et(2026, 11, 19, 21, 30)).last_gap is None


def test_a_friday_gap_vanished_before_mondays_session_had_run():
    fri = _gap(et(2026, 11, 13, 15, 31, 38), et(2026, 11, 13, 15, 33, 26))
    mon = _monitor(fri)
    text = "no cycle began from 15:31 to 15:33 ET (109 seconds of the session): " + TAIL

    sat = mon.snapshot(et(2026, 11, 14, 16, 0)).last_gap
    assert sat is not None and sat["notice"] == "yesterday, Fri 13 Nov: " + text, (
        "the 24 h age rule had already hidden it on Saturday at 15:33")
    sun = mon.snapshot(et(2026, 11, 15, 12, 0)).last_gap
    assert sun is not None and sun["notice"] == "Fri 13 Nov: " + text
    mon_early = mon.snapshot(et(2026, 11, 16, 9, 59)).last_gap
    assert mon_early is not None and mon_early["notice"] == "Fri 13 Nov: " + text
    assert mon.snapshot(et(2026, 11, 16, 10, 0)).last_gap is None


def test_the_previous_session_was_read_as_the_previous_weekday():
    # Wed 25 Nov 2026; Thu 26 Nov is Thanksgiving, so Wed is the previous session of Fri 27.
    wed = _gap(et(2026, 11, 25, 14, 0, 0), et(2026, 11, 25, 14, 2, 0), 120.0)
    mon = _monitor(wed)
    shown = mon.snapshot(et(2026, 11, 27, 9, 0)).last_gap
    assert shown is not None and shown["day_words"] == "Wed 25 Nov", (
        "the previous trading session before Fri 27 Nov is Wed 25 Nov, not Thu 26 Nov")
    assert mon.snapshot(et(2026, 11, 27, 10, 0)).last_gap is None

    # A Tue 17 Nov gap, seeded after a restart, is not the previous session of Thu 19 Nov.
    tue = _gap(et(2026, 11, 17, 15, 0, 0), et(2026, 11, 17, 15, 2, 0), 120.0)
    assert _monitor(tue).snapshot(et(2026, 11, 19, 9, 0)).last_gap is None


def test_a_gap_closed_in_the_evening_was_dated_by_the_utc_day():
    # The gap ended Wed 21:34 ET; the UTC date is already Thu 19 Nov.
    evening = _gap(et(2026, 11, 18, 21, 30, 0), et(2026, 11, 18, 21, 34, 0), 0.0)
    assert evening.end.date() == dt.date(2026, 11, 19), "the fixture must straddle the UTC day"
    mon = _monitor(evening)
    got = mon.snapshot(et(2026, 11, 18, 22, 0)).last_gap
    assert got is not None
    assert got["is_today"] is True and got["date_et"] == "2026-11-18"
    assert "yesterday" not in got["notice"], "the UTC date made a same-evening gap yesterday's"
    assert got["notice"].startswith("no cycle began from 21:30 to 21:34 ET")


def test_a_gap_that_spans_two_days_showed_two_times_with_no_dates():
    host = FakeHost(et(2026, 11, 18, 15, 58))
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("ac"))
    mon.observe(host()[0])                                  # 15:58 Wed
    host.sleep(17.5 * 3600 + 3 * 60, awake_s=1.0)           # 09:31 Thu
    closed = mon.observe(host()[0])
    assert closed is not None, "the 3.5 session minutes must be recorded as a gap"
    got = mon.snapshot(et(2026, 11, 19, 9, 45)).last_gap
    assert got is not None
    assert "from Wed 18 Nov 15:58 to Thu 19 Nov 09:31 ET" in got["notice"], got["notice"]
    assert not got["notice"].startswith("yesterday"), "dated endpoints carry no prefix"
    assert got["is_today"] is True and got["day_words"] is None


def test_a_seeded_old_gap_came_back_after_a_restart():
    tue = _gap(et(2026, 11, 17, 15, 0, 0), et(2026, 11, 17, 15, 2, 0), 120.0)
    mon = CadenceMonitor(CONFIG, clock=FakeHost(et(2026, 11, 19, 9, 0)),
                         power=fixed_power("ac"))
    mon.seed(prior_cycle=None, recent_gaps=[tue])
    assert mon.snapshot(et(2026, 11, 19, 9, 0)).last_gap is None


def test_a_calendar_failure_hid_the_gap(monkeypatch, caplog):
    real = cadence.session_for
    today = dt.date(2026, 11, 19)

    def flaky(day: dt.date):
        if day != today:
            raise RuntimeError("calendar offline")
        return real(day)

    monkeypatch.setattr(cadence, "session_for", flaky)
    cadence._said.discard("gap-notice")
    mon = _monitor(WED_GAP)
    with caplog.at_level("ERROR", logger=cadence.log.name):
        got = mon.snapshot(et(2026, 11, 19, 12, 0)).last_gap
    assert got is not None, "an unreadable calendar hid a gap"
    assert "no cycle began from 15:31 to 15:33 ET" in got["notice"]
    assert any("missed-cycles" in r.getMessage() and r.levelname == "ERROR"
               for r in caplog.records), (
        "the calendar failure was not said")


def test_a_weekend_restart_gap_was_hidden_before_any_session_had_run():
    """A gap closed on a Saturday (Friday's last minutes, then a restart) is the previous
    thing that happened; no session has run on Sunday, so Sunday still shows it, dated."""
    sat = _gap(et(2026, 11, 13, 15, 58), et(2026, 11, 14, 10, 0), 120.0)
    mon = _monitor(sat)
    on_sun = mon.snapshot(et(2026, 11, 15, 12, 0)).last_gap
    assert on_sun is not None and "Fri 13 Nov 15:58 to Sat 14 Nov 10:00 ET" in on_sun["notice"]
    assert mon.snapshot(et(2026, 11, 16, 10, 0)).last_gap is None


def test_a_gap_across_two_days_was_worded_with_times_only_in_the_banner():
    """P7: while the state is ``asleep`` or ``late`` the page draws ``cad.message``, not
    ``last_gap.notice``, so the dated wording never reached the page for the first three cycles
    after the gap: '(15:58 to 09:31 ET)' read as one afternoon."""
    host = FakeHost(et(2026, 11, 18, 15, 58))
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("ac"))
    mon.observe(host()[0])                                  # 15:58 Wed
    host.sleep(17.5 * 3600 + 3 * 60, awake_s=1.0)           # 09:31 Thu
    mon.observe(host()[0])
    snap = mon.snapshot(et(2026, 11, 19, 9, 31, 30))
    assert snap.state == "asleep" and snap.message, snap
    assert "(Wed 18 Nov 15:58 to Thu 19 Nov 09:31 ET)" in snap.message, snap.message
    assert "the bot ran again at Thu 19 Nov 09:31 ET" in snap.message, snap.message


def test_a_same_day_gap_kept_the_times_only_banner():
    host = FakeHost(et(2026, 11, 19, 10, 4))
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("ac"))
    mon.observe(host()[0])
    host.sleep(41 * 60, awake_s=1.0)
    mon.observe(host()[0])
    snap = mon.snapshot(host()[0])
    assert "(10:04 to 10:45 ET)" in snap.message and "the bot ran again at 10:45 ET" in snap.message
    assert "Nov" not in snap.message


def test_a_gap_keeps_its_message_for_the_log_line():
    """``Gap.message()`` with its default arguments is what the WARNING and the cycle record
    use: it stays time-only."""
    assert WED_GAP.message() == "no cycle began from 15:31 to 15:33 ET (109 seconds of the session)"


def test_the_local_market_day_is_the_market_date_of_timeto():
    """``cadence`` may not import ``tbot.compute.timeto`` (the guard's own import pin), so it
    holds a copy of ``market_date``. The copy must never drift: an evening instant is the
    case that goes wrong with the UTC date."""
    from tbot.compute.timeto import market_date

    for when in (et(2026, 11, 18, 21, 34), et(2026, 11, 18, 0, 5), et(2026, 11, 19, 9, 30),
                 et(2026, 3, 8, 23, 59), et(2026, 11, 1, 1, 30)):
        assert cadence._market_day(when) == market_date(when)
        assert cadence._market_day(when.astimezone(dt.UTC)) == market_date(when)
    with pytest.raises(ValueError):
        cadence._market_day(dt.datetime(2026, 11, 18, 21, 34))
