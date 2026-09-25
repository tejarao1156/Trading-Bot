"""A limit the market never reached is cancelled, never rested and never filled.

Design §5 rule 4: "A limit the market does not reach at that key is
CANCELLED, not rested, because nothing in either engine re-checks a resting
order." `broker/simulator.py::_limit_is_reached` records the sibling defect
this guards against on the live path: comparing the signed net straight
against the limit made "the reject branch... unreachable for any single-leg
sell", so simulated fill probability was 100% whatever limit was asked for.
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


def test_a_limit_the_market_never_reached_was_filled():
    quote = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        # The ask (1.42) never reaches this buy limit.
        quantity=1, limit_price=1.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig())

    decision = oracle.decide(order, {OCC: [quote]})

    assert decision.status is FillStatus.CANCELLED
    assert decision.reason == "limit_not_reached"
    assert decision.fills == []
