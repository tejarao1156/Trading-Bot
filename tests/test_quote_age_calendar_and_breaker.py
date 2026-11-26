"""The stockanalysis quote: what it may claim about its own age, and how often it
may be asked.

Blind audit W2, survivors 43, 44, 45, 46 and 52. The quote is display context
and one corroborating vote in the real-time spot (``app.py`` notes ``q.last``
into ``RotatingSpot`` only when ``not q.is_stale``), so a stale price that
reads as fresh is not only a dashboard lie: it votes in ``gap_against``, which
decides whether held contracts' marks may be corrected.

Every test here is written in both directions. A staleness rule that marks
everything stale is a dead indicator, and a breaker that never closes is a
source switched off; either would satisfy a one-sided test.
"""
import datetime as dt

import pytest

from tbot.data import quote as quote_mod
from tbot.data.quote import StockAnalysisQuoteClient, parse_quote
from tbot.market_calendar import ET

# Measured 2026-09-23 07:31 ET against the live endpoint (trimmed): the regular
# price carries its own stamp `ts`, 16:00 ET the previous session, matching its
# `u` text "Sep 22, 2026, 4:00 PM EDT". This module never read it.
LIVE_PAYLOAD_2026_09_23 = {
    "p": 378.9, "ts": 1790107200000, "u": "Sep 22, 2026, 4:00 PM EDT",
    "ms": "closed", "e": True, "ep": 378.61, "ec": -0.29, "ecp": -0.08,
    "es": "Pre-market", "ets": 1790163073172.4658,
}


def _ms(when: dt.datetime) -> float:
    return when.timestamp() * 1000.0


def _extended(fetched: dt.datetime, *, print_at: dt.datetime | None, **kw):
    data = {"p": 368.16, "ms": "closed", "e": True, "ep": 366.0,
            "ec": -2.16, "ecp": -0.59, "es": "Pre-market"}
    if print_at is not None:
        data["ets"] = _ms(print_at)
    data.update(kw)
    return parse_quote({"data": data}, symbol="TSLA", fetched_at=fetched)


def _regular(fetched: dt.datetime, *, price_at: dt.datetime | None):
    data = {"p": 378.9, "ms": "open", "e": False}
    if price_at is not None:
        data["ts"] = _ms(price_at)
    return parse_quote({"data": data}, symbol="TSLA", fetched_at=fetched)


# --------------------------------------------------------------------- 43
def test_a_price_of_unknown_age_was_noted_into_the_spot_vote_at_age_zero():
    """Unknown is not zero -- and an unknown age was read as zero.

    ``is_stale`` was ``age is not None and age > STALE_AFTER_S``, so when the
    age could not be known it answered *fresh*. Two ways to get there, both
    reproduced by the audit: an extended print with no numeric ``ets``, and a
    payload with no extended print at all, whose regular price carries a ``ts``
    the parser never read. Either way ``app.py`` noted the price into the spot
    vote as if it had been printed this second, so a frozen vendor would count
    as independent corroboration of the live feed.
    """
    at = dt.datetime(2026, 9, 22, 7, 30, tzinfo=ET)

    no_stamp = _extended(at, print_at=None)
    assert no_stamp.extended == pytest.approx(366.0), "the print is still shown"
    assert no_stamp.is_stale, "an extended print of unknown age is not current"
    assert "[stale]" in no_stamp.describe()

    unstamped_regular = _regular(at.replace(hour=11), price_at=None)
    assert unstamped_regular.is_stale, "a regular price of unknown age is not current"

    old_regular = _regular(at.replace(hour=11),
                           price_at=at.replace(hour=8, minute=55))
    assert old_regular.is_stale, "a two-hour-old regular price is not current"

    # The other direction, which is requirement zero: a stamped, recent price
    # still votes, in the regular session and in the extended one.
    live_regular = _regular(at.replace(hour=11),
                            price_at=at.replace(hour=10, minute=59))
    assert not live_regular.is_stale
    live_extended = _extended(at, print_at=at - dt.timedelta(seconds=90))
    assert not live_extended.is_stale


def test_the_live_payloads_regular_stamp_is_read_and_timezone_aware():
    """The field was there all along; measured 2026-09-23 07:31 ET."""
    fetched = dt.datetime(2026, 9, 23, 7, 31, 16, tzinfo=ET)
    q = parse_quote({"data": LIVE_PAYLOAD_2026_09_23}, symbol="TSLA",
                    fetched_at=fetched)
    assert q.price_at == dt.datetime(2026, 9, 22, 16, 0, tzinfo=ET)
    assert q.price_at.tzinfo is not None
    assert not q.is_stale, "a 3-second-old pre-market print is current"


# --------------------------------------------------------------------- 44
def test_a_vendor_clock_ahead_of_ours_read_as_the_freshest_possible_print():
    """``age_s`` clamped at zero, so a stamp from the future was age 0.

    The sibling source (Pyth, removed on 26 Nov 2026, P1) already knew better:
    its ``PythQuote.stamp_age_s`` was signed deliberately, because a stamp ahead
    of our clock is a broken clock, not a fresh print. Measured on the live
    endpoint 2026-09-23: ``ets`` sat 3s *behind* our clock, so a thirty-second
    tolerance -- Pyth's own bound -- leaves ordinary skew alone and catches the
    fault.
    """
    at = dt.datetime(2026, 9, 22, 18, 0, tzinfo=ET)

    future = _extended(at, print_at=at + dt.timedelta(hours=2, minutes=30))
    assert future.is_stale, "a print 2.5h in the future is a clock fault"

    skewed = _extended(at, print_at=at + dt.timedelta(seconds=5))
    assert not skewed.is_stale, "five seconds of skew is not a fault"


# --------------------------------------------------------------------- 45
def test_the_extended_session_was_open_until_20_00_on_an_early_close_day():
    """04:00-20:00 was hard-coded, and on a half day it is 04:00-17:00.

    NYSE, verified 2026-09-23 at nyse.com/markets/hours-calendars: on the 13:00
    early closes "NYSE American Equities, NYSE Arca Equities, NYSE National, and
    NYSE Texas late trading sessions will close at 5:00 p.m." The pinned
    exchange calendar carries the same 17:00 in its ``post`` column. A print
    read at 17:40 ET on 2026-11-27 was 40 minutes old, under the hour bound,
    and so was shown live and voted after the last venue had shut.
    """
    half_day = dt.datetime(2026, 11, 27, 17, 40, tzinfo=ET)
    last_print = dt.datetime(2026, 11, 27, 16, 59, 30, tzinfo=ET)
    q = _extended(half_day, print_at=last_print, es="After-hours")
    assert q.session_is_open is False
    assert q.is_stale, "the late session closed at 17:00 on a half day"

    # Both directions: inside the shortened window it is still live, and an
    # ordinary day's after-hours at 17:40 is untouched.
    inside = _extended(dt.datetime(2026, 11, 27, 16, 59, 45, tzinfo=ET),
                       print_at=last_print, es="After-hours")
    assert inside.session_is_open is True and not inside.is_stale
    ordinary = dt.datetime(2026, 11, 25, 17, 40, tzinfo=ET)
    normal = _extended(ordinary, print_at=ordinary - dt.timedelta(minutes=2),
                       es="After-hours")
    assert normal.session_is_open is True and not normal.is_stale

    # A full closure has no extended session at all (Thanksgiving 2026-11-26).
    holiday = dt.datetime(2026, 11, 26, 10, 0, tzinfo=ET)
    shut = _extended(holiday, print_at=holiday - dt.timedelta(minutes=1))
    assert shut.session_is_open is False and shut.is_stale


# --------------------------------------------------------------------- 46
class _Resp:
    def __init__(self, status: int, body: dict | None = None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


class _Host:
    """Stands in for the httpx client; counts every dial."""

    def __init__(self, script):
        self.script = list(script)
        self.dials = 0

    def get(self, url):
        self.dials += 1
        step = self.script.pop(0) if self.script else _Resp(200, {"data": LIVE_PAYLOAD_2026_09_23})
        if isinstance(step, Exception):
            raise step
        return step


def test_an_unreachable_quote_host_was_dialled_again_every_cycle():
    """No breaker, so a dead host cost its timeout on every cycle.

    Live ``tbot.err.log``: 28 consecutive per-cycle failures from 23:08 to
    23:35 ET, each one dialled, 9 of the 104 failures a 10-second ReadTimeout
    on the serial path before the tick. "Every network call has a timeout and a
    per-host breaker" -- the Pyth client that sat beside it (removed on 26 Nov
    2026, P1) had one all along.
    """
    t0 = dt.datetime(2026, 9, 22, 23, 8, tzinfo=dt.UTC)
    host = _Host([ConnectionError("down")] * 3 + [_Resp(429)] * 2)
    c = StockAnalysisQuoteClient(_client=host)

    for i in range(3):
        assert c.fetch(now=t0 + dt.timedelta(minutes=i)) is None
    assert host.dials == 3

    for i in range(3, 7):                   # inside the cooldown: no dial
        assert c.fetch(now=t0 + dt.timedelta(minutes=i)) is None
    assert host.dials == 3, "an open breaker must not dial the host"

    after = t0 + dt.timedelta(minutes=2, seconds=quote_mod.QUOTE_BREAKER_COOLDOWN_S + 1)
    assert c.fetch(now=after) is None       # half-open probe: a 429
    assert host.dials == 4
    assert c.fetch(now=after + dt.timedelta(minutes=1)) is None
    assert host.dials == 4, "one failed probe reopens it"


def test_a_healthy_quote_host_is_never_skipped_by_the_breaker():
    """Requirement zero: an occasional failure must not cost the next cycle.

    Measured: the live log's 429s arrive singly and in pairs between good
    readings. Two failures then a success keeps every cycle dialling.
    """
    t0 = dt.datetime(2026, 9, 23, 11, 0, tzinfo=dt.UTC)
    host = _Host([_Resp(429), ConnectionError("blip")])
    c = StockAnalysisQuoteClient(_client=host)
    assert c.fetch(now=t0) is None
    assert c.fetch(now=t0 + dt.timedelta(minutes=1)) is None
    got = c.fetch(now=t0 + dt.timedelta(minutes=2))
    assert got is not None and got.extended == pytest.approx(378.61)
    host.script = [_Resp(503), _Resp(503)]
    c.fetch(now=t0 + dt.timedelta(minutes=3))
    c.fetch(now=t0 + dt.timedelta(minutes=4))
    assert c.fetch(now=t0 + dt.timedelta(minutes=5)) is not None, \
        "a success resets the count; two later failures do not open it"
    assert host.dials == 6


# --------------------------------------------------------------------- 52
def test_a_nan_or_boolean_change_was_printed_as_a_percentage():
    """``isinstance(x, (int, float))`` admits NaN and ``True``.

    Python's json accepts ``NaN``, so the audit's probe printed
    "Pre-market $366.00 (nan%) vs $368.16 close", and ``True`` is an int, so a
    boolean printed as "+1.00%". Unknown is None, never a number.
    """
    at = dt.datetime(2026, 9, 22, 7, 30, tzinfo=ET)
    stamp = at - dt.timedelta(minutes=1)
    for bad in (float("nan"), float("inf"), True, False, "1.5"):
        q = _extended(at, print_at=stamp, ec=bad, ecp=bad)
        assert q.extended_change is None, bad
        assert q.extended_change_pct is None, bad
        assert "nan" not in q.describe() and "inf" not in q.describe()

    # A real change, including a flat one, still reads.
    for good in (-1.51, 0, 2):
        q = _extended(at, print_at=stamp, ec=good, ecp=good)
        assert q.extended_change == good and q.extended_change_pct == good
