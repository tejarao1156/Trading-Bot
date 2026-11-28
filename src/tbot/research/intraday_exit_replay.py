"""Replay the live exit ladder, minute by minute, on recorded option quotes.

**The question.** The only thing this bot has ever earned money from is the
*shape* of its exits: winners are let run to a target and losers are cut by a
ratcheting stop, so the average win is several times the average loss and a win
rate well under half still clears break-even. Whether that shape is real or a
lucky run of **thirteen** round trips is the question, and the live route to an
answer is months away.

Thirteen, and the count is :func:`tbot.storage.roundtrips.load_round_trips`'s,
not a fresh pairing written for this module. An earlier draft of this docstring
said eleven, from an ad-hoc pairing that collapsed a **contiguous run of
same-side fills** into one averaged lot. contract_id 38 was bought three times
with nothing between them -- 1.52, 1.55, 1.59 at 14:16, 14:17 and 14:18 -- and
sold three times at 2.27, 2.44 and 2.36; those six fills became one round trip
worth the sum of three, so three wins became one and 13 trips became 11. Rerun
over the live table that pairing returns "11 trips, 2 wins (18.2%), avg win
$174.83, total +$103.95" exactly, and $174.83 is precisely twice the true
$87.4171. contract_id 32 also has three buys and three sells, but its fills
alternate buy/sell, so the run-collapsing left it alone -- which is why the
count came out at 11 rather than 8. The ledger's own answer is 13 trips, 4 wins
(30.8%), average win $87.42, average loss -$27.30, total +$103.95, 0 unclosed,
0 anomalies; ``/api/account`` corroborates the total outside the ledger at
$1,103.95 equity against a $1,000 float. The total P&L agreeing to the cent is
precisely why the error survived a look: the fills were right and the pairing
was not. The repository
already had the correct pairing and a test for it
(``test_two_lots_of_one_contract_are_two_round_trips``); the mistake was writing
a second one. ``test_three_buys_and_three_sells_in_one_session_are_three_round_trips``
now pins the three-lot case the two-lot test did not reach.

**Why the existing backtest cannot answer it.**
:mod:`tbot.research.option_backtest` runs on *daily* bars and *modelled* option
prices. Every live exit so far fired intraday -- 1, 1, 5, 9, 18, 22, 25, 33, 39,
39, 67, 121 and 121 minutes -- and a daily bar cannot see a stop move at 10:57.
A modelled price cannot test an exit whose whole subject is the spread it is
realised across.

**What this module does instead.** It streams the recorded OPRA consolidated BBO
already on disk, one minute at a time, and hands each held position to
:func:`tbot.risk.exits.should_exit` -- the live function, imported, not
re-implemented. A re-implementation would only ever test the re-implementation;
this module's whole claim is that the decision being measured is the decision
the bot takes.

**Five properties that decide whether the answer means anything.**

*Buy at the ask, sell at the bid.* A mid-to-mid replay manufactures exactly the
margin under test: it hands back the full round-trip spread, and that spread is
the single largest cost this strategy has. **Measured**, over the affordable
two-sided book on each cached session -- 461,009, 461,686 and 449,151
contract-minutes -- the median bid-ask is 16.1%, 18.2% and 20.6% of mid. Over
the narrower universe this replay actually ranks, after ``max_spread_fraction``
removes the wide end, it is 3.0%, 3.1% and 3.1%. An earlier draft of this
docstring said "a median 14% of mid" and had nothing on disk behind it;
:attr:`BreakEvenFloor.affordable_spread_p50` is now computed with the break-even
table and printed beside it. Every entry here is filled at the ask and every
exit at the bid.

*Signal on a minute's close, fill on the next minute.* A decision taken on the
BBO at 10:57:00 is filled on the BBO at 10:58:00. Same-bar fills are the most
common way a backtest invents an edge, and they would be especially flattering
here because the exits are triggered by the very prices they would fill at.

*Hard constraints before ranking, never after.* Affordability, displayed size,
the premium floor, the spread cap and the tenor ceiling are applied to the
universe **first** and the survivors are ranked. Filtering after ranking put
contracts the account could never afford at the top of every live list for a
full session. The tenor *floor* is not among them and is not this module's to
apply: "never buy an option expiring today" is R18's, and R18 runs on every
ranked candidate with the rest of the risk engine. It used to be a
``tenor_floor: int = 1`` literal here, which is a copy of a rule.

*The live risk engine gates every candidate, against an account recomputed for
that candidate.* Fourteen of the eighteen live rules run in full, through
:func:`tbot.risk.rules.evaluate` itself with the live rule functions; the four
that cannot are declared in one ledger and disclosed in :data:`DIVERGENCES`.
A single account snapshot per minute let five $250 positions open against a
$1,000 float with no cash check between them, so :class:`_ReplayBook` carries
what the minute has already committed. Applying the gates cut the book on these
three sessions from 104 round trips to 18 -- R16's daily trade count and daily
budget do most of it, then R2's 25% position cap, then R7's friction budget.

*Nothing is invented where the recording is silent.* A contract with no
two-sided market in a minute has no mid, so it is not tradeable that minute and,
if held, produces the live ``UNPRICEABLE`` exit rather than a carried-forward
price. There is no theta in cbbo-1m at all, so ``theta=None`` is passed and the
live rules charge their own measured worst case -- see
:attr:`tbot.risk.exits.ExitRules.assumed_daily_decay`. That is the conservative
reading and it is stated in :attr:`SessionReplay.divergences` rather than
hidden.

**What this replay is NOT, stated before any number it produces.**

* *It cannot choose the contracts the live bot would have chosen.* The live
  ranker scores a thesis from news, chart and the signal desk, none of which
  exists in a quote file. Entry here is **neutral by construction**: every
  contract that clears the hard constraints is a candidate, ranked by cheapest
  friction. So this measures the exit ladder applied to an *unselected* entry,
  which is a different and weaker question than "does the bot make money".
  If the ladder has no edge on a neutral entry that is informative; if it has
  one, that is not yet evidence the live system does.
* *It does not reproduce the 900-second stale book the live bot decides on.*
  These quotes are the real-time consolidated BBO. The live exit path is
  measured to act on a book fifteen minutes old, which is a handicap this replay
  simply does not carry. Every number here is therefore optimistic relative to
  live by whatever that handicap is worth.
* *Three sessions is a small, correlated sample, and a QUIET one.* 2026-09-11,
  09-15 and 09-16 are three draws from one fortnight of one underlying. Trades
  inside one session share its regime almost completely, so the effective
  sample is much nearer three than the trade count. Worse, measured by
  :func:`measure_session_calm` against the 501 sessions each one ends --
  regular hours from the exchange calendar, not a hard-coded 09:30-16:00 --
  all three sit in the **quietest quartile**: intraday ranges of 1.94%, 2.32%
  and 2.83% of the open, at the 6th, 14th and 24th percentile against a median
  of 3.73%, and all three finished within 0.6% of where they opened (+0.33%,
  -0.58%, +0.08%). They prove the pipeline. They do not test the ladder against
  a day that moved.
* *Contract identity is not on this disk.* See :mod:`tbot.research.opra_symbols`.
  Without it :func:`summarise` publishes no statistic at all.
* *The absent theta bounds what can be reached even with identity.* With no
  greeks, the decay guard's charge does not depend on the contract:
  ``spent = 1.188 * held_hours / 6.5`` hits the 20% budget at 65.7 trading
  minutes for every position alike. On the current run it closed 4 of 18 round
  trips, every one at a 67-minute hold, while the target/stop geometry was
  reached by 14. Before the risk gates ran it closed 61 of 104. Either way it is
  a guard firing on a number this recording does not carry, not on the market.

**So: the exit edge is NOT proven, and this work cannot prove it today.** The
three sessions produce 18 round trips against a sample floor of 30, under an
identity nobody bought, on the quietest quartile of the year. What is proven is
the pipeline: the live exit function, the live risk rules and the live fee
schedule, driven minute by minute over real recorded quotes, buying at the ask
and selling at the bid, with every place it differs from live written down.
Refusing to conclude is the correct reading and :func:`summarise` enforces it.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from tbot.broker.base import Fill
from tbot.broker.fees import schedule_for
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET, can_submit_order, session_for
from tbot.research.metrics import MIN_SAMPLE, TradeResult, wilson_interval
from tbot.research.opra_cache import (
    CachedSlice,
    MinuteQuote,
    iter_minutes,
    iter_underlying_bars,
    opra_sessions,
    underlying_slices,
)
from tbot.research.opra_symbols import ContractIdentity, SymbolResolver
from tbot.research.readiness import breakeven_win_rate
from tbot.risk.exits import (
    SESSION_HOURS,
    ExitDecision,
    ExitRules,
    GivebackReading,
    MacdRsiExitVerdict,
    SpotTrail,
    TrendVerdict,
    desired_stop,
    sellable_mark,
    should_exit,
    too_late_to_open,
    trail_distance,
    update_high_water_mark,
)
from tbot.risk.order import AccountState, Leg, OrderIntent, OrderType, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import (
    RULES,
    RiskDecision,
    RuleContext,
    evaluate,
    passes_liquidity,
)

log = logging.getLogger(__name__)

__all__ = [
    "DATA_END",
    "DIVERGENCES",
    "IDENTITY_TIERS",
    "PUBLISHABLE_IDENTITY",
    "PUBLISHABLE_PRICE",
    "RULES_APPLIED",
    "RULES_NOT_APPLIED",
    "RULES_PARTIALLY_APPLIED",
    "BreakEvenFloor",
    "DecideFn",
    "ExitLadder",
    "LadderStep",
    "MarginArithmetic",
    "MarginReport",
    "ReplayConfig",
    "ReplaySummary",
    "ReplayTrade",
    "SessionCalm",
    "SessionReplay",
    "load_underlying_closes",
    "long_term_decide_fn",
    "margin_arithmetic",
    "measure_break_even_floor",
    "measure_session_calm",
    "replay_cached_sessions",
    "replay_session",
    "round_trip_fees",
    "summarise",
]

MINUTE = dt.timedelta(minutes=1)

DATA_END = "data_end"
"""The exit reason for a position the *recording* closed, not the exit ladder.

Named once because two places have to agree about it: the flatten that writes
it and :func:`summarise`, which excludes it from every statistic. A string
literal in both is how they stop agreeing.
"""


# ------------------------------------------------------------------ config
@dataclass(frozen=True, slots=True)
class ReplayConfig:
    """The hard constraints, read from the live configuration rather than chosen.

    Every field here mirrors a key the live path reads. They are read rather
    than copied as literals for the reason ``_candidate_universe`` gives: two
    copies of a limit drift apart, and the drift is invisible because each side
    looks right on its own.
    """

    max_cost_per_contract: float
    min_premium: float
    max_spread_fraction: float
    min_open_interest: int
    max_concurrent_positions: int
    max_dte: int
    contracts_per_trade: int = 1
    entry_stride_minutes: int = 1
    profile: str = "unknown"
    live: Mapping[str, object] = field(default_factory=lambda: dict(load_config()))
    """The whole live configuration, for the live rules to read.

    :func:`tbot.risk.rules.evaluate` reads eighteen keys this dataclass does not
    name -- ``max_position_fraction``, ``daily_friction_budget_fraction``,
    ``daily_trading_budget``, ``target_friction_multiple`` and the rest -- and
    copying them into fields here would be the drift ``from_live_config``
    exists to prevent. :meth:`rule_config` is what the rules are handed.

    There used to be a ``tenor_floor: int = 1`` field here, described as "R18:
    never buy an option expiring today". It was a hand-copied literal of a rule
    that is now *run*: R18 refuses the 0DTE buy itself, and R11 refuses a 0DTE
    open after the cutoff, so there is nothing left to copy.
    """

    @property
    def capital(self) -> float:
        """The mandate the replay's book is sized against. Read, never chosen."""
        return float(self.live["capital"])

    @property
    def account_type(self) -> str:
        return str(self.live.get("account_type", "margin"))

    def rule_config(self) -> dict[str, object]:
        """The dict :class:`tbot.risk.rules.RuleContext` is built with.

        The live configuration, with the hard constraints this replay declares
        laid over it. Laid over rather than merged blindly so that a run
        configured with ``max_concurrent_positions=1`` is governed by 1 in R15
        as well as in the replay's own book -- two overlap limits disagreeing
        inside one run is exactly the class of drift this module keeps testing
        for elsewhere.
        """
        return {**dict(self.live),
                "min_premium": self.min_premium,
                "max_spread_fraction": self.max_spread_fraction,
                "min_open_interest": self.min_open_interest,
                "max_cost_per_contract": self.max_cost_per_contract,
                "max_concurrent_positions": self.max_concurrent_positions}

    @classmethod
    def from_live_config(cls, config: Mapping[str, object] | None = None
                         ) -> ReplayConfig:
        # Laid over the live configuration rather than replacing it. An
        # explicit mapping here names the handful of keys a caller wants to
        # vary; the eighteen keys `evaluate` reads that it does not name still
        # have to come from somewhere, and the only honest somewhere is the
        # configuration the bot actually runs on.
        cfg = dict(load_config())
        if config is not None:
            cfg.update(config)
        cycle_s = float(cfg.get("cycle_seconds", 60) or 60)
        return cls(
            max_cost_per_contract=float(cfg["max_cost_per_contract"]),
            min_premium=float(cfg["min_premium"]),
            max_spread_fraction=float(cfg["max_spread_fraction"]),
            min_open_interest=int(cfg["min_open_interest"]),
            # Read, never chosen. Paper allows five concurrent positions and
            # PROD_CEILINGS clamps prod to one, so "how much overlap" is a
            # property of the profile this replay was run under and is recorded
            # beside the result rather than picked for convenience.
            max_concurrent_positions=int(cfg["max_concurrent_positions"]),
            max_dte=int(cfg.get("max_dte", 45)),
            entry_stride_minutes=max(1, round(cycle_s / 60.0)),
            profile=str(cfg.get("profile", "unknown")),
            live=cfg,
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "capital": self.capital,
            "max_cost_per_contract": self.max_cost_per_contract,
            "min_premium": self.min_premium,
            "max_spread_fraction": self.max_spread_fraction,
            "min_open_interest": self.min_open_interest,
            "max_concurrent_positions": self.max_concurrent_positions,
            "max_dte": self.max_dte,
            "contracts_per_trade": self.contracts_per_trade,
            "entry_stride_minutes": self.entry_stride_minutes,
            "profile": self.profile,
        }


# ------------------------------------------------------- what the run produced
@dataclass(frozen=True, slots=True)
class ReplayTrade:
    """One completed round trip, priced the way a venue would have priced it."""

    occ_symbol: str
    instrument_id: int | None
    """The vendor's integer id, or ``None`` where the source has no such thing.

    ``None`` rather than ``0``. The bot's own recorded option book
    (:mod:`tbot.research.option_book_replay`) is keyed by OCC symbol and has no
    instrument id at all; writing a zero there would be a value that reads, to
    anything downstream, like a contract whose id was looked up and found. This
    is the same absent-is-not-zero rule the rest of the module applies to
    prices, and ``occ_symbol`` is the identity either way.
    """

    contracts: int
    opened_at: dt.datetime               # the minute the BUY filled
    closed_at: dt.datetime               # the minute the SELL filled
    entry_ask: float
    entry_mid: float
    exit_bid: float
    exit_mid: float
    exit_reason: str
    exit_detail: str
    fees: float
    identity_provenance: str
    price_provenance: str = "recorded"

    @property
    def held_minutes(self) -> float:
        return (self.closed_at - self.opened_at).total_seconds() / 60.0

    @property
    def gross_pnl(self) -> float:
        """Mid to mid: what a frictionless fill would have made."""
        return (self.exit_mid - self.entry_mid) * 100.0 * self.contracts

    @property
    def friction(self) -> float:
        """The two half spreads actually crossed, in dollars."""
        return ((self.entry_ask - self.entry_mid)
                + (self.exit_mid - self.exit_bid)) * 100.0 * self.contracts

    @property
    def pnl(self) -> float:
        """Net. Identical to ``(exit_bid - entry_ask) * 100 * n - fees``."""
        return (self.exit_bid - self.entry_ask) * 100.0 * self.contracts - self.fees

    @property
    def is_win(self) -> bool:
        return self.pnl > 0

    def to_trade_result(self) -> TradeResult:
        """The shape :func:`tbot.research.metrics.compute_metrics` consumes.

        ``provenance="R"`` for recorded **prices**. It deliberately says nothing
        about contract identity, which is a separate axis this module refuses to
        blend into the price tier -- see :class:`MarginReport`.
        """
        return TradeResult(
            pnl=self.pnl, gross_pnl=self.gross_pnl, friction=self.friction,
            fees=self.fees, held_s=self.held_minutes * 60.0, provenance="R")


@dataclass(slots=True)
class SessionReplay:
    """One session's replay: the trades, and everything that qualifies them."""

    session_date: dt.date
    source: str
    minutes_seen: int = 0
    contracts_seen: int = 0
    resolved_contracts: int = 0
    unresolved_contracts: int = 0
    entry_candidates: int = 0
    risk_refusals: dict[str, int] = field(default_factory=dict)
    """How many candidate-minutes each live rule refused, by reason code.

    Printed with every run. A gate that is applied and never fires and a gate
    that is not applied at all look identical in a result that does not count
    refusals, and the second is the thing this module was reviewed for.
    """
    trades: list[ReplayTrade] = field(default_factory=list)
    unclosed: int = 0
    unfilled_exit_minutes: int = 0
    anomalies: list[str] = field(default_factory=list)
    divergences: tuple[str, ...] = ()
    exit_reasons: dict[str, int] = field(default_factory=dict)
    identity_provenance: str = "none"

    def describe(self) -> str:
        return (f"{self.session_date} {self.source}: {self.minutes_seen} minutes, "
                f"{self.resolved_contracts}/{self.contracts_seen} contracts "
                f"identified, {len(self.trades)} round trips, "
                f"{self.unclosed} never closed, "
                f"{self.unfilled_exit_minutes} unfilled exit minutes, "
                f"{len(self.anomalies)} anomalies")

    def refusals_line(self) -> str:
        """The live gates that actually fired, in order of how often.

        These are candidate-minutes refused **by each rule**, and they sum to
        more than ``entry_candidates`` on purpose: ``evaluate`` runs every rule
        even after one fails, so a candidate refused by R16 and R2 at once is
        counted under both. A rejection log that named only the first problem is
        the thing the live engine deliberately does not do.
        """
        if not self.risk_refusals:
            return "no live risk rule refused a candidate"
        ranked = sorted(self.risk_refusals.items(), key=lambda kv: (-kv[1], kv[0]))
        return ("risk refusals (candidate-minutes per rule; one candidate can "
                "fail several): " + ", ".join(f"{k} {v:,}" for k, v in ranked))


@dataclass(slots=True)
class ReplaySummary:
    """Every session, and the report over all of them."""

    sessions: list[SessionReplay] = field(default_factory=list)
    report: MarginReport | None = None

    @property
    def trades(self) -> list[ReplayTrade]:
        return [t for s in self.sessions for t in s.trades]


# ------------------------------------------------------------ the open book
@dataclass(slots=True)
class _OpenPosition:
    identity: ContractIdentity
    contracts: int
    entry_ask: float
    entry_mid: float
    opened_at: dt.datetime


# --------------------------------------- the exit ladder, one observation at a time
@dataclass(frozen=True, slots=True)
class LadderStep:
    """What one observation did to one position. Returned by :meth:`ExitLadder.observe`."""

    filled: bool
    """A decision taken on an EARLIER observation was sold into this one."""

    reason: str | None
    """The exit reason, on a step that filled or that decided."""

    detail: str | None
    managed: bool
    """``should_exit`` was actually run on this observation."""

    decided: bool
    """A close is now pending, to be filled on the next observation that prices."""

    unfilled: bool
    """A pending decision found no two-sided market here, so it was withdrawn.

    Live returns HOLD on the next cycle and cancels a working exit, so a replay
    that kept the stale reason would sell minutes later for something the rules
    had already withdrawn. The decision is re-taken on this same observation.
    """

    trail_stop: float | None = None
    """The absolute stop level ``should_exit`` was actually called with on this
    observation, or ``None`` while ``rules.trailing_enabled`` is ``False`` or
    the trail is frozen (:func:`tbot.risk.exits.trail_distance` had nothing
    safe to size it from). Published so a caller -- and a test -- can see
    exactly what the ladder fed the live predicate, rather than re-deriving it
    from the position's private state.
    """


DecideFn = Callable[..., ExitDecision]
"""An exit function a lot may run in place of :func:`tbot.risk.exits.should_exit`.

Called by :meth:`ExitLadder.observe` with these keyword arguments and no others:
``now``, ``entry_price``, ``mark``, ``sellable``, ``opened_at``, ``expiry``,
``printed_bid`` and ``quote_age_s``. It returns an
:class:`tbot.risk.exits.ExitDecision`. :func:`long_term_decide_fn` builds one.
"""


@dataclass(slots=True)
class ExitLadder:
    """The live exit rules driven over a stream of observations, for one position.

    **This is the one copy of the decide-here, fill-next discipline**, and it is
    the seam a second data source plugs into. Two exit replays that drift apart
    is exactly the two-copies defect this repository keeps paying for -- the
    reflection log with no writer, the calibrator with no caller, the proposer
    that ignored its own argument -- so the recorded-option-book replay in
    :mod:`tbot.research.option_book_replay` drives *this* object rather than a
    second engine that looks like it.

    Three properties it exists to enforce, on every caller alike:

    * **A decision taken on an observation is never filled on that observation.**
      Same-bar fills are the most common way a backtest invents an edge, and
      they are especially flattering here because the exits are triggered by the
      very prices they would fill at.
    * **The decision is the live one.** :func:`tbot.risk.exits.should_exit` is
      imported and called, never re-implemented, and the stop is measured on
      :func:`tbot.risk.exits.sellable_mark` -- a price the position can actually
      be sold at -- rather than on the mid.
    * **A withdrawn exit does not persist.** An observation that cannot price
      the position drops the pending decision and re-decides, which is what the
      live loop does every cycle.

    ``quote`` is anything carrying ``bid`` and ``mid`` -- a
    :class:`tbot.research.opra_cache.MinuteQuote`, a
    :class:`tbot.research.option_book_replay.BookQuote`, or a live
    :class:`tbot.data.chain.OptionQuote` -- and ``None`` when the observation
    does not carry this contract at all. Nothing is ever carried forward from an
    earlier observation to stand in for it.

    **``decide_fn``** (LEARNING-LOOP T1.4) swaps in another strategy's own exit
    for :func:`~tbot.risk.exits.should_exit`, under the same discipline: it is
    called on an observation, a decision is never filled on that observation,
    and a withdrawn exit does not persist. ``None`` (the default) is exactly
    the ladder as it was. ``should_exit`` ends every lot's day at the close;
    ``long_term`` must be carried overnight, so its lot runs
    :func:`long_term_decide_fn`. With ``decide_fn`` set the trail is not
    computed (the long-term exit has no trail) and ``rules`` is not read.
    """

    entry_price: float
    opened_at: dt.datetime
    expiry: dt.date
    occ_symbol: str
    rules: ExitRules = field(default_factory=ExitRules)
    pending: tuple[str, str] | None = None
    closed: bool = False

    # ---- trail state (DESIGN-exits-v2.md section 2), live only while
    # ``rules.trailing_enabled`` -- see the note in ``observe`` below.
    _hwm: float | None = field(default=None, repr=False, compare=False)
    _last_stop: float | None = field(default=None, repr=False, compare=False)
    _prev_reading: tuple[dt.datetime, float, float | None] | None = field(
        default=None, repr=False, compare=False)
    """``(ts, sellable, quote_age_s)`` of the last reading fed to
    :func:`tbot.risk.exits.update_high_water_mark`, so a one-cycle bid flash
    cannot raise the mark on its own (design section 2.3)."""

    decide_fn: DecideFn | None = field(default=None, repr=False, compare=False)
    """Another strategy's exit, in place of ``should_exit``; see the class docstring."""

    def observe(self, now: dt.datetime, quote: object, *,
                trend: float | None = None,
                theta: float | None = None,
                abs_delta: float | None = None,
                spot: float | None = None,
                sigma_1m: float | None = None,
                sigma_1m_sample_count: int = 0,
                spread: float | None = None,
                one_sided: bool | None = None,
                quote_age_s: float | None = None,
                trend_verdict: TrendVerdict | None = None,
                printed_bid: float | None = None,
                peak_bid: float | None = None,
                giveback: GivebackReading | None = None,
                macd_rsi_exit: MacdRsiExitVerdict | None = None) -> LadderStep:
        """Advance the ladder by one recorded observation.

        ``theta`` is whatever the observation itself publishes, or ``None``
        where it publishes none -- in which case the live rules charge their own
        measured worst case through ``ExitRules.assumed_daily_decay``. It is
        never defaulted to zero: a zero theta is a position that decays for
        free, which is the optimistic direction.

        The remaining keyword-only arguments feed the trail (design section 2)
        and are read only while ``rules.trailing_enabled`` is ``True`` --
        Requirement Zero: with the switch off this method computes and does
        exactly what it did before this parameter existed (proven by the
        "off by default" half of
        ``test_the_lab_and_the_desk_trail_on_different_predicates``, which
        checks that neither predicate is even called).

        **This is the one copy.** The high-water mark, the trail distance and
        the desired stop are computed by calling
        :func:`tbot.risk.exits.update_high_water_mark`,
        :func:`tbot.risk.exits.trail_distance` and
        :func:`tbot.risk.exits.desired_stop` directly -- never
        re-implemented here -- so a caller comparing "what the lab did" against
        "what the desk (once G-C exists) would have done" is comparing the same
        function calls rather than two copies that can drift apart. See
        ``test_the_lab_and_the_desk_trail_on_different_predicates``.

        Every trail input above follows CLAUDE.md's "unknown is not zero":
        ``abs_delta`` is taken as given (never coerced from ``None`` to 0),
        ``one_sided`` of ``None`` freezes the trail exactly as ``True`` does
        (:func:`tbot.risk.exits.trail_distance`'s own contract), and
        ``quote_age_s`` of ``None`` is read as unmeasurably old, never as
        fresh. A caller that does not know one of these must pass ``None``
        (or leave the default) rather than guess -- guessing fresh is exactly
        how a stale quote ratchets the stop. See
        ``test_the_replay_ratcheted_on_a_quote_the_live_bot_would_have_called_stale``.

        **The four live-rung inputs** (LEARNING-LOOP T1.4; each ``None`` by
        default, each passed to :func:`tbot.risk.exits.should_exit` under its
        own parameter name). The quick-profit, give-back, MACD/RSI and
        loser-cut rungs never acted in a replay, because nothing handed them
        what they read. The caller owns every piece of state behind them:

        * ``printed_bid`` -- the bid the book printed for this contract. On a
          recorded book that is ``quote.bid`` itself.
        * ``peak_bid`` -- the loser cut's. The highest readable printed bid
          since the fill, from the caller's own
          :class:`tbot.risk.loser_cut.PeakState`. Pass ``None`` unless
          ``state.established``: the state goes un-established across a gap of
          more than 300 s between readable bids, so the cut is withheld across
          such a gap, as live.
        * ``giveback`` -- the :class:`~tbot.risk.exits.GivebackReading` that
          :func:`tbot.risk.exit_arms.giveback_step` returned for this
          observation. That step needs a per-lot ``ArmState`` the caller keeps
          and ``process_started_at`` no later than the lot's own ``opened_at``
          (a later one makes the lot ineligible, as after a live restart).
        * ``macd_rsi_exit`` -- the lot's
          :class:`~tbot.risk.exits.MacdRsiExitVerdict`.

        **A printed bid is filled in from the observation when it is missing.**
        When ``peak_bid``, ``giveback`` or ``macd_rsi_exit`` is given and
        ``printed_bid`` is not, the quote's own ``bid`` is used as the printed
        bid, as the engine does on every cycle (``should_exit`` refuses the
        MACD/RSI sale with no printed bid, so those inputs were inert without
        it). A ``printed_bid`` the caller gives is never replaced. A quote with
        no bid leaves it ``None``. With none of the three given and no
        ``printed_bid``, nothing is filled in, so the old call shapes are
        unchanged.

        **The quote's age reaches ``should_exit`` only when at least one of
        the four is given.** Every one of those rungs reads ``quote_age_s`` and
        withholds itself on an unknown age, so the age must travel with them.
        It is NOT forwarded otherwise: ``option_book_replay`` has always
        passed ``quote_age_s`` for the trail, and forwarding it unasked would
        arm the quick-profit tier in every replay that ever passed it. With
        none of the four given this method does exactly what it did before
        they existed (see the test named
        ``test_the_old_call_shape_gives_the_old_steps_with_the_quote_age_alone``).

        With ``decide_fn`` set, only ``now``, ``quote``, ``printed_bid`` and
        ``quote_age_s`` are read; the rest, the rung inputs included, are not
        (``long_term``'s exit has no such rungs and no trail). **Nothing is
        filled in for a ``decide_fn`` lot, and an unknown ``quote_age_s``
        (``None``) is a hold.** ``long_term``'s target, stop, max-hold ceiling
        and event flatten all sell only off a fresh printed bid, and an unknown
        age is not fresh, so with no age every one of them answers "no fresh
        printed bid to sell against". That is exactly how the live bot treats
        an unknown age. A caller that runs a ``decide_fn`` lot must pass
        ``quote_age_s`` on every observation
        (``test_a_long_term_lot_with_no_quote_age_was_held_through_its_target_and_its_stop``).
        """
        if self.closed:
            raise RuntimeError(
                f"{self.occ_symbol} was already closed by this ladder; a closed "
                f"position must not be observed again")
        mark = getattr(quote, "mid", None) if quote is not None else None
        unfilled = False
        if self.pending is not None:
            reason, detail = self.pending
            self.pending = None
            bid = getattr(quote, "bid", None) if quote is not None else None
            if quote is None or bid is None or mark is None:
                # Nothing to sell into. Booking the sale anyway -- at the last
                # bid, at the mid, at anything -- would be a P&L for a trade
                # that did not happen, on exactly the contracts whose market
                # has gone away.
                unfilled = True
            else:
                self.closed = True
                return LadderStep(filled=True, reason=reason, detail=detail,
                                  managed=False, decided=False, unfilled=False)
        if self.opened_at >= now:
            # A position is not managed on the observation its own buy filled.
            # That is what the live loop does, and it is what keeps the trigger
            # off the bar it filled on.
            return LadderStep(filled=False, reason=None, detail=None,
                              managed=False, decided=False, unfilled=unfilled)
        sellable = sellable_mark(mark, quote)
        trail_stop: float | None = None
        if self.decide_fn is None and self.rules.trailing_enabled \
                and sellable is not None \
                and math.isfinite(sellable) and sellable > 0:
            # The mark can move the high-water mark; a stale or one-sided
            # reading can still freeze the *sizing* below without losing the
            # mark update, matching design section 2.5 ("freeze, never
            # loosen" governs the distance, not the fact of a new high).
            prior_hwm = self._hwm if self._hwm is not None else self.entry_price
            prev = self._prev_reading
            self._hwm = update_high_water_mark(
                prior_hwm=prior_hwm,
                entry_price=self.entry_price,
                previous=None if prev is None else (prev[0], prev[1]),
                current=(now, sellable),
                previous_quote_age_s=None if prev is None else prev[2],
                current_quote_age_s=quote_age_s,
                rules=self.rules,
            )
            self._prev_reading = (now, sellable, quote_age_s)
            distance = trail_distance(
                abs_delta=None if abs_delta is None else abs(abs_delta),
                spot=spot,
                sigma_1m=sigma_1m,
                sigma_1m_sample_count=sigma_1m_sample_count,
                spread=spread,
                mid=mark,
                hwm=self._hwm,
                quote_age_s=quote_age_s,
                one_sided=one_sided,
                rules=self.rules,
            )
            base_stop = self.entry_price * (1.0 - self.rules.stop_fraction)
            desired = desired_stop(
                hwm=self._hwm,
                entry_price=self.entry_price,
                base_stop=base_stop,
                last_confirmed_stop=self._last_stop,
                distance=distance,
            )
            if desired is not None:
                # `desired_stop` already floors at `last_confirmed_stop`, so
                # this can only ever hold or raise `_last_stop` -- ratchet
                # only up (design section 2.3), enforced by the function this
                # calls rather than re-checked here.
                self._last_stop = desired
            trail_stop = self._last_stop
        if self.decide_fn is not None:
            decision = self.decide_fn(
                now=now, entry_price=self.entry_price, mark=mark,
                sellable=sellable, opened_at=self.opened_at,
                expiry=self.expiry, printed_bid=printed_bid,
                quote_age_s=quote_age_s)
        else:
            rung_given = any(x is not None for x in
                             (printed_bid, peak_bid, giveback, macd_rsi_exit))
            if printed_bid is None and any(
                    x is not None for x in (peak_bid, giveback, macd_rsi_exit)):
                # The engine always hands ``should_exit`` the quote's own bid as
                # the printed bid, and the MACD/RSI rung refuses to sell without
                # one. A caller who gave one of these inputs and no printed bid
                # means the same thing; ``None`` stays ``None`` on a quote with
                # no bid, which is "none printed", never a guess.
                printed_bid = getattr(quote, "bid", None)
            decision = should_exit(
                now=now,
                entry_price=self.entry_price,
                mark=mark,
                sellable=sellable,
                opened_at=self.opened_at,
                expiry=self.expiry,
                theta=theta,
                occ_symbol=self.occ_symbol,
                trend=trend,
                trail_stop=trail_stop,
                trend_verdict=trend_verdict,
                rules=self.rules,
                quote_age_s=quote_age_s if rung_given else None,
                printed_bid=printed_bid,
                peak_bid=peak_bid,
                giveback=giveback,
                macd_rsi_exit=macd_rsi_exit,
            )
        if decision.should_close:
            self.pending = (str(decision.reason), decision.detail)
            return LadderStep(filled=False, reason=str(decision.reason),
                              detail=decision.detail, managed=True,
                              decided=True, unfilled=unfilled,
                              trail_stop=trail_stop)
        return LadderStep(filled=False, reason=str(decision.reason),
                          detail=decision.detail, managed=True,
                          decided=False, unfilled=unfilled,
                          trail_stop=trail_stop)


def long_term_decide_fn(*, config: Mapping[str, object],
                        next_event_date: dt.date | Callable[[dt.datetime], dt.date | None]
                        | None = None,
                        profile: object = None,
                        expiry: dt.date | None = None) -> DecideFn:
    """An exit function that runs the live ``long_term`` exit on a lot.

    Builds the call to :func:`tbot.paper_trading.risk.long_term_exits.decide`
    from what :meth:`ExitLadder.observe` has (the clock, the price paid, the
    mark, the sellable mark, the fill time, the printed bid, the quote's age)
    and from what only the caller knows:

    * ``config`` -- the configuration the dials are read from. Pass it
      explicitly; a bare default would read whatever the host's settings are.
    * ``next_event_date`` -- the next Tesla earnings or deliveries date, or a
      function from the observation's ``now`` to that date. A lot carried for
      weeks needs the date as of each day, so a function is accepted. ``None``
      means no known event, and the event flatten does not run.
    * ``profile`` -- a ready :class:`~tbot.paper_trading.compute.long_term.LongTermProfile`,
      when the caller has one built from a hypothetical configuration.
    * ``expiry`` -- overrides the ladder's own expiry. ``None`` uses it.

    **The lot must be observed with a ``quote_age_s``.** ``decide`` sells (target,
    stop, max hold, event flatten) only off a fresh printed bid, and an unknown
    age is not fresh, so a lot observed with ``quote_age_s=None`` is held, as the
    live bot holds one whose quote age it cannot read. Nothing is filled in.

    ``profile`` must be a :class:`~tbot.paper_trading.compute.long_term.LongTermProfile`
    or ``None``. ``decide`` would otherwise ignore any other value and use the
    configuration's dials without a word, so anything else is a ``TypeError``
    here, at construction.

    **No profit floor here.** The live engine keeps each lot's highest fresh printed bid and hands it to ``decide`` as
    ``floor_peak`` (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026). A replay keeps no such memory, so the call below passes none and the
    floor rung is inert: a replay of ``long_term`` is the strategy WITHOUT its floor, and never says otherwise.

    ``decide`` is imported when this is called, not when the module loads, so
    the replay module keeps loading without the paper-trading package.
    """
    from tbot.paper_trading.compute.long_term import LongTermProfile
    from tbot.paper_trading.risk.long_term_exits import decide

    if profile is not None and not isinstance(profile, LongTermProfile):
        raise TypeError(
            f"profile must be a LongTermProfile or None, got "
            f"{type(profile).__name__}; decide() would silently use the "
            f"configuration's dials instead")
    fixed_expiry = expiry

    def _decide(*, now: dt.datetime, entry_price: float, mark: float | None,
                sellable: float | None, opened_at: dt.datetime,
                expiry: dt.date | None, printed_bid: float | None,
                quote_age_s: float | None) -> ExitDecision:
        event = next_event_date(now) if callable(next_event_date) else next_event_date
        return decide(
            now=now, entry_price=entry_price, mark=mark, sellable=sellable,
            opened_at=opened_at,
            expiry=fixed_expiry if fixed_expiry is not None else expiry,
            config=config, next_event_date=event, printed_bid=printed_bid,
            quote_age_s=quote_age_s, profile=profile)

    return _decide


# ------------------------------------------- what a recorded minute can supply
_OI_FLOOR_NOT_APPLIED = 0
"""R3's open-interest floor, removed rather than met.

The predicate below is the live one and it reads three terms. cbbo-1m carries
two of them. The floor is taken out here, on the *config* side, where "this
check did not run" is what it means -- and never on the data side, where an
open interest chosen to clear the live floor would read, to anything that came
later, as a contract whose open interest had been checked and found sufficient.

That was the earlier mistake and it is worth naming: ``open_interest`` was set
to exactly ``min_open_interest``, the single value guaranteed to pass, which is
missing data becoming invented data in the optimistic direction and fed
straight into a live predicate. What replaces it is an absent-data zero that
*fails* the live floor by construction, and a floor of zero that says the test
was skipped. The consequence -- the universe is UNFILTERED on open interest and
is therefore wider than the live bot's -- is stated in :data:`_NO_OPEN_INTEREST`
and printed with every result.
``test_the_absent_open_interest_is_never_a_value_that_passes_the_live_floor``
pins it.
"""

_NO_OI_RECORDED = 0.0
"""What this recording knows about open interest: nothing.

The same absent-data zero :class:`tbot.data.chain.OptionQuote` writes when a
source publishes no open interest, and it travels with
``open_interest_known=False`` for the same reason. It is below every
``min_open_interest`` this project has configured, so it can never be mistaken
for a measured figure that passed.
"""

_ABSENT = float("nan")
"""Every greek, the implied volatility, the volume and the last trade.

NaN rather than 0.0, and that is the load-bearing choice. ``0.0`` is a number a
rule can compare and pass -- a delta of 0.0 sails through anything written as
``d <= hi`` -- whereas every comparison against NaN is False, so a rule that
reads one of these **refuses** instead of quietly accepting. R4 is not run here
(see :data:`_NO_DELTA_BAND`); if it ever were, it would reject rather than admit
on a fabricated greek, which is the direction an absent input must fail in.
"""


@dataclass(frozen=True, slots=True)
class _LiquidityView:
    """The three attributes :func:`passes_liquidity` reads, off a recorded minute.

    One object, used by both the replay's own universe and
    :func:`measure_break_even_floor`, because two copies of the liquidity
    predicate is the drift ``passes_liquidity`` exists to prevent -- it has
    already caused a proposer to rank contracts R3 then rejected every cycle.
    The break-even table used to re-implement the premium and spread tests
    inline and omit the displayed-size checks beside them; it now goes through
    :func:`_price_eligible` like everything else.
    """

    mid: float
    spread_fraction: float
    open_interest: float = _NO_OI_RECORDED


# ------------------------------------------------ which live gates actually run
@dataclass(frozen=True, slots=True)
class _GateNote:
    """One live rule this replay does not apply in full, and why.

    ``run`` says whether the rule function is executed at all. A rule that is
    executed but can never refuse -- because the input it tests is absent and
    the rule's own documented degraded path is to pass -- is as much a
    divergence as one that is skipped, and is recorded as one.
    """

    rule: str            # the rule function's name in tbot.risk.rules
    code: str            # the reason code it reports under
    run: bool
    kind: str            # "partial" (some of it binds) | "skipped" (none of it)
    note: str


_NO_OPEN_INTEREST = (
    "R3 is applied on premium and spread only. Its open-interest floor of "
    "{min_oi} is NOT applied, because cbbo-1m publishes no open interest: the "
    "universe here is UNFILTERED on open interest and admits contracts the "
    "live R3 would refuse. Nothing is substituted for the missing figure -- the "
    "floor is removed, so a reader knows the check did not run rather than "
    "believing it passed.")
_NO_DELTA_BAND = (
    "R4's delta band ({delta_lo}-{delta_hi}) is NOT applied: cbbo-1m publishes "
    "no greeks and computing one would be a modelled number inside a recorded "
    "snapshot. This is the one live rule that is skipped outright for want of "
    "a recorded input.")
_NO_EVENT_KINK = (
    "R10 is run and can never refuse: it needs a front-month against baseline "
    "implied-volatility term structure, which this recording does not carry, so "
    "RuleContext.front_iv and baseline_iv are None and the rule takes its own "
    "documented 'no volatility term structure available' pass on every "
    "candidate. The event-premium kink filter is therefore absent.")
_VACUOUS_FRESHNESS = (
    "R9 is run and can never refuse: these quotes are the recording's own "
    "minute, so quote_age_s and underlying_age_s are both 0 and the staleness "
    "bounds ({chain_s}s chain, {lag_s}s relative lag) cannot bind. See the "
    "stale-book divergence below for what that is worth.")

_GATE_NOTES: tuple[_GateNote, ...] = (
    # R3's premium and spread terms are applied to the whole universe before
    # anything is ranked, by `_price_eligible`; only its open-interest floor
    # is absent. The rule function itself is not run, because running it on an
    # absent open interest would refuse every contract on this disk -- a halt,
    # not a measurement.
    _GateNote("r3_liquidity_gate", "R3", False, "partial", _NO_OPEN_INTEREST),
    _GateNote("r4_single_leg_delta", "R4", False, "skipped", _NO_DELTA_BAND),
    _GateNote("r9_quote_freshness", "R9", True, "partial", _VACUOUS_FRESHNESS),
    _GateNote("r10_event_guard", "R10", True, "partial", _NO_EVENT_KINK),
)

RULES_APPLIED: tuple[str, ...] = (
    "r1_capital_floor",
    "r2_max_position",
    "r5_spread_width",
    "r6_profit_target",
    "r7_friction_budget",
    "r8_limit_orders_only",
    "r11_expiry_discipline",
    "r12_defined_risk_only",
    "r13_session_gate",
    "r14_buying_power",
    "r15_concurrent_exposure",
    "r16_operator_limits",
    "r17_no_premium_across_earnings",
    "r18_no_zero_dte_premium",
    # LONG-TERM (27-28 Oct 2026): the long-term strategy's own daily-fire cap and
    # capital envelope. Both are a no-op for any candidate whose
    # meta["strategy"] is not tbot.risk.rules.LONG_TERM, which is every
    # candidate this replay builds -- so running them in full never refuses
    # anything here, exactly as it never does for an ordinary opening-drive or
    # MACD/RSI candidate in the live engine. No divergence to disclose.
    "r20_long_term_daily_limits",
    "r21_long_term_capital_envelope",
    # LONG-TERM-ONE-SIDE (wave 3): R22, no opposite-side long_term lot while one is held. The same shape as
    # R20 and R21: a no-op for every untagged candidate, which is every candidate THIS replay builds. The
    # rule loop (`shadow_learning.rules.research.replay`) tags its `long_term` plans and hands the rights of
    # the rule's own open lots to `_ReplayBook.account_state` (`long_term_open_rights`), so R22 binds there as
    # it does live. No divergence to disclose.
    "r22_long_term_one_side",
    # LONG-TERM-FIRST-ENTRY (27 Nov 2026): R23, no long_term buy in the first 20 minutes after the open. The same shape as R20 to R22: a no-op for
    # every untagged candidate, which is every candidate THIS replay builds. The rule loop (`shadow_learning.rules.research.replay`) tags its
    # `long_term` plans, so R23 binds there when the rule's frozen configuration holds the key (a rule frozen before it has none: off). No
    # divergence to disclose.
    "r23_long_term_first_entry",
)
"""The live rules run in full on every entry candidate, before anything is taken.

Named explicitly rather than derived as "everything not excluded", so that a
nineteenth rule added to :data:`tbot.risk.rules.RULES` fails
``test_the_divergence_list_cannot_drift_out_of_sync_with_the_gates_that_run``
instead of being silently applied -- or silently skipped -- by this replay.
"""

_SHIPPED = {"min_oi": 200, "delta_lo": 0.08, "delta_hi": 0.65,
            "chain_s": 1200, "lag_s": 120}
"""The shipped thresholds, for the module-level texts only.

Every one of these is read from the run's own configuration by
:func:`_divergences`; this mapping exists only so the dictionaries below and
:data:`DIVERGENCES` can be read without a run in hand. It is checked against
the live configuration by
``test_the_divergence_notes_quote_thresholds_they_read_rather_than_retype``.
"""

_SHIPPED_MIN_OI = _SHIPPED["min_oi"]
"""The ``min_open_interest`` this project ships, for the module-level texts only.

A run's own figure comes from its own configuration through
:func:`_divergences`. This constant exists because the two dictionaries below
and :data:`DIVERGENCES` are read without a run in hand -- by the script's
header, by a reader, and by
``test_the_divergence_list_cannot_drift_out_of_sync_with_the_gates_that_run``
-- and a note still carrying an unrendered ``{min_oi}`` would be printed to a
human exactly like that.
"""

RULES_PARTIALLY_APPLIED: dict[str, str] = {
    g.code: g.note.format(**_SHIPPED)
    for g in _GATE_NOTES if g.kind == "partial"}
"""Live rules that bind here only in part, by reason code, and what is missing."""

RULES_NOT_APPLIED: dict[str, str] = {
    g.code: g.note.format(**_SHIPPED)
    for g in _GATE_NOTES if g.kind == "skipped"}
"""Live rules this recording cannot evaluate at all, by reason code, and why."""

_RULE_NAMES_RUN: frozenset[str] = frozenset(RULES_APPLIED) | {
    g.rule for g in _GATE_NOTES if g.run}
_RULES_RUN = tuple(f for f in RULES if f.__name__ in _RULE_NAMES_RUN)
"""The rule functions :func:`tbot.risk.rules.evaluate` is handed, in live order.

Filtered out of the live ``RULES`` list by name, so each one is the live
function and not a copy, and so the order the live engine runs them in is the
order they run in here.
"""


# ------------------------------------------------- the rest of the divergences
_NO_THESIS = (
    "Entry is neutral by construction. The live ranker scores a news/chart/desk "
    "thesis that does not exist in a quote file, so every contract clearing the "
    "hard constraints is a candidate, ranked by cheapest friction. This measures "
    "the exit ladder on an UNSELECTED entry, not the live system.")
_NO_THETA = (
    "theta=None is passed to should_exit on every position, because cbbo-1m "
    "publishes none. The live rules then charge assumed_daily_decay "
    "({decay:.1%}/day, the measured worst case), and that charge does not "
    "depend on the contract at all: spent = assumed_daily_decay * held_hours "
    "/ SESSION_HOURS reaches the {budget:.0%} budget at {minutes:.1f} trading "
    "minutes for EVERY position. Answering the geometry question needs "
    "a theta, which needs identity.")
_NO_DECAY_CEILING = (
    "The live candidate universe (app._candidate_universe) refuses any "
    "contract whose decay exceeds theta_budget*SESSION_HOURS/max_hold_hours = "
    "{ceiling:.0%} of premium a day, and charges the same "
    "{decay:.1%}/day assumed_daily_decay this replay charges when theta is "
    "unknown -- which is EVERY contract cbbo-1m carries. At these thresholds "
    "the live filter would refuse every contract in this recording before "
    "ranking, and this replay applies no such filter and does not adjust for "
    "it.")
_NO_ENGINE_GATES = (
    "The live engine also gates every entry through Engine._kill_switch (the "
    "day's realised loss against float equity), Engine._drawdown_gate and "
    "Engine._cooling_off (no re-entry into a contract closed at a loss within "
    "its cooling-off window). This replay applies none of them: a contract can "
    "be repurchased the same minute its stop fills, and trading continues past "
    "a day's loss that would halt live.")
_NO_STALE_BOOK = (
    "These are real-time consolidated quotes. The live exit path decides on a "
    "book measured at 900 seconds old, a handicap this replay does not carry, so "
    "every result here is optimistic relative to live by whatever that is worth.")
_FILL_FLOOR = (
    "A decision on minute T is filled on minute T+1, so the shortest possible "
    "round trip here is two minutes -- including the end-of-recording flatten, "
    "which refuses to sell a position on the same minute its buy filled and "
    "reports it as never closed instead. Live has produced round trips of 0.9 "
    "minutes, so this replay is marginally more conservative than live on hold "
    "length, never less.")
_SIMULATED_BOOK = (
    "The account the live rules are evaluated against is this replay's own "
    "book, seeded at the configured capital and moved only by the fills below. "
    "It is not the live account: it carries no position opened on an earlier "
    "day, no reserve swept before the recording starts and no fee the venue "
    "charged outside it. R2, R7, R14, R15 and R16 all size against that book, "
    "so their thresholds are the live ones applied to a clean float.")
_DATA_END_NOT_A_DECISION = (
    "A position still open when the recording stops is closed at the last "
    "minute it has a two-sided market on and labelled 'data_end' -- unless that "
    "is the minute its own buy filled, which is reported as never closed "
    "instead; see the T+1 divergence above. 'data_end' is the recording running "
    "out, not a decision the exit ladder made, so summarise() excludes every "
    "data_end round trip from the win rate, the break-even and the margin, and "
    "reports their count and dollars separately.")


def _divergences(cfg: ReplayConfig, rules: ExitRules | None = None
                 ) -> tuple[str, ...]:
    """Every place this replay knowingly differs from the live path.

    Built from the gate ledger above rather than hand-written beside it, so the
    list cannot say seven while the code applies four. Carried on every
    :class:`SessionReplay` and printed with every result.

    Every threshold a note quotes is READ from the run's configuration, never
    typed into the sentence. R4's own docstring records what happens otherwise:
    it described the band as "0.40 and 0.65" for months after the configuration
    had been widened to 0.08, so a reader checking the rule was told the wrong
    thing by the rule itself. A divergence note is read by exactly the person
    who cannot check it against the code.

    ``rules`` is the run's own :class:`~tbot.risk.exits.ExitRules`, the same
    object :func:`replay_session` drives the ladder with. The theta-decay
    texts used to be typed literals -- "1.188 * held_hours / 6.5" and "65.7
    trading minutes" -- correct only for the shipped defaults, and a run
    configured with different ones would go on quoting them. That is the same
    drift this function already guards against for R4's band and R9's
    staleness bounds.
    """
    live = cfg.rule_config()
    r = rules or ExitRules()
    gates = tuple(g.note.format(
        min_oi=cfg.min_open_interest,
        delta_lo=live.get("single_leg_delta_min", "?"),
        delta_hi=live.get("single_leg_delta_max", "?"),
        chain_s=live.get("max_chain_staleness_s", "?"),
        lag_s=live.get("max_underlying_staleness_s", "?"),
    ) for g in _GATE_NOTES)
    minutes = (r.theta_budget * SESSION_HOURS / r.assumed_daily_decay * 60.0
               if r.assumed_daily_decay else float("inf"))
    no_theta = _NO_THETA.format(decay=r.assumed_daily_decay,
                                budget=r.theta_budget, minutes=minutes)
    decay_ceiling = (r.theta_budget * SESSION_HOURS / r.max_hold_hours
                     if r.max_hold_hours else float("inf"))
    no_decay_ceiling = _NO_DECAY_CEILING.format(
        ceiling=decay_ceiling, decay=r.assumed_daily_decay)
    return (_NO_THESIS, *gates, no_theta, no_decay_ceiling, _NO_ENGINE_GATES,
            _NO_STALE_BOOK, _FILL_FLOOR, _SIMULATED_BOOK,
            _DATA_END_NOT_A_DECISION)


DIVERGENCES: tuple[str, ...] = _divergences(
    ReplayConfig(max_cost_per_contract=0.0, min_premium=0.0,
                 max_spread_fraction=0.0, min_open_interest=_SHIPPED["min_oi"],
                 max_concurrent_positions=0, max_dte=0,
                 live={"capital": 0.0,
                       "single_leg_delta_min": _SHIPPED["delta_lo"],
                       "single_leg_delta_max": _SHIPPED["delta_hi"],
                       "max_chain_staleness_s": _SHIPPED["chain_s"],
                       "max_underlying_staleness_s": _SHIPPED["lag_s"]}))
"""The divergence list at the shipped thresholds.

The live text is :func:`_divergences`, which reads the run's own configuration.
This module-level tuple exists because the divergences are part of what the
module *states*, and a reader (and a test) needs somewhere to read them that
does not require constructing a run first. It goes through the same function on
the same path -- :data:`_SHIPPED` is fed in as a configuration rather than
formatted in separately, so this tuple cannot be rendered by a second code
path that drifts from the one a run uses.
"""


# ------------------------------------------------------------------ helpers
def load_underlying_closes(dates: Iterable[dt.date],
                           directory: Path | str | None = None,
                           ) -> dict[dt.datetime, float]:
    """Recorded TSLA minute closes, keyed by the instant they are the price *at*.

    An ohlcv-1m row's ``ts_event`` is the **start** of its interval, so the
    close of the bar starting at 13:30 is the price at 13:31 -- which is the
    same instant a cbbo-1m row stamped 13:31 describes. Getting this one minute
    wrong would feed the trend a price from the future, which is the whole
    failure mode the next-bar fill rule exists to prevent.
    """
    wanted = set(dates)
    out: dict[dt.datetime, float] = {}
    if not wanted:
        return out
    lo, hi = min(wanted), max(wanted)
    for sl in underlying_slices(directory):
        if market_date(sl.last_ts) < lo or market_date(sl.first_ts) > hi:
            continue
        for bar in iter_underlying_bars(sl.path):
            at = bar.minute_open + MINUTE
            if market_date(at) in wanted and bar.close is not None:
                out[at] = bar.close
    return out


def _price_eligible(quote: MinuteQuote, cfg: ReplayConfig) -> bool:
    """The hard price constraints, applied **before** anything is ranked.

    Affordability, displayed size, and R3's premium and spread terms through
    the live :func:`passes_liquidity`. Everything here is answerable from a
    recorded minute alone, which is why :func:`measure_break_even_floor` -- which
    has no contract identity at all -- can share it.

    Filtering after ranking put contracts the account could never afford at the
    top of every live list for a full session, which is why affordability is
    first and not last.
    """
    mid, frac, ask = quote.mid, quote.spread_fraction, quote.ask
    if mid is None or frac is None or ask is None:
        return False
    # Affordability first: rank only what the account could buy.
    if ask * 100.0 * cfg.contracts_per_trade > cfg.max_cost_per_contract:
        return False
    # The displayed size has to cover the order. Absent size is not zero and is
    # not permission either: a side with no published size is not sized for.
    if quote.ask_size is None or quote.ask_size < cfg.contracts_per_trade:
        return False
    if quote.bid_size is None or quote.bid_size < cfg.contracts_per_trade:
        return False
    # The live predicate, on the two terms this recording can supply. The
    # open-interest floor is removed rather than met -- see
    # `_OI_FLOOR_NOT_APPLIED`.
    return passes_liquidity(
        _LiquidityView(mid=mid, spread_fraction=frac),
        {"min_premium": cfg.min_premium,
         "max_spread_fraction": cfg.max_spread_fraction,
         "min_open_interest": _OI_FLOOR_NOT_APPLIED})


def _eligible(quote: MinuteQuote, identity: ContractIdentity, *,
              now: dt.datetime, cfg: ReplayConfig) -> bool:
    """:func:`_price_eligible` plus the tenor window this replay declares.

    The *floor* of that window is not here: "never buy an option expiring
    today" is R18's, and R18 is run on every candidate by
    :func:`_risk_verdict`. It used to be a ``tenor_floor: int = 1`` literal on
    :class:`ReplayConfig`, which is a hand-copied rule -- the kind that reads
    correct on both sides right up to the day one of them moves.

    ``max_dte`` has no rule of its own: it is the configured ceiling on how far
    out the proposer will look, so it is applied here with the rest of the
    universe filter.

    The *lower* bound -- ``dte >= 0`` -- IS this function's to apply, and used
    to be missing. ``JsonMapResolver`` is a single id->symbol map with no
    session awareness (see :mod:`tbot.research.opra_symbols`); if it ever maps
    an id to an already-expired contract, R18 and R11 only test ``expiry ==
    today`` and neither refuses a negative DTE. Without this floor an expired
    contract could be ranked, bought and sold like any other candidate.
    """
    if not _price_eligible(quote, cfg):
        return False
    dte = (identity.expiry - market_date(now)).days
    return 0 <= dte <= cfg.max_dte


def _recorded_quote(quote: MinuteQuote, identity: ContractIdentity) -> OptionQuote:
    """A recorded minute as the quote object the live rules read.

    Prices and displayed sizes are the recording's. Everything cbbo-1m does not
    publish is :data:`_ABSENT` -- NaN, so any rule that reads one refuses rather
    than passes -- except open interest, which is the absent-data zero
    :data:`_NO_OI_RECORDED` carrying ``open_interest_known=False`` beside it, the
    same shape ``OptionQuote`` already uses for a source that publishes none.
    Nothing here is chosen to clear a threshold.
    """
    return OptionQuote(
        occ_symbol=identity.occ_symbol, root=identity.root,
        expiry=identity.expiry, right=identity.right, strike=identity.strike,
        bid=quote.bid if quote.bid is not None else _ABSENT,
        ask=quote.ask if quote.ask is not None else _ABSENT,
        bid_size=quote.bid_size, ask_size=quote.ask_size,
        last=quote.last_trade_price if quote.last_trade_price is not None
        else _ABSENT,
        volume=_ABSENT, open_interest=_NO_OI_RECORDED, iv=_ABSENT,
        delta=_ABSENT, gamma=_ABSENT, theta=_ABSENT, vega=_ABSENT,
        volume_known=False, open_interest_known=False,
        # cbbo-1m publishes no implied volatility either, and a NaN
        # that reads as a measurement is the same defect as a zero
        # that does. Every greek on this row is absent, so every flag
        # that can say so says so.
        iv_known=False, vega_known=False,
        last_trade_at=quote.last_trade_at)


def _intent(oq: OptionQuote, *, now: dt.datetime, cfg: ReplayConfig,
            rules: ExitRules, meta: Mapping[str, object] | None = None
            ) -> OrderIntent:
    """The order this replay would submit, in the shape the risk engine gates.

    The limit is the ask, because that is where the replay fills; a limit
    anywhere else would be gating an order it does not then execute. The profit
    target is the exit ladder's own -- ``target_fraction`` of the premium paid,
    per contract -- rather than a number invented for R6, so R6 tests the
    geometry the exits will actually pursue.

    ``quote_age_s`` and ``underlying_age_s`` are 0.0 and that is the truth here:
    this *is* the recording's own minute. It is also the reason R9 can never
    refuse -- see :data:`_VACUOUS_FRESHNESS` and :data:`_NO_STALE_BOOK`.

    ``meta`` (LEARNING-LOOP T1.4) is the order's tag, copied, never shared. R16's
    carve-out, R20 and R21 act only on ``{"strategy": "long_term"}``
    (``risk/rules.py``); without the tag a ``long_term``-sized lot is judged by
    the general caps and refused. ``None`` (the default) is the untagged order
    this function has always built.
    """
    return OrderIntent(
        legs=[Leg(quote=oq, side=Side.BUY)],
        quantity=cfg.contracts_per_trade,
        limit_price=oq.ask,
        order_type=OrderType.LIMIT,
        submitted_at=now,
        profit_target=rules.target_fraction * oq.ask * 100.0,
        horizon="intraday",
        quote_age_s=0.0,
        underlying_age_s=0.0,
        meta={} if meta is None else dict(meta),
    )


@dataclass(slots=True)
class _ReplayBook:
    """The account the live rules are evaluated against, moved only by fills.

    A thin holder over the live :class:`tbot.risk.portfolio.Portfolio`, which is
    what computes cash, equity, the reserve ratchet and the day's friction. A
    second implementation of any of that would be a second answer to "what does
    this account hold", and the two would agree until they did not.

    What this class adds is the two per-day counters R16 reads that the book
    cannot derive -- the day's premium spend and the day's entry count -- and
    the *provisional* arithmetic that makes account state per-candidate rather
    than per-cycle. A single snapshot taken once a tick let six orders through
    on a budget with room for fewer; here every candidate is evaluated against
    a book that already carries what this cycle has committed.
    """

    cfg: ReplayConfig
    portfolio: Portfolio
    spend_by_day: dict[dt.date, float] = field(default_factory=dict)
    entries_by_day: dict[dt.date, int] = field(default_factory=dict)
    _n: int = 0

    @classmethod
    def opened(cls, cfg: ReplayConfig) -> _ReplayBook:
        return cls(cfg=cfg, portfolio=Portfolio(starting_cash=cfg.capital,
                                                float_amount=cfg.capital))

    def fill(self, *, symbol: str, qty: int, price: float, fees: float,
             at: dt.datetime, spread: float | None) -> None:
        """Book one fill through the live portfolio.

        ``spread_at_fill`` is the quote's full bid-ask; the portfolio charges
        half of it per fill, so a round trip costs one whole spread against R7's
        budget -- which is how the live book counts it.
        """
        self._n += 1
        self.portfolio.apply_fill(
            Fill(occ_symbol=symbol, quantity=qty, price=price, fees=fees,
                 filled_at=at, spread_at_fill=spread, venue="replay"),
            fill_key=f"replay-{self._n}")
        if qty > 0:
            day = market_date(at)
            self.spend_by_day[day] = (self.spend_by_day.get(day, 0.0)
                                      + price * 100.0 * qty)
            self.entries_by_day[day] = self.entries_by_day.get(day, 0) + 1

    def account_state(self, now: dt.datetime, marks: Mapping[str, float], *,
                      committed: Mapping[str, float] | None = None,
                      committed_friction: Mapping[str, float] | None = None,
                      long_term_trades_today: int = 0,
                      long_term_open_cost: float = 0.0,
                      held_cost_by_occ: Mapping[str, float] | None = None,
                      long_term_open_rights: Collection[str] = (),
                      ) -> AccountState:
        """The account as the live rules must see it, for **this** candidate.

        Mirrors :meth:`tbot.engine.Engine._account_state` field for field: float
        cash and float equity (never the book's own, or a swept profit would
        grow the float by what the sweep removed), buying power clamped at zero,
        maintenance excess signed.

        ``committed`` is what this cycle has already decided to buy and not yet
        filled, keyed by symbol and valued at its debit. Live gets this for free
        because it fills before it considers the next candidate; a replay that
        decides a whole minute at once has to carry it explicitly, and not
        carrying it is how five $250 positions open against a $1,000 float with
        no cash check.

        ``committed_friction`` is the matching half-spread, in dollars, each of
        those same not-yet-filled candidates is *about* to charge R7's budget.
        This docstring has always said so -- "a provisional entry has not
        crossed the spread yet, but it is about to, and R7's budget is the
        question 'can the day afford this churn'" -- but the return below used
        to read only ``book.friction_spent(day)``, the day's *already filled*
        friction, so the 2nd through 5th candidate approved in one minute were
        each checked against a friction figure that did not yet include the
        ones just ahead of them in the same minute's ranking.

        **The three long-term inputs** (LEARNING-LOOP T1.4) are the caller's, because
        this book's own ``entries_by_day`` cannot tell a ``long_term`` fill from
        another proposer's, and a lot carried from an earlier night is not in
        today's counts at all. A loop that carries lots sums them across nights and
        passes them here for each candidate, fresh, never once per minute.

        * ``long_term_trades_today`` -- R20's counter: ``long_term`` entries filled on
          this Eastern date.
        * ``long_term_open_cost`` -- R21's sum: the cost basis of every ``long_term``
          lot open now, in dollars.
        * ``held_cost_by_occ`` -- R2's per-contract cost already held, by OCC symbol.
          ``None`` is "not supplied", never "holds nothing": R2 then measures the
          arriving order alone and says so. A supplied mapping is complete, and is
          copied, so the caller can go on updating its own.
        * ``long_term_open_rights`` -- R22's input (LONG-TERM-ONE-SIDE, wave 3): the
          option rights, ``"C"`` and ``"P"``, of every ``long_term`` lot open now, from the
          rule's own book across nights; ``tbot.risk.order.UNKNOWN_RIGHT`` for a lot whose
          right is not known. Copied into a ``frozenset``. The empty default is "no
          long-term lot is held": R22 then passes.

        The defaults are today's behaviour: counters at zero, no held map and no held side.
        """
        day = market_date(now)
        committed = committed or {}
        committed_friction = committed_friction or {}
        book = self.portfolio.book
        pending = sum(committed.values())
        cash = self.portfolio.float_cash - pending
        equity = self.portfolio.float_equity(marks)
        held_at_market = sum(
            (p.avg_cost if marks.get(p.occ_symbol) is None
             else marks[p.occ_symbol]) * 100.0 * p.quantity
            for p in self.portfolio.open_positions) + pending
        spent = self.spend_by_day.get(day, 0.0) + pending
        # A provisional entry has not crossed the spread yet, but it is about to
        # and R7's budget is the question "can the day afford this churn". Half
        # the spread is what the buy fill will charge; the sell charges the
        # other half when it happens.
        return AccountState(
            equity=equity,
            cash=cash,
            buying_power=max(cash, 0.0),
            account_type=self.cfg.account_type,
            friction_spent_today=(book.friction_spent(day)
                                  + sum(committed_friction.values())),
            open_positions=len(self.portfolio.open_positions) + len(committed),
            maintenance_excess=equity - held_at_market,
            trades_today=self.entries_by_day.get(day, 0) + len(committed),
            spent_today=spent,
            long_term_trades_today=long_term_trades_today,
            long_term_open_cost=long_term_open_cost,
            long_term_open_rights=frozenset(long_term_open_rights),
            held_cost_by_occ=(None if held_cost_by_occ is None
                              else dict(held_cost_by_occ)),
        )


def _risk_verdict(intent: OrderIntent, ctx: RuleContext) -> RiskDecision:
    """Every live rule this recording can evaluate, in the live order.

    :func:`tbot.risk.rules.evaluate` itself, handed the live rule functions --
    not a re-implementation, and not a subset chosen per call. Which rules are
    in :data:`_RULES_RUN` and which are not is declared once, at module level,
    and guarded by
    ``test_the_divergence_list_cannot_drift_out_of_sync_with_the_gates_that_run``.
    """
    return evaluate(intent, ctx, rules=_RULES_RUN)


def round_trip_fees(trade_date: dt.date, contracts: int, exit_price: float
                    ) -> tuple[float, float]:
    """``(buy, sell)`` fees from the live schedule, not a constant.

    Two halves rather than one total, because the account book is charged at
    each fill as it happens and the round trip's figure is their sum. One total
    charged twice -- once at the entry and once again inside the exit -- would
    overstate the bill by a buy side, and the buy side is the larger half.

    The buy side is $0.0575 a contract on every schedule in force since April
    2026 -- $0.025 OCC plus $0.0125 ORF plus the $0.0200 the one measured
    account was actually charged beyond them. The old $0.0375 omitted that last
    term and understated the bill by a third.
    ``test_fees_are_the_measured_rate_not_the_old_one`` pins it.
    """
    sched = schedule_for(trade_date)
    return (sched.buy_fees(contracts),
            sched.sell_fees(contracts, exit_price * 100.0 * contracts))


# ------------------------------------------------------------------ the loop
def replay_session(
    session: CachedSlice,
    resolver: SymbolResolver,
    *,
    config: ReplayConfig | None = None,
    rules: ExitRules | None = None,
    spot_closes: Mapping[dt.datetime, float] | None = None,
) -> SessionReplay:
    """Replay one recorded session through the live exit ladder and risk engine.

    The cycle is, in this order and for the reason the engine runs it this way:
    fill what was decided last minute, then take this minute's exit decisions,
    then take this minute's entry decisions. Exits before entries, so a position
    opened inside the flatten window is never opened at all.

    Entry is two stages, like live. The hard price constraints cut the universe
    first (:func:`_price_eligible`), the survivors are ranked by cheapest
    friction, and then the ranked list is walked and each candidate is put to
    :func:`tbot.risk.rules.evaluate` against an account state recomputed for
    *that* candidate. A single snapshot per tick let six orders through on a
    budget with room for fewer.
    """
    cfg = config or ReplayConfig.from_live_config()
    r = rules or ExitRules()
    result = SessionReplay(session_date=session.session_date,
                           source=session.path.name,
                           divergences=_divergences(cfg, r),
                           identity_provenance=resolver.provenance)
    trail = SpotTrail()
    closes = spot_closes or {}
    account = _ReplayBook.opened(cfg)

    book: dict[int, _OpenPosition] = {}
    pending_entry: list[tuple[int, ContractIdentity, float]] = []
    """(instrument id, identity, the approved LIMIT price).

    The limit is the ask at the minute the candidate was approved -- see
    :func:`_intent`, which gates the order at that same price. Carrying it
    here lets the fill loop refuse a fill above it: a buy limit that floats up
    to whatever the next minute's ask happens to be is not a limit order, it
    is a market order wearing a limit's name, and CLAUDE.md says limit orders
    only.
    """
    ladders: dict[int, ExitLadder] = {}
    """One :class:`ExitLadder` per open position, created when its buy fills.

    The decide-here, fill-next discipline lives in that object rather than in
    this loop, so the recorded-option-book replay drives the same copy of it.
    """
    seen: set[int] = set()
    unresolved: set[int] = set()
    last_minute: dt.datetime | None = None
    last_two_sided: dict[int, tuple[dt.datetime, MinuteQuote]] = {}
    """The most recent minute -- and quote -- each instrument had a two-sided
    market on, kept across the whole session, not just the last minute read.

    The end-of-recording flatten used to remember only ``by_id`` from the last
    minute processed, so a contract that was two-sided a minute ago and then
    went one-sided (or dropped out) for the recording's final minute was
    reported as never closed, contradicting :data:`_DATA_END_NOT_A_DECISION`'s
    own claim that a position "is closed at the last minute it has a two-sided
    market on".
    """

    def marks_now(by_id: Mapping[int, MinuteQuote]) -> dict[str, float]:
        """Every open position at the mid it can be seen at this minute.

        A position with no two-sided market gets no mark, and the live
        ``Portfolio.equity`` then carries it at cost and reports it through
        ``unpriceable``. That is the live behaviour; inventing a mark for it
        would move every gate that sizes against equity.
        """
        out: dict[str, float] = {}
        for iid, pos in book.items():
            q = by_id.get(iid)
            if q is not None and q.mid is not None:
                out[pos.identity.occ_symbol] = q.mid
        return out

    def book_trade(pos: _OpenPosition, iid: int, quote: MinuteQuote,
                   minute: dt.datetime, reason: str, detail: str) -> None:
        """Sell one position at the bid, and record the round trip.

        The fill floor is enforced here rather than trusted: a sell on the same
        minute as its buy would price an entry and an exit out of one quote,
        which is the same-bar fill this whole module is arranged to prevent.
        """
        if minute <= pos.opened_at:
            result.anomalies.append(
                f"{pos.identity.occ_symbol} would close at {minute.isoformat()} "
                f"on the minute it opened; refused (see _FILL_FLOOR)")
            return
        buy_fees, sell_fees = round_trip_fees(
            market_date(minute), pos.contracts, quote.bid)
        account.fill(symbol=pos.identity.occ_symbol, qty=-pos.contracts,
                     price=quote.bid, fees=sell_fees, at=minute,
                     spread=(quote.spread or 0.0))
        result.trades.append(ReplayTrade(
            occ_symbol=pos.identity.occ_symbol, instrument_id=iid,
            contracts=pos.contracts, opened_at=pos.opened_at,
            closed_at=minute, entry_ask=pos.entry_ask,
            entry_mid=pos.entry_mid, exit_bid=quote.bid, exit_mid=quote.mid,
            exit_reason=reason, exit_detail=detail,
            fees=buy_fees + sell_fees,
            identity_provenance=pos.identity.provenance))
        result.exit_reasons[reason] = result.exit_reasons.get(reason, 0) + 1

    for minute, quotes in iter_minutes(session.path):
        if last_minute is not None and minute <= last_minute:
            # Recorded, never re-sorted. A replay that silently re-ordered its
            # input could fill on a price it had already seen.
            result.anomalies.append(
                f"minute {minute.isoformat()} does not advance on "
                f"{last_minute.isoformat()}; skipped")
            continue
        result.minutes_seen += 1
        by_id = {q.instrument_id: q for q in quotes}
        for q in quotes:
            if q.bid is not None and q.mid is not None:
                last_two_sided[q.instrument_id] = (minute, q)

        if (spot := closes.get(minute)) is not None:
            trail.note(spot, minute)

        # 1. Every open position gets this minute, through the one ladder.
        #
        #    `ExitLadder.observe` fills what last minute decided -- at the bid,
        #    never at the mid -- and, when it does not fill, re-decides on this
        #    minute. Both halves are in that object so this loop and the
        #    recorded-option-book replay cannot drift apart on either.
        #
        #    A position filled *this* minute is skipped by the ladder itself
        #    (`opened_at >= now`), so it is not managed until the next one.
        trend = trail.trend(minute)
        for iid, pos in list(book.items()):
            quote = by_id.get(iid)
            step = ladders[iid].observe(minute, quote, trend=trend, theta=None)
            #                                    cbbo-1m carries no greeks ^
            size_vetoed = (step.filled and quote is not None
                          and (quote.bid_size is None
                               or quote.bid_size < pos.contracts))
            if size_vetoed:
                # The ladder decided to fill, but nothing is displayed to sell
                # against -- the same "cap at displayed size" rule the entry
                # applies, which used to be checked only there. Re-arming with
                # `pending=None` and observing again, rather than carrying the
                # stale reason forward, is what makes this a FRESH should_exit
                # decision on this same minute's price -- the same outcome the
                # no-bid branch reaches inside one call. A carried reason is
                # the exact defect
                # test_an_exit_that_could_not_fill_does_not_keep_its_original_reason
                # guards against, and it applies here too.
                ladders[iid].closed = False
                ladders[iid].pending = None
                step = ladders[iid].observe(minute, quote, trend=trend,
                                            theta=None)
            if step.unfilled or size_vetoed:
                result.unfilled_exit_minutes += 1
            if step.filled and quote is not None:
                book.pop(iid, None)
                ladders.pop(iid, None)
                book_trade(pos, iid, quote, minute, str(step.reason),
                           str(step.detail))

        for iid, identity, limit_price in pending_entry:
            quote = by_id.get(iid)
            if quote is None or quote.ask is None or quote.mid is None:
                continue                         # the market moved away; no fill
            if quote.ask > limit_price:
                continue                         # a buy limit never fills above its limit
            if quote.ask * 100.0 * cfg.contracts_per_trade > cfg.max_cost_per_contract:
                continue                         # no longer affordable at the fill
            if quote.ask_size is None or quote.ask_size < cfg.contracts_per_trade:
                continue                         # nothing displayed to buy against
            if len(book) >= cfg.max_concurrent_positions or iid in book:
                continue
            buy_fees, _sell = round_trip_fees(
                market_date(minute), cfg.contracts_per_trade, quote.ask)
            account.fill(symbol=identity.occ_symbol, qty=cfg.contracts_per_trade,
                         price=quote.ask, fees=buy_fees, at=minute,
                         spread=(quote.spread or 0.0))
            book[iid] = _OpenPosition(
                identity=identity, contracts=cfg.contracts_per_trade,
                entry_ask=quote.ask, entry_mid=quote.mid, opened_at=minute)
            ladders[iid] = ExitLadder(
                entry_price=quote.ask, opened_at=minute,
                expiry=identity.expiry, occ_symbol=identity.occ_symbol, rules=r)
        pending_entry = []

        # 2. Entry decisions. Hard constraints, then ranking, then the live
        #    risk engine with the account recomputed for every candidate.
        allowed, _ = can_submit_order(minute)
        stride_ok = result.minutes_seen % cfg.entry_stride_minutes == 0
        room = cfg.max_concurrent_positions - len(book) - len(pending_entry)
        if allowed and stride_ok and room > 0 and not too_late_to_open(minute, r):
            eligible: list[tuple[float, int, ContractIdentity, MinuteQuote]] = []
            for quote in quotes:
                iid = quote.instrument_id
                seen.add(iid)
                identity = resolver.resolve(iid)
                if identity is None:
                    unresolved.add(iid)
                    continue                      # never a backtest row
                # Still held -- including a position whose exit is decided and
                # not yet filled, which stays in the book until it sells.
                if iid in book:
                    continue
                if not _eligible(quote, identity, now=minute, cfg=cfg):
                    continue
                eligible.append((quote.spread_fraction, iid, identity, quote))
            result.entry_candidates += len(eligible)
            # Cheapest friction first, which is the one ordering the live
            # ranker and this one agree on. Ties break on the id so a run is
            # reproducible.
            eligible.sort(key=lambda e: (e[0], e[1]))
            marks = marks_now(by_id)
            committed: dict[str, float] = {}
            committed_friction: dict[str, float] = {}
            taken: list[tuple[int, ContractIdentity, float]] = []
            for _frac, iid, identity, quote in eligible:
                if len(taken) >= room:
                    break
                oq = _recorded_quote(quote, identity)
                verdict = _risk_verdict(
                    _intent(oq, now=minute, cfg=cfg, rules=r),
                    RuleContext(account=account.account_state(
                                    minute, marks, committed=committed,
                                    committed_friction=committed_friction),
                                config=cfg.rule_config(), now=minute,
                                asof=market_date(minute)))
                if not verdict.allowed:
                    for code in verdict.reason_codes:
                        result.risk_refusals[code] = (
                            result.risk_refusals.get(code, 0) + 1)
                    continue
                committed[identity.occ_symbol] = (
                    quote.ask * 100.0 * cfg.contracts_per_trade)
                committed_friction[identity.occ_symbol] = (
                    (quote.spread or 0.0) * 100.0 * cfg.contracts_per_trade / 2.0)
                taken.append((iid, identity, quote.ask))
            pending_entry = taken
        else:
            for quote in quotes:
                seen.add(quote.instrument_id)
                if resolver.resolve(quote.instrument_id) is None:
                    unresolved.add(quote.instrument_id)

        last_minute = minute

    # 4. The session ends. The live bot flattens, so nothing may be carried.
    #    Anything still open is a position this replay could not close, and it
    #    is counted rather than marked at an invented price: booking a P&L for
    #    a sale that never happened is the one thing a replay must not do.
    #
    #    A position whose BUY filled on the last recorded minute is NOT closed
    #    here. Selling it would take its entry ask and its exit bid out of the
    #    same quote and report a zero-minute round trip, which contradicts the
    #    fill floor this module prints with every result. It is reported as
    #    never closed, which is what it is.
    #
    #    Flatten uses the last TWO-SIDED quote seen, not necessarily the
    #    recording's own last minute: a contract that goes one-sided (or drops
    #    out) for the final minute still had a real market a minute earlier,
    #    and _DATA_END_NOT_A_DECISION says it "is closed at the last minute it
    #    has a two-sided market on".
    #
    #    The one exception is the ladder's OWN decision taken on the
    #    recording's very last minute: `should_exit` runs on every open
    #    position every minute, including the last, so a STOP or TARGET
    #    decided there is left pending, unfilled, by the loop above. Flattening
    #    it at that same minute's quote would price the decision and the sale
    #    out of one bar -- the same-bar fill this module exists to prevent --
    #    so it is reported as never closed instead of filled off its own bar.
    for iid, pos in book.items():
        last = last_two_sided.get(iid)
        ladder = ladders.get(iid)
        decided_on_last_minute = (
            last is not None and last[0] == last_minute
            and ladder is not None and ladder.pending is not None)
        if decided_on_last_minute or last is None or last[0] <= pos.opened_at:
            result.unclosed += 1
            continue
        flat_minute, quote = last
        book_trade(pos, iid, quote, flat_minute, DATA_END,
                   "forced at the last two-sided minute; the live bot flattens")

    result.contracts_seen = len(seen)
    result.unresolved_contracts = len(unresolved)
    result.resolved_contracts = len(seen) - len(unresolved)
    return result


def replay_cached_sessions(
    resolver: SymbolResolver,
    *,
    directory: Path | str | None = None,
    config: ReplayConfig | None = None,
    rules: ExitRules | None = None,
    with_trend: bool = True,
) -> ReplaySummary:
    """Replay every full OPRA session on disk, one slice per session date.

    A session that raises is recorded and the run continues, because a research
    run that dies on its third file has measured nothing about the first two.
    """
    sessions = opra_sessions(directory)
    cfg = config or ReplayConfig.from_live_config()
    r = rules or ExitRules()
    closes = (load_underlying_closes(sessions.keys(), directory)
              if with_trend and sessions else {})
    summary = ReplaySummary()
    failed_days: list[dt.date] = []
    for day, sl in sessions.items():
        try:
            summary.sessions.append(replay_session(
                sl, resolver, config=cfg, rules=rules, spot_closes=closes))
        except Exception as exc:
            log.exception("replay: session %s failed", day)
            # CLAUDE.md rule 5: a degraded period is excluded, not a market
            # condition. A failed session's divergences are the RUN's own --
            # _divergences(cfg, r), not the shipped-default DIVERGENCES -- and
            # the day itself is left out of the count `summarise` publishes,
            # so a first-session failure cannot print the shipped thresholds
            # over a run configured with different ones, and cannot inflate
            # "N round trips over K recorded sessions" with a day that
            # contributed zero trips because it never ran.
            failed = SessionReplay(session_date=day, source=sl.path.name,
                                   divergences=_divergences(cfg, r),
                                   identity_provenance=resolver.provenance)
            failed.anomalies.append(f"{type(exc).__name__}: {exc}")
            summary.sessions.append(failed)
            failed_days.append(day)
    ok_days = tuple(sorted(d for d in sessions if d not in failed_days))
    summary.report = summarise(
        summary.trades, sessions=ok_days, config=cfg,
        unclosed=sum(s.unclosed for s in summary.sessions),
        failed_sessions=tuple(sorted(failed_days)))
    return summary


# ------------------------------------------------------------- the statistics
@dataclass(frozen=True, slots=True)
class MarginReport:
    """The answer, with its error bar -- or the reason there is no answer.

    Every inferential field is ``None`` unless **both** gates pass:

    * contract identity came from a vendor map, not a fixture, and
    * the sample reaches :data:`tbot.research.metrics.MIN_SAMPLE`.

    Counts and dollar totals are observations of what the replay did and are
    always populated. A win *rate*, a break-even, a margin and a Wilson bound
    are inferences about a population, and publishing one off fixture identity
    or off nine trades is how a number gets quoted a month later as though it
    meant something.
    """

    n_trades: int
    """Round trips the **exit ladder** closed. The denominator of every figure
    below."""

    wins: int
    losses: int
    total_pnl: float
    total_friction: float
    total_fees: float
    sessions: tuple[dt.date, ...]
    identity_provenance: str
    price_provenance: str
    published: bool
    reason: str
    divergences: tuple[str, ...] = DIVERGENCES
    config: dict[str, object] = field(default_factory=dict)
    exit_reasons: dict[str, int] = field(default_factory=dict)

    data_end_trades: int = 0
    """Positions the *recording* closed, by running out, not the exit ladder.

    Excluded from ``n_trades`` and from every statistic, and reported here
    instead. "The file ended" is not a decision the ladder made, so counting one
    as a win or a loss measures the length of a download. They are still shown,
    because a run that silently dropped them would be hiding trades it took.
    """

    data_end_pnl: float = 0.0
    """What those forced closes came to, kept apart from ``total_pnl``."""

    unclosed: int = 0
    """Positions the recording never closed at all -- not even by force.

    Neither a win, a loss nor a ``data_end`` close: the recording ran out
    before the position ever saw a fillable exit, so nothing is booked for it
    and no P&L is invented. Most likely the contract whose market went away,
    which is also the likeliest loser -- so a report that dropped this count
    silently would be the survivorship bias CLAUDE.md's data-honesty section
    warns about, flattering the published statistics by omission.
    """

    failed_sessions: tuple[dt.date, ...] = ()
    """Sessions :func:`replay_cached_sessions` could not replay at all.

    Excluded from :attr:`sessions` and from the sample -- CLAUDE.md rule 5:
    "periods when the system was degraded are excluded, an outage is not a
    market condition" -- and named here rather than silently folded into a
    count that would otherwise say a day contributed when it never ran.
    """

    win_rate: float | None = None
    win_rate_wilson_low: float | None = None
    win_rate_wilson_high: float | None = None
    avg_win: float | None = None
    avg_loss: float | None = None
    breakeven: float | None = None
    margin: float | None = None
    margin_standard_error: float | None = None

    def summary(self) -> str:
        head = (f"n={self.n_trades} ({self.wins}W/{self.losses}L) "
                f"pnl=${self.total_pnl:,.2f} "
                f"prices={self.price_provenance} identity={self.identity_provenance} "
                f"sessions={len(self.sessions)}")
        if self.failed_sessions:
            head += (f"\n{len(self.failed_sessions)} session(s) FAILED to "
                     f"replay and are excluded, not counted as a market "
                     f"condition: {', '.join(str(d) for d in self.failed_sessions)}")
        if self.data_end_trades:
            head += (f"\n{self.data_end_trades} data_end close(s) "
                     f"(${self.data_end_pnl:,.2f}) EXCLUDED: the recording ran "
                     f"out, which is not a decision the exit ladder made")
        if self.unclosed:
            head += (f"\n{self.unclosed} position(s) never closed at all: the "
                     f"recording ran out before any fillable exit")
        if not self.published:
            return f"{head}\nNO FINDING: {self.reason}"
        return (
            f"{head}\n"
            f"win rate {self.win_rate:.1%} "
            f"(Wilson 95% {self.win_rate_wilson_low:.1%}-"
            f"{self.win_rate_wilson_high:.1%})\n"
            f"avg win ${self.avg_win:,.2f}  avg loss ${self.avg_loss:,.2f}  "
            f"break-even {self.breakeven:.1%}\n"
            f"margin {self.margin:+.1f} points, standard error "
            f"{self.margin_standard_error:.1f} points (win-rate SE only; "
            f"break-even's own sampling error is not included) "
            f"({abs(self.margin) / self.margin_standard_error:.2f} SE from zero)"
        )


IDENTITY_TIERS: tuple[str, ...] = ("fixture", "bot_ledger", "vendor_map")
"""Contract-identity tiers, **weakest first**.

* ``fixture`` -- an identity this repository invented so the pipeline could be
  exercised. Nobody bought it, and no statistic is ever published off it.
* ``bot_ledger`` -- the OCC symbol the bot's own fill record and its own
  recorded option book agree on. Not a vendor's map and not a purchase: it is
  the contract this account actually traded, named by the account.
* ``vendor_map`` -- an instrument id resolved through a vendor's own definitions
  file.

An unrecognised tier ranks below every one of these, because a tier nobody
declared is not a tier anybody checked.
"""

PUBLISHABLE_IDENTITY: frozenset[str] = frozenset({"bot_ledger", "vendor_map"})
"""Identity tiers a win rate may be published off.

``fixture`` is absent deliberately and permanently. The OPRA replay runs on
fixture identity and its last line is "NO FINDING: contract identity is
'fixture', not 'vendor_map'"; that refusal is the feature, and widening this set
to make a run print numbers would be deleting it.

**This set was widened, and by the author who needed it to pass.** It held
``{'vendor_map'}`` until :mod:`tbot.research.option_book_replay` arrived, and
that is exactly the shape of change a reader should be suspicious of, so the
argument is written down rather than left in a diff: ``bot_ledger`` is the OCC
symbol the account's *own fill record* and its *own recorded book* agree on,
which is a stronger claim about what was traded than a vendor's definitions
file, not a weaker one. It is a widening towards the account's ground truth and
away from nothing. ``fixture`` did not move, and
``test_a_contract_identity_from_the_account_is_not_a_fixture_identity`` fails
the build if it ever does.
"""

PUBLISHABLE_PRICE: frozenset[str] = frozenset({"recorded", "recorded_delayed"})
"""Price tiers a win rate may be published off. The gate that was missing.

:func:`summarise` gated on identity tier and on the sample floor and **not** on
price tier, so a sample every one of whose windows was ``mixed_sources`` would
have come back ``published=True`` the moment it reached thirty trips. Nothing
was hidden -- the tier travels onto the report -- but "nothing is hidden" is
not the same as "nothing is published", and the hole became reachable the day
``bot_ledger`` joined :data:`PUBLISHABLE_IDENTITY`.

Out, deliberately:

* ``modelled`` -- a price nobody quoted. A win rate off modelled prices is a
  win rate off this project's own arithmetic.
* any tier not in :data:`_PRICE_TIERS`, which includes ``mixed_sources``: a
  window whose observations came from two providers. Each *snapshot* is one
  source and that is checked, but a statistic spanning two providers' books is
  the tier blend this repository has a rule against, and a tier nobody ranked
  is a tier nobody has justified a rank for.

``recorded_delayed`` is in: a real printed quote at a stamp behind the market is
still a price a venue published.
"""

_PRICE_TIERS: tuple[str, ...] = ("modelled", "recorded_delayed", "recorded")
"""Price tiers, weakest first. A ``mixed:`` prefix ranks below all of them.

``recorded_delayed`` is a quote this bot recorded off a fifteen-minute-delayed
feed: a real printed price, at a stamp fifteen minutes behind the market. It is
weaker than ``recorded`` (a real-time consolidated BBO) and stronger than
``modelled`` (a price nobody quoted).
"""


def _weakest(tiers: set[str], order: tuple[str, ...]) -> str:
    """The weakest tier present. Never an average, never a majority vote.

    Provenance travels with every result and tiers are never blended, so a set
    holding two tiers is reported at the worse of them. A tier the ladder does
    not name -- including any ``mixed:...`` label -- is weaker than every tier
    it does, because an unranked tier is one nobody has justified a rank for.
    """
    if not tiers:
        return "none"
    unranked = sorted(t for t in tiers if t not in order)
    if unranked:
        return unranked[0]
    return min(tiers, key=order.index)


@dataclass(frozen=True, slots=True)
class MarginArithmetic:
    """Win rate against break-even, with the error bar, for one set of round trips.

    **One computer, two presentations.** :func:`summarise` publishes this only
    when the identity tier and the sample floor both allow it;
    :mod:`tbot.research.option_book_replay` prints the same fields at n=11
    labelled INSUFFICIENT, because the task there is to show the arithmetic and
    say plainly that eleven observations cannot support an inference. Two
    call sites computing a break-even two ways is how a +7 point margin comes to
    be quoted with two different error bars.
    """

    n: int
    wins: int
    losses: int
    win_rate: float
    avg_win: float
    avg_loss: float
    breakeven: float
    margin: float                 # percentage points
    standard_error: float         # percentage points
    wilson_low: float
    wilson_high: float

    @property
    def sigma_from_zero(self) -> float | None:
        """How many standard errors the margin is from zero, or ``None``.

        ``None`` when the standard error is zero -- a sample with no losses or
        no wins cannot reach here, but a degenerate one would divide by it.
        """
        if self.standard_error <= 0.0:
            return None
        return abs(self.margin) / self.standard_error

    def describe(self, *, label: str = "") -> str:
        head = f"{label}: " if label else ""
        sigma = self.sigma_from_zero
        sigma_text = ("standard error undefined" if sigma is None
                      else f"{sigma:.2f} SE from zero")
        return (
            f"{head}n={self.n} ({self.wins}W/{self.losses}L) "
            f"win rate {self.win_rate:.1%} "
            f"(Wilson 95% {self.wilson_low:.1%}-{self.wilson_high:.1%})\n"
            f"avg win ${self.avg_win:,.2f}  avg loss ${self.avg_loss:,.2f}  "
            f"break-even {self.breakeven:.1%}\n"
            f"margin {self.margin:+.1f} points, standard error "
            f"{self.standard_error:.1f} points (win-rate SE only; break-even's "
            f"own sampling error is not included) ({sigma_text})")


def margin_arithmetic(pnls: Iterable[float]) -> tuple[MarginArithmetic | None, str]:
    """``(arithmetic, why_not)`` for a set of net round-trip P&Ls.

    Says nothing about whether the answer may be *published* -- that is
    :func:`summarise`'s job and it has two further gates. This is only the
    arithmetic, and it refuses in the two cases where there is none: a sample
    with no wins or no losses has no break-even, and a payoff whose average win
    does not cover its average loss is not broken even by any hit rate.

    A trade at exactly zero is a **loss**, which is the same convention
    :attr:`ReplayTrade.is_win` uses (``pnl > 0``): a round trip that gave back
    its whole premium in friction did not win.
    """
    values = list(pnls)
    n = len(values)
    wins = [p for p in values if p > 0]
    losses = [p for p in values if p <= 0]
    if not wins or not losses:
        return None, ("a break-even needs both a win and a loss; this sample "
                      f"has {len(wins)} wins and {len(losses)} losses")
    avg_win = sum(wins) / len(wins)
    avg_loss = sum(losses) / len(losses)
    breakeven = breakeven_win_rate(avg_win, avg_loss)
    if breakeven is None:
        return None, ("no win rate breaks this payoff even; the average win "
                      "does not cover the average loss at any hit rate")
    rate = len(wins) / n
    lo, hi = wilson_interval(len(wins), n)
    se = (rate * (1.0 - rate) / n) ** 0.5
    return MarginArithmetic(
        n=n, wins=len(wins), losses=len(losses), win_rate=rate,
        avg_win=avg_win, avg_loss=avg_loss, breakeven=breakeven,
        margin=(rate - breakeven) * 100.0, standard_error=se * 100.0,
        wilson_low=lo, wilson_high=hi), ""


def summarise(trades: list[ReplayTrade], *,
              sessions: tuple[dt.date, ...] = (),
              config: ReplayConfig | None = None,
              divergences: tuple[str, ...] | None = None,
              min_sample: int = MIN_SAMPLE,
              unclosed: int = 0,
              failed_sessions: tuple[dt.date, ...] = ()) -> MarginReport:
    """Turn a set of round trips into a report that refuses when it should.

    The margin is ``win_rate - breakeven`` in percentage points, and its
    standard error is the binomial one on the win rate. Reported together,
    always: a +7 point margin on sixteen trades is 0.5 standard errors from
    zero, and quoting the 7 without the 14 is the whole reason this project has
    a rule about point estimates.

    ``divergences`` overrides the OPRA-cache divergence list for a caller
    driving the same ladder over a different recording. Every such caller has
    its own places where it differs from live, and carrying this module's list
    onto a result it does not describe would be worse than carrying none: the
    reader of a divergence note is exactly the person who cannot check it
    against the code.

    ``unclosed`` and ``failed_sessions`` are observations, not inferences, and
    are carried onto :class:`MarginReport` whatever the identity and sample
    gates decide -- a run that publishes nothing still has to say what it
    could not close and what it could not even replay.
    """
    cfg = config or ReplayConfig.from_live_config()
    # "The recording ran out" is not an exit-ladder decision, so a data_end
    # close is not a win and not a loss. It is reported, in its own two fields,
    # and it is excluded from the win rate, the break-even and the margin --
    # otherwise the statistic partly measures how long the download was.
    ladder = [t for t in trades if t.exit_reason != DATA_END]
    forced = [t for t in trades if t.exit_reason == DATA_END]
    wins = [t for t in ladder if t.is_win]
    losses = [t for t in ladder if not t.is_win]
    n = len(ladder)
    # Never blended: a mixed set is reported at its weakest tier.
    identity = _weakest({t.identity_provenance for t in trades}, IDENTITY_TIERS)
    price = _weakest({t.price_provenance for t in trades}, _PRICE_TIERS)
    reasons: dict[str, int] = {}
    for t in trades:
        reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1

    base = MarginReport(
        n_trades=n, wins=len(wins), losses=len(losses),
        total_pnl=sum(t.pnl for t in ladder),
        total_friction=sum(t.friction for t in ladder),
        total_fees=sum(t.fees for t in ladder),
        sessions=sessions, identity_provenance=identity, price_provenance=price,
        published=False, reason="", config=cfg.as_dict(), exit_reasons=reasons,
        divergences=(_divergences(cfg) if divergences is None else divergences),
        data_end_trades=len(forced),
        data_end_pnl=sum(t.pnl for t in forced),
        unclosed=unclosed, failed_sessions=failed_sessions)

    if not trades:
        # Not an identity problem: there is no identity to judge. Reporting
        # "contract identity is 'none'" here sent an operator to buy a symbol
        # map when the real cause was zero candidates ever closing, and the
        # false cause was indistinguishable from the true one in the text.
        return replace(base, reason=(
            f"no round trips closed over {len(sessions)} session(s)"))
    if identity not in PUBLISHABLE_IDENTITY:
        return replace(base, reason=(
            f"contract identity is '{identity}', not one of "
            f"{sorted(PUBLISHABLE_IDENTITY)}. No statistic is published off an "
            f"identity nobody bought. See "
            f"tbot.research.opra_symbols.OPERATOR_REQUEST."))
    if price not in PUBLISHABLE_PRICE:
        return replace(base, reason=(
            f"price tier is '{price}', not one of {sorted(PUBLISHABLE_PRICE)}. "
            f"A tier nobody ranked is a tier nobody justified a rank for, and "
            f"a statistic spanning two providers' books is a blend. See "
            f"tbot.research.intraday_exit_replay.PUBLISHABLE_PRICE."))
    if n < min_sample:
        return replace(base, reason=(
            f"{n} round trips is below the sample floor of {min_sample}"))

    stats, why_not = margin_arithmetic([t.pnl for t in ladder])
    if stats is None:
        return replace(base, reason=why_not)
    return replace(
        base, published=True,
        reason=f"{n} round trips over {len(sessions)} recorded sessions",
        win_rate=stats.win_rate, win_rate_wilson_low=stats.wilson_low,
        win_rate_wilson_high=stats.wilson_high,
        avg_win=stats.avg_win, avg_loss=stats.avg_loss,
        breakeven=stats.breakeven, margin=stats.margin,
        margin_standard_error=stats.standard_error)


# ------------------------------------------------ the identity-free measurement
@dataclass(frozen=True, slots=True)
class BreakEvenFloor:
    """What win rate the exit ladder's design needs, from recorded prices alone.

    A win pays ``target_fraction*P - half_spread - fees`` and a loss costs
    ``stop_fraction*P + fees`` for premium ``P`` and the fill's own half-spread
    and fees, so the break-even win rate is ``loss / (win + loss)``. Both terms
    are prices, so **this needs no contract identity at all** -- it is the one
    thing the cached quotes can answer today, and it bounds the question the
    replay cannot yet reach: whatever the exit edge is, it has to beat this.

    ``target_fraction`` and ``stop_fraction`` are the running
    :class:`~tbot.risk.exits.ExitRules`', not a literal ``0.5``. The entry
    spread is already inside ``P`` (the ask), so only the EXIT half-spread is
    an extra cost on the way out -- charging the whole round-trip spread on
    both the win and the loss side double-counted the entry half and
    overstated the hurdle a run at the shipped 0.5/0.5 geometry needs to clear.
    """

    session_date: dt.date
    source: str
    minutes: int
    contract_minutes: int
    eligible_contract_minutes: int
    distinct_eligible_contracts: int
    p10: float | None
    p50: float | None
    p90: float | None
    worst: float | None
    affordable_contract_minutes: int = 0
    """Two-sided, sized, affordable contract-minutes, **before** the spread cap.

    The denominator for the giveback below. It is a wider set than the eligible
    one on purpose: the question "what does a mid-to-mid replay hand back" is
    about the book an unfiltered replay would trade, not about the contracts
    that survive ``max_spread_fraction``.
    """

    affordable_spread_p50: float | None = None
    """Median bid-ask as a fraction of mid over that affordable book.

    **This is the measurement behind the mid-to-mid claim.** A replay that
    filled both ends at the mid would hand back one whole bid-ask per round
    trip, so this fraction is exactly what it would give itself. It is measured
    and printed rather than recalled: the figure quoted in this module's
    docstring before the review -- "a median 14% of mid" -- appeared in prose
    with nothing on disk behind it.
    """

    eligible_spread_p50: float | None = None
    """The same median over the universe this replay actually ranks.

    Much tighter than the affordable book, because ``max_spread_fraction``
    removes the wide end. Both are reported: the first says what an unfiltered
    mid-to-mid replay would manufacture, the second what this one would.
    """

    def describe(self) -> str:
        if self.p50 is None:
            return (f"{self.session_date}: no contract-minute cleared the hard "
                    f"constraints")
        give = ""
        if self.affordable_spread_p50 is not None:
            give = (f"; mid-to-mid giveback: median bid-ask "
                    f"{self.affordable_spread_p50:.1%} of mid over "
                    f"{self.affordable_contract_minutes:,} affordable "
                    f"contract-minutes, {self.eligible_spread_p50:.1%} over the "
                    f"eligible ones")
        return (f"{self.session_date}: {self.eligible_contract_minutes:,} of "
                f"{self.contract_minutes:,} contract-minutes eligible "
                f"({self.distinct_eligible_contracts} contracts); designed "
                f"break-even p10 {self.p10:.1%} p50 {self.p50:.1%} "
                f"p90 {self.p90:.1%} worst {self.worst:.1%}{give}")


def _nearest_rank(values: list[float], p: float) -> float | None:
    """Percentile by nearest rank, the convention every measured table here uses.

    ``values`` must already be sorted.
    """
    n = len(values)
    return values[min(n - 1, max(0, round(p * n) - 1))] if n else None


def measure_break_even_floor(session: CachedSlice, *,
                             config: ReplayConfig | None = None,
                             rules: ExitRules | None = None,
                             ) -> BreakEvenFloor:
    """Measure the ladder's own break-even over every price-eligible minute.

    Eligible means :func:`_price_eligible` -- the *same* predicate the replay
    ranks on, not a second copy of the premium and spread tests. The second
    copy is what this function used to hold, and it had already drifted: it
    omitted the displayed-size checks, so a contract-minute quoting a bid and an
    ask with **zero size on both sides** was counted into a table describing a
    two-sided, sized universe. On the three cached sessions the two universes
    turn out identical to the row, so no published figure moves; the parenthetical
    describing them did not match the code, which is the defect.

    The break-even itself used to be a literal ``0.5 + (full_spread + fees) /
    premium``, charging the WHOLE round-trip spread on both the win and the
    loss side. The ladder buys at the ask (``P``, so the entry half-spread is
    already inside it), targets on the mid and stops on the bid -- see
    :func:`tbot.risk.exits.should_exit` -- so only the EXIT half-spread is an
    extra cost, and it belongs on the loss side once, not on both. ``rules``
    is the same :class:`~tbot.risk.exits.ExitRules` the replay drives the
    ladder with, so a run configured away from the 0.5/0.5 shipped geometry
    measures its OWN hurdle rather than a hard-coded one.
    """
    cfg = config or ReplayConfig.from_live_config()
    r = rules or ExitRules()
    values: list[float] = []
    eligible_spreads: list[float] = []
    affordable_spreads: list[float] = []
    contracts: set[int] = set()
    minutes = 0
    rows = 0
    sched = schedule_for(session.session_date)
    n_contracts = cfg.contracts_per_trade
    for _minute, quotes in iter_minutes(session.path):
        minutes += 1
        for q in quotes:
            rows += 1
            mid, frac, ask = q.mid, q.spread_fraction, q.ask
            if mid is None or frac is None or ask is None:
                continue
            # The affordable book: what an unfiltered replay would have to
            # trade, and therefore what a mid-to-mid fill would hand back.
            if (ask * 100.0 * n_contracts <= cfg.max_cost_per_contract
                    and q.ask_size is not None and q.ask_size >= n_contracts
                    and q.bid_size is not None and q.bid_size >= n_contracts):
                affordable_spreads.append(frac)
            if not _price_eligible(q, cfg):
                continue
            eligible_spreads.append(frac)
            premium = ask * 100.0 * n_contracts
            half_spread = (q.spread or 0.0) * 100.0 * n_contracts / 2.0
            fees = (sched.buy_fees(n_contracts)
                    + sched.sell_fees(n_contracts, premium))
            win = r.target_fraction * premium - half_spread - fees
            loss = r.stop_fraction * premium + fees
            if win + loss <= 0.0:
                # Degenerate: fees alone exceed what the geometry pays out.
                # No hit rate breaks this even, so it is not a measurement.
                continue
            values.append(loss / (win + loss))
            contracts.add(q.instrument_id)
    values.sort()
    eligible_spreads.sort()
    affordable_spreads.sort()

    return BreakEvenFloor(
        session_date=session.session_date, source=session.path.name,
        minutes=minutes, contract_minutes=rows,
        eligible_contract_minutes=len(values),
        distinct_eligible_contracts=len(contracts),
        p10=_nearest_rank(values, 0.10), p50=_nearest_rank(values, 0.50),
        p90=_nearest_rank(values, 0.90),
        worst=values[-1] if values else None,
        affordable_contract_minutes=len(affordable_spreads),
        affordable_spread_p50=_nearest_rank(affordable_spreads, 0.50),
        eligible_spread_p50=_nearest_rank(eligible_spreads, 0.50))


# ------------------------------------------- how quiet the sample days were
@dataclass(frozen=True, slots=True)
class SessionCalm:
    """One replayed session's own volatility, ranked against its recent history.

    A result measured on three days says nothing until you know what kind of
    days they were. This is that qualification, measured from the ohlcv-1m
    underlying slices already on disk rather than recalled: the regular-hours
    high-low range as a fraction of the open, and where that sits among the
    last ``window`` sessions the recording can see.

    ``percentile`` is the share of the comparison window with a **strictly
    smaller** range, in percent. 6 means five of every hundred recent sessions
    were quieter and ninety-four were busier.
    """

    session_date: dt.date
    intraday_range: float | None
    open_to_close: float | None
    percentile: float | None
    window: int
    window_from: dt.date | None = None
    window_to: dt.date | None = None

    def describe(self) -> str:
        if self.intraday_range is None:
            return (f"{self.session_date}: no regular-hours underlying bars on "
                    f"this disk; how quiet the day was is NOT measured")
        rank = ("not ranked: fewer comparison sessions than asked for"
                if self.percentile is None
                else (f"{self.percentile:.0f}th percentile of {self.window} "
                      f"sessions {self.window_from}..{self.window_to}"))
        return (f"{self.session_date}: intraday range "
                f"{self.intraday_range:.2%} of the open, open-to-close "
                f"{self.open_to_close:+.2%} -- {rank}")


def measure_session_calm(dates: Iterable[dt.date],
                         directory: Path | str | None = None,
                         *, window: int = 501,
                         ) -> dict[dt.date, SessionCalm]:
    """Rank each replayed session's range against the recent underlying history.

    **Regular hours come from the exchange calendar**, session by session, not
    from a hard-coded 09:30-16:00. These files start at 08:00 UTC -- four hours
    before the open -- so a pre-market print would widen a day's range against
    a window measured only in the session, and 2026 has two 13:00 closes whose
    ranges would otherwise be compared against full days on the same footing.

    Returns one :class:`SessionCalm` per requested date. A date with no
    regular-hours bars on this disk gets ``None`` for every figure rather than a
    guess: this is a qualification on a result, and a qualification invented is
    worse than one absent.
    """
    wanted = set(dates)
    if not wanted:
        return {}
    days: dict[dt.date, dict] = {}
    bounds: dict[dt.date, object] = {}
    for sl in underlying_slices(directory):
        for bar in iter_underlying_bars(sl.path):
            if bar.high is None or bar.low is None or bar.close is None:
                continue
            at = bar.minute_open
            day = market_date(at)
            if day not in bounds:
                bounds[day] = session_for(day)
            session = bounds[day]
            # Half-open [open, close), the same window can_submit_order uses.
            if session is None or not session.contains(at.astimezone(ET)):
                continue
            d = days.get(day)
            if d is None:
                days[day] = {"hi": bar.high, "lo": bar.low, "open": bar.open,
                             "close": bar.close, "first": at, "last": at}
                continue
            d["hi"] = max(d["hi"], bar.high)
            d["lo"] = min(d["lo"], bar.low)
            if at < d["first"]:
                d["first"], d["open"] = at, bar.open
            if at > d["last"]:
                d["last"], d["close"] = at, bar.close

    ranked = sorted(d for d, v in days.items()
                    if v["open"] is not None and v["open"] > 0)
    ranges = {d: (days[d]["hi"] - days[d]["lo"]) / days[d]["open"]
              for d in ranked}
    out: dict[dt.date, SessionCalm] = {}
    for day in sorted(wanted):
        if day not in ranges:
            out[day] = SessionCalm(session_date=day, intraday_range=None,
                                   open_to_close=None, percentile=None,
                                   window=window)
            continue
        # The window ends at the session being ranked, never after it: ranking
        # a day against days that came later would be the same leak the
        # point-in-time rule exists to stop.
        history = [d for d in ranked if d <= day][-window:]
        v = days[day]
        pct = None
        if len(history) >= window:
            below = sum(1 for d in history if ranges[d] < ranges[day])
            pct = 100.0 * below / len(history)
        out[day] = SessionCalm(
            session_date=day, intraday_range=ranges[day],
            open_to_close=(v["close"] - v["open"]) / v["open"],
            percentile=pct, window=window,
            window_from=history[0] if history else None,
            window_to=history[-1] if history else None)
    return out
