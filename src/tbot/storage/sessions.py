"""Writing ``market_session``, which nothing was writing.

Measured on the operator's live ledger on 2026-09-19: **0 rows**, against 6,058
in ``chain_summary``, which has a writer. The table has been in ``schema.sql``
since the first commit. This is the same failure the repository already has a
rule for — a component built, tested and never called is not a feature —
applied to a table instead of to a module.

**What this table is, and the one thing it is not.**

Every row is copied from the exchange calendar. It states that the NYSE opened
at ``open_ts``, closed at ``close_ts``, and that the session held
``expected_bars`` five-minute bars. That is a fact about the *exchange*. It is
true for a date before this project existed and it is true for a date next
year, and it carries **no claim whatsoever that this bot was running, polled
anything, saw a quote, or placed an order on that day**.

The distinction is worth this much prose because the next reader will assume
otherwise, and the assumption fails in one specific direction: joining this
table to anything in order to conclude "the bot was up on 247 days" would count
days the process was not installed. What the bot *observed* lives in
``chain_summary``; what it *did* lives in ``order_events`` and ``fill``. Each of
those is written only when the thing happened.

So the distinction is enforced structurally rather than by this docstring
alone. :func:`record_exchange_session` takes a connection and a date and
nothing else — there is no parameter through which an observation of the bot
could enter, the way the model schemas have no field in which a price can be
expressed — and ``test_market_session_is_the_exchange_not_the_bot`` asserts
both the signature and that the row written is byte-identical on a store where
the bot has done nothing and on one full of its activity.

The write is idempotent on ``trading_date``, the natural key the schema
declares, and a re-record of an unchanged session does not even restamp
``recorded_at``: the date is Eastern, so a cycle at 21:34 Eastern does not file
tomorrow's session.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3

from tbot.market_calendar import ET, expected_bar_count, session_for
from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = ["ExchangeSession", "record_exchange_session", "recorded_session"]

_SQL = """INSERT INTO market_session
     (trading_date, open_ts, close_ts, is_early_close, expected_bars,
      recorded_at)
   VALUES (?,?,?,?,?,?)
   ON CONFLICT(trading_date) DO UPDATE SET
     open_ts=excluded.open_ts, close_ts=excluded.close_ts,
     is_early_close=excluded.is_early_close,
     expected_bars=excluded.expected_bars,
     recorded_at=excluded.recorded_at"""


class ExchangeSession:
    """One recorded row, read back.

    A namespace rather than a dataclass because it exists to carry the warning
    in :attr:`is_evidence_the_bot_ran`, which is the whole point of the type.
    """

    __slots__ = ("close", "expected_bars", "is_early_close", "open",
                 "recorded_at", "trading_date")

    def __init__(self, trading_date: dt.date, open: dt.datetime,
                 close: dt.datetime, is_early_close: bool,
                 expected_bars: int, recorded_at: str):
        self.trading_date = trading_date
        self.open = open
        self.close = close
        self.is_early_close = is_early_close
        self.expected_bars = expected_bars
        self.recorded_at = recorded_at

    @property
    def is_evidence_the_bot_ran(self) -> bool:
        """Always ``False``. Named so the assumption has to be typed out.

        A reader reaching for this row to decide whether the bot was up that
        day is asking the wrong table, and the answer it would infer — "a row
        exists, so we were running" — is wrong for every historical date the
        calendar can produce.
        """
        return False

    def describe(self) -> str:
        """The row in words, with the hours in the zone the label claims.

        `open` and `close` come back from SQLite as they were stored, which is
        UTC. Formatting them directly under an " ET" label printed
        "13:30-20:00 ET" for a session that ran 09:30-16:00 -- a false label on
        the one table whose entire purpose is to say what the exchange did.

        This repository's first rule: "The market's date is Eastern, never UTC.
        At 21:34 Eastern the UTC date is already tomorrow." The same applies to
        its hours.
        """
        early = " (early close)" if self.is_early_close else ""
        opened = self.open.astimezone(ET) if self.open.tzinfo else self.open
        closed = self.close.astimezone(ET) if self.close.tzinfo else self.close
        return (f"{self.trading_date}: the exchange traded "
                f"{opened:%H:%M}-{closed:%H:%M} ET{early}, "
                f"{self.expected_bars} five-minute bars")


def record_exchange_session(conn: sqlite3.Connection, day: dt.date) -> bool:
    """Record what the **exchange** did on ``day``. Never what the bot did.

    ``day`` is an Eastern trading date — the caller gets it from
    ``tbot.compute.timeto.market_date``, never from a UTC ``date()``.

    Returns ``True`` when the store holds the session afterwards, including the
    case where it already held it unchanged; ``False`` when the exchange was
    shut that day (there is no session to state, and a closed day is not a
    failure) or when the write could not be made.

    Never raises. A failure to record the calendar must not stop a cycle
    trading.

    Deliberately takes two arguments and no more. There is no field here in
    which a fact about this bot could be recorded, which is how the boundary in
    the module docstring is kept by construction rather than by memory.
    """
    try:
        session = session_for(day)
        if session is None:
            return False
        bars = int(expected_bar_count(day))
        # ISO8601 UTC, as the column declares, and aware at every step: the
        # calendar hands back Eastern-aware bounds and a fixed offset would be
        # wrong twice a year.
        row = (
            day.isoformat(),
            session.open.astimezone(dt.UTC).isoformat(),
            session.close.astimezone(dt.UTC).isoformat(),
            int(session.is_early_close),
            bars,
            utcnow_iso(),
        )
    except Exception as exc:                          # never reaches the cycle
        log.warning("exchange session not derivable for %s: %s: %s",
                    day, type(exc).__name__, exc)
        return False

    try:
        with write_lock():
            # Compared in Python, never as TEXT in SQL. Two ISO strings that
            # order correctly as text is a coincidence of one writer's format,
            # and this repository has been bitten by relying on it three times.
            # An unchanged session is therefore left completely alone, so
            # `recorded_at` goes on meaning "when this schedule was recorded"
            # instead of decaying into "the last cycle that ran".
            existing = _read(conn, day)
            if existing is not None and (
                    existing.open == session.open
                    and existing.close == session.close
                    and existing.is_early_close == bool(session.is_early_close)
                    and existing.expected_bars == bars):
                return True
            conn.execute(_SQL, row)
        return True
    except Exception as exc:
        log.warning("exchange session write failed for %s: %s: %s",
                    day, type(exc).__name__, exc)
        return False


def _read(conn: sqlite3.Connection, day: dt.date) -> ExchangeSession | None:
    sql = ("SELECT trading_date, open_ts, close_ts, is_early_close, "
           "expected_bars, recorded_at FROM market_session "
           "WHERE trading_date = ?")
    got = conn.execute(sql, (day.isoformat(),)).fetchone()
    if got is None:
        return None
    # Indexed by position, not by name: this is also called on connections
    # `connect` did not open -- an archived ledger, a test's bare
    # `sqlite3.connect` -- where a row is a plain tuple and `r["open_ts"]`
    # raises TypeError rather than sqlite3.Error, so the caller's guard would
    # not catch it. `has_column` already takes this precaution for the same
    # reason.
    return ExchangeSession(
        trading_date=dt.date.fromisoformat(str(got[0])),
        open=dt.datetime.fromisoformat(str(got[1])),
        close=dt.datetime.fromisoformat(str(got[2])),
        is_early_close=bool(got[3]),
        expected_bars=int(got[4]),
        recorded_at=str(got[5]),
    )


def recorded_session(conn: sqlite3.Connection,
                     day: dt.date) -> ExchangeSession | None:
    """The recorded exchange session for ``day``, or ``None``.

    ``None`` means *this store has not recorded that date* — the exchange was
    shut, or the bot had not run by then. It is **not** evidence either way
    about what the bot observed; see the module docstring.

    Never raises: an unreadable or unmigrated store answers ``None`` rather
    than taking down whatever was displaying it.
    """
    try:
        with write_lock():
            return _read(conn, day)
    except Exception as exc:
        log.debug("recorded session unreadable for %s: %s: %s",
                  day, type(exc).__name__, exc)
        return None
