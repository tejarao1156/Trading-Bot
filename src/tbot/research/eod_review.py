"""The end-of-day review (plan item 18, 18 Nov 2026): what the bot did, why it did not do more.

The operator's words (18 Nov, about 15:00 ET): "By the end of the day, it has to consolidate what
did wrong, what did correct, and if it's not doing, why didn't it do it? And it need to find just
tighten the loosen the restrictions so that it trades good for whatever data it has".

**This module only reads.** It opens the ledger ``mode=ro`` with ``query_only``, reads bar and book
files, and returns text. It writes no row, no setting and no file of its own: the one file the
review produces is written by ``scripts/eod_review.py``. It never sets a value. A hypothesis line
names a key and a direction and never a number; the operator and the builder choose the next step
on the key's grid and set it after the close with ``config_sync --set``.

What it builds, in the order the report prints it:

* **Quality first.** The usable minutes of the session: a minute is left out when it has no book
  snapshot, falls inside a degraded window or sits at capability L0 to L2 (L3 is the normal level here).
  Left-out minutes and rows stay out of every count (CLAUDE.md section 5). The tuning lines are written from
  the rest, each saying how much was left out; only a day with under half of its minutes usable gives
  facts and no line.
* **The funnel**, per strategy: for each cycle the first stage that stopped it. A rule is the SOLE
  blocker only when no other rule failed with it. Notes that lost their suffix to the ledger's clip
  (``CLIP_LIMIT``: 1,000 characters since S-C3, 400 before) are "unknown, text clipped", never a stage we guess at.
* **What each strategy did**, as streams of recorded predictions kept apart by kind. A raw sum of
  overlapping rows overstates (100 rows were 4 independent trades), so every stream shows the
  independent count from ``tbot.learning.shadow.independent_rows`` and says "insufficient" under
  the floor. A row with no recorded exit is "unknown", never a loss.
* **Opportunities**, in two lists that are never mixed. Hindsight legs (a zig-zag whose pivots are
  known only afterwards) are labelled "not a rule". Causal triggers read bars through minute t and
  nothing later; only those can become a rule.
* **Hypotheses**, from a template. No model writes one and none carries a value. Each names the
  floor (30 independent trades and 15 judged sessions, else "insufficient") and the mechanism that
  will judge it. A key must be on the shadow allow-list; the deny list is everything a shadow
  tuning may never touch, and a test fails if the two lists meet.

Not claimed: any edge. A what-if loss is a check on a hypothesis, not a measurement of a strategy.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
import json
import math
import re
import sqlite3
import urllib.parse
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.learning.shadow import independent_rows, independent_windows, parse_no_row_line
from tbot.market_calendar import ET, Session, is_trading_day, session_for
from tbot.research import pnl_summary as pnl
from tbot.storage.shadow import (
    ARM_SIGNALS,
    CONFIDENCE_REFUSAL_SIGNAL,
    COUNTERFACTUAL_SIGNALS,
    DESK_BELOW_BAR_SIGNALS,
    LONG_TERM_PREDICTION_TABLE,
    REFUSAL_DETAIL_CHARS,
    SHADOW_PREDICTION_TABLE,
    PredictionRow,
    all_degraded_windows,
    load_shadow_predictions,
)

__all__ = [
    "BarSet",
    "Change",
    "Coverage",
    "DayQuality",
    "DayReview",
    "Funnel",
    "Hypothesis",
    "Leg",
    "Pick",
    "StreamStats",
    "Trigger",
    "build_review",
    "causal_triggers",
    "classify_desk",
    "classify_drive",
    "deny_list",
    "hindsight_legs",
    "last_closed_session",
    "load_final_bars",
    "open_readonly",
    "pick_from_book",
    "refusal",
    "render_markdown",
    "shadow_allow_list",
    "sole_blockers",
]

# ---------------------------------------------------------------------------- constants

GUARD_START = dt.time(9, 20)
GUARD_AFTER_CLOSE = dt.timedelta(minutes=5)
"""Refused from 09:20 up to, not including, five minutes after THAT DAY'S close, on a trading day. The end comes from
the exchange calendar (``session_for(day).close``), never from a typed 16:05: on a 13:00 close (Fri 27 Nov 2026, Thu 24 Dec
2026) the run the operator set for 13:45 was refused until 16:05 (W3-REVIEW R3-5, 21 Nov 2026; CLAUDE.md section 1). On a
normal day the window is the one of ``tbot.research.research_daily.refusal`` (09:20 to 16:05), kept here as its own copy:
that module drags in a subprocess runner this review does not need."""

CLIP_LIMIT = REFUSAL_DETAIL_CHARS
"""``rejection.detail`` is cut at this many characters when written (``app.py``; one value, named once in
``tbot.storage.shadow``, S-C3, 20 Nov 2026). A note of exactly this length may have lost its end."""

LEGACY_CLIP_LIMIT = 400
"""The cut before S-C3. Every ledger written before the raise holds notes cut at exactly 400, so a note of
exactly 400 characters is still read as possibly clipped. A whole note that happens to be 400 long is then
"unknown, text clipped", which is the conservative side: never a stage guessed at."""

UNKNOWN_CLIPPED = "unknown, text clipped"
FLOOR_TRADES = 30
FLOOR_SESSIONS = 15
INSUFFICIENT = "insufficient"
DEGRADED_LEVELS = frozenset({"L0", "L1", "L2"})
"""Capability levels below the normal one. L3 is the normal level here (30 of 30 cycles on 18 Nov)
and is never "degraded" by itself."""

SHADOW_STRATEGIES = ("opening_drive", "macd_rsi", "signal_desk")
STRATEGIES = ("opening_drive", "long_term", "signal_desk", "macd_rsi")

EXTRA_SHADOW_KEY_OWNERS = {
    "shadow_confidence_refusal_max_rows_per_day": "opening_drive",
    "macd_rsi_cooloff_min": "macd_rsi",
    "macd_rsi_last_signal_min": "macd_rsi",
}
"""Shadow-only settings that are not in ``TUNABLE_KEYS`` but may still be tuned in shadow, each with the shadow strategy that
OWNS it. The owner is a fact about the key, never about a label on a ledger row (the fix round of 22 Nov 2026, S1 and S2)."""

EXTRA_SHADOW_KEYS = tuple(EXTRA_SHADOW_KEY_OWNERS)

RISK_RULE_KEYS = frozenset({
    "capital", "capital_record_unknown", "daily_trading_budget", "deliveries_blackout_intraday",
    "event_iv_kink_threshold", "max_concurrent_positions", "max_cost_per_contract", "max_hold_hours",
    "max_total_exposure_fraction", "max_trades_per_day", "quick_profit_dollars", "quick_profit_enabled",
    "quick_profit_fraction", "target_friction_multiple", "theta_budget", "daily_friction_budget_fraction",
    "expiry_no_open_after", "max_chain_staleness_s", "max_position_fraction", "max_spread_fraction",
    "max_underlying_staleness_s", "min_open_interest", "min_premium", "single_leg_delta_max",
    "single_leg_delta_min", "spread_width_max", "spread_width_min", "earnings_blackout_mode",
})
"""Config keys the risk rules read (R1 to R21: ``tbot.risk.rules``, ``cost_gate``, ``portfolio``).
A shadow tuning may never move a risk rule."""

LIVE_DESK_KEYS = frozenset({"learning_act_threshold", "chart_cap"})

SHORT_MAX_DTE = 45
"""The short-dated pick stays inside the chain's hot band (45 days); beyond it the recorded quotes are
older and the lowest spread share always lands on a long-dated contract, which is not a short trade."""

_MACD_BAR_STATUSES = frozenset({"no-signal", "warming", "stale", "gap", "no-bars", "flat-ignored"})
"""The ``macd_rsi_bar.status`` values that are not a signal; any other stage is a bar that fired one."""

_RISK_CODE = re.compile(r"^(?:R\d+|EC-\d+)$")
_DESK_ENTRY = re.compile(r"^([a-z_]+):\s*(.*)$")
_CONF_REFUSAL = re.compile(r"below the ([0-9.]+) threshold this desk is acting at")

# ---------------------------------------------------------------------------- allow and deny lists


def shadow_allow_list() -> frozenset[str]:
    """Settings a shadow tuning hypothesis may name: the shadow strategies' tunable keys and the three
    shadow-only extras. **Never a ``<strategy>_enabled`` switch** (the operator, 21 Nov 2026, 19:44:20 ET: "Not stopping it.
    ... We'll be enhancing the parameters every day."): the review never switches a shadow strategy off."""
    from tbot.learning.tier_promotion import TUNABLE_KEYS

    keys: set[str] = set(EXTRA_SHADOW_KEYS)
    for strategy in SHADOW_STRATEGIES:
        keys.update(TUNABLE_KEYS.get(strategy, ()))
    return frozenset(keys)


def shadow_key_owner(key: str) -> str | None:
    """The shadow strategy that OWNS ``key`` (the tuner's own table for a tunable key, :data:`EXTRA_SHADOW_KEY_OWNERS` for the
    three extras), or ``None`` for any other key. A ledger row says which strategy it is about; this says which strategy the key
    belongs to, and the two must agree (an applier that checked the mode of the strategy the row NAMES let a drive key labelled
    `macd_rsi` through while `opening_drive_mode` was `act`)."""
    from tbot.learning.tier_promotion import TUNABLE_KEYS

    for strategy in SHADOW_STRATEGIES:
        if key in TUNABLE_KEYS.get(strategy, ()):
            return strategy
    return EXTRA_SHADOW_KEY_OWNERS.get(key)


PINNED_KEYS_THE_REVIEW_MAY_TUNE = {
    "opening_drive_move_threshold": (
        "a prod FLOOR (DRIVE_PROD_FLOORS, 0.003): a prod profile never runs the drive's trigger below it, "
        "so a looser paper value is the one lever of a shadow strategy and cannot reach a prod profile"),
}
"""The one key of the shadow allow-list that a prod profile also floors (RULES-7, 20 Nov 2026; ``macd_rsi_enabled`` left
it on 21 Nov 2026 with every other `_enabled` key). The floor acts on a prod profile and a paper value is free, so the key
stays on the allow-list; every other pinned, floored or capped key is on the deny list. A new overlap between the allow-list and a pin
fails ``tests/test_eod_review_deny_list.py`` until a reason is written here."""

_PIN_TABLE_SUFFIX = "_PINNED"
_PIN_TABLE_NAMES = frozenset({"PROD_CEILINGS", "PROD_FLOORS", "DRIVE_PROD_FLOORS"})


def pin_table_names() -> frozenset[str]:
    """The names of every ``tbot.config`` dict that holds a prod pin, floor or ceiling: each module-level
    ``*_PINNED`` dict, ``PROD_CEILINGS``, ``PROD_FLOORS`` and ``DRIVE_PROD_FLOORS``. Read from the module,
    so a ``*_PINNED`` dict added later is found without an edit here. **A pin dict with another name is not found**
    (the guard ``tests/test_eod_review_deny_list.py`` uses the same naming rule, so it would not see one either);
    ``test_the_deny_list_sentence_named_a_pin_dict_the_code_does_not_find`` pins the rule exactly. ``PROD_HELD_WATCH``
    is left out: its keys (``mode_ceiling`` and the like) are not setting names."""
    import tbot.config as config

    return frozenset(
        name for name, value in vars(config).items()
        if isinstance(value, dict) and (name.endswith(_PIN_TABLE_SUFFIX) or name in _PIN_TABLE_NAMES))


def pinned_keys() -> frozenset[str]:
    """Every setting key a prod profile pins, floors or caps (the keys of :func:`pin_table_names`)."""
    import tbot.config as config

    keys: set[str] = set()
    for name in pin_table_names():
        keys.update(k for k in getattr(config, name) if isinstance(k, str))
    return frozenset(keys)


def deny_list() -> frozenset[str]:
    """Settings no shadow hypothesis may name: every ``long_term_*`` key, everything in
    ``lab_gates.NEVER_LOOSENED``, every key a prod profile pins, floors or caps (all ``*_PINNED``
    dicts, ``PROD_CEILINGS``, ``PROD_FLOORS``, ``DRIVE_PROD_FLOORS``) except the one named in
    :data:`PINNED_KEYS_THE_REVIEW_MAY_TUNE`, the risk rules' keys, ``learning_act_threshold`` and
    ``chart_cap``."""
    from tbot.config import DEFAULTS
    from tbot.learning.tier_promotion import TUNABLE_KEYS
    from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED

    keys: set[str] = set(NEVER_LOOSENED) | (pinned_keys() - set(PINNED_KEYS_THE_REVIEW_MAY_TUNE))
    keys |= RISK_RULE_KEYS | LIVE_DESK_KEYS
    keys |= {k for k in DEFAULTS if k.startswith("long_term_")}
    keys |= set(TUNABLE_KEYS.get("long_term", ()))
    return frozenset(keys)


def is_denied(key: str) -> bool:
    """A key no shadow tuning may name: every ``long_term_*`` key, everything in :func:`deny_list`, and (21 Nov 2026) every
    ``*_enabled`` and ``*_mode`` key: the review never switches a strategy off or on and never moves a tier (his 19:44:20 ET
    words: "Not stopping it"). A mode key is live-read, so a step of one would change what the bot does at once."""
    return key.startswith("long_term_") or key.endswith(("_enabled", "_mode")) or key in deny_list()


# ---------------------------------------------------------------------------- the clock and the file


def refusal(now: dt.datetime) -> str | None:
    """Why the review must not run at ``now``, or ``None``. A naive ``now`` is an error.

    Refused from 09:20 Eastern to five minutes after the day's own close (16:05 on a normal day, 13:05 on a 13:00
    close) on a trading day: market hours belong to the live bot and its CPU. On a weekend or a holiday the review may
    run at any hour.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return None
    end = session.close.astimezone(ET) + GUARD_AFTER_CLOSE
    if local.time() >= GUARD_START and local < end:
        return (f"{local:%a %d %b %H:%M} ET is inside {GUARD_START:%H:%M} to {end:%H:%M} ET on a "
                "trading day; market hours belong to the live bot and its CPU")
    return None


def last_closed_session(now: dt.datetime) -> dt.date:
    """The Eastern date of the last session that has closed at ``now``, from the exchange calendar.

    Before the close of today's session (or on a day with none) this is the previous trading day.
    The date is Eastern, never the UTC date: at 21:34 Eastern the UTC date is already tomorrow.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET)
    today = session_for(local.date())
    if today is not None and local >= today.close:
        return local.date()
    day = local.date() - dt.timedelta(days=1)
    for _ in range(14):
        if is_trading_day(day):
            return day
        day -= dt.timedelta(days=1)
    raise ValueError(f"no trading day found in the 14 days before {local.date()}")


def open_readonly(path: str | Path) -> sqlite3.Connection:
    """The ledger opened ``mode=ro`` with ``query_only``: this review cannot write to it."""
    uri = "file:" + urllib.parse.quote(str(Path(path).resolve())) + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=1")
    return conn


def utc_bounds(day: dt.date) -> tuple[str, str]:
    """``[start, end)`` of the Eastern day ``day`` as UTC ISO text, for the ``rejection.as_of``
    column. Built from the zone's own rules, so a day on either side of a clock change is right."""
    start = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC)
    return start.isoformat(), end.isoformat()


def _aware(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


# ---------------------------------------------------------------------------- coverage and quality


@dataclass(frozen=True, slots=True)
class Coverage:
    session_minutes: int
    covered_minutes: int
    snapshots: int
    share: float | None

    def describe(self) -> str:
        if self.share is None:
            return "coverage unknown (no book snapshot time could be read)"
        return (f"{self.covered_minutes} of {self.session_minutes} session minutes have a book snapshot "
                f"({self.share:.0%}); {self.snapshots} snapshots")


def snapshot_minute_set(snapshot_times: Sequence[dt.datetime], session: Session) -> set[dt.datetime]:
    """The Eastern session minutes that have at least one book snapshot."""
    covered: set[dt.datetime] = set()
    for ts in snapshot_times:
        if ts.tzinfo is None:
            raise ValueError("a snapshot time must be timezone-aware")
        if session.open <= ts < session.close:
            covered.add(ts.astimezone(ET).replace(second=0, microsecond=0))
    return covered


def book_coverage(snapshot_times: Sequence[dt.datetime], session: Session) -> Coverage:
    """Distinct Eastern session minutes with at least one snapshot, against the session's minutes."""
    minutes = session.minutes
    covered = snapshot_minute_set(snapshot_times, session)
    taken = sum(1 for ts in snapshot_times if session.open <= ts < session.close)
    share = (len(covered) / minutes) if (minutes > 0 and taken > 0) else None
    return Coverage(minutes, len(covered), taken, share)


def _level_segments(events: Sequence[tuple[dt.datetime, str]],
                    session: Session) -> list[tuple[dt.datetime, dt.datetime, str | None]]:
    """``(start, end, level)`` spans of the session; ``level`` is ``None`` before any capability event."""
    ordered = sorted(events, key=lambda e: e[0])
    level: str | None = None
    for at, name in ordered:
        if at <= session.open:
            level = name
    out: list[tuple[dt.datetime, dt.datetime, str | None]] = []
    cursor = session.open
    for at, name in ordered:
        if at <= session.open:
            continue
        if at >= session.close:
            break
        out.append((cursor, at, level))
        cursor, level = at, name
    out.append((cursor, session.close, level))
    return [seg for seg in out if seg[1] > seg[0]]


def level_minutes(events: Sequence[tuple[dt.datetime, str]], session: Session) -> dict[str, float]:
    """Minutes at each capability level inside the session. ``unknown`` is time before any event."""
    out: dict[str, float] = {}
    for start, end, level in _level_segments(events, session):
        out[level or "unknown"] = out.get(level or "unknown", 0.0) + (end - start).total_seconds() / 60.0
    return out


@dataclass(frozen=True, slots=True)
class UnusableWindow:
    """A span the day's counts leave out because the system ran below its normal capability level."""

    start: dt.datetime
    end: dt.datetime
    source: str

    def covers(self, when: dt.datetime) -> bool:
        return self.start <= when < self.end


def no_snapshot_windows(covered: set[dt.datetime], session: Session) -> list[UnusableWindow]:
    """The runs of session minutes with no book snapshot, as windows: the cycles and rows of those minutes are
    left out of the counts too, so the sentence "left out of every count" is true."""
    out: list[UnusableWindow] = []
    run_start: dt.datetime | None = None
    for minute in session_minutes(session):
        if minute in covered:
            if run_start is not None:
                out.append(UnusableWindow(run_start, minute, "no book snapshot"))
                run_start = None
        elif run_start is None:
            run_start = minute
    if run_start is not None:
        out.append(UnusableWindow(run_start, session.close, "no book snapshot"))
    return out


def bad_level_windows(events: Sequence[tuple[dt.datetime, str]], session: Session) -> list[UnusableWindow]:
    """The spans of the session spent at capability L0 to L2 (L3 is the normal level here)."""
    return [UnusableWindow(start, end, f"capability {level}")
            for start, end, level in _level_segments(events, session) if level in DEGRADED_LEVELS]


def session_minutes(session: Session) -> list[dt.datetime]:
    """Every Eastern minute of the regular session, as the minute's start."""
    return [session.open + dt.timedelta(minutes=i) for i in range(session.minutes)]


def window_minute_set(windows: Sequence[Any], session: Session) -> set[dt.datetime]:
    """The session minutes a window overlaps at all."""
    one = dt.timedelta(minutes=1)
    return {m for m in session_minutes(session) if any(w.start < m + one and w.end > m for w in windows)}


USABLE_MINUTES_FLOOR = 0.5
"""A WHOLE day gives facts only when under half of its session minutes are usable. The operator, 18 Nov
2026 20:56 ET: "it have to do it daily with what it got", so a day with a few bad minutes still gets its
tuning lines. The minutes that are not usable are STILL left out of every count (degraded windows, minutes
at capability L0 to L2, minutes with no book snapshot): CLAUDE.md section 5, "Periods when the system was
degraded are excluded", stands for those windows. Each line says how much was left out."""


@dataclass(frozen=True, slots=True)
class DayQuality:
    """``degraded`` is the whole-day rule: True gives facts only and no tuning line."""

    degraded: bool
    reasons: tuple[str, ...]
    session_minutes: int = 0
    excluded_minutes: int = 0
    no_snapshot_minutes: int = 0
    bad_level_minutes: int = 0
    window_minutes: int = 0

    @property
    def usable_minutes(self) -> int:
        return self.session_minutes - self.excluded_minutes

    @property
    def excluded_text(self) -> str:
        if not self.session_minutes:
            return "the session minutes are unknown"
        return (f"{self.excluded_minutes} of {self.session_minutes} session minutes left out "
                f"({self.no_snapshot_minutes} with no book snapshot, {self.bad_level_minutes} at capability "
                f"L0-L2, {self.window_minutes} inside a degraded window; an overlap is counted once)")


def day_quality(session: Session, covered: set[dt.datetime], windows: Sequence[Any],
                bad_levels: Sequence[UnusableWindow]) -> DayQuality:
    """The usable minutes of the day: those with a book snapshot, outside every degraded window and not at
    capability L0 to L2. Under :data:`USABLE_MINUTES_FLOOR` of the session, the day is facts only; at or over
    it, the lines are written from the usable part. No snapshot at all is zero usable minutes: unknown is not
    healthy."""
    every = set(session_minutes(session))
    no_snapshot = every - covered
    bad = window_minute_set(bad_levels, session)
    windowed = window_minute_set(windows, session)
    excluded = no_snapshot | bad | windowed
    usable = len(every) - len(excluded)
    degraded = not every or usable < USABLE_MINUTES_FLOOR * len(every)
    reasons = ((f"only {usable} of {len(every)} session minutes are usable (under "
                f"{USABLE_MINUTES_FLOOR:.0%}): {len(no_snapshot)} with no book snapshot, {len(bad)} at "
                f"capability L0-L2, {len(windowed)} inside a degraded window",) if degraded else ())
    return DayQuality(degraded, reasons, len(every), len(excluded), len(no_snapshot), len(bad), len(windowed))


# ---------------------------------------------------------------------------- notes -> stages


@dataclass(frozen=True, slots=True)
class Rejection:
    as_of: dt.datetime
    rule_code: str
    detail: str
    contract_id: int | None


def is_clipped(detail: str) -> bool:
    """True when the note's length is exactly a cut the ledger ever made (``CLIP_LIMIT``, or the older
    ``LEGACY_CLIP_LIMIT``): such a note may have lost its end. A note of any other length is whole."""
    return len(detail) in (CLIP_LIMIT, LEGACY_CLIP_LIMIT)


def strategy_of(detail: str) -> str | None:
    """The strategy a ``rejection`` note belongs to, from its prefix; ``None`` when it names none."""
    text = detail.lstrip()
    if text.startswith("long_term:"):
        return "long_term"
    if text.startswith("opening drive"):
        return "opening_drive"
    if text.startswith("signal desk:"):
        return "signal_desk"
    if text.startswith("macd_rsi:"):
        return "macd_rsi"
    return None


def classify_drive(detail: str) -> tuple[str, bool]:
    """``(stage, read)`` for an opening-drive note. ``read`` is False when the stage is not in the
    text. A fire note cut at the ledger's limit (``CLIP_LIMIT``, or ``LEGACY_CLIP_LIMIT`` on an older ledger) before its
    refusal clause is ``UNKNOWN_CLIPPED``: it may
    have been refused, or not, and a guess would invent a reason."""
    if "is inside the +/-" in detail:
        return "no_signal", True
    if _CONF_REFUSAL.search(detail):
        return "refused_confidence", True
    if is_clipped(detail):
        return UNKNOWN_CLIPPED, False
    if "clears +/-" in detail:
        return "fired_no_refusal_text", True
    return "unclassified", False


_DRIVE_INSIDE = re.compile(r"([+-]\d+(?:\.\d+)?)% is inside the \+/-(\d+(?:\.\d+)?)% threshold")
DRIVE_DATA_NOT_TRADEABLE = ("too low to price a trade", "no data-quality assessment")
DRIVE_REFIRE_BLOCKED = ("already fired", "a re-entry needs", "momentum draining", "extended by only", "the same signal",
                        "the opening-drive log")
DRIVE_DATA_GAP = ("no Webull 1-minute bars", "no bar stamped at the official open", "no five-minute bars")
"""Pieces of the drive's own notes (`opening_drive.read_drive`, `OpeningDriveLog.blocked`, `app._opening_drive_intents`). A guard test
builds the real texts from that code and fails if these stop matching (the 20 Nov lesson: a test that types the text it parses proves
nothing)."""


def parse_drive_move_note(detail: str) -> tuple[float, float] | None:
    """``(move, threshold)`` as fractions of the open from a drive note that says the move stayed inside the trigger
    (``+0.12% is inside the +/-0.15% threshold``), else ``None``. A note cut at the ledger's limit is not read when the clause is not
    in it. The nearest miss of the day and the reach of a looser trigger (DR-LEARN, G-D3)."""
    match = _DRIVE_INSIDE.search(detail)
    if match is None:
        return None
    return float(match.group(1)) / 100.0, float(match.group(2)) / 100.0


def classify_drive_detail(detail: str) -> str:
    """What a drive note SAYS, one word, beside the stage of :func:`classify_drive`: ``data_not_tradeable`` (the cycle's data accuracy
    or its assessment was missing: a data refusal, not the rule saying no), ``refire_blocked``, ``drive_data_gap`` (no bars, no open),
    ``inside_trigger``, ``refused_confidence``, ``fired`` (the move cleared the trigger and no refusal clause follows), ``outside_window``, ``clipped`` or ``other``. The order is the order the code stops a fire."""
    if any(p in detail for p in DRIVE_DATA_NOT_TRADEABLE):
        return "data_not_tradeable"
    if any(p in detail for p in DRIVE_DATA_GAP):
        return "drive_data_gap"
    if _DRIVE_INSIDE.search(detail) or "is inside the +/-" in detail:
        return "inside_trigger"
    if _CONF_REFUSAL.search(detail):
        return "refused_confidence"
    if any(p in detail for p in DRIVE_REFIRE_BLOCKED):
        return "refire_blocked"
    if "clears +/-" in detail:
        return "fired"
    if "outside the" in detail and "ET window" in detail:
        return "outside_window"
    if is_clipped(detail):
        return "clipped"
    return "other"


def classify_desk(detail: str) -> tuple[str, dict[str, str]]:
    """``(stage, {signal: "view" | "below_bar" | "no_view"})`` for a signal-desk note."""
    body = detail.split("signal desk:", 1)[-1]
    seen: dict[str, str] = {}
    for part in body.split(";"):
        match = _DESK_ENTRY.match(part.strip())
        if not match:
            continue
        name, text = match.group(1), match.group(2).strip()
        if text.startswith("no view"):
            seen[name] = "no_view"
        elif "(<" in text:
            seen[name] = "below_bar"
        else:
            seen[name] = "view"
    if any(v == "view" for v in seen.values()):
        return "view_cleared_bar", seen
    if any(v == "below_bar" for v in seen.values()):
        return "below_bar", seen
    if is_clipped(detail):
        return UNKNOWN_CLIPPED, seen
    return "no_signal", seen


def classify_long_term(detail: str) -> str:
    if detail.startswith("long_term: proposed"):
        return "proposed"
    if detail.startswith("long_term: no contract"):
        return "no_contract"
    # G-W (6 Dec 2026): the F2 entry gate. A refusal stops the cycle at the gate (stage `f2_gate`), a pass is not a stop (`f2_passed`),
    # a fault in the gate's own code is `f2_fault`. The reason after the stem is the rule's own word (see `long_term_entry_gate`).
    if detail.startswith("long_term: F2 gate: passed"):
        return "f2_passed"
    if detail.startswith("long_term: F2 gate: "):
        return "f2_gate"
    if detail.startswith("long_term: F2 GATE FAILED"):
        return "f2_fault"
    return "other"


def is_risk_rule(code: str) -> bool:
    return bool(_RISK_CODE.match(code))


def sole_blockers(rule_sets: Iterable[Iterable[str]]) -> dict[str, int]:
    """Per rule, the candidates it stopped ALONE. A candidate that failed two rules is nobody's sole
    blocker: moving one of them would not have let it through."""
    out: Counter[str] = Counter()
    for rules in rule_sets:
        distinct = {r for r in rules if r}
        if len(distinct) == 1:
            out[next(iter(distinct))] += 1
    return dict(out)


def any_blockers(rule_sets: Iterable[Iterable[str]]) -> dict[str, int]:
    out: Counter[str] = Counter()
    for rules in rule_sets:
        for rule in {r for r in rules if r}:
            out[rule] += 1
    return dict(out)


def _rule_set(raw: str | None) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(p.strip() for p in re.split(r"[;,]", raw) if p.strip())


@dataclass(slots=True)
class Funnel:
    """Where one strategy's cycles stopped. ``stages`` counts cycles by the first stage that stopped
    them; ``read`` counts stages read from the note and ``not_read`` those it could not say."""

    strategy: str
    cycles: int = 0
    stages: Counter[str] = field(default_factory=Counter)
    read: int = 0
    not_read: int = 0
    desk_views: Counter[str] = field(default_factory=Counter)
    refusing: dict[str, int] = field(default_factory=dict)
    sole: dict[str, int] = field(default_factory=dict)
    prediction_rows: int = 0
    note: str = ""
    sub: Counter[str] = field(default_factory=Counter)
    """The drive's notes by what they SAY (:func:`classify_drive_detail`): a data refusal, a re-fire block and a data gap are counted
    apart from the stage, so a day with data refusals does not read "no refusal condition recorded" (DR-LEARN, 22 Nov 2026)."""
    drive_moves: list[tuple[dt.datetime, float, float]] = field(default_factory=list)
    """``(cycle, move, threshold)`` of every drive note that said the move stayed inside the trigger (:func:`parse_drive_move_note`):
    the nearest miss of the day, and the reach of a looser trigger. Fractions of the open, move signed."""


def build_funnels(rejections: Sequence[Rejection], bars: Sequence[Mapping[str, Any]],
                  streams_rows: Mapping[str, Sequence[PredictionRow]]) -> dict[str, Funnel]:
    """One :class:`Funnel` per strategy, from the day's rejection notes, the MACD/RSI bar record and
    the strategy's own prediction rows (which carry ``refusing_rule``, a column that names the
    strategy)."""
    funnels = {s: Funnel(s) for s in STRATEGIES}
    by_cycle: dict[dt.datetime, list[Rejection]] = {}
    for rej in rejections:
        by_cycle.setdefault(rej.as_of, []).append(rej)
    for cycle in sorted(by_cycle):
        notes = by_cycle[cycle]
        no_chain = any("no chain snapshot" in n.detail for n in notes)
        for strategy in ("opening_drive", "long_term", "signal_desk"):
            fun = funnels[strategy]
            fun.cycles += 1
            if no_chain:
                fun.stages["no_chain"] += 1
                fun.read += 1
                continue
            mine = [n for n in notes if strategy_of(n.detail) == strategy]
            if not mine:
                fun.stages["no_note"] += 1
                fun.not_read += 1
                continue
            note = mine[0].detail
            if strategy == "opening_drive":
                stage, read = classify_drive(note)
                fun.sub[classify_drive_detail(note)] += 1
                moved = parse_drive_move_note(note)
                if moved is not None:
                    fun.drive_moves.append((cycle, moved[0], moved[1]))
            elif strategy == "signal_desk":
                stage, seen = classify_desk(note)
                read = stage != UNKNOWN_CLIPPED
                for name, state in seen.items():
                    if state != "no_view":
                        fun.desk_views[f"{name}:{state}"] += 1
            else:
                stage, read = classify_long_term(note), True
            fun.stages[stage] += 1
            fun.read += int(read)
            fun.not_read += int(not read)
    macd = funnels["macd_rsi"]
    for bar in bars:
        macd.cycles += 1
        status = str(bar.get("status") or "")
        # A signal is counted ONCE, at the furthest it ever got (``best_outcome``, S-C8); a row written before the
        # column existed has only its latest word.
        outcome = str(bar.get("best_outcome") or bar.get("outcome") or "")
        stage = status if status != "signal" else (outcome or "signal")
        macd.stages[stage] += 1
        macd.read += 1
    for strategy, rows in streams_rows.items():
        fun = funnels.get(strategy)
        if fun is None:
            continue
        sets = [_rule_set(r.refusing_rule) for r in rows if not r.risk_allowed and r.refusing_rule
                and r.signal not in COUNTERFACTUAL_SIGNALS]
        fun.prediction_rows = len(sets)
        fun.refusing = any_blockers(sets)
        fun.sole = sole_blockers(sets)
    return funnels


def market_wide_risk(rejections: Sequence[Rejection]) -> tuple[dict[str, int], dict[str, int]]:
    """Risk-rule rows with no strategy recorded (the table has no strategy column): the rows each
    rule wrote and, per ``(cycle, contract)``, the sole blockers. Labelled "no strategy recorded"."""
    groups: dict[tuple[dt.datetime, int | None], set[str]] = {}
    for rej in rejections:
        if is_risk_rule(rej.rule_code):
            groups.setdefault((rej.as_of, rej.contract_id), set()).add(rej.rule_code)
    return any_blockers(groups.values()), sole_blockers(groups.values())


def load_rejections(conn: sqlite3.Connection, day: dt.date) -> list[Rejection]:
    """The day's ``rejection`` rows that fall inside the Eastern regular session."""
    session = session_for(day)
    if session is None:
        return []
    lo, hi = utc_bounds(day)
    out: list[Rejection] = []
    for row in conn.execute(
            "SELECT as_of, rule_code, detail, contract_id FROM rejection "
            "WHERE as_of >= ? AND as_of < ? ORDER BY rejection_id", (lo, hi)):
        when = _aware(row["as_of"])
        if when is None or not (session.open <= when < session.close):
            continue
        out.append(Rejection(when, str(row["rule_code"]), str(row["detail"] or ""),
                             row["contract_id"]))
    return out


def load_macd_bars(conn: sqlite3.Connection, day: dt.date) -> list[dict[str, Any]]:
    """The day's MACD/RSI bar rows. A table that cannot be read raises ``sqlite3.Error``: the caller says "could
    not be read", it is never an empty day."""
    best = ", best_outcome" if _has_column(conn, "macd_rsi_bar", "best_outcome") else ""
    rows = conn.execute(
        "SELECT bar_ts, closes_at, status, side, reason, outcome, outcome_detail, occ_symbol, entry_ask" + best +
        " FROM macd_rsi_bar WHERE day = ? ORDER BY bar_ts", (day.isoformat(),)).fetchall()
    return [dict(r) for r in rows]


MACD_READING_COLUMNS = ("day", "bar_ts", "closes_at", "status", "side", "reason", "rsi", "hist", "hist_prev", "adx", "close", "move_pct",
                        "move_mult", "outcome", "occ_symbol", "ret_30m_bp", "ret_60m_bp", "bid_30m", "bid_60m")


def load_macd_readings(conn: sqlite3.Connection, first: dt.date, last: dt.date) -> list[dict[str, Any]]:
    """Every `macd_rsi_bar` row from ``first`` to ``last`` (Eastern days, inclusive) with the NUMERIC readings (`rsi`, `hist`, `hist_prev`,
    `adx`, `close`) and the stored grades. The table holds them for every bar, not only a signal bar (678 of 678 no-signal bars of the last
    ten sessions on the ledger of 22 Nov), so the review can replay any RSI or ADX line on them (`practice_splits.replay_macd_bars`). A
    table that cannot be read raises ``sqlite3.Error``: the caller says "could not be read", never an empty look-back."""
    best = ", best_outcome" if _has_column(conn, "macd_rsi_bar", "best_outcome") else ""
    rows = conn.execute(
        f"SELECT {', '.join(MACD_READING_COLUMNS)}{best} FROM macd_rsi_bar WHERE day >= ? AND day <= ? ORDER BY day, bar_ts",
        (first.isoformat(), last.isoformat())).fetchall()
    return [dict(r) for r in rows]


def load_desk_readings(conn: sqlite3.Connection, first: dt.date, last: dt.date) -> dict[tuple[dt.datetime, str], dict[str, Any]]:
    """``(cycle_at, signal_name) -> {chart_rsi, direction, confidence, why}`` of the desk's decision features from ``first`` to ``last``
    (`signal_desk_decision_features`). A desk what-if row ``<tag>_below_bar`` joins on ``(cycle_at, <tag>)``. Raises ``sqlite3.Error``."""
    out: dict[tuple[dt.datetime, str], dict[str, Any]] = {}
    for row in conn.execute(
            "SELECT cycle_at, signal_name, direction, confidence, why, chart_rsi, chart_macd_histogram FROM signal_desk_decision_features "
            "WHERE market_date >= ? AND market_date <= ?", (first.isoformat(), last.isoformat())):
        at = _aware(row["cycle_at"])
        if at is not None:
            out[(at, str(row["signal_name"]))] = {k: row[k] for k in row.keys() if k not in ("cycle_at", "signal_name")}  # noqa: SIM118 -- sqlite3.Row: `in` tests values
    return out


DECISION_FEATURE_COLUMNS = ("od_move", "od_adx", "od_macd_hist", "od_ema", "od_rsi", "od_close", "od_why", "od_quote_age_s",
                            "mr_rsi", "mr_hist", "mr_hist_prev", "mr_adx", "mr_move_pct", "mr_move_mult", "mr_reason")


def load_decision_features(conn: sqlite3.Connection, day: dt.date) -> dict[tuple[dt.datetime, str, str], dict[str, Any]]:
    """``(cycle_at, occ_symbol, signal) -> the drive's and MACD/RSI's readings`` of one Eastern day (`shadow_decision_features`): the
    "why in" of a practice trade card. Raises ``sqlite3.Error``."""
    out: dict[tuple[dt.datetime, str, str], dict[str, Any]] = {}
    cols = ", ".join(DECISION_FEATURE_COLUMNS)
    for row in conn.execute(f"SELECT cycle_at, occ_symbol, signal, {cols} FROM shadow_decision_features WHERE market_date = ?",
                            (day.isoformat(),)):
        at = _aware(row["cycle_at"])
        if at is not None:
            out[(at, str(row["occ_symbol"]), str(row["signal"]))] = {c: row[c] for c in DECISION_FEATURE_COLUMNS}
    return out


def load_long_term_features(conn: sqlite3.Connection, first: dt.date, last: dt.date) -> list[dict[str, Any]]:
    """`long_term_decision_features` rows from ``first`` to ``last`` (Eastern days): the reasoning sentence, DTE, delta, cost, spread and
    quote age of each pick, newest last. Raises ``sqlite3.Error``."""
    rows = conn.execute(
        "SELECT cycle_at, occ_symbol, direction, dte, target_dte, delta, cost, spread_fraction, fires_today, why, quote_age_s "
        "FROM long_term_decision_features WHERE market_date >= ? AND market_date <= ? ORDER BY cycle_at",
        (first.isoformat(), last.isoformat())).fetchall()
    return [dict(r) for r in rows]


PAPER_CARD_COLUMNS = ("entry_order_id", "exit_order_id", "occ_symbol", "quantity", "strategy", "opened_at", "closed_at", "status", "why",
                      "gross", "fees", "net", "move_usd", "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd", "unexplained_usd",
                      "spot_in", "spot_out", "iv_in", "iv_out", "delta_in", "entry_gap_s", "exit_gap_s", "conditions_json")


def load_paper_cards(conn: sqlite3.Connection, day: dt.date) -> list[dict[str, Any]]:
    """The day's closed paper lots from `trade_postmortem` WITH the cost split (move, volatility, decay, spread, venue fill, unexplained),
    the entry conditions and the order ids that join a round trip to its post-mortem. `load_paper_closed` selects none of them. Raises
    ``sqlite3.Error``."""
    rows = conn.execute(f"SELECT {', '.join(PAPER_CARD_COLUMNS)} FROM trade_postmortem WHERE market_date = ? ORDER BY closed_at",
                        (day.isoformat(),)).fetchall()
    return [dict(r) for r in rows]


@dataclass(frozen=True, slots=True)
class LotPath:
    """A paper lot's own bids while it was held and after it was sold (RD20-3's data, structured)."""

    samples: tuple[tuple[dt.datetime, float | None, float | None], ...] = ()
    """``(cycle_at, bid, quote_age_s)`` from `position_price_snapshot`."""
    after: tuple[tuple[float, float | None], ...] = ()
    """``(minutes since the sale, bid)`` from `post_exit_price_trace`: hindsight, never a fill."""


def load_lot_paths(conn: sqlite3.Connection, trips: Sequence[Any] | None) -> dict[tuple[str, dt.datetime], LotPath] | None:
    """``(occ_symbol, closed_at) -> LotPath`` for each Webull round trip of ``trips``, with the same windows and filters as
    :func:`excursion_lines` (a sample inside the hold, one minute of margin before the entry; a post-exit sample within 120 s of the sale).
    ``None`` when ``trips`` is ``None`` or the tables cannot be read: the caller says "no path was recorded", never an empty path."""
    if trips is None:
        return None
    lots = [t for t in trips if getattr(t, "venue", None) == "webull"]
    if not lots:
        return {}
    try:
        lo = min(t.opened_at for t in lots).astimezone(dt.UTC).isoformat()
        hi = (max(t.closed_at for t in lots) + dt.timedelta(minutes=1)).astimezone(dt.UTC).isoformat()
        occs = sorted({t.occ_symbol for t in lots})
        marks = ",".join("?" for _ in occs)
        snap_rows = conn.execute(
            f"SELECT occ_symbol, cycle_at, bid, quote_age_s FROM position_price_snapshot WHERE occ_symbol IN ({marks}) "
            "AND cycle_at >= ? AND cycle_at <= ? ORDER BY cycle_at", (*occs, lo, hi)).fetchall()
        post_rows = conn.execute(
            f"SELECT occ_symbol, closed_at, minutes_since_exit, bid FROM post_exit_price_trace WHERE occ_symbol IN ({marks}) "
            "AND closed_at >= ? AND closed_at <= ? ORDER BY minutes_since_exit", (*occs, lo, hi)).fetchall()
    except sqlite3.Error:
        return None
    snaps: dict[str, list[tuple[dt.datetime, float | None, float | None]]] = {}
    for r in snap_rows:
        at = _aware(r["cycle_at"])
        if at is not None:
            snaps.setdefault(r["occ_symbol"], []).append((at, r["bid"], r["quote_age_s"]))
    posts: dict[str, list[tuple[dt.datetime, float, float | None]]] = {}
    for r in post_rows:
        closed = _aware(r["closed_at"])
        if closed is not None:
            posts.setdefault(r["occ_symbol"], []).append((closed, float(r["minutes_since_exit"]), r["bid"]))
    out: dict[tuple[str, dt.datetime], LotPath] = {}
    for trip in lots:
        mine = tuple((at, bid, age) for at, bid, age in snaps.get(trip.occ_symbol, [])
                     if trip.opened_at - dt.timedelta(minutes=1) <= at <= trip.closed_at)
        after = tuple((minutes, bid) for closed, minutes, bid in posts.get(trip.occ_symbol, [])
                      if abs((closed - trip.closed_at).total_seconds()) <= 120.0)
        out[(trip.occ_symbol, trip.closed_at)] = LotPath(mine, after)
    return out


@dataclass(frozen=True, slots=True)
class HeldLotCycle:
    """One held-lot cycle: what the exit stage saw for one lot at one cycle (a row of `position_price_snapshot`)."""

    cycle_at: dt.datetime
    """The engine's own tick clock, aware."""
    occ_symbol: str
    opened_at: str
    """The lot's key, as the table stores it (the text of the entry fill's stamp)."""
    bid: float | None
    quote_age_s: float | None


@dataclass(frozen=True, slots=True)
class SilentLot:
    """A ``long_term`` lot that was held inside the session and has NO row at all in ``position_price_snapshot`` for it (review N2): found
    from the lot's own entry fill and its sale, not from the table that is silent about it."""

    occ_symbol: str
    start: dt.datetime
    """When the lot began to be held inside the session: its entry fill, or the open for a lot bought on an earlier day. Aware."""
    end: dt.datetime
    """When it stopped being held inside the session: its sale (first in, first out, by quantity), or the close. Aware."""


@dataclass(frozen=True, slots=True)
class HeldLotCycles:
    """The held ``long_term`` lot-cycles of one Eastern session (INV-01), and how many rows of the session no entry fill named."""

    day: dt.date
    rows: tuple[HeldLotCycle, ...] = ()
    unmatched: int = 0
    """Rows of the session whose lot no `long_term` entry fill names (a lot of another strategy, or a join that stopped matching):
    left out of the judgement and counted, so a lot that is silently dropped shows up as a number."""
    silent_lots: tuple[SilentLot, ...] = ()
    """Lots held inside the session that have no row at all (the judge applies a grace of two cycles: a lot held for less is not due a row)."""


def load_held_lot_cycles(conn: sqlite3.Connection, day: dt.date) -> HeldLotCycles:
    """The held ``long_term`` lot-cycles of the Eastern session of ``day`` (INV-01, the daily invariants): every row of
    `position_price_snapshot` of the Webull paper venue whose cycle clock lies inside the exchange's session (``[open, close)`` from the
    calendar, so a 13:00 close is right and an evening row of the day before is in no session), matched to a lot by the lot's key.

    **A reader of the lots themselves, not of round trips**: a lot that was never sold still has its cycles here (`load_lot_paths` is built
    on closed round trips and would miss exactly the lot that is blind and never sells). The table has no strategy column, so a lot is named by an
    ENTRY fill of the view `long_term_fills` for the same contract at the same INSTANT as the snapshot's ``opened_at`` (the two texts are
    parsed and compared as instants, so a different spelling of one stamp does not drop a lot). A row that no entry fill names is left out of
    ``rows`` and counted in ``unmatched``: it is never silently dropped and never judged.

    **The cross-check (review N2).** The lots are also read from the fills: every Webull entry fill of the view, paired first in, first out
    by quantity with the exit fills of the same contract, gives the time each lot was held. A lot held inside the session with no matched row
    at all is a ``SilentLot``: the table that records what the exit stage saw is silent about exactly the lot it never saw. What this does NOT
    see: rows that stop early, before the lot's sale or the close (a lot with any row is not silent). Raises ``sqlite3.Error`` when a table
    cannot be read. This is the review's one reader of the table (`tests/test_nothing_reads_the_position_price_snapshot.py`)."""
    session = session_for(day)
    if session is None:
        return HeldLotCycles(day)
    lo, hi = session.open.astimezone(dt.UTC).isoformat(), session.close.astimezone(dt.UTC).isoformat()
    snaps = conn.execute(
        "SELECT cycle_at, occ_symbol, opened_at, bid, quote_age_s FROM position_price_snapshot "
        "WHERE venue = 'webull' AND cycle_at >= ? AND cycle_at < ? ORDER BY occ_symbol, opened_at, cycle_at", (lo, hi)).fetchall()
    lots: set[tuple[str, dt.datetime]] = set()
    if snaps:
        occs = sorted({str(r["occ_symbol"]) for r in snaps})
        marks = ",".join("?" for _ in occs)
        entries = conn.execute(
            f"SELECT c.occ_symbol AS occ_symbol, f.filled_at AS filled_at FROM long_term_fills AS f "
            f"JOIN option_contract AS c ON c.contract_id = f.contract_id WHERE f.leg = 'entry' AND c.occ_symbol IN ({marks})", occs).fetchall()
        lots = {(str(r["occ_symbol"]), at) for r in entries if (at := _aware(r["filled_at"])) is not None}
    rows: list[HeldLotCycle] = []
    seen: set[tuple[str, dt.datetime]] = set()
    unmatched = 0
    for r in snaps:
        cycle, opened = _aware(r["cycle_at"]), _aware(r["opened_at"])
        if cycle is None or opened is None or (str(r["occ_symbol"]), opened) not in lots:
            unmatched += 1
            continue
        seen.add((str(r["occ_symbol"]), opened))
        bid, age = r["bid"], r["quote_age_s"]
        rows.append(HeldLotCycle(cycle, str(r["occ_symbol"]), str(r["opened_at"]),
                                 float(bid) if isinstance(bid, int | float) else None,
                                 float(age) if isinstance(age, int | float) else None))
    return HeldLotCycles(day, tuple(rows), unmatched, _silent_lots(conn, session.open, session.close, seen))


def _silent_lots(conn: sqlite3.Connection, opens: dt.datetime, closes: dt.datetime,
                 seen: set[tuple[str, dt.datetime]]) -> tuple[SilentLot, ...]:
    """The Webull ``long_term`` lots held inside ``[opens, closes)`` that no row of ``seen`` names. A fill whose stamp cannot be read as an aware
    instant cannot place its lot in time and is left out (its rows, if any, are counted as unmatched by the caller)."""
    fills = conn.execute(
        "SELECT c.occ_symbol AS occ_symbol, f.filled_at AS filled_at, f.qty AS qty FROM long_term_fills AS f "
        "JOIN option_contract AS c ON c.contract_id = f.contract_id WHERE f.venue = 'webull' ORDER BY f.fill_id").fetchall()
    events: dict[str, list[tuple[dt.datetime, int, int]]] = {}
    for r in fills:
        at, qty = _aware(r["filled_at"]), r["qty"]
        if at is not None and isinstance(qty, int) and qty != 0:
            events.setdefault(str(r["occ_symbol"]), []).append((at, 0 if qty > 0 else 1, qty))
    out: list[SilentLot] = []
    for occ, found in events.items():
        found.sort(key=lambda e: (e[0], e[1]))
        waiting: list[list[Any]] = []        # [entry instant, quantity not yet sold, sold-out instant]
        for at, kind, qty in found:
            if kind == 0:
                waiting.append([at, qty, None])
                continue
            left = -qty
            for lot in waiting:
                if left <= 0:
                    break
                if lot[2] is None and lot[1] > 0:
                    take = min(lot[1], left)
                    lot[1] -= take
                    left -= take
                    if lot[1] <= 0:
                        lot[2] = at
        for entered, _remaining, sold in waiting:
            if entered >= closes or (sold is not None and sold <= opens) or (occ, entered) in seen:
                continue
            start, end = max(entered, opens), closes if sold is None else min(sold, closes)
            if start < end:
                out.append(SilentLot(occ, start, end))
    return tuple(sorted(out, key=lambda lot: (lot.start, lot.occ_symbol)))


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """Whether ``table`` has ``column`` in this ledger. A ledger migrated by an older build lacks the columns a later
    migration added, and the review (which opens it read-only and never migrates) reads such a column as absent, not
    as an error. ``table`` is one of this module's own constants."""
    return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})").fetchall())


CAPABILITY_LOOKBACK_DAYS = 25
"""Capability events are read from this many days before the day, so the level at each earlier session's open is
known when an earlier day's bad minutes are left out of the off streak."""


def load_capability_events(conn: sqlite3.Connection, day: dt.date) -> list[tuple[dt.datetime, str]]:
    """Capability events from :data:`CAPABILITY_LOOKBACK_DAYS` days before to the day after. Raises
    ``sqlite3.Error`` when the table cannot be read."""
    lo, _ = utc_bounds(day - dt.timedelta(days=CAPABILITY_LOOKBACK_DAYS))
    _, hi = utc_bounds(day + dt.timedelta(days=1))
    out: list[tuple[dt.datetime, str]] = []
    for row in conn.execute("SELECT at, level FROM capability_event WHERE at >= ? AND at < ? ORDER BY at",
                            (lo, hi)):
        when = _aware(row["at"])
        if when is not None:
            out.append((when, str(row["level"])))
    return out


PROCESS_START_PREFIX = "process start;"
"""The words every first `capability_event` row of a bot process starts with (`Application._record_capability`: "the first call
after a boot writes a ``process start;`` row; stored rows survive")."""


_DRY_RUN_START = re.compile(r"; dry_run\s*$")
"""A ``process start`` reason of a dry-run start ends ``; dry_run`` (``tbot.ops.build_id.mark_dry_run``: the mark is the LAST thing the first ladder row says). This module may not import
``tbot.ops.build_id`` (the W3 entry says that only ``app.py`` imports it), so the one pattern is written here and a test holds it equal to ``build_id.parse_start_reason(...).dry_run`` on every
text the writer produces."""


def load_process_starts(conn: sqlite3.Connection, since: dt.datetime) -> list[dt.datetime]:
    """The instants of the bot's own `process start` rows at or after ``since``, oldest first: a DURABLE record of each start of the
    bot (it survives later restarts, which the lock file's time does not). The row is written by the first cycle after a boot, so it is
    a little later than the boot itself (about a minute), and always before the session it starts. ``capability_events_enabled`` false
    writes none: the caller then has no record and says so. Raises ``sqlite3.Error`` when the table cannot be read.

    **A dry-run start is not a start of the live bot (W3 delta verify 1, 28 Nov 2026).** A ``--once`` or ``--dry-run`` start, or a blue-green candidate,
    writes its first row ending ``; dry_run`` (``tbot.ops.build_id.mark_dry_run``, W3's S8): it loaded the code of its own checkout and left the live bot running what
    it ran. The caller's use is to date the FIRST start after a write (``rule_review._first_start_after``: when a shadow step went live), and a dry-run start would
    stamp the step live while the bot still ran the old settings. Such a row is left out (:data:`_DRY_RUN_START`, the mark ``build_id.parse_start_reason`` reads, as the arms table
    and ``paper_changes`` do). A row the pattern does not match is a live start (unknown is not a dry run). A bot that runs with the build line off
    (``build_id.BUILD_LINE_ENABLED`` False) writes no token and so no mark: its dry-run starts are not told apart (documented)."""
    out: list[dt.datetime] = []
    for row in conn.execute("SELECT at, reason FROM capability_event WHERE reason LIKE ? AND at >= ? ORDER BY at",
                            (PROCESS_START_PREFIX + "%", since.astimezone(dt.UTC).isoformat())):
        when = _aware(row["at"])
        if when is None or _DRY_RUN_START.search(str(row["reason"])):
            continue
        out.append(when)
    return out


# ---------------------------------------------------------------------------- streams


def floor_word(independent_n: int, sessions: int = FLOOR_SESSIONS) -> str:
    """"insufficient" below 30 independent trades or 15 judged sessions. Above both, the stream may be
    read; it is still a shadow opinion and never an edge."""
    if independent_n < FLOOR_TRADES or sessions < FLOOR_SESSIONS:
        return INSUFFICIENT
    return "at the floor (an opinion of kind S, not an edge)"


def is_graded(row: PredictionRow) -> bool:
    """WIN or LOSS with a recorded dollar result. A row with no recorded exit is not a loss."""
    return bool(row.resolved and row.resolution in ("WIN", "LOSS") and row.pnl_dollars is not None)


def strategy_of_row(row: PredictionRow) -> str:
    from tbot.learning.tier_promotion import strategy_group_of

    group = strategy_group_of(row.signal)
    if group:
        return group
    if row.signal and row.signal.startswith("opening_drive"):
        return "opening_drive"
    return row.signal or "unknown"


def kind_of_row(row: PredictionRow) -> str:
    """``what_if`` for a counterfactual signal, a row a risk rule refused, or a ``long_term``
    proposal (graded after its hold hours, not by the live exit); ``shadow`` otherwise."""
    if (row.signal in COUNTERFACTUAL_SIGNALS or not row.risk_allowed
            or row.table == LONG_TERM_PREDICTION_TABLE):
        return "what_if"
    return "shadow"


@dataclass(frozen=True, slots=True)
class StreamStats:
    strategy: str
    kind: str
    label: str
    rows: int
    contracts: int
    graded: int
    unknown: int
    open: int
    independent_n: int
    independent_wins: int
    independent_net: float
    raw_net: float
    raw_wins: int
    raw_losses: int
    excluded_degraded: int
    first_at: dt.datetime | None
    last_at: dt.datetime | None
    refusing: Mapping[str, int]
    sole: Mapping[str, int]
    summary: pnl.PnlSummary | None = None
    """The independent windows' dollars summarised (MONEY-FIGURES, 25 Nov 2026): n, mean, and the SE or why there is none. A stream
    is one day's rows, so it is one session and has no SE of its own (the windows of a day are not independent draws)."""

    @property
    def independent_se(self) -> float | None:
        """The independent windows' SE, or ``None`` (a day's stream is one session: :attr:`summary` says why)."""
        return None if self.summary is None else self.summary.se

    @property
    def independent_lower(self) -> float | None:
        """The one-sided 95% t lower bound of the independent windows' mean, or ``None`` when there is no SE."""
        return None if self.summary is None else self.summary.lower

    @property
    def sample_note(self) -> str:
        """The noise label for a shadow strategy's stream, whatever its size (18 Nov 2026); the paper
        strategy's stream keeps the floor word."""
        if self.strategy in SHADOW_STRATEGIES:
            return noise_label(self.independent_n)
        return floor_word(self.independent_n, 1)


def stream_stats(strategy: str, kind: str, label: str, rows: Sequence[PredictionRow],
                 windows: Sequence[Any] = ()) -> StreamStats:
    """One stream's counts. Rows inside a degraded window are excluded and counted; unresolved rows
    are open; resolved rows with no WIN/LOSS result are unknown; only graded rows are summed, and the
    independent subset comes from ``independent_rows`` (non-overlapping hold windows)."""
    kept = drop_degraded(rows, windows)
    excluded = len(rows) - len(kept)
    graded = [r for r in kept if is_graded(r)]
    indep = independent_rows_in_total_order(graded)
    sets = [_rule_set(r.refusing_rule) for r in kept if r.refusing_rule]
    times = sorted(r.cycle_at for r in kept)
    return StreamStats(
        strategy=strategy, kind=kind, label=label, rows=len(kept),
        contracts=len({r.occ_symbol for r in kept}), graded=len(graded),
        unknown=sum(1 for r in kept if r.resolved and not is_graded(r)),
        open=sum(1 for r in kept if not r.resolved),
        independent_n=len(indep),
        independent_wins=sum(1 for r in indep if (r.pnl_dollars or 0.0) > 0),
        independent_net=round(sum(r.pnl_dollars or 0.0 for r in indep), 2),
        raw_net=round(sum(r.pnl_dollars or 0.0 for r in graded), 2),
        raw_wins=sum(1 for r in graded if (r.pnl_dollars or 0.0) > 0),
        raw_losses=sum(1 for r in graded if (r.pnl_dollars or 0.0) <= 0),
        excluded_degraded=excluded, first_at=times[0] if times else None,
        last_at=times[-1] if times else None,
        refusing=any_blockers(sets), sole=sole_blockers(sets),
        summary=pnl.summarize([r.pnl_dollars for r in indep], session_keys=[r.market_date for r in indep], unit="window"))


def group_streams(rows: Sequence[PredictionRow], windows: Sequence[Any] = ()) -> list[StreamStats]:
    """Rows grouped by ``(strategy, kind, label)``; a kind is never blended into another."""
    buckets: dict[tuple[str, str, str], list[PredictionRow]] = {}
    for row in rows:
        kind = kind_of_row(row)
        label = row.signal if kind == "what_if" and row.signal in COUNTERFACTUAL_SIGNALS else (
            "long_term proposals" if row.table == LONG_TERM_PREDICTION_TABLE else
            (row.signal or "unknown") + ("" if row.risk_allowed else " (refused by a risk rule)"))
        buckets.setdefault((strategy_of_row(row), kind, label), []).append(row)
    return [stream_stats(s, k, lab, rs, windows) for (s, k, lab), rs in sorted(buckets.items())]


def load_table_predictions(conn: sqlite3.Connection, day: dt.date, table: str) -> list[PredictionRow]:
    """The day's rows of one prediction table. Raises ``sqlite3.Error`` when the table cannot be read."""
    return load_shadow_predictions(conn, start=day, end=day, table=table)


def load_paper_closed(conn: sqlite3.Connection, day: dt.date) -> list[dict[str, Any]]:
    """Real closed trades of the day from ``trade_postmortem``. ``net`` stays ``None`` when unknown. Raises
    ``sqlite3.Error`` when the table cannot be read."""
    rows = conn.execute(
        "SELECT strategy, occ_symbol, quantity, opened_at, closed_at, net, status, venue, why, entry_gap_s, "
        "exit_gap_s FROM trade_postmortem WHERE market_date = ? ORDER BY closed_at", (day.isoformat(),)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------- bars


@dataclass(frozen=True, slots=True)
class Bar:
    ts: dt.datetime
    o: float
    hi: float
    lo: float
    c: float


@dataclass(frozen=True, slots=True)
class BarSet:
    bars: tuple[Bar, ...]
    source: str | None
    unmatched: int
    path: str


class MixedBarSources(ValueError):
    """The bar file holds more than one source or tier for the series; one snapshot never mixes them."""


def load_final_bars(path: str | Path, *, session: Session, symbol: str = "TSLA",
                    interval: str = "1m") -> BarSet:
    """Final 1-minute bars of ``session`` from a ``webull-<date>.jsonl`` file.

    A bar is used only when a ``final`` line names the ``content_hash`` of one of its ``version``
    lines, and the LAST final for a bar time wins. One source and one delay tier only: a file that
    mixes them raises :class:`MixedBarSources`. A missing file is an empty set, never zero bars.
    """
    versions: dict[tuple[str, str], dict[str, Any]] = {}
    finals: dict[str, str] = {}
    tiers: set[tuple[Any, Any]] = set()
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("symbol") != symbol or rec.get("interval") != interval:
                    continue
                kind, bar_ts = rec.get("kind"), rec.get("bar_ts")
                if not isinstance(bar_ts, str):
                    continue
                if kind == "version":
                    versions[(bar_ts, str(rec.get("content_hash")))] = rec
                    tiers.add((rec.get("source"), rec.get("delay_minutes")))
                elif kind == "final":
                    finals[bar_ts] = str(rec.get("content_hash"))
                    tiers.add((rec.get("source"), rec.get("delay_minutes")))
    except OSError:
        return BarSet((), None, 0, str(path))
    if len(tiers) > 1:
        raise MixedBarSources(f"{path}: more than one source or delay tier {sorted(map(str, tiers))}")
    bars: list[Bar] = []
    unmatched = 0
    for bar_ts, digest in finals.items():
        rec = versions.get((bar_ts, digest))
        when = _aware(bar_ts)
        if rec is None or when is None:
            unmatched += 1
            continue
        if not (session.open <= when < session.close):
            continue
        try:
            bars.append(Bar(when, float(rec["o"]), float(rec["h"]), float(rec["l"]), float(rec["c"])))
        except (KeyError, TypeError, ValueError):
            unmatched += 1
    bars.sort(key=lambda b: b.ts)
    source = next(iter(tiers))[0] if tiers else None
    return BarSet(tuple(bars), source, unmatched, str(path))


# ---------------------------------------------------------------------------- legs and triggers


@dataclass(frozen=True, slots=True)
class Leg:
    """A move whose pivots are known only AFTER the fact. A ceiling on what existed, not a rule."""

    start: dt.datetime
    end: dt.datetime
    start_px: float
    end_px: float
    kind: str = "hindsight"
    label: str = "hindsight, not a rule"

    @property
    def move(self) -> float:
        return self.end_px / self.start_px - 1.0

    @property
    def direction(self) -> str:
        return "up" if self.end_px >= self.start_px else "down"


@dataclass(frozen=True, slots=True)
class Trigger:
    """A state known at the close of minute ``at``: only bars through ``at`` were read."""

    kind: str
    at: dt.datetime
    direction: str
    close: float
    detail: str


class _ZigZag:
    """Online zig-zag. :meth:`push` takes one close and returns ``(pivot_index, new_direction)`` the
    moment a reversal of ``reversal`` from the running extreme is CONFIRMED by that close, else
    ``None``. The pivot is the earlier extreme; the bar that proved it is the one just pushed, and is
    the only bar a rule could have acted on. State depends on closes already pushed and nothing later."""

    def __init__(self, reversal: float) -> None:
        self.reversal = reversal
        self.closes: list[float] = []
        self.i_hi = self.i_lo = self.i_ext = 0
        self.direction = 0

    def push(self, close: float) -> tuple[int, int] | None:
        closes, rev = self.closes, self.reversal
        closes.append(close)
        i = len(closes) - 1
        if i == 0:
            return None
        if self.direction == 0:
            if close > closes[self.i_hi]:
                self.i_hi = i
            if close < closes[self.i_lo]:
                self.i_lo = i
            if close >= closes[self.i_lo] * (1.0 + rev) and self.i_lo < i:
                self.direction, self.i_ext = 1, i
                return self.i_lo, 1
            if close <= closes[self.i_hi] * (1.0 - rev) and self.i_hi < i:
                self.direction, self.i_ext = -1, i
                return self.i_hi, -1
        elif self.direction == 1:
            if close > closes[self.i_ext]:
                self.i_ext = i
            elif close <= closes[self.i_ext] * (1.0 - rev):
                pivot = self.i_ext
                self.direction, self.i_ext = -1, i
                return pivot, -1
        else:
            if close < closes[self.i_ext]:
                self.i_ext = i
            elif close >= closes[self.i_ext] * (1.0 + rev):
                pivot = self.i_ext
                self.direction, self.i_ext = 1, i
                return pivot, 1
        return None


def _zigzag(closes: Sequence[float], reversal: float) -> Iterator[tuple[int, int, int]]:
    """``(confirm_index, pivot_index, new_direction)`` for every confirmed reversal, in order."""
    state = _ZigZag(reversal)
    for i, close in enumerate(closes):
        event = state.push(close)
        if event is not None:
            yield i, event[0], event[1]


def hindsight_legs(bars: Sequence[Bar], reversal: float = 0.006) -> list[Leg]:
    """Legs between zig-zag pivots, using the whole day. HINDSIGHT: a pivot is known only after the
    reversal that confirms it. Every leg is labelled "hindsight, not a rule"."""
    closes = [b.c for b in bars]
    events = list(_zigzag(closes, reversal))
    if not events:
        return []
    pivots = [p for _, p, _ in events]
    # the final leg runs from the last pivot to the extreme in the direction it confirmed
    pick = max if events[-1][2] == 1 else min
    tail = pick(range(pivots[-1], len(closes)), key=lambda i: closes[i])
    if tail != pivots[-1]:
        pivots.append(tail)
    return [Leg(bars[a].ts, bars[b].ts, closes[a], closes[b]) for a, b in itertools.pairwise(pivots)]


def causal_triggers(bars: Sequence[Bar], *, impulse_pct: float = 0.004, impulse_bars: int = 5,
                    leg_pct: float = 0.008, leg_bars: int = 30, refractory_bars: int = 30,
                    drive_pct: float = 0.0015, flip_pct: float = 0.006) -> list[Trigger]:
    """Triggers decided at the close of minute t from bars[0..t] only.

    Four kinds: ``impulse`` (a 0.4% move in 5 minutes, 30-minute refractory), ``leg30`` (0.8% in 30
    minutes), ``drive_state`` (the first minute the close is 0.15% or more from the open, each side)
    and ``flip`` (a reversal of 0.6% from the running extreme, confirmed on this bar). The test of
    causality: cutting the bars after t must not change any trigger at or before t.
    """
    out: list[Trigger] = []
    if not bars:
        return out
    open_px = bars[0].o
    last_impulse = last_leg = None
    state = 0
    closes: list[float] = []
    zigzag = _ZigZag(flip_pct)
    for t, bar in enumerate(bars):
        closes.append(bar.c)
        c = bar.c
        flipped = zigzag.push(c)
        if t >= impulse_bars:
            r = c / closes[t - impulse_bars] - 1.0
            if abs(r) >= impulse_pct and (last_impulse is None or t - last_impulse >= refractory_bars):
                last_impulse = t
                out.append(Trigger("impulse", bar.ts, "up" if r > 0 else "down", c, f"{r:+.2%} in {impulse_bars} min"))
        if t >= leg_bars:
            r = c / closes[t - leg_bars] - 1.0
            if abs(r) >= leg_pct and (last_leg is None or t - last_leg >= refractory_bars):
                last_leg = t
                out.append(Trigger("leg30", bar.ts, "up" if r > 0 else "down", c, f"{r:+.2%} in {leg_bars} min"))
        drift = c / open_px - 1.0
        now_state = 1 if drift >= drive_pct else (-1 if drift <= -drive_pct else 0)
        if now_state != 0 and now_state != state:
            out.append(Trigger("drive_state", bar.ts, "up" if now_state > 0 else "down", c, f"{drift:+.2%} from the open"))
        state = now_state
        if flipped is not None:
            out.append(Trigger("flip", bar.ts, "up" if flipped[1] > 0 else "down", c,
                               f"reversal of {flip_pct:.1%} confirmed"))
    return out


# ---------------------------------------------------------------------------- the book pick


@dataclass(frozen=True, slots=True)
class Pick:
    occ_symbol: str
    right: str
    strike: float
    dte: int
    delta: float
    ask: float
    bid: float
    spread: float
    kind: str
    snapshot_key: str
    taken_at: dt.datetime
    source: str


def _spread_share(q: Any) -> float | None:
    if q.bid is None or q.ask is None or q.ask <= 0 or q.ask < q.bid:
        return None
    return (q.ask - q.bid) / q.ask


def pick_from_book(snapshot: Any, direction: str, kind: str, *, max_quote_age_s: float = 120.0) -> Pick | None:
    """An approximate pick from ONE snapshot (not the bot's picker): ``short`` is 5 to 45 DTE, |delta|
    at least 0.20, the lowest spread share; ``long_term`` is 14 to 90 DTE, |delta| 0.25 to 0.45, under
    $1,000, nearest 28 DTE then the lowest spread share. A quote with an unknown age, delta, bid or ask
    is skipped (unknown is not zero)."""
    if kind not in ("short", "long_term"):
        raise ValueError(f"unknown pick kind {kind!r}")
    right = "C" if direction == "up" else "P"
    chosen: tuple[Any, ...] | None = None
    for occ, q in snapshot.quotes.items():
        if str(q.right).upper()[:1] != right:
            continue
        share = _spread_share(q)
        age = getattr(q, "quote_age_s", None)
        if share is None or q.delta is None or age is None or age > max_quote_age_s:
            continue
        dte = (q.expiry - snapshot.session_date).days
        d = abs(q.delta)
        if kind == "short":
            if not (5 <= dte <= SHORT_MAX_DTE) or d < 0.20:
                continue
            key: tuple[float, ...] = (share, 0.0)
        elif kind == "long_term":
            if not (14 <= dte <= 90 and 0.25 <= d <= 0.45) or q.ask * 100.0 >= 1000.0:
                continue
            key = (abs(dte - 28), share)
        else:
            continue
        cand = (key, occ, q, dte)
        if chosen is None or (cand[0], cand[1]) < (chosen[0], chosen[1]):
            chosen = cand
    if chosen is None:
        return None
    _, occ, q, dte = chosen
    return Pick(occ, str(q.right).upper()[:1], q.strike, dte, q.delta, q.ask, q.bid, q.ask - q.bid, kind,
                snapshot.snapshot_key, snapshot.taken_at, snapshot.source)


@dataclass(frozen=True, slots=True)
class LegResult:
    leg: Leg
    kind: str
    pick: Pick | None
    exit_bid: float | None
    pnl: float | None
    note: str


def first_at_or_after(index: Sequence[tuple[dt.datetime, str]], at: dt.datetime) -> tuple[dt.datetime, str] | None:
    for taken_at, key in index:
        if taken_at >= at:
            return taken_at, key
    return None


def leg_result(leg: Leg, kind: str, entry: Any | None, exit_snap: Any | None) -> LegResult:
    """P&L of the pick at the leg's end: bid at the exit snapshot minus ask at the entry snapshot, times
    100, before fees. A HINDSIGHT UPPER BOUND. The pick and its ask come from ONE snapshot; the exit bid
    must come from a snapshot of the same source, else it is unknown (never mixed, never zero)."""
    if entry is None:
        return LegResult(leg, kind, None, None, None, "no book snapshot at the entry time")
    pick = pick_from_book(entry, leg.direction, kind)
    if pick is None:
        return LegResult(leg, kind, None, None, None, "no contract passed the pick rules in that snapshot")
    if exit_snap is None:
        return LegResult(leg, kind, pick, None, None, "no book snapshot at the leg's end")
    if exit_snap.source != entry.source:
        return LegResult(leg, kind, pick, None, None,
                         f"exit snapshot source {exit_snap.source!r} differs from entry {entry.source!r}")
    q = exit_snap.quotes.get(pick.occ_symbol)
    if q is None or q.bid is None or q.ask is None or q.ask < q.bid:
        return LegResult(leg, kind, pick, None, None, "no two-sided bid for the pick at the leg's end")
    return LegResult(leg, kind, pick, q.bid, round((q.bid - pick.ask) * 100.0, 2), "")


# ---------------------------------------------------------------------------- hypotheses


GRID_FRACTION = 0.02
"""One grid step is 2 percent of the key's BOUNDS range: the tuner's own dead zone
(``parameter_tuner.DEAD_ZONE_FRACTION``), the smallest change that matters and never a leap."""

LOSING_STREAK_SESSIONS = 3
"""A strategy that lost on each of its last 3 traded sessions gets a step aimed at its losses (the operator, 21 Nov 2026,
19:44:20 ET, line 11: "you have to update the parameters and rerun it again. Not stopping it."). It is NEVER switched off
by this review: until 21 Nov 2026 this count switched the strategy's `<strategy>_enabled` row off."""

LOOSER_SIGN: dict[str, int] = {
    # +1: raising the value lets more through (looser); -1: lowering it does. Each line cites the code that
    # READS the key, checked 18 Nov 2026 (src/tbot/...); tests/test_eod_review_directions.py pins every one.
    # shadow_learning/compute/opening_drive.py:1375  `if abs(move) + _MOVE_EPS < threshold: return no(...)`
    "opening_drive_move_threshold": -1,
    # shadow_learning/compute/macd_rsi.py:610  `call = (r.rsi <= profile.rsi_low and ...)`
    "macd_rsi_rsi_low": +1,
    # shadow_learning/compute/macd_rsi.py:612  `put = (r.rsi >= profile.rsi_high and ...)`
    "macd_rsi_rsi_high": -1,
    # shadow_learning/compute/macd_rsi.py:617  `if r.adx < profile.adx_flat:` the signal is ignored as flat
    "macd_rsi_adx_flat": -1,
    # app.py:7257  `if waited < cool: return blocked("cool-off ...")`
    "macd_rsi_cooloff_min": -1,
    # shadow_learning/compute/macd_rsi.py:257 and :584  `last = open + window_end_min`; `first <= slot_close <= last`
    "macd_rsi_last_signal_min": +1,
    # shadow_learning/research/lab_signals.py:259  `if r <= rsi_low: direction = "up"`
    "signal_desk_mean_reversion_rsi_low": +1,
    # shadow_learning/research/lab_signals.py:261  `elif r >= rsi_high: direction = "down"`
    "signal_desk_mean_reversion_rsi_high": -1,
    # shadow_learning/research/lab_signals.py:318  `strength = min(0.75, floor + min(1.0, hist) * 0.55)`. The floor
    # is ADDED to a cross's strength, so a LOWER floor weakens every cross: 0.0 is the strictest value of the
    # grid, not the lenient one (18 Nov: strengths 0.20-0.26 before the 14:19 ET change to 0.0, 0.01 after).
    "signal_desk_macd_cross_floor": +1,
    # learning/shadow.py:805  `if used >= ceiling: stats.rows_over_ceiling += 1` (no row is written)
    "shadow_confidence_refusal_max_rows_per_day": +1,
}
"""Which way each shadow key loosens, read from the code that uses it (``shadow_learning/compute/macd_rsi.py``,
``shadow_learning/research/lab_signals.py``, ``learning/shadow.py``). A test holds that every allow-list key has one."""

REVIEW_GRIDS: dict[str, tuple[float, float, float]] = {
    "shadow_confidence_refusal_max_rows_per_day": (1, 390, 50),
}
"""``(low, high, step)`` for a shadow key with no BOUNDS entry. The what-if recorder may write at most
one row a cycle, 390 a session (``config.py``); the 50-row step is this review's own. The line says so."""


def key_grid(key: str) -> tuple[float, float, float, str]:
    """``(low, high, step, where)`` of a shadow key's grid. ``where`` says whose grid it is."""
    if key in REVIEW_GRIDS:
        lo, hi, step = REVIEW_GRIDS[key]
        return lo, hi, step, "this review's own grid (no BOUNDS entry)"
    from tbot.storage.config_table import BOUNDS

    lo, hi = BOUNDS[key]
    return lo, hi, GRID_FRACTION * (hi - lo), f"{GRID_FRACTION:.0%} of its BOUNDS range {lo:g} to {hi:g}"


MAX_STEP_FRACTION = 0.10
"""A step is never more than a tenth of the value it moves from, and never more than the grid step: a lever moves
a little at a time, so one night's noisy sample cannot throw it across its range (18 Nov: 0.0015 would have
dropped 66 percent in one grid step)."""

MIN_STEP_OF_GRID = 0.1
"""...and at least a tenth of the grid step, so a value at zero (a floor of 0.0) can still move."""


def grid_note(key: str, current: float) -> str | None:
    """Says so when the value the bot runs on is outside the key's grid; ``None`` when it is inside."""
    lo, hi, _, _ = key_grid(key)
    if current < lo or current > hi:
        return f"its value now ({current:g}) is outside the key's grid ({lo:g} to {hi:g})"
    return None


def _is_count(key: str) -> bool:
    from tbot.config import DEFAULTS

    default = DEFAULTS.get(key)
    return key in REVIEW_GRIDS or (isinstance(default, int) and not isinstance(default, bool))


def next_value(key: str, current: float, direction: str) -> float | int | None:
    """The key's next value one step ``looser`` or ``tighter`` than ``current``: the grid step, but no more than
    a tenth of ``current`` (:data:`MAX_STEP_FRACTION`), clamped to the key's bounds. ``None`` when ``current``
    is already at or past the end of the grid in that direction (a value off its grid never raises: it gets no
    step, or is clamped back inside when the step runs toward the grid). A count stays a whole number.
    Code arithmetic only.

    A key on the deny list, off the allow-list or with no known direction raises: a paper, pinned or risk
    setting never gets a value from this review."""
    if direction not in ("looser", "tighter"):
        raise ValueError(f"direction {direction!r} is not looser or tighter")
    if is_denied(key) or key not in shadow_allow_list() or key not in LOOSER_SIGN:
        raise ValueError(f"{key!r} is not a shadow setting this review may give a value")
    lo, hi, step, _ = key_grid(key)
    used = min(step, max(MAX_STEP_FRACTION * abs(current), MIN_STEP_OF_GRID * step))
    sign = LOOSER_SIGN[key] * (1 if direction == "looser" else -1)
    raw = min(hi, max(lo, current + sign * used))
    if _is_count(key):
        value: float | int = round(raw)
    else:
        decimals = min(10, max(0, 3 - math.floor(math.log10(used))))      # three significant digits of the step
        value = round(raw, decimals)
    return value if (value - current) * sign > 0 else None


def noise_label(n: int) -> str:
    """How much to trust a sample of ``n`` independent trades. It never blocks a line (18 Nov 2026)."""
    if n <= 0:
        return "no trades yet"
    if n < 10:
        return "noisy"
    if n < 30:
        return "still noisy"
    return "less noisy"


def sample_text(n: int, wins: int, net: float, sessions: int) -> str:
    """A shadow or what-if sample. Its dollars are modelled from the recorded book with no fee in any row (GA-D22,
    20 Nov 2026: 369 of 369 rows), so the sentence says "before fees"; the paper net is after fees."""
    days = "one day" if sessions <= 1 else f"{sessions} days"
    return f"n={n} independent, {wins} wins, net {_money(net)} before fees: {days}, {noise_label(n)}"


ACTIONS = ("loosen", "tighten", "keep", "already_off", "paper")
NO_SETTING_ACTIONS = ("keep", "already_off", "paper")


@dataclass(frozen=True, slots=True)
class Hypothesis:
    """One shadow tuning line for tomorrow, from today's trades whatever their number.

    ``action`` is ``loosen`` or ``tighten`` (one step of ``key``, from ``current`` to ``value``), ``keep`` (no
    setting changes), ``already_off`` (the operator turned the strategy's own ``<strategy>_enabled`` row off: nothing to
    tune; this review never turns one off, 21 Nov 2026) or ``paper`` (the strategy
    runs in act mode, so it is paper: needs the operator's word, no setting and no value). The value is code
    arithmetic on the key's grid; no model writes it. ``n``, ``wins`` and ``net`` are the day's independent
    trades and carry a noise label in the line; ``pending`` trades are still open or not yet graded.
    """

    strategy: str
    action: str
    key: str | None
    current: float | int | bool | None
    value: float | int | bool | None
    n: int
    wins: int
    net: float
    sessions: int
    evidence: str
    reason: str
    judge: str
    retire_rule: str
    excluded: str = ""
    """How much of the day was left out of the sample (minutes and rows), said in the line."""
    pending: int = 0

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"action {self.action!r} is not one of {ACTIONS}")
        if self.key is not None and (is_denied(self.key) or self.key not in shadow_allow_list()):
            raise ValueError(f"{self.key!r} may not be named by a shadow tuning line")
        if self.action in NO_SETTING_ACTIONS:
            if self.key is not None or self.value is not None:
                raise ValueError(f"a {self.action} line changes no setting")
        else:
            if self.key is None or self.current is None or self.value is None:
                raise ValueError("a loosen or tighten line names its key, its value now and its next value")
            lo, hi, _, _ = key_grid(self.key)
            if not lo <= self.value <= hi:
                raise ValueError(f"{self.value!r} is outside the grid of {self.key!r}")
            moved = (self.value - self.current) * LOOSER_SIGN[self.key]
            if (self.action == "loosen" and moved <= 0) or (self.action == "tighten" and moved >= 0):
                raise ValueError(f"{self.value!r} moves {self.key!r} the wrong way for {self.action}")

    @property
    def sample(self) -> str:
        text = sample_text(self.n, self.wins, self.net, self.sessions)
        if self.pending:
            text += f"; {self.pending} trade(s) still open or not yet graded"
        return text

    def line(self) -> str:
        head = f"[{self.strategy}] "
        if self.action == "keep":
            head += "KEEP, no setting changes."
        elif self.action == "paper":
            head += ("runs in act mode (it places real paper orders): needs your word. This review names no "
                     "setting and no value for it.")
        elif self.action == "already_off":
            head += (f"already OFF: `{self.strategy}_enabled` is false, so there is nothing to tune and no "
                     "repeated off line.")
        else:
            where = key_grid(self.key)[3]
            head += (f"{self.action.upper()} one step: `{self.key}` from {self.current} to {self.value} "
                     f"(grid: {where}; a step is never more than {MAX_STEP_FRACTION:.0%} of the value).")
        tail = ("" if self.action in NO_SETTING_ACTIONS
                else " The operator sets it with config_sync --set after the close.")
        left = f" Left out of the day: {self.excluded}." if self.excluded else ""
        return (f"{head} Sample: {self.sample}.{left} Evidence: {self.evidence}. Why: {self.reason}. "
                f"Judge: {self.judge}. Retire rule: {self.retire_rule}.{tail} This review sets nothing.")


@dataclass(frozen=True, slots=True)
class Change:
    """A shadow setting the operator changed, so the next review can judge it on trades after it."""

    strategy: str
    key: str
    changed_at: dt.datetime
    retire_rule: str

    def __post_init__(self) -> None:
        if self.changed_at.tzinfo is None:
            raise ValueError("changed_at must be timezone-aware")
        if is_denied(self.key) or self.key not in shadow_allow_list():
            raise ValueError(f"{self.key!r} is not a shadow setting this review may track")


def row_excluded(row: PredictionRow, windows: Sequence[Any]) -> bool:
    """A row is left out when its decision (``cycle_at``) or its outcome (``outcome_at``) falls inside an
    excluded window: a decision made while the system was degraded is as suspect as an outcome it could not
    grade (CLAUDE.md section 5)."""
    for when in (row.cycle_at, row.outcome_at):
        if when is not None and when.tzinfo is not None and any(w.covers(when) for w in windows):
            return True
    return False


def reading_in_windows(bar: Mapping[str, Any], windows: Sequence[Any]) -> bool:
    """Whether a stored `macd_rsi_bar` reading falls inside an excluded window: its close (``closes_at``) or its start (``bar_ts``) is
    covered (DR-LEARN fix round 1, review SHOULD-FIX-2). A reading whose two stamps cannot be read is not placed and returns False (the
    replay leaves a reading with no stamp out on its own)."""
    for name in ("closes_at", "bar_ts"):
        when = bar.get(name)
        when = when if isinstance(when, dt.datetime) else _aware(when)
        if when is not None and when.tzinfo is not None and any(w.covers(when) for w in windows):
            return True
    return False


def drop_degraded(rows: Sequence[PredictionRow], windows: Sequence[Any]) -> list[PredictionRow]:
    """Rows decided or graded inside an excluded window are left out of any count and any judged record: an
    outage is not a market condition (CLAUDE.md section 5)."""
    return [row for row in rows if not row_excluded(row, windows)]


def after_bump(rows: Sequence[PredictionRow], started_at: dt.datetime | None) -> list[PredictionRow]:
    """Rows at or after the change. A change is judged only on trades after it (CLAUDE.md section 5,
    point-in-time gating); with no change recorded every row counts."""
    if started_at is None:
        return list(rows)
    if started_at.tzinfo is None:
        raise ValueError("started_at must be timezone-aware")
    return [r for r in rows if r.cycle_at >= started_at]


def judge_change(rows: Sequence[PredictionRow], started_at: dt.datetime | None) -> dict[str, Any]:
    """Independent count, wins, net and judged sessions of a change's own window."""
    graded = [r for r in after_bump(rows, started_at) if is_graded(r) and r.risk_allowed]
    indep = independent_rows_in_total_order(graded)
    return {"independent_n": len(indep),
            "wins": sum(1 for r in indep if (r.pnl_dollars or 0.0) > 0),
            "net": round(sum(r.pnl_dollars or 0.0 for r in indep), 2),
            "sessions": len({r.market_date for r in graded})}


@dataclass(frozen=True, slots=True)
class DaySample:
    """A shadow strategy's own trades, from the day's record whatever their number.

    ``n``, ``wins`` and ``net`` are today's independent own trades (risk allowed, graded, outside degraded
    windows). ``what_if_*`` are the same for the trades it would have made (a counterfactual or a risk
    refusal). ``recent`` is the net of each of its last traded sessions, oldest first, up to
    :data:`LOSING_STREAK_SESSIONS` of them, today included."""

    strategy: str
    n: int
    wins: int
    net: float
    what_if_n: int
    what_if_wins: int
    what_if_net: float
    sessions: int
    recent: tuple[float, ...]
    excluded_rows: int = 0
    """The strategy's rows of the day that fell inside an excluded window and were left out."""
    pending: int = 0
    """Today's own trades still open or resolved with no WIN/LOSS result: today's result is not known yet."""
    worst: tuple[str, str] | None = None
    """``(signal, side)`` of the group of today's own trades that lost the most, or ``None`` when none lost."""


def _placed(row: Any) -> bool:
    """True when the row has an aware ``cycle_at`` and an aware ``resolve_after``: a window the sweep can place."""
    start, end = getattr(row, "cycle_at", None), getattr(row, "resolve_after", None)
    return (isinstance(start, dt.datetime) and isinstance(end, dt.datetime)
            and start.tzinfo is not None and end.tzinfo is not None)


def _total_key(row: Any) -> tuple[Any, ...]:
    return (row.resolve_after, row.cycle_at, str(getattr(row, "signal", None) or ""), str(getattr(row, "occ_symbol", None) or ""),
            str(getattr(row, "table", None) or ""), getattr(row, "id", None) or 0)


def independent_rows_in_total_order(rows: Iterable[Any]) -> list[Any]:
    """:func:`tbot.learning.shadow.independent_rows`, with the input put in a TOTAL order first (F13, 24 Nov 2026).

    **The mistake.** The shared sweep sorts on ``(resolve_after, cycle_at)`` only and keeps the first row of a tie, so the
    row it kept was the one that came first in the INPUT list: the order the ledger gave. A desk plain row and its mirror
    (the opposite bet) often tie on both; which one a day's figure kept was a fact about the load order, not about the
    day: on 20 Nov 2026 the pooled desk figure was +$205 or -$25 with the same rows, and on 23 Nov -$62 or -$77 (300
    random shuffles gave both outcomes). The window COUNT never depends on the order (tied rows are the same interval);
    the wins and the dollars do.

    **The rule.** ``(resolve_after, cycle_at, signal, occ_symbol, table, id)``. The table is unique on
    ``(cycle_at, occ_symbol)`` and ``(table, id)`` names one row, so the key is total. The tie-break (alphabetical by
    signal, then contract) is arbitrary: it is a fixed rule, not a statement about which row is better. Rows the sweep
    cannot place (no time, or a naive one) are passed on unsorted for the shared sweep to exclude, count and warn about.

    The shared function is NOT edited: the bot and every learner load it. Every review module calls this one, and
    ``tests/test_the_desk_streams_were_pooled.py`` fails the build if one calls the shared sweep directly."""
    rows = list(rows)
    placed = sorted((r for r in rows if _placed(r)), key=_total_key)
    return independent_rows(placed + [r for r in rows if not _placed(r)])


def _independent_net(rows: Sequence[PredictionRow]) -> tuple[int, int, float]:
    indep = independent_rows_in_total_order([r for r in rows if is_graded(r)])
    return (len(indep), sum(1 for r in indep if (r.pnl_dollars or 0.0) > 0),
            round(sum(r.pnl_dollars or 0.0 for r in indep), 2))


def _independent_values(rows: Sequence[PredictionRow]) -> tuple[float, ...]:
    """The dollars of each independent window of ``rows``, in the sweep's order: the values behind :func:`_independent_net`
    (MONEY-FIGURES, 25 Nov 2026), so the daily rule review can print an SE beside the sum. Same rows, same sweep."""
    indep = independent_rows_in_total_order([r for r in rows if is_graded(r)])
    return tuple(float(r.pnl_dollars or 0.0) for r in indep)


def strategy_samples(rows: Sequence[PredictionRow], day: dt.date, windows: Sequence[Any] = (),
                     bumps: Mapping[str, dt.datetime | None] | None = None) -> dict[str, DaySample]:
    """One :class:`DaySample` per shadow strategy from ``rows`` (every shadow prediction through ``day``).
    Independent counts are taken per Eastern day, as a window never crosses a session. A strategy's
    trades are judged only from its current parameter-version bump (``bumps``), never before it."""
    # ARMS-WHILE-REFUSED fix round (24 Nov 2026): an arm row (N0, L1, L2) tests the contract filters; it is not the drive's practice trade.
    rows = [r for r in rows if r.signal not in ARM_SIGNALS]
    kept = [r for r in drop_degraded(rows, windows) if r.market_date <= day]
    out: dict[str, DaySample] = {}
    for strategy in SHADOW_STRATEGIES:
        tags = _tags(strategy)
        day_rows = [r for r in rows if r.market_date == day and strategy_of_row(r) == strategy]
        excluded_rows = len(day_rows) - len(drop_degraded(day_rows, windows))
        kept_s = after_bump(kept, (bumps or {}).get(strategy))
        own = [r for r in kept_s if r.signal in tags and r.risk_allowed and is_graded(r)]
        by_day: dict[dt.date, list[PredictionRow]] = {}
        for row in own:
            by_day.setdefault(row.market_date, []).append(row)
        nets = [(d, _independent_net(rs)[2]) for d, rs in sorted(by_day.items())]
        n, wins, net = _independent_net(by_day.get(day, []))
        what_if = [r for r in kept_s if r.market_date == day and strategy_of_row(r) == strategy
                   and kind_of_row(r) == "what_if"]
        wn, ww, wnet = _independent_net(what_if)
        today_own = [r for r in kept_s if r.signal in tags and r.risk_allowed and r.market_date == day]
        pending = sum(1 for r in today_own if not is_graded(r))
        groups: dict[tuple[str, str], float] = {}
        for r in independent_rows_in_total_order([r for r in today_own if is_graded(r)]):
            key = (r.signal or "", str(r.right).upper()[:1])
            groups[key] = groups.get(key, 0.0) + (r.pnl_dollars or 0.0)
        worst = min(groups, key=lambda k: groups[k]) if groups and min(groups.values()) < 0 else None
        out[strategy] = DaySample(strategy, n, wins, net, wn, ww, wnet, len(by_day),
                                  tuple(v for _, v in nets[-LOSING_STREAK_SESSIONS:]), excluded_rows,
                                  pending, worst)
    return out


def losing_sessions_in_a_row(recent: Sequence[float], sessions: int = LOSING_STREAK_SESSIONS) -> bool:
    """True when the last ``sessions`` traded sessions each lost (a net under zero)."""
    return len(recent) >= sessions and all(net < 0 for net in recent[-sessions:])


def _stage_facts(funnel: Funnel | None) -> str:
    if funnel is None or not funnel.stages:
        return "no cycle was recorded"
    top = sorted(funnel.stages.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return f"{funnel.cycles} cycles stopped at " + ", ".join(f"{k} {n}" for k, n in top)


@dataclass(frozen=True, slots=True)
class Choice:
    """What a strategy's step may move. ``key`` is the one shadow key whose step may change what stopped or lost
    the strategy, ``why`` says why that key and ``caveat`` what the step cannot fix. ``keep_reason`` is set when
    no setting can change it: the line is then a keep and says what does."""

    key: str | None
    why: str = ""
    caveat: str = ""
    keep_reason: str | None = None


_DESK_KEYS = {"macd_cross": "signal_desk_macd_cross_floor"}


def _act_bar_holds_every_view(settings: Mapping[str, Any]) -> str | None:
    """Why no step of a desk setting can lift a view over the act bar, or ``None`` when that is not shown.

    The desk's readings are chart-carried, and a chart-carried reading cannot exceed ``CHART_CAP_RATIO`` times the
    act bar under live money (``compute/conviction.py``: ``effective_chart_cap``). This review cannot read
    ``dry_run`` (a dry run has no cap), so the sentence says "under live money"."""
    from tbot.compute.conviction import CHART_CAP_RATIO

    bar = settings.get("learning_act_threshold")
    if not isinstance(bar, int | float) or isinstance(bar, bool) or bar <= 0:
        return None
    ceiling = CHART_CAP_RATIO * bar
    configured = settings.get("chart_cap")
    if isinstance(configured, int | float) and not isinstance(configured, bool) and configured > 0:
        ceiling = min(ceiling, float(configured))
    if ceiling >= bar:
        return None
    return (f"every view stayed under the act bar ({bar:g}) and, under live money, the chart cap holds a "
            f"chart-carried view to {ceiling:.3g} ({CHART_CAP_RATIO:g} x the bar), so no step of a desk setting can "
            f"lift one over it; {_desk_shadow_bar_state(settings)}")


def _desk_shadow_bar_state(settings: Mapping[str, Any]) -> str:
    """The desk's own shadow bar (DESK-SHADOW-BAR, 18 Nov 2026), said as the settings read. It is a setting and a
    record-only one: a view under the act bar that reaches it is written as a what-if row, never ordered. The
    sentence used to say a shadow-only threshold "needs a code change"; it was built. The key names come from
    ``tbot.learning.shadow`` (the guard ``tests/test_desk_shadow_bar_config.py`` lets those literals live only in the
    files it lists)."""
    from tbot.learning.shadow import DESK_SHADOW_BAR_KEY, DESK_SHADOW_ENABLED_KEY

    switch = settings.get(DESK_SHADOW_ENABLED_KEY)
    bar = settings.get(DESK_SHADOW_BAR_KEY)
    bar_text = f"{bar:g}" if isinstance(bar, int | float) and not isinstance(bar, bool) else "unread"
    if switch is True:
        return (f"the desk's shadow bar is ON ({DESK_SHADOW_BAR_KEY} {bar_text}): a view under the act "
                "bar that reaches it is already recorded as a what-if row, record only")
    if switch is False:
        return (f"the desk's shadow bar is OFF ({DESK_SHADOW_ENABLED_KEY} false); turning it on is a setting "
                f"that records those views as what-if rows from {DESK_SHADOW_BAR_KEY} {bar_text}, record only")
    return (f"the desk's shadow bar ({DESK_SHADOW_ENABLED_KEY} and {DESK_SHADOW_BAR_KEY}) is a "
            "setting that records such views as what-if rows; its value was not read")


def _choose(strategy: str, direction: str, sample: DaySample, funnel: Funnel | None,
            streams: Sequence[StreamStats], settings: Mapping[str, Any]) -> Choice:
    """The key a ``loosen`` or ``tighten`` step moves, from what stopped the strategy (loosen) or from the side
    that lost (tighten)."""
    stages = funnel.stages if funnel is not None else Counter()
    worst_signal, worst_side = sample.worst if sample.worst else (None, None)
    if strategy == "opening_drive":
        if direction == "tighten":
            return Choice("opening_drive_move_threshold", "its trades lost; a higher threshold fires on a bigger move")
        cap_key = "shadow_confidence_refusal_max_rows_per_day"
        drive = next((s for s in streams if s.label == CONFIDENCE_REFUSAL_SIGNAL), None)
        cap = settings.get(cap_key)
        if drive is not None and isinstance(cap, int | float) and drive.rows + drive.excluded_degraded >= cap:
            last = f"{drive.last_at.astimezone(ET):%H:%M} ET" if drive.last_at else "an unknown time"
            return Choice(cap_key, f"the what-if recorder reached its {cap:g}-row cap (last row {last}), so later "
                                   "fires left no row")
        refused = stages.get("refused_confidence", 0) + stages.get(UNKNOWN_CLIPPED, 0)
        if refused > stages.get("no_signal", 0):
            return Choice(None, keep_reason=(
                "most of its fires were stopped by the confidence gate, which is not tunable here, so a lower "
                "move threshold would fire more and still be stopped at that gate"))
        return Choice("opening_drive_move_threshold", "it placed no trade; a lower threshold fires on a smaller move")
    if strategy == "macd_rsi":
        if direction == "tighten":
            if worst_side == "P":
                return Choice("macd_rsi_rsi_high", "its losses were puts; a higher RSI line asks for a more extreme peak")
            if worst_side == "C":
                return Choice("macd_rsi_rsi_low", "its losses were calls; a lower RSI line asks for a deeper dip")
            return Choice(None, keep_reason="the side that lost could not be read, so no RSI line is named")
        bars = funnel.cycles if funnel is not None else 0
        quiet = stages.get("no-signal", 0)
        signals = sum(n for k, n in stages.items() if k not in _MACD_BAR_STATUSES)
        if bars and quiet >= 0.9 * bars and signals == 0:
            return Choice("macd_rsi_rsi_low", "it read no signal on nearly every bar (the call side is moved)")
        return Choice(None, keep_reason=("no tunable key stands in the way: it stopped downstream of its own rule, "
                                         "or the day has no bar to read"))
    if direction == "tighten":
        if worst_signal in _DESK_KEYS:
            return Choice(_DESK_KEYS[worst_signal], "its losses came from macd_cross; a lower floor weakens a cross")
        if worst_signal == "mean_reversion":
            if worst_side == "P":
                return Choice("signal_desk_mean_reversion_rsi_high",
                              "its losses came from mean_reversion puts; a higher RSI line reads fewer peaks")
            return Choice("signal_desk_mean_reversion_rsi_low",
                          "its losses came from mean_reversion calls; a lower RSI line reads fewer dips")
        return Choice(None, keep_reason=(f"its losses came from {worst_signal or 'a signal that could not be read'}, "
                                         "which has no tunable key here"))
    if stages.get("below_bar", 0) > 0 and stages.get("view_cleared_bar", 0) == 0:
        held = _act_bar_holds_every_view(settings)
        if held is not None:
            return Choice(None, keep_reason=held)
        return Choice("signal_desk_macd_cross_floor", "it had views but none reached the act bar; a higher floor "
                      "raises a cross's strength",
                      "the act bar and the chart cap are not tunable here and may still hold the views under it")
    return Choice("signal_desk_mean_reversion_rsi_low", "it had no view; a higher RSI line reads more dips")


def _line_for(strategy: str, sample: DaySample, funnel: Funnel | None, streams: Sequence[StreamStats],
              quality: DayQuality, settings: Mapping[str, Any]) -> Hypothesis:
    facts = _stage_facts(funnel)
    if sample.what_if_n:
        facts += "; would-be trades: " + sample_text(sample.what_if_n, sample.what_if_wins, sample.what_if_net, 1)
    excluded = f"{quality.excluded_text}, and {sample.excluded_rows} prediction row(s) of this strategy"
    common = dict(strategy=strategy, n=sample.n, wins=sample.wins, net=sample.net, excluded=excluded,
                  sessions=1,                      # the sample is that day's trades
                  pending=sample.pending, evidence=facts,
                  judge="tomorrow's own trades after the change, on the same grading")

    def keep(reason: str, action: str = "keep") -> Hypothesis:
        return Hypothesis(action=action, key=None, current=None, value=None, reason=reason,
                          retire_rule="none, nothing changed", **common)

    if settings.get(f"{strategy}_mode") == "act":
        return keep("it runs in act mode, so it is a paper strategy and its settings need the operator's word",
                    "paper")
    if settings.get(f"{strategy}_enabled") is False:
        return keep("its `<strategy>_enabled` row is false", "already_off")
    streak = losing_sessions_in_a_row(sample.recent)
    streak_text = f"it lost on each of its last {LOSING_STREAK_SESSIONS} traded sessions" if streak else ""
    if sample.n == 0 and sample.pending:
        return keep(f"{sample.pending} of its trades are still open or not yet graded, so today's result is not "
                    "known and a no-trade day cannot be read from it")
    # Three traded sessions in a row that each lost: a step aimed at the losses, never an off line (the operator, 21 Nov
    # 2026, 19:44:20 ET: "you have to update the parameters and rerun it again. Not stopping it.").
    direction = "tighten" if (sample.n and sample.net < 0) or streak else ("keep" if sample.n else "loosen")
    if direction == "keep":
        return keep("it traded today and did not lose")
    choice = _choose(strategy, direction, sample, funnel, streams, settings)
    if choice.key is None:
        return keep((streak_text + ": " if streak_text else "") + (choice.keep_reason or "no tunable key stands in the way"))
    current = settings.get(choice.key)
    if not isinstance(current, int | float) or isinstance(current, bool):
        return keep(f"the value `{choice.key}` runs on could not be read, so no step is named")
    note = grid_note(choice.key, current)
    value = next_value(choice.key, current, "looser" if direction == "loosen" else "tighter")
    if value is None:
        return keep(f"`{choice.key}` is already at the end of its grid" + (f" ({note})" if note else ""))
    lo, hi, _, _ = key_grid(choice.key)
    strict_end = lo if LOOSER_SIGN[choice.key] > 0 else hi
    at_strict = direction == "loosen" and current == strict_end
    return Hypothesis(
        action=direction, key=choice.key, current=current, value=value,
        reason=choice.why + (f"; {streak_text}" if streak_text else "")
        + ("; it runs at the strictest end of its grid" if at_strict else "")
        + (f"; {note}" if note else "") + (f"; {choice.caveat}" if choice.caveat else ""),
        retire_rule="revert the row if tomorrow's independent net is below zero", **common)


def hypothesis_lines(samples: Mapping[str, DaySample], funnels: Mapping[str, Funnel],
                     streams: Sequence[StreamStats], quality: DayQuality, *,
                     settings: Mapping[str, Any]) -> list[Hypothesis]:
    """One tuning line per shadow strategy, every day, from that day's trades whatever their number
    (the operator, 18 Nov 2026: "i have asked you to remove 30 trade limit ... it have to do it daily
    with what it got"). None on a day with under half of its session minutes usable
    (:data:`USABLE_MINUTES_FLOOR`); the degraded windows of every other day are left out of the sample and
    each line says how much (CLAUDE.md section 5: periods when the system was degraded are excluded).

    The action: ``paper`` when the strategy runs in act mode; ``already_off`` when its ``_enabled`` row is false (the
    operator's doing: this review never switches a strategy off); ``tighten`` as well when it lost on each of its last 3
    traded sessions (a step aimed at the losses); ``keep`` when it has trades still open or not yet
    graded and none graded, or traded and did not lose; ``tighten`` when it traded and lost (the key follows the
    side that lost); ``loosen`` when it placed no trade (the key follows what stopped it), unless no setting can
    change that, and then ``keep`` with the reason. A line carries its sample and a noise label; its value is the
    key's next step from the value the bot runs on. A line that cannot be built is a keep that says so: one
    strategy's failure never takes the review down."""
    if quality.degraded:
        return []
    out: list[Hypothesis] = []
    for strategy in SHADOW_STRATEGIES:
        sample = samples.get(strategy) or DaySample(strategy, 0, 0, 0.0, 0, 0, 0.0, 0, ())
        try:
            out.append(_line_for(strategy, sample, funnels.get(strategy), streams, quality, settings))
        except Exception as exc:                        # one line must not take the review down
            out.append(Hypothesis(
                strategy=strategy, action="keep", key=None, current=None, value=None, n=sample.n,
                wins=sample.wins, net=sample.net, sessions=1, evidence=_stage_facts(funnels.get(strategy)),
                reason=f"this line could not be built ({type(exc).__name__}: {exc})",
                judge="the next review", retire_rule="none, nothing changed", pending=sample.pending))
    return out


def paper_windows(paper_closed: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The paper lots whose hold windows are independent (RD20-1, 20 Nov 2026): a lot counts only when its hold
    window does not overlap the previous kept lot's, by ``tbot.learning.shadow.independent_rows``. A lot whose
    two stamps cannot be read is left out of the kept set (and is still a lot)."""
    def stamp(key: str):
        def read(row: Mapping[str, Any]) -> dt.datetime:
            value = _aware(row.get(key))
            if value is None:
                raise ValueError(key)                   # no usable stamp: not a window
            return value
        return read

    return independent_windows(paper_closed, opened=stamp("opened_at"), closed=stamp("closed_at"))


def _why_text(raw: object) -> str:
    """The reasons a post-mortem stored (a JSON list of sentences), exactly as stored."""
    if raw is None or raw == "":
        return "no reason stored"
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return str(raw)
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) or "no reason stored"
    return str(value)


def _gap_text(label: str, gap: object) -> str:
    if isinstance(gap, int | float) and not isinstance(gap, bool) and math.isfinite(gap):
        return f"{label} quote {gap:.0f} s before the fill"
    return f"{label} gap not recorded"


def postmortem_gap_lines(paper_closed: Sequence[Mapping[str, Any]], unreadable: bool = False) -> list[str]:
    """The paper lots whose cost breakdown is missing or partial, with the reason each post-mortem stored (RD20-2,
    20 Nov 2026: 3 of 15 same-day lots were ``unavailable`` because the nearest earlier quote was older than the
    post-mortem's ceiling, and the review counted them complete). The net of such a lot is still right: it comes
    from the fills. Only the move, decay and spread split is missing."""
    if unreadable:
        return ["Paper cost breakdowns: the post-mortems could not be read, so none is called complete."]
    if not paper_closed:
        return ["Paper cost breakdowns: no closed lot, so no post-mortem."]
    counts = Counter(str(r.get("status") or "unknown") for r in paper_closed)
    head = (f"Paper cost breakdowns (post-mortem): {len(paper_closed)} closed lot(s): {counts.get('complete', 0)} "
            f"complete, {counts.get('partial', 0)} partial, {counts.get('unavailable', 0)} unavailable")
    other = {k: n for k, n in counts.items() if k not in ("complete", "partial", "unavailable")}
    if other:
        head += ", " + ", ".join(f"{n} {k}" for k, n in sorted(other.items()))
    gaps = [r for r in paper_closed if r.get("status") != "complete"]
    if not gaps:
        return [head + "; no unavailable or partial post-mortem."]
    out = [head + "."]
    for r in gaps:
        net = r.get("net")
        net_text = f"net {_money(net)}" if isinstance(net, int | float) else "net not recorded"
        out.append(f"  - {r.get('occ_symbol')} ({r.get('status')}): {net_text}; {_gap_text('entry', r.get('entry_gap_s'))}, "
                   f"{_gap_text('exit', r.get('exit_gap_s'))}; {_why_text(r.get('why'))}.")
    out.append("  - The net of these lots is still right (it comes from the fills); only the move, decay and spread "
               "split is missing. The post-mortem's quote-gap ceiling is not widened by this report: that is the "
               "operator's decision.")
    return out


MOVE_BUCKETS = ((0.005, "under 0.5%"), (0.01, "0.5% to 1%"), (0.02, "1% to 2%"), (0.03, "2% to 3%"),
                (math.inf, "3% or more"))
"""Upper bound (exclusive) and label of each size-of-move bucket of the drive's what-if table (S-C4). A move exactly
on an edge goes to the larger bucket; the sign is the side and is ignored here."""


def move_bucket(move: object) -> str | None:
    """The bucket of a move from the open (a fraction, signed), or ``None`` when it is missing or not a finite number."""
    if isinstance(move, bool) or not isinstance(move, int | float) or not math.isfinite(move):
        return None
    size = abs(float(move))
    return next(label for bound, label in MOVE_BUCKETS if size < bound)


def load_move_features(conn: sqlite3.Connection) -> dict[tuple[dt.datetime, str, str], float]:
    """``(cycle_at, occ_symbol, signal) -> od_move`` for every opening-drive feature row with a move. The move is
    the fraction of the official open at the fire (``shadow_decision_features.od_move``). Raises ``sqlite3.Error``."""
    out: dict[tuple[dt.datetime, str, str], float] = {}
    for row in conn.execute("SELECT cycle_at, occ_symbol, signal, od_move FROM shadow_decision_features "
                            "WHERE od_move IS NOT NULL"):
        at = _aware(row["cycle_at"])
        if at is not None and isinstance(row["od_move"], int | float):
            out[(at, str(row["occ_symbol"]), str(row["signal"]))] = float(row["od_move"])
    return out


def _gradient_block(label: str, rows: Sequence[PredictionRow],
                    features: Mapping[tuple[dt.datetime, str, str], float]) -> list[str]:
    graded = [r for r in rows if is_graded(r)]
    if not graded:
        return [f"{label}: no graded drive what-if row."]
    cells: dict[str, list[PredictionRow]] = {}
    unknown = 0
    for r in graded:
        move = features.get((r.cycle_at.astimezone(dt.UTC), r.occ_symbol, r.signal))
        bucket = move_bucket(move)
        if bucket is None:
            unknown += 1
            continue
        cells.setdefault(bucket, []).append(r)

    def windows(group: Sequence[PredictionRow]) -> tuple[int, int, float]:
        kept = independent_rows_in_total_order(group)
        return len(kept), sum(1 for r in kept if (r.pnl_dollars or 0.0) > 0), round(
            sum(r.pnl_dollars or 0.0 for r in kept), 2)

    out = [f"{label}: {len(graded)} graded row(s)."]
    for _, name in MOVE_BUCKETS:
        group = cells.get(name)
        if not group:
            continue
        wins = sum(1 for r in group if (r.pnl_dollars or 0.0) > 0)
        n_win, k_win, net_win = windows(group)
        calls = [r for r in group if r.right == "C"]
        puts = [r for r in group if r.right == "P"]
        out.append(
            f"  - {name}: {len(group)} row{'' if len(group) == 1 else 's'} ({wins} W / {len(group) - wins} L), raw net "
            f"{_money(round(sum(r.pnl_dollars or 0.0 for r in group), 2))}, {n_win} independent "
            f"window{'' if n_win == 1 else 's'} ({k_win} win{'' if k_win == 1 else 's'}), independent net "
            f"{_money(net_win)} ({noise_label(n_win)}); calls {len(calls)} row{'' if len(calls) == 1 else 's'} "
            f"({windows(calls)[0]} window(s)), puts {len(puts)} row{'' if len(puts) == 1 else 's'} "
            f"({windows(puts)[0]} window(s)).")
    if unknown:
        out.append(f"  - {unknown} row(s) with no recorded move are not in any bucket.")
    return out


def what_if_gradient_lines(today: Sequence[PredictionRow], through: Sequence[PredictionRow],
                           features: Mapping[tuple[dt.datetime, str, str], float] | None,
                           day: dt.date) -> list[str]:
    """The drive's graded what-if rows by size of move at the fire and by side, for the day and through the day
    (S-C4, 20 Nov 2026). Raw rows overstate (overlapping holds), so each bucket also shows its independent windows,
    swept on the bucket's own rows. **Evidence for a record, never a tuning sample:** five buckets are a forking path
    that was looked at without correction, the days are one regime, and nothing in the review's tuning rule reads this."""
    head = ("What-if gradient: the drive's graded what-if rows by size of move from the open at the fire and by side "
            "(evidence, never a tuning sample; five buckets are a forking path; one regime; before fees)")
    if features is None:
        return [f"{head}: the decision features could not be read, so no row is placed in a bucket."]
    return [head + ".", *_gradient_block(f"Today, {day:%a %d %b}", today, features),
            *_gradient_block(f"Through {day:%a %d %b}, every graded drive what-if row", through, features)]


def load_fill_spreads(conn: sqlite3.Connection, day: dt.date) -> list[tuple[str, float | None, dt.date, str]]:
    """``(side, spread, Eastern date, order id)`` for every Webull fill through ``day``: ``buy`` for a positive quantity,
    ``sell`` for a negative one, and the spread at the fill in dollars a share, ``None`` when it was not recorded or
    was an estimate (a spread measured against a later quote, not the book the decision was priced from).
    Raises ``sqlite3.Error``."""
    out: list[tuple[str, float | None, dt.date, str]] = []
    for row in conn.execute("SELECT order_id, qty, spread_at_fill, spread_estimated, filled_at FROM fill "
                            "WHERE venue = 'webull'"):
        at = _aware(row["filled_at"])
        if at is None or at.astimezone(ET).date() > day or not row["qty"]:
            continue
        spread = row["spread_at_fill"]
        usable = (isinstance(spread, int | float) and math.isfinite(spread) and spread >= 0
                  and not row["spread_estimated"])
        out.append(("buy" if row["qty"] > 0 else "sell", float(spread) if usable else None, at.astimezone(ET).date(),
                    str(row["order_id"])))
    return out


def _spread_block(label: str, fills: Sequence[tuple[str, float | None, dt.date, str]]) -> str:
    entry = [f[1] for f in fills if f[0] == "buy" and f[1] is not None]
    exit_ = [f[1] for f in fills if f[0] == "sell" and f[1] is not None]
    left_out = sum(1 for f in fills if f[1] is None)
    if not entry and not exit_:
        return f"{label}: no Webull fill with a spread" + (f" ({left_out} estimated or missing spread(s) left out)" if left_out else "")
    mean_in = sum(entry) / len(entry) if entry else None
    mean_out = sum(exit_) / len(exit_) if exit_ else None
    text = (f"{label}: entry mean {'$' + format(mean_in, '.2f') if mean_in is not None else 'not read'} (n={len(entry)}), "
            f"exit mean {'$' + format(mean_out, '.2f') if mean_out is not None else 'not read'} (n={len(exit_)})")
    if mean_in and mean_out is not None:
        text += f", exit {mean_out / mean_in:.1f} times entry"
        text += f"; half of each side is about ${(mean_in + mean_out) / 2 * 100:.2f} a round trip a contract"
    else:
        text += "; no ratio (a side is missing or its mean is zero)"
    if left_out:
        text += f"; {left_out} estimated or missing spread(s) left out"
    return text + "."


def spread_lines(fills: Sequence[tuple[str, float | None, dt.date, str]] | None, day: dt.date,
                 order_ids: Collection[str] | None = None) -> list[str]:
    """Entry and exit spread at the fill, for the day and through it (GA-C17, 19 Nov 2026: the exit paid $0.386 a
    share against $0.214 at entry, 1.8 times, n=21 each; 1.35 times without the three open-gap exits the same-day rule
    removes). **Report only:** a passive order is the one way to pay less and is a dead family
    (``passive_limit_orders``); nothing here proposes a change. ``None`` says the fills could not be read.

    ``order_ids`` restricts the figures to the orders of the paper ``long_term`` lots (the audit's own definition,
    n=21 each on 19 Nov); without it every Webull fill counts, the cheap contracts of October among them."""
    which = ("the paper long_term lots' fills" if order_ids is not None else "every Webull paper fill")
    head = f"Fill spreads ({which}, spread at the fill in dollars a share, report only)"
    if fills is None:
        return [f"{head}: the fills could not be read, so no spread is shown."]
    chosen = [f for f in fills if order_ids is None or f[3] in order_ids]
    return [head + ":", f"  - {_spread_block('Today, ' + format(day, '%a %d %b'), [f for f in chosen if f[2] == day])}",
            f"  - {_spread_block('Through ' + format(day, '%a %d %b') + ', every one', chosen)}"]


def long_term_order_ids(trips: Sequence[Any] | None) -> set[str] | None:
    """The entry and exit order ids of the paper ``long_term`` lots closed on the Webull venue, or ``None`` when the
    round trips were not read (the spread line then counts every Webull fill and says so)."""
    if trips is None:
        return None
    ids: set[str] = set()
    for t in trips:
        if getattr(t, "venue", None) == "webull" and str((t.why_bought or {}).get("strategy") or "") == "long_term":
            ids.update(str(o) for o in (t.entry_order_id, t.exit_order_id) if o)
    return ids


def _is_overnight(trip: Any) -> bool:
    """A lot opened on an earlier Eastern day than the one it closed on."""
    return trip.opened_at.astimezone(ET).date() != trip.closed_at.astimezone(ET).date()


def _lot_stats(label: str, lots: Sequence[Any], days: int | None = None) -> str:
    """Wins, losses, average win and loss, the break-even win rate and the actual one for ``lots``, with the number
    of independent hold windows beside the lots (RD20-1) and the floor word judged on the windows."""
    if not lots:
        return f"{label}: no lot."
    wins = [t.net for t in lots if t.won]
    losses = [-t.net for t in lots if not t.won]
    windows = len(independent_windows(lots, opened=lambda t: t.opened_at, closed=lambda t: t.closed_at))
    span = f" on {days} day{'' if days == 1 else 's'}" if days is not None else ""
    text = (f"{label}: {len(lots)} lot{'' if len(lots) == 1 else 's'}{span}, {len(wins)} win{'' if len(wins) == 1 else 's'}, "
            f"{len(losses)} loss{'' if len(losses) == 1 else 'es'}")
    if wins and losses:
        avg_win, avg_loss = sum(wins) / len(wins), sum(losses) / len(losses)
        text += (f"; average win {_money(round(avg_win, 2))}, average loss {_money(round(avg_loss, 2))}; break-even "
                 f"win rate {avg_loss / (avg_win + avg_loss):.1%} (the win rate at which these two averages net zero; "
                 "not a forecast)")
    elif wins:
        text += f"; average win {_money(round(sum(wins) / len(wins), 2))}; no loser, so no break-even win rate"
    elif losses:
        text += f"; average loss {_money(round(sum(losses) / len(losses), 2))}; no winner, so no break-even win rate"
    text += (f"; actual win rate {len(wins) / len(lots):.0%}; {windows} independent window{'' if windows == 1 else 's'} "
             f"({floor_word(windows, 1)})")
    # MONEY-FIGURES (25 Nov 2026): the mean a lot with its SE and one-sided 95% t bound (by session when there are two), or why not.
    text += "; " + pnl.se_text(pnl.summarize([t.net for t in lots], session_keys=[t.closed_on for t in lots], unit="lot"))
    return text + "."


def break_even_lines(trips: Sequence[Any] | None, day: dt.date) -> list[str]:
    """Break-even win rate, actual win rate and the operator Sells' net for the paper ``long_term`` lots, for the day
    and leave-one-day-out (every other day) side by side (GA-C22, 19 Nov 2026). Overnight lots are a different
    strategy and are left out of every figure and counted once, apart. Lots are those closed on the Webull venue and
    tagged ``long_term``; the net is after fees. Evidence for a record: under 30 independent windows every figure is
    insufficient, and a day's break-even rests on its own few lots."""
    head = ("Break-even and operator Sells (paper long_term lots after fees; overnight lots are left out of every "
            "figure and counted last; leave-one-day-out = every other day)")
    if trips is None:
        return [f"{head}: not read (no round trips were given)."]
    mine = [t for t in trips if getattr(t, "venue", None) == "webull"
            and str((t.why_bought or {}).get("strategy") or "") == "long_term"]
    if not mine:
        return [f"{head}: no closed long_term lot."]
    same_day = [t for t in mine if not _is_overnight(t)]
    overnight = [t for t in mine if _is_overnight(t)]
    today = [t for t in same_day if t.closed_on == day]
    other = [t for t in same_day if t.closed_on != day]

    def operator(lots: Sequence[Any]) -> list[Any]:
        return [t for t in lots if str((t.why_sold or {}).get("reason") or "") == OPERATOR_SELL_REASON]

    def sells(lots: Sequence[Any]) -> str:
        chosen = operator(lots)
        return f"{len(chosen)} lot{'' if len(chosen) == 1 else 's'}, net {_money(round(sum(t.net for t in chosen), 2))}"

    out = [head + ":",
           f"  - {_lot_stats('Today, ' + format(day, '%a %d %b'), today)}",
           f"  - {_lot_stats('Every other day', other, len({t.closed_on for t in other}))}",
           f"  - Operator Sells (each lot sold at its own bid): today {sells(today)}; every other day {sells(other)}."]
    if overnight:
        out.append(f"  - Overnight lots, left out: {len(overnight)} lot{'' if len(overnight) == 1 else 's'}, net "
                   f"{_money(round(sum(t.net for t in overnight), 2))}.")
    return out


STOP_SALE_REASON = "long_term_stop"
"""The exit reason that is a stop (LONG-TERM-STOP-COUNT, 24 Nov 2026): exactly this, never a manual Sell, the same-day sale, the profit
floor, the target, the max hold or the event flatten. A copy of ``LongTermExitReason.STOP``'s value: the review imports no strategy module
(``tests/test_eod_review_cannot_reach_the_live_desk.py``); a test holds the two equal."""

STOP_HOLD_STEMS = {"halt": "long_term: halted for the day, ", "pause": "long_term: paused, a lot was stopped out "}
"""The two notes of the engine's stop gate, as the ``rejection`` table holds them (a copy of the engine's stems, held equal by a test)."""


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def stop_hold_lines(trips: Sequence[Any] | None, rejections: Sequence[Rejection] | None, day: dt.date) -> list[str]:
    """The day's stops with their times, and whether the stop gate cut the day short (LONG-TERM-STOP-COUNT, 24 Nov 2026).

    A stop is a paper ``long_term`` lot whose sale reason is exactly ``long_term_stop``, closed on ``day``. From the ``rejection`` rows,
    when the engine's gate refused entries ("halted for the day" after N stops, or "paused" after a stop), the line says after which
    stop the halt began and how many cycles were refused: **a day cut short is not the strategy's own record**, and a reader of the day
    must not count what it did afterwards as a full day. A refusal table that could not be read is said, never read as "no halt"
    (unknown is not zero). Record only; the gate is off as shipped, so on most days the line says there was no halt."""
    head = ("Stops of the day (paper long_term lots sold by the stop rule; a manual Sell, the same-day sale and the profit floor are "
            "not stops)")
    if trips is None:
        return [f"{head}: not read (no round trips were given)."]
    stops = sorted((t for t in trips if str((t.why_bought or {}).get("strategy") or "") == "long_term"
                    and str((t.why_sold or {}).get("reason") or "") == STOP_SALE_REASON and t.closed_on == day),
                   key=lambda t: t.closed_at)
    if stops:
        times = ", ".join(f"{t.closed_at.astimezone(ET):%H:%M}" for t in stops)
        out = [f"{head}: {len(stops)} stop{'' if len(stops) == 1 else 's'} ({times} ET)."]
    else:
        out = [f"{head}: no stop."]
    if rejections is None:
        out.append("  - Stop gate: the refusal table was not read, so whether it refused any entry is unknown.")
        return out
    for kind in ("halt", "pause"):
        hits = sorted((r for r in rejections if r.detail.startswith(STOP_HOLD_STEMS[kind])), key=lambda r: r.as_of)
        if not hits:
            continue
        cycles = len({r.as_of for r in hits})
        first, last = hits[0].as_of, hits[-1].as_of
        word = f"{cycles} cycle{'' if cycles == 1 else 's'} refused"
        if kind == "halt":
            before = [t for t in stops if t.closed_at <= first]
            after = (f"halted after the {_ordinal(len(before))} stop at {before[-1].closed_at.astimezone(ET):%H:%M} ET"
                     if before else f"halted from {first.astimezone(ET):%H:%M} ET (the stop that began it is not among today's round trips)")
            out.append(f"  - Stop gate: {after}; {word}, the last at {last.astimezone(ET):%H:%M} ET. The day after that is not the "
                       f"strategy's own record: it was not allowed to enter, so read what it did before the halt as the day's trades.")
        else:
            out.append(f"  - Stop pause: {word} between {first.astimezone(ET):%H:%M} and {last.astimezone(ET):%H:%M} ET; an entry "
                       f"in that window was delayed or removed, so the day is not the strategy's own record there.")
    if len(out) == 1 and stops:
        out.append("  - Stop gate: no entry was refused by it.")
    return out


KILL3_MIN_LOTS = 60
"""The operator's Kill 3 (``docs/research/fixes-to-be-done-2026-11-24.md`` #150): any live strategy whose after-cost P&L lower bound is
under zero at n = 60 moves to shadow. His text names no unit: n is LOTS here, because the lots reach 60 first (the independent
windows, which the evidence word is judged on, would take months). The line is a REPORT (MONEY-FIGURES, 25 Nov 2026): nothing reads
it to stop, size, exit or switch anything."""


def read_kill3_version(conn: sqlite3.Connection) -> tuple[int, dt.datetime | None] | None:
    """``long_term``'s current ``(version, started_at)`` from ``strategy_parameter_version``, or ``None`` when the table cannot be
    read. A failed read here never degrades the day: the Kill-3 line says the version could not be read."""
    from tbot.learning.tier_promotion import current_parameter_version

    try:
        return current_parameter_version(conn, "long_term")
    except sqlite3.Error:
        return None


def _kill3_bound(summary: pnl.PnlSummary) -> float | None:
    """The bound Kill 3 reads: the LOWER of the per-lot bound and the session-clustered bound when both exist (the careful reading;
    the line prints both). ``None`` when neither can be computed."""
    bounds = [b for b in (summary.lower, summary.lower_sessions) if b is not None]
    return min(bounds) if bounds else None


def _kill3_row(label: str, lots: Sequence[Any], *, note: str = "") -> tuple[str, pnl.PnlSummary | None, int]:
    """One sample's line: lots, sessions, the SE and bound (the leaf's one sentence), and the independent windows the evidence word
    is judged on (the lots overlap, RD20-1)."""
    if not lots:
        return f"  - {label}: no lot yet.", None, 0
    summary = pnl.summarize([t.net for t in lots], session_keys=[t.closed_on for t in lots], unit="lot")
    windows = len(independent_windows(lots, opened=lambda t: t.opened_at, closed=lambda t: t.closed_at))
    word = floor_word(windows, summary.sessions or 0)
    text = pnl.summary_text(summary, fees="after fees", with_label=False)
    sessions = summary.sessions or 0
    return (f"  - {label}: {text}; {windows} independent window{'' if windows == 1 else 's'}: {windows} of {pnl.FLOOR} windows and "
            f"{sessions} of {FLOOR_SESSIONS} sessions: {word}{note}."), summary, windows


def kill3_lines(trips: Sequence[Any] | None, day: dt.date, *, version: tuple[int, dt.datetime | None] | None = None,
                era_start: dt.date | None = None) -> list[str]:
    """The Kill-3 line (MONEY-FIGURES, 25 Nov 2026): the after-fee lower bound of the paper ``long_term`` lots, for the same-day era
    (lots opened from ``era_start``, 19 Nov 2026), for every lot, for the current parameter version and for the era without the
    operator's Sells. Lots are those closed on the Webull venue, tagged ``long_term`` and closed on or before ``day``. Each sample
    prints its lots, sessions, independent windows, net, mean, SE and one-sided 95% t bound (:mod:`tbot.research.pnl_summary`).

    **A report.** It stops nothing, sets nothing, and neither the profit lock nor the money verdict reads it. Kill 3 "fires" on the
    same-day era when it holds :data:`KILL3_MIN_LOTS` lots and the bound (the lower of the per-lot and the by-session bound) is under
    zero; the line then says it needs his word. It names no setting for a paper strategy (``paper_lines`` says this review names none).
    ``version`` is ``(number, started_at)`` of the current parameter version, or ``None`` when it could not be read."""
    head = ("Kill 3 (the operator's rule, #150: a live strategy moves to shadow when its after-cost lower bound is under zero at "
            f"n = {KILL3_MIN_LOTS}). A report: it stops nothing, sets nothing, and no rule of the review reads it")
    if trips is None:
        return [f"{head}: not read (no round trips were given)."]
    if era_start is None:
        # imported here: practice_splits imports this module
        from tbot.research.practice_splits import LONG_TERM_BREAK as era_start
    mine = sorted((t for t in trips if getattr(t, "venue", None) == "webull"
                   and str((t.why_bought or {}).get("strategy") or "") == "long_term" and t.closed_on <= day),
                  key=lambda t: t.closed_at)
    if not mine:
        return [f"{head}: no closed long_term lot."]
    era = [t for t in mine if t.opened_at.astimezone(ET).date() >= era_start]
    sells = [t for t in era if str((t.why_sold or {}).get("reason") or "") == OPERATOR_SELL_REASON]
    sold_ids = {id(t) for t in sells}
    out = [head + ":"]
    era_row, era_summary, era_windows = _kill3_row(
        f"Same-day era (lots opened from {era_start:%d %b %Y}: sold the day they are bought; a lot opened earlier was held overnight, "
        "a different strategy)", era)
    out.append(era_row)
    first = min(t.opened_at.astimezone(ET).date() for t in mine)
    out.append(_kill3_row(f"Every lot since {first:%d %b} (a different strategy before {era_start:%d %b})", mine)[0])
    if version is None:
        out.append("  - Parameter version (could not be read): no sample for it; the version row is left out, not guessed.")
    elif version[1] is None:
        out.append(_kill3_row(f"Parameter version {version[0]} (never bumped: every lot counts)", mine)[0])
    else:
        started = version[1].astimezone(ET)
        out.append(_kill3_row(f"Parameter version {version[0]} (since {started:%d %b %H:%M} ET)",
                              [t for t in mine if t.opened_at >= version[1]])[0])
    out.append(_kill3_row("Same-day era without the operator's Sells", [t for t in era if id(t) not in sold_ids],
                          note=f" ({len(sells)} operator Sell(s) left out)")[0])
    if era_summary is None:
        out.append("  - Kill 3 on the same-day era: no lot yet, so no bound.")
    else:
        bound = _kill3_bound(era_summary)
        lots = era_summary.n
        base = (f"  - Kill 3 on the same-day era (the sample the rule is read on; the bound is the lower of the per-lot bound and "
                f"the by-session bound): n = {lots} of {KILL3_MIN_LOTS} lots: ")
        if bound is None:
            out.append(base + "no bound can be computed (fewer than 2 lots or sessions), so Kill 3 cannot be judged.")
        elif lots < KILL3_MIN_LOTS:
            out.append(base + f"Kill 3 has NOT fired (it needs {KILL3_MIN_LOTS} lots). The bound is "
                       f"{'under' if bound < 0 else 'at or above'} zero.")
        elif bound < 0:
            out.append(base + "Kill 3 HAS FIRED (the bound is under zero at n >= "
                       f"{KILL3_MIN_LOTS}). Moving long_term to shadow is a paper change: it needs your word.")
        else:
            out.append(base + "Kill 3 has NOT fired (the bound is at or above zero).")
        works = bound is not None and bound > 0 and era_windows >= pnl.FLOOR
        where = "unknown" if bound is None else ("above zero" if bound > 0 else "under zero" if bound < 0 else "at zero")
        out.append(f"  - H4's \"working\" test (#105: {pnl.FLOOR} independent windows and a lower bound above zero; not adopted, his "
                   f"word): same-day era, {era_windows} of {pnl.FLOOR} windows, bound {where}: "
                   f"{'working' if works else 'not working'} by that test. A reading, not a finding.")
    out.append("  - Moving long_term off paper trading is a paper change and needs your word. Not claimed: that a bound under zero "
               "means a loss (it says the data cannot exclude a mean under zero); that 60 lots is the right n; any edge.")
    return out


ENTRY_QUOTE_KEYS = ("quote_age_s", "quote_stamp", "carried", "book_tier")
"""The keys G2's writer adds to ``meta.long_term`` of an entry order (RD20-4, 20 Nov 2026): how old the chain row's
quote was at the pick, its stamp, whether the row was a carried warm-cache copy, and the band it came from (``hot``
or ``warm``). An order written before that build has none of them and reads "unknown"."""

QUOTE_AGE_BUCKETS = ((30.0, "30 s or less"), (120.0, "31 to 120 s"), (300.0, "121 to 300 s"),
                     (math.inf, "over 300 s"))
"""Upper bound (inclusive) and label of each quote-age bucket: the exits' 30 s bound, the post-mortem's two-cycle
120 s, R9's 300 s."""

_ENTRY_FILLED = frozenset({"filled", "partially_filled"})
_ENTRY_CANCELLED = frozenset({"cancelled", "expired"})


def load_entry_orders(conn: sqlite3.Connection, day: dt.date) -> list[dict[str, Any]]:
    """The ``long_term`` ENTRY orders of the Eastern ``day`` on the Webull paper venue, from ``order_events``: the
    ledger's word for the order's end (``filled``, ``cancelled`` ...) and the ``meta.long_term`` keys of
    :data:`ENTRY_QUOTE_KEYS`, ``None`` where an older order never wrote them. An exit order, another strategy's order,
    a simulator order and another day's order are left out. Raises ``sqlite3.Error`` when the table cannot be read.

    **One entry per ORDER, not per event** (review finding V10). An order written more than once (a partial fill, then
    the fill; an acceptance, then the fill) is one order: its end is the LAST event it has, and its keys come from the
    latest event that carried ``meta.long_term`` (the later event may carry no meta at all). Today every order has one
    event, so the count was right by accident."""
    lo = (dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET) - dt.timedelta(days=1)).astimezone(dt.UTC).isoformat()
    hi = (dt.datetime.combine(day + dt.timedelta(days=2), dt.time(0, 0), tzinfo=ET)).astimezone(dt.UTC).isoformat()
    rows = conn.execute(
        "SELECT order_id, event_type, payload_json, occurred_at, venue FROM order_events "
        "WHERE recorded_at >= ? AND recorded_at < ? ORDER BY event_id", (lo, hi)).fetchall()
    last_event: dict[str, str] = {}
    entries: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["venue"] != "webull":
            continue
        order_id = str(row["order_id"])
        last_event[order_id] = str(row["event_type"])
        at = _aware(row["occurred_at"])
        try:
            meta = (json.loads(row["payload_json"]) or {}).get("meta") or {}
        except (TypeError, ValueError, AttributeError):
            continue
        if at is None or not isinstance(meta, dict) or meta.get("exit") or meta.get("strategy") != "long_term":
            continue
        detail = meta.get("long_term")
        detail = detail if isinstance(detail, dict) else {}
        first = entries.get(order_id, {}).get("at", at)
        entries[order_id] = {"order_id": order_id, "at": first, **{key: detail.get(key) for key in ENTRY_QUOTE_KEYS},
                             # LONG-TERM-ENTRY-RECORD (24 Nov 2026): the record of the buy, as written (``None`` on an
                             # order from before it existed or with the switch off), and the side the order bought.
                             "entry_record": detail.get("entry_record"), "direction": detail.get("direction")}
    return [{**entry, "event": last_event[order_id]} for order_id, entry in entries.items()
            if entry["at"].astimezone(ET).date() == day]


def _orders(n: int) -> str:
    return f"{n} order" + ("" if n == 1 else "s")


def _age_bucket(value: object) -> str:
    """The quote-age bucket label, or ``unknown`` for a missing, non-numeric, negative or non-finite age."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value < 0:
        return "unknown"
    return next(label for bound, label in QUOTE_AGE_BUCKETS if value <= bound)


def cancel_lines(orders: Sequence[Mapping[str, Any]] | None) -> list[str]:
    """Entry orders, fills and cancels by quote age and by band (RD20-4's reader). ``None`` says the table could
    not be read. An order with no age or band key counts under "unknown", never as fresh and never as zero."""
    head = "Entry orders (long_term)"
    if orders is None:
        return [f"{head}: the order events could not be read, so no cancel figure is shown."]
    if not orders:
        return [f"{head}: no long_term entry order on this day."]

    def tally(group: Sequence[Mapping[str, Any]]) -> str:
        filled = sum(1 for o in group if o["event"] in _ENTRY_FILLED)
        cancelled = sum(1 for o in group if o["event"] in _ENTRY_CANCELLED)
        return f"{_orders(len(group))}, {filled} filled, {cancelled} cancelled"

    filled = sum(1 for o in orders if o["event"] in _ENTRY_FILLED)
    cancelled = sum(1 for o in orders if o["event"] in _ENTRY_CANCELLED)
    rejected = sum(1 for o in orders if o["event"] == "rejected")
    ratio = (f"{cancelled / filled:.1f} cancels a fill" if filled else
             ("no fill" if cancelled else "no cancel"))
    out = [f"{head}: {len(orders)} entry order{'' if len(orders) == 1 else 's'}, {filled} filled, {cancelled} "
           f"cancelled, {rejected} rejected ({ratio})."]
    if not any(o.get("quote_age_s") is not None or o.get("book_tier") is not None for o in orders):
        out.append(f"  - none of the {len(orders)} entry orders carries quote_age_s or book_tier (written only by a "
                   "build that carries RD20-4), so cancels by quote age and by band are unknown, not zero.")
        return out
    by_age: dict[str, list[Mapping[str, Any]]] = {}
    for o in orders:
        by_age.setdefault(_age_bucket(o.get("quote_age_s")), []).append(o)
    parts = [f"{label}: {tally(by_age.get(label, []))}" for _, label in QUOTE_AGE_BUCKETS]
    parts.append(f"unknown: {tally(by_age.get('unknown', []))}")
    out.append("  - By the age of the quote at the pick: " + "; ".join(parts) + ".")
    by_band: dict[str, list[Mapping[str, Any]]] = {}
    for o in orders:
        tier = o.get("book_tier")
        by_band.setdefault(tier if tier in ("hot", "warm") else "unknown", []).append(o)
    band = [f"{name if name != 'unknown' else 'band unknown'}: {tally(by_band[name])}"
            for name in ("hot", "warm", "unknown") if name in by_band]
    out.append("  - By band: " + "; ".join(band) + ".")
    carried = Counter("yes" if o.get("carried") is True else "no" if o.get("carried") is False else "not stated"
                      for o in orders)
    out.append(f"  - Priced off a carried (cached) warm copy: {carried.get('yes', 0)} yes, {carried.get('no', 0)} no, "
               f"{carried.get('not stated', 0)} not stated.")
    return out


ENTRY_RECORD_RANK_FLOOR = 30
"""Under this many earlier sessions the IV rank of the entry record is a description, not a finding (CLAUDE.md section 5).
Typed here (the review does not import the bot's storage code); ``tests/test_the_review_printed_a_rank_of_26_sessions_as_a_finding.py``
compares it with ``tbot.storage.chain_iv_history.RANK_FLOOR_SESSIONS``."""


def _entry_num(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) else None


def _entry_clause(label: str, value: object, fmt: str) -> str | None:
    number = _entry_num(value)
    return None if number is None else f"{label} {format(number, fmt)}"


def entry_record_text(record: object, *, hindsight: str | None = None) -> str:
    """One sentence from the entry record of a ``long_term`` buy (LONG-TERM-ENTRY-RECORD, 24 Nov 2026): the gap and the
    climb, the move the target and the stop need, the IV context and the three other readings, each only where it was
    recorded. ``None``, a record that is not a table and an old order say "unknown", never zero. A group that faulted says
    so; a field that is not a number is left out. The IV rank is printed WITH its session count and, under
    :data:`ENTRY_RECORD_RANK_FLOOR` sessions, as insufficient: it is a rank of an INDEX (the recorder's ATM IV), never of the
    contract. ``hindsight`` (the share of the open-to-high climb, which needs the day's final high) is added by the caller and
    labelled."""
    if not isinstance(record, Mapping):
        return "unknown (the order carries no entry record: it was placed before the record existed, or the record was off)"
    if record.get("fault"):
        return f"the entry record faulted ({str(record['fault'])[:120]}), so nothing is known of the day at the buy"
    parts: list[str] = []
    tape = record.get("tape")
    if isinstance(tape, Mapping) and "fault" in tape:
        parts.append(f"tape: the record faulted ({str(tape['fault'])[:80]})")
    elif isinstance(tape, Mapping):
        gap = _entry_num(tape.get("gap"))
        if gap is not None:
            opened, closed = _entry_num(tape.get("open_px")), _entry_num(tape.get("prev_close"))
            detail = ("" if opened is None or closed is None else
                      f" (open {opened:.2f} against a close of {closed:.2f} on {tape.get('prev_close_date')})")
            parts.append(f"gap {gap:+.2%}{detail}")
        for label, key in (("from the open", "from_open"), ("off the day's high so far", "off_high"),
                           ("off the day's low so far", "off_low")):
            number = _entry_num(tape.get(key))
            if number is not None:
                parts.append(f"{number:+.2%} {label}")
        for clause in (_entry_clause("range position", tape.get("range_pos"), ".2f"),
                       _entry_clause("minutes after the open:", tape.get("minutes_since_open"), ".0f")):
            if clause:
                parts.append(clause)
        if tape.get("why") and gap is None and _entry_num(tape.get("from_open")) is None:
            parts.append(f"tape: {tape['why']}")
    if hindsight:
        parts.append(hindsight)
    needed = record.get("needed")
    if isinstance(needed, Mapping) and "fault" in needed:
        parts.append(f"needed move: the record faulted ({str(needed['fault'])[:80]})")
    elif isinstance(needed, Mapping):
        target, stop = _entry_num(needed.get("needed_target_usd")), _entry_num(needed.get("needed_stop_usd"))
        if target is not None or stop is not None:
            def one(usd: float | None, pct: object, name: str) -> str:
                if usd is None:
                    return f"the {name} unknown"
                share = _entry_num(pct)
                return f"the {name} needs {usd:+.2f} dollars" + ("" if share is None else f" ({share:+.2%})")

            method, stop_method = needed.get("method"), needed.get("stop_method")
            # a stop price at or above the bid is a KNOWN zero ("already past"), and must not read as a measured move
            stop_text = ("the stop is already past at the bid" if stop_method == "already_past" and stop == 0.0
                         else one(stop, needed.get("needed_stop_pct"), "stop"))
            notes = [f"{name} by {'delta alone' if used == 'delta_only' else used}"
                     for name, used in (("target", method), ("stop", stop_method))
                     if used not in (None, "delta_gamma", "already_past")]
            parts.append(f"{one(target, needed.get('needed_target_pct'), 'target')}, {stop_text} (IV flat"
                         + "".join(f", {n}" for n in notes) + ")")
    iv = record.get("iv")
    if isinstance(iv, Mapping) and "fault" in iv:
        parts.append(f"IV: the record faulted ({str(iv['fault'])[:80]})")
    elif isinstance(iv, Mapping):
        atm, rank, n = _entry_num(iv.get("atm_iv")), _entry_num(iv.get("atm_iv_rank")), iv.get("atm_iv_prior_n")
        if rank is not None and isinstance(n, int) and not isinstance(n, bool):
            note = (f"insufficient ({n} of {ENTRY_RECORD_RANK_FLOOR}): a description, not a finding"
                    if n < ENTRY_RECORD_RANK_FLOOR else "an index rank, not the contract's")
            parts.append((f"ATM IV {atm:.3f}" if atm is not None else "ATM IV unknown")
                         + f" ranks {rank:.2f} among {n} earlier sessions at this clock, {note}")
        elif atm is not None:
            parts.append(f"ATM IV {atm:.3f}, rank unknown" + (f" ({iv['why']})" if iv.get("why") else ""))
        spread = _entry_num(iv.get("put_minus_call_pts"))
        if spread is not None:
            parts.append(f"put minus call {spread:+.1f} vol points")
    readings = record.get("readings")
    if isinstance(readings, Mapping):
        drive, macd, regime = readings.get("drive"), readings.get("macd_rsi"), readings.get("regime")
        if isinstance(drive, Mapping) and drive.get("state"):
            failed = drive.get("failed") or []
            parts.append(f"drive chart: {drive['state']}"
                         + (f" ({', '.join(str(f) for f in failed)})" if failed else "")
                         + (f", {drive['mode']} mode" if drive.get("mode") else ""))
        if isinstance(macd, Mapping) and (macd.get("side") or macd.get("state")):
            parts.append(f"MACD/RSI: {macd.get('state')}" + (f" {macd['side']}" if macd.get("side") else "")
                         + (f", {macd['outcome']}" if macd.get("outcome") else ""))
        if isinstance(regime, Mapping) and regime.get("momentum"):
            parts.append(f"regime: momentum {regime['momentum']}")
    return "; ".join(parts) if parts else "the entry record holds nothing readable"


def _hindsight_climb(record: object, direction: object, bars: Sequence[Any] | None) -> str | None:
    """The share of the open-to-extreme climb already made at the buy, from the day's FINAL bars: HINDSIGHT (the day's final high
    or low is not known at the buy), labelled so. ``None`` when the bars or the record's numbers are not there."""
    if not bars or not isinstance(record, Mapping) or not isinstance(record.get("tape"), Mapping):
        return None
    tape = record["tape"]
    last, open_px = _entry_num(tape.get("last_close")), _entry_num(tape.get("open_px"))
    if last is None or open_px is None:
        return None
    if direction == "up":
        extreme = max((_entry_num(getattr(b, "hi", None)) or -math.inf) for b in bars)
        span, done = extreme - open_px, last - open_px
    elif direction == "down":
        extreme = min((_entry_num(getattr(b, "lo", None)) or math.inf) for b in bars)
        span, done = open_px - extreme, open_px - last
    else:
        return None
    if not math.isfinite(extreme) or span <= 0.0:
        return None
    return f"HINDSIGHT: {done / span:.0%} of the open-to-{'high' if direction == 'up' else 'low'} climb was done (the day's final {extreme:.2f})"


def entry_context_lines(orders: Sequence[Mapping[str, Any]] | None, *, bars: Sequence[Any] | None = None) -> list[str]:
    """The section "Entry context of the day's long_term buys" (LONG-TERM-ENTRY-RECORD): one line for each entry order of the
    day, from the record on its payload. ``None`` says the order events could not be read. An order with no record reads
    "unknown". Reports; never judges; changes nothing. The share of the climb already made is added from the day's final bars
    and labelled hindsight."""
    head = "Entry context of the day's long_term buys"
    if orders is None:
        return [f"{head}: the order events could not be read, so no entry context is shown."]
    if not orders:
        return [f"{head}: no long_term entry order on this day."]
    out = [f"{head} (from the entry record on each order; a rank is of an index, never of the contract):"]
    for order in sorted(orders, key=lambda o: o["at"]):
        record = order.get("entry_record")
        hindsight = _hindsight_climb(record, order.get("direction"), bars)
        out.append(f"  - {order['at'].astimezone(ET):%H:%M:%S} ET ({order.get('event')}): "
                   f"{entry_record_text(record, hindsight=hindsight)}.")
    return out


OPERATOR_SELL_REASON = "operator_manual"
"""``ExitReason.OPERATOR_MANUAL.value``: the reason an order carries when the operator's Sell closed the lot. Typed
here because the review does not import the exit code; ``tests/test_eod_review_excursions.py`` compares the two."""

FRESH_QUOTE_AGE_S = 30.0
"""The exits' own bound on a bid they sell off (``ExitRules.trail_max_quote_age_s``): a bid with no age, a negative
age or an age over this is not a bid a rule may act on. Typed here (the review does not import the exit code);
``tests/test_eod_review_excursions.py`` compares it with the rule's value."""


def _fraction(settings: Mapping[str, Any], key: str, *, upper: float | None = None) -> float | None:
    """A finite fraction from the effective settings, or ``None``: an unreadable value is never guessed."""
    value = settings.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value <= 0:
        return None
    if upper is not None and value >= upper:
        return None
    return float(value)


def _pct(value: float) -> str:
    return f"{value:+.1%}"


def _clock_et(at: dt.datetime) -> str:
    return f"{at.astimezone(ET):%H:%M:%S} ET"


def _lot_line(trip: Any, samples: Sequence[tuple[dt.datetime, float | None, float | None]],
              after: Sequence[tuple[float, float | None]], stop: float | None, target: float | None) -> tuple[str, float | None]:
    """One lot's line, and its distance to the stop line in fractions of the price paid (``None`` when unknown)."""
    entry = float(trip.entry_price)
    strategy = str((trip.why_bought or {}).get("strategy") or "unattributed")
    reason = str((trip.why_sold or {}).get("reason") or "unknown")
    operator = reason == OPERATOR_SELL_REASON
    sold = (f"{'sold by the operator Sell' if operator else 'sold'} at ${trip.exit_price:.2f} "
            f"({_pct((trip.exit_price - entry) / entry)}) at {_clock_et(trip.closed_at)}"
            f"{'' if operator else f' ({reason})'}")
    head = f"  - {trip.occ_symbol} ({strategy}), paid ${entry:.2f}, held {trip.held_minutes:.0f} min, {sold}"
    if not samples:
        return head + "; no position snapshot was recorded for this lot, so its path is unknown.", None
    bids = [(at, bid, age) for at, bid, age in samples if bid is not None]
    parts = [f"{len(samples)} sample(s), {len(bids)} with a bid"]
    gap: float | None = None
    if bids:
        low = min(bids, key=lambda b: b[1])
        high = max(bids, key=lambda b: b[1])
        low_text = f"low ${low[1]:.2f} ({_pct((low[1] - entry) / entry)}) at {_clock_et(low[0])}"
        if stop is not None:
            line = entry * (1.0 - stop)
            gap = (low[1] - line) / entry
            where = (f"${low[1] - line:.2f} above it" if low[1] > line else f"${line - low[1]:.2f} through it")
            low_text += f", stop line ${line:.2f} (-{stop:.0%}): the low sat {where}"
        parts.append(low_text)
        parts.append(f"high ${high[1]:.2f} ({_pct((high[1] - entry) / entry)})")
    if target is not None:
        fresh = [(at, bid) for at, bid, age in bids
                 if age is not None and 0.0 <= age <= FRESH_QUOTE_AGE_S and (bid - entry) / entry >= target]
        if fresh:
            at, bid = min(fresh, key=lambda f: f[0])
            parts.append(f"first fresh printed bid at the target ${bid:.2f} ({_pct((bid - entry) / entry)}) at "
                         f"{_clock_et(at)}, sold {max((trip.closed_at - at).total_seconds(), 0.0):.0f} s later")
        else:
            parts.append("no fresh printed bid reached the target before the sale")
        if operator:
            level = entry * (1.0 + target)
            reached = [(minutes, bid) for minutes, bid in after if bid is not None and (bid - entry) / entry >= target]
            if reached:
                minutes, bid = min(reached, key=lambda r: r[0])
                parts.append(f"after the sale the bid first reached the target level ${level:.2f} at ${bid:.2f}, "
                             f"{minutes:.0f} min later (hindsight, not a fill)")
            elif after:
                parts.append(f"after the sale the bid did not reach the target level ${level:.2f} in {len(after)} "
                             "sample(s) (hindsight, not a fill)")
            else:
                parts.append("no post-exit sample was recorded, so the rule path after the sale is unknown")
    elif strategy != "long_term":
        parts.append(f"the stop and target rules of {strategy} are not read here")
    return head + "; " + "; ".join(parts) + ".", gap


def excursion_lines(conn: sqlite3.Connection, day: dt.date, trips: Sequence[Any] | None,
                    settings: Mapping[str, Any]) -> list[str]:
    """Per paper lot closed on ``day``: how near it came to its stop, how high it went, when a fresh printed bid
    first stood at the target and how long the sale took, and for an operator Sell where the bid went after it
    (RD20-3, 20 Nov 2026). Read from ``position_price_snapshot`` (the lot's own bids while held) and
    ``post_exit_price_trace``. The lines are hindsight about a path, never a fill and never a rule: the stop and
    target levels are the ``long_term`` exit rules' own (``long_term_stop_fraction``,
    ``long_term_take_profit_fraction``), read from the effective settings and never guessed."""
    head = "Per-lot excursions (bids while held; after-sale bids are hindsight, not a fill)"
    if trips is None:
        return [f"{head}: not read (no round trips were given)."]
    lots = sorted((t for t in trips if getattr(t, "venue", None) == "webull" and t.closed_on == day),
                  key=lambda t: t.closed_at)
    if not lots:
        return [f"{head}: no closed lot."]
    stop = _fraction(settings, "long_term_stop_fraction", upper=1.0)
    target = _fraction(settings, "long_term_take_profit_fraction")
    try:
        lo = min(t.opened_at for t in lots).astimezone(dt.UTC).isoformat()
        hi = (max(t.closed_at for t in lots) + dt.timedelta(minutes=1)).astimezone(dt.UTC).isoformat()
        occs = sorted({t.occ_symbol for t in lots})
        marks = ",".join("?" for _ in occs)
        snap_rows = conn.execute(
            f"SELECT occ_symbol, cycle_at, bid, quote_age_s FROM position_price_snapshot "
            f"WHERE occ_symbol IN ({marks}) AND cycle_at >= ? AND cycle_at <= ? ORDER BY cycle_at",
            (*occs, lo, hi)).fetchall()
        post_rows = conn.execute(
            f"SELECT occ_symbol, closed_at, minutes_since_exit, bid FROM post_exit_price_trace "
            f"WHERE occ_symbol IN ({marks}) AND closed_at >= ? AND closed_at <= ? ORDER BY minutes_since_exit",
            (*occs, lo, hi)).fetchall()
    except sqlite3.Error as exc:
        return [f"{head}: could not be read ({type(exc).__name__}: {exc}); nothing is shown as zero."]
    snaps: dict[str, list[tuple[dt.datetime, float | None, float | None]]] = {}
    for r in snap_rows:
        at = _aware(r["cycle_at"])
        if at is not None:
            snaps.setdefault(r["occ_symbol"], []).append((at, r["bid"], r["quote_age_s"]))
    posts: dict[str, list[tuple[dt.datetime, float, float | None]]] = {}
    for r in post_rows:
        closed = _aware(r["closed_at"])
        if closed is not None:
            posts.setdefault(r["occ_symbol"], []).append((closed, float(r["minutes_since_exit"]), r["bid"]))
    out = [f"{head}: {len(lots)} closed lot(s)"
           + ("" if stop is not None else "; the stop fraction was not readable, so no stop line is drawn")
           + ("" if target is not None else "; the take-profit fraction was not readable, so no target is read")
           + "."]
    nearest: tuple[float, str] | None = None
    for trip in lots:
        mine = [(at, bid, age) for at, bid, age in snaps.get(trip.occ_symbol, [])
                if trip.opened_at - dt.timedelta(minutes=1) <= at <= trip.closed_at]
        after = [(minutes, bid) for closed, minutes, bid in posts.get(trip.occ_symbol, [])
                 if abs((closed - trip.closed_at).total_seconds()) <= 120.0]
        is_long_term = str((trip.why_bought or {}).get("strategy") or "") == "long_term"
        line, gap = _lot_line(trip, mine, after, stop if is_long_term else None, target if is_long_term else None)
        out.append(line)
        if gap is not None and (nearest is None or gap < nearest[0]):
            nearest = (gap, trip.occ_symbol)
    if nearest is not None and stop is not None:
        out.append(f"  - nearest to its stop: {nearest[1]}, its lowest bid sat {nearest[0]:+.1%} of the price paid "
                   f"from the -{stop:.0%} line.")
    return out


def _lots(n: int) -> str:
    return f"{n} closed lot" + ("" if n == 1 else "s")


def paper_lines(paper_closed: Sequence[Mapping[str, Any]], funnel: Funnel | None,
                unreadable: bool = False) -> list[str]:
    """Paper (``long_term``) is not tuned by this review: the line says what happened and that it needs
    the operator's word. No key and no value is ever named for a paper setting.

    Lots and independent windows are shown side by side (RD20-1): 8 lots held at the same time are not 8
    independent trades, and the floor word is judged on the windows."""
    if unreadable:
        today = "the closed trades could not be read"
    else:
        net = [r.get("net") for r in paper_closed if r.get("net") is not None]
        unknown = len(paper_closed) - len(net)
        if not paper_closed:
            today = "no closed trade"
        else:
            kept = paper_windows(paper_closed)
            kept_net = [r.get("net") for r in kept if r.get("net") is not None]
            if kept:
                windows = (f"{len(kept)} independent window{'' if len(kept) == 1 else 's'} "
                           f"({floor_word(len(kept), 1)}), net {_money(round(sum(kept_net), 2))} for the windows only")
            else:
                windows = "no independent window could be read"
            # MONEY-FIGURES (25 Nov 2026): the lots' mean and SE, or why a day has none (one session).
            summary = pnl.summarize(net, session_keys=["the day"] * len(net), unit="lot")
            today = (f"{_lots(len(paper_closed))}, net {_money(round(sum(net), 2))} after fees for the lots; "
                     f"{windows}; {pnl.se_text(summary)}")
        if unknown:
            today += f" ({unknown} with no recorded net)"
    blockers = ""
    if funnel is not None and funnel.refusing:
        blockers = ("; its proposals failed " + ", ".join(f"{k} {n}" for k, n in sorted(funnel.refusing.items()))
                    + ("; sole blocker " + ", ".join(f"{k} {n}" for k, n in sorted(funnel.sole.items()))
                       if funnel.sole else ""))
    return [f"[long_term] paper: needs your word. Today: {today}{blockers}. This review names no setting and no "
            "value for a paper strategy and sets nothing."]


# ---------------------------------------------------------------------------- changes block

_CHANGES_OPEN = "<!-- changes:begin -->"
_CHANGES_CLOSE = "<!-- changes:end -->"


def render_changes(changes: Sequence[Change]) -> str:
    body = json.dumps([{"strategy": c.strategy, "key": c.key, "changed_at": c.changed_at.isoformat(),
                        "retire_rule": c.retire_rule} for c in changes], indent=1)
    return f"{_CHANGES_OPEN}\n```json\n{body}\n```\n{_CHANGES_CLOSE}"


def parse_changes(text: str) -> list[Change]:
    """The ``changes`` block of an earlier report. Unreadable entries are dropped, never guessed."""
    start, end = text.find(_CHANGES_OPEN), text.find(_CHANGES_CLOSE)
    if start < 0 or end < start:
        return []
    blob = text[start + len(_CHANGES_OPEN):end].replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(blob)
    except ValueError:
        return []
    out: list[Change] = []
    for item in data if isinstance(data, list) else []:
        when = _aware(item.get("changed_at")) if isinstance(item, dict) else None
        if when is None or not item.get("strategy") or not item.get("key"):
            continue
        try:
            out.append(Change(str(item["strategy"]), str(item["key"]), when, str(item.get("retire_rule", ""))))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------------------- the review


@dataclass(slots=True)
class DayReview:
    day: dt.date
    generated_at: dt.datetime
    open_rows: int
    quality: DayQuality
    coverage: Coverage
    levels: Mapping[str, float]
    cycles_with_r9: int
    cycles_ingest_slow: int
    cycles_with_r9_all: int
    cycles_ingest_slow_all: int
    failed_reads: Mapping[str, str]
    funnels: Mapping[str, Funnel]
    streams: Sequence[StreamStats]
    paper_closed: Sequence[Mapping[str, Any]]
    legs: Sequence[Leg]
    triggers: Sequence[Trigger]
    results: Sequence[LegResult]
    market_wide: tuple[Mapping[str, int], Mapping[str, int]]
    hypotheses: Sequence[Hypothesis]
    changes: Sequence[Change]
    judged_changes: Sequence[tuple[Change, Mapping[str, Any]]]
    samples: Mapping[str, DaySample]
    settings_note: str
    trades_by_kind: Sequence[str]
    bar_source: str | None
    notes: Sequence[str]
    what_if_silence: Sequence[str] = ()
    """Lines on the drive's what-if recorder: fires, rows and cycles with a fire and no row (S-C2)."""
    desk_also: Sequence[str] = ()
    """The signal desk's what-if attempts that lost their row to another row, from the attribution side table
    (F-19a). Attribution only."""
    desk_silence: Sequence[str] = ()
    """One line per desk signal: why it was silent, from the per-day count (S-C7)."""
    big_moves: Sequence[str] = ()
    """The day's big fast moves of the underlying, from the shadow record (PD-2). Record only."""
    mirror: Sequence[str] = ()
    """The Postgres mirror's failure windows of the day, from the bot's log (RD20-5)."""
    postmortem: Sequence[str] = ()
    """The paper lots whose cost breakdown is missing or partial, with the stored reason (RD20-2)."""
    excursions: Sequence[str] = ()
    """The per-lot excursion and rule-path table (RD20-3)."""
    cancels: Sequence[str] = ()
    """Entry orders, fills and cancels by quote age and band (RD20-4's reader)."""
    entry_context: Sequence[str] = ()
    """What the market looked like at each ``long_term`` buy, from the entry record on its order (LONG-TERM-ENTRY-RECORD)."""
    entry_records: Mapping[str, Any] | None = None
    """The entry record of each entry order of the day, by order id (the trade book's paper card reads it); ``None`` when the
    order events could not be read."""
    gradient: Sequence[str] = ()
    """The drive's what-if rows by size of move and side (S-C4)."""
    spreads: Sequence[str] = ()
    """Entry and exit spread at the fill (GA-C17)."""
    break_even: Sequence[str] = ()
    """Break-even win rate and operator-Sell net, the day against every other day (GA-C22)."""
    stop_hold: Sequence[str] = ()
    """The day's stops and whether the stop gate cut the day short (LONG-TERM-STOP-COUNT)."""
    kill3: Sequence[str] = ()
    """The Kill-3 report: the after-fee lower bound of the paper long_term lots by sample (MONEY-FIGURES). Stops nothing."""
    day_rows: Sequence[PredictionRow] = ()
    """Every prediction row of the Eastern day, both tables, outside no window (the trade book of DR-LEARN reads them: the review
    already loaded them, so no second reader of the tables exists)."""
    macd_bars: Sequence[Mapping[str, Any]] = ()
    """The day's usable `macd_rsi_bar` rows (outside every degraded window), as `load_macd_bars` read them."""
    invariants: Sequence[str] = ()
    """The lines of the daily invariants (INV-01, INV-03, INV-04; `tbot.research.daily_invariants`): one section, "1b", after the data
    quality. Empty for a review built without them (every caller but the command)."""


# ---------------------------------------------------------------------------- the bot's own log

MIRROR_FAILURE_FORMAT = "mirror stopped on %s: %d of %d rows refused (%s)"
MIRROR_CONNECTED_TEXT = "Postgres mirror connected"
MIRROR_COPIED_FORMAT = "mirrored %d local rows to Postgres"
"""The three sentences of ``tbot.storage.postgres`` (and ``app.py``, for the connected line with a queue size) the
review reads. ``tests/test_eod_review_mirror_windows.py`` fails when the producing code stops writing them."""

MIRROR_FAILURE_PATTERN = (r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ET +WARNING +mirror stopped on (\S+): "
                          r"(\d+) of (\d+) rows refused \((.*)$")
"""The failing line's first line. The driver's error text spans several lines, so the closing parenthesis of the
format is on a later line of the log (checked on the log of 20 Nov: 1,288 failing lines, none ending in ``)``); the
cause is what the first line holds after the table name."""
_MIRROR_UP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ET +INFO +(?:Postgres mirror connected|mirrored \d+ local rows to Postgres)")


@dataclass(frozen=True, slots=True)
class MirrorWindow:
    """One run of ``mirror stopped`` lines in the bot's log: the local ledger kept every row, only the copy stopped."""

    first: dt.datetime
    last: dt.datetime
    lines: int
    tables: tuple[str, ...]
    cause: str
    """The last failing line's own cause, after its table name."""
    recovered_at: dt.datetime | None
    """The first line after ``last`` that says the mirror is connected or copied rows; ``None`` when the day's
    log holds none."""


def _log_stamp(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)


def mirror_windows_from(fails: Sequence[tuple[dt.datetime, str, str]], ups: Sequence[dt.datetime]) -> list[MirrorWindow]:
    """Group failing lines ``(at, table, cause)`` into windows and attach each window's recovery from ``ups``, the
    stamps of the lines that say the mirror works. **One outage is the failing lines that share a recovery**: the
    first line of ``ups`` after each failing line. Two runs with no ``ups`` line between them are one window, however
    far apart (on 20 Nov the mirror failed at 00:31, said nothing for 40 minutes while the host slept and failed again
    from 01:11 to 05:59, with no recovery until the 06:00 restart); a line that says the mirror works between two
    failures, however close, makes two. There is no gap constant: the recovery line is the only rule."""
    out: list[MirrorWindow] = []
    ordered_ups = sorted(ups)
    for at, table, cause in sorted(fails, key=lambda f: f[0]):
        recovered = next((u for u in ordered_ups if u > at), None)
        if out and out[-1].recovered_at == recovered:
            before = out.pop()
            out.append(MirrorWindow(first=before.first, last=at, lines=before.lines + 1,
                                    tables=tuple(sorted({*before.tables, table})), cause=cause,
                                    recovered_at=recovered))
        else:
            out.append(MirrorWindow(first=at, last=at, lines=1, tables=(table,), cause=cause,
                                    recovered_at=recovered))
    return out


@dataclass(frozen=True, slots=True)
class LogFacts:
    """What the bot's own log says about one Eastern day, read line by line and only for that day's stamps.

    ``read`` is False when no log was given or it could not be opened: every fact below is then unknown, never
    zero, and ``note`` says why."""

    read: bool
    note: str | None = None
    no_row: Mapping[str, int] = field(default_factory=dict)
    """Why the drive's what-if recorder left no row, by reason, from its own INFO lines (S-C2)."""
    mirror_windows: Sequence[MirrorWindow] = ()
    """The Postgres mirror's failure windows of the day (RD20-5), clipped to the day's own lines."""
    mirror_lines_total: int = 0
    mirror_lines_in_session: int = 0


def scan_log(path: str | Path | None, day: dt.date) -> LogFacts:
    """Read ``path`` once, for the lines stamped with ``day`` (Eastern, ``YYYY-MM-DD ... ET``). Read-only; never
    raises. An unreadable byte is replaced, not fatal."""
    if path is None:
        return LogFacts(read=False, note="no log file was given")
    prefix = f"{day.isoformat()} "
    no_row: Counter[str] = Counter()
    fails: list[tuple[dt.datetime, str, str]] = []
    ups: list[dt.datetime] = []
    failure = re.compile(MIRROR_FAILURE_PATTERN)
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.startswith(prefix):
                    continue
                if "what-if recorder: no row for" in line:
                    parsed = parse_no_row_line(line)
                    if parsed is not None:
                        no_row[parsed.reason] += 1
                elif "mirror stopped on" in line:
                    match = failure.match(line.rstrip("\n"))
                    if match is not None:
                        table, err = match.group(2), match.group(5).rstrip(")")
                        cause = err[len(table) + 2:] if err.startswith(f"{table}: ") else err
                        fails.append((_log_stamp(match.group(1)), table, cause[:200]))
                elif "Postgres mirror connected" in line or "local rows to Postgres" in line:
                    match = _MIRROR_UP.match(line)
                    if match is not None:
                        ups.append(_log_stamp(match.group(1)))
    except OSError as exc:
        return LogFacts(read=False, note=f"the log could not be read ({type(exc).__name__})")
    session = session_for(day)
    in_session = (sum(1 for at, _, _ in fails if session.open <= at < session.close)
                  if session is not None else 0)
    return LogFacts(read=True, no_row=dict(no_row), mirror_windows=tuple(mirror_windows_from(fails, ups)),
                    mirror_lines_total=len(fails), mirror_lines_in_session=in_session)


def mirror_lines(log: LogFacts | None) -> list[str]:
    """The Postgres mirror's failure windows for the daily record (RD20-5). Local disk is the primary store
    (CLAUDE.md section 6), so a failing mirror loses no trade record; the lines say how long the copy was down
    and when it came back, which the daily record never said (20 Nov: 1,236 lines from 00:31 to 06:00 ET)."""
    if log is None or not log.read:
        why = log.note if log is not None and log.note else "no log was given"
        return [f"Postgres mirror: not read ({why}). Local disk is primary; a failing mirror affects no trade."]
    if not log.mirror_windows:
        return ["Postgres mirror: no failure line in the log for this day. Local disk is primary."]
    out = [f"Postgres mirror: {len(log.mirror_windows)} failure window(s), {log.mirror_lines_total} failure line(s), "
           f"{log.mirror_lines_in_session} in session. Local disk is primary, so no trade is affected; the copy "
           "to Postgres was behind for as long as a window lasts."]
    for w in log.mirror_windows:
        tables = ", ".join(w.tables)
        back = (f"recovered at {w.recovered_at:%H:%M:%S} ET" if w.recovered_at is not None
                else "no recovery line after it in this day's log (never recovered that day, or the log ends)")
        out.append(f"  - {w.first:%H:%M:%S} to {w.last:%H:%M:%S} ET: {w.lines} failing line(s) on {tables}; "
                   f"cause (last line): {w.cause}; {back}.")
    return out


def what_if_silence_lines(funnels: Mapping[str, Funnel], streams: Sequence[StreamStats],
                          log: LogFacts | None) -> list[str]:
    """The drive's what-if recorder, in cycles (S-C2, 20 Nov 2026: 339 fires, 14 rows, nothing said why).

    A FIRE is a cycle where the drive fired and was refused at the confidence gate (the funnel's
    ``refused_confidence`` stage); a note cut at the ledger's limit is not counted as one. A ROW is a cycle with a
    row of the confidence-refusal signal. The difference is the cycles with a fire and no row. The reasons come
    from the recorder's own log lines; with no log, or lines older than this build, they are unknown."""
    funnel = funnels.get("opening_drive")
    fires = funnel.stages.get("refused_confidence", 0) if funnel is not None else 0
    clipped = funnel.stages.get(UNKNOWN_CLIPPED, 0) if funnel is not None else 0
    rows = sum(s.rows for s in streams if s.strategy == "opening_drive" and s.label == CONFIDENCE_REFUSAL_SIGNAL)
    silent = max(fires - rows, 0)
    most = max(fires + clipped - rows, 0)
    count = f"{silent} cycles with a fire and no row" if not clipped else (
        f"{silent} to {most} cycles with a fire and no row")
    head = (f"**opening_drive what-if recorder**: {fires} cycles where the drive fired and the confidence gate "
            f"refused it, {rows} with a row, {count}")
    if rows > fires:
        head += " (more rows than fires: the stage notes of some cycles were not read)"
    if clipped:
        head += (f". {clipped} more note(s) were clipped at the ledger's limit and may or may not be fires, so the "
                 "count is a range")
    out = [head + "."]
    if not silent and not clipped:
        return out
    if log is None or not log.read:
        why = log.note if log is not None and log.note else "no log was given"
        out.append(f"  - Why: not read ({why}); the recorder's reasons are in the bot's log lines "
                   "\"what-if recorder: no row for ...\", written only by a build that carries S-C2.")
        return out
    named = sum(log.no_row.values())
    if not named:
        out.append("  - Why: the log has no \"what-if recorder: no row for ...\" line for this day (a build "
                   "without S-C2 wrote none), so the reasons are unknown, not zero.")
        return out
    reasons = ", ".join(f"{k} {n}" for k, n in sorted(log.no_row.items(), key=lambda kv: (-kv[1], kv[0])))
    total = f"{silent} to {most}" if clipped else f"{silent}"
    tail = f"; {max(silent - named, 0)} have no reason line" if (named != silent and not clipped) else ""
    out.append(f"  - Why, from the recorder's own log lines ({named} of the {total} cycles): {reasons}{tail}.")
    return out


def load_desk_also(conn: sqlite3.Connection, day: dt.date) -> list[tuple[str, str | None]]:
    """``(desk signal, signal of the row that holds the contract)`` of every desk what-if attempt of the Eastern ``day``
    that lost its row to another row (F-19a). The holder is ``None`` when it was not recorded. Raises
    ``sqlite3.Error`` when the table cannot be read: the caller says "could not be read", never an empty day."""
    return [(str(row["signal"]), None if row["held_by_signal"] is None else str(row["held_by_signal"]))
            for row in conn.execute(
                "SELECT signal, held_by_signal FROM shadow_prediction_also WHERE market_date = ? "
                "ORDER BY cycle_at, occ_symbol, signal", (day.isoformat(),))]


def _holder_family(holder: str | None) -> str:
    """Which family of row held the contract: the opening drive's (its own rows and every counterfactual named for it),
    another desk what-if, or another strategy's row. ``None`` is not recorded, never guessed."""
    if holder is None:
        return "holder not recorded"
    if holder in DESK_BELOW_BAR_SIGNALS:
        return "another desk row"
    if holder.startswith("opening_drive"):
        return "also on a drive row"
    return "another strategy's row"


def desk_also_lines(also: Sequence[tuple[str, str | None]] | None, *, rows_written: int) -> list[str]:
    """The signal desk's displaced what-if attempts (F-19a, 21 Nov 2026): the desk writes after the drive and a contract
    holds one row a cycle, so 37% of its attempts lost the row to a drive row. The line says how many, to whom, and for
    which desk signal. **Attribution only:** the displaced view is never a second graded row (it would count one trade
    twice), the key is not widened, and nothing here is a count of trades. ``None`` says the table could not be read."""
    head = "**signal_desk what-if attempts that lost their row to another row**"
    if also is None:
        return [f"{head}: the attribution table could not be read, so no figure is shown."]
    if not also:
        return [f"{head}: none recorded for this day ({rows_written} what-if rows written); a build before F-19a "
                "records none, so this is not a measured zero for such a day."]
    families = Counter(_holder_family(holder) for _, holder in also)
    order = ("also on a drive row", "another desk row", "another strategy's row", "holder not recorded")
    split = ", ".join(f"{name}: {families[name]}" for name in order if families.get(name))
    by_signal = ", ".join(f"{k} {n}" for k, n in sorted(Counter(signal for signal, _ in also).items(),
                                                        key=lambda kv: (-kv[1], kv[0])))
    return [f"{head} (attribution only, from `shadow_prediction_also`; never a second graded row and not a count of "
            f"trades): {len(also)} attempts, {rows_written} rows written. {split}.",
            f"  - By desk signal: {by_signal}. Not measured whether the displaced views differ from the kept ones. A displaced "
            "view is a cycle in which another row held the contract (the opening drive's, where the count above says so), so "
            "the desk's graded record may leave that regime out."]


DESK_SIGNAL_ORDER = ("conviction", "momentum", "mean_reversion", "macd_cross", "negative_gamma")
"""The order the desk's signals are listed in (``signal_desk.LIVE_SIGNALS``; the review may not import the desk)."""


def load_desk_silence(conn: sqlite3.Connection, day: dt.date) -> list[Any]:
    """The Eastern ``day``'s "why silent" counts (S-C7), one ``SilenceRow`` per ``(signal, code)``. Raises
    ``sqlite3.Error`` when the table cannot be read."""
    from tbot.storage import signal_silence

    return signal_silence.load_day(conn, day)


def desk_silence_lines(rows: Sequence[Any] | None) -> list[str]:
    """Why each signal-desk signal was silent, one line per signal (S-C7, 21 Nov 2026). Three of the five wrote no
    reading for days (RSI max 56.6 against a line of 70) and nothing said whether the rule was saying no or the feed was
    broken. The rule saying no is not a fault. **An unknown reason is not the rule saying no:** an unreadable chart,
    untradeable data and a signal that raised are counted apart, in their own words. A switched-off signal was not asked,
    so it is not silent. Record only; ``None`` says the table could not be read."""
    from tbot.shadow_learning.research.lab_signals import (
        SILENCE_OFF,
        SILENCE_READ,
        SILENCE_RULE_CODES,
    )

    head = "**signal_desk, why each signal was silent**"
    if rows is None:
        return [f"{head}: the silence table could not be read, so no figure is shown."]
    if not rows:
        return [f"{head}: none recorded for this day (a build before S-C7 records none, and so does a day the desk's "
                "what-if switch was off); this is not a measured zero."]
    by_signal: dict[str, list[Any]] = {}
    for row in rows:
        by_signal.setdefault(row.signal, []).append(row)
    order = [*(n for n in DESK_SIGNAL_ORDER if n in by_signal), *sorted(n for n in by_signal if n not in DESK_SIGNAL_ORDER)]
    out = [head + " (record only: one count per cycle the desk ran; the rule saying no is not a fault, and an unknown "
           "reason is not the rule saying no)."]
    for name in order:
        mine = by_signal[name]
        n_of = {r.code: r.n for r in mine}
        off, read = n_of.get(SILENCE_OFF, 0), n_of.get(SILENCE_READ, 0)
        silent_rows = [r for r in mine if r.code not in (SILENCE_OFF, SILENCE_READ)]
        silent = sum(r.n for r in silent_rows)
        asked = silent + read
        if not asked:
            out.append(f"- {name}: switched off on {off} cycles (not asked, so not silent).")
            continue
        rule = sorted((r for r in silent_rows if r.code in SILENCE_RULE_CODES), key=lambda r: (-r.n, r.code))
        unknown = sorted((r for r in silent_rows if r.code not in SILENCE_RULE_CODES), key=lambda r: (-r.n, r.code))
        parts = []
        if rule:
            parts.append(f"the rule said no on {sum(r.n for r in rule)} ({', '.join(f'{r.code} {r.n}' for r in rule)}"
                         + (f"; last: {rule[0].last_detail}" if rule[0].last_detail else "") + ")")
        if unknown:
            parts.append(f"unknown, not the rule saying no, on {sum(r.n for r in unknown)} "
                         f"({', '.join(f'{r.code} {r.n}' for r in unknown)}"
                         + (f"; last: {unknown[0].last_detail}" if unknown[0].last_detail else "") + ")")
        if read:
            parts.append(f"read on {read}")
        if off:
            parts.append(f"switched off on {off}")
        out.append(f"- {name}: silent {silent} of {asked} cycles" + ("; " + "; ".join(parts) if parts else "") + ".")
    return out


def load_big_moves(conn: sqlite3.Connection, day: dt.date) -> list[Any]:
    """The Eastern ``day``'s recorded big fast moves (PD-2), oldest first. Raises ``sqlite3.Error`` when the table cannot
    be read."""
    from tbot.storage import big_moves

    return big_moves.load_day(conn, day)


def _signed(value: float) -> str:
    return f"{value:+.1f}%"


def load_big_coverage(conn: sqlite3.Connection, day: dt.date) -> Any:
    """The Eastern ``day``'s PD-2 coverage row, or ``None`` when the pass left none. Raises ``sqlite3.Error`` when the
    table cannot be read."""
    from tbot.storage import big_moves

    return big_moves.load_coverage(conn, day)


def _coverage_phrase(coverage: Any, *, unread: bool) -> str:
    """Whether the PD-2 pass covered the day, in words. An empty move list means different things for each answer."""
    if unread:
        return "coverage could not be read, so whether the pass ran is not known"
    if coverage is None:
        return ("no coverage row: the pass did not run for this day, or this is a day from before PD-2; this is not a "
                "measured zero")
    if coverage.status == "ran":
        bars = "" if coverage.tape_rows is None else f" and read {coverage.tape_rows} stored bars"
        note = f"; {coverage.detail}" if coverage.detail else ""
        return f"the pass ran{bars}{note}"
    if coverage.status == "no_tape":
        why = f": {coverage.detail}" if coverage.detail else ""
        return f"not covered, no usable stored tape{why}; no move is claimed either way"
    found = "" if coverage.moves is None else f" {coverage.moves} move(s)"
    return f"the write failed: the pass found{found or ' moves'} and could not write them (none is on record)"


def big_move_lines(moves: Sequence[Any] | None, coverage: Any = None, *, coverage_unread: bool = False) -> list[str]:
    """The day's big fast moves of the underlying (PD-2, 21 Nov 2026): a 3-sigma 5-minute move or a 5% move in 30
    minutes, with the next 30 minutes and what ``long_term`` did. **Record only, a measurement toward a decision and not
    a finding:** the pump-and-dump study's lead (a partial reversal after such a move) is post hoc on one regime, its
    family is dead until a new data tier, and nothing here changes a rule. A move inside a degraded window is shown and
    labelled, never counted as a market event (an outage is not a market condition). ``None`` says the table could not
    be read."""
    head = "**Big fast moves of the underlying (PD-2)**"
    if moves is None:
        return [f"{head}: the move record could not be read, so no figure is shown."]
    where = _coverage_phrase(coverage, unread=coverage_unread)
    if not moves:
        if coverage is not None and coverage.status == "ran" and not coverage_unread:
            if coverage.detail:
                # the pass left a note (for example: the 1-minute scale was unknown, so the sigma5m trigger was never read):
                # "found none" would claim more than was read
                return [f"{head}: no 5%-in-30-minutes move on this day, and a partly read day ({where})."]
            return [f"{head}: no big fast move on this day ({where} and found none)."]
        return [f"{head}: no big fast move recorded for this day ({where})."]
    clean = sum(1 for m in moves if m.quality == "clean")
    degraded = sum(1 for m in moves if m.quality == "degraded")
    unknown = sum(1 for m in moves if m.quality == "unknown")
    tally = [f"{clean} clean", *([f"{degraded} degraded"] if degraded else []), *([f"{unknown} of unknown quality"] if unknown else [])]
    out = [f"{head}: {len(moves)} big fast move(s) ({', '.join(tally)}; {where}). Record only, one regime, post hoc: a measurement "
           "toward the decision on PD-3 and PD-4, not a finding. A degraded move is shown and not counted as a market "
           "event (an outage is not a market condition)."]
    for m in sorted(moves, key=lambda move: (move.triggered_at, move.trigger)):
        window = "5 min" if m.trigger == "sigma5m" else "30 min"
        size = f"{m.direction} {abs(m.move_pct):.1f}% in {window}" + (f", {m.sigma_mult:.1f} sigma" if m.sigma_mult is not None else "")
        if m.spot_plus_30m is None:
            after = "next 30 minutes not known (the tape has no bar then)"
        else:
            after = f"next 30 minutes {_signed((m.spot_plus_30m / m.spot_at_trigger - 1.0) * 100.0)}"
        lt = "long_term not read" if m.long_term_action is None else f"long_term: {m.long_term_action}"
        label = "" if m.quality == "clean" else f" [{m.quality}]"
        out.append(f"  - {m.triggered_at.astimezone(ET):%H:%M} ET{label}: {size} ({m.trigger}) at ${m.spot_at_trigger:.2f}; "
                   f"{after}; {lt}.")
    return out


def _clock(value: object) -> str:
    """``HH:MM`` ET of an ISO stamp from the Trades view; any other text is shown as it came."""
    if isinstance(value, str):
        try:
            return f"{dt.datetime.fromisoformat(value).astimezone(ET):%H:%M}"
        except ValueError:
            return value
    return str(value)


def _fee_basis(kind: str) -> str:
    """"after fees" for the paper ledger, "before fees" for every modelled kind (the Trades view's own
    ``PNL_BASIS``: shadow and what-if rows carry no fee; GA-D22)."""
    return "after fees" if kind == "paper" else "before fees"


def _block_line(name: str, kind: str, block: Mapping[str, Any]) -> str:
    if not block.get("ok", True):
        return f"- {name} / {kind}: could not be read ({block.get('note')})"
    counts = block.get("counts") or {}
    if kind == "blocked":
        return (f"- {name} / blocked: {counts.get('rows', 0)} signals stopped before a priced row, of "
                f"{counts.get('signals', 0)} signals in {counts.get('bars', 0)} bars (no dollars: underlying move)")
    win_rate = counts.get("win_rate")
    label = (noise_label(int(counts.get("independent_n") or 0)) if name in SHADOW_STRATEGIES
             else counts.get("verdict", INSUFFICIENT))
    if kind == "paper" and counts.get("lots") is not None:
        # RD20-1: lots (real money) and independent windows (the sample) side by side, never one for the other
        n_lots, n_win = int(counts.get("lots") or 0), int(counts.get("independent_n") or 0)
        return (f"- {name} / paper: {n_lots} lot{'' if n_lots == 1 else 's'}, {n_win} independent "
                f"window{'' if n_win == 1 else 's'}, {counts.get('independent_wins', 0)} wins of the windows, "
                f"lots {_money(counts.get('lots_net'))} after fees, windows {_money(counts.get('independent_net'))} "
                f"after fees ({label}"
                f"{'' if win_rate is None else f', win rate {win_rate:.0%}'}); {counts.get('lots_wins', 0)} of "
                f"{n_lots} lots won, open {counts.get('open', 0)}")
    return (f"- {name} / {kind}: {counts.get('rows', 0)} rows, {counts.get('contracts', 0)} contracts, "
            f"{counts.get('independent_n', 0)} independent trades, {counts.get('independent_wins', 0)} wins, "
            f"net {_money(counts.get('independent_net'))} {_fee_basis(kind)} ({label}"
            f"{'' if win_rate is None else f', win rate {win_rate:.0%}'}); unknown {counts.get('unknown', 0)}, "
            f"open {counts.get('open', 0)}, left out as degraded {counts.get('excluded_degraded', 0)}")


def _best_worst(block: Mapping[str, Any], kind: str) -> list[str]:
    rows = [r for r in (block.get("rows") or []) if isinstance(r, Mapping)]
    if kind == "blocked":
        return [f"  - stopped: {r.get('contract') or r.get('side') or 'no contract'} at {_clock(r.get('at'))}: "
                f"{r.get('gate')}" for r in rows[:3]]
    graded = [r for r in rows if r.get("pnl_dollars") is not None]
    graded.sort(key=lambda r: r["pnl_dollars"])
    out: list[str] = []
    for label, picks in (("right", [r for r in reversed(graded) if r["pnl_dollars"] > 0][:2]),
                         ("wrong", [r for r in graded if r["pnl_dollars"] < 0][:2])):
        for r in picks:
            out.append(f"  - {label}: {r.get('contract')} {_money(r['pnl_dollars'])} {_fee_basis(kind)} "
                       f"at {_clock(r.get('at'))} "
                       f"({r.get('gate') or r.get('result')}, {r.get('repeats', 1)} row(s))")
    return out


def render_trades_by_kind(payload: Mapping[str, Any] | None, error: str | None = None) -> list[str]:
    """Lines for the "trades by kind" section from ``tbot.web.trades_view.build_day``'s payload.

    ``None`` says so plainly: the view was not available. Kinds stay apart: one line per strategy and
    kind, never a pooled total, and a block that could not be read says so instead of showing zero.
    The best and worst graded rows of a block are listed as "right" and "wrong"."""
    if payload is None:
        return [error or "trades by kind: not wired in this build"]
    days = payload.get("days")
    day = days[0] if isinstance(days, Sequence) and days else None
    if not isinstance(day, Mapping):
        return ["trades by kind: the view returned no day"]
    lines: list[str] = []
    for strategy in day.get("strategies") or []:
        name = str(strategy.get("name"))
        kinds = strategy.get("kinds") or {}
        shown = False
        for kind in ("paper", "shadow", "what_if", "blocked"):
            block = kinds.get(kind)
            if not isinstance(block, Mapping):
                continue
            counts = block.get("counts") or {}
            if block.get("ok", True) and not counts.get("rows"):
                continue
            lines.append(_block_line(name, kind, block))
            lines.extend(_best_worst(block, kind))
            shown = True
        if not shown:
            lines.append(f"- {name}: no row of any kind today")
    for ceiling in day.get("ceilings") or []:
        if isinstance(ceiling, Mapping) and ceiling.get("used"):
            tail = (f"; reached at {_clock(ceiling.get('reached_at'))} ET" if ceiling.get("reached")
                    else ("" if ceiling.get("max") is not None else "; ceiling not read"))
            lines.append(f"- writer ceiling, {ceiling.get('label')}: {ceiling.get('used')} of "
                         f"{ceiling.get('max')} rows{tail}")
    desk = day.get("desk") or {}
    if desk.get("ok"):
        lines.append(f"- desk readings: {desk.get('readings')} over {desk.get('cycles')} cycles; highest "
                     f"confidence {desk.get('highest_confidence')} ({desk.get('highest_signal')}); readings are not trades")
    if day.get("excluded_degraded"):
        lines.append(f"- {day['excluded_degraded']} rows were left out of the counts above as degraded")
    return lines or ["trades by kind: the view returned nothing for the day"]


TRADES_VIEW_NOTE = (
    "The Trades view leaves out only the degraded windows, by the time each row's outcome landed (the dashboard's "
    "own rule); the stream table above also leaves out minutes at capability L0-L2 and with no book snapshot and "
    "rows decided inside a window, so its row counts can be lower for the same stream.")


DAY_WIDE_SOURCES = ("capability_event", "degraded_windows", "rejection", "shadow_prediction",
                    "long_term_prediction", "strategy_parameter_version")
"""Ledger sources every tuning line rests on. A failed read of one gives facts only for the whole day."""

STRATEGY_SOURCES: dict[str, tuple[str, ...]] = {"macd_rsi": ("macd_rsi_bar",)}
"""Ledger sources one strategy's line rests on. A failed read of one drops that strategy's line only."""


def _read(failed: dict[str, str], name: str, fn: Callable[[], Any], default: Any) -> Any:
    """Run a ledger read. A failure is recorded under ``name`` and the default stands in for the data: the report
    says "could not be read" and writes no tuning line for what depends on it (CLAUDE.md section 2: unknown is
    not zero)."""
    try:
        return fn()
    except sqlite3.Error as exc:
        failed[name] = f"{type(exc).__name__}: {exc}"
        return default


def build_review(conn: sqlite3.Connection, day: dt.date, *, now: dt.datetime,
                 snapshot_times: Sequence[dt.datetime], bar_set: BarSet | None,
                 resolver: Callable[[Sequence[Leg]], Sequence[LegResult]] | None = None,
                 settings: Mapping[str, Any] | None = None, settings_note: str = "",
                 previous_changes: Sequence[Change] = (),
                 trades_by_kind: Sequence[str] = ("trades by kind: not wired in this build",),
                 notes: Sequence[str] = (), top_legs: int = 5,
                 log_facts: LogFacts | None = None,
                 round_trips: Sequence[Any] | None = None) -> DayReview:
    """Assemble the day. ``conn`` is a read-only connection; nothing here writes. Every count and every sample is
    taken from the usable part of the day: rows and cycles decided or graded inside a degraded window, at
    capability L0-L2 or in a minute with no book snapshot are left out of all of them."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} is not a trading day")
    failed: dict[str, str] = {}
    coverage = book_coverage(snapshot_times, session)
    events = _read(failed, "capability_event", lambda: load_capability_events(conn, day), [])
    levels = level_minutes(events, session)
    bad_levels = bad_level_windows(events, session)
    windows = _read(failed, "degraded_windows", lambda: all_degraded_windows(conn), [])
    covered = snapshot_minute_set(snapshot_times, session)
    quality = day_quality(session, covered, windows, bad_levels)
    exclusion = [*windows, *bad_levels, *no_snapshot_windows(covered, session)]
    rejections = _read(failed, "rejection", lambda: load_rejections(conn, day), [])
    rows: list[PredictionRow] = []
    for table in (SHADOW_PREDICTION_TABLE, LONG_TERM_PREDICTION_TABLE):
        rows.extend(_read(failed, table, lambda t=table: load_table_predictions(conn, day, t), []))
    streams = group_streams(rows, exclusion)
    by_strategy: dict[str, list[PredictionRow]] = {}
    for row in drop_degraded(rows, exclusion):
        by_strategy.setdefault(strategy_of_row(row), []).append(row)
    usable_rejections = [r for r in rejections if not any(w.covers(r.as_of) for w in exclusion)]
    macd_bars = _read(failed, "macd_rsi_bar", lambda: load_macd_bars(conn, day), [])
    usable_bars = [b for b in macd_bars
                   if not any(w.covers(_aware(b.get("closes_at")) or session.open) for w in exclusion)]
    funnels = build_funnels(usable_rejections, usable_bars, by_strategy)
    if settings is None:
        settings, settings_note = default_settings()
    bumps = _read(failed, "strategy_parameter_version", lambda: _version_bumps(conn), {})
    history = _read(failed, "shadow_prediction", lambda: load_shadow_predictions(conn, end=day), [])
    # An earlier day's capability L0-L2 minutes are left out of the off streak too (its minutes with no book
    # snapshot are not known here: no snapshot, no row).
    prior_windows = [w for d in sorted({r.market_date for r in history if r.market_date < day})
                     if (earlier := session_for(d)) is not None for w in bad_level_windows(events, earlier)]
    samples = strategy_samples(history, day, [*exclusion, *prior_windows], bumps)
    paper = _read(failed, "trade_postmortem", lambda: load_paper_closed(conn, day), [])
    entry_orders = _read(failed, "order_events", lambda: load_entry_orders(conn, day), None)
    move_features = _read(failed, "shadow_decision_features", lambda: load_move_features(conn), None)
    fill_spreads = _read(failed, "fill", lambda: load_fill_spreads(conn, day), None)
    desk_also = _read(failed, "shadow_prediction_also", lambda: load_desk_also(conn, day), None)
    desk_silence = _read(failed, "signal_desk_silence", lambda: load_desk_silence(conn, day), None)
    big_moves = _read(failed, "big_move_record", lambda: load_big_moves(conn, day), None)
    big_coverage = _read(failed, "big_move_coverage", lambda: load_big_coverage(conn, day), False)
    bars = bar_set.bars if bar_set else ()
    legs = hindsight_legs(bars) if bars else []
    triggers = causal_triggers(bars) if bars else []
    top = sorted(legs, key=lambda leg: abs(leg.move), reverse=True)[:top_legs]
    results = list(resolver(top)) if (resolver is not None and top) else []
    judged = []
    for change in previous_changes:
        started = _bump_or(conn, change)
        since = _read(failed, "shadow_prediction", lambda c=change, st=started: _rows_since(conn, c.strategy, st, day), [])
        judged.append((change, judge_change(drop_degraded(since, exclusion), started)))
    blocked = [src for src in DAY_WIDE_SOURCES if src in failed]
    if blocked:
        quality = dataclasses.replace(quality, degraded=True, reasons=(
            f"{', '.join(blocked)} could not be read, so the day's counts cannot be trusted", *quality.reasons))
    lines = list(notes)
    for name, why in failed.items():
        lines.append(f"{name} could not be read ({why})")
    hypotheses = hypothesis_lines(samples, funnels, streams, quality, settings=settings)
    if not quality.degraded:
        for strategy, sources in STRATEGY_SOURCES.items():
            bad = [src for src in sources if src in failed]
            if bad:
                hypotheses = [h for h in hypotheses if h.strategy != strategy]
                lines.append(f"[{strategy}]: no tuning line: {', '.join(bad)} could not be read")
    if bar_set is not None and bar_set.unmatched:
        lines.append(f"{bar_set.unmatched} final bar line(s) named no readable version and were left out")
    return DayReview(
        day=day, generated_at=now, open_rows=sum(1 for r in rows if not r.resolved), quality=quality,
        coverage=coverage, levels=levels,
        cycles_with_r9=len({r.as_of for r in usable_rejections if r.rule_code == "R9"}),
        cycles_ingest_slow=len({r.as_of for r in usable_rejections if r.rule_code == "INGEST_SLOW"}),
        cycles_with_r9_all=len({r.as_of for r in rejections if r.rule_code == "R9"}),
        cycles_ingest_slow_all=len({r.as_of for r in rejections if r.rule_code == "INGEST_SLOW"}),
        failed_reads=failed, funnels=funnels, streams=streams, paper_closed=paper, legs=top,
        triggers=triggers, results=results, market_wide=market_wide_risk(usable_rejections),
        hypotheses=hypotheses, changes=list(previous_changes), judged_changes=judged,
        samples=samples, settings_note=settings_note, trades_by_kind=trades_by_kind,
        bar_source=bar_set.source if bar_set else None, notes=lines,
        what_if_silence=what_if_silence_lines(funnels, streams, log_facts), mirror=mirror_lines(log_facts),
        desk_also=desk_also_lines(desk_also, rows_written=sum(
            1 for r in rows if r.signal in DESK_BELOW_BAR_SIGNALS)),
        desk_silence=desk_silence_lines(desk_silence),
        big_moves=big_move_lines(big_moves, None if big_coverage is False else big_coverage,
                                 coverage_unread=big_coverage is False),
        postmortem=postmortem_gap_lines(paper, unreadable="trade_postmortem" in failed),
        excursions=excursion_lines(conn, day, round_trips, settings),
        cancels=cancel_lines(entry_orders),
        entry_context=entry_context_lines(entry_orders, bars=bars),
        entry_records=(None if entry_orders is None else
                       {o["order_id"]: o["entry_record"] for o in entry_orders if o.get("entry_record") is not None}),
        gradient=what_if_gradient_lines(
            [r for r in by_strategy.get("opening_drive", []) if kind_of_row(r) == "what_if"],
            [r for r in drop_degraded(history, [*exclusion, *prior_windows])
             if strategy_of_row(r) == "opening_drive" and kind_of_row(r) == "what_if"],
            move_features, day),
        spreads=spread_lines(fill_spreads, day, long_term_order_ids(round_trips)),
        break_even=break_even_lines(round_trips, day),
        stop_hold=stop_hold_lines(round_trips, None if "rejection" in failed else rejections, day),
        kill3=tuple(kill3_lines(round_trips, day, version=read_kill3_version(conn))),
        day_rows=tuple(rows), macd_bars=tuple(usable_bars))


def _bump_or(conn: sqlite3.Connection, change: Change) -> dt.datetime:
    """When a change's window starts: the strategy's parameter-version bump for a tunable key,
    otherwise the change time the review recorded. The later of the two is never taken: a recorded
    change time is the operator's own."""
    from tbot.learning.tier_promotion import TUNABLE_KEYS, current_parameter_version

    if change.key in TUNABLE_KEYS.get(change.strategy, ()):
        try:
            _, started = current_parameter_version(conn, change.strategy)
        except sqlite3.Error:
            started = None
        if started is not None:
            return started
    return change.changed_at


def _version_bumps(conn: sqlite3.Connection) -> dict[str, dt.datetime | None]:
    """Each shadow strategy's current parameter-version start: its trades are judged from there. Raises
    ``sqlite3.Error`` when the table cannot be read."""
    from tbot.learning.tier_promotion import current_parameter_version

    return {strategy: current_parameter_version(conn, strategy)[1] for strategy in SHADOW_STRATEGIES}


def default_settings() -> tuple[dict[str, Any], str]:
    """The code defaults, when the bot's settings cache was not read. The line then names a value from
    the default, and the report says so."""
    from tbot.config import DEFAULTS

    return dict(DEFAULTS), "settings: the code defaults (the settings cache was not read)"


def load_effective_settings(data_dir: str | Path) -> tuple[dict[str, Any], str]:
    """The values the bot runs on, as far as a read can know: the code defaults under the settings table's
    last-known-good local cache (``<data_dir>/config_cache.json``), the way ``app.build`` composes them. The
    Postgres mirror is never contacted, the cache is never written and no environment override is read (a
    ``TBOT_*`` line is not seen). Unreadable means the defaults, said in the note."""
    from tbot.config import DEFAULTS
    from tbot.storage.config_table import ConfigTable

    cfg = dict(DEFAULTS)
    cache = Path(data_dir) / "config_cache.json"
    try:
        accepted = ConfigTable(mirror=None, cache_path=cache).load(cfg)
    except Exception as exc:                            # an unreadable cache is the defaults, said so
        return cfg, f"settings: the code defaults (the settings cache could not be read: {type(exc).__name__})"
    cfg.update(accepted)
    return cfg, (f"settings: the code defaults under {len(accepted)} row(s) of the local settings cache; the "
                 "Postgres mirror and any TBOT_* environment line were not read")


def _rows_since(conn: sqlite3.Connection, strategy: str, started_at: dt.datetime,
                day: dt.date) -> list[PredictionRow]:
    """The strategy's own prediction rows from the Eastern date of ``started_at`` through ``day``. A
    change is judged over every session since it, not only today's. Raises ``sqlite3.Error``."""
    tags = _tags(strategy)
    rows = load_shadow_predictions(conn, start=started_at.astimezone(ET).date(), end=day)
    return [r for r in rows if r.signal in tags]


def _tags(strategy: str) -> tuple[str, ...]:
    from tbot.learning.tier_promotion import STRATEGY_TAGS

    return STRATEGY_TAGS[strategy]


# ---------------------------------------------------------------------------- the markdown


def _money(value: float | None) -> str:
    return "unknown" if value is None else f"{'-' if value < 0 else ''}${abs(value):,.2f}"


def _se_cell(summary: pnl.PnlSummary | None) -> str:
    """The SE beside a stream's net (MONEY-FIGURES): the mean of one window and the SE of that mean, or why a day's windows have
    none. The net beside it is a sum, so the cell says which figure the SE belongs to. Never a bare net."""
    if summary is None:
        return "SE not computed"
    if summary.n == 0:
        return "no window"
    mean = f"mean {_money(summary.mean)} a {summary.unit}"
    if summary.se is None:
        return f"{mean}, SE n/a: {(summary.se_why or '').split(':')[0]}"
    return f"{mean}, SE {_money(summary.se)}"


def _stage_line(f: Funnel) -> str:
    if not f.stages:
        return "no cycles recorded"
    parts = [f"{name} {n}" for name, n in sorted(f.stages.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "; ".join(parts)


def render_markdown(review: DayReview) -> str:
    """The report. A shadow strategy's sample carries a noise label whatever its size; a degraded day
    carries facts and no tuning line."""
    gen = review.generated_at.astimezone(ET)
    out: list[str] = []
    w = out.append
    w(f"# End-of-day review, {review.day:%a %d %b %Y}")
    w("")
    w(f"Generated {gen:%H:%M} ET, {review.open_rows} rows still open (rows from the last hour resolve "
      "after the close, so an early run is not final). Read-only: no value was set and no row written.")
    w("")
    w("## 1. Data quality first")
    w("")
    w(f"- Coverage: {Coverage.describe(review.coverage)}.")
    lv = ", ".join(f"{k} {v:.0f} min" for k, v in sorted(review.levels.items())) or "no capability events read"
    w(f"- Capability level in the session: {lv} (L3 is the normal level here).")
    if "rejection" in review.failed_reads:
        w("- Cycles with an R9 (quote too old) row and cycles over the ingest budget: could not be read.")
    else:
        w(f"- Cycles with an R9 (quote too old) row: {review.cycles_with_r9} in the usable part "
          f"({review.cycles_with_r9_all} in the whole session); cycles over the ingest budget: "
          f"{review.cycles_ingest_slow} in the usable part ({review.cycles_ingest_slow_all} in the whole session).")
    for name, why in review.failed_reads.items():
        w(f"- **Could not be read: `{name}`** ({why}). Nothing that rests on it is shown as zero.")
    for line in review.mirror:
        w(f"- {line}" if not line.startswith("  ") else line)
    q = review.quality
    pct = f"{q.usable_minutes / q.session_minutes:.0%}" if q.session_minutes else "unknown"
    w(f"- Left out of every count below (rows, cycles, samples and the funnel: those decided or graded in the "
      f"excluded minutes): {q.excluded_text}. Usable: {q.usable_minutes} of {q.session_minutes} "
      f"minutes ({pct}).")
    if q.degraded:
        w(f"- **FACTS ONLY: no tuning line is written.** {'; '.join(q.reasons)}.")
    else:
        w(f"- Tuning lines are written: at least {USABLE_MINUTES_FLOOR:.0%} of the session is usable. The "
          "excluded minutes stay out of every count (CLAUDE.md section 5: periods when the system was degraded "
          "are excluded).")
    for note in review.notes:
        w(f"- Note: {note}")
    if review.invariants:
        w("")
        w("## 1b. Invariants (INV-01, INV-03, INV-04: record only, judged from the ledger after the close)")
        w("")
        for line in review.invariants:
            w(line if line.startswith("  ") else f"- {line}")
    w("")
    w("## 2. What each strategy did")
    w("")
    w("Independent count = non-overlapping hold windows (`independent_rows`). A raw sum of overlapping "
      "rows overstates and is shown only as such. A shadow strategy's day is used whatever the number of "
      "trades and carries a noise label (the operator, 18 Nov 2026: no 30-trade limit for shadow). Paper "
      f"(`long_term`) keeps the 30-trade floor word \"{INSUFFICIENT}\".")
    w("")
    if "trade_postmortem" in review.failed_reads:
        w("Paper: the closed trades could not be read (`trade_postmortem`), so no figure is shown for them.")
    elif review.paper_closed:
        kept = paper_windows(review.paper_closed)
        w("Paper (real orders, after fees, from the post-mortem record): "
          f"{_lots(len(review.paper_closed))} and {len(kept)} independent hold window"
          f"{'' if len(kept) == 1 else 's'} ({floor_word(len(kept), 1)}; a lot counts as independent only when "
          "its hold does not overlap the previous kept lot's).")
        for row in review.paper_closed:
            w(f"- {row.get('strategy') or 'unattributed'} {row.get('occ_symbol')}: net {_money(row.get('net'))} "
              f"after fees ({row.get('status')})")
    else:
        w("Paper: no closed real trade today.")
    for line in review.postmortem:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.excursions:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.cancels:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.entry_context:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.gradient:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.spreads:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.break_even:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.stop_hold:
        w(line if line.startswith("  ") else f"- {line}")
    for line in review.kill3:
        w(line if line.startswith("  ") else f"- {line}")
    w("")
    w("| Strategy | Kind | Stream | Rows | Contracts | Independent n | Wins | Net before fees (independent) | Raw net before fees (overlapping, overstates) | Unknown | Open | Left out (excluded window) | Sample |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for s in review.streams:
        w(f"| {s.strategy} | {s.kind} | {s.label} | {s.rows} | {s.contracts} | {s.independent_n} | "
          f"{s.independent_wins} | {_money(s.independent_net)} ({_se_cell(s.summary)}) | {_money(s.raw_net)} over {s.graded} graded "
          f"({s.raw_wins} W, {s.raw_losses} L) | {s.unknown} | {s.open} | {s.excluded_degraded} | {s.sample_note} |")
    if not review.streams:
        w("| none | | | 0 | | | | | | | | | |")
    w("")
    w("**Trades by kind** (the dashboard's Trades view, one builder for page and file):")
    for line in review.trades_by_kind:
        w(line)
    w("")
    w(TRADES_VIEW_NOTE)
    w("")
    w("## 3. Why it did not trade (the funnel)")
    w("")
    w("The first stage that stopped each cycle, in the code's order. Cycles are those in the usable part of the "
      f"session with at least one `rejection` row. A note of exactly {LEGACY_CLIP_LIMIT} (older ledgers) or {CLIP_LIMIT} "
      f"characters may have lost its end and is \"{UNKNOWN_CLIPPED}\" "
      "and is not guessed at. A rule is the sole blocker only when no other rule failed with it.")
    w("")
    for strategy in STRATEGIES:
        f = review.funnels[strategy]
        w(f"**{strategy}**: {f.cycles} cycles. Stages: {_stage_line(f)}. Read from the note: {f.read}; "
          f"not readable: {f.not_read}.")
        if f.desk_views:
            w(f"  - Desk readings: {', '.join(f'{k} {n}' for k, n in sorted(f.desk_views.items()))}.")
        if f.refusing:
            sole = ", ".join(f"{k} {n}" for k, n in sorted(f.sole.items())) or "none"
            anyr = ", ".join(f"{k} {n}" for k, n in sorted(f.refusing.items()))
            w(f"  - Risk rules, from {f.prediction_rows} prediction rows: failed {anyr}; sole blocker: {sole}.")
        w("")
    for line in review.what_if_silence:
        w(line)
    if review.what_if_silence:
        w("")
    for line in review.desk_also:
        w(line)
    if review.desk_also:
        w("")
    for line in review.desk_silence:
        w(line)
    if review.desk_silence:
        w("")
    for line in review.big_moves:
        w(line)
    if review.big_moves:
        w("")
    anyr, sole = review.market_wide
    w("Risk-rule rows with no strategy recorded (the `rejection` table has no strategy column): "
      f"failed {', '.join(f'{k} {n}' for k, n in sorted(anyr.items())) or 'none'}; sole blocker per "
      f"contract and cycle: {', '.join(f'{k} {n}' for k, n in sorted(sole.items())) or 'none'}.")
    w("")
    w("## 4. Opportunities in the day's data")
    w("")
    w(f"Bar source: {review.bar_source or 'no bars read'} (one source, final bars only).")
    w("")
    w("### 4a. Causal triggers (bars through minute t only; only these can become a rule)")
    w("")
    kinds = Counter(t.kind for t in review.triggers)
    w("Counts: " + (", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none") + ".")
    for t in review.triggers[:12]:
        w(f"- {t.at.astimezone(ET):%H:%M} ET {t.kind} {t.direction} at {t.close:.2f} ({t.detail})")
    w("")
    w("### 4b. Hindsight legs (a ceiling on what existed: NOT A RULE)")
    w("")
    w("The pivots of a zig-zag are known only afterwards. Contract = an approximate re-pick from ONE "
      "recorded book snapshot (not the bot's picker); P&L = bid at the leg's end minus ask at entry, times 100, "
      "before fees. A hindsight upper bound.")
    w("")
    w("| Leg (ET) | Move | Label | Pick | Ask | P&L at leg end | Note |")
    w("|---|---|---|---|---|---|---|")
    for leg in review.legs:
        mine = [r for r in review.results if r.leg is leg]
        if not mine:
            w(f"| {leg.start.astimezone(ET):%H:%M}-{leg.end.astimezone(ET):%H:%M} | {leg.move:+.2%} | "
              f"{leg.label} | not picked | | | no book read |")
        for r in mine:
            w(f"| {leg.start.astimezone(ET):%H:%M}-{leg.end.astimezone(ET):%H:%M} | {leg.move:+.2%} | "
              f"{leg.label} | {r.kind}: {r.pick.occ_symbol if r.pick else 'none'} | "
              f"{('$' + format(r.pick.ask, '.2f')) if r.pick else ''} | {_money(r.pnl)} | {r.note} |")
    w("")
    w("## 5. Tuning lines for tomorrow (one per shadow strategy, every day, code arithmetic, no model)")
    w("")
    w(f"- {review.settings_note}")
    if review.quality.degraded:
        w("- None: under half of the session is usable, so this day gives facts only. An outage is not a "
          "market condition.")
    for i, h in enumerate(review.hypotheses, 1):
        w(f"{i}. {Hypothesis.line(h)}")
    w("")
    w("Rules of this step: shadow settings only (never a `long_term_*` key, a risk rule, "
      "`learning_act_threshold`, `chart_cap`, a prod-pinned or never-loosened key); one line and one change per "
      f"strategy per evening; a step is {GRID_FRACTION:.0%} of the key's BOUNDS range, from the value the bot runs on; "
      "each change is judged only on trades after its version bump; a shadow strategy is NEVER switched off by "
      "this review (the operator, 21 Nov 2026, 19:44:20 ET: \"Not stopping it.\"): three losing sessions in a row give "
      "a step aimed at the losses. The operator (18 Nov 2026): \"it have to do it daily with "
      "what it got\", so no trade count blocks a line; the noise label says how much to trust it. Degraded "
      "windows are left out of the sample and each line says how much; only a day with under half of its minutes "
      "usable gives facts only.")
    w("")
    w("### Paper (needs your word)")
    w("")
    for line in paper_lines(review.paper_closed, review.funnels.get("long_term"),
                            unreadable="trade_postmortem" in review.failed_reads):
        w(f"- {line}")
    w("")
    w("### Earlier changes, judged on trades after each")
    w("")
    if not review.judged_changes:
        w("No change was recorded in an earlier report.")
    for change, info in review.judged_changes:
        w(f"- {change.strategy} `{change.key}` changed {change.changed_at.astimezone(ET):%d %b %H:%M} ET: "
          f"{sample_text(info['independent_n'], info['wins'], info['net'], info['sessions'])}. "
          f"Retire rule: {change.retire_rule}")
    w("")
    w("## 6. Changes record (read by the next review)")
    w("")
    w(render_changes(review.changes))
    w("")
    w("Not claimed: any edge. A what-if loss is a check on a hypothesis, not a measurement of a strategy.")
    w("")
    return "\n".join(out)


# ---------------------------------------------------------------------------- reading the book

_BOOK_DIR = "option_book"


def book_snapshot_index(root: str | Path, day: dt.date) -> list[tuple[dt.datetime, str]]:
    """``(taken_at, snapshot_key)`` of every snapshot recorded for ``day``, oldest first. Reads three
    columns of each file; nothing else leaves the disk."""
    import pyarrow.parquet as pq

    directory = Path(root) / _BOOK_DIR / f"date={day.isoformat()}"
    seen: dict[str, dt.datetime] = {}
    if not directory.is_dir():
        return []
    for path in sorted(directory.glob("*.parquet")):
        try:
            table = pq.read_table(path, columns=["snapshot_key", "snapshot_ts"])
        except Exception:                                # an unreadable file is skipped, not fatal
            continue
        for key, ts in zip(table.column("snapshot_key").to_pylist(), table.column("snapshot_ts").to_pylist(),
                           strict=False):
            if key is not None and ts is not None:
                seen[key] = ts if ts.tzinfo else ts.replace(tzinfo=dt.UTC)
    return sorted((ts, key) for key, ts in seen.items())


def load_snapshots(root: str | Path, day: dt.date, keys: Sequence[str]) -> dict[str, Any]:
    """The named snapshots, each one source. A snapshot that mixes sources is refused whole."""
    import pyarrow.parquet as pq

    from tbot.research.option_book_replay import BOOK_COLUMNS, SCHEMA, _newer, _snapshots_from

    directory = Path(root) / _BOOK_DIR / f"date={day.isoformat()}"
    rows: dict[tuple[str, str], tuple[Any, dict[str, Any]]] = {}
    for path in sorted(directory.glob("*.parquet")) if directory.is_dir() else []:
        try:
            table = pq.read_table(path, schema=SCHEMA, columns=list(BOOK_COLUMNS),
                                  filters=[("snapshot_key", "in", list(keys))])
        except Exception:
            continue
        data = table.to_pydict()
        for i in range(table.num_rows):
            row = {name: data[name][i] for name in BOOK_COLUMNS}
            natural = (row["snapshot_key"], row["occ_symbol"])
            previous = rows.get(natural)
            if previous is None or _newer(row["recorded_at"], previous[0]):   # the newest copy, as read_book keeps
                rows[natural] = (row["recorded_at"], row)
    return {snap.snapshot_key: snap for snap in _snapshots_from(rows.values(), day)}


def opportunity_results(legs: Sequence[Leg], index: Sequence[tuple[dt.datetime, str]],
                        loader: Callable[[Sequence[str]], Mapping[str, Any]],
                        *, entry_delay_min: int = 4) -> list[LegResult]:
    """For each leg and each pick kind: the entry snapshot is the first one four minutes into the leg,
    the exit snapshot the first one at its end; both are loaded by key and nothing else is read."""
    wanted: list[tuple[Leg, tuple[dt.datetime, str] | None, tuple[dt.datetime, str] | None]] = []
    keys: list[str] = []
    for leg in legs:
        ent = first_at_or_after(index, leg.start + dt.timedelta(minutes=entry_delay_min))
        ext = first_at_or_after(index, leg.end)
        wanted.append((leg, ent, ext))
        keys.extend(k for _, k in (x for x in (ent, ext) if x is not None))
    snaps = loader(sorted(set(keys))) if keys else {}
    out: list[LegResult] = []
    for leg, ent, ext in wanted:
        for kind in ("short", "long_term"):
            out.append(leg_result(leg, kind, snaps.get(ent[1]) if ent else None,
                                  snaps.get(ext[1]) if ext else None))
    return out
