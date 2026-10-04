"""The capital ledger: money the operator adds, takes out, or moves back into trading.

Design: ``docs/audit/research/capital-ledger.md`` (and its red team). One
append-only table, ``capital_event``, in the SQLite ledger. Each row is one of
three kinds, recorded only outside the regular session by ``python -m
tbot.capital``:

* ``deposit``          cash +X, float +X
* ``withdrawal``       cash -X, float -X
* ``reserve_release``  reserve -X, float +X

The replay applies these beside the fills (``storage.trades.rebuild_portfolio``)
and the running bot picks a new row up on its next cycle
(``Application._apply_capital_events``), so replay and live cannot disagree: the
three kinds commute with fills under the sweep. None of them touches realised
P&L, the round trips, the win rate or the dollars a losing day is measured in.

What lives here, and why it is separate from ``risk.portfolio``: this module
owns the TABLE and the rules for which rows are acceptable -- all of them pure
functions of the row and the exchange calendar, so a replay and a live pickup
agree -- while ``risk.portfolio`` owns what an accepted row does to the book.

* **Amounts are exact integer cents**, parsed with ``decimal`` and refused (never
  rounded) when they carry a fraction of a cent, a sign, an exponent, ``nan`` or
  ``inf``.
* **The market's date is Eastern**, from the exchange calendar: the effective
  date of an event is the first session that opens after it was recorded. At
  21:34 Eastern on Thursday 1 October the UTC date is already Friday 2 October,
  and a UTC-dated computation would call the next session Monday 5 October.
* **Every timestamp is timezone-aware.** A naive stamp is an invalid row, not a
  UTC one.
* **The natural key is intent-derived**, not clock-derived where it can be: a
  retry of the same command on the same effective date finds its batch and
  writes nothing.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from tbot.market_calendar import ET, session_for
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "KINDS",
    "MAX_AMOUNT_CENTS",
    "VERBS",
    "AmountRefused",
    "CapitalEvent",
    "Judged",
    "RecordResult",
    "applied_of",
    "batch_key",
    "capital_basis_mismatch",
    "capital_timeline",
    "date_disagreement",
    "event_key",
    "format_cents",
    "in_regular_session",
    "insert_capital_events",
    "judge",
    "load_capital_events",
    "next_session_date",
    "parse_amount",
    "record_capital_events",
    "table_present",
    "why_invalid",
]

KINDS = ("deposit", "withdrawal", "reserve_release")
VERBS = ("add", "remove", "remove-float", "release")
"""How an operator command names itself in a batch key. ``remove`` writes up to
two rows (a release of what the reserve holds, then a withdrawal of the whole
amount); ``remove-float`` writes the withdrawal alone."""

MAX_AMOUNT_CENTS = 100_000_000
"""$1,000,000: the settings bound on ``capital`` (``config_table.BOUNDS``)."""

SOURCES = ("cli", "test")
"""Where a row came from. Never a user name: the column is mirrored to a third
party, and CLAUDE.md section 4 keeps identity out of everything that leaves."""

_SESSION_LOOKAHEAD_DAYS = 14
"""How far ahead :func:`next_session_date` looks. The longest closure in a
calendar year is a long weekend plus a holiday; two weeks is far beyond it."""

_MIN_UTC = dt.datetime.min.replace(tzinfo=dt.UTC)


class AmountRefused(ValueError):
    """An amount the command will not turn into cents. The message says why."""


def format_cents(cents: int) -> str:
    """``13582`` -> ``$135.82``. A hand-edited non-integer is shown as written, never raised."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        return f"<{cents!r}>"
    return f"${cents / 100:,.2f}"


def parse_amount(text: object) -> int:
    """Exact integer cents from the operator's text, or :class:`AmountRefused`.

    Whole dollars or dollars and one or two decimals, nothing else. A sign is
    refused (taking money out is the ``remove`` verb, and ``-135.82`` read as a
    deposit is the mistake this exists to stop), a third decimal is refused
    rather than rounded (a rounded cent is money that was never typed), and so
    are an exponent, ``nan``, ``inf``, a comma and a currency symbol. Zero is
    refused: a zero row records nothing and clutters the history.
    """
    raw = str(text).strip()
    if not raw:
        raise AmountRefused("the amount is empty")
    if raw[0] in "+-":
        raise AmountRefused(
            f"{raw!r} carries a sign; give a plain positive amount and use "
            f"`remove` to take money out")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", raw):
        if re.fullmatch(r"[0-9]+\.[0-9]{3,}", raw):
            raise AmountRefused(
                f"{raw!r} has a fraction of a cent; amounts are whole cents and "
                f"are never rounded")
        raise AmountRefused(
            f"{raw!r} is not an amount: digits with up to two decimals, no "
            f"sign, comma, currency symbol or exponent")
    cents = int((Decimal(raw) * 100).to_integral_exact())
    if cents <= 0:
        raise AmountRefused("the amount must be greater than zero")
    if cents > MAX_AMOUNT_CENTS:
        raise AmountRefused(
            f"{raw} is over the {format_cents(MAX_AMOUNT_CENTS)} bound on capital")
    return cents


# ------------------------------------------------------------ the calendar
def in_regular_session(ts: dt.datetime) -> bool:
    """Is this instant inside a regular session, ``[open, close)``?

    The session's own bounds, from the exchange calendar: 13:00 on an early
    close, nothing on a holiday. Never a hard-coded 16:00.
    """
    if ts.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    local = ts.astimezone(ET)
    session = session_for(local.date())
    return session is not None and session.contains(local)


def next_session_date(recorded_at: dt.datetime) -> dt.date:
    """The first trading date whose session opens after ``recorded_at``.

    Before the open on a trading day it is that day. After the close, at a
    weekend or on a holiday it is the next session. Computed in Eastern from the
    exchange calendar and never from the UTC date.
    """
    if recorded_at.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    local = recorded_at.astimezone(ET)
    day = local.date()
    session = session_for(day)
    if session is not None and local < session.open:
        return day
    for _ in range(_SESSION_LOOKAHEAD_DAYS):
        day += dt.timedelta(days=1)
        if session_for(day) is not None:
            return day
    raise ValueError(f"no trading session within {_SESSION_LOOKAHEAD_DAYS} days "
                     f"of {recorded_at.isoformat()}")


# ----------------------------------------------------------------- the rows
@dataclass(frozen=True, slots=True)
class CapitalEvent:
    """One ``capital_event`` row, as stored. Text fields stay text.

    ``recorded_at`` and ``effective_date`` are kept as the strings in the table so
    that a hand-edited row is JUDGED (see :func:`why_invalid`) rather than
    crashing the read that found it.
    """

    event_key: str
    batch_key: str
    kind: str
    amount_cents: int
    effective_date: str
    recorded_at: str
    note: str | None = None
    source: str = "cli"
    config_capital_cents: int | None = None
    """The ``capital`` setting, in cents, at the moment this was recorded. Replay
    is ``opening capital + fills + events``, so changing ``capital`` afterwards
    silently re-bases every event under it; comparing this to today's setting is
    the only way anything can notice (:func:`capital_basis_mismatch`)."""
    event_id: int | None = None

    @property
    def amount(self) -> float:
        return self.amount_cents / 100.0

    @property
    def instant(self) -> dt.datetime | None:
        """``recorded_at`` as an aware instant, or ``None`` if it is not one."""
        try:
            parsed = dt.datetime.fromisoformat(str(self.recorded_at))
        except (TypeError, ValueError):
            return None
        return parsed if parsed.tzinfo is not None else None

    @property
    def effective_day(self) -> dt.date | None:
        """The Eastern date this event counts from, RECOMPUTED from the instant.

        The stored ``effective_date`` is for display and for the command's own
        record; the date that attributes the float to a day is derived again
        from ``recorded_at`` and the calendar every time, so a calendar-library
        release that disagrees with the day an event was written cannot delete
        the cash effect (red team, low): the cash applies when kind, amount and
        stamp are valid, and a stored date that differs is a warning.
        """
        instant = self.instant
        if instant is None:
            return None
        try:
            return next_session_date(instant)
        except Exception:                    # an absurd stamp the calendar cannot place
            return None


def why_invalid(ev: CapitalEvent) -> str | None:
    """Why this row cannot be applied, or ``None`` if it can.

    Pure: a function of the row and the exchange calendar only, so the command,
    the replay and the live pickup agree on every row. The reserve check is NOT
    here -- it depends on the book, and belongs to ``Portfolio``.
    """
    if ev.kind not in KINDS:
        return f"unknown kind {ev.kind!r}"
    amount = ev.amount_cents
    if (not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0
            or amount > MAX_AMOUNT_CENTS):
        return f"amount_cents {amount!r} is not a whole number of cents in (0, {MAX_AMOUNT_CENTS}]"
    try:
        parsed = dt.datetime.fromisoformat(str(ev.recorded_at))
    except (TypeError, ValueError):
        return f"recorded_at {ev.recorded_at!r} is not a timestamp"
    if parsed.tzinfo is None:
        return (f"recorded_at {ev.recorded_at!r} has no timezone; a naive stamp "
                f"belongs to no session and is not read as UTC")
    # A hand-edited stamp can be absurd (year 1, year 9999): the calendar and the
    # zone conversion may raise on it, and this runs inside `build()`, which no
    # `try` surrounds. An instant the calendar cannot place is an invalid row.
    try:
        inside = in_regular_session(parsed)
        placed = ev.effective_day
    except Exception as exc:
        return (f"recorded_at {ev.recorded_at!r} cannot be placed on the exchange "
                f"calendar ({type(exc).__name__})")
    if inside:
        return (f"recorded_at {parsed.astimezone(ET).isoformat(timespec='minutes')} "
                f"is inside a regular session; capital changes only between sessions")
    if placed is None:
        return (f"recorded_at {ev.recorded_at!r} has no trading session within "
                f"{_SESSION_LOOKAHEAD_DAYS} days after it")
    return None


def date_disagreement(ev: CapitalEvent) -> str | None:
    """A sentence when the stored effective date is not the one the calendar gives.

    Never a reason to skip the row (see :attr:`CapitalEvent.effective_day`).
    """
    derived = ev.effective_day
    if derived is None or str(ev.effective_date) == derived.isoformat():
        return None
    return (f"stored effective_date {ev.effective_date!r} but the calendar gives "
            f"{derived.isoformat()} for {ev.recorded_at}; the calendar's date is used")


def batch_key(effective_date: dt.date | str, verb: str, amount_cents: int,
              again: int = 0) -> str:
    """``2026-10-05:add:13582`` -- one operator command, by what it means.

    ``again`` is the count of earlier identical batches the operator has said
    this one is different from (``--again``); it extends the key rather than
    replacing it.
    """
    if verb not in VERBS:
        raise ValueError(f"unknown verb {verb!r}")
    day = effective_date.isoformat() if isinstance(effective_date, dt.date) else str(effective_date)
    base = f"{day}:{verb}:{amount_cents}"
    return base if not again else f"{base}:again-{again}"


def event_key(batch: str, index: int) -> str:
    """The row's natural key: its batch plus its index within the command."""
    return f"{batch}:{index}"


def applied_of(ev: CapitalEvent):
    """The book's view of an acceptable row. Call only after :func:`why_invalid` said ``None``."""
    from tbot.risk.portfolio import CapitalApplied

    day = ev.effective_day
    instant = ev.instant
    if day is None or instant is None:
        raise ValueError(f"{ev.event_key} is not an acceptable event")
    return CapitalApplied(
        event_key=ev.event_key, kind=ev.kind, amount_cents=ev.amount_cents,
        effective_date=day, recorded_at=instant)


@dataclass(frozen=True, slots=True)
class Judged:
    """Every row of the table, sorted for replay, split into usable and not."""

    usable: tuple[CapitalEvent, ...]
    refused: tuple[tuple[CapitalEvent, str], ...]


def judge(events: Iterable[CapitalEvent]) -> Judged:
    """Order rows by recorded instant (then by id) and split them by :func:`why_invalid`."""
    ordered = sorted(
        events, key=lambda e: (e.instant or _MIN_UTC,
                               e.event_id if e.event_id is not None else 0,
                               e.event_key))
    usable: list[CapitalEvent] = []
    refused: list[tuple[CapitalEvent, str]] = []
    for ev in ordered:
        why = why_invalid(ev)
        if why is None:
            usable.append(ev)
        else:
            refused.append((ev, why))
    return Judged(tuple(usable), tuple(refused))


# --------------------------------------------------------------- the storage
_COLUMNS = ("event_key", "batch_key", "kind", "amount_cents", "effective_date",
            "recorded_at", "note", "source", "config_capital_cents")


def table_present(conn: sqlite3.Connection) -> bool:
    """Does this ledger have a ``capital_event`` table? Asked, never assumed."""
    with write_lock():
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'capital_event'"
        ).fetchone()
    return row is not None


def load_capital_events(conn: sqlite3.Connection, *,
                        strict: bool = False) -> list[CapitalEvent]:
    """Every recorded capital event, in replay order.

    ``strict`` re-raises a failed read instead of answering ``[]``. The default
    is lenient for readers that only report. **A caller that DECIDES something
    from the answer -- the boot replay, the live pickup -- asks strictly**:
    ``[]`` means "no events", an unreadable table is not an empty one, and a
    missing withdrawal would overstate the sizing base.

    A ledger with no ``capital_event`` table at all (an archived copy opened by a
    script that never migrated) is lenient-empty and strict-raising: absence is
    a fact about that file, and ``migrate`` creates the table on every start.
    """
    try:
        with write_lock():
            if not table_present(conn):
                if strict:
                    raise sqlite3.OperationalError("no such table: capital_event")
                return []
            rows = conn.execute(
                f"SELECT event_id, {', '.join(_COLUMNS)} FROM capital_event "
                f"ORDER BY event_id").fetchall()
    except sqlite3.Error as exc:
        if strict:
            raise
        log.warning("could not read the capital events: %s", exc)
        return []
    out = [
        CapitalEvent(
            event_id=r[0], event_key=r[1], batch_key=r[2], kind=r[3],
            amount_cents=r[4], effective_date=r[5], recorded_at=r[6], note=r[7],
            source=r[8], config_capital_cents=r[9])
        for r in rows
    ]
    return sorted(out, key=lambda e: (e.instant or _MIN_UTC, e.event_id or 0, e.event_key))


@dataclass(frozen=True, slots=True)
class RecordResult:
    inserted: tuple[str, ...]
    """Event keys written by this call."""
    existing: tuple[str, ...]
    """Event keys that were already in the table, and so were left alone."""


def insert_capital_events(conn: sqlite3.Connection,
                          events: Sequence[CapitalEvent]) -> RecordResult:
    """Insert rows, ``ON CONFLICT(event_key) DO NOTHING``, inside the caller's transaction.

    Idempotent on the natural key: a retry or a restart cannot duplicate a row.
    The caller owns BEGIN/COMMIT -- the operator command validates against the
    book and inserts under one ``BEGIN IMMEDIATE`` so that two commands at once
    cannot both pass the same check.
    """
    inserted: list[str] = []
    existing: list[str] = []
    for ev in events:
        cur = conn.execute(
            f"INSERT INTO capital_event ({', '.join(_COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in _COLUMNS)}) "
            f"ON CONFLICT(event_key) DO NOTHING",
            [getattr(ev, c) for c in _COLUMNS])
        (inserted if cur.rowcount == 1 else existing).append(ev.event_key)
    return RecordResult(tuple(inserted), tuple(existing))


def record_capital_events(conn: sqlite3.Connection,
                          events: Sequence[CapitalEvent]) -> RecordResult:
    """:func:`insert_capital_events` in a transaction of its own (``BEGIN IMMEDIATE``).

    ``BEGIN IMMEDIATE`` takes SQLite's write lock across processes: the
    in-process ``write_lock()`` does not cover the bot, and does not need to --
    the lock is held for a handful of rows, against the bot's 5-second busy
    timeout.
    """
    with write_lock():
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = insert_capital_events(conn, events)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    return result


# ------------------------------------------------------------ the scrutiny
def capital_basis_mismatch(events: Iterable[CapitalEvent],
                           capital: float) -> list[int]:
    """The distinct ``capital`` settings (cents) the events were recorded against
    that are not today's.

    Replay is ``opening capital + fills + events``. Change ``capital`` after an
    event is on record and every figure shifts by the difference with nothing to
    say so: the same re-basing hazard ``risk/drawdown.py`` documents, now with
    events under it. Rows recorded without the figure (hand-made) say nothing.
    """
    now_cents = round(float(capital) * 100)
    return sorted({e.config_capital_cents for e in events
                   if e.config_capital_cents is not None
                   and e.config_capital_cents != now_cents})


def _cents_text(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _et_text(instant: dt.datetime | None) -> str | None:
    """An instant as Eastern ISO text. One a hand-edit pushed outside what the zone
    conversion can represent (year 1) is shown as it was written, never raised."""
    if instant is None:
        return None
    from tbot.market_calendar import ET

    try:
        return instant.astimezone(ET).isoformat()
    except (OverflowError, ValueError, OSError):
        return instant.isoformat()


def _round2(x: float) -> float:
    return round(float(x), 2) + 0.0                       # never -0.0


def capital_timeline(trips, events: Sequence[CapitalEvent], applied_keys: Iterable[str],
                     starting: float, *, enabled: bool = True,
                     refusals: dict[str, str] | None = None,
                     complete: bool = False,
                     trading_base_after: dict[str, float] | None = None) -> dict:
    """The Trades list's running amount and capital rows, built on the server. Pure.

    ``docs/audit/research/capital-ledger.md`` section 4.7. The page draws what this
    returns and decides nothing; the CAPITAL-UI group serves it from ``/api/trades``.

    ``trips`` are the round trips in the order they will be SERVED (``None`` when the
    trade ledger could not be read: unknown is not zero, so every balance is ``None``
    and ``running.available`` is false). ``events`` are the table's rows;
    ``applied_keys`` the keys the book applied; ``refusals`` the reasons for those it
    did not (``Portfolio.capital_refusals``); ``starting`` the configured capital.
    ``complete`` says ``trips`` is the whole history, in which case every older event
    and a ``start`` entry are included; otherwise the window is every event at or
    after the oldest listed trade's close. ``trading_base_after`` optionally maps an
    event key to the float equity right after it; absent means ``None`` (unknown),
    never a guess.

    **Ordering is by PARSED instants, never by text**: ``recorded_at`` is UTC with an
    offset and a round trip's ``closed_at`` is Eastern, so a text sort files rows on
    the wrong side of each other. Chronologically an event sorts BEFORE a trade at the
    same instant (the replay's order), so the newest-first list puts the trade first.

    **The balance is the book's running total after each row**: ``starting`` plus the
    net of every COUNTED round trip plus the cash effect of every APPLIED deposit and
    withdrawal, up to and including that row. A trip that does not count toward the
    mandate (Rule M) leaves it unchanged; a release moves money inside the account and
    leaves it unchanged; a row that was recorded and not applied leaves it unchanged.
    It is realised equity at cost: on a flat book it equals ``/api/account.cash`` to
    the cent, and while a position is open it is larger by what that position cost.

    Returns ``{"running": {...}, "trips": [{"balance_after", "counted"} per input trip],
    "timeline": [...newest first...]}``.
    """
    from tbot.market_calendar import ET

    applied = set(applied_keys)
    refusals = refusals or {}
    known = trips is not None
    start_cents = round(float(starting) * 100)
    base_after = trading_base_after or {}

    items: list[tuple[dt.datetime, int, int, str, object]] = []
    for i, trip in enumerate(trips or ()):
        items.append((trip.closed_at, 1, i, "trade", trip))
    undated: list[CapitalEvent] = []
    for j, ev in enumerate(events):
        if ev.instant is None:
            undated.append(ev)
        else:
            items.append((ev.instant, 0, j, "event", ev))
    items.sort(key=lambda it: (it[0], it[1], it[2]))

    balance = float(starting)
    trip_rows: list[dict] = [{"balance_after": None, "counted": True}
                             for _ in (trips or ())]
    chrono: list[dict] = []
    for instant, _order, index, kind, obj in items:
        if kind == "trade":
            counted = bool(getattr(obj, "counts_toward_mandate", True))
            if counted:
                balance += float(obj.net)
            after = _round2(balance) if known else None
            trip_rows[index] = {"balance_after": after, "counted": counted}
            chrono.append({"kind": "trade", "trade": index,
                           "at": instant.astimezone(ET).isoformat(),
                           "balance_after": after, "counted": counted, "_t": instant})
        else:
            chrono.append(_event_entry(obj, instant, balance, obj.event_key in applied,
                                       enabled, refusals, base_after, known))
            if chrono[-1]["applied"] and obj.kind in ("deposit", "withdrawal"):
                balance += (obj.amount_cents if obj.kind == "deposit" else -obj.amount_cents) / 100.0
            chrono[-1]["_t"] = instant
    book_now = _round2(balance) if known else None
    for ev in undated:
        entry = _event_entry(ev, None, balance, False, enabled,
                             {**refusals, ev.event_key: refusals.get(ev.event_key)
                              or why_invalid(ev) or "its timestamp is unreadable"},
                             base_after, known)
        entry["_t"] = None
        chrono.append(entry)

    # The window.
    dated = [c for c in chrono if c["_t"] is not None]
    if complete or not trips:
        shown = dated
    else:
        oldest = min(t.closed_at for t in trips)
        shown = [c for c in dated if c["kind"] == "trade" or c["_t"] >= oldest]
    shown = list(reversed(shown))                          # newest first
    out = [{k: v for k, v in c.items() if k != "_t"} for c in shown]
    out += [{k: v for k, v in c.items() if k != "_t"} for c in chrono if c["_t"] is None]
    if complete:
        first_fill = min((t.opened_at for t in trips), default=None) if trips else None
        out.append({"kind": "start",
                    "at": first_fill.astimezone(ET).isoformat() if first_fill else None,
                    "amount": _round2(starting), "balance_after": _round2(starting),
                    "tone": "neutral", "text": f"Started with {_cents_text(start_cents)}"})
    return {
        "running": {"available": known,
                    "why": None if known else "the trade ledger could not be read",
                    "enabled": bool(enabled), "starting": _round2(starting),
                    "book_now": book_now},
        "trips": trip_rows,
        "timeline": out,
    }


def _event_entry(ev: CapitalEvent, instant, balance: float, applied: bool, enabled: bool,
                 refusals: dict, base_after: dict, known: bool) -> dict:
    """One capital row as the page draws it. The text is built here, not on the page."""
    why = None
    if not applied:
        why = ("capital events are switched off" if not enabled
               else refusals.get(ev.event_key) or why_invalid(ev) or "not applied")
    delta = 0.0
    if applied and ev.kind == "deposit":
        delta = ev.amount
    elif applied and ev.kind == "withdrawal":
        delta = -ev.amount
    before = _round2(balance) if known else None
    after = _round2(balance + delta) if known else None
    readable = isinstance(ev.amount_cents, int) and not isinstance(ev.amount_cents, bool)
    amount_text = _cents_text(ev.amount_cents) if readable else "an unreadable amount"
    # A balance that is unknown is left out of the sentence rather than written as $0.
    arrow = f" \u2192 {_cents_text(round((balance + delta) * 100))}" if known else ""
    unchanged = f" (book unchanged at {_cents_text(round(balance * 100))})" if known else ""
    if not applied:
        tone, text = "refused", f"recorded, not applied: {why}"
    elif ev.kind == "deposit":
        tone, text = "added", f"+ {amount_text} added{arrow}"
    elif ev.kind == "withdrawal":
        tone, text = "removed", f"\u2212 {amount_text} taken out{arrow}"
    else:
        tone = "neutral"
        text = f"{amount_text} of banked profit moved back into trading{unchanged}"
    return {
        "kind": ev.kind,
        "at": _et_text(instant),
        "event_key": ev.event_key, "batch_key": ev.batch_key,
        "effective_date": ev.effective_date,
        "amount": _round2(ev.amount) if readable else None,
        "balance_before": before, "balance_after": after,
        "trading_base_after": base_after.get(ev.event_key),
        "applied": bool(applied), "why_not_applied": why, "note": ev.note,
        "tone": tone, "text": text,
    }
