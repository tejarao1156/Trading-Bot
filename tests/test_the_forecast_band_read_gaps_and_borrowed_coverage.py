"""The forecast band read the overnight gap and printed coverage it never measured.

Three findings (BLIND-RUN-BCD-W3 survivors 35, 37, 45), one module.

**35.** `forecast_from_bars` took its volatility over the raw 5-day series.
Every overnight gap counted as one five-minute move and the forming bar was
read as though it had closed. Measured on the captured 2026-08-31..09-04 series
(390 real five-minute bars): 1-minute volatility 0.000858 raw against 0.000787
prepared the way `read_regime` already prepares it, a ratio of 1.090. The
5-minute band printed +/-0.96% where the fitted model says +/-0.88%, still
labelled "held 77.6% out of sample". That coverage was measured on a gap-free
estimator, so the label described a different band.

**37.** Nothing ran `forecast_from_bars` on a real series or with
`interval_s`. Deleting the sqrt(5) rescale, or passing `interval_s=None`, left
the suite green while every band grew about 2.24x wider.

**45.** `band_for` clamped a horizon outside 5-60 min to the edge multiplier
and still returned that edge's measured coverage. `band_for(horizon_min=240)`
printed "held 77.4% out of sample" for a horizon nobody verified. Any nominal
other than 0.80 or 0.90 silently used one of those two multipliers and printed
the requested level: 0.95 and 0.90 gave the same +/-1.51% band.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import math
from pathlib import Path

import httpx
import pytest
import respx

from tbot.compute.forecast import (
    COVERAGE,
    HORIZONS,
    band_for,
    forecast_from_bars,
    trailing_volatility,
)
from tbot.data.bars import Bar, BarSeries, parse_sa_candles
from tbot.market_calendar import ET

FIXTURE = Path(__file__).parent / "fixtures" / "tsla_5m_20260904.json.gz"
# The instant the capture's last bar (15:55) closed.
CAPTURED_AT = dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET)


@pytest.fixture(scope="module")
def series() -> BarSeries:
    return parse_sa_candles(json.loads(gzip.open(FIXTURE, "rb").read()),
                            "TSLA", "5m")


def _prepared_one_minute(s: BarSeries, now: dt.datetime) -> float:
    """What the fitted model was verified on, computed independently."""
    ready = s.regular_session().closed_only(now).gap_adjusted()
    vol = trailing_volatility(ready.closes())
    assert vol is not None
    return vol / math.sqrt(300.0 / 60.0)


def _spike(after: Bar, ts: dt.datetime, move: float = 0.05) -> Bar:
    """A bar that opens where the last one closed and moves `move` inside."""
    return Bar(ts=ts, open=after.close, high=after.close * (1 + move),
               low=after.close, close=after.close * (1 + move), volume=1.0)


# ------------------------------------------------------------- finding 35
def test_an_overnight_gap_is_not_read_as_a_five_minute_move(series):
    raw = trailing_volatility(series.closes()) / math.sqrt(5)
    want = _prepared_one_minute(series, CAPTURED_AT)
    # The fixture really does carry gaps worth measuring, or this proves nothing.
    assert raw / want == pytest.approx(1.090, abs=0.005)

    band = forecast_from_bars(series.bars, now=CAPTURED_AT, interval_s=300)
    assert band is not None
    assert band.volatility == pytest.approx(want, rel=1e-12), (
        f"the band was built on {band.volatility:.6f}; the gap-free estimator "
        f"its coverage was measured on gives {want:.6f}")
    assert band.fraction == pytest.approx(11.2 * want, rel=1e-12)


def test_the_bar_still_forming_does_not_move_the_band(series):
    # Tuesday 2026-09-08 (Monday is Labor Day), two minutes into the first bar.
    ts = dt.datetime(2026, 9, 8, 9, 30, tzinfo=ET)
    now = dt.datetime(2026, 9, 8, 9, 32, tzinfo=ET)
    bars = [*series.bars, _spike(series.bars[-1], ts)]

    band = forecast_from_bars(bars, now=now, interval_s=300)
    assert band is not None
    assert band.volatility == pytest.approx(
        _prepared_one_minute(series, CAPTURED_AT), rel=1e-12), (
        "a bar whose close is still moving was read as a closed five-minute move")
    # The spot is still the newest print: the price the band is centred on is
    # what TSLA trades at now, not where the last closed bar ended.
    assert band.spot == pytest.approx(bars[-1].close)


def test_an_after_hours_print_does_not_move_the_band(series):
    ts = dt.datetime(2026, 9, 4, 16, 30, tzinfo=ET)
    now = dt.datetime(2026, 9, 4, 20, 0, tzinfo=ET)
    bars = [*series.bars, _spike(series.bars[-1], ts)]

    band = forecast_from_bars(bars, now=now, interval_s=300)
    assert band is not None
    assert band.volatility == pytest.approx(
        _prepared_one_minute(series, CAPTURED_AT), rel=1e-12), (
        "an extended-hours bar was read into a model fitted on 09:30-16:00")


def test_a_forecast_needs_real_bars_and_says_unknown_otherwise():
    """Anything without a timestamp cannot be session-filtered or gap-adjusted.

    ``None`` -- rendered as "unknown" -- rather than falling back to the raw
    closes, which is the estimator finding 35 removed.
    """
    class CloseOnly:
        def __init__(self, c):
            self.close = c
    assert forecast_from_bars([CloseOnly(100.0 + i % 3) for i in range(50)],
                              interval_s=300) is None


# ------------------------------------------------------------- finding 37
def test_a_five_minute_series_is_rescaled_before_the_band_is_built(series):
    ready = series.regular_session().closed_only(CAPTURED_AT).gap_adjusted()
    five_min = trailing_volatility(ready.closes())
    band = forecast_from_bars(series.bars, now=CAPTURED_AT, interval_s=300)
    assert band is not None
    assert band.volatility == pytest.approx(five_min / math.sqrt(5), rel=1e-12), (
        "5-minute movement fed a model fitted on 1-minute movement; every band "
        "is sqrt(5) = 2.24x too wide")


def test_an_unlabelled_series_is_rescaled_by_its_own_spacing_not_treated_as_one_minute(
        series):
    """``interval_s=None`` used to mean "no rescale", i.e. a guess of 1 minute.

    A caller that dropped the argument widened every band 2.24x in silence.
    The bars carry their own spacing, which is the true interval of any series
    with one uninterrupted pair, and that is what is used now.
    """
    labelled = forecast_from_bars(series.bars, now=CAPTURED_AT, interval_s=300)
    unlabelled = forecast_from_bars(series.bars, now=CAPTURED_AT)
    assert labelled is not None and unlabelled is not None
    assert unlabelled.volatility == pytest.approx(labelled.volatility, rel=1e-12)


def test_a_one_minute_series_is_not_rescaled(series):
    """The other direction: the rescale must not touch data already at 1 min."""
    step = dt.timedelta(minutes=1)
    t0 = dt.datetime(2026, 9, 4, 10, 0, tzinfo=ET)
    closes = series.closes()[:60]
    bars = [Bar(ts=t0 + i * step, open=c, high=c, low=c, close=c, volume=1.0)
            for i, c in enumerate(closes)]
    now = t0 + 61 * step
    band = forecast_from_bars(bars, now=now)
    assert band is not None
    assert band.volatility == pytest.approx(trailing_volatility(closes),
                                            rel=1e-12)


@respx.mock
def test_the_cycle_publishes_the_one_minute_equivalent_to_the_dashboard(
        tmp_path, series):
    """The call site in `run_once`, not only the function.

    `/api/forecast` reads `DashboardState.forecast`, which only the dashboard
    block of `run_once` writes. A wrong interval there reaches every band.
    """
    from tbot.app import build
    from tbot.data.sources import CHAIN_SOURCES, NEWS_SOURCES

    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(404))
    respx.route().mock(return_value=httpx.Response(404))

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.dashboard.regime_reader = None
        app.dashboard.intraday = series
        app.run_once(dt.datetime(2026, 9, 4, 20, 30, tzinfo=dt.UTC))
        band = app.dashboard.forecast
        assert band is not None, "the cycle published no band from 390 bars"
        assert band.volatility == pytest.approx(
            _prepared_one_minute(series, CAPTURED_AT), rel=1e-12)
    finally:
        app.close()


# ------------------------------------------------------------- finding 45
def test_a_horizon_beyond_the_fitted_range_borrows_no_coverage():
    for h in (240.0, 61.0, 4.0, 1.0):
        assert band_for(spot=100.0, volatility=0.001, horizon_min=h) is None, (
            f"a {h:g}-minute band reused an edge's multiplier and printed its "
            f"coverage; no horizon outside {HORIZONS[0]:g}-{HORIZONS[-1]:g} "
            f"min was ever verified")


def test_an_unfitted_nominal_is_not_printed_over_a_fitted_band():
    for nominal in (0.95, 0.85, 0.50, 0.99):
        assert band_for(spot=100.0, volatility=0.001, nominal=nominal) is None, (
            f"{nominal:.0%} was printed over a band fitted for 80% or 90%")


def test_every_band_the_page_asks_for_is_still_served():
    """Requirement zero: `/api/forecast` asks HORIZONS x {0.80, 0.90}.

    Every one of those must still come back, with its measured coverage, and
    an interpolated horizon inside the fitted range must still be served
    without one.
    """
    for h in HORIZONS:
        for i, nominal in enumerate((0.80, 0.90)):
            b = band_for(spot=100.0, volatility=0.001, horizon_min=h,
                         nominal=nominal)
            assert b is not None
            assert b.realised == COVERAGE[h][i]
    inside = band_for(spot=100.0, volatility=0.001, horizon_min=22.0)
    assert inside is not None and inside.realised is None
    edge = band_for(spot=100.0, volatility=0.001, horizon_min=60)
    assert edge is not None and edge.realised == COVERAGE[60.0][0]
