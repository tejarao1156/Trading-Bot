"""EXV-4a-FOLLOW: a configured commission only ever RAISES the booked fee.

EXV-4a's commission-aware booking replaced the venue's measured fee with the
schedule's whenever a commission was configured. Its docstring said it "only
raises the booked fee"; it did not: the recorded $0.08 sell row, with a commission
of 0.01, booked $0.0729, and live sells (booked $0.07) sit above the schedule's
non-commission sell fee of about $0.0625, so any commission under about $0.008
would have LOWERED every live sell. Review: ``docs/audit/fix-EXV-4a-opus-review.md``,
concern 1. The rule now: with a commission configured and none stated by the
venue, book ``max(schedule fee, the venue's itemised fee)``, labelled modelled.
"""
import copy
import datetime as dt
import logging

import pytest

from tbot.broker import fees as fees_module
from tbot.broker.base import OrderStatus, protective_client_order_id
from tbot.broker.fees import schedule_for
from tbot.broker.webull import VENUE, WebullBroker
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
from tests.test_exv4a_fail_closed_lot_and_commission import GOLDEN_BOOKINGS
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

COID = "d" * 32
FILLED_ON = dt.date(2026, 9, 21)


def fills(b, row, *, side=Side.BUY, coid=COID):
    return b._fills_from_row(row, intent(side=side), OrderStatus.FILLED,
                             TRADING_TS, coid)


def sell_row(itemised: str):
    return live_shaped_row([{"type": "REGULATORY_FEE", "actual_value": itemised}],
                           side="SELL")


def test_the_schedules_own_sell_fee_is_below_the_live_seven_cents():
    """Guards the premise of this group: the live sells book $0.07 while the
    schedule's sell without a commission is lower, so a small commission put
    the schedule *under* the venue's own figure."""
    sched = schedule_for(FILLED_ON, commission=0.0)
    price = fills(fill_broker(), SELL_ROW_EIGHT_CENTS, side=Side.SELL)[0].price
    assert price > 0
    assert sched.sell_fees(1, price * 100.0) < 0.07


@pytest.mark.parametrize("commission", [0.005, 0.01])
def test_a_configured_commission_lowered_the_booked_fee(commission):
    """The $0.08 sell row with a small commission configured booked $0.0679
    (0.005) and $0.0729 (0.01): less than the $0.08 the venue itemised. A
    configured commission is a floor under the fee, never a replacement for a
    larger measured one. The booked fee is the larger of the two, labelled
    modelled because the commission is inferred."""
    b = fill_broker(commission_per_contract=commission)

    [fill] = fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    assert fill.fees >= 0.08, (
        f"a commission of {commission} lowered the booked sell fee to "
        f"{fill.fees!r}, below the venue's own itemised $0.08")
    assert fill.fees == pytest.approx(0.08)
    assert fill.fee_basis == "modelled"


def test_a_configured_commission_lowered_the_booked_fee_on_a_live_seven_cent_sell():
    """The live case: a sell the venue itemises at $0.07 with a commission of
    half a cent (schedule about $0.0679) must stay at $0.07."""
    b = fill_broker(commission_per_contract=0.005)

    [fill] = fills(b, sell_row("0.07"), side=Side.SELL)

    assert fill.fees == pytest.approx(0.07)
    assert fill.fee_basis == "modelled"


def test_a_configured_commission_lowered_a_large_itemised_fee():
    """A row itemising $5.00 with the realistic $0.65 commission booked $0.7075
    (lower by $4.29). The venue's larger figure stands."""
    b = fill_broker(commission_per_contract=0.65)

    [fill] = fills(b, live_shaped_row(
        [{"type": "REGULATORY_FEE", "actual_value": "5.00"}]))

    assert fill.fees == pytest.approx(5.00)
    assert fill.fee_basis == "modelled"


def test_a_configured_commission_lowered_the_fee_when_set_through_config():
    """The config-key path (adapter given no commission) takes the same floor."""
    fees_module.set_commission_per_contract(0.01)
    b = fill_broker()

    [fill] = fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    assert fill.fees == pytest.approx(0.08)
    assert fill.fee_basis == "modelled"


@pytest.mark.parametrize("shape", ["empty", "absent", "unparsed"])
def test_a_commission_object_shape_let_the_booked_fee_fall(shape):
    """Whatever the venue's commission object looks like (empty, missing, or a
    shape never observed and so never parsed), the booked fee is never below
    the venue's itemised figure."""
    row = sell_row("0.07")
    record = row["orders"][0]
    if shape == "absent":
        del record["commission"]
    elif shape == "unparsed":
        record["commission"] = {"value": "0.001"}
    b = fill_broker(commission_per_contract=0.005)

    [fill] = fills(b, row, side=Side.SELL)

    assert fill.fees >= 0.07
    assert fill.fee_basis == "modelled"


@pytest.mark.parametrize("commission", [0.0, 0.65, 1.0])
def test_the_schedule_fee_still_wins_when_it_is_the_larger(commission):
    """The floor is a max, not a pin to the venue's figure: a commission that
    pushes the schedule above the itemised fee still raises it."""
    b = fill_broker(commission_per_contract=commission)
    sched = schedule_for(FILLED_ON, commission=commission)

    [buy] = fills(b, LIVE_FILLED_BUY)

    if commission == 0.0:
        assert (buy.fees, buy.fee_basis) == (0.05, "venue_recorded")
    else:
        assert buy.fees == pytest.approx(sched.buy_fees(1))
        assert buy.fees > 0.05
        assert buy.fee_basis == "modelled"


def test_a_floored_fee_was_logged_without_the_venue_figure(caplog):
    """When the venue's figure stands, the line names it, once at INFO."""
    b = fill_broker(commission_per_contract=0.005)
    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"):
        fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)
        fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    said = [r for r in caplog.records if "commission" in r.getMessage()
            and "modelled" in r.getMessage()]
    assert [r.levelno for r in said] == [logging.INFO, logging.DEBUG]
    assert "itemised" in said[0].getMessage()
    assert "0.0800" in said[0].getMessage(), (
        "the line does not name the venue figure that was kept")


def test_the_venue_fee_note_said_its_modelled_branch_could_not_be_reached(caplog):
    """_say_venue_fee's modelled branch IS reached once a commission is
    configured (the booked basis is modelled while the venue itemised a fee);
    its docstring said it could not be."""
    b = fill_broker(commission_per_contract=0.65)
    fs = fills(b, LIVE_FILLED_BUY)
    assert fs[0].fee_basis == "modelled"
    with caplog.at_level(logging.INFO, logger="tbot.broker.webull"):
        b._say_venue_fee(LIVE_FILLED_BUY, COID, fs)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "from the fee schedule" in text
    doc = WebullBroker._say_venue_fee.__doc__ or ""
    assert "not a case this row can reach" not in doc
    assert "always ``\"venue_recorded\"``" not in doc


@pytest.mark.parametrize("commission", [None, 0.0])
def test_the_bookings_with_no_commission_changed_byte_for_byte(commission):
    """Differential: with no commission the captured rows book exactly as
    before, 0 differences."""
    b = fill_broker(commission_per_contract=commission)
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


# ------------------------------------------------- lot_is_clear convention
def _burned_counter_venue():
    gen0_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 0)
    gen1_id = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)
    return FakeVenue(
        open_orders=Resp({"data": []}),
        details={
            gen0_id: Resp({"orders": [{"client_order_id": gen0_id,
                                       "order_status": "CANCELLED"}]}),
            gen1_id: _NotPresentError(),
        })


def may_sell(answer) -> bool:
    """The intended calling convention: only ``True`` is permission. ``False``
    (something rests) and ``None`` (could not tell, ask again) both wait."""
    return answer is True


def test_a_none_answer_from_lot_is_clear_was_read_as_permission_to_sell():
    """With the accepted set omitted the answer is ``None`` -- neither True nor
    False. A caller written ``if answer is False: wait`` treats None as
    permission and sells into a lot that may still rest an order. The
    convention is ``answer is True`` to sell; everything else waits."""
    b = lot_broker(_burned_counter_venue(), protective_orders_enabled=True,
                   protective_venue_budget_limit_60s=1000)

    omitted = b.lot_is_clear(OCC, OPENED_AT, max_gen=1)

    assert omitted is None
    assert (omitted is False) is False, "None is not False"
    assert may_sell(omitted) is False, "None must wait, never permit"

    b2 = lot_broker(_burned_counter_venue(), protective_orders_enabled=True,
                    protective_venue_budget_limit_60s=1000)
    # The caller positively knows generation 0 was accepted and generation 1
    # (the burned counter) never was: the 417 on 1 is proof of absence.
    known = b2.lot_is_clear(OCC, OPENED_AT, max_gen=1,
                            accepted_generations=frozenset({0}))
    assert may_sell(known) is True


def test_lot_is_clear_docstring_says_none_is_never_permission():
    doc = WebullBroker.lot_is_clear.__doc__ or ""
    assert "never permission" in doc
    assert "is True" in doc
