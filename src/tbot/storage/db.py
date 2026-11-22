"""Local SQLite store — the primary system of record.

Postgres is a mirror. If it is unreachable the bot keeps running on this
(PRD 4.3). Every write here is idempotent through a deterministic natural key,
so a restart or a retry cannot duplicate a fact.
"""

from __future__ import annotations

import builtins
import datetime as dt
import logging
import sqlite3
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tbot.config import DEFAULTS

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_CYCLE_S",
    "SCHEMA_VERSION",
    "chain_snapshot_key",
    "connect",
    "connect_configured",
    "cycle_bucket",
    "cycle_seconds",
    "declare_cycle_seconds",
    "has_column",
    "instant_sort_key",
    "journal_mode",
    "migrate",
    "note_unusable_stamp",
    "stamp_instant",
    "stamp_order_key",
    "utcnow_iso",
    "write_lock",
]

SCHEMA_VERSION = 24
_SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def utcnow_iso() -> str:
    """Ingest timestamps are always UTC and always explicit."""
    return dt.datetime.now(dt.UTC).isoformat(timespec="microseconds")


# ------------------------------------------------ ordering stored timestamps
_UNUSABLE_STAMPS_LOGGED: set[tuple[str, str]] = set()
"""``(reader, row)`` pairs already reported, so a ledger read on every dashboard
request names a bad stamp once per process and not once per request. Bounded by
:data:`_UNUSABLE_STAMPS_LOG_CAP`: a table of garbage must not grow it forever."""
_UNUSABLE_STAMPS_LOG_CAP = 256


def stamp_instant(value: object) -> dt.datetime | None:
    """A stored timestamp as an AWARE datetime, or ``None`` when it names no
    instant: not a string or datetime, not ISO 8601, or naive.

    Never raises and never guesses a zone. SQLite does not enforce a column's
    declared type, so a TEXT column can hold a NULL, a float or ``'not-a-time'``,
    and a naive stamp is an error under this repository's first rule -- it
    belongs to no instant, and ``astimezone`` on one assumes the HOST's zone.
    """
    if isinstance(value, dt.datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def instant_sort_key(value: object,
                     quantity: object = None) -> tuple[int, dt.datetime | int]:
    """A sort key that orders stored fill timestamps by the INSTANT they name.

    ``(1, instant)`` for a usable stamp. A stamp that names no instant (naive,
    NULL, ``''``, not a timestamp) is placed by **what the fill DID**, because
    an undated fill is not "now" and is not "then" -- it is somewhere, and the
    only thing known about where is that a position's buys precede its sells:

    * an undated BUY (``quantity > 0``) sorts BEFORE every dated row, ``(0, 0)``.
      It may be the buy that opened the position, so a later, readable buy must
      not claim the position's clock as its own
      (``test_the_lot_without_a_fill_time_was_given_its_positions_clock``), and
      a book that replays it first never refuses a sell for want of it;
    * an undated SELL (or a quantity that is not a buy) sorts AFTER every dated
      row, ``(2, 0)``, where it can close what the dated buys opened and cannot
      be refused for want of a position
      (``test_summing_a_decisions_lots_never_raises_out_of_the_join``).

    Ties fall to whatever order the caller already had (Python's sort is
    stable; readers pre-order by ``fill_id``). The second element is never
    compared across groups, so a datetime is never compared with an int. Never
    raises.

    **Why this exists.** ``ORDER BY filled_at`` in SQL is a TEXT sort, and ISO
    stamps in different offsets do not sort by instant: ``10:45:00-04:00`` (14:45
    UTC) sorts before ``14:30:00+00:00``. It is chronological only while every
    stamp is spelled in one offset, which is true of every row on record and was
    the reasoning that was wrong the previous three times this repository
    compared stamps as text (see ``trades.account_curve``).

    The stored spelling is NEVER rewritten to make this work:
    ``broker.base.protective_client_order_id`` hashes the spelling of a
    position's ``opened_at``, so a normalised copy would be a second identity
    and a second standing sell.
    """
    parsed = stamp_instant(value)
    if parsed is not None:
        return (1, parsed)
    try:
        is_buy = float(quantity) > 0
    except (TypeError, ValueError):
        is_buy = False
    return (0, 0) if is_buy else (2, 0)


def stamp_order_key(reader: str, row: object, value: object,
                    quantity: object = None) -> tuple[int, dt.datetime | int]:
    """:func:`instant_sort_key`, saying once per process (and per ``row``) when
    ``value`` names no instant. What a reader's ``sorted(key=...)`` calls."""
    key = instant_sort_key(value, quantity)
    if key[0] != 1:                      # not a dated row
        note_unusable_stamp(reader, row, value)
    return key


def note_unusable_stamp(reader: str, row: object, value: object, *,
                        left_out: bool = False) -> None:
    """Say once per process that a stored stamp names no instant.

    ``left_out`` is for a reader that could not keep the row at all (an
    unparseable stamp cannot become a ``Fill``): that is an ERROR, because the
    book is then missing a fill the ledger holds, and the only thing between
    that and silence is this line.
    """
    mark = (reader, str(row))
    if mark in _UNUSABLE_STAMPS_LOGGED:
        return
    if len(_UNUSABLE_STAMPS_LOGGED) < _UNUSABLE_STAMPS_LOG_CAP:
        _UNUSABLE_STAMPS_LOGGED.add(mark)
    if left_out:
        log.error(
            "%s: %s carries a filled_at that is not a timestamp (%r); the fill "
            "is LEFT OUT of what this reader returns, so the book built from it "
            "is missing a fill the ledger holds -- repair the row",
            reader, row, value)
        return
    log.warning(
        "%s: %s carries a filled_at that names no instant (%r: naive or not a "
        "timestamp); it is placed by what the fill did (a buy before the dated "
        "rows, a sell after them) and never dated by guesswork",
        reader, row, value)


# One lock for the shared connection. sqlite3 refuses cross-thread use by
# default, and turning that check off without serialising would trade a loud
# failure for a silent corruption.
_WRITE_LOCK = threading.RLock()
"""Reentrant on purpose, so a reader can protect itself without asking.

A plain ``Lock`` made the invariant non-local: `_meta_by_order` was safe only
because its one caller happened to hold the lock already, and taking it for
itself would have deadlocked. That is the shape that lets this class of bug
come back -- three readers of the shared connection were found unlocked on
2026-09-14 and each was fixed where it was found. Reentrant, every reader takes
the lock, nobody has to know what an ancestor did, and the structural guard in
the suite can check it lexically.
"""


def write_lock() -> threading.RLock:
    """The lock every writer **and every reader of the shared connection** holds.

    Exported so callers cannot invent one. Reentrant, so nesting is safe: see
    :data:`_WRITE_LOCK`.
    """
    return _WRITE_LOCK


def connect(path: str | Path) -> sqlite3.Connection:
    """Open (creating parent directories) with sane pragmas and row access.

    ``check_same_thread=False`` because the connection is opened during startup
    on the main thread and then used by the trading loop, which runs on a worker
    thread beside the web server. Without it every write from the loop raised
    "SQLite objects created in a thread can only be used in that same thread",
    and because a failing stage is recorded rather than raised, the whole
    market-structure history silently stopped being written — 44 dropped writes
    before the log was read.

    The relaxation is only safe with serialisation, so every writer AND every
    reader of this connection takes ``write_lock()``. WAL isolates separate
    connections; it does nothing for two threads on this one.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # SQLite answers this PRAGMA with the mode it actually *granted*, and it
    # falls back without raising when the filesystem cannot mmap the `-shm`
    # file — a network mount, some container layers, and any :memory: database.
    # Taking the request for the answer left the whole module claiming a
    # concurrency guarantee it did not have: in `delete` mode a reader blocks
    # the trading loop's writes, which is the failure this connection is
    # `check_same_thread=False` in order to survive.
    granted = str(conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]).lower()
    if granted != "wal":
        log.error("journal_mode is %r, not WAL: %s was opened without "
                  "concurrent-reader isolation, so a reader can block the "
                  "trading loop's writes", granted, p)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def connect_configured(config: Mapping[str, Any]) -> sqlite3.Connection:
    """``connect`` off a loaded config's own resolved local-database path.

    Exists so a caller that must not spell out which config key holds the sqlite path
    (``tbot.storage.config_sync`` -- its own test audits every string constant in that file
    against ``DEFAULTS`` and refuses anything but ``"data_dir"``, to keep that file from making
    an unread key look wired up) can still open the SAME database ``app.py`` does, without
    naming the key itself.
    """
    return connect(config["sqlite_path"])


def journal_mode(conn: sqlite3.Connection) -> str:
    """The journalling mode in force, lowercased. Asked, never assumed."""
    with write_lock():
        return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()


def has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """Whether a table really has a column, asked rather than assumed.

    Public because readers need it too, not only migrations. An archived ledger
    opened by a script that never migrated is a real case, and `load_fills`
    catches `sqlite3.Error` and returns `[]` -- so selecting a column that is
    not there would report thousands of recorded fills as a flat account, in
    silence, which is the failure mode this whole module is built against.
    """
    # Drained in one statement, never iterated lazily. `connect` opens with
    # `check_same_thread=False`, so the trading loop and a web request run on
    # this same connection object at the same time. A generator over
    # `conn.execute(...)` holds that cursor open across the reader's own work,
    # and a statement arriving from the other thread mid-iteration yields a
    # short row: `IndexError: tuple index out of range` on `r[1]`, raised from
    # inside `/api/trades` at 10:44 on 2026-09-14 and returning 500 for a panel
    # that had been fine a second earlier. `fetchall()` closes that window --
    # WAL lets the readers overlap, but one cursor may not straddle them.
    #
    # Indexed by position, not by name. `connect` sets `row_factory`, but this
    # is also called on connections it did not open -- a reader handed an
    # archived ledger, a test's bare `sqlite3.connect` -- and a plain tuple row
    # raises `TypeError: tuple indices must be integers` on `r["name"]`. That is
    # not a `sqlite3.Error`, so the callers' guards would not catch it and the
    # whole endpoint would 500. `PRAGMA table_info` has put the column name in
    # position 1 since it was introduced.
    #
    # And under the lock. `fetchall()` narrows the window but does not close
    # it: two threads running this same PRAGMA on one connection is exactly
    # the pairing that tears a row (`load_fills` on the loop, a roundtrips
    # reader in a request).
    try:
        with write_lock():
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    except sqlite3.Error:
        # An unreadable schema is not a claim that the column is absent, but a
        # caller asking "is it safe to select this" is answered honestly by no.
        return False
    return any(len(r) > 1 and r[1] == column for r in rows)


def _add_column(conn: sqlite3.Connection, table: str, column: str,
                decl: str) -> None:
    """Add a column if it is not there. Additive only, and never with a default.

    A default would answer for every historical row, which is exactly the
    invention this migration exists to stop: rows written before the column
    existed do not know their own provenance and must read NULL.
    """
    if not has_column(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


# ------------------------------------------- the natural key of a snapshot
DEFAULT_CYCLE_S = float(DEFAULTS["cycle_seconds"])
"""The loop's period as *declared by the configuration*, not as remembered.

This was a bare ``60`` literal, and that was the "recalled figures have been
wrong here twice" mistake in its purest form: `cycle_seconds` is an
operator-tunable row with a hard range of (5, 3_600) in
`tbot.storage.config_table.BOUNDS`, and nothing tied the two together. Measured
against the real writer on a migrated store, a bucket frozen at 60 while the
loop ran faster threw the extra cycles away in silence -- no exception, no log
line, `record_snapshot` returning True:

    cycle_seconds=30 :  4 genuine cycles ->  2 rows stored
    cycle_seconds=5  : 12 genuine cycles ->  1 row  stored
    cycle_seconds=300:  1 cycle retried 90s later -> 2 rows (the original bug)

Silently halving the resolution of the only evidence this bot has is not a
degraded mode. So the default is read from `DEFAULTS` rather than retyped, and
the effective value is *declared* by whoever computed it -- see
`declare_cycle_seconds`.
"""

_cycle_s = DEFAULT_CYCLE_S
_cycle_lock = threading.Lock()


def declare_cycle_seconds(seconds: float) -> float:
    """Tell the storage layer the cadence the loop is actually running at.

    The snapshot key of an unstamped source is the cycle it was fetched in, so
    the store cannot key correctly without knowing how long a cycle is. The
    effective cadence -- built-in default, environment override, then the
    settings table on top -- becomes known in exactly one place,
    `ConfigTable.load`, and that place now says so. `migrate()` runs before the
    overlay is read, which is why this is a declaration at run time rather than
    an argument to `connect`.

    Refused rather than clamped if it is not a positive number, on the same
    rule the config bounds already follow: a nonsense cadence must not quietly
    become a plausible one.
    """
    global _cycle_s
    value = float(seconds)
    if not value > 0:
        raise ValueError(f"cycle_seconds must be positive, got {seconds!r}")
    with _cycle_lock:
        previous, _cycle_s = _cycle_s, value
    if previous != value:
        log.info("chain snapshots will be keyed on a %.0fs cycle (was %.0fs)",
                 value, previous)
    return value


def cycle_seconds() -> float:
    """The cadence the snapshot key buckets on, as last declared."""
    with _cycle_lock:
        return _cycle_s


def chain_snapshot_key(source: str, snapshot_ts: dt.datetime, *,
                       source_stamped: bool, cycle_s: float | None = None) -> str:
    """The deterministic natural key of one chain snapshot.

    Two things must both hold, and they pull in opposite directions: a retry of
    one cycle must collapse to a single row, and two genuinely different
    snapshots must not. Which rule applies depends on whether the *publisher*
    gave the book a time.

    **A source that stamps its own file keeps that stamp.** It is already a
    deterministic key: fetch the same file twice and the stamp is the same, and
    when the file changes the stamp changes with it. Quantising it as well
    would be unsafe -- measured on the live ledger 2026-09-10, consecutive Cboe
    header stamps come as little as **44 seconds** apart (2026-09-04 21:30:52
    then 21:31:36), which is closer together than the bucket. None of the 280
    stored rows would in fact have collided, because Cboe's stamps sit at a
    stable offset near :3x so 94 of the 96 sub-60s gaps are 59s and straddle a
    minute boundary; but a 44-second gap has only to fall inside one minute to
    merge two genuinely different files, and nothing holds that offset still.
    Reported rather than rounded away, because a source that publishes a real
    key already answered the question.

    **A source that stamps nothing is keyed by the cycle it was fetched in.**
    There is no publisher clock to use, and our own is `now()` -- so the key is
    that clock quantised to the *configured* cadence, which is the coarsest
    thing a restart mid-cycle still reproduces and the finest thing that still
    tells two cycles apart. It is deliberately *not* the content: after hours
    the book is frozen (`put_call_oi_ratio` identical to fifteen digits across
    20 consecutive live rows) while the gamma reading keeps moving with time to
    expiry, so a content hash would have thrown away a real time series of
    gamma and kept one row a night.

    `cycle_s` defaults to the declared cadence rather than to a literal. A
    bucket wider than the cycle deletes cycles; see `DEFAULT_CYCLE_S`.

    The source is part of the key in both branches. Without it a Cboe snapshot
    and a Nasdaq snapshot bearing the same second were one row, and one of the
    two observations left no trace -- the failure `chain_summary` already
    carried a comment about.

    `snapshot_ts` itself is stored unrounded. The bucket is an identity, not a
    measurement, and quantising the column would have made `data_age_s` a
    number nobody observed.
    """
    if snapshot_ts.tzinfo is None:
        # A naive datetime is an error, not a default-to-UTC: bucketing one
        # would silently key the snapshot to whatever zone this host happens to
        # be in, and the same cycle would key differently on another machine.
        raise ValueError("snapshot_ts must be timezone-aware")
    ts = snapshot_ts.astimezone(dt.UTC)
    if source_stamped:
        return f"{source}@{ts.isoformat()}"
    return f"{source}~{cycle_bucket(ts, cycle_s).isoformat()}"


def cycle_bucket(ts: dt.datetime, cycle_s: float | None = None) -> dt.datetime:
    """The start of the cycle `ts` fell in, in UTC.

    Public because it is the natural key of anything written once a cycle off
    the wall clock, not only of a chain snapshot. `now()` is not a
    deterministic key: a retry, or a restart part way through a cycle, produces
    a new microsecond and therefore a second row for one observation. The
    bucket is the coarsest thing a restart still reproduces and the finest
    thing that still tells two cycles apart, which is the whole argument in
    `chain_snapshot_key` above.
    """
    width = int(cycle_seconds() if cycle_s is None else cycle_s)
    if width < 1:
        width = 1
    epoch = int(ts.astimezone(dt.UTC).timestamp())
    return dt.datetime.fromtimestamp(epoch - epoch % width, dt.UTC)


def _publisher_stamped_on_disk(raw_ts: str) -> bool:
    """Whether a row *already written* got its timestamp from the publisher.

    A row on disk carries no `ingest_ts`, so the discriminator the live writer
    uses is gone and something else has to stand in. The source name will not
    do, and assuming it would have been the "recalled figures have been wrong
    here" mistake again -- twice over:

    * Measured on the live ledger 2026-09-10, **3 of 280 `cboe_delayed` rows
      carry a sub-second timestamp** (08:41:15.733397, 08:41:39.617696 and
      08:42:55.235477 on 2026-09-08, `data_age_s` 40 rather than 900). Cboe's
      header stamp is whole seconds; a fractional one is this machine's clock,
      written by an older Cboe path, and the first two are the same cycle
      fetched 23.9 seconds apart with byte-identical content.
    * And in the other direction, **`nasdaq_chain` rows written before the
      parser was fixed carry whole-second stamps** -- 2026-09-08T14:45:20,
      19:47:00 -- because that stamp was the underlying's quote clock parsed
      out of the payload. Read as our own clock they get bucketed together with
      rows they have nothing to do with; read for what they are they are
      deterministic identifiers of distinct files.

    So the evidence is the precision of the stored value, and it is the only
    evidence a row still carries: this process stamps with
    `datetime.now(UTC)`, which lands on a whole second about once in a million
    rows. That residual case fails *safe* -- such a row gets a key of its own
    and is preserved, never merged into another.
    """
    try:
        return dt.datetime.fromisoformat(raw_ts).microsecond == 0
    except ValueError:
        return False


# The natural key of a refusal. `contract_id` and `detail` are coalesced
# because SQLite treats NULLs in a unique index as distinct, so a key with a
# bare `contract_id` would have deduplicated nothing: every rejection the
# engine writes carries a NULL contract.
REJECTION_KEY = "as_of, rule_code, COALESCE(detail,''), COALESCE(contract_id,-1)"

NO_CANDIDATE = "NO_CANDIDATE"
"""The rule code for a cycle that produced nothing to trade."""

STAGE_ERROR = "STAGE_ERROR"
"""The rule code for a cycle stage that raised, as against one that refused.

Separate codes because these are opposite facts. Both were landing as
``NO_CANDIDATE``: measured on the live ledger 2026-09-09, 128 of 308 rows were
``propose: AttributeError: 'DashboardState' object has no attribute 'intraday'``
— one bug, running for a whole session — beside 162 considered refusals, in the
only durable record of why the bot did not trade.
"""


def looks_like_a_raised_stage(detail: str) -> bool:
    """Whether a refusal detail is really a stage that raised.

    The engine writes every caught exception as ``"{stage}: {ExcType}: {msg}"``,
    so the exception *type* is the evidence — not the punctuation, which a
    considered refusal ("would deploy $2,288 today, over the $1,600 daily
    budget") carries too. A name that resolves to a builtin exception decides
    it; anything else must end in a conventional exception suffix.

    Lives here beside the natural key rather than with the writer because the
    migration relabels the rows already on disk with the same rule the writer
    applies to new ones, and one rule with two implementations would drift.
    """
    parts = detail.split(":", 2)
    if len(parts) < 3:
        return False
    name = parts[1].strip()
    if not name.isidentifier() or not name[:1].isupper():
        return False
    obj = getattr(builtins, name, None)
    if isinstance(obj, type) and issubclass(obj, BaseException):
        return True
    return name.endswith(("Error", "Exception", "Timeout", "Interrupt"))


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """Provenance columns, and the natural key `rejection` never had.

    Kept here rather than in `schema.sql` so an existing ledger is upgraded in
    place: the live store held 3,057 chain snapshots and 513 rejections when
    this was written, and a `CREATE TABLE IF NOT EXISTS` never revisits them.
    """
    # Provenance travels with every result (PRD rule 5). `data_age_s` alone
    # cannot say whether it was measured against a publisher's stamp or assumed
    # from a source's conventional delay, and every chain source here assumes
    # at least sometimes — so all 3,057 live rows read as measured freshness.
    _add_column(conn, "chain_summary", "age_is_measured", "INTEGER")
    _add_column(conn, "chain_summary", "assumed_delay_s", "REAL")
    # Nasdaq publishes no greeks and this repository solves them locally; Cboe
    # publishes the vendor's. Without the source on the gamma row, a modelled
    # number and a recorded one are the same number downstream.
    _add_column(conn, "gex_levels", "source", "TEXT")

    # Relabel the crashes already on disk, before deduplicating, so a row that
    # collides with an existing STAGE_ERROR is collapsed by the pass below
    # rather than raising against the new index. Left alone, 128 live rows
    # would go on being counted as decisions not to trade for the life of the
    # ledger, and the one question this table answers would keep the wrong
    # answer for that session.
    crashes = [r["rejection_id"]
               for r in conn.execute("SELECT rejection_id, detail FROM rejection "
                                     "WHERE rule_code = ?", (NO_CANDIDATE,))
               if looks_like_a_raised_stage(r["detail"] or "")]
    if crashes:
        conn.executemany("UPDATE rejection SET rule_code = ? WHERE rejection_id = ?",
                         [(STAGE_ERROR, i) for i in crashes])
        log.warning("relabelled %d recorded refusals that were really a stage "
                    "raising; they were indistinguishable from a decision not "
                    "to trade", len(crashes))

    # Exact duplicates carry nothing the survivor does not, and a unique index
    # cannot be built over them. Measured on the live ledger 2026-09-09: 102
    # R15 rows for 14 distinct refusals, one cycle holding the identical row 15
    # times. Nothing references `rejection_id`, so collapsing is safe.
    before = conn.execute("SELECT COUNT(*) AS c FROM rejection").fetchone()["c"]
    conn.execute(
        f"""DELETE FROM rejection WHERE rejection_id NOT IN (
              SELECT MIN(rejection_id) FROM rejection GROUP BY {REJECTION_KEY})"""
    )
    after = conn.execute("SELECT COUNT(*) AS c FROM rejection").fetchone()["c"]
    if before != after:
        log.warning("collapsed %d duplicate rejections into %d distinct "
                    "refusals; the table had no natural key until now",
                    before - after, after)
    conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_rejection_natural "
                 f"ON rejection({REJECTION_KEY})")


_CHAIN_SUMMARY_V3 = """CREATE TABLE chain_summary_v3 (
    snapshot_key      TEXT PRIMARY KEY NOT NULL,  -- SQLite lets a TEXT PK be NULL
    snapshot_ts       TEXT NOT NULL,
    source            TEXT NOT NULL,
    spot              REAL,
    contracts_seen    INTEGER NOT NULL,
    contracts_usable  INTEGER NOT NULL,
    atm_iv            REAL,
    put_call_oi_ratio REAL,
    data_age_s        INTEGER NOT NULL,
    age_is_measured   INTEGER,
    assumed_delay_s   REAL,
    recorded_at       TEXT NOT NULL
)"""

_GEX_LEVELS_V3 = """CREATE TABLE gex_levels_v3 (
    snapshot_key      TEXT PRIMARY KEY NOT NULL,  -- SQLite lets a TEXT PK be NULL
    snapshot_ts       TEXT NOT NULL,
    total_gex         REAL,
    call_gex          REAL,
    put_gex           REAL,
    zero_gamma_level  REAL,
    call_wall         REAL,
    put_wall          REAL,
    source            TEXT,
    recorded_at       TEXT NOT NULL,
    FOREIGN KEY (snapshot_key) REFERENCES chain_summary(snapshot_key)
)"""

_SUMMARY_COLS = ("snapshot_ts", "source", "spot", "contracts_seen",
                 "contracts_usable", "atm_iv", "put_call_oi_ratio",
                 "data_age_s", "age_is_measured", "assumed_delay_s",
                 "recorded_at")
_GEX_COLS = ("snapshot_ts", "total_gex", "call_gex", "put_gex",
             "zero_gamma_level", "call_wall", "put_wall", "source",
             "recorded_at")


def _legacy_chain_keys(conn: sqlite3.Connection
                       ) -> tuple[dict[str, tuple[int, str]], int]:
    """Assign a key to every row already on disk, deleting nothing that is real.

    Returns ``({snapshot_ts: (rowid, key)} for the rows that survive, folded)``.

    **This is the part the adversarial review stopped, and it was right.** The
    first version keyed a legacy row exactly as the live writer keys a new one
    -- source plus the cycle bucket of `snapshot_ts` -- and collapsed whatever
    collided. On the live ledger that folded 23 pairs into 23 rows, and only
    **2** of those pairs were a retry. The other **21** were genuinely distinct
    observations, because two stamping rules coexist in the store: for rows
    written before `parse_nasdaq` was fixed, `snapshot_ts` is a *delayed
    publisher clock*, so two rows can share a minute bucket and be hours apart
    in reality. Two of the 21, in full:

        ts 2026-09-08T19:47:00        rec 19:47:07.277  spot 368.13  cs 2222
        ts 2026-09-08T19:47:10.744374 rec 20:02:19.908  spot 367.73  cs 2218
        ts 2026-09-08T14:45:20        rec 08:50:34.220  spot 352.89  cs 2168
        ts 2026-09-08T14:45:00        rec 14:46:26.167  spot 364.94  cs 2264

    Fifteen minutes and 5.9 hours apart, disagreeing on spot by $0.40 and
    $12.05 and on contract count by 4 and 96. Deleting those is worse than the
    defect being fixed: the ledger is the product of a two-week run and is the
    only evidence this bot has. It is also the same mistake the whole re-key is
    named for -- trusting a delayed publisher clock as an identity -- committed
    inside the remedy.

    So two rows are folded together only when both tests agree they are one
    observation written twice:

    1. they take the same key under `_publisher_stamped_on_disk`, which reads
       the *precision* of the stored stamp rather than the source name; and
    2. they were ingested inside one cycle of each other by `recorded_at` --
       our own clock, present on every row, and the value the key would have
       used had the code been right at the time.

    Anything that fails either test keeps a key of its own, named for the cycle
    it was ingested in. Unknown is not zero, and a row that cannot be shown to
    be a duplicate is not a duplicate.

    Measured on a copy of the live ledger 2026-09-10: 4,310 rows in, 4,308 out
    -- exactly the 2 real retries folded, all 21 distinct observations kept.
    Measured separately, the precision test alone separates 17 of the 21 pairs
    and the `recorded_at` guard alone separates all 21; each folds exactly the
    same 2 retries. Both are kept, so the ledger's safety does not rest on
    either one being right.

    `migrate()` runs before the settings overlay is read, so the cadence here
    is the built-in default -- 60 seconds, which is what this ledger was in
    fact written at (1,165 of 1,500 consecutive gaps exactly 60s). If it were
    ever wrong the `recorded_at` guard is what keeps that from costing a row:
    too wide a bucket splits into clusters instead of folding.
    """
    width = cycle_seconds()
    # Only the four columns the key needs are read, so the ledger is not held
    # in memory twice: the rebuild below streams the rows themselves inside
    # SQLite by rowid. At a year of 60-second cycles this is ~525k short tuples
    # rather than ~525k full rows.
    rows = conn.execute(
        "SELECT rowid AS rid, source, snapshot_ts, recorded_at "
        "FROM chain_summary ORDER BY recorded_at, snapshot_ts").fetchall()

    groups: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        raw = r["snapshot_ts"]
        candidate = chain_snapshot_key(
            r["source"], dt.datetime.fromisoformat(raw),
            source_stamped=_publisher_stamped_on_disk(raw), cycle_s=width)
        groups.setdefault(candidate, []).append(r)

    survivor: dict[str, tuple[int, str]] = {}
    collapsed = 0
    for candidate, members in groups.items():
        # A cluster is a run of rows each ingested within one cycle of the one
        # before it: that, and only that, is a retry of the same fetch.
        clusters: list[list[sqlite3.Row]] = []
        for r in members:
            rec = dt.datetime.fromisoformat(r["recorded_at"])
            if clusters and (rec - dt.datetime.fromisoformat(
                    clusters[-1][-1]["recorded_at"])).total_seconds() <= width:
                clusters[-1].append(r)
            else:
                clusters.append([r])
        for i, cluster in enumerate(clusters):
            # The last cluster keeps the plain key -- it is the row the upsert
            # would have left, and it is the one a write landing in this bucket
            # after the migration should update rather than duplicate. Earlier
            # distinct observations are preserved under a key naming the cycle
            # they were ingested in; those buckets differ by construction,
            # because consecutive clusters are more than one cycle apart.
            key = candidate if i == len(clusters) - 1 else (
                f"{candidate}#{cycle_bucket(dt.datetime.fromisoformat(cluster[0]['recorded_at']), width).isoformat()}")
            last = cluster[-1]
            survivor[last["snapshot_ts"]] = (last["rid"], key)
            collapsed += len(cluster) - 1

    if len(survivor) != len({k for _, k in survivor.values()}):
        # Defensive: the construction above cannot produce a repeat, and if it
        # ever did the rebuild would silently drop a row on the PRIMARY KEY.
        raise RuntimeError("chain snapshot re-key produced a duplicate key")
    return survivor, collapsed


def _migrate_v3(conn: sqlite3.Connection) -> None:
    """Re-key the chain snapshot on something a retry can reproduce.

    `snapshot_ts` was the PRIMARY KEY of `chain_summary` and of `gex_levels`,
    and `nasdaq_chain` now sets it to `now()` at microsecond precision -- the
    correct fix for a worse bug, which took the idempotency guarantee with it.
    See `chain_snapshot_key` for what replaces it and `_legacy_chain_keys` for
    the rule that decides, row by row, what was already on disk.

    SQLite cannot change a primary key in place, so both tables are rebuilt.
    **Nothing is deleted except a row proved to be one fetch written twice**:
    same key *and* ingested inside one cycle of its twin by our own clock. On
    the live ledger that is 2 rows out of 4,310.

    Idempotent, like every other migration here: it is the presence of the
    column that decides, so a second start does nothing.
    """
    if has_column(conn, "chain_summary", "snapshot_key"):
        return

    survivor, collapsed = _legacy_chain_keys(conn)
    if collapsed:
        log.warning("folding %d chain snapshots that were one fetch written "
                    "twice into the %d distinct snapshots they always were; "
                    "the table had no deterministic key until now",
                    collapsed, len(survivor))

    # `gex_levels.snapshot_ts` was its PRIMARY KEY, so it is unique and joins
    # back to exactly one summary row. Asserted rather than assumed: joining a
    # gamma reading to the wrong summary would mix sources inside one snapshot,
    # and `gex_levels.source` is NULL on 3,138 of the live rows so it cannot be
    # used to disambiguate.
    gex = conn.execute("SELECT rowid AS rid, snapshot_ts FROM gex_levels").fetchall()
    if len({r["snapshot_ts"] for r in gex}) != len(gex):
        raise RuntimeError("gex_levels holds repeated snapshot_ts; the re-key "
                           "cannot tell which summary row each belongs to")
    gex_keep = [(survivor[r["snapshot_ts"]][1], r["rid"])
                for r in gex if r["snapshot_ts"] in survivor]
    orphaned = len(gex) - len(gex_keep) - collapsed
    if orphaned:
        # Counted separately rather than assumed equal to `collapsed`. A
        # difference means the ledger already held a gamma reading with no
        # summary to join back to, which is worth saying out loud.
        log.warning("%d gamma readings had no chain snapshot to belong to and "
                    "were already orphaned before this migration", orphaned)

    # `PRAGMA foreign_keys` is a no-op inside a transaction and the DROP below
    # would otherwise fail against `gex_levels`. Restored in `finally`, because
    # leaving it off would disable every other constraint for the process.
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(_CHAIN_SUMMARY_V3)
            # INSERT ... SELECT by rowid: the rows never leave SQLite.
            conn.executemany(
                "INSERT INTO chain_summary_v3 (snapshot_key, "
                + ", ".join(_SUMMARY_COLS) + ") SELECT ?, "
                + ", ".join(_SUMMARY_COLS) + " FROM chain_summary WHERE rowid = ?",
                [(key, rid) for rid, key in survivor.values()])
            conn.execute(_GEX_LEVELS_V3)
            conn.executemany(
                "INSERT INTO gex_levels_v3 (snapshot_key, "
                + ", ".join(_GEX_COLS) + ") SELECT ?, "
                + ", ".join(_GEX_COLS) + " FROM gex_levels WHERE rowid = ?",
                gex_keep)
            conn.execute("DROP TABLE gex_levels")
            conn.execute("DROP TABLE chain_summary")
            conn.execute("ALTER TABLE chain_summary_v3 RENAME TO chain_summary")
            conn.execute("ALTER TABLE gex_levels_v3 RENAME TO gex_levels")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_chain_summary_ts "
                         "ON chain_summary(source, snapshot_ts)")
            kept = conn.execute("SELECT COUNT(*) FROM chain_summary").fetchone()[0]
            if kept != len(survivor):
                raise RuntimeError(
                    f"chain snapshot re-key wrote {kept} rows, expected "
                    f"{len(survivor)}")
            # Checked before the commit, not after. A rebuild that orphaned a
            # gamma reading must roll back with the old tables intact rather
            # than leave the operator's ledger half-converted.
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(
                    f"chain snapshot re-key left {len(broken)} orphaned rows")
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    log.warning("re-keyed %d chain snapshots and %d gamma readings on a "
                "deterministic natural key", len(survivor), len(gex_keep))


def _migrate_v4(conn: sqlite3.Connection) -> None:
    """The venue on every execution row.

    There was no venue label anywhere in this system, because the simulator was
    the only `Broker` and so every trade was implicitly its. That implicitness
    is only harmless while there is one venue: the moment a second one exists, a
    row with no venue is indistinguishable from a row the simulator wrote, and
    the ledger answers "where did this happen?" with a guess that reads as a
    fact.

    Additive and **defaultless**, exactly like `gex_levels.source` before it.
    The operator's live ledger is fresh as of tonight's cutover so there is
    nothing here to backfill, but the archived ledgers beside it hold real
    fills, and a `DEFAULT 'simulator'` would answer for every one of them. Those
    rows do not know their own provenance; they read NULL, and
    `tbot.broker.base.VENUE_UNKNOWN` is what the reader turns that into.

    Idempotent, like every migration here: `_add_column` is a no-op once the
    column exists, so a second start does nothing.
    """
    _add_column(conn, "order_events", "venue", "TEXT")
    _add_column(conn, "fill", "venue", "TEXT")


def _migrate_v5(conn: sqlite3.Connection) -> None:
    """Whether a fill's spread was measured or estimated.

    Venue fill discovery books executions this process did not submit -- the
    restart window, and an order whose outcome `submit` never established. Such
    a fill has a real price and a real quantity and **no recoverable quote**:
    the book it crossed belonged to a process that is gone.

    `Portfolio.apply_fill` accumulates the day's friction only `if
    fill.spread_at_fill`, so `None` there silently zeroes R7's daily budget and
    the kill switch's friction term for that trade. The live chain's current
    quote for the same contract is used instead, which is defensible only while
    it is labelled: provenance travels with every result, and a modelled number
    may never be quoted as a recorded one.

    Additive and defaultless, like `_migrate_v4` before it -- but unlike the
    venue column, a NULL here is not unknown provenance. It is a **proof**: the
    only two producers of a `Fill` before this column existed, the simulator and
    `WebullBroker._fills_from_row`, both take the spread from the quote the
    decision was priced against. No estimated spread could have been written, so
    `load_fills` reads NULL as False and states no more than the code did.
    """
    _add_column(conn, "fill", "spread_estimated", "INTEGER")


def _migrate_v6(conn: sqlite3.Connection) -> None:
    """Which session's open interest a stored gamma reading was computed from.

    `gex_levels` held ten columns and none of them could answer it, so none of
    the 6,085 rows on the live ledger can say whose positions they describe --
    while `/api/gex` served `oi_asof` and the page rendered it. A provenance
    field that exists only in the process that computed it is a provenance
    field that does not survive a restart, which is the one thing a history
    table exists to do.

    Open interest genuinely IS T-1: OPRA publishes it once a day, ~06:30 ET,
    and no vendor and no amount of money changes that (PRD red #5, confirmed by
    a free price probe). What CAN be told truthfully is which session's close
    it describes, and that is what this column is for.

    Additive and **defaultless**, like `gex_levels.source` and `fill.venue`
    before it. Existing rows read NULL. A backfill would have to compute the
    date from the row's timestamp with today's arithmetic, which is precisely
    the invention -- and the arithmetic itself was wrong for every reading
    taken before 06:30 Eastern or on a non-trading day, so a backfill would
    write the defect into the record permanently.

    Runs after `_migrate_v3`, which recreates `gex_levels` from a frozen
    ten-column definition when an old store is re-keyed. That definition is
    left alone on purpose: it is what the table was, and this adds what the
    table now is.
    """
    _add_column(conn, "gex_levels", "oi_asof", "TEXT")


def _migrate_v7(conn: sqlite3.Connection) -> None:
    """Shadow predictions stamped in Eastern, and the verdicts that cost.

    No column change: this one is data. ``pending_predictions`` compared
    ``resolve_after`` as TEXT, and 9 of the live store's 115 rows were written
    with an Eastern offset before ``record_shadow_candidate`` began normalising
    to UTC. An ISO string does not sort by instant across offsets -- the hour
    field is reached long before the offset is -- so every one of those rows
    read as due four hours early, and **7 of the 9 were written down as
    UNKNOWN after being asked for an option-book snapshot that had not been
    taken yet**. That is every UNKNOWN in the table.

    The comparison itself is fixed in ``storage.shadow.pending_predictions``,
    which is what makes a wrong stamp harmless. This repairs the rows that
    were already written and withdraws the seven verdicts, because a period
    when the system was degraded is excluded rather than learned from.

    Idempotent like the six above it: it selects on "this stamp carries an
    offset that is not UTC" and the repair removes that condition.
    """
    from tbot.storage.shadow import normalise_prediction_timestamps

    # The return value is USED. A repair nobody reads is a repair nobody can
    # check ran, which is the defect `reconcile()`'s discarded result was.
    repair = normalise_prediction_timestamps(conn)
    if repair.normalised or repair.reopened:
        log.warning("schema v7: %s", repair.describe())


def _migrate_v8(conn: sqlite3.Connection, *,
                parquet_dir: str | Path | None = None) -> None:
    """What was offered, what executed, and the difference between them.

    Every order this desk sends carries a limit and comes back with a fill, and
    nothing anywhere subtracted one from the other. The two numbers were in the
    store the whole time -- the limit on ``order_events.payload_json``, the
    price on ``fill`` -- in two tables, never joined, so the question "how did
    our executions actually go" could not be asked without writing a script.
    Re-derived on the live ledger 2026-09-21: across its 32 recorded fills, 27
    filled better than the limit that was placed, **5 filled exactly at it**
    (fill_id 1, 2, 4, 25, 32) and none filled worse, for $784.00 in total.

    **Eight columns rather than one, because one number cannot answer it.**

    ``limit_price`` / ``limit_residual`` -- what this desk offered, and how much
    better than it the fill was. Favourable-positive on both sides, computed by
    ``trades.residual_of`` and by nothing else.

    ``touch_price`` / ``touch_residual`` -- the ask for a buy and the bid for a
    sell, from the recorded option book. This is the pair that stops the first
    one being read as slippage. ``risk.exits.exit_limit`` says it in its own
    docstring: *"A marketable sell fills at the best bid, not at the limit: on a
    venue the limit only decides whether the order executes ... this changes
    nothing about the money that comes back"* -- and ``entry.entry_limit`` takes
    the **worse**, the higher, of the recorded and the corrected ask. So the
    limit is placed away from the touch deliberately, and limit-minus-fill
    measures two things at once: where this code chose to put the limit, and
    what the venue gave us. Only the second is execution quality, and only the
    touch can separate them.

    ``touch_asof`` / ``touch_source`` / ``touch_gap_s`` -- which snapshot the
    touch came from, which feed wrote it, and how far from the fill instant it
    sits. Provenance travels with every result, tiers are never blended, and a
    touch 49 seconds from the fill is not a touch 1 second from it.

    ``touch_lookup_at`` -- *that the book was asked*, which is a different fact
    from what it said. Four of the live fills predate the option-book recorder
    entirely and can never be covered; without this column they would be
    rescanned at every start forever, and "asked, not covered" would be
    indistinguishable from "not yet asked".

    **Additive and defaultless**, like ``fill.venue`` (v4) and
    ``fill.spread_estimated`` (v5) before it -- and here the rule bites harder
    than usual. An auditor named the defect before a line of this existed: *"the
    residual column is added with a numeric default"*. A venue-discovered fill
    has no limit of ours at all -- ``WebullBroker._describe`` builds its intent
    with ``limit_price`` falling back to ``or 0.01`` purely so the dataclass can
    exist, and says *"nothing may price off the intent of a discovered order"* --
    so ``0.0`` in that column would be a measurement, indistinguishable from the
    five real fills that did land exactly on their limit, and it would drag
    every mean toward itself.

    **The backfill is idempotent on the ledger's own natural key.** The store is
    live and holds 32 real fills; ``trades.backfill_fill_limits`` recovers each
    one's limit from the ``order_events`` row it was submitted under, joined on
    ``fill.order_id`` -- the same string ``record_order`` wrote to both tables in
    one transaction. It is a pure function of ``order_events``, so a second run
    writes what the first did, and it only ever fills a NULL.
    """
    _add_column(conn, "fill", "limit_price", "REAL")
    _add_column(conn, "fill", "limit_residual", "REAL")
    _add_column(conn, "fill", "touch_price", "REAL")
    _add_column(conn, "fill", "touch_residual", "REAL")
    _add_column(conn, "fill", "touch_asof", "TEXT")
    _add_column(conn, "fill", "touch_source", "TEXT")
    _add_column(conn, "fill", "touch_gap_s", "REAL")
    _add_column(conn, "fill", "touch_lookup_at", "TEXT")
    # Which rule each touch was matched under (``trades.TOUCH_RULE``), added
    # after the rule changed from the ingest stamp to the instant the quotes
    # were true. Additive and defaultless: an existing row's NULL says, truly,
    # that it was settled before any rule was named, and `settle_fill_touch`
    # asks exactly those rows once more on this same start. No version bump:
    # it is part of what v8 is, and `_add_column` asks before adding.
    _add_column(conn, "fill", "touch_rule", "TEXT")

    # Imported here rather than at module scope: `storage.trades` imports this
    # module, and `_migrate_v7` already takes the same route into
    # `storage.shadow` for the same reason.
    from tbot.storage.trades import backfill_fill_limits, settle_fill_touch

    # Both return values are USED. A repair nobody reads is a repair nobody can
    # check ran -- the defect `reconcile()`'s discarded result was.
    filled = backfill_fill_limits(conn)
    if filled:
        log.warning("schema v8: recovered the placed limit for %d fills that "
                    "were recorded before the column existed", filled)
    settled = settle_fill_touch(conn, parquet_dir=parquet_dir)
    if settled.looked_up or settled.restated:
        log.warning("schema v8: %s", settled.describe())


def _migrate_v9(conn: sqlite3.Connection) -> None:
    """Four nullable columns that let the 5-minute grade state its own honesty.

    Design: ``docs/audit/DESIGN-learning-speedup-2026-09-27.md`` section 4.1.
    ``signal_reading`` (the 5-minute grade) could not previously say whether the
    spot it graded against was real-time, how old it was, what capability level
    the bot was running at, or when it was actually resolved -- so 341 of 363
    live rows were graded on a 900-second-delayed tape and counted exactly like
    a real-time one, and F10 in that design found no ``resolved_at`` at all: the
    controlled-replay harness reset resolutions by columns that do not exist,
    so a reading seeded before a replay's ``t0`` kept ``correct=1`` with its
    window ending after ``t0``.

    **Additive and defaultless**, like every migration in this file since v4.
    Existing rows read NULL on all four: they were recorded before any of this
    was tracked, and a default would assert a provenance nobody measured. The
    design's own display rule follows from that: a reader shows only rows with
    ``underlying_realtime = 1`` and states how many are held out, so the
    5-minute display restarts from zero rather than silently trusting NULL as
    real-time.

    This migration does not add a writer. Nothing in this version populates
    these columns -- that is build group L4 in the design's section 7 -- so
    behaviour is unchanged: every existing reader of ``signal_reading`` still
    sees exactly the columns and rows it always has, plus four columns of NULL.
    """
    _add_column(conn, "signal_reading", "underlying_realtime", "INTEGER")
    _add_column(conn, "signal_reading", "spot_age_s", "REAL")
    _add_column(conn, "signal_reading", "capability_level", "TEXT")
    _add_column(conn, "signal_reading", "resolved_at", "TEXT")


def _migrate_v10(conn: sqlite3.Connection) -> None:
    """One nullable column: ``exit_shadow.bid_at_signal`` (EA-2).

    Design: ``docs/audit/research/exits-replay.md`` sections 4.2 and 5. A shadow
    verdict is decided on one observation and priced on the next
    (``would_exit_price``); the firing observation's own bid is stored beside it
    so the report can state both pricing conventions (S0 and S1) and judge on
    the pessimistic one.

    **Additive and defaultless**, like every migration here since v4: the live
    table has no rows today, and any row that did exist was written before the
    column and must read NULL -- a default would assert a bid nobody observed.
    The mirror needs nothing: ``declared_columns(schema.sql)`` makes it ALTER the
    column onto Postgres the next time it connects.
    """
    _add_column(conn, "exit_shadow", "bid_at_signal", "REAL")


def _migrate_v11(conn: sqlite3.Connection) -> None:
    """One nullable column: ``fill.fee_basis`` (G-VENUE-2b).

    ``Fill.fee_basis`` -- ``"venue_recorded"`` (the venue's own itemised fee
    rows) or ``"modelled"`` (the fee schedule) -- has been stamped on every live
    fill by ``WebullBroker._fills_from_row`` since EXV-1.4 and stored nowhere:
    ``trades.record_order`` wrote ``fees`` alone, so the provenance of every fee
    in the ledger died with the cycle that read it. This is the column for it.

    **Additive and defaultless**, like every migration here since v4. Rows written
    before it read NULL and ``trades.load_fills`` hands that on as ``None``,
    never as ``"modelled"``: a fee whose source nobody recorded is not a
    modelled one (40 of the 88 live fills were in fact the venue's own figure),
    and a default would answer for every historical row. The label is
    record-only -- it moves no number -- and the historical $0.48 is not
    rewritten. The mirror needs nothing:
    ``declared_columns(schema.sql)`` makes it ALTER the column onto Postgres the
    next time it connects.
    """
    _add_column(conn, "fill", "fee_basis", "TEXT")


def _migrate_v12(conn: sqlite3.Connection) -> None:
    """Four nullable columns: ``trade_postmortem.delta_in``/``gamma_in``/``theta_in``/
    ``vega_in`` (RAW-GREEKS-DAILY-REVIEW, 9 Nov 2026).

    The daily LLM council review's open discussion (``tbot.llm.daily_review_discussion``)
    asks "what made this trade fire, and does that look right" per closed trade, but
    ``trade_postmortem`` carried only ``iv_in``/``iv_out`` of the five Greeks the recorded
    option book (``tbot.storage.option_book``) has always written per row -- delta, gamma,
    theta and vega at entry were computed in ``tbot.learning.postmortem.explain`` and
    immediately discarded. This adds the entry-time reading of each (never the exit-time
    one: nothing downstream asks for it).

    **Additive and defaultless**, like every migration here since v4: existing rows read
    NULL on all four -- they were post-mortemed before these columns existed, and a default
    would assert a Greek reading nobody actually recorded for them. This migration does not
    backfill. The mirror needs nothing: ``declared_columns(schema.sql)`` makes it ALTER the
    column onto Postgres the next time it connects.
    """
    _add_column(conn, "trade_postmortem", "delta_in", "REAL")
    _add_column(conn, "trade_postmortem", "gamma_in", "REAL")
    _add_column(conn, "trade_postmortem", "theta_in", "REAL")
    _add_column(conn, "trade_postmortem", "vega_in", "REAL")


def _migrate_v13(conn: sqlite3.Connection) -> None:
    """Six nullable columns: ``shadow_decision_features.ss_strength``/``ss_bound``/
    ``ss_mean``/``ss_sd``/``ss_n``/``ss_score`` (STRATEGY-SPACE-FEATURES-MIGRATION, 9 Nov 2026).

    ``schema.sql`` has declared these six columns since `strategy_space`'s own raw-feature
    capture shipped (8 Nov) -- but no migration was ever written to add them to an
    already-existing live database, confirmed directly against this host's own
    ``~/.trading-bot/tbot.sqlite3`` (``PRAGMA table_info`` shows them absent).

    The consequence was not "this table carries no strategy_space rows" -- it was that
    EVERY insert into this table, for EVERY strategy (opening_drive and macd_rsi included),
    has been failing since 8 Nov: the generic recorder builds one row per candidate with all
    three column groups' keys present (NULL for the two groups that don't apply that
    candidate), so a single INSERT names a column SQLite does not have, and the whole
    statement raises ``sqlite3.OperationalError: table shadow_decision_features has no
    column named ss_strength``. Caught by an existing broad ``except sqlite3.Error:
    log.warning(...)`` at the call site -- never surfaced as an error, which is exactly why
    this went unnoticed: 175 occurrences of this exact message in one day's log alone,
    confirmed by this session's own cross-cutting audit
    (``docs/audit/research/shadow-decision-features-empty-2026-11-09.md``).

    **Additive and defaultless**, like every migration here since v4 -- existing rows (there
    are none, since every insert has always failed) would read NULL on all six regardless.
    **Forward-only**: this does not and cannot recover the rows lost to this bug since 8 Nov
    -- they were never written, there is nothing to backfill.
    """
    for col in ("ss_strength", "ss_bound", "ss_mean", "ss_sd", "ss_score"):
        _add_column(conn, "shadow_decision_features", col, "REAL")
    _add_column(conn, "shadow_decision_features", "ss_n", "INTEGER")


def _migrate_v14(conn: sqlite3.Connection) -> None:
    """One nullable column: ``strategy_parameter_proposal.source`` (MODEL-SOURCED-NUDGE,
    9 Nov 2026).

    ``tbot.learning.model_proposed_nudges`` lets a model propose a bounded nudge for an
    already-whitelisted tunable key, through the exact same ``strategy_parameter_proposal``
    table ``tbot.learning.parameter_tuner``'s own statistical nudge already writes to -- the
    only way a reader (a human at ``GET /api/parameter_proposals``, or code) can tell a
    model-sourced row from a measured one is this column.

    **Additive and defaultless**, like every migration here since v4: a row written before
    this column existed reads NULL. Every reader treats NULL as ``'measured'`` -- the only
    writer of this table before this migration was ``parameter_tuner.propose_nudge``'s own
    statistical method, so that reading is not a guess, but the column itself still carries
    no SQL-level ``DEFAULT``: a default would assert a provenance value at the schema layer
    that only application code, not the schema, actually knows. The mirror needs nothing:
    ``declared_columns(schema.sql)`` makes it ALTER the column onto Postgres the next time it
    connects -- though this table is local-disk only and not on the Postgres mirror list, so
    in practice nothing mirrors it either way.
    """
    _add_column(conn, "strategy_parameter_proposal", "source", "TEXT")


def _migrate_v15(conn: sqlite3.Connection) -> None:
    """``long_term``'s rows leave the shared shadow tables (SEGREGATION Group E, 11 Nov 2026,
    ``docs/SEGREGATION-PLAN-2026-11-11.md``).

    No column change: ``schema.sql`` creates ``long_term_prediction``,
    ``long_term_decision_features`` and ``long_term_sizing_overlay``, and this moves every
    ``long_term`` row already in the three shared shadow tables they mirror into them
    (``tbot.storage.shadow.move_long_term_rows``, which names each pair).

    Idempotent like the fourteen above it: it selects on "a ``long_term`` row is in a shared
    table" and the move removes that condition. Runs after ``_migrate_v13`` (which adds the
    ``ss_*`` feature columns the move inspects) and after ``_migrate_v7`` (which restamps every
    prediction in UTC, in both tables).
    """
    from tbot.storage.shadow import move_long_term_rows

    # The return value is USED, for the reason _migrate_v7 gives.
    split = move_long_term_rows(conn)
    if split.moved or split.left_behind:
        log.warning("schema v15: %s", split.describe())


def _migrate_v16(conn: sqlite3.Connection) -> None:
    """Five nullable columns: ``shadow_decision_features.od_why``/``od_bar_age_s``/
    ``od_in_window``/``od_quote_age_s``/``od_underlying_age_s`` (OD-MAXIMAL-CAPTURE, 13 Nov 2026,
    ``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`` Tier 1 item 4).

    ``opening_drive``'s own ``DriveReading`` already computes ``why`` (its human-readable
    reasoning sentence), ``bar_age_s`` and ``in_window`` every cycle; the real ``OrderIntent``
    this strategy builds already carries ``quote_age_s``/``underlying_age_s`` (computed for
    every strategy's order already). None of the five reached this table before tonight --
    confirmed by reading ``_drive_meta``/``decision_features`` directly, not assumed from the
    schema's existing ``od_session_open``/``od_last`` (which, unlike the plan doc's inventory,
    were already captured).

    **Additive and defaultless**, like every migration here since v4: a row written before
    this column existed reads NULL on all five. ``od_in_window`` is stored as ``INTEGER``
    (0/1) rather than a SQLite-native boolean, matching this file's own convention (no BOOLEAN
    type exists in SQLite; every other flag-like column in this schema is INTEGER).
    """
    for col in ("od_bar_age_s", "od_quote_age_s", "od_underlying_age_s"):
        _add_column(conn, "shadow_decision_features", col, "REAL")
    _add_column(conn, "shadow_decision_features", "od_in_window", "INTEGER")
    _add_column(conn, "shadow_decision_features", "od_why", "TEXT")


def _migrate_v17(conn: sqlite3.Connection) -> None:
    """Three nullable columns: ``long_term_decision_features.why``/``quote_age_s``/
    ``underlying_age_s`` (STRATEGY-DATA-MAXIMAL-CAPTURE, 13 Nov 2026,
    ``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`` Tier 1 item 7).

    ``long_term``'s own ``LongTermDirection`` already computes ``why`` (its human-readable
    reasoning sentence) every cycle a direction is read; the real ``OrderIntent`` this strategy
    builds already carries ``quote_age_s``/``underlying_age_s`` (computed for every strategy's
    order already, per the opening drive's own v16 twin above). None of the three reached this
    table before tonight -- confirmed by reading ``_long_term_intents``/``decision_features``
    directly.

    **Additive and defaultless**, like every migration here since v4: a row written before
    these columns existed reads NULL on all three. ``why`` is ``TEXT``; the two ages are
    ``REAL``, matching ``shadow_decision_features.od_why``/``od_quote_age_s``/
    ``od_underlying_age_s``'s own types from v16.

    This strategy places REAL paper orders (the one live strategy that does): this migration
    is purely additive to the RECORD of a decision already made, adds no column anything reads
    back into the direction, contract-selection or sizing logic, and ``SCHEMA_VERSION`` was 16
    (not 15, as last read before this file's own OD-MAXIMAL-CAPTURE migration landed moments
    earlier tonight) when this was written, so this is v17, not a second v16.
    """
    for col in ("quote_age_s", "underlying_age_s"):
        _add_column(conn, "long_term_decision_features", col, "REAL")
    _add_column(conn, "long_term_decision_features", "why", "TEXT")


def _migrate_v18(conn: sqlite3.Connection) -> None:
    """Seven nullable columns: ``shadow_decision_features.mr_reason``/``mr_bar_ts``/
    ``mr_closes_at``/``mr_age_s``/``mr_holes``/``mr_in_window``/``mr_slot_ts``
    (MR-MAXIMAL-CAPTURE, 13 Nov 2026, ``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md``
    Tier 1 item 5).

    ``macd_rsi``'s own ``BarReading``/``Decision`` already compute ``bar_ts``/``closes_at``/
    ``age_s``/``holes`` and ``in_window``/``slot_ts`` every cycle a signal fires; the real
    ``OrderIntent`` this strategy builds already carries ``reason`` (``Decision.reason``) inside
    its own ``meta["macd_rsi"]`` dict. None of the seven reached this table before tonight --
    confirmed by reading ``_macd_rsi_intents``/``decision_features`` directly, the same way
    ``_migrate_v16`` confirmed its five opening-drive columns. ``mr_rsi_prev``/``mr_hist_prev``
    are NOT part of this migration: both already existed in ``schema.sql`` and in
    ``decision_features`` since RAW-FEATURE-CAPTURE (7 Nov 2026) -- the plan doc's own inventory
    was wrong to list them as missing, confirmed by reading the real columns and the real
    mapping rather than trusting that doc's claim. No ``mr_quote_age_s``/``mr_underlying_age_s``
    column exists either: ``od_quote_age_s``/``od_underlying_age_s`` (v16) already hold the
    real ``OrderIntent``'s own age fields for every signal's row in this table, macd_rsi
    included, so a second copy of the identical two numbers under an `mr_` prefix would be
    pure duplication.

    **Additive and defaultless**, like every migration here since v4: a row written before
    these columns existed reads NULL on all seven. ``mr_in_window`` is ``INTEGER`` (0/1),
    matching ``od_in_window``'s own convention from v16. ``SCHEMA_VERSION`` was 17 (not 15, as
    read before this night's concurrent opening_drive/long_term work landed v16 and v17 moments
    earlier) when this was written, so this is v18, not a second v16 or v17.
    """
    _add_column(conn, "shadow_decision_features", "mr_age_s", "REAL")
    _add_column(conn, "shadow_decision_features", "mr_holes", "INTEGER")
    _add_column(conn, "shadow_decision_features", "mr_in_window", "INTEGER")
    for col in ("mr_reason", "mr_bar_ts", "mr_closes_at", "mr_slot_ts"):
        _add_column(conn, "shadow_decision_features", col, "TEXT")


def _migrate_v19(conn: sqlite3.Connection) -> None:
    """New table: ``signal_desk_decision_features`` (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026,
    ``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`` Tier 1 item 6).

    Follows ``long_term_decision_features``'s own shape (the storage-architecture decision in
    ``docs/LAYER-CLEANUP-PLAN-2026-11-12.md``'s "Agent 3" section): a narrow table of
    ``signal_desk``'s own, never a fourth prefix group bolted onto the shared
    ``shadow_decision_features`` table that ``_migrate_v16``/``_migrate_v18`` extend above --
    confirmed, before this was written, that ``shadow_decision_features`` carries no
    ``signal_desk`` (``sd_*`` or similar) columns at all.

    ``schema.sql``'s own ``CREATE TABLE IF NOT EXISTS signal_desk_decision_features`` is what
    actually creates the table, and ``migrate``'s ``executescript`` call applies it to an
    existing database on every start regardless of this function -- there is no column to
    ``ALTER`` and no data to move, unlike every migration above it. This function exists so the
    applied-version record (``schema_version``) advances with the real change and a reader
    checking it does not have to infer the table's presence from a lucky ``SELECT``; the check
    below also catches the one way that inference could be wrong -- ``schema.sql`` edited
    without the table landing.

    ``SCHEMA_VERSION`` was 18 (not 16 or 17, as read before tonight's concurrent
    opening_drive/long_term/macd_rsi work landed v16-v18 earlier) when this was written, so
    this is v19.
    """
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'signal_desk_decision_features'").fetchone()
    if row is None:
        log.error("schema v19: signal_desk_decision_features was not created by schema.sql; "
                  "signal_desk's decision-feature capture has nowhere to write")


def _migrate_v20(conn: sqlite3.Connection) -> None:
    """New table: ``strategy_parameter_proposal_history`` (RUN-NOW-TRIGGER, 15 Nov 2026,
    ``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part A).

    ``schema.sql``'s own ``CREATE TABLE IF NOT EXISTS`` is what actually creates the table on
    every boot; this function exists so the recorded ``schema_version`` advances with the real
    change, mirroring ``_migrate_v19``'s own pattern for a brand-new table exactly.
    """
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'strategy_parameter_proposal_history'").fetchone()
    if row is None:
        log.error("schema v20: strategy_parameter_proposal_history was not created by "
                  "schema.sql; superseded proposals have nowhere to be kept")


def _migrate_v21(conn: sqlite3.Connection) -> None:
    """New table: ``run_now_request`` (RUN-NOW-TRIGGER, 15 Nov 2026,
    ``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part B). Mirrors ``_migrate_v19``/
    ``_migrate_v20``'s own pattern for a brand-new table exactly."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'run_now_request'").fetchone()
    if row is None:
        log.error("schema v21: run_now_request was not created by schema.sql; "
                  "the on-demand council/tuner trigger has nowhere to write")


def _migrate_v22(conn: sqlite3.Connection) -> None:
    """New column: ``run_now_request.strategy``, nullable (RUN-NOW-TRIGGER-PER-STRATEGY,
    16 Nov 2026). ``NULL`` keeps today's unscoped meaning ("all strategies"); a named one
    scopes a click to just that strategy's own proposal. An existing table needs
    ``ALTER TABLE ... ADD COLUMN`` -- ``schema.sql``'s ``CREATE TABLE IF NOT EXISTS`` is a
    no-op once the table already exists, so adding the column only there would never reach
    a store that already has ``run_now_request`` (the RAW-FEATURE-CAPTURE failure mode)."""
    _add_column(conn, "run_now_request", "strategy", "TEXT")


V23_NEW_COLUMNS: tuple[tuple[str, str, str], ...] = (
    # DATA-2 (S-1): what part of the day a stored book describes, and how much of the chain it
    # holds. NULL = unknown, never 'full'.
    ("chain_summary", "session_phase", "TEXT"),
    ("chain_summary", "book_scope", "TEXT"),
    ("gex_levels", "session_phase", "TEXT"),
    ("gex_levels", "book_scope", "TEXT"),
    # DATA-3 (R-4): what a news item first said, beside the latest.
    ("news_item", "first_title", "TEXT"),
    ("news_item", "first_published_ts", "TEXT"),
    ("news_item", "title_changed_at", "TEXT"),
    # S-C8 (R-1): the furthest outcome a MACD/RSI bar ever reached, beside the latest.
    ("macd_rsi_bar", "best_outcome", "TEXT"),
    ("macd_rsi_bar", "best_outcome_at", "TEXT"),
)
"""Every column the wave-2 migration adds to a table that already exists: (table, column,
declared type). None has a default (``_add_column`` refuses one by design): a row written before
v23 does not know its session phase, its book scope, its first headline or its furthest outcome,
and reads NULL for each."""

V23_NEW_TABLES: tuple[str, ...] = ("shadow_prediction_also", "signal_desk_silence",
                                   "big_move_record", "big_move_coverage")
"""The four tables the wave adds (F-19a, S-C7, PD-2 and its per-day coverage). ``schema.sql`` creates them."""


def _migrate_v23(conn: sqlite3.Connection) -> None:
    """The one migration of the 20-21 Nov 2026 wave 2 (``~/tbot-wt/p21-w2-map.md`` section (e)).

    Nine nullable columns on four tables that already exist (:data:`V23_NEW_COLUMNS`) and four
    new tables (:data:`V23_NEW_TABLES`, created by ``schema.sql``). One version for the whole
    wave, so the groups that write the columns (the option-book and chain writer; the shadow
    records and the news store) never bump the version separately and collide at the join.

    ``schema.sql``'s ``CREATE TABLE IF NOT EXISTS`` is a no-op on a table that already exists,
    so the columns are added here by ``ALTER TABLE`` (the RAW-FEATURE-CAPTURE failure mode, see
    ``_migrate_v22``); a ledger built from nothing gets them from ``schema.sql`` and this adds
    nothing. **Additive and defaultless**, like every migration here since v4: nothing is
    backfilled and no old row is rewritten.

    **The shared Postgres gets v23: the operator said yes on 21 Nov 2026 at 19:00:26 ET** (RULES-10: the shared
    database is his decision; his line 1). The mirror copies the ROWS of 14 tables but applies the DDL of EVERY
    table in ``schema.sql`` on every boot, so the first boot after the wave-2 restart creates the four new tables
    and the one index there (``apply_schema``) and sends nine ``ALTER TABLE ... ADD COLUMN IF NOT EXISTS``
    (``postgres._add_missing_columns``; ``chain_summary`` 2, ``gex_levels`` 2, ``news_item`` 3, ``macd_rsi_bar``
    2; log line "mirror schema caught up: 9 column(s) added"), the way every earlier schema change (v20 to v22)
    reached it. ``postgres.HELD_BACK_FROM_SHARED_DATABASE`` held none of v23 after that yes (it was empty then;
    since wave 3 it holds schema v24 only: see :func:`_migrate_v24`); the mechanism that held
    :data:`V23_NEW_COLUMNS` and :data:`V23_NEW_TABLES` (defined once, here) stays and is tested with a hold built
    inside the tests. The four new tables' ROWS are not copied (they are off the mirror list), and ``gex_levels``
    rows are not copied at all where Postgres has no unique index on it (RULES-10). A refused ALTER does not
    stall the mirror either (the row lands without the column and is re-sent once it exists).
    ``tests/test_p21w2_mirror_v23_first_boot.py`` pins the release and the mechanism.

    The recorded option book (parquet) carries its own columns and is not part of this
    migration: it is appended at the end, and an older file reads back with them empty.
    """
    for table, column, decl in V23_NEW_COLUMNS:
        _add_column(conn, table, column, decl)
    for table in V23_NEW_TABLES:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,)).fetchone()
        if row is None:
            log.error("schema v23: %s was not created by schema.sql; the record that "
                      "writes it has nowhere to write", table)


V24_NEW_COLUMNS: tuple[tuple[str, str, str], ...] = (
    # S3-1: the contract of a candidate fire, in the unique key. It arrives by the REBUILD in
    # `_migrate_v24` (SQLite cannot change a table-level UNIQUE), not by `_add_column`, but it is a new column
    # on a table that already exists in the shared Postgres, so the mirror's hold names it.
    ("strategy_parameter_candidate", "contract", "TEXT"),
)
"""Every column v24 adds to a table that already exists: (table, column, declared type). The shared-Postgres hold
(``postgres.HELD_BACK_FROM_SHARED_DATABASE``) is built from this and :data:`V24_NEW_TABLES`, never typed twice.
Unlike v23's columns this one has a default (``''``, NOT NULL): see :func:`_migrate_v24`."""

V24_NEW_TABLES: tuple[str, ...] = ("long_term_gate_first",)
"""The one table v24 adds (row 17, the gate-first picker's record). ``schema.sql`` creates it."""

_CANDIDATE = "strategy_parameter_candidate"
_CANDIDATE_V24 = """CREATE TABLE {table} (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy        TEXT NOT NULL,
    key             TEXT NOT NULL,
    proposed_value  REAL NOT NULL,
    cycle_at        TEXT NOT NULL,
    market_date     TEXT NOT NULL,
    occ_symbol      TEXT,
    direction       TEXT,
    entry_price     REAL,
    quantity        INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL,
    resolution      TEXT,
    pnl_dollars     REAL,
    resolved_at     TEXT,
    recorded_at     TEXT NOT NULL,
    contract        TEXT NOT NULL DEFAULT '',
    UNIQUE (strategy, key, proposed_value, cycle_at, contract)
)"""
"""The v24 candidate table, built under a temporary name (``{table}``) and renamed. The same columns in the same order
as the table in ``schema.sql`` (``contract`` last), so a migrated ledger and a fresh one have the same table; a test
compares them. The name is a placeholder so that no ``CREATE TABLE <temporary name>`` is written in this file: the
dead-table guard reads every ``CREATE TABLE`` in ``src`` as a table the schema creates."""
_CANDIDATE_V24_COPY_COLUMNS: tuple[str, ...] = (
    "id", "strategy", "key", "proposed_value", "cycle_at", "market_date", "occ_symbol", "direction",
    "entry_price", "quantity", "status", "resolution", "pnl_dollars", "resolved_at", "recorded_at")
_CANDIDATE_V24_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS ix_strategy_parameter_candidate_open "
    "ON strategy_parameter_candidate(strategy, status)",
    "CREATE INDEX IF NOT EXISTS ix_strategy_parameter_candidate_grading "
    "ON strategy_parameter_candidate(strategy, key, proposed_value, status)",
)


def _migrate_v24(conn: sqlite3.Connection) -> None:
    """The one migration of the 21 Nov 2026 wave 3 (S3-0, S3-1): the contract goes into the candidate table's key.

    ``strategy_parameter_candidate`` was unique on ``(strategy, key, proposed_value, cycle_at)``: two ``long_term``
    lots that fired on one cycle shared a key and the second replaced the first (wave 2 worked round it with a
    one-microsecond offset per lot). The key is now ``(strategy, key, proposed_value, cycle_at, contract)``, where
    ``contract`` is the row's ``occ_symbol``, or ``''`` for a row with none (macd_rsi tests a signal and never selects
    a contract; SQLite treats NULLs as distinct in a UNIQUE key, so a NULL would let a retry duplicate the row).
    SQLite cannot change a table-level UNIQUE, so the table is REBUILT in one transaction (the first rebuild since
    :func:`_migrate_v3`; "additive only since v4" does not hold for v24, and ``schema.sql`` no longer builds the old
    table): create it under a new name, copy every row with its id, drop the old one, rename, restore the
    ``AUTOINCREMENT`` counter, re-create the two indexes. No row is changed, dropped or renumbered: the new key is
    strictly wider than the old, so no two copied rows can collide. The microsecond-offset rows wave 2 wrote are
    KEPT as written (their ``cycle_at`` may sit up to 63 microseconds after the engine's clock; no reader groups by
    it).

    The marker is the column: ``has_column(contract)``. A ledger built from ``schema.sql`` has it and skips the
    rebuild. It is checked AGAIN inside the transaction, because a second process (a ``--status`` run from the new
    checkout, the blue-green copy) may have rebuilt the table between the first look and the lock.

    **Best effort, and it never raises.** The table is evidence only (no decision reads it; it had 0 rows on the
    21 Nov 2026 ledger backup). A failed rebuild rolls back, logs ERROR and lets the boot go on; the writers then fail
    per handler (``run_tuner_candidates`` catches and logs) until the next boot retries. v3 raises and stops the boot;
    a boot that cannot start because an evidence table would not rebuild is worse than the evidence.
    ``migrate`` records version 24 either way: the column, not the version row, decides the retry.

    After the rename SQLite stores the rebuilt table's own text quoted (``CREATE TABLE "strategy_parameter_candidate"``)
    and without the comments ``schema.sql`` carries; a ledger built from ``schema.sql`` keeps them. Nothing in ``src``
    parses that text, and a test compares the two shapes (columns, unique key, indexes) instead.

    **No index in ``schema.sql`` may name ``contract``**: ``migrate`` runs that file FIRST on the old ledger, where
    the column does not exist, and the boot would fail before this function runs.

    **The shared Postgres gets nothing of v24 until the operator says yes** (RULES-10): the new column and
    :data:`V24_NEW_TABLES` are HELD in ``postgres.HELD_BACK_FROM_SHARED_DATABASE`` (built from
    :data:`V24_NEW_COLUMNS` and :data:`V24_NEW_TABLES`). His yes of 21 Nov 2026, 19:00:26 ET, named wave 2's list.
    Rollback: revert the code; the version cannot go back. Old code boots over a v24 ledger and its three candidate
    writers then fail on every write (``ON CONFLICT clause does not match any PRIMARY KEY or UNIQUE constraint``),
    caught and logged by ``run_tuner_candidates``.
    """
    if has_column(conn, _CANDIDATE, "contract"):
        return
    copy = ", ".join(_CANDIDATE_V24_COPY_COLUMNS)
    try:
        with write_lock():
            conn.execute("BEGIN IMMEDIATE")
            try:
                if has_column(conn, _CANDIDATE, "contract"):          # another process rebuilt it meanwhile
                    conn.execute("COMMIT")
                    return
                conn.execute(f"DROP TABLE IF EXISTS {_CANDIDATE}_v24")
                conn.execute(_CANDIDATE_V24.format(table=f"{_CANDIDATE}_v24"))
                conn.execute(f"INSERT INTO {_CANDIDATE}_v24 ({copy}, contract) "
                             f"SELECT {copy}, COALESCE(occ_symbol, '') FROM {_CANDIDATE} ORDER BY id")
                before = conn.execute(f"SELECT COUNT(*) FROM {_CANDIDATE}").fetchone()[0]
                seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (_CANDIDATE,)).fetchone()
                conn.execute(f"DROP TABLE {_CANDIDATE}")
                conn.execute(f"ALTER TABLE {_CANDIDATE}_v24 RENAME TO {_CANDIDATE}")
                if seq is not None:
                    # The rename leaves the counter at MAX(id): without this a deleted row's id is reused.
                    conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?",
                                 (seq[0], _CANDIDATE))
                for statement in _CANDIDATE_V24_INDEXES:
                    conn.execute(statement)
                kept = conn.execute(f"SELECT COUNT(*) FROM {_CANDIDATE}").fetchone()[0]
                if kept != before:
                    raise RuntimeError(f"the rebuild wrote {kept} rows, expected {before}")
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
    except Exception as exc:
        log.error("schema v24: %s was NOT rebuilt with the contract in its key (%s: %s); it keeps the old key, the "
                  "candidate test cannot write until a restart retries the rebuild, and nothing else is affected",
                  _CANDIDATE, type(exc).__name__, exc)
        return
    log.warning("schema v24: %s rebuilt with the contract in its unique key; %d row(s) kept", _CANDIDATE, kept)


_LONG_TERM_LEDGER_VIEWS: tuple[tuple[str, str], ...] = (
    ("long_term_fills",
     "CREATE VIEW long_term_fills AS\n"
     "SELECT f.*,\n"
     "       CASE WHEN f.qty > 0 THEN 'entry' WHEN f.qty < 0 THEN 'exit' END AS leg\n"
     "  FROM fill AS f\n"
     " WHERE EXISTS (\n"
     "        SELECT 1 FROM order_events AS oe\n"
     "         WHERE oe.order_id = f.order_id\n"
     "           AND CASE WHEN json_valid(oe.payload_json) THEN\n"
     "                    json_extract(oe.payload_json, '$.meta.strategy') = 'long_term'\n"
     "                    OR substr(json_extract(oe.payload_json, '$.meta.reason'), 1, 10)\n"
     "                       = 'long_term_'\n"
     "               END)\n"
     "    OR EXISTS (\n"
     "        SELECT 1 FROM trade_postmortem AS pm\n"
     "         WHERE pm.strategy = 'long_term'\n"
     "           AND (pm.entry_order_id = f.order_id OR pm.exit_order_id = f.order_id))"),
    ("long_term_trades",
     "CREATE VIEW long_term_trades AS\n"
     "SELECT * FROM trade_postmortem WHERE strategy = 'long_term'"),
)
"""``long_term``'s read-only window onto the real-order ledger (SEGREGATION Group E step 7).

``fill``/``order_events``/``trade_postmortem``/``position``/``account_snapshot`` stay ONE table
each -- the shared risk engine must see every real fill of every strategy -- and these views
filter them, copying nothing.

How a fill is attributed, read off the live ledger 11 Nov 2026: an ENTRY order's
``payload_json`` carries ``meta.strategy = 'long_term'``; an EXIT order's carries no strategy,
only ``meta.exit``/``meta.reason``, and every reason ``tbot.paper_trading.risk.long_term_exits`` sells for is
named ``long_term_*`` (held there by ``tests/test_long_term_ledger_views.py``). An exit sold
for any other reason (a manual close) is found through ``trade_postmortem.exit_order_id`` once
the post-mortem has paired it with a ``long_term`` entry. ``json_valid`` guards the read so one
malformed payload cannot fail the whole view. ``leg`` is ``entry`` for a buy, ``exit`` for a
sale (``long_term`` only ever buys to open).

``long_term_trades`` returns every ``method_version`` a post-mortem was computed under; rows of
two versions are never pooled, so a reader filters on it, exactly as it would on the table."""


def _long_term_ledger_views(conn: sqlite3.Connection) -> None:
    """Create, or bring up to date, the read-only views in :data:`_LONG_TERM_LEDGER_VIEWS`.

    Here rather than in ``schema.sql`` for the reason the capital ledger's triggers are: that
    file is also sent, statement by statement, to the Postgres mirror, and Postgres takes no
    ``CREATE VIEW IF NOT EXISTS`` -- one refused statement there marks the mirror's schema as
    failed on every reconnect. Idempotent: a view whose stored definition is already exactly
    this one is left alone; any other definition is replaced (a view holds no data, so
    replacing one loses nothing). A TABLE of the same name is never dropped.
    """
    for name, sql in _LONG_TERM_LEDGER_VIEWS:
        row = conn.execute("SELECT type, sql FROM sqlite_master WHERE name = ?",
                           (name,)).fetchone()
        if row is not None and row[0] != "view":
            log.error("%s is a %s, not a view; left alone", name, row[0])
            continue
        if row is not None and row[1] == sql:
            continue
        with write_lock():
            conn.execute(f"DROP VIEW IF EXISTS {name}")
            conn.execute(sql)


def _capital_event_is_append_only(conn: sqlite3.Connection) -> None:
    """Two triggers that make the capital ledger append-only (CAPITAL-CORE, red team).

    The table itself is created by ``schema.sql`` -- ``CREATE TABLE IF NOT EXISTS``
    is the whole of its migration, so ``SCHEMA_VERSION`` is deliberately NOT bumped
    (a test elsewhere pins it, and a fresh and an old ledger converge on the same
    table either way). The triggers live here rather than in ``schema.sql`` because
    that file is translated to Postgres DDL for the mirror, and a trigger body
    carries a semicolon that file's statement splitter must never be asked to read.

    **Why.** The live bot applies a row once, in memory, at pickup; a restart
    replays the table. A hand edit of a row the bot has already applied would make
    the running book (the old amount) and the next replay (the new amount)
    disagree. A mistake is corrected with a compensating row, never an edit, so
    ``UPDATE`` and ``DELETE`` abort. ``INSERT ... ON CONFLICT DO NOTHING`` is not an
    update and is unaffected. Idempotent, like everything else ``migrate`` does;
    an operator who really must edit the table drops the trigger by name.
    """
    for verb in ("UPDATE", "DELETE"):
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS capital_event_no_{verb.lower()} "
            f"BEFORE {verb} ON capital_event "
            "BEGIN SELECT RAISE(ABORT, 'capital_event is append-only: correct a "
            "mistake with a compensating row (python -m tbot.capital), not an edit'); END")


def migrate(conn: sqlite3.Connection, *,
            parquet_dir: str | Path | None = None) -> int:
    """Apply the schema. Idempotent: safe to call on every start.

    ``parquet_dir`` overrides where the recorded option book is read from when
    v8 settles each fill's touch. ``None``, the default, makes
    ``trades.settle_fill_touch`` resolve it from configuration *and* check that
    it belongs to this very ledger, so a test database or an archived copy
    settles nothing rather than borrowing another store's book.

    Returns the schema version now in force.
    """
    conn.executescript(_SCHEMA_PATH.read_text())
    _migrate_v2(conn)
    _migrate_v3(conn)
    _migrate_v4(conn)
    _migrate_v5(conn)
    _migrate_v6(conn)
    _migrate_v7(conn)
    _migrate_v8(conn, parquet_dir=parquet_dir)
    _migrate_v9(conn)
    _migrate_v10(conn)
    _migrate_v11(conn)
    _migrate_v12(conn)
    _migrate_v13(conn)
    _migrate_v14(conn)
    _migrate_v15(conn)
    _migrate_v16(conn)
    _migrate_v17(conn)
    _migrate_v18(conn)
    _migrate_v19(conn)
    _migrate_v20(conn)
    _migrate_v21(conn)
    _migrate_v22(conn)
    _migrate_v23(conn)
    _migrate_v24(conn)
    _long_term_ledger_views(conn)
    _capital_event_is_append_only(conn)
    # Every version that has been applied is recorded, not just the first. The
    # previous form only ever inserted into an empty table, so a store carrying
    # version 1 would have gone on reporting 1 after this migration ran.
    conn.execute(
        "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
        (SCHEMA_VERSION, utcnow_iso()),
    )
    return SCHEMA_VERSION
