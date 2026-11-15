"""An exit priced off a 15-minute-old bid rested above the market, every cycle.

PREMORTEM 2026-09-23 #3, carried as BLIND-RUN-BCD-PRIORM survivor 0 [MONEY].

``exit_limit`` prices every exit off the ``cboe_delayed`` book, measured at
``data_age_s`` 923.6 on the 2026-09-22 19:49Z snapshot. ``sellable`` corrects
the level for delta x spot-move and nothing else, so when the contract's own
live bid has drifted below the delayed print the limit sits above it. The order
rests, ``_cancel_remainder`` cancels it, and on the next cycle the limit was
rebuilt from the same stale book as though the last offer had never been
refused -- an exit re-placed at the price the venue had just declined.

Measured in ``order_events`` on 2026-09-22, TSLA260925C00397500, THETA exit at
Webull: one lot filled at 0.98 at 17:29:09Z, then the sibling was offered at
1.03, 1.04, 1.04, 1.14, 1.08, 1.07, 1.07, 1.11, 1.08, 1.09, 1.09, 1.00, 1.02,
0.99, 0.99, 0.98, 0.98, 0.99, 0.99, 0.97, 0.97, 0.95 -- **22 consecutive
cancelled exits** -- and filled at 0.93 at 17:52:14Z. $5.00 a contract on a
position the rules had already decided to be out of. On 2026-09-15 a STOP ran
the same way: 0.54, 0.51, 0.51, 0.50, 0.44, 0.47 cancelled, filled at 0.42.

**Why lowering the limit books no worse a price.** A marketable sell executes at
the best bid, not at its own limit. Measured in the same ledger: of the 22 exits
Webull has filled, 16 filled *above* their limit (by up to $0.92: limit 0.99,
filled 1.91) and none below. The simulator prices a sell at the worse of its two
views whatever the limit says. So the concession only decides whether an exit
the rules already took is allowed to execute.

Nothing here touches a venue. Every broker is a fake written in this file or a
``SimulatedBroker``.
"""
import datetime as dt
from itertools import pairwise

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.engine import UNFILLED_EXIT_CYCLES
from tbot.market_calendar import ET
from tbot.risk.exits import (
    EXIT_CONCESSION_CAP,
    EXIT_CONCESSION_PER_UNFILLED,
    MIN_TICK,
    exit_limit,
)
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.shadow_learning.research import lab
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_risk_rules import quote

# Mid-session, well clear of both bells and of the session-end flatten.
AT = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)

# The delayed book's bid, and the venue's live one, from 2026-09-22.
STALE_BID = 1.03
LIVE_BID = 0.93
# How long that run actually lasted.
MEASURED_RUN = 22


def _q(bid: float = STALE_BID):
    return quote(occ_symbol=HELD, expiry=EXPIRY, bid=bid,
                 ask=round(bid + 0.10, 2), delta=0.30, theta=-0.6)


class _LiveBidBelowTheBook(SimulatedBroker):
    """A venue whose live bid sits below the delayed book the bot prices from.

    Behaves the way Webull is measured to: a sell limit at or below the live
    bid executes **at the live bid**, whatever the limit; one above it rests and
    is cancelled unfilled.
    """

    def __init__(self, live_bid: float = LIVE_BID, **kw):
        super().__init__(**kw)
        self.live_bid = live_bid
        self.offers: list[float] = []

    def submit(self, intent, idempotency_key):
        self.offers.append(intent.limit_price)
        n = len(self.offers)
        if intent.limit_price > self.live_bid + 1e-9:
            return PlacedOrder(
                order_id=f"rested-{n}", idempotency_key=idempotency_key,
                status=OrderStatus.CANCELLED, intent=intent,
                submitted_at=intent.submitted_at, venue=self.venue, fills=[])
        leg = intent.legs[0]
        return PlacedOrder(
            order_id=f"filled-{n}", idempotency_key=idempotency_key,
            status=OrderStatus.FILLED, intent=intent,
            submitted_at=intent.submitted_at, venue=self.venue,
            fills=[Fill(occ_symbol=leg.quote.occ_symbol,
                        quantity=-intent.quantity, price=self.live_bid,
                        fees=0.04, filled_at=intent.submitted_at,
                        venue=self.venue)])


def _cycle(eng, n: int, *, bid: float = STALE_BID, mark: float | None = None):
    """One exit stage ``n`` minutes after ``AT``. Bought at 2.28, so a mark at
    the stale mid is about -53% and the stop fires."""
    at = AT + dt.timedelta(minutes=n)
    q = _q(bid)
    return eng._run_exits(at, marks={HELD: q.mid if mark is None else mark},
                          snapshot=_snap([q], at))


# ================================================================ the defect
def test_an_exit_resting_above_the_market_was_re_offered_at_the_same_stale_bid():
    """The 2026-09-22 run, replayed: the book says 1.03, the venue bids 0.93.

    On the code before the fix every one of the 22 offers was 1.03 and nothing
    sold. The position has to be closed inside the run the desk actually
    suffered, at the venue's bid, with the first offer still on the book.
    """
    pf = _book()
    broker = _LiveBidBelowTheBook(clock=AT)
    eng = _engine(pf, _snap([_q()]), broker=broker)
    for n in range(MEASURED_RUN):
        _cycle(eng, n)
        if not pf.open_positions:
            break
    assert broker.offers[0] == pytest.approx(STALE_BID), (
        "the first exit is offered at the book's bid, as it always was")
    assert not pf.open_positions, (
        f"{MEASURED_RUN} consecutive exits were offered at "
        f"{sorted(set(broker.offers))} against a live bid of {LIVE_BID}; the "
        f"venue declined every one and the position is still open")
    assert len(broker.offers) <= UNFILLED_EXIT_CYCLES, (
        "the concession has to reach a falling contract before the EXIT NOT "
        f"FILLING alarm, not after it: offers {broker.offers}")
    # Strictly lower on every refusal while the book stood still.
    assert all(b < a for a, b in pairwise(broker.offers)), broker.offers
    # Booked at the venue's bid, not at the conceded limit.
    assert pf.positions[HELD].realised == pytest.approx(
        (LIVE_BID - 2.28) * 100), pf.positions[HELD]
    assert eng.exit_findings() == [], "a closed position leaves no finding"


def test_a_concession_lowers_the_limit_once_per_unfilled_cycle():
    """The rule itself, on the function the engine and the lab both price by."""
    q = _q()
    base = exit_limit(q)
    assert base == pytest.approx(STALE_BID)
    offers = [exit_limit(q, unfilled=n) for n in range(6)]
    assert offers[0] == pytest.approx(base)
    assert all(b < a for a, b in pairwise(offers)), offers
    # Rounded DOWN, the direction a sell fills in.
    assert offers[1] == pytest.approx(0.97)   # 1.03 x 0.95 = 0.9785
    assert offers[2] == pytest.approx(0.92)   # 1.03 x 0.90 = 0.927


# ============================================== requirement zero: other side
def test_the_first_exit_is_still_offered_at_the_book_bid():
    """No concession before the venue has declined anything.

    Every exit that fills first time must be priced exactly as before,
    including the corrected-bid ceiling, and a book that is not above the
    market fills on the first offer at the book's bid.
    """
    q = _q()
    assert exit_limit(q, unfilled=0) == exit_limit(q)
    assert exit_limit(q, sellable=0.87, unfilled=0) == pytest.approx(0.87)
    assert exit_limit(q, sellable=0.87) == pytest.approx(0.87)
    # Nonsense counts are treated as no history, never as a discount.
    assert exit_limit(q, unfilled=-3) == exit_limit(q)

    pf = _book()
    broker = _LiveBidBelowTheBook(live_bid=STALE_BID, clock=AT)
    eng = _engine(pf, _snap([_q()]), broker=broker)
    _cycle(eng, 0)
    assert broker.offers == [pytest.approx(STALE_BID)]
    assert not pf.open_positions


def test_the_strategy_lab_prices_its_exits_without_a_concession(monkeypatch):
    """The lab has no venue to decline it and passes no ``unfilled=`` count.

    Was a literal ``inspect.getsource`` match on the exact text
    ``"exit_limit(quote, decision.urgency)"``, which breaks on any change to
    that call site whether or not it touches the concession -- and did:
    LAB-CORE-6 (REST3-4) adds ``sellable=`` there so the lab's exit trigger,
    limit and fill share one freshness-corrected basis, a property this test
    does not concern itself with and must not gate on. The property this test
    actually owns -- that the lab passes no ``unfilled=`` count, unlike the
    desk (`test_a_concession_lowers_the_limit_once_per_unfilled_cycle` above)
    -- is checked behaviourally instead: spy on every call the lab makes to
    ``exit_limit`` across repeated cycles where the exit is refused, and
    assert none of them ever carries a nonzero ``unfilled``. Reinstate a
    concession in the lab's call site (``unfilled=rejections`` or similar)
    and this fails; add an unrelated keyword such as ``sellable=`` and it does
    not.
    """
    from tests.test_rest3_lab_core import FAR_EXPIRY as LAB_EXPIRY
    from tests.test_rest3_lab_core import NOW as LAB_NOW
    from tests.test_rest3_lab_core import _lab, _seed_open, _view
    from tests.test_rest3_lab_core import _quote as _lab_quote

    strategy_lab = _lab()
    book = strategy_lab.books[0]
    occ = f"TSLA{LAB_EXPIRY:%y%m%d}C{360000:08d}"
    # max_hold_hours=2.0 in `_spec`'s defaults; opened 3h ago so every cycle
    # below closes on TIME, and the position stays open (REJECTED, no fills)
    # for the next cycle to exercise identically.
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00,
              opened_at=LAB_NOW - dt.timedelta(hours=3))
    # One-sided: `OptionQuote.mid` is None, so `SimulatedBroker.submit`
    # rejects outright, every cycle, with no fills -- the position is never
    # closed and never stops being a candidate for the next cycle's exit.
    quote = _lab_quote(LAB_EXPIRY, 360.0, "C", 0.0, 0.05)
    view = _view([quote])
    marks = {sym: m.value for sym, m in view.marks.items()}

    calls: list[dict] = []
    real_exit_limit = lab.exit_limit

    def _spy(quote, urgency="normal", **kw):
        calls.append(kw)
        return real_exit_limit(quote, urgency, **kw)

    monkeypatch.setattr(lab, "exit_limit", _spy)

    for n in range(5):
        closed = strategy_lab._run_exits(
            book, view, marks, LAB_NOW + dt.timedelta(minutes=n))
        assert closed == [], "a rejected exit must not be reported as a close"

    assert len(calls) == 5, (
        f"expected the lab to attempt the exit every cycle, got {len(calls)}")
    assert all(kw.get("unfilled", 0) == 0 for kw in calls), (
        f"the lab conceded a limit across refused cycles like the desk does: "
        f"{calls}")


def test_the_concession_is_capped_and_never_below_the_minimum_tick():
    """Past the cap the venue and the book disagree by more than staleness;
    that is the EXIT NOT FILLING alarm's to report, not a reason to offer the
    contract for nothing. And nothing is ever offered under the tick."""
    q = _q()
    capped = round(STALE_BID * (1 - EXIT_CONCESSION_CAP), 2)
    far = int(EXIT_CONCESSION_CAP / EXIT_CONCESSION_PER_UNFILLED) + 50
    assert exit_limit(q, unfilled=far) == pytest.approx(capped, abs=0.011)
    assert exit_limit(q, unfilled=far) >= capped - 0.01
    tiny = quote(occ_symbol=HELD, expiry=EXPIRY, bid=0.01, ask=0.05,
                 delta=0.05, theta=-0.01)
    assert exit_limit(tiny, unfilled=far) == pytest.approx(MIN_TICK)
    nan = quote(occ_symbol=HELD, expiry=EXPIRY, bid=float("nan"), ask=0.05)
    assert exit_limit(nan, unfilled=far) == pytest.approx(MIN_TICK)


def test_the_concession_ends_when_the_rules_stop_wanting_out():
    """A run of refusals is about one decision. Once the rules say hold, the
    next exit starts again from the book, not from a discount left behind."""
    pf = _book()
    broker = _LiveBidBelowTheBook(live_bid=0.50, clock=AT)
    eng = _engine(pf, _snap([_q()]), broker=broker)
    _cycle(eng, 0)
    _cycle(eng, 1)
    assert broker.offers[1] < broker.offers[0]
    # Recovered: a mark near cost, nothing fires.
    _cycle(eng, 2, bid=2.25, mark=2.30)
    assert len(broker.offers) == 2
    _cycle(eng, 3)
    assert broker.offers[2] == pytest.approx(STALE_BID), broker.offers


def test_a_lower_exit_limit_books_no_worse_a_price_in_the_simulator():
    """The pessimistic simulator fills a sell at its own worse view whatever
    the limit says; a conceded limit changes whether it fills, never the price."""
    q = _q()
    prices = []
    for n in (0, 3):
        intent = OrderIntent(
            legs=[Leg(quote=q, side=Side.SELL)], quantity=1,
            limit_price=exit_limit(q, unfilled=n), submitted_at=AT,
            profit_target=100.0, quote_age_s=900.0, underlying_age_s=900.0)
        order = SimulatedBroker(clock=AT).submit(intent, f"exit-{n}")
        assert order.status is OrderStatus.FILLED
        prices.append(order.fills[0].price)
    assert prices[0] == pytest.approx(prices[1])
