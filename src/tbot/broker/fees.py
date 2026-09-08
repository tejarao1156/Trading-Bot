"""Regulatory fee model, keyed by trade date.

The paper venue charges nothing, so the bot deducts these itself. Without that,
simulated profit and loss flatters a real account and every metric built on it
is wrong.

Measured perspective: regulatory fees are $0.09 to $0.12 per single-leg round
trip against $20 to $45 of bid-ask. **The spread is the entire cost problem;
regulatory fees are a rounding error.** They are modelled anyway because they
are knowable, and because a model that omits a known cost invites omitting an
unknown one.

Broker commission is the exception to "rounding error" and lives here too. It is
not a published rate, so it is a configured default rather than a row in
``SCHEDULES``: a $0.65-per-contract account pays $1.30 on a single-leg round
trip, an order of magnitude more than every regulatory fee combined, and the
same historical schedule has to price a backtest for both that account and a
commission-free one.

Every rate carries an effective date (EC, fee-rate boundaries). The SEC rate
changed in April 2026 and the FINRA rate steps up each January, so a constant
would silently go stale.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

from tbot.config import load_config

__all__ = [
    "SCHEDULES",
    "FeeSchedule",
    "commission_per_contract",
    "round_trip_fees",
    "schedule_for",
    "set_commission_per_contract",
]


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


# Not yet read. ``None`` means "ask config the first time a fee is priced",
# which is how the ``commission_per_contract`` key finally gets read at all: it
# was defined in DEFAULTS, wired into buy_fees and sell_fees, and consulted by
# nothing, so every schedule above priced at 0.0 commission and every simulated
# round trip carried $0.10 of regulatory fees against the $1.30 a $0.65 account
# actually pays. Results were optimistic by roughly $1.20 a trade.
_commission_per_contract: float | None = None


def set_commission_per_contract(dollars: float) -> None:
    """Charge ``dollars`` per contract on every fill priced from here on.

    Supplied from the ``commission_per_contract`` config key, and settable
    directly by a caller that loaded config from an explicit environment rather
    than the process one.

    A negative value is refused. A rebate is a genuine arrangement at some
    venues, but a cost model that accepts a negative cost is one bad config
    value away from paying itself to trade, and this module's whole job is to
    stop simulated profit flattering a real account.
    """
    global _commission_per_contract
    if dollars < 0.0:
        raise ValueError(f"commission_per_contract must not be negative, got {dollars}")
    _commission_per_contract = float(dollars)


def commission_per_contract() -> float:
    """The commission currently stamped onto every schedule.

    Defaults to the config value, which is 0.0, because the target paper account
    is commission-free. Set it and simulated P&L moves by $1.30 a round trip on
    a single leg, which is a third of the $4.00 of bid-ask on a 1.38/1.42 quote.
    """
    if _commission_per_contract is None:
        set_commission_per_contract(float(load_config()["commission_per_contract"]))
    return float(_commission_per_contract)


def schedule_for(trade_date: dt.date, *, commission: float | None = None) -> FeeSchedule:
    """The schedule in force on ``trade_date``, carrying the current commission.

    The rows above hold only rates an exchange or a regulator published on a
    date, so the commission is stamped on here rather than stored in them. Pass
    ``commission`` to price one venue under its own agreement without disturbing
    the default every other caller sees.
    """
    applicable = [s for s in SCHEDULES if s.effective_from <= trade_date]
    if not applicable:
        raise ValueError(f"no fee schedule effective on {trade_date}")
    sched = max(applicable, key=lambda s: s.effective_from)
    charge = commission_per_contract() if commission is None else commission
    return sched if charge == 0.0 else replace(sched, commission_per_contract=charge)


def round_trip_fees(
    contracts: int, legs: int, premium_per_contract: float, trade_date: dt.date,
    *, commission: float | None = None,
) -> float:
    """Total cost of opening and closing a position, commission included."""
    sched = schedule_for(trade_date, commission=commission)
    notional = premium_per_contract * 100.0 * contracts * legs
    return sched.buy_fees(contracts * legs) + sched.sell_fees(contracts * legs, notional)
