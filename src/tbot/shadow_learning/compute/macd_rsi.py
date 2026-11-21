"""The operator's MACD/RSI reversal rule, as pure functions (no I/O, no clock of its own).

**What this is.** On 18 Oct 2026 the operator wrote, about options on TSLA: "just use macd rsi
to buy a sell the options you can make money out of it. beacuse when macd and rsi at lowest and
buy it will go up and sell max money and when macd and rsi in top it iwll come down you can buy
puts you can make money. detect when flat and ignore." This module is that rule and nothing else:

* **CALL**: on the newest CLOSED five-minute bar, RSI(14) is at or under ``macd_rsi_rsi_low``
  (30) AND the MACD(12,26,9) histogram is under zero AND has just turned up
  (``h[t] > h[t-1]`` and ``h[t-1] <= h[t-2]``).
* **PUT**: the mirror -- RSI at or over ``macd_rsi_rsi_high`` (70), histogram over zero and
  just turned down.
* **Flat**: ADX(14) on the same five-minute bars under ``macd_rsi_adx_flat`` (20) is a market
  with no trend to reverse, and a raw signal in it is IGNORED (recorded as ``flat-ignored``).
* **Exit** (:func:`exit_reading`): a CALL lot is read for the operator's "sell max money" when
  RSI crosses back up through ``macd_rsi_rsi_exit`` (50) or the histogram turns down on a
  five-minute bar that closed after the fill; a PUT lot the mirror. The sale rung in
  ``tbot.risk.exits`` sells only IN PROFIT.

**NOT CLAIMED: profit, or an edge.** This repository's own evidence says the rule has shown none.
``docs/audit/research/entry-timing.md`` ("RESULT of the first study", run 5 Oct 2026, pre-
registered, 2,014 sessions of TSLA 1-minute bars): 1,526 reversal signals on five-minute RSI(14)/
MACD(12,26,9), fill at the next bar's open, **+0.58 bp at 30 minutes (t +0.25)**, -1.88 bp at 60
minutes (t -0.59), and a "sell when RSI/MACD reverse" exit that did WORSE than a plain hold
(**-4.77 bp, t -1.68**; hold-out 2024 on: -9.23 bp, t -2.07). Nothing cleared |t| 2.4 or the
4.6 bp economic floor, and the study ignores option decay and spreads, which can only make every
number worse. ``signal_desk`` measured RSI mean reversion at 40.0% against a 50.2% base. That
study's entry was "RSI crossed back out of 30/70 within three bars"; the operator's literal rule
used here fires while RSI is still at or under the line, which is a near cousin and has NOT been
measured on a long history. It is built because the operator decided to run it on PAPER money -- a
decision, not a finding -- and every boot line, document and page says so.

**Why it is not a signal-desk tag.** The desk's chart-carried readings are held at the chart cap
(``chart_cap``, at most 0.8 of the acting bar with live money) and ``propose_signal_desk`` clears
a reading only when its ACTABLE confidence reaches ``learning_act_threshold``, so a rule dressed as
a desk reading would silently never act. It is an isolated proposer beside the opening drive
(``tbot.app._macd_rsi_intents``) that shares the drive's contract selection and nothing else.

**Rules this module keeps** (each is a mistake this repository has paid for):

* *Closed bars only.* A five-minute bar is closed when its fifth minute has closed
  (``aggregate_bars``: all five one-minute bars present and final, and the bucket ended at least
  ``FINAL_GRACE_S`` before ``now``). The forming bar is never read.
* *Signals fire on a bar's close and fill on the next.* :func:`evaluate_bars` only ever speaks about the
  slot that has just CLOSED; the order is proposed on a cycle after it, and a signal more than one
  bar old is dropped (:data:`SIGNAL_VALID_S`).
* *Eastern dates.* The window and the session come from the exchange calendar on the Eastern date
  of ``now`` (``session_for(now.astimezone(ET).date())``), never the UTC date.
* *Unknown is not zero.* A bar that has not been served is ``stale``; an indicator that has not
  converged is ``warming``; a chart with holes is ``gap``. None of them is a "no signal" and none
  is a neutral value: each is recorded as what it is.
* *Indicators are the repository's own*, unchanged: ``rsi(values, 14)`` and ``macd(values, 12,
  26, 9)`` with their 180-bar warm-up, on the session-boundary-adjusted series
  (``BarSeries.gap_adjusted``) the chart gate also uses. ADX is the only new indicator here, and it
  has its own hand-computed test.
"""

from __future__ import annotations

import datetime as dt
import itertools
import logging
import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from tbot.compute.indicators import macd, rsi
from tbot.compute.regime import MAX_MISSED_BARS
from tbot.config import DEFAULTS
from tbot.data.bar_aggregate import FINAL_GRACE_S, aggregate_bars
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET, Session, session_for

log = logging.getLogger(__name__)

__all__ = [
    "ADX_PERIOD",
    "BAR_S",
    "DECISION_STATUSES",
    "MACD_RSI_CONFIDENCE",
    "MAX_HOLES",
    "RSI_PERIOD",
    "SIGNAL_CALL",
    "SIGNAL_PUT",
    "SIGNAL_VALID_S",
    "STALE_BAR_PERIODS",
    "STRATEGY",
    "BarReading",
    "Decision",
    "ExitReading",
    "MacdRsiProfile",
    "adx",
    "closed_five_minute_bars",
    "evaluate_bars",
    "exit_reading",
    "profile_from_config",
    "read_five",
    "window_bounds",
]

STRATEGY = "macd_rsi"
"""Written into every intent's ``meta`` (``strategy``, ``carried_by``, ``event_class``) so the
learning loop and the ledger grade this path on its own."""

MACD_RSI_CONFIDENCE = 0.55
"""The belief recorded behind an entry. Not a forecast and not an edge: the lowest confidence at
which this bot acts at all, the same constant the opening drive records. It is compared with
nothing; the capability ladder's ceiling still holds it down (``min`` with the level's ceiling)."""

SIGNAL_CALL = "macd_rsi_call"
SIGNAL_PUT = "macd_rsi_put"
"""The two graded signal names, written into the order's meta (``meta["macd_rsi"]["signal"]``)."""

BAR_S = 300.0
RSI_PERIOD = 14
ADX_PERIOD = 14
"""MACD(12, 26, 9) is :func:`tbot.compute.indicators.macd`'s own default; RSI(14) and ADX(14) are
the textbook periods. None of the three is a key: nothing here was fitted to a trade."""

STALE_BAR_PERIODS = 2
"""The newest SERVED five-minute bar may be at most this many bar periods old (10 minutes), or the
chart is ``stale`` and nothing is signalled. A vendor that stopped advancing still answers 200."""

SIGNAL_VALID_S = BAR_S
"""A signal is acted on only within ONE bar of its close. Older than that, a newer bar has closed
and the reading it was made on is no longer the chart's newest."""

MAX_HOLES = MAX_MISSED_BARS
"""Missing five-minute buckets tolerated in the newest session's worth of bars before the chart is
``gap`` and nothing is signalled. One definition of "too many missing bars": the chart gate's
(``tbot.compute.regime.MAX_MISSED_BARS``)."""

_SESSION_BARS = 78
"""Bars in a regular 6.5-hour session at five minutes: the look-back the hole count is made over."""

DECISION_STATUSES: tuple[str, ...] = (
    "signal", "flat-ignored", "no-signal", "warming", "stale", "gap", "no-bars", "out-of-window")
"""What :func:`evaluate_bars` can conclude. ``signal`` is the only one that can lead to an order; the
others are recorded as what they are (never merged into "no signal")."""


# ----------------------------------------------------------------------------- parameters
@dataclass(frozen=True, slots=True)
class MacdRsiProfile:
    """Everything the rule needs to know about ONE underlying, in one frozen value.

    The rule itself is symbol-agnostic: no symbol appears in this module's logic, and every number
    that could differ between underlyings (the RSI lines, the ADX flat line, the window, the profit
    target, the day's fires cap) arrives here. Today one profile is built, from configuration
    (:func:`profile_from_config`), for the one underlying this bot trades; a watcher for another
    underlying would build its own profile and call :func:`evaluate_bars` unchanged.
    """

    symbol: str
    rsi_low: float
    rsi_high: float
    rsi_exit: float
    adx_flat: float
    window_start_min: float
    """Minutes after the official open of the FIRST bar close a signal may come from (5 = 09:35, the
    first closed five-minute bar of the session)."""
    window_end_min: float
    """Minutes after the official open of the LAST bar close a signal may come from (330 = 15:00)."""
    take_profit_dollars: float
    """Dollars a contract above the price paid at which a lot THIS strategy opened is sold (30): the
    operator's "$30-$40 per trade". Read by the app's exit hook; it replaces the global $12 tier for
    those lots only."""
    max_fires_per_day: int
    """Entries per Eastern day. Read as a CEILING: anything that is not a whole number from 0 to
    the bound is 0 (refuse), never the default (loosen)."""
    min_dte: int
    """Calendar days to expiry below which the contract selection skips an expiry (5): the operator
    wants longer-dated contracts, which lose less to time. Read by the app's selection step."""
    rsi_period: int = RSI_PERIOD
    adx_period: int = ADX_PERIOD


_PARAM_KEYS: dict[str, str] = {
    "rsi_low": "macd_rsi_rsi_low",
    "rsi_high": "macd_rsi_rsi_high",
    "rsi_exit": "macd_rsi_rsi_exit",
    "adx_flat": "macd_rsi_adx_flat",
    "window_start_min": "macd_rsi_first_signal_min",
    "window_end_min": "macd_rsi_last_signal_min",
    "take_profit_dollars": "macd_rsi_take_profit_dollars",
}
"""Literal keys (not an f-string) so ``test_every_config_key_is_either_read_or_listed_as_pending``
finds each as a constant in the AST."""

_FIRES_KEY = "macd_rsi_max_fires_per_day"
_FIRES_BOUND = 15

_PARAM_RANGES: dict[str, tuple[float, float]] = {
    "macd_rsi_rsi_low": (10.0, 45.0),
    "macd_rsi_rsi_high": (55.0, 90.0),
    "macd_rsi_rsi_exit": (40.0, 60.0),
    "macd_rsi_adx_flat": (5.0, 40.0),
    "macd_rsi_first_signal_min": (5.0, 90.0),
    "macd_rsi_last_signal_min": (60.0, 385.0),
    "macd_rsi_take_profit_dollars": (20.0, 40.0),
    "macd_rsi_min_dte": (0.0, 30.0),
}
"""The reader's own lock, equal to the settings-row bounds (``config_table.BOUNDS``): a test holds
the two together. A hand-built configuration is checked here; a bad value falls back to the SHIPPED
default and says so once, never to whatever the bad value would have meant."""

_REPORTED: set[tuple[str, str]] = set()


def _number(config: Mapping, key: str) -> float:
    default = float(DEFAULTS[key])
    low, high = _PARAM_RANGES[key]
    raw = config.get(key, default)
    if (isinstance(raw, bool) or not isinstance(raw, (int, float))
            or not math.isfinite(raw) or not low <= raw <= high):
        if (key, repr(raw)) not in _REPORTED:
            _REPORTED.add((key, repr(raw)))
            log.error("%s=%r is not a number from %s to %s; the MACD/RSI rule uses the shipped %s "
                      "instead", key, raw, low, high, default)
        return default
    return float(raw)


def _fires_cap(config: Mapping) -> int:
    """The day's entries cap as a whole number, read as a CEILING: unreadable means 0, not default.

    ``opening_drive_max_fires_per_day`` is protected the same way (a sign typo must refuse, not
    loosen to the paper default). A value over the bound is held at the bound.
    """
    raw = config.get(_FIRES_KEY, DEFAULTS[_FIRES_KEY])
    if (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw)
            or raw != int(raw) or raw < 0):
        if (_FIRES_KEY, repr(raw)) not in _REPORTED:
            _REPORTED.add((_FIRES_KEY, repr(raw)))
            log.error("%s=%r is not a whole number from 0 to %d; the MACD/RSI strategy takes NO "
                      "entries until it is fixed", _FIRES_KEY, raw, _FIRES_BOUND)
        return 0
    return min(int(raw), _FIRES_BOUND)


def profile_from_config(config: Mapping, symbol: str) -> MacdRsiProfile:
    """The profile for ``symbol`` from ``config``. Never raises; a bad dial is the shipped default,
    a bad fires cap is zero entries."""
    values = {field: _number(config, key) for field, key in _PARAM_KEYS.items()}
    return MacdRsiProfile(symbol=symbol, max_fires_per_day=_fires_cap(config),
                          min_dte=int(_number(config, "macd_rsi_min_dte")), **values)


def window_bounds(session: Session, profile: MacdRsiProfile) -> tuple[dt.datetime, dt.datetime]:
    """``(first, last)``: the bar CLOSES a signal may come from, inclusive, on ``session``.

    ``first`` is ``open + window_start_min`` (09:35) and ``last`` is ``open + window_end_min`` (15:00) but never
    later than the close (an early-close day ends at 13:00, and 15:00 would be after it).
    """
    first = session.open + dt.timedelta(minutes=profile.window_start_min)
    last = min(session.open + dt.timedelta(minutes=profile.window_end_min), session.close)
    return first, last


# ----------------------------------------------------------------------------- the bars
def closed_five_minute_bars(one_minute: Sequence[Bar], now: dt.datetime) -> list[Bar]:
    """The five-minute bars that had CLOSED at ``now``, oldest first, from FINAL one-minute bars.

    ``one_minute`` is what the Webull book serves for a trading read: final minutes only
    (``WebullBarBook.trading_series("1m", now)``), so ``is_final`` is true of every minute handed in
    and "closed" is decided by :func:`~tbot.data.bar_aggregate.aggregate_bars`: all five minutes of
    the bucket present, the bucket ended at least ``FINAL_GRACE_S`` before ``now``, inside the
    session. A bucket with a missing minute is a HOLE, never an interpolation. The bar still forming
    at ``now`` is never in the result. ``ValueError`` on a naive ``now``.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    agg = aggregate_bars(one_minute, 5, now=now, is_final=lambda _ts: True)
    return sorted(agg.bars, key=lambda b: b.ts)


def adx(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
        period: int = ADX_PERIOD) -> list[float | None]:
    """Wilder's Average Directional Index, one value per bar (``None`` until it exists).

    The textbook construction, in this order (hand-computed in
    ``test_an_adx_flat_reading_disagreed_with_a_hand_computation``):

    * true range ``TR[i] = max(H-L, |H-Cprev|, |L-Cprev|)``; ``+DM[i] = H-Hprev`` when that is
      positive and greater than ``Lprev-L``, else 0; ``-DM[i] = Lprev-L`` when positive and greater
      than ``H-Hprev``, else 0 (bar 0 has none);
    * Wilder sums: the first is the plain sum of the first ``period`` values (bar ``period``), then
      ``S[i] = S[i-1] - S[i-1]/period + X[i]``;
    * ``+DI = 100 S(+DM)/S(TR)``, ``-DI = 100 S(-DM)/S(TR)``, ``DX = 100 |+DI - -DI| / (+DI + -DI)``
      (0 when both are 0);
    * ``ADX`` first = the mean of the first ``period`` DX values (bar ``2*period - 1``), then
      ``ADX[i] = (ADX[i-1] (period-1) + DX[i]) / period``.

    ``None`` before bar ``2*period - 1`` and wherever an input is not finite: unknown, never zero.
    """
    n = len(closes)
    if period <= 0:
        raise ValueError("period must be positive")
    if not (len(highs) == len(lows) == n):
        raise ValueError("highs, lows and closes must be the same length")
    out: list[float | None] = [None] * n
    if n < 2 * period:
        return out
    if not all(math.isfinite(v) for v in (*highs, *lows, *closes)):
        return out
    tr = [0.0] * n
    pdm = [0.0] * n
    mdm = [0.0] * n
    for i in range(1, n):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        pdm[i] = up if (up > down and up > 0.0) else 0.0
        mdm[i] = down if (down > up and down > 0.0) else 0.0
    s_tr = sum(tr[1:period + 1])
    s_p = sum(pdm[1:period + 1])
    s_m = sum(mdm[1:period + 1])
    dx: dict[int, float] = {}

    def _dx(a: float, b: float, t: float) -> float:
        if t <= 0.0:
            return 0.0
        pdi, mdi = 100.0 * a / t, 100.0 * b / t
        total = pdi + mdi
        return 0.0 if total <= 0.0 else 100.0 * abs(pdi - mdi) / total

    dx[period] = _dx(s_p, s_m, s_tr)
    for i in range(period + 1, n):
        s_tr = s_tr - s_tr / period + tr[i]
        s_p = s_p - s_p / period + pdm[i]
        s_m = s_m - s_m / period + mdm[i]
        dx[i] = _dx(s_p, s_m, s_tr)
        # (the running sums are kept in locals; only DX is needed below)
    first = 2 * period - 1
    value = sum(dx[i] for i in range(period, first + 1)) / period
    out[first] = value
    for i in range(first + 1, n):
        value = (value * (period - 1) + dx[i]) / period
        out[i] = value
    return out


def _holes_between(a: Bar, b: Bar) -> int:
    """Five-minute buckets missing between two consecutive served bars (0 when adjacent)."""
    day_a, day_b = a.ts.astimezone(ET).date(), b.ts.astimezone(ET).date()
    if day_a == day_b:
        return max(0, round((b.ts - a.ts).total_seconds() / BAR_S) - 1)
    # Across a session boundary: whatever of A's day is missing after A, plus whatever of B's day
    # is missing before B. Skipped days (weekends, holidays) are not holes.
    sa, sb = session_for(day_a), session_for(day_b)
    missing = 0
    if sa is not None:
        missing += max(0, round((sa.close - dt.timedelta(seconds=BAR_S) - a.ts).total_seconds()
                                / BAR_S))
    if sb is not None:
        missing += max(0, round((b.ts - sb.open).total_seconds() / BAR_S))
    return missing


def _is_next(a: Bar, b: Bar) -> bool:
    """Whether ``b`` is the bar that immediately follows ``a`` (same session, or session turn)."""
    return _holes_between(a, b) == 0 and b.ts > a.ts


@dataclass(frozen=True, slots=True)
class BarReading:
    """The newest closed five-minute bar and the indicators on it, or why there are none.

    ``state`` is ``ok`` only when every number needed is a real one. ``bar_ts`` is the bar's OPEN
    stamp (the repository's convention); ``closes_at`` is when it closed. Every indicator is
    ``None`` when it is not known -- never zero.
    """

    state: str
    why: str
    bar_ts: dt.datetime | None = None
    closes_at: dt.datetime | None = None
    age_s: float | None = None
    n_bars: int = 0
    holes: int = 0
    close: float | None = None
    rsi: float | None = None
    rsi_prev: float | None = None
    macd: float | None = None
    signal: float | None = None
    hist: float | None = None
    hist_prev: float | None = None
    hist_prev2: float | None = None
    adx: float | None = None
    move_pct: float | None = None
    """The newest closed bar's own move, ``close / open - 1``, in percent, signed. RECORD ONLY: a pump
    or dump is read off it afterwards and it changes no decision."""
    move_mult: float | None = None
    """That move as a signed multiple of the median ABSOLUTE move of the 20 bars before it (record
    only; ``None`` with fewer than 20 prior bars or a zero median)."""


def _pump_dump(five: Sequence[Bar]) -> tuple[float | None, float | None]:
    """``(move_pct, move_mult)`` of the newest bar of ``five`` (see :class:`BarReading`)."""
    if not five:
        return None, None

    def move(b: Bar) -> float | None:
        if not (_finite(b.open, b.close) and b.open > 0.0):
            return None
        return b.close / b.open - 1.0

    now_move = move(five[-1])
    if now_move is None:
        return None, None
    prior = [mv for mv in (move(b) for b in five[-21:-1]) if mv is not None]
    if len(prior) < 20:
        return now_move * 100.0, None
    median = statistics.median(abs(mv) for mv in prior)
    return now_move * 100.0, (now_move / median if median > 0.0 else None)


def _finite(*values: float | None) -> bool:
    return all(v is not None and math.isfinite(v) for v in values)


def read_five(five: Sequence[Bar], now: dt.datetime, profile: MacdRsiProfile) -> BarReading:
    """The indicators on the newest of ``five`` (closed five-minute bars, oldest first).

    Order of the refusals, each recorded as itself: no bars at all (``no-bars``); the newest served
    bar older than :data:`STALE_BAR_PERIODS` bar periods (``stale``); an indicator that has not
    converged (``warming``); the newest three bars not consecutive, or more than :data:`MAX_HOLES`
    missing buckets in the newest session's worth of bars (``gap``). Indicators run on the series
    with the overnight gap differenced out (``regular_session().gap_adjusted()``, as the chart gate
    reads it): RSI and MACD are recursive, and one overnight jump would propagate through every
    later reading.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    if not five:
        return BarReading(state="no-bars", why="no closed five-minute bar has been served")
    newest = five[-1]
    closes_at = newest.ts + dt.timedelta(seconds=BAR_S)
    age = (now - closes_at).total_seconds()
    move_pct, move_mult = _pump_dump(five)
    base = {"bar_ts": newest.ts, "closes_at": closes_at, "age_s": age, "n_bars": len(five),
            "move_pct": move_pct, "move_mult": move_mult}
    if age > STALE_BAR_PERIODS * BAR_S:
        stamp = f"{newest.ts.astimezone(ET):%a %H:%M}"
        return BarReading(
            state="stale", why=(f"the newest closed five-minute bar ({stamp} ET) closed "
                                f"{age / 60:.1f} minutes ago, past the "
                                f"{STALE_BAR_PERIODS * BAR_S / 60:.0f} the rule allows"), **base)

    series = BarSeries(profile.symbol, "5m", list(five)).regular_session().gap_adjusted()
    bars = series.bars
    closes = [b.close for b in bars]
    if not _finite(*closes) or any(c <= 0.0 for c in closes):
        return BarReading(state="gap", why="a closed bar carries no usable close", **base)
    r = rsi(closes, profile.rsi_period)
    m = macd(closes)
    a = adx([b.high for b in bars], [b.low for b in bars], closes, profile.adx_period)
    h0, h1, h2 = m.histogram[-1], m.histogram[-2], m.histogram[-3]
    if not _finite(r[-1], r[-2], h0, h1, h2, a[-1]):
        return BarReading(
            state="warming", why=(f"{len(bars)} closed five-minute bars; RSI and MACD publish "
                                  f"nothing before their warm-up and ADX needs {2 * profile.adx_period}"),
            **base)
    last3 = bars[-3:]
    if not (_is_next(last3[0], last3[1]) and _is_next(last3[1], last3[2])):
        return BarReading(
            state="gap", why=("the newest three closed bars are not consecutive "
                              f"({', '.join(f'{b.ts.astimezone(ET):%a %H:%M}' for b in last3)}), "
                              "so a histogram turn cannot be read"), **base)
    window = bars[-(_SESSION_BARS + 1):]
    holes = sum(_holes_between(x, y) for x, y in itertools.pairwise(window))
    base["holes"] = holes
    if holes > MAX_HOLES:
        return BarReading(
            state="gap", why=(f"{holes} five-minute buckets are missing from the newest session's "
                              f"bars, past the {MAX_HOLES} a chart is allowed"), **base)
    return BarReading(
        state="ok", why="", close=float(bars[-1].close), rsi=float(r[-1]), rsi_prev=float(r[-2]),
        macd=float(m.macd[-1]), signal=float(m.signal[-1]), hist=float(h0),
        hist_prev=float(h1), hist_prev2=float(h2), adx=float(a[-1]), **base)


# ----------------------------------------------------------------------------- the entry decision
@dataclass(frozen=True, slots=True)
class Decision:
    """What the rule concluded about the newest closed five-minute bar at ``at``.

    ``status`` is one of :data:`DECISION_STATUSES`. ``side`` is ``call`` or ``put`` for a raw signal
    -- ``signal``, and also ``flat-ignored`` (the side the signal WOULD have taken) -- else ``None``.
    ``in_window`` is whether the bar's close lies inside the signal window (09:35 to 15:00).
    """

    at: dt.datetime
    status: str
    reason: str
    reading: BarReading
    side: str | None = None
    in_window: bool = False
    slot_ts: dt.datetime | None = None
    """The OPEN stamp of the five-minute bar slot this decision is about (the bar that has just
    closed), set whenever the slot is inside the signal window; ``None`` otherwise."""

    @property
    def is_signal(self) -> bool:
        return self.status == "signal"

    @property
    def direction(self) -> str | None:
        return {"call": "up", "put": "down"}.get(self.side or "")

    @property
    def signal_name(self) -> str | None:
        return {"call": SIGNAL_CALL, "put": SIGNAL_PUT}.get(self.side or "")

    @property
    def signal_key(self) -> str | None:
        """The natural key of the signal: the bar's OPEN stamp (Eastern) and the side."""
        if self.side is None or self.reading.bar_ts is None:
            return None
        return f"{self.reading.bar_ts.astimezone(ET).isoformat()}|{self.side}"

    def record(self) -> dict:
        """The columns of one ``macd_rsi_bar`` row (``shadow_learning.storage.macd_rsi.record_bar`` keywords).

        Empty for a decision with no slot in the window (nothing is recorded for it). A slot whose
        bar was not served (``stale``, ``no-bars``) is keyed by the SLOT and carries no indicator
        numbers: the numbers on the reading belong to a different, older bar."""
        if self.slot_ts is None:
            return {}
        r = self.reading
        base = {"bar_ts": self.slot_ts, "closes_at": self.slot_ts + dt.timedelta(seconds=BAR_S),
                "status": self.status, "side": self.side, "reason": self.reason,
                "n_bars": r.n_bars, "holes": r.holes}
        if self.status in ("stale", "no-bars") and self.side is None:
            return base
        if r.bar_ts != self.slot_ts:
            return base
        return {**base, "rsi": r.rsi, "macd": r.macd, "signal": r.signal, "hist": r.hist,
                "hist_prev": r.hist_prev, "adx": r.adx, "close": r.close,
                "move_pct": r.move_pct, "move_mult": r.move_mult}

    def line(self) -> str:
        r = self.reading
        if r.state != "ok":
            return f"macd_rsi: {self.status} ({self.reason})"
        return (f"macd_rsi: {self.status}{'' if self.side is None else ' ' + self.side} on the "
                f"{r.bar_ts.astimezone(ET):%H:%M} bar: RSI {r.rsi:.1f}, MACD hist "
                f"{r.hist:+.3f} (prev {r.hist_prev:+.3f}, then {r.hist_prev2:+.3f}), "
                f"ADX {r.adx:.1f} -- {self.reason}")


def evaluate_bars(one_minute: Sequence[Bar], profile: MacdRsiProfile,
                  now: dt.datetime) -> Decision:
    """The rule on the newest closed five-minute bar at ``now``. Pure; ``ValueError`` on a naive clock.

    The ladder, cheapest and most often decisive first, so the reason returned is the binding one:
    no session today -> ``out-of-window``; the SLOT that has just closed (the newest bar boundary at
    least ``FINAL_GRACE_S`` behind ``now``, aligned to the session open) lies outside the 09:35 to
    15:00 window -> ``out-of-window``; no served bar -> ``no-bars``; the slot's bar was not served,
    or the newest served bar is more than two bar periods old -> ``stale``; indicators not converged
    -> ``warming``; holes -> ``gap``; then the raw conditions, the flat filter (``flat-ignored``) and
    the one-bar freshness of the signal (``stale``).

    The decision is about the SLOT, not about whichever bar happens to be newest: a feed that has
    not served the bar that just closed is ``stale`` for that slot, and the row is keyed by the slot
    (``Decision.slot_ts``), so a missing bar is recorded as missing instead of being read as the
    previous bar's "no signal" or silently skipped.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    five = closed_five_minute_bars(one_minute, now)
    reading = read_five(five, now, profile)
    if session is None:
        return Decision(now, "out-of-window", "the market is closed today", reading)
    first, last = window_bounds(session, profile)
    slot_close: dt.datetime | None = None
    if session.open <= local < session.close:
        slots = int((local - session.open - dt.timedelta(seconds=FINAL_GRACE_S)).total_seconds()
                    // BAR_S)
        slot_close = session.open + dt.timedelta(seconds=BAR_S * slots) if slots >= 1 else None
    if slot_close is None or not (first <= slot_close <= last):
        if local >= session.close:
            # After the close no slot is read at all, so ``slot_close`` is None; it is not "before the window"
            # (UI-N10, 20 Nov 2026: the page said "before the 09:35 ET window" all evening).
            why = (f"after the close ({session.close.astimezone(ET):%H:%M} ET): no bar is read until the next "
                   f"session's {first.astimezone(ET):%H:%M} ET window (the first bar close the rule reads)")
        elif slot_close is None or slot_close < first:
            why = (f"before the {first.astimezone(ET):%H:%M} ET window "
                   f"(the first bar close the rule reads)")
        else:
            why = (f"the bar that closed at {slot_close.astimezone(ET):%H:%M} is outside the "
                   f"{first.astimezone(ET):%H:%M}-{last.astimezone(ET):%H:%M} ET window")
        return Decision(now, "out-of-window", why, reading)
    slot_ts = slot_close - dt.timedelta(seconds=BAR_S)
    closes_at = reading.closes_at
    if reading.state == "no-bars":
        return Decision(now, "no-bars", reading.why, reading, in_window=True, slot_ts=slot_ts)
    if reading.state == "stale" or closes_at != slot_close:
        newest = f"{closes_at.astimezone(ET):%H:%M}" if closes_at is not None else "none"
        return Decision(
            now, "stale",
            (reading.why if reading.state == "stale" else
             f"the bar that closed at {slot_close.astimezone(ET):%H:%M} ET has not been served; "
             f"the newest is the {newest} close"),
            reading, in_window=True, slot_ts=slot_ts)
    if reading.state in ("warming", "gap"):
        return Decision(now, reading.state, reading.why, reading, in_window=True, slot_ts=slot_ts)

    r = reading
    assert r.rsi is not None and r.hist is not None and r.hist_prev is not None
    assert r.hist_prev2 is not None and r.adx is not None
    call = (r.rsi <= profile.rsi_low and r.hist < 0.0 and r.hist > r.hist_prev
            and r.hist_prev <= r.hist_prev2)
    put = (r.rsi >= profile.rsi_high and r.hist > 0.0 and r.hist < r.hist_prev
           and r.hist_prev >= r.hist_prev2)
    if not (call or put):
        return Decision(now, "no-signal", _why_not(r, profile), reading, in_window=True, slot_ts=slot_ts)
    side = "call" if call else "put"
    if r.adx < profile.adx_flat:
        return Decision(
            now, "flat-ignored",
            f"ADX {r.adx:.1f} is under {profile.adx_flat:g}: a flat market has no trend to "
            f"reverse, so the {side} signal is ignored", reading, side=side, in_window=True, slot_ts=slot_ts)
    age = (now - closes_at).total_seconds()
    if age > SIGNAL_VALID_S:
        return Decision(
            now, "stale",
            f"the {side} signal's bar closed {age:.0f}s ago; a signal older than one bar "
            f"({SIGNAL_VALID_S:.0f}s) is dropped", reading, side=side, in_window=True, slot_ts=slot_ts)
    return Decision(
        now, "signal",
        (f"RSI {r.rsi:.1f} {'<=' if call else '>='} "
         f"{profile.rsi_low if call else profile.rsi_high:g} and the MACD histogram "
         f"{r.hist:+.3f} is {'under' if call else 'over'} zero and just turned "
         f"{'up' if call else 'down'} (from {r.hist_prev:+.3f}, before that {r.hist_prev2:+.3f}); "
         f"ADX {r.adx:.1f} is over {profile.adx_flat:g}"),
        reading, side=side, in_window=True, slot_ts=slot_ts)


def _why_not(r: BarReading, p: MacdRsiProfile) -> str:
    """The first condition that failed, in words (for the recorded row and the page)."""
    assert r.rsi is not None and r.hist is not None and r.hist_prev is not None
    assert r.hist_prev2 is not None
    parts = []
    if p.rsi_low < r.rsi < p.rsi_high:
        parts.append(f"RSI {r.rsi:.1f} is between {p.rsi_low:g} and {p.rsi_high:g}")
    elif r.rsi <= p.rsi_low:
        if not r.hist < 0.0:
            parts.append(f"RSI {r.rsi:.1f} is low but the histogram {r.hist:+.3f} is not under zero")
        elif not r.hist > r.hist_prev:
            parts.append(f"RSI {r.rsi:.1f} is low but the histogram has not turned up "
                         f"({r.hist:+.3f} after {r.hist_prev:+.3f})")
        else:
            parts.append(f"RSI {r.rsi:.1f} is low but the histogram was already rising "
                         f"({r.hist_prev:+.3f} after {r.hist_prev2:+.3f}), so this is not the turn")
    else:
        if not r.hist > 0.0:
            parts.append(f"RSI {r.rsi:.1f} is high but the histogram {r.hist:+.3f} is not over zero")
        elif not r.hist < r.hist_prev:
            parts.append(f"RSI {r.rsi:.1f} is high but the histogram has not turned down "
                         f"({r.hist:+.3f} after {r.hist_prev:+.3f})")
        else:
            parts.append(f"RSI {r.rsi:.1f} is high but the histogram was already falling "
                         f"({r.hist_prev:+.3f} after {r.hist_prev2:+.3f}), so this is not the turn")
    return "; ".join(parts)


# ----------------------------------------------------------------------------- the exit reading
@dataclass(frozen=True, slots=True)
class ExitReading:
    """The operator's "sell max money" read for one MACD/RSI lot on the newest closed bar.

    ``fired`` is ``True`` when the newest closed five-minute bar (which closed AFTER the lot was
    filled) shows the reversal against the lot, ``False`` when it was read and does not, and
    ``None`` when it could not be read (no chart, stale, warming, holes): unknown sells nothing.
    ``bar_closes_at`` is when that bar closed. The sale itself is ``tbot.risk.exits``' rung, which
    sells only IN PROFIT on a fresh printed bid; this reading never sees a price.
    """

    fired: bool | None
    why: str
    bar_closes_at: dt.datetime | None = None
    rsi: float | None = None
    rsi_prev: float | None = None
    hist: float | None = None
    hist_prev: float | None = None


def exit_reading(side: str, one_minute: Sequence[Bar], *, opened_at: dt.datetime,
                 now: dt.datetime, profile: MacdRsiProfile) -> ExitReading:
    """Whether the chart says to sell a ``side`` ("call"/"put") lot filled at ``opened_at``.

    **Semantics, not a recipe.** Only the NEWEST closed five-minute bar speaks, and only if it
    closed after the fill (a reversal that happened before the lot existed is not a reason to sell
    it). For a CALL it fires when RSI has just crossed up through ``rsi_exit`` (previous bar at or
    under it, this bar over it) OR the histogram turned down (``h[t] < h[t-1]``); for a PUT when RSI
    has just crossed down through ``100 - rsi_exit`` OR the histogram turned up. It is recomputed
    from the bars every call, so a restart loses nothing, and it withdraws when the next bar no
    longer shows it. *Counter-case:* a call lot whose histogram ticks down once on bar 1 and then
    resumes up is read as "sell" for the five minutes that bar is the newest -- the rule is
    deliberately that quick, because the operator asked to "sell max money" at the top; whether it
    sells too early is what the replay and the graded rows measure, and nothing here claims it
    does not.
    """
    if now.tzinfo is None or opened_at.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    if side not in ("call", "put"):
        return ExitReading(None, f"unreadable lot side {side!r}")
    five = closed_five_minute_bars(one_minute, now)
    reading = read_five(five, now, profile)
    if reading.state != "ok":
        return ExitReading(None, f"no chart to read: {reading.why}")
    assert reading.closes_at is not None
    if reading.closes_at <= opened_at:
        return ExitReading(
            False, "no five-minute bar has closed since the fill",
            bar_closes_at=reading.closes_at)
    assert reading.rsi is not None and reading.rsi_prev is not None
    assert reading.hist is not None and reading.hist_prev is not None
    if side == "call":
        crossed = reading.rsi_prev <= profile.rsi_exit < reading.rsi
        turned = reading.hist < reading.hist_prev
        level = profile.rsi_exit
        what = ("RSI crossed up through {lvl:g} ({a:.1f} to {b:.1f})",
                "the MACD histogram turned down ({h1:+.3f} after {h0:+.3f})")
    else:
        level = 100.0 - profile.rsi_exit
        crossed = reading.rsi_prev >= level > reading.rsi
        turned = reading.hist > reading.hist_prev
        what = ("RSI crossed down through {lvl:g} ({a:.1f} to {b:.1f})",
                "the MACD histogram turned up ({h1:+.3f} after {h0:+.3f})")
    said = []
    if crossed:
        said.append(what[0].format(lvl=level, a=reading.rsi_prev, b=reading.rsi))
    if turned:
        said.append(what[1].format(h1=reading.hist, h0=reading.hist_prev))
    stamp = f"{(reading.closes_at - dt.timedelta(seconds=BAR_S)).astimezone(ET):%H:%M}"
    if said:
        return ExitReading(
            True, f"{side} lot, {stamp} bar: " + " and ".join(said),
            bar_closes_at=reading.closes_at, rsi=reading.rsi, rsi_prev=reading.rsi_prev,
            hist=reading.hist, hist_prev=reading.hist_prev)
    return ExitReading(
        False, f"{side} lot, {stamp} bar: RSI {reading.rsi:.1f}, histogram {reading.hist:+.3f} "
               f"after {reading.hist_prev:+.3f}: no reversal against the lot",
        bar_closes_at=reading.closes_at, rsi=reading.rsi, rsi_prev=reading.rsi_prev,
        hist=reading.hist, hist_prev=reading.hist_prev)
