"""G-B, the adapter half of DESIGN-exits-v2 §1-§2 and §1.9: a generation in
the protective client order id, one resting sell per lot across generations,
a replace confirmed by genuine read-back rather than an echoed response, one
open-order read per cycle, a shared venue-call budget that favours an exit
over an optional ratchet, restart adoption across generations, the two read
paths agreeing before a lot is called clear, and a disarmed adapter that can
still withdraw its own stop.

Every test here is named after the mistake it would catch, per this
repository's working practice, and every one was mutation-tested: the fix it
guards was reverted, the named test was confirmed to fail, and the fix was
restored.

Nothing in this file places, cancels, amends or previews a real order. The
venue is the same scripted fake ``tests.test_protective_adapter`` already
uses, imported rather than duplicated -- two fixtures for one fake venue is
exactly the shape of bug this repository has already paid for once
(``base.order_records``'s docstring).
"""
import datetime as dt

from tbot.broker.base import ProtectionState, protective_client_order_id
from tests.test_protective_adapter import (
    COID,
    OCC,
    OPENED_AT,
    VENUE,
    FakeVenue,
    Resp,
    broker,
    open_row,
)

GEN0 = COID
GEN1 = protective_client_order_id(VENUE, OCC, OPENED_AT, 1)


# ------------------------------------------------------- the F3 latent defect
class _IdEnforcingVenue(FakeVenue):
    """Rejects a place under any client order id it has already accepted.

    Simulating Webull's own documentation -- "client_order_id ... must be
    unique per account" -- whether the venue actually enforces this against
    *this* account has never been observed (F3), and this fake exists to
    prove the design does not depend on the answer either way: id reuse must
    never be attempted in the first place.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self._used_ids: set[str] = set()

    def place_order(self, account_id, new_orders, client_combo_order_id=None):
        coid = new_orders[0]["client_order_id"]
        self.placed.append(new_orders[0])
        if coid in self._used_ids:
            raise RuntimeError(
                f"OPENAPI_PARAM_ERR: client_order_id {coid} already exists")
        self._used_ids.add(coid)
        return Resp({"data": [{"client_order_id": coid,
                               "order_status": "SUBMITTED"}]})


def test_a_cancelled_protective_id_was_reused_and_the_venue_refused_it():
    """F3, fixed: a generation in the id, so a re-place after a cancel never
    asks the venue to accept an id it has already seen.

    Before ``gen`` existed, ``_maintain_one``'s re-place after a cancelled
    protective order (engine.py:3375 -> webull.py:2097, per the design's own
    citation) computed the *same* 32 characters every time, because the id
    was a pure function of the position alone. This proves the fix at the
    adapter boundary: placing generation 0, releasing it, and re-placing
    under generation 0 again is refused by a venue that enforces uniqueness
    -- and placing the *next* generation instead is accepted, because it is
    a genuinely different identity.
    """
    venue = _IdEnforcingVenue(open_orders=Resp({"data": []}))
    b = broker(venue)

    placed = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90, gen=0)
    assert placed.state is ProtectionState.WORKING
    assert venue.placed[-1]["client_order_id"] == GEN0

    # It is resting, and this process releases it.
    venue._open = Resp({"data": [open_row(coid=GEN0)]})
    venue._open_after_cancel = Resp({"data": []})
    released = b.release_protection(OCC, OPENED_AT, gen=0)
    assert released.state is ProtectionState.NONE
    assert venue.cancelled == [GEN0]

    # THE MISTAKE: re-placing under the id the venue has already accepted
    # once and cannot accept again.
    venue._open = Resp({"data": []})
    refused = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90, gen=0)
    assert refused.state is ProtectionState.UNKNOWN, (
        "a re-place under a reused client order id must never be read as "
        "WORKING; the venue's own answer to it was a rejection")

    # THE FIX: the next generation is a different identity and is accepted.
    fixed = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90, gen=1)
    assert fixed.state is ProtectionState.WORKING
    assert venue.placed[-1]["client_order_id"] == GEN1 != GEN0


# ------------------------------------------------ one resting sell per lot
def test_two_resting_sells_on_one_lot_went_short():
    """The backstop that asks "is ANY sell resting on this contract" must
    catch an order resting under a *different* generation or spelling, not
    only under the exact id being asked about -- across the whole
    multi-generation world the F3 fix introduces.

    Two resting sells on a one-lot is a naked short this codebase cannot
    close: ``Portfolio.apply_fill`` refuses the second sale, so the venue and
    the book diverge permanently and silently once the first of the two
    fills.
    """
    # Generation 0 is resting, but the row carries the id under a spelling
    # `_PROTECTION_ID_FIELDS` does not know -- the exact defeat
    # `protective_client_order_id`'s own docstring names.
    row = open_row(coid=GEN0)
    row["clientOrderID"] = row.pop("client_order_id")
    venue = FakeVenue(open_orders=Resp({"data": [row]}))
    b = broker(venue)

    # A caller asking about generation 1 -- say, after adopting the position
    # post-restart and believing generation 0 had been superseded -- must
    # still be refused: the backstop asks about the CONTRACT, never the id.
    reading = b.protect(OCC, 2, OPENED_AT, 1.00, 0.90, gen=1)
    assert reading.state is ProtectionState.UNKNOWN
    assert venue.placed == [], (
        "a second sell was placed while a differently-spelled order was "
        "already resting on the contract -- two sells on one lot, the "
        "second naked the moment the first fills")


# ------------------------------------ replace confirmed by read-back, not HTTP
def test_a_replace_was_confirmed_on_the_http_status_alone():
    """``confirm_by_detail=True`` must trust a genuine, independent
    order-detail read-back over the replace call's own echoed response body.

    F4: whether Webull's ``replace`` even changes an option stop-limit's
    price fields at all has never been measured. A response that echoes the
    requested new stop is not evidence that the venue applied it -- it is,
    at most, evidence the request was received -- and this scenario is the
    one that would slip through unnoticed: HTTP 200, a body that looks
    exactly like success, and a stop that never actually moved.
    """
    resting = open_row(stop="1.00", limit="0.90", quantity="2")
    venue = FakeVenue(
        open_orders=Resp({"data": [resting]}),
        # The replace call answers 200 and echoes the requested new stop --
        # what a broker that only acknowledges receipt would send back.
        replace=Resp({"data": [open_row(stop="1.20", limit="1.10")]}),
        # A genuinely independent read (Path 2) shows the venue never
        # actually moved it.
        details=[Resp({"orders": [open_row(stop="1.00", limit="0.90",
                                           quantity="2")]})],
    )
    b = broker(venue)

    reading = b.reprice_protection(OCC, OPENED_AT, 1.20, 1.10,
                                   confirm_by_detail=True)

    assert venue.detail_calls == 1, (
        "confirm_by_detail=True must read back via get_order_detail")
    assert reading.stop_price == 1.00, (
        "the replace's own echoed response body was trusted as the new "
        "resting stop, over a read-back that showed the amend never "
        "actually applied")
    assert reading.state is ProtectionState.WORKING

    # Left off (the default), the existing, unconfirmed behaviour survives
    # unchanged -- this parameter is additive.
    venue2 = FakeVenue(
        open_orders=Resp({"data": [resting]}),
        replace=Resp({"data": [open_row(stop="1.20", limit="1.10")]}))
    echoed = broker(venue2).reprice_protection(OCC, OPENED_AT, 1.20, 1.10)
    assert echoed.stop_price == 1.20
    assert venue2.detail_calls == 0


# --------------------------------------- one open-order read per cycle
def test_the_open_order_list_was_read_once_per_position_per_cycle():
    """The open-order list must be read once per position per ``protect()``
    call, and once per CYCLE across however many positions a cycle asks
    about -- neither the sharper mistake (one call reading it twice for a
    single position) nor the coarser one (a cycle re-reading it once per
    position it happens to hold).
    """
    lone = FakeVenue()
    broker(lone).protect(OCC, 2, OPENED_AT, 1.00, 0.90)
    assert lone.open_calls == 1, (
        f"protect() made {lone.open_calls} open-order reads for one "
        f"position in one call; protection_state's own read and the "
        f"backstop's read must be the same round trip")

    # Reconcile's own read, cached as `last_open_rows`, must serve every
    # position asked about on the same cycle without a fresh read each.
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}))
    b = broker(venue)
    rows, ok = b._read_open_rows()
    assert venue.open_calls == 1
    assert b.last_open_rows() == (rows, ok)

    other_opened = OPENED_AT + dt.timedelta(days=1)
    first = b.protection_state(OCC, OPENED_AT, open_rows=rows)
    second = b.protection_state(OCC, other_opened, open_rows=rows)
    assert first.state is ProtectionState.WORKING
    assert second.state is ProtectionState.NONE
    assert venue.open_calls == 1, (
        "asking protection_state about a second position, with the cycle's "
        "already-cached rows in hand, triggered a fresh venue read")


# ---------------------------------------------- budget priority for exits
def test_a_trail_ratchet_spent_the_budget_an_exit_needed():
    """An optional (ratchet) order-detail confirmation must refuse itself
    before it can spend the room a risk-reducing (exit) confirmation needs
    on the same endpoint this same minute.

    Production limits ``get_order_detail`` to 2 calls per 2 seconds (F2) --
    the tightest bucket this adapter touches, and the one
    ``reprice_protection(confirm_by_detail=True)`` and an exit's own
    confirmation would otherwise compete for.
    """
    resting = open_row(stop="1.00", limit="0.90")
    detail_row = open_row(stop="1.00", limit="0.90")
    venue = FakeVenue(open_orders=Resp({"data": [resting]}),
                      details=[Resp({"orders": [detail_row]})] * 10)
    b = broker(venue, protective_venue_budget_limit_60s=2)

    allowed = 0
    for _ in range(5):
        reading = b.protective_order_detail(OCC, OPENED_AT, risk_reducing=False)
        if reading.state is not ProtectionState.UNKNOWN:
            allowed += 1
    assert allowed == 2, (
        f"{allowed} optional confirmations went through against a budget of "
        f"2; the optional caller was not throttled at the shared limit")
    assert venue.detail_calls == 2

    # An exit's OWN confirmation, risk-reducing, must still go through --
    # never refused for budget.
    exit_reading = b.protective_order_detail(OCC, OPENED_AT, risk_reducing=True)
    assert exit_reading.state is ProtectionState.WORKING, (
        "an exit's own confirmation was refused because optional ratchet "
        "confirmations had already spent the shared endpoint budget")
    assert venue.detail_calls == 3


# ------------------------------- restart can find its second-generation stop
def test_a_restarted_process_could_not_find_its_own_second_generation_stop():
    """A restarted process that only ever asks about generation 0 -- the
    whole story before the F3 fix -- reads a superseded, cancelled order and
    concludes the lot may be placed into again, while generation 1 is
    resting the entire time.

    ``adopt_protection`` is the fix: it scans a bounded range of generations
    against ONE shared read of the open book and returns the generation that
    is actually resting.
    """
    rows = [open_row(coid=GEN0, status="CANCELLED"),
            open_row(coid=GEN1, status="SUBMITTED", stop="1.20", limit="1.10")]
    venue = FakeVenue(open_orders=Resp({"data": rows}))
    b = broker(venue)

    naive = b.protection_state(OCC, OPENED_AT)
    assert naive.state is ProtectionState.TERMINAL
    assert naive.may_place is True, (
        "reading only generation 0 licenses placing a THIRD order onto a "
        "lot that generation 1 is still covering")

    before = venue.open_calls
    adopted = b.adopt_protection(OCC, OPENED_AT, max_gen=2)
    assert adopted.state is ProtectionState.WORKING
    assert adopted.client_order_id == GEN1
    assert adopted.stop_price == 1.20
    assert venue.open_calls == before + 1, (
        "adopt_protection re-read the open book once per generation instead "
        "of scanning one shared read")


# ---------------------------- the two read paths agreeing before "clear"
def test_the_two_read_paths_disagreed_and_the_lot_was_called_clear():
    """Path 1 (the open-order list) losing a row before Path 2 (order
    detail, by id) catches up must never be read as "the lot is clear" --
    the 9/21 deadlock (F6) in miniature: three orders the open-order path
    could not confirm, while order detail kept resolving them for 22+
    consecutive cycles.
    """
    disagreeing = FakeVenue(
        open_orders=Resp({"data": []}),
        details=[Resp({"orders": [open_row(status="SUBMITTED")]})])
    b = broker(disagreeing)

    clear = b.lot_is_clear(OCC, OPENED_AT, max_gen=0)
    assert clear is False, (
        "path 1 reported nothing resting, but path 2's order-detail read "
        "still reported the same generation WORKING, and the lot was called "
        "clear anyway")
    assert disagreeing.detail_calls == 1

    agreeing = FakeVenue(
        open_orders=Resp({"data": []}),
        details=[Resp({"orders": [open_row(status="CANCELLED")]})])
    clear2 = broker(agreeing).lot_is_clear(OCC, OPENED_AT, max_gen=0)
    assert clear2 is True, "both paths agreeing must be enough to say clear"

    unreadable = FakeVenue(open_orders=RuntimeError("connection reset"))
    clear3 = broker(unreadable).lot_is_clear(OCC, OPENED_AT, max_gen=0)
    assert clear3 is None, "an unreadable path 1 is not evidence of clear"


# ------------------------- a disarmed adapter can still withdraw its own stop
def test_a_disarmed_adapter_could_not_withdraw_its_own_stop():
    """``release_protection`` is correctly a no-op while the switch is off --
    but a cancel only ever reduces risk, so ``cancel_protective`` must still
    reach the venue and withdraw an order this adapter placed while it *was*
    armed, even after the switch has since been turned off.

    DESIGN-exits-v2 §1.9: "Today the switch-off path only makes exits wait
    on an orphan and nothing ever withdraws it."
    """
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}),
                      open_after_cancel=Resp({"data": []}))
    disarmed = broker(venue, enabled=False)

    # The armed method is correctly inert: no read, no cancel, `NONE`.
    still_off = disarmed.release_protection(OCC, OPENED_AT)
    assert still_off.state is ProtectionState.NONE
    assert venue.cancelled == []

    # But the order really is resting, and cancel_protective must withdraw
    # it regardless.
    withdrawn = disarmed.cancel_protective(OCC, OPENED_AT)
    assert venue.cancelled == [COID], (
        "a disarmed adapter could not withdraw its own resting stop -- an "
        "orphan the switch-off path never takes down")
    assert withdrawn.state is ProtectionState.NONE

    # And it never cancels on an unreadable book, the same asymmetry the
    # armed release holds.
    unreadable = FakeVenue(open_orders=RuntimeError("connection reset"))
    b2 = broker(unreadable, enabled=False)
    refused = b2.cancel_protective(OCC, OPENED_AT)
    assert refused.state is ProtectionState.UNKNOWN
    assert unreadable.cancelled == []
