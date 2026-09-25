"""BLIND-RUN-REST2, survivor 99: a standing sell was armed beside an exit
whose outcome is unknown.

A3-1's own docstring already names the risk: "with the standing sell armed,
the protective stage re-places the stop on the same cycle an exit submit
raises". ``_maintain_protection`` runs after the exit stage every cycle. The
exit's own ``_release_before_exit`` withdraws the old stop *before* the exit
is submitted, so by the time ``_maintain_protection`` reads the venue this
cycle, it can positively answer "nothing is resting" -- not because the
account is safe, but because the old stop is gone and the new sell, if it
went through despite the submit raising, does not rest either. Arming a
fresh STOP_LOSS_LIMIT SELL_TO_CLOSE on that reading alone rests a sell on a
lot the venue may have already sold.

Nothing here touches a venue. The broker is a fake defined in this file, a
thin loss-injecting subclass of ``StandingSellVenue`` from
``test_protection_engine``.
"""
import datetime as dt

from tbot.broker.base import BrokerError
from tbot.market_calendar import ET
from tests.test_protection_engine import (
    StandingSellVenue,
    armed,
    book,
    engine_with,
    ladder,  # noqa: F401  (pytest fixture)
)
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 9, 8, 11, 0, tzinfo=ET)


class _LosesTheExit(StandingSellVenue):
    """The shape of ``WebullBroker.submit`` when an exit's place, every poll
    and the cancel all fail: the order went out, its outcome is unknown, and
    ``submit`` raises. Everything else -- protect, release, resting reads --
    behaves exactly as the real adapter's, through the parent fake.

    Loses only the *next* exit submit, once, so a test can also drive the
    cycle after the loss resolves.
    """

    def __init__(self, *, lose_next: bool = True, **kw):
        super().__init__(**kw)
        self.lose_next = lose_next

    def submit(self, intent, idempotency_key):
        if intent.meta.get("exit") and self.lose_next:
            self.lose_next = False
            self.log.append(
                ("submit", intent.legs[0].quote.occ_symbol, "exit"))
            raise BrokerError("webull: order 156179df was sent and its "
                              "outcome is unknown")
        return super().submit(intent, idempotency_key)


def test_a_standing_sell_is_not_armed_beside_an_exit_whose_outcome_is_unknown(
    ladder,  # noqa: F811
):
    q = quote(bid=0.55, ask=0.65, last=0.60)
    broker = _LosesTheExit(clock=NOW)
    pf = book(q, entry=1.20)   # -54% at a mark of 0.55: the stop fires

    eng = engine_with(ladder, broker, q, pf, config=armed(),
                      marks={q.occ_symbol: 0.55})
    result = eng.tick(NOW)

    assert q.occ_symbol in eng._exit_outcome_unknown, (
        "the premise did not hold: the exit's submit must raise and mark "
        "the contract's outcome unknown")

    placed = [row for row in broker.log if row[0] == "protect"]
    assert placed == [], (
        f"a standing sell was armed beside an exit whose outcome is "
        f"unknown: {broker.log}")
    assert any("outcome is unknown" in e for e in result.errors), result.errors


def test_the_standing_sell_arms_again_once_the_exit_resolves(ladder):  # noqa: F811
    """Requirement zero: the guard waits on evidence, and lifts once it has it.

    A position that is no longer flagged unresolved must still get its
    protective order on the next quiet cycle -- the guard costs a cycle, not
    the feature.
    """
    q = quote(bid=0.55, ask=0.65, last=0.60)
    broker = _LosesTheExit(clock=NOW)
    pf = book(q, entry=1.20)
    current_marks = {q.occ_symbol: 0.55}   # -54%: the stop fires on cycle 1
    eng = engine_with(ladder, broker, q, pf, config=armed(),
                      marks=current_marks)
    eng.tick(NOW)
    assert q.occ_symbol in eng._exit_outcome_unknown

    # Whatever resolved it -- reconcile settling the order, a discovered
    # fill elsewhere -- the exit stage has nothing left to raise about, and
    # a calmer mark means the stop no longer fires either, so the maintain
    # stage is the only one touching this position this cycle.
    eng._exit_outcome_unknown.clear()
    current_marks[q.occ_symbol] = 0.90
    later = NOW + dt.timedelta(minutes=1)
    eng.tick(later)

    placed = [row for row in broker.log if row[0] == "protect"]
    assert placed, (
        "the standing sell never armed once the unresolved exit cleared")
