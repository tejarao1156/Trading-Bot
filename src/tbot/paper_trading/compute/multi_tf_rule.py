"""The multi-timeframe buy rule (F2), as pure functions (G-A, 6 Dec 2026).

**What it is.** R-D's pre-registered rule F2 (``RD/PREREG.md`` section 5), with the operator's two decisions of Sun 6 Dec 2026
(timeframes 1, 5 and 15 minutes; Q1 "skip days with holes", called F2-d below). The rule decides ONE thing: whether the newest
final 1-minute bar is a buy candidate for ``long_term``. Everything after that (the picker, the cost gate, R2 to R23, the exits, the
money limits) is ``long_term``'s own and is not here.

**The rule.**

1. *The side.* Take the newest final 1-minute bar; it ends at ``t``. If ``|close / open(09:30) - 1| >= 0.15%`` (tolerance 1e-12) the
   side is the sign of the move: a call for up, a put for down. Otherwise there is no side.
2. *The window.* ``09:50 <= t < session close - 30 minutes``: 15:30 on a full day, 12:30 on a 13:00 close. The close comes from the
   caller (the exchange calendar), never from a typed time.
3. *The four checks* on the newest CLOSED 1-, 5- and 15-minute bar. All four, on all three timeframes:
   ``side x (bar close - 09:30 open) > 0``; ``side x (bar close - VWAP at that bar's close) > 0`` (VWAP = typical price x volume,
   cumulated from 09:30); ``sign(MACD(12,26,9) histogram) == side``; RSI(14, Wilder) ``> 50`` for a call, ``< 50`` for a put (exactly
   50 fails both). A timeframe with no closed bar fails. An indicator still in its 180-bar warm-up is unknown, and unknown fails.
4. *Not calm.* ``d2_label`` (the 20-day volatility tercile, an ARGUMENT: the caller computes it) is known and not "low"; AND D5a
   (the first 20 minutes' range against its median) is known and not "narrow". Unknown fails closed, with a reason.
5. *Not stale.* Act only when the newest final 1-minute bar ended at most 120 s before ``now``.

**F2-d (the one deviation from R-D's exact F2, the operator's Q1 answer "Skip days with holes").** R-D's D5a needs the 20 sessions
right before today to be all usable. F2-d uses the median of r20 over the 20 most recent prior sessions whose 09:30-09:49 minutes
are ALL present, whatever the rest of their day holds. There are TWO prior sets and they are chosen by two different rules:

* the indicator series (MACD and RSI per timeframe): the 20 most recent prior sessions that are *usable* in R-D's sense (the 09:30 bar
  present and at most 10 minutes missing in the whole day), plus today. Unusable sessions are left out. This is the "window" of the
  plan's table of differences (R-D runs the indicators over the whole history since 2018);
* D5a's median: the 20 most recent prior sessions with all of 09:30-09:49 present. A session with a hole at 15:06 is in this set and
  not in the first; a session with a hole at 09:41 and a whole day otherwise is in the first and not in this one.

**Pure.** No I/O, no clock read (``now`` is an argument), no settings read, no network. It imports only ``tbot.data.bars.Bar``,
``tbot.compute.indicators`` and the exchange zone. No engine, app, broker, storage or order path (a test checks this in a fresh
interpreter). One memo of the prior sessions' derived series is kept per list of ``SessionBars`` objects (they are immutable); it
changes speed only, never a result.

**Not claimed.** Any edge. R-D's own figures for this rule (F2, 1-, 5- and 15-minute bars; ``RD/REPORT.md`` section 5): +8.9 bp gross a
trade on TRAIN (388 trades) and +5.7 bp gross on VALIDATION (306 trades). Both are under the round-trip cost: about -5.7 and -8.7 bp a day
net at a 25 bp cost. On 20 recent trades the partial rule (the volatility label was unknown there) made +13.5 bp a day net at 25 bp: that
is insufficient. This module makes no claim about money. It says whether the rule's conditions hold.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics
import threading
from collections.abc import Sequence
from dataclasses import dataclass

from tbot.compute import indicators as ind
from tbot.data.bars import Bar
from tbot.market_calendar import ET

__all__ = [
    "CHECKS",
    "CUT_BEFORE_CLOSE_MIN",
    "D5A_FIRST_MINUTES",
    "D5A_NARROW",
    "D5A_WIDE",
    "DISPLAY_TIMEFRAMES",
    "ENTRY_AFTER_OPEN_MIN",
    "MAX_MISSING_MINUTES",
    "MOVE_THRESHOLD",
    "MOVE_TOLERANCE",
    "PRIOR_SESSIONS",
    "REASONS_FIXED",
    "RULE_TIMEFRAMES",
    "RULE_VERSION",
    "STALE_S",
    "ASignal",
    "SessionBars",
    "TfReading",
    "TfSeries",
    "Verdict",
    "a_signal",
    "d5a_label",
    "evaluate",
    "first20_range",
    "session_complete",
    "tf_bars",
    "timeframe_readings",
    "timeframe_series",
]

RULE_VERSION = "F2-v1"
"""The rule's version. A change to any number below is a NEW version (``F2-v2``) with its own entry; there is no setting for them."""
D5A_VARIANT = "F2-d"

MOVE_THRESHOLD = 0.0015
MOVE_TOLERANCE = 1e-12
ENTRY_AFTER_OPEN_MIN = 20          # the first t is 09:50
CUT_BEFORE_CLOSE_MIN = 30          # the last t is close - 30 minutes, exclusive
STALE_S = 120.0
PRIOR_SESSIONS = 20
MAX_MISSING_MINUTES = 10
D5A_FIRST_MINUTES = 20
D5A_NARROW = 0.7
D5A_WIDE = 1.3
RULE_TIMEFRAMES = (1, 5, 15)
DISPLAY_TIMEFRAMES = (1, 5, 10, 15, 30)
CHECKS = ("above_open", "above_vwap", "macd", "rsi")

REASONS_FIXED = (
    "before_0950", "after_cut", "no_0930_bar", "today_unusable", "stale_bar", "d2_unknown", "d2_low",
    "d5a_unknown", "d5a_narrow", "no_a_signal", "candidate",
)
"""The closed set of reason codes. The rest are ``tf<k>_fail:<check>`` (check in ``CHECKS`` or ``no_bar``) and ``fault:<class>``."""

_MIN = dt.timedelta(minutes=1)
_NEUTRAL = {"low": "low", "middle": "middle", "high": "high"}


# ----------------------------------------------------------------------------------------------- types
@dataclass(frozen=True, slots=True)
class SessionBars:
    """One prior session as the caller hands it: its own open and close (from the exchange calendar) and its final minute bars."""

    session_open: dt.datetime
    session_close: dt.datetime
    bars: tuple[Bar, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "bars", tuple(self.bars))
        if self.session_open.tzinfo is None or self.session_close.tzinfo is None:
            raise ValueError("a session's open and close must be timezone-aware")

    @property
    def date(self) -> dt.date:
        return self.session_open.astimezone(ET).date()


@dataclass(frozen=True, slots=True)
class ASignal:
    """A's 1-minute signal: ``side`` 1 (call), -1 (put) or 0 (none). ``t`` is the END of the newest final 1-minute bar."""

    side: int
    move: float | None
    t: dt.datetime | None
    open_px: float | None


@dataclass(frozen=True, slots=True)
class TfReading:
    """The newest CLOSED bar of one timeframe and the four checks. A check is True, False, or None (cannot be judged)."""

    k: int
    bar_end: dt.datetime | None
    close: float | None
    vwap: float | None
    macd_hist: float | None
    rsi: float | None
    above_open: bool | None
    above_vwap: bool | None
    macd: bool | None
    rsi_ok: bool | None

    @property
    def passed(self) -> bool:
        return self.bar_end is not None and all(x is True for x in (self.above_open, self.above_vwap, self.macd, self.rsi_ok))

    def first_failure(self) -> str | None:
        """The first check that is not True, in order, or ``no_bar``; None when all four hold."""
        if self.bar_end is None:
            return "no_bar"
        for name, value in zip(CHECKS, (self.above_open, self.above_vwap, self.macd, self.rsi_ok), strict=True):
            if value is not True:
                return name
        return None


@dataclass(frozen=True, slots=True)
class Verdict:
    """What ``evaluate`` says. ``passed`` is True only for the reason ``candidate``."""

    passed: bool
    reason: str
    side: int
    t: dt.datetime | None
    a_move: float | None
    readings: tuple[TfReading, ...]
    d2_label: str
    d5a_label: str
    r20: float | None
    r20_median: float | None
    prior_dates: tuple[dt.date, ...]        # D5a's set
    indicator_dates: tuple[dt.date, ...] = ()
    rule_version: str = RULE_VERSION
    d5a_variant: str = D5A_VARIANT

    @property
    def side_name(self) -> str | None:
        return "call" if self.side > 0 else "put" if self.side < 0 else None


# ----------------------------------------------------------------------------------------------- minutes
def _require_aware(ts: dt.datetime, what: str) -> dt.datetime:
    if ts.tzinfo is None:
        raise ValueError(f"{what} must be timezone-aware")
    return ts


def _n_slots(session_open: dt.datetime, session_close: dt.datetime) -> int:
    return int((session_close - session_open).total_seconds() // 60)


def _good(b: Bar) -> bool:
    px = (b.open, b.high, b.low, b.close)
    return all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in px) and math.isfinite(b.volume) and b.volume >= 0


def _slots(bars: Sequence[Bar], session_open: dt.datetime, n_slots: int | None, now: dt.datetime | None) -> dict[int, Bar]:
    """Minute slot (0 = the 09:30 bar) -> bar. Drops a bar that is off the minute grid, outside the session, still forming
    (its end is after ``now``), or unreadable (a missing minute is a hole, never a made-up bar). A repeat keeps the last."""
    out: dict[int, Bar] = {}
    for b in bars:
        _require_aware(b.ts, "a bar stamp")
        d = b.ts - session_open
        if d.microseconds or d.days < 0:
            continue
        secs = d.days * 86400 + d.seconds
        if secs % 60:
            continue
        s = secs // 60
        if n_slots is not None and s >= n_slots:
            continue
        if now is not None and b.ts + _MIN > now:
            continue
        if not _good(b):
            continue
        out[s] = b
    return out


@dataclass(slots=True)
class _Mins:
    """The minute series of one session, flat-filled (a missing minute: O=H=L=C = the previous close, volume 0)."""

    o: list[float]
    h: list[float]
    low: list[float]
    c: list[float]
    v: list[float]
    missing: int
    through: int          # how many slots the series covers


def _fill(slots: dict[int, Bar], through: int) -> _Mins | None:
    """None when there is no 09:30 bar (a series cannot start without it)."""
    if 0 not in slots or through < 1:
        return None
    o: list[float] = []
    h: list[float] = []
    low: list[float] = []
    c: list[float] = []
    v: list[float] = []
    missing = 0
    prev = slots[0].close
    for s in range(through):
        b = slots.get(s)
        if b is None:
            missing += 1
            o.append(prev); h.append(prev); low.append(prev); c.append(prev); v.append(0.0)   # noqa: E702
        else:
            o.append(b.open); h.append(b.high); low.append(b.low); c.append(b.close); v.append(b.volume)   # noqa: E702
            prev = b.close
    return _Mins(o, h, low, c, v, missing, through)


def _mins(bars: Sequence[Bar], session_open: dt.datetime, session_close: dt.datetime, now: dt.datetime | None) -> _Mins | None:
    """The session's flat-filled minute series. A past session (``now`` is None or at/after the close) is filled to its close; today
    is filled only up to its newest real bar (a minute that has not arrived yet is not "missing")."""
    n = _n_slots(session_open, session_close)
    slots = _slots(bars, session_open, n, now)
    if 0 not in slots:
        return None
    past = now is None or now >= session_close
    return _fill(slots, n if past else max(slots) + 1)


def session_complete(minute_bars: Sequence[Bar], session_open: dt.datetime, session_close: dt.datetime,
                     now: dt.datetime | None = None) -> bool:
    """The 09:30 bar is there and at most 10 minutes are missing. For today (``now`` before the close) this is "so far": the minutes up
    to the newest bar. For a past session (``now`` None or at/after the close) it is the whole session, through the close."""
    m = _mins(minute_bars, session_open, session_close, now)
    return m is not None and m.missing <= MAX_MISSING_MINUTES


def _tf_closes(m: _Mins, k: int) -> list[float]:
    return [m.c[(j + 1) * k - 1] for j in range(m.through // k)]


def tf_bars(minute_bars: Sequence[Bar], session_open: dt.datetime, session_close: dt.datetime, k: int,
            now: dt.datetime | None) -> list[Bar]:
    """The k-minute bars of ONE session, buckets aligned to the open (09:30). Each bar's ``ts`` is its OPEN.

    A missing minute is flat-filled; a trailing partial bucket is dropped; only buckets fully closed at ``now`` are returned.
    Empty when the session has no 09:30 bar. It does not judge whether the session is usable: ``session_complete`` does.
    """
    if k < 1:
        raise ValueError("k must be positive")
    m = _mins(minute_bars, session_open, session_close, now)
    if m is None:
        return []
    out = []
    for j in range(m.through // k):
        a, b = j * k, (j + 1) * k
        out.append(Bar(ts=session_open + dt.timedelta(minutes=a), open=m.o[a], high=max(m.h[a:b]), low=min(m.low[a:b]),
                       close=m.c[b - 1], volume=sum(m.v[a:b])))
    return out


# ----------------------------------------------------------------------------------------------- A's signal and D5a
def a_signal(today_minute_bars: Sequence[Bar], session_open: dt.datetime, now: dt.datetime) -> ASignal:
    """The newest final 1-minute bar (it ends at ``t``) and the side: the sign of ``close / open(09:30) - 1`` when its size is at least
    0.15% (tolerance 1e-12), else 0. A bar that has not closed by ``now`` is not used."""
    _require_aware(now, "now")
    slots = _slots(today_minute_bars, session_open, None, now)
    if 0 not in slots:
        return ASignal(0, None, None, None)
    last = max(slots)
    open0 = slots[0].open
    move = slots[last].close / open0 - 1.0
    t = session_open + dt.timedelta(minutes=last + 1)
    side = 0
    if abs(move) >= MOVE_THRESHOLD - MOVE_TOLERANCE:
        side = 1 if move > 0 else -1
    return ASignal(side, move, t, open0)


def first20_range(today_minute_bars: Sequence[Bar], session_open: dt.datetime, *, allow_holes: bool = False) -> float | None:
    """r20 = (max high - min low over 09:30-09:49) / the 09:30 open. None when a minute of the 20 is missing (the default: today and
    every session of D5a's prior set) or the 09:30 bar is missing. With ``allow_holes`` the present minutes are used (a flat-filled
    hole cannot widen the range); that is for display only, the rule never uses it."""
    slots = _slots(today_minute_bars, session_open, D5A_FIRST_MINUTES, None)
    if 0 not in slots:
        return None
    if not allow_holes and len(slots) < D5A_FIRST_MINUTES:
        return None
    hi = max(b.high for b in slots.values())
    lo = min(b.low for b in slots.values())
    return (hi - lo) / slots[0].open


def d5a_label(today_r20: float | None, prior_r20s: Sequence[float]) -> str:
    """"narrow" if r20 / median < 0.7, "wide" if > 1.3, "normal" otherwise; "unknown" if today's r20 is unknown, fewer than 20 prior
    values are given, a value is not a finite number, or the median is not above zero. More than 20 values: the LAST 20 (oldest first)."""
    if today_r20 is None or not math.isfinite(today_r20):
        return "unknown"
    vals = list(prior_r20s)[-PRIOR_SESSIONS:]
    if len(vals) < PRIOR_SESSIONS or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in vals):
        return "unknown"
    med = statistics.median(vals)
    if not med > 0:
        return "unknown"
    ratio = today_r20 / med
    return "wide" if ratio > D5A_WIDE else "narrow" if ratio < D5A_NARROW else "normal"


# ----------------------------------------------------------------------------------------------- the prior sessions
@dataclass(frozen=True, slots=True)
class _PriorData:
    dates: tuple[dt.date, ...]              # D5a's set: the 20 most recent with 09:30-09:49 all present
    r20: tuple[float, ...]
    indicator_dates: tuple[dt.date, ...]    # the indicator set: the 20 most recent usable sessions
    closes: dict[int, tuple[float, ...]]


_PRIOR_CACHE: dict[tuple, tuple[Sequence[SessionBars], _PriorData]] = {}
_PRIOR_LOCK = threading.Lock()
_PRIOR_CACHE_MAX = 4


def _prior_data(prior_sessions: Sequence[SessionBars], today: dt.date) -> _PriorData:
    """The two prior sets (F2-d) from the sessions given, those dated before ``today``, newest first: the 20 most recent USABLE ones
    for the indicator series, and the 20 most recent with all of 09:30-09:49 present for D5a. Memoised per list of immutable
    ``SessionBars`` (the memo holds the objects, so an id cannot be reused while it is kept)."""
    key = (today, tuple(id(s) for s in prior_sessions))
    with _PRIOR_LOCK:
        hit = _PRIOR_CACHE.get(key)
    if hit is not None:
        return hit[1]
    by_date: dict[dt.date, SessionBars] = {}
    for s in prior_sessions:
        if s.date < today:
            by_date[s.date] = s                      # a repeat of a date keeps the last one given
    usable: list[tuple[SessionBars, _Mins]] = []
    d5a: list[tuple[SessionBars, float]] = []
    for d in sorted(by_date, reverse=True):
        if len(usable) == PRIOR_SESSIONS and len(d5a) == PRIOR_SESSIONS:
            break
        s = by_date[d]
        if len(usable) < PRIOR_SESSIONS:
            m = _mins(s.bars, s.session_open, s.session_close, None)
            if m is not None and m.missing <= MAX_MISSING_MINUTES and m.through >= D5A_FIRST_MINUTES:
                usable.append((s, m))
        if len(d5a) < PRIOR_SESSIONS:
            r = first20_range(s.bars, s.session_open)
            if r is not None:
                d5a.append((s, r))
    usable.reverse()
    d5a.reverse()
    closes: dict[int, tuple[float, ...]] = {}
    for k in DISPLAY_TIMEFRAMES:
        acc: list[float] = []
        for _, m in usable:
            acc.extend(_tf_closes(m, k))
        closes[k] = tuple(acc)
    data = _PriorData(tuple(s.date for s, _ in d5a), tuple(r for _, r in d5a), tuple(s.date for s, _ in usable), closes)
    with _PRIOR_LOCK:
        while len(_PRIOR_CACHE) >= _PRIOR_CACHE_MAX:
            _PRIOR_CACHE.pop(next(iter(_PRIOR_CACHE)))
        _PRIOR_CACHE[key] = (prior_sessions, data)
    return data


# ----------------------------------------------------------------------------------------------- readings
def _today_vwap(m: _Mins) -> list[float | None]:
    """VWAP at the close of each minute, cumulated from 09:30 (typical price x volume); None until some volume has traded."""
    out: list[float | None] = []
    cv = 0.0
    cpv = 0.0
    for i in range(m.through):
        typ = (m.h[i] + m.low[i] + m.c[i]) / 3.0
        cv += m.v[i]
        cpv += typ * m.v[i]
        out.append(cpv / cv if cv > 0 else None)
    return out


def _reading(k: int, m: _Mins, vw: list[float | None], prior_closes: Sequence[float], side: int,
             session_open: dt.datetime) -> TfReading:
    nb = m.through // k
    if nb < 1:
        return TfReading(k, None, None, None, None, None, None, None, None, None)
    today_closes = _tf_closes(m, k)
    series = list(prior_closes) + today_closes
    hist = ind.macd(series).histogram[-1]
    rs = ind.rsi(series)[-1]
    close = today_closes[-1]
    vwap = vw[nb * k - 1]
    open0 = m.o[0]
    if side == 0:
        a = b = mc = rc = None
    else:
        a = (close > open0) if side > 0 else (close < open0)
        b = None if vwap is None else ((close > vwap) if side > 0 else (close < vwap))
        mc = None if hist is None else ((hist > 0) if side > 0 else (hist < 0))
        rc = None if rs is None else ((rs > 50) if side > 0 else (rs < 50))
    return TfReading(k, session_open + dt.timedelta(minutes=nb * k), close, vwap, hist, rs, a, b, mc, rc)


def timeframe_readings(today_minute_bars: Sequence[Bar], prior_sessions: Sequence[SessionBars], session_open: dt.datetime,
                       session_close: dt.datetime, now: dt.datetime, side: int,
                       ks: Sequence[int] = RULE_TIMEFRAMES) -> tuple[TfReading, ...]:
    """The newest closed bar of each timeframe in ``ks``, with its values and the four checks for ``side`` (0: values only, the
    checks are None). The indicators run over the 20 most recent complete prior sessions plus today. ``ks`` may include 10 and 30
    (shown on the page, "not used by the rule")."""
    _require_aware(now, "now")
    for k in ks:
        if k not in DISPLAY_TIMEFRAMES:
            raise ValueError(f"unsupported timeframe {k}")
    m = _mins(today_minute_bars, session_open, session_close, now)
    today = session_open.astimezone(ET).date()
    prior = _prior_data(prior_sessions, today)
    if m is None:
        return tuple(TfReading(k, None, None, None, None, None, None, None, None, None) for k in ks)
    vw = _today_vwap(m)
    return tuple(_reading(k, m, vw, prior.closes[k], side, session_open) for k in ks)


# ----------------------------------------------------------------------------------------------- the chart's series
@dataclass(frozen=True, slots=True)
class TfSeries:
    """Every closed bar of ONE timeframe for the Tesla chart (display only), with the rule's own VWAP, MACD and RSI at each bar's end.

    The lists are parallel, oldest first. ``end`` is the bar's end (``tf_bars``'s ``ts`` is its open). ``filled`` is how many of the bar's minutes were
    flat-filled. ``rule_had_bar`` is False where the live rule, run at that bar's own end, would have read another bar (the bar's last minute was a hole: the
    rule fills today only up to its newest real bar). ``history`` is how many closes the indicators ran over at the newest bar (prior sessions plus today;
    the indicators are None below 181). ``indicators`` is False when they were not asked for."""

    k: int
    end: tuple[dt.datetime, ...]
    o: tuple[float, ...]
    h: tuple[float, ...]
    l: tuple[float, ...]   # noqa: E741
    c: tuple[float, ...]
    filled: tuple[int, ...]
    vwap: tuple[float | None, ...]
    macd: tuple[float | None, ...]
    signal: tuple[float | None, ...]
    hist: tuple[float | None, ...]
    rsi: tuple[float | None, ...]
    rule_had_bar: tuple[bool, ...]
    history: int
    indicators: bool


def timeframe_series(today_minute_bars: Sequence[Bar], prior_sessions: Sequence[SessionBars], session_open: dt.datetime,
                     session_close: dt.datetime, now: dt.datetime, k: int, *, indicators: bool = True) -> TfSeries:
    """The k-minute bars of today with the rule's indicators at EVERY bar, in one pass (display only; nothing decides from it).

    The minute series, its fill, the bucketing, the VWAP, the prior closes and the MACD and RSI are the rule's own helpers and the rule's own indicator
    functions, over the same input as ``timeframe_readings``. Both indicators are forward recursions, so the value at bar j depends only on the closes up to j:
    at each bar whose ``rule_had_bar`` is True the row equals ``timeframe_readings`` run at that bar's end, field for field. ``k`` is a timeframe the page
    shows (``DISPLAY_TIMEFRAMES``). With ``indicators`` False the prior sessions are not read and MACD, signal and RSI are None."""
    _require_aware(now, "now")
    if k not in DISPLAY_TIMEFRAMES:
        raise ValueError(f"unsupported timeframe {k}")
    m = _mins(today_minute_bars, session_open, session_close, now)
    if m is None or m.through // k < 1:
        return TfSeries(k, (), (), (), (), (), (), (), (), (), (), (), (), 0, indicators)
    n_slots = _n_slots(session_open, session_close)
    real = _slots(today_minute_bars, session_open, n_slots, now)
    past = now >= session_close
    nb = m.through // k
    vw = _today_vwap(m)
    closes = _tf_closes(m, k)
    prior: tuple[float, ...] = ()
    if indicators:
        prior = _prior_data(prior_sessions, session_open.astimezone(ET).date()).closes[k]
    series = list(prior) + closes
    if indicators:
        mac = ind.macd(series)
        macd_line, sig_line, hist_line = mac.macd[len(prior):], mac.signal[len(prior):], mac.histogram[len(prior):]
        rs = ind.rsi(series)[len(prior):]
    else:
        macd_line = sig_line = hist_line = rs = [None] * nb
    end: list[dt.datetime] = []
    o: list[float] = []
    h: list[float] = []
    low: list[float] = []
    filled: list[int] = []
    had: list[bool] = []
    for j in range(nb):
        a, b = j * k, (j + 1) * k
        end.append(session_open + dt.timedelta(minutes=b))
        o.append(m.o[a])
        h.append(max(m.h[a:b]))
        low.append(min(m.low[a:b]))
        filled.append(sum(1 for i in range(a, b) if i not in real))
        had.append((b - 1) in real or (past and j == nb - 1))
    return TfSeries(k, tuple(end), tuple(o), tuple(h), tuple(low), tuple(closes), tuple(filled), tuple(vw[(j + 1) * k - 1] for j in range(nb)),
                    tuple(macd_line), tuple(sig_line), tuple(hist_line), tuple(rs), tuple(had), len(series), indicators)


# ----------------------------------------------------------------------------------------------- the rule
def _no(reason: str, *, side: int = 0, t: dt.datetime | None = None, move: float | None = None,
        readings: tuple[TfReading, ...] = (), d2: str = "unknown", d5a: str = "unknown", r20: float | None = None,
        med: float | None = None, dates: tuple[dt.date, ...] = (), idates: tuple[dt.date, ...] = ()) -> Verdict:
    return Verdict(False, reason, side, t, move, readings, d2, d5a, r20, med, dates, idates)


def _d2(label: object) -> str:
    return _NEUTRAL.get(label, "unknown") if isinstance(label, str) else "unknown"


def evaluate(today_minute_bars: Sequence[Bar], prior_sessions: Sequence[SessionBars], session_open: dt.datetime,
             session_close: dt.datetime, now: dt.datetime, d2_label: str | None) -> Verdict:
    """Whether the newest final 1-minute bar is a buy candidate. Never raises: a fault is ``passed=False``, reason ``fault:<class>``.

    ``today_minute_bars``: today's FINAL 1-minute bars (``Bar.ts`` is the bar's OPEN). ``prior_sessions``: earlier sessions as
    ``SessionBars``, any number, any order; the 20 most recent complete ones are used (F2-d). ``session_open`` and ``session_close``:
    today's, from the exchange calendar. ``d2_label``: "low", "middle", "high" or None/"unknown", computed by the caller; anything
    that is not exactly one of the three known words is unknown and fails closed.
    """
    try:
        return _evaluate(today_minute_bars, prior_sessions, session_open, session_close, now, d2_label)
    except Exception as exc:
        return _no(f"fault:{type(exc).__name__}")


def _evaluate(today_bars: Sequence[Bar], prior_sessions: Sequence[SessionBars], session_open: dt.datetime,
              session_close: dt.datetime, now: dt.datetime, d2_label: object) -> Verdict:
    _require_aware(now, "now")
    _require_aware(session_open, "session_open")
    _require_aware(session_close, "session_close")
    d2 = _d2(d2_label)
    n = _n_slots(session_open, session_close)
    slots = _slots(today_bars, session_open, n, now)
    if 0 not in slots:
        return _no("no_0930_bar", d2=d2)
    last = max(slots)
    t = session_open + dt.timedelta(minutes=last + 1)
    open0 = slots[0].open
    move = slots[last].close / open0 - 1.0
    side = 0
    if abs(move) >= MOVE_THRESHOLD - MOVE_TOLERANCE:
        side = 1 if move > 0 else -1
    base = {"side": side, "t": t, "move": move, "d2": d2}
    if t < session_open + dt.timedelta(minutes=ENTRY_AFTER_OPEN_MIN):
        return _no("before_0950", **base)
    if t >= session_close - dt.timedelta(minutes=CUT_BEFORE_CLOSE_MIN):
        return _no("after_cut", **base)
    m = _fill(slots, last + 1)
    if m is None or m.missing > MAX_MISSING_MINUTES:
        return _no("today_unusable", **base)
    if (now - t).total_seconds() > STALE_S:
        return _no("stale_bar", **base)
    if d2 == "unknown":
        return _no("d2_unknown", **base)
    if d2 == "low":
        return _no("d2_low", **base)
    today = session_open.astimezone(ET).date()
    prior = _prior_data(prior_sessions, today)
    r20 = first20_range(today_bars, session_open)
    label = d5a_label(r20, prior.r20)
    med = statistics.median(prior.r20[-PRIOR_SESSIONS:]) if len(prior.r20) >= PRIOR_SESSIONS else None
    base.update(d5a=label, r20=r20, med=med, dates=prior.dates, idates=prior.indicator_dates)
    if label == "unknown":
        return _no("d5a_unknown", **base)
    if label == "narrow":
        return _no("d5a_narrow", **base)
    if side == 0:
        return _no("no_a_signal", **base)
    vw = _today_vwap(m)
    readings = tuple(_reading(k, m, vw, prior.closes[k], side, session_open) for k in RULE_TIMEFRAMES)
    base["readings"] = readings
    for r in readings:
        bad = r.first_failure()
        if bad is not None:
            return _no(f"tf{r.k}_fail:{bad}", **base)
    return Verdict(True, "candidate", side, t, move, readings, d2, label, r20, med, prior.dates, prior.indicator_dates)
