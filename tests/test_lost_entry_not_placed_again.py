"""A lost entry was placed again one cent higher, beside itself.

``WebullBroker.submit`` raises "was sent and its outcome is unknown" when the
place reached the venue and every poll and the cancel then failed. The order
may still be working. The adapter refuses a second placement **of that
decision**, and a decision is its client order id: a digest of a key that
carries the limit. The engine's exit path gained a contract-level hold for the
same shape (``_exit_outcome_unknown``, BLIND-RUN-A survivor 3); the entry path
had none. Its only guards were cooling-off, ``evaluate``, dry run,
``offered_this_tick`` and ``_venue_refusal``, and none of them can see an order
the book does not hold.

So the next cycle's re-proposal of the same contract at a limit one cent
different was a new key, a new client order id, not in the register, and it
went out. Reproduced against the real adapter (BLIND-RUN-BCD-CRITM survivor 0):
cycle 1 placed at 1.01 and was lost; cycle 2 placed at 1.02 and was lost too,
leaving two DAY BUY limits on one contract. Both can fill. R2, R15 and R16 size
from the book, which holds neither, so the lost order's full size is outside
every per-position and portfolio cap.

**Requirement zero, in both directions.** The hold is scoped to the contract
and side of an order the adapter actually lost, and it lifts the moment the
venue settles that order. A different contract, the opposite side, and the same
contract once the venue has said CANCELLED all still reach the venue.

Nothing here touches the network. The venue is the scripted fake from
``tests/test_unsettled_ghost_clears.py``, and the engine is the real one,
ticking.
"""
import datetime as dt
from dataclasses import replace

import pytest

from tbot.broker.base import BrokerError
from tbot.broker.webull import client_order_id
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_unsettled_ghost_clears import (
    TRADING_TS,
    FakeVenue,
    Resp,
    broker,
    history_row,
    quote,
)

OCC = "TSLA260925P00360000"
OTHER = "TSLA260925P00355000"


def entry(limit: float, *, occ: str = OCC, side: Side = Side.BUY,
          strike: float = 360.0) -> OrderIntent:
    q = quote(occ_symbol=occ, strike=strike)
    return OrderIntent(legs=[Leg(quote=q, side=side)], quantity=1,
                       limit_price=limit, submitted_at=TRADING_TS,
                       profit_target=q.round_trip_friction() * 20,
                       quote_age_s=60.0, underlying_age_s=5.0)


def losing_venue() -> FakeVenue:
    """A venue that accepts every place and then answers nothing about it."""
    venue = FakeVenue()
    venue._details = RuntimeError("502 Bad Gateway")
    venue._cancel = RuntimeError("502 Bad Gateway")
    return venue


def ladder_at_full(at: dt.datetime) -> CapabilityLadder:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for name in registry.sources:
        registry.get(name).record_success(at.astimezone(dt.UTC),
                                          content_ts=at.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(at, market_open=True)
    ladder.evaluate(at, market_open=True)
    return ladder


def engine_over(venue: FakeVenue, proposals: list[list[OrderIntent]], *,
                adapter=None, at: dt.datetime = TRADING_TS) -> Engine:
    """The real engine over the real adapter; one list of intents per tick."""
    queue = list(proposals)
    snapshot = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=at, ingest_ts=at,
        spot=360.0, quotes=[quote(), quote(occ_symbol=OTHER, strike=355.0)])
    return Engine(
        ladder=ladder_at_full(at), portfolio=Portfolio(starting_cash=5000.0),
        broker=adapter or broker(venue), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: snapshot,
        propose=lambda *_: list(queue.pop(0)) if queue else [],
        marks=lambda: {}, dry_run=False, exit_rules=None)


def limits(venue: FakeVenue) -> list[str]:
    return [p.get("limit_price") or p.get("orders", [{}])[0].get("limit_price")
            for p in venue.placed]


def refusals(result) -> list[str]:
    return [e for e in result.errors if "outcome is unknown" in e
            and "no entry" in e]


# ----------------------------------------------------------- the defect
def test_a_lost_entry_is_not_placed_again_a_cent_higher():
    venue = losing_venue()
    eng = engine_over(venue, [[entry(1.01)], [entry(1.02)]])

    first = eng.tick(TRADING_TS)
    assert len(venue.placed) == 1, [str(d) for d in first.decisions]
    assert eng.broker._unsettled, "the fixture did not lose the first order"

    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))

    assert len(venue.placed) == 1, (
        f"a second BUY went out beside a lost one on the same contract: "
        f"limits {limits(venue)}")
    assert refusals(second), second.errors
    assert eng.portfolio.positions.get(OCC) is None


def test_a_lost_entry_is_not_placed_again_by_the_next_candidate_in_one_cycle():
    """The same hole inside one tick: two candidates, one cent apart.

    ``offered_this_tick`` is keyed on the limit, so it lets the second through.
    """
    venue = losing_venue()
    eng = engine_over(venue, [[entry(1.01), entry(1.02)]])

    result = eng.tick(TRADING_TS)

    assert len(venue.placed) == 1, (
        f"two BUYs on one contract in one cycle: limits {limits(venue)}")
    assert refusals(result), result.errors


# ------------------------------------------- requirement zero: what still goes
def test_a_lost_entry_does_not_hold_back_a_different_contract():
    venue = losing_venue()
    eng = engine_over(venue, [[entry(1.01)],
                              [entry(1.02, occ=OTHER, strike=355.0)]])
    eng.tick(TRADING_TS)
    second = eng.tick(TRADING_TS + dt.timedelta(minutes=1))

    assert len(venue.placed) == 2, second.errors
    assert not refusals(second), second.errors


def test_a_lost_entry_the_venue_then_cancelled_frees_its_contract():
    """Settled is settled: the next cycle's reconcile reads CANCELLED, 0 of 1.

    The hold lives exactly as long as the adapter's register holds the order,
    and the register is emptied by the reconcile that runs before entries on
    every cycle.
    """
    venue = losing_venue()
    eng = engine_over(venue, [[entry(1.01)], [entry(1.02)], [entry(1.03)]])
    eng.tick(TRADING_TS)
    (lost,) = eng.broker._unsettled

    # Held while the venue says nothing about it...
    held = eng.tick(TRADING_TS + dt.timedelta(minutes=1))
    assert refusals(held) and len(venue.placed) == 1, held.errors

    # ...and released on the cycle the venue answers.
    venue.history = Resp({"data": [history_row("CANCELLED", coid=lost)]})
    third = eng.tick(TRADING_TS + dt.timedelta(minutes=2))

    assert lost not in eng.broker._unsettled, "the venue's CANCELLED went unread"
    assert len(venue.placed) == 2, (
        f"the contract stayed held after the venue settled the lost order: "
        f"{third.errors}")
    assert not refusals(third), third.errors


def test_a_lost_sell_does_not_hold_back_a_buy_on_the_same_contract():
    """Held by contract AND side. A lost exit is the exit path's business.

    Two BUYs on one contract is the double position the caps never saw; a BUY
    beside a possibly-live SELL is not that, and refusing it would stop a
    legitimate entry on the strength of an order the entry cannot duplicate.
    """
    venue = losing_venue()
    adapter = broker(venue)
    with pytest.raises(BrokerError):
        adapter.submit(entry(0.97, side=Side.SELL), "exit|lost|sell")
    assert adapter._unsettled == {client_order_id("exit|lost|sell")}
    assert adapter.unsettled_legs() == frozenset({(OCC, Side.SELL)})

    eng = engine_over(venue, [[entry(1.01)]], adapter=adapter)
    result = eng.tick(TRADING_TS)

    assert len(venue.placed) == 2, result.errors
    assert not refusals(result), result.errors


def test_a_ghost_lost_yesterday_does_not_hold_its_contract_today():
    """A DAY order lost in an earlier session cannot be resting now.

    Live, one of the three ids ever lost was a ghost the venue had no record
    of (``d38037d2...``, HTTP 417). With the absent-clear switch off -- as it
    is -- the register keeps such an id for the life of the process, and a
    contract-level hold keyed on it would have kept the contract out of reach
    for every session after. The hold is bounded by the session the order was
    sent in.
    """
    venue = losing_venue()
    clock = {"now": TRADING_TS}
    adapter = broker(venue, clock=lambda: clock["now"])
    with pytest.raises(BrokerError):
        adapter.submit(entry(1.01), "entry|lost|yesterday")
    lost = client_order_id("entry|lost|yesterday")

    tomorrow = TRADING_TS + dt.timedelta(days=1)      # Wednesday, 11:04 ET
    clock["now"] = tomorrow
    eng = engine_over(venue, [[replace(entry(1.02), submitted_at=tomorrow)]],
                      adapter=adapter, at=tomorrow)
    result = eng.tick(tomorrow)

    assert lost in adapter._unsettled, "the ghost is still registered"
    assert len(venue.placed) == 2, (
        f"yesterday's lost DAY order held today's entry: {result.errors}")
    assert not refusals(result), result.errors


def test_an_unreadable_register_of_lost_orders_holds_the_entry_not_the_cycle():
    """Unknown is not "nothing lost", and a cycle never raises.

    An entry is optional; a second order beside a live one is not recoverable.
    So a register that cannot be read holds the entry, says why, and the tick
    returns normally.
    """
    venue = losing_venue()
    adapter = broker(venue)

    def unreadable():
        raise RuntimeError("register corrupted")

    adapter.unsettled_legs = unreadable
    eng = engine_over(venue, [[entry(1.01)]], adapter=adapter)
    result = eng.tick(TRADING_TS)

    assert venue.placed == [], result.errors
    assert any("could not be read" in e for e in refusals(result)), result.errors
