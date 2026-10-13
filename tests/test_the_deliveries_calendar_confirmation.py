"""CAL-52: a delivered release left the deliveries calendar stale for ever.

Tesla reported Q3 2026 deliveries (486,532) on Friday 2 October 2026. The
hand-kept entry ``Q3 2026 deliveries`` was never marked ``confirmed``, so from
09:01 ET the deliveries coverage said ``CALENDAR_STALE: ... was pencilled in for
2026-10-02 and never confirmed, and that date has passed``, and the engine
recorded it as a cycle error every cycle (about 1,440 rows a day) for an event
that had happened and was on the record.

The four things the repository's rules ask a feature to name:

* writer   -- the hand-kept ``TSLA_SCHEDULE`` entry in ``tbot.data.events``,
              edited by a person who has read the company's own release;
* reader   -- R17 (reads the earnings half only), ``Engine.tick`` (reads the
              deliveries half and records the gap as a cycle error) and the
              Known-ahead panel (``/api/news``);
* restart  -- the file is the source of truth, so nothing is lost or reloaded;
* venue    -- not per venue: a calendar of company events.

Every test pins ``now``; none reads the wall clock (see
``test_calendar_alarms_do_not_depend_on_the_wall_clock``).
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.data.events import (
    TSLA_SCHEDULE,
    deliveries_coverage,
    earnings_coverage,
    is_in_event_window,
)
from tbot.market_calendar import ET
from tbot.risk.rules import r17_no_premium_across_earnings
from tests.test_risk_rules import ctx, quote, single_leg

DELIVERIES = next(e for e in TSLA_SCHEDULE if e.name == "Q3 2026 deliveries")
EARNINGS = next(e for e in TSLA_SCHEDULE if e.name == "Q3 2026 earnings")
STALE = "CALENDAR_STALE: "


def _et(month: int, day: int, hh: int, mm: int, ss: int = 0, *,
        year: int = 2026) -> dt.datetime:
    return dt.datetime(year, month, day, hh, mm, ss, tzinfo=ET)


def test_a_delivered_release_left_the_calendar_stale_for_ever():
    """The release is out and on the record; the calendar must stop alarming.

    From the minute of the release until the next entry's own date the
    deliveries coverage is clean: no gap sentence, no ``CALENDAR_STALE``, and
    the engine therefore has no cycle error to record.
    """
    assert DELIVERIES.confirmed, (
        "Q3 2026 deliveries was released on 2026-10-02 (8-K accepted 09:04:26 ET) "
        "and the entry is still unconfirmed, so the deliveries coverage reports "
        "CALENDAR_STALE every cycle for an event that has happened")

    for now in (_et(10, 2, 9, 1, 1), _et(10, 2, 10, 0), _et(10, 2, 16, 0),
                _et(10, 5, 9, 30), _et(10, 21, 9, 30), _et(12, 1, 9, 30)):
        coverage = deliveries_coverage(now, quiet=True)
        assert coverage.covered, (
            f"{now:%a %d %b %H:%M} ET: deliveries calendar reports "
            f"{coverage.gap!r}")
        assert coverage.gap == ""
        assert coverage.event is not None and coverage.event.when > now, (
            "a confirmed lapsed entry is stepped over; the next one answers")


def test_the_confirmation_cites_the_filing_it_was_read_from():
    """Provenance travels with the entry, and says which kind it is.

    The primary record is the 8-K that Tesla filed with the SEC on the day. The
    Tesla IR page returned HTTP 403 to a neutral fetch, so the release minute on
    IR was not read; the source must say that rather than imply it was.
    """
    source = DELIVERIES.source
    assert "0001628280-26-064366" in source, "the accession number is the record"
    assert "sec.gov" in source
    assert "09:04:26" in source, "the filing's own acceptance time, in ET"
    assert "not read" in source or "could not" in source, (
        "the IR page was unreadable; the entry must not imply it was read")


def test_a_lapsed_unconfirmed_entry_still_raised_the_alarm():
    """The alarm this fix must not disarm.

    A date nobody read off an announcement is a guess, and once it has passed
    the calendar cannot tell whether the real release is behind or ahead of it.
    That stays a ``CALENDAR_STALE`` for deliveries, and for earnings, and it
    still will not be stepped over by a confirmed entry that happens to follow.
    """
    unconfirmed = dataclasses.replace(DELIVERIES, confirmed=False)
    later_confirmed = dataclasses.replace(
        next(e for e in TSLA_SCHEDULE if e.name == "Q4 2026 deliveries"),
        confirmed=True)
    after_the_date = _et(10, 2, 10, 0)

    alone = deliveries_coverage(after_the_date, [unconfirmed], quiet=True)
    assert not alone.covered
    assert alone.gap.startswith(STALE)
    assert "Q3 2026 deliveries" in alone.gap and "never confirmed" in alone.gap

    # A later CONFIRMED date does not clear a lapsed guess: the real release may
    # sit between them.
    beside = deliveries_coverage(after_the_date, [unconfirmed, later_confirmed],
                                 quiet=True)
    assert not beside.covered, "a later confirmed entry stepped over a lapsed guess"
    assert beside.gap.startswith(STALE)

    # And the earnings half is armed in the same way.
    lapsed_earnings = dataclasses.replace(EARNINGS, confirmed=False)
    gap = earnings_coverage(_et(10, 21, 16, 6), [lapsed_earnings], quiet=True)
    assert not gap.covered and gap.gap.startswith(STALE)

    # The control: the same entry, confirmed, raises nothing at the same moment.
    confirmed = dataclasses.replace(DELIVERIES, confirmed=True)
    quiet = deliveries_coverage(after_the_date, [confirmed, later_confirmed],
                                quiet=True)
    assert quiet.covered and quiet.gap == ""


def test_the_real_calendar_still_alarms_when_the_next_deliveries_date_passes_unconfirmed():
    """Confirming Q3 must not have made the whole deliveries calendar quiet.

    Q4 2026 deliveries (2027-01-02) is still an unconfirmed guess. The moment it
    passes unconfirmed the alarm fires, exactly as Q3's did.
    """
    q4 = next(e for e in TSLA_SCHEDULE if e.name == "Q4 2026 deliveries")
    assert not q4.confirmed, "the Q4 entry is a guess; nobody has read it off a release"
    coverage = deliveries_coverage(q4.when + dt.timedelta(minutes=1), quiet=True)
    assert not coverage.covered and coverage.gap.startswith(STALE)
    assert "Q4 2026 deliveries" in coverage.gap


def test_the_deliveries_window_after_confirmation_is_unchanged():
    """Confirming the entry changed a flag and nothing else.

    R17 reads the window, not ``confirmed``, for deliveries: thirty minutes from
    the release minute and none before it. The window of the Q3 entry, and every
    other field that gates money, is exactly what it was.
    """
    release = _et(10, 2, 9, 1)
    assert DELIVERIES.when == release
    assert DELIVERIES.kind == "deliveries"
    assert DELIVERIES.window() == (release, release + dt.timedelta(minutes=30))
    assert DELIVERIES.blackout_before == dt.timedelta(0)
    assert DELIVERIES.blackout_after == dt.timedelta(minutes=30)

    # Flipping `confirmed` back is the only difference from the pre-fix entry.
    pre_fix = dataclasses.replace(DELIVERIES, confirmed=False)
    assert pre_fix.window() == DELIVERIES.window()

    # The window as the gate reads it: closed a second before, open for the half
    # hour from the release, closed again a second after.
    assert is_in_event_window(_et(10, 2, 9, 0, 59)) is None
    for now in (_et(10, 2, 9, 1), _et(10, 2, 9, 15), _et(10, 2, 9, 31)):
        hit = is_in_event_window(now)
        assert hit is not None and hit.name == "Q3 2026 deliveries", now
    assert is_in_event_window(_et(10, 2, 9, 31, 1)) is None

    # Earnings keep their multi-day window, untouched.
    assert EARNINGS.window() == (EARNINGS.when - dt.timedelta(days=3),
                                 EARNINGS.when + dt.timedelta(days=1))
    # This fix confirmed deliveries only. Q3 earnings was confirmed afterwards, on
    # Tesla's own announcement (EVENTS-Q3, 2026-10-13; pinned in
    # test_the_q3_earnings_date_stayed_a_guess_after_tesla_announced_it), so the
    # entry that still has to be a guess is the one nobody has read: Q4 earnings.
    q4_earnings = next(e for e in TSLA_SCHEDULE if e.name == "Q4 2026 earnings")
    assert not q4_earnings.confirmed, "this fix confirms only what was read"

    # R17 is unchanged through the release window: refused inside, clear after.
    expiry = dt.date(2026, 10, 9)
    for now, passed in ((_et(10, 2, 9, 15), False), (_et(10, 2, 9, 45), True)):
        intent = single_leg(quote=quote(expiry=expiry), submitted_at=now)
        verdict = r17_no_premium_across_earnings(
            intent, ctx(now=now, asof=now.date()))
        assert verdict.passed is passed, (now, verdict.detail)
