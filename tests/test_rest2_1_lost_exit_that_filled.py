"""BLIND-RUN-REST2, survivor 98: a lost exit that FILLED was resent.

``resting_sell_on_contract`` answers False the instant a sell rests no longer
-- and nothing rests on a contract that has already been sold. The exit gate
used to clear ``_exit_outcome_unknown`` on that alone, reading "not resting"
as "safe to retry" whether the earlier sell was cancelled or had actually
executed. A lost exit that filled at the venue -- the place, every poll and
the cancel all failed, but the venue took it anyway -- is not resting either,
so the gate discarded the contract from the unresolved set and sent a second
SELL_TO_CLOSE for a lot the account no longer held.

The adapter already keeps the answer: ``WebullBroker.unsettled_legs`` names
every (contract, side) a lost decision may still hold, and shrinks only once
this cycle's ``reconcile`` has settled the order and booked whatever it
filled. The gate has to ask it, the same way ``_lost_order_on`` already asks
it for entries.
"""
import datetime as dt

from tbot.broker.base import BrokerError
from tbot.broker.simulator import SimulatedBroker
from tbot.market_calendar import ET
from tbot.risk.order import Side
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_risk_rules import quote

AT = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)


def _q(bid: float, ask: float | None = None):
    return quote(occ_symbol=HELD, expiry=EXPIRY, bid=bid,
                 ask=ask if ask is not None else round(bid + 0.10, 2),
                 delta=0.30, theta=-0.6)


def _cycle(eng, n: int, *, bid: float = 0.95, mark: float = 1.00):
    at = AT + dt.timedelta(minutes=n)
    snap = _snap([_q(bid)], at)
    return eng._run_exits(at, marks={HELD: mark}, snapshot=snap)


class _LosesAFillNotJustAnOrder(SimulatedBroker):
    """The shape of a lost exit that actually FILLED, not one that was merely
    cancelled: the place, every poll and the cancel all fail, so ``submit``
    raises "outcome is unknown" -- but the venue sold the contract. Nothing
    is resting on it (``resting_sell_on_contract`` answers False, exactly as
    the real adapter would once the fill is no longer open), and yet the
    adapter's own register still names the leg, exactly as
    ``WebullBroker.unsettled_legs`` would, until ``settle()`` -- standing in
    for the reconcile that clears it in the live adapter -- is called.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.sent: list = []
        self.lose_next = True
        self._register: set[tuple[str, Side]] = set()

    def submit(self, intent, idempotency_key):
        self.sent.append(intent)
        if self.lose_next:
            self.lose_next = False
            for leg in intent.legs:
                self._register.add(
                    (leg.quote.occ_symbol.replace(" ", "").upper(), leg.side))
            raise BrokerError("webull: order 156179df was sent and its "
                              "outcome is unknown")
        return super().submit(intent, idempotency_key)

    def resting_sell_on_contract(self, occ_symbol: str) -> bool | None:
        return False  # it filled; nothing rests, cancelled or not

    def unsettled_legs(self) -> frozenset:
        return frozenset(self._register)

    def settle(self) -> None:
        """What the live adapter's reconcile does once it settles the order:
        forgets it, and unsettled_legs stops naming it."""
        self._register.clear()


def test_a_second_exit_is_never_sent_beside_a_lost_exit_that_actually_filled():
    broker = _LosesAFillNotJustAnOrder(clock=AT)
    pf = _book()
    eng = _engine(pf, _snap([_q(0.97)]), broker=broker)

    _cycle(eng, 0, bid=0.97)
    assert len(broker.sent) == 1, "the first exit was not even sent"

    lines = _cycle(eng, 1, bid=0.96)   # a new key: the bid moved a cent
    assert len(broker.sent) == 1, (
        "a second sell was sent for a lot the lost exit had already sold")
    assert lines and "unknown" in lines[0], lines

    # And a third cycle, still unsettled: still nothing sent.
    _cycle(eng, 2, bid=0.95)
    assert len(broker.sent) == 1

    # Once reconcile (simulated by `settle`) resolves the order, the exit
    # resumes -- the guard waits on evidence, not forever.
    broker.settle()
    _cycle(eng, 3, bid=0.94)
    assert len(broker.sent) == 2, "the exit never resumed once settled"
