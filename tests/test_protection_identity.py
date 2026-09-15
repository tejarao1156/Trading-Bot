"""The standing sell, part one: who it is, and what the venue says about it.

Today nothing closes a position if this process stops. Every exit in
``risk/exits.py`` is a rule evaluated in memory, on a cycle, by a loop that a
crash, a deploy, a full disk or a laptop lid ends without warning. The position
stays open, the stop that existed only as an ``if`` stops existing with it, and
the contract carries on to an expiry that -- for every affordable contract under
the $150 cap, all of them out of the money -- is worth zero. That is the gap a
**venue-resident** protective order closes, and nothing in this file places one:
this is the identity and the state machine, pure.

Two mistakes are guarded here, and both of them are the same mistake wearing
different clothes -- *an answer invented where there was no evidence*:

* **A second identity for one position.** The id is the only thing that stops a
  protective order being placed twice, and a protective order placed twice is
  two sells against one long position: the second one is naked short. So the id
  may not move when the stop ratchets, when the process restarts, or when the
  same OCC symbol arrives spelled with the padding an older ledger row carries.
* **An unreadable venue read as an empty one.** ``webull.py:1258-1270`` already
  pays for this once: "returning an empty list on a network error would declare
  the venue empty, and on the first cycle of a process that opens the desk on no
  evidence". The protective equivalent is worse in the other direction --
  reading a failed poll as ``NONE`` says *this position is unprotected*, and the
  cure for that is to place another sell.

Every test is named after the mistake it would catch.
"""
import datetime as dt
from dataclasses import FrozenInstanceError

import pytest

from tbot.broker.base import (
    VENUE_UNKNOWN,
    Broker,
    Protection,
    ProtectionState,
    protection_from_rows,
    protection_state_for_word,
    protective_client_order_id,
    resting_sell_on,
)
from tbot.broker.simulator import SimulatedBroker
from tbot.market_calendar import ET

OPENED = dt.datetime(2026, 9, 3, 10, 17, 4, 213000, tzinfo=ET)
READ_AT = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OCC = "TSLA260918C00380000"
VENUE = "webull"

COID = protective_client_order_id(VENUE, OCC, OPENED)


def open_row(coid: str = COID, **kw) -> dict:
    """One row shaped like ``list_order_open`` returns them.

    The field *spellings* are the unverified part of this whole feature and are
    written down as such: no order of any type has ever been placed through the
    Webull adapter, so what a resting STOP_LOSS_LIMIT's row actually calls its
    stop price is documented and not measured. That is exactly why
    :func:`protection_from_rows` reads a list of candidate spellings and answers
    ``None`` rather than guessing when none of them is present.
    """
    row = {
        "client_order_id": coid,
        "order_status": "SUBMITTED",
        "stop_price": "2.10",
        "limit_price": "2.05",
        "quantity": "1",
    }
    row.update(kw)
    return row


# ------------------------------------------------------- the identity is fixed
def test_the_protective_id_does_not_move_when_the_stop_ratchets():
    """A ratchet must amend or replace *this* order, never add a second.

    The id deliberately has no price in it. If it had, every ratchet would
    compute a new id, find no order under it, and place one -- leaving the old
    one resting. Two sells, one position, the second of them naked.
    """
    before = protective_client_order_id(VENUE, OCC, OPENED)
    # The stop moves from 2.10 to 2.60. Nothing about the position does.
    after = protective_client_order_id(VENUE, OCC, OPENED)
    assert before == after
    assert len(before) == 32
    assert all(c in "0123456789abcdef" for c in before)


def test_the_protective_id_does_not_move_across_a_restart():
    """The restart path is the ledger, and the ledger stores an isoformat.

    ``trades.py:157`` writes ``fill.filled_at.isoformat()`` and ``trades.py:389``
    reads it back with ``fromisoformat``; ``Portfolio`` sets ``opened_at`` from
    that fill. So the restart this id has to survive is precisely that round
    trip, and it is made here rather than asserted about.
    """
    reloaded = dt.datetime.fromisoformat(OPENED.isoformat())
    assert protective_client_order_id(VENUE, OCC, reloaded) == COID


def test_a_padded_occ_symbol_is_not_a_second_position():
    """``webull.py`` already treats padding as layout, not as a root.

    "a symbol arriving from an older ledger row may still carry it". If it
    reached the digest raw, one position replayed out of an older row would get
    a second identity and therefore a second sell.
    """
    assert protective_client_order_id(VENUE, "TSLA  260918C00380000", OPENED) == COID
    assert protective_client_order_id(VENUE, " " + OCC + " ", OPENED) == COID


def test_two_positions_in_one_contract_are_two_protective_orders():
    """Same contract, opened twice, is two positions and two standing sells."""
    later = OPENED + dt.timedelta(minutes=1)
    assert protective_client_order_id(VENUE, OCC, later) != COID


def test_a_protective_id_is_never_shared_across_venues():
    """The simulator's book and a venue's book are different books."""
    assert protective_client_order_id("simulator", OCC, OPENED) != COID


def test_a_naive_opened_at_is_refused_rather_than_guessed():
    """A naive stamp is an error, not a default-to-UTC.

    It is worse than usual here: the id is a digest *of the spelling*, so a
    naive ``opened_at`` that is later read back as Eastern hashes differently
    and the position silently acquires a second identity.
    """
    with pytest.raises(ValueError):
        protective_client_order_id(VENUE, OCC, OPENED.replace(tzinfo=None))


def test_an_empty_contract_or_venue_cannot_be_given_an_identity():
    """An id built from nothing would collide with every other position."""
    with pytest.raises(ValueError):
        protective_client_order_id(VENUE, "   ", OPENED)
    with pytest.raises(ValueError):
        protective_client_order_id("", OCC, OPENED)


# -------------------------------------------------- unknown is never "nothing"
def test_an_unreadable_open_list_is_unknown_and_never_none():
    """The mistake ``reconcile`` already refuses, in the other direction.

    ``NONE`` here does not mean "no information". It means *this position has no
    standing sell at the venue*, which is a positive claim, and the action it
    licenses is to place one. Made on a timeout, it places a second.
    """
    got = protection_from_rows(COID, [], READ_AT, ok=False, venue=VENUE)
    assert got.state is ProtectionState.UNKNOWN
    assert got.state is not ProtectionState.NONE


def test_a_skipped_read_is_unknown_and_never_none():
    """``reconcile`` already skips a call when the cycle budget is short.

    A protection read that never happened has ``rows=None``, and no amount of
    ``ok=True`` makes a call that was not made into evidence of an empty venue.
    """
    assert protection_from_rows(
        COID, None, READ_AT, ok=True, venue=VENUE).state is ProtectionState.UNKNOWN


def test_an_id_absent_from_a_read_that_succeeded_is_none():
    """The one case that may be read as "nothing is standing there"."""
    got = protection_from_rows(
        COID, [open_row(coid="0" * 32)], READ_AT, ok=True, venue=VENUE)
    assert got.state is ProtectionState.NONE
    assert got.client_order_id == COID
    assert got.venue == VENUE
    assert got.read_at == READ_AT


def test_a_status_word_this_code_has_never_seen_is_unknown_and_never_none():
    """A venue that adds a word must not be able to create a second sell.

    ``webull._TERMINAL_STATUS`` resolves an unknown word to *working*, and says
    why: the cost is one wasted cancel and it can never book a fill that did not
    happen. The same asymmetry lands here as ``UNKNOWN``, because the row exists
    -- something is at the venue under our id -- and the one answer that must be
    impossible is the one that says nothing is.
    """
    got = protection_from_rows(
        COID, [open_row(order_status="MAGICALLY_HELD")], READ_AT, ok=True, venue=VENUE)
    assert got.state is ProtectionState.UNKNOWN


def test_a_row_with_no_status_at_all_is_unknown_and_never_none():
    row = open_row()
    del row["order_status"]
    assert protection_from_rows(
        COID, [row], READ_AT, ok=True, venue=VENUE).state is ProtectionState.UNKNOWN


# --------------------------------------------------------- the state machine
def test_a_resting_protective_order_reads_as_working():
    got = protection_from_rows(COID, [open_row()], READ_AT, ok=True, venue=VENUE)
    assert got.state is ProtectionState.WORKING
    assert got.stop_price == pytest.approx(2.10)
    assert got.limit_price == pytest.approx(2.05)
    assert got.quantity == 1


def test_a_partially_filled_protective_order_is_still_working():
    """Part of the position is still long, and the order is still resting.

    Reading a partial as FILLED would say the position is closed while the
    remainder is open and unprotected.
    """
    got = protection_from_rows(
        COID, [open_row(order_status="PARTIAL_FILLED")], READ_AT, ok=True, venue=VENUE)
    assert got.state is ProtectionState.WORKING


def test_a_cancelled_protective_order_is_not_a_filled_one():
    """FILLED means the position is gone. TERMINAL means it is naked.

    Collapsing the two would let a cancelled stop be read as a closed position,
    and the position would then be carried, unprotected, with nothing looking
    wrong.
    """
    filled = protection_from_rows(
        COID, [open_row(order_status="FILLED")], READ_AT, ok=True, venue=VENUE)
    cancelled = protection_from_rows(
        COID, [open_row(order_status="CANCELLED")], READ_AT, ok=True, venue=VENUE)
    assert filled.state is ProtectionState.FILLED
    assert cancelled.state is ProtectionState.TERMINAL


def test_a_resting_row_outranks_a_stale_terminal_one():
    """If the venue reports both, the resting order is the fact that governs.

    An order is either at the venue or it is not, and the answer that must never
    be produced from a list containing a live one is "nothing is standing there".
    """
    got = protection_from_rows(
        COID,
        [open_row(order_status="CANCELLED"), open_row(order_status="ACCEPTED")],
        READ_AT, ok=True, venue=VENUE)
    assert got.state is ProtectionState.WORKING


def test_the_protection_words_never_drift_from_the_adapters():
    """Two vocabularies for one venue is how a status quietly changes meaning.

    ``base`` cannot import an adapter, so the words are written twice. This is
    the test that makes the duplication safe rather than a matter of memory: it
    fails the build if ``webull`` learns a status word that protection does not
    know, which would otherwise turn a resting stop into ``UNKNOWN`` on every
    cycle.
    """
    pytest.importorskip("tbot.broker.webull")
    from tbot.broker.webull import _TERMINAL_STATUS, _WORKING_STATUS

    for word, status in _TERMINAL_STATUS.items():
        expected = (ProtectionState.FILLED if status.value == "filled"
                    else ProtectionState.TERMINAL)
        assert protection_state_for_word(word) is expected, word
    for word in _WORKING_STATUS:
        assert protection_state_for_word(word) is ProtectionState.WORKING, word


# ------------------------------------------------- unknown is never zero money
def test_a_stop_price_that_could_not_be_read_is_none_and_never_zero():
    """The absent-bid-size mistake, against the price that closes a position.

    Zero is not a stop. It is a claim that the position will be sold at nothing,
    and anything that later ratchets or compares against it would be comparing
    against a number the venue never sent.
    """
    row = open_row()
    del row["stop_price"]
    del row["limit_price"]
    got = protection_from_rows(COID, [row], READ_AT, ok=True, venue=VENUE)
    assert got.stop_price is None
    assert got.limit_price is None


def test_a_zero_price_from_the_venue_reads_as_unread_rather_than_as_a_free_stop():
    got = protection_from_rows(
        COID, [open_row(stop_price="0", limit_price="0.00")],
        READ_AT, ok=True, venue=VENUE)
    assert got.stop_price is None
    assert got.limit_price is None


def test_an_unparseable_price_is_none_rather_than_a_number():
    got = protection_from_rows(
        COID, [open_row(stop_price="n/a", limit_price="")],
        READ_AT, ok=True, venue=VENUE)
    assert got.stop_price is None
    assert got.limit_price is None


def test_a_quantity_that_could_not_be_read_is_none_and_never_zero():
    """Zero here means "no contracts are protected", which invites a second sell."""
    row = open_row()
    del row["quantity"]
    got = protection_from_rows(COID, [row], READ_AT, ok=True, venue=VENUE)
    assert got.quantity is None


def test_an_unknown_protection_carries_no_prices_at_all():
    """A price read before the failure is not a price that is standing now."""
    got = protection_from_rows(COID, [open_row()], READ_AT, ok=False, venue=VENUE)
    assert got.state is ProtectionState.UNKNOWN
    assert got.stop_price is None
    assert got.limit_price is None
    assert got.quantity is None


# ----------------------------------------------------------- the shape itself
def test_a_protection_read_at_a_naive_time_is_refused():
    with pytest.raises(ValueError):
        Protection(client_order_id=COID, state=ProtectionState.NONE,
                   read_at=READ_AT.replace(tzinfo=None))


def test_a_protection_cannot_be_edited_after_it_is_read():
    """A reading is evidence of one moment and is not a place to keep state."""
    got = protection_from_rows(COID, [open_row()], READ_AT, ok=True, venue=VENUE)
    with pytest.raises(FrozenInstanceError):
        got.stop_price = 1.00        # type: ignore[misc]


def test_an_unnamed_venue_reads_as_unknown_rather_than_as_the_simulator():
    """``VENUE_UNKNOWN``'s own rule, applied to the protective order."""
    assert protection_from_rows(
        COID, [], READ_AT, ok=True).venue == VENUE_UNKNOWN


def test_may_place_is_not_the_opposite_of_is_protected():
    """The two questions ``UNKNOWN`` has to be allowed to answer "no" to.

    "Is a sell standing there?" and "may I place one?" look like one question
    with two spellings, and on four of the five states they are. On ``UNKNOWN``
    they are not, and writing the placement gate as ``not is_protected`` is the
    exact line that would put a second sell against a position because one poll
    timed out.
    """
    def at(state: ProtectionState) -> Protection:
        return Protection(client_order_id=COID, state=state, read_at=READ_AT)

    assert at(ProtectionState.WORKING).is_protected
    assert not at(ProtectionState.WORKING).may_place

    for state in (ProtectionState.NONE, ProtectionState.TERMINAL):
        assert not at(state).is_protected
        assert at(state).may_place, state

    unknown = at(ProtectionState.UNKNOWN)
    assert not unknown.is_protected
    assert not unknown.may_place

    # A filled protection is not a position to place another sell against: the
    # contracts are gone, and what the engine owes it is a booked fill.
    assert not at(ProtectionState.FILLED).may_place


# -------------------------------------------- nothing was added to the ABC
def test_protection_is_not_on_the_broker_abc():
    """The precedent ``health()`` sets, and the reason it matters.

    A broker with ``protect`` is on the far side of a socket, and its order
    survives this process dying. A broker without one *is* this process. Putting
    these on the ABC would force ``SimulatedBroker`` to implement them, and what
    it would have to implement is a protective order held in the same memory as
    the strategy it protects -- which would disappear at exactly the moment the
    whole feature exists for, while every backtest reported it had worked.
    """
    for name in ("protect", "protection", "cancel_protection", "protections"):
        assert not hasattr(Broker, name), name
        assert not hasattr(SimulatedBroker, name), name


# ------------------------------------------- the backstop the docstring names
def test_a_sell_already_resting_on_the_contract_refuses_a_second_one():
    """`protective_client_order_id`'s own docstring promises this defence and
    nothing implemented it.

    The id is a digest of ``protect|{venue}|{occ}|{opened_at}``, and matching on
    it alone is matching on a *spelling*. Two things defeat that, and the
    docstring admits the first: the same instant handed in as ``11:00-04:00``
    and ``15:00+00:00`` digests to two ids; and a venue row that carries our id
    under a field name outside ``_PROTECTION_ID_FIELDS`` reads as no match at
    all. Either one yields ``state=NONE``, ``may_place=True``, and a second
    full-size sell against a position that can only be sold once.

    That is the exact failure that killed all four of the designs considered
    before this one: two resting sells on a one-lot is a naked short this
    codebase cannot close -- `Portfolio.apply_fill` refuses the second sale, so
    the venue and the book diverge permanently and silently.

    So the id is the *identity* and this is the *safety*. It asks a cruder
    question that no spelling can dodge: is the venue holding ANY sell against
    this contract? A false positive costs one skipped protective order and is
    reported; a false negative is a naked short.
    """
    occ = "TSLA260918C00380000"
    rows = [{
        # Our own order, carrying the id under a spelling the alias tuple does
        # not know. Matching on the id reads this as absent.
        "clientOrderID": protective_client_order_id(
            "webull", occ, dt.datetime(2026, 9, 15, 15, 0, tzinfo=dt.UTC)),
        "status": "WORKING",
        "side": "SELL",
        "legs": [{"symbol": "TSLA", "strike_price": "380.0",
                  "option_expire_date": "2026-09-18", "option_type": "CALL",
                  "side": "SELL"}],
    }]

    assert resting_sell_on(occ, rows, ok=True) is True, (
        "a sell is resting against this contract and the backstop did not see "
        "it; the id matched nothing and a second full-size sell would follow")


def test_the_backstop_says_unknown_rather_than_clear_when_the_book_was_not_read():
    """An unread book is not an empty one.

    Same rule as `protection_from_rows` and as `WebullBroker.reconcile`:
    returning "nothing is resting" on a failed read would declare the venue
    empty, and the one thing a placement gate must never do is read a network
    error as permission.
    """
    assert resting_sell_on("TSLA260918C00380000", None, ok=False) is None
    assert resting_sell_on("TSLA260918C00380000", [], ok=False) is None
    # Read successfully and genuinely empty is the only clear answer.
    assert resting_sell_on("TSLA260918C00380000", [], ok=True) is False


def test_the_backstop_ignores_a_buy_and_another_contracts_sell():
    """It must refuse a second sell, not refuse to trade at all.

    A resting BUY against the same contract is the entry that opened the
    position, and a sell against a DIFFERENT contract is another position's
    protection. Treating either as a reason to skip would make the backstop
    fire on every ordinary cycle, and a guard that always fires is a guard
    nobody keeps.
    """
    occ = "TSLA260918C00380000"
    other = [{"status": "WORKING", "side": "BUY",
              "legs": [{"symbol": "TSLA", "strike_price": "380.0",
                        "option_expire_date": "2026-09-18",
                        "option_type": "CALL", "side": "BUY"}]},
             {"status": "WORKING", "side": "SELL",
              "legs": [{"symbol": "TSLA", "strike_price": "385.0",
                        "option_expire_date": "2026-09-18",
                        "option_type": "CALL", "side": "SELL"}]}]
    assert resting_sell_on(occ, other, ok=True) is False
