"""EXV-1.9: what a disarmed adapter may and may not do (EX-B N5/N6).

DESIGN-exits-v2-prereqs.md §EXV-1.9. Covers every method EX-B added:
``adopt_protection``, ``lot_is_clear``, ``cancel_protective``,
``last_open_rows`` and ``protective_order_detail``. Requirement zero: with
``protective_orders_enabled`` off, nothing here may start a new kind of
conversation with the venue that today's disarmed adapter does not already
have. Two of the five are read-only and are allowed to call the venue while
disarmed by deliberate decision (see ``WebullBroker.lot_is_clear``'s own
docstring): they can only ever inform or reduce risk, and gating them would
strand an operator confirming a previously-armed order is gone after
disarming. ``cancel_protective`` is documented, existing behaviour. The other
two must make no venue call at all.
"""
import datetime as dt

from tbot.broker.base import ProtectionState, protective_client_order_id
from tbot.broker.webull import VENUE, WebullBroker
from tbot.market_calendar import ET

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OPENED_AT = dt.datetime(2026, 9, 2, 10, 15, tzinfo=ET)
OCC = "TSLA260918C00380000"
COID = protective_client_order_id(VENUE, OCC, OPENED_AT)

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class CountingVenue:
    """Counts every call by endpoint. Answers CANCELLED/empty to everything,
    so a call that does happen resolves cleanly rather than looping."""

    def __init__(self):
        self.open_calls = 0
        self.detail_calls = 0
        self.cancel_calls = 0

    def list_order_open(self, account_id, pagination_key=None):
        self.open_calls += 1
        return Resp({"data": [{"client_order_id": COID,
                               "order_status": "SUBMITTED"}]})

    def get_order_detail(self, account_id, client_order_id):
        self.detail_calls += 1
        return Resp({"orders": [{"client_order_id": client_order_id,
                                 "order_status": "CANCELLED"}]})

    def cancel_order(self, account_id, client_order_id):
        self.cancel_calls += 1
        return Resp({"data": "ok"})

    def list_order_history(self, account_id, **kw):
        return Resp({"data": []})


def broker(venue: CountingVenue, **kw) -> WebullBroker:
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: 0.0, sleep=lambda _s: None,
                protective_orders_enabled=False)   # disarmed, the point of this file
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def test_a_disarmed_adapter_made_a_venue_call_from_a_new_method():
    """Every method EX-B added, exercised once while disarmed."""
    venue = CountingVenue()
    b = broker(venue)

    # `adopt_protection`: fully gated, exactly like every placing method --
    # a no-op that must never touch the venue.
    adopted = b.adopt_protection(OCC, OPENED_AT, max_gen=1)
    assert adopted.state is ProtectionState.NONE
    assert venue.open_calls == 0 and venue.detail_calls == 0, (
        "adopt_protection must make no venue call while disarmed")

    # `last_open_rows`: reads memory only, never the venue, switch or no switch.
    rows, ok = b.last_open_rows()
    assert rows is None and ok is False
    assert venue.open_calls == 0, "last_open_rows must never call the venue"

    # `lot_is_clear` and `protective_order_detail`: deliberately read-only,
    # and deliberately **allowed** to call the venue while disarmed -- see
    # `WebullBroker.lot_is_clear`'s own docstring for why. This is the
    # decision this test pins, not a bug.
    clear = b.lot_is_clear(OCC, OPENED_AT, max_gen=0)
    assert venue.open_calls >= 1, (
        "lot_is_clear's path-1 read is read-only and must still be able to "
        "run while disarmed")
    assert clear is False   # path 1 says something is resting under COID

    detail_calls_before = venue.detail_calls
    b.protective_order_detail(OCC, OPENED_AT, gen=0, risk_reducing=True)
    assert venue.detail_calls > detail_calls_before, (
        "protective_order_detail is read-only and must still be able to run "
        "while disarmed")

    # `cancel_protective`: documented, pre-existing behaviour -- a cancel is
    # the one write this adapter performs regardless of the switch, because
    # it can only ever reduce what is at risk.
    cancel_calls_before = venue.cancel_calls
    b.cancel_protective(OCC, OPENED_AT)
    assert venue.cancel_calls > cancel_calls_before, (
        "cancel_protective must still withdraw a resting order while disarmed")


def test_placing_and_amending_stay_gated_while_disarmed():
    """The other side of the same coin: nothing that *writes* a new standing
    sell, or amends one upward, runs while disarmed."""
    venue = CountingVenue()
    b = broker(venue)

    protect_reading = b.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert protect_reading.state is ProtectionState.NONE
    assert venue.open_calls == 0

    reprice_reading = b.reprice_protection(OCC, OPENED_AT, 1.10, 1.00)
    assert reprice_reading.state is ProtectionState.NONE
    assert venue.open_calls == 0
