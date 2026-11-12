"""The strategy space, live (STRATEGY-SPACE, 3 Nov 2026; docs/strategy-space.md sections 7, 9, 13, 14.1).

This module owns the per-process runtime and the three stages the composition root
(``tbot.app``) calls. It decides nothing about money by itself: every order it proposes is an
``OrderIntent`` that still faces the whole risk engine, and the bot's own exit ladder sells it.

**A paper-only experiment, not a measured edge.** The 18 signals are textbook rules written for
ETFs; the repository's own record is random entries losing about $4.58 a trade. The gate
(``strategy_space_min_trades`` closed trades, a Bonferroni-corrected lower bound above zero,
stability across folds) exists so the bot does not pay again to learn that, and it is expected to
refuse most or all sides on day one. Nothing here claims an edge.

The three stages, in the order a cycle runs them (``Application.run_once`` calls each in its own
``try``; none of them raises into the loop). The readings run just before the engine ticks (they
need this cycle's venue reading for the money gate) and the after-stage just after it:

1. :meth:`StrategySpaceRuntime.readings` -- after ``bar_stage.refresh(at)`` and before the engine
   proposes: build the closed-bar set (the Webull one-minute book, the earlier sessions the bar book
   holds on disk, and the vendor's DATED daily bars), evaluate all 18 specs, and keep this cycle's
   fires that are still inside their action window (section 2 rule 7) and not yet taken.
2. :meth:`StrategySpaceRuntime.intents` -- inside ``propose``, after the long-term strategy and in
   its own ``try``: the selector picks among the fires whose side has earned its place, and the
   pick becomes ONE ``OrderIntent`` for the contract the opening drive's own selection returns.
3. :meth:`StrategySpaceRuntime.after` -- every in-session cycle, EVEN WHEN the engine did not call
   ``propose`` (halted, too late to open, cooled off): step the open shadow trades through the real
   exit ladder, open one for each fire, append the fires to ``result.signal_readings``, write
   ``view.json``. Without this
   the shadow book would stop exactly when the bot stops trading, which is the 2 Nov failure the
   shadow book exists to end. It prices and sells a shadow trade only off a book THIS cycle can vouch
   for (:func:`_book_problem`): ``Engine.last_snapshot`` is replaced only by a real fetch, so after a
   failed fetch the same old book is handed to the stage every cycle and is judged at the cycle
   clock, not at its age when it was ingested. A cycle without such a book decides nothing and flags
   the open trades (a flagged trade is shown, never evidence).

**A deliberate departure from docs/strategy-space.md section 7 step 3**, which lets a switched-off
strategy space still open shadow trades and stop only afterwards: with ``strategy_space_enabled`` false
(and on any prod profile, which pins it false) this module reads nothing, tracks nothing and orders
nothing, because a prod profile must run none of an experiment that rests on no measured edge.
``strategy_space_mode: shadow`` is the setting that tracks without ordering. The boot line says which
switch stops what.

**Writers and readers (CLAUDE.md "upstream and downstream").** Inputs: the Webull bar book
(``bar_stage``, written by ``bar_stage.refresh`` each cycle), the bar recorder's files under
``<data_dir>/bars`` (read once per market date), the vendor's daily history (read hourly), the
committed evidence file ``strategy_space/evidence/backtest.json`` (re-read when its mtime moves) and
the chain snapshot the engine fetched. Outputs: ``<data_dir>/strategy_space/view.json`` (read by
``GET /api/strategies``), ``shadow.jsonl`` (the shadow book) and ``fires.json`` (the fires taken); the
order intent (read by the engine) and ``result.signal_readings`` (read by the signal-reading
recorder). Nothing is written anywhere else. **Across a restart:** the fire log and the shadow book
are files keyed on natural keys; the lots this strategy opened are re-derived from the ledger; the
view is rebuilt on the next cycle. **Per venue:** the strategy is one book, and ``real_money_refusal``
(the very question the drive and MACD/RSI ask) is checked before anything is read or ordered.

The other groups' functions (the signal library, the evidence gate, the selector, the shadow
book, the fire log) are named once, in :data:`LIBRARY`, and called through it; a test hands the
runtime a scripted one. Heavy collaborators of the contract-selection path (the drive's selection,
the repricer, the risk engine) are imported inside the functions that use them.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import math
import os
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, is_dataclass
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tbot.compute.timeto import market_date
from tbot.config import DEFAULTS, STRATEGY_SPACE_MODES, STRATEGY_SPACE_RANGES
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.strategy_space import bars as _bars
from tbot.shadow_learning.strategy_space import catalog as _catalog
from tbot.shadow_learning.strategy_space import evidence as _evidence
from tbot.shadow_learning.strategy_space import log as _fire_log
from tbot.shadow_learning.strategy_space import selector as _selector
from tbot.shadow_learning.strategy_space import shadow as _shadow
from tbot.shadow_learning.strategy_space import signals as _signals
from tbot.shadow_learning.strategy_space.types import (
    DAILY_ACT_AFTER,
    DAILY_ACT_UNTIL,
    DEFAULT_BOUND_Z,
    DEFAULT_MIN_FOLD_FRACTION,
    INTRADAY,
    INTRADAY_ACT_WINDOW,
    MIN_TRADES_FLOOR,
    SIDES,
    Bar,
    Fire,
    Reading,
    Side,
    SideEvidence,
    Tier,
)

log = logging.getLogger(__name__)

__all__ = [
    "STRATEGY",
    "STRATEGY_SPACE_CONFIDENCE",
    "CachedSideSamples",
    "SpaceSettings",
    "StageContext",
    "StrategySpaceRuntime",
    "completed_daily_bars",
    "settings_from_config",
    "write_json_atomic",
]

STRATEGY = "strategy_space"
"""Written into every intent's ``meta`` (``strategy``, ``carried_by``, ``event_class``) so the
learning loop, the promotion gate and the ledger grade this path on its own."""

STRATEGY_SPACE_CONFIDENCE = 0.55
"""The belief recorded behind an entry. Not a forecast and not an edge: the lowest confidence at
which this bot acts at all, the same constant the opening drive and MACD/RSI record. It is compared
with nothing; the capability ladder's ceiling still holds it down (``min`` with the level's)."""

OPEN_POSITION_LIMIT = 1
"""One strategy-space position at a time (docs/strategy-space.md section 9: bounds 1 to 1)."""

SLOW_STAGE_S = 2.0
"""A stage that takes longer than this is logged at WARNING: the cycle is sixty seconds."""

MINUTE_FEED_STALE_S = 180.0
"""The newest closed one-minute bar may have ended this long ago, in session, and no longer. A bar
is final five seconds after it ends and the loop runs every sixty, so a healthy feed is at most about
two minutes behind; past three the whole bar set is marked stale (``BarSet.stale``) and every side is
refused with the reason, rather than a stalled feed reading as a quiet market."""

BOOK_MAX_AGE_S = 120.0
"""The oldest a chain book may be, AT THE CYCLE CLOCK, and still price a shadow trade (an entry or an
exit decision): two sixty-second cycles. The book is replaced every in-session cycle, so a book older
than two cycles is one that was not replaced; the engine's own ``max_chain_staleness_s`` (1,200 s, R9's
limit for a real order) still applies when it is the tighter. The shadow book is EVIDENCE, and
evidence needs a tighter book than an order does (docs/strategy-space.md section 6: a trade on stale
quotes is flagged and excluded). Judged on :func:`_book_age_now_s`, never on the age at ingest."""

BOOK_REPLACED_SLACK_S = 1.0
"""A book ingested up to this long before the cycle began still counts as this cycle's: clock jitter
between the cycle clock and the wall clock the chain stamps its ingest with. A Webull book is stamped
with the wall clock AFTER its fetch, so a book fetched this cycle is stamped at or after the cycle
clock; a book the engine kept from an earlier cycle is stamped a whole fetch earlier than this
cycle's start."""

HISTORY_SESSIONS = 8
"""How many sessions of one-minute bars the recorder's files are asked for at boot and on each new
market date, TODAY included. The live book keeps five; these add the earlier ones the 60-minute
averages need at the open (SMA30 of hourly bars is 30 bars, about five sessions, and the book alone
holds only four finished ones at 09:31). Not twenty: the library reads its 20-session levels
(S-BRK20D) and its SMA50 (S-PULLBACK) from the DAILY series, and every session added is a thousand
bars the library re-aggregates every cycle (about a second for twenty-five)."""

DAILY_KEEP = 1000
"""The most recent completed daily rows handed to the library. The longest warm-up is 253 sessions
(S-MA63252D); a thousand also lets Wilder's weekly RSI forget its seed (13/14 per week over 200
weeks is 4e-7). The vendor sends ten years, and the library does work for every row."""

DAILY_REFRESH_S = 3600.0
DAILY_RETRY_S = 300.0
"""The daily history is asked for once an hour after a success and once in five minutes after a
failure, the cadence the regime read's own daily closes already keep."""

DAILY_CLOSE_TOLERANCE = 0.01
"""How far apart the vendor's last completed daily close and the Webull book's last one-minute close of
the same session may be (1%) before S-PULLBACK and S-BRK20D are refused. Those two compare a Webull
one-minute close with the vendor's DAILY levels -- two providers inside one comparison (CLAUDE.md
section 2) -- and the pre-registered daily source (docs/strategy-space.md section 13) is only as good as
the two agreeing on the price scale. A closing-auction print and the 15:59 bar's close differ by a few
cents on TSLA; a stale series, another symbol or an adjusted history differ by far more. A stated number,
not a tuned one: nothing was fitted to it."""

DAILY_CLOSE_WINDOW_MIN = 5
"""The Webull book's last bar of that session must end within this many minutes of the bell for the
comparison to mean anything; an earlier last bar (a recorder gap) is UNCHECKED, said so, not guessed."""

HISTORY_RETRY_S = 300.0
"""A failed read of the recorder's files is tried again after this long, not every cycle and not
tomorrow: a disk that said no at the open must not leave the hourly-average specs and the warm-up
without their earlier sessions all day (the daily source keeps the same five minutes)."""

DAILY_FINAL_MARGIN_S = 300.0
"""A daily row counts as a FINISHED bar only if it was fetched at least this long after its session
closed. The vendor's row for the session in progress carries the price so far, and a row fetched in
the minutes after the bell may still carry the last print before the closing auction; the clock alone
(``now`` past the close) cannot tell, because the cache keeps the row it fetched mid-session when the
next refresh fails (docs/strategy-space.md section 2 rule 2: a signal never reads a bar that is still
forming)."""

DAILY_CONTIGUITY_SESSIONS = 300
"""How many of the newest completed sessions are held against the exchange calendar for a hole. More
than the longest daily warm-up in the catalog (253 sessions, S-MA63252D; a test holds the two), so a
hole inside any average's span is seen; a hole older than that changes no signal's input and is not
a reason to refuse today's."""

SUBDIR = "strategy_space"
VIEW_FILE = "view.json"
SHADOW_FILE = "shadow.jsonl"
FIRES_FILE = "fires.json"
EVIDENCE_PATH = Path(__file__).resolve().parent / "evidence" / "backtest.json"
"""Where the committed backtest result lives, beside the package."""

LIBRARY = SimpleNamespace(
    # group G1: the closed bars, the catalog and the 18 signals
    from_bot_bars=_bars.from_bot_bars, build_barset=_bars.build_barset,
    SPECS=_catalog.SPECS, CATALOG=_catalog.CATALOG, BOT_STRATEGIES=_catalog.BOT_STRATEGIES,
    spec=_catalog.spec, entry=_catalog.entry,
    evaluate=_signals.evaluate, actionable_at=_signals.actionable_at,
    # group G3a: the evidence gate, the selector, the shadow book and the fire log
    load_backtest=_evidence.load_backtest, table=_evidence.table,
    pick=_selector.pick, rank=_selector.rank,
    ShadowBook=_shadow.ShadowBook, exit_decision=_shadow.exit_decision,
    StrategySpaceLog=_fire_log.StrategySpaceLog, signal_key=_fire_log.signal_key,
)
"""The other strategy-space groups' functions, by the names this module calls them, in ONE place.

The runtime reads every one of them through ``self.m`` so a test can hand it a scripted library
(``StrategySpaceRuntime(modules=...)``). Naming them here, at module level, is also what makes them
visible to the call-graph check that fails the build for a symbol nothing reaches
(``tests/test_a_guard_with_no_caller_did_not_fail_the_build.py``): a call through an injected
namespace is a call the graph cannot see."""

_DAILY_FRAMES = frozenset({"1d", "1w"})
_DAILY_AND_MINUTE = frozenset({"S-PULLBACK", "S-BRK20D"})
"""Specs whose rule reads the DAILY series although the bar that triggers them is a one-minute
close (docs/strategy-space.md section 3: "daily filter + 1-min", "daily level + 1-min"). When the
daily source is down these are refused with its reason, like the daily frames."""

_EVIDENCE_STATUS_WORDS = {
    "missing": "no backtest file",
    "unreadable": "the backtest file could not be read",
    "wrong_schema": "the backtest file has a schema this build does not know",
}


# ------------------------------------------------------------------------------------------
# small pure helpers
# ------------------------------------------------------------------------------------------
def _finite(value: Any) -> float | None:
    """A finite float, or ``None``. A bool is not a number here."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _iso(value: dt.datetime | None) -> str | None:
    """An aware timestamp in Eastern, or ``None``. A naive one is an error, never guessed."""
    if value is None:
        return None
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"timestamp must be timezone-aware: {value!r}")
    return value.astimezone(ET).isoformat()


def _json_safe(obj: Any) -> Any:
    """``obj`` as plain JSON: a NaN or an infinity is ``null``, a time is an Eastern ISO string.

    The page reads this file with a strict parser. ``json.dumps`` would otherwise write the bare
    word ``NaN``, which is not JSON, and one such value would blank the whole page.
    """
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, int):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dt.datetime):
        return obj.astimezone(ET).isoformat() if obj.tzinfo is not None else obj.isoformat()
    if isinstance(obj, dt.date):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        return _json_safe(asdict(obj))
    if isinstance(obj, Mapping):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in obj]
    return str(obj)


def write_json_atomic(path: str | os.PathLike[str], document: Any) -> bool:
    """Write ``document`` as JSON so a reader sees the old file or the new one, never half of one.

    A temporary file in the same directory, flushed and synced, then ``os.replace`` (atomic on one
    filesystem). Every NaN and infinity is written as ``null`` (:func:`_json_safe`) and a leftover
    one is refused by ``allow_nan=False`` rather than written. Returns ``False`` after logging when
    the disk refuses; never raises, because it runs inside a cycle.
    """
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(_json_safe(document), allow_nan=False, separators=(",", ":"))
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return True
    except (OSError, ValueError, TypeError) as exc:
        log.error("strategy space: could not write %s (%s: %s)", target, type(exc).__name__, exc)
        return False


# ------------------------------------------------------------------------------------------
# the chain book's age, at the cycle clock
# ------------------------------------------------------------------------------------------
def _book_age_now_s(snapshot: Any, at: dt.datetime) -> float:
    """A book's age at the cycle clock ``at``: its age at ingest plus the time since it was ingested.

    ``ChainSnapshot.data_age_s`` is fixed when the book is received, and ``Engine.last_snapshot`` is
    replaced only by a real fetch, so a book kept while the fetch fails keeps ageing and every reader
    that judges it by age must be told so. This is ``tbot.app._age_now`` (the rule ``get_marks``
    already follows: "the book's age NOW, not at ingest"), restated here because this module does not
    import the composition root; ``tests/test_strategy_space_wiring.py`` holds the two equal. Never
    smaller than the age at ingest, so a clock that went backwards cannot make a book fresher.
    """
    return float(snapshot.data_age_s) + max(0.0, (at - snapshot.ingest_ts).total_seconds())


def _book_problem(snapshot: Any, at: dt.datetime, config: Mapping[str, Any]
                  ) -> tuple[str, str] | None:
    """Why ``snapshot`` cannot price a shadow trade at the cycle clock ``at``, else ``None``.

    Returns ``(note, words)``: ``note`` is a stable sentence for the trade's own stale list (it is
    stored, and a note that changed every cycle would fill the list), ``words`` carries the numbers for
    the page and the entry's flag. Three different facts, checked in this order:

    * **absent** -- the cycle has no book at all;
    * **not replaced** -- the book was ingested before this cycle began, so this cycle's fetch gave
      nothing new and the engine kept the last one. Such a book is not this cycle's market at any
      age: the real engine opens nothing on a cycle like that, and the shadow book must not price a
      trade, or sell one, off it;
    * **too old** -- the book was taken this cycle and is still older than :data:`BOOK_MAX_AGE_S` or
      the engine's own ``max_chain_staleness_s``, whichever is tighter (a delayed feed).
    """
    if snapshot is None:
        return "no chain snapshot this cycle", "no chain snapshot this cycle"
    kept_s = (at - snapshot.ingest_ts).total_seconds()
    if kept_s > BOOK_REPLACED_SLACK_S:
        return ("the chain was not replaced this cycle",
                f"the chain was not replaced this cycle: the book held was ingested {kept_s:.0f}s "
                f"before the cycle began")
    limit = BOOK_MAX_AGE_S
    engine_limit = _finite(config.get("max_chain_staleness_s"))
    if engine_limit is not None:
        limit = min(limit, engine_limit)
    age = _book_age_now_s(snapshot, at)
    if age > limit:
        return ("the chain was over the age limit",
                f"the chain is {age:.0f}s old at the cycle clock, over the {limit:.0f}s limit")
    return None


# ------------------------------------------------------------------------------------------
# the configuration, as the reader holds it
# ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SpaceSettings:
    """The seven keys of docs/strategy-space.md section 9, as this reader holds them.

    Read from the configuration by :func:`settings_from_config`, which never trusts a value the
    settings table or an environment line could not have been bounded to: an unreadable one is
    replaced by the TIGHTER reading and the replacement is said in ``notes``.
    """

    enabled: bool
    mode: str
    max_fires_per_day: int
    max_open_positions: int
    min_trades: int
    bound_z: float
    min_fold_fraction: float
    notes: tuple[str, ...] = ()

    @property
    def acts(self) -> bool:
        """Whether this configuration may place an order: on, and in ``act`` mode."""
        return self.enabled and self.mode == "act"


_FIRES_BOUND = 15
"""The ceiling of ``strategy_space_max_fires_per_day`` (the settings row's bound is 0 to 15)."""


def _whole(value: Any) -> int | None:
    """A whole, non-negative, finite number as an int; ``None`` for anything else (a bool too)."""
    number = _finite(value)
    if number is None or number < 0.0 or number != int(number):
        return None
    return int(number)


def settings_from_config(config: Mapping[str, Any]) -> SpaceSettings:
    """Read the seven strategy-space keys off ``config``, tighter on anything unreadable.

    * ``enabled`` is on only when the value is the literal ``True`` (a ``1`` or a string is off).
    * ``mode`` is ``act`` or ``shadow``; anything else is ``shadow``, the reading that cannot order.
    * ``max_fires_per_day`` is a ceiling: an unreadable one (negative, NaN, fractional, a bool,
      text) is ZERO entries, never the shipped six; a value over 15 is held at 15.
    * ``max_open_positions`` is held at 1 (bounds 1 to 1): a source asking for more is told no.
    * ``min_trades`` cannot go below the repository's floor of 30 (CLAUDE.md section 5), nor over 500.
    * ``bound_z`` and ``min_fold_fraction`` outside their bounds are the pre-registered defaults.

    A key absent from the mapping is read as its shipped value, except ``enabled``, which absent is
    off. Never raises.
    """
    notes: list[str] = []
    enabled = config.get("strategy_space_enabled") is True

    raw_mode = config.get("strategy_space_mode", DEFAULTS["strategy_space_mode"])
    mode = raw_mode.strip().lower() if isinstance(raw_mode, str) else None
    if mode not in STRATEGY_SPACE_MODES:
        notes.append(f"strategy_space_mode={raw_mode!r} is not one of {list(STRATEGY_SPACE_MODES)}; "
                     f"read as 'shadow'")
        mode = "shadow"

    fires_raw = config.get("strategy_space_max_fires_per_day",
                           DEFAULTS["strategy_space_max_fires_per_day"])
    fires = _whole(fires_raw)
    if fires is None:
        notes.append(f"strategy_space_max_fires_per_day={fires_raw!r} is unreadable; "
                     f"read as 0 entries a day")
        fires = 0
    elif fires > _FIRES_BOUND:
        notes.append(f"strategy_space_max_fires_per_day={fires_raw!r} is over {_FIRES_BOUND}; "
                     f"held at {_FIRES_BOUND}")
        fires = _FIRES_BOUND

    open_raw = config.get("strategy_space_max_open_positions",
                          DEFAULTS["strategy_space_max_open_positions"])
    if _whole(open_raw) != OPEN_POSITION_LIMIT:
        notes.append(f"strategy_space_max_open_positions={open_raw!r}: the strategy space holds "
                     f"one position at a time; read as {OPEN_POSITION_LIMIT}")

    low, high = STRATEGY_SPACE_RANGES["strategy_space_min_trades"]
    trades_raw = config.get("strategy_space_min_trades", DEFAULTS["strategy_space_min_trades"])
    trades = _whole(trades_raw)
    if trades is None:
        notes.append(f"strategy_space_min_trades={trades_raw!r} is unreadable; read as the floor "
                     f"{MIN_TRADES_FLOOR}")
        trades = MIN_TRADES_FLOOR
    elif trades < max(int(low), MIN_TRADES_FLOOR):
        notes.append(f"strategy_space_min_trades={trades_raw!r} is under the floor of "
                     f"{MIN_TRADES_FLOOR}; read as {MIN_TRADES_FLOOR}")
        trades = MIN_TRADES_FLOOR
    elif trades > high:
        notes.append(f"strategy_space_min_trades={trades_raw!r} is over {int(high)}; read as "
                     f"{int(high)}")
        trades = int(high)

    z = _in_bounds(config.get("strategy_space_bound_z", DEFAULTS["strategy_space_bound_z"]),
                   "strategy_space_bound_z", DEFAULT_BOUND_Z, notes)
    fold = _in_bounds(
        config.get("strategy_space_min_fold_fraction", DEFAULTS["strategy_space_min_fold_fraction"]),
        "strategy_space_min_fold_fraction", DEFAULT_MIN_FOLD_FRACTION, notes)
    return SpaceSettings(enabled=enabled, mode=mode, max_fires_per_day=fires,
                         max_open_positions=OPEN_POSITION_LIMIT, min_trades=trades, bound_z=z,
                         min_fold_fraction=fold, notes=tuple(notes))


def _in_bounds(raw: Any, key: str, default: float, notes: list[str]) -> float:
    """``raw`` as a number inside ``key``'s range, else the pre-registered ``default`` (said in ``notes``).

    The caller reads the config key by a LITERAL name, so the promotion gate's fingerprint (an AST
    scan of the literal reads in this module) sees it."""
    low, high = STRATEGY_SPACE_RANGES[key]
    number = _finite(raw)
    if number is None or not (low <= number <= high):
        notes.append(f"{key}={raw!r} is outside {low} to {high}; read as the pre-registered "
                     f"{default}")
        return default
    return number


# ------------------------------------------------------------------------------------------
# the daily source: dated bars of COMPLETED sessions only
# ------------------------------------------------------------------------------------------
@lru_cache(maxsize=4096)
def _session(day: dt.date) -> Any:
    """``session_for`` memoised per day. The calendar rebuilds a pandas row and converts two
    timezones on every call, and its per-year schedule cache holds eight years: a pass over ten
    years of daily rows evicted a year on every step and cost seconds each cycle."""
    return session_for(day)


def completed_daily_bars(rows: Sequence[Any], now: dt.datetime, *,
                         fetched_at: dt.datetime | None = None) -> list[Any]:
    """The rows of ``rows`` whose session has CLOSED by ``now``, oldest first.

    ``rows`` are the vendor's dated daily rows (``tbot.data.bars.DailyBar``). A row dated today
    counts only after the session's close, 16:00 ET or the early close from the exchange calendar:
    the vendor may carry a session still in progress, and an unfinished bar read as a finished one
    is a signal on a close that has not happened (docs/strategy-space.md section 2 rule 2). A row
    dated in the future, or on a day the exchange was shut, is dropped. ``now`` must be aware.

    ``fetched_at`` is when the rows were taken from the vendor. Given, a row is final only if it was
    fetched at least :data:`DAILY_FINAL_MARGIN_S` after its session closed: a row fetched while the
    session formed stays a forming row after the clock passes the close, because nothing refreshed it.
    Left out (a hand-built call) only the clock is judged.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    out = []
    for row in sorted(rows, key=lambda r: r.day):
        session = _session(row.day)
        if session is None or now < session.close:
            continue
        if fetched_at is not None and (
                (fetched_at - session.close).total_seconds() < DAILY_FINAL_MARGIN_S):
            continue
        out.append(row)
    return out


def _daily_cross_check(daily_rows: Sequence[Any], minutes: Sequence[Any]) -> dict[str, Any] | None:
    """The vendor's last completed daily close against the Webull book's last close of that session.

    ``None`` when there are no daily rows (the daily source is down and its own reason is said). The
    answer is ``checked`` False with the reason when the Webull side cannot be read (no bar for that
    session, or its last bar ended more than :data:`DAILY_CLOSE_WINDOW_MIN` minutes before the bell):
    UNCHECKED, said and never passed. ``ok`` is False only when both closes are known and differ by more
    than :data:`DAILY_CLOSE_TOLERANCE`; ``reason`` then carries the refusal sentence both specs get.
    """
    if not daily_rows:
        return None
    row = daily_rows[-1]
    session = _session(row.day)
    base: dict[str, Any] = {"session": row.day.isoformat(), "vendor_close": row.close,
                            "webull_close": None, "diff": None, "tolerance": DAILY_CLOSE_TOLERANCE,
                            "checked": False, "ok": None, "reason": None}
    if session is None:
        return {**base, "reason": f"unchecked: the exchange calendar has no session on {row.day}"}
    last = None
    for bar in minutes:
        if session.open <= bar.ts < session.close and (last is None or bar.ts > last.ts):
            last = bar
    if last is None:
        return {**base, "reason": f"unchecked: no Webull one-minute bar for {row.day}"}
    ends = last.ts + dt.timedelta(minutes=1)
    if (session.close - ends).total_seconds() > DAILY_CLOSE_WINDOW_MIN * 60.0:
        return {**base, "webull_close": last.close, "reason": (
            f"unchecked: the Webull book's last bar of {row.day} ended {ends.astimezone(ET):%H:%M}, "
            f"over {DAILY_CLOSE_WINDOW_MIN} minutes before the close")}
    vendor, webull = _finite(row.close), _finite(last.close)
    if vendor is None or webull is None or vendor <= 0.0 or webull <= 0.0:
        return {**base, "webull_close": webull, "reason": (
            f"unchecked: a close of {row.day} is not a usable price (vendor {row.close!r}, Webull "
            f"{last.close!r})")}
    diff = abs(vendor - webull) / webull
    out = {**base, "webull_close": last.close, "diff": diff, "checked": True,
           "ok": diff <= DAILY_CLOSE_TOLERANCE}
    if not out["ok"]:
        out["reason"] = (
            f"cross-check: the vendor's daily close for {row.day} is {row.close:.2f} and the Webull "
            f"minute book's last close of that session is {last.close:.2f} ({diff:.1%} apart, over the "
            f"{DAILY_CLOSE_TOLERANCE:.1%} tolerance); a Webull minute close is not compared with this "
            f"vendor's daily levels while the two disagree")
    return out


def _missing_sessions(rows: Sequence[Any]) -> list[dt.date]:
    """The exchange sessions between the first and the last of ``rows`` (oldest first) with no row.

    The calendar is the exchange's (``session_for``), so a holiday or a weekend is not a hole. The
    newest session being absent is not found here: that is the lag check against the last completed
    session."""
    if len(rows) < 2:
        return []
    have = {r.day for r in rows}
    out: list[dt.date] = []
    day, last = rows[0].day, rows[-1].day
    while day <= last:
        if day not in have and _session(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def _last_completed_session(now: dt.datetime) -> dt.date | None:
    """The date of the most recent session whose close is at or before ``now``, or ``None``."""
    day = now.astimezone(ET).date()
    for _ in range(14):
        session = _session(day)
        if session is not None and session.close <= now:
            return day
        day -= dt.timedelta(days=1)
    return None


def _next_session_open(day: dt.date) -> dt.datetime | None:
    """The open of the first session strictly after ``day``, or ``None`` when the calendar is silent."""
    probe = day + dt.timedelta(days=1)
    for _ in range(10):
        session = _session(probe)
        if session is not None:
            return session.open
        probe += dt.timedelta(days=1)
    return None


class _DailySource:
    """The vendor's dated daily history, fetched hourly, filtered to completed sessions.

    ``fetch(now)`` returns the vendor's rows (``tbot.data.bars.DailyBar``) or an empty list on any
    failure; it is the accessor ``StockAnalysisBarClient.daily_bars`` in production. A success is
    reused for an hour and a failure is retried after five minutes, so a hung host is not asked
    every sixty seconds. With no fetcher (a hand-built runtime) the source says so and the daily
    specs are refused with that reason: dates are never guessed.

    The request is made by :meth:`refresh`, which the runtime exposes as ``refresh_daily`` for the
    loop's chart read to call; the stages never wait on a vendor. :meth:`rows` only reads what was
    fetched, unless asked to fetch too.
    """

    def __init__(self, fetch: Callable[[dt.datetime], Sequence[Any]] | None, *,
                 refresh_s: float = DAILY_REFRESH_S, retry_s: float = DAILY_RETRY_S) -> None:
        self._fetch = fetch
        self._refresh_s = refresh_s
        self._retry_s = retry_s
        self._rows: list[Any] = []
        self._fetched_at: dt.datetime | None = None
        self._failed_at: dt.datetime | None = None
        self._last_error: str | None = None

    def _due(self, now: dt.datetime) -> bool:
        if self._fetched_at is not None and (
                now - self._fetched_at).total_seconds() < self._refresh_s:
            return False
        return not (self._failed_at is not None
                    and (now - self._failed_at).total_seconds() < self._retry_s)

    def refresh(self, now: dt.datetime) -> None:
        """Ask the vendor if a fetch is due (hourly after a success, five minutes after a failure)."""
        if self._fetch is None or not self._due(now):
            return
        try:
            got = list(self._fetch(now) or ())
        except Exception as exc:                           # a source never stops a cycle
            log.exception("strategy space: the daily fetch raised")
            got, self._last_error = [], f"the daily fetch raised {type(exc).__name__}"
        if got:
            self._rows, self._fetched_at, self._failed_at = got, now, None
            self._last_error = None
        else:
            self._failed_at = now
            self._last_error = self._last_error or "the daily source returned nothing"

    def rows(self, now: dt.datetime, *, fetch: bool = True) -> tuple[list[Any], dict[str, Any]]:
        """``(completed rows, status)``. The status says why the daily specs are refused, if they are.

        ``fetch=False`` reads what :meth:`refresh` last brought and asks nobody (the readings stage,
        which runs before the engine ticks).
        """
        if self._fetch is None:
            return [], self._status(now, [], "no dated daily source is wired; the daily signals "
                                              "are refused rather than given guessed dates")
        if fetch:
            self.refresh(now)
        done = completed_daily_bars(self._rows, now, fetched_at=self._fetched_at)[-DAILY_KEEP:]
        reason: str | None = None
        missing = _missing_sessions(done[-DAILY_CONTIGUITY_SESSIONS:])
        expected = _last_completed_session(now)
        if not done:
            reason = (self._last_error or "no daily bars have been fetched yet")
        elif expected is not None and done[-1].day < expected:
            reason = (f"the daily source lags: its newest completed bar is {done[-1].day}, the "
                      f"last completed session is {expected}")
        elif missing:
            shown = ", ".join(d.isoformat() for d in missing[:5]) + (" ..." if len(missing) > 5 else "")
            reason = (f"the daily source is missing {len(missing)} session(s) inside its last "
                      f"{DAILY_CONTIGUITY_SESSIONS}: {shown}; an average or an RSI across the hole "
                      f"would span a different number of sessions")
        return done, self._status(now, done, reason, missing)

    def _status(self, now: dt.datetime, done: Sequence[Any], reason: str | None,
                missing: Sequence[dt.date] = ()) -> dict[str, Any]:
        dropped = sorted({r.day for r in self._rows} - {r.day for r in done})
        return {"ok": reason is None, "reason": reason, "sessions": len(done),
                "newest": done[-1].day.isoformat() if done else None,
                "fetched_at": self._fetched_at,
                "missing_sessions": [d.isoformat() for d in list(missing)[:20]],
                "in_progress_dropped": [d.isoformat() for d in dropped if d <= now.astimezone(ET).date()]}


def _daily_to_bars(rows: Sequence[Any]) -> list[Bar]:
    """Dated rows as closed daily bars: the session's open and close are the bar's start and end."""
    out: list[Bar] = []
    for row in rows:
        session = _session(row.day)
        if session is None:
            continue
        out.append(Bar(start=session.open, end=session.close, open=row.open, high=row.high,
                       low=row.low, close=row.close, volume=getattr(row, "volume", None)))
    return out


# ------------------------------------------------------------------------------------------
# the one-minute history the bar recorder holds on disk
# ------------------------------------------------------------------------------------------
class _MinuteHistory:
    """Earlier sessions of the Webull one-minute bars, loaded from the recorder's files.

    The live book keeps five sessions; S-BRK20D needs twenty. The files are the same source as the
    live trigger (``<data_dir>/bars/webull-YYYY-MM-DD.jsonl``, the real-time tier only), read at the
    clock of the cycle so a minute that was not final yet is not returned (``BarBook.load_bars`` is
    point-in-time). Loaded once per market date. A bad disk costs the history, never the cycle.
    """

    def __init__(self, book: Any | None, symbol: str, *, sessions: int = HISTORY_SESSIONS,
                 source: str = "webull") -> None:
        self._book = book
        self._symbol = symbol
        self._sessions = sessions
        self._source = source
        self._bars: dict[dt.datetime, Any] = {}
        self._loaded_for: dt.date | None = None
        self._failed_at: dt.datetime | None = None
        self.error: str | None = None
        self.sessions_loaded = 0

    def load(self, at: dt.datetime) -> None:
        """Read the earlier sessions once per market date; after a failure, again after
        :data:`HISTORY_RETRY_S` (not every cycle, and not only tomorrow)."""
        day = market_date(at)
        if self._loaded_for == day or self._book is None:
            self._loaded_for = day
            return
        if self._failed_at is not None and (at - self._failed_at).total_seconds() < HISTORY_RETRY_S:
            return
        started = time.monotonic()
        try:
            loaded = self._book.load_bars(self._symbol, "1m", self._source, as_of=at,
                                          sessions=self._sessions)
            self._bars = {b.ts: b for b in loaded}
            self.sessions_loaded = len({b.ts.astimezone(ET).date() for b in loaded})
            self.error, self._failed_at, self._loaded_for = None, None, day
            log.info("strategy space: %d one-minute bars from %d earlier sessions read from disk "
                     "in %.2fs", len(self._bars), self.sessions_loaded,
                     time.monotonic() - started)
        except Exception as exc:
            self._bars, self.sessions_loaded = {}, 0
            self.error = f"the bar recorder's files could not be read ({type(exc).__name__})"
            self._failed_at = at
            log.exception("strategy space: could not load the earlier sessions' bars; trying again "
                          "in %.0f minutes", HISTORY_RETRY_S / 60.0)

    def merged(self, live: Sequence[Any]) -> list[Any]:
        """Disk history and the live book as one oldest-first series; the live bar wins a tie."""
        by_ts = dict(self._bars)
        by_ts.update({b.ts: b for b in live})
        return [by_ts[ts] for ts in sorted(by_ts)]


# ------------------------------------------------------------------------------------------
# the evidence file
# ------------------------------------------------------------------------------------------
class _EvidenceCache:
    """The backtest result, loaded at boot and again whenever its modification time moves.

    A missing file is a visible status (``missing``), not an error: the strategy space then shows
    every box and buys nothing. ``load`` is the other group's reader, which never raises.
    """

    def __init__(self, path: Path, load: Callable[[Path], Any] | None) -> None:
        self.path = path
        self._load = load
        self._backtest: Any = None
        self._mtime: float | None = None
        self._loaded = False

    def get(self) -> Any:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            mtime = None
        if not self._loaded or mtime != self._mtime:
            self._backtest = self._load(self.path) if self._load is not None else None
            self._mtime, self._loaded = mtime, True
            log.info("strategy space: evidence file %s -> %s", self.path.name,
                     getattr(self._backtest, "status", "not loaded"))
        return self._backtest

    def cached_side_samples(self, strategy_id: str, side: Side, tier: Tier
                            ) -> CachedSideSamples | None:
        """This cycle's already-loaded backtest samples for one side's tier, read-only.

        TRADE-LEARNING-LOOP candidate framework (8 Nov 2026): the strategy_space candidate
        handler (``tbot.learning.parameter_candidates_strategy_space``) re-grades a side's
        evidence a second time with ONE parameter nudged (``strategy_space_bound_z`` or
        ``strategy_space_min_fold_fraction``), and must ride this cycle's own already-loaded
        backtest file, never read -- let alone re-parse -- it a second time on its own account.

        Reads ONLY ``self._backtest`` (whatever :meth:`get` last set, however long ago that
        was); never calls :meth:`get`, never touches ``self._load`` or ``self.path``, and so
        can NEVER trigger the fetch/parse :meth:`get` performs. If the file has moved on disk
        since the last :meth:`get`, this method is blind to that -- by design, since the whole
        point is to grade the candidate off the exact same inputs the real decision used this
        cycle, not a possibly-different second read.

        Returns ``None`` when nothing has been loaded yet, the loaded file's status is not
        ``"ok"``, or this ``(strategy_id, side)`` is absent from it -- the same "nothing is
        known" shape :func:`tbot.shadow_learning.strategy_space.evidence.table` gives such a side, never a
        guessed empty sample list (CLAUDE.md section 2: unknown is not zero).

        The OPTION tier's samples (``BacktestSide.samples_dollars``) never carry fold data (the
        gate's fold check applies to the underlying tier only -- see ``evidence.gate``), so
        ``fold_means``/``fold_counts`` are always ``None`` for ``tier="option"``. These are the
        backtest's OWN recorded-book samples only, never pooled with the live shadow book's
        closed trades the way the real decision's table is (``StrategySpaceRuntime.
        _compute_table``) -- pooling needs the shadow book's own state, which is a second,
        separate collaborator this read-only accessor deliberately does not reach into.
        """
        backtest = self._backtest
        if backtest is None or getattr(backtest, "status", None) != "ok":
            return None
        bt_side = backtest.sides.get((strategy_id, side))
        if bt_side is None:
            return None
        if tier == "option":
            return CachedSideSamples(samples=bt_side.samples_dollars, fold_means=None,
                                     fold_counts=None)
        if tier == "underlying":
            return CachedSideSamples(samples=bt_side.samples_bp, fold_means=bt_side.fold_means,
                                     fold_counts=bt_side.fold_counts)
        return None


@dataclass(frozen=True)
class CachedSideSamples:
    """One side's raw backtest samples for one tier, as cached by :class:`_EvidenceCache`.

    ``fold_means``/``fold_counts`` are always ``None`` for the option tier (the gate's fold
    check is underlying-tier only); for the underlying tier they are whatever the backtest file
    held (``None`` is itself meaningful there too -- "the file did not say", not "zero folds").
    """

    samples: tuple[float, ...]
    fold_means: tuple[float, ...] | None
    fold_counts: tuple[int, ...] | None


# ------------------------------------------------------------------------------------------
# the lots this strategy opened
# ------------------------------------------------------------------------------------------
def _lot_key(occ: str, filled_at: dt.datetime) -> str:
    if filled_at.tzinfo is None:
        raise ValueError("a lot's fill time must be timezone-aware")
    return f"{occ}|{filled_at.astimezone(dt.UTC).isoformat()}"


class _LotBook:
    """The entry fills the strategy space opened, in memory, re-derived from the ledger at boot.

    The one-position rule asks "does the book hold a lot this strategy opened?", and the book
    identifies a lot by its contract and the instant it was filled. This remembers those keys. It
    writes no file (the data directory holds three files and no more): after a restart
    :meth:`seed_from_ledger` finds them again from the ledger's ``order_events`` meta.
    """

    def __init__(self) -> None:
        self.lots: dict[str, dict[str, Any]] = {}

    def note_entry(self, occ: str, filled_at: dt.datetime, *, side: str, qty: int,
                   signal_key: str) -> bool:
        key = _lot_key(occ, filled_at)
        if key in self.lots:
            return False
        self.lots[key] = {"side": side, "qty": int(qty), "signal_key": signal_key}
        return True

    def open_position(self, portfolio: Any) -> str | None:
        """The contract of an open position holding a lot this strategy opened, else ``None``."""
        if portfolio is None:
            return None
        try:
            for pos in portfolio.open_positions:
                lots = [lot for lot in (getattr(pos, "lots", None) or ()) if lot.quantity > 0]
                stamps = [lot.filled_at for lot in lots] or [getattr(pos, "opened_at", None)]
                for filled_at in stamps:
                    if isinstance(filled_at, dt.datetime) and filled_at.tzinfo is not None \
                            and _lot_key(pos.occ_symbol, filled_at) in self.lots:
                        return str(pos.occ_symbol)
        except Exception:
            log.exception("strategy space: could not read the book for an open lot")
            return "unreadable book"            # unknown is not zero: it blocks a second entry
        return None

    def seed_from_ledger(self, conn: Any, note_fill: Callable[..., Any] | None = None) -> int:
        """Fold the ledger's strategy-space entry fills into this book. Never raises.

        ``note_fill`` (the fire log's) is called for each, so a fill the log file missed (a crash
        between the fill and the write) is known after a restart. Idempotent: the lot key is the
        fill. Returns the lots added.
        """
        added = 0
        try:
            rows = conn.execute(
                """SELECT e.payload_json, f.qty, f.filled_at, c.occ_symbol
                     FROM fill f
                     JOIN order_events e ON e.order_id = f.order_id
                     JOIN option_contract c ON c.contract_id = f.contract_id
                    """).fetchall()
        except Exception:
            log.exception("strategy space: could not read the ledger for its lots; the lot book "
                          "starts empty")
            return 0
        for payload, qty, filled_at, occ in rows:
            try:
                at = dt.datetime.fromisoformat(filled_at)
                if at.tzinfo is None or not occ or qty is None or qty <= 0:
                    continue
                meta = (json.loads(payload or "{}").get("meta") or {})
                if meta.get("carried_by") != STRATEGY:
                    continue
                info = meta.get(STRATEGY) or {}
                side = info.get("side") or ("call" if occ[-9:-8].upper() == "C" else "put")
                key = str(info.get("signal_key") or meta.get("signal_key") or "")
                if self.note_entry(occ, at, side=side, qty=int(qty), signal_key=key):
                    added += 1
                if note_fill is not None and key:
                    note_fill(signal_key=key, occ=occ, filled_at=at,
                              strategy_id=str(info.get("strategy_id") or ""), side=side)
            except (TypeError, ValueError, AttributeError):
                continue
        return added


# ------------------------------------------------------------------------------------------
# what the composition root hands a stage
# ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class StageContext:
    """The cycle's own objects, handed to a stage and never stored.

    ``float_in_force`` and ``underlying_age_s`` are VALUES computed by ``tbot.app`` with its own
    helpers (``_float_in_force``, ``underlying_age_s``), so this module neither imports the
    composition root nor holds a second copy of either.
    """

    config: Mapping[str, Any]
    state: Any
    bar_stage: Any = None
    result: Any = None
    snapshot: Any = None
    view: Any = None
    asof: dt.date | None = None
    float_in_force: float | None = None
    underlying_age_s: float | None = None


@dataclass
class _Probes:
    """Two questions only the engine can answer, wired by ``tbot.app.build`` once it exists.

    ``entry_key(intent, now)`` is the engine's own idempotency key for an entry (so a pre-check can
    ask whether the same contract, size and limit already filled today). ``risk_check(intent, now,
    snapshot)`` is the failing rule codes the risk engine would give a hypothetical order, or
    ``None`` when it would pass. ``exit_context(quote, snapshot, at)`` is what the engine knows about a
    held lot that a quote alone does not (the quote's age, the spot, the minute volatility, the spot
    trail's trend and the closed one-minute bars), as a ``shadow.ExitContext``, so a shadow trade is
    judged by the ladder fed exactly as a held lot is. Any may be ``None`` (a hand-built runtime): the
    answer is then "not checked" or "unknown", said in words or handled the way the engine handles an
    unknown (no trailing stop, no chart verdict), never a silent pass.
    """

    entry_key: Callable[[Any, dt.datetime], str] | None = None
    risk_check: Callable[[Any, dt.datetime, Any], str | None] | None = None
    exit_context: Callable[[Any, Any, dt.datetime], Any] | None = None


@dataclass
class _CycleReadings:
    """One cycle's reading of the strategy space."""

    at: dt.datetime
    day: dt.date
    settings: SpaceSettings
    note: str | None = None
    inert: bool = False
    """The strategy space is switched off or the money gate refused: nothing is read, tracked or
    ordered. A ``note`` without it (no bars, outside the session) leaves the open shadow trades to be
    stepped: their exits need only the chain."""
    error: str | None = None
    readings: dict[tuple[str, str], Reading] = field(default_factory=dict)
    fired: list[Fire] = field(default_factory=list)
    fires: list[Fire] = field(default_factory=list)
    expired: list[tuple[Fire, str]] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)
    table: Mapping[tuple[str, str], SideEvidence] = field(default_factory=dict)
    backtest: Any = None
    elapsed_s: float = 0.0
    picked: Fire | None = None


class _NoContract:
    """Why no contract could be bought for a direction this cycle."""

    def __init__(self, reason: str) -> None:
        self.reason = reason


@dataclass(frozen=True)
class _Candidate:
    """The contract the opening drive's own selection returns, priced as an order would be."""

    quote: Any
    limit: Any
    repriced: Any
    friction: float
    budget: float
    quote_age_s: float
    """The per-contract age an ENTRY reads (``ChainSnapshot.quote_age_for``): the worse-of the book's
    and any vendor stamp's age. Read once, in :meth:`StrategySpaceRuntime._select`, so the order, the
    risk probe and the page are judged on one number (and so the tree has one entry-side site)."""


def _direction(side: str) -> str:
    return "up" if side == "call" else "down"


# ------------------------------------------------------------------------------------------
# the runtime
# ------------------------------------------------------------------------------------------
class StrategySpaceRuntime:
    """One per process: the readings, the selector's inputs, the shadow book and the view.

    Built once in ``tbot.app.build`` and shared by the proposer closure (``intents``), the
    cycle stages (``readings``, ``after``) and the ledger hook (:meth:`note_order`). It holds no
    network client of its own: the daily fetcher and the bar recorder are handed in.
    """

    def __init__(self, data_dir: str | os.PathLike[str], *, symbol: str = "TSLA",
                 daily_fetch: Callable[[dt.datetime], Sequence[Any]] | None = None,
                 bar_book: Any | None = None, evidence_path: Path | None = None,
                 modules: Any | None = None, fire_log: Any | None = None,
                 shadow_book: Any | None = None) -> None:
        self.dir = Path(data_dir) / SUBDIR
        self.symbol = symbol
        self.probes = _Probes()
        self._modules = modules
        self._fire_log = fire_log
        self._shadow = shadow_book
        self._daily = _DailySource(daily_fetch)
        self._history = _MinuteHistory(bar_book, symbol)
        self._evidence_path = evidence_path or EVIDENCE_PATH
        self._evidence: _EvidenceCache | None = None
        self.lots = _LotBook()
        self.cycle: _CycleReadings | None = None
        self.last_pick: dict[str, Any] | None = None
        self.last_no_pick: str | None = None
        self._table_key: tuple | None = None
        self._table_backtest: Any = None
        self._table: Mapping[tuple[str, str], SideEvidence] = {}
        self._recorded_fires: set[str] = set()
        self._side_notes: dict[tuple[str, str], str] = {}
        self._possible: dict[str, dict[str, Any]] = {}
        self._timings: dict[str, float] = {}

    # ------------------------------------------------------------------ lazy collaborators
    @property
    def m(self) -> Any:
        """The other strategy-space groups' functions (:data:`LIBRARY`, or the scripted one a test injected)."""
        return LIBRARY if self._modules is None else self._modules

    @property
    def fire_log(self) -> Any:
        if self._fire_log is None:
            self._fire_log = self.m.StrategySpaceLog(self.dir / FIRES_FILE)
        return self._fire_log

    @property
    def shadow(self) -> Any:
        if self._shadow is None:
            self._shadow = self.m.ShadowBook(self.dir / SHADOW_FILE)
        return self._shadow

    @property
    def evidence(self) -> _EvidenceCache:
        if self._evidence is None:
            loader = getattr(self.m, "load_backtest", None)
            self._evidence = _EvidenceCache(self._evidence_path, loader)
        return self._evidence

    def boot_evidence(self, settings: SpaceSettings) -> dict[str, Any]:
        """The evidence file's status and the number of ELIGIBLE sides, for the boot line. Never raises."""
        try:
            backtest = self.evidence.get()
            table = self._compute_table(backtest, settings)
            eligible = sum(1 for ev in table.values() if getattr(ev, "status", None) == "ELIGIBLE")
            return {"status": getattr(backtest, "status", "unknown"),
                    "generated_at": getattr(backtest, "generated_at", None),
                    "git_sha": getattr(backtest, "git_sha", None), "eligible": eligible,
                    "sides": len(table), "path": str(self._evidence_path)}
        except Exception as exc:
            log.exception("strategy space: the evidence could not be summarised for the boot line")
            return {"status": f"error: {type(exc).__name__}", "generated_at": None,
                    "git_sha": None, "eligible": 0, "sides": 0, "path": str(self._evidence_path)}

    # ------------------------------------------------------------------ evidence table
    def _compute_table(self, backtest: Any, settings: SpaceSettings
                       ) -> Mapping[tuple[str, str], SideEvidence]:
        """The gate's verdict per side, recomputed only when an input changed (at most once a cycle)."""
        closed = list(self.shadow.closed_trades()) if self._shadow_ready() else []
        key = (len(closed), max((t.exit_at for t in closed if t.exit_at is not None), default=None),
               settings.bound_z, settings.min_trades, settings.min_fold_fraction)
        # The file's parse is compared by IDENTITY with the one held (not by `id()`, which a freed
        # object's successor can reuse): a reloaded file is a new object and recomputes the table.
        if backtest is not self._table_backtest or key != self._table_key:
            ids = [spec.strategy_id for spec in getattr(self.m, "SPECS", ())]
            self._table = self.m.table(
                backtest, closed, z=settings.bound_z, min_trades=settings.min_trades,
                min_fold_fraction=settings.min_fold_fraction, strategy_ids=ids)
            self._table_key, self._table_backtest = key, backtest
        return self._table

    def _shadow_ready(self) -> bool:
        try:
            return self.shadow is not None
        except Exception:
            return False

    # ------------------------------------------------------------------ stage 1: readings
    def readings(self, at: dt.datetime, ctx: StageContext) -> _CycleReadings:
        """Read the strategy space at ``at``: every spec on the closed bars, and this cycle's fires.

        Cached by ``at`` (the cycle clock), so the proposer and the after-stage reuse one reading.
        Refused, with the reason in ``note``, when the switch is off, the money gate refuses, the
        Webull bar book is not the deciding source, or no usable one-minute series exists. A failure
        is recorded in ``error`` and never raised.
        """
        if self.cycle is not None and self.cycle.at == at:
            return self.cycle
        if at.tzinfo is None:
            raise ValueError("the cycle clock must be timezone-aware")
        started = time.monotonic()
        cyc = _CycleReadings(at=at, day=market_date(at), settings=settings_from_config(ctx.config))
        for note in cyc.settings.notes:
            _say_once(note)
        try:
            hard = self._why_not_read(cyc.settings, ctx)
            if hard is not None:
                cyc.note, cyc.inert = hard, True
            elif (soft := self._not_read_now(ctx, at)) is not None:
                cyc.note = soft
            else:
                self._read_into(cyc, ctx)
        except Exception as exc:
            log.exception("strategy space: the readings stage failed")
            cyc.error = f"{type(exc).__name__}: {exc}"
        cyc.elapsed_s = time.monotonic() - started
        self._timings["readings_s"] = cyc.elapsed_s
        self.cycle = cyc
        if cyc.elapsed_s > SLOW_STAGE_S:
            log.warning("strategy space: readings took %.1fs, over the %.0fs allowance",
                        cyc.elapsed_s, SLOW_STAGE_S)
        return cyc

    def _why_not_read(self, settings: SpaceSettings, ctx: StageContext) -> str | None:
        """Why the strategy space must do NOTHING this cycle (off, or the money gate), else ``None``."""
        if not settings.enabled:
            return "switched off in configuration (strategy_space_enabled)"
        from tbot.compute.money_gate import real_money_refusal
        venue = getattr(ctx.state, "venue_status", None)
        refusal = real_money_refusal(dict(ctx.config), venue_is_remote=None if venue is None
                                     else bool(venue.remote))
        if refusal is not None:
            return f"money gate: {refusal}"
        return None

    def _not_read_now(self, ctx: StageContext, at: dt.datetime) -> str | None:
        """Why nothing is READ this cycle although the strategy space is on: no bars, no session."""
        stage = ctx.bar_stage
        mode = getattr(stage, "mode", "off") if stage is not None else "off"
        if mode != "on":
            return (f"the Webull bar book is {mode!r}, not 'on' (TBOT_WEBULL_BARS=on): the strategy "
                    f"space has no bars it may read, and reads no other provider")
        return self._outside_session(at)

    @staticmethod
    def _outside_session(at: dt.datetime) -> str | None:
        """Why ``at`` is not inside a regular session, or ``None``. Signals act in session only."""
        session = _session(market_date(at))
        if session is None:
            return "the exchange is closed today"
        if not (session.open <= at < session.close):
            return "outside the regular session"
        return None

    def _read_into(self, cyc: _CycleReadings, ctx: StageContext) -> None:
        at, m = cyc.at, self.m
        stage = ctx.bar_stage
        series = stage.trading_series("1m", at)
        if series is None or not len(series.bars):
            cyc.note = f"no usable Webull one-minute series ({stage.reason('1m', at)})"
            return
        self._history.load(at)
        minutes = self._history.merged(series.bars)
        daily_rows, daily_status = self._daily.rows(at, fetch=False)
        newest_end = _bar_end(series.bars[-1])
        lag = (at - newest_end).total_seconds() if newest_end is not None else math.inf
        stale = None if lag <= MINUTE_FEED_STALE_S else (
            f"the newest closed one-minute bar ended {lag:.0f}s ago (limit "
            f"{MINUTE_FEED_STALE_S:.0f}s)")
        barset = m.build_barset(m.from_bot_bars(minutes), _daily_to_bars(daily_rows),
                                now=at, stale=stale)
        try:
            cross = _daily_cross_check(daily_rows, minutes)
        except Exception as exc:        # an ancillary check never costs the cycle its readings
            log.exception("strategy space: the daily cross-check failed")
            cross = {"session": None, "vendor_close": None, "webull_close": None, "diff": None,
                     "tolerance": DAILY_CLOSE_TOLERANCE, "checked": False, "ok": None,
                     "reason": f"unchecked: the cross-check itself failed ({type(exc).__name__})"}
        cyc.inputs = {
            "minutes": {"live": len(series.bars), "total": len(minutes),
                        "history_sessions": self._history.sessions_loaded,
                        "history_error": self._history.error,
                        "newest_end": newest_end, "source": "webull", "stale": stale},
            "daily": {**daily_status, "cross_check": cross},
        }
        daily_ok = bool(daily_status["ok"])
        disagree = cross["reason"] if cross is not None and cross["ok"] is False else None
        backtest = self.evidence.get()
        cyc.backtest = backtest
        cyc.table = self._compute_table(backtest, cyc.settings)
        taken = self.fire_log.has_taken
        for spec in m.SPECS:
            depends_on_daily = (spec.timeframe in _DAILY_FRAMES
                                or spec.strategy_id in _DAILY_AND_MINUTE)
            try:
                call, put = m.evaluate(spec, barset)
            except Exception as exc:
                log.exception("strategy space: %s could not be evaluated", spec.strategy_id)
                call, put = (_refused(spec, side, f"error: {type(exc).__name__}: {exc}")
                             for side in SIDES)
            if depends_on_daily and not daily_ok:
                call, put = (_refused(spec, r.side, f"daily source: {daily_status['reason']}")
                             for r in (call, put))
            elif spec.strategy_id in _DAILY_AND_MINUTE and disagree is not None:
                call, put = (_refused(spec, r.side, disagree) for r in (call, put))
            for reading in (call, put):
                cyc.readings[(spec.strategy_id, reading.side)] = reading
                if not reading.fired or reading.bar_end is None:
                    continue
                fire = Fire(strategy_id=spec.strategy_id, side=reading.side,
                            bar_end=reading.bar_end, strength=reading.strength, note=reading.note)
                cyc.fired.append(fire)
                if taken(m.signal_key(fire)):
                    cyc.expired.append((fire, self._why_taken()))
                    continue
                why = self._why_not_actionable(spec, fire, at)
                if why is None:
                    cyc.fires.append(fire)
                else:
                    cyc.expired.append((fire, why))

    def _why_taken(self) -> str:
        """Why the fire log says a fire is taken: it was, or the log cannot be read and an unreadable
        log answers yes to every question (a duplicate order costs more than a missed one)."""
        if getattr(self.fire_log, "readable", True):
            return "already taken"
        return (f"the fire log is unreadable, so every fire counts as already taken "
                f"({getattr(self.fire_log, 'unreadable_reason', None) or 'no reason recorded'})")

    def _why_not_actionable(self, spec: Any, fire: Fire, at: dt.datetime) -> str | None:
        """``None`` when ``fire`` may be acted on at ``at``; else why not (section 2 rule 7).

        An intraday event is actionable for two minutes after its bar closes. A daily or weekly
        event is actionable on the NEXT session from 09:45 to 10:00 ET, never before and never
        after: a stale signal is not bought late, because the backtest measured the entry at the
        window's start. The window start comes from ``signals.actionable_at`` (the one function the
        backtest also uses) and is checked against the declared 09:45 here.
        """
        start = self.m.actionable_at(spec, fire, next_session_open=_next_session_open)
        if start is None:
            return "the exchange calendar gave no action time"
        if spec.timeframe in INTRADAY:
            end = start + INTRADAY_ACT_WINDOW
            label = "its 2-minute window"
        else:
            local = start.astimezone(ET)
            if local.time() != DAILY_ACT_AFTER:
                return f"the action time {local:%H:%M} is not the declared {DAILY_ACT_AFTER:%H:%M}"
            end = dt.datetime.combine(local.date(), DAILY_ACT_UNTIL, tzinfo=ET)
            label = f"its {DAILY_ACT_AFTER:%H:%M}-{DAILY_ACT_UNTIL:%H:%M} window"
        if at < start:
            return f"before {label} (opens {start.astimezone(ET):%a %H:%M})"
        if at >= end:
            return f"after {label} (closed {end.astimezone(ET):%a %H:%M}); an expired signal is not bought late"
        return None

    # ------------------------------------------------------------------ stage 2: intents
    def intents(self, ctx: StageContext) -> list[Any]:
        """The strategy space's proposal for this cycle: one ``OrderIntent`` at most, or none.

        Timed like the other two stages (:data:`SLOW_STAGE_S`); the decision itself is in
        :meth:`_intents`.
        """
        started = time.monotonic()
        try:
            return self._intents(ctx)
        finally:
            elapsed = time.monotonic() - started
            self._timings["intents_s"] = elapsed
            if elapsed > SLOW_STAGE_S:
                log.warning("strategy space: the proposer took %.1fs, over the %.0fs allowance",
                            elapsed, SLOW_STAGE_S)

    def _intents(self, ctx: StageContext) -> list[Any]:
        """The decision behind :meth:`intents`.

        The order of the gates is the order of what is cheapest and most decisive; each refusal is
        written to ``last_no_pick`` (the view reads it) and, by the caller, to the cycle's errors.
        The selector is the only judge of which side may be bought and which is best; this method
        adds the hard constraints it cannot see, BEFORE the final ranking: a side with no contract
        the account can buy is dropped and the selector is asked again ("rank only what you can
        buy"), and an order the engine's own idempotency would swallow is refused by name.
        Never raises past the caller's guard.
        """
        result = ctx.result
        cyc = self.readings(result.at, ctx)
        settings = cyc.settings

        def refuse(why: str) -> list[Any]:
            self.last_no_pick = why
            return []

        if cyc.note is not None:
            return refuse(cyc.note)
        if cyc.error is not None:
            return refuse(f"the readings stage failed ({cyc.error})")
        from tbot.compute.money_gate import real_money_refusal
        venue = getattr(ctx.state, "venue_status", None)
        money = real_money_refusal(dict(ctx.config), venue_is_remote=None if venue is None
                                   else bool(venue.remote))
        if money is not None:
            return refuse(f"money gate: {money}")
        if not settings.acts:
            return refuse("mode is 'shadow': every signal is evaluated and shadow-tracked, none is "
                          "ordered")
        if not cyc.fires:
            return refuse("no strategy fired inside its window")
        portfolio = getattr(ctx.state, "portfolio", None)
        open_lot = self.lots.open_position(portfolio)
        fires_today = self.fire_log.fires_on(cyc.day)
        remaining = list(cyc.fires)
        candidates: dict[str, Any] = {}
        skipped: list[str] = []
        pick: Any = None
        for _ in range(len(SIDES) + 1):
            pick = self.m.pick(
                remaining, cyc.table, enabled=settings.enabled, mode=settings.mode,
                open_lot=open_lot is not None, fires_today=fires_today,
                cap=settings.max_fires_per_day)
            if not hasattr(pick, "fire"):                          # a NoPick
                return refuse(_no_pick_reason(pick, open_lot))
            direction = _direction(pick.fire.side)
            if direction not in candidates:
                candidates[direction] = self._candidate(ctx, direction, real=True)
            found = candidates[direction]
            if isinstance(found, _Candidate):
                collision = self._collides(ctx, pick, found)
                if collision is None:
                    break
                found = _NoContract(collision)
                candidates[direction] = found
            # no contract for this direction: drop its fires and let the selector choose again
            remaining = [f for f in remaining if _direction(f.side) != direction]
            skipped.append(f"{pick.fire.strategy_id} {pick.fire.side} was an eligible fire and "
                           f"cannot be bought: {found.reason}")
            if not remaining:
                return refuse("; ".join(skipped))
        else:                                                      # pragma: no cover - bounded loop
            return refuse("the selection did not settle")
        out = self._build_intent(ctx, cyc, pick, candidates[_direction(pick.fire.side)])
        if out and self.last_pick is not None and skipped:
            self.last_pick["skipped"] = skipped
        return out

    def _build_intent(self, ctx: StageContext, cyc: _CycleReadings, pick: Any,
                      cand: _Candidate) -> list[Any]:
        from tbot.compute.decision import sized_for_level
        from tbot.risk.order import Leg, OrderIntent, Side

        result, config = ctx.result, ctx.config
        fire, evidence = pick.fire, pick.evidence
        key = self.m.signal_key(fire)

        def refuse(why: str) -> list[Any]:
            self.last_no_pick = f"{fire.strategy_id} {fire.side}: {why}"
            return []

        if self.fire_log.has_taken(key):
            return refuse("this exact signal was already taken")
        score = _finite(getattr(evidence, "score", None))
        if score is None:
            return refuse("the side is eligible but carries no finite score")
        qty = sized_for_level(1, result.level)
        if qty <= 0:
            return refuse(f"the capability ladder's level {result.level} sizes it to {qty}")
        view = ctx.view
        accuracy = view.accuracy if view is not None else None
        if accuracy is None:
            return refuse("this cycle has no data-quality assessment to price against")
        if not accuracy.is_tradeable:
            return refuse(f"data accuracy {accuracy.score:.0%} is too low to price a trade")
        snapshot, quote, el, rp = ctx.snapshot, cand.quote, cand.limit, cand.repriced
        now = snapshot.ingest_ts
        confidence = min(STRATEGY_SPACE_CONFIDENCE, float(result.level.confidence_ceiling))
        vols = view.vols if view is not None else None
        vr = vols.get(quote.expiry) if vols else None
        vol_meta = None if vr is None else {
            "richness": str(vr.richness), "implied": vr.implied,
            "realised": vr.realised, "premium": vr.premium}
        info = {"strategy_id": fire.strategy_id, "side": fire.side,
                "bar_end": _iso(fire.bar_end), "tier": getattr(evidence, "tier", None),
                "n": getattr(evidence, "n", None), "score": score, "signal_key": key,
                # RAW-FEATURE-CAPTURE-SS, 8 Nov 2026: the raw reading behind this pick, for the
                # learning loop's own flattener (`tbot.learning.shadow._decision_features`) to
                # record as its own sibling table's ss_* columns -- never re-derived here, read
                # straight off the same `fire`/`evidence` this function already has. `n`/`score`
                # above already supply the raw `SideEvidence` fields that flattener reads for
                # its own ss_n/ss_score; only `strength`/`bound`/`mean`/`sd` are new in this dict.
                "strength": _finite(getattr(fire, "strength", None)),
                "bound": _finite(getattr(evidence, "bound", None)),
                "mean": _finite(getattr(evidence, "mean", None)),
                "sd": _finite(getattr(evidence, "sd", None))}
        intent = OrderIntent(
            legs=[Leg(quote=quote, side=Side.BUY)],
            quantity=qty,
            limit_price=el.price,
            submitted_at=now,
            profit_target=cand.friction * config["target_friction_multiple"],
            quote_age_s=cand.quote_age_s,
            underlying_age_s=ctx.underlying_age_s if ctx.underlying_age_s is not None
            else snapshot.data_age_s,
            meta={"strategy": STRATEGY, "carried_by": STRATEGY, "event_class": STRATEGY,
                  "limit_basis": el.basis, "limit_recorded": el.recorded,
                  "limit_shift": el.shift, "confidence": confidence, "volatility": vol_meta,
                  "agreement": "single",
                  "headline": f"strategy space {fire.side}: {fire.strategy_id} "
                              f"({getattr(evidence, 'tier', '?')} tier, n={getattr(evidence, 'n', '?')})",
                  "signal_key": key,
                  "repriced": {quote.occ_symbol: rp.theo},
                  "greeks": {"delta": quote.delta, "theta": quote.theta,
                             "vega": quote.vega if quote.vega_known else None,
                             "iv": quote.iv if quote.iv_known else None},
                  STRATEGY: info,
                  "factors": {STRATEGY: score}},
        )
        cyc.picked = fire
        self.last_pick = {**info, "occ": quote.occ_symbol, "limit": el.price, "quantity": qty,
                          "at": result.at}
        self.last_no_pick = None
        return [intent]

    def _collides(self, ctx: StageContext, pick: Any, cand: _Candidate) -> str | None:
        """Why the engine would swallow this order as the one it already filled today, or ``None``.

        The engine's idempotency key ignores the proposer: the same session, contract, size and
        limit returns the order already filled and books nothing. A DIFFERENT fire reaching the
        same contract at the same limit would be sent, handed the old order back, and counted as
        nothing, silently. It is refused here by name instead, so the view says why.
        """
        probe = self.probes.entry_key
        portfolio = getattr(ctx.state, "portfolio", None)
        if probe is None or portfolio is None:
            return None
        try:
            from tbot.compute.decision import sized_for_level
            from tbot.risk.order import Leg, OrderIntent, Side
            qty = sized_for_level(1, ctx.result.level)
            draft = OrderIntent(legs=[Leg(quote=cand.quote, side=Side.BUY)], quantity=qty,
                                limit_price=cand.limit.price,
                                submitted_at=ctx.snapshot.ingest_ts, profit_target=0.0,
                                quote_age_s=0.0, underlying_age_s=0.0, meta={})
            base = probe(draft, ctx.result.at).rsplit("#", 1)[0]
            if portfolio.booked_under(base + "#"):
                return (f"the identical contract, size and limit ({cand.quote.occ_symbol} x{qty} "
                        f"at ${cand.limit.price:.2f}) already filled today, so the engine would "
                        f"hand that order back and book nothing")
        except Exception:
            log.exception("strategy space: the duplicate-order pre-check failed")
            return "the duplicate-order pre-check failed, so no order is sent on a guess"
        return None

    # ------------------------------------------------------------------ the contract
    def _candidate(self, ctx: StageContext, direction: str, *, real: bool) -> _Candidate | _NoContract:
        """The contract the opening drive's selection returns for ``direction``, priced like an order.

        Exactly the MACD/RSI recipe (``tbot.app._macd_rsi_intents``): a ``DriveReading`` whose
        direction is the signal's into ``select_contract``, with the drive's budget, the cost gate
        applied before ranking, then ``reprice`` and ``entry_limit`` and the friction line. ``real``
        passes the book's held contracts and the engine's re-buy cool-offs (a real order must not
        pick what the engine will refuse); a shadow or "possible buy" asks the pure book question.
        Never raises: a failure is a reason.
        """
        try:
            return self._select(ctx, direction, real=real)
        except Exception as exc:
            log.exception("strategy space: contract selection failed")
            return _NoContract(f"contract selection failed ({type(exc).__name__}: {exc})")

    def _select(self, ctx: StageContext, direction: str, *, real: bool) -> _Candidate | _NoContract:
        from tbot.compute.contract_selection import (
            DriveReading,
            drive_budget,
            drive_funnel,
            select_contract,
        )
        from tbot.compute.drive_next_best import held_contracts
        from tbot.compute.marketview import entry_limit
        from tbot.compute.repricer import reprice
        from tbot.risk.portfolio import affordable_cap

        snapshot, view, config, state = ctx.snapshot, ctx.view, ctx.config, ctx.state
        if snapshot is None:
            return _NoContract("no chain snapshot this cycle")
        if view is None:
            return _NoContract("no market view this cycle to price against")
        asof = ctx.asof or market_date(snapshot.ingest_ts)
        surface, vols = view.surface, view.vols
        now = snapshot.ingest_ts
        portfolio = getattr(state, "portfolio", None)
        budget = drive_budget(config, affordable_cap(config, portfolio,
                                                     getattr(state, "marks", None)),
                              ctx.float_in_force)
        held = held_contracts(portfolio) if real else None
        cooled = dict(getattr(ctx.result, "cooled_off", None) or {}) if real else None
        at = (ctx.result.at if ctx.result is not None else now).astimezone(ET)
        reading = DriveReading(at=at, fires=True, in_window=True, direction=direction, move=None,
                               session_open=None, last=None,
                               why=f"strategy space {_side_of(direction)} signal")

        def offer(q: Any) -> Any:
            try:
                rq = reprice(q, surface=surface, live_spot=snapshot.spot, asof=asof,
                             staleness_s=snapshot.data_age_s, now=now)
                if rq is None:
                    return None
                return entry_limit(rq, view.mark(q.occ_symbol) if view is not None else None)
            except Exception:
                log.warning("strategy space: could not price %s against the budget; judged on its "
                            "recorded ask", getattr(q, "occ_symbol", q), exc_info=True)
                return None

        def offered_price(q: Any) -> float | None:
            el0 = offer(q)
            return None if el0 is None else el0.price

        kwargs = dict(asof=asof, config=config, vols=vols, budget=budget, offered=offered_price,
                      held=held, cooled_off=cooled, float_in_force=ctx.float_in_force)
        quote = select_contract(snapshot, reading, **kwargs)
        if quote is None:
            try:
                sentence = drive_funnel(snapshot, reading, **kwargs).sentence()
            except Exception:
                log.warning("strategy space: could not count the selection funnel", exc_info=True)
                sentence = "no contract passed the opening drive's filters"
            return _NoContract(sentence)
        rp = reprice(quote, surface=surface, live_spot=snapshot.spot, asof=asof,
                     staleness_s=snapshot.data_age_s, now=now)
        if rp is None:
            return _NoContract(f"{quote.occ_symbol} could not be repriced")
        mark = view.mark(quote.occ_symbol)
        el = entry_limit(rp, mark, max_cost=budget)
        if el is None:
            over = entry_limit(rp, mark)
            return _NoContract(
                f"{quote.occ_symbol}'s {over.basis} limit ${over.price * 100.0:.2f} is over the "
                f"${budget:.2f} budget" if over is not None
                else f"{quote.occ_symbol} is offered above fair value")
        friction = quote.round_trip_friction()
        if friction is None:
            return _NoContract(f"{quote.occ_symbol}'s round-trip friction is unknown (no usable "
                               f"bid/ask), so the cost of the trade cannot be measured")
        return _Candidate(quote=quote, limit=el, repriced=rp, friction=friction, budget=budget,
                          quote_age_s=snapshot.quote_age_for(quote))

    # ------------------------------------------------------------------ stage 3: after
    def refresh_daily(self, now: dt.datetime, config: Mapping[str, Any]) -> None:
        """Ask the vendor for the dated daily history if one is due (hourly; five minutes after a
        failure). Called from the loop's one place that already asks the daily vendor, the chart
        read (``get_regime``), and there only while the Webull bar book is on (this strategy space
        reads no other provider's bars), so the stages here never wait on a vendor. A strategy space
        that is switched off (a prod profile) asks nobody. Never raises."""
        try:
            if settings_from_config(config).enabled:
                self._daily.refresh(now)
        except Exception:
            log.exception("strategy space: the daily refresh failed")

    def needs_market_view(self, config: Mapping[str, Any], at: dt.datetime) -> bool:
        """Whether the after-stage will price anything this cycle, so the caller builds the market
        view for it: the strategy space is on and the clock is inside a session. A switched-off or
        out-of-session cycle writes its page without one, and a prod host never builds a view for
        a strategy it runs off."""
        return settings_from_config(config).enabled and self._outside_session(at) is None

    def after(self, ctx: StageContext) -> None:
        """Open shadow trades, step the open ones, record the fires and write ``view.json``.

        Runs on EVERY in-session cycle, including those where the engine returned before the
        proposer. Each sub-step is guarded on its own, so one failing step costs only itself and
        the view is still written; nothing here raises into the cycle.
        """
        started = time.monotonic()
        result = ctx.result
        at = result.at
        try:
            cyc = self.readings(at, ctx)
        except Exception as exc:
            log.exception("strategy space: no readings for the after-stage")
            cyc = _CycleReadings(at=at, day=market_date(at), settings=settings_from_config(ctx.config),
                                 error=f"{type(exc).__name__}: {exc}")
        session = _session(market_date(at))
        in_session = session is not None and session.open <= at < session.close
        if in_session:
            readable = cyc.note is None and cyc.error is None
            steps = [] if cyc.inert else [("step", self._step_shadows)]
            if readable:
                # Exits before entries, as the engine does: a trade opened this cycle is first
                # judged by the NEXT cycle's quotes, never by the very book it was opened at.
                steps += [("open", self._open_shadows),
                          ("readings", self._append_signal_readings),
                          ("possible", self._price_possible_buys)]
            else:
                self._possible = {}             # a price from a cycle that no longer holds is not shown
            for name, step in steps:
                try:
                    step(ctx, cyc)
                except Exception:
                    log.exception("strategy space: the %s step failed; the view is still "
                                  "written", name)
            try:
                self._write_view(ctx, cyc)
            except Exception:
                log.exception("strategy space: the view was not written")
        elapsed = time.monotonic() - started
        self._timings["after_s"] = elapsed
        if elapsed > SLOW_STAGE_S:
            log.warning("strategy space: the after-stage took %.1fs, over the %.0fs allowance",
                        elapsed, SLOW_STAGE_S)


    def _fresh(self, ctx: StageContext, cyc: _CycleReadings) -> str | None:
        """Why the chain cannot price a shadow entry or exit this cycle, in words, or ``None``.

        Judged at the cycle clock (:func:`_book_problem`): a book the engine kept from an earlier cycle
        is not this cycle's market whatever its age at ingest said."""
        problem = _book_problem(ctx.snapshot, cyc.at, ctx.config)
        return None if problem is None else problem[1]

    def _open_shadows(self, ctx: StageContext, cyc: _CycleReadings) -> None:
        """A shadow trade for every fire in its window, traded or not (section 6)."""
        if not cyc.fires:
            return
        stale = self._fresh(ctx, cyc)
        by_direction: dict[str, Any] = {}
        for fire in cyc.fires:
            side_key = (fire.strategy_id, fire.side)
            direction = _direction(fire.side)
            if direction not in by_direction:
                by_direction[direction] = self._candidate(ctx, direction, real=False)
            cand = by_direction[direction]
            if not isinstance(cand, _Candidate):
                self._side_notes[side_key] = f"{_stamp(cyc.at)} no shadow trade opened: {cand.reason}"
                continue
            blocked = self._blocked_by(ctx, cyc, fire, cand)
            trade = self.shadow.open_for(fire, contract=cand.quote.occ_symbol,
                                         ask=cand.quote.ask, at=cyc.at, blocked_by=blocked,
                                         stale_quotes=stale is not None)
            if trade is None:
                self._side_notes[side_key] = f"{_stamp(cyc.at)} shadow trade already on record for this fire"
            else:
                self._side_notes[side_key] = (
                    f"{_stamp(cyc.at)} shadow trade opened on {cand.quote.occ_symbol}"
                    + (f"; flagged, not evidence: {stale}" if stale is not None else ""))

    def _step_shadows(self, ctx: StageContext, cyc: _CycleReadings) -> None:
        """Close the open shadow trades the real exit ladder says to close, on this cycle's quotes.

        A cycle whose book is not this cycle's (the fetch failed and the engine kept the last one, or
        the book is older than two cycles) decides NOTHING: the ladder is not asked, so no time rung
        can sell off an old bid, and every open trade is flagged (persisted with the book's next
        write) because it lived through a cycle with no market to read. An outage is not a market
        condition (CLAUDE.md section 5): the flagged trade is still shown and still closes when a
        fresh book returns, and it is never counted as evidence."""
        if not self.shadow.open_trades():
            return
        problem = _book_problem(ctx.snapshot, cyc.at, ctx.config)
        if problem is not None:
            note = problem[0]

            def unread(trade: Any, at: dt.datetime) -> None:
                self.shadow.state_for(trade).mark_stale(note)

            self.shadow.step(at=cyc.at, decide=unread)
            return
        snapshot = ctx.snapshot
        quotes = {q.occ_symbol: q for q in snapshot.quotes}
        # The engine's own ExitRules when the dashboard holds them (it publishes the object the
        # engine exits on), else the config the same rules are built from.
        rules = getattr(ctx.state, "exit_rules", None) or ctx.config
        build_context = self.probes.exit_context

        def decide(trade: Any, at: dt.datetime) -> Any:
            quote = quotes.get(trade.contract)
            context = None
            if build_context is not None:
                try:
                    context = build_context(quote, snapshot, at)
                except Exception:
                    log.exception("strategy space: the exit context could not be built")
            return self.m.exit_decision(trade, quote=quote, at=at, config=rules,
                                        state=self.shadow.state_for(trade), context=context)

        self.shadow.step(at=cyc.at, decide=decide)

    def _append_signal_readings(self, ctx: StageContext, cyc: _CycleReadings) -> None:
        """Hand each NEW fire to the signal-reading recorder (graded against the underlying later)."""
        out = getattr(ctx.result, "signal_readings", None)
        if out is None:
            return
        for fire in cyc.fires:
            key = self.m.signal_key(fire)
            if key in self._recorded_fires:
                continue
            self._recorded_fires.add(key)
            evidence = cyc.table.get((fire.strategy_id, fire.side))
            score = _finite(getattr(evidence, "score", None)) if evidence is not None else None
            # `None` is stored as NULL: a side with no score has no confidence, and 0.0 would say
            # "the model is sure of nothing" about a claim nobody scored (unknown is not zero). The
            # recorder's column is nullable and its reader handles NULL; the cycle record's type
            # hint (engine.py) says `float` and is the integrator's to widen.
            out.append((f"{STRATEGY}:{fire.strategy_id}", _direction(fire.side), score,
                        evidence is not None and getattr(evidence, "status", None) == "ELIGIBLE"))

    def _price_possible_buys(self, ctx: StageContext, cyc: _CycleReadings) -> None:
        """The call and the put the opening drive's selection would pick now, or why none.

        A price is shown only off a book this cycle can vouch for (:func:`_book_problem`); off a kept
        or too-old book the page says why there is none. A price carries the time the BOOK was taken
        (``priced_at``), never the cycle clock: the page ages it, so a stale price looks stale."""
        problem = _book_problem(ctx.snapshot, cyc.at, ctx.config)
        for direction in ("up", "down"):
            side = _side_of(direction)
            if problem is not None:
                self._possible[side] = {"none": problem[1], "priced_at": cyc.at}
                continue
            cand = self._candidate(ctx, direction, real=False)
            if isinstance(cand, _Candidate):
                q = cand.quote
                self._possible[side] = {"occ": q.occ_symbol, "expiry": q.expiry, "strike": q.strike,
                                        "ask": q.ask, "bid": q.bid, "delta": q.delta,
                                        "limit": cand.limit.price, "friction": cand.friction,
                                        "priced_at": ctx.snapshot.ingest_ts}
            else:
                self._possible[side] = {"none": cand.reason, "priced_at": cyc.at}

    def _blocked_by(self, ctx: StageContext, cyc: _CycleReadings, fire: Fire,
                    cand: _Candidate) -> str | None:
        """What would stop a REAL order for this fire: a strategy-space limit or a portfolio rule.

        The portfolio rules do not stop a shadow trade (section 6); this names what would have
        stopped a real one. ``None`` means nothing would. A question the engine could not answer is
        said in words ("unverified: ..."), never a silent ``None``.
        """
        settings, reasons = cyc.settings, []
        if not settings.enabled:
            reasons.append("strategy space switched off")
        elif settings.mode != "act":
            reasons.append("mode is shadow")
        evidence = cyc.table.get((fire.strategy_id, fire.side))
        status = getattr(evidence, "status", "NO_EVIDENCE") if evidence is not None else "NO_EVIDENCE"
        if status != "ELIGIBLE":
            reasons.append(f"side is {status}")
        # The after-stage runs once the order of THIS cycle has filled. A fire that was bought is
        # the real order, so the lot, the day's count and the portfolio rules that stand now are
        # its own doing and blocked nothing; reading them as blockers recorded a bought fire as
        # "blocked by" its own position. An unreadable log answers "not bought" here, never "bought".
        bought = self.fire_log.readable and self.fire_log.has_taken(self.m.signal_key(fire))
        if not bought:
            open_lot = self.lots.open_position(getattr(ctx.state, "portfolio", None))
            if open_lot is not None:
                reasons.append(f"a strategy-space lot is open ({open_lot})")
            if not self.fire_log.readable:
                reasons.append(f"fire log unreadable ({self.fire_log.unreadable_reason}); counted as "
                               f"spent")
            else:
                fires_today = self.fire_log.fires_on(cyc.day)
                if fires_today >= settings.max_fires_per_day:
                    reasons.append(f"fire cap ({fires_today} of {settings.max_fires_per_day} today)")
            risk = self._risk_codes(ctx, cyc, cand)
            if risk:
                reasons.append(risk)
        return "; ".join(reasons) or None

    def _risk_codes(self, ctx: StageContext, cyc: _CycleReadings, cand: _Candidate) -> str | None:
        probe = self.probes.risk_check
        if probe is None:
            return "portfolio rules not checked (no risk probe wired)"
        try:
            from tbot.compute.decision import sized_for_level
            from tbot.risk.order import Leg, OrderIntent, Side
            level = getattr(ctx.result, "level", None)
            qty = sized_for_level(1, level) if level is not None else 1
            draft = OrderIntent(
                legs=[Leg(quote=cand.quote, side=Side.BUY)], quantity=max(1, qty),
                limit_price=cand.limit.price, submitted_at=cyc.at,
                profit_target=cand.friction * ctx.config["target_friction_multiple"],
                quote_age_s=cand.quote_age_s,
                underlying_age_s=ctx.underlying_age_s if ctx.underlying_age_s is not None
                else ctx.snapshot.data_age_s,
                meta={"strategy": STRATEGY})
            codes = probe(draft, cyc.at, ctx.snapshot)
        except Exception as exc:
            return f"portfolio rules unverified ({type(exc).__name__})"
        return f"portfolio rules: {codes}" if codes else None

    # ------------------------------------------------------------------ the ledger
    def seed_from_ledger(self, conn: Any) -> int:
        """Re-derive the lots this strategy opened from the ledger, at boot. Never raises.

        The lot book is in memory, so a restart finds the strategy's open lots here; a fill the
        fire log's file missed (a crash between the fill and the write) is noted again, which is
        what keeps one fire from being taken twice across a restart. Returns the lots added.
        """
        try:
            return self.lots.seed_from_ledger(conn, self.fire_log.note_fill)
        except Exception:
            log.exception("strategy space: the ledger could not be folded into the lot book")
            return 0

    def note_order(self, order: Any) -> None:
        """Remember a strategy-space entry fill, on the ledger hook (``tbot.app._note_strategy_space``).

        Idempotent on the lot. A fill that is not this strategy's, or an exit, is ignored. Never
        raises: it is on the ledger path, and the lot book is re-derived from the ledger at the next
        start.
        """
        try:
            meta = order.intent.meta or {}
            if meta.get("exit") or meta.get("strategy") != STRATEGY:
                return
            info = meta.get(STRATEGY) or {}
            side = info.get("side")
            key = str(info.get("signal_key") or meta.get("signal_key") or "")
            for fill in order.fills or ():
                filled_at = getattr(fill, "filled_at", None)
                if getattr(fill, "quantity", 0) <= 0 or not isinstance(filled_at, dt.datetime) \
                        or filled_at.tzinfo is None or side not in SIDES:
                    continue
                self.lots.note_entry(fill.occ_symbol, filled_at, side=side,
                                     qty=int(fill.quantity), signal_key=key)
                self.fire_log.note_fill(signal_key=key, occ=fill.occ_symbol, filled_at=filled_at,
                                        strategy_id=str(info.get("strategy_id") or ""), side=side)
        except Exception:
            log.exception("a strategy-space fill was not noted; the strategy's log is re-derived "
                          "from the ledger at the next start")

    # ------------------------------------------------------------------ the view
    def _write_view(self, ctx: StageContext, cyc: _CycleReadings) -> bool:
        return write_json_atomic(self.dir / VIEW_FILE, self.view_document(ctx, cyc))

    def view_document(self, ctx: StageContext, cyc: _CycleReadings) -> dict[str, Any]:
        """The ``view.json`` document of docs/strategy-space.md section 14.1. Pure; nothing is written.

        Every box of the catalog (50 gallery entries) and the bot's own four strategies, the live
        readings, the evidence per side, the possible buys, the selector's state and the ranking.
        Every NaN or infinite float is ``null`` in the written file (:func:`write_json_atomic`).
        """
        m = self.m
        settings = cyc.settings
        table, readings = cyc.table, cyc.readings
        closed = list(self.shadow.closed_trades()) if self._shadow_ready() else []
        opened = list(self.shadow.open_trades()) if self._shadow_ready() else []
        backtest = cyc.backtest if cyc.backtest is not None else self._safe_backtest()
        fired_now = {(f.strategy_id, f.side) for f in cyc.fired}
        # `fired_now`: the side fired on its latest CLOSED bar (for a daily bar that stays true until
        # the next close). `actionable_now`: it may be acted on at this cycle's clock, inside its
        # window and not yet taken. The page needs the second to say "can be bought now".
        actionable_now = {(f.strategy_id, f.side) for f in cyc.fires}

        def side_block(strategy_id: str, side: str) -> dict[str, Any]:
            reading = readings.get((strategy_id, side))
            ev = table.get((strategy_id, side))
            mine_open = [t for t in opened if t.strategy_id == strategy_id and t.side == side]
            mine = [t for t in closed if t.strategy_id == strategy_id and t.side == side]
            pnl = [t.pnl_dollars for t in mine if _finite(t.pnl_dollars) is not None]
            last = max(mine, key=lambda t: t.exit_at, default=None)
            return {
                "reading": {**_reading_block(reading, cyc),
                            "actionable_now": (strategy_id, side) in actionable_now},
                "evidence": _evidence_block(ev, backtest, cyc),
                "shadow": {"open": len(mine_open), "closed": len(mine),
                           "wins": sum(1 for p in pnl if p > 0), "pnl_sum": sum(pnl),
                           "last": None if last is None else asdict(last),
                           "note": self._side_notes.get((strategy_id, side))},
            }

        boxes: list[dict[str, Any]] = []
        for entry in m.CATALOG:
            box = {"id": entry.id, "kind": "gallery", "title": entry.title,
                   "source_url": entry.source_url, "source_file": entry.source_file,
                   "source_lines": entry.source_lines, "logic": entry.gallery_logic,
                   "bars": entry.gallery_bars, "instrument": entry.gallery_instrument,
                   "real_signal": entry.real_signal, "decision": entry.decision,
                   "strategy_id": entry.strategy_id, "reason": entry.reason,
                   "relevance": entry.relevance, "sides": {}}
            if entry.strategy_id is not None:
                box["sides"] = {side: side_block(entry.strategy_id, side) for side in SIDES}
            boxes.append(box)
        for bot in m.BOT_STRATEGIES:
            boxes.append({"id": bot.id, "kind": "bot", "title": bot.title, "logic": bot.logic,
                          "endpoint": bot.endpoint, "tab": bot.tab})

        ranking = self._ranking(cyc, table, fired_now, actionable_now)
        open_lot = self.lots.open_position(getattr(ctx.state, "portfolio", None))
        # An unreadable log counts as spent (`fires_on` answers 2**30, a number no cap reaches): right
        # for the gate, a lie on the page. The page gets null and the log's own reason.
        log_readable = getattr(self.fire_log, "readable", True)
        try:
            fires_today: int | None = self.fire_log.fires_on(cyc.day) if log_readable else None
        except Exception:
            log.exception("strategy space: the day's fire count could not be read for the page")
            fires_today = None
        return {
            "schema": 1,
            "as_of": cyc.at,
            "market_date": cyc.day,
            "enabled": settings.enabled,
            "mode": settings.mode,
            "note": cyc.note or cyc.error,
            "settings_notes": list(settings.notes),
            "evidence": _evidence_header(backtest, settings, self._evidence_path),
            "inputs": {**cyc.inputs, "chain": self._chain_block(ctx, cyc)},
            "timing": dict(self._timings),
            "selector": {"open_lot": open_lot,
                         "fires_today": fires_today,
                         "fire_log_unreadable": None if log_readable else (
                             getattr(self.fire_log, "unreadable_reason", None) or "unreadable"),
                         "cap": settings.max_fires_per_day, "last_pick": self.last_pick,
                         "last_no_pick": self.last_no_pick or cyc.note},
            "possible_buys": (dict(self._possible) if self._possible else
                              {side: {"none": cyc.note or cyc.error or "not priced this cycle"}
                               for side in SIDES}),
            "ranking": ranking,
            "boxes": boxes,
        }

    @staticmethod
    def _chain_block(ctx: StageContext, cyc: _CycleReadings) -> dict[str, Any]:
        """The chain book the shadow trades were priced off this cycle, for the page: where it came
        from, when it was taken, how old it is at the cycle clock, and whether it may price a shadow
        trade (``reason`` says why not). The page ages ``ingested_at``; a kept book looks old."""
        snapshot = ctx.snapshot
        if snapshot is None:
            return {"source": None, "ingested_at": None, "age_s": None, "fresh": False,
                    "reason": "no chain snapshot this cycle"}
        problem = _book_problem(snapshot, cyc.at, ctx.config)
        return {"source": getattr(snapshot, "source", None), "ingested_at": snapshot.ingest_ts,
                "age_s": _book_age_now_s(snapshot, cyc.at), "fresh": problem is None,
                "reason": None if problem is None else problem[1]}

    def _safe_backtest(self) -> Any:
        try:
            return self.evidence.get()
        except Exception:
            return None

    def _ranking(self, cyc: _CycleReadings, table: Mapping, fired_now: set,
                 actionable_now: set) -> list[dict[str, Any]]:
        """Every side, best first: the selector's own order for the eligible, then the rest."""
        sides = [(sid, side) for sid, side in sorted(table)]
        eligible = [k for k in sides if getattr(table[k], "status", None) == "ELIGIBLE"]
        order: list[tuple[str, str]] = []
        if eligible:
            try:
                pseudo = [Fire(strategy_id=sid, side=side, bar_end=cyc.at,
                               strength=getattr(cyc.readings.get((sid, side)), "strength", None))
                          for sid, side in eligible]
                ranked = self.m.rank(pseudo, table)
                order = [(f.strategy_id, f.side) for f, _ev in ranked]
            except Exception:
                log.exception("strategy space: the ranking could not be ordered by the selector")
        order += [k for k in eligible if k not in order]
        rest = [k for k in sides if k not in order]
        rest.sort(key=lambda k: (_STATUS_ORDER.get(getattr(table[k], "status", ""), 9),
                                 -(getattr(table[k], "n", 0) or 0), k))
        out = []
        for key in order + rest:
            ev = table[key]
            from_ids, title = self._names_of(key[0])
            out.append({"strategy_id": key[0], "side": key[1], "status": getattr(ev, "status", None),
                        "tier": getattr(ev, "tier", None), "n": getattr(ev, "n", 0),
                        "score": getattr(ev, "score", None), "fired_now": key in fired_now,
                        "actionable_now": key in actionable_now,
                        "title": title, "from_ids": from_ids})
        return out

    def _names_of(self, strategy_id: str) -> tuple[list[str], str | None]:
        """The gallery ids a strategy was ported from and the first one's title, for the ranking's
        labels. Unknown is ``([], None)``: a label the page can do without never costs the view."""
        try:
            spec = self.m.spec(strategy_id)
            title = self.m.entry(spec.from_ids[0]).title if spec.from_ids else None
            return list(spec.from_ids), title
        except Exception:
            return [], None


_STATUS_ORDER = {"ELIGIBLE": 0, "NEGATIVE": 1, "INSUFFICIENT": 2, "NO_EVIDENCE": 3}


_REPORTED: set[str] = set()
"""Configuration corrections already said, so a bad value is one line and not one a cycle."""


def _say_once(text: str) -> None:
    """Log a configuration correction once per process, not once a cycle."""
    if text not in _REPORTED:
        _REPORTED.add(text)
        log.error("strategy space: %s", text)


def _stamp(at: dt.datetime) -> str:
    """The Eastern date and clock time of ``at`` for a note that outlives the cycle it was made in
    (a box's note stays on the page until something replaces it, which can be days: HH:MM alone made
    yesterday's 10:05 read as today's)."""
    return f"{at.astimezone(ET):%Y-%m-%d %H:%M}"


def _side_of(direction: str) -> str:
    return "call" if direction == "up" else "put"


def _bar_end(bar: Any) -> dt.datetime | None:
    ts = getattr(bar, "ts", None)
    return None if ts is None else ts + dt.timedelta(minutes=1)


def _refused(spec: Any, side: str, why: str) -> Reading:
    return Reading(strategy_id=spec.strategy_id, side=side, timeframe=spec.timeframe,
                   bar_end=None, fired=False, refused=why, values={}, strength=None, note="")


def _no_pick_reason(pick: Any, open_lot: str | None) -> str:
    reason = getattr(pick, "reason", None) or "the selector picked nothing"
    if open_lot is not None and "open" not in reason.lower():
        reason = f"{reason} (a strategy-space lot is open: {open_lot})"
    return str(reason)


def _reading_block(reading: Reading | None, cyc: _CycleReadings) -> dict[str, Any]:
    if reading is None:
        return {"bar_end": None, "fired": False,
                "refused": cyc.note or cyc.error or "not read this cycle", "values": {}, "note": ""}
    return {"bar_end": reading.bar_end, "fired": reading.fired, "refused": reading.refused,
            "values": dict(reading.values or {}), "note": reading.note,
            "timeframe": reading.timeframe, "strength": reading.strength}


def _evidence_block(ev: SideEvidence | None, backtest: Any, cyc: _CycleReadings) -> dict[str, Any]:
    if ev is None:
        status = getattr(backtest, "status", "missing")
        why = (f"not evaluated: {cyc.note or cyc.error}" if (cyc.note or cyc.error) else
               _EVIDENCE_STATUS_WORDS.get(status, f"evidence file status {status}"))
        return {"status": "NO_EVIDENCE", "tier": None, "units": "", "n": 0, "note": why}
    return {"status": ev.status, "tier": ev.tier, "units": ev.units, "n": ev.n, "mean": ev.mean,
            "sd": ev.sd, "bound": ev.bound, "score": ev.score,
            "folds_positive": ev.folds_positive, "folds_counted": ev.folds_counted,
            "window_first": ev.window_first, "window_last": ev.window_last, "note": ev.note}


def _evidence_header(backtest: Any, settings: SpaceSettings, path: Path) -> dict[str, Any]:
    status = getattr(backtest, "status", "missing") if backtest is not None else "missing"
    note = getattr(backtest, "note", "") or ""
    return {"status": status, "generated_at": getattr(backtest, "generated_at", None),
            "git_sha": getattr(backtest, "git_sha", None),
            "hurdle_bp": getattr(backtest, "hurdle_bp", None), "z": settings.bound_z,
            "note": "; ".join(x for x in (_EVIDENCE_STATUS_WORDS.get(status, ""), note) if x)
            or f"read from {path.name}"}
