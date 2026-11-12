"""STRATEGY-SPACE (3 Nov 2026): the DATED daily bars the daily signals read.

The live bot's daily source gave a list of closes with NO dates and no highs or lows, so the daily
signals (SMA crosses, RSI, Donchian, the weekly RSI) had nothing to run on. The accessor added to
``StockAnalysisBarClient`` returns dated open-high-low-close rows. Three honesty rules hold them:

* a row is a COMPLETED session only after that session's close (16:00 ET, or the early close from the
  exchange calendar); the vendor may carry the session still in progress, and an unfinished bar read as
  a finished one is a signal on a close that has not happened;
* a stalled or lagging series is refused with a reason, never served as current;
* with no dated source the daily specs are refused. Dates are never guessed.

The captured row shape is ``{"t": "2026-09-24", "o", "h", "l", "c", "a", "v", "ch"}`` (the closes
accessor reads the same body). Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import logging

import httpx
import pytest
import respx

from tbot.data.bars import DailyBar, StockAnalysisBarClient, _dated_daily_bars
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.strategy_space import live

DAILY_HOST = "https://stockanalysis.com/api/symbol/s/"

# Wednesday 4 Nov 2026, mid-session: the last COMPLETED session is Tuesday 3 Nov.
MIDDAY_WED = dt.datetime(2026, 11, 4, 12, 0, tzinfo=ET)

# The captured shape: newest first, every field the vendor sends.
ROWS = [
    {"t": "2026-11-04", "o": 410.0, "h": 418.5, "l": 408.2, "c": 415.1, "a": 415.1, "v": 41000000,
     "ch": 1.2},
    {"t": "2026-11-03", "o": 402.5, "h": 411.0, "l": 400.1, "c": 409.9, "a": 409.9, "v": 52000000,
     "ch": 0.8},
    {"t": "2026-11-02", "o": 398.0, "h": 404.7, "l": 395.3, "c": 402.4, "a": 402.4, "v": 47000000,
     "ch": 0.5},
    {"t": "2026-10-30", "o": 395.1, "h": 399.9, "l": 391.0, "c": 397.2, "a": 397.2, "v": 39000000,
     "ch": -0.3},
]


def _client(body, status=200):
    respx.get(url__startswith=DAILY_HOST).mock(return_value=httpx.Response(status, json=body))
    return StockAnalysisBarClient()


# ---------------------------------------------------------------------------------- the accessor
@respx.mock
def test_the_dated_accessor_threw_the_date_and_the_range_away():
    """The closes accessor keeps a close and drops the rest. The new one keeps the date, the open,
    the high, the low and the close of every row, oldest first, whatever order the vendor sent."""
    bars = _client({"status": 200, "data": ROWS}).daily_bars("TSLA", now=MIDDAY_WED)
    assert [b.day for b in bars] == [dt.date(2026, 10, 30), dt.date(2026, 11, 2),
                                     dt.date(2026, 11, 3), dt.date(2026, 11, 4)]
    assert bars[2] == DailyBar(day=dt.date(2026, 11, 3), open=402.5, high=411.0, low=400.1,
                               close=409.9, volume=52000000.0)
    reordered = _client({"status": 200, "data": list(reversed(ROWS))}).daily_bars(
        "TSLA", now=MIDDAY_WED)
    assert reordered == bars, "the order the vendor sent decided the order the signals saw"


@respx.mock
def test_the_dated_accessor_and_the_closes_accessor_disagreed():
    """One body, two readers: the closes the regime read has always used are the closes of the dated
    bars, in the same order. The new accessor changed nothing about the old one."""
    body = {"status": 200, "data": ROWS}
    closes = _client(body).closes("TSLA", now=MIDDAY_WED)
    bars = _client(body).daily_bars("TSLA", now=MIDDAY_WED)
    assert closes == [b.close for b in bars]


@pytest.mark.parametrize("bad_row", [
    {"t": "2026-11-03", "o": 402.5, "h": 411.0, "l": 400.1, "c": "n/a"},      # unreadable close
    {"t": "2026-11-03", "o": 402.5, "h": 411.0, "l": 400.1},                  # no close at all
    {"t": "2026-11-03", "o": 0.0, "h": 411.0, "l": 400.1, "c": 409.9},        # a zero is not a price
    {"t": "2026-11-03", "o": -1.0, "h": 411.0, "l": 400.1, "c": 409.9},
    {"t": "2026-11-03", "o": 402.5, "h": 399.0, "l": 400.1, "c": 400.0},      # high under the low
    {"t": "2026-11-03", "o": 402.5, "h": 411.0, "l": 400.1, "c": 420.0},      # close above the high
    {"t": "2026-11-03", "o": 399.0, "h": 411.0, "l": 400.1, "c": 405.0},      # open under the low
    {"t": "not a date", "o": 402.5, "h": 411.0, "l": 400.1, "c": 409.9},
    {"t": 20261103, "o": 402.5, "h": 411.0, "l": 400.1, "c": 409.9},
    {"o": 402.5, "h": 411.0, "l": 400.1, "c": 409.9},                         # no date
    "a row that is a string",
    None,
])
def test_a_daily_row_that_is_not_a_bar_was_repaired_instead_of_dropped(bad_row):
    """A row that is not a sane bar costs ONLY itself, and is dropped, not repaired. A close filled in
    from its neighbour, or a high clamped to the close, would be invented data."""
    good = {"t": "2026-11-02", "o": 398.0, "h": 404.7, "l": 395.3, "c": 402.4}
    got = _dated_daily_bars({"data": [bad_row, good]})
    assert [b.day for b in got] == [dt.date(2026, 11, 2)], bad_row


def test_unknown_volume_became_zero():
    """Unknown is not zero: a missing, text or negative volume is ``None``, and the bar is kept."""
    base = {"t": "2026-11-02", "o": 398.0, "h": 404.7, "l": 395.3, "c": 402.4}
    for volume in (None, "n/a", -5, True, float("inf")):
        got = _dated_daily_bars({"data": [{**base, "v": volume}]})
        assert len(got) == 1 and got[0].volume is None, volume
    assert _dated_daily_bars({"data": [{**base, "v": 123}]})[0].volume == 123.0
    assert _dated_daily_bars({"data": [base]})[0].volume is None


def test_a_later_row_for_the_same_date_lost_to_the_earlier():
    """A date that appears twice keeps the LATER row, as the closes reader and the candle parser do."""
    rows = [{"t": "2026-11-02", "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5},
            {"t": "2026-11-02", "o": 1.1, "h": 2.1, "l": 0.6, "c": 1.6}]
    got = _dated_daily_bars({"data": rows})
    assert len(got) == 1 and got[0].close == 1.6


@pytest.mark.parametrize("body", [[1, 2], {"data": 5}, "text", None, {"data": None}])
@respx.mock
def test_a_malformed_daily_body_raised_out_of_the_dated_accessor(body):
    """The accessor promises an empty list on any failure, as ``closes`` does."""
    assert _client(body).daily_bars("TSLA", now=MIDDAY_WED) == []


@respx.mock
def test_a_stalled_daily_series_was_served_as_current(caplog):
    """A vendor that keeps answering 200 but stops advancing is not a current series. The newest row
    must be no older than the session before the last completed one."""
    old = [r for r in ROWS if r["t"] <= "2026-10-30"]
    with caplog.at_level(logging.WARNING, logger="tbot.data.bars"):
        assert _client({"status": 200, "data": old}).daily_bars("TSLA", now=MIDDAY_WED) == []
    assert any("stopped advancing" in r.getMessage() for r in caplog.records)
    # one session of publishing lag is tolerated: Tuesday as the newest row on a Wednesday is current
    tuesday_last = [r for r in ROWS if r["t"] <= "2026-11-03"]
    assert _client({"status": 200, "data": tuesday_last}).daily_bars("TSLA", now=MIDDAY_WED)


@respx.mock
def test_a_naive_clock_reached_the_dated_accessor():
    """A naive timestamp is an error, not a guess at a zone."""
    with pytest.raises(ValueError):
        _client({"status": 200, "data": ROWS}).daily_bars("TSLA", now=dt.datetime(2026, 11, 4, 12))


@respx.mock
def test_the_dated_accessor_dialled_a_host_the_breaker_had_closed():
    """It shares the closes accessor's per-host breaker: three failures open it for five minutes and
    a fourth call does not dial. A hung vendor is not asked every sixty seconds."""
    route = respx.get(url__startswith=DAILY_HOST).mock(return_value=httpx.Response(500))
    client = StockAnalysisBarClient()
    for _ in range(3):
        assert client.daily_bars("TSLA", now=MIDDAY_WED) == []
    assert route.call_count == 3
    assert client.daily_bars("TSLA", now=MIDDAY_WED + dt.timedelta(seconds=30)) == []
    assert client.closes("TSLA", now=MIDDAY_WED + dt.timedelta(seconds=30)) == []
    assert route.call_count == 3, "an open breaker was dialled"


@respx.mock
def test_the_dated_accessor_waited_the_clients_whole_timeout():
    """Each request carries its own ten-second timeout, inside the sixty-second cycle, where the
    client's default is twenty-five. A hung host cannot take the cycle."""
    seen = {}

    def handler(request):
        seen["timeout"] = request.extensions.get("timeout")
        return httpx.Response(200, json={"status": 200, "data": ROWS})

    respx.get(url__startswith=DAILY_HOST).mock(side_effect=handler)
    StockAnalysisBarClient().daily_bars("TSLA", now=MIDDAY_WED)
    assert seen["timeout"]["read"] == 10.0 and seen["timeout"]["connect"] == 10.0, seen


# ----------------------------------------------------------------- a completed session only
def _row(day: dt.date) -> DailyBar:
    return DailyBar(day=day, open=100.0, high=101.0, low=99.0, close=100.5, volume=1.0)


def test_an_in_progress_session_was_used_as_a_completed_daily_bar():
    """A row dated today counts as a bar only after the session's close. At 15:59:59 it is still
    forming; at 16:00:00 it is done. The vendor cannot say which, so the calendar decides."""
    today = dt.date(2026, 11, 4)
    rows = [_row(dt.date(2026, 11, 2)), _row(dt.date(2026, 11, 3)), _row(today)]
    forming = dt.datetime(2026, 11, 4, 15, 59, 59, tzinfo=ET)
    done = dt.datetime(2026, 11, 4, 16, 0, 0, tzinfo=ET)
    assert [r.day for r in live.completed_daily_bars(rows, forming)] == [
        dt.date(2026, 11, 2), dt.date(2026, 11, 3)]
    assert [r.day for r in live.completed_daily_bars(rows, done)][-1] == today
    # and mid-session, before the open, and the evening of the previous day
    assert today not in [r.day for r in live.completed_daily_bars(rows, MIDDAY_WED)]
    morning = dt.datetime(2026, 11, 4, 8, 0, tzinfo=ET)
    assert today not in [r.day for r in live.completed_daily_bars(rows, morning)]


def test_an_early_close_session_was_treated_as_open_until_four():
    """Friday 27 Nov 2026 closes at 13:00 (the exchange calendar's half day, never a typed list):
    its bar is complete at 13:00, not at 16:00."""
    session = session_for(dt.date(2026, 11, 27))
    assert session is not None and session.close.astimezone(ET).time() == dt.time(13, 0)
    rows = [_row(dt.date(2026, 11, 25)), _row(dt.date(2026, 11, 27))]
    before = dt.datetime(2026, 11, 27, 12, 59, tzinfo=ET)
    after = dt.datetime(2026, 11, 27, 13, 0, tzinfo=ET)
    assert [r.day for r in live.completed_daily_bars(rows, before)] == [dt.date(2026, 11, 25)]
    assert [r.day for r in live.completed_daily_bars(rows, after)][-1] == dt.date(2026, 11, 27)


def test_a_row_for_a_day_the_exchange_was_shut_became_a_bar():
    """Thanksgiving (26 Nov 2026) and a Saturday have no session: a row dated there is dropped, as is
    one dated in the future. The calendar is the exchange's, not a weekday guess."""
    rows = [_row(dt.date(2026, 11, 26)), _row(dt.date(2026, 11, 28)), _row(dt.date(2026, 12, 30)),
            _row(dt.date(2026, 11, 25))]
    now = dt.datetime(2026, 12, 1, 10, 0, tzinfo=ET)
    assert [r.day for r in live.completed_daily_bars(rows, now)] == [dt.date(2026, 11, 25)]


def test_a_naive_clock_reached_the_completed_session_filter():
    with pytest.raises(ValueError):
        live.completed_daily_bars([_row(dt.date(2026, 11, 3))], dt.datetime(2026, 11, 4, 12))


def test_daily_rows_became_bars_that_closed_at_the_wrong_time():
    """A daily bar starts at the session's open and ends at the session's close, both from the
    calendar and both timezone-aware; an early-close day ends at 13:00."""
    bars = live._daily_to_bars([_row(dt.date(2026, 11, 25)), _row(dt.date(2026, 11, 27))])
    assert [b.end.astimezone(ET).time() for b in bars] == [dt.time(16, 0), dt.time(13, 0)]
    assert [b.start.astimezone(ET).time() for b in bars] == [dt.time(9, 30), dt.time(9, 30)]
    assert all(b.start.tzinfo is not None and b.end.tzinfo is not None for b in bars)
    assert (bars[0].open, bars[0].high, bars[0].low, bars[0].close) == (100.0, 101.0, 99.0, 100.5)


# ------------------------------------------------------------------ the cache and the lag check
class _Fetcher:
    """A stand-in for the vendor accessor that counts the times it is asked."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def __call__(self, now):
        self.calls += 1
        return list(self.rows)


def test_the_daily_fetch_hit_the_vendor_every_cycle():
    """A success is reused for an hour: sixty cycles of a 60-second loop are one request, not sixty."""
    fetch = _Fetcher([_row(dt.date(2026, 11, 2)), _row(dt.date(2026, 11, 3))])
    source = live._DailySource(fetch)
    for minute in range(0, 59):
        source.rows(MIDDAY_WED + dt.timedelta(minutes=minute))
    assert fetch.calls == 1
    source.rows(MIDDAY_WED + dt.timedelta(minutes=61))
    assert fetch.calls == 2


def test_a_failed_daily_fetch_was_retried_every_cycle():
    """A failure (an empty answer) is retried after five minutes, not on the next cycle: a hung host
    must not cost the cycle its budget every sixty seconds for as long as it stays down."""
    fetch = _Fetcher([])
    source = live._DailySource(fetch)
    rows, status = source.rows(MIDDAY_WED)
    assert rows == [] and status["ok"] is False and status["reason"]
    for minute in range(1, 5):
        source.rows(MIDDAY_WED + dt.timedelta(minutes=minute))
    assert fetch.calls == 1
    source.rows(MIDDAY_WED + dt.timedelta(minutes=6))
    assert fetch.calls == 2
    fetch.rows = [_row(dt.date(2026, 11, 3))]
    rows, status = source.rows(MIDDAY_WED + dt.timedelta(minutes=12))
    assert status["ok"] is True and [r.day for r in rows] == [dt.date(2026, 11, 3)]


def test_a_raising_daily_fetcher_stopped_the_cycle():
    """The source never raises into the readings stage: a fetcher that blows up is a reason."""
    def boom(now):
        raise RuntimeError("the vendor library failed")

    rows, status = live._DailySource(boom).rows(MIDDAY_WED)
    assert rows == [] and status["ok"] is False
    assert "RuntimeError" in status["reason"]


def test_a_daily_source_that_lagged_a_session_was_not_refused():
    """The newest COMPLETED bar must be the last completed session. A series ending the session
    before is stale for the purposes of an edge-triggered signal, which fires on the latest bar:
    it is refused with the dates, not served as current."""
    stale = _Fetcher([_row(dt.date(2026, 11, 2))])
    rows, status = live._DailySource(stale).rows(MIDDAY_WED)
    assert [r.day for r in rows] == [dt.date(2026, 11, 2)]
    assert status["ok"] is False
    assert "lags" in status["reason"] and "2026-11-02" in status["reason"] \
        and "2026-11-03" in status["reason"]
    current = _Fetcher([_row(dt.date(2026, 11, 2)), _row(dt.date(2026, 11, 3))])
    assert live._DailySource(current).rows(MIDDAY_WED)[1]["ok"] is True


def test_the_in_progress_row_made_the_daily_source_look_current():
    """The vendor's row for today (still forming) must not stand in for the missing completed one:
    with only Monday and today's row, the source LAGS (Tuesday is missing) and says today's row was
    dropped as in progress."""
    fetch = _Fetcher([_row(dt.date(2026, 11, 2)), _row(dt.date(2026, 11, 4))])
    rows, status = live._DailySource(fetch).rows(MIDDAY_WED)
    assert [r.day for r in rows] == [dt.date(2026, 11, 2)]
    assert status["ok"] is False
    assert status["in_progress_dropped"] == ["2026-11-04"]


def test_a_daily_source_with_no_fetcher_guessed_dates():
    """Without a dated source (a hand-built runtime) the daily specs are refused with that reason.
    Dates are never guessed from a list of closes."""
    rows, status = live._DailySource(None).rows(MIDDAY_WED)
    assert rows == [] and status["ok"] is False
    assert "no dated daily source" in status["reason"]


# --------------------------------------------------------- a row is final only if it was FETCHED final
def test_a_row_fetched_while_its_session_formed_became_a_completed_bar_after_the_close():
    """The vendor's row for today carries the price so far. The clock test alone (``now`` past the
    close) read that row as a finished bar the next morning whenever the refresh in between failed:
    the cache still held the 15:30 row, close 380, and called it Wednesday's close. A row counts as
    final only if it was fetched after its session closed (plus a short finalisation margin)."""
    d_prev, d = dt.date(2026, 11, 3), dt.date(2026, 11, 4)
    state = {"fail": False}

    def fetch(now):
        if state["fail"]:
            return []
        return [DailyBar(day=d_prev, open=400, high=405, low=395, close=402, volume=1),
                DailyBar(day=d, open=402, high=403, low=378, close=380, volume=1)]   # forming: 380 so far

    source = live._DailySource(fetch)
    source.refresh(dt.datetime(2026, 11, 4, 15, 30, tzinfo=ET))
    rows, status = source.rows(dt.datetime(2026, 11, 4, 15, 45, tzinfo=ET), fetch=False)
    assert [r.day for r in rows] == [d_prev]
    state["fail"] = True
    source.refresh(dt.datetime(2026, 11, 5, 9, 40, tzinfo=ET))          # due, and the vendor is down
    rows, status = source.rows(dt.datetime(2026, 11, 5, 9, 46, tzinfo=ET), fetch=False)
    assert [r.day for r in rows] == [d_prev], "a row fetched mid-session was read as the day's close"
    assert status["ok"] is False and "lags" in status["reason"] and "2026-11-03" in status["reason"]
    assert status["in_progress_dropped"] == ["2026-11-04"]
    # the control: the same vendor, fetched after the close and its margin, is final
    state["fail"] = False
    source = live._DailySource(fetch)
    source.refresh(dt.datetime(2026, 11, 4, 16, 6, tzinfo=ET))
    rows, status = source.rows(dt.datetime(2026, 11, 5, 9, 46, tzinfo=ET), fetch=False)
    assert [r.day for r in rows] == [d_prev, d] and status["ok"] is True


def test_the_finalisation_margin_edge_of_a_daily_row():
    """``completed_daily_bars`` takes the fetch time: a row fetched at the bell or four minutes after
    it may still carry the last print before the closing auction; five minutes after, it is final.
    Without a fetch time (a hand-built call) only the clock is judged, as before. An early close
    moves the edge with the calendar."""
    day = dt.date(2026, 11, 4)
    rows = [_row(dt.date(2026, 11, 3)), _row(day)]
    now = dt.datetime(2026, 11, 5, 9, 46, tzinfo=ET)
    for fetched, final in ((dt.datetime(2026, 11, 4, 15, 59, tzinfo=ET), False),
                           (dt.datetime(2026, 11, 4, 16, 0, tzinfo=ET), False),
                           (dt.datetime(2026, 11, 4, 16, 4, 59, tzinfo=ET), False),
                           (dt.datetime(2026, 11, 4, 16, 5, tzinfo=ET), True),
                           (dt.datetime(2026, 11, 5, 8, 0, tzinfo=ET), True)):
        got = [r.day for r in live.completed_daily_bars(rows, now, fetched_at=fetched)]
        assert (day in got) is final, fetched
        assert dt.date(2026, 11, 3) in got
    assert day in [r.day for r in live.completed_daily_bars(rows, now)]
    early = dt.date(2026, 11, 27)                             # 13:00 close
    rows = [_row(dt.date(2026, 11, 25)), _row(early)]
    after = dt.datetime(2026, 11, 30, 10, 0, tzinfo=ET)
    assert early not in [r.day for r in live.completed_daily_bars(
        rows, after, fetched_at=dt.datetime(2026, 11, 27, 13, 4, tzinfo=ET))]
    assert early in [r.day for r in live.completed_daily_bars(
        rows, after, fetched_at=dt.datetime(2026, 11, 27, 13, 5, tzinfo=ET))]


# ------------------------------------------------------------ a session missing from the middle
def _sessions(first: dt.date, last: dt.date) -> list[dt.date]:
    out, day = [], first
    while day <= last:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def test_a_session_missing_from_the_middle_of_the_daily_list_went_unseen():
    """Only the NEWEST bar was held against the calendar, so a list with a hole in the middle was
    served as current and every moving average and RSI ran across a different number of sessions.
    The last 300 completed sessions are held against the exchange calendar and the daily frames are
    refused, naming the dates. A holiday is not a hole (Thanksgiving has no row and no session) and a
    hole older than the window changes no signal's input."""
    days = _sessions(dt.date(2025, 6, 2), dt.date(2026, 11, 3))
    assert dt.date(2026, 11, 26) not in days and len(days) > 300
    hole = dt.date(2026, 10, 14)
    assert hole in days
    whole = [_row(d) for d in days]
    rows, status = live._DailySource(lambda now: whole).rows(MIDDAY_WED)
    assert status["ok"] is True and status["missing_sessions"] == [], status
    holed = [_row(d) for d in days if d != hole]
    rows, status = live._DailySource(lambda now: holed).rows(MIDDAY_WED)
    assert status["ok"] is False and status["missing_sessions"] == ["2026-10-14"]
    assert "missing 1 session" in status["reason"] and "2026-10-14" in status["reason"]
    assert [r.day for r in rows] == [r.day for r in holed], "the rows are still handed over; the specs are refused"
    # two holes: both named; many: the first few and a count
    two = [_row(d) for d in days if d not in (hole, dt.date(2026, 10, 15))]
    status = live._DailySource(lambda now: two).rows(MIDDAY_WED)[1]
    assert status["missing_sessions"] == ["2026-10-14", "2026-10-15"]
    # a hole older than the 300-session window is not a reason to refuse today's signals
    old_hole = days[-live.DAILY_CONTIGUITY_SESSIONS - 20]
    old = [_row(d) for d in days if d != old_hole]
    assert live._DailySource(lambda now: old).rows(MIDDAY_WED)[1]["ok"] is True
    # the edge: the hole just inside the window refuses
    inside = days[-live.DAILY_CONTIGUITY_SESSIONS + 5]
    edge = [_row(d) for d in days if d != inside]
    assert live._DailySource(lambda now: edge).rows(MIDDAY_WED)[1]["ok"] is False


def test_the_daily_gap_window_was_shorter_than_the_longest_warm_up():
    """The window must cover the longest daily warm-up in the catalog (253 sessions for S-MA63252D),
    or a hole inside an average's span would pass. Held to the real catalog, so a new spec with a
    longer warm-up fails here instead of in production."""
    from tbot.shadow_learning.strategy_space import catalog

    longest = max(spec.warmup_bars for spec in catalog.SPECS if spec.timeframe == "1d")
    assert longest == 253
    assert longest < live.DAILY_CONTIGUITY_SESSIONS


def test_a_daily_hole_refused_the_daily_specs_and_only_those(tmp_path):
    """Through the readings stage: the specs that read the daily series are refused with the dates of
    the missing sessions, and an intraday spec is untouched."""
    from tests.test_strategy_space_live import ELIGIBLE_CALL_5M, SPEC_5M, SPEC_D, Rig, backtest, et

    days = _sessions(dt.date(2026, 6, 1), dt.date(2026, 11, 3))
    holed = [_row(d) for d in days if d != dt.date(2026, 10, 14)]
    rig = Rig(tmp_path, bt=backtest(ELIGIBLE_CALL_5M), daily_rows=holed)
    rig.fire(SPEC_D, "call", et(16, 0, day=dt.date(2026, 11, 3)))
    rig.fire(SPEC_5M, "call", et(10, 5))
    rig.cycle(et(10, 5, 20))
    cyc = rig.rt.cycle
    assert cyc.inputs["daily"]["ok"] is False and "2026-10-14" in cyc.inputs["daily"]["reason"]
    for side in ("call", "put"):
        reading = cyc.readings[("S-RSI35D", side)]
        assert reading.fired is False and "2026-10-14" in reading.refused
    assert cyc.readings[("S-RSI30M5", "call")].fired is True
