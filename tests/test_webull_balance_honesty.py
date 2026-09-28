"""A18: the venue's balance figure was trusted more than its own reader trusts numbers.

Three mistakes lived in :meth:`WebullBroker._refresh_balance` and the health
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
3. (OPENW-1 recheck) ``balance_at`` fixed mistake 2 on the *reading*, but the
   independent verifier of that fix traced that the field reaches no reader:
   ``tbot.app.Application._venue_status`` and ``tbot.web.api.VenueStatus``
   never carry it, and closing that requires editing
   ``src/tbot/app.py``/``src/tbot/web/api.py``, both outside this file group's
   scope (CLAUDE.md, file-disjoint parallel builds). ``VenueHealth.detail``,
   by contrast, is *already* wired end to end -- ``_venue_status`` forwards
   ``str(getattr(reading, "detail", ""))`` verbatim and ``/api/webull`` serves
   it under the ``"detail"`` key, rendered beside the connection chip
   (``tests/test_unsettled_ghost_clears.py`` documents and exercises exactly
   this path for the unsettled-order register). So the balance's own age is
   now folded into ``detail`` too: CLAUDE.md 7's "stale data is always visibly
   stale" is satisfied through a surface this file group can reach, even
   though the dedicated ``balance_at``-named field still does not cross into
   ``VenueStatus`` -- that specific field-naming polish stays open, tracked
   as board item A18-UI (after WO-D, ``src/tbot/app.py``/
   ``src/tbot/web/api.py``, outside this file group), and is not claimed as
   fixed here. (Round 3 of the OPENW-1 review removed the two strict-xfail
   placeholder tests that used to track that gap in this test tree: a test
   that cannot fail with the defect reinstated is not a guard.)

All tests below reproduce on the code they test before its fix and stay
green after it.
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


def test_a_stale_balance_age_reached_no_reader_through_the_connection_detail():
    """OPENW-1 recheck (A18 BLOCKING, the reachable half): the balance's own
    age must show up somewhere ``/api/webull`` already serves verbatim.

    ``balance_at`` (mistake 2's fix) sits on ``VenueHealth`` but, per the
    independent verifier, never reaches ``VenueStatus`` -- that specific wire
    needs ``app.py``/``api.py``, outside this file group. ``detail`` needs no
    such wire: it already crosses ``_venue_status`` and ``/api/webull``
    untouched. Before this fix, ``detail`` said only how the order-book probe
    went and nothing about the balance sitting beside it, so a balance four
    minutes stale still read as current to anyone who could only see
    ``detail`` and ``checked_at`` -- the exact A18 symptom, one hop later.
    """
    clock = {"t": dt.datetime(2026, 9, 3, 11, 0, tzinfo=dt.UTC)}
    ticks = iter(range(10_000))
    wb = broker(FakeVenue(), clock=lambda: clock["t"],
                monotonic=lambda: float(next(ticks)))
    wb._account_api = _AccountsRaw("1000000.00")

    first = wb.health()
    assert first.balance == 1_000_000.0

    # Balance stays inside its refresh window, so it is not re-fetched, while
    # checked_at (and the order-book probe) moves on every call.
    clock["t"] = clock["t"] + dt.timedelta(seconds=239)
    second = wb.health()
    age = (second.checked_at - second.balance_at).total_seconds()
    assert age > 200

    assert "239" in second.detail or "balance" in second.detail.lower(), (
        f"a reader of `detail` alone -- exactly what /api/webull serves -- "
        f"cannot tell the balance is minutes old: {second.detail!r}")
    assert "1000000" not in second.detail, (
        "the dollar figure itself must never appear here -- see "
        "test_the_venues_million_dollar_balance_never_reaches_a_risk_rule; "
        "only the balance's own age may be noted")


def test_no_balance_was_shown_with_a_fictitious_age():
    """Guard against the inverse mistake: never claim an age for a balance
    that was never read. `Unknown is not zero` extends to "unknown is not a
    freshly measured age" -- a balance that failed to parse (see the nan/inf
    tests above) or was never returned must not have ``detail`` claim a
    checked-N-seconds-ago age it does not have.
    """
    wb = broker(FakeVenue())
    wb._account_api = _AccountsRaw(None)   # no total_cash_balance published
    reading = wb.health()

    assert reading.balance is None
    assert reading.balance_at is None
    assert "balance checked" not in reading.detail, reading.detail


def test_an_absent_balance_left_no_checked_at_stamp():
    """Mutation guard for the ``raw is None`` branch the verifier flagged as
    untested (M4): stamping ``_balance_checked_at`` regardless of whether a
    figure was actually read would claim a freshness never measured.
    """
    wb = broker(FakeVenue())
    wb._account_api = _AccountsRaw(None)
    wb.health()

    assert wb._balance is None
    assert wb._balance_checked_at is None, (
        "a checked_at stamp with no balance behind it claims a freshness "
        "that was never measured")
