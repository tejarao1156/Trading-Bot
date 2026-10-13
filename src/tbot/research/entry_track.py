"""What each position's premium did in the hour after it was opened.

The question (operator, 2026-10-12): store the premium of every position every
minute for the hour after it is opened, and how far it moved, so the exits can
be judged on what actually happened and not on the one price they sold at.

The bot already records, every cycle, the bid, ask and mid of every contract in
its band into the Parquet option book. What was missing is the per-entry VIEW:
for one fill, the recorded premium at minute 0, 1, ... N after it, set against
the fill price. That is this module.

**Research only.** Nothing the trading loop imports may import this
(``test_nothing_in_the_trading_path_imports_the_entry_track``). It reads the
recorded book and, read-only, the ledger. It places nothing, tunes nothing and
changes no decision. The output feeds a human reading it and nothing else.

What the track is, and is not
-----------------------------

* **Recorded quotes, not fills.** Every number is a bid or ask somebody
  displayed at an instant. A sale at the printed bid is not guaranteed: displayed
  size, the spread and latency stand between a quote and a fill. Every output row
  says so (:data:`NOTICE`).
* **Sampled at minute marks.** Minute ``k`` is ``opened_at + k`` minutes. The
  value there is an as-of join: the latest quote struck at or before that
  instant. A spike shorter than the recording cadence between two marks is not
  seen, so a peak here is a lower bound on the true peak, and "never reached"
  means "not seen at any mark".
* **A gap is a gap.** An as-of older than :data:`MAX_ASOF_AGE_S` is not that
  minute's quote. It is ``None`` with a reason, never forward-filled from the
  last quote and never written as zero (CLAUDE.md section 2: unknown is not zero).
  "Covered" has two definitions here and they are not the same number. Measured
  on the live ledger (55 trips) in the independent verifier's run of 2026-10-13
  (``docs/audit/fix-ENTRY-TRACK-verify.md``): **29 / 24 / 2** trips had at least
  50 / 1 to 49 / none of the 60 minutes after the fill when counting distinct
  minutes in which any snapshot of the contract was captured, with no as-of join
  (recounted from the raw rows; ``minutes_with_a_snapshot`` is the same count
  taken per track, so per source); **46 / 7 / 2** when counting this tool's
  marks served by an as-of quote up to 150 s old (``minutes_present``). One
  snapshot can serve up to three consecutive marks, and 16.2% of the present
  marks were served by a quote struck 60 s or more before the mark. The summary
  prints both counts and every row prints its own staleness; neither is the
  other.
* **One source per track.** The book's ``source`` is a label on every row. When
  a contract was recorded by two sources inside one window the track is split
  into one track per source and every track is flagged; the two are never
  averaged or alternated (section 2: never mix sources inside one snapshot). A
  quote whose bid and ask came from different sources is a gap, not a price.
* **The move is bid-based.** The fill price is what the account paid, at the
  ask. What it could have sold for is the bid, so the sellable move is
  ``bid - fill``. The mid-based move is printed beside it and never stands in
  for it.
* **No look-behind.** A quote struck before the fill says nothing about what
  happened after it. The minute-0 row is the entry mark (the quote the fill was
  struck against) and is shown with ``post_fill = False``; peak, worst and the
  first touch of a threshold read only quotes struck at or after the fill.
* **The track ends at the close.** Minutes at or after the session close do not
  exist and are not invented; the close comes from the exchange calendar, so a
  13:00 early close ends the track at 13:00.

Clocks
------

The market's date is Eastern (:func:`tbot.compute.timeto.market_date`). Every
timestamp is timezone-aware; a naive one is an error, not a default to UTC.

A recorded row is placed at the instant it was **true**, not when it was
captured: ``ingest_ts - age``. That is the rule
:attr:`tbot.research.option_book_replay.BookQuote.effective_at` carries, for the
reason recorded there: placing a row at capture time on a delayed book moves
every price fifteen minutes into the past and manufactures an edge. ``age`` is
the row's own venue stamp (``quote_age_s``) when the bid and ask carry one, and
the book's ``data_age_s`` otherwise. A row with neither cannot be placed and is
a gap, never placed at capture time.

Dollars are per contract: a premium is quoted per share and a contract is 100
shares, so ``fill + $12`` is ``0.12`` on the premium. The thresholds are
:data:`TOUCH_USD`.

Provenance
----------

Every row carries ``tier`` (``recorded`` when the age was measured by a vendor
stamp, ``recorded_delayed`` when it was a declared or assumed delay), ``source``
(the book's own source label) and ``not_a_live_fill``. Tiers are never blended:
a track's tier is its weakest row's.

Run it
------

    python -m tbot.research.entry_track --entries FILE_OR_LEDGER \\
        --book-dir DIR --out DIR [--minutes 60]

``--entries`` is a JSON list of ``{occ_symbol, opened_at, entry_price,
quantity?, venue?}`` or the ledger's own SQLite file, whose closed round trips
are read through the repository's one pairing
(:func:`tbot.storage.roundtrips.read_round_trips`, the reader ``/api/trades``
serves from) on a read-only connection. ``--book-dir`` is the Parquet directory
that holds ``option_book/`` (the config's ``parquet_dir``). The output is one
JSONL file and one plain-text table per run.

``scripts/entry_track.py`` is the same entry point for an operator at a shell;
it is also the caller the repository's dead-symbol guard needs to see.
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import datetime as dt
import hashlib
import json
import logging
import math
import os
import sqlite3
import sys
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, session_for
from tbot.storage.option_book import DIR_NAME, SCHEMA, load_option_book
from tbot.storage.roundtrips import (
    RECORDED,
    SIMULATED,
    SIMULATED_VENUES,
    UNKNOWN,
    read_round_trips,
)

log = logging.getLogger(__name__)

__all__ = [
    "CHECK_MINUTES",
    "CONTRACT_MULTIPLIER",
    "DEFAULT_MINUTES",
    "GAP_REASONS",
    "MAX_ASOF_AGE_S",
    "NOTICE",
    "REALTIME_RECORDED",
    "RECORDED_DELAYED",
    "TOUCH_USD",
    "Entry",
    "EntryResult",
    "LedgerUnreadable",
    "MinuteRow",
    "RunResult",
    "SessionBook",
    "Track",
    "build_entry_tracks",
    "entries_from_json",
    "entries_from_ledger",
    "main",
    "read_session_book",
    "render_digest",
    "render_text",
    "result_records",
    "run_tracks",
    "write_run",
]

UTC = dt.UTC

# ----------------------------------------------------------------- constants
MAX_ASOF_AGE_S = 150.0
"""An as-of quote older than this at a minute mark is not that minute's quote.

The recorder's cadence is about 60 s with a p90 near 105 s (measured 2026-09-19,
see :mod:`tbot.research.option_book_replay`), so 150 s tolerates one missed
cycle and refuses two. Inclusive: a quote exactly this old is still a value."""

DEFAULT_MINUTES = 60

CONTRACT_MULTIPLIER = 100.0
"""Shares per standard contract. ``RoundTrip.gross`` multiplies by the same 100
(non-standard roots are never traded here and never recorded)."""

TOUCH_USD: tuple[float, ...] = (8.0, 12.0, 25.0)
"""Thresholds, dollars per contract above the fill, whose first touch is
reported: the quick-profit target is $12 and the other two bracket it."""

CHECK_MINUTES: tuple[int, ...] = (15, 30, 60)
"""Minutes after the fill at which the bid move is read out on its own."""

SCHEMA_VERSION = 1

REALTIME_RECORDED = "recorded"
"""Price tier: every quote's age was stamped by the vendor. The same string
:data:`tbot.research.option_book_replay.REALTIME_RECORDED` carries (a test holds
the two equal), restated here so this module imports no replay machinery."""

RECORDED_DELAYED = "recorded_delayed"
"""Price tier: a real printed quote whose age was declared or assumed."""

NOTICE = (
    "recorded option-book quotes sampled at minute marks; not a live fill: a sale "
    "at the printed bid is not guaranteed (displayed size, spread, latency); a gap "
    "is a gap and is never filled"
)

BASIS = "recorded option-book quote at a minute mark; not a live fill"
"""Said on every entry and minute record, so a row lifted out of the file still
says what kind of number it is."""

GAP_NO_SNAPSHOT = "no snapshot"
"""Nothing of this source had been recorded at or before the minute."""

GAP_STALE = "stale"
"""The book's latest snapshot at or before the minute was older than the limit:
the recorder was dark, so the contract's own as-of is older still."""

GAP_NOT_IN_BAND = "contract not in band"
"""The book was recorded within the limit and this contract was not in it, or
its last row was older than the limit: outside the 0.02-0.70 delta band or the
60-day horizon, or not quoted."""

GAP_UNDATED = "quote cannot be dated"
"""The row carries neither its own stamp nor the book's age, so it cannot be
placed on a clock. Never placed at capture time."""

GAP_NO_BID = "no bid in the quote"
"""A NULL bid: unknown, never zero. (A recorded bid of 0.0 is a real zero.)"""

GAP_CROSSED = "crossed quote"
"""Ask below bid: neither side can be trusted as the market."""

GAP_MIXED_QUOTE = "bid and ask come from different sources"

GAP_OTHER_SOURCE = "recorded by another source (track split)"

GAP_REASONS: tuple[str, ...] = (
    GAP_NO_SNAPSHOT, GAP_STALE, GAP_NOT_IN_BAND, GAP_UNDATED, GAP_NO_BID,
    GAP_CROSSED, GAP_MIXED_QUOTE, GAP_OTHER_SOURCE,
)

_AFTER_CLOSE = "after the session close"
_BEYOND_WINDOW = "beyond the requested window"

_STAMP_COLUMNS = ["snapshot_key", "source", "ingest_ts", "data_age_s", "spot"]
_QUOTE_COLUMNS = ["bid", "ask", "mid", "source", "ingest_ts", "data_age_s",
                  "quote_age_s", "age_is_measured", "field_sources"]


# ------------------------------------------------------------------- entries
@dataclass(frozen=True, slots=True)
class Entry:
    """One position opening: which contract, when, and at what price.

    ``entry_price`` is the premium per share the account paid (the ledger's own
    unit, the one ``RoundTrip.gross`` multiplies by 100). A naive ``opened_at``
    is an error; so is a price that is not a positive finite number, because a
    percentage of nothing is not a percentage.
    """

    occ_symbol: str
    opened_at: dt.datetime
    entry_price: float
    quantity: int = 1
    venue: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.occ_symbol, str) or not self.occ_symbol.strip():
            raise ValueError("occ_symbol must be a non-empty string")
        if not isinstance(self.opened_at, dt.datetime):
            raise ValueError(f"opened_at must be a datetime, got {self.opened_at!r}")
        if self.opened_at.tzinfo is None or self.opened_at.utcoffset() is None:
            raise ValueError(
                f"opened_at {self.opened_at.isoformat()} is naive; a naive timestamp "
                "is an error, not a default-to-UTC")
        price = self.entry_price
        if (isinstance(price, bool) or not isinstance(price, (int, float))
                or not math.isfinite(price) or price <= 0.0):
            raise ValueError(f"entry_price must be a positive finite number, got {price!r}")
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int) \
                or self.quantity < 1:
            raise ValueError(f"quantity must be a positive integer, got {self.quantity!r}")

    @property
    def key(self) -> str:
        """The natural key: contract, instant and price. Stable across runs."""
        return (f"{self.occ_symbol}@{self.opened_at.astimezone(UTC).isoformat()}"
                f"@{float(self.entry_price):.4f}")

    @property
    def venue_tier(self) -> str:
        """The tier of the FILL (not of the quotes): ``simulated`` at a venue that
        was its own counterparty, ``recorded`` at a named real venue, else
        ``unknown``. Unknown is not the favourable value."""
        venue = (self.venue or "").strip().lower()
        if not venue:
            return UNKNOWN
        return SIMULATED if venue in SIMULATED_VENUES else RECORDED


def entries_from_json(items: object) -> list[Entry]:
    """Parse a JSON list of entries. Raises ``ValueError`` naming the bad one.

    ``opened_at`` must be an ISO timestamp WITH an offset (``Z`` is accepted).
    A naive one is refused, never assumed to be UTC or Eastern.
    """
    if not isinstance(items, list):
        raise ValueError("entries must be a JSON list of objects")
    out: list[Entry] = []
    for i, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise ValueError(f"entry {i}: expected an object, got {type(item).__name__}")
        missing = [k for k in ("occ_symbol", "opened_at", "entry_price") if k not in item]
        if missing:
            raise ValueError(f"entry {i}: missing {', '.join(missing)}")
        raw_at = item["opened_at"]
        if not isinstance(raw_at, str):
            raise ValueError(f"entry {i}: opened_at must be an ISO string, got {raw_at!r}")
        try:
            opened_at = dt.datetime.fromisoformat(raw_at)
        except ValueError as exc:
            raise ValueError(f"entry {i}: opened_at {raw_at!r} is not an ISO timestamp") from exc
        venue = item.get("venue")
        try:
            out.append(Entry(
                occ_symbol=item["occ_symbol"], opened_at=opened_at,
                entry_price=item["entry_price"],
                quantity=item.get("quantity", 1),
                venue=None if venue is None else str(venue)))
        except ValueError as exc:
            raise ValueError(f"entry {i}: {exc}") from exc
    return out


class LedgerUnreadable(RuntimeError):
    """The ledger could not be read. Distinct from "it holds no trips"."""


def entries_from_ledger(sqlite_path: str | Path) -> tuple[list[Entry], list[str]]:
    """The entry half of every closed round trip in the ledger, and notes.

    Read through :func:`tbot.storage.roundtrips.read_round_trips` -- the pairing
    ``/api/trades`` serves from -- on a **read-only** connection, because a study
    must not be able to write the ledger it measures. An unreadable ledger raises
    :class:`LedgerUnreadable`: ``load_round_trips`` answers it with ``([], [])``
    and that reads as "no trades".

    The ledger pairs one contract per round trip, so a three-lot fill is three
    trips with one opening. They are folded into one :class:`Entry` of quantity
    three, keyed by order id as well as instant and price, so two orders for one
    contract at one price stay two entries. Open positions are not round trips
    and are not here.
    """
    path = Path(sqlite_path)
    # Percent-encoded by as_uri(): a '#' in the path must not end the URI.
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        read = read_round_trips(conn)
    finally:
        conn.close()
    if read is None:
        raise LedgerUnreadable(f"the trade ledger {path.name} could not be read")
    trips, _orphans = read
    notes: list[str] = []
    folded: dict[tuple, Entry] = {}
    refused = 0
    for trip in trips:
        try:
            entry = Entry(occ_symbol=trip.occ_symbol, opened_at=trip.opened_at,
                          entry_price=trip.entry_price, quantity=1,
                          venue=trip.entry_venue)
        except ValueError as exc:
            refused += 1
            notes.append(f"a round trip of {trip.occ_symbol} was left out: {exc}")
            continue
        key = (entry.key, trip.entry_order_id)
        held = folded.get(key)
        if held is None:
            folded[key] = entry
        else:
            folded[key] = Entry(held.occ_symbol, held.opened_at, held.entry_price,
                                held.quantity + 1, held.venue)
    out = sorted(folded.values(), key=lambda e: (e.opened_at, e.occ_symbol))
    notes.insert(0, f"{len(trips)} closed round trip(s) read from the ledger, "
                    f"{len(out)} entr{'y' if len(out) == 1 else 'ies'} after folding "
                    f"lots of one order, {refused} left out")
    return out, notes


def _fold(entries: Iterable[Entry]) -> list[Entry]:
    """Identical entries (same key) become one, quantities summed."""
    merged: dict[str, Entry] = {}
    for e in entries:
        held = merged.get(e.key)
        merged[e.key] = e if held is None else Entry(
            e.occ_symbol, e.opened_at, e.entry_price, held.quantity + e.quantity,
            held.venue or e.venue)
    return sorted(merged.values(), key=lambda e: (e.opened_at, e.occ_symbol, e.entry_price))


# ------------------------------------------------------------- the recording
@dataclass(frozen=True, slots=True)
class BookStamp:
    """One whole-book snapshot, placed on the clock: the book's own freshness."""

    key: str
    source: str
    effective_at: dt.datetime
    spot: float | None


@dataclass(frozen=True, slots=True)
class ContractQuote:
    """One recorded row of one contract, placed at the instant it was true."""

    key: str
    source: str
    effective_at: dt.datetime
    ingest_ts: dt.datetime
    bid: float | None
    ask: float | None
    mid: float | None
    measured: bool
    age_basis: str
    defect: str | None = None


@dataclass(slots=True)
class SessionBook:
    """What the recording holds for one Eastern date, reduced to what a track reads."""

    day: dt.date
    files: int = 0
    skipped_files: list[str] = field(default_factory=list)
    stamps: dict[str, list[BookStamp]] = field(default_factory=dict)
    quotes: dict[str, list[ContractQuote]] = field(default_factory=dict)
    snapshots: int = 0
    snapshots_mixed: int = 0
    snapshots_undated: int = 0
    rows_dropped_mixed: int = 0
    rows_undated: int = 0

    def all_stamp_times(self) -> list[dt.datetime]:
        return sorted(s.effective_at for lst in self.stamps.values() for s in lst)


def _num(value: object) -> float | None:
    """A finite float, or ``None``. NaN and NULL are unknown, never zero."""
    if value is None:
        return None
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _spot(value: object) -> float | None:
    out = _num(value)
    return out if out is not None and out > 0.0 else None


def _flag(value: object) -> bool | None:
    """A recorded boolean, or ``None`` when it is NULL: unknown is not False."""
    if value is None:
        return None
    try:
        if value != value:                       # NaN
            return None
        return bool(value)
    except TypeError:                            # pandas NA has no truth value
        return None


def _stamp(value: object) -> dt.datetime | None:
    """An aware datetime, or ``None``. A naive stamp is corrupt, not UTC."""
    if value is None or not hasattr(value, "tzinfo"):
        return None
    with contextlib.suppress(Exception):
        if value != value:                       # NaT
            return None
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        return None
    return value.astimezone(UTC)


def _field_sources(raw: object) -> dict[str, str]:
    """``bid=webull_chain;ask=webull_chain`` as a mapping. Absent is empty."""
    out: dict[str, str] = {}
    if isinstance(raw, str):
        for part in raw.split(";"):
            name, sep, source = part.partition("=")
            if sep and name.strip():
                out[name.strip()] = source.strip()
    return out


def _partition_paths(root: Path, day: dt.date) -> list[Path]:
    directory = Path(root) / DIR_NAME / f"date={day.isoformat()}"
    if not directory.is_dir():
        return []
    return sorted([*directory.glob("book-*.parquet"), *directory.glob("part-*.parquet")])


def _read_stamps(paths: Sequence[Path]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Per snapshot key, the sources, ingest, ages and spots its rows carry.

    Aggregated inside each file by Arrow, so a day costs five column chunks and a
    few dozen groups per file, not a Python dict per row.
    """
    acc: dict[str, dict[str, Any]] = {}
    skipped: list[str] = []
    for path in paths:
        try:
            table = pq.read_table(path, schema=SCHEMA, columns=_STAMP_COLUMNS)
            grouped = table.group_by("snapshot_key").aggregate([
                ("source", "min"), ("source", "max"), ("ingest_ts", "max"),
                ("data_age_s", "min"), ("data_age_s", "max"),
                ("spot", "min"), ("spot", "max"),
            ]).to_pydict()
        except Exception as exc:
            log.warning("entry track: skipping unreadable %s (%s: %s)",
                        path.name, type(exc).__name__, exc)
            skipped.append(path.name)
            continue
        for i, key in enumerate(grouped["snapshot_key"]):
            if key is None:
                continue
            slot = acc.setdefault(key, {"sources": set(), "ingest": None,
                                        "ages": [], "spots": set()})
            for col in ("source_min", "source_max"):
                if grouped[col][i] is not None:
                    slot["sources"].add(grouped[col][i])
            ingest = _stamp(grouped["ingest_ts_max"][i])
            if ingest is not None and (slot["ingest"] is None or ingest > slot["ingest"]):
                slot["ingest"] = ingest
            for col in ("data_age_s_min", "data_age_s_max"):
                age = _num(grouped[col][i])
                if age is not None:
                    slot["ages"].append(age)
            for col in ("spot_min", "spot_max"):
                spot = _spot(grouped[col][i])
                slot["spots"].add(spot)
    return acc, skipped


def read_session_book(root: str | Path, day: dt.date,
                      symbols: Iterable[str]) -> SessionBook:
    """The recorded book for one Eastern date, for the named contracts.

    Two reads, both through Arrow's column pushdown: every snapshot's stamp
    (source, ingest, age, spot -- which says whether the book was recorded at a
    moment at all) and the named contracts' rows through
    :func:`tbot.storage.option_book.load_option_book`, whose de-duplication on
    ``(snapshot_key, occ_symbol)`` this module therefore inherits rather than
    re-implements.

    A snapshot whose rows carry more than one source is refused whole; one with
    no ingest stamp or no age cannot be placed on the clock and is counted, never
    given a guessed one. Unreadable files are named in ``skipped_files``: a
    skipped file is not an empty one.
    """
    root = Path(root)
    wanted = sorted({s for s in symbols if s})
    book = SessionBook(day=day)
    paths = _partition_paths(root, day)
    book.files = len(paths)
    if not paths:
        return book
    acc, skipped = _read_stamps(paths)
    book.skipped_files.extend(skipped)
    book.snapshots = len(acc)
    mixed: set[str] = set()
    for key, slot in acc.items():
        sources = slot["sources"]
        if len(sources) > 1:
            mixed.add(key)
            book.snapshots_mixed += 1
            continue
        if not sources or slot["ingest"] is None or not slot["ages"]:
            book.snapshots_undated += 1
            continue
        age = max(0.0, max(slot["ages"]))         # the older, if a copy disagrees
        spots = {s for s in slot["spots"]}
        spot = next(iter(spots)) if len(spots) == 1 else None
        source = next(iter(sources))
        book.stamps.setdefault(source, []).append(BookStamp(
            key=key, source=source,
            effective_at=slot["ingest"] - dt.timedelta(seconds=age), spot=spot))
    for lst in book.stamps.values():
        lst.sort(key=lambda s: (s.effective_at, s.key))
    if wanted:
        _read_quotes(root, day, wanted, mixed, book)
    return book


def _read_quotes(root: Path, day: dt.date, wanted: list[str], mixed: set[str],
                 book: SessionBook) -> None:
    frame = load_option_book(root, day, day, columns=_QUOTE_COLUMNS, occ_symbols=wanted)
    book.skipped_files.extend(
        sorted({Path(p).name for p in frame.attrs.get("skipped_files", [])}
               - set(book.skipped_files)))
    if len(frame) == 0:
        return
    cols = {name: frame[name].tolist() for name in frame.columns}
    for i in range(len(frame)):
        key = cols["snapshot_key"][i]
        if key in mixed:
            book.rows_dropped_mixed += 1
            continue
        raw_source = cols["source"][i]
        ingest = _stamp(cols["ingest_ts"][i])
        if not isinstance(raw_source, str) or not raw_source or ingest is None:
            book.rows_undated += 1
            continue
        overlaid = _field_sources(cols["field_sources"][i])
        bid_src, ask_src = overlaid.get("bid"), overlaid.get("ask")
        defect: str | None = None
        source = raw_source
        if bid_src is not None or ask_src is not None:
            if bid_src is None or ask_src is None or bid_src != ask_src:
                defect = GAP_MIXED_QUOTE
            else:
                source = bid_src
        row_age = _num(cols["quote_age_s"][i])
        # The row's own stamp is the age of the price when nothing was overlaid
        # (the venue is the row's own source and stamped it) or when the bid and
        # ask are among the overlaid fields, which share that stamp. A stamp that
        # belongs to an overlaid greek alone is not the age of the price.
        bid_and_ask_overlaid = (bid_src is not None and bid_src == ask_src)
        own_stamp_is_the_price = (row_age is not None
                                  and (not overlaid or bid_and_ask_overlaid))
        if own_stamp_is_the_price:
            age, basis = max(0.0, row_age), "row_stamp"
        else:
            book_age = _num(cols["data_age_s"][i])
            if book_age is None:
                book.rows_undated += 1
                continue
            age, basis = max(0.0, book_age), "book_age"
        measured = basis == "row_stamp" or _flag(cols["age_is_measured"][i]) is True
        book.quotes.setdefault(cols["occ_symbol"][i], []).append(ContractQuote(
            key=key, source=source,
            effective_at=ingest - dt.timedelta(seconds=age), ingest_ts=ingest,
            bid=_num(cols["bid"][i]), ask=_num(cols["ask"][i]),
            mid=_num(cols["mid"][i]), measured=measured, age_basis=basis,
            defect=defect))
    for lst in book.quotes.values():
        lst.sort(key=lambda q: (q.effective_at, q.ingest_ts, q.key))


# --------------------------------------------------------------------- tracks
@dataclass(frozen=True, slots=True)
class MinuteRow:
    """One minute mark of one track. ``None`` is unknown and never zero."""

    minute: int
    at: dt.datetime
    reason: str | None = None
    quote_at: dt.datetime | None = None
    staleness_s: float | None = None
    bid: float | None = None
    ask: float | None = None
    mid: float | None = None
    bid_move_usd: float | None = None
    bid_move_pct: float | None = None
    mid_move_usd: float | None = None
    mid_move_pct: float | None = None
    underlying: float | None = None
    underlying_move_bps: float | None = None
    underlying_reason: str | None = None
    source: str | None = None
    tier: str | None = None
    post_fill: bool | None = None
    snapshot_key: str | None = None
    age_basis: str | None = None

    @property
    def present(self) -> bool:
        """The sellable price is known at this mark."""
        return self.bid is not None

    @property
    def observed(self) -> bool:
        """The price is known AND was struck at or after the fill, so it says
        something about what happened after the fill."""
        return self.bid is not None and self.post_fill is True


@dataclass(frozen=True, slots=True)
class Track:
    """One entry's premium at each minute mark, from ONE source."""

    source: str | None
    primary: bool
    source_split: bool
    sources_seen: tuple[str, ...]
    rows: tuple[MinuteRow, ...]
    summary: dict[str, Any]


@dataclass(frozen=True, slots=True)
class EntryResult:
    entry: Entry
    day: dt.date
    minutes_requested: int
    session_close: dt.datetime | None
    refused: str | None
    tracks: tuple[Track, ...]


def _latest(times: list[dt.datetime], at: dt.datetime) -> int:
    """Index of the latest entry at or before ``at``, or -1."""
    return bisect.bisect_right(times, at) - 1


def _moves(price: float | None, fill: float) -> tuple[float | None, float | None]:
    """``(dollars per contract, percent of the fill)``, or ``(None, None)``."""
    if price is None:
        return None, None
    return (price - fill) * CONTRACT_MULTIPLIER, (price - fill) / fill * 100.0


def _gap_reason(at: dt.datetime, own: list[dt.datetime], every: list[dt.datetime],
                max_age_s: float, *, split: bool) -> str:
    """Why this track has no quote at this minute, from what the BOOK did.

    ``own`` is this track's source's snapshot times, ``every`` all sources'. The
    contract's own as-of is what failed; this says whether the book was being
    recorded around it.
    """
    j = _latest(own, at)
    if j >= 0 and (at - own[j]).total_seconds() <= max_age_s:
        return GAP_NOT_IN_BAND
    if split:
        m = _latest(every, at)
        if m >= 0 and (at - every[m]).total_seconds() <= max_age_s:
            return GAP_OTHER_SOURCE
    return GAP_NO_SNAPSHOT if j < 0 else GAP_STALE


def _track_for_source(entry: Entry, grid: list[tuple[int, dt.datetime]], source: str | None,
                      book: SessionBook, every: list[dt.datetime], max_age_s: float,
                      *, split: bool) -> tuple[MinuteRow, ...]:
    fill = float(entry.entry_price)
    quotes = ([q for q in book.quotes.get(entry.occ_symbol, ()) if q.source == source]
              if source is not None else [])
    q_times = [q.effective_at for q in quotes]
    stamps = book.stamps.get(source, []) if source is not None else []
    s_times = [s.effective_at for s in stamps]

    def fresh_stamp(at: dt.datetime) -> BookStamp | None:
        i = _latest(s_times, at)
        if i < 0 or (at - s_times[i]).total_seconds() > max_age_s:
            return None
        return stamps[i]

    # A track with no source has recorded nothing of its own; the reason a minute
    # is empty is then read off every source's snapshots.
    reason_times = s_times if source is not None else every

    ref = fresh_stamp(entry.opened_at)
    ref_spot = ref.spot if ref is not None else None
    rows: list[MinuteRow] = []
    for minute, at in grid:
        underlying = underlying_bps = None
        underlying_reason: str | None = None
        st = fresh_stamp(at)
        if st is None:
            underlying_reason = "no fresh snapshot of this source"
        elif st.spot is None:
            underlying_reason = "the snapshot carries no spot"
        else:
            underlying = st.spot
            if ref_spot is None:
                underlying_reason = "no spot at the entry to measure from"
            else:
                underlying_bps = (st.spot / ref_spot - 1.0) * 10_000.0
        i = _latest(q_times, at)
        age = None if i < 0 else (at - q_times[i]).total_seconds()
        if i < 0 or age > max_age_s:
            rows.append(MinuteRow(
                minute=minute, at=at,
                reason=_gap_reason(at, reason_times, every, max_age_s, split=split),
                underlying=underlying, underlying_move_bps=underlying_bps,
                underlying_reason=underlying_reason, source=source))
            continue
        q = quotes[i]
        tier = REALTIME_RECORDED if q.measured else RECORDED_DELAYED
        common = {
            "minute": minute, "at": at, "quote_at": q.effective_at, "staleness_s": age,
            "underlying": underlying, "underlying_move_bps": underlying_bps,
            "underlying_reason": underlying_reason, "source": q.source, "tier": tier,
            "post_fill": q.effective_at >= entry.opened_at, "snapshot_key": q.key,
            "age_basis": q.age_basis,
        }
        reason: str | None = q.defect
        if reason is None and q.bid is None:
            reason = GAP_NO_BID
        if reason is None and q.ask is not None and q.ask < q.bid:  # type: ignore[operator]
            reason = GAP_CROSSED
        if reason is not None:
            keep_ask = reason == GAP_NO_BID
            rows.append(MinuteRow(reason=reason, ask=q.ask if keep_ask else None, **common))
            continue
        bid_usd, bid_pct = _moves(q.bid, fill)
        mid = q.mid if q.ask is not None else None     # a mid needs both sides
        mid_usd, mid_pct = _moves(mid, fill)
        rows.append(MinuteRow(
            bid=q.bid, ask=q.ask, mid=mid, bid_move_usd=bid_usd, bid_move_pct=bid_pct,
            mid_move_usd=mid_usd, mid_move_pct=mid_pct, **common))
    return tuple(rows)


def _point(row: MinuteRow | None) -> dict[str, Any] | None:
    if row is None or row.bid_move_usd is None:
        return None
    return {"minute": row.minute, "usd": row.bid_move_usd, "pct": row.bid_move_pct}


def _minutes_with_a_snapshot(captured: Iterable[dt.datetime], opened_at: dt.datetime,
                             last_offset: int) -> int:
    """Marks 1..``last_offset`` whose minute holds a capture, with no as-of carry.

    Mark ``k`` owns the minute ``(opened_at + (k-1) min, opened_at + k min]``. It
    counts when at least one snapshot containing the contract was **captured**
    (``ingest_ts``, the instant the recorder wrote it) inside that minute. This is
    the recorder's own density, the count that does not let one snapshot serve
    the marks after it; ``minutes_present`` is the count that does.
    """
    hit: set[int] = set()
    for at in captured:
        seconds = (at - opened_at).total_seconds()
        if seconds <= 0.0:
            continue
        k = math.ceil(seconds / 60.0)
        if k <= last_offset:
            hit.add(k)
    return len(hit)


def _summarise(rows: Sequence[MinuteRow], *, minutes: int, last_offset: int,
               source: str | None, snapshot_minutes: int = 0) -> dict[str, Any]:
    """Coverage, extremes, first touches and checkpoints of one track."""
    by_minute = {r.minute: r for r in rows}
    expected = list(range(1, last_offset + 1))
    present = [m for m in expected if by_minute[m].present]
    observed = {m for m in expected if by_minute[m].observed}
    post = sorted((r for r in rows if r.observed and r.bid_move_usd is not None),
                  key=lambda r: r.minute)
    peak = max(post, key=lambda r: (r.bid_move_usd, -r.minute), default=None)
    worst = min(post, key=lambda r: (r.bid_move_usd, r.minute), default=None)
    complete = bool(expected) and all(m in observed for m in expected)

    touch: dict[str, dict[str, Any]] = {}
    for threshold in TOUCH_USD:
        first = next((r for r in post if round(r.bid_move_usd, 6) >= threshold), None)
        if first is None:
            prefix = None
            could: bool | None = False if complete else None
        else:
            prefix = all(m in observed for m in range(1, first.minute))
            could = True if prefix else None
        touch[f"{threshold:g}"] = {"first_minute": None if first is None else first.minute,
                                   "touched": first is not None,
                                   "prefix_complete": prefix, "could_have_sold": could}

    at: dict[str, dict[str, Any]] = {}
    for m in CHECK_MINUTES:
        if m > minutes:
            at[str(m)] = {"usd": None, "pct": None, "reason": _BEYOND_WINDOW}
        elif m > last_offset:
            at[str(m)] = {"usd": None, "pct": None, "reason": _AFTER_CLOSE}
        else:
            row = by_minute[m]
            at[str(m)] = {"usd": row.bid_move_usd, "pct": row.bid_move_pct,
                          "reason": None if row.present else row.reason}

    entry_mark = by_minute.get(0)
    shown = [r for r in rows if r.present]
    tiers = {r.tier for r in shown}
    tier = (None if not tiers else
            RECORDED_DELAYED if RECORDED_DELAYED in tiers else REALTIME_RECORDED)
    return {
        "minutes_requested": minutes,
        "minutes_expected": len(expected),
        "minutes_present": len(present),
        "minutes_observed_after_fill": len(observed),
        "minutes_with_a_snapshot": snapshot_minutes,
        "coverage": (len(present) / len(expected)) if expected else None,
        "snapshot_coverage": (snapshot_minutes / len(expected)) if expected else None,
        "clipped_at_close": last_offset < minutes,
        "minutes_after_close": minutes - last_offset,
        "entry_mark": (None if entry_mark is None else {
            "bid_move_usd": entry_mark.bid_move_usd, "bid_move_pct": entry_mark.bid_move_pct,
            "staleness_s": entry_mark.staleness_s, "post_fill": entry_mark.post_fill,
            "reason": None if entry_mark.present else entry_mark.reason}),
        "peak_bid_move": _point(peak),
        "worst_bid_move": _point(worst),
        "touch": touch,
        "touched_at_12": touch.get("12", {}).get("touched"),
        "could_have_sold_at_12": touch.get("12", {}).get("could_have_sold"),
        "bid_move_at": at,
        "max_staleness_s": max((r.staleness_s for r in shown if r.staleness_s is not None),
                               default=None),
        "tier": tier,
        "source": source,
    }


def build_entry_tracks(entry: Entry, book: SessionBook, *, minutes: int = DEFAULT_MINUTES,
                       max_asof_age_s: float = MAX_ASOF_AGE_S) -> EntryResult:
    """One entry's tracks against one date's recorded book. Pure; no I/O.

    One track per source the contract was recorded by in the window. Normally
    one. Two or more means the source changed mid-window: each track is built
    from its own source's rows and snapshots only, every track is flagged
    ``source_split``, and the one with the most minutes present is ``primary``.
    """
    day = market_date(entry.opened_at)
    session = session_for(day)
    if session is None:
        return EntryResult(entry, day, minutes, None,
                           "the market was closed on the entry's Eastern date", ())
    if not session.contains(entry.opened_at):
        return EntryResult(entry, day, minutes, session.close,
                           "opened outside the regular session", ())
    grid: list[tuple[int, dt.datetime]] = []
    for k in range(0, minutes + 1):
        at = entry.opened_at + dt.timedelta(minutes=k)
        if at >= session.close:                  # never past the close
            break
        grid.append((k, at))
    last_offset = grid[-1][0]
    window_lo = entry.opened_at - dt.timedelta(seconds=max_asof_age_s)
    window_hi = grid[-1][1]
    seen = sorted({q.source for q in book.quotes.get(entry.occ_symbol, ())
                   if window_lo <= q.effective_at <= window_hi})
    every = book.all_stamp_times()
    split = len(seen) > 1
    built: list[tuple[str | None, tuple[MinuteRow, ...], dict[str, Any]]] = []
    for source in (seen or [None]):
        rows = _track_for_source(entry, grid, source, book, every, max_asof_age_s, split=split)
        captured = ([q.ingest_ts for q in book.quotes.get(entry.occ_symbol, ())
                     if q.source == source] if source is not None else [])
        built.append((source, rows,
                      _summarise(rows, minutes=minutes, last_offset=last_offset,
                                 source=source,
                                 snapshot_minutes=_minutes_with_a_snapshot(
                                     captured, entry.opened_at, last_offset))))
    # The track with the most minutes present; a tie goes to the lexicographically
    # smallest source, so the choice is a function of the rows and not of order.
    best = max(b[2]["minutes_present"] for b in built)
    primary = min((i for i, b in enumerate(built) if b[2]["minutes_present"] == best),
                  key=lambda i: built[i][0] or "")
    tracks = tuple(Track(source=src, primary=(i == primary), source_split=split,
                         sources_seen=tuple(seen), rows=rows, summary=summary)
                   for i, (src, rows, summary) in enumerate(built))
    return EntryResult(entry, day, minutes, session.close, None, tracks)


# ------------------------------------------------------------------------ run
@dataclass(frozen=True, slots=True)
class RunResult:
    results: tuple[EntryResult, ...]
    minutes: int
    max_asof_age_s: float
    generated_at: dt.datetime
    entries_source: str
    notes: tuple[str, ...]
    books: tuple[SessionBook, ...]

    @property
    def run_id(self) -> str:
        """A name derived from what was asked, so a re-run replaces its own
        files rather than adding a second copy."""
        payload = json.dumps(
            {"v": SCHEMA_VERSION, "minutes": self.minutes, "max": self.max_asof_age_s,
             "entries": sorted(r.entry.key for r in self.results)}, sort_keys=True)
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]


def run_tracks(entries: Iterable[Entry], book_root: str | Path, *,
               minutes: int = DEFAULT_MINUTES, max_asof_age_s: float = MAX_ASOF_AGE_S,
               generated_at: dt.datetime | None = None, entries_source: str = "json",
               notes: Sequence[str] = ()) -> RunResult:
    """Track every entry against the recorded book. One book read per Eastern date."""
    if not 1 <= int(minutes) <= 390:
        raise ValueError(f"minutes must be between 1 and 390, got {minutes!r}")
    stamp = generated_at or dt.datetime.now(UTC)
    if stamp.tzinfo is None:
        raise ValueError("generated_at must be timezone-aware")
    folded = _fold(entries)
    by_day: dict[dt.date, list[Entry]] = {}
    for e in folded:
        by_day.setdefault(market_date(e.opened_at), []).append(e)
    books: dict[dt.date, SessionBook] = {}
    for day, group in by_day.items():
        books[day] = read_session_book(book_root, day, {e.occ_symbol for e in group})
    results = tuple(build_entry_tracks(e, books[market_date(e.opened_at)], minutes=int(minutes),
                                       max_asof_age_s=max_asof_age_s) for e in folded)
    return RunResult(results=results, minutes=int(minutes), max_asof_age_s=max_asof_age_s,
                     generated_at=stamp.astimezone(UTC), entries_source=entries_source,
                     notes=tuple(notes), books=tuple(books[d] for d in sorted(books)))


# --------------------------------------------------------------------- output
def _r(value: Any, places: int = 6) -> Any:
    """JSON-safe: floats rounded, a non-finite number becomes ``None``."""
    if isinstance(value, float):
        return round(value, places) if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _r(v, places) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_r(v, places) for v in value]
    return value


def _et(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(ET).isoformat()


def result_records(result: RunResult) -> list[dict[str, Any]]:
    """The run as JSON-ready records: one header, then each entry and its minutes."""
    out: list[dict[str, Any]] = [{
        "kind": "run", "schema_version": SCHEMA_VERSION, "run_id": result.run_id,
        "generated_at": result.generated_at.isoformat(), "entries_source": result.entries_source,
        "minutes": result.minutes, "max_asof_age_s": result.max_asof_age_s,
        "entries": len(result.results), "notice": NOTICE, "not_a_live_fill": True,
        "touch_usd": list(TOUCH_USD), "check_minutes": list(CHECK_MINUTES),
        "notes": list(result.notes),
        "book": [{"date": b.day.isoformat(), "files": b.files, "snapshots": b.snapshots,
                  "snapshots_mixed_refused": b.snapshots_mixed,
                  "snapshots_undated": b.snapshots_undated,
                  "rows_in_mixed_snapshots_dropped": b.rows_dropped_mixed,
                  "rows_undated": b.rows_undated,
                  "files_unreadable": list(b.skipped_files)} for b in result.books],
    }]
    for res in result.results:
        e = res.entry
        base = {
            "entry_key": e.key, "occ_symbol": e.occ_symbol, "opened_at": _et(e.opened_at),
            "market_date": res.day.isoformat(), "fill_price": e.entry_price,
            "quantity": e.quantity, "venue": e.venue, "fill_tier": e.venue_tier,
            "not_a_live_fill": True, "basis": BASIS,
        }
        if res.refused is not None:
            out.append({"kind": "entry", **base, "refused": res.refused, "source": None,
                        "tier": None, "tracks": 0})
            continue
        for track in res.tracks:
            out.append({
                "kind": "entry", **base, "refused": None, "source": track.source,
                "tier": track.summary["tier"], "primary": track.primary,
                "source_split": track.source_split, "sources_seen": list(track.sources_seen),
                "session_close": _et(res.session_close), "summary": track.summary,
                "notice": NOTICE,
            })
            for row in track.rows:
                out.append({
                    "kind": "minute", "entry_key": e.key, "occ_symbol": e.occ_symbol,
                    "track_source": track.source, "source_split": track.source_split,
                    "minute": row.minute, "at": _et(row.at), "quote_at": _et(row.quote_at),
                    "staleness_s": row.staleness_s, "bid": row.bid, "ask": row.ask,
                    "mid": row.mid, "bid_move_usd": row.bid_move_usd,
                    "bid_move_pct": row.bid_move_pct, "mid_move_usd": row.mid_move_usd,
                    "mid_move_pct": row.mid_move_pct, "underlying": row.underlying,
                    "underlying_move_bps": row.underlying_move_bps,
                    "underlying_basis": "book spot", "underlying_gap": row.underlying_reason,
                    "gap": row.reason, "source": row.source, "tier": row.tier,
                    "post_fill": row.post_fill, "age_basis": row.age_basis,
                    "snapshot_key": row.snapshot_key, "fill_price": e.entry_price,
                    "not_a_live_fill": True, "basis": BASIS,
                })
    return [_r(rec) for rec in out]


def _fmt(value: float | None, spec: str, none: str = "-") -> str:
    return none if value is None else format(value, spec)


def _headline(summary: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    cov = summary["coverage"]
    snap = summary["snapshot_coverage"]
    lines.append(
        f"  coverage {summary['minutes_present']}/{summary['minutes_expected']} marks served "
        f"by an as-of quote up to {MAX_ASOF_AGE_S:.0f} s old "
        f"({_fmt(None if cov is None else cov * 100, '.0f')}%), "
        f"{summary['minutes_observed_after_fill']} struck after the fill"
        + (f"; session ends {summary['minutes_after_close']} minute(s) short of the window"
           if summary["clipped_at_close"] else ""))
    lines.append(
        f"  snapshots {summary['minutes_with_a_snapshot']}/{summary['minutes_expected']} "
        f"minutes in which one was captured, no as-of carry "
        f"({_fmt(None if snap is None else snap * 100, '.0f')}%)")
    mark = summary["entry_mark"]
    if mark is not None:
        lines.append("  entry mark (quote the fill was struck against): " + (
            f"bid {_fmt(mark['bid_move_usd'], '+.2f')} $/contract, "
            f"{'after' if mark['post_fill'] else 'BEFORE'} the fill, "
            f"{_fmt(mark['staleness_s'], '.0f')} s old"
            if mark["bid_move_usd"] is not None else f"gap ({mark['reason']})"))
    for label, key in (("peak bid move", "peak_bid_move"), ("worst bid move", "worst_bid_move")):
        p = summary[key]
        lines.append(f"  {label}: " + (
            f"{p['usd']:+.2f} $/contract ({p['pct']:+.1f}%) at minute {p['minute']}"
            if p else "none observed after the fill"))
    for thr, t in summary["touch"].items():
        said = {True: "yes", False: "no", None: "unknown"}[t["could_have_sold"]]
        lines.append(
            f"  bid first at fill+${thr}: "
            + ("never seen" if t["first_minute"] is None else f"minute {t['first_minute']}")
            + f"  -> seen at a mark: {'yes' if t['touched'] else 'no'}; could have sold: {said}"
            + ("" if t["prefix_complete"] is not False
               else "  (minutes before the touch are missing)"))
    for m, v in summary["bid_move_at"].items():
        lines.append(f"  bid move at {m:>2} min: " + (
            f"{v['usd']:+.2f} $/contract ({v['pct']:+.1f}%)" if v["usd"] is not None
            else f"- ({v['reason']})"))
    return lines


def render_text(result: RunResult) -> str:
    """The run as a plain-text table, one block per entry and track."""
    lines = [
        "ENTRY TRACK: the premium of each position in the minutes after its fill",
        f"NOT LIVE FILLS: {NOTICE}.",
        f"generated {result.generated_at.astimezone(ET).isoformat()}  run {result.run_id}  "
        f"entries {len(result.results)}  window {result.minutes} min  "
        f"as-of limit {result.max_asof_age_s:.0f} s  entries from {result.entries_source}",
    ]
    lines.extend(f"note: {n}" for n in result.notes)
    for b in result.books:
        extra = []
        if b.skipped_files:
            extra.append(f"{len(b.skipped_files)} UNREADABLE file(s)")
        if b.snapshots_mixed:
            extra.append(f"{b.snapshots_mixed} mixed-source snapshot(s) refused")
        if b.snapshots_undated or b.rows_undated:
            extra.append(f"{b.snapshots_undated} snapshot(s) / {b.rows_undated} row(s) undated")
        lines.append(f"book {b.day}: {b.files} file(s), {b.snapshots} snapshot(s)"
                     + (f"  [{'; '.join(extra)}]" if extra else ""))
    for res in result.results:
        e = res.entry
        lines += ["", "=" * 100,
                  f"{e.occ_symbol}  opened {e.opened_at.astimezone(ET):%Y-%m-%d %H:%M:%S} ET  "
                  f"fill {e.entry_price:.4f} x{e.quantity}  venue {e.venue or 'unknown'} "
                  f"(fill tier {e.venue_tier})"]
        if res.refused is not None:
            lines.append(f"  NO TRACK: {res.refused}")
            continue
        for track in res.tracks:
            s = track.summary
            tag = "" if not track.source_split else (
                "  PRIMARY" if track.primary else "  SECONDARY") + \
                f" of a split track ({', '.join(track.sources_seen)}); never blended"
            lines.append(f"-- source {track.source or 'none recorded'}  tier "
                         f"{s['tier'] or 'n/a'}{tag}  (recorded quotes, not live fills)")
            lines += _headline(s)
            lines.append(f"  {'min':>3} {'at ET':>8} {'quoted':>8} {'stale':>5} {'bid':>7} "
                         f"{'ask':>7} {'mid':>7} {'bid$':>8} {'bid%':>7} {'mid$':>8} "
                         f"{'mid%':>7} {'und bp':>7}  note")
            for r in track.rows:
                at = r.at.astimezone(ET).strftime("%H:%M:%S")
                qa = "-" if r.quote_at is None else r.quote_at.astimezone(ET).strftime("%H:%M:%S")
                note = (f"GAP: {r.reason}" if r.reason is not None and r.bid is None
                        else (r.reason or ""))
                if r.present and r.post_fill is False:
                    note = (note + " " if note else "") + "struck BEFORE the fill"
                lines.append(
                    f"  {r.minute:>3} {at:>8} {qa:>8} {_fmt(r.staleness_s, '.0f'):>5} "
                    f"{_fmt(r.bid, '.2f'):>7} {_fmt(r.ask, '.2f'):>7} {_fmt(r.mid, '.2f'):>7} "
                    f"{_fmt(r.bid_move_usd, '+.2f'):>8} {_fmt(r.bid_move_pct, '+.1f'):>7} "
                    f"{_fmt(r.mid_move_usd, '+.2f'):>8} {_fmt(r.mid_move_pct, '+.1f'):>7} "
                    f"{_fmt(r.underlying_move_bps, '+.1f'):>7}  {note}".rstrip())
    return "\n".join(lines) + "\n"


def render_digest(result: RunResult) -> str:
    """One line per entry and track: the screen's view of a long run."""
    lines = [f"NOT LIVE FILLS (recorded quotes, minute marks).  run {result.run_id}, "
             f"{len(result.results)} entr{'y' if len(result.results) == 1 else 'ies'}, "
             f"{result.minutes} min window",
             f"{'contract':<22} {'opened ET':<9} {'fill':>7} {'source':<14} {'tier':<16} "
             f"{'cov':>7} {'snap':>7} {'peak$':>8} {'worst$':>8} {'@15':>8} {'@30':>8} "
             f"{'@60':>8} {'seen':>5} {'+12?':>5}",
             "cov = marks served by an as-of quote up to 150 s old; snap = minutes in which a "
             "snapshot was captured (no carry); seen = bid at fill+$12 at some mark; "
             "+12? = could have sold (? = unknown)"]
    for res in result.results:
        e = res.entry
        head = f"{e.occ_symbol:<22} {e.opened_at.astimezone(ET):%H:%M:%S} {e.entry_price:>7.2f}"
        if res.refused is not None:
            lines.append(f"{head} no track: {res.refused}")
            continue
        for t in res.tracks:
            s = t.summary
            peak, worst = s["peak_bid_move"], s["worst_bid_move"]
            cov = f"{s['minutes_present']}/{s['minutes_expected']}"
            snap = f"{s['minutes_with_a_snapshot']}/{s['minutes_expected']}"
            c12 = s["touch"]["12"]["could_have_sold"]
            seen12 = "yes" if s["touch"]["12"]["touched"] else "no"
            lines.append(
                f"{head} {(t.source or 'none'):<14} {(s['tier'] or 'n/a'):<16} {cov:>7} {snap:>7} "
                f"{_fmt(peak and peak['usd'], '+.2f'):>8} {_fmt(worst and worst['usd'], '+.2f'):>8} "
                + " ".join(f"{_fmt(s['bid_move_at'][m]['usd'], '+.2f'):>8}" for m in ("15", "30", "60"))
                + f" {seen12:>5} {({True: 'yes', False: 'no', None: '?'})[c12]:>5}"
                + (" SPLIT" if t.source_split else ""))
    return "\n".join(lines) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_run(result: RunResult, out_dir: str | Path) -> tuple[Path, Path]:
    """Write the run's JSONL and plain-text table. Returns ``(jsonl, txt)``.

    Named from the run's inputs, so a re-run replaces its own files; written to
    a temporary name and moved into place so a reader never sees half a file.
    """
    out = Path(out_dir)
    stem = f"entry_track-{result.run_id}"
    body = "".join(json.dumps(rec, sort_keys=True, separators=(",", ":"), allow_nan=False)
                   + "\n" for rec in result_records(result))
    jsonl, txt = out / f"{stem}.jsonl", out / f"{stem}.txt"
    _write_atomic(jsonl, body)
    _write_atomic(txt, render_text(result))
    return jsonl, txt


# ------------------------------------------------------------------------ CLI
_SQLITE_MAGIC = b"SQLite format 3\x00"


def _load_entries(path: Path) -> tuple[list[Entry], list[str], str]:
    """``(entries, notes, kind)``: a JSON list, or the ledger's SQLite file."""
    with path.open("rb") as handle:
        head = handle.read(len(_SQLITE_MAGIC))
    if head == _SQLITE_MAGIC:
        entries, notes = entries_from_ledger(path)
        return entries, notes, "ledger"
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name} is neither a SQLite ledger nor valid JSON: {exc}") from exc
    return entries_from_json(items), [], "json"


def _book_root(path: Path) -> Path:
    """The directory that holds ``option_book/``, given it or ``option_book`` itself."""
    path = path.expanduser()
    if (path / DIR_NAME).is_dir():
        return path
    if path.name == DIR_NAME and path.is_dir():
        return path.parent
    raise ValueError(f"no {DIR_NAME}/ directory under {path.name or path}")


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tbot.research.entry_track",
        description="The premium of each position in the minutes after its fill, from the "
                    "recorded option book. Recorded quotes, not live fills.")
    parser.add_argument("--entries", required=True,
                        help="JSON list of {occ_symbol, opened_at, entry_price, quantity?, "
                             "venue?} or the ledger's SQLite file (read-only)")
    parser.add_argument("--book-dir", required=True,
                        help="directory holding option_book/ (the config's parquet_dir)")
    parser.add_argument("--out", required=True, help="directory for the JSONL and text table")
    parser.add_argument("--minutes", type=int, default=DEFAULT_MINUTES,
                        help=f"minutes after the fill to track (default {DEFAULT_MINUTES})")
    args = parser.parse_args(argv)
    try:
        entries_path = Path(args.entries).expanduser()
        entries, notes, kind = _load_entries(entries_path)
        root = _book_root(Path(args.book_dir))
        result = run_tracks(entries, root, minutes=args.minutes,
                            generated_at=now or dt.datetime.now(UTC),
                            entries_source=kind, notes=notes)
    except (OSError, ValueError, sqlite3.Error, LedgerUnreadable) as exc:
        print(f"entry_track: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    jsonl, txt = write_run(result, Path(args.out).expanduser())
    sys.stdout.write(render_digest(result))
    print(f"wrote {jsonl}\nwrote {txt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
