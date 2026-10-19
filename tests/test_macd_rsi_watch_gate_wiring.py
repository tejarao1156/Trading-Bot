"""The watcher's request gate, tested where it is USED (the watcher and the application).

The mistake (independent verifier of MACD-RSI-PAGES, 19 Oct 2026, mutants M28, M29 and M30):
the two tests named for "the watcher yields to the chain" tested ``RequestGate`` alone. The
watcher could ignore the gate, never count its own sends, or be built with no link to the
chain's hold, and every test still passed -- built, tested, and not proven to be called.
These three tests drive the real watcher and the application's own builder.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from macd_rsi_watch_support import MON, PREV, FakeCore, FakeQuotes, et, full_session

import tbot.app as app
from tbot.data.watch_bars import RequestGate
from tbot.data.webull_chain import WebullChainBuilder
from tbot.data.webull_quotes import WebullQuotes
from tbot.research.macd_rsi_watcher import MacdRsiWatcher


def _watcher(tmp_path, gate):
    bars = {s: full_session(PREV[-1], lambda ts: 500.0) + full_session(MON, lambda ts: 500.0)
            for s in ("SPY", "QQQ")}
    quotes = FakeQuotes(bars)
    watcher = MacdRsiWatcher(quotes=quotes, data_dir=tmp_path,
                             config={"macd_rsi_watch_enabled": True}, env={}, gate=gate,
                             core_module=FakeCore())
    return watcher, quotes


def test_the_watcher_asked_while_the_tsla_chain_was_held(tmp_path):
    """While the chain is held the watcher sends nothing and says why; released, it asks."""
    hold = {"why": "breaker open (600s)"}
    watcher, quotes = _watcher(tmp_path, RequestGate(tmp_path / "rate",
                                                     chain_hold=lambda: hold["why"]))
    now = et(MON, 10, 5, 10)
    out = watcher.run_cycle(now)
    assert quotes.calls == []
    assert "TSLA chain is held" in out["symbols"]["SPY"]["skipped"]
    hold["why"] = None
    watcher.run_cycle(now + dt.timedelta(seconds=60))
    assert {c["symbol"] for c in quotes.calls} == {"SPY", "QQQ"}


def test_the_watcher_never_counted_its_sends_so_its_own_cap_never_bound(tmp_path):
    """With an own cap of 2 a minute, six cycles in six seconds send 2; a minute later, 2 more."""
    watcher, quotes = _watcher(tmp_path, RequestGate(tmp_path / "rate", own_cap=2))
    now = et(MON, 10, 5, 10)
    for i in range(6):
        watcher.run_cycle(now + dt.timedelta(seconds=i))
    assert len(quotes.calls) == 2
    watcher.run_cycle(now + dt.timedelta(seconds=75))
    assert len(quotes.calls) == 4


def test_the_application_did_not_wire_the_chains_hold_into_the_watchers_gate(tmp_path):
    """The application's own builder hands the real chain builder's hold to the gate."""
    q = WebullQuotes(app_key="SENTINEL-KEY-00000000", app_secret="SENTINEL-SECRET-00000000")
    builder = WebullChainBuilder(q, str(tmp_path / "data"), underlying="TSLA",
                                 rate_ledger_dir=tmp_path / "rate")
    stage = SimpleNamespace(mode="on", trading_series=lambda *a, **k: None)
    watcher = app._build_macd_rsi_watcher({"macd_rsi_watch_enabled": True,
                                           "data_dir": str(tmp_path / "data")},
                                          q, builder, stage, read_only=False, env={})
    now = et(MON, 10, 5)
    assert watcher._gate.check(now) is None
    q._open_until = q._clock() + 600
    assert "TSLA chain is held" in (watcher._gate.check(now) or "")
