"""The board file: the one thing the sidecar leaves where the trading path can read.

The sidecar answers questions about stories and about the tape; the trading loop
must never wait on it and never open its database. The only bridge is one small
JSON file, ``llm_board.json`` in the data directory, written by the sidecar and
read (by :mod:`tbot.risk.jev_hook`, which cannot import this package) without a
lock and without a wait.

Why a file written this way, and not a database or a socket:

* **Atomic.** The file is built in a temporary file in the SAME directory, flushed
  and ``fsync``-ed, then moved over the board with ``os.replace``, and the
  directory is synced. A reader sees the previous complete file or the new complete
  file, never half of one: a crash between the write and the rename leaves the old
  board untouched (``test_the_sidecar_wrote_a_half_file_the_loop_read``).
* **Small and bounded.** At most :data:`MAX_ENTRIES` answered views, newest first,
  only today's and yesterday's. A reader caps what it will read, so a runaway file
  can never stall a cycle.
* **Only what a refusal needs.** Each entry carries ``subject``, ``phase``,
  ``kind``, ``word``, ``confidence`` (the model's integer, shown and never read by
  the rule) and ``asked_at`` (Eastern, timezone-aware). There is no price, size,
  limit or contract anywhere in it, because the model has no field for one.
* **Stale is visible.** ``written_at`` is rewritten every pass, so a dead sidecar
  shows as an old stamp on the dashboard; the rule uses each entry's own
  ``asked_at``, so a live sidecar that stopped ANSWERING cannot keep an old verdict
  alive either.

The reader's constants (:data:`BOARD_FILENAME`, :data:`SCHEMA`, the field names)
are repeated in :mod:`tbot.risk.jev_hook` because the model layer and the trading
path may not import each other (``tests/test_model_layer_import_boundary.py``);
``tests/test_jev_board_contract.py`` imports both and fails if they drift.

WRITER / CYCLE: :mod:`tbot.llm.shadow`, at the end of every pass (30 s in session,
60 s outside) and after every answered view.
READER / VISIBLE: :mod:`tbot.risk.jev_hook` (rule R19 and the dashboard's model
readout).
RESTART: the file is the state; a restarted sidecar rebuilds it from its own table
on the first pass, and a missing or old file means "no view", never "no".
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

from tbot.llm.jev_store import iso_et
from tbot.market_calendar import ET

__all__ = [
    "BOARD_FILENAME",
    "ENTRY_FIELDS",
    "MAX_ENTRIES",
    "SCHEMA",
    "board_text",
    "write_atomic",
    "write_board",
]

BOARD_FILENAME = "llm_board.json"
SCHEMA = 1
MAX_ENTRIES = 48
ENTRY_FIELDS = ("subject", "phase", "kind", "word", "confidence", "asked_at")


def _plain_numbers(source: Mapping | None, keys: tuple[str, ...]) -> dict | None:
    """A small dict of the named integer and text fields, or ``None``. Nothing else
    from ``source`` is ever copied onto the board."""
    if not source:
        return None
    out: dict = {}
    for key in keys:
        value = source.get(key)
        if isinstance(value, (bool, int)):
            out[key] = value
        elif isinstance(value, str):
            out[key] = value[:80]
    return out


def board_text(rows: Iterable[Mapping], *, now: dt.datetime, state: str, reason: str,
               drive_date: dt.date | None, next_ordinal: int | None,
               record: Mapping | None = None, counts: Mapping | None = None) -> str:
    """The board as text. ``rows`` are answered view rows (dicts); only the fields
    in :data:`ENTRY_FIELDS` are kept, newest first, at most :data:`MAX_ENTRIES`.
    ``record`` and ``counts`` are display only (the dashboard reads them; the
    refusal rule never does)."""
    entries = []
    for row in rows:
        if row.get("status") != "ANSWERED" or row.get("word") is None:
            continue
        entries.append({
            "subject": str(row["subject"]), "phase": str(row["phase"]),
            "kind": str(row["kind"]), "word": str(row["word"]),
            "confidence": int(row["confidence"]), "asked_at": str(row["asked_at"])})
    entries.sort(key=lambda e: e["asked_at"], reverse=True)
    doc = {
        "schema": SCHEMA,
        "written_at": iso_et(now),
        "state": str(state)[:40],
        "reason": str(reason)[:200],
        "drive": ({"market_date": drive_date.isoformat(), "next_ordinal": int(next_ordinal)}
                  if drive_date is not None and next_ordinal is not None else None),
        "entries": entries[:MAX_ENTRIES],
        "record": _plain_numbers(record, ("scored", "right", "wrong", "unresolved",
                                          "sufficient", "text")),
        "counts": _plain_numbers(counts, ("ANSWERED", "MISSED", "PENDING")),
    }
    return json.dumps(doc, ensure_ascii=True, indent=1, sort_keys=True) + "\n"


def write_atomic(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` so a reader never sees half of it.

    Temporary file in the same directory (a rename across filesystems is not
    atomic), ``fsync`` before the rename, the directory synced after. On any
    failure the temporary file is removed and the previous board is untouched.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass            # the rename is already durable enough for a board; best effort


def write_board(path: Path, rows: Iterable[Mapping], *, now: dt.datetime, state: str,
                reason: str = "", drive_date: dt.date | None = None,
                next_ordinal: int | None = None, record: Mapping | None = None,
                counts: Mapping | None = None) -> None:
    """Build and atomically write the board. Raises on an unwritable directory; the
    caller records that and the next pass tries again (a cycle never raises)."""
    cutoff = now.astimezone(ET).date() - dt.timedelta(days=1)
    recent = [r for r in rows
              if str(r.get("market_date", "")) >= cutoff.isoformat()]
    write_atomic(path, board_text(recent, now=now, state=state, reason=reason,
                                  drive_date=drive_date, next_ordinal=next_ordinal,
                                  record=record, counts=counts))
