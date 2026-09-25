"""A buy must cross the full spread to the ask, never fill at the mid.

CLAUDE.md §4: "The simulator is pessimistic by construction... Cross the
spread, cap at displayed size... A kind simulator produces a strategy that
dies on contact with a venue." Design §5 rule 2 restates it for this oracle:
"Cross the spread... Never at the mid, and never better than the touch."

A buy that fills at the mid instead of the ask invents half the spread's
worth of price improvement on every trade -- exactly the defect
`broker/simulator.py`'s own docstring records having shipped once already,
at 0.5x crossing instead of 1.0x.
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


def test_a_buy_filled_inside_the_spread():
    quote = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.30, ask=1.42, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        quantity=1, limit_price=2.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig())

    decision = oracle.decide(order, {OCC: [quote]})

    assert decision.status is FillStatus.FILLED
    mid = (1.30 + 1.42) / 2.0
    price = decision.fills[0].price
    assert price == 1.42
    assert price != mid
