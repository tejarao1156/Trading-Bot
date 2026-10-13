"""What `test_inputs_real_session.py` needs to decide, BEFORE it loads a recorded
day, whether the day is still in the stores -- and to say so as a skip, never as a
failure (CR-6-FOLLOW).

The real-store tests are pinned to days the operator's machine recorded. History
leaves: a log is rotated, a partition pruned, a ledger replaced. A recorded day
that is gone, or cut, is not a loader regression and must not fail a merge gate.
A day that is held exactly as recorded is judged strictly.

The counts here are taken from the raw stores by a route that shares no code with
the loader (a regex over the log, a pyarrow read of two columns, SQL on the ledger
copy), the same independence `test_inputs_real_session.py` already insists on: the
guard decides SKIP from what the stores hold, never from what the loader returned,
so a loader that regressed against a store that still holds the day still FAILS.

The live ledger is not read to answer "is the day there": `RecordedStores.ledger`
takes the `mode=ro` copy the first time something asks for it, and every check
that can be made without it is made first.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq
import pytest

from research.controlled_replay import inputs as m

ET = ZoneInfo("America/New_York")

#: one cycle's summary line in the bot's log, exactly as `test_inputs_real_session`
#: counted them before this module existed.
_SUMMARY_LINE = re.compile(
    r"ET INFO\s+\d\d:\d\d:\d\d L\d\s+news \d+/\d+\s+chain \d+\s+cand \d+"
)


def count_log_summaries(log: str | Path, days: Sequence[dt.date]) -> dict[dt.date, int]:
    """Cycle-summary lines per day, from the log's own text, in one streamed pass."""
    prefixes = {d.isoformat() + " ": d for d in days}
    counts = dict.fromkeys(days, 0)
    with open(log, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            day = prefixes.get(line[:11])
            if day is not None and _SUMMARY_LINE.search(line):
                counts[day] += 1
    return counts


def partition_files(book_root: str | Path, day: dt.date) -> list[Path]:
    directory = Path(book_root) / "option_book" / f"date={day.isoformat()}"
    return sorted(directory.glob("*.parquet")) if directory.is_dir() else []


def book_reads_in_window(book_root: str | Path, day: dt.date) -> int | None:
    """Distinct (snapshot_key, ingest_ts) reads inside the regular session, from the
    parquet columns alone. `None` when the day has no partition."""
    files = partition_files(book_root, day)
    if not files:
        return None
    open_, close = m.session_window(day)
    reads = set()
    for path in files:
        table = pq.read_table(path, columns=["snapshot_key", "ingest_ts"])
        for key, ingest in zip(
            table.column("snapshot_key").to_pylist(),
            table.column("ingest_ts").to_pylist(),
            strict=True,
        ):
            if open_ <= ingest.astimezone(ET) <= close:
                reads.add((key, ingest))
    return len(reads)


def ledger_counts(ledger_copy: str | Path, day: dt.date) -> tuple[int, int, int]:
    """(buy decisions, fills, sell fills) stamped inside the Eastern calendar day,
    straight from SQL on the copy. The bounds are the day's midnights in UTC text."""
    lo = dt.datetime.combine(day, dt.time(0), tzinfo=ET).astimezone(dt.UTC)
    hi = lo + dt.timedelta(days=1)
    lo_s, hi_s = lo.strftime("%Y-%m-%dT%H:%M:%S"), hi.strftime("%Y-%m-%dT%H:%M:%S")
    conn = sqlite3.connect(f"file:{ledger_copy}?mode=ro", uri=True)
    try:
        buys = conn.execute(
            "SELECT COUNT(*) FROM decision WHERE action='buy' AND as_of >= ? AND as_of < ?",
            (lo_s, hi_s),
        ).fetchone()[0]
        fills, sells = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(qty < 0), 0) FROM fill "
            "WHERE filled_at >= ? AND filled_at < ?",
            (lo_s, hi_s),
        ).fetchone()
    finally:
        conn.close()
    return buys, fills, sells


class RecordedStores:
    """The three stores a real-session test reads, indexable like the dict the tests
    were written against (`stores["log"]`, `["book_root"]`, `["ledger"]`).

    `ledger` is the one lazy member: the copy of the live ledger is taken the first
    time it is asked for and not before, so a run whose recorded days are gone never
    opens the live ledger at all.
    """

    def __init__(
        self,
        *,
        book_root: str | Path,
        log: str | Path,
        copy_live_ledger: Callable[[Path], Path],
    ) -> None:
        self.book_root = Path(book_root)
        self.log = Path(log)
        self._copy_live_ledger = copy_live_ledger
        self._scratch: Path | None = None
        self._ledger: Path | None = None
        self._summary_counts: dict[dt.date, int] = {}
        self._reads: dict[dt.date, int | None] = {}

    @property
    def ledger(self) -> Path:
        if self._ledger is None:
            self._scratch = Path(tempfile.mkdtemp(prefix="cr6-ledger-"))
            self._ledger = self._copy_live_ledger(self._scratch / "ledger_copy.sqlite3")
        return self._ledger

    @property
    def ledger_copied(self) -> bool:
        return self._ledger is not None

    def __getitem__(self, key: str) -> Path:
        if key == "book_root":
            return self.book_root
        if key == "log":
            return self.log
        if key == "ledger":
            return self.ledger
        raise KeyError(key)

    def log_summaries(self, day: dt.date) -> int:
        if day not in self._summary_counts:
            self._summary_counts.update(count_log_summaries(self.log, [day]))
        return self._summary_counts[day]

    def book_reads(self, day: dt.date) -> int | None:
        if day not in self._reads:
            self._reads[day] = book_reads_in_window(self.book_root, day)
        return self._reads[day]

    def cleanup(self) -> None:
        if self._scratch is not None:
            shutil.rmtree(self._scratch, ignore_errors=True)
            self._scratch = None
            self._ledger = None


def why_the_day_is_gone(
    stores: RecordedStores,
    day: dt.date,
    *,
    summaries: int | None = None,
    book_reads: int | None = None,
) -> str | None:
    """`None` when the stores hold `day` as it was recorded; otherwise the reason,
    worded for a skip report. Reads the log and the book partition only."""
    when = day.isoformat()
    if not partition_files(stores.book_root, day):
        return (
            f"no option-book partition for {when} under {stores.book_root}/option_book "
            "(the recorded book was pruned, or this machine never held it)"
        )
    held = stores.log_summaries(day)
    if held == 0:
        return (
            f"the log {stores.log} holds no cycle summary dated {when} "
            "(rotated or truncated past that day)"
        )
    if summaries is not None and held != summaries:
        return (
            f"the log holds {held} cycle summaries for {when}, the tests were pinned to "
            f"{summaries} (cut part-way through the day, or a different log)"
        )
    if book_reads is not None:
        reads = stores.book_reads(day)
        if reads != book_reads:
            return (
                f"the book partition holds {reads} reads inside the {when} session, the "
                f"tests were pinned to {book_reads}"
            )
    return None


def require_recorded_day(
    stores: RecordedStores,
    day: dt.date,
    *,
    summaries: int | None = None,
    book_reads: int | None = None,
) -> None:
    """Skip, with the reason, unless the log and the book still hold `day`."""
    reason = why_the_day_is_gone(stores, day, summaries=summaries, book_reads=book_reads)
    if reason is not None:
        pytest.skip(f"{day.isoformat()} is not in the recorded stores as it was: {reason}")


def require_partition(stores: RecordedStores, day: dt.date) -> None:
    if not partition_files(stores.book_root, day):
        pytest.skip(
            f"no option-book partition for {day.isoformat()} under "
            f"{stores.book_root}/option_book: the day this test refuses is not here"
        )


def require_ledger_counts(
    stores: RecordedStores, day: dt.date, *, buys: int, fills: int, sells: int
) -> None:
    """Skip unless the ledger holds the day's decisions and fills as pinned. This is
    the first thing that takes the copy of the live ledger -- after the log and the
    book have already shown the day is there."""
    held = ledger_counts(stores.ledger, day)
    if held != (buys, fills, sells):
        pytest.skip(
            f"{day.isoformat()} is not in the ledger as it was: it holds {held[0]} buys, "
            f"{held[1]} fills ({held[2]} sells), the tests were pinned to {buys} buys, "
            f"{fills} fills ({sells} sells)"
        )
