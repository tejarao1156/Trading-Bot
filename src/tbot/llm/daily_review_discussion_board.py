"""The open-discussion board: one free-text log of days, separate from
:mod:`tbot.llm.daily_review_board`'s own closed-question board.

A separate file, not a new field on the closed-question board's own entry, for the
same reason that board is itself a separate file from Jev's and the parameter
council's: a different shape (free text per model, not a verdict/category/severity
triple) and a different question on the same cadence. Written atomically by reusing
:func:`tbot.llm.jev_board.write_atomic`, exactly like every other board in this
package.

**Yesterday's note, read back.** :func:`prior_note_for` is this package's one reader
that looks BACKWARD across days for the SAME strategy -- every other board here only
ever gets written to and read forward (today's entry, or everything for a rollup). It
returns the first model's own reply text from the most recent PRIOR day that strategy
was discussed, capped, for :mod:`tbot.llm.daily_review_discussion`'s own ``prior_note``
parameter. "The first model" is an arbitrary but stable choice (never the whole panel's
answers, which would make the fed-forward note grow with the panel size); which model
answered first is not meaningful here, only that one representative note, not all of
them, crosses the day boundary.

WRITER / CYCLE: :mod:`tbot.llm.shadow`'s ``_ask_daily_review`` step, at most once per
trading day, after the session's close -- the same call that writes
:mod:`tbot.llm.daily_review_board`'s own entry.
READER / VISIBLE: nothing in the trading path reads this file; a future read-only
dashboard panel, and this module's own :func:`prior_note_for`.
RESTART: no state of its own; the gate state daily_review_board.py already owns covers
this board too (one caller, one gate).
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from tbot.llm.daily_review_discussion import PRIOR_NOTE_MAX_CHARS, DiscussionReply
from tbot.llm.jev_board import write_atomic
from tbot.llm.jev_store import iso_et

__all__ = [
    "BOARD_FILENAME",
    "MAX_DAYS",
    "SCHEMA",
    "board_text",
    "day_entry",
    "prior_note_for",
    "read_board",
    "strategy_entry",
    "write_board",
]

BOARD_FILENAME = "llm_daily_discussion_board.json"
SCHEMA = 1
MAX_DAYS = 90
"""Mirrors :data:`tbot.llm.daily_review_board.MAX_DAYS` exactly, for the same reason."""


def _reply_row(reply: DiscussionReply) -> dict:
    return {"model_id": reply.model_id, "text": reply.text}


def strategy_entry(*, strategy: str, trades_today: int, fires_today: int | None,
                   panel_asked: int, replies: Sequence[DiscussionReply],
                   rounds_run: int = 1) -> dict:
    """One strategy's row in one day's discussion entry. ``fires_today`` is
    ``None`` for a strategy whose funnel this package cannot read (strategy_space,
    read from its own shadow book by a caller of this module) -- never a guessed
    zero.

    ``rounds_run`` (MULTI-ROUND-DISCUSSION, 9 Nov 2026): how many rounds
    :func:`tbot.llm.daily_review_discussion.run_discussion_rounds` actually ran for this
    strategy today -- ``1`` by default, the correct value for a caller that never runs more
    than one round (unchanged behaviour for any such caller)."""
    return {
        "strategy": str(strategy),
        "trades_today": int(trades_today),
        "fires_today": None if fires_today is None else int(fires_today),
        "panel_asked": int(panel_asked),
        "panel_answered": len(replies),
        "replies": [_reply_row(r) for r in replies],
        "rounds_run": int(rounds_run),
    }


def day_entry(*, market_date: dt.date, reviewed_at: dt.datetime,
             strategies: Iterable[Mapping]) -> dict:
    return {"market_date": market_date.isoformat(), "reviewed_at": iso_et(reviewed_at),
            "strategies": list(strategies)}


def board_text(days: Iterable[Mapping], *, now: dt.datetime) -> str:
    doc = {"schema": SCHEMA, "written_at": iso_et(now), "days": list(days)[-MAX_DAYS:]}
    return json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=True) + "\n"


def write_board(path: Path, days: Iterable[Mapping], *, now: dt.datetime) -> None:
    """Build and atomically write the board. Raises on an unwritable directory; the
    caller (``tbot.llm.shadow``) records that rather than raising further."""
    write_atomic(Path(path), board_text(days, now=now))


def read_board(path: Path) -> list[dict] | None:
    """The board's day entries, oldest first, or ``None`` for missing/unreadable/
    malformed/wrong-schema -- a caller treats ``None`` exactly like "no prior
    discussion exists"."""
    try:
        raw = Path(path).read_text()
    except OSError:
        return None
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return None
    days = doc.get("days")
    if not isinstance(days, list) or not all(isinstance(d, dict) for d in days):
        return None
    return days


def prior_note_for(days: Iterable[Mapping], strategy: str, *, before: dt.date) -> str | None:
    """The most recent day strictly before ``before`` that has a discussion entry
    for ``strategy`` with at least one reply: that reply's own text, capped at
    :data:`tbot.llm.daily_review_discussion.PRIOR_NOTE_MAX_CHARS`. ``None`` when no
    such day exists -- never a guessed or synthesised note."""
    target = before.isoformat()
    candidates = [d for d in days if isinstance(d.get("market_date"), str)
                 and d["market_date"] < target]
    candidates.sort(key=lambda d: d["market_date"], reverse=True)
    for entry in candidates:
        rows = entry.get("strategies")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or row.get("strategy") != strategy:
                continue
            replies = row.get("replies")
            if isinstance(replies, list) and replies:
                first = replies[0]
                if isinstance(first, dict) and isinstance(first.get("text"), str):
                    return first["text"][:PRIOR_NOTE_MAX_CHARS]
    return None
