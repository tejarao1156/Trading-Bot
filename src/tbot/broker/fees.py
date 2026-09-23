"""Regulatory fee model, keyed by trade date.

The paper venue charges nothing, so the bot deducts these itself. Without that,
simulated profit and loss flatters a real account and every metric built on it
is wrong.

Measured perspective: regulatory fees are $0.09 to $0.12 per single-leg round
trip against $20 to $45 of bid-ask. **The spread is the entire cost problem;
regulatory fees are a rounding error.** They are modelled anyway because they
are knowable, and because a model that omits a known cost invites omitting an
unknown one.

The venue's own charge is the second thing here that is not published anywhere,
and it was the third of the bill this module did not know about: measured
against the operator's statement, 24 Webull fills were charged $1.45 while this
module priced them at $0.9699. See :data:`MEASURED_VENUE_FEE_PER_CONTRACT` for
the measurement and for the three things one account-level total cannot settle.
It is inferred rather than read, and :class:`FeeBasis` travels with every
schedule so an inferred fee can never be quoted as a read one.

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
import math
from dataclasses import dataclass, replace
from enum import StrEnum

from tbot.config import load_config

__all__ = [
    "MEASURED_VENUE_FEE_PER_CONTRACT",
    "SCHEDULES",
    "FeeBasis",
    "FeeSchedule",
    "commission_per_contract",
    "round_trip_fees",
    "schedule_for",
    "set_commission_per_contract",
]


class FeeBasis(StrEnum):
    """Where the number a schedule charges came from.

    Carried so an **inferred** fee can never be read back as a measured one.
    The rates in ``SCHEDULES`` are published by a regulator or an exchange and
    are the same for everybody; the venue's own per-contract charge is not
    published, so it is inferred from an account-level total and has to say so.

    Two values, because two producers exist. A third -- the venue's own figure,
    read per fill off the response that reported the fill -- now has a source:
    the filled ``list_order_history`` row carries ``fees`` (see
    :data:`MEASURED_VENUE_FEE_PER_CONTRACT`). It is still deliberately **not**
    defined here, because nothing can yet carry it: a ``Fill`` has one ``fees``
    number and no basis, so the adapter logs the venue's figure beside the
    booked one rather than stamping a basis no reader would see. An enum member
    with no consumer is a claim that something happens which does not.
    """

    SCHEDULE_ONLY = "schedule_only"
    """Regulator- and exchange-published rates only. The caller stated that this
    venue adds nothing, and that statement is what the value records -- it is a
    positive claim, never a default."""

    VENUE_MEASURED = "venue_measured"
    """The published rates plus a venue charge inferred from what an account was
    actually debited. See :data:`MEASURED_VENUE_FEE_PER_CONTRACT`."""


MEASURED_VENUE_FEE_PER_CONTRACT = 0.0200
"""What the venue took per contract *on top of* every rate in ``SCHEDULES``.

**Inferred, not read -- and this paragraph used to say nothing could be read.**
It said no response this system receives carries a per-fill fee, so there was
nothing being discarded. That was written on 2026-09-19, before any filled row
had been captured. The venue's own ``list_order_history`` row for a filled buy,
captured read-only on 2026-09-21
(``tests/test_the_venue_nests_the_order_one_level_below_the_row.py``,
``LIVE_FILLED_BUY``), carries ``orders[0].fees`` = ``REGULATORY_FEE 0.02`` +
``CLEARING_FEE 0.03``: **$0.05** on one contract, which this schedule charged
**$0.0575**. The earlier checks still stand as far as they went -- the SDK
contains no fee field of its own because it passes the venue's dict through, and
``list_order_executions`` is HTTP 404 on US accounts.

**The contradiction is recorded, not settled.** One filled row is one
observation. Its $0.05 looks like pass-through regulatory and clearing charges,
which the rows below already model (ORF 0.0125 + OCC 0.025), so this inferred
$0.02 may double-count part of what the statement showed; or the statement's
extra may be something the row does not itemise. The adapter now reads the
venue's figure off every filled row and logs it beside the booked one
(``webull._venue_reported_fees``), which is the per-fill evidence that can
decide it. Until then this constant stays: it prices higher than the venue's own
figure, so it loosens no budget, and "unknown is not zero" cuts this way too.

**The measurement, 2026-09-15 to 2026-09-18.** Twenty-four Webull fills, one
contract each, twelve buys and twelve sells. Their prices in this bot's own
ledger sum to $1,306.00 bought and $1,476.00 sold -- $170.00 gross, which is
exactly the gross on the operator's account statement. The statement nets
$168.55. The venue therefore took **$1.45**; the schedule above charged
**$0.9699**. Understated by $0.4801, a third of the true cost, and $0.4801 over
24 contracts is $0.020005 each.

**Three caveats, none of which the number can settle.**

* It is inferred from **one account-level total**, not read per fill. Every fill
  is charged the average; no fill was measured.
* One contract per fill throughout, so *per contract* and *per fill* fit the
  data identically. Per contract is charged, which is the pessimistic reading
  and the shape every other rate here already has.
* The book was balanced -- twelve buys, twelve sells -- so $0.02 on both sides
  and $0.04 on sells alone give the same total. Both sides is charged, which
  again costs more on an unbalanced book and is therefore the conservative one.

**Undated, unlike every row in ``SCHEDULES``.** Those rows are dated because a
regulator announced when its rate changed. Nobody announced this one: it was
measured across four sessions in September 2026 and nothing is known about when
it started or whether it moves. Giving it an ``effective_from`` would be a claim
about history that was never measured.
"""


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    effective_from: dt.date
    occ_per_contract: float          # both sides
    orf_per_contract: float          # both sides
    taf_per_contract_sell: float     # sells only
    sec_per_million_sell: float      # sells only, on premium notional
    commission_per_contract: float = 0.0
    venue_fee_per_contract: float = 0.0
    """Charged on both sides. See :data:`MEASURED_VENUE_FEE_PER_CONTRACT`."""
    basis: FeeBasis = FeeBasis.SCHEDULE_ONLY
    """Whether ``venue_fee_per_contract`` was stated as nothing or inferred.

    The rows in ``SCHEDULES`` are declared with the default because a row holds
    published rates and nothing else; :func:`schedule_for` is the only thing
    that stamps a venue charge on, and it stamps the basis in the same breath.
    """

    def buy_fees(self, contracts: int) -> float:
        return contracts * (self.occ_per_contract + self.orf_per_contract
                            + self.commission_per_contract
                            + self.venue_fee_per_contract)

    def sell_fees(self, contracts: int, premium_notional: float) -> float:
        per_contract = (self.occ_per_contract + self.orf_per_contract
                        + self.taf_per_contract_sell + self.commission_per_contract
                        + self.venue_fee_per_contract)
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


def _cost(name: str, dollars: float) -> float:
    """``dollars`` as a per-contract cost, or ``ValueError``.

    Negative is refused, and so is anything that is not a finite number. The
    second half is the one the first missed: ``nan < 0.0`` is False, so a NaN
    commission or venue fee sailed through the negative check, every fill it
    priced carried ``nan`` fees, and cash went NaN -- under a schedule that
    still said ``venue_measured``. A NaN cash figure is worse than a refusal:
    every comparison a risk gate makes against it is False.
    """
    value = float(dollars)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(
            f"{name} must be a finite, non-negative number, got {dollars}")
    return value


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

    A negative or non-finite value is refused. A rebate is a genuine
    arrangement at some venues, but a cost model that accepts a negative cost
    is one bad config value away from paying itself to trade, and this
    module's whole job is to stop simulated profit flattering a real account.
    NaN is refused with it because ``nan < 0.0`` is False: it passed the
    negative check alone and priced every later fill at ``nan``.
    """
    global _commission_per_contract
    _commission_per_contract = _cost("commission_per_contract", dollars)


def commission_per_contract() -> float:
    """The commission currently stamped onto every schedule.

    Defaults to the config value, which is 0.0, because the target paper account
    is commission-free. Set it and simulated P&L moves by $1.30 a round trip on
    a single leg, which is a third of the $4.00 of bid-ask on a 1.38/1.42 quote.

    The value is this host's: ``load_config()`` reads defaults and ``TBOT_*``
    variables and never the settings table, so a row there cannot reach this
    and is refused on the way in (``config_table.HOST_ONLY``) rather than being
    logged as though it had.
    """
    if _commission_per_contract is None:
        set_commission_per_contract(float(load_config()["commission_per_contract"]))
    return float(_commission_per_contract)


def schedule_for(trade_date: dt.date, *, commission: float | None = None,
                 venue_fee: float | None = None) -> FeeSchedule:
    """The schedule in force on ``trade_date``, with what a venue adds on top.

    The rows above hold only rates an exchange or a regulator published on a
    date, so the commission is stamped on here rather than stored in them. Pass
    ``commission`` to price one venue under its own agreement without disturbing
    the default every other caller sees.

    ``venue_fee`` is the same idea for the charge a venue takes beyond the
    published rates, and its **default is not zero**. ``None`` means the caller
    said nothing about this venue, and silence is not evidence that a venue is
    free: the one account ever measured paid $0.0200 a contract more than these
    rows, a third of everything it was charged (see
    :data:`MEASURED_VENUE_FEE_PER_CONTRACT`), so silence gets that figure and
    :attr:`FeeBasis.VENUE_MEASURED` with it. A venue genuinely known to charge
    nothing passes ``0.0`` and gets :attr:`FeeBasis.SCHEDULE_ONLY`, which is a
    statement somebody made rather than an omission -- and that distinction is
    the whole reason the basis is carried at all.

    A negative or non-finite commission or venue fee is refused, explicit or
    configured: a cost model that accepts a negative cost is one bad value away
    from paying itself to trade, and one that accepts NaN turns cash into NaN.
    """
    applicable = [s for s in SCHEDULES if s.effective_from <= trade_date]
    if not applicable:
        raise ValueError(f"no fee schedule effective on {trade_date}")
    sched = max(applicable, key=lambda s: s.effective_from)
    charge = (commission_per_contract() if commission is None
              else _cost("commission", commission))
    if venue_fee is None:
        venue, basis = MEASURED_VENUE_FEE_PER_CONTRACT, FeeBasis.VENUE_MEASURED
    else:
        venue = _cost("venue_fee", venue_fee)
        basis = FeeBasis.SCHEDULE_ONLY if venue == 0.0 else FeeBasis.VENUE_MEASURED
    return replace(sched, commission_per_contract=charge,
                   venue_fee_per_contract=venue, basis=basis)


def round_trip_fees(
    contracts: int, legs: int, premium_per_contract: float, trade_date: dt.date,
    *, commission: float | None = None, venue_fee: float | None = None,
) -> float:
    """Total cost of opening and closing a position, commission included."""
    sched = schedule_for(trade_date, commission=commission, venue_fee=venue_fee)
    notional = premium_per_contract * 100.0 * contracts * legs
    return sched.buy_fees(contracts * legs) + sched.sell_fees(contracts * legs, notional)
