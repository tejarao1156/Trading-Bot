"""Cost-side alternatives to the single long option, as a read-only shadow ledger.

**Pure functions, no I/O, no order.** This module prices what the opening drive
*would have cost* had it bought something other than its $191 single: a
half-delta debit spread on the same pick, or a spread whose net debit fits the
same budget. It reads rows the bot already recorded and answers on paper, so
every real drive entry adds one paired observation with no market, venue or
risk-engine dependency. ``docs/audit/research/cost-side-alternatives.md``
sections 5.1 to 5.4 are the design; its verdict is *do not build spreads*, keep
the $191 single as the control and let this ledger reach the sample floor first.

**The four things (CLAUDE.md).**

* *Writer*: ``scripts/cost_alternatives_report.py``, run by hand once after the
  close. **Nothing schedules it.** There is no durable scheduler on this
  machine (the only launchd jobs are the bot and its morning restart), and none
  is invented here: that is an open item for the operator.
* *Reader*: none yet. The dashboard panel and the post-mortem section are a
  later group (they share ``web/api.py`` and the page with the exit-arms
  panel). Until that lands this file has a writer and no reader, which the
  repository's rule calls not-yet-a-feature; it is built in the order the board
  serialises the shared files, not forgotten.
* *Across a restart*: nothing is held in memory. ``cost_alternatives.json`` is a
  cache, recomputable from the ledger and the recorded book.
* *Venue*: Webull only. Every row carries ``venue='webull'`` and
  ``source='webull_chain'``; a row of any other source is rejected, never
  blended (:class:`ForeignSource`).

**What it deliberately does not do.**

* It does not copy the drive's rules. The pick is
  :func:`tbot.shadow_learning.compute.opening_drive.select_contract`, called on a
  ``ChainSnapshot`` rebuilt from the recorded rows, and the short leg's
  liquidity test is :func:`tbot.risk.rules.passes_liquidity`. A second copy of
  a rule is the defect this repository keeps paying for.
* It does not replicate the volatility surface's RICH-expiry skip (that needs
  the live surface). Every record says so.
* It never prices a combo as anything but *natural*: long at the ask, short at
  the bid, in and out. How much of that a real combo order would pay is the one
  unmeasured quantity (the research's ``phi``), so every spread carries the
  label ``natural, not measured`` and nothing here can say a spread is cheaper.
* It never fills a gap. An exit with no row inside 130 seconds of its time is
  *unpriced*, not priced from the next snapshot.
* It does not apply the promotion gates of section 5.5. It prints them.

**Imports.** No broker, engine, app or brokerage SDK is imported here. The only
engine-adjacent import is lazy and sits inside :func:`independent_windows`
(``tbot.learning.shadow`` carries the repository's one overlap sweep and pulls
the engine's *module* in with it; no engine object is built or called).
"""

from __future__ import annotations

import bisect
import datetime as dt
import math
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tbot.compute.contract_selection import DriveReading, lab_budget, select_contract
from tbot.compute.timeto import market_date
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.risk.exits import ExitRules
from tbot.risk.rules import passes_liquidity

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from tbot.research.option_book_replay import BookQuote

__all__ = [
    "COMBO_EXECUTION",
    "CONTROL_BUDGET_USD",
    "FEE_BUY_USD",
    "FEE_SELL_USD",
    "FRESH_QUOTE_S",
    "GATES",
    "GATE_SESSIONS",
    "GATE_WINDOWS",
    "HOLDS_MIN",
    "MAX_ROW_GAP_S",
    "PRICE_BASIS",
    "SCHEMA_VERSION",
    "SINGLE_EXECUTION",
    "SOURCE",
    "STRUCTURES",
    "VENUE",
    "ChainView",
    "DriveEntry",
    "ForeignSource",
    "HoldExit",
    "HoldWindow",
    "IvRatio",
    "Leg",
    "LegPrice",
    "LegSeries",
    "StructurePrice",
    "adapter_mismatches",
    "budget_matched_spread",
    "build_structures",
    "carry_decomposition",
    "chain_view",
    "daily_atm_iv",
    "direction_removed_carry",
    "direction_term_usd",
    "effective_budget",
    "entry_atm_iv",
    "entry_records",
    "half_delta_short",
    "headline",
    "hold_exit",
    "independent_windows",
    "iv_ratio",
    "leg_from_book",
    "option_quote",
    "pick_at_budget",
    "price_structure",
    "summarise",
    "to_option_quote",
]

SCHEMA_VERSION = 1

SOURCE = "webull_chain"
"""The only source read. Another tier's row is rejected, not blended."""

VENUE = "webull"

PRICE_BASIS = "recorded"
"""Every price here is a recorded bid or ask. Nothing is modelled, and anything
derived (carry, the decomposition) is labelled derived where it appears."""

COMBO_EXECUTION = "natural, not measured"
"""A spread is priced long-at-ask / short-at-bid in and long-at-bid /
short-at-ask out. What a real combo order would pay is unmeasured."""

SINGLE_EXECUTION = "single leg, natural (buy the ask, sell the bid)"

FEE_BUY_USD = 0.05
FEE_SELL_USD = 0.07
"""The ledger's own per-contract, per-leg fees (the paper venue's, measured):
$0.12 for a single round trip, $0.24 for a two-leg one."""

MAX_ROW_GAP_S = 130.0
"""A row older than this at the time asked for is not that time's quote. The
recorder's p90 cadence is 103-112 s; an exit with nothing inside it is unpriced."""

FRESH_QUOTE_S = 30.0
"""A leg whose own venue stamp was older than this when recorded is flagged and
kept out of the headline. Measured: delta 0.08 and up is within 30 s 99.5% of
the time; the 0.03-0.05 wing has a median of 128 s."""

CONTROL_BUDGET_USD = 191.0
"""The drive's per-contract budget under the 1 Oct approval (R2's 25% cap on the
float). The control the alternatives are measured against."""

HOLDS_MIN: tuple[int, ...] = (30, 60, 90, 120)

HALF_DELTA = 0.5

IV_SESSIONS = 5
"""Prior sessions of one source an implied-volatility level needs."""

MIN_IV_POINTS = 130
"""A third of a 390-minute session at one summary a minute. A day with fewer is
not a session level (stated, not measured)."""

STRUCTURES: tuple[str, ...] = ("single_191", "spread_on_191pick", "spread_budget_matched")

GATE_WINDOWS = MIN_INDEPENDENT
GATE_SESSIONS = 10

GATES: tuple[str, ...] = (
    "1. The candidate's move-to-pay at 60 and 120 minutes is at or below the $191 "
    "single's at natural prices, OR a measured combo execution shows phi at or below "
    "the break-even (0.35 / 0.43 / 0.55 at 30 / 60 / 120 minutes).",
    "2. The same sign on at least 80% of sessions.",
    "3. A positive paired difference in P&L per trade after the commission model of "
    "the venue it would run on.",
    "4. The prerequisites in section 3.9 are settled by the operator (R1 and account "
    "type; the adapter; the exits).",
)
"""Section 5.5, printed and never applied by this module."""

_UNBOUNDED = 1.0e12
_MAX_PICK_ITERATIONS = 400


class ForeignSource(ValueError):
    """A row from a source other than ``webull_chain``. Rejected, never blended."""


# ------------------------------------------------------------------ one row
def _num(value: object) -> float | None:
    """A finite float, or ``None``. A null and a NaN both mean unknown."""
    if value is None:
        return None
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _aware(ts: object, what: str) -> dt.datetime | None:
    if ts is None:
        return None
    if not isinstance(ts, dt.datetime):
        raise TypeError(f"{what} must be a datetime, got {type(ts).__name__}")
    if ts.tzinfo is None:
        raise ValueError(f"{what} {ts!r} is naive; a naive timestamp is an error, "
                         "not a default-to-UTC")
    return ts


@dataclass(frozen=True, slots=True)
class Leg:
    """One recorded contract at one recorded snapshot. Absent is ``None``."""

    occ_symbol: str
    root: str
    right: str
    strike: float
    expiry: dt.date
    source: str
    snapshot_key: str
    taken_at: dt.datetime
    """The snapshot's own stamp (``snapshot_ts``)."""

    ingest_ts: dt.datetime | None
    """When this machine received it: the only moment a decision may use it."""

    bid: float | None
    ask: float | None
    bid_size: float | None
    ask_size: float | None
    delta: float | None
    theta: float | None
    vega: float | None
    iv: float | None
    gamma: float | None
    open_interest: float | None
    underlying_last: float | None
    quote_age_s: float | None
    """The venue's own stamp on this contract, as an age at ingest. ``None``
    when unstamped; never 0.0."""

    @property
    def abs_delta(self) -> float | None:
        return None if self.delta is None else abs(self.delta)

    @property
    def two_sided(self) -> bool:
        return self.bid is not None and self.ask is not None and self.ask >= self.bid

    @property
    def mid(self) -> float | None:
        """Mid of a two-sided quote. A recorded zero bid is a real zero."""
        if not self.two_sided:
            return None
        return (self.bid + self.ask) / 2.0  # type: ignore[operator]


def leg_from_book(q: BookQuote, extra: Mapping[str, object] | None = None) -> Leg:
    """A recorded ``BookQuote`` (plus the columns it does not carry) as a :class:`Leg`.

    ``extra`` holds ``root``, ``open_interest``, ``iv``, ``gamma``, ``vega`` and
    ``underlying_last``: the selection fields ``BookQuote`` omits. A row of any
    source but :data:`SOURCE` raises :class:`ForeignSource`.
    """
    if q.source != SOURCE:
        raise ForeignSource(f"{q.occ_symbol}: source {q.source!r} is not {SOURCE!r}; "
                            "a row of another tier is rejected, never blended")
    extra = extra or {}
    root = extra.get("root")
    if not isinstance(root, str) or not root:
        root = q.occ_symbol[:-15]
    return Leg(
        occ_symbol=q.occ_symbol, root=root, right=q.right, strike=float(q.strike),
        expiry=q.expiry, source=q.source, snapshot_key=q.snapshot_key,
        taken_at=_aware(q.taken_at, "taken_at"),  # type: ignore[arg-type]
        ingest_ts=_aware(q.ingest_ts, "ingest_ts"),
        bid=_num(q.bid), ask=_num(q.ask),
        bid_size=_num(q.bid_size), ask_size=_num(q.ask_size),
        delta=_num(q.delta), theta=_num(q.theta),
        vega=_num(extra.get("vega")), iv=_num(extra.get("iv")),
        gamma=_num(extra.get("gamma")),
        open_interest=_num(extra.get("open_interest")),
        underlying_last=_num(extra.get("underlying_last")),
        quote_age_s=_num(q.quote_age_s),
    )


def option_quote(leg: Leg) -> OptionQuote:
    """The ``OptionQuote`` fields ``select_contract`` reads, from one recorded leg.

    Unknown stays unknown. A missing price, delta, open interest or volatility
    becomes NaN, which every comparison in the drive's filters refuses; a
    missing theta stays ``None``, which the drive's own decay test charges at
    the assumed rate and so refuses too. Nothing absent becomes a zero or an
    optimistic number.
    """
    nan = float("nan")

    def f(v: float | None) -> float:
        return nan if v is None else v

    return OptionQuote(
        occ_symbol=leg.occ_symbol, root=leg.root, expiry=leg.expiry, right=leg.right,
        strike=leg.strike, bid=f(leg.bid), ask=f(leg.ask),
        bid_size=leg.bid_size, ask_size=leg.ask_size,
        last=nan, volume=nan, open_interest=f(leg.open_interest),
        iv=f(leg.iv), delta=f(leg.delta), gamma=f(leg.gamma), theta=leg.theta,  # type: ignore[arg-type]
        vega=f(leg.vega),
        volume_known=False, open_interest_known=leg.open_interest is not None,
        iv_known=leg.iv is not None, vega_known=leg.vega is not None,
    )


def to_option_quote(q: BookQuote, extra: Mapping[str, object] | None = None) -> OptionQuote:
    """The adapter the design asks for: ``BookQuote`` to the ``OptionQuote`` the drive reads."""
    return option_quote(leg_from_book(q, extra))


def adapter_mismatches(q: BookQuote, extra: Mapping[str, object] | None = None) -> list[str]:
    """Every field the drive reads that :func:`to_option_quote` did not carry over faithfully.

    The check design asks for ("check parity before trusting it"), made against the
    **raw recorded row**, not against a second run of the same adapter: a comparison of
    the adapter with itself is true whatever the adapter does. A recorded number must
    arrive unchanged; a number the row did not record must arrive as unknown (NaN, or
    ``None`` for theta and the book sizes), never as zero or as a figure. Empty means the
    quote the pick reads is the quote that was recorded.
    """
    extra = extra or {}
    got = to_option_quote(q, extra)
    bad: list[str] = []
    for name, want, unknown_is_none in (
            ("bid", q.bid, False), ("ask", q.ask, False), ("delta", q.delta, False),
            ("bid_size", q.bid_size, True), ("ask_size", q.ask_size, True),
            ("theta", q.theta, True), ("iv", extra.get("iv"), False),
            ("gamma", extra.get("gamma"), False), ("vega", extra.get("vega"), False),
            ("open_interest", extra.get("open_interest"), False)):
        have, recorded = getattr(got, name), _num(want)
        if recorded is None:
            ok = have is None if unknown_is_none else (
                isinstance(have, float) and math.isnan(have))
        else:
            ok = isinstance(have, (int, float)) and have == recorded
        if not ok:
            bad.append(f"{name}: recorded {want!r}, adapter gave {have!r}")
    for name, want in (("occ_symbol", q.occ_symbol), ("expiry", q.expiry),
                       ("right", q.right), ("strike", float(q.strike))):
        if getattr(got, name) != want:
            bad.append(f"{name}: recorded {want!r}, adapter gave {getattr(got, name)!r}")
    for name, known in (("iv_known", _num(extra.get("iv")) is not None),
                        ("vega_known", _num(extra.get("vega")) is not None),
                        ("open_interest_known", _num(extra.get("open_interest")) is not None)):
        if getattr(got, name) != known:
            bad.append(f"{name}: recorded {known!r}, adapter gave {getattr(got, name)!r}")
    return bad


# ---------------------------------------------------------------- one chain
@dataclass(frozen=True, slots=True)
class ChainView:
    """One recorded snapshot of one source: the chain a decision could hold."""

    snapshot_key: str
    source: str
    taken_at: dt.datetime
    ingest_ts: dt.datetime
    """The latest ingest of any row: the snapshot is only whole once it has arrived."""

    spot: float | None
    legs: tuple[Leg, ...]

    def get(self, occ_symbol: str) -> Leg | None:
        for leg in self.legs:
            if leg.occ_symbol == occ_symbol:
                return leg
        return None


def chain_view(legs: Iterable[Leg]) -> ChainView:
    """Assemble a snapshot. Refuses a mix of sources or of snapshots, and an undated one."""
    rows = tuple(legs)
    if not rows:
        raise ValueError("an empty chain is not a snapshot")
    sources = {r.source for r in rows}
    if sources != {SOURCE}:
        raise ForeignSource(f"a snapshot must be {SOURCE!r} only, got {sorted(sources)}; "
                            "sources are never mixed")
    keys = {r.snapshot_key for r in rows}
    if len(keys) != 1:
        raise ValueError(f"rows of {len(keys)} snapshots handed in as one chain")
    stamps = [r.ingest_ts for r in rows if r.ingest_ts is not None]
    if not stamps:
        raise ValueError("no row of this snapshot carries an ingest time; it cannot be "
                         "placed on a clock")
    lasts = [r.underlying_last for r in rows if r.underlying_last is not None]
    return ChainView(snapshot_key=next(iter(keys)), source=SOURCE,
                     taken_at=min(r.taken_at for r in rows), ingest_ts=max(stamps),
                     spot=lasts[0] if lasts else None, legs=rows)


# ------------------------------------------------------------ the picks
def effective_budget(config: Mapping[str, Any], budget: float) -> float:
    """The budget ``select_contract`` will actually apply: the tighter of the two."""
    return min(lab_budget(dict(config)), float(budget))


def _reading(chain: ChainView, right: str) -> DriveReading:
    return DriveReading(at=chain.ingest_ts, fires=True, in_window=True,
                        direction="up" if right == "C" else "down", move=None,
                        session_open=None, last=chain.spot, why="cost-alternatives replay")


def pick_at_budget(chain: ChainView, *, right: str, asof: dt.date,
                   budget: float, config: Mapping[str, Any],
                   exclude: Iterable[str] = ()) -> Leg | None:
    """The contract the drive would buy at ``budget``: ``select_contract``, called.

    Not a copy of its rules. The chain is rebuilt as the ``OptionQuote`` list the
    drive reads and the drive's own function chooses. ``exclude`` removes named
    contracts first, which is how :func:`budget_matched_spread` walks the drive's
    own ranking without restating it.
    """
    if right not in ("C", "P"):
        raise ValueError(f"right must be 'C' or 'P', not {right!r}")
    skip = set(exclude)
    legs = [leg for leg in chain.legs if leg.occ_symbol not in skip]
    snapshot = ChainSnapshot(source=chain.source, snapshot_ts=chain.taken_at,
                             ingest_ts=chain.ingest_ts,
                             spot=float("nan") if chain.spot is None else chain.spot,
                             quotes=[option_quote(leg) for leg in legs])
    chosen = select_contract(snapshot, _reading(chain, right), asof=asof,
                             config=dict(config), budget=budget)
    if chosen is None:
        return None
    by_occ = {leg.occ_symbol: leg for leg in legs}
    return by_occ.get(chosen.occ_symbol)


def half_delta_short(chain: ChainView, long: Leg, *, config: Mapping[str, Any],
                     ratio: float = HALF_DELTA) -> Leg | None:
    """The short leg of a debit spread on ``long``: same expiry and right, strictly
    further out of the money, two-sided with a displayed bid of at least one, liquid
    by the repository's own test (:func:`passes_liquidity`, applied to every leg),
    and its |delta| nearest ``ratio`` times the long's.

    A short leg with no published bid size is not eligible: absent is unknown,
    and a sale into an unknown book is the optimistic assumption.
    """
    if long.abs_delta is None:
        return None
    target = ratio * long.abs_delta
    best: tuple[float, float, str] | None = None
    chosen: Leg | None = None
    for leg in chain.legs:
        if leg.occ_symbol == long.occ_symbol or leg.expiry != long.expiry or leg.right != long.right:
            continue
        further = leg.strike < long.strike if long.right == "P" else leg.strike > long.strike
        if not further or leg.abs_delta is None:
            continue
        if not (leg.bid is not None and leg.ask is not None and leg.bid > 0 and leg.ask > 0):
            continue
        if leg.bid_size is None or leg.bid_size < 1:
            continue
        if not passes_liquidity(option_quote(leg), dict(config), is_long=False):
            continue
        key = (abs(leg.abs_delta - target), -leg.bid, leg.occ_symbol)
        if best is None or key < best:
            best, chosen = key, leg
    return chosen


def _unbounded(config: Mapping[str, Any]) -> dict[str, Any]:
    """The same configuration with the per-contract budget removed.

    Only the budget moves: ``select_contract`` is still the one function choosing,
    on every other filter. The net-debit budget is then applied by the caller,
    before ranking, to each candidate the drive ranks next.
    """
    cfg = dict(config)
    cfg["capital"] = _UNBOUNDED
    cfg["max_cost_per_contract"] = _UNBOUNDED
    cfg["opening_drive_budget_share"] = 1.0
    return cfg


def budget_matched_spread(chain: ChainView, *, right: str, asof: dt.date, budget: float,
                          config: Mapping[str, Any], ratio: float = HALF_DELTA
                          ) -> tuple[Leg, Leg] | None:
    """The highest-delta long leg the drive would pick, in the nearest expiry that has
    one, whose spread (long at the ask, half-delta short at the bid) costs at most the
    budget net. The net-debit limit is a hard constraint applied before ranking.

    The long leg is the drive's own ranking with the budget lifted, walked one pick at
    a time (``select_contract`` is called again with the contract it just returned
    removed) until one has a short leg and fits.
    """
    limit = effective_budget(config, budget)
    wide = _unbounded(config)
    excluded: set[str] = set()
    for _ in range(_MAX_PICK_ITERATIONS):
        long = pick_at_budget(chain, right=right, asof=asof, budget=_UNBOUNDED,
                              config=wide, exclude=excluded)
        if long is None:
            return None
        excluded.add(long.occ_symbol)
        short = half_delta_short(chain, long, config=config, ratio=ratio)
        if short is None or long.ask is None or short.bid is None:
            continue
        if (long.ask - short.bid) * 100.0 <= limit:
            return long, short
    return None


StructureLegs = tuple[tuple[Leg, int], ...]
"""``(recorded leg, +1 long / -1 short)``, priced at the entry snapshot."""


def build_structures(chain: ChainView, *, right: str, asof: dt.date,
                     config: Mapping[str, Any]) -> dict[str, StructureLegs | None]:
    """The three structures on one entry snapshot; ``None`` where one cannot be built."""
    out: dict[str, StructureLegs | None] = dict.fromkeys(STRUCTURES)
    long = pick_at_budget(chain, right=right, asof=asof, budget=CONTROL_BUDGET_USD,
                          config=config)
    if long is not None:
        out["single_191"] = ((long, 1),)
        short = half_delta_short(chain, long, config=config)
        if short is not None:
            out["spread_on_191pick"] = ((long, 1), (short, -1))
    matched = budget_matched_spread(chain, right=right, asof=asof,
                                    budget=CONTROL_BUDGET_USD, config=config)
    if matched is not None:
        out["spread_budget_matched"] = ((matched[0], 1), (matched[1], -1))
    return out


# ------------------------------------------------------------- the pricing
class LegSeries:
    """One contract's recorded rows, placed on the clock this machine held them on."""

    __slots__ = ("_ingests", "_rows", "undated")

    def __init__(self, rows: Iterable[Leg]) -> None:
        every = list(rows)
        dated = [r for r in every if r.ingest_ts is not None]
        self.undated = len(every) - len(dated)
        dated.sort(key=lambda r: (r.ingest_ts, r.taken_at))  # type: ignore[arg-type, return-value]
        self._rows = tuple(dated)
        self._ingests = [r.ingest_ts for r in dated]

    def __len__(self) -> int:
        return len(self._rows)

    @property
    def rows(self) -> tuple[Leg, ...]:
        return self._rows

    def at(self, t: dt.datetime, max_gap_s: float = MAX_ROW_GAP_S) -> Leg | None:
        """The latest row this machine held at ``t``, or ``None``.

        Point in time: only rows ingested at or before ``t``. And only one no more
        than ``max_gap_s`` old: a gap in the recording is *unpriced*, and the next
        snapshot after it is never borrowed to fill it.
        """
        _aware(t, "t")
        i = bisect.bisect_right(self._ingests, t) - 1
        if i < 0:
            return None
        row = self._rows[i]
        if (t - row.taken_at).total_seconds() > max_gap_s:
            return None
        return row


@dataclass(frozen=True, slots=True)
class LegPrice:
    occ_symbol: str
    side: int
    entry_price: float | None
    exit_price: float | None
    entry_bid: float | None
    entry_ask: float | None
    exit_bid: float | None
    exit_ask: float | None
    entry_quote_age_s: float | None
    exit_quote_age_s: float | None
    entry_row_gap_s: float | None
    exit_row_gap_s: float | None


@dataclass(frozen=True, slots=True)
class StructurePrice:
    priced: bool
    reason: str | None
    pnl_usd: float | None
    fees_usd: float
    net_debit_usd: float | None
    friction_ba_usd: float | None
    legs: tuple[LegPrice, ...]
    fresh: bool
    """Every leg's own venue stamp was known and within :data:`FRESH_QUOTE_S` at both ends."""

    stale_legs: tuple[str, ...]
    net_delta: float | None
    net_vega_usd: float | None
    net_theta_usd: float | None
    spot_in: float | None
    spot_out: float | None


def _net_delta(legs: StructureLegs) -> float | None:
    """|long delta| less |short delta| at the entry rows: the bet a structure takes."""
    parts = [(leg.abs_delta, side) for leg, side in legs]
    if any(d is None for d, _ in parts):
        return None
    return sum(side * d for d, side in parts)  # type: ignore[operator]


def _unpriced(reason: str, legs: StructureLegs, fees: float) -> StructurePrice:
    return StructurePrice(priced=False, reason=reason, pnl_usd=None, fees_usd=fees,
                          net_debit_usd=None, friction_ba_usd=None, legs=(), fresh=False,
                          stale_legs=(), net_delta=None, net_vega_usd=None,
                          net_theta_usd=None, spot_in=None, spot_out=None)


def _signed_sum(legs: StructureLegs, attr: str) -> float | None:
    total = 0.0
    for leg, side in legs:
        v = getattr(leg, attr)
        if v is None:
            return None
        total += side * v
    return total


def price_structure(legs: StructureLegs, series: Mapping[str, LegSeries], *,
                    t_entry: dt.datetime, t_exit: dt.datetime,
                    max_gap_s: float = MAX_ROW_GAP_S) -> StructurePrice:
    """Price one structure: buy at the ask, sell at the bid, in and out, on every leg.

    A long leg is bought at its ask and sold at its bid; a short leg is sold at its
    bid and bought back at its ask. Fees are the ledger's own per contract *per leg*
    ($0.12 for one leg, $0.24 for two). Entry rows must have been held at ``t_entry``
    and be no older than ``max_gap_s``; the exit row is :meth:`LegSeries.at` and a
    leg with none makes the whole structure *unpriced*, never priced from a later
    snapshot. A recorded bid of zero on a long exit is a real zero, not a missing
    price. Quote ages are reported at both ends.
    """
    _aware(t_entry, "t_entry")
    _aware(t_exit, "t_exit")
    fees = round(len(legs) * (FEE_BUY_USD + FEE_SELL_USD), 10)
    if not legs:
        return _unpriced("no legs", legs, 0.0)
    if t_exit < t_entry:
        return _unpriced("exit before entry", legs, fees)

    priced: list[LegPrice] = []
    first_exit: Leg | None = None
    gross = 0.0
    friction = 0.0
    debit = 0.0
    for leg, side in legs:
        if leg.source != SOURCE:
            raise ForeignSource(f"{leg.occ_symbol}: source {leg.source!r}")
        if leg.ingest_ts is None or leg.ingest_ts > t_entry:
            return _unpriced(f"{leg.occ_symbol}: entry row not yet held at the entry time",
                             legs, fees)
        entry_gap = (t_entry - leg.taken_at).total_seconds()
        if entry_gap > max_gap_s:
            return _unpriced(f"{leg.occ_symbol}: entry row {entry_gap:.0f} s old", legs, fees)
        entry_px = leg.ask if side > 0 else leg.bid
        if entry_px is None or entry_px <= 0 or leg.bid is None or leg.ask is None:
            return _unpriced(f"{leg.occ_symbol}: no usable entry quote", legs, fees)
        row = series[leg.occ_symbol].at(t_exit, max_gap_s) if leg.occ_symbol in series else None
        if row is None:
            return _unpriced(f"{leg.occ_symbol}: no quote within {max_gap_s:.0f} s of the "
                             "exit time (a gap is unpriced, not filled from a later snapshot)",
                             legs, fees)
        exit_px = row.bid if side > 0 else row.ask
        if exit_px is None or row.bid is None or row.ask is None or (side < 0 and exit_px <= 0):
            return _unpriced(f"{leg.occ_symbol}: no usable exit quote", legs, fees)
        exit_gap = (t_exit - row.taken_at).total_seconds()
        first_exit = first_exit or row
        gross += side * (exit_px - entry_px) * 100.0
        debit += side * entry_px * 100.0
        mid_in, mid_out = (leg.bid + leg.ask) / 2.0, (row.bid + row.ask) / 2.0
        if side > 0:
            friction += ((entry_px - mid_in) + (mid_out - exit_px)) * 100.0
        else:
            friction += ((mid_in - entry_px) + (exit_px - mid_out)) * 100.0
        priced.append(LegPrice(
            occ_symbol=leg.occ_symbol, side=side, entry_price=entry_px, exit_price=exit_px,
            entry_bid=leg.bid, entry_ask=leg.ask, exit_bid=row.bid, exit_ask=row.ask,
            entry_quote_age_s=leg.quote_age_s, exit_quote_age_s=row.quote_age_s,
            entry_row_gap_s=entry_gap, exit_row_gap_s=exit_gap))

    stale = tuple(p.occ_symbol for p in priced
                  if not all(a is not None and a <= FRESH_QUOTE_S
                             for a in (p.entry_quote_age_s, p.exit_quote_age_s)))
    vega, theta = _signed_sum(legs, "vega"), _signed_sum(legs, "theta")
    return StructurePrice(
        priced=True, reason=None, pnl_usd=gross - fees, fees_usd=fees, net_debit_usd=debit,
        friction_ba_usd=friction, legs=tuple(priced), fresh=not stale, stale_legs=stale,
        net_delta=_net_delta(legs),
        net_vega_usd=None if vega is None else vega * 100.0,
        net_theta_usd=None if theta is None else theta * 100.0,
        spot_in=legs[0][0].underlying_last, spot_out=first_exit.underlying_last,
    )


# ----------------------------------------------------------------- holds
@dataclass(frozen=True, slots=True)
class HoldExit:
    at: dt.datetime
    cut_by_flatten: bool
    nominal_at: dt.datetime
    flatten_at: dt.datetime


def hold_exit(fill_at: dt.datetime, minutes: float, *,
              close_before_end_min: float | None = None) -> HoldExit:
    """When a fixed hold of ``minutes`` ends, and whether the flatten cut it short.

    The exit ladder flattens ``close_before_end_min`` before the session's close
    (the exchange calendar's, so a 13:00 early close flattens at 12:40) and
    carries nothing overnight. A hold that would run past that is *cut short*: it
    is returned at the flatten and flagged, because a 120-minute hold that lasted
    50 minutes is not a 120-minute observation.
    """
    _aware(fill_at, "fill_at")
    session = session_for(market_date(fill_at))
    if session is None:
        raise ValueError(f"{market_date(fill_at)} is not a trading session")
    back = ExitRules().close_before_end_min if close_before_end_min is None else close_before_end_min
    flatten = session.close - dt.timedelta(minutes=float(back))
    nominal = fill_at + dt.timedelta(minutes=float(minutes))
    if nominal <= flatten:
        return HoldExit(nominal, False, nominal, flatten)
    return HoldExit(max(fill_at, flatten), True, nominal, flatten)


# ---------------------------------------------------------------- carry
def _sign(right: str) -> float:
    if right not in ("C", "P"):
        raise ValueError(f"right must be 'C' or 'P', not {right!r}")
    return 1.0 if right == "C" else -1.0


def direction_term_usd(right: str, net_delta: float, spot_in: float, spot_out: float) -> float:
    """What first-order delta says the underlying's move paid: ``sign x delta x dS x 100``."""
    return _sign(right) * net_delta * (spot_out - spot_in) * 100.0


def direction_removed_carry(*, pnl_usd: float, right: str, net_delta: float,
                            spot_in: float, spot_out: float) -> float:
    """P&L minus the part TSLA's move explains at the entry delta.

    What is left is time decay, volatility change, curvature, the bid-ask crossed and
    fees: what the structure costs when you have no view on direction. Negative means
    it costs money to hold with no edge.
    """
    return pnl_usd - direction_term_usd(right, net_delta, spot_in, spot_out)


def carry_decomposition(price: StructurePrice, right: str) -> dict[str, float] | None:
    """Split a priced structure's P&L into direction, bid-ask, fees and time-and-volatility.

    ``carry`` is the direction-removed P&L; ``time_and_vol`` is what remains of it once
    the bid-ask crossed and the fees are added back (decay, volatility change, curvature).
    All derived from recorded quotes; none of it is a recorded figure. ``None`` when
    anything it needs is unknown.
    """
    if (not price.priced or price.pnl_usd is None or price.net_delta is None
            or price.spot_in is None or price.spot_out is None
            or price.friction_ba_usd is None):
        return None
    direction = direction_term_usd(right, price.net_delta, price.spot_in, price.spot_out)
    carry = direction_removed_carry(pnl_usd=price.pnl_usd, right=right,
                                    net_delta=price.net_delta, spot_in=price.spot_in,
                                    spot_out=price.spot_out)
    return {
        "pnl": price.pnl_usd,
        "direction": direction,
        "carry": carry,
        "bid_ask": -price.friction_ba_usd,
        "fees": -price.fees_usd,
        "time_and_vol": carry + price.friction_ba_usd + price.fees_usd,
    }


# --------------------------------------------------------------- windows
@dataclass(frozen=True, slots=True)
class HoldWindow:
    """A hold as the repository's overlap sweep reads it: ``[cycle_at, resolve_after)``."""

    cycle_at: dt.datetime
    resolve_after: dt.datetime
    key: str = ""


def independent_windows(windows: Iterable[HoldWindow]) -> list[HoldWindow]:
    """The non-overlapping subset, by the repository's own sweep.

    ``tbot.learning.shadow.independent_rows`` is called, not restated: eleven
    overlapping entries are five observations, and every interval must be computed
    over those five. The import is lazy so that importing this module loads no
    engine; calling this does (an import only, nothing is built).
    """
    from tbot.learning.shadow import independent_rows
    return independent_rows(list(windows))


# --------------------------------------------------------------------- IV
@dataclass(frozen=True, slots=True)
class IvRatio:
    status: str
    """``ok``, ``insufficient`` or ``entry_iv_unknown``."""

    ratio: float | None
    entry_iv: float | None
    level: float | None
    sessions: tuple[dt.date, ...]
    sessions_found: int
    sessions_needed: int
    reason: str
    source: str = SOURCE

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "ratio": self.ratio, "entry_iv": self.entry_iv,
                "level": self.level, "source": self.source,
                "sessions": [d.isoformat() for d in self.sessions],
                "sessions_found": self.sessions_found,
                "sessions_needed": self.sessions_needed, "reason": self.reason}


def daily_atm_iv(points: Iterable[tuple[dt.datetime, str, float | None]]
                 ) -> dict[tuple[dt.date, str], float]:
    """Mean ATM implied volatility per ``(Eastern date, source)`` over 09:31-15:59.

    A day with fewer than :data:`MIN_IV_POINTS` readings of one source is not a
    session level and is left out. The source is part of the key: levels of two
    sources are never averaged.
    """
    buckets: dict[tuple[dt.date, str], list[float]] = {}
    for at, source, value in points:
        v = _num(value)
        if v is None or v <= 0:
            continue
        local = _aware(at, "atm_iv time").astimezone(ET)  # type: ignore[union-attr]
        minute = local.hour * 60 + local.minute
        if not (9 * 60 + 31 <= minute < 16 * 60):
            continue
        buckets.setdefault((local.date(), source), []).append(v)
    return {k: statistics.fmean(v) for k, v in buckets.items() if len(v) >= MIN_IV_POINTS}


def entry_atm_iv(points: Iterable[tuple[dt.datetime, str, float | None]],
                 at: dt.datetime, *, source: str = SOURCE,
                 max_gap_s: float = MAX_ROW_GAP_S) -> float | None:
    """The ATM IV the bot recorded last at or before ``at``, of one source, if recent."""
    best: tuple[dt.datetime, float] | None = None
    for t, src, value in points:
        v = _num(value)
        if src != source or v is None or v <= 0 or t > at:
            continue
        if (at - t).total_seconds() > max_gap_s:
            continue
        if best is None or t > best[0]:
            best = (t, v)
    return None if best is None else best[1]


def _prior_sessions(asof: dt.date, n: int) -> list[dt.date]:
    out: list[dt.date] = []
    day = asof
    for _ in range(40 + 2 * n):
        day -= dt.timedelta(days=1)
        if is_trading_day(day):
            out.append(day)
            if len(out) == n:
                break
    return out


def iv_ratio(entry_iv: float | None, asof: dt.date,
             daily: Mapping[tuple[dt.date, str], float], *,
             needed: int = IV_SESSIONS) -> IvRatio:
    """The entry's ATM IV over the mean of the five previous sessions' levels.

    All five must be the *immediately preceding trading sessions* and all five must be
    of :data:`SOURCE`. A session recorded from another source does not count and is
    never averaged in; with fewer the answer is ``insufficient`` and no number is
    produced. (Webull's recording began 28 Sep, so the first date that qualifies is
    Mon 5 Oct.)
    """
    wanted = _prior_sessions(asof, needed)
    have = [d for d in wanted if (d, SOURCE) in daily]
    if len(have) < needed or len(wanted) < needed:
        other = sum(1 for d in wanted if (d, SOURCE) not in daily
                    and any(k[0] == d for k in daily))
        return IvRatio(
            status="insufficient", ratio=None, entry_iv=_num(entry_iv), level=None,
            sessions=tuple(sorted(have)), sessions_found=len(have), sessions_needed=needed,
            reason=(f"insufficient: {len(have)} of the {needed} previous sessions have a "
                    f"{SOURCE} level"
                    + (f" ({other} are recorded from another source and are not used)"
                       if other else "")))
    level = statistics.fmean(daily[(d, SOURCE)] for d in have)
    iv = _num(entry_iv)
    if iv is None or iv <= 0:
        return IvRatio("entry_iv_unknown", None, None, level, tuple(sorted(have)),
                       len(have), needed, "the entry's own ATM IV was not recorded")
    return IvRatio("ok", iv / level, iv, level, tuple(sorted(have)), len(have), needed, "ok")


# --------------------------------------------------------------- records
@dataclass(frozen=True, slots=True)
class DriveEntry:
    """One real drive entry, from the ledger."""

    market_date: dt.date
    fill_at: dt.datetime
    exit_at: dt.datetime | None
    exit_reason: str | None
    occ_symbol: str
    right: str
    quantity: int = 1


def _clean(obj: Any) -> Any:
    """JSON-safe: floats rounded to 6 places, a non-finite number becomes ``None``."""
    if isinstance(obj, float):
        return round(obj, 6) if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def _iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(dt.UTC).isoformat()


def _leg_dict(leg: Leg, side: int) -> dict[str, Any]:
    return {"occ_symbol": leg.occ_symbol, "side": "long" if side > 0 else "short",
            "strike": leg.strike, "expiry": leg.expiry.isoformat(),
            "abs_delta": leg.abs_delta, "bid": leg.bid, "ask": leg.ask,
            "bid_size": leg.bid_size, "ask_size": leg.ask_size,
            "quote_age_s": leg.quote_age_s, "snapshot_key": leg.snapshot_key}


def _exit_dict(at: dt.datetime, price: StructurePrice, right: str, *,
               cut: bool | None) -> dict[str, Any]:
    out: dict[str, Any] = {"at": _iso(at), "cut_by_flatten": cut, "priced": price.priced,
                           "reason": price.reason, "fresh": price.fresh,
                           "stale_legs": list(price.stale_legs)}
    if price.priced:
        out.update({
            "pnl_usd": price.pnl_usd, "fees_usd": price.fees_usd,
            "friction_ba_usd": price.friction_ba_usd, "spot_in": price.spot_in,
            "spot_out": price.spot_out, "carry": carry_decomposition(price, right),
            "legs": [{"occ_symbol": p.occ_symbol, "exit_bid": p.exit_bid,
                      "exit_ask": p.exit_ask, "exit_quote_age_s": p.exit_quote_age_s,
                      "exit_row_gap_s": p.exit_row_gap_s,
                      "entry_quote_age_s": p.entry_quote_age_s} for p in price.legs]})
    return out


def entry_records(entry: DriveEntry, chain: ChainView | None,
                  series: Mapping[str, LegSeries], *, config: Mapping[str, Any],
                  iv: IvRatio) -> list[dict[str, Any]]:
    """One record per structure for one real drive entry. Pure: the caller read the files.

    The key ``(market_date, entry_fill_ts, structure)`` is deterministic, so a rerun
    replaces a record and never adds a second. Every record carries its venue, source
    and price basis, and a spread carries :data:`COMBO_EXECUTION`.
    """
    asof = market_date(entry.fill_at)
    built: dict[str, StructureLegs | None] = dict.fromkeys(STRUCTURES)
    why_not = "no recorded snapshot held at the fill time"
    if chain is not None:
        if chain.ingest_ts > entry.fill_at:
            why_not = "the entry snapshot had not been received at the fill time"
        elif (entry.fill_at - chain.taken_at).total_seconds() > MAX_ROW_GAP_S:
            why_not = f"the latest snapshot was more than {MAX_ROW_GAP_S:.0f} s old at the fill"
        else:
            why_not = "no contract passes the drive's filters at the control budget"
            built = build_structures(chain, right=entry.right, asof=asof, config=config)
    out: list[dict[str, Any]] = []
    for name in STRUCTURES:
        legs = built[name]
        rec: dict[str, Any] = {
            "key": f"{entry.market_date.isoformat()}|{_iso(entry.fill_at)}|{name}",
            "schema": SCHEMA_VERSION, "market_date": entry.market_date.isoformat(),
            "entry_fill_ts": _iso(entry.fill_at), "structure": name,
            "venue": VENUE, "source": SOURCE, "price_basis": PRICE_BASIS,
            "execution": SINGLE_EXECUTION if name == "single_191" else COMBO_EXECUTION,
            "right": entry.right, "real_contract": entry.occ_symbol,
            "real_exit_ts": _iso(entry.exit_at), "real_exit_reason": entry.exit_reason,
            "control_budget_usd": CONTROL_BUDGET_USD,
            "effective_budget_usd": effective_budget(config, CONTROL_BUDGET_USD),
            "rich_expiry_skip_replicated": False,
            "atm_iv": iv.as_dict(),
            "entry_snapshot": None if chain is None else {
                "snapshot_key": chain.snapshot_key, "ingest_ts": _iso(chain.ingest_ts),
                "taken_at": _iso(chain.taken_at)},
        }
        if legs is None:
            rec.update({"status": "no_structure", "reason": why_not, "legs": [], "exits": {}})
            out.append(rec)
            continue
        net_delta = _net_delta(legs)
        rec.update({
            "status": "built", "reason": None,
            "legs": [_leg_dict(leg, side) for leg, side in legs],
            "net_debit_usd": (sum(side * (leg.ask if side > 0 else leg.bid) * 100.0
                                  for leg, side in legs)
                              if all((leg.ask if side > 0 else leg.bid) is not None
                                     for leg, side in legs) else None),
            "net_delta": net_delta,
            "net_vega_usd_per_vol_point": _scaled(legs, "vega"),
            "net_theta_usd_per_day": _scaled(legs, "theta"),
        })
        exits: dict[str, Any] = {}
        if entry.exit_at is not None:
            exits["real"] = _exit_dict(entry.exit_at, price_structure(
                legs, series, t_entry=entry.fill_at, t_exit=entry.exit_at),
                entry.right, cut=None)
        for minutes in HOLDS_MIN:
            try:
                hold = hold_exit(entry.fill_at, minutes)
            except ValueError as exc:
                exits[str(minutes)] = {"priced": False, "reason": str(exc), "fresh": False,
                                       "cut_by_flatten": None, "at": None, "stale_legs": []}
                continue
            exits[str(minutes)] = _exit_dict(hold.at, price_structure(
                legs, series, t_entry=entry.fill_at, t_exit=hold.at),
                entry.right, cut=hold.cut_by_flatten)
        rec["exits"] = exits
        out.append(rec)
    return [_clean(r) for r in out]


def _scaled(legs: StructureLegs, attr: str) -> float | None:
    total = _signed_sum(legs, attr)
    return None if total is None else total * 100.0


# --------------------------------------------------------------- the report
def headline(records: Iterable[Mapping[str, Any]], exit_key: str = "real"
             ) -> list[Mapping[str, Any]]:
    """The records that count: priced, and every leg's quote fresh at both ends.

    A leg quoted minutes before it was used is flagged and stays out of the headline;
    the record is kept so the exclusion is visible.
    """
    out = []
    for r in records:
        e = (r.get("exits") or {}).get(exit_key)
        if e and e.get("priced") and e.get("fresh") and e.get("pnl_usd") is not None:
            out.append(r)
    return out


def _sign_of(x: float) -> str:
    return "+" if x > 0 else "-" if x < 0 else "0"


def _by_session(items: Sequence[tuple[str, float]]) -> list[dict[str, Any]]:
    days: dict[str, list[float]] = {}
    for day, v in items:
        days.setdefault(day, []).append(v)
    return [{"market_date": d, "n": len(v), "total_usd": sum(v), "sign": _sign_of(sum(v))}
            for d, v in sorted(days.items())]


def _windows(recs: Sequence[Mapping[str, Any]], end_of) -> list[HoldWindow]:
    out = []
    for r in recs:
        start = dt.datetime.fromisoformat(r["entry_fill_ts"])
        end = end_of(r)
        if end is not None:
            out.append(HoldWindow(start, dt.datetime.fromisoformat(end), r["key"]))
    return out


def summarise(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Report with its independent count, per-session signs and carry decomposition.

    **Never a bare total.** Every sum sits beside the number of independent hold
    windows behind it, and the verdict refuses to conclude below
    :data:`GATE_WINDOWS` windows over :data:`GATE_SESSIONS` sessions. The gates of
    section 5.5 are listed and none is applied.
    """
    structures: dict[str, Any] = {}
    for name in STRUCTURES:
        recs = [r for r in records if r.get("structure") == name]
        built = [r for r in recs if r.get("status") == "built"]
        real = headline(built, "real")
        wins = independent_windows(_windows(real, lambda r: r["exits"]["real"]["at"]))
        block: dict[str, Any] = {
            "entries": len(recs), "built": len(built),
            "excluded": {
                "no_structure": len(recs) - len(built),
                "unpriced_or_stale": len(built) - len(real),
                "stale_quote": sum(1 for r in built
                                   if (r.get("exits") or {}).get("real", {}).get("priced")
                                   and not r["exits"]["real"].get("fresh"))},
            "real_exit": {
                "n": len(real), "independent_n": len(wins),
                "total_usd": sum(r["exits"]["real"]["pnl_usd"] for r in real),
                "per_session": _by_session([(r["market_date"], r["exits"]["real"]["pnl_usd"])
                                            for r in real]),
                "note": "a total is meaningful only beside independent_n"},
            "holds": {}}
        for h in HOLDS_MIN:
            key = str(h)
            usable = headline(built, key)
            full = [r for r in usable if r["exits"][key].get("cut_by_flatten") is False]
            cut = len(usable) - len(full)
            hwin = independent_windows(_windows(full, lambda r, key=key: _hold_end(r, key)))
            carries = [(r, r["exits"][key]["carry"]) for r in full if r["exits"][key].get("carry")]
            hold_block: dict[str, Any] = {
                "n_priced_fresh": len(usable), "n_full_hold": len(full),
                "excluded_cut_by_flatten": cut, "independent_n": len(hwin),
                "mean_pnl_usd": (statistics.fmean(r["exits"][key]["pnl_usd"] for r in full)
                                 if full else None),
                "per_session": _by_session([(r["market_date"], r["exits"][key]["pnl_usd"])
                                            for r in full]),
                "carry": None}
            if carries:
                parts = ("pnl", "direction", "carry", "bid_ask", "fees", "time_and_vol")
                mean = {p: statistics.fmean(c[p] for _, c in carries) for p in parts}
                deltas = [r["net_delta"] for r, _ in carries if r.get("net_delta")]
                mean_delta = statistics.fmean(deltas) if deltas else None
                hold_block["carry"] = {
                    "n": len(carries), "mean": mean,
                    "per_session": _by_session([(r["market_date"], c["carry"])
                                                for r, c in carries]),
                    "move_to_pay_usd": (-mean["carry"] / (mean_delta * 100.0)
                                        if mean_delta else None),
                    "derived": True}
            block["holds"][key] = hold_block
        structures[name] = block
    paired = _paired(records)
    control = structures["single_191"]["real_exit"]
    sessions = len(control["per_session"])
    n = control["independent_n"]
    refused = n < GATE_WINDOWS or sessions < GATE_SESSIONS
    if refused:
        verdict = (f"REFUSED TO CONCLUDE: {n} independent windows over {sessions} sessions; "
                   f"the floor is {GATE_WINDOWS} over {GATE_SESSIONS}. Nothing here is a "
                   "finding.")
    else:
        verdict = (f"FLOOR REACHED ({n} independent windows, {sessions} sessions). The gates "
                   "below are printed, not applied: evaluate them by hand.")
    return {"schema": SCHEMA_VERSION, "venue": VENUE, "source": SOURCE,
            "price_basis": PRICE_BASIS, "structures": structures, "paired_vs_single": paired,
            "independent_n": n, "sessions": sessions, "floor_windows": GATE_WINDOWS,
            "floor_sessions": GATE_SESSIONS, "verdict": verdict, "gates": list(GATES),
            "gates_applied": False,
            "iv_ratio_statuses": _count(r["atm_iv"]["status"] for r in records
                                        if r.get("atm_iv"))}


def _hold_end(r: Mapping[str, Any], key: str) -> str | None:
    return r["exits"][key].get("at")


def _count(items: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


def _paired(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Each spread less the single on the same entry and hold, with per-session signs."""
    by = {(r["entry_fill_ts"], r["structure"]): r for r in records if r.get("status") == "built"}
    out: dict[str, Any] = {}
    for name in STRUCTURES[1:]:
        per_hold: dict[str, Any] = {}
        for key in ("real", *map(str, HOLDS_MIN)):
            diffs: list[tuple[str, float]] = []
            for (ts, struct), r in by.items():
                if struct != name:
                    continue
                s = by.get((ts, "single_191"))
                if s is None:
                    continue
                a, b = r["exits"].get(key), s["exits"].get(key)
                if not (a and b and a.get("priced") and b.get("priced")
                        and a.get("fresh") and b.get("fresh")):
                    continue
                if key != "real" and (a.get("cut_by_flatten") or b.get("cut_by_flatten")):
                    continue
                diffs.append((r["market_date"], a["pnl_usd"] - b["pnl_usd"]))
            per_hold[key] = {
                "n_pairs": len(diffs),
                "mean_diff_usd": statistics.fmean(v for _, v in diffs) if diffs else None,
                "per_session": _by_session(diffs)}
        out[name] = per_hold
    return out

