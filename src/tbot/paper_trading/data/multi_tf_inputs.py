"""The data inputs of the multi-timeframe rule (F2): prior sessions and the D2 label.

Written 6 Dec 2026 for the Monday build (group G-B). The rule itself is group G-A's
(``multi_tf_rule.py``). This module makes the two inputs that rule takes as arguments. It
**reads and never writes**: no file, no database row, no network request, no setting, no
order. Nothing calls it until the wiring group (G-W) lands.

**1. The prior sessions** (``PriorSessionLoader.prior_sessions``). For the Eastern date of
``now``, TWO sets of prior sessions, each the 20 most recent that qualify, as the final
1-minute regular-session bars the bot held at ``as_of``:

* ``usable``: R-D's rule. The session's 09:30 bar is there and at most
  ``MAX_MISSING_MINUTES`` (10) of its minutes are missing, counted against the exchange
  calendar's own open and close (a 13:00 half day has 210 minutes, not 390). The indicator
  series (MACD, RSI) are built from these.
* ``first20``: the operator's "Skip days with holes" (Q1, F2-d of the plan): the 20 most
  recent prior sessions whose 09:30-09:49 minutes are ALL present, whatever the rest of the
  day holds. D5a (the median first-20-minute range) reads these. It is a labelled deviation
  from R-D's exact rule (the 20 sessions right before today, all usable). A session with a
  hole at 15:06 is out of ``usable`` and in ``first20``; a session with one minute missing at
  09:35 is in ``usable`` (one missing is at most 10) and out of ``first20``.

A session that fails a set is skipped for that set and named with its reason; the next older
session takes its place. Each set says plainly when it holds fewer than 20.

*Point in time.* The bars come from ``BarBook.load_bars`` (``tbot.storage.bar_book``): for each
minute the newest version whose ``final_at`` is at or before ``as_of``. A version served after
``as_of`` is never read. ``as_of`` defaults to ``now``; the wiring passes ``min(now, today's
open)`` so that the day's sets are fixed from the open: a restart in the middle of the day
reads the same sets, and a hole that the bot's first 1,200-bar request refills at 09:31 is not
used that day.

*The market date is the Eastern date* of ``now``, never the UTC date. Today's session is
never a prior session, even after the close and even if its file is complete.

*Cache.* One read for each (Eastern date, ``as_of``). From the open on, ``as_of`` is fixed by
the caller and the sets are read once for the day. Before the open the sets can still change,
so a read is kept for up to ``REREAD_EVERY_S`` (300 s) of ``as_of`` and then read again.

**2. The D2 label** (``d2_label``). A pure function. R-D's definition (``RD/PREREG.md``,
section 1, D2): ``rv20`` is the sample standard deviation (n - 1) of the 20 daily log
close-to-close returns of the 20 prior sessions; ``q33`` and ``q67`` are the 1/3 and 2/3
quantiles (linear, as numpy) of ``rv20`` over the 250 sessions before today, all of them
present, which needs 271 closes; ``low`` if ``rv20 < q33``, ``high`` if ``rv20 > q67``,
``middle`` otherwise. The checks that make a label ``unknown`` (the review of 6 Dec 2026,
R1-data S6; unknown is never "not calm", never a shifted window and never zero):

* every row dated today or later (Eastern) is dropped;
* the newest row must be the exchange calendar's PREVIOUS session;
* every exchange session of the 271 must have a row;
* a close that is not a positive finite number;
* a daily log return above 0.30 in size is read as an unadjusted split.

The closes come from the stockanalysis daily history that the bot already reads (see
``StockAnalysisBarClient.dated_closes``). The daily close is the official one; R-D used the
15:59 bar. The plan says how far the two agree is measured on 2019 to 2025 (that fixture is not
part of this group).

Not claimed: that the ``first20`` set is the set R-D's rule would have used on every day (it is
the F2-d deviation); that a bar file is true (it is what the bot
recorded); that the daily history is current (``dated_closes`` is as stale as the last hourly
read, and a stale series is refused by ``closes``).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import math
from dataclasses import dataclass

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.storage.bar_book import BarBook

log = logging.getLogger(__name__)

__all__ = [
    "HIGH",
    "LOW",
    "MIDDLE",
    "PRIOR_SESSIONS_NEEDED",
    "UNKNOWN",
    "D2Result",
    "PriorSession",
    "PriorSessionLoader",
    "PriorSessions",
    "SkippedSession",
    "d2_label",
]

# ---------------------------------------------------------------- constants
LOW, MIDDLE, HIGH, UNKNOWN = "low", "middle", "high", "unknown"

PRIOR_SESSIONS_NEEDED = 20        # D5a: the median of the 20 prior sessions
MAX_MISSING_MINUTES = 10          # R-A's s3 rule: a session is usable at <= 10 missing minutes
LOOKBACK_SESSIONS = 40            # how far back the loader looks for 20 complete ones
REREAD_EVERY_S = 300.0            # before the open, a read is kept for up to this long
FIRST_MINUTES = 20                # D5a: the minutes 09:30 to 09:49

D2_RV_WINDOW = 20                 # returns in one rv20
D2_HISTORY = 250                  # rv20 values the two cuts are taken over
D2_CLOSES_NEEDED = D2_HISTORY + D2_RV_WINDOW + 1      # 271 closes, ending the previous session
D2_SPLIT_LOG_RETURN = 0.30        # a daily log return above this is read as a split

_ONE_MINUTE = dt.timedelta(minutes=1)


# ------------------------------------------------------------ prior sessions
@dataclass(frozen=True, slots=True)
class PriorSession:
    """One prior session: its final 1-minute regular-session bars, oldest first.

    Only the minutes that were present are in ``bars`` (no flat fill: the rule's own builder
    fills holes). ``missing_minutes`` is counted against the calendar. ``bars`` holds the whole
    session as the bar files had it at ``as_of``, whatever the set it was chosen for.
    """

    day: dt.date
    bars: tuple[Bar, ...]
    expected_minutes: int
    missing_minutes: int


@dataclass(frozen=True, slots=True)
class SkippedSession:
    day: dt.date
    reason: str


@dataclass(frozen=True, slots=True)
class PriorSessions:
    """The two prior sets the rule reads, as the bar files stood at ``as_of``.

    * ``usable``: the 20 most recent USABLE prior sessions (R-D's rule: the 09:30 bar is
      there and at most 10 minutes of the session are missing), oldest first. The indicator
      series (MACD, RSI) are built from these.
    * ``first20``: the 20 most recent prior sessions whose 09:30-09:49 minutes are ALL
      present, whatever the rest of the day holds, oldest first. D5a (the median of the
      first-20-minute range) reads these. This is the operator's "Skip days with holes".

    A session can be in one set and not the other (4 Dec 2026: 44 minutes missing at 15:06,
    so out of ``usable``; its 09:30-09:49 minutes are present, so in ``first20``).
    ``skipped_*`` are the sessions passed on the way to each set, newest first, with a
    reason. ``usable_reason`` / ``first20_reason`` are None when the set holds 20.
    """

    today: dt.date
    as_of: dt.datetime
    usable: tuple[PriorSession, ...]
    skipped_usable: tuple[SkippedSession, ...]
    usable_reason: str | None
    first20: tuple[PriorSession, ...]
    skipped_first20: tuple[SkippedSession, ...]
    first20_reason: str | None

    @property
    def enough_usable(self) -> bool:
        return len(self.usable) >= PRIOR_SESSIONS_NEEDED

    @property
    def enough_first20(self) -> bool:
        return len(self.first20) >= PRIOR_SESSIONS_NEEDED

    @property
    def usable_bars(self) -> list[list[Bar]]:
        """The usable sessions as lists of bars, oldest session first."""
        return [list(s.bars) for s in self.usable]


@dataclass(slots=True)
class _Entry:
    today: dt.date
    as_of: dt.datetime
    pre_open: bool
    result: PriorSessions


def _require_aware(ts: dt.datetime, what: str) -> dt.datetime:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")
    return ts


def _present(bar: Bar) -> bool:
    """A minute counts as present only when its bar is on the minute and all prices are finite."""
    if bar.ts.second or bar.ts.microsecond:
        return False
    return all(math.isfinite(v) for v in (bar.open, bar.high, bar.low, bar.close))


class PriorSessionLoader:
    """Reads the prior sessions from the bar book. One per process; the loop thread calls it."""

    def __init__(self, book: BarBook, *, symbol: str = "TSLA", source: str = "webull"):
        self._book = book
        self._symbol = symbol
        self._source = source
        self._entry: _Entry | None = None

    @classmethod
    def for_data_dir(cls, data_dir, **kw) -> PriorSessionLoader:
        """A loader over ``<data_dir>/bars``. The bar book is only read."""
        return cls(BarBook(data_dir), **kw)

    def prior_sessions(self, now: dt.datetime, *, as_of: dt.datetime | None = None
                       ) -> PriorSessions:
        """The two prior sets for the Eastern date of ``now``, point in time at ``as_of``.

        ``as_of`` defaults to ``now``. The wiring passes ``min(now, today's open)``, so the
        day's sets are fixed from the open and a restart in the middle of the day reads the
        same sets: a version that became final after ``as_of`` (a hole refilled at 09:31) is
        not used that day. ``as_of`` after ``now`` is an error. Never raises on bad data; a
        naive time is an error.
        """
        _require_aware(now, "now")
        if as_of is None:
            as_of = now
        _require_aware(as_of, "as_of")
        if as_of > now:
            raise ValueError("as_of must not be later than now")
        today = now.astimezone(ET).date()
        pre_open = self._before_open(today, as_of)
        entry = self._entry
        if entry is not None and entry.today == today:
            if entry.as_of == as_of:
                return entry.result
            # Before the open the sets still move, so a read is kept for up to
            # REREAD_EVERY_S. From the open on, only an equal ``as_of`` is a repeat.
            if (pre_open and entry.pre_open
                    and 0.0 <= (as_of - entry.as_of).total_seconds() < REREAD_EVERY_S):
                return entry.result
        result = self._read(as_of, today)
        self._entry = _Entry(today, as_of, pre_open, result)
        return result

    @staticmethod
    def _before_open(today: dt.date, as_of: dt.datetime) -> bool:
        try:
            session = session_for(today)
        except Exception:
            return False
        return session is not None and as_of < session.open

    # --------------------------------------------------------------- read
    def _read(self, as_of: dt.datetime, today: dt.date) -> PriorSessions:
        try:
            return self._read_unchecked(as_of, today)
        except Exception as exc:        # a read that fails is "not enough", never a crash
            log.warning("multi_tf inputs: the prior sessions could not be read (%s: %s)",
                        type(exc).__name__, exc)
            why = f"the prior sessions could not be read ({type(exc).__name__})"
            return PriorSessions(today, as_of, (), (), why, (), (), why)

    def _read_unchecked(self, as_of: dt.datetime, today: dt.date) -> PriorSessions:
        days: list[tuple[dt.date, object]] = []          # newest first, with their sessions
        day = today
        while len(days) < LOOKBACK_SESSIONS:
            day -= dt.timedelta(days=1)
            if (today - day).days > 3 * LOOKBACK_SESSIONS:
                break
            session = session_for(day)
            if session is not None:
                days.append((day, session))
        bars = self._book.load_bars(self._symbol, "1m", self._source, as_of=as_of,
                                    sessions=LOOKBACK_SESSIONS + 1)
        by_day: dict[dt.date, list[Bar]] = {}
        for b in bars:
            by_day.setdefault(b.ts.astimezone(ET).date(), []).append(b)

        usable: list[PriorSession] = []
        first20: list[PriorSession] = []
        skipped_u: list[SkippedSession] = []
        skipped_f: list[SkippedSession] = []
        for day, session in days:
            need_u = len(usable) < PRIOR_SESSIONS_NEEDED
            need_f = len(first20) < PRIOR_SESSIONS_NEEDED
            if not (need_u or need_f):
                break
            expected = session.minutes
            kept: dict[dt.datetime, Bar] = {}
            for b in by_day.get(day, ()):
                if session.open <= b.ts < session.close and _present(b):
                    kept[b.ts] = b
            if not kept:
                why = "no final bars in the bar files at this time"
                if need_u:
                    skipped_u.append(SkippedSession(day, why))
                if need_f:
                    skipped_f.append(SkippedSession(day, why))
                continue
            missing = expected - len(kept)
            record = PriorSession(day, tuple(kept[k] for k in sorted(kept)), expected, missing)
            if need_u:
                problems = []
                if session.open not in kept:
                    problems.append("no 09:30 bar")
                if missing > MAX_MISSING_MINUTES:
                    problems.append(f"{missing} of {expected} minutes missing "
                                    f"(more than {MAX_MISSING_MINUTES})")
                if problems:
                    skipped_u.append(SkippedSession(day, "; ".join(problems)))
                else:
                    usable.append(record)
            if need_f:
                lacking = [k for k in range(FIRST_MINUTES)
                           if session.open + k * _ONE_MINUTE not in kept]
                if lacking:
                    skipped_f.append(SkippedSession(
                        day, f"{len(lacking)} of the {FIRST_MINUTES} minutes 09:30-09:49 "
                             f"missing"))
                else:
                    first20.append(record)
        usable.reverse()                                   # oldest first
        first20.reverse()
        return PriorSessions(
            today, as_of,
            tuple(usable), tuple(skipped_u), self._short(usable, "usable"),
            tuple(first20), tuple(skipped_f), self._short(first20, "first-20-minute"))

    @staticmethod
    def _short(found: list[PriorSession], kind: str) -> str | None:
        if len(found) >= PRIOR_SESSIONS_NEEDED:
            return None
        return (f"only {len(found)} {kind} prior sessions in the last {LOOKBACK_SESSIONS} "
                f"sessions (needs {PRIOR_SESSIONS_NEEDED})")


# ------------------------------------------------------------------ D2 label
@dataclass(frozen=True, slots=True)
class D2Result:
    """The volatility label of one market date, with the numbers it was made from.

    ``label`` is ``low``, ``middle``, ``high`` or ``unknown``. When it is ``unknown`` the
    numbers are ``None`` and ``reason`` says why: the rule must not trade on it.
    ``first_date`` and ``last_date`` are the oldest and newest close used; ``closes_sha256``
    is the digest of those closes (the day record stores the digest, never the closes).
    """

    label: str
    rv20: float | None
    q33: float | None
    q67: float | None
    first_date: dt.date | None
    last_date: dt.date | None
    n_closes: int
    closes_sha256: str | None
    reason: str | None

    @property
    def known(self) -> bool:
        return self.label != UNKNOWN


def _unknown(reason: str) -> D2Result:
    return D2Result(UNKNOWN, None, None, None, None, None, 0, None, reason)


def _market_date(today: dt.date | dt.datetime) -> dt.date:
    if isinstance(today, dt.datetime):
        return _require_aware(today, "today").astimezone(ET).date()
    if isinstance(today, dt.date):
        return today
    raise TypeError("today must be a date or an aware datetime")


def _quantile(sorted_values: list[float], q: float) -> float:
    """numpy's default (linear) quantile of an ascending list, step for step."""
    n = len(sorted_values)
    virtual = q * (n - 1)
    prev = math.floor(virtual)
    nxt = min(prev + 1, n - 1)
    gamma = virtual - prev
    a, b = sorted_values[prev], sorted_values[nxt]
    diff = b - a
    out = a + diff * gamma
    if gamma >= 0.5:
        out = b - diff * (1.0 - gamma)
    return out


def _sample_sd(values: list[float]) -> float:
    n = len(values)
    mean = math.fsum(values) / n
    return math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n - 1))


def d2_label(dated_closes, today) -> D2Result:
    """R-D's D2 label for the market date ``today`` from ``(date, close)`` rows.

    ``today`` is a date (the Eastern market date) or an aware datetime (read on its Eastern
    date; a naive one is an error). Never raises on bad rows: every problem is an ``unknown``
    label with a reason. See the module docstring for the definition and the checks.
    """
    market_day = _market_date(today)
    try:
        return _d2(dated_closes, market_day)
    except Exception as exc:
        return _unknown(f"the label could not be computed ({type(exc).__name__}: {exc})")


def _label_of(rv20: float, q33: float, q67: float) -> str:
    """R-D's cut: strictly below q33 is low, strictly above q67 is high, the rest middle."""
    return LOW if rv20 < q33 else (HIGH if rv20 > q67 else MIDDLE)


def _previous_session(day: dt.date) -> dt.date | None:
    d = day
    for _ in range(20):
        d -= dt.timedelta(days=1)
        if session_for(d) is not None:
            return d
    return None


def _d2(dated_closes, today: dt.date) -> D2Result:
    if dated_closes is None:
        return _unknown("no daily closes")
    try:
        rows = list(dated_closes)
    except TypeError:
        return _unknown("no daily closes (not a list of rows)")
    by_date: dict[dt.date, object] = {}
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            continue
        d, c = row
        if isinstance(d, dt.datetime):
            if d.tzinfo is None:
                continue
            d = d.astimezone(ET).date()
        if not isinstance(d, dt.date):
            continue
        if d >= today:                     # today's row (a forming bar) and any later one
            continue
        by_date[d] = c                     # a repeated date: the later row wins
    if not by_date:
        return _unknown("no daily closes before today")

    try:
        prev = _previous_session(today)
        if prev is None:
            return _unknown("the exchange calendar has no previous session")
        expected: list[dt.date] = []
        d = prev
        while len(expected) < D2_CLOSES_NEEDED and d.year >= 2000:
            if session_for(d) is not None:
                expected.append(d)
            d -= dt.timedelta(days=1)
    except Exception as exc:
        return _unknown(f"the exchange calendar could not be read ({type(exc).__name__})")

    newest = max(by_date)
    if newest != prev:
        return _unknown(f"the newest daily close is {newest}, but the previous session is "
                        f"{prev}; the window is not shifted, the label is unknown")
    missing = [d for d in expected if d not in by_date]
    if missing:
        more = f" (and {len(missing) - 1} more)" if len(missing) > 1 else ""
        return _unknown(f"the daily close of session {max(missing)} is missing{more}; "
                        f"{D2_CLOSES_NEEDED} consecutive sessions are needed")
    expected.reverse()                                      # oldest first
    closes: list[float] = []
    for d in expected:
        raw = by_date[d]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return _unknown(f"the daily close of {d} is not a number")
        c = float(raw)
        if not math.isfinite(c) or c <= 0.0:
            return _unknown(f"the daily close of {d} is not a positive finite number")
        closes.append(c)

    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    for i, r in enumerate(rets, start=1):
        if abs(r) > D2_SPLIT_LOG_RETURN:
            return _unknown(f"the daily log return into {expected[i]} is {r:+.3f}, above "
                            f"{D2_SPLIT_LOG_RETURN}: read as an unadjusted split")
    windows = [_sample_sd(rets[i:i + D2_RV_WINDOW])
               for i in range(len(rets) - D2_RV_WINDOW + 1)]          # 251 values
    hist, rv20 = windows[:D2_HISTORY], windows[D2_HISTORY]
    ordered = sorted(hist)
    q33, q67 = _quantile(ordered, 1.0 / 3.0), _quantile(ordered, 2.0 / 3.0)
    label = _label_of(rv20, q33, q67)
    digest = hashlib.sha256(
        "\n".join(f"{d.isoformat()}:{c!r}" for d, c in zip(expected, closes, strict=True))
        .encode()).hexdigest()
    return D2Result(label, rv20, q33, q67, expected[0], expected[-1], len(closes), digest, None)
