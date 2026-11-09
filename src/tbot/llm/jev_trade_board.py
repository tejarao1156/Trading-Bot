"""The trade-advisory board: the one file this feature leaves for a reader.

TRADE-ADVISORY, 8 Nov 2026. A separate file from Jev's own news/drive board
(``llm_board.json``) and from the parameter council's board
(``llm_council_board.json``): a different writer cadence (every pass, inside
the real ``ARMED`` branch), a different purpose (one strategy's one candidate,
not a story or a parameter nudge), and -- like the council's board -- a
different consumer: **nothing on the trading path reads this file.** It is
informational only (``tests/
test_jev_trade_advisory_cannot_reach_the_live_desk.py`` enforces that
structurally), exactly the same guarantee
:mod:`tbot.llm.param_council_board`'s own docstring states for its board.

Written atomically by reusing :func:`tbot.llm.jev_board.write_atomic` -- the
identical temp-file-plus-``fsync``-plus-``os.replace`` pattern already used
and tested for the Jev news/drive board and the council's board, so a reader
never sees half a file.

Each entry carries exactly what CLAUDE.md section 3 allows a model's answer
to carry: a closed word per question, the model's own confidence number
(recorded, never applied), and -- for display only -- the candidate's own
strategy, right, dte and cycle; never a price, a size, a quantity, a strike or
a spot (none of those travelled to the model to begin with; see
:mod:`tbot.llm.jev_trade_view`).

**Plain values in, plain values out.** :func:`entry_for` takes already-
extracted closed words and confidence numbers, never a
:class:`~tbot.llm.decision.DecisionReply`/:class:`~tbot.llm.decision.
DecisionAnswer`: the one place that may read a model's own answer object by
name is :mod:`tbot.llm.decision` itself and the sidecar that calls it
(:mod:`tbot.llm.shadow`, exempt by its own filename) -- ``tests/
test_llm_decision_client.py``'s ``test_a_model_probability_became_an_input``
enforces this across the whole repository by text, not by trusting an import
list, so this module simply never needs the exemption: the extraction happens
once, in ``shadow.py``, before this function is ever called.

WRITER / CYCLE: :mod:`tbot.llm.shadow`'s ``_ask_trade_advisory`` step, every
pass.
READER / VISIBLE: nothing on the trading path; a future dashboard panel, if
one is added, would read it the same way :mod:`tbot.llm.jev_board` is read
today.
RESTART: the file is the state; a restarted sidecar reads it back
(:func:`read_board`) to know which candidates it has already asked about, so
a restart does not need to re-derive that from the spend ledger.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from tbot.llm.jev_board import write_atomic
from tbot.llm.jev_store import iso_et

__all__ = [
    "BOARD_FILENAME",
    "MAX_ENTRIES",
    "SCHEMA",
    "board_text",
    "entry_for",
    "read_board",
    "write_board",
]

BOARD_FILENAME = "llm_trade_board.json"
SCHEMA = 1
MAX_ENTRIES = 300


def _answer_fields(choice: str | None, confidence: float | None) -> dict:
    """``{"choice": ..., "confidence": ...}``. Both ``None`` when there is no
    answer to show (a REVIEW/REFUSED reply, or a question that reply did not
    answer) -- never a silent default of any kind."""
    return {
        "choice": choice,
        "confidence": round(confidence, 2) if isinstance(confidence, float) else None,
    }


def entry_for(*, subject: str, strategy: str, occ_symbol: str, right: str, dte: int | None,
             cycle_at: dt.datetime, status: str, review: str | None,
             verdict_choice: str | None, verdict_confidence: float | None,
             conviction_choice: str | None, conviction_confidence: float | None,
             asked_at: dt.datetime) -> dict:
    """One board entry, from already-extracted plain values. Never a price,
    size or dollar figure -- there is no field for any of them here to begin
    with (CLAUDE.md section 3)."""
    return {
        "subject": str(subject),
        "strategy": str(strategy),
        "occ_symbol": str(occ_symbol),
        "right": "call" if str(right).strip().upper().startswith("C") else "put",
        "dte": dte,
        "cycle_at": iso_et(cycle_at),
        "status": str(status),
        "review": str(review) if review is not None else None,
        "verdict": _answer_fields(verdict_choice, verdict_confidence),
        "conviction": _answer_fields(conviction_choice, conviction_confidence),
        "asked_at": iso_et(asked_at),
    }


def board_text(entries: Iterable[Mapping], *, now: dt.datetime) -> str:
    rows = list(entries)
    rows.sort(key=lambda e: str(e.get("asked_at", "")), reverse=True)
    doc = {"schema": SCHEMA, "written_at": iso_et(now), "entries": rows[:MAX_ENTRIES]}
    return json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=True) + "\n"


def write_board(path: Path, entries: Iterable[Mapping], *, now: dt.datetime) -> None:
    """Build and atomically write the board. Raises on an unwritable
    directory; the caller (``tbot.llm.shadow``) records that rather than
    raising further."""
    write_atomic(Path(path), board_text(entries, now=now))


def read_board(path: Path) -> list[dict] | None:
    """The board's entries, or ``None`` when the file is missing, unreadable,
    malformed or of a schema this reader does not know. Never raises; a
    caller treats ``None`` exactly like "nothing asked yet"."""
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
