"""Regulatory fee model, keyed by trade date.

The paper venue charges nothing, so the bot deducts these itself. Without that,
simulated profit and loss flatters a real account and every metric built on it
is wrong.

Measured perspective: fees are $0.09 to $0.12 per single-leg round trip against
$20 to $45 of bid-ask. **The spread is the entire cost problem; fees are a
rounding error.** They are modelled anyway because they are knowable, and
because a model that omits a known cost invites omitting an unknown one.

Every rate carries an effective date (EC, fee-rate boundaries). The SEC rate
changed in April 2026 and the FINRA rate steps up each January, so a constant
would silently go stale.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

__all__ = ["SCHEDULES", "FeeSchedule", "round_trip_fees", "schedule_for"]


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    effective_from: dt.date
    occ_per_contract: float          # both sides
    orf_per_contract: float          # both sides
    taf_per_contract_sell: float     # sells only
    sec_per_million_sell: float      # sells only, on premium notional
    commission_per_contract: float = 0.0

    def buy_fees(self, contracts: int) -> float:
        return contracts * (self.occ_per_contract + self.orf_per_contract
                            + self.commission_per_contract)

    def sell_fees(self, contracts: int, premium_notional: float) -> float:
        per_contract = (self.occ_per_contract + self.orf_per_contract
                        + self.taf_per_contract_sell + self.commission_per_contract)
        sec = self.sec_per_million_sell * premium_notional / 1_000_000.0
        return contracts * per_contract + sec


# Ordered oldest first. Add a row rather than editing one, so historical
# backtests keep pricing at the rates that were actually in force.
SCHEDULES: list[FeeSchedule] = [
    FeeSchedule(
        effective_from=dt.date(2025, 1, 1),
        occ_per_contract=0.025,
        orf_per_contract=0.0125,
        taf_per_contract_sell=0.00329,
        sec_per_million_sell=0.0,          # Section 31 was zero until Apr 2026
    ),
    FeeSchedule(
        effective_from=dt.date(2026, 4, 4),
        occ_per_contract=0.025,
        orf_per_contract=0.0125,
        taf_per_contract_sell=0.00329,
        sec_per_million_sell=20.60,
    ),
    FeeSchedule(
        effective_from=dt.date(2027, 1, 1),
        occ_per_contract=0.025,
        orf_per_contract=0.0125,
        taf_per_contract_sell=0.00390,     # FINRA steps up each January
        sec_per_million_sell=20.60,
    ),
]


def schedule_for(trade_date: dt.date) -> FeeSchedule:
    """The schedule in force on ``trade_date``."""
    applicable = [s for s in SCHEDULES if s.effective_from <= trade_date]
    if not applicable:
        raise ValueError(f"no fee schedule effective on {trade_date}")
    return max(applicable, key=lambda s: s.effective_from)


def round_trip_fees(
    contracts: int, legs: int, premium_per_contract: float, trade_date: dt.date
) -> float:
    """Total regulatory cost of opening and closing a position."""
    sched = schedule_for(trade_date)
    notional = premium_per_contract * 100.0 * contracts * legs
    return sched.buy_fees(contracts * legs) + sched.sell_fees(contracts * legs, notional)
