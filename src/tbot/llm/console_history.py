"""The durable per-day completion log neither nightly gate ever kept
(LLM-CONSOLE-HISTORY, 15 Nov 2026).

``daily_review_nightly.json``/``council_nightly.json`` each hold a single day's gate
state -- every write overwrites the last, so the moment a new day's outcome lands, the
prior day's is gone. Confirmed live on this host: the daily_review gate claimed success
through 2026-11-13 while the content board (``tbot.llm.daily_review_board``) had not
recorded a single new day since 2026-11-09, and nothing anywhere had kept a record of
that divergence either -- there was no history to check it against.

This module is the fix: one entry per market date, with the two gates' own statuses
tracked independently (``daily_review_status``, ``council_status``), each set only when
that mechanism's own gate concludes a REAL attempt -- never for a day that was skipped
(no session, already done, no credential before even trying), so a missing field on an
actual trading day is itself the signal something didn't run, never silently
indistinguishable from a weekend. Same atomic-write, dedup-by-day, ``MAX_DAYS``-capped
idiom :func:`tbot.llm.daily_review_board.board_text` already uses -- reused, not
reinvented.

WRITER / CYCLE: :mod:`tbot.llm.shadow`'s ``_ask_daily_review`` and ``_ask_council``,
each right after their own existing ``write_review_outcome``/``_write_council_outcome``
call -- never instead of it.
READER / VISIBLE: ``GET /api/llm_console``'s ``history`` field; nothing on the trading
path reads this file.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from tbot.llm.jev_board import write_atomic
from tbot.llm.jev_store import iso_et

__all__ = ["FIELDS", "FILENAME", "MAX_DAYS", "SCHEMA", "read_history", "record_outcome"]

FILENAME = "llm_console_history.json"
SCHEMA = 1
MAX_DAYS = 90
"""Mirrors tbot.llm.daily_review_board.MAX_DAYS exactly -- generous, never unbounded."""

FIELDS = ("daily_review_status", "council_status")
_STATUSES = ("ok", "failed")


def read_history(path: Path) -> list[dict]:
    """Day entries, oldest first, or ``[]`` for missing, unreadable, malformed, or of a
    schema this reader does not know. Never raises; a caller treats ``[]`` exactly like
    "nothing recorded yet"."""
    try:
        raw = Path(path).read_text()
    except OSError:
        return []
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return []
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return []
    days = doc.get("days")
    if not isinstance(days, list) or not all(isinstance(d, dict) for d in days):
        return []
    return days


def record_outcome(path: Path, day: dt.date, *, field: str, status: str,
                   now: dt.datetime) -> None:
    """Set exactly one of :data:`FIELDS` for ``day``, preserving whatever the OTHER
    field already held for that same date -- never clobbering a sibling mechanism's own
    already-recorded result. Creates the day's entry if this is the first field
    recorded for it. Raises on a bad ``field``/``status`` -- a caller mistake, never a
    silent no-op."""
    if field not in FIELDS:
        raise ValueError(f"unknown field {field!r}, must be one of {FIELDS}")
    if status not in _STATUSES:
        raise ValueError(f"status must be one of {_STATUSES}, got {status!r}")
    days = read_history(path)
    target = day.isoformat()
    kept = [d for d in days if d.get("market_date") != target]
    existing = next((d for d in days if d.get("market_date") == target), None)
    entry = dict(existing) if existing else {"market_date": target,
                                              "daily_review_status": None,
                                              "council_status": None}
    entry[field] = status
    kept.append(entry)
    kept.sort(key=lambda d: d.get("market_date", ""))
    doc = {"schema": SCHEMA, "written_at": iso_et(now), "days": kept[-MAX_DAYS:]}
    write_atomic(Path(path), json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=True) + "\n")
