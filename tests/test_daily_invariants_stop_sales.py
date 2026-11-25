"""INV-03 (plan row 41, box #156; 25 Nov 2026): every stop sale is filled within 2 cycles of its verdict.

Judged after the close from ``order_events`` and ``fill``. A stop sale is an exit order whose ``meta.reason`` is ``long_term_stop``;
a manual Sell (``operator_manual``) and a same-day sale (``long_term_session_end``) are never stops. The verdict is the cycle clock of the
first stop order of the chain and the fill is the cycle clock of the order that filled: both are the host's cycle clock, so the
count is whole cycles. The vendor's fill stamp is NEVER subtracted from a host stamp (on 23 Nov 2026 the host clock ran about 7.9 s
fast and fills were stamped before the sends); the seconds are printed as information only. It sees a stop that was sent: a verdict
that made no order is INV-01's.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.research import daily_invariants as di
from tbot.research import eod_review as er
from tests._daily_invariants_support import DAY, OCC_A, OCC_B, at, stop_order
from tests.eod_review_fixture import make_ledger, seed

SETTINGS = {"cycle_seconds": 60}


def inv03(tmp_path, fill, *, day: dt.date = DAY, settings=SETTINGS, name: str = "t"):
    ledger = seed(make_ledger(tmp_path / f"{name}.sqlite3"), fill)
    ro = er.open_readonly(ledger)
    try:
        results = di.day_results(ro, day, settings)
    finally:
        ro.close()
    return next(r for r in results if r.code == "INV-03")


def text(result) -> str:
    return "\n".join(result.lines)


def chain(c, ends, *, start: dt.datetime, occ: str = OCC_B, step: float = 60.0, bid: float = 8.0, fill_price=None, delay=8.0):
    """Orders one cycle apart from ``start``: each of ``ends`` but the last is an event without a fill, the last may fill."""
    for i, event in enumerate(ends):
        stop_order(c, when=start + dt.timedelta(seconds=i * step), event=event, occ=occ, printed_bid=bid,
                   fill_price=fill_price, fill_delay_s=delay if event == "filled" else None)


# --------------------------------------------------------------------------------------------- the register's tests
def test_a_stop_filled_three_cycles_late_raised_no_error(tmp_path):
    result = inv03(tmp_path, lambda c: chain(c, ["cancelled", "cancelled", "cancelled", "filled"], start=at(10, 0)))
    assert result.status == di.STATUS_BROKEN, text(result)
    assert text(result).startswith("INV-03 BROKEN:") and "3 cycles late" in text(result), text(result)
    assert result.checked == 1 and result.broken == 1


def test_a_stop_filled_two_cycles_late_was_an_error(tmp_path):
    """Two cycles late is "late" and still inside the invariant: a WARN, never BROKEN (the operator's text says 2; box #30 says
    "inside its cycle", so the line prints 1 and 2 as late)."""
    result = inv03(tmp_path, lambda c: chain(c, ["cancelled", "cancelled", "filled"], start=at(10, 0)))
    assert result.status == di.STATUS_WARN, text(result)
    assert "2 cycles late" in text(result) and "inside the invariant" in text(result), text(result)
    assert "BROKEN" not in text(result) and result.broken == 0


def test_a_cancelled_stop_order_was_dropped_from_the_count(tmp_path):
    """Cancelled at k, filled at k+1: one cycle late, 2 orders. A reader that counted only the filled order called it 0."""
    result = inv03(tmp_path, lambda c: chain(c, ["cancelled", "filled"], start=at(10, 0)))
    assert result.status == di.STATUS_WARN, text(result)
    assert "1 cycle late" in text(result) and "cancelled, filled" in text(result), text(result)


def test_a_stop_that_filled_in_its_own_cycle_was_late(tmp_path):
    """One order, one event: 'filled'. Zero cycles late: held."""
    result = inv03(tmp_path, lambda c: stop_order(c, when=at(10, 6, 59), printed_bid=8.2, fill_price=8.15, fill_delay_s=8.4))
    assert result.status == di.STATUS_HELD, text(result)
    assert "1 stop sale" in text(result) and "own cycle" in text(result), text(result)


def test_the_stop_check_counted_a_manual_sell_as_a_stop(tmp_path):
    """Five operator Sells exist on 19 to 20 Nov: a cancelled one, then a fill 5 minutes later, is not a late stop."""
    ok = inv03(tmp_path, lambda c: [stop_order(c, when=at(10, i), event="cancelled", reason="operator_manual", with_fill=False)
                                    for i in range(4)] + [stop_order(c, when=at(10, 4), reason="operator_manual")])
    assert ok.status == di.STATUS_NO_CASES, text(ok)


def test_a_session_end_sale_was_counted_as_a_stop(tmp_path):
    def fill(c):
        for i, reason in enumerate(("long_term_session_end", "long_term_target", "stop", "theta", "time", "quick_profit")):
            stop_order(c, when=at(10, i), event="cancelled", reason=reason, with_fill=False)
            stop_order(c, when=at(11, i), reason=reason)
    result = inv03(tmp_path, fill)
    assert result.status == di.STATUS_NO_CASES, text(result)
    assert result.checked == 0, "only the reason long_term_stop is a stop"


def test_the_stop_check_mixed_the_vendor_fill_stamp_with_the_host_cycle_clock(tmp_path):
    """On 23 Nov the fills were stamped before the sends (the host clock ran fast). The count is whole cycles on the cycle clock: a fill
    stamped 8 s BEFORE its own cycle clock and one stamped 95 s after it are both in their own cycle (0 late). A subtraction of the vendor
    stamp from the host stamp would have called the second 2 cycles late."""
    def fill(c):
        stop_order(c, when=at(10, 0), printed_bid=8.0, fill_delay_s=-8.0)
        stop_order(c, when=at(11, 0), printed_bid=8.0, fill_delay_s=95.0, occ=OCC_A)
    result = inv03(tmp_path, fill)
    assert result.status == di.STATUS_HELD, text(result)
    assert result.detail["max_cycles_late"] == 0
    assert "-8.0" in text(result) and "95.0" in text(result), "the seconds are printed, as information"
    assert "information only" in text(result)


def test_the_stop_check_took_the_fill_stamp_of_the_wrong_order_in_a_chain(tmp_path):
    """Cancelled at 10:00, filled at 10:01 with a fill stamped 6 s before that order's own cycle clock: one cycle late."""
    result = inv03(tmp_path, lambda c: (stop_order(c, when=at(10, 0), event="cancelled", with_fill=False),
                                        stop_order(c, when=at(10, 1), fill_delay_s=-6.0)))
    assert "1 cycle late" in text(result), text(result)


def test_a_day_with_no_stop_was_called_a_pass(tmp_path):
    result = inv03(tmp_path, lambda c: None)
    assert result.status == di.STATUS_NO_CASES and result.checked == 0, text(result)
    assert text(result).startswith("INV-03 no cases:"), text(result)
    assert "stops that were sent" in text(result) and "INV-01" in text(result), "the line says what it cannot see"


def test_a_stop_sold_under_the_bid_said_nothing_of_the_ticks(tmp_path):
    """23 Nov: 7.80 to 7.70 is 2 ticks under the decision bid; 24 Nov: 8.20 to 8.15 is 1. A sale above the bid is not under it."""
    def fill(c):
        stop_order(c, when=at(9, 51, 57), printed_bid=7.80, fill_price=7.70, fill_delay_s=14.0)
        stop_order(c, when=at(12, 49, 32), printed_bid=5.75, fill_price=5.75, fill_delay_s=11.1)
        stop_order(c, when=at(13, 36, 38), printed_bid=6.75, fill_price=7.0, fill_delay_s=6.4)             # above the bid
    result = inv03(tmp_path, fill)
    assert result.status == di.STATUS_HELD, text(result)
    assert "1 sold under the decision bid (2 ticks)" in text(result), text(result)
    assert result.detail["under_bid_ticks"] == [2.0]
    one = inv03(tmp_path, lambda c: stop_order(c, when=at(10, 6, 59), printed_bid=8.2, fill_price=8.15, fill_delay_s=8.4), name="one")
    assert "1 sold under the decision bid (1 tick)" in text(one), text(one)


def test_two_lots_stopped_in_one_window_were_paired_without_saying_so(tmp_path):
    """Two lots stop in one cycle, both orders are cancelled, both fill one cycle later: a cancelled stop order names no contract,
    so the pairing is by cycle order, and the line says so."""
    def fill(c):
        for occ in (OCC_A, OCC_B):
            stop_order(c, when=at(10, 0), event="cancelled", occ=occ, with_fill=False)
        for occ in (OCC_A, OCC_B):
            stop_order(c, when=at(10, 1), occ=occ, fill_delay_s=7.0)
    result = inv03(tmp_path, fill)
    assert result.status == di.STATUS_WARN, text(result)
    assert result.checked == 2 and "paired by cycle order" in text(result), text(result)
    # one stop in its window is not a guess
    single = inv03(tmp_path, lambda c: chain(c, ["cancelled", "filled"], start=at(10, 0)), name="single")
    assert "paired by cycle order" not in text(single), text(single)


def test_a_stop_order_that_never_filled_was_called_held(tmp_path):
    result = inv03(tmp_path, lambda c: chain(c, ["cancelled", "cancelled"], start=at(15, 57)))
    assert result.status == di.STATUS_BROKEN and "never filled" in text(result), text(result)
    assert result.broken == 1


def test_a_stop_order_of_the_evening_was_filed_under_the_utc_day(tmp_path):
    """The day is the Eastern date of the cycle clock: a stop at 21:30 ET on 24 Nov (02:30 UTC on the 25th) is a stop of the 24th."""
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda c: stop_order(c, when=at(21, 30), printed_bid=8.0))
    ro = er.open_readonly(ledger)
    try:
        tuesday = di.load_stop_orders(ro, DAY)
        wednesday = di.load_stop_orders(ro, DAY + dt.timedelta(days=1))
    finally:
        ro.close()
    assert len(tuesday) == 1 and wednesday == []


def test_the_cycle_length_was_a_constant_in_the_stop_check(tmp_path):
    """With a 30 s cycle two orders 60 s apart are two cycles apart."""
    def fill(c):
        chain(c, ["cancelled", "filled"], start=at(10, 0))
    assert "1 cycle late" in text(inv03(tmp_path, fill, settings={"cycle_seconds": 60}))
    assert "2 cycles late" in text(inv03(tmp_path, fill, settings={"cycle_seconds": 30}, name="b"))


def test_a_stop_order_of_another_venue_was_counted(tmp_path):
    def fill(c):
        stop_order(c, when=at(10, 0), venue="simulator", fill_delay_s=3.0)
        stop_order(c, when=at(11, 0), venue=None, fill_delay_s=3.0)
    assert inv03(tmp_path, fill).status == di.STATUS_NO_CASES


def test_a_filled_stop_with_no_fill_row_was_called_a_late_one(tmp_path):
    """The ledger's word for the order is ``filled`` but no fill row exists: counted as filled in its cycle, the price and the ticks
    unknown (never a zero)."""
    result = inv03(tmp_path, lambda c: stop_order(c, when=at(10, 0), printed_bid=8.0, with_fill=False))
    assert result.status == di.STATUS_HELD and result.checked == 1, text(result)
    assert "no fill row" in text(result), text(result)


def test_the_stop_judge_raised_on_an_order_with_no_printed_bid(tmp_path):
    result = inv03(tmp_path, lambda c: stop_order(c, when=at(10, 0), printed_bid=None, limit=7.85, fill_price=7.8))
    assert result.status == di.STATUS_HELD, text(result)


def test_the_stop_judge_counted_an_order_it_was_given_twice():
    first = di.StopOrder("o1", "filled", at(10, 0), 8.0, 7.85, 8.0, at(10, 0, 8), OCC_B)
    result = di.judge_stop_sales([first, dataclasses.replace(first)], day=DAY)
    assert result.checked == 1, "one order is one stop sale, however often it is listed"


@pytest.mark.parametrize("late,status", [(0, di.STATUS_HELD), (1, di.STATUS_WARN), (2, di.STATUS_WARN), (3, di.STATUS_BROKEN),
                                          (7, di.STATUS_BROKEN)])
def test_the_late_limit_moved(late, status):
    """The limit is exactly 2 cycles: 0 held, 1 and 2 late, 3 and more broken."""
    orders = [di.StopOrder(f"o{i}", "cancelled", at(10, 0) + dt.timedelta(minutes=i), 8.0, 7.85, None, None, None) for i in range(late)]
    orders.append(di.StopOrder("last", "filled", at(10, 0) + dt.timedelta(minutes=late), 8.0, 7.85, 8.0,
                               at(10, late, 8), OCC_B))
    assert di.judge_stop_sales(orders, day=DAY).status == status
