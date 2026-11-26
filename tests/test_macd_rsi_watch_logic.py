"""The watcher's logic: shadow trades, the pre-market look, the pins, and "a cycle never raises".

Each test is named after the way it goes wrong and was mutation-proven (the list of mutants is in
``docs/macd-rsi-pages.md``). The core is a local fake (``macd_rsi_watch_support.FakeCore``) with
the names the real ``tbot.shadow_learning.compute.macd_rsi`` exports.

**N13 (20 Nov 2026) changed this file.** SPY and QQQ were removed from the watcher. The tests that
drove a SPY session through ``run_cycle`` (the entry minute, a restart, a caught-up restart, a
blocked second signal, the order-field scan) moved to ``test_macd_rsi_watch_learned.py``, where the
same state machine (``_advance_shadow``) runs for the one shadow profile left (TSLA's
``learned_15m``); the pure-function tests here (entry, exits, caps, grades, the pre-market block)
keep a ``"SPY"`` label only because the functions take any symbol. The pre-market, pin and
never-raises tests now use TSLA, and a test that needed a request in session now uses the
pre-market, because in session the watcher sends none.
"""
from __future__ import annotations

import datetime as dt
import itertools
from pathlib import Path

import pytest
from macd_rsi_watch_support import (
    MON,
    PREV,
    FakeCore,
    FakeQuotes,
    FProfile,
    et,
    full_session,
    history,
    minutes,
)

from tbot.data.watch_bars import RequestGate
from tbot.shadow_learning.compute import macd_rsi_watch as mw
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher, watcher_allowed
from tbot.storage.watch_log import WatchLog

SRC = Path(__file__).resolve().parents[1] / "src"
SIGNAL_CLOSE = et(MON, 10, 0)          # the 09:55 five-minute bar closes at 10:00
GAP_OPEN = 500.30                      # the 10:00 minute opens at a gap above the signal bar's close
ENTRY = {"side": "call", "entry_ts": et(MON, 10, 0).isoformat(), "entry_px": GAP_OPEN}


def _path(base: float, slope: float):
    """Flat at 500.00 until 10:00, then ``base + slope * minutes since 10:00``."""
    def price(ts: dt.datetime) -> float:
        if ts < SIGNAL_CLOSE:
            return 500.0
        k = (ts - SIGNAL_CLOSE).total_seconds() / 60.0 + 1.0
        return base + slope * k
    return price


def _bars(price, *, history_sessions: int = 1):
    out: list = []
    for d in PREV[-history_sessions:]:
        out += full_session(d, lambda ts: 500.0)
    out += full_session(MON, price, opens={SIGNAL_CLOSE: GAP_OPEN})
    return out


def _watcher(tmp_path, bars, core=None, *, config=None, env=None, quotes=None):
    quotes = quotes or FakeQuotes({"TSLA": bars})
    watcher = MacdRsiWatcher(
        quotes=quotes, data_dir=tmp_path,
        config={"macd_rsi_watch_enabled": True, **(config or {})},
        env={} if env is None else env, gate=RequestGate(tmp_path / "rate"),
        core_module=core or FakeCore({SIGNAL_CLOSE: "call"}))
    return watcher, quotes


def _run(watcher, start: dt.datetime, end: dt.datetime, step_s: int = 60):
    now = start
    while now <= end:
        watcher.run_cycle(now)
        now += dt.timedelta(seconds=step_s)


def _rows(tmp_path, symbol, kind):
    return [r for r in WatchLog(tmp_path).read_day(symbol, MON) if r["kind"] == kind]


# ---------------------------------------------------------------------------- the entry
# (the end-to-end entry, restart and cap tests moved to test_macd_rsi_watch_learned.py: N13)
def test_a_signal_whose_entry_minute_was_never_served_was_given_a_price():
    bars = [b for b in full_session(MON, lambda ts: 500.0) if b.ts != SIGNAL_CLOSE]
    sig = {"closes_at": SIGNAL_CLOSE.isoformat()}
    assert mw.entry_for(sig, bars, SIGNAL_CLOSE + dt.timedelta(minutes=2))[0] == "wait"
    verdict, why = mw.entry_for(sig, bars, SIGNAL_CLOSE + dt.timedelta(minutes=11))
    assert verdict == "void" and "never served" in why["reason"]
    verdict, fields = mw.entry_for(sig, full_session(MON, lambda ts: 500.0),
                                   SIGNAL_CLOSE + dt.timedelta(minutes=2))
    assert verdict == "open" and fields["entry_ts"] == SIGNAL_CLOSE.isoformat()


# ----------------------------------------------------------------------------- the exits
def _scan(price, entry_px=GAP_OPEN, side="call", until=(11, 30), core=None, now=None,
          params=None, start=(10, 0)):
    bars = minutes(MON, start, until, price, opens={SIGNAL_CLOSE: entry_px})
    trade = {**ENTRY, "side": side, "entry_px": entry_px,
             "entry_ts": et(MON, *start).isoformat()}
    return mw.scan_exit(trade, bars, FProfile("SPY"), params or mw.ShadowParams(),
                        now or et(MON, 12, 0), core_module=core or FakeCore()), bars


def test_a_target_was_filled_at_the_target_not_at_the_next_open():
    """The decision is made on a CLOSED minute and filled at the NEXT minute's open: the
    pessimistic order. A close past the target sells at the open after it, not at the level."""
    done, bars = _scan(_path(GAP_OPEN, 0.05))
    assert done is not None and done["exit_reason"] == "target"
    decided = dt.datetime.fromisoformat(done["decision_bar_ts"])
    exit_ts = dt.datetime.fromisoformat(done["exit_ts"])
    assert exit_ts == decided + dt.timedelta(minutes=1)
    by_ts = {b.ts: b for b in bars}
    assert done["exit_px"] == by_ts[exit_ts].open
    assert by_ts[decided].close >= GAP_OPEN * (1 + mw.DEFAULT_TARGET_BP / 1e4)
    earlier = [b for b in bars if b.ts < decided]
    assert all(b.close < GAP_OPEN * (1 + mw.DEFAULT_TARGET_BP / 1e4) for b in earlier)
    assert done["ret_bp"] == pytest.approx((done["exit_px"] / GAP_OPEN - 1) * 1e4)
    assert done["mfe_bp"] >= done["ret_bp"] - 1e-6 and done["mae_bp"] <= 0.0


def test_a_stop_on_a_put_is_the_mirror_of_a_stop_on_a_call():
    rising = _path(GAP_OPEN, 0.05)           # a put loses when price rises
    done, _ = _scan(rising, side="put")
    assert done is not None and done["exit_reason"] == "stop" and done["ret_bp"] < 0
    falling = _path(GAP_OPEN, -0.05)
    done, _ = _scan(falling, side="call")
    assert done is not None and done["exit_reason"] == "stop" and done["ret_bp"] < 0
    done, _ = _scan(falling, side="put")
    assert done is not None and done["exit_reason"] == "target" and done["ret_bp"] > 0


def test_the_flatten_closed_the_trade_at_the_open_of_the_1540_minute():
    flat = lambda ts: GAP_OPEN + 0.001               # noqa: E731 - no stop, no target
    done, bars = _scan(flat, until=(16, 0), start=(15, 0), now=et(MON, 16, 5))
    assert done["exit_reason"] == "flatten"
    assert done["exit_ts"] == et(MON, 15, 40).isoformat()
    assert done["exit_px"] == next(b.open for b in bars if b.ts == et(MON, 15, 40))
    # the flatten wins over a stop decided on the same minute
    crash = lambda ts: GAP_OPEN - (2.0 if ts >= et(MON, 15, 40) else 0.0)  # noqa: E731
    done, _ = _scan(crash, until=(16, 0), start=(15, 0), now=et(MON, 16, 5))
    assert done["exit_reason"] == "flatten"


def test_the_indicator_exit_sold_a_trade_that_was_not_in_profit():
    """The core's indicator exit sells only a lot IN PROFIT. A shadow trade at or under its entry
    is left to the stop, however loudly the indicator fires; and it is asked only on a five-minute
    boundary."""
    core = FakeCore(exit_fires=lambda *a, **k: True)
    under = lambda ts: GAP_OPEN - 0.02               # noqa: E731 - under, but above the stop
    done, _ = _scan(under, until=(10, 40), core=core, now=et(MON, 11, 0))
    assert done is None and core.exit_calls == [], "an indicator exit was read for a losing trade"

    core = FakeCore(exit_fires=lambda *a, **k: True)
    over = lambda ts: GAP_OPEN + 0.10                # noqa: E731 - in profit, under the target
    done, _ = _scan(over, until=(10, 40), core=core, now=et(MON, 11, 0))
    assert done["exit_reason"] == "indicator"
    first = dt.datetime.fromisoformat(done["decision_bar_ts"])
    assert (first - et(MON, 10, 0)).total_seconds() % 300 == 240      # the last minute of a 5-min bar


def test_a_decided_exit_with_no_next_minute_was_filled_anyway():
    # decided on the newest served minute: the trade stays open until the next minute is served
    crash = _path(GAP_OPEN, -0.05)
    bars = minutes(MON, (10, 0), (10, 40), crash, opens={SIGNAL_CLOSE: GAP_OPEN})
    done = mw.scan_exit({**ENTRY, "side": "call"}, bars, FProfile("SPY"), mw.ShadowParams(),
                        et(MON, 12, 0), core_module=FakeCore())
    assert done is not None
    cut = [b for b in bars if b.ts <= dt.datetime.fromisoformat(done["decision_bar_ts"])]
    assert mw.scan_exit({**ENTRY, "side": "call"}, cut, FProfile("SPY"), mw.ShadowParams(),
                        et(MON, 12, 0), core_module=FakeCore()) is None
    # a minute that is not final yet is not read at all
    assert mw.scan_exit({**ENTRY, "side": "call"}, bars, FProfile("SPY"), mw.ShadowParams(),
                        et(MON, 10, 3), core_module=FakeCore()) is None


def test_the_flatten_used_a_clock_time_on_an_early_close():
    """The engine flattens twenty minutes before the BELL: 15:40 on a full day, 12:40 on a 13:00
    early close (27 Nov 2026). A fixed 15:40 never fires on an early close and the trade rides the
    close."""
    day = dt.date(2026, 11, 27)
    entry = dt.datetime(2026, 11, 27, 11, 0, tzinfo=et(MON, 0, 0).tzinfo)
    bars = minutes(day, (11, 0), (13, 0), lambda ts: GAP_OPEN + 0.001)
    trade = {"side": "call", "entry_ts": entry.isoformat(), "entry_px": GAP_OPEN}
    done = mw.scan_exit(trade, bars, FProfile("SPY"), mw.ShadowParams(),
                        dt.datetime(2026, 11, 27, 13, 5, tzinfo=entry.tzinfo), core_module=FakeCore())
    assert done is not None and done["exit_reason"] == "flatten"
    assert done["exit_ts"] == dt.datetime(2026, 11, 27, 12, 40, tzinfo=entry.tzinfo).isoformat()


# --------------------------------------------------------------------------- caps, grades
def test_a_second_shadow_position_opened_while_one_was_open():
    opened = [{"signal_key": "a|call"}]
    entry = et(MON, 10, 30)
    assert "already open" in mw.check_caps(opened, {}, entry, 4, 15.0)
    done = {"a|call": {"exit_ts": et(MON, 10, 25).isoformat()}}
    assert "cool-off" in mw.check_caps(opened, done, entry, 4, 15.0)
    assert mw.check_caps(opened, done, et(MON, 10, 41), 4, 15.0) is None
    assert "cap of 1" in mw.check_caps(opened, done, et(MON, 10, 41), 1, 15.0)


def test_a_horizon_grade_was_given_before_it_was_due_or_after_the_close():
    bars = full_session(MON, lambda ts: 500.0 + (ts.hour * 60 + ts.minute - 600) * 0.01)
    trade = {**ENTRY, "entry_ts": et(MON, 10, 0).isoformat(), "entry_px": 500.0}
    assert mw.grade_horizon(trade, 30, bars, et(MON, 10, 20)) is None
    g = mw.grade_horizon(trade, 30, bars, et(MON, 10, 31))
    assert g["grade"] == "done"
    last = next(b for b in bars if b.ts == et(MON, 10, 29))
    assert g["px"] == last.close and g["ret_bp"] == pytest.approx((last.close / 500.0 - 1) * 1e4)
    late = {**trade, "entry_ts": et(MON, 15, 40).isoformat()}
    assert mw.grade_horizon(late, 30, bars, et(MON, 17, 0))["grade"] == "NA"
    gap = [b for b in bars if b.ts != et(MON, 10, 29)]
    assert mw.grade_horizon(trade, 30, gap, et(MON, 10, 31))["grade"] == "UNKNOWN"


# ------------------------------------------------------------------- the whole shadow day
# (the end-to-end shadow day moved to test_macd_rsi_watch_learned.py: N13, see the header)


# ---------------------------------------------------------------------------- pre-market
def _pre_bars(pre_until: tuple[int, int] = (8, 6), *, with_future: bool = False):
    out = history(lambda ts: 500.0)
    out += minutes(MON, (4, 0), pre_until, lambda ts: 501.0 + 0.001 * ts.minute)
    if with_future:
        out += minutes(MON, (8, 30), (8, 33), lambda ts: 509.0)
    return out


def test_the_premarket_block_used_a_bar_from_the_future():
    """At 08:10 the venue (or a replay) hands over a minute stamped 08:30. It has not happened;
    it must be counted nowhere, not in the count, not as the last pre-market price."""
    now = et(MON, 8, 10)
    out = mw.premarket_analysis("SPY", _pre_bars((8, 6), with_future=True), FProfile("SPY"), now,
                                core_module=FakeCore())
    pm = out["premarket"]
    assert pm["served"] is True
    assert pm["n"] == 4 * 60 + 6, pm["n"]                       # 04:00 to 08:05, no 08:30
    assert dt.datetime.fromisoformat(pm["last_ts"]) <= now - dt.timedelta(minutes=1)
    assert pm["last_close"] != 509.0 and pm["high"] < 509.0
    # a minute whose last second is after `now` is not counted either
    edge = mw.premarket_analysis("SPY", _pre_bars((8, 11)), FProfile("SPY"), now,
                                 core_module=FakeCore())["premarket"]
    assert dt.datetime.fromisoformat(edge["last_ts"]) == et(MON, 8, 9)


def test_the_premarket_block_took_todays_regular_bars_for_the_previous_close():
    # called after the bell, the block still describes the state AT the open and says so
    bars = _pre_bars() + minutes(MON, (9, 30), (9, 50), lambda ts: 480.0)
    now = et(MON, 9, 55)
    out = mw.premarket_analysis("SPY", bars, FProfile("SPY"), now, core_module=FakeCore())
    assert out["computed_after_open"] is True
    assert out["indicators"]["close"] == 500.0               # the previous close, not 480
    assert out["indicators"]["as_of_bar"] == et(PREV[-1], 15, 55).isoformat()
    early = mw.premarket_analysis("SPY", bars, FProfile("SPY"), et(MON, 8, 10),
                                  core_module=FakeCore())
    assert early["computed_after_open"] is False and early["status"] == "ok"


def test_the_premarket_block_said_flat_when_the_venue_served_nothing():
    out = mw.premarket_analysis("QQQ", history(lambda ts: 500.0), FProfile("QQQ"), et(MON, 8, 10),
                                core_module=FakeCore())
    pm = out["premarket"]
    assert pm["served"] is False and pm["n"] == 0
    assert "no pre-market bars" in pm["note"] and "not a flat" in pm["note"]
    none = mw.premarket_analysis("QQQ", [], FProfile("QQQ"), et(MON, 8, 10), core_module=FakeCore())
    assert none["status"] == "no-history" and none["indicators"] is None
    closed = mw.premarket_analysis("QQQ", [], FProfile("QQQ"), et(dt.date(2026, 10, 18), 9, 0),
                                   core_module=FakeCore())
    assert closed["status"] == "closed"
    with pytest.raises(ValueError):
        mw.premarket_analysis("QQQ", [], FProfile("QQQ"), dt.datetime(2026, 10, 19, 8, 0))


def test_the_premarket_look_for_text_states_conditions_and_predicts_nothing():
    out = mw.premarket_analysis("SPY", _pre_bars(), FProfile("SPY"), et(MON, 8, 10),
                                core_module=FakeCore())
    text = " ".join(out["look_for"])
    assert "CALL" in text and "PUT" in text and "30" in text and "70" in text
    assert "closed five-minute bar" in text.lower() and "does not predict" in text
    assert "will rise" not in text and "will fall" not in text and "profit" not in text.lower()


def test_the_watcher_recorded_the_premarket_once_a_day_and_asked_every_five_minutes(tmp_path):
    bars = _pre_bars((9, 20))
    quotes = FakeQuotes({"SPY": bars, "QQQ": bars, "TSLA": bars})   # the others are served, not asked
    watcher, _ = _watcher(tmp_path, bars, quotes=quotes)
    _run(watcher, et(MON, 8, 0, 5), et(MON, 9, 26, 5), step_s=60)

    for symbol in ("TSLA",):
        pre = [r for r in WatchLog(tmp_path).read_day(symbol, MON) if r["kind"] == "premarket"]
        assert len(pre) == 1, (symbol, len(pre))
        assert pre[0]["status"] == "ok" and pre[0]["look_for"]
        asked = [c for c in quotes.calls if c["symbol"] == symbol]
        # the first step asks for the regular-session history, every later one for the pre-market
        assert (asked[0]["sessions"], asked[0]["count"]) == ("RTH", 1200)
        assert all((c["sessions"], c["count"]) == ("PRE,RTH", 400) for c in asked[1:])
        assert 18 <= len(asked) <= 20, (symbol, len(asked))   # 08:00 to 09:26, every 5 minutes
        times = [c["now"] for c in asked[1:]]
        assert all((b - a).total_seconds() >= 300 for a, b in itertools.pairwise(times))
    assert {c["category"] for c in quotes.calls} == {"US_STOCK"}
    assert {c["symbol"] for c in quotes.calls} == {"TSLA"}, "SPY or QQQ was asked for (N13)"
    latest = WatchLog(tmp_path).read_latest("TSLA")
    assert latest["phase"] == "premarket" and latest["premarket"]["status"] == "ok"

    again, _ = _watcher(tmp_path, bars, quotes=quotes)
    _run(again, et(MON, 9, 21, 5), et(MON, 9, 26, 5))
    assert len([r for r in WatchLog(tmp_path).read_day("TSLA", MON) if r["kind"] == "premarket"]) == 1


def test_a_delayed_feed_was_used_for_the_premarket_look(tmp_path):
    bars = _pre_bars((9, 20))
    quotes = FakeQuotes({"TSLA": bars}, delay=15.0)
    watcher, _ = _watcher(tmp_path, bars, quotes=quotes)
    _run(watcher, et(MON, 9, 15, 5), et(MON, 9, 22, 5))
    pre = [r for r in WatchLog(tmp_path).read_day("TSLA", MON) if r["kind"] == "premarket"]
    assert len(pre) == 1 and pre[0]["status"] == "not-computed", pre
    assert pre[0]["indicators"] is None


# --------------------------------------------------------------------------- the profiles
def test_a_per_symbol_key_did_not_override_the_base_profile():
    cfg = {"macd_rsi_rsi_low": 30.0, "macd_rsi_spy_rsi_low": 25.0, "macd_rsi_qqq_adx_flat": 18.0}
    spy = mw.profile_for("SPY", cfg, core_module=FakeCore())
    qqq = mw.profile_for("QQQ", cfg, core_module=FakeCore())
    assert spy.rsi_low == 25.0 and qqq.rsi_low == 30.0
    assert qqq.adx_flat == 18.0 and spy.adx_flat == 20.0
    assert spy.symbol == "SPY" and qqq.symbol == "QQQ"
    assert mw.profile_view(spy)["rsi_low"] == 25.0


def test_a_shadow_dial_outside_its_bounds_was_taken():
    d = mw.params_from_config({})
    assert (d.target_bp, d.stop_bp, d.cooloff_min) == (15.0, 15.0, 15.0)
    p = mw.params_from_config({"macd_rsi_watch_target_bp": 20, "macd_rsi_watch_stop_bp": 10,
                               "macd_rsi_watch_cooloff_min": 0})
    assert (p.target_bp, p.stop_bp, p.cooloff_min) == (20.0, 10.0, 0.0)
    for bad in (1000, 1, float("nan"), float("inf"), True, "20", None, -5):
        q = mw.params_from_config({"macd_rsi_watch_target_bp": bad,
                                   "macd_rsi_watch_stop_bp": bad})
        assert q.target_bp == 15.0 and q.stop_bp == 15.0, bad
    for bad in (121, float("nan"), float("inf"), True, "20", None, -5):
        assert mw.params_from_config({"macd_rsi_watch_cooloff_min": bad}).cooloff_min == 15.0, bad


# ------------------------------------------------------------------------------ the pins
def test_the_watcher_ran_with_real_money_credentials(tmp_path):
    """Record-only is still pinned off for real money: with any real-money venue's credentials,
    a prod profile, or the switch not exactly true, the watcher sends no request and writes no
    file. The same bars and config with a paper environment DO run (the positive control)."""
    bars = _bars(_path(GAP_OPEN, 0.0))
    at = et(MON, 8, 30, 10)         # the pre-market: the one time the watcher sends a request (N13)
    for env in ({"IBKR_ACCOUNT": "x"}, {"HOOD_USERNAME": "x"}, {"TBOT_PROFILE": "prod"},
                {"TBOT_PROFILE": "production"}):
        watcher, quotes = _watcher(tmp_path / "pinned", bars, env=env)
        out = watcher.run_cycle(at)
        assert out["ran"] is False and "pinned off" in out["why"], (env, out)
        assert quotes.calls == []
        assert not (tmp_path / "pinned" / "macd_rsi_watch").exists()
        if "IBKR_ACCOUNT" in env or "HOOD_USERNAME" in env:
            # the credentials themselves are named as the reason, not merely "a prod profile"
            assert "credentials for" in out["why"], out
    for value in (False, "true", 1, None):
        watcher, quotes = _watcher(tmp_path / "off", bars, config={"macd_rsi_watch_enabled": value})
        assert watcher.run_cycle(at)["ran"] is False
        assert quotes.calls == []
    ok, why = watcher_allowed({}, {})
    assert ok and why == ""
    watcher, quotes = _watcher(tmp_path / "paper", bars, env={})
    assert watcher.run_cycle(at)["ran"] is True and quotes.calls


# ------------------------------------------------------------------- a cycle never raises
def test_a_watcher_exception_escaped_the_cycle(tmp_path):
    """Every failing stage is recorded and the loop carries on: a core that raises inside TSLA's
    pre-market look does not escape; a venue reader that raises does not escape; a naive clock is
    refused, not guessed; a failure in the switch check itself is caught by the cycle's own try."""
    class Boom(FakeCore):
        def read_five(self, five, now, profile):
            raise RuntimeError("the core blew up")

    bars = _pre_bars((9, 20))
    watcher, _quotes = _watcher(tmp_path, bars, Boom())
    watcher.run_cycle(et(MON, 8, 30, 10))                        # the history step: no core call
    out = watcher.run_cycle(et(MON, 8, 31, 20))                  # the look: the core blows up
    assert out["ran"] is True and out["symbols"]["TSLA"] == {"error": "RuntimeError"}
    assert watcher.last_problem and "TSLA" in watcher.last_problem

    class Raising(FakeQuotes):
        def shadow_bars_fetch(self, *a, **k):
            raise OSError("socket")

    broken, _ = _watcher(tmp_path / "b", bars, quotes=Raising({}))
    out = broken.run_cycle(et(MON, 8, 30, 10))                   # must not raise
    assert out["symbols"]["TSLA"] == {"error": "OSError"}
    broken.run_cycle(et(MON, 10, 5, 10))                         # in session: nothing to ask
    naive = broken.run_cycle(dt.datetime(2026, 10, 19, 10, 5))
    assert naive["ran"] is False and "timezone" in naive["why"]

    class Hostile(dict):
        def get(self, *a, **k):
            raise RuntimeError("the configuration blew up")

    # a failure OUTSIDE the per-symbol guards (the switch check itself) is caught by the cycle's own
    broken._config = Hostile()
    out = broken.run_cycle(et(MON, 10, 5, 10))
    assert out["ran"] is False and "failed" in out["why"] and broken.last_problem
    assert watcher.run_cycle(et(dt.date(2026, 10, 18), 10, 0))["why"] == "the market is closed today"


def test_the_watcher_did_nothing_outside_its_hours(tmp_path):
    bars = _bars(_path(GAP_OPEN, 0.0))
    watcher, quotes = _watcher(tmp_path, bars)
    assert watcher.run_cycle(et(MON, 7, 30))["ran"] is False
    assert watcher.run_cycle(et(MON, 16, 11))["ran"] is False
    assert quotes.calls == []


# --------------------------------------------------------------------------- no order path
def test_a_shadow_trade_sent_an_order():
    """The watcher's import closure reaches no broker, engine, risk rule or app, defines nothing
    that places, cancels or previews an order, and spells no order call. The scan is the one the
    pre-market probe was held to (``tests/_order_scan_support.py`` since S1)."""
    from tests._order_scan_support import order_capability_findings, tbot_closure

    for module in ("shadow_learning/research/macd_rsi_watcher.py", "shadow_learning/compute/macd_rsi_watch.py",
                   "data/watch_bars.py", "storage/watch_log.py", "web/macd_rsi_watch_view.py"):
        path = SRC / "tbot" / module
        assert order_capability_findings(path, SRC) == [], module
    closure = tbot_closure(SRC / "tbot" / "shadow_learning" / "research" / "macd_rsi_watcher.py", SRC)
    # (N13: the watcher keeps no bar book, so it no longer reaches ``tbot.data.webull_bars``)
    assert "tbot.data.watch_bars" in closure and "tbot.data.webull_bars" not in closure
    assert len(closure) >= 8
    # and, as `test_exactly_one_place_in_the_live_path_reads_this_module` demands, only the
    # application reads the quotes module: no file of the watcher spells its name
    for module in ("shadow_learning/research/macd_rsi_watcher.py", "shadow_learning/compute/macd_rsi_watch.py",
                   "data/watch_bars.py", "storage/watch_log.py", "web/macd_rsi_watch_view.py"):
        assert "webull_quotes" not in (SRC / "tbot" / module).read_text(), module


def test_the_order_scan_can_say_no(tmp_path):
    from tests._order_scan_support import order_capability_findings

    bad = tmp_path / "bad.py"
    bad.write_text("import tbot.broker.base\n\ndef f():\n    client.place_order(1)\n")
    assert order_capability_findings(bad, SRC)
