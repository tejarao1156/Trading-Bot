"""The operator's long-term strategy: hold a TSLA call or put for weeks, not minutes.

**The operator's words (27 Oct 2026, verbatim; quoted again in CLAUDE.md section 4 and in
docs/long-term.md section 9).** "looks like the strategies which we're using is not working.
Let's go for long-term strategy where you can buy max, you can use per contract as $1,000 and we
can have 2,000 dollars at place. So what you can do is you can buy maximum of $1,000 try to
minimize short term, go with the long term, something like 1 month, from 2 weeks to 1 month, or
more, whatever it is, and make sure that once you make profit of 10 or 20% profit from there, you
can sell it to make a profit. Again, you can buy puts you can make money. So can you try all the
different things?"

**What this module is.** The isolated entry side only: the direction read, the contract picker,
and the config readers. The exit side is its own module, deliberately
(:mod:`tbot.risk.long_term_exits`) -- see that module's docstring for why.

**NOT CLAIMED: any edge.** ``docs/audit/research/long-term-strategy.md`` Part A: on 21 real
sessions (one trending month, below the 30-session floor, CLAUDE.md section 5), every real
(non-oracle) variant of this exact rule lost money at both bid and mid pricing. Credence 5%
(3-10%). This ships on the operator's decision, the same precedent as MACD/RSI (18 Oct) and
Friday-mode (19 Oct): built and measured forward on paper over a negative or unmeasured backtest.

**Direction source: UNPROVEN at this horizon.** This module reuses the opening drive's own
short-horizon ``direction`` read (:func:`direction_from_drive`) because
``docs/audit/research/long-term-signal-audit.md`` found that NOTHING in this repository's graded
record -- ``signal_reading`` (5-minute horizon only), ``signal_reading_hold`` (built, never
populated), the shadow-prediction table (1-2 hour holds only), the Strategy Lab (24 books, every
``max_hold_hours`` under 4) -- has EVER been graded at a horizon anywhere near 2-4 weeks. That
audit also ran a dedicated, adequately-powered test of the simplest long-horizon heuristic (5-day
TSLA momentum predicting the next 10-20 trading days, non-overlapping windows, n=100-167, three to
five times the 30-window floor) and found a CLEAN NULL: every 95% Wilson interval straddles 50%.
Reusing the drive's read here is a decision -- it is the cheapest already-built equivalent, not a
better-graded one -- never a claim that it works at this horizon.

**No backtest exists for this strategy's real economics.**
``docs/audit/research/long-term-data-availability.md`` found that no real walk-forward backtest of
a 2-4-week TSLA option hold (decay, spread erosion over weeks) can be run from data on this
machine: the recorded option book is intraday-dense on roughly half its days with a full missing
trading day and many single-snapshot days inside any 2-week window; the Databento OPRA cache has
no contract-identity key stable across day boundaries; the underlying-only tape cannot price an
option at all; and the live ledger has never held a position past 1.25 days. This strategy's
performance can only be measured going FORWARD from when it starts trading, never validated by
replay.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from tbot.config import DEFAULTS
from tbot.data.chain import OptionQuote

log = logging.getLogger(__name__)

__all__ = [
    "DIRECTION_SOURCE_CAVEAT",
    "LONG_TERM",
    "NO_BACKTEST_CAVEAT",
    "PAPER_EXPERIMENT_LINE",
    "LongTermProfile",
    "contract_cost",
    "direction_from_drive",
    "long_term_budget",
    "passes_long_term_liquidity",
    "pick_contract",
    "profile_from_config",
]

LONG_TERM = "long_term"
"""Written into every intent's ``meta`` (``strategy``, ``carried_by``, ``event_class``), the same
key MACD/RSI already uses, so both R16's carve-out and the engine's exit dispatch recognise a
long-term lot. Defined here AND, as a plain string literal (never imported, to keep
``tbot.risk.rules`` free of any dependency on this package and so avoid a circular import: rules
-> compute.long_term -> risk.rules would cycle through ``passes_long_term_liquidity`` if it ever
reused ``tbot.risk.rules.passes_liquidity``, which it deliberately does not), in
``tbot.risk.rules``. ``test_the_long_term_strategy_tag_is_the_same_string_everywhere`` holds the
two equal.
"""

DIRECTION_SOURCE_CAVEAT = (
    "direction source: the opening drive's own short-horizon read, reused -- UNPROVEN at this "
    "(multi-week) horizon; nothing in this repository has ever been graded that far out; a "
    "dedicated test (5-day momentum vs the next 10-20 days, n=100-167) found a clean null "
    "(docs/audit/research/long-term-signal-audit.md)."
)
"""The house caveat for every boot line, dashboard panel and doc that names this strategy's
direction source. Verbatim, not softened, per the task's instruction."""

NO_BACKTEST_CAVEAT = (
    "no real backtest of this strategy's multi-week option-hold economics (decay, spread "
    "erosion over weeks) is possible from data on this machine; performance can only be "
    "measured going forward from when it starts trading, never validated by replay "
    "(docs/audit/research/long-term-data-availability.md)."
)
"""The house caveat for every place that could be read as claiming this was backtested."""

PAPER_EXPERIMENT_LINE = (
    "PAPER EXPERIMENT, NOT A MEASURED EDGE. Every real (non-oracle) variant tested lost money on "
    "21 sessions, below the 30-session floor (INSUFFICIENT, not a finding; credence 5%, 3-10%). "
    + DIRECTION_SOURCE_CAVEAT + " " + NO_BACKTEST_CAVEAT
)
"""The house line, in the style the MACD/RSI and Friday-mode panels already use, with the
direction-source and no-backtest caveats appended -- read by the dashboard panel and the boot log."""


@dataclass(frozen=True, slots=True)
class LongTermProfile:
    """Everything the strategy needs to know about its own dials, in one frozen value."""

    capital_dollars: float
    max_cost_per_contract: float
    min_dte: int
    target_dte: int
    max_dte: int
    take_profit_fraction: float
    stop_fraction: float
    max_hold_days: int
    max_fires_per_day: int
    event_flatten_lead_days: int


_RANGES: dict[str, tuple[float, float]] = {
    "long_term_capital_dollars": (0.0, 5000.0),
    "long_term_max_cost_per_contract": (10.0, 5000.0),
    "long_term_min_dte": (1.0, 120.0),
    "long_term_target_dte": (14.0, 90.0),
    "long_term_max_dte": (14.0, 120.0),
    "long_term_take_profit_fraction": (0.05, 0.30),
    "long_term_stop_fraction": (0.10, 0.50),
    "long_term_max_hold_days": (14.0, 90.0),
    "long_term_event_flatten_lead_days": (1.0, 10.0),
}
"""The reader's own lock, equal to the settings-row bounds (``config_table.BOUNDS``) and the
environment's (``config.LONG_TERM_RANGES``): a test holds the three together. A hand-built
configuration is checked here; a bad value falls back to the SHIPPED default and says so once,
never to whatever the bad value would have meant."""

_FIRES_KEY = "long_term_max_fires_per_day"
_FIRES_BOUND = 10

_REPORTED: set[tuple[str, str]] = set()


def _number(config: Mapping, key: str) -> float:
    default = float(DEFAULTS[key])
    low, high = _RANGES[key]
    raw = config.get(key, default)
    if (isinstance(raw, bool) or not isinstance(raw, (int, float))
            or not math.isfinite(raw) or not low <= raw <= high):
        if (key, repr(raw)) not in _REPORTED:
            _REPORTED.add((key, repr(raw)))
            log.error("%s=%r is not a number from %s to %s; the long-term strategy uses the "
                      "shipped %s instead", key, raw, low, high, default)
        return default
    return float(raw)


def _fires_cap(config: Mapping) -> int:
    """The day's entries cap as a whole number, read as a CEILING: unreadable means 0, not
    default. The same protection ``opening_drive_max_fires_per_day`` and
    ``macd_rsi_max_fires_per_day`` already have (a sign typo must refuse, not loosen)."""
    raw = config.get(_FIRES_KEY, DEFAULTS[_FIRES_KEY])
    if (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw)
            or raw != int(raw) or raw < 0):
        if (_FIRES_KEY, repr(raw)) not in _REPORTED:
            _REPORTED.add((_FIRES_KEY, repr(raw)))
            log.error("%s=%r is not a whole number from 0 to %d; the long-term strategy takes "
                      "NO entries until it is fixed", _FIRES_KEY, raw, _FIRES_BOUND)
        return 0
    return min(int(raw), _FIRES_BOUND)


def profile_from_config(config: Mapping) -> LongTermProfile:
    """The profile from ``config``. Never raises; a bad dial is the shipped default, a bad fires
    cap is zero entries."""
    return LongTermProfile(
        capital_dollars=_number(config, "long_term_capital_dollars"),
        max_cost_per_contract=_number(config, "long_term_max_cost_per_contract"),
        min_dte=int(_number(config, "long_term_min_dte")),
        target_dte=int(_number(config, "long_term_target_dte")),
        max_dte=int(_number(config, "long_term_max_dte")),
        take_profit_fraction=_number(config, "long_term_take_profit_fraction"),
        stop_fraction=_number(config, "long_term_stop_fraction"),
        max_hold_days=int(_number(config, "long_term_max_hold_days")),
        max_fires_per_day=_fires_cap(config),
        event_flatten_lead_days=int(_number(config, "long_term_event_flatten_lead_days")),
    )


def direction_from_drive(reading: object) -> str | None:
    """The opening drive's own direction, and NOTHING else off it.

    Takes any object with a ``.direction`` attribute (today, ``tbot.compute.opening_drive.
    DriveReading``) and reads ONLY that attribute -- never its budget, its contract picker, its
    chart gate or any other field (B2.1's coupling guard;
    ``test_the_opening_drives_direction_field_was_the_only_thing_long_term_read_from_it``).
    ``"up"``/``"down"`` pass through; ``"none"``, ``None`` or anything else is ``None`` -- no
    clear move to act on this cycle. This is a SLOW strategy (at most a couple of fires a day),
    so skipping a cycle, or a whole day, costs nothing.

    UNPROVEN at this horizon -- see the module docstring and :data:`DIRECTION_SOURCE_CAVEAT`.
    """
    direction = getattr(reading, "direction", None)
    return direction if direction in ("up", "down") else None


def passes_long_term_liquidity(quote: OptionQuote, config: Mapping) -> bool:
    """The SAME liquidity floor every other proposer already uses (R3's own constants:
    ``max_spread_fraction``, ``min_open_interest``), read directly off the quote and the
    configuration rather than through ``tbot.risk.rules.passes_liquidity`` -- this module imports
    nothing from the risk package, so it cannot cycle with ``tbot.risk.rules``' own import of
    :data:`LONG_TERM`. Unknown open interest is refused, never read as zero-is-fine or as a pass.
    """
    frac = quote.spread_fraction
    max_spread = config.get("max_spread_fraction", DEFAULTS["max_spread_fraction"])
    if frac is None or frac > max_spread:
        return False
    if not quote.open_interest_known or quote.open_interest is None:
        return False
    min_oi = config.get("min_open_interest", DEFAULTS["min_open_interest"])
    return quote.open_interest >= min_oi


def contract_cost(quote: OptionQuote) -> float | None:
    """What one contract costs at the printed ask, in dollars, or ``None`` off a non-finite or
    non-positive ask (unknown is not zero, and never an optimistic assumption)."""
    ask = quote.ask
    if ask is None or not math.isfinite(ask) or ask <= 0.0:
        return None
    return ask * 100.0


def long_term_budget(config: Mapping, affordable: float | None = None) -> float:
    """The long-term picker's own sizing ceiling, in dollars a contract: the smaller of
    ``long_term_max_cost_per_contract`` and whatever this cycle's real account can afford, when
    known.

    **This is a declared ceiling on the picker's OWN candidate, not a reservation of money**
    (CLAUDE.md section 4: "account state is recomputed for every candidate, never once per
    tick"). The actual protection against spending the same float twice is R2 (per-position cap),
    R15 (total exposure) and R7 (daily friction budget), each evaluated fresh against the REAL,
    live book for every candidate from every proposer -- this function only keeps the picker from
    ranking a contract the account plainly cannot afford (CLAUDE.md: "rank only what you can
    buy"), the same role ``lab_budget`` plays for the opening drive.
    """
    cap = _number(config, "long_term_max_cost_per_contract")
    if affordable is None or not math.isfinite(affordable) or affordable <= 0.0:
        return cap
    return min(cap, affordable)


def pick_contract(quotes: Sequence[OptionQuote], direction: str, *, asof: dt.date,
                  config: Mapping, profile: LongTermProfile,
                  held: Collection[str] = (),
                  cooled_off: Mapping[str, object] | None = None) -> OptionQuote | None:
    """B2.2: hard constraints, in this order, applied before any ranking -- never ranking first
    and refusing after (CLAUDE.md: "rank only what you can buy"). Among survivors, the expiry
    closest to ``target_dte``, then the |delta| closest to 0.35 (the middle of what Part A's
    research actually tested, and close to what a $1,000 cap naturally buys at 21-35 DTE on
    TSLA). Never raises; ``None`` when nothing survives or ``direction`` is not ``"up"``/
    ``"down"``.

    ``held``/``cooled_off`` (F4, 28 Oct 2026) exclude an OCC symbol the book already holds, or
    one the engine will refuse this tick for a re-buy cool-off -- the SAME two hard constraints
    the opening drive's own picker already applies
    (``tbot.compute.opening_drive.DriveFilter.not_held``/``not_cooled_off``), and for the
    identical reason: without them this (at most once-a-day) proposer could nominate the
    contract it just sold at +15% a minute after R20's own daily cap still had room, buying the
    identical thesis back at the ask having just paid the spread to sell it. ``()``/``None`` are
    the selection as before either argument existed, exactly as the drive's own defaults are.
    """
    if direction not in ("up", "down"):
        return None
    right = "C" if direction == "up" else "P"
    delta_min = float(config.get("single_leg_delta_min", DEFAULTS["single_leg_delta_min"]))
    delta_max = float(config.get("single_leg_delta_max", DEFAULTS["single_leg_delta_max"]))
    budget = long_term_budget(config)
    held_set = frozenset(held or ())
    cooled = cooled_off or {}
    survivors: list[tuple[OptionQuote, int, float]] = []
    for q in quotes:
        try:
            dte = (q.expiry - asof).days
        except (TypeError, AttributeError):
            continue
        if not (profile.min_dte <= dte <= profile.max_dte):
            continue
        if q.right != right:
            continue
        delta = q.delta
        if delta is None or not math.isfinite(delta):
            continue
        adelta = abs(delta)
        if not (delta_min <= adelta <= delta_max):
            continue
        if not passes_long_term_liquidity(q, config):
            continue
        cost = contract_cost(q)
        if cost is None or cost > profile.max_cost_per_contract or cost > budget:
            continue
        if q.occ_symbol in held_set or q.occ_symbol in cooled:
            continue
        survivors.append((q, dte, adelta))
    if not survivors:
        return None
    survivors.sort(key=lambda t: (abs(t[1] - profile.target_dte), abs(t[2] - 0.35)))
    return survivors[0][0]
