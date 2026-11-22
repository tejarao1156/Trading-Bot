"""A read-only door onto the change ledger (W3-REVIEW R3-1 and R3-4, 21 Nov 2026).

**What the ledger is.** ``<data_dir>/change_ledger.jsonl``: an append-only file, one JSON object a line. A ``change`` line is
one proposed step of one setting (who, why, old and new value, the expected effect, the rollback text). An ``event`` line
is one thing that later happened to it (``planned``, ``written``, ``live``, ``not_live``, ``abandoned``, ``verdict``,
``reversed``, ``note``). The daily rule review writes the change line BEFORE anything is applied; the one applier appends the
events (``tbot.ops.change_ledger``, never imported by the bot).

**What this door answers.** Two questions, both read only:

1. :func:`read_ledger`: every change folded with its events (the review reads ten sessions of it).
2. :func:`acknowledged_rows`: which setting rows the ledger says are deliberate (S-C11): the latest ``written`` or ``live``
   row of each key, when its kind is ``setting`` (the applier's own) or ``retro`` (a dated seed of a decision the operator
   made). ``tbot.storage.config_sync`` uses it so a stepped shadow row is named once at INFO and never warned about as stale on
   every cycle. A ``planned``, ``abandoned`` or ``reversed`` change acknowledges nothing.

**What it never does.** It never writes, never creates the file, never raises, never waits: the file is a few kilobytes of
text read in one call. It imports the standard library only: nothing of the trading code, the settings writer or the order
path, so it cannot reach any of them (pinned by ``tests/test_change_ledger.py``). A path is always passed in, never typed
(no ``~/.trading-bot`` fallback). The result is cached on ``(path, mtime_ns, size)``: ``config_sync.apply_overlay`` runs on every
access of ``Engine.promoted_strategies``, so a stat is all a quiet cycle costs.

WRITER / CYCLE: ``scripts/daily_rule_review.py`` (the change line, after a FINAL day) and ``scripts/apply_shadow_step.py`` (the
events), both run by a session when the operator says "run the checks". READER / VISIBLE: ``config_sync`` (every boot and every
settings re-read), the review's ten-session look-back, ``docs/rules-daily/ledger.jsonl`` (the daily copy). RESTART: the file is
on disk; nothing is held in memory that matters.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "ACKNOWLEDGING_KINDS", "ACKNOWLEDGING_STATES", "EVENTS", "LEDGER_NAME", "SCHEMA_VERSION", "SHADOW_KEY_OWNERS", "Ack", "Event",
    "LedgerRead", "LedgerRow", "acknowledged_rows", "ledger_path", "read_ledger",
]

LEDGER_NAME = "change_ledger.jsonl"
SCHEMA_VERSION = 1
EVENTS = ("planned", "written", "live", "not_live", "abandoned", "verdict", "reversed", "note")
STATE_EVENTS = ("planned", "written", "live", "not_live", "abandoned", "reversed")
"""The events that move a change's state. ``verdict`` and ``note`` annotate it."""
ACKNOWLEDGING_STATES = ("written", "live")
ACKNOWLEDGING_KINDS = ("setting", "retro")
"""``hand`` (a change the review found with no row of its own) and ``auto`` (shadow auto-promotion's) acknowledge nothing: an
undocumented row must keep warning."""

SHADOW_KEY_OWNERS = {
    "macd_rsi_adx_flat": "macd_rsi", "macd_rsi_cooloff_min": "macd_rsi", "macd_rsi_last_signal_min": "macd_rsi",
    "macd_rsi_rsi_high": "macd_rsi", "macd_rsi_rsi_low": "macd_rsi",
    "opening_drive_move_threshold": "opening_drive", "shadow_confidence_refusal_max_rows_per_day": "opening_drive",
    "signal_desk_macd_cross_floor": "signal_desk", "signal_desk_mean_reversion_rsi_high": "signal_desk",
    "signal_desk_mean_reversion_rsi_low": "signal_desk",
}
"""The shadow keys the daily review may name, each with the shadow strategy that OWNS it: the one table the ledger writer (a `setting`
or `retro` row must name one of these keys and its owner) and the bot-side acknowledgement (`config_sync` takes the strategy from the
KEY, never from a label in a text file) both read. **A copy of the review's allow-list, on purpose:** this module imports the
standard library only, so it cannot import `eod_review`. `tests/test_daily_review_fix_round_forged_rows.py` fails if this table and
`eod_review.shadow_allow_list` / `shadow_key_owner` ever differ: widening the allow-list is a named, reviewed change in both places.
(Fix round, 22 Nov 2026, S1 and S2: the writer validated no key and no strategy, and the door acknowledged any key a row named.)"""

_CACHE: dict[str, tuple[int, int, LedgerRead]] = {}
_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class Event:
    event: str
    at: dt.datetime
    detail: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LedgerRow:
    """One change folded with its events. ``state`` is ``proposed`` until a state event moves it."""

    change_id: str
    kind: str
    strategy: str
    key: str
    old: Any
    new: Any
    intent: str
    by: str
    day: str
    proposed_at: dt.datetime
    reason: str
    condition: str
    rollback: str
    evidence: dict[str, Any]
    raw: dict[str, Any]
    state: str = "proposed"
    events: tuple[Event, ...] = ()

    def event_time(self, name: str) -> dt.datetime | None:
        """The time of the FIRST event of this name, or ``None``."""
        return next((e.at for e in self.events if e.event == name), None)

    @property
    def written_at(self) -> dt.datetime | None:
        return self.event_time("written")

    @property
    def live_at(self) -> dt.datetime | None:
        return self.event_time("live")


@dataclass(frozen=True, slots=True)
class Ack:
    """A ledger row that makes a settings row deliberate."""

    key: str
    value: Any
    change_id: str
    strategy: str
    proposed_day: str
    state: str
    kind: str


@dataclass(frozen=True, slots=True)
class LedgerRead:
    rows: tuple[LedgerRow, ...] = ()
    bad_lines: int = 0
    complaint: str | None = None
    path: str = ""
    by_id: dict[str, LedgerRow] = field(default_factory=dict)


def ledger_path(data_dir: str | Path | None) -> Path | None:
    """The ledger file inside ``data_dir``, or ``None`` when no folder was given (never a home-folder guess)."""
    if data_dir is None or str(data_dir).strip() == "":
        return None
    return Path(data_dir) / LEDGER_NAME


def _aware(raw: Any) -> dt.datetime | None:
    try:
        stamp = dt.datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        return None
    return stamp.astimezone(dt.UTC)


def _fold(text: str, path: str) -> LedgerRead:
    changes: dict[str, dict[str, Any]] = {}
    events: dict[str, list[Event]] = {}
    bad = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if not isinstance(obj, dict):
            bad += 1
            continue
        kind = obj.get("type")
        cid = obj.get("change_id")
        if kind == "change" and isinstance(cid, str) and cid not in changes:
            changes[cid] = obj
        elif kind == "event" and isinstance(cid, str):
            at, name = _aware(obj.get("at")), obj.get("event")
            if at is None or name not in EVENTS:
                bad += 1
                continue
            events.setdefault(cid, []).append(Event(str(name), at, dict(obj.get("detail") or {})))
        else:
            bad += 1
    rows: list[LedgerRow] = []
    for cid, obj in changes.items():
        proposed = _aware(obj.get("proposed_at"))
        if proposed is None:
            bad += 1
            continue
        evs = tuple(sorted(events.get(cid, ()), key=lambda e: e.at))
        state = "proposed"
        for ev in evs:
            if ev.event in STATE_EVENTS:
                state = ev.event
        rows.append(LedgerRow(
            change_id=cid, kind=str(obj.get("kind") or ""), strategy=str(obj.get("strategy") or ""),
            key=str(obj.get("key") or ""), old=obj.get("old"), new=obj.get("new"), intent=str(obj.get("intent") or ""),
            by=str(obj.get("by") or ""), day=str(obj.get("day") or ""), proposed_at=proposed,
            reason=str(obj.get("reason") or ""), condition=str(obj.get("condition") or ""),
            rollback=str(obj.get("rollback") or ""), evidence=dict(obj.get("evidence") or {}), raw=obj,
            state=state, events=evs))
    ghosts = len(set(events) - set(changes))
    bad += ghosts
    rows.sort(key=lambda r: (r.proposed_at, r.change_id))
    complaint = (f"{bad} line(s) of the change ledger could not be read and were left out" if bad else None)
    return LedgerRead(rows=tuple(rows), bad_lines=bad, complaint=complaint, path=path,
                      by_id={r.change_id: r for r in rows})


def read_ledger(data_dir: str | Path | None) -> LedgerRead:
    """Every change of the ledger with its events. Never raises. A missing file is an empty ledger with no complaint; an
    unreadable one is an empty ledger WITH a complaint (unknown is not "no changes")."""
    path = ledger_path(data_dir)
    if path is None:
        return LedgerRead()
    try:
        stat = path.stat()
    except FileNotFoundError:
        return LedgerRead(path=str(path))
    except OSError as exc:
        return LedgerRead(path=str(path), complaint=f"the change ledger could not be read ({type(exc).__name__})")
    key = str(path)
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _LOCK:
        cached = _CACHE.get(key)
        if cached is not None and (cached[0], cached[1]) == stamp:
            return cached[2]
    try:
        text = path.read_text(encoding="utf-8")
        result = _fold(text, key)
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        return LedgerRead(path=key, complaint=f"the change ledger could not be read ({type(exc).__name__})")
    with _LOCK:
        _CACHE[key] = (stamp[0], stamp[1], result)
    return result


def acknowledged_rows(data_dir: str | Path | None) -> tuple[dict[str, Ack], str | None]:
    """``({key: Ack}, complaint)``: for each key, the LATEST change (by the time it was written) that is ``written`` or
    ``live`` and of kind ``setting`` or ``retro``. Never raises."""
    read = read_ledger(data_dir)
    best: dict[str, tuple[dt.datetime, LedgerRow]] = {}
    for row in read.rows:
        if row.kind not in ACKNOWLEDGING_KINDS or row.state not in ACKNOWLEDGING_STATES or not row.key:
            continue
        stamp = row.written_at or row.proposed_at
        if row.key not in best or stamp >= best[row.key][0]:
            best[row.key] = (stamp, row)
    out = {key: Ack(key=key, value=row.new, change_id=row.change_id, strategy=row.strategy, proposed_day=row.day,
                    state=row.state, kind=row.kind) for key, (_, row) in best.items()}
    return out, read.complaint
