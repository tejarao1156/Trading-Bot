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

The same holds for any line it cannot read: not UTF-8, not JSON, JSON that is
not an object, or a key that cannot be looked up. Each is one line lost with a
warning, never an exception. This file is loaded inside `StrategyLab.build`,
which the app calls at boot without a guard, so a raise here is a process that
cannot start and a launchd restart into the same file.

And a torn tail is repaired before the next write, not after. Dropping the
fragment on load is not enough on its own: the file still ends without a
newline, and the next append would write its row straight onto the fragment,
acknowledged and fsynced and unparseable on the next load. So ``load`` notes a
missing final newline, as does an append that failed part way, and the next
append starts on a line of its own.

A file that cannot be *read* at all -- permissions, EIO -- is different from
one of the line-level faults above: ``rows`` comes back empty exactly as it
would for a journal that has genuinely never been written to, and unknown
must never collapse into zero (CLAUDE.md, data honesty). ``load`` keeps
``read_error`` set for the duration of that state, cleared on the next load
that succeeds, so a caller can tell "this book has done nothing" from "this
book's history could not be read."

**`read_error` has no caller yet, and that is a known, tracked gap, not a
closed one (review-REST3-16.json, MAJOR).** The flag is correct and
mutation-proven on its own terms, but nothing downstream consults it, so a
live read failure tonight would still leave the leaderboard reporting a book
as flat -- the exact misreport this file exists to prevent -- with only a log
line and this in-process flag to show for it. Wiring a consumer needs to sit
in `StrategyLab` (`shadow_learning/research/lab.py:2043-2078` -- `cycles_run`/`replay`
-- and `:2966-2977` -- `diagnosis`/`book_diagnosis`) and in
`/api/lab` (`web/api.py:6108-6206`), both files with unmerged, in-flight
fix groups editing exactly those regions as this docstring is written
(`git log --all -- src/tbot/shadow_learning/research/lab.py` and `-- src/tbot/web/api.py`
show REST3-4 and REST3-3 respectively). Landing a second, uncoordinated edit
there now is the specific failure CLAUDE.md's file-disjointness rule
exists to prevent ("Two agents editing one file is how a clean night becomes
a bad merge"). The next fix group that legitimately owns either file should
have this be its first line of work, checked against a caller-added test
named after this same mistake -- not filed away again as "someday."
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
    _needs_newline: bool = False
    """The file ends mid-line, so the next write must start a new one first."""
    _read_error: bool = False
    """The last `load()` could not read the file at all (OSError: permission
    denied, EIO, a vanished disk). Rows is then empty for the wrong reason --
    the journal was not read, not that nothing was written -- and this is the
    only place that distinction survives; `load()` still returns 0 either
    way, to keep `__post_init__` unguarded at boot."""

    def __post_init__(self) -> None:
        if self.path is not None:
            self.load()

    # ------------------------------------------------------------------ read
    @property
    def rows(self) -> list[dict]:
        """Every row, in the order it was written. Pure: no side effects."""
        return list(self._rows)

    @property
    def read_error(self) -> bool:
        """True when the most recent `load()` hit an unreadable file rather
        than a genuinely empty or missing one. An empty journal claims the
        lab has done nothing; a caller that would act on that claim -- feed
        it to the leaderboard, decide a book is flat, resume as if nothing
        was lost -- must check this first."""
        return self._read_error

    def of_book(self, book_id: str, event: str | None = None) -> list[dict]:
        return [r for r in self._rows
                if r.get("book") == book_id and (event is None or r.get("event") == event)]

    def load(self) -> int:
        """Read the log back. Returns how many rows were recovered."""
        self._rows, self._keys, self._loaded = [], set(), True
        self._needs_newline = False
        self._read_error = False
        if self.path is None or not self.path.exists():
            return 0
        try:
            data = self.path.read_bytes()
        except OSError as exc:
            # Never silently start an empty log: an empty journal claims the lab
            # has done nothing, which is the misreport this file exists to
            # prevent, and the leaderboard would be computed from a book that
            # looks flat because its history could not be read. `rows` is
            # still empty either way -- this flag is what lets a caller tell
            # the two apart instead of trusting a silent zero.
            self._read_error = True
            log.error("lab journal unreadable, the leaderboard understates every "
                      "book: %s", exc)
            return 0
        # Bytes, not text: one bad byte decoded for the whole file raises before
        # a single row is read, and the tail has to be judged as written.
        self._needs_newline = bool(data) and not data.endswith(b"\n")
        for i, raw in enumerate(data.split(b"\n")):
            try:
                line = raw.decode("utf-8").strip()
                if not line:
                    continue
                row = json.loads(line)
            except ValueError:            # UnicodeDecodeError is a ValueError
                log.warning("lab journal line %d is not UTF-8 JSON; dropped. A "
                            "crash mid-append leaves a partial final line.", i + 1)
                continue
            if not isinstance(row, dict):
                log.warning("lab journal line %d is JSON but not an object; "
                            "dropped.", i + 1)
                continue
            key = row.get("key")
            try:
                if key in self._keys:
                    continue
            except TypeError:
                log.warning("lab journal line %d has an unhashable key; "
                            "dropped.", i + 1)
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
            # A torn tail gets its newline in the same write as the row, so a
            # row is never glued onto a fragment and lost with it.
            lead = "\n" if self._needs_newline else ""
            with open(self.path, "a") as fh:
                fh.write(lead + json.dumps(row, default=str, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            self._needs_newline = False
        except OSError as exc:
            # A write that failed part way may have left half a line. Assume it
            # did: a spare newline costs one blank line, which load skips, and
            # a missing one costs the next row.
            self._needs_newline = True
            # The row stays in memory so the cycle continues and the leaderboard
            # is still right for this process. What is lost is durability, and
            # saying so is the point: a silent failure here looks identical to a
            # book that did nothing.
            log.error("lab journal append failed; this row will not survive a "
                      "restart: %s", exc)
        return True

    def __len__(self) -> int:
        return len(self._rows)
