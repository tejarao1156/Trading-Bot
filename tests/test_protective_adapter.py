"""The standing sell at the venue: the adapter half, and nothing placed.

One protective ``STOP_LOSS_LIMIT`` per open position, resting at the venue, so a
position still closes when this machine does not. Every exit in
``tbot.risk.exits`` is a rule this process evaluates in memory once a cycle;
nothing at all closes a position if the process is not running, and the
affordable universe here decays 9% to 94% a day towards an expiry that is
worthless.

**Nothing in this file places an order.** The venue is a scripted fake that
records what it was asked and answers from a script. The only live call ever
made through this adapter is a non-mutating ``preview_order``; no order of any
type has ever been placed through it, which is why every field spelling below is
asserted against what *this code sends* rather than against what a venue
returned.

The three tests the specification demands by name are
``test_a_protective_order_is_never_routed_through_submit``,
``test_submit_still_returns_only_terminal_orders`` and
``test_no_call_site_of_cancel_remainder_can_reach_a_protection``. They are the
boundary: ``submit`` is synchronous and terminal-only because
``Engine._cancel_remainder`` cancels anything that is not, and a protective
order is the one order in this system that must be left working.
"""
import ast
import datetime as dt
import pathlib

import pytest

import tbot.engine as engine_module
from tbot.broker.base import (
    Broker,
    BrokerError,
    PlacedOrder,
    Protection,
    ProtectionState,
    protective_client_order_id,
)
from tbot.broker.webull import (
    PROTECTIVE_ORDER_TYPE,
    PROTECTIVE_ORDERS_KEY,
    VENUE,
    WebullBroker,
    protective_orders_armed,
)
from tbot.config import DEFAULTS
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session
OPENED_AT = dt.datetime(2026, 9, 2, 10, 15, tzinfo=ET)
OCC = "TSLA260918C00380000"

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")

COID = protective_client_order_id(VENUE, OCC, OPENED_AT)


# --------------------------------------------------------------- the fixtures
class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


def open_row(*, coid: str = COID, status: str = "SUBMITTED",
             stop: str | None = "1.00", limit: str | None = "0.90",
             quantity: str | None = "2", **extra) -> dict:
    """One row as ``list_order_open`` would carry it.

    The field spellings are candidates and are *said to be* candidates: the row
    a resting STOP_LOSS_LIMIT produces has never been seen, because no order of
    any type has ever been placed through this adapter.
    """
    row: dict = {"client_order_id": coid, "order_status": status,
                 "order_type": PROTECTIVE_ORDER_TYPE, "order_id": "WB-P1"}
    if stop is not None:
        row["stop_price"] = stop
    if limit is not None:
        row["limit_price"] = limit
    if quantity is not None:
        row["quantity"] = quantity
    row.update(extra)
    return row


class FakeVenue:
    """A scripted order API. Records every call and places nothing anywhere."""

    def __init__(self, *, place=None, replace=None, cancel=None,
                 open_orders=None, history=None, details=None,
                 open_after_cancel=None):
        self._place = place if place is not None else Resp(
            {"data": [{"client_order_id": COID, "order_status": "SUBMITTED"}]})
        self._replace = replace if replace is not None else Resp(
            {"data": [{"client_order_id": COID, "order_status": "SUBMITTED"}]})
        self._cancel = cancel if cancel is not None else Resp({"data": "ok"})
        self._open = open_orders if open_orders is not None else Resp({"data": []})
        self._open_after_cancel = open_after_cancel
        self._history = history if history is not None else Resp({"data": []})
        self._details = list(details or [])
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
        if self._open_after_cancel is not None:
            self._open = self._open_after_cancel
        return self._answer(self._cancel)

    def list_order_open(self, account_id, pagination_key=None):
        self.open_calls += 1
        return self._answer(self._open)

    def list_order_history(self, account_id, **kw):
        return self._answer(self._history)

    def get_order_detail(self, account_id, client_order_id):
        self.detail_calls += 1
        if not self._details:
            raise AssertionError("the fake venue ran out of scripted details")
        value = self._details[0] if len(self._details) == 1 else self._details.pop(0)
        return self._answer(value)


def broker(venue: FakeVenue, *, enabled: bool = True, **kw) -> WebullBroker:
    ticks = iter(range(10_000))
    base = dict(orders=venue, clock=lambda: TRADING_TS,
                monotonic=lambda: float(next(ticks)), sleep=lambda _s: None,
                protective_orders_enabled=enabled)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol=OCC, root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=380.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(**kw) -> OrderIntent:
    base = dict(legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
                limit_price=1.42, submitted_at=TRADING_TS, profit_target=1000.0)
    base.update(kw)
    return OrderIntent(**base)


# ------------------------------------------------- the three named boundaries
def test_a_protective_order_is_never_routed_through_submit():
    """``submit`` is terminal-only; a protective order must be left working.

    These two requirements cannot both be met by one method, and the whole
    design rests on that. ``Engine.tick`` applies an order's fills and then
    calls ``_cancel_remainder``, which returns early **only** when the order is
    terminal -- so anything handed back from ``submit`` that is still working is
    cancelled about two seconds later. A standing sell routed through ``submit``
    would therefore be placed and cancelled on the same cycle, every cycle, and
    the position would be naked all session while the log read as though a stop
    were resting.

    So ``protect`` places the order itself and never touches ``submit``,
    ``_record``, ``_by_key`` or ``_unsettled``. It is asserted structurally
    rather than by reading the code: ``submit`` is replaced with a landmine.
    """
    venue = FakeVenue()
    b = broker(venue)
    b.submit = lambda *a, **kw: pytest.fail(  # type: ignore[method-assign]
        "protect() routed a standing sell through submit(), which cancels "
        "anything it cannot see finish")

    reading = b.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)

    assert reading.state is ProtectionState.WORKING
    assert isinstance(reading, Protection) and not isinstance(reading, PlacedOrder)
    assert len(venue.placed) == 1
    assert venue.placed[0]["order_type"] == PROTECTIVE_ORDER_TYPE
    # None of submit's bookkeeping was touched, which is what stops `cancel`
    # and `_cancel_remainder` ever finding this order at all.
    assert b._orders == {} and b._by_key == {} and b._unsettled == set()


def test_submit_still_returns_only_terminal_orders():
    """The protective path must not have loosened the one it sits beside.

    ``submit``'s synchronous, terminal-only shape is what keeps every ordinary
    order inside the risk engine: an accepted-but-working order handed back
    would rest at the venue and could fill after the kill switch had tripped,
    having passed through no gate. Adding a method that deliberately leaves an
    order working is exactly the change that could have relaxed it by accident,
    so it is asserted here with the protective flag *on*.
    """
    venue = FakeVenue(details=[Resp({"orders": [
        {"order_status": "FILLED", "order_id": "WB-1",
         "filled_quantity": "1", "avg_filled_price": "1.42"}]})])
    order = broker(venue).submit(intent(), "entry|2026-09-03|TSLA|#0")

    assert order.is_terminal, "a non-terminal order reaches _cancel_remainder"
    assert order.status.name == "FILLED"
    # And it went out as a LIMIT, not as anything the protective path taught it.
    assert venue.placed[0]["order_type"] == "LIMIT"
    assert venue.replaced == []


def test_no_call_site_of_cancel_remainder_can_reach_a_protection():
    """``_cancel_remainder`` exists to leave nothing working at the venue. A
    protective order is the one thing that must be left working, and the two
    must never meet.

    Three independent locks, because a comment is not a lock:

    1. Every call site of ``_cancel_remainder`` in the engine is passed a name
       bound from ``broker.submit(...)``. Read out of the AST, so a fourth call
       site added to some other value fails the build rather than a session.
    2. The four protective methods return :class:`Protection`, which is not a
       :class:`PlacedOrder` and has no ``order_id``, ``is_terminal`` or
       ``intent``; ``_cancel_remainder`` reads all three and would raise.
    3. A protective client order id is never in ``_orders``, and
       ``WebullBroker.cancel`` refuses an id it does not hold -- so even a
       leaked one could not be cancelled.
    """
    tree = ast.parse(pathlib.Path(engine_module.__file__).read_text())
    from_submit: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        if isinstance(func, ast.Attribute) and func.attr == "submit":
            from_submit.update(t.id for t in node.targets
                               if isinstance(t, ast.Name))
    sites = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "_cancel_remainder"]
    assert sites, "the AST reader stopped finding the call sites it guards"
    for site in sites:
        arg = site.args[0]
        assert isinstance(arg, ast.Name) and arg.id in from_submit, (
            f"_cancel_remainder is called on line {site.lineno} with something "
            f"other than the return of broker.submit(); a protective order "
            f"reaching it would be cancelled the cycle it was placed")

    venue = FakeVenue()
    b = broker(venue)
    reading = b.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert not isinstance(reading, PlacedOrder)
    for attribute in ("order_id", "is_terminal", "intent", "fills"):
        assert not hasattr(reading, attribute)
    with pytest.raises(BrokerError):
        b.cancel(reading.client_order_id)
    assert venue.cancelled == []


# --------------------------------------------------------------- the switch
def test_the_protective_switch_ships_off_and_is_overridable_by_name():
    """Everything here ships disarmed, and the key follows the one pattern
    ``config.ENV_OVERRIDES`` auto-generates from. A name outside that pattern is
    silently nothing: the operator sets it, the value is coerced and stored, and
    no part of the system looks at it."""
    assert DEFAULTS[PROTECTIVE_ORDERS_KEY] is False
    assert PROTECTIVE_ORDERS_KEY == "protective_orders_enabled"
    from tbot.config import ENV_OVERRIDES
    assert ENV_OVERRIDES["TBOT_PROTECTIVE_ORDERS_ENABLED"] == PROTECTIVE_ORDERS_KEY
    assert protective_orders_armed(DEFAULTS) is False
    assert protective_orders_armed({PROTECTIVE_ORDERS_KEY: True}) is True
    assert protective_orders_armed({}) is False


def test_nothing_is_sent_to_the_venue_while_the_switch_is_off():
    """Every one of the four methods is a no-op while disarmed. Not a cheaper
    path, not a shorter timeout: no request at all."""
    venue = FakeVenue()
    b = broker(venue, enabled=False)

    assert b.protect(OCC, 2, OPENED_AT, 1.00, 0.90).state is ProtectionState.NONE
    assert b.reprice_protection(OCC, OPENED_AT, 1.10, 1.00).state is ProtectionState.NONE
    assert b.release_protection(OCC, OPENED_AT).state is ProtectionState.NONE
    assert b.protection_state(OCC, OPENED_AT).state is ProtectionState.NONE

    assert venue.placed == [] and venue.replaced == [] and venue.cancelled == []
    assert venue.open_calls == 0 and venue.detail_calls == 0


def test_a_none_while_the_switch_is_off_cannot_become_a_placement():
    """``NONE`` is the one state that licenses placing an order, and the
    disarmed methods return it. That pairing is only safe because ``protect``
    refuses while disarmed, so the loop is: read NONE, try to place, be refused,
    nothing sent. It is asserted rather than reasoned about, because the
    opposite reading -- UNKNOWN while off -- would be the honest answer if
    ``protect`` could ever act on it."""
    venue = FakeVenue()
    b = broker(venue, enabled=False)
    reading = b.protection_state(OCC, OPENED_AT)
    assert reading.may_place is True
    assert b.protect(OCC, 2, OPENED_AT, 1.00, 0.90).state is ProtectionState.NONE
    assert venue.placed == []


# ------------------------------------------------------- what protect refuses
def test_an_unreadable_open_book_never_reads_as_unprotected():
    """The mistake this whole state machine exists to refuse.

    ``reconcile`` had to be made to raise rather than return an empty list,
    because "returning an empty list on a network error would declare the venue
    empty". Here the empty answer is worse: it says the position is naked, and
    the cure for naked is to place a sell -- on top of the one already resting.
    One long contract with two sells against it is a naked short the moment the
    first fills.
    """
    venue = FakeVenue(open_orders=RuntimeError("connection reset by peer"))
    b = broker(venue)

    reading = b.protection_state(OCC, OPENED_AT)
    assert reading.state is ProtectionState.UNKNOWN
    assert reading.is_protected is False and reading.may_place is False
    assert reading.stop_price is None and reading.quantity is None

    refused = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90)
    assert refused.state is ProtectionState.UNKNOWN
    assert venue.placed == [], "a second sell was placed on an unreadable book"


def test_a_second_sell_is_never_placed_against_a_position_that_has_one():
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    b = broker(venue)

    reading = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90)

    assert reading.state is ProtectionState.WORKING
    assert reading.stop_price == 1.00 and reading.quantity == 2
    assert venue.placed == []


def test_a_protection_that_has_filled_is_never_replaced_by_a_second_sell():
    """A filled standing sell means the position is closed or closing. Placing
    another under the same id would be a naked short, and the book will not
    catch it: the fill reaches the book through ``reconcile``'s history read,
    which is skipped whenever the cycle budget is short."""
    venue = FakeVenue(open_orders=Resp({"data": [open_row(status="FILLED")]}))
    b = broker(venue)

    seen = b.protection_state(OCC, OPENED_AT)
    assert seen.state is ProtectionState.FILLED

    venue._open = Resp({"data": []})          # it has left the open book
    refused = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90)
    assert refused.state is ProtectionState.FILLED
    assert venue.placed == []


def test_a_stop_of_zero_is_refused_rather_than_sent():
    """Unknown is not zero, and a $0 stop is an instruction to sell at nothing.
    An unknown bid size read as zero once made every order in this system
    unfillable; the same error against a stop price is a giveaway."""
    venue = FakeVenue()
    b = broker(venue)
    for stop, limit in ((0.0, 0.90), (None, 0.90), (float("nan"), 0.90),
                        (1.00, None), (1.00, 0.0), (1.00, float("inf"))):
        reading = b.protect(OCC, 2, OPENED_AT, stop, limit)
        assert reading.state is ProtectionState.UNKNOWN, (stop, limit)
    assert venue.placed == []
    assert venue.open_calls == 0, "the venue was asked before the inputs were checked"


def test_a_quantity_that_is_not_positive_is_refused_before_anything_is_sent():
    venue = FakeVenue()
    b = broker(venue)
    for quantity in (0, -1):
        assert b.protect(OCC, quantity, OPENED_AT,
                         1.00, 0.90).state is ProtectionState.UNKNOWN
    assert venue.placed == []


def test_a_limit_above_the_stop_would_rest_for_ever_and_is_refused():
    """A sell stop-limit whose limit sits above its trigger can never fill: the
    stop fires because the price fell *to* it, and the limit then asks for more
    than that. The venue would report it WORKING, so the dashboard and
    ``protection_state`` would both read protected while the position was naked
    -- which is strictly worse than no protective order at all, because nothing
    would go looking for one."""
    venue = FakeVenue()
    reading = broker(venue).protect(OCC, 2, OPENED_AT,
                                    stop_price=1.00, limit_price=1.20)
    assert reading.state is ProtectionState.UNKNOWN
    assert venue.placed == []


def test_a_naive_opened_at_is_refused_even_while_the_switch_is_off():
    """The id digests the *spelling* of this stamp, so a naive one read back as
    Eastern gives one position two identities and two standing sells. It raises
    with the feature disarmed as well, so the day it is armed is not the day the
    bug is found."""
    naive = OPENED_AT.replace(tzinfo=None)
    for enabled in (True, False):
        b = broker(FakeVenue(), enabled=enabled)
        with pytest.raises(ValueError):
            b.protect(OCC, 2, naive, 1.00, 0.90)


# ------------------------------------------------------------- what it sends
def test_the_payload_is_a_day_sell_to_close_stop_limit_for_the_whole_position():
    """What this adapter sends, asserted against itself.

    The venue's own words, read out of the installed SDK rather than recalled:
    ``OrderType.STOP_LOSS_LIMIT`` and ``OrderTIF.DAY`` are ``EasyEnum`` members
    whose ``__str__`` is the *name*, and ``PositionIntent.SELL_TO_CLOSE`` spells
    itself. The stop field is ``stop_price`` on the SDK's own v1 request builder
    (``palce_order_request.py:62``). Every one of those is documented rather
    than measured: no order of any type has ever been placed through this
    adapter, and the v3 path is a dict passthrough that validates nothing.
    """
    venue = FakeVenue()
    b = broker(venue)
    b.protect(OCC, 2, OPENED_AT, stop_price=1.00, limit_price=0.90)

    sent = venue.placed[0]
    assert sent["client_order_id"] == COID
    assert sent["order_type"] == "STOP_LOSS_LIMIT"
    assert sent["side"] == "SELL"
    assert sent["position_intent"] == "SELL_TO_CLOSE"
    assert sent["time_in_force"] == "DAY", "a sell on an option can only be DAY"
    assert sent["quantity"] == "2", "the protective order covers the whole position"
    assert sent["stop_price"] == "1.00" and sent["limit_price"] == "0.90"
    assert sent["option_strategy"] == "SINGLE"
    leg = sent["legs"][0]
    assert leg["symbol"] == "TSLA" and leg["option_type"] == "CALL"
    assert leg["strike_price"] == "380" and leg["option_expire_date"] == "2026-09-18"
    assert leg["side"] == "SELL"


def test_a_stop_rounds_towards_firing_and_its_limit_towards_filling():
    """Rounding a buy limit to the nearest tick once left it a cent short, so
    orders rested for ever while the strategy believed it was in the market. A
    protective pair has two prices and they round in opposite directions: the
    stop up, which fires sooner, and the limit down, which fills. The invariant
    that the limit never ends up above the stop survives both."""
    venue = FakeVenue()
    b = broker(venue)
    b.protect(OCC, 1, OPENED_AT, stop_price=1.004, limit_price=0.906)
    sent = venue.placed[0]
    assert sent["stop_price"] == "1.01"
    assert sent["limit_price"] == "0.90"
    assert float(sent["limit_price"]) <= float(sent["stop_price"])


def test_a_contract_the_symbol_cannot_reproduce_is_never_sold():
    """The same two-reading guard the entry path uses, with one reading. A
    mis-decomposition that names a contract the venue *does* list would sell
    something no rule approved -- and on a SELL_TO_CLOSE that is a naked short
    rather than an unwanted long."""
    venue = FakeVenue()
    b = broker(venue)
    assert b.protect("NOT-AN-OCC-SYMBOL", 1, OPENED_AT,
                     1.00, 0.90).state is ProtectionState.UNKNOWN
    # TSLA1 is the OCC's non-standard root after a corporate action: its
    # deliverable is not 100 shares, so every number computed above this line
    # describes a different instrument.
    assert b.protect("TSLA1260918C00380000", 1, OPENED_AT,
                     1.00, 0.90).state is ProtectionState.UNKNOWN
    assert venue.placed == []


def test_a_place_the_venue_did_not_confirm_is_unknown_and_never_working():
    """``protect`` deliberately returns a WORKING order -- but only on evidence.
    A 200 whose body says nothing readable about this order is not evidence that
    a sell is resting; it is an unanswered question, and UNKNOWN refuses the
    same follow-on actions while telling the panel the truth."""
    venue = FakeVenue(place=Resp({"data": []}))
    reading = broker(venue).protect(OCC, 2, OPENED_AT, 1.00, 0.90)
    assert reading.state is ProtectionState.UNKNOWN
    assert reading.is_protected is False and reading.may_place is False


def test_a_place_that_raised_leaves_the_question_open_rather_than_unprotected():
    """A timeout on the place is not evidence that nothing reached the venue.
    ``protect`` neither raises nor reports NONE: it returns UNKNOWN, which
    forbids placing a second one, and the next cycle's read of the open book
    settles it."""
    venue = FakeVenue(place=RuntimeError("read timed out"))
    reading = broker(venue).protect(OCC, 2, OPENED_AT, 1.00, 0.90)
    assert reading.state is ProtectionState.UNKNOWN


def test_a_protective_order_is_neither_polled_nor_cancelled_after_placement():
    """The opposite of ``submit`` in the one way that matters. ``submit`` polls
    to terminal and cancels in a ``finally`` so that nothing is left working;
    ``protect`` leaves the order working on purpose, so there is no poll loop
    and no cancel anywhere in it. A cancel in a ``finally`` here would undo the
    feature on the cycle it was built."""
    venue = FakeVenue()
    b = broker(venue)
    b.protect(OCC, 2, OPENED_AT, 1.00, 0.90)
    assert venue.detail_calls == 0, "protect polled an order it means to leave working"
    assert venue.cancelled == [], "protect cancelled the order it had just placed"


# ------------------------------------------------------------- the ratchet
def test_a_ratchet_replaces_one_order_rather_than_placing_a_second():
    """One id, one atomic operation. Cancel-then-place is the design that fails:
    between the cancel and the place the position is naked, and if the place
    fails it stays naked with nobody watching. The id carries no price for this
    reason -- a ratchet amends the order that is already there."""
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    b = broker(venue)

    reading = b.reprice_protection(OCC, OPENED_AT, stop_price=1.20, limit_price=1.10)

    assert reading.state is ProtectionState.WORKING
    assert venue.placed == [], "the ratchet placed a second sell"
    assert venue.cancelled == [], "the ratchet cancelled the order it was amending"
    assert len(venue.replaced) == 1
    sent = venue.replaced[0]
    assert sent["client_order_id"] == COID, "the id survives a ratchet"
    assert sent["stop_price"] == "1.20" and sent["limit_price"] == "1.10"
    assert sent["quantity"] == "2", "the venue's own resting size, never a guess"


def test_a_ratchet_never_walks_a_resting_stop_down():
    """Not losing outranks making. Raising a stop locks in more of a move;
    lowering one widens the loss the position may take, and a transport that
    will quietly do that on request is a gate that can be loosened from
    upstream without anyone deciding to."""
    venue = FakeVenue(open_orders=Resp({"data": [open_row(stop="1.00")]}))
    b = broker(venue)
    reading = b.reprice_protection(OCC, OPENED_AT, stop_price=0.80, limit_price=0.70)
    assert reading.state is ProtectionState.WORKING
    assert venue.replaced == [], "a reprice walked the resting stop down"


def test_a_ratchet_that_changes_nothing_is_not_sent():
    venue = FakeVenue(open_orders=Resp({"data": [open_row(stop="1.00", limit="0.90")]}))
    b = broker(venue)
    reading = b.reprice_protection(OCC, OPENED_AT, stop_price=1.00, limit_price=0.90)
    assert reading.state is ProtectionState.WORKING
    assert venue.replaced == []


def test_a_ratchet_refuses_when_the_venue_does_not_publish_the_resting_size():
    """A replace carries the whole order, size included, and the size that must
    be carried is what is *resting* -- not what was sent. A protective order
    that has partially filled rests for less than it was placed for, and a
    replace that restored the original size would be selling contracts the
    account no longer owns. So an unpublished quantity stops the ratchet, and
    the stop simply stays where it is. The ratchet is the right thing to lose.
    """
    venue = FakeVenue(open_orders=Resp({"data": [open_row(quantity=None)]}))
    b = broker(venue)
    reading = b.reprice_protection(OCC, OPENED_AT, 1.20, 1.10)
    assert reading.state is ProtectionState.WORKING
    assert reading.quantity is None
    assert venue.replaced == []


def test_a_ratchet_on_an_unreadable_or_absent_order_amends_nothing():
    """A replace of an order that is not there is either a silent no-op or an
    error; neither is protection. ``NONE`` and ``TERMINAL`` are for ``protect``
    to act on, and ``UNKNOWN`` is for nobody to act on."""
    for rows in (Resp({"data": []}),
                 Resp({"data": [open_row(status="CANCELLED")]}),
                 RuntimeError("read timed out")):
        venue = FakeVenue(open_orders=rows)
        b = broker(venue)
        b.reprice_protection(OCC, OPENED_AT, 1.20, 1.10)
        assert venue.replaced == [] and venue.placed == []


# ------------------------------------------------------------- the release
def test_a_release_never_cancels_on_an_unreadable_book():
    """A cancel sent on no evidence is a cancel that may hit an order whose
    state nobody knows. Worse, the caller reads the answer as "the position is
    unprotected and free to sell", and sells it -- beside a standing sell that
    was never actually withdrawn."""
    venue = FakeVenue(open_orders=RuntimeError("connection reset by peer"))
    reading = broker(venue).release_protection(OCC, OPENED_AT)
    assert reading.state is ProtectionState.UNKNOWN
    assert venue.cancelled == []


def test_a_release_confirms_the_order_is_gone_before_it_says_so():
    """The reason to release is to sell the position ourselves. A cancel that
    was sent but not confirmed leaves a standing sell that can still fill
    beside our own -- two sells, one position, short after the first fills. So
    the answer is what the open book says *after* the cancel, not what was
    hoped for; and a venue still reporting the order comes back WORKING."""
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}),
                      open_after_cancel=Resp({"data": []}))
    reading = broker(venue).release_protection(OCC, OPENED_AT)
    assert venue.cancelled == [COID]
    assert reading.state is ProtectionState.NONE

    still_there = FakeVenue(open_orders=Resp({"data": [open_row()]}),
                            open_after_cancel=Resp(
                                {"data": [open_row(status="PENDING_CANCEL")]}))
    pending = broker(still_there).release_protection(OCC, OPENED_AT)
    assert pending.state is ProtectionState.WORKING
    assert pending.is_protected is True


def test_a_release_of_nothing_sends_no_cancel():
    venue = FakeVenue(open_orders=Resp({"data": []}))
    reading = broker(venue).release_protection(OCC, OPENED_AT)
    assert reading.state is ProtectionState.NONE
    assert venue.cancelled == []


# ---------------------------------------------------------------- the state
def test_one_read_of_the_open_book_serves_every_position_on_the_cycle():
    """``reconcile`` already reads ``list_order_open`` once a cycle. Asking it
    again per position would put one network round trip per open position on the
    critical path of a 60-second loop that has already produced 157 budget
    breaches in a single session, the worst of them 73.4 seconds."""
    venue = FakeVenue()
    b = broker(venue)
    rows = [open_row(), open_row(coid="somebody-elses-order", status="SUBMITTED")]
    reading = b.protection_state(OCC, OPENED_AT, rows)
    assert reading.state is ProtectionState.WORKING
    assert venue.open_calls == 0, "a supplied book was read and the venue asked anyway"


def test_a_read_that_was_skipped_is_unknown_and_not_an_empty_venue():
    """``reconcile`` already skips a venue call when the cycle budget is short.
    A call that was not made is not an empty venue -- and the supplied-rows path
    is exactly where that confusion would enter, because the caller has an
    obvious empty list to hand over."""
    venue = FakeVenue()
    b = broker(venue)
    assert b.protection_state(OCC, OPENED_AT, None).state is ProtectionState.UNKNOWN
    assert venue.open_calls == 0
    # An empty list is a different claim, and it is the caller's to make.
    assert b.protection_state(OCC, OPENED_AT, []).state is ProtectionState.NONE


def test_the_id_is_the_same_before_and_after_a_ratchet_and_a_restart():
    """No price in the id, so a ratchet finds its own order rather than adding
    one. No counter and no uuid, so a process that restarts and rebuilds its
    book from the ledger computes the same 32 characters."""
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    first = broker(venue).protection_state(OCC, OPENED_AT).client_order_id
    after = broker(venue).reprice_protection(OCC, OPENED_AT, 1.30, 1.20).client_order_id
    restarted = broker(FakeVenue(open_orders=Resp({"data": [open_row()]})))
    assert first == after == restarted.protection_state(
        OCC, OPENED_AT).client_order_id == COID
    # The padded spelling an older ledger row may carry is the same position.
    assert restarted.protection_state(
        "TSLA  260918C00380000", OPENED_AT).client_order_id == COID


def test_the_four_methods_are_not_on_the_broker_abc():
    """The precedent ``health`` set. A broker with these is on the far side of a
    socket; a broker without them **is this process**, and a protective order
    inside the simulator would not survive this process dying and must not
    pretend to. The engine duck-types ``hasattr(broker, "protect")``."""
    for name in ("protect", "reprice_protection", "release_protection",
                 "protection_state"):
        assert not hasattr(Broker, name), (
            f"{name} on the ABC forces the simulator to invent an answer, and "
            f"the answer it would have to invent is 'the position is protected'")
        assert hasattr(WebullBroker, name)

    from tbot.broker.simulator import SimulatedBroker
    for name in ("protect", "reprice_protection", "release_protection",
                 "protection_state"):
        assert not hasattr(SimulatedBroker, name)


# ------------------------------------------------- reading one back off a row
def test_a_discovered_standing_sell_is_recognisable_rather_than_foreign():
    """After a restart the protective order is in the venue's open book and not
    in ours, so ``reconcile`` describes it through ``_describe_foreign`` -- the
    path for an order *somebody else* placed. Described without its order type
    and its stop it is indistinguishable from a stranger's sell against our own
    position, which is the one thing a reader must be able to tell apart."""
    venue = FakeVenue()
    b = broker(venue)
    row = open_row(legs=[{"symbol": "TSLA", "strike_price": "380",
                          "option_expire_date": "2026-09-18",
                          "option_type": "CALL", "side": "SELL",
                          "quantity": "2"}],
                   position_intent="SELL_TO_CLOSE")
    described = b._describe_foreign(row, COID)

    assert described is not None and described.discovered
    assert described.intent.meta["venue_order_type"] == PROTECTIVE_ORDER_TYPE
    assert described.intent.meta["venue_stop_price"] == 1.00
    assert described.intent.meta["protective"] is True
    # The placeholder limit is still a placeholder: a stop is not a limit, and
    # a modelled price must never be quoted as a recorded one.
    assert described.intent.limit_price == 0.90


def test_an_ordinary_foreign_order_is_not_labelled_protective():
    venue = FakeVenue()
    b = broker(venue)
    row = {"client_order_id": "someone-else", "order_status": "SUBMITTED",
           "order_type": "LIMIT", "limit_price": "1.40",
           "legs": [{"symbol": "TSLA", "strike_price": "380",
                     "option_expire_date": "2026-09-18", "option_type": "CALL",
                     "side": "BUY", "quantity": "1"}]}
    described = b._describe_foreign(row, "someone-else")
    assert described is not None
    assert described.intent.meta["protective"] is False
    assert described.intent.meta["venue_stop_price"] is None
