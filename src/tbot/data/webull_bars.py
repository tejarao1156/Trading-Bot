"""The Webull bar book: one 1-minute tape, four intervals (design sections 0-6).

``WebullBarBook`` makes **one** request per in-session cycle to Webull's
multi-symbol bars endpoint through a reader, keeps the regular-session 1-minute
bars, builds the 3-, 5- and 10-minute bars from them (``bar_aggregate``) and
records everything it serves (``storage.bar_book``). Building every interval
from one tape keeps the four consistent with each other.

**The reader is a contract, not an import.** This module declares the
structural :class:`BarReader` Protocol -- exactly ``stock_bars_fetch`` and
``bar_breaker_reason`` -- and reads the fetch result's attributes by name. It
never imports the reader's own types, so the two can be built by different
hands and joined by a test, not by a shared file. Nothing here imports a
Webull SDK, a trade client, or anything that can place an order.

**Inert until wired.** Nothing calls this book yet; the wiring is a later
group. With no caller, the bot behaves exactly as it did.

Finality (section 4.1)
    A 1-minute bar stamped ``T`` covers ``[T, T + 60 s)``. Let ``E = T + 60 s +
    FINAL_GRACE_S``. It is **final** at cycle clock ``at`` only when ``E <= at``
    *and* the copy held was last confirmed by a request sent at or after ``E``.
    A fetch that returns identical content re-confirms the copy (it updates
    ``last_confirmed`` although nothing new is recorded as a version). A copy
    fetched half a second after its minute ended is *held, not served*, until a
    later request returns it again. The first cycle at which a copy is final is
    stored as ``final_at`` and written to disk; **a trading read serves a minute
    only when ``final_at <= now``**, which is exactly the rule a replay uses, so
    live and replay agree at every recorded cycle clock.

One clock per cycle (section 4.4)
    ``refresh(at)`` and every read take the cycle clock explicitly. A read
    **never defaults to the time of the last successful refresh**: otherwise a
    failed refresh would leave every freshness gate judging at the old clock and
    a dead feed would read as fresh. The wall clock appears nowhere here; the
    reader stamps ``requested_at``.

Never waits (section 5.2)
    No ``sleep`` anywhere. An open breaker means no request, and the book serves
    what it holds with its true age; each consumer's own freshness gate decides.

A declared delay refuses trading (section 5.4)
    Any ``delay_minutes`` other than exactly ``0``, or none declared, makes the
    series ``usable=False``, and :meth:`WebullBarBook.trading_series` returns
    ``None`` for every interval. Such rows are recorded under their own source
    label, so a replay reading the real-time tier can never pick them up.

No mixing (section 2 of CLAUDE.md)
    Copies carry the endpoint and delay they were fetched under. Only copies
    matching the newest fetch's provenance are served; a disk seed from another
    endpoint is never blended into a series.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import threading
from dataclasses import dataclass
from typing import Any, Protocol

from tbot.data.bar_aggregate import FINAL_GRACE_S, aggregate_bars
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, session_for
from tbot.storage.bar_book import BarBook, content_hash

log = logging.getLogger(__name__)

__all__ = [
    "BAR_INTERVALS",
    "FINALISE_AFTER_CLOSE_S",
    "BarFetchLike",
    "BarReader",
    "LabelledSeries",
    "RefreshOutcome",
    "WebullBarBook",
]

BAR_INTERVALS = ("1m", "3m", "5m", "10m")
FINALISE_AFTER_CLOSE_S = 120.0
"""Seconds after the bell at which the session's last minute is fetched once
more: it apparently carries the closing auction and is revised after 16:00."""

_BOOT_COUNT = 1200
_MIN_COUNT = 10
_COUNT_PAD_MINUTES = 3
_SEED_SESSIONS = 5
_MAX_FINALISE_ATTEMPTS = 3
_DELAYED_LABEL = "-delayed"


class BarFetchLike(Protocol):
    """What a fetch result must carry. Read by attribute name, never imported."""

    series: Any                    # a BarSeries of RTH 1m bars, or None
    delay_minutes: float | None
    endpoint: str
    requested_at: dt.datetime      # aware; read immediately BEFORE the POST
    count: int


class BarReader(Protocol):
    """The reader contract of design section 2.4, as this module needs it."""

    def stock_bars_fetch(self, symbol: str, count: int = 200, *,
                         now: dt.datetime,
                         end_time: dt.datetime | None = None) -> Any | None: ...

    def bar_breaker_reason(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class LabelledSeries:
    """A series with its provenance. For display, logging and recording.

    A trading consumer never reads ``bars`` off this: it uses
    :meth:`WebullBarBook.trading_series`, which cannot skip the ``usable`` check.
    """

    source: str
    endpoint: str | None
    delay_minutes: float | None
    interval: str
    bars: BarSeries
    newest_final_ts: dt.datetime | None
    requested_at: dt.datetime | None
    withheld: int
    usable: bool
    reason: str | None


@dataclass(frozen=True, slots=True)
class RefreshOutcome:
    """What one cycle's refresh did. A failure is recorded here, never raised."""

    at: dt.datetime
    asked: bool
    count: int | None
    answered: bool
    problem: str | None
    new_versions: int = 0
    newly_final: int = 0


@dataclass(slots=True)
class _Copy:
    bar: Bar
    hash: str
    endpoint: str | None
    delay: float | None
    first_seen: dt.datetime
    last_confirmed: dt.datetime
    final_at: dt.datetime | None = None
    final_recorded: bool = False


def _require_aware(ts: dt.datetime, what: str) -> dt.datetime:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")
    return ts


def _clean_delay(value: Any) -> float | None:
    """A declared delay, or ``None``. Never defaulted to zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) and f >= 0 else None


class WebullBarBook:
    """Owned by the loop thread; a lock makes a dashboard-thread read safe."""

    def __init__(self, reader: BarReader, *, symbol: str = "TSLA",
                 recorder: BarBook | None = None, source: str = "webull") -> None:
        self._reader = reader
        self.symbol = symbol
        self.source = source
        self._recorder = recorder
        self._lock = threading.RLock()
        self._tape: dict[dt.datetime, _Copy] = {}
        self._prov: tuple[str | None, float | None] | None = None
        self._last_success_at: dt.datetime | None = None
        self._last_requested_at: dt.datetime | None = None
        self._last_at: dt.datetime | None = None
        self._last_outcome: RefreshOutcome | None = None
        self._seeded = False
        self._finalised: set[dt.date] = set()
        self._final_attempts: dict[dt.date, int] = {}
        self.last_problem: str | None = None
        self.excluded_copies = 0
        self.dropped_rows = 0
        self.recorder_failures = 0

    # ------------------------------------------------------------- labels
    def _label(self, delay: float | None) -> str:
        """The recording source: real time under ``source``, else its own label."""
        return self.source if delay == 0 else f"{self.source}{_DELAYED_LABEL}"

    @property
    def recording_source(self) -> str:
        with self._lock:
            return self._label(self._prov[1]) if self._prov else self.source

    # ------------------------------------------------------------ boot seed
    def seed(self, at: dt.datetime) -> int:
        """Reload the last sessions from disk. Once. Returns copies loaded.

        Finalised versions load as final; held-only ones load as held and need
        a confirming fetch. Only the real-time tier is read, and the newest
        version of each minute wins. Never raises.
        """
        _require_aware(at, "at")
        with self._lock:
            if self._seeded:
                return 0
            self._seeded = True
            if self._recorder is None:
                return 0
            try:
                versions = self._recorder.load_seed(
                    self.symbol, self.source, as_of=at, sessions=_SEED_SESSIONS)
            except Exception as exc:                   # a bad disk never stops boot
                self.last_problem = f"the bar book could not be read: {exc}"
                log.warning("bar book seed failed: %s", exc)
                return 0
            newest: dict[dt.datetime, Any] = {}
            for v in versions:
                cur = newest.get(v.bar.ts)
                if cur is None or v.first_seen >= cur.first_seen:
                    newest[v.bar.ts] = v
            for ts, v in newest.items():
                self._tape[ts] = _Copy(
                    bar=v.bar, hash=v.content_hash, endpoint=v.endpoint,
                    delay=v.delay_minutes, first_seen=v.first_seen,
                    last_confirmed=v.confirmed_by or v.first_seen,
                    final_at=v.final_at, final_recorded=v.final_at is not None)
            if newest:
                latest = newest[max(newest)]
                self._prov = (latest.endpoint, latest.delay_minutes)
                self._mark_seeded_finalisations()
            self._trim()
            return len(newest)

    def _mark_seeded_finalisations(self) -> None:
        for day in {ts.date() for ts in self._tape}:
            session = session_for(day)
            if session is None:
                continue
            last = self._tape.get(session.close - dt.timedelta(minutes=1))
            if last is not None and last.final_at is not None and \
                    last.last_confirmed >= session.close + dt.timedelta(
                        seconds=FINALISE_AFTER_CLOSE_S):
                self._finalised.add(day)

    def _trim(self) -> None:
        days = sorted({ts.date() for ts in self._tape})
        keep = set(days[-_SEED_SESSIONS:])
        for ts in [t for t in self._tape if t.date() not in keep]:
            del self._tape[ts]

    # -------------------------------------------------------------- refresh
    def _should_ask(self, at: dt.datetime) -> tuple[bool, str, bool]:
        """``(ask, why, is_finalisation)`` from the exchange calendar alone."""
        local = at.astimezone(ET)
        session = session_for(local.date())
        if session is None:
            return False, "the market is closed today", False
        if at < session.open:
            return False, "before the open", False
        if at < session.close + dt.timedelta(seconds=FINALISE_AFTER_CLOSE_S):
            return True, "in session", False
        day = session.date
        if day in self._finalised:
            return False, "the session's last minute is already final", False
        return True, "finalising the session", True

    def _count_for(self, at: dt.datetime, finalising: bool) -> int:
        if self._last_success_at is None:
            return _BOOT_COUNT
        if finalising:
            return _MIN_COUNT
        minutes = math.ceil(max(0.0, (at - self._last_success_at).total_seconds()) / 60)
        return max(_MIN_COUNT, min(_BOOT_COUNT, minutes + _COUNT_PAD_MINUTES))

    def refresh(self, at: dt.datetime) -> RefreshOutcome:
        """One cycle's work: at most one request, then record what it earned.

        ``at`` is the cycle clock. Calling again with the same ``at`` returns
        the first call's outcome without a second request. A failing fetch is
        recorded in the outcome and ``last_problem``; it never raises. A naive
        ``at`` is a programming error and raises, as ``closed_only`` does.
        """
        _require_aware(at, "at")
        with self._lock:
            if self._last_at is not None and at == self._last_at \
                    and self._last_outcome is not None:
                return self._last_outcome
            try:
                outcome = self._refresh(at)
            except Exception as exc:                    # a cycle never raises
                self.last_problem = f"the bar refresh failed: {exc!r}"
                log.exception("bar refresh failed")
                outcome = RefreshOutcome(at, False, None, False, self.last_problem)
            self._last_at, self._last_outcome = at, outcome
            return outcome

    def _refresh(self, at: dt.datetime) -> RefreshOutcome:
        self.seed(at)
        ask, _why, finalising = self._should_ask(at)
        if not ask:
            return RefreshOutcome(at, False, None, False, None)

        count = self._count_for(at, finalising)
        fetch: Any = None
        problem: str | None = None
        breaker = self._breaker_reason()
        if breaker is not None:
            problem = breaker
        else:
            try:
                fetch = self._reader.stock_bars_fetch(self.symbol, count, now=at)
            except Exception as exc:                    # the contract says None; be safe
                problem = f"the bars reader raised {type(exc).__name__}"
            if fetch is None and problem is None:
                problem = self._breaker_reason() or "the bars endpoint gave no answer"

        new_versions = 0
        answered = False
        if fetch is not None:
            problem, new_versions, answered = self._apply(fetch, at)
        if finalising:
            day = at.astimezone(ET).date()
            self._final_attempts[day] = self._final_attempts.get(day, 0) + 1
            if answered or self._final_attempts[day] >= _MAX_FINALISE_ATTEMPTS:
                self._finalised.add(day)
        self.last_problem = problem

        newly_final = self._finalise(at)
        self._record_served(at, count, answered, problem)
        return RefreshOutcome(at, True, count, answered, problem,
                              new_versions, newly_final)

    def _record(self, name: str, **kwargs: Any) -> bool:
        """Call one recorder writer; a recorder that raises stops nothing.

        ``BarBook`` never raises, but the book does not trust that: the tape is
        what trading reads and the disk is only a record of it, so a failing
        write is counted and logged and the cycle carries on (a cycle never
        raises, and a cycle that stops before ``_finalise`` serves nothing).
        """
        try:
            getattr(self._recorder, name)(**kwargs)
            return True
        except Exception as exc:
            self.recorder_failures += 1
            log.warning("bar book %s failed: %r", name, exc)
            return False

    def _breaker_reason(self) -> str | None:
        try:
            reason = self._reader.bar_breaker_reason()
        except Exception:
            return None
        return reason if reason else None

    def _apply(self, fetch: Any, at: dt.datetime) -> tuple[str | None, int, bool]:
        """Fold one answer into the tape. ``(problem, new versions, answered)``."""
        requested = getattr(fetch, "requested_at", None)
        if not isinstance(requested, dt.datetime) or requested.tzinfo is None:
            return "the bars answer carried no timezone-aware request time", 0, False
        endpoint = getattr(fetch, "endpoint", None)
        delay = _clean_delay(getattr(fetch, "delay_minutes", None))
        self._last_requested_at = requested
        self._prov = (endpoint, delay)
        series = getattr(fetch, "series", None)
        bars = list(getattr(series, "bars", None) or [])
        if not bars:
            return "the bars endpoint answered with no bars", 0, True

        one = dt.timedelta(minutes=1)
        fresh: list[Bar] = []
        accepted = 0                             # rows that passed every guard
        sessions: dict[dt.date, Any] = {}        # one calendar lookup per date
        for b in bars:
            try:
                ts = b.ts.astimezone(ET)
                if ts.date() not in sessions:
                    sessions[ts.date()] = session_for(ts.date())
                session = sessions[ts.date()]
                if (b.ts.tzinfo is None or ts.second or ts.microsecond
                        or session is None or not session.open <= ts < session.close
                        or not math.isfinite(b.close) or ts + one > at):
                    self.dropped_rows += 1
                    continue
            except (AttributeError, ValueError, OverflowError, TypeError):
                self.dropped_rows += 1
                continue
            accepted += 1
            h = content_hash(b)
            cur = self._tape.get(ts)
            if cur is not None and cur.hash == h and (cur.endpoint, cur.delay) \
                    == (endpoint, delay):
                if requested > cur.last_confirmed:
                    cur.last_confirmed = requested
                continue
            self._tape[ts] = _Copy(bar=b, hash=h, endpoint=endpoint, delay=delay,
                                   first_seen=requested, last_confirmed=requested)
            fresh.append(b)
        if accepted:
            # The window advances only on an answer that DELIVERED minutes
            # (design 5.1: "minutes since last success"). An answer with no
            # rows, or none the guards accepted, delivered nothing, so the
            # minutes it failed to bring are asked for again on recovery.
            self._last_success_at = at
        self._trim()
        if fresh and self._recorder is not None:
            self._record(
                "record_versions",
                symbol=self.symbol, source=self._label(delay), endpoint=endpoint,
                delay_minutes=delay, bars=fresh, first_seen=requested, at=at)
        return None, len(fresh), True

    def _current(self) -> list[_Copy]:
        """Copies that belong to the current provenance -- and no others."""
        if self._prov is None:
            return []
        mine = [c for c in self._tape.values() if (c.endpoint, c.delay) == self._prov]
        self.excluded_copies = len(self._tape) - len(mine)
        return mine

    def _finalise(self, at: dt.datetime) -> int:
        """Stamp ``final_at`` on copies that became final this cycle; record it."""
        grace = dt.timedelta(seconds=FINAL_GRACE_S)
        one = dt.timedelta(minutes=1)
        n = 0
        for ts, c in self._tape.items():
            if c.final_at is not None or (c.endpoint, c.delay) != self._prov:
                continue
            e = ts + one + grace
            if e <= at and c.last_confirmed >= e:
                c.final_at = at
                n += 1
        if self._recorder is not None:
            for c in self._tape.values():
                if c.final_at is not None and not c.final_recorded:
                    c.final_recorded = self._record(
                        "record_final",
                        symbol=self.symbol, source=self._label(c.delay),
                        endpoint=c.endpoint, delay_minutes=c.delay, bar=c.bar,
                        final_at=c.final_at, confirmed_by=c.last_confirmed)
        return n

    # ---------------------------------------------------------------- reads
    def _build(self, interval: str, now: dt.datetime) -> tuple[LabelledSeries, Any]:
        _require_aware(now, "now")
        empty = BarSeries(self.symbol, interval, [])
        endpoint, delay = self._prov if self._prov is not None else (None, None)

        def refuse(reason: str, withheld: int = 0) -> tuple[LabelledSeries, Any]:
            return LabelledSeries(self.source, endpoint, delay, interval, empty,
                                  None, self._last_requested_at, withheld,
                                  False, reason), None

        if interval not in BAR_INTERVALS:
            return refuse(f"{interval!r} is not one of {', '.join(BAR_INTERVALS)}")
        copies = self._current()
        if self._prov is None or not copies:
            return refuse(self.last_problem or "no bars have been fetched or seeded yet")

        def final_by_now(ts: dt.datetime) -> bool:
            c = self._tape.get(ts)
            return c is not None and c.final_at is not None and c.final_at <= now

        agg = None
        if interval == "1m":
            served = sorted((c.bar for c in copies
                             if c.final_at is not None and c.final_at <= now),
                            key=lambda b: b.ts)
            bars = [Bar(b.ts.astimezone(ET), b.open, b.high, b.low, b.close, b.volume)
                    for b in served]
            withheld = len(copies) - len(bars)
        else:
            m = int(interval[:-1])
            agg = aggregate_bars([c.bar for c in copies], m, now=now,
                                 is_final=final_by_now)
            bars, withheld = agg.bars, agg.withheld

        usable, reason = True, None
        if delay is None:
            usable, reason = False, "the feed declared no delay, so it is not real time"
        elif delay != 0:
            usable, reason = False, f"the feed is delayed {delay:g} min"
        elif not bars:
            usable, reason = False, self.last_problem or "no final bars yet"
        newest = bars[-1].ts if bars else None
        ls = LabelledSeries(self.source, endpoint, delay, interval,
                            BarSeries(self.symbol, interval, bars), newest,
                            self._last_requested_at, withheld, usable, reason)
        return ls, agg

    def series(self, interval: str, now: dt.datetime) -> LabelledSeries:
        """The labelled series at ``now``. For display, logging and recording."""
        with self._lock:
            return self._build(interval, now)[0]

    def trading_series(self, interval: str, now: dt.datetime) -> BarSeries | None:
        """The only read a trading consumer uses: a usable series, or ``None``.

        ``None`` whenever the series is delayed, undeclared, empty or unknown,
        so no consumer can skip the ``usable`` check by reaching into ``.bars``.
        """
        ls = self.series(interval, now)
        return ls.bars if ls.usable and len(ls.bars) else None

    # ------------------------------------------------------------ recording
    def _record_served(self, at: dt.datetime, count: int, answered: bool,
                       problem: str | None) -> None:
        if self._recorder is None:
            return
        per: dict[str, dict[str, Any]] = {}
        for interval in BAR_INTERVALS:
            ls, agg = self._build(interval, at)
            per[interval] = {"newest_final_ts": ls.newest_final_ts,
                             "count": len(ls.bars), "withheld": ls.withheld}
            if agg is not None and agg.bars and self._prov is not None:
                endpoint, delay = self._prov
                self._record(
                    "record_aggregates",
                    symbol=self.symbol, interval=interval,
                    source=self._label(delay), endpoint=endpoint,
                    delay_minutes=delay, bars=agg.bars, served_at=at)
        self._record(
            "record_serve",
            source=self.recording_source, cycle_at=at, intervals=per,
            request={"asked": True, "count": count, "answered": answered,
                     "requested_at": self._last_requested_at if answered else None,
                     "problem": problem})

