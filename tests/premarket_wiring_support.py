"""Shared builders for the pre-market recorder WIRING tests (build group PM-C; not collected).

PM-A built and tested the recorder, the rule and the store at module level, always
giving the quote and the recorder the SAME clock. These helpers build what PM-C has
to prove: a real ``Application`` whose ``run_once`` is the entry point the operator's
process starts at, its network stages replaced by nothing, a quote reader that
answers the way the real client does (a fetch stamped a little AFTER the cycle's
own clock, the vendor's print stamped a little before the fetch), and the Webull
bar book behind a fake reader.

Nothing here is live data. Every number is built to put one named counter-case from
``docs/audit/research/pm-c-premarket-predictor.md`` in front of the code.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import time

import tbot.app as app_mod
from tbot.app import build
from tbot.compute import premarket as pm
from tbot.data.bars import Bar, BarSeries
from tbot.data.news import NewsItem
from tbot.data.quote import ExtendedQuote
from tbot.data.sources import NEWS_SOURCES
from tbot.market_calendar import ET
from tbot.storage import premarket_call as store

MON = dt.date(2026, 9, 28)         # a Monday: the open is 13:30Z
TUE = dt.date(2026, 9, 8)          # the day the WB-D bar tests use
FRI = dt.date(2026, 10, 2)         # the morning the host slept through
SATURDAY = dt.date(2026, 10, 3)

PRIOR_CLOSE = 354.11
GAP_PRICE = 360.40                 # +1.78%, the 2 Oct morning
SWITCH = "TBOT_PREMARKET_RECORDER_ENABLED"
NEWS_FEED = next(s.name for s in NEWS_SOURCES if s.name != "stocktwits")


def et(hh: int, mm: int, ss: float = 0, day: dt.date = MON) -> dt.datetime:
    """An aware Eastern instant."""
    sec = int(ss)
    micro = round((ss - sec) * 1_000_000)
    return dt.datetime(day.year, day.month, day.day, hh, mm, sec, micro, tzinfo=ET)


# ------------------------------------------------------------------- quotes
def extended_quote(*, fetched_at: dt.datetime, behind_s: float = 3.0,
                   price: float | None = GAP_PRICE, close: float = PRIOR_CLOSE,
                   session: str = "Pre-market") -> ExtendedQuote:
    """What the vendor's client returns: ``extended_at`` is ``behind_s`` before the fetch
    stamp, which is the request START (negative: stamped after it)."""
    return ExtendedQuote(
        symbol="TSLA", close=close, session=session, extended=price,
        extended_at=fetched_at - dt.timedelta(seconds=behind_s), fetched_at=fetched_at)


class QuoteDesk:
    """A quote reader that behaves like ``StockAnalysisQuoteClient.fetch``.

    ``cycle(at)`` is what the loop's clock says; the reader stamps its fetch
    ``lag_s`` AFTER it (the real client reads the wall clock when it is asked,
    which is after ``run_once`` took its own). ``calls`` counts the asks.

    ``fetched_at`` is the REQUEST START, as ``StockAnalysisQuoteClient.fetch`` stamps
    it (``at = now or datetime.now(UTC)`` before the GET), and the answer comes back
    ``latency_s`` later: the reader really waits that long, so the loop measures it.
    ``behind_s`` is how far before the request start the vendor stamped its last
    print; NEGATIVE means the print was made while the request was in flight, which a
    busy tape does.
    """

    def __init__(self, *, lag_s: float = 0.4, behind_s: float = 3.0,
                 price: float | None = GAP_PRICE, close: float = PRIOR_CLOSE,
                 fail: bool = False, latency_s: float = 0.0) -> None:
        self.latency_s = latency_s
        self.lag_s = lag_s
        self.behind_s = behind_s
        self.price = price
        self.close = close
        self.fail = fail
        self.calls = 0
        self.cycle_at: dt.datetime | None = None
        self.last: ExtendedQuote | None = None

    def __call__(self) -> ExtendedQuote | None:
        self.calls += 1
        if self.fail or self.cycle_at is None:
            return None
        self.last = extended_quote(
            fetched_at=self.cycle_at + dt.timedelta(seconds=self.lag_s),
            behind_s=self.behind_s, price=self.price, close=self.close)
        if self.latency_s:
            time.sleep(self.latency_s)       # the response arrives after the request began
        return self.last


# ---------------------------------------------------------------- bar reader
class _Fetch:
    def __init__(self, series, delay, endpoint, requested_at, count):
        self.series = series
        self.delay_minutes = delay
        self.endpoint = endpoint
        self.requested_at = requested_at
        self.count = count


class BarReader:
    """A Webull reader that releases a minute only once it has ended (the shape
    ``tests/test_webull_bars_wiring.FakeBarReader`` pins). ``truth`` maps a
    minute's start to its bar; days not given have no bars at all."""

    def __init__(self, days=(), *, price=None, open_to_end_move: float | None = None,
                 delay: float | None = 0.0, lag_s: float = 0.2) -> None:
        self.truth: dict[dt.datetime, Bar] = {}
        for day in days:
            for i in range(390):
                ts = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET) \
                    + dt.timedelta(minutes=i)
                p = price(day, i) if price else 400.0
                self.truth[ts] = Bar(ts, p, p, p, p, 1000.0 + i)
        self.delay = delay
        self.lag_s = lag_s
        self.calls: list[dt.datetime] = []

    def overlays(self, symbols):
        return {}

    def bar_breaker_reason(self):
        return None

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        self.calls.append(now)
        one = dt.timedelta(minutes=1)
        bars = sorted((b for b in self.truth.values() if b.ts + one <= now),
                      key=lambda b: b.ts)[-count:]
        return _Fetch(BarSeries(symbol, "1m", bars) if bars else None,
                      self.delay, "api.webull.com",
                      now + dt.timedelta(seconds=self.lag_s), count)


def morning_prices(day: dt.date, *, drop_after: int = 14):
    """A reader ``price`` that is flat at 400 and 402.4 from the 14th minute of ``day``."""
    return lambda d, i: (402.4 if (d == day and i >= drop_after) else 400.0)


# ------------------------------------------------------------------ the app
def quiet_network(monkeypatch) -> None:
    """The cycle's vendors replaced by nothing: no rates, no intraday, no daily, no Yahoo."""

    class _Intraday:
        def fetch(self, symbol, interval="5m", now=None):
            return None

        def close(self):
            pass

    class _Yahoo:
        def fetch(self, symbol, interval="5m"):
            return None

        def close(self):
            pass

    class _Daily:
        def closes(self, symbol, now=None):
            return []

        def close(self):
            pass

    monkeypatch.setattr(app_mod, "StockAnalysisIntradayClient", _Intraday)
    monkeypatch.setattr(app_mod, "YahooBarClient", _Yahoo)
    monkeypatch.setattr(app_mod, "StockAnalysisBarClient", _Daily)
    monkeypatch.setattr(app_mod, "refresh_rates", lambda now=None: None)


def make_app(tmp_path, monkeypatch, *, on: bool = False, bars: str | None = None,
             reader=None, desk: QuoteDesk | None = None, env: dict | None = None,
             read_only: bool = False, chain=None, items=None):
    """A real application on a temporary directory, the cycle closed. ``run_once``
    is the real one. ``on`` sets the new switch through the environment, the way
    the operator would."""
    quiet_network(monkeypatch)
    e = {"TBOT_DATA_DIR": str(tmp_path / "data"), "TBOT_DRY_RUN": "true", **(env or {})}
    if on:
        e[SWITCH] = "true"
    if bars is not None:
        e["TBOT_WEBULL_BARS"] = bars
    app = build(e, quotes_source=reader, read_only=read_only)
    app.engine.fetch_chain = lambda now: chain
    app.engine.fetch_news = lambda now: list(items or [])
    app.engine.marks = ((lambda: {q.occ_symbol: q.mid for q in chain.quotable()})
                        if chain is not None else (lambda: {}))
    app.engine.reconciled = True
    app.quote_reader = desk
    app.spot_rotation = None
    if app.dashboard is not None:
        app.dashboard.regime_reader = None
    app.config["parquet_dir"] = str(tmp_path / "pq")
    return app


def healthy_news(app, at: dt.datetime) -> None:
    """One non-social news feed answered a minute ago: the news is known."""
    app.registry.get(NEWS_FEED).record_success(at - dt.timedelta(minutes=1))


def cycle(app, at: dt.datetime, desk: QuoteDesk | None = None):
    """One real ``run_once`` at ``at``, with the quote desk told the cycle's clock."""
    desk = desk if desk is not None else app.quote_reader
    if isinstance(desk, QuoteDesk):
        desk.cycle_at = at
    return app.run_once(at)


def rows(app) -> list[dict]:
    return store.rows_for(app.conn, "TSLA")


def row_on(app, day: dt.date) -> dict | None:
    return store.get_row(app.conn, day, "TSLA")


def news_item(n: int, title: str, source: str, at: dt.datetime) -> NewsItem:
    return NewsItem(f"n{n}", source, title, at)


# -------------------------------------------------------------------- logs
class Records:
    """Records on the ``tbot`` logger. ``build`` calls ``basicConfig(force=True)``,
    which strips the root handlers (and with them pytest's caplog)."""

    def __init__(self) -> None:
        self.items: list[logging.LogRecord] = []

        class H(logging.Handler):
            def emit(inner, record):
                self.items.append(record)

        self._handler = H()
        self._logger = logging.getLogger("tbot")
        self._old = self._logger.level

    def __enter__(self) -> Records:
        self._logger.addHandler(self._handler)
        self._logger.setLevel(logging.DEBUG)
        return self

    def __exit__(self, *exc) -> None:
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._old)

    def text(self, minimum: int = 0, startswith: str | None = None) -> str:
        return "\n".join(r.getMessage() for r in self.items
                         if r.levelno >= minimum
                         and (startswith is None or r.getMessage().startswith(startswith)))

    def lines(self, startswith: str, minimum: int = 0) -> list[logging.LogRecord]:
        return [r for r in self.items
                if r.levelno >= minimum and r.getMessage().startswith(startswith)]


# ------------------------------------------------------------ the ledger
def dump(conn: sqlite3.Connection, *, skip: tuple[str, ...] = ("premarket_call",)) -> dict:
    """Every table of the ledger but ``skip``, as sorted tuples: what a differential
    compares. Columns that hold the wall clock of the WRITE (``recorded_at`` and kin) are
    left out: they differ between two runs of the same morning whatever the code does."""
    out: dict[str, list] = {}
    wall_clock = {"recorded_at", "created_at", "ingest_ts"}
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name")]
    for name in tables:
        if name in skip:
            continue
        cur = conn.execute(f'SELECT * FROM "{name}"')
        names = [c[0] for c in cur.description]
        keep = [i for i, c in enumerate(names) if c not in wall_clock]
        out[name] = sorted((tuple(r[i] for i in keep) for r in cur.fetchall()), key=repr)
    return out


def rule_constants() -> tuple:
    return (pm.RULE_VERSION, pm.GAP_SOURCE, pm.GAP_MIN, pm.GAP_MAX_AGE_S)
