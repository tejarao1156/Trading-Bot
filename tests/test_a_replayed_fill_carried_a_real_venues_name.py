"""A replayed fill must carry the replay venue's name, never a real one's.

Design §3.7: "the seeded lots are relabelled `replay` in both arms' starting
ledgers... so the venue interlock is consistent and no replayed fill ever
carries a real venue's name."

`tbot.broker.base.Fill.venue` and `.PlacedOrder.venue` both *default* to
`"simulator"` -- kept for backward compatibility with rows written before the
field existed (see that dataclass's own docstring). A `ReplayBroker` that
built a `Fill` or a `PlacedOrder` without stamping `venue` explicitly would
silently inherit that default and claim the paper simulator executed a
replayed order -- indistinguishable, downstream, from a real simulator fill.
"""
from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import FillDecision, FillStatus, ReplayFill
from research.controlled_replay.replay_broker import (
    REPLAY_VENUE,
    ArmBrokerKit,
    build_replay_broker,
)
from tbot.broker.base import Broker, BrokerError, Fill, OrderStatus, PlacedOrder, VenueHealth
from tbot.data.chain import OptionQuote
from tbot.risk.order import Leg, OrderIntent
from tbot.risk.order import Side as ArmSide

AT = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=dt.UTC)
OCC = "TSLA260925C00400000"


def _quote() -> OptionQuote:
    return OptionQuote(
        occ_symbol=OCC, root="TSLA", expiry=dt.date(2026, 9, 25), right="C", strike=400.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50, last=1.40, volume=100,
        open_interest=200, iv=0.4, delta=0.3, gamma=0.01, theta=-0.1, vega=0.2,
    )


def _fill_router(order):
    return FillDecision(
        order_id=order.order_id,
        status=FillStatus.FILLED,
        fills=[ReplayFill(
            occ_symbol=order.legs[0].occ_symbol, quantity=1, price=1.42, fees=0.05,
            filled_at=AT + dt.timedelta(seconds=60), spread_at_fill=0.04,
            tier="modelled_mark", fill_source="cboe_delayed", decision_source=None,
            delay_assumption_s=900.0, oracle_hash="deadbeefcafef00d",
        )],
    )


def _kit() -> ArmBrokerKit:
    return ArmBrokerKit(
        broker=Broker, fill=Fill, placed_order=PlacedOrder,
        order_status=OrderStatus, broker_error=BrokerError, venue_health=VenueHealth,
    )


def test_a_replayed_fill_carried_a_real_venues_name():
    broker = build_replay_broker(_kit(), fill_router=_fill_router, starting_cash=1000.0)
    assert isinstance(broker, Broker)

    intent = OrderIntent(
        legs=[Leg(quote=_quote(), side=ArmSide.BUY)],
        quantity=1, limit_price=2.00, submitted_at=AT,
    )
    order = broker.submit(intent, "idem-1")

    assert order.venue == REPLAY_VENUE
    assert order.venue != "simulator"
    assert len(order.fills) == 1
    assert order.fills[0].venue == REPLAY_VENUE
    assert order.fills[0].venue != "simulator"
