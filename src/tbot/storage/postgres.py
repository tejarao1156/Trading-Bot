"""Postgres mirror, with a local queue so it can never stop the bot trading.

The operator asked for the data to live in Postgres tables rather than in Python
code. It does, and the important word in this module is *mirror*.

**Local disk stays the system of record.** SQLite is written first and
synchronously; Postgres receives a copy afterwards, from a queue. That ordering
is the standing rule -- "local disk is the primary store, Postgres is a mirror,
the bot runs indefinitely without it" -- and it is not a preference. Supabase is
a network hop across the public internet to us-west-2; a trading loop with a
60-second budget cannot have a remote database on its critical path. Measured
from this machine, the connection is quick (0.59s to a live session) and that is
exactly the number that makes the mistake tempting.

So a write that cannot reach Postgres is queued on disk and replayed later, and
the loop never learns it failed. The queue is bounded: past the cap the oldest
rows are dropped and the drop is counted and logged, because an unbounded queue
during a long outage becomes a disk-space failure -- a second outage caused by
the handling of the first.

**Three properties of the endpoint, each of which fails at runtime if missed.**
Port 6543 is PgBouncer in *transaction* mode, so server-side prepared statements
do not survive between statements and ``prepare_threshold=None`` is mandatory;
LISTEN/NOTIFY, advisory locks and session-scoped temp tables are unavailable, and
nothing here uses them. The TLS certificate does not verify against public roots
because Supabase uses its own CA, so the DSN carries ``sslmode=require`` --
encrypted, unverified, and stated rather than silently defaulted. And the
password contains ``@``, which must be percent-encoded as ``%40`` in a URI or
authentication fails in a way that looks like a wrong password.

**Every write is idempotent** on the same natural keys SQLite uses, so a replay
after a restart cannot duplicate a row. That is what makes the queue safe to
drain more than once, which it will be.

**A dead endpoint is dialled on a breaker, not on every call.** ``connect``
returned False without remembering, so one cycle that wrote a row and then
drained the queue dialled twice, each attempt bounded only by
``connect_timeout``. Measured with the driver stubbed: 20 dials across 10
cycles, at 10 seconds apiece, which is 10-20 seconds of a 60-second budget spent
on the one store this module's first paragraph says the bot runs indefinitely
without. The standing rule asks for a timeout *and* a breaker; there was only a
timeout.

**What the mirror copies, and why it is read out of SQLite rather than pushed
in by each writer.** For months there were exactly two ``write`` call sites in
the repository -- ``app._mirror_snapshot`` for ``chain_summary`` and
``config_table`` for ``bot_config``. Measured on the operator's live ledger
2026-09-15: ``fill`` 3, ``order_events`` 10, ``decision`` 9, ``rejection`` 711,
``option_contract`` 4, ``account_snapshot`` 0, against ``chain_summary`` 1,548
and ``gex_levels`` 1,548. Postgres held the chain summaries and the settings and
**none of the trade record**, while the tables existed there empty -- which
reads to a human as "nothing has happened" rather than "nothing is being
written". Lose ``~/.trading-bot`` and every fill, order, decision and refusal
goes with it, under a stated recovery position that says otherwise.

``mirror_local`` fixes that by *tailing the local store* rather than by adding a
push beside each writer. Three reasons, in order of how much they matter:

* It cannot go out of date. A new durable writer is mirrored by existing in
  ``schema.sql``; a push beside each writer is the shape that let twenty-three
  tables go unmirrored without anything failing.
* It copies what SQLite committed, byte for byte, so the two stores cannot
  disagree. The old push recomputed ``contracts_seen`` from the snapshot and
  stamped its own ``recorded_at``, and sent ``atm_iv`` and
  ``put_call_oi_ratio`` as ``None`` against measured values -- a measurement
  reported as unknown, which is the "unknown is not zero" rule inverted and is
  unrecoverable after a restore.
* **The local store is the buffer, so an outage cannot lose the trade record.**
  Queued rows are capped at ``MAX_QUEUE_ROWS`` and the oldest are dropped past
  it; the ledger is not capped and is already durable. So the tail never
  enqueues: during an outage the cursor simply stops, and it catches up from
  disk when Supabase comes back.

**The mirror asks Postgres what it has before writing to it.** ``apply_schema``
has only ever issued ``CREATE TABLE IF NOT EXISTS``, so every column added by a
SQLite migration -- ``chain_summary.snapshot_key`` (v3), ``order_events.venue``
and ``fill.venue`` (v4), ``fill.spread_estimated`` (v5) -- is absent from a
Supabase created before it, and naming one in an INSERT fails that statement for
ever. So the live column list and the live single-column unique indexes are
read once per connection, missing columns are dropped from the copy and *said*
to be dropped, and a table whose natural key has no unique index in Postgres is
refused outright rather than copied without idempotency: ``ON CONFLICT`` needs a
unique constraint (42P10), and a mirror that duplicates the trade record on
every replay is worse than one that says it cannot copy the table.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import functools
import hashlib
import inspect
import json
import logging
import os
import re
import socket
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.storage.db import V24_NEW_COLUMNS, V24_NEW_TABLES, write_lock

log = logging.getLogger(__name__)

__all__ = ["LEDGER_TABLES", "PostgresMirror", "load_dotenv", "to_postgres_schema"]

MAX_QUEUE_ROWS = 50_000
"""Bounded on purpose.

At roughly one chain summary a minute plus decisions and rejections, this is
several weeks of outage. Past it the oldest rows go and the loss is counted:
an unbounded queue turns a Supabase outage into a disk-space failure on this
machine, which is a second outage caused by handling the first.
"""


KEEPALIVE_IDLE_S = 20
KEEPALIVE_INTERVAL_S = 5
KEEPALIVE_COUNT = 3
"""TCP keepalive on the mirror's socket: a dead idle peer is found in 35 s.

Measured on the live pooler socket 2026-09-23 without these: idle 7,200 s,
then 8 probes 75 s apart -- 7,800 s before a vanished Supabase is noticed."""


STATEMENT_BACKSTOP_FACTOR = 1.5
"""The ``Connection.wait`` backstop, as a multiple of ``statement_timeout_s``.

Above one so that on the mirror's own statements ``_execute``'s timer fires
first and its error ("statement exceeded ...") is the one the panel shows; the
backstop exists for statements on ``_conn`` that bypass ``_execute``. At the
10 s default it is 15 s, and a cut socket reaches the wait in milliseconds."""


def _no_answer(deadline: float) -> Exception:
    """The error a statement that missed its deadline is reported as."""
    import psycopg

    return psycopg.OperationalError(
        f"no answer within {deadline:g}s; connection dropped")


MAX_STATEMENT_BYTES = 512 * 1024
"""The most one mirror statement may carry, on the wire.

Every statement now has a deadline (``statement_timeout_s``), and the deadline
counts the send as well as the wait: ``_execute``'s timer is armed before
``cur.execute`` starts sending, and psycopg's ``wait`` bounds the whole
generator. A batch too large to cross the uplink inside it would be cut off,
the cursor would not move, and the next cycle would build the same batch and be
cut off again -- a table stalled for ever by a guard meant to protect the loop.
Row widths are data, not code, so the batch is bounded by bytes here rather
than trusted to stay small.

512 KiB crosses a 1 Mbit/s uplink in 4.2 s, a quarter of the deadline. Measured
on the live ledger 2026-09-23: the widest 500 consecutive rows the tail can
send are 145.6 KiB of values (``rejection``); the widest 500 rows of any table,
consecutive or not, 193.8 KiB. So today's batches go as one statement, as
before. A single row wider than this is still sent, alone.
"""

_STATEMENT_HEADER_RESERVE = 8 * 1024
"""Kept back from ``MAX_STATEMENT_BYTES`` for the SQL around the values: the
column list and the ``ON CONFLICT ... DO UPDATE SET`` clause, 1,108 bytes for
the widest mirrored table (``fill``, 20 columns), measured 2026-09-23."""


def _wire_bytes(row: dict) -> int:
    """An upper estimate of what one row adds to a multi-row INSERT.

    Each value costs its text, a 4-byte length in the Bind message and a
    ``$nnnnn, `` placeholder; each row adds ``(``, ``)`` and ``, ``.

    Never raises: it runs outside ``_send``'s error handling, on the loop
    thread, so a value it cannot size is sized by its ``str``.
    """
    total = 4
    for v in row.values():
        if v is None:
            size = 0
        elif isinstance(v, (bytes, bytearray, memoryview)):
            size = len(v)
        else:
            try:
                text = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
            except (TypeError, ValueError):
                text = str(v)
            size = len(text.encode("utf-8", "replace"))
        total += size + 12
    return total


def _batches(payload: list[dict], max_rows: int,
             max_bytes: int) -> list[list[dict]]:
    """Split ``payload`` into statements of at most ``max_rows`` rows and
    ``max_bytes`` estimated bytes, in order. Never an empty batch."""
    out: list[list[dict]] = []
    batch: list[dict] = []
    size = 0
    for row in payload:
        n = _wire_bytes(row)
        if batch and (len(batch) >= max_rows or size + n > max_bytes):
            out.append(batch)
            batch, size = [], 0
        batch.append(row)
        size += n
    if batch:
        out.append(batch)
    return out


LEDGER_BUDGET_ROWS = 500
"""Rows copied per cycle, at most.

The catch-up has to be bounded or a backlog becomes a late cycle, and the cycle
budget is 60 seconds. Rows go up in one multi-row INSERT per table, so 500 rows
is a handful of round trips rather than 500.

Measured against the operator's real ledger on 2026-09-15, with the far side
stubbed so only the local work is timed: the whole 3,933-row backlog cleared in
**8 cycles**, 3 to 6 statements and 3.8-6.6 ms of local work apiece. Caught up,
a cycle copies 5 rows in 3 statements and 0.3 ms.
"""

REFRESH_OVERLAP = 2
"""How far back a refreshable table is re-read, in rows.

``chain_summary`` and ``gex_levels`` are upserted on ``snapshot_key``, so a row
can *change* after its rowid was copied and a strict ``rowid >`` tail would miss
the change. Measured by ``storage/history.py`` on the live ledger 2026-09-10:
22 of 3,979 rows were rewritten, all inside one cycle of their twin. Two rows of
overlap covers the cycle that wrote them and the one before it, and they ride in
the same statement, so it costs nothing.

It covers the chain tables and nothing else. ``option_contract.last_seen`` is
upserted on every re-trade and ``fill``'s limit and touch columns are written
minutes after the fill, both far more than two rows behind the cursor --
measured live 2026-09-22, fills 45-49 took their touch five minutes after the
tail had sent them, and contracts 59/61/70 moved ``last_seen`` below a cursor of
99. Those are ``_Mirrored.rewritten`` and re-read by ``_sweep``.
"""

SWEEP_ROWS = 500
"""Rows of one rewritten table re-read per cycle, looking for a local rewrite.

Local reads and a hash, no round trip unless something changed: a row goes up
again only when its content differs from what was last sent. On the live ledger
2026-09-23 that is 19 contracts, 49 fills and 10,096 refusals, so the refusals
are re-read in full every 21 cycles and the rest every cycle."""

STAGE_BUDGET_S = 21.0
"""The most one mirror stage (``mirror_local``, then ``drain``) may spend.

``statement_timeout_s`` bounds one statement, and the stage is many: after a
reconnect the whole ledger schema is applied again, one statement at a time.
Live 2026-09-23 08:12-08:31 the post-tick stage held the loop 111, 161 and 332 s
with every statement inside its own bound. A quarter of the 60-second cycle,
checked before each statement, so the worst case is this plus one statement's
deadline (25 s at the defaults). The budget was 12 s when the schema was 43
statements (a whole reconnect took about 9.5 s at the slowest statement measured
from here, 0.17 s). On 19 Oct 2026 the schema was about 100 statements: a healthy
reconnect took 11.73 s, and two new tables (``host_gap``, ``macd_rsi_bar``) took it
to 12.07 s, so a healthy mirror was deferred; the budget widened to 15 s, about
2.9 s of room. By 8 Nov 2026 two more sibling learning-capture tables added 7-8
Nov (both local-only, never row-mirrored, but ``apply_schema`` still applies
every ``CREATE`` in the file on reconnect -- see ``schema.sql``'s own comments
for their names) had used most of that room: a healthy reconnect measured
14.28 s, leaving 0.72 s, under
``test_two_new_tables_pushed_a_healthy_reconnect_past_its_stage_budget``'s 1.0 s
floor. Widened to 17 s, about 2.7 s of room at that same measurement. By 9 Nov
2026 OPERATOR-MANUAL-CLOSE's two more tables (``manual_close_request``,
``post_exit_price_trace`` -- again both local-only, never row-mirrored, but
``apply_schema`` applies every ``CREATE`` on reconnect regardless) pushed a
healthy reconnect to 16.32 s, leaving 0.68 s, again under the 1.0 s floor.
Widened to 19 s, about 2.7 s of room at that same measurement. By 13 Nov 2026
SIGNAL-DESK-MAXIMAL-CAPTURE's new table (``signal_desk_decision_features``,
local-only, never row-mirrored, but applied on reconnect like every other)
plus the same night's new columns on three sibling capture tables pushed a
healthy reconnect to 18.02 s, leaving 0.98 s, again under the 1.0 s floor.
Widened to 21 s, about 2.98 s of room at that same measurement. Work left
over resumes next cycle, from where it stopped, rather than starting again.
Running out is counted (``stage_overruns``), not reported as an error: it is the
bound working."""

_IDENTITY: dict[str, tuple[str, ...]] = {
    "option_contract": ("occ_symbol",),
    "strategy": ("code",),
    "strategy_version": ("strategy_id", "version_no"),
    "fill": ("idempotency_key",),
    # The capital ledger's natural key (schema.sql's UNIQUE on capital_event). A row
    # is never rewritten, so a fresh ledger reusing id 1 is told apart from our own
    # row 1 -- otherwise its deposit 1 would be dropped by DO NOTHING while the
    # mirror counted it copied.
    "capital_event": ("event_key",),
    "rejection": ("as_of", "recorded_at"),
    # The table's own natural key (schema.sql's UNIQUE on exit_shadow), never
    # touched by `resolve_exit_shadow_verdict` -- only `resolved`,
    # `resolved_at`, `would_exit_*` and `pnl_*` change in place -- so it is
    # exactly the kind of immutable column `_same_ledger` needs to tell "this
    # id 1 is still our row 1" from "a fresh ledger reused an old mirror's id".
    "exit_shadow": ("venue", "occ_symbol", "opened_at", "rule", "bar_ts"),
    # The watch-only pre-market call's natural key (schema.sql's UNIQUE on
    # premarket_call). `graded`, the outcome columns and `final` change in place
    # after the row is first written; the market date and symbol never do.
    "premarket_call": ("market_date", "symbol"),
    # The post-mortem's natural key (schema.sql's UNIQUE on trade_postmortem). A
    # row is never rewritten, so both columns are immutable and a fresh ledger
    # reusing id 1 is told apart from our own row 1.
    "trade_postmortem": ("trip_key", "method_version"),
}
"""What a surrogate-keyed row *is*, for tables the mirror keys on a local
AUTOINCREMENT id.

A fresh ledger restarts those ids at 1. Copied onto a mirror that holds the
lost one, its contract 1 would overwrite the old contract 1 under ``DO UPDATE``
-- so every old fill names the wrong contract -- and its fill 1 would be dropped
by ``DO NOTHING`` while ``copied`` counted it. Only immutable columns: a
rejection's ``rule_code`` is relabelled in place by a migration, and comparing
it would call the operator's own ledger a stranger."""

_ROW_LEVEL = ("22", "23")
"""SQLSTATE classes that describe one row's values -- data exceptions (a value
too long, out of range) and integrity violations -- rather than the table, the
link or the server. Only these are a poison row."""


def _row_level(exc: BaseException) -> bool:
    return str(getattr(exc, "sqlstate", "") or "")[:2] in _ROW_LEVEL


_LINK_ERROR_CLASSES = frozenset({"OperationalError", "InterfaceError"})
"""psycopg's own classes for "the session or the transport is broken", matched by
name so this module still imports without the driver (an absent psycopg turns the
mirror off at ``connect``; it must not break the boot)."""

_LINK_ERROR_WORDS = (
    "another command is already in progress",
    "connection is closed", "connection already closed",
    "server closed the connection", "could not send data", "could not receive data",
    "can't assign requested address", "connection reset", "broken pipe",
    "connection timed out", "network is unreachable", "no route to host",
    "eof detected", "ssl syscall", "terminating connection",
)


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


NO_UNIQUE_INDEX = "no unique index on"
"""The reason ``unkeyed`` gives for a table Postgres has but cannot key (RULES-10: ``gex_levels``).
``status()`` leaves a table out of ``behind_rows`` only when its reason starts with this; a table
that is MISSING in Postgres ("no such table in Postgres") is a lag that ends when someone fixes it,
and stays counted (review D4)."""

_LINK_SQLSTATES = ("08", "57P01", "57P02", "57P03", "XX")
"""The SQLSTATEs that say the CONNECTION is gone: class 08 (connection exception), 57P01 to 57P03
(admin shutdown, crash shutdown, cannot connect now) and class XX (internal error: a pooler that
lost its backend says this). Every other SQLSTATE is the server ANSWERING on a live link, however
unwelcome the answer (``QueryCanceled`` 57014, ``DiskFull`` 53100, ``DeadlockDetected`` 40P01,
``LockNotAvailable`` 55P03, a row too big 54000, a refused value 22/23, a missing object 42)."""

_LINK_SEVERITIES = ("FATAL", "PANIC")
"""A server error whose own severity says the backend ended the session (an idle-in-transaction
timeout 25P03, an idle-session timeout 57P05): the connection is gone whatever its class."""


def _link_error(exc: BaseException) -> bool:
    """Whether a failed statement says the *connection* is bad, not the row or the statement.

    **A server that answered is a live link.** In psycopg 3 ``OperationalError`` is also the parent
    of codes Postgres sends on a healthy connection (``QueryCanceled``, ``DiskFull``,
    ``DeadlockDetected``, ``LockNotAvailable``, ``ProgramLimitExceeded``), so the class is not
    evidence by itself. The rule, in order:

    1. an ``OSError`` or ``EOFError`` (a cut socket, the 10 s statement cut's ``TimeoutError``): dead;
    2. an error that carries a SQLSTATE came from the server: dead only for a connection class
       (:data:`_LINK_SQLSTATES`) or a FATAL or PANIC severity (:data:`_LINK_SEVERITIES`), live
       otherwise;
    3. an error with NO SQLSTATE did not come from the server. psycopg's ``OperationalError`` and
       ``InterfaceError`` are the client's word for a broken session (they carry the live messages
       ``Can't assign requested address`` and ``another command is already in progress``), and for
       an error class this module does not know, the words those messages use.

    Live 20 Nov 2026 (OPS-1 = RULES-9): the mirror asked ``.closed`` and nothing else, psycopg left
    ``.closed`` False on a poisoned connection, and it was kept, and read "connected", for four
    hours. Wrong in the other direction is not free either (review D1): a cancelled multi-row INSERT
    used to be split by the per-row fallback and copied, and a ``DiskFull`` drain used to keep its
    connection; calling those a dead link stopped the batch, redialled every cycle and copied
    nothing.
    """
    if isinstance(exc, OSError | EOFError):
        return True
    state = str(getattr(exc, "sqlstate", "") or "")
    if state:
        if state.startswith(_LINK_SQLSTATES):
            return True
        severity = getattr(getattr(exc, "diag", None), "severity_nonlocalized", None)
        return str(severity or "").upper() in _LINK_SEVERITIES
    if any(c.__name__ in _LINK_ERROR_CLASSES for c in type(exc).__mro__):
        return True
    text = str(exc).lower()
    return any(word in text for word in _LINK_ERROR_WORDS)


_QUEUE_TABLE_LEVEL = {"42P01", "42501"}
"""A queued row refused because its table is missing or not ours to write: the
table is wrong, not the row, so the row is kept for when it is fixed."""


def _queue_poison(exc: BaseException) -> bool:
    """Whether Postgres refused this queued row for what the row itself says.

    Classes 22 and 23, and class 42 but for a missing table or privilege: a
    queued row is a dict from whatever build queued it, and a column that build
    had and Postgres lacks is a property of the row."""
    state = str(getattr(exc, "sqlstate", "") or "")
    return state[:2] in ("22", "23") or (
        state[:2] == "42" and state not in _QUEUE_TABLE_LEVEL)


def _digest(payload: dict) -> str:
    """What was sent, as a short fingerprint. Never raises."""
    text = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.blake2b(text.encode("utf-8", "replace"),
                           digest_size=12).hexdigest()


@functools.lru_cache(maxsize=1)
def _ledger_schema() -> str | None:
    """The DDL for the tables the tail copies, translated for Postgres.

    The mirror knows it itself: ``app.build`` applies it only inside
    ``if mirror.connect()``, so a Supabase down at boot never received it."""
    try:
        return to_postgres_schema(
            Path(__file__).with_name("schema.sql").read_text())
    except (OSError, ValueError) as exc:
        log.warning("mirror cannot read the ledger schema: %s", exc)
        return None


@dataclass(frozen=True)
class _Mirrored:
    """One local table, and the key the mirror inherits from it."""

    table: str
    key: str
    """The local table's own primary key. The mirror never invents a key: the
    local store is authoritative about a row's identity, and copying its key is
    what makes a replay a no-op instead of a duplicate."""
    fallback_key: str | None = None
    """A second unique column to key on when ``key`` is missing from Postgres.

    Only ``chain_summary`` has one. Its Postgres table predates the v3 migration
    that introduced ``snapshot_key`` and is still keyed on ``snapshot_ts``, so
    without the fallback the one table that *was* being mirrored would stop
    being mirrored by this change. Which key was used is reported in ``status``.
    """
    refresh: bool = False
    """Whether the local row can be rewritten in place (an upsert)."""
    rewritten: bool = False
    """Whether a row is rewritten locally long after it was first written, so
    the tail's cursor has passed it: re-read by ``_sweep``, re-sent on change."""
    needs: tuple[str, ...] = ()
    """Tables whose rows this one points at with a foreign key."""


LEDGER_TABLES: tuple[_Mirrored, ...] = (
    # Two constraints decide this order, and both are load-bearing.
    #
    # **Foreign keys.** `fill.contract_id` and `decision.contract_id` reference
    # `option_contract`, `decision.strategy_version_id` references
    # `strategy_version`, and `gex_levels.snapshot_key` references
    # `chain_summary`. A child copied before its parent fails the key, and on a
    # first backfill that is every child row.
    #
    # **The trade record goes first.** Measured on the live ledger 2026-09-15:
    # 3,128 chain and gamma rows against 737 rows of trade record. Put the
    # chain first at 500 rows a cycle and the fills -- the part that cannot be
    # reconstructed from anywhere -- are the last thing to arrive, six cycles
    # in. The chain summaries are a study; the fills are the money.
    _Mirrored("option_contract", "contract_id", refresh=True, rewritten=True),
    # Empty today -- neither has a writer -- and mirrored anyway, because
    # `decision.strategy_version_id` points at one of them. A dimension table
    # that acquires a writer later would otherwise start failing the foreign key
    # on every decision row, one batch at a time.
    _Mirrored("strategy", "strategy_id", refresh=True),
    _Mirrored("strategy_version", "strategy_version_id", refresh=True,
              needs=("strategy",)),
    _Mirrored("order_events", "idempotency_key"),
    # `limit_*` by `backfill_fill_limits`, `touch_*` by `settle_fill_touch`.
    _Mirrored("fill", "fill_id", needs=("option_contract",), rewritten=True),
    # `storage/capital.py` (CAPITAL-CORE): the operator's deposits, withdrawals and
    # reserve releases. Money record, so it goes right behind the fills it sits
    # beside in the replay. Append-only and never rewritten, so neither `refresh`
    # nor `rewritten`. The bot never reads it back from here -- local disk is
    # primary -- and `note` reaches the mirror, so the command's help says no names
    # or account numbers.
    _Mirrored("capital_event", "event_id"),
    _Mirrored("decision", "decision_id",
              needs=("option_contract", "strategy_version")),
    # `rule_code` relabelled in place by `db.migrate`.
    _Mirrored("rejection", "rejection_id", needs=("option_contract",),
              rewritten=True),
    # `storage/exit_shadow.py` (EXV-2): a verdict is written once, closed bar
    # by closed bar, and resolved in place -- often many cycles later, once
    # the real lot closes -- the same "written now, updated later" shape as
    # `fill`'s touch backfill, and mirrored the same way for it.
    _Mirrored("exit_shadow", "id", refresh=True, rewritten=True),
    # `storage/premarket_call.py` (PM-A): one row per Eastern market date, written
    # in the five minutes before the open, finalised at the open and graded in
    # place at about 09:46 -- the same "written now, resolved later" shape as
    # `exit_shadow`. Six to nine weeks of mornings cannot be replayed from
    # anywhere else, and the 30-call floor is counted over them.
    _Mirrored("premarket_call", "id", refresh=True, rewritten=True),
    # `storage/postmortem.py` (PM-1): why each closed Webull trade made or lost
    # money, computed from the recorded option book on one Mac's disk. A row is
    # written once with a definitive answer and never rewritten, so it is
    # append-only here. Not rebuildable if that disk is lost (the inputs are the
    # same disk), which is why it is on the mirror at all.
    _Mirrored("trade_postmortem", "id"),
    _Mirrored("account_snapshot", "as_of", refresh=True),
    _Mirrored("chain_summary", "snapshot_key", fallback_key="snapshot_ts",
              refresh=True),
    _Mirrored("gex_levels", "snapshot_key", refresh=True,
              needs=("chain_summary",)),
)
"""Every durable table that records what the bot did, or what it saw.

Deliberately not every table in the schema. ``news_item`` and ``news_cluster``
are re-fetchable from their sources; ``flow_interval``, ``position`` and
``reflection`` have no writer yet and an empty table copied is an empty table.
What is here is the record that cannot be reconstructed if the disk goes: the
fills, the orders, the decisions, the refusals, the contracts they name, the
account through the run, and the market structure each was taken against.
"""

_STOP = -2
"""The link is gone. Nothing further is attempted this cycle."""
_SKIP = -1
"""This table cannot be copied. The rest still can, and are.

A table-level failure used to stop the tail, which put every table after it
behind one broken one -- and the trade record is not worth losing to a stuck
chain summary.
"""

_PG_COLUMNS_SQL = """SELECT table_name, column_name
                       FROM information_schema.columns
                      WHERE table_schema = current_schema()"""

# Single-column unique indexes only, because `ON CONFLICT ("col")` can only
# infer a single-column one. `indnatts` rather than `indnkeyatts` so an index
# with an INCLUDE clause is not mistaken for a wider key.
_PG_UNIQUE_SQL = """SELECT c.relname, a.attname
                      FROM pg_index i
                      JOIN pg_class c ON c.oid = i.indrelid
                      JOIN pg_attribute a
                        ON a.attrelid = c.oid AND a.attnum = i.indkey[0]
                     WHERE i.indisunique AND i.indnatts = 1
                       AND c.relnamespace = current_schema()::regnamespace"""


@dataclass(frozen=True)
class HeldBack:
    """Schema the mirror does NOT send to the shared database: whole tables (their ``CREATE TABLE`` and the
    ``CREATE INDEX`` on them) and single columns (their ``ALTER TABLE ... ADD COLUMN``)."""

    tables: frozenset
    columns: frozenset


HELD_BACK_FROM_SHARED_DATABASE = HeldBack(
    tables=frozenset(V24_NEW_TABLES),
    columns=frozenset((table, column) for table, column, _decl in V24_NEW_COLUMNS))
"""Schema v24 (21 Nov 2026, wave 3 of the night build) reaches the LOCAL ledger only, until the operator says yes to
changing the shared Postgres (RULES-10: the shared database is his decision). His yes of 21 Nov 2026, 19:00:26 ET
("Okay, I approve 1. ..."), named wave 2's counted list (4 tables, 1 index, 9 columns): v23, which is released. v24
is a different list: ONE table (``long_term_gate_first``) and ONE column (``strategy_parameter_candidate.contract``),
both empty and neither read in Postgres (neither table is on the mirror's copy list). The mirror applies the DDL of
EVERY table in ``schema.sql`` on every boot and reconnect, so without this the first boot would create the table
there and send ``ALTER TABLE "strategy_parameter_candidate" ADD COLUMN IF NOT EXISTS "contract" TEXT``. With it,
:meth:`_apply_schema` skips the held table's ``CREATE TABLE`` and ``CREATE INDEX`` (boot path AND reconnect path) and
:meth:`_add_missing_columns` skips the held pair. The candidate table's own ``CREATE TABLE IF NOT EXISTS`` is still
sent: it is a no-op where the table exists (the old shape stays there, empty) and builds the new shape on a database
that has none. Built from the migration's own lists (``db.V24_NEW_TABLES``, ``db.V24_NEW_COLUMNS``), never typed twice.

**His yes is one edit PLUS one number:** set this to ``HeldBack(frozenset(), frozenset())`` AND ``STAGE_BUDGET_S`` to
22.0, then restart. The one new table is one more ``CREATE TABLE`` in every reconnect: the stage then leaves 0.94 s of
room at 21 s (measured on the fake at 0.17 s a statement), under the 1.0 s floor of
``test_two_new_tables_pushed_a_healthy_reconnect_past_its_stage_budget``, and 1.94 s at 22 s
(``tests/test_p21w3_mirror_v24_first_boot.py::test_the_v24_release_needs_a_wider_stage_budget`` pins both). With the
hold in force the room is 1.11 s. Replace ``tests/fixtures/shared_database_shape_v23.json`` in the same edit. A
module-level constant: no settings row, no ``TBOT_*`` variable, no profile test, so it holds on every profile (a
real-money host's credentials would inherit it, the safe direction)."""

_CREATE_TABLE_NAME = re.compile(r"CREATE TABLE(?: IF NOT EXISTS)?\s+(\w+)", re.IGNORECASE)
_CREATE_INDEX_TABLE = re.compile(r"CREATE (?:UNIQUE )?INDEX\b.*?\bON\s+(\w+)", re.IGNORECASE | re.DOTALL)


def _held_back(statement: str) -> bool:
    """Whether ``statement`` is a ``CREATE TABLE`` or ``CREATE INDEX`` of a table in
    :data:`HELD_BACK_FROM_SHARED_DATABASE`. Read at call time, so emptying the constant releases it."""
    held = HELD_BACK_FROM_SHARED_DATABASE.tables
    if not held:
        return False
    head = statement.lstrip()[:16].upper()
    if head.startswith("CREATE TABLE"):
        found = _CREATE_TABLE_NAME.match(statement.lstrip())
    elif head.startswith("CREATE INDEX") or head.startswith("CREATE UNIQUE"):
        found = _CREATE_INDEX_TABLE.match(statement.lstrip())
    else:
        return False
    return found is not None and found.group(1) in held


def _statements(sql: str) -> list[str]:
    """Split a DDL script into statements, line comments removed.

    Line comments only, and the schema carries no semicolon inside a string
    literal -- checked against ``schema.sql`` and ``ConfigTable.DDL``, the only
    two scripts that reach here.
    """
    body = "\n".join(line.split("--")[0] for line in sql.splitlines())
    return [s.strip() for s in body.split(";") if s.strip()]


def declared_columns(pg_sql: str) -> dict[str, list[tuple[str, str]]]:
    """Every column each ``CREATE TABLE`` in the translated DDL declares.

    Used to add what a Supabase created before a migration is missing. Only the
    name and the base type are kept: a column added to a table that already has
    rows must be nullable and unconstrained or the ``ALTER`` fails, and the
    local store is authoritative about validity anyway -- a mirror's job is to
    accept what its source committed, not to re-adjudicate it.
    """
    out: dict[str, list[tuple[str, str]]] = {}
    table: str | None = None
    for raw in pg_sql.splitlines():
        line = raw.split("--")[0].strip()
        if not line:
            continue
        opened = re.match(r"CREATE TABLE(?: IF NOT EXISTS)? (\w+)\s*\(", line,
                          re.IGNORECASE)
        if opened:
            table = opened.group(1)
            out.setdefault(table, [])
            continue
        if table is None:
            continue
        if line.startswith(")"):
            table = None
            continue
        line = line.rstrip(",")
        if re.match(r"(PRIMARY KEY|FOREIGN KEY|UNIQUE|CHECK|CONSTRAINT)\b", line,
                    re.IGNORECASE):
            continue
        parts = line.replace('"', "").split()
        if len(parts) < 2:
            continue
        name, first = parts[0], parts[1].upper()
        if first == "BIGSERIAL":
            # A sequence-backed identity column. It is in the CREATE TABLE; a
            # table missing it is too broken to patch, and ADD COLUMN would
            # create a second sequence.
            continue
        kind = ("DOUBLE PRECISION"
                if first == "DOUBLE" else first.split("(")[0])
        if kind not in {"TEXT", "INTEGER", "BIGINT", "BOOLEAN",
                        "DOUBLE PRECISION", "NUMERIC", "REAL"}:
            continue
        out[table].append((name, kind))
    return out


def load_dotenv(path: str | Path = ".env") -> int:
    """Read ``.env`` into the environment without overwriting what is set.

    Existing environment variables win, so a value exported for one run is not
    silently replaced by a stale file.
    """
    p = Path(path)
    if not p.exists():
        return 0
    loaded = 0
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded += 1
    return loaded


POSTGRES_RESERVED = frozenset({
    "all", "analyse", "analyze", "and", "any", "array", "as", "asc", "asymmetric", "both", "case",
    "cast", "check", "collate", "column", "constraint", "create", "current_catalog", "current_date",
    "current_role", "current_time", "current_timestamp", "current_user", "default", "deferrable",
    "desc", "distinct", "do", "else", "end", "except", "false", "fetch", "for", "foreign", "from",
    "grant", "group", "having", "in", "initially", "intersect", "into", "lateral", "leading",
    "limit", "localtime", "localtimestamp", "not", "null", "offset", "on", "only", "or", "order",
    "placing", "primary", "references", "returning", "select", "session_user", "some", "symmetric",
    "system_user", "table", "then", "to", "trailing", "true", "union", "unique", "user", "using",
    "variadic", "when", "where", "window", "with", "authorization", "binary", "collation",
    "concurrently", "cross", "current_schema", "freeze", "full", "ilike", "inner", "is", "isnull",
    "join", "left", "like", "natural", "notnull", "outer", "overlaps", "right", "similar",
    "tablesample", "verbose",
})
"""Words Postgres will not take as a column name unless they are quoted. SQLite takes every one
of them bare, and the local ledger is the primary store, so the column keeps its name and the
mirror quotes it (the schema uses `right` for the option right, which Postgres reads as the
RIGHT join keyword).

From the PostgreSQL manual, appendix "SQL Key Words": the categories "reserved" and "reserved
(can be function or type)". Written from the manual and checked only against the keyword table
that ships with Pygments; NOT checked against a live server. Listing too many is harmless (a
quoted lower-case name is the same name); listing too few is the defect this list exists for.
It was six words until 19 Oct 2026."""

_EXPRESSION_KEYWORDS = frozenset({
    "all", "and", "any", "as", "asc", "cast", "check", "collate", "constraint", "create", "default",
    "desc", "distinct", "else", "end", "false", "foreign", "from", "in", "is", "isnull", "like",
    "ilike", "not", "notnull", "null", "on", "or", "primary", "references", "select", "some",
    "table", "then", "to", "true", "unique", "using", "when", "where", "with",
})
"""Reserved words the DDL itself uses as keywords inside a CHECK or a WHERE. A column with one of
these names is quoted where it is DEFINED and where it is LISTED, never inside an expression:
there `end` may be the end of a CASE. The test suite fails if the real schema declares one."""

_SQL_TOKEN = re.compile(
    r"(?P<comment>--[^\n]*)"
    r"|(?P<string>'(?:[^']|'')*')"
    r'|(?P<ident>"(?:[^"]|"")*")'
    r"|(?P<word>[A-Za-z_][A-Za-z0-9_$]*)"
    r"|(?P<space>\s+)"
    r"|(?P<other>.)", re.DOTALL)

_NOT_A_COLUMN_LIST = frozenset({
    "ALTER", "BEGIN", "COMMENT", "COMMIT", "DELETE", "DROP", "EXPLAIN", "GRANT", "INSERT",
    "PRAGMA", "SELECT", "SET", "TRUNCATE", "UPDATE", "VACUUM", "WITH"})
"""A statement that starts with one of these is left alone. Any other statement that is not a
CREATE TABLE or a CREATE INDEX is read as a piece of a column list (a test hands the
translator a single column line)."""


def _quote_reserved(sql: str) -> str:
    """Quote every column name that Postgres reserves, in every place the DDL names a column.

    A walk over tokens, not a pattern over lines. The pattern this replaced quoted a reserved
    word only when a type name or ``IN`` followed it, so ``right TEXT`` and ``CHECK (right IN
    ...)`` were quoted and ``PRIMARY KEY (market_date, signal, right)`` was not. The places:

    * the name that starts a column definition in a ``CREATE TABLE``;
    * the column list of ``PRIMARY KEY``, ``UNIQUE`` and ``FOREIGN KEY``, and of ``REFERENCES
      table (...)``, in the table body or inside a column definition;
    * the column list of ``CREATE [UNIQUE] INDEX ... ON table (...)``;
    * an expression (``CHECK (...)``, an index's ``WHERE``, an index on an expression): a bare
      word that is a reserved column NAMED SOMEWHERE IN THE SCRIPT, is not followed by ``(``
      (that is a function call: ``right(x, 1)``) and is not a keyword the DDL uses. A reserved
      word that names no column (``CURRENT_USER``) is a keyword there, and stays as written.

    Comments, strings and names already in quotes are never touched. A reserved name is folded
    to lower case when it is quoted, because the mirror's INSERT quotes the name as the local
    ledger spells it, and a quoted name keeps its case. Never raises: text it cannot read as
    DDL comes back as it came in. The DDL forms the schema uses are covered; ``ALTER TABLE`` is
    not (the mirror builds its own, quoted).
    """
    toks = [[m.lastgroup, m.group()] for m in _SQL_TOKEN.finditer(sql)]
    sig = [i for i, t in enumerate(toks) if t[0] not in ("space", "comment")]
    n = len(sig)

    def text(p: int) -> str:
        return toks[sig[p]][1] if 0 <= p < n else ""

    def word(p: int) -> str:
        return text(p).upper() if 0 <= p < n and toks[sig[p]][0] == "word" else ""

    def close_of(p: int, stop: int) -> int:
        """The position of the ``)`` that closes the ``(`` at ``p``; ``stop`` when it does not."""
        depth = 0
        for q in range(p, stop):
            if text(q) == "(" and toks[sig[q]][0] == "other":
                depth += 1
            elif text(q) == ")" and toks[sig[q]][0] == "other":
                depth -= 1
                if depth == 0:
                    return q
        return stop

    def split(a: int, b: int) -> list[tuple[int, int]]:
        """``[a, b)`` cut at the commas that are not inside a bracket."""
        out, start, depth = [], a, 0
        for q in range(a, b):
            if toks[sig[q]][0] != "other":
                continue
            if text(q) == "(":
                depth += 1
            elif text(q) == ")":
                depth -= 1
            elif text(q) == "," and depth == 0:
                out.append((start, q))
                start = q + 1
        out.append((start, b))
        return [(s, e) for s, e in out if e > s]

    statements, start = [], 0
    for q in range(n):
        if toks[sig[q]][0] == "other" and text(q) == ";":
            statements.append((start, q))
            start = q + 1
    statements.append((start, n))

    def table_items(a: int, b: int) -> list[tuple[int, int]] | None:
        lead = word(a)
        if lead == "CREATE":
            if "TABLE" not in {word(a + 1), word(a + 2)}:
                return None
            opened = next((q for q in range(a, b) if text(q) == "("), None)
            if opened is None:
                return []
            return split(opened + 1, close_of(opened, b))
        if lead in _NOT_A_COLUMN_LIST:
            return None
        return split(a, b)

    def is_constraint(a: int, b: int) -> bool:
        lead = word(a)
        return ((lead in ("PRIMARY", "FOREIGN") and word(a + 1) == "KEY")
                or (lead in ("CHECK", "UNIQUE") and a + 1 < b and text(a + 1) == "(")
                or lead == "CONSTRAINT")

    declared: set[str] = set()
    for a, b in statements:
        for ia, ib in table_items(a, b) or []:
            if not is_constraint(ia, ib) and toks[sig[ia]][0] in ("word", "ident"):
                declared.add(text(ia).strip('"').lower())
    reserved_columns = declared & POSTGRES_RESERVED

    def quote(p: int) -> None:
        toks[sig[p]][:] = ["ident", '"' + text(p).lower() + '"']

    def is_call(p: int, stop: int) -> bool:
        return p + 1 < stop and text(p + 1) == "("

    def quote_expression(a: int, b: int) -> None:
        for q in range(a, b):
            lw = text(q).lower()
            if (toks[sig[q]][0] == "word" and lw in reserved_columns
                    and lw not in _EXPRESSION_KEYWORDS and not is_call(q, b)):
                quote(q)

    def quote_columns(opened: int, stop: int) -> int:
        """Quote the names in the bracket that opens at ``opened``; return where it closes."""
        closed = close_of(opened, stop)
        for ea, eb in split(opened + 1, closed):
            if toks[sig[ea]][0] != "word" or is_call(ea, eb):
                quote_expression(ea, eb)              # an index on an expression
            elif text(ea).lower() in POSTGRES_RESERVED:
                quote(ea)                             # a name; ASC, DESC, NULLS follow it
        return closed

    for a, b in statements:
        items = table_items(a, b)
        if items is not None:
            for ia, ib in items:
                if (not is_constraint(ia, ib) and toks[sig[ia]][0] == "word"
                        and text(ia).lower() in POSTGRES_RESERVED):
                    quote(ia)
                for q in range(ia, ib):
                    lead = word(q)
                    if lead in ("PRIMARY", "FOREIGN") and word(q + 1) == "KEY" \
                            and q + 2 < ib and text(q + 2) == "(":
                        quote_columns(q + 2, ib)
                    elif lead == "UNIQUE" and q + 1 < ib and text(q + 1) == "(":
                        quote_columns(q + 1, ib)
                    elif lead == "CHECK" and q + 1 < ib and text(q + 1) == "(":
                        quote_expression(q + 1, close_of(q + 1, ib))
                    elif lead == "REFERENCES":
                        r = q + 2
                        while r + 1 < ib and text(r) == ".":      # schema.table
                            r += 2
                        if r < ib and text(r) == "(":
                            quote_columns(r, ib)
            continue
        if word(a) == "CREATE" and "INDEX" in {word(a + 1), word(a + 2)}:
            on = next((q for q in range(a, b) if word(q) == "ON"), None)
            opened = None if on is None else next(
                (q for q in range(on + 1, b) if text(q) == "("), None)
            if opened is not None:
                closed = quote_columns(opened, b)
                if word(closed + 1) == "WHERE":
                    quote_expression(closed + 2, b)
    return "".join(t[1] for t in toks)


def to_postgres_schema(sqlite_sql: str) -> str:
    """Translate the SQLite schema into Postgres DDL.

    A function with a test rather than an inline chain of replacements, because
    the two dialects diverge in ways that fail loudly in some places and quietly
    in others. Quietly is the dangerous half:

    * ``PRAGMA`` is not SQL at all to Postgres and stops the whole script.
    * ``INTEGER PRIMARY KEY AUTOINCREMENT`` is a rowid alias in SQLite and a
      syntax error in Postgres; ``BIGSERIAL`` is the equivalent.
    * ``REAL`` exists in both and means different things -- 4 bytes in Postgres
      against 8 in SQLite. Left alone it silently halves the precision of every
      price, greek and gamma level in the mirror, which is the kind of defect
      that shows up months later as a reconciliation that nearly matches.
    * ``TEXT`` timestamps stay ``TEXT``. They hold ISO-8601 strings written by
      the local store, and converting them to ``TIMESTAMPTZ`` here would make
      the mirror disagree with its source about what was recorded.
    * ``right`` is a reserved word in Postgres and an ordinary identifier in
      SQLite. So are about ninety others (:data:`POSTGRES_RESERVED`). A column
      with such a name is quoted wherever the DDL names it (:func:`_quote_reserved`);
      it is never renamed, because the local ledger is the primary store. Quoting
      it in one place and not another is a statement Postgres refuses: for five
      days (14 to 19 Oct 2026) the opening-drive arm-session table was never
      created in the mirror because its primary key listed ``right`` bare.
    """
    out = []
    for line in sqlite_sql.splitlines():
        if line.strip().upper().startswith("PRAGMA"):
            continue
        line = line.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                            "BIGSERIAL PRIMARY KEY")
        # Word-boundary so `spread_fraction REAL` is caught and a column named
        # `realised_pnl` is not.
        line = re.sub(r"\bREAL\b", "DOUBLE PRECISION", line)
        out.append(line)
    script = "\n".join(out)
    try:
        return _quote_reserved(script)
    except Exception:       # the boot path calls this: a raise here is a boot that never ends
        log.exception("mirror schema: quoting reserved column names failed; the script is "
                      "sent as translated, and Postgres will name the statement it refuses")
        return script


@dataclass
class PostgresMirror:
    """A best-effort copy of the local store, queued when unreachable.

    Never raises to the caller. A mirror that can take down the loop it mirrors
    is worse than no mirror, and every method here returns a bool rather than
    signalling by exception.
    """

    dsn: str | None = None
    queue_path: Path | None = None
    enabled: bool = True
    _conn: Any = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    dropped: int = 0
    """Rows lost to the queue cap. Reported, never silently absorbed -- and
    kept in the queue file, because a count held in memory was absorbed by the
    next restart."""

    clock: Callable[[], float] = time.monotonic
    connect_timeout_s: float = 5.0
    """Bounded well under the cycle. Measured from this machine, a live Supabase
    session opens in 0.59s; the previous 10 was sixteen times that and a sixth of
    the whole 60-second budget."""
    statement_timeout_s: float = 10.0
    """How long one statement may wait for Postgres before the socket is cut.

    ``connect_timeout`` bounds the dial and nothing after it: psycopg 3.3.6
    waits on every ``execute`` with ``timeout=None``, and this runs inline on
    the trading loop. Against a peer that finished the handshake and went
    silent, ``mirror_local`` was still blocked after 40 seconds with no return
    and no exception, and this Mac's TCP keepalive would not have probed for two
    hours. Ten seconds is a sixth of the 60-second cycle and some sixty times
    the slowest statement measured against the live Supabase from here on
    2026-09-23 (the catalogue probes, 0.054-0.165s; a 500-row insert was not
    measured, because measuring it means writing), so a slow but working mirror
    is not the thing that is cut. The same run cut a ``pg_sleep(4)`` over TLS
    at 1.00s against a 1s bound.

    Enforced on the client, not with ``SET statement_timeout``: a server-side
    limit cannot bound a peer that has stopped answering, and a startup
    ``options`` parameter is something a transaction pooler may refuse outright,
    which would fail every dial to make a timeout.

    The deadline counts the send as well as the wait, so the statements the
    tail builds are bounded by ``MAX_STATEMENT_BYTES`` (512 KiB, 4.2 s on a
    1 Mbit/s uplink) to fit inside it. From the live ledger 2026-09-23 the
    largest is 145.6 KiB of values (``rejection``, 500 consecutive rows), about
    183 KiB with framing by ``_wire_bytes``'s estimate and 1.5 s at 1 Mbit/s.

    Statements made on ``_conn`` outside the mirror's own methods (the settings
    table's reads and purges at boot, the settings clear) do not pass through
    ``_execute``; ``_bound_statements`` gives them a backstop of
    ``STATEMENT_BACKSTOP_FACTOR`` times this."""
    retry_base_s: float = 60.0
    """One cycle. Dialling a dead endpoint more often than the loop runs cannot
    make the mirror catch up any sooner, and each attempt is paid for out of the
    cycle that made it."""
    retry_cap_s: float = 900.0
    """Fifteen minutes. The queue holds weeks, so a long outage can be checked
    rarely; the cap exists so recovery is still noticed without an operator."""
    failed_connects: int = 0
    _retry_at: float = 0.0

    # -- what the operator is shown, and would otherwise never be told -------
    last_write_at: str | None = None
    """When a row last reached Postgres. ``None`` means never, which is not the
    same fact as "no rows to send" and is rendered as its own state."""
    last_error: str | None = None
    last_error_at: str | None = None
    rejected: int = 0
    """Rows Postgres refused individually and the tail stepped over.

    One bad row used to block every row behind it for ever, and nothing said so.
    Stepping over it loses one row; stopping loses the table. Both are counted
    rather than absorbed."""
    copied: int = 0
    backlog: dict = field(default_factory=dict)
    """Local rows not yet in Postgres, per table, as of the last tail.

    The honest health number for a mirror whose buffer is the local store: the
    queue depth says nothing, because the tail never queues."""
    dropped_columns: dict = field(default_factory=dict)
    """Columns the local row carries and the Postgres table does not."""
    unkeyed: dict = field(default_factory=dict)
    """Tables refused for having no unique key in Postgres, and why."""
    stalled: dict = field(default_factory=dict)
    """Tables whose copy failed wholesale, and the error. Not advanced past."""
    keys_used: dict = field(default_factory=dict)
    resent: int = 0
    """Rows sent again because the local copy changed after it was sent."""
    stage_overruns: int = 0
    """Stages that spent ``stage_budget_s`` and left work for the next cycle."""

    stage_clock: Callable[[], float] = time.monotonic
    stage_budget_s: float = STAGE_BUDGET_S
    _stage_deadline: float | None = None
    _in_stage: bool = False

    _schemas: dict = field(default_factory=dict)
    """Every script ``apply_schema`` was given, by digest, in order. One slot
    used to hold the last one, and the settings DDL applied at boot after the
    ledger schema replaced it: a reconnect re-created one table."""
    _schema_done: set = field(default_factory=set)
    _held_noted: bool = False
    """Said once per process that part of the schema is held back from the shared database."""
    _schema_next: dict = field(default_factory=dict)
    _schema_failed: dict = field(default_factory=dict)
    _identity: dict = field(default_factory=dict)
    _sent: dict = field(default_factory=dict)
    _sweep_pos: dict = field(default_factory=dict)
    _pg_columns: dict | None = None
    _pg_unique: dict | None = None
    _probe_hold: dict = field(default_factory=dict)
    """Catalogue and identity probes held off, by probe key, until this ``clock()`` reading (S3-2, 21 Nov 2026).
    A probe the SERVER answered with an error is not asked again for ``retry_base_s``; the link is kept. Cleared on
    every new dial: a fresh backend deserves a fresh probe."""
    _cursors: dict = field(default_factory=dict)
    _cursors_loaded: bool = False
    _was_connected: bool = False
    _stalls: int = 0
    """Consecutive statements that missed the deadline; backs the breaker off."""
    _last_statement_ok: bool | None = None
    """How the last statement through ``_execute`` ended: ``True`` it was
    answered (a refusal about a row is an answer), ``False`` the link failed it,
    ``None`` none yet on this connection. Served as ``status()['last_statement_ok']``;
    ``connected`` does not read it (a link error closes the connection, which is what
    makes ``connected`` False)."""
    wall_now: Callable[[], dt.datetime] = _utc_now
    """The wall clock ``status()`` ages ``last_write_at`` against. Injectable."""

    def __post_init__(self) -> None:
        if self.dsn is None:
            self.dsn = os.environ.get("SUPABASE_DB_URL") or None
        if not self.dsn:
            self.enabled = False
            log.info("no SUPABASE_DB_URL; running on local storage only")
        if self.queue_path is not None:
            self._ensure_queue()

    # ------------------------------------------------------------- connection
    def connect(self) -> bool:
        """Open a connection, or report that it could not be opened.

        ``prepare_threshold=None`` is not optional on port 6543: the transaction
        pooler hands each transaction a different backend, so a prepared
        statement from an earlier one does not exist and every statement after
        the first fails.
        """
        if not self.enabled or not self.dsn:
            return False
        if self._conn is not None and not getattr(self._conn, "closed", True):
            return True
        if self.clock() < self._retry_at:
            # Held off, not down: the last dial failed and the next is not due.
            # Without this a cycle that wrote a row and then drained the queue
            # dialled a dead host twice, and paid the connect timeout each time.
            return False
        try:
            import psycopg
        except ImportError:
            log.warning("psycopg is not installed; the mirror is off")
            self.enabled = False
            return False
        try:
            self._conn = psycopg.connect(
                self.dsn, prepare_threshold=None,
                connect_timeout=self.connect_timeout_s, autocommit=True,
                # A peer that vanished while the connection sat idle between
                # cycles is found in 35 s rather than the measured OS default
                # of 7,200, so the next cycle fails fast instead of spending
                # its statement deadline finding out.
                keepalives=1, keepalives_idle=KEEPALIVE_IDLE_S,
                keepalives_interval=KEEPALIVE_INTERVAL_S,
                keepalives_count=KEEPALIVE_COUNT)
            self._bound_statements(self._conn)
            self.failed_connects = 0
            self._retry_at = 0.0
            self._last_statement_ok = None
            # A new backend may be a new schema. What Postgres has is asked on
            # every connection rather than remembered across one, because a
            # reconnect is exactly where a migration would have landed -- and a
            # fresh backend gets exactly one fresh schema attempt, never one per
            # cycle, because the script is twenty-four round trips.
            self._pg_columns = self._pg_unique = None
            self._probe_hold = {}
            self._schema_done = set()
            self._schema_next = {}
            self._schema_failed = {}
            self._identity = {}
            # The mirror knows the ledger schema itself. `app.build` applies it
            # only inside `if mirror.connect()`, so a Supabase down at boot was
            # never given it and no table or column was created for the life
            # of the process. Remembered on the first dial that works; applied
            # by the tail's `_ensure_schema`, once per connection.
            ledger_schema = _ledger_schema()
            if ledger_schema is not None:
                self._remember_schema(ledger_schema)
            if not self._was_connected:
                log.info("Postgres mirror connected")
            self._was_connected = True
            return True
        except Exception as exc:
            self.failed_connects += 1
            wait = min(self.retry_base_s * (2 ** (self.failed_connects - 1)),
                       self.retry_cap_s)
            self._retry_at = self.clock() + wait
            self._note_error(f"connect: {type(exc).__name__}")
            if self._was_connected:
                # Said once, loudly, on the way down. The old behaviour logged
                # every failure at INFO, which in a 60-second loop is a line the
                # operator scrolls past rather than a fact they act on.
                log.warning("Postgres mirror lost; the trade record is on local "
                            "disk only until it returns (%s)",
                            type(exc).__name__)
            else:
                log.info("Postgres unreachable, queueing locally and holding "
                         "off %.0fs: %s", wait, type(exc).__name__)
            self._was_connected = False
            self._conn = None
            return False

    def _bound_statements(self, conn: Any) -> None:
        """Give every statement on ``conn`` a wall-clock backstop.

        The mirror's own statements go through ``_execute``, whose timer cuts
        the socket at ``statement_timeout_s``. Three do not: the settings
        table's read and purge at boot (``config_table._from_postgres`` and
        ``purge_excluded``) and ``config_sync.clear_rows`` execute on ``_conn``
        directly, and against a silent Postgres they waited as long as the
        socket did -- a boot that hangs rather than falling back to the local
        settings cache.

        psycopg drives each statement through ``Connection.wait``, which takes
        a total ``timeout`` that nothing in psycopg passes for a query. Wrapping
        it on this one connection bounds every statement made through it with
        no change at any call site. The backstop is
        ``STATEMENT_BACKSTOP_FACTOR`` times the ``_execute`` deadline, read at
        each call, so on the mirror's own statements the timer always fires
        first and this re-raises its error untouched.

        On expiry the connection is closed, not reused: its reply may still
        arrive, and the next statement would read it as its own. Callers
        already treat a closed connection as "stop and let the breaker decide".
        """
        wait = getattr(conn, "wait", None)
        if wait is None:
            return
        try:
            bounded_ok = "timeout" in inspect.signature(wait).parameters
        except (TypeError, ValueError):
            bounded_ok = False
        if not bounded_ok:
            # Said, not assumed: an older psycopg without the parameter would
            # fail every statement if it were passed, which is worse.
            self._note_error("psycopg cannot bound a statement; "
                             "a silent Postgres can hold the loop")
            log.warning("this psycopg has no wait timeout; mirror statements "
                        "are unbounded")
            return
        def bounded(gen: Any, *args: Any, **kwargs: Any) -> Any:
            deadline = self.statement_timeout_s * STATEMENT_BACKSTOP_FACTOR
            if len(args) < 2 and kwargs.get("timeout") is None:
                kwargs["timeout"] = deadline
            started = time.monotonic()
            try:
                result = wait(gen, *args, **kwargs)
            except Exception as exc:
                if time.monotonic() - started < deadline:
                    raise
                self._abandon(conn, deadline)
                raise _no_answer(deadline) from exc
            self._stalls = 0
            return result

        conn.wait = bounded

    def _abandon(self, conn: Any, deadline: float) -> None:
        """Drop a connection that did not answer, and hold off redialling it."""
        with contextlib.suppress(Exception):
            conn.close()
        # `_conn` keeps the closed object rather than becoming None: `_send`
        # and `drain` look at `.closed` to stop, and None reads as "open".
        self._stalls += 1
        wait = min(self.retry_base_s * (2 ** (self._stalls - 1)),
                   self.retry_cap_s)
        self._retry_at = self.clock() + wait
        self._was_connected = False
        self._note_error(f"statement: no answer within {deadline:g}s; "
                         f"connection dropped, holding off {wait:.0f}s")
        log.warning("Postgres mirror gave no answer within %gs; dropped the "
                     "connection and holding off %.0fs, the trade record is on "
                     "local disk", deadline, wait)

    def close(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(Exception):
                # A close that fails has already lost the connection, which is
                # the state we are moving to anyway.
                self._conn.close()
            self._conn = None
        self._pg_columns = self._pg_unique = None

    def _execute(self, cur: Any, sql: str, params: Any = None) -> None:
        """Every mirror statement, bounded, and its outcome told to the link.

        A statement the link failed drops the connection here, at the one place
        every statement of the mirror passes (``_query``, ``_insert``,
        ``_insert_many``, the schema script and the column ALTERs), so no caller
        has to remember to ask ``.closed``: psycopg leaves it False for several
        ways a socket dies, and a connection kept after one stalled the mirror
        for hours on five nights (OPS-1 = RULES-9). The exception is re-raised
        unchanged: each caller still decides what the failure means for its own
        rows.
        """
        try:
            self._execute_bounded(cur, sql, params)
        except Exception as exc:
            if _link_error(exc):
                self._drop_dead_link(exc)
            else:
                self._last_statement_ok = True    # the server answered
            raise
        self._last_statement_ok = True

    def _drop_dead_link(self, exc: BaseException) -> None:
        """Forget a connection a statement just proved bad, and hold off redialling it.

        One WARNING per DROP (not per episode), and at most one drop per ``retry_base_s``: a link
        that dials fine and then kills every statement used to be dialled again by ``mirror_local``
        and by ``drain`` in every cycle, because ``connect()`` zeroes ``_retry_at`` on a dial that
        merely succeeds. The statement-cut path (``_execute_bounded``) already held off one
        ``retry_base_s``; so does this (review D2, 20 Nov 2026).
        """
        self._last_statement_ok = False
        self._note_error(f"{type(exc).__name__}: {exc}")
        if self._was_connected:
            log.warning("Postgres mirror lost; the trade record is on local disk "
                        "only until it returns, and the next dial is held off "
                        "%.0fs (%s)", self.retry_base_s, type(exc).__name__)
        self._was_connected = False
        self._retry_at = self.clock() + self.retry_base_s
        self.close()

    def _execute_bounded(self, cur: Any, sql: str, params: Any = None) -> None:
        """``cur.execute``, cut off after ``statement_timeout_s``.

        A timer shuts the connection's socket down if the statement is still
        waiting when it fires. ``shutdown`` rather than ``close``: the file
        descriptor stays psycopg's, so it cannot be reused under it, and the
        blocked wait sees end-of-file and raises ``OperationalError`` into the
        ``except`` every caller here already has. The connection is then bad,
        so ``connect`` holds off for a cycle rather than dialling the same
        silent host again inside the cycle that just paid for it.

        Every caller runs under ``self._lock``, so at most one statement is in
        flight and one timer is armed.
        """
        try:
            fd = self._conn.fileno()
        except Exception:
            fd = None             # a stub or a closed connection: nothing to cut
        if fd is None or fd < 0:
            cur.execute(sql, params)
            return
        guard = threading.Lock()
        state = {"done": False, "cut": False}

        def cut() -> None:
            with guard:
                if state["done"]:
                    return        # finished in time; the fd may not be ours now
                state["cut"] = True
                with contextlib.suppress(OSError):
                    s = socket.socket(fileno=os.dup(fd))
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    finally:
                        s.close()

        timer = threading.Timer(self.statement_timeout_s, cut)
        timer.daemon = True
        timer.start()
        try:
            cur.execute(sql, params)
        except Exception as exc:
            if state["cut"]:
                # Named, so the panel says "timed out" rather than a bare
                # "server closed the connection" that reads as a Supabase fault.
                raise TimeoutError(
                    f"statement exceeded {self.statement_timeout_s:.0f}s; "
                    "connection cut") from exc
            raise
        finally:
            with guard:
                state["done"] = True
            timer.cancel()
            if state["cut"]:
                self._retry_at = self.clock() + self.retry_base_s
                self._note_error(
                    f"statement exceeded {self.statement_timeout_s:.0f}s; "
                    "connection cut")
                log.warning("Postgres mirror statement exceeded %.0fs; "
                            "connection cut, holding off %.0fs",
                            self.statement_timeout_s, self.retry_base_s)

    # ------------------------------------------------------------------ stage
    @contextlib.contextmanager
    def _stage(self, *, fresh: bool):
        """Bound the whole of one call by ``stage_budget_s``, not per statement.

        ``mirror_local`` opens a fresh stage each cycle. ``drain`` runs straight
        after it in the loop and shares what is left of it -- a drain within one
        budget of the tail's deadline is part of the same stage -- so the two
        together cannot spend twice the budget.
        """
        now = self.stage_clock()
        if (fresh or self._stage_deadline is None
                or now >= self._stage_deadline + self.stage_budget_s):
            self._stage_deadline = now + self.stage_budget_s
        self._in_stage = True
        try:
            yield
        finally:
            self._in_stage = False

    def _out_of_time(self) -> bool:
        """True once the current stage has spent its budget. Never outside one:
        ``apply_schema`` at boot is not on the loop."""
        if not self._in_stage or self._stage_deadline is None:
            return False
        try:
            return self.stage_clock() >= self._stage_deadline
        except Exception:
            return False

    def _note_error(self, detail: str) -> None:
        """Remember the last thing that went wrong, for the panel.

        A mirror whose health nobody can see is not a mirror, it is a hope: with
        ``status()`` unread anywhere in ``src``, a Supabase that went away at
        09:35 produced no panel and no line the operator would have seen.
        """
        self.last_error = detail[:300]
        self.last_error_at = dt.datetime.now(dt.UTC).isoformat()

    # ------------------------------------------------------------------ schema
    def apply_schema(self, sql: str) -> bool:
        """Create the tables, and add what an older Supabase is missing.

        Idempotent: the schema is all IF NOT EXISTS, and so is the column
        reconciliation below it.

        The SQL is remembered so it can be applied on the first connection after
        an outage. It used to be applied once at boot and never again, so a
        Supabase that was unreachable at start-up never received the schema at
        all for the life of the process -- and every write after it failed
        against tables that did not exist.

        **One statement at a time.** The whole script used to go up in a single
        ``execute``, which Postgres runs as one implicit transaction: one
        ``CREATE TABLE`` that fails takes the other twenty-three with it and
        nothing is created at all. That is not hypothetical here --
        ``gex_levels`` carries a foreign key to ``chain_summary(snapshot_key)``,
        and on a Supabase created before the v3 migration that column does not
        exist, so the statement cannot run.

        **Every script is remembered, not the last one.** Boot applies the
        ledger schema and then the settings table's DDL; with one slot the
        second replaced the first, and after a reconnect only ``bot_config``
        was re-created and no ledger column was ever added again.
        """
        digest = self._remember_schema(sql)
        held = HELD_BACK_FROM_SHARED_DATABASE
        if (held.tables or held.columns) and not self._held_noted:
            self._held_noted = True
            log.info("mirror schema: %d table(s) and %d column(s) of schema v24 are held back from the "
                     "shared database until the operator says yes (postgres.HELD_BACK_FROM_SHARED_DATABASE)",
                     len(held.tables), len(held.columns))
        if not self.connect():
            return False
        return self._apply_schema(digest, resume=False)

    def _remember_schema(self, sql: str) -> str:
        digest = hashlib.sha1(sql.encode("utf-8", "replace")).hexdigest()
        self._schemas.setdefault(digest, sql)
        return digest

    def _apply_schema(self, digest: str, *, resume: bool) -> bool:
        """Run one remembered script on this connection.

        Attempted at most once per connection, whatever the outcome: retrying a
        script that cannot run, every cycle, spends the cycle on it. Inside a
        stage it stops when the stage's budget is spent and resumes at the next
        statement next cycle, rather than starting again and never finishing.
        """
        sql = self._schemas[digest]
        statements = [st for st in _statements(sql) if not _held_back(st)]
        start = self._schema_next.get(digest, 0) if resume else 0
        failed = self._schema_failed.get(digest, 0) if resume else 0
        for i in range(start, len(statements)):
            if self._out_of_time():
                self._schema_next[digest] = i
                self._schema_failed[digest] = failed
                return False
            if self._link_down():
                # The link went mid-script; a new connection starts it again.
                return False
            try:
                with self._lock, self._conn.cursor() as cur:
                    self._execute(cur, statements[i])
            except Exception as exc:
                failed += 1
                self._note_error(f"schema: {exc}")
                log.error("mirror schema statement failed: %s", exc)
                if self._link_down():
                    # A dead link fails every statement left in the script the
                    # same way; the next connection starts it again.
                    self._schema_next[digest] = i
                    self._schema_failed[digest] = failed
                    return False
        if not self._add_missing_columns(sql):
            self._schema_next[digest] = len(statements)
            self._schema_failed[digest] = failed
            return False
        self._schema_done.add(digest)
        self._schema_next.pop(digest, None)
        self._schema_failed.pop(digest, None)
        return failed == 0

    def _add_missing_columns(self, sql: str) -> bool:
        """Add columns a Supabase created before a migration does not have.

        ``CREATE TABLE IF NOT EXISTS`` is a no-op on a table that exists, so the
        local migrations that added ``chain_summary.snapshot_key``,
        ``order_events.venue``, ``fill.venue`` and ``fill.spread_estimated``
        never reached Postgres. An INSERT naming a column the table does not
        have fails that statement for ever.

        **Additive only, nullable, and unconstrained.** Nothing here drops a
        column, changes a type or adds an index: a mirror must never be able to
        destroy the copy it exists to protect, and a NOT NULL column cannot be
        added to a table that already has rows. Each ALTER goes on its own so
        one refusal -- a permission, a type that cannot be parsed -- does not
        take the rest with it.
        """
        have = self._columns_in_postgres()
        if have is None:
            # Unasked is not "nothing missing": said not finished, so it is
            # asked again rather than recorded as done. ALWAYS False: this used
            # to return `not out_of_time and not link_down`, which was False
            # only because `_query` closed the link on any error. A probe the
            # server answered with an error now keeps the link (S3-2), and True
            # here would have recorded the schema script DONE for the
            # connection, so the column catch-up would never run on it again.
            return False
        added = 0
        held = HELD_BACK_FROM_SHARED_DATABASE
        for table, columns in declared_columns(sql).items():
            if table not in have or table in held.tables:
                continue
            for name, kind in columns:
                if name in have[table] or (table, name) in held.columns:
                    continue
                if self._out_of_time():
                    return False
                try:
                    with self._lock, self._conn.cursor() as cur:
                        self._execute(cur, f'ALTER TABLE "{table}" ADD COLUMN IF NOT '
                                    f'EXISTS "{name}" {kind}')
                    have[table].add(name)
                    added += 1
                except Exception as exc:
                    self._note_error(f"alter {table}.{name}: {exc}")
                    log.warning("could not add %s.%s to the mirror: %s",
                                table, name, type(exc).__name__)
                    if self._link_down():
                        return False
        if added:
            log.info("mirror schema caught up: %d column(s) added", added)
        return True

    def _ensure_schema(self) -> bool:
        """Apply every remembered script this connection has not finished."""
        for digest in list(self._schemas):
            if digest in self._schema_done:
                continue
            self._apply_schema(digest, resume=True)
            if self._out_of_time() or self._link_down():
                return False
        return True

    # -------------------------------------------------------- what PG really has
    def _query(self, sql: str, params: Any = None, *, hold: str | None = None) -> list | None:
        """One read statement the mirror asks Postgres about itself: the catalogue probes, and ``_same_ledger``'s one row.

        **A server that ANSWERED is a live link** (D1, OPS-1): an error with a SQLSTATE that is not a connection class
        and not FATAL leaves the link alone, notes the error, and, when ``hold`` names the probe, holds that probe off
        for ``retry_base_s`` (``_probe_hold``). The probe returns ``None`` (unasked is never "nothing there") and is
        asked again after the hold, not every cycle. This used to close the link on ANY error with no hold-off, so a
        server that failed every catalogue probe was redialled every cycle and each new connection re-applied the whole
        remembered schema (about 106 statements, up to 18 s of the 21 s stage, copying nothing).

        A link error (D1's ``_link_error``) is dropped by ``_execute`` with D2's dial hold-off before it gets here. One
        raised OUTSIDE ``_execute`` (the cursor, ``fetchall``) is dropped here, once: the guard on ``_conn`` stops a
        second drop, a second hold and a second WARNING for an error ``_execute`` already handled.
        """
        if self._conn is None or getattr(self._conn, "closed", False):
            # Dropped earlier this cycle. Asking it again only overwrites the
            # reason on the panel with "the connection is closed".
            return None
        if self._out_of_time():
            return None
        if hold is not None and self.clock() < self._probe_hold.get(hold, 0.0):
            return None           # held off: no round trip, and the reason on the panel is left alone
        try:
            with self._lock, self._conn.cursor() as cur:
                self._execute(cur, sql, params)
                return list(cur.fetchall())
        except Exception as exc:
            self._note_error(f"probe: {type(exc).__name__}: {exc}")
            log.info("could not read the mirror's own schema: %s",
                     type(exc).__name__)
            if _link_error(exc):
                if self._conn is not None:
                    self._drop_dead_link(exc)
                return None
            if hold is not None:
                self._probe_hold[hold] = self.clock() + self.retry_base_s
            return None

    def _probe_wait_note(self, *holds: str) -> str:
        """`` (asked again in 41 s)`` while one of these probes is held off, else ``''``. For the panel's reason."""
        left = max((self._probe_hold.get(h, 0.0) - self.clock() for h in holds), default=0.0)
        return f" (asked again in {left:.0f} s)" if left > 0 else ""

    def _columns_in_postgres(self) -> dict[str, set[str]] | None:
        if self._pg_columns is None:
            rows = self._query(_PG_COLUMNS_SQL, hold="columns")
            if rows is None:
                return None
            found: dict[str, set[str]] = {}
            for table, column in rows:
                found.setdefault(table, set()).add(column)
            self._pg_columns = found
        return self._pg_columns

    def _unique_in_postgres(self) -> dict[str, set[str]] | None:
        if self._pg_unique is None:
            rows = self._query(_PG_UNIQUE_SQL, hold="unique")
            if rows is None:
                return None
            found: dict[str, set[str]] = {}
            for table, column in rows:
                found.setdefault(table, set()).add(column)
            self._pg_unique = found
        return self._pg_unique

    # ------------------------------------------------------------------ writes
    def write(self, table: str, row: dict, *, conflict_key: str | None = None) -> bool:
        """Mirror one row. Queues locally when Postgres cannot be reached.

        Returns True when the row is safe *somewhere* -- written or queued --
        because from the caller's point of view those are the same outcome and
        the difference is this module's problem, not the trading loop's.
        """
        if not self.enabled:
            return False
        if not self.connect():
            return self._enqueue(table, row, conflict_key)
        try:
            self._insert(table, row, conflict_key)
            return True
        except Exception as exc:
            log.info("mirror write deferred (%s): %s", table, type(exc).__name__)
            # A server that answered (a refused value) is a live link: keep it. A link error is dropped by
            # `_execute` with the dial hold-off; one raised outside it is dropped here, once (S3-2).
            if _link_error(exc) and self._conn is not None:
                self._drop_dead_link(exc)
            return self._enqueue(table, row, conflict_key)

    def _insert(self, table: str, row: dict, conflict_key: str | None) -> None:
        cols = list(row)
        # Identifiers are never interpolated from caller data; only the values
        # are parameterised, and the column list comes from our own callers.
        placeholders = ", ".join(["%s"] * len(cols))
        collist = ", ".join(f'"{c}"' for c in cols)
        sql = f'INSERT INTO "{table}" ({collist}) VALUES ({placeholders})'
        if conflict_key:
            sql += f' ON CONFLICT ("{conflict_key}") DO NOTHING'
        values = [json.dumps(v) if isinstance(v, (dict, list)) else v
                  for v in row.values()]
        with self._lock, self._conn.cursor() as cur:
            self._execute(cur, sql, values)

    def _insert_many(self, table: str, rows: list[dict], key: str,
                     update: bool) -> None:
        """One statement for the whole batch. Raises, for the caller to catch.

        A round trip per row would put a 3,833-row backfill -- the live ledger
        on 2026-09-15 -- at 3,833 hops to us-west-2 inside a 60-second cycle.
        One multi-row INSERT is one hop.

        ``DO UPDATE`` for the tables SQLite upserts, so a row rewritten locally
        is rewritten here too; ``DO NOTHING`` for the append-only ones, where
        the local row can never change and a replay must be a no-op.
        """
        cols = list(rows[0])
        collist = ", ".join(f'"{c}"' for c in cols)
        one = "(" + ", ".join(["%s"] * len(cols)) + ")"
        sets = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in cols if c != key)
        tail = (f' ON CONFLICT ("{key}") DO UPDATE SET {sets}'
                if update and sets else f' ON CONFLICT ("{key}") DO NOTHING')
        sql = (f'INSERT INTO "{table}" ({collist}) VALUES '
               + ", ".join([one] * len(rows)) + tail)
        values = [json.dumps(v) if isinstance(v, (dict, list)) else v
                  for row in rows for v in row.values()]
        with self._lock, self._conn.cursor() as cur:
            self._execute(cur, sql, values)

    # ------------------------------------------------------- tailing the ledger
    def mirror_local(self, conn: Any, *,
                     budget: int = LEDGER_BUDGET_ROWS) -> int:
        """Copy what the local store has committed and Postgres has not.

        Returns the number of rows copied. **Never raises and never queues**:
        the local ledger is already durable and is not capped, so an outage
        leaves the cursor where it is rather than pushing the trade record into
        a 50,000-row queue that drops its oldest entries.

        Bounded on purpose. ``budget`` rows across all tables, in dependency
        order, so a backlog catches up over several cycles instead of inside
        one, and a table that is behind never starves a table behind it of the
        *whole* budget -- it takes what it needs and the rest goes on. And
        bounded in time: the whole call spends at most ``stage_budget_s``
        (plus the one statement in flight), resuming next cycle.

        Then a second pass, ``_sweep``, re-sends rows rewritten locally after
        the cursor passed them, with whatever budget the tail left.
        """
        if not self.enabled or conn is None:
            return 0
        with self._stage(fresh=True):
            return self._mirror_local(conn, budget)

    def _mirror_local(self, conn: Any, budget: int) -> int:
        if not self.connect():
            # Down is not caught up. The backlog is measured from local disk,
            # which needs no link, so an outage reads as rows behind, not 0.
            self._measure_rest(conn, LEDGER_TABLES)
            return 0
        self._ensure_schema()
        copied = 0
        done: set[str] = set()
        for i, spec in enumerate(LEDGER_TABLES):
            if self._out_of_time() or self._link_down():
                self._measure_rest(conn, LEDGER_TABLES[i:])
                break
            if any(need not in done for need in spec.needs):
                # A child of a table that could not be copied. Sending it would
                # fail the foreign key on every row, and on a first backfill
                # that is every row it has.
                self.stalled[spec.table] = (
                    f"waiting on {', '.join(spec.needs)}")
                self._measure_backlog(conn, spec)
                continue
            key = self._key_for(spec)
            if key is None:
                if self._link_down():
                    # The link went mid-probe. Nine more probes on a dead
                    # connection would each overwrite the reason with "the
                    # connection is closed", and the reason is what the panel
                    # shows.
                    self.close()
                    self._measure_rest(conn, LEDGER_TABLES[i:])
                    break
                if self._pg_columns is None or self._pg_unique is None:
                    if not self._out_of_time():
                        self.stalled[spec.table] = (
                            "could not read what Postgres has; not copied"
                            + self._probe_wait_note("columns", "unique"))
                else:
                    # Refused for want of a key; `unkeyed` says why.
                    self.stalled.pop(spec.table, None)
                # Unkeyed or unasked is still behind: a table that copies
                # nothing used to vanish from `behind` and read as caught up.
                self._measure_backlog(conn, spec)
                continue
            if not self._same_ledger(conn, spec, key):
                self._measure_backlog(conn, spec)
                continue
            # Cleared here rather than only on a successful send, so a table
            # that recovers and happens to have nothing new to copy stops being
            # reported as stuck. `_copy_table` sets it again if it is.
            self.stalled.pop(spec.table, None)
            if copied >= budget:
                done.add(spec.table)
                self._measure_backlog(conn, spec)
                continue
            n = self._copy_table(conn, spec, key, budget - copied)
            if n == _STOP:
                self._measure_rest(conn, LEDGER_TABLES[i:])
                break
            if n == _SKIP:
                # One table that cannot be copied is not a reason to stop
                # copying the others -- and this list puts the chain summaries
                # last precisely so a stuck one cannot cost the trade record.
                self._measure_backlog(conn, spec)
                continue
            copied += n
            done.add(spec.table)
            self._measure_backlog(conn, spec)
        # After every tail, so re-sending a rewrite never starves a table of
        # its new rows.
        for spec in LEDGER_TABLES:
            if copied >= budget or spec.table not in done:
                continue
            if self._out_of_time() or self._link_down():
                break
            key = self.keys_used.get(spec.table)
            if key is None:
                continue
            n = self._sweep(conn, spec, key, budget - copied)
            if n == _STOP:
                break
            if n > 0:
                copied += n
        if self._out_of_time():
            self._stage_spent()
        if copied:
            self.copied += copied
            self.last_write_at = dt.datetime.now(dt.UTC).isoformat()
            log.info("mirrored %d local rows to Postgres", copied)
        return copied

    def _link_down(self) -> bool:
        """No usable connection: closed by a failure, or dropped by ``close``."""
        return self._conn is None or bool(getattr(self._conn, "closed", False))

    def _stage_spent(self) -> None:
        if not self._out_of_time():
            return
        self.stage_overruns += 1
        log.warning("Postgres mirror stage used its %gs budget; the rest "
                    "resumes next cycle, the trade record is on local disk",
                    self.stage_budget_s)

    def _same_ledger(self, conn: Any, spec: _Mirrored, key: str) -> bool:
        """Whether Postgres's row under our first id is our row.

        Asked once per connection per table, on the lowest local id, and only
        for the tables keyed on a local AUTOINCREMENT (``_IDENTITY``). Until the
        local table has a row there is nothing to compare, and it is asked
        again next cycle rather than assumed.
        """
        identity = _IDENTITY.get(spec.table)
        if identity is None or key != spec.key:
            return True
        state = self._identity.get(spec.table)
        if state is True:
            return True
        if isinstance(state, str):
            self.stalled[spec.table] = state
            return False
        have = (self._pg_columns or {}).get(spec.table, set())
        if not set(identity) <= have:
            return True           # nothing to compare on: the old behaviour
        cols = ", ".join(identity)
        local = self._local_rows(
            conn, f"SELECT {key} AS _k, {cols} FROM {spec.table} "
                  f"ORDER BY rowid LIMIT 1", ())
        if not local:
            return True           # empty, or unreadable (and said so)
        row = local[0]
        there = self._query(
            "SELECT " + ", ".join(f'"{c}"' for c in identity)
            + f' FROM "{spec.table}" WHERE "{key}" = %s', (row["_k"],),
            hold=f"identity:{spec.table}")
        if there is None:
            if not self._out_of_time() and not self._link_down():
                self.stalled[spec.table] = (
                    "could not check the mirror holds this ledger; not copied"
                + self._probe_wait_note(f"identity:{spec.table}"))
            return False

        def norm(v: Any) -> str | None:
            return None if v is None else str(v)

        ours = tuple(norm(row[c]) for c in identity)
        if not there or tuple(norm(v) for v in there[0]) == ours:
            self._identity[spec.table] = True
            return True
        reason = (f"Postgres holds a different ledger: {spec.table} {key}="
                  f"{row['_k']} is {tuple(there[0])} there and {ours} here. "
                  "Not copied over it; restore ~/.trading-bot from the "
                  "mirror, or point SUPABASE_DB_URL at an empty database")
        self._identity[spec.table] = reason
        self.stalled[spec.table] = reason
        self._note_error(reason)
        log.error("mirror refused %s: %s", spec.table, reason)
        return False

    def _key_for(self, spec: _Mirrored) -> str | None:
        """The column to key this table on, asked of Postgres rather than assumed.

        ``ON CONFLICT ("col")`` needs a unique index on that column or Postgres
        raises 42P10 and the statement fails for ever. A table with no usable
        key is refused and said to be refused: without one there is no
        idempotency at all, and a mirror that duplicates the trade record on
        every replay is worse than one that admits it cannot copy the table.
        """
        columns = self._columns_in_postgres()
        if columns is None:
            # Not asked a second time on a link that just failed: the second
            # refusal would replace the first reason with a vaguer one.
            return None
        unique = self._unique_in_postgres()
        if unique is None:
            return None
        if spec.table not in columns:
            self.unkeyed[spec.table] = "no such table in Postgres"
            return None
        have, keys = columns[spec.table], unique.get(spec.table, set())
        for candidate in (spec.key, spec.fallback_key):
            if candidate and candidate in have and candidate in keys:
                self.unkeyed.pop(spec.table, None)
                self.keys_used[spec.table] = candidate
                return candidate
        self.unkeyed[spec.table] = (
            f"{NO_UNIQUE_INDEX} {spec.key}"
            + (f" or {spec.fallback_key}" if spec.fallback_key else ""))
        self.keys_used.pop(spec.table, None)
        return None

    def _local_rows(self, conn: Any, sql: str, params: tuple, *,
                    quiet: bool = False) -> list[dict] | None:
        """Read from the shared ledger connection, under the shared lock.

        ``storage/db.connect`` opens with ``check_same_thread=False`` so the
        trading loop and the web server can share one connection, and the price
        of that relaxation is that **every** reader takes ``write_lock()`` --
        two threads driving one ``sqlite3.Connection`` interleave inside a
        single cursor. The whole result is materialised inside the lock and the
        lock is released before anything is sent to Postgres: holding it across
        a network hop to us-west-2 would put every ledger write behind Supabase,
        which is the exact inversion this module exists to prevent.
        """
        try:
            with write_lock():
                cur = conn.execute(sql, params)
                names = [d[0] for d in cur.description]
                return [dict(zip(names, tuple(r), strict=True))
                        for r in cur.fetchall()]
        except sqlite3.Error as exc:
            # A ledger that cannot be read is not a mirror failure, and a cycle
            # never raises. Recorded so it is not silence -- except for the
            # backlog count, which must not replace the reason the copy failed.
            if not quiet:
                self._note_error(f"local read: {exc}")
            log.info("could not read the local store for the mirror: %s", exc)
            return None

    def _measure_backlog(self, conn: Any, spec: _Mirrored) -> None:
        rows = self._local_rows(
            conn, f"SELECT count(*) AS n FROM {spec.table} WHERE rowid > ?",
            (self._cursor_for(spec.table),), quiet=True)
        if rows:
            self.backlog[spec.table] = int(rows[0]["n"])

    def _measure_rest(self, conn: Any, specs: tuple[_Mirrored, ...]) -> None:
        """The backlog of every table the tail did not reach this cycle.

        Local reads only, so it is honest while Postgres is down or slow."""
        if conn is None:
            return
        for spec in specs:
            self._measure_backlog(conn, spec)

    def _copy_table(self, conn: Any, spec: _Mirrored, key: str,
                    budget: int) -> int:
        """Copy one table's new rows.

        Returns the number of rows sent, or ``_SKIP`` / ``_STOP``. Both leave
        the cursor where it was, so nothing is stepped over silently.
        """
        at = self._cursor_for(spec.table)
        since = max(0, at - REFRESH_OVERLAP) if spec.refresh else at
        # The table name comes from `LEDGER_TABLES`, a frozen constant in this
        # module; nothing a caller supplies is ever interpolated into SQL here.
        rows = self._local_rows(
            conn,
            f"SELECT rowid AS _rowid, * FROM {spec.table} "
            f"WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (since, budget))
        allowed = (self._columns_in_postgres() or {}).get(spec.table, set())
        if not rows:
            # Nothing new, but a column added since is no longer dropped.
            if spec.table in self.dropped_columns:
                still = [c for c in self.dropped_columns[spec.table]
                         if c not in allowed]
                if still:
                    self.dropped_columns[spec.table] = still
                else:
                    self.dropped_columns.pop(spec.table, None)
            return 0
        highest = max(int(r["_rowid"]) for r in rows)
        missing = sorted(set(rows[0]) - {"_rowid"} - allowed)
        if missing:
            self.dropped_columns[spec.table] = missing
        else:
            self.dropped_columns.pop(spec.table, None)
        items = [(int(row["_rowid"]),
                  {c: v for c, v in row.items() if c in allowed})
                 for row in rows]
        if not items[0][1]:
            self.stalled[spec.table] = "no column in common with Postgres"
            return _SKIP
        sent = self._send(spec, key, items, update=spec.refresh,
                          partial=bool(missing))
        if sent < 0:
            return sent
        self._set_cursor(spec.table, highest)
        return sent

    def _sweep(self, conn: Any, spec: _Mirrored, key: str, budget: int) -> int:
        """Re-send rows whose local copy changed after they were sent.

        The tail reads ``rowid > cursor``, so a row rewritten in place once the
        cursor has passed it was never read again: live 2026-09-22, fills 45-49
        took their touch five minutes after the tail had copied them with
        ``DO NOTHING``, and the mirror kept NULL. A row goes up again, with
        ``DO UPDATE``, only when what would be sent now differs from what was
        sent, so an unchanged ledger costs local reads and no round trip.

        Two kinds of row are looked at: every row of a ``rewritten`` table, a
        window of ``SWEEP_ROWS`` a cycle; and any row of any table that was
        copied while Postgres lacked a column, which becomes different the
        moment the column exists and is re-sent to fill it in. Rows sent before
        this existed have no fingerprint and go up once.
        """
        known = self._sent_for(spec.table)
        cursor = self._cursor_for(spec.table)
        start = self._sweep_pos.get(spec.table, 0)
        if spec.rewritten:
            rows = self._local_rows(
                conn,
                f"SELECT rowid AS _rowid, * FROM {spec.table} "
                f"WHERE rowid > ? AND rowid <= ? ORDER BY rowid LIMIT ?",
                (start, cursor, SWEEP_ROWS))
        else:
            ids = sorted(r for r in known if r <= cursor)[:SWEEP_ROWS]
            if not ids:
                return 0
            rows = self._local_rows(
                conn,
                f"SELECT rowid AS _rowid, * FROM {spec.table} WHERE rowid IN "
                f"({', '.join('?' * len(ids))}) ORDER BY rowid", tuple(ids))
        if not rows:
            if spec.rewritten and rows is not None:
                self._sweep_pos[spec.table] = 0
            return 0
        allowed = (self._columns_in_postgres() or {}).get(spec.table, set())
        missing = bool(set(rows[0]) - {"_rowid"} - allowed)
        changed: list[tuple[int, dict]] = []
        last = start
        for row in rows:
            if len(changed) >= budget:
                break
            rid = int(row["_rowid"])
            payload = {c: v for c, v in row.items() if c in allowed}
            if payload and known.get(rid) != _digest(payload):
                changed.append((rid, payload))
            last = rid
        if spec.rewritten:
            wrapped = len(rows) < SWEEP_ROWS and len(changed) < budget
            self._sweep_pos[spec.table] = 0 if wrapped else last
        if not changed:
            return 0
        sent = self._send(spec, key, changed, update=True, partial=missing)
        if sent < 0:
            self._sweep_pos[spec.table] = start
            return sent
        self.resent += sent
        log.info("mirror re-sent %d row(s) of %s changed locally since they "
                 "were copied", sent, spec.table)
        return sent

    def _send(self, spec: _Mirrored, key: str,
              items: list[tuple[int, dict]], *, update: bool,
              partial: bool) -> int:
        """Send the batch, falling back to one row at a time if it fails.

        A single row Postgres refuses used to block every row behind it for
        ever, silently: ``drain`` broke at the first failure and retried the
        same row next cycle. Stepping over it costs one row; stopping costs the
        table and everything written after it.

        But only *one* row. A failure that takes half the batch is not a poison
        row, it is the table being wrong -- a type, a constraint, a column the
        probe did not catch -- and shredding a table one refusal at a time is a
        worse outcome than stopping and saying so. The one exception is a lone
        refusal Postgres itself pins on the row's values (SQLSTATE class 22 or
        23): in a batch of one or two, which is the steady state of ``fill``,
        "half the batch" was that one row, and one bad fill stalled the table
        until two more queued behind it.

        Rows accepted or stepped over are fingerprinted for ``_sweep``, so a
        refused row is not retried every cycle unless it changes.
        """
        payload = [row for _, row in items]
        # Bounded so one statement stays inside Postgres' 65,535-parameter
        # limit with room to spare, and inside the statement deadline on a
        # slow uplink (`MAX_STATEMENT_BYTES`).
        chunk = max(1, 5000 // max(1, len(payload[0])))
        sent = 0
        offset = 0
        for batch in _batches(payload, chunk,
                              MAX_STATEMENT_BYTES - _STATEMENT_HEADER_RESERVE):
            ids = [rid for rid, _ in items[offset:offset + len(batch)]]
            offset += len(batch)
            if self._out_of_time():
                return _STOP
            try:
                self._insert_many(spec.table, batch, key, update)
                self.stalled.pop(spec.table, None)
                sent += len(batch)
                self._remember_sent(spec, ids, batch, partial)
                continue
            except Exception as exc:
                self._note_error(f"{spec.table}: {type(exc).__name__}: {exc}")
                if self._link_down() or _link_error(exc):
                    self.close()
                    return _STOP
            refused: list[BaseException] = []
            for row in batch:
                if self._out_of_time():
                    return _STOP
                try:
                    self._insert_many(spec.table, [row], key, update)
                    sent += 1
                except Exception as exc:
                    refused.append(exc)
                    self._note_error(
                        f"{spec.table}: {type(exc).__name__}: {exc}")
                    if self._link_down() or _link_error(exc):
                        self.close()
                        return _STOP
            lone_bad_row = len(refused) == 1 and _row_level(refused[0])
            if len(refused) * 2 >= len(batch) and not lone_bad_row:
                self.stalled[spec.table] = self.last_error or "refused"
                log.warning("mirror stopped on %s: %d of %d rows refused (%s)",
                            spec.table, len(refused), len(batch),
                            self.last_error)
                return _SKIP
            self.rejected += len(refused)
            self.stalled.pop(spec.table, None)
            self._remember_sent(spec, ids, batch, partial)
            if refused:
                log.warning("mirror stepped over %d row(s) Postgres refused "
                            "in %s: %s", len(refused), spec.table,
                            self.last_error)
        return sent

    # -------------------------------------------------- what was sent, by row
    def _sent_for(self, table: str) -> dict[int, str]:
        """The fingerprint of each row last sent, for ``_sweep``. Read once.

        On disk beside the cursors, so a restart does not re-send every row of
        every rewritten table; losing the file costs one idempotent re-send."""
        if table in self._sent:
            return self._sent[table]
        found: dict[int, str] = {}
        if self.queue_path is not None and self.queue_path.exists():
            try:
                with sqlite3.connect(self.queue_path) as db:
                    found = {int(r): d for r, d in db.execute(
                        "SELECT row_id, digest FROM mirror_sent "
                        "WHERE table_name = ?", (table,))}
            except sqlite3.Error as exc:
                log.info("mirror fingerprints unreadable for %s: %s", table, exc)
        self._sent[table] = found
        return found

    def _remember_sent(self, spec: _Mirrored, ids: list[int],
                       rows: list[dict], partial: bool) -> None:
        """Fingerprint what went up, where ``_sweep`` will look again.

        A rewritten table keeps every row's. Any other table keeps only rows
        copied short of a column, and forgets them once they go up whole."""
        known = self._sent_for(spec.table)
        keep = spec.rewritten or partial
        if not keep and not any(i in known for i in ids):
            return
        pairs = [(i, _digest(r)) for i, r in zip(ids, rows, strict=True)]
        if keep:
            known.update(pairs)
        else:
            for i in ids:
                known.pop(i, None)
        if self.queue_path is None:
            return
        try:
            with sqlite3.connect(self.queue_path) as db:
                if keep:
                    db.executemany(
                        "INSERT INTO mirror_sent (table_name, row_id, digest)"
                        " VALUES (?,?,?) ON CONFLICT(table_name, row_id)"
                        " DO UPDATE SET digest = excluded.digest",
                        [(spec.table, i, d) for i, d in pairs])
                else:
                    db.executemany(
                        "DELETE FROM mirror_sent WHERE table_name = ?"
                        " AND row_id = ?", [(spec.table, i) for i in ids])
        except sqlite3.Error as exc:
            # The rows are in Postgres. A lost fingerprint re-sends one
            # idempotently; worth saying, not worth failing.
            log.info("could not record what was sent for %s: %s",
                     spec.table, exc)

    # ------------------------------------------------------------- the cursor
    def _cursor_for(self, table: str) -> int:
        self._load_cursors()
        return int(self._cursors.get(table, 0))

    def _load_cursors(self) -> None:
        """Read the high-water marks once. They live beside the queue.

        On disk rather than in memory because a restart that re-sent the whole
        ledger every time would spend a session catching up with itself. Losing
        the file is safe rather than merely survivable: every write is
        idempotent on the local row's own key, so a full re-send changes
        nothing.
        """
        if self._cursors_loaded:
            return
        self._cursors_loaded = True
        if self.queue_path is None or not self.queue_path.exists():
            return
        try:
            with sqlite3.connect(self.queue_path) as db:
                rows = db.execute(
                    "SELECT table_name, last_rowid FROM mirror_cursor").fetchall()
            self._cursors = {t: int(n) for t, n in rows}
        except sqlite3.Error as exc:
            log.info("mirror cursors unreadable, starting from the top: %s", exc)

    def _set_cursor(self, table: str, rowid: int) -> None:
        self._load_cursors()
        if rowid <= self._cursors.get(table, 0):
            return
        self._cursors[table] = rowid
        if self.queue_path is None:
            return
        try:
            with sqlite3.connect(self.queue_path) as db:
                db.execute(
                    "INSERT INTO mirror_cursor (table_name, last_rowid,"
                    " updated_at) VALUES (?,?,?)"
                    " ON CONFLICT(table_name) DO UPDATE SET"
                    " last_rowid=excluded.last_rowid,"
                    " updated_at=excluded.updated_at",
                    (table, rowid, dt.datetime.now(dt.UTC).isoformat()))
        except sqlite3.Error as exc:
            # The rows are already in Postgres; a lost cursor re-sends them and
            # the ON CONFLICT refuses them. Worth saying, not worth failing.
            log.info("could not record the mirror cursor for %s: %s", table, exc)

    # ------------------------------------------------------------------- queue
    def _ensure_queue(self) -> None:
        if self.queue_path is None:
            return
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.queue_path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS pending (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_name TEXT NOT NULL,
                row_json TEXT NOT NULL,
                conflict_key TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS mirror_cursor (
                table_name TEXT PRIMARY KEY,
                last_rowid INTEGER NOT NULL,
                updated_at TEXT)""")
        try:
            self._ensure_queue_bookkeeping()
        except sqlite3.Error as exc:
            # This runs in `app.build`, before the loop. A queue file that
            # cannot take three new tables -- a full disk -- must not become a
            # boot that raises and is relaunched every 30 s; every reader and
            # writer of them already treats a missing table as unknown.
            log.warning("mirror bookkeeping tables unavailable: %s", exc)

    def _ensure_queue_bookkeeping(self) -> None:
        if self.queue_path is None:
            return
        with sqlite3.connect(self.queue_path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS mirror_sent (
                table_name TEXT NOT NULL,
                row_id INTEGER NOT NULL,
                digest TEXT NOT NULL,
                PRIMARY KEY (table_name, row_id)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS dead_letter (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_name TEXT NOT NULL,
                row_json TEXT NOT NULL,
                conflict_key TEXT,
                error TEXT,
                failed_at TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS mirror_meta (
                key TEXT PRIMARY KEY,
                value INTEGER NOT NULL)""")
        with contextlib.suppress(sqlite3.Error), \
                sqlite3.connect(self.queue_path) as db:
            row = db.execute("SELECT value FROM mirror_meta "
                             "WHERE key = 'dropped'").fetchone()
            if row is not None:
                self.dropped = max(self.dropped, int(row[0]))

    def _enqueue(self, table: str, row: dict, conflict_key: str | None) -> bool:
        if self.queue_path is None:
            return False
        try:
            with sqlite3.connect(self.queue_path) as db:
                db.execute(
                    "INSERT INTO pending (table_name, row_json, conflict_key)"
                    " VALUES (?,?,?)",
                    (table, json.dumps(row, default=str), conflict_key))
                (n,) = db.execute("SELECT count(*) FROM pending").fetchone()
                if n > MAX_QUEUE_ROWS:
                    excess = n - MAX_QUEUE_ROWS
                    db.execute(
                        "DELETE FROM pending WHERE id IN "
                        "(SELECT id FROM pending ORDER BY id LIMIT ?)", (excess,))
                    # In the same transaction as the DELETE: a count held in
                    # memory went back to 0 on the next restart, and the loss
                    # it records was absorbed after all.
                    self.dropped += excess
                    try:
                        db.execute(
                            "INSERT INTO mirror_meta (key, value) VALUES"
                            " ('dropped', ?) ON CONFLICT(key) DO UPDATE SET"
                            " value = value + excluded.value", (excess,))
                        (total,) = db.execute(
                            "SELECT value FROM mirror_meta WHERE key ="
                            " 'dropped'").fetchone()
                        self.dropped = max(self.dropped, int(total))
                    except sqlite3.Error as exc:
                        # The row is still queued; only the running total is
                        # not persisted, and that is said.
                        log.warning("mirror drop count not persisted: %s", exc)
                    log.warning("mirror queue full; dropped %d oldest rows "
                                "(%d total)", excess, self.dropped)
            return True
        except sqlite3.Error as exc:
            log.error("could not queue a mirror row: %s", exc)
            return False

    def _count(self, table: str) -> int:
        if self.queue_path is None or not self.queue_path.exists():
            return 0
        try:
            with sqlite3.connect(self.queue_path) as db:
                (n,) = db.execute(f"SELECT count(*) FROM {table}").fetchone()
            return int(n)
        except sqlite3.Error:
            return 0

    def pending(self) -> int:
        return self._count("pending")

    def dead_letters(self) -> int:
        """Queued rows Postgres refused for what the row itself says. Kept,
        not deleted, so a row an older build queued can still be recovered."""
        return self._count("dead_letter")

    def drain(self, limit: int = 500) -> int:
        """Replay queued rows. Safe to call repeatedly.

        A row is deleted from the queue only after Postgres has accepted it, so
        a failure mid-drain replays rather than loses. Every write is idempotent
        on its natural key, so replaying one already applied is a no-op.

        **A row Postgres refuses is set aside, not retried at the head of the
        queue for ever.** Drain used to stop at the first failure and close the
        connection: one row from an older build, naming a column Postgres does
        not have, blocked every row behind it, redialled every cycle, and left
        ``failed_connects`` at 0 and ``last_error`` at None. Measured with a
        stub: five cycles, five dials, nothing written, no fault shown. Now a
        refusal about the row (``_queue_poison``) moves it to ``dead_letter``
        and the drain goes on; a lost link keeps it and stops; anything else
        keeps it, stops, says why, and leaves a working connection open.
        """
        if not self.enabled or self.queue_path is None:
            return 0
        with self._stage(fresh=False):
            if self._out_of_time() or not self.connect():
                return 0
            return self._drain(limit)

    def _drain(self, limit: int) -> int:
        sent = 0
        set_aside = 0
        blocked: set[str] = set()
        try:
            with sqlite3.connect(self.queue_path) as db:
                rows = db.execute(
                    "SELECT id, table_name, row_json, conflict_key FROM pending"
                    " ORDER BY id LIMIT ?", (limit,)).fetchall()
                for rid, table, row_json, key in rows:
                    if table in blocked:
                        continue
                    if self._out_of_time():
                        self._stage_spent()
                        break
                    try:
                        self._insert(table, json.loads(row_json), key)
                    except Exception as exc:
                        self._note_error(
                            f"drain {table}: {type(exc).__name__}: {exc}")
                        if self._link_down() or _link_error(exc):
                            log.info("drain stopped at row %d, link lost: %s",
                                     rid, type(exc).__name__)
                            self.close()
                            break
                        if _queue_poison(exc):
                            db.execute(
                                "INSERT INTO dead_letter (table_name, row_json,"
                                " conflict_key, error, failed_at)"
                                " VALUES (?,?,?,?,?)",
                                (table, row_json, key, str(exc)[:300],
                                 dt.datetime.now(dt.UTC).isoformat()))
                            db.execute("DELETE FROM pending WHERE id = ?",
                                       (rid,))
                            db.commit()
                            set_aside += 1
                            continue
                        if str(getattr(exc, "sqlstate", "") or "") in (
                                _QUEUE_TABLE_LEVEL):
                            # The table is wrong, not the row: its rows wait,
                            # other tables' rows go on.
                            blocked.add(table)
                            continue
                        log.info("drain stopped at row %d: %s", rid,
                                 type(exc).__name__)
                        break
                    db.execute("DELETE FROM pending WHERE id = ?", (rid,))
                    db.commit()
                    sent += 1
        except sqlite3.Error as exc:
            log.error("could not drain the mirror queue: %s", exc)
        if set_aside:
            log.warning("mirror set aside %d queued row(s) Postgres refused: %s",
                        set_aside, self.last_error)
        if sent:
            log.info("mirrored %d queued rows to Postgres", sent)
        return sent

    def _last_write_age_s(self) -> float | None:
        """Seconds since the ledger tail last copied a row (``last_write_at``); ``None`` when
        never in this process, or when the stamp cannot be read. Never 0 for "unknown".

        ``last_write_at`` is set only by ``mirror_local`` when it copied rows: ``drain`` (the
        queue) and ``write`` do not advance it, and it is in memory, so it reads ``None`` after
        each restart until the first copy (review D6)."""
        if not self.last_write_at:
            return None
        try:
            then = dt.datetime.fromisoformat(self.last_write_at)
            if then.tzinfo is None:
                return None              # a naive stamp is not a time
            return max(0.0, (self.wall_now() - then).total_seconds())
        except (ValueError, TypeError):
            return None

    def status(self) -> dict:
        """Everything an operator needs to tell a working mirror from a hope.

        This had no reader anywhere in ``src``. Supabase could have gone
        unreachable at 09:35 of a live session and no panel and no log line
        would have said so, while the connect breaker backed off to its 900s cap
        and rows queued behind it.

        ``behind`` is the number that matters and ``pending`` is not: the tail
        never queues, so a mirror that is 3,000 rows behind has an empty queue.

        **``connected`` means a connection is held that no statement has found
        dead**, not "the driver has not marked its object closed": psycopg leaves
        ``.closed`` False for several ways a socket dies, and on 20 Nov 2026 the
        page said connected for four hours while every statement failed (OPS-1 =
        RULES-9). A link error drops the connection at once (``_execute``), so a
        dead link reads False here as soon as a statement meets it. It is NOT
        "a statement has worked": a fresh dial reads connected before its first
        statement. ``last_statement_ok`` says which it is: ``None`` (none yet on
        this connection), ``True`` (answered; a refused row is an answer) or
        ``False`` (the link failed it; kept until the next dial).

        **``behind_rows`` counts only rows that can be copied.** A table with no
        unique index in Postgres is refused by design (``unkeyed``) and never
        catches up; its rows were summed in, so ``behind_rows`` could not reach 0
        (``gex_levels``, 15,076 rows, RULES-10) and a real stall hid in the
        permanent floor. They are named in ``behind_unkeyed`` and
        ``behind_unkeyed_rows`` instead, and ``behind`` still lists every table.
        A table that is MISSING in Postgres is also in ``unkeyed`` (with its own
        reason) but is a lag, not a design: it stays in ``behind_rows`` (review D4).
        """
        unkeyed_behind = {t: n for t, n in self.backlog.items()
                          if n and str(self.unkeyed.get(t, "")).startswith(NO_UNIQUE_INDEX)}
        return {
            "enabled": self.enabled,
            "connected": self._conn is not None
                         and not getattr(self._conn, "closed", True),
            "last_statement_ok": self._last_statement_ok,
            "pending": self.pending(),
            "dropped": self.dropped,
            "dead_letter": self.dead_letters(),
            # A mirror that has stopped dialling is not a mirror that is fine.
            "failed_connects": self.failed_connects,
            "retry_in_s": max(0.0, self._retry_at - self.clock()),
            "last_write_at": self.last_write_at,
            "last_write_age_s": self._last_write_age_s(),
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
            "copied": self.copied,
            "rejected": self.rejected,
            "resent": self.resent,
            "behind": dict(self.backlog),
            "behind_rows": sum(n for t, n in self.backlog.items()
                               if t not in unkeyed_behind),
            "behind_unkeyed": unkeyed_behind,
            "behind_unkeyed_rows": sum(unkeyed_behind.values()),
            # Said rather than hidden: a partial copy that looks complete is the
            # failure this whole module is being fixed for.
            "dropped_columns": dict(self.dropped_columns),
            "unkeyed": dict(self.unkeyed),
            "stalled": dict(self.stalled),
            "keys": dict(self.keys_used),
            "tables": [spec.table for spec in LEDGER_TABLES],
            "stage_budget_s": self.stage_budget_s,
            "stage_overruns": self.stage_overruns,
        }
