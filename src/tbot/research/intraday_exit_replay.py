"""Replay the live exit ladder, minute by minute, on recorded option quotes.

**The question.** The only thing this bot has ever earned money from is the
*shape* of its exits: winners are let run to a target and losers are cut by a
ratcheting stop, so the average win is several times the average loss and a win
rate well under half still clears break-even. Whether that shape is real or a
lucky run of eleven round trips is the question, and the live route to an answer
is months away.

**Why the existing backtest cannot answer it.**
:mod:`tbot.research.option_backtest` runs on *daily* bars and *modelled* option
prices. Every live exit so far fired intraday -- 1, 1, 5, 9, 18, 22, 25, 41, 67,
121 and 121 minutes -- and a daily bar cannot see a stop move at 10:57. A
modelled price cannot test an exit whose whole subject is the spread it is
realised across.

**What this module does instead.** It streams the recorded OPRA consolidated BBO
already on disk, one minute at a time, and hands each held position to
:func:`tbot.risk.exits.should_exit` -- the live function, imported, not
re-implemented. A re-implementation would only ever test the re-implementation;
this module's whole claim is that the decision being measured is the decision
the bot takes.

**Four properties that decide whether the answer means anything.**

*Buy at the ask, sell at the bid.* A mid-to-mid replay manufactures exactly the
margin under test: it hands back the full round-trip spread, which on the
affordable TSLA book is a median 14% of mid and is the single largest cost this
strategy has. Every entry here is filled at the ask and every exit at the bid.

*Signal on a minute's close, fill on the next minute.* A decision taken on the
BBO at 10:57:00 is filled on the BBO at 10:58:00. Same-bar fills are the most
common way a backtest invents an edge, and they would be especially flattering
here because the exits are triggered by the very prices they would fill at.

*Hard constraints before ranking, never after.* Affordability, the premium
floor, the spread cap and the tenor floor are applied to the universe **first**
and the survivors are ranked. Filtering after ranking put contracts the account
could never afford at the top of every live list for a full session.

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
* *Three sessions is a small, correlated sample.* 2026-09-11, 09-15 and 09-16
  are three draws from one fortnight of one underlying. Trades inside one
  session share its regime almost completely, so the effective sample is much
  nearer three than the trade count.
* *Contract identity is not on this disk.* See :mod:`tbot.research.opra_symbols`.
  Without it :func:`summarise` publishes no statistic at all.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from tbot.broker.fees import schedule_for
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.market_calendar import can_submit_order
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
    ExitRules,
    SpotTrail,
    sellable_mark,
    should_exit,
    too_late_to_open,
)
from tbot.risk.rules import passes_liquidity

log = logging.getLogger(__name__)

__all__ = [
    "BreakEvenFloor",
    "MarginReport",
    "ReplayConfig",
    "ReplaySummary",
    "ReplayTrade",
    "SessionReplay",
    "load_underlying_closes",
    "measure_break_even_floor",
    "replay_cached_sessions",
    "replay_session",
    "summarise",
]

MINUTE = dt.timedelta(minutes=1)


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
    tenor_floor: int = 1                 # R18: never buy an option expiring today
    contracts_per_trade: int = 1
    entry_stride_minutes: int = 1
    profile: str = "unknown"

    @classmethod
    def from_live_config(cls, config: Mapping[str, object] | None = None
                         ) -> ReplayConfig:
        cfg = dict(load_config() if config is None else config)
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
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "max_cost_per_contract": self.max_cost_per_contract,
            "min_premium": self.min_premium,
            "max_spread_fraction": self.max_spread_fraction,
            "min_open_interest": self.min_open_interest,
            "max_concurrent_positions": self.max_concurrent_positions,
            "max_dte": self.max_dte,
            "tenor_floor": self.tenor_floor,
            "contracts_per_trade": self.contracts_per_trade,
            "entry_stride_minutes": self.entry_stride_minutes,
            "profile": self.profile,
        }


# ------------------------------------------------------- what the run produced
@dataclass(frozen=True, slots=True)
class ReplayTrade:
    """One completed round trip, priced the way a venue would have priced it."""

    occ_symbol: str
    instrument_id: int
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
                f"{self.unclosed} never closed")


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


@dataclass(frozen=True, slots=True)
class _Shim:
    """The two fields :func:`passes_liquidity` reads off a quote, plus the one
    this recording cannot supply.

    ``open_interest`` is set to the configured floor, and that substitution is
    the single place this module neutralises a live check it cannot evaluate.
    It is done here, in one named object, rather than by copying the premium and
    spread tests out of ``passes_liquidity`` -- two copies of the liquidity
    predicate is the drift ``passes_liquidity`` exists to prevent, and it has
    already caused a proposer to rank contracts R3 then rejected every cycle.

    The substitution is never silent: :data:`_NO_OPEN_INTEREST` is added to
    every :attr:`SessionReplay.divergences` and says what it widens.
    """

    mid: float
    spread_fraction: float
    open_interest: float


_NO_OPEN_INTEREST = (
    "R3's open-interest floor is NOT applied: cbbo-1m publishes no open "
    "interest. The replay's universe is therefore wider than the live bot's and "
    "admits contracts R3 would refuse.")
_NO_THESIS = (
    "Entry is neutral by construction. The live ranker scores a news/chart/desk "
    "thesis that does not exist in a quote file, so every contract clearing the "
    "hard constraints is a candidate, ranked by cheapest friction. This measures "
    "the exit ladder on an UNSELECTED entry, not the live system.")
_NO_DELTA_BAND = (
    "R4's delta band (0.08-0.65) is NOT applied: cbbo-1m publishes no greeks "
    "and computing one would be a modelled number inside a recorded snapshot.")
_NO_THETA = (
    "theta=None is passed to should_exit on every position, because cbbo-1m "
    "publishes none. The live rules then charge assumed_daily_decay (118.8%/day, "
    "the measured worst case), and that charge does not depend on the contract "
    "at all: spent = 1.188 * held_hours / 6.5 reaches the 20% budget at 65.7 "
    "trading minutes for EVERY position. Measured over the three cached "
    "sessions with fixture identity, THETA closed 61 of 104 round trips and the "
    "median hold was 67 minutes, so the 2.0h clock and the 4.0h ceiling could "
    "not bind and the target/stop geometry was reached by only 27 of 104. "
    "Answering the geometry question needs a theta, which needs identity.")
_NO_STALE_BOOK = (
    "These are real-time consolidated quotes. The live exit path decides on a "
    "book measured at 900 seconds old, a handicap this replay does not carry, so "
    "every result here is optimistic relative to live by whatever that is worth.")
_NO_EVENT_KINK = (
    "The event-premium kink filter and R10's earnings guard are NOT applied: "
    "both need an implied-volatility term structure this recording does not "
    "carry.")
_FILL_FLOOR = (
    "A decision on minute T is filled on minute T+1, so the shortest possible "
    "round trip here is two minutes. Live has produced round trips of 0.9 "
    "minutes, so this replay is marginally more conservative than live on hold "
    "length, never less.")

DIVERGENCES: tuple[str, ...] = (
    _NO_THESIS, _NO_OPEN_INTEREST, _NO_DELTA_BAND, _NO_THETA, _NO_EVENT_KINK,
    _NO_STALE_BOOK, _FILL_FLOOR,
)
"""Every place this replay knowingly differs from the live path.

Carried on every :class:`SessionReplay` and printed with every result. A replay
that quietly differed would be answering a question nobody asked.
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


def _eligible(quote: MinuteQuote, identity: ContractIdentity, *,
              now: dt.datetime, cfg: ReplayConfig) -> bool:
    """Every hard constraint, applied **before** anything is ranked."""
    mid, frac = quote.mid, quote.spread_fraction
    if mid is None or frac is None or quote.ask is None:
        return False
    # Affordability first: rank only what the account could buy.
    if quote.ask * 100.0 * cfg.contracts_per_trade > cfg.max_cost_per_contract:
        return False
    # The displayed size has to cover the order. Absent size is not zero and is
    # not permission either: a side with no published size is not sized for.
    if quote.ask_size is None or quote.ask_size < cfg.contracts_per_trade:
        return False
    if quote.bid_size is None or quote.bid_size < cfg.contracts_per_trade:
        return False
    # The live predicate, on the two terms this recording can supply.
    if not passes_liquidity(
            _Shim(mid=mid, spread_fraction=frac,
                  open_interest=float(cfg.min_open_interest)),
            {"min_premium": cfg.min_premium,
             "max_spread_fraction": cfg.max_spread_fraction,
             "min_open_interest": cfg.min_open_interest}):
        return False
    dte = (identity.expiry - market_date(now)).days
    return cfg.tenor_floor <= dte <= cfg.max_dte


def _fees(trade_date: dt.date, contracts: int, exit_price: float) -> float:
    """Round-trip fees from the live schedule, not a constant.

    The buy side is $0.0575 a contract on every schedule in force since April
    2026 -- $0.025 OCC plus $0.0125 ORF plus the $0.0200 the one measured
    account was actually charged beyond them. The old $0.0375 omitted that last
    term and understated the bill by a third.
    ``test_fees_are_the_measured_rate_not_the_old_one`` pins it.
    """
    sched = schedule_for(trade_date)
    return (sched.buy_fees(contracts)
            + sched.sell_fees(contracts, exit_price * 100.0 * contracts))


# ------------------------------------------------------------------ the loop
def replay_session(
    session: CachedSlice,
    resolver: SymbolResolver,
    *,
    config: ReplayConfig | None = None,
    rules: ExitRules | None = None,
    spot_closes: Mapping[dt.datetime, float] | None = None,
) -> SessionReplay:
    """Replay one recorded session through the live exit ladder.

    The cycle is, in this order and for the reason the engine runs it this way:
    fill what was decided last minute, then take this minute's exit decisions,
    then take this minute's entry decisions. Exits before entries, so a position
    opened inside the flatten window is never opened at all.
    """
    cfg = config or ReplayConfig.from_live_config()
    r = rules or ExitRules()
    result = SessionReplay(session_date=session.session_date,
                           source=session.path.name,
                           divergences=DIVERGENCES,
                           identity_provenance=resolver.provenance)
    trail = SpotTrail()
    closes = spot_closes or {}

    book: dict[int, _OpenPosition] = {}
    pending_entry: list[tuple[int, ContractIdentity]] = []
    pending_exit: dict[int, tuple[str, str]] = {}
    seen: set[int] = set()
    unresolved: set[int] = set()
    last_minute: dt.datetime | None = None
    last_quotes: dict[int, MinuteQuote] = {}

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
        last_quotes = by_id

        if (spot := closes.get(minute)) is not None:
            trail.note(spot, minute)

        # 1. Fill what last minute decided. Sells at the bid, buys at the ask.
        for iid, (reason, detail) in list(pending_exit.items()):
            pos = book.get(iid)
            quote = by_id.get(iid)
            if pos is None:
                pending_exit.pop(iid, None)
                continue
            if quote is None or quote.bid is None or quote.mid is None:
                # Live records this as "no quote to sell against" and tries
                # again next cycle. It does not book a fill that did not happen.
                result.unfilled_exit_minutes += 1
                continue
            pending_exit.pop(iid, None)
            book.pop(iid, None)
            fees = _fees(market_date(minute), pos.contracts, quote.bid)
            trade = ReplayTrade(
                occ_symbol=pos.identity.occ_symbol, instrument_id=iid,
                contracts=pos.contracts, opened_at=pos.opened_at,
                closed_at=minute, entry_ask=pos.entry_ask,
                entry_mid=pos.entry_mid, exit_bid=quote.bid,
                exit_mid=quote.mid, exit_reason=reason, exit_detail=detail,
                fees=fees, identity_provenance=pos.identity.provenance)
            result.trades.append(trade)
            result.exit_reasons[reason] = result.exit_reasons.get(reason, 0) + 1

        for iid, identity in pending_entry:
            quote = by_id.get(iid)
            if quote is None or quote.ask is None or quote.mid is None:
                continue                         # the market moved away; no fill
            if quote.ask * 100.0 * cfg.contracts_per_trade > cfg.max_cost_per_contract:
                continue                         # no longer affordable at the fill
            if len(book) >= cfg.max_concurrent_positions or iid in book:
                continue
            book[iid] = _OpenPosition(
                identity=identity, contracts=cfg.contracts_per_trade,
                entry_ask=quote.ask, entry_mid=quote.mid, opened_at=minute)
        pending_entry = []

        # 2. Exit decisions, on positions that were already open when this
        #    minute began. A position filled *this* minute is not managed until
        #    the next one, which is what the live loop does and what keeps the
        #    trigger off the bar it filled on.
        trend = trail.trend(minute)
        for iid, pos in list(book.items()):
            if pos.opened_at >= minute or iid in pending_exit:
                continue
            quote = by_id.get(iid)
            mark = quote.mid if quote is not None else None
            decision = should_exit(
                now=minute,
                entry_price=pos.entry_ask,
                mark=mark,
                sellable=sellable_mark(mark, quote),
                opened_at=pos.opened_at,
                expiry=pos.identity.expiry,
                theta=None,                       # cbbo-1m carries no greeks
                occ_symbol=pos.identity.occ_symbol,
                trend=trend,
                rules=r,
            )
            if decision.should_close:
                pending_exit[iid] = (str(decision.reason), decision.detail)

        # 3. Entry decisions. Hard constraints first, then ranking.
        allowed, _ = can_submit_order(minute)
        stride_ok = result.minutes_seen % cfg.entry_stride_minutes == 0
        room = cfg.max_concurrent_positions - len(book) - len(pending_entry)
        if allowed and stride_ok and room > 0 and not too_late_to_open(minute, r):
            eligible: list[tuple[float, int, ContractIdentity]] = []
            for quote in quotes:
                iid = quote.instrument_id
                seen.add(iid)
                identity = resolver.resolve(iid)
                if identity is None:
                    unresolved.add(iid)
                    continue                      # never a backtest row
                if iid in book or iid in pending_exit:
                    continue
                if not _eligible(quote, identity, now=minute, cfg=cfg):
                    continue
                eligible.append((quote.spread_fraction, iid, identity))
            result.entry_candidates += len(eligible)
            # Cheapest friction first, which is the one ordering the live
            # ranker and this one agree on. Ties break on the id so a run is
            # reproducible.
            eligible.sort(key=lambda e: (e[0], e[1]))
            pending_entry = [(iid, ident) for _, iid, ident in eligible[:room]]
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
    for iid, pos in book.items():
        quote = last_quotes.get(iid)
        if quote is not None and quote.bid is not None and quote.mid is not None:
            fees = _fees(market_date(last_minute or pos.opened_at), pos.contracts,
                         quote.bid)
            result.trades.append(ReplayTrade(
                occ_symbol=pos.identity.occ_symbol, instrument_id=iid,
                contracts=pos.contracts, opened_at=pos.opened_at,
                closed_at=last_minute or pos.opened_at, entry_ask=pos.entry_ask,
                entry_mid=pos.entry_mid, exit_bid=quote.bid, exit_mid=quote.mid,
                exit_reason="data_end", exit_detail="forced at the last recorded "
                                                    "minute; the live bot flattens",
                fees=fees, identity_provenance=pos.identity.provenance))
            result.exit_reasons["data_end"] = result.exit_reasons.get("data_end", 0) + 1
        else:
            result.unclosed += 1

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
    closes = (load_underlying_closes(sessions.keys(), directory)
              if with_trend and sessions else {})
    summary = ReplaySummary()
    for day, sl in sessions.items():
        try:
            summary.sessions.append(replay_session(
                sl, resolver, config=cfg, rules=rules, spot_closes=closes))
        except Exception as exc:
            log.exception("replay: session %s failed", day)
            failed = SessionReplay(session_date=day, source=sl.path.name,
                                   divergences=DIVERGENCES,
                                   identity_provenance=resolver.provenance)
            failed.anomalies.append(f"{type(exc).__name__}: {exc}")
            summary.sessions.append(failed)
    summary.report = summarise(summary.trades,
                               sessions=tuple(sorted(sessions)),
                               config=cfg)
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
            f"{self.margin_standard_error:.1f} points "
            f"({abs(self.margin) / self.margin_standard_error:.2f} SE from zero)"
        )


def summarise(trades: list[ReplayTrade], *,
              sessions: tuple[dt.date, ...] = (),
              config: ReplayConfig | None = None,
              min_sample: int = MIN_SAMPLE) -> MarginReport:
    """Turn a set of round trips into a report that refuses when it should.

    The margin is ``win_rate - breakeven`` in percentage points, and its
    standard error is the binomial one on the win rate. Reported together,
    always: a +7 point margin on sixteen trades is 0.5 standard errors from
    zero, and quoting the 7 without the 14 is the whole reason this project has
    a rule about point estimates.
    """
    cfg = config or ReplayConfig.from_live_config()
    wins = [t for t in trades if t.is_win]
    losses = [t for t in trades if not t.is_win]
    n = len(trades)
    identity_tiers = {t.identity_provenance for t in trades}
    price_tiers = {t.price_provenance for t in trades}
    # Never blended: a mixed set is reported at its weakest tier.
    identity = ("none" if not identity_tiers
                else ("fixture" if "fixture" in identity_tiers
                      else sorted(identity_tiers)[0]))
    price = ("none" if not price_tiers
             else ("modelled" if "modelled" in price_tiers
                   else sorted(price_tiers)[0]))
    reasons: dict[str, int] = {}
    for t in trades:
        reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1

    base = MarginReport(
        n_trades=n, wins=len(wins), losses=len(losses),
        total_pnl=sum(t.pnl for t in trades),
        total_friction=sum(t.friction for t in trades),
        total_fees=sum(t.fees for t in trades),
        sessions=sessions, identity_provenance=identity, price_provenance=price,
        published=False, reason="", config=cfg.as_dict(), exit_reasons=reasons)

    if identity != "vendor_map":
        return replace(base, reason=(
            f"contract identity is '{identity}', not 'vendor_map'. No statistic "
            f"is published off an identity nobody bought. See "
            f"tbot.research.opra_symbols.OPERATOR_REQUEST."))
    if n < min_sample:
        return replace(base, reason=(
            f"{n} round trips is below the sample floor of {min_sample}"))
    if not wins or not losses:
        return replace(base, reason=(
            "a break-even needs both a win and a loss; this sample has "
            f"{len(wins)} wins and {len(losses)} losses"))

    avg_win = sum(t.pnl for t in wins) / len(wins)
    avg_loss = sum(t.pnl for t in losses) / len(losses)
    breakeven = breakeven_win_rate(avg_win, avg_loss)
    if breakeven is None:
        return replace(base, reason=(
            "no win rate breaks this payoff even; the average win does not "
            "cover the average loss at any hit rate"))
    rate = len(wins) / n
    lo, hi = wilson_interval(len(wins), n)
    se = (rate * (1.0 - rate) / n) ** 0.5
    return replace(
        base, published=True,
        reason=f"{n} round trips over {len(sessions)} recorded sessions",
        win_rate=rate, win_rate_wilson_low=lo, win_rate_wilson_high=hi,
        avg_win=avg_win, avg_loss=avg_loss, breakeven=breakeven,
        margin=(rate - breakeven) * 100.0,
        margin_standard_error=se * 100.0)


# ------------------------------------------------ the identity-free measurement
@dataclass(frozen=True, slots=True)
class BreakEvenFloor:
    """What win rate the exit ladder's design needs, from recorded prices alone.

    A win pays ``0.5P - c`` and a loss costs ``0.5P + c`` for premium ``P`` and
    round-trip friction ``c``, so the break-even win rate is exactly
    ``0.5 + c/P``. Both terms are prices, so **this needs no contract identity
    at all** -- it is the one thing the cached quotes can answer today, and it
    bounds the question the replay cannot yet reach: whatever the exit edge is,
    it has to beat this.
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

    def describe(self) -> str:
        if self.p50 is None:
            return (f"{self.session_date}: no contract-minute cleared the hard "
                    f"constraints")
        return (f"{self.session_date}: {self.eligible_contract_minutes:,} of "
                f"{self.contract_minutes:,} contract-minutes eligible "
                f"({self.distinct_eligible_contracts} contracts); designed "
                f"break-even p10 {self.p10:.1%} p50 {self.p50:.1%} "
                f"p90 {self.p90:.1%} worst {self.worst:.1%}")


def measure_break_even_floor(session: CachedSlice, *,
                             config: ReplayConfig | None = None
                             ) -> BreakEvenFloor:
    """Measure ``0.5 + c/P`` over every price-eligible contract-minute.

    Percentiles by nearest rank, which is the convention every other measured
    table in this repository uses.
    """
    cfg = config or ReplayConfig.from_live_config()
    values: list[float] = []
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
            if ask * 100.0 * cfg.contracts_per_trade > cfg.max_cost_per_contract:
                continue
            if mid < cfg.min_premium or frac > cfg.max_spread_fraction:
                continue
            premium = ask * 100.0 * n_contracts
            friction = (q.spread or 0.0) * 100.0 * n_contracts
            fees = (sched.buy_fees(n_contracts)
                    + sched.sell_fees(n_contracts, premium))
            values.append(0.5 + (friction + fees) / premium)
            contracts.add(q.instrument_id)
    values.sort()
    n = len(values)

    def at(p: float) -> float | None:
        return values[min(n - 1, max(0, round(p * n) - 1))] if n else None

    return BreakEvenFloor(
        session_date=session.session_date, source=session.path.name,
        minutes=minutes, contract_minutes=rows,
        eligible_contract_minutes=n, distinct_eligible_contracts=len(contracts),
        p10=at(0.10), p50=at(0.50), p90=at(0.90),
        worst=values[-1] if values else None)
