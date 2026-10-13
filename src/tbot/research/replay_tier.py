"""The replay tier: grade many pre-registered hypotheses at once, on recorded bars.

**An offline research tool, off the trading path.** It reads CSV minute bars of
the underlying from a directory the operator names, a registry of hypotheses the
operator wrote down first, and an append-only log of when each was registered. It
opens no socket, reads no credential, calls no model, touches no ledger, prices no
option and places, previews and cancels nothing. Nothing the trading loop imports
imports it (``test_nothing_in_the_trading_path_imports_the_replay_tier``), and it
imports nothing that can place an order
(``test_the_replay_tier_imports_nothing_that_can_place_an_order``).

**Why it exists.** The live bot learns one independent window per session, so its
30-window floor takes about 30 sessions per hypothesis. Recorded data can grade
many hypotheses at once, but only if the grading cannot flatter them. This is the
one reusable harness, so a study is a registry and a command and not an ad-hoc
script. It is a *separate tier*: ``tier = "replay_underlying"`` travels with every
row, and nothing here is ever blended with a live lesson.

**What it is not.** It is a MODELLED-fill replay of the *underlying*. No option was
priced, so no dollar figure it prints is an option P&L (there is none); results are
basis points of the underlying's price, net of a stated round-trip cost. A hypothesis
that survives is a candidate for a *shadow arm* that the live bot would then grade
on real option quotes, and nothing stronger.

Conventions, each paid for elsewhere in this repository
-------------------------------------------------------

* **Register first** (``register`` then ``grade``). A hypothesis is a plain JSON
  object. Its name and the sha256 of its canonical JSON (together with the registry's
  hold-out cutoff and cost, so moving either after the fact is a different
  hypothesis) must already be in the registry log with a timezone-aware timestamp
  *before* the first bar is read. Grading refuses the whole run otherwise, before
  any file is opened. One refused hypothesis refuses the run: grading the others
  would silently shrink the family.
* **Time.** ``at_minute`` is the wall-clock minute, Eastern, at which the signal is
  *known*, the repository's own reading of "09:31" (``opening_drive``: "the first
  final one-minute bar (09:30) closes at 09:31:00"). The signal is a function of the
  closes of the bars that started *before* it, the fill is the **open of the bar that
  starts at that minute**, and a fixed hold of ``n`` minutes exits at the open of the
  bar that starts ``n`` minutes later. A bar's ``ts_utc`` is the START of its minute
  (Databento's ``ts_event``). The market date is Eastern (``market_date``); minutes are
  counted from the calendar's own session open as instants, never as wall-clock
  differences, so a DST weekend cannot shift a session by an hour.
* **Pessimistic by construction.** Exits that watch a price (take-profit, profit
  lock) look at CLOSES only: a bar's high touching a target is not a fill. The
  decision is on a close and the fill is on the next open. The session-end flatten
  always wins, at the last bar's close. A stated round-trip cost is charged.
* **Unknown is not zero.** A minute with no print repeats the last print and is
  counted (at most ten percent of a session, the event study's own limit); the
  opening minute must be a real print. A session that cannot be read is skipped and
  counted with its reason. Two bars for one minute that disagree skip the session. A
  window whose signal bar, fill bar or exit bar (or, for an exit that watches a
  price, any bar it watched) was a carried minute is flagged and counted per row
  (``windows_on_carried_minutes``): its price is the last real print, stated and
  never zero, but it was not observed at that minute.
* **One observation per session per hypothesis**: the first signal of the day. A
  cluster of same-day signals is ONE window. Holds never cross a close, so windows
  of different sessions cannot overlap and are independent by construction.
* **Floors.** Below 30 independent windows over 15 sessions the row is
  ``INSUFFICIENT`` and carries no mean, no t and no interval, so there is nothing to
  misread as a finding. The floors are ``tbot.learning.evidence.MIN_INDEPENDENT`` and
  ``tbot.research.readiness.MIN_TRADING_DAYS``, imported, never retyped.
* **Multiplicity.** ``K`` is the number of distinct hypotheses ever written to the
  log (an edited hypothesis is a new one; a registered hypothesis not graded in this
  run stays in the family at a p of 1, the event study's own convention). A
  hypothesis clears the Holm-adjusted two-sided Student-t p below 0.05 for that
  ``K``, never the unadjusted t. The Bonferroni bar is printed with every row.
* **Split.** Windows before the registry's ``holdout_cutoff`` are TRAIN, from the
  cutoff HOLD-OUT. The bar applies to TRAIN. A pass also needs the hold-out to clear
  the SAME floor (30 windows over 15 sessions: below it the hold-out is printed as
  ``INSUFFICIENT`` with no number, and a train result that cannot be confirmed is
  ``INSUFFICIENT`` too), the same sign, and at least half the size. A train mean at or
  below zero net of cost is never a candidate, however significant.
* **Verdicts** are three and only three: ``INSUFFICIENT``, ``NO DIFFERENCE SHOWN``,
  ``CANDIDATE FOR A SHADOW ARM``. Refusing to conclude is a valid outcome.

**What the registry log does, and what it does NOT prevent.** It is a plain JSONL file
this tool only appends to. It *does*: refuse to grade a hypothesis that is not in it
under its exact name and content (so an edit after registering is a new hypothesis and
raises K), refuse a registration stamped at or after the run's start, refuse a naive
stamp, a torn line and a duplicated JSON key, and refuse before a single bar is read.
It does *not*: stop anyone editing, deleting or appending lines (no chain, no signature,
no lock), so deleting a line shrinks K and a hand-appended line with an old stamp passes;
stop a fresh ``--registry-log`` (or a registry copied to another directory, whose
default log sits beside it) from resetting K; make register-then-grade anything but
immediate (the ordering is proven against this tool's own clock, to the millisecond,
and not against anyone having looked at the same bars with another tool first); or
record a run, so re-running edited hypotheses until one passes costs only K, and only
inside one log. Every run reads the hold-out. The tool proves what it can prove about
ordering and multiplicity; honesty about the rest is the operator's.

**What was reused and why.** ``market_date`` (Eastern date), ``session_for`` (the
exchange calendar, never a hard-coded list), ``MIN_INDEPENDENT`` and
``MIN_TRADING_DAYS`` (the floors) and ``holm_adjust`` (one Holm in this repository
that this module does not copy). Not reused: the two sibling shadow studies' session
bootstrap and Holm import ``tbot.broker`` transitively, which the isolation guard
forbids here, and one of them takes its p-value from scipy; the bootstrap and
the Student-t tail below are small, stdlib plus numpy, and are pinned against scipy
by test.

**The four things (CLAUDE.md).** *Writer*: the operator, by hand, ``--register`` then
a grading run; the bar CSVs are the operator's. *Reader*: a person reads the printed
table and the JSON; no dashboard and no endpoint reads it, by design. *Across a
restart*: nothing is held in memory; the registry log is the state and is
append-only, the result is recomputable from the registry, the log and the bars.
*Venue*: none; no venue is touched, and every row says it is the underlying.

Run it::

    python -m tbot.research.replay_tier --register --registry FILE [--registry-log FILE]
    python -m tbot.research.replay_tier --registry FILE --bars-dir DIR --out FILE \
        [--registry-log FILE] [--bar-source NAME]

``scripts/replay_tier.py`` runs the same ``main`` and is the operator entry the
dead-symbol guard counts as this module's caller.

Exit codes: 0 graded; 2 refused (an unregistered hypothesis, a malformed registry,
log or bar file); 3 refused because the market is open (CPU belongs to the live bot).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any

import numpy as np

from tbot.compute.timeto import market_date
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.market_calendar import session_for
from tbot.research.event_study import holm_adjust
from tbot.research.readiness import MIN_TRADING_DAYS

__all__ = [
    "ALPHA",
    "BOOTSTRAP_DRAWS",
    "BOOTSTRAP_SEED",
    "CANDIDATE",
    "ENTRY_RULES",
    "EXIT_RULES",
    "FLOOR_DAYS",
    "FLOOR_WINDOWS",
    "HOLDOUT_FLOOR_DAYS",
    "HOLDOUT_FLOOR_WINDOWS",
    "INSUFFICIENT",
    "MAX_WINDOWS_PER_SESSION",
    "NO_DIFFERENCE",
    "STATEMENT",
    "TIER",
    "BarFileError",
    "BarLoad",
    "Hypothesis",
    "NaiveTimestampError",
    "NotRegisteredError",
    "Registry",
    "RegistryError",
    "RegistryLog",
    "RegistryLogError",
    "ReplayTierError",
    "SessionBars",
    "Window",
    "bootstrap_interval",
    "grade",
    "load_bars_dir",
    "load_registry",
    "main",
    "read_registry_log",
    "register",
    "render_table",
    "student_t_abs_bar",
    "student_t_two_sided_p",
    "windows_for_session",
]

TIER = "replay_underlying"
SCHEMA = 1

FLOOR_WINDOWS = MIN_INDEPENDENT
"""Independent windows below which a row is INSUFFICIENT (30)."""
FLOOR_DAYS = MIN_TRADING_DAYS
"""Distinct sessions below which a row is INSUFFICIENT (15)."""
HOLDOUT_FLOOR_WINDOWS = FLOOR_WINDOWS
"""The hold-out clears the SAME floor: a statistic below it is insufficient, never a number."""
HOLDOUT_FLOOR_DAYS = FLOOR_DAYS
HOLDOUT_MIN_RATIO = 0.5
"""A hold-out must show at least this share of the train effect, same sign."""
ALPHA = 0.05
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20261013
BOOTSTRAP_LEVEL = 0.95
MAX_WINDOWS_PER_SESSION = 1
"""One observation per session per hypothesis: the first signal of the day."""
CARRY_LIMIT = 0.10
"""The most of a session's minutes that may repeat the last print (the event study's)."""

MOVE_EPS = 1e-9
"""Absorbs binary rounding where a move sits exactly on a threshold."""
THRESHOLD_PCT_BOUNDS = (0.01, 20.0)
"""A percent. 0.30 means 0.30 percent; 0.003 is a fraction written by mistake."""
_BP = 1e4

INSUFFICIENT = "INSUFFICIENT"
NO_DIFFERENCE = "NO DIFFERENCE SHOWN"
CANDIDATE = "CANDIDATE FOR A SHADOW ARM"
VERDICTS = (INSUFFICIENT, NO_DIFFERENCE, CANDIDATE)

STATEMENT = (
    "MODELLED-fill replay of the underlying's one-minute bars: the signal is read on a "
    "bar's close, the fill is the next bar's open, and a stated round-trip cost is "
    "charged. No option was priced, so no dollar figure here is an option P&L; every "
    "number is basis points of the underlying's price."
)

# Why a session is not graded. Each unreadable session gets exactly one, the first that applies.
SKIP_NOT_A_TRADING_DAY = "not_a_trading_day"
SKIP_NO_REGULAR_BARS = "no_regular_session_bars"
SKIP_CONFLICTING = "conflicting_duplicate_bars"
SKIP_NO_OPEN_PRINT = "no_opening_print"
SKIP_TOO_MANY_MISSING = "too_many_missing_minutes"

_ENTRY_CLOCK_MIN = 9 * 60 + 31
_ENTRY_CLOCK_MAX = 15 * 60 + 59
_IN_SESSION_GRACE_MIN = 5


# --------------------------------------------------------------------------- errors
class ReplayTierError(ValueError):
    """Anything this tool refuses on purpose. Never swallowed, never defaulted."""


class RegistryError(ReplayTierError):
    """The registry file is not a valid, closed-set registry."""


class RegistryLogError(ReplayTierError):
    """The registration log cannot be read as written. K would be understated."""


class NotRegisteredError(ReplayTierError):
    """A hypothesis was not registered strictly before the evaluation began."""


class BarFileError(ReplayTierError):
    """A bar file cannot be read as written."""


class NaiveTimestampError(BarFileError):
    """A timestamp without a zone. An error, never a default to UTC."""


# --------------------------------------------------------------------------- entry rules
# A rule is a pure function of the session's open and of the CLOSES of the bars that
# started before the minute the signal is known: ``closes`` ends at the signal bar and
# the driver slices it, so a rule has no way to read a later bar. It returns +1 (the
# move was up), -1 (down) or 0 (no signal). The trade side is the rule's answer.
EntryRule = Callable[[float, np.ndarray, float], int]


def _move_pct(open0: float, close: float) -> float:
    return (close / open0 - 1.0) * 100.0


def _moved(move_pct: float, threshold_pct: float) -> bool:
    return abs(move_pct) + MOVE_EPS >= threshold_pct


def _sign(x: float) -> int:
    return 1 if x > 0 else -1 if x < 0 else 0


def follow_move(open0: float, closes: np.ndarray, threshold_pct: float) -> int:
    """Go WITH the move from the open when it has reached ``threshold_pct``."""
    move = _move_pct(open0, float(closes[-1]))
    return _sign(move) if _moved(move, threshold_pct) else 0


def fade_move(open0: float, closes: np.ndarray, threshold_pct: float) -> int:
    """Go AGAINST the move from the open when it has reached ``threshold_pct``."""
    return -follow_move(open0, closes, threshold_pct)


def follow_after_quiet(open0: float, closes: np.ndarray, threshold_pct: float) -> int:
    """Go WITH the move from the open, but only if the whole morning stayed quiet.

    Quiet means no close from the open to the signal bar has reached
    ``threshold_pct`` from the open: the move is below the bound now AND has been
    below it throughout. A zero move has no direction and no signal.
    """
    moves = (closes / open0 - 1.0) * 100.0
    if bool(np.any(np.abs(moves) + MOVE_EPS >= threshold_pct)):
        return 0
    return _sign(float(moves[-1]))


ENTRY_RULES: Mapping[str, EntryRule] = {
    "follow_move": follow_move,
    "fade_move": fade_move,
    "follow_after_quiet": follow_after_quiet,
}
"""The closed set. Adding a rule here is a code change with a test, never a registry key."""

_ENTRY_KEYS: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "follow_move": (("threshold", "at_minute"), ("until_minute",)),
    "fade_move": (("threshold", "at_minute"), ("until_minute",)),
    "follow_after_quiet": (("threshold", "at_minute"), ("until_minute",)),
}

EXIT_RULES = ("fixed_minutes", "take_profit_bp", "profit_lock")
_EXIT_KEYS: Mapping[str, tuple[str, ...]] = {
    "fixed_minutes": ("n",),
    "take_profit_bp": ("x",),
    "profit_lock": ("arm", "drag"),
}
DIRECTIONS = ("long", "short", "both")


# --------------------------------------------------------------------------- the registry
@dataclass(frozen=True, slots=True)
class Hypothesis:
    name: str
    entry: Mapping[str, Any]
    exit: Mapping[str, Any]
    direction: str
    sha256: str
    """sha256 of the canonical JSON of what is registered: see :func:`_registered_object`."""
    note: str = ""


@dataclass(frozen=True, slots=True)
class Registry:
    hypotheses: tuple[Hypothesis, ...]
    holdout_cutoff: dt.date
    round_trip_cost_bp: float
    example: bool
    note: str
    file_name: str
    file_sha256: str


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False)


def _registered_object(name: str, entry: Mapping[str, Any], exit_: Mapping[str, Any],
                       direction: str, cutoff: dt.date, cost_bp: float) -> dict[str, Any]:
    """Everything that decides a result, so that changing any of it is a new hypothesis."""
    return {"name": name, "entry": dict(entry), "exit": dict(exit_), "direction": direction,
            "holdout_cutoff": cutoff.isoformat(), "round_trip_cost_bp": cost_bp}


def _digest(obj: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical(obj).encode("ascii")).hexdigest()


def _reject_constant(token: str) -> Any:
    raise RegistryError(f"{token} is not valid JSON in a registry")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A key written twice would keep only the last value: refuse rather than choose."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise RegistryError(f"the key {key!r} is written twice in one object")
        out[key] = value
    return out


def _number(value: Any, where: str, *, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RegistryError(f"{where} must be a number, got {value!r}")
    x = float(value)
    if not math.isfinite(x) or not lo <= x <= hi:
        raise RegistryError(f"{where} must be between {lo} and {hi}, got {value!r}")
    return x


def _clock_label(value: Any, where: str) -> str:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise RegistryError(f"{where} must be an Eastern wall-clock 'HH:MM', got {value!r}")
    try:
        hh, mm = int(value[:2]), int(value[3:])
    except ValueError as exc:
        raise RegistryError(f"{where} must be an Eastern wall-clock 'HH:MM', got {value!r}") from exc
    minute = hh * 60 + mm
    if not (0 <= hh <= 23 and 0 <= mm <= 59) or not _ENTRY_CLOCK_MIN <= minute <= _ENTRY_CLOCK_MAX:
        raise RegistryError(
            f"{where} must fall between 09:31 (the first closed bar) and 15:59, got {value!r}")
    return value


def _label_minute(label: str) -> int:
    return int(label[:2]) * 60 + int(label[3:])


def _parse_entry(raw: Any, who: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise RegistryError(f"{who}: entry must be an object")
    rule = raw.get("rule")
    if not isinstance(rule, str) or rule not in ENTRY_RULES:
        raise RegistryError(
            f"{who}: entry.rule {rule!r} is not in the closed set {sorted(ENTRY_RULES)}")
    required, optional = _ENTRY_KEYS[rule]
    unknown = set(raw) - {"rule", *required, *optional}
    if unknown:
        raise RegistryError(f"{who}: unknown entry key(s) {sorted(unknown)}")
    missing = [k for k in required if k not in raw]
    if missing:
        raise RegistryError(f"{who}: entry is missing {missing}")
    lo, hi = THRESHOLD_PCT_BOUNDS
    out: dict[str, Any] = {"rule": rule}
    try:
        out["threshold"] = _number(raw["threshold"], f"{who}: entry.threshold", lo=lo, hi=hi)
    except RegistryError as exc:
        raise RegistryError(
            f"{exc} (threshold is a PERCENT of the open: 0.30 means 0.30 percent)") from exc
    out["at_minute"] = _clock_label(raw["at_minute"], f"{who}: entry.at_minute")
    if "until_minute" in raw:
        out["until_minute"] = _clock_label(raw["until_minute"], f"{who}: entry.until_minute")
        if _label_minute(out["until_minute"]) < _label_minute(out["at_minute"]):
            raise RegistryError(f"{who}: entry.until_minute is before entry.at_minute")
    return out


def _parse_exit(raw: Any, who: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise RegistryError(f"{who}: exit must be an object")
    rule = raw.get("rule")
    if not isinstance(rule, str) or rule not in EXIT_RULES:
        raise RegistryError(f"{who}: exit.rule {rule!r} is not in the closed set {list(EXIT_RULES)}")
    keys = _EXIT_KEYS[rule]
    unknown = set(raw) - {"rule", *keys}
    if unknown:
        raise RegistryError(f"{who}: unknown exit key(s) {sorted(unknown)}")
    missing = [k for k in keys if k not in raw]
    if missing:
        raise RegistryError(f"{who}: exit is missing {missing}")
    out: dict[str, Any] = {"rule": rule}
    if rule == "fixed_minutes":
        n = _number(raw["n"], f"{who}: exit.n", lo=1, hi=389)
        if n != int(n):
            raise RegistryError(f"{who}: exit.n must be a whole number of minutes, got {raw['n']!r}")
        out["n"] = int(n)
    elif rule == "take_profit_bp":
        out["x"] = _number(raw["x"], f"{who}: exit.x", lo=1e-6, hi=_BP)
    else:
        out["arm"] = _number(raw["arm"], f"{who}: exit.arm", lo=1e-6, hi=_BP)
        out["drag"] = _number(raw["drag"], f"{who}: exit.drag", lo=1e-6, hi=_BP)
    return out


def load_registry(path: Path | str) -> Registry:
    """Read and validate a registry. Anything unrecognised is an error, never ignored.

    A misspelt key silently dropped would grade a different hypothesis from the one
    written down, so unknown keys, unknown rules and a missing field all refuse.
    """
    p = Path(path)
    try:
        blob = p.read_bytes()
        data = json.loads(blob.decode("utf-8"), parse_constant=_reject_constant,
                          object_pairs_hook=_reject_duplicate_keys)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryError(f"cannot read registry {p.name}: {exc}") from exc
    if not isinstance(data, Mapping):
        raise RegistryError("a registry is a JSON object")
    top = {"schema", "example", "note", "holdout_cutoff", "round_trip_cost_bp", "hypotheses"}
    unknown = set(data) - top
    if unknown:
        raise RegistryError(f"unknown registry key(s) {sorted(unknown)}")
    if data.get("schema", SCHEMA) != SCHEMA:
        raise RegistryError(f"registry schema must be {SCHEMA}")
    for key in ("holdout_cutoff", "round_trip_cost_bp", "hypotheses"):
        if key not in data:
            raise RegistryError(
                f"the registry has no {key!r}: a cutoff and a cost are stated, never defaulted")
    try:
        cutoff = dt.date.fromisoformat(str(data["holdout_cutoff"]))
    except ValueError as exc:
        raise RegistryError(f"holdout_cutoff must be an ISO date: {exc}") from exc
    cost = _number(data["round_trip_cost_bp"], "round_trip_cost_bp", lo=0.0, hi=1000.0)
    example = data.get("example", False)
    if not isinstance(example, bool):
        raise RegistryError("example must be true or false")
    items = data["hypotheses"]
    if not isinstance(items, list) or not items:
        raise RegistryError("hypotheses must be a non-empty list")
    seen: set[str] = set()
    out: list[Hypothesis] = []
    for i, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise RegistryError(f"hypotheses[{i}] must be an object")
        extra = set(item) - {"name", "entry", "exit", "direction", "note"}
        if extra:
            raise RegistryError(f"hypotheses[{i}]: unknown key(s) {sorted(extra)}")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip() or name != name.strip() \
                or not name.isprintable():
            raise RegistryError(f"hypotheses[{i}]: name must be a non-empty printable string")
        if name in seen:
            raise RegistryError(f"hypothesis name {name!r} appears twice")
        seen.add(name)
        direction = item.get("direction")
        if direction not in DIRECTIONS:
            raise RegistryError(
                f"{name}: direction must be one of {list(DIRECTIONS)}, got {direction!r}")
        entry = _parse_entry(item.get("entry"), name)
        exit_ = _parse_exit(item.get("exit"), name)
        note = item.get("note", "")
        if not isinstance(note, str):
            raise RegistryError(f"{name}: note must be text")
        digest = _digest(_registered_object(name, entry, exit_, direction, cutoff, cost))
        out.append(Hypothesis(name, entry, exit_, direction, digest, note))
    return Registry(tuple(out), cutoff, cost, example, str(data.get("note", "")), p.name,
                    hashlib.sha256(blob).hexdigest())


# --------------------------------------------------------------------------- the log
@dataclass(frozen=True, slots=True)
class RegistryLog:
    """What was registered, and when: ``(name, sha256) -> earliest timezone-aware stamp``."""

    entries: Mapping[tuple[str, str], dt.datetime]

    @property
    def k(self) -> int:
        """Distinct hypotheses ever registered: the family size. It only grows."""
        return len(self.entries)


def _aware(stamp: dt.datetime, what: str) -> dt.datetime:
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise NaiveTimestampError(f"{what} is not timezone-aware: {stamp.isoformat()}")
    return stamp


def read_registry_log(path: Path | str) -> RegistryLog:
    """Read the log. A missing file is an empty log; a line it cannot read is an error.

    An unreadable line might be a registration this process cannot see, so skipping
    it would understate K. Refusing is the direction this module errs in.
    """
    p = Path(path)
    if not p.exists():
        return RegistryLog({})
    entries: dict[tuple[str, str], dt.datetime] = {}
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise RegistryLogError(f"cannot read the registry log {p.name}: {exc}") from exc
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        where = f"{p.name} line {number}"
        try:
            row = json.loads(line)
            if not isinstance(row, Mapping) or row.get("kind") != "registration":
                raise ValueError("not a registration record")
            name, sha = row["name"], row["sha256"]
            if not isinstance(name, str) or not isinstance(sha, str) or len(sha) != 64:
                raise ValueError("name or sha256 is malformed")
            stamp = dt.datetime.fromisoformat(str(row["registered_at"]))
        except (ValueError, KeyError, TypeError) as exc:
            raise RegistryLogError(f"{where} cannot be read: {exc}") from exc
        try:
            stamp = _aware(stamp, f"{where}: registered_at")
        except NaiveTimestampError as exc:
            raise RegistryLogError(str(exc)) from exc
        key = (name, sha)
        if key not in entries or stamp < entries[key]:
            entries[key] = stamp
    return RegistryLog(entries)


def register(registry: Registry, log_path: Path | str, *, now: dt.datetime) -> list[str]:
    """Append every hypothesis the log does not already hold. Idempotent on (name, sha256).

    Returns the names newly written. ``now`` must be timezone-aware; the stamp is the
    only thing that places a registration before an evaluation.
    """
    _aware(now, "the registration time")
    p = Path(log_path)
    held = read_registry_log(p)
    fresh = [h for h in registry.hypotheses if (h.name, h.sha256) not in held.entries]
    if not fresh:
        return []
    p.parent.mkdir(parents=True, exist_ok=True)
    stamp = now.astimezone(dt.UTC).isoformat()
    with p.open("a", encoding="utf-8") as fh:
        for h in fresh:
            fh.write(_canonical({"kind": "registration", "name": h.name, "sha256": h.sha256,
                                 "registered_at": stamp}) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return [h.name for h in fresh]


def _require_registered(registry: Registry, log: RegistryLog, started: dt.datetime) -> None:
    """Refuse the whole run unless every hypothesis was logged strictly before ``started``."""
    problems: list[str] = []
    for h in registry.hypotheses:
        stamp = log.entries.get((h.name, h.sha256))
        if stamp is None:
            problems.append(f"{h.name}: not in the registry log under this definition "
                            f"(sha256 {h.sha256[:12]}); an edited hypothesis is a new one")
        elif stamp >= started:
            problems.append(f"{h.name}: registered at {stamp.isoformat()}, not before the "
                            f"evaluation began at {started.isoformat()}")
    if problems:
        raise NotRegisteredError(
            "refusing to read any bar; register first (--register). " + "; ".join(problems))


# --------------------------------------------------------------------------- bars
@dataclass(frozen=True, slots=True)
class SessionBars:
    """One usable regular session, as arrays indexed by minutes after the official open."""

    day: dt.date
    open_epoch: int
    """The calendar's session open as an instant (seconds); index 0 starts here."""
    minutes: int
    open: np.ndarray
    close: np.ndarray
    carried: int
    """Minutes with no print that repeat the last one. Counted, never a move."""
    open_clock_min: int
    """The session open's Eastern minute of day (570 for 09:30)."""
    carried_mask: np.ndarray | None = None
    """True at each minute that had no print (``None``: none carried)."""


@dataclass(frozen=True, slots=True)
class BarLoad:
    sessions: Mapping[dt.date, SessionBars]
    skipped: Mapping[str, int]
    """Sessions read but not usable, by reason."""
    bars_read: int
    bars_rejected: Mapping[str, int]
    bars_outside_regular: int
    files: int
    first_day: dt.date | None
    last_day: dt.date | None
    """The market dates (Eastern) of the first and last accepted bar of any kind."""


_REQUIRED_COLUMNS = ("ts_utc", "open", "high", "low", "close", "volume")


def _parse_ts(text: str, path: Path, line_no: int) -> dt.datetime:
    try:
        ts = dt.datetime.fromisoformat(text.strip())
    except ValueError as exc:
        raise BarFileError(
            f"{path.name} line {line_no}: cannot parse timestamp {text!r}") from exc
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise NaiveTimestampError(
            f"{path.name} line {line_no}: timestamp {text!r} has no zone; a naive "
            "timestamp is an error, never a default to UTC")
    return ts


def load_bars_dir(bars_dir: Path | str) -> BarLoad:
    """Read every ``*.csv`` under ``bars_dir`` (one file per session, or one file).

    Columns ``ts_utc,open,high,low,close,volume``; ``ts_utc`` is the START of the
    minute and must carry a zone. The market date is Eastern. Only the exchange
    calendar's regular session is graded; other bars are counted and ignored.
    """
    root = Path(bars_dir)
    if not root.is_dir():
        raise BarFileError(f"{root.name} is not a directory of CSV bars")
    paths = sorted(root.glob("*.csv"))
    if not paths:
        raise BarFileError(f"no *.csv bar files in {root.name}")

    geometry: dict[dt.date, tuple[int, int, int] | None] = {}
    rejected: dict[str, int] = {}
    # day -> [open[M], close[M], seen[M], conflicted]
    acc: dict[dt.date, list[Any]] = {}
    non_session_days: set[dt.date] = set()
    outside = 0
    read = 0
    first_day: dt.date | None = None
    last_day: dt.date | None = None

    def reject(reason: str) -> None:
        rejected[reason] = rejected.get(reason, 0) + 1

    for path in paths:
        with path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if header is None:
                raise BarFileError(f"{path.name} is empty")
            names = [c.strip() for c in header]
            missing = [c for c in _REQUIRED_COLUMNS if c not in names]
            if missing:
                raise BarFileError(f"{path.name} lacks column(s) {missing}")
            i_ts, i_o, i_h, i_l, i_c, i_v = (names.index(c) for c in _REQUIRED_COLUMNS)
            for line_no, row in enumerate(reader, start=2):
                if not row:
                    continue
                if len(row) <= max(i_ts, i_o, i_h, i_l, i_c, i_v):
                    reject("short_row")
                    continue
                ts = _parse_ts(row[i_ts], path, line_no)
                try:
                    o, h, lo, c, v = (float(row[i]) for i in (i_o, i_h, i_l, i_c, i_v))
                except ValueError:
                    reject("unparseable_number")
                    continue
                if not all(math.isfinite(x) and x > 0 for x in (o, h, lo, c)):
                    reject("bad_price")
                    continue
                if not (h >= max(o, c) and lo <= min(o, c)):
                    reject("inconsistent_ohlc")
                    continue
                if not math.isfinite(v) or v < 0:
                    reject("bad_volume")
                    continue
                epoch = ts.timestamp()
                if epoch % 60 != 0:
                    reject("not_on_a_minute")
                    continue
                read += 1
                day = market_date(ts)
                if first_day is None or day < first_day:
                    first_day = day
                if last_day is None or day > last_day:
                    last_day = day
                if day not in geometry:
                    sess = session_for(day)
                    geometry[day] = None if sess is None else (
                        int(sess.open.timestamp()), sess.minutes,
                        sess.open.hour * 60 + sess.open.minute)
                geo = geometry[day]
                if geo is None:
                    non_session_days.add(day)
                    continue
                open_epoch, minutes, _ = geo
                k = (int(epoch) - open_epoch) // 60
                slot = acc.get(day)
                if slot is None:
                    slot = [np.full(minutes, np.nan), np.full(minutes, np.nan),
                            np.zeros(minutes, dtype=bool), False]
                    acc[day] = slot
                if not 0 <= k < minutes:
                    outside += 1
                    continue
                if slot[2][k]:
                    if slot[0][k] != o or slot[1][k] != c:
                        slot[3] = True
                    continue
                slot[0][k], slot[1][k], slot[2][k] = o, c, True

    skipped: dict[str, int] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    sessions: dict[dt.date, SessionBars] = {}
    for _ in non_session_days:
        skip(SKIP_NOT_A_TRADING_DAY)
    for day in sorted(acc):
        o_arr, c_arr, seen, conflicted = acc[day]
        geo = geometry[day]
        assert geo is not None
        open_epoch, minutes, open_clock = geo
        if not bool(seen.any()):
            skip(SKIP_NO_REGULAR_BARS)
        elif conflicted:
            skip(SKIP_CONFLICTING)
        elif not bool(seen[0]):
            skip(SKIP_NO_OPEN_PRINT)
        else:
            carried = int(minutes - int(seen.sum()))
            if carried / minutes > CARRY_LIMIT:
                skip(SKIP_TOO_MANY_MISSING)
                continue
            last_print = np.maximum.accumulate(np.where(seen, np.arange(minutes), 0))
            close_full = c_arr[last_print]
            open_full = np.where(seen, o_arr, close_full)
            sessions[day] = SessionBars(day, open_epoch, minutes, open_full, close_full,
                                        carried, open_clock, ~seen)
    return BarLoad(sessions, skipped, read, rejected, outside, len(paths), first_day, last_day)


# --------------------------------------------------------------------------- one session
@dataclass(frozen=True, slots=True)
class Window:
    """One observation: one session, one hypothesis. Never more than one of each."""

    day: dt.date
    side: int
    signal_t: int
    """Minutes after the open at which the signal was known (a bar's close)."""
    fill_k: int
    fill_price: float
    exit_k: int
    """Bar index of the exit print; equals the session's minutes for a close flatten."""
    exit_price: float
    exit_kind: str
    gross_bp: float
    net_bp: float
    on_carried_minute: bool = False
    """The signal, fill or exit print (or a price the exit rule watched) was a carried
    minute: the last real print, stated and never zero, but not observed at that minute."""


def _on_carried_minute(h: Hypothesis, s: SessionBars, t: int, exit_k: int) -> bool:
    """Whether any bar this window's result rests on had no print of its own."""
    mask = s.carried_mask
    if mask is None or s.carried == 0:
        return False
    last = min(exit_k, s.minutes - 1)
    if h.exit["rule"] == "fixed_minutes":
        bars: Sequence[int] = (t - 1, t, last)
    else:
        bars = range(t - 1, last + 1)      # every close the exit rule was watching
    return any(bool(mask[k]) for k in bars)


def _signals(h: Hypothesis, s: SessionBars) -> Iterator[tuple[int, int]]:
    """``(t, side)`` for every minute the hypothesis's rule fires, in time order.

    ``t`` is minutes after the open at which the signal is known. The rule is handed
    ``close[:t]``: the bars that started before ``t``, ending at the signal bar.
    """
    rule = ENTRY_RULES[h.entry["rule"]]
    t0 = _label_minute(h.entry["at_minute"]) - s.open_clock_min
    t1 = _label_minute(h.entry.get("until_minute", h.entry["at_minute"])) - s.open_clock_min
    open0 = float(s.open[0])
    threshold = float(h.entry["threshold"])
    for t in range(max(t0, 1), min(t1, s.minutes - 1) + 1):
        side = rule(open0, s.close[:t], threshold)
        if side == 0:
            continue
        if (h.direction == "long" and side < 0) or (h.direction == "short" and side > 0):
            continue
        yield t, side


def _exit(h: Hypothesis, s: SessionBars, t: int, side: int,
          fill_price: float) -> tuple[int, float, str]:
    """``(exit_k, exit_price, kind)``. Decided on a close, filled on the next open."""
    m = s.minutes
    flatten = (m, float(s.close[m - 1]), "session_end")
    rule = h.exit["rule"]
    if rule == "fixed_minutes":
        target = t + int(h.exit["n"])
        if target <= m - 1:
            return target, float(s.open[target]), rule
        return flatten
    unrealised = side * (s.close[t:] / fill_price - 1.0) * _BP
    if rule == "take_profit_bp":
        fired = unrealised + MOVE_EPS >= float(h.exit["x"])
    else:
        peak = np.maximum.accumulate(unrealised)
        fired = (peak + MOVE_EPS >= float(h.exit["arm"])) \
            & (unrealised <= peak - float(h.exit["drag"]) + MOVE_EPS)
    if not bool(fired.any()):
        return flatten
    k = t + int(np.argmax(fired))
    if k + 1 <= m - 1:
        return k + 1, float(s.open[k + 1]), rule
    return flatten


def windows_for_session(h: Hypothesis, s: SessionBars, *, cost_bp: float) -> list[Window]:
    """The hypothesis's windows in this session: at most one (the first signal)."""
    out: list[Window] = []
    for t, side in islice(_signals(h, s), MAX_WINDOWS_PER_SESSION):
        fill_price = float(s.open[t])
        exit_k, exit_price, kind = _exit(h, s, t, side, fill_price)
        gross = side * (exit_price / fill_price - 1.0) * _BP
        out.append(Window(s.day, side, t, t, fill_price, exit_k, exit_price, kind, gross,
                          gross - cost_bp, _on_carried_minute(h, s, t, exit_k)))
    return out


# --------------------------------------------------------------------------- statistics
def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 2000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t: float, df: int) -> float:
    """Two-sided tail probability of Student's t with ``df`` degrees of freedom.

    Exact, not the normal approximation: at thirty windows the normal reading calls
    t = 2.05 a p of 0.040 when it is 0.050
    (``test_the_normal_approximation_was_used_for_thirty_windows``).
    """
    if df < 1:
        raise ValueError("degrees of freedom must be at least 1")
    if not math.isfinite(t):
        return 0.0
    return _betainc(df / 2.0, 0.5, df / (df + t * t))


def student_t_abs_bar(p_two_sided: float, df: int) -> float:
    """The |t| at which the two-sided p equals ``p_two_sided`` (bisection)."""
    if not 0.0 < p_two_sided < 1.0:
        raise ValueError("p must be strictly between 0 and 1")
    lo, hi = 0.0, 1.0
    while student_t_two_sided_p(hi, df) > p_two_sided and hi < 1e12:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if student_t_two_sided_p(mid, df) > p_two_sided:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def bootstrap_interval(x: np.ndarray, *, draws: int = BOOTSTRAP_DRAWS,
                       seed: int = BOOTSTRAP_SEED,
                       level: float = BOOTSTRAP_LEVEL) -> tuple[float, float]:
    """A percentile interval for the mean, resampling the windows (the sessions).

    ``RandomState`` and not ``default_rng``: its stream is frozen across numpy
    releases, so the interval written beside its seed can be reproduced.
    """
    n = int(x.shape[0])
    if n < 1:
        raise ValueError("no windows to resample")
    rng = np.random.RandomState(seed)
    means = np.empty(draws)
    chunk = 250
    for start in range(0, draws, chunk):
        m = min(chunk, draws - start)
        means[start:start + m] = x[rng.randint(0, n, size=(m, n))].mean(axis=1)
    means.sort()
    tail = (1.0 - level) / 2.0
    lo = means[math.floor(tail * draws)]
    hi = means[min(draws - 1, math.ceil((1.0 - tail) * draws) - 1)]
    return float(lo), float(hi)


def _block(windows: Sequence[Window], *, floor: int, floor_days: int) -> dict[str, Any]:
    """The statistics of one split. Below its floor: counts and the floor, no number."""
    n = len(windows)
    days = len({w.day for w in windows})
    out: dict[str, Any] = {
        "n_windows": n, "n_days": days, "floor_windows": floor, "floor_days": floor_days,
        "first_day": min((w.day for w in windows), default=None),
        "last_day": max((w.day for w in windows), default=None),
        "insufficient": n < floor or days < floor_days,
        "mean_bp_net": None, "mean_bp_gross": None, "sd_bp": None, "t": None, "df": None,
        "p_two_sided": None, "hit_rate": None,
        "bootstrap": {"draws": BOOTSTRAP_DRAWS, "seed": BOOTSTRAP_SEED,
                      "level": BOOTSTRAP_LEVEL, "interval_bp": None},
    }
    for key in ("first_day", "last_day"):
        out[key] = out[key].isoformat() if out[key] is not None else None
    if out["insufficient"]:
        return out
    net = np.array([w.net_bp for w in windows], dtype=float)
    mean = float(net.mean())
    sd = float(net.std(ddof=1))
    out.update(mean_bp_net=mean,
               mean_bp_gross=float(np.mean([w.gross_bp for w in windows])),
               sd_bp=sd, df=n - 1, hit_rate=float((net > 0).mean()))
    if sd > 0:
        t = mean / (sd / math.sqrt(n))
        out["t"] = t
        out["p_two_sided"] = student_t_two_sided_p(t, n - 1)
    lo, hi = bootstrap_interval(net)
    out["bootstrap"]["interval_bp"] = [lo, hi]
    return out


def _holdout_check(train: Mapping[str, Any], hold: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"floor_windows": HOLDOUT_FLOOR_WINDOWS,
                           "required_size_ratio": HOLDOUT_MIN_RATIO,
                           "same_sign": None, "size_ratio": None, "passed": False}
    if hold["insufficient"]:
        out["reason"] = (f"hold-out has {hold['n_windows']} windows over {hold['n_days']} "
                         f"sessions, below its floor of {HOLDOUT_FLOOR_WINDOWS} windows and "
                         f"{HOLDOUT_FLOOR_DAYS} sessions")
        return out
    tm, hm = train["mean_bp_net"], hold["mean_bp_net"]
    if tm is None or hm is None or tm == 0:
        out["reason"] = "no train or hold-out mean to compare"
        return out
    out["same_sign"] = bool((tm > 0) == (hm > 0) and hm != 0)
    out["size_ratio"] = float(abs(hm) / abs(tm))
    out["passed"] = bool(out["same_sign"] and out["size_ratio"] >= HOLDOUT_MIN_RATIO)
    out["reason"] = ("same sign and at least half the size" if out["passed"]
                     else "the sign flipped" if not out["same_sign"]
                     else f"the effect shrank to {out['size_ratio']:.2f} of the train size")
    return out


# --------------------------------------------------------------------------- grading
def _verdict(train: Mapping[str, Any], hold: Mapping[str, Any], holm_p: float | None,
             check: Mapping[str, Any]) -> tuple[str, str]:
    if train["insufficient"]:
        return INSUFFICIENT, (f"{train['n_windows']} independent windows over "
                              f"{train['n_days']} sessions is below the floor of "
                              f"{FLOOR_WINDOWS} windows and {FLOOR_DAYS} sessions")
    if holm_p is None:
        return NO_DIFFERENCE, "the t statistic is undefined (no dispersion across windows)"
    if train["mean_bp_net"] <= 0:
        if holm_p < ALPHA:
            return NO_DIFFERENCE, (
                "the train mean is below zero net of cost and clears the Holm bar the wrong "
                "way; not a candidate (the opposite rule is a separate registration, and "
                "counts toward K)")
        return NO_DIFFERENCE, ("the train mean is not above zero net of cost "
                               f"(Holm-adjusted p {holm_p:.4f})")
    if holm_p >= ALPHA:
        return NO_DIFFERENCE, (f"the Holm-adjusted p of {holm_p:.4f} does not clear "
                               f"{ALPHA} for the family; the unadjusted t is not the bar")
    if hold["insufficient"]:
        return INSUFFICIENT, str(check["reason"]) + ": the train result cannot be confirmed"
    if not check["passed"]:
        return NO_DIFFERENCE, f"cleared the bar on train but not the hold-out: {check['reason']}"
    return CANDIDATE, ("cleared the Holm bar on train and held its sign and at least half "
                       "its size on the hold-out; a candidate for a shadow arm, not a finding")


def _row(h: Hypothesis, registry: Registry, load: BarLoad, bar_source: str,
         windows: Sequence[Window], no_signal: int) -> dict[str, Any]:
    cutoff = registry.holdout_cutoff
    train_w = [w for w in windows if w.day < cutoff]
    hold_w = [w for w in windows if w.day >= cutoff]
    train = _block(train_w, floor=FLOOR_WINDOWS, floor_days=FLOOR_DAYS)
    hold = _block(hold_w, floor=HOLDOUT_FLOOR_WINDOWS, floor_days=HOLDOUT_FLOOR_DAYS)
    days = sorted(load.sessions)
    return {
        "name": h.name,
        "tier": TIER,
        "bar_source": bar_source,
        "date_span": {"first": days[0].isoformat() if days else None,
                      "last": days[-1].isoformat() if days else None},
        "sessions_skipped": {"count": int(sum(load.skipped.values())),
                             "reasons": dict(sorted(load.skipped.items()))},
        "statement": STATEMENT,
        "hypothesis": {"entry": dict(h.entry), "exit": dict(h.exit), "direction": h.direction,
                       "sha256": h.sha256, "note": h.note},
        "sessions_graded": len(windows),
        "sessions_without_signal": no_signal,
        "windows_cut_by_session_end": sum(1 for w in windows if w.exit_kind == "session_end"),
        "windows_on_carried_minutes": sum(1 for w in windows if w.on_carried_minute),
        "train": train,
        "holdout": hold,
    }


def grade(registry: Registry, log: RegistryLog, load_bars: Callable[[], BarLoad], *,
          clock: Callable[[], dt.datetime], bar_source: str = "unspecified") -> dict[str, Any]:
    """Grade every hypothesis in ``registry``, or refuse before reading a bar.

    ``clock`` is read once, before ``load_bars`` is called: the evaluation's own start
    is the moment every registration is judged against.
    """
    started = _aware(clock(), "the evaluation's start")
    _require_registered(registry, log, started)
    load = load_bars()
    # The family is at least what is graded here: a log that somehow lacked a graded
    # hypothesis would otherwise divide the bar by zero or understate it.
    k = max(log.k, len(registry.hypotheses))
    rows: list[dict[str, Any]] = []
    for h in registry.hypotheses:
        windows: list[Window] = []
        no_signal = 0
        for day in sorted(load.sessions):
            got = windows_for_session(h, load.sessions[day], cost_bp=registry.round_trip_cost_bp)
            if got:
                windows.extend(got)
            else:
                no_signal += 1
        rows.append(_row(h, registry, load, bar_source, windows, no_signal))

    family: dict[str, float | None] = {r["name"]: r["train"]["p_two_sided"] for r in rows}
    # A registered hypothesis not graded in this run stays in the family at a p of 1.
    # The key cannot be a hypothesis name: names are printable, this one starts with NUL.
    for i in range(max(0, k - len(family))):
        family[f"\x00not-graded-{i}"] = None
    adjusted = holm_adjust(family)
    p_bar = ALPHA / k
    # Holm's own step for each member: the i-th smallest p (ties by key, as holm_adjust
    # sorts) is compared with alpha / (K - i). A pass ALSO needs every better step to pass,
    # which is what the adjusted p carries.
    ranked = sorted(family.items(), key=lambda kv: (1.0 if kv[1] is None else kv[1], kv[0]))
    step_p_bar = {key: ALPHA / (len(family) - i) for i, (key, _pv) in enumerate(ranked)}
    for r in rows:
        train, hold = r["train"], r["holdout"]
        holm_p = adjusted.get(r["name"])
        check = _holdout_check(train, hold)
        verdict, reason = _verdict(train, hold, holm_p, check)
        r["verdict"], r["reason"] = verdict, reason
        r["bar"] = {
            "method": "Holm", "alpha": ALPHA, "k_registered": k,
            "holm_adjusted_p": holm_p,
            "bonferroni_p_bar": p_bar,
            "bonferroni_abs_t_bar": (student_t_abs_bar(p_bar, train["df"])
                                     if train["df"] else None),
            "holm_step_p_bar": step_p_bar[r["name"]],
            "holm_step_abs_t_bar": (student_t_abs_bar(step_p_bar[r["name"]], train["df"])
                                    if train["df"] else None),
            "clears_bar": bool(holm_p is not None and holm_p < ALPHA),
        }
        r["holdout_check"] = check
    return {
        "tool": "tbot.research.replay_tier",
        "schema": SCHEMA,
        "tier": TIER,
        "statement": STATEMENT,
        "example_registry": registry.example,
        "registry": {"file": registry.file_name, "sha256": registry.file_sha256,
                     "note": registry.note, "holdout_cutoff": registry.holdout_cutoff.isoformat(),
                     "round_trip_cost_bp": registry.round_trip_cost_bp},
        "evaluation_started_at": started.astimezone(dt.UTC).isoformat(),
        "family": {"k_registered": k, "graded_this_run": len(rows), "method": "Holm",
                   "alpha": ALPHA, "bonferroni_p_bar": p_bar},
        "bootstrap": {"draws": BOOTSTRAP_DRAWS, "seed": BOOTSTRAP_SEED,
                      "level": BOOTSTRAP_LEVEL},
        "floors": {"windows": FLOOR_WINDOWS, "days": FLOOR_DAYS,
                   "holdout_windows": HOLDOUT_FLOOR_WINDOWS,
                   "holdout_days": HOLDOUT_FLOOR_DAYS},
        "bars": {"source": bar_source, "files": load.files, "bars_read": load.bars_read,
                 "bars_rejected": dict(sorted(load.bars_rejected.items())),
                 "bars_outside_regular_session": load.bars_outside_regular,
                 "sessions_usable": len(load.sessions),
                 "sessions_skipped": {"count": int(sum(load.skipped.values())),
                                      "reasons": dict(sorted(load.skipped.items()))},
                 "first_day": load.first_day.isoformat() if load.first_day else None,
                 "last_day": load.last_day.isoformat() if load.last_day else None,
                 "minutes_carried": int(sum(s.carried for s in load.sessions.values()))},
        "hypotheses": rows,
    }


# --------------------------------------------------------------------------- output
def _num(x: float | None, spec: str = "+.2f") -> str:
    return "-" if x is None else format(x, spec)


def _p(x: float | None) -> str:
    return "-" if x is None else "<0.0001" if x < 0.0001 else f"{x:.4f}"


def render_table(result: Mapping[str, Any]) -> str:
    """A plain-text table. No currency symbol: there is no currency figure to print."""
    out: list[str] = []
    out.append(f"REPLAY TIER  tier={result['tier']}")
    if result["example_registry"]:
        out.append("EXAMPLE REGISTRY: a format demonstration, not a finding.")
    out.append(result["statement"])
    b = result["bars"]
    why = ", ".join(f"{k} {v}" for k, v in b["sessions_skipped"]["reasons"].items())
    out.append(f"bars: source={b['source']}; {b['sessions_usable']} usable sessions "
               f"({b['first_day']} to {b['last_day']}); {b['sessions_skipped']['count']} skipped"
               f"{' (' + why + ')' if why else ''}; {b['minutes_carried']} carried minutes")
    f, bs, r = result["family"], result["bootstrap"], result["registry"]
    out.append(f"family: K={f['k_registered']} registered, Holm over the family at alpha "
               f"{f['alpha']} (Bonferroni bar p < {f['bonferroni_p_bar']:.5f}); "
               f"hold-out from {r['holdout_cutoff']}; modelled round-trip cost "
               f"{r['round_trip_cost_bp']:g} bp")
    out.append(f"bootstrap: {bs['draws']} draws, seed {bs['seed']}, "
               f"{bs['level']:.0%} percentile interval of the mean, resampling sessions")
    out.append("registry log: a plain file. Editing, deleting or back-dating its lines, or "
               "pointing at another log, is not detected; K is only as complete as the log.")
    out.append("")
    width = min(48, max([len("hypothesis"), *(len(r["name"]) for r in result["hypotheses"])]))
    head = (f"{'hypothesis':<{width}} {'verdict':<27} {'n':>5} {'mean bp':>8} {'t':>6} "
            f"{'95% interval bp':>18} {'Holm p':>8} {'Bonf |t|':>8} {'Holm |t|':>8} "
            f"{'hold n':>6} {'hold bp':>8}")
    out.append(head)
    out.append("-" * len(head))
    for row in result["hypotheses"]:
        tr, ho, bar = row["train"], row["holdout"], row["bar"]
        iv = tr["bootstrap"]["interval_bp"]
        interval = "-" if iv is None else f"[{iv[0]:+.1f}, {iv[1]:+.1f}]"
        out.append(
            f"{row['name'][:width]:<{width}} {row['verdict']:<27} {tr['n_windows']:>5} "
            f"{_num(tr['mean_bp_net']):>8} {_num(tr['t']):>6} {interval:>18} "
            f"{_p(bar['holm_adjusted_p']):>8} "
            f"{_num(bar['bonferroni_abs_t_bar'], '.2f'):>8} "
            f"{_num(bar['holm_step_abs_t_bar'], '.2f'):>8} {ho['n_windows']:>6} "
            f"{_num(ho['mean_bp_net']):>8}")
    out.append("pass = Holm p below alpha on train. Bonf |t| is the strictest bar (alpha / K); "
               "Holm |t| is this row's own step (alpha / (K - rank + 1)), and a pass also "
               "needs every better-ranked row to have passed.")
    out.append("")
    for row in result["hypotheses"]:
        out.append(f"{row['name']}: {row['verdict']} - {row['reason']}")
        sk = row["sessions_skipped"]
        out.append(f"    span {row['date_span']['first']} to {row['date_span']['last']}; "
                   f"{row['sessions_graded']} sessions with a signal, "
                   f"{row['sessions_without_signal']} without; {sk['count']} skipped; "
                   f"{row['windows_cut_by_session_end']} cut by the close; "
                   f"{row['windows_on_carried_minutes']} on a carried minute")
    out.append("")
    out.append("Verdicts are INSUFFICIENT, NO DIFFERENCE SHOWN or CANDIDATE FOR A SHADOW ARM; "
               "nothing here is a recommendation.")
    return "\n".join(out) + "\n"


def _write_atomically(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _in_session(now: dt.datetime) -> bool:
    sess = session_for(market_date(now))
    if sess is None:
        return False
    return sess.open <= now < sess.close + dt.timedelta(minutes=_IN_SESSION_GRACE_MIN)


def _default_clock() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def main(argv: Sequence[str] | None = None, *,
         clock: Callable[[], dt.datetime] = _default_clock) -> int:
    """The command line. Returns an exit code; never raises for a refusal."""
    ap = argparse.ArgumentParser(
        prog="python -m tbot.research.replay_tier",
        description="Grade pre-registered hypotheses on recorded minute bars of the "
                    "underlying. A MODELLED-fill replay: no option is priced.")
    ap.add_argument("--registry", required=True, help="the registry JSON")
    ap.add_argument("--bars-dir", help="a directory of CSVs: ts_utc,open,high,low,close,volume")
    ap.add_argument("--out", help="the result JSON; the text table is written beside it "
                                  "(same name, .table.txt)")
    ap.add_argument("--registry-log", help="the append-only registration log "
                                           "(default: replay_tier_registry_log.jsonl "
                                           "beside the registry)")
    ap.add_argument("--bar-source", default="unspecified",
                    help="the name of the bars' provider, carried onto every row")
    ap.add_argument("--register", action="store_true",
                    help="write the registry's hypotheses to the log, then stop; reads no bars")
    args = ap.parse_args(argv)

    registry_path = Path(args.registry)
    log_path = (Path(args.registry_log) if args.registry_log
                else registry_path.parent / "replay_tier_registry_log.jsonl")
    try:
        registry = load_registry(registry_path)
        if args.register:
            names = register(registry, log_path, now=_aware(clock(), "the clock"))
            print(f"registered {len(names)} new of {len(registry.hypotheses)} hypotheses "
                  f"in {log_path.name}" + (f": {', '.join(names)}" if names else ""))
            return 0
        if not args.bars_dir or not args.out:
            ap.error("grading needs --bars-dir and --out (or pass --register)")
        now = _aware(clock(), "the clock")
        if _in_session(now):
            print("refusing to run while the market is open: this replay would share the "
                  "live bot's CPU. Run it after 16:05 ET.", file=sys.stderr)
            return 3
        log = read_registry_log(log_path)
        bars_dir = Path(args.bars_dir)
        result = grade(registry, log, lambda: load_bars_dir(bars_dir), clock=lambda: now,
                       bar_source=args.bar_source if args.bar_source != "unspecified"
                       else f"unspecified (directory {bars_dir.name})")
    except ReplayTierError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    out = Path(args.out)
    table = render_table(result)
    _write_atomically(out, json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")
    _write_atomically(out.with_suffix(".table.txt"), table)
    sys.stdout.write(table)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
