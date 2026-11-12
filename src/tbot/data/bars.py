"""Intraday and daily price bars. No API key required by any client here.

Feeds the indicator layer, which for a while computed nothing because nothing
supplied it with prices: Yahoo was the only intraday source and Yahoo's API host
publishes a blanket ``User-agent: * / Disallow: /``, so the chart read, MACD, RSI
and the momentum/extension regime were all permanently absent.

``StockAnalysisIntradayClient`` is the answer to that. It reads the same
``stockanalysis.com`` API the daily client already uses, whose robots.txt permits
the ``/api/`` path, and returns real five-minute OHLCV. ``YahooBarClient`` is kept
as an opt-in fallback only, gated behind ``yahoo_allowed()``.

Yahoo's limits, verified live: 5-minute bars go back 60 days, 1-minute about a
week, and a request beyond that is refused with an explicit message rather than
silently truncated. Sixty days of 5-minute bars is about 4,700 rows, far more
than the 250-bar warm-up the recursive indicators need.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from dataclasses import dataclass, field

import httpx

from tbot.data.fetch import BOT_USER_AGENT
from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = [
    "SA_BREAKER_COOLDOWN_S",
    "SA_BREAKER_FAILURES",
    "SA_INTRADAY_RANGE",
    "Bar",
    "BarSeries",
    "DailyBar",
    "StockAnalysisBarClient",
    "StockAnalysisIntradayClient",
    "YahooBarClient",
    "eastern_from_vendor_epoch",
    "parse_chart",
    "parse_sa_candles",
]

_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

# Verified against the API's own refusal message: "5m data not available ...
# The requested range must be within the last 60 days."
MAX_RANGE = {"1m": "7d", "2m": "60d", "5m": "60d", "15m": "60d",
             "1h": "730d", "1d": "10y"}

# `missed_bars` walks the exchange calendar a day at a time. Past a fortnight
# the answer is "hopelessly behind" whatever the exact figure, and every caller
# compares it against a threshold of a handful of bars, so the walk is skipped.
_MISSED_HORIZON_DAYS = 14
_MISSED_UNBOUNDED = 1_000_000

SA_BREAKER_FAILURES = 3
SA_BREAKER_COOLDOWN_S = 300.0
"""Per-host breaker for stockanalysis.com's daily and intraday bar clients,
mirroring :data:`tbot.data.quote.QUOTE_BREAKER_FAILURES` /
``QUOTE_BREAKER_COOLDOWN_S` -- same vendor, same shape of failure. Before
this, a hung or black-holing host paid its full client timeout (25s) inside
the 60s cycle budget on every single cycle for as long as it stayed down:
``get_regime`` calls both clients every cycle regardless of the daily-close
backoff at the ``app.py`` call site (critic#3, review-REST3-1 MAJOR -- the
app.py-level retry-storm at the daily-close call site was fixed and
mutation-tested in REST3-1's first pass, but the clients themselves had no
cross-cycle breaker of their own, so the intraday fetch -- called every
cycle unconditionally -- and a still-failing daily fetch both kept paying
the full timeout). Three consecutive failures open it for five minutes, one
success closes it, and the state is in memory only: a restart dials once,
the right first move."""


class _StockAnalysisBreaker:
    """In-memory failure counter shared by the stockanalysis.com bar
    clients. Not persisted -- see :data:`SA_BREAKER_COOLDOWN_S`."""

    def __init__(self) -> None:
        self._failures = 0
        self._open_until: dt.datetime | None = None

    def blocked(self, now: dt.datetime) -> bool:
        return self._open_until is not None and now < self._open_until

    def ok(self) -> None:
        self._failures = 0
        self._open_until = None

    def failed(self, now: dt.datetime) -> None:
        self._failures += 1
        if self._failures >= SA_BREAKER_FAILURES:
            self._open_until = now + dt.timedelta(seconds=SA_BREAKER_COOLDOWN_S)
            log.info("stockanalysis.com breaker open for %.0fs after %d "
                     "failures", SA_BREAKER_COOLDOWN_S, self._failures)


@dataclass(frozen=True, slots=True)
class Bar:
    """One bar. The timestamp is the bar's OPEN, matching the vendor convention."""

    ts: dt.datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def session_time(self) -> dt.time:
        return self.ts.astimezone(ET).time()

    @property
    def is_regular_session(self) -> bool:
        """Whether this bar falls inside 09:30-16:00 Eastern.

        Yahoo includes pre-market and after-hours bars. Leaving them in turns 78
        bars a day into far more and corrupts any time-of-day statistic.
        """
        t = self.session_time
        return dt.time(9, 30) <= t < dt.time(16, 0)


@dataclass(slots=True)
class BarSeries:
    symbol: str
    interval: str
    bars: list[Bar] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.bars)

    def regular_session(self) -> BarSeries:
        return BarSeries(self.symbol, self.interval,
                         [b for b in self.bars if b.is_regular_session])

    def gap_adjusted(self) -> BarSeries:
        """The same series with session boundaries removed, for indicators only.

        `regular_session()` drops the overnight hours and leaves what remains
        contiguous, so 15:55 on one day is followed by 09:30 on the next as
        though five minutes had passed. RSI and MACD then read the whole
        overnight move as a single intraday bar. Measured on the live feed
        2026-09-08: three boundaries in 312 bars carrying +2.63%, -3.77% and
        +0.90%, against a median real five-minute move of 0.104% -- the largest
        is about 36 times an ordinary bar, and both indicators are recursive, so
        each spike propagates through every later reading.

        The standard continuous-series adjustment: shift each earlier session by
        the gap that follows it, so close meets open exactly. Every *intraday*
        move survives untouched, which is what these indicators measure; only
        the jump between sessions is removed.

        **Anchored on the most recent bar**, so the newest close is the real
        one and every earlier bar moves instead. That matters because the level
        of an adjusted series is fiction: it is a return series wearing prices.
        Nothing may take a *price* from it -- not a spot, not a limit, not a
        strike comparison. It exists to be differenced.

        A boundary is a step that both **changes the Eastern trading date**
        and is longer than twice the bar interval. The date condition is what
        keeps a hole in the vendor's bars intraday: three missing five-minute
        bars inside one session used to read as an overnight gap, and the real
        move across the hole was deleted from the indicator input (REST-22).
        The length condition keeps a daily series adjusting only across a
        weekend or holiday, since its date changes on every bar. An early
        close, a holiday and a weekend all still present as a boundary.

        The interval comes from ``interval_s()`` -- the label first, then the
        shortest *positive* step -- so a duplicated timestamp can no longer
        make the interval zero and switch the adjustment off for the whole
        series, which put every overnight spike back in (REST-22).
        """
        if len(self.bars) < 2:
            return BarSeries(self.symbol, self.interval, list(self.bars))

        typical = self.interval_s()
        if typical is None or typical <= 0:
            return BarSeries(self.symbol, self.interval, list(self.bars))

        # Walk backwards from the newest bar, accumulating the gaps to unwind.
        offsets = [0.0] * len(self.bars)
        carry = 0.0
        for i in range(len(self.bars) - 1, 0, -1):
            prev, cur = self.bars[i - 1], self.bars[i]
            step = (cur.ts - prev.ts).total_seconds()
            new_day = cur.ts.astimezone(ET).date() != prev.ts.astimezone(ET).date()
            if new_day and step > typical * 2.0:
                carry += cur.open - prev.close
            offsets[i - 1] = carry

        if carry == 0.0:
            return BarSeries(self.symbol, self.interval, list(self.bars))

        out = []
        for b, off in zip(self.bars, offsets, strict=True):
            out.append(Bar(ts=b.ts, open=b.open + off, high=b.high + off,
                           low=b.low + off, close=b.close + off, volume=b.volume))
        return BarSeries(self.symbol, self.interval, out)

    def interval_s(self) -> float | None:
        """Seconds one bar covers, or ``None`` when it cannot be established.

        The label first, because it is what the caller asked the vendor for.
        A series whose label is unrecognised falls back to the shortest step
        between its own bars, which is the true interval for any series that
        contains at least one uninterrupted pair. ``None`` is returned rather
        than a guess when neither is available: a wrong interval would silently
        mis-decide which bar has closed.
        """
        label = (self.interval or "").strip().lower()
        units = {"m": 60.0, "h": 3600.0, "d": 86400.0, "w": 604800.0}
        if len(label) >= 2 and label[-1] in units:
            try:
                return float(label[:-1]) * units[label[-1]]
            except ValueError:
                pass
        steps = [(b.ts - a.ts).total_seconds()
                 for a, b in zip(self.bars, self.bars[1:], strict=False)]
        steps = [s for s in steps if s > 0]
        return min(steps) if steps else None

    def closed_only(self, now: dt.datetime) -> BarSeries:
        """The same series without the bar that is still forming.

        A bar stamped ``T`` covers ``[T, T + interval)`` -- the timestamp is the
        OPEN, per the vendor convention this file documents -- so it has closed
        only once ``now`` has reached ``T + interval``. The permitted intraday
        source re-fetches its 5D window while the market is open, so during a
        session the newest row is a partial bar whose high, low and close are
        still moving.

        Signals fire on a bar's close and fill on the next. Reading the forming
        bar is the same-bar fill in another costume: the value it produces
        cannot be acted on, because by the time it is final the moment has
        passed.

        **An implausible stamp is dropped, not raised (EXV-3 V1).** A bar dated
        near the ``datetime`` bound overflows this method's own arithmetic --
        measured live against `stock_bars` (`docs/audit/fix-EX-E-verify.md` V1):
        a bar tagged ``RTH`` with stamp ``9999-12-31T23:59:00+0000`` raised
        ``OverflowError`` right here, out of a reader documented as "never
        raises". Such a bar cannot be judged open or closed, so it is treated
        as unreadable and dropped, the same answer every other unparseable row
        in this file gets -- never stamped `now` and never left to crash the
        cycle that called `closed_only`. `test_an_implausible_bar_stamp_
        escaped_the_reader` guards this.
        """
        if now.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        interval = self.interval_s()
        if interval is None:
            return BarSeries(self.symbol, self.interval, list(self.bars))
        kept = list(self.bars)
        while kept:
            try:
                still_forming = kept[-1].ts + dt.timedelta(seconds=interval) > now
            except (OverflowError, ValueError):
                kept.pop()
                continue
            if not still_forming:
                break
            kept.pop()
        return BarSeries(self.symbol, self.interval, kept)

    def missed_bars(self, now: dt.datetime) -> int:
        """Regular-session bars that should have printed since the newest one.

        Bar time, not fetch time. A cached series whose vendor has stopped
        advancing still returns 200 on every request, so the fetch clock reads
        fresh while the bars describe a market that has moved on -- that is the
        exact failure this measures.

        Elapsed *session* time, from the exchange calendar, so the count does
        not climb overnight, at a weekend or through a holiday. Nothing should
        have printed then, so nothing is missing, and an evening read of the
        15:55 bar is the last thing that traded rather than a fault.

        A series more than ``_MISSED_HORIZON_DAYS`` days behind is not counted
        bar by bar; it returns a deliberately huge number, because anything that
        far back is past every threshold a caller could set and walking the
        calendar for it is waste.
        """
        if now.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        interval = self.interval_s()
        newest = self.latest
        if newest is None or interval is None:
            return 0
        since = newest.ts + dt.timedelta(seconds=interval)
        if now <= since:
            return 0
        if (now - since).days > _MISSED_HORIZON_DAYS:
            return _MISSED_UNBOUNDED

        from tbot.market_calendar import session_for

        elapsed = 0.0
        day = since.astimezone(ET).date()
        last_day = now.astimezone(ET).date()
        while day <= last_day:
            session = session_for(day)
            if session is not None:
                lo = max(session.open, since)
                hi = min(session.close, now)
                if hi > lo:
                    elapsed += (hi - lo).total_seconds()
            day += dt.timedelta(days=1)
        return int(elapsed // interval)

    def closes(self) -> list[float]:
        return [b.close for b in self.bars]

    def volumes(self) -> list[float]:
        return [b.volume for b in self.bars]

    @property
    def latest(self) -> Bar | None:
        return self.bars[-1] if self.bars else None

    @property
    def span_days(self) -> float:
        if len(self.bars) < 2:
            return 0.0
        return (self.bars[-1].ts - self.bars[0].ts).total_seconds() / 86400.0


def _finite_or_nan(value: float) -> float:
    """``value`` if it is a finite number, else ``nan``.

    Shared by both parsers below (EXV-3 V2, `docs/audit/fix-EX-E-verify.md`):
    a vendor field of ``"inf"``/``"Infinity"`` parses cleanly through
    ``float()`` into a non-finite number rather than raising, and a volume of
    infinity is not a plausible reading any more than a missing one is --
    "unknown is not zero" (CLAUDE.md #2) applies just as much to a value that
    is present but impossible. ``nan`` is the sentinel both parsers already
    use for "the vendor did not say", so a non-finite reading is folded into
    the same sentinel rather than surviving as ``inf`` to poison downstream
    arithmetic silently. ``nan`` itself is not finite, so this is also the
    identity on the existing "missing" case. `test_an_infinite_volume_was_
    kept_as_a_number` guards this.
    """
    return value if math.isfinite(value) else math.nan


def parse_chart(payload: dict, symbol: str, interval: str) -> BarSeries:
    """Parse Yahoo's chart response, dropping incomplete bars.

    A null close means the bar has no trades yet. Carrying the previous value
    forward would invent a price, so the row is dropped instead.

    **Never raises, even on an implausible stamp (EXV-3 V1).** An epoch far
    outside the platform's representable range -- a corrupted or malformed
    vendor row -- makes ``datetime.fromtimestamp`` raise ``OverflowError`` or
    ``OSError`` rather than ``ValueError``; measured directly
    (``10**20`` overflows, a very large-but-finite epoch raises ``OSError``).
    Neither was in this loop's except clause, so one bad stamp used to escape
    this "drop the row" parser as an unhandled exception instead of costing
    only that row. `test_an_overflowing_epoch_escaped_the_chart_parser`
    guards this.
    """
    result = (payload.get("chart", {}).get("result") or [None])[0]
    if not result:
        return BarSeries(symbol, interval)
    stamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    opens, highs = quote.get("open") or [], quote.get("high") or []
    lows, closes = quote.get("low") or [], quote.get("close") or []
    volumes = quote.get("volume") or []

    bars: list[Bar] = []
    for i, epoch in enumerate(stamps):
        try:
            c = closes[i]
            if c is None:
                continue
            bars.append(Bar(
                ts=dt.datetime.fromtimestamp(epoch, dt.UTC),
                open=float(opens[i] if opens[i] is not None else c),
                high=float(highs[i] if highs[i] is not None else c),
                low=float(lows[i] if lows[i] is not None else c),
                close=float(c),
                volume=_finite_or_nan(float(volumes[i] or 0.0)),
            ))
        except (IndexError, TypeError, ValueError, OverflowError, OSError):
            continue
    return BarSeries(symbol, interval, bars)


def yahoo_allowed() -> bool:
    """Whether the operator has accepted the Yahoo terms risk for bars.

    ``query1.finance.yahoo.com/robots.txt`` reads ``User-agent: *`` /
    ``Disallow: /``, verified 2026-09-04 — a blanket prohibition on automated
    access. The standing rule is that such a source is disabled by default with
    the reason stated in code, so this returns False unless the operator sets
    ``TBOT_ALLOW_YAHOO``.

    This used to be the **only** source of five-minute bars, which meant the
    MACD and RSI reading, the momentum and extension regime and the chart factor
    were all permanently absent. That is no longer true:
    ``StockAnalysisIntradayClient`` below serves five-minute OHLCV from a host
    whose robots.txt permits it, so Yahoo is now a fallback rather than the only
    road. It stays off by default and nothing depends on it.
    """
    import os

    return os.environ.get("TBOT_ALLOW_YAHOO", "").strip().lower() in ("1", "true", "yes")


class YahooBarClient:
    """Fetches intraday bars without credentials."""

    def __init__(self, *, timeout_s: float = 20.0, client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True,
            headers={"User-Agent": BOT_USER_AGENT},
        )

    def close(self) -> None:
        self._client.close()

    def fetch(self, symbol: str = "TSLA", *, interval: str = "5m",
              range_: str | None = None) -> BarSeries | None:
        """Fetch bars, or ``None`` on failure.

        The range is capped at what the interval actually supports, because
        asking for more returns an error rather than fewer bars.
        """
        range_ = range_ or MAX_RANGE.get(interval, "60d")
        try:
            resp = self._client.get(
                _CHART.format(symbol=symbol),
                params={"interval": interval, "range": range_,
                        "includePrePost": "false"},
            )
        except httpx.HTTPError:
            return None
        if resp.status_code != 200:
            return None
        try:
            payload = resp.json()
        except ValueError:
            return None
        series = parse_chart(payload, symbol, interval)
        return series if series.bars else None


# --------------------------------------------------------------- daily bars
_SA_URL = "https://stockanalysis.com/api/symbol/s/{symbol}/history"


@dataclass(frozen=True, slots=True)
class DailyBar:
    """One DATED daily row of the vendor's history: the session date and its open, high, low, close.

    Added for the strategy space (STRATEGY-SPACE, 3 Nov 2026), whose daily signals need dated OHLC
    where the realised-volatility baseline needed only closes. ``day`` is the vendor's own ``t``,
    read as an Eastern session date and never guessed from the row's position. ``volume`` is
    ``None`` when the vendor sent none or sent something unreadable: unknown is not zero.

    A row of this type is NOT yet a completed session. The vendor may carry the session still in
    progress, and nothing here can tell (``docs/strategy-space.md`` section 2 rule 2): the caller
    decides with the exchange calendar, and
    ``tbot.shadow_learning.strategy_space.live.completed_daily_bars`` is the one place that does.
    """

    day: dt.date
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None


class StockAnalysisBarClient:
    """Daily bars with no key and no terms problem.

    This exists to get the realised-volatility baseline off Yahoo. Yahoo's API
    host publishes a blanket ``User-agent: * / Disallow: /``, so every Yahoo
    source is disabled by default under the terms rule, and the realised-vol
    baseline went silent with it — which in turn made every option read as
    "richness unknown" and the volatility factor neutral.

    ``stockanalysis.com/robots.txt`` disallows only ``/e/`` and ``/p/``,
    verified 2026-09-04, so the ``/api/`` path this uses is permitted.

    Measured the same day: 2,513 daily bars with volume, 2016-09-06 to
    2026-09-03. **Daily only** — the ``period`` parameter accepts intraday
    values and silently returns daily anyway, which is worth knowing before
    trusting a request for five-minute data from it.
    """

    def __init__(self, *, timeout_s: float = 25.0,
                 client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True,
            headers={"User-Agent": BOT_USER_AGENT},
        )
        self._breaker = _StockAnalysisBreaker()

    def close(self) -> None:
        self._client.close()

    def closes(self, symbol: str = "TSLA", *, range_: str = "10Y",
               now: dt.datetime | None = None) -> list[float]:
        """Closing prices oldest-first, or an empty list on any failure.

        Never raises on anything the vendor sends. The parse used to sit outside
        the try, so a 200 carrying ``"c": "n/a"``, a list at the JSON root or a
        non-list ``data`` raised out of ``get_regime`` every cycle (REST-21).
        One unparseable row is dropped; it does not cost the other 2,500.

        **Ordered by each row's own date, not by position.** The API returns
        newest-first and this used to reverse blind, so a vendor that changed
        its order would have inverted every volatility and momentum
        calculation without raising anything. Each row carries ``t`` as an ISO
        date (verified live 2026-09-23); a row without a readable one cannot be
        placed and is dropped rather than put somewhere by guess.

        **Refused when stalled.** A vendor that keeps answering 200 but stops
        advancing was indistinguishable from a current one, because only the
        close was kept and the caller stamps fetch time (REST-34). The newest
        bar must be no older than the session *before* the most recent
        completed one: one session of publishing lag is tolerated, so the
        minutes after a close, a pre-open read and a Monday morning are all
        current. Anything older returns ``[]`` -- the same degraded mode as a
        failed request, a realised-vol baseline that is absent rather than old.

        **Breaker.** After :data:`SA_BREAKER_FAILURES` consecutive request
        failures the host is not dialled for :data:`SA_BREAKER_COOLDOWN_S`,
        returning ``[]`` without paying the client timeout -- the same
        pattern as :class:`tbot.data.quote.StockAnalysisQuoteClient`.
        Staleness (a 200 with old data) is not a request failure and does
        not trip the breaker; only a non-200, a transport error or an
        unparseable body does.

        ``now`` defaults to the wall clock; a naive one is an error.
        """
        if now is None:
            now = dt.datetime.now(dt.UTC)
        elif now.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        if self._breaker.blocked(now):
            return []
        try:
            resp = self._client.get(_SA_URL.format(symbol=symbol),
                                    params={"range": range_, "period": "Day"})
            if resp.status_code != 200:
                self._breaker.failed(now)
                return []
            payload = resp.json()
        except (httpx.HTTPError, ValueError):
            self._breaker.failed(now)
            return []
        self._breaker.ok()
        dated = _dated_daily_closes(payload)
        if not dated:
            return []
        oldest_current = _oldest_current_session(now)
        if oldest_current is not None and dated[-1][0] < oldest_current:
            log.warning("daily closes for %s end %s, before %s; the vendor has "
                        "stopped advancing and the series is refused as stale",
                        symbol, dated[-1][0], oldest_current)
            return []
        return [c for _, c in dated]

    def daily_bars(self, symbol: str = "TSLA", *, range_: str = "10Y",
                   now: dt.datetime | None = None) -> list[DailyBar]:
        """Dated daily OHLC rows, oldest first, or an empty list on any failure.

        A READ-ONLY accessor beside :meth:`closes` (STRATEGY-SPACE, 3 Nov 2026); it changes nothing
        about how :meth:`closes` works. Same request, same per-host breaker (a failure here counts
        toward the same three), same stall guard: the newest row must be no older than the session
        before the most recent completed one, or the series is refused as stale and ``[]`` is
        returned. Never raises on anything the vendor sends: one unparseable row is dropped, not
        repaired, and costs only itself. A row that is not a sane bar (a non-positive or non-finite
        price, a high under the low, a close outside the high and low) is dropped for the same
        reason: a guess in its place would be invented data.

        **The newest row may be a session still in progress.** Nothing in the response says
        otherwise (not verified), so this method returns it and the caller filters with the
        exchange calendar. Each request carries its own ten-second timeout, inside the cycle's
        budget, where the client's default is twenty-five.

        ``now`` defaults to the wall clock; a naive one is an error.
        """
        if now is None:
            now = dt.datetime.now(dt.UTC)
        elif now.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        if self._breaker.blocked(now):
            return []
        try:
            resp = self._client.get(_SA_URL.format(symbol=symbol),
                                    params={"range": range_, "period": "Day"},
                                    timeout=_DAILY_BARS_TIMEOUT_S)
            if resp.status_code != 200:
                self._breaker.failed(now)
                return []
            payload = resp.json()
        except (httpx.HTTPError, ValueError):
            self._breaker.failed(now)
            return []
        self._breaker.ok()
        rows = _dated_daily_bars(payload)
        if not rows:
            return []
        oldest_current = _oldest_current_session(now)
        if oldest_current is not None and rows[-1].day < oldest_current:
            log.warning("daily bars for %s end %s, before %s; the vendor has stopped advancing and "
                        "the series is refused as stale", symbol, rows[-1].day, oldest_current)
            return []
        return rows


_DAILY_BARS_TIMEOUT_S = 10.0
"""The per-request timeout of :meth:`StockAnalysisBarClient.daily_bars`, seconds."""


def _finite_positive(value: object) -> float | None:
    """A finite number above zero, or ``None``. A bool is not a price."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0.0 else None


def _dated_daily_bars(payload: object) -> list[DailyBar]:
    """:class:`DailyBar` rows from the daily ``/history`` body, oldest first.

    The captured row shape is ``{"t": "2026-09-24", "o", "h", "l", "c", "a", "v", "ch"}``. Every
    shape problem is a dropped row or an empty list, never a raise. A date that appears twice
    keeps the later row, matching :func:`_dated_daily_closes`.
    """
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    by_date: dict[dt.date, DailyBar] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("t"), str):
            continue
        try:
            day = dt.date.fromisoformat(row["t"][:10])
        except ValueError:
            continue
        o, h, l_, c = (_finite_positive(row.get(k)) for k in ("o", "h", "l", "c"))
        if o is None or h is None or l_ is None or c is None:
            continue
        if l_ > h or not (l_ <= o <= h) or not (l_ <= c <= h):
            continue
        volume = row.get("v")
        try:
            vol = None if volume is None or isinstance(volume, bool) else float(volume)
        except (TypeError, ValueError):
            vol = None
        if vol is not None and (not math.isfinite(vol) or vol < 0.0):
            vol = None
        by_date[day] = DailyBar(day=day, open=o, high=h, low=l_, close=c, volume=vol)
    return [by_date[d] for d in sorted(by_date)]


def _dated_daily_closes(payload: object) -> list[tuple[dt.date, float]]:
    """``(date, close)`` from the daily ``/history`` body, oldest-first.

    Every shape problem is a dropped row or an empty list, never a raise. A
    date that appears twice keeps the later row, matching ``parse_sa_candles``.
    """
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    by_date: dict[dt.date, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        close, stamp = row.get("c"), row.get("t")
        if close is None or not isinstance(stamp, str):
            continue
        try:
            c = float(close)
            day = dt.date.fromisoformat(stamp[:10])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(c):
            continue
        by_date[day] = c
    return sorted(by_date.items())


def _oldest_current_session(now: dt.datetime) -> dt.date | None:
    """The oldest session a current daily series may end on, or ``None``.

    That is the session before the most recent one to have closed by ``now``.
    ``None`` -- no check -- when the calendar cannot supply two closed sessions
    in the last three weeks, because an unknown calendar is not evidence of a
    stall, and refusing on it would degrade a working feed.
    """
    from tbot.market_calendar import session_for

    day = now.astimezone(ET).date()
    closed: list[dt.date] = []
    try:
        for _ in range(21):
            session = session_for(day)
            if session is not None and session.close <= now:
                closed.append(day)
                if len(closed) == 2:
                    return closed[1]
            day -= dt.timedelta(days=1)
    except Exception:  # the calendar is advisory for this check, never fatal
        return None
    return None


# ------------------------------------------------------------ intraday bars
_SA_CHART = "https://stockanalysis.com/api/charts/s/{symbol}/{range_}/c"

# The only two ranges that return intraday candles, and the only two the site's
# own chart offers. Measured 2026-09-08: ``1D`` is one-minute, ``5D`` is
# five-minute. Every other spelling tried -- 2D, 3D, 6D, 10D, 15D, 20D, 1W, 2W --
# answers ``{"status":400,"message":"Unknown error"}``, and 1M and longer return
# daily candles. There is no way to ask this source for more than five sessions
# of intraday history.
SA_INTRADAY_RANGE = {"1m": "1D", "5m": "5D"}


def eastern_from_vendor_epoch(epoch: int | float) -> dt.datetime:
    """Read a stockanalysis.com bar stamp as the Eastern wall clock it is.

    **This vendor's ``t`` is not a UTC instant.** It is the Eastern wall-clock
    time of the bar, encoded as though that wall clock were UTC. Reading it the
    ordinary way puts every bar four or five hours early -- a full 09:30-16:00
    session lands at 05:30-12:00 Eastern, ``Bar.is_regular_session`` rejects all
    78 of them, and the chart read is back to "no chart read" with a 200
    response and no error anywhere. That is EC-BARS-TZ, and there is a
    regression test named after it.

    Three independent pieces of evidence, all measured 2026-09-08:

    * The 1D series is exactly 390 one-minute bars whose first stamp reads
      09:30 and last reads 15:59 when interpreted as UTC. 390 one-minute bars
      is precisely one 09:30-16:00 regular session, and this source carries no
      pre- or post-market bars at all (78 per session at five minutes, on each
      of five sessions).
    * All 1,254 daily bars in the 5Y series read 00:00:00 UTC -- in January and
      in July alike. A true UTC instant for an Eastern midnight cannot be
      00:00Z in both, because the offset changes with daylight time. So the
      encoding tracks the wall clock, not the instant.
    * The site's own chart code formats these stamps with ``getUTCHours()`` and
      ``getUTCMinutes()``, i.e. it deliberately reads them as UTC in order to
      print Eastern times.

    ``replace(tzinfo=ET)`` keeps the wall-clock fields and swaps the zone, which
    is exactly the required operation. It resolves the autumn ambiguous hour to
    the first pass, which is safe here because the fold is 01:00-02:00 Eastern
    and no regular-session bar exists then.
    """
    wall = dt.datetime.fromtimestamp(epoch, dt.UTC)
    return wall.replace(tzinfo=ET)


def parse_sa_candles(payload: dict, symbol: str, interval: str) -> BarSeries:
    """Parse the stockanalysis.com candle response, dropping unpriced bars.

    A row with no close has no price, so it is dropped rather than carried
    forward from its neighbour. A row with no volume keeps its price and gets
    ``nan`` for volume: unknown is not zero, and ``nan`` is a sentinel that
    poisons any arithmetic downstream instead of quietly reading as "no shares
    traded". Every one of the 390 rows measured carried a volume, so this is a
    guard rather than a routine path.

    **A non-finite volume also reads ``nan`` (EXV-3 V2).** A vendor value of
    ``"inf"``/``"Infinity"`` parses through ``float()`` without error, so it
    used to survive as an infinite volume rather than the "unknown" sentinel a
    missing one gets. `_finite_or_nan` folds both into the same reading.
    `test_an_infinite_volume_was_kept_as_a_number` guards this.
    """
    # Any shape but a list of rows is no data, never a raise: ``fetch`` is
    # documented "Never raises" and ``{"status": 200, "data": 5}`` used to
    # raise TypeError straight through it (REST-21).
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        rows = []
    bars: list[Bar] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        close, stamp = row.get("c"), row.get("t")
        if close is None or stamp is None:
            continue
        try:
            c = float(close)
            volume = row.get("v")
            bars.append(Bar(
                ts=eastern_from_vendor_epoch(stamp),
                open=float(row["o"]) if row.get("o") is not None else c,
                high=float(row["h"]) if row.get("h") is not None else c,
                low=float(row["l"]) if row.get("l") is not None else c,
                close=c,
                volume=(_finite_or_nan(float(volume))
                        if volume is not None else math.nan),
            ))
        except (OSError, OverflowError, TypeError, ValueError):
            continue
    # One bar per stamp, the later row winning: a vendor re-emitting a bar is
    # sending a newer version of it. A duplicate used to survive as two bars
    # (REST-22). The sort is stable, so "later" is the vendor's own order.
    bars.sort(key=lambda b: b.ts)
    unique: dict[dt.datetime, Bar] = {}
    for b in bars:
        unique[b.ts] = b
    return BarSeries(symbol, interval, list(unique.values()))


class StockAnalysisIntradayClient:
    """Five-minute (or one-minute) OHLCV with no key and no terms problem.

    This is what unblocked the chart. Before it, the bot had no intraday bars at
    all: Yahoo is the obvious source and ``query1.finance.yahoo.com/robots.txt``
    is a blanket ``User-agent: * / Disallow: /``, so MACD, RSI, VWAP and the
    momentum/extension regime were all structurally unavailable and the decision
    path carried ``chart: 1.0, why: "no chart read"`` every cycle.

    **Permission, checked before use and quoted rather than summarised.**

    ``stockanalysis.com/robots.txt``, verified 2026-09-08::

        User-agent: *
        Disallow: /e/
        Disallow: /p/

    ``api.stockanalysis.com/robots.txt``, the host the site's own client calls,
    verified the same day::

        User-agent: *
        Disallow:

    An empty ``Disallow`` permits everything. Neither host restricts ``/api/``,
    which is the path used here. The terms of use, last updated 12 June 2025,
    contain no clause about automated access, crawling, scraping, rate limits or
    APIs; the only restriction on content is "It is not allowed to republish our
    content in full without our explicit permission. However, you can use
    snippets of the content as long as you do not modify the content and clearly
    state where you got it from." Nothing is republished here -- the bars are
    consumed internally to compute indicators.

    **What it actually returns, measured live 2026-09-08 (market closed; the
    most recent session was Friday 2026-09-04, Monday the 7th being Labor Day):**

    * ``5D`` -> 390 five-minute bars, 78 on each of five sessions, 09:30 to
      15:55 Eastern, no pre- or post-market rows. 390 clears the 260 the regime
      read requires and the 250-bar warm-up the recursive indicators need, but
      only just: this source cannot supply more, so the chart read has roughly
      130 bars of headroom and no more.
    * ``1D`` -> 390 one-minute bars, 09:30 to 15:59 Eastern.
    * Every row carried o/h/l/c/v; none violated ``low <= open, close <= high``.

    **Three caveats that must travel with the data:**

    * **The closing auction is not in the series.** The last five-minute bar on
      2026-09-04 closed at 353.90 against an official close of 354.08. Use the
      daily series, not the last intraday bar, when the official close matters.
    * **Intraday volume is not the day's volume.** Summed against the daily bar
      from this same vendor over five sessions it ran 52.3%, 72.0%, 81.0%, 56.0%
      and 91.8% of the official total. It is regular-session tape only. It is
      usable as shape -- relative volume across the day -- and must never be
      quoted as the session's volume.
    * **The one-minute and five-minute series disagree with each other.** On
      2026-09-04 they summed to 53,145,806 and 59,098,202 shares, an 11%
      difference on the same session from the same vendor. Pick one resolution
      and stay on it; never blend the two inside one snapshot.

    That the ``5D`` window advances during a live session is inferred from the
    site's own refresh code, which re-fetches for both ``1D`` and ``5D`` while
    the market is not closed. It was **not** verified against a live session,
    because the market was shut at the only time it could be tested.
    """

    def __init__(self, *, timeout_s: float = 25.0,
                 client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True,
            headers={"User-Agent": BOT_USER_AGENT},
        )
        self._breaker = _StockAnalysisBreaker()

    def close(self) -> None:
        self._client.close()

    def fetch(self, symbol: str = "TSLA", *, interval: str = "5m",
              now: dt.datetime | None = None) -> BarSeries | None:
        """Fetch intraday bars, or ``None`` on any failure.

        Never raises: a cycle that dies on a bar fetch is a cycle that stops
        trading, and the correct degraded mode here is an absent chart read.

        An unsupported interval returns ``None`` rather than silently falling
        back to a different one. The sibling ``/history`` endpoint accepts
        ``period=Minute`` and returns **daily** rows regardless, which is the
        exact shape of mistake this refuses to repeat.

        **Breaker.** ``get_regime`` calls this every cycle unconditionally
        (unlike the daily client's own backoff), so a hung or black-holing
        host used to pay its full client timeout (25s) inside the 60s cycle
        budget every single cycle. After :data:`SA_BREAKER_FAILURES`
        consecutive request failures the host is not dialled for
        :data:`SA_BREAKER_COOLDOWN_S`, returning ``None`` immediately
        instead (critic#3, review-REST3-1 MAJOR). ``now`` defaults to the
        wall clock; a naive one is an error, matching every other timestamp
        in this codebase.
        """
        if now is None:
            now = dt.datetime.now(dt.UTC)
        elif now.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        range_ = SA_INTRADAY_RANGE.get(interval)
        if range_ is None:
            return None
        if self._breaker.blocked(now):
            return None
        try:
            resp = self._client.get(
                _SA_CHART.format(symbol=symbol.lower(), range_=range_))
        except httpx.HTTPError:
            self._breaker.failed(now)
            return None
        if resp.status_code != 200:
            self._breaker.failed(now)
            return None
        try:
            payload = resp.json()
        except ValueError:
            self._breaker.failed(now)
            return None
        self._breaker.ok()
        if not isinstance(payload, dict):
            return None
        # The body carries its own status, and an error body can arrive under a
        # 200. Anything that is not an explicit 200 is treated as a failure.
        if payload.get("status") not in (200, None):
            return None
        series = parse_sa_candles(payload, symbol, interval)
        return series if series.bars else None
