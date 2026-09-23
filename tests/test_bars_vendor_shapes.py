"""The stockanalysis.com bar clients against bodies the live feed has not sent yet.

Three findings from the 2026-09-22 blind audit (REST 21, 22, 34), each with a
regression test named after the mistake:

* A 200 whose body had the wrong shape raised out of a client documented as
  never raising, which cleared the regime and the intraday series every cycle.
* ``gap_adjusted`` read a hole in the vendor's bars as a session boundary and a
  duplicated stamp as "no boundaries at all".
* The daily closes threw each row's date away and trusted the vendor's row
  order, so a stalled or reordered baseline was indistinguishable from a
  current one.

The happy-path shapes here are copied from a live response of the daily
endpoint taken 2026-09-23 12:00 ET: rows newest-first, ``t`` an ISO date, the
newest row the previous session (2026-09-22) during the 09-23 session.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.bars import (
    Bar,
    BarSeries,
    StockAnalysisBarClient,
    StockAnalysisIntradayClient,
    parse_sa_candles,
)
from tbot.market_calendar import ET

DAILY_HOST = "https://stockanalysis.com/api/symbol/s/"
CHART_HOST = "https://stockanalysis.com/api/charts"

# Mid-session on Wednesday 2026-09-23, the moment the live shape was captured.
MIDDAY_0923 = dt.datetime(2026, 9, 23, 12, 0, tzinfo=ET)

# Verbatim values from the live capture, newest-first as the vendor sends them.
LIVE_ROWS = [
    {"t": "2026-09-22", "o": 379.069, "h": 380.42, "l": 372.88, "c": 378.9},
    {"t": "2026-09-21", "o": 371.635, "h": 378.36, "l": 371.07, "c": 375.3},
    {"t": "2026-09-18", "o": 369, "h": 370.9, "l": 360.751, "c": 364.27},
    {"t": "2026-09-17", "o": 367.48, "h": 374.12, "l": 363.22, "c": 366.2},
]
LIVE_OLDEST_FIRST = [366.2, 364.27, 375.3, 378.9]


def _daily(body, status=200):
    respx.get(url__startswith=DAILY_HOST).mock(
        return_value=httpx.Response(status, json=body))
    return StockAnalysisBarClient()


def _intraday(body, status=200):
    respx.get(url__startswith=CHART_HOST).mock(
        return_value=httpx.Response(status, json=body))
    return StockAnalysisIntradayClient()


def _bar(day, hh, mm, close):
    return Bar(ts=dt.datetime(2026, 9, day, hh, mm, tzinfo=ET), open=close,
               high=close, low=close, close=close, volume=1.0)


# ------------------------------------------------ REST-21: bad shapes raised
@pytest.mark.parametrize("body", [
    {"data": [{"t": "2026-09-22", "c": "n/a"}]},
    [1, 2],
    {"data": 5},
    {"data": [{"t": "2026-09-22", "c": [1]}]},
    "a string",
    None,
])
@respx.mock
def test_a_malformed_daily_body_under_a_200_raised_out_of_closes(body):
    """``closes()`` promised "an empty list on any failure" and raised instead.

    The parse sat outside the try, so a non-numeric close, a list at the JSON
    root or a non-list ``data`` raised ValueError, AttributeError or TypeError
    out of ``get_regime``. The handler then cleared both the regime and the
    intraday series, and because ``daily_at`` is stamped only on success the
    same failure repeated every cycle -- blocking the Opening Drive entry for as
    long as the vendor served one bad row.
    """
    assert _daily(body).closes("TSLA", now=MIDDAY_0923) == []


@respx.mock
def test_one_bad_daily_row_drops_that_row_not_the_whole_series():
    """Requirement zero: the guard must not throw the good rows away with it."""
    rows = [dict(LIVE_ROWS[0]), {"t": "2026-09-21", "c": "n/a"}, *LIVE_ROWS[2:]]
    got = _daily({"status": 200, "data": rows}).closes("TSLA", now=MIDDAY_0923)
    assert got == [366.2, 364.27, 378.9]


@pytest.mark.parametrize("body", [
    {"status": 200, "data": 5},
    {"status": 200, "data": "x"},
    {"status": 200, "data": {"c": 1}},
])
@respx.mock
def test_a_non_list_data_under_a_200_raised_out_of_the_never_raising_fetch(body):
    """``StockAnalysisIntradayClient.fetch`` is documented "Never raises".

    ``parse_sa_candles`` iterated ``data`` without checking it was a list, so
    ``{"status": 200, "data": 5}`` raised TypeError straight out of the fetch.
    """
    assert _intraday(body).fetch("TSLA") is None


def test_parse_sa_candles_on_a_non_dict_payload_is_empty_not_a_raise():
    assert parse_sa_candles([1, 2], "TSLA", "5m").bars == []


# --------------------------------- REST-22: holes and duplicates in the bars
def test_a_hole_in_the_vendor_bars_was_erased_as_a_session_boundary():
    """Three missing five-minute bars inside one session deleted a real move.

    A boundary was "any step longer than twice the shortest step", so bars at
    10:00 and 10:05 at 100 followed by 10:20 and 10:25 at 105 read the 15-minute
    hole as an overnight gap and shifted the first two up to 105: the +5
    intraday move vanished from the RSI and MACD input. A session boundary is a
    change of Eastern trading date; a hole inside one date is still intraday.
    """
    raw = BarSeries("TSLA", "5m", [
        _bar(8, 10, 0, 100.0), _bar(8, 10, 5, 100.0),
        _bar(8, 10, 20, 105.0), _bar(8, 10, 25, 105.0),
    ])
    assert raw.gap_adjusted().closes() == [100.0, 100.0, 105.0, 105.0]


def test_a_duplicated_timestamp_switched_off_gap_adjustment_for_the_whole_series():
    """One repeated stamp made the shortest step zero and returned the raw series.

    ``min(steps) <= 0`` bailed out unadjusted, putting every overnight gap back
    into the series -- the roughly 36x spike the method exists to remove.
    """
    raw = BarSeries("TSLA", "5m", [
        _bar(8, 15, 50, 100.0), _bar(8, 15, 55, 100.0),
        _bar(8, 15, 55, 100.0), _bar(9, 9, 30, 110.0),
    ])
    adj = raw.gap_adjusted().closes()
    assert adj[-1] == 110.0, "the newest price must stay the real one"
    assert adj == [110.0, 110.0, 110.0, 110.0], \
        f"the +10 overnight gap is still in the series: {adj}"


def test_a_real_overnight_gap_is_still_removed_after_the_boundary_change():
    """Both directions: the date rule must not stop a true boundary adjusting."""
    raw = BarSeries("TSLA", "5m", [
        _bar(8, 15, 50, 100.0), _bar(8, 15, 55, 101.0),
        _bar(9, 9, 30, 96.0), _bar(9, 9, 35, 97.0),
    ])
    assert raw.gap_adjusted().closes() == [95.0, 96.0, 96.0, 97.0]


def test_daily_bars_still_adjust_only_across_a_weekend():
    """A daily series changes date every bar; only the long step is a boundary."""
    def d(day, close):
        return Bar(ts=dt.datetime(2026, 9, day, 0, 0, tzinfo=ET), open=close,
                   high=close, low=close, close=close, volume=1.0)
    # Thu 17, Fri 18, Mon 21: the weekend is the only step over two days.
    raw = BarSeries("TSLA", "1d", [d(17, 100.0), d(18, 101.0), d(21, 101.0)])
    assert raw.gap_adjusted().closes() == raw.closes()


def test_a_duplicated_vendor_row_became_two_bars():
    """``parse_sa_candles`` sorted without deduplicating, so one stamp made two
    bars. The later row wins: a vendor re-emitting a bar is sending it newer."""
    rows = [
        {"t": 1788796800, "o": 1, "h": 1, "l": 1, "c": 100.0, "v": 1},
        {"t": 1788796800, "o": 1, "h": 1, "l": 1, "c": 101.0, "v": 2},
        {"t": 1788797100, "o": 1, "h": 1, "l": 1, "c": 102.0, "v": 3},
    ]
    s = parse_sa_candles({"status": 200, "data": rows}, "TSLA", "5m")
    assert [b.close for b in s.bars] == [101.0, 102.0]


# ------------------------- REST-34: the daily baseline's date was thrown away
@respx.mock
def test_the_live_daily_shape_still_parses_oldest_first():
    """Requirement zero, taken from the live capture: nothing legitimate is lost."""
    got = _daily({"status": 200, "data": LIVE_ROWS}).closes("TSLA",
                                                            now=MIDDAY_0923)
    assert got == LIVE_OLDEST_FIRST


@respx.mock
def test_reordered_daily_rows_were_reversed_into_the_wrong_order():
    """``closes()`` reversed the rows blind, trusting the vendor to be newest-first.

    Rows arriving oldest-first came out newest-first, and every volatility and
    momentum calculation that treats the last element as today was inverted
    with nothing raised. The rows carry their own date; sort by it.
    """
    got = _daily({"status": 200, "data": list(reversed(LIVE_ROWS))}).closes(
        "TSLA", now=MIDDAY_0923)
    assert got == LIVE_OLDEST_FIRST


@respx.mock
def test_a_stalled_daily_feed_read_as_current():
    """A vendor answering 200 with bars that stopped advancing looked fresh.

    Only the close was kept, so a series whose newest bar is a week old was
    indistinguishable from today's and ``app.py`` stamped it with fetch time.
    At noon on 09-23 the newest completed session is 09-22; a series ending
    09-17 is missing 09-18, 09-21 and 09-22, and is refused.
    """
    got = _daily({"status": 200, "data": LIVE_ROWS[3:]}).closes(
        "TSLA", now=MIDDAY_0923)
    assert got == []


@pytest.mark.parametrize(("now", "rows"), [
    # Mid-session: the newest bar is the previous session.
    (MIDDAY_0923, LIVE_ROWS),
    # Just after the close, before the vendor has published today's bar.
    (dt.datetime(2026, 9, 23, 16, 5, tzinfo=ET), LIVE_ROWS),
    # Before the open, the vendor still one session behind.
    (dt.datetime(2026, 9, 23, 8, 0, tzinfo=ET), LIVE_ROWS[1:]),
    # Monday morning after a weekend: Friday's bar is current.
    (dt.datetime(2026, 9, 21, 9, 0, tzinfo=ET), LIVE_ROWS[2:]),
    # The vendor includes today's forming bar.
    (MIDDAY_0923, [{"t": "2026-09-23", "c": 380.0}, *LIVE_ROWS]),
])
@respx.mock
def test_a_current_daily_series_is_never_refused_as_stale(now, rows):
    """Both directions: the freshness guard tolerates one session of vendor lag,
    weekends and today's partial bar, so it cannot refuse a working feed."""
    got = _daily({"status": 200, "data": rows}).closes("TSLA", now=now)
    assert got and got[-1] == float(rows[0]["c"])


@respx.mock
def test_a_daily_row_without_a_date_is_dropped_rather_than_placed_by_guess():
    rows = [dict(LIVE_ROWS[0]), {"c": 999.0}, *LIVE_ROWS[1:]]
    got = _daily({"status": 200, "data": rows}).closes("TSLA", now=MIDDAY_0923)
    assert got == LIVE_OLDEST_FIRST


@respx.mock
def test_a_naive_clock_is_an_error_not_a_guess():
    with pytest.raises(ValueError):
        _daily({"status": 200, "data": LIVE_ROWS}).closes(
            "TSLA", now=dt.datetime(2026, 9, 23, 12, 0))


@respx.mock
def test_closes_with_no_clock_uses_the_wall_clock_as_app_calls_it():
    """``app.get_regime`` calls ``closes(symbol)`` with no clock. That path must
    work: a row dated today is current at any wall-clock moment."""
    today = dt.datetime.now(ET).date().isoformat()
    got = _daily({"status": 200, "data": [{"t": today, "c": 1.0}]}).closes("TSLA")
    assert got == [1.0]
