"""Intraday bars, and the timezone trap that made them look empty.

The fixture is a real ``stockanalysis.com`` response captured 2026-09-08: 390
five-minute candles covering the five sessions 2026-08-31 through 2026-09-04.
Nothing here is hand-written price data, because a hand-written fixture is
exactly how a source can pass every test while the live path is unusable.
"""
import datetime as dt
import gzip
import json
import math
from pathlib import Path

import httpx
import pytest
import respx

from tbot.compute.indicators import MACD_WARMUP, RSI_WARMUP, macd, rsi
from tbot.compute.regime import Momentum, read_regime
from tbot.data.bars import (
    SA_INTRADAY_RANGE,
    Bar,
    BarSeries,
    StockAnalysisIntradayClient,
    eastern_from_vendor_epoch,
    parse_sa_candles,
)
from tbot.market_calendar import ET, expected_bar_count

FIXTURE = Path(__file__).parent / "fixtures" / "tsla_5m_20260904.json.gz"
CHART_HOST = "https://stockanalysis.com/api/charts"

# Measured from the capture: five full sessions, no early close among them.
SESSIONS = [dt.date(2026, 8, 31), dt.date(2026, 9, 1), dt.date(2026, 9, 2),
            dt.date(2026, 9, 3), dt.date(2026, 9, 4)]


@pytest.fixture(scope="session")
def candles() -> dict:
    return json.loads(gzip.open(FIXTURE, "rb").read())


@pytest.fixture
def series(candles) -> BarSeries:
    return parse_sa_candles(candles, "TSLA", "5m")


def _mock(payload, status=200):
    respx.get(url__startswith=CHART_HOST).mock(
        return_value=httpx.Response(status, json=payload))
    return StockAnalysisIntradayClient()


# --------------------------------------------------------------- the trap
def test_vendor_epoch_is_eastern_wall_clock_not_utc():
    """EC-BARS-TZ. The regression this whole client exists to avoid.

    ``stockanalysis.com`` stamps a bar with the Eastern wall-clock time encoded
    as though it were UTC. 1788514200 is the 2026-09-04 opening bar. Read as a
    UTC instant it is 05:30 Eastern -- pre-market, four hours early, and on a
    winter date five.
    """
    ts = eastern_from_vendor_epoch(1788514200)
    assert ts.tzinfo is not None
    assert ts.astimezone(ET).strftime("%Y-%m-%d %H:%M") == "2026-09-04 09:30"
    assert ts.utcoffset() == dt.timedelta(hours=-4)
    naive_utc = dt.datetime.fromtimestamp(1788514200, dt.UTC)
    assert naive_utc.astimezone(ET).hour == 5, "the mistake this guards against"


def test_reading_the_epoch_as_utc_silently_deletes_the_chart_read(series, candles):
    """EC-BARS-TZ, measured end to end rather than asserted.

    The naive reading does not fail loudly. It keeps 150 of 390 bars -- the ones
    whose vendor wall clock happens to land after 13:30 -- which is below the
    260 the regime needs, so ``read_regime`` reports an unknown chart and the
    decision path falls back to ``chart: 1.0, "no chart read"``. A 200 response,
    no exception, and no indicators.
    """
    wrong = BarSeries("TSLA", "5m", [
        Bar(ts=dt.datetime.fromtimestamp(r["t"], dt.UTC), open=r["o"], high=r["h"],
            low=r["l"], close=r["c"], volume=r["v"]) for r in candles["data"]])

    assert len(series.regular_session()) == 390
    assert len(wrong.regular_session()) == 150
    assert read_regime(series.regular_session()).is_known
    assert not read_regime(wrong.regular_session()).is_known


def test_eastern_epoch_tracks_daylight_time_rather_than_a_fixed_offset():
    """A fixed -4 would be an hour wrong for four months of the year.

    1767312000 is the 2026-01-02 daily bar and 1751328000 the 2025-07-01 one.
    Both read 00:00:00 as UTC, which a true UTC instant could not do across a
    daylight-time change; both must come back as Eastern midnight.
    """
    winter = eastern_from_vendor_epoch(1767312000)
    summer = eastern_from_vendor_epoch(1751328000)
    assert winter.strftime("%Y-%m-%d %H:%M") == "2026-01-02 00:00"
    assert summer.strftime("%Y-%m-%d %H:%M") == "2025-07-01 00:00"
    assert winter.utcoffset() == dt.timedelta(hours=-5)
    assert summer.utcoffset() == dt.timedelta(hours=-4)


# --------------------------------------------------------------- the shape
def test_the_capture_is_five_whole_sessions_of_five_minute_bars(series):
    assert len(series) == 390
    assert series.interval == "5m"
    gaps = {(b.ts - a.ts).total_seconds()
            for a, b in zip(series.bars, series.bars[1:], strict=False)}
    assert 300.0 in gaps
    assert min(gaps) == 300.0, "no bar closer together than five minutes"
    per_day: dict[dt.date, int] = {}
    for b in series.bars:
        per_day[b.ts.date()] = per_day.get(b.ts.date(), 0) + 1
    assert sorted(per_day) == SESSIONS
    for day, n in per_day.items():
        assert n == expected_bar_count(day), f"{day} is not a whole session"


def test_every_bar_is_inside_the_regular_session(series):
    """This source carries no pre- or post-market rows, so nothing is dropped.

    If that ever changes, ``regular_session()`` must still be the thing the
    regime reads, and this test will say so by failing.
    """
    assert len(series.regular_session()) == len(series)
    assert series.bars[0].session_time == dt.time(9, 30)
    assert series.bars[-1].session_time == dt.time(15, 55)


def test_every_timestamp_is_timezone_aware_and_ordered(series):
    assert all(b.ts.tzinfo is not None for b in series.bars)
    assert series.bars == sorted(series.bars, key=lambda b: b.ts)


def test_the_ohlc_is_internally_consistent(series):
    for b in series.bars:
        assert b.low <= b.open <= b.high
        assert b.low <= b.close <= b.high
        assert b.volume > 0


def test_the_prices_are_in_the_measured_range_for_the_week(series):
    """A sanity band, not a fit. TSLA closed 2026-09-04 at 354.08."""
    closes = series.closes()
    assert 300.0 < min(closes) < max(closes) < 450.0
    assert series.bars[-1].close == pytest.approx(353.90, abs=0.01)


# ------------------------------------------------------ honesty of the parse
def test_a_bar_with_no_close_is_dropped_not_carried_forward():
    payload = {"status": 200, "data": [
        {"t": 1788514200, "o": 361.94, "h": 364.68, "l": 360.76, "c": 363.7, "v": 4418189},
        {"t": 1788514500, "o": None, "h": None, "l": None, "c": None, "v": None},
        {"t": 1788514800, "o": 360.0, "h": 361.0, "l": 359.0, "c": 360.5, "v": 1000},
    ]}
    s = parse_sa_candles(payload, "TSLA", "5m")
    assert len(s) == 2
    assert [b.close for b in s.bars] == [363.7, 360.5]


def test_a_missing_volume_becomes_nan_never_zero():
    """Unknown is not zero. Zero volume reads as "nothing traded", which is a
    claim; ``nan`` propagates and refuses to let anything estimate from it."""
    payload = {"status": 200, "data": [
        {"t": 1788514200, "o": 361.94, "h": 364.68, "l": 360.76, "c": 363.7},
    ]}
    s = parse_sa_candles(payload, "TSLA", "5m")
    assert math.isnan(s.bars[0].volume)
    assert s.bars[0].volume != 0


def test_a_missing_high_or_low_falls_back_to_the_close_not_to_zero():
    payload = {"status": 200, "data": [
        {"t": 1788514200, "c": 363.7, "v": 10},
    ]}
    b = parse_sa_candles(payload, "TSLA", "5m").bars[0]
    assert (b.open, b.high, b.low, b.close) == (363.7, 363.7, 363.7, 363.7)


def test_a_malformed_row_is_skipped_rather_than_raising():
    payload = {"status": 200, "data": [
        "not a row",
        {"t": "not a number", "c": 1.0},
        {"t": 1788514200, "c": "not a price"},
        {"t": 1788514500, "c": 360.5, "v": 1000},
    ]}
    s = parse_sa_candles(payload, "TSLA", "5m")
    assert len(s) == 1
    assert s.bars[0].close == 360.5


# ------------------------------------------------------------- the client
@respx.mock
def test_the_client_returns_bars_for_a_good_response(candles):
    client = _mock(candles)
    s = client.fetch("TSLA", interval="5m")
    assert s is not None
    assert len(s) == 390
    assert respx.calls.last.request.url.path == "/api/charts/s/tsla/5D/c"


@respx.mock
def test_the_interval_selects_the_range_and_the_symbol_is_lowercased(candles):
    client = _mock(candles)
    client.fetch("TSLA", interval="1m")
    assert respx.calls.last.request.url.path == "/api/charts/s/tsla/1D/c"
    assert SA_INTRADAY_RANGE == {"1m": "1D", "5m": "5D"}


@respx.mock
def test_an_unsupported_interval_returns_none_rather_than_a_different_one(candles):
    """The sibling /history endpoint accepts ``period=Minute`` and answers with
    daily rows regardless. Silently substituting a resolution is worse than
    having none, so an interval this source cannot serve is refused."""
    client = _mock(candles)
    assert client.fetch("TSLA", interval="15m") is None
    assert client.fetch("TSLA", interval="1d") is None
    assert not respx.calls, "no request should be made at all"


@respx.mock
def test_a_non_200_returns_none_and_does_not_raise():
    respx.get(url__startswith=CHART_HOST).mock(return_value=httpx.Response(503))
    assert StockAnalysisIntradayClient().fetch("TSLA") is None


@respx.mock
def test_an_error_body_under_a_200_is_not_treated_as_data():
    """The API answers ``{"status":400,"message":"Unknown error"}`` for every
    range it does not serve. The body's own status is what counts."""
    respx.get(url__startswith=CHART_HOST).mock(
        return_value=httpx.Response(200, json={"status": 400, "message": "Unknown error"}))
    assert StockAnalysisIntradayClient().fetch("TSLA") is None


@respx.mock
def test_unparseable_json_returns_none():
    respx.get(url__startswith=CHART_HOST).mock(
        return_value=httpx.Response(200, text="<html>not json</html>"))
    assert StockAnalysisIntradayClient().fetch("TSLA") is None


@respx.mock
def test_an_empty_series_returns_none_rather_than_an_empty_one():
    respx.get(url__startswith=CHART_HOST).mock(
        return_value=httpx.Response(200, json={"status": 200, "data": []}))
    assert StockAnalysisIntradayClient().fetch("TSLA") is None


@respx.mock
def test_a_transport_failure_returns_none_and_does_not_raise():
    respx.get(url__startswith=CHART_HOST).mock(
        side_effect=httpx.ConnectTimeout("no route"))
    assert StockAnalysisIntradayClient().fetch("TSLA") is None


# -------------------------------------------------- the point of the exercise
def test_macd_and_rsi_actually_compute_from_these_bars(series):
    """The blocker was never the indicators; it was that nothing fed them.

    Values are asserted as ranges and internal identities, not as remembered
    figures -- ``test_indicators.py`` already checks the arithmetic against an
    independent Wilder implementation.
    """
    closes = series.regular_session().closes()
    assert len(closes) > max(RSI_WARMUP, MACD_WARMUP)

    r = rsi(closes, 14)
    latest_rsi = next(v for v in reversed(r) if v is not None)
    assert 0.0 <= latest_rsi <= 100.0
    assert sum(1 for v in r if v is not None) == len(closes) - RSI_WARMUP

    m = macd(closes)
    line = next(v for v in reversed(m.macd) if v is not None)
    signal = next(v for v in reversed(m.signal) if v is not None)
    hist = next(v for v in reversed(m.histogram) if v is not None)
    assert hist == pytest.approx(line - signal, abs=1e-9)
    assert all(v is None for v in m.histogram[:MACD_WARMUP])


def test_the_regime_is_readable_from_one_fetch_of_this_source(series):
    """A single 5D call must be enough, because this source cannot give more.

    390 bars against the 260 the regime requires is 130 of headroom and no
    more. If the vendor ever shortens the window, this fails rather than
    quietly returning to a neutral chart factor.
    """
    regime = read_regime(series.regular_session())
    assert regime.is_known
    assert regime.momentum is not Momentum.UNKNOWN
    assert regime.bars_used == 390
    assert regime.rsi is not None
    assert regime.macd_histogram is not None
    factor, why = regime.factor("up")
    assert 0.0 < factor < 2.0
    assert why


# ------------------------------------------------------------------- live
@pytest.mark.network
def test_live_fetch_returns_a_readable_chart():
    """Run against the real source: a fixture that passes proves nothing about
    a live path. Deselect with ``-m 'not network'``."""
    client = StockAnalysisIntradayClient()
    try:
        s = client.fetch("TSLA", interval="5m")
    finally:
        client.close()
    assert s is not None
    # The five-day window is 390 bars on a normal week and 235 after a holiday
    # Monday, so this asserts what the regime reader actually needs rather than
    # a full week. It read 260 and failed on 2026-09-08 for that reason -- a
    # real market condition, not a defect, but the chart was then unavailable
    # all session because the warm-up demanded more than the source can supply.
    from tbot.compute.regime import MIN_BARS
    assert len(s) >= MIN_BARS, f"{len(s)} bars is below the {MIN_BARS} needed"
    assert all(b.ts.tzinfo is not None for b in s.bars)
    assert len(s.regular_session()) == len(s)
    assert read_regime(s.regular_session()).is_known
