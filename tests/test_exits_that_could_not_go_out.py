"""Exits that were not sent, sent twice, sent the wrong way, or mislabelled.

Six findings from BLIND-RUN-A 2026-09-22 (survivors 2, 3, 6, 7, 8, 10), all on
the one path that exists for when things are going wrong. Each test is named
after the mistake and was watched failing on the code before the fix.

* A book that holds a **short** was evaluated as a long and sold again, so the
  short grew by one every cycle while the log said "closed".
* An exit whose submit raised "outcome is unknown" was followed next cycle by a
  second sell under a new key, while the first could still be resting.
* A triggered stop that could not be sent -- no quote, or a submit that raised
  -- repeated every cycle at ``log.info`` and reached no reader.
* A partial exit was labelled "closed".
* A failed submit kept the exception's class and dropped its message, so "no
  time", "an earlier sell may still be live" and "the decision already filled"
  read identically.

Nothing here touches a venue. Every broker is a fake written in this file or a
``SimulatedBroker``.
"""
import datetime as dt

from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.engine import UNFILLED_EXIT_CYCLES, Engine
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_risk_rules import quote

# Mid-session, well clear of both bells and of the session-end flatten.
AT = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)


def _q(bid: float, ask: float | None = None):
    return quote(occ_symbol=HELD, expiry=EXPIRY, bid=bid,
                 ask=ask if ask is not None else round(bid + 0.10, 2),
                 delta=0.30, theta=-0.6)


def _cycle(eng: Engine, n: int, *, bid: float = 0.95, mark: float = 1.00,
           snapshot=True):
    """One exit stage, ``n`` minutes after ``AT``. The book was bought at 2.28,
    so a mark of 1.00 is -56% and the stop fires."""
    at = AT + dt.timedelta(minutes=n)
    snap = _snap([_q(bid)], at) if snapshot else _snap([], at)
    return eng._run_exits(at, marks={HELD: mark}, snapshot=snap)


class _Counting(SimulatedBroker):
    """A simulator that remembers every order it was handed."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.sent: list[OrderIntent] = []

    def submit(self, intent, idempotency_key):
        self.sent.append(intent)
        return super().submit(intent, idempotency_key)


class _Raises(SimulatedBroker):
    """A venue whose submit refuses, with the adapter's own sentence."""

    def __init__(self, message: str, **kw):
        super().__init__(**kw)
        self.message = message
        self.sent = 0

    def submit(self, intent, idempotency_key):
        self.sent += 1
        raise BrokerError(self.message)


class _LosesTheFirstSell(SimulatedBroker):
    """The shape of ``WebullBroker.submit`` when the place, every poll and the
    cancel all fail: the order went out, nobody knows what became of it, and
    ``submit`` raises "outcome is unknown".

    :meth:`resting_sell_on_contract` answers the way the adapter's does -- from
    the venue's open book, any sell by any id -- so the lost order is visible
    to it while it rests, and ``None`` when the book cannot be read.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.sent: list[OrderIntent] = []
        self.lose_next = True
        self.live: set[str] = set()
        self.unreadable = False

    def submit(self, intent, idempotency_key):
        self.sent.append(intent)
        if self.lose_next:
            self.lose_next = False
            self.live.add(intent.legs[0].quote.occ_symbol)
            raise BrokerError("webull: order 156179df was sent and its "
                              "outcome is unknown")
        return super().submit(intent, idempotency_key)

    def resting_sell_on_contract(self, occ_symbol: str) -> bool | None:
        if self.unreadable:
            return None
        return occ_symbol in self.live


# ============================================ survivor 2: the short book
def test_a_short_book_is_never_sold_as_though_it_were_long():
    """``_run_exits`` built ``SELL abs(pos.quantity)`` and never asked the sign.

    The route is a ledger that over-sells -- buy 1, sell 2 -- which
    ``rebuild_portfolio`` replays through ``apply_fill`` into a book of -1
    while the venue is flat. ``should_exit`` then read the short as a long, a
    gain on the short fired as a -56% "stop", and a SELL went out: on the
    simulator the book went to -2, logged "closed", and grew by one a cycle.

    This bot only ever sells to close. A short in this book is an
    inconsistency for a person, never a position to manage.
    """
    pf = _book()                                            # long 1 @ 2.28
    pf.apply_fill(Fill(occ_symbol=HELD, quantity=-2, price=2.50, fees=0.04,
                       filled_at=AT - dt.timedelta(minutes=30)),
                  fill_key="an-over-sell-the-ledger-replayed")
    assert pf.positions[HELD].quantity == -1, "the premise: a short replayed"

    broker = _Counting(clock=AT)
    eng = _engine(pf, _snap([_q(0.95)]), broker=broker)
    for n in range(3):
        lines = _cycle(eng, n)

    assert broker.sent == [], "a SELL was sent against a book that is short"
    assert pf.positions[HELD].quantity == -1, "the short grew"
    assert lines and "BOOK SHORT" in lines[0], lines
    findings = eng.exit_findings()
    assert any("BOOK SHORT" in f and HELD in f for f in findings), findings


def test_a_long_book_still_sells_when_the_short_guard_is_in_place():
    """The other direction: the guard must not cost a single legitimate exit."""
    pf = _book()
    broker = _Counting(clock=AT)
    eng = _engine(pf, _snap([_q(0.95)]), broker=broker)
    _cycle(eng, 0)
    assert len(broker.sent) == 1
    assert broker.sent[0].legs[0].side is Side.SELL
    assert not pf.open_positions
    assert not any("BOOK SHORT" in f for f in eng.exit_findings())


# ================================= survivor 3: the second sell beside the first
def test_a_second_exit_is_never_sent_beside_one_whose_outcome_is_unknown():
    """Protection off -- the live state -- and the first exit's submit raised.

    ``_release_before_exit`` returns at once when the protective switch is
    off, so the only contract-level question (is any sell resting on this lot)
    was never asked. A one-cent move in the bid changes the exit key and so
    the client order id, ``WebullBroker.submit`` guards only on the same key
    and the same id, and a second SELL_TO_CLOSE went out beside one that could
    still be working.
    """
    broker = _LosesTheFirstSell(clock=AT)
    pf = _book()
    eng = _engine(pf, _snap([_q(0.97)]), broker=broker)

    _cycle(eng, 0, bid=0.97)
    assert len(broker.sent) == 1 and pf.open_positions

    lines = _cycle(eng, 1, bid=0.96)     # a new key: the bid moved a cent
    assert len(broker.sent) == 1, (
        "a second sell was sent while the first may still be resting")
    assert pf.open_positions
    assert lines and "earlier exit" in lines[0], lines

    # And the venue unreadable is not the venue empty.
    broker.unreadable = True
    _cycle(eng, 2, bid=0.95)
    assert len(broker.sent) == 1


def test_an_exit_goes_out_once_the_venue_says_the_lost_order_is_gone():
    """Requirement zero: the guard waits on evidence, and only on evidence.

    The lost order was cancelled (or never arrived). The venue's open book no
    longer carries a sell on the lot, and the very next cycle's exit is sent
    and closes the position.
    """
    broker = _LosesTheFirstSell(clock=AT)
    pf = _book()
    eng = _engine(pf, _snap([_q(0.97)]), broker=broker)
    _cycle(eng, 0, bid=0.97)
    _cycle(eng, 1, bid=0.96)
    assert len(broker.sent) == 1

    broker.live.clear()                  # the venue settled it: cancelled
    _cycle(eng, 2, bid=0.95)
    assert len(broker.sent) == 2
    assert not pf.open_positions, "the exit the guard released did not close"


def test_a_broker_that_cannot_be_asked_still_exits_after_a_failed_submit():
    """A broker with no contract-level read is this process, and nothing it
    placed can outlive a raise. The exit is retried next cycle, as before."""
    broker = _Raises("webull: 0.0s left in the cycle is not enough to place "
                     "an order and still cancel it; nothing was sent",
                     clock=AT)
    pf = _book()
    eng = _engine(pf, _snap([_q(0.95)]), broker=broker)
    _cycle(eng, 0)
    _cycle(eng, 1, bid=0.94)
    assert broker.sent == 2, "a failed submit stopped the next cycle's exit"


# ============================ survivor 6: the stop that could not be sent
def test_a_stop_whose_submit_keeps_failing_becomes_a_finding():
    """The generic submit-failure branch wrote one ``log.info`` line.

    Nothing reached ``result.errors``, the rejection table or
    ``/api/blockers``; ``exit_findings`` read only the non-fill and the
    interlock counters; ``last_exit_look`` kept the ordinary rule reason. A
    triggered stop refused at submit every cycle looked exactly like one being
    handled.
    """
    broker = _Raises("webull: order abc may still be live at the venue and "
                     "its state cannot be read; refusing to place a second "
                     "order for this decision", clock=AT)
    eng = _engine(_book(), _snap([_q(0.95)]), broker=broker)

    for n in range(UNFILLED_EXIT_CYCLES):
        _cycle(eng, n)
        found = [f for f in eng.exit_findings() if "EXIT NOT SENT" in f]
        assert bool(found) is (n + 1 >= UNFILLED_EXIT_CYCLES), (n, found)
    assert HELD in found[0]
    assert f"{UNFILLED_EXIT_CYCLES} consecutive cycles" in found[0], found
    assert "may still be live" in found[0], "the finding must say why"

    # And it clears when the rules stop wanting out.
    _cycle(eng, 10, bid=2.30, mark=2.35)
    assert not [f for f in eng.exit_findings() if "EXIT NOT SENT" in f]


def test_a_stop_with_no_quote_to_sell_against_becomes_a_finding():
    """The no-quote branch: a mark, a triggered stop, and nothing to price the
    sell from. Recorded rather than skipped, and then read by nobody."""
    eng = _engine(_book(), None, broker=_Counting(clock=AT))
    for n in range(UNFILLED_EXIT_CYCLES):
        _cycle(eng, n, snapshot=False)
    found = [f for f in eng.exit_findings() if "EXIT NOT SENT" in f]
    assert found and HELD in found[0], eng.exit_findings()
    assert "no quote" in found[0], found


class _SendsAndNeverFills(SimulatedBroker):
    """A venue that accepts every sell and cancels it unfilled: the exit *was*
    sent, every cycle, and nothing sold."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.sent = 0

    def submit(self, intent, idempotency_key):
        self.sent += 1
        return PlacedOrder(
            order_id=f"cancelled-{self.sent}", idempotency_key=idempotency_key,
            status=OrderStatus.CANCELLED, intent=intent,
            submitted_at=intent.submitted_at, venue=self.venue, fills=[])


def test_an_exit_that_is_sent_raises_no_not_sent_finding():
    """The other direction: an exit that went out is never "NOT SENT".

    Run for the full :data:`UNFILLED_EXIT_CYCLES`, because the finding cannot
    appear sooner: a single cycle passed whether or not the sent path was
    counted as unsent (fix-A3-1 verification, mutation 17). Here every cycle
    sends and the venue cancels unfilled, so the honest finding is EXIT NOT
    FILLING -- and a false "EXIT NOT SENT" beside it would reach
    ``result.errors``, ``/api/blockers`` and the desk-blocked markers while
    naming the wrong remedy.
    """
    pf = _book()
    broker = _SendsAndNeverFills(clock=AT)
    eng = _engine(pf, _snap([_q(0.95)]), broker=broker)
    for n in range(UNFILLED_EXIT_CYCLES):
        _cycle(eng, n, bid=round(0.95 - 0.01 * n, 2))
        findings = eng.exit_findings()
        assert not [f for f in findings if "EXIT NOT SENT" in f], (n, findings)
    assert broker.sent == UNFILLED_EXIT_CYCLES, "the premise: every exit went out"
    assert pf.open_positions, "the premise: nothing sold"
    assert any("EXIT NOT FILLING" in f and HELD in f for f in findings), findings

    # And an exit that is sent and fills is not an alarm either.
    pf = _book()
    eng = _engine(pf, _snap([_q(0.95)]), broker=_Counting(clock=AT))
    _cycle(eng, 0)
    assert not pf.open_positions
    assert not [f for f in eng.exit_findings() if "EXIT NOT SENT" in f]


# ======================================= survivor 7: "closed" on a partial
def _exit_order(*, asked: int, sold: int) -> PlacedOrder:
    intent = OrderIntent(legs=[Leg(quote=_q(0.95), side=Side.SELL)],
                         quantity=asked, limit_price=0.95, submitted_at=AT,
                         meta={"exit": True})
    return PlacedOrder(
        order_id="x-1", idempotency_key="exit|k#0",
        status=OrderStatus.CANCELLED if sold < asked else OrderStatus.FILLED,
        intent=intent, submitted_at=AT, venue="simulator",
        fills=[Fill(occ_symbol=HELD, quantity=-sold, price=0.95, fees=0.04,
                    filled_at=AT)] if sold else [])


def test_a_partial_exit_is_not_recorded_as_closed():
    """``_exit_outcome`` returned "closed" whenever there was any fill.

    A 2-lot stop that sold 1 and had the remainder cancelled read "[closed]"
    while the book still held 1 -- an operator reading the stop line believed
    the risk was gone.
    """
    said = Engine._exit_outcome(_exit_order(asked=2, sold=1))
    assert said != "closed"
    assert "1 of 2" in said, said


def test_a_whole_exit_is_still_recorded_as_closed():
    assert Engine._exit_outcome(_exit_order(asked=2, sold=2)) == "closed"
    assert Engine._exit_outcome(_exit_order(asked=1, sold=1)) == "closed"


# ======================= survivor 10: the failure whose reason was dropped
def test_a_failed_exit_submit_says_why_and_not_only_what_type():
    """``f"submit failed: {type(exc).__name__}"`` kept "BrokerError" and threw
    away the sentence. The adapter raises three different BrokerErrors here
    whose remedies are opposite; the sibling branch and the entry path both
    already kept the message."""
    why = ("webull: 0.0s left in the cycle is not enough to place an order "
           "and still cancel it; nothing was sent")
    eng = _engine(_book(), _snap([_q(0.95)]), broker=_Raises(why, clock=AT))
    lines = _cycle(eng, 0)
    assert lines, "the exit must be recorded"
    assert "submit failed: BrokerError" in lines[0], lines
    assert "nothing was sent" in lines[0], lines
