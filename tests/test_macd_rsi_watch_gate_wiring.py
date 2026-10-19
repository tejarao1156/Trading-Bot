"""The watcher's request gate, tested where it is USED (the watcher and the application).

The mistake (independent verifier of MACD-RSI-PAGES, 19 Oct 2026, mutants M28, M29 and M30):
the two tests named for "the watcher yields to the chain" tested ``RequestGate`` alone. The
watcher could ignore the gate, never count its own sends, or be built with no link to the
chain's hold, and every test still passed -- built, tested, and not proven to be called.
These three tests drive the real watcher and the application's own builder.
"""
from __future__ import annotations

import datetime as dt
import json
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


# --------------------------------------------------------------------------------------------
# WATCH-GATE-CLOCK (live, Mon 19 Oct 2026): the gate judged the chain's window at the cycle START.
CHAIN_WRITER = "chain-writer"


def _chain_ledger(rate_dir, stamps):
    rate_dir.mkdir(parents=True, exist_ok=True)
    (rate_dir / "option_snapshot.json").write_text(json.dumps([[s, CHAIN_WRITER] for s in stamps]))


def _two_scans(cycle, *, current=30):
    """The live shape: one chain scan a minute, about 15 to 22 s into each cycle, every send
    stamped by the wall clock. ``previous`` is last cycle's scan, ``current`` this cycle's."""
    c = cycle.timestamp()
    return ([c - 45 + i * 0.25 for i in range(30)]
            + [c + 15 + i * 0.25 for i in range(current)])


def test_the_watcher_judged_the_chains_window_at_the_cycle_start_and_never_asked_in_session(
        tmp_path):
    """The mistake, live on 19 Oct 2026: 55 of 56 session cycles said "0 of 48 free" while the
    chain used 24 to 31 requests a minute. The watcher runs after the tick but judged the window
    at the cycle's START clock, so this cycle's scan (stamped 15 to 22 s later) counted as
    'future' inside the limiter's skew allowance and last cycle's scan still counted as 'past':
    30 + 30 = 60 > 48. Judged at the wall clock after the scan (cycle + 25 s), the window holds
    only this scan: 48 - 30 = 18 free, at least the 12 the watcher needs, so it asks."""
    cycle = et(MON, 10, 26, 0)
    _chain_ledger(tmp_path / "rate", _two_scans(cycle))
    wall = cycle + dt.timedelta(seconds=25)
    gate = RequestGate(tmp_path / "rate", clock=lambda: wall)
    watcher, quotes = _watcher(tmp_path, gate)
    watcher.run_cycle(cycle)
    assert {c["symbol"] for c in quotes.calls} == {"SPY", "QQQ"}
    assert gate.chain_room(cycle) == 18


def test_a_chain_that_really_used_its_window_still_made_the_watcher_yield(tmp_path):
    """The wall clock is not a licence: a scan of 40 leaves 8 free, under the 12 needed."""
    cycle = et(MON, 10, 26, 0)
    _chain_ledger(tmp_path / "rate", _two_scans(cycle, current=40))
    gate = RequestGate(tmp_path / "rate", clock=lambda: cycle + dt.timedelta(seconds=30))
    watcher, quotes = _watcher(tmp_path, gate)
    out = watcher.run_cycle(cycle)
    assert quotes.calls == []
    assert "8 of 48 free" in out["symbols"]["SPY"]["skipped"]


def test_a_gate_clock_that_failed_was_not_a_licence_to_ask(tmp_path):
    """A clock that raises, returns a naive time or runs BEHIND the caller is not used: the
    caller's instant is, which can only count more of the chain's sends, never fewer. The chain
    here is busy (this cycle's scan is 40): a clock 130 s BEHIND would judge a window that ends
    before that scan and see 18 free, so it must not be used."""
    cycle = et(MON, 10, 26, 0)
    _chain_ledger(tmp_path / "rate", _two_scans(cycle, current=40))

    def boom():
        raise RuntimeError("no clock")

    naive = (cycle + dt.timedelta(seconds=25)).replace(tzinfo=None)
    for clock in (boom, lambda: naive, lambda: cycle - dt.timedelta(seconds=130)):
        gate = RequestGate(tmp_path / "rate", clock=clock)
        assert gate.chain_room(cycle) == 0
        assert "0 of 48 free" in (gate.check(cycle) or "")


def test_the_application_gave_the_watchers_gate_no_wall_clock(tmp_path):
    """The application's own builder hands the gate the wall clock (UTC, aware)."""
    q = WebullQuotes(app_key="SENTINEL-KEY-00000000", app_secret="SENTINEL-SECRET-00000000")
    builder = WebullChainBuilder(q, str(tmp_path / "data"), underlying="TSLA",
                                 rate_ledger_dir=tmp_path / "rate")
    stage = SimpleNamespace(mode="on", trading_series=lambda *a, **k: None)
    watcher = app._build_macd_rsi_watcher({"macd_rsi_watch_enabled": True,
                                           "data_dir": str(tmp_path / "data")},
                                          q, builder, stage, read_only=False, env={})
    clock = watcher._gate._clock
    assert clock is not None
    wall = clock()
    assert wall.tzinfo is not None
    assert abs((wall - dt.datetime.now(dt.UTC)).total_seconds()) < 5


def test_the_watcher_stamped_its_own_sends_with_the_cycle_start_not_the_send_time(tmp_path):
    """Its own ledger is read by every other process on the key: a send is stamped when it is
    sent (the wall clock), not at the cycle's start 25 s earlier."""
    cycle = et(MON, 10, 26, 0)
    wall = cycle + dt.timedelta(seconds=25)
    gate = RequestGate(tmp_path / "rate", clock=lambda: wall)
    gate.sent(cycle)
    stamps = [e[0] for e in json.loads((tmp_path / "rate" / "shadow_bars.json").read_text())]
    assert stamps == [wall.timestamp()]
