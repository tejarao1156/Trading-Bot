"""The 18 adapted entry signals (docs/strategy-space.md sections 2, 3 and 13).

One rule, two call paths. `evaluate` reads the latest closed bar of a `BarSet`;
`history_fires` walks a whole history. Both run the SAME function (`_compute`) over the
bars and read the SAME flags (`_fires`), so for every closed bar `t`,
`evaluate(spec, barset_as_of(t))` fires on a side if and only if `history_fires` holds a
`Fire` for that side with `bar_end == t`. Every indicator below depends only on the bars
up to its own bar, which is what makes the two paths agree.

The fire rule (section 2, rule 5), edge-triggered
-------------------------------------------------
A side fires on a closed bar where its entry condition holds AND was KNOWN to be false on
the previous closed bar of the same timeframe. Three consequences, each with a test:

* RSI under 30 for five 5-minute bars fires once, on the first of them.
* RSI 29, 31, 29 fires twice (bars 1 and 3): a bar on which the condition is false
  re-arms it.
* The first bar on which a reading exists has no earlier reading, so no cross can be
  established on it. That bar does not fire; the reading says so. Unknown is not false.

S-PULLBACK and S-BRK20D say "first time this session" (section 3): they fire at most once
per side per Eastern session, on the first 1-minute close that meets the condition. A
session whose 1-minute bars do not start at the open is unreadable for them: "first" cannot
be known when the opening minutes are missing. Nor can it be known across a missing minute
inside the session: every later minute of that session is unreadable.

Warm-up (rule 4)
----------------
Until `spec.warmup_bars` closed bars of the series the spec names exist, `evaluate`
refuses both sides with "warm-up: need N daily bars, have M". Nothing is estimated and
nothing is filled. The numbers are the pre-registered ones. For twelve of the eighteen
(the RSI, momentum, Donchian, Bollinger, EMA, hourly-SMA and MACD signals and the weekly
RSI) the table counts the bars needed for the current reading only, so the first bar after
warm-up cannot fire (see the first-bar rule above); the three moving-average crosses count
one more bar and can fire on their first.

Timeframes read (the keys `bars` must hold)
-------------------------------------------
"1d" only: S-SMA2050D, S-RSI35D, S-RSI40D, S-RSI38D, S-MOM126D, S-DON55D, S-SMA50200D,
S-BB20D, S-MACDD, S-MA63252D. "1d" and "1w": S-RSI35W. "5m": S-RSI30M5. "15m": S-RSI35M15.
"60m": S-SMA1030H1. "1m": S-EMA921M1. "1m" and "1d": S-PULLBACK, S-BRK20D. "1m" and "30m":
S-BRK12M30. `bars.build_barset(...).bars` holds all of them. `evaluate` refuses a spec whose
timeframe is absent; `history_fires` raises ValueError.

Stale and forming bars
----------------------
A `BarSet` whose `stale` is set refuses both sides with that reason. A bar whose end is
after `barset.as_of` is dropped before any indicator runs: a signal never reads a bar that
is still forming, even if the caller passed it. A daily or weekly signal also refuses when
the newest daily bar is older than the last completed session ("daily bars end at 2026-10-28;
the last completed session is 2026-10-30"): a source that answers is not a source that is
current. `Fire.bar_end` and `Reading.bar_end` are stamped Eastern.

Bars that are not prices, and holes between bars
------------------------------------------------
A bar whose prices are not prices (`bars.price_ok`: finite, above zero, not above the
sentinel ceiling, low not above high) is dropped before any indicator runs: a zero never
reaches a division and a vendor's 9.2e9 "undefined price" never fabricates a cross.

A dropped bar is a hole, like a session the source did not publish or a bucket the bar
builders dropped for a missing minute. **A hole is never read across.** A window of N bars
means N bars in a row on the exchange calendar (`_adjacent`: a weekend, a holiday, an early
close and the clock change are not holes), a smoothing is not carried over a missing bar,
and a cross needs the bar right before it:

* The one-series signals (SMA, EMA, MACD, RSI, Donchian, momentum, Bollinger) are read per
  run of consecutive bars (`_parts`, `_stitch`). Each run has its own warm-up and its first
  readable bar cannot fire. A run shorter than the warm-up refuses with "warm-up: need 51
  daily bars, have 9 since the last gap in the bars".
* The weekly RSI smooths each run of consecutive daily bars on its own.
* S-PULLBACK and S-BRK20D refuse when a session is missing inside the daily window their
  level is read over, and for the rest of a session after a missing minute.
* S-BRK12M30 refuses when a bucket is missing inside the prior twelve 30-minute bars, and a
  missing minute leaves no earlier 1-minute reading to cross from.

The price is availability: after a hole a signal waits out its warm-up again (S-MA63252D a
year of sessions). The alternative reads a different stretch of time than the rule names,
and the live path would then differ from the backtest it was chosen on. `evaluate` and
`history_fires` apply the same rule, so they still agree bar for bar.

Indicator definitions, verified against the gallery source (not recalled)
-------------------------------------------------------------------------
Strategy files: https://github.com/QuantJourneyOrg/quantjourney-bt/tree/main/strategies
The indicator library `quantjourney_ti` 0.3.2 is a separate MIT package; its numba kernels
(the path used when numba is installed, which the package requires) define:

* SMA: the mean of the last n closes (`_calculate_sma_numba`).
* EMA (W08 through `ti.EMA`): seeded with the simple mean of the first n closes at index
  n-1, then `ema += (price - ema) * 2/(n+1)`. Same as `tbot.compute.indicators.ema`.
* RSI (all RSI strategies through `ti.RSI`): Wilder smoothing, seeded with the simple mean
  of the first 14 changes at index 14, then `avg = (avg*13 + change)/14`. A window with no
  gain and no loss reads 50.0 (the repository's `rsi` reads 100.0 there), so it is
  implemented here.
* Bollinger (W21, written inline in the strategy file at line 51): `close.rolling(20).std()`
  is pandas' default, `ddof=1` (the sample standard deviation). The library's own
  Bollinger kernel uses `ddof=0`; the strategy does not call it.
* MACD (W22, inline at lines 49-52): `ewm(span=n, adjust=False)`, which is seeded with the
  FIRST value rather than a mean, for the 12 and 26 lines and again for the 9-line signal.
  `tbot.compute.indicators.macd` seeds with means, so it is NOT used.

A recursive indicator makes a value depend on how much history precedes it. `evaluate`
uses all the history it is given. Two histories that differ in their first bars agree on an
EMA-based value to within `(1-a)**k` of the seed error after `k` bars, `a = 2/(n+1)`: for the
slow MACD line (n=26) 270 bars give 1e-9 and for the 21-bar EMA 220 bars do. Give these two
signals at least 300 bars in a row, as
`test_a_short_history_moved_an_ema_signal_more_than_documented` shows. Wilder's RSI forgets
at 13/14 per bar, so the same 300 bars bound it too; the SMAs, the Bollinger band and the
breakout levels depend on their own window only.

Known limit: closedness is `bar.end <= as_of`. The caller must pass only 1-minute bars the
venue has finalised (`bar_stage.trading_series` serves a minute 5 seconds after it ends).
The adapters trust the stamps they are handed except where `bars.py` can check them (a
`BarSeries` must be one-minute; a daily bar must carry its session's open and close).
"""

from __future__ import annotations

import bisect
import datetime as dt
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from tbot.compute.indicators import ema as _ema_sma_seeded
from tbot.market_calendar import ET, Session, session_for
from tbot.shadow_learning.strategy_space.bars import price_ok
from tbot.shadow_learning.strategy_space.types import (
    DAILY_ACT_AFTER,
    INTRADAY,
    SIDES,
    Bar,
    BarSet,
    Fire,
    Reading,
    Side,
    SignalSpec,
)

__all__ = ["actionable_at", "evaluate", "history_fires"]

_LABEL = {"1m": "1-minute", "5m": "5-minute", "15m": "15-minute", "30m": "30-minute",
          "60m": "60-minute", "1d": "daily", "1w": "weekly"}

# How each strategy id is computed. The numbers live in `catalog.SPECS` params, not here.
_FAMILY = {
    "S-SMA2050D": "sma_cross", "S-SMA50200D": "sma_cross", "S-MA63252D": "sma_cross",
    "S-SMA1030H1": "sma_cross",
    "S-EMA921M1": "ema_cross",
    "S-MACDD": "macd",
    "S-RSI35D": "rsi", "S-RSI40D": "rsi", "S-RSI38D": "rsi", "S-RSI30M5": "rsi",
    "S-RSI35M15": "rsi",
    "S-RSI35W": "rsi_weekly",
    "S-DON55D": "donchian",
    "S-MOM126D": "momentum",
    "S-BB20D": "bollinger",
    "S-PULLBACK": "pullback",
    "S-BRK20D": "daily_break",
    "S-BRK12M30": "bar_break",
}


class _Missing(Exception):
    """A timeframe the spec needs is absent from the bar mapping."""

    def __init__(self, timeframe: str) -> None:
        super().__init__(timeframe)
        self.timeframe = timeframe


@dataclass(frozen=True)
class _Obs:
    """One bar's reading of one side's entry condition. `holds` None means unknown."""

    holds: bool | None
    strength: float | None = None
    values: Mapping[str, float | None] = field(default_factory=dict)
    why: str = ""   # when `holds` is None: why this bar cannot be read


_UNKNOWN = _Obs(None)


@dataclass
class _Run:
    """The per-bar observations of one spec over one bar mapping."""

    ends: list[dt.datetime] = field(default_factory=list)
    days: list[dt.date] = field(default_factory=list)
    call: list[_Obs] = field(default_factory=list)
    put: list[_Obs] = field(default_factory=list)
    per_session: bool = False
    refused: str | None = None
    last_end: dt.datetime | None = None
    # Indexes of bars that do NOT follow the bar before them on the calendar. A cross needs
    # a known earlier reading on the bar right before, so none is established on these.
    restarts: set[int] = field(default_factory=set)


# --------------------------------------------------------------------------- indicators
def _sma(values: Sequence[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for i in range(n - 1, len(values)):
        out[i] = math.fsum(values[i - n + 1:i + 1]) / n
    return out


def _std_sample(window: Sequence[float]) -> float:
    """Sample standard deviation (ddof=1), two-pass: pandas' `rolling(n).std()` default."""
    n = len(window)
    mean = math.fsum(window) / n
    return math.sqrt(math.fsum((x - mean) ** 2 for x in window) / (n - 1))


def _rsi_wilder(values: Sequence[float], period: int) -> list[float | None]:
    """The gallery library's RSI: Wilder, mean-seeded; flat window reads 50.0."""
    n = len(values)
    out: list[float | None] = [None] * n
    if period <= 0 or n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        change = values[i] - values[i - 1]
        if change > 0:
            gains[i] = change
        elif change < 0:
            losses[i] = -change
    avg_gain = math.fsum(gains[1:period + 1]) / period
    avg_loss = math.fsum(losses[1:period + 1]) / period
    for i in range(period, n):
        if i > period:
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_gain == 0 and avg_loss == 0:
            out[i] = 50.0
        elif avg_loss == 0:
            out[i] = 100.0
        else:
            out[i] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return out


def _ewm_first_value(values: Sequence[float], span: int) -> list[float]:
    """pandas `ewm(span=span, adjust=False).mean()`: seeded with the first value."""
    alpha = 2.0 / (span + 1.0)
    out: list[float] = []
    prev = 0.0
    for i, x in enumerate(values):
        prev = x if i == 0 else prev * (1.0 - alpha) + x * alpha
        out.append(prev)
    return out


# ------------------------------------------------------------------------------- helpers
def _aware(ts: dt.datetime, what: str) -> dt.datetime:
    if ts.tzinfo is None:
        raise ValueError(f"{what} must be timezone-aware")
    return ts


def _get(bars: Mapping[str, Sequence[Bar]], tf: str) -> list[Bar]:
    """The timeframe's bars, oldest first. A bar whose prices are not prices is dropped.

    `bars.price_ok` is the rule (finite, above zero, below the sentinel ceiling, low not
    above high). A dropped bar is a hole in the series, and a hole is never read across
    (`_parts`).
    """
    if tf not in bars:
        raise _Missing(tf)
    return sorted((b for b in bars[tf] if price_ok(b.open, b.high, b.low, b.close)),
                  key=lambda b: b.start)


def _warm(spec: SignalSpec, tf: str, have: int, *, gap: bool = False) -> str:
    text = f"warm-up: need {spec.warmup_bars} {_LABEL[tf]} bars, have {have}"
    return text + " since the last gap in the bars" if gap else text


def _ratio(num: float, den: float) -> float | None:
    """`num / den`, or None when the denominator is zero or the result is not a number.

    A strength is a ranking aid, never a reason to raise: a level of zero has no relative
    distance to it (`ZeroDivisionError` came out of three signals before prices were checked).
    """
    if not den:
        return None
    out = num / den
    return out if math.isfinite(out) else None


def _end_run(series: Sequence[Bar]) -> _Run:
    run = _Run()
    run.last_end = series[-1].end.astimezone(ET) if series else None
    return run


def _new_run(series: Sequence[Bar], *, per_session: bool = False) -> _Run:
    """A run over `series`. Bar ends are stamped Eastern, so a `Fire.bar_end` (and the
    `signal_key` built from it) has one spelling whatever zone the bars arrived in."""
    return _Run(ends=[b.end.astimezone(ET) for b in series],
                days=[b.start.astimezone(ET).date() for b in series], per_session=per_session)


def _float(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(x) else float(x)


_WARM_OBS = _Obs(None, why="warm-up")


def _mask_warmup(run: _Run, warmup: int) -> None:
    """Bars with fewer than `warmup` bars of history (themselves included) are unknown.

    Only for an indicator that exists from its first bar (the first-value-seeded MACD):
    there `evaluate` refuses below `warmup` bars, so `history_fires` must not fire there.
    The other specs are held back by their indicator being undefined.
    """
    for i in range(min(max(warmup - 1, 0), len(run.call))):
        run.call[i] = run.put[i] = _WARM_OBS


@lru_cache(maxsize=8192)
def _session(day: dt.date) -> Session | None:
    """`session_for`, remembered: it reads a pandas schedule and is called per bar here."""
    return session_for(day)


@lru_cache(maxsize=4096)
def _previous_session(day: dt.date) -> dt.date | None:
    d = day - dt.timedelta(days=1)
    for _ in range(14):
        if _session(d) is not None:
            return d
        d -= dt.timedelta(days=1)
    return None


@lru_cache(maxsize=4096)
def _next_session(day: dt.date) -> dt.date | None:
    d = day + dt.timedelta(days=1)
    for _ in range(14):
        if _session(d) is not None:
            return d
        d += dt.timedelta(days=1)
    return None


# ------------------------------------------------------------------------ continuity
def _adjacent(prev: Bar, cur: Bar, tf: str) -> bool:
    """Whether `cur` is the bar right after `prev` on the exchange calendar.

    Daily and weekly: `cur` starts on the first session after the session `prev` ends on.
    Intraday: `cur` starts when `prev` ends, or `prev` ends at the close of its session and
    `cur` starts at the open of the next one. A missing minute, bucket or session is not
    adjacent; neither is a repeated or overlapping bar. A weekend, a holiday, an early close
    and the clock change are not holes: the calendar says what comes next.
    """
    if tf in ("1d", "1w"):
        return _next_session(prev.end.astimezone(ET).date()) == cur.start.astimezone(ET).date()
    if cur.start == prev.end:
        return True
    day = prev.end.astimezone(ET).date()
    this, nxt = _session(day), _next_session(day)
    after = _session(nxt) if nxt is not None else None
    return (this is not None and after is not None
            and prev.end == this.close and cur.start == after.open)


def _bucket_before(minute: Bar, width: int) -> dt.datetime | None:
    """When the bucket right before the `width`-minute bucket this minute sits in ended.

    Inside a session that is the start of the minute's own bucket. In the first bucket of a
    session it is the close of the session before. None when the calendar cannot say.
    """
    day = minute.start.astimezone(ET).date()
    s = _session(day)
    if s is None:
        return None
    step = dt.timedelta(minutes=width)
    k = (minute.start - s.open) // step
    if k > 0:
        return s.open + k * step
    before = _previous_session(day)
    p = _session(before) if before is not None else None
    return p.close if p is not None else None


def _parts(series: Sequence[Bar], tf: str) -> list[list[Bar]]:
    """`series` cut at every hole into runs of consecutive bars, oldest first.

    A window of N bars means N bars in a row. An average, a Wilder smoothing or a channel read
    across a missing session or bucket is over a different stretch of time than the rule says
    and a cross "between two bars" compares bars that are not neighbours.
    """
    parts: list[list[Bar]] = []
    for b in series:
        if parts and _adjacent(parts[-1][-1], b, tf):
            parts[-1].append(b)
        else:
            parts.append([b])
    return parts


def _run_ids(series: Sequence[Bar], tf: str) -> list[int]:
    """For each bar the number of the run of consecutive bars it belongs to (0, 1, ...)."""
    out: list[int] = []
    k = -1
    for i, b in enumerate(series):
        if i == 0 or not _adjacent(series[i - 1], b, tf):
            k += 1
        out.append(k)
    return out


def _unknown_run(series: Sequence[Bar], why: str, *, per_session: bool = False) -> _Run:
    """A run in which every bar of `series` is unreadable, for the stated reason."""
    run = _new_run(series, per_session=per_session)
    gone = _Obs(None, why=why)
    run.call = [gone] * len(series)
    run.put = [gone] * len(series)
    return run


def _pair(gap: float | None) -> tuple[float | None, float | None]:
    return (gap, None if gap is None else -gap)


# ------------------------------------------------------------------------------ builders
def _build_lines(fast: Sequence[float | None], slow: Sequence[float | None],
                 series: list[Bar], names: tuple[str, str],
                 scale: Callable[[int], float | None]) -> _Run:
    """Two lines: the call holds while fast > slow, the put while fast < slow."""
    run = _new_run(series)
    for i in range(len(series)):
        f, s = fast[i], slow[i]
        if f is None or s is None:
            run.call.append(_UNKNOWN)
            run.put.append(_UNKNOWN)
            continue
        sc = scale(i)
        gap = None if not sc else (f - s) / abs(sc)
        values = {names[0]: _float(f), names[1]: _float(s)}
        g_call, g_put = _pair(gap)
        run.call.append(_Obs(f > s, g_call, values))
        run.put.append(_Obs(f < s, g_put, values))
    return run


def _b_sma_cross(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    nf, ns = int(spec.params["fast"]), int(spec.params["slow"])
    closes = [b.close for b in series]
    fast, slow = _sma(closes, nf), _sma(closes, ns)
    return _build_lines(fast, slow, series, (f"sma{nf}", f"sma{ns}"), lambda i: slow[i])


def _b_ema_cross(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    nf, ns = int(spec.params["fast"]), int(spec.params["slow"])
    closes = [b.close for b in series]
    fast, slow = _ema_sma_seeded(closes, nf), _ema_sma_seeded(closes, ns)
    return _build_lines(fast, slow, series, (f"ema{nf}", f"ema{ns}"), lambda i: slow[i])


def _b_macd(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    closes = [b.close for b in series]
    ema_fast = _ewm_first_value(closes, int(spec.params["fast"]))
    ema_slow = _ewm_first_value(closes, int(spec.params["slow"]))
    macd = [f - s for f, s in zip(ema_fast, ema_slow, strict=True)]
    signal = _ewm_first_value(macd, int(spec.params["signal"]))
    run = _build_lines(macd, signal, series, ("macd", "signal"), lambda i: closes[i])
    _mask_warmup(run, spec.warmup_bars)
    return run


def _rsi_obs(rsi_value: float | None, entry: float, mirror: float,
             prev: float | None) -> tuple[_Obs, _Obs]:
    if rsi_value is None:
        return _UNKNOWN, _UNKNOWN
    call = _Obs(rsi_value < entry, (entry - rsi_value) / 100.0,
                {"rsi": _float(rsi_value), "entry": float(entry), "prev_rsi": _float(prev)})
    put = _Obs(rsi_value > mirror, (rsi_value - mirror) / 100.0,
               {"rsi": _float(rsi_value), "entry": float(mirror), "prev_rsi": _float(prev)})
    return call, put


def _b_rsi(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    entry, mirror = float(spec.params["entry"]), float(spec.params["mirror"])
    rsi = _rsi_wilder([b.close for b in series], int(spec.params["period"]))
    run = _new_run(series)
    for i, r in enumerate(rsi):
        c, p = _rsi_obs(r, entry, mirror, rsi[i - 1] if i else None)
        run.call.append(c)
        run.put.append(p)
    return run


def _b_rsi_weekly(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    """W03: RSI(14) of DAILY closes, read at each completed week's last close.

    The gallery file is titled "Weekly" because it rebalances on Fridays
    (`RebalancePolicy(frequency="W", weekday=4)`, line 78); its RSI is computed on daily
    bars (`granularity` is not set, default "1d"). Section 3 says "weekly RSI14"; the
    source wins (see the report's deviation list).
    """
    daily = _get(bars, "1d")
    weekly = _get(bars, "1w")
    if len(daily) < spec.warmup_bars:
        run = _end_run(weekly)
        run.refused = _warm(spec, "1d", len(daily))
        return run
    entry, mirror = float(spec.params["entry"]), float(spec.params["mirror"])
    # Wilder smoothing is recursive, so it starts again after a missing session: each run of
    # consecutive daily bars is smoothed on its own and is undefined until it has 15 bars.
    runs = _parts(daily, "1d")
    rsi: list[float | None] = []
    for part in runs:
        rsi += _rsi_wilder([b.close for b in part], int(spec.params["period"]))
    at_end = {b.end: i for i, b in enumerate(daily)}
    undefined = "RSI is not defined at this week's close"
    if len(runs) > 1:
        undefined += " (the daily bars have a gap, and the RSI starts again after it)"
    run = _new_run(weekly)
    run.restarts = {j for j in range(1, len(weekly))
                    if not _adjacent(weekly[j - 1], weekly[j], "1w")}
    prev: float | None = None
    for j, w in enumerate(weekly):
        if j in run.restarts:
            prev = None
        k = at_end.get(w.end)
        r = rsi[k] if k is not None else None
        c, p = _rsi_obs(r, entry, mirror, prev)
        if r is None:
            c = p = _Obs(None, why=undefined)
        run.call.append(c)
        run.put.append(p)
        prev = r if r is not None else prev
    return run


def _b_donchian(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    w = int(spec.params["window"])
    run = _new_run(series)
    for i, b in enumerate(series):
        if i < w:
            run.call.append(_UNKNOWN)
            run.put.append(_UNKNOWN)
            continue
        prior = series[i - w:i]
        hi, lo = max(x.high for x in prior), min(x.low for x in prior)
        run.call.append(_Obs(b.close > hi, (b.close - hi) / hi if hi else None,
                             {"close": _float(b.close), "level": _float(hi)}))
        run.put.append(_Obs(b.close < lo, (lo - b.close) / lo if lo else None,
                            {"close": _float(b.close), "level": _float(lo)}))
    return run


def _b_momentum(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    n = int(spec.params["lookback"])
    run = _new_run(series)
    for i, b in enumerate(series):
        past = series[i - n].close if i >= n else None
        if past is None or past <= 0:
            run.call.append(_UNKNOWN)
            run.put.append(_UNKNOWN)
            continue
        ret = b.close / past - 1.0
        values = {"return": _float(ret), "close": _float(b.close), "close_back": _float(past)}
        run.call.append(_Obs(ret > 0, ret, values))
        run.put.append(_Obs(ret < 0, -ret, values))
    return run


def _b_bollinger(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    series = _get(bars, spec.timeframe)
    if len(series) < spec.warmup_bars:
        run = _end_run(series)
        run.refused = _warm(spec, spec.timeframe, len(series))
        return run
    n, k = int(spec.params["window"]), float(spec.params["num_std"])
    closes = [b.close for b in series]
    run = _new_run(series)
    for i, b in enumerate(series):
        if i < n - 1:
            run.call.append(_UNKNOWN)
            run.put.append(_UNKNOWN)
            continue
        window = closes[i - n + 1:i + 1]
        mid, sd = math.fsum(window) / n, _std_sample(window)
        lower, upper = mid - k * sd, mid + k * sd
        values = {"close": _float(b.close), f"sma{n}": _float(mid), f"sd{n}": _float(sd),
                  "lower": _float(lower), "upper": _float(upper)}
        run.call.append(_Obs(b.close < lower, (lower - b.close) / mid if mid else None, values))
        run.put.append(_Obs(b.close > upper, (b.close - upper) / mid if mid else None, values))
    return run


_NOT_AT_OPEN = "the session's 1-minute bars do not start at the open"
_HOLE_IN_SESSION = "a gap in the session's 1-minute bars (whether it held inside the gap is unknown)"


def _unreadable_minutes(minute: Sequence[Bar]) -> list[str | None]:
    """For each 1-minute bar, why "first time this session" cannot be read there, or None.

    A session is readable from its first minute, which must be the open, for as long as its
    minutes are consecutive. The first missing minute ends it: whether the condition held
    inside the gap cannot be known, so every later minute of that session is unreadable and
    a later first-looking cross is not called the first.
    """
    out: list[str | None] = []
    day: dt.date | None = None
    why: str | None = None
    for i, b in enumerate(minute):
        d = b.start.astimezone(ET).date()
        if d != day:
            day = d
            s = _session(d)
            why = None if s is not None and b.start == s.open else _NOT_AT_OPEN
        elif why is None and b.start != minute[i - 1].end:
            why = _HOLE_IN_SESSION
        out.append(why)
    return out


def _b_daily_level(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    """S-PULLBACK and S-BRK20D: a daily reference level, read on 1-minute closes.

    For a 1-minute bar in session D the reference is built from the completed daily bars up
    to the session BEFORE D (the exchange calendar says which that is): the prior close and
    its SMA50 for the pullback, the highest and lowest close of the prior 20 sessions for
    the breakout. A missing prior-session bar, too few daily bars, a missing session inside
    the window the level is read over, or a session whose 1-minute bars do not start at the
    open or have a gap makes the bar unreadable, with the reason.
    """
    minute, daily = _get(bars, "1m"), _get(bars, "1d")
    if len(daily) < spec.warmup_bars:
        run = _end_run(minute)
        run.refused = _warm(spec, "1d", len(daily))
        return run
    if not minute:
        run = _Run()
        run.refused = "no 1-minute bars"
        return run
    pullback = _FAMILY[spec.strategy_id] == "pullback"
    pos = {b.start.astimezone(ET).date(): i for i, b in enumerate(daily)}
    closes = [b.close for b in daily]
    daily_run = _run_ids(daily, "1d")
    call_f, put_f = float(spec.params["call_factor"]), float(spec.params["put_factor"])
    n = int(spec.params["sma" if pullback else "window"])
    contexts: dict[dt.date, tuple[float, float] | str] = {}

    def context(day: dt.date) -> tuple[float, float] | str:
        """(prior close, SMA) or (highest, lowest close); or the reason it cannot be read."""
        if day in contexts:
            return contexts[day]
        got: tuple[float, float] | str
        prior = _previous_session(day)
        k = pos.get(prior) if prior is not None else None
        if prior is None or k is None:
            got = f"no daily bar for the prior session {prior}"
        elif k + 1 < spec.warmup_bars:
            got = f"warm-up: need {spec.warmup_bars} daily bars up to {prior}, have {k + 1}"
        elif daily_run[k - n + 1] != daily_run[k]:
            got = f"a gap in the daily bars: a session is missing inside the {n} up to {prior}"
        else:
            window = closes[k - n + 1:k + 1]
            got = ((closes[k], math.fsum(window) / n) if pullback
                   else (max(window), min(window)))
        contexts[day] = got
        return got

    run = _new_run(minute, per_session=True)
    for b, day, bad in zip(minute, run.days, _unreadable_minutes(minute), strict=True):
        ctx = bad or context(day)
        if isinstance(ctx, str):
            gone = _Obs(None, why=ctx)
            run.call.append(gone)
            run.put.append(gone)
        elif pullback:
            prior_close, sma = ctx
            thr_c, thr_p = call_f * prior_close, put_f * prior_close
            vc = {"close": _float(b.close), "prior_close": _float(prior_close),
                  f"sma{n}": _float(sma), "threshold": _float(thr_c)}
            vp = dict(vc, threshold=_float(thr_p))
            run.call.append(_Obs(prior_close > sma and b.close <= thr_c,
                                 _ratio(thr_c - b.close, prior_close), vc))
            run.put.append(_Obs(prior_close < sma and b.close >= thr_p,
                                _ratio(b.close - thr_p, prior_close), vp))
        else:
            hi, lo = ctx
            thr_c, thr_p = call_f * hi, put_f * lo
            vc = {"close": _float(b.close), "level": _float(hi), "threshold": _float(thr_c)}
            vp = {"close": _float(b.close), "level": _float(lo), "threshold": _float(thr_p)}
            run.call.append(_Obs(b.close > thr_c, _ratio(b.close - thr_c, thr_c), vc))
            run.put.append(_Obs(b.close < thr_p, _ratio(thr_p - b.close, thr_p), vp))
    return run


def _b_bar_break(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    """S-BRK12M30: 1-minute closes against the prior 12 CLOSED 30-minute bars' extremes."""
    minute, half = _get(bars, "1m"), _get(bars, "30m")
    need = int(spec.params["bars"])
    if len(half) < spec.warmup_bars:
        run = _end_run(minute)
        run.refused = _warm(spec, "30m", len(half))
        return run
    if not minute:
        run = _Run()
        run.refused = "no 1-minute bars"
        return run
    call_f, put_f = float(spec.params["call_factor"]), float(spec.params["put_factor"])
    ends = [b.end for b in half]
    half_run = _run_ids(half, "30m")
    run = _new_run(minute)
    # The edge is on 1-minute closes, so a missing minute leaves no earlier reading to cross.
    run.restarts = {i for i in range(1, len(minute))
                    if not _adjacent(minute[i - 1], minute[i], "1m")}
    for b in minute:
        # Only 30-minute bars that closed at or before this minute STARTED: the bucket the
        # minute belongs to is still forming, even at its last minute.
        cnt = bisect.bisect_right(ends, b.start)
        if cnt < need:
            gone = _Obs(None, why=f"warm-up: need {need} closed 30-minute bars, have {cnt}")
            run.call.append(gone)
            run.put.append(gone)
            continue
        # The prior twelve must be twelve in a row AND end where this minute's own bucket
        # begins: a missing newest bucket leaves twelve in a row that are one bucket too old.
        if half_run[cnt - need] != half_run[cnt - 1] or half[cnt - 1].end != _bucket_before(b, 30):
            gone = _Obs(None, why=f"a gap in the 30-minute bars: one is missing from the "
                                  f"prior {need} or just before this minute's")
            run.call.append(gone)
            run.put.append(gone)
            continue
        prior = half[cnt - need:cnt]
        hi, lo = max(x.high for x in prior), min(x.low for x in prior)
        thr_c, thr_p = call_f * hi, put_f * lo
        run.call.append(_Obs(b.close > thr_c, _ratio(b.close - thr_c, thr_c),
                             {"close": _float(b.close), "level": _float(hi),
                              "threshold": _float(thr_c)}))
        run.put.append(_Obs(b.close < thr_p, _ratio(thr_p - b.close, thr_p),
                            {"close": _float(b.close), "level": _float(lo),
                             "threshold": _float(thr_p)}))
    return run


_BUILDERS: dict[str, Callable[[SignalSpec, Mapping[str, Sequence[Bar]]], _Run]] = {
    "sma_cross": _b_sma_cross,
    "ema_cross": _b_ema_cross,
    "macd": _b_macd,
    "rsi": _b_rsi,
    "rsi_weekly": _b_rsi_weekly,
    "donchian": _b_donchian,
    "momentum": _b_momentum,
    "bollinger": _b_bollinger,
    "pullback": _b_daily_level,
    "daily_break": _b_daily_level,
    "bar_break": _b_bar_break,
}


# Families whose reading is one indicator over ONE series of the spec's own timeframe. A hole
# in that series ends a run: each run of consecutive bars is read on its own, so a window never
# spans a missing bar and a recursive smoothing starts again after it. The other families keep
# the same rule inside their builders, each over the series it reads (`_run_ids`, `_parts`,
# `_unreadable_minutes`, `restarts`).
_ONE_SERIES = frozenset({"sma_cross", "ema_cross", "macd", "rsi", "donchian", "momentum",
                         "bollinger"})


def _stitch(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]],
            build: Callable[[SignalSpec, Mapping[str, Sequence[Bar]]], _Run],
            parts: list[list[Bar]]) -> _Run:
    """The runs of `build` over each run of consecutive bars, laid end to end.

    A run shorter than the warm-up is unreadable, with the warm-up reason and its length.
    The first bar of every run after the first has no earlier reading to cross from.
    """
    tf = spec.timeframe
    out = _Run()
    for k, part in enumerate(parts):
        if len(part) < spec.warmup_bars:
            sub = _unknown_run(part, _warm(spec, tf, len(part), gap=True))
        else:
            sub = build(spec, {**bars, tf: part})
            if sub.refused:
                sub = _unknown_run(part, sub.refused)
        if k:
            out.restarts.add(len(out.ends))
        out.ends += sub.ends
        out.days += sub.days
        out.call += sub.call
        out.put += sub.put
    out.last_end = out.ends[-1] if out.ends else None
    return out


def _compute(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> _Run:
    family = _FAMILY.get(spec.strategy_id)
    if family is None:
        raise ValueError(f"unknown strategy id {spec.strategy_id!r}")
    build = _BUILDERS[family]
    if family in _ONE_SERIES:
        parts = _parts(_get(bars, spec.timeframe), spec.timeframe)
        if len(parts) > 1:
            return _stitch(spec, bars, build, parts)
    return build(spec, bars)


# ------------------------------------------------------------------------------ fire rule
def _fires(run: _Run, side: Side) -> list[bool]:
    """The one fire rule. Edge-triggered, or first-time-this-session for per-session specs.

    A cross needs a KNOWN earlier reading on the bar right before: not an unreadable bar and
    not a bar that sits across a hole (`run.restarts`).
    """
    obs = run.call if side == "call" else run.put
    flags = [False] * len(obs)
    if run.per_session:
        seen: dt.date | None = None
        done = False
        for i, o in enumerate(obs):
            if run.days[i] != seen:
                seen, done = run.days[i], False
            if o.holds is True and not done:
                flags[i] = True
                done = True
        return flags
    for i in range(1, len(obs)):
        if obs[i].holds is True and obs[i - 1].holds is False and i not in run.restarts:
            flags[i] = True
    return flags


def _note(run: _Run, side: Side, i: int, fired: bool, spec: SignalSpec) -> str:
    obs = run.call if side == "call" else run.put
    o = obs[i]
    if fired:
        return spec.call_rule if side == "call" else spec.put_rule
    if o.holds is not True:
        return ""
    if run.per_session:
        return "holds; already fired earlier this session"
    if i == 0 or obs[i - 1].holds is None or i in run.restarts:
        return "first readable bar: no earlier reading to compare, so no cross is established"
    return "holds; already held on the previous bar"


# --------------------------------------------------------------------------------- public
def _last_completed_session(now: dt.datetime) -> dt.date | None:
    day = now.astimezone(ET).date()
    for _ in range(14):
        sess = session_for(day)
        if sess is not None and now >= sess.close:
            return day
        day -= dt.timedelta(days=1)
    return None


def _daily_lag(daily: Sequence[Bar], now: dt.datetime) -> str | None:
    """Why the daily bars are not current at `now`, or None.

    The newest daily bar must be the last COMPLETED session's. A source that answers but
    has not published yesterday's bar would otherwise be read as today's news. Only bars with
    real prices count (`price_ok`): a newest bar that is dropped as unusable is not a bar.
    """
    daily = [b for b in daily if price_ok(b.open, b.high, b.low, b.close)]
    if not daily:
        return None
    newest = max(b.start for b in daily).astimezone(ET).date()
    done = _last_completed_session(now)
    if done is not None and newest < done:
        return f"daily bars end at {newest}; the last completed session is {done}"
    return None


def _refused_pair(spec: SignalSpec, why: str,
                  bar_end: dt.datetime | None) -> tuple[Reading, Reading]:
    def one(side: Side) -> Reading:
        return Reading(strategy_id=spec.strategy_id, side=side, timeframe=spec.timeframe,
                       bar_end=bar_end, fired=False, refused=why)

    return one("call"), one("put")


def evaluate(spec: SignalSpec, barset: BarSet) -> tuple[Reading, Reading]:
    """(call, put) readings on the latest closed bar of the spec's timeframe.

    Refuses both sides, with a reason, when the bar set is stale, a needed timeframe is
    absent, there are fewer than `spec.warmup_bars` closed bars in a row (a hole ends the
    run), or the window the reading needs spans a hole. Never estimates.
    """
    _aware(barset.as_of, "barset.as_of")
    if barset.stale:
        return _refused_pair(spec, f"stale bars: {barset.stale}", None)
    closed = {tf: [b for b in series if b.end <= barset.as_of]
              for tf, series in barset.bars.items()}
    try:
        run = _compute(spec, closed)
    except _Missing as gone:
        return _refused_pair(spec, f"no {_LABEL.get(gone.timeframe, gone.timeframe)} bars "
                                   f"in the bar set", None)
    if run.refused:
        return _refused_pair(spec, run.refused, run.last_end)
    if spec.timeframe in ("1d", "1w"):
        lag = _daily_lag(closed.get("1d", []), barset.as_of)
        if lag:
            return _refused_pair(spec, lag, run.ends[-1] if run.ends else None)
    if not run.ends:
        return _refused_pair(spec, f"no {_LABEL[spec.timeframe]} bars", None)
    i = len(run.ends) - 1
    gone = run.call[i]
    if gone.holds is None:
        return _refused_pair(spec, gone.why or "indicator not defined on the latest closed bar",
                             run.ends[i])
    out: list[Reading] = []
    for side in SIDES:
        fired = _fires(run, side)[i]
        o = (run.call if side == "call" else run.put)[i]
        out.append(Reading(
            strategy_id=spec.strategy_id, side=side, timeframe=spec.timeframe,
            bar_end=run.ends[i], fired=fired, refused=None, values=dict(o.values),
            strength=o.strength, note=_note(run, side, i, fired, spec)))
    return out[0], out[1]


def history_fires(spec: SignalSpec, bars: Mapping[str, Sequence[Bar]]) -> list[Fire]:
    """Every fire in a whole history, oldest first (call before put on a tie).

    `bars` must hold the timeframes the spec reads; a missing one is a programming error
    and raises ValueError rather than returning "no fires". All bars are taken as closed.
    """
    try:
        run = _compute(spec, bars)
    except _Missing as gone:
        raise ValueError(f"history for {spec.strategy_id} needs {gone.timeframe!r} bars") from None
    if run.refused:
        return []
    out: list[Fire] = []
    for side in SIDES:
        obs = run.call if side == "call" else run.put
        rule = spec.call_rule if side == "call" else spec.put_rule
        for i, flag in enumerate(_fires(run, side)):
            if flag:
                out.append(Fire(strategy_id=spec.strategy_id, side=side, bar_end=run.ends[i],
                                strength=obs[i].strength, note=rule))
    out.sort(key=lambda f: (f.bar_end, f.side))
    return out


def actionable_at(spec: SignalSpec, fire: Fire, *,
                  next_session_open: Callable[[dt.date], dt.datetime | None]
                  ) -> dt.datetime | None:
    """When the fire may first be acted on.

    Intraday fires: at their own bar end (the selector adds the 2-minute window). Daily and
    weekly fires: the next session's 09:45 Eastern, None when the next session is unknown.
    """
    _aware(fire.bar_end, "fire.bar_end")
    if spec.timeframe in INTRADAY:
        return fire.bar_end
    nxt = next_session_open(fire.bar_end.astimezone(ET).date())
    if nxt is None:
        return None
    _aware(nxt, "next session open")
    day = nxt.astimezone(ET).date()
    return dt.datetime.combine(day, DAILY_ACT_AFTER, tzinfo=ET)
