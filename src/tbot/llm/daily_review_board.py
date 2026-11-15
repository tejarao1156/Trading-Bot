"""The daily review's board and its once-a-day gate state.

A separate file from Jev's own board and from the parameter-tuning council's own
``llm_council_board.json`` (:mod:`tbot.llm.param_council_board`): a different shape (a
log of DAYS, not a snapshot of the latest verdict per pending key -- each day's own
entry is appended once and never revised, because "today's review" has no later state to
converge on the way a pending proposal does) and a different consumer (a new, read-only
dashboard panel; nothing on the trading path reads this file).

Written atomically by reusing :func:`tbot.llm.jev_board.write_atomic` -- the identical
temp-file-plus-``fsync``-plus-``os.replace`` pattern every other board in this package
already uses, so a reader never sees half a file.

**Token tracking, required by the operator's own words ("keep a track of the tokens...
use that less number").** Every day's entry carries the input/output token total of
every call THAT day made (summed from each call's own :class:`~tbot.llm.
daily_review_client.ReviewReply`, never guessed), so :func:`rolling_token_total` can
answer "how many tokens this week" by summing the last few days' own entries -- a
running total that was nowhere in this package before this module (confirmed by reading
``_council_ask_panel``'s own call site: it books ``tokens=0`` into the quota ledger,
unconditionally, so the council's own calls have never had a real count to roll up).

WRITER / CYCLE: :mod:`tbot.llm.shadow`'s ``_ask_daily_review`` step, at most once per
trading day, after the session's close.
READER / VISIBLE: nothing in the trading path reads this file; ``GET /api/llm_console``
(LLM-CONSOLE, 13 Nov 2026) and this module's own :func:`rolling_token_total`.
RESTART: the gate state file (:func:`read_review_outcome`/:func:`write_review_outcome`)
is the state; a restarted sidecar that has already reviewed today (status ``"ok"``, or
``"failed"`` with every allowed attempt already spent) does not re-run.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.llm.jev_board import write_atomic
from tbot.llm.jev_store import iso_et

__all__ = [
    "BOARD_FILENAME",
    "MAX_DAYS",
    "SCHEMA",
    "STATE_FILENAME",
    "ReviewOutcome",
    "board_text",
    "day_entry",
    "day_token_total",
    "read_board",
    "read_review_outcome",
    "rolling_token_total",
    "strategy_entry",
    "write_board",
    "write_review_outcome",
]

BOARD_FILENAME = "llm_daily_review_board.json"
STATE_FILENAME = "daily_review_nightly.json"
SCHEMA = 1
MAX_DAYS = 90
"""Generous: one entry per trading day, kept long enough for a weekly and a monthly
rollup with room to spare, never so long the file grows without bound."""

DEFAULT_ROLLING_TRADING_DAYS = 7


def _trades_answer_row(model_id: str, verdict: str, category: str, severity: str,
                       reason: str) -> dict:
    """One model's answer to the trades-reasonable question, in
    ``tbot.llm.param_council.ParamCouncilAnswer``'s own shape (verdict/category/
    severity/reason) -- the question reuses that module's types directly
    (:mod:`tbot.llm.daily_review`), so the board row mirrors them directly too,
    rather than inventing a parallel "conviction" field neither the question nor
    its answer type actually carries."""
    return {"model_id": str(model_id), "verdict": str(verdict), "category": str(category),
            "severity": str(severity), "reason": str(reason)}


def _funnel_answer_row(model_id: str, verdict: str, reason: str) -> dict:
    """One model's answer to the funnel (entry-too-strict) question, in
    ``tbot.agents.schemas.YesNo``'s own shape (verdict/reason, no category or
    severity -- that triple is the OTHER question's vocabulary, not this one's)."""
    return {"model_id": str(model_id), "verdict": str(verdict), "reason": str(reason)}


def strategy_entry(*, strategy: str, trades_today: int,
                   trades_verdict: str | None = None, trades_panel_asked: int = 0,
                   trades_all_answers: Sequence[tuple[str, str, str, str, str]] = (),
                   funnel_verdict: str | None = None, funnel_panel_asked: int = 0,
                   funnel_all_answers: Sequence[tuple[str, str, str]] = ()) -> dict:
    """One strategy's row in one day's entry.

    ``trades_all_answers``: ``(model_id, verdict, category, severity, reason)``
    tuples (``tbot.llm.param_council.ParamCouncilAnswer``'s own fields).
    ``funnel_all_answers``: ``(model_id, verdict, reason)`` tuples
    (``tbot.agents.schemas.YesNo``'s own shape). Both are omitted (``()``) and
    ``*_verdict=None`` when that question was not asked today (``questions_for``
    decided it did not apply). ``asked`` is read off ``verdict is not None`` rather
    than off the answers list, because an asked question whose panel came back
    INSUFFICIENT_PANEL still has a verdict string and zero or more answers -- it
    was still asked.
    """
    return {
        "strategy": str(strategy),
        "trades_today": int(trades_today),
        "trades_question": {
            "asked": trades_verdict is not None,
            "verdict": trades_verdict,
            "panel_asked": int(trades_panel_asked),
            "panel_answered": len(trades_all_answers),
            "all_answers": [_trades_answer_row(*row) for row in trades_all_answers],
        },
        "funnel_question": {
            "asked": funnel_verdict is not None,
            "verdict": funnel_verdict,
            "panel_asked": int(funnel_panel_asked),
            "panel_answered": len(funnel_all_answers),
            "all_answers": [_funnel_answer_row(*row) for row in funnel_all_answers],
        },
    }


def day_entry(*, market_date: dt.date, reviewed_at: dt.datetime, strategies: Iterable[Mapping],
             input_tokens: int, output_tokens: int, calls: int) -> dict:
    """One day's whole entry: every strategy's row plus that day's own token total."""
    return {
        "market_date": market_date.isoformat(),
        "reviewed_at": iso_et(reviewed_at),
        "strategies": list(strategies),
        "tokens": {"input_tokens": int(input_tokens), "output_tokens": int(output_tokens),
                   "calls": int(calls)},
    }


def board_text(days: Iterable[Mapping], *, now: dt.datetime) -> str:
    doc = {"schema": SCHEMA, "written_at": iso_et(now), "days": list(days)[-MAX_DAYS:]}
    return json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=True) + "\n"


def write_board(path: Path, days: Iterable[Mapping], *, now: dt.datetime) -> None:
    """Build and atomically write the board. Raises on an unwritable directory; the
    caller (``tbot.llm.shadow``) records that rather than raising further."""
    write_atomic(Path(path), board_text(days, now=now))


def read_board(path: Path) -> list[dict] | None:
    """The board's day entries, oldest first, or ``None`` when the file is missing,
    unreadable, malformed or of a schema this reader does not know. Never raises; a
    caller treats ``None`` exactly like "no prior review exists"."""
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


def day_token_total(days: Iterable[Mapping], market_date: dt.date) -> tuple[int, int] | None:
    """``(input_tokens, output_tokens)`` for the one day entry matching ``market_date``,
    or ``None`` when no entry for that day exists (never ``(0, 0)`` guessed)."""
    target = market_date.isoformat()
    for entry in days:
        if entry.get("market_date") != target:
            continue
        tokens = entry.get("tokens")
        if not isinstance(tokens, dict):
            return None
        in_tok, out_tok = tokens.get("input_tokens"), tokens.get("output_tokens")
        if isinstance(in_tok, int) and isinstance(out_tok, int):
            return in_tok, out_tok
        return None
    return None


def rolling_token_total(days: Iterable[Mapping], *, as_of: dt.date,
                        trading_days: int = DEFAULT_ROLLING_TRADING_DAYS) -> tuple[int, int]:
    """The sum of every recorded day entry at or before ``as_of``, over the most recent
    ``trading_days`` entries the board actually holds (a holiday or an outage that left
    no entry simply is not counted, never estimated). A missing or malformed per-day
    token block contributes 0 for that one day, never aborting the whole sum."""
    target = as_of.isoformat()
    eligible = [d for d in days if isinstance(d.get("market_date"), str)
               and d["market_date"] <= target]
    eligible.sort(key=lambda d: d["market_date"])
    window = eligible[-trading_days:] if trading_days > 0 else eligible
    total_in = total_out = 0
    for entry in window:
        tokens = entry.get("tokens")
        if not isinstance(tokens, dict):
            continue
        in_tok, out_tok = tokens.get("input_tokens"), tokens.get("output_tokens")
        if isinstance(in_tok, int):
            total_in += in_tok
        if isinstance(out_tok, int):
            total_out += out_tok
    return total_in, total_out


# ------------------------------------------------------------- the once-a-day gate
@dataclass(frozen=True, slots=True)
class ReviewOutcome:
    """CONSOLE-RELIABILITY (13 Nov 2026): the richer gate state that replaces a bare
    date for ``_ask_daily_review``'s own decision of whether today is genuinely done.

    ``status`` is ``"ok"`` (a real attempt actually succeeded) or ``"failed"`` (every
    attempt so far raised). ``attempts`` is how many real attempts have been made today
    -- the caller stops retrying once this reaches its own cap, never retrying forever.
    ``last_error`` is the failing exception's own type name, never a guess, ``None`` on
    a success. A day that read as plain "done" under the OLD schema (no status field at
    all -- :func:`write_review_state`'s own shape) is read back as a successful,
    single-attempt day, matching that schema's own historical meaning exactly: writing
    state at all, unconditionally, used to mean done.
    """

    date: dt.date
    status: str
    attempts: int
    last_error: str | None


def read_review_outcome(path: Path) -> ReviewOutcome | None:
    """Today's real gate outcome, or ``None`` for "never touched" and for anything
    unreadable -- read as "not due yet is unproven", the same posture
    :func:`read_review_state` already takes, so a caller that cannot read this file
    tries again rather than silently skipping a day it never actually ran on."""
    try:
        text = Path(path).read_text()
    except OSError:
        return None
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    raw = doc.get("last_review_date")
    if not isinstance(raw, str):
        return None
    try:
        day = dt.date.fromisoformat(raw)
    except ValueError:
        return None
    status = doc.get("status")
    if status is None:
        # The old, pre-CONSOLE-RELIABILITY shape: writing this file at all meant done,
        # on the first and only attempt -- read back as exactly that, not a guess.
        return ReviewOutcome(date=day, status="ok", attempts=1, last_error=None)
    if status not in ("ok", "failed"):
        return None
    attempts = doc.get("attempts")
    if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 1:
        return None
    last_error = doc.get("last_error")
    if last_error is not None and not isinstance(last_error, str):
        return None
    return ReviewOutcome(date=day, status=status, attempts=attempts, last_error=last_error)


def write_review_outcome(path: Path, day: dt.date, *, status: str, attempts: int,
                         last_error: str | None) -> None:
    """Atomically, via the same helper every other board in this package already uses.

    Always carries ``last_review_date`` too (the old key, same meaning: the day this
    state belongs to), so this file stays readable by anything that only ever knew the
    old, bare-date shape.
    """
    if status not in ("ok", "failed"):
        raise ValueError(f"status must be 'ok' or 'failed', got {status!r}")
    doc = {"schema": 2, "last_review_date": day.isoformat(), "status": status,
           "attempts": int(attempts), "last_error": last_error}
    write_atomic(Path(path), json.dumps(doc) + "\n")
