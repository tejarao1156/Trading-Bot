"""EXV-4a-FOLLOW-2: a configured commission is ADDED to the venue's itemised fee,
and a fee that sums to infinity is not a fee.

Review: ``docs/audit/fix-EXV-4a-FOLLOW-opus-review.md``, concerns 1, 2 and 3.

**The defect (latent: no commission is configured on the live bot).** EXV-4a-
FOLLOW booked ``max(schedule fee, venue itemised fee)`` once a commission was
configured. The itemised rows are regulatory and clearing charges; the
commission is not among them. So whenever the venue's figure was the larger one
the booked fee was the venue's itemised sum again, with the commission missing,
only relabelled ``modelled``. Replaying the 88 live fills with a commission, all
20 venue-recorded sells booked below ``itemised + commission`` (up to $0.007995 a
contract; at 0.001 or 0.005 a sell booked exactly $0.07 with the commission
absent). The rule is now ``max(schedule fee, itemised + commission x contracts)``,
per leg.

**Bundled.** ``_venue_itemised_fee`` refused each non-finite entry but not a
non-finite total: two entries of ``"1e308"`` summed to ``inf`` and were booked as
``venue_recorded`` (already so with no commission). The fallback is the modelled
schedule, labelled modelled: unknown never becomes a number. And the log lines
named the wrong figure ("from the fee schedule" when the venue's own sum had set
the fee) and, on the booking line, were never checked for the itemised figure
they print.

Every test is named after the mistake it stops coming back.
"""
import copy
import datetime as dt
import logging
import math
from dataclasses import replace

import pytest

from tbot.broker import fees as fees_module
from tbot.broker.base import OrderStatus
from tbot.broker.fees import schedule_for
from tbot.broker.webull import _venue_itemised_fee, _venue_reported_fees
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
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

COID = "e" * 32
FILLED_ON = dt.date(2026, 9, 21)     # LIVE_FILLED_BUY's own fill date
WEBULL_LOG = "tbot.broker.webull"


def fills(b, row, *, side=Side.BUY, coid=COID):
    return b._fills_from_row(copy.deepcopy(row), intent(side=side),
                             OrderStatus.FILLED, TRADING_TS, coid)


def sell_row(*entries: str):
    return live_shaped_row(
        [{"type": "REGULATORY_FEE", "actual_value": v} for v in entries],
        side="SELL")


def contracts_row(n: int, *entries: str, side: str = "BUY"):
    """The live row with ``n`` contracts filled and the given itemised entries."""
    row = live_shaped_row(
        [{"type": "REGULATORY_FEE", "actual_value": v} for v in entries],
        side=side)
    record = row["orders"][0]
    record["filled_quantity"] = str(n)
    record["total_quantity"] = str(n)
    record["legs"][0]["quantity"] = str(n)
    return row


def overflow_row(side: str = "BUY"):
    """Two finite entries whose SUM overflows to infinity."""
    return live_shaped_row(
        [{"type": "REGULATORY_FEE", "actual_value": "1e308"},
         {"type": "CLEARING_FEE", "actual_value": "1e308"}], side=side)


def expected(commission: float, itemised: float, side: Side, n: int, price: float):
    """The rule, derived here from the schedule, not read from the adapter."""
    sched = schedule_for(FILLED_ON, commission=commission)
    schedule_fee = (sched.buy_fees(n) if side is Side.BUY
                    else sched.sell_fees(n, price * 100.0 * n))
    return max(schedule_fee, itemised + commission * n), schedule_fee


# --------------------------------------------------------------- the defect
COMMISSIONS = [0.001, 0.005, 0.0079, 0.01, 0.65, 1.0]

# Every case here is one where the venue's itemised sum is ABOVE the schedule's
# own non-commission fee ($0.0575 a buy, about $0.062-0.064 a live sell), so
# the schedule alone cannot cover ``itemised + commission`` and the old
# ``max(schedule, itemised)`` rule booked less than the new one at EVERY
# commission. The test asserts that premise, so a case added here that the old
# rule would also pass fails loudly instead of sitting green and decorative.
# The captured live buy ($0.05, below the schedule's $0.0575) cannot be one of
# them, at any commission: it is the over-correction guard further down.
CASES = {
    "buy_8c": (contracts_row(1, "0.08"), Side.BUY, 0.08),
    "sell_7c": (sell_row("0.07"), Side.SELL, 0.07),
    "sell_8c": (SELL_ROW_EIGHT_CENTS, Side.SELL, 0.08),
}


@pytest.mark.parametrize("commission", COMMISSIONS)
@pytest.mark.parametrize("name", sorted(CASES))
def test_a_configured_commission_was_dropped_when_the_venue_figure_was_larger(
        name, commission):
    """The $0.07 live sell with a commission of 0.001 or 0.005 booked exactly
    $0.07: the venue's regulatory and clearing sum, the commission nowhere in
    it, labelled modelled. The booked fee is the commission ADDED to the
    itemised rows, or the schedule's own fee when that is larger -- never below
    either."""
    row, side, itemised = CASES[name]
    b = fill_broker(commission_per_contract=commission)

    [fill] = fills(b, row, side=side)

    want, schedule_fee = expected(commission, itemised, side, 1, fill.price)
    old_rule = max(schedule_fee, itemised)       # what the commission-less floor booked
    assert old_rule < itemised + commission - 1e-12, (
        f"{name} at a commission of {commission}: the schedule's "
        f"${schedule_fee:.4f} already covers the itemised figure plus the "
        "commission, so this case cannot tell the old rule from the new one")
    assert fill.fees >= itemised + commission - 1e-12, (
        f"{name} at a commission of {commission}: booked {fill.fees!r}, below "
        f"the venue's itemised {itemised} plus the commission -- the "
        "commission was dropped")
    assert fill.fees >= schedule_fee - 1e-12
    assert fill.fees == pytest.approx(want)
    assert fill.fee_basis == "modelled"


def test_the_seven_cent_sell_booked_exactly_seven_cents_with_a_commission():
    """The headline measurement, pinned as figures: at 0.001 and 0.005 a
    commission is added on top of the venue's $0.07."""
    for commission, want in ((0.001, 0.071), (0.005, 0.075)):
        b = fill_broker(commission_per_contract=commission)
        [fill] = fills(b, sell_row("0.07"), side=Side.SELL)
        assert fill.fees == pytest.approx(want), (commission, fill.fees)


def test_a_commission_was_charged_once_for_an_order_of_three_contracts():
    """The commission is per contract and the itemised fee is the order's own
    total. Three contracts at a commission of 0.01 against an itemised $0.50
    book $0.53, not $0.51 (one contract's commission) and not $0.50."""
    b = fill_broker(commission_per_contract=0.01)

    [fill] = fills(b, contracts_row(3, "0.50"))

    assert fill.quantity == 3
    assert fill.fees == pytest.approx(0.50 + 3 * 0.01), (
        "the commission was not multiplied by the contract count")
    assert fill.fee_basis == "modelled"


def test_a_commission_set_through_config_was_dropped_when_the_venue_figure_was_larger():
    """The adapter given no commission takes the config key's, and that is the
    same configured commission."""
    fees_module.set_commission_per_contract(0.005)
    b = fill_broker()

    [fill] = fills(b, sell_row("0.07"), side=Side.SELL)

    assert fill.fees == pytest.approx(0.075)
    assert fill.fee_basis == "modelled"


@pytest.mark.parametrize("shape", ["empty", "absent", "unparsed"])
def test_a_commission_object_shape_let_the_commission_vanish_from_a_larger_fee(shape):
    """Whatever the venue's commission object looks like (empty, missing, or a
    shape never observed and so never parsed), the configured commission is on
    top of the itemised figure."""
    row = sell_row("0.07")
    record = row["orders"][0]
    if shape == "absent":
        del record["commission"]
    elif shape == "unparsed":
        record["commission"] = {"value": "0.001"}
    b = fill_broker(commission_per_contract=0.005)

    [fill] = fills(b, row, side=Side.SELL)

    assert fill.fees == pytest.approx(0.075)


@pytest.mark.parametrize("commission", COMMISSIONS)
def test_the_schedule_won_where_the_venue_figure_plus_commission_is_smaller(
        commission):
    """Over-correction guard (the defect itself is carried by the tests above,
    which the old rule fails): the booking is a max, not a sum of the two models
    and not the venue's figure plus the commission alone. The captured live buy
    itemises $0.05, below the schedule's own $0.0575, so at every commission the
    schedule's fee (which carries the commission too) is the larger of the two
    and is booked. Both over-corrections fail here: summing the two models books
    the itemised fee and the commission on top of the schedule's own, and
    dropping the schedule as a floor books $0.0075 less than it."""
    b = fill_broker(commission_per_contract=commission)

    [fill] = fills(b, LIVE_FILLED_BUY)

    schedule_fee = schedule_for(FILLED_ON, commission=commission).buy_fees(1)
    assert 0.05 + commission < schedule_fee - 1e-12, (
        "the premise of this case: itemised plus commission is below the schedule")
    assert fill.fees == pytest.approx(schedule_fee), (
        f"booked {fill.fees!r}, the schedule's fee is {schedule_fee!r}")
    assert fill.fees < 0.05 + commission + schedule_fee, (
        "schedule and itemised were summed")
    assert fill.fee_basis == "modelled"


def test_the_commission_floor_swept_every_shape_and_booked_below_itemised_plus_commission():
    """A sweep over commission x side x contracts x itemised: the booked fee is
    never below the schedule or the itemised rows plus the commission, equals
    the larger of the two, and is labelled modelled."""
    violations = []
    for commission in (0.001, 0.005, 0.0079, 0.01, 0.1, 0.65, 1.0):
        b = fill_broker(commission_per_contract=commission)
        for side in (Side.BUY, Side.SELL):
            for n in (1, 2, 5, 10):
                for entries in (("0.02", "0.03"), ("0.07",), ("0.08",),
                                ("1.00",), ("0.00",), ("25.00",)):
                    itemised = sum(float(e) for e in entries)
                    row = contracts_row(n, *entries,
                                        side="BUY" if side is Side.BUY else "SELL")
                    [fill] = fills(b, row, side=side)
                    want, schedule_fee = expected(commission, itemised, side, n,
                                                  fill.price)
                    ok = (fill.fees >= itemised + commission * n - 1e-12
                          and fill.fees >= schedule_fee - 1e-12
                          and fill.fees == pytest.approx(want)
                          and fill.fee_basis == "modelled")
                    if not ok:
                        violations.append((commission, side.name, n, entries,
                                           fill.fees, want))
    assert violations == [], violations[:5]


# -------------------------------------------------- the infinity (bundled)
@pytest.mark.parametrize("commission", [None, 0.0, 0.01])
def test_two_huge_venue_fee_entries_summed_to_infinity_and_were_booked(commission):
    """``_venue_itemised_fee`` refused each non-finite entry, not a non-finite
    total: two entries of ``"1e308"`` are each finite and sum to ``inf``. The
    book charged ``inf`` and called it venue-recorded. A fee the venue's row
    cannot supply is unknown, so the schedule is booked, labelled modelled."""
    b = fill_broker(commission_per_contract=commission)

    [fill] = fills(b, overflow_row())

    assert math.isfinite(fill.fees), f"booked {fill.fees!r} in fees"
    assert fill.fee_basis == "modelled", (
        "an unusable venue figure was labelled as the venue's own")
    sched = schedule_for(FILLED_ON, commission=commission or 0.0)
    assert fill.fees == pytest.approx(sched.buy_fees(1))


def test_an_overflowing_itemised_sum_was_read_as_a_venue_fee_by_both_readers():
    """``_venue_itemised_fee`` booked it and ``_venue_reported_fees`` logged it;
    the two readers must agree that there is no usable figure, or the log
    reports a venue fee of ``$inf`` beside a booking that never used it."""
    row = overflow_row()
    assert _venue_itemised_fee(row) is None
    assert _venue_reported_fees(row) is None


def test_a_sum_that_stays_finite_is_still_the_venues_figure():
    """Over-correction guard for the finite check: 2 x 1e300 is large and
    finite, and the rule is about infinity, not size."""
    row = live_shaped_row(
        [{"type": "REGULATORY_FEE", "actual_value": "1e300"},
         {"type": "CLEARING_FEE", "actual_value": "1e300"}])
    assert _venue_itemised_fee(row) == pytest.approx(2e300)


def test_an_overflowing_sell_with_a_commission_was_booked_as_the_venue_figure():
    """The commission branch needs a stated figure to floor against; with none
    usable the whole fee is the schedule's, commission included."""
    b = fill_broker(commission_per_contract=0.01)

    [fill] = fills(b, overflow_row(side="SELL"), side=Side.SELL)

    sched = schedule_for(FILLED_ON, commission=0.01)
    assert fill.fees == pytest.approx(sched.sell_fees(1, fill.price * 100.0))
    assert fill.fee_basis == "modelled"


def test_the_overflow_booking_line_called_a_non_finite_sum_a_row_that_itemised_none(
        caplog):
    """The fallback line said "the venue's own row itemised none" for a row that
    itemised two entries. Say what happened."""
    b = fill_broker(commission_per_contract=None)
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(b, overflow_row())

    [line] = [r.getMessage() for r in caplog.records
              if "booked at" in r.getMessage()]
    assert "itemised none" not in line
    assert "not finite" in line


def test_the_venue_note_was_written_for_a_fee_the_book_never_used(caplog):
    """No ``the venue reports fees of $inf`` line for a figure that is not a
    number: nothing is said, and nothing raises."""
    b = fill_broker(commission_per_contract=0.01)
    row = overflow_row()
    fs = fills(b, row)
    with caplog.at_level(logging.INFO, logger=WEBULL_LOG):
        b._say_venue_fee(row, COID, fs)
    assert [r for r in caplog.records
            if "the venue reports fees" in r.getMessage()] == []


# --------------------------------------------------------------- the log
def booking_lines(caplog):
    return [r for r in caplog.records if r.name == WEBULL_LOG
            and "booked at" in r.getMessage() and "commission" in r.getMessage()
            and "modelled" in r.getMessage()]


def test_the_booking_line_passed_zero_for_the_itemised_figure(caplog):
    """The line prints the venue's itemised figure beside the booked one.
    Passing ``0.0`` in its place left every test green (EXV-4a-FOLLOW review,
    concern 3): the $0.0700 below is the venue's, the $0.0750 is the booked."""
    b = fill_broker(commission_per_contract=0.005)
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(b, sell_row("0.07"), side=Side.SELL)

    [line] = [r.getMessage() for r in booking_lines(caplog)]
    assert "$0.0700" in line, "the venue's itemised figure is not in the line"
    assert "$0.0750" in line, "the booked figure is not in the line"


def test_the_booking_line_said_the_schedule_when_the_venue_figure_plus_commission_won(
        caplog):
    """The line has to name the figure that actually set the fee. Here the
    itemised $0.07 plus the commission ($0.075) is above the schedule's
    $0.0679, so the schedule did not set it."""
    b = fill_broker(commission_per_contract=0.005)
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(b, sell_row("0.07"), side=Side.SELL)

    [line] = [r.getMessage() for r in booking_lines(caplog)]
    assert "plus the configured commission" in line
    assert "fee schedule's own" not in line
    assert "$0.0679" in line, "the schedule's lower figure is not stated"


def test_the_booking_line_said_the_venue_figure_when_the_schedule_won(caplog):
    """The mirror image: a $0.05 itemised buy at a commission of 0.65 is
    booked at the schedule's $0.7075, above the itemised plus commission
    ($0.70), and the line must say the schedule set it."""
    b = fill_broker(commission_per_contract=0.65)
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(b, LIVE_FILLED_BUY)

    [line] = [r.getMessage() for r in booking_lines(caplog)]
    assert "fee schedule's own" in line
    assert "plus the configured commission" not in line
    assert "$0.7075" in line and "$0.0500" in line and "$0.7000" in line


def test_the_booking_line_is_still_one_info_then_debug_per_read(caplog):
    b = fill_broker(commission_per_contract=0.005)
    with caplog.at_level(logging.DEBUG, logger=WEBULL_LOG):
        fills(b, sell_row("0.07"), side=Side.SELL)
        fills(b, sell_row("0.07"), side=Side.SELL)
        fills(b, sell_row("0.07"), side=Side.SELL)

    assert [r.levelno for r in booking_lines(caplog)] == [
        logging.INFO, logging.DEBUG, logging.DEBUG]


def venue_note(caplog, b, row, side):
    fs = fills(b, row, side=side)
    with caplog.at_level(logging.INFO, logger=WEBULL_LOG):
        b._say_venue_fee(copy.deepcopy(row), COID, fs)
    [line] = [r.getMessage() for r in caplog.records
              if "the venue reports fees" in r.getMessage()]
    return fs, line


def test_the_venue_note_called_the_venue_figure_plus_commission_the_fee_schedule(
        caplog):
    """When the itemised sum plus the commission set the fee, the note said
    "the book charges $0.0750 from the fee schedule": the schedule's own fee
    was $0.0679. The note names the figure that won."""
    b = fill_broker(commission_per_contract=0.005)

    fs, line = venue_note(caplog, b, sell_row("0.07"), Side.SELL)

    assert fs[0].fees == pytest.approx(0.075) and fs[0].fee_basis == "modelled"
    assert "from the fee schedule" not in line
    assert "plus the configured commission" in line
    assert "charges $0.0750" in line
    assert "venue-recorded" not in line
    assert "$0.0700" in line
    assert f"${0.075 - 0.07:+.4f}" in line


def test_the_venue_note_kept_the_schedule_wording_when_the_schedule_set_the_fee(
        caplog):
    """The converse: where the schedule's own fee is the larger, "from the fee
    schedule" is true and stays."""
    b = fill_broker(commission_per_contract=0.65)

    _fills, line = venue_note(caplog, b, LIVE_FILLED_BUY, Side.BUY)

    assert "charges $0.7075 from the fee schedule" in line
    assert "plus the configured commission" not in line


def test_the_venue_note_never_claims_a_winner_it_cannot_prove(caplog):
    """If the note cannot reproduce the booked figure from the schedule and the
    row (the two readers having diverged), it says the figure is unexplained
    rather than naming a source."""
    b = fill_broker(commission_per_contract=0.005)
    row = sell_row("0.07")
    fs = fills(b, row, side=Side.SELL)
    tampered = [replace(fs[0], fees=0.123)]
    with caplog.at_level(logging.INFO, logger=WEBULL_LOG):
        b._say_venue_fee(row, COID, tampered)
    [line] = [r.getMessage() for r in caplog.records
              if "the venue reports fees" in r.getMessage()]
    assert "from the fee schedule" not in line
    assert "plus the configured commission" not in line
    assert "$0.1230" in line
