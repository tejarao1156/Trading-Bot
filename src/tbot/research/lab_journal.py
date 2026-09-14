"""The Strategy Lab's event log: append one line, never rewrite the file.

Every other durable record in this project is small enough to rewrite whole —
the lessons file, the calibration, the trial registry. This one is not, and the
arithmetic says so plainly. A 60-second loop over a 6.5-hour session is 390
cycles a day; twenty-four books each writing entries, exits, skips, refusals and
a heartbeat is on the order of ten thousand rows a day, and the run is two
weeks.
Rewriting the whole file on every append makes the work quadratic in the number
of rows: by the end of the run each cycle would serialise everything the lab had
ever done in order to add one line to it, inside a cycle budget that already
spends fifteen minutes' worth of Cboe delay before it starts.

So this appends. The cost of that choice is that the file is never rewritten to
remove anything, which is the right trade for an experiment log — a record you
can prune is a record whose absences you cannot audit.

Two properties are load bearing.

**Idempotent on a natural key.** Every row carries a ``key`` derived from the
book, the event and the minute. A retried cycle, a restart mid-write or a replay
cannot produce a second row for the same observation, and a duplicated fill
would double-count a position in the leaderboard the readiness gate then grades.

**Replay is pure.** :meth:`LabJournal.rows` returns what was written and calls
nothing. Rebuilding a book from its log must never place an order.

A truncated final line is dropped with a warning rather than raising. Appending
is not atomic against a crash mid-line, and a log that refuses to load because
its last row is half-written is a log that loses everything before it too.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

__all__ = ["LabJournal"]


@dataclass
class LabJournal:
    """Append-only rows on local disk, keyed for idempotency.

    ``path`` of ``None`` keeps the log in memory, which is what the tests and a
    dry evaluation use. Local disk is the primary store either way; nothing here
    reaches a network.
    """

    path: Path | None = None
    _rows: list[dict] = field(default_factory=list)
    _keys: set[str] = field(default_factory=set)
    _loaded: bool = False

    def __post_init__(self) -> None:
        if self.path is not None:
            self.load()

    # ------------------------------------------------------------------ read
    @property
    def rows(self) -> list[dict]:
        """Every row, in the order it was written. Pure: no side effects."""
        return list(self._rows)

    def of_book(self, book_id: str, event: str | None = None) -> list[dict]:
        return [r for r in self._rows
                if r.get("book") == book_id and (event is None or r.get("event") == event)]

    def load(self) -> int:
        """Read the log back. Returns how many rows were recovered."""
        self._rows, self._keys, self._loaded = [], set(), True
        if self.path is None or not self.path.exists():
            return 0
        try:
            text = self.path.read_text()
        except OSError as exc:
            # Never silently start an empty log: an empty journal claims the lab
            # has done nothing, which is the misreport this file exists to
            # prevent, and the leaderboard would be computed from a book that
            # looks flat because its history could not be read.
            log.error("lab journal unreadable, the leaderboard understates every "
                      "book: %s", exc)
            return 0
        for i, line in enumerate(text.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                log.warning("lab journal line %d is not JSON; dropped. A crash "
                            "mid-append leaves a partial final line.", i + 1)
                continue
            key = row.get("key")
            if key in self._keys:
                continue
            if key is not None:
                self._keys.add(key)
            self._rows.append(row)
        return len(self._rows)

    # ----------------------------------------------------------------- write
    def append(self, row: dict) -> bool:
        """Record one event. ``False`` means its key was already present.

        The key is required. A row without one could be written twice by a
        retry, and the whole point of an event log the leaderboard is computed
        from is that replaying it produces the same book.
        """
        key = row.get("key")
        if not key:
            raise ValueError("every lab journal row needs a natural key")
        if key in self._keys:
            return False
        self._keys.add(key)
        self._rows.append(row)
        if self.path is None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a") as fh:
                fh.write(json.dumps(row, default=str, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        except OSError as exc:
            # The row stays in memory so the cycle continues and the leaderboard
            # is still right for this process. What is lost is durability, and
            # saying so is the point: a silent failure here looks identical to a
            # book that did nothing.
            log.error("lab journal append failed; this row will not survive a "
                      "restart: %s", exc)
        return True

    def __len__(self) -> int:
        return len(self._rows)
