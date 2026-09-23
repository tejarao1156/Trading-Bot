"""Every reader looked at the top of a row whose contents are one level down.

**Measured read-only against the live paper account on 2026-09-21 at 19:13 ET**
by calling ``list_order_open``, ``list_order_history`` and ``get_order_detail``.
Nothing was placed, previewed, amended or cancelled; the running service was not
stopped, restarted or touched. Every row in this file is the venue's own bytes,
trimmed of nothing any reader here looks at.

THE SHAPE. All three endpoints answer the same thing::

    {"client_order_id": "2ed13b15e320720bb1151ee8980d6f54",
     "combo_type": "NORMAL", "combo_order_id": "RRJKVJ75FJG2CMGCL2H16UKV4A",
     "orders": [{"symbol": "TSLA", "side": "SELL", "status": "SUBMITTED",
                 "order_type": "STOP_LOSS_LIMIT",
                 "limit_price": "0.38", "stop_price": "0.43",
                 "total_quantity": "1", "filled_quantity": "0",
                 "legs": [{"symbol": "TSLA", "option_type": "CALL",
                           "strike_price": "402.50", "quantity": "1",
                           "option_expire_date": "2026-09-25"}]}]}

The client order id at the top; **every field that says what the order is one
level down; the contract itself two.** Two details are what defeated the
readers, and both are asserted below: the intermediate ``orders`` record carries
``symbol: "TSLA"`` -- the bare root -- and not one option field, and the leg
spells its size ``quantity`` where the order spells it ``total_quantity``.

WHAT IT COST, all of it silent. Measured on this repository's own log,
``logs/tbot.err.log``, and on the 71 rows the venue returned on the evening of
the 21st:

* ``protection_from_rows`` matched the id, found no status word beside it and
  answered ``UNKNOWN``. ``/api/protection`` reported all three held positions
  unprotected while three ``STOP_LOSS_LIMIT`` orders were genuinely resting.
* ``Engine._release_before_exit`` will not submit an exit while a standing sell
  might also be live -- correct logic -- and ``UNKNOWN`` never resolved. Three
  positions were held for four hours: ``TSLA260925C00402500`` for 244
  consecutive cycles, ``C00400000`` for 198, ``C00397500`` for 129.
* ``resting_sell_on`` found no contract on any row, answered ``False``, and
  ``False`` is the answer that **licenses a second sell** on a lot that can only
  be sold once. That is the worse half and it was not in the first report.
* ``_legs_from_row`` returned ``[]`` for every row, so ``_describe_foreign``
  returned ``None`` for every row, so ``reconcile`` logged "the venue reports 0
  order(s)" over a book that held them: **614 cycles in one day reported 0
  described orders against 15 unreadable ones**, and one run of 98 cycles
  reported 9 described against 62 unreadable -- the 9 being this session's own
  orders, which take a different path. A venue fill this process did not submit
  could not be discovered at all.

The only trace was a WARNING that appears **56,669 times** in that log. Nothing
raised, because a failing stage is recorded and the loop continues.

Nothing in this file touches a venue. The adapter's API is a scripted fake.
"""
import copy
import datetime as dt
import logging

import pytest

from tbot.broker.base import (
    OrderStatus,
    ProtectionState,
    order_records,
    protection_from_rows,
    resting_sell_on,
)
from tbot.broker.webull import WebullBroker, _order_shape

READ_AT = dt.datetime(2026, 9, 21, 15, 45, tzinfo=dt.UTC)
CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


# ------------------------------------------------------- the venue's own bytes
def live_row(coid: str, strike: str, stop: str, limit: str, *,
             status: str = "SUBMITTED", qty: str = "1") -> dict:
    """One ``list_order_open`` row, in the venue's own shape and spellings.

    Two levels of nesting, every price a string, the quantity a string, and the
    intermediate record carrying the ROOT symbol with no option field on it.
    That last detail is the whole test: it is what a reader mistook for half a
    contract and then failed the entire row on.
    """
    return {
        "client_order_id": coid,
        "combo_type": "NORMAL",
        "combo_order_id": "RRJKVJ75FJG2CMGCL2H16UKV4A",
        "orders": [{
            "symbol": "TSLA",
            "side": "SELL",
            "status": status,
            "legs": [{
                "id": "RRJKVJ75FJG2CMGCL2H16UKV4A",
                "quantity": qty,
                "side": "SELL",
                "symbol": "TSLA",
                "option_type": "CALL",
                "option_expire_date": "2026-09-25",
                "strike_price": strike,
                "option_category": "AMERICAN",
                "option_contract_multiplier": "100",
                "option_contract_deliverable": "100",
                "expiration_type": "PM",
            }],
            "fees": [],
            "commission": {},
            "client_order_id": coid,
            "order_type": "STOP_LOSS_LIMIT",
            "instrument_type": "OPTION",
            "order_id": "RRJKVJ75FJG2CMGCL2H16UKV4A",
            "support_trading_session": "CORE",
            "entrust_type": "QTY",
            "total_quantity": qty,
            "filled_quantity": "0",
            "place_time": "1790005216245",
            "option_strategy": "SINGLE",
            "place_time_at": "2026-09-21T15:40:16.245Z",
            "time_in_force": "DAY",
            "limit_price": limit,
            "stop_price": stop,
            "position_intent": "SELL_TO_CLOSE",
        }],
    }


LIVE_STOPS = (
    ("8eba763070c5fcffc82df74a282f25ff", "397.50", "0.56", "0.49",
     "TSLA260925C00397500"),
    ("ec2fb9bcbda016f9a98230013ce3a82c", "400.00", "0.52", "0.46",
     "TSLA260925C00400000"),
    ("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43", "0.38",
     "TSLA260925C00402500"),
)
"""The three protective orders the venue held, with the numbers it reported."""


LIVE_FILLED_BUY = {
    "client_order_id": "269a336c9489436357172dccb0122d95",
    "combo_type": "NORMAL",
    "combo_order_id": "DGG0AS1MI4G50DCH8444R8809B",
    "orders": [{
        "symbol": "TSLA",
        "side": "BUY",
        "status": "FILLED",
        "legs": [{
            "id": "DGG0AS1MI4G50DCH8444R8809B",
            "quantity": "1", "side": "BUY", "symbol": "TSLA",
            "option_type": "CALL", "option_expire_date": "2026-09-25",
            "strike_price": "397.50", "option_category": "AMERICAN",
            "option_contract_multiplier": "100",
        }],
        "fees": [{"type": "REGULATORY_FEE", "actual_value": "0.02"},
                 {"type": "CLEARING_FEE", "actual_value": "0.03"}],
        "commission": {},
        "client_order_id": "269a336c9489436357172dccb0122d95",
        "order_type": "LIMIT", "instrument_type": "OPTION",
        "order_id": "DGG0AS1MI4G50DCH8444R8809B",
        "total_quantity": "1", "filled_quantity": "1",
        "place_time_at": "2026-09-21T18:21:46.083Z",
        "filled_time": "1790014907276",
        "filled_time_at": "2026-09-21T18:21:47.276Z",
        "filled_price": "1.02", "time_in_force": "DAY",
        "limit_price": "1.02", "position_intent": "BUY_TO_OPEN",
    }],
}
"""One ``list_order_history`` row: the same nesting, plus the fill fields.

This is the shape a **filled protective sell** arrives in, and discovering one
is the only way this book ever learns that a standing sell closed a position.
"""


def open_book() -> list[dict]:
    return [live_row(coid, strike, stop, limit)
            for coid, strike, stop, limit, _ in LIVE_STOPS]


class Resp:
    def __init__(self, body, status_code: int = 200):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class FakeVenue:
    """Answers the two reads ``reconcile`` makes, and nothing else."""

    def __init__(self, *, open_orders=None, history=None):
        self._open = Resp({"data": list(open_orders or [])})
        self._history = Resp({"data": list(history or [])})

    def list_order_open(self, account_id, pagination_key=None):
        return self._open

    def list_order_history(self, account_id, **kw):
        return self._history


def adapter(venue: FakeVenue | None = None, **kw) -> WebullBroker:
    base = dict(orders=venue or FakeVenue(),
                clock=lambda: READ_AT,
                monotonic=lambda: 0.0, sleep=lambda _s: None,
                protective_orders_enabled=True)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


# ------------------------------------------- 1. the standing sell read as none
@pytest.mark.parametrize("coid,strike,stop,limit,occ", LIVE_STOPS)
def test_a_status_one_level_down_was_read_as_no_status_at_all(
        coid, strike, stop, limit, occ):
    """THE DEFECT. The id matched at the top; the status is one level below it.

    ``protection_from_rows`` read ``row["status"]``, found nothing, and returned
    ``UNKNOWN`` -- for ever, on every cycle, while the order was genuinely
    SUBMITTED at the venue. ``UNKNOWN`` places nothing, amends nothing, cancels
    nothing and releases no exit, so the three positions this was measured
    against were held four hours past the rules that wanted them sold.
    """
    reading = protection_from_rows(coid, open_book(), READ_AT, True,
                                   venue="webull")

    assert reading.state is ProtectionState.WORKING, \
        "a SUBMITTED sell one level down is a working sell"
    assert reading.is_protected is True


@pytest.mark.parametrize("coid,strike,stop,limit,occ", LIVE_STOPS)
def test_the_stop_and_the_limit_one_level_down_were_published_as_unknown(
        coid, strike, stop, limit, occ):
    """The ratchet compares against these, and it had nothing to compare.

    They are the venue's own numbers and they are one level down beside the
    status, so they came back ``None`` on every reading even once the state was
    understood.
    """
    reading = protection_from_rows(coid, open_book(), READ_AT, True,
                                   venue="webull")

    assert reading.stop_price == pytest.approx(float(stop))
    assert reading.limit_price == pytest.approx(float(limit))
    assert reading.quantity == 1


def test_a_legs_quantity_was_read_as_the_size_of_the_order():
    """The leg says ``quantity``; the order says ``total_quantity``.

    On a combo the leg number is a RATIO and not a size, so a walk that let the
    innermost record answer first would report a standing sell covering a
    different number of contracts than it does -- and it is the quantity
    comparison, not the existence check, that tells the engine whether a
    protection still covers the whole position after a partial exit.

    The row is the venue's, with the leg ratio moved off 1 so the two numbers
    can be told apart.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43",
                   "0.38")
    row["orders"][0]["total_quantity"] = "3"
    row["orders"][0]["legs"][0]["quantity"] = "1"

    reading = protection_from_rows("2ed13b15e320720bb1151ee8980d6f54", [row],
                                   READ_AT, True, venue="webull")

    assert reading.quantity == 3, \
        "the order's own size, not the leg's ratio"


# --------------------------------- 2. the contract two levels down, and a naked
@pytest.mark.parametrize("coid,strike,stop,limit,occ", LIVE_STOPS)
def test_a_contract_two_levels_down_was_read_as_no_sell_resting_on_the_lot(
        coid, strike, stop, limit, occ):
    """THE WORSE HALF, and it was not in the first report of this bug.

    ``resting_sell_on`` is the backstop for when the client order id's
    *spelling* does not match -- a reset ``opened_at``, a restart, an id under a
    field name we do not read. It asks the cruder question: is the venue holding
    **any** sell against this contract? Its own docstring states the asymmetry:
    "a false positive costs one skipped protective order and is reported; a
    false negative is a naked short."

    Measured against all three live rows before the walk existed, it answered
    ``False`` -- no sell resting -- while a ``STOP_LOSS_LIMIT`` SELL was
    genuinely working against each one. ``False`` is the answer that licenses
    ``protect`` to place another and licenses ``_release_before_exit`` to send a
    SELL_TO_CLOSE beside it. Two live sells on a one-lot is the single failure
    this whole feature exists to prevent, and ``Portfolio.apply_fill`` cannot
    book the second.
    """
    assert resting_sell_on(occ, open_book(), ok=True) is True


def test_the_wrapper_record_naming_only_the_root_was_read_as_half_a_contract():
    """``orders[0]`` carries ``symbol: "TSLA"`` and not one option field.

    A reader that asks "does this record name part of a contract" gets yes from
    the bare root, and the next rule -- a half-read contract must never become
    an order -- then fails the WHOLE row on the missing strike. So the nesting
    has to be walked as *records*, with only a real ``legs`` list treated as
    legs.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43", "0.38")
    wrapper = row["orders"][0]

    assert wrapper["symbol"] == "TSLA"
    assert not any(f in wrapper for f in
                   ("strike_price", "option_type", "option_expire_date")), \
        "the intermediate record names the root and nothing else about the " \
        "contract; this is the byte that made a reader fail the row"

    legs = adapter()._legs_from_row(row)
    assert [leg.quote.occ_symbol for leg in legs] == ["TSLA260925C00402500"]
    assert len(legs) == 1, "the wrapper is not a second leg"


def test_a_sell_on_a_contract_the_book_does_not_hold_is_not_claimed():
    """The asymmetry must not be bought by answering True to everything.

    A row that names a different contract still answers ``False``, or the
    backstop would refuse every placement and block every exit for ever.
    """
    assert resting_sell_on("TSLA260925C00500000", open_book(), ok=True) is False


# --------------------------------------------- 3. reconcile, blinded by the same
def test_reconcile_described_none_of_the_orders_the_venue_reported():
    """``_legs_from_row`` read ``row["legs"]``; the legs are two levels down.

    So ``_describe_foreign`` returned ``None`` for every real row and
    ``reconcile`` logged "the venue reports 0 order(s)" over a book that held
    them. 614 cycles of one day's log did exactly that against 15 unreadable
    rows apiece.
    """
    venue = FakeVenue(open_orders=open_book())
    found = adapter(venue).reconcile()

    assert len(found) == 3, "three real orders, three described"
    assert {o.order_id for o in found} == {c for c, *_ in LIVE_STOPS}
    assert all(o.discovered for o in found)
    assert {o.intent.legs[0].quote.occ_symbol for o in found} == \
        {occ for *_, occ in LIVE_STOPS}


def test_reconcile_counted_a_real_order_as_a_shape_it_could_not_read(caplog):
    """The one trace this left, 56,669 times, and it must now be silent."""
    venue = FakeVenue(open_orders=open_book())
    with caplog.at_level(logging.WARNING, logger="tbot.broker.webull"):
        adapter(venue).reconcile()

    assert not [r for r in caplog.records
                if "shape this adapter cannot read" in r.getMessage()], \
        "every row the venue sent is readable now"


def test_a_venue_fill_this_process_did_not_submit_could_not_be_discovered():
    """The filled quantity, the price and the fill time are all nested.

    ``_fills_from_row`` read them off the top of the row, found nothing, and
    returned no fills -- so a fill that happened at the venue while this process
    was not looking could never enter the book, which is the whole purpose
    ``reconcile`` exists for.
    """
    venue = FakeVenue(history=[copy.deepcopy(LIVE_FILLED_BUY)])
    found = adapter(venue).reconcile()

    assert len(found) == 1
    order = found[0]
    assert order.status is OrderStatus.FILLED
    assert order.venue_order_id == "DGG0AS1MI4G50DCH8444R8809B"
    assert len(order.fills) == 1
    fill = order.fills[0]
    assert fill.occ_symbol == "TSLA260925C00397500"
    assert fill.quantity == 1
    assert fill.price == pytest.approx(1.02)
    assert fill.venue == "webull"
    assert fill.filled_at == dt.datetime(2026, 9, 21, 18, 21, 47, 276000,
                                         tzinfo=dt.UTC), \
        "the venue's own fill instant, not the engine's clock"


def test_the_venues_order_type_and_stop_were_read_off_the_top_and_lost():
    """A standing sell found in the open book has to be recognisable as one.

    Described without its order type and its stop it is indistinguishable from
    a stranger's sell against our own position, which is the one thing a reader
    after a restart has to be able to tell apart.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43", "0.38")

    shape = _order_shape(row)
    assert shape["venue_order_type"] == "STOP_LOSS_LIMIT"
    assert shape["venue_stop_price"] == pytest.approx(0.43)
    assert shape["protective"] is True

    described = adapter()._describe_foreign(
        row, "2ed13b15e320720bb1151ee8980d6f54")
    assert described is not None
    assert described.intent.meta["protective"] is True
    assert described.intent.meta["venue_stop_price"] == pytest.approx(0.43)
    assert described.intent.limit_price == pytest.approx(0.38), \
        "the order's own limit, not the one-cent placeholder"


# ------------------------------------------------ 4. unknown stays unknown
def test_a_row_that_says_nothing_about_its_state_still_answers_unknown():
    """The asymmetry the walk must not spend.

    A row carrying our id and no status word anywhere in it is not a finding
    that nothing is resting -- it is an unanswered question, and ``NONE`` is the
    one state that licenses placing a second sell.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    reading = protection_from_rows(coid, [{"client_order_id": coid}], READ_AT,
                                   True, venue="webull")

    assert reading.state is ProtectionState.UNKNOWN
    assert reading.may_place is False and reading.is_protected is False


def test_an_unrecognised_status_word_published_the_venues_prices_anyway():
    """A number beside a state this code does not understand is a trap.

    Something downstream ratchets against a stop price, and publishing one from
    a row whose state was never understood is publishing it on no evidence that
    the order it describes is still there.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38", status="MARTIAN")

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.state is ProtectionState.UNKNOWN
    assert reading.stop_price is None and reading.limit_price is None
    assert reading.quantity is None


def test_a_cancelled_sub_order_beside_a_working_one_was_read_as_finished():
    """Precedence, not first-found, and pointed the only safe way.

    One order should carry one status. A row that carries two is a venue this
    code has not met, and the answer that must never come out of a structure
    containing a live order is "it is finished" -- a position whose stop reads
    TERMINAL looks free to sell, and selling it beside a working sell is the
    naked short.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38", status="SUBMITTED")
    row["orders"].append({"status": "CANCELLED", "side": "SELL",
                          "order_type": "STOP_LOSS_LIMIT"})

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.state is ProtectionState.WORKING
    assert resting_sell_on("TSLA260925C00402500", [row], ok=True) is True


def test_a_cancelled_sell_was_reported_as_one_still_resting_on_the_lot():
    """The other direction, and it is the deadlock rather than the short.

    ``resting_sell_on`` skips a row whose state says finished. That test read
    the top of the row too, so a CANCELLED sell -- nested, like everything else
    -- looked like a row with no state at all, was not skipped, and once the
    contract became readable would have answered "a sell is resting here" for
    ever. ``True`` blocks every exit on the lot and refuses every placement, and
    nothing would have raised.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43",
                   "0.38", status="CANCELLED")

    assert resting_sell_on("TSLA260925C00402500", [row], ok=True) is False


def test_a_side_two_levels_down_was_never_reached():
    """The side can be on the leg alone, and the old reader stopped above it.

    It looked at the row, then at the first container beneath it, and no
    further. A row whose only ``side`` is on the leg answered "no side found
    here" -- which this function reads as a sell, so the asymmetry held by luck.
    It does not hold once the contract is readable and the side says BUY two
    levels down, which is the reading that must NOT be a sell.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43", "0.38")
    del row["orders"][0]["side"]
    row["orders"][0]["legs"][0]["side"] = "SELL"
    assert resting_sell_on("TSLA260925C00402500", [row], ok=True) is True

    buy = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43", "0.38")
    del buy["orders"][0]["side"]
    buy["orders"][0]["legs"][0]["side"] = "BUY"
    assert resting_sell_on("TSLA260925C00402500", [buy], ok=True) is False, \
        "a buy named only on the leg is a buy"


def test_a_combo_with_one_working_sub_order_was_reported_terminal():
    """``_placed_from_row`` too: terminal only when EVERY word is terminal.

    The tables this adapter reads already point that way -- "a status this map
    does not hold is treated as working, which costs one cancel and never books
    a fill that did not happen". A row whose second sub-order is still
    SUBMITTED is not a finished order, and reporting it finished leaves a live
    sell at the venue that ``_cancel_remainder`` will never reach, because it
    returns early on a terminal order.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43",
                   "0.38", status="CANCELLED")
    row["orders"].append({"status": "SUBMITTED", "side": "SELL",
                          "order_type": "STOP_LOSS_LIMIT"})

    described = adapter()._describe_foreign(
        row, "2ed13b15e320720bb1151ee8980d6f54")

    assert described is not None
    assert described.status is OrderStatus.ACCEPTED
    assert described.is_terminal is False


def test_an_unread_open_book_was_reported_as_an_empty_venue():
    """Unchanged by the walk, and asserted so it stays unchanged."""
    assert resting_sell_on("TSLA260925C00402500", None, ok=False) is None
    assert protection_from_rows("2ed13b15e320720bb1151ee8980d6f54", None,
                                READ_AT, False,
                                venue="webull").state is ProtectionState.UNKNOWN


def test_a_row_this_adapter_genuinely_cannot_read_became_a_confident_answer():
    """A row with a contract half-named is still no contract at all.

    ``_legs_from_row`` fails the row rather than guessing the missing half, and
    ``_describe_foreign`` then describes nothing and says so. That is the
    behaviour the walk had to preserve, not replace.
    """
    row = live_row("2ed13b15e320720bb1151ee8980d6f54", "402.50", "0.43", "0.38")
    del row["orders"][0]["legs"][0]["strike_price"]

    b = adapter()
    assert b._legs_from_row(row) == []
    assert b._describe_foreign(row, "2ed13b15e320720bb1151ee8980d6f54") is None


# ---------------------------------------------------------- 5. a bounded walk
def test_a_row_that_contains_itself_walked_until_the_cycle_ran_out():
    """A row is untrusted input off a socket, so the walk is bounded.

    De-duplicated by identity and capped by depth, so a self-referential payload
    costs a fixed number of dictionary lookups rather than the cycle budget.
    "A cycle never raises" means a stage that hangs records nothing at all.
    """
    row: dict = {"client_order_id": "loop", "status": "SUBMITTED"}
    row["orders"] = [row]

    records = order_records(row)

    assert records == [row], "the row is visited once and never again"
    assert protection_from_rows("loop", [row], READ_AT, True,
                                venue="webull").state is ProtectionState.WORKING


def test_the_walk_descended_arbitrarily_deep_into_an_unknown_payload():
    """Bounded at three levels below the row: two is what this venue sends.

    A field buried deeper than that is not read, and not reading it is the
    correct answer -- it yields UNKNOWN, which places, amends and cancels
    nothing -- where an unbounded descent is a stage that can be made to spend
    the whole cycle on one hostile row.
    """
    deep: dict = {"status": "SUBMITTED"}
    for _ in range(6):
        deep = {"orders": [deep]}
    deep["client_order_id"] = "deep"

    records = order_records(deep)

    assert len(records) == 4, "the row itself and three levels beneath it"
    assert protection_from_rows("deep", [deep], READ_AT, True,
                                venue="webull").state is ProtectionState.UNKNOWN


def test_a_new_reader_of_a_venue_row_read_the_top_of_it_and_nobody_noticed():
    """The guard, so this does not have to be remembered.

    Every one of the readers this file is about was correct code that looked at
    the wrong level, and not one test caught it: the fixtures were flat, so the
    whole suite passed while the live path answered UNKNOWN 56,669 times. A
    reader added tomorrow would do the same thing for the same reason.

    So the rule is structural. In these two modules, a *row* is what the venue
    sent and a *record* is one level inside it. ``_text``/``_number`` and their
    ``base`` twins read one record; reading a row with one of them is the
    defect. This fails the build rather than asking anyone to remember, which is
    what ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page`` does
    for the dashboard.
    """
    import ast
    import pathlib

    import tbot.broker.base as base_mod
    import tbot.broker.webull as webull_mod

    shallow = {"_text", "_number", "_protection_text", "_protection_number"}
    offences: list[str] = []
    for module in (base_mod, webull_mod):
        path = pathlib.Path(module.__file__)
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if not isinstance(fn, ast.Name) or fn.id not in shallow:
                continue
            if not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Name) and first.id == "row":
                offences.append(f"{path.name}:{node.lineno} {fn.id}(row, ...)")

    assert offences == [], (
        "a venue row is read one record at a time; these read the top of one "
        "and stop, which is the defect this file is named after. Use the deep "
        "reader (`_deep_text`/`_deep_number`, or `text_of_row`/`number_of_row`) "
        "or rename the variable if it really is a single record:\n  "
        + "\n  ".join(offences))


def test_the_top_level_stopped_winning_once_the_reader_descended():
    """A field the venue puts on the row wins over the same field on a leg.

    The top level is the order; the nesting is how this one venue spells it. A
    walk that let the innermost record answer would read a leg's number as the
    order's -- see the quantity test above, where that is money.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38")
    row["stop_price"] = "0.99"          # the venue never sends this; if it did

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.stop_price == pytest.approx(0.99)


# ------------------------- 6. a contract this code could not spell (A2-1, #22)
#
# The backstop's own docstring: "When a row cannot be parsed at all it counts
# as a sell." Only a row that was not a Mapping did. A Mapping whose contract
# could not be rebuilt -- an expiry spelled any way but zero-padded ISO, a leg
# with no strike, an ``orders`` that is not a list -- failed ``_row_touches``
# and was skipped before its side was ever read. Probed on the recorded live
# row on 2026-09-22: the unmodified row answered True, and every spelling below
# answered False, the answer that licenses a second full-size sell on the lot.
#
# Two kinds of fix, and the tests hold them apart. A spelling that names one
# date unambiguously is now READ, so it matches its own contract and no other.
# A spelling that does not -- a slash date is MM/DD or DD/MM depending on who
# wrote it, an epoch is an instant in some zone -- is not guessed at: the row
# counts as a sell against any contract on its root, which is the asymmetry the
# docstring promised and the code did not keep.

_OCC_397 = "TSLA260925C00397500"


def _row_with_leg(**leg_changes) -> dict:
    row = live_row(LIVE_STOPS[0][0], "397.50", "0.56", "0.49")
    leg = row["orders"][0]["legs"][0]
    for key, value in leg_changes.items():
        if value is None:
            del leg[key]
        else:
            leg[key] = value
    return row


@pytest.mark.parametrize("spelling", [
    "20260925",                  # compact
    "2026-9-25",                 # unpadded -- rebuilt as TSLA26925C..., wrong
    "2026-09-25 00:00:00",       # a date-time with a space, not a T
])
def test_an_expiry_the_parser_could_not_spell_was_read_as_no_sell_resting_on_the_lot(
        spelling):
    """Each of these names 25 September 2026 and nothing else.

    ``_leg_occ`` split on ``T`` and then on ``-`` and trusted the pieces, so the
    compact and the spaced forms rebuilt nothing and the unpadded one rebuilt
    ``TSLA26925C00397500`` -- a symbol that is no contract at all. The sell on
    the lot was invisible either way.
    """
    row = _row_with_leg(option_expire_date=spelling)

    assert resting_sell_on(_OCC_397, [row], ok=True) is True, \
        "a working SELL on this exact contract, with its date spelled " \
        f"{spelling!r}, was read as nothing resting on the lot"
    assert resting_sell_on("TSLA260925C00400000", [row], ok=True) is False, \
        "an unambiguous date is read, not failed closed: the same row does " \
        "not claim a contract it does not name"


@pytest.mark.parametrize("change", [
    {"option_expire_date": "09/25/2026"},      # MM/DD or DD/MM: not guessed
    {"option_expire_date": "1790294400000"},   # an instant, in some zone
    {"option_expire_date": "2026-02-30"},      # not a date at all
    {"strike_price": None},                    # the leg names no strike
    {"option_type": "STRADDLE"},               # neither a call nor a put
])
def test_a_contract_this_code_could_not_rebuild_was_read_as_no_sell_resting(
        change):
    """The rule the docstring states and the code only kept for non-Mappings.

    A leg that is plainly an option leg -- it names an expiry, a strike or a
    right -- and cannot be rebuilt into one contract is not evidence that the
    sell is on some *other* contract. It is an open sell whose contract is
    unknown, and on the lot it might be resting against, that is a sell.
    """
    row = _row_with_leg(**change)

    assert resting_sell_on(_OCC_397, [row], ok=True) is True
    assert resting_sell_on("TSLA260925C00400000", [row], ok=True) is True, \
        "unknown is not 'a different contract'"


def test_an_orders_field_that_is_not_a_list_was_read_as_no_sell_resting():
    """Nothing beneath the row could be walked, so nothing ruled it out."""
    row = live_row(LIVE_STOPS[0][0], "397.50", "0.56", "0.49")
    row["orders"] = "garbage"

    assert resting_sell_on(_OCC_397, [row], ok=True) is True


def test_an_unpadded_expiry_was_rebuilt_as_a_contract_that_does_not_exist():
    """The half of the defect that was not a skip: a WRONG symbol.

    ``None`` means "could not rebuild"; a wrong symbol means "rebuilt, and it is
    something else", which is the claim that then rules the row out.
    """
    from tbot.broker.base import _leg_occ

    leg = live_row(LIVE_STOPS[0][0], "397.50", "0.56",
                   "0.49")["orders"][0]["legs"][0]
    for spelling in ("2026-09-25", "2026-9-25", "20260925",
                     "2026-09-25T00:00:00Z", "2026-09-25 00:00:00"):
        assert _leg_occ({**leg, "option_expire_date": spelling}) == _OCC_397, \
            spelling
    for spelling in ("09/25/2026", "1790294400000", "2026-13-01", "26-9-25",
                     "2026-09", ""):
        assert _leg_occ({**leg, "option_expire_date": spelling}) is None, \
            spelling


# The other direction. Requirement zero: failing closed must not refuse a
# placement or hold an exit that nothing on the venue's book could collide with.
def test_an_unreadable_buy_was_read_as_a_sell_on_the_lot():
    """The side still decides. A buy cannot close anything, readable or not."""
    row = _row_with_leg(option_expire_date="09/25/2026")
    row["orders"][0]["side"] = "BUY"
    row["orders"][0]["legs"][0]["side"] = "BUY"

    assert resting_sell_on(_OCC_397, [row], ok=True) is False


def test_an_unreadable_finished_sell_was_read_as_one_still_resting():
    """A cancelled order rests on nothing, whatever its contract."""
    row = live_row(LIVE_STOPS[0][0], "397.50", "0.56", "0.49",
                   status="CANCELLED")
    row["orders"][0]["legs"][0]["option_expire_date"] = "09/25/2026"

    assert resting_sell_on(_OCC_397, [row], ok=True) is False


def test_an_unreadable_sell_on_another_underlying_blocked_this_one():
    """A row that names its root names what it cannot be resting on."""
    row = _row_with_leg(option_expire_date="09/25/2026")
    row["orders"][0]["symbol"] = "AAPL"
    row["orders"][0]["legs"][0]["symbol"] = "AAPL"

    assert resting_sell_on(_OCC_397, [row], ok=True) is False
    assert resting_sell_on("AAPL260925C00397500", [row], ok=True) is True


def test_a_stock_sell_on_the_same_underlying_blocked_every_option_exit():
    """An equity order is not an option order, and it says so.

    The paper account is the operator's as well as this process's. A resting
    sell of TSLA *shares* names the root and not one option field; failing it
    closed would hold every TSLA exit and refuse every standing sell for as long
    as it rested, over an order that cannot touch an option lot.
    """
    row = live_row("stock-order-by-hand", "397.50", "0.56", "0.49")
    wrapper = row["orders"][0]
    wrapper["instrument_type"] = "EQUITY"
    wrapper["order_type"] = "LIMIT"
    del wrapper["legs"]

    assert resting_sell_on(_OCC_397, [row], ok=True) is False

    wrapper["instrument_type"] = "OPTION"
    assert resting_sell_on(_OCC_397, [row], ok=True) is True, \
        "an OPTION sell whose contract is missing is still failed closed"


def test_the_live_book_still_claims_only_its_own_contracts():
    """The recorded rows, unmodified: each contract sees its sell and no other."""
    for *_, occ in LIVE_STOPS:
        assert resting_sell_on(occ, open_book(), ok=True) is True
    assert resting_sell_on("TSLA260925C00500000", open_book(), ok=True) is False
    assert resting_sell_on("TSLA261016C00397500", open_book(), ok=True) is False
    assert resting_sell_on("TSLA260925P00397500", open_book(), ok=True) is False


# ------------------- 7. the numbers from a dead sub-order (A2-1, #24)
def test_a_dead_sub_orders_prices_were_published_as_the_working_ones():
    """The state came from one record and the numbers from another.

    ``state_of_row`` resolves WORKING by precedence, correctly. The prices and
    the size were then read by ``number_of_row`` from the first record that
    carried them -- outermost first, whatever that record's own status said. A
    CANCELLED sub-order listed before the SUBMITTED one handed its 0.60 stop,
    0.55 limit and size 2 to a reading that says WORKING. The engine's ratchet
    gate compares against that stop, so every target between 0.43 and 0.60 was
    skipped; ``reprice_protection`` builds its replace from that size, so a
    ratchet above 0.60 would have sent two contracts against one held.

    The earlier test of this shape appended a dead record with no prices and
    asserted only the state, which is why it passed.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38", status="SUBMITTED")
    row["orders"].insert(0, {
        "status": "CANCELLED", "side": "SELL", "order_type": "STOP_LOSS_LIMIT",
        "stop_price": "0.60", "limit_price": "0.55", "total_quantity": "2",
        "legs": [{"symbol": "TSLA", "option_type": "CALL",
                  "option_expire_date": "2026-09-25", "strike_price": "402.50",
                  "quantity": "2"}]})

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.state is ProtectionState.WORKING
    assert reading.stop_price == pytest.approx(0.43), "the dead order's stop"
    assert reading.limit_price == pytest.approx(0.38), "the dead order's limit"
    assert reading.quantity == 1, "the dead order's size"


def test_the_numbers_of_a_filled_reading_came_from_the_record_that_filled():
    """The same rule for every published state, not only WORKING."""
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38", status="FILLED")
    row["orders"].insert(0, {"status": "CANCELLED", "stop_price": "0.60",
                             "limit_price": "0.55", "total_quantity": "2"})

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.state is ProtectionState.FILLED
    assert reading.stop_price == pytest.approx(0.43)
    assert reading.limit_price == pytest.approx(0.38)
    assert reading.quantity == 1


def test_two_working_sub_orders_that_disagree_published_one_of_them():
    """Two live records under one id and two different stops: which is it?

    Neither, and saying so is the conservative reading downstream already
    handles -- a WORKING protection with no stop is not repriced
    (``Engine._maintain_one``), and one with no size is not replaced
    (``WebullBroker.reprice_protection``). Picking the first would ratchet
    against a guess.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38", status="SUBMITTED")
    row["orders"].append({"status": "SUBMITTED", "stop_price": "0.60",
                          "limit_price": "0.38", "total_quantity": "1"})

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.state is ProtectionState.WORKING
    assert reading.stop_price is None, "two stops is not one stop"
    assert reading.limit_price == pytest.approx(0.38), "they agree on this one"
    assert reading.quantity is None, \
        "two working sub-orders under one id do not rest for one size"


def test_a_status_on_the_leg_lost_the_prices_on_the_order_above_it():
    """The other direction: a record's own ancestors are its lineage.

    A venue that stamps the status on the leg and the prices on the order
    wrapping it describes one order. Reading only the winning record and what
    is below it would lose the prices and publish a WORKING stop with nothing
    to ratchet against.
    """
    coid = "2ed13b15e320720bb1151ee8980d6f54"
    row = live_row(coid, "402.50", "0.43", "0.38")
    del row["orders"][0]["status"]
    row["orders"][0]["legs"][0]["status"] = "SUBMITTED"

    reading = protection_from_rows(coid, [row], READ_AT, True, venue="webull")

    assert reading.state is ProtectionState.WORKING
    assert reading.stop_price == pytest.approx(0.43)
    assert reading.limit_price == pytest.approx(0.38)
    assert reading.quantity == 1
