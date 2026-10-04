"""EXV-4a-FOLLOW: a configured commission only ever RAISES the booked fee.

EXV-4a's commission-aware booking replaced the venue's measured fee with the
schedule's whenever a commission was configured. Its docstring said it "only
raises the booked fee"; it did not: the recorded $0.08 sell row, with a commission
of 0.01, booked $0.0729, and live sells (booked $0.07) sit above the schedule's
non-commission sell fee of about $0.0625, so any commission under about $0.008
would have LOWERED every live sell. Review: ``docs/audit/fix-EXV-4a-opus-review.md``,
concern 1. The first rule, ``max(schedule fee, the venue's itemised fee)``, stopped
the lowering and left the commission out whenever the venue's figure was the
larger one (``fix-EXV-4a-FOLLOW-opus-review.md``, concern 1). The rule now, with a
commission configured and none stated by the venue: book ``max(schedule fee, the
venue's itemised fee + commission x contracts)``, labelled modelled. The figures
pinned below are that rule's (EXV-4a-FOLLOW-2); the new cases that name the
mistake itself are in ``test_exv4a_follow2_commission_and_infinity.py``.
"""
import copy
import datetime as dt
import logging

import pytest

from tbot.broker import fees as fees_module
from tbot.broker.base import OrderStatus
from tbot.broker.fees import schedule_for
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
    configured commission never replaces a larger measured fee, and (EXV-4a-
    FOLLOW-2) is not absorbed by it either: the commission is ADDED to the
    itemised rows ($0.085 and $0.09), labelled modelled because the commission
    is inferred."""
    b = fill_broker(commission_per_contract=commission)

    [fill] = fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    assert fill.fees >= 0.08, (
        f"a commission of {commission} lowered the booked sell fee to "
        f"{fill.fees!r}, below the venue's own itemised $0.08")
    assert fill.fees == pytest.approx(0.08 + commission)
    assert fill.fee_basis == "modelled"


def test_a_configured_commission_lowered_the_booked_fee_on_a_live_seven_cent_sell():
    """The live case: a sell the venue itemises at $0.07 with a commission of
    half a cent (schedule about $0.0679) must not fall below $0.07, and books
    the itemised $0.07 plus the half cent."""
    b = fill_broker(commission_per_contract=0.005)

    [fill] = fills(b, sell_row("0.07"), side=Side.SELL)

    assert fill.fees == pytest.approx(0.075)
    assert fill.fee_basis == "modelled"


def test_a_configured_commission_lowered_a_large_itemised_fee():
    """A row itemising $5.00 with the realistic $0.65 commission booked $0.7075
    (lower by $4.29). The venue's larger figure stands, with the commission on
    top of it."""
    b = fill_broker(commission_per_contract=0.65)

    [fill] = fills(b, live_shaped_row(
        [{"type": "REGULATORY_FEE", "actual_value": "5.00"}]))

    assert fill.fees == pytest.approx(5.00 + 0.65)
    assert fill.fee_basis == "modelled"


def test_a_configured_commission_lowered_the_fee_when_set_through_config():
    """The config-key path (adapter given no commission) takes the same floor."""
    fees_module.set_commission_per_contract(0.01)
    b = fill_broker()

    [fill] = fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    assert fill.fees == pytest.approx(0.08 + 0.01)
    assert fill.fee_basis == "modelled"


@pytest.mark.parametrize("shape", ["empty", "absent", "unparsed"])
def test_a_commission_object_shape_let_the_booked_fee_fall(shape):
    """Whatever the venue's commission object looks like (empty, missing, or a
    shape never observed and so never parsed), the booked fee is never below
    the venue's itemised figure plus the configured commission."""
    row = sell_row("0.07")
    record = row["orders"][0]
    if shape == "absent":
        del record["commission"]
    elif shape == "unparsed":
        record["commission"] = {"value": "0.001"}
    b = fill_broker(commission_per_contract=0.005)

    [fill] = fills(b, row, side=Side.SELL)

    assert fill.fees >= 0.07 + 0.005
    assert fill.fee_basis == "modelled"


@pytest.mark.parametrize("commission", [0.65, 1.0])
def test_the_floor_pinned_the_booked_fee_to_the_venue_figure(commission):
    """Over-correction guard (not a guard against the original defect, which
    the tests above carry): the floor is a max, not a pin to the venue's
    figure. When the commission pushes the schedule above the itemised $0.05,
    the schedule's larger fee is what is booked."""
    b = fill_broker(commission_per_contract=commission)
    sched = schedule_for(FILLED_ON, commission=commission)

    [buy] = fills(b, LIVE_FILLED_BUY)

    assert buy.fees == pytest.approx(sched.buy_fees(1))
    assert buy.fees > 0.05
    assert buy.fee_basis == "modelled"


def test_a_floored_fee_was_logged_without_the_venue_figure(caplog):
    """When the venue's figure sets the fee, the line names it (the venue's own
    $0.0800, not the booked $0.0850), once at INFO."""
    b = fill_broker(commission_per_contract=0.005)
    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"):
        fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)
        fills(b, SELL_ROW_EIGHT_CENTS, side=Side.SELL)

    said = [r for r in caplog.records if "commission" in r.getMessage()
            and "modelled" in r.getMessage()]
    assert [r.levelno for r in said] == [logging.INFO, logging.DEBUG]
    assert "itemised" in said[0].getMessage()
    assert "$0.0800" in said[0].getMessage(), (
        "the line does not name the venue figure that was kept")
    assert "$0.0850" in said[0].getMessage(), (
        "the line does not name the figure that was booked")


def test_the_venue_fee_note_misreported_the_booked_figure_when_modelled(caplog):
    """With a commission configured the booked basis is modelled while the
    venue itemised a fee ($0.05 on the live buy). The note must say the booked
    figure is from the schedule, name both numbers, and give the signed
    difference as booked minus venue -- not call it venue-recorded.

    (The docstring that once called this branch unreachable is prose and has no
    behavioural guard; this test pins the line the branch writes.)"""
    b = fill_broker(commission_per_contract=0.65)
    fs = fills(b, LIVE_FILLED_BUY)
    assert fs[0].fee_basis == "modelled"
    booked = sum(f.fees for f in fs)
    with caplog.at_level(logging.INFO, logger="tbot.broker.webull"):
        b._say_venue_fee(LIVE_FILLED_BUY, COID, fs)
    [line] = [r.getMessage() for r in caplog.records
              if "the venue reports fees" in r.getMessage()]
    assert "from the fee schedule" in line
    assert "venue-recorded" not in line
    assert "$0.0500" in line
    assert f"charges ${booked:.4f}" in line
    assert f"${booked - 0.05:+.4f}" in line
    assert booked > 0.05 and f"+{booked - 0.05:.4f}" in line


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
