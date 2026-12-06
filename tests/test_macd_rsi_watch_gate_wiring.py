"""The watcher's request gate, tested where it is USED (the watcher and the application).

The mistake (independent verifier of MACD-RSI-PAGES, 19 Oct 2026, mutants M28, M29 and M30):
the two tests named for "the watcher yields to the chain" tested ``RequestGate`` alone. The
watcher could ignore the gate, never count its own sends, or be built with no link to the
chain's hold, and every test still passed -- built, tested, and not proven to be called.
These three tests drive the real watcher and the application's own builder.

N13 (20 Nov 2026) moved the cycles below from the session to the PRE-MARKET and the symbols from
SPY and QQQ to TSLA: the watcher sends no request in session any more, and TSLA's pre-market look is
the one request it still sends, through the same gate.
"""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

from macd_rsi_watch_support import MON, PREV, FakeCore, FakeQuotes, et, full_session

import tbot.app as app
from tbot.data.watch_bars import RequestGate
from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S, WebullChainBuilder
from tbot.data.webull_quotes import WebullQuotes
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher


def _watcher(tmp_path, gate):
    bars = {"TSLA": full_session(PREV[-1], lambda ts: 500.0) + full_session(MON, lambda ts: 500.0)}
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
    now = et(MON, 8, 30, 10)
    out = watcher.run_cycle(now)
    assert quotes.calls == []
    assert "TSLA chain is held" in out["symbols"]["TSLA"]["skipped"]
    hold["why"] = None
    watcher.run_cycle(now + dt.timedelta(seconds=60))
    assert {c["symbol"] for c in quotes.calls} == {"TSLA"}


def test_the_watcher_never_counted_its_sends_so_its_own_cap_never_bound(tmp_path):
    """With an own cap of 1 a minute, the watcher's one pre-market request is counted in its own
    ledger, so the gate then says the window is spent; a minute later it asks again. (With one
    symbol the watcher cannot send two in a cycle, so the cap is shown binding on the gate it
    counted into.)"""
    gate = RequestGate(tmp_path / "rate", own_cap=1)
    watcher, quotes = _watcher(tmp_path, gate)
    now = et(MON, 8, 30, 10)
    assert gate.check(now) is None
    watcher.run_cycle(now)
    assert len(quotes.calls) == 1
    stamps = json.loads((tmp_path / "rate" / "shadow_bars.json").read_text())
    assert len(stamps) == 1, "the watcher did not count its send in its own ledger"
    assert gate.check(now + dt.timedelta(seconds=20)) == "the watcher's own request window is spent"
    watcher.run_cycle(now + dt.timedelta(seconds=75))
    assert len(quotes.calls) == 2


def test_the_application_did_not_wire_the_chains_hold_into_the_watchers_gate(tmp_path):
    """The application's own builder hands the real chain builder's hold to the gate."""
    q = WebullQuotes(app_key="SENTINEL-KEY-00000000", app_secret="SENTINEL-SECRET-00000000")
    builder = WebullChainBuilder(q, str(tmp_path / "data"), underlying="TSLA",
                                 rate_ledger_dir=tmp_path / "rate")
    stage = SimpleNamespace(mode="on", trading_series=lambda *a, **k: None)
    watcher = app._build_macd_rsi_watcher({"macd_rsi_watch_enabled": True,
                                           "data_dir": str(tmp_path / "data")},
                                          q, builder, stage, read_only=False, env={})
    now = et(MON, 8, 30)
    assert watcher._gate.check(now) is None
    q._open_until = q._clock() + 600
    assert "TSLA chain is held" in (watcher._gate.check(now) or "")


# --------------------------------------------------------------------------------------------
# WATCH-GATE-CLOCK (live, Mon 19 Oct 2026): the gate judged the chain's window at the cycle START.
CHAIN_WRITER = "chain-writer"


def _chain_ledger(rate_dir, stamps):
    rate_dir.mkdir(parents=True, exist_ok=True)
    (rate_dir / "option_snapshot.json").write_text(json.dumps([[s, CHAIN_WRITER] for s in stamps]))


CAP = SNAPSHOT_REQUESTS_PER_60S
"""The window the models below are sized to: the SHIPPED cap (240 since 17 Nov 2026, 60 before).
The scans are scaled with it (half the window for the previous scan, so two scans at the cycle
start count the whole window, as the 30 + 30 of 60 did), and what each test checks is unchanged."""
PREVIOUS_SCAN = CAP // 2


def _two_scans(cycle, *, current=PREVIOUS_SCAN, previous=PREVIOUS_SCAN):
    """A model, not a measurement: one chain scan a minute, ``previous`` and ``current`` sends
    packed into 7.5 s, stamped after the cycle start. The first ``previous`` stamps are last
    cycle's scan, the rest this cycle's. (The live stamps are the cycle start plus the seconds
    inside the scan, 0 to about 9 s, and about 1.2 to 1.6 s behind the wall clock: independent
    verifier, 19 Oct 2026. At the cap of 60 the model sent 30 sends 0.25 s apart; the same 7.5 s
    holds at any cap.)"""
    c = cycle.timestamp()
    return ([c - 45 + i * 7.5 / previous for i in range(previous)]
            + [c + 15 + i * 7.5 / current for i in range(current)])


def test_the_watcher_judged_the_chains_window_at_the_cycle_start_and_never_asked_in_session(
        tmp_path):
    # (the name is the mistake as found on 19 Oct 2026, in session; since N13 the one request the
    # watcher sends is TSLA's pre-market look, so the cycle below is at 08:26)
    """The mistake, live on 19 Oct 2026: 55 of 56 session cycles said "0 of 48 free" while the
    chain used 24 to 31 requests a minute. The watcher runs after the tick but judged the window
    at the cycle's START clock, so this cycle's scan (stamped after that instant) counted as
    'future' inside the limiter's skew allowance and last cycle's scan still counted as 'past'
    (the cycle period is 60.2 s, so the window lost only 0.2 s of it): 30 + 30 = 60 > 48. Judged
    at the wall clock after the scan (cycle + 25 s in this model), the window holds only this
    scan: 60 - 30 = 30 free, at least the 12 the watcher needs, so it asks."""
    cycle = et(MON, 8, 26, 0)
    _chain_ledger(tmp_path / "rate", _two_scans(cycle))
    wall = cycle + dt.timedelta(seconds=25)
    gate = RequestGate(tmp_path / "rate", clock=lambda: wall)
    watcher, quotes = _watcher(tmp_path, gate)
    watcher.run_cycle(cycle)
    assert {c["symbol"] for c in quotes.calls} == {"TSLA"}
    assert gate.chain_room(cycle) == CAP - PREVIOUS_SCAN


def test_a_chain_that_really_used_its_window_still_made_the_watcher_yield(tmp_path):
    """The wall clock is not a licence: a scan that leaves 8 free (of the cap) is under the 12
    needed. (A scan of 40 at cap 48, of 52 at cap 60, of 232 at cap 240.)
    """
    cycle = et(MON, 8, 26, 0)
    _chain_ledger(tmp_path / "rate", _two_scans(cycle, current=CAP - 8))
    gate = RequestGate(tmp_path / "rate", clock=lambda: cycle + dt.timedelta(seconds=30))
    watcher, quotes = _watcher(tmp_path, gate)
    out = watcher.run_cycle(cycle)
    assert quotes.calls == []
    assert f"8 of {CAP} free" in out["symbols"]["TSLA"]["skipped"]


def test_a_gate_clock_that_failed_was_not_a_licence_to_ask(tmp_path):
    """A clock that raises, returns a naive time or runs BEHIND the caller is not used: the
    caller's instant is, which can only count more of the chain's sends, never fewer. The chain
    here is busy (this cycle's scan is 40 at cap 60, 160 at cap 240: both scans over the whole
    window): a clock 130 s BEHIND would judge a window that ends before that scan and see half of
    it free, so it must not be used."""
    cycle = et(MON, 10, 26, 0)
    _chain_ledger(tmp_path / "rate", _two_scans(cycle, current=PREVIOUS_SCAN + 40))

    def boom():
        raise RuntimeError("no clock")

    naive = (cycle + dt.timedelta(seconds=25)).replace(tzinfo=None)
    for clock in (boom, lambda: naive, lambda: cycle - dt.timedelta(seconds=130)):
        gate = RequestGate(tmp_path / "rate", clock=clock)
        assert gate.chain_room(cycle) == 0
        assert f"0 of {CAP} free" in (gate.check(cycle) or "")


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


# --------------------------------------------------------------------------------------------
# FOLLOWUPS-1019 (N3 of the independent verifier of WATCH-GATE-CLOCK): three mutants survived
# every test above. V3 and V7 judged the watcher's OWN cap window at the caller's instant, and
# V4 let a clock that returns something other than a datetime through.
def test_the_watcher_judged_its_own_cap_at_the_cycle_start_not_the_wall_clock(tmp_path):
    """Both windows are judged at the same instant. The watcher's own two sends were made 50 s
    before the cycle start; the wall clock is 25 s after it, so at the wall they are 75 s old
    and outside the 60 s window. Judged at the caller's instant they are 10 s old, the own cap
    of 2 reads as spent, and the watcher yields for no reason. Mutants V3 and V7."""
    cycle = et(MON, 10, 26, 0)
    wall = {"t": cycle - dt.timedelta(seconds=50)}
    gate = RequestGate(tmp_path / "rate", own_cap=2, clock=lambda: wall["t"])
    gate.sent(cycle - dt.timedelta(seconds=60))
    gate.sent(cycle - dt.timedelta(seconds=60))
    wall["t"] = cycle + dt.timedelta(seconds=25)
    assert gate.check(cycle) is None


def test_the_watcher_own_cap_still_bound_when_its_sends_were_inside_the_wall_window(tmp_path):
    """The other direction, so the test above cannot be passed by an own cap that never binds:
    two sends 5 s and 10 s before the wall clock are inside its 60 s window, and the cap of 2
    is spent."""
    cycle = et(MON, 10, 26, 0)
    wall = {"t": cycle + dt.timedelta(seconds=15)}
    gate = RequestGate(tmp_path / "rate", own_cap=2, clock=lambda: wall["t"])
    gate.sent(cycle)
    wall["t"] = cycle + dt.timedelta(seconds=20)
    gate.sent(cycle)
    wall["t"] = cycle + dt.timedelta(seconds=25)
    assert gate.check(cycle) == "the watcher's own request window is spent"


def test_a_gate_clock_that_returned_a_non_datetime_was_not_screened(tmp_path):
    """A clock that returns None, an epoch float, a string, a date, a bare time or an object is
    not used: the caller's instant is, which can only count more of the chain's sends. The
    mistake was screening the zone but not the type, so each of these raised out of the gate
    (an AttributeError on `.tzinfo`, or a TypeError comparing it with a datetime) and the
    watcher's cycle with it. Mutant V4. The chain is busy, so a clock that WAS used (the wall,
    25 s on) would show 20 free and a clock ignored would show none."""
    cycle = et(MON, 10, 26, 0)
    wall = cycle + dt.timedelta(seconds=25)
    clocks = {
        "none": lambda: None,
        "epoch float": lambda: wall.timestamp(),
        "string": lambda: wall.isoformat(),
        "date": lambda: wall.date(),
        "bare time with a zone": lambda: dt.time(10, 26, 25, tzinfo=dt.UTC),
        "object": lambda: object(),
    }
    for name, clock in clocks.items():
        rate = tmp_path / name.replace(" ", "-")
        _chain_ledger(rate, _two_scans(cycle, current=PREVIOUS_SCAN + 40))
        gate = RequestGate(rate, clock=clock)
        assert gate.chain_room(cycle) == 0, name
        assert f"0 of {CAP} free" in (gate.check(cycle) or ""), name
        gate.sent(cycle)                                   # stamped at the caller's instant
        stamps = [e[0] for e in json.loads((rate / "shadow_bars.json").read_text())]
        assert stamps == [cycle.timestamp()], name
