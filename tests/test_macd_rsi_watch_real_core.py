"""The watcher against the REAL core (``tbot.shadow_learning.compute.macd_rsi``), not the local fake.

The other tests hand the watcher a fake with the core's names. These check the names and
signatures the watcher calls, and the pre-market look on the core's own synthetic tapes
(``tests/macd_rsi_support.py``), so a drift between the fake and the real entry point cannot hide.
"""
from __future__ import annotations

import datetime as dt
import inspect

import pytest
from macd_rsi_support import SIGNAL_DAY, one_minute, signal_tape

from tbot.shadow_learning.compute import macd_rsi as real_core
from tbot.shadow_learning.compute import macd_rsi_watch as mw


def _tape():
    tape = signal_tape("call")
    sessions = [*tape.sessions[:-1], (SIGNAL_DAY, list(tape.full_today))]
    return tape, one_minute(sessions)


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


# (``test_a_spy_signal_on_the_real_core_became_a_shadow_trade`` went with the SPY and QQQ session
# profile on 20 Nov 2026, N13: no live code calls the core's entry rule for a shadow trade any more.
# The one shadow profile left, TSLA's ``learned_15m``, runs on the REAL core in
# ``test_macd_rsi_watch_learned.py``, end to end.)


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
