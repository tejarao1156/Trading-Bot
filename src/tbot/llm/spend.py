"""What the model layer has spent, on disk, summed from rows.

``llm.sqlite3`` is the model layer's own file. It is deliberately not the trading
ledger: a second writer on the trading ledger would be a second path to stalling
the bot's checkpoints, and model cost is an operating cost that must never reach
the books (friction, capital, P&L, the kill switch).

Eight rules, each one from a reproduced mistake:

* **Integers only.** Money is integer micro-dollars and tokens are integer
  counts. A call is 282 micro-dollars; ten thousand of them sum to exactly
  2,820,000, which a float column does not promise.
* **Totals are SUMs over rows, never counters.** A restart cannot refill a
  budget, because nothing holds the budget except the rows.
* **Reserve before send, atomically.** ``reserve`` runs under a thread lock *and*
  ``BEGIN IMMEDIATE``: the lock serialises the four pool threads sharing this
  connection, the transaction serialises a second process. Either alone is a
  spender too wide (the pattern, and the bug that taught it, is
  ``data/databento.py``).
* **A reservation counts at its reservation.** ``RESERVED`` and ``UNKNOWN`` are
  booked at what was reserved; ``SETTLED`` at what was settled; ``REFUSED`` and
  ``RELEASED`` at zero. A request that timed out after it left is still billed
  by the provider, so it stays booked.
* **Unknown is not zero.** A reply with no readable usage block is settled *at
  its reservation* with ``usage_missing`` set and the provider's own figure left
  NULL. It is never booked at nothing.
* **No prompt is ever stored.** A prompt is a sha256 and a character count, a
  reply likewise. A prompt in the spend row would put the model's inputs in a
  file the dashboard reads.
* **A bad file is a refusal, not a crash.** An unreadable, corrupt, locked or
  mid-session-replaced file gives a ledger that refuses everything with
  ``LEDGER_UNAVAILABLE``, and the process still boots.
* **A read never writes.** ``read_day_totals`` opens the file read-only and
  returns ``None`` for anything it cannot establish.

The date of every row is the Eastern *market* date of the instant the request
was sent (``ticket.market_date``), so a reply landing after the close is booked
once, under the day it belongs to.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
import os
import sqlite3
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from tbot.compute.timeto import market_date as market_date_of
from tbot.llm import hours
from tbot.llm.budget import Plan, read_plan, write_plan

__all__ = [
    "SPEND_REFUSALS",
    "DayTotals",
    "EstimateRatio",
    "Limits",
    "LlmDbError",
    "ModelDayTotals",
    "Reservation",
    "ReserveResult",
    "SettleResult",
    "Settlement",
    "SpendLedger",
    "estimate_ratio",
    "open_llm_db",
    "open_llm_db_readonly",
    "read_day_totals",
    "sweep_orphans",
]

log = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 200
"""A reader, the dashboard or a second process may make a writer wait this long
and no longer. Longer would let the model layer stall whatever shares the file."""

SPEND_REFUSALS = frozenset({
    "ALREADY_ASKED", "ATTEMPTS_EXHAUSTED", "USE_CAP", "HOURLY_CAP", "DAY_CALLS",
    "DAY_TOKENS", "DAY_USD", "MONTH_USD", "LEDGER_UNAVAILABLE", "LEDGER_BUSY",
    "NO_CALL_KEY",
})
"""Every reason :meth:`SpendLedger.reserve` can give. Each is the name of a
``tbot.llm.gate.Refusal`` member, and a test checks that they all are: this module
cannot import the gate (the gate imports this), so the link is a name."""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_budget_day (
    market_date TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    session_open_utc TEXT,
    session_close_utc TEXT,
    window_end_utc TEXT,
    margin_min REAL,
    caps_json TEXT NOT NULL,
    held_usd_micro INTEGER NOT NULL,
    held_tokens INTEGER NOT NULL,
    held_calls INTEGER NOT NULL,
    ceilings_json TEXT NOT NULL,
    prices_json TEXT NOT NULL,
    plan_version INTEGER NOT NULL,
    written_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_call (
    call_key TEXT PRIMARY KEY,
    market_date TEXT NOT NULL,
    model_id TEXT NOT NULL,
    route TEXT NOT NULL,
    use TEXT NOT NULL,
    prompt_version TEXT NOT NULL DEFAULT '',
    attempt INTEGER NOT NULL DEFAULT 1,
    requested_at_utc TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN
        ('RESERVED','SETTLED','RELEASED','REFUSED','UNKNOWN')),
    reserved_micro_usd INTEGER NOT NULL DEFAULT 0,
    reserved_tokens INTEGER NOT NULL DEFAULT 0,
    settled_micro_usd INTEGER,
    reported_micro_usd INTEGER,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    reasoning_tokens INTEGER,
    cached_tokens INTEGER,
    usage_missing INTEGER NOT NULL DEFAULT 0,
    over_reservation INTEGER NOT NULL DEFAULT 0,
    est_prompt_tokens INTEGER,
    finish_reason TEXT,
    http_status INTEGER,
    outcome TEXT,
    refusal TEXT,
    served_model TEXT,
    served_provider TEXT,
    latency_ms INTEGER,
    reasoning TEXT,
    temperature REAL,
    max_tokens INTEGER,
    rate_in_micro INTEGER,
    rate_out_micro INTEGER,
    prompt_sha256 TEXT,
    prompt_chars INTEGER,
    reply_sha256 TEXT,
    reply_chars INTEGER,
    late INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS llm_call_day ON llm_call (market_date, model_id, use, state);
CREATE INDEX IF NOT EXISTS llm_call_time ON llm_call (model_id, use, requested_at_utc);
CREATE TABLE IF NOT EXISTS llm_gate_state (
    scope TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    market_date TEXT NOT NULL,
    state TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    until_utc TEXT,
    written_at_utc TEXT NOT NULL,
    PRIMARY KEY (scope, scope_key, market_date, state)
);
CREATE TABLE IF NOT EXISTS llm_refusal_tally (
    market_date TEXT NOT NULL,
    model_id TEXT NOT NULL,
    use TEXT NOT NULL,
    reason TEXT NOT NULL,
    n INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (market_date, model_id, use, reason)
);
"""


class LlmDbError(RuntimeError):
    """The model layer's file could not be opened as a safe WAL database."""


def _expected_columns() -> dict[str, frozenset[str]]:
    """Table -> column names, read from the schema itself so the two cannot drift."""
    probe = sqlite3.connect(":memory:")
    try:
        probe.executescript(_SCHEMA)
        tables = [r[0] for r in probe.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: frozenset(r[1] for r in probe.execute(f"PRAGMA table_info({t})"))
                for t in tables}
    finally:
        probe.close()


REQUIRED_COLUMNS = _expected_columns()


def _check_columns(conn: sqlite3.Connection) -> None:
    """The tables and columns this module reads must exist. A version number is
    not checked: an additive migration passes, a missing or renamed column fails."""
    for table, wanted in REQUIRED_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        missing = sorted(wanted - have)
        if missing:
            raise LlmDbError(f"{table} is missing columns {missing}")


def open_llm_db(path: str | Path) -> sqlite3.Connection:
    """THE opener for the model layer's file. Every writer uses it.

    WAL, a 200 ms busy timeout, usable from any thread (callers serialise), the
    file created ``0600``, and a file that cannot be put in WAL mode refused: in a
    rollback-journal file a reader holding a read transaction blocks the gate's
    reservation, and the dashboard polls.
    """
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_RDWR | os.O_CREAT, 0o600)
        os.close(fd)
        os.chmod(target, 0o600)
    except OSError as exc:
        raise LlmDbError(f"cannot create {target}: {exc}") from exc
    try:
        conn = sqlite3.connect(str(target), isolation_level=None,
                               check_same_thread=False,
                               timeout=BUSY_TIMEOUT_MS / 1000)
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            conn.close()
            raise LlmDbError(f"{target} is in journal mode {mode!r}, not wal")
        conn.executescript(_SCHEMA)
        _check_columns(conn)
    except sqlite3.Error as exc:
        raise LlmDbError(f"{target} is not a usable database: {exc}") from exc
    return conn


def open_llm_db_readonly(path: str | Path) -> sqlite3.Connection:
    """A read-only connection. The path goes through ``Path.as_uri()``: a ``#`` or
    ``?`` in a directory name once truncated a hand-built URI and opened a
    different, empty file (``option_book_replay.py``)."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, isolation_level=None,
                           check_same_thread=False, timeout=BUSY_TIMEOUT_MS / 1000)
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA query_only=ON")
    return conn


# ------------------------------------------------------------------- inputs
@dataclass(frozen=True, slots=True)
class Reservation:
    """Everything a row records at the moment a request is reserved."""

    call_key: str
    market_date: str
    model_id: str
    route: str
    use: str
    prompt_version: str
    attempt: int
    requested_at: dt.datetime
    reserved_micro_usd: int
    reserved_tokens: int
    est_prompt_tokens: int
    rate_in_micro: int
    rate_out_micro: int
    reasoning: str
    temperature: float | None
    max_tokens: int | None
    prompt_sha256: str
    prompt_chars: int


@dataclass(frozen=True, slots=True)
class Limits:
    """The caps one reservation is checked against, already reduced to
    ``min(plan row, config now)`` by the gate."""

    use_cap: int
    max_attempts: int
    day_calls: int
    day_tokens: int
    day_usd_micro: int
    month_usd_micro: int
    month_dates: tuple[str, ...]
    hour_cap: int | None = None
    first30_cap: int | None = None
    session_open: dt.datetime | None = None


@dataclass(frozen=True, slots=True)
class ReserveResult:
    ok: bool
    refusal: str | None = None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Settlement:
    """What came back. ``disposition`` is SETTLED, RELEASED or UNKNOWN."""

    disposition: str
    http_status: int | None = None
    outcome: str = ""
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    cached_tokens: int | None = None
    reported_micro_usd: int | None = None
    served_model: str | None = None
    served_provider: str | None = None
    latency_ms: int | None = None
    reply_sha256: str | None = None
    reply_chars: int | None = None
    late: bool = False


@dataclass(frozen=True, slots=True)
class SettleResult:
    applied: bool
    settled_micro_usd: int | None = None
    usage_missing: bool = False
    over_reservation: bool = False
    price_drift: bool = False


# -------------------------------------------------------------------- counts
_COUNTED = "('RESERVED','SETTLED','UNKNOWN')"
_USD = ("CASE state WHEN 'SETTLED' THEN COALESCE(settled_micro_usd, reserved_micro_usd) "
        "WHEN 'RESERVED' THEN reserved_micro_usd WHEN 'UNKNOWN' THEN reserved_micro_usd "
        "ELSE 0 END")
_TOKENS = ("CASE state WHEN 'SETTLED' THEN CASE WHEN usage_missing = 1 "
           "OR prompt_tokens IS NULL THEN reserved_tokens ELSE prompt_tokens "
           "+ MAX(COALESCE(completion_tokens, 0), COALESCE(reasoning_tokens, 0)) END "
           "WHEN 'RESERVED' THEN reserved_tokens WHEN 'UNKNOWN' THEN reserved_tokens "
           "ELSE 0 END")

_INSERT_COLUMNS = (
    "call_key, market_date, model_id, route, use, prompt_version, attempt, "
    "requested_at_utc, state, reserved_micro_usd, reserved_tokens, est_prompt_tokens, "
    "rate_in_micro, rate_out_micro, reasoning, temperature, max_tokens, "
    "prompt_sha256, prompt_chars, refusal")


def _ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


def computed_micro(prompt: int, completion: int, reasoning: int,
                   rate_in: int, rate_out: int) -> int:
    """Whole micro-dollars for a usage block, rounded up, billing the larger of
    the completion and reasoning counts: a provider that reports reasoning tokens
    separately has billed them, and counting only ``completion_tokens`` booked a
    cheaper call than the one that happened."""
    return _ceil_div(prompt * rate_in + max(completion, reasoning) * rate_out, 1_000_000)


class SpendLedger:
    """The model layer's spend, reservations and pauses, in ``llm.sqlite3``."""

    def __init__(self, path: str | Path, *, timeout_s: float = 30.0) -> None:
        self.path = Path(path)
        self.timeout_s = timeout_s
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._ident: tuple[int, int] | None = None
        self._reason: str | None = None
        self._poisoned_on: str | None = None
        try:
            self._conn = open_llm_db(self.path)
            self._ident = self._stat()
            sweep_orphans(self._conn, hours.wall_now(), timeout_s=timeout_s)
        except Exception as exc:
            self._fail(f"{type(exc).__name__}: {exc}")

    @classmethod
    def unavailable(cls, reason: str) -> SpendLedger:
        """A ledger that refuses everything with ``LEDGER_UNAVAILABLE``."""
        ledger = cls.__new__(cls)
        ledger.path = Path(os.devnull)
        ledger.timeout_s = 30.0
        ledger._lock = threading.RLock()
        ledger._conn = None
        ledger._ident = None
        ledger._reason = reason or "unavailable"
        ledger._poisoned_on = None
        return ledger

    # -------------------------------------------------------------- health
    def _stat(self) -> tuple[int, int]:
        st = os.stat(self.path)
        return (st.st_ino, st.st_dev)

    def _fail(self, reason: str) -> None:
        log.error("model spend ledger unavailable (%s); every model call is refused "
                  "until it is repaired", reason)
        self._reason = reason
        if self._conn is not None:
            with contextlib.suppress(sqlite3.Error):
                self._conn.close()
            self._conn = None

    @property
    def unavailable_reason(self) -> str | None:
        return self._reason

    def _availability(self, now: dt.datetime) -> str | None:
        """Why the file cannot be used right now, or ``None``. Caller holds the lock.

        A file replaced mid-session (a different inode or device from the one this
        process opened) is refused for the rest of that market date: the new file
        has none of today's rows, so counting against it would refill the budget.
        """
        if self._reason is not None:
            return self._reason
        today = market_date_of(now).isoformat()
        if self._poisoned_on is not None:
            if self._poisoned_on == today:
                return f"the file was replaced during {today}"
            self._reopen()
            return self._reason
        try:
            if self._stat() != self._ident:
                self._poisoned_on = today
                log.error("model spend ledger %s was replaced during the session; "
                          "refusing every call until the next market date", self.path)
                return f"the file was replaced during {today}"
        except OSError as exc:
            self._poisoned_on = today
            return f"the file is gone: {exc}"
        return None

    def _reopen(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
            self._conn = open_llm_db(self.path)
            self._ident = self._stat()
            self._poisoned_on = None
        except Exception as exc:
            self._fail(f"{type(exc).__name__}: {exc}")

    @contextmanager
    def locked(self) -> Iterator[sqlite3.Connection]:
        """The connection, under the ledger's lock, for the plan writer and reader."""
        with self._lock:
            problem = self._availability(hours.wall_now())
            if problem is not None or self._conn is None:
                raise LlmDbError(problem or "unavailable")
            yield self._conn

    def read_plan(self, day: dt.date) -> Plan | None:
        """The plan row for ``day``; ``None`` when there is no row.

        Raises :class:`LlmDbError` when the file cannot be used. "Absent" and
        "unreadable" are different answers: an unreadable plan must not look like
        a day nobody planned, and the gate maps the raise to ``LEDGER_UNAVAILABLE``.
        """
        with self.locked() as conn:
            try:
                return read_plan(conn, day)
            except sqlite3.Error as exc:
                self._fail(f"{type(exc).__name__}: {exc}")
                raise LlmDbError(str(exc)) from exc

    def write_plan(self, plan: Plan, *, now: dt.datetime | None = None,
                   clock: Callable[[], dt.datetime] | None = None) -> bool:
        """Write ``plan`` once. ``False`` if a row already exists for its date."""
        with self.locked() as conn:
            return write_plan(conn, plan, now=now, clock=clock)

    # ------------------------------------------------------------- reserve
    def reserve(self, r: Reservation, limits: Limits) -> ReserveResult:
        """Reserve ``r`` if every cap allows, writing the row in the same transaction."""
        with self._lock:
            problem = self._availability(r.requested_at)
            if problem is not None or self._conn is None:
                return ReserveResult(False, "LEDGER_UNAVAILABLE", problem or "")
            conn = self._conn
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                return ReserveResult(False, "LEDGER_BUSY", str(exc))
            except sqlite3.Error as exc:
                self._fail(f"{type(exc).__name__}: {exc}")
                return ReserveResult(False, "LEDGER_UNAVAILABLE", str(exc))
            try:
                result = self._decide(conn, r, limits)
                if result.ok:
                    conn.execute(
                        f"INSERT OR REPLACE INTO llm_call ({_INSERT_COLUMNS}) "
                        "VALUES (?,?,?,?,?,?,?,?, 'RESERVED', ?,?,?,?,?,?,?,?,?,?, NULL)",
                        (r.call_key, r.market_date, r.model_id, r.route, r.use,
                         r.prompt_version, r.attempt, hours.iso_utc(r.requested_at),
                         r.reserved_micro_usd, r.reserved_tokens, r.est_prompt_tokens,
                         r.rate_in_micro, r.rate_out_micro, r.reasoning, r.temperature,
                         r.max_tokens, r.prompt_sha256, r.prompt_chars))
                conn.execute("COMMIT")
                return result
            except sqlite3.OperationalError as exc:
                self._rollback(conn)
                return ReserveResult(False, "LEDGER_BUSY", str(exc))
            except sqlite3.Error as exc:
                self._rollback(conn)
                self._fail(f"{type(exc).__name__}: {exc}")
                return ReserveResult(False, "LEDGER_UNAVAILABLE", str(exc))
            except BaseException:
                self._rollback(conn)
                raise

    @staticmethod
    def _rollback(conn: sqlite3.Connection) -> None:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")

    def _decide(self, conn: sqlite3.Connection, r: Reservation,
                limits: Limits) -> ReserveResult:
        """Every cap, in the order a caller can act on. Runs inside the transaction."""
        if not r.call_key:
            return ReserveResult(False, "NO_CALL_KEY", "the caller supplied no call key")
        row = conn.execute("SELECT state FROM llm_call WHERE call_key=?",
                           (r.call_key,)).fetchone()
        if row is not None and row[0] in ("RESERVED", "SETTLED", "UNKNOWN"):
            return ReserveResult(False, "ALREADY_ASKED",
                                 f"{r.call_key} is {row[0]}; it is never sent twice")
        if r.attempt > limits.max_attempts:
            return ReserveResult(False, "ATTEMPTS_EXHAUSTED",
                                 f"attempt {r.attempt} of {limits.max_attempts}")

        where = f"market_date=? AND model_id=? AND state IN {_COUNTED}"
        base = (r.market_date, r.model_id)
        used = conn.execute(f"SELECT COUNT(*) FROM llm_call WHERE {where} AND use=?",
                            (*base, r.use)).fetchone()[0]
        if used >= limits.use_cap:
            return ReserveResult(False, "USE_CAP", f"{used} of {limits.use_cap} {r.use}")

        if limits.hour_cap is not None:
            since = hours.iso_utc(r.requested_at - dt.timedelta(minutes=60))
            n = conn.execute(
                f"SELECT COUNT(*) FROM llm_call WHERE {where} AND use=? "
                "AND requested_at_utc > ?", (*base, r.use, since)).fetchone()[0]
            if n >= limits.hour_cap:
                return ReserveResult(False, "HOURLY_CAP",
                                     f"{n} of {limits.hour_cap} in the last 60 minutes")
        if (limits.first30_cap is not None and limits.session_open is not None
                and r.requested_at < limits.session_open + dt.timedelta(minutes=30)):
            n = conn.execute(
                f"SELECT COUNT(*) FROM llm_call WHERE {where} AND use=? "
                "AND requested_at_utc >= ?",
                (*base, r.use, hours.iso_utc(limits.session_open))).fetchone()[0]
            if n >= limits.first30_cap:
                return ReserveResult(False, "HOURLY_CAP",
                                     f"{n} of {limits.first30_cap} in the first 30 minutes")

        calls, tokens = conn.execute(
            f"SELECT COUNT(*), COALESCE(SUM({_TOKENS}), 0) FROM llm_call WHERE {where}",
            base).fetchone()
        if calls + 1 > limits.day_calls:
            return ReserveResult(False, "DAY_CALLS", f"{calls} of {limits.day_calls}")
        if tokens + r.reserved_tokens > limits.day_tokens:
            return ReserveResult(False, "DAY_TOKENS",
                                 f"{tokens} + {r.reserved_tokens} over {limits.day_tokens}")
        # Dollars are COMBINED across both models: asking both the same subject
        # must not trip a ceiling that was sized for one.
        day_usd = conn.execute(
            f"SELECT COALESCE(SUM({_USD}), 0) FROM llm_call "
            f"WHERE market_date=? AND state IN {_COUNTED}", (r.market_date,)).fetchone()[0]
        if day_usd + r.reserved_micro_usd > limits.day_usd_micro:
            return ReserveResult(False, "DAY_USD",
                                 f"{day_usd} + {r.reserved_micro_usd} over "
                                 f"{limits.day_usd_micro} micro-dollars")
        marks = ",".join("?" * len(limits.month_dates)) or "''"
        month_usd = conn.execute(
            f"SELECT COALESCE(SUM({_USD}), 0) FROM llm_call WHERE market_date IN ({marks}) "
            f"AND state IN {_COUNTED}", limits.month_dates).fetchone()[0]
        if month_usd + r.reserved_micro_usd > limits.month_usd_micro:
            return ReserveResult(False, "MONTH_USD",
                                 f"{month_usd} + {r.reserved_micro_usd} over "
                                 f"{limits.month_usd_micro} micro-dollars")
        return ReserveResult(True)

    # --------------------------------------------------- refusals and states
    def record_refusal(self, *, call_key: str, market_date: str, model_id: str, route: str,
                       use: str, prompt_version: str, attempt: int, reason: str,
                       at: dt.datetime) -> None:
        """Count a refusal, and write a REFUSED row unless a live row owns the key.

        Never raises: a refusal that cannot be recorded is still a refusal.
        """
        with self._lock:
            if self._conn is None or self._availability(at) is not None:
                return
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    self._conn.execute(
                        "INSERT INTO llm_refusal_tally (market_date, model_id, use, reason, n)"
                        " VALUES (?,?,?,?,1) ON CONFLICT(market_date, model_id, use, reason)"
                        " DO UPDATE SET n = n + 1",
                        (market_date, model_id, use, reason))
                    if call_key:
                        self._conn.execute(
                            "INSERT INTO llm_call (call_key, market_date, model_id, route, use,"
                            " prompt_version, attempt, requested_at_utc, state, refusal)"
                            " VALUES (?,?,?,?,?,?,?,?, 'REFUSED', ?)"
                            " ON CONFLICT(call_key) DO UPDATE SET refusal=excluded.refusal,"
                            " requested_at_utc=excluded.requested_at_utc, state='REFUSED'"
                            " WHERE llm_call.state IN ('REFUSED','RELEASED')",
                            (call_key, market_date, model_id, route, use, prompt_version,
                             attempt, hours.iso_utc(at), reason[:64]))
                    self._conn.execute("COMMIT")
                except BaseException:
                    self._rollback(self._conn)
                    raise
            except sqlite3.Error as exc:
                log.warning("could not record a model refusal (%s): %s", reason, exc)

    def set_state(self, scope: str, scope_key: str, market_date: str, state: str,
                  reason: str, until: dt.datetime | None = None) -> bool:
        """Pause an account, a model or a route. Replaces the same pause; never raises."""
        with self._lock:
            if self._conn is None or self._availability(hours.wall_now()) is not None:
                return False
            try:
                self._conn.execute(
                    "INSERT OR REPLACE INTO llm_gate_state (scope, scope_key, market_date,"
                    " state, reason, until_utc, written_at_utc) VALUES (?,?,?,?,?,?,?)",
                    (scope, scope_key, market_date, state, reason[:200],
                     hours.iso_utc(until) if until else None,
                     hours.iso_utc(hours.wall_now())))
                return True
            except sqlite3.Error as exc:
                log.warning("could not record a model pause (%s %s): %s", scope, state, exc)
                return False

    def active_states(self, market_date: str, now: dt.datetime
                      ) -> list[tuple[str, str, str, str]] | None:
        """``(scope, scope_key, state, reason)`` for every pause in force, or ``None``
        when the file cannot be read: an unreadable pause table is not "no pauses"."""
        with self._lock:
            if self._conn is None or self._availability(now) is not None:
                return None
            try:
                rows = self._conn.execute(
                    "SELECT scope, scope_key, state, reason FROM llm_gate_state "
                    "WHERE market_date=? AND (until_utc IS NULL OR until_utc > ?)",
                    (market_date, hours.iso_utc(now))).fetchall()
            except sqlite3.Error:
                return None
            return [(r[0], r[1], r[2], r[3]) for r in rows]

    # -------------------------------------------------------- settle, release
    def settle(self, call_key: str, s: Settlement) -> SettleResult:
        """Close a reservation. Idempotent: a row already SETTLED or RELEASED is untouched.

        SETTLED books ``max(computed, reported)`` so reasoning tokens and a dearer
        provider are never under-booked; a missing or garbled usage block books the
        reservation itself. UNKNOWN leaves the row RESERVED at its reservation.
        RELEASED zeroes it (the request was refused by the provider before
        generation).
        """
        with self._lock:
            if self._conn is None or self._reason is not None:
                return SettleResult(False)
            try:
                return self._settle_locked(self._conn, call_key, s)
            except sqlite3.Error as exc:
                log.error("could not settle model call %s: %s", call_key, exc)
                return SettleResult(False)

    def _settle_locked(self, conn: sqlite3.Connection, call_key: str,
                       s: Settlement) -> SettleResult:
        row = conn.execute(
            "SELECT state, reserved_micro_usd, rate_in_micro, rate_out_micro "
            "FROM llm_call WHERE call_key=?", (call_key,)).fetchone()
        if row is None or row[0] not in ("RESERVED", "UNKNOWN"):
            return SettleResult(False)
        reserved, rate_in, rate_out = row[1], row[2] or 0, row[3] or 0
        common = {
            "http_status": s.http_status, "outcome": (s.outcome or "")[:64],
            "finish_reason": s.finish_reason, "served_model": s.served_model,
            "served_provider": s.served_provider, "latency_ms": s.latency_ms,
            "reply_sha256": s.reply_sha256, "reply_chars": s.reply_chars,
            "late": 1 if s.late else 0,
        }
        if s.disposition == "RELEASED":
            self._update(conn, call_key, {**common, "state": "RELEASED"}, ("RESERVED",))
            return SettleResult(True, 0)
        if s.disposition == "UNKNOWN":
            # The request left and what happened is not known (a read timeout, a
            # 5xx, a broken connection). The row STAYS RESERVED, counted at its
            # reservation, so that a late reply can still settle it; only the
            # boot sweep turns it into UNKNOWN. What is known about the attempt
            # is recorded beside it.
            self._update(conn, call_key, common, ("RESERVED",))
            return SettleResult(True, reserved)

        def usable(v: int | None) -> bool:
            return isinstance(v, int) and not isinstance(v, bool) and v >= 0

        reasoning = s.reasoning_tokens if usable(s.reasoning_tokens) else 0
        present = usable(s.prompt_tokens) and usable(s.completion_tokens)
        reported = s.reported_micro_usd if usable(s.reported_micro_usd) else None
        if not present:
            settled, missing, drift = reserved, 1, False
            reported_to_store = None
        else:
            computed = computed_micro(s.prompt_tokens, s.completion_tokens, reasoning,
                                      rate_in, rate_out)
            settled = max(computed, reported) if reported is not None else computed
            missing = 0
            drift = reported is not None and reported > computed + max(1, computed * 5 // 100)
            reported_to_store = reported
        over = settled > reserved
        fields = {
            **common, "state": "SETTLED", "settled_micro_usd": settled,
            "reported_micro_usd": reported_to_store,
            "prompt_tokens": s.prompt_tokens if present else None,
            "completion_tokens": s.completion_tokens if present else None,
            "reasoning_tokens": reasoning if present else None,
            "cached_tokens": s.cached_tokens if usable(s.cached_tokens) else None,
            "usage_missing": missing, "over_reservation": 1 if over else 0,
        }
        self._update(conn, call_key, fields, ("RESERVED", "UNKNOWN"))
        return SettleResult(True, settled, bool(missing), over, drift)

    @staticmethod
    def _update(conn: sqlite3.Connection, call_key: str, fields: Mapping[str, object],
                from_states: Sequence[str]) -> None:
        names = list(fields)
        marks = ",".join("?" * len(from_states))
        conn.execute(
            f"UPDATE llm_call SET {', '.join(f'{n}=?' for n in names)} "
            f"WHERE call_key=? AND state IN ({marks})",
            (*(fields[n] for n in names), call_key, *from_states))

    def release(self, call_key: str, outcome: str, *, late: bool = False) -> bool:
        """Release a RESERVED row at once. ``False`` if it was not RESERVED."""
        with self._lock:
            if self._conn is None or self._reason is not None:
                return False
            try:
                cur = self._conn.execute(
                    "UPDATE llm_call SET state='RELEASED', outcome=?, late=? "
                    "WHERE call_key=? AND state='RESERVED'",
                    (outcome[:64], 1 if late else 0, call_key))
                return cur.rowcount > 0
            except sqlite3.Error as exc:
                log.error("could not release model call %s: %s", call_key, exc)
                return False

    def sweep_orphans(self, now: dt.datetime | None = None) -> int:
        """RESERVED rows nobody can still be waiting for become UNKNOWN."""
        with self._lock:
            if self._conn is None or self._reason is not None:
                return 0
            return sweep_orphans(self._conn, now or hours.wall_now(),
                                 timeout_s=self.timeout_s)

    # ------------------------------------------------------------ statistics
    def latency_p50_ms(self, model_id: str, window: int = 30) -> tuple[int, int | None]:
        """``(n, median_ms)`` over the last ``window`` answered calls of one model.

        The median is ``None`` below the window: a percentile of five calls is not
        a finding (CLAUDE.md section 5), and pausing a model on it would be
        adapting below the floor.
        """
        with self._lock:
            if self._conn is None or self._reason is not None:
                return 0, None
            try:
                rows = [r[0] for r in self._conn.execute(
                    "SELECT latency_ms FROM llm_call WHERE model_id=? AND state='SETTLED' "
                    "AND http_status=200 AND latency_ms IS NOT NULL "
                    "ORDER BY requested_at_utc DESC LIMIT ?", (model_id, window))]
            except sqlite3.Error:
                return 0, None
        if len(rows) < window:
            return len(rows), None
        rows.sort()
        return len(rows), rows[len(rows) // 2]

    def estimate_ratio(self, model_id: str) -> EstimateRatio:
        with self._lock:
            if self._conn is None or self._reason is not None:
                return estimate_ratio(())
            try:
                pairs = [(r[0], r[1]) for r in self._conn.execute(
                    "SELECT est_prompt_tokens, prompt_tokens FROM llm_call WHERE model_id=? "
                    "AND state='SETTLED' AND usage_missing=0 AND est_prompt_tokens > 0 "
                    "AND prompt_tokens IS NOT NULL", (model_id,))]
            except sqlite3.Error:
                return estimate_ratio(())
        return estimate_ratio(pairs)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    self._conn.close()
                self._conn = None


def sweep_orphans(conn: sqlite3.Connection, now: dt.datetime, *,
                  timeout_s: float = 30.0) -> int:
    """Turn every RESERVED row nobody can be waiting for into UNKNOWN.

    A row is an orphan when it is older than twice the call timeout, or when it
    belongs to an earlier market date. UNKNOWN stays counted at its reservation
    and blocks a repeat, so a restart can neither refill the budget nor send the
    same question again. Nothing is ever re-sent.
    """
    cutoff = hours.iso_utc(now - dt.timedelta(seconds=2 * timeout_s))
    today = market_date_of(now).isoformat()
    cur = conn.execute(
        "UPDATE llm_call SET state='UNKNOWN', outcome=COALESCE(outcome, 'ORPHAN_SWEPT') "
        "WHERE state='RESERVED' AND (requested_at_utc < ? OR market_date < ?)",
        (cutoff, today))
    return cur.rowcount


# --------------------------------------------------------------- estimate ratio
ESTIMATE_RATIO_FLOOR = 30
ESTIMATE_RATIO_WARN = 1.3


@dataclass(frozen=True, slots=True)
class EstimateRatio:
    """Actual prompt tokens over estimated, as a report. Never an input to a cap."""

    n: int
    ratio: float | None
    warn: bool | None


def estimate_ratio(pairs: Sequence[tuple[int, int]]) -> EstimateRatio:
    """``sum(actual) / sum(estimated)`` over ``(estimated, actual)`` pairs.

    ``ratio`` and ``warn`` are ``None`` below 30 calls: a ratio of five is not a
    finding. Above 1.3 the estimate runs more than 30% low and the prompt cap is
    not the cap it claims to be.
    """
    n = len(pairs)
    if n < ESTIMATE_RATIO_FLOOR:
        return EstimateRatio(n, None, None)
    estimated = sum(e for e, _ in pairs)
    if estimated <= 0:
        return EstimateRatio(n, None, None)
    ratio = sum(a for _, a in pairs) / estimated
    return EstimateRatio(n, ratio, ratio > ESTIMATE_RATIO_WARN)


# ------------------------------------------------------------------- reading
@dataclass(frozen=True, slots=True)
class ModelDayTotals:
    model_id: str
    calls: int
    tokens: int
    usd_micro: int
    settled: int
    reserved: int
    unknown: int
    refused: int
    released: int
    unpriced: int
    """SETTLED calls whose usage block was unreadable, booked at their reservation.
    Shown as "at least $X (k unpriced)", never as an exact dollar figure."""


@dataclass(frozen=True, slots=True)
class DayTotals:
    market_date: str
    plan: Plan | None
    by_model: Mapping[str, ModelDayTotals]
    usd_micro: int
    refusals: Mapping[str, int]
    pauses: tuple[tuple[str, str, str, str], ...]


def read_day_totals(path: str | Path, market_date: dt.date | str) -> DayTotals | None:
    """One market date's spend, read-only. ``None`` for anything not established.

    Opens the file ``mode=ro`` and never writes: a dashboard read once inserted
    a quota row per poll, six of them on weekends. ``None`` means "could not
    read", which is different from a day with no rows (an empty ``by_model``).
    """
    day = market_date.isoformat() if isinstance(market_date, dt.date) else str(market_date)
    try:
        conn = open_llm_db_readonly(path)
    except (OSError, sqlite3.Error, ValueError):
        return None
    try:
        _check_columns(conn)
        plan = read_plan(conn, dt.date.fromisoformat(day))
        by_model: dict[str, ModelDayTotals] = {}
        for row in conn.execute(
                "SELECT model_id, "
                f"SUM(CASE WHEN state IN {_COUNTED} THEN 1 ELSE 0 END), "
                f"COALESCE(SUM({_TOKENS}), 0), COALESCE(SUM({_USD}), 0), "
                "SUM(state='SETTLED'), SUM(state='RESERVED'), SUM(state='UNKNOWN'), "
                "SUM(state='REFUSED'), SUM(state='RELEASED'), "
                "SUM(state='SETTLED' AND usage_missing=1) "
                "FROM llm_call WHERE market_date=? GROUP BY model_id", (day,)):
            by_model[row[0]] = ModelDayTotals(row[0], *(int(v or 0) for v in row[1:]))
        total = sum(m.usd_micro for m in by_model.values())
        refusals: dict[str, int] = {}
        for reason, n in conn.execute(
                "SELECT reason, SUM(n) FROM llm_refusal_tally WHERE market_date=? "
                "GROUP BY reason", (day,)):
            refusals[reason] = int(n)
        pauses = tuple((r[0], r[1], r[2], r[3]) for r in conn.execute(
            "SELECT scope, scope_key, state, reason FROM llm_gate_state "
            "WHERE market_date=? ORDER BY scope, scope_key, state", (day,)))
        return DayTotals(day, plan, by_model, total, refusals, pauses)
    except (sqlite3.Error, LlmDbError, ValueError):
        return None
    finally:
        conn.close()
