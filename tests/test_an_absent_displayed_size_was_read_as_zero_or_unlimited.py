"""An unpublished displayed size is neither zero nor unlimited.

CLAUDE.md §2: "Unknown is not zero. Yahoo publishes no bid/ask sizes. Reading
that as zero made every order unfillable." Design §5 rule 3: "A `None` size
is unknown, not zero, and not unlimited. It is capped at 1 contract, which is
the stated conservative assumption and the one `SimulatedBroker` makes
(F18)." F18 also notes it "binds on 9/18 (Nasdaq rows have no sizes)".

Two wrong answers are both live risks in the same line of code: reading
`None` as `0.0` cancels every such order outright (unfillable, the Yahoo
defect); reading it as unlimited fills the whole order against a market that
never said it could absorb it. Only "capped at `size_cap`" is correct.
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


def test_an_absent_displayed_size_was_read_as_zero_or_unlimited():
    quote = ReplayQuote(
        occ_symbol=OCC, source="nasdaq_chain",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=0.90, ask=1.00, bid_size=None, ask_size=None,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        quantity=5, limit_price=2.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig())  # size_cap defaults to 1 contract

    decision = oracle.decide(order, {OCC: [quote]})

    # Not cancelled (that would be "None read as zero").
    assert decision.status is FillStatus.PARTIALLY_FILLED
    filled_units = decision.fills[0].quantity
    # Not the full order size (that would be "None read as unlimited").
    assert filled_units == 1
    assert filled_units != 0
    assert filled_units != order.quantity
