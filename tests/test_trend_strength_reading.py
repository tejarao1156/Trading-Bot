"""TREND-STRENGTH (29 Oct 2026): ADX(14) recorded alongside the chart gate's own verdict.

docs/audit/research/integration-design-volume-adx-2026-10-29.md. Record-only: this reading gates
no fire and chooses no direction (CLAUDE.md section 3). It exists only so a future
pre-registered test can ask whether a flat, range-bound day distinguishes a drive fire worth
taking from one that is not. Every test below is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.macd_rsi import ADX_PERIOD, adx
from tbot.shadow_learning.compute.opening_drive import (
    TREND_ENABLED_KEY,
    ChartInput,
    TrendStrengthReading,
    read_drive,
    trend_strength_reading,
)
from tests.chart_gate_tape import NOW, find_cut, tape
from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON

DAY = NOW.date()


def _drive_bars(*, open_px: float = 400.0, last_px: float = 402.0,
                last_at: dt.time = dt.time(10, 0)) -> BarSeries:
    """The one-minute-shaped five-minute series the drive measures its move on -- a copy of
    test_chart_gate.py's own fixture, kept local so this file does not depend on another test
    module's private helpers."""
    bars = [Bar(ts=dt.datetime.combine(DAY, dt.time(9, 30), tzinfo=ET), open=open_px,
                high=open_px, low=open_px, close=open_px, volume=1e6)]
    t = dt.datetime.combine(DAY, dt.time(9, 35), tzinfo=ET)
    end = dt.datetime.combine(DAY, last_at, tzinfo=ET)
    while t < end:
        bars.append(Bar(ts=t, open=open_px, high=open_px, low=open_px, close=open_px,
                        volume=5e5))
        t += dt.timedelta(minutes=5)
    bars.append(Bar(ts=end, open=open_px, high=max(open_px, last_px), low=min(open_px, last_px),
                    close=last_px, volume=5e5))
    return BarSeries("TSLA", "5m", bars)


def _read(cfg, chart, **extra_config):
    config = cfg | extra_config
    return read_drive(now=NOW, series=_drive_bars(), config=config, drive_log=None,
                      venue_is_remote=False, chart=chart)


# ============================================================== trend_strength_reading() itself
def test_trend_strength_reading_returns_none_when_disabled():
    """The switch is read, not assumed: off is off."""
    good = find_cut("up", ())
    series = tape(good, NOW)
    config = load_config({}) | {TREND_ENABLED_KEY: False}
    assert trend_strength_reading(series, now=NOW, config=config) is None


def test_trend_strength_reading_returns_none_below_the_adx_bar_floor():
    """Fewer than 2*ADX_PERIOD closed bars is unknown, never a number guessed from what is there."""
    series = tape([400.0] * (2 * ADX_PERIOD - 1), NOW)
    config = load_config({})
    assert trend_strength_reading(series, now=NOW, config=config) is None


def test_trend_strength_reading_returns_none_with_no_series():
    config = load_config({})
    assert trend_strength_reading(None, now=NOW, config=config) is None
    assert trend_strength_reading(BarSeries("TSLA", "5m", []), now=NOW, config=config) is None


def test_trend_strength_reading_raises_on_a_naive_clock():
    """Matches chart_agreement's own contract: a naive `now` is a programmer error, not a gap in
    the data, because read_drive has already refused one before either function is reached."""
    good = find_cut("up", ())
    series = tape(good, NOW)
    with pytest.raises(ValueError):
        trend_strength_reading(series, now=NOW.replace(tzinfo=None), config=load_config({}))


def test_trend_strength_reading_matches_a_direct_adx_computation():
    """Not reinvented math: the reading's own number is exactly macd_rsi.adx()'s last value on
    the SAME closed bars' raw high/low/close."""
    good = find_cut("up", ())
    series = tape(good, NOW)
    config = load_config({})
    reading = trend_strength_reading(series, now=NOW, config=config)
    assert reading is not None

    regular = series.regular_session().closed_only(NOW)
    highs = [b.high for b in regular.bars]
    lows = [b.low for b in regular.bars]
    closes = [b.close for b in regular.bars]
    expected = adx(highs, lows, closes, ADX_PERIOD)[-1]

    assert reading.adx == pytest.approx(expected)
    assert reading.period == ADX_PERIOD
    assert reading.bars == len(regular.bars)
    assert reading.newest_ts == regular.bars[-1].ts
    assert math.isfinite(reading.adx)


def test_trend_strength_reading_describe_names_the_number():
    good = find_cut("up", ())
    reading = trend_strength_reading(tape(good, NOW), now=NOW, config=load_config({}))
    assert reading is not None
    text = reading.describe()
    assert "ADX(14)" in text and f"{reading.adx:.1f}" in text


# ========================================================= wired into read_drive, record only
def test_read_drive_fired_the_same_way_whether_trend_strength_was_on_or_off():
    """The safety test: this is purely additive. Every existing field is byte-identical whether
    the new switch is on or off -- only `.trend` may differ."""
    cfg_on = load_config({}) | {"opening_drive_max_fires_per_day": 1,
                                "opening_drive_end_min": 360.0, "chart_gate_mode": "record",
                                **LEGACY_ENTRY_HORIZON, **LEGACY_DRIVE_TRIGGER,
                                TREND_ENABLED_KEY: True}
    cfg_off = cfg_on | {TREND_ENABLED_KEY: False}
    good = find_cut("up", ())
    chart = ChartInput(tape(good, NOW), "webull")

    on = _read(cfg_on, chart)
    off = _read(cfg_off, chart)

    assert on.fires is True and off.fires is True
    assert on.direction == off.direction
    assert on.move == off.move
    assert on.session_open == off.session_open
    assert on.last == off.last
    assert on.why == off.why
    assert on.bar_age_s == off.bar_age_s
    assert on.chart == off.chart
    assert off.trend is None
    assert on.trend is not None and math.isfinite(on.trend.adx)


def test_drive_reading_carries_a_trend_field_when_the_chart_gate_ran():
    good = find_cut("up", ())
    config = (load_config({}) | {"opening_drive_max_fires_per_day": 1,
                                 "opening_drive_end_min": 360.0, "chart_gate_mode": "record",
                                 **LEGACY_ENTRY_HORIZON, **LEGACY_DRIVE_TRIGGER})
    r = _read(config, ChartInput(tape(good, NOW), "webull"))
    assert r.fires is True
    assert r.trend is not None
    assert isinstance(r.trend, TrendStrengthReading)
    assert math.isfinite(r.trend.adx) and r.trend.adx >= 0.0


def test_drive_reading_trend_is_none_when_the_chart_gate_is_off():
    """TREND-STRENGTH deliberately reuses the chart gate's own fetched series: off means off."""
    good = find_cut("up", ())
    config = (load_config({}) | {"opening_drive_max_fires_per_day": 1,
                                 "opening_drive_end_min": 360.0, "chart_gate_mode": "off",
                                 **LEGACY_ENTRY_HORIZON, **LEGACY_DRIVE_TRIGGER})
    r = _read(config, ChartInput(tape(good, NOW), "webull"))
    assert r.trend is None


def test_drive_reading_trend_is_none_when_the_move_never_cleared_the_threshold():
    good = find_cut("up", ())
    config = (load_config({}) | {"opening_drive_max_fires_per_day": 1,
                                 "opening_drive_end_min": 360.0, "chart_gate_mode": "record",
                                 "opening_drive_move_threshold": 0.50,
                                 **LEGACY_ENTRY_HORIZON})
    r = _read(config, ChartInput(tape(good, NOW), "webull"))
    assert r.fires is False and r.chart is None and r.trend is None


def test_the_trend_reading_was_computed_every_cycle_and_logged_nowhere(caplog):
    """TREND-STRENGTH-LOG (5 Nov 2026): before this test, ``reading.trend`` was computed every
    cycle and discarded -- confirmed by grepping app.py while reconstructing ADX retroactively
    from raw bars for docs/audit/research/trend-volume-frozen-test-2026-11-05.md, because no log
    line, record, or order-meta write ever existed for it (unlike ``reading.chart``, which
    ``_log_chart_verdict`` already writes every cycle). This test proves the fix: a real ADX
    reading now reaches the log the same way the chart verdict does, so a future study can read
    history instead of rebuilding it from the bar archive.
    """
    import logging

    from tbot.app import _log_trend_reading

    good = find_cut("up", ())
    config = (load_config({}) | {"opening_drive_max_fires_per_day": 1,
                                 "opening_drive_end_min": 360.0, "chart_gate_mode": "record",
                                 **LEGACY_ENTRY_HORIZON, **LEGACY_DRIVE_TRIGGER})
    r = _read(config, ChartInput(tape(good, NOW), "webull"))
    assert r.trend is not None, "fixture no longer produces a trend reading"

    with caplog.at_level(logging.INFO):
        _log_trend_reading(r)

    lines = [rec.getMessage() for rec in caplog.records]
    matches = [ln for ln in lines if ln.startswith("trend_strength: adx=")]
    assert len(matches) == 1, lines
    assert f"adx={r.trend.adx:.1f}" in matches[0]
    assert f"bars={r.trend.bars}" in matches[0]


def test_the_trend_log_line_never_raises_when_the_reading_is_malformed(caplog):
    """Mirrors _log_chart_verdict's own contract: a logging fault must not cost the cycle."""
    import logging
    from types import SimpleNamespace

    from tbot.app import _log_trend_reading

    broken = SimpleNamespace(trend=SimpleNamespace(adx="not-a-number"), fires=True,
                              at=NOW)
    with caplog.at_level(logging.DEBUG):
        _log_trend_reading(broken)  # must not raise
    assert any("trend strength line not written" in rec.message for rec in caplog.records)


def test_a_prod_profile_never_reaches_the_trend_strength_code_at_all():
    """No pin is needed: read_drive refuses outright on a prod profile before this code is
    reached. Proved, not assumed -- a mutant that let prod through would also fail
    test_a_prod_host_booted_with_the_papers_chart_gate in test_chart_gate.py."""
    good = find_cut("up", ())
    config = (load_config({}) | {"profile": "prod", "chart_gate_mode": "record",
                                 TREND_ENABLED_KEY: True})
    r = read_drive(now=NOW, series=_drive_bars(), config=config, drive_log=None,
                   venue_is_remote=False, chart=ChartInput(tape(good, NOW), "webull"))
    assert r.fires is False and r.trend is None and "prod" in r.why
