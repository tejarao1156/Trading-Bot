"""The per-contract option book, written to Parquet instead of thrown away.

Every cycle this bot downloads and parses the whole TSLA chain -- 4,720 rows on
the captured 2026-09-03 book, each with a bid, an ask, *real* displayed sizes,
the vendor's greeks and its own last-trade stamp -- writes **twelve aggregate
numbers** into ``chain_summary`` and drops the rest on the floor. Measured on
the live ledger, read-only at 2026-09-21T02:35Z: 6,159 snapshots recorded, which is
15,750,783 contract quotes that existed, were paid for with a request, were parsed into objects, and then
were garbage collected. The per-contract price record this project holds is
**zero rows** -- there is no such table -- so no option-level strategy has ever
been backtested here, and none can be until something writes the rows down.

``history._chain_summary_row`` already says where they belong::

    One row per snapshot. Raw per-contract rows belong in Parquet, not here.
    Measured: a full chain every minute is 221 MB a day, which fills the
    Postgres free tier in under two days.

This is that Parquet writer, and ``parquet_dir`` -- derived in ``load_config``
since the first commit and listed by ``tests/test_config.py`` as a key nothing
reads -- is finally its destination.

What this module promises
-------------------------

**It never raises and never blocks the cycle.** It is called from
``Application._record_history``, which runs *after* ``engine.tick`` has
returned and is therefore outside the 15-second ingest deadline
(``engine.ingest_deadline_s``, enforced inside ``tick`` at ``engine.py:671``).
Every failure is caught, counted and logged; the loop goes on.

**Every write is idempotent on ``(snapshot_key, occ_symbol)``.** One snapshot is
one file, named deterministically from its own ``snapshot_key``, written to a
temporary name and moved into place with ``os.replace``. Re-running a cycle
rewrites that one file rather than appending a second copy, and a process
killed mid-write leaves the previous file untouched: a reader never sees a
half-written footer, because the half-written bytes never carry the final name.
Compaction preserves the same key, and :func:`load_option_book` de-duplicates on
it a second time, so even a crash between "merged file written" and "parts
deleted" reads back as one row per key.

**Unknown stays unknown.** ``bid_size`` and ``ask_size`` are NULL on a source
that publishes no sizes rather than zero; ``mid`` is NULL on a one-sided or
crossed quote rather than a phantom price; ``volume_known`` and
``open_interest_known`` travel beside the numbers they qualify, and so do
``iv_known`` and ``vega_known``, because two of the three chain parsers here
write ``vega=0.0`` without computing anything and one of them used to write
``iv=0.0`` the same way.

**Provenance travels with every row.** ``source``, ``greeks_source``,
``greeks_solved_at``, ``solved_rate``, ``solved_rate_source``, ``data_age_s``,
``age_is_measured``, ``assumed_delay_s`` and ``publisher_stamped`` are all on
the row, so a modelled delta can never be read back as a recorded one and a
900-second-old book can never be read back as a live one. Tiers are never
blended: a file holds whatever the cycle's chosen source said, labelled with
that source's name -- and, since 2026-09-20, with the instant its modelled
greeks were priced at, which is what tells the rows solved at their arrival
instant from the ones solved at the instant their quotes were struck. Counted
per file at 2026-09-21T02:26Z -- never from a unified dataset schema, which is inferred
from the first fragment and cannot see a column the newest files added --
4,264 of 1,542,182 Nasdaq rows carry a `greeks_solved_at`, 0.28%. See
`column_coverage` below.

What it records, and what it costs
----------------------------------

A bounded research band, not the whole book. The default is ``|delta|`` between
0.02 and 0.70 with ``dte <= 60``, which strictly contains the band the engine
can actually trade -- ``single_leg_delta_min`` 0.08 to ``single_leg_delta_max``
0.65, ``max_dte`` 45 -- with headroom on every side, so a backtest can ask
whether *widening* the traded band would have paid. Measured on the 2026-09-03
book at spot $372.81: **602 of 4,720 contracts**, 12.8% of the file, across 11
expiries, and every one of them had a two-sided quote.

One snapshot of that band, written alone, is **45,161 bytes** on disk, and
``record()`` takes **6.9 ms** to produce it -- 1.5 ms building the 602 rows and
the rest writing the file. Both exact, measured on the captured file by the
code below.

A whole 390-cycle session is not exact, because this machine has no network and
there is no second captured session to difference against. The session figures
come from that same real book re-priced along a random walk at TSLA's measured
$0.38 median five-minute move. They are a model and are labelled as one; the
byte counts are stable to the byte across runs, the latencies move a few
tenths:

=======================  ==========  ======  ===============================
``..._compact_every``      session    files  ``record()`` median / p90 / max
=======================  ==========  ======  ===============================
1 (never merge)            18.53 MB     390  4.9 / 5.4 /  18.1 ms
30 (the default)            6.34 MB      13  5.1 / 5.4 /  69.0 ms
78                          5.99 MB       5  5.1 / 5.5 / 136.9 ms
one merge per session       5.40 MB       1  5.8 / 6.6 /  19.4 ms
=======================  ==========  ======  ===============================

Merging is what makes the difference and it is not free cleverness: 390 files a
session is 97,500 a year, and ``occ_symbol``, ``strike``, ``expiry`` and
``right`` are byte-identical across every snapshot of a session, so one
dictionary per session does the work of 390. The default is 30 rather than the
smallest number in that column, because the last row's 5.40 MB is bought by
holding every part unmerged until shutdown -- 18 MB of them, and a kill before
``flush`` keeps all 390 files. Thirty bounds the loose parts at about 1.3 MB,
costs 0.94 MB of session size, and puts the one visible latency spike -- a
**69 ms** merge -- once every thirty cycles, on a stage that runs after the
cycle has already decided.

So: about **6.3 MB a session**, against a 2 MB target, and the gap is reported
rather than closed by quietly narrowing the band. 602 rows x 390 cycles is
234,780 rows, and 2 MB of that is 8.5 bytes a row, which the eight IEEE-754
doubles that genuinely move every minute cannot fit. The three ways to reach
2 MB are a band about a third this wide, recording one cycle in three, or
storing prices and greeks as float32 -- and each of them throws away exactly
the data this module exists to stop throwing away. ``option_book_max_dte`` and
the two delta bounds are configuration, so an operator who wants the smaller
file can have it and can see on this table what it cost.

Against a 60-second cycle, a 5 ms median and a 5.4 ms p90 is **0.009%** of the
budget, and the whole session's recording adds up to about **2 seconds** spread
over six and a half hours.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import math
import os
import re
import threading
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.history import snapshot_key

log = logging.getLogger(__name__)

__all__ = [
    "DIR_NAME",
    "SCHEMA",
    "OptionBookRecorder",
    "band_rows",
    "inventory",
    "load_option_book",
]

DIR_NAME = "option_book"
"""Sub-directory of ``parquet_dir``. Named so a second dataset can live beside it."""

DEFAULT_MIN_ABS_DELTA = 0.02
"""Floor of the recorded band.

Below 0.02 a contract is a lottery ticket whose quoted mid is mostly spread:
the repository's own measurement is that options under $0.25 have a median
spread of 100% of mid, and the cost gate rejects them before anything else is
considered. The floor is also what keeps ``delta == 0.0`` out of the record --
that is not a measurement, it is what ``nasdaq_chain._build`` and
``yahoo_chain.build_quote`` both write when the implied-vol solve failed, and a
row whose delta could not be solved cannot honestly be placed in a delta band.
"""

DEFAULT_MAX_ABS_DELTA = 0.70
"""Ceiling of the recorded band. ``single_leg_delta_max`` is 0.65; this leaves
headroom above the traded band so a backtest can ask whether the ceiling is in
the right place, which it cannot do from data that stops at the ceiling."""

DEFAULT_MAX_DTE = 60
"""Days to expiry recorded, inclusive, against ``max_dte`` of 45 for the traded
universe. Same reason as the delta ceiling. Zero-DTE is included: an option
expiring today is a real instrument with a real strategy attached to it."""

DEFAULT_COMPACT_EVERY = 30
"""Part files merged into one, and ``1`` means never merge.

Thirty is half an hour at the 60-second cadence. It is a trade between file
size and how much sits unmerged: see the table in the module docstring, where
never merging costs 18.53 MB a session and merging once at shutdown costs
5.40 MB but leaves all 390 parts on the floor if the process is killed first.
"""

_COMPRESSION = "zstd"
"""Measured against snappy on the real book: 42,827 bytes against 51,004 for the
same 602 rows, at about 0.5 ms more write time. Both ship in every pyarrow
wheel, so neither is a new dependency."""

SCHEMA = pa.schema([
    # ---- the natural key ----
    ("snapshot_key", pa.string()),
    ("occ_symbol", pa.string()),
    # ---- the contract ----
    ("root", pa.string()),
    ("right", pa.string()),
    ("strike", pa.float64()),
    ("expiry", pa.date32()),
    ("dte", pa.int16()),
    # ---- the quote ----
    ("bid", pa.float64()),
    ("ask", pa.float64()),
    # NULL, never zero. Yahoo and Nasdaq publish no displayed size at all, and
    # reading that as zero once made every order look unfillable.
    ("bid_size", pa.float64()),
    ("ask_size", pa.float64()),
    # NULL on a one-sided or crossed quote, which is what `OptionQuote.mid`
    # already refuses to invent. The refusal is information: it says this
    # contract could not have been priced at this instant.
    ("mid", pa.float64()),
    # NULL when the vendor sent no last price (DATA-8, 21 Nov 2026). Every parser writes the stand-in 0.0
    # for "no last", which a trade cannot be (the smallest tick is $0.01), and 7,761 rows stored it as a
    # price. `OptionQuote.last` stays a float, so nothing that reads a quote changes; only this column says
    # unknown. Rows written before this carry the 0.0.
    ("last", pa.float64()),
    # When that last trade happened, per the vendor. NULL on a source that does
    # not stamp its rows. On the captured Cboe book 4,216 of 4,720 rows carry
    # one and they run weeks old -- which is the single cheapest way for a
    # backtest to tell a live quote from a relic.
    #
    # On Webull read it as the vendor price stamp, not as the time of a trade (DATA-8, 21 Nov 2026):
    # `last_trade_time` moves like a quote stamp there (915 of 3,096 pre-market rows carried a "last
    # trade" after 07:00). The column keeps its name; 13 test files and the parquet history carry it.
    #
    # Microseconds, matching the other three timestamp columns, even though
    # Cboe's stamps are whole seconds. A second-resolution column looked like a
    # free four bytes and is not: pyarrow *truncates* a finer stamp into it
    # without raising -- verified -- so the day a vendor started publishing
    # milliseconds the record would have quietly rounded them away.
    ("last_trade_at", pa.timestamp("us", tz="UTC")),
    ("volume", pa.float64()),
    ("volume_known", pa.bool_()),
    ("open_interest", pa.float64()),
    ("open_interest_known", pa.bool_()),
    # ---- the greeks, with the flag that says whose they are ----
    ("iv", pa.float64()),
    # Whether anybody solved that volatility. `nasdaq_chain` wrote
    # `implied_vol(...) or 0.0`, so a refusal became a confident zero with
    # `vega_known=True` beside it. NULL on the 1.5M rows written before this
    # column existed.
    ("iv_known", pa.bool_()),
    ("delta", pa.float64()),
    ("gamma", pa.float64()),
    ("theta", pa.float64()),
    ("vega", pa.float64()),
    ("vega_known", pa.bool_()),
    # ---- the snapshot the row came from ----
    ("snapshot_ts", pa.timestamp("us", tz="UTC")),
    ("ingest_ts", pa.timestamp("us", tz="UTC")),
    # The market's date, Eastern, from `compute.timeto.market_date`. Also the
    # partition. Stored as a column as well so a reader that globs the files
    # directly never has to parse a directory name to know what session a row
    # belongs to.
    ("market_date", pa.date32()),
    ("source", pa.string()),
    ("spot", pa.float64()),
    ("underlying_last", pa.float64()),
    ("underlying_realtime", pa.bool_()),
    # ---- provenance of the freshness claim ----
    ("data_age_s", pa.float64()),
    ("age_is_measured", pa.bool_()),
    # NULL when the age was measured: an assumption that was not made is not an
    # assumption of zero. Same rule `chain_summary` follows.
    ("assumed_delay_s", pa.float64()),
    ("publisher_stamped", pa.bool_()),
    # ---- provenance of the numbers ----
    ("greeks_source", pa.string()),
    # WHEN the modelled greeks were priced, which `greeks_source` cannot say.
    # Until 2026-09-20 `nasdaq_chain` solved every row at the instant the file
    # arrived, on a book it declares 900 seconds old -- and a whole weekend old
    # out of session, which is 78.9% of the 1,542,182 Nasdaq rows on disk,
    # read-only at 2026-09-21T02:26Z.
    # Those rows read back NULL, so a study can tell them from the corrected
    # ones instead of averaging two tiers. NULL is also the right answer for
    # Cboe, which publishes its own greeks and priced nothing here.
    ("greeks_solved_at", pa.timestamp("us", tz="UTC")),
    ("solved_rate", pa.float64()),
    ("solved_rate_source", pa.string()),
    # ---- provenance of the FIELDS, where it differs from the snapshot's ----
    #
    # Six columns above describe the snapshot. These three describe the row,
    # and they exist because a snapshot-level label cannot say "these five
    # rows' greeks are a second vendor's and the other 2,288 are solved here".
    # A study that cannot tell them apart will average them, and the whole
    # point of this record is that a modelled number never reads as a recorded
    # one.
    #
    # NULL on every row written before 2026-09-19 and on every row the overlay
    # did not touch, which is the normal case: `pq.read_table(path,
    # schema=SCHEMA)` fills a column an older file does not have, so the
    # history stays readable rather than needing a migration.
    #
    # When the venue says this contract's overlaid fields were true. The one
    # thing no free chain in this tree publishes: `age_is_measured` is 0 on
    # every row of the live `chain_summary` (6,159 of them, queried read-only
    # 2026-09-21T02:32Z).
    ("quoted_at", pa.timestamp("us", tz="UTC")),
    # That stamp as an age, against the snapshot's own ingest time, so a reader
    # need not carry two clocks to compare it with `data_age_s` beside it.
    ("quote_age_s", pa.float64()),
    # `field=source;field=source`, sorted, for every value on this row that did
    # not come from `source`. A string rather than a map because it is read by
    # eye as often as by code, and because a map column is not worth a
    # dependency for a field that is empty on 99% of rows.
    ("field_sources", pa.string()),
    ("recorded_at", pa.timestamp("us", tz="UTC")),
    # ---- fetched or carried (N22 a, 20 Nov 2026), record only ----
    #
    # `ingest_ts` is one instant for every row of a snapshot, and the Webull builder re-writes its warm cache
    # into each snapshot, so a row fetched ten minutes ago carried the same `ingest_ts` as one fetched a
    # second ago (43% of 19 Nov's session rows). These two say which is which. `fetched_at` is when the
    # builder received the answer (this read's instant, or the earlier arrival of a cached copy) and
    # `carried` is True for a copy that was not answered in this read. NULL in both on every row of every
    # other source and on every row written before this column existed: unknown is not "fresh". Nothing
    # reads them yet.
    ("fetched_at", pa.timestamp("us", tz="UTC")),
    ("carried", pa.bool_()),
    # ---- which part of the day, and how much of the chain (DATA-2, 21 Nov 2026), record only ----
    #
    # A book read before the open or after the close is the hot band plus one warm slice, and was written
    # under the same source name as a session book (put/call 0.48, 1.49, 0.40, 1.48 across one closed
    # market). `session_phase` is `pre`, `session`, `post` or `closed` at the instant the bot RECEIVED the
    # book, from the exchange calendar; `book_scope` is `full` only when the builder holds every contract it
    # selected, else `partial`. Both are one value per snapshot, repeated on its rows. NULL = unknown: a
    # source that never says its scope (every source but `webull_chain`), a calendar that could not answer,
    # and every row written before this column existed. Unknown is never `full`. No reader reads them yet.
    ("session_phase", pa.string()),
    ("book_scope", pa.string()),
    # ---- which greeks the vendor published (DATA-8, 21 Nov 2026), record only ----
    #
    # `delta`, `gamma` and `theta` are stored as 0.0 when the vendor sent none, as `vega` and `iv` are,
    # and a stored zero cannot say whether the vendor published it. These say. True / False only where the
    # producer can tell (the Webull quote parser, from the presence of the key); NULL for a source that never says
    # (Cboe, Nasdaq, Yahoo, the replays) and for every row written before this column existed. Never True
    # by default. No reader reads them yet.
    ("delta_known", pa.bool_()),
    ("gamma_known", pa.bool_()),
    ("theta_known", pa.bool_()),
])

_FIELD_NAMES = tuple(f.name for f in SCHEMA)

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _part_name(key: str) -> str:
    """A filesystem name that is a pure function of the snapshot key.

    Deterministic because that is the whole idempotency mechanism: the same
    cycle re-run produces the same name, ``os.replace`` puts the new bytes over
    the old, and the row count does not move.

    The digest is not decoration. ``snapshot_key`` distinguishes a
    publisher-stamped snapshot from a cycle-bucketed one by the single
    character between source and timestamp -- ``cboe_delayed@...`` against
    ``nasdaq~...`` -- and both of those characters, along with the ``:`` in an
    ISO time, are exactly what a sanitiser has to replace. Sanitising alone
    would map two genuinely different keys onto one file. The readable prefix
    is kept so an operator can see what a file is without opening it.
    """
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    return f"part-{_SAFE.sub('-', key)[:80]}-{digest}.parquet"


def _book_name(keys: list[str]) -> str:
    """The name of a compacted file, derived from the snapshots inside it.

    Deterministic for the same set of snapshots, so re-running a compaction
    that was interrupted lands on the same file rather than making a second
    one.
    """
    digest = hashlib.sha1("\n".join(sorted(keys)).encode("utf-8")).hexdigest()[:16]
    return f"book-{len(keys):04d}-{digest}.parquet"


def _day_dir(root: Path, asof: dt.date) -> Path:
    """Hive-style, so duckdb and pyarrow.dataset can both read the tree as-is."""
    return Path(root) / DIR_NAME / f"date={asof.isoformat()}"


def band_rows(snap: ChainSnapshot, asof: dt.date, *,
              min_abs_delta: float = DEFAULT_MIN_ABS_DELTA,
              max_abs_delta: float = DEFAULT_MAX_ABS_DELTA,
              max_dte: int = DEFAULT_MAX_DTE,
              cycle_s: float | None = None,
              recorded_at: dt.datetime | None = None) -> list[dict[str, Any]]:
    """The rows this snapshot contributes to the record. Pure; no I/O.

    The band is applied **before** anything is built, which is the standing
    rule here stated the other way round: filtering after the fact is what put
    unaffordable contracts at the top of every ranking. Here it is only cost,
    but it is the same shape -- there is no point building 4,720 dictionaries
    to throw 4,118 of them away.

    ``asof`` is the Eastern market date, and it is a parameter rather than
    something this function derives so that the caller's date and the
    partition's date cannot disagree.
    """
    key = snapshot_key(snap, cycle_s=cycle_s)
    now = recorded_at or dt.datetime.now(dt.UTC)
    # Derived once per snapshot rather than once per row: these are constants
    # of the snapshot, and on 602 rows the difference is 602 property calls.
    age = snap.data_age_s
    measured = snap.age_is_measured
    assumed = None if measured else float(snap.assumed_delay_s)
    greeks_source = getattr(snap, "greeks_source", None)
    greeks_solved_at = getattr(snap, "greeks_solved_at", None)
    # DATA-2: one phase and one scope per snapshot, derived once here and repeated on its rows.
    session_phase = getattr(snap, "session_phase", None)
    book_scope = getattr(snap, "book_scope", None)
    rate_source = snap.solved_rate_source
    rates = snap.solved_rates
    rows: list[dict[str, Any]] = []
    for q in snap.quotes:
        if not _in_band(q, asof, min_abs_delta, max_abs_delta, max_dte):
            continue
        rows.append({
            "snapshot_key": key,
            "occ_symbol": q.occ_symbol,
            "root": q.root,
            "right": q.right,
            "strike": q.strike,
            "expiry": q.expiry,
            "dte": q.dte(asof),
            "bid": q.bid,
            "ask": q.ask,
            "bid_size": q.bid_size,
            "ask_size": q.ask_size,
            "mid": q.mid,
            # NULL for a `last` the producer says is not a trade price (the Webull parse falls back to
            # yesterday's close), as well as for a float that is not a price (DATA-8 and its review S5).
            "last": (None if getattr(q, "last_known", None) is False else _known_last(q.last)),
            "last_trade_at": q.last_trade_at,
            "volume": q.volume,
            "volume_known": q.volume_known,
            "open_interest": q.open_interest,
            "open_interest_known": q.open_interest_known,
            "iv": q.iv,
            "iv_known": q.iv_known,
            "delta": q.delta,
            "gamma": q.gamma,
            "theta": q.theta,
            "vega": q.vega,
            "vega_known": q.vega_known,
            "snapshot_ts": snap.snapshot_ts,
            "ingest_ts": snap.ingest_ts,
            "market_date": asof,
            "source": snap.source,
            "spot": snap.spot,
            "underlying_last": snap.underlying_last,
            "underlying_realtime": snap.underlying_realtime,
            "data_age_s": age,
            "age_is_measured": measured,
            "assumed_delay_s": assumed,
            "publisher_stamped": snap.publisher_stamped,
            "greeks_source": greeks_source,
            "greeks_solved_at": greeks_solved_at,
            # The rate *this* contract's greeks were solved at, or NULL when the
            # greeks are the vendor's. Carrying it per row is what lets a study
            # reprice a contract at the number it was solved at rather than at
            # whatever the curve says today -- the mismatch measured at $1.50 a
            # contract, four orders of magnitude larger than the rate move it
            # was introduced to fix.
            "solved_rate": rates.get(q.expiry) if rates else None,
            "solved_rate_source": rate_source,
            # Per row, not per snapshot: `age` and `measured` above are the
            # book's, and these are this contract's. They differ precisely when
            # a second source stamped the contracts under consideration,
            # which would be the first row of this record ever to carry a
            # staleness somebody measured. Not yet: all 174 files on disk are
            # 39 columns and NONE carries `quoted_at` at all (2026-09-19), the
            # venue being disarmed.
            "quoted_at": q.quoted_at,
            "quote_age_s": q.measured_age_s(snap.ingest_ts),
            "field_sources": (";".join(f"{f}={s}" for f, s in q.field_sources)
                              or None),
            "recorded_at": now,
            # A producer that never says (every source but `webull_chain`) leaves both None, and None is
            # NULL here: unknown is never "fresh". `carried` True is a fact (a copy) whether or not its
            # arrival instant is known. `fetched_at` is the START of the read that fetched the row.
            "fetched_at": q.fetched_at,
            "carried": q.carried,
            "session_phase": session_phase,
            "book_scope": book_scope,
            # None is NULL: a producer that never says (every source but the Webull quote parser) is not True.
            "delta_known": q.delta_known,
            "gamma_known": q.gamma_known,
            "theta_known": q.theta_known,
        })
    return rows


def _known_last(last: object) -> float | None:
    """``last`` as the book stores it: the price, or ``None`` when the vendor sent none.

    Every parser writes ``0.0`` for "no last price" (NaN where a replay has none), and a trade cannot
    print at zero or below, so a value that is not a finite number above zero is unknown, not a price
    (DATA-8). The smallest real print, $0.01, is kept. Pure; never raises."""
    if isinstance(last, bool) or not isinstance(last, (int, float)):
        return None
    return float(last) if math.isfinite(last) and last > 0 else None


def _in_band(q: OptionQuote, asof: dt.date, lo: float, hi: float,
             max_dte: int) -> bool:
    """Whether one contract belongs in the research band.

    Non-standard roots are excluded because a non-100 deliverable is never
    traded here (``OptionQuote.is_standard`` says so and the ATM-IV read
    already filters on it), and a record of instruments the bot cannot buy
    would answer no question it will ever be asked.

    Expired rows are excluded: the vendor file keeps them until the next-day
    roll, so ``dte`` can be negative, and a negative-DTE row is a ghost.
    """
    if not q.is_standard:
        return False
    days = q.dte(asof)
    if days < 0 or days > max_dte:
        return False
    d = abs(q.delta)
    return lo <= d <= hi


def _table(rows: list[dict[str, Any]]) -> pa.Table:
    """Column-major, typed by :data:`SCHEMA` rather than inferred.

    Inference is what turns an all-NULL ``bid_size`` on a Yahoo cycle into a
    null-typed column that cannot be concatenated with a Cboe cycle's float
    column, which would make the reader fail on exactly the mixed-source day it
    is most needed.
    """
    cols = {name: [r[name] for r in rows] for name in _FIELD_NAMES}
    return pa.table(cols, schema=SCHEMA)


def _write_atomic(table: pa.Table, path: Path) -> None:
    """Write, then move into place. A reader never sees a partial file.

    The temporary name carries the pid and a uuid so two processes -- which the
    instance lock is meant to prevent and which a stale lock has allowed before
    -- cannot write over each other's half-finished bytes.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        pq.write_table(table, tmp, compression=_COMPRESSION)
        os.replace(tmp, path)
    except BaseException:
        # Including KeyboardInterrupt and SystemExit: a shutdown must not leave
        # a dot-file behind that nothing will ever clean up.
        tmp.unlink(missing_ok=True)
        raise


@dataclass
class OptionBookRecorder:
    """Writes the banded per-contract book, once per snapshot, to Parquet.

    Constructed in ``tbot.app.build`` and called from
    ``Application._record_history``. Its output is read by
    :func:`load_option_book`, by :func:`inventory` -- which ``tbot --status``
    prints, so the record is visible without a Python session -- and by
    ``tests/test_option_book.py``.

    Across a restart: nothing is held that needs restoring. The record lives in
    files named from the snapshots themselves, so a new process writing the
    same cycle replaces that cycle's file and writes no duplicate; the counters
    below are per-process diagnostics and are documented as such rather than
    presented as a total.
    """

    root: Path
    enabled: bool = True
    min_abs_delta: float = DEFAULT_MIN_ABS_DELTA
    max_abs_delta: float = DEFAULT_MAX_ABS_DELTA
    max_dte: int = DEFAULT_MAX_DTE
    compact_every: int = DEFAULT_COMPACT_EVERY

    # ---- diagnostics, this process only ----
    snapshots_written: int = 0
    rows_written: int = 0
    failures: int = 0
    last_error: str | None = None
    last_write_ms: float | None = None
    last_compact_ms: float | None = None
    # Parts renamed ``.parquet.corrupt`` by this process. Separate from
    # ``last_error`` because the next good write clears that, and a part set
    # aside is data that has left the book for good.
    parts_set_aside: int = 0
    # The session whose older partitions this process has already swept for
    # leftover parts. Per process on purpose: a restart sweeps once more,
    # which is exactly when a killed process's leftovers appear.
    _swept_before: dt.date | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def from_config(cls, config: dict) -> OptionBookRecorder:
        """Build from the settings, with the built-in band when a key is absent.

        ``config.get`` rather than ``config[...]`` on purpose: ``build`` is not
        the only place an Application is assembled -- tests hand in partial
        dicts -- and a recorder that raises KeyError during construction would
        take the whole process down for a research feature.
        """
        root = config.get("parquet_dir") or ""
        return cls(
            root=Path(root),
            enabled=bool(config.get("option_book_enabled", True)),
            min_abs_delta=float(config.get("option_book_min_abs_delta",
                                           DEFAULT_MIN_ABS_DELTA)),
            max_abs_delta=float(config.get("option_book_max_abs_delta",
                                           DEFAULT_MAX_ABS_DELTA)),
            max_dte=int(config.get("option_book_max_dte", DEFAULT_MAX_DTE)),
            compact_every=int(config.get("option_book_compact_every",
                                         DEFAULT_COMPACT_EVERY)),
        )

    # ------------------------------------------------------------------ write
    def record(self, snap: ChainSnapshot, asof: dt.date, *,
               cycle_s: float | None = None) -> int:
        """Write one snapshot's band. Returns rows written; never raises.

        A parquet failure is a research failure. It is counted, logged once
        with its type, and left behind: "a cycle never raises", and this is the
        last stage of a cycle that has already decided and already traded.
        """
        if not self.enabled:
            return 0
        if str(self.root) in ("", "."):
            # An unconfigured destination is a misconfiguration, not an error to
            # raise in the loop. Said once per process rather than every cycle.
            if self.last_error != "no parquet_dir configured":
                log.warning("option book not recorded: no parquet_dir "
                            "configured; the per-contract record is off")
                self.last_error = "no parquet_dir configured"
            return 0
        started = time.perf_counter()
        try:
            rows = band_rows(
                snap, asof,
                min_abs_delta=self.min_abs_delta,
                max_abs_delta=self.max_abs_delta,
                max_dte=self.max_dte,
                cycle_s=cycle_s)
            if not rows:
                # Not a failure. Outside the session the book can legitimately
                # hold nothing inside the band, and a chain of 4,720 rows with
                # no delta at all is a source problem this module reports rather
                # than papers over.
                log.info("option book: no contract in the band "
                         "(|delta| %.2f-%.2f, dte<=%d) out of %d quotes",
                         self.min_abs_delta, self.max_abs_delta,
                         self.max_dte, len(snap.quotes))
                return 0
            path = _day_dir(self.root, asof) / _part_name(rows[0]["snapshot_key"])
            with self._lock:
                _write_atomic(_table(rows), path)
                self.snapshots_written += 1
                self.rows_written += len(rows)
                self.last_write_ms = (time.perf_counter() - started) * 1000.0
                self.last_error = None
                self._compact_if_due(_day_dir(self.root, asof))
                self._sweep_older_sessions(asof)
            return len(rows)
        except Exception as exc:
            self.failures += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("option book not recorded this cycle: %s", self.last_error)
            return 0

    def flush(self) -> int:
        """Merge whatever parts are left. Called on shutdown; never raises.

        Without this the last partial batch of a session stays as one file per
        cycle -- correct, readable, and three times the size it needs to be.
        """
        if not self.enabled or str(self.root) in ("", "."):
            return 0
        if self.compact_every <= 1:
            # The same switch the periodic path reads. An operator who asked
            # for a file per cycle must not get them merged behind their back
            # on the way out.
            return 0
        merged = 0
        try:
            base = Path(self.root) / DIR_NAME
            if not base.is_dir():
                return 0
            with self._lock:
                for day in sorted(base.iterdir()):
                    if day.is_dir():
                        merged += self._compact(day)
        except Exception as exc:
            self.failures += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("option book flush failed: %s", self.last_error)
        return merged

    def describe(self) -> str:
        """One line for a log or an operator. Never raises."""
        if not self.enabled:
            return "option book: off (option_book_enabled=false)"
        if str(self.root) in ("", "."):
            return "option book: no parquet_dir configured"
        latency = ("" if self.last_write_ms is None
                   else f", last write {self.last_write_ms:.1f}ms")
        err = f", last error {self.last_error}" if self.last_error else ""
        aside = ("" if not self.parts_set_aside else
                 f", {self.parts_set_aside} part(s) set aside as unreadable")
        return (f"option book: {self.rows_written:,} rows in "
                f"{self.snapshots_written} snapshot(s) this process "
                f"(|delta| {self.min_abs_delta:.2f}-{self.max_abs_delta:.2f}, "
                f"dte<={self.max_dte}){latency}{aside}{err}")

    # ------------------------------------------------------------- compaction
    def _compact_if_due(self, day: Path) -> None:
        """Merge only once the batch is full. Cheap to ask: one directory scan.

        The merge itself is the one visible cost in this module: measured at
        **69 ms** for thirty parts of the 602-row band, against a per-cycle
        median of 5 ms. It lands once every ``compact_every`` cycles, on a
        stage that runs after the cycle has decided and outside the ingest
        deadline, which is the whole reason it is allowed to be here at all.
        """
        if self.compact_every <= 1:
            return
        try:
            parts = _parts(day)
            if len(parts) >= self.compact_every:
                self._compact(day)
        except Exception as exc:                      # never reaches the cycle
            self.failures += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("option book compaction skipped: %s", self.last_error)

    def _sweep_older_sessions(self, asof: dt.date) -> None:
        """Merge the parts earlier sessions left, once per session per process.

        ``_compact_if_due`` only ever looks at today's directory, so a
        session's last partial batch stayed one file per cycle for ever unless
        ``flush`` ran at shutdown. On the live tree it had not: 18, 13, 24, 28,
        21 and 2 loose parts on the six sessions before 2026-09-22, counted
        read-only. Reads were correct throughout; files, bytes and read time
        were not.

        Runs on the first write of a new market date, which is also the first
        write after a restart -- the moment a killed process's leftovers
        appear. Each older date costs one directory scan, and a date with no
        loose part costs nothing more. Never raises: a date that cannot be
        merged is counted and the next one is tried.
        """
        if self.compact_every <= 1 or self._swept_before == asof:
            return
        self._swept_before = asof
        try:
            dates = _dates_on_disk(self.root)
        except Exception as exc:                      # never reaches the cycle
            self.failures += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("option book sweep skipped: %s", self.last_error)
            return
        for day in dates:
            if day >= asof:
                break
            directory = _day_dir(self.root, day)
            try:
                if _parts(directory):
                    self._compact(directory)
            except Exception as exc:                  # never reaches the cycle
                self.failures += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("option book sweep of %s skipped: %s",
                            day, self.last_error)

    def _compact(self, day: Path) -> int:
        """Merge this date's part files into one. Returns snapshots merged.

        Ordered so that every interruption is survivable:

        1. Read the parts. One that cannot be read is renamed ``.corrupt`` --
           not deleted, because a file that fails to parse is evidence -- so it
           stops being counted and cannot wedge compaction forever. It is
           counted in ``failures`` and ``parts_set_aside``, and
           :func:`inventory` shows it on ``tbot --status``.
        2. Any compacted file already holding one of these snapshot keys is
           read back and folded in, and the merge keeps, per ``(snapshot_key,
           occ_symbol)``, the copy :func:`load_option_book` would have kept:
           the newest ``recorded_at``, ties to the later file. So compaction
           never changes what the reader returns. It used to drop such part
           rows by key alone, and a snapshot recorded again after its first
           copy was merged read bid 9.99 before the next compaction and 8.20
           after it, with a contract only the rewrite carried gone.
        3. Write the merged file atomically under a name derived from the keys
           it holds.
        4. Only then unlink the parts and the folded files.

        A kill between 3 and 4 leaves both copies on disk;
        :func:`load_option_book` de-duplicates on ``(snapshot_key,
        occ_symbol)``, so the read is still one row per key, and the next
        compaction folds the re-read parts back into one file at step 2.
        """
        started = time.perf_counter()
        parts = _parts(day)
        if not parts:
            return 0
        tables: list[pa.Table] = []
        merged: list[Path] = []
        for path in parts:
            try:
                tables.append(pq.read_table(path, schema=SCHEMA))
                merged.append(path)
            except Exception as exc:
                self.failures += 1
                self.parts_set_aside += 1
                self.last_error = (f"part set aside as unreadable: {path.name} "
                                   f"({type(exc).__name__})")
                log.warning("option book part unreadable, set aside: %s (%s)",
                            path.name, type(exc).__name__)
                path.rename(path.with_suffix(".parquet.corrupt"))
        if not tables:
            return 0
        part_keys = set(pa.concat_tables(tables).column("snapshot_key").to_pylist())
        folded: list[Path] = []
        held: list[pa.Table] = []
        for path, keys in _keys_by_book(day):
            if not keys & part_keys:
                continue
            try:
                held.append(pq.read_table(path, schema=SCHEMA))
                folded.append(path)
            except Exception as exc:
                # Left where it is. The part rows are then kept rather than
                # dropped, which costs a second copy on disk and nothing on the
                # read: the reader de-duplicates across files.
                log.warning("option book file unreadable while compacting: "
                            "%s (%s)", path.name, type(exc).__name__)
        table = pa.concat_tables([*held, *tables])
        if held:
            # Parts alone cannot repeat a key: each is named from its own.
            table = _newest_per_key(table)
        keys = sorted(set(table.column("snapshot_key").to_pylist()))
        out = day / _book_name(keys)
        _write_atomic(table, out)
        for path in [*folded, *merged]:
            if path != out:
                path.unlink(missing_ok=True)
        self.last_compact_ms = (time.perf_counter() - started) * 1000.0
        log.info("option book: merged %d part(s) and %d file(s) into %d "
                 "snapshot(s) for %s in %.0fms", len(merged), len(folded),
                 len(keys), day.name, self.last_compact_ms)
        return len(part_keys)


def _parts(day: Path) -> list[Path]:
    return sorted(day.glob("part-*.parquet"))


def _books(day: Path) -> list[Path]:
    return sorted(day.glob("book-*.parquet"))


def _keys_by_book(day: Path) -> list[tuple[Path, set[str]]]:
    """Snapshot keys held in each of this date's compacted files.

    One column of each file, which is what parquet's column layout is for: on
    the 602-row band that is 84 bytes read out of 42,650. A file that cannot
    be read is left out, and compaction then leaves it alone.
    """
    out: list[tuple[Path, set[str]]] = []
    for path in _books(day):
        try:
            out.append((path, set(pq.read_table(path, columns=["snapshot_key"])
                                  .column("snapshot_key").to_pylist())))
        except Exception as exc:
            log.warning("option book file unreadable while compacting: %s (%s)",
                        path.name, type(exc).__name__)
    return out


_NO_STAMP = dt.datetime.min.replace(tzinfo=dt.UTC)


def _newest_per_key(table: pa.Table) -> pa.Table:
    """One row per ``(snapshot_key, occ_symbol)``, the one the reader keeps.

    :func:`load_option_book` sorts stably on ``recorded_at`` with NULL last
    and keeps the last row per key, over files in path order. This is that
    rule without pandas: the newest stamp wins, a NULL stamp outranks any
    stamp, and a tie goes to the row that came later -- the caller concatenates
    compacted files before parts, which is the reader's path order too.
    """
    keys = table.column("snapshot_key").to_pylist()
    occs = table.column("occ_symbol").to_pylist()
    stamps = table.column("recorded_at").to_pylist()
    best: dict[tuple[str, str], tuple[tuple[bool, dt.datetime, int], int]] = {}
    for i, (key, occ, stamp) in enumerate(zip(keys, occs, stamps, strict=True)):
        rank = (stamp is None, stamp if stamp is not None else _NO_STAMP, i)
        seen = best.get((key, occ))
        if seen is None or rank > seen[0]:
            best[(key, occ)] = (rank, i)
    if len(best) == len(keys):
        return table
    return table.take(pa.array(sorted(i for _, i in best.values()), pa.int64()))


# ------------------------------------------------------------------ read side
def _dates_on_disk(root: Path) -> list[dt.date]:
    base = Path(root) / DIR_NAME
    if not base.is_dir():
        return []
    out: list[dt.date] = []
    for child in base.iterdir():
        if not child.is_dir() or not child.name.startswith("date="):
            continue
        try:
            out.append(dt.date.fromisoformat(child.name[5:]))
        except ValueError:
            log.warning("option book: ignoring directory %s, not a date",
                        child.name)
    return sorted(out)


def load_option_book(root: str | Path,
                     start: dt.date | None = None,
                     end: dt.date | None = None,
                     *, columns: list[str] | None = None,
                     occ_symbols: Iterable[str] | None = None):
    """Load a date range of the recorded book into memory, as a DataFrame.

    ``start`` and ``end`` are **Eastern market dates** and both are inclusive,
    because that is how a session is named everywhere else here. ``None`` means
    unbounded on that side.

    Returns a pandas DataFrame, empty-but-typed when nothing matches, so a
    caller never has to branch on ``None``. Rows come back de-duplicated on
    ``(snapshot_key, occ_symbol)`` -- the natural key -- keeping the most
    recently recorded copy, and sorted by ``(snapshot_ts, occ_symbol)`` so a
    time series reads in order.

    The de-duplication is not decoration. Compaction writes the merged file
    before it deletes the parts it came from, deliberately, so that an
    interruption loses nothing; the cost of that ordering is a window in which
    both copies exist, and this is what closes it.

    ``occ_symbols`` keeps only the rows of those contracts, and the filter is
    pushed into the parquet read, so the other 2,000-odd contracts of each
    snapshot are never decoded: one whole Webull day read with 14 columns took
    292 MB at peak, a one-contract read 118 MB (the live bot is 286 MB). ``None``
    is no filter and an empty collection is a filter that keeps nothing: a
    caller that asked about no contract is not handed the whole chain.

    ``columns`` is passed through to parquet, which reads only those column
    chunks off disk. ``snapshot_key``, ``occ_symbol`` and ``recorded_at`` are
    added back when omitted, because the de-duplication needs them; asking for
    ``["delta"]`` and getting three extra columns is better than asking for
    ``["delta"]`` and getting duplicated rows.
    """
    import pandas as pd

    root = Path(root)
    wanted = None
    if columns is not None:
        # A caller's typo, named before any file is opened. Without this every
        # file's read failed on the unknown column, each was logged as
        # "skipping unreadable", and the empty-result branch then raised
        # KeyError anyway: a misspelling reported as a corrupt book. Both
        # production callers pass literal valid lists inside `except
        # Exception` (learning.shadow.resolve_due, trades.settle_fill_touch).
        unknown = sorted(set(columns) - set(_FIELD_NAMES))
        if unknown:
            raise ValueError(f"not option-book columns: {unknown}")
        wanted = list(dict.fromkeys(
            [*columns, "snapshot_key", "occ_symbol", "recorded_at", "snapshot_ts"]))
    # Typed, because an empty Python list reaches pyarrow as a NULL-typed array
    # and every file then fails "string vs null" and is reported as unreadable.
    row_filter = (None if occ_symbols is None
                  else [("occ_symbol", "in",
                         pa.array(sorted({str(o) for o in occ_symbols}), type=pa.string()))])
    frames = []
    # Every file skipped as unreadable, on ``frame.attrs["skipped_files"]``. A
    # skipped file is not an empty one: a caller that records a verdict from
    # this frame (``trades.settle_fill_touch``, which stamps a fill "asked"
    # for ever) has to be able to tell "the book says nothing" from "part of
    # the book could not be read", and the empty frame alone cannot say which.
    skipped: list[str] = []
    for day in _dates_on_disk(root):
        if start is not None and day < start:
            continue
        if end is not None and day > end:
            continue
        directory = _day_dir(root, day)
        for path in sorted([*_books(directory), *_parts(directory)]):
            try:
                # `schema=SCHEMA` is not decoration and it is not a type
                # assertion: it is what makes a column added later readable
                # from a file written before it existed. Without it, pyarrow
                # raises `ArrowInvalid: No match for FieldRef.Name(quoted_at)`
                # on every snapshot already on disk -- all 174 files are 39
                # columns and not one carries `quoted_at`, over 2,955 snapshots
                # and 1,695,664 rows as of 2026-09-19T19:35Z -- the
                # `except` below swallows it as "unreadable file", and a caller
                # that asked for the new column gets an empty history with a
                # warning rather than an error. Verified against the live store:
                # 18,690 rows of a 39-column file read back as 42 columns with
                # the three new ones null.
                frames.append(
                    pq.read_table(path, columns=wanted, schema=SCHEMA,
                                  filters=row_filter).to_pandas())
            except Exception as exc:
                # A file this reader cannot parse is reported and skipped. The
                # alternative -- raising -- turns one bad file into "there is no
                # research data", which is the worse of the two failures.
                log.warning("option book: skipping unreadable %s (%s: %s)",
                            path, type(exc).__name__, exc)
                skipped.append(str(path))
    if not frames:
        names = wanted or list(_FIELD_NAMES)
        empty = pa.table({n: [] for n in names},
                         schema=pa.schema([SCHEMA.field(n) for n in names])
                         ).to_pandas()
        empty.attrs["skipped_files"] = skipped
        return empty
    frame = pd.concat(frames, ignore_index=True)
    frame = (frame.sort_values("recorded_at", kind="stable")
                  .drop_duplicates(subset=["snapshot_key", "occ_symbol"],
                                   keep="last"))
    frame = (frame.sort_values(["snapshot_ts", "occ_symbol"], kind="stable")
                  .reset_index(drop=True))
    frame.attrs["skipped_files"] = skipped
    return frame


def book_files(root: str | Path) -> list[Path]:
    """Every parquet file of the recorded book, oldest partition first.

    The public way to walk the tree file by file, which is the only honest way
    to ask what it contains: ``pyarrow.dataset`` infers ONE schema for the
    whole tree from the FIRST fragment, so a column added after the oldest
    partition was written is silently absent from ``d.schema.names``.
    """
    root = Path(root)
    out: list[Path] = []
    for day in _dates_on_disk(root):
        directory = _day_dir(root, day)
        out.extend(sorted([*_books(directory), *_parts(directory)]))
    return out


@dataclass(frozen=True)
class ColumnCoverage:
    """How much of the recorded book actually carries one column.

    ``rows`` is every row on disk under the filter; ``carried`` is the rows in
    files whose own schema has the column; ``present`` is the rows where it is
    non-null. ``first_file`` is the earliest file carrying a non-null value,
    which is what dates the change that introduced it.
    """

    column: str
    rows: int
    carried: int
    present: int
    first_file: str | None

    @property
    def absent(self) -> int:
        return self.rows - self.present

    def describe(self) -> str:
        if not self.rows:
            return f"{self.column}: nothing recorded"
        pct = 100.0 * self.present / self.rows
        return (f"{self.column}: {self.present:,} of {self.rows:,} rows "
                f"({pct:.2f}%) carry a value; earliest file {self.first_file}")


def column_coverage(root: str | Path, column: str, *,
                    source: str | None = None) -> ColumnCoverage:
    """Count a column's coverage **per file**, never from a unified schema.

    THE MISTAKE THIS EXISTS FOR, which reached a shipped comment.
        ``pyarrow.dataset`` infers one schema for the whole tree from the
        FIRST fragment it opens. A column that only later files carry is
        therefore missing from ``ds.dataset(root).schema.names`` -- silently,
        with no warning and no error. A verification run that way concluded
        "the column is absent from all five date partitions", and
        ``src/tbot/data/nasdaq_chain.py`` carried that as "EVERY Nasdaq row
        already on disk ... reads back absent here. The share is 100%".

        Read file by file, 3,731 Nasdaq rows carried a non-null
        ``greeks_solved_at`` at the moment that sentence was written
        (2026-09-21T01:5xZ) and 4,264 at 2026-09-21T02:26Z, the
        earliest in a file written twelve hours BEFORE the stated verification
        instant. A schema-level absence is not a measurement; a row count is.

    Never raises: an unreadable file is skipped with a warning, the same way
    :func:`load_option_book` treats one, because a cycle never raises and a
    single bad file must not become "there is no record".
    """
    rows = carried = present = 0
    first_file: str | None = None
    for path in book_files(root):
        try:
            names = pq.read_schema(path).names
            wanted = [c for c in (column, "source") if c in names]
            if source is not None and "source" not in names:
                continue                  # cannot tell whose rows these are
            table = pq.read_table(path, columns=wanted) if wanted else None
            if source is not None:
                keep = [s == source for s in table.column("source").to_pylist()]
            else:
                keep = [True] * pq.read_metadata(path).num_rows
            rows += sum(keep)
            if column not in names:
                continue
            carried += sum(keep)
            hits = sum(1 for value, k in zip(table.column(column).to_pylist(),
                                             keep, strict=True)
                       if k and value is not None)
            present += hits
            if hits and first_file is None:
                first_file = path.name
        except Exception as exc:
            log.warning("option book: skipping unreadable %s (%s: %s)",
                        path, type(exc).__name__, exc)
    return ColumnCoverage(column=column, rows=rows, carried=carried,
                          present=present, first_file=first_file)


@dataclass(frozen=True)
class BookInventory:
    """What is on disk, for an operator who wants a number rather than a file tree."""

    dates: int
    files: int
    bytes: int
    first: dt.date | None
    last: dt.date | None
    # Parts compaction could not read and renamed ``.parquet.corrupt``. Kept
    # as evidence and out of every read, so they are data that has left the
    # book -- and must be visibly missing rather than silently absent.
    set_aside_files: int = 0
    set_aside_bytes: int = 0

    def describe(self) -> str:
        # Padded to the eighteen-character label column `_print_status` uses,
        # so the line sits under "storage" rather than beside it.
        if self.dates == 0:
            return "option book       nothing recorded yet"
        aside = ("" if not self.set_aside_files else
                 f"; {self.set_aside_files} file(s) set aside as unreadable "
                 f"({self.set_aside_bytes / 1e6:,.1f} MB, *.parquet.corrupt)")
        return (f"option book       {self.bytes / 1e6:,.1f} MB in "
                f"{self.files} file(s) across {self.dates} session(s), "
                f"{self.first} to {self.last}{aside}")


def inventory(root: str | Path) -> BookInventory:
    """Measure the recorded book on disk. Never raises.

    Printed by ``tbot --status``. A writer with no reader is not a feature, and
    a reader nobody can reach without opening a Python session is close enough
    to the same thing.
    """
    try:
        dates = _dates_on_disk(Path(root))
        files = 0
        size = 0
        aside = 0
        aside_size = 0
        for day in dates:
            for path in _day_dir(Path(root), day).glob("*.parquet"):
                files += 1
                size += path.stat().st_size
            for path in _day_dir(Path(root), day).glob("*.parquet.corrupt"):
                aside += 1
                aside_size += path.stat().st_size
        return BookInventory(dates=len(dates), files=files, bytes=size,
                             first=dates[0] if dates else None,
                             last=dates[-1] if dates else None,
                             set_aside_files=aside, set_aside_bytes=aside_size)
    except Exception as exc:
        log.warning("option book inventory unreadable: %s", type(exc).__name__)
        return BookInventory(dates=0, files=0, bytes=0, first=None, last=None)
