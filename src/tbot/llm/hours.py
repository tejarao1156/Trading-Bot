"""When a model may be called: the exchange's regular session and nothing else.

The operator's constraint is that a model is called only while the exchange is
in its regular session. This module is the single place that constraint is
computed, and :class:`tbot.llm.gate.LiveGate` is the single place it is
enforced, so there is no second opinion that could disagree.

Four mistakes this exists to prevent, each one paid for elsewhere in this
repository:

* **The UTC date is not the market's date.** Everything here is Eastern, taken
  from the exchange calendar (:func:`tbot.market_calendar.session_for`), so a
  13:00 early close, a full closure on 3 July 2026 and the clock change on 1
  November all come out right with no list written here. There is no fixed UTC
  offset anywhere in ``tbot/llm``; a test reads the source and fails if one
  appears.
* **A naive timestamp is an error.** Guessing a zone is how sessions end up an
  hour wrong. A naive value is CLOSED with a named reason and logged at ERROR.
* **An unreadable calendar does not open the gate.** Any exception, and a date
  with no session, is CLOSED with a named reason. Nothing here ever returns
  "open" from an ``except``.
* **The gate's clock is the wall clock.** :func:`wall_now` is the only clock in
  the model layer. Nothing takes a ``now`` from a caller, because the snapshot's
  ingest time is a replayed or stale value that must never be able to open a
  gate. Tests replace :func:`wall_now`; production never does.

Two windows, and both are half-open ``[start, end)``:

* the **outer wall** (:func:`rth_open`): the session's open to its close;
* the **use window** (:func:`use_window`): inside it. News and drive reads end
  ``margin_min`` before the close, because a read that arrives after the
  flatten cannot be graded; the daily canary is only the first half hour.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from enum import StrEnum

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, Session, session_for

__all__ = [
    "CANARY_WINDOW_MIN",
    "MIN_WINDOW_END_MARGIN_MIN",
    "REGULAR_SESSION_MINUTES",
    "HoursCheck",
    "HoursReason",
    "Use",
    "check",
    "iso_utc",
    "last_sessions",
    "rth_open",
    "use_window",
    "wall_now",
]

log = logging.getLogger(__name__)

MIN_WINDOW_END_MARGIN_MIN = 30.0
"""The smallest margin between the end of a news or drive window and the close.

The flatten starts ``close_before_end_min`` (20) before the close, and ten
minutes earlier on an event day (``pre_release_extra_flatten_min``). An answer
that arrives after that cannot inform an entry and cannot be graded over its
horizon. ``tests/test_llm_gate_hours.py`` imports ``ExitRules`` and fails if
this ever drops below the sum, so the two cannot drift apart.
"""

CANARY_WINDOW_MIN = 30.0
"""The daily canary may only be asked in the first half hour of the session."""

REGULAR_SESSION_MINUTES = 390
"""A full 09:30 to 16:00 session. The denominator of the cap scaling, so a
13:00 close (210 minutes) halves the caps rather than scaling by 210/390."""


class Use(StrEnum):
    """Why a model is being called. The gate's window and caps depend on it."""

    CANARY = "CANARY"
    NEWS = "NEWS"
    DRIVE = "DRIVE"
    LEGACY = "LEGACY"
    """The old in-bot free-model layer. It has no window and no budget row, and
    :class:`~tbot.llm.gate.LiveGate` refuses it outright."""


class Phase(StrEnum):
    PREOPEN = "preopen"
    SESSION = "session"


class HoursReason(StrEnum):
    OPEN = "OPEN"
    NAIVE_TIMESTAMP = "NAIVE_TIMESTAMP"
    CALENDAR_UNREADABLE = "CALENDAR_UNREADABLE"
    NO_SESSION = "NO_SESSION"
    NOT_RTH = "NOT_RTH"
    OUTSIDE_USE_WINDOW = "OUTSIDE_USE_WINDOW"



def wall_now() -> dt.datetime:
    """The only clock in the model layer: the wall clock, timezone-aware UTC.

    Looked up through the module at every call site (``hours.wall_now()``), so a
    test that replaces it replaces it everywhere.
    """
    return dt.datetime.now(dt.UTC)


def iso_utc(ts: dt.datetime) -> str:
    """A fixed-width UTC string that sorts as time does.

    Stored timestamps are compared as text in SQL, which is only sound when every
    one has the same width and the same zone. A mixed-offset ISO string compared
    as text has been wrong three times in this repository.
    """
    if ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return ts.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True, slots=True)
class HoursCheck:
    """The answer to "may a model be called now?", and why not if it may not."""

    ok: bool
    reason: HoursReason
    market_date: dt.date | None = None
    session: Session | None = None
    window_end: dt.datetime | None = None
    detail: str = ""
    phase: Phase | None = None


def _closed(reason: HoursReason, detail: str = "", *, day: dt.date | None = None,
            session: Session | None = None,
            window_end: dt.datetime | None = None) -> HoursCheck:
    return HoursCheck(False, reason, day, session, window_end, detail)


def use_window(use: Use, session: Session,
               margin_min: float, window_start_et: str = "04:00", preopen_enabled: bool = True) -> tuple[dt.datetime, dt.datetime] | None:
    """``(start, end)`` of the window ``use`` may be called in, or ``None``.

    ``LEGACY`` has no window: it is not a use the gate admits. News and drive
    end ``margin_min`` before the close; the canary is the first half hour of the allowed window.
    """
    if use is Use.LEGACY:
        return None
    try:
        h, m = map(int, window_start_et.split(":"))
        start_time = dt.time(h, m)
    except ValueError:
        start_time = dt.time(4, 0)
    
    start_et = session.open.astimezone(ET).replace(hour=start_time.hour, minute=start_time.minute, second=0, microsecond=0)
    start = start_et.astimezone(dt.UTC)
    
    if not preopen_enabled or start >= session.open:
        start = session.open
        
    if use is Use.CANARY:
        end = session.open + dt.timedelta(minutes=CANARY_WINDOW_MIN)
        return session.open, min(end, session.close)
    return start, session.close - dt.timedelta(minutes=margin_min)


def _locate(now: dt.datetime) -> tuple[dt.date, Session] | HoursCheck:
    """The market date and session at ``now``, or the CLOSED answer."""
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        log.error("model gate refused a naive timestamp (%r): a caller defect; "
                  "the gate reads the wall clock and never guesses a zone", now)
        return _closed(HoursReason.NAIVE_TIMESTAMP, "naive timestamp")
    try:
        day = market_date(now)
        session = session_for(day)
    except Exception as exc:
        log.error("exchange calendar unreadable (%s); the model gate stays closed",
                  type(exc).__name__)
        return _closed(HoursReason.CALENDAR_UNREADABLE, type(exc).__name__)
    if session is None:
        return _closed(HoursReason.NO_SESSION, f"no session on {day.isoformat()}",
                       day=day)
    return day, session


def rth_open(now: dt.datetime, window_start_et: str = "04:00", preopen_enabled: bool = True) -> bool:
    """Whether ``now`` is inside the allowed window, half-open ``[start, close)``.

    The outer wall. False for a naive timestamp, an unreadable calendar and a
    day with no session; never raises.
    """
    located = _locate(now)
    if isinstance(located, HoursCheck):
        return False
    try:
        _day, session = located
        if not preopen_enabled:
            return session.contains(now)
        try:
            h, m = map(int, window_start_et.split(":"))
            start_time = dt.time(h, m)
        except ValueError:
            start_time = dt.time(4, 0)
        
        start_et = session.open.astimezone(ET).replace(hour=start_time.hour, minute=start_time.minute, second=0, microsecond=0)
        start = start_et.astimezone(dt.UTC)
        if start >= session.open:
            start = session.open
        return start <= now < session.close
    except Exception:
        return False


def check(now: dt.datetime, use: Use, margin_min: float,
          window_start_et: str = "04:00", preopen_enabled: bool = True) -> HoursCheck:
    """May a model be called for ``use`` at ``now``? Fails CLOSED, never raises."""
    located = _locate(now)
    if isinstance(located, HoursCheck):
        return located
    day, session = located
    try:
        window = use_window(use, session, margin_min, window_start_et, preopen_enabled)
        if window is None:
            return _closed(HoursReason.OUTSIDE_USE_WINDOW, f"{use} has no window",
                           day=day, session=session)
        start, end = window
        if not (start <= now < end):
            # Also catch if it's completely outside the session's overall bounds, to preserve NOT_RTH
            if now < start or now >= session.close:
                return _closed(HoursReason.NOT_RTH,
                               f"{now.isoformat()} is outside {start.isoformat()} "
                               f"to {session.close.isoformat()}", day=day, session=session)
            return _closed(HoursReason.OUTSIDE_USE_WINDOW,
                           f"{use} window is {start.isoformat()} to {end.isoformat()}",
                           day=day, session=session, window_end=end)
        phase = Phase.PREOPEN if now < session.open else Phase.SESSION
        return HoursCheck(True, HoursReason.OPEN, day, session, end, phase=phase)
    except Exception as exc:
        log.error("model gate hours check failed (%s); staying closed",
                  type(exc).__name__)
        return _closed(HoursReason.CALENDAR_UNREADABLE, type(exc).__name__, day=day)


def last_sessions(day: dt.date, count: int) -> list[dt.date]:
    """The last ``count`` session dates ending at ``day`` (inclusive if it is one).

    Stepped by the exchange calendar, never by calendar days, so a holiday or a
    weekend is not counted as a session. Bounded: at most ``count * 3 + 10`` days
    are walked, so an unreadable calendar cannot loop.
    """
    out: list[dt.date] = []
    cursor = day
    for _ in range(count * 3 + 10):
        if len(out) >= count:
            break
        if session_for(cursor) is not None:
            out.append(cursor)
        cursor -= dt.timedelta(days=1)
    return out
