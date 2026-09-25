"""A replayed sell must never be cheaper than the venue's own measured fee.

CR-3b correction. The merged fill model priced a sell's all-in fee from
`occ_per_contract + orf_per_contract + taf_per_contract_sell +
MEASURED_VENUE_FEE_PER_CONTRACT (0.02)`, plus SEC on the notional -- about
$0.06/contract at typical TSLA weekly premiums. But
`docs/audit/INVESTIGATIONS-2026-09-24.md` V4 read the live paper venue's own
per-row `fees` array off the ledger and found SELL rows actually charged
$0.07/contract (23 rows) and $0.08 (1 row, refuter-found) -- every one above
the model's ~$0.063. A fill model that is cheaper than the venue it stands in
for is not pessimistic; it is the exact "kind simulator" CLAUDE.md §4 warns
against ("charge fees the paper venue does not... never zero"), and design
§5 rule 5 says fees are "never zero", not "never less than the venue's own
receipts". This test prices a sell at ordinary TSLA weekly premiums -- where
the un-floored regulatory-plus-inferred-venue-addon model comes out below
$0.08/contract -- and asserts the oracle charges at least what Webull's own
ledger rows show it actually took.
"""
from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import (
    MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT,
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


def test_the_replay_charged_less_than_the_venue_did_on_a_sell():
    # Ordinary TSLA weekly premium: bid 1.05 / ask 1.10. Regulatory + the
    # older, inferred $0.02 venue add-on price this contract's sell fee at
    # about $0.063 -- below every measured SELL row in V4.
    quote = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.05, ask=1.10, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.SELL, ratio=1)],
        quantity=1, limit_price=1.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig(commission_per_contract=0.0))

    decision = oracle.decide(order, {OCC: [quote]})

    assert decision.status is FillStatus.FILLED
    fees = decision.fills[0].fees
    assert fees >= MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT, (
        f"sell fee {fees!r} undercuts Webull's own measured minimum "
        f"({MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT!r}); the venue "
        "charged more than this replay just did"
    )


def test_the_replay_charged_less_than_the_venue_did_on_a_sell_at_two_contracts():
    """The floor is per contract, not per fill -- it must scale with size."""
    quote = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.05, ask=1.10, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.SELL, ratio=1)],
        quantity=2, limit_price=1.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig(commission_per_contract=0.0))

    decision = oracle.decide(order, {OCC: [quote]})

    assert decision.status is FillStatus.FILLED
    fees = decision.fills[0].fees
    assert fees >= 2 * MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT
