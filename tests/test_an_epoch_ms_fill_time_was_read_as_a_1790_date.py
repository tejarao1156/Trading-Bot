"""A fill time in epoch milliseconds was parsed as a date in the 1790s.

The venue sends ``filled_time`` as epoch milliseconds -- the live row carries
``"1790014907276"`` -- and ``_filled_at`` tried ``datetime.fromisoformat`` first.
Python 3.12 accepts some 13-digit strings as a *basic-format* ISO date:
``fromisoformat("1789011261924")`` is 1789-01-12 19:24, naive. That took the
"no zone" branch and fell back to the caller's clock, with a misleading WARNING.

Measured by the audit (BLIND-RUN-REST survivor 5, W7#5) at about 1% of instants
through 2026-12-31. On the submit path the fallback is the same session, so the
harm is mostly to *discovered* fills: one found after a restart was filed under
the reconcile day's ``market_date`` for friction, realised P&L and opened_at.

The live row also carries ``filled_time_at``, a zoned ISO stamp, which no reader
looked at. It is read first now, and an all-digit stamp is read as an epoch
before anything tries to read it as a calendar date.
"""
import copy
import datetime as dt

from tbot.broker.webull import WebullBroker
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

FALLBACK = dt.datetime(2026, 9, 22, 20, 0, tzinfo=dt.UTC)


def _row(**fields) -> dict:
    row = copy.deepcopy(LIVE_FILLED_BUY)
    record = row["orders"][0]
    record.pop("filled_time", None)
    record.pop("filled_time_at", None)
    record.update(fields)
    return row


def test_an_epoch_ms_fill_time_was_read_as_a_1790_date():
    got = WebullBroker._filled_at(_row(filled_time="1789011261924"), FALLBACK)
    assert got == dt.datetime(2026, 9, 10, 3, 34, 21, 924000, tzinfo=dt.UTC), \
        "an epoch-millisecond fill time was read as a naive 1789 date and " \
        "replaced by the caller's clock"


def test_a_second_epoch_ms_stamp_in_the_1790_window():
    got = WebullBroker._filled_at(_row(filled_time="1790090100043"), FALLBACK)
    assert got == dt.datetime(2026, 9, 22, 15, 15, 0, 43000, tzinfo=dt.UTC)


def test_the_zoned_iso_fill_time_the_venue_sends_is_read():
    got = WebullBroker._filled_at(
        _row(filled_time_at="2026-09-21T18:21:47.276Z"), FALLBACK)
    assert got == dt.datetime(2026, 9, 21, 18, 21, 47, 276000, tzinfo=dt.UTC)


def test_the_live_row_still_reads_its_own_fill_time():
    """The other direction: the recorded live row, both fields present.

    Not a test of field *order* -- on this fixture ``filled_time`` and
    ``filled_time_at`` decode to the same instant, so it passes whichever one
    ``_FILLED_TIME_FIELDS`` reads first. It stays as a regression test against
    the real recorded shape; :func:`test_filled_time_at_is_preferred_over_a_disagreeing_filled_time`
    below is what actually guards the order.
    """
    got = WebullBroker._filled_at(LIVE_FILLED_BUY, FALLBACK)
    assert got == dt.datetime(2026, 9, 21, 18, 21, 47, 276000, tzinfo=dt.UTC)


def test_filled_time_at_is_preferred_over_a_disagreeing_filled_time():
    """The field-order claim, actually exercised.

    Review of REST-1 moved ``filled_time`` back to the front of
    ``_FILLED_TIME_FIELDS`` and found ``test_the_live_row_still_reads_its_own_fill_time``
    (and the rest of this file) still green: the live fixture's two fields
    happen to name the same instant, so nothing there can tell which field was
    actually read. Here they disagree -- ``filled_time_at`` says 2026-09-21,
    ``filled_time`` (epoch ms) says a date almost three years earlier -- so
    only reading ``filled_time_at`` first produces the assertion below.
    """
    got = WebullBroker._filled_at(
        _row(filled_time_at="2026-09-21T18:21:47.276Z",
             filled_time="1700000000000"),
        FALLBACK)
    assert got == dt.datetime(2026, 9, 21, 18, 21, 47, 276000, tzinfo=dt.UTC), \
        "filled_time (epoch ms) was read ahead of filled_time_at when both " \
        "fields were present and disagreed"


def test_an_iso_stamp_with_no_zone_still_falls_back():
    """Naive is still an error, not a default-to-UTC."""
    got = WebullBroker._filled_at(_row(filled_time="2026-09-21T18:21:47"),
                                  FALLBACK)
    assert got == FALLBACK
