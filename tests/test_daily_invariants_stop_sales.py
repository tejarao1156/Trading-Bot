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


# ------------------------------------------------------------------------------- the pairing of the orders of two lots (review S2)
A_PAID, B_PAID = 9.45, 8.00


def two_lots(c, *, a_first: bool, keyed: bool = True):
    """Lot A: its stop cancelled at 10:00, 10:01 and 10:02 and filled at 10:03 (3 cycles after the verdict: BROKEN by the invariant's own rule).
    Lot B: its first stop filled at 10:00, in the same cycle as A's first order. ``a_first`` is the order of the two events in the ledger."""
    def order(lot_paid, occ, minute, event, **kw):
        return stop_order(c, when=at(10, minute), event=event, occ=occ, printed_bid=7.0, fill_price=7.0 if event == "filled" else None,
                          fill_delay_s=6.0 if event == "filled" else None, paid=lot_paid if keyed else None, **kw)

    first = [(A_PAID, OCC_A, 0, "cancelled"), (B_PAID, OCC_B, 0, "filled")]
    for args in (first if a_first else first[::-1]):
        order(*args)
    order(A_PAID, OCC_A, 1, "cancelled")
    order(A_PAID, OCC_A, 2, "cancelled")
    order(A_PAID, OCC_A, 3, "filled")


@pytest.mark.parametrize("a_first", [True, False])
@pytest.mark.parametrize("keyed", [True, False])
def test_another_lots_order_was_paired_into_a_chain_opened_in_its_own_cycle(tmp_path, a_first, keyed):
    """Review S2: A's stop is cancelled in the cycle in which B's first stop fills. B's order was handed to the chain A had just opened when A
    came first in the ledger, so A's later order was the only one left for it: "2 cycles late, guessed False" (WARN); with B first the same data
    read BROKEN. A cycle's orders never join a chain opened in that same cycle: A is 3 cycles late and B filled in its own cycle, in both event
    orders, keyed by the price paid or not."""
    result = inv03(tmp_path, lambda c: two_lots(c, a_first=a_first, keyed=keyed), name=f"{a_first}-{keyed}")
    assert result.status == di.STATUS_BROKEN and result.checked == 2 and result.broken == 1, text(result)
    assert result.detail["over"] == 1 and result.detail["own_cycle"] == 1 and result.detail["max_cycles_late"] == 3, result.detail
    assert "3 cycles late" in text(result) and "2 cycles late" not in text(result), text(result)
    assert result.detail["guessed"] is False and "paired by cycle order" not in text(result), "no pairing was a guess in this cycle"
    assert OCC_A in text(result)


def test_a_stop_of_another_lot_filled_between_two_orders_of_a_lot_was_paired_into_its_chain(tmp_path):
    """Review S2, the cross-lot case: A cancelled at c0, B's stop filled at c1, A cancelled at c2 and c3 and filled at c4. B's order joined A's
    chain (1 cycle late) and A's later orders were a second, 2-cycle chain: "WARN, max 2". The real lateness of A is 4 cycles (BROKEN), and B
    filled in its own cycle. The price paid in each order's detail text tells the lots apart."""
    def fill(c):
        def order(paid, occ, minute, event):
            stop_order(c, when=at(10, minute), event=event, occ=occ, printed_bid=7.0, fill_price=7.0 if event == "filled" else None,
                       fill_delay_s=6.0 if event == "filled" else None, paid=paid)
        order(A_PAID, OCC_A, 0, "cancelled")
        order(B_PAID, OCC_B, 1, "filled")
        order(A_PAID, OCC_A, 2, "cancelled")
        order(A_PAID, OCC_A, 3, "cancelled")
        order(A_PAID, OCC_A, 4, "filled")
    result = inv03(tmp_path, fill)
    assert result.status == di.STATUS_BROKEN and result.checked == 2, text(result)
    assert result.detail["max_cycles_late"] == 4 and result.detail["own_cycle"] == 1 and result.detail["guessed"] is False, result.detail
    assert "4 cycles late" in text(result) and OCC_A in text(result) and OCC_B not in "\n".join(result.lines[1:]), text(result)


def test_two_lots_with_one_price_paid_were_paired_without_saying_so(tmp_path):
    """The price paid is the key only when it differs: two lots bought at the same price share it, so their cancelled orders are paired by
    cycle order and the line says so."""
    def fill(c):
        for occ in (OCC_A, OCC_B):
            stop_order(c, when=at(10, 0), event="cancelled", occ=occ, printed_bid=7.0, with_fill=False, paid=8.0)
        for occ in (OCC_A, OCC_B):
            stop_order(c, when=at(10, 1), occ=occ, printed_bid=7.0, fill_delay_s=5.0, paid=8.0)
    result = inv03(tmp_path, fill)
    assert result.checked == 2 and result.detail["guessed"] is True and "paired by cycle order" in text(result), text(result)


def test_an_order_with_no_price_paid_was_paired_into_a_chain_with_one_without_saying_so(tmp_path):
    """A chain whose first order names a price paid and a later order with none cannot be paired by key: cycle order, said."""
    def fill(c):
        stop_order(c, when=at(10, 0), event="cancelled", printed_bid=7.0, with_fill=False, paid=8.0)
        stop_order(c, when=at(10, 1), printed_bid=7.0, fill_delay_s=5.0, paid=None)
    result = inv03(tmp_path, fill)
    assert result.checked == 1 and result.detail["guessed"] is True and "paired by cycle order" in text(result), text(result)


def test_an_order_with_a_price_paid_was_paired_into_a_chain_with_none_without_saying_so(tmp_path):
    """The other way round: the first order has no price paid (an older text), the later one names it."""
    def fill(c):
        stop_order(c, when=at(10, 5), event="cancelled", printed_bid=7.0, with_fill=False, paid=None)
        stop_order(c, when=at(10, 6), printed_bid=7.0, fill_delay_s=5.0, paid=8.0)
    result = inv03(tmp_path, fill)
    assert result.checked == 1 and result.detail["guessed"] is True and "paired by cycle order" in text(result), text(result)


def test_a_lone_chain_and_a_lone_order_with_no_price_paid_were_paired_silently(tmp_path):
    """The limit, pinned: one cancelled order and one later order, both with no price paid and nothing else in play, are one stop (a retry is
    the common case) and the pairing is not called a guess. Two lots told apart by nothing but the order of the ledger can still be mixed."""
    def fill(c):
        stop_order(c, when=at(10, 0), event="cancelled", printed_bid=7.0, with_fill=False)
        stop_order(c, when=at(10, 1), printed_bid=7.0, fill_delay_s=5.0)
    result = inv03(tmp_path, fill)
    assert result.checked == 1 and result.detail["guessed"] is False and "1 cycle late" in text(result), text(result)


def test_the_price_paid_was_read_from_the_wrong_words():
    """The key is read from the sentence the exit code writes ("... of the $9.45 paid, at or below the -15% stop"): a rewording of that
    sentence fails here and says to change the key, instead of turning every pairing into a guess."""
    import pathlib

    source = (pathlib.Path(di.__file__).resolve().parents[1] / "paper_trading" / "risk" / "long_term_exits.py").read_text(encoding="utf-8")
    assert 'of the ${entry_price:.2f} "' in source and 'paid, at or below the -{prof.stop_fraction:.0%} stop' in source
    assert di.paid_of("fresh printed bid $8.00 is -15.3% of the $9.45 paid, at or below the -15% stop") == 9.45
    assert di.paid_of("fresh printed bid") is None and di.paid_of(None) is None and di.paid_of("of the $x paid") is None
    assert di.paid_of("of the $0.00 paid") is None, "a price of zero is not a key"


# ------------------------------------------------------------------------------------------- the count of cycles late (review N1)
def test_a_stop_filled_ninety_seconds_after_its_verdict_was_two_cycles_late(tmp_path):
    """Review N1: the count was Python's round() of the seconds over the cycle length, half to even: 90 s was 2 cycles and 150 s was 2 cycles
    too. The rule is one, and written down (``cycles_between``): the WHOLE cycle lengths between the two cycle clocks, with one second of slack
    (two real consecutive cycle clocks are 59.9994 s apart), and at least 1 for an order of a later cycle. 59 s and 90 s are 1; 119 s and 150 s
    are 2; 179 s is 3; the real stall of 18 Nov, 321 s, is 5 and 362 s is 6."""
    table = ((31, 1), (45, 1), (59, 1), (59.9994, 1), (60, 1), (90, 1), (118, 1), (119, 2), (120, 2), (150, 2), (178, 2), (179, 3), (180, 3),
             (321, 5), (361.98505, 6))
    for seconds, late in table:
        sales = [di.StopOrder("c", "cancelled", at(10, 0), 8.0, 7.85, None, None, None),
                 di.StopOrder("f", "filled", at(10, 0) + dt.timedelta(seconds=seconds), 8.0, 7.85, 8.0, None, OCC_B, 1, 8.0)]
        sales[0] = dataclasses.replace(sales[0], paid=8.0)
        pairs = di.pair_stop_sales(sales, 60.0)
        assert [s.cycles_late for s in pairs] == [late], (seconds, [s.cycles_late for s in pairs])
    assert di.cycles_between(at(10, 0), at(10, 0, 29), 60.0) == 0, "inside half a cycle is the same cycle"
    result = inv03(tmp_path, lambda c: (stop_order(c, when=at(10, 0), event="cancelled", with_fill=False, paid=8.0),
                                        stop_order(c, when=at(10, 1, 30), paid=8.0, fill_delay_s=5.0)))
    assert "1 cycle late" in text(result) and "2 cycles late" not in text(result), text(result)


def test_a_stall_made_one_stop_sale_into_two(tmp_path):
    """Review N1: 18 Nov had a 321 s gap between two cycles. A stop cancelled before it and filled after it is ONE stop sale, 5 cycles late
    (BROKEN). The chain window broke it into "1 never filled" and "1 in its own cycle". A chain keyed by the price paid stays open for 10
    cycles; one with no key for 3.5 (nothing then says that two orders belong together)."""
    def keyed(c):
        stop_order(c, when=at(10, 0), event="cancelled", with_fill=False, paid=8.0)
        stop_order(c, when=at(10, 0) + dt.timedelta(seconds=321), paid=8.0, fill_delay_s=5.0)
    result = inv03(tmp_path, keyed, name="keyed")
    assert result.checked == 1 and result.broken == 1 and "5 cycles late" in text(result), text(result)
    assert "never filled" not in text(result), text(result)

    def unkeyed(c):
        stop_order(c, when=at(10, 0), event="cancelled", with_fill=False)
        stop_order(c, when=at(10, 0) + dt.timedelta(seconds=321), fill_delay_s=5.0)
    split = inv03(tmp_path, unkeyed, name="unkeyed")
    assert split.checked == 2 and split.status == di.STATUS_BROKEN, "without a price paid the 3.5-cycle window stands"

    def far(c):
        stop_order(c, when=at(10, 0), event="cancelled", with_fill=False, paid=8.0)
        stop_order(c, when=at(10, 30), paid=8.0, fill_delay_s=5.0)
    assert inv03(tmp_path, far, name="far").checked == 2, "even a keyed chain ends: 30 cycles later is another stop"


def test_ticks_were_listed_smallest_first(tmp_path):
    """Review X07: the ticks under the decision bid are listed largest first."""
    def fill(c):
        stop_order(c, when=at(10, 0), printed_bid=7.80, fill_price=7.75, fill_delay_s=5.0, paid=9.0)          # 1 tick
        stop_order(c, when=at(11, 0), printed_bid=7.80, fill_price=7.70, fill_delay_s=5.0, paid=9.1, occ=OCC_A)   # 2 ticks
        stop_order(c, when=at(12, 0), printed_bid=7.80, fill_price=7.65, fill_delay_s=5.0, paid=9.2)          # 3 ticks
    result = inv03(tmp_path, fill)
    assert "3 sold under the decision bid (3 ticks, 2 ticks, 1 tick)" in text(result), text(result)
    assert result.detail["under_bid_ticks"] == [3.0, 2.0, 1.0]


def test_a_retry_in_the_cycle_with_a_smaller_order_id_was_a_stop_that_never_filled(tmp_path):
    """Review X08 (event id against order id): the declined order and its retry of one cycle carry one price paid. The pairing orders them by
    the ledger's event number, not by the text of the order id: "z-first" is the earlier event and sorts after "a-retry". Sorted by the id,
    the retry came first, ended its own chain, and the declined order was left as "never filled" (BROKEN)."""
    def fill(c):
        stop_order(c, when=at(10, 0), event="cancelled", with_fill=False, paid=9.45, order_id="z-first")
        stop_order(c, when=at(10, 0), paid=9.45, fill_delay_s=6.0, order_id="a-retry")
    result = inv03(tmp_path, fill)
    assert result.status == di.STATUS_HELD and result.checked == 1 and result.detail["own_cycle"] == 1, text(result)
    assert result.detail["guessed"] is True, "an in-cycle retry and a second lot bought at one price look alike: said, never silent"
    assert "paired by cycle order" in text(result), text(result)


def test_the_pairing_of_a_cycle_did_not_depend_on_the_order_of_its_events():
    """Review S2, the property behind it: the same orders in the same cycle, written to the ledger in either order, make the same sales."""
    def sale_shapes(order):
        first = [di.StopOrder("a1", "cancelled", at(10, 0), 8.0, 7.85, None, None, None, 1, 9.45),
                 di.StopOrder("b1", "filled", at(10, 0), 8.0, 7.85, 8.0, None, OCC_B, 2, 8.0)]
        rest = [di.StopOrder("a2", "cancelled", at(10, 1), 8.0, 7.85, None, None, None, 3, 9.45),
                di.StopOrder("a3", "filled", at(10, 2), 8.0, 7.85, 8.0, None, OCC_A, 4, 9.45)]
        orders = ([first[i] for i in order] + rest)
        orders = [dataclasses.replace(o, event_id=n) for n, o in enumerate(orders, 1)]
        return sorted((s.first.order_id, s.cycles_late, s.guessed, len(s.orders)) for s in di.pair_stop_sales(orders, 60.0))
    assert sale_shapes((0, 1)) == sale_shapes((1, 0)) == [("a1", 2, False, 3), ("b1", 0, False, 1)]


def test_orders_29_and_31_seconds_apart_were_one_cycle_and_two(tmp_path):
    """Review B6: orders closer than half a cycle are one cycle (an in-cycle retry), farther apart they are two."""
    def pair(gap):
        def fill(c):
            stop_order(c, when=at(10, 0), event="cancelled", with_fill=False, paid=8.0)
            stop_order(c, when=at(10, 0) + dt.timedelta(seconds=gap), paid=8.0, fill_delay_s=5.0)
        return inv03(tmp_path, fill, name=f"gap{gap}")
    inside = pair(29)
    assert inside.status == di.STATUS_HELD and inside.detail["own_cycle"] == 1, text(inside)
    outside = pair(31)
    assert outside.status == di.STATUS_WARN and "1 cycle late" in text(outside), text(outside)


def test_a_stop_four_cycles_after_an_unfilled_one_was_one_stop_with_no_price_paid_to_tie_them(tmp_path):
    """Review B7: with no price paid in the text a later order belongs to the chain of an unfilled one for 3.5 cycles and no longer: 3 cycles
    later it is the same stop (3 cycles late, BROKEN), 4 cycles later it is another."""
    def pair(minutes):
        def fill(c):
            stop_order(c, when=at(10, 0), event="cancelled", with_fill=False)
            stop_order(c, when=at(10, minutes), fill_delay_s=5.0)
        return inv03(tmp_path, fill, name=f"m{minutes}")
    joined = pair(3)
    assert joined.checked == 1 and joined.status == di.STATUS_BROKEN and "3 cycles late" in text(joined), text(joined)
    split = pair(4)
    assert split.checked == 2 and split.detail["unfilled"] == 1 and split.detail["own_cycle"] == 1, text(split)


def test_a_rejected_stop_order_was_counted_as_filled(tmp_path):
    """Review B15: only an order that ended "filled" ends a stop sale; a rejected one is an order that did not fill."""
    result = inv03(tmp_path, lambda c: stop_order(c, when=at(10, 0), event="rejected", with_fill=False, paid=8.0))
    assert result.status == di.STATUS_BROKEN and result.detail["unfilled"] == 1 and "never filled" in text(result), text(result)

    def retried(c):                                       # a rejected order leaves the chain open for the next cycle's order
        stop_order(c, when=at(10, 0), event="rejected", with_fill=False, paid=8.0)
        stop_order(c, when=at(10, 1), paid=8.0, fill_delay_s=5.0)
    after = inv03(tmp_path, retried, name="retried")
    assert after.checked == 1 and after.status == di.STATUS_WARN and "1 cycle late" in text(after), text(after)


def test_the_reason_the_check_looks_for_was_not_the_one_the_engine_writes():
    """Review W1: a rename of the stop's reason in the engine would make INV-03 say "no cases" every day. The reason the check reads is the
    engine's own enum value, and the engine writes the order's reason from it."""
    import pathlib

    from tbot.paper_trading.risk.long_term_exits import LongTermExitReason

    assert di.STOP_REASON == str(LongTermExitReason.STOP) == "long_term_stop"
    engine = (pathlib.Path(di.__file__).resolve().parents[1] / "engine.py").read_text(encoding="utf-8")
    assert '"reason": str(decision.reason)' in engine, "the engine no longer writes the order's reason from the decision's reason"
