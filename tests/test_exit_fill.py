"""EXIT-FILL (13 Oct 2026): how an exit the rules have already decided is OFFERED to the venue.

The operator, 13 Oct 2026: "didn't exit in the right time as well when it go profit". The +$12
tier fired twice on TSLA261014C00380000 on a fresh printed bid ($1.40, then $1.38). Both sells
were struck AT that bid and both were cancelled at the 5.5 s deadline; the next offer was a cycle
later, the bid had fallen, and the lot was sold at $1.12 by the clock, $14 under what it cost.
Of 37 real-time Webull exit orders in the ledger 11 were cancelled unfilled.

What is built, and what these tests hold it to: the FIRST offer is placed a few ticks under the
printed bid (a marketable sell executes at the venue's best bid, so this changes what is refused
and not what comes back), and a declined exit is offered ONCE more inside the same cycle -- after
the venue has CONFIRMED the first one gone and says nothing rests on the contract, never two
live sells on one lot -- instead of waiting a minute. Paper only; prod is 0 at every door.

Nothing here touches a venue. Every broker is a fake written in this file or a SimulatedBroker.
Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import time

import pytest

from tbot.broker.base import BrokerError, Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    ENV_RANGES,
    EXIT_FILL_PINNED,
    EXIT_FILL_RANGES,
    EXIT_FILL_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.engine import EXIT_RETRY_MIN_LEFT_S, ExitRequote
from tbot.risk.exits import (
    EXIT_CONCESSION_FLOOR_FRACTION,
    MUST_FILL_REASONS,
    ExitDecision,
    ExitReason,
    ExitRules,
    exit_concession_ticks,
    exit_limit,
    exit_retry_limit,
)
from tbot.risk.order import Side
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, value_sources
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.test_config_sync import _Rows, _Table
from tests.test_exits_and_marks import NOW, _book, _engine, _snap
from tests.test_risk_rules import quote

OCC = "TSLA261014C00380000"
EXPIRY = dt.date(2026, 10, 14)
PROD = {"TBOT_PROFILE": "prod"}
TICKS, RETRY = "exit_first_concession_ticks", "exit_retry_max_in_cycle"

# The two lots of 13 Oct, as recorded: bought at $1.26, the book printed 1.40 / 1.41 at 14:07:48.
PAID = 1.26
PRINTED_BID, PRINTED_ASK = 1.40, 1.41

ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
               first_concession_ticks=3, retry_max_in_cycle=1)
OFF = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)


class Venue(SimulatedBroker):
    """The paper venue as the ledger records it.

    A sell at or under its LIVE bid executes at the live bid, whatever the limit (13 of 13
    recorded sells that filled under the printed bid filled above their limit); a sell above it
    rests and is cancelled unfilled at the deadline. ``live_bids`` is the live bid at each
    successive submit (the last repeats), so a test says how far the book moved between the read
    and the order. ``resting`` scripts what ``resting_sell_on_contract`` answers per call.
    """

    def __init__(self, live_bids, *, resting=None, raises_on=(), **kw):
        super().__init__(**kw)
        self.live_bids = list(live_bids)
        self.offers: list[float] = []
        self.keys: list[str] = []
        self.intents: list = []
        self._resting = list(resting) if resting is not None else [False]
        self.raises_on = set(raises_on)
        self.asked_resting = 0
        self.partial = False

    def resting_sell_on_contract(self, occ):
        self.asked_resting += 1
        i = min(self.asked_resting - 1, len(self._resting) - 1)
        return self._resting[i]

    def submit(self, intent, idempotency_key):
        n = len(self.offers)
        self.offers.append(intent.limit_price)
        self.keys.append(idempotency_key)
        self.intents.append(intent)
        if n in self.raises_on:
            raise BrokerError("webull: order was sent and its outcome is unknown")
        live = self.live_bids[min(n, len(self.live_bids) - 1)]
        leg = intent.legs[0]
        if intent.limit_price > live + 1e-9:
            return PlacedOrder(
                order_id=f"declined-{n}", idempotency_key=idempotency_key,
                status=OrderStatus.CANCELLED, intent=intent,
                submitted_at=intent.submitted_at, venue=self.venue, fills=[])
        qty = 1 if self.partial else intent.quantity
        return PlacedOrder(
            order_id=f"filled-{n}", idempotency_key=idempotency_key,
            status=OrderStatus.CANCELLED if self.partial else OrderStatus.FILLED,
            intent=intent, submitted_at=intent.submitted_at, venue=self.venue,
            fills=[Fill(occ_symbol=leg.quote.occ_symbol, quantity=-qty, price=live,
                        fees=0.04, filled_at=intent.submitted_at, venue=self.venue)])


def _q(bid=PRINTED_BID, ask=PRINTED_ASK, **kw):
    return quote(occ_symbol=OCC, expiry=EXPIRY, bid=bid, ask=ask, delta=0.30, theta=-0.05, **kw)


def _scene(live_bids, *, rules=ON, bid=PRINTED_BID, ask=PRINTED_ASK, paid=PAID, lots=1,
           venue_kw=None, requote=None):
    q = _q(bid, ask)
    pf = _book(OCC, price=paid, at=NOW - dt.timedelta(minutes=30), cash=1000.0)
    for i in range(lots - 1):
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=paid, fees=0.04,
                           filled_at=NOW - dt.timedelta(minutes=29), spread_at_fill=0.02),
                      fill_key=f"another-lot-{i}")
    snap = _snap([q], NOW)
    venue = Venue(live_bids, clock=NOW, **(venue_kw or {}))
    eng = _engine(pf, snap, broker=venue, exit_rules=rules)
    if requote is not None:
        eng.exit_requote = requote
    return eng, venue, q, snap, pf


def _cycle(eng, q, snap, *, started=None):
    return eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap,
                          started=time.monotonic() if started is None else started)


def _requote(bid, ask=None, *, at=None, calls=None):
    stamp = at if at is not None else NOW + dt.timedelta(seconds=15)

    def ask_it(occ):
        if calls is not None:
            calls.append(occ)
        return ExitRequote(bid=bid, ask=ask if ask is not None else round(bid + 0.01, 2),
                           bid_size=20.0, ask_size=20.0, quoted_at=stamp)
    return ask_it


# =========================================================== 1. the 13 Oct case, replayed
def test_a_quick_profit_sell_was_priced_at_the_printed_bid_and_cancelled_unfilled():
    """14:07:46 on 13 Oct: the tier fired on a fresh printed bid of $1.40 (+$14), the sell was
    struck AT $1.40, and the venue's bid had ticked to $1.38 by the time it arrived. The order
    rested above the best bid and was cancelled at the deadline.

    As it was (no concession, no retry) the order is declined and the lot is still held. With the
    concession the same offer is three ticks under the printed bid, is marketable, and the lot is
    sold at the venue's bid -- inside the first cycle."""
    eng, venue, q, snap, pf = _scene([1.38], rules=OFF)
    lines = _cycle(eng, q, snap)
    assert venue.offers == [PRINTED_BID], "the old offer is struck at the printed bid"
    assert pf.positions[OCC].quantity == 1, "and the venue declined it: the lot is still held"
    assert any("did not fill" in ln for ln in lines), lines

    eng, venue, q, snap, pf = _scene([1.38], rules=ExitRules(
        quick_profit_enabled=True, quick_profit_dollars=12.0, first_concession_ticks=3))
    lines = _cycle(eng, q, snap)
    assert venue.offers == [pytest.approx(1.37)], venue.offers
    assert pf.positions[OCC].quantity == 0, f"the lot was not sold: {lines}"
    # booked at the venue's own bid, not at the conceded limit
    assert pf.positions[OCC].realised == pytest.approx((1.38 - PAID) * 100 - 0.08, abs=0.5), (
        pf.positions[OCC])
    assert any("quick_profit" in ln and "[closed]" in ln for ln in lines), lines


def test_an_exit_limit_was_above_the_bid_the_venue_held():
    """The function the engine and the lab price by. A limit AT the printed bid rests above a bid
    that has ticked down one tick; the first offer is placed ``ticks`` ticks under, on the grid,
    never above the bid and never under 85% of it."""
    q = _q()
    assert exit_limit(q) == pytest.approx(1.40), "no ticks asked: the printed bid, as always"
    for k, want in [(1, 1.39), (2, 1.38), (3, 1.37), (6, 1.34), (10, 1.30)]:
        assert exit_limit(q, concession_ticks=k) == pytest.approx(want), k
    # The venue's bid is two ticks under the printed one: three ticks is marketable, none is not.
    live = 1.38
    assert exit_limit(q) > live and exit_limit(q, concession_ticks=3) <= live
    # The grid: $0.05 from $3.00. 3.05 steps to 3.00, then to 2.99 on the penny grid.
    big = _q(bid=3.05, ask=3.10)
    assert exit_limit(big, concession_ticks=1) == pytest.approx(3.00)
    assert exit_limit(big, concession_ticks=2) == pytest.approx(2.99)
    assert exit_limit(big, concession_ticks=3) == pytest.approx(2.98)
    # It rounds the bid DOWN first, so a limit is never above what the book printed.
    odd = _q(bid=1.404, ask=1.41)
    assert exit_limit(odd, concession_ticks=2) == pytest.approx(1.38)


def test_a_concession_sold_below_the_stated_floor():
    """Three ticks is 2% of a $1.40 contract and 20% of a $0.15 one. The tick term is raised to
    85% of the printed bid (rounded UP) and never below, whatever the count; never above the bid;
    never under the minimum tick; and the per-unfilled ladder keeps its own deeper cap."""
    assert EXIT_CONCESSION_FLOOR_FRACTION == 0.85
    for bid, ticks in [(0.20, 10), (0.15, 3), (0.12, 10), (0.50, 20), (1.40, 10), (0.05, 5),
                       (0.01, 5), (0.30, 6)]:
        got = exit_limit(_q(bid=bid, ask=round(bid + 0.02, 2)), concession_ticks=ticks)
        assert got <= bid + 1e-9, (bid, ticks, got)
        assert got >= 0.01 - 1e-9
        floor = round(-(-(bid * EXIT_CONCESSION_FLOOR_FRACTION * 100) // 1) / 100, 2)
        assert got >= min(floor, bid) - 1e-9, (bid, ticks, got, floor)
    assert exit_limit(_q(bid=0.20, ask=0.22), concession_ticks=10) == pytest.approx(0.17)
    assert exit_limit(_q(bid=0.05, ask=0.07), concession_ticks=5) == pytest.approx(0.05)
    # A count that cannot be read is no concession, never a discount.
    for junk in (None, True, False, -3, 2.5, "3", float("nan")):
        assert exit_limit(_q(), concession_ticks=junk) == pytest.approx(1.40), junk
        assert exit_concession_ticks(ExitReason.TIME, junk) == 0, junk
    # The ladder is the deeper cap and the tick term only ever adds: lower of the two.
    q = _q(bid=1.00, ask=1.02)
    assert exit_limit(q, unfilled=2, concession_ticks=3) == pytest.approx(
        min(exit_limit(q, unfilled=2), exit_limit(q, concession_ticks=3)))
    assert exit_limit(q, unfilled=2, concession_ticks=1) == pytest.approx(
        exit_limit(q, unfilled=2))
    # No readable bid: the one marketable limit there is, as it always was.
    assert exit_limit(_q(bid=float("nan"), ask=1.0), concession_ticks=3) == pytest.approx(0.01)


# ================================================= 2. who gets how many ticks, and why
def test_a_stop_exit_conceded_nothing():
    """A stop fires because the contract is falling, so the bid at the venue is the one most
    likely to be under the printed one. At the paper dial the stop is offered TWICE the ticks a
    profit or clock rung is, from the first attempt -- through the engine, not only the function."""
    assert ExitReason.STOP in MUST_FILL_REASONS and ExitReason.SESSION_END in MUST_FILL_REASONS
    assert ExitReason.QUICK_PROFIT not in MUST_FILL_REASONS
    assert exit_concession_ticks(ExitReason.STOP, 3) == 6
    assert exit_concession_ticks(ExitReason.QUICK_PROFIT, 3) == 3
    assert exit_concession_ticks(ExitReason.TIME, 3) == 3
    assert exit_concession_ticks(ExitReason.STOP, 3, attempt=1) == 12
    assert exit_concession_ticks(ExitReason.TIME, 3, attempt=2) == 9

    # A lot bought at 1.60 whose bid is 0.75: -53% on the bid against the ladder's 50% stop.
    eng, venue, q, snap, _pf = _scene([0.75], rules=ExitRules(first_concession_ticks=3),
                                     bid=0.75, ask=0.77, paid=1.60)
    lines = _cycle(eng, q, snap)
    assert lines and "stop" in lines[0], lines
    assert venue.offers == [pytest.approx(0.69)], (
        f"the stop was offered {venue.offers}: not six ticks under the printed 0.75")
    assert venue.intents[0].meta["concession_ticks"] == 6
    assert venue.intents[0].meta["printed_bid"] == pytest.approx(0.75)

    # The profit rung of the same dial is offered three.
    eng, venue, q, snap, _pf = _scene([1.40], rules=ExitRules(
        quick_profit_enabled=True, quick_profit_dollars=12.0, first_concession_ticks=3))
    _cycle(eng, q, snap)
    assert venue.offers == [pytest.approx(1.37)]
    assert venue.intents[0].meta["concession_ticks"] == 3


def test_the_default_rules_offered_the_printed_bid_and_never_retried():
    """Requirement zero: a bare ``ExitRules()`` -- every test, the lab, a replay, a prod profile --
    offers the printed bid once, exactly as before."""
    plain = ExitRules()
    assert (plain.first_concession_ticks, plain.retry_max_in_cycle) == (0, 0)
    eng, venue, q, snap, pf = _scene([1.30], rules=OFF)
    _cycle(eng, q, snap)
    assert venue.offers == [pytest.approx(PRINTED_BID)], "exactly one offer, at the printed bid"
    assert pf.positions[OCC].quantity == 1
    assert venue.intents[0].meta["concession_ticks"] == 0


# ============================================================ 3. the in-cycle retry
def test_the_retry_waited_a_full_cycle_after_the_deadline_cancel():
    """The bid moved seven ticks between the read and the venue. The first offer (three ticks
    under) is declined at the deadline; as it was, the exit waited a minute for a new book. Now
    the freshest printed bid is read and the exit is offered once more inside the same cycle."""
    calls: list[str] = []
    eng, venue, q, snap, pf = _scene([1.33], requote=_requote(1.34, 1.35, calls=calls))
    lines = _cycle(eng, q, snap)
    assert len(venue.offers) == 2, f"{venue.offers}: one offer, then a minute's wait"
    assert venue.offers[1] < venue.offers[0], "an offer the venue declined is never repeated"
    assert pf.positions[OCC].quantity == 0, "sold inside the same cycle"
    assert calls == [OCC], "the freshest bid of THIS contract was read, once"
    retry = venue.intents[1]
    assert retry.meta["retry_in_cycle"] == 1 and retry.meta["requoted"] is True
    assert retry.meta["printed_bid"] == pytest.approx(1.34)
    assert retry.meta["requote_quoted_at"] == (NOW + dt.timedelta(seconds=15)).isoformat()
    assert retry.meta["concession_ticks"] == 6          # 3 x 2: one further dial down
    assert venue.keys[0] != venue.keys[1], "a retry at a different limit is a different decision"
    assert any("RETRY 1 of 1" in ln and ": closed]" in ln for ln in lines), lines
    # one count of non-fill for the cycle: the run is over, nothing is left standing
    assert eng._unfilled_exit_cycles.get(OCC) is None
    assert eng.exit_findings() == []


def test_the_retry_priced_off_the_cycles_own_book_when_nothing_could_be_read():
    """No reader (or one that answers nothing): the retry is the SAME book, a dial further down.
    It is what the next cycle would have sent, sent now."""
    eng, venue, q, snap, _pf = _scene([1.30])           # no exit_requote at all
    _cycle(eng, q, snap)
    assert len(venue.offers) == 2, venue.offers
    assert venue.intents[1].meta["requoted"] is False
    assert venue.intents[1].meta["printed_bid"] == pytest.approx(PRINTED_BID)
    assert venue.offers[1] < venue.offers[0]
    # a reader that raises is the same thing, never an error out of the stage
    def boom(occ):
        raise RuntimeError("the venue's quote endpoint fell over")
    eng, venue, q, snap, _pf = _scene([1.30], requote=boom)
    _cycle(eng, q, snap)
    assert len(venue.offers) == 2 and venue.intents[1].meta["requoted"] is False


def test_the_retry_left_two_live_sells_on_one_lot():
    """The failure this whole repository's exit interlocks exist for. A retry is sent only after
    the venue has CONFIRMED the first order gone and says -- positively -- that no sell rests on
    the contract. Anything else and the exit waits for the next cycle."""
    # (a) the first order came back cancelled, but the venue still lists a sell on the contract.
    eng, venue, q, snap, pf = _scene([1.30], venue_kw=dict(resting=[False, True]))
    lines = _cycle(eng, q, snap)
    assert len(venue.offers) == 1, f"a second sell went out beside a resting one: {venue.offers}"
    assert pf.positions[OCC].quantity == 1
    assert any("RETRY 1 not sent" in ln for ln in lines), lines

    # (b) the venue's open orders could not be read, for the check that is the retry's own.
    eng, venue, q, snap, pf = _scene([1.30], venue_kw=dict(resting=[False, False, None]))
    lines = _cycle(eng, q, snap)
    assert len(venue.offers) == 1, venue.offers
    assert any("could not be read" in ln for ln in lines), lines

    # (c) ... or answered "yes" there, after the release step said no.
    eng, venue, q, snap, pf = _scene([1.30], venue_kw=dict(resting=[False, False, True]))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 1, venue.offers

    # (d) the adapter's own register of unresolved decisions names this contract's SELL.
    eng, venue, q, snap, pf = _scene([1.30])
    venue.unsettled_legs = lambda: {(OCC, Side.SELL)}
    _cycle(eng, q, snap)
    assert len(venue.offers) == 1, venue.offers

    # (e) the first submit RAISED -- sent, outcome unknown. Nothing is retried, and the lot is
    #     marked so the NEXT cycle waits too.
    eng, venue, q, snap, pf = _scene([1.30], venue_kw=dict(raises_on=[0]))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 1, venue.offers
    assert OCC in eng._exit_outcome_unknown

    # (f) a PARTIAL fill is a sale: the remainder is the next cycle's, never a second order.
    eng, venue, q, snap, pf = _scene([1.40], lots=2)
    venue.partial = True
    _cycle(eng, q, snap)
    assert len(venue.offers) == 1, venue.offers
    assert pf.positions[OCC].quantity == 1

    # (g) the retry's own submit raising leaves the lot marked and sends nothing further.
    eng, venue, q, snap, pf = _scene([1.30], venue_kw=dict(raises_on=[1]))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 2
    assert OCC in eng._exit_outcome_unknown


def test_a_retry_into_a_bid_under_the_price_paid_sold_a_gain_at_a_loss():
    """A rung that sells a GAIN is not re-offered into a fresh bid under the price paid: that sale
    is a loss the rung did not decide, and the next cycle re-decides (the give-back's own
    condition). A loss rung has no such condition: it exists to be out."""
    # the tier fired at 1.40 (+$14); the freshest bid is 1.20, under the $1.26 paid
    eng, venue, q, snap, pf = _scene([1.15], requote=_requote(1.20, 1.22))
    lines = _cycle(eng, q, snap)
    assert len(venue.offers) == 1, venue.offers
    assert pf.positions[OCC].quantity == 1
    assert any("not at or above the $1.26 paid" in ln for ln in lines), lines

    # still above the price paid: it goes
    eng, venue, q, snap, pf = _scene([1.27], requote=_requote(1.30, 1.31))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 2 and pf.positions[OCC].quantity == 0

    # a STOP is retried into any bid
    eng, venue, q, snap, pf = _scene([0.60], rules=ExitRules(
        first_concession_ticks=3, retry_max_in_cycle=1), bid=0.75, ask=0.77, paid=1.60,
        requote=_requote(0.64, 0.66))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 2 and pf.positions[OCC].quantity == 0, venue.offers


def test_the_retry_overran_the_cycle():
    """A retry is never the thing that overruns a cycle: with under ``EXIT_RETRY_MIN_LEFT_S`` of
    the deadline left the exit waits for the next cycle, as it always did."""
    assert EXIT_RETRY_MIN_LEFT_S >= 6.0
    calls: list[str] = []
    eng, venue, q, snap, _pf = _scene([1.30], requote=_requote(1.34, 1.35, calls=calls))
    started = time.monotonic() - (eng.deadline_s - (EXIT_RETRY_MIN_LEFT_S - 1.0))
    _cycle(eng, q, snap, started=started)
    assert len(venue.offers) == 1, "the cycle had 5 s left and a second order went out"
    assert calls == [], "a read was spent on a retry that had no time to go out"
    # with the time, the same scene retries
    eng, venue, q, snap, _pf = _scene([1.30])
    _cycle(eng, q, snap, started=time.monotonic() - 5.0)
    assert len(venue.offers) == 2
    # a driven stage with no clock never retries: there is no budget to spend
    eng, venue, q, snap, _pf = _scene([1.30])
    eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap)
    assert len(venue.offers) == 1


def test_a_slow_requote_spent_the_time_the_retry_needed(monkeypatch):
    """The read itself is on the clock: a requote that takes the cycle under the retry's minimum
    ends the retry. Nothing was placed, so nothing is left to cancel."""
    import tbot.engine as engine_mod

    real = time.monotonic
    skew = {"s": 0.0}
    monkeypatch.setattr(engine_mod.time, "monotonic", lambda: real() + skew["s"])

    def slow_reader(occ):
        skew["s"] += 25.0            # the venue took twenty-five seconds to answer
        return ExitRequote(1.34, 1.35, 5.0, 5.0, NOW + dt.timedelta(seconds=15))

    eng, venue, q, snap, _pf = _scene([1.30], requote=slow_reader)
    _cycle(eng, q, snap)
    assert len(venue.offers) == 1, "a retry went out with the cycle's time already spent"
    assert skew["s"] == 25.0


def test_a_retry_repeated_the_declined_offer_when_the_bid_rose():
    """The venue declined 1.37 against a printed 1.40; the freshest bid is 1.50. Priced from that
    book alone the retry would be 1.42 -- a HIGHER limit than the one just refused. It is the
    declined offer less one tick, and still a different decision."""
    eng, venue, q, snap, pf = _scene([1.30, 1.36], requote=_requote(1.50, 1.52))
    _cycle(eng, q, snap)
    assert venue.offers[0] == pytest.approx(1.37)
    assert venue.offers[1] == pytest.approx(1.36), venue.offers
    assert pf.positions[OCC].quantity == 0
    assert venue.keys[0] != venue.keys[1]


def test_a_retry_below_the_minimum_tick_was_sent():
    """Nothing under one cent exists to offer: a declined offer at the minimum tick is not
    re-sent; the exit waits for the next cycle's book."""
    eng, venue, q, snap, pf = _scene([0.0], rules=ExitRules(
        first_concession_ticks=3, retry_max_in_cycle=1), bid=0.01, ask=0.02, paid=1.00)
    _cycle(eng, q, snap)
    assert venue.offers == [pytest.approx(0.01)], venue.offers
    assert pf.positions[OCC].quantity == 1


def test_the_retry_limit_is_the_declined_offer_less_a_tick_at_most():
    """The pure function the engine prices a retry with."""
    q = _q()
    assert exit_retry_limit(q, declined=1.37, concession_ticks=6, unfilled=1) == pytest.approx(
        1.33)                                      # the ladder (5%) is the deeper of the two
    assert exit_retry_limit(q, declined=1.37, concession_ticks=1) == pytest.approx(1.36)
    rising = _q(bid=1.50, ask=1.52)
    assert exit_retry_limit(rising, declined=1.37, concession_ticks=3) == pytest.approx(1.36)
    assert exit_retry_limit(q, declined=0.01, concession_ticks=3) is None
    assert exit_retry_limit(q, declined=float("nan")) is None
    assert exit_retry_limit(_q(bid=float("nan"), ask=1.0), declined=1.37) is None
    # on the $0.05 grid the step crosses $3.00 correctly
    assert exit_retry_limit(_q(bid=3.10, ask=3.15), declined=3.05, concession_ticks=1
                            ) == pytest.approx(3.00)
    assert exit_retry_limit(_q(bid=3.10, ask=3.15), declined=3.00, concession_ticks=1
                            ) == pytest.approx(2.99)


def test_a_requote_that_was_not_newer_priced_the_retry():
    """An answer that cannot be shown to be newer than the book in hand is the same book again,
    and one-sided or crossed rows are not a price. Each is refused and the cycle's own book
    prices the retry."""
    q_stamped = _q(quoted_at=NOW + dt.timedelta(seconds=10))
    cases = {
        "unstamped": ExitRequote(1.20, 1.22, 5.0, 5.0, None),
        "older": ExitRequote(1.20, 1.22, 5.0, 5.0, NOW),
        "zero bid": ExitRequote(0.0, 1.22, 5.0, 5.0, NOW + dt.timedelta(seconds=30)),
        "crossed": ExitRequote(1.30, 1.22, 5.0, 5.0, NOW + dt.timedelta(seconds=30)),
        "nan": ExitRequote(float("nan"), 1.22, 5.0, 5.0, NOW + dt.timedelta(seconds=30)),
        "naive": ExitRequote(1.20, 1.22, 5.0, 5.0, dt.datetime(2026, 9, 14, 11, 1)),
    }
    for name, answer in cases.items():
        eng, _venue, _q0, _snap0, _pf = _scene([1.30])
        eng.exit_requote = lambda occ, a=answer: a
        used, fresh = eng._requoted(OCC, q_stamped)
        assert fresh is False and used is q_stamped, name
    eng, *_ = _scene([1.30])
    eng.exit_requote = lambda occ: ExitRequote(1.34, 1.36, 9.0, 9.0,
                                               NOW + dt.timedelta(seconds=20))
    used, fresh = eng._requoted(OCC, q_stamped)
    assert fresh is True and used.bid == pytest.approx(1.34) and used.theta == q_stamped.theta


def test_a_dry_run_or_a_zero_dial_sent_a_retry():
    eng, venue, q, snap, _pf = _scene([1.30], rules=ExitRules(
        quick_profit_enabled=True, quick_profit_dollars=12.0, first_concession_ticks=3,
        retry_max_in_cycle=0))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 1
    # a dial above the declared 0..2 is held to two; a bool, a float or a negative is none
    for junk, offers in [(5, 3), (2, 3), (True, 1), (1.0, 1), (-1, 1)]:
        eng, venue, q, snap, _pf = _scene([0.01], rules=ExitRules(
            quick_profit_enabled=True, quick_profit_dollars=12.0, first_concession_ticks=1,
            retry_max_in_cycle=junk), bid=1.40, ask=1.41)
        _cycle(eng, q, snap)
        assert len(venue.offers) == offers, (junk, venue.offers)
    # a dry run sends nothing at all, so nothing is retried
    eng, venue, q, snap, _pf = _scene([1.30])
    eng.dry_run = True
    _cycle(eng, q, snap)
    assert venue.offers == []


def test_a_retry_booked_a_fill_twice_or_forgot_the_cooloff():
    """A retry that fills is booked exactly as the first attempt's would be: once, with the
    quick-profit cool-off remembered so the lot is not bought straight back."""
    eng, venue, q, snap, pf = _scene([1.33])
    _cycle(eng, q, snap)
    assert pf.positions[OCC].quantity == 0, venue.offers
    assert OCC in eng._profit_taken_at
    assert len(venue.offers) == 2
    # a second pass over the same (now empty) book sends nothing
    assert _cycle(eng, q, snap) == []
    assert len(venue.offers) == 2


def test_a_second_retry_is_offered_one_dial_further_down_and_no_more_than_two():
    eng, venue, q, snap, _pf = _scene([0.50], rules=ExitRules(
        quick_profit_enabled=True, quick_profit_dollars=12.0, first_concession_ticks=2,
        retry_max_in_cycle=2))
    _cycle(eng, q, snap)
    assert len(venue.offers) == 3, venue.offers            # first + two retries, never a fourth
    assert venue.offers[0] > venue.offers[1] > venue.offers[2]
    assert [i.meta.get("retry_in_cycle") for i in venue.intents] == [None, 1, 2]
    assert [i.meta["concession_ticks"] for i in venue.intents] == [2, 4, 6]
    assert len(set(venue.keys)) == 3


# ============================================================ 4. config: every door
def test_the_paper_defaults_are_the_decision_and_the_dataclass_defaults_are_not():
    cfg = load_config(env={})
    assert cfg[TICKS] == 3 and cfg[RETRY] == 1
    assert ENV_OVERRIDES["TBOT_EXIT_FIRST_CONCESSION_TICKS"] == TICKS
    assert ENV_OVERRIDES["TBOT_EXIT_RETRY_MAX_IN_CYCLE"] == RETRY
    assert (ExitRules().first_concession_ticks, ExitRules().retry_max_in_cycle) == (0, 0)
    assert EXIT_FILL_PINNED == {TICKS: 0, RETRY: 0} == EXIT_FILL_ROLLBACK


def test_every_bound_of_the_exit_fill_dials_admits_its_default_and_the_way_back():
    for key, (low, high) in EXIT_FILL_RANGES.items():
        assert low <= DEFAULTS[key] <= high and low == 0, key
        assert BOUNDS[key] == ENV_RANGES[key] == (low, high), (
            f"{key}: the two doors were given different bounds")
    assert EXIT_FILL_RANGES[TICKS] == (0, 10) and EXIT_FILL_RANGES[RETRY] == (0, 2)


@pytest.mark.parametrize("key,value", [
    (TICKS, 11), (TICKS, -1), (TICKS, 2.5), (TICKS, True), (TICKS, "3"),
    (RETRY, 3), (RETRY, -1), (RETRY, 0.5), (RETRY, False), (RETRY, None),
])
def test_a_row_outside_the_exit_fill_bounds_was_accepted(key, value):
    accepted, complaints = validate_overlay({key: value}, DEFAULTS)
    assert accepted == {} and complaints, (key, value)


@pytest.mark.parametrize("key,value", [(TICKS, 0), (TICKS, 10), (TICKS, 3), (TICKS, 4.0),
                                       (RETRY, 0), (RETRY, 2), (RETRY, 1)])
def test_a_row_inside_the_exit_fill_bounds_was_refused(key, value):
    accepted, _ = validate_overlay({key: value}, DEFAULTS)
    assert accepted == {key: int(value)} and isinstance(accepted[key], int)


def test_an_environment_value_outside_the_exit_fill_bounds_was_accepted(caplog):
    with caplog.at_level(logging.ERROR):
        assert load_config({"TBOT_EXIT_FIRST_CONCESSION_TICKS": "11"})[TICKS] == 3
        assert load_config({"TBOT_EXIT_RETRY_MAX_IN_CYCLE": "3"})[RETRY] == 1
        assert load_config({"TBOT_EXIT_FIRST_CONCESSION_TICKS": "-2"})[TICKS] == 3
    assert load_config({"TBOT_EXIT_FIRST_CONCESSION_TICKS": "0"})[TICKS] == 0
    assert load_config({"TBOT_EXIT_FIRST_CONCESSION_TICKS": "10"})[TICKS] == 10
    assert load_config({"TBOT_EXIT_RETRY_MAX_IN_CYCLE": "2"})[RETRY] == 2


# ---------------------------------------------------- one test per prod door
def test_the_concession_reached_a_prod_profile_at_the_loader_default():
    """Door 0: nobody asked for anything. A prod profile offers every exit once, at the bid."""
    cfg = load_config(env=dict(PROD))
    assert (cfg[TICKS], cfg[RETRY]) == (0, 0)
    assert cfg["profile"] == "prod"
    # and the paper default is unaffected: the counter-case
    assert (load_config(env={})[TICKS], load_config(env={})[RETRY]) == (3, 1)


def test_the_concession_reached_a_prod_profile_through_the_environment():
    """Door 1: a ``TBOT_*`` line asking for the paper numbers, and for more."""
    for ticks, retry in [("3", "1"), ("10", "2"), ("1", "1")]:
        cfg = load_config(env={**PROD, "TBOT_EXIT_FIRST_CONCESSION_TICKS": ticks,
                               "TBOT_EXIT_RETRY_MAX_IN_CYCLE": retry})
        assert (cfg[TICKS], cfg[RETRY]) == (0, 0), (ticks, retry)


def test_the_concession_reached_a_prod_profile_through_a_real_money_venues_credentials():
    """Door 2: ``TBOT_PROFILE=paper`` beside real-money credentials is prod, and runs prod's
    exit -- the venue wins over the line, as it does for every other paper-only key."""
    for creds in ({"HOOD_USERNAME": "set"}, {"IBKR_ACCOUNT": "U1234567"}):
        cfg = load_config(env={"TBOT_PROFILE": "paper", **creds,
                               "TBOT_EXIT_FIRST_CONCESSION_TICKS": "5",
                               "TBOT_EXIT_RETRY_MAX_IN_CYCLE": "2"})
        assert cfg["profile"] == "prod"
        assert (cfg[TICKS], cfg[RETRY]) == (0, 0), creds


def test_the_concession_reached_a_prod_profile_through_a_settings_row():
    """Door 3: a shared row, applied after the environment AND after the table."""
    prod = load_config(env=dict(PROD))
    merged = apply_overlay(prod, {TICKS: 5, RETRY: 2}, env=dict(PROD))
    assert (merged[TICKS], merged[RETRY]) == (0, 0)
    # `enforce_profile` is the second application: no type slips by `!=`
    for junk in (5, 3.0, True, float("nan"), "3", 0.0, False):
        out = enforce_profile({**DEFAULTS, TICKS: junk, RETRY: junk}, dict(PROD))
        assert (out[TICKS], out[RETRY]) == (0, 0), junk
        assert type(out[TICKS]) is int and type(out[RETRY]) is int
    # paper is never clamped
    out = enforce_profile({**DEFAULTS, TICKS: 7, RETRY: 2}, {})
    assert (out[TICKS], out[RETRY]) == (7, 2)
    merged = apply_overlay(load_config(env={}), {TICKS: 5, RETRY: 2}, env={})
    assert (merged[TICKS], merged[RETRY]) == (5, 2)


def test_the_concession_reached_a_prod_profile_through_the_build(tmp_path):
    """Door 4: what the application is BUILT with, on a prod profile with the paper numbers
    asked for in a settings row AND a line, and the rules and reader the engine then has."""
    from tbot import app as app_mod

    (tmp_path / "config_cache.json").write_text(json.dumps({TICKS: 5, RETRY: 2}))
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                         "TBOT_EXIT_FIRST_CONCESSION_TICKS": "5",
                         "TBOT_EXIT_RETRY_MAX_IN_CYCLE": "2"})
    try:
        cfg, rules, reader = app.config, app.engine.exit_rules, app.engine.exit_requote
    finally:
        app.close()
    assert (cfg[TICKS], cfg[RETRY]) == (0, 0)
    assert (rules.first_concession_ticks, rules.retry_max_in_cycle) == (0, 0)
    assert reader is None, "a prod profile built a reader for a retry it never makes"


def test_the_paper_build_carried_the_dials_to_the_engine(tmp_path):
    """The reader of what the config says (CLAUDE.md: a writer with no reader is not a feature):
    the paper boot hands both counts to the rules the engine decides with."""
    from tbot import app as app_mod

    (tmp_path / "config_cache.json").write_text(json.dumps({RETRY: 2}))
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                         "TBOT_EXIT_FIRST_CONCESSION_TICKS": "4"})
    try:
        rules = app.engine.exit_rules
        assert rules.first_concession_ticks == 4, "the environment line did not arrive"
        assert rules.retry_max_in_cycle == 2, "the settings row did not arrive"
        assert app.engine.exit_requote is None, "no Webull chain builder is armed in a test build"
    finally:
        app.close()


# ----------------------------------------------------------------- rollback and boot
def test_the_exit_fill_rollback_rows_were_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The defaults (3 and 1) ARE the decision, so the documented way back is two rows at 0 -- and
    a bare ``config_sync --apply`` deletes every disagreeing row, which would re-seed 3 and 1
    under the operator's rollback (QUICK-PROFIT-2 F9, in two new keys)."""
    rows = {TICKS: 0, RETRY: 0}
    config = load_config(env={})
    assert standing_rollback_rows(config, rows) == {TICKS, RETRY}
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text
    # a row that is NOT the way back is ordinary drift; a bool False is not a zero
    assert standing_rollback_rows(config, {TICKS: 3, RETRY: 1}) == frozenset()
    assert standing_rollback_rows(config, {TICKS: False, RETRY: False}) == frozenset()


def test_the_boot_line_named_both_values_and_where_each_came_from(caplog):
    from tbot.app import EXIT_FILL_KEYS, _report_exit_fill

    env = {"TBOT_EXIT_FIRST_CONCESSION_TICKS": "5"}
    built_in = dict(load_config(env))
    rows = {RETRY: 2}
    config = {**built_in, **rows}
    with caplog.at_level(logging.INFO, logger="tbot"):
        line = _report_exit_fill(config, built_in, rows, env)
    text = "\n".join(r.getMessage() for r in caplog.records)
    for key in EXIT_FILL_KEYS:
        assert f"{key}=" in text
    assert "[environment]" in text and "[settings row" in text
    assert "5 tick(s) under the printed bid" in text and "10 on a stop" in text
    assert "up to 2 more time(s)" in text and "Rollback: set both to 0" in line

    # a prod profile that pinned a line's request says so, never shows it as obeyed
    caplog.clear()
    penv = {**PROD, "TBOT_EXIT_FIRST_CONCESSION_TICKS": "5", "TBOT_EXIT_RETRY_MAX_IN_CYCLE": "2"}
    pcfg = load_config(penv)
    with caplog.at_level(logging.INFO, logger="tbot"):
        _report_exit_fill(pcfg, pcfg, {}, penv)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "AT the printed bid" in text and "waits for the next cycle" in text
    assert "pinned to 0 by the prod profile" in text, text
    src = value_sources(EXIT_FILL_KEYS, load_config({}), {}, env={})
    assert src[TICKS] == "default"


def test_a_prod_pin_is_a_pin_not_a_ceiling_and_prod_keeps_the_old_lab():
    """The Strategy Lab prices its exits with no concession and no retry whatever the dial
    says: it has no venue to decline anything (``shadow_learning/research/lab.py`` passes neither)."""
    import inspect

    import tbot.shadow_learning.research.lab as lab_mod

    src = inspect.getsource(lab_mod)
    assert "concession_ticks" not in src and "retry_max_in_cycle" not in src


# ======================================================= the watch tick and the reader seam
def test_a_watch_tick_retried_inside_its_own_attempt_budget():
    """HELD-WATCH-B's 5 s tick has its own attempt budget and send path, and its next tick IS the
    retry five seconds later. The in-cycle retry is the 60 s cycle's: called with
    ``watch_tick=True`` it does nothing, whatever the venue answered; the same call without it
    does retry."""
    eng, venue, q, snap, _pf = _scene([1.30])
    eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap)      # no clock: one offer, no retry
    assert len(venue.offers) == 1
    first = venue.intents[0]
    declined = PlacedOrder(order_id="declined", idempotency_key="k", status=OrderStatus.CANCELLED,
                           intent=first, submitted_at=NOW, venue=venue.venue, fills=[])
    decision = ExitDecision(ExitReason.QUICK_PROFIT, "the bid is $14 over what was paid")
    pos = eng.portfolio.positions[OCC]
    kw = dict(decision=decision, first=first, order=declined, quote=q, sellable=None,
              started=time.monotonic(), now=NOW, closed=[], exit_book=None)
    eng._retry_exit_in_cycle(pos, watch_tick=True, **kw)
    assert len(venue.offers) == 1, "a watch tick sent an in-cycle retry"
    eng._retry_exit_in_cycle(pos, **kw)
    assert len(venue.offers) == 2, "the same call from the 60 s cycle does retry"


def test_the_requote_reader_the_build_hands_the_engine_dropped_the_venues_stamp():
    """``app._make_exit_requote``: the closure over the chain builder's ``refresh``. One symbol,
    no stock print, and it carries the VENUE's stamp, not this machine's."""
    from types import SimpleNamespace

    from tbot.app import _make_exit_requote

    stamp = dt.datetime(2026, 10, 13, 18, 8, 0, tzinfo=dt.UTC)
    asked: list = []

    class Builder:
        def refresh(self, symbols, wall_now, *, purpose, with_stock):
            asked.append((list(symbols), purpose, with_stock))
            q = SimpleNamespace(bid=1.34, ask=1.36, bid_size=12.0, ask_size=9.0)
            ans = SimpleNamespace(quote=q, quote_time=stamp)
            return SimpleNamespace(answers={OCC: ans}, received_at=wall_now)

    assert _make_exit_requote(None, read_only=False) is None
    assert _make_exit_requote(Builder(), read_only=True) is None
    got = _make_exit_requote(Builder(), read_only=False)(OCC)
    assert asked == [([OCC], "held", False)], "one contract, the held purpose, no stock read"
    assert got == ExitRequote(bid=1.34, ask=1.36, bid_size=12.0, ask_size=9.0, quoted_at=stamp)

    class Silent:
        def refresh(self, symbols, wall_now, *, purpose, with_stock):
            return SimpleNamespace(answers={}, received_at=None)

    assert _make_exit_requote(Silent(), read_only=False)(OCC) is None
