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

# The instant the capture's last bar closed. `read_regime` takes a clock, since
# a chart read depends on which bar has finished and on whether the series still
# describes this market, and neither is a property of the series alone. Every
# fixture read here is therefore taken at the moment the fixture was current --
# without it these assert what the chart says about a week-old file.
CAPTURED_AT = dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET)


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
    assert read_regime(series.regular_session(), now=CAPTURED_AT).is_known
    assert not read_regime(wrong.regular_session(), now=CAPTURED_AT).is_known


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
    regime = read_regime(series.regular_session(), now=CAPTURED_AT)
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


# ---------------------------------------- overnight gaps and the indicators
def test_an_overnight_gap_is_not_an_intraday_move():
    """RSI and MACD were fed session boundaries as ordinary five-minute bars.

    `regular_session()` filters out the overnight hours and hands what is left
    to the indicators as one contiguous stream, so 15:55 on one day is followed
    by 09:30 on the next as though five minutes had passed. Measured on the
    live feed 2026-09-08: three boundaries in 312 bars carrying +2.63%, -3.77%
    and +0.90%, against a median real five-minute move of 0.104% -- the largest
    is about 36 times an ordinary bar.

    Both indicators are recursive, so each spike propagates forward through
    every later reading. Every directional read the chart produced was an
    artefact of it, including the one behind the three trades on 2026-09-08.

    Gap adjustment removes the jump and keeps every intraday move, which is what
    these indicators are measuring in the first place.
    """
    import datetime as dt

    from tbot.data.bars import Bar, BarSeries
    from tbot.market_calendar import ET

    def bar(day, hh, mm, close):
        return Bar(ts=dt.datetime(2026, 9, day, hh, mm, tzinfo=ET), open=close,
                   high=close, low=close, close=close, volume=1.0)

    # Two sessions with a -4% overnight gap between them.
    raw = BarSeries("TSLA", "5m", [
        bar(8, 15, 45, 100.0), bar(8, 15, 50, 101.0), bar(8, 15, 55, 100.0),
        bar(9, 9, 30, 96.0), bar(9, 9, 35, 97.0), bar(9, 9, 40, 96.0),
    ])

    closes = raw.closes()
    jump = (closes[3] - closes[2]) / closes[2]
    assert jump < -0.03, "the fixture does not contain the gap it is about"

    adj = raw.gap_adjusted().closes()
    step = (adj[3] - adj[2]) / adj[2]
    assert abs(step) < 1e-9, f"the boundary still carries a {step:.2%} jump"

    # Every intraday move is preserved exactly.
    for i in (1, 2, 4, 5):
        raw_move = closes[i] - closes[i - 1]
        adj_move = adj[i] - adj[i - 1]
        if i != 3:
            assert abs(raw_move - adj_move) < 1e-9, f"bar {i} was distorted"


def test_gap_adjustment_never_changes_the_latest_price():
    """The adjustment is for indicators only and must not reach a price.

    Anchoring on the most recent bar means the newest close is untouched, so a
    caller that reads the last price off an adjusted series gets the real one.
    Every earlier bar is shifted instead.
    """
    import datetime as dt

    from tbot.data.bars import Bar, BarSeries
    from tbot.market_calendar import ET

    def bar(day, hh, close):
        return Bar(ts=dt.datetime(2026, 9, day, hh, 0, tzinfo=ET), open=close,
                   high=close, low=close, close=close, volume=1.0)

    raw = BarSeries("TSLA", "5m", [bar(8, 15, 100.0), bar(9, 10, 96.0)])
    assert raw.gap_adjusted().bars[-1].close == 96.0


def test_a_series_with_no_boundary_is_returned_unchanged():
    """No gap, no adjustment. The identity case must cost nothing."""
    import datetime as dt

    from tbot.data.bars import Bar, BarSeries
    from tbot.market_calendar import ET

    bars = [Bar(ts=dt.datetime(2026, 9, 8, 10, m, tzinfo=ET), open=100.0,
                high=100.0, low=100.0, close=100.0 + m, volume=1.0)
            for m in (0, 5, 10)]
    raw = BarSeries("TSLA", "5m", bars)
    assert raw.gap_adjusted().closes() == raw.closes()


def test_the_chart_reads_a_gap_adjusted_series():
    """The fix is only worth anything if `read_regime` actually uses it."""
    import inspect

    import tbot.compute.regime as regime_mod

    src = inspect.getsource(regime_mod.read_regime)
    assert "gap_adjusted" in src, \
        "read_regime still feeds raw session boundaries to RSI and MACD"


# ------------------------------------------------- the bar that has not closed
def test_the_chart_read_a_bar_that_had_not_closed_yet(series):
    """Signals fire on a bar's close and fill on the next.

    The permitted source re-fetches its 5D window while the market is open, so
    during a session the newest row is a partial bar whose high, low and close
    are still moving. `read_regime` took its RSI, its MACD histogram and its
    crossover flag from that row, which is a same-bar fill in another costume:
    the number it produces is not the number the bar will end on, and by the
    time it is final the moment has passed. `shift_for_execution` exists to
    prevent precisely this and had no caller anywhere in the tree.

    Measured as an invariant rather than a value: what the still-forming bar
    happens to be doing must not reach the chart at all. Here it is doing
    something extreme, so pre-fix the two reads differ by 5 RSI points.
    """
    regular = series.regular_session()
    forming = regular.bars[-1]                      # 15:55, closes at 16:00
    two_minutes_in = dt.datetime(2026, 9, 4, 15, 57, tzinfo=ET)

    spiked = BarSeries("TSLA", "5m", [
        *regular.bars[:-1],
        Bar(ts=forming.ts, open=forming.open, high=forming.close * 1.05,
            low=forming.low, close=forming.close * 1.05,
            volume=forming.volume)])

    honest = read_regime(regular, now=two_minutes_in)
    tampered = read_regime(spiked, now=two_minutes_in)
    assert honest.is_known and tampered.is_known
    assert honest.rsi == tampered.rsi, \
        "the forming bar reached the chart; its close is not final"
    assert honest.macd_histogram == tampered.macd_histogram
    assert honest.just_crossed == tampered.just_crossed
    assert honest.bars_used == 389, "the 15:55 bar has not closed at 15:57"

    # And once it has closed, it counts -- the rule is a delay, not a deletion.
    after = read_regime(regular, now=dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET))
    assert after.bars_used == 390


def test_closed_only_drops_the_forming_bar_and_nothing_else(series):
    """The trim is one bar during a session and none outside it."""
    regular = series.regular_session()
    assert regular.interval_s() == 300.0

    mid = dt.datetime(2026, 9, 4, 15, 57, tzinfo=ET)
    assert len(regular.closed_only(mid)) == 389
    # Exactly at the close, the bar is complete: [T, T+interval) is half-open.
    assert len(regular.closed_only(dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET))) == 390
    assert len(regular.closed_only(dt.datetime(2026, 9, 8, 9, 0, tzinfo=ET))) == 390

    with pytest.raises(ValueError):
        regular.closed_only(dt.datetime(2026, 9, 4, 15, 57))


# ------------------------------------------ staleness measured on the bar clock
def test_a_series_that_stopped_advancing_read_as_fresh(series):
    """The staleness bound measured the fetch, so a stalled feed looked healthy.

    The loop caches bars and bounds the cache at 900 seconds of *fetch* age. A
    vendor that keeps answering 200 with a window that has stopped advancing
    resets that clock on every cycle, so the chart reads as perfectly fresh
    while its newest bar is hours behind the market -- which is the shape of
    outage this source has already shown: a single 400 at 04:19 and 200s again
    minutes later, with nothing in the response to say the content had frozen.

    Measured on the bar clock instead, against the exchange calendar.
    """
    regular = series.regular_session()               # newest bar 09-04 15:55

    # Half an hour into a session with nothing new since the previous close.
    # 2026-09-07 is Labor Day, so the next session is Tuesday the 8th.
    stalled = dt.datetime(2026, 9, 8, 10, 0, tzinfo=ET)
    assert regular.missed_bars(stalled) == 6
    absent = read_regime(regular, now=stalled)
    assert not absent.is_known, "a chart from a frozen feed is not a chart"
    assert absent.rsi is None and absent.macd_histogram is None
    assert "missing" in " ".join(absent.notes)
    # The reason must be the real one. An operator told "not enough bars" while
    # the feed is frozen is being pointed at the wrong fault.
    assert "missing" in absent.describe()

    # Live check of the same path, 2026-09-09 02:05 ET: the source returned 312
    # bars with the newest at 2026-09-08 15:55, and this read 0 missing and a
    # readable chart -- nothing was due to print. The identical series read at
    # 11:00 the next morning reports 18 missing and an absent chart.


def test_bar_staleness_counts_session_time_not_wall_clock(series):
    """Nothing prints overnight, so nothing is missing overnight.

    A wall-clock bound would mark the chart absent every evening and all
    weekend, when the 15:55 bar is simply the last thing that traded. The count
    is elapsed *session* time from the exchange calendar, which is also why a
    holiday costs nothing: 2026-09-07 is Labor Day.
    """
    regular = series.regular_session()               # newest bar 09-04 15:55
    for when in (dt.datetime(2026, 9, 4, 20, 0, tzinfo=ET),      # that evening
                 dt.datetime(2026, 9, 6, 12, 0, tzinfo=ET),      # the Sunday
                 dt.datetime(2026, 9, 7, 12, 0, tzinfo=ET),      # Labor Day
                 dt.datetime(2026, 9, 8, 9, 29, tzinfo=ET)):     # before open
        assert regular.missed_bars(when) == 0, when
        assert read_regime(regular, now=when).is_known, when


def test_a_short_stall_inside_a_session_is_tolerated_and_a_long_one_is_not():
    """Three bars, matching the 900-second bound the loop already uses.

    Fifteen minutes of a five-minute series is three of its rows missing and a
    market that has probably not moved far. An hour is twelve, and the RSI it
    produces is about a market that has gone.
    """
    from tbot.compute.regime import MAX_MISSED_BARS

    last = dt.datetime(2026, 9, 4, 15, 25, tzinfo=ET)            # closes 15:30
    one = BarSeries("TSLA", "5m", [Bar(ts=last, open=1.0, high=1.0, low=1.0,
                                       close=1.0, volume=1.0)])
    assert MAX_MISSED_BARS == 3
    assert one.missed_bars(dt.datetime(2026, 9, 4, 15, 29, tzinfo=ET)) == 0
    assert one.missed_bars(dt.datetime(2026, 9, 4, 15, 40, tzinfo=ET)) == 2
    assert one.missed_bars(dt.datetime(2026, 9, 4, 15, 45, tzinfo=ET)) == 3
    assert one.missed_bars(dt.datetime(2026, 9, 4, 15, 56, tzinfo=ET)) == 5

    # Far enough back and the calendar walk is skipped: every threshold a
    # caller could set is already passed, so the exact figure buys nothing.
    assert one.missed_bars(dt.datetime(2027, 9, 4, 15, 56, tzinfo=ET)) > 1000


def test_an_unknown_interval_is_not_guessed_at():
    """A wrong interval would silently mis-decide which bar has closed.

    The label is the first source and the series' own shortest step is the
    second. With neither -- one bar and a label nothing can parse -- the answer
    is None and both bar-clock rules stand aside rather than trimming or
    ageing on a number nobody established.
    """
    bar = Bar(ts=dt.datetime(2026, 9, 4, 15, 25, tzinfo=ET), open=1.0, high=1.0,
              low=1.0, close=1.0, volume=1.0)
    unknown = BarSeries("TSLA", "session", [bar])
    assert unknown.interval_s() is None
    now = dt.datetime(2026, 9, 4, 15, 26, tzinfo=ET)
    assert len(unknown.closed_only(now)) == 1
    assert unknown.missed_bars(now) == 0

    # Two bars are enough to establish it without a usable label.
    pair = BarSeries("TSLA", "session", [
        bar, Bar(ts=bar.ts + dt.timedelta(minutes=5), open=1.0, high=1.0,
                 low=1.0, close=1.0, volume=1.0)])
    assert pair.interval_s() == 300.0
