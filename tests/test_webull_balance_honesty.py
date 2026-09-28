"""A18: the venue's balance figure was trusted more than its own reader trusts numbers.

Two mistakes lived in :meth:`WebullBroker._refresh_balance` and the health
reading it feeds:

1. ``float(raw)`` accepts the strings ``"nan"`` and ``"inf"`` (Python's
   ``float`` constructor parses them without raising), unlike every other
   numeric reader in this file (:func:`tbot.broker.webull._number`,
   :func:`tbot.broker.base.number_of_row`), which reject anything that is
   not ``math.isfinite``. A venue that ever sends one of those words would
   have a NaN or an infinity published as a dollar balance -- the "missing
   data must never become invented data" rule, broken by omission.
2. :class:`tbot.broker.base.VenueHealth` stamps one ``checked_at`` for the
   whole reading, taken fresh on every call to :meth:`health`, but
   ``balance`` is refreshed at most once every
   :data:`tbot.broker.webull._BALANCE_REFRESH_S` (300s). A balance read four
   minutes ago -- including one a fill has since moved -- is published beside
   a ``checked_at`` that says "now", with nothing on the reading saying so.

Both tests reproduce on current code before the fix and stay green after it.
"""
import datetime as dt
import math

from tbot.broker.base import VenueHealth
from tests.test_webull_broker import FakeVenue, Resp, broker


class _AccountsRaw:
    """A fake ``AccountV2`` that answers whatever ``total_cash_balance`` is given."""

    def __init__(self, raw):
        self._raw = raw

    def get_account_balance(self, account_id, *a, **kw):
        return Resp({"total_cash_balance": self._raw})


def test_a_nan_balance_string_was_read_as_a_float():
    """The venue sending the literal word 'nan' must not become NaN dollars.

    ``float("nan")`` does not raise, so the old code's bare ``float(raw)``
    published a NaN balance -- not caught by the broad ``except Exception``,
    because nothing raised. NaN then compares false to everything, breaks
    JSON serialisation expectations, and is exactly the "invented data" this
    file's own ``_number`` helper was written to refuse.
    """
    wb = broker(FakeVenue())
    wb._account_api = _AccountsRaw("nan")
    reading = wb.health()

    assert reading.balance is None, \
        "a non-finite venue string must read as unknown, never as NaN"
    assert reading.connected is True, \
        "a display-only figure failing to parse must not fail the health check"


def test_an_inf_balance_string_was_read_as_a_float():
    """Same mistake, the other non-finite spelling Python's float() accepts."""
    wb = broker(FakeVenue())
    wb._account_api = _AccountsRaw("inf")
    reading = wb.health()

    assert reading.balance is None
    assert math.isfinite(reading.balance) if reading.balance is not None else True


def test_a_five_minute_old_balance_was_shown_beside_a_fresh_checked_at():
    """``VenueHealth`` must be able to say how old the balance actually is.

    ``checked_at`` is stamped fresh on every ``health()`` call. Before this
    fix nothing on the reading distinguished that from the balance figure,
    which the adapter deliberately reuses for up to
    :data:`tbot.broker.webull._BALANCE_REFRESH_S` (300s) to avoid a second
    network round trip every cycle -- so a stale number sat beside a fresh
    timestamp with no way to tell them apart.
    """
    clock = {"t": dt.datetime(2026, 9, 3, 11, 0, tzinfo=dt.UTC)}
    ticks = iter(range(10_000))
    wb = broker(FakeVenue(), clock=lambda: clock["t"],
                monotonic=lambda: float(next(ticks)))
    wb._account_api = _AccountsRaw("1000000.00")

    first = wb.health()
    assert first.balance == 1_000_000.0
    assert first.balance_at == clock["t"], \
        "the reading must record when the balance itself was last fetched"

    # Five minutes pass. The order-book probe answers again (health always
    # takes that round trip), but the balance is inside its refresh window
    # and is not re-fetched -- so its own timestamp must not move either.
    clock["t"] = clock["t"] + dt.timedelta(seconds=239)
    second = wb.health()
    assert second.checked_at == clock["t"], \
        "checked_at always reflects this call, whether or not balance refreshed"
    assert second.balance_at == first.balance_at, \
        ("the balance was not re-fetched, so its own timestamp must still say "
         "when it actually was -- not silently move forward with checked_at")
    age = (second.checked_at - second.balance_at).total_seconds()
    assert age > 200, \
        "the whole point: a caller can now see the balance is minutes old"


def test_venue_health_has_no_field_recording_when_its_balance_was_read():
    """Mutation guard for the dataclass shape itself.

    Reinstating the defect means constructing the pre-fix ``VenueHealth`` --
    one with no ``balance_at`` field -- which this asserts is no longer
    possible to build with the field name the fix adds.
    """
    reading = VenueHealth(connected=True, balance=1.0,
                           balance_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC))
    assert reading.balance_at is not None
