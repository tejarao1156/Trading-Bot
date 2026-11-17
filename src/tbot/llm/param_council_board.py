"""The council's board: the one file the council leaves for anyone else to read.

A separate file from Jev's own board (``llm_board.json``): a different cadence
(once a trading day, not every pass), a different consumer (no trading-path rule
reads this one; it is informational, mirroring how ``tbot.learning.
parameter_tuner`` is described in CLAUDE.md section 5 as propose-only), and a
different shape. Written atomically by reusing
:func:`tbot.llm.jev_board.write_atomic` -- the identical temp-file-plus-``fsync``-
plus-``os.replace`` pattern, so a reader never sees half a file.

Each entry's ``current_value`` and ``proposed_value`` are echoed back VERBATIM
from the proposal row that was actually reviewed (never from the prompt, which
never carried them -- see :mod:`tbot.llm.param_council`). This is what lets a
later reader tell a verdict that is still current from one a newer, different
proposal has made stale: :func:`matches_reviewed_proposal` is that comparison,
used here to skip re-asking an unchanged pending proposal on a later night, and
documented for the sandbox-testing module (a different, parallel group's build)
to reuse an equivalent check on its own side before it ever treats an old verdict
as still current.

WRITER / CYCLE: :mod:`tbot.llm.shadow`'s ``_ask_council`` step, at most once per
trading day.
READER / VISIBLE: nothing in the trading path reads this file (it is propose-only,
like the table that feeds it); a later dashboard tab (a separate group's build) and
:func:`matches_reviewed_proposal`'s own caller here read it.
RESTART: the file is the state; a restarted sidecar that has already run the
council today does not re-ask (the nightly state file in
:mod:`tbot.llm.shadow`), and one that has not simply runs once, same as any other
day.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from tbot.llm.jev_board import write_atomic
from tbot.llm.jev_store import iso_et
from tbot.llm.param_council import AggregateVerdict, ParamCouncilAnswer, Verdict

__all__ = [
    "BOARD_FILENAME",
    "MAX_ENTRIES",
    "SCHEMA",
    "board_text",
    "council_entry",
    "matches_reviewed_proposal",
    "merge_scoped_entries",
    "read_board",
    "write_board",
]

BOARD_FILENAME = "llm_council_board.json"
SCHEMA = 1
MAX_ENTRIES = 500
"""Generous: one entry per (strategy, key) pending proposal, not per view asked."""


def _answer_row(model_id: str, answer: ParamCouncilAnswer) -> dict:
    """One model's whole reply, all five questions, as plain JSON-safe values.

    ``verdict``/``category``/``severity``/``reason`` are question 1, unchanged
    since this board's first build. ``evidence_*``/``overfit_*``/``conflict_*``/
    ``magnitude_*`` (added 8 Nov 2026) are questions 2 through 5 -- each an
    enum's ``.value`` (a plain string), a :class:`~tbot.llm.param_council.
    Confidence`'s ``.value`` and a capped reason string, never anything else:
    the same "plain ``str``/``int``/``float``/``bool``/``None`` only" rule this
    board already holds question 1 to (``tests/
    test_param_council_board_is_plain_values.py``).
    """
    return {"model_id": str(model_id), "verdict": answer.verdict.value,
            "category": answer.category.value, "severity": answer.severity.value,
            "reason": answer.reason,
            "evidence_strength": answer.evidence.choice.value,
            "evidence_confidence": answer.evidence.confidence.value,
            "evidence_reason": answer.evidence.reason,
            "overfit_risk": answer.overfit.choice.value,
            "overfit_confidence": answer.overfit.confidence.value,
            "overfit_reason": answer.overfit.reason,
            "conflict_check": answer.conflict.choice.value,
            "conflict_confidence": answer.conflict.confidence.value,
            "conflict_reason": answer.conflict.reason,
            "magnitude_check": answer.magnitude.choice.value,
            "magnitude_confidence": answer.magnitude.confidence.value,
            "magnitude_reason": answer.magnitude.reason}


def council_entry(*, review_id: str, strategy: str, key: str, current_value: float,
                  proposed_value: float, proposed_at: dt.datetime,
                  verdict: AggregateVerdict, panel_asked: int,
                  all_answers: Sequence[tuple[str, ParamCouncilAnswer]],
                  reviewed_at: dt.datetime) -> dict:
    """One board entry, in the documented shape.

    ``all_answers`` is every model that ANSWERED (received a reply at all), never
    only the ones that objected; ``objections`` is filled from the subset whose
    verdict was OBJECTS. ``current_value`` and ``proposed_value`` are the exact
    values the panel's prompts were built from, for later staleness matching.
    """
    answers: list[dict] = []
    objections: list[dict] = []
    for model_id, answer in all_answers:
        row = _answer_row(model_id, answer)
        answers.append(row)
        if answer.verdict is Verdict.OBJECTS:
            objections.append(row)
    return {
        "review_id": str(review_id),
        "strategy": str(strategy),
        "key": str(key),
        "current_value": float(current_value),
        "proposed_value": float(proposed_value),
        "proposed_at": iso_et(proposed_at),
        "verdict": verdict.value,
        "panel_asked": int(panel_asked),
        "panel_answered": len(answers),
        "objections": objections,
        "all_answers": answers,
        "reviewed_at": iso_et(reviewed_at),
    }


def matches_reviewed_proposal(entry: Mapping, *, current_value: float,
                              proposed_value: float) -> bool:
    """Whether a prior board ``entry`` was reviewed against EXACTLY these values.

    ``True`` only on an exact match of both echoed values; ``False`` -- stale, not
    yet reviewed -- on any mismatch AND on anything unreadable (a missing key, a
    value that is not a number): a reader must never treat a malformed or
    mismatched entry as "already reviewed". A different, parallel group's
    sandbox-testing module needs the identical check before it treats any stored
    council verdict as still current for a proposal it is about to test; this
    function, not a hand-rolled equivalent, is the one to call (or to port
    exactly, since it may not import this package either).
    """
    try:
        return (float(entry["current_value"]) == float(current_value)
                and float(entry["proposed_value"]) == float(proposed_value))
    except (KeyError, TypeError, ValueError):
        return False


def board_text(entries: Iterable[Mapping], *, now: dt.datetime) -> str:
    doc = {"schema": SCHEMA, "written_at": iso_et(now), "entries": list(entries)[:MAX_ENTRIES]}
    return json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=True) + "\n"


def merge_scoped_entries(prior: Sequence[Mapping] | None, fresh: Iterable[Mapping], *,
                         scope: str) -> list[Mapping]:
    """The board a pass that reviewed ONLY strategy ``scope`` must write (G11, 17 Nov 2026).

    Every ``prior`` entry that does not name ``scope`` is kept exactly as it was, with its own
    ``reviewed_at``, in its old order. Every ``prior`` entry that names ``scope`` is dropped
    and replaced by ``fresh``, the entries this pass built for it. An entry that names no
    strategy cannot be shown to belong to ``scope``, so it is kept. ``prior`` ``None`` (a
    missing or unreadable board, see :func:`read_board`) is a fresh board: just ``fresh``.

    Writing ``fresh`` alone, as a named click once did, erased every other strategy's entry
    until the next normal run. An unscoped pass does not call this: it writes the whole board
    from what is pending.
    """
    kept = [e for e in (prior or ()) if not (isinstance(e, Mapping)
                                             and e.get("strategy") == scope)]
    return [*kept, *fresh]


def write_board(path: Path, entries: Iterable[Mapping], *, now: dt.datetime) -> None:
    """Build and atomically write the board. Raises on an unwritable directory;
    the caller (``tbot.llm.shadow``) records that rather than raising further."""
    write_atomic(Path(path), board_text(entries, now=now))


def read_board(path: Path) -> list[dict] | None:
    """The board's entries, or ``None`` when it is missing, unreadable, malformed
    or of a schema this reader does not know. Never raises; a caller treats
    ``None`` exactly like "no prior review exists"."""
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
    entries = doc.get("entries")
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        return None
    return entries
