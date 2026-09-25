"""A fill must never price off the same key that decided the order.

CLAUDE.md §5: "Signals fire on a bar's close and fill on the next. Same-bar
fills are the most common way a backtest invents an edge." Design §5 rule 1
restates it for this harness: the fill uses "the first recorded key whose
effective time is strictly later than `at`" -- strictly, not "on or after".

A key whose `effective_at` lands exactly on the decision instant is the sharp
edge of that rule: it was not visible in the future the fill is supposed to
model, and a `>=` where the rule needs `>` would let it fill for free, one
instant before the market that was actually reachable.
"""
from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import (
    FillOracle,
    FillOracleConfig,
    FillStatus,
    ReplayLeg,
    ReplayOrder,
    ReplayQuote,
    Side,
)

OCC = "TSLA260925C00400000"
AT = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=dt.UTC)


def test_a_replayed_order_filled_on_the_bar_that_decided_it():
    # Effective exactly at the decision instant: cheap, and must be refused.
    same_bar = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed", ingest_ts=AT, data_age_s=0.0,
        bid=0.98, ask=1.00, bid_size=50, ask_size=50,
    )
    # Effective one cycle later: the market the fill is actually allowed to see.
    next_bar = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        quantity=1, limit_price=2.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig())

    decision = oracle.decide(order, {OCC: [same_bar, next_bar]})

    assert decision.status is FillStatus.FILLED
    assert len(decision.fills) == 1
    fill = decision.fills[0]
    # The cheap, same-instant quote must never be the one that priced this.
    assert fill.price == 1.42
    assert fill.filled_at == AT + dt.timedelta(seconds=60)
