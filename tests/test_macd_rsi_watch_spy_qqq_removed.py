"""N13 (20 Nov 2026): SPY and QQQ were removed from the record-only MACD/RSI watcher.

The operator, 19 Nov 2026 11:07 ET: "I don't want that to trade for spy and qqq, right? Add to a
plan, remove it." The watcher keeps TSLA: its pre-market look and its second, record-only profile
(``learned_15m``). The stored SPY and QQQ files stay on disk. Each test is named after the way it
goes wrong; the first fails on the code before N13 (the watcher sent two bars requests a cycle for
SPY and QQQ all session).

*24 Nov 2026 (F16):* the operator's 19 Nov words removed SPY and QQQ from the WATCHER, and the watcher is
unchanged: its modules still hold no SPY, QQQ or US_ETF string and it still sends no request in session.
His approval of 24 Nov 2026 at 03:04:26 ET added a separate record-only market lane
(``tbot.data.market_lane``, ``WebullQuotes.market_bars_fetch``) that the watcher never held; the operator
removed that lane on 25 Nov 2026 (S1: the module, the method and the lane's tests are gone, and
``tests/test_spy_and_qqq_are_gone.py`` pins that no SPY, QQQ or ``US_ETF`` constant stands in the bot's code).
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import math
from pathlib import Path

from macd_rsi_watch_support import MON, FakeQuotes, et, full_session, history, minutes

from tbot.data import watch_bars
from tbot.data.watch_bars import RequestGate, category_for
from tbot.shadow_learning.compute import macd_rsi_watch as mw
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher
from tbot.storage.watch_log import WatchLog

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"


def _px(ts: dt.datetime) -> float:
    return 400.0 + 3.0 * math.sin((ts.hour * 60 + ts.minute) / 60.0)


def _bars():
    """Three sessions of history, a pre-market, and Monday's regular session, for every symbol
    the old watcher knew: a leak of any of them into a request would be served. The real core
    reads them (the learned profile needs its ADX), on a tape that moves."""
    out = history(_px)
    out += minutes(MON, (4, 0), (9, 30), _px)
    out += full_session(MON, _px)
    return out


def _watcher(tmp_path, quotes):
    return MacdRsiWatcher(
        quotes=quotes, data_dir=tmp_path, config={"macd_rsi_watch_enabled": True}, env={},
        gate=RequestGate(tmp_path / "rate"),
        tsla_bars=lambda now: [b for b in _bars() if b.ts + dt.timedelta(minutes=1) <= now])


def test_the_watcher_still_asked_for_spy_and_qqq_bars(tmp_path, caplog):
    """A whole trading day on a fake clock, with SPY, QQQ and TSLA all served by the fake venue.
    Every request is for TSLA, every one is before the open (the pre-market look), none is for an
    ETF, and in session the watcher sends nothing at all. Before N13 it asked for SPY and QQQ every
    cycle (about 780 requests a day)."""
    caplog.set_level(logging.WARNING, logger="tbot.shadow_learning.research.macd_rsi_watcher")
    bars = _bars()
    quotes = FakeQuotes({"SPY": bars, "QQQ": bars, "TSLA": bars})
    watcher = _watcher(tmp_path, quotes)
    open_ = et(MON, 9, 30)
    summaries = []
    now = et(MON, 8, 0, 5)
    while now <= et(MON, 16, 10):
        summaries.append((now, watcher.run_cycle(now)))
        now += dt.timedelta(seconds=60)

    assert quotes.calls, "the pre-market look asked for nothing: TSLA's look was lost"
    assert {c["symbol"] for c in quotes.calls} == {"TSLA"}, \
        "a symbol other than TSLA was asked for"
    assert {c["category"] for c in quotes.calls} == {"US_STOCK"}
    assert all(c["now"] < open_ for c in quotes.calls), "a bars request was sent in session"
    # 08:00 to 09:30 at one request every five minutes, plus the first history request
    assert 16 <= len(quotes.calls) <= 20, len(quotes.calls)
    # the summary of a cycle names TSLA and nobody else, before the open and in session
    for at, summary in summaries:
        if summary["ran"]:
            assert set(summary["symbols"]) <= {"TSLA"}, (at, summary["symbols"])
    assert any(set(s["symbols"]) == {"TSLA"} for at, s in summaries if at >= open_)
    # and nothing failed on the way: TSLA's learned profile ran in session without a request
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], caplog.text
    assert watcher.last_problem is None


def test_the_watcher_wrote_a_spy_or_qqq_file_or_a_bar_file(tmp_path):
    """TSLA's pre-market look is recorded once; nothing is written for SPY or QQQ, and no bar file
    of any symbol is created by the watcher (it keeps no bar book)."""
    bars = _bars()
    quotes = FakeQuotes({"SPY": bars, "QQQ": bars, "TSLA": bars})
    watcher = _watcher(tmp_path, quotes)
    now = et(MON, 8, 0, 5)
    while now <= et(MON, 16, 10):
        watcher.run_cycle(now)
        now += dt.timedelta(seconds=60)
    names = sorted(p.name for p in (tmp_path / "macd_rsi_watch").iterdir())
    assert names and all(n.startswith("TSLA-") for n in names), names
    assert not (tmp_path / "bars").exists(), "the watcher wrote a bar file"
    pre = [r for r in WatchLog(tmp_path).read_day("TSLA", MON) if r["kind"] == "premarket"]
    assert len(pre) == 1 and pre[0]["status"] == "ok"
    assert WatchLog(tmp_path).read_day("SPY", MON) == []
    assert WatchLog(tmp_path).read_day("QQQ", MON) == []


def test_the_watched_symbols_were_still_three(tmp_path):
    assert mw.WATCHED_SYMBOLS == ("TSLA",)
    assert mw.SHADOW_SYMBOLS == ()
    assert watch_bars.SYMBOL_CATEGORY == {"TSLA": "US_STOCK"}
    assert category_for("TSLA") == "US_STOCK"
    for gone in ("SPY", "QQQ", "spy", " QQQ ", "AAPL", "", None):
        assert category_for(gone) is None, gone


def test_the_removed_symbols_were_spelled_in_the_watchers_request_path():
    """The two files that build a request name no ETF: a quoted SPY or QQQ in either would be a
    path that can ask for one. (``macd_rsi_watch.SYMBOL_DIAL_KEYS`` keeps the twelve inert dial
    keys of the two symbols on purpose, carried: those are settings, not requests.)"""
    for module in ("shadow_learning/research/macd_rsi_watcher.py", "data/watch_bars.py"):
        tree = ast.parse((SRC / module).read_text())
        strings = {n.value for n in ast.walk(tree)
                   if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        spelled = {x for x in strings if x.strip().upper() in {"SPY", "QQQ", "US_ETF"}}
        assert not spelled, (module, spelled)
    assert not hasattr(watch_bars, "build_book"), "the per-symbol bar book builder is back"
    assert not hasattr(watch_bars, "ShadowBarReader")


def test_the_premarket_cycle_row_lost_the_chain_room(tmp_path):
    """The session cycle row used to say how much of the TSLA chain's request window was free when
    the watcher asked (``RequestGate.chain_room``, its only caller). That row went with the session
    path; the pre-market row carries it now, so a skipped look can be read against the window."""
    bars = _bars()
    watcher = _watcher(tmp_path, FakeQuotes({"TSLA": bars}))
    watcher.run_cycle(et(MON, 8, 30, 10))
    rows = [r for r in WatchLog(tmp_path).read_day("TSLA", MON) if r["kind"] == "cycle"]
    assert rows and rows[0]["phase"] == "premarket" and isinstance(rows[0]["chain_room"], int)
