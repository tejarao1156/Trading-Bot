"""The doubles of ``tests/test_webull_bars_wiring.py`` and the whole-application builder, in a support file (G0 of the removal, X25).

``FakeBarReader`` (a Webull bar reader that releases a minute only once it has ended), ``Spies`` and ``install_spies`` (stockanalysis and Yahoo
stand-ins that record every ask), and ``make_app`` (a whole application with the network replaced) were moved here from
``tests/test_webull_bars_wiring.py``, which imports them back (rule R-A of ``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``: a test file that a
kept test imports is never deleted first; G9 trims that file). ``tests/test_end_to_end_cycle.py`` (X25) uses them too.

Changed in the move (X25): ``make_app`` takes ``broker=`` (``build`` takes it) and no longer sets the drive's settings; the old file keeps
a thin ``make_app`` of its own that adds them, so its tests are unchanged. ``install_spies`` patches four ``app`` names with
``raising=True``: a group that removes one of them from ``app.py`` changes that spy to ``raising=False`` in the same group (rule R-F).

No network: the Webull reader is a fake, stockanalysis and Yahoo are spies, and ``refresh_rates`` is stubbed.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import tbot.app as app_mod
from tbot.app import build
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET

DAY = dt.date(2026, 9, 8)                       # a normal Tuesday


# ------------------------------------------------------------------ doubles
@dataclass
class FakeFetch:
    series: BarSeries | None
    delay_minutes: float | None
    endpoint: str
    requested_at: dt.datetime
    count: int


class FakeBarReader:
    """A Webull reader that releases a minute only once it has ended.

    ``price(day, i)`` is the minute-``i`` close (and open, high and low).
    Carries ``overlays`` so ``build`` can take it as ``quotes_source``.
    """

    def __init__(self, days=(DAY,), *, price=None, endpoint="api.webull.com",
                 delay: float | None = 0.0, lag_s: float = 0.2) -> None:
        self.price = price or (lambda day, i: 400.0)
        self.truth: dict[dt.datetime, Bar] = {}
        for day in days:
            for i in range(390):
                ts = dt.datetime(day.year, day.month, day.day, 9, 30,
                                 tzinfo=ET) + dt.timedelta(minutes=i)
                p = self.price(day, i)
                self.truth[ts] = Bar(ts, p, p, p, p, 1000.0 + i)
        self.endpoint = endpoint
        self.delay = delay
        self.lag_s = lag_s
        self.calls: list[tuple[dt.datetime, int]] = []
        self.breaker: str | None = None
        self.fail = False
        self.raises = False
        self.junk: object | None = None

    def overlays(self, symbols):
        return {}

    def bar_breaker_reason(self) -> str | None:
        return self.breaker

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        self.calls.append((now, count))
        if self.raises:
            raise RuntimeError("the reader blew up")
        if self.junk is not None:
            return self.junk
        if self.breaker or self.fail:
            return None
        one = dt.timedelta(minutes=1)
        bars = sorted((b for b in self.truth.values() if b.ts + one <= now),
                      key=lambda b: b.ts)[-count:]
        return FakeFetch(BarSeries(symbol, "1m", bars) if bars else None,
                         self.delay, self.endpoint,
                         now + dt.timedelta(seconds=self.lag_s), count)


@dataclass
class Spies:
    """stockanalysis and Yahoo stand-ins that record every ask."""
    intraday: list = field(default_factory=list)
    yahoo: list = field(default_factory=list)
    daily: list = field(default_factory=list)
    rates: list = field(default_factory=list)
    intraday_series: BarSeries | None = None


def install_spies(monkeypatch, spies: Spies) -> None:
    class Intraday:
        def fetch(self, symbol, interval="5m", now=None):
            spies.intraday.append(now)
            return spies.intraday_series

        def close(self):
            pass

    class Yahoo:
        def fetch(self, symbol, interval="5m"):
            spies.yahoo.append(interval)
            return None

        def close(self):
            pass

    class Daily:
        def closes(self, symbol, now=None):
            spies.daily.append(now)
            return []

        def close(self):
            pass

    monkeypatch.setattr(app_mod, "StockAnalysisIntradayClient", Intraday)
    monkeypatch.setattr(app_mod, "YahooBarClient", Yahoo)
    monkeypatch.setattr(app_mod, "StockAnalysisBarClient", Daily)
    monkeypatch.setattr(app_mod, "refresh_rates",
                        lambda now=None: spies.rates.append(now))


def make_app(tmp_path, monkeypatch, *, bars, reader=None, spies=None,
             chain=None, env=None, dry_run="true", read_only=False, broker=None):
    """A whole application with the network replaced and the cycle closed.

    ``broker`` goes to ``build`` as it is (``None``: ``build`` picks its own). No strategy setting is set here: a caller that needs one
    passes it in ``env``."""
    spies = spies if spies is not None else Spies()
    install_spies(monkeypatch, spies)
    e = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": dry_run, **(env or {})}
    if bars is not None:
        e["TBOT_WEBULL_BARS"] = bars
    app = build(e, broker=broker, quotes_source=reader, read_only=read_only)
    app.engine.fetch_chain = lambda now: chain
    app.engine.fetch_news = lambda now: []
    app.engine.marks = ((lambda: {q.occ_symbol: q.mid for q in chain.quotable()})
                        if chain is not None else (lambda: {}))
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    return app, spies
