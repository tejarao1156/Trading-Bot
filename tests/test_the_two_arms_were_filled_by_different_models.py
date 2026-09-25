"""OLD and NEW share one fill model: same config, same hash, same fill.

Design §5: "One `FillOracle` in the orchestrator, one configuration, one
hash, used by both arms. The config hash is written into every fill record.
`test_the_two_arms_were_filled_by_different_models` asserts that it is
identical across arms."

The regression this guards against is two separately built `FillOracle`
instances -- one per arm, as a naive implementation might construct them --
silently drifting: an object-identity leak into the hash, a per-instance
clock, or a config field two call sites populate differently. Any of those
would let the two arms be compared on different fill assumptions while the
report still claims one shared model.
"""
from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import (
    FillOracle,
    FillOracleConfig,
    ReplayLeg,
    ReplayOrder,
    ReplayQuote,
    Side,
)

OCC = "TSLA260925C00400000"
AT = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=dt.UTC)


def _order() -> ReplayOrder:
    return ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        quantity=1, limit_price=2.00, decided_at=AT,
    )


def _market() -> dict:
    quote = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT + dt.timedelta(seconds=60), data_age_s=0.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50,
    )
    return {OCC: [quote]}


def test_the_two_arms_were_filled_by_different_models():
    config = FillOracleConfig(delay_assumption_s=900.0)
    old_arm_oracle = FillOracle(FillOracleConfig(delay_assumption_s=900.0))
    new_arm_oracle = FillOracle(FillOracleConfig(delay_assumption_s=900.0))

    # Two independently constructed oracles, same configuration: same hash.
    assert old_arm_oracle.config_hash == new_arm_oracle.config_hash == config.config_hash

    old_decision = old_arm_oracle.decide(_order(), _market())
    new_decision = new_arm_oracle.decide(_order(), _market())

    assert old_decision == new_decision
    assert old_decision.fills[0].oracle_hash == new_decision.fills[0].oracle_hash

    # The hash must not be a constant either: a genuinely different config
    # (the 960 s sensitivity setting, design §5) must not collide with it.
    different = FillOracle(FillOracleConfig(delay_assumption_s=960.0))
    assert different.config_hash != old_arm_oracle.config_hash
