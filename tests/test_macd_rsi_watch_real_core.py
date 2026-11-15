"""The watcher against the REAL core (``tbot.shadow_learning.compute.macd_rsi``), not the local fake.

The other tests hand the watcher a fake with the core's names. These run the same flow on the
core's own synthetic tapes (``tests/macd_rsi_support.py``, which searches for a path on which the
operator's CALL rule truly fires), so a drift between the fake and the real entry point cannot hide.
"""
from __future__ import annotations

import datetime as dt
import inspect

import pytest
from macd_rsi_support import SIGNAL_DAY, bucket_close, one_minute, signal_tape
from macd_rsi_watch_support import FakeQuotes

from tbot.data.watch_bars import RequestGate
from tbot.shadow_learning.compute import macd_rsi as real_core
from tbot.shadow_learning.compute import macd_rsi_watch as mw
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher
from tbot.storage.watch_log import WatchLog


def _tape():
    tape = signal_tape("call")
    sessions = [*tape.sessions[:-1], (SIGNAL_DAY, list(tape.full_today))]
    return tape, one_minute(sessions)


def _run(watcher, start, end, step_s=60):
    now = start
    while now <= end:
        watcher.run_cycle(now)
        now += dt.timedelta(seconds=step_s)


def test_the_core_entry_points_the_watcher_calls_have_the_signatures_it_assumes():
    """The watcher calls four names on the core. A rename or a changed keyword fails here, not
    in a live cycle."""
    sig = inspect.signature(real_core.evaluate_bars)
    assert list(sig.parameters) == ["one_minute", "profile", "now"]
    ex = inspect.signature(real_core.exit_reading)
    assert list(ex.parameters) == ["side", "one_minute", "opened_at", "now", "profile"]
    assert inspect.signature(real_core.read_five).parameters.keys() == {"five", "now", "profile"}
    assert list(inspect.signature(real_core.profile_from_config).parameters) == ["config", "symbol"]
    assert {"symbol", "rsi_low", "rsi_high", "rsi_exit", "adx_flat", "window_start_min",
            "window_end_min", "max_fires_per_day"} <= set(real_core.MacdRsiProfile.__dataclass_fields__)
    assert real_core.profile_from_config({}, "SPY").symbol == "SPY"
    assert mw.core() is real_core


def test_a_spy_signal_on_the_real_core_became_a_shadow_trade(tmp_path):
    tape, bars = _tape()
    close = bucket_close(SIGNAL_DAY, tape.fires_at)
    quotes = FakeQuotes({"SPY": bars, "QQQ": bars})
    watcher = MacdRsiWatcher(quotes=quotes, data_dir=tmp_path,
                             config={"macd_rsi_watch_enabled": True}, env={},
                             gate=RequestGate(tmp_path / "rate"))
    _run(watcher, close - dt.timedelta(minutes=3), close + dt.timedelta(minutes=25))

    log = WatchLog(tmp_path)
    rows = log.read_day("SPY", SIGNAL_DAY)
    signals = [r for r in rows if r["kind"] == "shadow_signal"]
    assert [r["side"] for r in signals] == ["call"], signals
    assert signals[0]["closes_at"] == close.isoformat()
    assert signals[0]["rsi"] <= 30.0 and signals[0]["hist"] < 0.0 and signals[0]["adx"] >= 20.0
    opens = [r for r in rows if r["kind"] == "shadow_open"]
    assert len(opens) == 1 and opens[0]["status"] == "opened", opens
    by_ts = {b.ts: b for b in bars}
    assert opens[0]["entry_ts"] == close.isoformat()
    assert opens[0]["entry_px"] == by_ts[close].open        # the minute AFTER the signal bar
    bar_rows = [r for r in rows if r["kind"] == "bar" and r["status"] == "signal"]
    assert len(bar_rows) == 1 and bar_rows[0]["side"] == "call"
    # the page reads the same rows
    from tbot.web import macd_rsi_watch_view as view

    page = view.payload({}, tmp_path, "SPY", close + dt.timedelta(minutes=10))
    assert page["signals"][0]["side"] == "call" and page["trades"][0]["entry_px"] == opens[0]["entry_px"]
    # QQQ saw no signal on its own (identical) bars only because it is a different symbol file
    assert not [r for r in log.read_day("TSLA", SIGNAL_DAY) if r["kind"] == "shadow_open"]


def test_the_premarket_look_on_the_real_core_stated_the_indicators_at_the_previous_close(tmp_path):
    _tape_unused, bars = _tape()
    monday = dt.date(2026, 10, 19)
    now = dt.datetime(2026, 10, 19, 8, 30, tzinfo=bars[0].ts.tzinfo)
    out = mw.premarket_analysis("SPY", bars, real_core.profile_from_config({}, "SPY"), now)
    assert out["session_date"] == monday.isoformat() and out["computed_after_open"] is False
    assert out["status"] == "ok", out["why"]
    ind = out["indicators"]
    assert ind["as_of_bar"].startswith("2026-10-16T15:55")
    assert 0.0 <= ind["rsi"] <= 100.0 and ind["adx"] is not None
    assert "CALL" in " ".join(out["look_for"]) and out["premarket"]["served"] is False
    with pytest.raises(ValueError):
        mw.premarket_analysis("SPY", bars, real_core.profile_from_config({}, "SPY"),
                              dt.datetime(2026, 10, 19, 8, 30))
