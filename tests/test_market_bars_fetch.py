"""F16 (24 Nov 2026): the market lane's request path, ``WebullQuotes.market_bars_fetch``.

One batched ``US_ETF`` one-minute bars request for SPY and QQQ, with a breaker of its OWN. The
mistakes this file holds: a 429 on an ETF request shutting a breaker that something that trades
reads (the shared pair the chain, the held read and the entry read use; the TSLA bars breaker the
exits and the MACD/RSI rule use); the lane asking for a symbol or a category it was not built for
(the operator removed SPY and QQQ from the MACD/RSI watcher on 19 Nov 2026, N13: this lane is a
separate, record-only reader that he approved on 24 Nov 2026 at 03:04 ET); one symbol's missing
answer read as a failed request, or as the other symbol's bars; and a new SDK call site that
nobody pinned.

Nothing here touches the network: the SDK client is a fake.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
from pathlib import Path

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.webull_quotes import (
    MARKET_BARS_CATEGORY,
    MARKET_BARS_FAILURE_HOLD_S,
    MARKET_BARS_FAILURES,
    MARKET_BARS_RATE_LIMIT_HOLD_S,
    MARKET_BARS_SYMBOLS,
    SHADOW_BARS_CATEGORIES,
    SHADOW_BARS_SYMBOLS,
    BarFetch,
    WebullQuotes,
)
from tbot.market_calendar import ET

DAY = dt.date(2026, 11, 24)
SPY, QQQ = "SPY", "QQQ"


def et(h: int, m: int, s: int = 0) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, h, m, s, tzinfo=ET)


NOW = et(10, 30).astimezone(dt.UTC)


class _RateLimited(Exception):
    http_status = 429


def _row(ts: dt.datetime, close: float, session: str = "RTH") -> dict:
    return {"timestamp": int(ts.timestamp() * 1000), "open": close, "high": close + 0.1,
            "low": close - 0.1, "close": close, "volume": 1000.0, "trading_session": session}


def _group(symbol: str | None, closes: list[float], *, delay=0, start=(10, 0)) -> dict:
    t0 = et(*start)
    rows = [_row(t0 + dt.timedelta(minutes=i), c) for i, c in enumerate(closes)]
    g: dict = {"result": rows, "delay_minutes": delay}
    if symbol is not None:
        g["symbol"] = symbol
    return g


class _Market:
    """The SDK's market client: every request is recorded, the answer is what the test set."""

    def __init__(self, answer=None, *, raises: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.answer = answer
        self.raises = raises

    def get_batch_history_bar(self, symbols, category, timespan, count="200",
                              real_time_required=None, trading_sessions=None,
                              start_time=None, end_time=None):
        self.calls.append({"symbols": list(symbols), "category": category, "timespan": timespan,
                           "count": count, "trading_sessions": trading_sessions,
                           "end_time": end_time})
        if self.raises is not None:
            raise self.raises
        if self.answer is not None:
            return self.answer
        return {"result": [_group(SPY, [500.0, 500.5, 501.0]), _group(QQQ, [400.0, 400.4, 400.9])]}


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _quotes(market: _Market | None = None) -> tuple[WebullQuotes, _Market, _Clock]:
    q = WebullQuotes(app_key="k", app_secret="s")
    m = market or _Market()
    q._market_api = m
    clock = _Clock()
    q._clock = clock
    q._wall_clock = lambda: NOW
    return q, m, clock


PAIR = ("SPY", "QQQ")


# ----------------------------------------------------------------------------- the request
def test_the_market_lane_sent_two_requests_for_two_symbols():
    """One request, both symbols, the ETF category, one-minute bars, no session field and no end
    time: the batch is what makes the lane cost one request a cycle where the old per-symbol lane
    cost two (F16 brief, section 6)."""
    q, market, _ = _quotes()

    got = q.market_bars_fetch(PAIR, 10, now=NOW)

    assert len(market.calls) == 1, f"{len(market.calls)} requests for two symbols"
    call = market.calls[0]
    assert call["symbols"] == ["SPY", "QQQ"] and call["category"] == "US_ETF"
    assert call["timespan"] == "M1" and call["count"] == "10"
    assert call["trading_sessions"] is None and call["end_time"] is None
    assert got is not None and set(got) == {SPY, QQQ}
    for sym, closes in ((SPY, [500.0, 500.5, 501.0]), (QQQ, [400.0, 400.4, 400.9])):
        fetch = got[sym]
        assert isinstance(fetch, BarFetch) and fetch.delay_minutes == 0.0
        assert [b.close for b in fetch.series.bars] == closes, sym
        assert fetch.requested_at == NOW and fetch.count == 10 and fetch.endpoint


@pytest.mark.parametrize("symbols", [
    ("TSLA",), ("AAPL", "SPY"), ("VIXY", "SPY", "QQQ"), ("SPY",), ("QQQ", "SPY"),
    ("spy", "qqq"), (" SPY", "QQQ"), ("SPY,QQQ",), "SPY,QQQ", "SPY", (), ("SPY", "QQQ", "SPY"),
    (None, None), ["SPY", "QQQ", "TSLA"],
])
def test_the_market_lane_asked_for_a_symbol_other_than_spy_or_qqq(symbols):
    """Exact match on the pair, no case folding, no trimming, no subset, no extra, no reorder:
    anything else is refused BEFORE a request and is not a failure of the lane."""
    q, market, _ = _quotes()

    assert q.market_bars_fetch(symbols, 10, now=NOW) is None

    assert market.calls == [], f"a request for {symbols!r} reached the SDK"
    assert q.market_bars_breaker_reason() is None, "a refused list counted toward the breaker"


def test_the_market_lane_list_and_category_are_the_two_etfs_and_nothing_else():
    assert MARKET_BARS_SYMBOLS == ("SPY", "QQQ") and MARKET_BARS_CATEGORY == "US_ETF"
    # the N13 door stays shut: the watcher's lane is TSLA and US_STOCK, whatever this lane is
    assert SHADOW_BARS_SYMBOLS == ("TSLA",) and SHADOW_BARS_CATEGORIES == ("US_STOCK",)


def test_the_market_lane_asked_in_the_wrong_category():
    """The category is not an argument: a caller cannot ask the market lane for ``US_STOCK``."""
    q, market, _ = _quotes()
    import inspect

    assert "category" not in inspect.signature(q.market_bars_fetch).parameters
    q.market_bars_fetch(PAIR, 10, now=NOW)
    assert {c["category"] for c in market.calls} == {"US_ETF"}


def test_the_market_lane_paged_back_in_time():
    """The lane never pages: it has no ``end_time`` argument, so a request is always the newest
    window."""
    q, _market, _ = _quotes()
    import inspect

    assert "end_time" not in inspect.signature(q.market_bars_fetch).parameters


def test_a_naive_time_was_read_as_utc():
    q, market, _ = _quotes()
    with pytest.raises(ValueError):
        q.market_bars_fetch(PAIR, 10, now=dt.datetime(2026, 11, 24, 10, 30))
    assert market.calls == []


def test_the_market_lane_asked_for_more_bars_than_the_venue_allows():
    q, market, _ = _quotes()
    q.market_bars_fetch(PAIR, 99999, now=NOW)
    q.market_bars_fetch(PAIR, "junk", now=NOW)         # type: ignore[arg-type]
    assert [c["count"] for c in market.calls] == [str(wq.BAR_COUNT_MAX), str(wq.DEFAULT_BAR_COUNT)]


# ----------------------------------------------------------------------- the two breakers
def _tsla_group_answer() -> dict:
    return {"result": [_group("TSLA", [300.0, 300.5])]}


def test_a_market_lane_429_opened_the_shared_breaker():
    """A 429 on the lane changes none of the shared pair's state. The shared pair is what the chain
    scan, the listing, the stock print, the held read and the entry read stop on (900 s); the lane
    is a record-only look at two ETFs and must never be able to blind them."""
    q, market, _ = _quotes(_Market(raises=_RateLimited("too many requests")))
    before = (q._failures, q._open_until, q.breaker_reason(), q.held_hold_reason())

    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None

    assert q.market_bars_breaker_reason() is not None and "429" in q.market_bars_breaker_reason()
    assert q._breaker_open() is False, "a market lane 429 opened the chain's shared breaker"
    assert (q._failures, q._open_until, q.breaker_reason(), q.held_hold_reason()) == before
    assert q._watch_open_until is None and q._watch_failures == {}
    assert len(market.calls) == 1


def test_a_market_lane_429_opened_the_tsla_bars_breaker():
    """The TSLA bars breaker holds the bars the exits and the MACD/RSI rule read. A 429 on the ETF
    batch must leave it shut-free, and TSLA's own bars must still be asked and answered."""
    market = _Market(raises=_RateLimited("too many requests"))
    q, _m, _ = _quotes(market)
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None
    assert q._bar_breaker_open() is False and q.bar_breaker_reason() is None
    assert q._bar_failures == 0 and q._bar_open_until is None

    market.raises = None
    market.answer = _tsla_group_answer()
    tsla = q.stock_bars_fetch("TSLA", 10, now=NOW)
    assert tsla is not None and tsla.series is not None, "TSLA's bars stopped working"
    assert market.calls[-1]["category"] == "US_STOCK"


def test_a_market_lane_failure_shut_the_watchers_tsla_look():
    """Two lanes, two breakers. Three failures shut the market lane and leave the watcher's
    pre-market look (the record-only TSLA lane) asking."""
    market = _Market(raises=RuntimeError("boom"))
    q, _m, _ = _quotes(market)
    for _ in range(MARKET_BARS_FAILURES):
        assert q.market_bars_fetch(PAIR, 10, now=NOW) is None
    assert q.market_bars_breaker_reason() is not None

    assert q.shadow_bars_breaker_reason() is None
    market.raises = None
    market.answer = _tsla_group_answer()
    got = q.shadow_bars_fetch("TSLA", 10, now=NOW, category="US_STOCK")
    assert got is not None, "the market lane's failures shut the watcher's TSLA look"


def test_a_watcher_429_opened_the_market_lane():
    market = _Market(raises=_RateLimited("too many requests"))
    q, _m, _ = _quotes(market)
    assert q.shadow_bars_fetch("TSLA", 10, now=NOW, category="US_STOCK") is None
    assert q.shadow_bars_breaker_reason() is not None

    assert q.market_bars_breaker_reason() is None
    market.raises = None
    got = q.market_bars_fetch(PAIR, 10, now=NOW)
    assert got is not None and got[SPY] is not None, "a watcher 429 shut the market lane"


def test_a_tsla_bars_429_opened_the_market_lane():
    market = _Market(raises=_RateLimited("too many requests"))
    q, _m, _ = _quotes(market)
    assert q.stock_bars_fetch("TSLA", 10, now=NOW) is None
    assert q.bar_breaker_reason() is not None
    market.raises = None
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is not None


def test_one_429_shut_the_market_lane_for_fifteen_minutes_and_no_request_went_through_it():
    q, market, clock = _quotes(_Market(raises=_RateLimited("too many requests")))
    assert MARKET_BARS_RATE_LIMIT_HOLD_S == 900.0
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None
    reason = q.market_bars_breaker_reason()
    assert reason is not None and "429" in reason and "not asking again until" in reason

    clock.t += 899.0
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None
    assert len(market.calls) == 1, "the shut lane still sent a request"

    clock.t += 2.0                                 # past 900 s: asked again
    market.raises = None
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is not None
    assert len(market.calls) == 2 and q.market_bars_breaker_reason() is None


def test_a_market_lane_429_line_was_counted_as_the_chains_or_the_bars_429():
    """The boards count log lines: the quality monitor reads ``webull quotes: rate limited (HTTP 429)
    against api.webull.com`` as the option reader's 429 (an R4 rollback trigger), the session checker
    reads ``webull quotes: bars rate limited`` as the TSLA bars reader's, and the nightly loop's regex
    reads ``webull quotes: (bars )?rate limited ... not asking again for Ns`` as a Webull breaker. The
    lane's lines carry their own name (``market bars``), so none of those readers counts a lane 429 as
    the chain's or the TSLA bars'."""
    import logging
    import re

    seen: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    keep = _Keep(level=logging.DEBUG)
    wq.log.addHandler(keep)
    old_level = wq.log.level
    wq.log.setLevel(logging.DEBUG)
    try:
        q, _m, _ = _quotes(_Market(raises=_RateLimited("too many requests")))
        q.market_bars_fetch(PAIR, 10, now=NOW)
    finally:
        wq.log.removeHandler(keep)
        wq.log.setLevel(old_level)
    assert any(m.startswith("webull quotes: market bars rate limited (HTTP 429)") for m in seen), seen
    chain = "webull quotes: rate limited (HTTP 429) against api.webull.com"
    nightly = re.compile(r"webull quotes: (bars )?(?:rate limited \(HTTP \d+\)|\d+ consecutive "
                         r"(?:failures|timeouts)) against (\S+?); not asking again for (\d+)s")
    for line in seen:
        assert chain not in line, line
        assert not line.startswith(("webull quotes: bars rate limited (HTTP 429)",
                                    "webull quotes: rate limited (HTTP 429)")), line
        assert not nightly.search(line), line


def test_two_failures_are_not_three_and_three_hold_the_lane_for_five_minutes():
    q, market, clock = _quotes(_Market(raises=RuntimeError("boom")))
    assert MARKET_BARS_FAILURE_HOLD_S == 300.0
    for _ in range(MARKET_BARS_FAILURES - 1):
        assert q.market_bars_fetch(PAIR, 10, now=NOW) is None
    assert q.market_bars_breaker_reason() is None
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None
    reason = q.market_bars_breaker_reason()
    assert reason is not None and "3 failures in a row" in reason
    sent = len(market.calls)
    clock.t += 299.0
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None and len(market.calls) == sent
    assert q._breaker_open() is False and q._bar_breaker_open() is False
    assert q._shadow_bars_breaker_open() is False


def test_an_answer_did_not_close_the_lane_after_three_failures():
    q, market, clock = _quotes(_Market(raises=RuntimeError("boom")))
    for _ in range(3):
        q.market_bars_fetch(PAIR, 10, now=NOW)
    clock.t += 301.0
    market.raises = None
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is not None
    assert q.market_bars_breaker_reason() is None and q._market_bars_failures == 0
    # one failure after an answer is the first of a new run, not the fourth of the old one
    market.raises = RuntimeError("boom")
    q.market_bars_fetch(PAIR, 10, now=NOW)
    assert q.market_bars_breaker_reason() is None


# ------------------------------------------------------------------------- the answer
def test_a_missing_group_counted_as_a_transport_failure():
    """The venue answered, and its body names SPY only. QQQ reads ``None`` (with a logged reason);
    the request did not fail, so it is not counted toward the breaker, and SPY keeps its bars."""
    q, _m, _ = _quotes(_Market({"result": [_group(SPY, [500.0, 500.5])]}))
    for _ in range(MARKET_BARS_FAILURES + 2):
        got = q.market_bars_fetch(PAIR, 10, now=NOW)
        assert got is not None and got[SPY] is not None and got[QQQ] is None
    assert q._market_bars_failures == 0 and q.market_bars_breaker_reason() is None


def test_an_unnamed_group_was_read_as_both_symbols():
    """One group with no ``symbol`` of its own would be read by the single-symbol rule as the
    lone group of whichever symbol asked, so SPY's bars would also be QQQ's. In a batch of two a
    group is read only by its own name."""
    q, _m, _ = _quotes(_Market({"result": [_group(None, [500.0, 500.5])]}))
    got = q.market_bars_fetch(PAIR, 10, now=NOW)
    assert got is not None and got[SPY] is None and got[QQQ] is None, got


def test_a_symbol_came_back_in_the_other_symbols_group():
    q, _m, _ = _quotes(_Market({"result": [_group("AAPL", [190.0, 190.5]),
                                           _group(QQQ, [400.0, 400.4])]}))
    got = q.market_bars_fetch(PAIR, 10, now=NOW)
    assert got[SPY] is None
    assert [b.close for b in got[QQQ].series.bars] == [400.0, 400.4]


def test_the_two_groups_came_back_swapped_and_each_kept_its_own_rows():
    q, _m, _ = _quotes(_Market({"result": [_group(QQQ, [400.0, 400.4]),
                                           _group(SPY, [500.0, 500.5, 501.0])]}))
    got = q.market_bars_fetch(PAIR, 10, now=NOW)
    assert [b.close for b in got[SPY].series.bars] == [500.0, 500.5, 501.0]
    assert [b.close for b in got[QQQ].series.bars] == [400.0, 400.4]


def test_a_delay_the_venue_did_not_declare_was_read_as_real_time():
    """Per symbol, and never defaulted to 0: a group with no delay is not a real-time feed."""
    g_spy = _group(SPY, [500.0, 500.5])
    del g_spy["delay_minutes"]
    q, _m, _ = _quotes(_Market({"result": [g_spy, _group(QQQ, [400.0, 400.4], delay=15)]}))
    got = q.market_bars_fetch(PAIR, 10, now=NOW)
    assert got[SPY].delay_minutes is None
    assert got[QQQ].delay_minutes == 15.0


def test_a_group_with_no_regular_session_minute_was_an_unreachable_venue():
    """The venue answered and had nothing usable: ``BarFetch(series=None)``, so the book can say
    "answered with no bars" and tell it from "could not ask"."""
    pre = {"result": [{"symbol": SPY, "delay_minutes": 0,
                       "result": [_row(et(8, 0), 500.0, "PRE")]},
                      {"symbol": QQQ, "delay_minutes": 0,
                       "result": [_row(et(8, 0), 400.0, "PRE")]}]}
    q, _m, _ = _quotes(_Market(pre))
    got = q.market_bars_fetch(PAIR, 10, now=NOW)
    assert got is not None and got[SPY] is not None and got[SPY].series is None
    assert got[QQQ] is not None and got[QQQ].series is None


def test_an_unreadable_body_was_a_transport_failure_or_a_crash():
    class _Resp:
        def json(self):
            raise ValueError("not json")

    q, _m, _ = _quotes(_Market(_Resp()))
    assert q.market_bars_fetch(PAIR, 10, now=NOW) is None      # logged, never raised
    q2, _m2, _ = _quotes(_Market({"result": "junk"}))
    got = q2.market_bars_fetch(PAIR, 10, now=NOW)
    assert got is None or got == {SPY: None, QQQ: None}


def test_a_recorded_etf_batch_answer_was_read_wrongly():
    """The one real ETF batch answer in the repository (the 5 Oct 2026 probe, ``US_ETF``, SPY and
    QQQ in ONE request, declared delay 0, 200 rows each). It holds only pre-market rows, so the
    regular-session reader keeps none of them; each group is still found by its own name, with its
    own declared delay."""
    fixture = json.loads((Path(__file__).parent / "fixtures"
                          / "webull_etf_bars_pre_rth_recorded_2026-10-05.json").read_text())
    assert fixture["category"] == "US_ETF"
    body = fixture["body"]
    assert [g["symbol"] for g in body["result"]] == ["SPY", "QQQ"]
    q, market, _ = _quotes(_Market(body))
    now = dt.datetime(2026, 10, 5, 8, 50, tzinfo=ET)

    got = q.market_bars_fetch(PAIR, 200, now=now)

    assert len(market.calls) == 1
    assert got is not None and got[SPY] is not None and got[QQQ] is not None
    assert got[SPY].delay_minutes == 0.0 and got[QQQ].delay_minutes == 0.0
    assert got[SPY].series is None and got[QQQ].series is None, (
        "a pre-market row was read as a regular minute")

    # the groups are found by name from the very same recorded body
    for sym in PAIR:
        group, rows = wq._bar_group_for_symbol(body, sym)
        assert group is not None and group["symbol"] == sym and len(rows) == 200


# ----------------------------------------------------------------------- the call sites
def _calls(path: Path) -> list[ast.Call]:
    tree = ast.parse(path.read_text())
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in {"get_option_snapshot", "get_snapshot", "list_option_contracts",
                                "get_batch_history_bar"}]


def test_the_market_lane_added_an_order_site():
    """``webull_quotes.py`` makes NINE SDK calls: the eight it made before F16, and the market
    lane's one batched bars request. The ninth names the ETF category and the two lane symbols
    only, and nothing in the module can place or cancel an order."""
    path = Path(wq.__file__)
    calls = _calls(path)
    assert len(calls) == 9, [c.lineno for c in calls]

    src = path.read_text()
    tree = ast.parse(src)
    method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                  and n.name == "market_bars_fetch")
    inside = [c for c in calls if method.lineno <= c.lineno <= (method.end_lineno or 0)]
    assert len(inside) == 1
    args = inside[0].args
    assert isinstance(args[1], ast.Name) and args[1].id == "MARKET_BARS_CATEGORY"
    assert ast.dump(args[0]) == ast.dump(ast.parse("list(MARKET_BARS_SYMBOLS)", mode="eval").body)

    names = ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
             | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})
    assert not names & {"OrderIntent", "place_order", "cancel_order", "TradeClient", "submit"}


def test_the_market_lane_method_names_no_account_or_order_word():
    path = Path(wq.__file__)
    tree = ast.parse(path.read_text())
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        if "market_bars" in fn.name:
            assert not any(w in fn.name for w in ("submit", "place", "cancel", "buy", "sell"))
