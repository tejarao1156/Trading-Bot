"""A fill time the calendar cannot hold escaped ``submit`` and ``reconcile``.

``WebullBroker._filled_at`` reads the venue's ``filled_time`` as ISO, then as an
epoch in seconds, then (above 1e11) as milliseconds, and handed the result to
``dt.datetime.fromtimestamp`` with nothing around it. The instant then went
straight into ``schedule_for(market_date(...))``. Readable-looking stamps
break that:

* ``"0"`` and ``"-1"`` are 1970, and ``schedule_for`` raises ``ValueError: no
  fee schedule effective on 1969-12-31``;
* a microsecond epoch divided by 1000 is still seconds from the year 58695, and
  ``fromtimestamp`` raises ``ValueError: year 58695 is out of range``;
* ``"nan"`` raises ``ValueError`` and ``"inf"`` raises ``OverflowError``;
* an ISO stamp whose *Eastern* date predates the first fee schedule
  (2025-01-01) raises the same "no fee schedule" ``ValueError`` -- or, for the
  year 1, ``OverflowError`` out of ``market_date``.

None of those is a ``BrokerError``, and ``_poll`` caught only ``BrokerError``, so
the exception left ``_cancel_and_confirm`` -- documented "must never raise" --
from inside ``submit``'s ``finally``. ``submit`` then raised a bare
``ValueError`` before ``_remember_unsettled`` ran: an order the venue reported
as partly filled was in neither ``_by_key`` nor ``_unsettled``, and the engine's
retry of the same decision reached ``place_order`` a second time. Measured on
the fake venue before this fix: ``placed 1`` became ``placed 2``. ``reconcile``
reads the same stamp through ``_describe_foreign`` and raised the same way,
and on the first cycle after a restart ``Engine.tick`` returns early whenever
``reconcile`` raises -- every cycle, exits included, for as long as that row is
listed.

None of these stamps has been seen live: the one captured live row carries the
millisecond ``"1790014907276"``, which was and still is read correctly. That is
tested here too, in the other direction, because a guard that quietly moved a
real fill onto the engine's clock would date every live fill wrongly.
"""
import datetime as dt

import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import WebullBroker, client_order_id
from tests.test_unsettled_ghost_clears import (
    TRADING_TS,
    FakeVenue,
    Resp,
    broker,
    history_row,
    intent,
)

KEY_2X = "entry|2026-09-22|TSLA260925P00360000:sell:2|2|0.99#0"
COID_2X = client_order_id(KEY_2X)

# Each one reads as a number and cannot be an instant this system traded at.
UNHOLDABLE = [
    "0",                    # 1970 -> no fee schedule effective on 1969-12-31
    "-1",
    "1790094090000000",     # microseconds -> year 58695 is out of range
    "nan",
    "inf",
    "0001-01-01T00:00:00+00:00",   # ISO, parses, predates every fee schedule
    # 2025-01-01 in UTC, 2024-12-31 in New York: the market's date is the one
    # the fee schedule is looked up by, and it has no schedule.
    "2025-01-01T02:00:00+00:00",
]


@pytest.mark.parametrize("stamp", UNHOLDABLE)
def test_a_fill_time_the_calendar_cannot_hold_escaped_submit_and_the_retry_placed_again(
        stamp):
    """The partial fill must land in the register, and the retry must not place."""
    venue = FakeVenue(details=Resp({"data": [history_row(
        "PARTIAL_FILLED", filled="1", total="2", coid=COID_2X,
        filled_time=stamp)]}))
    b = broker(venue)

    with pytest.raises(BrokerError):
        b.submit(intent(quantity=2), KEY_2X)
    assert COID_2X in b._unsettled, (
        "a working order with a fill on it left submit without being "
        "registered, so nothing refuses a second placement of it")

    with pytest.raises(BrokerError):
        b.submit(intent(quantity=2), KEY_2X)
    assert len(venue.placed) == 1, (
        f"one decision reached place_order {len(venue.placed)} times")


@pytest.mark.parametrize("stamp", UNHOLDABLE)
def test_a_fill_time_the_calendar_cannot_hold_stopped_reconcile(stamp):
    """A foreign filled row in history must be described, not raised on."""
    venue = FakeVenue(history=Resp({"data": [history_row(
        "FILLED", filled="1", coid="f" * 32, filled_time=stamp)]}))
    b = broker(venue)

    found = b.reconcile()

    fills = [f for o in found for f in o.fills]
    assert fills, "the filled row was not described at all"
    assert all(f.filled_at == TRADING_TS for f in fills), (
        "an unreadable fill time must fall back to the engine's clock, "
        f"got {[f.filled_at for f in fills]}")


@pytest.mark.parametrize("stamp, expected", [
    # The live millisecond stamp from the captured LIVE_FILLED_BUY row.
    ("1790014907276", dt.datetime.fromtimestamp(1790014907.276, dt.UTC)),
    ("1790094090", dt.datetime.fromtimestamp(1790094090, dt.UTC)),
    ("2026-09-22T15:01:30Z",
     dt.datetime(2026, 9, 22, 15, 1, 30, tzinfo=dt.UTC)),
])
def test_a_readable_venue_fill_time_is_still_the_venues_own(stamp, expected):
    """Requirement zero and the defect, in one reading: the guard must sort.

    A readable venue stamp must stay the venue's own -- a guard that quietly
    moved a real fill onto our clock would date every live fill wrongly. And
    the same row shape carrying ``"0"`` must fall back to the engine's clock
    rather than raise. Asserting only the first half passes on the unguarded
    reader too, so it proves nothing about the guard; asserting both is what
    shows the guard tells the two apart.
    """
    real = broker(FakeVenue(details=Resp({"data": [history_row(
        "FILLED", filled="1", filled_time=stamp)]}))).submit(
            intent(), "entry|real-stamp#0")
    assert real.status is OrderStatus.FILLED
    assert [f.filled_at for f in real.fills] == [expected], (
        "a readable venue fill time was replaced")

    zero = broker(FakeVenue(details=Resp({"data": [history_row(
        "FILLED", filled="1", filled_time="0")]}))).submit(
            intent(), "entry|real-stamp#0")
    assert zero.status is OrderStatus.FILLED
    assert [f.filled_at for f in zero.fills] == [TRADING_TS], (
        "a fill time of 1970 was not refused")


def test_a_poll_that_could_not_read_the_row_raised_through_submits_finally(
        monkeypatch):
    """``_poll`` says it never raises; it caught only ``BrokerError``.

    Whatever else reading a row can throw -- the stamps above were one way, and
    the next will be one nobody listed -- it came out of ``_cancel_and_confirm``
    inside ``submit``'s ``finally`` and replaced the order's real state with a
    bookkeeping exception, before the register was written.
    """
    venue = FakeVenue(details=Resp({"data": [history_row("FILLED", filled="1")]}))
    b = broker(venue)

    def unreadable(*_a, **_k):
        raise ValueError("a row shape nobody anticipated")

    monkeypatch.setattr(b, "_placed_from_row", unreadable)
    key = "entry|unreadable#0"
    with pytest.raises(BrokerError):
        b.submit(intent(), key)
    assert client_order_id(key) in b._unsettled, \
        "an order sent to the venue left submit unregistered"


def test_an_unholdable_fill_time_falls_back_to_the_engines_clock():
    """The static reader, directly, so its contract is visible in one place."""
    fallback = TRADING_TS
    for stamp in UNHOLDABLE:
        got = WebullBroker._filled_at({"filled_time": stamp}, fallback)
        assert got == fallback, (stamp, got)
