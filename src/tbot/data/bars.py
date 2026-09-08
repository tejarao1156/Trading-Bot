"""Intraday price bars from Yahoo. No API key required.

Feeds the indicator layer, which until now computed nothing because nothing
supplied it with prices.

Yahoo's limits, verified live: 5-minute bars go back 60 days, 1-minute about a
week, and a request beyond that is refused with an explicit message rather than
silently truncated. Sixty days of 5-minute bars is about 4,700 rows, far more
than the 250-bar warm-up the recursive indicators need.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import httpx

from tbot.market_calendar import ET

__all__ = ["Bar", "BarSeries", "YahooBarClient", "parse_chart"]

_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

# Verified against the API's own refusal message: "5m data not available ...
# The requested range must be within the last 60 days."
MAX_RANGE = {"1m": "7d", "2m": "60d", "5m": "60d", "15m": "60d",
             "1h": "730d", "1d": "10y"}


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


def parse_chart(payload: dict, symbol: str, interval: str) -> BarSeries:
    """Parse Yahoo's chart response, dropping incomplete bars.

    A null close means the bar has no trades yet. Carrying the previous value
    forward would invent a price, so the row is dropped instead.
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
                volume=float(volumes[i] or 0.0),
            ))
        except (IndexError, TypeError, ValueError):
            continue
    return BarSeries(symbol, interval, bars)


def yahoo_allowed() -> bool:
    """Whether the operator has accepted the Yahoo terms risk for bars.

    ``query1.finance.yahoo.com/robots.txt`` reads ``User-agent: *`` /
    ``Disallow: /``, verified 2026-09-04 — a blanket prohibition on automated
    access. The standing rule is that such a source is disabled by default with
    the reason stated in code, so this returns False unless the operator sets
    ``TBOT_ALLOW_YAHOO``.

    The consequence is larger here than for the news feeds and is worth stating
    plainly: this is the **only** source of five-minute bars, so with it off the
    MACD and RSI reading, the momentum and extension regime, the chart factor
    and the realised-volatility baseline all go quiet. They degrade to neutral
    rather than to a guess, which is the correct failure, but the bot loses its
    entire view of the chart. A free API key from Alpha Vantage, Tiingo or
    Finnhub is the alternative that carries no terms risk.
    """
    import os

    return os.environ.get("TBOT_ALLOW_YAHOO", "").strip().lower() in ("1", "true", "yes")


class YahooBarClient:
    """Fetches intraday bars without credentials."""

    def __init__(self, *, timeout_s: float = 20.0, client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh) TSLA-PaperBot/0.1"},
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
            headers={"User-Agent": ("Mozilla/5.0 (Macintosh) TSLA-PaperBot/0.1 "
                                    "(contact: aiteam@wybe.ai)")},
        )

    def close(self) -> None:
        self._client.close()

    def closes(self, symbol: str = "TSLA", *, range_: str = "10Y") -> list[float]:
        """Closing prices oldest-first, or an empty list on any failure.

        The API returns newest-first; this reverses it, because every consumer
        here treats the last element as the most recent and a silently reversed
        series would invert every volatility and momentum calculation without
        raising anything.
        """
        try:
            resp = self._client.get(_SA_URL.format(symbol=symbol),
                                    params={"range": range_, "period": "Day"})
            if resp.status_code != 200:
                return []
            rows = (resp.json() or {}).get("data") or []
        except (httpx.HTTPError, ValueError):
            return []
        out = [float(r["c"]) for r in rows
               if isinstance(r, dict) and r.get("c") is not None]
        out.reverse()
        return out
