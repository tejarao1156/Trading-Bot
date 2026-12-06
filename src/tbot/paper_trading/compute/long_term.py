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
(:mod:`tbot.paper_trading.risk.long_term_exits`) -- see that module's docstring for why.

**NOT CLAIMED: any edge.** ``docs/audit/research/long-term-strategy.md`` Part A: on 21 real
sessions (one trending month, below the 30-session floor, CLAUDE.md section 5), every real
(non-oracle) variant of this exact rule lost money at both bid and mid pricing. Credence 5%
(3-10%). This ships on the operator's decision, the same precedent as MACD/RSI (18 Oct) and
Friday-mode (19 Oct): built and measured forward on paper over a negative or unmeasured backtest.

**Direction source: UNPROVEN at this horizon.** From 27 Oct to 11 Nov 2026 this strategy bought
in whatever direction the opening drive's own reading said: the orchestrator handed
``state.opening_drive`` (a shadow strategy's ``DriveReading``) to a ``direction_from_drive``
here, every cycle. SEGREGATION Group B (11 Nov 2026, ``docs/SEGREGATION-PLAN-2026-11-11.md``,
"The one real violation") cut that wire: :func:`read_direction` is this strategy's OWN read of
the shared one-minute tape -- the SAME rule the drive's read applied on paper that day (the move
from the official open, on closed bars, past 0.15%, inside 09:31-15:30 ET), with numbers this
module now owns (:data:`DIRECTION_MOVE_THRESHOLD` and its three siblings). **A decoupling, not
a better signal**: a change made to the drive for its own reasons can no longer move what this
strategy buys, and that is all. ``docs/audit/research/long-term-signal-audit.md`` found that
NOTHING in this repository's graded record -- ``signal_reading`` (5-minute horizon only),
``signal_reading_hold`` (built, never populated), the shadow-prediction table (1-2 hour holds
only), the Strategy Lab (24 books, every ``max_hold_hours`` under 4) -- has EVER been graded at a
horizon anywhere near 2-4 weeks. That audit also ran a dedicated, adequately-powered test of the
simplest long-horizon heuristic (5-day TSLA momentum predicting the next 10-20 trading days,
non-overlapping windows, n=100-167, three to five times the 30-window floor) and found a CLEAN
NULL: every 95% Wilson interval straddles 50%. Keeping the drive's rule here is a decision -- the
cheapest equivalent, so the cut changes the source and not the behaviour -- never a claim that it
works at this horizon.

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
from dataclasses import dataclass, field

from tbot.compute.money_gate import real_money_refusal
from tbot.config import DEFAULTS
from tbot.data.bars import BarSeries
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET, session_for
from tbot.risk.long_term_take_profit import TAKE_PROFIT_KEY, TAKE_PROFIT_RANGE, take_profit_fraction

log = logging.getLogger(__name__)

__all__ = [
    "DIRECTION_FIRST_ENTRY_MIN",
    "DIRECTION_LAST_ENTRY_MIN",
    "DIRECTION_MAX_BAR_AGE_BARS",
    "DIRECTION_MOVE_THRESHOLD",
    "DIRECTION_SOURCE_CAVEAT",
    "LONG_TERM",
    "NO_BACKTEST_CAVEAT",
    "PAPER_EXPERIMENT_LINE",
    "LongTermDirection",
    "LongTermProfile",
    "contract_cost",
    "event_flatten_skips_same_day_lots_from_config",
    "long_term_budget",
    "passes_long_term_liquidity",
    "pick_contract",
    "profile_from_config",
    "profit_floor_from_config",
    "rank_contracts",
    "read_direction",
    "same_day_only_from_config",
    "stop_second_reading_from_config",
]

LONG_TERM = "long_term"
"""Written into every intent's ``meta`` (``strategy``, ``carried_by``, ``event_class``), the same
key MACD/RSI already uses, so both R16's carve-out and the engine's exit dispatch recognise a
long-term lot. Defined here AND, as a plain string literal (never imported, to keep
``tbot.risk.rules`` free of any dependency on this package and so avoid a circular import: rules
-> paper_trading.compute.long_term -> risk.rules would cycle through ``passes_long_term_liquidity`` if it ever
reused ``tbot.risk.rules.passes_liquidity``, which it deliberately does not), in
``tbot.risk.rules``. ``test_the_long_term_strategy_tag_is_the_same_string_everywhere`` holds the
two equal.
"""

DIRECTION_SOURCE_CAVEAT = (
    "direction source: this strategy's own short-horizon read of the move from the official "
    "open (the opening drive's rule, copied and decoupled 11 Nov 2026 -- not a better signal) "
    "-- UNPROVEN at this (multi-week) horizon; nothing in this repository has ever been graded "
    "that far out; a dedicated test (5-day momentum vs the next 10-20 days, n=100-167) found a "
    "clean null (docs/audit/research/long-term-signal-audit.md)."
)
"""The house caveat for every boot line, dashboard panel and doc that names this strategy's
direction source. Verbatim, not softened, per the task's instruction."""

# ---------------------------------------------------------------- the direction read's numbers
# SEGREGATION Group B (11 Nov 2026). Copied ONCE from the values the opening drive's own read ran
# on paper that day -- `opening_drive_move_threshold` 0.0015 (settings row and shipped default
# alike), `opening_drive_first_entry_min` 1, `opening_drive_end_min` 360, and its bar-age bound,
# which on the one-minute tape is three bars (`min(opening_drive_max_bar_age_s, 3 x the bar
# width)` = 180 s) -- and owned by THIS module from then on. Deliberately not read from those
# keys: that read is the coupling this cut removes (a value the drive's own tuning moves would
# move `long_term` too; `shadow_auto_promotion.CROSS_STRATEGY_READ_KEYS` existed because of it).
# Constants, not settings keys: making any of them a dial is a separate decision for the operator,
# and `long_term` is pinned off on a prod profile (`LONG_TERM_PINNED`), so no prod floor is lost.
# Pinned exactly by `tests/test_long_term_compute.py::
# test_long_terms_own_direction_numbers_are_pinned`.

DIRECTION_MOVE_THRESHOLD = 0.0015
"""The move from the official open that gives a direction: 0.15%, either way."""

DIRECTION_FIRST_ENTRY_MIN = 1.0
"""Minutes after the official open before a direction is read (09:31 ET on a full day)."""

DIRECTION_LAST_ENTRY_MIN = 360.0
"""Minutes after the official open after which no direction is read (15:30 ET on a full day), or
the session's own close if that is earlier (an early close, from the exchange calendar)."""

DIRECTION_MAX_BAR_AGE_BARS = 3
"""How many bar widths old the newest CLOSED bar may be (three minutes on the one-minute tape)."""

_MOVE_EPS = 1e-9
"""A move a rounding error under the threshold still reaches it (the drive's own tolerance)."""


@dataclass(frozen=True, slots=True)
class LongTermDirection:
    """This strategy's own direction reading for one cycle.

    ``direction`` is ``"up"`` (buy a call), ``"down"`` (buy a put) or ``None`` (no clear move to
    act on this cycle; this is a SLOW strategy -- a couple of fires a day at most -- so skipping a
    cycle, or a whole day, costs nothing). ``move`` is the fraction from the official open to the
    newest closed bar when it was measured, else ``None``. ``why`` says what decided it."""

    direction: str | None
    move: float | None
    why: str
    tape: BarSeries | None = field(default=None, compare=False, repr=False)
    """The one-minute series this reading was made from, handed on so the entry record of the buy
    (LONG-TERM-ENTRY-RECORD, 24 Nov 2026) is built from the SAME tape and never asks for a second one. ``None``
    unless ``tbot.app._long_term_direction`` sets it. Not part of equality and not read by :func:`read_direction`,
    which is unedited: nothing in a decision depends on it."""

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
    same_day_only: bool = False
    """Sell every lot the day it is bought (LONG-TERM-SAME-DAY, 18 Nov 2026): ``long_term_exits.
    decide`` gains its last rung and the engine refuses a new entry in the last minutes before the
    flatten. **Defaults to False when a profile is built directly** (a test, a replay, a hand-built
    value: those are the old overnight rule, unchanged); :func:`profile_from_config` reads the
    configuration, whose paper default is True."""
    event_flatten_skips_same_day_lots: bool = False
    """R17-EVERY-REPORT (21 Nov 2026): ``long_term_exits.decide`` does not event-flatten a lot that
    was opened TODAY (Eastern date), because the same-day sale sells it today. True only while the
    same-day sale is ON AND ``earnings_blackout_mode`` is ``same_day`` (the R17 same-day allowance,
    paper only): :func:`profile_from_config` reads both, so ``earnings_blackout_mode`` ``full`` (the
    rollback row of R17) restores the old flatten with it. **Defaults to False when a profile is
    built directly** (a test, a replay's hand-made value): the old rule, unchanged. A lot from an
    earlier day, or with no known fill time, is always flattened as before."""
    profit_floor_enabled: bool = False
    """LONG-TERM-PROFIT-FLOOR (24 Nov 2026): ``long_term_exits.decide``'s rung 7a is in play. **Defaults to False when a
    profile is built directly** (a test, a replay's hand-made value: no floor memory exists there, so the rung is inert
    anyway); :func:`profile_from_config` reads the configuration (:func:`profit_floor_from_config`)."""
    profit_floor_arm: float = 0.10
    """A lot is armed once a fresh printed bid has been at or above this fraction above the price paid."""
    profit_floor_level: float = 0.0
    """An armed lot is sold at the first later fresh printed bid at or below this fraction above the price paid (0.0, the
    built-in level, is the price paid itself; the settings row of 25 Nov 2026 holds 0.05, E2). Below :attr:`profit_floor_arm` by
    construction in :func:`profit_floor_from_config`."""
    stop_second_reading: bool = False
    """LONG-TERM-STOP-2READINGS (27 Nov 2026): ``long_term_exits.decide`` sells at the stop only at the SECOND fresh printed bid in a row
    at or under the line, or at once at :attr:`stop_hard_fraction`. **Defaults to False when a profile is built directly** (a test, a replay's
    hand-made value: no reading memory exists there, so the plain stop runs); :func:`profile_from_config` reads the configuration
    (:func:`stop_second_reading_from_config`), which switches itself OFF when the hard line is not above the stop."""
    stop_hard_fraction: float = 0.15
    """The hard line: a fresh printed bid at or under this fraction below the price paid sells at once, with no second reading."""


_RANGES: dict[str, tuple[float, float]] = {
    "long_term_capital_dollars": (0.0, 5000.0),
    "long_term_max_cost_per_contract": (10.0, 5000.0),
    "long_term_min_dte": (1.0, 120.0),
    "long_term_target_dte": (14.0, 90.0),
    "long_term_max_dte": (14.0, 120.0),
    TAKE_PROFIT_KEY: TAKE_PROFIT_RANGE,
    "long_term_stop_fraction": (0.10, 0.50),
    "long_term_max_hold_days": (14.0, 90.0),
    "long_term_event_flatten_lead_days": (1.0, 10.0),
    "long_term_profit_floor_arm": (0.03, 0.30),
    "long_term_profit_floor_level": (0.0, 0.10),
    "long_term_profit_floor_pause_min": (0.0, 60.0),
    "long_term_max_stops_per_day": (0.0, 10.0),
    "long_term_pause_after_stop_min": (0.0, 60.0),
    "long_term_first_entry_min": (1.0, 60.0),
    "long_term_stop_hard_fraction": (0.10, 0.50),
}
"""The reader's own lock, equal to the settings-row bounds (``config_table.BOUNDS``) and the
environment's (``config.LONG_TERM_RANGES``): a test holds the three together. A hand-built
configuration is checked here; a bad value falls back to the SHIPPED default and says so once,
never to whatever the bad value would have meant."""

_FIRES_KEY = "long_term_max_fires_per_day"
_FIRES_BOUND = 10
_SAME_DAY_KEY = "long_term_same_day_only"
_FLOOR_KEY = "long_term_profit_floor_enabled"
_FLOOR_ARM_KEY = "long_term_profit_floor_arm"
_FLOOR_LEVEL_KEY = "long_term_profit_floor_level"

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


def _take_profit(config: Mapping) -> float:
    """The take-profit fraction, read by the leaf function the cost gate's display shares (one source for the
    value: ``tbot.risk.long_term_take_profit``). A value it does not use is reported here, once, in the words
    :func:`_number` uses for every other dial."""
    def report(raw: object, default: float) -> None:
        if (TAKE_PROFIT_KEY, repr(raw)) not in _REPORTED:
            _REPORTED.add((TAKE_PROFIT_KEY, repr(raw)))
            low, high = _RANGES[TAKE_PROFIT_KEY]
            log.error("%s=%r is not a number from %s to %s; the long-term strategy uses the "
                      "shipped %s instead", TAKE_PROFIT_KEY, raw, low, high, default)

    return take_profit_fraction(config, report)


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


def same_day_only_from_config(config: Mapping) -> bool:
    """Whether ``config`` says a ``long_term`` lot is sold the day it is bought.

    A strict bool. A key the configuration lacks, or a value that is not a bool, is read as the
    SHIPPED default (True) and said once: the safer reading, the one that adds a sale, and the one
    ``config.LONG_TERM_SAME_DAY_PINNED`` holds on a prod profile. ``in`` is asked first so a
    frozen configuration (which raises on a missing key) answers the default too. Never raises."""
    default = bool(DEFAULTS[_SAME_DAY_KEY])
    try:
        raw = config[_SAME_DAY_KEY] if _SAME_DAY_KEY in config else default  # noqa: SIM401 -- a frozen configuration's .get raises on a missing key
    except Exception:
        raw = default
    if type(raw) is not bool:
        if (_SAME_DAY_KEY, repr(raw)) not in _REPORTED:
            _REPORTED.add((_SAME_DAY_KEY, repr(raw)))
            log.error("%s=%r is not true or false; the long-term strategy uses the shipped %s "
                      "instead", _SAME_DAY_KEY, raw, default)
        return default
    return raw


def event_flatten_skips_same_day_lots_from_config(config: Mapping) -> bool:
    """Whether a lot opened today is exempt from the event flatten under ``config``.

    True only when the same-day sale is ON (:func:`same_day_only_from_config`) AND the effective
    R17 mode is ``same_day``: the one reader of that key, :func:`tbot.data.events.
    earnings_blackout_mode`, which answers ``same_day`` for the exact paper profile and the exact
    word and ``full`` for everything else (a prod profile, a missing profile or key, ``Same_Day``,
    ``True``, ``None``). Unknown is not permission. The two keys are read with ``in`` first so a
    frozen configuration (which raises on a missing key) answers ``False`` instead of raising, and
    the reader is handed a plain two-key mapping. Never raises."""
    try:
        if not same_day_only_from_config(config):
            return False
        # lazy: `tbot.data.events` imports the news module
        from tbot.data.events import earnings_blackout_mode

        plain = {key: (config[key] if key in config else None)  # noqa: SIM401 -- a frozen configuration's .get raises on a missing key
                 for key in ("profile", "earnings_blackout_mode")}
        mode = earnings_blackout_mode(plain)          # the one reader of the key decides
        return mode == "same_day"
    except Exception:
        log.exception("could not read the R17 same-day mode for the long_term event flatten; the "
                      "event flatten applies to every lot")
        return False


def _floor_number(key: str, raw: object) -> float | None:
    """A floor dial as a number, or ``None`` when it is not one in its own range. Silent: the caller says why."""
    low, high = _RANGES[key]
    if (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw)
            or not low <= raw <= high):
        return None
    return float(raw)


def _floor_said(key: str, raw: object, why: str) -> None:
    if (key, repr(raw)) not in _REPORTED:
        _REPORTED.add((key, repr(raw)))
        log.error("%s=%r %s", key, raw, why)


def profit_floor_from_config(config: Mapping) -> tuple[bool, float, float]:
    """``(enabled, arm, level)`` of the profit floor under ``config`` (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026).

    **Unknown is not permission.** A configuration without the switch (a rule frozen before this key existed, a hand-built
    mapping) reads OFF, because the floor needs a memory only the live engine keeps and a replay must replay as frozen.
    ``in`` is asked first, because a frozen configuration RAISES on a missing key. A switch that is not a bool is the SHIPPED
    default (True) with one ERROR, as :func:`same_day_only_from_config` reads its own: the engine's second lock needs the
    exact ``True``, and a prod profile cannot hold it. An arm or a level that is not a number in its own range, or a level
    that is not below the arm, switches the floor OFF with one ERROR: a floor that sells in the cycle that armed it is not
    the rule. ``arm`` at or above ``long_term_take_profit_fraction`` is allowed and inert (the target sells first).
    Never raises."""
    default_arm = float(DEFAULTS[_FLOOR_ARM_KEY])
    default_level = float(DEFAULTS[_FLOOR_LEVEL_KEY])
    try:
        if _FLOOR_KEY not in config:
            return False, default_arm, default_level
        raw = config[_FLOOR_KEY]
        raw_arm = config[_FLOOR_ARM_KEY] if _FLOOR_ARM_KEY in config else default_arm  # noqa: SIM401 -- a frozen configuration's .get raises on a missing key
        raw_level = config[_FLOOR_LEVEL_KEY] if _FLOOR_LEVEL_KEY in config else default_level  # noqa: SIM401
    except Exception:
        return False, default_arm, default_level
    arm, level = _floor_number(_FLOOR_ARM_KEY, raw_arm), _floor_number(_FLOOR_LEVEL_KEY, raw_level)
    if type(raw) is not bool:
        _floor_said(_FLOOR_KEY, raw, "is not true or false; the long-term profit floor reads the shipped True, and "
                    "the engine runs it only on the exact boolean on the paper profile")
        raw = bool(DEFAULTS[_FLOOR_KEY])
    if raw is not True:
        return False, default_arm if arm is None else arm, default_level if level is None else level
    if arm is None:
        _floor_said(_FLOOR_ARM_KEY, raw_arm, f"is not a number from {_RANGES[_FLOOR_ARM_KEY][0]} to "
                    f"{_RANGES[_FLOOR_ARM_KEY][1]}; the long-term profit floor is OFF")
        return False, default_arm, default_level if level is None else level
    if level is None:
        _floor_said(_FLOOR_LEVEL_KEY, raw_level, f"is not a number from {_RANGES[_FLOOR_LEVEL_KEY][0]} to "
                    f"{_RANGES[_FLOOR_LEVEL_KEY][1]}; the long-term profit floor is OFF")
        return False, arm, default_level
    if not level < arm:
        _floor_said(_FLOOR_LEVEL_KEY, raw_level, f"is not below the arm {arm}; the long-term profit floor is OFF")
        return False, arm, level
    return True, arm, level


_SECOND_KEY = "long_term_stop_second_reading"
_HARD_KEY = "long_term_stop_hard_fraction"


def stop_second_reading_from_config(config: Mapping, stop_fraction: float) -> tuple[bool, float]:
    """``(on, hard_fraction)`` of the stop's second reading under ``config`` (LONG-TERM-STOP-2READINGS, 27 Nov 2026).

    **Unknown restrains, because the rule DELAYS a sale.** A configuration without the switch (a rule frozen before this key
    existed, a hand-built mapping) reads OFF: the plain stop. ``in`` is asked first, because a frozen configuration RAISES on a
    missing key. A switch that is not the exact boolean ``True`` reads OFF with one ERROR (the engine's own lock needs the exact
    ``True`` on the exact paper profile as well). A hard line that is not a number from 0.10 to 0.50 reads OFF with one ERROR.
    **A hard line that is not above the stop reads OFF with one ERROR that names both values**, once a boot for each pair: a later
    settings row for the stop (0.15 or 0.20, after the operator's review of Fri 4 Dec) with the hard line left at 0.15 must not
    leave a stop that waits at a line no lower than the stop. It is NOT a settings relation: a relation would refuse the row that
    breaks it, and that row is the operator's own stop row. Never raises."""
    default_hard = float(DEFAULTS[_HARD_KEY])
    try:
        if _SECOND_KEY not in config:
            return False, default_hard
        raw = config[_SECOND_KEY]
        raw_hard = config[_HARD_KEY] if _HARD_KEY in config else default_hard  # noqa: SIM401 -- a frozen configuration's .get raises on a missing key
    except Exception:
        return False, default_hard
    hard = _floor_number(_HARD_KEY, raw_hard)
    if raw is not True:
        if raw is not False:
            _floor_said(_SECOND_KEY, raw, "is not true or false; the long-term stop waits for no second reading (the plain stop runs)")
        return False, default_hard if hard is None else hard
    if hard is None:
        _floor_said(_HARD_KEY, raw_hard, f"is not a number from {_RANGES[_HARD_KEY][0]} to {_RANGES[_HARD_KEY][1]}; the long-term stop "
                    "waits for no second reading (the plain stop runs)")
        return False, default_hard
    if not hard > stop_fraction:
        _floor_said(f"{_HARD_KEY}/stop", f"{hard!r}/{stop_fraction!r}",
                    f"({_HARD_KEY}={hard!r}) is not above long_term_stop_fraction={stop_fraction!r}; the long-term stop waits for no "
                    "second reading (the plain stop runs). Raise the hard line above the stop, or leave the rule off")
        return False, hard
    return True, hard


def profile_from_config(config: Mapping) -> LongTermProfile:
    """The profile from ``config``. Never raises; a bad dial is the shipped default, a bad fires
    cap is zero entries."""
    floor_enabled, floor_arm, floor_level = profit_floor_from_config(config)
    stop_fraction = _number(config, "long_term_stop_fraction")
    second_on, hard_fraction = stop_second_reading_from_config(config, stop_fraction)
    return LongTermProfile(
        capital_dollars=_number(config, "long_term_capital_dollars"),
        max_cost_per_contract=_number(config, "long_term_max_cost_per_contract"),
        min_dte=int(_number(config, "long_term_min_dte")),
        target_dte=int(_number(config, "long_term_target_dte")),
        max_dte=int(_number(config, "long_term_max_dte")),
        take_profit_fraction=_take_profit(config),
        stop_fraction=stop_fraction,
        max_hold_days=int(_number(config, "long_term_max_hold_days")),
        max_fires_per_day=_fires_cap(config),
        event_flatten_lead_days=int(_number(config, "long_term_event_flatten_lead_days")),
        same_day_only=same_day_only_from_config(config),
        event_flatten_skips_same_day_lots=event_flatten_skips_same_day_lots_from_config(config),
        profit_floor_enabled=floor_enabled, profit_floor_arm=floor_arm, profit_floor_level=floor_level,
        stop_second_reading=second_on, stop_hard_fraction=hard_fraction,
    )


def read_direction(series: BarSeries | None, *, now: dt.datetime, config: Mapping,
                   venue_is_remote: bool | None) -> LongTermDirection:
    """This strategy's OWN direction for this cycle, from the shared one-minute tape.

    SEGREGATION Group B (11 Nov 2026): replaces ``direction_from_drive``, which took the opening
    drive's ``DriveReading`` -- a shadow strategy's belief -- and passed its ``.direction``
    through. This reads only market data (``series``, the tape every strategy may read), this
    strategy's own numbers (:data:`DIRECTION_MOVE_THRESHOLD` and siblings) and the bot-wide mode
    keys, never another strategy's reading or setting
    (``tests/test_long_term_cannot_read_a_shadow_strategys_decision.py``,
    ``tests/test_long_term_compute.py``).

    **A decoupling, not a better signal.** It is the drive's own rule, as it ran on paper on
    11 Nov 2026, so on the same tape it calls the same direction the drive's read handed this
    strategy; see the module docstring for why that rule is UNPROVEN at a multi-week horizon.

    The gates, in order, each a ``None`` direction with its reason:

    1. ``learning_mode`` off (live mode) and the shared money gate
       (:func:`tbot.compute.money_gate.real_money_refusal`: a prod profile, or dry run off with
       no reading of where orders go). The drive's read refused on all three, so this strategy
       never had a direction there; cutting the wire keeps that, it does not drop it.
    2. No session today (exchange calendar), or ``now`` outside :data:`DIRECTION_FIRST_ENTRY_MIN`
       to :data:`DIRECTION_LAST_ENTRY_MIN` after the official open (or past an early close).
    3. No bar stamped exactly at the official open -- never the earliest bar there is (unknown is
       not zero).
    4. No CLOSED bar from this session at most :data:`DIRECTION_MAX_BAR_AGE_BARS` widths old: a
       bar still forming is never read (a signal fires on a bar's close, CLAUDE.md section 5), a
       bar stamped after ``now`` is never read, and an unknown bar width refuses (which bar has
       closed cannot be told without it).
    5. ``|move| < DIRECTION_MOVE_THRESHOLD``, the move measured from the official open to the
       newest closed bar's close -- never from the previous close (the overnight gap is not a
       move this session made).

    Raises ``ValueError`` on a naive ``now`` (a guessed zone is how sessions end up an hour
    wrong); otherwise never raises. The caller (``tbot.app._long_term_intents``) is wrapped.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    local = now.astimezone(ET)

    def no(why: str, move: float | None = None) -> LongTermDirection:
        return LongTermDirection(direction=None, move=move, why=why)

    if not bool(config.get("learning_mode", True)):
        return no("live mode (learning_mode off): long_term is a paper experiment and reads no "
                  "direction on the main desk")
    refusal = real_money_refusal(dict(config), venue_is_remote=venue_is_remote)
    if refusal is not None:
        return no(f"money gate: {refusal}")

    session = session_for(local.date())
    if session is None:
        return no("the market is closed today")
    start = session.open + dt.timedelta(minutes=DIRECTION_FIRST_ENTRY_MIN)
    end = min(session.open + dt.timedelta(minutes=DIRECTION_LAST_ENTRY_MIN), session.close)
    if not (start <= local < end):
        return no(f"outside long_term's own {start.astimezone(ET):%H:%M}-"
                  f"{end.astimezone(ET):%H:%M} ET direction window")

    if series is None or not series.bars:
        return no("no one-minute bars this cycle")
    today = [b for b in series.bars
             if b.is_regular_session and b.ts.astimezone(ET).date() == local.date()]
    if not today:
        return no("no bars from this session")
    open_px = next((b.open for b in today
                    if b.ts.astimezone(ET) == session.open.astimezone(ET)), None)
    if open_px is None or not math.isfinite(open_px) or open_px <= 0.0:
        return no("no bar stamped at the official open, so there is no open to measure from")

    width = series.interval_s()
    if width is None or width <= 0:
        return no("the bar interval is unknown, so it cannot be told which bar has closed")
    closed = [b for b in today if b.ts + dt.timedelta(seconds=width) <= now]
    if not closed:
        return no("no closed bar from this session yet")
    newest = max(closed, key=lambda b: b.ts)
    age = (now - newest.ts).total_seconds()
    max_age = DIRECTION_MAX_BAR_AGE_BARS * width
    if age > max_age:
        return no(f"the newest closed bar is {age / 60:.1f} minutes old, past the "
                  f"{DIRECTION_MAX_BAR_AGE_BARS}-bar ({max_age / 60:.0f}-minute) limit")
    last = newest.close
    if last is None or not math.isfinite(last) or last <= 0.0:
        return no("the newest closed bar has no usable close")

    move = (last - open_px) / open_px
    if abs(move) + _MOVE_EPS < DIRECTION_MOVE_THRESHOLD:
        return no(f"{move:+.2%} from the {open_px:.2f} open is inside long_term's own "
                  f"+/-{DIRECTION_MOVE_THRESHOLD:.2%} threshold", move)
    direction = "up" if move > 0 else "down"
    return LongTermDirection(
        direction=direction, move=move,
        why=(f"{move:+.2%} from the {open_px:.2f} open clears long_term's own "
             f"+/-{DIRECTION_MOVE_THRESHOLD:.2%} threshold on a closed bar "
             f"{age / 60:.1f} minutes old"))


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
    (``tbot.shadow_learning.compute.opening_drive.DriveFilter.not_held``/``not_cooled_off``), and for the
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


def rank_contracts(quotes: Sequence[OptionQuote], direction: str, *, asof: dt.date,
                   config: Mapping, profile: LongTermProfile,
                   held: Collection[str] = (),
                   cooled_off: Mapping[str, object] | None = None,
                   limit: int) -> list[OptionQuote]:
    """The contracts :func:`pick_contract` would pick, in the order it would pick them, at most ``limit`` of
    them (LONG-TERM-GATE-FIRST-SHADOW, wave 3). Element 0 is the live pick itself.

    **Built on ``pick_contract`` and nothing else.** Each pass calls ``pick_contract`` with every contract
    ranked so far added to ``held``, so the live picker's hard constraints and its order are the ranking by
    construction, and ``pick_contract`` is not edited: "the live picker does not change" holds without a
    differential argument (``tests/test_long_term_rank_contracts.py`` still proves ``rank[0]`` is the pick,
    over a grid). **Cost, measured by the review of 22 Nov 2026** on synthetic books of live size (1,100 and
    1,400 quotes, the range ``chain_summary`` recorded on 19 and 20 Nov): the whole proposer costs a median
    12.6 to 16.5 ms a cycle with the record on, against 0.4 ms with it off. It is paid on every cycle with a live
    ``long_term`` pick, allowed or refused, because the ranking runs before the engine knows the verdict.

    Never raises (``pick_contract`` does not); ``[]`` when nothing survives, ``direction`` is not ``"up"`` or
    ``"down"`` or ``limit`` is not positive. ``held`` and ``cooled_off`` are the caller's and are not changed."""
    ranked: list[OptionQuote] = []
    seen = set(held or ())
    for _ in range(max(0, int(limit))):
        pick = pick_contract(quotes, direction, asof=asof, config=config, profile=profile,
                             held=seen, cooled_off=cooled_off)
        if pick is None:
            break
        ranked.append(pick)
        seen.add(pick.occ_symbol)
    return ranked
