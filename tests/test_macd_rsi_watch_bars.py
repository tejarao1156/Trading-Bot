"""The watcher's bars lane: SPY and QQQ bars on the TSLA bars path, without touching TSLA.

Every test is named after the way it goes wrong, and each was mutation-proven: reinstate the defect
and the named test fails (the mutants are listed in ``docs/macd-rsi-pages.md``).

The mistakes: a SPY bar written into the TSLA bar file (the two would then interleave in one
series); the watcher taking request-window room the TSLA chain needs; a 429 on a symbol nobody trades
opening the breaker the TSLA bars and the exits read through; the ETF category not being sent.
"""
from __future__ import annotations

import datetime as dt
import json

from macd_rsi_watch_support import MON, PREV, FakeQuotes, et, full_session, minutes

from tbot.data.watch_bars import (
    MIN_OPTION_ROOM,
    OWN_CAP_PER_60S,
    RequestGate,
    ShadowBarReader,
    build_book,
    category_for,
    source_for,
)
from tbot.data.webull_bars import WebullBarBook
from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S, _RollingRequestLimiter
from tbot.data.webull_quotes import WebullQuotes
from tbot.market_calendar import ET
from tbot.storage.bar_book import BarBook

_NOW = dt.datetime.now(dt.UTC).replace(microsecond=0) + dt.timedelta(hours=6)


# --------------------------------------------------------------- the venue reader fakes
class _RateLimited(Exception):
    http_status = 429


def _row(ts: dt.datetime, close: float, session: str = "RTH") -> dict:
    return {"timestamp": int(ts.timestamp() * 1000), "open": close, "high": close, "low": close,
            "close": close, "volume": 100.0, "trading_session": session}


class _Market:
    """Stands in for the SDK market client. SPY is rate limited; TSLA answers."""

    def __init__(self, spy_status: int | None = 429) -> None:
        self.calls: list[tuple] = []
        self.spy_status = spy_status

    def get_batch_history_bar(self, symbols, category, timespan, count="200",
                              real_time_required=None, trading_sessions=None,
                              start_time=None, end_time=None):
        self.calls.append((tuple(symbols), category, trading_sessions))
        if symbols == ["SPY"] and self.spy_status == 429:
            raise _RateLimited("too many requests")
        return [_row(_NOW - dt.timedelta(seconds=90), 300.0)]

    def get_history_bar(self, *a, **k):  # pragma: no cover - guard
        raise AssertionError("the single-symbol bar path must never be asked")


def _quotes(market: _Market | None = None) -> tuple[WebullQuotes, _Market]:
    q = WebullQuotes(app_key="k", app_secret="s")
    m = market or _Market()
    q._market_api = m
    return q, m


# ------------------------------------------------------------------------------- breaker
def test_a_watcher_429_opened_the_tsla_breaker():
    """A single HTTP 429 on a SPY request must open the watcher lane's own breaker and nothing
    else. The TSLA bars (the exits and the MACD/RSI rule read them) and the option chain keep
    working. Reinstate the defect -- count the watcher's failure on the TSLA bars breaker -- and
    TSLA is blind for 900 s because of a symbol nobody trades."""
    q, market = _quotes()

    assert q.shadow_bars_fetch("SPY", 200, now=_NOW, category="US_ETF") is None
    assert q.shadow_bars_breaker_reason() is not None, "the lane's own breaker did not open"
    assert "429" in q.shadow_bars_breaker_reason()

    assert q._bar_breaker_open() is False, "a watcher 429 opened the TSLA bars breaker"
    assert q.bar_breaker_reason() is None
    assert q._breaker_open() is False, "a watcher 429 opened the chain's shared breaker"
    tsla = q.stock_bars_fetch("TSLA", 200, now=_NOW)
    assert tsla is not None and tsla.series is not None, "TSLA's bars stopped working"

    before = len(market.calls)
    assert q.shadow_bars_fetch("QQQ", 200, now=_NOW, category="US_ETF") is None
    assert len(market.calls) == before, "the shut lane still sent a request"


def test_the_watcher_lane_closes_when_it_is_answered_again():
    q, _market = _quotes(_Market(spy_status=None))
    q._shadow_bars_failures = 2
    got = q.shadow_bars_fetch("SPY", 200, now=_NOW, category="US_ETF")
    assert got is not None
    assert q._shadow_bars_failures == 0 and q.shadow_bars_breaker_reason() is None


def test_three_watcher_failures_in_a_row_shut_only_the_watcher_lane():
    class _Boom:
        def get_batch_history_bar(self, *a, **k):
            raise RuntimeError("boom")

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = _Boom()
    for _ in range(2):
        assert q.shadow_bars_fetch("SPY", 5, now=_NOW, category="US_ETF") is None
        assert q.shadow_bars_breaker_reason() is None        # two are not three
    assert q.shadow_bars_fetch("SPY", 5, now=_NOW, category="US_ETF") is None
    assert q.shadow_bars_breaker_reason() is not None
    assert q._bar_breaker_open() is False and q._breaker_open() is False


# --------------------------------------------------------------------------- the category
def test_a_spy_bar_request_asked_the_stock_category():
    """SPY and QQQ are ETFs: the venue category is US_ETF (the 5 Oct probe answered 200 with
    delay 0 on it). Asking US_STOCK would have been an unmeasured request."""
    q, market = _quotes(_Market(spy_status=None))
    q.shadow_bars_fetch("SPY", 200, now=_NOW, category="US_ETF")
    q.shadow_bars_fetch("TSLA", 200, now=_NOW, category="US_STOCK")
    assert [c[1] for c in market.calls] == ["US_ETF", "US_STOCK"]
    assert category_for("SPY") == "US_ETF" and category_for("QQQ") == "US_ETF"
    assert category_for("TSLA") == "US_STOCK" and category_for("AAPL") is None
    reader = ShadowBarReader(q, "US_ETF")
    reader.stock_bars_fetch("QQQ", 10, now=_NOW)
    assert market.calls[-1][1] == "US_ETF"


def test_a_category_or_session_the_lane_does_not_know_was_asked():
    q, market = _quotes(_Market(spy_status=None))
    assert q.shadow_bars_fetch("SPY", 5, now=_NOW, category="OPTION") is None
    assert q.shadow_bars_fetch("SPY", 5, now=_NOW, category="US_ETF", sessions="POST") is None
    assert q.shadow_bars_fetch("", 5, now=_NOW, category="US_ETF") is None
    assert market.calls == []


def test_the_watcher_lane_sent_a_session_field_for_the_plain_request():
    """``RTH`` is exactly the request the TSLA book sends (no ``trading_sessions``); only the
    pre-market look adds it."""
    q, market = _quotes(_Market(spy_status=None))
    q.shadow_bars_fetch("SPY", 5, now=_NOW, category="US_ETF")
    q.shadow_bars_fetch("SPY", 5, now=_NOW, category="US_ETF", sessions="PRE,RTH")
    assert [c[2] for c in market.calls] == [None, "PRE,RTH"]


def test_a_pre_market_row_was_kept_or_dropped_by_its_tag_and_the_clock():
    """With ``PRE,RTH`` a PRE row before the bell is kept; a PRE row stamped after the bell (the
    clock contradicts the tag), an after-hours row and an RTH-only request's PRE row are dropped."""
    pre = et(MON, 8, 5)
    late_pre = et(MON, 10, 0)
    post = et(MON, 17, 0)
    now = et(MON, 18, 0).astimezone(dt.UTC)
    rows = [_row(pre, 1.0, "PRE"), _row(late_pre, 2.0, "PRE"), _row(post, 3.0, "POST"),
            _row(et(MON, 11, 0), 4.0, "RTH")]

    class _M:
        def get_batch_history_bar(self, *a, **k):
            return rows

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = _M()
    both = q.shadow_bars_fetch("SPY", 50, now=now, category="US_ETF", sessions="PRE,RTH")
    assert sorted(b.close for b in both.series.bars) == [1.0, 4.0]
    plain = q.shadow_bars_fetch("SPY", 50, now=now, category="US_ETF")
    assert [b.close for b in plain.series.bars] == [4.0]


# ----------------------------------------------------------------------------- the bar files
def _drive(book: WebullBarBook, quotes: FakeQuotes, start: dt.datetime, n: int) -> None:
    for i in range(n):
        book.refresh(start + dt.timedelta(seconds=60 * i))


def test_a_spy_bar_was_written_into_the_tsla_bar_file(tmp_path):
    """TSLA's bars are in ``bars/webull-<date>.jsonl``. SPY's must be in
    ``bars/webull-SPY-<date>.jsonl`` and never in TSLA's: one file, one symbol, one source."""
    day = MON
    px = {"TSLA": lambda ts: 440.0 + (ts.minute % 7) * 0.1,
          "SPY": lambda ts: 770.0 + (ts.minute % 5) * 0.2}
    bars = {s: minutes(day, (9, 30), (10, 30), f) for s, f in px.items()}
    quotes = FakeQuotes(bars)
    recorder = BarBook(tmp_path)

    tsla = WebullBarBook(ShadowBarReader(quotes, "US_STOCK"), symbol="TSLA", recorder=recorder,
                         source="webull")
    spy = build_book("SPY", quotes, tmp_path, recorder=recorder)
    assert spy is not None and spy.source == source_for("SPY") == "webull-SPY"
    start = et(day, 10, 5, 10)
    _drive(tsla, quotes, start, 8)
    _drive(spy, quotes, start, 8)

    tsla_file = tmp_path / "bars" / f"webull-{day.isoformat()}.jsonl"
    spy_file = tmp_path / "bars" / f"webull-SPY-{day.isoformat()}.jsonl"
    assert tsla_file.exists() and spy_file.exists()
    symbols_in_tsla = {json.loads(line).get("symbol")
                       for line in tsla_file.read_text().splitlines() if line.strip()}
    symbols_in_spy = {json.loads(line).get("symbol")
                      for line in spy_file.read_text().splitlines() if line.strip()}
    assert symbols_in_tsla - {None} == {"TSLA"}, symbols_in_tsla
    assert "SPY" not in symbols_in_tsla, "a SPY bar was written into the TSLA bar file"
    assert symbols_in_spy - {None} == {"SPY"}, symbols_in_spy
    # and the TSLA book's own series holds TSLA prices only
    served = tsla.series("1m", start + dt.timedelta(minutes=8)).bars.bars
    assert served and all(b.close < 500 for b in served)


def test_the_tsla_serve_reader_read_a_spy_bar_file(tmp_path):
    """The dashboard's TSLA bars panel globs ``webull-????-??-??.jsonl``; a SPY or QQQ file must
    not match, or the TSLA panel would show a SPY serve line as TSLA's."""
    from tbot.web.api import _read_bars_serve

    root = tmp_path / "bars"
    root.mkdir()
    line = {"kind": "serve", "source": "webull-SPY", "cycle_at": et(MON, 10, 0).isoformat(),
            "intervals": {"1m": {}}, "request": {"answered": True}}
    (root / f"webull-SPY-{MON.isoformat()}.jsonl").write_text(json.dumps(line) + "\n")
    (root / f"webull-QQQ-{MON.isoformat()}.jsonl").write_text(json.dumps(line) + "\n")
    assert _read_bars_serve(str(tmp_path)) is None


def test_the_history_count_is_the_readers_maximum():
    from tbot.data.watch_bars import HISTORY_COUNT
    from tbot.data.webull_quotes import BAR_COUNT_MAX

    assert HISTORY_COUNT == BAR_COUNT_MAX == 1200


def test_a_book_for_a_symbol_nobody_watches_was_built():
    assert build_book("AAPL", FakeQuotes({}), "/nonexistent") is None
    assert build_book("SPY", None, "/nonexistent") is None


# -------------------------------------------------------------------------- the request gate
def _fill_chain_ledger(ledger, now, n):
    chain = _RollingRequestLimiter(SNAPSHOT_REQUESTS_PER_60S, ledger / "option_snapshot.json")
    for i in range(n):
        chain.record(now - dt.timedelta(seconds=i % 20))


def test_the_watcher_took_the_request_window_from_the_tsla_chain(tmp_path):
    """The chain's window is the chain's. The gate (a) asks only when the shared option-snapshot
    window shows room (a held lot's watch uses up to 12), (b) never writes a send into the chain's
    ledger, and (c) yields to a chain or TSLA-bars breaker. Reinstate either defect -- record the
    watcher's sends in the chain's ledger, or drop the room test -- and this fails.

    The numbers below are the window less what the chain used, so they hold at any cap (the
    cap is 240 since 17 Nov 2026; the text from here is the 60-cap record).

    FINDING, flagged in the report, not fixed here: the worst case this test used to force at
    cap=48 -- the chain's own measured maximum (33) plus a single held lot's watch at its own
    ceiling (12), 45 total, leaving 48 - 45 = 3 -- no longer drops the window below
    MIN_OPTION_ROOM under the raised cap (60 - 45 = 15 >= 12): a single held lot's watch, at its
    documented worst case, can no longer by itself force the bars watcher to yield. The gate's own
    arithmetic is still proven correct below, against a window actually exhausted past the floor.
    """
    ledger = tmp_path / "rate"
    now = et(MON, 10, 0, 30)
    _fill_chain_ledger(ledger, now, SNAPSHOT_REQUESTS_PER_60S - 27)   # 27 left (33 of 60 at cap 60)
    gate = RequestGate(ledger)

    assert gate.check(now) is None
    assert gate.chain_room(now) == 27 >= MIN_OPTION_ROOM

    for _ in range(OWN_CAP_PER_60S - 1):
        gate.sent(now)
    fresh = _RollingRequestLimiter(SNAPSHOT_REQUESTS_PER_60S, ledger / "option_snapshot.json")
    assert fresh.remaining(now) == 27, "the watcher's sends were counted in the chain's window"

    # A held lot's watch alone (12 more, its own ceiling) leaves 15, not 3: under the raised cap
    # this realistic single-watch worst case no longer forces a yield (see the FINDING above).
    _fill_chain_ledger(ledger, now, 12)
    gate2 = RequestGate(ledger)
    assert gate2.chain_room(now) == 15 >= MIN_OPTION_ROOM
    assert gate2.check(now) is None, "a single held lot's watch no longer exhausts the window"

    # Enough load to actually exhaust the window past the floor still makes the gate yield: the
    # window less 11 used (49 of 60 at cap 60, 229 of 240 at cap 240), 11 free, under
    # MIN_OPTION_ROOM (12).
    _fill_chain_ledger(ledger, now, 4)
    reason = RequestGate(ledger).check(now)
    assert reason is not None and "TSLA chain's request window" in reason


def test_the_watcher_asked_while_the_tsla_chain_or_bars_were_held(tmp_path):
    ledger = tmp_path / "rate"
    now = et(MON, 10, 0, 30)
    assert RequestGate(ledger, chain_hold=lambda: "breaker open until 10:05").check(now) \
        .startswith("the TSLA chain is held")
    assert RequestGate(ledger, tsla_bars_hold=lambda: "429").check(now) \
        .startswith("the TSLA bars reader is held")

    def boom():
        raise RuntimeError("cannot read")

    # a state that cannot be read is not a licence to ask
    assert RequestGate(ledger, chain_hold=boom).check(now) is not None
    assert RequestGate(ledger).check(now) is None


def test_the_watcher_asked_past_its_own_window(tmp_path):
    ledger = tmp_path / "rate"
    now = et(MON, 10, 0, 30)
    gate = RequestGate(ledger)
    for _ in range(OWN_CAP_PER_60S):
        assert gate.check(now) is None
        gate.sent(now)
    assert "own request window" in gate.check(now)
    later = now + dt.timedelta(seconds=61)
    assert gate.check(later) is None


def test_a_gate_asked_with_a_naive_clock(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        RequestGate(tmp_path).check(dt.datetime(2026, 10, 19, 10, 0))


def test_the_request_budget_is_one_per_symbol_per_cycle(tmp_path):
    """Measured over a whole session of 60-second cycles: no cycle sends more than one bars
    request per symbol, and a repeated cycle clock sends none."""
    from macd_rsi_watch_support import FakeCore

    from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher

    bars = {s: full_session(MON, lambda ts: 500.0 + (ts.minute % 3) * 0.05) for s in ("SPY", "QQQ")}
    for s in bars:                                   # one earlier session is enough here
        bars[s] = full_session(PREV[-1], lambda ts: 500.0) + bars[s]
    quotes = FakeQuotes(bars)
    watcher = MacdRsiWatcher(quotes=quotes, data_dir=tmp_path,
                             config={"macd_rsi_watch_enabled": True}, env={},
                             gate=RequestGate(tmp_path / "rate"), core_module=FakeCore())
    per_cycle: list[int] = []
    now = et(MON, 9, 31, 10)
    cycles = 0
    while now < et(MON, 10, 46):
        before = len(quotes.calls)
        watcher.run_cycle(now)
        watcher.run_cycle(now)                      # the same clock again asks nothing
        asked = quotes.calls[before:]
        assert len([c for c in asked if c["symbol"] == "SPY"]) <= 1
        assert len([c for c in asked if c["symbol"] == "QQQ"]) <= 1
        assert {c["symbol"] for c in asked} <= {"SPY", "QQQ"}
        per_cycle.append(len(asked))
        now += dt.timedelta(seconds=60)
        cycles += 1
    assert max(per_cycle) <= 2 and sum(per_cycle) <= 2 * cycles
    assert sum(per_cycle) >= cycles, "the watcher asked less than once a cycle: it is not live"
    assert {c["category"] for c in quotes.calls} == {"US_ETF"}


# ------------------------------------------------------------- a REAL recorded venue answer
def test_a_recorded_venue_answer_with_pre_market_rows_was_read_wrongly():
    """The one real answer in the repository for SPY and QQQ with ``trading_sessions`` set to
    ``PRE,RTH`` (the 5 Oct read-only probe, 08:46 ET, category ``US_ETF``, count 200). At that
    hour the last 200 minutes are ALL pre-market rows, newest first: the answer holds no regular
    session minute at all, which is why the pre-market look asks for the regular history in a
    request of its own. Parsed, every row keeps its own stamp, the pre-market rows come back oldest
    first, the declared delay is 0, and the plain (RTH) path reads none of them."""
    from pathlib import Path

    fixture = json.loads((Path(__file__).parent / "fixtures"
                          / "webull_etf_bars_pre_rth_recorded_2026-10-05.json").read_text())
    body = fixture["body"]["result"]
    assert [g["symbol"] for g in body] == ["SPY", "QQQ"] and fixture["category"] == "US_ETF"
    now = et(dt.date(2026, 10, 5), 8, 50)                   # five minutes after the answer

    class Market:
        def get_batch_history_bar(self, symbols, category, timespan, count="200",
                                  real_time_required=None, trading_sessions=None,
                                  start_time=None, end_time=None):
            assert category == "US_ETF" and trading_sessions in (None, "PRE,RTH")
            return {"result": [g for g in body if g["symbol"] in symbols]}

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = Market()
    got = q.shadow_bars_fetch("SPY", 200, now=now, category="US_ETF", sessions="PRE,RTH")
    assert got is not None and got.delay_minutes == 0.0 and got.series is not None
    rows = next(g for g in body if g["symbol"] == "SPY")["result"]
    bars = got.series.bars
    assert len(bars) == len(rows) == 200
    assert [b.ts for b in bars] == sorted(b.ts for b in bars), "the bars are not oldest first"
    open_day = et(dt.date(2026, 10, 5), 9, 30)
    assert all(b.ts < open_day for b in bars), "a pre-market row was read as a regular minute"
    by_et = {r["time_et"]: r for r in rows}
    for b in bars[:5] + bars[-5:]:
        row = by_et[b.ts.astimezone(ET).isoformat()]
        assert b.close == float(row["close"]) and b.open == float(row["open"])
    plain = q.shadow_bars_fetch("SPY", 200, now=now, category="US_ETF")
    assert plain is not None and plain.series is None, "the RTH path read pre-market rows"
    # the other symbol in the same answer is not SPY's
    qqq = q.shadow_bars_fetch("QQQ", 200, now=now, category="US_ETF", sessions="PRE,RTH")
    assert qqq.series.bars[-1].close != bars[-1].close
    # and the pre-market look over the real rows: nothing from a previous session was served, so it
    # says so rather than inventing indicators, and it summarises the real pre-market minutes
    from macd_rsi_watch_support import FakeCore, FProfile

    from tbot.shadow_learning.compute import macd_rsi_watch as mw

    look = mw.premarket_analysis("SPY", bars, FProfile("SPY"), now, core_module=FakeCore())
    assert look["status"] == "no-history" and look["indicators"] is None
    pm = look["premarket"]
    assert pm["served"] is True and pm["n"] == 200 and pm["last_close"] == bars[-1].close
    assert pm["high"] >= pm["last_close"] >= pm["low"] and pm["volume"] > 0
