"""The watcher's bars lane had a list of categories and no list of symbols.

N13 (20 Nov 2026) removed SPY and QQQ from the MACD/RSI watcher and took `US_ETF` out of
`SHADOW_BARS_CATEGORIES`. The lane still took any symbol: `shadow_bars_fetch("SPY",
category="US_STOCK")` reached the SDK (the N13 entry in CLAUDE.md says so in its own words).
Nothing called it, and nothing stopped it. The operator did not want SPY or QQQ requests
(his 19 Nov 2026 words), and the lane is the last door.

*24 Nov 2026 (F16), removed 25 Nov 2026 (S1):* the market lane was a different method (``market_bars_fetch``) with
its own list, its own category and its own breaker, built on his approval of 24 Nov 2026 at 03:04:26 ET; the
operator removed it the next evening. This door stays TSLA-only and every assertion below is unchanged.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.data.webull_quotes import SHADOW_BARS_SYMBOLS, WebullQuotes

_NOW = dt.datetime.now(dt.UTC).replace(microsecond=0) + dt.timedelta(hours=6)


class _Market:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def get_batch_history_bar(self, symbols, category, timespan, count="200",
                              real_time_required=None, trading_sessions=None,
                              start_time=None, end_time=None):
        self.calls.append((tuple(symbols), category, trading_sessions))
        ts = int(_NOW.timestamp() * 1000) - 90_000
        return [{"timestamp": ts, "open": 300.0, "high": 300.0, "low": 300.0,
                 "close": 300.0, "volume": 100.0, "trading_session": "RTH"}]


def _quotes() -> tuple[WebullQuotes, _Market]:
    q = WebullQuotes(app_key="k", app_secret="s")
    m = _Market()
    q._market_api = m
    return q, m


@pytest.mark.parametrize("symbol", ["SPY", "QQQ", "AAPL", "TSLL", "tsla", " TSLA", "TSLA,SPY"])
def test_the_watcher_lane_asked_for_a_symbol_other_than_tsla(symbol):
    q, market = _quotes()

    assert q.shadow_bars_fetch(symbol, 200, now=_NOW, category="US_STOCK") is None
    assert q.shadow_bars_fetch(symbol, 200, now=_NOW, category="US_STOCK",
                               sessions="PRE,RTH") is None

    assert market.calls == [], f"a request for {symbol!r} reached the SDK"
    assert q.shadow_bars_breaker_reason() is None, (
        "a refused symbol is not a failure and must not count toward the lane's breaker")


def test_the_watcher_lane_still_asks_for_tsla():
    q, market = _quotes()

    got = q.shadow_bars_fetch("TSLA", 200, now=_NOW, category="US_STOCK")

    assert got is not None
    assert [c[:2] for c in market.calls] == [(("TSLA",), "US_STOCK")]


def test_the_symbol_list_is_tsla_and_nothing_else():
    assert SHADOW_BARS_SYMBOLS == ("TSLA",)


def test_the_lane_list_and_the_watchers_own_map_disagreed():
    from tbot.data.watch_bars import SYMBOL_CATEGORY
    from tbot.shadow_learning.compute.macd_rsi_watch import WATCHED_SYMBOLS

    assert set(WATCHED_SYMBOLS) <= set(SHADOW_BARS_SYMBOLS), (
        "the watcher watches a symbol the lane refuses")
    assert set(SYMBOL_CATEGORY) <= set(SHADOW_BARS_SYMBOLS)
