"""EXV-4a: ``lot_is_clear`` fails closed (N1) and a configured commission is
never dropped by the venue's itemised fee (N3).

Design: ``docs/audit/research/exits-v2-resting-stop.md`` sections 2.7 and 5.1
(items B1 and B3). Neither item arms anything: B1 has no caller in ``src/`` and
B3 is inert unless a commission is configured, so there is no switch -- the
golden test proves, on recorded rows, that every booking made with no
commission configured is byte-identical to what the adapter produced before
this group. (A request-payload pin was dropped: neither item touches
``_order_payload``, so no mutation of this group's code could fail it.)
"""
import copy
import datetime as dt
import logging

import pytest

from tbot.broker import fees as fees_module
from tbot.broker.base import OrderStatus, protective_client_order_id
from tbot.broker.fees import schedule_for
from tbot.broker.webull import VENUE
from tbot.risk.order import Side
from tests.test_exv1_fill_epoch_and_fees import (
    SELL_ROW_EIGHT_CENTS,
    TRADING_TS,
    intent,
    live_shaped_row,
)
from tests.test_exv1_fill_epoch_and_fees import (
    broker as fill_broker,
)
from tests.test_exv1_generations_and_adoption import (
    OCC,
    OPENED_AT,
    FakeVenue,
    Resp,
    _NotPresentError,
)
from tests.test_exv1_generations_and_adoption import broker as lot_broker
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

COID = "c" * 32
FILLED_ON = dt.date(2026, 9, 21)     # LIVE_FILLED_BUY's own fill date


def fills(b, row, *, side=Side.BUY):
    return b._fills_from_row(row, intent(side=side), OrderStatus.FILLED,
                             TRADING_TS, COID)


# ------------------------------------------------------------------- B1 / N1
def test_omitting_the_accepted_generations_cleared_a_lot():
    """Generation 0 cancelled, generation 1 answers "Order not present", and
    the caller said **nothing** about which generations were accepted.

    Silence is not "none were accepted". Read that way, the 417 on a
    generation that *was* sent became TERMINAL, the lot read clear, and a
    second protective sell could land on top of an order that might still be
    resting under an id this code merely failed to read. Omitting the set
    means *unknown*, so the answer is ``None`` (ask again), never ``True``.
    """
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={
            gen0_id: Resp({"orders": [{"client_order_id": gen0_id,
                                       "order_status": "CANCELLED"}]}),
            gen1_id: _NotPresentError(),
        })
    b = lot_broker(venue, protective_orders_enabled=True,
                   protective_venue_budget_limit_60s=1000)

    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=1)

    assert result is None, (
        "no accepted-generations set was supplied, so the venue's 'Order "
        "not present' on generation 1 cannot be read as proof it was never "
        f"sent; the lot must not read clear (got {result!r})")


# ------------------------------------------------------------------- B3 / N3
def test_a_configured_commission_was_dropped_by_the_venue_fee():
    """A commission of $0.65 a contract is configured, and the venue's row
    itemises only regulatory and clearing fees (its ``commission`` object is
    empty). Booking the row's $0.05 as ``venue_recorded`` dropped the
    commission altogether: the fee the book charged was a fraction of what
    the agreement says the trade costs.

    The commission is booked, labelled ``modelled``, for a buy and for a sell:
    the schedule's fee (commission included) or, where the venue's own figure
    is the larger, the venue's itemised rows PLUS the commission (EXV-4a-
    FOLLOW-2: the sell's itemised $0.08 + $0.65 = $0.73 is above the
    schedule's $0.7129, and the commission must not be absorbed by it).
    """
    b = fill_broker(commission_per_contract=0.65)
    sched = schedule_for(FILLED_ON, commission=0.65)

    [buy] = fills(b, LIVE_FILLED_BUY)
    assert buy.fee_basis == "modelled", (
        "the venue stated no commission and one is configured, so the "
        "row's $0.05 is not the whole fee and must not be called "
        "venue_recorded")
    assert buy.fees == pytest.approx(sched.buy_fees(1))
    assert buy.fees > 0.65, "the configured commission was not in the fee"

    [sell] = fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)
    assert sell.fee_basis == "modelled"
    notional = sell.price * 100.0
    assert sell.fees == pytest.approx(
        max(sched.sell_fees(1, notional), 0.08 + 0.65))
    assert sell.fees == pytest.approx(0.73)
    assert sell.fees > 0.65


@pytest.mark.parametrize("shape", ["empty", "absent", "unparsed"])
def test_an_empty_commission_object_was_read_as_a_stated_zero(shape):
    """``"commission": {}`` (the live shape), a row with no ``commission``
    key at all, and a non-empty object whose shape has never been observed
    must each leave a configured commission *unpaid by the venue figure*.

    An empty object is the venue saying nothing, not the venue saying $0.00;
    reading it as the latter is "unknown is not zero" inverted. A non-empty
    object is not parsed (its shape has never been seen), so it cannot vouch
    for the commission either: the model is booked, labelled as such.
    """
    row = live_shaped_row([{"type": "REGULATORY_FEE", "actual_value": "0.02"},
                           {"type": "CLEARING_FEE", "actual_value": "0.03"}])
    record = row["orders"][0]
    assert record["commission"] == {}, "the live row states an empty object"
    if shape == "absent":
        del record["commission"]
    elif shape == "unparsed":
        record["commission"] = {"value": "0.65"}
    b = fill_broker(commission_per_contract=0.65)

    [fill] = fills(b, row)

    assert fill.fee_basis == "modelled", (
        f"commission object {shape!r} was accepted as the venue stating the "
        "fee, and the configured commission vanished from the booking")
    assert fill.fees == pytest.approx(
        schedule_for(FILLED_ON, commission=0.65).buy_fees(1))


def test_a_commission_set_in_config_was_dropped_by_the_venue_fee():
    """The commission is also configured through the ``commission_per_contract``
    config key, which stamps every schedule when the adapter is given none.
    That is the same configured commission and must be honoured the same way.
    """
    fees_module.set_commission_per_contract(0.65)
    b = fill_broker()   # commission_per_contract=None: the config key applies

    [fill] = fills(b, LIVE_FILLED_BUY)

    assert fill.fee_basis == "modelled"
    assert fill.fees == pytest.approx(schedule_for(FILLED_ON).buy_fees(1))
    assert fill.fees > 0.65


def test_a_dropped_commission_was_logged_every_minute_or_never(caplog):
    """The fallback says why, once per (order, contracts) at INFO; the history
    endpoint returns the same row every cycle, so later reads are DEBUG."""
    b = fill_broker(commission_per_contract=0.65)
    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"):
        fills(b, LIVE_FILLED_BUY)
        fills(b, LIVE_FILLED_BUY)
        fills(b, LIVE_FILLED_BUY)

    said = [r for r in caplog.records if "commission" in r.getMessage()
            and "modelled" in r.getMessage()]
    assert len(said) == 3
    assert [r.levelno for r in said] == [logging.INFO, logging.DEBUG,
                                         logging.DEBUG], (
        "the reason was not stated exactly once at INFO")


@pytest.mark.parametrize("commission", [None, 0.0])
def test_the_live_filled_buy_still_books_venue_recorded_without_a_commission(
        commission):
    """Regression: with no commission configured (the paper default, ``None``,
    and an explicit ``0.0``) the captured live row is booked exactly as
    before -- the venue's own $0.05, ``venue_recorded``."""
    b = fill_broker(commission_per_contract=commission)

    [buy] = fills(b, LIVE_FILLED_BUY)
    [sell] = fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    assert (buy.fees, buy.fee_basis) == (0.05, "venue_recorded")
    assert (sell.fees, sell.fee_basis) == (0.08, "venue_recorded")


# Captured from the adapter as it stood before this group (base_tsla 2e90e0d),
# on the recorded rows, with no commission configured.
GOLDEN_BOOKINGS = {
    "buy_live": (0.05, "venue_recorded", 1),
    "sell_8c": (0.08, "venue_recorded", -1),
    "buy_nofee": (0.05750000000000001, "modelled", 1),
    "sell_nofee": (0.06289120000000001, "modelled", -1),
    "buy_zero": (0.0, "venue_recorded", 1),
}


def test_the_bookings_with_no_commission_configured_changed():
    """Differential: every recorded row books byte-identically to the figures
    captured before B1/B3 -- same fee, same basis, same quantity."""
    b = fill_broker()
    rows = {
        "buy_live": (LIVE_FILLED_BUY, Side.BUY),
        "sell_8c": (SELL_ROW_EIGHT_CENTS, Side.SELL),
        "buy_nofee": (live_shaped_row([]), Side.BUY),
        "sell_nofee": (live_shaped_row([], side="SELL"), Side.SELL),
        "buy_zero": (live_shaped_row(
            [{"type": "X", "actual_value": "0"}]), Side.BUY),
    }
    got = {}
    for name, (row, side) in rows.items():
        [f] = fills(b, copy.deepcopy(row), side=side)
        got[name] = (f.fees, f.fee_basis, f.quantity)
    assert got == GOLDEN_BOOKINGS


def test_an_explicit_empty_accepted_set_was_read_as_unknown():
    """The other half of the N1 contract. A caller that *positively knows* no
    generation was ever sent passes ``frozenset()``, and then the venue's
    "Order not present" on the burned counter is proof of absence: the lot is
    clear. Treating an empty set like an omitted one (falsy -> unknown) would
    make the lot unclearable for ever, the EX-B N2 mistake returning through
    the N1 fix.
    """
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    venue = FakeVenue(
        open_orders=Resp({"data": []}),
        details={gen0_id: _NotPresentError(), gen1_id: _NotPresentError()})
    b = lot_broker(venue, protective_orders_enabled=True,
                   protective_venue_budget_limit_60s=1000)

    result = b.lot_is_clear(OCC, OPENED_AT, max_gen=1,
                            accepted_generations=frozenset())

    assert result is True, (
        "the caller said no generation was accepted, so 'Order not present' "
        f"on every counter is proof the lot is clear (got {result!r})")
