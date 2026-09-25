"""Every replayed fill is charged a fee, because the venue it stands in for is.

CLAUDE.md §4: "The simulator is pessimistic by construction... charge fees
the paper venue does not." Design §5 rule 5: fees come from the schedule
"plus TAF and SEC fees on sells. Never zero." A replay that charges nothing
flatters the comparison this whole harness exists to run: OLD and NEW would
both look cheaper than either arm could actually have traded.
"""
from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import (
    MEASURED_VENUE_FEE_PER_CONTRACT,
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


def test_the_replay_charged_no_fees():
    quote = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        quantity=1, limit_price=2.00, decided_at=AT,
    )
    # Commission-free config, the harshest case for "never zero": even with
    # no commission and no explicit venue fee, a fee must still be charged.
    oracle = FillOracle(FillOracleConfig(commission_per_contract=0.0))

    decision = oracle.decide(order, {OCC: [quote]})

    assert decision.status is FillStatus.FILLED
    fees = decision.fills[0].fees
    assert fees > 0.0
    assert fees >= MEASURED_VENUE_FEE_PER_CONTRACT
