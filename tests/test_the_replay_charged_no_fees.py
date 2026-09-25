"""Every replayed fill is charged a fee, because the venue it stands in for is.

CLAUDE.md §4: "The simulator is pessimistic by construction... charge fees
the paper venue does not." Design §5 rule 5: fees come from the schedule
"plus TAF and SEC fees on sells. Never zero." A replay that charges nothing
flatters the comparison this whole harness exists to run: OLD and NEW would
both look cheaper than either arm could actually have traded.

`docs/audit/fix-CR-3-verify.md` §2 found this test partially decorative: the
regulatory-only floor (`occ_per_contract + orf_per_contract = $0.0375`)
already clears both `0.0` and the old `fees > 0.0` / `fees >=
MEASURED_VENUE_FEE_PER_CONTRACT` assertions on its own, so a mutation that
silently zeroed the venue add-on (`venue = 0.0 if venue_fee is None else
venue_fee`) passed anyway -- the test never actually exercised the "never
zero" default it claims to guard. The fix, per the verifier's own
recommendation: pin the assertion to the regulatory floor *plus* the venue
add-on together, so zeroing either component fails it.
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

_REGULATORY_BUY_FLOOR_PER_CONTRACT = 0.025 + 0.0125  # occ + orf, 2026-09-21 schedule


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
    # Pinned to regulatory-floor-plus-venue-addon together (not either alone):
    # the regulatory floor alone ($0.0375) already clears the old, weaker
    # `fees >= MEASURED_VENUE_FEE_PER_CONTRACT` ($0.02) assertion even when
    # the venue add-on is silently zeroed, which is exactly the mutation
    # that slipped through it (fix-CR-3-verify.md §2).
    assert fees >= _REGULATORY_BUY_FLOOR_PER_CONTRACT + MEASURED_VENUE_FEE_PER_CONTRACT
