"""The trade-advisory board: the one file this feature leaves for a reader.

TRADE-ADVISORY-PANEL, 9 Nov 2026 (revising TRADE-ADVISORY, 8 Nov 2026 -- see
:mod:`tbot.llm.jev_trade_view`'s docstring for the operator's own words and
the full design). A separate file from Jev's own news/drive board
(``llm_board.json``) and from the parameter council's board
(``llm_council_board.json``): a different writer cadence (every pass, inside
the real ``ARMED`` branch), a different purpose (one strategy's one
candidate, not a story or a parameter nudge), and -- like the council's
board -- a different consumer: **nothing on the trading path reads this
file.** It is informational only (``tests/
test_jev_trade_advisory_cannot_reach_the_live_desk.py`` enforces that
structurally), exactly the same guarantee
:mod:`tbot.llm.param_council_board`'s own docstring states for its board.

Written atomically by reusing :func:`tbot.llm.jev_board.write_atomic` -- the
identical temp-file-plus-``fsync``-plus-``os.replace`` pattern already used
and tested for the Jev news/drive board and the council's board, so a reader
never sees half a file.

**Schema bumped from 1 to 2, deliberately.** A single opinion (one
``status``/``review`` pair, one ``verdict``/``conviction`` choice each) has
no shape in common with a panel's (several models' own words, plus the
panel's aggregate verdict); reading an old schema-1 file as schema 2 would
silently misread a status word as part of a model's answer. Mirrors this
repository's own stated rule: "an edit to a question or to the state's shape
is a new version, so an old answer is never read as the new question's" --
applied here to the board's OWN shape. ``read_board`` already refuses
anything whose ``schema`` does not match exactly, so a restart after this
upgrade reads an old schema-1 board as "nothing asked yet" and simply re-asks
every candidate fresh under the panel path -- acceptable for an informational
board with no trading-path reader.

Each entry carries exactly what CLAUDE.md section 3 allows a model's answer
to carry: a closed word per question per model, and -- for display only --
the candidate's own strategy, right, dte and cycle; never a price, a size, a
quantity, a strike or a spot (none of those travelled to any model to begin
with; see :mod:`tbot.llm.jev_trade_view`). There is deliberately no numeric
confidence field anywhere in an entry, unlike the single-opinion version's
board: the panel path sends a raw chat prompt through
:mod:`tbot.llm.council_client`, never a
:class:`~tbot.llm.decision.DecisionRequest`, so there is no per-answer model-
reported probability of that kind to carry -- the same shape
:class:`tbot.llm.param_council.ParamCouncilAnswer` already has for the
parameter council's own panel.

**Plain values in, plain values out.** :func:`entry_for` takes already-
extracted closed words, never a
:class:`~tbot.llm.decision.DecisionReply`/:class:`~tbot.llm.decision.
DecisionAnswer` (this path never produces either of those types to begin
with -- it parses a raw chat reply through
:func:`tbot.llm.jev_trade_view.parse_panel_reply`).

WRITER / CYCLE: :mod:`tbot.llm.shadow`'s ``_ask_trade_advisory`` step, every
pass.
READER / VISIBLE: nothing on the trading path; a future dashboard panel, if
one is added, would read it the same way :mod:`tbot.llm.jev_board` is read
today.
RESTART: the file is the state; a restarted sidecar reads it back
(:func:`read_board`) to know which candidates it has already asked about, so
a restart does not need to re-derive that from the spend/quota ledger.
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
SCHEMA = 2
MAX_ENTRIES = 300


def _panel_entry(member: Mapping[str, object]) -> dict:
    """One model's row inside an entry's ``panel`` list: plain words only,
    never a price, size or dollar figure -- there is no field for any of
    them here to begin with."""
    return {
        "model": str(member.get("model", "")),
        "verdict": member.get("verdict"),
        "conviction": member.get("conviction"),
    }


def entry_for(*, subject: str, strategy: str, occ_symbol: str, right: str, dte: int | None,
             cycle_at: dt.datetime, panel_size: int, answered: int, aggregate_verdict: str,
             panel: Iterable[Mapping[str, object]], asked_at: dt.datetime) -> dict:
    """One board entry for one candidate, from already-extracted plain
    values. Never a price, size or dollar figure -- there is no field for any
    of them here to begin with (CLAUDE.md section 3).

    ``panel`` is already a list of plain ``{"model": ..., "verdict": ...,
    "conviction": ...}`` rows (never a ``DecisionReply``/``DecisionAnswer``);
    ``aggregate_verdict`` is one of
    :class:`tbot.llm.jev_trade_view.PanelVerdict`'s own values, computed by
    the caller and recorded as-is, never re-derived here.
    """
    return {
        "subject": str(subject),
        "strategy": str(strategy),
        "occ_symbol": str(occ_symbol),
        "right": "call" if str(right).strip().upper().startswith("C") else "put",
        "dte": dte,
        "cycle_at": iso_et(cycle_at),
        "panel_size": int(panel_size),
        "answered": int(answered),
        "aggregate_verdict": str(aggregate_verdict),
        "panel": [_panel_entry(member) for member in panel],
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
