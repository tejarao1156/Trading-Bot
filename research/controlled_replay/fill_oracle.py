"""The one pessimistic fill model shared by both replay arms.

DESIGN-controlled-replay.md §5. Runs inside the orchestrator, never inside an
arm (H8): only the orchestrator holds data stamped after an arm's own clock,
and this is the one place that reads it. **Pure** -- no I/O, no wall clock, no
process-wide state -- so a single `FillOracle` built once and handed the same
`FillOracleConfig` produces byte-identical fills for OLD and NEW on the same
inputs, whatever else about the two arms differs
(`test_the_two_arms_were_filled_by_different_models`).

This module must never import `tbot`, not even lazily inside a function. The
package this file lives in must not be pinned to either arm's `tbot` tree
(design §8 "Layout"), and the harness venv that runs the orchestrator has no
`tbot` installed at all (H7) -- only each arm's own export does, on that arm's
own `sys.path`. So the two things this file would otherwise reach into
`tbot.broker.fees` and `tbot.compute.timeto` for are re-derived here instead,
each pointing back at its source of truth in a docstring rather than an
import, so drift is something a reviewer can see rather than something that
silently forks two copies of a regulatory rate table.

Everything this module needs about "the book" is handed in by the caller as
plain, already-point-in-time-filtered data (`ReplayQuote` rows); nothing here
decides what was *visible* at decision time (§3.2, group G1's job) -- only
what the market did *after* it, which is this rule's entire subject.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from zoneinfo import ZoneInfo

__all__ = [
    "FillDecision",
    "FillOracle",
    "FillOracleConfig",
    "FillStatus",
    "ReplayFill",
    "ReplayLeg",
    "ReplayOrder",
    "ReplayQuote",
    "Side",
    "effective_at",
]

_EASTERN = ZoneInfo("America/New_York")


def _market_date(ts: dt.datetime) -> dt.date:
    """The Eastern calendar date for a fee lookup.

    Re-derives the one line of `tbot.compute.timeto.market_date` this module
    needs (never the UTC date -- CLAUDE.md §1) rather than importing it, for
    the reason the module docstring gives. A naive timestamp raises: every
    timestamp in this repository is timezone-aware, and a silent UTC default
    is exactly the bug that rule exists to catch.
    """
    if ts.tzinfo is None:
        raise ValueError(
            "fill_oracle: timestamp is naive; every timestamp here must be "
            "timezone-aware (CLAUDE.md §1)")
    return ts.astimezone(_EASTERN).date()


# --------------------------------------------------------------- fee model
#
# Mirrors `tbot.broker.fees` exactly (rates, dates, and the venue-measured
# add-on), reimplemented rather than imported for the reason given in the
# module docstring. `tests/test_the_replay_charged_no_fees.py` and any other
# test in this package that prices a fee is free to import the real
# `tbot.broker.fees` and compare -- tests run under this repository's own
# venv, which does have `tbot` importable, and are not part of the package
# this purity rule is about.

MEASURED_VENUE_FEE_PER_CONTRACT = 0.0200
"""Copied from `tbot.broker.fees.MEASURED_VENUE_FEE_PER_CONTRACT`. See that
module for the measurement (24 live Webull fills, understated by a third
before this figure existed). Never zero by default: CLAUDE.md §4 -- "the
simulator is pessimistic by construction... charge fees the paper venue does
not" -- applies to this oracle exactly as it does to `SimulatedBroker`.
"""

MEASURED_VENUE_BUY_FEE_FLOOR_PER_CONTRACT = 0.05
MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT = 0.08
"""CR-3b correction. `MEASURED_VENUE_FEE_PER_CONTRACT` above is an
account-level *inference* (`tbot.broker.fees`'s own docstring: "inferred,
not read... across four sessions"), blended across buys and sells alike. It
priced a sell's all-in fee (regulatory schedule + that inferred $0.02 +
SEC) at roughly $0.06/contract at ordinary TSLA weekly premiums --
pessimistic against zero, but not against the venue.

`docs/audit/INVESTIGATIONS-2026-09-24.md` V4 later read the live paper
venue's own itemised per-row `fees` array off the ledger directly (not
inferred): 24 BUY rows at $0.05/contract, 23 SELL rows at $0.07 and one at
$0.08 (refuter-found), every one above what the modelled buy or sell fee
would have priced it at. A fill model whose sells were cheaper than what the
venue it stands in for actually charged is not pessimistic by construction
-- it is CLAUDE.md §4's "kind simulator [that] produces a strategy that
dies on contact with a venue" -- and design §5 rule 5 ("never zero") did not
by itself rule that out.

These are **floors on the total, all-in per-contract fee** (`buy_fees` /
`sell_fees` below), applied after every other component -- regulatory
schedule, commission, the inferred venue add-on, and SEC on sells -- so a
component that already prices above the measured floor is never reduced,
and a config that would otherwise underprice a fill is raised to at least
what Webull's own ledger rows show it took. Sourced directly from V4's
itemised rows, not from the older account-level inference, and floored at
the *measured maximum* ($0.08 for a sell) rather than the median, matching
CLAUDE.md §2's cadence-threshold rule ("90th percentile, not the median")
applied here to a fee instead of a cadence."""

_RECORDED_DELAY_ASSUMPTION_S = 900.0
"""The `assumed_delay_s` already folded into every recorded row's own
`data_age_s` (design F5: "assumed_delay_s is 900"). See `effective_at`."""


@dataclass(frozen=True, slots=True)
class _FeeSchedule:
    occ_per_contract: float
    orf_per_contract: float
    taf_per_contract_sell: float
    sec_per_million_sell: float
    commission_per_contract: float = 0.0
    venue_fee_per_contract: float = 0.0

    def buy_fees(self, contracts: int) -> float:
        natural = contracts * (self.occ_per_contract + self.orf_per_contract
                               + self.commission_per_contract
                               + self.venue_fee_per_contract)
        floor = contracts * MEASURED_VENUE_BUY_FEE_FLOOR_PER_CONTRACT
        return max(natural, floor)

    def sell_fees(self, contracts: int, premium_notional: float) -> float:
        per_contract = (self.occ_per_contract + self.orf_per_contract
                        + self.taf_per_contract_sell + self.commission_per_contract
                        + self.venue_fee_per_contract)
        sec = self.sec_per_million_sell * premium_notional / 1_000_000.0
        natural = contracts * per_contract + sec
        floor = contracts * MEASURED_VENUE_SELL_FEE_FLOOR_PER_CONTRACT
        return max(natural, floor)


# Ordered oldest first, exactly as `tbot.broker.fees.SCHEDULES`.
_SCHEDULES: list[tuple[dt.date, _FeeSchedule]] = [
    (dt.date(2025, 1, 1), _FeeSchedule(
        occ_per_contract=0.025, orf_per_contract=0.0125,
        taf_per_contract_sell=0.00329, sec_per_million_sell=0.0)),
    (dt.date(2026, 4, 4), _FeeSchedule(
        occ_per_contract=0.025, orf_per_contract=0.0125,
        taf_per_contract_sell=0.00329, sec_per_million_sell=20.60)),
    (dt.date(2027, 1, 1), _FeeSchedule(
        occ_per_contract=0.025, orf_per_contract=0.0125,
        taf_per_contract_sell=0.00390, sec_per_million_sell=20.60)),
]


def _schedule_for(trade_date: dt.date, *, commission: float,
                  venue_fee: float | None) -> _FeeSchedule:
    applicable = [(effective, sched) for effective, sched in _SCHEDULES
                  if effective <= trade_date]
    if not applicable:
        raise ValueError(f"fill_oracle: no fee schedule effective on {trade_date}")
    _, sched = max(applicable, key=lambda pair: pair[0])
    venue = MEASURED_VENUE_FEE_PER_CONTRACT if venue_fee is None else venue_fee
    return replace(sched, commission_per_contract=commission,
                   venue_fee_per_contract=venue)


def _positive_finite(name: str, value: float) -> float:
    v = float(value)
    if not math.isfinite(v) or v < 0.0:
        raise ValueError(f"fill_oracle: {name} must be a finite, non-negative "
                         f"number, got {value!r}")
    return v


# ------------------------------------------------------------------ inputs

class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True, slots=True)
class ReplayQuote:
    """One recorded book row for one contract, as the fill oracle sees it.

    A thin, self-contained mirror of the fields
    `tbot.research.option_book_replay.OptionBookRow` needs for `effective_at`
    (F19) and of what `SimulatedBroker` needs to price a fill -- not a copy of
    either class, because this module may not import `tbot`. The caller
    (the orchestrator, which alone holds the recorded book past `at` -- H8)
    is responsible for point-in-time visibility rules (§3.2); this dataclass
    only carries what one row said.
    """

    occ_symbol: str
    source: str
    ingest_ts: dt.datetime
    """When the orchestrator's recording received this row. Timezone-aware."""
    data_age_s: float | None
    """How old the source said this row was, at `ingest_ts`, under the
    *recorded* `assumed_delay_s` (900, F5). `None` where the row does not say,
    and a row with no age can never be used to fill (`effective_at` is
    `None`) -- unknown is not zero, and zero here would be optimistic."""
    bid: float | None = None
    ask: float | None = None
    bid_size: float | None = None
    """`None` means the source does not publish sizes -- never 0 and never
    unlimited. See `FillOracleConfig.size_cap`."""
    ask_size: float | None = None

    def __post_init__(self) -> None:
        if self.ingest_ts.tzinfo is None:
            raise ValueError(
                "ReplayQuote.ingest_ts is naive; a replay clock with no zone "
                "cannot be shown to be before or after a decision")


def effective_at(quote: ReplayQuote, config: FillOracleConfig) -> dt.datetime | None:
    """The instant `quote` was true, under `config.delay_assumption_s`.

    `ingest_ts - data_age_s` **is** the answer when `config.delay_assumption_s`
    equals the 900 s already baked into every recorded row's `data_age_s`
    (F19, F5) -- this is that formula. A different `delay_assumption_s`
    (design §5 "Sensitivity": 900 and 960 are both reported) re-expresses the
    same row under a different assumption without needing the row's raw
    ingest lag: adding the difference between the two assumed delays to the
    row's own recorded age reproduces exactly what that different assumption
    would have produced at capture time, because `data_age_s` is
    `(ingest_ts - snapshot_ts) + assumed_delay_s` and only the second term
    changes.

    `None` when the row carries no age at all. Never a fallback to the
    capture instant: that would assume the row was live, which is the
    optimistic reading this record exists to make impossible.
    """
    if quote.data_age_s is None:
        return None
    age = quote.data_age_s + (config.delay_assumption_s - _RECORDED_DELAY_ASSUMPTION_S)
    return quote.ingest_ts - dt.timedelta(seconds=age)


@dataclass(frozen=True, slots=True)
class ReplayLeg:
    occ_symbol: str
    side: Side
    ratio: int = 1

    def __post_init__(self) -> None:
        if self.ratio < 1:
            raise ValueError(f"ReplayLeg.ratio must be >= 1, got {self.ratio}")


@dataclass(frozen=True, slots=True)
class ReplayOrder:
    """One decision, already made, handed to the oracle to be filled or not.

    Building this order is not this module's job -- the caller (the
    `ReplayBroker`, or a test) translates whichever arm's own `OrderIntent`
    it holds into this shape. Nothing here prices anything: pricing happens
    only against `ReplayQuote` rows the market produced *after* `decided_at`.
    """

    order_id: str
    legs: list[ReplayLeg]
    quantity: int
    limit_price: float
    decided_at: dt.datetime
    decision_source: str | None = None
    """The source of the book the decision itself was made on (§3.2), if the
    caller knows it. Used only for the `mixed_sources` tag (§5 rule 7); never
    compared against anything this oracle prices."""

    def __post_init__(self) -> None:
        if self.decided_at.tzinfo is None:
            raise ValueError("ReplayOrder.decided_at is naive")
        if not self.legs:
            raise ValueError("ReplayOrder.legs is empty")
        if self.quantity < 1:
            raise ValueError(f"ReplayOrder.quantity must be >= 1, got {self.quantity}")


class FillStatus(StrEnum):
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class ReplayFill:
    occ_symbol: str
    quantity: int
    """Signed, exactly as `tbot.broker.base.Fill.quantity`: negative for a
    sell leg."""
    price: float
    fees: float
    filled_at: dt.datetime
    """The filling key's own `effective_at` (§5 rule 1) -- **not** the
    decision instant, and not the key's `ingest_ts`."""
    spread_at_fill: float | None
    tier: str
    fill_source: str
    decision_source: str | None
    delay_assumption_s: float
    oracle_hash: str
    mixed_sources: bool = False
    """`True` when `decision_source` and `fill_source` differ (§5 rule 7). A
    mixed-source trip is priced and reported like any other -- this oracle
    never drops data -- but the caller (group G4's `compare.py`,
    `PUBLISHABLE_PRICE`) must never publish it as a finding."""


@dataclass(frozen=True, slots=True)
class FillDecision:
    order_id: str
    status: FillStatus
    fills: list[ReplayFill] = field(default_factory=list)
    reason: str | None = None
    """Set only when `status` is `CANCELLED`: `"no_market_at_fill"` (rule 6),
    `"limit_not_reached"` (rule 4) or `"no_size_available"` (rule 3, a
    genuinely displayed size of zero -- distinct from an *unknown* size,
    which fills at `size_cap` instead of cancelling)."""


@dataclass(frozen=True, slots=True)
class FillOracleConfig:
    """One configuration, one hash, shared by both arms (§5).

    `test_the_two_arms_were_filled_by_different_models` is the guard: two
    `FillOracle`s built from two `FillOracleConfig`s that compare equal must
    hash equal and must fill an identical order identically. Nothing here may
    read the wall clock, a random source or an object identity, or that
    guarantee breaks silently the day someone adds a field that does.
    """

    delay_assumption_s: float = _RECORDED_DELAY_ASSUMPTION_S
    """See `effective_at`. Sensitivity: 900 (recorded) and 960 (design §5)."""
    size_cap: float = 1.0
    """Contracts assumed available when a leg's displayed size is `None`
    (rule 3). `math.inf` is the "whole lot" sensitivity setting -- never used
    to mean "no cap was configured"; `size_cap` always applies to an unknown
    reading, `inf` just makes that reading behave like the order's own
    quantity would have anyway."""
    cycle_seconds: float = 60.0
    """The session's cycle cadence, for rule 6's `3 x cycle_seconds` gap."""
    commission_per_contract: float = 0.0
    venue_fee_per_contract: float | None = None
    """`None` means "unstated", which prices `MEASURED_VENUE_FEE_PER_CONTRACT`
    -- never 0.0 silently. Pass `0.0` explicitly for a venue known to charge
    nothing (mirrors `tbot.broker.fees.schedule_for`)."""
    tier: str = "modelled_mark"

    def __post_init__(self) -> None:
        _positive_finite("delay_assumption_s", self.delay_assumption_s)
        size_cap = float(self.size_cap)
        if not (size_cap > 0.0) or math.isnan(size_cap):
            raise ValueError(
                f"fill_oracle: size_cap must be > 0 (or inf), got {self.size_cap!r}")
        if not (self.cycle_seconds > 0.0 and math.isfinite(self.cycle_seconds)):
            raise ValueError(
                f"fill_oracle: cycle_seconds must be finite and > 0, got "
                f"{self.cycle_seconds!r}")
        _positive_finite("commission_per_contract", self.commission_per_contract)
        if self.venue_fee_per_contract is not None:
            _positive_finite("venue_fee_per_contract", self.venue_fee_per_contract)

    @property
    def config_hash(self) -> str:
        """A short, deterministic digest of every field above.

        Sorted keys, no floats formatted in a locale-sensitive way (`repr` on
        a Python float is round-trippable and locale-independent), no `id()`,
        no clock. Two configs that compare equal hash equal; that is the
        entire content of `test_the_two_arms_were_filled_by_different_models`.
        """
        payload = json.dumps(
            {
                "delay_assumption_s": repr(self.delay_assumption_s),
                "size_cap": repr(self.size_cap),
                "cycle_seconds": repr(self.cycle_seconds),
                "commission_per_contract": repr(self.commission_per_contract),
                "venue_fee_per_contract": repr(self.venue_fee_per_contract),
                "tier": self.tier,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _leg_size(quote: ReplayQuote, side: Side, config: FillOracleConfig) -> float:
    """Contracts the displayed market could absorb for one leg.

    `None` -- unknown -- is `config.size_cap`, never 0 and never unlimited
    (rule 3; CLAUDE.md §2 "unknown is not zero"). A genuinely displayed size
    of exactly `0.0` is a real reading and is left at `0.0`: the market
    answered and said nothing is there, which this function is not the place
    to second-guess.
    """
    size = quote.ask_size if side is Side.BUY else quote.bid_size
    if size is None or not math.isfinite(size):
        return config.size_cap
    return max(float(size), 0.0)


def _available_units(order: ReplayOrder, fills: Mapping[str, tuple[ReplayQuote, dt.datetime]],
                     config: FillOracleConfig) -> int:
    """How many order units (not contracts) the displayed market absorbs.

    A unit of a ratio-N leg is N contracts (mirrors
    `SimulatedBroker._available_size`), floored per leg, then capped at the
    order's own quantity.
    """
    units = [float(order.quantity)]
    for leg in order.legs:
        book_quote, _ = fills[leg.occ_symbol]
        size = _leg_size(book_quote, leg.side, config)
        if math.isinf(size):
            continue
        units.append(math.floor(size / max(leg.ratio, 1)))
    return int(min(units))


def _net_and_direction(prices: Sequence[float], mids: Sequence[float],
                       legs: Sequence[ReplayLeg]) -> tuple[float, float]:
    """The signed net price and the signed net mid, the account's own sign.

    Positive is a debit the account pays, negative a credit it receives.
    Direction (buy vs. sell overall) is read from the *mids*, not the fill
    prices, mirroring `SimulatedBroker._limit_is_reached`: widening the
    crossing concession must never be able to flip a debit order into a
    credit one at the boundary.
    """
    def net(values: Sequence[float]) -> float:
        return sum(v * leg.ratio * (1 if leg.side is Side.BUY else -1)
                  for v, leg in zip(values, legs, strict=True))
    return net(prices), net(mids)


def _limit_reached(net: float, mid_net: float, limit: float) -> bool:
    if mid_net < 0.0:
        return -net >= limit - 1e-9
    return net <= limit + 1e-9


class FillOracle:
    """One pessimistic fill model, shared by both replay arms (§5).

    Pure: `decide` is a function of its two arguments alone. It holds no
    per-call state, makes no network or clock call, and the same
    `(order, market)` always produces the same `FillDecision`.
    """

    def __init__(self, config: FillOracleConfig | None = None):
        self.config = config or FillOracleConfig()

    @property
    def config_hash(self) -> str:
        return self.config.config_hash

    def decide(self, order: ReplayOrder,
              market: Mapping[str, Sequence[ReplayQuote]]) -> FillDecision:
        """Fill `order`, or cancel it, against `market`.

        `market` maps an occ symbol to every `ReplayQuote` the caller holds
        for it -- past, present and future relative to `order.decided_at`.
        Only rows whose `effective_at` is **strictly later** than
        `order.decided_at` are ever eligible (rules 1 and the module's own
        regression tests): deciding uses data visible at `at`; filling uses
        the market after it, and only the orchestrator, never an arm, may
        hold that future data (H8).
        """
        chosen: dict[str, tuple[ReplayQuote, dt.datetime]] = {}
        for leg in order.legs:
            candidates = market.get(leg.occ_symbol, ())
            best: tuple[ReplayQuote, dt.datetime] | None = None
            for q in candidates:
                eff = effective_at(q, self.config)
                if eff is None or eff <= order.decided_at:
                    continue
                if best is None or eff < best[1]:
                    best = (q, eff)
            if best is None:
                return FillDecision(order_id=order.order_id,
                                    status=FillStatus.CANCELLED,
                                    reason="no_market_at_fill")
            gap = (best[1] - order.decided_at).total_seconds()
            if gap > 3.0 * self.config.cycle_seconds:
                return FillDecision(order_id=order.order_id,
                                    status=FillStatus.CANCELLED,
                                    reason="no_market_at_fill")
            chosen[leg.occ_symbol] = best

        prices: list[float] = []
        mids: list[float] = []
        spreads: list[float | None] = []
        for leg in order.legs:
            q, _ = chosen[leg.occ_symbol]
            if q.bid is None or q.ask is None or q.ask < q.bid:
                return FillDecision(order_id=order.order_id,
                                    status=FillStatus.CANCELLED,
                                    reason="no_market_at_fill")
            price = q.ask if leg.side is Side.BUY else q.bid
            prices.append(price)
            mids.append((q.bid + q.ask) / 2.0)
            spreads.append(q.ask - q.bid)

        net, mid_net = _net_and_direction(prices, mids, order.legs)
        if not _limit_reached(net, mid_net, order.limit_price):
            return FillDecision(order_id=order.order_id,
                                status=FillStatus.CANCELLED,
                                reason="limit_not_reached")

        units = _available_units(order, chosen, self.config)
        if units <= 0:
            return FillDecision(order_id=order.order_id,
                                status=FillStatus.CANCELLED,
                                reason="no_size_available")
        units = min(units, order.quantity)

        latest_effective = max(eff for _q, eff in chosen.values())
        trade_date = _market_date(latest_effective)
        sched = _schedule_for(trade_date, commission=self.config.commission_per_contract,
                              venue_fee=self.config.venue_fee_per_contract)

        fills: list[ReplayFill] = []
        for price, spread, leg in zip(prices, spreads, order.legs, strict=True):
            q, eff = chosen[leg.occ_symbol]
            n = units * leg.ratio
            notional = price * 100.0 * n
            fees = (sched.buy_fees(n) if leg.side is Side.BUY
                    else sched.sell_fees(n, notional))
            mixed = (order.decision_source is not None
                    and order.decision_source != q.source)
            fills.append(ReplayFill(
                occ_symbol=leg.occ_symbol,
                quantity=n if leg.side is Side.BUY else -n,
                price=price,
                fees=fees,
                filled_at=eff,
                spread_at_fill=spread,
                tier=self.config.tier,
                fill_source=q.source,
                decision_source=order.decision_source,
                delay_assumption_s=self.config.delay_assumption_s,
                oracle_hash=self.config_hash,
                mixed_sources=mixed,
            ))

        status = (FillStatus.FILLED if units == order.quantity
                  else FillStatus.PARTIALLY_FILLED)
        return FillDecision(order_id=order.order_id, status=status, fills=fills)
