"""EXV-1.8: the venue budget covers every protective endpoint.

DESIGN-exits-v2-prereqs.md §EXV-1.8 (EX-B N4). Meters open-list, detail,
place, replace and cancel; counts a failed call, 429 included; and never
refuses a mandatory call -- an exit's place and cancel, and reconcile's
reads -- only an optional one (a ratchet replace).
"""
import datetime as dt

from tbot.broker.base import ProtectionState, protective_client_order_id
from tbot.broker.webull import VENUE, WebullBroker
from tbot.market_calendar import ET
from tests.test_exv1_generations_and_adoption import _NotPresentError
from tests.test_webull_broker import (
    FakeVenue as EntryExitFakeVenue,
)
from tests.test_webull_broker import (
    broker as entry_exit_broker,
)
from tests.test_webull_broker import (
    detail,
    intent,
)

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


def open_row(*, coid: str = COID, status: str = "SUBMITTED",
            stop: str = "1.00", limit: str = "0.90", quantity: str = "2") -> dict:
    return {"client_order_id": coid, "order_status": status,
            "order_type": "STOP_LOSS_LIMIT", "order_id": "WB-P1",
            "stop_price": stop, "limit_price": limit, "quantity": quantity}


class FakeVenue:
    """Every endpoint the protective path touches. Places nothing real."""

    def __init__(self, *, place=None, replace=None, cancel=None,
                open_orders=None, details=None):
        self._place = place if place is not None else Resp(
            {"data": [{"client_order_id": COID, "order_status": "SUBMITTED"}]})
        self._replace = replace if replace is not None else Resp(
            {"data": [{"client_order_id": COID, "order_status": "SUBMITTED"}]})
        self._cancel = cancel if cancel is not None else Resp({"data": "ok"})
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self._details = details or {}   # coid -> Resp | Exception, reused every call
        self.placed: list[dict] = []
        self.replaced: list[dict] = []
        self.cancelled: list[str] = []
        self.open_calls = 0
        self.detail_calls = 0

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        self.placed.append(new_orders[0])
        return self._answer(self._place)

    def replace_order(self, account_id, modify_orders, client_combo_order_id=None):
        self.replaced.append(modify_orders[0])
        return self._answer(self._replace)

    def cancel_order(self, account_id, client_order_id):
        self.cancelled.append(client_order_id)
        return self._answer(self._cancel)

    def list_order_open(self, account_id, pagination_key=None):
        self.open_calls += 1
        return self._answer(self._open)

    def list_order_history(self, account_id, **kw):
        return Resp({"data": []})

    def get_order_detail(self, account_id, client_order_id):
        self.detail_calls += 1
        value = self._details.get(client_order_id)
        if value is None:
            raise AssertionError(f"no scripted detail for {client_order_id}")
        return self._answer(value)


def broker(venue: FakeVenue, **kw) -> WebullBroker:
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: 0.0, sleep=lambda _s: None)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


# ------------------------------------------------------------- ratchet/replace
def test_a_ratchet_replace_ignored_the_budget():
    """A ratchet is optional and must consult the ``replace`` budget: at a
    limit of 1, the first replace spends the budget and the second, while it
    is still saturated, must not reach the venue at all.
    """
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    b = broker(venue, protective_orders_enabled=True,
              protective_venue_budget_limit_60s=1)

    first = b.reprice_protection(OCC, OPENED_AT, stop_price=1.10, limit_price=1.00)
    assert len(venue.replaced) == 1, "the first ratchet must reach the venue"
    assert first.state is ProtectionState.WORKING

    second = b.reprice_protection(OCC, OPENED_AT, stop_price=1.20, limit_price=1.10)

    assert len(venue.replaced) == 1, (
        "a second ratchet, with the replace budget already saturated, must "
        "not spend a call the venue may refuse -- it must be deferred")
    assert second.stop_price == 1.00, (
        "a deferred ratchet must return the position's current, unchanged "
        "reading, not a value that implies the replace happened")


def test_a_ratchet_replace_still_reaches_the_venue_under_budget():
    """The positive case: with room in the budget, a second, distinct ratchet
    still reaches the venue."""
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    b = broker(venue, protective_orders_enabled=True,
              protective_venue_budget_limit_60s=100)

    b.reprice_protection(OCC, OPENED_AT, stop_price=1.10, limit_price=1.00)
    assert len(venue.replaced) == 1


# --------------------------------------------------------------------- 429s
def test_a_429_was_not_counted_against_the_budget():
    """A failed detail call -- a 429 included -- must still count against the
    endpoint's budget. At a limit of 1, one failure saturates it and a
    second call must be refused without touching the venue again.
    """
    venue = FakeVenue(details={COID: ConnectionError("429 Too Many Requests")})
    b = broker(venue, protective_venue_budget_limit_60s=1)

    first = b.protective_order_detail(OCC, OPENED_AT, gen=0, risk_reducing=False)
    assert first.state is ProtectionState.UNKNOWN
    assert venue.detail_calls == 1

    second = b.protective_order_detail(OCC, OPENED_AT, gen=0, risk_reducing=False)

    assert venue.detail_calls == 1, (
        "a failed call must still be counted against the budget; a second "
        "optional read while it is saturated must be refused before it "
        "reaches the venue")
    assert second.state is ProtectionState.UNKNOWN


# ------------------------------------------------------------ mandatory calls
def test_the_budget_refused_an_exit():
    """This must never happen: a protective **place** and a protective
    **cancel** are mandatory and must reach the venue even with their
    endpoints already saturated far past the optional threshold.
    """
    place_venue = FakeVenue()
    pb = broker(place_venue, protective_orders_enabled=True,
               protective_venue_budget_limit_60s=1)
    for _ in range(5):
        pb._venue_budget.record("place")
    assert pb._venue_budget.used_fraction("place") > 1.0

    pb.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)

    assert place_venue.placed, (
        "the budget refused a mandatory protective placement -- this must "
        "never happen")

    cancel_venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    cb = broker(cancel_venue, protective_venue_budget_limit_60s=1)
    for _ in range(5):
        cb._venue_budget.record("cancel")
    assert cb._venue_budget.used_fraction("cancel") > 1.0

    cb.cancel_protective(OCC, OPENED_AT)

    assert cancel_venue.cancelled, (
        "the budget refused a mandatory protective cancel -- this must "
        "never happen")


def test_the_budget_refused_reconciles_open_list_read():
    """``reconcile``'s own open-order read is also mandatory: it must never
    be skipped or refused for budget, only counted."""
    venue = FakeVenue(open_orders=Resp({"data": []}))
    b = broker(venue, protective_venue_budget_limit_60s=1)
    for _ in range(5):
        b._venue_budget.record("open_list")
    assert b._venue_budget.used_fraction("open_list") > 1.0

    b.reconcile()

    assert venue.open_calls == 1, (
        "reconcile's own open-order read must never be refused for budget")


# ----------------------------------------------------- EX-B N4 / round 2 B2
def test_an_exit_round_trip_left_the_budget_undercounted():
    """An entry or exit's own ``submit`` -- not only the protective surface --
    must move the venue budget too.

    Before this fix, only the protective-only path (``protect``, its ratchet
    replace, its two cancels, its own detail read) called
    ``self._venue_budget.record(...)``. ``WebullBroker.submit`` -- the path
    **every** entry and **every exit** actually takes (engine.py:1504, 2474)
    -- called ``place_order``, ``cancel_order`` and ``get_order_detail``
    directly and never told the budget. So the detail and open-list budgets
    undercounted by every exit poll: an optional ratchet confirmation read
    would be allowed to reach an endpoint the exit's own poll had already
    saturated, exactly the starvation ``_VenueBudget`` exists to prevent
    (DESIGN-exits-v2-prereqs.md §EXV-1.8, fix-EXV-1-round2-required.md B2).

    One ``submit`` round trip -- place (SUBMITTED, non-terminal), at least
    one poll (still SUBMITTED), a cancel, and a confirming poll (CANCELLED)
    -- must move ``used_fraction`` for ``"place"``, ``"detail"`` and
    ``"cancel"`` off zero.
    """
    venue = EntryExitFakeVenue(details=[detail("SUBMITTED")],
                               after_cancel=detail("CANCELLED"))
    b = entry_exit_broker(venue)

    assert b._venue_budget.used_fraction("place") == 0.0
    assert b._venue_budget.used_fraction("detail") == 0.0
    assert b._venue_budget.used_fraction("cancel") == 0.0

    order = b.submit(intent(), "entry|k")

    assert order.is_terminal
    assert venue.placed, "the round trip must have actually placed an order"
    assert venue.cancelled, "the round trip must have actually cancelled it"
    assert venue.detail_calls > 0, (
        "the round trip must have actually polled get_order_detail")
    assert b._venue_budget.used_fraction("place") > 0.0, (
        "submit's place_order call left the 'place' budget undercounted")
    assert b._venue_budget.used_fraction("detail") > 0.0, (
        "submit's get_order_detail polls left the 'detail' budget "
        "undercounted")
    assert b._venue_budget.used_fraction("cancel") > 0.0, (
        "submit's cancel_order call left the 'cancel' budget undercounted")


def test_healths_own_open_list_read_is_metered():
    """``health()``'s own non-mutating probe reads ``list_order_open`` every
    cycle and must move the ``open_list`` budget too, exactly like
    ``reconcile``'s own read -- both endpoints are the same venue limit."""
    venue = FakeVenue(open_orders=Resp({"data": []}))
    b = broker(venue)

    assert b._venue_budget.used_fraction("open_list") == 0.0

    health = b.health()

    assert health.connected is True
    assert b._venue_budget.used_fraction("open_list") > 0.0, (
        "health()'s own list_order_open probe left the 'open_list' budget "
        "undercounted")


# ------------------------------------------------------------- N2 / round 2
def test_a_replace_confirmations_not_present_reply_was_read_as_unknown_not_terminal():
    """``reprice_protection(confirm_by_detail=True)`` must never read a 417
    "Order not present" reply as TERMINAL.

    This adapter just sent a REPLACE for this exact id and the venue's own
    response to that replace was trusted enough to echo back (the untrusted
    echo :meth:`reprice_protection`'s own docstring exists to not trust for
    the *price*, but the replace call itself did not raise). A "not present"
    answer on the very next read is therefore a read failure, not proof the
    order was never sent -- unlike :meth:`_order_never_present`'s original
    justification, a generation that was genuinely burned and never placed at
    all. Reading it as TERMINAL tells the caller the lot is naked, which
    licenses placing a second protective sell on top of an order that may
    still genuinely be resting under an id this code merely failed to read --
    the EX-B N3 two-live-sells hazard from the opposite direction
    (fix-EXV-1-round2-required.md N2).
    """
    venue = FakeVenue(
        open_orders=Resp({"data": [open_row()]}),
        details={COID: _NotPresentError()},
    )
    b = broker(venue, protective_orders_enabled=True)

    reading = b.reprice_protection(OCC, OPENED_AT, stop_price=1.10,
                                   limit_price=1.00, confirm_by_detail=True)

    assert reading.state is ProtectionState.UNKNOWN, (
        f"a 417 'Order not present' right after a replace was read as "
        f"{reading.state!r}; it must be UNKNOWN, never TERMINAL, because "
        f"TERMINAL licenses a new placement on a lot that may still be "
        f"covered")
