"""The standing sell's own gates, and an alarm that did not clear.

Three findings from BLIND-RUN-A 2026-09-22 (survivors 2, 5, 8), each reached
through the protective path with the switch armed. The switch is off on the
live bot today (``/api/protection`` read ``armed: false``), so all three are
latent; each becomes live the moment an operator arms it.

* ``_venue_refusal`` guarded entries and exits and not ``protect``: a
  STOP_LOSS_LIMIT sell went to a venue that does not hold the lot, in the same
  cycle the interlock reported "no order for this contract is submitted".
* ``_maintain_one`` handed a short book to ``_place_protection``, which asked
  the venue for a sell of ``abs(quantity)`` against a lot the book is short.
* ``_deferred_exit_cycles`` was reset only when the position left the book or
  a release succeeded, so "EXIT NOT SENT ... the rules want out of it" went on
  being served after the rules said hold.

And one found in review of the survivor-3 fix itself: its gate ran before the
protective release. Once armed, it read the bot's own re-placed standing sell as
the lost exit and refused every later exit on the contract.
"""
import dataclasses
import datetime as dt

from tbot.broker.base import BrokerError, Fill, ProtectionState
from tbot.risk.exits import ExitDecision, ExitReason
from tbot.risk.portfolio import Portfolio
from tests.test_protection_engine import (
    NOW,
    OPENED,
    StandingSellVenue,
    book,
    engine_with,
    ladder,  # noqa: F401 -- the fixture, by name
    resting_at,
)
from tests.test_risk_rules import quote


def _book_at(q, venue: str, *, quantity: int = 1,
             entry: float = 1.20) -> Portfolio:
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=quantity, price=entry,
             fees=0.04, filled_at=OPENED, spread_at_fill=0.04, venue=venue),
        fill_key="opened-before-these-tests")
    return pf


def _protects(broker) -> list[tuple]:
    return [row for row in broker.log if row[0] == "protect"]


def _reprices(broker) -> list[tuple]:
    return [row for row in broker.log if row[0] == "reprice"]


# ================================ survivor 5: protect at the wrong venue
def test_a_standing_sell_is_never_placed_at_a_venue_that_does_not_hold_the_lot(
        ladder):  # noqa: F811
    """Two of the three submit paths were venue-checked; ``protect`` was not.

    The book holds the lot at ``simulator``, this process is wired to
    ``fake-venue``. The exit is refused as cross-venue, the interlock names the
    mismatch -- and the maintain stage then placed a STOP_LOSS_LIMIT sell at
    ``fake-venue``, which holds nothing: the naked short the interlock exists
    to forbid.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)            # no exit rule fires
    broker = StandingSellVenue(clock=NOW)
    eng = engine_with(ladder, broker, q, _book_at(q, "simulator"),
                      marks={q.occ_symbol: 1.20})

    result = eng.tick(NOW)

    assert result.venue_mismatches, "the premise: the interlock saw it"
    assert _protects(broker) == [], (
        "a standing sell was placed at a venue that does not hold the lot")
    assert broker.sells_on(q.occ_symbol) == []
    assert any("NO STANDING SELL" in e and q.occ_symbol in e
               for e in result.errors), result.errors


def test_a_standing_sell_is_never_ratcheted_at_a_venue_that_does_not_hold_the_lot(
        ladder):  # noqa: F811
    """The reprice branch of ``_maintain_one``, by the same route."""
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.40))
    # A mark above entry so the rules want the stop higher than 0.40.
    eng = engine_with(ladder, broker, q, _book_at(q, "simulator"),
                      marks={q.occ_symbol: 1.50})

    eng.tick(NOW)

    assert _reprices(broker) == [], (
        "a standing sell was amended at a venue that does not hold the lot")


def test_a_standing_sell_is_still_placed_where_the_lot_is_held(ladder):  # noqa: F811
    """Requirement zero: the venue check refuses a mismatch and nothing else."""
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW)
    eng = engine_with(ladder, broker, q, _book_at(q, "fake-venue"),
                      marks={q.occ_symbol: 1.20})
    result = eng.tick(NOW)
    assert not result.venue_mismatches
    assert len(_protects(broker)) == 1
    assert len(broker.sells_on(q.occ_symbol)) == 1


def test_a_standing_sell_is_still_ratcheted_where_the_lot_is_held(ladder):  # noqa: F811
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.40))
    eng = engine_with(ladder, broker, q, _book_at(q, "fake-venue"),
                      marks={q.occ_symbol: 1.50})
    eng.tick(NOW)
    assert len(_reprices(broker)) == 1


# ======================================= survivor 2: protect on a short
def test_a_short_book_is_never_given_a_standing_sell(ladder):  # noqa: F811
    """``_arm_protection`` skipped ``quantity <= 0``; ``_maintain_one`` did not.

    A replayed over-sell leaves the book short. The maintain stage read the
    venue, found nothing under the position's id -- NONE, which licenses
    placing -- and asked ``protect`` for a SELL of ``abs(-1)``: a sell against
    a lot this account is short.
    """
    q = quote(bid=1.18, ask=1.22, last=1.20)
    broker = StandingSellVenue(clock=NOW)
    pf = _book_at(q, "fake-venue")
    pf.apply_fill(Fill(occ_symbol=q.occ_symbol, quantity=-2, price=1.25,
                       fees=0.04, filled_at=OPENED + dt.timedelta(minutes=5),
                       spread_at_fill=0.04, venue="fake-venue"),
                  fill_key="an-over-sell-the-ledger-replayed")
    assert pf.positions[q.occ_symbol].quantity == -1
    eng = engine_with(ladder, broker, q, pf, marks={q.occ_symbol: 1.20})

    result = eng.tick(NOW)

    assert _protects(broker) == [], "a standing sell was placed on a short"
    assert broker.sells_on(q.occ_symbol) == []
    assert any("BOOK SHORT" in e for e in result.errors), result.errors


# ============================ survivor 8: the alarm that outlived its cause
def test_a_held_back_exit_alarm_clears_when_the_rules_say_hold(
        ladder, monkeypatch):  # noqa: F811
    """The HOLD branch reset ``_unfilled_exit_cycles`` and not its sibling.

    Three cycles of a release the venue will not confirm raise EXIT NOT SENT,
    correctly. Then the rules say hold -- and the finding went on being served
    every cycle, "the rules want out of it", into ``result.errors``,
    ``/api/blockers`` and ``shadow.DESK_BLOCKED_MARKERS``, which stretched the
    window learning excludes as degraded.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)       # -51% on the bid
    broker = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60),
                               release_confirms=False)
    eng = engine_with(ladder, broker, q, book(q), marks={q.occ_symbol: 0.61})

    for n in range(1, 4):
        result = eng.tick(NOW + dt.timedelta(minutes=n))
    assert any("EXIT NOT SENT" in e for e in result.errors), result.errors

    monkeypatch.setattr(
        "tbot.engine.should_exit",
        lambda **_kw: ExitDecision(reason=ExitReason.HOLD, detail="hold"))
    for n in range(4, 7):
        result = eng.tick(NOW + dt.timedelta(minutes=n))
        assert eng.last_exit_look[q.occ_symbol][0] == "hold"
        assert not any("EXIT NOT SENT" in e for e in result.errors), (
            n, result.errors)
    assert broker.resting, "the standing sell is untouched by the hold"
    assert ProtectionState.WORKING is broker.resting[q.occ_symbol].state


# ====================== survivor 3's gate, armed: the lockout found in review
class _FirstExitRaises(StandingSellVenue):
    """The first exit ``submit`` raises; every later one reaches the venue.

    ``leaves_a_sell`` is the adapter's "sent and its outcome is unknown": the
    lost SELL_TO_CLOSE stays in the venue's rows under a client order id that
    is not the protective one. Without it, the raise is the adapter's "nothing
    was sent".
    """

    def __init__(self, *, leaves_a_sell: bool = False, **kw):
        super().__init__(**kw)
        self.leaves_a_sell = leaves_a_sell
        self.raised = False

    def submit(self, intent, idempotency_key):
        occ = intent.legs[0].quote.occ_symbol
        if intent.meta.get("exit") and not self.raised:
            self.raised = True
            self.log.append(("submit-raised", occ))
            if self.leaves_a_sell:
                self.rows.append({"client_order_id": "the-lost-exit",
                                  "order_status": "SUBMITTED",
                                  "_contract": occ, "occ_symbol": occ,
                                  "side": "SELL", "quantity": 1,
                                  "limit_price": 0.55})
                raise BrokerError("webull: order the-lost-exit was sent and "
                                  "its outcome is unknown")
            raise BrokerError("webull: 0.0s left in the cycle is not enough "
                              "to place an order and still cancel it; nothing "
                              "was sent")
        return super().submit(intent, idempotency_key)

    def exits_sent(self) -> int:
        return sum(1 for row in self.log
                   if row[0] == "submit" and row[2] == "exit")


def test_a_failed_exit_submit_does_not_lock_out_every_later_exit_while_a_standing_sell_is_armed(
        ladder):  # noqa: F811
    """Requirement zero, with the switch on.

    The survivor-3 gate asked "does any sell rest on this contract" *before*
    the protective release. After one failed submit, the same cycle's
    maintain stage re-placed the standing sell. Every later cycle then found
    the bot's OWN stop resting, logged NOT SENT, and never reached the release
    that would have taken the stop off. Measured on 134b174: one submit in
    eight cycles and the position still open, SESSION_END included. The parent
    commit exited on the next cycle.

    REST2-1's survivor 99 closes this at its source instead of leaving it to
    the survivor-3 gate: `_place_protection` now refuses to arm a fresh
    standing sell at all while the contract's exit outcome is unknown, so the
    re-arm this test used to have to work around, and the release that used
    to have to undo it, never happen. What has to keep holding either way is
    the outcome this test is actually named after: one failed submit does not
    lock the position out of ever exiting.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)       # -51% on the bid: STOP
    broker = _FirstExitRaises(clock=NOW, resting=resting_at(q, 0.60))
    eng = engine_with(ladder, broker, q, book(q), marks={q.occ_symbol: 0.61})

    eng.tick(NOW)
    assert broker.raised and eng.portfolio.open_positions, broker.log
    # Survivor 99's own guarantee: nothing re-arms a standing sell over an
    # exit whose outcome is still unknown. Reinstating the pre-fix
    # `_place_protection` (drop its `_exit_outcome_unknown` refusal) re-arms
    # one here and this fails.
    assert broker.sells_on(q.occ_symbol) == [], (
        "a standing sell was re-armed over an exit whose outcome is still "
        f"unknown, which is exactly what survivor 99 exists to refuse: "
        f"{broker.log}")

    for n in range(1, 5):
        eng.tick(NOW + dt.timedelta(minutes=n))
        if not eng.portfolio.open_positions:
            break
    assert broker.exits_sent() == 1, (
        f"no exit reached the venue after one failed submit: {broker.log}")
    assert not eng.portfolio.open_positions, "the position was never closed"
    assert n == 1, f"the exit waited {n} cycles on the bot's own stop"
    assert broker.sells_on(q.occ_symbol) == [], broker.rows


def test_a_lost_exit_still_blocks_a_second_sell_when_armed_and_the_release_asks_nothing(
        ladder):  # noqa: F811
    """The other direction: moving the gate must not open the naked short.

    A position with no timezone-aware ``opened_at`` has no protective identity,
    so ``_release_before_exit`` returns at once, as it does with the switch
    off, and asks the lot nothing. Skipping the gate whenever the switch is on
    (one of the fixes suggested in review) would send a second sell beside the
    lost one here. So the gate runs after the release, in every mode, and the
    exit goes out on the first cycle the lot is clear.
    """
    q = quote(bid=0.59, ask=0.63, last=0.61)
    pf = book(q)
    legacy = dataclasses.replace(pf.positions[q.occ_symbol], opened_at=None)
    pf = Portfolio(starting_cash=5000.0, _book=dataclasses.replace(
        pf.book, positions={q.occ_symbol: legacy}))
    broker = _FirstExitRaises(clock=NOW, leaves_a_sell=True)
    eng = engine_with(ladder, broker, q, pf, marks={q.occ_symbol: 0.61})

    eng.tick(NOW)
    assert broker.raised and len(broker.sells_on(q.occ_symbol)) == 1, (
        broker.log)
    for n in range(1, 4):
        eng.tick(NOW + dt.timedelta(minutes=n))
    assert broker.exits_sent() == 0, (
        f"a second sell was sent beside the lost exit: {broker.log}")
    assert eng.portfolio.open_positions

    broker.rows = [r for r in broker.rows
                   if r["client_order_id"] != "the-lost-exit"]
    eng.tick(NOW + dt.timedelta(minutes=4))
    assert broker.exits_sent() == 1, broker.log
    assert not eng.portfolio.open_positions
